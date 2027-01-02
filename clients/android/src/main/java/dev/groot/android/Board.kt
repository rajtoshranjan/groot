// The board's look, after the Mac's BoardView.swift: a faint dot grid, the five tabs, and
// under them either the cards Groot drew or one of the things to look through. Here it is the
// whole screen, with the panel at its foot.
package dev.groot.android

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.layout.ParentDataModifier
import androidx.compose.ui.layout.onPlaced
import androidx.compose.ui.layout.positionInParent
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import kotlin.math.max

@Composable
fun BoardHeader(model: BoardModel, menu: List<MenuItem>) = Row(
    Modifier.fillMaxWidth().heightIn(min = 54.dp).padding(start = 8.dp, end = 6.dp), verticalAlignment = Alignment.CenterVertically,
) {
    // All by name where there is room, else the one shown by name and the others by symbol.
    BoxWithConstraints(Modifier.weight(1f)) {
        val haveRoom = maxWidth >= 500.dp * Choices.textSize.scale
        Row(Modifier.selectableGroup(), Arrangement.spacedBy(2.dp)) {
            for (section in BoardSection.entries) {
                Tab(section, model.section == section, haveRoom) { model.turn(section) }
            }
        }
    }
    GrootMenu(menu) { open -> IconButton(Icons.more, "More", onClick = open) }
}

@Composable
private fun Tab(section: BoardSection, isShown: Boolean, isNamed: Boolean, show: () -> Unit) {
    val palette = Palette.current
    val fill by animateColorAsState(if (isShown) palette.wash else Color.Transparent, label = "tab")
    Box(
        Modifier.heightIn(min = Metrics.touch).clip(CircleShape).selectable(isShown, role = Role.Tab, onClick = show)
            .semantics { contentDescription = section.title },
        Alignment.Center,
    ) {
        Box(Modifier.heightIn(min = 34.dp).clip(CircleShape).background(fill).padding(horizontal = 13.dp), Alignment.Center) {
            if (isShown || isNamed) Text(section.title, color = if (isShown) palette.text else palette.secondary, style = Typeface.button)
            else Symbol(section.icon, size = 19.dp)
        }
    }
}

@Composable
fun BoardContent(model: BoardModel) = when (model.section) {
    BoardSection.BOARD -> Cards(model)
    BoardSection.TODAY -> TodayView(model.today)
    BoardSection.NOTEBOOK -> NotebookView(model.notebook) { model.question = it }
    BoardSection.TOOLS -> ToolsView(model.tools, model.skills, model.activity.outputs)
    BoardSection.ACTIVITY -> ActivityView(model.activity)
}

/** One thing at a time at the foot of the board: a question, or what just happened. */
@Composable
fun BoardNotice(model: BoardModel) {
    val question = model.question
    when {
        question != null -> Notice {
            Text(question.title, Modifier.padding(top = 4.dp), style = Typeface.button)
            Text(
                question.text, Modifier.padding(vertical = 6.dp), Palette.current.secondary,
                style = if (question.isFinal) Typeface.detail else Typeface.code)
            Buttons {
                GrootButton("Cancel") { model.question = null }
                GrootButton(question.yes, if (question.isFinal) ButtonKind.DESTRUCTIVE else ButtonKind.PRIMARY) {
                    model.question = null
                    question.act()
                }
            }
        }
        model.problem.isNotEmpty() -> Notice {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.weight(1f)) { LibraryProblem(model.problem) }
                IconButton(Icons.close, "Close", onClick = model::dismissProblem)
            }
        }
        model.removed.isNotEmpty() -> Notice {
            Row(verticalAlignment = Alignment.CenterVertically) {
                val gone = model.removed
                Detail(
                    if (gone.size == 1) "Took off “${gone[0].title}”." else "Took off ${gone.size} cards.", Modifier.weight(1f), maxLines = 1)
                UndoButton(model::undoRemove)
            }
        }
        model.section == BoardSection.NOTEBOOK -> NotebookNotice(model.notebook)
        model.section == BoardSection.TOOLS -> ToolsNotice(model.tools, model.skills)
    }
}

