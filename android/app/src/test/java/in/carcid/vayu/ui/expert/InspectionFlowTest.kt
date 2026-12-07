package `in`.carcid.vayu.ui.expert

import androidx.compose.ui.test.assert
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performTextReplacement
import com.github.takahirom.roborazzi.RoborazziOptions
import com.github.takahirom.roborazzi.captureRoboImage
import `in`.carcid.vayu.core.draft.BOOKING
import `in`.carcid.vayu.core.draft.DraftStore
import `in`.carcid.vayu.core.forms.Fixtures
import `in`.carcid.vayu.core.sync.JobStore
import `in`.carcid.vayu.core.sync.job
import `in`.carcid.vayu.core.sync.payload
import `in`.carcid.vayu.ui.theme.ThemeMode
import `in`.carcid.vayu.ui.theme.VayuTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.nio.file.Files
import java.time.Instant

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w390dp-h844dp-xxhdpi", sdk = [34])
class InspectionFlowTest {
    @get:Rule val compose = createComposeRule()
    private val options = RoborazziOptions(compareOptions = RoborazziOptions.CompareOptions(changeThreshold = 0.01F))
    private val root = Files.createTempDirectory("vayu").toFile()
    private val drafts = DraftStore(File(root, "drafts"))
    private val jobs = JobStore(File(root, "jobs.json")).apply {
        apply(payload(job(BOOKING, start = 1, end = 9, code = "DEMO-2"), forms = Fixtures.FORMS), 0)
    }
    private val now = Instant.parse("2026-11-24T09:58:00Z")
    private var kicks = 0
    private val model = InspectionModel(drafts, jobs, BOOKING, { now }, { kicks++ })

    private val zone: java.util.TimeZone = java.util.TimeZone.getDefault()
    // "started 3:28 pm" reads the same on every machine
    @org.junit.Before fun india() = java.util.TimeZone.setDefault(java.util.TimeZone.getTimeZone("Asia/Kolkata"))
    @org.junit.After fun back() = java.util.TimeZone.setDefault(zone)

    private fun show(theme: ThemeMode = ThemeMode.LIGHT, started: Boolean = false, store: JobStore = jobs, startNow: Boolean = false) {
        InspectionModel.begin(drafts, store.jobs().single(), verified = true)
        // checked in and Start inspection tapped (both on the server): the inspection pages are open
        if (started) drafts.update(BOOKING) { it.copy(startedAt = "2026-11-24T15:20:00+05:30", startSent = true, beganAt = "2026-11-24T15:28:00+05:30", beginSent = true) }
        val m = InspectionModel(drafts, store, BOOKING, { now }, { kicks++ })
        compose.setContent {
            VayuTheme(theme) {
                InspectionScreen(InspectionEnv(m, drafts, "Ravi Expert", true, { now }, store::list, store.types(), { null }, job = store.jobs().single()),
                    onClose = {}, startNow = startNow)
            }
        }
    }

    private fun shot(name: String) = compose.onNode(isRoot()).captureRoboImage("src/test/screenshots/$name.png", roborazziOptions = options)

    @Test fun sendCheckInIsTheArrivalAndOpensReadyToStart() {
        show()
        compose.onNodeWithText("Not started yet", substring = true).assertDoesNotExist()   // everyone knows; no banner
        shot("check_in")
        compose.onNodeWithText("Send check-in").performClick()                 // something still missing: not sent
        compose.onNode(hasText("Finish this page first", substring = true)).assertIsDisplayed()
        assertNull(model.draft.startedAt)
        compose.onNodeWithText("Car").performClick()
        compose.waitForIdle()
        assertNull("complete is not sent: the expert sends it", model.draft.startedAt)
        assertTrue(model.draft.answer("start", "checkin_time") is String)   // automatic time recorded
        compose.onNodeWithText("Send check-in").performClick()
        compose.waitForIdle()
        assertEquals("2026-11-24T15:28:00+05:30", model.draft.startedAt)   // stamped and queued for sending
        assertNull(model.draft.beganAt)
        assertTrue(kicks > 0)
        compose.onNodeWithText("Ready to start").assertIsDisplayed()
        compose.onNodeWithText("Checked in · 3:28\u00A0pm").assertIsDisplayed()
        compose.onNodeWithText("2 min early").assertIsDisplayed()              // booked 3:30 pm
        compose.onNodeWithText("Opens when you start").assertIsDisplayed()
        compose.onNodeWithText("WhatsApp").assertIsDisplayed()
        compose.mainClock.advanceTimeBy(4_000)
        compose.onNodeWithText("Waiting for signal").assertIsDisplayed()       // the start is still on the phone
        shot("ready_to_start")
    }

