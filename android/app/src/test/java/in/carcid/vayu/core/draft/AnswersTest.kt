package `in`.carcid.vayu.core.draft

import `in`.carcid.vayu.core.api.Api
import `in`.carcid.vayu.core.api.FakeServer
import `in`.carcid.vayu.core.auth.MemoryTokenStore
import `in`.carcid.vayu.core.sync.Job
import `in`.carcid.vayu.ui.expert.askLabel
import `in`.carcid.vayu.ui.expert.denyWaiting
import `in`.carcid.vayu.ui.expert.needsAnswer
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

private const val OTHER = "00000000-0000-0000-0000-000000000003"

/** Experts Accept or Deny their leads (docs/plan-booking-acknowledgement.md): the phone's side. */
class AnswersTest {
    private val server = FakeServer()
    private val root = Files.createTempDirectory("vayu").toFile()
    private val store = AnswerStore(File(root, "answers.json"))
    private val drafts = DraftStore(File(root, "drafts"))
    private val api = Api(server.url, MemoryTokenStore().apply { save("A", "R") })

    @After fun stop() = server.stop()

    private fun accept(id: String = BOOKING, time: String = "15:30") =
        LeadAnswer(id, "DEMO-2", "u-$id-$time", true, "2026-11-24", time, "2026-11-24T09:00:00Z")

    private fun lead(answer: String? = "needed", time: String = "15:30", why: String = "new") = Job(BOOKING, "DEMO-2", "assigned", "Arjun",
        "", "", "", "", "PDI", "2026-11-24", time, true, null, versions = emptyMap(), answer = answer, askedWhy = why)

    @Test fun anAcceptGoesBeforeTheCheckInOfTheSameLead() = runBlocking {
        store.put(accept())
        drafts.save(Draft(BOOKING, "DEMO-2", "Arjun", mapOf("inspection" to 7), "pdi", startedAt = "2026-11-24T15:28:00+05:30"))
        server.on("POST bookings/$BOOKING/answer", """{"id":"$BOOKING"}""")
        server.on("POST bookings/$BOOKING/start", """{}""")
        val outbox = Outbox(api, drafts, 5, answers = store) { null }
        outbox.run()
        val order = server.requests.map { it.first }
        assertTrue(order.indexOf("POST bookings/$BOOKING/answer") == 0)
        val body = Json.parseToJsonElement(server.bodiesOf("POST bookings/$BOOKING/answer").single()).jsonObject
        assertEquals("accept", body["answer"]!!.jsonPrimitive.content)
        assertEquals("15:30", body["slot_time"]!!.jsonPrimitive.content)
        assertTrue(store.unsent().isEmpty())                  // sent: not sent again
        assertTrue(store.of(BOOKING)!!.sent)
    }

    @Test fun aSentAnswerStaysUntilTheDownloadedLeadsShowIt() = runBlocking {
        store.put(accept().copy(askedSince = "s1"))
        server.on("POST bookings/$BOOKING/answer", """{"id":"$BOOKING"}""")
        sendAnswers(api, store, 5)
        val asked = lead().copy(askedSince = "s1")
        assertFalse(needsAnswer(asked, store.of(BOOKING)))                  // the list hasn't caught up: no ask again
        store.prune(mapOf(BOOKING to ("needed" to "s1")))                   // a download from before the answer
        assertFalse(needsAnswer(asked, store.of(BOOKING)))
        assertTrue(needsAnswer(lead().copy(askedSince = "s2"), store.of(BOOKING)))   // Ops asked again since
        store.prune(mapOf(BOOKING to ("accepted" to "s1")))
        assertNull(store.of(BOOKING))                                       // the leads show it: done
    }

    @Test fun aSentDenyKeepsTheLeadHiddenUntilItLeavesTheList() = runBlocking {
        store.put(accept().copy(accept = false, reason = "Too far"))
        server.on("POST bookings/$BOOKING/answer", "", 204)
        sendAnswers(api, store, 5)
        assertTrue(denyWaiting(store.of(BOOKING)))
        store.prune(emptyMap())                                             // the lead is gone from his list
        assertNull(store.of(BOOKING))
    }

    @Test fun aRefusalForALeadNoLongerHisIsDropped() {
        store.put(accept().copy(refused = "No longer yours."))
        store.prune(emptyMap())
        assertNull(store.of(BOOKING))
    }

    @Test fun aServerErrorOnOneAnswerHoldsOnlyThatLeadsCheckIn() = runBlocking {
        store.put(accept())
        drafts.save(Draft(BOOKING, "DEMO-2", "Arjun", mapOf("inspection" to 7), "pdi", startedAt = "2026-11-24T15:28:00+05:30"))
        drafts.save(Draft(OTHER, "DEMO-3", "Ravi", mapOf("inspection" to 7), "pdi", startedAt = "2026-11-24T15:28:00+05:30"))
        server.on("POST bookings/$BOOKING/answer", """{"code":"SERVER_ERROR","detail":"Oops."}""", 500)
        val worked = mutableListOf<String>()
        assertFalse(Outbox(api, drafts, 5, answers = store) { worked += it.bookingId; null }.run())
        assertTrue(OTHER in worked)                                         // the other lead's check-in still goes
        assertFalse(BOOKING in worked)                                      // this one waits for its Accept
        assertEquals(1, store.unsent().size)
    }

