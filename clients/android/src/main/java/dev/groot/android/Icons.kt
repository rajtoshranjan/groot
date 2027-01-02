// The symbols, drawn for Groot after the ones the Mac's app uses (SF Symbols may only be
// used on Apple's devices). Each is named for what it stands for. On a 24-point square.
package dev.groot.android

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathFillType
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

object Icons {
    // The board's tabs.
    val board = line("M3 8.5 C6 3 9.5 3 8.5 8 C7.5 13 4 17.5 8 16.5 C13 15 13 6 16 7 C19 8 12 17 15 18 C17 18.6 19.5 16.5 21 14")
    val today = line("M3 6 L4.6 7.6 L7.6 4.6 M3 13 L4.6 14.6 L7.6 11.6 M4 19.5 H6.5 M11.5 6 H21 M11.5 13 H21 M11.5 19.5 H21")
    val notebook = line("M6.5 3.5 H19 V20.5 H6.5 A2 2 0 0 1 4.5 18.5 V5.5 A2 2 0 0 1 6.5 3.5 Z M4.5 18.5 A2 2 0 0 1 6.5 16.5 H19")
    val tools = line("M15 4 A5 5 0 1 0 20 9 L16.2 10.2 L13.8 7.8 Z M11.4 12.6 L4.5 19.5")
    val activity = line("M4 12 A8 8 0 1 0 6.3 6.3 M6 2.8 V6.6 H9.8 M12 8 V12.2 L15 14")

    // The pages of the settings.
    val general = line(
        "M12 6 A6 6 0 1 0 12.01 6 Z M12 9.6 A2.4 2.4 0 1 0 12.01 9.6 Z M12 3 V6 M12 18 V21 M3 12 H6 M18 12 H21 " +
            "M5.6 5.6 L7.8 7.8 M16.2 16.2 L18.4 18.4 M18.4 5.6 L16.2 7.8 M7.8 16.2 L5.6 18.4")
    val model = line("M10.5 4 C11.2 9 12.6 10.6 17.5 11.3 C12.6 12 11.2 13.6 10.5 18.6 C9.8 13.6 8.4 12 3.5 11.3 C8.4 10.6 9.8 9 10.5 4 Z M18.5 15.5 V20.5 M16 18 H21")
    val calendar = line("M5 5 H19 A1.5 1.5 0 0 1 20.5 6.5 V19 A1.5 1.5 0 0 1 19 20.5 H5 A1.5 1.5 0 0 1 3.5 19 V6.5 A1.5 1.5 0 0 1 5 5 Z M3.5 10 H20.5 M8 3 V7 M16 3 V7")
    val hold = line(
        "M20.5 10 V6.5 A1.5 1.5 0 0 0 19 5 H5 A1.5 1.5 0 0 0 3.5 6.5 V19 A1.5 1.5 0 0 0 5 20.5 H10.5 M3.5 10 H20.5 " +
            "M8 3 V7 M16 3 V7 M17 13 A4.2 4.2 0 1 0 17.01 13 Z M17 15.2 V17.4 L18.4 18.2")
    val clock = line("M12 4 A8 8 0 1 0 12.01 4 Z M12 8 V12.2 L15 14")
    val bell = line("M6 17 V11 A6 6 0 0 1 18 11 V17 L19.5 18.5 H4.5 Z M10 21 H14")
    val chat = line(
        "M4 4.5 H14 A1.5 1.5 0 0 1 15.5 6 V11.5 A1.5 1.5 0 0 1 14 13 H8.5 L5.5 16 V13 H4 A1.5 1.5 0 0 1 2.5 11.5 V6 A1.5 1.5 0 0 1 4 4.5 Z " +
            "M18.5 9 H20 A1.5 1.5 0 0 1 21.5 10.5 V15.5 A1.5 1.5 0 0 1 20 17 H18.5 V20 L15.5 17 H10.5")
    val devices = line(
        "M12.5 15 H4.5 V6 A1 1 0 0 1 5.5 5 H17.5 A1 1 0 0 1 18.5 6 V8 M2.5 18 H12.5 " +
            "M16.5 10.5 H20.5 A1 1 0 0 1 21.5 11.5 V19 A1 1 0 0 1 20.5 20 H16.5 A1 1 0 0 1 15.5 19 V11.5 A1 1 0 0 1 16.5 10.5 Z")
    val voice = line("M4 10 V14 M8 7 V17 M12 4 V20 M16 8 V16 M20 10.5 V13.5")
    val server = line("M4 9 H8.4 A2.3 2.3 0 1 1 12.6 9 H16 V12.4 A2.3 2.3 0 1 1 16 16.6 V20 H4 Z")
    val privacy = line(
        "M7.5 12 V6.5 A1.4 1.4 0 0 1 10.3 6.5 V11 M10.3 11 V4.6 A1.4 1.4 0 0 1 13.1 4.6 V11 M13.1 11 V5.6 A1.4 1.4 0 0 1 15.9 5.6 V12 " +
            "M15.9 12 V8.4 A1.4 1.4 0 0 1 18.7 8.4 V14.5 A6.3 6.3 0 0 1 12.4 21 C9 21 7.4 19 4.2 14.2 A1.4 1.4 0 0 1 6.4 12.5 L7.5 14")
    val approvals = line("M12 3 L19.5 6 V11.5 C19.5 16 16.5 19.5 12 21 C7.5 19.5 4.5 16 4.5 11.5 V6 Z M8.7 12 L11.2 14.5 L15.6 9.6")
    val advanced = line(
        "M3.5 6 H13 M17 6 H20.5 M15 4 A2 2 0 1 0 15.01 4 Z M3.5 12 H7 M11 12 H20.5 M9 10 A2 2 0 1 0 9.01 10 Z " +
            "M3.5 18 H13 M17 18 H20.5 M15 16 A2 2 0 1 0 15.01 16 Z")
    val group = line("M9 6 A3 3 0 1 0 9 12 A3 3 0 1 0 9 6 Z M15 12 A3 3 0 1 0 15 18 A3 3 0 1 0 15 12 Z")

