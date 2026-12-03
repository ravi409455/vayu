package `in`.carcid.vayu.core.update

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import java.io.File
import java.util.zip.ZipFile

/**
 * Hand the checked APK to Android's installer (first time: allow installs from Vayu in Settings).
 * The APK carries the profile of its own code (android/add-install-profile.sh): given to Android with
 * it, the new app is compiled while it installs. Otherwise a phone runs it uncompiled, so more than
 * half as slow, until a night on the charger (measured 2026-12-03). Without one, or if Android will
 * not take it this way, the plain installer opens as before.
 */
object Install {
    const val ACTION = "in.carcid.vayu.INSTALL_STATUS"
    const val APK = "apk"

    fun start(ctx: Context, apk: File) {
        if (!ctx.packageManager.canRequestPackageInstalls()) {
            ctx.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${ctx.packageName}"))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return
        }
        val profile = profile(apk, Build.VERSION.SDK_INT)
        if (profile == null || runCatching { withProfile(ctx, apk, profile) }.isFailure) plain(ctx, apk)
    }

    /** The profile in [apk] for this Android version (its format changed in Android 12), or null. */
    fun profile(apk: File, sdk: Int): ByteArray? = runCatching {
        ZipFile(apk).use { z -> z.getEntry("assets/install/${if (sdk >= 31) 31 else 28}.dm")?.let { z.getInputStream(it).readBytes() } }
    }.getOrNull()

    fun plain(ctx: Context, apk: File) {
        val uri = FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", apk)
        ctx.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    private fun withProfile(ctx: Context, apk: File, profile: ByteArray) {
        val installer = ctx.packageManager.packageInstaller
        installer.mySessions.forEach { runCatching { installer.abandonSession(it.sessionId) } }     // one left behind before
        val id = installer.createSession(PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
            .apply { setAppPackageName(ctx.packageName) })
        try {
            installer.openSession(id).use { s ->
                fun put(name: String, size: Long, from: java.io.InputStream) = from.use { i ->
                    s.openWrite(name, 0, size).use { o -> i.copyTo(o); s.fsync(o) } }
                put("base.apk", apk.length(), apk.inputStream())
                put("base.dm", profile.size.toLong(), profile.inputStream())
                s.commit(PendingIntent.getBroadcast(ctx, id, Intent(ctx, InstallReceiver::class.java).setAction(ACTION).putExtra(APK, apk.path),
                    PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)).intentSender)
            }
        } catch (e: Exception) {
            runCatching { installer.abandonSession(id) }
            throw e
        }
    }
}

/** What Android says about the install: it asks the person first, or it could not be done this way. */
class InstallReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val ask = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT) ?: return
                ctx.startActivity(ask.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
            // done (the new app is started by Android or the person), or the person said no
            PackageInstaller.STATUS_SUCCESS, PackageInstaller.STATUS_FAILURE_ABORTED -> {}
            else -> intent.getStringExtra(Install.APK)?.let(::File)?.takeIf { it.exists() }?.let { Install.plain(ctx, it) }
        }
    }
}
