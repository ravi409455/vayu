package `in`.carcid.vayu.ui.expert

import androidx.compose.ui.res.vectorResource
import androidx.compose.foundation.text.TextAutoSize
import `in`.carcid.vayu.ui.noteRows
import `in`.carcid.vayu.ui.noticeRows
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Directions
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import `in`.carcid.vayu.core.api.Me
import `in`.carcid.vayu.core.draft.Draft
import `in`.carcid.vayu.core.sync.Job
import `in`.carcid.vayu.ui.components.Banner
import `in`.carcid.vayu.ui.components.SoftButton
import androidx.compose.runtime.remember
import `in`.carcid.vayu.ui.components.ExpertBottomBar
import `in`.carcid.vayu.ui.components.ExpertTab
import `in`.carcid.vayu.ui.components.OfflineStrip
import `in`.carcid.vayu.ui.components.PrimaryButton
import `in`.carcid.vayu.ui.components.Segmented
import `in`.carcid.vayu.ui.components.SoftField
import `in`.carcid.vayu.ui.components.StatusDot
import `in`.carcid.vayu.ui.components.Tone
import `in`.carcid.vayu.ui.components.VayuTopBar
import `in`.carcid.vayu.ui.theme.Vayu
import kotlinx.coroutines.launch
import java.net.URLEncoder
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

/** What the expert's home shows: the synced jobs and how fresh they are. */
data class JobsState(
    val jobs: List<Job> = emptyList(),
    val ready: Set<String> = emptySet(),        // job ids whose forms are all on the phone
    val syncing: Boolean = false,
    val offline: Boolean = false,
    val syncedAt: String? = null,               // "10:42", shown in the offline strip
    val error: String? = null,
)

enum class JobTab { TODAY, UPCOMING, DONE }

/** A lead closed (cancelled, taken over) while this phone still holds unsent work for it stays with
 *  the open ones: the expert still has to send or discard it. */
fun tabOf(j: Job, today: LocalDate, d: Draft? = null): JobTab = when {
    !j.open && (d == null || d.submitSent) -> JobTab.DONE
    j.date.isEmpty() || j.date <= today.toString() -> JobTab.TODAY     // overdue stays on top, with today's
    else -> JobTab.UPCOMING
}

fun statusOf(j: Job, d: Draft? = null): Pair<String, Tone> = when {
    d != null && d.locked && d.files.any { !it.sent } -> "Sending ${d.files.count { it.sent }}/${d.files.size}" to Tone.WARN
    d != null && d.locked && !d.submitSent -> "Sending" to Tone.WARN
    d != null && !d.locked && !j.assignedToMe -> "Reassigned" to Tone.BAD
    d != null && !d.locked && j.stage == "cancelled" -> "Cancelled" to Tone.BAD
    completedByOps(j.stage, d, j.takenOver) -> (if (j.takenOver && j.stage == "in_progress") "Ops took over" else "Completed by Ops") to Tone.OK
    d != null && d.waiting -> "Checked in" to Tone.OK
    d != null && !d.locked -> "In progress" to Tone.INFO
    !j.assignedToMe -> "Reassigned" to Tone.BAD
    j.stage == "in_progress" && j.beganAt == null -> "Checked in" to Tone.OK
    j.stage == "in_progress" -> "In progress" to Tone.INFO
    j.stage == "submitted" -> "Uploading" to Tone.WARN
    j.stage == "completed" -> "Completed" to Tone.OK
    j.stage == "cancelled" -> "Cancelled" to Tone.BAD
    else -> "Assigned" to Tone.NEUTRAL
}

private val SHORT_DAY = DateTimeFormatter.ofPattern("d MMM", Locale.ENGLISH)
private val LONG_DAY = DateTimeFormatter.ofPattern("EEE d MMM", Locale.ENGLISH)

/** "Today", "Tomorrow", "Yesterday" or "Tue 3 Dec". */
fun dayLabel(date: String, today: LocalDate): String {
    val d = runCatching { LocalDate.parse(date) }.getOrNull() ?: return ""
    return when (d) {
        today -> "Today"; today.plusDays(1) -> "Tomorrow"; today.minusDays(1) -> "Yesterday"
        else -> d.format(LONG_DAY)
    }
}

/** "+91 98765 00000" for Indian mobile numbers, anything else as stored. */
fun phoneLabel(p: String): String =
    Regex("""^\+91(\d{5})(\d{5})$""").find(p.filterNot { it.isWhitespace() })?.let { "+91 ${it.groupValues[1]} ${it.groupValues[2]}" } ?: p

/** "3:30 pm" from "15:30". */
fun time12(hhmm: String): String {
    val (h, m) = hhmm.split(":").mapNotNull { it.toIntOrNull() }.let { if (it.size < 2) return "" else it[0] to it[1] }
    // a no-break space: "3:30 pm" never splits across lines
    return "${(h + 11) % 12 + 1}:${m.toString().padStart(2, '0')}\u00A0${if (h >= 12) "pm" else "am"}"
}

