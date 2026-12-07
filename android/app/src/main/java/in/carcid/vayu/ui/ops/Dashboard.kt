package `in`.carcid.vayu.ui.ops

import `in`.carcid.vayu.core.ops.DashSummary
import `in`.carcid.vayu.core.ops.VolumeRow
import `in`.carcid.vayu.core.api.initials

import `in`.carcid.vayu.ui.components.SoftButton
import `in`.carcid.vayu.ui.components.Avatar
import `in`.carcid.vayu.core.ops.a
import `in`.carcid.vayu.core.ops.o
import kotlinx.serialization.json.JsonObject
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.semantics.Role
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.clickable
import android.content.Intent
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.IosShare
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.foundation.selection.selectable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import `in`.carcid.vayu.core.ops.rows
import `in`.carcid.vayu.core.s
import `in`.carcid.vayu.core.writeAtomically
import `in`.carcid.vayu.ui.components.Segmented
import `in`.carcid.vayu.ui.components.VayuTopBar
import `in`.carcid.vayu.ui.expert.SingleChoice
import `in`.carcid.vayu.core.forms.Option
import `in`.carcid.vayu.ui.theme.Vayu
import java.io.File
import kotlinx.coroutines.launch
import java.time.LocalDate

private val SPLITS = listOf("type" to "Type", "city" to "City", "expert" to "Expert", "stage" to "Stage")
private val DAY = java.time.format.DateTimeFormatter.ofPattern("d MMM", java.util.Locale.ENGLISH)

/** "2026-W46" -> "9 Nov" (the week's Monday), "2026-11" -> "Nov 2026", "2026-11-24" -> "24 Nov". */
fun periodLabel(p: String): String = runCatching {
    val day = java.time.format.DateTimeFormatter.ofPattern("d MMM", java.util.Locale.ENGLISH)
    when {
        "-W" in p -> LocalDate.parse(p + "-1", java.time.format.DateTimeFormatter.ISO_WEEK_DATE).format(day)
        p.length == 7 -> java.time.YearMonth.parse(p).format(java.time.format.DateTimeFormatter.ofPattern("MMM yyyy", java.util.Locale.ENGLISH))
        else -> LocalDate.parse(p).format(day)
    }
}.getOrDefault(p)

/** The periods, as on the web (beta #8): Today, 7 days, 30 days, This month (from the 1st), Custom. */
val PERIODS = listOf("Today", "7 days", "30 days", "This month", "Custom")

/** The dates of period [choice] ([custom] for Custom; the last 30 days until one is picked). */
fun dashPeriod(choice: Int, today: LocalDate, custom: Pair<LocalDate, LocalDate>? = null): Pair<LocalDate, LocalDate> = when (choice) {
    0 -> today to today
    1 -> today.minusDays(6) to today
    3 -> today.withDayOfMonth(1) to today
    4 -> custom ?: (today.minusDays(29) to today)
    else -> today.minusDays(29) to today
}

/** "17–23 Nov" (one day: "24 Nov"). */
fun rangeLabel(a: LocalDate, b: LocalDate): String =
    if (a == b) a.format(DAY) else if (a.month == b.month) "${a.dayOfMonth}–${b.format(DAY)}" else "${a.format(DAY)} – ${b.format(DAY)}"

/** The change against the period before, coloured by whether more is better. */
data class Change(val text: String, val good: Boolean?)

fun change(now: Double?, before: Double?, unit: String = "", moreIsBetter: Boolean = true): Change {
    if (now == null || before == null) return Change("—", null)
    val d = now - before
    if (kotlin.math.abs(d) < 0.5) return Change("same", null)
    val n = "%.0f".format(kotlin.math.abs(d))
    return Change("${if (d > 0) "↑" else "↓"} $n$unit", (d > 0) == moreIsBetter)
}

/**
 * The phone dashboard (approved prototypes): Mine / All, then Today / 7 days / 30 days / This month / Custom; Bookings and On site tiles with
 * the change against the period before (each opens the matching bookings); bookings per day;
 * a split by type, city, expert or stage; experts with their problems.
 */
