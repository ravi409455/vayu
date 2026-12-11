package `in`.carcid.vayu.core.rules

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.int
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** Runs /shared/formula-vectors/eval_vectors.json, the cases the server and the web pass too. */
class FormulaVectorsTest {
    private fun load(name: String): JsonArray {
        val dir = generateSequence(File(System.getProperty("user.dir")).absoluteFile) { it.parentFile }
            .map { File(it, "shared/formula-vectors") }.first { it.isDirectory }
        return Json.parseToJsonElement(File(dir, name).readText()).jsonArray
    }

    private fun value(v: Any?): Any? =
        if (v is Map<*, *>) (v["choice"] as List<*>).let { Formula.Choice(it[0] as String, it[1] as String) } else v

    private fun expected(e: JsonObject): Formula.Outcome = when {
        "value" in e -> Formula.Outcome.Value((JsonLogic.fromJson(e["value"]) as Double))
        "waiting" in e -> Formula.Outcome.Waiting((JsonLogic.fromJson(e["waiting"]) as List<*>).map { it as String })
        else -> Formula.Outcome.Error(e["error"]!!.jsonPrimitive.content)
    }

    @Test fun evalVectors() {
        val failures = load("eval_vectors.json").map { it.jsonObject }.mapNotNull { c ->
            val values = (JsonLogic.fromJson(c["values"]) as Map<*, *>).entries.associate { (k, v) -> k as String to value(v) }
            val got = Formula.evaluate(JsonLogic.fromJson(c["ast"]), values, c["decimals"]!!.jsonPrimitive.int)
            val want = expected(c["expected"]!!.jsonObject)
            if (got == want) null else "${c["name"]}: want=$want got=$got"
        }
        assertTrue("${failures.size} failing:\n" + failures.joinToString("\n"), failures.isEmpty())
    }

    /** Android review SE-A-11: a function or shape this app version doesn't know gives no value, never a crash. */
    @Test fun anUnknownFormulaIsAnErrorNotACrash() {
        val unknownFn = mapOf("fn" to "SUM", "args" to listOf(mapOf("num" to 1), mapOf("num" to 2)))
        assertEquals(Formula.Outcome.Error("UNKNOWN"), Formula.evaluate(unknownFn, emptyMap()))
        val unknownOp = mapOf("op" to "%", "args" to listOf(mapOf("num" to 7), mapOf("num" to 2)))
        assertEquals(Formula.Outcome.Error("UNKNOWN"), Formula.evaluate(unknownOp, emptyMap()))
        assertEquals(Formula.Outcome.Error("UNKNOWN"), Formula.evaluate(mapOf("fn" to "ROUND"), emptyMap()))   // no args
        assertEquals(Formula.Outcome.Error("UNKNOWN"), Formula.evaluate("not a tree", emptyMap()))
    }

    @Test fun roundsLikeTheServer() {
        listOf(Triple(2.675, 2, 2.68), Triple(1.005, 2, 1.01), Triple(-0.5, 0, -1.0), Triple(0.1 + 0.2, 10, 0.3),
            Triple(0.0004, 2, 0.0), Triple(-0.004, 2, 0.0), Triple(999.995, 2, 1000.0), Triple(1e16, 0, 1e16))
            .forEach { (x, places, out) -> assertEquals("$x to $places", out, Formula.roundHalfAway(x, places), 0.0) }
    }

    @Test fun emptyOrMissingWaits() {
        val tree = mapOf("op" to "+", "args" to listOf(mapOf("ref" to "review.a"), mapOf("num" to 1.0)))
        assertEquals(Formula.Outcome.Waiting(listOf("review.a")), Formula.evaluate(tree, emptyMap()))
    }
}
