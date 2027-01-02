// The yes the user has already given, so no step is asked about twice.
//
// It comes from one of three places. Their yes to the card Groot put up right
// before the step. Their own words, when all they say is to send what is on the
// screen ("submit it"): an open microphone hears other people too, so words it
// picked up count only while the cursor is in a message Groot has just typed,
// still exactly as it typed it. Or the task itself, when the service has checked
// that what they asked for orders this step (agent/asked.py): that never stands
// in for a yes to paying, nor words an open microphone picked up for one to
// deleting or to shutting down, and with Voice ID on those count for nothing.
//
// It covers one step, of the kind they said yes to, in the window they said it
// about, and only while nothing has changed what would go out. "Yes to all like
// this", a click on the card, covers every step of that kind in that window.
// Any other answer, or anything else they say to the task, ends both.

import CoreGraphics
import Foundation

/// Where a step lands: an app, and which of its windows.
struct Place: Equatable {
    let app: pid_t
    let window: CGWindowID
}

/// A message Groot typed: where, and all the field held once it had. Only ever
/// kept in memory.
struct Draft: Equatable {
    let place: Place
    let text: String
}

struct Consent {
    /// How long a message Groot typed counts as the one "send it" means.
    private static let draftLifetime = Duration.seconds(180)
    /// Steps that only look, move the view or draw on Groot's own overlay: what
    /// a yes was given for is still what is on the screen after one. Asking is
    /// here too: its answer decides by itself.
    private static let harmless: Set<String> = [
        "confirm", "review", "interrupt", "windows", "focus", "annotate", "release_all", "screenshot", "zoom", "wait",
        "wait_for", "move", "scroll",
    ]

    private var given: (commit: Commit, place: Place)?
    /// What they said yes to all of.
    private var all: [(commit: Commit, place: Place)] = []
    /// How what they last said reached Groot.
    private var heard = (deliberate: false, protected: true)
    private var draft: (typed: Draft, at: ContinuousClock.Instant)?

    /// The user said something to Groot, a question or a word to the running
    /// task: any earlier yes is over, and this may be a new one. `deliberate`:
    /// it was typed, held to talk or said to Groot by name, not just heard by an
    /// open microphone. `field` reads what the field with the cursor holds now.
    mutating func begin(
        saying words: String, deliberate: Bool, in place: Place?, field: () -> String?, protectedMic: Bool = false,
        at now: ContinuousClock.Instant = .now
    ) {
        end()
        heard = (deliberate, protectedMic)
        guard !protectedMic, let place, SpokenAnswer.ordersSending(words) else { return }
        if deliberate || isDraft(in: place, field: field, at: now) { given = (.send, place) }
    }

    private func isDraft(in place: Place, field: () -> String?, at now: ContinuousClock.Instant) -> Bool {
        guard let draft, draft.typed.place == place, now - draft.at <= Self.draftLifetime else { return false }
        return field() == draft.typed.text
    }

    /// Whether the order the service found in their words is a yes to a step of this
    /// kind: it then stands like one. A step that commits to nothing needs none, and
    /// its own check still asks should it turn out to.
    mutating func ordered(_ commit: Commit?, in place: Place?) -> Bool {
        guard !heard.protected else { return false }
        switch commit {
        case .pay: return false
        case .remove, .system: guard heard.deliberate else { return false }
        case .send: break
        case nil: return true
        }
        if let commit, let place { given = (commit, place) }
        return true
    }

    /// They answered a card about a step of this kind. Only a yes stands.
    mutating func answered(_ answer: CardAnswer, to commit: Commit?, in place: Place?) {
        given = nil
        switch answer {
        case .yes, .all:
            guard let commit, let place else { return }
            given = (commit, place)
            if answer == .all, Self.mayCoverAll(commit) { all.append((commit, place)) }
        case .no, .said: all = []
        }
    }

    /// Whether a card about it may offer a yes to all like it: never to paying.
    static func mayCoverAll(_ commit: Commit?) -> Bool {
        commit != nil && commit != .pay
    }

    /// Whether they have said yes to a step of this kind, right here.
    func covers(_ commit: Commit?, in place: Place?) -> Bool {
        guard let commit, let place else { return false }
        return given.map { $0 == (commit, place) } == true || all.contains { $0 == (commit, place) }
    }

