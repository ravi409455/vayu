package `in`.carcid.vayu.ui.expert

import `in`.carcid.vayu.core.forms.Option
import org.junit.Assert.assertEquals
import org.junit.Test

/** "Clears the other answers" (owner 2026-12-08): Battery's "OK" can't sit with "Damaged". */
class ClearsOthersTest {
    private val opts = listOf(Option("ok", "OK", false, null, alone = true),
        Option("damaged", "Damaged", true, "minor"), Option("leak", "Leaking", true, "major"))

    @Test fun okClearsTheRestAndAnotherClearsOk() {
        assertEquals(listOf("ok"), pickMulti(opts, listOf("damaged", "leak"), "ok"))
        assertEquals(listOf("damaged"), pickMulti(opts, listOf("ok"), "damaged"))
        assertEquals(listOf("damaged", "leak"), pickMulti(opts, listOf("damaged"), "leak"))
        assertEquals(emptyList<String>(), pickMulti(opts, listOf("ok"), "ok"))
        assertEquals(listOf("Corroded"), pickMulti(opts, listOf("ok"), "Corroded"))   // typed
    }

    @Test fun severalOnlyThisAnswersEachStandAlone() {
        val two = opts + Option("na", "Not Applicable", false, null, alone = true)
        assertEquals(listOf("na"), pickMulti(two, listOf("ok"), "na"))
        assertEquals(listOf("ok"), pickMulti(two, listOf("na"), "ok"))
    }
}
