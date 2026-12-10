package `in`.carcid.vayu.ui.expert

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isRoot
import androidx.compose.ui.test.onLast
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import com.github.takahirom.roborazzi.RoborazziOptions
import com.github.takahirom.roborazzi.captureRoboImage
import `in`.carcid.vayu.core.api.Api
import `in`.carcid.vayu.core.api.Me
import `in`.carcid.vayu.core.auth.MemoryTokenStore
import `in`.carcid.vayu.core.sync.Job
import `in`.carcid.vayu.core.sync.JobStore
import `in`.carcid.vayu.core.sync.job
import `in`.carcid.vayu.core.sync.payload
import `in`.carcid.vayu.ui.AppViewModel
import `in`.carcid.vayu.ui.components.Tone
import `in`.carcid.vayu.core.draft.Draft
import `in`.carcid.vayu.ui.theme.ThemeMode
import `in`.carcid.vayu.ui.theme.VayuTheme
import `in`.carcid.vayu.core.api.FakeServer
import `in`.carcid.vayu.core.api.testGraph
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.nio.file.Files
import java.time.LocalDate

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w390dp-h844dp-xxhdpi", sdk = [34])
class MyJobsTest {
    @get:Rule val compose = createComposeRule()
    private val options = RoborazziOptions(compareOptions = RoborazziOptions.CompareOptions(changeThreshold = 0.01F))
    private val today = LocalDate.parse("2026-11-24")
    private val me = Me(3, "ravi", "Ravi Arora", "expert", false, "light")

    private fun j(id: String, name: String, time: String, stage: String = "assigned", date: String = "2026-11-24") =
        Job(id, "DEMO-$id", stage, name, "+919876500000", "DEMO-$id demo street", "Pune", "Tata Nexon", "PDI",
            date, time, assignedToMe = true, myDraft = null, versions = mapOf("start" to 1, "inspection" to 7))

    private val jobs = listOf(
        j("8", "Farhan Ali", "11:00", "in_progress").copy(arrivedAt = "2026-11-24T10:50:00+05:30", beganAt = "2026-11-24T11:04:00+05:30"),
        j("2", "Arjun Mehta", "15:30"),
        j("15", "Neha Bhat", "17:00"), j("10", "Imran Qureshi", "09:30", "submitted"),
        j("21", "Kavya Rao", "10:00", date = "2026-11-26"), j("4", "Dev Malhotra", "12:00", "completed", "2026-11-22"),
    ).sortedWith(compareBy({ it.date }, { it.time }))

    private val zone: java.util.TimeZone = java.util.TimeZone.getDefault()
    // "Started 11:04 am" reads the same on every machine
    @org.junit.Before fun india() = java.util.TimeZone.setDefault(java.util.TimeZone.getTimeZone("Asia/Kolkata"))
    @org.junit.After fun back() = java.util.TimeZone.setDefault(zone)

    private fun show(state: JobsState, theme: ThemeMode = ThemeMode.LIGHT) = compose.setContent {
        VayuTheme(theme) { ExpertHome(me, state, today, {}, {}) }
    }

    @Test fun myJobsMatchesTheDesign() {
        show(JobsState(jobs, ready = jobs.map { it.id }.toSet()))
        compose.onNodeWithText("Today · 4").assertIsDisplayed()
        compose.onNode(isRoot()).captureRoboImage("src/test/screenshots/my_jobs.png", roborazziOptions = options)
    }

    @Test fun myJobsInDark() {
        show(JobsState(jobs), ThemeMode.DARK)
        compose.onNode(isRoot()).captureRoboImage("src/test/screenshots/my_jobs_dark.png", roborazziOptions = options)
    }

    @Test fun tabsSplitTodayUpcomingAndDone() {
        show(JobsState(jobs))
        compose.onNodeWithText("Upcoming").performClick()
        compose.onNodeWithText("Kavya Rao").assertIsDisplayed()
        assertEquals(0, compose.onAllNodes(hasText("Arjun Mehta")).fetchSemanticsNodes().size)
        compose.onNodeWithText("Completed").performClick()
        compose.onNodeWithText("Dev Malhotra").assertIsDisplayed()
    }

