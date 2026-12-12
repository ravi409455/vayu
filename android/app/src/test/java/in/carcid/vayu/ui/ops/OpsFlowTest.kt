package `in`.carcid.vayu.ui.ops

import androidx.compose.foundation.background
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.layout.padding
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsFocused
import androidx.compose.ui.test.assertIsNotFocused
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isEnabled
import androidx.compose.ui.test.isRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.runtime.setValue
import androidx.compose.runtime.getValue
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onLast
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performTextReplacement
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.printToString
import com.github.takahirom.roborazzi.RoborazziOptions
import com.github.takahirom.roborazzi.captureRoboImage
import `in`.carcid.vayu.core.api.Api
import `in`.carcid.vayu.core.api.FakeServer
import `in`.carcid.vayu.core.api.Me
import `in`.carcid.vayu.core.auth.MemoryTokenStore
import `in`.carcid.vayu.core.forms.Fixtures
import `in`.carcid.vayu.core.ops.OpsData
import `in`.carcid.vayu.ui.theme.ThemeMode
import `in`.carcid.vayu.ui.theme.VayuTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.nio.file.Files
import java.time.LocalDate

private const val B4 = "00000000-0000-0000-0000-000000000004"
private const val B8 = "00000000-0000-0000-0000-000000000008"
private const val B14 = "00000000-0000-0000-0000-000000000014"
private const val TODAY = "2026-11-24"

private fun booking(id: String, code: String, name: String, time: String, stage: String, expert: Int?, conflict: String = "",
                    // checked in at 10:05; Start inspection tapped at 10:10 unless [began] is false
                    began: Boolean = true) = """
  {"id":"$id","booking_id":"$code","stage":"$stage","inspection_type":"pdi","assigned_expert":${expert ?: "null"},"row_version":3,
   "arrived_at":${if (stage in setOf("in_progress", "submitted", "completed")) "\"${TODAY}T10:05:00+05:30\"" else "null"},
   "began_at":${if (began && stage in setOf("in_progress", "submitted", "completed")) "\"${TODAY}T10:10:00+05:30\"" else "null"},
   "conflict":"$conflict","alerts":[],"answers":{"customer_name":"$name","customer_phone":"+919876500014","address":"$code demo street",
   "city":"delhi","car_make_model":"nexon","inspection_date":"$TODAY","inspection_time":"$time"}}"""

/** The phone's photos: every file is a JPEG. */
class Photos : android.content.ContentProvider() {
    override fun onCreate() = true
    override fun getType(uri: android.net.Uri) = "image/jpeg"
    override fun query(uri: android.net.Uri, p: Array<String>?, s: String?, a: Array<String>?, o: String?): android.database.Cursor? = null
    override fun insert(uri: android.net.Uri, v: android.content.ContentValues?): android.net.Uri? = null
    override fun delete(uri: android.net.Uri, s: String?, a: Array<String>?) = 0
    override fun update(uri: android.net.Uri, v: android.content.ContentValues?, s: String?, a: Array<String>?) = 0
}

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w390dp-h844dp-xxhdpi", sdk = [34])
class OpsFlowTest {
    @get:Rule val compose = createComposeRule()
    private val options = RoborazziOptions(compareOptions = RoborazziOptions.CompareOptions(changeThreshold = 0.01F))
    private val server = FakeServer()
    // a fixed clock: "Offline · as of 10:42" must read the same on every run
    private val data = OpsData(Api(server.url, MemoryTokenStore().apply { save("A", "R") }), Files.createTempDirectory("ops").toFile(),
        clock = { java.time.LocalDateTime.of(2026, 11, 24, 10, 42).atZone(java.time.ZoneId.systemDefault()).toInstant().toEpochMilli() })
    private val me = Me(5, "priya", "Priya Ops", "ops", false, "light",
        setOf("bookings.view", "bookings.assign", "bookings.edit", "bookings.create", "bookings.cancel", "bookings.reschedule",
            "bookings.force_release", "submissions.edit", "media.manage", "media.download", "ratings.override", "reports.view",
            "dashboards.view", "dashboards.export", "bookings.review_timing"))

    private val day = listOf(
        booking(B4, "DEMO-4", "Rohit Sharma", "13:00", "draft", null),
        booking(B8, "DEMO-8", "Farhan Ali", "11:00", "in_progress", 3),
        booking(B14, "DEMO-14", "Manoj Pillai", "15:00", "submitted", 4, conflict = "TWO_EXPERTS"),
        booking("00000000-0000-0000-0000-000000000006", "DEMO-6", "Vikram Singh", "09:00", "completed", 4),
        booking("00000000-0000-0000-0000-000000000002", "DEMO-2", "Arjun Mehta", "15:30", "assigned", 3),
    )

    init {
        server.on("GET bookings", """{"count":${day.size},"results":[${day.joinToString(",")}]}""")
        server.on("GET users", """{"count":3,"results":[{"id":3,"username":"ravi","name":"Ravi Expert","role":"expert","is_active":true},
            {"id":4,"username":"meera","name":"Meera Expert","role":"expert","is_active":true},{"id":5,"username":"priya","name":"Priya Ops","role":"ops","is_active":true}]}""")
        server.on("GET master-lists/city/items", """[{"key":"delhi","label":"Delhi"}]""")
        server.on("GET master-lists/car_make_model/items", """[{"key":"nexon","label":"Tata Nexon"}]""")
        server.on("GET inspection-types", """[{"key":"pdi","label":"PDI","available":true}]""")
        server.on("GET problems/stuck-uploads", "[]")
        server.on("GET problems/reports", "[]")
        server.on("GET bookings/$B14", day[2])
        server.on("GET bookings/$B14/inspections", """[
            {"id":"aaaaaaaa-0000-0000-0000-000000000001","expert":4,"status":"submitted","submitted_at":"2026-11-24T10:40:00Z","created_at":"2026-11-24T09:00:00Z",
             "row_version":2,"form_version":7,"start_version":null,"end_version":null,"overrides":{},
             "scores":{"overall":{"word":"good","suggested_word":"good"},"ratings":{},"derived":{"seal":true},
               "key_checks":{"fuel":{"auto":"Petrol · Manual","value":"Petrol · Manual","edited":false},
                             "accident":{"auto":"None seen","value":"Front bumper repainted","edited":true}}},
             "answers":{"inspection":{"chassis_no":"MA3","odometer":12400,"bonnet":"ok","door":"ok"},"start":{},"end":{}}},
            {"id":"aaaaaaaa-0000-0000-0000-000000000002","expert":3,"status":"submitted","submitted_at":"2026-11-24T10:05:00Z","created_at":"2026-11-24T09:05:00Z",
             "row_version":1,"form_version":7,"start_version":null,"end_version":null,"overrides":{},"scores":{},"answers":{"inspection":{"chassis_no":"MA3"}}}]""")
        server.on("GET bookings/$B14/media", "[]")
        server.on("GET bookings/$B14/report", """{"code":"NO_REPORT","detail":"No report has been generated yet."}""", 404)
        server.on("GET form-versions/7", Fixtures.INSPECTION.replaceFirst("{\"id\":7,",
            "{\"id\":7,\"key_checks\":[{\"key\":\"fuel\",\"label\":\"Fuel and gearbox\",\"type\":\"linked\"},{\"key\":\"accident\",\"label\":\"Accident history\",\"type\":\"text\"}],"))
        // the real server's shape: {"rows": [...]}
        server.on("GET dashboards/volume", """{"rows":[{"period":"2026-W46","key":"pdi","count":12},{"period":"2026-W47","key":"pdi","count":10},
            {"period":"2026-W48","key":"pdi","count":14},{"period":"2026-W48","key":"ev","count":4}]}""")
        server.on("POST bookings/$B4/assign", "{}")
    }

    private val zone: java.util.TimeZone = java.util.TimeZone.getDefault()
    // times on screen ("Arrived 10:05 am") read the same on every machine
    @org.junit.Before fun india() = java.util.TimeZone.setDefault(java.util.TimeZone.getTimeZone("Asia/Kolkata"))
    @After fun stop() { server.stop(); java.util.TimeZone.setDefault(zone) }

    private fun show(theme: ThemeMode = ThemeMode.LIGHT, user: Me = me) = compose.setContent {
        VayuTheme(theme) { OpsHome(user, data, { LocalDate.parse(TODAY) }, onProfile = {}) }
    }

    // 15 s: the first test in a cold test JVM loads much slower than the rest
    /** A button whose words follow a tap just made ("Done · 1 chosen"): wait until it says so, then tap it. */
    private fun tapWhenShown(text: String) {
        waitFor(text)
        compose.onNodeWithText(text).performClick()
    }

    private fun waitFor(text: String) = compose.waitUntil(15_000) { compose.onAllNodes(hasText(text, substring = true)).fetchSemanticsNodes().isNotEmpty() }
    private fun shot(name: String) { settled(); compose.onNode(isRoot()).captureRoboImage("src/test/screenshots/$name.png", roborazziOptions = options) }

    /**
     * The screen as it stays. Each part of an Ops screen loads on its own (produceState on IO threads,
     * which waitForIdle doesn't wait for), so a picture taken too early catches a part still loading:
     * wait until no request has reached the server and nothing on screen has changed for half a second.
     */
    private fun settled() {
        var last = ""; var since = System.currentTimeMillis()
        compose.waitUntil(10_000) {
            val now = server.requests.size.toString() + compose.onNode(isRoot()).printToString(Int.MAX_VALUE)
            if (now != last) { last = now; since = System.currentTimeMillis() }
            System.currentTimeMillis() - since >= 500
        }
    }

    /** The save bar completed: the change reached the server. */
    private fun savedBar() = compose.waitUntil(5_000) {
        compose.onAllNodes(androidx.compose.ui.test.SemanticsMatcher.expectValue(
            androidx.compose.ui.semantics.SemanticsProperties.StateDescription, "Saved")).fetchSemanticsNodes().isNotEmpty()
    }

    /** Let the pause before a save-as-you-go save pass (the main looper is paused in these tests). */
    private fun afterPause() {
        compose.waitForIdle()
        org.robolectric.Shadows.shadowOf(android.os.Looper.getMainLooper()).idleFor(java.time.Duration.ofMillis(AutoSave.TYPED_AFTER_MS + 50))
    }

    @Test fun todayShowsTheDayUnassignedAndExperts() {
        show()
        waitFor("of 5 completed")
        compose.onNodeWithText("UNASSIGNED · 1").assertIsDisplayed()
        compose.onNodeWithText("Rohit Sharma").assertIsDisplayed()
        waitFor("Meera Expert")
        compose.onNode(hasText("Ravi Expert", substring = true)).performClick()          // expand: their jobs
        compose.onNodeWithText("Arjun Mehta").assertIsDisplayed()
        compose.onNodeWithText("3:30\u00A0pm").assertIsDisplayed()                       // the same 12-hour times as "Next at"
        shot("ops_today")
    }

    @Test fun aDeniedBookingShowsAChipWhoseSheetSaysWhyAndOffersCallAndAssign() {
        // Ravi denied DEMO-4 at 12:20 (40 min before 13:00), with a reason
        val denied = day[0].replaceFirst("\"conflict\"", "\"last_deny\":{\"by\":{\"id\":3,\"name\":\"Ravi Expert\"},\"at\":\"${TODAY}T12:20:00+05:30\"," +
            "\"reason\":\"Bike puncture, can't reach in time.\",\"voice\":null},\"conflict\"")
        server.on("GET bookings", """{"count":${day.size},"results":[${(listOf(denied) + day.drop(1)).joinToString(",")}]}""")
        server.on("GET bookings/$B4", denied)
        server.on("GET bookings/$B4/inspections", "[]")
        server.on("GET bookings/$B4/media", "[]")
        server.on("GET users", """{"count":1,"results":[{"id":3,"username":"ravi","name":"Ravi Expert","role":"expert","is_active":true,"phone":"+919876500003"}]}""")
        show()
        waitFor("of 5 completed")
        compose.onNodeWithText("Bike puncture", substring = true).assertDoesNotExist()      // the row shows only the chip
        compose.onNodeWithText("Denied").performClick()
        waitFor("Ravi Expert denied")
        // the sheet slides up: on CI's slower machines its lower rows are not on screen yet at once
        compose.waitUntil(5_000) { runCatching { compose.onNodeWithText("Call Ravi").assertIsDisplayed() }.isSuccess }
        compose.onNodeWithText("40 min before the visit", substring = true).assertIsDisplayed()
        compose.onNodeWithText("Bike puncture, can't reach in time.").assertIsDisplayed()
        compose.onNodeWithText("Call Ravi").assertIsDisplayed()
        compose.onAllNodesWithText("Assign").onLast().performClick()                       // the sheet's own Assign (the row has one too)
        waitFor("Cancel")                                                                   // the Assign sheet
    }

