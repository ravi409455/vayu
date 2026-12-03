package `in`.carcid.vayu.core.forms

import org.junit.Assert.assertEquals
import org.junit.Test

/** Defaults on the phone: a question nobody has answered starts with its default (any form). */
class DefaultsTest {
    private fun field(key: String, type: String, default: Any?, level: String = "edit") =
        Field(key, key, type, "", false, null, null, true, level, mapOf("default" to default))

    private fun tree(vararg fs: Field) = FormTree(1, listOf(Page(1, "P", true, false, null,
        listOf(Section(1, "S", true, null, fs.toList())))), emptyList())
    private val form = tree(field("km", "number", 200L), field("ok", "yes_no", true),
        field("pick", "multi_choice", listOf("a", "b")), field("note", "short_text", "Fine"),
        field("who", "user_picker", 7.0), field("seen", "short_text", "x", level = "view"))

    private fun defaults(answers: Map<String, Any?>) =
        Filled(mapOf("inspection" to form), mapOf("inspection" to answers), emptyMap(), "2026-12-03").defaults("inspection")

    @Test fun eachStartsWithItsDefaultAsThisAppKeepsThatAnswer() {
        assertEquals(mapOf("km" to 200.0, "ok" to true, "pick" to listOf("a", "b"), "note" to "Fine", "who" to 7L),
            defaults(emptyMap()))
    }

    @Test fun anAnswerIsNeverReplacedNorOneSomeoneCleared() {
        val got = defaults(mapOf("km" to 3.0, "ok" to null))
        assertEquals(false, "km" in got)
        assertEquals(false, "ok" in got)
    }

    @Test fun theBookingFormReadsItsOwnAnswers() {
        val f = Filled(mapOf("booking" to tree(field("ok", "yes_no", true))), emptyMap(), mapOf("ok" to false), "2026-12-03")
        assertEquals(emptyMap<String, Any?>(), f.defaults("booking"))
    }
}
