package `in`.carcid.vayu.ui.expert

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import `in`.carcid.vayu.core.forms.CalcShown
import `in`.carcid.vayu.core.forms.Field
import `in`.carcid.vayu.ui.theme.VayuTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A Calculation on the expert's screen: worked out live, "Waiting for …" until its inputs are
 *  answered, the stored number when read back; never typed. Show answer has no answer of its own. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w390dp-h844dp-xxhdpi")
class CalcQuestionTest {
    @get:Rule val compose = createComposeRule()

    private val fee = Field("fee", "Inspection fee", "calc", "", false, null, null, true, "edit", mapOf("money" to true))

    private fun env() = FieldEnv(locked = false, list = { emptyList() }, types = emptyList(), files = emptyMap(),
        now = { java.time.Instant.EPOCH }, onCamera = {}, onGallery = {}, onPickFile = {}, onSign = {}, onScan = {},
        onOpenFile = { _, _ -> }, onLocate = { _, done -> done(null) }, asset = { null })

    private fun show(f: Field, value: Any?) = compose.setContent {
        VayuTheme { Question(f, value, false, false, null, false, env()) {} }
    }

    @Test fun aWorkedOutValueShowsAsMoney() {
        show(fee, CalcShown("₹420", true))
        compose.onNodeWithText("Inspection fee").assertIsDisplayed()
        compose.onNodeWithText("₹420").assertIsDisplayed()
    }

    @Test fun itWaitsForItsInputs() {
        show(fee, CalcShown("Waiting for Km", false))
        compose.onNodeWithText("Waiting for Km").assertIsDisplayed()
    }

    @Test fun aStoredNumberReadsBackFormatted() {
        show(fee, 1250)
        compose.onNodeWithText("₹1,250").assertIsDisplayed()
    }

    @Test fun nothingYetSaysSo() {
        show(fee, null)
        compose.onNodeWithText("Not worked out yet").assertIsDisplayed()
    }

    private val seen = Field("seen", "Odometer seen", "show_answer", "", false, null, null, true, "edit", mapOf("source" to "inspection.km"))
    private val km = Field("km", "Odometer", "number", "", false, null, null, true, "edit", mapOf("unit" to "km"))

    @Test fun showAnswerReadsTheLiveAnswerInWords() {
        show(seen, `in`.carcid.vayu.core.forms.Shown(km, 12400.0))
        compose.onNodeWithText("12,400 km").assertIsDisplayed()
    }

    @Test fun showAnswerSaysWhenNothingIsThereYet() {
        show(seen, `in`.carcid.vayu.core.forms.Shown(km, null))
        compose.onNodeWithText("Not answered yet").assertIsDisplayed()
    }

    @Test fun showAnswerOfTheBooking() {
        show(seen, `in`.carcid.vayu.core.forms.Shown(null, "Asha", fromBooking = true))
        compose.onNodeWithText("Asha").assertIsDisplayed()
    }

    @Test fun showAnswerOfNothingSaysSo() {
        show(seen, null)
        compose.onNodeWithText("This question isn't in this inspection's forms.").assertIsDisplayed()
    }

    @Test fun showAnswerPhotosOpenOnlyToLookAt() {
        val selfie = Field("selfie", "Selfie", "photo", "", false, null, null, true, "edit", emptyMap())
        val file = `in`.carcid.vayu.core.draft.LocalFile("f1", "start", "selfie", "photo", "/nope.jpg", "image/jpeg", "camera", 1, "x", "Selfie 1")
        var viewed: String? = null
        var opened = false
        val env = FieldEnv(locked = false, list = { emptyList() }, types = emptyList(), files = mapOf("f1" to file),
            now = { java.time.Instant.EPOCH }, onCamera = {}, onGallery = {}, onPickFile = {}, onSign = {}, onScan = {},
            onOpenFile = { _, _ -> opened = true }, onLocate = { _, done -> done(null) }, asset = { null },
            onViewFile = { _, f -> viewed = f.id })
        compose.setContent { VayuTheme { Question(seen, `in`.carcid.vayu.core.forms.Shown(selfie, listOf("f1")), false, false, null, false, env) {} } }
        compose.onNode(androidx.compose.ui.test.hasContentDescription("Selfie 1", substring = true)).performClick()
        org.junit.Assert.assertEquals("f1", viewed)
        org.junit.Assert.assertFalse(opened)                       // never the delete / retake view
        compose.onNodeWithText("Take a photo").assertDoesNotExist()  // nothing to add
    }
}
