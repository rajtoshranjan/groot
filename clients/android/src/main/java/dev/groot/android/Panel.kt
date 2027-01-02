// How the panel looks in each mode, after the Mac's PanelViews.swift. Every mode has the
// same header (the live seedling, then the question field or a title) and, below a hairline,
// the same gutter; buttons sit at the bottom right, the one to do next filled in Groot's
// green. It rests at the foot of the screen, by the thumb and above the keyboard, where the
// Mac's drops in at the top.
package dev.groot.android

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.isShiftPressed
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.min
import kotlinx.coroutines.launch
import org.json.JSONObject

/** `listen` asks for the microphone when it has to, then opens it. */
@Composable
fun PanelView(model: PanelModel, listen: () -> Unit, chooseModel: () -> Unit, modifier: Modifier = Modifier) {
    val shape = RoundedCornerShape(Metrics.panelRadius)
    val choose = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { chosen ->
        model.attachments.add(chosen)
        // Back to the question they go with.
        if (chosen.isNotEmpty()) model.focus()
    }
    Column(
        modifier.widthIn(max = Metrics.panelWidth).fillMaxWidth()
            .shadow(18.dp, shape, ambientColor = Palette.Seedling.ink, spotColor = Palette.Seedling.ink)
            .clip(shape).background(Palette.current.sheet).border(1.dp, Palette.current.edge, shape)
            .animateContentSize(),
    ) {
        Header(model, listen) { choose.launch(arrayOf("*/*")) }
        if (model.mode.hasField) AttachmentRow(model.attachments)
        Body(model, chooseModel)
    }
}

@Composable
private fun Header(model: PanelModel, listen: () -> Unit, attach: () -> Unit) = Row(
    Modifier.fillMaxWidth().heightIn(min = Metrics.headerHeight).padding(start = 12.dp, end = 8.dp),
    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    SeedlingView(model.seedling, Metrics.seedlingInHeader)
    if (model.mode.hasField) QuestionField(model, Modifier.weight(1f))
    else Text(
        when (val mode = model.mode) {
            is PanelMode.Review -> "Review before it runs"
            is PanelMode.Running -> mode.title
            is PanelMode.Result -> mode.title
            else -> ""
        },
        Modifier.weight(1f), style = Typeface.title,
    )
    Row(verticalAlignment = Alignment.CenterVertically) { Trailing(model, listen, attach) }
}

