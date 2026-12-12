package `in`.carcid.vayu

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.google.firebase.messaging.FirebaseMessaging
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import `in`.carcid.vayu.core.alerts.reminders
import `in`.carcid.vayu.core.alerts.stuck
import `in`.carcid.vayu.core.api.ApiError
import kotlinx.coroutines.async
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import java.io.File
import java.time.Duration
import java.time.Instant
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume

/** Notices on the phone: pushes from the server, job reminders, photos that won't send. */
object Notices {
    /** Before F-4: every notice, at DEFAULT. Now only those about no booking (Android never raises an existing channel). */
    private const val JOBS = "jobs"
    /** Notices about a lead / booking, at HIGH: a banner, and on a busy lock screen they sit with other apps' HIGH ones (F-4). */
    private const val LEADS = "leads"
    private const val PROBLEMS = "problems"
    const val EXTRA_BOOKING = "booking"
    const val EXTRA_UPDATE = "update"
    /** A notice's Deny button: open the lead with the Deny sheet up. */
    const val EXTRA_DENY = "deny"

    private fun channels(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        // the name is the signed-in person's word (Settings shows it); the id never changes
        val ops = (ctx.applicationContext as? VayuApp)?.graph?.tokens?.me()?.get("role") == "ops"
        nm.createNotificationChannel(NotificationChannel(LEADS, if (ops) "Bookings" else "Leads", NotificationManager.IMPORTANCE_HIGH))
        nm.createNotificationChannel(NotificationChannel(JOBS, "Other updates", NotificationManager.IMPORTANCE_DEFAULT))
        nm.createNotificationChannel(NotificationChannel(PROBLEMS, "Problems", NotificationManager.IMPORTANCE_HIGH))
    }

    private const val FLAGS = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT

