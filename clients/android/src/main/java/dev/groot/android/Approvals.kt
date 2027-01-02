// What Groot may do without asking, after the Mac's Approvals.swift: the page in Settings, and
// the part of a card where a yes is made one for good. Only the user gives and takes these
// away, through `groot approvals` and `groot confirm --always`; Groot's model has no tool for them.
package dev.groot.android

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONObject

/** An argument and its value, as a rule names them. */
private fun limit(name: String, value: String) =
    "${Proposal.words(name)} is ${if (value.isEmpty()) "left out" else "“$value”"}"

/** Something that is always allowed, and what must stay the same for it. */
class ApprovalRule(sent: JSONObject) {
    val id = sent.text("id")
    val title = sent.text("title")
    /** Why it does nothing now; empty while it does. */
    val off = sent.text("off")

    /** "Only when To is “ariel@example.com”", a line for each. */
    val limits: List<String> = sent.optJSONObject("same")?.let { same ->
        same.keys().asSequence().sorted().map { "Only when ${limit(it, same.text(it))}" }.toList()
    }.orEmpty().ifEmpty { listOf("Whatever it is given") }

    /** "Allowed 2 Jan 2027  ·  Ran 3 times, last 2 Jan, 18:00". */
    val story: String = run {
        val since = Moments.parse(sent.text("created_at"))?.let { "Allowed ${Moments.date(it.toLocalDate())}" }
        val last = Moments.parse(sent.text("last_used"))?.let { ", last ${Moments.moment(it)}" }.orEmpty()
        val ran = when (val used = sent.optInt("used")) {
            0 -> "Hasn't run yet"
            1 -> "Ran once$last"
            else -> "Ran $used times$last"
        }
        listOfNotNull(since, ran).joinToString("  ·  ")
    }
}

/** A tool that can be always allowed. */
class AllowableTool(sent: JSONObject) {
    val tool = sent.text("tool")
    val title = sent.text("title")
    /** What it does, and what running it means. */
    val about = listOf(sent.text("about"), Proposal.meaning(sent.text("permission"))).filter { it.isNotEmpty() }.joinToString("\n")
    /** What it is only ever allowed for, such as who a mail goes to. */
    val needs = sent.texts("needs")
}

/** What a card's yes could keep the same from now on. */
class AlwaysOffer(sent: JSONObject) {
    class Limit(sent: JSONObject) {
        val name = sent.text("name")
        val isFixed = sent.optBoolean("fixed")
        val isSuggested = isFixed || sent.optBoolean("suggested")
        val words = limit(name, sent.text("value"))
    }

    val title = sent.text("title")
    val limits = sent.objects("limits").map(::Limit)
    val suggested get() = limits.filter { it.isSuggested }.map { it.name }.toSet()

    companion object {
        suspend fun of(proposal: Proposal): Groot.Output = Groot.run("approvals", "offer", proposal.id)

        /** What `groot confirm` is told: every name that stays the same, or that none does. */
        fun arguments(kept: Set<String>): List<String> =
            listOf("--always") + if (kept.isEmpty()) listOf("--same", "") else kept.sorted().flatMap { listOf("--same", it) }
    }
}

/** Under a card's arguments, once the user wants to say yes for good. */
@Composable
fun AlwaysPart(offer: AlwaysOffer, kept: Set<String>, keep: (Set<String>) -> Unit) = Column {
    Text("From now on, “${offer.title}” runs without asking${if (offer.limits.isEmpty()) ", whatever it is given." else " when:"}", style = Typeface.body)
    FittedScroll(most = 0.25f) {
        for (limit in offer.limits) GrootCheckbox(limit.isFixed || limit.name in kept, limit.words, enabled = !limit.isFixed) { isOn ->
            keep(if (isOn) kept + limit.name else kept - limit.name)
        }
    }
    if (offer.limits.isNotEmpty() && kept.isEmpty()) Detail("With nothing ticked, whatever it is given.")
    Detail("You can take it back in Settings → Approvals.")
}

class ApprovalsModel(private val app: GrootApp) : ReportingModel() {
    var rules by mutableStateOf(emptyList<ApprovalRule>())
        private set
    var tools by mutableStateOf(emptyList<AllowableTool>())
        private set
    /** The tool being allowed, whose form is open. */
    var adding by mutableStateOf<AllowableTool?>(null)