    @Test fun searchFindsByBookingIdOrCustomer() {
        show(JobsState(jobs))
        compose.onNodeWithContentDescription("Booking ID or customer").performTextInput("demo-15")
        compose.onNodeWithText("Neha Bhat").assertIsDisplayed()
        assertEquals(0, compose.onAllNodes(hasText("Farhan Ali")).fetchSemanticsNodes().size)
    }

    @Test fun aLinkToALeadOpensItAndAnotherExpertsLeadSaysSoAfterOneRefresh() {
        val state = androidx.compose.runtime.mutableStateOf(JobsState(jobs))
        val opening = androidx.compose.runtime.mutableStateOf<String?>("2")
        var refreshes = 0
        compose.setContent { VayuTheme(ThemeMode.LIGHT) {
            ExpertHome(me, state.value, today, {}, { refreshes++; state.value = state.value.copy(syncing = true) },
                ExpertExtras(opening = opening.value, onOpened = { opening.value = null }))
        } }
        assertEquals(0, compose.onAllNodes(hasText("Upcoming")).fetchSemanticsNodes().size)   // its page, not the list
        assertEquals(null, opening.value)
        assertEquals(0, refreshes)
        opening.value = "99"                                      // not on the phone: one Refresh
        compose.waitForIdle()
        assertEquals(1, refreshes)
        state.value = state.value.copy(syncing = false)           // still not there
        compose.onNodeWithText("This lead isn't in your list.").assertIsDisplayed()
        assertEquals(null, opening.value)
        assertEquals(1, refreshes)
    }

    @Test fun aJobMovedAwayShowsOnlyWhileThePhoneHoldsWorkForIt() {
        val moved = j("42", "Zoya Merchant", "20:45").copy(assignedToMe = false)
        val draft = `in`.carcid.vayu.core.draft.Draft("42", "DEMO-42", "Zoya Merchant", emptyMap(), "tour")
        val held = androidx.compose.runtime.mutableStateOf(false)
        compose.setContent { VayuTheme(ThemeMode.LIGHT) {
            ExpertHome(me, JobsState(jobs + moved), today, {}, {}, ExpertExtras(drafts = if (held.value) mapOf("42" to draft) else emptyMap()))
        } }
        assertEquals(0, compose.onAllNodes(hasText("Zoya Merchant")).fetchSemanticsNodes().size)
        held.value = true
        compose.onNodeWithText("Zoya Merchant").assertIsDisplayed()
        // no buttons on the list (owner, 2026-12-07): sent or discarded from the lead's own page
        assertEquals(0, compose.onAllNodes(hasText("Submit anyway")).fetchSemanticsNodes().size)
        assertEquals(0, compose.onAllNodes(hasText("Discard data")).fetchSemanticsNodes().size)
    }

    @Test fun discardingADraftFromTheLeadAsksFirst() {
        val moved = j("42", "Zoya Merchant", "20:45").copy(assignedToMe = false)
        val draft = `in`.carcid.vayu.core.draft.Draft("42", "DEMO-42", "Zoya Merchant", emptyMap(), "tour")
        val gone = mutableListOf<String>()
        compose.setContent { VayuTheme(ThemeMode.LIGHT) {
            ExpertHome(me, JobsState(jobs + moved), today, {}, {}, ExpertExtras(drafts = mapOf("42" to draft), onDiscard = { gone += it }))
        } }
        compose.onNodeWithText("Zoya Merchant").performClick()
        compose.onNodeWithText("Discard data").performClick()
        compose.onNodeWithText("Discard data?").assertIsDisplayed()
        compose.onNodeWithText("Keep").performClick()
        assertEquals(emptyList<String>(), gone)
        compose.onNodeWithText("Discard data").performClick()
        assertEquals(emptyList<String>(), gone)
        compose.onNodeWithText("Discard").performClick()  // the dialog's button
        assertEquals(listOf("42"), gone)
    }

