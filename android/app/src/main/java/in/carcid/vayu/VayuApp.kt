package `in`.carcid.vayu

import `in`.carcid.vayu.core.draft.Draft
import android.app.Application
import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import `in`.carcid.vayu.core.api.Api
import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.core.auth.PrefsTokenStore
import `in`.carcid.vayu.core.auth.TokenStore
import `in`.carcid.vayu.core.draft.DraftStore
import `in`.carcid.vayu.core.draft.Outbox
import `in`.carcid.vayu.core.sync.JobStore
import java.io.File
import java.time.LocalDate
import java.util.concurrent.TimeUnit

/** What the screens and the background sender share: one sign-in, one API, each person's files. */
class Graph(val api: Api, val tokens: TokenStore, private val root: File,
            /** Ask for the outbox to run (WorkManager in the app, directly in tests). */
            val kick: () -> Unit,
            /** Where downloaded photos, reports and spreadsheets are kept for viewing. */
            private val cache: File? = null,
            /** An expert's jobs were saved fresh: set their reminders (WorkManager in the app). */
            val onJobs: (Int) -> Unit = {},
            /** Signed out: take this person's notices off the phone and drop their reminders. */
            val clearNotices: () -> Unit = {},
            /** Writes drafts to storage (a thread of its own in the app; at once in tests). */
            private val writer: java.util.concurrent.Executor = java.util.concurrent.Executor { it.run() },
            /** A draft file that can't be read (a crash report in the app). */
            private val onDamaged: (File, Throwable) -> Unit = { _, _ -> },
            /** Send this phone's push token (WorkManager in the app, so it is retried). */
            val sendPushToken: () -> Unit = {},
            /** Expert files' copies outside the app (docs/plan-media-backup.md); null: none (tests). */
            val backup: `in`.carcid.vayu.core.backup.BackupCopies? = null,
            /** Wake the outbox when each progress copy of a checked-in lead is due (WorkManager in the app). */
            private val progressTimers: (bookingId: String, startedAt: String) -> Unit = { _, _ -> }) {
    /** One person's own phone notices (reminders, photos not sending), shown in their bell. */
    fun localNotes(userId: Int) = `in`.carcid.vayu.core.alerts.LocalNotes(File(root, "notes-$userId.json"))

    /** A push arrived; the open app listens and refreshes at once. */
    val pushes = kotlinx.coroutines.flow.MutableSharedFlow<Unit>(extraBufferCapacity = 1)

    /** Tell the open app about a push; false when no screen is listening (the app is closed). */
    fun pushed(): Boolean = pushes.subscriptionCount.value > 0 && pushes.tryEmit(Unit)

    private val jobStores = HashMap<Int, JobStore>()
    private val draftStores = HashMap<Int, DraftStore>()

    @Synchronized fun jobs(userId: Int) = jobStores.getOrPut(userId) { JobStore(File(root, "jobs-$userId.json")) }
    @Synchronized fun drafts(userId: Int) = draftStores.getOrPut(userId) { DraftStore(File(root, "drafts-$userId"), writer, onDamaged) }
    private val answerStores = HashMap<Int, `in`.carcid.vayu.core.draft.AnswerStore>()
    /** The expert's Accepts and Denies waiting for signal (docs/plan-booking-acknowledgement.md). */
    @Synchronized fun answers(userId: Int) = answerStores.getOrPut(userId) { `in`.carcid.vayu.core.draft.AnswerStore(File(root, "answers-$userId.json")) }
    /** Where a deny's voice note is recorded before it is sent (deleted once sent). */
    fun voiceDir(): File = File(root, "voice").apply { mkdirs() }

    /** Form versions this person's drafts are pinned to (their forms must stay on the phone). */
    fun pinned(userId: Int): Set<Int> = drafts(userId).all().flatMap { it.versions.values.filterNotNull() }.toSet()

    /** At app start: files no draft refers to (shots never confirmed, leftovers), for every person on this phone. */
    fun sweep() {
        people().forEach { drafts(it).sweep() }
        cleanBackups()
    }

    /** Everyone with drafts on this phone (the signed-in person and anyone signed out with unsent work). */
    private fun people(): List<Int> = root.listFiles { f -> f.isDirectory && f.name.startsWith("drafts-") }.orEmpty()
        .mapNotNull { it.name.removePrefix("drafts-").toIntOrNull() }

    /**
     * The backup copies' clean-up, from what every draft on this phone says of each file: the server
     * has it (verified), will never take it (refused, the lead closed, or Ops finished it without the
     * missing files, F-9), or still needs it.
     */
    fun cleanBackups() {
        val backup = backup ?: return
        val states = HashMap<String, `in`.carcid.vayu.core.backup.BackupCopies.State>()
        var sure = true
        for (id in people()) {
            val store = drafts(id)
            if (store.unreadable().isNotEmpty()) sure = false
            val finished = runCatching { jobs(id).jobs() }.getOrDefault(emptyList()).filter { it.stage == "completed" }.map { it.id }.toSet()
            for (d in store.all()) {
                val closed = d.problemCode == `in`.carcid.vayu.core.draft.JOB_CLOSED || (d.submitSent && d.bookingId in finished)
                for (f in d.files) states[f.id] = when {
                    f.verified -> `in`.carcid.vayu.core.backup.BackupCopies.State.DONE
                    f.refused || closed -> `in`.carcid.vayu.core.backup.BackupCopies.State.NEVER
                    else -> `in`.carcid.vayu.core.backup.BackupCopies.State.WAITING
                }
            }
        }
        backup.clean(states, sure)
    }

    /** Ops' saved copies of what they last loaded (read-only offline). */
    fun ops(userId: Int) = `in`.carcid.vayu.core.ops.OpsData(api, File(root, "ops-$userId"))

    /**
     * Signed out (here, on another phone or by an Admin): nothing that person opened stays on the
     * phone, neither Ops' saved copies nor downloaded photos, reports and spreadsheets.
     */
    fun forgetCopies(userId: Int) {
        clearNotices()                     // the next person on this phone never sees them
        root.listFiles()?.filter { it.name.startsWith("notes-") }?.forEach { it.delete() }
        ops(userId).clear()
        clearDownloads()
    }

    private fun clearDownloads() {
        cache?.listFiles()?.filter { it.name.startsWith("media-") || it.name in setOf("reports", "entry-files") || it.name.endsWith(".up") }
            ?.forEach { it.deleteRecursively() }
    }

    /**
     * At sign-in: what an earlier person left when their session ended by itself (or the app was
     * killed mid sign-out) goes, unless they still have work to send (N-8): their saved Ops copies
     * and downloads always, their lead list and sent drafts when nothing of theirs is unsent.
     */
    @Synchronized fun forgetOthers(userId: Int) {
        val others = root.listFiles().orEmpty()
            .mapNotNull { Regex("^(?:jobs|ops|drafts|answers)-(\\d+)").find(it.name)?.groupValues?.get(1)?.toIntOrNull() }.toSet() - userId
        for (id in others) {
            File(root, "ops-$id").deleteRecursively()
            val store = drafts(id)
            if (store.all().none { it.unsent } && store.unreadable().isEmpty() && answers(id).unsent().isEmpty()) {
                forgetDrafts(id, all = false); forgetJobs(id); answers(id).clear()
            }
        }
        if (others.isNotEmpty()) clearDownloads()
    }

    /**
     * This person's drafts leave the phone (customer answers, stamped photos). [all]: everything (sign-out
     * already checked nothing is unsent); otherwise only fully sent ones (signed out by the server: the
     * rest stays for their next sign-in).
     */
    @Synchronized fun forgetDrafts(userId: Int, all: Boolean) {
        val store = drafts(userId)
        store.all().filter { all || !it.unsent }.forEach { store.discard(it.bookingId) }
        if (all) { draftStores.remove(userId); File(root, "drafts-$userId").deleteRecursively(); answers(userId).clear() }
    }

    /** A cleared store never writes again, so a later sign-in needs a fresh one. */
    @Synchronized fun forgetJobs(userId: Int) {
        val keep = pinned(userId)
        jobStores.remove(userId)?.clear(keep) ?: JobStore(File(root, "jobs-$userId.json")).clear(keep)
    }

    /** After a sync: a submit waiting while Ops had the lead goes now that they gave it back. */
    fun givenBack(userId: Int) {
        val held = jobs(userId).jobs().filter { it.takenOver }.map { it.id }.toSet()
        if (drafts(userId).all().any { it.problemCode == `in`.carcid.vayu.core.draft.TAKEN_OVER && it.bookingId !in held }) kick()
    }

    fun outbox(userId: Int): Outbox = Outbox(api, drafts(userId), BuildConfig.VERSION_CODE, progressTimers = progressTimers,
        answers = answers(userId), takenOver = { id -> jobs(userId).jobs().any { it.id == id && it.takenOver } }) { d ->
        jobs(userId).filled(d.bookingId, d.versions, d.answers, LocalDate.now().toString(), d.bookingAnswers, d.startedAt)
    }

    /**
     * Send what this person's drafts hold, then tell the server what is still on the phone (it
     * refuses a sign-in on another phone while work is here). False: try again later.
     */
    suspend fun send(userId: Int): Boolean {
        val done = outbox(userId).run()
        runCatching { cleanBackups() }                // files the server now has start their 2 days
        val (drafts, files) = drafts(userId).unsentCounts()
        try { api.heartbeat(drafts + answers(userId).unsent().size, files) } catch (e: ApiError) { if (e.code == "DEVICE_REVOKED") throw e }
        return done
    }

    /** Answers the downloaded leads now show (or whose lead is gone) leave the phone, and so do voice notes
     *  nobody's answer holds (a sheet the app was killed on); the last hour's may be in a sheet still. */
    fun pruneAnswers(userId: Int) {
        answers(userId).prune(jobs(userId).jobs().filter { it.assignedToMe }.associate { it.id to (it.answer to it.askedSince) })
        val held = root.listFiles().orEmpty().mapNotNull { Regex("^answers-(\\d+)\\.json$").find(it.name)?.groupValues?.get(1)?.toIntOrNull() }
            .flatMap { answers(it).all().mapNotNull { a -> a.voicePath } }.toSet()
        val hourAgo = System.currentTimeMillis() - 3_600_000
        voiceDir().listFiles().orEmpty().filter { it.path !in held && it.lastModified() < hourAgo }.forEach { it.delete() }
    }

    /** Finished work the server has in full, for jobs that are done or gone, leaves the phone. */
    fun prune(userId: Int, now: java.time.Instant = java.time.Instant.now()) {
        val jobs = jobs(userId).jobs().associateBy { it.id }
        pruneAnswers(userId)
        val drafts = drafts(userId)
        // a copy the server said it already had may differ from it: kept 7 days after the server said so
        // (work sent offline long after its submit gets its 7 days too), then tidied like the rest
        // (sign-out removes it at once)
        fun keptAWhile(d: Draft) = d.problemCode == `in`.carcid.vayu.core.draft.ALREADY_SUBMITTED &&
            (d.problemAt ?: d.submittedAt)?.let { runCatching { java.time.OffsetDateTime.parse(it).toInstant() }.getOrNull() }
                ?.let { java.time.Duration.between(it, now) < java.time.Duration.ofDays(7) } != false
        // Ops completed it (beta #19): nothing more to send; kept 7 days to view (a take-over alone is
        // not final: Ops may give it back, and the phone then sends it again)
        // (still this expert's lead: work taken over by another expert keeps its "Submit anyway")
        drafts.all().filter { d -> !d.submitSent && jobs[d.bookingId]?.assignedToMe == true &&
            `in`.carcid.vayu.ui.expert.completedByOps(jobs[d.bookingId]?.stage, d) }.forEach { d ->
            drafts.update(d.bookingId) { it.copy(submitSent = true, problemCode = `in`.carcid.vayu.core.draft.ALREADY_SUBMITTED, problemAt = now.toString()) }
        }
        drafts.all().filter { d -> d.submitSent && d.files.all { it.verified } && jobs[d.bookingId].let { it == null || it.stage == "completed" } &&
            !keptAWhile(d) }
            .forEach { drafts.discard(it.bookingId) }
    }

    fun signedInId(): Int? = tokens.me()?.get("id")?.toIntOrNull()?.takeIf { tokens.access() != null }
}

