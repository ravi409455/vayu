package `in`.carcid.vayu.ui.expert

import android.Manifest
import android.content.pm.PackageManager
import android.media.MediaPlayer
import android.media.MediaRecorder
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Stop
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import `in`.carcid.vayu.core.draft.LeadAnswer
import `in`.carcid.vayu.core.sync.Job
import `in`.carcid.vayu.ui.components.PrimaryButton
import `in`.carcid.vayu.ui.components.SoftButton
import `in`.carcid.vayu.ui.components.SoftField
import `in`.carcid.vayu.ui.components.VayuSheet
import `in`.carcid.vayu.ui.theme.Vayu
import kotlinx.coroutines.delay
import java.io.File

/** A voice note: up to a minute; under a second is a slip of the thumb (docs/plan-booking-acknowledgement.md). */
const val VOICE_MAX_S = 60
private const val VOICE_MIN_MS = 1000L

/**
 * Does this lead wait for the expert's Accept or Deny on this phone? An answer the phone holds for this
 * ask counts (waiting for signal, or sent and not yet in the downloaded leads); one refused, for an older
 * time or for an earlier ask, does not.
 */
fun needsAnswer(j: Job, mine: LeadAnswer?): Boolean =
    j.stage == "assigned" && j.assignedToMe && j.answer == "needed" && !answers(j, mine)

/** [mine] answers the lead's current ask. */
private fun answers(j: Job, mine: LeadAnswer?): Boolean = mine != null && mine.refused == null &&
    mine.slotDate == j.date && mine.slotTime == j.time &&
    (mine.askedSince.isEmpty() || j.askedSince.isEmpty() || mine.askedSince == j.askedSince)

/** He denied it (sent or waiting for signal): the lead leaves his list at once. */
fun denyWaiting(mine: LeadAnswer?): Boolean = mine != null && !mine.accept && mine.refused == null

/** His Accept waits for signal (the row says so). */
fun acceptWaiting(mine: LeadAnswer?): Boolean = mine != null && mine.accept && mine.refused == null && !mine.sent

/** The chip on a lead waiting for his answer. */
fun askLabel(j: Job): String = if (j.askedWhy == "time_changed") "Time changed · needs your answer" else "Needs your answer"

/** "0:14" */
fun voiceClock(s: Int): String = "%d:%02d".format(s / 60, s % 60)

/** What a voice note left the recorder as: the file and its length in seconds. */
data class Voice(val file: File, val seconds: Int)

/**
 * Why he can't take the lead: typed, or a voice note held on the mic (Ops read or hear it).
 * "Deny lead" stays off until there is one or the other.
 */
@Composable
fun DenySheet(j: Job, dir: File, onDismiss: () -> Unit, onDeny: (String, Voice?) -> Unit) {
    var text by remember(j.id) { mutableStateOf("") }
    var voice by remember(j.id) { mutableStateOf<Voice?>(null) }
    val can = text.isNotBlank() || voice != null
    // the voice note leaves with the deny; one dropped or abandoned goes from the phone
    VayuSheet(onDismiss = { voice?.file?.delete(); onDismiss() }, footer = {
        Row(Modifier.padding(horizontal = 20.dp, vertical = 14.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            SoftButton("Back", { voice?.file?.delete(); onDismiss() }, Modifier.weight(1f))
            PrimaryButton("Deny lead", { onDeny(text.trim(), voice) }, Modifier.weight(1f), enabled = can)
        }
    }) {
        Column(Modifier.padding(horizontal = 20.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("Why can't you take this lead?", fontSize = 18.sp, fontWeight = FontWeight.SemiBold, color = Vayu.colors.ink)
            Text("${j.bookingId} · ${listOf(dayLabel(j.date, java.time.LocalDate.now()), time12(j.time)).filter { it.isNotEmpty() }.joinToString(", ")}. Ops will read or hear this.",
                style = MaterialTheme.typography.bodyMedium, color = Vayu.colors.muted)
            SoftField(text, { if (it.length <= 500) text = it }, "Type the reason")
            Text("or", color = Vayu.colors.muted, modifier = Modifier.align(Alignment.CenterHorizontally))
            val v = voice
            if (v != null) VoicePlayer(v) { v.file.delete(); voice = null }
            else Recorder(dir) { voice = it }
            Spacer(Modifier.height(4.dp))
        }
    }
}

/** Hold to record, let go to stop; stops by itself at a minute. Asks for the mic the first time. */
@Composable
private fun Recorder(dir: File, onDone: (Voice) -> Unit) {
    val ctx = LocalContext.current
    var allowed by remember { mutableStateOf(ContextCompat.checkSelfPermission(ctx, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) }
    var refused by remember { mutableStateOf(false) }
    val ask = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestPermission()) { allowed = it; refused = !it }
    var secs by remember { mutableIntStateOf(0) }
    var recording by remember { mutableStateOf(false) }
    var hint by remember { mutableStateOf<String?>(null) }
    val rec = remember { VoiceRecorder(ctx, dir) }
    DisposableEffect(Unit) { onDispose { rec.cancel() } }
    fun finish() {
        recording = false
        val v = rec.stop()
        if (v == null) hint = "Hold the mic while you speak." else onDone(v)
    }
    fun begin() {
        if (!allowed) { ask.launch(Manifest.permission.RECORD_AUDIO); return }
        hint = null
        if (!rec.start()) { hint = "The mic is busy. Try again."; return }
        recording = true
    }
    LaunchedEffect(recording) {
        secs = 0
        while (recording) {
            delay(1000); secs++
            if (secs >= VOICE_MAX_S) finish()      // the recorder's own limit is a second later, so this one stops it
        }
    }
    Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.fillMaxWidth()) {
        Box(Modifier.size(72.dp).clip(CircleShape).background(if (recording) Vayu.colors.bad else Vayu.colors.soft)
            // TalkBack can't hold: a double tap starts, another stops
            .semantics {
                role = Role.Button
                contentDescription = if (recording) "Stop recording" else "Record a voice note"
                onClick { if (recording) finish() else begin(); true }
            }
            .pointerInput(allowed) {
                detectTapGestures(onPress = {
                    begin()
                    if (!recording) return@detectTapGestures
                    tryAwaitRelease()
                    if (recording) finish()
                })
            }, contentAlignment = Alignment.Center) {
            Icon(Icons.Outlined.Mic, contentDescription = null, tint = if (recording) Vayu.colors.bg else Vayu.colors.ink, modifier = Modifier.size(32.dp))
        }
        Spacer(Modifier.height(6.dp))
        Text(when {
            recording -> "Recording · ${voiceClock(secs)} · let go to stop"
            refused -> "The mic is off for Vayu. Type the reason, or allow the mic in Settings."
            hint != null -> hint.orEmpty()
            else -> "Hold to record · up to 60 s"
        }, style = MaterialTheme.typography.bodyMedium, color = if (refused) Vayu.colors.bad else Vayu.colors.muted)
        if (refused) Text("Open Settings", color = Vayu.colors.brand, fontWeight = FontWeight.SemiBold,
            modifier = Modifier.padding(top = 4.dp).clickable(role = Role.Button) {
                ctx.startActivity(android.content.Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    android.net.Uri.fromParts("package", ctx.packageName, null)))
            })
    }
}

