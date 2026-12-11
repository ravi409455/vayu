package `in`.carcid.vayu.ui.expert

import `in`.carcid.vayu.core.forms.Kind
import `in`.carcid.vayu.ui.components.TimePick
import `in`.carcid.vayu.ui.components.DatePick
import `in`.carcid.vayu.ui.components.VayuSheet
import android.graphics.BitmapFactory
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.selection.toggleable
import androidx.compose.ui.focus.focusRequester
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AccessTime
import androidx.compose.material.icons.outlined.AttachFile
import androidx.compose.material.icons.outlined.PlayCircle
import androidx.compose.material.icons.outlined.CalendarMonth
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Draw
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.LocationOn
import androidx.compose.material.icons.outlined.PhotoCamera
import androidx.compose.material.icons.outlined.PhotoLibrary
import androidx.compose.material.icons.outlined.PictureAsPdf
import androidx.compose.material.icons.outlined.QrCodeScanner
import androidx.compose.material.icons.outlined.Videocam
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import `in`.carcid.vayu.core.draft.LocalFile
import `in`.carcid.vayu.core.forms.Field
import `in`.carcid.vayu.core.forms.Shown
import `in`.carcid.vayu.core.forms.Option
import `in`.carcid.vayu.core.forms.LookupLines
import `in`.carcid.vayu.core.forms.lookupLines
import `in`.carcid.vayu.core.rules.FormRules
import `in`.carcid.vayu.ui.components.ChoiceRow
import `in`.carcid.vayu.ui.components.StackedOption
import `in`.carcid.vayu.ui.components.ToggleChip
import `in`.carcid.vayu.ui.components.wholeAboveKeyboard
import `in`.carcid.vayu.ui.theme.Vayu
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.time.LocalDate
import java.time.LocalTime

/** How a choice question is laid out (approved rule, docs/android-requirements.md). */
enum class ChoiceLayout { ROW, STACK, LIST }

fun choiceLayout(labels: List<String>): ChoiceLayout = when {
    labels.size <= 4 && labels.all { it.length <= 12 } -> ChoiceLayout.ROW
    labels.size <= 8 -> ChoiceLayout.STACK
    else -> ChoiceLayout.LIST
}

/** What a question needs from around it: lists, files, and the actions that open other screens. */
class FieldEnv(
    val locked: Boolean,
    val list: (String) -> List<Pair<String, String>>,
    val types: List<Pair<String, String>>,
    val files: Map<String, LocalFile>,
    val now: () -> java.time.Instant,
    val onCamera: (Field) -> Unit,
    val onGallery: (Field) -> Unit,
    val onPickFile: (Field) -> Unit,
    val onSign: (Field) -> Unit,
    val onScan: (Field) -> Unit,
    val onOpenFile: (Field, LocalFile) -> Unit,
    val onLocate: (Field, (Map<String, Any?>?) -> Unit) -> Unit,
    val asset: suspend (String) -> ImageBitmap?,
    /** People for "pick a user" fields (Ops): id, name, role. Empty on the expert's phone. */
    val people: List<Triple<String, String, String>> = emptyList(),
    /** Does this master list take typed answers too (Admin's "Allow typed answers")? */
    val typedList: (String) -> Boolean = { false },
    /** Open a file only to look at it (a Show answer question's): no delete, no retake. */
    val onViewFile: (Field, LocalFile) -> Unit = { _, _ -> },
    /** What a Lookup question may pick, built from the phone's own jobs (empty where nothing is filled in). */
    val lookup: (Field) -> List<`in`.carcid.vayu.core.forms.LookupRow> = { emptyList() },
) {
    /** The same, but opening a file only shows it. */
    fun viewing() = FieldEnv(locked, list, types, files, now, onCamera, onGallery, onPickFile, onSign, onScan,
        onViewFile, onLocate, asset, people, typedList, onViewFile, lookup)
}

/** One question: label (with * when needed), its input, help or what is missing. */
@Composable
fun Question(f: Field, value: Any?, required: Boolean, missing: Boolean, error: String?, nested: Boolean,
             env: FieldEnv, note: (@Composable () -> Unit)? = null, onChange: (Any?) -> Unit) {
    val readOnly = env.locked || !f.editable
    val bar = Vayu.colors.warn
    Column(Modifier.fillMaxWidth().padding(vertical = 14.dp)) {
        // a follow-up question (shown because of the one above) hangs off it with an amber rule
        Column(Modifier.let { m -> if (!nested) m else m.drawBehind {
                drawRect(bar, size = androidx.compose.ui.geometry.Size(3.dp.toPx(), size.height)) }.padding(start = 16.dp) },
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (f.type != "image") Row {
                // the label wraps; the star and "0 of 1" keep their width (F-1: "0/o/f/1" stacked)
                Text(f.label, fontWeight = FontWeight.SemiBold, fontSize = 15.sp, color = Vayu.colors.ink,
                    modifier = Modifier.weight(1f, fill = false))
                if (required) Text(" *", fontWeight = FontWeight.SemiBold, color = Vayu.colors.bad, softWrap = false,
                    modifier = Modifier.semantics { contentDescription = "required" })
                if (f.isMedia && f.type != "signature") {
                    val n = (value as? List<*>)?.size ?: 0
                    Text("  $n of ${f.maxCount}", color = Vayu.colors.muted, fontSize = 13.sp, softWrap = false, maxLines = 1)
                }
            }
            Input(f, value, missing, readOnly, env, onChange)
            when {
                error != null && error != "required" -> Note(error, Vayu.colors.bad)
                missing -> Note("Needed" + (if (f.help.isNotBlank()) ": ${f.help}" else ""), Vayu.colors.bad)
                f.help.isNotBlank() -> Note(f.help, Vayu.colors.muted)
            }
            note?.invoke()                       // Ops: "Saved", "Suggested", under the answer
        }
    }
    HorizontalDivider(color = Vayu.colors.line)
}

