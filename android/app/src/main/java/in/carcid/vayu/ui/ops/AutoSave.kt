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
    /** [retry]: sending it again as it is may work (no connection); false for a wrong answer, which only another answer fixes */
    /** [about]: the question [message] speaks of, when it is another one this answer makes needed */
    data class Failed(val message: String, val retry: Boolean = true, val about: String? = null) : Saving
}

/** A save that went through: the new row version, and the changes the server did not keep (their question is not asked as things stand). */
data class Sent(val rowVersion: Int, val lost: Set<String> = emptySet())

/**
 * Why a save was refused, in [words]. [byKey]: per question, when the answers are wrong. A question
 * named there need not be one that was changed: an answer can make another one needed.
 */
data class Refusal(val words: String, val byKey: Map<String, String> = emptyMap())

/** Changes not saved, kept while their screen is away, with the saved answer each was made [over]. */
data class Kept(val changes: Map<String, Any?>, val over: Map<String, Any?>)

/**
 * Save as you go (owner, 2026-12-03), as on the web: each change is sent a moment after the last
 * one, one save at a time, each with the row version the one before got back. [state] says per
 * key whether it is waiting, being sent, saved (for a few seconds) or refused; the SaveBar shows it.
 * Runs in OpsModel's scope: leaving the screen ([leave]) still sends what is left.
 *
 * A wrong answer never holds up the others: changes go together first (an answer and the follow-up
 * it makes needed are only right together); if that is refused, the ones at fault are [held] and the
 * rest are saved. Held answers go along with every later save, until they fit or are undone.
 */
