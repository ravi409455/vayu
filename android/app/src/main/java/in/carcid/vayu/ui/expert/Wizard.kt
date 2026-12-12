package `in`.carcid.vayu.ui.expert

import androidx.compose.ui.text.style.TextOverflow
import `in`.carcid.vayu.ui.components.VayuSheet
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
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
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.outlined.ArrowForward
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import `in`.carcid.vayu.core.draft.Draft
import `in`.carcid.vayu.core.draft.DraftStore
import `in`.carcid.vayu.core.draft.LocalFile
import `in`.carcid.vayu.core.draft.WAITS_FOR_PICKED
import `in`.carcid.vayu.core.forms.Field
import `in`.carcid.vayu.core.forms.PARTS
import `in`.carcid.vayu.core.forms.Filled
import `in`.carcid.vayu.core.forms.refusalText
import `in`.carcid.vayu.core.media.Locator
import `in`.carcid.vayu.core.media.copyIn
import `in`.carcid.vayu.core.media.shrinkPhoto
import `in`.carcid.vayu.core.media.say
import `in`.carcid.vayu.core.media.UNREADABLE_PICTURE
import `in`.carcid.vayu.ui.components.Banner
import `in`.carcid.vayu.ui.components.PrimaryButton
import `in`.carcid.vayu.ui.components.SoftButton
import `in`.carcid.vayu.ui.components.Tone
import `in`.carcid.vayu.ui.theme.Vayu
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import kotlinx.coroutines.flow.collectLatest
import java.time.Instant

/** Which full-screen tool is open over the wizard. */
private sealed interface Tool {
    /** [replaces]: a Retake: that file goes only once the new shot is in (Android review UX-5). */
    data class Camera(val part: String, val field: Field, val replaces: String? = null) : Tool
    data class Sign(val part: String, val field: Field) : Tool
    data class Scan(val part: String, val field: Field) : Tool
    data class Review(val part: String, val field: Field, val file: LocalFile) : Tool
    /** another question's file, shown by Show answer: looked at only */
    data class View(val field: Field, val file: LocalFile) : Tool
}

/** What the inspection screens need from the app around them. */
class InspectionEnv(
    val model: InspectionModel,
    val drafts: DraftStore,
    val expertName: String,
    val verified: Boolean,
    val now: () -> Instant,
    val list: (String) -> List<Pair<String, String>>,
    val types: List<Pair<String, String>>,
    val asset: suspend (String) -> ImageBitmap?,
    /** Ops changed something on this job since the expert last looked ("old -> new"). */
    val opsChanges: List<String> = emptyList(),
    /** Master lists that take typed answers too. */
    val typedList: (String) -> Boolean = { false },
    /** Backup copies outside the app, and whether "All files access" is on (docs/plan-media-backup.md). */
    val backup: `in`.carcid.vayu.core.backup.BackupCopies? = null,
    val fileAccess: () -> Boolean = { true },
    /** The lead (booked time, phone) for the Ready to start screen; null in tests that don't need it. */
    val job: `in`.carcid.vayu.core.sync.Job? = null,
    /** The lead's stage as the phone last heard it, and a way to ask the server again. */
    val stage: () -> String? = { null },
    /** Ops took it over (beta #19), as the phone last heard it. */
    val takenOver: () -> Boolean = { false },
    val refresh: () -> Unit = {},
    /** What a Lookup question of this draft may pick, from the phone's own leads and drafts. */
    val lookup: (Field, String, Draft) -> List<`in`.carcid.vayu.core.forms.LookupRow> = { _, _, _ -> emptyList() },
)

/**
 * Redraw count of the drafts. While letters are typed it waits for a short pause: the letters show
 * at once (TextInput) and are in the draft at once, but the page's rules, counts and the lead list
 * are worked out once per pause, not once per letter.
 */
@Composable
fun rememberTick(drafts: DraftStore): androidx.compose.runtime.State<Long> =
    androidx.compose.runtime.produceState(0L, drafts) {
        drafts.changes.collectLatest { if (drafts.typing) kotlinx.coroutines.delay(TYPING_PAUSE_MS); value = it }
    }

private const val TYPING_PAUSE_MS = 400L
private const val COMPLETED_CHECK_MS = 8_000L

