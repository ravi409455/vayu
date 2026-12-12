package `in`.carcid.vayu.core.sync

import `in`.carcid.vayu.core.s

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import java.io.File
import `in`.carcid.vayu.core.forms.Filled
import `in`.carcid.vayu.core.forms.FormTree
import `in`.carcid.vayu.core.forms.CalcShown
import `in`.carcid.vayu.core.forms.Field
import `in`.carcid.vayu.core.forms.PARTS
import `in`.carcid.vayu.core.rules.JsonLogic
import `in`.carcid.vayu.core.writeAtomically
import java.time.OffsetDateTime

/** Booking dates and times are India time (the server's zone), whatever zone the phone is set to. */
val IST: java.time.ZoneId = java.time.ZoneId.of("Asia/Kolkata")

private val DAY = java.time.format.DateTimeFormatter.ofPattern("d MMM yyyy", java.util.Locale.ENGLISH)
private val DAY_TIME = java.time.format.DateTimeFormatter.ofPattern("d MMM yyyy, h:mm a", java.util.Locale.ENGLISH)

/** One lead as My leads and the lead page show it. */
data class Job(
    val id: String, val bookingId: String, val stage: String, val customer: String, val phone: String,
    val address: String, val city: String, val car: String, val type: String,
    /** yyyy-MM-dd and HH:mm, as the booking form stores them ("" when missing). */
    val date: String, val time: String,
    val assignedToMe: Boolean, val myDraft: String?,
    /** Ops took the half-done inspection over (beta #19): the phone no longer sends it. */
    val takenOver: Boolean = false,
    /** The inspection type's key (type is its name). */
    val typeKey: String = "",
    /** The finished job's PDF: "ready", "pending", "failed", or null before it is completed. */
    val report: String? = null,
    /** Form version per part (start, inspection, end); null = that part has no form. */
    val versions: Map<String, Int?>,
    /** Why Ops cancelled it, as its list label ("" when not cancelled). */
    val cancelReason: String = "",
    /** When the check-in reached the server, and when Start inspection was tapped (null: not yet). */
    val arrivedAt: String? = null,
    val beganAt: String? = null,
    /** The booking form's questions this lead has an answer to and the expert may see, in form order:
     *  key, question, answer in words. Empty until a sync brought the questions. */
    val details: List<Triple<String, String, String>> = emptyList(),
    /** The server's word on his answer: "needed", "accepted", or null (not asked: an old lead, or not assigned). */
    val answer: String? = null,
    /** Why he is asked: "new" or "time_changed" (Ops moved it). */
    val askedWhy: String = "",
    /** When Ops asked (each new ask needs a new answer). */
    val askedSince: String = "",
) {
    val open: Boolean get() = stage in OPEN
    companion object { val OPEN = setOf("assigned", "in_progress", "submitted") }
}

/**
 * What the last sync downloaded (GET sync/jobs), kept in one app-private file so My jobs, details and
 * forms work without signal. Form versions are kept across syncs (the server sends only new ones) and
 * dropped once no job and no draft on the phone uses them. Writes are atomic: a crash never leaves half a file.
 */
class JobStore(private val file: File) {
    private var cache: JsonObject? = null
    /** Set by clear(): this store never writes again (a late sync can't bring the data back). */
    private var cleared = false

    @Synchronized
    fun data(): JsonObject = cache ?: (runCatching { Json.parseToJsonElement(file.readText()).jsonObject }
        .getOrNull() ?: JsonObject(emptyMap())).also { cache = it }

    fun haveVersions(): Set<Int> = data().obj("forms").keys.mapNotNull { it.toIntOrNull() }.toSet()
    fun since(): String? = data()["server_time"]?.jsonPrimitive?.contentOrNull

    /** Phone time of the last good sync (ms), or null if it never synced. */
    fun syncedAt(): Long? = data()["synced_at"]?.jsonPrimitive?.longOrNull

