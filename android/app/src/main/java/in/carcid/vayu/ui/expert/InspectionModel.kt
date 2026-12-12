package `in`.carcid.vayu.ui.expert

import `in`.carcid.vayu.core.draft.Draft
import `in`.carcid.vayu.core.draft.DraftStore
import `in`.carcid.vayu.core.draft.LocalFile
import `in`.carcid.vayu.core.forms.Filled
import `in`.carcid.vayu.core.forms.Page
import `in`.carcid.vayu.core.forms.PARTS
import `in`.carcid.vayu.core.sync.Job
import `in`.carcid.vayu.core.sync.JobStore
import `in`.carcid.vayu.core.sha256
import java.io.File
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.UUID

/** One screen of the wizard: a page of the check-in, the custom form or the wrap-up, or the review. */
data class Step(val id: String, val title: String, val part: String?, val page: Page?) {
    val isReview: Boolean get() = part == null
}

/** "Now" in the shapes the server stores (2026-11-23, 15:30, 2026-11-23T15:30:00+05:30). */
fun stamp(type: String, at: Instant): String {
    val t = at.atZone(ZoneId.systemDefault())
    return when (type) {
        "date" -> t.toLocalDate().toString()
        "time" -> "%02d:%02d".format(t.hour, t.minute)
        else -> t.toOffsetDateTime().withNano(0).format(DateTimeFormatter.ISO_OFFSET_DATE_TIME)
    }
}

/**
 * One job's inspection on this phone: the draft, its forms, and every change the expert makes.
 * Each change is written to storage before the screen shows it (NF1).
 */