/** [startNow]: the expert already said "Start now" on the lead (a type with no check-in form). */
@Composable
fun InspectionScreen(env: InspectionEnv, onClose: () -> Unit, startNow: Boolean = false) {
    if (startNow) LaunchedEffect(Unit) { env.model.startNow() }
    val tick by rememberTick(env.drafts)
    // the draft can leave the phone while this is open (finished work pruned after a sync)
    val draft = remember(tick) { env.drafts.get(env.model.bookingId) }
    // finished work leaves the phone at the sync that says the lead is completed: the Submitted
    // screen then stays, with its last step ticked, until the expert closes it
    val sent = remember { arrayOfNulls<Draft>(1) }
    if (draft?.locked == true) sent[0] = draft
    if (draft == null) {
        val was = sent[0]
        if (was != null && env.stage() == "completed") SubmittedScreen(was, onClose, completed = { true })
        else LaunchedEffect(Unit) { onClose() }
        return
    }
    val filled = remember(tick) { env.model.filled(draft) }
    if (filled == null) {
        Column(Modifier.fillMaxSize().background(Vayu.colors.bg).safeDrawingPadding().padding(20.dp)) {
            CloseButton("Close", onClose)
            Text("This lead's form isn't on the phone yet. Connect to the internet once and tap Refresh.", color = Vayu.colors.ink)
        }
        return
    }
    // questions never answered take their default (an answer, cleared or not, is never replaced)
    LaunchedEffect(tick) {
        if (!draft.locked) PARTS.forEach { part -> filled.defaults(part).forEach { (k, v) -> env.model.set(part, k, v) } }
    }
    if (draft.locked) { SubmittedScreen(draft, onClose, completed = { env.stage() == "completed" }, onCheck = env.refresh); return }
    // checked in (or no check-in form), not started: the inspection pages wait for the Start tap
    val noCheckIn = filled.visiblePages("start").isEmpty()
    if (draft.beganAt == null && (draft.startedAt != null || noCheckIn) && !(startNow && noCheckIn)) {
        ReadyScreen(env, draft, hasCheckIn = !noCheckIn, onClose = onClose) {
            env.model.startNow()
            val steps = env.model.steps(filled)
            steps.indexOfFirst { it.part != "start" }.takeIf { it >= 0 }?.let { env.model.go(it, steps[it]) }
        }
        return
    }
    Wizard(env, draft, filled, onClose)
}

