// Settings → Devices, after the Mac's Devices.swift: the user's other machines with Groot on
// them, who is there, letting one more in and removing one. Everything goes through
// `groot devices`; a code is shown and typed, never logged or passed as an argument.
package dev.groot.android

import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.os.PersistableBundle
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

class Device(sent: JSONObject) {
    val id = sent.text("id")
    val name = sent.text("name")
    val system = sent.text("system")
    val isThis = sent.optBoolean("this")
    val isLive = sent.optBoolean("live")
    /** It looks after what must happen once, for the time being. */
    val isMaster = sent.optBoolean("master")
    /** Why data isn't shared with it, or not all, as a sentence. Empty: everything is. */
    val problem = sent.text("problem")
    /** What it can do that not every device can. */
    val can = sent.texts("can")
    private val seenAt = sent.textOrNull("seen_at")

    /** "This phone", "There now" or "Last seen Mon 28 Dec 2026, 14:10". */
    val presence: String
        get() = when {
            isThis -> "This phone"
            isLive -> "There now"
            else -> Moments.words(seenAt)?.let { "Last seen $it" } ?: "Not seen yet"
        }
}

/** A device that has the code and waits for a yes. */
class Newcomer(sent: JSONObject) {
    val id = sent.text("id")
    val name = sent.text("name")
    val system = sent.text("system")
}

/** An agent's work that waits for a device that can do it. */
class WaitingWork(sent: JSONObject) {
    val id = sent.text("id")
    val title = sent.text("title")
    val detail = "Needs ${sent.text("needs")}" + (Moments.words(sent.text("asked"))?.let { ", asked $it" } ?: "")
}

class DeviceListing(sent: JSONObject) {
    val devices = sent.objects("devices").map(::Device)
    val waiting = sent.objects("waiting").map(::Newcomer)
    val isInviting = sent.textOrNull("inviting_until") != null
    val wasRemoved = sent.optBoolean("was_removed")
    /** Whether one of them needs no battery. */
    val isAlwaysOn = sent.optBoolean("always_on")
    /** What the model's sign-in here needs the others for, as a sentence. */
    val borrowed = sent.text("borrowed")
    /** While this phone is alone: whether Groot knows anything on it yet. */
    val hasData = sent.optBoolean("has_data")
    val work = sent.objects("work").map(::WaitingWork)
    val isAlone get() = devices.size < 2

    /** The devices' ids with one of them moved to the place of another. */
    fun order(id: String, to: String): List<String>? {
        val order = devices.map { it.id }.toMutableList()
        val (from, place) = order.indexOf(id) to order.indexOf(to)
        if (id == to || from < 0 || place < 0) return null
        order.removeAt(from)
        order.add(place, id)
        return order
    }
}

/** What is left to do after removing a device the user no longer has, in words; null when
 * there is nothing. */
fun lostWords(sent: JSONObject): String? {
    val (signInAgain, change) = sent.texts("sign_in_again") to sent.texts("change")
    return listOfNotNull(
        "Signed out everywhere. Sign in again here, once, to: ${signInAgain.joinToString(", ")}.".takeIf { signInAgain.isNotEmpty() },
        "It still knows these. Only you can change them, where you got them: ${change.joinToString(", ")}.".takeIf { change.isNotEmpty() },
    ).joinToString("\n\n").ifEmpty { null }
}

class DevicesModel(private val app: GrootApp) {
    var listing by mutableStateOf<DeviceListing?>(null)
        private set
    /** The code for a new device, while it works. */
    var code by mutableStateOf<String?>(null)
        private set
    /** This phone waits for the user's yes on another device. */
    var joining by mutableStateOf(false)
        private set
    var busy by mutableStateOf(false)
        private set
    var message by mutableStateOf("")
        private set
    var failed by mutableStateOf(false)
        private set
    /** What is left to do about a device that was lost, until the user has read it. */
    var lost by mutableStateOf<String?>(null)
    private var isCancelled = false

    /** Looks again every few seconds for as long as the page is open. */
    suspend fun watch() {
        while (true) {
            if (app.isVisible) reload()
            delay(if (code == null) 4000 else 1000)
        }
    }

