// What Groot will do later by itself, on the board under Today, after the Mac's
// Scheduled.swift: what, when and how it repeats, how it went last time, and doing it now,
// pausing it or cancelling it. Setting one is a matter of asking Groot.
package dev.groot.android

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import org.json.JSONObject

class ScheduledTask(sent: JSONObject) {
    val id = sent.text("id")
    val title = sent.text("title")
    val task = sent.text("task")
    val isPaused = sent.optBoolean("paused")
    val isRunning = sent.optBoolean("running")
    val repeats = !sent.isNull("repeats")
    private val last = sent.text("last")
    val wentWrong = last == "failed"

    /** "Today, 18:00  ·  Every weekday at 18:00", or why there is no time. */
    val at: String = listOfNotNull(
        if (isRunning) "Doing it now" else if (isPaused) "Paused" else sent.textOrNull("next")?.let { Moments.listed(it) },
        Moments.rhythm(sent.textOrNull("repeats"), sent.textOrNull("until")),
    ).joinToString("  ·  ")

    /** "Last time: done  ·  Today, 08:00". */
    val story: String? = Moments.parse(sent.text("last_at"))?.let { at ->
        WENT[last]?.let { "Last time: $it  ·  ${Moments.listed(at)}" }
    }

    private companion object {
        val WENT = mapOf("ok" to "done", "stopped" to "you stopped it", "failed" to "it didn't work")
    }
}

/** `turn` does it now, pauses it or goes on with it. */
@Composable
fun ScheduledRow(
    task: ScheduledTask, isLeaving: Boolean, turn: (String) -> Unit, cancel: () -> Unit, undo: () -> Unit,
) = Row(
    Modifier.fillMaxWidth().heightIn(min = 46.dp).padding(start = 12.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    val palette = Palette.current
    Symbol(if (task.repeats) Icons.repeats else Icons.clock, if (isLeaving || task.isPaused) palette.secondary else palette.accent, 19.dp)
    Column(Modifier.weight(1f).padding(vertical = 6.dp), Arrangement.spacedBy(1.dp)) {
        Leavable(task.title, isLeaving)
        Detail(task.task, maxLines = 3)
        Detail(task.at)
        if (task.story != null) Detail(task.story, color = if (task.wentWrong) palette.problem else palette.secondary)
        // Their words start where the others do.
        if (!isLeaving && !task.isRunning) Row(Modifier.offset(x = (-8).dp)) {
            if (task.isPaused) TextButton("Resume it") { turn("resume") }
            else {
                TextButton("Do it now") { turn("run") }
                TextButton("Pause it") { turn("pause") }
            }
        }
    }
    if (isLeaving) UndoButton(undo)
    else IconButton(Icons.close, if (task.repeats) "Cancel it and all its repeats" else "Cancel it", onClick = cancel)
}
