package `in`.carcid.vayu.ui.expert

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.foundation.layout.width
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import `in`.carcid.vayu.core.draft.Draft
import `in`.carcid.vayu.core.draft.WAITS_FOR_PICKED
import `in`.carcid.vayu.ui.components.PrimaryButton
import `in`.carcid.vayu.ui.components.SoftButton
import `in`.carcid.vayu.ui.ops.fmtMinutes
import `in`.carcid.vayu.ui.theme.Vayu
import java.time.LocalDate
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId

/** "55 min early", "20 min late" or "on time": the check-in against the booked date and time; null when either is unknown. */
fun arrivalWords(arrivedIso: String?, date: String, time: String): String? = runCatching {
    // the booked time is India time, whatever zone the phone is set to
    val booked = LocalDate.parse(date).atTime(LocalTime.parse(time)).atZone(`in`.carcid.vayu.core.sync.IST).toInstant()
    // rounded to the nearest minute, as the server counts it (25 min 48 s = 26 min late)
    val m = Math.round(java.time.Duration.between(booked, OffsetDateTime.parse(arrivedIso).toInstant()).seconds / 60.0).toInt()
    when { m < 0 -> "${fmtMinutes(-m)} early"; m > 0 -> "${fmtMinutes(m)} late"; else -> "on time" }
}.getOrNull()

/** True once [queued] has stayed true a few seconds: a send that goes at once never flashes "No signal". */
@Composable
fun stillQueued(queued: Boolean): Boolean {
    var long by remember { mutableStateOf(false) }
    LaunchedEffect(queued) { long = false; if (queued) { kotlinx.coroutines.delay(3000); long = true } }
    return queued && long
}

/**
 * Checked in, not started: when they arrived against the booked time, what comes next, and the one
 * Start inspection button (asked once more, since it can't be undone). [hasCheckIn] false: a type
 * with no check-in form, where this tap is the arrival too.
 */
@Composable
fun ReadyScreen(env: InspectionEnv, draft: Draft, hasCheckIn: Boolean, onClose: () -> Unit, onStart: () -> Unit) {
    BackHandler(onBack = onClose)
    val uri = LocalUriHandler.current
    val job = env.job
    var asking by remember { mutableStateOf<String?>(null) }      // the time the question shows
    Column(Modifier.fillMaxSize().background(Vayu.colors.bg).safeDrawingPadding()) {
        Row(Modifier.fillMaxWidth().padding(start = 6.dp, end = 8.dp, top = 8.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            CloseButton("Close and keep the draft", onClose)
            Column(Modifier.weight(1f)) {
                Text("Ready to start", fontWeight = FontWeight.Bold, fontSize = 18.sp, color = Vayu.colors.ink, maxLines = 1)
                Text("${draft.code} · ${draft.customer}", fontSize = 13.sp, color = Vayu.colors.muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            draft.startedAt?.takeIf { hasCheckIn }?.let {
                Text("Checked in · ${shortTime(it)}", color = Vayu.colors.ok, fontWeight = FontWeight.SemiBold, fontSize = 14.sp,
                    modifier = Modifier.padding(top = 8.dp).clip(RoundedCornerShape(50)).background(Vayu.colors.okTint).padding(horizontal = 12.dp, vertical = 6.dp))
            }
            val arrived = if (hasCheckIn) job?.let { arrivalWords(draft.startedAt, it.date, it.time) } else null
            if (job != null && job.time.isNotEmpty()) Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Vayu.colors.soft).padding(horizontal = 16.dp, vertical = 6.dp)) {
                TimeLine("Booked for", time12(job.time))
                if (arrived != null) { HorizontalDivider(color = Vayu.colors.line); TimeLine("You arrived", arrived) }
            }
            Column {
                if (hasCheckIn) StepRow(Icons.Outlined.CheckCircle, Vayu.colors.ok, "Check-in",
                    when { draft.problemCode == WAITS_FOR_PICKED -> draft.problem.orEmpty()
                        stillQueued(!draft.startSent) -> "Waiting for signal"; else -> "Sent" })
                StepRow(Icons.Outlined.Lock, Vayu.colors.muted, "Inspection", "Opens when you start")
                StepRow(Icons.Outlined.Lock, Vayu.colors.muted, "Wrap-up", "After the inspection")
            }
            Text("Tap Start inspection when the customer and the car are ready.", color = Vayu.colors.ink2, fontSize = 14.sp)
            // digits only: a stored "*#06#"-style code must never reach the dialer
            val digits = job?.phone.orEmpty().filter { it in '0'..'9' }
            if (digits.isNotEmpty()) Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                SoftButton("Call", { uri.openUri("tel:" + (if (job!!.phone.trimStart().startsWith("+")) "+" else "") + digits) }, Modifier.weight(1f))
                SoftButton("WhatsApp", { uri.openUri("https://wa.me/$digits") }, Modifier.weight(1f))
            }
        }
        Box(Modifier.padding(start = 20.dp, end = 20.dp, top = 8.dp, bottom = 16.dp)) {
            PrimaryButton("Start inspection", { asking = shortTime(stamp("datetime", env.now())) })
        }
    }
    asking?.let { at -> StartDialog(at, onNo = { asking = null }) { asking = null; onStart() } }
}

/** "Customer and car ready?": a pocket tap or an early tap never starts the clock. */
@Composable
fun StartDialog(at: String, onNo: () -> Unit, onYes: () -> Unit) = AlertDialog(onDismissRequest = onNo,
    title = { Text("Customer and car ready?") },
    text = { Text("The inspection time starts now ($at). You can't undo this.") },
    // the main action as the app's dark button (design); Not yet stays a plain text button
    confirmButton = { PrimaryButton("Start now", onYes, Modifier.width(132.dp)) },
    dismissButton = { TextButton(onNo) { Text("Not yet") } })

@Composable
private fun TimeLine(label: String, value: String) {
    Row(Modifier.fillMaxWidth().heightIn(min = 44.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, color = Vayu.colors.muted, fontSize = 14.sp, modifier = Modifier.weight(1f))
        Text(value, color = Vayu.colors.ink, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
private fun StepRow(icon: ImageVector, tint: androidx.compose.ui.graphics.Color, title: String, sub: String) {
    Row(Modifier.fillMaxWidth().heightIn(min = 56.dp).padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Icon(if (sub == "Waiting for signal") Icons.Outlined.Schedule else icon, null, tint = if (sub == "Waiting for signal") Vayu.colors.warn else tint,
            modifier = Modifier.size(22.dp))
        Column(Modifier.weight(1f)) {
            Text(title, color = Vayu.colors.ink, fontWeight = FontWeight.SemiBold)
            Text(sub, fontSize = 13.sp, color = Vayu.colors.muted)
        }
    }
    HorizontalDivider(color = Vayu.colors.line)
}
