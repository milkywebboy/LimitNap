import AppKit

/// Draw over the template moon so AppKit still handles its tint and the count.
@MainActor final class StatusBadge: NSView {
    func update(on button: NSStatusBarButton, visible: Bool) {
        guard visible else {
            removeFromSuperview()
            return
        }
        if superview !== button {
            setAccessibilityElement(false)
            autoresizingMask = [.width, .height]
            button.addSubview(self)
        }
        frame = button.bounds
        needsDisplay = true
    }

    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    override func draw(_ dirtyRect: NSRect) {
        guard let button = superview as? NSStatusBarButton,
              let rect = button.cell?.imageRect(forBounds: button.bounds),
              !rect.isEmpty else { return }
        let moon = convert(rect, from: button)
        let badge = NSRect(x: moon.maxX - 8, y: moon.maxY - 8, width: 8, height: 8)
        NSColor.white.setFill()
        NSBezierPath(ovalIn: badge).fill()
        NSColor(srgbRed: 1, green: 0.19, blue: 0.23, alpha: 1).setFill()
        NSBezierPath(ovalIn: badge.insetBy(dx: 1, dy: 1)).fill()
    }
}