@OptIn(ExperimentalMaterial3Api::class, androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
private fun Wizard(env: InspectionEnv, draft: Draft, filled: Filled, onClose: () -> Unit) {
    val model = env.model
    val byOps = completedByOps(env.stage(), draft, env.takenOver())   // Ops took it over or completed it: view only (beta #19)
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val steps = model.steps(filled)
    // before Start inspection only the check-in pages open
    val shut = draft.beganAt == null
    val firstInspection = steps.indexOfFirst { it.part != "start" }
    val index = draft.step.coerceIn(0, if (shut) (firstInspection - 1).coerceAtLeast(0) else steps.lastIndex)
    val step = steps[index]
    var tool by remember { mutableStateOf<Tool?>(null) }
    var pages by remember { mutableStateOf(false) }
    var blocked by remember { mutableStateOf<List<String>>(emptyList()) }
    var confirm by remember { mutableStateOf<String?>(null) }
    var dismissed by rememberSaveable { mutableStateOf(false) }
    val files = draft.files.associateBy { it.id }
    val dir = env.drafts.filesDir

    LaunchedEffect(step.id) { if (step.id !in draft.visited) model.go(index, step) }

    val missingOn = { s: Step -> if (s.isReview) 0 else filled.pageGaps(s.part!!, s.page!!).size }
    // a page the Admin marked "finish before moving on" holds everything after it
    val gate = steps.indexOfFirst { !it.isReview && it.page!!.gate && missingOn(it) > 0 }
    val lockedFrom = minOf(if (gate == -1) steps.size else gate + 1, if (shut) firstInspection else steps.size)
    fun go(i: Int) {
        blocked = emptyList()
        if (i >= lockedFrom) { blocked = listOf(if (gate != -1 && gate < i) "Finish ${steps[gate].title} first." else "Send the check-in first."); return }
        model.go(i.coerceIn(0, steps.lastIndex), steps[i.coerceIn(0, steps.lastIndex)])
    }

    // pickers for the gallery and files (the system's own, no permission needed)
    // the field being filled is saved: Android may re-create the screen while its picker is open
    var pickingKey by rememberSaveable { mutableStateOf<String?>(null) }
    val picking: Pair<String, Field>? = pickingKey?.split("|", limit = 2)?.let { (part, key) ->
        filled.trees[part]?.fields?.firstOrNull { it.key == key }?.let { part to it } }
    val gallery = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        val (part, f) = picking ?: return@rememberLauncherForActivityResult
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            val raw = newFile(dir, "pick")
            val type = withContext(Dispatchers.IO) { copyIn(ctx, uri, raw) } ?: return@launch
            if (f.type == "photo" && type.startsWith("image/")) {
                val out = newFile(dir, "jpg")
                val ok = withContext(Dispatchers.Default) {
                    shrinkPhoto(raw, out).also { raw.delete() }   // not stamped: an older photo must not look like proof of this visit
                }
                if (!ok) { say(ctx, UNREADABLE_PICTURE); return@launch }
                model.addFile(part, f.key, "photo", out, "image/jpeg", "gallery", label(f, draft, part), single = false, max = f.maxCount, page = step.title)
            } else model.addFile(part, f.key, f.type, raw, type, "gallery", label(f, draft, part), single = false, max = f.maxCount, page = step.title)
        }
    }
    val document = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        val (part, f) = picking ?: return@rememberLauncherForActivityResult
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            val raw = newFile(dir, "file")
            val type = withContext(Dispatchers.IO) { copyIn(ctx, uri, raw) } ?: return@launch
            model.addFile(part, f.key, "file", raw, type, "gallery", label(f, draft, part), single = false, max = f.maxCount, page = step.title)
        }
    }

    // kept out here: the camera (and the other tools) take the page off screen, and a scroll made
    // inside the page would start again at the top when it comes back. A new page starts at the top.
    val scroll = rememberSaveable(step.id, saver = ScrollState.Saver) { ScrollState(0) }
    when (val t = tool) {
        is Tool.Camera -> {
            val held = (draft.answer(t.part, t.field.key) as? List<*>)?.size ?: 0
            CameraScreen(t.field, held - (if (t.replaces != null) 1 else 0), draft.code, env.expertName, env.now,
                env.verified, dir, onTaken = { file, type ->
                    // a Retake's old shot goes now that the new one is taken (cancelling keeps it)
                    val old = t.replaces
                    if (old != null) tool = t.copy(replaces = null)
                    scope.launch {
                        if (old != null) model.removeFile(t.part, t.field.key, old)
                        model.addFile(t.part, t.field.key, t.field.type, file, type, "camera", label(t.field, model.draft, t.part), single = false, max = t.field.maxCount, page = step.title)
                    }
                }, onDone = { tool = null })
            return
        }
        is Tool.Sign -> {
            SignatureScreen(t.field, dir, onSigned = { file ->
                scope.launch { model.addFile(t.part, t.field.key, "signature", file, "image/png", "camera", t.field.label, single = true, page = step.title) }; tool = null
            }, onClose = { tool = null })
            return
        }
        is Tool.Scan -> {
            ScanScreen(t.field, draft.answer(t.part, t.field.key) as? String, onUse = { model.set(t.part, t.field.key, it); tool = null },
                onClose = { tool = null })
            return
        }
        is Tool.View -> {
            val live = files[t.file.id] ?: run { tool = null; return }
            FileReview(t.field, live, 1, 1, locked = true, onDelete = {}, onRetake = {}, onClose = { tool = null })
        }
        is Tool.Review -> {
            val ids = (draft.answer(t.part, t.field.key) as? List<*>)?.filterIsInstance<String>() ?: listOfNotNull(draft.answer(t.part, t.field.key) as? String)
            val live = files[t.file.id] ?: run { tool = null; return }
            FileReview(t.field, live, ids.indexOf(live.id) + 1, ids.size, draft.locked,
                onDelete = { model.removeFile(t.part, t.field.key, live.id); tool = null },
                onRetake = { tool = Tool.Camera(t.part, t.field, replaces = live.id) },
                onClose = { tool = null })
            return
        }
        null -> {}
    }

    BackHandler(onBack = onClose)
    Column(Modifier.fillMaxSize().background(Vayu.colors.bg).safeDrawingPadding()) {
        // header: close (the draft stays), page title, "3 / 14" opens the page list
        Row(Modifier.fillMaxWidth().padding(start = 6.dp, end = 8.dp, top = 8.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            CloseButton("Close and keep the draft", onClose)
            Column(Modifier.weight(1f)) {
                Text(if (step.part == "start" && steps.count { it.part == "start" } == 1) "Check-in" else step.title,
                    fontWeight = FontWeight.Bold, fontSize = 18.sp, color = Vayu.colors.ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text("${draft.code} · " + (draft.beganAt?.let { "started ${shortTime(it)}" } ?: draft.customer), fontSize = 13.sp, color = Vayu.colors.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Row(Modifier.heightIn(min = 40.dp).clip(RoundedCornerShape(20.dp)).background(Vayu.colors.soft)
                .clickable(role = Role.Button) { pages = true }.padding(horizontal = 12.dp)
                .semantics { contentDescription = "Page ${index + 1} of ${steps.size}, open the page list" },
                verticalAlignment = Alignment.CenterVertically) {
                Text("${index + 1} / ${steps.size}", fontWeight = FontWeight.SemiBold, fontSize = 14.sp, color = Vayu.colors.ink)
                Icon(Icons.Outlined.ExpandMore, null, tint = Vayu.colors.ink, modifier = Modifier.size(18.dp))
            }
        }
        Box(Modifier.padding(horizontal = 20.dp).fillMaxWidth().height(3.dp).clip(RoundedCornerShape(2.dp)).background(Vayu.colors.line)) {
            Box(Modifier.fillMaxWidth(index.toFloat() / steps.lastIndex.coerceAtLeast(1)).height(3.dp).background(Vayu.colors.ink))
        }
        // the camera keeps working without backups: a red line says so (access turned off, or no room)
        if (env.backup != null) {
            var access by remember { mutableStateOf(env.fileAccess()) }
            androidx.lifecycle.compose.LifecycleResumeEffect(Unit) { access = env.fileAccess(); onPauseOrDispose {} }
            val last by env.backup.lastCopy.collectAsState()
            if (!access || last == `in`.carcid.vayu.core.backup.BackupCopies.Result.PHONE_FULL)
                BackupWarning(phoneFull = access, onFreeSpace = {
                    runCatching { ctx.startActivity(android.content.Intent(android.provider.Settings.ACTION_INTERNAL_STORAGE_SETTINGS)) } })
        }
        val full by env.drafts.writeFailed.collectAsState()
        if (full) Text("The phone is full, so the last answers are not saved yet. Free up space (Uploads → Phone storage).",
            color = Vayu.colors.bad, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp))
        if (byOps) Banner(byOpsText(env.stage()), Tone.OK, null, Modifier.padding(horizontal = 20.dp, vertical = 8.dp))
        if (step.isReview) ReviewPage(draft, filled, steps, missingOn, { go(it) }, Modifier.weight(1f), canSubmit = !byOps, onSubmit = {
            val notOpened = steps.filter { !it.isReview && it.id !in draft.visited }
            if (notOpened.isNotEmpty()) confirm = "submit" else model.submit()
        }) else {
            val requesters = remember(step.id) { HashMap<String, BringIntoViewRequester>() }
            val part = step.part!!
            val gaps = filled.pageGaps(part, step.page!!)
            Column(Modifier.weight(1f).verticalScroll(scroll).padding(horizontal = 20.dp)) {
                if (draft.problem != null && !dismissed) {
                    Spacer(Modifier.height(12.dp))
                    Banner(problemText(draft), if (draft.problemCode == WAITS_FOR_PICKED) Tone.WARN else Tone.BAD, { dismissed = true })
                }
                env.opsChanges.forEach { Spacer(Modifier.height(12.dp)); Banner(it, Tone.WARN, {}) }
                if (stillQueued(draft.beganAt != null && !draft.beginSent)) { Spacer(Modifier.height(12.dp))
                    Banner("No signal. Started at ${shortTime(draft.beganAt!!)}. Ops are told when the phone is back online.", Tone.WARN, null) }
                step.page.sections.forEach { s ->
                    val shown = s.fields.filter { filled.visible(part, it.key) && it.type !in Field.SYSTEM_MADE }
                    if (shown.isEmpty()) return@forEach
                    val countable = shown.filter { it.answerable }
                    Row(Modifier.fillMaxWidth().padding(top = 22.dp, bottom = 2.dp)) {
                        Text(s.title.uppercase(), fontSize = 12.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.7.sp,
                            color = Vayu.colors.muted, modifier = Modifier.weight(1f))
                        if (countable.isNotEmpty()) Text("${countable.count { answered(draft.answer(part, it.key)) }} of ${countable.size}",
                            fontSize = 12.sp, color = Vayu.colors.muted)
                    }
                    shown.forEach { f ->
                        // one per question for this page, made once (remember), kept by key for "go to the next gap"
                        val r = remember(step.id, f.key) { requesters.getOrPut(f.key) { BringIntoViewRequester() } }
                        Box(Modifier.bringIntoViewRequester(r)) {
                            val v = when (f.fieldType.kind) {
                                `in`.carcid.vayu.core.forms.Kind.CALC -> filled.calcShown(part, f)
                                `in`.carcid.vayu.core.forms.Kind.SHOW -> filled.shown(f)          // live: the draft as it is now
                                else -> draft.answer(part, f.key)
                            }
                            Question(f, v, filled.required(part, f.key),
                                missing = blocked.isNotEmpty() && gaps.any { it.key == f.key },
                                // what the server refused, or what its rules would refuse, right under the answer
                                error = draft.fieldErrors[f.key]?.let(::refusalText) ?: `in`.carcid.vayu.core.forms.answerProblem(f, v) ?: filled.checkMessage(part, f.key),
                                nested = f.showIf != null, env = FieldEnv(
                                    locked = draft.locked || byOps, list = env.list, typedList = env.typedList, types = env.types, files = files, now = env.now,
                                    onCamera = { tool = Tool.Camera(part, it) },
                                    onGallery = { pickingKey = "$part|${it.key}"; gallery.launch(PickVisualMediaRequest(
                                        if (it.type == "video") ActivityResultContracts.PickVisualMedia.VideoOnly else ActivityResultContracts.PickVisualMedia.ImageOnly)) },
                                    onPickFile = { pickingKey = "$part|${it.key}"; document.launch(arrayOf("image/jpeg", "image/png", "application/pdf")) },
                                    onSign = { tool = Tool.Sign(part, it) }, onScan = { tool = Tool.Scan(part, it) },
                                    onOpenFile = { fld, file -> tool = Tool.Review(part, fld, file) },
                                    onViewFile = { fld, file -> tool = Tool.View(fld, file) },
                                    onLocate = { _, done -> scope.launch { done(Locator.fix(ctx)?.let(Locator::answer)) } },
                                    asset = env.asset, lookup = { env.lookup(it, part, model.draft) })) { v ->
                                model.set(part, f.key, v, typed = f.isTyped)
                                // a tap answer moves the eye to the next question still open on this page
                                if (f.type in setOf("single_choice", "yes_no") && v != null) {
                                    val after = shown.dropWhile { it.key != f.key }.drop(1)
                                    after.firstOrNull { it.answerable && !answered(model.draft.answer(part, it.key)) }
                                        ?.let { next -> scope.launch { requesters[next.key]?.bringIntoView() } }
                                }
                            }
                        }
                    }
                }
                // once nothing is missing here, the "finish this page" message goes too
                androidx.compose.runtime.LaunchedEffect(gaps.isEmpty()) { if (gaps.isEmpty()) blocked = emptyList() }
                if (blocked.isNotEmpty()) Text(blocked.first(), color = Vayu.colors.bad, modifier = Modifier.padding(vertical = 12.dp))
                Spacer(Modifier.height(24.dp))
            }
            // footer: what is still needed here, back, next
            Column(Modifier.padding(start = 20.dp, end = 20.dp, top = 8.dp, bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                if (gaps.isNotEmpty()) Text("${gaps.size} still needed on this page · Show me", color = Vayu.colors.bad, fontWeight = FontWeight.SemiBold,
                    fontSize = 14.sp, modifier = Modifier.fillMaxWidth().clickable(role = Role.Button) {
                        blocked = listOf("Fill in the questions marked in red.")
                        scope.launch { requesters[gaps.first().key]?.bringIntoView() }
                    }.padding(vertical = 6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(54.dp).clip(RoundedCornerShape(14.dp)).background(Vayu.colors.soft)
                        .clickable(enabled = index > 0, role = Role.Button) { go(index - 1) }.semantics { contentDescription = "Previous page" },
                        contentAlignment = Alignment.Center) { Icon(Icons.AutoMirrored.Outlined.ArrowBack, null, tint = Vayu.colors.ink) }
                    // the last check-in page sends the check-in (the arrival) instead of going on
                    val sends = shut && index + 1 == firstInspection
                    PrimaryButton(if (sends) "Send check-in" else "Next · ${steps[index + 1].title}", {
                        // as answered now: the last letters typed may not be drawn yet
                        val gaps = (model.filled() ?: filled).pageGaps(part, step.page)
                        if ((step.page.gate || sends) && gaps.isNotEmpty()) {
                            blocked = listOf("Finish this page first: " + gaps.joinToString(", ") { it.label })
                            scope.launch { requesters[gaps.first().key]?.bringIntoView() }
                        } else if (sends) {
                            if (!model.sendCheckIn()) filled.gaps("start").firstOrNull()?.let { g ->
                                steps.indexOfFirst { it.part == "start" && it.page?.id == g.pageId }.takeIf { it >= 0 }?.let(::go)
                                blocked = listOf("Finish the check-in first: ${g.pageTitle}.")
                            }
                        } else go(index + 1)
                    }, Modifier.weight(1f))
                }
            }
        }
    }

    if (pages) VayuSheet({ pages = false }) {
        val needed = filled.allGaps().size
        Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 6.dp)) {
            Text("Pages", fontWeight = FontWeight.Bold, fontSize = 17.sp, color = Vayu.colors.ink, modifier = Modifier.weight(1f))
            if (needed > 0) Text("$needed still needed", color = Vayu.colors.bad, fontSize = 14.sp)
        }
        // why the pages below can't be opened, before them (not at the end of a long list)
        when {
            gate != -1 && gate + 1 == lockedFrom -> "Finish ${steps[gate].title} to open the other pages."
            lockedFrom < steps.size -> "Send the check-in to open the other pages."
            else -> null
        }?.let { Text(it, color = Vayu.colors.ink2, fontSize = 13.sp,
            modifier = Modifier.padding(horizontal = 20.dp, vertical = 6.dp)) }
        LazyColumn(Modifier.heightIn(max = 560.dp)) {
            itemsIndexed(steps) { i, s ->
                val miss = missingOn(s)
                val seen = s.id in draft.visited
                val done = seen && miss == 0 && !s.isReview
                Row(Modifier.fillMaxWidth().heightIn(min = 52.dp).clickable(enabled = i < lockedFrom, role = Role.Button) { pages = false; go(i) }
                    .background(if (i == index) Vayu.colors.soft else Vayu.colors.bg).padding(horizontal = 20.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Box(Modifier.size(28.dp).clip(CircleShape).background(if (done) Vayu.colors.ok else Vayu.colors.soft), contentAlignment = Alignment.Center) {
                        if (i >= lockedFrom) Icon(Icons.Outlined.Lock, contentDescription = "locked", tint = Vayu.colors.muted, modifier = Modifier.size(16.dp))
                        else Text(if (done) "✓" else "${i + 1}", fontSize = 13.sp, fontWeight = FontWeight.Bold,
                            color = if (done) androidx.compose.ui.graphics.Color.White else Vayu.colors.ink2)
                    }
                    Text(if (s.isReview) "Review and submit" else s.title, modifier = Modifier.weight(1f),
                        color = if (i < lockedFrom) Vayu.colors.ink else Vayu.colors.muted, fontWeight = if (i == index) FontWeight.SemiBold else FontWeight.Normal)
                    when {
                        seen && miss > 0 -> Text("$miss needed", color = Vayu.colors.bad, fontSize = 13.sp)
                        !seen && !s.isReview && i < lockedFrom -> Box(Modifier.size(8.dp).clip(CircleShape).background(Vayu.colors.info)
                            .semantics { contentDescription = "not opened yet" })
                    }
                }
            }
            // only once the inspection has started; clears the inspection pages only (beta #18)
            if (draft.beganAt != null && !byOps) item {
                Text("Discard data", color = Vayu.colors.bad, fontWeight = FontWeight.SemiBold, modifier = Modifier
                    .clickable(role = Role.Button) { pages = false; confirm = "discard" }.padding(horizontal = 20.dp, vertical = 16.dp))
                Spacer(Modifier.height(16.dp))
            }
        }
    }

    when (confirm) {
        "discard" -> DiscardDialog(draft,
            onDiscard = { confirm = null; model.discardInspection(); if (firstInspection >= 0) go(firstInspection) },
            onKeep = { confirm = null })
        "submit" -> {
            val notOpened = steps.filter { !it.isReview && it.id !in draft.visited }
            AlertDialog(onDismissRequest = { confirm = null },
                title = { Text("Submit with ${notOpened.size} page${if (notOpened.size == 1) "" else "s"} not opened?") },
                text = { Text("You have not opened: ${notOpened.joinToString { it.title }}. Their questions are sent unanswered.") },
                confirmButton = { TextButton({ confirm = null; model.submit() }) { Text("Submit anyway") } },
                dismissButton = { TextButton({ confirm = null }) { Text("Go back") } })
        }
    }
}

/** Discard's one question, in the fewest words (owner: experts need no detail on what stays). */
@Composable
fun DiscardDialog(draft: Draft, onDiscard: () -> Unit, onKeep: () -> Unit) {
    val unsent = unsentInspectionFiles(draft)
    AlertDialog(onDismissRequest = onKeep,
        title = { Text("Discard data?") },
        text = if (unsent == 0) null else { { Text("$unsent photo${if (unsent == 1) "" else "s"} not sent yet will be lost.", color = Vayu.colors.bad) } },
        confirmButton = { TextButton(onDiscard) { Text("Discard", color = Vayu.colors.bad) } },
        dismissButton = { TextButton(onKeep) { Text("Keep") } })
}

private fun problemText(d: Draft) = when (d.problemCode) {
    "NOT_ASSIGNED" -> "This lead was given to another expert. You can still submit what you did, or discard it."
    "INVALID_STAGE" -> "Lead cancelled. If you send, Ops still get it."
    "APP_TOO_OLD" -> "Update the app to start new leads."
    else -> d.problem ?: ""
}

/** "Door photo 2": how the Uploads tab names a file. */
private fun label(f: Field, d: Draft, part: String): String {
    val n = ((d.answer(part, f.key) as? List<*>)?.size ?: 0) + 1
    return if (f.maxCount > 1) "${f.label} $n" else f.label
}

@Composable
private fun ReviewPage(draft: Draft, filled: Filled, steps: List<Step>, missingOn: (Step) -> Int, go: (Int) -> Unit,
                       modifier: Modifier, canSubmit: Boolean = true, onSubmit: () -> Unit) {
    val refused = draft.fieldErrors.keys
    val gaps = filled.allGaps().let { g -> g + steps.mapNotNull { it.page }.flatMap { p -> p.fields }.filter { it.key in refused && g.none { x -> x.key == it.key } }
        .map { f -> `in`.carcid.vayu.core.forms.Gap("", f.key, f.label, steps.first { s -> s.page?.fields?.any { it.key == f.key } == true }.page!!.id,
            steps.first { s -> s.page?.fields?.any { it.key == f.key } == true }.title) } }
    val notOpened = steps.filter { !it.isReview && it.id !in draft.visited }
    val sent = draft.files.count { it.sent }
    Column(modifier.fillMaxWidth()) {
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp)) {
            Spacer(Modifier.height(16.dp))
            if (gaps.isEmpty()) Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Icon(Icons.Outlined.CheckCircle, null, tint = Vayu.colors.ok)
                Text("Everything needed is filled in.", color = Vayu.colors.ok, fontWeight = FontWeight.SemiBold)
            } else Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("${gaps.size}", fontSize = 34.sp, fontWeight = FontWeight.Bold, color = Vayu.colors.bad)
                Text("answer${if (gaps.size == 1) "" else "s"} still needed", color = Vayu.colors.ink, modifier = Modifier.padding(bottom = 6.dp))
            }
            if (gaps.isNotEmpty()) {
                Text("STILL NEEDED", fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.muted, modifier = Modifier.padding(top = 20.dp, bottom = 4.dp))
                gaps.forEach { g ->
                    val i = steps.indexOfFirst { (g.part.isEmpty() || it.part == g.part) && it.page?.id == g.pageId }
                    ReviewRow(g.label, g.pageTitle) { if (i >= 0) go(i) }
                }
            }
            if (notOpened.isNotEmpty()) {
                Text("NOT OPENED YET", fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.muted, modifier = Modifier.padding(top = 20.dp, bottom = 4.dp))
                notOpened.forEach { s -> ReviewRow(s.title, null) { go(steps.indexOf(s)) } }
            }
            Text(filesLine(sent, draft.files.size) + "Once submitted, only Ops can change answers.", color = Vayu.colors.muted, fontSize = 13.sp, modifier = Modifier.padding(top = 20.dp))
        }
        Box(Modifier.padding(start = 20.dp, end = 20.dp, top = 8.dp, bottom = 16.dp)) {
            if (canSubmit) PrimaryButton("Submit inspection", onSubmit, enabled = gaps.isEmpty())
        }
    }
}

