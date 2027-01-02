// The board's Tools, its other half: how things are done for you, as Groot was taught or
// worked out by itself. What may hold other people's words waits here as a draft, and does
// nothing until you keep it. It reads and changes them only through `groot skills`, and
// what you write travels on stdin. Keeping a draft, turning one on and bringing one back
// can be done only here or in the CLI, never by the model.
import SwiftUI

struct Skill: Decodable, Identifiable, Equatable {
    let id, title, when, how: String
    let on, learned, canGoBack: Bool
    let made: String
    let changed, lastUsed: String?
    let uses: Int
    /// For a draft: the title of the skill it would change, or nothing when it is a new one.
    let changes: String?

    enum CodingKeys: String, CodingKey {
        case id, title, when, how, on, learned, made, changed, uses, changes
        case canGoBack = "can_go_back"
        case lastUsed = "last_used"
    }

    var isDraft: Bool { changes != nil }

    /// "You taught it this · used 12 times, last 26 Dec, 09:14".
    var summary: String {
        let origin = learned ? "Groot worked this out" : "You taught Groot this"
        guard let lastUsed, uses > 0 else { return "\(origin) · not used yet" }
        return "\(origin) · used \(uses == 1 ? "once" : "\(uses) times"), last \(MadeTool.moment(lastUsed))"
    }

    /// What keeping a draft does.
    var asks: String {
        guard let changes, !changes.isEmpty else { return "New. Groot goes by it once you keep it." }
        return "Changes “\(changes)”, once you keep it."
    }

