import SwiftUI
import AppKit

let args = CommandLine.arguments
let application = NSApplication.shared
if args.count == 3 && args[1] == "--icon" {
    try buildIcons(URL(fileURLWithPath:args[2]))
    exit(0)
}

@MainActor final class Delegate: NSObject, NSApplicationDelegate, StatusMenuActions {
    private let updater = UpdateCheck()
    private let badge = StatusBadge()
    let model = PanelModel(demo: args.contains("--demo") || args.contains("--preview"))
    let popover = NSPopover()
    var item: NSStatusItem!

    func applicationDidFinishLaunching(_ notification: Notification) {
        let panel = Panel(model:model)
        let host = NSHostingController(rootView:panel)
        host.view.frame = NSRect(origin: .zero, size: Panel.size)
        if let i = args.firstIndex(of: "--preview"), i + 1 < args.count {
            let window = NSWindow(contentRect:host.view.frame, styleMask:.borderless,backing:.buffered,defer:false)
            window.appearance = NSAppearance(named:args.contains("--dark") ? .darkAqua : .aqua)
            window.contentViewController = host
            DispatchQueue.main.asyncAfter(deadline:.now()+0.5) {
                let v = host.view
                v.layoutSubtreeIfNeeded()
                let b = v.bitmapImageRepForCachingDisplay(in:v.bounds)!
                v.cacheDisplay(in:v.bounds,to:b)
                try! b.representation(using:.png,properties:[:])!.write(to:URL(fileURLWithPath:args[i+1]))
                window.orderOut(nil)
                NSApp.terminate(nil)
            }
            return
        }
        item = NSStatusBar.system.statusItem(withLength:NSStatusItem.variableLength)
        item.button?.image = emblem(18,template:true)
        item.button?.target = self
        item.button?.action = #selector(statusClick(_:))
        item.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
        item.button?.imagePosition = .imageLeading
        popover.behavior = .transient
        popover.contentViewController = host
        popover.contentSize = Panel.size
        model.didUpdate = { [weak self] in self?.showCount() }
        showCount()
        if !model.demo { model.send("poll") }
        if args.contains("--show") { toggle() }
    }

    func applicationShouldHandleReopen(_ sender:NSApplication,hasVisibleWindows flag:Bool) -> Bool {
        if !popover.isShown && item != nil { toggle() }
        return true
    }

    func showCount() {
        let count = model.count
        item.button?.title = count > 0 ? " \(count)" : ""
        if let button = item.button { badge.update(on: button, visible: model.hasUnreadReviews) }
        item.button?.toolTip = "LimitNap · \(count) " + tr("pending", "再開待ち")
            + (model.hasUnreadReviews ? tr(" · Resume failed", " · 再開失敗・要確認") : "")
    }

    @MainActor @objc private func statusClick(_ button: NSStatusBarButton) {
        model.markBadgeSeen()
        guard let event = NSApp.currentEvent,
              StatusMenu.isSecondary(event.type, modifiers: event.modifierFlags) else {
            toggle()
            return
        }
        if popover.isShown { popover.performClose(nil) }
        // Assigning item.menu would also intercept normal clicks.
        let menu = StatusMenu.make(target: self)
        let bottom = button.isFlipped ? button.bounds.maxY : button.bounds.minY
        button.highlight(true)
        defer { button.highlight(false) }
        menu.popUp(positioning: nil, at: NSPoint(x: button.bounds.minX, y: bottom), in: button)
    }

    func openSettings(_ sender: NSMenuItem) {
        // Wait for AppKit to close the menu before presenting a transient popover.
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            self.model.openSettings()
            if !self.popover.isShown { self.toggle() }
        }
    }

    func checkForUpdates(_ sender: NSMenuItem) {
        updater.check()
    }

    private func toggle() {
        guard let button = item.button else { return }
        if popover.isShown { popover.performClose(nil) }
        else {
            NSApp.activate(ignoringOtherApps:true)
            popover.show(relativeTo:button.bounds, of:button, preferredEdge:.minY)
            if !model.busy && !model.demo && Date().timeIntervalSince1970 - (model.lastCheck ?? 0) > 20 {
                model.send("poll")
            }
        }
    }
}
let delegate = MainActor.assumeIsolated { Delegate() }
application.delegate = delegate
application.setActivationPolicy(.accessory)
application.run()
