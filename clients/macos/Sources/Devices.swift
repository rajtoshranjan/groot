// Settings → Devices: the user's other machines with Groot on them, who is there, letting
// one more in and removing one. Everything goes through `groot devices`; the code for a new
// device is shown and typed, never logged or passed as an argument.
import SwiftUI

struct GrootDevice: Decodable, Identifiable {
    let id, name, system: String
    let this, live: Bool
    let seenAt: String?
    /// What it can do that not every device can.
    let can: [String]
    /// It looks after what must happen once, for the time being.
    let master: Bool
    /// Why data isn't shared with it, or not all, as a sentence. Empty: everything is.
    let problem: String

    enum CodingKeys: String, CodingKey {
        case id, name, system, this, live, can, master, problem
        case seenAt = "seen_at"
    }

    /// "This Mac", "There now" or "Last seen Mon 28 Dec 2026, 14:10".
    var presence: String {
        if this { return "This Mac" }
        if live { return "There now" }
        guard let seenAt, let seen = ISODate.parse(seenAt) else { return "Not seen yet" }
        return "Last seen \(ISODate.words(seen))"
    }
}

/// What `groot devices --json` prints.
struct DeviceListing: Decodable {
    struct Newcomer: Decodable, Identifiable {
        let id, name, system: String
    }

    /// An agent's work that waits for a device that can do it.
    struct Work: Decodable, Identifiable {
        let id, title, needs, asked: String

        var detail: String {
            let since = ISODate.parse(asked).map { ", asked \(ISODate.words($0))" } ?? ""
            return "Needs \(needs)\(since)"
        }
    }

    let devices: [GrootDevice]
    let waiting: [Newcomer]
    let invitingUntil: String?
    let wasRemoved: Bool
    /// Whether one of them needs no battery.
    let alwaysOn: Bool
    /// What the model's sign-in here needs the others for, as a sentence.
    let borrowed: String
    let work: [Work]
    /// While this Mac is alone: whether Groot knows anything on it yet.
    let hasData: Bool

    enum CodingKeys: String, CodingKey {
        case devices, waiting, work, borrowed
        case invitingUntil = "inviting_until"
        case wasRemoved = "was_removed"
        case alwaysOn = "always_on"
        case hasData = "has_data"
    }

    static func read(_ text: String) -> DeviceListing? {
        try? JSONDecoder().decode(DeviceListing.self, from: Data(text.utf8))
    }

    var alone: Bool { devices.count < 2 }

    /// The devices' ids with one of them moved to the place of another.
    func order(moving id: String, to target: String) -> [String]? {
        var order = devices.map(\.id)
        guard id != target, let from = order.firstIndex(of: id), let to = order.firstIndex(of: target) else { return nil }
        order.remove(at: from)
        order.insert(id, at: to)
        return order
    }

