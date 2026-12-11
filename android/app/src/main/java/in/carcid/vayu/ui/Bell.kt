package `in`.carcid.vayu.ui

import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.JsonArray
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
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.WarningAmber
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import `in`.carcid.vayu.core.api.Api
import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.ui.expert.time12
import `in`.carcid.vayu.ui.theme.Vayu
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId

/** One line in the bell (server: apps/notify). [booking] opens the job or booking. */
data class Note(val id: Long, val kind: String, val title: String, val body: String, val booking: String?,
                val at: OffsetDateTime?, val read: Boolean)

data class BellState(val notes: List<Note> = emptyList(), val unread: Int = 0, val loaded: Boolean = false,
                     /** Notices Admin wrote (server: apps/notify/notices.py), live ones first. */
                     val notices: List<Notice> = emptyList())

/** A notice: info can be closed; important and urgent stay until Got it ([done] either way). */
data class Notice(val id: Long, val level: String, val title: String, val body: String, val endsAt: OffsetDateTime?,
                  val live: Boolean, val done: Boolean)

// a row that is not what the bell expects (no id, not an object, a value of the wrong kind) is left
// out, never a crash: two rows with no id used to share key 0 and crash the list (Android review PT-CD-26)
private fun rows(o: JsonObject) = (o["results"] as? JsonArray).orEmpty().mapNotNull { it as? JsonObject }
    .filter { (it["id"] as? JsonPrimitive)?.longOrNull != null }.distinctBy { (it["id"] as JsonPrimitive).longOrNull }
private fun JsonObject.p(k: String) = this[k] as? JsonPrimitive
private fun JsonObject.s(k: String) = p(k)?.contentOrNull

fun parseNotices(o: JsonObject): List<Notice> = rows(o).map { n ->
    Notice(n.p("id")!!.longOrNull!!, n.s("level") ?: "info", n.s("title").orEmpty(), n.s("body").orEmpty(),
        n.s("ends_at")?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() },
        n.p("live")?.booleanOrNull ?: false, n.p("done")?.booleanOrNull ?: false)
}

fun parseNotes(o: JsonObject): BellState = BellState(
    notes = rows(o).map { n ->
        Note(n.p("id")!!.longOrNull!!, n.s("kind").orEmpty(), n.s("title").orEmpty(), n.s("body").orEmpty(),
            n.s("booking"), n.s("created_at")?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() },
            n.p("read")?.booleanOrNull ?: false)
    },
    unread = o.p("unread")?.intOrNull ?: 0, loaded = true)

/**
 * The signed-in person's bell: the server's notices plus the phone's own (reminders, photos not
 * sending), read on open, on coming back to the app and on each push.
 */
class BellModel(private val api: Api, private val scope: CoroutineScope,
                /** The signed-in person's own phone notices (null: none). */
                private val localOf: () -> `in`.carcid.vayu.core.alerts.LocalNotes? = { null }) {
    private val _state = MutableStateFlow(BellState())
    val state: StateFlow<BellState> = _state
    private var server = BellState()
    private var notices = emptyList<Notice>()
    private val seen = mutableSetOf<Long>()

    fun refresh() {
        scope.launch {
            try { server = parseNotes(api.notifications()) } catch (_: ApiError) {}
            // ponytail: notices are not kept on the phone; offline at start, none show until back online
            try { notices = parseNotices(api.notices()) } catch (_: ApiError) {}
            merge()
        }
    }

    /** The notice on top was shown ([done] false; told once), or closed / Got it ([done] true). */
    fun notice(id: Long, done: Boolean) {
        if (!done && !seen.add(id)) return
        if (done) { notices = notices.map { if (it.id == id) it.copy(done = true) else it }; merge() }
        scope.launch { try { api.noticeMark(id, done) } catch (_: ApiError) {} }
    }

    private fun merge() {
        val mine = localOf()?.all().orEmpty().map { n ->
            Note(n.id, n.kind, n.title, n.body, n.booking, n.at.atOffset(java.time.ZoneOffset.UTC), n.read)
        }
        _state.value = BellState((server.notes + mine).sortedByDescending { it.at?.toInstant() },
            server.unread + mine.count { !it.read }, loaded = server.loaded || mine.isNotEmpty(), notices = notices)
    }

    /** Marked read here at once; the server is told when it can be (a later refresh corrects it). */
    fun read(ids: List<Long>?) {
        val s = _state.value
        val gone = s.notes.filter { !it.read && (ids == null || it.id in ids) }
        if (gone.isEmpty()) return
        _state.value = s.copy(notes = s.notes.map { if (it in gone) it.copy(read = true) else it },
            unread = (s.unread - gone.size).coerceAtLeast(0))
        val phone = gone.filter { it.id < 0 }.map { it.id }
        if (phone.isNotEmpty()) localOf()?.read(if (ids == null) null else phone)
        val fromServer = gone.filter { it.id > 0 }.map { it.id }
        if (fromServer.isEmpty()) return
        scope.launch {
            try {
                val left = api.markRead(if (ids == null) null else fromServer)
                server = server.copy(unread = left, notes = server.notes.map { if (it.id in fromServer || ids == null) it.copy(read = true) else it })
                merge()
            } catch (_: ApiError) {}
        }
    }

    fun clear() { server = BellState(); notices = emptyList(); seen.clear(); _state.value = BellState() }
}

