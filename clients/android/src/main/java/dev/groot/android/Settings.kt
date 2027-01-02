// The settings, after the Mac's Settings.swift: one page per group, its settings as rows on
// one card. A switch or a menu applies at once; a field applies on Done or its check button.
// The Mac's sidebar is the first screen here, and a control too wide to end a row on a phone
// sits under what it is for.
package dev.groot.android

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.provider.Settings as PhoneSettings
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

private val PAGE_WIDTH = 640.dp

@Composable
fun SettingsView(model: SettingsModel, openBoard: (BoardPlace) -> Unit) {
    BackHandler(onBack = model::back)
    val catalog = model.catalog
    val page = model.page
    val shown = Section.known.firstOrNull { it.title == page }
        ?: page?.let { name -> catalog?.let(Section::all)?.firstOrNull { it.title == name } }
    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
        Row(
            Modifier.widthIn(max = PAGE_WIDTH).fillMaxWidth().heightIn(min = 54.dp).padding(start = 6.dp, end = 14.dp),
            Arrangement.spacedBy(6.dp), Alignment.CenterVertically,
        ) {
            IconButton(Icons.back, "Back", onClick = model::back)
            if (shown == null) {
                SeedlingView(remember { SeedlingModel() }, 26.dp)
                Text("Settings", Modifier.weight(1f).semantics { heading() }, style = Typeface.title)
            } else {
                Text("Settings", Modifier.weight(1f), Palette.current.secondary, style = Typeface.button)
                if (page == Section.SERVERS) AddServerMenu(model.servers, isShared = catalog?.isShared == true)
            }
        }
        // Each page scrolls from its own top.
        key(page) {
            Column(
                Modifier.weight(1f).verticalScroll(rememberScrollState()).widthIn(max = PAGE_WIDTH).fillMaxWidth()
                    .padding(start = 14.dp, end = 14.dp, bottom = 24.dp),
                Arrangement.spacedBy(18.dp),
            ) {
                when {
                    catalog == null && model.failed -> {
                        ProblemLine(model.message)
                        Buttons { GrootButton("Reload", onClick = model::retry) }
                    }
                    catalog == null -> Working()
                    shown != null -> Page(shown, model, catalog, openBoard)
                    else -> {
                        GrootField(
                            model.query, { model.query = it }, Modifier.fillMaxWidth(), "Search", "Search settings",
                            trailing = if (model.query.isEmpty()) null else ({
                                IconButton(Icons.close, "Clear the search", size = 24.dp) { model.query = "" }
                            }))
                        val words = Search.words(model.query)
                        if (words.isEmpty()) Pages(catalog) { model.page = it.title } else Results(words, model, catalog)
                    }
                }
            }
        }
        if (catalog != null && (shown != null || model.busy || model.message.isNotEmpty())) StatusBar(model, page)
    }
}

/** The Mac's sidebar. */
@Composable
private fun Pages(catalog: Catalog, open: (Section) -> Unit) = Card {
    Rows(Section.all(catalog)) { section ->
        CardRow(section.title, icon = section.icon, onClick = { open(section) }) { Symbol(Icons.forward, size = 12.dp) }
    }
}

@Composable
private fun Page(section: Section, model: SettingsModel, catalog: Catalog, openBoard: (BoardPlace) -> Unit) {
    PageHeader(section)
    when (section.title) {
        Section.SERVERS -> ServersPane(model.servers, catalog.isShared)
        Section.DEVICES -> {
            DevicesPane(model.devices)
            SettingCards(section, model, catalog)
        }
        Section.APPROVALS -> {
            SettingCards(section, model, catalog)
            ApprovalsPane(model.approvals)
        }
        Section.PRIVACY -> {
            SettingCards(section, model, catalog)
            PrivacyPane(model.privacy, openBoard)
        }
        Section.NOTIFICATIONS -> {
            BannersOff()
            SettingCards(section, model, catalog)
            ChannelTests(model, catalog)
            QuietHours(catalog)
        }
        Section.CHAT_APPS -> {
            SettingCards(section, model, catalog)
            ChannelTests(model, catalog, chatAppsOnly = true)
        }
        else -> {
            SettingCards(section, model, catalog)
            if (section.title == "Model" && "chatgpt" in catalog.providers) Card {
                Column(Modifier.padding(14.dp), Arrangement.spacedBy(6.dp)) {
                    SignInRow(
                        "ChatGPT", catalog.isSignedInToChatGPT, model.signIn.isWaiting, model::signInWithChatGPT,
                        model::cancelSignIn, model::signOutOfChatGPT, catalog.chatGPTBorrowed)
                    if (catalog.chatGPTBorrowed.isEmpty()) Detail("This sign-in stays on this phone. Your other devices keep their own.")
                }
            }
        }
    }
}

