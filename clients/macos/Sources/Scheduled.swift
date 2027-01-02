// What Groot will do later by itself, on the board under Today: what, when and how it
// repeats, how it went last time, and doing it now, pausing it or cancelling it. It reads
// and changes them only through `groot schedules`; setting one is a matter of asking Groot.
import SwiftUI

struct ScheduledTask: Decodable, Identifiable {
    let id, title, task: String
    /// As a reminder's; without it, none is to come.
    let next: String?
    let repeats, until, last_at: String?
    let last: String
    let paused, running: Bool

    /// "Today, 18:00  ·  Every weekday at 18:00", or why there is no time.
    var when: String {
        let next = running ? "Doing it now" : paused ? "Paused" : next.map(ListedMoment.words)
        return [next, Rhythm.words(repeats, until: until)].compactMap { $0 }.joined(separator: "  ·  ")
    }

    /// "Last time: done  ·  Today, 08:00".
    var story: String? {
        guard let went = Self.went[last], let at = last_at.flatMap(ISODate.parse) else { return nil }
        return "Last time: \(went)  ·  \(ListedMoment.words(at))"
    }

    private static let went = ["ok": "done", "stopped": "you stopped it", "failed": "it didn't work"]
}

@MainActor
final class ScheduledModel: UndoableModel {
    @Published private(set) var tasks: [ScheduledTask] = []
    @Published private(set) var problem: String?
    @Published private(set) var loading = true

    /// What will still come: the heading's count.
    var coming: Int { tasks.count { !leaving.contains($0.id) } }

    private struct Listing: Decodable { let scheduled: [ScheduledTask] }

    func refresh() async {
        let output = await Groot.run(["schedules", "--json"])
        loading = false
        guard output.status == 0, let listed = try? JSONDecoder().decode(Listing.self, from: Data(output.stdout.utf8))
        else { return problem = "Couldn't load what is scheduled. \(output.error)" }
        problem = nil
        tasks = listed.scheduled
    }

    func cancel(_ task: ScheduledTask) {
        takeOff(task.id) { [weak self] in
            self?.tasks.removeAll { $0.id == task.id }
            // It may just have been done for the last time: the list says so.
            _ = await Groot.run(["schedules", "cancel", task.id])
            await self?.refresh()
        }
    }

    /// Does it now, pauses it or goes on with it.
    func turn(_ task: ScheduledTask, _ how: String) {
        Task {
            let output = await Groot.run(["schedules", how, task.id])
            await refresh()
            if output.status != 0 { problem = output.error }
        }
    }
}

struct ScheduledRow: View {
    let task: ScheduledTask
    let leaving: Bool
    @ObservedObject var model: ScheduledModel

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: task.repeats == nil ? "clock" : "repeat")
                .font(.system(size: 13))
                .foregroundStyle(leaving || task.paused ? Color.secondary : Palette.accent)
                .frame(width: 18)
            VStack(alignment: .leading, spacing: 2) {
                Text(task.title)
                    .font(Typeface.body)
                    .strikethrough(leaving)
                    .foregroundStyle(leaving ? Color.secondary : Color.primary)
                Text(task.task).font(Typeface.detail).foregroundStyle(.secondary).lineLimit(3).help(task.task)
                Text(task.when).font(Typeface.detail).foregroundStyle(.secondary)
                if let story = task.story {
                    Text(story).font(Typeface.detail).foregroundStyle(task.last == "failed" ? Palette.problem : Color.secondary)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 12)
            if leaving {
                UndoButton { model.undo(task.id) }
            } else {
                if task.paused {
                    IconButton(symbol: "play.fill", help: "Resume it") { model.turn(task, "resume") }
                } else if !task.running {
                    IconButton(symbol: "bolt.fill", help: "Do it now") { model.turn(task, "run") }
                    IconButton(symbol: "pause.fill", help: "Pause it") { model.turn(task, "pause") }
                }
                IconButton(symbol: "xmark", help: task.repeats == nil ? "Cancel it" : "Cancel it and all its repeats") {
                    model.cancel(task)
                }
            }
        }
        .padding(.vertical, 6)
        .padding(.horizontal, 8)
    }
}
