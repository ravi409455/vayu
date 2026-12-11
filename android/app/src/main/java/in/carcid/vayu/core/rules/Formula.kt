package `in`.carcid.vayu.core.rules

import java.math.BigDecimal
import java.math.MathContext
import java.math.RoundingMode

/**
 * Works out a Calculation question (docs/plan-review-and-calculation.md). The server parses the
 * formula and sends its tree (config.ast); the phone only evaluates trees, live, as the expert
 * answers. The server works the value out again on submit, and its value is the one kept.
 * Proven by /shared/formula-vectors/eval_vectors.json, which the server and the web pass too.
 *
 * A tree is plain Kotlin as JsonLogic.fromJson gives it: maps of {"num"}, {"text"}, {"bool"},
 * {"ref"}, {"op", "args"} or {"fn", "args"}.
 */
object Formula {

    /** A "choose one" answer: equal to its key and to its label. */
    data class Choice(val key: String, val label: String)

    sealed interface Outcome {
        data class Value(val value: Double) : Outcome
        data class Waiting(val refs: List<String>) : Outcome
        data class Error(val code: String) : Outcome
    }

    private class Fail(val code: String) : RuntimeException(code)

    /** The answers a tree names, in the order they first appear. */
    fun refs(tree: Any?): List<String> {
        val out = mutableListOf<String>()
        fun walk(n: Any?) {
            val m = n as? Map<*, *> ?: return
            (m["ref"] as? String)?.let { if (it !in out) out += it }
            (m["args"] as? List<*>)?.forEach(::walk)
        }
        walk(tree)
        return out
    }

    /**
     * The empty answers [tree] needs: an IF waits only for its taken branch once its condition can
     * be worked out (owner, 2026-12-08). An empty or failing condition: both branches count.
     */
    private fun needed(tree: Any?, values: Map<String, Any?>): Set<String> {
        val out = mutableSetOf<String>()
        fun walk(n: Any?) {
            val m = n as? Map<*, *> ?: return
            (m["ref"] as? String)?.let { if (values[it] == null) out += it; return }
            val args = (m["args"] as? List<*>).orEmpty()
            if (m["fn"] != "IF") { args.forEach(::walk); return }
            val before = out.size
            walk(args[0])
            if (out.size == before) {
                try { walk(if (truth(run(args[0], values))) args[1] else args[2]); return } catch (_: Fail) {}
            }
            walk(args[1]); walk(args[2])
        }
        walk(tree)
        return out
    }

    /**
     * [values]: ref -> Double, String, Boolean, Choice, or null for an empty answer. An empty
     * answer it needs makes it wait; one only in an IF branch not taken doesn't.
     */
    fun evaluate(tree: Any?, values: Map<String, Any?>, decimals: Int = 0): Outcome = try {
        val need = needed(tree, values)
        val waiting = refs(tree).filter { it in need }
        if (waiting.isNotEmpty()) Outcome.Waiting(waiting)
        else when (val v = run(tree, values)) {
            is Double -> Outcome.Value(roundHalfAway(v, decimals))
            else -> Outcome.Error("NOT_A_NUMBER_RESULT")
        }
    } catch (e: Fail) {
        Outcome.Error(e.code)
    } catch (e: RuntimeException) {
        // a formula shape this app version doesn't know (a newer server's function…): no value, never
        // a crash while the form is drawn (Android review SE-A-11)
        Outcome.Error("UNKNOWN")
    }

    /**
     * Decimal rounding, the same on every platform: to 15 significant digits first (drops float
     * noise: 1.005 is stored as 1.00499...), then half away from zero to [places].
     */
    fun roundHalfAway(x: Double, places: Int): Double {
        if (!x.isFinite()) throw Fail("TOO_BIG")
        val d15 = BigDecimal(x).round(MathContext(15, RoundingMode.HALF_EVEN))
        val out = if (d15.abs() >= BigDecimal.TEN.pow(15)) d15 else d15.setScale(places, RoundingMode.HALF_UP)
        return out.toDouble() + 0.0                  // + 0.0 turns -0.0 into 0.0
    }

