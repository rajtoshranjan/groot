// Groot's hold-to-talk helper: a menu bar app with no window.
//
// Hold ⌥/, speak, let go. Apple's on-device recognizer turns the speech
// into text on this Mac, then the question goes to Groot exactly like a typed
// one (`groot ask --client voice --speak`), and the answer is spoken with `say`.
// ⌥⇧Space opens a box for a typed question. The menu lists writes waiting for
// confirmation, shown in full before they run.
//
// It holds no logic of Groot's: every action is a `groot` command run from the
// repo's own virtualenv. Built by build.sh; nothing leaves this Mac but what
// `groot ask` itself sends to the model.

import AVFoundation
import AppKit
import Carbon.HIToolbox
import ServiceManagement
import Speech

// MARK: - The groot command

enum Groot {
    static let repo = Bundle.main.object(forInfoDictionaryKey: "GrootRepo") as? String ?? ""

    struct Output {
        let status: Int32
        let stdout: String
        let stderr: String

        /// The CLI's own one-line error ("groot: ..."), without the prefix.
        var error: String {
            let line = stderr.split(separator: "\n").last.map(String.init) ?? "it failed"
            return line.hasPrefix("groot: ") ? String(line.dropFirst(7)) : line
        }
    }

    /// Runs `groot <args>` off the main thread. `started` gets the process so a
    /// new question can interrupt an answer still being spoken.
    static func run(_ args: [String], started: ((Process) -> Void)? = nil) async -> Output {
        await withCheckedContinuation { continuation in
            DispatchQueue.global(qos: .userInitiated).async {
                let process = Process()
                process.executableURL = URL(fileURLWithPath: repo + "/.venv/bin/groot")
                process.arguments = args
                process.currentDirectoryURL = URL(fileURLWithPath: repo)
                let out = Pipe()
                let err = Pipe()
                process.standardOutput = out
                process.standardError = err
                process.standardInput = FileHandle.nullDevice
                do {
                    try process.run()
                } catch {
                    continuation.resume(
                        returning: Output(status: -1, stdout: "", stderr: "Groot is not installed in \(repo)"))
                    return
                }
                if let started { DispatchQueue.main.async { started(process) } }
                let stdout = out.fileHandleForReading.readDataToEndOfFile()
                let stderr = err.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                continuation.resume(
                    returning: Output(
                        status: process.terminationStatus,
                        stdout: String(decoding: stdout, as: UTF8.self),
                        stderr: String(decoding: stderr, as: UTF8.self)))
            }
        }
    }
}

/// Speaks the helper's own short messages (errors, "didn't catch that").
func say(_ text: String) {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/say")
    let input = Pipe()
    process.standardInput = input
    guard (try? process.run()) != nil else { return }
    input.fileHandleForWriting.write(Data(text.utf8))
    try? input.fileHandleForWriting.close()
}

func chime(_ name: String) {
    NSSound(named: NSSound.Name(name))?.play()
}

// MARK: - Speech to text, on this Mac

