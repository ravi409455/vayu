package `in`.carcid.vayu.ui.ops

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.zIndex
import `in`.carcid.vayu.core.ARRIVED
import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.core.api.answerErrors
import `in`.carcid.vayu.core.api.lockedKeys
import `in`.carcid.vayu.core.forms.CalcShown
import `in`.carcid.vayu.core.forms.Field
import `in`.carcid.vayu.core.forms.Filled
import `in`.carcid.vayu.core.forms.FormTree
import `in`.carcid.vayu.core.forms.Kind
import `in`.carcid.vayu.core.forms.answerProblem
import `in`.carcid.vayu.core.forms.refusalText
import `in`.carcid.vayu.core.ops.o
import `in`.carcid.vayu.core.ops.MediaItem
import `in`.carcid.vayu.core.ops.rows
import `in`.carcid.vayu.core.rules.JsonLogic
import `in`.carcid.vayu.core.s
import `in`.carcid.vayu.ui.components.PrimaryButton
import `in`.carcid.vayu.ui.components.SoftButton
import `in`.carcid.vayu.ui.components.VayuSheet
import `in`.carcid.vayu.ui.expert.Question
import `in`.carcid.vayu.ui.expert.whenStamp
import `in`.carcid.vayu.ui.theme.Vayu
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * Ops' Review of a booking as the server sends it (GET bookings/{id}/review): never for experts.
 * [last]: (name, when) of whoever changed it last, null until someone does; [defaults]: suggestions for
 * questions still empty, confirmed with the next save.
 */
data class ReviewData(val open: Boolean, val version: Int?, val answers: Map<String, Any?>,
                      val defaults: Map<String, Any?>, val rowVersion: Int, val last: Pair<String, String>?,
                      /** the Calculations Ops typed over (their number is in [answers]) */
                      val typedOver: Set<String> = emptySet(),
                      /** Show answer questions this person may change here ("form.key"; beta round 2) */
                      val editableSources: Set<String> = emptySet(),
                      /** the assigned expert's facts its formulas read ({expert.travel_rate}) */
                      val expert: Map<String, Any?> = emptyMap()) {
    /** What a question shows: its answer, else its suggestion. */
    val values: Map<String, Any?> get() = defaults + answers

    companion object {
        @Suppress("UNCHECKED_CAST")
        fun parse(o: JsonObject): ReviewData = ReviewData(
            open = o.s("open") == "true",
            version = o.int("version"),
            answers = (JsonLogic.fromJson(o["answers"]) as? Map<String, Any?>).orEmpty(),
            defaults = (JsonLogic.fromJson(o["defaults"]) as? Map<String, Any?>).orEmpty(),
            rowVersion = o.int("row_version") ?: 0,
            last = (o["last"] as? JsonObject)?.let { it.s("by") to it.s("at") },
            typedOver = o.o("overrides").o("calc").keys,
            editableSources = (o["editable_sources"] as? kotlinx.serialization.json.JsonArray).orEmpty()
                .map { it.toString().trim('"') }.toSet(),
            expert = (JsonLogic.fromJson(o["expert"]) as? Map<String, Any?>).orEmpty())
    }
}

/** A change to a shown answer, kept apart from the Review's own: "src:form.key". */
private const val SRC = "src:"
private val PART_NAME = mapOf("booking" to "Booking", "start" to "Check-in", "inspection" to "Inspection", "end" to "Wrap-up")

/** "form.key" -> question, for every form a Review can show an answer of. */
fun questionsOf(trees: Map<String, FormTree?>): Map<String, Field> =
    trees.flatMap { (ns, t) -> t?.fields.orEmpty().map { "$ns.${it.key}" to it } }.toMap()

/** The line under an answer: that it is only a suggestion so far, or a Calculation typed over. */
fun reviewNote(r: ReviewData, f: Field, today: java.time.LocalDate): String? = when {
    f.fieldType.kind == Kind.CALC -> "Typed over by Ops".takeIf { f.key in r.typedOver }  // else worked out, set by no one
    f.key in r.defaults && f.key !in r.answers -> "Suggested · saved with your next change"
    else -> null
}

