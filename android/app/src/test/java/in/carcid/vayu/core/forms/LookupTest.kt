package `in`.carcid.vayu.core.forms

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class LookupTest {
    private val config = mapOf(
        "show" to listOf("booking.booking_id", "booking.customer_name"),
        "copy" to listOf("booking.customer_name"),
        "rules" to listOf(mapOf("op" to "same_person"), mapOf("op" to "same_day"), mapOf("op" to "before")),
        "once" to true)
    private fun at(t: String) = Instant.parse("2026-12-09T${t}:00Z")
    private fun entry(id: String, mine: Boolean, t: String?) =
        LookupEntry(id, mine, t?.let(::at), mapOf("booking" to mapOf("booking_id" to id, "customer_name" to "Name $id")))

    private val entries = listOf(
        entry("AA1", mine = true, "04:00"), entry("AA2", mine = true, "06:00"), entry("AA3", mine = false, "05:00"),
        entry("AA4", mine = true, "09:00"), entry("OLD", mine = true, null),
        LookupEntry("DAY", true, Instant.parse("2026-12-08T04:00:00Z"), emptyMap()))

    @Test fun `my own earlier check-ins of the day, newest first, with what a pick copies`() {
        val rows = Lookup.rows(config, entries, at("08:00"), self = "AA5", answers = emptyMap(), taken = emptySet(), current = null)
        assertEquals(listOf("AA2", "AA1"), rows.map { it.id })
        assertEquals(mapOf("id" to "AA2", "label" to "AA2 · Name AA2", "copied" to mapOf("booking" to mapOf("customer_name" to "Name AA2"))),
            rows.first().answer)
    }

    @Test fun `one already picked is left out unless it is this answer, and this entry never shows`() {
        val rows = Lookup.rows(config, entries, at("08:00"), self = "AA2", answers = emptyMap(), taken = setOf("AA1"), current = null)
        assertEquals(emptyList<String>(), rows.map { it.id })
        val kept = Lookup.rows(config, entries, at("08:00"), self = "AA5", answers = emptyMap(), taken = setOf("AA1"), current = "AA1")
        assertEquals(listOf("AA2", "AA1"), kept.map { it.id })
    }

    @Test fun `oldest first, and an equals rule on an answer`() {
        val c = config + mapOf("order" to "oldest", "rules" to listOf(mapOf("op" to "equals", "ref" to "booking.booking_id", "value" to "AA3")))
        assertEquals(listOf("AA3"), Lookup.rows(c, entries, at("08:00"), "AA5", emptyMap(), emptySet(), null).map { it.id })
    }

    @Test fun `a label splits into name, ID and address, and the time on the right`() {
        assertEquals(LookupLines("Mohan Rathi", "MO00375 · 2118, MG Road", "07:45 AM"),
            lookupLines("MO00375 · Mohan Rathi · 2118, MG Road · 11-12-2026 07:45 AM", "11-12-2026"))
        // another day keeps a short date
        assertEquals("10 Dec, 06:40 PM", lookupLines("VE11872 · Venkat · 10-12-2026 06:40 PM", "11-12-2026").time)
        // no booking ID or time: first part bold, the rest grey
        assertEquals(LookupLines("Swift", "Petrol · 45000", ""), lookupLines("Swift · Petrol · 45000", "11-12-2026"))
        assertEquals(LookupLines("AA30001", "", ""), lookupLines("AA30001", "11-12-2026"))
        // a date-shaped answer with no real month shows as written
        assertEquals("13-00-2026 07:45 AM", lookupLines("Swift · 13-00-2026 07:45 AM", "11-12-2026").time)
    }
}