    @Test fun startInspectionAsksOnceThenOpensTheFirstInspectionPage() {
        show()
        drafts.update(BOOKING) { it.copy(answers = mapOf("start" to mapOf("travel" to "car")), startedAt = "2026-11-24T15:20:00+05:30", startSent = true) }
        compose.onNodeWithText("Start inspection").performClick()
        compose.onNodeWithText("Customer and car ready?").assertIsDisplayed()
        compose.onNodeWithText("The inspection time starts now (3:28\u00A0pm). You can't undo this.").assertIsDisplayed()
        compose.onNodeWithText("Not yet").performClick()
        compose.waitForIdle()
        assertNull(model.draft.beganAt)                                         // nothing started
        compose.onNodeWithText("Ready to start").assertIsDisplayed()
        compose.onNodeWithText("Start inspection").performClick()
        compose.onNodeWithText("Start now").performClick()
        compose.waitForIdle()
        assertEquals("2026-11-24T15:28:00+05:30", model.draft.beganAt)
        assertEquals(false, model.draft.unverifiedTime)
        compose.onNodeWithText("Chassis number").assertIsDisplayed()           // inspection page 1
        compose.onNodeWithText("DEMO-2 · started 3:28\u00A0pm").assertIsDisplayed()
        // offline: the tap waits on the phone, and the page says Ops hear of it later
        compose.mainClock.advanceTimeBy(4_000)
        compose.onNodeWithText("No signal. Started at 3:28\u00A0pm. Ops are told when the phone is back online.").assertIsDisplayed()
        drafts.update(BOOKING) { it.copy(beginSent = true) }
        compose.waitForIdle()
        compose.onNode(hasText("No signal.", substring = true)).assertDoesNotExist()
    }

    @Test fun beforeTheStartTapTheInspectionPagesStayShut() {
        show()
        model.set("start", "travel", "car")
        drafts.update(BOOKING) { it.copy(step = 2) }                          // an old step can't jump past the check-in
        compose.waitForIdle()
        compose.onNodeWithText("Send check-in").assertIsDisplayed()
        compose.onNodeWithContentDescription("Page 1 of 5, open the page list").performClick()
        compose.onNodeWithText("Send the check-in to open the other pages.").assertIsDisplayed()
        compose.onNodeWithText("Exterior").performClick()                      // locked: nothing opens
        compose.waitForIdle()
        assertEquals(2, model.draft.step)
        assertTrue(compose.onAllNodesWithContentDescription("locked").fetchSemanticsNodes().size >= 4)
        assertNull(model.draft.beganAt)
    }

    /** A type with no check-in form: Start now on the lead is the arrival and the start, then page 1 opens. */
    @Test fun withNoCheckInStartNowIsTheArrivalAndTheStart() {
        val bare = JobStore(File(root, "bare.json")).apply { apply(payload(job(BOOKING, start = null, end = 9, code = "DEMO-2"), forms = Fixtures.FORMS), 0) }
        show(store = bare, startNow = true)
        compose.waitForIdle()
        val d = drafts.get(BOOKING)!!
        assertEquals("2026-11-24T15:28:00+05:30", d.beganAt)
        assertEquals(d.beganAt, d.startedAt)
        compose.onNodeWithText("Chassis number").assertIsDisplayed()
    }

    @Test fun aGatePageHoldsTheExpertUntilItIsDone() {
        show(started = true)
        compose.onNodeWithText("Car").performClick()
        compose.onNodeWithText("Next · Vehicle").performClick()
        compose.onNodeWithText("Next · Exterior").performClick()
        compose.onNode(hasText("Finish this page first", substring = true)).assertIsDisplayed()
        compose.onNodeWithContentDescription("Chassis number").performTextInput("MA3YPKCSKTJ273129")
        compose.onNodeWithContentDescription("Odometer").performTextInput("12450")
        assertEquals(12450.0, model.draft.answer("inspection", "odometer"))   // saved as it is typed
        compose.mainClock.advanceTimeBy(500); compose.waitForIdle()           // the page is redrawn at a pause in typing
        compose.onNode(hasText("Finish this page first", substring = true)).assertDoesNotExist()  // done: message gone
        compose.onNodeWithText("Next · Exterior").performClick()
        compose.onNodeWithText("Bonnet").assertIsDisplayed()
    }