    /**
     * Show one notice; tapping it opens the app on [booking]. Silent if notices aren't allowed.
     * CarCID red with a car (problems: red with a warning sign). [body]'s first line shows folded,
     * all of it opened. [lead]: the expert's own lead, for Directions / Call / Open buttons.
     */
    fun show(ctx: Context, tag: String, title: String, body: String, booking: String?, problem: Boolean = false,
             lead: `in`.carcid.vayu.core.sync.Job? = null, update: Boolean = false) {
        if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED &&
            android.os.Build.VERSION.SDK_INT >= 33) return
        channels(ctx)
        val channel = when { problem -> PROBLEMS; !booking.isNullOrBlank() -> LEADS; else -> JOBS }
        val icon = if (problem) R.drawable.ic_notice_alert else R.drawable.ic_notice_car
        val color = ContextCompat.getColor(ctx, if (problem) R.color.notice_problem else R.color.brand)
        val open = PendingIntent.getActivity(ctx, tag.hashCode(), Intent(ctx, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .apply { if (!booking.isNullOrBlank()) putExtra(EXTRA_BOOKING, booking); if (update) putExtra(EXTRA_UPDATE, true) }, FLAGS)
        val n = NotificationCompat.Builder(ctx, channel)
            .setSmallIcon(icon).setColor(color)
            .setContentTitle(title).setContentText(body.substringBefore('\n'))
            .apply { if (body.isNotBlank()) setStyle(NotificationCompat.BigTextStyle().bigText(body)) }
            .setCategory(when (channel) { PROBLEMS -> NotificationCompat.CATEGORY_ERROR; LEADS -> NotificationCompat.CATEGORY_REMINDER
                else -> NotificationCompat.CATEGORY_EVENT })
            .setPriority(if (channel == JOBS) NotificationCompat.PRIORITY_DEFAULT else NotificationCompat.PRIORITY_HIGH)  // before Android 8
            // its own group: Android doesn't fold 4+ Vayu notices into one bundle that a busy lock screen leaves off
            .setGroup(tag)
            .setAutoCancel(true)
            // the body (customer name, address) is hidden on the lock screen only when the phone is set to
            // hide sensitive notification content: experts and Ops are asked to turn that on (owner, 2026-12-11)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setPublicVersion(NotificationCompat.Builder(ctx, channel).setSmallIcon(icon).setColor(color)
                .setContentTitle(lockTitle(title)).setContentText("Unlock to see the details.").build())
            .setContentIntent(open)
        val user = (ctx.applicationContext as? VayuApp)?.graph?.signedInId()
        val asks = lead != null && user != null && `in`.carcid.vayu.ui.expert.needsAnswer(lead,
            (ctx.applicationContext as VayuApp).graph.answers(user).of(lead.id))
        // a button works only on the unlocked phone: nobody accepts or calls from the lock screen (Android review, 2026-12-11)
        fun button(label: String, intent: PendingIntent) =
            n.addAction(NotificationCompat.Action.Builder(0, label, intent).setAuthenticationRequired(true).build())
        if (asks) answerButtons(ctx, tag, lead).forEach { (label, intent) -> button(label, intent) }
        else if (lead != null) leadButtons(ctx, tag, lead).forEach { (label, intent) -> button(label, intent) }
        if (lead != null || (problem && !booking.isNullOrBlank())) button(if (problem) "Open booking" else "Open", open)
        runCatching { NotificationManagerCompat.from(ctx).notify(tag, 0, n.build()) }
    }

    /**
     * The title as the lock screen shows it: what and when, without the booking ID (F-075).
     * ponytail: titles end " · <ID>" and an ID has no spaces, a time always does ("Wed 14 Oct, 3:30 pm").
     */
    fun lockTitle(title: String): String {
        val last = title.substringAfterLast(" · ", "")
        return if (last.isNotEmpty() && last.none { it.isWhitespace() }) title.substringBeforeLast(" · ") else title
    }

    /** A lead's notices share one tag: a newer ask replaces the older, and an answer clears it. */
    fun leadTag(booking: String) = "lead-$booking"

    /** He answered the lead in the app: its notice (Accept · Deny) would only mislead. */
    fun answered(ctx: Context, booking: String) {
        runCatching { NotificationManagerCompat.from(ctx).cancel(leadTag(booking), 0) }
    }

    /** Accept from the notice (no app opens); Deny opens the lead on the Deny sheet (a reason is needed). */
    internal fun answerButtons(ctx: Context, tag: String, j: `in`.carcid.vayu.core.sync.Job,
                               sdk: Int = android.os.Build.VERSION.SDK_INT): List<Pair<String, PendingIntent>> = listOfNotNull(
        // before Android 12 a button can't ask for the unlock, and Accept acts without opening the app:
        // left off there (the notice opens the lead, where Accept is)
        ("Accept" to PendingIntent.getBroadcast(ctx, "$tag-accept".hashCode(), Intent(ctx, AnswerReceiver::class.java)
            .putExtra("booking", j.id).putExtra("tag", tag).putExtra("date", j.date).putExtra("time", j.time), FLAGS))
            .takeIf { sdk >= 31 },
        "Deny" to PendingIntent.getActivity(ctx, "$tag-deny".hashCode(), Intent(ctx, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP).putExtra(EXTRA_DENY, j.id), FLAGS),
    )

    /** Directions and Call, as the lead page has them (digits only: a "*#06#" code never reaches the dialer). */
    internal fun leadButtons(ctx: Context, tag: String, j: `in`.carcid.vayu.core.sync.Job): List<Pair<String, PendingIntent>> {
        val place = listOf(j.address, j.city).filter { it.isNotBlank() }.joinToString(", ")
        val digits = j.phone.filter { it in '0'..'9' }
        fun view(key: String, intent: Intent) = PendingIntent.getActivity(ctx, "$tag-$key".hashCode(), intent, FLAGS)
        return listOfNotNull(
            if (place.isEmpty()) null else "Directions" to view("map", Intent(Intent.ACTION_VIEW,
                android.net.Uri.parse("https://www.google.com/maps/search/?api=1&query=" + java.net.URLEncoder.encode(place, "UTF-8")))),
            if (digits.isEmpty()) null else "Call" to view("call", Intent(Intent.ACTION_DIAL,
                android.net.Uri.parse("tel:" + (if (j.phone.trimStart().startsWith("+")) "+" else "") + digits))),
        )
    }

    /** This phone's push token (null without Google Play services or signal). */
    suspend fun token(): String? = suspendCancellableCoroutine { c ->
        runCatching {
            FirebaseMessaging.getInstance().token.addOnCompleteListener { t -> if (c.isActive) c.resume(if (t.isSuccessful) t.result else null) }
        }.onFailure { if (c.isActive) c.resume(null) }
    }
}

