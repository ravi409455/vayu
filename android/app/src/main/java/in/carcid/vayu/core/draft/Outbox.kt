package `in`.carcid.vayu.core.draft

import `in`.carcid.vayu.core.ARRIVED
import `in`.carcid.vayu.core.s
import `in`.carcid.vayu.core.sha256

import `in`.carcid.vayu.core.api.Api
import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.core.api.answerErrors
import `in`.carcid.vayu.core.forms.Filled
import `in`.carcid.vayu.core.forms.PARTS
import `in`.carcid.vayu.core.rules.JsonLogic
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import java.io.File
import java.io.RandomAccessFile

/** The draft's job is closed on the server: its work can't be sent; the expert discards it. */
const val JOB_CLOSED = "JOB_CLOSED"

/** The server already had this expert's submission for the lead; this phone's copy is kept 7 days (or until sign-out). */
const val ALREADY_SUBMITTED = "ALREADY_SUBMITTED"
/**
 * Ops took this inspection over: its submit waits on the phone, untried, and goes once they give it
 * back (if Ops finish it instead, the server answers ALREADY_SUBMITTED). Android review, 2026-12-11.
 */
const val TAKEN_OVER = "TAKEN_OVER"
private const val TAKEN_OVER_TEXT = "Ops took this lead over. Your answers stay here and are sent if they give it back."
/** This check-in waits for the lead its Lookup picked to reach the server first (said on the draft). */
const val WAITS_FOR_PICKED = "WAITS_FOR_PICKED"
const val CLOSED_TEXT = "This lead is closed on the server, so this work can't be sent. Discard the draft."

/** Minutes after check-in when a progress copy goes (owner, 2026-12-07: three times only). */
val PROGRESS_MINUTES = listOf(60L, 90L, 120L)

/** How many progress copies are due [at] for a check-in at [startedAt]. */
fun progressDue(startedAt: String?, at: java.time.Instant): Int {
    val start = startedAt?.let { runCatching { java.time.OffsetDateTime.parse(it).toInstant() }.getOrNull() } ?: return 0
    return PROGRESS_MINUTES.count { !at.isBefore(start.plusSeconds(it * 60)) }
}

/** Try again later: no signal, the server is down, the sign-in has to be renewed, or this phone was signed out. */
fun transient(e: ApiError) = e.code == ApiError.NETWORK || e.status >= 500 || e.status == 401 || e.code == "DEVICE_REVOKED"

/**
 * Worth sending again later, not refused for good: storage refusing a part for now (its upload link
 * ran out on a slow upload: 403; a timeout: 408; too busy: 429; its own error: 5xx), or our server
 * timing out or too busy. A file storage can never take (400, 413…) stays refused (Android review,
 * 2026-12-11). One rule for files and for the Accept/Deny voice notes.
 */
/** A file storage keeps refusing is tried again for at most this long, then given up (owner, 2026-12-11). */
const val GIVE_UP_AFTER_HOURS = 4L

/** The server's check may fail this often with the same bytes (a bad network part) before the file is given up. */
const val MAX_CHECK_FAILS = 3

/** What the expert reads on a file the phone can't send intact (owner, 2026-12-11). */
internal fun damagedText(kind: String) =
    "This ${if (kind in setOf("photo", "video", "signature")) kind else "file"} got damaged on the phone. Remove it and take it again."

internal fun tryLater(e: ApiError) = e.status == 408 || e.status == 429 ||
    (e.code == "UPLOAD_FAILED" && (e.status == 403 || e.status >= 500))

/**
 * Sends what the phone holds, in an order that never waits on big files: register every file
 * (the server's id goes into the answers), send the start with its check-in, the Start
 * inspection tap (begin), the submit,
 * then upload the bytes, then wait for the server to check them. Every step is safe to repeat
 * (client UUIDs), so a run can stop anywhere.
 */
