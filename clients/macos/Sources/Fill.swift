// Filling the field the user had focused. Text is inserted at the cursor;
// nothing is ever submitted and no key is ever pressed, so the user sees what
// Groot typed before anything is sent, and can undo it with ⌘Z.

import AppKit
import ApplicationServices

enum FillDecision: Equatable {
    case insert(String)
    case refuse(String)
}

enum FillRules {
    /// Terminals run whatever is typed into them, so Groot never types there.
    static let terminals: Set<String> = [
        "com.apple.Terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty", "dev.warp.Warp-Stable",
        "net.kovidgoyal.kitty", "org.alacritty", "com.github.wez.wezterm",
    ]
    /// Apps that embed terminals: text there never keeps its line breaks, so
    /// without Return nothing typed into a terminal pane can run.
    static let codeEditors: Set<String> = [
        "com.microsoft.VSCode", "com.todesktop.230313mzl4w4u92", "dev.zed.Zed", "com.apple.dt.Xcode",
    ]

    static func prepare(text: String, role: String, subrole: String?, bundleID: String) -> FillDecision {
        if terminals.contains(bundleID) {
            return .refuse("Groot doesn't type into terminals.")
        }
        if role == "AXSecureTextField" || subrole == kAXSecureTextFieldSubrole {
            return .refuse("Groot doesn't type into password fields.")
        }
        let editor = codeEditors.contains(bundleID) || bundleID.hasPrefix("com.jetbrains.")
        let multiLine = role == kAXTextAreaRole && !editor
        if multiLine { return .insert(text) }
        let oneLine = text.split(whereSeparator: \.isNewline).joined(separator: " ")
        return .insert(oneLine)
    }

    /// `Groot --self-test`: the rules above, checked without any app.
    static func selfTest() -> Bool {
        let cases: [(String, String, String?, String, FillDecision)] = [
            ("ls\nrm", "AXTextArea", nil, "com.apple.Terminal", .refuse("Groot doesn't type into terminals.")),
            ("pw", "AXTextField", kAXSecureTextFieldSubrole, "com.apple.Safari",
             .refuse("Groot doesn't type into password fields.")),
            ("a\nb", "AXTextField", nil, "com.apple.Safari", .insert("a b")),
            ("a\nb", "AXTextArea", nil, "com.apple.mail", .insert("a\nb")),
            ("a\nb", "AXTextArea", nil, "com.microsoft.VSCode", .insert("a b")),
            ("a\nb", "AXTextArea", nil, "com.jetbrains.intellij", .insert("a b")),
        ]
        var passed = true
        for (text, role, subrole, bundle, expected) in cases {
            let got = prepare(text: text, role: role, subrole: subrole, bundleID: bundle)
            let ok = got == expected
            passed = passed && ok
            print("\(ok ? "ok  " : "FAIL") \(bundle) \(role): \(got)")
        }
        return passed
    }
}

@MainActor
enum Filler {
    /// Types `text` into `target` and returns a short status for the user.
    static func perform(_ text: String, into target: FocusTarget) async -> String {
        if let app = NSRunningApplication(processIdentifier: target.pid), !app.isActive {
            app.activate()
            try? await Task.sleep(for: .milliseconds(250))
        }
        guard let focused = FocusTarget.focusedElement(), CFEqual(focused, target.element) else {
            copy(text)
            return "The field changed, so I copied the text instead."
        }
        switch FillRules.prepare(text: text, role: target.role, subrole: target.subrole, bundleID: target.bundleID) {
        case .refuse(let reason):
            return reason
        case .insert(let clean):
            if insert(clean, into: target.element) { return "Filled." }
            if await paste(clean, in: target.pid) { return "Filled." }
            copy(clean)
            return "That app wouldn't take the text, so I copied it. Paste it with Command V."
        }
    }

    /// Replaces the selection (or inserts at the cursor) through Accessibility.
    private static func insert(_ text: String, into element: AXUIElement) -> Bool {
        let before = AX.string(element, kAXValueAttribute)
        guard AXUIElementSetAttributeValue(element, kAXSelectedTextAttribute as CFString, text as CFString)
            == .success
        else { return false }
        // Some apps report success and change nothing; check where we can. Any
        // change counts, so a fallback paste never types the text twice.
        guard let after = AX.string(element, kAXValueAttribute) else { return true }
        return after != before
    }

    /// Presses the app's own Paste menu item (the ⌘V item, whatever its name),
    /// with the text on the clipboard, then puts the clipboard back.
    private static func paste(_ text: String, in pid: pid_t) async -> Bool {
        guard let item = pasteItem(in: pid) else { return false }
        let saved = savedClipboard()
        copy(text)
        let pressed = AXUIElementPerformAction(item, kAXPressAction as CFString) == .success
        try? await Task.sleep(for: .milliseconds(500))
        restore(saved)
        return pressed
    }

    private static func pasteItem(in pid: pid_t) -> AXUIElement? {
        guard let bar = AX.element(AXUIElementCreateApplication(pid), kAXMenuBarAttribute) else { return nil }
        var stack = AX.children(bar)
        var visited = 0
        while let element = stack.popLast(), visited < 2000 {
            visited += 1
            let modifiers = AX.value(element, kAXMenuItemCmdModifiersAttribute) as? Int
            if AX.string(element, kAXMenuItemCmdCharAttribute) == "V", modifiers == 0 {
                return element
            }
            stack.append(contentsOf: AX.children(element))
        }
        return nil
    }

    private static func copy(_ text: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }

    private static func savedClipboard() -> [[NSPasteboard.PasteboardType: Data]] {
        (NSPasteboard.general.pasteboardItems ?? []).map { item in
            Dictionary(uniqueKeysWithValues: item.types.compactMap { type in item.data(forType: type).map { (type, $0) } })
        }
    }

    private static func restore(_ saved: [[NSPasteboard.PasteboardType: Data]]) {
        let board = NSPasteboard.general
        board.clearContents()
        let items = saved.map { contents in
            let item = NSPasteboardItem()
            for (type, data) in contents { item.setData(data, forType: type) }
            return item
        }
        if !items.isEmpty { board.writeObjects(items) }
    }
}
