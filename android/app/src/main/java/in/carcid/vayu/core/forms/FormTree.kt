package `in`.carcid.vayu.core.forms

import `in`.carcid.vayu.core.s

import `in`.carcid.vayu.core.rules.FormRules
import `in`.carcid.vayu.core.rules.JsonLogic
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject

/** The parts an inspection goes through, in order: check-in, the custom form, wrap-up. */
val PARTS = listOf("start", "inspection", "end")

data class Option(val key: String, val label: String, val isDefect: Boolean, val severity: String?,
                  /** The colour Admin set: "ok" green, "warn" amber, "bad" red, "muted" grey. */
                  val tone: String? = null,
                  /** "Clears the other answers" (multi choice): it stands alone, like "OK". */
                  val alone: Boolean = false) {
    /** Its colour when chosen: the one Admin set; else amber for a minor problem, red for a worse
     *  one; else none (light blue). Green only when Admin marks it (owner, 2026-12-08). The server's
     *  apps.forms.fieldtypes.option_tone and the web's optionTone are the same rule. */
    val chosenTone: String? get() = tone?.takeIf { it in TONES }
        ?: if (!isDefect) null else if ((severity ?: "minor") == "minor") "warn" else "bad"

    companion object { val TONES = setOf("ok", "warn", "bad", "muted") }
}

data class Field(
    val key: String, val label: String, val type: String, val help: String,
    val required: Boolean, val requiredIf: Any?, val showIf: Any?, val visible: Boolean,
    /** "edit" or "view" for this person (hidden fields never reach the phone). */
    val level: String,
    val config: Map<String, Any?>,
) {
    @Suppress("UNCHECKED_CAST")
    val options: List<Option> by lazy { (config["options"] as? List<Map<String, Any?>>).orEmpty().mapNotNull {
        val key = it["key"] as? String ?: return@mapNotNull null          // a broken option is left out, not a crash
        Option(key, (it["label"] as? String) ?: key, it["is_defect"] == true, it["severity"] as? String, it["tone"] as? String,
            it["alone"] == true)
    } }
    /** What this type is (FieldTypes: one place per type). */
    val fieldType: FieldType get() = FieldTypes.of(type)
    val editable: Boolean get() = level == "edit" && fieldType.answerable
    /** Never typed by the expert: computed, or only shown. */
    val answerable: Boolean get() = fieldType.answerable
    /** Answered letter by letter, with the keyboard. */
    val isTyped: Boolean get() = fieldType.kind == Kind.TEXT || fieldType.kind == Kind.NUMBER
    val isMedia: Boolean get() = fieldType.media
    /** "Most files" for this field; one when the form doesn't say (the agreed default, same as the server). */
    val maxCount: Int get() = if (type == "signature") 1 else (config["max_count"] as? Number)?.toInt() ?: 1

    companion object {
        val MEDIA: Set<String> = FieldTypes.all.filter { it.media }.map { it.key }.toSet()
        val SYSTEM_MADE: Set<String> = FieldTypes.all.filter { it.systemMade }.map { it.key }.toSet()
    }
}

data class Section(val id: Int, val title: String, val visible: Boolean, val showIf: Any?, val fields: List<Field>)
data class Page(val id: Int, val title: String, val visible: Boolean, val gate: Boolean, val showIf: Any?, val sections: List<Section>) {
    val fields: List<Field> get() = sections.flatMap { it.fields }
}

/** One form version as the API sends it (forms/serializers.py VersionTreeSerializer, trimmed for the role). */
data class FormTree(val id: Int, val pages: List<Page>, val checks: List<FormRules.Check>) {
    val fields: List<Field> get() = pages.flatMap { it.fields }
    fun field(key: String): Field? = fields.firstOrNull { it.key == key }

    /** Clone: the answers a new booking / entry starts with: those to questions this form asks,
     *  except files (each car has its own), places and automatic stamps (taken afresh) and the
     *  expert (assigned after creating). Same rule as the web's cloneAnswers. */
    fun cloneAnswers(answers: Map<String, Any?>): Map<String, Any?> {
        val keys = fields.filter { it.answerable && !it.isMedia && it.type != "gps" && it.config["auto"] != true && it.key != "assigned_expert" }
            .map { it.key }.toSet()
        return answers.filter { (k, v) -> k in keys && !FormRules.isEmpty(v) }
    }

