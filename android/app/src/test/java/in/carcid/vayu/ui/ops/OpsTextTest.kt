package `in`.carcid.vayu.ui.ops

import `in`.carcid.vayu.ui.expert.answered

import `in`.carcid.vayu.core.ops.rows
import `in`.carcid.vayu.ui.expert.whenStamp
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId

/** The words Ops screens show for server values (found testing on a phone). */
class OpsTextTest {
    /** F-051: a place answer missing its longitude shows as it is, never a crash. */
    @Test fun aPlaceWithoutLongitudeDoesNotCrash() {
        assertEquals("12.9716, 77.5946", shown(mapOf("lat" to 12.9716, "lng" to 77.5946)))
        assertEquals("{lat=12.9716}", shown(mapOf("lat" to 12.9716)))
    }

    /** F-037: Ops count an answer the way the expert's page and the rules do (spaces or an empty place are not answers). */
    @Test fun opsCountAnswersLikeTheExpertPage() {
        assertEquals(listOf(false, false, false, false, true, true),
            listOf(null, "  ", emptyList<String>(), emptyMap<String, Any>(), "ok", 0).map { answered(it) })
    }

    @Test fun minutesReadLikeTheWeb() {
        assertEquals("40 min", fmtMinutes(40)); assertEquals("2 h 5 min", fmtMinutes(125)); assertEquals("2 h", fmtMinutes(120))
        assertEquals("4 days 22 h", fmtMinutes(7125)); assertEquals("1 day", fmtMinutes(1440)); assertEquals("—", fmtMinutes(null))
    }

    @Test fun timingFlagsAreTwoSeparateProblems() {
        val b = Bk(Json.parseToJsonElement("""{"timing":{"late_minutes":40,"duration_minutes":25,"late":true,"quick":true,"min_minutes":45,
            "grace_minutes":15,"late_reviewed_by":"ops","late_reviewed_at":"2026-11-24T10:44:00+05:30","quick_reviewed_by":null,"quick_reviewed_at":null}}""").jsonObject)
        assertEquals(listOf("Arrived 40 min late", "Took 25 min (min 45)"), b.flags.map { it.words })
        assertEquals(listOf("ops", ""), b.flags.map { it.reviewedBy })
        assertEquals(emptyList<TimingFlag>(), Bk(Json.parseToJsonElement("{}").jsonObject).flags)   // Experts never get "timing"
    }

    /** In progress before Start inspection reads "Checked in" everywhere (web: stageKey). */
    @Test fun checkedInIsInProgressWithNoStartTap() {
        fun bk(began: String) = Bk(Json.parseToJsonElement("""{"stage":"in_progress","arrived_at":"2026-11-24T10:05:00+05:30","began_at":$began}""").jsonObject)
        assertEquals("checked_in", bk("null").stageKey)
        assertEquals("Checked in" to `in`.carcid.vayu.ui.components.Tone.OK, opsStatus(bk("null")))
        assertEquals("in_progress", bk("\"2026-11-24T10:58:00+05:30\"").stageKey)
        assertEquals("In progress", opsStatus(bk("\"2026-11-24T10:58:00+05:30\"")).first)
        assertEquals("Checked in", STAGE_WORDS["checked_in"])
        assertEquals(listOf("draft", "assigned", "checked_in", "in_progress"), STAGE_WORDS.keys.take(4))
    }

    /** Needs attention: a late arrival, a quick finish, and a wait only once the booked time has passed. */
    @Test fun aWaitNeedsAttentionOnlyAfterTheBookedTime() {
        val waiting = Bk(Json.parseToJsonElement("""{"id":"w","booking_id":"DEMO-2","stage":"in_progress","arrived_at":"2026-11-24T05:35:00Z","began_at":null,
            "answers":{"inspection_date":"2026-11-24","inspection_time":"11:00"}}""").jsonObject)
        val booked = bookedAt(waiting)!!
        assertEquals(emptyList<Need>(), attention(listOf(waiting), booked.minusSeconds(60)))      // before 11:00: waiting is fine
        val n = attention(listOf(waiting), booked.plusSeconds(60)).single()
        assertEquals("Waiting", n.pill)
        assertEquals(`in`.carcid.vayu.ui.components.Tone.WARN, n.tone)
        assertEquals("DEMO-2: waiting " + fmtMinutes(java.time.Duration.between(instantOf("2026-11-24T05:35:00Z"), booked.plusSeconds(60)).toMinutes().toInt()), n.title)
        val flagged = Bk(Json.parseToJsonElement("""{"id":"f","booking_id":"DEMO-9","stage":"completed","arrived_at":"2026-11-24T06:25:00Z","began_at":"2026-11-24T06:30:00Z",
            "answers":{"inspection_date":"2026-11-24","inspection_time":"11:30"},
            "timing":{"late_minutes":25,"duration_minutes":18,"late":true,"quick":true,"min_minutes":40,"grace_minutes":15}}""").jsonObject)
        val rows = attention(listOf(flagged), booked)
        assertEquals(listOf("DEMO-9: arrived late", "DEMO-9: too quick"), rows.map { it.title })
        assertEquals(listOf("25 min", "Too quick"), rows.map { it.pill })
        assertEquals("took 18 min · needs 40", rows[1].detail)
        // reviewed: no longer needs anyone
        val reviewed = Bk(Json.parseToJsonElement(flagged.o.toString().replace("\"grace_minutes\":15", "\"grace_minutes\":15,\"late_reviewed_at\":\"2026-11-24T12:00:00Z\"")).jsonObject)
        assertEquals(listOf("DEMO-9: too quick"), attention(listOf(reviewed), booked).map { it.title })
    }