    /** Next right after the last letter, before the page is redrawn: judged by the answers as they are. */
    @Test fun nextRightAfterTypingNeverUsesTheOldAnswers() {
        show(started = true)
        compose.onNodeWithText("Car").performClick()
        compose.onNodeWithText("Next · Vehicle").performClick()
        compose.waitForIdle()
        compose.mainClock.autoAdvance = false
        compose.onNodeWithContentDescription("Chassis number").performTextInput("MA3YPKCSKTJ273129")
        compose.onNodeWithContentDescription("Odometer").performTextInput("12.")
        compose.mainClock.advanceTimeBy(600)
        compose.onNodeWithContentDescription("Odometer").assert(hasText("12."))          // kept as typed, though stored as 12
        compose.onNodeWithContentDescription("Odometer").performTextReplacement("125")
        compose.onNodeWithText("Next · Exterior").performClick()
        compose.mainClock.autoAdvance = true
        compose.mainClock.advanceTimeBy(1000); compose.waitForIdle()
        compose.onNodeWithText("Bonnet").assertIsDisplayed()
        assertEquals(125.0, model.draft.answer("inspection", "odometer"))
    }

    @Test fun aDefectOpensItsFollowUpAndTheLayoutsFollowTheRule() {
        show(started = true)
        model.set("start", "travel", "car")
        model.set("inspection", "chassis_no", "MA3YPKCSKTJ273129"); model.set("inspection", "odometer", 12450.0)
        model.go(2, model.steps(model.filled()!!)[2])
        compose.waitForIdle()
        compose.onNodeWithText("Bonnet").assertIsDisplayed()
        compose.onNodeWithText("Door photos").assertDoesNotExist()
        compose.onAllNodes(hasText("Minor"))[1].performClick()                     // front left door: Minor
        compose.onNodeWithText("Door photos").assertIsDisplayed()
        compose.onNodeWithText("Original paint").assertIsDisplayed()                // 7 options: stacked rows
        compose.onNodeWithText("Choose…").performScrollTo().assertIsDisplayed()     // 10 options: a list
        compose.onNodeWithText("Front bumper").performScrollTo().performClick()     // multi: chips
        assertEquals(listOf("fb"), model.draft.answer("inspection", "scratches"))
        compose.onNodeWithText("Bonnet").performScrollTo()
        shot("wizard_page")
    }

    /** An expert's report: after a photo the page jumped to the top. It stays where the photo field was. */
    @Config(qualifiers = "w390dp-h520dp-xxhdpi")   // a short screen, so the photo field is below the fold
    @Test fun theCameraComesBackToTheSamePlaceOnThePage() {
        show(started = true)
        model.set("start", "travel", "car")
        model.set("inspection", "chassis_no", "MA3YPKCSKTJ273129"); model.set("inspection", "odometer", 12450.0)
        model.set("inspection", "door", "minor")
        model.go(2, model.steps(model.filled()!!)[2])
        compose.waitForIdle()
        val top = { compose.onNodeWithText("Bonnet").fetchSemanticsNode().boundsInRoot.top }
        val unscrolled = top()
        val take = compose.onNodeWithContentDescription("Take a photo").performScrollTo()
        val before = take.fetchSemanticsNode().boundsInRoot.top
        assertTrue("the page was scrolled", top() < unscrolled)
        take.performClick()
        compose.onNodeWithContentDescription("Close the camera").performClick()
        compose.waitForIdle()
        assertEquals(before, compose.onNodeWithContentDescription("Take a photo").fetchSemanticsNode().boundsInRoot.top)
    }

