package `in`.carcid.vayu.core.forms

import java.time.Instant
import java.time.ZoneId

/** One entry a Lookup question may list, as the phone knows it: its id (the booking's), whether it
 *  is this expert's own, when it happened, and its answers by part (booking, start, inspection, end). */
data class LookupEntry(val id: String, val mine: Boolean, val at: Instant?, val parts: Map<String, Map<String, Any?>>)

/** A row of the list: what it shows and what picking it copies. [answer] is what the form stores. */
data class LookupRow(val id: String, val label: String, val copied: Map<String, Map<String, Any?>>) {
    val answer: Map<String, Any?> get() = mapOf("id" to id, "label" to label, "copied" to copied)
}

/**
 * The list a Lookup question picks from (docs/plan-lookup-field.md), built offline from the phone's
 * own jobs and drafts with the same rules as the server's apps/forms/lookup.py. The server checks
 * the pick again and works the copied answers out itself; these are what the expert sees.
 */
object Lookup {
    private val IST: ZoneId = ZoneId.of("Asia/Kolkata")

    /** [here]: this entry's time; [self]: its id (never listed); [answers]: what this form holds so
     *  far (equals_field); [taken]: entries other answers of this question picked (once); [current]:
     *  this answer's entry, always listed. */
    fun rows(config: Map<String, Any?>, entries: List<LookupEntry>, here: Instant, self: String,
             answers: Map<String, Any?>, taken: Set<String>, current: String?): List<LookupRow> {
        @Suppress("UNCHECKED_CAST")
        val rules = (config["rules"] as? List<Map<String, Any?>>).orEmpty()
        val once = config["once"] == true
        val listed = entries.filter { e ->
            e.id != self && (e.id == current || (rules.all { holds(it, e, here, answers) } && !(once && e.id in taken)))
        }
        val order = compareBy<LookupEntry> { it.at ?: Instant.EPOCH }
        return listed.sortedWith(if (config["order"] == "oldest") order else order.reversed()).map { row(config, it) }
    }

    fun row(config: Map<String, Any?>, e: LookupEntry): LookupRow {
        val show = (config["show"] as? List<*>).orEmpty().map { it.toString() }
        val copy = (config["copy"] as? List<*>).orEmpty().map { it.toString() }
        // by part, as the server keeps them, so rules reach them (x.copied.booking.km)
        val copied = copy.groupBy { it.substringBefore(".") }.mapValues { (_, refs) -> refs.associate { it.substringAfter(".") to value(e, it) } }
        return LookupRow(e.id, show.mapNotNull { value(e, it)?.takeUnless { v -> v is List<*> }?.let(::words)?.takeIf(String::isNotBlank) }
            .joinToString(" · "), copied)
    }

    private fun value(e: LookupEntry, ref: String): Any? = e.parts[ref.substringBefore(".")]?.get(ref.substringAfter("."))

    private val WHEN = java.time.format.DateTimeFormatter.ofPattern("dd-MM-yyyy hh:mm a", java.util.Locale.ENGLISH)

    /** As the server's label writes them: numbers without a trailing .0, a date and time in India time. */
    private fun words(v: Any): String = when {
        v is Boolean -> if (v) "Yes" else "No"
        v is Double && v % 1.0 == 0.0 -> v.toLong().toString()
        // a time without an offset is India time, as the server reads it
        v is String && "T" in v -> runCatching { java.time.OffsetDateTime.parse(v).atZoneSameInstant(IST).format(WHEN) }
            .recoverCatching { java.time.LocalDateTime.parse(v).format(WHEN) }.getOrDefault(v)
        else -> v.toString()
    }

    private fun holds(rule: Map<String, Any?>, e: LookupEntry, here: Instant, answers: Map<String, Any?>): Boolean =
        when (rule["op"]) {
            "same_person" -> e.mine
            "same_day" -> e.at != null && e.at.atZone(IST).toLocalDate() == here.atZone(IST).toLocalDate()
            "before" -> e.at != null && e.at.isBefore(here)
            "equals" -> value(e, rule["ref"].toString()) == rule["value"]
            "equals_field" -> value(e, rule["ref"].toString()) == answers[rule["field"].toString()]
            else -> false
        }
}