@Composable
private fun QuestionField(model: PanelModel, modifier: Modifier) {
    val palette = Palette.current
    val focus = remember { FocusRequester() }
    val keyboard = LocalFocusManager.current
    val placeholder = when (model.mode) {
        is PanelMode.Answered -> "Ask a follow-up"
        PanelMode.Listening -> "Listening…"
        is PanelMode.Thinking -> "Ask something else"
        else -> "Ask Groot"
    }
    fun submit() {
        keyboard.clearFocus()
        model.submit()
    }
    LaunchedEffect(model.wantsFocus) {
        if (!model.wantsFocus) return@LaunchedEffect
        focus.requestFocus()
        model.wantsFocus = false
    }
    // Words that come from elsewhere, shared or given back, leave the cursor after them.
    var typed by remember { mutableStateOf(TextFieldValue()) }
    BasicTextField(
        if (typed.text == model.draft) typed else TextFieldValue(model.draft, TextRange(model.draft.length)),
        { typed = it; model.draft = it.text },
        // Return asks on a keyboard with keys too, and with Shift it starts a new line.
        modifier.focusRequester(focus).semantics { contentDescription = placeholder }.onPreviewKeyEvent { event ->
            val isReturn = event.key == Key.Enter && !event.isShiftPressed
            if (isReturn && event.type == KeyEventType.KeyDown) submit()
            isReturn
        },
        enabled = model.mode != PanelMode.Listening,
        textStyle = Typeface.field.copy(color = palette.text),
        keyboardOptions = KeyboardOptions(KeyboardCapitalization.Sentences, imeAction = ImeAction.Send),
        keyboardActions = KeyboardActions(onSend = { submit() }),
        maxLines = 4, cursorBrush = SolidColor(palette.accent),
    ) { field ->
        Box(Modifier.padding(vertical = 12.dp), Alignment.CenterStart) {
            if (model.draft.isEmpty()) {
                Text(placeholder, style = Typeface.field, color = palette.secondary, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            field()
        }
    }
}

/** The one thing to do next is filled: ask, once there is something to ask. */
@Composable
private fun RowScope.Trailing(model: PanelModel, listen: () -> Unit, attach: () -> Unit) {
    val keyboard = LocalFocusManager.current
    val large = 36.dp
    val attachments = model.attachments
    val hasWords = model.draft.isNotBlank()
    if (model.mode == PanelMode.Listening) return IconButton(Icons.close, "Stop listening", size = large, onClick = model::close)
    if (model.mode is PanelMode.Running) return
    if (!model.mode.hasField) return IconButton(Icons.close, "Close", onClick = model::close)
    IconButton(Icons.attach, "Add a file or picture", enabled = attachments.hasRoom, size = large, onClick = attach)
    if (hasWords || !attachments.isEmpty) {
        // What goes along can be asked about by voice too.
        if (!hasWords) IconButton(Icons.mic, "Ask by voice", size = large, onClick = listen)
        return IconButton(Icons.send, "Ask", filled = true, enabled = attachments.coming == 0, size = large) {
            keyboard.clearFocus()
            model.submit()
        }
    }
    if (model.mode is PanelMode.Thinking || model.seedling.state == SeedlingState.SPEAKING) {
        return IconButton(Icons.stop, "Stop", size = large, onClick = model::stop)
    }
    IconButton(Icons.mic, "Ask by voice", size = large, onClick = listen)
    if (model.mode != PanelMode.Ask) IconButton(Icons.close, "Close", onClick = model::close)
}

@Composable
private fun Body(model: PanelModel, chooseModel: () -> Unit) {
    val waiting = model.waiting.firstOrNull()
    when (val mode = model.mode) {
        is PanelMode.Thinking -> Gutter { Detail(mode.question, maxLines = 2) }
        is PanelMode.Answered -> Gutter {
            Detail(mode.answer.question, maxLines = 2)
            FittedScroll { Selectable(mode.answer.text, Typeface.response, Modifier.semantics { liveRegion = LiveRegionMode.Polite }) }
            if (mode.answer.note.isNotEmpty()) Detail(mode.answer.note)
            if (waiting != null) {
                val first = mode.answer.waiting.firstOrNull { asked -> model.waiting.any { it.id == asked.id } } ?: waiting
                WaitingRow(model.waiting.size) { model.review(first) }
            }
        }
        is PanelMode.Problem -> Gutter {
            ProblemLine(mode.message)
            if (mode.isGroots) Buttons { GrootButton("Model Settings", onClick = chooseModel) }
        }
        is PanelMode.Review -> Gutter { ReviewBody(mode.proposal, model) }
        is PanelMode.Result -> Gutter {
            FittedScroll { if (mode.failed) ProblemLine(mode.text) else Selectable(mode.text, Typeface.response) }
            if (waiting != null) WaitingRow(model.waiting.size) { model.review(waiting) }
        }
        PanelMode.Ask -> if (waiting != null) Gutter { WaitingRow(model.waiting.size) { model.review(waiting) } }
        PanelMode.Listening, is PanelMode.Running -> Unit
    }
}

/** Below the header: a hairline, then the gutter. */
@Composable
private fun Gutter(content: @Composable ColumnScope.() -> Unit) {
    Hairline()
    Column(Modifier.fillMaxWidth().padding(Metrics.gutter), Arrangement.spacedBy(14.dp), content = content)
}

/** A body that grows with what it holds, then scrolls: never past `most` of the screen, so
 * what is behind it can still be seen. */
@Composable
fun FittedScroll(modifier: Modifier = Modifier, most: Float = 0.45f, content: @Composable ColumnScope.() -> Unit) {
    val screen = with(LocalDensity.current) { LocalWindowInfo.current.containerSize.height.toDp() }
    val tallest: Dp = min(Metrics.bodyMaxHeight, screen * most)
    Column(modifier.fillMaxWidth().heightIn(max = tallest).verticalScroll(rememberScrollState()), content = content)
}

/** Writes that were proposed: nothing has run until the user reviews them. */
@Composable
private fun WaitingRow(count: Int, review: () -> Unit) {
    val waiting = Palette.current.waiting
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(Metrics.cardRadius)).background(waiting.copy(alpha = 0.12f))
            .padding(start = 12.dp, end = 10.dp, top = 4.dp, bottom = 4.dp),
        Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
    ) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(waiting))
        Detail(
            if (count == 1) "1 thing is waiting for your OK. Nothing has run."
            else "$count things are waiting for your OK. Nothing has run.",
            Modifier.weight(1f), Palette.current.text,
        )
        GrootButton("Review", onClick = review)
    }
}

