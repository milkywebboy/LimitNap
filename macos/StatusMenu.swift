import AppKit

enum StatusMenu {
    static func isSecondary(_ type: NSEvent.EventType, modifiers: NSEvent.ModifierFlags) -> Bool {
        type == .rightMouseUp || (type == .leftMouseUp && modifiers.contains(.control))
    }

    @MainActor static func make() -> NSMenu {
        let menu = NSMenu()
        let quit = menu.addItem(withTitle: tr("Quit LimitNap", "LimitNap を終了"),
                                action: #selector(NSApplication.terminate(_:)), keyEquivalent: "")
        quit.target = NSApp
        return menu
    }
}
