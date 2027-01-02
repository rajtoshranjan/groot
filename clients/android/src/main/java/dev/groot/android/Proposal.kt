// A write that waits for the user's yes, in words: the same as the Mac's card says
// (Proposal in Groot.swift). What runs is exactly what is shown.
package dev.groot.android

import org.json.JSONArray
import org.json.JSONObject

class Proposal(
    val id: String, val tool: String, private val permission: String, private val arguments: JSONObject,
    /** Proposed after reading other people's text, which may have asked for it. */
    val isTainted: Boolean,
    /** Whether the user may say yes to all like it, for good. */
    val canAlways: Boolean,
) {
    constructor(sent: JSONObject) : this(
        sent.text("id"), sent.text("tool"), sent.text("permission"), sent.optJSONObject("arguments") ?: JSONObject(),
        sent.optBoolean("tainted"), sent.optBoolean("always"),
    )

    /** One argument: its value exactly as stored, and for a date-time also in words. */
    data class Row(val name: String, val value: String, val readable: String? = null)

    /** Whether it saves a tool Groot wrote for itself, which has a card of its own. */
    val isMadeTool = tool.startsWith("toolbox__save_tool")

    /** Whether it only opens a web address, and goes on with the question it was for. */
    val opensAddress = permission == "read"

    /** The tool in words: `rules__create_hold` is "Create hold". */
    val title: String
        get() {
            if (!isMadeTool || !arguments.has("name")) return MadeTool.words(tool)
            val which = if (arguments.has("tool_id")) "Changed tool" else "New tool"
            return "$which: ${MadeTool.words(written("name"))}"
        }

    /** What running it means, by its permission level. */
    val consequence: String
        get() = when {
            tool == "workspace__start_run" -> "Shares the brief and listed entries and files with the agent provider. Usage may cost money."
            isMadeTool -> "Groot wrote this tool. Run saves it, runs it now and keeps it for next time."
            tool == "workspace__cancel_run" -> "Stops the run. Any usage so far still counts."
            else -> meaning(permission)
        }

    /** Every argument, in a fixed order, shown in full: what it is first, then when (start
     * before end), then the rest alphabetically. */
    val rows: List<Row>
        get() = if (isMadeTool) madeToolRows else arguments.keys().asSequence().toList()
            .sortedWith(compareBy({ rank(it) }, { it }))
            .map { key ->
                val value = written(key)
                Row(words(key), value, Moments.words(value))
            }

    val script: String? get() = if (isMadeTool) arguments.textOrNull("script") else null

    /** Said when the new tool could take something of yours to a website. */
    val warning: String?
        get() = if (!isMadeTool) null
        else MadeTool.warning(arguments.texts("sites"), arguments.texts("folders"), arguments.texts("uses"))

    /** What a tool Groot wrote may reach, said also when that is nothing. Its script is
     * shown below these. */
    private val madeToolRows: List<Row>
        get() {
            fun row(name: String, key: String, none: String = "none") = Row(name, written(key).ifEmpty { none })
            val uses = arguments.texts("uses")
            return listOfNotNull(
                row("What it does", "purpose"),
                row("May read websites", "sites"),
                row("May read folders", "folders"),
                Row("Uses", if (uses.isEmpty()) "nothing else of Groot's" else uses.joinToString(transform = MadeTool::words)),
                Row("Takes", takes.ifEmpty { "nothing" }),
                row("First run", "first_run", none = "as it is"),
                if (arguments.optBoolean("changes")) Row("Also", "Can change things with the tools it uses") else null,
            )
        }

    /** What it is called with: "to (text), days (whole number, 7 if left out)". */
    private val takes: String
        get() = arguments.objects("parameters").joinToString { parameter ->
            val kind = KINDS[parameter.text("type")] ?: "text"
            val preset = parameter.opt("default")?.takeIf { it != JSONObject.NULL }
            "${parameter.text("name")} ($kind${if (preset == null) "" else ", ${write(preset)} if left out"})"
        }

    private fun written(key: String): String = if (arguments.has(key)) write(arguments.opt(key)) else ""

    companion object {
        private val KINDS = mapOf("str" to "text", "int" to "whole number", "float" to "number", "bool" to "yes or no")
        private val LEADING = listOf(
            "current_title", "current_start", "title", "summary", "subject", "when", "to", "url", "text", "start", "end",
            "due")

        fun meaning(permission: String): String = when (permission) {
            "private_write" -> "Changes only what Groot keeps for you. You can undo it."
            "reversible_write" -> "Changes something outside Groot. You can undo it."
            "irreversible_write" -> "Changes something outside Groot. It can't be undone."
            "physical" -> "Acts on something in the physical world."
            "read" -> "Opens this address. The website sees everything that is in it."
            else -> "Permission: $permission."
        }

        private fun rank(key: String): Int = LEADING.indexOf(key).let { if (it < 0) LEADING.size else it }

        /** An argument's name: `start_date` is "Start date". */
        fun words(name: String): String = name.replace('_', ' ').replaceFirstChar(Char::uppercase)

        /** Arguments are shown, never interpreted, so any value becomes text, on one line. */
        private fun write(value: Any?): String = when (value) {
            null, JSONObject.NULL -> "none"
            is JSONArray -> (0 until value.length()).joinToString { write(value.opt(it)) }
            is JSONObject -> value.keys().asSequence().sorted().joinToString { "$it: ${write(value.opt(it))}" }
            is Double -> if (value % 1.0 == 0.0) value.toLong().toString() else value.toString()
            else -> value.toString()
        }
    }
}