    @Test fun backOnBookingsOrDashboardGoesToTodayFirst() {
        show()
        waitFor("of 5 completed")
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai")
        androidx.test.espresso.Espresso.pressBack()
        waitFor("of 5 completed")
        compose.onNodeWithText("UNASSIGNED · 1").assertIsDisplayed()
    }

    /** Android review High 5 (2026-12-11): a booking on both pages (the list moved between loads) is
     *  shown once; it used to crash the list (two rows with one key). */
    @Test fun showMoreShowsABookingOnBothPagesOnce() {
        // every page answers the same rows: all of page 2 repeats page 1
        server.on("GET bookings", """{"count":${day.size + 5},"results":[${day.joinToString(",")}]}""")
        show()
        waitFor("of 5 completed")
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai")
        compose.onNode(androidx.compose.ui.test.hasScrollToNodeAction()).performScrollToNode(hasText("Show more", substring = true))
        compose.onNode(hasText("Show more", substring = true)).performClick()
        compose.waitForIdle()
        compose.onAllNodesWithText("Manoj Pillai").assertCountEquals(1)
    }

    @Test fun theOpenBookingComesBackAfterAndroidClosedTheApp() {
        val restore = androidx.compose.ui.test.junit4.StateRestorationTester(compose)
        restore.setContent { VayuTheme(ThemeMode.LIGHT) { OpsHome(me, data, { LocalDate.parse(TODAY) }, onProfile = {}) } }
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("2 Key Checks")
        restore.emulateSavedInstanceStateRestore()
        waitFor("2 Key Checks")                          // still on DEMO-14, not back on Today
    }

    /** F-223: signing an expert's phone out is offered only to someone whose role has the permission (off for Ops by default). */
    @Test fun signingAPhoneOutFollowsThePermission() {
        val allowed = androidx.compose.runtime.mutableStateOf(false)
        compose.setContent { VayuTheme(ThemeMode.LIGHT) {
            OpsHome(if (allowed.value) me.copy(permissions = me.permissions + "users.sign_out_devices") else me, data, { LocalDate.parse(TODAY) }, onProfile = {})
        } }
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("2 Key Checks")
        compose.onNodeWithContentDescription("More actions").performClick()
        compose.onNodeWithText("Sign out the expert's phone").assertDoesNotExist()
        androidx.test.espresso.Espresso.pressBack()
        allowed.value = true
        compose.onNodeWithContentDescription("More actions").performClick()
        compose.onNodeWithText("Sign out the expert's phone").assertExists()
    }

    /** Beta #19: a half-done inspection is read-only until Ops take it over from the ⋮ menu; then Give back and Complete. */
    @Test fun aHalfDoneInspectionIsTakenOverFromTheMenu() {
        fun draft(takenOver: Boolean) = """[{"id":"aaaaaaaa-0000-0000-0000-000000000008","expert":3,"status":"draft","submitted_at":null,"created_at":"2026-11-24T09:00:00Z",
            "row_version":2,"form_version":7,"start_version":null,"end_version":null,"overrides":{},"scores":{},"progress_at":"2026-11-24T10:30:00+05:30",
            "taken_over_at":${if (takenOver) "\"2026-11-24T10:40:00+05:30\"" else "null"},"answers":{"inspection":{"chassis_no":"MA3","odometer":12400},"start":{},"end":{}}}]"""
        server.on("GET bookings/$B8", day[1])
        server.on("GET bookings/$B8/inspections", draft(false))
        server.on("GET bookings/$B8/media", "[]")
        server.on("GET bookings/$B8/report", """{"code":"NO_REPORT","detail":"No report has been generated yet."}""", 404)
        server.on("POST bookings/$B8/take-over", day[1])
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Farhan Ali"); compose.onNodeWithText("Farhan Ali").performClick()
        waitFor("Farhan Ali")
        compose.onNodeWithContentDescription("More actions").performClick()
        compose.onNodeWithText("Complete inspection").assertDoesNotExist()
        compose.onNodeWithText("Take over").performClick()
        compose.onNodeWithText("Last copy from Ravi Expert's phone", substring = true).assertExists()
        server.on("GET bookings/$B8/inspections", draft(true))
        compose.onAllNodes(hasText("Take over")).onLast().performClick()
        compose.waitUntil(5_000) { server.requests.any { it.first.startsWith("POST") && it.first.contains("bookings/$B8/take-over") } }
        waitFor("Taken over")
        compose.onNodeWithContentDescription("More actions").performClick()
        waitFor("Give back")                           // the menu follows the reload that came with the toast
        compose.onNodeWithText("Complete inspection").assertExists()
        compose.onNodeWithText("Take over").assertDoesNotExist()
    }

    private val B6 = "00000000-0000-0000-0000-000000000006"
    private fun report(outOfDate: Boolean, allowed: Boolean, reason: String? = null) =
        """{"revision":2,"status":"ready","updating":false,"out_of_date":$outOfDate,
            "regenerate":{"allowed":$allowed,"reason":${reason?.let { "\"$it\"" } ?: "null"}},
            "generated_at":"2026-11-24T09:30:00+05:30","error":"","verify_url":"https://verify.example/x","url":"/api/v1/bookings/$B6/report/download"}"""
    private fun showReport() = compose.setContent { VayuTheme(ThemeMode.LIGHT) {
        val env = OpsEnv(me.copy(permissions = me.permissions + "submissions.edit"), data, Labels(), { LocalDate.parse(TODAY) }, 0, {}, {})
        // the app's background, not the test window's default (it changed with the library upgrade)
        androidx.compose.foundation.layout.Column(androidx.compose.ui.Modifier.background(`in`.carcid.vayu.ui.theme.Vayu.colors.bg).padding(20.dp)) {
            ReportCard(env, B6, Bk(Json.parseToJsonElement(day[3]).jsonObject))
        }
    } }

    /** Ops pass on the PDF only: the check link is printed in it, so the card has no button for it; one row of buttons. */
    @Test fun theReportCardHasOpenShareAndRegenerateInOneRow() {
        server.on("GET bookings/$B6/report", report(outOfDate = false, allowed = true))
        showReport()
        waitFor("Ready")
        compose.onNodeWithText("Open").assertExists()
        compose.onNodeWithText("Share").assertExists()
        compose.onNodeWithText("Check link").assertDoesNotExist()
        // the three buttons share one row, to save space
        val tops = listOf("Open", "Share", "Regenerate").map { compose.onNodeWithText(it).fetchSemanticsNode().boundsInRoot.top }
        assertEquals(1, tops.distinct().size)
    }

    /** F-219: a report out of date says so, and one tap on Regenerate sends one request, then shows the new state. */
    @Test fun anOutOfDateReportIsRegeneratedWithOneTap() {
        server.on("GET bookings/$B6/report", report(outOfDate = true, allowed = true))
        server.on("POST bookings/$B6/report/regenerate", "", 202)
        showReport()
        waitFor("Out of date")
        shot("ops_report_out_of_date")
        server.on("GET bookings/$B6/report", report(outOfDate = false, allowed = false, reason = "The report is being made.").replace("\"updating\":false", "\"updating\":true"))
        compose.onNodeWithText("Regenerate").performClick()
        compose.onAllNodes(hasText("Regenerate") or hasText("Making")).onLast().performClick()   // a second tap while sending does nothing
        compose.waitUntil(5_000) { server.bodiesOf("POST bookings/$B6/report/regenerate").isNotEmpty() }
        waitFor("Updating the PDF…")
        waitFor("Usually about 7 seconds")
        assertEquals(1, server.bodiesOf("POST bookings/$B6/report/regenerate").size)
    }

    /** Beta round 2, point 1: "Out of date" is a button; the sheet lists what changed since. */
    @Test fun outOfDateShowsWhatChangedSinceThePdf() {
        server.on("GET bookings/$B6/report", report(outOfDate = true, allowed = true).replaceFirst("{", """{"changes":[
            {"part":"Wrap-up","label":"Payment taken","old":"No","new":"Yes","note":null,"by":"Vikrant","at":"${TODAY}T15:10:00+05:30"},
            {"part":"Inspection","label":"Front bumper","old":null,"new":null,"note":"file added","by":"Vikrant","at":"${TODAY}T15:00:00+05:30"}],"""))
        server.on("POST bookings/$B6/report/regenerate", "", 202)
        showReport()
        waitFor("Out of date ›")
        compose.onNodeWithText("Out of date ›").performClick()
        waitFor("2 changes since it was made")
        compose.onNodeWithText("Payment taken").assertIsDisplayed()
        compose.onNodeWithText("No → Yes").assertIsDisplayed()
        compose.onNodeWithText("file added").assertIsDisplayed()
        compose.waitForIdle(); com.github.takahirom.roborazzi.captureScreenRoboImage("src/test/screenshots/ops_report_changes.png", roborazziOptions = options)   // the sheet over the card
        // the sheet's own button (the card's is under the sheet, so a tap there goes nowhere)
        compose.onNode(hasText("Regenerate") and androidx.compose.ui.test.hasAnyAncestor(androidx.compose.ui.test.isDialog()))
            .performSemanticsAction(androidx.compose.ui.semantics.SemanticsActions.OnClick)
        compose.waitForIdle()
        compose.waitUntil(5_000) { server.bodiesOf("POST bookings/$B6/report/regenerate").isNotEmpty() }
    }

    @Test fun regenerateSaysWhyWhenItCantBePressed() {
        server.on("GET bookings/$B6/report", report(outOfDate = true, allowed = false, reason = "Choose which inspection counts first."))
        showReport()
        waitFor("Choose which inspection counts first.")
        compose.onNodeWithText("Regenerate").assertIsNotEnabled()
    }

    @Test fun needsYouListsAReportOutOfDate() {
        server.on("GET problems/reports", """[{"booking":"$B6","booking_id":"DEMO-6","status":"ready","error":"","problem":"out_of_date","out_of_date_since":"${TODAY}T10:05:00+05:30","at":"${TODAY}T10:05:00+05:30"},
            {"booking":"$B14","booking_id":"DEMO-14","status":"failed","error":"Renderer crashed","problem":"failed","out_of_date_since":null,"at":"${TODAY}T09:15:00+05:30"}]""")
        server.on("GET bookings", """{"count":0,"results":[]}""")                     // nothing else needs Ops
        show()
        compose.waitUntil(5_000) { compose.onAllNodes(androidx.compose.ui.test.hasContentDescription("Notifications, ", substring = true)).fetchSemanticsNodes().isNotEmpty() }
        compose.onNode(androidx.compose.ui.test.hasContentDescription("Notifications, ", substring = true)).performClick()
        waitFor("Report out of date for DEMO-6")
        waitFor("TODAY")                                                          // grouped by the day it went wrong
        // when it went wrong, on this machine's clock (CI runs on UTC)
        fun clock(iso: String) = `in`.carcid.vayu.ui.clockOf(java.time.OffsetDateTime.parse(iso).atZoneSameInstant(java.time.ZoneId.systemDefault()))
        waitFor(clock("${TODAY}T10:05:00+05:30"))
        waitFor("Report failed for DEMO-14")                                      // a failed row stays a failure
        waitFor(clock("${TODAY}T09:15:00+05:30"))
    }

    /** F-222: a booking whose phone time wasn't checked says so, and Needs you lists this week's ones. */
    @Test fun anUnverifiedTimeIsShownOnTheBookingAndInNeedsYou() {
        val marked = day[2].replace("\"alerts\":[]", "\"alerts\":[],\"unverified_time\":true")
        server.on("GET bookings", """{"count":1,"results":[$marked]}""")
        server.on("GET bookings/$B14", marked)
        show()
        compose.waitUntil(15_000) { server.queries.any { "problem=unverified_time" in it && "date_from=2026-11-18" in it && "date_to=$TODAY" in it } }
        compose.waitUntil(15_000) { compose.onAllNodes(androidx.compose.ui.test.hasContentDescription("Notifications, ", substring = true)).fetchSemanticsNodes().isNotEmpty() }
        compose.onNode(androidx.compose.ui.test.hasContentDescription("Notifications, ", substring = true)).performClick()
        waitFor("DEMO-14: time not verified")
        compose.onNodeWithText("DEMO-14: time not verified").performClick()
        waitFor("Time not verified")
    }