/// Collects the finalized text of one recognizer's results.
func finalText<Results: AsyncSequence & Sendable>(
    _ results: Results, _ text: @escaping @Sendable (Results.Element) -> AttributedString
) -> Task<String, Error> where Results.Element: SpeechModuleResult {
    Task {
        var parts: [String] = []
        for try await result in results where result.isFinal {
            parts.append(String(text(result).characters))
        }
        return parts.joined(separator: " ").trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

/// English (India) and most languages use SpeechTranscriber; languages it does
/// not cover, such as Hindi, fall back to DictationTranscriber.
func recognizer(for locale: Locale) async throws -> (any SpeechModule, (Task<String, Error>)) {
    if let supported = await SpeechTranscriber.supportedLocale(equivalentTo: locale) {
        let module = SpeechTranscriber(locale: supported, preset: .transcription)
        return (module, finalText(module.results) { $0.text })
    }
    if let supported = await DictationTranscriber.supportedLocale(equivalentTo: locale) {
        let module = DictationTranscriber(locale: supported, preset: .shortDictation)
        return (module, finalText(module.results) { $0.text })
    }
    throw HelperError("speech recognition does not support \(locale.identifier) on this Mac")
}

/// Downloads the on-device model for a language the first time it is used.
func installAssets(for module: any SpeechModule) async throws {
    do {
        if let request = try await AssetInventory.assetInstallationRequest(supporting: [module]) {
            try await request.downloadAndInstall()
        }
    } catch {
        throw HelperError(
            "the speech model for this language is not on this Mac. Add the language under "
                + "System Settings, Keyboard, Dictation, Languages, then try again.")
    }
}

struct HelperError: Error, CustomStringConvertible {
    let description: String
    init(_ description: String) { self.description = description }
}

/// One hold of the hotkey: microphone in, text out.
final class Listening {
    private let engine = AVAudioEngine()
    private let analyzer: SpeechAnalyzer
    private let input: AsyncStream<AnalyzerInput>.Continuation
    private let text: Task<String, Error>

    private init(
        analyzer: SpeechAnalyzer, input: AsyncStream<AnalyzerInput>.Continuation, text: Task<String, Error>
    ) {
        self.analyzer = analyzer
        self.input = input
        self.text = text
    }

    static func start(locale: Locale) async throws -> Listening {
        let (module, text) = try await recognizer(for: locale)
        try await installAssets(for: module)
        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [module]) else {
            throw HelperError("no audio format for speech recognition")
        }
        let (stream, input) = AsyncStream<AnalyzerInput>.makeStream()
        let analyzer = SpeechAnalyzer(modules: [module])
        try await analyzer.start(inputSequence: stream)
        let listening = Listening(analyzer: analyzer, input: input, text: text)
        try listening.openMicrophone(converting: format)
        return listening
    }

    private func openMicrophone(converting format: AVAudioFormat) throws {
        let mic = engine.inputNode
        let micFormat = mic.outputFormat(forBus: 0)
        guard let converter = AVAudioConverter(from: micFormat, to: format) else {
            throw HelperError("cannot convert microphone audio")
        }
        let input = self.input
        mic.installTap(onBus: 0, bufferSize: 4096, format: micFormat) { buffer, _ in
            let ratio = format.sampleRate / micFormat.sampleRate
            let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 1
            guard let converted = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else { return }
            var consumed = false
            var error: NSError?
            converter.convert(to: converted, error: &error) { _, status in
                if consumed {
                    status.pointee = .noDataNow
                    return nil
                }
                consumed = true
                status.pointee = .haveData
                return buffer
            }
            if error == nil, converted.frameLength > 0 {
                input.yield(AnalyzerInput(buffer: converted))
            }
        }
        engine.prepare()
        try engine.start()
    }

    /// Stops the microphone and returns everything said.
    func finish() async throws -> String {
        closeMicrophone()
        try await analyzer.finalizeAndFinishThroughEndOfInput()
        return try await text.value
    }

    func cancel() async {
        closeMicrophone()
        await analyzer.cancelAndFinishNow()
        text.cancel()
    }

    private func closeMicrophone() {
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        input.finish()
    }
}

/// `Groot --transcribe <file> [locale]`: checks recognition without a microphone.
func transcribe(file: String, locale: Locale) async throws -> String {
    let (module, text) = try await recognizer(for: locale)
    try await installAssets(for: module)
    let analyzer = SpeechAnalyzer(modules: [module])
    if let end = try await analyzer.analyzeSequence(from: AVAudioFile(forReading: URL(fileURLWithPath: file))) {
        try await analyzer.finalizeAndFinish(through: end)
    } else {
        await analyzer.cancelAndFinishNow()
    }
    return try await text.value
}

// MARK: - Global hotkeys (no Accessibility permission needed)

final class Hotkeys {
    enum Key: UInt32 { case talk = 1, type = 2 }

    private var refs: [EventHotKeyRef] = []
    private let onPress: (Key) -> Void
    private let onRelease: (Key) -> Void
    private(set) var talkLabel = "⌥/"

    init(onPress: @escaping (Key) -> Void, onRelease: @escaping (Key) -> Void) {
        self.onPress = onPress
        self.onRelease = onRelease
        var events = [
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
            EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased)),
        ]
        InstallEventHandler(
            GetApplicationEventTarget(),
            { _, event, context in
                guard let event, let context else { return OSStatus(eventNotHandledErr) }
                var id = EventHotKeyID()
                GetEventParameter(
                    event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID), nil,
                    MemoryLayout<EventHotKeyID>.size, nil, &id)
                let hotkeys = Unmanaged<Hotkeys>.fromOpaque(context).takeUnretainedValue()
                guard let key = Key(rawValue: id.id) else { return OSStatus(eventNotHandledErr) }
                if GetEventKind(event) == UInt32(kEventHotKeyPressed) {
                    hotkeys.onPress(key)
                } else {
                    hotkeys.onRelease(key)
                }
                return noErr
            }, events.count, &events, Unmanaged.passUnretained(self).toOpaque(), nil)

        // ⌥/, or ⌃⌥/ if another app already owns it.
        if !register(.talk, keyCode: kVK_ANSI_Slash, modifiers: optionKey) {
            talkLabel = "⌃⌥/"
            if !register(.talk, keyCode: kVK_ANSI_Slash, modifiers: optionKey | controlKey) {
                talkLabel = "unavailable"
            }
        }
        _ = register(.type, keyCode: kVK_Space, modifiers: optionKey | shiftKey)
    }

    private func register(_ key: Key, keyCode: Int, modifiers: Int) -> Bool {
        var ref: EventHotKeyRef?
        let id = EventHotKeyID(signature: OSType(0x4752_4F54), id: key.rawValue)  // "GROT"
        let status = RegisterEventHotKey(
            UInt32(keyCode), UInt32(modifiers), id, GetApplicationEventTarget(), 0, &ref)
        guard status == noErr, let ref else { return false }
        refs.append(ref)
        return true
    }
}