open class AutoSave(private val scope: CoroutineScope, private var rowVersion: Int,
               private val send: suspend (changes: Map<String, Any?>, rowVersion: Int) -> Sent,
               private val refusal: (ApiError, changed: Set<String>) -> Refusal = { e, _ -> Refusal(e.message) },
               protected val say: (String) -> Unit = {},
               /** changes given up (undone, discarded, or left with and not taken): a photo sent for one is taken back */
               private val dropped: (Map<String, Any?>) -> Unit = {},
               private val afterMs: Long = SAVE_AFTER_MS,
               private val typedMs: Long = TYPED_AFTER_MS, private val shownMs: Long = 2500) {
    /** Changed but not sent yet: key -> value (shown on the page instead of the saved answer). */
    var unsent by mutableStateOf(mapOf<String, Any?>()); private set
    /** Sent and not yet answered: key -> value (still shown, so the page does not jump back). */
    var sending by mutableStateOf(mapOf<String, Any?>()); private set
    /** Wrong answers, and those only asked because of one: in [unsent] too; the page opens their follow-ups. */
    var held by mutableStateOf(mapOf<String, Any?>()); private set
    /** Saved, until the reload brings the row version that has them: still shown, or the page would
     *  flash back to the old answer between the save and the reload (owner, 2026-12-03). */
    private var saved by mutableStateOf(mapOf<String, Any?>())
    private var savedAt = 0
    var state by mutableStateOf(mapOf<String, Saving>()); private set
    /** How many saves went through (the save bar completes on each). */
    var saves by mutableIntStateOf(0); private set
    /** What a key is called, for the words said after leaving (the SaveBar sets it). */
    internal var labelOf: (String) -> String = { it }
    private var left = false
    private var timer: Job? = null
    private var running: Job? = null
    private var wait = afterMs
    private var undoNext = emptySet<String>()

    /** Every change not yet saved (being sent, then newer ones): what the page shows over the saved answers. */
    val changes: Map<String, Any?> get() = saved + sending + unsent

    /** What the page shows for [key] until the reload has it: the newest change, if any. */
    fun has(key: String) = key in unsent || key in sending || key in saved
    fun value(key: String): Any? = when (key) { in unsent -> unsent[key]; in sending -> sending[key]; else -> saved[key] }
    /** Why [key] holds up a save, for the line under its question: its own answer was refused, or another one needs it. */
    fun wrong(key: String): String? = state.entries.firstNotNullOfOrNull { (k, s) ->
        (s as? Saving.Failed)?.takeIf { !it.retry && (it.about ?: k) == key }?.message }

    /** The row version the screen shows now: a newer one (someone else saved) is used by the next save,
     *  and once it holds this screen's saves their answers come from the reload. */
    fun seen(version: Int) {
        if (running?.isActive != true && version > rowVersion) { rowVersion = version; newer() }
        if (saved.isNotEmpty() && version >= savedAt) saved = emptyMap()
    }

    /** The saved answer each waiting change was made over: a newer version where someone else changed
     *  it makes the change give way, never overwrite theirs (Android review, 2026-12-11). */
    protected val over = mutableMapOf<String, Any?>()
    /** A key's saved answer as the screen has it now (set each time the screen draws). */
    var savedNow: (String) -> Any? = { null }
    /** The saved answer [key]'s change was made over (a shown answer's "as seen"). */
    fun overOf(key: String): Any? = if (key in over) over[key] else savedNow(key)

    /** [typed]: letters still coming, so wait longer before sending. */
    open fun change(key: String, value: Any?, typed: Boolean = false) {
        if (key !in over) over[key] = savedNow(key)
        unsent = unsent + (key to value)
        state = state + (key to Saving.Waiting)
        wait = if (typed) typedMs else afterMs
        later()
    }

    /** Send what is waiting now ("Try again"). */
    fun flush() { timer?.cancel(); go() }

    /** The person chose Discard: what is not sent is dropped. A list's items already on their way
     *  (a photo sent with Save) stay with that save. */
    open fun discard() {
        timer?.cancel()
        val gone = unsent
        unsent = emptyMap(); held = emptyMap(); state = state - gone.keys; over.clear()
        dropped(gone.mapValues { (k, v) ->
            val going = sending[k] ?: saved[k]
            if (v is List<*> && going is List<*>) v - going.toSet() else v
        })
    }

    /** The screen is left: send what is left, and say if the server does not take it. */
    fun leave() { left = true; flush() }

    /** Drop the refused answers: the saved ones show again. While a save is on its way, once it ends:
     *  only those refused when it was tapped, never one refused since. */
    fun undo() { if (running?.isActive == true) undoNext = held.keys else drop(held.keys) }

    private fun drop(keys: Set<String>) {
        undoNext = emptySet()
        val drop = keys.filter { it in held && state[it] != Saving.Waiting }.toSet()      // not one answered anew since
        val gone = unsent.filterKeys { it in drop }
        unsent = unsent - drop; state = state - drop; held = held - keys; over -= drop
        dropped(gone)
    }

    /** Saved, waiting or sending: nothing for the person to worry about (the bar fills). */
    open val busy get() = unsent.isNotEmpty() || sending.isNotEmpty()

    /** A reload brought a newer row version (someone else saved, or a recalculation): a waiting change
     *  whose answer someone else changed meanwhile gives way, said by name; the others stay. */
    protected fun newer() {
        val theirs = unsent.keys.filter { it in over && savedNow(it) != over[it] }.toSet()
        if (theirs.isEmpty()) return
        giveWay(theirs); over -= theirs
        say("Someone else changed ${theirs.joinToString { labelOf(it) }} meanwhile; their answer is shown.")
    }

    /** [done] was saved: a change made again meanwhile is now made over what was saved. */
    private fun stored(done: Map<String, Any?>) = done.forEach { (k, v) -> if (k in unsent) over[k] = v else over.remove(k) }

    /** Drop the changes to [keys]: their saved answers show again (a file sent for one is taken back). */
    protected fun giveWay(keys: Set<String>) {
        val gone = unsent.filterKeys { it in keys }
        unsent = unsent - keys; state = state - keys; held = held - keys
        dropped(gone)
    }

    /** The screen goes without Discard: the changes not sent leave with it (to come back); a save on
     *  its way still says if the server does not take it. */
    fun handOver(): Map<String, Any?> {
        val waiting = unsent
        unsent = emptyMap(); state = state - waiting.keys; held = emptyMap(); left = true
        return waiting
    }

    /** A change waits a moment, then goes. */
    protected open fun later() { timer?.cancel(); timer = scope.launch { delay(wait); go() } }

    private fun go() {
        if (running?.isActive == true || unsent.isEmpty()) return
        val batch = unsent
        unsent = emptyMap(); sending = batch
        // one refused before keeps saying why until it is taken
        state = state + batch.keys.filter { state[it] !is Saving.Failed }.associateWith { Saving.Sending }
        running = scope.launch {
            try {
                attempt(batch)
            } finally {
                sending = emptyMap()
                held = held.filterKeys { it in unsent }
                val undone = undoNext.isNotEmpty()
                if (undone) drop(undoNext)
                // what waited for an undone answer is tried without it
                if (unsent.keys.any { state[it] == Saving.Waiting } || undone && unsent.isNotEmpty()) later()
            }
            if (left && unsent.isNotEmpty()) { say("Not saved: " + unsent.keys.joinToString { labelOf(it) }); dropped(unsent) }
        }
    }

    /** Send [batch]; when it is refused for a wrong answer, hold what is at fault and send the rest. */
    private suspend fun attempt(batch: Map<String, Any?>, holding: Boolean = false) {
        val sent = try {
            send(batch, rowVersion)
        } catch (e: ApiError) {
            val why = refusal(e, batch.keys)
            if (why.byKey.isEmpty()) return keep(batch) { Saving.Failed(why.words) }    // no connection…
            val before = held.keys.filter { it in batch }
            val atFault = why.byKey.keys.filter { it in batch }
                .ifEmpty { before.takeIf { it.size < batch.size } ?: emptyList() }
                .ifEmpty { if (batch.size == 1) batch.keys.toList() else emptyList() }.toSet()
            if (atFault.isEmpty()) {                                  // which one it is can't be told: one at a time
                batch.forEach { (k, v) -> attempt(mapOf(k to v), holding = true) }
                return
            }
            // refused because of another question: that one is named, not the answer held for it
            val (otherKey, other) = why.byKey.entries.first()
            keep(batch.filterKeys { it in atFault }) { k ->
                why.byKey[k]?.let { Saving.Failed(it, retry = false) } ?: Saving.Failed(other, retry = false, about = otherKey) }
            held = held + batch.filterKeys { it in atFault }
            (batch - atFault).takeIf { it.isNotEmpty() }?.let { attempt(it, holding = true) }
            return
        }
        rowVersion = sent.rowVersion
        // asked only because of a held answer: it waits with it (without one, its question is simply gone)
        val waits = if (holding) batch.filterKeys { it in sent.lost } else emptyMap()
        keep(waits) { null }
        held = held + waits
        val done = batch - waits.keys
        done.filterKeys { it in sent.lost }.takeIf { it.isNotEmpty() }?.let(dropped)
        saved = saved - done.keys + done.filterKeys { it !in sent.lost }; savedAt = rowVersion
        sending = sending - done.keys
        saves += 1
        stored(done)
        // a newer change to the same question is still waiting: its state stays
        state = state + done.keys.filter { it !in unsent }.associateWith { Saving.Saved }
        scope.launch { delay(shownMs); state = state.filterNot { (k, s) -> k in done && s == Saving.Saved } }
    }

    /** Back to unsent, still shown on the page; a newer answer to the same question wins. */
    private fun keep(answers: Map<String, Any?>, why: (String) -> Saving?) {
        val mine = answers.filterKeys { it !in unsent }
        unsent = answers + unsent
        state = state - mine.keys + mine.keys.mapNotNull { k -> why(k)?.let { k to it } }
        sending = sending - answers.keys
    }

    companion object { const val SAVE_AFTER_MS = 800L; const val TYPED_AFTER_MS = 1500L }
}

