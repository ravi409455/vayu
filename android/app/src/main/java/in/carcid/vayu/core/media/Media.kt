package `in`.carcid.vayu.core.media

import androidx.compose.ui.graphics.asImageBitmap

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Typeface
import android.location.Location
import android.location.LocationManager
import android.media.ExifInterface
import android.net.Uri
import android.os.Build
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.Executors
import kotlin.coroutines.resume

/** The longest edge of a sent photo (plan: ~2048 px, ~500 KB). */
const val MAX_EDGE = 2048

/** A location fix as the answers store it: {lat, lng, accuracy}. Null without permission or signal. */
object Locator {
    private val executor = Executors.newSingleThreadExecutor()
    @Volatile var last: Location? = null
        private set

    fun allowed(ctx: Context) = ctx.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED ||
        ctx.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED

    /** The phone's own Location switch is on. */
    fun enabled(ctx: Context) = ctx.getSystemService(LocationManager::class.java)?.isLocationEnabled == true

    @SuppressLint("MissingPermission")
    suspend fun fix(ctx: Context, timeoutMs: Long = 10_000): Location? {
        if (!allowed(ctx)) return null
        val lm = ctx.getSystemService(LocationManager::class.java) ?: return null
        val provider = listOf(if (Build.VERSION.SDK_INT >= 31) LocationManager.FUSED_PROVIDER else LocationManager.GPS_PROVIDER,
            LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER).firstOrNull { lm.isProviderEnabled(it) } ?: return null
        val got = withTimeoutOrNull(timeoutMs) {
            suspendCancellableCoroutine<Location?> { cont ->
                lm.getCurrentLocation(provider, null, executor) { cont.resume(it) }
            }
        }
        return (got ?: lm.getLastKnownLocation(provider))?.also { last = it }
    }

    fun answer(l: Location): Map<String, Any?> = mapOf(
        "lat" to "%.6f".format(l.latitude).toDouble(), "lng" to "%.6f".format(l.longitude).toDouble(),
        "accuracy" to Math.round(l.accuracy).toDouble())

    fun stampLine(l: Location?): String = l?.let { "%.6f, %.6f".format(it.latitude, it.longitude) } ?: "GPS unavailable"
}

/**
 * A photo as it is sent: upright, at most [MAX_EDGE] px, JPEG around 500 KB, with the stamp
 * (booking, expert, time, place) burned into the bottom-left corner. [strip]: an upright shot keeps
 * only its middle 4:3 band, the part the camera shows bright and the report's 4:3 boxes print
 * (owner, 2026-11-27); a sideways shot already has that shape.
 */
fun stampPhoto(src: File, dest: File, lines: List<String>, strip: Boolean = false) {
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeFile(src.path, bounds)
    var sample = 1
    while (maxOf(bounds.outWidth, bounds.outHeight) / (sample * 2) >= MAX_EDGE) sample *= 2
    val raw = BitmapFactory.decodeFile(src.path, BitmapFactory.Options().apply { inSampleSize = sample })
        ?: error("Not a picture.")
    val turn = when (runCatching { ExifInterface(src.path).getAttributeInt(ExifInterface.TAG_ORIENTATION, 1) }.getOrDefault(1)) {
        ExifInterface.ORIENTATION_ROTATE_90 -> 90f; ExifInterface.ORIENTATION_ROTATE_180 -> 180f
        ExifInterface.ORIENTATION_ROTATE_270 -> 270f; else -> 0f
    }
    val sideOn = turn == 90f || turn == 270f
    val w = if (sideOn) raw.height else raw.width
    val h = if (sideOn) raw.width else raw.height
    val cut = strip && h > w
    // a strip keeps its full width (sharp in print), not shrunk by the height it loses
    val scale = minOf(1f, MAX_EDGE.toFloat() / (if (cut) w else maxOf(w, h)))
    val m = Matrix().apply { postScale(scale, scale); postRotate(turn) }
    val turned = Bitmap.createBitmap(raw, 0, 0, raw.width, raw.height, m, true)
    if (turned !== raw) raw.recycle()
    val band = if (cut) turned.width * 3 / 4 else turned.height
    val img = Bitmap.createBitmap(turned, 0, (turned.height - band) / 2, turned.width, band).copy(Bitmap.Config.ARGB_8888, true)
    if (img !== turned) turned.recycle()
    if (lines.isNotEmpty()) drawStamp(img, lines)
    for (quality in listOf(85, 75, 65)) {
        FileOutputStream(dest).use { img.compress(Bitmap.CompressFormat.JPEG, quality, it) }
        if (dest.length() <= 700_000) break
    }
    img.recycle()
}

/** A gallery photo: resized and turned upright like a camera shot, but never stamped (it isn't proof of this visit). */
/** False (and nothing written) when it can't be read: a damaged picture, or no room to write it. */
fun shrinkPhoto(src: File, dest: File): Boolean = runCatching { stampPhoto(src, dest, emptyList()) }
    .onFailure { dest.delete() }.isSuccess

const val UNREADABLE_PICTURE = "Couldn't open this picture. Pick another one."

private fun drawStamp(img: Bitmap, lines: List<String>) {
    val c = Canvas(img)
    val size = img.width / 38f
    val text = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; textSize = size; typeface = Typeface.MONOSPACE }
    val pad = size * 0.6f
    val width = lines.maxOf { text.measureText(it) } + pad * 2
    val height = lines.size * size * 1.3f + pad * 1.4f
    val bottom = img.height.toFloat()
    c.drawRect(0f, bottom - height, width, bottom, Paint().apply { color = Color.argb(140, 0, 0, 0) })
    lines.forEachIndexed { i, l -> c.drawText(l, pad, bottom - height + pad + size * (i + 1) * 1.2f, text) }
}

/** Copy something the person picked (gallery, files) into the app's own folder. */
fun copyIn(ctx: Context, uri: Uri, dest: File): String? = try {
    val type = ctx.contentResolver.getType(uri)
    ctx.contentResolver.openInputStream(uri)?.use { input -> FileOutputStream(dest).use { input.copyTo(it) } }?.let { type }
} catch (e: Exception) {
    // a full phone (or a file the gallery no longer lets us read): said, never a crash (Android review, 2026-12-11)
    dest.delete()
    say(ctx, "Couldn't add this file. Your phone's storage may be full; free some space and try again.")
    null
}

/** A short message on screen, from any thread. */
fun say(ctx: Context, text: String) = android.os.Handler(android.os.Looper.getMainLooper()).post {
    android.widget.Toast.makeText(ctx, text, android.widget.Toast.LENGTH_LONG).show()
}

/** A small picture of the image at [path], decoded at about [size] px (whole-power-of-two sampling); for a
 *  video, a frame from it; null if it can't be read. */
fun thumb(path: String, size: Int): androidx.compose.ui.graphics.ImageBitmap? = runCatching {
    if (path.endsWith(".mp4")) return@runCatching android.media.ThumbnailUtils
        .createVideoThumbnail(java.io.File(path), android.util.Size(size, size), null).asImageBitmap()
    val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeFile(path, o)
    var s = 1
    while (o.outWidth / (s * 2) >= size && o.outHeight / (s * 2) >= size) s *= 2
    BitmapFactory.decodeFile(path, BitmapFactory.Options().apply { inSampleSize = s })?.asImageBitmap()
}.getOrNull()
