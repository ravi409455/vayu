package `in`.carcid.vayu.ui.ops

import android.media.AudioAttributes
import android.media.MediaPlayer
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Stop
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.core.ops.LastDeny
import `in`.carcid.vayu.core.ops.MediaLinks
import `in`.carcid.vayu.ui.components.SoftButton
import `in`.carcid.vayu.ui.theme.Vayu
import kotlinx.coroutines.launch

/**
 * Why the last expert sent this booking back (web: DenyNote): who and when, the reason or his voice
 * note, then Assign and Call him. Shown on Unassigned until the next assign.
 */
@Composable
fun DenyBox(env: OpsEnv, deny: LastDeny, canAssign: Boolean, onAssign: () -> Unit) {
    val uri = LocalUriHandler.current
    val phone = env.labels.people.firstOrNull { it.id == deny.by.id }?.phone.orEmpty().filter { it in "+0123456789" }
    Column(Modifier.padding(top = 14.dp).fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Vayu.colors.badTint).padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        // with the day: the note stays until the next assign, maybe days later
        Text("Denied by ${deny.by.name} · ${`in`.carcid.vayu.ui.expert.whenStamp(deny.at, java.time.LocalDate.now())}",
            fontWeight = FontWeight.Bold, color = Vayu.colors.bad)
        if (deny.reason.isNotBlank()) Text("“${deny.reason}”", color = Vayu.colors.ink, fontSize = 14.sp)
        deny.voice?.let { OpsVoice(env, it.id, it.seconds) }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (canAssign) PillButton("Assign", true, onAssign)
            if (phone.isNotEmpty()) SoftButton("Call ${deny.by.name.split(" ").first()}", { uri.openUri("tel:$phone") })
        }
    }
}

/** Play a deny's voice note through its signed link (Ops / Admin only); one past 90 days says so. */
@Composable
fun OpsVoice(env: OpsEnv, id: String, seconds: Int) {
    val scope = rememberCoroutineScope()
    var player by remember { mutableStateOf<MediaPlayer?>(null) }
    var note by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(false) }
    DisposableEffect(id) { onDispose { player?.release(); player = null } }
    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RoundedCornerShape(12.dp)).background(Vayu.colors.bg).padding(horizontal = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        // a second tap while the link loads does nothing (one player only)
        IconButton(enabled = !loading, onClick = {
            player?.let { it.release(); player = null; return@IconButton }
            loading = true
            scope.launch {
                note = null
                val url = try { MediaLinks.from(env.data.api.get("media/$id/url"))?.url } catch (e: ApiError) {
                    note = e.message; null                     // the server's words ("deleted after 90 days", not ready yet)
                }
                if (url.isNullOrEmpty()) { loading = false; return@launch }
                val p = MediaPlayer()
                try {
                    p.setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build())
                    p.setDataSource(url)
                    p.setOnPreparedListener { it.start(); loading = false }
                    p.setOnCompletionListener { it.release(); player = null }
                    p.setOnErrorListener { mp, _, _ -> mp.release(); player = null; loading = false; note = "Couldn't play it. Try again."; true }
                    p.prepareAsync()
                    player = p
                } catch (e: Exception) { p.release(); loading = false; note = "Couldn't play it. Try again." }
            }
        }) { Icon(if (player != null) Icons.Outlined.Stop else Icons.Outlined.PlayArrow, if (player != null) "Stop" else "Play the voice note", tint = Vayu.colors.ink) }
        Text(note ?: if (loading) "Loading…" else "Voice note · ${`in`.carcid.vayu.ui.expert.voiceClock(seconds)}",
            color = if (note != null) Vayu.colors.muted else Vayu.colors.ink, fontSize = 14.sp)
    }
}
