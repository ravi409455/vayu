package `in`.carcid.vayu.ui.ops

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.platform.LocalContext
import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.core.api.ENTRY_OWNER
import `in`.carcid.vayu.core.draft.LocalFile
import `in`.carcid.vayu.core.draft.transfer
import `in`.carcid.vayu.core.media.copyIn
import `in`.carcid.vayu.core.media.shrinkPhoto
import `in`.carcid.vayu.core.media.say
import `in`.carcid.vayu.core.media.UNREADABLE_PICTURE
import `in`.carcid.vayu.ui.expert.CameraScreen
import `in`.carcid.vayu.ui.expert.FieldEnv
import `in`.carcid.vayu.ui.expert.FileReview
import `in`.carcid.vayu.ui.expert.SignatureScreen
import `in`.carcid.vayu.ui.expert.newFile
import `in`.carcid.vayu.core.sha256
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.util.UUID
import androidx.compose.foundation.background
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.outlined.List
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.TextButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInParent
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import `in`.carcid.vayu.core.api.answerErrors
import `in`.carcid.vayu.core.forms.Field
import `in`.carcid.vayu.core.forms.Filled
import `in`.carcid.vayu.core.forms.FormTree
import `in`.carcid.vayu.core.forms.answerProblem
import `in`.carcid.vayu.core.forms.refusalText
import `in`.carcid.vayu.core.ops.MediaItem
import `in`.carcid.vayu.core.ops.o
import `in`.carcid.vayu.core.ops.rows
import `in`.carcid.vayu.core.rules.FormRules
import `in`.carcid.vayu.core.rules.JsonLogic
import `in`.carcid.vayu.core.s
import `in`.carcid.vayu.ui.components.PrimaryButton
import `in`.carcid.vayu.ui.components.SoftButton
import `in`.carcid.vayu.ui.components.VayuSheet
import `in`.carcid.vayu.ui.components.VayuTopBar
import `in`.carcid.vayu.ui.expert.Question
import `in`.carcid.vayu.ui.expert.whenStamp
import `in`.carcid.vayu.ui.theme.Vayu
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/* Forms filled on their own (docs/plan-custom-forms-impl.md, step 5), on the Ops phone: the Forms
 * tab, a form's entries, filling one, and one entry read like a booking's inspection data. Online
 * only: what is typed stays on this screen until the server takes it. */

private const val NS = "entry"
private val FILE_KINDS = setOf("photo", "video", "file", "signature")

/** One form this person may use (GET entry-forms). */
data class EntryFormRow(val id: Int, val name: String, val active: Boolean, val prefix: String, val version: Int?,
                        val entries: Int, val myDrafts: Int, val canFill: Boolean,
                        /** a PDF layout is published: entries offer Share PDF */
                        val hasPdf: Boolean = false,
                        /** submitted entries offer Clone to whoever may fill the form */
                        val allowClone: Boolean = false) : java.io.Serializable {
    companion object {
        fun of(o: JsonObject) = EntryFormRow(o.int("id") ?: 0, o.s("name"), o.s("is_active") == "true", o.s("entry_prefix"),
            o.int("version"), o.int("entries") ?: 0, o.int("my_drafts") ?: 0, o.o("can").s("fill") == "true",
            o.s("has_pdf") == "true", o.s("allow_clone") == "true")
    }
}

/** One entry (GET entries/{id}). */
data class EntryRow(val id: String, val form: Int, val version: Int?, val entryId: String, val status: String,
                    val answers: Map<String, Any?>, val rowVersion: Int, val by: String, val createdAt: String,
                    val submittedAt: String, val can: Set<String>) {
    val draft get() = status == "draft"
    val title get() = entryId.ifBlank { "Draft" }

    companion object {
        @Suppress("UNCHECKED_CAST")
        fun of(o: JsonObject) = EntryRow(o.s("id"), o.int("form") ?: 0, o.int("version"), o.s("entry_id"), o.s("status"),
            (JsonLogic.fromJson(o["answers"]) as? Map<String, Any?>).orEmpty(), o.int("row_version") ?: 0,
            o.o("created_by").s("name"), o.s("created_at"), o.s("submitted_at"),
            o.o("can").filterValues { (it as? JsonPrimitive)?.content == "true" }.keys)
    }
}

