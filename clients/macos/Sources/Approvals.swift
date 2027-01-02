// What Groot may do without asking: the page in Settings, and the part of a card where a
// yes is made one for good. Only the user gives and takes these away, through
// `groot approvals` and `groot confirm --always`; Groot's model has no tool for them.
import SwiftUI

/// Something that is always allowed, and what must stay the same for it.
struct ApprovalRule: Decodable, Identifiable {
    let id, title, created_at, off: String
    let same: [String: String]
    let used: Int
    let last_used: String?

    /// "Only when To is “ariel@example.com”", a line for each.
    var limits: [String] {
        same.isEmpty ? ["Whatever it is given"] : same.keys.sorted().map { "Only when \(Self.limit($0, same[$0]!))" }
    }

    /// "Allowed 2 Jan 2027  ·  Ran 3 times, last 2 Jan, 18:00".
    var story: String {
        let since = ISODate.parse(created_at).map { "Allowed \($0.formatted(.dateTime.day().month(.abbreviated).year()))" }
        let last = last_used.flatMap(ISODate.parse).map { ", last \(BoardCard.moment($0))" } ?? ""
        let ran = used == 0 ? "Hasn't run yet" : "Ran \(used == 1 ? "once" : "\(used) times")\(last)"
        return [since, ran].compactMap { $0 }.joined(separator: "  ·  ")
    }

    /// An argument and its value, as a rule names them.
    static func limit(_ name: String, _ value: String) -> String {
        "\(Proposal.words(name)) is \(value.isEmpty ? "left out" : "“\(value)”")"
    }
}

/// A tool that can be always allowed.
struct AllowableTool: Decodable, Identifiable {
    let tool, title, about, permission: String
    /// What it is only ever allowed for, such as who a mail goes to.
    let needs: [String]

    var id: String { tool }
}

/// What a card's yes could keep the same from now on.
struct AlwaysOffer: Decodable {
    struct Limit: Decodable, Identifiable {
        let name, value: String
        let suggested, fixed: Bool

        var id: String { name }
        var words: String { ApprovalRule.limit(name, value) }
    }

    let title: String
    let limits: [Limit]

    static func of(_ proposal: Proposal) async -> Result<AlwaysOffer, HelperError> {
        let output = await Groot.run(["approvals", "offer", proposal.id])
        guard output.status == 0, let offer = try? JSONDecoder().decode(AlwaysOffer.self, from: Data(output.stdout.utf8))
        else { return .failure(HelperError(output.error)) }
        return .success(offer)
    }

    /// What `groot confirm` is told: every name that stays the same, or that none does.
    static func arguments(keeping names: Set<String>) -> [String] {
        ["--always"] + (names.isEmpty ? ["--same", ""] : names.sorted().flatMap { ["--same", $0] })
    }
}

/// Under a card's arguments, once the user wants to say yes for good.
struct AlwaysPart: View {
    let offer: AlwaysOffer
    @Binding var kept: Set<String>

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("From now on, “\(offer.title)” runs without asking\(offer.limits.isEmpty ? ", whatever it is given." : " when:")")
                .font(Typeface.body)
            if !offer.limits.isEmpty {
                FittedScroll(most: 200) {
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(offer.limits) { limit in
                            Toggle(isOn: keeps(limit)) { Text(limit.words).font(Typeface.detail).lineLimit(3) }
                                .toggleStyle(.checkbox)
                                .disabled(limit.fixed)
                        }
                    }
                }
            }
            if !offer.limits.isEmpty, kept.isEmpty {
                Text("With nothing ticked, whatever it is given.").font(Typeface.detail).foregroundStyle(.secondary)
            }
            Text("You can take it back in Settings → Approvals.").font(Typeface.detail).foregroundStyle(.secondary)
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    private func keeps(_ limit: AlwaysOffer.Limit) -> Binding<Bool> {
        Binding(
            get: { limit.fixed || kept.contains(limit.name) },
            set: { on in if on { kept.insert(limit.name) } else { kept.remove(limit.name) } })
    }
}

@MainActor
final class ApprovalsModel: ObservableObject {
    @Published private(set) var rules: [ApprovalRule] = []
    @Published private(set) var tools: [AllowableTool] = []
    @Published private(set) var loaded = false
    @Published private(set) var busy = false
    @Published private(set) var message = ""
    @Published private(set) var failed = false
    /// The tool being allowed, whose sheet is open.
    @Published var adding: AllowableTool?

    private struct Listing: Decodable {
        let rules: [ApprovalRule]
        let tools: [AllowableTool]
    }

    func reload() async {
        let output = await Groot.run(["approvals", "--json"])
        guard output.status == 0, let listing = try? JSONDecoder().decode(Listing.self, from: Data(output.stdout.utf8))
        else { return fail("Couldn't load what you allow. \(output.error)") }
        failed = false
        rules = listing.rules
        tools = listing.tools
        loaded = true
    }

    func remove(_ rule: ApprovalRule) {
        change(["approvals", "remove", rule.id], done: "\(rule.title) waits for your yes again.", failure: "Not removed.")
    }

    func allow(_ tool: AllowableTool, same: [String: String]) {
        let limits = same.keys.sorted().flatMap { ["--same", "\($0)=\(same[$0]!)"] }
        change(["approvals", "add", tool.tool] + limits, done: "\(tool.title) runs without asking now.", failure: "Not allowed.")
    }