class Outbox(
    private val api: Api,
    private val drafts: DraftStore,
    private val appVersion: Int,
    /** The phone's time (progress copies are due by it). */
    private val now: () -> java.time.Instant = java.time.Instant::now,
    /** The check-in reached the server at [startedAt]: wake the outbox when each progress copy is due. */
    private val progressTimers: (bookingId: String, startedAt: String) -> Unit = { _, _ -> },
    /** The expert's Accepts and Denies waiting for signal (null: none, e.g. Ops). */
    private val answers: AnswerStore? = null,
    /** Ops have taken this lead over (from the last sync): its submit waits, untried. */
    private val takenOver: (bookingId: String) -> Boolean = { false },
    /** The forms and booking answers of a draft (null when the phone no longer has its forms). */
    private val filledOf: (Draft) -> Filled?,
) {
    /** Statuses that mean "the server has every byte". */

    /**
     * Returns false when something has to be tried again later (no signal, the server still
     * checking a file, an unexpected error), true when done. One draft that fails never stops
     * the others; a signed-out phone stops at once.
     */
    /** A check-in held this run for the lead it picked: run again once that one is sent. */
    private var waited = false

    suspend fun run(): Boolean {
        waited = false
        var done = true
        // a lead's Accept goes before its check-in: the server refuses the check-in without it; an
        // answer held for later holds only its own lead's draft
        val held = try {
            answers?.let { sendAnswers(api, it, appVersion) }.orEmpty()
        } catch (e: kotlin.coroutines.cancellation.CancellationException) {
            throw e
        } catch (e: ApiError) {
            if (e.code == "DEVICE_REVOKED") throw e
            return false
        }
        if (held.isNotEmpty()) done = false
        for (d in drafts.all().filter { it.unsent && it.bookingId !in held }) {
            try {
                if (!push(d.bookingId)) done = false
            } catch (e: kotlin.coroutines.cancellation.CancellationException) {
                throw e
            } catch (e: ApiError) {
                if (e.code == "DEVICE_REVOKED") throw e
                // no signal or signed out: nothing else can go either. A server error is this lead's
                // alone: it waits for the next run and the others still go (Android review, 2026-12-11)
                if (e.code == ApiError.NETWORK || e.status == 401) return false
                if (transient(e)) { done = false; continue }
                // refused for good (e.g. "files from before" for a lead deleted or moved away): said on the
                // draft, a closed lead offers Discard; never dropped without a word (N-5)
                note(d.bookingId, e)
            } catch (e: Exception) {
                // a bug or a damaged reply: this draft says so and the rest goes on
                drafts.update(d.bookingId) { it.copy(problem = "Something went wrong sending this. It will be tried again.") }
                done = false
            }
        }
        return done && !waited
    }

    private fun note(id: String, e: ApiError?) = drafts.update(id) { d ->
        if (e != null && closed(e)) d.copy(problem = if (e.code in VERSION_REFUSED) e.message else CLOSED_TEXT, problemCode = JOB_CLOSED)
        else d.copy(problem = e?.message, problemCode = e?.code)
    }

    /**
     * The server no longer takes this job's work (closed more than a week ago, or not theirs), or
     * refuses the form version it was filled on (Ops are told): the expert discards it.
     */
    private fun closed(e: ApiError) = e.code == "NOT_FOUND" || e.code == "BOOKING_CLOSED" || e.code in VERSION_REFUSED

    private fun draft(id: String): Draft = drafts.get(id) ?: throw ApiError("GONE", "Discarded.", 0)

    /** True when nothing more is waiting on the server for this draft. */
    private suspend fun push(id: String): Boolean {
        if (draft(id).problemCode == JOB_CLOSED) return true     // waits for the expert to discard it
        takeBack(id)
        if (draft(id).reconcile) reconcile(id)
        register(id)
        // a field was full on the server: pick up what is there, then register what is left
        if (draft(id).reconcile) { reconcile(id); register(id) }
        if (draft(id).problemCode == JOB_CLOSED) return true
        sendStart(id)
        if (draft(id).problemCode == JOB_CLOSED) return true
        sendBegin(id)
        if (draft(id).problemCode == JOB_CLOSED) return true
        sendProgress(id)
        sendSubmit(id)
        val uploaded = upload(id)
        return checked(id) && uploaded
    }

    /**
     * Ask the server about files that arrived but are not checked yet: checked ones may leave the
     * phone; one that failed the check is sent again. True when none is still being checked.
     */
    private suspend fun checked(id: String): Boolean {
        var waiting = false
        for (f in draft(id).files.filter { it.sent && !it.verified && !it.refused && it.serverId != null }) {
            val status = try { api.media(f.serverId!!).s("status") } catch (e: ApiError) {
                if (transient(e)) throw e
                if (e.status == 404) "verified"                   // gone from the server: nothing left to check
                else {
                    // the server won't say (the lead moved away…): never "checked", or the phone and its backup
                    // would drop the only good copy; kept, said, and no longer holding sign-out (Android review)
                    mark(id, f.id) { it.copy(refused = true, error = "The server didn't confirm this file arrived. The phone keeps its copy; tell Ops.") }
                    continue
                }
            }
            when {
                status == "verified" -> mark(id, f.id) { it.copy(verified = true, error = null) }
                status == "failed" && File(f.path).exists() -> {
                    // the phone's copy no longer is what it announced (a crash lost bytes not yet on disk), or the
                    // same bytes keep failing: sending again can't help, so the expert takes it again (owner, F-3)
                    val file = File(f.path)
                    if (f.checkFails + 1 >= MAX_CHECK_FAILS || file.length() != f.size || sha256(file) != f.sha256)
                        mark(id, f.id) { it.copy(sent = false, refused = true, progress = 0f, error = damagedText(f.kind)) }
                    else mark(id, f.id) { it.copy(sent = false, progress = 0f, checkFails = it.checkFails + 1, error = "Arrived damaged; sending again.") }
                }
                status == "failed" -> mark(id, f.id) { it.copy(sent = false, refused = true, error = "This file arrived damaged and the phone has no copy. Remove it.") }
                else -> waiting = true
            }
        }
        return !waiting && draft(id).files.none { !it.verified && !it.refused }
    }

    private suspend fun register(id: String) {
        for (f in draft(id).files.filter { it.serverId == null && !it.refused }) {
            if (!File(f.path).exists()) {
                mark(id, f.id) { it.copy(refused = true, error = "This file is missing on the phone. Remove it and take it again.") }
                continue
            }
            try {
                val r = api.mediaInitiate(id, f.id, f.field, f.kind, f.contentType, f.size, f.sha256, f.source)
                val server = r.s("id").takeIf { it.matches(SERVER_ID) } ?: throw ApiError("BAD_ID", "The server sent an odd file id.", 0)
                val done = r.s("status") in ARRIVED
                drafts.update(id) { d -> d.copy(files = d.files.map { if (it.id == f.id) it.copy(serverId = server, sent = done,
                    verified = r.s("status") == "verified", error = null) else it }) }
            } catch (e: ApiError) {
                if (transient(e)) throw e
                // the field is full on the server: files from before; pick them up and try again next run
                if (e.code == "TOO_MANY") {
                    drafts.update(id) { d -> d.copy(reconcile = true, files = d.files.map {
                        if (it.id == f.id) it.copy(error = "This field already has its photos from before. Delete one to send this.") else it }) }
                    continue
                }
                if (closed(e)) { note(id, e); return }
                // refused for good (too big, wrong type): the answers go without it; the expert removes or replaces it
                drafts.update(id) { d -> d.copy(files = d.files.map { if (it.id == f.id) it.copy(error = e.message, refused = true) else it }) }
            }
        }
    }

    /** Delete on the server the files the expert removed or replaced after they were sent. */
    private suspend fun takeBack(id: String) {
        for (server in draft(id).discards) {
            if (!server.matches(SERVER_ID)) { drafts.update(id) { it.copy(discards = it.discards - server) }; continue }
            try {
                api.act("DELETE", "media/$server")
            } catch (e: ApiError) {
                if (transient(e)) throw e
                // gone already, or no longer ours to take back: nothing more to do
            }
            drafts.update(id) { it.copy(discards = it.discards - server) }
        }
    }

    /**
     * The job was started before (another phone, cleared storage): the server's finished files go
     * back into the answers (marked sent), even past the field's limit, so the expert sees them and
     * chooses which to delete; finished files are never deleted here. Only half-sent leftovers of
     * the expert's own are taken back (web: reconcileMedia). Applied to the draft as it is now.
     */
    private suspend fun reconcile(id: String) {
        val rows = (api.get("bookings/$id/media") as? JsonArray).orEmpty().map { it.jsonObject }
            .filter { it.s("id").matches(SERVER_ID) }
        val fields = filledOf(draft(id))?.trees.orEmpty()
            .flatMap { (p, t) -> t?.fields.orEmpty().map { p to it } }.associateBy { it.second.key }
        drafts.update(id) { cur ->
            val known = cur.files.mapNotNull { it.serverId }.toSet() + cur.discards
            var next = cur
            val drop = mutableListOf<String>()
            for (r in rows) {
                val server = r.s("id")
                if (server in known) continue
                val (part, f) = fields[r.s("field_key")] ?: continue
                if (r.s("status") !in ARRIVED) { drop += server; continue }
                val file = LocalFile(java.util.UUID.randomUUID().toString(), part, f.key, r.s("kind"), "", "", "server", 0, "",
                    "${f.label} (from before)", serverId = server, sent = true, progress = 1f, verified = r.s("status") == "verified")
                val value: Any? = if (f.type == "signature") (next.answer(part, f.key) ?: file.id)
                    else ((next.answer(part, f.key) as? List<*>).orEmpty() + file.id)
                next = next.copy(files = next.files + file).withAnswer(part, f.key, value)
            }
            next.copy(reconcile = false, discards = next.discards + drop)
        }
        takeBack(id)
    }


    /**
     * The answers of one part as the server takes them: visible ones only, file ids swapped for the
     * server's, files the server refused left out. Null while a file is not registered yet.
     */
    private fun outgoing(d: Draft, filled: Filled, part: String): JsonObject? {
        if (filled.trees[part] == null) return JsonObject(emptyMap())
        val server = d.files.associate { it.id to it.serverId }
        // a refused file the server never got is left out; one it has (sent, just not confirmed) stays in the answers
        val refused = d.files.filter { it.refused && !it.sent }.map { it.id }.toSet()
        val values = filled.submittable(part).mapValues { (_, v) ->
            when (v) {
                is String -> if (v in refused) null else if (v in server) server[v] ?: return null else v
                is List<*> -> v.filterNot { it in refused }.map { x -> if (x is String && x in server) server[x] ?: return null else x }
                else -> v
            }
        }
        return JsonLogic.toJson(values) as JsonObject
    }

    private suspend fun sendStart(id: String) {
        val d = draft(id)
        if (d.startSent || d.startedAt == null) return
        val filled = filledOf(d) ?: return
        val start = outgoing(d, filled, "start") ?: return          // a check-in file not registered yet
        // a lead taken away does not wait: its start and submit go alone and its reason stays
        val picked = if (d.problemCode in TAKEN_AWAY) null else waitsFor(d, filled)
        if (picked != null) {
            waited = true
            drafts.update(id) { it.copy(problem = "Waits for ${picked.code} to be sent first", problemCode = WAITS_FOR_PICKED) }
            return
        }
        if (d.problemCode == WAITS_FOR_PICKED) drafts.update(id) { it.copy(problem = null, problemCode = null) }
        try {
            api.start(id, d.startUuid, d.startedAt, d.inspectionType, start, appVersion, d.versions, d.unverifiedTime,
                (filled.answers["timing"]?.get("late_minutes") as? Number)?.toInt())
            drafts.update(id) { it.copy(startSent = true, problem = null, problemCode = null) }
            progressTimers(id, d.startedAt)
        } catch (e: ApiError) {
            if (transient(e)) throw e
            if (closed(e)) { note(id, e); return }
            val errors = e.answerErrors()
            drafts.update(id) { it.copy(problem = if (errors.isEmpty()) e.message else "The check-in was refused. Fix the answers marked in red.",
                problemCode = e.code, fieldErrors = it.fieldErrors + errors, startedAt = if (errors.isEmpty()) it.startedAt else null) }
        }
    }

    /** The lead a Lookup of [d]'s check-in picked whose check-in was sent on this phone but has not
     *  reached the server yet: the server lists only sent ones and would refuse the pick, so this
     *  check-in waits for it (H5). One that can't go now (never sent, refused, no forms, submitted alone)
     *  is not waited for: the server decides. */
    private fun waitsFor(d: Draft, filled: Filled): Draft? = filled.trees["start"]?.fields.orEmpty()
        .filter { it.type == "lookup" }
        .mapNotNull { (d.answer("start", it.key) as? Map<*, *>)?.get("id") as? String }
        .mapNotNull { runCatching { drafts.get(it) }.getOrNull() }
        .firstOrNull { !it.startSent && !it.submitSent && it.startedAt != null &&
            (it.problemCode == null || it.problemCode == WAITS_FOR_PICKED) && filledOf(it) != null }

    /** The Start inspection tap, once the check-in is on the server (it needs the check-in first). */
    private suspend fun sendBegin(id: String) {
        val d = draft(id)
        // after the submit it is moot: the server took the start from the check-in
        if (d.beganAt == null || d.beginSent || !d.startSent || d.submitSent) return
        try {
            api.begin(id, d.beganAt, d.unverifiedTime)
            drafts.update(id) { it.copy(beginSent = true, problem = null, problemCode = null) }
        } catch (e: ApiError) {
            if (transient(e)) throw e
            // any refusal (taken away, check-in released): said on the draft, never tried again, so the
            // submit still goes and the server counts the start from the check-in
            note(id, e)
            drafts.update(id) { it.copy(beginSent = true) }
        }
    }

    /**
     * A progress copy of the inspection answers (beta #19): the one Discard queued, else a timed one
     * once 1 h, 1.5 h or 2 h have passed since check-in (three at most). Not a submit; the server
     * keeps the last. A refusal drops the copy: the answers are still on the phone and go at submit.
     */
    private suspend fun sendProgress(id: String) {
        val d = draft(id)
        // the submit replaced any copy (even one that never got its turn): nothing left to send
        if (d.submitSent && d.progressCopy != null) drafts.update(id) { it.copy(progressCopy = null) }
        if (!d.startSent || d.submitSent) return
        val due = progressDue(d.startedAt, now())
        val queued = d.progressCopy?.let { JsonLogic.toJson(it) as JsonObject }
        if (queued == null && (d.locked || due <= d.progressSent)) return            // nothing due
        // a timed copy waits while one of its files is not registered yet
        val answers = queued ?: filledOf(d)?.let { outgoing(d, it, "inspection") } ?: return
        try {
            api.progress(id, JsonObject(mapOf("inspection" to answers)))
        } catch (e: ApiError) {
            if (transient(e)) throw e
        }
        // a Discard's copy is cleared only once sent (one queued meanwhile stays); a timed one counts
        val timed = d.progressCopy == null
        drafts.update(id) { when {
            timed -> it.copy(progressSent = maxOf(it.progressSent, due))
            it.progressCopy == d.progressCopy -> it.copy(progressCopy = null)
            else -> it
        } }
    }

    private suspend fun sendSubmit(id: String) {
        val d = draft(id)
        if (d.submittedAt == null || d.submitSent) return
        // the start (and the Start tap) must have reached the server, unless the job was taken away or
        // cancelled meanwhile (then the submit goes alone and the server records the conflict for Ops)
        val alone = d.problemCode in TAKEN_AWAY
        if (!d.startSent && !alone) return
        if (d.beganAt != null && !d.beginSent && !alone) return
        if (takenOver(id)) { waitForGiveBack(id); return }
        val filled = filledOf(d) ?: return
        val parts = PARTS.associateWith { outgoing(d, filled, it) ?: return }
        try {
            api.submit(id, d.submitUuid, d.versions["inspection"], JsonObject(parts), d.unverifiedTime, d.submittedAt)
            drafts.update(id) { it.copy(submitSent = true, problem = null, problemCode = null, fieldErrors = emptyMap()) }
        } catch (e: ApiError) {
            if (transient(e)) throw e
            // the server already holds this expert's submitted inspection (a reinstalled app resends
            // it with a new request id): nothing more to send, so sign-out isn't blocked; the message
            // stays and the code keeps this copy off the tidy-up (it may differ from the server's)
            if (e.code == ALREADY_SUBMITTED) {
                drafts.update(id) { it.copy(submitSent = true, problem = "This lead was already submitted from your account; Ops can edit it on the web.",
                    problemCode = ALREADY_SUBMITTED, fieldErrors = emptyMap(), problemAt = java.time.Instant.now().toString()) }
                return
            }
            if (e.code == TAKEN_OVER) { waitForGiveBack(id); return }    // taken over since the last sync
            val errors = e.answerErrors()
            if (e.code == "INVALID_ANSWERS" || e.code == "FIELD_ACCESS") drafts.update(id) {
                // back to the expert: the answers open again with the refused ones marked
                it.copy(submittedAt = null, problemCode = e.code, fieldErrors = errors,
                    problem = "The server refused some answers. Fix the ones marked in red and submit again.")
            } else note(id, e)
        }
    }

    /** True when no file waits to be tried again later. */
    private fun waitForGiveBack(id: String) = drafts.update(id) { it.copy(problem = TAKEN_OVER_TEXT, problemCode = TAKEN_OVER) }

    private suspend fun upload(id: String): Boolean {
        var all = true
        for (f in draft(id).files.filter { it.serverId != null && !it.sent && !it.refused }) {
            try {
                send(id, f)
            } catch (e: ApiError) {
                // storage refused this part for now: kept, sent again next run with fresh links, for at most
                // 4 hours from the first failure; then given up, so it never holds sign-out for good (Ops see it
                // among the stuck uploads; the phone's backup copy stays its usual 2 days)
                if (tryLater(e)) {
                    val since = f.failingSince?.let(java.time.Instant::parse) ?: now()
                    if (java.time.Duration.between(since, now()) >= java.time.Duration.ofHours(GIVE_UP_AFTER_HOURS))
                        mark(id, f.id) { it.copy(progress = 0f, refused = true,
                            error = "Couldn't be sent for 4 hours. Remove it; Ops can see it's missing.") }
                    else { mark(id, f.id) { it.copy(progress = 0f, error = "Not sent yet; trying again.", failingSince = since.toString()) }; all = false }
                    continue
                }
                if (transient(e)) throw e
                // refused for good, e.g. the booking was cancelled (or a new file after Ops finished):
                // retrying can't help, so it stops blocking sign-out and the expert can remove it (N-1)
                mark(id, f.id) { it.copy(error = e.message, refused = true) }
            }
        }
        return all
    }

    private suspend fun send(id: String, f: LocalFile) {
        val file = File(f.path)
        if (!file.exists()) return
        val init = api.mediaInitiate(id, f.id, f.field, f.kind, f.contentType, f.size, f.sha256, f.source)
        val ok = transfer(api, init, file, f.contentType) { p -> mark(id, f.id) { it.copy(progress = p) } }
        // a checksum that did not match: the next run registers and sends it again
        mark(id, f.id) { if (ok) it.copy(sent = true, progress = 1f, error = null, verified = false, failingSince = null) else it.copy(progress = 0f, error = "Arrived damaged; sending again.") }
    }

    private fun mark(id: String, fileId: String, change: (LocalFile) -> LocalFile) =
        drafts.update(id) { d -> d.copy(files = d.files.map { if (it.id == fileId) change(it) else it }) }
}