    /** Today's filters are one line: a Status chip that opens the day's statuses with their counts; several can be ticked, like Experts. */
    @Test fun todayStatusChipNarrowsTheDayToSeveralStatuses() {
        show()
        waitFor("of 5 completed")
        compose.onNodeWithContentDescription("Status: any").performClick()
        compose.onNodeWithText("Unassigned · 1").assertExists()                       // each status says how many today
        compose.onNodeWithText("In progress · 1").performClick()
        tapWhenShown("Done · 1 chosen")
        compose.waitUntil(5_000) { compose.onAllNodes(hasText("Rohit Sharma")).fetchSemanticsNodes().isEmpty() }   // unassigned hidden
        waitFor("Ravi Expert")                       // the list reloads after the chip: wait for the row
        compose.onNode(hasText("Ravi Expert", substring = true)).performClick()
        waitFor("Farhan Ali")                                                           // in progress
        assertTrue(compose.onAllNodes(hasText("Arjun Mehta")).fetchSemanticsNodes().isEmpty())   // assigned: not listed
        assertTrue(compose.onAllNodes(hasText("Meera Expert")).fetchSemanticsNodes().isEmpty())  // nothing in progress
        shot("ops_today_in_progress")
        compose.onNodeWithContentDescription("Status: In progress").performClick()
        compose.onNodeWithText("Unassigned · 1").performClick()                        // a second status on top
        tapWhenShown("Done · 2 chosen")
        waitFor("Rohit Sharma")                                                         // unassigned is back
        waitFor("Farhan Ali")                                                           // in progress still there
        assertTrue(compose.onAllNodes(hasText("Arjun Mehta")).fetchSemanticsNodes().isEmpty())   // assigned: still not listed
        compose.onNodeWithContentDescription("Status: 2 chosen").performClick()
        compose.onNodeWithText("Any status").performClick()
        waitFor("Meera Expert")                                                         // everything again
    }

    /** A list the server refuses says why, instead of "Loading…" for ever (seen on the phone with a stale server). */
    @Test fun aRefusedBookingsListSaysWhy() {
        server.on("GET bookings", """{"expert":"Use a user id."}""", 400)     // refused from the start: no earlier copy to show
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Use a user id.")
        assertEquals(0, compose.onAllNodes(hasText("Loading…")).fetchSemanticsNodes().size)
    }

    @Test fun todayExpertsChipKeepsOnlyTheChosenExperts() {
        show()
        waitFor("of 5 completed")
        compose.onNodeWithContentDescription("Experts: any").performClick()
        // the sheet's rows come from the experts list, which loads on its own: wait for the row (exact words: not the list's)
        compose.waitUntil(15_000) { compose.onAllNodes(hasText("Ravi Expert")).fetchSemanticsNodes().isNotEmpty() }
        compose.onAllNodes(hasText("Ravi Expert")).onLast().performClick()             // the row in the sheet, over the list
        tapWhenShown("Done · 1 chosen")
        compose.waitUntil(5_000) { compose.onAllNodes(hasText("Meera Expert")).fetchSemanticsNodes().isEmpty() }
        assertTrue(compose.onAllNodes(hasText("Rohit Sharma")).fetchSemanticsNodes().isEmpty())   // nobody's yet: not this expert's
        compose.onNodeWithContentDescription("Experts: 1 chosen").assertIsDisplayed()
        compose.onNode(hasText("Ravi Expert", substring = true)).assertExists()
        // the two chips together can leave nothing: the screen says so and one tap shows the whole day again
        compose.onNodeWithContentDescription("Status: any").performClick()
        compose.onNodeWithText("Completed · 1").performClick()
        tapWhenShown("Done · 1 chosen")
        waitFor("No bookings today match these filters.")
        compose.onNodeWithText("Show all").performClick()
        waitFor("Meera Expert")
    }

    @Test fun quickFiltersAndTheFilterViewAreOneChoice() {
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Showing 5 · Today")
        assertTrue(server.queries.any { it.startsWith("date_from=$TODAY&date_to=$TODAY&order=schedule") })   // today by default
        // Status takes several, like Experts: tick two, Done
        compose.onNodeWithContentDescription("Status: any").performClick()
        compose.onAllNodes(hasText("Assigned")).onLast().performClick()               // the sheet, over the list
        compose.onAllNodes(hasText("In progress")).onLast().performClick()
        tapWhenShown("Done · 2 chosen")
        waitFor("Today · 2 statuses")
        compose.waitUntil(5_000) { server.queries.any { "stage=assigned,in_progress" in it } }
        compose.onNodeWithContentDescription("Status: 2 chosen").performClick()
        compose.onAllNodes(hasText("In progress")).onLast().performClick()            // untick: one status reads as its word
        tapWhenShown("Done · 1 chosen")
        waitFor("Today · Assigned")
        compose.waitUntil(5_000) { server.queries.any { "stage=assigned&" in "$it&" } }
        compose.onNodeWithContentDescription("Experts: any").performClick()
        compose.onNodeWithText("Ravi Expert").performClick()
        compose.onNodeWithText("Meera Expert").performClick()
        tapWhenShown("Done · 2 chosen")
        // what the person sees first, then the request: under Robolectric with Compose 1.11 the list
        // behind a closed sheet redraws only once the screen is read (on a phone the request leaves in
        // 0.2-0.4 s, checked 15 times on the OnePlus)
        waitFor("Today · Assigned · 2 experts")
        compose.waitUntil(5_000) { server.queries.any { "stage=assigned" in it && "expert=3,4" in it } }
        compose.onNodeWithContentDescription("All filters, 2 on").assertIsDisplayed()
        shot("ops_bookings_quick")
        // the Filter view starts from the same choices
        compose.onNodeWithContentDescription("All filters, 2 on").performClick()
        compose.onAllNodes(androidx.compose.ui.test.hasContentDescription("Status: Assigned")).onLast().assertIsDisplayed()   // the sheet's box
        compose.onNodeWithContentDescription("Experts: Ravi Expert, Meera Expert").assertIsDisplayed()
        compose.onNodeWithContentDescription("Inspection type: any").assertIsDisplayed()
        com.github.takahirom.roborazzi.captureScreenRoboImage("src/test/screenshots/ops_filter_view.png", roborazziOptions = options)   // the sheet over the list
        compose.onNodeWithText("Upcoming").performClick()
        compose.onNodeWithContentDescription("Remove Status").performClick()
        compose.onNodeWithText("Show bookings").performClick()
        waitFor("Upcoming · 2 experts")                                            // what the person sees first
        compose.waitUntil(5_000) { server.queries.any { it.startsWith("date_from=2026-11-25&order=schedule") && "expert=3,4" in it && "stage" !in it } }
        compose.onNodeWithContentDescription("Status: any").assertIsDisplayed()       // and back in the quick row
        compose.onNodeWithText("Clear").performClick()
        waitFor("Showing 5 · Today")
    }

    @Test fun assigningFromTodaySendsTheExpert() {
        show()
        waitFor("Rohit Sharma")
        compose.onNodeWithText("Assign").performClick()
        waitFor("Assign an expert")
        compose.onAllNodes(hasText("Meera Expert")).onLast().performClick()      // the row in the sheet
        compose.onNodeWithText("Assign Meera").performClick()
        compose.waitUntil(5_000) { server.bodiesOf("POST bookings/$B4/assign").isNotEmpty() }
        assertEquals(4, Json.parseToJsonElement(server.bodiesOf("POST bookings/$B4/assign").single()).jsonObject["expert"]!!.jsonPrimitive.int)
    }

    @Test fun bookingsListsUnassignedFirst() {
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("UNASSIGNED · 1")
        compose.onNodeWithText("SCHEDULED · 4").assertIsDisplayed()
        shot("ops_bookings")
    }

    @Test fun aConflictIsShownAndResolvedOnTheBooking() {
        server.on("POST bookings/$B14/resolve-conflict", "{}")
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai")
        compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Two experts inspected this car")
        // the same picture every run: wait for the forms (not "Loading…")
        compose.waitUntil(5_000) { compose.onAllNodes(hasText("Loading…")).fetchSemanticsNodes().isEmpty() }
        shot("ops_booking")
        compose.onNodeWithText("Waits for your choice above").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("Compare and choose").performClick()
        waitFor("Which inspection counts?")
        compose.onNode(hasText("· good", substring = true)).performClick()            // Meera's: 4 answers, rated good
        compose.onNodeWithText("Keep this one").performClick()
        compose.waitUntil(5_000) { server.bodiesOf("POST bookings/$B14/resolve-conflict").isNotEmpty() }
        assertTrue(server.bodiesOf("POST bookings/$B14/resolve-conflict").single().contains("aaaaaaaa-0000-0000-0000-000000000001"))
    }

    /** Payment is ordinary wrap-up answers (REQUIREMENTS 5.2): the booking screen has no payment section of its own. */
    @Test fun theBookingScreenHasNoPaymentSection() {
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Inspection Data"); waitFor("2 Key Checks")
        compose.onNodeWithText("PAYMENT").assertDoesNotExist()
        compose.onNodeWithText("Not answered yet").assertDoesNotExist()
    }

    @Test fun anAnswerIsChangedWithItsRowVersion() {
        server.on("PATCH inspections/aaaaaaaa-0000-0000-0000-000000000001", "{}")
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Inspection Data"); compose.onNodeWithText("Inspection Data").performScrollTo().performClick()
        waitFor("Chassis number")
        shot("ops_answers")
        // answered on the page and saved by itself a moment later (owner, 2026-12-03); the save bar says so
        compose.onNodeWithContentDescription("Odometer").performTextReplacement("12500")
        afterPause()
        compose.waitUntil(5_000) { server.bodiesOf("PATCH inspections/aaaaaaaa-0000-0000-0000-000000000001").isNotEmpty() }
        val body = Json.parseToJsonElement(server.bodiesOf("PATCH inspections/aaaaaaaa-0000-0000-0000-000000000001").single()).jsonObject
        assertEquals(2, body["row_version"]!!.jsonPrimitive.int)
        assertEquals(12500, body["answers"]!!.jsonObject["inspection"]!!.jsonObject["odometer"]!!.jsonPrimitive.int)
        savedBar()
    }

    /** An answer that needs another one: the bar names it, its follow-up opens on the tab it is on, and both are saved together. */
    @Test fun aRefusedAnswerOpensItsFollowUpAndIsSavedWithIt() {
        server.on("GET bookings/$B14/inspections", """[{"id":"aaaaaaaa-0000-0000-0000-000000000001","expert":4,"status":"submitted",
            "submitted_at":"2026-11-24T10:40:00Z","created_at":"2026-11-24T09:00:00Z","row_version":2,"form_version":7,"start_version":1,"end_version":9,
            "overrides":{},"scores":{},"answers":{"start":{"travel":"bike"},"inspection":{"chassis_no":"MA3","odometer":12400,"bonnet":"ok","door":"minor"},"end":{}}}]""")
        server.on("GET form-versions/1", Fixtures.START)
        server.on("GET form-versions/9", Fixtures.END)
        val path = "PATCH inspections/aaaaaaaa-0000-0000-0000-000000000001"
        server.on(path, """{"code":"INVALID_ANSWERS","detail":"Some answers are invalid.","errors":{"payment_amount":"required"}}""", code = 400)
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Inspection Data"); compose.onNodeWithText("Inspection Data").performScrollTo().performClick()
        waitFor("Chassis number")
        compose.onNodeWithText("Wrap-up").performClick()
        waitFor("Taking payment?")
        compose.onNodeWithText("Amount").assertDoesNotExist()
        compose.onNodeWithText("Yes").performClick()
        afterPause()
        waitFor("Not saved · Amount\nThis is needed.")
        compose.onNodeWithText("This is needed.").assertIsDisplayed()                  // why, under the question it is about
        compose.onNodeWithText("Undo").assertIsDisplayed()
        waitFor("Amount")                                                             // asked now, as it will be
        shot("ops_answers_refused")
        server.on(path, """{"row_version":3,"answers":{"end":{"taking_payment":true,"payment_amount":500}}}""")
        compose.onNodeWithContentDescription("Amount").performTextReplacement("500")
        afterPause()
        savedBar()
        val end = Json.parseToJsonElement(server.bodiesOf(path).last()).jsonObject["answers"]!!.jsonObject["end"]!!.jsonObject
        assertEquals(setOf("taking_payment", "payment_amount"), end.keys)
    }

