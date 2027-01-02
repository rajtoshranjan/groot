// The board's Activity: what Groot's tools returned, what it changed, what another device's
// change replaced, and the tokens it used, after the Mac's BoardActivity.swift and
// Tokens.swift. It only shows: a change is taken back where it was made.
package dev.groot.android

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import java.text.NumberFormat
import java.time.LocalDate
import java.util.Locale
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

enum class ActivityKind(val title: String) {
    OUTPUTS("Outputs"), CHANGES("Changes"), REPLACED("Replaced"), TOKENS("Tokens")
}

class ActivityModel(private val app: GrootApp) {
    var kind by mutableStateOf(ActivityKind.OUTPUTS)
        private set
    val outputs = OutputsModel()
    val changes = PeriodModel("Couldn't load what Groot changed.", 1, "history") { text ->
        JSONArray(text).objects().map(::HistoryEntry)
    }
    val tokens = PeriodModel("Couldn't load the token counts.", 7, "tokens") { TokenReport(JSONObject(it)) }
    val replaced = Listing("Couldn't load what was replaced.", listOf("devices", "--json", "replaced")) { text ->
        JSONArray(text).objects().map(::Replaced)
    }
    var isPuttingBack by mutableStateOf(false)
        private set

    fun show(kind: ActivityKind) {
        this.kind = kind
        lookAgain()
    }

    fun lookAgain() {
        app.scope.launch { reload() }
    }

    fun <T> show(model: PeriodModel<T>, days: Int) {
        model.days = days
        lookAgain()
    }

    suspend fun reload() = when (kind) {
        ActivityKind.OUTPUTS -> outputs.reload()
        ActivityKind.CHANGES -> changes.reload()
        ActivityKind.REPLACED -> replaced.reload()
        ActivityKind.TOKENS -> tokens.reload()
    }

    fun putBack(text: Replaced) {
        isPuttingBack = true
        app.scope.launch {
            val output = Groot.run("devices", "put-back", text.id)
            replaced.reload()
            if (!output.ok) replaced.problem = "Not put back. ${output.error}"
            isPuttingBack = false
        }
    }
}

/** Something counted or listed for so many days back. */
class PeriodModel<T>(
    private val failure: String, first: Int, private val command: String, private val read: (String) -> T,
) {
    var days by mutableStateOf(first)
    var content by mutableStateOf<T?>(null)
        private set
    var problem by mutableStateOf("")
        private set

    suspend fun reload() {
        val asked = days
        val output = Groot.run(command, "--days", asked.toString(), "--json")
        if (asked != days) return
        val found = output.read(read)
        problem = if (found == null) "$failure ${output.error}".trim() else ""
        if (found != null) content = found
    }
}

@Composable
fun ActivityView(model: ActivityModel) = Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
    Row(Modifier.fillMaxWidth().padding(start = 14.dp, end = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.weight(1f)) { Segments(ActivityKind.entries.map { it to it.title }, model.kind, onSelect = model::show) }
        IconButton(Icons.refresh, "Look again", onClick = model::lookAgain)
    }
    when (model.kind) {
        ActivityKind.OUTPUTS -> OutputsView(model.outputs)
        ActivityKind.CHANGES -> ChangesView(model)
        ActivityKind.REPLACED -> ReplacedView(model)
        ActivityKind.TOKENS -> TokensView(model)
    }
}

/** How far back to look. `first` is what one day is called. */
@Composable
private fun DaysPicker(first: String, days: Int, choose: (Int) -> Unit) =
    Segments(listOf(1 to first, 7 to "7 days", 30 to "30 days"), days, onSelect = choose)

// Outputs

/** What a tool returned to Groot for a question of yours, as the timeline kept it. */
class ToolOutput(sent: JSONObject) {
    val id = sent.text("id")
    val question = sent.text("question")
    val failed = sent.optBoolean("failed")
    val blocks = Block.all(sent.optJSONArray("blocks"))
    val at: String = Moments.parse(sent.text("at"))?.let { Moments.moment(it) } ?: sent.text("at")
    private val tool = sent.text("tool")
    private val given = sent.optJSONObject("arguments")
    val arguments = given?.takeIf { it.length() > 0 }?.toString(2)?.replace("\\/", "/")