/** The Forms tab: the forms this person may fill or look into. */
@Composable
fun EntryFormsScreen(env: OpsEnv, needs: Int, onBell: () -> Unit, onProfile: () -> Unit, onOpen: (EntryFormRow) -> Unit,
                     bottomBar: @Composable () -> Unit) {
    val load = rememberLoad(env, "entry-forms")
    val forms = load.value?.data?.rows().orEmpty().map(EntryFormRow::of)
    Column(Modifier.fillMaxSize().background(Vayu.colors.bg)) {
        VayuTopBar("Forms", env.me.initials, bellCount = needs, onBell = onBell, onProfile = onProfile)
        OfflineNote(load.value)
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)) {
            if (load.value != null && forms.isEmpty()) Text("No forms for you yet.", color = Vayu.colors.muted, modifier = Modifier.padding(top = 16.dp))
            forms.forEach { f ->
                Column(Modifier.fillMaxWidth().clickable(role = Role.Button) { onOpen(f) }.padding(vertical = 14.dp)) {
                    Text(f.name + if (f.active) "" else " · switched off", fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink)
                    Text("${f.entries} ${if (f.entries == 1) "entry" else "entries"}" + if (f.myDrafts > 0) " · ${f.myDrafts} draft${if (f.myDrafts == 1) "" else "s"} of yours" else "",
                        fontSize = 13.sp, color = Vayu.colors.muted)
                }
                HorizontalDivider(color = Vayu.colors.line)
            }
        }
        bottomBar()
    }
}

/** A form's entries: search, Entries / My drafts / Archived, and + New entry. */
@Composable
fun EntryListScreen(env: OpsEnv, form: EntryFormRow, onBack: () -> Unit, onOpen: (String) -> Unit, onNew: () -> Unit) {
    var status by rememberSaveable { mutableStateOf("submitted") }
    var typed by rememberSaveable { mutableStateOf("") }
    var q by remember { mutableStateOf(typed) }
    LaunchedEffect(typed) { delay(300); q = typed }               // one request when typing stops
    val query = "status=$status" + if (q.isNotBlank()) "&q=${java.net.URLEncoder.encode(q.trim(), "UTF-8")}" else ""
    val load = rememberLoad(env, "entry-forms/${form.id}/entries?$query")
    val rows = load.value?.data?.rows().orEmpty().map(EntryRow::of)
    val tree = rememberLoad(env, form.version?.let { "form-versions/$it" }).value?.data?.let { FormTree.parse(it as JsonObject) }
    // the row's second line: the form's first two answers, as the web's default columns
    val firstTwo = tree?.fields.orEmpty().filter { it.type !in FILE_KINDS && it.fieldType.answerable }.take(2)
    BackHandler(onBack = onBack)
    Box(Modifier.fillMaxSize().background(Vayu.colors.bg)) {
        Column(Modifier.fillMaxSize()) {
            SubHeader(form.name, "Entries numbered ${form.prefix}", onBack)
            OutlinedTextField(typed, { typed = it }, placeholder = { Text("Search entry ID or answers") }, singleLine = true,
                modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 6.dp))
            Tabs(listOf("submitted" to "Entries", "draft" to "My drafts", "archived" to "Archived"), status) { status = it }
            OfflineNote(load.value)
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)) {
                if (load.value != null && rows.isEmpty()) Text("Nothing here.", color = Vayu.colors.muted, modifier = Modifier.padding(top = 16.dp))
                rows.forEach { e ->
                    Column(Modifier.fillMaxWidth().clickable(role = Role.Button) { onOpen(e.id) }.padding(vertical = 12.dp)) {
                        Text(e.title, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink)
                        val line = firstTwo.mapNotNull { f -> e.answers[f.key]?.let { answerText(f, it, env) } }.joinToString(" · ")
                        if (line.isNotBlank()) Text(line, fontSize = 13.sp, color = Vayu.colors.ink2, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text("${e.by} · ${whenStamp(e.submittedAt.ifBlank { e.createdAt }, env.today())}", fontSize = 12.sp, color = Vayu.colors.muted)
                    }
                    HorizontalDivider(color = Vayu.colors.line)
                }
                Spacer(Modifier.height(88.dp))
            }
        }
        if (form.canFill && form.active && load.value?.offline != true)
            PrimaryButton("+ New entry", onNew, Modifier.align(Alignment.BottomEnd).padding(20.dp))
    }
}

/** Filling a new entry (nothing exists until Save draft or Submit) or changing a draft or a submitted one.
 *  Changes go onto the form's newest version, as on the web. What is typed is also kept on the phone until
 *  the server takes it (the app may be closed meanwhile). Photos, videos, files and signatures go to a
 *  saved entry, sent as soon as they are taken or picked; a new entry is saved as a draft first, as on the web. */