/** Pushes from the server. Each one is shown, and what it is about is fetched (a sync). */
class VayuMessaging : FirebaseMessagingService() {
    override fun onNewToken(token: String) {
        val graph = (application as VayuApp).graph
        if (graph.signedInId() == null) return             // sent at the next sign-in instead
        graph.sendPushToken()
    }

    override fun onMessageReceived(message: RemoteMessage) {
        val graph = (application as VayuApp).graph
        if (graph.signedInId() == null) return
        // a push carries only the notice's id; its words are read with this phone's own sign-in,
        // so a push meant for someone else finds nothing and shows nothing
        // a silent push: Admin ended a notice, an open app drops it now (nothing is shown)
        if (message.data["refresh"] == "notices") { graph.pushed(); return }
        val id = message.data["id"]?.toLongOrNull() ?: return
        val fetched = runCatching { kotlinx.coroutines.runBlocking { `in`.carcid.vayu.ui.parseNotes(graph.api.notifications()) } }.getOrNull()
        val note = fetched?.notes?.firstOrNull { it.id == id }
        if (note == null) {
            // its words couldn't be read (weak signal): still said, never a silent HIGH push (Android lowers apps
            // that send those, and a new lead then arrives late), and the leads are fetched (Android review GAP-5).
            // Read but not found (meant for someone else on this phone): nothing.
            if (fetched == null) {
                Notices.show(this, "push-$id", "New update", "Open Vayu to see it.", null)
                if (!graph.pushed()) SyncWorker.enqueue(this)
            }
            return
        }
        // fetched fresh: a lead the phone holds from before it was asked (launch day) shows Accept · Deny too
        val lead = if (note.kind in LEAD_KINDS) runCatching { kotlinx.coroutines.runBlocking {
            leadFor(graph, note.booking, fresh = true) } }.getOrNull() else null
        val tag = if (note.kind in LEAD_KINDS && note.booking != null) Notices.leadTag(note.booking) else "push-$id"
        Notices.show(this, tag, note.title, note.body, note.booking, problem = note.kind == "problem", lead = lead,
            update = note.kind == "update")
        // the app is open: it refreshes now; closed: an expert's jobs are fetched so they're there offline
        if (!graph.pushed()) SyncWorker.enqueue(this)
    }
}

/** Download an expert's leads into the phone's store (as the app's own sync does). */
suspend fun syncJobs(graph: Graph, user: Int) {
    val store = graph.jobs(user)
    val keep = graph.pinned(user)
    store.apply(graph.api.syncJobs(store.haveVersions(), store.since(), keep), System.currentTimeMillis(),
        keep = keep, elapsed = android.os.SystemClock.elapsedRealtime())
    graph.pruneAnswers(user)
}

/** The notices that ask for an answer, and carry the lead's buttons. */
val LEAD_KINDS = setOf("assigned", "ask_again", "answer_remind")

/**
 * A notice's Accept: saved like the app's own, sent with signal (the outbox); the notice then says so.
 * The time is the one the phone holds for the lead (the server refuses an Accept for an older one).
 */
