// Files and pictures that go with a typed question: chosen, dropped on the panel or
// pasted into it. Each is copied into Groot's own folder for as long as it takes to ask.
// A picture is made as small as a model looks at, which also leaves out where and with
// what it was taken. The copies go once the question was answered or the panel is closed.

import AppKit
import ImageIO
import SwiftUI
import UniformTypeIdentifiers

/// One of them, ready to send.
struct Attachment: Identifiable, Sendable {
    let id = UUID()
    let name: String
    /// The copy `groot ask --file` reads, alone in a folder of its own.
    let file: URL
    let isPicture: Bool
}

/// Why one can't go along, as the user reads it.
struct AttachmentProblem: Error { let words: String }

@MainActor
final class Attachments: ObservableObject {
    /// As many as the service takes with one question, and how large one may be
    /// (groot.domain.attachments).
    nonisolated static let most = 5
    nonisolated static let largest = 20_000_000

    @Published private(set) var files: [Attachment] = []
    /// Being copied: the question waits for them.
    @Published private(set) var coming = 0
    /// Why some aren't here.
    @Published private(set) var problem = ""
    /// Where the copies go. Nil until the helper has its settings.
    var folder: URL? {
        didSet { if let folder, folder != oldValue { AttachmentFiles.sweep(folder) } }
    }

    /// Whether one more fits.
    var hasRoom: Bool { files.count + coming < Self.most }

    /// The question, or what goes with it when nothing was typed.
    func named(_ question: String, _ files: [Attachment]) -> String {
        question.isEmpty ? files.map(\.name).joined(separator: ", ") : question
    }

    func add(_ urls: [URL]) {
        problem = ""
        for url in urls { take { try AttachmentFiles.copy(url, into: $0) } }
    }

    /// A picture that is no file yet, such as a screenshot on the clipboard.
    func add(picture data: Data) {
        problem = ""
        take { try AttachmentFiles.copy(picture: data, into: $0) }
    }

    private func take(_ copy: @escaping @Sendable (URL) throws -> Attachment) {
        guard let folder else { return }
        guard hasRoom else { return say("At most \(Self.most) files go with one question.") }
        coming += 1
        let round = self.round
        Task {
            let result = await Task.detached { Result { try copy(folder) } }.value
            guard round == self.round else {
                // The panel was closed meanwhile.
                if case .success(let file) = result { AttachmentFiles.discard([file]) }
                return
            }
            coming -= 1
            switch result {
            case .success(let file): files.append(file)
            case .failure(let error):
                say((error as? AttachmentProblem)?.words ?? "That file couldn't be read.")
            }
        }
    }

    private func say(_ why: String) {
        if !problem.contains(why) { problem += (problem.isEmpty ? "" : "\n") + why }
    }

    /// Counts the questions, so a copy that comes late isn't added to the next one.
    private var round = 0

    func remove(_ file: Attachment) {
        files.removeAll { $0.id == file.id }
        AttachmentFiles.discard([file])
    }

    /// The files for the question being asked: whoever takes them discards them.
    func hand() -> [Attachment] {
        defer { reset() }
        return files
    }

    /// Gives them back, when the question couldn't be asked.
    func giveBack(_ handed: [Attachment]) {
        guard files.isEmpty, coming == 0 else { return AttachmentFiles.discard(handed) }
        files = handed
    }

    func clear() {
        AttachmentFiles.discard(files)
        reset()
    }

    private func reset() {
        round += 1
        files = []
        coming = 0
        problem = ""
    }
}

/// The copies on disk: readable by the user alone, each in a folder of its own so it
/// keeps its name.
enum AttachmentFiles {
    private static let prefix = "attached-"

