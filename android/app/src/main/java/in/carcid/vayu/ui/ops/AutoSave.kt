package `in`.carcid.vayu.ui.ops

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.ui.theme.Vayu
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Where one changed answer is on its way to the server. */
sealed interface Saving {
    data object Waiting : Saving
    data object Sending : Saving
    data object Saved : Saving
    /** [retry]: sending it again may work (no connection, someone else saved); false for a wrong answer, which only a new answer fixes */
    data class Failed(val message: String, val retry: Boolean = true) : Saving
}

/**
 * Save as you go (owner, 2026-12-03), as on the web: each change is sent a moment after the last
 * one, one save at a time, each with the row version the one before got back. [state] says per
 * key whether it is waiting, being sent, saved (for a few seconds) or refused; the SaveBar shows it. Runs in OpsModel's scope: leaving the screen ([flush]) still sends what is left.
 * [send] gets the changes and the row version and returns the new row version; it throws ApiError
 * when the server refuses, and [refusal] turns that into words (and per key, when it can).
 */
class AutoSave(private val scope: CoroutineScope, private var rowVersion: Int,
               private val send: suspend (changes: Map<String, Any?>, rowVersion: Int) -> Int,
               private val refusal: (ApiError) -> Pair<String, Map<String, String>> = { it.message to emptyMap() },
               private val afterMs: Long = SAVE_AFTER_MS, private val shownMs: Long = 2500) {
    /** Changed but not sent yet: key -> value (shown on the page instead of the saved answer). */
    var unsent by mutableStateOf(mapOf<String, Any?>()); private set
    /** Sent and not yet answered: key -> value (still shown, so the page does not jump back). */
    var sending by mutableStateOf(mapOf<String, Any?>()); private set
    /** Saved, until the reload brings the row version that has them: still shown, or the page would
     *  flash back to the old answer between the save and the reload (owner, 2026-12-03). */
    private var saved by mutableStateOf(mapOf<String, Any?>())
    private var savedAt = 0
    var state by mutableStateOf(mapOf<String, Saving>()); private set
    /** The last refusal, for the line at the top; null once a save goes through. */
    var problem by mutableStateOf<String?>(null); private set
    /** How many saves went through (the save bar completes on each). */
    var saves by mutableIntStateOf(0); private set
    private var timer: Job? = null
    private var running: Job? = null

    /** Every change not yet saved (being sent, then newer ones): what the page shows over the saved answers. */
    val changes: Map<String, Any?> get() = saved + sending + unsent

    /** What the page shows for [key] until the reload has it: the newest change, if any. */
    fun has(key: String) = key in unsent || key in sending || key in saved
    fun value(key: String): Any? = when (key) { in unsent -> unsent[key]; in sending -> sending[key]; else -> saved[key] }

    /** The row version the screen shows now: a newer one (someone else saved) is used by the next save,
     *  and once it holds this screen's saves their answers come from the reload. */
    fun seen(version: Int) {
        if (running?.isActive != true && version > rowVersion) rowVersion = version
        if (saved.isNotEmpty() && version >= savedAt) saved = emptyMap()
    }

    fun change(key: String, value: Any?) {
        unsent = unsent + (key to value)
        state = state + (key to Saving.Waiting)
        timer?.cancel()
        timer = scope.launch { delay(afterMs); go() }
    }

    /** Send what is waiting now (leaving the screen, "Try again"). */
    fun flush() { timer?.cancel(); go() }

    /** Saved, waiting or sending: nothing for the person to worry about. */
    val busy get() = unsent.isNotEmpty() || sending.isNotEmpty()

    private fun go() {
        if (running?.isActive == true || unsent.isEmpty()) return
        val batch = unsent
        unsent = emptyMap(); sending = batch
        state = state + batch.keys.associateWith { Saving.Sending }
        running = scope.launch {
            try {
                rowVersion = send(batch, rowVersion)
                saved = saved + batch; savedAt = rowVersion
                problem = null
                saves += 1
                state = state + batch.keys.filter { state[it] == Saving.Sending }.associateWith { Saving.Saved }
                sending = emptyMap()
                scope.launch {
                    delay(shownMs)
                    state = state.filterNot { (k, s) -> k in batch && s == Saving.Saved }
                }
            } catch (e: ApiError) {
                val (words, perKey) = refusal(e)
                problem = words
                // a refused change goes back to waiting for the person: shown with why, sent again on Try again
                unsent = batch + unsent
                sending = emptyMap()
                state = state + batch.keys.associateWith { k -> perKey[k]?.let { Saving.Failed(it, retry = false) } ?: Saving.Failed(words) }
            } finally {
                if (unsent.keys.any { state[it] == Saving.Waiting }) { timer?.cancel(); timer = scope.launch { delay(afterMs); go() } }
            }
        }
    }

    companion object { const val SAVE_AFTER_MS = 800L }
}

/**
 * The save bar (owner, 2026-12-03): a thin line over the top of the form. While changes are on their
 * way it fills green; once saved it completes and fades. Nothing shows while nothing changes. A
 * refusal turns it red with one line under it: which question, why, and Try again.
 * [labelOf] names a changed key for that line.
 */
@Composable
fun SaveBar(a: AutoSave, labelOf: (String) -> String) {
    val failed = a.state.entries.firstOrNull { it.value is Saving.Failed }
    val fill = remember { Animatable(0f) }
    val shown = remember { Animatable(0f) }
    LaunchedEffect(a.busy, failed?.key, a.saves) {
        when {
            failed != null -> { shown.snapTo(1f); fill.animateTo(1f, tween(200)) }
            a.busy -> { if (shown.value == 0f) fill.snapTo(0f); shown.snapTo(1f); fill.animateTo(0.85f, tween(1200)) }
            shown.value > 0f -> { fill.animateTo(1f, tween(200)); delay(350); shown.animateTo(0f, tween(300)) }
        }
    }
    val words = when { failed != null -> "Not saved"; a.busy -> "Saving"; a.saves > 0 -> "Saved"; else -> "No changes" }
    Column(Modifier.fillMaxWidth().semantics { contentDescription = "Save progress"; stateDescription = words }) {
        Box(Modifier.fillMaxWidth().height(3.dp).alpha(shown.value)) {
            Box(Modifier.fillMaxWidth(fill.value).fillMaxHeight().background(if (failed != null) Vayu.colors.bad else Vayu.colors.ok))
        }
        if (failed != null) Row(Modifier.fillMaxWidth().background(Vayu.colors.badTint).padding(start = 20.dp, end = 12.dp, top = 6.dp, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            val f = failed.value as Saving.Failed
            // a wrong answer: its reason is under the question, fixing it saves; else the reason here, and Try again
            Text(if (f.retry) "Not saved · ${f.message}" else "Not saved · ${labelOf(failed.key)}", fontSize = 13.sp, color = Vayu.colors.bad,
                maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(vertical = 8.dp))
            if (f.retry) Text("Try again", fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.bad,
                modifier = Modifier.clickable(role = Role.Button) { a.flush() }.padding(horizontal = 8.dp, vertical = 10.dp))
        }
    }
}