class AnswerReceiver : android.content.BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val graph = (context.applicationContext as VayuApp).graph
        val user = graph.signedInId() ?: return
        val id = intent.getStringExtra("booking") ?: return
        val tag = intent.getStringExtra("tag") ?: return
        val pending = goAsync()                                   // files are read and written off the main thread
        kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.IO).launch {
            try { accept(context, graph, user, id, tag, intent.getStringExtra("date"), intent.getStringExtra("time")) }
            finally { pending.finish() }
        }
    }

    private fun accept(ctx: Context, graph: Graph, user: Int, id: String, tag: String, date: String?, time: String?) {
        val j = graph.jobs(user).jobs().firstOrNull { it.id == id && it.assignedToMe }
        val answers = graph.answers(user)
        when {
            // answered in the app meanwhile (a deny waiting for signal stays a deny), or no longer his
            j == null || !`in`.carcid.vayu.ui.expert.needsAnswer(j, answers.of(id)) ->
                runCatching { NotificationManagerCompat.from(ctx).cancel(tag, 0) }
            // the notice showed an older time: he answers the new one in the app
            (date != null && date != j.date) || (time != null && time != j.time) ->
                Notices.show(ctx, tag, "Lead time changed · ${j.bookingId}", "Open the lead to accept or deny.", j.id)
            else -> {
                val now = java.time.Instant.ofEpochMilli(System.currentTimeMillis() + graph.jobs(user).clockOffset())
                answers.put(leadAnswer(j, true, now))
                graph.kick()
                graph.pushed()                                     // an open app redraws
                Notices.show(ctx, tag, "Accepted · ${j.bookingId}", "You can check in when you arrive.", j.id)
            }
        }
    }
}

/** How long a new-lead notice waits for the lead's details (its Directions / Call buttons). */
const val LEAD_WAIT_MS = 3_000L

/**
 * The signed-in expert's lead [booking], for a new-lead notice's buttons: from the phone's store, or
 * fetched once if the push came before the lead (null for Ops, offline, or a lead that isn't theirs).
 * The fetch waits at most [LEAD_WAIT_MS] (owner, 2026-11-27): on weak signal the notice still shows, without buttons.
 */
suspend fun leadFor(graph: Graph, booking: String?, fresh: Boolean = false): `in`.carcid.vayu.core.sync.Job? {
    val user = graph.signedInId() ?: return null
    if (booking == null || graph.tokens.me()?.get("role") != "expert") return null
    fun find() = graph.jobs(user).jobs().firstOrNull { it.id == booking && it.assignedToMe }
    // [fresh]: a time change asks again, so the saved copy (the old time, accepted) won't do
    if (!fresh && find() != null) return find()
    // the download can't be cut off midway (a blocking call), so the notice stops *waiting* after
    // 3 s while the download finishes on its own (it fills My leads either way)
    val download = kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.IO).async { syncJobs(graph, user) }
    return try { kotlinx.coroutines.withTimeoutOrNull(LEAD_WAIT_MS) { download.await(); find() } } catch (_: ApiError) { null }
}

/** Fetch an expert's jobs in the background (after a push), then set their reminders. */
class SyncWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val graph = (applicationContext as VayuApp).graph
        val user = graph.signedInId() ?: return Result.success()
        if (graph.tokens.me()?.get("role") != "expert") return Result.success()
        return try {
            syncJobs(graph, user)
            Reminders.schedule(applicationContext, graph, user)
            Result.success()
        } catch (e: ApiError) {
            if (e.code == ApiError.NETWORK) Result.retry() else Result.success()
        }
    }

    companion object {
        fun enqueue(ctx: Context) = WorkManager.getInstance(ctx).enqueueUniqueWork("sync", ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequestBuilder<SyncWorker>().setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build())
    }
}

/** Send this phone's push token to the server, retried until it gets there (offline at sign-in, server down). */
class PushTokenWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val graph = (applicationContext as VayuApp).graph
        if (graph.signedInId() == null) return Result.success()
        // no token yet (Play services starting): a few more tries; none at all on phones without them
        val token = Notices.token() ?: return if (runAttemptCount < 5) Result.retry() else Result.success()
        return try {
            graph.api.pushToken(token); Result.success()
        } catch (e: ApiError) {
            if (`in`.carcid.vayu.core.draft.transient(e) && e.code != "DEVICE_REVOKED") Result.retry() else Result.success()
        }
    }

    companion object {
        fun enqueue(ctx: Context) = WorkManager.getInstance(ctx).enqueueUniqueWork("push-token", ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequestBuilder<PushTokenWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(androidx.work.BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS).build())
    }
}

/**
 * "In 1 hour: DEMO-8 at 11:00", 60 min before each job not started yet. An alarm that may fire in
 * deep sleep (a delayed WorkManager job waits for the phone's next maintenance window: F-8).
 */