    @Test fun aLeadOpsTookOverSaysSoAndOffersNoSend() {
        val taken = j("42", "Zoya Merchant", "20:45", stage = "in_progress").copy(takenOver = true)
        val draft = `in`.carcid.vayu.core.draft.Draft("42", "DEMO-42", "Zoya Merchant", emptyMap(), "tour")
        compose.setContent { VayuTheme(ThemeMode.LIGHT) {
            JobDetailScreen(taken, ready = true, today = today, onBack = {}, onStart = {}, draft = draft)
        } }
        compose.onNodeWithText("Ops took this over. No need to send.").assertIsDisplayed()
        assertEquals(0, compose.onAllNodes(hasText("Submit", substring = true)).fetchSemanticsNodes().size)
    }

    @Test fun aCancelArrivingWhileTheLeadIsOpenStillAsks() {
        val lead = androidx.compose.runtime.mutableStateOf(j("42", "Zoya Merchant", "20:45"))
        val draft = `in`.carcid.vayu.core.draft.Draft("42", "DEMO-42", "Zoya Merchant", emptyMap(), "tour")
        compose.setContent { VayuTheme(ThemeMode.LIGHT) {
            JobDetailScreen(lead.value, ready = true, today = today, onBack = {}, onStart = {}, draft = draft)
        } }
        assertEquals(0, compose.onAllNodes(hasText("Finish only if Ops asked you.")).fetchSemanticsNodes().size)
        lead.value = lead.value.copy(stage = "cancelled")                 // the sync brings the cancel
        compose.onNodeWithText("Finish only if Ops asked you.").assertIsDisplayed()
    }

    @Test fun aCancelledLeadSaysSoOnceButNeverWhy() {
        val gone = j("42", "Zoya Merchant", "20:45", stage = "cancelled").copy(cancelReason = "Customer cancelled")
        val draft = `in`.carcid.vayu.core.draft.Draft("42", "DEMO-42", "Zoya Merchant", emptyMap(), "tour")
        compose.setContent { VayuTheme(ThemeMode.LIGHT) {
            JobDetailScreen(gone, ready = true, today = today, onBack = {}, onStart = {}, draft = draft)
        } }
        compose.onNodeWithText("Finish only if Ops asked you.").assertIsDisplayed()          // the pop-up, once (beta #11)
        compose.onNodeWithText("Continue").performClick()
        compose.onNodeWithText("Cancelled").assertIsDisplayed()
        compose.onNodeWithText("Lead cancelled").assertIsDisplayed()          // the banner
        // Discard on a cancelled lead only once the inspection started
        assertEquals(0, compose.onAllNodes(hasText("Discard data")).fetchSemanticsNodes().size)
        assertEquals(0, compose.onAllNodes(hasText("Customer cancelled", substring = true)).fetchSemanticsNodes().size)
        assertEquals(0, compose.onAllNodes(hasText("Ready to work without signal")).fetchSemanticsNodes().size)
    }

    @Test fun theSubmittedScreenSaysFilesKeepSendingOnlyWhileSomeAreLeft() {
        fun f(sent: Boolean) = `in`.carcid.vayu.core.draft.LocalFile("p", "inspection", "door", "photo", "p", "image/jpeg", "camera", 1, "x", "Door", sent = sent)
        val left = androidx.compose.runtime.mutableStateOf(true)
        compose.setContent { VayuTheme(ThemeMode.LIGHT) {
            SubmittedScreen(`in`.carcid.vayu.core.draft.Draft("42", "DEMO-42", "Zoya Merchant", emptyMap(), "tour",
                files = listOf(f(true), f(!left.value)), submitSent = true), onClose = {})
        } }
        compose.onNodeWithText("They keep sending in the background, even with the app closed.").assertIsDisplayed()
        left.value = false
        compose.onNodeWithText("All files sent").assertIsDisplayed()
        assertEquals(0, compose.onAllNodes(hasText("They keep sending", substring = true)).fetchSemanticsNodes().size)
    }

