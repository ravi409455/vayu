package `in`.carcid.vayu.core.draft

import `in`.carcid.vayu.core.forms.Field
import `in`.carcid.vayu.core.forms.Lookup
import `in`.carcid.vayu.core.forms.LookupEntry
import `in`.carcid.vayu.core.forms.LookupRow
import `in`.carcid.vayu.core.sync.Job
import java.time.Instant
import java.time.OffsetDateTime

private fun instant(v: Any?): Instant? = (v as? String)?.let { runCatching { OffsetDateTime.parse(it).toInstant() }.getOrNull() }

/**
 * What a Lookup question in [part] of [draft] may pick, offline (docs/plan-lookup-field.md): the
 * entries are this phone's leads and drafts, one per booking (its id, as the server knows it). A
 * check-in's time is its answer, else when it reached the server. Sources the phone holds no entries
 * of (forms filled on their own) list nothing.
 */
fun lookupRows(f: Field, part: String, draft: Draft, drafts: List<Draft>, jobs: List<Job>,
               bookingAnswers: (String) -> Map<String, Any?>, now: Instant): List<LookupRow> {
    val source = f.config["source"] as? String ?: return emptyList()
    val local = drafts.associateBy { it.bookingId }
    val entries = (jobs.map { it.id } + local.keys).distinct().mapNotNull { id ->
        val d = local[id]
        val job = jobs.firstOrNull { it.id == id }
        val start = d?.answers?.get("start").orEmpty().let { s ->
            if (s["checkin_time"] == null && job?.arrivedAt != null) s + ("checkin_time" to job.arrivedAt) else s }
        val at = when (source) {
            // only check-ins really sent (or waiting for signal): the time answer is stamped as soon as the page
            // shows, and one refused for good (closed, taken away) never reached the server
            "start" -> (instant(start["checkin_time"]) ?: instant(d?.startedAt))?.takeIf {
                job?.arrivedAt != null || d?.startedAt != null &&
                    (d.startSent || d.problemCode != JOB_CLOSED && d.problemCode !in TAKEN_AWAY) } ?: return@mapNotNull null
            else -> instant(d?.submittedAt)?.takeIf { source == "end" || d?.inspectionType == source } ?: return@mapNotNull null
        }
        LookupEntry(id, mine = d != null || job?.assignedToMe == true, at = at, parts = mapOf(
            "booking" to bookingAnswers(id).ifEmpty { d?.bookingAnswers.orEmpty() }, "start" to start,
            "inspection" to d?.answers?.get("inspection").orEmpty(), "end" to d?.answers?.get("end").orEmpty()))
    }
    val held = { d: Draft -> (d.answers[part]?.get(f.key) as? Map<*, *>)?.get("id") as? String }
    val taken = drafts.filter { it.bookingId != draft.bookingId }.mapNotNull(held).toSet()
    val mine = draft.answers[part].orEmpty()
    return Lookup.rows(f.config, entries, instant(draft.answers["start"]?.get("checkin_time")) ?: now, draft.bookingId,
        mine, taken, held(draft))
}