@Composable
private fun Note(text: String, color: androidx.compose.ui.graphics.Color) =
    Text(text, fontSize = 13.sp, color = color, fontWeight = if (color == Vayu.colors.bad) FontWeight.Medium else FontWeight.Normal)

@Composable
private fun Input(f: Field, value: Any?, missing: Boolean, readOnly: Boolean, env: FieldEnv, onChange: (Any?) -> Unit) {
    when (f.fieldType.kind) {
        Kind.TEXT -> TextInput(f, value as? String ?: "", missing, readOnly, env,
            keyboard = if (f.type == "phone") KeyboardType.Phone else KeyboardType.Text) { onChange(it.ifEmpty { null }) }
        Kind.NUMBER -> TextInput(f, (value as? Double)?.let(::numberText) ?: (value as? String ?: ""),
            missing, readOnly, env, keyboard = KeyboardType.Decimal, stored = { it.toDoubleOrNull()?.let(::numberText) ?: it }) { t -> onChange(t.toDoubleOrNull() ?: if (t.isEmpty()) null else t) }
        Kind.WHEN -> DateInput(f, value as? String, readOnly, env, onChange)
        Kind.YES_NO -> {
            val sel = when (value) { true -> "Yes"; false -> "No"; else -> null }
            ChoiceRow(listOf("Yes" to null, "No" to null), sel) { if (!readOnly) onChange(if (it == sel) null else it == "Yes") }
        }
        Kind.CHOICE -> SingleChoice(f.label, f.options, value as? String, readOnly, onChange, typed = f.config["allow_typed"] == true)
        Kind.MULTI -> MultiChoice(f.label, f.options, (value as? List<*>)?.filterIsInstance<String>().orEmpty(), readOnly,
            f.config["allow_typed"] == true, onChange)
        Kind.LIST -> SingleChoice(f.label, env.list(f.config["list"] as? String ?: "").map { Option(it.first, it.second, false, null) },
            value as? String, readOnly, onChange, forceList = true, typed = env.typedList(f.config["list"] as? String ?: ""))
        Kind.FORM_CHOICE -> SingleChoice(f.label, env.types.map { Option(it.first, it.second, false, null) }, value as? String, readOnly, onChange, forceList = true)
        Kind.USER -> if (env.people.isEmpty()) Text(if (value == null) "—" else "Set by Ops", color = Vayu.colors.muted)
            else SingleChoice(f.label, env.people.filter { it.third == (f.config["role"] as? String ?: "expert") }.map { Option(it.first, it.second, false, null) },
                (value as? Number)?.toLong()?.toString(), readOnly, { onChange((it as? String)?.toDouble()) }, forceList = true)
        Kind.LOOKUP -> LookupInput(f, value, readOnly, env, onChange)
        Kind.GPS -> Gps(f, value, readOnly, env, onChange)
        Kind.MEDIA -> MediaTiles(f, value, readOnly, env)
        Kind.SIGNATURE -> Signature(f, value as? String, readOnly, env)
        Kind.IMAGE -> FormImage(f, env)
        Kind.SYSTEM -> Text(value?.toString() ?: "—", color = Vayu.colors.muted)
        Kind.CALC -> CalcValue(f, value)
        Kind.SHOW -> ShownAnswer(value as? Shown, env)
    }
}

private fun numberText(n: Double) = if (n % 1.0 == 0.0) n.toLong().toString() else n.toString()

/** A Calculation: its number large, or a quiet line while it waits (never the formula). [value] is
 *  what Filled.calcShown gives while filling, or the stored number when reading. */
@Composable
private fun CalcValue(f: Field, value: Any?) {
    val shown = value as? `in`.carcid.vayu.core.forms.CalcShown
        ?: (value as? Number)?.let { `in`.carcid.vayu.core.forms.CalcShown(`in`.carcid.vayu.core.forms.CalcShown.number(f, it.toDouble()), true) }
        ?: `in`.carcid.vayu.core.forms.CalcShown("Not worked out yet", false)
    if (shown.ready) Text(shown.text, fontSize = 22.sp, fontWeight = FontWeight.Bold, color = Vayu.colors.ink)
    else Text(shown.text, fontSize = 14.sp, color = Vayu.colors.warn, fontWeight = FontWeight.Medium)
}

/** Another question's answer, read-only, as it is now: photos and videos from the phone (offline
 *  too), anything else in words. Its source isn't in these forms, or is hidden: said so. */
@Composable
private fun ShownAnswer(shown: Shown?, env: FieldEnv) {
    val source = shown?.source
    val value = shown?.value
    when {
        shown == null || (source == null && !shown.fromBooking) ->
            Text("This question isn't in this inspection's forms.", color = Vayu.colors.muted)
        FormRules.isEmpty(value) -> Text("Not answered yet", color = Vayu.colors.muted)
        source != null && source.isMedia -> MediaTiles(source, value, readOnly = true, env = env.viewing())
        else -> Text(shownText(source, value, env), color = Vayu.colors.ink)
    }
}