@Composable
fun DashboardScreen(env: OpsEnv, needs: Int, onBell: () -> Unit, onProfile: () -> Unit, onOpenList: (Map<String, String>) -> Unit,
                    bottomBar: @Composable () -> Unit) {
    val ctx = LocalContext.current
    var choice by rememberSaveable { mutableStateOf(1) }
    var custom by rememberSaveable { mutableStateOf<String?>(null) }      // "from/to", ISO dates
    var picking by remember { mutableStateOf(false) }
    // Mine = bookings whose Lead owner is me (beta #9): Ops only, starting on their own; Admin always sees all
    var mine by rememberSaveable { mutableStateOf(env.me.role == "ops") }
    var split by rememberSaveable { mutableStateOf("type") }
    var allExperts by rememberSaveable { mutableStateOf(false) }
    val (from, to) = dashPeriod(choice, env.today(), custom?.split("/")?.let { LocalDate.parse(it[0]) to LocalDate.parse(it[1]) })
    val days = java.time.temporal.ChronoUnit.DAYS.between(from, to) + 1
    val own = if (mine) "&mine=1" else ""
    val load = rememberLoad(env, "dashboards/summary?date_from=$from&date_to=$to$own")
    val sum = DashSummary.from(load.value?.data)
    val now = sum?.period; val before = sum?.previous
    // a week or less: a bar a day; longer: a bar a week
    val perDay = rememberLoad(env, if (days == 1L) null else "dashboards/volume?group=${if (days <= 7) "day" else "week"}&by=stage&date_from=$from&date_to=$to$own")
        .value?.data?.rows().orEmpty().let(VolumeRow::list)
    val splitRows = VolumeRow.list(rememberLoad(env, "dashboards/volume?group=month&by=$split&date_from=$from&date_to=$to$own").value?.data?.rows().orEmpty())
    // a tile's list: the same bookings as its number (Mine too)
    val dates = mapOf("date_from" to from.toString(), "date_to" to to.toString()) + (if (mine) mapOf("mine" to "1") else emptyMap())
    // arrived late / too quick only for those who may see timing flags (the server leaves them out too)
    val timing = env.can("bookings.review_timing")
    fun n(v: Number?) = v?.toDouble()
    fun label(k: String) = when (split) {
        "type" -> env.labels.type(k); "city" -> env.labels.city(k); "expert" -> env.labels.person(k.toIntOrNull()).ifBlank { "Unassigned" }
        else -> STAGE_WORDS[k] ?: k
    }.ifBlank { "—" }
    val exportScope = androidx.compose.runtime.rememberCoroutineScope()
    Column(Modifier.fillMaxSize().background(Vayu.colors.bg)) {
        VayuTopBar("Dashboard", env.me.initials, bellCount = needs, onBell = onBell, onProfile = onProfile) {
            if (env.can("dashboards.export")) IconButton(onClick = { exportScope.launch {
                val f = File(File(ctx.cacheDir, "reports").apply { mkdirs() }, "vayu-$from-$to-by-$split.csv")
                // built and written off the main thread (fsync can stall a cheap phone)
                kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { writeAtomically(f, ("$split,count\n" + splitRows.groupBy { it.key }.map { (k, r) -> k to r.sumOf { it.count } }
                    .sortedByDescending { it.second }.joinToString("\n") { (k, n) ->
                        listOf(label(k), "$n").joinToString(",") { v -> "\"" + v.replace("\"", "\"\"").let { if (it.firstOrNull() in setOf('=', '+', '-', '@', '\t', '\r', '\n')) "'$it" else it } + "\"" }
                    }).toByteArray()) }
                val uri = FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", f)
                ctx.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/csv").putExtra(Intent.EXTRA_STREAM, uri)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), "Share the numbers"))
            } }) { Icon(Icons.Outlined.IosShare, contentDescription = "Share as a spreadsheet", tint = Vayu.colors.ink) }
        }
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)) {
            OfflineNote(load.value)
            Spacer(Modifier.height(12.dp))
            if (env.me.role == "ops") {
                Segmented(listOf("Mine", "All"), if (mine) 0 else 1, { mine = it == 0; allExperts = false })
                Spacer(Modifier.height(10.dp))
            }
            PeriodChips(choice, custom?.let { c -> c.split("/").let { rangeLabel(LocalDate.parse(it[0]), LocalDate.parse(it[1])) } }) {
                if (it == 4) picking = true else { choice = it; allExperts = false }
            }
            if (picking) RangePick(from to to, env.today(), { a, b -> custom = "$a/$b"; choice = 4; allExperts = false; picking = false }) { picking = false }
            Text("${rangeLabel(from, to)} · vs ${rangeLabel(from.minusDays(days), from.minusDays(1))}", fontSize = 13.sp, color = Vayu.colors.muted,
                modifier = Modifier.padding(top = 8.dp))
            if (sum == null) { Text(load.error ?: "Loading…", color = Vayu.colors.muted, modifier = Modifier.padding(vertical = 20.dp)); return@Column }

            Section("Bookings")
            Tiles(listOf(
                TileData("Bookings", (now?.bookings?.toString() ?: ""), change(n(now?.bookings), n(before?.bookings))) { onOpenList(dates) },
                TileData("Completed", (now?.completed?.toString() ?: ""), change(n(now?.completed), n(before?.completed))) { onOpenList(dates + ("stage" to "completed")) },
                TileData("Completion", n(now?.completionRate)?.let { "${it.toInt()}%" } ?: "—",
                    change(n(now?.completionRate), n(before?.completionRate), " pts")) { onOpenList(dates + ("stage" to "completed")) },
                TileData("Cancelled", (now?.cancelled?.toString() ?: ""), change(n(now?.cancelled), n(before?.cancelled), moreIsBetter = false)) { onOpenList(dates + ("stage" to "cancelled")) },
            ))
            Section("On site")
            Tiles(listOf(
                TileData("Avg time", n(now?.avgMinutes)?.let { fmtMinutes(it.toInt()) } ?: "—",
                    change(n(now?.avgMinutes), n(before?.avgMinutes), " min").copy(good = null)) { onOpenList(dates + ("stage" to "completed")) },
            ) + if (!timing) emptyList() else listOf(
                TileData("On time", n(now?.onTime)?.let { "${it.toInt()}%" } ?: "—", change(n(now?.onTime), n(before?.onTime), " pts")) { onOpenList(dates) },
                TileData("Arrived late", (now?.late?.toString() ?: ""), change(n(now?.late), n(before?.late), moreIsBetter = false),
                    bad = (n(now?.late) ?: 0.0) > 0) { onOpenList(dates + ("timing" to "late")) },
                TileData("Too quick", (now?.quick?.toString() ?: ""), change(n(now?.quick), n(before?.quick), moreIsBetter = false),
                    bad = (n(now?.quick) ?: 0.0) > 0) { onOpenList(dates + ("timing" to "quick")) },
            ))

            if (days > 1) {
                Section(if (days <= 7) "Bookings per day" else "Bookings per week")
                val totals = perDay.groupBy { it.period }.map { (p, r) -> p to r.sumOf { it.count } }.sortedBy { it.first }
                // every day of the period shows, a quiet one as 0
                val bars = if (days <= 7) (0 until days.toInt()).map { i -> from.plusDays(i.toLong()).let { d -> d.dayOfWeek.name.take(3).lowercase().replaceFirstChar { it.uppercase() } to (totals.firstOrNull { it.first == d.toString() }?.second ?: 0) } }
                    else totals.map { periodLabel(it.first) to it.second }
                Bars(bars)
            }

            Section("Split by")
            SingleChoice("Split by", SPLITS.map { Option(it.first, it.second, false, null) }, split, false, { if (it != null) split = it as String })
            val parts = splitRows.groupBy { it.key }.map { (k, r) -> k to r.sumOf { it.count } }.sortedByDescending { it.second }
            val total = parts.sumOf { it.second }.coerceAtLeast(1); val top = (parts.maxOfOrNull { it.second } ?: 0).coerceAtLeast(1)
            Column(Modifier.padding(top = 12.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                parts.forEach { (k, n) ->
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(label(k), color = Vayu.colors.ink, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                            Text("$n", fontWeight = FontWeight.Bold, color = Vayu.colors.ink, fontSize = 14.sp)
                            Text("${100 * n / total}%", color = Vayu.colors.muted, fontSize = 13.sp, modifier = Modifier.widthIn(min = 36.dp))
                        }
                        Box(Modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp)).background(Vayu.colors.line)) {
                            Box(Modifier.fillMaxWidth(n.toFloat() / top).height(8.dp).clip(RoundedCornerShape(4.dp)).background(Vayu.colors.ink))
                        }
                    }
                }
                if (parts.isEmpty()) Text("Nothing in this period yet.", color = Vayu.colors.muted)
            }

            val experts = sum.byExpert
            if (experts.isNotEmpty()) {
                Section("By expert")
                (if (allExperts) experts else experts.take(5)).forEach { e ->
                    val id = e.expert; val name = env.labels.person(id)
                    Row(Modifier.fillMaxWidth().heightIn(min = 60.dp).clickable(role = Role.Button) { onOpenList(dates + ("expert" to "$id")) }.padding(vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Avatar(initials(name), size = 36)
                        Column(Modifier.weight(1f)) {
                            Text(name, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Text(listOfNotNull("${e.bookings ?: ""} booking${if (e.bookings == 1) "" else "s"}", e.onTime?.let { "$it% on time" })
                                .joinToString(" · "), fontSize = 13.sp, color = Vayu.colors.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                        if (timing) {
                            e.late?.takeIf { it > 0 }?.let { Badge("$it late") }
                            e.quick?.takeIf { it > 0 }?.let { Badge("$it quick") }
                        }
                    }
                    HorizontalDivider(color = Vayu.colors.line)
                }
                if (experts.size > 5) SoftButton(if (allExperts) "Show fewer" else "Show all ${experts.size} experts", { allExperts = !allExperts },
                    Modifier.fillMaxWidth().padding(top = 8.dp))
            }
            Spacer(Modifier.height(24.dp))
        }
        bottomBar()
    }
}

/**
 * The periods in one row that scrolls sideways (approved prototype); the right edge fades while more
 * chips are past it. Custom shows the range it holds.
 */
@Composable
private fun PeriodChips(choice: Int, customLabel: String?, onPick: (Int) -> Unit) {
    val scroll = rememberScrollState()
    Box {
        Row(Modifier.horizontalScroll(scroll), horizontalArrangement = Arrangement.spacedBy(8.dp)) { PeriodChipList(choice, customLabel, onPick) }
        if (scroll.canScrollForward) Box(Modifier.matchParentSize()) {
            Box(Modifier.align(Alignment.CenterEnd).fillMaxHeight().width(40.dp)
                .background(androidx.compose.ui.graphics.Brush.horizontalGradient(listOf(androidx.compose.ui.graphics.Color.Transparent, Vayu.colors.bg))))
        }
    }
}

@Composable
private fun PeriodChipList(choice: Int, customLabel: String?, onPick: (Int) -> Unit) {
    PERIODS.forEachIndexed { i, label ->
        val on = i == choice
        Text(if (i == 4 && on && customLabel != null) customLabel else label, fontSize = 14.sp, maxLines = 1,
            fontWeight = if (on) FontWeight.SemiBold else FontWeight.Normal,
            color = if (on) Vayu.colors.onPrimary else Vayu.colors.ink2,
            modifier = Modifier.clip(RoundedCornerShape(18.dp)).background(if (on) Vayu.colors.primary else Vayu.colors.soft)
                .selectable(selected = on, role = Role.Tab) { onPick(i) }.padding(horizontal = 14.dp, vertical = 8.dp))
    }
}

/** Pick a from–to range (nothing after today; at most a year, as the server allows). */
@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
private fun RangePick(initial: Pair<LocalDate, LocalDate>, today: LocalDate, onPick: (LocalDate, LocalDate) -> Unit, onDismiss: () -> Unit) {
    val utc = java.time.ZoneOffset.UTC
    fun ms(d: LocalDate) = d.atStartOfDay(utc).toInstant().toEpochMilli()
    fun day(ms: Long) = java.time.Instant.ofEpochMilli(ms).atZone(utc).toLocalDate()
    val state = androidx.compose.material3.rememberDateRangePickerState(ms(initial.first), ms(initial.second),
        selectableDates = object : androidx.compose.material3.SelectableDates {
            override fun isSelectableDate(utcTimeMillis: Long) = !day(utcTimeMillis).isAfter(today)
            override fun isSelectableYear(year: Int) = year <= today.year
        })
    val a = state.selectedStartDateMillis?.let(::day); val b = state.selectedEndDateMillis?.let(::day)
    val ok = a != null && b != null && java.time.temporal.ChronoUnit.DAYS.between(a, b) < 366
    val colors = androidx.compose.material3.DatePickerDefaults.colors(containerColor = Vayu.colors.bg)
    androidx.compose.material3.DatePickerDialog(onDismissRequest = onDismiss, colors = colors,
        confirmButton = { androidx.compose.material3.TextButton({ if (a != null && b != null) onPick(a, b) }, enabled = ok) { Text("Apply") } },
        dismissButton = { androidx.compose.material3.TextButton(onDismiss) { Text("Cancel") } }) {
        androidx.compose.material3.DateRangePicker(state, colors = colors, showModeToggle = false, modifier = Modifier.weight(1f))
    }
}

private class TileData(val label: String, val value: String, val change: Change, val bad: Boolean = false, val onClick: () -> Unit)

/** Two tiles a row; a red one is a problem. Each opens the bookings behind its number. */
@Composable
private fun Tiles(tiles: List<TileData>) = Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
    tiles.chunked(2).forEach { row ->
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            row.forEach { t ->
                Column(Modifier.weight(1f).heightIn(min = 92.dp).clip(RoundedCornerShape(14.dp)).background(if (t.bad) Vayu.colors.badTint else Vayu.colors.soft)
                    .clickable(role = Role.Button, onClick = t.onClick).padding(horizontal = 14.dp, vertical = 12.dp)
                    .semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text(t.label, fontSize = 13.sp, color = if (t.bad) Vayu.colors.bad else Vayu.colors.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(t.value, fontSize = 26.sp, lineHeight = 30.sp, fontWeight = FontWeight.Bold, color = if (t.bad) Vayu.colors.bad else Vayu.colors.ink, maxLines = 1)
                    Text(t.change.text, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, maxLines = 1,
                        color = when (t.change.good) { true -> Vayu.colors.ok; false -> Vayu.colors.bad; null -> Vayu.colors.muted })
                }
            }
            if (row.size == 1) Spacer(Modifier.weight(1f))
        }
    }
}