    @Test fun dashboardRowsAreRead() {
        // the dashboard answers {"rows": [...]}, lists answer {"results": [...]}
        assertEquals(2, Json.parseToJsonElement("""{"rows":[{"a":1},{"a":2}]}""").rows().size)
        assertEquals(1, Json.parseToJsonElement("""{"count":1,"results":[{"a":1}]}""").rows().size)
    }

    @Test fun serverTimesReadInWordsOnThePhoneClock() {
        val today = LocalDate.of(2026, 11, 24)
        val at = OffsetDateTime.of(2026, 11, 24, 14, 14, 0, 0, ZoneId.systemDefault().rules.getOffset(java.time.Instant.now()))
        assertEquals("Today, 2:14\u00A0pm", whenStamp(at.toString(), today))
        assertEquals("Yesterday, 2:14\u00A0pm", whenStamp(at.minusDays(1).toString(), today))
        assertEquals("not a time", whenStamp("not a time", today))
    }

    @Test fun yearsHaveNoCommaButBigNumbersDo() {
        assertEquals("2022", shown(2022.0))
        assertEquals("47,000", shown(47000.0))
    }

    @Test fun aRejectedTypeChangeUsesTypeNames() {
        val l = Labels(types = listOf(Triple("pdi", "PDI", true), Triple("used_car", "Used car", true)))
        assertEquals("The expert had already started a PDI inspection, so your change to Used car wasn't applied.",
            l.typeRejected("Type change to used_car rejected: expert started pdi"))
        assertEquals("something else", l.typeRejected("something else"))
    }

    @Test fun dashboardPeriodsAndTypesReadAsWords() {
        assertEquals("9 Nov", periodLabel("2026-W46"))
        assertEquals("Nov 2026", periodLabel("2026-11"))
        assertEquals("24 Nov", periodLabel("2026-11-24"))
        assertEquals("EV", Labels().type("ev"))
        assertEquals("Used car", Labels().type("used_car"))
    }

    @Test fun aDefectAnswerIsAProblem() {
        val f = `in`.carcid.vayu.core.forms.FormTree.parse(Json.parseToJsonElement("""{"id":1,"pages":[{"id":1,"title":"P","sections":[{"id":1,"title":"S",
            "fields":[{"id":1,"key":"door","label":"Door","type":"single_choice","config":{"options":[{"key":"ok","label":"OK"},
            {"key":"dent","label":"Dent","is_defect":true,"severity":"minor"}]}}]}]}]}""").jsonObject).fields.single()
        assertEquals("Minor", problemOf(f, "dent"))
        assertEquals(null, problemOf(f, "ok"))
    }

    @Test fun dashboardChangesAndRanges() {
        assertEquals(Change("↑ 25", true), change(30.0, 5.0))
        assertEquals(Change("↑ 2", false), change(3.0, 1.0, moreIsBetter = false))
        assertEquals(Change("same", null), change(2.0, 2.0))
        assertEquals(Change("—", null), change(null, 2.0))
        assertEquals("18–24 Nov", rangeLabel(java.time.LocalDate.of(2026, 11, 18), java.time.LocalDate.of(2026, 11, 24)))
        assertEquals("28 Oct – 3 Nov", rangeLabel(java.time.LocalDate.of(2026, 10, 28), java.time.LocalDate.of(2026, 11, 3)))
    }

    @Test fun dashboardPeriodsMatchTheWeb() {
        val d = LocalDate.of(2026, 12, 7)
        assertEquals(d to d, dashPeriod(0, d))
        assertEquals(LocalDate.of(2026, 12, 1) to d, dashPeriod(1, d))
        assertEquals(LocalDate.of(2026, 11, 8) to d, dashPeriod(2, d))
        assertEquals(LocalDate.of(2026, 12, 1) to d, dashPeriod(3, d))                       // This month: from the 1st
        assertEquals(LocalDate.of(2026, 12, 1).let { it to it }, dashPeriod(3, LocalDate.of(2026, 12, 1)))
        val pick = LocalDate.of(2026, 10, 3) to LocalDate.of(2026, 10, 9)
        assertEquals(pick, dashPeriod(4, d, pick))
        assertEquals(LocalDate.of(2026, 11, 8) to d, dashPeriod(4, d))                       // Custom before a pick: 30 days
    }