    suspend fun reload() {
        val output = Groot.run("devices", "--json")
        val found = output.read { DeviceListing(JSONObject(it)) }
        if (found == null) {
            // While joining or restarting, the last list says more than an error.
            if (listing == null) fail("Couldn't load your devices. ${output.error}")
            return
        }
        // What was said last, such as that this phone had joined, is no longer so.
        if (found.wasRemoved && listing?.wasRemoved == false && !busy) {
            failed = false
            message = ""
        }
        listing = found
        if (!found.isInviting) code = null
    }

    fun retry() {
        failed = false
        app.scope.launch { reload() }
    }

    fun add() = act("Making a code…") {
        val output = Groot.run("devices", "--json", "add")
        val made = output.read { JSONObject(it).textOrNull("code") }
        code = made
        if (made == null) "No code was made. ${output.error}" else null
    }

    fun answer(newcomer: Newcomer, yes: Boolean) =
        act("", if (yes) "${newcomer.name} is one of your devices now." else "${newcomer.name} wasn't let in.") {
            val output = Groot.run("devices", if (yes) "accept" else "refuse", newcomer.id)
            if (output.ok) code = null
            output.error.ifEmpty { null }
        }

    fun remove(device: Device, isLost: Boolean) = act("Removing ${device.name}…", "${device.name} removed.") {
        val command = listOf("devices", "--json", "remove", device.id, "--yes") + if (isLost) listOf("--lost") else emptyList()
        val output = Groot.run(*command.toTypedArray())
        lost = output.read { lostWords(JSONObject(it)) }
        if (output.ok) null else "Not removed. ${output.error}"
    }

    /** Puts one device where another is. The first one that is there becomes master. */
    fun move(device: Device, to: Device) {
        val order = listing?.order(device.id, to.id) ?: return
        act("Saving the order…", "Order saved.") {
            val output = Groot.run("devices", "order", *order.toTypedArray())
            if (output.ok) null else "The order stays. ${output.error}"
        }
    }

    fun cancel(work: WaitingWork) = act("Cancelling…", "${work.title} cancelled.") {
        val output = Groot.run("devices", "cancel", work.id)
        if (output.ok) null else "Not cancelled. ${output.error}"
    }

    fun leave() = act("Leaving…") {
        val output = Groot.run("devices", "leave", "--yes")
        // It names the devices that couldn't be told.
        if (output.ok) message = output.orEmpty.trim().replace('\n', ' ')
        if (output.ok) null else "Nothing changed. ${output.error}"
    }

    /** `bringing` what Groot knows on this phone along, or else taking only what the others
     * have. The user turns to the other device meanwhile, so it goes on with the app away. */
    fun join(code: String, bringing: Boolean) {
        joining = true
        isCancelled = false
        act("Now say yes on your other device…", "This phone is one of your devices now.") {
            val output = Awake.during { Groot.run("devices", "join", if (bringing) "--add" else "--replace", input = code) }
            joining = false
            if (isCancelled) "Not joined." else output.error.ifEmpty { null }
        }
    }

    fun cancelJoin() {
        isCancelled = true
        app.scope.launch { Groot.run("devices", "stop-joining") }
    }

    /** Does one thing at a time. `work` returns what went wrong, if anything did. */
    private fun act(doing: String, done: String = "", work: suspend () -> String?) {
        if (busy) return
        busy = true
        failed = false
        message = doing
        app.scope.launch {
            val problem = work()
            busy = false
            if (problem != null) fail(problem) else if (message == doing) message = done
            reload()
        }
    }

    private fun fail(text: String) {
        failed = true
        message = text
    }
}