/** A server time in words, on this phone's clock: "Today, 2:14 pm", "Mon 23 Nov, 9:15 am". */
fun whenStamp(iso: String, today: java.time.LocalDate): String = runCatching {
    val t = java.time.OffsetDateTime.parse(iso).atZoneSameInstant(java.time.ZoneId.systemDefault())
    "${dayLabel(t.toLocalDate().toString(), today)}, ${time12("%02d:%02d".format(t.hour, t.minute))}"
}.getOrDefault(iso)

/** What the expert's home needs beyond the job list: drafts, notices, and the inspection screens. */
class ExpertExtras(
    val drafts: Map<String, Draft> = emptyMap(),
    /** Ops changes since the last look: (booking id, text). */
    val notices: List<Pair<String, String>> = emptyList(),
    /** This app is older than the server accepts: finish started jobs, start no new ones. */
    val updateNeeded: Boolean = false,
    /** Show the update screen (the update banner, an update notice in the bell). */
    val onUpdate: () -> Unit = {},
    val freeBytes: Long = Long.MAX_VALUE,
    val sentBytes: Long = 0,
    val inspection: ((Job) -> InspectionEnv)? = null,
    val onDiscard: (String) -> Unit = {},
    /** Clear only a lead's inspection pages (beta #18), its answers going to Ops first. */
    val onDiscardInspection: (String) -> Unit = {},
    /** The cancelled pop-up was shown for this lead (once per lead). */
    val onCancelSeen: (String) -> Unit = {},
    val onClearSent: () -> Unit = {},
    /** Leads on this person's list (a draft of any other lead has left it). */
    val listed: Set<String> = emptySet(),
    /** Lock a draft as it is and send it (a lead no longer on the list). */
    val onSend: (String) -> Unit = {},
    /** Remove a file the server refused (also after Submit). */
    val onRemoveFile: (Draft, `in`.carcid.vayu.core.draft.LocalFile) -> Unit = { _, _ -> },
    /** Customer phones by booking id (Uploads search). */
    val phones: Map<String, String> = emptyMap(),
    /** The bell: notifications from the server; [onRead] marks some (null: all) read. */
    val bell: `in`.carcid.vayu.ui.BellState = `in`.carcid.vayu.ui.BellState(),
    val onBell: () -> Unit = {},
    val onRead: (List<Long>?) -> Unit = {},
    /** A notice was shown (false) or closed / Got it (true). */
    val onNotice: (Long, Boolean) -> Unit = { _, _ -> },
    /** A booking a tapped notice asks to open (null: none); [onOpened] says it was taken. */
    val opening: String? = null,
    val onOpened: () -> Unit = {},
    /** Backup copies left by an earlier install (null: none); [onDeleteFound]: the expert sent them to Ops. */
    val found: `in`.carcid.vayu.core.backup.BackupCopies.Found? = null,
    val onDeleteFound: () -> Unit = {},
    /** His Accepts and Denies this phone holds (waiting for signal, or refused), by booking id. */
    val answers: Map<String, `in`.carcid.vayu.core.draft.LeadAnswer> = emptyMap(),
    val onAccept: (Job) -> Unit = {},
    val onDeny: (Job, String, Voice?) -> Unit = { _, _, _ -> },
    /** A refused answer was read: forget it. */
    val onAnswerSeen: (String) -> Unit = {},
    /** Where the Deny sheet records voice notes. */
    val voiceDir: java.io.File? = null,
    /** A notice's Deny button: open this lead with the Deny sheet up (null: none). */
    val denying: String? = null,
    val onDenyShown: () -> Unit = {},
) {
    /** Phone storage, as Uploads and App settings show it. */
    val storage: StorageInfo get() = StorageInfo(freeBytes, sentBytes, drafts.values.sumOf { d -> d.files.count { !it.verified } }) {
        sentBytes.also { onClearSent() }
    }
}

private const val GB = 1024L * 1024 * 1024

/** Why a job can't be started on this phone now (null: it can). A started draft can always go on. */
fun cannotStart(j: Job, d: Draft?, ready: Boolean, extras: ExpertExtras): String? = when {
    d != null -> null
    extras.updateNeeded -> "Update the app to start new leads."
    extras.freeBytes < GB / 2 -> "The phone is almost full. Clear sent photos on the Uploads tab first."
    !ready -> "This lead's form isn't on the phone yet. Connect once and tap Refresh."
    else -> null
}