/** The Review tab of the web, on the Ops phone (docs/plan-review-and-calculation.md, part 3):
 *  the questions Admin built, read like the inspection's answers; a tap opens one in a sheet. */
@Composable
fun ReviewFormScreen(env: OpsEnv, id: String, onBack: () -> Unit) {
    val data = rememberBooking(env, id)
    val load = rememberLoad(env, "bookings/$id/review")
    val review = (load.value?.data as? JsonObject)?.let(ReviewData::parse)
    val tree = rememberLoad(env, review?.version?.let { "form-versions/$it" }).value?.data?.let { FormTree.parse(it as JsonObject) }
    val forms = rememberLoad(env, "forms").value?.data?.rows().orEmpty()
    val bookingVersion = forms.firstOrNull { it.s("type") == "booking" }?.o("published_version")?.int("id")
    val bookingTree = rememberLoad(env, bookingVersion?.let { "form-versions/$it" }).value?.data?.let { FormTree.parse(it as JsonObject) }
    val media = MediaItem.list(rememberLoad(env, "bookings/$id/media").value?.data?.rows().orEmpty()).filter { it.status in ARRIVED }
    // files added to a shown answer set "Can be edited here" go in with that change (beta round 2)
    val uploader = rememberOpsUploader(env, id, data, load.value?.offline == false)
    var editing by remember { mutableStateOf<Field?>(null) }
    var viewing by remember { mutableStateOf<Pair<MediaItem, String>?>(null) }
    val scroll = rememberScrollState()
    val path = "bookings/$id/review"
    // the Review's saver while it is drawn (not state: it never redraws anything). Back with changes not
    // saved asks first (owner, 2026-12-11: a Save button, no autosave); any other way away (a link, the
    // screen made again) keeps them, with what each was made over, for when the Review opens again
    val saver = remember { arrayOf<SaveOnTap?>(null) }
    var discarding by remember { mutableStateOf(0) }
    // Discard from Back leaves the Review; from the strip it stays
    var leaveAfterDiscard by remember { mutableStateOf(true) }
    val waiting = { saver[0]?.unsent?.size ?: env.actions.waiting[path]?.changes?.size ?: 0 }
    val leave = { waiting().let { if (it > 0) { leaveAfterDiscard = true; discarding = it } else onBack() } }
    BackHandler(onBack = leave)
    if (discarding > 0) Confirm("Discard ${changesWord(discarding)}?", "They are not saved.", "Discard",
        onClose = { discarding = 0 }, no = "Keep editing") {
        discarding = 0
        saver[0]?.discard() ?: env.actions.waiting.remove(path)
        if (leaveAfterDiscard) onBack()
    }
    Box(Modifier.fillMaxSize()) {
    // a photo opens over the Review, which stays as it is underneath (its changes, where it was scrolled)
    viewing?.let { (m, label) ->
        Box(Modifier.zIndex(1f).fillMaxSize().clickable(remember { MutableInteractionSource() }, indication = null) {}) {
            MediaViewer(env, m, fieldLabel = label, onClose = { viewing = null })
        }
    }
    Column(Modifier.fillMaxSize().background(Vayu.colors.bg)) {
        SubHeader("Review", data?.b?.code, leave)
        val message = when {
            review == null && load.error != null -> load.error
            review == null || tree == null || data == null -> "Loading…"
            !review.open -> "The Review opens once the expert has checked in and any conflict is settled."
            else -> null
        }
        if (message != null || review == null || tree == null || data == null) {
            Text(message.orEmpty(), color = Vayu.colors.muted, modifier = Modifier.padding(20.dp)); return
        }
        OfflineNote(load.value)
        val booking = (JsonLogic.fromJson(data.b.answers) as? Map<String, Any?>).orEmpty()
        // a shown answer's value as the server has it now
        val latest = remember { arrayOf<(String) -> Any?>({ null }) }
        latest[0] = { ref -> ref.substringAfter(".").let { k -> if (ref.startsWith("booking.")) booking[k] else data.answers[ref.substringBefore(".")]?.get(k) } }
        // the shown answers whose question takes files: only their new files are taken back on Discard
        val mediaRefs = remember { arrayOf<Set<String>>(emptySet()) }
        // saved when Ops tap Save (owner, 2026-12-11); the suggestions shown are confirmed with the first save, as on the web.
        // A change to a shown answer ("src:form.key") goes to the original question (beta round 2).
        // the Review as it is now (a save sends today's suggestions, never those of when the screen opened)
        val now = remember { arrayOf(review) }
        now[0] = review
        val auto = androidx.compose.runtime.remember(id) {
            val me = arrayOf<SaveOnTap?>(null)
            env.actions.saveOnTap(review.rowVersion, path, { changes, rv -> buildJsonObject {
                put("row_version", rv)
                val (src, own) = changes.entries.partition { it.key.startsWith(SRC) }
                val r = now[0]
                put("answers", JsonLogic.toJson(r.defaults.filterKeys { it !in r.answers } + own.associate { it.key to it.value }))
                if (src.isNotEmpty()) put("sources", buildJsonObject {
                    // each with the answer it was changed over: the server refuses it if that changed since
                    src.forEach { (k, v) -> put(k.removePrefix(SRC), JsonLogic.toJson(listOf(me[0]?.overOf(k), v))) }
                })
            } }, kept = { r -> (r["answers"] as? JsonObject)?.keys?.let { it + ReviewData.parse(r).editableSources.map { s -> SRC + s } } },
                // files added for a change Ops discard (or the server would not take): taken back
                dropped = { gone -> gone.filterKeys { it.removePrefix(SRC) in mediaRefs[0] }.forEach { (k, v) ->
                    env.actions.takeBack((v as? List<*>).orEmpty() - (latest[0](k.removePrefix(SRC)) as? List<*>).orEmpty().toSet()) } }
            ) { e, _ -> reviewRefusal(e, env) }.also { me[0] = it }
        }
        // what each change is made over: the Review's own answer, or a shown answer as its form has it
        // (a suggestion counts as the saved answer: any save confirms it)
        auto.savedNow = { k -> if (k.startsWith(SRC)) latest[0](k.removePrefix(SRC)) else review.answers[k] ?: review.defaults[k] }
        DisposableEffect(auto) {
            saver[0] = auto
            auto.restore(env.actions.waiting.remove(path))
            // away without Discard: the changes wait for the Review; a save on its way says if it fails
            onDispose {
                saver[0] = null
                auto.keep().takeIf { it.changes.isNotEmpty() }?.let { env.actions.waiting[path] = it }
            }
        }
        auto.seen(review.rowVersion)
        val canFill = env.can("review.fill") && load.value?.offline == false
        // a shown answer's change is named by the Review question that shows it
        if (canFill) SaveBar(auto) { k -> tree.fields.firstOrNull { if (k.startsWith(SRC)) it.config["source"] == k.removePrefix(SRC) else it.key == k }?.label ?: k }
        // only while something is changed (owner, 2026-12-11, option B): a slim strip at the top with
        // Discard and Save; it stays while the questions scroll under it
        val waitingNow = auto.unsent.size
        val sending = auto.sending.isNotEmpty()
        if (canFill && (waitingNow > 0 || sending)) Row(Modifier.fillMaxWidth().background(Vayu.colors.warnTint)
            .padding(start = 20.dp, end = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(if (sending) "Saving…" else "${changesWord(waitingNow)} not saved", fontSize = 13.sp, color = Vayu.colors.ink,
                modifier = Modifier.weight(1f).semantics { liveRegion = LiveRegionMode.Polite })
            if (!sending) {
                Text("Discard", fontSize = 14.sp, color = Vayu.colors.ink2, modifier = Modifier
                    .clickable(role = Role.Button) { leaveAfterDiscard = false; discarding = waitingNow }
                    .padding(horizontal = 12.dp, vertical = 14.dp))
                Text("Save", fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.primary, modifier = Modifier
                    .clickable(role = Role.Button) { auto.flush() }.padding(horizontal = 12.dp, vertical = 14.dp))
            }
        }
        review.last?.let { (by, at) ->
            Text("Last changed by $by · ${whenStamp(at, env.today())}", fontSize = 12.sp, color = Vayu.colors.muted,
                modifier = Modifier.padding(horizontal = 20.dp, vertical = 6.dp))
        }
        val tm = data.b.t.timing
        // what Vayu knows of the timing (the server's TIMING_FACTS); unknown stays empty
        val timing = mapOf("late" to tm?.lateMinutes?.let { tm.late }, "late_minutes" to tm?.lateMinutes,
            "quick" to tm?.durationMinutes?.let { tm.quick }, "duration_minutes" to tm?.durationMinutes)
        val shown = review.values + (review.values.keys + auto.unsent.keys + auto.sending.keys).filter { auto.has(it) }.associateWith { auto.value(it) }
        val filled = Filled(data.trees + ("review" to tree), data.answers + mapOf("review" to shown, "timing" to timing, "expert" to review.expert),
            booking, env.today().toString())
        // the Review may show its own questions too
        val sources = questionsOf(data.trees + ("booking" to bookingTree) + ("review" to tree))
        mediaRefs[0] = sources.filterValues { it.isMedia }.keys
        val parts = data.answers + ("review" to shown)
        val today = env.today()
        Column(Modifier.weight(1f).verticalScroll(scroll)) {
            filled.visiblePages("review").forEach { page ->
                page.sections.forEach { sec ->
                    val fields = sec.fields.filter { filled.visible("review", it.key) }
                    if (fields.isEmpty()) return@forEach
                    Text(sec.title, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink2,
                        modifier = Modifier.padding(top = 12.dp).fillMaxWidth().background(Vayu.colors.soft).padding(horizontal = 20.dp, vertical = 8.dp))
                    fields.forEach { f ->
                        val calc = f.fieldType.kind == Kind.CALC
                        // a shown answer set "Can be edited here" that this person may change: the original question's input
                        val ref = (f.config["source"] as? String).orEmpty()
                        val source = sources[ref]
                        if (canFill && f.fieldType.kind == Kind.SHOW && ref in review.editableSources && source != null && source.isMedia) {
                            val k = SRC + ref
                            val have = ((if (auto.has(k)) auto.value(k) else latest[0](ref)) as? List<*>).orEmpty().map { it.toString() }
                            val fresh = have.size - (latest[0](ref) as? List<*>).orEmpty().size
                            val where = PART_NAME[ref.substringBefore(".")] ?: ref.substringBefore(".")
                            Column(Modifier.padding(horizontal = 20.dp, vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Text(f.label, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink)
                                ShownAnswer(env, f, sources, parts, booking, media) { viewing = it to f.label }
                                if (fresh > 0) Text("$fresh new file${if (fresh == 1) "" else "s"} · goes in with the save", fontSize = 12.sp, color = Vayu.colors.muted)
                                auto.wrong(k)?.let { Text(it, fontSize = 12.sp, color = Vayu.colors.bad) }
                                if (uploader.canAdd(ref.substringBefore("."), source, have.size)) SoftButton(if (source.type == "video") "Add video" else if (source.type == "file") "Add file" else "Add photo",
                                    // the list as it is when this file arrives, not when Add was tapped: two picks
                                    // uploading at once both stay (Android review SE-C-7)
                                    { uploader.send(source) { newId ->
                                        val now = ((if (auto.has(k)) auto.value(k) else latest[0](ref)) as? List<*>).orEmpty().map { it.toString() }
                                        auto.change(k, now + newId)
                                    } })
                                Text("From $where · changing it changes the ${where.lowercase()} answer", fontSize = 12.sp, color = Vayu.colors.muted)
                            }
                            HorizontalDivider(color = Vayu.colors.line, modifier = Modifier.padding(horizontal = 20.dp))
                            return@forEach
                        }
                        if (canFill && f.fieldType.kind == Kind.SHOW && ref in review.editableSources && source != null && !source.isMedia) {
                            val k = SRC + ref
                            val v = if (auto.has(k)) auto.value(k) else latest[0](ref)
                            val where = PART_NAME[ref.substringBefore(".")] ?: ref.substringBefore(".")
                            Column(Modifier.padding(horizontal = 20.dp)) {
                                Question(source.copy(label = f.label), v, false, false, auto.wrong(k) ?: answerProblem(source, v), false, opsFieldEnv(env),
                                    note = { Text("From $where · changing it changes the ${where.lowercase()} answer", fontSize = 12.sp, color = Vayu.colors.muted) }) {
                                    auto.change(k, it, source.isTyped)
                                }
                            }
                            return@forEach
                        }
                        // answered right here, saved with Save; a Calculation set to "Ops can type over" opens a box, as on the web
                        if (canFill && f.editable && !calc && f.fieldType.kind != Kind.SHOW) {
                            Column(Modifier.padding(horizontal = 20.dp)) {
                                Question(f, shown[f.key], filled.required("review", f.key), false,
                                    auto.wrong(f.key) ?: answerProblem(f, shown[f.key]), false, opsFieldEnv(env),
                                    note = reviewNote(review, f, today)?.let { t -> { Text(t, fontSize = 12.sp, color = Vayu.colors.muted) } }) {
                                    auto.change(f.key, it, f.isTyped)
                                }
                            }
                            return@forEach
                        }
                        val editable = canFill && f.level == "edit" && calc && f.config["overwrite"] == true
                        Column(Modifier.padding(horizontal = 20.dp)) {
                            Row(Modifier.fillMaxWidth().heightIn(min = 60.dp).clickable(enabled = editable, role = Role.Button) { editing = f }
                                .padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                                Column(Modifier.weight(1f)) {
                                    Text(f.label, fontSize = 12.sp, color = Vayu.colors.muted)
                                    when (f.fieldType.kind) {
                                        Kind.SHOW -> ShownAnswer(env, f, sources, parts, booking, media) { viewing = it to f.label }
                                        Kind.CALC -> {
                                            // live, as on the web; a number Ops typed over is what is saved
                                            val typed = (review.answers[f.key] as? Number)?.takeIf { f.key in review.typedOver }
                                            val shown = typed?.let { CalcShown(CalcShown.number(f, it.toDouble()), true) }
                                                ?: filled.calcShown("review", f)
                                            Text(shown.text, fontSize = if (shown.ready) 20.sp else 14.sp,
                                                fontWeight = if (shown.ready) FontWeight.Bold else FontWeight.Medium,
                                                color = if (shown.ready) Vayu.colors.ink else Vayu.colors.warn)
                                        }
                                        else -> Text(review.values[f.key]?.let { answerText(f, it, env) } ?: "Not answered",
                                            color = if (f.key in review.values) Vayu.colors.ink else Vayu.colors.muted)
                                    }
                                    reviewNote(review, f, today)?.let { Text(it, fontSize = 12.sp, color = Vayu.colors.muted) }
                                }
                            }
                            HorizontalDivider(color = Vayu.colors.line)
                        }
                    }
                }
            }
            Spacer(Modifier.height(24.dp))
        }
        editing?.let { f ->
            val calc = true                         // the sheet is only for typing over a Calculation now
            // a Calculation's box starts empty unless Ops already typed over it
            var value by remember(f.key) { mutableStateOf(review.values[f.key]?.takeIf { !calc || f.key in review.typedOver }) }
            var error by remember(f.key) { mutableStateOf<String?>(null) }
            // the suggestions shown are confirmed with every save, as on the web; a Calculation's
            // number goes in "calc" (null: back to calculated)
            fun save(v: Any?) = env.actions.send("PATCH", "bookings/$id/review", buildJsonObject {
                put("row_version", review.rowVersion)
                put("answers", JsonLogic.toJson(review.defaults.filterKeys { it !in review.answers } + if (calc) emptyMap() else mapOf(f.key to v)))
                if (calc) put("calc", buildJsonObject { put(f.key, JsonLogic.toJson(v)) })
            }, "Saved.", refused = { e -> error = reviewRefusal(e, env).let { it.byKey[f.key] ?: it.words } }) { editing = null }
            VayuSheet({ editing = null }) {
                Column(Modifier.padding(horizontal = 20.dp).padding(bottom = 24.dp)) {
                    // typing over a Calculation: the same number box as a Number question
                    val asked = if (calc) f.copy(type = "number") else f
                    Question(asked, value, !calc && filled.required("review", f.key), false, error ?: answerProblem(asked, value), false, opsFieldEnv(env)) {
                        value = it; error = null
                    }
                    if (calc && f.key in review.typedOver) SoftButton("Back to calculated", { save(null) }, Modifier.padding(top = 10.dp))
                    Row(Modifier.padding(top = 14.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        SoftButton("Cancel", { editing = null }, Modifier.weight(1f))
                        PrimaryButton("Save", { save(value) }, Modifier.weight(1f))
                    }
                }
            }
        }
    }
    }
}

/** Another form's answer, read-only: photos and videos as tiles, anything else as text. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ShownAnswer(env: OpsEnv, f: Field, sources: Map<String, Field>, parts: Map<String, Map<String, Any?>>,
                        booking: Map<String, Any?>, media: List<MediaItem>, onOpen: (MediaItem) -> Unit) {
    val ref = f.config["source"] as? String ?: ""
    val ns = ref.substringBefore(".")
    val key = ref.substringAfter(".")
    val source = sources[ref]
    val value = if (ns == "booking") booking[key] else parts[ns]?.get(key)
    when {
        source == null -> Text("This question isn't in this booking's forms.", color = Vayu.colors.muted)
        source.isMedia -> {
            // the answer holds the files' ids (two forms may share a question key)
            val ids = (value as? List<*>).orEmpty().map { it.toString() }.toSet()
            val files = media.filter { it.id in ids }
            if (files.isEmpty()) Text("Not answered", color = Vayu.colors.muted)
            else FlowRow(Modifier.padding(top = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)) {
                files.forEach { m -> MediaTile(env, m, size = 72.dp) { onOpen(m) } }
            }
        }
        value == null -> Text("Not answered", color = Vayu.colors.muted)
        else -> Text(answerText(source, value, env), color = Vayu.colors.ink)
    }
}

/** Why the server refused a Review save: in words, and per question when it says which. */
internal fun reviewRefusal(e: ApiError, env: OpsEnv): Refusal = when (e.code) {
    // the reload brings theirs: changes over a question they changed give way, the rest wait (SaveOnTap)
    "STALE_REVIEW" -> Refusal("Someone else saved this Review meanwhile; theirs is loaded. Tap Try again to save yours.")
        .also { env.refresh() }
    "INVALID_ANSWERS" -> Refusal(e.message, e.answerErrors().mapValues { (_, v) -> v.ifBlank { null }?.let { refusalText(it) } ?: e.message })
    "FIELD_ACCESS" -> Refusal("You can't change this.", e.lockedKeys().associate { k -> (if ("." in k) SRC + k else k) to "You can't change this." })
    // a shown answer its own form won't take as it is (beta round 2): held with the reason, never retried
    "SOURCE_NEEDS_MORE", "SOURCE_NOT_ASKED", "STALE_ANSWER" ->
        Refusal(e.message, e.lockedKeys().associate { SRC + it to e.message }).also { if (e.code == "STALE_ANSWER") env.refresh() }
    else -> Refusal(e.message)
}

/** "1 change" / "3 changes": how many changes are not saved, said as on the web. */
fun changesWord(n: Int) = "$n change${if (n == 1) "" else "s"}"
