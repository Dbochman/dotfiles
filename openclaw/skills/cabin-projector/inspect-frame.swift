// Offline measurement of one uncropped Kitchen view on stdin.
// No Nest access, retained media, playback integration or power decisions.
import Foundation
import CoreGraphics
import ImageIO

func reject(_ reason: String) -> Never {
    FileHandle.standardError.write(Data(("Unknown. " + reason + "\n").utf8))
    exit(1)
}

let limit = 16 * 1024 * 1024
let data = FileHandle.standardInput.readData(ofLength: limit + 1)
guard data.count <= limit,
      let source = CGImageSourceCreateWithData(data as CFData, nil),
      let format = CGImageSourceGetType(source) as String?,
      ["public.png", "public.jpeg"].contains(format), CGImageSourceGetCount(source) == 1,
      let info = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
      let width = info[kCGImagePropertyPixelWidth] as? Int,
      let height = info[kCGImagePropertyPixelHeight] as? Int,
      (info[kCGImagePropertyOrientation] as? Int ?? 1) == 1 else {
    reject("Expected one upright Kitchen JPEG or PNG.")
}
guard (1...4096).contains(width), height > 0,
      abs(Double(width) / Double(height) - 16.0 / 9) < 0.03 else {
    reject("Uncalibrated frame geometry \(width) x \(height).")
}
guard let image = CGImageSourceCreateImageAtIndex(source, 0, nil),
      CGImageSourceGetStatusAtIndex(source, 0) == .statusComplete else {
    reject("Incomplete image.")
}

// The reference PNG is 2056 × 1156. Sample the same locations on the
// original pixel grid, without resizing or recompressing the input.
struct Sample {
    let rgb: [Int]
    let highlights: Int
    let pixels: Int
    let maxBlueExcess: Int
    let peakLuma: Int
    let totalLuma: Int
}
func sample(_ left: Int, _ top: Int, _ right: Int, _ bottom: Int) -> Sample {
    func x(_ n: Int) -> Int { (n * width + 1028) / 2056 }
    func y(_ n: Int) -> Int { (n * height + 578) / 1156 }
    let w = x(right) - x(left), h = y(bottom) - y(top)
    guard w > 0, h > 0 else { reject("Frame too small to resolve the samples.") }
    let rect = CGRect(x: x(left), y: y(top), width: w, height: h)
    guard let patch = image.cropping(to: rect),
          let color = CGColorSpace(name: CGColorSpace.sRGB),
          let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8,
                              bytesPerRow: w * 4, space: color,
                              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
          let buffer = ctx.data else { reject("Sample unavailable.") }
    ctx.draw(patch, in: CGRect(x: 0, y: 0, width: w, height: h))
    let bytes = buffer.assumingMemoryBound(to: UInt8.self)
    var sums = [0, 0, 0], count = 0, maxBlueExcess = 0
    var peak = 0, total = 0
    for i in stride(from: 0, to: w * h * 4, by: 4) {
        guard bytes[i + 3] == 255 else { reject("Obscured sample.") }
        let r = Int(bytes[i]), g = Int(bytes[i + 1]), b = Int(bytes[i + 2])
        sums[0] += r
        sums[1] += g
        sums[2] += b
        if min(r, g, b) >= 160 && max(r, g, b) - min(r, g, b) < 70 { count += 1 }
        maxBlueExcess = max(maxBlueExcess, b - max(r, g))
        let luma = (54 * r + 183 * g + 19 * b + 128) / 256
        peak = max(peak, luma)
        total += luma
    }
    let pixels = w * h
    return Sample(rgb: sums.map { ($0 + pixels / 2) / pixels }, highlights: count,
                  pixels: pixels, maxBlueExcess: maxBlueExcess, peakLuma: peak, totalLuma: total)
}

let lens = sample(1093, 617, 1110, 634)
let surround = sample(1086, 611, 1117, 641)
let indicator = sample(1114, 612, 1128, 625)
let wall = sample(532, 609, 572, 675)
let nearby = sample(465, 609, 505, 675)
let difference = zip(wall.rgb, nearby.rgb).map { $0 - $1 }
guard surround.pixels > lens.pixels else { reject("No lens surround.") }
let ambient = (surround.totalLuma - lens.totalLuma) / (surround.pixels - lens.pixels)

// Report measurements for paired on/standby calibration. A single positive
// example cannot establish a cutoff, and a dark wall never proves standby.
let report: [String: Any] = [
    "frame": [width, height], "format": format, "projector_power": "unknown",
    "lens_bright_pixels": lens.highlights, "lens_sample_pixels": lens.pixels,
    "lens_peak_luma": lens.peakLuma, "lens_surround_luma": ambient,
    "surround_bright_pixels": surround.highlights - lens.highlights,
    "indicator_peak_blue_excess": indicator.maxBlueExcess,
    "wall_minus_nearby_rgb": difference
]
let encoded = try JSONSerialization.data(withJSONObject: report, options: [.sortedKeys])
print(String(decoding: encoded, as: UTF8.self))