/** An answer in the words the expert chose it by: option labels, list items, Yes/No, ₹. */
internal fun shownText(f: Field?, v: Any?, env: FieldEnv): String {
    fun one(x: Any?): String = when {
        x == null -> ""
        x is Boolean -> if (x) "Yes" else "No"
        f != null && f.options.isNotEmpty() -> f.options.firstOrNull { it.key == x }?.label ?: x.toString()
        f?.type == "master_list" -> env.list(f.config["list"] as? String ?: "").firstOrNull { it.first == x }?.second ?: x.toString()
        f?.type == "form_choice" -> env.types.firstOrNull { it.first == x }?.second ?: x.toString()
        x is Map<*, *> -> listOf(x["lat"], x["lng"]).joinToString(", ")
        // no comma under 10,000, so a year reads 2022 (as on the Ops phone)
        x is Number -> (if (x.toDouble() % 1.0 != 0.0) x.toString()
            else if (kotlin.math.abs(x.toDouble()) < 10_000) x.toLong().toString() else "%,d".format(x.toLong()))
            .let { if (f?.type == "currency") "₹$it" else it + ((f?.config?.get("unit") as? String)?.let { u -> " $u" } ?: "") }
        else -> x.toString()
    }
    return if (v is List<*>) v.joinToString(", ") { one(it) } else one(v)
}

@Composable
private fun TextInput(f: Field, value: String, missing: Boolean, readOnly: Boolean, env: FieldEnv,
                      keyboard: KeyboardType, stored: (String) -> String = { it }, onChange: (String) -> Unit) {
    // the letters as typed, shown at once; the answer they make may come back later, or written
    // another way ("12." is kept as 12), and replaces them only when it says something else
    var text by remember { mutableStateOf(value) }
    var seen by remember { mutableStateOf(value) }
    if (value != seen) { seen = value; if (stored(text) != value) text = value }
    val scan = f.type == "short_text" && f.config["scan"] == true && !readOnly
    val long = f.type == "long_text"
    Row(Modifier.fillMaxWidth().wholeAboveKeyboard().heightIn(min = if (long) 96.dp else 52.dp).clip(RoundedCornerShape(12.dp)).background(Vayu.colors.soft)
        .let { if (missing) it.border(2.dp, Vayu.colors.bad, RoundedCornerShape(12.dp)) else it }
        .padding(start = 14.dp, end = 6.dp), verticalAlignment = if (long) Alignment.Top else Alignment.CenterVertically) {
        if (f.type == "currency") Text("₹ ", color = Vayu.colors.muted)
        BasicTextField(text, { text = it; onChange(it) }, readOnly = readOnly, singleLine = !long,
            keyboardOptions = KeyboardOptions(keyboardType = keyboard),
            textStyle = MaterialTheme.typography.bodyLarge.copy(color = Vayu.colors.ink,
                fontFamily = if (scan) FontFamily.Monospace else FontFamily.Default),
            cursorBrush = SolidColor(Vayu.colors.ink),
            modifier = Modifier.weight(1f).padding(vertical = 14.dp).semantics { contentDescription = f.label })
        (f.config["unit"] as? String)?.takeIf { it.isNotBlank() }?.let { Text(it, color = Vayu.colors.muted, modifier = Modifier.padding(end = 10.dp)) }
        if (scan) IconButton(onClick = { env.onScan(f) }, modifier = Modifier.size(40.dp).clip(CircleShape).background(Vayu.colors.bg)) {
            Icon(Icons.Outlined.QrCodeScanner, contentDescription = "Scan with the camera", tint = Vayu.colors.ink)
        }
    }
}

@Composable
private fun DateInput(f: Field, value: String?, readOnly: Boolean, env: FieldEnv, onChange: (Any?) -> Unit) {
    if (f.config["auto"] == true) {
        // stamped once, when the question first shows; never typed
        LaunchedEffect(f.key) { if (value == null && !readOnly) onChange(stamp(f.type, env.now())) }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Icon(Icons.Outlined.AccessTime, contentDescription = null, tint = Vayu.colors.ok, modifier = Modifier.size(18.dp))
            Text(if (value == null) "…" else "Recorded · " + when (f.type) {
                "time" -> time12(value); "date" -> dayLabel(value, LocalDate.now()); else -> shortTime(value)
            }, color = Vayu.colors.ok, fontSize = 14.sp)
        }
        return
    }
    val shown = when {
        value == null -> "Choose…"
        f.type == "time" -> time12(value)
        f.type == "date" -> dayLabel(value, LocalDate.now()).let { if (it.isEmpty()) value else it }
        else -> whenStamp(value, LocalDate.now())
    }
    // "date", "time", or for a date-and-time the day first, then the time
    var picking by remember { mutableStateOf<String?>(null) }
    var day by remember { mutableStateOf<String?>(null) }
    val current = runCatching { LocalDate.parse(value!!.take(10)) }.getOrNull()
    if (picking == "date") DatePick(current ?: LocalDate.now(),
        // a booking can't be put in the past
        notBefore = if (f.key == "inspection_date") LocalDate.now() else null,
        onPick = { d -> picking = null; if (f.type == "date") onChange(d.toString()) else { day = d.toString(); picking = "time" } },
        onDismiss = { picking = null })
    if (picking == "time") TimePick(runCatching { LocalTime.parse(if (f.type == "time") value!!.take(5) else value!!.substring(11, 16)) }.getOrNull() ?: LocalTime.of(10, 0),
        onPick = { t ->
            picking = null
            val hm = "%02d:%02d".format(t.hour, t.minute)
            onChange(if (f.type == "time") hm else stamp("datetime", java.time.LocalDateTime.parse("${day}T$hm").atZone(java.time.ZoneId.systemDefault()).toInstant()))
        }, onDismiss = { picking = null })
    Row(Modifier.fillMaxWidth().heightIn(min = 52.dp).clip(RoundedCornerShape(12.dp)).background(Vayu.colors.soft)
        .clickable(enabled = !readOnly, role = Role.Button) { picking = if (f.type == "time") "time" else "date" }
        .padding(horizontal = 14.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(shown, color = if (value == null) Vayu.colors.muted else Vayu.colors.ink, modifier = Modifier.weight(1f))
        Icon(if (f.type == "time") Icons.Outlined.AccessTime else Icons.Outlined.CalendarMonth, contentDescription = null, tint = Vayu.colors.muted)
    }
}