/** Plain bars with their counts above and labels below; the last (now) is dark. */
@Composable
private fun Bars(bars: List<Pair<String, Int>>) {
    val top = (bars.maxOfOrNull { it.second } ?: 0).coerceAtLeast(1)
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Vayu.colors.soft).padding(14.dp)
        .semantics { contentDescription = "Bookings: " + bars.joinToString { "${it.first} ${it.second}" } }) {
        Row(Modifier.fillMaxWidth().height(120.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.Bottom) {
            bars.forEachIndexed { i, (_, n) ->
                Column(Modifier.weight(1f).fillMaxHeight(), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Bottom) {
                    Text("$n", fontSize = 11.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink2)
                    Box(Modifier.padding(top = 4.dp).fillMaxWidth().fillMaxHeight(0.82f * n / top + 0.02f).clip(RoundedCornerShape(5.dp))
                        .background(if (i == bars.lastIndex) Vayu.colors.ink else Vayu.colors.line2))
                }
            }
        }
        Row(Modifier.fillMaxWidth().padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            bars.forEach { (l, _) -> Text(l, fontSize = 11.sp, color = Vayu.colors.muted, textAlign = TextAlign.Center, maxLines = 1, modifier = Modifier.weight(1f)) }
        }
    }
}

@Composable
private fun Badge(text: String) = Text(text, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.bad, maxLines = 1, softWrap = false,
    modifier = Modifier.clip(RoundedCornerShape(11.dp)).background(Vayu.colors.badTint).padding(horizontal = 8.dp, vertical = 2.dp))
