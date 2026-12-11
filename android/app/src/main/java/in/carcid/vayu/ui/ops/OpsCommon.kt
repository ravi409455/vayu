package `in`.carcid.vayu.ui.ops

import androidx.compose.runtime.collectAsState
import `in`.carcid.vayu.core.ops.allPages
import `in`.carcid.vayu.core.ops.ListItem
import `in`.carcid.vayu.core.ops.Person
import `in`.carcid.vayu.core.ops.Booking
import kotlinx.coroutines.async
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.core.api.Me
import `in`.carcid.vayu.core.ops.Loaded
import `in`.carcid.vayu.core.ops.OpsData
import `in`.carcid.vayu.core.ops.o
import `in`.carcid.vayu.core.ops.rows
import `in`.carcid.vayu.core.s
import `in`.carcid.vayu.ui.components.OfflineStrip
import `in`.carcid.vayu.ui.components.StatusDot
import `in`.carcid.vayu.ui.components.Tone
import `in`.carcid.vayu.ui.expert.dayLabel
import `in`.carcid.vayu.ui.expert.time12
import `in`.carcid.vayu.ui.theme.Vayu
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

/** A booking as the Ops screens read it (BookingSerializer). */
@androidx.compose.runtime.Immutable
class Bk(val o: JsonObject) {
    /** The reply, decoded once (R-11); a reply that isn't a booking reads as empty. */
    val t: Booking = Booking.from(o) ?: Booking()
    val id get() = t.id
    val code get() = t.bookingId
    val stage get() = t.stage
    val type get() = t.inspectionType
    val expert: Int? get() = t.assignedExpert
    val answers get() = t.answers
    val rowVersion: Int get() = t.rowVersion
    val conflict get() = t.conflict
    /** The phone's clock wasn't checked against the server that day: the times it stamped may be off (F-222). */
    val unverifiedTime get() = t.unverifiedTime
    fun a(k: String) = answers.s(k)
    val customer get() = a("customer_name")
    val phone get() = a("customer_phone")
    val date get() = a("inspection_date").take(10)
    val time get() = a("inspection_time").take(5)
    val typeRejected: String? get() = t.alerts.firstOrNull { it.code == "TYPE_CHANGE_REJECTED" }?.detail
    val live get() = stage !in setOf("completed", "cancelled")
    /** The stage as people say it: in progress before Start inspection is "checked_in" (web: stageKey). */
    val stageKey: String get() = if (stage == "in_progress" && t.beganAt == null) "checked_in" else stage
    /** Arrived late / too quick; only Admin and Ops get "timing" (web: timingFlags). */
    val flags: List<TimingFlag> get() {
        val m = t.timing ?: return emptyList()
        fun n(v: Int?) = v?.toString().orEmpty()
        return listOfNotNull(
            TimingFlag("late", "Arrived ${fmtMinutes(m.lateMinutes)} late", "Limit: check in within ${n(m.graceMinutes)} min of the booked time.",
                m.lateReviewedBy.orEmpty(), m.lateReviewedAt.orEmpty(), "Arrived late").takeIf { m.late },
            TimingFlag("quick", "Took ${fmtMinutes(m.durationMinutes)} (min ${n(m.minMinutes)})", "Limit: take at least ${n(m.minMinutes)} min.",
                m.quickReviewedBy.orEmpty(), m.quickReviewedAt.orEmpty(), "Too quick").takeIf { m.quick })
    }
}

/** One timing problem on a job; [reviewedAt] blank until someone marks it reviewed; [short] is its pill. */
data class TimingFlag(val flag: String, val words: String, val limit: String, val reviewedBy: String, val reviewedAt: String,
                      val short: String = words)

/** 40 -> "40 min", 125 -> "2 h 5 min", 7125 -> "4 days 22 h" (web: fmtMinutes). */
fun fmtMinutes(m: Int?): String = when {
    m == null -> "—"
    m < 60 -> "$m min"
    m < 24 * 60 -> "${m / 60} h" + if (m % 60 != 0) " ${m % 60} min" else ""
    else -> { val d = m / 1440; val h = m % 1440 / 60; "$d day${if (d == 1) "" else "s"}" + if (h != 0) " $h h" else "" }
}

/** How long Ops have waited for his answer: "just now", "25 min", "2 h 5 min". */
fun waited(since: String?, now: java.time.Instant): String {
    val m = instantOf(since)?.let { java.time.Duration.between(it, now).toMinutes().toInt() }?.coerceAtLeast(0) ?: return "—"
    return if (m < 1) "just now" else fmtMinutes(m)
}

