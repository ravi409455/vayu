package `in`.carcid.vayu.core.draft

import `in`.carcid.vayu.core.api.Api
import `in`.carcid.vayu.core.api.FakeServer
import `in`.carcid.vayu.core.auth.MemoryTokenStore
import `in`.carcid.vayu.core.forms.Fixtures
import `in`.carcid.vayu.core.sync.JobStore
import `in`.carcid.vayu.core.sync.job
import `in`.carcid.vayu.core.sync.payload
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

const val BOOKING = "00000000-0000-0000-0000-000000000002"
private const val OTHER = "00000000-0000-0000-0000-000000000003"

class OutboxTest {
    private val server = FakeServer()
    private val root = Files.createTempDirectory("vayu").toFile()
    private val drafts = DraftStore(File(root, "drafts"))
    private val jobs = JobStore(File(root, "jobs.json")).apply {
        // the check-in also has a Lookup ("Previous booking")
        apply(payload(job(BOOKING, start = 1, end = 9, code = "DEMO-2"), forms = Fixtures.FORMS.replaceFirst("""{"key":"travel"""",
            """{"key":"previous_booking","label":"Previous booking","type":"lookup","helper_text":"","required":false,"visible":true,
            "level":"edit","config":{"source":"start"}},{"key":"travel"""")), 0)
    }
    private val outbox = Outbox(Api(server.url, MemoryTokenStore().apply { save("A", "R") }), drafts, 5) { d ->
        jobs.filled(d.bookingId, d.versions, d.answers, "2026-11-24")
    }

    @After fun stop() = server.stop()

    /** A started, submitted draft with one door photo (10 bytes, sent in 2 parts of 5). */
    private fun ready(): LocalFile {
        val photo = File(drafts.filesDir, "p.jpg").apply { writeBytes(ByteArray(10) { it.toByte() }) }
        val f = LocalFile("11111111-1111-1111-1111-111111111111", "inspection", "door_photos", "photo", photo.path,
            "image/jpeg", "camera", 10, `in`.carcid.vayu.core.sha256(photo), "Door photos 1")
        drafts.save(Draft(BOOKING, "DEMO-2", "Arjun", mapOf("start" to 1, "inspection" to 7, "end" to 9), "pdi",
            answers = mapOf("start" to mapOf("travel" to "car"),
                "inspection" to mapOf("chassis_no" to "MA3", "odometer" to 12450.0, "bonnet" to "ok", "door" to "minor", "door_photos" to listOf(f.id)),
                "end" to mapOf("taking_payment" to false)),
            startedAt = "2026-11-24T15:28:00+05:30", submittedAt = "2026-11-24T16:10:00+05:30", files = listOf(f)))
        server.on("POST media/initiate", """{"id":"0000bbbb-0000-0000-0000-000000000001","status":"pending","part_size":5,
            "parts":[{"part_number":1,"url":"${server.raw("/s3/p1")}"},{"part_number":2,"url":"${server.raw("/s3/p2")}"}]}""")
        server.on("GET media/0000bbbb-0000-0000-0000-000000000001", """{"status":"verified","uploaded_parts":[]}""")
        server.on("PUT /s3/p1", "", headers = mapOf("ETag" to "e1"))
        server.on("PUT /s3/p2", "", headers = mapOf("ETag" to "e2"))
        server.on("POST media/0000bbbb-0000-0000-0000-000000000001/complete", """{"status":"uploaded"}""")
        server.on("POST bookings/$BOOKING/start", """{}""")
        server.on("POST bookings/$BOOKING/submit", """{}""")
        return f
    }

    @Test fun everythingIsSentInOrderWithServerFileIds() = runBlocking {
        ready()
        assertTrue(outbox.run())
        val d = drafts.get(BOOKING)!!
        assertTrue(d.startSent && d.submitSent)
        assertTrue(d.files.single().sent)
        assertEquals("0000bbbb-0000-0000-0000-000000000001", d.files.single().serverId)
        val order = server.requests.map { it.first }
        assertTrue(order.indexOf("POST media/initiate") < order.indexOf("POST bookings/$BOOKING/start"))
        assertTrue(order.indexOf("POST bookings/$BOOKING/submit") < order.indexOf("PUT /s3/p1"))   // answers never wait for bytes
        val start = Json.parseToJsonElement(server.bodiesOf("POST bookings/$BOOKING/start").single()).jsonObject
        assertEquals("car", start["start_answers"]!!.jsonObject["travel"]!!.jsonPrimitive.content)
        val answers = Json.parseToJsonElement(server.bodiesOf("POST bookings/$BOOKING/submit").single()).jsonObject["answers"]!!.jsonObject
        val insp = answers["inspection"]!!.jsonObject
        assertEquals("0000bbbb-0000-0000-0000-000000000001", insp["door_photos"]!!.jsonArray.single().jsonPrimitive.content)   // the server's id, not the phone's
        assertEquals("12450", insp["odometer"].toString())                                       // whole numbers stay whole
        val complete = Json.parseToJsonElement(server.bodiesOf("POST media/0000bbbb-0000-0000-0000-000000000001/complete").single()).jsonObject
        assertEquals(2, complete["parts"]!!.jsonArray.size)
    }

    @Test fun progressCopiesGoAt1hThen1h30Then2hOnlyAndDiscardsCopyGoesAsIs() = runBlocking {
        assertEquals(listOf(0, 1, 2, 3, 3), listOf(59L, 60L, 95L, 120L, 600L).map {
            progressDue("2026-11-24T15:28:00+05:30", java.time.OffsetDateTime.parse("2026-11-24T15:28:00+05:30").toInstant().plusSeconds(it * 60)) })
        assertEquals(0, progressDue(null, java.time.Instant.now()))
        val start = java.time.OffsetDateTime.parse("2026-11-24T15:28:00+05:30").toInstant()
        var now = start.plusSeconds(95 * 60)
        val timers = mutableListOf<String>()
        val box = Outbox(Api(server.url, MemoryTokenStore().apply { save("A", "R") }), drafts, 5, { now }, { id, at -> timers += "$id@$at" }) { d ->
            jobs.filled(d.bookingId, d.versions, d.answers, "2026-11-24") }
        drafts.save(Draft(BOOKING, "DEMO-2", "Arjun", mapOf("start" to 1, "inspection" to 7, "end" to 9), "pdi",
            answers = mapOf("start" to mapOf("travel" to "car"), "inspection" to mapOf("odometer" to 12450.0)),
            startedAt = "2026-11-24T15:28:00+05:30"))
        server.on("POST bookings/$BOOKING/start", """{}""")
        server.on("POST bookings/$BOOKING/progress", """{"kept":true}""")
        box.run()
        assertEquals(listOf("$BOOKING@2026-11-24T15:28:00+05:30"), timers)              // its timers are set at check-in
        val sent = server.bodiesOf("POST bookings/$BOOKING/progress")
        assertEquals(1, sent.size)                                                         // two were due: one copy
        assertEquals("12450", Json.parseToJsonElement(sent.single()).jsonObject["answers"]!!.jsonObject["inspection"]!!.jsonObject["odometer"].toString())
        box.run()
        assertEquals(1, server.bodiesOf("POST bookings/$BOOKING/progress").size)           // nothing new due
        drafts.update(BOOKING) { it.copy(progressCopy = mapOf("odometer" to 7.0), answers = it.answers - "inspection") }
        box.run()
        val discard = server.bodiesOf("POST bookings/$BOOKING/progress").last()
        assertEquals("7", Json.parseToJsonElement(discard).jsonObject["answers"]!!.jsonObject["inspection"]!!.jsonObject["odometer"].toString())
        assertEquals(null, drafts.get(BOOKING)!!.progressCopy)
        now = start.plusSeconds(121 * 60)
        box.run(); box.run()
        assertEquals(3, server.bodiesOf("POST bookings/$BOOKING/progress").size)           // the 2 h one, once
    }

    /** This check-in's answer [key] holds [OTHER], a lead on the phone whose check-in is [other]. */
    private fun picking(other: Draft, key: String = "previous_booking") {
        ready()
        drafts.save(other)
        server.on("GET bookings/$OTHER/media", "[1]")                  // a damaged reply: OTHER stays unsent, whatever the order
        drafts.update(BOOKING) { it.copy(answers = it.answers + ("start" to mapOf("travel" to "car",
            key to mapOf("id" to OTHER, "label" to "DEMO-1")))) }
    }

    /** Sent on the phone (Send check-in), not at the server yet. */
    private val sentOffline = Draft(OTHER, "DEMO-1", "Asha", mapOf("start" to 1, "inspection" to 7, "end" to 9), "pdi",
        startedAt = "2026-11-24T14:00:00+05:30", reconcile = true)

    @Test fun aCheckInWaitsForTheLeadItPickedToBeSentFirst() = runBlocking {
        picking(sentOffline)
        assertFalse(outbox.run())                                       // tried again later
        assertTrue(server.bodiesOf("POST bookings/$BOOKING/start").isEmpty())
        assertEquals("Waits for DEMO-1 to be sent first", drafts.get(BOOKING)!!.problem)
        drafts.update(OTHER) { it.copy(startSent = true) }
        outbox.run()
        assertEquals(1, server.bodiesOf("POST bookings/$BOOKING/start").size)
        assertEquals(null, drafts.get(BOOKING)!!.problem)
    }

    @Test fun aPickedCheckInThatCanNeverGoIsNotWaitedFor() = runBlocking {
        // never sent, taken away, refused (update the app), no forms on the phone, submitted alone: the server decides
        listOf(sentOffline.copy(startedAt = null), sentOffline.copy(problemCode = "NOT_ASSIGNED"),
            sentOffline.copy(problemCode = "APP_TOO_OLD"), sentOffline.copy(versions = mapOf("start" to 1)),
            sentOffline.copy(submitSent = true, reconcile = false)).forEachIndexed { i, other ->
            picking(other)
            drafts.update(BOOKING) { it.copy(startSent = false, submitSent = false) }
            outbox.run()
            assertEquals("case $i", i + 1, server.bodiesOf("POST bookings/$BOOKING/start").size)
        }
    }

    @Test fun aCheckInTakenAwayDoesNotWaitAndKeepsItsReason() = runBlocking {
        picking(sentOffline)
        drafts.update(BOOKING) { it.copy(problem = "Given to another expert.", problemCode = "NOT_ASSIGNED") }
        server.on("POST bookings/$BOOKING/start", """{"code":"NOT_ASSIGNED","detail":"Given to another expert."}""", code = 403)
        outbox.run()
        assertEquals(1, server.bodiesOf("POST bookings/$BOOKING/start").size)     // not held: tried, refused again
        assertEquals(1, server.bodiesOf("POST bookings/$BOOKING/submit").size)    // so the submit goes alone
    }

    @Test fun onlyALookupAnswerIsWaitedFor() = runBlocking {
        picking(sentOffline, key = "travel_ref")                        // an answer with an "id", not a Lookup
        outbox.run()
        assertEquals(1, server.bodiesOf("POST bookings/$BOOKING/start").size)
    }

    @Test fun runningAgainSendsNothingTwice() = runBlocking {
        ready()
        outbox.run()
        val before = server.requests.size
        assertTrue(outbox.run())
        assertEquals(before, server.requests.size)
    }

    @Test fun withoutSignalItAsksToTryLater() = runBlocking {
        ready()
        server.stop()
        assertFalse(outbox.run())
        assertFalse(drafts.get(BOOKING)!!.startSent)
    }

    @Test fun aJobTakenAwayStillSendsTheSubmitForOps() = runBlocking {
        ready()
        server.on("POST bookings/$BOOKING/start", """{"code":"NOT_ASSIGNED","detail":"This job is no longer assigned to you."}""", 409)
        outbox.run()
        val d = drafts.get(BOOKING)!!
        assertFalse(d.startSent)
        assertTrue(d.submitSent)
        assertEquals(null, d.problemCode)                    // the submit went through and cleared it
        // F-222: the start never reached the server, so the submit says whether the time was checked
        val submit = Json.parseToJsonElement(server.bodiesOf("POST bookings/$BOOKING/submit").single()).jsonObject
        assertEquals("false", submit["unverified_time"]!!.jsonPrimitive.content)
    }

    /** Check-in, then the Start inspection tap, then the wrap-up: each with the phone's own time. */
    @Test fun theStartTapGoesBetweenTheCheckInAndTheSubmit() = runBlocking {
        ready()
        server.on("POST bookings/$BOOKING/begin", """{"booking":{},"server_time":"2026-11-24T10:41:00Z"}""")
        drafts.update(BOOKING) { it.copy(beganAt = "2026-11-24T15:35:00+05:30", unverifiedTime = true) }
        assertTrue(outbox.run())
        val order = server.requests.map { it.first }
        assertTrue(order.indexOf("POST bookings/$BOOKING/start") < order.indexOf("POST bookings/$BOOKING/begin"))
        assertTrue(order.indexOf("POST bookings/$BOOKING/begin") < order.indexOf("POST bookings/$BOOKING/submit"))
        val begin = Json.parseToJsonElement(server.bodiesOf("POST bookings/$BOOKING/begin").single()).jsonObject
        assertEquals("2026-11-24T15:35:00+05:30", begin["client_began_at"]!!.jsonPrimitive.content)
        assertEquals("true", begin["unverified_time"]!!.jsonPrimitive.content)
        val submit = Json.parseToJsonElement(server.bodiesOf("POST bookings/$BOOKING/submit").single()).jsonObject
        assertEquals("2026-11-24T16:10:00+05:30", submit["client_submitted_at"]!!.jsonPrimitive.content)
        assertTrue(drafts.get(BOOKING)!!.beginSent)
        outbox.run()
        assertEquals(1, server.bodiesOf("POST bookings/$BOOKING/begin").size)       // sent once
    }

    /** No signal (or the server down) for the tap: it waits on the phone, the submit waits behind it, both go later. */
    @Test fun aStartTapWithoutSignalIsKeptAndSentLaterBeforeTheSubmit() = runBlocking {
        ready()
        drafts.update(BOOKING) { it.copy(beganAt = "2026-11-24T15:35:00+05:30") }
        server.on("POST bookings/$BOOKING/begin", """{"detail":"down"}""", 503)
        assertFalse(outbox.run())
        drafts.get(BOOKING)!!.let { assertTrue(it.startSent); assertFalse(it.beginSent); assertFalse(it.submitSent) }
        assertTrue(server.bodiesOf("POST bookings/$BOOKING/submit").isEmpty())
        server.on("POST bookings/$BOOKING/begin", """{"booking":{},"server_time":"2026-11-24T10:41:00Z"}""")
        assertTrue(outbox.run())
        drafts.get(BOOKING)!!.let { assertTrue(it.beginSent); assertTrue(it.submitSent) }
    }

    /** The check-in hasn't reached the server (e.g. released meanwhile): said on the draft, and the submit still goes for Ops. */
    @Test fun aStartTapTheServerRefusesDoesNotHoldTheSubmit() = runBlocking {
        ready()
        drafts.update(BOOKING) { it.copy(beganAt = "2026-11-24T15:35:00+05:30") }
        server.on("POST bookings/$BOOKING/begin", """{"code":"NOT_CHECKED_IN","detail":"Check in first, then start the inspection."}""", 409)
        outbox.run()
        val d = drafts.get(BOOKING)!!
        assertTrue("a refused tap is never tried again", d.beginSent)
        assertTrue(d.submitSent)
        assertEquals(1, server.bodiesOf("POST bookings/$BOOKING/begin").size)
        outbox.run()
        assertEquals("not sent again", 1, server.bodiesOf("POST bookings/$BOOKING/begin").size)
    }

    /** Review blocker: work already on the server (a reinstalled app resends it with a new request id) is done, not stuck. */
    @Test fun aSubmitTheServerAlreadyHasCountsAsSent() = runBlocking {
        ready()
        server.on("POST bookings/$BOOKING/submit", """{"code":"ALREADY_SUBMITTED","detail":"Already submitted; Ops can edit it."}""", 409)
        outbox.run()
        val d = drafts.get(BOOKING)!!
        assertTrue(d.submitSent)
        assertFalse("nothing left to send, so sign-out isn't blocked", d.unsent)
        assertEquals("ALREADY_SUBMITTED", d.problemCode)                   // said, and kept off the tidy-up (it may differ)
        assertEquals("This lead was already submitted from your account; Ops can edit it on the web.", d.problem)   // the phone's own words
    }

    /** The same after a start the server refuses because the lead is past starting (the submit then goes alone). */
    @Test fun aRepeatedStartAndSubmitOnWorkAlreadySentFinish() = runBlocking {
        ready()
        server.on("POST bookings/$BOOKING/start", """{"code":"INVALID_STAGE","detail":"A submitted lead cannot be started."}""", 409)
        server.on("POST bookings/$BOOKING/submit", """{"code":"ALREADY_SUBMITTED","detail":"Already submitted; Ops can edit it."}""", 409)
        outbox.run()
        val d = drafts.get(BOOKING)!!
        assertTrue(d.submitSent); assertEquals("ALREADY_SUBMITTED", d.problemCode); assertFalse(d.unsent)
    }

    @Test fun aJobClosedOnTheServerSaysSoAndStopsTrying() = runBlocking {
        ready()
        server.on("POST media/initiate", """{"code":"NOT_FOUND","detail":"Booking not found."}""", 404)
        outbox.run()
        val d = drafts.get(BOOKING)!!
        assertEquals(JOB_CLOSED, d.problemCode)
        assertEquals(CLOSED_TEXT, d.problem)
        assertTrue(d.unsent)                                   // still blocks sign-out until discarded
        val tries = server.requests.size
        outbox.run()
        assertEquals(tries, server.requests.size)              // no more calls for a closed job
    }

    @Test fun aRefusedStartOnAClosedJobIsTheSame() = runBlocking {
        ready()
        server.on("POST bookings/$BOOKING/start", """{"code":"BOOKING_CLOSED","detail":"closed"}""", 409)
        outbox.run()
        assertEquals(JOB_CLOSED, drafts.get(BOOKING)!!.problemCode)
    }

    @Test fun aRefusedSubmitIsKeptAndExplained() = runBlocking {
        ready()
        server.on("POST bookings/$BOOKING/submit", """{"code":"INVALID_ANSWERS","detail":"Some answers are invalid.","errors":{"odometer":"OUT_OF_RANGE"}}""", 400)
        outbox.run()
        val d = drafts.get(BOOKING)!!
        assertFalse(d.submitSent)
        assertEquals("INVALID_ANSWERS", d.problemCode)
        assertNotNull(d.problem)
        assertEquals(null, d.submittedAt)                                  // unlocked: the expert can fix it
        assertEquals(mapOf("odometer" to "OUT_OF_RANGE"), d.fieldErrors)    // and sees which answer
        val sent = server.bodiesOf("POST bookings/$BOOKING/submit").size
        outbox.run()
        assertEquals(sent, server.bodiesOf("POST bookings/$BOOKING/submit").size)   // no re-sending a refused submit
        assertEquals(emptyMap<String, String>(), drafts.get(BOOKING)!!.withAnswer("inspection", "odometer", 1.0).fieldErrors)
    }

    @Test fun theServersOwnWordsForARefusedAnswerAreShown() = runBlocking {
        // M-1: the Admin's check message reaches the expert, not a code
        ready()
        server.on("POST bookings/$BOOKING/submit", """{"code":"INVALID_ANSWERS","detail":"Some answers are invalid.",
            "errors":{"odometer":"check_failed","door":"required"},"messages":{"odometer":"Odometer must be under 9,99,999 km."}}""", 400)
        outbox.run()
        assertEquals(mapOf("odometer" to "Odometer must be under 9,99,999 km.", "door" to "required"), drafts.get(BOOKING)!!.fieldErrors)
        assertEquals("Odometer must be under 9,99,999 km.", `in`.carcid.vayu.core.forms.refusalText(drafts.get(BOOKING)!!.fieldErrors["odometer"]!!))
    }

    @Test fun aFileThatArrivesDamagedIsSentAgainLater() = runBlocking {
        ready()
        server.on("POST media/0000bbbb-0000-0000-0000-000000000001/complete", """{"status":"failed"}""")
        outbox.run()
        val f = drafts.get(BOOKING)!!.files.single()
        assertFalse(f.sent)
        assertNotNull(f.error)
    }

    @Test fun theDraftSurvivesARestartAndCountsWhatIsUnsent() {
        ready()
        val again = DraftStore(File(root, "drafts"))
        val d = again.get(BOOKING)!!
        assertEquals(12450.0, d.answer("inspection", "odometer"))
        assertEquals(1 to 1, again.unsentCounts())
        assertEquals(0L, again.clearSentCopies())             // an unsent file is never cleared
        assertTrue(File(d.files.single().path).exists())
        again.discard(BOOKING)
        assertFalse(File(d.files.single().path).exists())
        assertEquals(null, again.get(BOOKING))
    }

    /** F-222: the check-in time is judged when it is stamped, not when the draft was first opened. */
    @Test fun aClockThatStopsBeingCheckedBeforeTheCheckInMarksItUnverified() = runBlocking {
        ready()
        drafts.update(BOOKING) { it.copy(startedAt = null, submittedAt = null, unverifiedTime = false) }   // opened while the time was checked
        `in`.carcid.vayu.ui.expert.InspectionModel(drafts, jobs, BOOKING, { java.time.Instant.now() }, {}, verified = { false }).sendCheckIn()
        val d = drafts.get(BOOKING)!!
        assertTrue(d.startedAt != null)
        assertTrue(d.unverifiedTime)
    }

    @Test fun aSentFileRemovedOnThePhoneIsTakenBackOnTheServer() = runBlocking {
        val f = ready()
        outbox.run()
        server.on("DELETE media/0000bbbb-0000-0000-0000-000000000001", "", 204)
        drafts.update(BOOKING) { it.copy(submittedAt = null) }                              // still editing
        val model = `in`.carcid.vayu.ui.expert.InspectionModel(drafts, jobs, BOOKING, { java.time.Instant.now() }, {})
        model.removeFile("inspection", "door_photos", f.id)
        assertEquals(listOf("0000bbbb-0000-0000-0000-000000000001"), drafts.get(BOOKING)!!.discards)
        outbox.run()
        assertEquals(1, server.bodiesOf("DELETE media/0000bbbb-0000-0000-0000-000000000001").size)
        assertTrue(drafts.get(BOOKING)!!.discards.isEmpty())
    }

    @Test fun filesFromBeforeArePickedUpWhenTheServerSaysTheFieldIsFull() = runBlocking {
        ready()
        server.on("POST media/initiate", """{"code":"TOO_MANY","detail":"'door_photos' takes at most 1."}""", 409)
        server.on("GET bookings/$BOOKING/media", """[{"id":"0000aaaa-0000-0000-0000-000000000001","field_key":"door_photos","kind":"photo","status":"verified"},
            {"id":"0000aaaa-0000-0000-0000-000000000002","field_key":"door_photos","kind":"photo","status":"pending"}]""")
        server.on("DELETE media/0000aaaa-0000-0000-0000-000000000002", "", 204)
        outbox.run()
        val d = drafts.get(BOOKING)!!
        val old = d.files.single { it.serverId == "0000aaaa-0000-0000-0000-000000000001" }
        assertTrue(old.sent)                                                               // the finished one is back in the answers
        assertTrue((d.answer("inspection", "door_photos") as List<*>).contains(old.id))
        assertEquals(1, server.bodiesOf("DELETE media/0000aaaa-0000-0000-0000-000000000002").size)                         // the half-sent one stops counting
    }

    @Test fun aFileTheServerRefusesIsExplainedAndTheRestIsSent() = runBlocking {
        val f = ready()
        server.on("POST media/initiate", """{"code":"TOO_LARGE","detail":"A photo may be at most 25 MB."}""", 400)
        assertTrue(outbox.run())
        val d = drafts.get(BOOKING)!!
        assertTrue(d.submitSent)                                                // the answers went on without the refused file
        val insp = Json.parseToJsonElement(server.bodiesOf("POST bookings/$BOOKING/submit").single()).jsonObject["answers"]!!.jsonObject["inspection"]!!.jsonObject
        assertEquals(0, insp["door_photos"]!!.jsonArray.size)
        val refused = d.files.single()
        assertTrue(refused.refused)
        assertEquals("A photo may be at most 25 MB.", refused.error)             // the server's reason is shown
        val tries = server.bodiesOf("POST media/initiate").size
        outbox.run()
        assertEquals(tries, server.bodiesOf("POST media/initiate").size)        // not asked again and again
        // locked after Submit, yet the refused file can be removed, and then nothing is left to send
        `in`.carcid.vayu.ui.expert.InspectionModel(drafts, jobs, BOOKING, { java.time.Instant.now() }, {})
            .removeFile("inspection", "door_photos", f.id)
        assertTrue(drafts.get(BOOKING)!!.files.isEmpty())
        assertFalse(drafts.get(BOOKING)!!.unsent)
    }

    @Test fun aFileRefusedAtUploadTimeAfterTheLeadClosedNoLongerBlocksSignOut() = runBlocking {
        // N-1: registered and submitted, then Ops cancelled; the phone asks again before sending the bytes
        ready()
        drafts.update(BOOKING) { d -> d.copy(startSent = true, submitSent = true,
            files = d.files.map { it.copy(serverId = "0000bbbb-0000-0000-0000-000000000001") }) }
        server.on("POST media/initiate", """{"code":"BOOKING_CLOSED","detail":"A cancelled lead takes no new files."}""", 409)
        assertTrue(outbox.run())
        val f = drafts.get(BOOKING)!!.files.single()
        assertTrue(f.refused && !f.sent)
        assertEquals("A cancelled lead takes no new files.", f.error)          // the server's reason is shown
        assertFalse(drafts.get(BOOKING)!!.unsent)                               // sign-out is no longer blocked
        val tries = server.bodiesOf("POST media/initiate").size
        outbox.run()
        assertEquals(tries, server.bodiesOf("POST media/initiate").size)        // not retried for ever
    }

    @Test fun aRefusalWhilePickingUpFilesFromBeforeIsSaidNotDropped() = runBlocking {
        // N-5: the lead was deleted or moved away: "files from before" answers 404
        ready()
        drafts.update(BOOKING) { it.copy(reconcile = true) }
        server.on("GET bookings/$BOOKING/media", """{"code":"NOT_FOUND","detail":"Booking not found."}""", 404)
        outbox.run()
        val d = drafts.get(BOOKING)!!
        assertEquals(JOB_CLOSED, d.problemCode)                                 // Uploads offers Discard
        assertNotNull(d.problem)
    }

    @Test fun aDraftKeepsTheBookingsAnswersForWhenTheLeadLeavesTheList() {
        // N-6: rules on booking.* still see the booking once the lead is off the list
        val d = Draft(BOOKING, "DEMO-2", "Arjun", mapOf("inspection" to 7), "pdi", bookingAnswers = mapOf("city" to "pune"))
        assertEquals(mapOf("city" to "pune"), Draft.fromJson(d.toJson()).bookingAnswers)
        val off = jobs.filled("00000000-0000-0000-0000-000000000009", mapOf("inspection" to 7), emptyMap(), "2026-11-24", d.bookingAnswers)
        assertEquals("pune", off?.booking?.get("city"))
    }

    @Test fun aFileThatFailsTheServersCheckLaterIsSentAgainAndKeptUntilChecked() = runBlocking {
        ready()
        server.on("GET media/0000bbbb-0000-0000-0000-000000000001", """{"status":"uploaded","uploaded_parts":[]}""")
        assertFalse(outbox.run())                                               // waits for the server's check
        assertTrue(drafts.get(BOOKING)!!.files.single().sent)
        assertEquals(0L, drafts.clearSentCopies())                             // "Free up" never drops an unchecked copy
        server.on("GET media/0000bbbb-0000-0000-0000-000000000001", """{"status":"failed","uploaded_parts":[]}""")
        outbox.run()
        val before = server.bodiesOf("PUT /s3/p1").size
        server.on("GET media/0000bbbb-0000-0000-0000-000000000001", """{"status":"verified","uploaded_parts":[]}""")
        assertTrue(outbox.run())
        assertTrue(server.bodiesOf("PUT /s3/p1").size > before)                // sent again
        val f = drafts.get(BOOKING)!!.files.single()
        assertTrue(f.sent && f.verified)
        assertFalse(drafts.get(BOOKING)!!.unsent)
        assertEquals(10L, drafts.clearSentCopies())
    }

    @Test fun aPhotoDamagedOnThePhoneIsGivenUpForARetakeNotSentForever() = runBlocking {
        // F-3 (sanity test 2026-12-11): a crash lost the photo's bytes after its hash was taken
        val f = ready()
        server.on("GET media/0000bbbb-0000-0000-0000-000000000001", """{"status":"uploaded","uploaded_parts":[]}""")
        outbox.run()
        File(f.path).writeBytes(ByteArray(10))                                  // what the disk kept
        server.on("GET media/0000bbbb-0000-0000-0000-000000000001", """{"status":"failed","uploaded_parts":[]}""")
        outbox.run()
        val sends = server.bodiesOf("PUT /s3/p1").size
        outbox.run()
        assertEquals(sends, server.bodiesOf("PUT /s3/p1").size)                // not sent again
        val g = drafts.get(BOOKING)!!.files.single()
        assertTrue(g.refused)
        assertEquals("This photo got damaged on the phone. Remove it and take it again.", g.error)
        assertFalse(drafts.get(BOOKING)!!.unsent)                               // no longer holds "Files arriving"
    }

    @Test fun oneBadDraftDoesNotStopTheOthers() = runBlocking {
        ready()
        val other = "00000000-0000-0000-0000-000000000003"
        drafts.save(Draft(other, "DEMO-3", "Meera", mapOf("inspection" to 7), "pdi", startedAt = "2026-11-24T15:28:00+05:30",
            startSent = true, submittedAt = "2026-11-24T16:10:00+05:30"))
        val shaky = Outbox(Api(server.url, MemoryTokenStore().apply { save("A", "R") }), drafts, 5) { d ->
            check(d.bookingId != other) { "a form rule that never settles" }
            jobs.filled(d.bookingId, d.versions, d.answers, "2026-11-24")
        }
        assertFalse(shaky.run())                                                // tried again later
        assertTrue(drafts.get(BOOKING)!!.submitSent)                           // the good one went
        assertNotNull(drafts.get(other)!!.problem)                              // the bad one says so
    }

    /** Android review High 1 (2026-12-11): a server error on one lead holds only that lead; the others
     *  still go this run, whichever order the phone tries them in. */
    @Test fun aServerErrorOnOneLeadDoesNotHoldTheOthers() = runBlocking {
        ready()
        val failing = listOf("00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000009")
        failing.forEachIndexed { i, id ->
            drafts.save(Draft(id, "DEMO-${i + 7}", "Meera", mapOf("start" to 1, "inspection" to 7, "end" to 9), "pdi",
                startedAt = "2026-11-24T15:28:00+05:30", startSent = true, submittedAt = "2026-11-24T16:10:00+05:30"))
            server.on("POST bookings/$id/submit", """{"detail":"Server error."}""", code = 500)
        }
        val any = Outbox(Api(server.url, MemoryTokenStore().apply { save("A", "R") }), drafts, 5) { d ->
            jobs.filled(BOOKING, d.versions, d.answers, "2026-11-24")     // the same forms for every lead
        }
        assertFalse(any.run())                                                  // the failing ones are tried again later
        assertTrue(drafts.get(BOOKING)!!.submitSent)                           // the good one went anyway
        assertTrue(drafts.get(BOOKING)!!.files.single().sent)
        failing.forEach { id ->
            assertTrue(server.requests.any { it.first == "POST bookings/$id/submit" })   // each was tried
            assertFalse(drafts.get(id)!!.submitSent)                           // and kept for the next run
        }
    }

    /** Android review High 2 (2026-12-11): storage refusing a part with 403 (its 1-hour link ran out on a
     *  slow upload), 408 or 429 is not final: the file is kept and sent again next run with fresh links. */
    @Test fun aPartStorageRefusesForNowIsSentAgainNextRun() = runBlocking {
        for (status in listOf(403, 408, 429)) {
            drafts.discard(BOOKING)
            val f = ready()
            server.on("PUT /s3/p2", "", code = status)
            assertFalse(outbox.run())                                          // tried again later
            val held = drafts.get(BOOKING)!!.files.single()
            assertFalse("$status is not final", held.refused)
            assertFalse(held.sent)
            server.on("PUT /s3/p2", "", headers = mapOf("ETag" to "e2"))      // storage takes it now
            outbox.run()
            assertTrue("$status: sent on the next run", drafts.get(BOOKING)!!.files.single { it.id == f.id }.sent)
        }
    }

    /** Owner, 2026-12-11 (security follow-up to High 2): a file storage keeps refusing is tried for at most
     *  4 hours from its first failure; then it is given up, said, and no longer holds sign-out. */
    @Test fun aFileStorageKeepsRefusingIsGivenUpAfterFourHours() = runBlocking {
        ready()
        server.on("PUT /s3/p2", "", code = 403)
        var clock = java.time.Instant.parse("2026-11-24T10:00:00Z")
        val box = Outbox(Api(server.url, MemoryTokenStore().apply { save("A", "R") }), drafts, 5, now = { clock }) { d ->
            jobs.filled(d.bookingId, d.versions, d.answers, "2026-11-24")
        }
        box.run()
        clock = clock.plusSeconds(4 * 3600 - 60)                               // 3 h 59 min: still tried
        box.run()
        assertFalse(drafts.get(BOOKING)!!.files.single().refused)
        clock = clock.plusSeconds(60)                                         // 4 hours: given up
        box.run()
        val f = drafts.get(BOOKING)!!.files.single()
        assertTrue(f.refused)
        assertNotNull(f.error)
        assertFalse(drafts.get(BOOKING)!!.unsent)                              // sign-out no longer held
    }

    /** A file that goes in the end starts its 4 hours afresh if it fails again later. */
    @Test fun aFileThatWentForgetsItsFailures() = runBlocking {
        ready()
        server.on("PUT /s3/p2", "", code = 503)
        outbox.run()
        assertNotNull(drafts.get(BOOKING)!!.files.single().failingSince)
        server.on("PUT /s3/p2", "", headers = mapOf("ETag" to "e2"))
        outbox.run()
        assertEquals(null, drafts.get(BOOKING)!!.files.single().failingSince)
    }

    /** Android Medium SE-A-3: the server refusing to say how a sent file is (the lead moved away: 403) is
     *  not "checked": the phone keeps its copy (and its backup) and says so; only a file gone (404) is done. */
    @Test fun aFileTheServerWontReportOnIsKeptNotCountedChecked() = runBlocking {
        val f = ready()
        server.on("GET media/0000bbbb-0000-0000-0000-000000000001", """{"status":"uploaded","uploaded_parts":[]}""")
        outbox.run()                                                           // sent, the server still checking
        server.on("GET media/0000bbbb-0000-0000-0000-000000000001", """{"code":"NOT_ASSIGNED","detail":"Not yours."}""", code = 403)
        outbox.run()
        val kept = drafts.get(BOOKING)!!.files.single()
        assertFalse(kept.verified)
        assertTrue(kept.refused)                                               // sign-out is not held for it
        assertNotNull(kept.error)
        assertTrue(File(f.path).exists())
        drafts.update(BOOKING) { it.copy(submitSent = false) }                // a submit still to go (held by a take-over…)
        outbox.run()
        // the server has the file: it stays in the answers
        assertTrue(server.bodiesOf("POST bookings/$BOOKING/submit").last().contains("0000bbbb-0000-0000-0000-000000000001"))
    }

    /** Android Medium SE-B-8: a photo added to a lead that was submitted (locked) or discarded meanwhile is
     *  not kept and never crashes the app. */
    @Test fun aFileAddedToALockedOrGoneDraftIsNotKept() = runBlocking {
        ready()                                                                // submitted: locked
        val model = `in`.carcid.vayu.ui.expert.InspectionModel(drafts, jobs, BOOKING, { java.time.Instant.now() }, {})
        val late = File(drafts.filesDir, "late.jpg").apply { writeBytes(ByteArray(4)) }
        model.addFile("inspection", "door_photos", "photo", late, "image/jpeg", "camera", "Door photos 2", single = false)
        assertEquals(1, drafts.get(BOOKING)!!.files.size)
        assertFalse(late.exists())
        drafts.discard(BOOKING)
        val gone = File(drafts.filesDir, "gone.jpg").apply { writeBytes(ByteArray(4)) }
        model.addFile("inspection", "door_photos", "photo", gone, "image/jpeg", "camera", "Door photos 2", single = false)
        assertFalse(gone.exists())
    }

    /** Android review SE-B-7: before the check-in is stamped, "how late" comes from the corrected time (the
     *  phone's own clock may be off), the same the send box will use. */
    @Test fun howLateBeforeTheCheckInUsesTheCorrectedTime() {
        drafts.save(Draft(BOOKING, "DEMO-2", "Arjun", mapOf("start" to 1, "inspection" to 7, "end" to 9), "pdi"))   // not checked in yet
        val corrected = java.time.Instant.parse("2026-11-24T10:20:00Z")      // 15:50 in India: 20 min after the 15:30 booking
        val model = `in`.carcid.vayu.ui.expert.InspectionModel(drafts, jobs, BOOKING, { corrected }, {})
        assertEquals(20.0, model.filled()!!.answers["timing"]!!["late_minutes"])
    }

    /** A file storage can never take (too large, a bad request) is still refused for good. */
    @Test fun aPartStorageRefusesForGoodStaysRefused() = runBlocking {
        ready()
        server.on("PUT /s3/p2", "", code = 413)
        outbox.run()
        assertTrue(drafts.get(BOOKING)!!.files.single().refused)
    }

    /** Android review High 3 (2026-12-11): a submit waits, untried, while Ops have the lead; a refusal
     *  because Ops took it over since the last sync keeps it too; after Give back it goes. */
    @Test fun aSubmitWaitsWhileOpsHaveTheLeadAndGoesOnceGivenBack() = runBlocking {
        ready()
        var taken = true
        val box = Outbox(Api(server.url, MemoryTokenStore().apply { save("A", "R") }), drafts, 5, takenOver = { taken }) { d ->
            jobs.filled(d.bookingId, d.versions, d.answers, "2026-11-24")
        }
        assertTrue(box.run())                                                  // nothing to retry meanwhile
        assertTrue(server.requests.none { it.first == "POST bookings/$BOOKING/submit" })
        assertEquals(TAKEN_OVER, drafts.get(BOOKING)!!.problemCode)
        assertFalse(drafts.get(BOOKING)!!.submitSent)
        taken = false                                                          // the sync was older than the take-over
        server.on("POST bookings/$BOOKING/submit", """{"code":"TAKEN_OVER","detail":"Ops took this inspection over."}""", code = 409)
        box.run()
        assertFalse(drafts.get(BOOKING)!!.submitSent)
        assertEquals(TAKEN_OVER, drafts.get(BOOKING)!!.problemCode)
        server.on("POST bookings/$BOOKING/submit", """{}""")                  // given back
        box.run()
        assertTrue(drafts.get(BOOKING)!!.submitSent)
        assertEquals(null, drafts.get(BOOKING)!!.problemCode)
    }

    /** F-222: a check-in made on a phone whose clock wasn't checked that day says so to the server. */
    @Test fun theStartAndSubmitSayWhetherThePhoneTimeWasChecked() = runBlocking {
        ready()
        drafts.update(BOOKING) { it.copy(unverifiedTime = true) }
        outbox.run()
        val start = Json.parseToJsonElement(server.bodiesOf("POST bookings/$BOOKING/start").single()).jsonObject
        val submit = Json.parseToJsonElement(server.bodiesOf("POST bookings/$BOOKING/submit").single()).jsonObject
        assertEquals("true", start["unverified_time"]!!.jsonPrimitive.content)
        assertEquals("true", submit["unverified_time"]!!.jsonPrimitive.content)     // every submit says it too
    }

    @Test fun theStartSendsTheFormVersionsThePhonePinned() = runBlocking {
        ready()
        outbox.run()
        val start = Json.parseToJsonElement(server.bodiesOf("POST bookings/$BOOKING/start").single()).jsonObject
        assertEquals(7, start["form_version"]!!.jsonPrimitive.content.toInt())
        assertEquals(1, start["start_version"]!!.jsonPrimitive.content.toInt())
        assertEquals(9, start["end_version"]!!.jsonPrimitive.content.toInt())
    }

    @Test fun aVersionTooOldIsExplainedAndNotRetried() = runBlocking {
        ready()
        server.on("POST bookings/$BOOKING/start", """{"code":"FORM_VERSION_OLD","detail":"This form was replaced before the job started. Ops have been told."}""", 409)
        outbox.run()
        val d = drafts.get(BOOKING)!!
        assertEquals(JOB_CLOSED, d.problemCode)
        assertEquals("This form was replaced before the job started. Ops have been told.", d.problem)
        val tries = server.bodiesOf("POST bookings/$BOOKING/start").size
        outbox.run()
        assertEquals(tries, server.bodiesOf("POST bookings/$BOOKING/start").size)
    }
}