/** "Today", "Yesterday", "24 Nov", or "Earlier" when the day is not known. */
fun dayWords(day: LocalDate?, today: LocalDate): String = when (day) {
    null -> "Earlier"; today -> "Today"; today.minusDays(1) -> "Yesterday"
    else -> "${day.dayOfMonth} ${day.month.name.take(3).lowercase().replaceFirstChar { it.uppercase() }}"
}

/** The date heading of the bell and of Needs you. */
@androidx.compose.runtime.Composable
fun DayHeading(day: LocalDate?, today: LocalDate) = Text(dayWords(day, today).uppercase(),
    fontSize = 12.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.7.sp, color = Vayu.colors.muted,
    modifier = Modifier.padding(top = 22.dp, bottom = 4.dp))

/** A time of day as the bell shows it ("9:15 am"). */
fun clockOf(t: java.time.ZonedDateTime): String = time12("%02d:%02d".format(t.hour, t.minute))

/** "Today" / "Yesterday" / "2 Dec" groups, newest first; tapping a line opens its job. */
fun LazyListScope.noteRows(notes: List<Note>, today: LocalDate, onOpen: (Note) -> Unit) {
    val zone = ZoneId.systemDefault()
    notes.groupBy { it.at?.atZoneSameInstant(zone)?.toLocalDate() }.forEach { (day, list) ->
        item(key = "d$day") {
            DayHeading(day, today)
        }
        items(list, key = { it.id }) { n ->
            Row(Modifier.fillMaxWidth().heightIn(min = 64.dp).clickable(role = Role.Button) { onOpen(n) }.padding(vertical = 10.dp),
                verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Box(Modifier.padding(top = 6.dp).size(8.dp).clip(CircleShape)
                    .background(if (n.read) Vayu.colors.bg else if (n.kind == "problem") Vayu.colors.bad else Vayu.colors.brand))
                Column(Modifier.weight(1f)) {
                    Text(n.title, fontWeight = if (n.read) FontWeight.Normal else FontWeight.SemiBold, color = Vayu.colors.ink,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    if (n.body.isNotBlank()) Text(n.body, fontSize = 13.sp, color = Vayu.colors.muted, maxLines = 2, overflow = TextOverflow.Ellipsis)
                }
                n.at?.atZoneSameInstant(zone)?.let { t ->
                    Text(clockOf(t), fontSize = 12.sp, color = Vayu.colors.muted)
                }
            }
            HorizontalDivider(color = Vayu.colors.line)
        }
    }
}

/** "Until 7 Dec". */
private fun untilWords(t: OffsetDateTime?) = t?.atZoneSameInstant(ZoneId.systemDefault())?.let {
    "Until ${it.dayOfMonth} " + it.month.getDisplayName(java.time.format.TextStyle.SHORT, java.util.Locale.ENGLISH) } ?: ""

/** One notice as everyone sees it: info has a ×; important and urgent stay until Got it.
 *  [onDone] null: read only (the bell's list). */
@androidx.compose.runtime.Composable
fun NoticeCard(n: Notice, onDone: (() -> Unit)?, more: Int = 0, onMore: () -> Unit = {}) {
    val (fg, bg) = when (n.level) {
        "urgent" -> Vayu.colors.bad to Vayu.colors.badTint
        "important" -> Vayu.colors.warn to Vayu.colors.warnTint
        else -> Vayu.colors.info to Vayu.colors.infoTint
    }
    val info = n.level == "info"
    Column(Modifier.fillMaxWidth().clip(androidx.compose.foundation.shape.RoundedCornerShape(14.dp)).background(bg)
        .padding(start = 14.dp, end = 6.dp, top = 12.dp, bottom = 10.dp)) {
        Row(verticalAlignment = Alignment.Top) {
            androidx.compose.material3.Icon(when (n.level) {
                "urgent" -> Icons.Outlined.ErrorOutline
                "important" -> Icons.Outlined.WarningAmber
                else -> Icons.Outlined.Info
            }, null, tint = fg, modifier = Modifier.padding(top = 1.dp).size(18.dp))
            Text(n.title, color = fg, fontWeight = FontWeight.Bold, fontSize = 15.sp,
                modifier = Modifier.weight(1f).padding(start = 8.dp, end = 8.dp))
            if (info && onDone != null) androidx.compose.material3.IconButton(onClick = onDone, modifier = Modifier.size(28.dp)) {
                androidx.compose.material3.Icon(Icons.Outlined.Close, "Close notice",
                    tint = Vayu.colors.muted, modifier = Modifier.size(18.dp))
            }
        }
        Text(n.body, color = Vayu.colors.ink2, fontSize = 14.sp, lineHeight = 20.sp, modifier = Modifier.padding(top = 4.dp, end = 8.dp))
        Row(Modifier.fillMaxWidth().padding(top = 6.dp, end = 4.dp).heightIn(min = 32.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(if (n.live) untilWords(n.endsAt) else "Ended", color = Vayu.colors.muted, fontSize = 12.sp, modifier = Modifier.weight(1f))
            if (more > 0) androidx.compose.material3.TextButton(onClick = onMore) { Text("+$more more", color = Vayu.colors.info, fontSize = 13.sp) }
            if (!info && onDone != null) androidx.compose.material3.Button(onClick = onDone,
                colors = androidx.compose.material3.ButtonDefaults.buttonColors(containerColor = Vayu.colors.primary, contentColor = Vayu.colors.onPrimary),
                contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 16.dp, vertical = 0.dp),
                modifier = Modifier.heightIn(min = 36.dp)) { Text("Got it", fontWeight = FontWeight.SemiBold) }
            else if (!info && onDone == null && n.done) Text("Read ✓", color = Vayu.colors.muted, fontSize = 12.sp)
        }
    }
}

/** The home screen's notices: the most important open one, "+N more" shows the rest. */
@androidx.compose.runtime.Composable
fun TopNotices(notices: List<Notice>, onNotice: (Long, Boolean) -> Unit) {
    val open = notices.filter { it.live && !it.done }
    val all = androidx.compose.runtime.saveable.rememberSaveable { androidx.compose.runtime.mutableStateOf(false) }
    val first = open.firstOrNull()?.id
    androidx.compose.runtime.LaunchedEffect(first) { first?.let { onNotice(it, false) } }
    (if (all.value) open else open.take(1)).forEachIndexed { i, n ->
        NoticeCard(n, onDone = { onNotice(n.id, true) }, more = if (!all.value && i == 0) open.size - 1 else 0, onMore = { all.value = true })
        androidx.compose.foundation.layout.Spacer(Modifier.size(12.dp))
    }
}

/** The bell's "Notices" part: every notice of the last 30 days, read only. */
fun LazyListScope.noticeRows(notices: List<Notice>) {
    if (notices.isEmpty()) return
    item { Text("NOTICES", color = Vayu.colors.muted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.7.sp,
        modifier = Modifier.padding(top = 18.dp, bottom = 8.dp)) }
    items(notices, key = { "notice-${it.id}" }) { n ->
        Box(Modifier.padding(bottom = 10.dp).then(if (!n.live || n.done) Modifier.alpha(0.75f) else Modifier)) { NoticeCard(n, null) }
    }
}