    /// Part of `Groot --self-test`.
    static func selfTest() -> Bool {
        func skill(_ more: String) -> Skill? {
            let sent = """
                {"id": "s1", "title": "Write a report", "when": "Each Friday", "how": "1. Ask", "on": true, "learned": true,
                "can_go_back": false, "made": "2026-01-05T09:00:00+05:30", "changed": null, \(more)}
                """
            return try? JSONDecoder().decode(Skill.self, from: Data(sent.utf8))
        }
        let unused = skill(#""uses": 0, "last_used": null"#)
        let used = skill(#""uses": 1, "last_used": "2026-01-05T09:00:00+05:30""#)
        let new = skill(#""uses": 0, "last_used": null, "changes": """#)
        let change = skill(#""uses": 0, "last_used": null, "changes": "Report""#)
        let checks = [
            ("one never used says so", unused?.summary == "Groot worked this out · not used yet"),
            ("one used once says when", used?.summary == "Groot worked this out · used once, last \(MadeTool.moment("2026-01-05T09:00:00+05:30"))" && used?.summary.contains("T09") == false),
            ("only a draft says what it changes", unused?.isDraft == false && new?.isDraft == true),
            ("a new draft is told from a change", new?.asks.hasPrefix("New.") == true && change?.asks.contains("“Report”") == true),
            ("what is typed travels on one line", SkillText(title: "a", when: "b", how: "1\n2", id: "").line?.contains("\n") == false),
        ]
        for (name, ok) in checks { print("\(ok ? "ok  " : "FAIL") skills: \(name)") }
        return checks.allSatisfy { $0.1 }
    }
}

/// One as you write it. Without an id it is a new one.
struct SkillText: Encodable {
    var title = "", when = "", how = "", id = ""

    /// As `groot skills save` reads it: one line.
    var line: String? { (try? JSONEncoder().encode(self)).map { String(decoding: $0, as: UTF8.self) } }

    var isWhole: Bool {
        [title, when, how].allSatisfy { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    }
}

private struct SkillListing: Decodable {
    let skills, drafts: [Skill]
}

@MainActor
final class SkillsModel: ReportingModel {
    @Published private(set) var skills: [Skill] = []
    /// What Groot worked out and waits for your yes.
    @Published private(set) var drafts: [Skill] = []
    @Published private(set) var loaded = false
    @Published private(set) var busy = false
    @Published var message = ""
    @Published var failed = false
    /// Deleted a moment ago, still shown with Undo.
    @Published private(set) var deleted: Skill?
    /// The one being written or changed.
    @Published var writing: SkillText?
    private static let undoSeconds = 6.0

    func reload() async {
        if !loaded { failed = false }
        let output = await Groot.run(["skills", "--json"])
        guard output.status == 0,
              let listing = try? JSONDecoder().decode(SkillListing.self, from: Data(output.stdout.utf8))
        else { return fail("Couldn't load Groot's skills. \(output.error)") }
        skills = listing.skills
        drafts = listing.drafts
        loaded = true
    }

    func find(_ id: String?) -> Skill? { (drafts + skills).first { $0.id == id } }

    /// The one a draft would take the place of.
    func changed(by draft: Skill) -> Skill? { skills.first { $0.title == draft.changes } }

    func turn(_ skill: Skill, on: Bool) { change([on ? "on" : "off", skill.id], done: "“\(skill.title)” is \(on ? "on" : "off").") }
    func goBack(_ skill: Skill) { change(["back", skill.id], done: "Back to how it was before.") }
    func keep(_ draft: Skill) { change(["keep", draft.id], done: "Kept. Groot goes by “\(draft.title)” from now on.") }

    func save(_ text: SkillText) {
        guard let line = text.line else { return }
        Task { if await run(["save"], input: line, done: "Saved.") { writing = nil } }
    }

    func delete(_ skill: Skill) {
        Task {
            // Said by the line with Undo.
            guard await run(["delete", skill.id], done: "") else { return }
            deleted = skill
            try? await Task.sleep(for: .seconds(Self.undoSeconds))
            if deleted?.id == skill.id { deleted = nil }
        }
    }

    func undoDelete() {
        guard let skill = deleted else { return }
        deleted = nil
        change(["restore", skill.id], done: "“\(skill.title)” is back.")
    }

    private func change(_ arguments: [String], done: String) {
        Task { _ = await run(arguments, done: done) }
    }

    private func run(_ arguments: [String], input: String? = nil, done: String) async -> Bool {
        busy = true
        failed = false
        defer { busy = false }
        let output = await Groot.run(["skills"] + arguments, input: input)
        if output.status == 0 { message = done } else { fail(output.error) }
        await reload()
        return output.status == 0
    }

    private func fail(_ text: String) {
        failed = true
        message = text
    }
}

/// What waits for your yes, above everything else on the page.
struct SkillDrafts: View {
    @ObservedObject var model: SkillsModel
    let open: (Skill) -> Void

    var body: some View {
        if !model.drafts.isEmpty {
            LibraryHeading(title: "Waiting for you", count: model.drafts.count)
            SkillRows(skills: model.drafts, open: open)
        }
    }
}

struct SkillList: View {
    @ObservedObject var model: SkillsModel
    let open: (Skill) -> Void

    var body: some View {
        LibraryHeading(title: "Skills", count: model.skills.count) {
            IconButton(symbol: "plus", help: "Write a skill") { model.writing = SkillText() }
        }
        LibraryWaiting(model: model)
        if model.loaded, model.skills.isEmpty {
            LibraryNote(
                "None yet. Tell Groot how you like something done, like “From now on, start my reports with the numbers”, or write it "
                    + "down here. What took Groot some finding out it can keep by itself: that is in Settings → Privacy.")
        }
        if !model.skills.isEmpty { SkillRows(skills: model.skills, open: open) }
    }
}

private struct SkillRows: View {
    let skills: [Skill]
    let open: (Skill) -> Void

    var body: some View {
        LibraryRows {
            ForEach(skills) { skill in
                if skill.id != skills.first?.id { Divider().padding(.leading, 14) }
                LibraryRow(
                    symbol: skill.isDraft ? "hourglass" : skill.on ? "book.pages" : "pause.circle", title: skill.title,
                    detail: skill.isDraft ? skill.asks : (skill.on ? "" : "Turned off. ") + skill.when,
                    tint: skill.isDraft ? Palette.waiting : Palette.accent) { open(skill) }
            }
        }
    }
}

struct SkillPage: View {
    let skill: Skill
    @ObservedObject var model: SkillsModel
    let back: () -> Void

    var body: some View {
        LibraryPage(title: skill.title, back: back) {
            if !skill.isDraft {
                Toggle(skill.title, isOn: Binding(get: { skill.on }, set: { model.turn(skill, on: $0) }))
                    .toggleStyle(.board)
                    .help(skill.on ? "Turn it off, and keep it" : "Turn it on")
            }
            IconButton(symbol: "pencil", help: "Change it") {
                model.writing = SkillText(title: skill.title, when: skill.when, how: skill.how, id: skill.id)
            }
            if !skill.isDraft { IconButton(symbol: "trash", help: "Delete this skill") { model.delete(skill) } }
        } content: {
            if skill.isDraft { asking }
            BoardSheet {
                Text(skill.when).font(Typeface.body).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                Divider()
                how(skill.how)
                Text(made).font(Typeface.detail).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                if skill.canGoBack {
                    Button("Go Back to the One Before") { model.goBack(skill) }.buttonStyle(.secondary)
                }
            }
            if let before = model.changed(by: skill) {
                LibraryHeading(title: "How it is now")
                BoardSheet {
                    Text(before.when).font(Typeface.body).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                    Divider()
                    how(before.how)
                }
            }
        }
        .disabled(model.busy)
    }

    /// What Groot worked out by itself and may not go by yet.
    private var asking: some View {
        BoardSheet {
            Text("Groot worked this out, maybe from what others wrote. \(skill.asks)")
                .font(Typeface.detail)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            HStack {
                Spacer()
                Button("Delete") { model.delete(skill) }.buttonStyle(.secondary)
                Button("Keep") { model.keep(skill) }.buttonStyle(.primary)
            }
        }
    }

    private func how(_ text: String) -> some View {
        Text(text).font(Typeface.body).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
    }

    private var made: String {
        let made = "Made \(MadeTool.moment(skill.made))" + (skill.changed.map { ", changed \(MadeTool.moment($0))" } ?? "")
        return skill.isDraft ? made : "\(skill.summary)\n\(made)"
    }
}

/// Writing one, or changing one. What was typed stays when it was refused, and while you
/// look at something else on the board.
struct SkillEditor: View {
    @ObservedObject var model: SkillsModel

    private var text: Binding<SkillText> {
        Binding(get: { model.writing ?? SkillText() }, set: { model.writing = $0 })
    }

    var body: some View {
        let written = text.wrappedValue
        LibraryPage(title: written.id.isEmpty ? "New skill" : "Change a skill", back: { model.writing = nil }) {
        } content: {
            BoardSheet {
                labelled("What it is for") { TextField("Write the weekly report", text: text.title).grootField() }
                labelled("When Groot should use it") { TextField("When I ask for the weekly report", text: text.when).grootField() }
                labelled("How it is done") { LongField(text: text.how) }
                Text("Steps, a format, what to watch out for. Never a password: what it says goes to your model provider.")
                    .font(Typeface.detail)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                HStack {
                    Spacer()
                    Button("Cancel") { model.writing = nil }.buttonStyle(.secondary)
                    // A draft you put right is one you keep.
                    Button(model.find(written.id)?.isDraft == true ? "Keep" : "Save") { model.save(written) }
                        .buttonStyle(.primary)
                        .disabled(!written.isWhole)
                }
            }
        }
        .disabled(model.busy)
    }

    private func labelled(_ label: String, @ViewBuilder content: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label).font(Typeface.detail).foregroundStyle(.secondary)
            content()
        }
    }
}
