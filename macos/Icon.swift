import AppKit

// One crescent and a play glyph, shared by the app and monochrome status item.
func emblem(_ side: CGFloat, template: Bool = false) -> NSImage {
    let image = NSImage(size: NSSize(width: side, height: side), flipped: false) { _ in
        let trans = NSAffineTransform()
        trans.scale(by: side / 100)
        trans.concat()
        let sky = NSColor(srgbRed: 0.18, green: 0.16, blue: 0.39, alpha: 1)
        let mint = NSColor(srgbRed: 0.44, green: 0.96, blue: 0.79, alpha: 1)
        if !template {
            let box = NSBezierPath(roundedRect: NSRect(x: 4, y: 4, width: 92, height: 92),
                                   xRadius: 22, yRadius: 22)
            NSGradient(starting: NSColor(srgbRed: 0.44, green: 0.34, blue: 0.89, alpha: 1),
                       ending: sky)?.draw(in: box, angle: -80)
        } else {
            let zoom = NSAffineTransform()
            zoom.translateX(by: -17, yBy: -17)
            zoom.scale(by: 1.34)
            zoom.concat()
        }
        let path = NSBezierPath()
        path.move(to: NSPoint(x: 43, y: 82))
        path.curve(to: NSPoint(x: 81, y: 36), controlPoint1: NSPoint(x: 28, y: 52),
                   controlPoint2: NSPoint(x: 56, y: 26))
        path.curve(to: NSPoint(x: 18, y: 53), controlPoint1: NSPoint(x: 64, y: 3),
                   controlPoint2: NSPoint(x: 14, y: 16))
        path.curve(to: NSPoint(x: 43, y: 82), controlPoint1: NSPoint(x: 20, y: 68),
                   controlPoint2: NSPoint(x: 30, y: 80))
        (template ? NSColor.black : NSColor.white).setFill()
        path.fill()
        let play = NSBezierPath()
        play.move(to: NSPoint(x: 54,y: 48))
        play.line(to: NSPoint(x: 54, y: 76))
        play.line(to: NSPoint(x: 78, y: 62))
        play.close()
        (template ? NSColor.black : mint).setFill()
        play.fill()
        return true
    }
    image.isTemplate = template
    return image
}

func buildIcons(_ folder: URL) throws {
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    for size in [16,32,128,256,512] {
        for scale in [1,2] {
            let n = size * scale
            let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: n, pixelsHigh: n, bitsPerSample: 8,
                                         samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                         colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
            emblem(CGFloat(n)).draw(at: .zero, from: .zero, operation: .copy, fraction: 1)
            NSGraphicsContext.restoreGraphicsState()
            let suffix = scale == 2 ? "@2x" : ""
            let file = "icon_\(size)x\(size)\(suffix).png"
            try bitmap.representation(using: .png, properties: [:])!.write(to: folder.appendingPathComponent(file))
        }
    }
}
