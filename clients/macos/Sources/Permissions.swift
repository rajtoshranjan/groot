// The two macOS permissions screen reading and filling need. Without them the
// helper still talks and answers; the menu says what is missing.

import AppKit
import ApplicationServices
import CoreGraphics

enum Permissions {
    enum Kind {
        case accessibility, screenRecording

        var name: String {
            switch self {
            case .accessibility: "Accessibility"
            case .screenRecording: "Screen Recording"
            }
        }

        fileprivate var pane: String {
            switch self {
            case .accessibility: "Privacy_Accessibility"
            case .screenRecording: "Privacy_ScreenCapture"
            }
        }
    }

    /// Filling a field, reading window text, remembering the focused field.
    static var accessibility: Bool { AXIsProcessTrusted() }
    /// Screenshots of the front window.
    static var screenRecording: Bool { CGPreflightScreenCaptureAccess() }

    static func granted(_ kind: Kind) -> Bool {
        switch kind {
        case .accessibility: accessibility
        case .screenRecording: screenRecording
        }
    }

    /// Asks macOS to list Groot in the setting, then opens it.
    static func request(_ kind: Kind) {
        switch kind {
        case .accessibility:
            let prompt = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
            _ = AXIsProcessTrustedWithOptions([prompt: true] as CFDictionary)
        case .screenRecording:
            _ = CGRequestScreenCaptureAccess()
        }
        let url = "x-apple.systempreferences:com.apple.preference.security?\(kind.pane)"
        if let settings = URL(string: url) { NSWorkspace.shared.open(settings) }
    }
}