    @Test fun theReviewPageSpeaksOfTheRestOnlyWhileFilesAreLeft() {
        assertEquals("", filesLine(0, 0))
        assertEquals("2 of 4 files sent; the rest keep sending after you submit. ", filesLine(2, 4))
        assertEquals("All 4 files are sent. ", filesLine(4, 4))
        assertEquals("The file is sent. ", filesLine(1, 1))
    }

    @Test fun theSubmittedScreenTicksCompletedOnceTheServerSaysSo() {
        fun f(sent: Boolean) = `in`.carcid.vayu.core.draft.LocalFile("p", "inspection", "door", "photo", "p", "image/jpeg", "camera", 1, "x", "Door", sent = sent)
        var stage = "submitted"; var asked = 0
        val files = androidx.compose.runtime.mutableStateOf(listOf(f(false)))
        compose.mainClock.autoAdvance = false
        compose.setContent { VayuTheme(ThemeMode.LIGHT) {
            SubmittedScreen(`in`.carcid.vayu.core.draft.Draft("42", "DEMO-42", "Zoya Merchant", emptyMap(), "tour", files = files.value, submitSent = true),
                onClose = {}, completed = { stage == "completed" }, onCheck = { asked++ })
        } }
        compose.mainClock.advanceTimeBy(20_000)
        compose.onNodeWithText("Waiting to be completed").assertIsDisplayed()
        assertEquals(0, asked)                                     // a file is still on its way: nothing to ask yet
        files.value = listOf(f(true)); androidx.compose.runtime.snapshots.Snapshot.sendApplyNotifications()
        compose.mainClock.advanceTimeByFrame(); compose.mainClock.advanceTimeBy(9_000)
        assertEquals(true, asked >= 1)
        compose.onNodeWithText("Waiting to be completed").assertIsDisplayed()
        stage = "completed"; compose.mainClock.advanceTimeBy(9_000); compose.mainClock.advanceTimeByFrame()
        compose.onNodeWithText("Completed").assertIsDisplayed()
        val before = asked; compose.mainClock.advanceTimeBy(30_000)
        assertEquals(before, asked)                                // ticked: it stops asking
    }

    /** F-194: with the phone's text at 1.3, an overdue lead's date shows in full and the bell count sits clear of the bell. */
    @Test fun largeTextKeepsDatesWhole() {
        val late = j("3", "Sunil Das", "10:00", date = "2026-11-22")
        compose.setContent {
            val d = androidx.compose.ui.platform.LocalDensity.current
            androidx.compose.runtime.CompositionLocalProvider(androidx.compose.ui.platform.LocalDensity provides androidx.compose.ui.unit.Density(d.density, 1.3f)) {
                VayuTheme(ThemeMode.LIGHT) { ExpertHome(me, JobsState(jobs + late), today, {}, {}, ExpertExtras(bell = `in`.carcid.vayu.ui.BellState(unread = 26))) }
            }
        }
        val layout = mutableListOf<androidx.compose.ui.text.TextLayoutResult>()
        compose.onNodeWithText("22 Nov").fetchSemanticsNode().config[androidx.compose.ui.semantics.SemanticsActions.GetTextLayoutResult].action!!(layout)
        assertTrue("the date is cut off", !layout.single().hasVisualOverflow)
        compose.onNode(isRoot()).captureRoboImage("src/test/screenshots/my_jobs_large_text.png", roborazziOptions = options)
    }