    @Test fun reportDownloadsAndSharesReadAsWords() {
        val env = OpsEnv(`in`.carcid.vayu.core.api.Me(id = 1, username = "ops", name = "Priya Ops", role = "ops", mustChangePassword = false, theme = "light"), `in`.carcid.vayu.core.ops.OpsData(
            `in`.carcid.vayu.core.api.Api("http://localhost/", `in`.carcid.vayu.core.auth.MemoryTokenStore()), java.io.File("build/tmp-ops")),
            Labels(), { LocalDate.of(2026, 11, 24) }, 0, {}, {})
        fun row(kind: String, changes: String) = Json.parseToJsonElement("""{"kind":"$kind","by":{"name":"Priya Ops"},"changes":$changes}""").jsonObject
        assertEquals("Priya Ops downloaded the report", activityText(row("report_downloaded", """{"revision":2}"""), env))
        assertEquals("Priya Ops accepted the booking", activityText(row("accepted", """{"slot":"2026-10-14 15:30"}"""), env))
        assertEquals("Priya Ops denied the booking · “too far”", activityText(row("denied", """{"reason":"too far"}"""), env))
        assertEquals("Priya Ops denied the booking · Voice note 1:14",
            activityText(row("denied", """{"reason":"","voice":{"id":"v","seconds":74}}"""), env))
        assertEquals("Rescheduled by Priya Ops · expert asked to answer again",
            activityText(row("changed", """{"inspection_time":["10:00","11:00"],"asked_again":true}"""), env))
        assertEquals("Priya Ops shared the report PDF", activityText(row("report_shared", """{"revision":2,"how":"pdf"}"""), env))
        assertEquals("Priya Ops copied the report's check link", activityText(row("report_shared", """{"revision":2,"how":"check_link"}"""), env))
        val done = Json.parseToJsonElement("""{"kind":"finished_without_files","by":{"name":"Priya Ops"},
            "changes":{"stage":["submitted","completed"],"missing":2},"keys":["inspection.front_photos","stage"]}""").jsonObject
        assertEquals("Finished by Priya Ops without 2 files: Front photos", activityText(done, env))
        val why = Json.parseToJsonElement("""{"kind":"finished_without_files","by":{"name":"Priya Ops"},
            "changes":{"stage":["submitted","completed"],"missing":3,"required":1,"reason":"customer_waiting","note":"Called twice"},
            "keys":["inspection.front_photos","stage"]}""").jsonObject
        assertEquals("Finished by Priya Ops without 3 files (1 required): Front photos · customer is waiting · \"Called twice\"", activityText(why, env))
        fun media(kind: String) = Json.parseToJsonElement("""{"kind":"$kind","by":{"name":"Priya Ops"},"changes":{},"keys":["start.selfie"]}""").jsonObject
        assertEquals("Priya Ops replaced a file in Selfie", activityText(media("media_replaced"), env))
        assertEquals("Priya Ops added a file to Selfie", activityText(media("media_added"), env))
        assertEquals("Priya Ops changed Fuel: Petrol → CNG; Seal: empty → Intact",
            activityText(row("key_checks_changed", """{"check.fuel":["Petrol","CNG"],"check.seal":[null,"Intact"]}"""), env) { if (it == "fuel") "Fuel" else "Seal" })
    }

    @Test fun signingOutForgetsDownloadedCopies() {
        val root = kotlin.io.path.createTempDirectory("vayu").toFile(); val cache = kotlin.io.path.createTempDirectory("cache").toFile()
        java.io.File(cache, "media-1").writeText("x"); java.io.File(cache, "reports").mkdirs(); java.io.File(cache, "reports/r.pdf").writeText("x")
        java.io.File(cache, "a.up").writeText("x"); java.io.File(cache, "keep.txt").writeText("x")
        java.io.File(cache, "entry-files").mkdirs(); java.io.File(cache, "entry-files/p.jpg").writeText("x")   // Forms photos
        val tokens = `in`.carcid.vayu.core.auth.MemoryTokenStore()
        `in`.carcid.vayu.Graph(`in`.carcid.vayu.core.api.Api("http://localhost/", tokens), tokens, root, {}, cache).forgetCopies(5)
        assertEquals(listOf("keep.txt"), cache.list()!!.toList())
    }

