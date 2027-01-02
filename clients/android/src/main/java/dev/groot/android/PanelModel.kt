// The Groot panel: the one surface everything Groot says or asks appears in, as on the Mac
// (Panel.swift). A question and its answer, a write to review and what became of it are
// modes of it, never screens of their own.
package dev.groot.android

import android.net.Uri
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import java.util.UUID
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

sealed interface PanelMode {
    /** The field, waiting for a question. */
    data object Ask : PanelMode
    /** The microphone is open: the field shows the words as they come. */
    data object Listening : PanelMode
    /** The question, sent; the seedling turns its leaves until the answer comes. */
    data class Thinking(val question: String) : PanelMode
    data class Answered(val answer: Answer) : PanelMode
    /** A question failed: why, under the field so it can be asked again. `isGroots` when it
     * was Groot that couldn't, which the choice of a model often puts right. */
    data class Problem(val message: String, val isGroots: Boolean = false) : PanelMode
    /** A write waiting for the user, shown in full. */
    data class Review(val proposal: Proposal) : PanelMode
    /** The user said yes to it, and it runs. */
    data class Running(val title: String) : PanelMode
    /** What became of a reviewed write, or why it couldn't be done. */
    data class Result(val title: String, val text: String, val failed: Boolean) : PanelMode

    /** The question field sits in the header: asking, and what follows a question. */
    val hasField get() = this !is Review && this !is Running && this !is Result
}

/** An answer, and what came with it. `note` is what to know beside it: that another model answered. */
class Answer(val question: String, val text: String, val note: String, val waiting: List<Proposal>)

/** What the service says to a question. */
class Reply(sent: JSONObject) {
    val text = sent.text("answer")
    val proposals = sent.objects("proposals").map(::Proposal)
    /** About how it was answered: shown under it, never said aloud. */
    val note = sent.text("note")
    /** False when there is nothing to say aloud. */
    val speak = sent.optBoolean("speak", true)
    val isDone = sent.text("outcome") == "ok"
    /** The work goes on without the user: how it ended comes later (`followFinished`). */
    val goesOn = sent.text("outcome") == "background"
}

/** What the user decided about a write that waited for them. */
sealed interface Decision {
    data object Run : Decision
    data object Reject : Decision
    /** Run it, and from now on whatever is like it, where what is named here is the same. */
    class Always(val kept: Set<String>) : Decision
}

class PanelModel(private val app: GrootApp) {
    val seedling = SeedlingModel()
    /** What goes with the question being written. */
    val attachments = Attachments(app.scope) { AttachmentFiles.copy(app, it) }
    private val speech = Speech(app)

    var mode by mutableStateOf<PanelMode>(PanelMode.Ask)
        private set
    var draft by mutableStateOf("")
    /** The cursor is to go to the field, until it is there. */
    var wantsFocus by mutableStateOf(false)
    /** Every write that waits for the user's yes, whatever it came from. */
    var waiting by mutableStateOf(emptyList<Proposal>())
        private set
    /** Groot did something: a list on screen may be out of date. */
    var afterAnswer: () -> Unit = {}

    /** One question, and the id its stop shares: a late stop never ends another. */
    private class Turn(val question: String, var files: List<Attachment>, val isSpoken: Boolean) {
        val id: String = UUID.randomUUID().toString().replace("-", "")
        /** The question as the user sees it again. */
        val shown = Attachments.named(question, files)
        var sent = false
        var isStopped = false
    }

    private var turn by mutableStateOf<Turn?>(null)
    private var makingWay: Job? = null
    /** Questions that went on in the background and haven't ended yet. */
    private var goingOn by mutableIntStateOf(0)
    /** What came while the panel was in use, oldest first. */
    private val later = ArrayDeque<PanelMode>()

    fun focus() {
        wantsFocus = true
    }

    // Asking

    fun submit() = ask(draft, isSpoken = false)

    private fun ask(asked: String, isSpoken: Boolean) {
        val question = asked.trim()
        // A file needs no words.
        if (question.isEmpty() && attachments.files.isEmpty()) return
        if (attachments.coming > 0) return keep(question)
        if (question.length > LONGEST) {
            mode = PanelMode.Problem("That is ${question.length} characters long, and Groot takes up to $LONGEST at once.")
            return
        }
        speech.hush()
        makeWay()
        val mine = Turn(question, attachments.hand(), isSpoken)
        turn = mine
        draft = ""
        mode = PanelMode.Thinking(mine.shown)
        seedling.state = SeedlingState.THINKING
        app.scope.launch {
            Awake.during { answer(mine) }
            AttachmentFiles.discard(mine.files)
        }
    }

