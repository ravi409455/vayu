package `in`.carcid.vayu.core.draft

import `in`.carcid.vayu.core.forms.Field
import `in`.carcid.vayu.core.sync.Job
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class LookupEntriesTest {
    private val field = Field("previous_booking", "Previous booking", "lookup", "", false, null, null, true, "edit", mapOf(
        "source" to "start", "show" to listOf("booking.booking_id"), "copy" to listOf("start.checkin_time"),
        "rules" to listOf(mapOf("op" to "same_person"), mapOf("op" to "same_day"), mapOf("op" to "before")), "once" to true))

    private fun job(id: String, arrived: String?, mine: Boolean = true) = Job(id = id, bookingId = id.uppercase(), stage = "submitted",
        customer = "", phone = "", address = "", city = "", car = "", type = "PDI", date = "2026-12-09", time = "10:00",
        assignedToMe = mine, myDraft = null, versions = emptyMap(), arrivedAt = arrived)

    private fun draft(id: String, checkin: String?, picked: String? = null, sent: String? = checkin) = Draft(id, id.uppercase(), "", mapOf("start" to 1), "pdi",
        startedAt = sent, answers = mapOf("start" to buildMap {
            checkin?.let { put("checkin_time", it) }
            picked?.let { put("previous_booking", mapOf("id" to it)) }
        }))

    private val answers = { id: String -> mapOf<String, Any?>("booking_id" to id.uppercase()) }

    @Test fun `earlier check-ins of mine today, synced ones by their arrival, offline ones by their answer`() {
        val jobs = listOf(job("b1", "2026-12-09T09:00:00+05:30"), job("b2", null), job("b9", "2026-12-09T08:00:00+05:30", mine = false))
        val drafts = listOf(draft("b2", "2026-12-09T11:00:00+05:30"), draft("b3", "2026-12-09T13:00:00+05:30"))
        val now = draft("b3", "2026-12-09T13:00:00+05:30")
        val rows = lookupRows(field, "start", now, drafts, jobs, answers, Instant.parse("2026-12-09T08:00:00Z"))
        assertEquals(listOf("b2", "b1"), rows.map { it.id })
        assertEquals(mapOf("start" to mapOf("checkin_time" to "2026-12-09T09:00:00+05:30")), rows.last().copied)
    }

    @Test fun `one another check-in picked drops out, this one's pick stays`() {
        val jobs = listOf(job("b1", "2026-12-09T09:00:00+05:30"), job("b2", "2026-12-09T10:00:00+05:30"))
        val drafts = listOf(draft("b3", "2026-12-09T11:00:00+05:30", picked = "b1"), draft("b4", "2026-12-09T12:00:00+05:30", picked = "b2"))
        val rows = lookupRows(field, "start", drafts[1], drafts, jobs, answers, Instant.now())
        assertEquals(listOf("b3", "b2"), rows.map { it.id })
    }

    @Test fun `a check-in only opened is never listed, one sent or waiting for signal is`() {
        // the page stamps its time as soon as it shows; Send check-in sets startedAt
        val drafts = listOf(draft("b2", "2026-12-09T10:00:00+05:30", sent = null), draft("b5", "2026-12-09T11:00:00+05:30"),
            draft("b3", "2026-12-09T13:00:00+05:30"))
        val rows = lookupRows(field, "start", drafts[2], drafts, emptyList(), answers, Instant.now())
        assertEquals(listOf("b5"), rows.map { it.id })
    }

    @Test fun `a check-in refused for good is not listed, one taken away after it was sent is`() {
        val drafts = listOf(draft("b2", "2026-12-09T10:00:00+05:30").copy(problemCode = JOB_CLOSED),
            draft("b4", "2026-12-09T10:30:00+05:30").copy(problemCode = "INVALID_STAGE"),
            draft("b5", "2026-12-09T11:00:00+05:30").copy(problemCode = "NOT_ASSIGNED", startSent = true),
            draft("b3", "2026-12-09T13:00:00+05:30"))
        val rows = lookupRows(field, "start", drafts[3], drafts, emptyList(), answers, Instant.now())
        assertEquals(listOf("b5"), rows.map { it.id })
    }
}
