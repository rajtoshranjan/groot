// The to-do list (⌥⇧T): open to-dos with a box to tick each one off.
// It reads and changes the list only through `groot todos` and `groot todo-done`.

import AppKit
import SwiftUI

struct Todo: Decodable, Identifiable {
    let id: String
    let text: String
    let due: String?
    let overdue: Bool
}

@MainActor
final class TodoModel: ObservableObject {
    @Published var todos: [Todo] = []
    @Published var problem: String?

    func refresh() async {
        let output = await Groot.run(["todos", "--json"])
        guard output.status == 0, let data = output.stdout.data(using: .utf8),
            let todos = try? JSONDecoder().decode([Todo].self, from: data)
        else {
            problem = "Couldn't load your list. \(output.error)"
            return
        }
        problem = nil
        self.todos = todos
    }

    func done(_ todo: Todo) {
        todos.removeAll { $0.id == todo.id }
        Task {
            let output = await Groot.run(["todo-done", todo.id])
            if output.status != 0 { problem = output.error }
            await refresh()
        }
    }
}

struct TodoList: View {
    @ObservedObject var model: TodoModel

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("To-dos").font(.headline)
            if let problem = model.problem {
                Text(problem).foregroundStyle(.secondary)
            } else if model.todos.isEmpty {
                Text("Nothing on your list.").foregroundStyle(.secondary)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(model.todos) { todo in
                        HStack(alignment: .firstTextBaseline) {
                            Button {
                                model.done(todo)
                            } label: {
                                Image(systemName: "circle")
                            }
                            .buttonStyle(.plain)
                            .help("Mark done")
                            Text(todo.text).fixedSize(horizontal: false, vertical: true)
                            Spacer(minLength: 12)
                            if let due = todo.due {
                                Text(due)
                                    .font(.caption)
                                    .foregroundStyle(todo.overdue ? Color.red : Color.secondary)
                            }
                        }
                    }
                }
            }
        }
        .padding(16)
        .frame(width: 380, height: 300, alignment: .topLeading)
    }
}

/// Esc closes it, like any panel.
private final class ClosingPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override func cancelOperation(_ sender: Any?) { close() }
}

@MainActor
final class TodoPanel {
    private let model = TodoModel()
    private lazy var panel: NSPanel = {
        let panel = ClosingPanel(
            contentRect: NSRect(x: 0, y: 0, width: 380, height: 300),
            styleMask: [.titled, .closable, .fullSizeContentView],
            backing: .buffered, defer: true)
        panel.titlebarAppearsTransparent = true
        panel.titleVisibility = .hidden
        panel.isFloatingPanel = true
        panel.level = .floating
        panel.isReleasedWhenClosed = false
        panel.contentView = NSHostingView(rootView: TodoList(model: model))
        return panel
    }()

    func toggle() {
        if panel.isVisible {
            panel.close()
            return
        }
        if let screen = NSScreen.main?.visibleFrame {
            panel.setFrameTopLeftPoint(NSPoint(x: screen.maxX - panel.frame.width - 16, y: screen.maxY - 8))
        }
        NSApp.activate()
        panel.makeKeyAndOrderFront(nil)
        Task { await model.refresh() }
    }
}