    /// Part of `Groot --self-test`.
    static func selfTest() -> Bool {
        let sent = """
            {"devices": [
            {"id": "", "name": "Laptop", "system": "macOS 26.6", "this": true, "live": true, "seen_at": "2026-12-28T00:37:08.555822+05:30", "can": ["Claude Code"], "master": true, "problem": ""},
            {"id": "ab", "name": "Pi", "system": "Debian 13", "this": false, "live": true, "seen_at": null, "can": [], "master": false, "problem": ""},
            {"id": "cd", "name": "Office", "system": "Ubuntu", "this": false, "live": false, "seen_at": "2026-12-28T00:37:08.555822+05:30", "can": [], "master": false, "problem": "It has another version of Groot. Update both to share data again."},
            {"id": "ef", "name": "New", "system": "Ubuntu", "this": false, "live": false, "seen_at": null, "can": [], "master": false, "problem": ""}],
            "waiting": [{"id": "aa", "name": "Desk", "system": "Ubuntu"}], "inviting_until": "2026-12-28T00:47:08+05:30", "was_removed": false, "always_on": true, "borrowed": "", "has_data": false,
            "work": [{"id": "r1", "title": "Tidy the parser", "needs": "Claude Code", "asked": "2026-12-28T00:37:08+05:30"}]}
            """
        let listing = read(sent)
        let said = listing?.devices.map(\.presence) ?? []
        let checks = [
            ("what the service lists is understood", listing?.waiting.first?.name == "Desk" && listing?.alone == false),
            ("this Mac and one that is there", said.prefix(2) == ["This Mac", "There now"]),
            ("when a device was last there", said.count == 4 && said[2].hasPrefix("Last seen ") && said[2].contains("2026")),
            ("a device that never answered", said.last == "Not seen yet"),
            ("what waits says what it needs", listing?.work.first?.detail.hasPrefix("Needs Claude Code, asked ") == true),
            ("a device moved up takes the place it is dropped on", listing?.order(moving: "ef", to: "ab") == ["", "ef", "ab", "cd"]),
            ("a device moved down takes the place it is dropped on", listing?.order(moving: "ab", to: "ef") == ["", "cd", "ef", "ab"]),
            ("a device dropped on itself stays", listing?.order(moving: "ab", to: "ab") == nil),
            ("what a lost device still knows", Lost.selfTestPasses),
        ]
        for (name, ok) in checks { print("\(ok ? "ok  " : "FAIL") devices: \(name)") }
        return checks.allSatisfy { $0.1 }
    }
}

/// What is left to do after removing a device the user no longer has.
struct Lost: Decodable {
    let signInAgain, change: [String]

    enum CodingKeys: String, CodingKey {
        case change
        case signInAgain = "sign_in_again"
    }

    /// In words, or nil when there is nothing to do.
    var words: String? {
        var said: [String] = []
        if !signInAgain.isEmpty {
            said.append("Signed out everywhere. Sign in again here, once, to: \(signInAgain.joined(separator: ", ")).")
        }
        if !change.isEmpty {
            said.append("It still knows these. Only you can change them, where you got them: \(change.joined(separator: ", ")).")
        }
        return said.isEmpty ? nil : said.joined(separator: "\n\n")
    }

    fileprivate static var selfTestPasses: Bool {
        let some = Lost(signInAgain: ["Google"], change: ["OpenAI key"]).words ?? ""
        return some.contains("Google") && some.contains("OpenAI key") && Lost(signInAgain: [], change: []).words == nil
    }
}

@MainActor
final class DevicesModel: ObservableObject {
    @Published var listing: DeviceListing?
    /// The code for a new device, while it works.
    @Published var code: String?
    /// This Mac waits for the user's yes on another device.
    @Published var joining = false
    @Published var busy = false
    @Published var message = ""
    @Published var failed = false
    /// What is left to do about a device that was lost, until the user has read it.
    @Published var lost: String?

    private var join: Process?
    private var cancelled = false

    /// Looks again every few seconds for as long as the page is open.
    func watch() async {
        while !Task.isCancelled {
            await reload()
            try? await Task.sleep(for: .seconds(code == nil ? 4 : 1))
        }
    }

    func reload() async {
        let output = await Groot.run(["devices", "--json"])
        guard !Task.isCancelled else { return }
        guard output.status == 0, let found = DeviceListing.read(output.stdout) else {
            // While joining or restarting, the last list says more than an error.
            if listing == nil { fail("Couldn't load your devices. \(output.error)") }
            return
        }
        // What was said last, such as that this Mac had joined, is no longer so.
        if found.wasRemoved, listing?.wasRemoved == false, !busy {
            failed = false
            message = ""
        }
        listing = found
        if found.invitingUntil == nil { code = nil }
    }

    func add() {
        act("Making a code…") {
            let output = await Groot.run(["devices", "--json", "add"])
            guard output.status == 0,
                  let made = try? JSONDecoder().decode([String: String].self, from: Data(output.stdout.utf8))
            else { return "No code was made. \(output.error)" }
            self.code = made["code"]
            return nil
        }
    }