    // What can be done.
    val close = line("M6 6 L18 18 M18 6 L6 18", width = 2.4f)
    val check = line("M5 12.5 L10 17.5 L19 7", width = 2.4f)
    val plus = line("M12 5 V19 M5 12 H19", width = 2.4f)
    val minus = line("M5 12 H19", width = 2.4f)
    val send = line("M12 19 V5.5 M6 11 L12 5 L18 11", width = 2.4f)
    val mic = line("M12 3 A3 3 0 0 1 15 6 V11 A3 3 0 0 1 9 11 V6 A3 3 0 0 1 12 3 Z M5.5 11 A6.5 6.5 0 0 0 18.5 11 M12 17.5 V21")
    val attach = line("M20 11.5 L11.8 19.7 A5 5 0 0 1 4.7 12.6 L13 4.3 A3.4 3.4 0 0 1 17.8 9.1 L9.6 17.3 A1.7 1.7 0 0 1 7.2 14.9 L14.8 7.3")
    val stop = shape("M8 6.5 H16 A1.5 1.5 0 0 1 17.5 8 V16 A1.5 1.5 0 0 1 16 17.5 H8 A1.5 1.5 0 0 1 6.5 16 V8 A1.5 1.5 0 0 1 8 6.5 Z")
    val more = shape(dot(5.5f, 12f, 1.8f) + dot(12f, 12f, 1.8f) + dot(18.5f, 12f, 1.8f))
    val pin = line("M8.5 3.5 H15.5 M9.8 3.5 V9.5 L7 13.5 H17 L14.2 9.5 V3.5 M12 13.5 V20.5")
    val refresh = line("M20 12 A8 8 0 1 1 17.7 6.3 M18 2.8 V6.6 H14.2")
    val undo = line("M8 5 L4 9 L8 13 M4 9 H14.5 A5 5 0 0 1 14.5 19 H8")
    val trash = line("M4 7 H20 M9 7 V4 H15 V7 M6 7 L7 20.5 H17 L18 7 M10 11 V16.5 M14 11 V16.5")
    val edit = line("M4 20 L5 15.5 L15.8 4.7 A1.9 1.9 0 0 1 18.5 4.7 L19.3 5.5 A1.9 1.9 0 0 1 19.3 8.2 L8.5 19 Z M13.8 6.7 L17.3 10.2")
    val back = line("M15 5 L8 12 L15 19")
    val forward = line("M9 5 L16 12 L9 19")
    val down = line("M5 9 L12 16 L19 9")
    val up = line("M5 15 L12 8 L19 15")
    val choose = line("M7.5 9.5 L12 5 L16.5 9.5 M7.5 14.5 L12 19 L16.5 14.5")