    static func copy(_ source: URL, into folder: URL) throws -> Attachment {
        let name = source.lastPathComponent, source = source.resolvingSymlinksInPath()
        let about = try? source.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey, .contentTypeKey])
        guard let about else { throw AttachmentProblem(words: "“\(name)” couldn't be read.") }
        guard about.isRegularFile == true else {
            throw AttachmentProblem(words: "“\(name)” is a folder. Add the files in it.")
        }
        if about.contentType?.conforms(to: .image) == true,
            let found = CGImageSourceCreateWithURL(source as CFURL, nil), let small = small(found)
        {
            return try write(small, as: pictureName(name), isPicture: true, into: folder)
        }
        guard let size = about.fileSize, size <= Attachments.largest else {
            throw AttachmentProblem(words: "“\(name)” is too large: \(Attachments.largest / 1_000_000) MB at most.")
        }
        guard size > 0 else { throw AttachmentProblem(words: "“\(name)” is empty.") }
        guard let data = try? Data(contentsOf: source) else {
            throw AttachmentProblem(words: "“\(name)” couldn't be read.")
        }
        return try write(data, as: name, isPicture: false, into: folder)
    }

    static func copy(picture data: Data, into folder: URL) throws -> Attachment {
        guard let found = CGImageSourceCreateWithData(data as CFData, nil), let small = small(found) else {
            throw AttachmentProblem(words: "That picture couldn't be read.")
        }
        return try write(small, as: "Picture.jpg", isPicture: true, into: folder)
    }

    /// "IMG_0042.HEIC" is sent as "IMG_0042.jpg", which is what it then is.
    static func pictureName(_ name: String) -> String {
        "\((name as NSString).deletingPathExtension).jpg"
    }

    /// The first picture in it as a JPEG, upright, its longest edge no longer than a model
    /// looks at, on white where it was transparent.
    private static func small(_ source: CGImageSource) -> Data? {
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: Int(ScreenGrab.longestEdge),
        ]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary),
            let space = CGColorSpace(name: CGColorSpace.sRGB),
            let page = CGContext(
                data: nil, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
        else { return nil }
        let whole = CGRect(x: 0, y: 0, width: image.width, height: image.height)
        page.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        page.fill(whole)
        page.draw(image, in: whole)
        return page.makeImage().flatMap {
            NSBitmapImageRep(cgImage: $0).representation(using: .jpeg, properties: [.compressionFactor: 0.85])
        }
    }

    private static func write(_ data: Data, as name: String, isPicture: Bool, into folder: URL) throws -> Attachment {
        let manager = FileManager.default
        let own = folder.appendingPathComponent(prefix + UUID().uuidString, isDirectory: true)
        let file = own.appendingPathComponent(name)
        do {
            try manager.createDirectory(
                at: own, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        } catch { throw AttachmentProblem(words: "“\(name)” couldn't be copied.") }
        guard manager.createFile(atPath: file.path, contents: data, attributes: [.posixPermissions: 0o600]) else {
            try? manager.removeItem(at: own)
            throw AttachmentProblem(words: "“\(name)” couldn't be copied.")
        }
        return Attachment(name: name, file: file, isPicture: isPicture)
    }

    static func discard(_ files: [Attachment]) {
        for file in files { try? FileManager.default.removeItem(at: file.file.deletingLastPathComponent()) }
    }

    /// What a helper that quit in the middle of a question left behind.
    static func sweep(_ folder: URL) {
        let found = (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        for left in found where left.lastPathComponent.hasPrefix(prefix) {
            try? FileManager.default.removeItem(at: left)
        }
    }
}

/// What the clipboard holds that can go with a question. Read only when the user pastes.
enum Pasted {
    case files([URL])
    case picture(Data)

    init?(_ board: NSPasteboard) {
        let urls = board.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL]
        if let urls, !urls.isEmpty {
            self = .files(urls)
        } else if board.string(forType: .string) == nil, let data = board.data(forType: .png) ?? board.data(forType: .tiff) {
            // Text copied from a page or a table may come with a picture of itself: it is text.
            self = .picture(data)
        } else {
            return nil
        }
    }
}

/// What goes along with the question, under its field.
struct AttachmentRow: View {
    @ObservedObject var attachments: Attachments