    @Test fun answerFilterWords() {
        val f = Json.parseToJsonElement("""{"field":"end.paid","label":"Pay later?","options":[{"value":"true","label":"Yes"},{"value":"false","label":"No"}]}""").jsonObject
        assertEquals(listOf("true" to "Yes", "false" to "No", "__none__" to "Not filled"), answerOptions(f))
        assertEquals("Pay later?: Not filled", answerWords(f, "__none__"))
        assertEquals("Pay later?: Yes", answerWords(f, "true"))
        assertEquals(null, answerWords(null, "true"))
    }

    /** Missing files: Ops can tell a phone still sending (wait) from a lost one (upload here). */
    @Test fun thePhoneLineSaysWaitOrUploadHere() {
        val now = OffsetDateTime.parse("2026-11-27T12:00:00+05:30")
        fun phone(seen: String?, files: Int) = Json.parseToJsonElement(
            """{"last_seen_at":${seen?.let { "\"$it\"" } ?: "null"},"files":$files}""").jsonObject
        assertEquals("Imran's phone: seen 10 mins ago, still holds 3 files. Usually wait. If stuck, ask Imran to open Vayu on Wi-Fi.",
            phoneLine("Imran", phone("2026-11-27T11:50:00+05:30", 3), now))
        assertEquals("Imran's phone: not seen for 9 h, still holds 1 file. It may be lost. Get the files from Imran and upload them here.",
            phoneLine("Imran", phone("2026-11-27T03:00:00+05:30", 1), now))
        assertEquals("Imran's phone is signed out or never checked in. Get the files from Imran and upload them here.", phoneLine("Imran", null, now))
        val row = MissingRow.parse(Json.parseToJsonElement("""{"part":"inspection","key":"front","label":"Front","count":2,"required":true,
            "ids":["a","b"],"of":5,"page":"Inspection","section":"Exterior"}""").jsonObject)
        assertEquals(listOf("a", "b"), row.ids); assertEquals(true, row.required); assertEquals("inspection.front", row.id)
    }

    /** A "Hide from customer" file is tagged on the Ops Media screen. */
    @Test fun aHiddenFromCustomerFileIsMarked() {
        val rows = listOf("""{"id":"a","field_key":"pay","kind":"photo","status":"verified","hidden_from_customer":true}""",
            """{"id":"b","field_key":"front","kind":"photo","status":"verified"}""").map { Json.parseToJsonElement(it).jsonObject }
        assertEquals(listOf(true, false), `in`.carcid.vayu.core.ops.MediaItem.list(rows).map { it.hiddenFromCustomer })
    }

    @Test fun anAssignedBookingKeepsItsStageWordAndShowsTheAnswerBesideIt() {
        val tz = java.util.TimeZone.getDefault()
        java.util.TimeZone.setDefault(java.util.TimeZone.getTimeZone("Asia/Kolkata"))
        try {
            fun bk(json: String) = Bk(Json.parseToJsonElement(json).jsonObject)
            val now = java.time.Instant.parse("2026-12-11T05:00:00Z")
            val waiting = bk("""{"stage":"assigned","answer":{"state":"needed","since":"2026-12-11T04:35:00Z","why":"new"}}""")
            assertEquals("Assigned", opsStatus(waiting).first)                       // the stage word stays (plan)
            assertEquals("Waiting for answer · 25 min" to `in`.carcid.vayu.ui.components.Tone.WARN, answerChip(waiting, now))
            val accepted = bk("""{"stage":"assigned","answer":{"state":"accepted","at":"2026-12-11T08:35:00Z"}}""")
            assertEquals("Accepted ${`in`.carcid.vayu.ui.expert.time12("14:05")}" to `in`.carcid.vayu.ui.components.Tone.OK,
                answerChip(accepted, now))   // 12-hour, as web
            assertEquals(null, answerChip(bk("""{"stage":"assigned"}"""), now))      // asked before answers existed
            val denied = bk("""{"stage":"draft","last_deny":{"by":{"id":7,"name":"Vikrant Singh"},"at":"2026-12-11T05:12:00Z","reason":"",
                "voice":{"id":"v","seconds":74}}}""")
            assertEquals("Unassigned", opsStatus(denied).first)
            assertEquals(null, answerChip(denied, now))
            assertEquals("18 min before the visit", beforeVisit("2026-12-11T05:12:00Z", "2026-12-11", "11:00"))   // 10:42 → 11:00
            assertEquals("after the visit time", beforeVisit("2026-12-11T05:42:00Z", "2026-12-11", "11:00"))
            assertEquals(null, beforeVisit("2026-12-11T05:12:00Z", "", "11:00"))
            val t = `in`.carcid.vayu.ui.expert.time12("10:42")
            assertEquals("Denied this at $t", deniedAt("2026-12-11T05:12:00Z", LocalDate.of(2026, 12, 11)))
            assertEquals("Denied this on Wed 9 Dec, $t", deniedAt("2026-12-09T05:12:00Z", LocalDate.of(2026, 12, 11)))
        } finally { java.util.TimeZone.setDefault(tz) }
    }
}
