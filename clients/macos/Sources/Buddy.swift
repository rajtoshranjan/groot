// The buddy: a small seedling by the cursor while Groot is working (listening,
// thinking, speaking, or showing an error or a stop). It hides when Groot is
// idle. Clicks pass straight through it; it never takes focus. On by default;
// ⌥⇧B turns it off or on, and the choice is remembered. Its look lives in
// SeedlingView alone.

import AppKit
import SwiftUI

enum BuddyState {
    case idle, listening, thinking, speaking, error, stopped
}

@MainActor
final class BuddyModel: ObservableObject {
    @Published var state = BuddyState.idle
    /// Microphone loudness while listening, 0 to 1.
    @Published var level: Float = 0
}

/// The buddy, animated: the seedling redrawn every frame.
struct SeedlingView: View {
    @ObservedObject var model: BuddyModel
    static let size: CGFloat = 48

    var body: some View {
        TimelineView(.animation) { timeline in
            Seedling(
                state: model.state, level: model.level, t: timeline.date.timeIntervalSinceReferenceDate)
        }
    }
}

/// Groot's seedling at one moment: round body, two leaves on a short stem, two
/// dot eyes. Also the app icon (`clients/macos/icon/`), drawn idle and still.
struct Seedling: View {
    let state: BuddyState
    var level: Float = 0
    /// Seconds, driving the animations; a fixed value gives one still frame.
    let t: Double

    var body: some View {
        ZStack {
            leaves(t)
                .offset(y: -15)
            body(t)
                .offset(y: 5)
        }
        .scaleEffect(breathing(t))
        .frame(width: SeedlingView.size, height: SeedlingView.size)
    }

    private var leafColor: Color {
        state == .error ? Color(red: 0.75, green: 0.35, blue: 0.3) : Color(red: 0.36, green: 0.72, blue: 0.38)
    }

    private var bodyColor: Color {
        state == .error ? Color(red: 0.85, green: 0.45, blue: 0.4) : Color(red: 0.55, green: 0.78, blue: 0.45)
    }

    private func breathing(_ t: Double) -> CGFloat {
        switch state {
        case .listening: 1 + CGFloat(level) * 0.15
        default: 1 + 0.03 * sin(2 * .pi * t / 3)
        }
    }

    /// The angle each leaf makes with the stem, by state.
    private func spread(_ t: Double) -> Double {
        switch state {
        case .idle: 35 + 5 * sin(t * 1.5)
        case .listening: 55
        case .thinking: 35
        case .speaking: 40 + 6 * sin(t * 6)
        case .error: -25
        case .stopped: 20 + 25 * abs(sin(t * 8))
        }
    }

    private func leaves(_ t: Double) -> some View {
        let angle = spread(t)
        let spin = state == .thinking ? (t * 180).truncatingRemainder(dividingBy: 360) : 0
        return ZStack {
            Capsule()
                .fill(leafColor.opacity(0.9))
                .frame(width: 2.5, height: 10)
                .offset(y: 4)
            leaf.rotationEffect(.degrees(-angle), anchor: .trailing).offset(x: -6)
            leaf.rotationEffect(.degrees(angle), anchor: .leading).offset(x: 6)
        }
        .rotation3DEffect(.degrees(spin), axis: (x: 0, y: 1, z: 0))
    }

    private var leaf: some View {
        Ellipse()
            .fill(leafColor)
            .frame(width: 12, height: 7)
    }

    private func body(_ t: Double) -> some View {
        // A blink every four seconds.
        let blinking = t.truncatingRemainder(dividingBy: 4) < 0.12
        return ZStack {
            Circle()
                .fill(
                    RadialGradient(
                        colors: [bodyColor.opacity(0.85), bodyColor], center: .topLeading, startRadius: 2,
                        endRadius: 24))
                .frame(width: 28, height: 28)
                .shadow(color: .black.opacity(0.25), radius: 2, y: 1)
            HStack(spacing: 8) {
                eye(blinking)
                eye(blinking)
            }
            .offset(y: -2)
            mouth(t).offset(y: 6)
        }
    }

    private func eye(_ blinking: Bool) -> some View {
        Circle()
            .fill(Color.black.opacity(0.8))
            .frame(width: 4, height: 4)
            .scaleEffect(x: 1, y: blinking ? 0.15 : 1)
    }