@Composable
fun EntryFillScreen(env: OpsEnv, form: EntryFormRow, entryId: String?,
                    /** Clone: a new entry starting with that entry's answers (no files) */
                    cloneOf: String?, onBack: () -> Unit,
                    /** the entry's id; [editing]: a new entry was saved as a draft, open it to go on (files can be added now) */
                    onSaved: (id: String, editing: Boolean) -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val dir = remember { File(ctx.cacheDir, "entry-files").apply { mkdirs() } }
    val entryLoad = rememberLoad(env, entryId?.let { "entries/$it" })
    val entry = (entryLoad.value?.data as? JsonObject)?.let(EntryRow::of)
    val tree = rememberLoad(env, form.version?.let { "form-versions/$it" }).value?.data?.let { FormTree.parse(it as JsonObject) }
    // kept across a turn of the phone and a trip to the background, and in a file until the server takes it
    var values by rememberSaveable(entryId) { mutableStateOf<Map<String, Any?>?>(null) }
    var base by rememberSaveable(entryId) { mutableStateOf<Int?>(null) }        // the row version the typing began on
    // the saved answers at [base]: kept across a turn of the phone like the typing itself
    var origin by rememberSaveable(entryId) { mutableStateOf<Map<String, Any?>?>(null) }
    var stale by rememberSaveable(entryId) { mutableStateOf(false) }             // refused: someone else saved first
    var restored by rememberSaveable(entryId) { mutableStateOf(false) }
    var errors by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var words by remember { mutableStateOf<String?>(null) }
    var files by remember { mutableStateOf<Map<String, LocalFile>>(emptyMap()) }
    var tool by remember { mutableStateOf<EntryTool?>(null) }
    var picking by remember { mutableStateOf<Field?>(null) }
    var taken by remember { mutableStateOf(false) }           // the server took it: keep no copy
    val media = tree?.fields.orEmpty().filter { it.type in FILE_KINDS }.associateBy { it.key }
    // the answers the form's rules (what shows, what's required) were last worked out on: while
    // typing, a moment after the last letter, so each letter doesn't work out the whole form again
    var typing by remember { mutableStateOf(false) }
    var ruled by remember { mutableStateOf(values) }
    LaunchedEffect(values) { if (typing && ruled != null) delay(TYPING_PAUSE_MS); ruled = values }
    val sourceLoad = cloneOf?.let { rememberLoad(env, "entries/$it") }
    val source = (sourceLoad?.value?.data as? JsonObject)?.let(EntryRow::of)
    LaunchedEffect(entry?.rowVersion, source, tree) {
        if (values != null || (entryId != null && entry == null)) return@LaunchedEffect
        if (cloneOf != null) { if (source != null && tree != null) values = tree.cloneAnswers(source.answers); return@LaunchedEffect }
        val kept = withContext(Dispatchers.IO) { env.data.typed(form.id, entryId) }
        if (kept != null) {
            values = kept.second; base = kept.first; restored = true
            origin = withContext(Dispatchers.IO) { env.data.typedOrigin(form.id, entryId) }
        } else { values = entry?.answers ?: emptyMap(); base = entry?.rowVersion; origin = entry?.answers }
    }
    // someone else saved first (STALE_ENTRY): their version is loaded, and the typing moves onto it.
    // An answer this person changed stays theirs to save; one the other person also changed shows
    // the other person's, said by name, never overwritten (Android review SE-C-4)
    LaunchedEffect(stale, entry?.rowVersion) {
        val e = entry ?: return@LaunchedEffect
        val v = values ?: return@LaunchedEffect
        if (!stale || e.rowVersion == base) return@LaunchedEffect
        // compared as they are sent (a number typed here and one read from the server are the same 5)
        fun same(a: Any?, b: Any?) = JsonLogic.toJson(a) == JsonLogic.toJson(b)
        val theirs = e.answers
        // a copy kept before origins were kept: unknown what was mine, so theirs wins wherever we differ
        val from = origin ?: theirs
        val keys = v.keys + from.keys + theirs.keys
        val mine = keys.filter { it !in media && !same(v[it], from[it]) }.toSet()
        val clash = keys.filter { it !in media && !same(v[it], theirs[it]) && (origin == null || (it in mine && !same(theirs[it], from[it]))) }.toSet()
        // files: whoever changed the question wins; both changed a list of files: both people's files stay
        val fileClash = mutableSetOf<String>()
        val files = media.keys.filter { it in v || it in theirs }.associateWith { k ->
            val minesChanged = origin != null && !same(v[k], from[k])
            when {
                !minesChanged -> theirs[k]
                same(theirs[k], from[k]) -> v[k]
                v[k] is List<*> || theirs[k] is List<*> ->
                    (fileIds(theirs[k]) + fileIds(v[k]).filterNot { it in fileIds(from[k]) }).distinct()
                else -> theirs[k].also { fileClash += k }
            }
        }
        values = theirs + v.filterKeys { it in mine && it !in clash } + files
        origin = e.answers; base = e.rowVersion; stale = false; errors = emptyMap()
        val names = tree?.fields.orEmpty().filter { it.key in clash || it.key in fileClash }.map { it.label }
        words = if (names.isEmpty()) "Someone else saved this entry meanwhile. Your changes are kept on their version; save again."
            else "Someone else changed ${names.joinToString(", ")} meanwhile; their answer is shown. Check and save again."
    }
    // files on their way when the screen was rebuilt (a turn of the phone) went with it: out of the answers
    LaunchedEffect(values != null, media.size) {
        values?.let { v -> if (media.isNotEmpty()) values = v.filterKeys { it !in media } + arrivedOnly(v.filterKeys { it in media }, media.keys) }
    }
    // keep what is typed: written a moment after the last change; none when it matches the server's
    LaunchedEffect(values) {
        val v = values ?: return@LaunchedEffect
        // a clone keeps no copy: it would take the place of a new entry's unsent typing
        if ((entryId != null && entry == null) || cloneOf != null) return@LaunchedEffect
        delay(300)
        if (taken) return@LaunchedEffect
        val clean = arrivedOnly(v, media.keys)
        withContext(Dispatchers.IO) {
            if (clean == arrivedOnly(entry?.answers ?: emptyMap(), media.keys)) env.data.forgetTyped(form.id, entryId)
            else env.data.keepTyped(form.id, entryId, base, clean, origin)
        }
    }
    // the entry's files already on the server: small copies for the tiles
    val onServer = values.orEmpty().filterKeys { it in media }.flatMap { (k, v) -> fileIds(v).filterNot { it.startsWith(LOCAL) }.map { it to k } }
    LaunchedEffect(onServer) {
        onServer.filter { (id, _) -> id !in files }.forEach { (id, key) ->
            val f = media[key] ?: return@forEach
            val shown = if (f.type in setOf("photo", "signature")) mediaBytes(env, ctx.cacheDir, id, preview = true) else null
            files = files + (id to LocalFile(id, NS, key, f.type, shown?.path ?: "", if (shown != null) "image/jpeg" else "", "server",
                0, "", f.label, serverId = id, sent = true, verified = true))
        }
    }

    /** Send a taken or picked file to the saved entry; it shows at once, its answer holds it once it arrived. */
    fun add(f: Field, file: File, type: String, source: String) {
        val e = entry
        val v = values
        if (e == null || v == null || (f.type != "signature" && fileIds(v[f.key]).size >= f.maxCount)) { file.delete(); return }
        val client = UUID.randomUUID().toString()
        val local = LocalFile(LOCAL + client, NS, f.key, f.type, file.path, type, source, file.length(), "", f.label, progress = .01f)
        files = files + (local.id to local)
        values = v + (f.key to withFile(f, v[f.key], local.id))
        scope.launch {
            try {
                val hash = withContext(Dispatchers.IO) { sha256(file) }
                val init = env.data.api.mediaInitiate(ENTRY_OWNER + e.id, client, f.key, f.type, type, file.length(), hash, source)
                val arrived = transfer(env.data.api, init, file, type) { p ->
                    files[local.id]?.let { files = files + (local.id to it.copy(progress = p.coerceAtLeast(.01f))) }
                }
                if (!arrived) throw ApiError("UPLOAD_FAILED", "The file arrived damaged. Try again.", 0)
                val id = init.s("id")
                files = files - local.id + (id to local.copy(id = id, serverId = id, sent = true, progress = 1f))
                values = values?.let { now -> now + (f.key to swapFile(now[f.key], local.id, id)) }
            } catch (x: ApiError) {
                files[local.id]?.let { files = files + (local.id to it.copy(error = x.message)) }
                env.say(x.message)
            }
        }
    }
    val gallery = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        val f = picking ?: return@rememberLauncherForActivityResult
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            val raw = newFile(dir, "pick")
            val type = withContext(Dispatchers.IO) { copyIn(ctx, uri, raw) } ?: return@launch
            if (f.type == "photo" && type.startsWith("image/")) {
                val out = newFile(dir, "jpg")
                val ok = withContext(Dispatchers.Default) { shrinkPhoto(raw, out).also { raw.delete() } }
                if (!ok) { say(ctx, UNREADABLE_PICTURE); return@launch }
                add(f, out, "image/jpeg", "gallery")
            } else add(f, raw, type, "gallery")
        }
    }
    val document = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        val f = picking ?: return@rememberLauncherForActivityResult
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            val raw = newFile(dir, "file")
            val type = withContext(Dispatchers.IO) { copyIn(ctx, uri, raw) } ?: return@launch
            add(f, raw, type, "gallery")
        }
    }
    when (val t = tool) {
        is EntryTool.Camera -> {
            CameraScreen(t.f, fileIds(values?.get(t.f.key)).size, entry?.entryId?.ifBlank { null } ?: form.name, env.me.name,
                { java.time.Instant.now() }, false, dir, onTaken = { file, type -> add(t.f, file, type, "camera") }, onDone = { tool = null })
            return
        }
        is EntryTool.Sign -> {
            SignatureScreen(t.f, dir, onSigned = { file -> add(t.f, file, "image/png", "camera"); tool = null }, onClose = { tool = null })
            return
        }
        is EntryTool.Review -> {
            val ids = fileIds(values?.get(t.f.key))
            val live = files[t.file.id] ?: t.file
            val drop = { values = values?.let { v -> v + (t.f.key to withoutFile(t.f, v[t.f.key], live.id)) } }
            FileReview(t.f, live, ids.indexOf(live.id) + 1, ids.size, false,
                onDelete = { drop(); tool = null },
                onRetake = { drop(); tool = if (t.f.type == "signature") EntryTool.Sign(t.f) else EntryTool.Camera(t.f) },
                onClose = { tool = null })
            return
        }
        null -> {}
    }
    BackHandler(onBack = onBack)
    val shown = values
    Column(Modifier.fillMaxSize().background(Vayu.colors.bg)) {
        SubHeader(entry?.entryId?.ifBlank { null } ?: "New entry", form.name, onBack)
        if (tree == null || shown == null) { Text(sourceLoad?.error ?: "Loading…", color = Vayu.colors.muted, modifier = Modifier.padding(20.dp)); return }
        val draft = entry == null || entry.draft
        val offline = entryLoad.value?.offline == true
        val filled = remember(tree, ruled) { Filled(mapOf(NS to tree), mapOf(NS to (ruled ?: shown)), emptyMap(), env.today().toString()) }
        // kept while only answers change, so a letter typed redraws just its own question
        val fieldEnv = remember(env, files) { val ops = opsFieldEnv(env); FieldEnv(ops.locked, ops.list, ops.types, files, ops.now,
            onCamera = { tool = EntryTool.Camera(it) },
            onGallery = { picking = it; gallery.launch(PickVisualMediaRequest(
                if (it.type == "video") ActivityResultContracts.PickVisualMedia.VideoOnly else ActivityResultContracts.PickVisualMedia.ImageOnly)) },
            onPickFile = { picking = it; document.launch(arrayOf("image/jpeg", "image/png", "application/pdf")) },
            onSign = { tool = EntryTool.Sign(it) }, onScan = ops.onScan,
            onOpenFile = { f, file -> tool = EntryTool.Review(f, file) },
            onLocate = ops.onLocate, asset = ops.asset, people = ops.people, typedList = ops.typedList) }
        if (restored) Row(Modifier.fillMaxWidth().background(Vayu.colors.soft).padding(horizontal = 20.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Text("What you typed earlier is back.", fontSize = 13.sp, color = Vayu.colors.ink2, modifier = Modifier.weight(1f))
            Text("Discard", fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.brand,
                modifier = Modifier.clickable(role = Role.Button) {
                    scope.launch(Dispatchers.IO) { env.data.forgetTyped(form.id, entryId) }
                    values = entry?.answers ?: emptyMap(); base = entry?.rowVersion; restored = false; errors = emptyMap(); words = null
                }.padding(vertical = 6.dp))
        }
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)) {
            filled.visiblePages(NS).forEach { page ->
                page.sections.forEach { sec ->
                    val fields = sec.fields.filter { filled.visible(NS, it.key) }
                    if (fields.isEmpty()) return@forEach
                    Text(sec.title, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink2, modifier = Modifier.padding(top = 12.dp))
                    fields.forEach { f ->
                        if (f.type in FILE_KINDS && entry == null) {
                            Text("${f.label}: save the draft first to add files.", fontSize = 13.sp, color = Vayu.colors.muted, modifier = Modifier.padding(vertical = 10.dp))
                            return@forEach
                        }
                        Question(f, shown[f.key], filled.required(NS, f.key), false, errors[f.key] ?: answerProblem(f, shown[f.key]), false, fieldEnv) {
                            typing = f.isTyped; values = values.orEmpty() + (f.key to it); errors = errors - f.key
                        }
                    }
                }
            }
            Spacer(Modifier.height(16.dp))
        }
        words?.let { Text(it, fontSize = 13.sp, color = Vayu.colors.bad, modifier = Modifier.padding(horizontal = 20.dp)) }
        if (offline) Text("No signal. What you typed stays on this phone; tap again when you're back online.", fontSize = 13.sp,
            color = Vayu.colors.muted, modifier = Modifier.padding(horizontal = 20.dp))
        var busy by remember { mutableStateOf(false) }
        fun save(submit: Boolean) {
            if (busy) return
            if (files.values.any { it.id.startsWith(LOCAL) && it.error == null && it.id in shown.values.flatMap(::fileIds) }) {
                words = "Wait until the files finish sending."; return
            }
            val body = buildJsonObject {
                put("answers", JsonLogic.toJson(toSend(arrivedOnly(shown, media.keys), entry?.answers.orEmpty().keys)))
                put("submit", submit)
                if (entry != null) put("row_version", base ?: entry.rowVersion)
            }
            val (method, path) = if (entry == null) "POST" to "entry-forms/${form.id}/entries" else "PATCH" to "entries/${entry.id}"
            // one save at a time: a Submit tapped while "Save draft" is on its way was dropped (Android review SE-C-19)
            busy = true
            env.actions.send(method, path, body, if (submit) "Submitted." else if (draft) "Draft saved. Only you can see it." else "Saved.",
                refused = { e ->
                    if (e.code == "STALE_ENTRY") { stale = true; words = e.message; env.refresh(); return@send }
                    errors = e.answerErrors().mapValues { (_, v) -> v.ifBlank { null }?.let { refusalText(it) } ?: e.message }
                    // name the questions to fix: their notes may be further down, out of sight
                    val named = tree.fields.filter { it.key in errors }.map { it.label }
                    words = if (named.isEmpty()) e.message else "Check: ${named.joinToString(", ")}"
                }) { r ->
                val o = r as? JsonObject
                val stay = !submit && draft
                if (stay && entry != null) {          // a draft saved again: it stays open, on its new row version
                    base = o?.int("row_version") ?: base; restored = false
                    scope.launch(Dispatchers.IO) { env.data.forgetTyped(form.id, entryId) }
                    return@send
                }
                taken = true
                // not this screen's scope: the screen closes now, the copy must still go
                // a clone kept no copy: the one there is another new entry's unsent typing
                if (cloneOf == null) kotlinx.coroutines.CoroutineScope(Dispatchers.IO).launch { env.data.forgetTyped(form.id, entryId) }
                o?.s("id")?.let { onSaved(it, stay) }
            }.invokeOnCompletion { busy = false }
        }
        Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            if (draft) SoftButton(if (busy) "Saving…" else "Save draft", { save(false) }, Modifier.weight(1f))
            PrimaryButton(if (draft) "Submit" else "Save", { save(draft) }, Modifier.weight(1f), enabled = !offline && !busy)
        }
    }
}