    /** What goes along is still being copied: what was said waits for it in the field. */
    private fun keep(question: String) {
        draft = question
        if (mode !is PanelMode.Listening) return
        seedling.state = SeedlingState.IDLE
        mode = PanelMode.Ask
    }

    /** Puts a question back to be asked again, unless the user is writing something else. */
    private fun giveBack(mine: Turn) {
        if (draft.isNotEmpty()) return
        draft = mine.question
        if (!attachments.isEmpty) return
        attachments.giveBack(mine.files)
        mine.files = emptyList()
    }

    private suspend fun answer(mine: Turn) {
        makingWay?.join()
        // A question typed during cold start may be stopped or replaced before it is sent.
        if (!app.isAwake) {
            snapshotFlow { turn !== mine || app.isAwake || app.trouble.isNotEmpty() }.first { it }
        }
        if (turn !== mine) return
        if (!app.isAwake) {
            turn = null
            seedling.state = SeedlingState.IDLE
            giveBack(mine)
            mode = PanelMode.Problem(app.trouble, isGroots = true)
            return
        }
        mine.sent = true
        val question = JSONObject().put("text", mine.question).put("voice_turn", mine.id)
        val output = Groot.ask(question.put("files", JSONArray(mine.files.map { it.file.path })))
        val reply = output.read { Reply(JSONObject(it)) }
        if (reply?.goesOn == true) goOn()
        afterAnswer()
        refreshWaiting()
        // It made way for another question. Done all the same, its answer still counts.
        if (turn !== mine) {
            if (reply?.isDone == true) finished(reply, mine.shown)
            return
        }
        turn = null
        if (mine.isStopped) return
        if (reply == null) {
            seedling.state = SeedlingState.ERROR
            giveBack(mine)
            mode = PanelMode.Problem("Groot couldn't answer. ${output.error}", isGroots = true)
            return
        }
        seedling.state = SeedlingState.IDLE
        mode = PanelMode.Answered(Answer(mine.shown, reply.text, reply.note, reply.proposals))
        // Of work that goes on, how it ended is told: one notification is enough.
        if (!app.isVisible && !reply.goesOn) Notices.answer(mine.shown, reply.text)
        if (mine.isSpoken && reply.speak && Choices.spokenResponses) say(reply.text)
    }

    /** The user has something new to say while Groot works: what it does goes on in the
     * background if it can. */
    private fun makeWay() {
        val before = turn ?: return
        turn = null
        if (before.sent) makingWay = app.scope.launch { steer(before, makeWay = true) }
    }

    /** Stops the pending answer, or what is being said. */
    fun stop() {
        speech.hush()
        val mine = turn ?: return
        mine.isStopped = true
        turn = null
        giveBack(mine)
        mode = PanelMode.Ask
        app.scope.launch {
            seedling.state = SeedlingState.STOPPED
            if (mine.sent) steer(mine, makeWay = false)
            delay(SHRUG)
            if (seedling.state == SeedlingState.STOPPED) seedling.state = SeedlingState.IDLE
        }
    }

    private suspend fun steer(running: Turn, makeWay: Boolean) = Groot.ask(
        JSONObject().put("text", "stop").put("steer", true).put("make_way", makeWay).put("voice_turn", running.id))

    fun newConversation() {
        close()
        app.scope.launch {
            val output = Groot.run("new-conversation")
            if (!output.ok) mode = PanelMode.Problem(output.error)
        }
        focus()
    }

    // Speaking

    /** Opens the microphone; the caller has asked for it already. */
    fun listen() {
        speech.hush()
        seedling.state = SeedlingState.LISTENING
        seedling.level = 0f
        mode = PanelMode.Listening
        speech.listen(object : Speech.Listener {
            override fun hears(text: String) {
                draft = text
            }

            override fun loudness(level: Float) {
                seedling.level = level
            }

            override fun heard(text: String) = ask(text, isSpoken = true)

            override fun problem(message: String) {
                seedling.state = SeedlingState.IDLE
                mode = PanelMode.Problem(message)
            }
        })
    }

    fun cannotListen() {
        mode = PanelMode.Problem("Allow Groot the microphone in the phone's settings to ask by voice.")
    }

    private fun say(text: String) {
        seedling.state = SeedlingState.SPEAKING
        speech.say(text) { if (seedling.state == SeedlingState.SPEAKING) seedling.state = SeedlingState.IDLE }
    }

    // Reviewing

    suspend fun refreshWaiting() {
        waiting = Groot.run("actions", "--json").read { JSONArray(it).objects().map(::Proposal) } ?: return
    }

    fun review(proposal: Proposal) {
        speech.hush()
        mode = PanelMode.Review(proposal)
    }