    @Test fun aFieldOpensTheCameraTheFormBuilderChose() {
        fun f(cfg: Map<String, Any?>) = `in`.carcid.vayu.core.forms.Field("p", "P", "photo", "", false, null, null, true, "edit", cfg)
        assertEquals(true, firstCameraIsBack(f(emptyMap())))                 // Back by default
        assertEquals(false, firstCameraIsBack(f(mapOf("camera" to "front"))))
        assertEquals(true, firstCameraIsBack(f(mapOf("camera" to "back"))))
        val oldSelfie = `in`.carcid.vayu.core.forms.Field("selfie", "Selfie at the car", "photo", "", true, null, null, true, "edit", emptyMap())
        assertEquals(false, firstCameraIsBack(oldSelfie))                    // saved before the setting: Front
    }

    @Test fun offlineShowsTheStripWithTheSavedTime() {
        show(JobsState(jobs, offline = true, syncedAt = "10:42"))
        compose.onNodeWithText("Offline · as of 10:42").assertIsDisplayed()
    }

    @Test fun jobDetailsMatchTheDesign() {
        show(JobsState(jobs, ready = setOf("2")))
        compose.onNodeWithText("Arjun Mehta").performClick()
        compose.onNodeWithText("DEMO-2").assertIsDisplayed()
        compose.onNodeWithText("Today, 3:30\u00A0pm").assertIsDisplayed()
        compose.onNodeWithText("Ready to work without signal").assertIsDisplayed()
        compose.onNodeWithText("Check in").assertIsDisplayed()                 // Start inspection comes after the check-in
        compose.onNode(isRoot()).captureRoboImage("src/test/screenshots/job_detail.png", roborazziOptions = options)
        compose.onNodeWithContentDescription("Back to My leads").performClick()
        compose.onNodeWithText("Today · 4").assertIsDisplayed()
    }

    @Test fun aScanOffersTheLongestRunsFirst() {
        assertEquals(listOf("MA3YPKCSKTJ273129", "MA3YPK"), scanCandidates(listOf("VIN: MA3YPKCSKTJ273129", "MA3YPK")).take(2))
        assertEquals(emptyList<String>(), scanCandidates(listOf("AB 12", "--")))
    }

    @Test fun aThemeChosenWithoutSignalIsKeptAndSentLater() {
        val server = FakeServer()
        val tokens = MemoryTokenStore()
        server.on("POST auth/login", """{"access":"A","refresh":"R"}""")
        server.on("GET auth/me", """{"id":3,"username":"ravi","name":"Ravi","role":"expert","must_change_password":false,"theme":"light"}""")
        server.on("POST devices/heartbeat", """{"min_app_version":1}""")
        server.on("GET sync/jobs", payload(job("2")).toString())
        val vm = AppViewModel(testGraph(server, tokens), "Test phone")
        // the app's logic alone (no screen): run the main thread until [done] or 5 s
        fun until(done: () -> Boolean) {
            val end = System.currentTimeMillis() + 5_000
            while (!done() && System.currentTimeMillis() < end) { org.robolectric.shadows.ShadowLooper.idleMainLooper(); Thread.sleep(20) }
            assertTrue("timed out; requests: ${server.requests.map { it.first }} me=${tokens.me()}", done())
        }
        until { vm.screen.value is `in`.carcid.vayu.ui.Screen.SignIn }
        vm.signIn("ravi", "pw")
        until { vm.screen.value is `in`.carcid.vayu.ui.Screen.Home && vm.jobs.state.value.jobs.isNotEmpty() && !vm.jobs.state.value.syncing }
        server.on("PATCH auth/me/profile", """{"detail":"down"}""", 503)                 // no signal
        vm.openProfile(); vm.setTheme("dark")
        until { server.bodiesOf("PATCH auth/me/profile").isNotEmpty() }
        assertEquals("dark", (vm.screen.value as `in`.carcid.vayu.ui.Screen.Profile).me.theme)   // the look changed at once
        assertEquals("true", tokens.me()!!["theme_pending"])
        server.on("PATCH auth/me/profile", """{"id":3,"username":"ravi","name":"Ravi","role":"expert","theme":"dark"}""")
        vm.closeProfile(); vm.jobs.sync()                                                  // signal back: sent with the next sync
        until { tokens.me()!!["theme_pending"] == "false" }
        assertTrue(server.bodiesOf("PATCH auth/me/profile").last().contains("dark"))
        server.stop()
    }

