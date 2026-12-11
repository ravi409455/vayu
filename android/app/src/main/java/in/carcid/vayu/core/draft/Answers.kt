package `in`.carcid.vayu.core.draft

import `in`.carcid.vayu.core.api.Api
import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.core.s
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
)

/** Answers waiting for signal, one per lead (a newer one replaces it); one file per person. */
class AnswerStore(private val file: File) {
    private val json = Json { ignoreUnknownKeys = true }
    private val _changed = MutableStateFlow(0)
    /** Bumped on every change, so screens redraw. */
    val changed: StateFlow<Int> = _changed

    @Synchronized fun all(): List<LeadAnswer> =
        runCatching { json.decodeFromString<List<LeadAnswer>>(file.readText()) }.getOrDefault(emptyList())

    fun of(bookingId: String): LeadAnswer? = all().firstOrNull { it.bookingId == bookingId }

    /** Still to be sent (refused ones are only waiting to be read). */
    fun unsent(): List<LeadAnswer> = all().filter { it.refused == null }

    @Synchronized fun put(a: LeadAnswer) {
        all().firstOrNull { it.bookingId == a.bookingId }?.voicePath?.takeIf { it != a.voicePath }?.let { File(it).delete() }
        save(all().filter { it.bookingId != a.bookingId } + a)
    }

    @Synchronized fun remove(bookingId: String) {
        all().firstOrNull { it.bookingId == bookingId }?.voicePath?.let { File(it).delete() }
        save(all().filter { it.bookingId != bookingId })
    }

    @Synchronized fun update(bookingId: String, change: (LeadAnswer) -> LeadAnswer) =
        save(all().map { if (it.bookingId == bookingId) change(it) else it })

    @Synchronized fun clear() { all().forEach { a -> a.voicePath?.let { File(it).delete() } }; file.delete(); _changed.value++ }

    private fun save(list: List<LeadAnswer>) {
        file.parentFile?.mkdirs()
        writeAtomically(file, json.encodeToString(list).toByteArray())
        _changed.value++
    }
}

/** The lead is gone from this expert or can't take an answer: the server's word, said once on the lead. */
private val FINAL = setOf("NOT_ASSIGNED", "NOT_ANSWERABLE", "TIME_CHANGED", "ALREADY_ACCEPTED", "NOT_FOUND",
    "DENY_REASON_REQUIRED", "INVALID_VOICE", "INVALID", "UUID_CONFLICT")

/**
 * Send every waiting answer, oldest first, before any check-in (the server refuses a check-in until
 * the Accept is in). A deny's voice note is uploaded in full first. A transient failure stops the run
 * (thrown, like the drafts); a refusal is kept on the lead as [LeadAnswer.refused].
 */
suspend fun sendAnswers(api: Api, store: AnswerStore, appVersion: Int) {
    for (a in store.unsent()) {
        try {
            var cur = a
            if (cur.voicePath != null && cur.voiceId == null) {
                val f = File(cur.voicePath!!)
                if (!f.exists()) { store.update(a.bookingId) { it.copy(refused = "The voice note is missing on the phone. Deny again.") }; continue }
                val init = api.mediaInitiate(a.bookingId, cur.voiceUuid, VOICE_FIELD, "audio", VOICE_TYPE, cur.voiceSize, cur.voiceSha, "camera")   // recorded live, like a camera shot
                if (!transfer(api, init, f, VOICE_TYPE)) continue          // arrived damaged: the next run sends it again
                cur = cur.copy(voiceId = init.s("id"))
                store.update(a.bookingId) { it.copy(voiceId = cur.voiceId) }
            }
            api.answer(cur, appVersion)
            store.remove(a.bookingId)
        } catch (e: ApiError) {
            if (transient(e)) throw e
            if (e.code in FINAL || e.status in 400..499) {
                store.update(a.bookingId) { it.copy(refused = e.message) }
                a.voicePath?.let { File(it).delete() }
            } else throw e
        }
    }
}

/** The reserved key a deny's voice note is filed under on the booking (apps/bookings/lead_answers.py). */
const val VOICE_FIELD = "_deny_voice"
const val VOICE_TYPE = "audio/mp4"