/** The job was taken away or cancelled: the server refuses its check-in for good. */
internal val TAKEN_AWAY = setOf("NOT_ASSIGNED", "INVALID_STAGE")

/** The start was refused for the form version the phone filled (replaced before the start, or not a published one). */
private val VERSION_REFUSED = setOf("FORM_VERSION_OLD", "INVALID_VERSION")

/** A server file id (a UUID): checked before it goes into a request path. */
private val SERVER_ID = Regex("[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


/**
 * Send a registered file's missing parts straight to storage and finish it. [init] is the
 * media/initiate answer. True when the server has every byte; false if it arrived damaged.
 */
suspend fun transfer(api: Api, init: JsonObject, file: File, contentType: String, progress: (Float) -> Unit = {}): Boolean {
    if (init.s("status") in ARRIVED) return true
    val id = init.s("id")
    val partSize = (init["part_size"] as? JsonPrimitive)?.intOrNull ?: (8 * 1024 * 1024)
    val have = (api.media(id)["uploaded_parts"] as? JsonArray).orEmpty().map { it.jsonObject }
        .associate { (it["part_number"] as JsonPrimitive).intOrNull!! to it.s("etag") }.toMutableMap()
    val urls = (init["parts"] as? JsonArray).orEmpty().map { it.jsonObject }
        .associate { (it["part_number"] as JsonPrimitive).intOrNull!! to it.s("url") }
    RandomAccessFile(file, "r").use { raf ->
        for ((n, url) in urls.toSortedMap()) {
            if (n in have || url.isEmpty()) continue
            val from = (n - 1).toLong() * partSize
            val bytes = ByteArray(minOf(partSize.toLong(), file.length() - from).toInt())
            raf.seek(from); raf.readFully(bytes)
            have[n] = api.putPart(url, bytes, contentType)
            progress(minOf(1f, (n.toLong() * partSize).toFloat() / file.length()))
        }
    }
    return api.mediaComplete(id, have.toSortedMap().map { it.key to it.value }).s("status") in ARRIVED
}