/** The expert's home: My jobs or Uploads, a job's details, and the inspection on top. */
@Composable
fun ExpertHome(me: Me, state: JobsState, today: LocalDate, onProfile: () -> Unit, onRefresh: () -> Unit,
               extras: ExpertExtras = ExpertExtras()) {
    var openId by rememberSaveable { mutableStateOf<String?>(null) }
    var inspectId by rememberSaveable { mutableStateOf<String?>(null) }
    // "Start now" said on the lead (no check-in form): the inspection opens started
    var startNow by rememberSaveable { mutableStateOf(false) }
    var uploads by rememberSaveable { mutableStateOf(false) }
    var bell by rememberSaveable { mutableStateOf(false) }
    androidx.compose.runtime.LaunchedEffect(bell) { if (bell) extras.onBell() }
    val snack = remember { androidx.compose.material3.SnackbarHostState() }
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    val say: (String) -> Unit = { m -> scope.launch { snack.currentSnackbarData?.dismiss(); snack.showSnackbar(m) } }
    // a lead a notice or link asks to open: not on the phone yet, one Refresh (it may be new); still
    // missing after that, it isn't this expert's
    var looked by remember(extras.opening) { mutableStateOf(false) }
    androidx.compose.runtime.LaunchedEffect(extras.opening, state.jobs, state.syncing) {
        val id = extras.opening ?: return@LaunchedEffect
        when {
            state.jobs.any { it.id == id } -> { inspectId = null; bell = false; uploads = false; openId = id; extras.onOpened() }
            state.syncing -> {}
            !looked -> { looked = true; onRefresh() }
            else -> { extras.onOpened(); say(when { state.offline -> "Couldn't reach Vayu. Connect, then open the link again."
                state.error != null -> state.error; else -> "This lead isn't in your list." }) }
        }
    }
    // Refresh says what happened once it is done (it is often too quick to see the spin)
    var asked by remember { mutableStateOf(false) }
    val refresh = { asked = true; onRefresh() }
    androidx.compose.runtime.LaunchedEffect(state.syncing) {
        if (!state.syncing && asked) {
            asked = false
            say(when { state.offline -> "${`in`.carcid.vayu.core.api.ApiError.offline()}. Showing the leads saved" + (state.syncedAt?.let { " at $it" } ?: "") + "."
                state.error != null -> state.error; else -> "Leads up to date." })
        }
    }
    var denyFor by remember { mutableStateOf<Job?>(null) }
    val accept: (Job) -> Unit = { j -> extras.onAccept(j)
        say(if (state.offline) "Accepted. Sent when you're back online. You can check in now." else "Accepted. Ops can see it.") }
    // a notice's Deny button: the lead with the Deny sheet up
    androidx.compose.runtime.LaunchedEffect(extras.denying, state.jobs, state.syncing) {
        val id = extras.denying ?: return@LaunchedEffect
        if (state.syncing) return@LaunchedEffect                 // the lead may come with this sync
        state.jobs.firstOrNull { it.id == id && needsAnswer(it, extras.answers[id]) }?.let { inspectId = null; bell = false; uploads = false; openId = id; denyFor = it }
        extras.onDenyShown()
    }
    val inspecting = state.jobs.firstOrNull { it.id == inspectId }
    val open = state.jobs.firstOrNull { it.id == openId }
    var discarding by remember { mutableStateOf<Job?>(null) }
    Box(Modifier.fillMaxSize()) {
        when {
            inspecting != null && extras.inspection != null -> InspectionScreen(remember(inspecting.id) { extras.inspection.invoke(inspecting) },
                onClose = { inspectId = null; startNow = false }, startNow = startNow)
            bell -> {
                BackHandler { bell = false }
                NotificationsScreen(extras.bell, today, onBack = { bell = false }, onReadAll = { extras.onRead(null) }, onOpen = { n ->
                    extras.onRead(listOf(n.id))
                    when {
                        n.kind == "update" -> { bell = false; extras.onUpdate() }
                        n.booking == null -> bell = false                 // a notice: it is on My leads
                        state.jobs.any { it.id == n.booking } -> { openId = n.booking; bell = false }
                        else -> say("That lead is no longer on your list.")
                    }
                })
            }
            open != null -> {
                BackHandler { openId = null }
                val d = extras.drafts[open.id]
                JobDetailScreen(open, ready = open.id in state.ready, today = today, onBack = { openId = null },
                    draft = d, blocked = cannotStart(open, d, open.id in state.ready, extras),
                    notices = extras.notices.filter { it.first == open.id }.map { it.second },
                    onStart = { now -> startNow = now; inspectId = open.id }, onDiscard = { discarding = open },
                    onCancelSeen = { extras.onCancelSeen(open.id) },
                    onDiscardInspection = { extras.onDiscardInspection(open.id); say("Data discarded") },
                    ask = needsAnswer(open, extras.answers[open.id]), onAccept = { accept(open) }, onDeny = { denyFor = open },
                    refused = extras.answers[open.id]?.refused, onRefusedSeen = { extras.onAnswerSeen(open.id) }, offline = state.offline)
            }
            uploads -> {
                BackHandler { uploads = false }
                UploadsScreen(me, extras, onProfile, onJobs = { uploads = false }, onRefresh = refresh,
                    onBell = { bell = true }, refreshing = state.syncing, say = say, onOpenLead = { uploads = false; openId = it })
            }
            else -> MyJobsScreen(me, state, today, onProfile, refresh, extras, onOpen = { j ->
                val d = extras.drafts[j.id]
                // submitted, or checked in and waiting to start: straight to that screen
                if (d != null && (d.locked || d.waiting)) inspectId = j.id else openId = j.id
            }, onUploads = { uploads = true }, onBell = { bell = true }, onAccept = accept, onDeny = { denyFor = it })
        }
        // discarding never happens on one tap: the same question as Uploads
        discarding?.let { j ->
            androidx.compose.material3.AlertDialog(onDismissRequest = { discarding = null },
                title = { Text("Discard data?") },
                confirmButton = { androidx.compose.material3.TextButton({ discarding = null; extras.onDiscard(j.id); say("Data discarded") }) {
                    Text("Discard", color = Vayu.colors.bad) } },
                dismissButton = { androidx.compose.material3.TextButton({ discarding = null }) { Text("Keep") } })
        }
        denyFor?.let { j -> extras.voiceDir?.let { dir ->
            DenySheet(j, dir, onDismiss = { denyFor = null }) { reason, voice ->
                denyFor = null; openId = null; extras.onDeny(j, reason, voice)
                say(if (state.offline) "Saved. Ops hear when you're back online." else "Lead sent back to Ops.")
            }
        } }
        androidx.compose.material3.SnackbarHost(snack, Modifier.align(Alignment.BottomCenter).padding(bottom = 96.dp))
    }
}

