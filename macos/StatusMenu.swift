import AppKit

@MainActor @objc protocol StatusMenuActions: AnyObject {
    func openSettings(_ sender: NSMenuItem)
    func checkForUpdates(_ sender: NSMenuItem)
}

enum StatusMenu {
    static func isSecondary(_ type: NSEvent.EventType, modifiers: NSEvent.ModifierFlags) -> Bool {
        type == .rightMouseUp || (type == .leftMouseUp && modifiers.contains(.control))
    }

    @MainActor static func make(target: StatusMenuActions) -> NSMenu {
        let menu = NSMenu()
        menu.addItem(withTitle: tr("Open Settings", "設定を開く"),
                     action: #selector(StatusMenuActions.openSettings(_:)), keyEquivalent: "").target = target
        menu.addItem(withTitle: tr("Check for Updates", "アップデートを確認"),
                     action: #selector(StatusMenuActions.checkForUpdates(_:)), keyEquivalent: "").target = target
        menu.addItem(withTitle: tr("Quit", "終了"),
                     action: #selector(NSApplication.terminate(_:)), keyEquivalent: "").target = NSApp
        return menu
    }
}