class InspectionModel(
    private val drafts: DraftStore,
    private val jobs: JobStore,
    val bookingId: String,
    /** Server-corrected time. */
    private val now: () -> Instant,
    /** Ask the outbox to send. */
    private val kick: () -> Unit,
    /** The phone's time is checked right now (synced today, clock not changed since). */
    private val verified: () -> Boolean = { true },
    /** Copies outside the app that survive an uninstall (docs/plan-media-backup.md); null: none. */
    private val backup: `in`.carcid.vayu.core.backup.BackupCopies? = null,
) {
    val draft: Draft get() = drafts.get(bookingId)!!

    companion object {
        /** Open the job's draft, creating it (pinning today's forms) on first Start. */
        fun begin(drafts: DraftStore, job: Job, verified: Boolean, bookingAnswers: Map<String, Any?> = emptyMap()): Draft =
            drafts.also { it.setAsideDamaged(job.id) }.get(job.id)
                ?.let { d ->
                    val answers = bookingAnswers.ifEmpty { d.bookingAnswers }
                    // Start inspection tapped on another phone: the pages are open here too
                    val tappedElsewhere = d.beganAt == null && job.beganAt != null
                    if (answers == d.bookingAnswers && !tappedElsewhere) d
                    else drafts.update(job.id) { it.copy(bookingAnswers = answers, beganAt = it.beganAt ?: job.beganAt,
                        beginSent = it.beginSent || tappedElsewhere) }!!
                }
                ?: drafts.save(Draft(
            bookingId = job.id, code = job.bookingId, customer = job.customer, versions = job.versions,
            inspectionType = job.typeKey, unverifiedTime = !verified, bookingAnswers = bookingAnswers,
            beganAt = job.beganAt, beginSent = job.beganAt != null,
            // started before (another phone, cleared storage): pick up the files the server holds
            reconcile = job.stage != "assigned"))
    }

    // before the check-in is stamped, "how late" is counted from the corrected time, as the send box will:
    // the phone's own clock hid the late-reason question and the server then refused the check-in (SE-B-7)
    fun filled(d: Draft = draft): Filled? = jobs.filled(bookingId, d.versions, d.answers, now().atZone(ZoneId.systemDefault()).toLocalDate().toString(),
        d.bookingAnswers, d.startedAt ?: now().toString())

    fun steps(f: Filled): List<Step> = PARTS.flatMap { part ->
        f.visiblePages(part).map { Step("${part[0]}${it.id}", it.title, part, it) }
    } + Step("review", "Review", null, null)

    private fun commit(typed: Boolean = false, change: (Draft) -> Draft): Draft = drafts.update(bookingId, typed, change)!!

    /** "Now" for a stamp, and whether the phone's clock was checked when it was taken. */
    private fun stamped(d: Draft, change: (Draft, String) -> Draft): Draft =
        change(d, stamp("datetime", now())).copy(unverifiedTime = d.unverifiedTime || !verified())

    /**
     * Send check-in (the arrival): queued with this time once the check-in is complete. False when
     * something is still missing (nothing is stamped).
     */
    fun sendCheckIn(): Boolean {
        val d = draft
        if (d.startedAt != null || d.locked) return true
        val f = filled(d) ?: return false
        if (f.trees["start"] != null && f.gaps("start").isNotEmpty()) return false
        drafts.update(bookingId) { stamped(it) { x, at -> x.copy(startedAt = at) } }
        kick()
        return true
    }

    /**
     * Start inspection (after "Customer and car ready?"): the inspection time starts now and can't be
     * undone. With no check-in form this one tap is the arrival too. Queued; sent after the check-in.
     */
    fun startNow() {
        if (draft.beganAt != null || draft.locked) return
        drafts.update(bookingId) { stamped(it) { x, at -> x.copy(startedAt = x.startedAt ?: at, beganAt = at) } }
        kick()
    }

    fun set(part: String, key: String, value: Any?, typed: Boolean = false) {
        if (draft.locked) return
        commit(typed) { it.withAnswer(part, key, value) }
    }

    fun go(index: Int, step: Step) {
        commit { d -> d.copy(step = index, visited = if (step.id in d.visited) d.visited else d.visited + step.id) }
    }

    /**
     * Keep a taken photo, video, file or signature and put it in the answer (hashed off the main
     * thread), then its backup copy outside the app, named after [page] and [label].
     */
    suspend fun addFile(part: String, field: String, kind: String, file: File, contentType: String, source: String, label: String, single: Boolean,
                        max: Int = Int.MAX_VALUE, page: String = "") {
        // locked, or the field already holds its most: not kept
        fun refused(d: Draft) = d.locked || (!single && ((d.answer(part, field) as? List<*>)?.size ?: 0) >= max)
        if (drafts.get(bookingId)?.let(::refused) != false) { file.delete(); return }
        val hash = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { sha256(file) }
        val f = LocalFile(UUID.randomUUID().toString(), part, field, kind, file.path, contentType, source, file.length(), hash, label)
        // checked again: the hash of a big video takes seconds, and meanwhile the lead may have been submitted
        // (locked), filled up, or its draft discarded (Android review SE-B-8)
        var kept = false
        var code = ""
        drafts.update(bookingId) { d ->
            if (refused(d)) return@update d
            kept = true; code = d.code
            val cur = d.answer(part, field)
            val value: Any? = if (single) f.id else ((cur as? List<*>).orEmpty() + f.id)
            val replaced = if (single) d.files.firstOrNull { it.id == cur } else null
            replaced?.path?.takeIf { it.isNotEmpty() && !replaced.sent }?.let { File(it).delete() }
            replaced?.let { backup?.drop(it.id) }
            d.copy(files = d.files.filterNot { single && it.id == cur } + f, discards = d.discards + listOfNotNull(replaced?.serverId))
                .withAnswer(part, field, value)
        }
        if (!kept) { file.delete(); return }
        kick()
        backup?.let { b -> kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            b.copy(`in`.carcid.vayu.core.backup.BackupCopies.Copy(bookingId, code, f.id, page, label, contentType), file)
        } }
    }

    /** Remove a file; after Submit only one the server refused (the answers went without it). */
    fun removeFile(part: String, field: String, id: String) {
        if (draft.locked && draft.files.none { it.id == id && it.refused }) return
        commit { d ->
            val f = d.files.firstOrNull { it.id == id }
            f?.path?.takeIf { it.isNotEmpty() }?.let { File(it).delete() }
            backup?.drop(id)
            val cur = d.answer(part, field)
            val value: Any? = if (cur is List<*>) cur.filter { it != id } else null
            // a file the server already has is taken back there too, or it keeps its place
            d.copy(files = d.files.filterNot { it.id == id }, discards = d.discards + listOfNotNull(f?.serverId))
                .withAnswer(part, field, value)
        }
        kick()
    }

    /** Lock the answers and queue them for sending (a lead sent from the list may not have been checked in yet). */
    fun submit() {
        commit { stamped(it) { x, at -> x.copy(submittedAt = at, startedAt = x.startedAt ?: at) } }
        kick()
    }

    fun discard() { drafts.discard(bookingId); backup?.dropBooking(bookingId) }

    /**
     * Discard only the inspection pages (beta #18; check-in and wrap-up stay). Their answers are
     * first queued as a progress copy for Ops, files the server has kept by its ids (they stay
     * there); files not sent yet are gone.
     */
    fun discardInspection() {
        if (draft.locked) return
        commit { d ->
            val mine = d.files.filter { it.part == "inspection" }
            // only files the server has in full; one still uploading is lost, as the dialog says
            val server = mine.associate { it.id to it.serverId?.takeIf { _ -> it.sent } }
            fun kept(v: Any?): Any? = when {
                v is String && v in server -> server[v]
                v is List<*> -> v.mapNotNull { x -> if (x is String && x in server) server[x] else x }.ifEmpty { null }
                else -> v
            }
            mine.forEach { f -> f.path.takeIf { it.isNotEmpty() }?.let { File(it).delete() }; backup?.drop(f.id) }
            val keys = d.answers["inspection"].orEmpty().keys
            d.copy(answers = d.answers - "inspection", files = d.files - mine.toSet(), fieldErrors = d.fieldErrors - keys,
                progressCopy = d.answers["inspection"].orEmpty().mapValues { kept(it.value) }.filterValues { it != null })
        }
        kick()
    }
}

/** The inspection files Discard loses for good: never sent. */
fun unsentInspectionFiles(d: Draft): Int = d.files.count { it.part == "inspection" && !it.sent }

/** Ops took this lead over or completed it from the progress copy (beta #19): the phone's draft can only be
 *  viewed or cleared. */
fun completedByOps(stage: String?, d: Draft?, takenOver: Boolean = false): Boolean =
    d != null && !d.locked && (takenOver || stage in setOf("submitted", "completed"))

/** What the expert reads on such a lead: taken over, or finished by Ops. */
fun byOpsText(stage: String?): String =
    if (stage in setOf("submitted", "completed")) "Ops finished this. No need to send." else "Ops took this over. No need to send."

/** The time a draft-stamped value shows: "3:28 pm" for today's datetimes. */
fun shortTime(iso: String): String = runCatching {
    val t = OffsetDateTime.parse(iso).atZoneSameInstant(ZoneId.systemDefault())
    time12("%02d:%02d".format(t.hour, t.minute))
}.getOrDefault(iso)