private fun severityLabel(o: Option) = if (!o.isDefect) null
    else (o.severity ?: "minor").replaceFirstChar { it.uppercase() }

/** The option a typed text spells (any case), or the text itself, tidied: the server does the same. */
fun typedKey(options: List<Option>, text: String): String {
    val t = text.trim().replace(Regex("\\s+"), " ")
    return options.firstOrNull { it.label.trim().equals(t, ignoreCase = true) }?.key ?: t
}

/** Options whose name holds [q] (any case), names that start with it first. */
fun searchOptions(options: List<Option>, q: String): List<Option> {
    val t = q.trim()
    if (t.isEmpty()) return options
    val hit = options.filter { it.label.contains(t, ignoreCase = true) }
    return hit.filter { it.label.startsWith(t, ignoreCase = true) } + hit.filterNot { it.label.startsWith(t, ignoreCase = true) }
}

/** Answers that are not options (typed by the expert) shown as options of their own. */
private fun withTyped(options: List<Option>, chosen: List<String>) =
    chosen.filter { c -> options.none { it.key == c } }.map { Option(it, it, false, null) } + options

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SingleChoice(label: String, options: List<Option>, value: String?, readOnly: Boolean, onChange: (Any?) -> Unit,
                 forceList: Boolean = false, typed: Boolean = false) {
    val layout = if (forceList && options.size > 8) ChoiceLayout.LIST else choiceLayout(options.map { it.label })
    val pick = { key: String -> if (!readOnly) onChange(if (key == value) null else key) }
    var open by remember { mutableStateOf(false) }
    // a typed answer shows as one more (chosen) option next to the list's own
    val shown = withTyped(options, listOfNotNull(value))
    when (layout) {
        ChoiceLayout.ROW, ChoiceLayout.STACK -> Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (layout == ChoiceLayout.ROW && shown.size == options.size) {
                val byLabel = options.associateBy { it.label }
                ChoiceRow(options.map { it.label to it.chosenTone }, options.firstOrNull { it.key == value }?.label) { l -> byLabel[l]?.let { pick(it.key) } }
            } else shown.forEach { o -> StackedOption(o.label, o.key == value, severityLabel(o), o.chosenTone) { pick(o.key) } }
            if (typed && !readOnly) TypeOwnChip { open = true }
        }
        ChoiceLayout.LIST -> {
            Row(Modifier.fillMaxWidth().heightIn(min = 52.dp).clip(RoundedCornerShape(12.dp)).background(Vayu.colors.soft)
                .clickable(enabled = !readOnly, role = Role.Button) { open = true }.padding(horizontal = 14.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Text(options.firstOrNull { it.key == value }?.label ?: value ?: "Choose…",
                    color = if (value == null) Vayu.colors.muted else Vayu.colors.ink, modifier = Modifier.weight(1f))
                Icon(Icons.Outlined.ExpandMore, contentDescription = null, tint = Vayu.colors.muted)
            }
        }
    }
    if (open) PickSheet(label, options, listOfNotNull(value), multi = false, typed = typed, search = options.size > 8 || typed,
        onPick = { k -> pick(k); open = false }, onClose = { open = false })
}

/** A Lookup question: the picked entry as its row read; a tap opens the list the phone built from its
 *  own jobs (docs/plan-lookup-field.md). Nothing can be typed, so only a listed entry gets in. */
