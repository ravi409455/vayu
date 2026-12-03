package `in`.carcid.vayu.core.forms

import `in`.carcid.vayu.core.rules.Formula
import java.text.NumberFormat
import java.util.Locale

/** How a Calculation reads (the same words as the web's ui/Calc.tsx): [ready] when it is a number. */
data class CalcShown(val text: String, val ready: Boolean) {
    companion object {
        private val WHY = mapOf(
            "DIVIDE_BY_ZERO" to "it would divide by zero",
            "NOT_A_NUMBER" to "an answer it adds up isn't a number",
            "NOT_YES_NO" to "a condition in it isn't a yes or no",
            "CANT_COMPARE" to "it compares answers of different kinds",
            "NOT_A_NUMBER_RESULT" to "its result isn't a number",
            "BAD_ROUND_PLACES" to "a ROUND in it asks for odd places",
            "TOO_BIG" to "the number is too big",
            "CYCLE" to "it uses itself",
        )
        private val FORMS = mapOf("booking" to "Booking", "start" to "Check-in", "inspection" to "Inspection", "end" to "Wrap-up")

        /** 670.0 -> "₹670" for money, 2.5 -> "2.5" otherwise. */
        fun number(f: Field, v: Double): String {
            val n = NumberFormat.getNumberInstance(Locale("en", "IN")).apply { maximumFractionDigits = 4 }.format(v)
            return if (f.config["money"] == true) "₹$n" else n
        }

        /** [names]: ref -> label, for the questions of this form. */
        fun of(f: Field, outcome: Formula.Outcome?, names: Map<String, String>): CalcShown = when (outcome) {
            null -> CalcShown("Not worked out yet", false)
            is Formula.Outcome.Value -> CalcShown(number(f, outcome.value), true)
            is Formula.Outcome.Waiting -> CalcShown("Waiting for " + outcome.refs.joinToString(", ") { r ->
                names[r] ?: "${FORMS[r.substringBefore(".")] ?: "another form"}: ${r.substringAfter(".")}" }, false)
            is Formula.Outcome.Error -> CalcShown("Can't work this out: ${WHY[outcome.code] ?: outcome.code}", false)
        }
    }
}
