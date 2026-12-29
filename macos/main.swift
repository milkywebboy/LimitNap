import SwiftUI
import AppKit

let args = CommandLine.arguments
let application = NSApplication.shared
if args.count == 3 && args[1] == "--icon" {
    try buildIcons(URL(fileURLWithPath:args[2]))
    exit(0)
}

final class Delegate: NSObject, NSApplicationDelegate {
    let model = PanelModel(demo: args.contains("--demo") || args.contains("--preview"))
    let popover = NSPopover()
    var item: NSStatusItem!

    func applicationDidFinishLaunching(_ notification: Notification) {
        let panel = Panel(model:model) { NSApp.terminate(nil) }
        let host = NSHostingController(rootView:panel)
        host.view.frame = NSRect(x:0,y:0,width:408,height:566)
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
        item.button?.action = #selector(toggle)
        item.button?.imagePosition = .imageLeading
        popover.behavior = .transient
        popover.contentViewController = host
        popover.contentSize = NSSize(width:408,height:566)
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
        item.button?.toolTip = "LimitNap · \(count) " + tr("pending", "再開待ち")
    }

    @objc func toggle() {
        guard let button = item.button else { return }
        if popover.isShown { popover.performClose(nil) }
        else {
            NSApp.activate(ignoringOtherApps:true)
            popover.show(relativeTo:button.bounds, of:button, preferredEdge:.minY)
            if !model.busy && !model.demo && Date().timeIntervalSince1970 - (model.current?.checked ?? 0) > 20 {
                model.send("poll")
            }
        }
    }
}
let delegate = Delegate()
application.delegate = delegate
application.setActivationPolicy(.accessory)
application.run()
