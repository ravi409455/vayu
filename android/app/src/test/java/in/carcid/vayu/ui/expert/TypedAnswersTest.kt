package `in`.carcid.vayu.ui.expert

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import `in`.carcid.vayu.core.forms.Field
import `in`.carcid.vayu.core.forms.Option
import `in`.carcid.vayu.ui.theme.VayuTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** Lists that also take a typed answer (owner, 2026-12-02): one sheet with a search box, the
 *  matches, and "+ Use as is" at the bottom; a short list gets "+ Type your own". */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w390dp-h844dp-xxhdpi")
class TypedAnswersTest {
    @get:Rule val compose = createComposeRule()

    private val cars = listOf("Audi", "BMW", "Honda", "Hyundai", "Kia", "Mahindra", "Maruti Suzuki", "Renault", "Skoda", "Tata", "Toyota")
    private fun field(type: String, labels: List<String>, typed: Boolean = true) = Field(
        "maker", "Car Company", type, "", false, null, null, true, "edit",
        mapOf("options" to labels.map { mapOf("key" to it.lowercase().replace(' ', '_'), "label" to it) }, "allow_typed" to typed))

    private fun env() = FieldEnv(locked = false, list = { emptyList() }, types = emptyList(), files = emptyMap(),
        now = { java.time.Instant.EPOCH }, onCamera = {}, onGallery = {}, onPickFile = {}, onSign = {}, onScan = {},
        onOpenFile = { _, _ -> }, onLocate = { _, done -> done(null) }, asset = { null })

    private var value: Any? = null
    private fun show(f: Field, start: Any? = null) {
        value = start
        compose.setContent {
            var v by remember { mutableStateOf(start) }
            VayuTheme { Question(f, v, false, false, null, false, env()) { v = it; value = it } }
        }
    }

    @Test fun searchNarrowsTheListAndUseAsIsSavesTheText() {
        show(field("single_choice", cars))
        compose.onNodeWithText("Choose…").performClick()
        compose.onNodeWithContentDescription("Search Car Company").performTextInput("ta")
        compose.onNodeWithText("Tata").assertIsDisplayed()
        compose.onNodeWithText("Toyota").assertIsDisplayed()
        compose.onNodeWithText("Audi").assertDoesNotExist()
        compose.onNodeWithText("Use as is: “ta”").assertIsDisplayed()
        compose.onNodeWithContentDescription("Search Car Company").performTextInput("ta Nexon")
        compose.onNodeWithText("Use as is: “tata Nexon”").performClick()
        assertEquals("tata Nexon", value)
        compose.onNodeWithText("tata Nexon").assertIsDisplayed()                    // on the field now
    }

    @Test fun typingAnOptionsNamePicksTheOptionAndHidesUseAsIs() {
        show(field("single_choice", cars))
        compose.onNodeWithText("Choose…").performClick()
        compose.onNodeWithContentDescription("Search Car Company").performTextInput("toyota")
        compose.onNodeWithText("Use as is", substring = true).assertDoesNotExist()
        compose.onNodeWithText("Toyota").performClick()
        assertEquals("toyota", value)
    }

    @Test fun aListWithoutTypingSearchesOnly() {
        show(field("single_choice", cars, typed = false))
        compose.onNodeWithText("Choose…").performClick()
        compose.onNodeWithContentDescription("Search Car Company").performTextInput("Lexus")
        compose.onNodeWithText("Use as is", substring = true).assertDoesNotExist()
        compose.onNodeWithText("No match for “Lexus”. Try another spelling.").assertIsDisplayed()
    }

    @Test fun longMultiChoiceTicksAndAddsTypedAnswersInTheSameSheet() {
        show(field("multi_choice", cars), listOf("kia"))
        compose.onNodeWithText("Kia").performClick()                               // the field: chosen answers
        compose.onNodeWithContentDescription("Search Car Company").performTextInput("Hinge noise")
        compose.onNodeWithText("Use as is: “Hinge noise”").performClick()
        assertEquals(listOf("kia", "Hinge noise"), value)
        compose.onNodeWithText("Hinge noise").assertIsDisplayed()                  // a ticked row of its own
        compose.onNodeWithText("Done").performClick()
        compose.onNodeWithText("Kia, Hinge noise").assertIsDisplayed()
    }

    @Test fun aShortListOffersTypeYourOwn() {
        show(field("multi_choice", listOf("Petrol", "Diesel", "CNG")), listOf("petrol"))
        compose.onNodeWithText("+ Type your own").performClick()
        compose.onNodeWithContentDescription("Search Car Company").performTextInput("LPG")
        compose.onNodeWithText("Use as is: “LPG”").performClick()
        assertEquals(listOf("petrol", "LPG"), value)
    }

    @Test fun theNameOfAnOptionIsItsKey() {
        val opts = listOf(Option("maruti_suzuki", "Maruti Suzuki", false, null))
        assertEquals("maruti_suzuki", typedKey(opts, "  maruti   SUZUKI "))
        assertEquals("Lexus RX", typedKey(opts, " Lexus  RX"))
        assertEquals(listOf("Tata", "Toyota"), searchOptions(cars.map { Option(it, it, false, null) }, "ta").map { it.label })
    }
}
