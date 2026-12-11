// Groot's hold-to-talk helper: a menu bar app with no window.
//
// Hold ⌥/, speak, let go. Apple's on-device recognizer turns the speech into
// text on this Mac, then the question goes to Groot exactly like a typed one
// (`groot ask --client voice --speak`), and the answer is spoken with `say`.
// Hold ⌥⇧/ instead to send the front window along (its text and a
// screenshot). ⌥⇧Space opens a box for a typed question, ⌥⇧T the to-do list,
// ⌥⇧B shows or hides the buddy, and Esc stops an answer. When Groot answers with
// text to fill, it is typed into the field you had focused, never submitted.
// The menu lists writes waiting for confirmation, shown in full before they run.
//
// It holds no logic of Groot's: every action is a `groot` command run from the
// repo's own virtualenv. At launch it starts the Groot service (and OCP, when
// Groot uses it) unless they already run, restarts them if they exit, and stops
// what it started when you quit it. Built by build.sh; nothing leaves this Mac
// but what `groot ask` itself sends to the model.

import AVFoundation
import AppKit
import ServiceManagement

@MainActor
final class App: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private var hotkeys: Hotkeys?
    private var locale = Locale(identifier: "en-IN")
    private var tmpDir: URL?
    private var listening: Listening?
    private var starting: Task<Void, Never>?
    private var holding: Hotkeys.Key?
    private var pressedAt = Date.distantPast
    /// Captured at the press of ⌥⇧/, while the user speaks.
    private var screenCapture: Task<URL?, Never>?
    /// The field focused at the press: where a fill goes.
    private var focus: FocusTarget?
    private var answering: Process?
    /// Bumped by every question, so a stopped one can't touch the newer one's state.
    private var currentAsk = 0
    private var stopped = false
    private var status = BuddyState.idle
    private var proposals: [Proposal] = []
    private var services: [Supervised] = []
    private var buddy: Buddy?
    private let todoPanel = TodoPanel()
    private static let shortestHold: TimeInterval = 0.3

    func applicationDidFinishLaunching(_ notification: Notification) {
        buddy = Buddy()
        setStatus(.idle)
        statusItem.menu = NSMenu()
        statusItem.menu?.delegate = self
        hotkeys = Hotkeys(
            // Carbon delivers hotkey events on the main thread.
            onPress: { [weak self] key in MainActor.assumeIsolated { self?.pressed(key) } },
            onRelease: { [weak self] key in MainActor.assumeIsolated { self?.released(key) } })
        AVCaptureDevice.requestAccess(for: .audio) { _ in }
        Task {
            let output = await Groot.run(["client-settings"])
            guard output.status == 0, let data = output.stdout.data(using: .utf8),
                let settings = try? JSONDecoder().decode(ClientSettings.self, from: data)
            else {
                fail("Groot could not read its settings. \(output.error)")
                return
            }
            locale = Locale(identifier: settings.voiceLocale)
            tmpDir = URL(fileURLWithPath: settings.tmpDir)
            await startServices(settings)
            await refreshProposals()
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        services.forEach { $0.stop() }
    }

    /// OCP first (when Groot reaches the model through it), then the service.
    private func startServices(_ settings: ClientSettings) async {
        let ocpServer = Groot.repo + "/.ocp/src/server.mjs"
        if let url = settings.ocpHealthUrl.flatMap(URL.init(string:)),
            FileManager.default.fileExists(atPath: ocpServer)
        {
            services.append(
                Supervised(
                    name: "Claude (OCP)", health: url,
                    command: ["/bin/bash", Groot.repo + "/deploy/ocp/start.sh"],
                    log: URL(fileURLWithPath: Groot.repo + "/.ocp/ocp.log")))
        }
        if settings.startService, let url = URL(string: settings.serviceHealthUrl) {
            services.append(
                Supervised(
                    name: "Groot service", health: url,
                    command: [Groot.repo + "/.venv/bin/groot", "serve"],
                    log: URL(fileURLWithPath: settings.logDir + "/serve.log")))
        }
        for service in services {
            await service.ensureRunning()
        }
    }

    // MARK: Hotkeys

    private func pressed(_ key: Hotkeys.Key) {
        switch key {
        case .talk, .talkScreen: startListening(key)
        case .type: askTyped()
        case .todos: todoPanel.toggle()
        case .buddy: buddy?.toggle()
        case .escape: stopAnswer()
        }
    }

    private func startListening(_ key: Hotkeys.Key) {
        guard listening == nil, starting == nil else { return }
        stopAnswer()  // a new question stops the last answer mid-sentence
        holding = key
        focus = FocusTarget.current()
        screenCapture = nil
        if key == .talkScreen, let pid = ScreenGrab.frontApp(), let tmpDir {
            screenCapture = Task { await ScreenGrab.capture(pid: pid, into: tmpDir) }
        }
        pressedAt = Date()
        chime("Tink")
        setStatus(.listening)
        starting = Task {
            do {
                listening = try await Listening.start(locale: locale) { [weak self] level in
                    MainActor.assumeIsolated { self?.buddy?.setLevel(level) }
                }
            } catch {
                fail("Groot cannot listen: \(error)")
            }
            starting = nil
        }
    }

    private func released(_ key: Hotkeys.Key) {
        guard key == holding else { return }
        holding = nil
        let withScreen = key == .talkScreen
        let capture = screenCapture
        screenCapture = nil
        Task {
            await starting?.value
            guard let listening else {
                Self.discard(await capture?.value)
                return
            }
            self.listening = nil
            if Date().timeIntervalSince(pressedAt) < Self.shortestHold {
                await listening.cancel()
                Self.discard(await capture?.value)
                setStatus(.idle)
                return
            }
            chime("Pop")
            setStatus(.thinking)
            do {
                let question = try await listening.finish()
                let screen = await capture?.value
                if question.isEmpty {
                    Self.discard(screen)
                    setStatus(.idle)
                    say("I didn't catch that.")
                    return
                }
                if withScreen && screen == nil {
                    fail("Groot couldn't see your screen. Grant Accessibility or Screen Recording from its menu.")
                    return
                }
                await ask(question, client: "voice", speak: true, screen: screen, target: focus)
            } catch {
                Self.discard(await capture?.value)
                fail("Groot did not understand: \(error)")
            }
        }
    }

    /// Esc, or a new question: stop speaking, stop waiting, skip any fill.
    private func stopAnswer() {
        guard let answering else { return }
        stopped = true
        answering.interrupt()
        hotkeys?.setEscape(false)
        setStatus(.stopped)
    }

    // MARK: Asking

    private func ask(_ question: String, client: String, speak: Bool, screen: URL?, target: FocusTarget?) async {
        currentAsk += 1
        let ask = currentAsk
        stopped = false
        setStatus(.thinking)
        var args = ["ask", "--client", client, "--json"]
        if speak { args.append("--speak") }
        if target != nil { args.append("--fill") }
        if let screen { args += ["--screen", screen.path] }
        hotkeys?.setEscape(true)
        var reply: Reply?
        var filling: Task<String, Never>?
        let output = await Groot.run(
            args + ["--", question], started: { [weak self] process in self?.answering = process }
        ) { [weak self] line in
            MainActor.assumeIsolated {
                guard let self, !self.stopped, ask == self.currentAsk else { return }
                reply = try? JSONDecoder().decode(Reply.self, from: Data(line.utf8))
                if speak { self.setStatus(.speaking) }
                if let text = reply?.fill, let target {
                    filling = Task { await Filler.perform(text, into: target) }
                }
            }
        }
        Self.discard(screen)  // `groot ask` deletes it; this covers a run that never started
        let filled = await filling?.value
        guard ask == currentAsk else { return }
        answering = nil
        hotkeys?.setEscape(false)
        if stopped {
            await refreshProposals()
            return
        }
        if output.status == 0, let reply {
            setStatus(.idle)
            let note = filled.flatMap { $0 == "Filled." ? nil : $0 }
            if speak {
                if let note { say(note) }
            } else {
                show(title: question, text: Self.text(of: reply, note: note))
            }
        } else if output.status != SIGINT && output.status != 130 {
            fail("Groot could not answer. \(output.error)")
        } else {
            setStatus(.idle)
        }
        await refreshProposals()
    }

    private static func text(of reply: Reply, note: String?) -> String {
        var parts = [reply.answer]
        if let note { parts.append(note) }
        if !reply.proposals.isEmpty {
            let tools = reply.proposals.map(\.tool).joined(separator: ", ")
            parts.append("Waiting for your confirmation in the menu: \(tools). Nothing has run.")
        }
        return parts.joined(separator: "\n\n")
    }

    private static func discard(_ file: URL?) {
        if let file { try? FileManager.default.removeItem(at: file) }
    }

    private func askTyped() {
        // Noted before Groot's box takes focus: which window, and which field.
        let front = ScreenGrab.frontApp()
        let target = FocusTarget.current()
        NSApp.activate()
        let alert = NSAlert()
        alert.messageText = "Ask Groot"
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 360, height: 24))
        field.placeholderString = "Am I free on Thursday at 3?"
        let include = NSButton(checkboxWithTitle: "Include the front window", target: nil, action: nil)
        include.isEnabled = front != nil
        let stack = NSStackView(views: [field, include])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.frame = NSRect(x: 0, y: 0, width: 360, height: 52)
        alert.accessoryView = stack
        alert.addButton(withTitle: "Ask")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = field
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        let question = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !question.isEmpty else { return }
        let withScreen = include.state == .on
        Task {
            var screen: URL?
            if withScreen {
                setStatus(.thinking)
                guard let front, let tmpDir, let captured = await ScreenGrab.capture(pid: front, into: tmpDir) else {
                    fail("Groot couldn't see that window. Grant Accessibility or Screen Recording from its menu.")
                    return
                }
                screen = captured
            }
            await ask(question, client: "helper", speak: false, screen: screen, target: target)
        }
    }

    // MARK: Menu

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        let keys = hotkeys.map { k in
            [
                "Hold \(k.label(.talk)) to talk, \(k.label(.talkScreen)) to include your screen",
                "\(k.label(.type)) type · \(k.label(.todos)) to-dos · \(k.label(.buddy)) buddy · Esc stops",
            ]
        } ?? []
        for line in keys { menu.addItem(note(line)) }
        for service in services { menu.addItem(note(service.statusLine)) }
        for (tag, kind) in [Permissions.Kind.accessibility, .screenRecording].enumerated() {
            if Permissions.granted(kind) {
                menu.addItem(note("\(kind.name): granted"))
            } else {
                let grant = item("\(kind.name): Grant…", #selector(grant(_:)))
                grant.tag = tag
                menu.addItem(grant)
            }
        }
        menu.addItem(.separator())
        if proposals.isEmpty { menu.addItem(note("No writes waiting")) }
        for proposal in proposals {
            let item = item("Review: \(proposal.tool)", #selector(review(_:)))
            item.representedObject = proposal.id
            menu.addItem(item)
        }
        menu.addItem(.separator())
        menu.addItem(item("Ask by typing…", #selector(typeQuestion)))
        menu.addItem(item("New Conversation", #selector(newConversation)))
        menu.addItem(item("To-dos…", #selector(showTodos)))
        menu.addItem(item("History…", #selector(showHistory)))
        let buddyItem = item("Show Buddy While Working", #selector(toggleBuddy))
        buddyItem.state = buddy?.isEnabled == true ? .on : .off
        menu.addItem(buddyItem)
        let login = item("Open at Login", #selector(toggleLogin))
        login.state = SMAppService.mainApp.status == .enabled ? .on : .off
        menu.addItem(login)
        menu.addItem(item("Quit Groot", #selector(quit)))
        Task { await refreshProposals() }
    }

    private func item(_ title: String, _ action: Selector) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: "")
        item.target = self
        return item
    }

    private func note(_ title: String) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        item.isEnabled = false
        return item
    }

    @objc private func typeQuestion() { askTyped() }
    @objc private func showTodos() { todoPanel.toggle() }

    /// What Groot changed in the last day: reminders, to-dos, memory, fills and holds.
    @objc private func showHistory() {
        Task {
            let output = await Groot.run(["history", "--days", "1"])
            if output.status == 0 {
                show(title: "What Groot did in the last 24 hours", text: output.stdout)
            } else {
                fail(output.error)
            }
        }
    }

    /// The next question starts fresh instead of following up on the last answer.
    @objc private func newConversation() {
        Task {
            let output = await Groot.run(["new-conversation"])
            if output.status != 0 { fail(output.error) }
        }
    }
    @objc private func toggleBuddy() { buddy?.toggle() }

    @objc private func grant(_ sender: NSMenuItem) {
        Permissions.request(sender.tag == 0 ? .accessibility : .screenRecording)
    }

    @objc private func review(_ sender: NSMenuItem) {
        guard let id = sender.representedObject as? String,
            let proposal = proposals.first(where: { $0.id == id })
        else { return }
        NSApp.activate()
        let alert = NSAlert()
        alert.messageText = "Run exactly this?"
        alert.informativeText = proposal.details
        alert.addButton(withTitle: "Run")
        alert.addButton(withTitle: "Reject")
        alert.addButton(withTitle: "Later")
        let choice = alert.runModal()
        let command: String
        switch choice {
        case .alertFirstButtonReturn: command = "confirm"
        case .alertSecondButtonReturn: command = "reject"
        default: return
        }
        Task {
            let output = await Groot.run(command == "confirm" ? ["confirm", id, "--yes"] : ["reject", id])
            if output.status == 0 {
                let lines = output.stdout.split(separator: "\n")
                show(title: command == "confirm" ? "Done" : "Rejected", text: lines.last.map(String.init) ?? "")
            } else {
                fail(output.error)
            }
            await refreshProposals()
        }
    }

    @objc private func toggleLogin() {
        do {
            if SMAppService.mainApp.status == .enabled {
                try SMAppService.mainApp.unregister()
            } else {
                try SMAppService.mainApp.register()
            }
        } catch {
            fail("Could not change Open at Login: \(error.localizedDescription)")
        }
    }

    @objc private func quit() { NSApp.terminate(nil) }

    private func refreshProposals() async {
        let output = await Groot.run(["actions", "--json"])
        guard output.status == 0, let data = output.stdout.data(using: .utf8) else { return }
        proposals = (try? JSONDecoder().decode([Proposal].self, from: data)) ?? []
        statusItem.button?.title = proposals.isEmpty ? "" : " \(proposals.count)"
        statusItem.length = proposals.isEmpty ? NSStatusItem.squareLength : NSStatusItem.variableLength
    }

    // MARK: Feedback

    /// The menu bar icon and the buddy always show the same state.
    private func setStatus(_ state: BuddyState) {
        status = state
        buddy?.set(state)
        let symbol =
            switch state {
            case .idle: "waveform"
            case .listening: "waveform.circle.fill"
            case .thinking: "ellipsis.circle"
            case .speaking: "speaker.wave.2.fill"
            case .error: "exclamationmark.circle"
            case .stopped: "stop.circle"
            }
        statusItem.button?.image = NSImage(systemSymbolName: symbol, accessibilityDescription: "Groot")
        guard state == .error || state == .stopped else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in
            MainActor.assumeIsolated {
                if self?.status == state { self?.setStatus(.idle) }
            }
        }
    }

    private func show(title: String, text: String) {
        NSApp.activate()
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text.trimmingCharacters(in: .whitespacesAndNewlines)
        alert.runModal()
    }

    private func fail(_ message: String) {
        setStatus(.error)
        chime("Basso")
        say(message)
    }
}

// MARK: - Entry point

@main
enum Main {
    static func main() {
        let arguments = CommandLine.arguments
        if arguments.count >= 2, arguments[1] == "--self-test" {
            exit(FillRules.selfTest() ? 0 : 1)
        }
        if arguments.count >= 3, arguments[1] == "--transcribe" {
            let locale = Locale(identifier: arguments.count > 3 ? arguments[3] : "en-IN")
            Task {
                let started = Date()
                do {
                    print(try await transcribe(file: arguments[2], locale: locale))
                    let seconds = String(format: "%.2fs\n", Date().timeIntervalSince(started))
                    FileHandle.standardError.write(Data(seconds.utf8))
                    exit(0)
                } catch {
                    FileHandle.standardError.write(Data("transcribe failed: \(error)\n".utf8))
                    exit(1)
                }
            }
            dispatchMain()
        }
        MainActor.assumeIsolated {
            let app = NSApplication.shared
            let delegate = App()
            app.delegate = delegate
            app.setActivationPolicy(.accessory)
            app.run()
        }
    }
}