    @Test fun phoneStorageIsUnderAppSettingsInTheProfile() {
        var freed = 0
        compose.setContent {
            VayuTheme(ThemeMode.LIGHT) {
                `in`.carcid.vayu.ui.ProfileScreen(`in`.carcid.vayu.ui.Screen.Profile(me), {}, {}, {},
                    storage = { StorageInfo(18L shl 30, 300L shl 20, 2) { freed++; 300L shl 20 } })
            }
        }
        compose.onNodeWithText("App settings").performClick()
        compose.onNodeWithText("Phone storage").performClick()
        compose.onNodeWithText("Removes 300 MB of photos already sent.").assertIsDisplayed()
        compose.onNodeWithText("Free up").performClick()
        compose.onAllNodes(hasText("Free up"))[1].performClick()                        // confirm in the dialog
        assertEquals(1, freed)
        compose.onNodeWithText("Nothing to remove right now.").assertIsDisplayed()
    }

    /** A type with no check-in form: Start inspection on the lead, asked once, counts as the arrival too. */
    @Test fun theLeadShowsTheBookingAnswersAndNotTwiceWhatTheHeadingSays() {
        compose.setContent { VayuTheme(ThemeMode.LIGHT) {
            JobDetailScreen(j("7", "Neha Rao", "14:00").copy(details = listOf(Triple("customer_name", "Customer Name", "Neha Rao"),
                Triple("obd", "OBD Scanning", "Yes"), Triple("pending_amount", "Pending Amount", "₹500"))),
                ready = true, today = today, onBack = {}, onStart = {})
        } }
        compose.onNodeWithText("OBD Scanning").assertIsDisplayed()
        compose.onNodeWithText("₹500").assertIsDisplayed()
        assertEquals(1, compose.onAllNodes(hasText("Neha Rao")).fetchSemanticsNodes().size)
    }

    @Test fun withNoCheckInTheLeadStartsAfterOneQuestion() {
        var started: Boolean? = null
        compose.setContent { VayuTheme(ThemeMode.LIGHT) {
            JobDetailScreen(j("7", "Neha Rao", "14:00").copy(versions = mapOf("start" to null, "inspection" to 7)), ready = true, today = today,
                onBack = {}, onStart = { started = it }, now = { java.time.Instant.parse("2026-11-24T08:28:00Z") })
        } }
        compose.onNodeWithText("No check-in for this inspection. Tap Start when the customer and car are ready; it also counts as your arrival.").assertIsDisplayed()
        compose.onNodeWithText("Start inspection").performClick()
        compose.onNodeWithText("The inspection time starts now (1:58\u00A0pm). You can't undo this.").assertIsDisplayed()
        compose.onNodeWithText("Not yet").performClick()
        assertEquals(null, started)
        compose.onNodeWithText("Start inspection").performClick()
        compose.onNodeWithText("Start now").performClick()
        assertEquals(true, started)
    }

    /** My leads: checked in is its own word until Start inspection; then the start time shows. */
    @Test fun checkedInAndInProgressReadDifferently() {
        val waiting = j("9", "Arjun Mehta", "11:00", "in_progress").copy(arrivedAt = "2026-11-24T10:05:00+05:30")
        assertEquals("Checked in" to Tone.OK, statusOf(waiting))
        assertEquals("In progress" to Tone.INFO, statusOf(waiting.copy(beganAt = "2026-11-24T10:58:00+05:30")))
        val d = Draft("9", "DEMO-9", "Arjun Mehta", mapOf("start" to 1), "pdi", startedAt = "2026-11-24T10:05:00+05:30")
        assertEquals("Checked in" to Tone.OK, statusOf(j("9", "x", "11:00"), d))
        assertEquals("In progress" to Tone.INFO, statusOf(j("9", "x", "11:00"), d.copy(beganAt = "2026-11-24T10:58:00+05:30")))
        show(JobsState(listOf(waiting, jobs.first { it.id == "8" })))
        compose.onNodeWithText("Arrived 10:05\u00A0am · not started").assertIsDisplayed()
        compose.onNodeWithText("Started 11:04\u00A0am").assertIsDisplayed()
    }