@Composable
fun DotGrid(modifier: Modifier = Modifier) {
    val edge = Palette.current.edge
    Canvas(modifier.fillMaxSize()) {
        val step = 20.dp.toPx()
        var x = step / 2
        while (x < size.width) {
            var y = step / 2
            while (y < size.height) {
                drawCircle(edge, 0.85.dp.toPx(), Offset(x, y))
                y += step
            }
            x += step
        }
    }
}

@Composable
private fun Cards(model: BoardModel) {
    if (!model.loaded && model.cards.isEmpty()) return EmptyNote(
        Icons.board, "What can I help with?", "Type a question or tap the microphone.")
    if (model.cards.isEmpty()) return EmptyNote(
        Icons.board, "Nothing on the board",
        "Ask Groot to show you something: “Put my week on the board”, “Chart what I spent” or “Draw how that works”.")
    val scroll = rememberScrollState()
    val tops = remember { mutableStateMapOf<String, Int>() }
    LaunchedEffect(model.fresh) { model.fresh?.let { tops[it] }?.let { scroll.animateScrollTo(it) } }
    Box(
        Modifier.fillMaxSize().verticalScroll(scroll).padding(horizontal = 14.dp).padding(bottom = LocalFootRoom.current + 14.dp),
    ) {
        BoardLayout {
            for (card in model.cards) key(card.id) {
                BoardCardView(
                    card, model.fresh == card.id, model,
                    Modifier.then(IsWide(card.wide)).onPlaced { tops[card.id] = it.positionInParent().y.toInt() })
            }
        }
    }
}

@Composable
private fun BoardCardView(card: BoardCard, isFresh: Boolean, model: BoardModel, modifier: Modifier) = BoardSheet(modifier, isFresh) {
    Row {
        Column(Modifier.weight(1f).padding(top = 9.dp), Arrangement.spacedBy(3.dp)) {
            Text(card.title, style = Typeface.title)
            if (card.isLive) Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                Symbol(Icons.live, size = 14.dp)
                Text(card.origin, color = Palette.current.secondary, style = Typeface.key)
            }
        }
        if (model.loaded) {
            if (card.isLive) IconButton(Icons.refresh, "Read it again") { model.refresh(card) }
            IconButton(
                Icons.pin, if (card.kept) "Kept until you take it off. Tap to let it go" else "Keep it on the board", filled = card.kept,
            ) { model.keep(card) }
            IconButton(Icons.close, "Take it off the board") { model.remove(card) }
        }
    }
    if (card.problem.isNotEmpty()) LibraryProblem(card.problem)
    if (card.isLive && card.blocks.isEmpty() && card.problem.isEmpty()) Detail("Reading it…")
    BlocksView(card.blocks)
}

private class IsWide(val value: Boolean) : ParentDataModifier {
    override fun Density.modifyParentData(parentData: Any?) = value
}

/** Cards in as many columns as there is room for, each under the shortest one so far. A
 * wide card takes the whole width. */
@Composable
private fun BoardLayout(content: @Composable () -> Unit) = Layout(content, Modifier.fillMaxWidth()) { cards, space ->
    val gap = 12.dp.roundToPx()
    val width = space.maxWidth
    val columns = max(1, (width + gap) / (320.dp.roundToPx() + gap))
    val column = (width - gap * (columns - 1)) / columns
    val ends = IntArray(columns)
    val placed = cards.map { card ->
        val isWide = columns == 1 || card.parentData == true
        val at = if (isWide) 0 else ends.indices.minBy { ends[it] }
        val top = if (isWide) ends.max() else ends[at]
        val sheet = card.measure(space.copy(minWidth = 0, maxWidth = if (isWide) width else column, minHeight = 0))
        if (isWide) ends.fill(top + sheet.height + gap) else ends[at] = top + sheet.height + gap
        sheet to IntOffset(at * (column + gap), top)
    }
    layout(width, max(0, ends.max() - gap)) { for ((sheet, at) in placed) sheet.place(at) }
}
