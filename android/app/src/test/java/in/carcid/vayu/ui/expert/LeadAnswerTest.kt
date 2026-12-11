package `in`.carcid.vayu.ui.expert

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.isRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import com.github.takahirom.roborazzi.RoborazziOptions
import com.github.takahirom.roborazzi.captureRoboImage
import `in`.carcid.vayu.core.api.Me
import `in`.carcid.vayu.core.draft.LeadAnswer
import `in`.carcid.vayu.core.sync.Job
import `in`.carcid.vayu.ui.theme.ThemeMode
import `in`.carcid.vayu.ui.theme.VayuTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.nio.file.Files
import java.time.LocalDate

/** The expert's Accept / Deny (docs/plan-booking-acknowledgement.md), as the approved prototype shows it. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w390dp-h844dp-xxhdpi", sdk = [34])
class LeadAnswerTest {
    @get:Rule val compose = createComposeRule()
    private val options = RoborazziOptions(compareOptions = RoborazziOptions.CompareOptions(changeThreshold = 0.01F))
    private val today = LocalDate.parse("2026-11-24")
    private val me = Me(3, "ravi", "Ravi Arora", "expert", false, "light")
    private val asked = Job("17", "AA30017", "assigned", "Radhika Iyer", "+919876500000", "B-42, Sector 62", "Noida", "Maruti Swift VXi", "PDI",
        "2026-11-24", "11:00", assignedToMe = true, myDraft = null, versions = mapOf("start" to 1, "inspection" to 7), answer = "needed", askedWhy = "new")
    private val other = asked.copy(id = "19", bookingId = "AA30019", customer = "Arjun Mehta", time = "14:30", answer = "accepted")

    private fun show(extras: ExpertExtras, theme: ThemeMode = ThemeMode.LIGHT) = compose.setContent {
        VayuTheme(theme) { ExpertHome(me, JobsState(listOf(asked, other), ready = setOf("17", "19")), today, {}, {}, extras) }
    }

    @Test fun aLeadWaitingForHisAnswerHasAcceptAndDenyOnTheList() {
        val accepted = mutableListOf<String>()
        show(ExpertExtras(onAccept = { accepted += it.id }))
        compose.onNodeWithText("1 lead needs your answer").assertIsDisplayed()
        compose.onNodeWithText("Needs your answer").assertIsDisplayed()
        compose.onNode(isRoot()).captureRoboImage("src/test/screenshots/lead_answer_list.png", roborazziOptions = options)
        compose.onAllNodesWithText("Accept").onFirst().performClick()
        assertEquals(listOf("17"), accepted)
    }

    @Test fun itsPageLocksCheckInUntilHeAccepts() {
        show(ExpertExtras())
        compose.onNodeWithText("Radhika Iyer").performClick()
        compose.onNodeWithText("Ops assigned this lead to you. Can you go?").assertIsDisplayed()
        compose.onNodeWithText("Check in opens after you accept.").assertIsDisplayed()
        compose.onAllNodesWithText("Check in").assertCountEquals(0)
        compose.onNode(isRoot()).captureRoboImage("src/test/screenshots/lead_answer_page.png", roborazziOptions = options)
    }

    @Test fun anAcceptedLeadChecksInAndCannotBeDenied() {
        show(ExpertExtras())
        compose.onNodeWithText("Arjun Mehta").performClick()
        compose.onNodeWithText("Check in").assertIsDisplayed()
        compose.onNodeWithText("Can't go any more? Call Ops.").assertIsDisplayed()
        compose.onAllNodesWithText("Deny").assertCountEquals(0)
    }

    @Test fun aDenyNeedsAReasonAndTheLeadLeavesTheList() {
        val denied = mutableListOf<Pair<String, String>>()
        val dir = Files.createTempDirectory("voice").toFile()
        show(ExpertExtras(voiceDir = dir, onDeny = { j, why, _ -> denied += j.id to why }))
        compose.onAllNodesWithText("Deny").onFirst().performClick()
        compose.onNodeWithText("Why can't you take this lead?").assertIsDisplayed()
        compose.onNode(isRoot()).captureRoboImage("src/test/screenshots/lead_deny_sheet.png", roborazziOptions = options)
        compose.onNodeWithText("Deny lead").performClick()
        assertEquals(emptyList<Pair<String, String>>(), denied)          // nothing typed or recorded yet
        compose.onNode(androidx.compose.ui.test.hasSetTextAction() and androidx.compose.ui.test.hasContentDescription("Type the reason")).performTextInput("Too far for 11 am")
        compose.onNodeWithText("Deny lead").performClick()
        assertEquals(listOf("17" to "Too far for 11 am"), denied)
    }

    @Test fun aDenyWaitingForSignalHidesTheLeadAndSaysSo() {
        val waiting = LeadAnswer("17", "AA30017", "u", false, "2026-11-24", "11:00", "2026-11-24T09:00:00Z", reason = "Too far")
        show(ExpertExtras(answers = mapOf("17" to waiting)))
        compose.onAllNodesWithText("Radhika Iyer").assertCountEquals(0)
        compose.onNodeWithText("1 deny waiting for signal · it goes to Ops when you're back online.").assertIsDisplayed()
    }

    @Test fun anAcceptWaitingForSignalSaysSoOnTheRow() {
        val waiting = LeadAnswer("17", "AA30017", "u", true, "2026-11-24", "11:00", "2026-11-24T09:00:00Z")
        show(ExpertExtras(answers = mapOf("17" to waiting)))
        compose.onNodeWithText("Accepted · sends with signal").assertIsDisplayed()
        compose.onAllNodesWithText("Needs your answer").assertCountEquals(0)
    }

    @Test fun aSentAcceptNeverAsksAgainBeforeTheListCatchesUp() {
        val sent = LeadAnswer("17", "AA30017", "u", true, "2026-11-24", "11:00", "2026-11-24T09:00:00Z", sent = true)
        show(ExpertExtras(answers = mapOf("17" to sent)))
        compose.onAllNodesWithText("Needs your answer").assertCountEquals(0)
        compose.onNodeWithText("Radhika Iyer").performClick()
        compose.onNodeWithText("Check in").assertIsDisplayed()
    }

    @Test fun aLeadAskingOnTheUpcomingTabIsOneTapAway() {
        val tomorrow = asked.copy(date = "2026-11-25")
        compose.setContent { VayuTheme(ThemeMode.LIGHT) { ExpertHome(me, JobsState(listOf(tomorrow), ready = setOf("17")), today, {}, {}, ExpertExtras()) } }
        compose.onNodeWithText("Nothing for today.").assertIsDisplayed()
        compose.onNodeWithText("1 lead needs your answer · Upcoming").performClick()
        compose.onNodeWithText("Needs your answer").assertIsDisplayed()
    }

    @Test fun theMicWorksWithTalkBackToo() {
        show(ExpertExtras(voiceDir = Files.createTempDirectory("voice").toFile()))
        compose.onAllNodesWithText("Deny").onFirst().performClick()
        compose.onNode(androidx.compose.ui.test.hasContentDescription("Record a voice note") and androidx.compose.ui.test.hasClickAction())
            .assertExists()
    }

    @Test fun aTimeChangeAsksAgainInDark() {
        val moved = asked.copy(askedWhy = "time_changed")
        compose.setContent { VayuTheme(ThemeMode.DARK) { ExpertHome(me, JobsState(listOf(moved), ready = setOf("17")), today, {}, {}, ExpertExtras()) } }
        compose.onNodeWithText("Time changed · needs your answer").assertIsDisplayed()
        compose.onNode(isRoot()).captureRoboImage("src/test/screenshots/lead_answer_list_dark.png", roborazziOptions = options)
    }
}

private fun androidx.compose.ui.test.SemanticsNodeInteractionCollection.assertCountEquals(n: Int) =
    assertEquals(n, fetchSemanticsNodes().size)