@Composable
private fun LookupInput(f: Field, value: Any?, readOnly: Boolean, env: FieldEnv, onChange: (Any?) -> Unit) {
    var rows by remember { mutableStateOf<List<`in`.carcid.vayu.core.forms.LookupRow>?>(null) }
    val label = ((value as? Map<*, *>)?.get("label") as? String)?.takeIf { it.isNotBlank() }
    val chosen = (value as? Map<*, *>)?.get("id") as? String
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    // the list reads every draft from storage: off the main thread
    Row(Modifier.fillMaxWidth().heightIn(min = 52.dp).clip(RoundedCornerShape(12.dp)).background(Vayu.colors.soft)
        .clickable(enabled = !readOnly, role = Role.Button) {
            scope.launch { rows = withContext(Dispatchers.IO) { env.lookup(f) } }
        }.padding(horizontal = 14.dp),
        verticalAlignment = Alignment.CenterVertically) {
        if (label == null) Text(if (readOnly) "—" else "Choose…", color = Vayu.colors.muted, modifier = Modifier.weight(1f))
        else LookupLinesText(lookupLines(label, todayLabel()), subLines = 1, modifier = Modifier.weight(1f).padding(vertical = 10.dp))
        if (!readOnly) Icon(Icons.Outlined.ExpandMore, contentDescription = null, tint = Vayu.colors.muted)
    }
    rows?.let { list ->
        if (list.isEmpty()) Text("Nothing to pick yet.", color = Vayu.colors.muted, modifier = Modifier.padding(top = 6.dp))
        else PickSheet(f.label, list.map { Option(it.id, it.label.ifBlank { it.id }, false, null) }, listOfNotNull(chosen),
            multi = false, typed = false, search = list.size > 8, cards = true,
            onPick = { k -> list.firstOrNull { it.id == k }?.let { onChange(it.answer) }; rows = null }, onClose = { rows = null })
    }
}

/** "+ Type your own" under a short list that takes typed answers: opens the pick sheet. */
@Composable
private fun TypeOwnChip(onClick: () -> Unit) {
    Box(Modifier.heightIn(min = 42.dp).clip(RoundedCornerShape(21.dp))
        .border(1.dp, Vayu.colors.line2, RoundedCornerShape(21.dp))
        .clickable(role = Role.Button, onClick = onClick).padding(horizontal = 16.dp), contentAlignment = Alignment.Center) {
        Text("+ Type your own", color = Vayu.colors.muted)
    }
}

/** The one sheet every list opens (owner, 2026-12-02): a search box when the list is long or takes
 *  typed answers, the matching options (names that start with the text first), and, when the list
 *  takes typed answers, "+ Use as is" at the bottom unless the text is exactly an option. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PickSheet(title: String, options: List<Option>, chosen: List<String>, multi: Boolean, typed: Boolean,
                      search: Boolean, onPick: (String) -> Unit, onClose: () -> Unit, cards: Boolean = false) {
    val today = remember { todayLabel() }
    var q by remember { mutableStateOf("") }
    val all = withTyped(options, chosen)
    val text = q.trim().replace(Regex("\\s+"), " ")
    val useAsIs = typed && text.isNotEmpty() && all.none { it.label.equals(text, ignoreCase = true) }
    VayuSheet(onClose, footer = if (!useAsIs) null else { {
        Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).clickable(role = Role.Button) { onPick(typedKey(options, text)); q = "" }
            .padding(horizontal = 20.dp), verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Box(Modifier.size(22.dp).border(1.5.dp, Vayu.colors.info, RoundedCornerShape(6.dp)), contentAlignment = Alignment.Center) {
                Text("+", color = Vayu.colors.info, fontWeight = FontWeight.Bold)
            }
            Text(androidx.compose.ui.text.buildAnnotatedString {
                append("Use as is: ")
                withStyle(androidx.compose.ui.text.SpanStyle(color = Vayu.colors.ink, fontWeight = FontWeight.Medium)) { append("“$text”") }
            }, color = Vayu.colors.info, maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f))
        }
        Spacer(Modifier.height(8.dp))
    } }) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(title, fontWeight = FontWeight.Bold, fontSize = 17.sp, color = Vayu.colors.ink, modifier = Modifier.weight(1f))
            if (multi) Box(Modifier.clip(RoundedCornerShape(10.dp)).background(Vayu.colors.primary)
                .clickable(role = Role.Button, onClick = onClose).padding(horizontal = 16.dp, vertical = 8.dp)) {
                Text("Done", color = Vayu.colors.onPrimary, fontWeight = FontWeight.Medium)
            }
        }
        if (search) {
            val focus = remember { androidx.compose.ui.focus.FocusRequester() }
            Row(Modifier.padding(horizontal = 20.dp).fillMaxWidth().height(48.dp).clip(RoundedCornerShape(12.dp))
                .background(Vayu.colors.soft).padding(start = 14.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.weight(1f)) {
                    if (q.isEmpty()) Text(if (typed) "Search or type your own" else "Search", color = Vayu.colors.muted)
                    BasicTextField(q, { q = it.take(TYPED_MAX) }, singleLine = true,
                        textStyle = MaterialTheme.typography.bodyLarge.copy(color = Vayu.colors.ink),
                        cursorBrush = SolidColor(Vayu.colors.ink),
                        modifier = Modifier.fillMaxWidth().focusRequester(focus).semantics { contentDescription = "Search $title" })
                }
                if (q.isNotEmpty()) IconButton(onClick = { q = "" }) {
                    Icon(Icons.Outlined.Close, contentDescription = "Clear the search", tint = Vayu.colors.muted)
                }
            }
            // a list you can type into opens ready to type
            if (typed) LaunchedEffect(Unit) { runCatching { focus.requestFocus() } }
            Spacer(Modifier.height(4.dp))
        }
        val shown = searchOptions(all, q)
        if (shown.isEmpty()) Text("No match for “$text”." + if (typed) "" else " Try another spelling.",
            color = Vayu.colors.muted, modifier = Modifier.padding(horizontal = 20.dp, vertical = 14.dp))
        LazyColumn(Modifier.fillMaxWidth().heightIn(max = 520.dp)) {
            items(shown, key = { it.key }) { o ->
                val on = o.key in chosen
                if (cards) {
                    LookupCard(lookupLines(o.label, today), on) { onPick(o.key) }
                    return@items
                }
                Row(Modifier.fillMaxWidth().heightIn(min = 52.dp)
                    .let { m -> if (multi) m.toggleable(on, role = Role.Checkbox) { onPick(o.key) } else m.clickable(role = Role.Button) { onPick(o.key) } }
                    .padding(horizontal = 20.dp), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    if (multi) CheckBox(on)
                    Text(boldMatch(o.label, q), color = Vayu.colors.ink, modifier = Modifier.weight(1f),
                        fontWeight = if (on && !multi) FontWeight.SemiBold else FontWeight.Normal)
                    if (on && !multi) Icon(Icons.Outlined.Check, contentDescription = "Chosen", tint = Vayu.colors.ink)
                }
            }
        }
        Spacer(Modifier.height(16.dp))
    }
}

/** Today as a Lookup label writes dates, India time. */
private fun todayLabel(): String = java.time.LocalDate.now(java.time.ZoneId.of("Asia/Kolkata"))
    .format(java.time.format.DateTimeFormatter.ofPattern("dd-MM-yyyy"))