@Composable
private fun ReviewBody(proposal: Proposal, model: PanelModel) {
    val palette = Palette.current
    val warning = proposal.warning
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(proposal.title, style = Typeface.lead)
        Detail(proposal.consequence)
        if (proposal.isTainted) {
            Detail("Groot had read other people's text before this: check it is what you want.", color = palette.text)
        }
        if (warning != null) WarningLine(warning)
    }
    /** What a yes for good could keep the same, once the user asked for one. */
    var offer by remember(proposal.id) { mutableStateOf<AlwaysOffer?>(null) }
    // Every argument, in full: what runs is exactly what is shown.
    Column(Modifier.clip(RoundedCornerShape(Metrics.cardRadius)).background(palette.wash).padding(12.dp)) {
        FittedScroll(most = if (offer == null) 0.45f else 0.2f) {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) { for (row in proposal.rows) Argument(row) }
        }
    }
    proposal.script?.let { script ->
        // Open at once when it could take something of yours to a website.
        var isShown by remember(proposal.id) { mutableStateOf(warning != null) }
        Disclosure("Script (${script.split('\n').size} lines)", isShown) { isShown = !isShown }
        if (isShown) ScriptView(script)
    }
    var kept by remember(proposal.id) { mutableStateOf(emptySet<String>()) }
    var problem by remember(proposal.id) { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    fun askAlways() {
        problem = ""
        scope.launch {
            val output = AlwaysOffer.of(proposal)
            offer = output.read { AlwaysOffer(JSONObject(it)) }?.also { kept = it.suggested }
            if (offer == null) problem = output.error
        }
    }
    offer?.let { found -> AlwaysPart(found, kept) { kept = it } }
    if (problem.isNotEmpty()) ProblemLine(problem)
    // A write runs only on a deliberate tap: there is no key for it.
    if (offer != null) Buttons {
        GrootButton("Back") { offer = null }
        GrootButton("Run and Always Allow", ButtonKind.PRIMARY) { model.decide(proposal, Decision.Always(kept)) }
    } else {
        if (proposal.canAlways) Buttons { GrootButton("Always Allow…", onClick = ::askAlways) }
        Buttons {
            GrootButton("Later", onClick = model::close)
            GrootButton("Reject") { model.decide(proposal, Decision.Reject) }
            GrootButton("Run", ButtonKind.PRIMARY) { model.decide(proposal, Decision.Run) }
        }
    }
}

/** Its name on the left, as on the Mac, and its value in full beside it. */
@Composable
private fun Argument(row: Proposal.Row) = Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
    Detail(row.name, Modifier.widthIn(min = 72.dp, max = 104.dp).padding(top = 2.dp), align = TextAlign.End)
    Column(Modifier.weight(1f), Arrangement.spacedBy(2.dp)) {
        Selectable(row.readable ?: row.value, Typeface.body)
        // A date in words, with the value that runs right under it.
        if (row.readable != null) {
            Selectable(row.value, Typeface.detail.copy(fontFamily = FontFamily.Monospace), color = Palette.current.secondary)
        }
    }
}

/** What to look at twice before saying yes. */
@Composable
fun WarningLine(text: String) = Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
    Box(Modifier.padding(top = 1.dp)) { Symbol(Icons.warning, Palette.current.waiting) }
    Detail(text, color = Palette.current.waiting)
}

/** A line that opens what is under it. */
@Composable
fun Disclosure(title: String, isOpen: Boolean, toggle: () -> Unit) = Row(
    Modifier.heightIn(min = Metrics.touch).clickable(remember { MutableInteractionSource() }, null, onClick = toggle),
    Arrangement.spacedBy(6.dp), Alignment.CenterVertically,
) {
    Symbol(if (isOpen) Icons.down else Icons.forward, size = 13.dp)
    Detail(title)
}

/** A script to read: as it is kept, never edited here. */
@Composable
fun ScriptView(script: String) = Box(
    Modifier.fillMaxWidth().clip(RoundedCornerShape(Metrics.fieldRadius)).background(Palette.current.wash)
        .heightIn(max = 220.dp).verticalScroll(rememberScrollState()).horizontalScroll(rememberScrollState()),
) { Selectable(script.trim('\n'), Typeface.code, Modifier.padding(10.dp)) }