/** The expert's bell: new jobs, moved times, cancellations, details Ops changed. */
@Composable
fun NotificationsScreen(bell: `in`.carcid.vayu.ui.BellState, today: LocalDate, onBack: () -> Unit, onReadAll: () -> Unit,
                        onOpen: (`in`.carcid.vayu.ui.Note) -> Unit) {
    Column(Modifier.fillMaxSize().background(Vayu.colors.bg).safeDrawingPadding()) {
        Row(Modifier.fillMaxWidth().padding(start = 6.dp, end = 12.dp, top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Outlined.ArrowBack, contentDescription = "Back", tint = Vayu.colors.ink) }
            Spacer(Modifier.weight(1f))
            if (bell.unread > 0) androidx.compose.material3.TextButton(onClick = onReadAll) { Text("Mark all read", color = Vayu.colors.brand) }
        }
        Text("Notifications", fontSize = 26.sp, fontWeight = FontWeight.Bold, color = Vayu.colors.ink, modifier = Modifier.padding(horizontal = 20.dp))
        LazyColumn(Modifier.weight(1f).padding(horizontal = 20.dp)) {
            noticeRows(bell.notices)
            if (bell.notices.isNotEmpty()) item { Text("UPDATES", color = Vayu.colors.muted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold,
                letterSpacing = 0.7.sp, modifier = Modifier.padding(top = 8.dp, bottom = 4.dp)) }
            if (bell.notes.isEmpty()) item {
                Text(if (bell.loaded) "Nothing yet. New leads, changed times and cancellations show here." else "Loading…",
                    color = Vayu.colors.muted, modifier = Modifier.padding(vertical = 16.dp))
            }
            noteRows(bell.notes, today, onOpen)
        }
    }
}