/** A Lookup row in the list (owner, 2026-12-11, prototype B): its own box, name bold on one line,
 *  time on the right, ID and address grey on at most two lines; the chosen one has a blue edge. */
@Composable
private fun LookupCard(lines: LookupLines, on: Boolean, onClick: () -> Unit) {
    val shape = RoundedCornerShape(14.dp)
    Row(Modifier.padding(horizontal = 16.dp, vertical = 4.dp).fillMaxWidth().clip(shape)
        .background(if (on) Vayu.colors.soft else Vayu.colors.bg)
        .border(if (on) 1.5.dp else 1.dp, if (on) Vayu.colors.info else Vayu.colors.line2, shape)
        .clickable(role = Role.Button, onClick = onClick).padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        LookupLinesText(lines, subLines = 2, modifier = Modifier.weight(1f))
        if (on) Icon(Icons.Outlined.Check, contentDescription = "Chosen", tint = Vayu.colors.info)
    }
}

@Composable
private fun LookupLinesText(lines: LookupLines, subLines: Int, modifier: Modifier = Modifier) {
    val cut = androidx.compose.ui.text.style.TextOverflow.Ellipsis
    Column(modifier) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(lines.title, color = Vayu.colors.ink, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = cut,
                modifier = Modifier.weight(1f))
            if (lines.time.isNotEmpty()) Text(lines.time, color = Vayu.colors.ink, fontSize = 14.sp, maxLines = 1)
        }
        if (lines.sub.isNotEmpty()) Text(lines.sub, color = Vayu.colors.muted, fontSize = 14.sp, maxLines = subLines,
            overflow = cut, modifier = Modifier.padding(top = 2.dp))
    }
}

/** [label] with the searched text in bold, so the eye finds why it matched. */
private fun boldMatch(label: String, q: String) = androidx.compose.ui.text.buildAnnotatedString {
    val t = q.trim(); val i = if (t.isEmpty()) -1 else label.indexOf(t, ignoreCase = true)
    if (i < 0) { append(label); return@buildAnnotatedString }
    append(label.substring(0, i))
    withStyle(androidx.compose.ui.text.SpanStyle(fontWeight = FontWeight.Bold)) { append(label.substring(i, i + t.length)) }
    append(label.substring(i + t.length))
}

@Composable
private fun CheckBox(on: Boolean) =
    Box(Modifier.size(22.dp).clip(RoundedCornerShape(6.dp)).background(if (on) Vayu.colors.primary else Vayu.colors.soft),
        contentAlignment = Alignment.Center) {
        if (on) Icon(Icons.Outlined.Check, contentDescription = null, tint = Vayu.colors.onPrimary, modifier = Modifier.size(16.dp))
    }

/** A typed list answer, in characters (the server's limit). */
const val TYPED_MAX = 100

/** A multi-choice answer after tapping [key]: an answer that "Clears the other answers" ("OK")
 *  stands alone; picking it drops the rest, and picking another (or typing one) drops it. The web's
 *  pickMulti and the server's ONLY_ALONE check are the same rule. */