/** The group's symbol on a green tile, its name and what it holds. */
@Composable
private fun PageHeader(section: Section) = Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
    Box(Modifier.size(38.dp).clip(RoundedCornerShape(10.dp)).background(Palette.current.accent), Alignment.Center) {
        Symbol(section.icon, Palette.current.onAccent, 21.dp)
    }
    Column(verticalArrangement = Arrangement.spacedBy(1.dp)) {
        Text(section.title, Modifier.semantics { heading() }, style = Typeface.field)
        if (section.about.isNotEmpty()) Detail(section.about)
    }
}

/** The settings of a page, the ones kept on this phone first. */
@Composable
private fun SettingCards(section: Section, model: SettingsModel, catalog: Catalog) {
    val local = LocalSetting.entries.filter { it.page == section.title }
    val parts = catalog.parts(section.title)
    if (parts.isEmpty() && local.isEmpty()) return
    if (parts.size < 2) return SettingCard(local, parts.flatMap { it.second }, model, catalog)
    Column(verticalArrangement = Arrangement.spacedBy(14.dp)) {
        for ((name, entries) in parts) Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            CardTitle(name)
            SettingCard(emptyList(), entries, model, catalog)
        }
    }
}

@Composable
private fun SettingCard(local: List<LocalSetting>, entries: List<Setting>, model: SettingsModel, catalog: Catalog) = Card {
    Rows(local) { it.Row() }
    if (local.isNotEmpty() && entries.isNotEmpty()) Hairline(14.dp)
    Rows(entries) { entry -> key(entry.name, model.revision) { SettingRow(entry, model, catalog.isShared) } }
}

/** Every setting, and every page, that has all the words searched for. */
@Composable
private fun Results(words: List<String>, model: SettingsModel, catalog: Catalog) {
    val found = catalog.settings.filter { it.isVisible(catalog) && it.matches(words) }.groupBy { it.group }
    val local = LocalSetting.entries.filter { it.matches(words) }.groupBy { it.page }
    val sections = Section.all(catalog).filter {
        it.title in found || it.title in local || Search.matches(words, listOf(it.title, it.about))
    }
    if (sections.isEmpty()) Text("No setting matches “${model.query}”.", color = Palette.current.secondary, style = Typeface.body)
    for (section in sections) Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        TextButton(section.title) {
            model.query = ""
            model.page = section.title
        }
        val here = local[section.title].orEmpty()
        val entries = found[section.title].orEmpty()
        if (here.isEmpty() && entries.isEmpty()) Detail(section.about, Modifier.padding(horizontal = 8.dp))
        else SettingCard(here, entries, model, catalog)
    }
}

/** A name, what it is for, and its control at the end or under it. */
@Composable
private fun LabelledRow(
    title: String, help: String, tags: List<String> = emptyList(), hint: String = "", note: String = "",
    end: (@Composable () -> Unit)? = null, under: (@Composable ColumnScope.() -> Unit)? = null, modifier: Modifier = Modifier,
) = Column(modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 11.dp), Arrangement.spacedBy(9.dp)) {
    Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f), Arrangement.spacedBy(3.dp)) {
            TitleAndTags(title, tags)
            if (help.isNotEmpty()) Detail(help)
            if (hint.isNotEmpty()) Text(hint, color = Palette.current.secondary, style = Typeface.key)
            if (note.isNotEmpty()) Tag(note)
        }
        end?.invoke()
    }
    under?.invoke(this)
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun TitleAndTags(title: String, tags: List<String>, style: TextStyle = Typeface.body) = FlowRow(
    horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(3.dp),
    itemVerticalAlignment = Alignment.CenterVertically,
) {
    Text(title, style = style)
    for (tag in tags) Tag(tag)
}