@Composable
fun MyJobsScreen(me: Me, state: JobsState, today: LocalDate, onProfile: () -> Unit, onRefresh: () -> Unit,
                 extras: ExpertExtras = ExpertExtras(), onOpen: (Job) -> Unit, onUploads: () -> Unit = {},
                 onBell: () -> Unit = {}, onAccept: (Job) -> Unit = {}, onDeny: (Job) -> Unit = {}) {
    var closed by rememberSaveable { mutableStateOf(setOf<String>()) }
    var tab by rememberSaveable { mutableStateOf(JobTab.TODAY) }
    var query by rememberSaveable { mutableStateOf("") }
    val needle = query.trim().lowercase()
    // a job moved to someone else shows only while this phone holds work for it (submit or discard)
    // a lead he denied leaves at once, even before the deny reaches Ops
    val mine = state.jobs.filter { it.assignedToMe || it.myDraft != null || extras.drafts[it.id] != null }
        .filter { extras.drafts[it.id] != null || !denyWaiting(extras.answers[it.id]) }
    val asking = mine.filter { needsAnswer(it, extras.answers[it.id]) }
    val asks = asking.size
    val denies = extras.answers.values.count { denyWaiting(it) && !it.sent }
    val shown = mine.filter { tabOf(it, today, extras.drafts[it.id]) == tab }
        .filter { needle.isEmpty() || it.bookingId.lowercase().contains(needle) || it.customer.lowercase().contains(needle) }
        .let { if (tab == JobTab.DONE) it.reversed() else it }
    val todayCount = mine.count { tabOf(it, today, extras.drafts[it.id]) == JobTab.TODAY }
    Column(Modifier.fillMaxSize().background(Vayu.colors.bg).safeDrawingPadding()) {
        VayuTopBar("My leads", me.initials, bellCount = extras.bell.unread, onBell = onBell, onProfile = onProfile)
        // a thin bar while jobs download (Refresh, reopening); fixed height so nothing jumps
        Box(Modifier.fillMaxWidth().height(3.dp).padding(horizontal = 20.dp)) {
            if (state.syncing) LinearProgressIndicator(Modifier.fillMaxSize().semantics { contentDescription = "Updating leads" },
                color = Vayu.colors.brand, trackColor = Vayu.colors.soft)
        }
        LazyColumn(Modifier.weight(1f).padding(horizontal = 20.dp)) {
            item {
                Spacer(Modifier.height(14.dp))
                if (state.offline) {
                    OfflineStrip("Offline" + (state.syncedAt?.let { " · as of $it" } ?: ""))
                    Spacer(Modifier.height(12.dp))
                } else if (state.error != null) {
                    Text(state.error, color = Vayu.colors.bad, style = MaterialTheme.typography.bodyMedium)
                    Spacer(Modifier.height(12.dp))
                }
                `in`.carcid.vayu.ui.TopNotices(extras.bell.notices, extras.onNotice)
                extras.found?.let { FoundCopiesCard(it, extras.onDeleteFound); Spacer(Modifier.height(12.dp)) }
                val banners = buildList {
                    extras.notices.forEach { (id, text) -> add("ops:$id:$text" to (text to Tone.WARN)) }
                    if (extras.freeBytes < 2 * GB) add("space" to ("%.1f GB free. Clear sent photos on the Uploads tab before it runs out.".format(extras.freeBytes.toDouble() / GB) to Tone.WARN))
                    if (extras.updateNeeded) add("update" to ("Update needed to start new leads. Started leads can still be finished. Tap to update." to Tone.BAD))
                    if (denies > 0) add("denies:$denies" to ((if (denies == 1) "1 deny waiting for signal · it goes to Ops when you're back online."
                        else "$denies denies waiting for signal · they go to Ops when you're back online.") to Tone.INFO))
                    // on another tab: the banner says which, and a tap opens it
                    val elsewhere = asking.map { tabOf(it, today, extras.drafts[it.id]) }.distinct().singleOrNull()?.takeIf { it != tab }
                    if (asks > 0) add("asks:$asks" to ((if (asks == 1) "1 lead needs your answer" else "$asks leads need your answer") +
                        (if (elsewhere == JobTab.UPCOMING) " · Upcoming" else "") to Tone.WARN))
                }.filter { it.first !in closed }
                banners.forEach { (key, b) ->
                    Banner(b.first, b.second, { closed = closed + key }, when {
                        key == "update" -> Modifier.clickable(role = androidx.compose.ui.semantics.Role.Button, onClick = extras.onUpdate)
                        key.startsWith("asks:") -> Modifier.clickable(role = androidx.compose.ui.semantics.Role.Button) {
                            asking.firstOrNull()?.let { tab = tabOf(it, today, extras.drafts[it.id]) }; query = "" }
                        else -> Modifier
                    })
                    Spacer(Modifier.height(10.dp))
                }
                SoftField(query, { query = it }, "Booking ID or customer", icon = Icons.Outlined.Search)
                Spacer(Modifier.height(12.dp))
                Segmented(listOf(if (todayCount > 0) "Today · $todayCount" else "Today", "Upcoming", "Completed"),
                    tab.ordinal, { tab = JobTab.entries[it] })
                Spacer(Modifier.height(8.dp))
            }
            items(shown, key = { it.id }) { j ->
                val d = extras.drafts[j.id]
                // no buttons on the list (owner, 2026-12-07): a lead taken away or cancelled is sent or
                // discarded from its own page
                JobRow(j, today, d, onOpen, ask = needsAnswer(j, extras.answers[j.id]), onAccept = onAccept, onDeny = onDeny,
                    sending = acceptWaiting(extras.answers[j.id]))
            }
            if (shown.isEmpty()) item {
                Text(when {
                    state.syncing && state.jobs.isEmpty() -> "Getting your leads…"
                    needle.isNotEmpty() -> "No lead matches \"$query\"."
                    tab == JobTab.TODAY -> "Nothing for today."
                    tab == JobTab.UPCOMING -> "Nothing coming up."
                    else -> "Nothing finished in the last 7 days."
                }, color = Vayu.colors.muted, modifier = Modifier.padding(vertical = 24.dp))
            }
        }
        ExpertBottomBar(ExpertTab.JOBS, uploads = extras.drafts.values.sumOf { d -> d.files.count { !it.verified } },
            onTab = { if (it == ExpertTab.UPLOADS) onUploads() }, onRefresh = onRefresh, refreshing = state.syncing)
    }
}