/**
 * Saved when the person taps Save (the Review, owner 2026-12-11): changes wait until [flush]. Each
 * change remembers the saved answer it was made over ([savedNow] when first changed). When a newer
 * row version arrives (someone else saved, or a recalculation), a waiting change whose question
 * someone else changed meanwhile gives way, said by name: theirs shows, never overwritten; the others
 * stay and go with the newer version.
 */
class SaveOnTap(scope: CoroutineScope, rowVersion: Int,
                send: suspend (changes: Map<String, Any?>, rowVersion: Int) -> Sent,
                refusal: (ApiError, changed: Set<String>) -> Refusal = { e, _ -> Refusal(e.message) },
                say: (String) -> Unit = {}, dropped: (Map<String, Any?>) -> Unit = {}) :
    AutoSave(scope, rowVersion, send, refusal, say, dropped) {
    override fun later() {}
    /** Only a save on its way: changes waiting for Save are said under it, not by the bar. */
    override val busy get() = sending.isNotEmpty()


    /** The screen goes: what waits for Save, with what each was made over, to come back later. */
    fun keep(): Kept = handOver().let { w ->
        // one also on its way with Save is made over what that save sends
        Kept(w, over.filterKeys(w::containsKey) + sending.filterKeys(w::containsKey))
    }
    /** Changes kept while the screen was away: back as they were, then checked against what is saved now. */
    fun restore(kept: Kept?) {
        kept ?: return
        over.putAll(kept.over)
        kept.changes.forEach { (k, v) -> change(k, v) }
        newer()
    }
}

/**
 * The save bar (owner, 2026-12-03): a thin line over the top of the form. While changes are on their
 * way it fills green; once saved it completes and fades. Nothing shows while nothing changes. A
 * refusal turns it red with one line under it: which
 * question, why (also under it) and Undo, or why and Try again.
 * [labelOf] names a changed key for that line.
 */
@Composable
fun SaveBar(a: AutoSave, labelOf: (String) -> String) {
    androidx.compose.runtime.SideEffect { a.labelOf = labelOf }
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
            Text(if (f.retry) "Not saved · ${f.message}" else "Not saved · ${labelOf(f.about ?: failed.key)}\n${f.message}", fontSize = 13.sp, color = Vayu.colors.bad,
                maxLines = 3, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(vertical = 8.dp))
            Text(if (f.retry) "Try again" else "Undo", fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.bad,
                modifier = Modifier.clickable(role = Role.Button) { if (f.retry) a.flush() else a.undo() }.padding(horizontal = 8.dp, vertical = 10.dp))
        }
    }
}
