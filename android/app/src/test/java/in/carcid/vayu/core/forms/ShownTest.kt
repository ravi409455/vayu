package `in`.carcid.vayu.core.forms

import org.junit.Assert.assertEquals
import org.junit.Test

/** Show answer on the phone reads the live draft: the inspection's own parts, or the booking. */
class ShownTest {
    private fun field(key: String, type: String, config: Map<String, Any?> = emptyMap(), level: String = "edit") =
        Field(key, key, type, "", false, null, null, true, level, config)

    private val km = field("km", "number")
    private val secret = field("secret", "short_text", level = "hidden")
    private fun tree(vararg fs: Field) = FormTree(1, listOf(Page(1, "P", true, false, null,
        listOf(Section(1, "S", true, null, fs.toList())))), emptyList())
    private val filled = Filled(mapOf("inspection" to tree(km, secret), "start" to tree(field("selfie", "photo"))),
        mapOf("inspection" to mapOf("km" to 12400.0, "secret" to "x"), "start" to mapOf("selfie" to listOf("f1"))),
        mapOf("city" to "delhi"), "2026-12-02")
    private fun show(source: String?) = field("seen", "show_answer", if (source == null) emptyMap() else mapOf("source" to source))

    @Test fun itReadsTheDraftAsItIsNow() {
        assertEquals(Shown(km, 12400.0), filled.shown(show("inspection.km")))
        assertEquals(listOf("f1"), filled.shown(show("start.selfie")).value)
    }

    @Test fun aBookingAnswerShowsWithoutItsForm() {
        assertEquals(Shown(null, "delhi", fromBooking = true), filled.shown(show("booking.city")))
    }

    @Test fun hiddenMissingOrUnsetSourcesShowNothing() {
        assertEquals(Shown(null, null), filled.shown(show("inspection.secret")))      // hidden from this person
        assertEquals(Shown(null, null), filled.shown(show("end.amount")))             // no wrap-up form here
        assertEquals(Shown(null, null), filled.shown(show(null)))
    }
}