    func answer(_ newcomer: DeviceListing.Newcomer, yes: Bool) {
        act("", done: yes ? "\(newcomer.name) is one of your devices now." : "\(newcomer.name) wasn't let in.") {
            let output = await Groot.run(["devices", yes ? "accept" : "refuse", newcomer.id])
            if output.status == 0 { self.code = nil }
            return output.status == 0 ? nil : output.error
        }
    }

    func remove(_ device: GrootDevice, lost: Bool) {
        act("Removing \(device.name)…", done: "\(device.name) removed.") {
            let output = await Groot.run(["devices", "--json", "remove", device.id, "--yes"] + (lost ? ["--lost"] : []))
            guard output.status == 0 else { return "Not removed. \(output.error)" }
            self.lost = (try? JSONDecoder().decode(Lost.self, from: Data(output.stdout.utf8)))?.words
            return nil
        }
    }

    /// Puts one device where another is. The first one that is there becomes master.
    func move(_ id: String, to target: String) {
        guard !busy, let order = listing?.order(moving: id, to: target) else { return }
        act("Saving the order…", done: "Order saved.") {
            let output = await Groot.run(["devices", "order"] + order)
            return output.status == 0 ? nil : "The order stays. \(output.error)"
        }
    }

    func cancel(_ work: DeviceListing.Work) {
        act("Cancelling…", done: "\(work.title) cancelled.") {
            let output = await Groot.run(["devices", "cancel", work.id])
            return output.status == 0 ? nil : "Not cancelled. \(output.error)"
        }
    }

    func leave() {
        act("Leaving…") {
            let output = await Groot.run(["devices", "leave", "--yes"])
            guard output.status == 0 else { return "Nothing changed. \(output.error)" }
            // It names the devices that couldn't be told.
            self.message = output.stdout.split(separator: "\n").joined(separator: " ")
            return nil
        }
    }

    /// `bringing` what Groot knows on this Mac along, or else taking only what the others have.
    func join(with code: String, bringing: Bool) {
        joining = true
        cancelled = false
        act("Now say yes on your other device…", done: "This Mac is one of your devices now.") {
            let output = await Groot.run(["devices", "join", bringing ? "--add" : "--replace"], input: code) { self.join = $0 }
            self.join = nil
            self.joining = false
            if self.cancelled { return "Not joined." }
            return output.status == 0 ? nil : output.error
        }
    }

    /// The service gives up once nobody waits for it any more.
    func cancelJoin() {
        cancelled = true
        join?.terminate()
    }

    /// Does one thing at a time. `work` returns what went wrong, if anything did.
    private func act(_ doing: String, done: String? = nil, _ work: @escaping () async -> String?) {
        busy = true
        failed = false
        message = doing
        Task {
            let problem = await work()
            busy = false
            if let problem {
                fail(problem)
            } else if message == doing {
                message = done ?? ""
            }
            await reload()
        }
    }

    private func fail(_ text: String) {
        failed = true
        message = text
    }
}

struct DevicesPane: View {
    static let title = "Devices"
    static let about = "Your other machines with Groot on them, and how they reach each other."

