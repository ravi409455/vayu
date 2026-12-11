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
        assertTrue(store.all().isEmpty())                     // sent: forgotten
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
        assertTrue(store.all().isEmpty())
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
