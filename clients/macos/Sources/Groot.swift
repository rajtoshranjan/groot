// Running `groot` commands, and the shapes of what they print.

import AppKit

enum Groot {
    static let repo = Bundle.main.object(forInfoDictionaryKey: "GrootRepo") as? String ?? ""
    /// Where `node` and `claude` were when the helper was built: apps opened at
    /// login get a bare PATH, and OCP needs both.
    static let toolPath = Bundle.main.object(forInfoDictionaryKey: "GrootToolPath") as? String
        ?? "/usr/bin:/bin:/usr/sbin:/sbin"

    struct Output {
        let status: Int32
        let stdout: String
        let stderr: String

        /// The CLI's own one-line error ("groot: ..."), without the prefix.
        var error: String {
            let line = stderr.split(separator: "\n").last.map(String.init) ?? "it failed"
            return line.hasPrefix("groot: ") ? String(line.dropFirst(7)) : line
        }
    }

    /// Runs `groot <args>` off the main thread. `started` gets the process so it
    /// can be interrupted (a new question, Esc). `firstLine` gets the first line
    /// of output as soon as it is printed, on the main thread: `groot ask --json`
    /// prints its result before it starts speaking.
    static func run(
        _ args: [String], started: ((Process) -> Void)? = nil, firstLine: ((String) -> Void)? = nil
    ) async -> Output {
        await withCheckedContinuation { continuation in
            DispatchQueue.global(qos: .userInitiated).async {
                let process = Process()
                process.executableURL = URL(fileURLWithPath: repo + "/.venv/bin/groot")
                process.arguments = args
                process.currentDirectoryURL = URL(fileURLWithPath: repo)
                let out = Pipe()
                let err = Pipe()
                process.standardOutput = out
                process.standardError = err
                process.standardInput = FileHandle.nullDevice
                do {
                    try process.run()
                } catch {
                    continuation.resume(
                        returning: Output(status: -1, stdout: "", stderr: "Groot is not installed in \(repo)"))
                    return
                }
                if let started { DispatchQueue.main.async { started(process) } }
                var stdout = Data()
                var announced = firstLine == nil
                while true {
                    let chunk = out.fileHandleForReading.availableData
                    if chunk.isEmpty { break }
                    stdout.append(chunk)
                    if !announced, let end = stdout.firstIndex(of: UInt8(ascii: "\n")) {
                        announced = true
                        let line = String(decoding: stdout[..<end], as: UTF8.self)
                        DispatchQueue.main.async { firstLine?(line) }
                    }
                }
                let stderr = err.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                continuation.resume(
                    returning: Output(
                        status: process.terminationStatus,
                        stdout: String(decoding: stdout, as: UTF8.self),
                        stderr: String(decoding: stderr, as: UTF8.self)))
            }
        }
    }
}

/// Speaks the helper's own short messages (errors, "didn't catch that").
func say(_ text: String) {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/say")
    let input = Pipe()
    process.standardInput = input
    guard (try? process.run()) != nil else { return }
    input.fileHandleForWriting.write(Data(text.utf8))
    try? input.fileHandleForWriting.close()
}

func chime(_ name: String) {
    NSSound(named: NSSound.Name(name))?.play()
}

struct HelperError: Error, CustomStringConvertible {
    let description: String
    init(_ description: String) { self.description = description }
}

struct ClientSettings: Decodable {
    let voiceLocale: String
    let serviceHealthUrl: String
    let startService: Bool
    let ocpHealthUrl: String?
    let logDir: String
    let tmpDir: String

    enum CodingKeys: String, CodingKey {
        case voiceLocale = "voice_locale"
        case serviceHealthUrl = "service_health_url"
        case startService = "start_service"
        case ocpHealthUrl = "ocp_health_url"
        case logDir = "log_dir"
        case tmpDir = "tmp_dir"
    }
}

/// What `groot ask --json` prints: the answer, proposals and anything for the
/// helper to do on this Mac.
struct Reply: Decodable {
    struct ClientAction: Decodable {
        let kind: String
        let text: String
    }

    let answer: String
    let proposals: [Proposal]
    let clientActions: [ClientAction]

    enum CodingKeys: String, CodingKey {
        case answer, proposals
        case clientActions = "client_actions"
    }

    var fill: String? { clientActions.first { $0.kind == "fill" }?.text }
}

struct Proposal: Decodable {
    let id: String
    let tool: String
    let permission: String
    let arguments: [String: JSONValue]

    var details: String {
        let lines = arguments.keys.sorted().map { "\($0): \(arguments[$0]!.text)" }
        return (["\(tool) (\(permission))"] + lines).joined(separator: "\n")
    }
}

/// Arguments are shown, never interpreted, so any JSON value becomes text.
enum JSONValue: Decodable {
    case text(String)

    var text: String {
        switch self { case .text(let value): value }
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if let value = try? container.decode(String.self) {
            self = .text(value)
        } else if let value = try? container.decode(Double.self) {
            self = .text(value == value.rounded() ? String(Int(value)) : String(value))
        } else if let value = try? container.decode(Bool.self) {
            self = .text(String(value))
        } else if let value = try? container.decode([JSONValue].self) {
            self = .text(value.map(\.text).joined(separator: ", "))
        } else {
            self = .text("(not shown)")
        }
    }
}