    private func change(_ command: [String], done: String, failure: String) {
        busy = true
        failed = false
        message = "Saving…"
        Task {
            defer { busy = false }
            let output = await Groot.run(command)
            guard output.status == 0 else { return fail("\(failure) \(output.error)") }
            await reload()
            if !failed { message = done }
        }
    }

    private func fail(_ text: String) {
        failed = true
        message = text
    }
}

struct ApprovalsPane: View {
    static let title = "Approvals"
    static let about = "What Groot does without asking you first."

    @ObservedObject var model: ApprovalsModel

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            CardTitle("Always allowed")
            Card {
                if model.loaded {
                    if model.rules.isEmpty {
                        Text("Nothing yet. Choose Always Allow… on something that waits for your yes, or add it here.")
                            .font(Typeface.detail)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(14)
                    }
                    ForEach(model.rules) { rule in
                        if rule.id != model.rules.first?.id { Divider().padding(.leading, 14) }
                        row(rule)
                    }
                } else if model.failed {
                    HStack {
                        Text("Groot's service didn't answer.").font(Typeface.detail).foregroundStyle(.secondary)
                        Spacer()
                        Button("Try Again") { Task { await model.reload() } }.buttonStyle(.secondary)
                    }
                    .padding(14)
                } else {
                    ProgressView().controlSize(.small).padding(14)
                }
            }
            HStack(alignment: .firstTextBaseline) {
                Text("Only you can add or remove these: Groot can't, and isn't told of them. When others' text could be behind it, it still asks unless you said to do it.")
                    .font(Typeface.detail)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 12)
                if !model.tools.isEmpty {
                    Menu("Add") { ForEach(model.tools) { tool in Button(tool.title) { model.adding = tool } } }
                        .fixedSize()
                        .disabled(model.busy)
                }
            }
            .padding(4)
        }
        .task { await model.reload() }
        .sheet(item: $model.adding) { AllowSheet(tool: $0, model: model) }
    }

    private func row(_ rule: ApprovalRule) -> some View {
        HStack(alignment: .center, spacing: 14) {
            VStack(alignment: .leading, spacing: 3) {
                Text(rule.title).font(Typeface.body)
                ForEach(rule.limits, id: \.self) { limit in
                    Text(limit).font(Typeface.detail).foregroundStyle(.secondary).lineLimit(3).textSelection(.enabled)
                }
                if rule.off.isEmpty {
                    Text(rule.story).font(Typeface.detail).foregroundStyle(.secondary)
                } else {
                    Text("Does nothing now. \(rule.off)").font(Typeface.detail).foregroundStyle(Palette.problem)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            Button("Remove") { model.remove(rule) }
                .buttonStyle(.secondary)
                .disabled(model.busy)
                .accessibilityLabel("Remove \(rule.title)")
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
    }
}

/// Allows a tool before it was ever proposed.
private struct AllowSheet: View {
    let tool: AllowableTool
    @ObservedObject var model: ApprovalsModel
    @State private var same: [String: String] = [:]
    @Environment(\.dismiss) private var dismiss

    private var isReady: Bool {
        tool.needs.isEmpty || tool.needs.contains { !(same[$0] ?? "").trimmingCharacters(in: .whitespaces).isEmpty }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Always allow “\(tool.title)”?").font(Typeface.field)
                if !tool.about.isEmpty { Text(tool.about).font(Typeface.detail).foregroundStyle(.secondary) }
                Text(Proposal.meaning(of: tool.permission)).font(Typeface.detail).foregroundStyle(.secondary)
            }
            ForEach(tool.needs, id: \.self) { name in
                VStack(alignment: .leading, spacing: 6) {
                    Text("Only when \(Proposal.words(name)) is").font(Typeface.body)
                    TextField("Left out", text: Binding(get: { same[name] ?? "" }, set: { same[name] = $0 })).grootField()
                }
            }
            if tool.needs.isEmpty {
                Text("It runs whatever it is given. To keep something the same, choose Always Allow… on its card instead.")
                    .font(Typeface.detail)
            }
            HStack(spacing: 8) {
                Spacer()
                Button("Cancel") { dismiss() }.buttonStyle(.secondary)
                Button("Always Allow") {
                    model.allow(tool, same: same)
                    dismiss()
                }
                .buttonStyle(.primary)
                .disabled(!isReady)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(Metrics.gutter)
        .frame(width: 440)
        .tint(Palette.accent)
        .onExitCommand { dismiss() }
    }
}

enum ApprovalTests {
    /// Part of `Groot --self-test`.
    static func run() -> Bool {
        let sent = #"{"id": "r1", "tool": "rules__send_email", "title": "Send email", "permission": "irreversible_write","#
            + #" "same": {"to": "ariel@example.com", "cc": ""}, "created_at": "2027-01-02T09:00:00+05:30", "used": 2,"#
            + #" "last_used": null, "off": ""}"#
        let rule = try? JSONDecoder().decode(ApprovalRule.self, from: Data(sent.utf8))
        let checks = [
            ("says what stays the same", rule?.limits == ["Only when Cc is left out", "Only when To is “ariel@example.com”"]),
            ("says since when and how often", rule?.story.hasSuffix("Ran 2 times") == true),
            ("keeps what was ticked", AlwaysOffer.arguments(keeping: ["to", "cc"]) == ["--always", "--same", "cc", "--same", "to"]),
            ("says so when nothing was", AlwaysOffer.arguments(keeping: []) == ["--always", "--same", ""]),
        ]
        for (name, ok) in checks { print("\(ok ? "ok  " : "FAIL") approvals: \(name)") }
        return checks.allSatisfy { $0.1 }
    }
}