class VayuApp : Application() {
    override fun onCreate() {
        super.onCreate()
        // crash reports, tagged with this build; nothing about people or their jobs is sent.
        // Started beside the first screen, not before it (it would add ~35 ms to every start).
        if (BuildConfig.SENTRY_DSN.isNotBlank()) Thread { io.sentry.android.core.SentryAndroid.init(this) { o ->
            o.dsn = BuildConfig.SENTRY_DSN
            o.release = "vayu@${BuildConfig.VERSION_NAME}+${BuildConfig.VERSION_CODE}"
            // the same labels as the server and the web: production, staging (and debug)
            o.environment = if (BuildConfig.BUILD_TYPE == "release") "production" else BuildConfig.BUILD_TYPE
            privateCrashReports(o)
        }; android.util.Log.i("Vayu", "crash reports on: ${io.sentry.Sentry.isEnabled()}") }
            .apply { priority = Thread.MIN_PRIORITY }.start()
        // shots never confirmed before the app died, and other files no draft refers to
        Thread { runCatching { graph.sweep() } }.apply { priority = Thread.MIN_PRIORITY }.start()
        dropConnectionsOnNetworkChange()
        getSystemService(android.net.ConnectivityManager::class.java)?.let { cm ->
            ApiError.phoneOnline = { runCatching { cm.getNetworkCapabilities(cm.activeNetwork)
                ?.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true }.getOrDefault(false) }
        }
    }