    @Test fun labelsAndTabs() {
        assertEquals("+91 98765 00000", phoneLabel("+919876500000")); assertEquals("0201234", phoneLabel("0201234"))
        assertEquals("3:30\u00A0pm", time12("15:30")); assertEquals("12:05\u00A0pm", time12("12:05")); assertEquals("12:00\u00A0am", time12("00:00"))
        assertEquals("Tomorrow", dayLabel("2026-11-25", today)); assertEquals("Mon 30 Nov", dayLabel("2026-11-30", today))
        assertEquals(JobTab.TODAY, tabOf(j("1", "x", "09:00", date = "2026-11-20"), today))     // overdue
        // cancelled while the expert holds unsent work: stays with today's until sent or discarded
        val gone = j("2", "x", "09:00", stage = "cancelled")
        val work = `in`.carcid.vayu.core.draft.Draft("2", "DEMO-2", "x", emptyMap(), "pdi")
        assertEquals(JobTab.TODAY, tabOf(gone, today, work))
        assertEquals(JobTab.DONE, tabOf(gone, today, work.copy(submitSent = true)))
        assertEquals(JobTab.DONE, tabOf(gone, today))
        assertEquals("Reassigned" to Tone.BAD, statusOf(j("1", "x", "09:00").copy(assignedToMe = false)))
    }

    @Test fun signingInDownloadsJobsAndTheyStayWhenSignalDrops() = signInThen(revoke = false)

    @Test fun aPhoneSignedOutByTheServerForgetsItsJobs() = signInThen(revoke = true)

    private fun signInThen(revoke: Boolean) {
        val server = FakeServer()
        val dir = Files.createTempDirectory("vayu").toFile()
        val file = File(dir, "jobs-3.json")
        server.on("POST auth/login", """{"access":"A","refresh":"R"}""")
        server.on("GET auth/me", """{"id":3,"username":"ravi","name":"Ravi","role":"expert","must_change_password":false,"theme":"light"}""")
        server.on("POST devices/heartbeat", """{"min_app_version":1}""")
        server.on("GET sync/jobs", payload(job("2"), forms = """{"7":{"pages":[]}}""").toString())
        val vm = AppViewModel(testGraph(server, root = dir), "Test phone")
        compose.setContent { `in`.carcid.vayu.AppRoot(vm) }
        compose.onNodeWithContentDescription("Username").performTextInput("ravi")
        compose.onNodeWithContentDescription("Password").performTextInput("pw")
        compose.onNode(hasText("Sign in") and androidx.compose.ui.test.hasClickAction()).performClick()
        compose.waitUntil(5_000) { compose.onAllNodes(hasText("Arjun Mehta")).fetchSemanticsNodes().isNotEmpty() }
        if (revoke) {
            server.on("GET sync/jobs", """{"code":"DEVICE_REVOKED","detail":"Signed out."}""", 401)
            compose.onNode(androidx.compose.ui.test.hasContentDescription("Refresh", substring = true)).performClick()
            compose.waitUntil(5_000) { compose.onAllNodes(hasText("Welcome back", substring = true)).fetchSemanticsNodes().isNotEmpty() }
            assertEquals(false, file.exists())                          // nothing of theirs stays on the phone
        } else {
            server.on("GET sync/jobs", """{"detail":"Server error"}""", 502)   // server down: same as no signal
            compose.onNode(androidx.compose.ui.test.hasContentDescription("Refresh", substring = true)).performClick()
            compose.waitUntil(5_000) { compose.onAllNodes(hasText("Offline", substring = true)).fetchSemanticsNodes().isNotEmpty() }
            compose.onNodeWithText("Arjun Mehta").assertIsDisplayed()
        }
        server.stop()
    }

