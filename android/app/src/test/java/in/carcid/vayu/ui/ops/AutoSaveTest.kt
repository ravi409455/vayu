package `in`.carcid.vayu.ui.ops

import `in`.carcid.vayu.core.api.ApiError
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Save as you go: changes go together a moment after the last one, one save at a time, each with the
 *  row version the one before got back; each says it was saved, or why not. */
@OptIn(ExperimentalCoroutinesApi::class)
class AutoSaveTest {
    private val sent = mutableListOf<Pair<Map<String, Any?>, Int>>()

    private fun TestScope.saver(refuse: Boolean = false) = AutoSave(backgroundScope, 4, { changes, rv ->
        sent += changes to rv
        if (refuse) throw ApiError("INVALID_ANSWERS", "Some answers are invalid.", 400)
        Sent(rv + 1)
    }, afterMs = 800, shownMs = 2500)

    @Test fun changesCloseTogetherGoAsOneSaveAndSaySaved() = runTest {
        val a = saver()
        a.change("tshirt", true); advanceTimeBy(500); a.change("km", 12)
        assertEquals(Saving.Waiting, a.state["tshirt"])
        assertEquals(12, a.value("km"))                        // the page shows the change meanwhile
        advanceTimeBy(801); runCurrent()
        assertEquals(listOf(mapOf("tshirt" to true, "km" to 12) to 4), sent)
        assertEquals(Saving.Saved, a.state["km"])
        a.change("km", 13); advanceTimeBy(801); runCurrent()
        assertEquals(5, sent.last().second)                     // the row version the save before got back
        advanceTimeBy(2600); runCurrent()
        assertNull(a.state["tshirt"])                           // "Saved" shows for a moment
    }

    @Test fun aRefusalSaysWhyAndTryAgainSendsItAgain() = runTest {
        val a = saver(refuse = true)
        a.change("km", -1); advanceTimeBy(801); runCurrent()
        assertEquals(Saving.Failed("Some answers are invalid."), a.state["km"])      // no per-question reason: may be retried
        assertEquals(-1, a.value("km"))                         // kept, not thrown away
        a.flush(); runCurrent()
        assertEquals(2, sent.size)
    }

    /** CI, 2026-12-03: Undo tapped while the next try was on its way did nothing. */
    @Test fun undoDuringASaveHappensWhenItEnds() = runTest {
        val gone = mutableListOf<Map<String, Any?>>()
        val a = AutoSave(backgroundScope, 4, { c, rv ->
            kotlinx.coroutines.delay(1000)
            if ("door" in c) throw ApiError("INVALID_ANSWERS", "No.", 400)
            Sent(rv + 1, lost = c.keys.filter { it == "photo" }.toSet())
        }, refusal = { e, _ -> Refusal(e.message, mapOf("door" to "Photo needed.")) }, dropped = { gone += it })
        a.change("door", "minor"); advanceTimeBy(1900); runCurrent()
        assertEquals(setOf("door"), a.held.keys)
        a.change("photo", listOf("id")); advanceTimeBy(900); runCurrent()
        a.undo()
        assertEquals("minor", a.value("door"))                  // still on its way
        advanceTimeBy(5000); runCurrent()
        assertEquals(false, a.has("door"))
        assertEquals(setOf("door", "photo"), gone.flatMap { it.keys }.toSet())      // the photo is taken back too
        assertEquals(false, a.busy)
    }

    @Test fun aDelayedUndoNeverDropsAnAnswerRefusedAfterTheTap() = runTest {
        val bad = mutableMapOf("door" to "Bad door.")
        val a = AutoSave(backgroundScope, 4, { c, rv ->
            kotlinx.coroutines.delay(1000)
            if (c.keys.any { it in bad }) throw ApiError("INVALID_ANSWERS", "No.", 400)
            Sent(rv + 1)
        }, refusal = { e, c -> Refusal(e.message, bad.filterKeys { it in c }) })
        a.change("door", "minor"); advanceTimeBy(1900); runCurrent()
        bad["km"] = "Bad km."
        a.change("km", -1); advanceTimeBy(900); runCurrent()
        a.undo(); advanceTimeBy(6000); runCurrent()
        assertEquals(false, a.has("door"))
        assertEquals(-1, a.value("km")); assertEquals("Bad km.", a.wrong("km"))
    }

    /** Its question went (the answer that asked for it was undone first): the server keeps nothing, so the photo is taken back. */
    @Test fun anAnswerTheServerDidNotKeepIsGivenUp() = runTest {
        val gone = mutableListOf<Map<String, Any?>>()
        val a = AutoSave(backgroundScope, 4, { c, rv -> Sent(rv + 1, lost = c.keys) }, dropped = { gone += it })
        a.change("photo", listOf("id")); advanceTimeBy(801); runCurrent()
        assertEquals(listOf(mapOf("photo" to listOf("id"))), gone)
    }

    @Test fun typingWaitsLongerThanATap() = runTest {
        val a = saver()
        a.change("note", "ab", typed = true); advanceTimeBy(1000); a.change("note", "abc", typed = true); advanceTimeBy(1400)
        assertEquals(0, sent.size)
        advanceTimeBy(101); runCurrent()
        assertEquals(listOf(mapOf("note" to "abc")), sent.map { it.first })
        a.change("note", "abcd", typed = true); a.change("ok", true); advanceTimeBy(801); runCurrent()
        assertEquals(mapOf("note" to "abcd", "ok" to true), sent.last().first)
    }

    @Test fun leavingSendsWhatIsLeftAtOnce() = runTest {
        val a = saver()
        a.change("km", 7); a.flush(); runCurrent()
        assertEquals(1, sent.size)
    }

