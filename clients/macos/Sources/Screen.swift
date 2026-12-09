// Seeing the user's screen, only when they press the screen hotkey (or tick
// "Include the front window"): the front window's text through Accessibility
// and a screenshot through ScreenCaptureKit. Password fields are skipped. The
// capture goes to a file only the user can read; `groot ask --screen` deletes
// it as soon as it has read it.

import AppKit
import ApplicationServices
import ScreenCaptureKit

/// The field the user had focused when they pressed a hotkey. Its contents are
/// not read; it is where a fill goes.
struct FocusTarget {
    let pid: pid_t
    let bundleID: String
    let element: AXUIElement
    let role: String
    let subrole: String?

    /// The focused element right now, or nil without Accessibility or a field.
    @MainActor static func current() -> FocusTarget? {
        guard Permissions.accessibility, let element = focusedElement() else { return nil }
        var pid: pid_t = 0
        guard AXUIElementGetPid(element, &pid) == .success, pid != getpid() else { return nil }
        return FocusTarget(
            pid: pid,
            bundleID: NSRunningApplication(processIdentifier: pid)?.bundleIdentifier ?? "",
            element: element,
            role: AX.string(element, kAXRoleAttribute) ?? "",
            subrole: AX.string(element, kAXSubroleAttribute))
    }

    static func focusedElement() -> AXUIElement? {
        AX.element(AXUIElementCreateSystemWide(), kAXFocusedUIElementAttribute)
    }
}

/// Small typed readers over the Accessibility API.
enum AX {
    static func value(_ element: AXUIElement, _ attribute: String) -> CFTypeRef? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, attribute as CFString, &value) == .success else {
            return nil
        }
        return value
    }

    static func string(_ element: AXUIElement, _ attribute: String) -> String? {
        value(element, attribute) as? String
    }

    static func element(_ element: AXUIElement, _ attribute: String) -> AXUIElement? {
        guard let found = value(element, attribute), CFGetTypeID(found) == AXUIElementGetTypeID() else {
            return nil
        }
        return (found as! AXUIElement)  // the type was checked on the line above
    }

    static func children(_ element: AXUIElement) -> [AXUIElement] {
        value(element, kAXChildrenAttribute) as? [AXUIElement] ?? []
    }
}

/// The JSON `groot ask --screen` reads (groot.domain.screen.ScreenCapture).
struct ScreenPayload: Encodable {
    let app: String
    let title: String
    let text: String
    let imageBase64: String?
    let imageMediaType = "image/jpeg"

    enum CodingKeys: String, CodingKey {
        case app, title, text
        case imageBase64 = "image_base64"
        case imageMediaType = "image_media_type"
    }
}

enum ScreenGrab {
    static let textLimit = 20_000
    static let longestEdge = 1568.0
    private static let nodeLimit = 4000

    /// The app in front, unless it is Groot itself.
    @MainActor static func frontApp() -> pid_t? {
        guard let app = NSWorkspace.shared.frontmostApplication,
            app.processIdentifier != getpid()
        else { return nil }
        return app.processIdentifier
    }

    /// Captures the front window of `pid` into a file under `directory` and
    /// returns its path, or nil when nothing could be captured.
    static func capture(pid: pid_t, into directory: URL) async -> URL? {
        let appName = NSRunningApplication(processIdentifier: pid)?.localizedName ?? "an app"
        let window = Permissions.accessibility
            ? AX.element(AXUIElementCreateApplication(pid), kAXFocusedWindowAttribute) : nil
        let title = window.flatMap { AX.string($0, kAXTitleAttribute) } ?? ""
        let text = window.map(windowText) ?? ""
        let image = Permissions.screenRecording ? await screenshot(pid: pid) : nil
        guard !text.isEmpty || image != nil else { return nil }
        let payload = ScreenPayload(
            app: String(appName.prefix(200)), title: String(title.prefix(500)), text: text,
            imageBase64: image?.base64EncodedString())
        return write(payload, into: directory)
    }

    /// Visible text in reading order: values, titles and descriptions, depth
    /// first, skipping password fields, up to the limit.
    static func windowText(_ window: AXUIElement) -> String {
        var lines: [String] = []
        var length = 0
        var visited = 0
        var stack = [window]
        while let element = stack.popLast(), visited < nodeLimit, length < textLimit {
            visited += 1
            let subrole = AX.string(element, kAXSubroleAttribute)
            let role = AX.string(element, kAXRoleAttribute)
            if subrole == kAXSecureTextFieldSubrole || role == "AXSecureTextField" { continue }
            let text = [kAXValueAttribute, kAXTitleAttribute, kAXDescriptionAttribute]
                .lazy.compactMap { AX.string(element, $0) }
                .first { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
            if let text, lines.last != text {
                lines.append(text)
                length += text.count + 1
            }
            stack.append(contentsOf: AX.children(element).reversed())
        }
        return String(lines.joined(separator: "\n").prefix(textLimit))
    }

    /// The front window of `pid` as a JPEG, scaled so its longest edge fits.
    static func screenshot(pid: pid_t) async -> Data? {
        guard let windowID = frontWindowID(pid: pid),
            let content = try? await SCShareableContent.excludingDesktopWindows(
                false, onScreenWindowsOnly: true),
            let window = content.windows.first(where: { $0.windowID == windowID })
        else { return nil }
        let filter = SCContentFilter(desktopIndependentWindow: window)
        let config = SCStreamConfiguration()
        let scale = Double(filter.pointPixelScale)
        let size = (width: window.frame.width * scale, height: window.frame.height * scale)
        let shrink = min(1, longestEdge / max(size.width, size.height, 1))
        config.width = Int(size.width * shrink)
        config.height = Int(size.height * shrink)
        config.showsCursor = false
        guard let image = try? await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
        else { return nil }
        return NSBitmapImageRep(cgImage: image).representation(
            using: .jpeg, properties: [.compressionFactor: 0.7])
    }

    /// The topmost normal window of `pid`: the window list is front to back.
    private static func frontWindowID(pid: pid_t) -> CGWindowID? {
        let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
            as? [[String: Any]] ?? []
        let front = windows.first {
            ($0[kCGWindowOwnerPID as String] as? pid_t) == pid && ($0[kCGWindowLayer as String] as? Int) == 0
        }
        return (front?[kCGWindowNumber as String] as? NSNumber).map { CGWindowID($0.uint32Value) }
    }

    private static func write(_ payload: ScreenPayload, into directory: URL) -> URL? {
        let manager = FileManager.default
        try? manager.createDirectory(
            at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let file = directory.appendingPathComponent("screen-\(UUID().uuidString).json")
        guard let data = try? JSONEncoder().encode(payload),
            manager.createFile(atPath: file.path, contents: data, attributes: [.posixPermissions: 0o600])
        else { return nil }
        return file
    }
}
