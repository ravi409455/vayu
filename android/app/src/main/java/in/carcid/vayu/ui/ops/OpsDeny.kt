package `in`.carcid.vayu.ui.ops

import android.media.AudioAttributes
import android.media.MediaPlayer
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.core.ops.LastDeny
import `in`.carcid.vayu.core.ops.MediaLinks
import `in`.carcid.vayu.ui.components.PrimaryButton
import `in`.carcid.vayu.ui.components.SoftButton
import `in`.carcid.vayu.ui.components.VayuSheet
import `in`.carcid.vayu.ui.expert.voiceClock
import `in`.carcid.vayu.ui.expert.whenStamp
import kotlinx.coroutines.delay
import `in`.carcid.vayu.ui.theme.Vayu
import kotlinx.coroutines.launch

/**
 * A booking a deny sent back to Unassigned (web: DeniedChip): a small red "Denied" chip in the Today
 * and Bookings rows and the booking header. A tap opens a sheet: who denied, when, how long before
 * the visit, his reason or voice note, then Call him and Assign.
 */
@Composable
fun DeniedChip(env: OpsEnv, b: Bk, canAssign: Boolean, onAssign: () -> Unit) {
    val d = b.t.lastDeny?.takeIf { b.stage == "draft" } ?: return
    var open by remember(b.id) { mutableStateOf(false) }
    Row(Modifier.heightIn(min = 28.dp).clip(RoundedCornerShape(14.dp)).background(Vayu.colors.badTint)
        .clickable(role = Role.Button, onClickLabel = "See why it was denied") { open = true }.padding(start = 10.dp, end = 6.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(2.dp)) {
        Text("Denied", fontSize = 13.sp, fontWeight = FontWeight.Medium, color = Vayu.colors.bad)
        Icon(Icons.Outlined.ExpandMore, null, tint = Vayu.colors.bad, modifier = Modifier.size(16.dp))
    }
    if (open) DenySheet(env, b, d, canAssign, onAssign = { open = false; onAssign() }, onClose = { open = false })
}

@Composable
private fun DenySheet(env: OpsEnv, b: Bk, d: LastDeny, canAssign: Boolean, onAssign: () -> Unit, onClose: () -> Unit) {
    val uri = LocalUriHandler.current
    val phone = env.labels.people.firstOrNull { it.id == d.by.id }?.phone.orEmpty().filter { it in "+0123456789" }
    VayuSheet(onClose, footer = {
        Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            if (phone.isNotEmpty()) SoftButton("Call ${d.by.name.split(" ").first()}", { uri.openUri("tel:$phone") }, Modifier.weight(1f))
            if (canAssign) PrimaryButton("Assign", onAssign, Modifier.weight(1f))
        }
    }) {
        Column(Modifier.padding(horizontal = 20.dp).padding(bottom = 4.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("${d.by.name} denied", fontSize = 19.sp, fontWeight = FontWeight.Bold, color = Vayu.colors.bad)
            // with the day: the deny stays until the next assign, maybe days later
            Text(listOfNotNull(whenStamp(d.at, java.time.LocalDate.now()), beforeVisit(d.at, b.date, b.time)).joinToString(" · "),
                fontSize = 14.sp, color = Vayu.colors.muted)
            if (d.reason.isNotBlank()) Text(d.reason, fontSize = 16.sp, color = Vayu.colors.ink,
                modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(Vayu.colors.soft).padding(12.dp))
            d.voice?.let { OpsVoice(env, it.id, it.seconds) }
        }
    }
}

/** A deny's voice note: play / pause, a bar and "0:01 / 0:03". The signed link (Ops / Admin only) is
 *  fetched at the first Play; one past 90 days or not there yet says the server's words. */
@Composable
fun OpsVoice(env: OpsEnv, id: String, seconds: Int) {
    val scope = rememberCoroutineScope()
    var player by remember { mutableStateOf<MediaPlayer?>(null) }
    var playing by remember { mutableStateOf(false) }
    var pos by remember { mutableIntStateOf(0) }
    var note by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(false) }
    DisposableEffect(id) { onDispose { player?.release(); player = null } }
    LaunchedEffect(playing) { while (playing) { player?.let { p -> runCatching { pos = p.currentPosition } }; delay(100) } }
    fun failed() { player?.release(); player = null; playing = false; loading = false; note = "Couldn't play it. Try again." }
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(Vayu.colors.soft).padding(horizontal = 10.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            // a second tap while the link loads does nothing (one player only)
            Box(Modifier.size(44.dp).clip(CircleShape).background(Vayu.colors.primary)
                .clickable(enabled = !loading, role = Role.Button) {
                    val p = player
                    when {
                        p != null && playing -> { p.pause(); playing = false }
                        p != null -> { p.start(); playing = true }
                        else -> { loading = true; note = null; scope.launch {
                            val url = try { MediaLinks.from(env.data.api.get("media/$id/url"))?.url } catch (e: ApiError) {
                                note = e.message; null                     // the server's words ("deleted after 90 days", not ready yet)
                            }
                            if (url.isNullOrEmpty()) { loading = false; return@launch }
                            val m = MediaPlayer()
                            try {
                                m.setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build())
                                m.setDataSource(url)
                                m.setOnPreparedListener { it.start(); loading = false; playing = true }
                                m.setOnCompletionListener { it.seekTo(0); pos = 0; playing = false }
                                m.setOnErrorListener { _, _, _ -> failed(); true }
                                m.prepareAsync()
                                player = m
                            } catch (e: Exception) { m.release(); failed() }
                        } }
                    }
                }.semantics { contentDescription = if (playing) "Pause the voice note" else "Play the voice note ${voiceClock(seconds)}" },
                contentAlignment = Alignment.Center) {
                Icon(if (playing) Icons.Outlined.Pause else Icons.Outlined.PlayArrow, null, tint = Vayu.colors.onPrimary)
            }
            Box(Modifier.weight(1f).height(4.dp).clip(RoundedCornerShape(2.dp)).background(Vayu.colors.line2)) {
                Box(Modifier.fillMaxHeight().fillMaxWidth((pos / 1000f / seconds.coerceAtLeast(1)).coerceIn(0f, 1f)).background(Vayu.colors.bad))
            }
            Text(if (loading) "Loading…" else "${voiceClock(pos / 1000)} / ${voiceClock(seconds)}", fontSize = 13.sp, color = Vayu.colors.muted, maxLines = 1)
        }
        note?.let { Text(it, fontSize = 13.sp, color = Vayu.colors.muted) }
    }
}
