package `in`.carcid.vayu.core.forms

import `in`.carcid.vayu.core.rules.Formula
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

/** A Calculation on the phone: worked out live as the server does, read-only, never sent. */
class CalcTest {
    private fun num(n: Double) = mapOf("num" to n)
    private fun ref(r: String) = mapOf("ref" to r)
    private fun op(o: String, a: Any, b: Any) = mapOf("op" to o, "args" to listOf(a, b))

    private fun field(key: String, type: String, config: Map<String, Any?> = emptyMap(), visible: Boolean = true) =
        Field(key, key.replaceFirstChar { it.uppercase() }, type, "", false, null, null, visible, "edit", config)

    private val fee = field("fee", "calc", mapOf("money" to true,
        "ast" to op("+", op("*", ref("inspection.km"), num(2.0)), num(400.0))))
    private val twice = field("twice", "calc", mapOf("ast" to op("*", ref("inspection.fee"), num(2.0))))
    private val tree = FormTree(1, listOf(Page(1, "Page", true, false, null,
        listOf(Section(1, "S", true, null, listOf(field("km", "number"), fee, twice))))), emptyList())

    private fun filled(km: Any?) = Filled(mapOf("inspection" to tree),
        mapOf("inspection" to mapOf("km" to km, "fee" to 1.0)), emptyMap(), "2026-12-02")

    @Test fun workedOutLiveInOrder() {
        val f = filled(10.0)
        assertEquals(CalcShown("₹420", true), f.calcShown("inspection", fee))
        assertEquals(Formula.Outcome.Value(840.0), f.result("inspection").calc["twice"])
    }

    @Test fun waitsForAnEmptyAnswerByItsName() {
        assertEquals(CalcShown("Waiting for Km", false), filled(null).calcShown("inspection", fee))
    }

    @Test fun neitherTypedNorSent() {
        assertFalse(fee.answerable)
        assertFalse(fee.editable)
        assertEquals(mapOf("km" to 10.0), filled(10.0).submittable("inspection"))
    }

    @Test fun readsLikeTheWeb() {
        assertEquals("₹1,500", CalcShown.number(fee, 1500.0))
        assertEquals("2.5", CalcShown.number(twice, 2.5))
        assertEquals(CalcShown("Waiting for Booking: city", false),
            CalcShown.of(fee, Formula.Outcome.Waiting(listOf("booking.city")), emptyMap()))
        assertEquals(CalcShown("Can't work this out: it would divide by zero", false),
            CalcShown.of(fee, Formula.Outcome.Error("DIVIDE_BY_ZERO"), emptyMap()))
        assertEquals(CalcShown("Not worked out yet", false), CalcShown.of(fee, null, emptyMap()))
    }

    @Test fun hiddenCountsAsEmptyAndALoopIsAnError() {
        val hidden = field("fee", "calc", mapOf("ast" to num(1.0)), visible = false)
        val a = field("aa", "calc", mapOf("ast" to ref("inspection.bb")))
        val b = field("bb", "calc", mapOf("ast" to ref("inspection.aa")))
        val t = FormTree(1, listOf(Page(1, "P", true, false, null, listOf(Section(1, "S", true, null, listOf(hidden, a, b))))), emptyList())
        val calc = Filled(mapOf("inspection" to t), emptyMap(), emptyMap(), "2026-12-02").result("inspection").calc
        assertEquals(mapOf("fee" to null, "aa" to Formula.Outcome.Error("CYCLE"), "bb" to Formula.Outcome.Error("CYCLE")), calc)
    }
}