@Composable
fun DevicesPane(model: DevicesModel) {
    var removing by remember { mutableStateOf<Device?>(null) }
    var isLeaving by remember { mutableStateOf(false) }
    /** The code, while the user says what becomes of what is on this phone. */
    var joining by remember { mutableStateOf<String?>(null) }
    var isScanning by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { model.watch() }

    val listing = model.listing
    if (listing == null) {
        if (model.failed) NoAnswer(model::retry) else Working()
        return
    }
    for (newcomer in listing.waiting) NewcomerCard(newcomer, model)
    model.code?.let { if (listing.waiting.isEmpty()) Invitation(it) }
    DeviceList(listing, model, { removing = it }) { isLeaving = true }
    if (listing.work.isNotEmpty()) WorkList(listing.work, model)
    val join = { code: String -> if (listing.hasData) joining = code else model.join(code, bringing = true) }
    if (listing.isAlone && model.code == null) JoinCard(listing, model, { isScanning = true }, join)
    if (isScanning) CodeScanner({ isScanning = false; join(it) }) { isScanning = false }

    removing?.let { device ->
        GrootAlert(
            "Remove ${device.name}?",
            "Your other devices stop talking to it at once. Nothing on it is deleted: it goes on by itself, and may ask you " +
                "to sign in to ChatGPT again. If it’s lost, the sign-ins it has end, and you sign in again once. What Groot " +
                "knows stays on it, how your voice sounds included, as safe as that device’s own lock.",
            { removing = null },
        ) {
            GrootButton("I Still Have It") { removing = null; model.remove(device, isLost = false) }
            GrootButton("It’s Lost", ButtonKind.DESTRUCTIVE) { removing = null; model.remove(device, isLost = true) }
            GrootButton("Cancel") { removing = null }
        }
    }
    model.lost?.let { words ->
        GrootAlert("One thing left to do", words, { model.lost = null }) {
            GrootButton("OK", ButtonKind.PRIMARY) { model.lost = null }
        }
    }
    joining?.let { code ->
        GrootAlert(
            "Groot already knows things on this phone",
            "Your memory, to-dos and workspaces can join those on your other devices, or make way for them. A copy of what is " +
                "here now is kept either way, and Settings → Privacy brings it back.",
            { joining = null },
        ) {
            GrootButton("Bring Them Along", ButtonKind.PRIMARY) { joining = null; model.join(code, bringing = true) }
            GrootButton("Use What the Others Have") { joining = null; model.join(code, bringing = false) }
            GrootButton("Cancel") { joining = null }
        }
    }
    if (isLeaving) GrootAlert(
        "Leave your other devices?", "Groot on this phone goes on by itself. It needs a new code to come back.", { isLeaving = false },
    ) {
        Buttons {
            GrootButton("Cancel") { isLeaving = false }
            GrootButton("Leave", ButtonKind.DESTRUCTIVE) { isLeaving = false; model.leave() }
        }
    }
}

@Composable
private fun DeviceList(listing: DeviceListing, model: DevicesModel, remove: (Device) -> Unit, leave: () -> Unit) =
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Row(Modifier.weight(1f)) { CardTitle("Your devices") }
            if (model.code == null) GrootButton("Add a Device", enabled = !model.busy, onClick = model::add)
        }
        Card { Rows(listing.devices) { device -> DeviceRow(device, listing, model, remove, leave) } }
        if (!listing.isAlone) Detail(
            "The first one that is there is the master for the time being: it does what must happen once, such as reminders " +
                "and briefings. Move them into the order you want." +
                if (listing.isAlwaysOn) "" else " None of them is always on, so reminders wait while all of them sleep.",
            Modifier.padding(horizontal = 4.dp))
        if (listing.borrowed.isNotEmpty()) Detail(listing.borrowed, Modifier.padding(horizontal = 4.dp), Palette.current.problem)
    }