    /** Time since the phone booted (ms) at the last good sync, to notice a clock changed since. */
    fun syncedElapsed(): Long? = data()["synced_elapsed"]?.jsonPrimitive?.longOrNull

    /** Server minus phone clock (ms): add it to the phone's time to get the server's. */
    fun clockOffset(): Long = data()["clock_offset"]?.jsonPrimitive?.longOrNull ?: 0L

    /** A master list's items (key, label) for list fields. */
    fun list(key: String): List<Pair<String, String>> = (data().obj("lists")[key] as? JsonArray).orEmpty()
        .map { it.jsonObject }.map { it.s("key") to it.s("label") }

    /** Does this master list take typed answers too (sync's "typed_lists")? */
    fun typedList(key: String): Boolean = (data()["typed_lists"] as? JsonArray).orEmpty()
        .any { it.jsonPrimitive.contentOrNull == key }

    /** Inspection types (key, name) the phone knows. */
    fun types(): List<Pair<String, String>> = data().obj("types").map { it.key to (it.value.jsonPrimitive.contentOrNull ?: it.key) }

    /** What Ops changed on this booking since the last sync ("old -> new" banners). */
    fun changes(bookingId: String): List<JsonObject> = (data()["changes"] as? JsonArray).orEmpty().map { it.jsonObject }
        .filter { it.s("booking") == bookingId }

    fun form(version: Int): JsonObject? = data().obj("forms")[version.toString()] as? JsonObject

    /** [keep]: form versions the phone's drafts are pinned to (kept even when no listed job uses them). */
    @Synchronized
    fun apply(payload: JsonObject, phoneNow: Long, keep: Set<Int> = emptySet(), elapsed: Long? = null) {
        if (cleared) return
        val jobs = payload["jobs"] as? JsonArray ?: JsonArray(emptyList())
        val used = jobs.flatMap { j -> j.jsonObject.obj("versions").values.mapNotNull { it.jsonPrimitive.intOrNull?.toString() } }.toSet() +
            keep.map { it.toString() }
        val forms = (data().obj("forms") + payload.obj("forms")).filterKeys { it in used }
        val server = payload["server_time"]?.jsonPrimitive?.contentOrNull
        val offset = server?.let { runCatching { OffsetDateTime.parse(it).toInstant().toEpochMilli() - phoneNow }.getOrNull() } ?: 0L
        val next = buildJsonObject {
            put("jobs", jobs)
            put("forms", JsonObject(forms))
            put("lists", payload.obj("lists"))
            payload["typed_lists"]?.let { put("typed_lists", it) }
            put("types", payload.obj("types"))
            payload["settings"]?.let { put("settings", it) }
            payload["booking_fields"]?.let { put("booking_fields", it) }
            put("people", payload.obj("people"))
            put("changes", payload["changes"] ?: JsonArray(emptyList()))
            if (server != null) put("server_time", server)
            put("synced_at", phoneNow)
            if (elapsed != null) put("synced_elapsed", elapsed)
            put("clock_offset", offset)
        }
        write(next)
        cache = next
    }

    /** Forget the jobs; [keep]: form versions unsent drafts still need (no customer data in them). */
    @Synchronized
    fun clear(keep: Set<Int> = emptySet()) {
        cleared = true
        val forms = data().obj("forms").filterKeys { it.toIntOrNull() in keep }
        file.delete(); file.parentFile?.listFiles { f -> f.name.startsWith(file.name + ".") && f.name.endsWith(".tmp") }?.forEach { it.delete() }
        if (forms.isNotEmpty()) write(buildJsonObject { put("forms", JsonObject(forms)) })
        cache = JsonObject(emptyMap())
    }

