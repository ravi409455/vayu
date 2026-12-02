package `in`.carcid.vayu.ui.expert

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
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

    @Test fun showAnswerHasNoAnswerOfItsOwn() {
        show(Field("seen", "Selfie", "show_answer", "", false, null, null, true, "edit", mapOf("source" to "start.selfie")), null)
        compose.onNodeWithText("—").assertIsDisplayed()
    }
}