@Composable
private fun SettingRow(entry: Setting, model: SettingsModel, isShared: Boolean) {
    val scope = rememberCoroutineScope()
    var draft by remember { mutableStateOf(entry.initial) }
    val isEnabled = !entry.fromEnvironment
    /** A switch or a menu applies at once, and goes back if it is refused. */
    fun choose(value: String) {
        if (model.busy) return
        draft = value
        scope.launch { if (!model.save(entry, value)) draft = entry.initial }
    }
    /** A field keeps what was typed when it is refused, to be corrected. */
    fun commit() {
        if (draft != entry.initial && !model.busy) scope.launch { model.save(entry, draft) }
    }
    fun save(value: String?, here: Boolean = false) {
        if (!model.busy) scope.launch { model.save(entry, value, here) }
    }

    /** An edit waiting to be saved, or else a way back to the default. */
    val trailing: (@Composable () -> Unit)? = when {
        entry.isTyped && draft != entry.initial -> ({ IconButton(Icons.check, "Save", filled = true, onClick = ::commit) })
        entry.isChanged && isEnabled -> ({
            val usual = if (entry.kind == "secret") "" else entry.usual.orEmpty()
            val help = if (entry.isOnlyHere) "Same as on your other devices" else if (usual.isEmpty()) "Clear the saved value" else "Restore $usual"
            IconButton(Icons.undo, help) { save(null) }
        })
        else -> null
    }
    // A secret isn't known here, so it can't be copied.
    val canDiffer = isShared && entry.isEverywhere && isEnabled && entry.kind != "secret"
    val menu = when {
        !canDiffer -> emptyList()
        entry.isOnlyHere -> listOf(MenuItem("Same as on Your Other Devices") { save(null) })
        else -> listOf(MenuItem("Only on This Device") { save(entry.value, here = true) })
    }
    GrootMenu(menu) { open ->
        LabelledRow(
            entry.title, entry.help,
            listOfNotNull("Set in the environment".takeIf { entry.fromEnvironment }, "Only on this device".takeIf { entry.isOnlyHere }),
            entry.hint, entry.note,
            end = when (entry.kind) {
                "bool" -> ({
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        trailing?.invoke()
                        GrootSwitch(draft == "true", entry.title, isEnabled) { choose(it.toString()) }
                    }
                })
                "int", "float" -> ({
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        trailing?.invoke()
                        GrootField(
                            draft, { draft = it }, Modifier.width(86.dp), entry.usual.orEmpty(), entry.title, isEnabled,
                            isNumber = true, align = TextAlign.End, onDone = ::commit)
                    }
                })
                else -> null
            },
            under = when (entry.kind) {
                "bool", "int", "float" -> null
                "multiselect" -> ({
                    val chosen = draft.split(",").map(String::trim).toSet()
                    for (choice in entry.choices) GrootCheckbox(choice in chosen, entry.label(choice), isEnabled) { isOn ->
                        val now = entry.choices.filter { if (it == choice) isOn else it in chosen }
                        choose(now.joinToString(",").ifEmpty { entry.usual.orEmpty() })
                    }
                })
                "list" -> ({
                    OrderedList(entry, model.suggestions(entry), isEnabled) { choose(it.joinToString(", ")) }
                    trailing?.invoke()
                })
                "choice" -> ({
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Picker(entry.choices.map { it to entry.label(it) }, draft, entry.title, isEnabled, ::choose)
                        trailing?.invoke()
                    }
                })
                else -> ({
                    val offered = model.suggestions(entry)
                    Row(horizontalArrangement = Arrangement.spacedBy(2.dp), verticalAlignment = Alignment.CenterVertically) {
                        GrootField(
                            draft, { draft = it }, Modifier.weight(1f),
                            if (entry.kind == "secret" && entry.value == "true") "Saved · type to replace" else "Not set",
                            entry.title, isEnabled, isSecret = entry.kind == "secret", onDone = ::commit,
                            trailing = if (offered.isEmpty() || !isEnabled) null else ({
                                GrootMenu(offered.map { MenuItem(it, checked = it == entry.value) { choose(it) } }) { open ->
                                    IconButton(Icons.choose, "Choose one, or type your own", size = 26.dp, onClick = open)
                                }
                            }))
                        trailing?.invoke()
                    }
                })
            },
            modifier = if (menu.isEmpty()) Modifier else Modifier.combinedClickable(
                remember { MutableInteractionSource() }, null, onLongClickLabel = menu[0].title, onLongClick = open, onClick = {}),
        )
    }
}

/** Several values whose order counts, such as the backup models: the first is tried first. */
@Composable
private fun OrderedList(entry: Setting, offered: List<String>, isEnabled: Boolean, change: (List<String>) -> Unit) {
    val items = entry.items
    for ((place, item) in items.withIndex()) Row(verticalAlignment = Alignment.CenterVertically) {
        Text(entry.label(item), Modifier.weight(1f), style = Typeface.body)
        if (place > 0) IconButton(Icons.up, "Move ${entry.label(item)} up", enabled = isEnabled) {
            change(items.toMutableList().apply { add(place - 1, removeAt(place)) })
        }
        IconButton(Icons.close, "Remove ${entry.label(item)}", enabled = isEnabled) { change(items - item) }
    }
    val others = offered - items.toSet()
    if (others.isNotEmpty()) GrootMenu(others.map { MenuItem(entry.label(it)) { change(items + it) } }) { open ->
        GrootButton("Add", enabled = isEnabled, icon = Icons.plus, onClick = open)
    }
}

