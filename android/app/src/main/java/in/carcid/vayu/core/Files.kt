package `in`.carcid.vayu.core

import java.io.File
import java.io.FileOutputStream

/** Write [bytes] so a crash or power cut leaves either the old file or the new one, never half. */
fun writeAtomically(file: File, bytes: ByteArray) {
    file.parentFile?.mkdirs()
    // a temp file of its own: two saves of the same file at once must not share one
    val tmp = File(file.path + "." + java.util.UUID.randomUUID() + ".tmp")
    FileOutputStream(tmp).use { it.write(bytes); it.fd.sync() }
    check(tmp.renameTo(file)) { "Could not save ${file.name}." }
}

/**
 * The file's SHA-256, hex (the server checks every upload against it). Reads the whole file: never on the screen's thread.
 * The file is forced to disk first: a hash of bytes still in memory outlives a crash that loses them, and the
 * server then refuses the file forever (sanity test F-3, 2026-12-11).
 */
fun sha256(file: File): String {
    val md = java.security.MessageDigest.getInstance("SHA-256")
    file.inputStream().use { input ->
        input.fd.sync()
        val buf = ByteArray(1 shl 16)
        while (true) { val n = input.read(buf); if (n < 0) break; md.update(buf, 0, n) }
    }
    return md.digest().joinToString("") { "%02x".format(it) }
}