    /** A refused answer that needs a photo: the photo is added under it, and the two are saved together; Undo takes the photo back. */
    @Test fun aRefusedAnswerGetsItsPhotoAndIsSavedWithIt() {
        val ids = listOf("bbbbbbbb-0000-0000-0000-000000000001", "bbbbbbbb-0000-0000-0000-000000000002")
        val path = "PATCH inspections/aaaaaaaa-0000-0000-0000-000000000001"
        server.on(path, """{"code":"INVALID_ANSWERS","detail":"Some answers are invalid.","errors":{"door_photos":"required"}}""", code = 400)
        val ctx = androidx.test.core.app.ApplicationProvider.getApplicationContext<android.content.Context>()
        val uri = android.net.Uri.parse("content://photos/1")
        org.robolectric.Robolectric.buildContentProvider(Photos::class.java).create("photos")
        org.robolectric.Shadows.shadowOf(ctx.contentResolver).registerInputStreamSupplier(uri) { byteArrayOf(1, 2, 3).inputStream() }
        val picker = object : androidx.activity.result.ActivityResultRegistry() {
            override fun <I, O> onLaunch(requestCode: Int, contract: androidx.activity.result.contract.ActivityResultContract<I, O>, input: I,
                                         options: androidx.core.app.ActivityOptionsCompat?) { dispatchResult(requestCode, uri) }
        }
        val b = """{"id":"$B14","booking_id":"DEMO-14","stage":"completed"""" + day[2].substringAfter(""""stage":"submitted"""").replace("TWO_EXPERTS", "")
        server.on("GET bookings/$B14", b)
        server.on("GET bookings/$B14/inspections", """[{"id":"aaaaaaaa-0000-0000-0000-000000000001","expert":4,"status":"submitted",
            "submitted_at":"2026-11-24T10:40:00Z","created_at":"2026-11-24T09:00:00Z","row_version":2,"form_version":7,"start_version":null,"end_version":null,
            "overrides":{},"scores":{},"answers":{"start":{},"inspection":{"chassis_no":"MA3","odometer":12400,"bonnet":"ok","door":"ok"},"end":{}}}]""")
        compose.setContent { androidx.compose.runtime.CompositionLocalProvider(androidx.activity.compose.LocalActivityResultRegistryOwner provides
            object : androidx.activity.result.ActivityResultRegistryOwner { override val activityResultRegistry = picker }) {
            VayuTheme(ThemeMode.LIGHT) { OpsHome(me, data, { LocalDate.parse(TODAY) }, onProfile = {}) }
        } }
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Inspection Data"); compose.onNodeWithText("Inspection Data").performScrollTo().performClick()
        waitFor("Front left door")
        compose.onNode(androidx.compose.ui.test.hasScrollToNodeAction()).performScrollToNode(hasText("Front left door"))
        compose.onNodeWithText("Add Door photos").assertDoesNotExist()
        compose.onAllNodes(hasText("Minor") and !hasText("Repainted", substring = true))[1].performClick()
        afterPause()
        waitFor("Not saved · Door photos\nThis is needed.")
        // Undo after a photo was sent: the photo is taken back
        fun add(id: String) {
            server.on("POST media/initiate", """{"id":"$id","status":"uploaded"}""")
            compose.onNode(androidx.compose.ui.test.hasScrollToNodeAction()).performScrollToNode(hasText("Add Door photos"))
            compose.onNodeWithText("Add Door photos").performClick()
        }
        server.on(path, """{"code":"INVALID_ANSWERS","detail":"Some answers are invalid.","errors":{"door":"required"}}""", code = 400, lateMs = 700)
        add(ids[0])
        compose.waitUntil(5_000) { server.bodiesOf("POST media/initiate").size == 1 }
        val sent = server.bodiesOf(path).size
        compose.waitUntil(5_000) { afterPause(); server.bodiesOf(path).size > sent }
        waitFor("Undo"); compose.onNodeWithText("Undo").performClick()
        // the photo's question is not asked any more: the server takes the save and does not keep it
        server.on(path, """{"row_version":3,"answers":{"inspection":{"door":"ok"}}}""")
        compose.waitUntil(10_000) { afterPause(); server.requests.any { it.first == "DELETE media/${ids[0]}" } }
        server.on(path, """{"code":"INVALID_ANSWERS","detail":"Some answers are invalid.","errors":{"door_photos":"required"}}""", code = 400)
        // again, and this time it fits
        compose.onAllNodes(hasText("Minor") and !hasText("Repainted", substring = true))[1].performClick()
        afterPause(); waitFor("Add Door photos")
        server.on(path, """{"row_version":3,"answers":{"inspection":{"door":"minor","door_photos":["${ids[1]}"]}}}""")
        add(ids[1])
        compose.waitUntil(5_000) { server.bodiesOf("POST media/initiate").size == 2 }
        compose.waitUntil(5_000) { afterPause(); ids[1] in server.bodiesOf(path).last() }
        val a = Json.parseToJsonElement(server.bodiesOf(path).last()).jsonObject["answers"]!!.jsonObject["inspection"]!!.jsonObject
        assertEquals(setOf("door", "door_photos"), a.keys)
        savedBar()
        assertTrue(server.requests.none { it.first == "DELETE media/${ids[1]}" || it.first.endsWith("/attach") })
    }

    /** The page list names every page of Check-in, Inspection and Wrap-up, numbered across all three; a page in another tab opens that tab. */
    @Test fun thePageListCoversCheckInInspectionAndWrapUp() {
        server.on("GET bookings/$B14/inspections", """[{"id":"aaaaaaaa-0000-0000-0000-000000000001","expert":4,"status":"submitted",
            "submitted_at":"2026-11-24T10:40:00Z","created_at":"2026-11-24T09:00:00Z","row_version":2,"form_version":7,"start_version":1,"end_version":9,
            "overrides":{},"scores":{},"answers":{"start":{"travel":"bike"},"inspection":{"chassis_no":"MA3","odometer":12400,"bonnet":"ok","door":"minor"},"end":{}}}]""")
        server.on("GET form-versions/1", Fixtures.START)
        server.on("GET form-versions/9", Fixtures.END)
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Inspection Data"); compose.onNodeWithText("Inspection Data").performScrollTo().performClick()
        waitFor("Chassis number")
        waitFor("page 2 of 4")          // Vehicle: the second page of the whole inspection (once Check-in and Wrap-up have loaded)
        compose.onNodeWithText("Only problems · 1").assertExists()
        compose.onNodeWithContentDescription("Jump to a page").performClick()
        waitFor("Pages")
        listOf("1. Check-in", "2. Vehicle", "3. Exterior", "4. Wrap-up").forEach { compose.onNodeWithText(it).assertExists() }
        compose.onNodeWithText("Not filled yet").assertExists()      // only Wrap-up has no answers
        compose.onNodeWithText("4. Wrap-up").performClick()
        waitFor("Taking payment?")
        compose.onNodeWithText("page 4 of 4").assertExists()
        // "Only problems" is one switch for the whole inspection: the count stays on a tab with no problems
        compose.onNodeWithText("Only problems · 1").assertExists()
    }

    @Test fun keyChecksAreTypedOverAndResetOnReview() {
        server.on("PATCH inspections/aaaaaaaa-0000-0000-0000-000000000001/overrides", "{}")
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("2 Key Checks"); compose.onNode(hasText("2 Key Checks", substring = true)).performScrollTo().performClick()
        waitFor("Accident history")
        compose.onNodeWithText("Edited").assertIsDisplayed()
        compose.onNodeWithText("Automatic: None seen · ").assertIsDisplayed()
        shot("ops_review")
        compose.onNodeWithText("Reset to automatic").performClick()
        compose.onNodeWithContentDescription("Fuel and gearbox").performTextInput("Diesel · ")
        // no Save: the changes go a moment later, with the row version, and each says it was saved
        val path = "PATCH inspections/aaaaaaaa-0000-0000-0000-000000000001/overrides"
        afterPause()
        compose.waitUntil(5_000) {
            server.bodiesOf(path).flatMap { Json.parseToJsonElement(it).jsonObject["key_checks"]?.jsonObject?.keys.orEmpty() }.toSet() == setOf("accident", "fuel")
        }
        val bodies = server.bodiesOf(path).map { Json.parseToJsonElement(it).jsonObject }
        assertEquals(2, bodies.first()["row_version"]!!.jsonPrimitive.int)
        val kc = bodies.flatMap { it["key_checks"]!!.jsonObject.entries }.associate { it.key to it.value }
        assertEquals("Diesel · Petrol · Manual", kc["fuel"]!!.jsonPrimitive.content)
        assertTrue(kc["accident"] is kotlinx.serialization.json.JsonNull)
        savedBar()
        shot("ops_review_saved")
    }

    /** Ops' Review on the phone: another form's answer, a suggestion, who set what, the fee worked out live, and a save. */
    @Test fun theReviewShowsAnswersAndSavesAnEdit() {
        fun f(key: String, label: String, type: String, config: String = "{}") =
            """{"key":"$key","label":"$label","type":"$type","helper_text":"","required":false,"visible":true,"level":"edit","config":$config}"""
        val ast = """{"op":"+","args":[{"fn":"IF","args":[{"ref":"review.tshirt"},{"num":50},{"num":0}]},{"ref":"review.conveyance"}]}"""
        server.on("GET form-versions/31", """{"id":31,"checks":[],"pages":[{"id":1,"title":"Review","visible":true,"gate":false,"sections":[
            {"id":1,"title":"Pay","visible":true,"fields":[${f("tshirt", "Wore the T-shirt?", "yes_no")},
              ${f("odo", "Odometer seen", "show_answer", """{"source":"inspection.odometer"}""")},
              ${f("conveyance", "Conveyance", "currency")},
              ${f("total", "Total fee", "calc", """{"money":true,"overwrite":true,"ast":$ast}""")}]}]}]}""")
        server.on("GET bookings/$B14/review", """{"open":true,"version":31,"answers":{"conveyance":120,"total":90},"defaults":{"tshirt":true},
            "overrides":{},"row_version":4,"last":{"by":"Asha","at":"${TODAY}T09:00:00+05:30"}}""")
        server.on("PATCH bookings/$B14/review", "{}")
        server.on("GET bookings/$B14", day[2].replace("\"stage\":\"submitted\"", "\"stage\":\"completed\""))
        show(user = me.copy(permissions = me.permissions + "review.fill"))
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        // Ops don't travel: Review is the third button at the top, no Review row below (beta round 2)
        waitFor("WhatsApp"); compose.onNodeWithText("Review", useUnmergedTree = true).performClick()
        waitFor("Total fee")
        compose.onNodeWithText("12,400 km", substring = true).assertIsDisplayed()          // the inspection's answer
        compose.onNodeWithText("Suggested · saved with your next change").assertIsDisplayed()
        compose.onNodeWithText("Last changed by Asha · ", substring = true).assertIsDisplayed()
        compose.onNodeWithText("₹170").assertIsDisplayed()           // live: 50 (suggested T-shirt) + 120, not the stale ₹90 stored
        shot("ops_review_form")
        // answered on the page, saved when Ops tap Save (owner, 2026-12-11): never by itself
        compose.onNodeWithText("No").performClick()
        afterPause()
        assertTrue(server.bodiesOf("PATCH bookings/$B14/review").isEmpty())
        compose.onNodeWithText("1 change not saved").assertIsDisplayed()
        // back with a change not saved asks; Keep editing stays
        compose.onNodeWithContentDescription("Back").performClick()
        waitFor("Discard 1 change?"); compose.onNodeWithText("Keep editing").performClick()
        compose.onNode(hasText("Save") and isEnabled()).performClick()
        compose.waitUntil(5_000) { server.bodiesOf("PATCH bookings/$B14/review").isNotEmpty() }
        savedBar()
        val body = Json.parseToJsonElement(server.bodiesOf("PATCH bookings/$B14/review").single()).jsonObject
        assertEquals(4, body["row_version"]!!.jsonPrimitive.int)
        assertEquals("false", body["answers"]!!.jsonObject["tshirt"]!!.jsonPrimitive.content)
        // a Calculation Ops may type over: its number goes in "calc", the suggestion still confirmed
        compose.onNodeWithText("Total fee").performClick()
        compose.onNodeWithContentDescription("Total fee").performTextInput("999")
        compose.onNode(hasText("Save") and isEnabled()).performClick()           // the sheet's (the page's has nothing to save)
        compose.waitUntil(5_000) { server.bodiesOf("PATCH bookings/$B14/review").size == 2 }
        val typed = Json.parseToJsonElement(server.bodiesOf("PATCH bookings/$B14/review").last()).jsonObject
        assertEquals(999, typed["calc"]!!.jsonObject["total"]!!.jsonPrimitive.int)
        assertEquals("true", typed["answers"]!!.jsonObject["tshirt"]!!.jsonPrimitive.content)
    }