/** How long before the visit a deny came: "2 h 22 min before the visit", "after the visit time";
 *  null without a slot. The slot is India time. */
fun beforeVisit(at: String, date: String, time: String): String? {
    val visit = runCatching { java.time.LocalDateTime.parse("${date}T$time").atZone(java.time.ZoneId.of("Asia/Kolkata")).toInstant() }.getOrNull() ?: return null
    val m = instantOf(at)?.let { java.time.Duration.between(it, visit).toMinutes().toInt() } ?: return null
    return if (m > 0) "${fmtMinutes(m)} before the visit" else "after the visit time"
}

/** The Assign list's note on an expert who denied: "Denied this at 10:42 am", or "on Mon 23 Nov, 9:15 am". */
fun deniedAt(iso: String, today: LocalDate): String {
    val stamp = `in`.carcid.vayu.ui.expert.whenStamp(iso, today)
    return if (stamp.startsWith("Today, ")) "Denied this at ${stamp.removePrefix("Today, ")}" else "Denied this on $stamp"
}

/**
 * The expert's answer on an assigned booking, beside its stage (web: lib/answer.ts, the same words):
 * "Waiting for answer · 25 min" (amber) or "Accepted 10:05 am" (green); null when not asked.
 */
fun answerChip(b: Bk, now: java.time.Instant = java.time.Instant.now()): Pair<String, Tone>? = when {
    b.stage != "assigned" -> null
    b.t.answer?.state == "needed" -> "Waiting for answer · ${waited(b.t.answer.since, now)}" to Tone.WARN
    b.t.answer?.state == "accepted" ->
        ("Accepted " + instantOf(b.t.answer.at)?.atZone(ZoneId.systemDefault())?.let { `in`.carcid.vayu.ui.clockOf(it) }.orEmpty()).trim() to Tone.OK
    else -> null
}

/** One set of short words for a booking's stage, the same as the web app's. */
val STAGE_WORDS = linkedMapOf("draft" to "Unassigned", "assigned" to "Assigned", "checked_in" to "Checked in", "in_progress" to "In progress",
    "submitted" to "Uploading", "completed" to "Completed", "cancelled" to "Cancelled")

fun opsStatus(b: Bk): Pair<String, Tone> = when {
    b.conflict.isNotEmpty() -> "Conflict" to Tone.BAD
    b.stage == "draft" -> "Unassigned" to Tone.WARN
    b.stage == "assigned" -> "Assigned" to Tone.NEUTRAL
    b.stageKey == "checked_in" -> "Checked in" to Tone.OK
    b.stage == "in_progress" -> "In progress" to Tone.INFO
    b.stage == "submitted" -> "Uploading" to Tone.WARN
    b.stage == "completed" -> "Completed" to Tone.OK
    else -> "Cancelled" to Tone.BAD
}