    @ObservedObject var model: DevicesModel
    @State private var typed = ""
    @State private var removing: GrootDevice?
    @State private var leaving = false
    /// The code, while the user says what becomes of what is on this Mac.
    @State private var joining: String?
    @State private var scanning = false
    /// What the camera read, until its sheet has closed: only then can another question open.
    @State private var scanned: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            if let listing = model.listing {
                ForEach(listing.waiting) { newcomer($0) }
                if let code = model.code, listing.waiting.isEmpty { invitation(code) }
                devices(listing)
                if !listing.work.isEmpty { work(listing) }
                if listing.alone, model.code == nil { joinCard(listing) }
            } else if model.failed {
                HStack {
                    Text("Groot's service didn't answer.").font(Typeface.detail).foregroundStyle(.secondary)
                    Spacer()
                    Button("Try Again") { Task { await model.reload() } }.buttonStyle(.secondary)
                }
                .padding(.horizontal, 4)
            } else {
                ProgressView().controlSize(.small)
            }
        }
        .task { await model.watch() }
        .sheet(isPresented: $scanning) {
            if let scanned { join(with: scanned) }
            scanned = nil
        } content: {
            CodeScanner { code in
                scanned = code
                scanning = false
            }
        }
        .alert(
            "Remove \(removing?.name ?? "")?",
            isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
            presenting: removing
        ) { device in
            Button("I Still Have It") { model.remove(device, lost: false) }
            Button("It’s Lost", role: .destructive) { model.remove(device, lost: true) }
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text(
                "Your other devices stop talking to it at once. Nothing on it is deleted: it goes on by itself, and may "
                    + "ask you to sign in to ChatGPT again. If it’s lost, the sign-ins it has end, and you sign in again "
                    + "once. What Groot knows stays on it, how your voice sounds included, as safe as that device’s own lock.")
        }
        .alert(
            "One thing left to do",
            isPresented: Binding(get: { model.lost != nil }, set: { if !$0 { model.lost = nil } })
        ) {
            Button("OK") {}
        } message: {
            Text(model.lost ?? "")
        }
        .confirmationDialog(
            "Groot already knows things on this Mac",
            isPresented: Binding(get: { joining != nil }, set: { if !$0 { joining = nil } }),
            presenting: joining
        ) { code in
            Button("Bring Them Along") { model.join(with: code, bringing: true) }
            Button("Use What the Others Have") { model.join(with: code, bringing: false) }
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text("Your memory, to-dos and workspaces can join those on your other devices, or make way for them. A copy of what is here now is kept either way, and Settings → Privacy brings it back.")
        }
        .alert("Leave your other devices?", isPresented: $leaving) {
            Button("Leave", role: .destructive) { model.leave() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Groot on this Mac goes on by itself. It needs a new code to come back.")
        }
    }

    private func join(with code: String) {
        if model.listing?.hasData == false { model.join(with: code, bringing: true) } else { joining = code }
    }

    private func devices(_ listing: DeviceListing) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                CardTitle("Your devices")
                Spacer()
                if model.code == nil {
                    Button("Add a Device") { model.add() }
                        .buttonStyle(.secondary)
                        .disabled(model.busy)
                }
            }
            Card {
                ForEach(listing.devices) { device in
                    if device.id != listing.devices.first?.id { Divider().padding(.leading, 14) }
                    row(device, in: listing)
                }
            }
            if !listing.alone {
                Text(
                    "The first one that is there is the master for the time being: it does what must happen once, "
                        + "such as reminders and briefings. Drag them into the order you want."
                        + (listing.alwaysOn ? "" : " None of them is always on, so reminders wait while all of them sleep.")
                )
                .font(Typeface.detail)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 4)
            }
            if !listing.borrowed.isEmpty {
                Text(listing.borrowed)
                    .font(Typeface.detail)
                    .foregroundStyle(Palette.problem)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 4)
            }
        }
    }

    /// What an agent is to do, once a device that can is there.
    private func work(_ listing: DeviceListing) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            CardTitle("Waiting for a device")
            Card {
                ForEach(listing.work) { work in
                    if work.id != listing.work.first?.id { Divider().padding(.leading, 14) }
                    HStack(spacing: 14) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(work.title).font(Typeface.body)
                            Text(work.detail).font(Typeface.detail).foregroundStyle(.secondary)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        Button("Cancel") { model.cancel(work) }
                            .buttonStyle(.secondary)
                            .disabled(model.busy)
                            .accessibilityLabel("Cancel \(work.title)")
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 11)
                }
            }
        }
    }

    /// A row that can be dragged to another's place, or moved there from its menu.
    @ViewBuilder
    private func row(_ device: GrootDevice, in listing: DeviceListing) -> some View {
        if listing.alone {
            row(device, alone: true)
        } else {
            let place = listing.devices.firstIndex { $0.id == device.id } ?? 0
            row(device, alone: false)
                .contentShape(Rectangle())
                .draggable(device.id)
                .dropDestination(for: String.self) { ids, _ in
                    guard let id = ids.first else { return false }
                    model.move(id, to: device.id)
                    return true
                }
                .contextMenu {
                    if place > 0 {
                        Button("Move Up") { model.move(device.id, to: listing.devices[place - 1].id) }
                    }
                    if place + 1 < listing.devices.count {
                        Button("Move Down") { model.move(device.id, to: listing.devices[place + 1].id) }
                    }
                }
        }
    }

    private func row(_ device: GrootDevice, alone: Bool) -> some View {
        HStack(spacing: 14) {
            Image(systemName: device.live ? "circle.fill" : "circle.dashed")
                .foregroundStyle(device.live ? Palette.accent : Color.secondary)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(device.name).font(Typeface.body)
                    if device.master, !alone { Tag("Master for now") }
                }
                Text(([device.system, device.presence] + device.can).joined(separator: "  ·  "))
                    .font(Typeface.detail)
                    .foregroundStyle(.secondary)
                if !device.problem.isEmpty {
                    Text(device.problem)
                        .font(Typeface.detail)
                        .foregroundStyle(Palette.problem)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if !device.this {
                Button("Remove…") { removing = device }
                    .buttonStyle(.secondary)
                    .disabled(model.busy)
                    .accessibilityLabel("Remove \(device.name)")
            } else if !alone {
                Button("Leave…") { leaving = true }
                    .buttonStyle(.secondary)
                    .disabled(model.busy)
                    .accessibilityLabel("Leave your other devices")
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
    }

    /// A device that has the code and waits for a yes.
    private func newcomer(_ newcomer: DeviceListing.Newcomer) -> some View {
        Card {
            HStack(spacing: 14) {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Let \(newcomer.name) in?").font(Typeface.body)
                    Text("\(newcomer.system). It becomes one of your devices.")
                        .font(Typeface.detail)
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Button("Don't") { model.answer(newcomer, yes: false) }.buttonStyle(.secondary)
                Button("Let In") { model.answer(newcomer, yes: true) }.buttonStyle(.primary)
            }
            .disabled(model.busy)
            .padding(14)
        }
    }

    private func invitation(_ code: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            CardTitle("Add a device")
            Card {
                VStack(alignment: .leading, spacing: 10) {
                    Text("On the new device, scan this in Settings → Devices, or paste the code there. In a terminal, run `groot devices join`. It works once, for 10 minutes.")
                        .font(Typeface.detail)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(alignment: .top, spacing: 14) {
                        Text(code)
                            .font(Typeface.detail.monospaced())
                            .textSelection(.enabled)
                            .lineLimit(3)
                            .truncationMode(.middle)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .accessibilityLabel("The code")
                        Button("Copy") {
                            NSPasteboard.general.clearContents()
                            NSPasteboard.general.setString(code, forType: .string)
                        }
                        .buttonStyle(.secondary)
                    }
                    CodePicture(code: code)
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        Text("Waiting for the new device…").font(Typeface.detail).foregroundStyle(.secondary)
                    }
                }
                .padding(14)
            }
        }
    }

    private func joinCard(_ listing: DeviceListing) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            CardTitle("Join your other devices")
            Card {
                VStack(alignment: .leading, spacing: 10) {
                    Text(
                        listing.wasRemoved
                            ? "This Mac was removed from your other devices, and still has all it had. Add a Device on one of them shows a new code for it."
                            : "Is Groot on another machine of yours? Choose Add a Device there, and scan or paste its code here."
                    )
                    .font(Typeface.detail)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 8) {
                        TextField("groot-…", text: $typed).grootField().disabled(model.joining)
                        if model.joining {
                            Button("Cancel") { model.cancelJoin() }.buttonStyle(.secondary)
                        } else {
                            if CodeCamera.isThere {
                                Button("Scan…") { scanning = true }.buttonStyle(.secondary).disabled(model.busy)
                            }
                            Button("Join") {
                                join(with: typed.trimmingCharacters(in: .whitespacesAndNewlines))
                                typed = ""
                            }
                            .buttonStyle(.secondary)
                            .disabled(model.busy || typed.trimmingCharacters(in: .whitespaces).isEmpty)
                        }
                    }
                }
                .padding(14)
            }
        }
    }
}
