// Renders Groot's icon from the buddy's own drawing (Sources/Buddy.swift), so
// the app icon, the repo images and the buddy are the same seedling. Run it
// through make-icon.sh: main.swift <iconset dir> <assets dir>.

import AppKit
import SwiftUI

/// Seconds into the idle animation: eyes open, leaves at rest.
let still = 1.0
let cream = Color(red: 0.97, green: 0.96, blue: 0.90)
let mint = Color(red: 0.84, green: 0.92, blue: 0.80)
let ink = Color(red: 0.18, green: 0.30, blue: 0.20)

/// The macOS icon: the seedling on a rounded tile, on Apple's 1024-point grid
/// (an 824-point tile with a soft shadow).
struct IconTile: View {
    let side: CGFloat

    var body: some View {
        let tile = side * 824 / 1024
        ZStack {
            RoundedRectangle(cornerRadius: tile * 0.2237, style: .continuous)
                .fill(LinearGradient(colors: [cream, mint], startPoint: .top, endPoint: .bottom))
                .frame(width: tile, height: tile)
                .shadow(color: .black.opacity(0.22), radius: side * 0.02, y: side * 0.012)
            Seedling(state: .idle, t: still)
                .scaleEffect(tile * 0.8 / SeedlingView.size)
        }
        .frame(width: side, height: side)
    }
}

/// GitHub's social preview: 1280 by 640.
struct SocialCard: View {
    var body: some View {
        HStack(spacing: 56) {
            IconTile(side: 440)
            VStack(alignment: .leading, spacing: 18) {
                Text("Groot")
                    .font(.system(size: 132, weight: .bold, design: .rounded))
                Text("A personal assistant you reach with a hotkey.\nIt answers through rules you own.")
                    .font(.system(size: 34, weight: .medium, design: .rounded))
                    .lineSpacing(6)
                    .opacity(0.8)
            }
            .foregroundStyle(ink)
        }
        .frame(width: 1280, height: 640)
        .background(LinearGradient(colors: [cream, mint], startPoint: .topLeading, endPoint: .bottomTrailing))
    }
}

@MainActor
func write(_ view: some View, scale: CGFloat, to file: URL) {
    let renderer = ImageRenderer(content: view)
    renderer.scale = scale
    guard let image = renderer.cgImage,
        let data = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])
    else {
        FileHandle.standardError.write(Data("could not render \(file.lastPathComponent)\n".utf8))
        exit(1)
    }
    do {
        try data.write(to: file)
    } catch {
        FileHandle.standardError.write(Data("could not write \(file.path): \(error)\n".utf8))
        exit(1)
    }
}

let arguments = CommandLine.arguments
guard arguments.count == 3 else {
    FileHandle.standardError.write(Data("usage: render <iconset dir> <assets dir>\n".utf8))
    exit(2)
}
let iconset = URL(fileURLWithPath: arguments[1])
let assets = URL(fileURLWithPath: arguments[2])
try? FileManager.default.createDirectory(at: iconset, withIntermediateDirectories: true)
try? FileManager.default.createDirectory(at: assets, withIntermediateDirectories: true)

MainActor.assumeIsolated {
    let icon = IconTile(side: 1024)
    for points in [16, 32, 128, 256, 512] {
        for factor in [1, 2] {
            let name = factor == 1 ? "icon_\(points)x\(points).png" : "icon_\(points)x\(points)@2x.png"
            write(icon, scale: CGFloat(points * factor) / 1024, to: iconset.appendingPathComponent(name))
        }
    }
    write(icon, scale: 1, to: assets.appendingPathComponent("groot-icon.png"))
    write(SocialCard(), scale: 1, to: assets.appendingPathComponent("groot-social.png"))
}
