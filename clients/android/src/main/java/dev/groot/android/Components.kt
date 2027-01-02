// The parts every screen is made of, under the names the Mac's have (Theme.swift): capsule
// buttons, round icon buttons, tags, cards, fields. A screen never draws its own.
package dev.groot.android

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties

/** Primary is the one thing to do next, and destructive takes its place where nothing
 * brings back what goes; there is at most one. */
enum class ButtonKind { PRIMARY, SECONDARY, DESTRUCTIVE }

@Composable
fun GrootButton(
    title: String, kind: ButtonKind = ButtonKind.SECONDARY, enabled: Boolean = true, icon: ImageVector? = null,
    label: String = title, onClick: () -> Unit,
) {
    val palette = Palette.current
    val touch = remember { MutableInteractionSource() }
    val isPressed by touch.collectIsPressedAsState()
    val ink = if (kind == ButtonKind.SECONDARY) palette.text else palette.onAccent
    Box(
        Modifier
            .heightIn(min = Metrics.touch)
            .clickable(touch, indication = null, enabled = enabled, role = Role.Button, onClick = onClick)
            .semantics { contentDescription = label },
        contentAlignment = Alignment.Center,
    ) {
        Row(
            Modifier
                .alpha(if (!enabled) 0.4f else if (isPressed) 0.75f else 1f)
                .heightIn(min = Metrics.button)
                .clip(CircleShape)
                .background(
                    when (kind) {
                        ButtonKind.PRIMARY -> palette.accent
                        ButtonKind.SECONDARY -> palette.wash
                        ButtonKind.DESTRUCTIVE -> palette.problem
                    }
                )
                .padding(horizontal = 16.dp),
            Arrangement.spacedBy(6.dp), Alignment.CenterVertically,
        ) {
            if (icon != null) Icon(icon, null, Modifier.size(15.dp), ink)
            Text(title, style = Typeface.button, color = ink, maxLines = 1)
        }
    }
}

/** A row of buttons at the bottom right; in large text, as many rows as they need. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun Buttons(content: @Composable RowScope.() -> Unit) =
    FlowRow(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp, Alignment.End), itemVerticalAlignment = Alignment.CenterVertically) { content() }

/** A small round button holding one symbol: close, restore, remove. `filled` puts it in the
 * accent, for the one thing to do next. */
@Composable
fun IconButton(
    icon: ImageVector, help: String, filled: Boolean = false, enabled: Boolean = true, size: Dp = Metrics.iconButton,
    onClick: () -> Unit,
) {
    val palette = Palette.current
    val touch = remember { MutableInteractionSource() }
    val isPressed by touch.collectIsPressedAsState()
    Box(
        Modifier
            .size(maxOf(size, Metrics.touch))
            .clickable(touch, indication = null, enabled = enabled, role = Role.Button, onClick = onClick)
            .semantics { contentDescription = help },
        Alignment.Center,
    ) {
        Box(
            Modifier
                .alpha(if (!enabled) 0.4f else if (isPressed) 0.75f else 1f)
                .size(size).clip(CircleShape).background(if (filled) palette.accent else palette.wash),
            Alignment.Center,
        ) { Icon(icon, null, Modifier.size(size * 0.5f), if (filled) palette.onAccent else palette.secondary) }
    }
}

/** Text to tap, in the accent: "Undo", "Show all 40". */
@Composable
fun TextButton(title: String, onClick: () -> Unit) = Box(
    Modifier.heightIn(min = Metrics.touch).clip(CircleShape).clickable(role = Role.Button, onClick = onClick)
        .padding(horizontal = 8.dp),
    Alignment.Center,
) { Text(title, style = Typeface.button, color = Palette.current.accent) }

/** A short label in a quiet capsule: "Yours", "Only on this device". */
@Composable
fun Tag(text: String) = Text(
    text, Modifier.clip(CircleShape).background(Palette.current.wash).padding(horizontal = 7.dp, vertical = 2.dp),
    Palette.current.secondary, style = Typeface.key,
)

