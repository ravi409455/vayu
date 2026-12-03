package `in`.carcid.vayu.core.forms

import org.junit.Assert.assertEquals
import org.junit.Test

/** Defaults on the phone: a question nobody has answered takes its default (any form). */
class DefaultsTest {
    private fun field(key: String, type: String, ast: Any?, level: String = "edit") =
        Field(key, key, type, "", false, null, null, true, level, mapOf("default" to "…", "default_ast" to ast))

    private val plus10 = mapOf("op" to "+", "args" to listOf(mapOf("ref" to "booking.km"), mapOf("num" to 10.0)))
    private fun tree(vararg fs: Field) = FormTree(1, listOf(Page(1, "P", true, false, null,
        listOf(Section(1, "S", true, null, fs.toList())))), emptyList())
    private val form = tree(field("km", "number", plus10), field("ok", "yes_no", mapOf("bool" to true)),
        field("pick", "multi_choice", mapOf("text" to "a")), field("note", "short_text", mapOf("num" to 5.0)),
        field("wrong", "number", mapOf("text" to "x")), field("seen", "short_text", mapOf("text" to "x"), level = "view"))

    private fun defaults(answers: Map<String, Any?>, booking: Map<String, Any?> = mapOf("km" to 5L)) =
        Filled(mapOf("inspection" to form), mapOf("inspection" to answers), booking, "2026-12-03").defaults("inspection")

    @Test fun eachIsWorkedOutAndFitToItsQuestion() {
        assertEquals(mapOf("km" to 15.0, "ok" to true, "pick" to listOf("a"), "note" to "5"), defaults(emptyMap()))
    }

    @Test fun anAnswerIsNeverReplacedNorOneSomeoneCleared() {
        val got = defaults(mapOf("km" to 3.0, "ok" to null))
        assertEquals(false, "km" in got)
        assertEquals(false, "ok" in got)
    }

    @Test fun itWaitsWhileAnAnswerItReadsIsEmpty() {
        assertEquals(false, "km" in defaults(emptyMap(), booking = emptyMap()))
    }

    @Test fun aPersonDefaultIsTheirId() {
        val f = Filled(mapOf("review" to tree(field("who", "user_picker", mapOf("num" to 7.0)),
            field("whom", "user_picker", mapOf("text" to "7")))), emptyMap(), emptyMap(), "2026-12-03")
        assertEquals(mapOf("who" to 7L), f.defaults("review"))
    }

    @Test fun theBookingFormReadsItsOwnAnswers() {
        val f = Filled(mapOf("booking" to tree(field("ok", "yes_no", mapOf("bool" to true)))), emptyMap(), mapOf("ok" to false), "2026-12-03")
        assertEquals(emptyMap<String, Any?>(), f.defaults("booking"))
    }
}