    private fun num(v: Any?): Double = v as? Double ?: throw Fail("NOT_A_NUMBER")
    private fun truth(v: Any?): Boolean = v as? Boolean ?: throw Fail("NOT_YES_NO")
    private fun finite(x: Double): Double = if (x.isFinite()) x else throw Fail("TOO_BIG")

    private fun equal(a: Any?, b: Any?): Boolean = when {
        a is Choice && b is Choice -> a.key == b.key
        a is Choice || b is Choice -> {
            val c = (a as? Choice ?: b) as Choice
            val other = if (a is Choice) b else a
            other is String && other.lowercase() in listOf(c.key.lowercase(), c.label.lowercase())
        }
        a is Boolean && b is Boolean -> a == b
        a is Boolean || b is Boolean -> {
            val flag = (a as? Boolean ?: b) as Boolean
            val other = if (a is Boolean) b else a
            other is String && other.lowercase() == (if (flag) "yes" else "no")
        }
        a is String && b is String -> a.lowercase() == b.lowercase()
        a is Double && b is Double -> a == b
        else -> false
    }

    private fun order(op: String, a: Any?, b: Any?): Boolean {
        val c = when {
            a is String && b is String -> a.lowercase().compareTo(b.lowercase())
            a is Double && b is Double -> a.compareTo(b)
            else -> throw Fail("CANT_COMPARE")
        }
        return when (op) { "<" -> c < 0; ">" -> c > 0; "<=" -> c <= 0; else -> c >= 0 }
    }

    private fun run(n: Any?, values: Map<String, Any?>): Any? {
        val m = n as Map<*, *>
        return when {
            "num" in m -> (m["num"] as Number).toDouble()
            "text" in m -> m["text"]
            "bool" in m -> m["bool"]
            "ref" in m -> values[m["ref"]]
            "op" in m -> operator(m["op"] as String, m["args"] as List<*>, values)
            else -> function(m["fn"] as String, m["args"] as List<*>, values)
        }
    }

    private fun operator(op: String, args: List<*>, values: Map<String, Any?>): Any {
        if (op == "neg") return -num(run(args[0], values)) + 0.0
        val a = run(args[0], values)
        val b = run(args[1], values)
        if (op == "=" || op == "<>") return equal(a, b) == (op == "=")
        if (op in listOf("<", ">", "<=", ">=")) return order(op, a, b)
        val x = num(a)
        val y = num(b)
        if (op == "/" && y == 0.0) throw Fail("DIVIDE_BY_ZERO")
        return finite(when (op) { "+" -> x + y; "-" -> x - y; "*" -> x * y; "/" -> x / y; else -> throw Fail("UNKNOWN") })
    }

    private fun function(fn: String, args: List<*>, values: Map<String, Any?>): Any? {
        if (fn == "IF") return run(if (truth(run(args[0], values))) args[1] else args[2], values)
        if (fn == "AND" || fn == "OR" || fn == "NOT") {
            val flags = args.map { truth(run(it, values)) }      // every one checked, as elsewhere
            return when (fn) { "AND" -> flags.all { it }; "OR" -> flags.any { it }; else -> !flags[0] }
        }
        val nums = args.map { num(run(it, values)) }
        return when (fn) {
            "ABS" -> kotlin.math.abs(nums[0])
            "MIN" -> nums.min()
            "MAX" -> nums.max()
            "ROUND" -> {
                val places = nums[1]
                if (places != kotlin.math.floor(places) || places < 0 || places > 10) throw Fail("BAD_ROUND_PLACES")
                roundHalfAway(nums[0], places.toInt())
            }
            else -> throw Fail("UNKNOWN")                          // a function this app version doesn't know
        }
    }
}
