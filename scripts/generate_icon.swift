#!/usr/bin/env swift
import AppKit
import Foundation

guard CommandLine.arguments.count >= 2 else {
    fputs("Usage: generate_icon.swift <output.iconset>\n", stderr)
    exit(1)
}

let iconsetPath = CommandLine.arguments[1]
let fm = FileManager.default
try? fm.removeItem(atPath: iconsetPath)
try fm.createDirectory(atPath: iconsetPath, withIntermediateDirectories: true)

func renderIcon(size: Int) -> Data {
    let s = CGFloat(size)
    let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: size,
        pixelsHigh: size,
        bitsPerSample: 8,
        samplesPerPixel: 4,
        hasAlpha: true,
        isPlanar: false,
        colorSpaceName: .deviceRGB,
        bytesPerRow: 0,
        bitsPerPixel: 0
    )!
    rep.size = NSSize(width: s, height: s)

    NSGraphicsContext.saveGraphicsState()
    let ctx = NSGraphicsContext(bitmapImageRep: rep)!
    NSGraphicsContext.current = ctx
    let cg = ctx.cgContext

    cg.setAllowsAntialiasing(true)
    cg.setShouldAntialias(true)

    let pad = s * 0.095
    let rect = CGRect(x: pad, y: pad, width: s - pad * 2, height: s - pad * 2)
    let radius = rect.width * 0.225
    let bgPath = CGPath(roundedRect: rect, cornerWidth: radius, cornerHeight: radius, transform: nil)

    cg.saveGState()
    cg.setShadow(offset: CGSize(width: 0, height: -s * 0.018), blur: s * 0.035, color: NSColor.black.withAlphaComponent(0.24).cgColor)
    cg.addPath(bgPath)
    cg.setFillColor(NSColor(calibratedRed: 0.06, green: 0.52, blue: 0.46, alpha: 1.0).cgColor)
    cg.fillPath()
    cg.restoreGState()

    cg.saveGState()
    cg.addPath(bgPath)
    cg.clip()

    let colors = [
        NSColor(calibratedRed: 0.11, green: 0.72, blue: 0.62, alpha: 1.0).cgColor,
        NSColor(calibratedRed: 0.04, green: 0.44, blue: 0.39, alpha: 1.0).cgColor
    ] as CFArray
    let grad = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: colors, locations: [0.0, 1.0])!
    cg.drawLinearGradient(
        grad,
        start: CGPoint(x: s / 2, y: rect.maxY),
        end: CGPoint(x: s / 2, y: rect.minY),
        options: []
    )

    let sheenRect = CGRect(x: rect.minX, y: rect.midY, width: rect.width, height: rect.height * 0.5)
    let sheenColors = [
        NSColor.white.withAlphaComponent(0.14).cgColor,
        NSColor.white.withAlphaComponent(0.0).cgColor
    ] as CFArray
    let sheen = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: sheenColors, locations: [0.0, 1.0])!
    cg.drawLinearGradient(
        sheen,
        start: CGPoint(x: s / 2, y: rect.maxY),
        end: CGPoint(x: s / 2, y: sheenRect.minY),
        options: []
    )
    cg.restoreGState()

    let cardW = rect.width * 0.56
    let cardH = rect.height * 0.62
    let cardRect = CGRect(
        x: (s - cardW) / 2,
        y: (s - cardH) / 2 - s * 0.01,
        width: cardW,
        height: cardH
    )
    let cardPath = CGPath(roundedRect: cardRect, cornerWidth: cardW * 0.14, cornerHeight: cardW * 0.14, transform: nil)

    cg.saveGState()
    cg.setShadow(offset: CGSize(width: 0, height: -s * 0.015), blur: s * 0.03, color: NSColor.black.withAlphaComponent(0.18).cgColor)
    cg.addPath(cardPath)
    cg.setFillColor(NSColor.white.withAlphaComponent(0.97).cgColor)
    cg.fillPath()
    cg.restoreGState()

    let lineX = cardRect.minX + cardW * 0.16
    let lineH = max(1.5, s * 0.022)
    let lineWidths: [CGFloat] = [0.68, 0.52, 0.62]
    let startY = cardRect.maxY - cardH * 0.24
    let stepY = cardH * 0.15

    for (idx, wFrac) in lineWidths.enumerated() {
        let ly = startY - CGFloat(idx) * stepY
        let lRect = CGRect(x: lineX, y: ly, width: cardW * wFrac, height: lineH)
        let lPath = CGPath(roundedRect: lRect, cornerWidth: lineH / 2, cornerHeight: lineH / 2, transform: nil)
        cg.addPath(lPath)
        let alpha: CGFloat = idx == 0 ? 0.82 : 0.30
        cg.setFillColor(NSColor(calibratedRed: 0.05, green: 0.48, blue: 0.42, alpha: alpha).cgColor)
        cg.fillPath()
    }

    let arrowCenter = CGPoint(x: cardRect.maxX - cardW * 0.22, y: cardRect.minY + cardH * 0.21)
    let arrowR = cardW * 0.135
    let strokeW = max(1.5, s * 0.025)
    cg.setStrokeColor(NSColor(calibratedRed: 0.05, green: 0.50, blue: 0.44, alpha: 0.95).cgColor)
    cg.setLineWidth(strokeW)
    cg.setLineCap(.round)
    cg.setLineJoin(.round)

    cg.move(to: CGPoint(x: arrowCenter.x, y: arrowCenter.y - arrowR * 0.85))
    cg.addLine(to: CGPoint(x: arrowCenter.x, y: arrowCenter.y + arrowR * 0.85))
    cg.strokePath()

    cg.move(to: CGPoint(x: arrowCenter.x - arrowR * 0.65, y: arrowCenter.y + arrowR * 0.2))
    cg.addLine(to: CGPoint(x: arrowCenter.x, y: arrowCenter.y + arrowR * 0.88))
    cg.addLine(to: CGPoint(x: arrowCenter.x + arrowR * 0.65, y: arrowCenter.y + arrowR * 0.2))
    cg.strokePath()

    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])!
}

let sizes: [(String, Int)] = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024)
]

for (filename, px) in sizes {
    let data = renderIcon(size: px)
    let outURL = URL(fileURLWithPath: iconsetPath).appendingPathComponent(filename)
    try data.write(to: outURL)
}