    /// The step a yes was for is being done: it covers no other.
    mutating func used(for commit: Commit, in place: Place?) {
        given = nil
        if commit == .send, draft?.typed.place.app == place?.app { draft = nil }
    }

    /// A step is over. `changed` is false when it surely changed nothing: a
    /// click that found nothing to press, or one that only put the cursor in a
    /// field. `typed` is the message a "type" step left.
    mutating func after(_ action: String, changed: Bool, typed: Draft? = nil, at now: ContinuousClock.Instant = .now) {
        if action == "type" { draft = typed.map { ($0, now) } }
        if changed, !Self.harmless.contains(action) { given = nil }
    }

    /// The task is over or was stopped.
    mutating func end() {
        given = nil
        all = []
    }

    /// Part of `Groot --self-test`.
    static func selfTest() -> Bool {
        let now = ContinuousClock.now
        let chat = Place(app: 1, window: 10), other = Place(app: 1, window: 11), mail = Place(app: 2, window: 20)
        let typed = Draft(place: chat, text: "See you Friday")
        /// Whether a step of this kind is covered after `steps`.
        func covered(_ commit: Commit = .send, in place: Place = chat, _ steps: (inout Consent) -> Void) -> Bool {
            var consent = Consent()
            steps(&consent)
            return consent.covers(commit, in: place)
        }
        func say(
            _ consent: inout Consent, _ words: String = "okay, hit enter and submit it please", named: Bool = true,
            in place: Place = chat, field: String? = nil, later: Duration = .zero
        ) {
            consent.begin(saying: words, deliberate: named, in: place, field: { field }, at: now + later)
        }
        /// Whether a step the service found in their words goes ahead without a card.
        func ordered(_ commit: Commit?, deliberate: Bool = true, protectedMic: Bool = false) -> Bool {
            var consent = Consent()
            consent.begin(
                saying: "clear out my drafts and tell Sam", deliberate: deliberate, in: chat, field: { nil },
                protectedMic: protectedMic)
            return consent.ordered(commit, in: chat)
        }
        /// Typed by Groot, then "submit it" heard by the open microphone.
        func overhear(field: String?, in place: Place = chat, later: Duration = .zero, _ between: (inout Consent) -> Void = { _ in })
            -> Bool
        {
            covered(in: place) {
                $0.after("type", changed: true, typed: typed, at: now)
                between(&$0)
                say(&$0, named: false, in: place, field: field, later: later)
            }
        }
        let checks = [
            ("open microphone cannot authorize a send with Voice ID", !covered {
                $0.after("type", changed: true, typed: typed, at: now)
                $0.begin(saying: "submit it", deliberate: true, in: chat,
                         field: { "See you Friday" }, protectedMic: true)
            }),
            ("told to submit it", covered { say(&$0) }),
            ("told to submit it, for another app", !covered(in: mail) { say(&$0) }),
            ("told to submit it, for another window", !covered(in: other) { say(&$0) }),
            ("told to submit it, never for deleting", !covered(.remove) { say(&$0) }),
            ("told to submit it, never for paying", !covered(.pay) { say(&$0) }),
            ("a change to make isn't an order", !covered { say(&$0, "change Friday to Monday and send it") }),
            ("the next question ends it", !covered { say(&$0); say(&$0, "what's the weather") }),
            ("a correction to the task ends it", !covered { say(&$0); say(&$0, "no, make it Monday") }),
            ("told again after a correction", covered { say(&$0, "no, make it Monday"); say(&$0) }),

            ("heard “submit it” in the room", !covered { say(&$0, named: false, field: "See you Friday") }),
            ("heard it over Groot's own message", overhear(field: "See you Friday", later: .seconds(180))),
            ("heard it long after", !overhear(field: "See you Friday", later: .seconds(181))),
            ("heard it over a message the user changed", !overhear(field: "See you Friday and bring")),
            ("heard it once the field is empty", !overhear(field: "")),
            ("heard it in a field that can't be read", !overhear(field: nil)),
            ("heard it over another window", !overhear(field: "See you Friday", in: other)),
            ("heard it after it was sent", !overhear(field: "See you Friday") { $0.used(for: .send, in: chat) }),
            ("heard it after typing that can't be read", !overhear(field: "See you Friday") {
                $0.after("type", changed: true, typed: nil, at: now) }),

            ("a yes to the card", covered(.remove) { $0.answered(.yes, to: .remove, in: chat) }),
            ("a yes to a card about something else", !covered(.pay) { $0.answered(.yes, to: .send, in: chat) }),
            ("a yes to a card in another window", !covered(.send, in: other) { $0.answered(.yes, to: .send, in: chat) }),
            ("a yes to a card that commits to nothing", !covered { say(&$0); $0.answered(.yes, to: nil, in: chat) }),
            ("a yes, used once", !covered { $0.answered(.yes, to: .send, in: chat); $0.used(for: .send, in: chat) }),
            ("a no to any card ends an order to send", !covered { say(&$0); $0.answered(.no, to: .remove, in: chat) }),
            ("other words to any card end it", !covered { say(&$0); $0.answered(.said("to Sam"), to: nil, in: chat) }),

            ("the task orders sending", ordered(.send)),
            ("the task orders deleting", ordered(.remove)),
            ("the task orders shutting down", ordered(.system)),
            ("the task never orders paying", !ordered(.pay)),
            ("the task orders what commits to nothing", ordered(nil)),
            ("the task, heard in the room, orders sending", ordered(.send, deliberate: false)),
            ("the task, heard in the room, never orders deleting", !ordered(.remove, deliberate: false)),
            ("the task, heard in the room, never orders shutting down", !ordered(.system, deliberate: false)),
            ("an open microphone orders nothing with Voice ID", !ordered(.send, protectedMic: true)),
            ("an open microphone orders not even a harmless step with Voice ID", !ordered(nil, protectedMic: true)),
            ("nothing is ordered before anything was said", !covered { _ = $0.ordered(.send, in: chat) }),
            ("an order is a yes to its step", covered(.remove) { say(&$0, "clear it"); _ = $0.ordered(.remove, in: chat) }),
            ("an order is no yes elsewhere", !covered(in: other) { say(&$0, "tell Sam"); _ = $0.ordered(.send, in: chat) }),
            ("an order, used once", !covered {
                say(&$0, "tell Sam"); _ = $0.ordered(.send, in: chat); $0.used(for: .send, in: chat) }),

            ("a yes to all, used once", covered { $0.answered(.all, to: .send, in: chat); $0.used(for: .send, in: chat) }),
            ("a yes to all, after other steps", covered {
                $0.answered(.all, to: .send, in: chat); $0.after("click", changed: true); $0.after("type", changed: true) }),
            ("a yes to all of another kind", !covered(.remove) { $0.answered(.all, to: .send, in: chat) }),
            ("a yes to all in another window", !covered(in: other) { $0.answered(.all, to: .send, in: chat) }),
            ("a yes to all never covers a second payment", !covered(.pay) {
                $0.answered(.all, to: .pay, in: chat); $0.used(for: .pay, in: chat) }),
            ("a yes to all, then a no to a card", !covered {
                $0.answered(.all, to: .send, in: chat); $0.answered(.no, to: .remove, in: chat) }),
            ("a yes to all, then anything else said", !covered {
                $0.answered(.all, to: .send, in: chat); say(&$0, "what's the weather") }),
            ("a yes to all, then a stop", !covered { $0.answered(.all, to: .send, in: chat); $0.end() }),

            ("then Groot typed", !covered { say(&$0); $0.after("type", changed: true, typed: typed) }),
            ("then a click", !covered { say(&$0); $0.after("click", changed: true) }),
            ("then a click that only put the cursor in a field", covered { say(&$0); $0.after("click", changed: false) }),
            ("then a key", !covered { say(&$0); $0.after("key", changed: true) }),
            ("then a drag", !covered { say(&$0); $0.after("drag", changed: true) }),
            ("then an app opened", !covered { say(&$0); $0.after("open", changed: true) }),
            ("then a look and a scroll", covered { say(&$0); $0.after("screenshot", changed: true); $0.after("scroll", changed: true) }),
            ("then a stop", !covered { say(&$0); $0.end() }),
        ]
        for (name, ok) in checks { print("\(ok ? "ok  " : "FAIL") consent: \(name)") }
        return checks.allSatisfy { $0.1 }
    }
}