@Composable
private fun DeviceRow(
    device: Device, listing: DeviceListing, model: DevicesModel, remove: (Device) -> Unit, leave: () -> Unit,
) = Row(
    Modifier.fillMaxWidth().padding(start = 14.dp, end = 6.dp, top = 9.dp, bottom = 9.dp), Arrangement.spacedBy(12.dp),
    Alignment.CenterVertically,
) {
    val palette = Palette.current
    Symbol(if (device.isLive) Icons.dot else Icons.dashed, if (device.isLive) palette.accent else palette.secondary, 14.dp)
    Column(Modifier.weight(1f), Arrangement.spacedBy(3.dp)) {
        TitleAndTags(device.name, listOfNotNull("Master for now".takeIf { device.isMaster && !listing.isAlone }))
        Detail((listOf(device.system, device.presence) + device.can).joinToString("  ·  "))
        if (device.problem.isNotEmpty()) Detail(device.problem, color = palette.problem)
    }
    if (listing.isAlone) return@Row
    // What the Mac has as buttons, and as dragging a row.
    val place = listing.devices.indexOf(device)
    val moves = listOfNotNull(
        listing.devices.getOrNull(place - 1)?.let { MenuItem("Move Up") { model.move(device, it) } },
        listing.devices.getOrNull(place + 1)?.let { MenuItem("Move Down") { model.move(device, it) } },
    )
    val end = if (device.isThis) MenuItem("Leave…", action = leave) else MenuItem("Remove…") { remove(device) }
    GrootMenu(moves + end) { open -> IconButton(Icons.more, "What to do with ${device.name}", enabled = !model.busy, onClick = open) }
}

/** What an agent is to do, once a device that can is there. */
@Composable
private fun WorkList(waiting: List<WaitingWork>, model: DevicesModel) = Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
    CardTitle("Waiting for a device")
    Card {
        Rows(waiting) { work ->
            CardRow(work.title, work.detail) {
                GrootButton("Cancel", enabled = !model.busy, label = "Cancel ${work.title}") { model.cancel(work) }
            }
        }
    }
}

@Composable
private fun NewcomerCard(newcomer: Newcomer, model: DevicesModel) = Card {
    Column(Modifier.padding(14.dp), Arrangement.spacedBy(3.dp)) {
        Text("Let ${newcomer.name} in?", style = Typeface.body)
        Detail("${newcomer.system}. It becomes one of your devices.")
        Buttons {
            GrootButton("Don't", enabled = !model.busy) { model.answer(newcomer, yes = false) }
            GrootButton("Let In", ButtonKind.PRIMARY, enabled = !model.busy) { model.answer(newcomer, yes = true) }
        }
    }
}

@Composable
private fun Invitation(code: String) = Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
    val context = LocalContext.current
    CardTitle("Add a device")
    Card {
        Column(Modifier.padding(14.dp), Arrangement.spacedBy(10.dp)) {
            Text(
                inline("On the new device, scan this in Settings → Devices, or paste the code there. In a terminal, run `groot devices join`. It works once, for 10 minutes."),
                color = Palette.current.secondary, style = Typeface.detail)
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                Text(code, Modifier.weight(1f), style = Typeface.code, maxLines = 3, overflow = TextOverflow.MiddleEllipsis)
                GrootButton("Copy") { copySecret(context, code) }
            }
            CodePicture(code)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                Working(15.dp)
                Detail("Waiting for the new device…")
            }
        }
    }
}

/** The clipboard's preview doesn't show it. */
private fun copySecret(context: Context, text: String) {
    val clip = ClipData.newPlainText("Code", text)
    clip.description.extras = PersistableBundle().apply { putBoolean(ClipDescription.EXTRA_IS_SENSITIVE, true) }
    context.getSystemService(ClipboardManager::class.java).setPrimaryClip(clip)
}

@Composable
private fun JoinCard(listing: DeviceListing, model: DevicesModel, scan: () -> Unit, join: (String) -> Unit) =
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        var typed by remember { mutableStateOf("") }
        CardTitle("Join your other devices")
        Card {
            Column(Modifier.padding(14.dp), Arrangement.spacedBy(10.dp)) {
                Detail(
                    if (listing.wasRemoved)
                        "This phone was removed from your other devices, and still has all it had. Add a Device on one of them shows a new code for it."
                    else "Is Groot on another machine of yours? Choose Add a Device there, and scan or paste its code here.")
                GrootField(typed, { typed = it }, Modifier.fillMaxWidth(), "groot-…", "The code", !model.joining, isCode = true)
                Buttons {
                    if (model.joining) GrootButton("Cancel", onClick = model::cancelJoin)
                    else {
                        if (hasCamera(LocalContext.current)) GrootButton("Scan…", enabled = !model.busy, onClick = scan)
                        GrootButton("Join", enabled = !model.busy && typed.isNotBlank()) {
                            join(typed.trim())
                            typed = ""
                        }
                    }
                }
            }
        }
    }