object Reminders {
    private const val TAG = "remind"
    private const val PREFS = "vayu.reminders"

    internal fun pending(ctx: Context, jobId: String, extras: Intent.() -> Unit = {}): PendingIntent =
        PendingIntent.getBroadcast(ctx, 0, Intent(ctx, ReminderReceiver::class.java)
            .setData(android.net.Uri.parse("vayu-remind:$jobId")).apply(extras),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    /** Set from the saved jobs: every earlier reminder is replaced (moved, cancelled, reassigned jobs). */
    fun schedule(ctx: Context, graph: Graph, user: Int) {
        cancel(ctx)
        val am = ctx.getSystemService(android.app.AlarmManager::class.java)
        val jobs = graph.jobs(user).jobs()
        val answers = graph.answers(user)
        val skip = jobs.filter { `in`.carcid.vayu.ui.expert.needsAnswer(it, answers.of(it.id)) ||
            `in`.carcid.vayu.ui.expert.denyWaiting(answers.of(it.id)) }.map { it.id }.toSet()
        val set = reminders(jobs, Instant.now(), skip = skip).map { r ->
            am.setAndAllowWhileIdle(android.app.AlarmManager.RTC_WAKEUP, r.at.toEpochMilli(), pending(ctx, r.jobId) {
                putExtra("job", r.jobId); putExtra("user", user); putExtra("title", r.title); putExtra("body", r.body)
            })
            r.jobId
        }
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putStringSet("set", set.toSet()).apply()
    }

    fun cancel(ctx: Context) {
        WorkManager.getInstance(ctx).cancelAllWorkByTag(TAG)          // set by older builds
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val am = ctx.getSystemService(android.app.AlarmManager::class.java)
        prefs.getStringSet("set", emptySet()).orEmpty().forEach { am.cancel(pending(ctx, it)) }
        prefs.edit().clear().apply()
    }
}

/**
 * Signed out: nothing of that person's stays (F-077). Notices off the screen, reminders cancelled and
 * their rows (customer, address) pruned from WorkManager, stuck-photo marks forgotten.
 */
fun forgetLeftovers(ctx: Context) {
    androidx.core.app.NotificationManagerCompat.from(ctx).cancelAll()
    Reminders.cancel(ctx)
    WorkManager.getInstance(ctx).pruneWork()
    ctx.getSharedPreferences("vayu.stuck", Context.MODE_PRIVATE).edit().clear().apply()
}

class ReminderReceiver : android.content.BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val job = intent.getStringExtra("job") ?: return
        val graph = (context.applicationContext as VayuApp).graph
        val owner = intent.getIntExtra("user", -1)
        if (graph.signedInId() != owner) return                  // only the person it was set for
        val title = intent.getStringExtra("title").orEmpty(); val body = intent.getStringExtra("body").orEmpty()
        graph.localNotes(owner).add("reminder", title, body, job)
        graph.pushed()                                       // an open bell shows it at once
        Notices.show(context, "remind-$job", title, body, job, lead = graph.jobs(owner).jobs().firstOrNull { it.id == job })
    }
}

/** After each send attempt: tell the expert once per job when its photos have been stuck for 2 hours. */
fun alertStuck(ctx: Context, graph: Graph, user: Int) {
    val prefs = ctx.getSharedPreferences("vayu.stuck", Context.MODE_PRIVATE)
    val told = prefs.getStringSet("told", emptySet()).orEmpty()
    val now = stuck(graph.drafts(user).all(), Instant.now()) { p -> File(p).takeIf { it.exists() }?.let { Instant.ofEpochMilli(it.lastModified()) } }
    now.filter { it.first !in told }.forEach { (id, code) ->
        val title = "Photos not sending · $code"; val body = "Stuck for 2 hours. Open the app on Wi-Fi to send them."
        graph.localNotes(user).add("problem", title, body, id)
        graph.pushed()
        Notices.show(ctx, "stuck-$id", title, body, id, problem = true)
    }
    prefs.edit().putStringSet("told", now.map { it.first }.toSet()).apply()   // sent ones can be told about again later
}
