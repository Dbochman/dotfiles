// Read one private SSID digest from stdin. Only report the match, never radio data.
import CoreWLAN
import CryptoKit
import Foundation

func classify(_ labels: [(String?, Data?)], target: Data, elapsed: TimeInterval) -> String {
    var matches = 0
    var readable = false
    var redacted = false
    for (label, data) in labels {
        guard let name = label, !name.isEmpty, !name.lowercased().contains("redacted"),
              let bytes = data, (1...32).contains(bytes.count), Data(name.utf8) == bytes else {
            redacted = true
            continue
        }
        guard !name.hasPrefix("<"), name.lowercased() != "hidden network" else { continue }
        readable = true
        if Data(SHA256.hash(data: bytes)) == target { matches += 1 }
    }
    // A close repeat took 0.65 s versus ~6.5 s for a full scan. Don't
    // authorize a toggle from a fast miss, an empty scan, or ambiguous data.
    if matches == 1 { return "present" }
    if matches == 0 && readable && !redacted && elapsed >= 2 { return "absent" }
    return "unavailable"
}

#if !OFFLINE_TEST
func observation() -> String {
    let target = FileHandle.standardInput.readDataToEndOfFile()
    guard target.count == SHA256.Digest.byteCount,
          let radio = CWWiFiClient.shared().interface(), radio.powerOn()
    else { return "unavailable" }

    // The scan cache lagged the Epson in both directions in the attended test.
    // Do not join a network, send a directed probe, or look for hidden networks.
    let start = ProcessInfo.processInfo.systemUptime
    guard let networks = try? radio.scanForNetworks(withSSID: nil, includeHidden: false),
          radio.powerOn() else { return "unavailable" }
    return classify(networks.map { ($0.ssid, $0.ssidData) }, target: target,
                    elapsed: ProcessInfo.processInfo.systemUptime - start)
}

print(observation())
#endif
