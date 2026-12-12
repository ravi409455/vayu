package `in`.carcid.vayu.core.sync

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

/** A sync payload like GET sync/jobs returns (apps/bookings/sync.py). */
fun payload(jobs: String, forms: String = "{}", time: String = "2026-11-24T05:00:00Z") = Json.parseToJsonElement("""
    {"server_time":"$time","jobs":[$jobs],"forms":$forms,"changes":[],
     "types":{"pdi":"PDI"},
     "lists":{"city":[{"key":"pune","label":"Pune"}],"car_make_model":[{"key":"nexon","label":"Tata Nexon"}]}}
""").jsonObject

fun job(id: String, stage: String = "assigned", date: String = "2026-11-24", time: String = "15:30",
        version: Int? = 7, mine: Boolean = true, start: Int? = null, end: Int? = null, code: String = "DEMO-$id",
        takenOver: Boolean = false) = """
    {"id":"$id","booking_id":"$code","stage":"$stage","inspection_type":"pdi",
     "answers":{"customer_name":"Arjun Mehta","customer_phone":"+919876500000","address":"MG Road",
                "city":"pune","car_make_model":"nexon","inspection_date":"$date","inspection_time":"$time:00"},
     "assigned_to_me":$mine,"my_draft":null,"taken_over":$takenOver,"versions":{"start":$start,"inspection":$version,"end":$end}}
"""

class JobStoreTest {
    private val file = File(Files.createTempDirectory("vayu").toFile(), "jobs.json")

    @Test fun aCancelledLeadKeepsTheDetailsTheDraftCopied() {
        // the server hides a cancelled booking's details from the expert: answers come empty
        val store = JobStore(file).apply { apply(payload(job("42", stage = "cancelled").replace(
            Regex("\"answers\":\\{[^}]*\\}"), "\"answers\":{}")), 0) }
        assertEquals("", store.jobs().single().customer)
        val kept = mapOf("42" to mapOf<String, Any?>("customer_name" to "Arjun Mehta", "inspection_date" to "2026-11-24", "inspection_time" to "15:30"))
        val j = store.jobs(kept).single()
        assertEquals("Arjun Mehta", j.customer); assertEquals("2026-11-24", j.date); assertEquals("15:30", j.time)
    }

    @Test fun lateMinutesCountFromTheBookedTimeInIndia() {
        val b = mapOf("inspection_date" to "2026-12-07", "inspection_time" to "10:00")
        fun at(s: String) = java.time.OffsetDateTime.parse(s).toInstant()
        assertEquals(40, lateMinutes(b, at("2026-12-07T10:40:30+05:30")))     // the check-in's rules read this (beta #13)
        assertEquals(0, lateMinutes(b, at("2026-12-07T09:30:00+05:30")))      // early is not late
        assertEquals(16, lateMinutes(b, at("2026-12-07T10:15:40+05:30")))     // rounded like the server, not cut to 15 (SE-B-7)
        assertNull(lateMinutes(emptyMap(), at("2026-12-07T10:40:00+05:30")))
        // as the rule engine compares them: a whole number would never match "> settings.late_grace_minutes"
        val rule = mapOf(">" to listOf(mapOf("var" to "timing.late_minutes"), mapOf("var" to "settings.late_grace_minutes")))
        val data = mapOf("timing" to mapOf("late_minutes" to lateMinutes(b, at("2026-12-07T10:40:30+05:30"))?.toDouble()),
            "settings" to mapOf("late_grace_minutes" to 15.0))
        assertEquals(true, `in`.carcid.vayu.core.rules.JsonLogic.evaluate(rule, data))
    }

    @Test fun jobsAreReadWithLabelsAndSurviveARestart() {
        JobStore(file).apply(payload(job("2"), forms = """{"7":{"pages":[]}}"""), phoneNow = 0)
        val j = JobStore(file).jobs().single()                       // a fresh store reads the file
        assertEquals("DEMO-2", j.bookingId)
        assertEquals("Pune", j.city); assertEquals("Tata Nexon", j.car); assertEquals("PDI", j.type)
        assertEquals("15:30", j.time); assertEquals("2026-11-24", j.date)
        assertTrue(JobStore(file).readyOffline(j))
    }