    override suspend fun reload() {
        val output = Groot.run("approvals", "--json")
        val listing = output.read(::JSONObject) ?: return fail("Couldn't load what you allow. ${output.error}")
        rules = listing.objects("rules").map(::ApprovalRule)
        tools = listing.objects("tools").map(::AllowableTool)
        if (!loaded) failed = false
        loaded = true
    }

    fun retry() {
        failed = false
        app.scope.launch { reload() }
    }

    fun remove(rule: ApprovalRule) =
        change(listOf("remove", rule.id), "${rule.title} waits for your yes again.", "Not removed.")

    fun allow(tool: AllowableTool, same: Map<String, String>) = change(
        listOf("add", tool.tool) + same.toSortedMap().flatMap { (name, value) -> listOf("--same", "$name=$value") },
        "${tool.title} runs without asking now.", "Not allowed.")

    /** Goes on when the page is closed meanwhile. */
    private fun change(command: List<String>, done: String, failure: String) {
        app.scope.launch {
            if (!change("approvals", *command.toTypedArray(), doing = "Saving…") { done }) message = "$failure $message"
        }
    }
}

@Composable
fun ApprovalsPane(model: ApprovalsModel) {
    LaunchedEffect(Unit) { model.reload() }
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        CardTitle("Always allowed")
        Card {
            when {
                model.loaded && model.rules.isEmpty() -> LibraryNote(
                    "Nothing yet. Choose Always Allow… on something that waits for your yes, or add it here.")
                model.loaded -> Rows(model.rules) { RuleRow(it, model) }
                model.failed -> NoAnswer(model::retry)
                else -> Box(Modifier.padding(14.dp)) { Working() }
            }
        }
        Row(Modifier.padding(4.dp), Arrangement.spacedBy(12.dp)) {
            Detail(
                "Only you can add or remove these: Groot can't, and isn't told of them. When others' text could be " +
                    "behind it, it still asks unless you said to do it.",
                Modifier.weight(1f))
            if (model.tools.isNotEmpty()) GrootMenu(model.tools.map { MenuItem(it.title) { model.adding = it } }) { open ->
                GrootButton("Add", enabled = !model.busy, icon = Icons.plus, onClick = open)
            }
        }
    }
    model.adding?.let { tool -> AllowForm(tool, { model.adding = null }) { same -> model.allow(tool, same) } }
}

@Composable
private fun RuleRow(rule: ApprovalRule, model: ApprovalsModel) = Row(
    Modifier.fillMaxWidth().padding(start = 14.dp, end = 10.dp, top = 11.dp, bottom = 11.dp),
    Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f), Arrangement.spacedBy(3.dp)) {
        Text(rule.title, style = Typeface.body)
        for (limit in rule.limits) Detail(limit, maxLines = 3)
        if (rule.off.isEmpty()) Detail(rule.story) else Detail("Does nothing now. ${rule.off}", color = Palette.current.problem)
    }
    GrootButton("Remove", enabled = !model.busy, label = "Remove ${rule.title}") { model.remove(rule) }
}

/** Allows a tool before it was ever proposed. */
@Composable
private fun AllowForm(tool: AllowableTool, dismiss: () -> Unit, allow: (Map<String, String>) -> Unit) {
    var same by remember(tool.tool) { mutableStateOf(tool.needs.associateWith { "" }) }
    val isReady = tool.needs.isEmpty() || same.values.any { it.isNotBlank() }
    GrootForm("Always allow “${tool.title}”?", tool.about, dismiss, foot = {
        Buttons {
            GrootButton("Cancel", onClick = dismiss)
            GrootButton("Always Allow", ButtonKind.PRIMARY, enabled = isReady) {
                allow(same)
                dismiss()
            }
        }
    }) {
        for (name in tool.needs) LabeledField("Only when ${Proposal.words(name)} is") {
            GrootField(
                same.getValue(name), { same = same + (name to it) }, Modifier.fillMaxWidth(), "Left out",
                "Only when ${Proposal.words(name)} is")
        }
        if (tool.needs.isEmpty()) Detail("It runs whatever it is given. To keep something the same, choose Always Allow… on its card instead.")
    }
}