    /** Which made tool this was, if one. */
    val madeTool: String? = if (tool == "run made tool") given?.textOrNull("name") else null
    val title = madeTool?.let(MadeTool::words) ?: tool.replaceFirstChar(Char::uppercase)

    fun mentions(words: String): Boolean =
        listOfNotNull(tool, question, madeTool).any { it.contains(words.trim(), ignoreCase = true) }
}

class OutputsModel {
    var all by mutableStateOf(emptyList<ToolOutput>())
        private set
    var loaded by mutableStateOf(false)
        private set
    var problem by mutableStateOf("")
        private set
    var words by mutableStateOf("")

    /** As long as the timeline keeps them by default, and as many questions back. */
    suspend fun reload() {
        val output = Groot.run("timeline", "--outputs", "--json", "--hours", "168", "--limit", "100")
        all = output.read { JSONArray(it).objects().map(::ToolOutput) }
            ?: return run { problem = "Couldn't load what the tools returned. ${output.error}" }
        problem = ""
        loaded = true
    }
}

@Composable
private fun OutputsView(model: OutputsModel) = LibraryList(model.problem) {
    val found = model.all.filter { it.mentions(model.words) }
    GrootField(model.words, { model.words = it }, placeholder = "Filter by tool or question")
    if (!model.loaded && model.problem.isEmpty()) Working()
    if (model.loaded && found.isEmpty()) {
        LibraryNote(if (model.all.isEmpty()) "No tool has returned anything in the last week." else "None of them.")
    }
    for (output in found) OutputView(output)
}

@Composable
fun OutputView(output: ToolOutput, startsOpen: Boolean = false) {
    var isOpen by rememberSaveable(output.id) { mutableStateOf(startsOpen) }
    BoardSheet {
        Row(
            Modifier.fillMaxWidth().clickable(remember { MutableInteractionSource() }, null) { isOpen = !isOpen },
            Arrangement.spacedBy(8.dp), Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f), Arrangement.spacedBy(2.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(output.title, style = Typeface.button)
                    if (output.failed) Symbol(Icons.blocked, Palette.current.problem, 14.dp, "Failed")
                }
                if (output.question.isNotEmpty()) Detail("“${output.question}”", maxLines = if (isOpen) Int.MAX_VALUE else 1)
            }
            Text(output.at, style = Typeface.key, color = Palette.current.secondary)
            Symbol(if (isOpen) Icons.down else Icons.forward, size = 12.dp)
        }
        if (isOpen) {
            if (output.arguments != null) {
                Text("Asked with", style = Typeface.key, color = Palette.current.secondary)
                ScriptView(output.arguments)
                Text("Returned", style = Typeface.key, color = Palette.current.secondary)
            }
            BlocksView(output.blocks)
        }
    }
}

// Changes

/** One change Groot made. */
class HistoryEntry(sent: JSONObject) {
    val what = sent.text("what")
    val detail = sent.text("detail")
    val at = Moments.parse(sent.text("at"))
    val time = at?.let(Moments::time) ?: sent.text("at")
    /** How it went, or whose yes it was: one that ran without a click says why. */
    val tag = when {
        sent.optBoolean("failed") -> "Failed"
        sent.text("allowed") == "asked" -> "You asked for it"
        sent.text("allowed") == "rule" -> "Always allowed"
        sent.optBoolean("confirmed") -> "You confirmed"
        else -> ""
    }
}

@Composable
private fun ChangesView(model: ActivityModel) = LibraryList(model.changes.problem) {
    DaysPicker("Last day", model.changes.days) { model.show(model.changes, it) }
    val entries = model.changes.content
    if (entries == null) {
        if (model.changes.problem.isEmpty()) Working()
        return@LibraryList
    }
    if (entries.isEmpty()) LibraryNote("Groot changed nothing in that time.")
    val days = entries.sortedByDescending { it.at }.groupBy { it.at?.toLocalDate() ?: LocalDate.MIN }
    for ((day, changes) in days) {
        LibraryHeading(Moments.day(day))
        BoardSheet { for (change in changes) ChangeRow(change) }
    }
}

@Composable
private fun ChangeRow(change: HistoryEntry) = Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
    Detail(change.time, Modifier.widthIn(min = 40.dp).padding(top = 2.dp))
    Column(Modifier.weight(1f), Arrangement.spacedBy(2.dp)) {
        Text(change.what, style = Typeface.body)
        if (change.detail.isNotEmpty()) Selectable(change.detail, Typeface.detail, color = Palette.current.secondary)
        if (change.tag.isNotEmpty()) Tag(change.tag)
    }
}