    /**
     * [kept]: booking answers this phone's drafts copied at start, by booking id. Once a lead is
     * cancelled the server hides its details from the expert; a lead they still hold work for shows
     * what they already saw (never more).
     */
    @Suppress("UNCHECKED_CAST")
    fun jobs(kept: Map<String, Map<String, Any?>> = emptyMap()): List<Job> {
        val d = data()
        val lists = d.obj("lists")
        fun label(list: String, key: String) = (lists[list] as? JsonArray)?.firstOrNull {
            it.jsonObject.s("key") == key
        }?.jsonObject?.s("label") ?: key
        val types = d.obj("types")
        val people = d.obj("people")
        val questions = (d["booking_fields"] as? JsonArray).orEmpty().map { it.jsonObject }.map { Field(
            it.s("key"), it.s("label"), it.s("type"), "", false, null, null, true, "view", JsonLogic.fromJson(it.obj("config")) as? Map<String, Any?> ?: emptyMap()) }
        fun words(f: Field, v: Any?): String = when {
            v is List<*> -> v.joinToString(", ") { words(f, it) }
            v == null -> ""
            v is Boolean -> if (v) "Yes" else "No"
            f.options.isNotEmpty() -> f.options.firstOrNull { it.key == v }?.label ?: v.toString()
            f.type == "master_list" -> label(f.config["list"] as? String ?: "", v.toString())
            f.type == "form_choice" -> types[v.toString()]?.jsonPrimitive?.contentOrNull ?: v.toString()
            f.type == "lookup" -> ((v as? Map<*, *>)?.get("label") as? String).orEmpty()
            f.type == "user_picker" -> (v as? Number)?.let { people[it.toLong().toString()]?.jsonPrimitive?.contentOrNull }.orEmpty()
            f.type == "gps" -> (v as? Map<*, *>)?.let { "${it["lat"]}, ${it["lng"]}" }.orEmpty()
            f.type == "date" -> runCatching { java.time.LocalDate.parse(v.toString()).format(DAY) }.getOrDefault(v.toString())
            f.type == "datetime" -> runCatching { OffsetDateTime.parse(v.toString()).atZoneSameInstant(IST).format(DAY_TIME) }.getOrDefault(v.toString())
            v is Number -> CalcShown.number(if (f.type == "currency") f.copy(config = f.config + ("money" to true)) else f, v.toDouble()) +
                ((f.config["unit"] as? String)?.takeIf { f.type == "number" }?.let { " $it" } ?: "")
            else -> v.toString()
        }
        return (d["jobs"] as? JsonArray ?: JsonArray(emptyList())).map { it.jsonObject }.map { j ->
            val a = j.obj("answers").takeIf { it.isNotEmpty() }
                ?: kept[j.s("id")]?.let { JsonLogic.toJson(it) as? JsonObject } ?: JsonObject(emptyMap())
            val type = j.s("inspection_type").ifEmpty { a.s("inspection_type") }
            Job(
                id = j.s("id"), bookingId = j.s("booking_id"), stage = j.s("stage"),
                customer = a.s("customer_name"), phone = a.s("customer_phone"),
                address = a.s("address"), city = label("city", a.s("city")),
                car = label("car_make_model", a.s("car_make_model")),
                type = types[type]?.jsonPrimitive?.contentOrNull ?: type,
                date = a.s("inspection_date").take(10), time = a.s("inspection_time").take(5),
                assignedToMe = j["assigned_to_me"]?.jsonPrimitive?.booleanOrNull ?: false,
                myDraft = j["my_draft"]?.jsonPrimitive?.contentOrNull,
                takenOver = j["taken_over"]?.jsonPrimitive?.booleanOrNull ?: false,
                versions = j.obj("versions").mapValues { it.value.jsonPrimitive.intOrNull },
                typeKey = type,
                report = j["report"]?.jsonPrimitive?.contentOrNull,
                cancelReason = j.s("cancel_reason").let { if (it.isEmpty()) "" else label("cancel_reason", it) },
                arrivedAt = j["arrived_at"]?.jsonPrimitive?.contentOrNull,
                beganAt = j["began_at"]?.jsonPrimitive?.contentOrNull,
                answer = (j["answer"] as? JsonObject)?.s("state")?.ifEmpty { null },
                askedWhy = (j["answer"] as? JsonObject)?.s("why").orEmpty(),
                askedSince = (j["answer"] as? JsonObject)?.s("since").orEmpty(),
                details = questions.mapNotNull { f ->
                    val v = a[f.key]?.let { JsonLogic.fromJson(it) }
                    words(f, v).takeIf { it.isNotBlank() }?.let { Triple(f.key, f.label, it) } },
            )
        }.sortedWith(compareBy({ it.date }, { it.time }))
    }