    @Test fun aFileStoreHiccupIsTriedAgainAndKeepsTheVoiceNote() = runBlocking {
        val voice = File(root, "v.m4a").apply { writeBytes(ByteArray(10)) }
        store.put(LeadAnswer(BOOKING, "DEMO-2", "d1", false, "2026-11-24", "15:30", "2026-11-24T09:00:00Z",
            voicePath = voice.path, voiceSeconds = 14, voiceUuid = "v1"))
        server.on("POST media/initiate", """{"id":"0000cccc-0000-0000-0000-000000000001","status":"pending","part_size":10,
            "parts":[{"part_number":1,"url":"${server.raw("/s3/v1")}"}]}""")
        server.on("GET media/0000cccc-0000-0000-0000-000000000001", """{"status":"pending","uploaded_parts":[]}""")
        server.on("PUT /s3/v1", "", 403)
        assertEquals(setOf(BOOKING), sendAnswers(api, store, 5))
        assertNull(store.of(BOOKING)!!.refused)
        assertTrue(voice.exists())
        assertEquals(64, store.of(BOOKING)!!.voiceSha.length)                // hashed when sent, off the screen
    }

    @Test fun aChangeToAnOlderAnswerLeavesANewerOneAlone() {
        store.put(accept())
        val newer = accept().copy(uuid = "newer", accept = false)
        store.put(newer)
        store.update(BOOKING, accept().uuid) { it.copy(refused = "late") }
        assertNull(store.of(BOOKING)!!.refused)
    }

    @Test fun noSignalKeepsTheAnswerAndHoldsTheRest() = runBlocking {
        store.put(accept())
        val nowhere = Api("http://127.0.0.1:1/", MemoryTokenStore().apply { save("A", "R") })      // no signal
        assertFalse(Outbox(nowhere, drafts, 5, answers = store) { null }.run())
        assertEquals(1, store.unsent().size)
    }

    @Test fun aRefusedAnswerIsSaidOnceOnTheLeadThenForgotten() = runBlocking {
        store.put(accept())
        server.on("POST bookings/$BOOKING/answer", """{"code":"TIME_CHANGED","detail":"The lead's time changed. Look at the new time and answer again."}""", 409)
        sendAnswers(api, store, 5)
        assertEquals("The lead's time changed. Look at the new time and answer again.", store.of(BOOKING)!!.refused)
        assertTrue(store.unsent().isEmpty())                  // not sent again
        store.remove(BOOKING)
        assertNull(store.of(BOOKING))
    }

    @Test fun aVoiceDenySendsTheFileFirstThenTheDenyWithItsId() = runBlocking {
        val voice = File(root, "v.m4a").apply { writeBytes(ByteArray(10) { it.toByte() }) }
        store.put(LeadAnswer(BOOKING, "DEMO-2", "d1", false, "2026-11-24", "15:30", "2026-11-24T09:00:00Z",
            voicePath = voice.path, voiceSeconds = 14, voiceSize = 10, voiceSha = "ab".repeat(32), voiceUuid = "v1"))
        server.on("POST media/initiate", """{"id":"0000cccc-0000-0000-0000-000000000001","status":"pending","part_size":10,
            "parts":[{"part_number":1,"url":"${server.raw("/s3/v1")}"}]}""")
        server.on("GET media/0000cccc-0000-0000-0000-000000000001", """{"status":"pending","uploaded_parts":[]}""")
        server.on("PUT /s3/v1", "", headers = mapOf("ETag" to "e1"))
        server.on("POST media/0000cccc-0000-0000-0000-000000000001/complete", """{"status":"uploaded"}""")
        server.on("POST bookings/$BOOKING/answer", "", 204)
        sendAnswers(api, store, 5)
        val initiate = Json.parseToJsonElement(server.bodiesOf("POST media/initiate").single()).jsonObject
        assertEquals("_deny_voice", initiate["field_key"]!!.jsonPrimitive.content)
        assertEquals("audio", initiate["kind"]!!.jsonPrimitive.content)
        val deny = Json.parseToJsonElement(server.bodiesOf("POST bookings/$BOOKING/answer").single()).jsonObject
        assertEquals("0000cccc-0000-0000-0000-000000000001", deny["voice"]!!.jsonPrimitive.content)
        assertEquals("14", deny["voice_seconds"]!!.jsonPrimitive.content)
        assertTrue(store.unsent().isEmpty())
        assertFalse(voice.exists())                           // the note leaves the phone once sent
    }

    @Test fun aNewerAnswerReplacesTheOldOneAndItsVoiceNote() {
        val old = File(root, "old.m4a").apply { writeText("x") }
        store.put(accept().copy(accept = false, voicePath = old.path))
        store.put(accept())
        assertEquals(1, store.all().size)
        assertTrue(store.of(BOOKING)!!.accept)
        assertFalse(old.exists())
    }

    @Test fun whichLeadsWaitForHisAnswer() {
        assertTrue(needsAnswer(lead(), null))
        assertFalse(needsAnswer(lead(answer = "accepted"), null))
        assertFalse(needsAnswer(lead(answer = null), null))                 // given before answers existed
        assertFalse(needsAnswer(lead(), accept()))                          // answered on this phone, waits for signal
        assertTrue(needsAnswer(lead(time = "17:00"), accept()))             // Ops moved it since: asked again
        assertTrue(needsAnswer(lead(), accept().copy(refused = "No.")))
        assertFalse(needsAnswer(lead().copy(stage = "in_progress"), null))
        assertTrue(denyWaiting(accept().copy(accept = false)))
        assertFalse(denyWaiting(accept()))
        assertEquals("Needs your answer", askLabel(lead()))
        assertEquals("Time changed · needs your answer", askLabel(lead(why = "time_changed")))
    }
}