internal fun pickMulti(options: List<Option>, chosen: List<String>, key: String): List<String> {
    if (key in chosen) return chosen - key
    val alone = options.filter { it.alone }.map { it.key }.toSet()
    return if (key in alone) listOf(key) else chosen.filterNot { it in alone } + key
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun MultiChoice(label: String, options: List<Option>, chosen: List<String>, readOnly: Boolean, typed: Boolean,
                        onChange: (Any?) -> Unit) {
    var open by remember { mutableStateOf(false) }
    val toggle = { key: String ->
        if (!readOnly) onChange(pickMulti(options, chosen, key).ifEmpty { null })
    }
    if (options.size <= 8) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        withTyped(options, chosen).forEach { o -> ToggleChip(o.label, o.key in chosen, answer = true, tone = o.chosenTone) { toggle(o.key) } }
        if (typed && !readOnly) TypeOwnChip { open = true }
    } else {
        // a long list: the chosen answers on the field; the sheet to search, tick and type (as single choice)
        val labels = chosen.map { c -> options.firstOrNull { it.key == c }?.label ?: c }
        Row(Modifier.fillMaxWidth().heightIn(min = 52.dp).clip(RoundedCornerShape(12.dp)).background(Vayu.colors.soft)
            .clickable(enabled = !readOnly, role = Role.Button) { open = true }.padding(horizontal = 14.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Text(if (labels.isEmpty()) "Choose one or more…" else labels.joinToString(", "),
                color = if (labels.isEmpty()) Vayu.colors.muted else Vayu.colors.ink, modifier = Modifier.weight(1f))
            Icon(Icons.Outlined.ExpandMore, contentDescription = null, tint = Vayu.colors.muted)
        }
    }
    if (open) PickSheet(label, options, chosen, multi = true, typed = typed, search = options.size > 8 || typed,
        onPick = { k ->
            // a typed answer that matches one already chosen (any case) is not added twice
            if (k in chosen || chosen.none { it.equals(k, ignoreCase = true) }) toggle(k)
        }, onClose = { open = false })
}

@Composable
private fun Gps(f: Field, value: Any?, readOnly: Boolean, env: FieldEnv, onChange: (Any?) -> Unit) {
    val ctx = LocalContext.current
    var state by remember { mutableStateOf("idle") }
    val auto = f.config["auto"] != false
    val locate = { state = "busy"; env.onLocate(f) { fix -> state = if (fix == null) "unavailable" else "idle"; if (fix != null) onChange(fix) } }
    // ask for location here (the check-in comes before any photo); then read it
    val ask = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestMultiplePermissions()) { got ->
        if (got.values.any { it }) locate() else state = "denied"
    }
    val capture = {
        when {
            !`in`.carcid.vayu.core.media.Locator.allowed(ctx) -> ask.launch(arrayOf(android.Manifest.permission.ACCESS_FINE_LOCATION, android.Manifest.permission.ACCESS_COARSE_LOCATION))
            !`in`.carcid.vayu.core.media.Locator.enabled(ctx) -> state = "off"
            else -> locate()
        }
    }
    LaunchedEffect(f.key) { if (value == null && !readOnly && auto) capture() }
    val v = value as? Map<*, *>
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Icon(Icons.Outlined.LocationOn, contentDescription = null, tint = if (v != null) Vayu.colors.ok else Vayu.colors.muted, modifier = Modifier.size(18.dp))
        Text(when {
            v != null -> "Location recorded" + ((v["lat"] as? Number)?.let { lat -> (v["lng"] as? Number)?.let { lng -> " · %.4f, %.4f".format(lat.toDouble(), lng.toDouble()) } } ?: "") +
                ((v["accuracy"] as? Number)?.let { " (±${it.toInt()} m)" } ?: "")
            state == "busy" -> "Finding your location…"
            state == "off" -> "Location is off on this phone"
            state == "denied" -> "Location not allowed for Vayu"
            state == "unavailable" -> "GPS unavailable"
            else -> "Not recorded yet"
        }, color = if (v != null) Vayu.colors.ok else if (state == "off" || state == "denied") Vayu.colors.warn else Vayu.colors.muted,
            fontSize = 14.sp, modifier = Modifier.weight(1f))
        if (!readOnly && state != "busy" && (v != null || state != "idle" || !auto))
            Text(when { v != null -> "Update"; state == "off" -> "Turn on"; state == "denied" -> "Allow"; state == "unavailable" -> "Try again"; else -> "Capture" },
                color = Vayu.colors.info, fontWeight = FontWeight.SemiBold, fontSize = 14.sp,
                modifier = Modifier.clickable(role = Role.Button) {
                    when (state) {
                        "off" -> { ctx.startActivity(android.content.Intent(android.provider.Settings.ACTION_LOCATION_SOURCE_SETTINGS)); state = "idle" }
                        "denied" -> ctx.startActivity(android.content.Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                            android.net.Uri.fromParts("package", ctx.packageName, null)))
                        else -> capture()
                    }
                }.padding(6.dp))
    }
    // back from Settings with Location on: try again by itself
    androidx.lifecycle.compose.LifecycleResumeEffect(state) {
        if (state == "idle" && v == null && !readOnly && auto && `in`.carcid.vayu.core.media.Locator.enabled(ctx) && `in`.carcid.vayu.core.media.Locator.allowed(ctx)) locate()
        onPauseOrDispose {}
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun MediaTiles(f: Field, value: Any?, readOnly: Boolean, env: FieldEnv) {
    val ids = (value as? List<*>)?.filterIsInstance<String>().orEmpty()
    val mode = if (f.type == "file") "upload" else (f.config["capture"] as? String ?: "both")
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        ids.forEach { id -> env.files[id]?.let { Tile(f, it, env) } }
        if (!readOnly && ids.size < f.maxCount) {
            if (mode != "upload") AddTile(if (f.type == "video") Icons.Outlined.Videocam else Icons.Outlined.PhotoCamera, "Camera",
                if (f.type == "video") "Record a video" else "Take a photo") { env.onCamera(f) }
            if (mode == "both" && f.type != "file") AddTile(Icons.Outlined.PhotoLibrary, "Gallery", "Pick from gallery") { env.onGallery(f) }
            if (f.type == "file") AddTile(Icons.Outlined.AttachFile, "Add file", "Add a file") { env.onPickFile(f) }
        }
    }
}