    /** Beta #18: Discard clears the inspection pages only; their answers go to Ops first, with the uploaded files only. */
    @Test fun discardClearsOnlyTheInspectionAndQueuesItsAnswersForOps() {
        InspectionModel.begin(drafts, jobs.jobs().single(), verified = true)
        val sent = `in`.carcid.vayu.core.draft.LocalFile("a", "inspection", "door_photos", "photo", "", "image/jpeg", "camera", 1, "", "", serverId = "srv-a", sent = true)
        val unsent = `in`.carcid.vayu.core.draft.LocalFile("b", "inspection", "door_photos", "photo", "", "image/jpeg", "camera", 1, "", "", serverId = "srv-b")
        drafts.update(BOOKING) { it.copy(beganAt = "2026-11-24T15:28:00+05:30", files = listOf(sent, unsent),
            answers = mapOf("start" to mapOf("travel" to "car"), "end" to mapOf("taking_payment" to false),
                "inspection" to mapOf("odometer" to 12.0, "door_photos" to listOf("a", "b")))) }
        assertEquals(Triple(2, 2, 1), discardCounts(drafts.get(BOOKING)!!))
        model.discardInspection()
        val d = drafts.get(BOOKING)!!
        assertEquals(null, d.answers["inspection"])
        assertEquals(mapOf("travel" to "car"), d.answers["start"]); assertEquals(mapOf("taking_payment" to false), d.answers["end"])
        assertTrue(d.files.isEmpty())
        assertEquals(mapOf("odometer" to 12.0, "door_photos" to listOf("srv-a")), d.progressCopy)   // the unsent photo is gone
    }

    @Test fun thePageListShowsTicksAndWhatIsNeeded() {
        show()
        model.set("start", "travel", "car")
        compose.onNodeWithContentDescription("Page 1 of 5, open the page list").performClick()
        compose.onNodeWithText("Pages").assertIsDisplayed()
        // Discard clears the inspection pages: offered only once the inspection has started (beta #18)
        assertEquals(0, compose.onAllNodes(androidx.compose.ui.test.hasText("Discard inspection answers…")).fetchSemanticsNodes().size)
        // the sheet is its own window: capture the whole screen
        @OptIn(com.github.takahirom.roborazzi.ExperimentalRoborazziApi::class)
        com.github.takahirom.roborazzi.captureScreenRoboImage("src/test/screenshots/page_list.png", roborazziOptions = options)
    }

    @Test fun lockedPagesSayWhyAtTheTopAndShowALock() {
        show(started = true)
        model.set("start", "travel", "car")
        compose.onNodeWithContentDescription("Page 1 of 5, open the page list").performClick()
        val why = compose.onNodeWithText("Finish Vehicle to open the other pages.").assertIsDisplayed().fetchSemanticsNode().boundsInRoot
        val exterior = compose.onNodeWithText("Exterior").fetchSemanticsNode().boundsInRoot
        assertTrue("the reason comes before the locked pages", why.top < exterior.top)
        assertTrue(compose.onAllNodesWithContentDescription("locked").fetchSemanticsNodes().isNotEmpty())
    }

    @Test fun reviewListsWhatIsMissingThenSubmitLocksTheAnswers() {
        show(started = true)
        model.set("start", "travel", "car")
        val steps = model.steps(model.filled()!!)
        model.go(steps.lastIndex, steps.last())
        compose.waitForIdle()
        compose.onNodeWithText("answers still needed").assertIsDisplayed()
        compose.onNodeWithText("Chassis number").assertIsDisplayed()
        shot("review")
        // fill the rest, open every page, submit
        mapOf("chassis_no" to "MA3", "odometer" to 1.0, "bonnet" to "ok", "door" to "ok").forEach { (k, v) -> model.set("inspection", k, v) }
        model.set("end", "taking_payment", false)
        steps.forEachIndexed { i, s -> model.go(i, s) }
        compose.waitForIdle()
        compose.onNodeWithText("Everything needed is filled in.").assertIsDisplayed()
        compose.onNodeWithText("Submit inspection").performClick()
        compose.onNodeWithText("Submitted").assertIsDisplayed()
        assertTrue(model.draft.locked)
        model.set("end", "taking_payment", true)
        assertEquals(false, model.draft.answer("end", "taking_payment"))           // locked: no more changes
        shot("submitted")
    }

    @Test fun theWizardInDark() {
        show(ThemeMode.DARK)
        model.set("start", "travel", "car")
        shot("check_in_dark")
    }

    @Test fun aDraftPrunedWhileItsScreenIsOpenClosesTheScreen() {
        InspectionModel.begin(drafts, jobs.jobs().single(), verified = true)
        drafts.update(BOOKING) { it.copy(submittedAt = "2026-11-24T16:00:00+05:30") }
        var closed = false
        compose.setContent {
            VayuTheme(ThemeMode.LIGHT) {
                InspectionScreen(InspectionEnv(model, drafts, "Ravi Expert", true, { now }, jobs::list, jobs.types(), { null }), onClose = { closed = true })
            }
        }
        compose.waitForIdle()
        drafts.discard(BOOKING)                                    // the finished work left the phone after a sync
        compose.waitForIdle()
        assertTrue(closed)
    }
}
