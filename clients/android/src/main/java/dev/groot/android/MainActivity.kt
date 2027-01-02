// The app's one screen: the board, with the panel at its foot, and the settings over it. What
// it shows belongs to the app (GrootApp.kt), so turning the phone or coming back loses
// nothing. The ways in from outside end here too: the assistant button, the tile, the
// widget, and what is shared from another app.
package dev.groot.android

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color.TRANSPARENT
import android.net.Uri
import android.os.Bundle
import android.os.Process
import android.os.SystemClock
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.ActivityResultLauncher
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp

class MainActivity : ComponentActivity() {
    /** Android can ask one thing at a time: a second question takes the first away unanswered. */
    private var isAsking = false
    private val microphone = registerForActivityResult(RequestPermission()) { isAllowed ->
        isAsking = false
        if (isAllowed) groot.panel.listen() else groot.panel.cannotListen()
    }
    private val notifications = registerForActivityResult(RequestPermission()) { isAsking = false }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            LaunchedEffect(groot.board.hasPreview) {
                if (groot.board.hasPreview) {
                    val elapsed = SystemClock.elapsedRealtime() - Process.getStartElapsedRealtime()
                    Log.i("Groot", "Board preview composed after ${elapsed} ms")
                }
            }
            LaunchedEffect(groot.isAwake, groot.board.loaded) {
                if (groot.isAwake && groot.board.loaded) reportFullyDrawn()
            }
            val isDark = Choices.appearance.isDark
            // Groot's own choice of light or dark counts for the system's bars too.
            LaunchedEffect(isDark) {
                val style = if (isDark) SystemBarStyle.dark(TRANSPARENT) else SystemBarStyle.light(TRANSPARENT, TRANSPARENT)
                enableEdgeToEdge(style, style)
            }
            GrootTheme { Screen(groot, ::listen) }
        }
        if (savedInstanceState != null) return
        take(intent)
        // Reminders, and answers that come while the app is away.
        if (!Notices.areAllowed) ask(notifications, Manifest.permission.POST_NOTIFICATIONS)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        take(intent)
    }

    override fun onStart() {
        super.onStart()
        Notices.clearAnswers()
    }

    private fun take(intent: Intent) {
        // Opened again from the recent apps: what it was first opened for is done.
        if (intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0) return
        if (intent.action in setOf(ASK, LISTEN, Intent.ACTION_ASSIST) + SHARES) groot.settings.close()
        when (intent.action) {
            ASK -> groot.panel.focus()
            LISTEN, Intent.ACTION_ASSIST -> listen()
            in SHARES -> groot.panel.take(intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString().orEmpty(), shared(intent))
        }
    }

    private fun shared(intent: Intent): List<Uri> =
        if (intent.action == Intent.ACTION_SEND_MULTIPLE) {
            intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java).orEmpty()
        } else listOfNotNull(intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java))

    private fun listen() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) groot.panel.listen()
        else ask(microphone, Manifest.permission.RECORD_AUDIO)
    }

    private fun ask(launcher: ActivityResultLauncher<String>, permission: String) {
        if (isAsking) return
        isAsking = true
        launcher.launch(permission)
    }

    companion object {
        /** Opens Groot with the cursor in its field. */
        const val ASK = "dev.groot.android.ASK"
        /** Opens Groot listening. */
        const val LISTEN = "dev.groot.android.LISTEN"
        private val SHARES = setOf(Intent.ACTION_SEND, Intent.ACTION_SEND_MULTIPLE)

        fun intent(context: Context, action: String): Intent =
            Intent(context, MainActivity::class.java).setAction(action).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }
}

@Composable
private fun Screen(app: GrootApp, listen: () -> Unit) = Box(Modifier.fillMaxSize().background(Palette.current.ground)) {
    val settings = app.settings
    if (settings.isOpen) Box(Modifier.safeDrawingPadding()) {
        SettingsView(settings) { place ->
            settings.close()
            app.board.turn(place)
        }
    } else BoardScreen(app, listen)
}

@Composable
private fun BoardScreen(app: GrootApp, listen: () -> Unit) = Box(Modifier.fillMaxSize()) {
    val (panel, board) = app.panel to app.board
    val density = LocalDensity.current
    val ground = Palette.current.ground
    var foot by remember { mutableStateOf(0.dp) }
    // Back puts away what lies on top, then leads to the board, then out. The pages opened on
    // the board, further in, go first.
    BackHandler(board.section != BoardSection.BOARD) { board.turn(BoardSection.BOARD) }
    BackHandler(board.question != null) { board.question = null }
    BackHandler(panel.mode != PanelMode.Ask && panel.mode !is PanelMode.Thinking && panel.mode !is PanelMode.Running, panel::close)

    DotGrid()
    CompositionLocalProvider(LocalFootRoom provides foot, LocalOpenLink provides board::openLink) {
        Column(Modifier.windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal))) {
            BoardHeader(board, menu(app))
            Box(Modifier.weight(1f)) {
                if (!app.isAwake && app.trouble.isNotEmpty()) StartProblem(app)
                else BoardContent(board)
            }
        }
    }
    Column(
        // What is on the board fades out under the panel rather than show around it.
        Modifier.align(Alignment.BottomCenter).fillMaxWidth().onSizeChanged { foot = with(density) { it.height.toDp() } }
            .background(Brush.verticalGradient(0f to ground.copy(alpha = 0f), 0.5f to ground.copy(alpha = 0.8f), 1f to ground))
            .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Bottom + WindowInsetsSides.Horizontal))
            .padding(start = 10.dp, end = 10.dp, top = 14.dp, bottom = 10.dp),
        Arrangement.spacedBy(8.dp), Alignment.CenterHorizontally,
    ) {
        BoardNotice(board)
        PanelView(panel, listen, { app.settings.open("Model") })
    }
}

/** What the Mac has in its menu bar and on the board. */
@Composable
private fun menu(app: GrootApp) = listOf(
    MenuItem("New Conversation", action = app.panel::newConversation),
    MenuItem("Speak Responses", checked = Choices.spokenResponses) { Choices.speakResponses(!Choices.spokenResponses) },
    MenuItem("Open When Groot Draws", checked = Choices.boardOpensItself) { Choices.openBoardItself(!Choices.boardOpensItself) },
    MenuItem("Clear What You Don't Keep", enabled = app.board.loaded && app.board.cards.any { !it.kept }, action = app.board::clear),
    MenuItem("Settings…") { app.settings.open() },
)

/** Startup failures still leave a way to repair settings and try again. */
@Composable
private fun StartProblem(app: GrootApp) = Box(Modifier.fillMaxSize().padding(bottom = LocalFootRoom.current), Alignment.Center) {
    Column(Modifier.widthIn(max = 340.dp).padding(horizontal = 14.dp), Arrangement.spacedBy(10.dp)) {
        ProblemLine(app.trouble, Typeface.body)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            GrootButton("Try Again", ButtonKind.PRIMARY, onClick = app::wake)
            GrootButton("Settings") { app.settings.open() }
        }
    }
}