/** Names for keys: cities, car models, types, people. Loaded once, kept for offline. */
@androidx.compose.runtime.Immutable
class Labels(val cities: Map<String, String> = emptyMap(), val cars: Map<String, String> = emptyMap(),
             val types: List<Triple<String, String, Boolean>> = emptyList(), val people: List<Person> = emptyList(),
             /** Master lists that take typed answers too (Admin's "Allow typed answers"). */
             val typedLists: Set<String> = emptySet()) {
    fun city(k: String) = cities[k] ?: k
    fun car(k: String) = cars[k] ?: k
    // a type that's no longer offered still reads as words ("ev" -> "EV", "used_car" -> "Used car")
    fun type(k: String) = types.firstOrNull { it.first == k }?.second
        ?: if (k.length <= 3) k.uppercase() else k.replace('_', ' ').replaceFirstChar { it.uppercase() }
    fun person(id: Int?) = people.firstOrNull { it.id == id }?.shown ?: if (id == null) "" else "#$id"
    val experts get() = people.filter { it.role == "expert" && it.isActive }
    fun byUsername(u: String) = people.firstOrNull { it.username == u }?.name?.ifBlank { null } ?: u

    /** The server's "Type change to pdi rejected: expert started ev" in words, with type names. */
    fun typeRejected(detail: String): String {
        val m = Regex("Type change to (\\S+) rejected: expert started (\\S+)").find(detail) ?: return detail
        return "The expert had already started a ${type(m.groupValues[2])} inspection, so your change to ${type(m.groupValues[1])} wasn't applied."
    }

    companion object {
        private fun typedLists(rows: List<kotlinx.serialization.json.JsonObject>) = rows.filter {
            (it["allow_typed"] as? kotlinx.serialization.json.JsonPrimitive)?.content == "true"
        }.mapNotNull { (it["key"] as? kotlinx.serialization.json.JsonPrimitive)?.content }.toSet()

        /** The names as last saved on this phone (read in the background), to show at once. */
        suspend fun saved(data: OpsData): Labels = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            fun list(k: String) = ListItem.list(data.saved("master-lists/$k/items")?.data?.rows().orEmpty()).associate { it.key to it.label }
            Labels(list("city"), list("car_make_model"),
                ListItem.list(data.saved("inspection-types")?.data?.rows().orEmpty()).map { Triple(it.key, it.label, it.available) },
                Person.list(data.saved("users")?.data?.rows().orEmpty()), typedLists(data.saved("master-lists")?.data?.rows().orEmpty()))
        }

        suspend fun load(data: OpsData): Labels {
            // failures count as empty; cancellation is never swallowed (ApiError only)
            suspend fun <T> soft(empty: T, f: suspend () -> T): T = try { f() } catch (e: ApiError) { empty }
            suspend fun list(k: String) = soft(emptyMap()) { ListItem.list(data.load("master-lists/$k/items").data.rows()).associate { it.key to it.label } }
            // all four at once: the wait is the slowest one, not the sum
            return kotlinx.coroutines.coroutineScope {
                val types = async { soft(emptyList()) { ListItem.list(data.load("inspection-types").data.rows()).map { Triple(it.key, it.label, it.available) } } }
                val people = async { soft(emptyList()) { Person.list(data.load(allPages("users")).data.rows()) } }
                val cities = async { list("city") }; val cars = async { list("car_make_model") }
                val typed = async { soft(emptySet()) { typedLists(data.load("master-lists").data.rows()) } }
                Labels(cities.await(), cars.await(), types.await(), people.await(), typed.await())
            }
        }
    }
}

/** Everything an Ops screen needs from around it. */
data class OpsEnv(val me: Me, val data: OpsData, val labels: Labels, val today: () -> LocalDate,
             /** Bump to reload every screen (Refresh, after a change). */
             val tick: Int, val refresh: () -> Unit, val say: (String) -> Unit,
             /** Where screens' loads live (OpsModel); null only in tests that draw one screen alone. */
             val loads: OpsLoads? = null,
             /** Where changes run (OpsModel's scope); a screen drawn alone in a test gets its own. */
             val actions: OpsActions = OpsActions(data, kotlinx.coroutines.MainScope(), refresh, say)) {
    fun can(p: String) = me.can(p)
}

/** Load [path] (again whenever [tick] changes); null while the first load runs. */
@Composable
fun rememberLoad(env: OpsEnv, path: String?): State<Loaded?, String?> {
    env.loads?.let { loads ->
        if (path == null) return State(null, null)
        val flow = androidx.compose.runtime.remember(path, env.tick) { loads.get(path, env.tick) }
        return flow.collectAsState().value
    }
    var error by androidx.compose.runtime.remember(path) { mutableStateOf<String?>(null) }
    // the saved copy shows first (read in the background, not while the screen draws) while the
    // fresh one loads; "offline" only once loading fails
    val loaded by produceState<Loaded?>(null, path, env.tick) {
        if (path == null) return@produceState
        if (value == null) kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { env.data.saved(path) }
            ?.let { if (value == null) value = it.copy(offline = false) }
        try { value = env.data.load(path); error = null } catch (e: ApiError) { error = e.message }
    }
    return State(loaded, error)
}

data class State<A, B>(val value: A, val error: B)

fun asOf(ms: Long): String = Instant.ofEpochMilli(ms).atZone(ZoneId.systemDefault()).toLocalTime().let { "%d:%02d".format(it.hour, it.minute) }

/** The always-visible offline strip of an Ops screen. */
@Composable
fun OfflineNote(l: Loaded?) {
    if (l?.offline == true) Box(Modifier.padding(top = 10.dp)) { OfflineStrip("Offline · as of ${asOf(l.savedAt)}. Changes need signal.") }
}