/** One entry, the way Ops read an inspection: top bar with the page list, Answers / Media / Changes,
 *  a band per page, label over answer, photos at the right. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun EntryScreen(env: OpsEnv, id: String, form: EntryFormRow, onBack: () -> Unit, onEdit: (EntryRow) -> Unit, onGone: () -> Unit,
                onClone: (EntryRow) -> Unit) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val load = rememberLoad(env, "entries/$id")
    val e = (load.value?.data as? JsonObject)?.let(EntryRow::of)
    val tree = rememberLoad(env, e?.version?.let { "form-versions/$it" }).value?.data?.let { FormTree.parse(it as JsonObject) }
    val log = rememberLoad(env, "entries/$id/activity").value?.data?.rows().orEmpty()
    var tab by rememberSaveable { mutableStateOf("answers") }
    var jump by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf(false) }
    var viewing by remember { mutableStateOf<Pair<MediaItem, String>?>(null) }
    val scroll = rememberScrollState()
    val bands = remember { mutableMapOf<Int, Int>() }        // page index -> where its band starts in the scroll
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    viewing?.let { (m, label) -> MediaViewer(env, m, fieldLabel = label, onClose = { viewing = null }); return }
    BackHandler(onBack = onBack)
    Column(Modifier.fillMaxSize().background(Vayu.colors.bg)) {
        Row(Modifier.fillMaxWidth().padding(start = 6.dp, end = 6.dp, top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Outlined.ArrowBack, contentDescription = "Back", tint = Vayu.colors.ink) }
            Text(e?.title.orEmpty(), fontSize = 13.sp, color = Vayu.colors.muted, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            IconButton(onClick = { jump = true }) { Icon(Icons.AutoMirrored.Outlined.List, contentDescription = "Jump to a page", tint = Vayu.colors.ink) }
            if (e != null && !load.value.offline && form.allowClone && form.canFill && e.status == "submitted")
                TextButton({ onClone(e) }) { Text("Clone", color = Vayu.colors.ink) }
            if (e != null && !load.value.offline) Box {
                IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, contentDescription = "More", tint = Vayu.colors.ink) }
                DropdownMenu(menu, { menu = false }) {
                    if ((e.draft && "fill" in e.can) || (e.status == "submitted" && "edit" in e.can))
                        DropdownMenuItem({ Text("Edit") }, { menu = false; onEdit(e) })
                    if (e.status != "draft" && "archive" in e.can) DropdownMenuItem({ Text(if (e.status == "archived") "Restore" else "Archive") }, {
                        menu = false
                        env.actions.send("POST", "entries/${e.id}/${if (e.status == "archived") "restore" else "archive"}",
                            buildJsonObject { put("row_version", e.rowVersion) }, if (e.status == "archived") "Restored." else "Archived.")
                    })
                    if (form.hasPdf && e.status != "draft") DropdownMenuItem({ Text("Share PDF") }, { menu = false; sharePdf(env, ctx, scope, e) })
                    if ("delete" in e.can) DropdownMenuItem({ Text("Delete…", color = Vayu.colors.bad) }, { menu = false; deleting = true })
                }
            }
        }
        if (e == null || tree == null) { Text(load.error ?: "Loading…", color = Vayu.colors.muted, modifier = Modifier.padding(20.dp)); return }
        OfflineNote(load.value)
        val filled = Filled(mapOf(NS to tree), mapOf(NS to e.answers), emptyMap(), env.today().toString())
        val pages = filled.visiblePages(NS)
        val rows = pages.flatMap { p -> p.sections.flatMap { it.fields } }.filter { filled.visible(NS, it.key) && it.fieldType.answerable }
        val files = rows.filter { it.type in FILE_KINDS }.flatMap { f -> ids(e.answers[f.key]).map { MediaItem(it, f.key, f.type, "verified") to f } }
        Tabs(listOf("answers" to "Answers", "media" to "Media ${files.size}", "changes" to "Changes ${log.size}"), tab) { tab = it }
        Column(Modifier.weight(1f).verticalScroll(scroll)) {
            when (tab) {
                "answers" -> pages.forEachIndexed { i, page ->
                    val mine = page.sections.flatMap { it.fields }.filter { it in rows }
                    if (mine.isEmpty()) return@forEachIndexed
                    Row(Modifier.padding(top = 12.dp).fillMaxWidth()
                        .onGloballyPositioned { c -> bands[i] = (c.positionInParent().y).toInt() }
                        .background(Vayu.colors.soft).padding(horizontal = 20.dp, vertical = 8.dp)) {
                        Text(page.title, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink2, modifier = Modifier.weight(1f))
                        Text("page ${i + 1} of ${pages.size}", fontSize = 13.sp, color = Vayu.colors.muted)
                    }
                    mine.forEach { f -> AnswerLine(env, f, e.answers[f.key]) { m -> viewing = m to f.label } }
                }
                "media" -> Column(Modifier.padding(horizontal = 20.dp)) {
                    if (files.isEmpty()) Text("No photos or files.", color = Vayu.colors.muted, modifier = Modifier.padding(top = 16.dp))
                    files.groupBy { it.second.label }.forEach { (label, list) ->
                        Section(label)
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            list.forEach { (m, f) -> MediaTile(env, m, size = 96.dp) { viewing = m to f.label } }
                        }
                    }
                }
                else -> Column(Modifier.padding(horizontal = 20.dp)) {
                    log.forEach { r ->
                        Column(Modifier.padding(vertical = 10.dp)) {
                            Text("${r.s("by")} ${KIND_WORDS[r.s("kind")] ?: r.s("kind")}", color = Vayu.colors.ink)
                            if (r.s("kind") == "edited") r.o("changes").forEach { (k, v) ->
                                val pair = (JsonLogic.fromJson(v) as? List<*>).orEmpty()
                                Text("${tree.fields.firstOrNull { it.key == k }?.label ?: k}: ${pair.getOrNull(0) ?: "(empty)"} → ${pair.getOrNull(1) ?: "(empty)"}",
                                    fontSize = 13.sp, color = Vayu.colors.ink2)
                            }
                            Text(whenStamp(r.s("at"), env.today()), fontSize = 12.sp, color = Vayu.colors.muted)
                        }
                        HorizontalDivider(color = Vayu.colors.line)
                    }
                }
            }
            Spacer(Modifier.height(24.dp))
        }
        if (jump) VayuSheet({ jump = false }) {
            Text("Pages", fontWeight = FontWeight.Bold, fontSize = 17.sp, color = Vayu.colors.ink, modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp))
            pages.forEachIndexed { i, p ->
                Text("${i + 1}. ${p.title}", color = Vayu.colors.ink, modifier = Modifier.fillMaxWidth().clickable(role = Role.Button) {
                    jump = false; tab = "answers"
                    bands[i]?.let { y -> scope.launch { scroll.animateScrollTo(y) } }
                }.padding(horizontal = 20.dp, vertical = 14.dp))
            }
            Spacer(Modifier.height(24.dp))
        }
        if (deleting) VayuSheet({ deleting = false }) {
            Column(Modifier.padding(horizontal = 20.dp).padding(bottom = 24.dp)) {
                Text("Delete ${e.title}?", fontWeight = FontWeight.Bold, fontSize = 17.sp, color = Vayu.colors.ink)
                Text("The entry, its files and its change log are deleted. This can't be undone.", color = Vayu.colors.ink2, modifier = Modifier.padding(vertical = 10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    SoftButton("Cancel", { deleting = false }, Modifier.weight(1f))
                    PrimaryButton("Delete", { env.actions.send("DELETE", "entries/${e.id}", null, "Deleted.") { deleting = false; onGone() } }, Modifier.weight(1f))
                }
            }
        }
    }
}

private val KIND_WORDS = mapOf("created" to "started it", "submitted" to "submitted it", "edited" to "changed",
    "archived" to "archived it", "restored" to "restored it", "answer_archived" to "kept the answer of a removed question")

private fun ids(v: Any?): List<String> = when (v) {
    is List<*> -> v.mapNotNull { it?.toString() }
    null -> emptyList()
    else -> listOf(v.toString())
}

/** One answer: its label over it, photos and files at the right. */
@Composable
private fun AnswerLine(env: OpsEnv, f: Field, v: Any?, onOpen: (MediaItem) -> Unit) {
    Column(Modifier.padding(horizontal = 20.dp)) {
        Row(Modifier.fillMaxWidth().heightIn(min = 60.dp).padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Column(Modifier.weight(1f)) {
                Text(f.label, fontSize = 12.sp, color = Vayu.colors.muted)
                val files = if (f.type in FILE_KINDS) ids(v) else emptyList()
                Text(when {
                    v == null || FormRules.isEmpty(v) -> "Not answered"
                    files.isNotEmpty() -> "${files.size} ${if (f.type == "file") "file" else f.type}${if (files.size == 1) "" else "s"}"
                    else -> answerText(f, v, env)
                }, color = if (v == null || FormRules.isEmpty(v)) Vayu.colors.muted else Vayu.colors.ink)
            }
            if (f.type in FILE_KINDS) ids(v).take(2).forEach { id -> val m = MediaItem(id, f.key, f.type, "verified"); MediaTile(env, m, size = 56.dp) { onOpen(m) } }
        }
        HorizontalDivider(color = Vayu.colors.line)
    }
}

