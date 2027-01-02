// What is on Groot's board, and how the app hears of it, after the Mac's BoardModel.swift.
// The service decides what a card holds; what is done here goes through `groot board`.
package dev.groot.android

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.graphics.vector.ImageVector
import kotlinx.coroutines.Job
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import org.json.JSONObject

data class BoardCard(
    val id: String, val title: String, val changed: String, val kept: Boolean, val wide: Boolean, val blocks: List<Block>,
    /** The tool a live card asks, in words; empty when Groot wrote the card itself. */
    val source: String,
    val readAt: String?,
    /** Why it couldn't be read the last time. */
    val problem: String,
) {
    constructor(sent: JSONObject) : this(
        sent.text("id"), sent.text("title"), sent.text("changed"), sent.optBoolean("kept"), sent.optBoolean("wide"),
        Block.all(sent.optJSONArray("blocks")), sent.text("source"), sent.textOrNull("read_at"), sent.text("problem"),
    )

    val isLive get() = source.isNotEmpty()

    /** "Todos: list todos · 09:14". */
    val origin: String
        get() {
            val words = source.replaceFirstChar(Char::uppercase)
            val at = readAt?.let(Moments::parse) ?: return words
            return "$words · ${Moments.moment(at)}"
        }
}

/** The board's tabs: what Groot draws, and what there is to look through at any time. */
enum class BoardSection(val title: String, val icon: ImageVector) {
    BOARD("Board", Icons.board),
    TODAY("Today", Icons.today),
    NOTEBOOK("Notebook", Icons.notebook),
    TOOLS("Tools", Icons.tools),
    ACTIVITY("Activity", Icons.activity),
}

/** A place on the board that something else in the app leads to. */
enum class BoardPlace { TODAY, NOTEBOOK, ABOUT_YOU, TOOLS, CHANGES, REPLACED }

/** Something to say yes to before it happens: opening an address, deleting for good. */
class BoardQuestion(
    val title: String, val text: String, val yes: String,
    /** Nothing brings it back. */
    val isFinal: Boolean = false,
    val act: () -> Unit,
)

class BoardModel(private val app: GrootApp) {
    var cards by mutableStateOf(emptyList<BoardCard>())
        private set
    var loaded by mutableStateOf(false)
        private set
    var hasPreview by mutableStateOf(false)
        private set

    /** Never let a late preview replace the live edition or make an old card look new. */
    fun preview(saved: List<BoardCard>) {
        if (loaded) return
        cards = saved
        hasPreview = true
    }

    var section by mutableStateOf(BoardSection.BOARD)
        private set
    /** What Groot drew last, ringed for a moment. */
    var fresh by mutableStateOf<String?>(null)
        private set
    /** What you took off a moment ago, still shown with Undo. */
    var removed by mutableStateOf(emptyList<BoardCard>())
        private set
    var problem by mutableStateOf("")
        private set
    var question by mutableStateOf<BoardQuestion?>(null)

    val today = TodayModel(app)
    val notebook = NotebookModel(app)
    val tools = MadeToolsModel(app)
    val skills = SkillsModel(app)
    val activity = ActivityModel(app)

    /** When each card was last changed. Null until the first answer, which is no news. */
    private var known: Map<String, String>? = null
    private var lastTurned: String? = null
    /** What you put back yourself: seeing it again is not Groot's doing. */
    private var putBack = emptySet<String>()
    private var looking: Job? = null

    /** Hears of every change, for as long as the app is on the screen. */
    suspend fun follow() {
        var revision: String? = null
        while (true) {
            snapshotFlow { app.isVisible }.first { it }
            val output = Groot.board(revision)
            if (!output.ok) {
                if (!loaded && app.isAwake) {
                    cards = emptyList()
                    hasPreview = false
                    problem = output.error
                }
                delay(AWAY)
                continue
            }
            val contents = output.read(::JSONObject) ?: continue
            revision = contents.text("revision")
            receive(contents)
        }
    }

    private fun receive(contents: JSONObject) {
        val found = contents.objects("cards").map(::BoardCard)
        val news = news(found, known) - putBack
        putBack = putBack - found.map { it.id }.toSet()
        val window = contents.optJSONObject("window")
        val isTurned = known != null && window != null && window.text("id") != lastTurned
        lastTurned = window?.text("id")
        known = found.associate { it.id to it.changed }
        cards = found
        if (!loaded) {
            loaded = true
            hasPreview = false
            problem = ""
            // What the live cards show takes asking, now that there may be some.
            look()
        }
        news.firstOrNull()?.let {
            if (Choices.boardOpensItself) turn(BoardSection.BOARD)
            ring(it)
        }
        if (isTurned && window?.optBoolean("open") == true) turn(BoardSection.BOARD)
    }