    /** A Review with a typed fee and a shown photo, for the "never lost" tests (owner, 2026-12-11). */
    private fun reviewWithAPhoto() {
        val photo = "bbbbbbbb-0000-0000-0000-000000000001"
        server.on("GET form-versions/31", """{"id":31,"checks":[],"pages":[{"id":1,"title":"Review","visible":true,"gate":false,"sections":[
            {"id":1,"title":"Pay","visible":true,"fields":[
              {"key":"conveyance","label":"Conveyance","type":"currency","helper_text":"","required":false,"visible":true,"level":"edit","config":{}},
              {"key":"front_seen","label":"Front photo","type":"show_answer","helper_text":"","required":false,"visible":true,"level":"edit",
               "config":{"source":"inspection.front"}}]}]}]}""")
        server.on("GET bookings/$B14/review", """{"open":true,"version":31,"answers":{},"defaults":{},"overrides":{},"row_version":4,"last":null}""")
        server.on("GET bookings/$B14/inspections", """[{"id":"aaaaaaaa-0000-0000-0000-000000000001","expert":4,"status":"submitted",
            "submitted_at":"2026-11-24T10:40:00Z","created_at":"2026-11-24T09:00:00Z","row_version":2,"form_version":7,"start_version":null,
            "end_version":null,"overrides":{},"scores":{},"answers":{"inspection":{"front":["$photo"]},"start":{},"end":{}}}]""")
        server.on("GET bookings/$B14/media", """[{"id":"$photo","field_key":"front","kind":"photo","status":"verified"}]""")
        server.on("GET form-versions/7", """{"id":7,"checks":[],"pages":[{"id":1,"title":"Photos","visible":true,"gate":false,"sections":[{"id":1,
            "title":"Outside","visible":true,"fields":[{"key":"front","label":"Front","type":"photo","visible":true,"config":{"max_count":8}}]}]}]}""")
        server.on("GET bookings/$B14", day[2].replace("\"stage\":\"submitted\"", "\"stage\":\"completed\""))
    }

    private fun typeAFeeOnTheReview() {
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("WhatsApp"); compose.onNodeWithText("Review", useUnmergedTree = true).performClick()
        waitFor("Front photo")
        compose.onNode(androidx.compose.ui.test.hasSetTextAction()).performTextInput("200")
        waitFor("1 change not saved")
    }