/** Grouped rows on a quiet fill, divided by hairlines. */
@Composable
fun Card(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) = Column(
    modifier.fillMaxWidth().clip(RoundedCornerShape(Metrics.cardRadius)).background(Palette.current.wash),
    content = content,
)

@Composable
fun Hairline(inset: Dp = 0.dp) = HorizontalDivider(Modifier.padding(start = inset), 1.dp, Palette.current.edge)

/** Hairlines between things, as between the rows of a card. */
@Composable
fun <T> Rows(things: List<T>, row: @Composable (T) -> Unit) = things.forEachIndexed { index, thing ->
    if (index > 0) Hairline(14.dp)
    row(thing)
}

/** The name over a card. */
@Composable
fun CardTitle(text: String) = Text(
    text, Modifier.padding(horizontal = 4.dp), Palette.current.secondary,
    style = Typeface.detail.copy(fontWeight = FontWeight.SemiBold),
)

/** What is said in small: help, notes, where something is. */
@Composable
fun Detail(
    text: String, modifier: Modifier = Modifier, color: Color = Palette.current.secondary, maxLines: Int = Int.MAX_VALUE,
    align: TextAlign? = null,
) = Text(
    text, modifier, color, style = Typeface.detail, maxLines = maxLines, overflow = TextOverflow.Ellipsis, textAlign = align)

/** Text the user may want to copy. */
@Composable
fun Selectable(text: String, style: TextStyle, modifier: Modifier = Modifier, color: Color = Palette.current.text) =
    SelectionContainer(modifier) { Text(text, style = style, color = color) }

@Composable
fun Symbol(icon: ImageVector, tint: Color = Palette.current.secondary, size: Dp = 17.dp, label: String? = null) =
    Icon(icon, label, Modifier.size(size), tint)

@Composable
fun ProblemLine(message: String, style: TextStyle = Typeface.response) = Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
    Box(Modifier.padding(top = 2.dp)) { Symbol(Icons.problem, Palette.current.problem) }
    Selectable(message, style)
}

/** Something is on its way. */
@Composable
fun Working(size: Dp = 18.dp) = CircularProgressIndicator(Modifier.size(size), Palette.current.accent, 2.dp)

/** What is happening, how it went, or what went wrong. */
@Composable
fun StatusLine(busy: Boolean, failed: Boolean, message: String) {
    val palette = Palette.current
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        when {
            busy -> Working(15.dp)
            failed -> Symbol(Icons.problem, palette.problem)
            message.isNotEmpty() -> Symbol(Icons.done, palette.accent)
        }
        Detail(message, color = if (failed) palette.problem else palette.secondary, maxLines = 4)
    }
}

/** Groot's text field: on the sheet, ringed in the accent while typing; one that can't be
 * changed sits on the quiet fill instead. */