// MARK: - The app

struct Proposal: Decodable {
    let id: String
    let tool: String
    let permission: String
    let arguments: [String: JSONValue]

    var details: String {
        let lines = arguments.keys.sorted().map { "\($0): \(arguments[$0]!.text)" }
        return (["\(tool) (\(permission))"] + lines).joined(separator: "\n")
    }
}

/// Arguments are shown, never interpreted, so any JSON value becomes text.
enum JSONValue: Decodable {
    case text(String)

    var text: String {
        switch self { case .text(let value): value }
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if let value = try? container.decode(String.self) {
            self = .text(value)
        } else if let value = try? container.decode(Double.self) {
            self = .text(value == value.rounded() ? String(Int(value)) : String(value))
        } else if let value = try? container.decode(Bool.self) {
            self = .text(String(value))
        } else if let value = try? container.decode([JSONValue].self) {
            self = .text(value.map(\.text).joined(separator: ", "))
        } else {
            self = .text("(not shown)")
        }
    }
}

@MainActor
final class App: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private var hotkeys: Hotkeys?
    private var locale = Locale(identifier: "en-IN")
    private var listening: Listening?
    private var starting: Task<Void, Never>?
    private var pressedAt = Date.distantPast
    private var answering: Process?
    private var proposals: [Proposal] = []
    private static let shortestHold: TimeInterval = 0.3

    func applicationDidFinishLaunching(_ notification: Notification) {
        setIcon("waveform")
        statusItem.menu = NSMenu()
        statusItem.menu?.delegate = self
        hotkeys = Hotkeys(
            // Carbon delivers hotkey events on the main thread.
            onPress: { [weak self] key in MainActor.assumeIsolated { self?.pressed(key) } },
            onRelease: { [weak self] key in MainActor.assumeIsolated { self?.released(key) } })
        AVCaptureDevice.requestAccess(for: .audio) { _ in }
        Task {
            let output = await Groot.run(["client-settings"])
            if let data = output.stdout.data(using: .utf8),
                let settings = try? JSONDecoder().decode([String: String].self, from: data),
                let identifier = settings["voice_locale"]
            {
                locale = Locale(identifier: identifier)
            } else if output.status != 0 {
                say("Groot could not read its settings. \(output.error)")
            }
            await refreshProposals()
        }
    }

    // MARK: Hold to talk

    private func pressed(_ key: Hotkeys.Key) {
        switch key {
        case .type: askTyped()
        case .talk:
            guard listening == nil, starting == nil else { return }
            answering?.interrupt()  // a new question stops the last answer mid-sentence
            pressedAt = Date()
            chime("Tink")
            setIcon("waveform.circle.fill")
            starting = Task {
                do {
                    listening = try await Listening.start(locale: locale)
                } catch {
                    fail("Groot cannot listen: \(error)")
                }
                starting = nil
            }
        }
    }

    private func released(_ key: Hotkeys.Key) {
        guard key == .talk else { return }
        Task {
            await starting?.value
            guard let listening else { return }
            self.listening = nil
            if Date().timeIntervalSince(pressedAt) < Self.shortestHold {
                await listening.cancel()
                setIcon("waveform")
                return
            }
            chime("Pop")
            setIcon("ellipsis.circle")
            do {
                let question = try await listening.finish()
                if question.isEmpty {
                    setIcon("waveform")
                    say("I didn't catch that.")
                    return
                }
                await ask(question, client: "voice", speak: true)
            } catch {
                fail("Groot did not understand: \(error)")
            }
        }
    }

    private func ask(_ question: String, client: String, speak: Bool) async {
        setIcon("ellipsis.circle")
        var args = ["ask", "--client", client]
        if speak { args.append("--speak") }
        let output = await Groot.run(args + ["--", question]) { [weak self] in self?.answering = $0 }
        answering = nil
        setIcon("waveform")
        if output.status == 0 {
            if !speak { show(title: question, text: output.stdout) }
        } else if output.status != SIGINT && output.status != 130 {
            fail("Groot could not answer. \(output.error)")
        }
        await refreshProposals()
    }

    private func askTyped() {
        NSApp.activate()
        let alert = NSAlert()
        alert.messageText = "Ask Groot"
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 360, height: 24))
        field.placeholderString = "Am I free on Thursday at 3?"
        alert.accessoryView = field
        alert.addButton(withTitle: "Ask")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = field
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        let question = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !question.isEmpty else { return }
        Task { await ask(question, client: "helper", speak: false) }
    }

    // MARK: Menu

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        let hint = NSMenuItem(title: "Hold \(hotkeys?.talkLabel ?? "⌥/") to talk, ⌥⇧Space to type", action: nil, keyEquivalent: "")
        hint.isEnabled = false
        menu.addItem(hint)
        menu.addItem(.separator())
        if proposals.isEmpty {
            let none = NSMenuItem(title: "No writes waiting", action: nil, keyEquivalent: "")
            none.isEnabled = false
            menu.addItem(none)
        }
        for proposal in proposals {
            let item = NSMenuItem(title: "Review: \(proposal.tool)", action: #selector(review(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = proposal.id
            menu.addItem(item)
        }
        menu.addItem(.separator())
        menu.addItem(item("Ask by typing…", #selector(typeQuestion)))
        menu.addItem(item("Only Groot could answer that", #selector(onlyHere)))
        let login = item("Open at Login", #selector(toggleLogin))
        login.state = SMAppService.mainApp.status == .enabled ? .on : .off
        menu.addItem(login)
        menu.addItem(item("Quit Groot Helper", #selector(quit)))
        Task { await refreshProposals() }
    }

    private func item(_ title: String, _ action: Selector) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: "")
        item.target = self
        return item
    }

    @objc private func typeQuestion() { askTyped() }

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

    @objc private func onlyHere() {
        Task {
            let output = await Groot.run(["only-here"])
            if output.status != 0 { fail(output.error) }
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

    private func setIcon(_ symbol: String) {
        statusItem.button?.image = NSImage(systemSymbolName: symbol, accessibilityDescription: "Groot")
    }

    private func show(title: String, text: String) {
        NSApp.activate()
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text.trimmingCharacters(in: .whitespacesAndNewlines)
        alert.runModal()
    }

    private func fail(_ message: String) {
        setIcon("exclamationmark.circle")
        chime("Basso")
        say(message)
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in self?.setIcon("waveform") }
    }
}

// MARK: - Entry point

@main
enum Main {
    static func main() {
        let arguments = CommandLine.arguments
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