/** Two or three tabs in the part-tab style of the inspection screen (Check-in / Inspection / Wrap-up). */
@Composable
private fun Tabs(items: List<Pair<String, String>>, on: String, pick: (String) -> Unit) {
    Row(Modifier.padding(horizontal = 20.dp, vertical = 8.dp).fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(Vayu.colors.soft).padding(4.dp),
        horizontalArrangement = Arrangement.spacedBy(4.dp)) {
        items.forEach { (k, label) ->
            Box(Modifier.weight(1f).heightIn(min = 40.dp).clip(RoundedCornerShape(9.dp)).background(if (k == on) Vayu.colors.bg else Color.Transparent)
                .selectable(selected = k == on, role = Role.Tab) { pick(k) }, contentAlignment = Alignment.Center) {
                Text(label, fontSize = 14.sp, fontWeight = if (k == on) FontWeight.SemiBold else FontWeight.Normal,
                    color = if (k == on) Vayu.colors.ink else Vayu.colors.muted, maxLines = 1)
            }
        }
    }
}


private const val TYPING_PAUSE_MS = 400L

/** Download the entry's PDF (made now by the server) and hand it to the share sheet (WhatsApp…). */
private fun sharePdf(env: OpsEnv, ctx: android.content.Context, scope: kotlinx.coroutines.CoroutineScope, e: EntryRow) {
    scope.launch {
        val f = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            try {
                val dir = java.io.File(ctx.cacheDir, "reports").apply { mkdirs() }
                // our own name, never the server's (no path tricks in the cache folder)
                java.io.File(dir, "entry-${e.entryId.filter { it.isLetterOrDigit() }}.pdf").also {
                    `in`.carcid.vayu.core.writeAtomically(it, env.data.api.entryPdf(e.id))
                }
            } catch (x: `in`.carcid.vayu.core.api.ApiError) { null }
        }
        if (f == null) { env.say("Couldn't make the PDF. Check the signal and try again."); return@launch }
        val uri = androidx.core.content.FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", f)
        ctx.startActivity(android.content.Intent.createChooser(android.content.Intent(android.content.Intent.ACTION_SEND)
            .setType("application/pdf").putExtra(android.content.Intent.EXTRA_STREAM, uri)
            .addFlags(android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION), "Share the PDF"))
    }
}