    val chart = line("M4 20 H20 M7 16.5 V11 M12 16.5 V5 M17 16.5 V8.5", width = 2.2f)
    val table = line("M5 5 H19 A1.5 1.5 0 0 1 20.5 6.5 V17.5 A1.5 1.5 0 0 1 19 19 H5 A1.5 1.5 0 0 1 3.5 17.5 V6.5 A1.5 1.5 0 0 1 5 5 Z M3.5 9.7 H20.5 M3.5 14.3 H20.5 M10 9.7 V19")

    // How something stands.
    val circle = line("M12 3.5 A8.5 8.5 0 1 0 12.01 3.5 Z")
    val dashed = line((0 until 8).joinToString(" ") { arc(it * 45.0, 26.0) })
    val dot = shape(dot(12f, 12f, 8f))
    val done = shape(DISC + "M10.6 16.6 L6.4 12.4 L7.9 10.9 L10.6 13.6 L16.1 8.1 L17.6 9.6 Z")
    val problem = shape(DISC + "M10.9 6.5 H13.1 V13.2 H10.9 Z M10.9 15.2 H13.1 V17.4 H10.9 Z")
    val playing = shape(DISC + "M10 8 L16 12 L10 16 Z")
    val paused = shape(DISC + "M8.8 8 H11 V16 H8.8 Z M13 8 H15.2 V16 H13 Z")
    val stopped = line("M12 3.5 A8.5 8.5 0 1 0 12.01 3.5 Z M9.5 9.5 H14.5 V14.5 H9.5 Z")
    val blocked = line("M12 3.5 A8.5 8.5 0 1 0 12.01 3.5 Z M12 7.5 V13 M12 16.3 V16.4")
    val waiting = line("M6.5 3.5 H17.5 M6.5 20.5 H17.5 M8 3.5 V7 C8 9.5 12 10.5 12 12 C12 10.5 16 9.5 16 7 V3.5 M8 20.5 V17 C8 14.5 12 13.5 12 12 C12 13.5 16 14.5 16 17 V20.5")
    val warning = line("M12 4 L21 19.5 H3 Z M12 10 V14 M12 16.7 V16.8")
    val working = line("M4 12 A8 8 0 0 1 17.7 6.3 M20 12 A8 8 0 0 1 6.3 17.7 M18 2.8 V6.6 H14.2 M6 21.2 V17.4 H9.8")
    val live = line("M12 11.9 V12.1 M8.7 8.5 A5 5 0 0 0 8.7 15.5 M15.3 8.5 A5 5 0 0 1 15.3 15.5 M5.8 5.5 A9.2 9.2 0 0 0 5.8 18.5 M18.2 5.5 A9.2 9.2 0 0 1 18.2 18.5")
    val repeats = line("M5 11 V9 A3 3 0 0 1 8 6 H19 M16 3 L19 6 L16 9 M19 13 V15 A3 3 0 0 1 16 18 H5 M8 15 L5 18 L8 21")

