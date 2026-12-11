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
        Text("Denied by ${deny.by.name} · ${instantOf(deny.at)?.atZone(java.time.ZoneId.systemDefault())?.let { `in`.carcid.vayu.ui.clockOf(it) }.orEmpty()}",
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
    DisposableEffect(id) { onDispose { player?.release(); player = null } }
    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clip(RoundedCornerShape(12.dp)).background(Vayu.colors.bg).padding(horizontal = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        IconButton(onClick = {
            player?.let { it.release(); player = null; return@IconButton }
            scope.launch {
                note = null
                val url = try { MediaLinks.from(env.data.api.get("media/$id/url"))?.url } catch (e: ApiError) {
                    note = if (e.code == "VOICE_REMOVED") "Deleted after 90 days" else e.message; null
                }
                if (url.isNullOrEmpty()) return@launch
                runCatching {
                    MediaPlayer().apply {
                        setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build())
                        setDataSource(url)
                        setOnPreparedListener { it.start() }
                        setOnCompletionListener { it.release(); player = null }
                        prepareAsync()
                    }
                }.onSuccess { player = it }.onFailure { note = "Couldn't play it. Try again." }
            }
        }) { Icon(if (player != null) Icons.Outlined.Stop else Icons.Outlined.PlayArrow, if (player != null) "Stop" else "Play the voice note", tint = Vayu.colors.ink) }
        Text(note ?: "Voice note · ${seconds / 60}:${(seconds % 60).toString().padStart(2, '0')}",
            color = if (note != null) Vayu.colors.muted else Vayu.colors.ink, fontSize = 14.sp)
    }
}