    fun turn(to: BoardSection) {
        if (section == to) return
        section = to
        question = null
        look()
    }

    fun turn(to: BoardPlace) = when (to) {
        BoardPlace.TODAY -> turn(BoardSection.TODAY)
        BoardPlace.NOTEBOOK, BoardPlace.ABOUT_YOU -> {
            notebook.back()
            notebook.showsYou = to == BoardPlace.ABOUT_YOU
            turn(BoardSection.NOTEBOOK)
        }
        BoardPlace.TOOLS -> turn(BoardSection.TOOLS)
        BoardPlace.CHANGES, BoardPlace.REPLACED -> {
            activity.show(if (to == BoardPlace.CHANGES) ActivityKind.CHANGES else ActivityKind.REPLACED)
            turn(BoardSection.ACTIVITY)
        }
    }

    fun appear(isVisible: Boolean) {
        if (!isVisible) question = null
        look()
    }

    /** Groot has just finished something, which may have changed what a list shows. The
     * cards hear of that by themselves. */
    fun catchUp() {
        if (section != BoardSection.BOARD) look()
    }

    /** Reads what is on screen, and again now and then where it changes by itself. */
    private fun look() {
        looking?.cancel()
        looking = if (!app.isVisible) null else app.scope.launch {
            do {
                read()
                val changesByItself = section == BoardSection.BOARD || section == BoardSection.TODAY
                delay(REFRESH)
            } while (changesByItself)
        }
    }

    private suspend fun read() = when (section) {
        BoardSection.BOARD -> if (loaded && cards.any { it.isLive }) run("refresh") else Unit
        BoardSection.TODAY -> today.reload()
        BoardSection.NOTEBOOK -> notebook.reload()
        BoardSection.TOOLS -> coroutineScope {
            launch { tools.reload() }
            skills.reload()
        }
        BoardSection.ACTIVITY -> activity.reload()
    }

    fun keep(card: BoardCard) {
        cards = cards.map { if (it.id == card.id) it.copy(kept = !it.kept) else it }
        change(if (card.kept) "let-go" else "keep", card.id)
    }

    fun refresh(card: BoardCard) = change("refresh", card.id)

    fun remove(card: BoardCard) {
        takeOff(listOf(card))
        change("remove", card.id)
    }

    /** Everything that isn't kept. */
    fun clear() {
        takeOff(cards.filter { !it.kept })
        change("clear")
    }

    fun undoRemove() {
        val back = removed
        removed = emptyList()
        putBack = back.map { it.id }.toSet()
        app.scope.launch { for (card in back) run("restore", card.id) }
    }

    fun dismissProblem() {
        problem = ""
    }

    /** Whoever wrote a card, a tap shows where it leads first. */
    fun openLink(address: String) {
        if (section == BoardSection.BOARD && !loaded) return
        question = BoardQuestion("Open this address in your browser?", address, "Open") { Phone.browse(address) }
    }

    private fun takeOff(gone: List<BoardCard>) {
        if (gone.isEmpty()) return
        val ids = gone.map { it.id }.toSet()
        cards = cards.filter { it.id !in ids }
        removed = gone
        app.scope.launch {
            delay(UNDO)
            if (removed === gone) removed = emptyList()
        }
    }

    private fun change(vararg arguments: String) {
        app.scope.launch { run(*arguments) }
    }

    private suspend fun run(vararg arguments: String) {
        problem = Groot.run("board", *arguments).error
    }

    private fun ring(id: String) {
        fresh = id
        app.scope.launch {
            delay(RINGED)
            if (fresh == id) fresh = null
        }
    }

    companion object {
        private const val AWAY = 5000L
        private const val UNDO = 6000L
        private const val RINGED = 2500L
        private const val REFRESH = 60_000L

        /** The cards that are new or drawn again, the last changed first. A live card that
         * was only read again is neither. */
        fun news(cards: List<BoardCard>, known: Map<String, String>?): List<String> =
            if (known == null) emptyList()
            else cards.filter { known[it.id] != it.changed }.sortedByDescending { it.changed }.map { it.id }
    }
}
