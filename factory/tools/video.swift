// Demo-video renderer (offline). Snapshots the REAL generated app in a WKWebView (file:// only, non-persistent storage),
// composites captions, and encodes an H.264 MP4 with AVAssetWriter. No audio track. No network.
// usage: video render spec.json | video probe file.mp4
import Cocoa
import WebKit
import AVFoundation

struct Scene: Decodable { let js: String; let caption: String; let seconds: Double }
struct Spec: Decodable { let html: String; let readDir: String; let out: String; let thumb: String; let title: String; let scenes: [Scene] }

let W = 1080, H = 1920, FPS: Int32 = 30

func fail(_ m: String) -> Never { FileHandle.standardError.write((m + "\n").data(using: .utf8)!); exit(2) }

func compose(snapshot: CGImage?, caption: String, title: String) -> CGImage {
    let cs = CGColorSpaceCreateDeviceRGB()
    let ctx = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: 0, space: cs,
                        bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue)!
    ctx.setFillColor(NSColor.white.cgColor); ctx.fill(CGRect(x: 0, y: 0, width: W, height: H))
    if let s = snapshot { ctx.draw(s, in: CGRect(x: 0, y: 260, width: W, height: H - 260 - 120)) }
    ctx.setFillColor(NSColor(calibratedWhite: 0.1, alpha: 1).cgColor); ctx.fill(CGRect(x: 0, y: 0, width: W, height: 260))
    ctx.setFillColor(NSColor(calibratedRed: 0.95, green: 0.8, blue: 0.2, alpha: 1).cgColor); ctx.fill(CGRect(x: 0, y: H - 120, width: W, height: 120))
    let g = NSGraphicsContext(cgContext: ctx, flipped: false)
    NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = g
    let p = NSMutableParagraphStyle(); p.alignment = .center; p.lineBreakMode = .byWordWrapping
    (caption as NSString).draw(in: CGRect(x: 40, y: 30, width: W - 80, height: 200),
        withAttributes: [.font: NSFont.systemFont(ofSize: 54, weight: .semibold), .foregroundColor: NSColor.white, .paragraphStyle: p])
    ("MOCK DEMO - synthetic data - not published - " + title as NSString).draw(in: CGRect(x: 20, y: H - 90, width: W - 40, height: 70),
        withAttributes: [.font: NSFont.systemFont(ofSize: 34, weight: .bold), .foregroundColor: NSColor.black, .paragraphStyle: p])
    NSGraphicsContext.restoreGraphicsState()
    return ctx.makeImage()!
}

func pixelBuffer(_ img: CGImage) -> CVPixelBuffer {
    var pb: CVPixelBuffer?
    CVPixelBufferCreate(nil, W, H, kCVPixelFormatType_32ARGB, [kCVPixelBufferCGImageCompatibilityKey: true] as CFDictionary, &pb)
    let buf = pb!
    CVPixelBufferLockBaseAddress(buf, [])
    let c = CGContext(data: CVPixelBufferGetBaseAddress(buf), width: W, height: H, bitsPerComponent: 8,
                      bytesPerRow: CVPixelBufferGetBytesPerRow(buf), space: CGColorSpaceCreateDeviceRGB(),
                      bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue)!
    c.draw(img, in: CGRect(x: 0, y: 0, width: W, height: H))
    CVPixelBufferUnlockBaseAddress(buf, [])
    return buf
}

func encode(frames: [(CGImage, Double)], to path: String) {
    try? FileManager.default.removeItem(atPath: path)
    let w = try! AVAssetWriter(outputURL: URL(fileURLWithPath: path), fileType: .mp4)
    let inp = AVAssetWriterInput(mediaType: .video, outputSettings: [AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: W, AVVideoHeightKey: H,
        AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 2_500_000]])
    let ad = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: inp, sourcePixelBufferAttributes:
        [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32ARGB, kCVPixelBufferWidthKey as String: W, kCVPixelBufferHeightKey as String: H])
    w.add(inp); w.startWriting(); w.startSession(atSourceTime: .zero)
    var n: Int64 = 0
    for (img, secs) in frames {
        let buf = pixelBuffer(img)
        for _ in 0..<Int(secs * Double(FPS)) {
            while !inp.isReadyForMoreMediaData { Thread.sleep(forTimeInterval: 0.002) }
            ad.append(buf, withPresentationTime: CMTime(value: n, timescale: FPS)); n += 1
        }
    }
    inp.markAsFinished()
    let sem = DispatchSemaphore(value: 0); w.finishWriting { sem.signal() }; sem.wait()
    if w.status != .completed { fail("encode failed: \(String(describing: w.error))") }
}

