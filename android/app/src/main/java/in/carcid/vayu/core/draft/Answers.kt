package `in`.carcid.vayu.core.draft

import `in`.carcid.vayu.core.api.Api
import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.core.s
import `in`.carcid.vayu.core.sha256
import `in`.carcid.vayu.core.writeAtomically
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File

/**
 * The expert's Accept or Deny of a lead, kept on the phone until the server has it
 * (docs/plan-booking-acknowledgement.md). [slotDate] / [slotTime]: the time the phone showed when he
 * answered (an Accept for an older time is refused). A deny with a voice note sends the file first.
 */
@Serializable
data class LeadAnswer(
    val bookingId: String,
    val code: String,
    val uuid: String,
    val accept: Boolean,
    val slotDate: String,
    val slotTime: String,
    val answeredAt: String,
    val reason: String = "",
    val voicePath: String? = null,
    val voiceSeconds: Int? = null,
    val voiceSize: Long = 0,
    val voiceSha: String = "",
    val voiceUuid: String = "",
    val voiceId: String? = null,
    /** The server refused it for good: said once on the lead, then forgotten. */
    val refused: String? = null,
    /** When Ops asked (the lead's answer "since"): a new ask (reassigned, time changed) needs a new answer. */
    val askedSince: String = "",
    /** The server has it: kept (no longer sent) until the next download of leads shows it, so the
     *  lead doesn't ask again in between. */
    val sent: Boolean = false,
)

/** Answers waiting for signal, one per lead (a newer one replaces it); one file per person. */
class AnswerStore(private val file: File) {
    private val json = Json { ignoreUnknownKeys = true }
    private val _changed = MutableStateFlow(0)
    /** Bumped on every change, so screens redraw. */
    val changed: StateFlow<Int> = _changed
    /** The file read once: screens read the list while drawing. */
    @Volatile private var cache: List<LeadAnswer>? = null

    @Synchronized fun all(): List<LeadAnswer> = cache
        ?: runCatching { json.decodeFromString<List<LeadAnswer>>(file.readText()) }.getOrDefault(emptyList()).also { cache = it }

    fun of(bookingId: String): LeadAnswer? = all().firstOrNull { it.bookingId == bookingId }

    /** Still to be sent (refused ones are only waiting to be read; sent ones wait for the next download). */
    fun unsent(): List<LeadAnswer> = all().filter { it.refused == null && !it.sent }

    @Synchronized fun put(a: LeadAnswer) {
        all().firstOrNull { it.bookingId == a.bookingId }?.voicePath?.takeIf { it != a.voicePath }?.let { File(it).delete() }
        save(all().filter { it.bookingId != a.bookingId } + a)
    }

    @Synchronized fun remove(bookingId: String) {
        all().firstOrNull { it.bookingId == bookingId }?.voicePath?.let { File(it).delete() }
        save(all().filter { it.bookingId != bookingId })
    }

    /** Change the answer [uuid] (a newer answer for the lead, stored meanwhile, is left alone). */
    @Synchronized fun update(bookingId: String, uuid: String, change: (LeadAnswer) -> LeadAnswer) =
        save(all().map { if (it.bookingId == bookingId && it.uuid == uuid) change(it) else it })

    /**
     * After a download of leads: a sent answer the leads now show (accepted, or the lead gone after a
     * deny, or asked again) and a refusal for a lead no longer his are done with.
     */
    @Synchronized fun prune(leads: Map<String, Pair<String?, String>>) {
        val keep = all().filter { a ->
            val lead = leads[a.bookingId]
            when {
                a.refused != null -> lead != null
                a.sent -> lead != null && lead.first == "needed" && (a.askedSince.isEmpty() || lead.second == a.askedSince)
                else -> true
            }
        }
        if (keep.size != all().size) {
            (all() - keep.toSet()).forEach { a -> a.voicePath?.let { File(it).delete() } }
            save(keep)
        }
    }

    @Synchronized fun clear() { all().forEach { a -> a.voicePath?.let { File(it).delete() } }; file.delete(); cache = null; _changed.value++ }

    private fun save(list: List<LeadAnswer>) {
        file.parentFile?.mkdirs()
        writeAtomically(file, json.encodeToString(list).toByteArray())
        cache = list
        _changed.value++
    }
}

/** Worth another try: the file store's hiccup, a timeout, too many at once. */
private fun later(e: ApiError) = e.code == "UPLOAD_FAILED" || e.status == 408 || e.status == 429

/**
 * Send every waiting answer, oldest first, before any check-in (the server refuses a check-in until
 * the Accept is in). A deny's voice note is uploaded in full first. No signal stops the run (thrown);
 * an answer the server can't take now is held and the others go on: its lead's check-in waits
 * ([returns] those leads). A refusal is kept on the lead as [LeadAnswer.refused].
 */
suspend fun sendAnswers(api: Api, store: AnswerStore, appVersion: Int): Set<String> {
    val held = mutableSetOf<String>()
    for (a in store.unsent()) {
        try {
            var cur = a
            if (cur.voicePath != null && cur.voiceId == null) {
                val f = File(cur.voicePath)
                if (!f.exists()) { store.update(a.bookingId, a.uuid) { it.copy(refused = "The voice note is missing on the phone. Deny again.") }; continue }
                if (cur.voiceSha.isEmpty()) {          // hashed here, off the screen's thread
                    cur = cur.copy(voiceSha = sha256(f), voiceSize = f.length())
                    store.update(a.bookingId, a.uuid) { it.copy(voiceSha = cur.voiceSha, voiceSize = cur.voiceSize) }
                }
                val init = api.mediaInitiate(a.bookingId, cur.voiceUuid, VOICE_FIELD, "audio", VOICE_TYPE, cur.voiceSize, cur.voiceSha, "camera")   // recorded live, like a camera shot
                if (!transfer(api, init, f, VOICE_TYPE)) { held += a.bookingId; continue }   // arrived damaged: sent again next run
                cur = cur.copy(voiceId = init.s("id"))
                store.update(a.bookingId, a.uuid) { it.copy(voiceId = cur.voiceId) }
            }
            api.answer(cur, appVersion)
            cur.voicePath?.let { File(it).delete() }
            store.update(a.bookingId, a.uuid) { it.copy(sent = true, voicePath = null) }
        } catch (e: kotlin.coroutines.cancellation.CancellationException) {
            throw e
        } catch (e: ApiError) {
            if (e.code == ApiError.NETWORK || e.status == 401 || e.code == "DEVICE_REVOKED") throw e
            if (e.status >= 500 || later(e)) { held += a.bookingId; continue }
            // refused for good (no longer his, time changed, already accepted…): said once on the lead
            // an app slip (a bad request) reads plainly: he only has to answer again
            val words = if (e.code in setOf("INVALID", "UUID_CONFLICT")) "Something went wrong. Answer again." else e.message
            store.update(a.bookingId, a.uuid) { it.copy(refused = words) }
            a.voicePath?.let { File(it).delete() }
        } catch (e: Exception) {
            held += a.bookingId                        // a damaged reply or file: tried again, the others go on
        }
    }
    return held
}

/** The reserved key a deny's voice note is filed under on the booking (apps/bookings/lead_answers.py). */
const val VOICE_FIELD = "_deny_voice"
const val VOICE_TYPE = "audio/mp4"
