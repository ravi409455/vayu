package `in`.carcid.vayu.ui.ops

import `in`.carcid.vayu.core.forms.FormTree
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.LocalDate

class ReviewDataTest {
    private val review = ReviewData.parse(Json.parseToJsonElement("""{"open":true,"version":31,"answers":{"fee":5,"tip":1},
        "defaults":{"tshirt":true,"tip":0},"row_version":2,"last":{"by":"Ravi","at":"x"}}""").jsonObject)
    private val tree = FormTree.parse(Json.parseToJsonElement("""{"id":31,"checks":[],"pages":[{"id":1,"title":"R","visible":true,"gate":false,
        "sections":[{"id":1,"title":"S","visible":true,"fields":[
          {"key":"tshirt","label":"T","type":"yes_no","config":{},"visible":true,"level":"edit"},
          {"key":"tip","label":"Tip","type":"currency","config":{},"visible":true,"level":"edit"},
          {"key":"fee","label":"Fee","type":"calc","config":{"ast":{"num":1}},"visible":true,"level":"edit"}]}]}]}""").jsonObject)
    private fun f(key: String) = tree.fields.single { it.key == key }

    @Test fun parsesAndShowsAnswersOverSuggestions() {
        assertEquals(true, review.open)
        assertEquals(31, review.version)
        assertEquals(2, review.rowVersion)
        assertEquals(mapOf("tshirt" to true, "tip" to 1.0, "fee" to 5.0), review.values.mapValues { (_, v) -> (v as? Number)?.toDouble() ?: v })
    }

    @Test fun theNoteSaysWhoOrThatItIsASuggestion() {
        val today = LocalDate.parse("2026-12-02")
        assertEquals("Suggested · saved with your next change", reviewNote(review, f("tshirt"), today))
        assertNull(reviewNote(review, f("tip"), today))                        // answered: no note (who: one line)
        assertEquals("Ravi" to "x", review.last)
        assertNull(reviewNote(review, f("fee"), today))                        // a Calculation is set by no one
        assertEquals("Typed over by Ops", reviewNote(review.copy(typedOver = setOf("fee")), f("fee"), today))
    }

    @Test fun questionsAreNamedByForm() {
        assertEquals(setOf("review.tshirt", "review.tip", "review.fee"), questionsOf(mapOf("review" to tree, "end" to null)).keys)
    }
}