    var body: some View {
        if !attachments.files.isEmpty || attachments.coming > 0 || !attachments.problem.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(attachments.files) { file in
                    HStack(spacing: 8) {
                        Image(systemName: file.isPicture ? "photo" : "doc.text")
                            .foregroundStyle(Palette.accent)
                            .frame(width: 18)
                        Text(file.name).font(Typeface.detail).lineLimit(1).truncationMode(.middle)
                        IconButton(symbol: "xmark", help: "Remove") { attachments.remove(file) }
                            .accessibilityLabel("Remove \(file.name)")
                    }
                }
                if attachments.coming > 0 { ProgressView().controlSize(.small) }
                if !attachments.problem.isEmpty {
                    Label(attachments.problem, systemImage: "exclamationmark.circle")
                        .font(Typeface.detail)
                        .foregroundStyle(Palette.problem)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, Metrics.gutter)
            .padding(.bottom, 12)
        }
    }
}

enum AttachmentTests {
    /// Part of `Groot --self-test`.
    static func run() -> Bool {
        let manager = FileManager.default
        let folder = manager.temporaryDirectory.appendingPathComponent("groot-\(UUID().uuidString)", isDirectory: true)
        try? manager.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? manager.removeItem(at: folder) }
        func made(_ name: String, _ data: Data) -> URL {
            let file = folder.appendingPathComponent(name)
            manager.createFile(atPath: file.path, contents: data)
            return file
        }
        func refusal(_ url: URL) -> String {
            do {
                _ = try AttachmentFiles.copy(url, into: folder)
                return ""
            } catch { return (error as? AttachmentProblem)?.words ?? "?" }
        }
        /// A clear picture, as a PNG.
        func clear(_ width: Int, _ height: Int) -> Data {
            NSBitmapImageRep(
                bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height, bitsPerSample: 8, samplesPerPixel: 4,
                hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)?
                .representation(using: .png, properties: [:]) ?? Data()
        }
        let notes = try? AttachmentFiles.copy(made("notes.md", Data("hello".utf8)), into: folder)
        let photo = try? AttachmentFiles.copy(made("IMG_1.png", clear(3000, 1500)), into: folder)
        let little = try? AttachmentFiles.copy(picture: clear(20, 10), into: folder)
        let shrunk = photo.flatMap { try? Data(contentsOf: $0.file) }.flatMap(NSBitmapImageRep.init(data:))
        let same = little.flatMap { try? Data(contentsOf: $0.file) }.flatMap(NSBitmapImageRep.init(data:))
        let mode = notes.flatMap { try? manager.attributesOfItem(atPath: $0.file.path)[.posixPermissions] as? Int }
        let large = made("film.mov", Data())
        try? FileHandle(forWritingTo: large).truncate(atOffset: UInt64(Attachments.largest + 1))
        var checks = [
            ("a file keeps its name and its words", notes?.name == "notes.md"
                && notes.flatMap { try? String(contentsOf: $0.file, encoding: .utf8) } == "hello"),
            ("only the user can read a copy", mode == 0o600),
            ("a picture is sent as a JPEG", photo?.name == "IMG_1.jpg" && photo?.isPicture == true),
            ("a large picture is made smaller", shrunk?.pixelsWide == 1568 && shrunk?.pixelsHigh == 784),
            ("a small one isn't made larger", same?.pixelsWide == 20),
            ("what was transparent is white", (shrunk?.colorAt(x: 5, y: 5)?.usingColorSpace(.sRGB)?.redComponent ?? 0) > 0.98),
            ("a folder is refused", refusal(folder).contains("is a folder")),
            ("an empty file is refused", refusal(made("empty.txt", Data())).contains("is empty")),
            ("a large file is refused", refusal(large).contains("too large: 20 MB")),
            ("a file that is gone is refused", refusal(folder.appendingPathComponent("gone")).contains("couldn't be read")),
            ("a picture that is none is a file", (try? AttachmentFiles.copy(made("odd.png", Data("x".utf8)), into: folder))?.isPicture == false),
        ]
        if let notes { AttachmentFiles.discard([notes]) }
        checks.append(("a copy goes with its folder", notes.map { !manager.fileExists(atPath: $0.file.deletingLastPathComponent().path) } == true))
        AttachmentFiles.sweep(folder)
        checks.append(("what was left behind goes", photo.map { !manager.fileExists(atPath: $0.file.path) } == true))
        for (name, ok) in checks { print("\(ok ? "ok  " : "FAIL") attachments: \(name)") }
        return checks.allSatisfy { $0.1 }
    }
}
