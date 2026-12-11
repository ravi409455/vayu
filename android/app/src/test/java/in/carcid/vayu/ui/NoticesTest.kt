package `in`.carcid.vayu.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import `in`.carcid.vayu.ui.theme.ThemeMode
import `in`.carcid.vayu.ui.theme.VayuTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class NoticesTest {
    @get:Rule val compose = createComposeRule()

    private val sample = parseNotices(Json.parseToJsonElement("""{"results": [
        {"id": 7, "level": "important", "title": "Odometer photo", "body": "Engine on, please.", "ends_at": "2026-12-07T15:30:00Z", "live": true, "done": false},
        {"id": 8, "level": "info", "title": "New Ops number", "body": "98100 22334", "ends_at": "2026-12-05T15:30:00Z", "live": true, "done": false},
        {"id": 9, "level": "urgent", "title": "Rain", "body": "Call first.", "ends_at": "2026-11-26T15:30:00Z", "live": false, "done": true}
    ]}""").jsonObject)

    /** The most important open notice shows, told as seen once; Got it finishes it; the rest wait behind "+1 more". */
    /** Android review PT-CD-26: rows the bell can't use (no id, the same id twice, not an object, a value of
     *  the wrong kind) are left out instead of crashing the app. */
    @Test fun badRowsAreLeftOutNotACrash() {
        val o = Json.parseToJsonElement("""{"unread":{"x":1},"results":[
            {"id":1,"kind":"assigned","title":"New lead","read":false},
            {"id":1,"kind":"assigned","title":"Again","read":false},
            {"kind":"x","title":"no id"}, {"kind":"y","title":"no id either"},
            "not a row", {"id":2,"title":{"oops":true},"read":"maybe"}]}""").jsonObject
        val bell = parseNotes(o)
        assertEquals(listOf(1L, 2L), bell.notes.map { it.id })
        assertEquals(0, bell.unread)
        assertEquals(listOf(1L, 2L), parseNotices(o).map { it.id })
    }

    @Test fun theTopNoticeShowsAndGotItFinishesIt() {
        val calls = mutableListOf<Pair<Long, Boolean>>()
        compose.setContent { VayuTheme(ThemeMode.LIGHT) { androidx.compose.foundation.layout.Column { TopNotices(sample) { id, done -> calls += id to done } } } }
        compose.onNodeWithText("Odometer photo").assertIsDisplayed()
        compose.onNodeWithText("Until 7 Dec").assertIsDisplayed()
        compose.onNodeWithText("Rain").assertDoesNotExist()                    // ended: only in the bell
        compose.onNodeWithText("New Ops number").assertDoesNotExist()
        compose.onNodeWithText("+1 more").performClick()
        compose.onNodeWithText("New Ops number").assertIsDisplayed()
        compose.onNodeWithText("Got it").performClick()
        compose.onNodeWithContentDescription("Close notice").performClick()    // info: a ×
        assertEquals(listOf(7L to false, 7L to true, 8L to true), calls)
    }
}