@Composable
private fun ReviewRow(title: String, sub: String?, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).clickable(role = Role.Button, onClick = onClick), verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(if (sub != null) Vayu.colors.bad else Vayu.colors.info))
        Column(Modifier.weight(1f)) {
            Text(title, color = Vayu.colors.ink, fontWeight = FontWeight.SemiBold)
            if (sub != null) Text(sub, fontSize = 13.sp, color = Vayu.colors.muted)
        }
        Icon(Icons.AutoMirrored.Outlined.ArrowForward, null, tint = Vayu.colors.muted, modifier = Modifier.size(18.dp))
    }
    HorizontalDivider(color = Vayu.colors.line)
}

/** The Review page's word on the files: "the rest keep sending" only while some are left. */
internal fun filesLine(sent: Int, total: Int): String = when {
    total == 0 -> ""
    sent >= total -> (if (total == 1) "The file is sent. " else "All $total files are sent. ")
    else -> "$sent of $total files sent; the rest keep sending after you submit. "
}

/** After Submit: answers are locked; files keep sending in the background. */
@Composable
fun SubmittedScreen(draft: Draft, onClose: () -> Unit,
                    /** has the server completed the lead (as the phone last heard)? [onCheck] asks it again */
                    completed: () -> Boolean = { false }, onCheck: () -> Unit = {}) {
    BackHandler(onBack = onClose)
    val sent = draft.files.count { it.sent }
    val total = draft.files.size
    // the server completes the lead once it has checked every file: asked now and then while this
    // screen is open, so the last step ticks by itself
    var done by remember { mutableStateOf(completed()) }
    val arrived = draft.submitSent && sent == total
    LaunchedEffect(arrived) {
        while (arrived && !done) {
            onCheck(); kotlinx.coroutines.delay(COMPLETED_CHECK_MS)
            done = completed()
        }
    }
    Column(Modifier.fillMaxSize().background(Vayu.colors.bg).safeDrawingPadding()) {
        IconButtonBack(onClose)
        Column(Modifier.padding(horizontal = 24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Spacer(Modifier.height(24.dp))
            Box(Modifier.size(72.dp).clip(CircleShape).background(Vayu.colors.okTint), contentAlignment = Alignment.Center) {
                Icon(Icons.Outlined.CheckCircle, null, tint = Vayu.colors.ok, modifier = Modifier.size(40.dp))
            }
            Text("Submitted", fontSize = 28.sp, fontWeight = FontWeight.Bold, color = Vayu.colors.ink, modifier = Modifier.padding(top = 16.dp))
            Text("${draft.customer} · ${draft.code} · ${draft.submittedAt?.let(::shortTime) ?: ""}", color = Vayu.colors.muted,
                textAlign = androidx.compose.ui.text.style.TextAlign.Center)
            if (total > 0) {
                Row(Modifier.fillMaxWidth().padding(top = 28.dp)) {
                    Text(if (sent == total) "All files sent" else "Sending files", fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink, modifier = Modifier.weight(1f))
                    Text("$sent of $total", color = Vayu.colors.muted)
                }
                Box(Modifier.padding(top = 8.dp).fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp)).background(Vayu.colors.line)) {
                    Box(Modifier.fillMaxWidth(sent.toFloat() / total).height(6.dp).background(Vayu.colors.ok))
                }
                if (sent < total) Text("They keep sending in the background, even with the app closed.", color = Vayu.colors.muted, fontSize = 13.sp,
                    modifier = Modifier.padding(top = 8.dp).fillMaxWidth())
            }
            Column(Modifier.fillMaxWidth().padding(top = 24.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                StepLine(1, if (draft.submitSent) "Answers sent and locked" else "Answers locked; sending when there is signal", draft.submitSent)
                if (total > 0) StepLine(2, if (sent == total) "Files arrived" else "Files arriving · ${total - sent} left", sent == total)
                StepLine(if (total > 0) 3 else 2, if (done) "Completed" else "Waiting to be completed", done)
            }
            if (draft.problem != null) Text(problemText(draft), modifier = Modifier.padding(top = 16.dp),
                color = if (draft.problemCode == WAITS_FOR_PICKED) Vayu.colors.warn else Vayu.colors.bad)
        }
    }
}