@Composable
private fun JobRow(j: Job, today: LocalDate, d: Draft?, onOpen: (Job) -> Unit, ask: Boolean = false,
                   onAccept: (Job) -> Unit = {}, onDeny: (Job) -> Unit = {}, sending: Boolean = false) {
    val overdue = j.open && j.date.isNotEmpty() && j.date < today.toString()
    val tab = tabOf(j, today, d)
    val lead = when {
        overdue || tab != JobTab.TODAY -> runCatching { LocalDate.parse(j.date).format(SHORT_DAY) }.getOrDefault("")
        else -> j.time
    }
    val (label, tone) = when {
        ask -> askLabel(j) to Tone.WARN
        sending && d == null && j.stage == "assigned" -> "Accepted · sends with signal" to Tone.INFO
        else -> statusOf(j, d)
    }
    Column(Modifier.fillMaxWidth().clickable(role = Role.Button) { onOpen(j) }) {
        Row(Modifier.fillMaxWidth().padding(vertical = 10.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            // the column grows with the phone's text size, so "22 Nov" never reads "22 No"
            Text(lead, modifier = Modifier.width((52 * androidx.compose.ui.platform.LocalDensity.current.fontScale.coerceAtLeast(1f)).dp), fontWeight = FontWeight.Bold, fontSize = 15.sp, maxLines = 1, softWrap = false,
                color = when { overdue -> Vayu.colors.warn; j.open -> Vayu.colors.ink; else -> Vayu.colors.muted })
            Column(Modifier.weight(1f)) {
                // name "…" and status; the booking ID in full; car · type; then a note if there is one
                // a long chip ("Time changed · needs your answer") goes on its own line, so the name stays whole
                val long = label.length > 22
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(j.customer.ifBlank { j.bookingId }, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink, maxLines = 2,
                        overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                    if (!long) StatusDot(label, tone)
                }
                if (long) StatusDot(label, tone)
                Text(j.bookingId, fontSize = 13.sp, fontWeight = FontWeight.Medium, color = Vayu.colors.ink2)
                listOf(j.car, j.type).filter { it.isNotBlank() }.joinToString(" · ").takeIf { it.isNotEmpty() }?.let {
                    Text(it, fontSize = 13.sp, color = Vayu.colors.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                when {
                    d != null && !d.locked && !j.assignedToMe -> "Given to another expert"
                    label == "Checked in" -> (d?.startedAt ?: j.arrivedAt)?.let { "Arrived ${shortTime(it)} · not started" }
                    label == "In progress" -> (d?.beganAt ?: j.beganAt)?.let { "Started ${shortTime(it)}" }
                    d != null && !d.locked && j.stage == "cancelled" -> "Not sent"
                    j.stage == "completed" -> when (j.report) { "ready" -> "Report ready"; "failed" -> "Report problem (Ops will fix)"; else -> "Report being made" }
                    else -> null
                }?.let { Text(it, fontSize = 13.sp, color = Vayu.colors.muted, maxLines = 1, overflow = TextOverflow.Ellipsis) }
            }
        }
        // the prototype the owner approved (2026-12-11): answer from the list, the one place with buttons
        if (ask) Row(Modifier.padding(start = 64.dp, bottom = 12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            SoftButton("Deny", { onDeny(j) }, Modifier.weight(1f), color = Vayu.colors.bad)
            PrimaryButton("Accept", { onAccept(j) }, Modifier.weight(1f))
        }
        HorizontalDivider(color = Vayu.colors.line)
    }
}

private val IN_HEADING = setOf("booking_id", "customer_name", "inspection_date", "inspection_time", "assigned_expert")

@Composable
fun JobDetailScreen(j: Job, ready: Boolean, today: LocalDate, onBack: () -> Unit, onStart: (Boolean) -> Unit,
                    draft: Draft? = null, blocked: String? = null, notices: List<String> = emptyList(), onDiscard: () -> Unit = {},
                    now: () -> java.time.Instant = java.time.Instant::now, onCancelSeen: () -> Unit = {},
                    onDiscardInspection: () -> Unit = {},
                    /** He hasn't answered: Check in is locked until he accepts. */
                    ask: Boolean = false, onAccept: () -> Unit = {}, onDeny: () -> Unit = {},
                    /** The server refused his last answer (said once); [onRefusedSeen] closes it. */
                    refused: String? = null, onRefusedSeen: () -> Unit = {}, offline: Boolean = false) {
    val uri = LocalUriHandler.current
    // no check-in form: one tap is the arrival and the start, asked once more like on Ready to start
    val noCheckIn = j.versions["start"] == null
    var asking by remember { mutableStateOf<String?>(null) }
    // a lead Ops cancelled while the expert worked on it: asked once, never with the reason (beta #11);
    // keyed on the stage so a cancel that arrives while this page is open still asks
    var cancelAsk by remember(j.stage) { mutableStateOf(if (j.stage == "cancelled" && draft != null && !draft.locked && !draft.cancelSeen) "ask" else null) }
    val byOps = completedByOps(j.stage, draft, j.takenOver)
    val place = listOf(j.address, j.city).filter { it.isNotBlank() }.joinToString(", ")
    Column(Modifier.fillMaxSize().background(Vayu.colors.bg).safeDrawingPadding()) {
        IconButton(onClick = onBack, modifier = Modifier.padding(start = 6.dp, top = 10.dp)) {
            Icon(Icons.AutoMirrored.Outlined.ArrowBack, contentDescription = "Back to My leads", tint = Vayu.colors.ink)
        }
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)) {
            Text(j.customer.ifBlank { j.bookingId }, fontSize = 26.sp, lineHeight = 32.sp, fontWeight = FontWeight.Bold, color = Vayu.colors.ink,
                modifier = Modifier.padding(top = 4.dp))
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(j.bookingId, color = Vayu.colors.ink2, fontWeight = FontWeight.Medium)
                if (j.stage == "cancelled") StatusDot("Cancelled", Tone.BAD)
            }
            Text(listOf(dayLabel(j.date, today), time12(j.time)).filter { it.isNotEmpty() }.joinToString(", "), color = Vayu.colors.muted)
            Row(Modifier.padding(top = 20.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                // digits only: a stored "*#06#"-style code must never reach the dialer
                val digits = j.phone.filter { it in '0'..'9' }
                Action(Icons.Outlined.Call, "Call", Modifier.weight(1f), enabled = digits.isNotEmpty()) {
                    uri.openUri("tel:" + (if (j.phone.trimStart().startsWith("+")) "+" else "") + digits)
                }
                Action(androidx.compose.ui.graphics.vector.ImageVector.vectorResource(`in`.carcid.vayu.R.drawable.ic_whatsapp), "WhatsApp", Modifier.weight(1f), enabled = digits.isNotEmpty()) {
                    uri.openUri("https://wa.me/$digits")
                }
                Action(Icons.Outlined.Directions, "Directions", Modifier.weight(1f), enabled = place.isNotEmpty()) {
                    uri.openUri("https://www.google.com/maps/search/?api=1&query=" + URLEncoder.encode(place, "UTF-8"))
                }
            }
            if (j.stage == "cancelled") { Spacer(Modifier.height(12.dp)); Banner("Lead cancelled", Tone.BAD, null) }
            if (byOps) { Spacer(Modifier.height(12.dp)); Banner(byOpsText(j.stage), Tone.OK, null) }
            notices.forEach { Spacer(Modifier.height(12.dp)); Banner(it, Tone.WARN, {}) }
            if (refused != null) { Spacer(Modifier.height(12.dp)); Banner("Your answer wasn't taken: $refused", Tone.BAD, onRefusedSeen) }
            if (ask) { Spacer(Modifier.height(12.dp))
                Banner(if (j.askedWhy == "time_changed") "Ops changed the time to ${listOf(dayLabel(j.date, today), time12(j.time)).filter { it.isNotEmpty() }.joinToString(", ")}. Can you still go?"
                    else "Ops assigned this lead to you. Can you go?", Tone.WARN, null) }
            val fresh = draft == null && j.stage == "assigned" && j.open && j.assignedToMe
            if (fresh && noCheckIn) { Spacer(Modifier.height(12.dp))
                Banner("No check-in for this inspection. Tap Start when the customer and car are ready; it also counts as your arrival.", Tone.INFO, null) }
            Spacer(Modifier.height(14.dp))
            // every booking answer the expert may see (owner, 2026-12-03); what the heading says is not repeated
            if (j.details.isEmpty()) {
                Info("Car", j.car)
                Info("Inspection", j.type)
                Info("Address", place)
                Info("Phone", phoneLabel(j.phone))
            } else j.details.filter { it.first !in IN_HEADING }.forEach { (key, question, answer) ->
                Info(question, if (key == "customer_phone") phoneLabel(answer) else answer)
            }
            if (ready && j.open) Row(Modifier.padding(top = 18.dp), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Icon(Icons.Outlined.CheckCircle, contentDescription = null, tint = Vayu.colors.ok, modifier = Modifier.size(18.dp))
                Text("Ready to work without signal", color = Vayu.colors.ok, style = MaterialTheme.typography.bodyMedium)
            }
        }
        val mine = j.open && j.assignedToMe
        if (mine || draft != null) Column(Modifier.padding(start = 20.dp, end = 20.dp, top = 12.dp, bottom = 22.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (ask && draft == null) {
                Text("Check in opens after you accept.", color = Vayu.colors.muted, style = MaterialTheme.typography.bodyMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    SoftButton("Deny", onDeny, Modifier.weight(1f), color = Vayu.colors.bad)
                    PrimaryButton("Accept", onAccept, Modifier.weight(1f))
                }
                Text(if (offline) "No signal: your answer is saved and sent when you're back online." else "Ops see your answer at once.",
                    color = Vayu.colors.muted, style = MaterialTheme.typography.bodySmall)
                return@Column
            }
            if (blocked != null) Text(blocked, color = Vayu.colors.bad, style = MaterialTheme.typography.bodyMedium)
            // a cancelled lead discards only its inspection answers, once started (owner, 2026-12-07)
            if (draft != null && !draft.locked && j.stage == "cancelled") {
                if (draft.beganAt != null) SoftButton("Discard data", { cancelAsk = "discard" },
                    Modifier.fillMaxWidth(), color = Vayu.colors.bad)
            } else if (draft != null && !draft.locked && !mine) SoftButton("Discard data", onDiscard,
                Modifier.fillMaxWidth(), color = Vayu.colors.bad)
            val startsHere = draft == null && j.stage == "assigned" && noCheckIn
            PrimaryButton(when {
                draft?.locked == true -> "See what was sent"
                byOps -> "View my answers"
                draft != null && !mine -> "Submit anyway"
                draft?.waiting == true -> "Ready to start"
                draft != null && draft.startedAt == null && !noCheckIn -> "Continue check-in"
                draft != null || j.stage != "assigned" -> "Continue inspection"
                startsHere -> "Start inspection"
                else -> "Check in"
            }, { if (startsHere) asking = shortTime(stamp("datetime", now())) else onStart(false) }, enabled = blocked == null)
            // after Accept there is no Deny (owner, 2026-12-11)
            if (draft == null && j.stage == "assigned" && j.answer != null) Text("Can't go any more? Call Ops.",
                color = Vayu.colors.muted, style = MaterialTheme.typography.bodySmall)
        }
    }
    asking?.let { at -> StartDialog(at, onNo = { asking = null }) { asking = null; onStart(true) } }
    when (cancelAsk) {
        "ask" -> androidx.compose.material3.AlertDialog(onDismissRequest = { cancelAsk = null; onCancelSeen() },
            title = { Text("Lead cancelled") },
            text = { Text("Finish only if Ops asked you.") },
            confirmButton = { androidx.compose.material3.TextButton({ cancelAsk = null; onCancelSeen() }) { Text("Continue") } },
            dismissButton = { androidx.compose.material3.TextButton({ onCancelSeen(); cancelAsk = if (draft?.beganAt != null) "discard" else null }) {
                Text("Discard data", color = Vayu.colors.bad) } })
        "discard" -> if (draft != null) DiscardDialog(draft,
            onDiscard = { cancelAsk = null; onDiscardInspection() }, onKeep = { cancelAsk = null })
    }
}

@Composable
private fun Action(icon: ImageVector, label: String, modifier: Modifier, enabled: Boolean, onClick: () -> Unit) {
    Column(modifier.heightIn(min = 72.dp).clip(RoundedCornerShape(14.dp)).background(Vayu.colors.soft)
        .clickable(enabled = enabled, role = Role.Button, onClick = onClick),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
        val tint = if (enabled) Vayu.colors.ink else Vayu.colors.muted
        Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(22.dp))
        Spacer(Modifier.height(6.dp))
        // at the largest text size the word shrinks to fit instead of breaking ("WhatsAp / p", F-2)
        Text(label, fontWeight = FontWeight.SemiBold, color = tint, maxLines = 1, softWrap = false,
            autoSize = TextAutoSize.StepBased(minFontSize = 9.sp, maxFontSize = 13.sp), modifier = Modifier.padding(horizontal = 4.dp))
    }
}

@Composable
private fun Info(label: String, value: String) {
    if (value.isBlank()) return
    Column(Modifier.fillMaxWidth().heightIn(min = 58.dp).padding(vertical = 8.dp), verticalArrangement = Arrangement.Center) {
        Text(label, fontSize = 12.sp, color = Vayu.colors.muted)
        Text(value, color = Vayu.colors.ink)
    }
    HorizontalDivider(color = Vayu.colors.line)
}