// Replaced

/** A text that a later change on another device replaced. */
class Replaced(sent: JSONObject) {
    val id = sent.text("id")
    val text = sent.text("text")
    val origin = "${sent.text("of")}, written on ${sent.text("by")}, " +
        (Moments.parse(sent.text("at"))?.let { Moments.moment(it) } ?: sent.text("at"))
}

@Composable
private fun ReplacedView(model: ActivityModel) = LibraryList(model.replaced.problem) {
    LibraryNote("When you change the same thing on two devices before they meet, the later change stays. What it replaced is here.")
    val texts = model.replaced.content
    if (texts == null && model.replaced.problem.isEmpty()) Working()
    if (texts?.isEmpty() == true) LibraryNote("Nothing was replaced.")
    for (text in texts.orEmpty()) BoardSheet {
        Selectable(text.text, Typeface.body)
        Detail(text.origin)
        Buttons { GrootButton("Put Back", enabled = !model.isPuttingBack) { model.putBack(text) } }
    }
}

// Tokens: as `groot tokens` counts them on this phone. A provider's own bill and limits may
// weigh them differently.

class TokenCounts(sent: JSONObject) {
    val name = sent.text("name")
    val requests = sent.optLong("requests")
    val fresh = sent.optLong("fresh")
    val cached = sent.optLong("cached")
    val writes = sent.optLong("writes")
    val output = sent.optLong("output")
    val total = fresh + writes + cached + output
    val hitRate: String
        get() = if (total == output) "—" else "%.1f%%".format(Locale.getDefault(), 100.0 * cached / (total - output))
}

class TokenReport(sent: JSONObject) {
    val usage = TokenCounts(sent.optJSONObject("usage") ?: JSONObject())
    val preparation = TokenCounts(sent.optJSONObject("preparation") ?: JSONObject())
    val activity = sent.objects("activity").map(::TokenCounts)
    val models = sent.objects("models").map(::TokenCounts)
    val daily = sent.objects("daily").map(::TokenCounts)
    val questions = sent.optLong("questions")
    val successful = sent.optLong("successful")
    val successfulTokens = sent.optLong("successful_tokens")
    val rounds = sent.optLong("rounds")
    val timed = sent.optLong("timed")
    val images = sent.optLong("images")
    val measured = sent.optLong("measured")
    val coldInput = sent.optLong("cold_input")
    val instant = sent.optLong("instant")
    val instantOk = sent.optLong("instant_ok")
    val unreported = sent.optLong("unreported")
}

private fun Long.counted(): String = NumberFormat.getIntegerInstance().format(this)

/** One number over another, or a dash when there is nothing to divide by. */
private fun per(some: Long, all: Long): String =
    if (all == 0L) "—" else "%.2f".format(Locale.getDefault(), some.toDouble() / all)

@Composable
private fun TokensView(model: ActivityModel) = LibraryList(model.tokens.problem) {
    DaysPicker("Today", model.tokens.days) { model.show(model.tokens, it) }
    val report = model.tokens.content
    if (report == null) {
        if (model.tokens.problem.isEmpty()) Working()
        return@LibraryList
    }
    TokenSummary(report)
    TokenTrend(report.daily)
    TokenTable("By activity", report.activity)
    TokenTable("By model", report.models)
    TokenEfficiency(report)
    LibraryNote("Counted on this phone. Your provider's bill and limits may differ.")
}

@Composable
private fun TokenSummary(report: TokenReport) = BoardSheet {
    val used = report.usage
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Metric("Total tokens", used.total.counted(), Modifier.weight(1.3f))
        Metric("Input cache hits", used.hitRate, Modifier.weight(1.2f))
        Metric("Questions", report.questions.counted(), Modifier.weight(1f))
    }
    Hairline()
    for (pair in listOf(
        listOf("Fresh input" to used.fresh, "Cache reads" to used.cached),
        listOf("Cache writes" to used.writes, "Output" to used.output),
    )) Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        for ((title, count) in pair) Metric(title, count.counted(), Modifier.weight(1f), isSmall = true)
    }
}