@Composable
fun GrootField(
    value: String, onChange: (String) -> Unit, modifier: Modifier = Modifier, placeholder: String = "",
    label: String = placeholder, enabled: Boolean = true, isSecret: Boolean = false, isCode: Boolean = false,
    isNumber: Boolean = false, lines: IntRange = 1..1, align: TextAlign = TextAlign.Start,
    trailing: (@Composable () -> Unit)? = null, onDone: (() -> Unit)? = null,
) {
    // With more than one, Return starts the next.
    val singleLine = lines.last == 1
    val palette = Palette.current
    val touch = remember { MutableInteractionSource() }
    val isFocused by touch.collectIsFocusedAsState()
    val shape = RoundedCornerShape(Metrics.fieldRadius)
    val style = (if (isCode) Typeface.code else Typeface.body).copy(color = palette.text, textAlign = align)
    BasicTextField(
        value, onChange, modifier.semantics { contentDescription = label }, enabled, textStyle = style,
        keyboardOptions = KeyboardOptions(
            autoCorrectEnabled = !isSecret && !isCode,
            keyboardType = if (isSecret) KeyboardType.Password else if (isNumber) KeyboardType.Decimal else KeyboardType.Text,
            imeAction = if (singleLine) ImeAction.Done else ImeAction.Default,
        ),
        keyboardActions = KeyboardActions(onDone = { onDone?.invoke() ?: defaultKeyboardAction(ImeAction.Done) }),
        singleLine = singleLine, minLines = lines.first, maxLines = lines.last,
        visualTransformation = if (isSecret) PasswordVisualTransformation() else VisualTransformation.None,
        interactionSource = touch, cursorBrush = SolidColor(palette.accent),
    ) { field ->
        Row(
            Modifier.heightIn(min = Metrics.field).clip(shape).background(if (enabled) palette.sheet else palette.wash)
                .border(if (isFocused) 1.5.dp else 1.dp, if (isFocused) palette.accent else palette.edge, shape)
                .padding(start = 11.dp, end = if (trailing == null) 11.dp else 0.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(Modifier.weight(1f).padding(vertical = 8.dp), Alignment.CenterStart) {
                if (value.isEmpty()) {
                    Text(
                        placeholder, Modifier.fillMaxWidth(), style = style, color = palette.secondary, maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                field()
            }
            trailing?.invoke()
        }
    }
}

/** The cursor goes here as soon as this is there: for a field somebody opened to type in. */
@Composable
fun Modifier.takingFocus(): Modifier {
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { focus.requestFocus() }
    return focusRequester(focus)
}

/** A labelled part of a form: the label small above, the control below. */
@Composable
fun LabeledField(label: String, content: @Composable ColumnScope.() -> Unit) =
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Detail(label)
        content()
    }

@Composable
fun GrootSwitch(isOn: Boolean, label: String, enabled: Boolean = true, onChange: (Boolean) -> Unit) {
    val palette = Palette.current
    Box(
        Modifier.heightIn(min = Metrics.touch)
            .toggleable(isOn, remember { MutableInteractionSource() }, null, enabled, Role.Switch, onChange)
            .semantics { contentDescription = label },
        Alignment.Center,
    ) {
        Box(
            Modifier.alpha(if (enabled) 1f else 0.4f).size(46.dp, 27.dp).clip(CircleShape)
                .background(if (isOn) palette.accent else palette.secondary.copy(alpha = 0.4f)),
        ) {
            Box(Modifier.offset(x = if (isOn) 21.5.dp else 2.5.dp, y = 2.5.dp).size(22.dp).clip(CircleShape).background(Color.White))
        }
    }
}

/** A tick in front of what it is for. */
@Composable
fun GrootCheckbox(isOn: Boolean, title: String, enabled: Boolean = true, onChange: (Boolean) -> Unit) = Row(
    Modifier.fillMaxWidth().heightIn(min = Metrics.touch)
        .toggleable(isOn, enabled = enabled, role = Role.Checkbox, onValueChange = onChange),
    Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    Symbol(if (isOn) Icons.done else Icons.circle, if (isOn) Palette.current.accent else Palette.current.secondary, 20.dp)
    Text(title, style = Typeface.body)
}

/** A few choices side by side: the Mac's segmented control. In large text they scroll. */
@Composable
fun <T> Segments(options: List<Pair<T, String>>, selected: T, modifier: Modifier = Modifier, onSelect: (T) -> Unit) {
    val palette = Palette.current
    val shown = if (palette.isDark) palette.edge else palette.sheet
    Row(modifier.selectableGroup().clip(CircleShape).background(palette.wash).horizontalScroll(rememberScrollState()).padding(3.dp)) {
        for ((value, title) in options) {
            val isShown = value == selected
            Box(
                Modifier.heightIn(min = 38.dp).clip(CircleShape).background(if (isShown) shown else Color.Transparent)
                    .selectable(isShown, role = Role.RadioButton) { onSelect(value) }.padding(horizontal = 13.dp),
                Alignment.Center,
            ) { Text(title, style = Typeface.button, color = if (isShown) palette.text else palette.secondary, maxLines = 1) }
        }
    }
}

/** One line of a menu. One with `checked` leaves room for a tick in front of all of them. */
class MenuItem(
    val title: String, val checked: Boolean? = null, val enabled: Boolean = true, val action: () -> Unit,
)

/** What opens a menu, and the menu under it. */
@Composable
fun GrootMenu(items: List<MenuItem>, trigger: @Composable (open: () -> Unit) -> Unit) {
    var isOpen by remember { mutableStateOf(false) }
    val haveTicks = items.any { it.checked != null }
    Box {
        trigger { isOpen = true }
        DropdownMenu(
            isOpen, { isOpen = false }, Modifier.heightIn(max = 420.dp), shape = RoundedCornerShape(Metrics.cardRadius),
            containerColor = Palette.current.sheet,
        ) {
            for (item in items) DropdownMenuItem(
                { Text(item.title, style = Typeface.body) },
                {
                    isOpen = false
                    item.action()
                },
                enabled = item.enabled,
                leadingIcon = if (!haveTicks) null else ({
                    if (item.checked == true) Symbol(Icons.check, Palette.current.accent) else Spacer(Modifier.size(17.dp))
                }),
            )
        }
    }
}

/** One of several choices, picked from a menu. */
@Composable
fun <T> Picker(options: List<Pair<T, String>>, selected: T, label: String, enabled: Boolean = true, onSelect: (T) -> Unit) =
    GrootMenu(options.map { (value, title) -> MenuItem(title, checked = value == selected) { onSelect(value) } }) { open ->
        val shown = options.firstOrNull { it.first == selected }?.second ?: selected.toString()
        GrootButton(shown, enabled = enabled, icon = Icons.choose, label = "$label: $shown", onClick = open)
    }

/** Something to say yes to before it happens. */
@Composable
fun GrootAlert(title: String, text: String, onDismiss: () -> Unit, buttons: @Composable ColumnScope.() -> Unit) =
    Sheet(onDismiss, foot = buttons) {
        Text(title, style = Typeface.lead)
        Detail(text)
    }

/** Something to fill in, over the page it belongs to. */
@Composable
fun GrootForm(
    title: String, about: String, onDismiss: () -> Unit, foot: @Composable ColumnScope.() -> Unit,
    content: @Composable ColumnScope.() -> Unit,
) = Sheet(onDismiss, foot, space = 16.dp) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(title, style = Typeface.field)
        if (about.isNotEmpty()) Detail(about)
    }
    content()
}