    /** Wi-Fi → 4G (or back): connections made on the old network are dead, but the app only finds
     *  out after a ~10 s wait. Measured on a phone. Drop them, so the next call opens a new one. */
    private fun dropConnectionsOnNetworkChange() {
        val cm = getSystemService(android.net.ConnectivityManager::class.java) ?: return
        runCatching {
            cm.registerDefaultNetworkCallback(object : android.net.ConnectivityManager.NetworkCallback() {
                private var current: android.net.Network? = null
                override fun onAvailable(network: android.net.Network) {
                    if (current != null && current != network) graph.api.http.connectionPool.evictAll()
                    current = network
                }
            })
        }
    }

    val graph: Graph by lazy {
        val tokens = PrefsTokenStore(this, onPlain = { io.sentry.Sentry.captureException(it) })
        Graph(Api(BuildConfig.API_URL, tokens), tokens, filesDir, { OutboxWorker.enqueue(this) }, cacheDir,
            onJobs = { Reminders.schedule(this, graph, it) },
            clearNotices = { forgetLeftovers(this) },
            writer = java.util.concurrent.Executors.newSingleThreadExecutor(),
            // only that it happened and where in the code (beforeSend drops the text)
            onDamaged = { _, e -> io.sentry.Sentry.captureException(e) },
            sendPushToken = { PushTokenWorker.enqueue(this) },
            progressTimers = { id, at -> ProgressTimer.schedule(this, id, at) },
            backup = `in`.carcid.vayu.core.backup.BackupCopies(
                android.os.Environment.getExternalStoragePublicDirectory(android.os.Environment.DIRECTORY_DOCUMENTS).resolve("Vayu"),
                filesDir.resolve("backup-index.json"), System::currentTimeMillis, ::hasFileAccess))
    }
}