/** The settings kept on this phone: they apply at once, with no restart. */
private enum class LocalSetting(val page: String, private val found: String) {
    APPEARANCE(Section.GENERAL, "appearance light dark theme look general"),
    TEXT_SIZE(Section.GENERAL, "text size large larger font bigger accessibility general"),
    STAY_CONNECTED(Section.DEVICES, "stay connected background running sync battery devices"),
    SPEECH(Section.VOICE, "speak responses spoken answers aloud voice output mute silent quiet speaking"),
    ASSISTANT(Section.VOICE, "assistant button power hold corner swipe voice default app");

    fun matches(words: List<String>) = Search.matches(words, listOf(found))

    @Composable
    fun Row() {
        val context = LocalContext.current
        when (this) {
            APPEARANCE -> LabelledRow(
                "Appearance", "How Groot looks. Kept on this phone.",
                under = { Segments(Appearance.entries.map { it to it.title }, Choices.appearance) { Choices.choose(it) } })
            TEXT_SIZE -> LabelledRow(
                "Text size", "How large the text is in Groot, on top of the phone's own font size. Kept on this phone.",
                under = { Segments(TextSize.entries.map { it to it.title }, Choices.textSize) { Choices.choose(it) } })
            STAY_CONNECTED -> LabelledRow(
                "Stay connected",
                "Groot goes on while the app is away: it shares changes with your other devices at once and tells you what " +
                    "they have to say. Uses more battery, and Android shows a notification for it. Kept on this phone.",
                end = { GrootSwitch(Choices.staysConnected, "Stay connected") { Awake.stayConnected(it) } })
            SPEECH -> LabelledRow(
                "Speak responses",
                "Off, Groot shows its answers in larger text and says nothing. It still listens. " +
                    "Reminders have their own settings. Kept on this phone.",
                end = { GrootSwitch(Choices.spokenResponses, "Speak responses") { Choices.speakResponses(it) } })
            ASSISTANT -> LabelledRow(
                "Ask from anywhere",
                "Choose Groot as the phone's digital assistant, and the assistant button or gesture opens it, listening. " +
                    "There is a tile for the quick settings and a widget for the home screen too.",
                under = { GrootButton("Choose the Assistant") { context.openPhoneSettings(Intent(PhoneSettings.ACTION_VOICE_INPUT_SETTINGS)) } })
        }
    }
}

/** Not every phone has each of these pages. All have the first one. */
private fun Context.openPhoneSettings(page: Intent) = try {
    startActivity(page)
} catch (_: ActivityNotFoundException) {
    startActivity(Intent(PhoneSettings.ACTION_SETTINGS))
}

/** Android shows none of Groot's notifications until the user lets it. */
@Composable
private fun BannersOff() {
    val context = LocalContext.current
    if (Notices.areAllowed) return
    Card {
        LabelledRow(
            "Notifications are off", "Android shows nothing from Groot until you allow it, reminders included.",
            under = {
                GrootButton("Open the Phone's Settings", ButtonKind.PRIMARY) {
                    context.openPhoneSettings(
                        Intent(PhoneSettings.ACTION_APP_NOTIFICATION_SETTINGS)
                            .putExtra(PhoneSettings.EXTRA_APP_PACKAGE, context.packageName))
                }
            })
    }
}

/** A chat app Groot can be talked to in: its name for the test, and the setting that
 * connects it. */
private class ChatApp(val channel: String, val title: String, val setting: String) {
    companion object {
        val all = listOf(ChatApp("discord", "Discord", "discord_bot_token"))
    }
}