    @Test fun theLeadHasEveryBookingAnswerTheServerSentInWords() {
        val sent = Json.parseToJsonElement("""
            {"server_time":"2026-11-24T05:00:00Z","forms":{},"changes":[],"types":{"pdi":"PDI"},
             "lists":{"city":[{"key":"pune","label":"Pune"}]},"people":{"4":"Vikrant"},
             "booking_fields":[
               {"key":"inspection_type","label":"Type","type":"form_choice","config":{}},
               {"key":"obd","label":"OBD scanning","type":"single_choice","config":{"options":[{"key":"yes","label":"Yes please"}]}},
               {"key":"pending","label":"Pending Amount","type":"calc","config":{"money":true}},
               {"key":"fee","label":"Fee","type":"currency","config":{}},
               {"key":"km","label":"Distance","type":"number","config":{"unit":"km"}},
               {"key":"city","label":"City","type":"master_list","config":{"list":"city"}},
               {"key":"owner","label":"Lead owner","type":"user_picker","config":{}},
               {"key":"stranger","label":"Stranger","type":"user_picker","config":{}},
               {"key":"service","label":"Service history","type":"yes_no","config":{}},
               {"key":"tags","label":"Tags","type":"multi_choice","config":{"options":[{"key":"a","label":"A"}]}},
               {"key":"made","label":"Made","type":"date","config":{}},
               {"key":"paid","label":"Paid at","type":"datetime","config":{}},
               {"key":"empty","label":"Empty","type":"short_text","config":{}}],
             "jobs":[{"id":"2","booking_id":"B2","stage":"assigned","inspection_type":"pdi","versions":{},"answers":{
               "inspection_type":"pdi","obd":"yes","pending":0,"fee":1500,"km":12,"city":"pune","owner":4,"stranger":9,
               "service":false,"tags":["a","typed"],"made":"2026-12-03","paid":"2026-12-03T09:00:00Z","hidden":"x"}}]}""").jsonObject
        JobStore(file).apply(sent, phoneNow = 0)
        assertEquals(listOf("Type" to "PDI", "OBD scanning" to "Yes please", "Pending Amount" to "₹0", "Fee" to "₹1,500",
            "Distance" to "12 km", "City" to "Pune", "Lead owner" to "Vikrant", "Service history" to "No", "Tags" to "A, typed",
            "Made" to "3 Dec 2026", "Paid at" to "3 Dec 2026, 2:30 PM"),
            JobStore(file).jobs().single().details.map { it.second to it.third })
    }

    @Test fun aCancelledJobKeepsOpsReasonAsItsLabel() {
        val p = Json.parseToJsonElement(payload(job("2", stage = "cancelled").replace("\"my_draft\":null", "\"my_draft\":null,\"cancel_reason\":\"customer\"")).toString()
            .replace("\"lists\":{", "\"lists\":{\"cancel_reason\":[{\"key\":\"customer\",\"label\":\"Customer cancelled\"}],")).jsonObject
        JobStore(file).apply(p, phoneNow = 0)
        assertEquals("Customer cancelled", JobStore(file).jobs().single().cancelReason)
    }

    /** F-052: a published form version never changes, so it is parsed once, not on every keystroke. */
    @Test fun aFormVersionIsParsedOnce() {
        val s = JobStore(file)
        s.apply(payload(job("2"), forms = """{"7":{"pages":[]}}"""), phoneNow = 0)
        org.junit.Assert.assertSame(s.tree(7), s.tree(7))
    }

    @Test fun formsAreKeptAcrossSyncsAndDroppedWhenNoJobUsesThem() {
        val s = JobStore(file)
        s.apply(payload(job("1"), forms = """{"7":{"pages":[]}}"""), 0)
        s.apply(payload(job("1")), 0)                                  // server sent nothing new
        assertEquals(setOf(7), s.haveVersions())
        s.apply(payload(job("1", version = 8), forms = """{"8":{"pages":[]}}"""), 0)
        assertEquals(setOf(8), s.haveVersions())
    }

    @Test fun formsADraftIsPinnedToAreKeptWhenTheJobMovesOn() {
        val s = JobStore(file)
        s.apply(payload(job("1"), forms = """{"7":{"pages":[]}}"""), 0)
        s.apply(payload(job("1", version = 8), forms = """{"8":{"pages":[]}}"""), 0, keep = setOf(7))   // Admin published v8
        assertEquals(setOf(7, 8), s.haveVersions())
        s.apply(payload(""), 0, keep = setOf(7))                                // the job left the list
        assertEquals(setOf(7), s.haveVersions())
        s.clear(keep = setOf(7))                                                 // signed out by the server
        assertEquals(setOf(7), JobStore(file).haveVersions())
        assertTrue(JobStore(file).jobs().isEmpty())
    }

    @Test fun aJobWithoutItsFormIsNotReadyOffline() {
        val s = JobStore(file)
        s.apply(payload(job("1")), 0)
        assertFalse(s.readyOffline(s.jobs().single()))
        s.apply(payload(job("2", version = null)), 0)
        assertFalse(s.readyOffline(s.jobs().single()))
    }

    @Test fun theClockOffsetIsServerMinusPhone() {
        val s = JobStore(file)
        val server = java.time.Instant.parse("2026-11-24T05:00:00Z").toEpochMilli()
        s.apply(payload(job("1"), time = "2026-11-24T10:30:00+05:30"), phoneNow = server - 90_000)
        assertEquals(90_000L, s.clockOffset())
        assertEquals("2026-11-24T10:30:00+05:30", s.since())
        assertEquals(server - 90_000, s.syncedAt())
    }

    @Test fun jobsAreSortedByDayThenTimeAndClearForgetsEverything() {
        val s = JobStore(file)
        s.apply(payload(job("a", time = "17:00") + "," + job("b", time = "09:00") + "," + job("c", date = "2026-11-23")), 0)
        assertEquals(listOf("c", "b", "a"), s.jobs().map { it.id })
        s.clear()
        assertTrue(s.jobs().isEmpty()); assertNull(s.since()); assertFalse(file.exists())
        s.apply(payload(job("late")), 0)                              // a sync that finishes after sign-out
        assertFalse(file.exists())
    }

    @Test fun aDamagedFileReadsAsEmpty() {
        file.writeText("{not json")
        assertTrue(JobStore(file).jobs().isEmpty())
    }
}