/** Wakes the outbox when a progress copy is due (1 h, 1.5 h, 2 h after check-in; beta #19). */
class ProgressTimer(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result { OutboxWorker.enqueue(applicationContext); return Result.success() }

    companion object {
        fun schedule(context: Context, bookingId: String, startedAt: String) {
            val start = runCatching { java.time.OffsetDateTime.parse(startedAt).toInstant() }.getOrNull() ?: return
            val wm = WorkManager.getInstance(context)
            `in`.carcid.vayu.core.draft.PROGRESS_MINUTES.forEach { m ->
                val wait = java.time.Duration.between(java.time.Instant.now(), start.plusSeconds(m * 60)).seconds.coerceAtLeast(0)
                wm.enqueueUniqueWork("progress-$bookingId-$m", ExistingWorkPolicy.KEEP,
                    OneTimeWorkRequestBuilder<ProgressTimer>().setInitialDelay(wait, TimeUnit.SECONDS).build())
            }
        }
    }
}

/** Sends drafts and files whenever there is signal; WorkManager keeps it going across restarts. */
class OutboxWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val graph = (applicationContext as VayuApp).graph
        val user = graph.signedInId() ?: return Result.success()
        return try {
            val done = graph.send(user)
            alertStuck(applicationContext, graph, user)
            when {
                done -> Result.success()
                // the files are there and the server checks them in seconds: ask again soon, not after
                // the growing pause earlier failed sends built up (F-5: 16 minutes of "checking")
                graph.drafts(user).all().filter { it.unsent }.all { it.onlyChecking } &&
                    graph.answers(user).unsent().isEmpty() -> {
                    enqueue(applicationContext, delaySeconds = 20); Result.success()
                }
                else -> Result.retry()
            }
        } catch (e: kotlin.coroutines.cancellation.CancellationException) {
            throw e
        } catch (e: ApiError) {
            Result.success()                  // signed out by the server: the app takes it from here
        } catch (e: Exception) {
            Result.retry()                    // anything else: keep trying (backoff), never give up for good
        }
    }

    companion object {
        fun enqueue(context: Context, delaySeconds: Long = 0) {
            val work = OneTimeWorkRequestBuilder<OutboxWorker>()
                .setInitialDelay(delaySeconds, TimeUnit.SECONDS)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(androidx.work.BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build()
            val wm = WorkManager.getInstance(context)
            // a run in progress finishes, then this one follows; one only waiting (in backoff) is
            // replaced, so new work never waits hours behind it
            val running = runCatching { wm.getWorkInfosForUniqueWork("outbox").get() }.getOrNull().orEmpty()
                .any { it.state == androidx.work.WorkInfo.State.RUNNING }
            wm.enqueueUniqueWork("outbox", if (running) ExistingWorkPolicy.APPEND_OR_REPLACE else ExistingWorkPolicy.REPLACE, work)
        }
    }
}

