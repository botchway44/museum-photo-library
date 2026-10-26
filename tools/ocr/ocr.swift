// Local OCR via Apple Vision. Images never leave this machine: no network code here.
// usage: ocr <image> [<image> ...]   -> one JSON object per line (JSONL) on stdout:
//   {"path":..,"width":W,"height":H,"lines":[{"text":..,"confidence":c,"box":[x,y,w,h]}]}
// box is in image pixels, top-left origin. Input must already be EXIF-oriented (no orientation applied).
import Foundation
import Vision
import ImageIO
import CoreGraphics

func emit(_ obj: [String: Any]) {
    if let data = try? JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys]),
       let s = String(data: data, encoding: .utf8) {
        print(s)
        fflush(stdout)
    }
}

func recognize(_ path: String) {
    let url = URL(fileURLWithPath: path) as CFURL
    guard let src = CGImageSourceCreateWithURL(url, nil),
          let img = CGImageSourceCreateImageAtIndex(src, 0, nil) else {
        emit(["path": path, "error": "cannot decode image"])
        return
    }
    let w = Double(img.width), h = Double(img.height)
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = true
    req.automaticallyDetectsLanguage = false
    req.recognitionLanguages = ["en-US"]
    req.minimumTextHeight = 0
    let handler = VNImageRequestHandler(cgImage: img, options: [:])
    do {
        try handler.perform([req])
    } catch {
        emit(["path": path, "error": "vision failed: \(error)"])
        return
    }
    var lines: [[String: Any]] = []
    for obs in (req.results ?? []) {
        guard let cand = obs.topCandidates(1).first else { continue }
        let b = obs.boundingBox  // normalised, bottom-left origin
        let x = b.origin.x * w, bw = b.size.width * w
        let bh = b.size.height * h
        let y = (1.0 - b.origin.y - b.size.height) * h
        lines.append(["text": cand.string, "confidence": Double(cand.confidence),
                      "box": [x.rounded(), y.rounded(), bw.rounded(), bh.rounded()]])
    }
    emit(["path": path, "width": Int(w), "height": Int(h), "lines": lines])
}

let args = Array(CommandLine.arguments.dropFirst())
if args.isEmpty {
    FileHandle.standardError.write("usage: ocr <image> [...]\n".data(using: .utf8)!)
    exit(2)
}
for p in args { recognize(p) }