    /** A photo opens over the Review: closing it, the change is still there, nothing asked or sent. */
    @Test fun openingAPhotoOnTheReviewKeepsTheChange() {
        reviewWithAPhoto()
        show(user = me.copy(permissions = me.permissions + "review.fill"))
        typeAFeeOnTheReview()
        compose.waitUntil(5_000) { compose.onAllNodes(androidx.compose.ui.test.hasContentDescription("photo front")).fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithContentDescription("photo front").performClick()
        compose.waitForIdle()
        androidx.test.espresso.Espresso.pressBack()            // closes the photo, not the Review
        waitFor("1 change not saved")
        compose.onNode(androidx.compose.ui.test.hasSetTextAction() and androidx.compose.ui.test.hasText("200", substring = true)).assertExists()
        assertTrue(compose.onAllNodesWithText("Discard 1 change?").fetchSemanticsNodes().isEmpty())
        assertTrue(server.bodiesOf("PATCH bookings/$B14/review").isEmpty())
    }

    /** The strip shows only while something is changed; its Discard asks, drops the change and stays. */
    @Test fun theStripShowsOnlyWithChangesAndItsDiscardStaysOnTheReview() {
        reviewWithAPhoto()
        show(user = me.copy(permissions = me.permissions + "review.fill"))
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("WhatsApp"); compose.onNodeWithText("Review", useUnmergedTree = true).performClick()
        waitFor("Front photo")
        assertTrue(compose.onAllNodesWithText("not saved", substring = true).fetchSemanticsNodes().isEmpty())
        compose.onNode(androidx.compose.ui.test.hasSetTextAction()).performTextInput("200")
        waitFor("1 change not saved")
        shot("ops_review_changed")
        compose.onNodeWithText("Discard").performClick()
        waitFor("Discard 1 change?")
        compose.onAllNodesWithText("Discard").onLast().performClick()
        compose.waitUntil(5_000) { compose.onAllNodesWithText("1 change not saved").fetchSemanticsNodes().isEmpty() }
        compose.onNodeWithText("Front photo").assertExists()                 // still on the Review
        assertTrue(server.bodiesOf("PATCH bookings/$B14/review").isEmpty())
    }

    /** A link (a push, a Slack link) opens a booking over everything: the Review's change waits for it. */
    @Test fun aLinkAwayKeepsTheReviewChangeForWhenItOpensAgain() {
        reviewWithAPhoto()
        var link by androidx.compose.runtime.mutableStateOf<String?>(null)
        compose.setContent {
            VayuTheme(ThemeMode.LIGHT) {
                OpsHome(me.copy(permissions = me.permissions + "review.fill"), data, { LocalDate.parse(TODAY) }, onProfile = {},
                    opening = link, onOpened = { link = null })
            }
        }
        typeAFeeOnTheReview()
        link = B14                                              // the screen stack is replaced
        waitFor("WhatsApp"); compose.onNodeWithText("Review", useUnmergedTree = true).performClick()
        waitFor("1 change not saved")                           // back as it was
        compose.onNode(androidx.compose.ui.test.hasSetTextAction() and androidx.compose.ui.test.hasText("200", substring = true)).assertExists()
        assertTrue(server.bodiesOf("PATCH bookings/$B14/review").isEmpty())
    }

    /** Beta round 2, point 2: a shown answer set "Can be edited here" is changed on the Review and
     *  sent to the original question with the value it was changed over. */
    @Test fun aShownAnswerSetEditableIsChangedFromTheReview() {
        server.on("GET form-versions/31", """{"id":31,"checks":[],"pages":[{"id":1,"title":"Review","visible":true,"gate":false,"sections":[
            {"id":1,"title":"Pay","visible":true,"fields":[{"key":"odo","label":"Odometer seen","type":"show_answer","helper_text":"","required":false,
              "visible":true,"level":"edit","config":{"source":"inspection.odometer","editable":true}}]}]}]}""")
        server.on("GET bookings/$B14/review", """{"open":true,"version":31,"answers":{},"defaults":{},"overrides":{},"row_version":4,
            "last":null,"editable_sources":["inspection.odometer"]}""")
        server.on("PATCH bookings/$B14/review", """{"open":true,"version":31,"answers":{},"defaults":{},"overrides":{},"row_version":5,
            "last":null,"editable_sources":["inspection.odometer"]}""")
        server.on("GET bookings/$B14", day[2].replace("\"stage\":\"submitted\"", "\"stage\":\"completed\""))
        show(user = me.copy(permissions = me.permissions + "review.fill"))
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("WhatsApp"); compose.onNodeWithText("Review", useUnmergedTree = true).performClick()
        waitFor("From Inspection · changing it changes the inspection answer")
        compose.onNode(androidx.compose.ui.test.hasSetTextAction()).performTextReplacement("12500")
        compose.onNode(hasText("Save") and isEnabled()).performClick()
        compose.waitUntil(5_000) { server.bodiesOf("PATCH bookings/$B14/review").isNotEmpty() }
        val body = Json.parseToJsonElement(server.bodiesOf("PATCH bookings/$B14/review").single()).jsonObject
        val sent = body["sources"]!!.jsonObject["inspection.odometer"]!!.toString()
        assertEquals("[12400,12500]", sent)
        // its own form wants more (a photo with UPI): held with the reason, Undo, never "Try again"
        server.on("PATCH bookings/$B14/review", """{"code":"SOURCE_NEEDS_MORE","detail":"Its own form also needs: Payment Screenshot. Fill it in on the Inspection tab.",
            "keys":["inspection.odometer"]}""", 400)
        // the first save finishes before the next change (while one is sent, the strip says Saving…)
        compose.waitUntil(5_000) { compose.onAllNodesWithText("Saving…").fetchSemanticsNodes().isEmpty() }
        compose.onNode(androidx.compose.ui.test.hasSetTextAction()).performTextReplacement("12600")
        waitFor("1 change not saved")
        compose.onNode(hasText("Save") and isEnabled()).performClick()
        waitFor("Its own form also needs: Payment Screenshot")
        compose.onNodeWithText("Undo").assertExists()
        compose.onNodeWithText("Not saved · Odometer seen", substring = true).assertExists()    // named, never a raw key
    }

    @Test fun withoutSignalTheLastCopyShowsAndActionsLock() {
        show()
        waitFor("Rohit Sharma")
        settled()                    // every list loaded first: the bell's count is the same each run
        server.stop()
        compose.onNode(androidx.compose.ui.test.hasContentDescription("Refresh", substring = true)).performClick()
        waitFor("Offline · as of")
        compose.onNodeWithText("Rohit Sharma").assertIsDisplayed()
        // the "No signal" message comes and goes; picture the screen once it has gone (same every run)
        compose.waitUntil(10_000) { compose.onAllNodes(hasText("No signal", substring = true)).fetchSemanticsNodes().isNotEmpty() }
        compose.waitUntil(10_000) { compose.onAllNodes(hasText("No signal", substring = true)).fetchSemanticsNodes().isEmpty() }
        shot("ops_today_offline")
    }

    @Test fun needsYouListsTheConflict() {
        server.on("GET bookings", """{"count":1,"results":[${day[2]}]}""")
        show()
        compose.waitUntil(5_000) { compose.onAllNodes(androidx.compose.ui.test.hasContentDescription("Notifications, ", substring = true)).fetchSemanticsNodes().isNotEmpty() }
        compose.onNode(androidx.compose.ui.test.hasContentDescription("Notifications, ", substring = true)).performClick()
        waitFor("Two experts inspected DEMO-14")
    }

    /** Checked in but not started counts on its own; past the booked time it needs attention; the booking shows the wait. */
    @Test fun todayCountsCheckedInAndAWaitPastTheBookedTime() {
        val waiting = booking("00000000-0000-0000-0000-000000000009", "DEMO-9", "Neha Rao", "10:00", "in_progress", 4, began = false)
        val early = booking("00000000-0000-0000-0000-000000000011", "DEMO-11", "Kiran Shah", "12:00", "in_progress", 3, began = false)
        server.on("GET bookings", """{"count":${day.size + 2},"results":[${(day + waiting + early).joinToString(",")}]}""")
        server.on("GET bookings/00000000-0000-0000-0000-000000000009", waiting)
        show()
        waitFor("of 7 completed")
        compose.onNodeWithText("2 checked in").assertExists()
        compose.onNodeWithText("1 in progress").assertExists()
        compose.onNodeWithText("NEEDS ATTENTION").assertExists()
        compose.onNodeWithText("DEMO-9: waiting 37 min").assertExists()             // booked 10:00, checked in 10:05, now 10:42
        compose.onNodeWithText("checked in 10:05 · not started").assertExists()
        assertTrue("before its booked time a wait is fine", compose.onAllNodes(hasText("DEMO-11: waiting", substring = true)).fetchSemanticsNodes().isEmpty())
        shot("ops_today_checked_in")
        compose.onNodeWithText("DEMO-9: waiting 37 min").performClick()
        waitFor("not yet")
        compose.onNodeWithText("waiting 37 min").assertExists()
        compose.onNodeWithText("5 min late").assertExists()                          // arrived 10:05 for 10:00
        compose.onAllNodes(hasText("Checked in")).fetchSemanticsNodes().isNotEmpty().let(::assertTrue)
        shot("ops_booking_waiting")
    }

    @Test fun aLateStartIsListedAndMarkedReviewed() {
        val late = day[1].replace("T10:05", "T11:40").replace("T10:10", "T11:45").trimEnd().removeSuffix("}") + ""","timing":{"late_minutes":40,"duration_minutes":null,"late":true,"quick":false,"min_minutes":30,
            "grace_minutes":15,"late_reviewed_by":null,"late_reviewed_at":null,"quick_reviewed_by":null,"quick_reviewed_at":null}}"""
        server.on("GET bookings", """{"count":1,"results":[$late]}""")
        server.on("GET bookings/$B8", late)
        server.on("POST bookings/$B8/timing-review", late)
        show(user = me.copy(permissions = me.permissions + "bookings.review_timing"))
        compose.waitUntil(5_000) { compose.onAllNodes(androidx.compose.ui.test.hasContentDescription("Notifications, ", substring = true)).fetchSemanticsNodes().isNotEmpty() }
        compose.onNode(androidx.compose.ui.test.hasContentDescription("Notifications, ", substring = true)).performClick()
        waitFor("DEMO-8: arrived 40 min late")
        compose.onNodeWithText("Arrived late").assertIsDisplayed()               // its category under the title
        compose.onNodeWithText("11:40", substring = true).assertIsDisplayed()     // booked 11:00, started 40 min late
        compose.onNodeWithText("DEMO-8: arrived 40 min late").performClick()
        waitFor("Limit: check in within 15 min of the booked time.")
        shot("ops_booking_late")
        compose.onNodeWithText("Mark reviewed").performClick()
        compose.waitUntil(5_000) { server.bodiesOf("POST bookings/$B8/timing-review").isNotEmpty() }
        assertEquals("late", Json.parseToJsonElement(server.bodiesOf("POST bookings/$B8/timing-review").single()).jsonObject["flag"]!!.jsonPrimitive.content)
    }

    @Test fun aReviewedFlagIsCalmAndTheOtherStaysOpen() {
        val both = day[1].trimEnd().removeSuffix("}") + ""","timing":{"late_minutes":40,"duration_minutes":25,"late":true,"quick":true,"min_minutes":45,
            "grace_minutes":15,"late_reviewed_by":"priya","late_reviewed_at":"2026-11-24T10:44:00+05:30","quick_reviewed_by":null,"quick_reviewed_at":null}}"""
        server.on("GET bookings", """{"count":1,"results":[$both]}""")
        server.on("GET bookings/$B8", both)
        show(user = me.copy(permissions = me.permissions + "bookings.review_timing"))
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Farhan Ali"); compose.onNodeWithText("Farhan Ali").performClick()
        waitFor("Limit: take at least 45 min.")
        compose.waitUntil(5_000) {       // the reviewed line follows the box on a slow machine
            compose.onAllNodes(hasText("Arrived 40 min late · Reviewed by Priya Ops", substring = true)).fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNode(hasText("Arrived 40 min late · Reviewed by Priya Ops", substring = true)).assertIsDisplayed()
        compose.onNodeWithText("Took 25 min (min 45)").assertExists()                 // the box; the header says it in short
        compose.onNodeWithText("Too quick").assertExists()
        shot("ops_booking_timing_reviewed")
    }

    @Test fun theDashboardShowsThePeriodAndTheSplit() {
        server.on("GET dashboards/summary", """{"date_from":"2026-11-18","date_to":"2026-11-24",
            "period":{"bookings":30,"completed":18,"cancelled":2,"completion_rate":64.3,"avg_minutes":42,"on_time":81,"late":3,"late_pct":19,"quick":1,"quick_pct":6},
            "previous":{"bookings":5,"completed":6,"cancelled":2,"completion_rate":58.0,"avg_minutes":45,"on_time":85,"late":1,"late_pct":5,"quick":0,"quick_pct":0},
            "by_expert":[{"expert":3,"bookings":6,"completed":4,"cancelled":0,"completion_rate":66.7,"avg_minutes":40,"on_time":50,"late":2,"late_pct":50,"quick":1,"quick_pct":25}]}""")
        show()
        compose.onNodeWithText("Dashboard").performClick()
        waitFor("Arrived late")
        compose.onNodeWithText("↑ 25").assertIsDisplayed()          // 30 bookings against 5
        compose.onNodeWithText("2 late").assertExists()
        shot("ops_dashboard")
        // a tile opens the bookings behind its number
        compose.onNodeWithText("Arrived late").performClick()
        waitFor("Showing")
    }

    /** F-202: photo tiles share the full width (no empty quarter on the right). */
    @Test fun photoTilesFillTheWidth() {
        server.on("GET form-versions/7", """{"id":7,"checks":[],"pages":[{"id":1,"title":"Photos","visible":true,"gate":false,"sections":[{"id":1,"title":"Outside","visible":true,
            "fields":[{"key":"front","label":"Front","type":"photo","visible":true,"config":{"max_count":8}}]}]}]}""")
        server.on("GET bookings/$B14/media", (1..8).joinToString(",", "[", "]") {
            """{"id":"bbbbbbbb-0000-0000-0000-00000000000$it","field_key":"front","kind":"photo","status":"verified"}""" })
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Photos and videos"); compose.onNodeWithText("Photos and videos").performScrollTo().performClick()
        waitFor("8 photos")
        compose.waitUntil(5_000) { compose.onAllNodes(androidx.compose.ui.test.hasContentDescription("photo front")).fetchSemanticsNodes().size == 8 }
        val tiles = compose.onAllNodes(androidx.compose.ui.test.hasContentDescription("photo front")).fetchSemanticsNodes().map { it.boundsInRoot }
        val width = compose.onNode(isRoot()).fetchSemanticsNode().boundsInRoot.width
        val gap = width - tiles.maxOf { it.right } - tiles.minOf { it.left }       // right margin minus left margin
        assertTrue("tiles leave ${gap}px empty on the right: $tiles in $width", kotlin.math.abs(gap) < 4f)
    }

    /** The photo screen asks once for all its links; a file they don't have is asked for alone. */
    @Test fun photoLinksComeInOneRequest() {
        server.on("GET form-versions/7", """{"id":7,"checks":[],"pages":[{"id":1,"title":"Photos","visible":true,"gate":false,"sections":[{"id":1,"title":"Outside","visible":true,
            "fields":[{"key":"front","label":"Front","type":"photo","visible":true,"config":{"max_count":8}}]}]}]}""")
        val ids = (1..8).map { "bbbbbbbb-0000-0000-0000-00000000000$it" }
        server.on("GET bookings/$B14/media", ids.joinToString(",", "[", "]") { """{"id":"$it","field_key":"front","kind":"photo","status":"verified"}""" })
        // the shared answer leaves out the last file (it arrived after): that one is asked for alone
        server.on("GET bookings/$B14/media-links", ids.dropLast(1).joinToString(",", """{"expires_in":3600,"links":{""", "}}") {
            """"$it":{"url":"${server.raw("/files/$it")}","preview_url":"${server.raw("/previews/$it")}","content_type":"image/jpeg"}""" })
        server.on("GET media/${ids.last()}/url", """{"url":"${server.raw("/files/x")}","preview_url":"${server.raw("/previews/x")}","content_type":"image/jpeg"}""")
        (ids + "x").forEach { server.on("GET /previews/$it", "not really a picture") }
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Photos and videos"); compose.onNodeWithText("Photos and videos").performScrollTo().performClick()
        compose.waitUntil(10_000) { server.requests.count { it.first.startsWith("GET /previews/") } == 8 }
        assertEquals(1, server.requests.count { it.first == "GET bookings/$B14/media-links" })
        assertEquals(listOf("GET media/${ids.last()}/url"), server.requests.map { it.first }.filter { it.endsWith("/url") })
    }

    @Test fun photoTilesLoadAFewAtATimeTopFirst() {
        server.on("GET form-versions/7", """{"id":7,"checks":[],"pages":[{"id":1,"title":"Photos","visible":true,"gate":false,"sections":[{"id":1,"title":"Outside","visible":true,
            "fields":[{"key":"front","label":"Front","type":"photo","visible":true,"config":{"max_count":8}}]}]}]}""")
        val ids = (1..8).map { "bbbbbbbb-0000-0000-0000-00000000000$it" }
        server.on("GET bookings/$B14/media", ids.joinToString(",", "[", "]") { """{"id":"$it","field_key":"front","kind":"photo","status":"verified"}""" })
        server.on("GET bookings/$B14/media-links", ids.joinToString(",", """{"expires_in":3600,"links":{""", "}}") {
            """"$it":{"url":"${server.raw("/files/$it")}","preview_url":"${server.raw("/previews/$it")}","content_type":"image/jpeg"}""" })
        ids.forEach { server.on("GET /previews/$it", "not really a picture", lateMs = 1_500) }   // a slow network
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Photos and videos"); compose.onNodeWithText("Photos and videos").performScrollTo().performClick()
        val asked = { server.requests.map { it.first }.filter { it.startsWith("GET /previews/") } }
        compose.waitUntil(10_000) { asked().size >= 4 }
        Thread.sleep(500)                                    // the first 4 still downloading: no more asked for
        assertEquals(ids.take(4).map { "GET /previews/$it" }.toSet(), asked().toSet())   // the top 4, together
        compose.waitUntil(15_000) { asked().size == 8 }
        assertEquals(ids.drop(4).map { "GET /previews/$it" }.toSet(), asked().drop(4).toSet())
    }

    /** Back from a booking shows the list at once (kept, not built again); hidden, it can't be read or tapped. */
    @Test fun theListIsKeptHiddenUnderABooking() {
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Showing 5")
        compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Photos and videos")
        assertTrue(compose.onAllNodes(hasText("Showing 5", substring = true)).fetchSemanticsNodes().isEmpty())
        assertTrue(compose.onAllNodes(hasText("Rohit Sharma")).fetchSemanticsNodes().isEmpty())
        androidx.test.espresso.Espresso.pressBack()
        compose.waitForIdle()
        compose.onNodeWithText("Showing 5", substring = true).assertIsDisplayed()      // no wait: it was kept
    }

    @Test fun theHiddenSearchBoxLetsGoOfTheKeyboard() {
        // found on a phone: the kept list's search box still took the keys typed on the booking
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Showing 5")
        val search = androidx.compose.ui.test.hasSetTextAction()
        compose.onNode(search).performClick()
        compose.onNode(search).assertIsFocused()
        compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Photos and videos")
        androidx.test.espresso.Espresso.pressBack()
        compose.waitForIdle()
        compose.onNode(search).assertIsNotFocused()
    }

    /** Android review High 6 (2026-12-11): a photo opens over the answers; an answer the server refused
     *  is still there, unsaved and said, after the photo is closed. */
    @Test fun aRefusedAnswerSurvivesOpeningAPhoto() {
        val photo = "bbbbbbbb-0000-0000-0000-000000000001"
        val path = "PATCH inspections/aaaaaaaa-0000-0000-0000-000000000001"
        server.on("GET bookings/$B14/inspections", """[{"id":"aaaaaaaa-0000-0000-0000-000000000001","expert":4,"status":"submitted",
            "submitted_at":"2026-11-24T10:40:00Z","created_at":"2026-11-24T09:00:00Z","row_version":2,"form_version":7,"start_version":null,"end_version":null,
            "overrides":{},"scores":{},"answers":{"start":{},"inspection":{"chassis_no":"MA3","odometer":12400,"bonnet":"ok","door":"minor","door_photos":["$photo"]},"end":{}}}]""")
        server.on("GET bookings/$B14/media", """[{"id":"$photo","field_key":"door_photos","kind":"photo","status":"verified"}]""")
        server.on(path, """{"code":"INVALID_ANSWERS","detail":"Some answers are invalid.","errors":{"bonnet":"Not allowed."}}""", code = 400)
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Inspection Data"); compose.onNodeWithText("Inspection Data").performScrollTo().performClick()
        waitFor("Front left door")
        compose.onAllNodes(hasText("Minor") and !hasText("Repainted", substring = true))[0].performClick()   // the bonnet
        afterPause()
        waitFor("Not saved")
        compose.onNode(androidx.compose.ui.test.hasScrollToNodeAction()).performScrollToNode(androidx.compose.ui.test.hasContentDescription("photo door_photos"))
        compose.onNode(androidx.compose.ui.test.hasContentDescription("photo door_photos")).performClick()
        compose.waitForIdle()
        androidx.test.espresso.Espresso.pressBack()                           // closes the photo, not the answers
        compose.waitForIdle()
        assertTrue(compose.onAllNodes(hasText("Not saved", substring = true)).fetchSemanticsNodes().isNotEmpty())
    }

    @Test fun aSubmittedPhotoCanBeReplacedOrAddedToButNotDeleted() {
        // one photo question (up to 2) with one photo the expert sent
        server.on("GET form-versions/7", """{"id":7,"checks":[],"pages":[{"id":1,"title":"Photos","visible":true,"gate":false,"sections":[{"id":1,"title":"Outside","visible":true,
            "fields":[{"key":"front","label":"Front","type":"photo","visible":true,"config":{"max_count":2}}]}]}]}""")
        server.on("GET bookings/$B14/media", """[{"id":"bbbbbbbb-0000-0000-0000-000000000001","field_key":"front","kind":"photo","status":"verified"}]""")
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Photos and videos"); compose.onNodeWithText("Photos and videos").performScrollTo().performClick()
        waitFor("+ Front")
        compose.onNode(androidx.compose.ui.test.hasContentDescription("photo front")).performClick()
        waitFor("Replace")
        compose.onNodeWithText("Add").assertExists()
        assertTrue(compose.onAllNodes(hasText("Delete")).fetchSemanticsNodes().isEmpty())
    }

    @Test fun aNewBookingIsCreatedFromTheBookingForm() {
        server.on("GET forms", """[{"id":1,"type":"booking","is_active":true,"published_version":{"id":2}}]""")
        server.on("GET form-versions/2", """{"id":2,"checks":[],"pages":[{"id":1,"title":"Page 1","visible":true,"gate":false,"sections":[{"id":1,"title":"Customer","visible":true,"fields":[
            {"key":"customer_name","label":"Customer name","type":"short_text","required":true,"visible":true,"config":{}},
            {"key":"city","label":"City","type":"master_list","required":true,"visible":true,"config":{"list":"city"}}]}]}]}""")
        server.on("POST bookings", """{"id":"$B4"}""")
        server.on("GET bookings/$B4", day[0])
        server.on("GET bookings/$B4/inspections", "[]")
        server.on("GET bookings/$B4/media", "[]")
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Showing 5")                                                    // New booking works once the list is in (online)
        compose.onNodeWithContentDescription("New booking").performClick()
        waitFor("Customer name")
        compose.onNodeWithContentDescription("Customer name").performTextInput("Ananya Gupta")
        compose.onNodeWithText("Save").performClick()
        compose.waitUntil(15_000) { server.bodiesOf("POST bookings").isNotEmpty() }   // slow under a full run
        assertTrue(server.bodiesOf("POST bookings").single().contains("Ananya Gupta"))
    }

    @Test fun cloneOpensANewBookingFilledWithTheBookingsAnswers() {
        server.on("GET forms", """[{"id":1,"type":"booking","is_active":true,"allow_clone":true,"published_version":{"id":2}}]""")
        server.on("GET form-versions/2", """{"id":2,"checks":[],"pages":[{"id":1,"title":"Page 1","visible":true,"gate":false,"sections":[{"id":1,"title":"Customer","visible":true,"fields":[
            {"key":"customer_name","label":"Customer name","type":"short_text","required":true,"visible":true,"config":{}},
            {"key":"city","label":"City","type":"master_list","required":true,"visible":true,"config":{"list":"city"}}]}]}]}""")
        server.on("POST bookings", """{"id":"$B4"}""")
        server.on("GET bookings/$B4/inspections", "[]")
        server.on("GET bookings/$B4/media", "[]")
        server.on("GET bookings/$B4", day[0])
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Rohit Sharma"); compose.onNodeWithText("Rohit Sharma").performClick()
        compose.waitUntil(15_000) { compose.onAllNodesWithContentDescription("Clone").fetchSemanticsNodes().isNotEmpty() }   // an icon now
        compose.onNodeWithContentDescription("Clone").performClick()
        waitFor("New booking")
        tapWhenShown("Save")                                                     // nothing typed: all of it came from the booking
        compose.waitUntil(15_000) { server.bodiesOf("POST bookings").isNotEmpty() }
        val sent = server.bodiesOf("POST bookings").single()
        assertTrue(sent, "Rohit Sharma" in sent && "delhi" in sent)
    }

    @Test fun cloneIsNotOfferedWhenTheBookingFormHasItOff() {
        server.on("GET forms", """[{"id":1,"type":"booking","is_active":true,"allow_clone":false,"published_version":{"id":2}}]""")
        show()
        compose.onNodeWithText("Bookings").performClick()
        waitFor("Manoj Pillai"); compose.onNodeWithText("Manoj Pillai").performClick()
        waitFor("Inspection Data")
        compose.waitUntil(5_000) { server.requests.any { it.first == "GET forms" } }   // the booking form's setting is in
        compose.waitForIdle()
        compose.onNodeWithContentDescription("Clone").assertDoesNotExist()
    }

    @Test fun bookingsFilterByAnAnswerSuchAsAPaymentNotYetVerified() {
        server.on("GET bookings/answer-fields", """[{"field":"end.payment_verified","label":"Payment verified?","type":"single_choice","form":"Wrap-up",
            "options":[{"value":"verified","label":"Verified"},{"value":"mismatch","label":"Mismatch"}]}]""")
        show(user = me.copy(permissions = me.permissions + "submissions.view"))
        compose.onNodeWithText("Bookings").performClick()
        compose.onNodeWithContentDescription("All filters").performClick()
        waitFor("Any type")
        assertEquals(0, compose.onAllNodes(hasText("Answer")).fetchSemanticsNodes().size)   // only once a type is picked
        compose.onNodeWithContentDescription("Inspection type: any").performClick()
        waitFor("PDI")                                                            // the types load on their own
        compose.onNodeWithText("PDI").performClick()
        waitFor("Any question")                                                   // that type's questions, no form name in front
        compose.waitUntil(5_000) { server.queries.contains("type=pdi") }
        compose.onNodeWithContentDescription("Answer: any").performScrollTo().performClick()
        compose.onNodeWithText("Payment verified?").performClick()
        compose.onNodeWithText("Not filled").performClick()                       // its answers open straight after
        compose.onNodeWithText("Show bookings").performClick()
        waitFor("Payment verified?: Not filled")
        compose.waitUntil(5_000) { server.queries.any { "type=pdi" in it && "answer=end.payment_verified&value=__none__" in it } }   // the label shows before the request lands
        compose.onNodeWithContentDescription("All filters, 2 on").assertExists()   // type, and the answer with its value
    }

    @Test fun theAnswerFilterIsNotOfferedWithoutSeeingAnswers() {
        show()
        compose.onNodeWithText("Bookings").performClick()
        compose.onNodeWithContentDescription("All filters").performClick()
        waitFor("Any type")
        compose.onNodeWithContentDescription("Inspection type: any").performClick()
        waitFor("PDI")                                                            // the types load on their own
        compose.onNodeWithText("PDI").performClick()
        waitFor("Any city")
        assertEquals(0, compose.onAllNodes(hasText("Answer")).fetchSemanticsNodes().size)
        assertTrue(server.requests.none { it.first == "GET bookings/answer-fields" })
    }

    @Test fun theFormsTabOpensAFormItsEntriesAndOneEntry() {
        val e1 = "eeeeeeee-0000-0000-0000-000000000001"
        server.on("GET entry-forms", """[{"id":1,"key":"service_history","name":"Service history","is_active":true,"entry_prefix":"SH",
            "can":{"fill":true,"see":true,"edit":true,"archive":true,"delete":false},"entries":1,"my_drafts":0,"last_at":null,"version":9}]""")
        server.on("GET form-versions/9", """{"id":9,"checks":[],"pages":[{"id":1,"title":"Order","visible":true,"gate":false,
            "sections":[{"id":1,"title":"Order details","visible":true,"fields":[
              {"key":"customer_name","label":"Customer name","type":"short_text","config":{},"visible":true,"level":"edit"},
              {"key":"amount","label":"Amount","type":"currency","config":{},"visible":true,"level":"edit"}]}]}]}""")
        val entry = """{"id":"$e1","form":1,"version":9,"version_number":1,"entry_id":"SH0001","status":"submitted",
            "answers":{"customer_name":"Karan Sethi","amount":999},"row_version":2,"created_by":{"id":5,"name":"Priya Ops"},
            "created_at":"2026-11-24T05:30:00Z","submitted_at":"2026-11-24T05:31:00Z","last_change":{},
            "can":{"fill":true,"see":true,"edit":true,"archive":true,"delete":false}}"""
        server.on("GET entry-forms/1/entries", """{"count":1,"next":null,"previous":null,"results":[$entry]}""")
        server.on("GET entries/$e1", entry)
        server.on("GET entries/$e1/activity", """[{"kind":"submitted","changes":{},"at":"2026-11-24T05:31:00Z","by":"Priya Ops"}]""")
        show()
        waitFor("of 5 completed")
        compose.onNodeWithText("Forms").performClick()
        waitFor("Service history")
        compose.onNodeWithText("1 entry").assertIsDisplayed()
        shot("ops_forms")
        compose.onNodeWithText("Service history").performClick()
        waitFor("Karan Sethi · ₹999")              // the form's first two answers, once its questions have loaded
        compose.onNodeWithText("+ New entry").assertIsDisplayed()
        shot("ops_entries")
        compose.onNodeWithText("SH0001").performClick()
        waitFor("page 1 of 1")
        compose.onNodeWithText("Order").assertIsDisplayed()
        shot("ops_entry")
    }

    /** Android review SE-C-4: someone else saved the entry first. The typing moves onto their version: an
     *  answer only this person changed is kept, one both changed shows theirs (said); the next save goes. */
    @Test fun aClashOnAnEntryKeepsMyChangesOnTheirVersion() {
        val e1 = "eeeeeeee-0000-0000-0000-000000000001"
        server.on("GET entry-forms", """[{"id":1,"key":"service_history","name":"Service history","is_active":true,"entry_prefix":"SH",
            "can":{"fill":true,"see":true,"edit":true,"archive":true,"delete":false},"entries":1,"my_drafts":0,"last_at":null,"version":9}]""")
        server.on("GET form-versions/9", """{"id":9,"checks":[],"pages":[{"id":1,"title":"Order","visible":true,"gate":false,
            "sections":[{"id":1,"title":"Order details","visible":true,"fields":[
              {"key":"customer_name","label":"Customer name","type":"short_text","config":{},"visible":true,"level":"edit"},
              {"key":"workshop","label":"Workshop","type":"short_text","config":{},"visible":true,"level":"edit"}]}]}]}""")
        fun entry(rv: Int, name: String, shop: String) = """{"id":"$e1","form":1,"version":9,"version_number":1,"entry_id":"SH0001","status":"submitted",
            "answers":{"customer_name":"$name","workshop":"$shop"},"row_version":$rv,"created_by":{"id":5,"name":"Priya Ops"},
            "created_at":"2026-11-24T05:30:00Z","submitted_at":"2026-11-24T05:31:00Z","last_change":{},
            "can":{"fill":true,"see":true,"edit":true,"archive":true,"delete":false}}"""
        server.on("GET entry-forms/1/entries", """{"count":1,"next":null,"previous":null,"results":[${entry(2, "Karan Sethi", "Pune")}]}""")
        server.on("GET entries/$e1", entry(2, "Karan Sethi", "Pune"))
        server.on("GET entries/$e1/activity", "[]")
        server.on("PATCH entries/$e1", """{"code":"STALE_ENTRY","detail":"Someone else saved this entry meanwhile."}""", code = 409)
        show()
        waitFor("of 5 completed")
        compose.onNodeWithText("Forms").performClick()
        waitFor("Service history"); compose.onNodeWithText("Service history").performClick()
        waitFor("SH0001"); compose.onNodeWithText("SH0001").performClick()
        waitFor("page 1 of 1"); compose.onNodeWithContentDescription("More").performClick()
        compose.onNodeWithText("Edit").performClick()
        waitFor("Customer name")
        compose.onNodeWithContentDescription("Customer name").performTextReplacement("Karan S.")
        compose.onNodeWithContentDescription("Workshop").performTextReplacement("Mumbai")
        afterPause()
        // a colleague saved first: the workshop changed (both of them), the name did not
        server.on("GET entries/$e1", entry(3, "Karan Sethi", "Nashik"))
        compose.onNodeWithText("Save").performClick()
        waitFor("Someone else changed Workshop meanwhile")
        server.on("PATCH entries/$e1", entry(4, "Karan S.", "Nashik"))
        compose.onNodeWithText("Save").performClick()
        compose.waitUntil(5_000) { server.bodiesOf("PATCH entries/$e1").size == 2 }
        val body = Json.parseToJsonElement(server.bodiesOf("PATCH entries/$e1").last()).jsonObject
        assertEquals("3", body["row_version"].toString())
        val answers = body["answers"]!!.jsonObject
        assertEquals("Karan S.", answers["customer_name"]!!.jsonPrimitive.content)       // mine, kept
        assertEquals("Nashik", answers["workshop"]!!.jsonPrimitive.content)              // theirs, not overwritten
    }

    @Test fun anEntryBeingChangedShowsItsPhotosAndKeepsWhatWasTypedUntilSaved() {
        val e1 = "eeeeeeee-0000-0000-0000-000000000001"
        val m1 = "dddddddd-0000-0000-0000-000000000001"
        server.on("GET entry-forms", """[{"id":1,"key":"service_history","name":"Service history","is_active":true,"entry_prefix":"SH",
            "can":{"fill":true,"see":true,"edit":true,"archive":true,"delete":false},"entries":1,"my_drafts":0,"last_at":null,"version":9}]""")
        server.on("GET form-versions/9", """{"id":9,"checks":[],"pages":[{"id":1,"title":"Order","visible":true,"gate":false,
            "sections":[{"id":1,"title":"Order details","visible":true,"fields":[
              {"key":"customer_name","label":"Customer name","type":"short_text","config":{},"visible":true,"level":"edit"},
              {"key":"car_photo","label":"Car photo","type":"photo","config":{"max_count":3},"visible":true,"level":"edit"}]}]}]}""")
        val entry = """{"id":"$e1","form":1,"version":9,"version_number":1,"entry_id":"SH0001","status":"submitted",
            "answers":{"customer_name":"Karan Sethi","car_photo":["$m1"]},"row_version":2,"created_by":{"id":5,"name":"Priya Ops"},
            "created_at":"2026-11-24T05:30:00Z","submitted_at":"2026-11-24T05:31:00Z","last_change":{},
            "can":{"fill":true,"see":true,"edit":true,"archive":true,"delete":false}}"""
        server.on("GET entry-forms/1/entries", """{"count":1,"next":null,"previous":null,"results":[$entry]}""")
        server.on("GET entries/$e1", entry)
        server.on("GET entries/$e1/activity", "[]")
        server.on("PATCH entries/$e1", entry)
        fun edit() {
            waitFor("SH0001"); compose.onNodeWithText("SH0001").performClick()
            waitFor("page 1 of 1"); compose.onNodeWithContentDescription("More").performClick()
            compose.onNodeWithText("Edit").performClick()
            waitFor("Customer name")
        }
        show()
        waitFor("of 5 completed")
        compose.onNodeWithText("Forms").performClick()
        waitFor("Service history"); compose.onNodeWithText("Service history").performClick()
        edit()
        compose.waitUntil(5_000) {                                                      // the photo already there
            compose.onAllNodes(androidx.compose.ui.test.hasContentDescription("Car photo, sent")).fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithContentDescription("Take a photo").assertExists()             // and more can be added
        compose.onNodeWithContentDescription("Customer name").performTextReplacement("Karan S.")
        afterPause()
        compose.waitUntil(5_000) { data.typed(1, e1) != null }
        compose.onNodeWithContentDescription("Back").performClick()                     // left without saving
        compose.onNodeWithContentDescription("Back").performClick()
        edit()
        waitFor("What you typed earlier is back.")
        compose.onNodeWithText("Karan S.").assertExists()
        shot("ops_entry_fill")
        compose.onNodeWithText("Save").performClick()
        compose.waitUntil(5_000) { server.bodiesOf("PATCH entries/$e1").isNotEmpty() }
        val body = Json.parseToJsonElement(server.bodiesOf("PATCH entries/$e1").single()).jsonObject
        assertEquals(2, body["row_version"]!!.jsonPrimitive.int)
        assertEquals("Karan S.", body["answers"]!!.jsonObject["customer_name"]!!.jsonPrimitive.content)
        assertEquals(m1, body["answers"]!!.jsonObject["car_photo"]!!.jsonArray.single().jsonPrimitive.content)
        compose.waitUntil(5_000) { afterPause(); data.typed(1, e1) == null }               // the server took it
    }

    @Test fun aNewEntrySavedAsADraftStaysOpenForFilesAndKeepsWhatIsTypedNext() {
        val e2 = "eeeeeeee-0000-0000-0000-000000000002"
        server.on("GET entry-forms", """[{"id":1,"key":"handover","name":"Handover check","is_active":true,"entry_prefix":"HC",
            "can":{"fill":true,"see":true,"edit":true,"archive":true,"delete":false},"entries":0,"my_drafts":0,"last_at":null,"version":9}]""")
        server.on("GET form-versions/9", """{"id":9,"checks":[],"pages":[{"id":1,"title":"Handover","visible":true,"gate":false,
            "sections":[{"id":1,"title":"Car","visible":true,"fields":[
              {"key":"customer_name","label":"Customer name","type":"short_text","config":{},"visible":true,"level":"edit"},
              {"key":"car_photo","label":"Car photo","type":"photo","config":{"max_count":3},"visible":true,"level":"edit"}]}]}]}""")
        server.on("GET entry-forms/1/entries", """{"count":0,"next":null,"previous":null,"results":[]}""")
        val draft = """{"id":"$e2","form":1,"version":9,"version_number":1,"entry_id":"","status":"draft",
            "answers":{"customer_name":"Asha"},"row_version":1,"created_by":{"id":5,"name":"Priya Ops"},
            "created_at":"2026-11-24T05:30:00Z","submitted_at":null,"last_change":{},
            "can":{"fill":true,"see":true,"edit":true,"archive":false,"delete":false}}"""
        server.on("POST entry-forms/1/entries", draft)
        server.on("GET entries/$e2", draft)
        show()
        waitFor("of 5 completed")
        compose.onNodeWithText("Forms").performClick()
        waitFor("Handover check"); compose.onNodeWithText("Handover check").performClick()
        waitFor("+ New entry"); compose.onNodeWithText("+ New entry").performClick()
        waitFor("Car photo: save the draft first to add files.")
        compose.onNodeWithContentDescription("Customer name").performTextReplacement("Asha")
        compose.onNodeWithText("Save draft").performClick()
        compose.waitUntil(5_000) { afterPause(); compose.onAllNodes(androidx.compose.ui.test.hasContentDescription("Take a photo")).fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithContentDescription("Customer name").performTextReplacement("Asha Rao")   // the saved draft, still open
        afterPause()
        compose.waitUntil(5_000) { afterPause(); data.typed(1, e2)?.second?.get("customer_name") == "Asha Rao" }
    }

    /** Android Medium SE-C-19: while "Save draft" is on its way, Submit can't be tapped (it was dropped). */
    @Test fun submitWaitsWhileSaveDraftIsOnItsWay() {
        val e2 = "eeeeeeee-0000-0000-0000-000000000002"
        server.on("GET entry-forms", """[{"id":1,"key":"handover","name":"Handover check","is_active":true,"entry_prefix":"HC",
            "can":{"fill":true,"see":true,"edit":true,"archive":true,"delete":false},"entries":0,"my_drafts":0,"last_at":null,"version":9}]""")
        server.on("GET form-versions/9", """{"id":9,"checks":[],"pages":[{"id":1,"title":"Handover","visible":true,"gate":false,
            "sections":[{"id":1,"title":"Car","visible":true,"fields":[
              {"key":"customer_name","label":"Customer name","type":"short_text","config":{},"visible":true,"level":"edit"}]}]}]}""")
        server.on("GET entry-forms/1/entries", """{"count":0,"next":null,"previous":null,"results":[]}""")
        server.on("POST entry-forms/1/entries", """{"id":"$e2","form":1,"version":9,"version_number":1,"entry_id":"","status":"draft",
            "answers":{"customer_name":"Asha"},"row_version":1,"created_by":{"id":5,"name":"Priya Ops"},
            "created_at":"2026-11-24T05:30:00Z","submitted_at":null,"last_change":{},
            "can":{"fill":true,"see":true,"edit":true,"archive":false,"delete":false}}""", lateMs = 3000)
        show()
        waitFor("of 5 completed")
        compose.onNodeWithText("Forms").performClick()
        waitFor("Handover check"); compose.onNodeWithText("Handover check").performClick()
        waitFor("+ New entry"); compose.onNodeWithText("+ New entry").performClick()
        waitFor("Customer name")
        compose.onNodeWithContentDescription("Customer name").performTextReplacement("Asha")
        compose.onNodeWithText("Save draft").performClick()
        waitFor("Saving…")
        compose.onNodeWithText("Submit").assertIsNotEnabled()
    }

    @Test fun aRefusedEntryNamesTheQuestionsToFix() {
        server.on("GET entry-forms", """[{"id":1,"key":"handover","name":"Handover check","is_active":true,"entry_prefix":"HC",
            "can":{"fill":true,"see":true,"edit":true,"archive":true,"delete":false},"entries":0,"my_drafts":0,"last_at":null,"version":9}]""")
        server.on("GET form-versions/9", """{"id":9,"checks":[],"pages":[{"id":1,"title":"Handover","visible":true,"gate":false,
            "sections":[{"id":1,"title":"Car","visible":true,"fields":[
              {"key":"customer_name","label":"Customer name","type":"short_text","config":{},"visible":true,"level":"edit"},
              {"key":"amount","label":"Amount","type":"currency","config":{},"visible":true,"level":"edit"}]}]}]}""")
        server.on("GET entry-forms/1/entries", """{"count":0,"next":null,"previous":null,"results":[]}""")
        server.on("POST entry-forms/1/entries", """{"code":"INVALID_ANSWERS","detail":"Some answers are invalid.","errors":{"amount":"required"}}""", code = 400)
        show()
        waitFor("of 5 completed")
        compose.onNodeWithText("Forms").performClick()
        waitFor("Handover check"); compose.onNodeWithText("Handover check").performClick()
        waitFor("+ New entry"); compose.onNodeWithText("+ New entry").performClick()
        waitFor("Customer name")                       // the form loads first (slow on CI)
        compose.onNodeWithContentDescription("Customer name").performTextReplacement("Asha")
        compose.onNodeWithText("Submit").performClick()
        waitFor("Check: Amount")
    }

    @Test fun theFormsScreensInTheDark() {
        val e1 = "eeeeeeee-0000-0000-0000-000000000001"
        server.on("GET entry-forms", """[{"id":1,"key":"service_history","name":"Service history","is_active":true,"entry_prefix":"SH",
            "can":{"fill":true,"see":true,"edit":true,"archive":true,"delete":false},"entries":1,"my_drafts":1,"last_at":null,"version":9}]""")
        server.on("GET form-versions/9", """{"id":9,"checks":[],"pages":[{"id":1,"title":"Order","visible":true,"gate":false,
            "sections":[{"id":1,"title":"Order details","visible":true,"fields":[
              {"key":"customer_name","label":"Customer name","type":"short_text","config":{},"visible":true,"level":"edit"},
              {"key":"car_photo","label":"Car photo","type":"photo","config":{"max_count":3},"visible":true,"level":"edit"}]}]}]}""")
        val entry = """{"id":"$e1","form":1,"version":9,"version_number":1,"entry_id":"SH0001","status":"submitted",
            "answers":{"customer_name":"Karan Sethi"},"row_version":2,"created_by":{"id":5,"name":"Priya Ops"},
            "created_at":"2026-11-24T05:30:00Z","submitted_at":"2026-11-24T05:31:00Z","last_change":{},
            "can":{"fill":true,"see":true,"edit":true,"archive":true,"delete":false}}"""
        server.on("GET entry-forms/1/entries", """{"count":1,"next":null,"previous":null,"results":[$entry]}""")
        server.on("GET entries/$e1", entry)
        server.on("GET entries/$e1/activity", "[]")
        show(ThemeMode.DARK)
        waitFor("of 5 completed")
        compose.onNodeWithText("Forms").performClick()
        waitFor("1 entry"); shot("ops_forms_dark")
        compose.onNodeWithText("Service history").performClick()
        waitFor("Karan Sethi"); shot("ops_entries_dark")      // its answer line too, not only the ID
        compose.onNodeWithText("SH0001").performClick()
        waitFor("page 1 of 1"); shot("ops_entry_dark")
        compose.onNodeWithContentDescription("More").performClick()
        compose.onNodeWithText("Edit").performClick()
        compose.waitUntil(5_000) { compose.onAllNodes(androidx.compose.ui.test.hasContentDescription("Take a photo")).fetchSemanticsNodes().isNotEmpty() }
        shot("ops_entry_fill_dark")
    }
}