/** A sheet over everything: what it holds scrolls, its buttons stay in sight. */
@Composable
private fun Sheet(
    onDismiss: () -> Unit, foot: @Composable ColumnScope.() -> Unit, space: Dp = 12.dp, content: @Composable ColumnScope.() -> Unit,
) = Dialog(onDismiss, DialogProperties(usePlatformDefaultWidth = false)) {
    val shape = RoundedCornerShape(Metrics.panelRadius)
    Column(
        Modifier.imePadding().padding(16.dp).widthIn(max = 480.dp).fillMaxWidth().clip(shape).background(Palette.current.sheet)
            .border(1.dp, Palette.current.edge, shape).padding(Metrics.gutter),
        Arrangement.spacedBy(space),
    ) {
        Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState()), Arrangement.spacedBy(space), content = content)
        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.End, content = foot)
    }
}

/** One line and a small text under it, and what is done with it at the end: a row of a card. */
@Composable
fun CardRow(
    title: String, detail: String = "", icon: ImageVector? = null, tint: Color = Palette.current.accent,
    onClick: (() -> Unit)? = null, trailing: (@Composable RowScope.() -> Unit)? = null,
) = Row(
    Modifier.fillMaxWidth().heightIn(min = 48.dp)
        .then(if (onClick == null) Modifier else Modifier.clickable(role = Role.Button, onClick = onClick))
        .padding(horizontal = 14.dp, vertical = 9.dp),
    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    if (icon != null) Symbol(icon, tint, 18.dp)
    Column(Modifier.weight(1f), Arrangement.spacedBy(3.dp)) {
        Text(title, style = Typeface.body)
        if (detail.isNotEmpty()) Detail(detail)
    }
    trailing?.invoke(this)
}