    // Quiet hours, and the briefing.
    val rings = shape("M6 17 V11 A6 6 0 0 1 18 11 V17 L19.5 18.8 H4.5 Z M9.5 20.2 H14.5 A2.5 1.6 0 0 1 9.5 20.2 Z")
    val moon = shape("M20 14.5 A8.5 8.5 0 1 1 9.5 4 A7 7 0 0 0 20 14.5 Z")
    val sun = line(
        "M12 8 A4 4 0 1 0 12.01 8 Z M12 2.5 V4.5 M12 19.5 V21.5 M2.5 12 H4.5 M19.5 12 H21.5 " +
            "M5.3 5.3 L6.7 6.7 M17.3 17.3 L18.7 18.7 M18.7 5.3 L17.3 6.7 M6.7 17.3 L5.3 18.7")
    val silent = line("M6 17 V11 A6 6 0 0 1 18 11 V17 L19.5 18.5 H4.5 Z M10 21 H14 M4 4 L20 20")
    val sunrise = line("M3 19.5 H21 M6 16 A6 6 0 0 1 18 16 M12 3 V8 M9.5 5.5 L12 3 L14.5 5.5 M3 13 L4.4 13.8 M21 13 L19.6 13.8")

    // What a thing is.
    val hidden = line("M3 12 C6 7.5 9 5.8 12 5.8 C15 5.8 18 7.5 21 12 C18 16.5 15 18.2 12 18.2 C9 18.2 6 16.5 3 12 Z M12 9.5 A2.5 2.5 0 1 0 12.01 9.5 Z M4 4 L20 20")
    val person = line("M12 4 A4 4 0 1 0 12.01 4 Z M4.5 20.5 A7.5 7.5 0 0 1 19.5 20.5")
    val document = line("M6 3.5 H14 L19 8.5 V20.5 H6 Z M14 3.5 V8.5 H19 M9 13 H16 M9 16.8 H14")
    val photo = line(
        "M5 5 H19 A1.5 1.5 0 0 1 20.5 6.5 V17.5 A1.5 1.5 0 0 1 19 19 H5 A1.5 1.5 0 0 1 3.5 17.5 V6.5 A1.5 1.5 0 0 1 5 5 Z " +
            "M4 17.5 L9.5 11.5 L14 16 L16 14 L20 18 M15.5 8.2 A1.3 1.3 0 1 0 15.51 8.2 Z")
    val skill = line("M12 6.5 C10 4.8 7 4.5 3.5 5 V18.5 C7 18 10 18.3 12 20 C14 18.3 17 18 20.5 18.5 V5 C17 4.5 14 4.8 12 6.5 Z M12 6.5 V20")
    val folder = line("M3.5 6 H9.5 L11.5 8.5 H20.5 V19 H3.5 Z")

    private const val DISC = "M12 3 A9 9 0 1 0 12.01 3 Z "

    private fun dot(x: Float, y: Float, r: Float) = "M$x ${y - r} A$r $r 0 1 0 ${x + 0.01f} ${y - r} Z "

    private fun arc(from: Double, length: Double): String {
        fun at(degrees: Double) = "%.2f %.2f".format(
            java.util.Locale.ROOT, 12 + 8.5 * cos(degrees * PI / 180), 12 + 8.5 * sin(degrees * PI / 180))
        return "M${at(from)} A8.5 8.5 0 0 1 ${at(from + length)}"
    }

    private fun line(path: String, width: Float = 1.8f): ImageVector = vector().addPath(
        addPathNodes(path), stroke = SolidColor(Color.Black), strokeLineWidth = width,
        strokeLineCap = StrokeCap.Round, strokeLineJoin = StrokeJoin.Round,
    ).build()

    private fun shape(path: String): ImageVector = vector().addPath(
        addPathNodes(path), pathFillType = PathFillType.EvenOdd, fill = SolidColor(Color.Black),
    ).build()

    private fun vector() = ImageVector.Builder(
        defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)
}
