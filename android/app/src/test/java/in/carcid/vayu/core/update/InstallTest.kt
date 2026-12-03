package `in`.carcid.vayu.core.update

import android.app.Application
import android.content.Intent
import android.content.pm.PackageInstaller
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/** The update goes to Android with its install profile, and the plain way when that can't be done. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], application = Application::class)
class InstallTest {
    private val ctx = ApplicationProvider.getApplicationContext<Application>()
    private fun apk(vararg parts: String) = File(ctx.cacheDir.apply { mkdirs() }, "update/vayu-5.apk").apply {
        parentFile!!.mkdirs()
        ZipOutputStream(outputStream()).use { z -> (parts.toList() + "classes.dex").forEach { z.putNextEntry(ZipEntry(it)); z.write(it.toByteArray()); z.closeEntry() } }
    }
    private val both = arrayOf("assets/install/28.dm", "assets/install/31.dm")
    private fun status(code: Int, apk: File) = InstallReceiver().onReceive(ctx, Intent(Install.ACTION).putExtra(PackageInstaller.EXTRA_STATUS, code)
        .putExtra(Install.APK, apk.path).putExtra(Intent.EXTRA_INTENT, Intent("ask.person")))
    private fun next(): String? = shadowOf(ctx).nextStartedActivity?.action

    @Test fun theProfileIsTheOneForThisAndroid() {
        assertArrayEquals(both[1].toByteArray(), Install.profile(apk(*both), 33))
        assertArrayEquals(both[0].toByteArray(), Install.profile(apk(*both), 30))
        assertNull(Install.profile(apk(), 33))
        assertNull(Install.profile(File(ctx.cacheDir, "none.apk"), 33))
    }

    @Test fun withAProfileTheApkGoesInASessionNotThroughTheViewer() {
        shadowOf(ctx.packageManager).setCanRequestPackageInstalls(true)
        Install.start(ctx, apk(*both))
        assertEquals(1, ctx.packageManager.packageInstaller.mySessions.size)
        assertNull(next())
    }

    @Test fun anApkWithoutAProfileOpensThePlainInstaller() {
        shadowOf(ctx.packageManager).setCanRequestPackageInstalls(true)
        runCatching { Install.start(ctx, apk()) }
        assertEquals(0, ctx.packageManager.packageInstaller.mySessions.size)
    }

    @Test fun withoutLeaveToInstallItAsksForThatFirst() {
        shadowOf(ctx.packageManager).setCanRequestPackageInstalls(false)
        Install.start(ctx, apk(*both))
        assertEquals(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, next())
    }

    @Test fun androidsQuestionIsShownAndANoIsLeftAtThat() {
        val a = apk(*both)
        status(PackageInstaller.STATUS_PENDING_USER_ACTION, a); assertEquals("ask.person", next())
        status(PackageInstaller.STATUS_FAILURE_ABORTED, a); assertNull(next())
        status(PackageInstaller.STATUS_SUCCESS, a); assertNull(next())
    }
}