/** Play back or delete a recorded note before it goes. */
@Composable
fun VoicePlayer(v: Voice, onDelete: (() -> Unit)? = null) {
    var playing by remember { mutableStateOf(false) }
    var failed by remember { mutableStateOf(false) }
    val player = remember { mutableStateOf<MediaPlayer?>(null) }
    DisposableEffect(v.file) { onDispose { player.value?.release(); player.value = null } }
    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).clip(RoundedCornerShape(14.dp)).background(Vayu.colors.soft).padding(horizontal = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        IconButton(onClick = {
            if (playing) { player.value?.stop(); player.value?.release(); player.value = null; playing = false }
            else {
                val p = MediaPlayer()
                try {
                    p.setDataSource(v.file.path); p.prepare(); p.start()
                    p.setOnCompletionListener { playing = false; it.release(); player.value = null }
                    player.value = p; playing = true; failed = false
                } catch (e: Exception) { p.release(); failed = true }
            }
        }) { Icon(if (playing) Icons.Outlined.Stop else Icons.Outlined.PlayArrow, contentDescription = if (playing) "Stop" else "Play the voice note", tint = Vayu.colors.ink) }
        Text(if (failed) "Couldn't play it" else "Voice note · ${voiceClock(v.seconds)}",
            color = if (failed) Vayu.colors.bad else Vayu.colors.ink, modifier = Modifier.weight(1f))
        if (onDelete != null) IconButton(onClick = { player.value?.release(); player.value = null; onDelete() }) {
            Icon(Icons.Outlined.Delete, contentDescription = "Delete the voice note", tint = Vayu.colors.bad)
        }
    }
}

/** AAC in MP4, mono, 32 kbps: about 240 KB a minute (the server takes up to 1 MB). */
private class VoiceRecorder(private val ctx: android.content.Context, private val dir: File) {
    private var rec: MediaRecorder? = null
    private var file: File? = null
    private var started = 0L

    fun start(): Boolean = runCatching {
        val f = File(dir, "voice-${java.util.UUID.randomUUID()}.m4a")
        val r = if (android.os.Build.VERSION.SDK_INT >= 31) MediaRecorder(ctx) else @Suppress("DEPRECATION") MediaRecorder()
        r.setAudioSource(MediaRecorder.AudioSource.MIC)
        r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
        r.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
        r.setAudioChannels(1); r.setAudioEncodingBitRate(32_000); r.setAudioSamplingRate(22_050)
        r.setMaxDuration((VOICE_MAX_S + 1) * 1000)      // a safety net: the sheet's own clock stops it at a minute
        r.setOutputFile(f.path)
        r.prepare(); r.start()
        rec = r; file = f; started = System.currentTimeMillis()
        true
    }.getOrElse { cancel(); false }

    /** The note, or null when it was too short (or the recorder failed); either way the recorder is free. */
    fun stop(): Voice? {
        val r = rec ?: return null
        val f = file
        val ms = System.currentTimeMillis() - started
        val ok = runCatching { r.stop() }.isSuccess
        r.release(); rec = null; file = null
        if (!ok || f == null || ms < VOICE_MIN_MS) { f?.delete(); return null }
        return Voice(f, ((ms + 500) / 1000).toInt().coerceIn(1, VOICE_MAX_S))
    }

    fun cancel() {
        rec?.let { runCatching { it.stop() }; it.release() }
        rec = null; file?.delete(); file = null
    }
}