@Composable
private fun Metric(title: String, value: String, modifier: Modifier, isSmall: Boolean = false) =
    Column(modifier, Arrangement.spacedBy(3.dp)) {
        Detail(title, maxLines = 1)
        Text(value, style = if (isSmall) Typeface.title else Typeface.field, maxLines = 1)
    }

@Composable
private fun TokenTrend(days: List<TokenCounts>) = BoardSheet {
    var isFreshOnly by remember { mutableStateOf(true) }
    var picked by remember(days) { mutableStateOf<String?>(null) }
    fun value(day: TokenCounts) = if (isFreshOnly) day.fresh else day.total
    val palette = Palette.current
    val peak = days.maxOfOrNull(::value)?.coerceAtLeast(1) ?: 1
    val selected = days.firstOrNull { it.name == picked } ?: days.lastOrNull()
    Text("Daily usage", style = Typeface.title)
    Segments(listOf(true to "Fresh input", false to "Total"), isFreshOnly) { isFreshOnly = it }
    if (selected != null) Detail("${selected.name}   ·   ${value(selected).counted()} tokens", color = palette.text)
    Row(Modifier.fillMaxWidth().height(88.dp), Arrangement.spacedBy(3.dp), Alignment.Bottom) {
        for (day in days) Box(
            Modifier.weight(1f).fillMaxHeight()
                .clickable(remember { MutableInteractionSource() }, null) { picked = if (picked == day.name) null else day.name }
                .semantics { contentDescription = "${day.name}, ${value(day)} tokens" },
            Alignment.BottomCenter,
        ) {
            Box(
                Modifier.widthIn(max = 52.dp).fillMaxWidth().height((88f * value(day) / peak).coerceAtLeast(2f).dp)
                    .alpha(if (picked == null || picked == day.name) 1f else 0.5f).clip(RoundedCornerShape(3.dp))
                    .background(if (value(day) == 0L) palette.edge else palette.accent))
        }
    }
    Row {
        Text(days.firstOrNull()?.name.orEmpty(), Modifier.weight(1f), palette.secondary, style = Typeface.key)
        if (days.size > 1) Text(days.last().name, color = palette.secondary, style = Typeface.key)
    }
}

@Composable
private fun TokenTable(label: String, rows: List<TokenCounts>) {
    if (rows.isEmpty()) return
    BoardSheet {
        @Composable
        fun line(name: @Composable (Modifier) -> Unit, counts: List<String>, isHead: Boolean) = Row(
            horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically,
        ) {
            name(Modifier.weight(1f))
            counts.forEachIndexed { index, count ->
                Detail(
                    count, Modifier.widthIn(min = if (index == 0) 62.dp else 76.dp), align = TextAlign.End, maxLines = 1,
                    color = if (isHead) Palette.current.secondary else if (index == 1) Palette.current.accent else Palette.current.text)
            }
        }
        line({ Text(label, it, style = Typeface.title) }, listOf("Requests", "Fresh input", "Total"), isHead = true)
        for (row in rows) line(
            { Detail(row.name, it, Palette.current.text) },
            listOf(row.requests, row.fresh, row.total).map(Long::counted), isHead = false)
    }
}

@Composable
private fun TokenEfficiency(report: TokenReport) = BoardSheet {
    @Composable
    fun line(name: String, value: String) = Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Detail(name, Modifier.weight(1f), Palette.current.text)
        Detail(value)
    }
    fun measured(count: Long) = if (report.measured == 0L) "—" else count.counted()
    Text("Efficiency", style = Typeface.title)
    line(
        "Tokens per successful question",
        if (report.successful == 0L) "—" else (report.successfulTokens / report.successful).counted())
    line("Model rounds per question (${report.timed} measured)", per(report.rounds, report.timed))
    line("Instant commands completed", "${report.instantOk} of ${report.instant}")
    line("Images added to model context", measured(report.images))
    line("Images per measured question", per(report.images, report.measured))
    line("Cold start input tokens", measured(report.coldInput))
    Detail("Image and cold start counts cover ${report.measured} of ${report.questions} questions.")
    Hairline()
    line("Preparation · separate from totals", "${report.preparation.requests} calls")
    Detail("${report.preparation.total.counted()} reported tokens · ${report.unreported} calls without usage data")
}