    fun spec(part: String) = FormRules.Spec(part,
        pages.flatMap { p ->
            listOf(FormRules.Container("p${p.id}", "page", null, p.visible, p.showIf)) +
                p.sections.map { s -> FormRules.Container("s${s.id}", "section", "p${p.id}", s.visible, s.showIf) }
        },
        pages.flatMap { p -> p.sections.flatMap { s -> s.fields.map { f ->
            FormRules.Field(f.key, f.type, "s${s.id}", f.visible, f.showIf, f.required, f.requiredIf,
                f.options.map { FormRules.Option(it.key, it.isDefect, it.label) }, if (f.type == "derived") f.config["rule"] else null,
                if (f.type == "photo") f.config["photo_of"] as? String else null,
                tree = if (f.type == "calc") f.config["ast"] else null,
                decimals = (f.config["decimals"] as? Number)?.toInt() ?: 0)
        } } },
        checks)

    companion object {
        @Suppress("UNCHECKED_CAST")
        fun parse(o: JsonObject): FormTree {
            fun JsonObject.b(k: String, d: Boolean) = (this[k] as? JsonPrimitive)?.booleanOrNull ?: d
            fun JsonObject.logic(k: String) = this[k]?.let { JsonLogic.fromJson(it) }
            val pages = (o["pages"] as? JsonArray).orEmpty().map { it.jsonObject }.map { p ->
                Page((p["id"] as? JsonPrimitive)?.intOrNull ?: 0, p.s("title"), p.b("visible", true), p.b("gate", false), p.logic("show_if"),
                    (p["sections"] as? JsonArray).orEmpty().map { it.jsonObject }.map { s ->
                        Section((s["id"] as JsonPrimitive).intOrNull ?: 0, s.s("title"), s.b("visible", true), s.logic("show_if"),
                            (s["fields"] as? JsonArray).orEmpty().map { it.jsonObject }.map { f ->
                                Field(f.s("key"), f.s("label").ifBlank { f.s("key") }, f.s("type"), f.s("helper_text"),
                                    f.b("required", false), f.logic("required_if"), f.logic("show_if"), f.b("visible", true),
                                    f.s("level").ifBlank { "edit" },
                                    (f["config"]?.let { JsonLogic.fromJson(it) } as? Map<String, Any?>).orEmpty())
                            })
                    })
            }
            val checks = (o["checks"] as? JsonArray).orEmpty().map { it.jsonObject }.map { c ->
                FormRules.Check(c.logic("rule"), c.s("message"),
                    (c["fields"] as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.contentOrNull })
            }
            return FormTree((o["id"] as? JsonPrimitive)?.intOrNull ?: 0, pages, checks)
        }
    }
}

/**
 * What a Show answer question shows: the question it reads ([source], null when this inspection's
 * forms don't have it, or hide it from this person) and its answer now. [fromBooking]: a booking
 * answer, shown even without the booking form's question (the phone has the answers only).
 */
data class Shown(val source: Field?, val value: Any?, val fromBooking: Boolean = false)

/** A question still to answer. */
data class Gap(val part: String, val key: String, val label: String, val pageId: Int, val pageTitle: String)

/**
 * The forms of one inspection with its answers: what is visible, required, missing (port of
 * web/src/lib/formSpec.ts). [answers] is by part; [booking] the booking's answers.
 */
