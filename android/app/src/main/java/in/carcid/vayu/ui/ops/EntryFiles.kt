package `in`.carcid.vayu.ui.ops

import `in`.carcid.vayu.core.draft.LocalFile
import `in`.carcid.vayu.core.forms.Field
import `in`.carcid.vayu.core.rules.FormRules

/*
 * Photos, videos, files and signatures on an entry from the Ops phone (online only, like the rest
 * of Forms): taken or picked, sent at once to the saved entry, and kept in its answer by the
 * server's id. While a file is on its way the answer holds "local:<id>"; such ids never reach the
 * server or the copy kept on the phone.
 */

internal const val LOCAL = "local:"

/** A screen opened from a file question. */
internal sealed interface EntryTool {
    data class Camera(val f: Field) : EntryTool
    data class Sign(val f: Field) : EntryTool
    data class Review(val f: Field, val file: LocalFile) : EntryTool
}

internal fun fileIds(v: Any?): List<String> = when (v) {
    is String -> listOf(v)
    is List<*> -> v.filterIsInstance<String>()
    else -> emptyList()
}

/** The answer with [id] added: a signature holds one id (a new one takes the old one's place), the rest a list. */
internal fun withFile(f: Field, v: Any?, id: String): Any? = if (f.type == "signature") id else fileIds(v) + id

internal fun withoutFile(f: Field, v: Any?, id: String): Any? =
    if (f.type == "signature") v.takeIf { it != id } else fileIds(v).filter { it != id }.ifEmpty { null }

/** The file that was on its way ([from]) has arrived as [to]. */
internal fun swapFile(v: Any?, from: String, to: String): Any? = when (v) {
    from -> to
    is List<*> -> v.map { if (it == from) to else it }
    else -> v
}

/** What a save sends: the answers that have a value, and null for each one the entry had that is
 *  now empty ([had]: its saved answers' keys), since the server keeps any answer not sent. */
internal fun toSend(answers: Map<String, Any?>, had: Set<String>): Map<String, Any?> {
    val filled = answers.filterValues { !FormRules.isEmpty(it) }
    return filled + (had - filled.keys).associateWith { null }
}

/** The answers without files still on their way ([media]: the file questions' keys). */
internal fun arrivedOnly(answers: Map<String, Any?>, media: Set<String>): Map<String, Any?> =
    answers.mapValues { (k, v) ->
        if (k !in media) v
        else if (v is String) v.takeUnless { it.startsWith(LOCAL) }
        else fileIds(v).filterNot { it.startsWith(LOCAL) }.ifEmpty { null }
    }.filterValues { it != null }
