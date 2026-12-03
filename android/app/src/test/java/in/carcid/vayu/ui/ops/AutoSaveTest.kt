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
        rv + 1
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
        assertEquals("Some answers are invalid.", a.problem)
        assertEquals(Saving.Failed("Some answers are invalid."), a.state["km"])      // no per-question reason: may be retried
        assertEquals(-1, a.value("km"))                         // kept, not thrown away
        a.flush(); runCurrent()
        assertEquals(2, sent.size)
    }

    @Test fun leavingSendsWhatIsLeftAtOnce() = runTest {
        val a = saver()
        a.change("km", 7); a.flush(); runCurrent()
        assertEquals(1, sent.size)
    }

    @Test fun aWrongAnswerIsNotOfferedAgainAsIs() = runTest {
        val a = AutoSave(backgroundScope, 4, { _, _ -> throw ApiError("INVALID_ANSWERS", "Some answers are invalid.", 400) },
            refusal = { it.message to mapOf("km" to "Must be between 100 and 500.") }, afterMs = 800)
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
}