/** A test for each place notifications go to, with how its last one went. */
@Composable
private fun ChannelTests(model: SettingsModel, catalog: Catalog, chatAppsOnly: Boolean = false) {
    val banners = catalog["notify_channel"]
    val on = banners?.value.orEmpty().split(",").map(String::trim)
    val selected = (if (chatAppsOnly) emptyList() else banners?.choices.orEmpty().filter { it in on }.map { it to banners!!.label(it) }) +
        ChatApp.all.filter { catalog[it.setting]?.value == "true" }.map { it.channel to it.title }
    if (selected.isEmpty()) return
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        CardTitle(if (chatAppsOnly) "Test the connection" else "Test each channel")
        Card {
            Rows(selected) { (channel, title) ->
                val result = model.channelTests[channel]
                val palette = Palette.current
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 9.dp), Arrangement.spacedBy(12.dp),
                    Alignment.CenterVertically,
                ) {
                    when (result?.ok) {
                        null -> Symbol(Icons.dashed)
                        true -> Symbol(Icons.done, palette.accent)
                        false -> Symbol(Icons.problem, palette.problem)
                    }
                    Column(Modifier.weight(1f), Arrangement.spacedBy(3.dp)) {
                        Text(title, style = Typeface.body)
                        // What to do about it can hold an address to open.
                        Selectable(
                            result?.message ?: "Not tested since these settings opened.", Typeface.detail,
                            color = if (result?.ok == false) palette.problem else palette.secondary)
                    }
                    GrootButton("Test", enabled = !model.busy, label = "Test $title") { model.testNotifications(channel) }
                }
            }
        }
        if (!chatAppsOnly && selected.size > 1) Buttons { GrootButton("Test All", enabled = !model.busy) { model.testNotifications() } }
    }
}

/** What still arrives during quiet hours, and what waits. */
@Composable
private fun QuietHours(catalog: Catalog) = Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
    CardTitle("During quiet hours")
    Card {
        Text(catalog.quietSummary, Modifier.padding(horizontal = 14.dp, vertical = 11.dp), style = Typeface.body)
        for (notice in catalog.quietNotices) {
            Hairline(14.dp)
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 9.dp), Arrangement.spacedBy(12.dp),
                Alignment.CenterVertically,
            ) {
                val icon = when (notice.fate) {
                    "arrives" -> Icons.rings
                    "held" -> Icons.moon
                    "outside" -> Icons.sun
                    "off" -> Icons.silent
                    else -> Icons.bell
                }
                Symbol(icon, if (notice.fate == "arrives") Palette.current.accent else Palette.current.secondary)
                Text(notice.name, Modifier.weight(1f), style = Typeface.body)
                Detail(notice.detail, Modifier.weight(1f), align = TextAlign.End)
            }
        }
    }
}

/** Whether an account is signed in to, and the button to do it. */
@Composable
fun SignInRow(
    account: String, isSignedIn: Boolean, isWaiting: Boolean, signIn: () -> Unit, cancel: () -> Unit, signOut: (() -> Unit)? = null,
    /** Why it may stop working here, when other devices renew it: a sign-in of its own is offered. */
    borrowed: String = "",
) = Column {
    val palette = Palette.current
    val isOwn = isSignedIn && borrowed.isEmpty()
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(if (isSignedIn) palette.accent else palette.problem))
        Detail(
            if (isOwn) "Signed in to $account" else if (isSignedIn) "Signed in to $account by your other devices" else "Not signed in",
            color = if (isSignedIn) palette.secondary else palette.problem)
    }
    if (isSignedIn && !isOwn) Detail(borrowed)
    Buttons {
        if (isWaiting) GrootButton("Cancel Sign-In", onClick = cancel)
        else {
            if (isOwn && signOut != null) GrootButton("Sign Out", onClick = signOut)
            GrootButton(
                if (isOwn) "Sign In Again" else "Sign in with $account",
                if (isOwn) ButtonKind.SECONDARY else ButtonKind.PRIMARY, onClick = signIn)
        }
    }
}

/** The line along the bottom, for whatever the page shown has to say. */
@Composable
private fun StatusBar(model: SettingsModel, page: String?) {
    val (devices, privacy, servers) = Triple(model.devices, model.privacy, model.servers)
    val approvals = model.approvals
    Hairline()
    Box(Modifier.widthIn(max = PAGE_WIDTH).heightIn(min = 42.dp).padding(horizontal = 18.dp, vertical = 8.dp), Alignment.Center) {
        when {
            page == Section.SERVERS && (servers.message.isNotEmpty() || servers.testing != null) ->
                StatusLine(servers.busy || servers.testing != null, servers.failed, servers.message)
            page == Section.APPROVALS && approvals.message.isNotEmpty() && !model.busy ->
                StatusLine(approvals.busy, approvals.failed, approvals.message)
            page == Section.PRIVACY && privacy.message.isNotEmpty() && !model.busy ->
                StatusLine(privacy.busy, privacy.failed, privacy.message)
            page == Section.DEVICES && devices.message.isNotEmpty() && !model.busy ->
                StatusLine(devices.busy, devices.failed, devices.message)
            page == Section.SERVERS || model.message.isEmpty() ->
                Detail("A change restarts Groot's service.", Modifier.fillMaxWidth())
            else -> StatusLine(model.busy, model.failed, model.message)
        }
    }
}