    /** The booking's own answers (rules may refer to them, e.g. booking.city). */
    fun bookingAnswers(bookingId: String): Map<String, Any?> =
        @Suppress("UNCHECKED_CAST")
        ((data()["jobs"] as? JsonArray)?.map { it.jsonObject }?.firstOrNull { it.s("id") == bookingId }
            ?.get("answers")?.let { JsonLogic.fromJson(it) } as? Map<String, Any?>).orEmpty()

    /** Parsed form versions: a published version never changes, so each is parsed once (F-052). */
    private val trees = java.util.concurrent.ConcurrentHashMap<Int, FormTree>()

    /** A form version as a tree (null when the phone doesn't hold it). */
    fun tree(version: Int?): FormTree? = version?.let { v ->
        trees[v] ?: form(v)?.let { FormTree.parse(it) }?.also { trees[v] = it }
    }

    /** The forms and answers of an inspection, ready for the rules; null if a form is missing. */
    /** Settings values form rules may read (settings.<key>, from the last sync). */
    @Suppress("UNCHECKED_CAST")
    fun settings(): Map<String, Any?> = (JsonLogic.fromJson(data()["settings"]) as? Map<String, Any?>).orEmpty()

    /**
     * [checkedInAt]: when the expert checked in (null: not yet, so now). The check-in's rules read
     * timing.late_minutes, how late that was by the booked time (beta #13), and settings.*.
     */
    fun filled(bookingId: String, versions: Map<String, Int?>, answers: Map<String, Map<String, Any?>>,
               today: String, kept: Map<String, Any?> = emptyMap(), checkedInAt: String? = null): Filled? {
        val trees = PARTS.associateWith { p -> versions[p]?.let { tree(it) ?: return null } }
        if (trees["inspection"] == null) return null
        // off the list (taken away, closed): the copy the draft kept
        val booking = bookingAnswers(bookingId).ifEmpty { kept }
        val at = checkedInAt?.let { runCatching { java.time.OffsetDateTime.parse(it).toInstant() }.getOrNull() } ?: java.time.Instant.now()
        // numbers as the rule engine holds them (Double), like every value read from JSON
        val facts = mapOf("timing" to mapOf("late_minutes" to lateMinutes(booking, at)?.toDouble()), "settings" to settings())
        return Filled(trees, answers + facts, booking, today)
    }

    /** Every form this job needs is on the phone, so it can be done without signal. */
    fun readyOffline(job: Job): Boolean =
        job.versions["inspection"] != null && job.versions.values.filterNotNull().all { form(it) != null }

    private fun write(o: JsonObject) = writeAtomically(file, o.toString().toByteArray())
}

/** Minutes from the booked time to [at] (0 when early; null without a booked time), as the server counts. */
fun lateMinutes(booking: Map<String, Any?>, at: java.time.Instant): Int? {
    val day = booking["inspection_date"] as? String ?: return null
    val time = booking["inspection_time"] as? String ?: return null
    val booked = runCatching { java.time.LocalDateTime.parse("${day}T$time").atZone(IST).toInstant() }.getOrNull() ?: return null
    // rounded to the nearest minute like the server's round() (15 min 40 s = 16), not cut to 15
    val minutes = java.math.BigDecimal(java.time.Duration.between(booked, at).seconds)
        .divide(java.math.BigDecimal(60), 0, java.math.RoundingMode.HALF_EVEN).toInt()
    return minutes.coerceAtLeast(0)
}

private fun JsonObject.obj(k: String): JsonObject = this[k] as? JsonObject ?: JsonObject(emptyMap())