    @ViewBuilder
    private func mouth(_ t: Double) -> some View {
        if state == .speaking {
            Capsule()
                .fill(Color.black.opacity(0.7))
                .frame(width: 5, height: 1.5 + 3 * abs(sin(t * 11)))
        } else {
            Smile(frown: state == .error)
                .stroke(Color.black.opacity(0.7), style: StrokeStyle(lineWidth: 1.2, lineCap: .round))
                .frame(width: 6, height: 2.5)
        }
    }
}

private struct Smile: Shape {
    let frown: Bool

    func path(in rect: CGRect) -> Path {
        var path = Path()
        let low = frown ? rect.minY : rect.maxY
        let high = frown ? rect.maxY : rect.minY
        path.move(to: CGPoint(x: rect.minX, y: high))
        path.addQuadCurve(to: CGPoint(x: rect.maxX, y: high), control: CGPoint(x: rect.midX, y: low + (low - high)))
        return path
    }
}

@MainActor
final class Buddy {
    private static let enabledKey = "buddyEnabled"
    private static let offset = CGPoint(x: 24, y: 24)
    private let model = BuddyModel()
    private var monitors: [Any] = []
    private var visible = false
    private var settle: Task<Void, Never>?
    private lazy var panel: NSPanel = {
        let size = SeedlingView.size
        let panel = NSPanel(
            contentRect: NSRect(x: 0, y: 0, width: size, height: size),
            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.ignoresMouseEvents = true
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.contentView = NSHostingView(rootView: SeedlingView(model: model))
        return panel
    }()

    /// Whether the buddy appears at all; it is on until the user turns it off.
    var isEnabled: Bool { UserDefaults.standard.object(forKey: Self.enabledKey) as? Bool ?? true }

    func toggle() {
        UserDefaults.standard.set(!isEnabled, forKey: Self.enabledKey)
        update()
    }

    /// `stopped` and `error` are brief: the buddy goes back to idle, and away,
    /// after two seconds.
    func set(_ state: BuddyState) {
        settle?.cancel()
        model.state = state
        if state != .listening { model.level = 0 }
        update()
        guard state == .stopped || state == .error else { return }
        settle = Task {
            try? await Task.sleep(for: .seconds(2))
            guard !Task.isCancelled else { return }
            model.state = .idle
            update()
        }
    }

    /// Shown only while enabled and Groot is doing something.
    private func update() {
        let wanted = isEnabled && model.state != .idle
        if wanted && !visible {
            show()
        } else if !wanted && visible {
            hide()
        }
    }

    func setLevel(_ level: Float) {
        model.level = level
    }

    private func show() {
        visible = true
        follow()
        panel.orderFrontRegardless()
        let events: NSEvent.EventTypeMask = [.mouseMoved, .leftMouseDragged, .rightMouseDragged]
        // Mouse movement needs no permission; keys are never watched here.
        if let global = NSEvent.addGlobalMonitorForEvents(matching: events, handler: { [weak self] _ in
            MainActor.assumeIsolated { self?.follow() }
        }) {
            monitors.append(global)
        }
        if let local = NSEvent.addLocalMonitorForEvents(matching: events, handler: { [weak self] event in
            MainActor.assumeIsolated { self?.follow() }
            return event
        }) {
            monitors.append(local)
        }
    }

    private func hide() {
        visible = false
        monitors.forEach(NSEvent.removeMonitor)
        monitors.removeAll()
        panel.orderOut(nil)
    }

    /// Below and to the right of the cursor, kept on the cursor's screen.
    private func follow() {
        let mouse = NSEvent.mouseLocation
        let size = panel.frame.size
        var origin = NSPoint(x: mouse.x + Self.offset.x, y: mouse.y - Self.offset.y - size.height)
        if let screen = NSScreen.screens.first(where: { NSMouseInRect(mouse, $0.frame, false) })?.visibleFrame {
            if origin.x + size.width > screen.maxX { origin.x = mouse.x - Self.offset.x - size.width }
            if origin.y < screen.minY { origin.y = mouse.y + Self.offset.y }
            origin.x = min(max(origin.x, screen.minX), screen.maxX - size.width)
            origin.y = min(max(origin.y, screen.minY), screen.maxY - size.height)
        }
        panel.setFrameOrigin(origin)
    }
}