    @Test fun aWrongAnswerIsNotOfferedAgainAsIs() = runTest {
        val a = AutoSave(backgroundScope, 4, { _, _ -> throw ApiError("INVALID_ANSWERS", "Some answers are invalid.", 400) },
            refusal = { e, _ -> Refusal(e.message, mapOf("km" to "Must be between 100 and 500.")) }, afterMs = 800)
        a.change("km", 900); advanceTimeBy(801); runCurrent()
        assertEquals(Saving.Failed("Must be between 100 and 500.", retry = false), a.state["km"])
    }

    @Test fun aSavedAnswerStaysShownUntilTheReloadHasIt() = runTest {
        val a = saver()
        a.change("km", 12); advanceTimeBy(801); runCurrent()
        assertEquals(12, a.value("km"))                         // saved, the reload not back yet: no flash of the old answer
        a.seen(4); assertEquals(12, a.value("km"))              // an older copy still loading
        a.seen(5); assertEquals(false, a.has("km"))             // the reload has it
    }

    /** A server with rules: km at most 500; a dent needs its remark, and the remark is only asked with a dent. */
    private fun TestScope.ruled(said: MutableList<String> = mutableListOf()) = AutoSave(backgroundScope, 1, { c, rv ->
        sent += c to rv
        if ((c["km"] as? Int ?: 0) > 500) throw ApiError("INVALID_ANSWERS", "km", 400)
        if (c["door"] == "dent" && "remark" !in c) throw ApiError("INVALID_ANSWERS", "remark", 400)
        Sent(rv + 1, if ("remark" in c && c["door"] != "dent") setOf("remark") else emptySet())
    }, { e, _ -> Refusal("Some answers are invalid.", mapOf(e.message to "Check this.")) }, { said += it }, afterMs = 800)

    private fun TestScope.pause() { advanceTimeBy(801); runCurrent() }

    @Test fun aWrongAnswerDoesNotHoldUpTheOthers() = runTest {
        val a = ruled()
        a.change("km", 900); pause()
        assertEquals("Check this.", a.wrong("km"))
        a.change("note", "ok"); pause()
        assertEquals(Saving.Saved, a.state["note"])             // saved without it
        assertEquals(900, a.value("km"))                        // still shown, with why
        a.change("km", 400); pause()
        assertEquals(mapOf("km" to 400), sent.last().first)
        assertEquals(emptyMap<String, Any?>(), a.unsent)
        assertNull(a.wrong("km"))
    }

    @Test fun anAnswerAndTheFollowUpItNeedsGoTogether() = runTest {
        val a = ruled(); a.labelOf = { if (it == "remark") "Remark" else it }
        a.change("door", "dent"); pause()
        assertEquals("Remark: Check this.", a.wrong("door"))    // names the question that is needed
        assertEquals(mapOf("door" to "dent"), a.held)           // the page opens it
        a.change("remark", "small"); pause()
        assertEquals(mapOf("door" to "dent", "remark" to "small"), sent.last().first)
        assertEquals(emptyMap<String, Any?>(), a.held)
        assertEquals(false, a.busy)
    }

    @Test fun aFollowUpOfAHeldAnswerIsNotLost() = runTest {
        val a = ruled()
        a.change("door", "dent"); pause()
        a.change("remark", "small"); a.change("km", 900); pause()
        assertEquals(setOf("km"), a.held.keys)                  // door and remark are right together
        assertEquals(Saving.Saved, a.state["remark"])
    }

    @Test fun whenItCannotBeToldWhichOneEachIsTriedAlone() = runTest {
        val a = ruled()
        a.change("door", "dent"); a.change("note", "ok"); pause()
        assertEquals(Saving.Saved, a.state["note"])
        assertEquals(setOf("door"), a.held.keys)
    }

    @Test fun whatTheServerDidNotKeepWaitsWithTheHeldAnswer() = runTest {
        val a = AutoSave(backgroundScope, 1, { c, rv ->
            if ("door" in c) throw ApiError("INVALID_ANSWERS", "door", 400)
            Sent(rv + 1, c.keys.filter { it == "remark" }.toSet())
        }, { e, _ -> Refusal("x", mapOf(e.message to "Check this.")) }, afterMs = 800)
        a.change("door", "dent"); a.change("remark", "small"); pause()
        assertEquals("small", a.value("remark"))
        assertEquals(setOf("door", "remark"), a.held.keys)
        a.undo()
        assertEquals(false, a.has("remark") || a.has("door"))   // the saved answers show again
    }

    @Test fun aNewerAnswerGivenWhileOneIsRefusedIsStillSent() = runTest {
        val gate = kotlinx.coroutines.CompletableDeferred<Unit>()
        val a = AutoSave(backgroundScope, 1, { c, rv ->
            sent += c to rv
            if (c["km"] == 900) { gate.await(); throw ApiError("INVALID_ANSWERS", "km", 400) }
            Sent(rv + 1)
        }, { e, _ -> Refusal("x", mapOf(e.message to "Check this.")) }, afterMs = 800)
        a.change("km", 900); pause()
        a.change("km", 300); gate.complete(Unit); pause()
        assertEquals(mapOf("km" to 300), sent.last().first)
        assertEquals(false, a.busy)
    }

    @Test fun leavingWithARefusedAnswerSaysWhichWasNotSaved() = runTest {
        val said = mutableListOf<String>()
        val a = ruled(said); a.labelOf = { "Distance" }
        a.change("km", 900); a.leave(); runCurrent()
        assertEquals(listOf("Not saved: Distance"), said)
    }
}
