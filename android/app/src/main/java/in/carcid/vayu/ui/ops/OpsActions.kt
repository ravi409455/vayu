package `in`.carcid.vayu.ui.ops

import `in`.carcid.vayu.core.api.ApiError
import `in`.carcid.vayu.core.ops.OpsData
import `in`.carcid.vayu.core.rules.FormRules
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject

/**
 * Ops' changes (assign, reschedule, save answers, regenerate…), run in OpsModel's scope instead of
 * the screen's (F-018): leaving the screen mid-send no longer cancels the change. On success it says
 * [done] (if any), reloads the screens and calls ok with the reply; a refusal goes to refused
 * (by default the server's words).
 */
class OpsActions(private val data: OpsData, private val scope: CoroutineScope,
                 private val refresh: () -> Unit, private val say: (String) -> Unit) {
    /** Changes on their way, by "METHOD path": a second tap while one is sent never sends it twice (N-7). */
    private val sending = java.util.concurrent.ConcurrentHashMap<String, Job>()

    fun send(method: String, path: String, body: JsonObject? = null, done: String? = null,
             refused: (ApiError) -> Unit = { say(it.message) }, ok: (JsonElement) -> Unit = {}): Job {
        val key = "$method $path"
        sending[key]?.takeIf { it.isActive }?.let { return it }
        val job = scope.launch(start = kotlinx.coroutines.CoroutineStart.LAZY) {
            try {
                val r = data.act(method, path, body)
                done?.let(say); refresh(); ok(r)
            } catch (e: ApiError) { refused(e) }
        }
        sending[key] = job
        job.invokeOnCompletion { sending.remove(key, job) }
        job.start()
        return job
    }

    /** Uploads whose answer was given up: gone from the server too. */
    fun takeBack(media: List<*>) = media.forEach { id -> scope.launch { try { data.act("DELETE", "media/$id") } catch (e: ApiError) { } } }

    /** Save as you go on one screen (AutoSave), in this scope so leaving the screen still sends:
     *  PATCH [path] with [body] (the changes and the row version); reloads the screens after each save. */
    fun autoSave(rowVersion: Int, path: String, body: (Map<String, Any?>, Int) -> JsonObject,
                 /** the reply's answers by the same keys as the changes, when it holds them */
                 kept: (JsonObject) -> Set<String>? = { null },
                 dropped: (Map<String, Any?>) -> Unit = {},
                 refusal: (ApiError, Set<String>) -> Refusal = { e, _ -> Refusal(e.message) }) =
        AutoSave(scope, rowVersion, patch(path, body, kept), refusal, say, dropped)

    /** Saved when Save is tapped (SaveOnTap), the same PATCH; a save on its way finishes in this scope. */
    fun saveOnTap(rowVersion: Int, path: String, body: (Map<String, Any?>, Int) -> JsonObject,
                  kept: (JsonObject) -> Set<String>? = { null },
                  dropped: (Map<String, Any?>) -> Unit = {},
                  refusal: (ApiError, Set<String>) -> Refusal = { e, _ -> Refusal(e.message) }) =
        SaveOnTap(scope, rowVersion, patch(path, body, kept), refusal, say, dropped)

    /** Changes not saved, kept by screen while it is away (a photo, a link, the screen made again):
     *  taken back by the screen when it opens again; gone with the app. */
    val waiting = mutableMapOf<String, Kept>()

    private fun patch(path: String, body: (Map<String, Any?>, Int) -> JsonObject,
                      kept: (JsonObject) -> Set<String>?): suspend (Map<String, Any?>, Int) -> Sent = { changes, rv ->
        val r = data.act("PATCH", path, body(changes, rv)) as? JsonObject
        refresh()
        val there = r?.let(kept)
        Sent(r?.int("row_version") ?: rv,
            if (there == null) emptySet() else changes.filterValues { !FormRules.isEmpty(it) }.keys - there)
    }
}