    /** Runs or rejects a reviewed write, exactly as it was shown. */
    fun decide(proposal: Proposal, decision: Decision) {
        waiting = waiting.filter { it.id != proposal.id }
        val isRejected = decision is Decision.Reject
        mode = PanelMode.Running(if (isRejected) "Rejecting it…" else if (proposal.opensAddress) "Opening it…" else "Running it…")
        seedling.state = SeedlingState.THINKING
        val always = if (decision is Decision.Always) AlwaysOffer.arguments(decision.kept) else emptyList()
        app.scope.launch {
            val output = Awake.during {
                if (isRejected) Groot.run("reject", proposal.id)
                else Groot.run("confirm", proposal.id, "--json", *always.toTypedArray())
            }
            val result = if (isRejected) rejected(output) else ran(proposal, output)
            seedling.state = if (result.failed) SeedlingState.ERROR else SeedlingState.IDLE
            if (mode is PanelMode.Running) mode = result else later.add(result)
            if (!app.isVisible) Notices.answer(result.title, result.text)
            refreshWaiting()
            afterAnswer()
        }
    }

    private fun ran(proposal: Proposal, output: Groot.Output): PanelMode.Result {
        val outcome = output.read(::JSONObject)
            ?: return PanelMode.Result(CANNOT_RUN, "$CANNOT_RUN. ${output.error}", failed = true)
        val failed = outcome.text("status") != "executed"
        val title = if (failed) CANNOT_RUN else if (proposal.isMadeTool) proposal.title.substringAfter(": ") else "Done"
        return PanelMode.Result(title, outcome.text("output").ifEmpty { if (failed) "$CANNOT_RUN." else "Done." }, failed)
    }

    private fun rejected(output: Groot.Output) =
        if (output.ok) PanelMode.Result("Rejected", "Nothing has run.", failed = false)
        else PanelMode.Result("Couldn't reject it", "Couldn't reject it. ${output.error}", failed = true)

    /** What was shared from another app, to say something about before it is asked. */
    fun take(text: String, files: List<Uri>) {
        if (text.isBlank() && files.isEmpty()) return
        close()
        if (text.isNotBlank()) draft = text.trim()
        attachments.add(files)
        focus()
    }

    /** The app has left the screen, and an open microphone with it. */
    fun leave() {
        if (mode is PanelMode.Listening) close()
    }

    /** Puts away what the panel shows. A question in flight goes on. */
    fun close() {
        speech.hush()
        speech.stopListening()
        if (turn == null) seedling.state = SeedlingState.IDLE
        if (mode is PanelMode.Listening) draft = ""
        val pending = turn
        mode = later.removeFirstOrNull() ?: if (pending == null) PanelMode.Ask else PanelMode.Thinking(pending.shown)
    }

    // In the background

    private fun goOn() {
        goingOn++
        Awake.hold()
    }

    /** Hears of work that went on in the background, for as long as somebody could be told. */
    suspend fun followFinished() {
        var last: String? = null
        while (true) {
            snapshotFlow { app.isVisible || goingOn > 0 || Choices.staysConnected || mode is PanelMode.Thinking }.first { it }
            val output = Groot.finished(last)
            if (!output.ok) {
                delay(AWAY)
                continue
            }
            val work = output.read(::JSONObject) ?: continue
            last = work.text("id")
            if (goingOn > 0) {
                goingOn--
                Awake.release()
            }
            refreshWaiting()
            work.optJSONObject("result")?.let { finished(Reply(it), work.text("question")) }
            afterAnswer()
        }
    }

    /** It shows beside whatever the user does now, and never takes its place. */
    private fun finished(reply: Reply, question: String) {
        // Some may have been decided by now.
        val open = reply.proposals.filter { asked -> waiting.any { it.id == asked.id } }
        val answered = PanelMode.Answered(Answer(question, reply.text, reply.note, open))
        if (!app.isVisible) Notices.answer(question, reply.text)
        if (isInUse) later.add(answered) else mode = answered
    }

    private val isWriting get() = draft.isNotEmpty() || !attachments.isEmpty

    private val isInUse: Boolean
        get() = when (val shown = mode) {
            PanelMode.Ask, is PanelMode.Problem -> isWriting
            is PanelMode.Answered -> isWriting || shown.answer.waiting.isNotEmpty() || seedling.state == SeedlingState.SPEAKING
            else -> true
        }

    private companion object {
        /** As much as the service takes in one question. */
        const val LONGEST = 4000
        const val SHRUG = 1500L
        const val AWAY = 5000L
        const val CANNOT_RUN = "Couldn't run it"
    }
}