@Composable
fun SubHeader(title: String, sub: String? = null, onBack: () -> Unit, actions: @Composable () -> Unit = {}) {
    Row(Modifier.fillMaxWidth().padding(start = 6.dp, end = 6.dp, top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Outlined.ArrowBack, contentDescription = "Back", tint = Vayu.colors.ink) }
        Column(Modifier.weight(1f)) {
            if (sub != null) Text(sub, fontSize = 13.sp, color = Vayu.colors.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        actions()
    }
    Text(title, fontSize = 26.sp, lineHeight = 32.sp, fontWeight = FontWeight.Bold, color = Vayu.colors.ink,
        modifier = Modifier.padding(horizontal = 20.dp, vertical = 4.dp))
}

@Composable
fun Section(text: String) = Text(text.uppercase(), fontSize = 12.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.7.sp,
    color = Vayu.colors.muted, modifier = Modifier.padding(top = 22.dp, bottom = 4.dp))

/** One booking row: time (or day), customer, a sub line, status or an action. */
@Composable
fun BookingRow(b: Bk, detail: String, today: LocalDate, onOpen: () -> Unit,
               /** the "Denied" chip of a booking a deny sent back */ denied: (@Composable () -> Unit)? = null,
               trailing: (@Composable () -> Unit)? = null) {
    val lead = if (b.date.isEmpty() || b.date == today.toString()) b.time else runCatching { LocalDate.parse(b.date).let { "${it.dayOfMonth} ${it.month.name.take(3).lowercase().replaceFirstChar(Char::uppercase)}" } }.getOrDefault("")
    Column(Modifier.fillMaxWidth().clickable(role = Role.Button, onClick = onOpen)) {
        Column(Modifier.fillMaxWidth().padding(vertical = 10.dp)) {
            // line 1: time, the name ("…" if long) and the status or button, all on one centre line;
            // line 2: the booking ID, never cut; line 3: type · who or where
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(lead, modifier = Modifier.width(48.dp), fontWeight = FontWeight.Bold, fontSize = 14.sp, color = Vayu.colors.ink2, maxLines = 1, softWrap = false)
                Text(b.customer.ifBlank { b.code }, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink, maxLines = 1,
                    overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                trailing?.invoke() ?: opsStatus(b).let { StatusDot(it.first, it.second) }
            }
            Column(Modifier.padding(start = 60.dp)) {
                Text(b.code, fontSize = 13.sp, fontWeight = FontWeight.Medium, color = Vayu.colors.ink2)
                if (detail.isNotBlank()) Text(detail, fontSize = 13.sp, color = Vayu.colors.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (denied != null && b.t.lastDeny != null && b.stage == "draft") Box(Modifier.padding(top = 4.dp)) { denied() }
                answerChip(b)?.let { (text, tone) ->
                    Text(text, fontSize = 13.sp, color = if (tone == Tone.OK) Vayu.colors.ok else Vayu.colors.warn, maxLines = 1)
                }
            }
        }
        HorizontalDivider(color = Vayu.colors.line)
    }
}

/** A small pill button; locked (with a padlock) when offline or not allowed. */
@Composable
fun PillButton(text: String, enabled: Boolean, onClick: () -> Unit) {
    Row(Modifier.heightIn(min = 36.dp).clip(RoundedCornerShape(18.dp)).background(if (enabled) Vayu.colors.primary else Vayu.colors.soft)
        .clickable(enabled = enabled, role = Role.Button, onClick = onClick).padding(horizontal = 14.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
        if (!enabled) Icon(Icons.Outlined.Lock, contentDescription = null, tint = Vayu.colors.muted, modifier = Modifier.size(14.dp))
        Text(text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = if (enabled) Vayu.colors.onPrimary else Vayu.colors.muted)
    }
}

/** "Today, 3:30 pm". */
fun slot(b: Bk, today: LocalDate) = listOf(dayLabel(b.date, today), time12(b.time)).filter { it.isNotEmpty() }.joinToString(", ")

/** A readable answer value for lists and rows. */
fun shown(v: Any?): String = when (v) {
    null -> "—"
    is Boolean -> if (v) "Yes" else "No"
    // ponytail: no comma under 10,000, so a year reads 2022 (47,000 km still gets one)
    is Double -> if (v % 1.0 != 0.0) v.toString() else if (kotlin.math.abs(v) < 10_000) v.toLong().toString() else "%,d".format(v.toLong())
    is List<*> -> if (v.all { it is String && it.length == 36 }) "${v.size} file${if (v.size == 1) "" else "s"}" else v.joinToString(", ")
    is Map<*, *> -> { val lat = v["lat"] as? Number; val lng = v["lng"] as? Number
        if (lat != null && lng != null) "%.4f, %.4f".format(lat.toDouble(), lng.toDouble()) else v.toString() }
    else -> v.toString()
}

fun JsonObject.int(k: String): Int? = (this[k] as? JsonPrimitive)?.contentOrNull?.toIntOrNull()