@Composable
private fun StepLine(n: Int, text: String, done: Boolean) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Box(Modifier.size(26.dp).clip(CircleShape).background(if (done) Vayu.colors.ok else Vayu.colors.soft), contentAlignment = Alignment.Center) {
            Text(if (done) "✓" else "$n", fontSize = 13.sp, fontWeight = FontWeight.Bold,
                color = if (done) androidx.compose.ui.graphics.Color.White else Vayu.colors.ink2)
        }
        Text(text, color = Vayu.colors.ink)
    }
}

@Composable
private fun IconButtonBack(onClick: () -> Unit) =
    androidx.compose.material3.IconButton(onClick = onClick, modifier = Modifier.padding(6.dp)) {
        Icon(Icons.AutoMirrored.Outlined.ArrowBack, contentDescription = "Back to My leads", tint = Vayu.colors.ink)
    }

/** A form picture, fetched once and kept on the phone. */
suspend fun loadAsset(dir: File, id: String, fetch: suspend (String) -> ByteArray): ImageBitmap? = withContext(Dispatchers.IO) {
    if (!id.matches(Regex("[A-Za-z0-9-]{1,64}"))) return@withContext null
    val f = File(dir, "asset-$id")
    if (!f.exists()) runCatching { `in`.carcid.vayu.core.writeAtomically(f, fetch(id)) }
    runCatching { android.graphics.BitmapFactory.decodeFile(f.path)?.asImageBitmap() }.getOrNull()
}