    @Test fun reopeningWithTheServerDownStillShowsTheSavedJobs() {
        val server = FakeServer()
        val dir = Files.createTempDirectory("vayu").toFile()
        JobStore(File(dir, "jobs-3.json")).apply(payload(job("2")), 0)
        val tokens = MemoryTokenStore().apply {
            save("A", "R")
            saveMe(mapOf("id" to "3", "username" to "ravi", "name" to "Ravi", "role" to "expert", "theme" to "light", "must_change" to "false"))
        }
        server.on("GET auth/me", """{"detail":"Bad gateway"}""", 502)
        val vm = AppViewModel(testGraph(server, tokens, dir), "Test phone")
        compose.setContent { `in`.carcid.vayu.AppRoot(vm) }
        compose.waitUntil(5_000) { compose.onAllNodes(hasText("Arjun Mehta")).fetchSemanticsNodes().isNotEmpty() }
        server.stop()
    }

    @Test fun aDraftOfALeadThatLeftTheListIsInUploadsToSendOrDiscard() {
        val gone = "00000000-0000-0000-0000-000000000009"
        val d = `in`.carcid.vayu.core.draft.Draft(gone, "DEMO-9", "Ravi Kumar", mapOf("inspection" to 7), "pdi",
            startedAt = "2026-11-22T10:00:00+05:30", startSent = true)
        var sent: String? = null
        compose.setContent {
            VayuTheme(ThemeMode.LIGHT) {
                ExpertHome(me, JobsState(jobs), today, {}, {}, ExpertExtras(drafts = mapOf(gone to d), listed = jobs.map { it.id }.toSet(),
                    onSend = { sent = it }))
            }
        }
        compose.onNodeWithText("Uploads").performClick()
        compose.onNodeWithText("1 lead not sent yet · 0 files").assertIsDisplayed()       // what sign-out waits for
        compose.onNodeWithText("Ravi Kumar · No longer on your list · send or discard it").performClick()
        compose.onNode(isRoot()).captureRoboImage("src/test/screenshots/uploads_left_the_list.png", roborazziOptions = options)
        compose.onNodeWithText("Send").performClick()
        compose.onNode(hasText("Send") and androidx.compose.ui.test.hasClickAction() and androidx.compose.ui.test.hasAnyAncestor(androidx.compose.ui.test.isDialog())).performClick()
        assertEquals(gone, sent)
    }

    @Test fun aRefusedFileSaysWhyAndCanBeRemoved() {
        val f = `in`.carcid.vayu.core.draft.LocalFile("f1", "inspection", "walk_video", "video", "", "video/webm", "gallery", 9, "",
            "Walk-around video 1", error = "video/webm is not allowed for a video.", refused = true)
        val d = `in`.carcid.vayu.core.draft.Draft(jobs[0].id, jobs[0].bookingId, jobs[0].customer, mapOf("inspection" to 7), "pdi",
            submittedAt = "2026-11-24T16:00:00+05:30", submitSent = true, files = listOf(f))
        var removed: String? = null
        compose.setContent {
            VayuTheme(ThemeMode.LIGHT) {
                ExpertHome(me, JobsState(jobs), today, {}, {}, ExpertExtras(drafts = mapOf(d.bookingId to d), listed = jobs.map { it.id }.toSet(),
                    onRemoveFile = { _, x -> removed = x.id }))
            }
        }
        compose.onNodeWithText("Uploads").performClick()
        compose.onNodeWithText("${d.customer} · 1 need you").performClick()
        compose.onNodeWithText("video/webm is not allowed for a video.").assertIsDisplayed()
        compose.onNodeWithText("Remove").performClick()
        assertEquals("f1", removed)
    }
}
