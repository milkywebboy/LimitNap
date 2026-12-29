import AppKit
import SwiftUI

/// Local template images inherit the foreground color of the account tab.
struct ProviderLogo: View {
    let provider: String

    private static let openAI = load("openai")
    private static let claude = load("claude")

    private static func load(_ name: String) -> NSImage? {
        guard let url = Bundle.main.url(forResource: name, withExtension: "svg", subdirectory: "BrandAssets"),
              let image = NSImage(contentsOf: url) else { return nil }
        image.isTemplate = true
        return image
    }

    private var logo: NSImage? {
        switch provider.lowercased() {
        case "codex", "openai": return Self.openAI
        case "claude", "claude-code": return Self.claude
        default: return nil
        }
    }

    var body: some View {
        if let logo {
            Image(nsImage: logo).renderingMode(.template).resizable()
                .scaledToFit().frame(width: 15, height: 15)
                .accessibilityLabel(Text(provider.lowercased().hasPrefix("claude") ? "Claude Code" : "OpenAI Codex"))
        }
    }
}