/**
 * Crash reports say only what broke and where in the code: no error text (it can name a booking or a
 * customer), no extras, user, request, breadcrumbs, screenshots, view tree, logs or traces. Every
 * option is set here explicitly, so a new Sentry version's defaults can't turn one back on.
 */
fun privateCrashReports(o: io.sentry.android.core.SentryAndroidOptions) {
    o.isSendDefaultPii = false
    o.isEnableAutoSessionTracking = false
    o.isEnableUserInteractionBreadcrumbs = false
    o.isEnableNetworkEventBreadcrumbs = false
    o.isEnableActivityLifecycleTracingAutoFinish = false
    o.isAttachScreenshot = false
    o.isAttachViewHierarchy = false
    o.logs.isEnabled = false
    o.tracesSampleRate = null
    o.maxBreadcrumbs = 0
    o.beforeBreadcrumb = io.sentry.SentryOptions.BeforeBreadcrumbCallback { _, _ -> null }
    o.beforeSend = io.sentry.SentryOptions.BeforeSendCallback { e, _ -> scrubbed(e) }
}

/** The event with its text, request, user, breadcrumbs and extras removed. */
fun scrubbed(e: io.sentry.SentryEvent): io.sentry.SentryEvent {
    e.message = null; e.request = null; e.user = null; e.breadcrumbs = null
    e.extras?.keys?.toList()?.forEach { e.removeExtra(it) }
    e.exceptions?.forEach { it.value = null }
    return e
}

/** "All files access" is on: backup copies can be written outside the app (experts turn it on once). */
fun hasFileAccess(): Boolean = android.os.Environment.isExternalStorageManager()