@Composable
private fun AddTile(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String, description: String, onClick: () -> Unit) {
    Column(Modifier.size(76.dp).clip(RoundedCornerShape(12.dp)).background(Vayu.colors.soft)
        .border(BorderStroke(1.5.dp, Vayu.colors.line2), RoundedCornerShape(12.dp))
        .clickable(role = Role.Button, onClick = onClick).semantics { contentDescription = description },
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
        Icon(icon, contentDescription = null, tint = Vayu.colors.ink2, modifier = Modifier.size(22.dp))
        Text(label, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink2)
    }
}

/** A small preview of a picture on the phone (decoded at tile size, off the main thread). */
@Composable
fun rememberThumb(path: String, size: Int = 160): ImageBitmap? = produceState<ImageBitmap?>(null, path) {
    value = withContext(Dispatchers.IO) { `in`.carcid.vayu.core.media.thumb(path, size) }
}.value

@Composable
private fun Tile(f: Field, file: LocalFile, env: FieldEnv) {
    val thumb = if (file.contentType.startsWith("image/") || file.kind == "video") rememberThumb(file.path) else null
    val status = when { file.sent -> "sent"; file.error != null -> "not sent"; file.progress > 0f -> "sending"; else -> "waiting to send" }
    Box(Modifier.size(76.dp).clip(RoundedCornerShape(12.dp)).background(Vayu.colors.illo)
        .clickable(role = Role.Button) { env.onOpenFile(f, file) }.semantics { contentDescription = "${file.label}, $status" },
        contentAlignment = Alignment.Center) {
        if (thumb != null) Image(thumb, null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
        if (thumb != null && file.kind == "video") Icon(Icons.Outlined.PlayCircle, null, tint = androidx.compose.ui.graphics.Color.White,
            modifier = Modifier.size(30.dp))
        if (thumb == null) Icon(when { file.kind == "video" -> Icons.Outlined.Videocam; file.contentType == "application/pdf" -> Icons.Outlined.PictureAsPdf; else -> Icons.Outlined.Image },
            contentDescription = null, tint = Vayu.colors.muted)
        when {
            file.sent -> Box(Modifier.align(Alignment.BottomEnd).padding(5.dp).size(18.dp).clip(CircleShape).background(Vayu.colors.ok),
                contentAlignment = Alignment.Center) { Icon(Icons.Outlined.Check, null, tint = androidx.compose.ui.graphics.Color.White, modifier = Modifier.size(12.dp)) }
            file.error != null -> Icon(Icons.Outlined.ErrorOutline, null, tint = Vayu.colors.bad,
                modifier = Modifier.align(Alignment.BottomEnd).padding(4.dp).size(18.dp).clip(CircleShape).background(Vayu.colors.bg))
            file.progress > 0f -> Box(Modifier.align(Alignment.BottomCenter).padding(8.dp).fillMaxWidth().height(4.dp)
                .clip(RoundedCornerShape(2.dp)).background(androidx.compose.ui.graphics.Color.Black.copy(alpha = .15f))) {
                Box(Modifier.fillMaxWidth(file.progress).height(4.dp).background(Vayu.colors.info))
            }
        }
    }
}

@Composable
private fun Signature(f: Field, value: String?, readOnly: Boolean, env: FieldEnv) {
    val file = value?.let { env.files[it] }
    if (file != null) Box(Modifier.fillMaxWidth().height(120.dp).clip(RoundedCornerShape(12.dp)).background(androidx.compose.ui.graphics.Color.White)
        .border(BorderStroke(1.dp, Vayu.colors.line2), RoundedCornerShape(12.dp))
        .clickable(enabled = !readOnly, role = Role.Button) { env.onSign(f) }) {
        rememberThumb(file.path, 600)?.let { Image(it, "Signature", contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize()) }
    } else if (!readOnly) AddTile(Icons.Outlined.Draw, "Sign", "Sign here") { env.onSign(f) }
    else Text("—", color = Vayu.colors.muted)
}

@Composable
private fun FormImage(f: Field, env: FieldEnv) {
    val id = f.config["asset"] as? String
    val bmp = produceState<ImageBitmap?>(null, id) { value = id?.let { env.asset(it) } }.value
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (f.label.isNotBlank()) Text(f.label, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink)
        if (bmp != null) Image(bmp, f.label, contentScale = ContentScale.FillWidth,
            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)))
        else Text(if (id == null) "No picture." else "The picture shows once the phone has signal.", color = Vayu.colors.muted, fontSize = 13.sp)
    }
}

/** Answered for counting ("1 of 2"): media and lists count when not empty. */
fun answered(v: Any?) = !FormRules.isEmpty(v)

/** A big close (X) used on full-screen tools. */
@Composable
fun CloseButton(description: String, onClick: () -> Unit, tint: androidx.compose.ui.graphics.Color = Vayu.colors.ink) =
    IconButton(onClick = onClick) { Icon(Icons.Outlined.Close, contentDescription = description, tint = tint) }

/** Helper for screens that need a file in the draft's folder. */
fun newFile(dir: File, ext: String): File = File(dir, "${java.util.UUID.randomUUID()}.$ext")