class Filled(val trees: Map<String, FormTree?>, val answers: Map<String, Map<String, Any?>>,
             val booking: Map<String, Any?>, val today: String) {
    private val results = HashMap<String, FormRules.Result>()

    fun result(part: String): FormRules.Result = results.getOrPut(part) {
        // every part given (the Review also reads "review" and "timing"), then the booking's
        FormRules.evaluate(trees[part]!!.spec(part),
            PARTS.associateWith { answers[it] } + answers + mapOf("booking" to booking), today)
    }

    fun visible(part: String, key: String) = result(part).visible[key] == true

    /** A Calculation as it reads now: its number, "Waiting for …", or why it can't be worked out. */
    fun calcShown(part: String, f: Field): CalcShown {
        val names = trees[part]?.fields.orEmpty().associate { "$part.${it.key}" to it.label }
        return CalcShown.of(f, result(part).calc[f.key], names)
    }
    fun required(part: String, key: String) = result(part).required[key] == true

    /** A Show answer question's source and its answer as it is now (the live draft). */
    fun shown(f: Field): Shown {
        val ref = f.config["source"] as? String ?: return Shown(null, null)
        val form = ref.substringBefore(".")
        val key = ref.substringAfter(".")
        if (form == "booking") return Shown(null, booking[key], fromBooking = true)
        val source = trees[form]?.fields?.firstOrNull { it.key == key }?.takeIf { it.level != "hidden" }
        return Shown(source, source?.let { answers[form]?.get(key) })
    }

    /** The Admin's message of a broken answer rule on this field (first failing rule wins), else null. */
    fun checkMessage(part: String, key: String): String? = result(part).let { r ->
        if (r.errors[key] != "check_failed") null
        else r.failed.firstOrNull { key in it.fields }?.message?.ifBlank { null } ?: "This doesn't fit with another answer."
    }

    fun visiblePages(part: String): List<Page> {
        val t = trees[part] ?: return emptyList()
        return t.pages.filter { p -> p.fields.any { visible(part, it.key) } }
    }

    fun gaps(part: String): List<Gap> {
        val t = trees[part] ?: return emptyList()
        val values = answers[part].orEmpty()
        return t.pages.flatMap { p -> p.fields.filter {
            it.answerable && visible(part, it.key) &&
                ((required(part, it.key) && FormRules.isEmpty(values[it.key])) || answerProblem(it, values[it.key]) != null || checkMessage(part, it.key) != null)
        }.map { Gap(part, it.key, it.label, p.id, p.title) } }
    }

    fun allGaps(): List<Gap> = PARTS.flatMap { gaps(it) }

    /**
     * The defaults of [part]'s visible questions never answered yet (their key is not in its
     * answers): key -> value. One someone cleared keeps its key, so it is not filled again.
     */
    fun defaults(part: String): Map<String, Any?> {
        val t = trees[part] ?: return emptyMap()
        val mine = if (part == "booking") booking else answers[part].orEmpty()
        val out = mutableMapOf<String, Any?>()
        for (f in t.fields) {
            val default = f.config["default"] ?: continue
            if (f.type !in DEFAULT_TYPES || f.key in mine || !visible(part, f.key) || f.level == "view") continue
            asAnswer(f.type, default)?.let { out[f.key] = it }
        }
        return out
    }

    fun pageGaps(part: String, page: Page): List<Gap> = gaps(part).filter { it.pageId == page.id }

    /** Only answers of visible, answerable fields: what the server receives. */
    fun submittable(part: String): Map<String, Any?> {
        val t = trees[part] ?: return emptyMap()
        val values = answers[part].orEmpty()
        return t.fields.filter { it.answerable && visible(part, it.key) && !FormRules.isEmpty(values[it.key]) }
            .associate { it.key to values[it.key] }
    }
}

/** Questions that may have a default (the server's config key "default"). */
val DEFAULT_TYPES = setOf("yes_no", "number", "currency", "short_text", "long_text", "phone", "single_choice",
    "multi_choice", "date", "time", "datetime", "master_list", "user_picker", "form_choice")

/** A default (the server checked it is an answer of [type]) as this app keeps such an answer. */
internal fun asAnswer(type: String, v: Any?): Any? = when {
    v == null -> null
    type == "yes_no" -> v as? Boolean
    type == "number" || type == "currency" -> (v as? Number)?.toDouble()
    type == "user_picker" -> (v as? Number)?.toLong() // the user's id
    type == "multi_choice" -> (v as? List<*>)?.filterIsInstance<String>()
    else -> v as? String
}