final class Renderer: NSObject, WKNavigationDelegate {
    let spec: Spec; let web: WKWebView; let win: NSWindow; var frames: [(CGImage, Double)] = []
    init(_ s: Spec) {
        spec = s
        let cfg = WKWebViewConfiguration(); cfg.websiteDataStore = .nonPersistent()
        web = WKWebView(frame: CGRect(x: 0, y: 0, width: 540, height: 1080 * 540 / 1080 * 960 / 540 / 1), configuration: cfg)
        web.frame = CGRect(x: 0, y: 0, width: 540, height: 762)
        win = NSWindow(contentRect: CGRect(x: -3000, y: 0, width: 540, height: 762), styleMask: [.borderless], backing: .buffered, defer: false)
        win.contentView = web
        super.init(); web.navigationDelegate = self
    }
    func start() {
        win.orderBack(nil)
        web.loadFileURL(URL(fileURLWithPath: spec.html), allowingReadAccessTo: URL(fileURLWithPath: spec.readDir))
    }
    func webView(_ w: WKWebView, didFinish n: WKNavigation!) { scene(0) }
    func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) { fail("load failed \(e)") }
    func scene(_ i: Int) {
        if i >= spec.scenes.count { finish(); return }
        let sc = spec.scenes[i]
        web.evaluateJavaScript(sc.js) { _, err in
            if let err = err { fail("scene \(i) js error: \(err)") }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
                let c = WKSnapshotConfiguration(); c.snapshotWidth = NSNumber(value: 1080)
                self.web.takeSnapshot(with: c) { img, err in
                    guard let img = img, let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { fail("snapshot failed \(String(describing: err))") }
                    self.frames.append((compose(snapshot: cg, caption: sc.caption, title: self.spec.title), sc.seconds))
                    self.scene(i + 1)
                }
            }
        }
    }
    func finish() {
        encode(frames: frames, to: spec.out)
        let png = NSBitmapImageRep(cgImage: frames[frames.count > 1 ? 1 : 0].0).representation(using: .png, properties: [:])!
        try! png.write(to: URL(fileURLWithPath: spec.thumb))
        print("{\"ok\":true,\"scenes\":\(frames.count)}"); exit(0)
    }
}

func probe(_ path: String) {
    let a = AVURLAsset(url: URL(fileURLWithPath: path))
    let v = a.tracks(withMediaType: .video), au = a.tracks(withMediaType: .audio)
    guard let t = v.first else { print("{\"ok\":false,\"error\":\"no video track\"}"); exit(0) }
    let dur = CMTimeGetSeconds(a.duration)
    let gen = AVAssetImageGenerator(asset: a); gen.requestedTimeToleranceBefore = .zero; gen.requestedTimeToleranceAfter = .zero
    var sigs: [String] = [], nonBlank = 0, samples = 0
    var t0 = 0.5
    while t0 < dur {
        if let cg = try? gen.copyCGImage(at: CMTime(seconds: t0, preferredTimescale: 600), actualTime: nil) {
            samples += 1
            let ctx = CGContext(data: nil, width: 54, height: 96, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue)!
            ctx.draw(cg, in: CGRect(x: 0, y: 0, width: 54, height: 96))
            let d = ctx.data!.assumingMemoryBound(to: UInt8.self); let bpr = ctx.bytesPerRow
            var nonWhite = 0, h: UInt64 = 1469598103934665603
            for y in 0..<96 { for x in 0..<54 { let o = y * bpr + x * 4; let s = Int(d[o+1]) + Int(d[o+2]) + Int(d[o+3])
                if s < 720 { nonWhite += 1 }; h = (h ^ UInt64(s / 8)) &* 1099511628211 } }
            if nonWhite > 200 { nonBlank += 1 }
            sigs.append(String(h, radix: 16))
        }
        t0 += 2.0
    }
    let size = (try? FileManager.default.attributesOfItem(atPath: path)[.size] as? Int) ?? 0
    let o: [String: Any] = ["ok": true, "duration": dur, "width": Int(t.naturalSize.width), "height": Int(t.naturalSize.height),
        "fps": Double(t.nominalFrameRate), "audio_tracks": au.count, "bytes": size, "samples": samples, "non_blank_samples": nonBlank,
        "distinct_frames": Set(sigs).count]
    print(String(data: try! JSONSerialization.data(withJSONObject: o), encoding: .utf8)!); exit(0)
}

let args = CommandLine.arguments
if args.count < 3 { fail("usage: video render spec.json | probe file.mp4") }
if args[1] == "probe" { probe(args[2]) }
guard args[1] == "render", let data = FileManager.default.contents(atPath: args[2]),
      let spec = try? JSONDecoder().decode(Spec.self, from: data) else { fail("bad render args") }
let app = NSApplication.shared; app.setActivationPolicy(.accessory)
let r = Renderer(spec)
DispatchQueue.main.async { r.start() }
DispatchQueue.main.asyncAfter(deadline: .now() + 90) { fail("timeout") }
app.run()
