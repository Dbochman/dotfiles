// Called by youtube.py after validating the receiver and any supplied YouTube URL.
import AppKit
import ApplicationServices

enum AudioStep { case ready, unverified, openSound, select, wait }

// A selected row can precede the AirPlay handshake. Don't restart it.
func audioStep(rowSelected: Bool?, airplay: Bool, checkOnly: Bool,
               opened: Bool, requested: Bool) -> AudioStep {
    if rowSelected == true && airplay { return .ready }
    if checkOnly { return .unverified }
    if requested { return .wait }
    if rowSelected == nil && !opened { return .openSound }
    if rowSelected == false { return .select }
    return .wait
}

#if !OFFLINE_TEST
func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

@discardableResult
func run(_ path: String, _ arguments: [String]) -> String {
    let task = Process(), output = Pipe()
    task.executableURL = URL(fileURLWithPath: path)
    task.arguments = arguments
    task.standardOutput = output
    do { try task.run() } catch { fail("Could not launch " + path) }
    let data = output.fileHandleForReading.readDataToEndOfFile()
    task.waitUntilExit()
    guard task.terminationStatus == 0 else { fail(path + " failed.") }
    return String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
}

func get(_ el: AXUIElement, _ key: String) -> CFTypeRef? {
    var result: CFTypeRef?
    AXUIElementCopyAttributeValue(el, ("AX" + key) as CFString, &result)
    return result
}
func text(_ el: AXUIElement, _ key: String) -> String { get(el, key) as? String ?? "" }
func items(_ el: AXUIElement, _ key: String = "Children") -> [AXUIElement] {
    get(el, key) as? [AXUIElement] ?? []
}
func app(_ bundle: String) -> NSRunningApplication? {
    NSRunningApplication.runningApplications(withBundleIdentifier: bundle).first
}
func windows(_ process: NSRunningApplication) -> [AXUIElement] {
    items(AXUIElementCreateApplication(process.processIdentifier), "Windows")
}

let args = CommandLine.arguments
guard (args.count == 3 || args.count == 4), args[1] == "Living Room speaker"
    else { fail("Use cabin-projector audio or youtube.") }
let receiver = args[1], check = args.last == "check"
guard AXIsProcessTrusted() else { fail("The Mini desktop's Accessibility controls are unavailable.") }
guard NSScreen.screens.first?.localizedName == "EPSON PJ" else { fail("EPSON PJ must be the main display.") }

// Use only a Sound output row with both the verified receiver name and transport.
func findOutput(_ el: AXUIElement) -> AXUIElement? {
    if text(el, "Role") == "AXOutline" {
        for row in items(el, "Rows") {
            let cells = items(row)
            guard cells.count == 2 else { continue }
            let labels = cells.flatMap { items($0) }.flatMap { items($0) }.map { text($0, "Value") }
            if labels == [receiver, "AirPlay"] { return row }
        }
        return nil
    }
    for child in items(el) {
        if let row = findOutput(child) { return row }
    }
    return nil
}

func soundRow() -> AXUIElement? {
    guard let settings = app("com.apple.systempreferences"),
          let sound = windows(settings).first(where: { text($0, "Title") == "Sound" }) else { return nil }
    return findOutput(sound)
}
func selected(_ row: AXUIElement) -> Bool { get(row, "Selected") as? Bool == true }
func airplay() -> Bool { run("/opt/homebrew/bin/SwitchAudioSource", ["-c", "-t", "output"]) == "AirPlay" }
func connect() -> AXUIElement {
    var opened = false, requested = false, hideSound = false
    let deadline = ProcessInfo.processInfo.systemUptime + 12
    repeat {
        let row = soundRow()
        let active = row.map(selected)
        switch audioStep(rowSelected: active, airplay: active == true && airplay(),
                         checkOnly: check, opened: opened, requested: requested) {
        case .ready:
            if hideSound, let settings = app("com.apple.systempreferences"), settings.isActive,
               let first = windows(settings).first, text(first, "Title") == "Sound" {
                settings.hide()
            }
            if let row { return row }
        case .unverified:
            if active == nil { fail("Cannot verify AMBEO. The AirPlay row must be visible in the Sound pane for --check.") }
            fail("AMBEO AirPlay is not the active output.")
        case .openSound:
            // On the Mini a background launch can leave the output list unloaded.
            hideSound = app("com.apple.systempreferences")?.isActive != true
            run("/usr/bin/open", ["-a", "System Settings", "x-apple.systempreferences:com.apple.Sound-Settings.extension"])
            opened = true
        case .select:
            guard let row, AXUIElementSetAttributeValue(row, kAXSelectedAttribute as CFString, kCFBooleanTrue) == .success
                else { fail("Could not select AMBEO AirPlay.") }
            requested = true
        case .wait:
            break
        }
        Thread.sleep(forTimeInterval: 0.1)
    } while ProcessInfo.processInfo.systemUptime < deadline
    fail("AMBEO AirPlay did not connect.")
}

// A route-only request must never reach the volume or Firefox controls.
if args.count == 3 {
    guard check || args[2] == "prepare" else { fail("Use cabin-projector audio [--check].") }
    _ = connect()
    print("AMBEO AirPlay ready. Playback and volume left alone.")
    exit(0)
}
guard let url = URLComponents(string: args[2]), url.scheme == "https",
      url.host == "www.youtube.com", url.path == "/watch",
      let video = url.queryItems?.first(where: { $0.name == "v" })?.value,
      check || (1...100).contains(Int(args[3]) ?? -1)
      else { fail("Use cabin-projector youtube.") }
let row = connect()
func volume() -> String {
    guard selected(row), airplay() else { fail("The active audio route changed.") }
    return run("/usr/bin/osascript", ["-e", "tell (get volume settings) to return {output volume, output muted}"])
}
if !check {
    guard selected(row), airplay(), let level = Int(args[3]) else { fail("The active audio route changed.") }
    run("/usr/bin/osascript", ["-e", "set volume output volume \(level) without output muted"])
    guard volume() == "\(level), false" else { fail("Could not verify the requested AMBEO volume.") }
}

func target(_ value: String) -> Bool {
    guard let page = URLComponents(string: value) else { return false }
    return page.scheme == "https" && page.host == "www.youtube.com" && page.path == "/watch" &&
        page.queryItems?.first(where: { $0.name == "v" })?.value == video
}

// Inspect only the front Firefox page. Skip browser chrome and unrelated documents.
func document(_ el: AXUIElement) -> AXUIElement? {
    let role = text(el, "Role")
    if role == "AXWebArea" {
        let value = (get(el, "URL") as? URL)?.absoluteString ?? text(el, "URL")
        return target(value) ? el : nil
    }
    if role == "AXToolbar" { return nil }
    for child in items(el) {
        if let page = document(child) { return page }
    }
    return nil
}

struct Player {
    var premium = false, signedOut = false
    var buttons = [String: AXUIElement]()
    var remaining = 1200

    mutating func read(_ el: AXUIElement, inPlayer: Bool = false) {
        guard remaining > 0 else { return }
        remaining -= 1
        let role = text(el, "Role")
        let inside = inPlayer || text(el, "DOMIdentifier") == "movie_player"
        if role == "AXButton" || role == "AXLink" {
            for label in [text(el, "Title"), text(el, "Description")] {
                if label == "YouTube Premium Home" { premium = true }
                if label == "Sign in" { signedOut = true }
                if inside, role == "AXButton", let key = label.components(separatedBy: " (").first?
                    .components(separatedBy: " keyboard shortcut").first,
                   ["Play", "Pause", "Mute", "Unmute", "Full screen", "Exit full screen"].contains(key) {
                    buttons[key] = el
                }
            }
        }
        if role != "AXStaticText" && role != "AXTextField" {
            for child in items(el) { read(child, inPlayer: inside) }
        }
    }
}

func currentPage() -> AXUIElement? {
    guard let firefox = app("org.mozilla.firefox"), firefox.isActive,
          let window = windows(firefox).first else { return nil }
    return document(window)
}

// Firefox can open its first window with the right URL and an empty document.
// Re-submit the address only if focus and the exact video still match.
func submitBlankPage() {
    guard let firefox = app("org.mozilla.firefox"), firefox.isActive else { return }
    let pid = firefox.processIdentifier
    func key(_ code: CGKeyCode, _ flags: CGEventFlags = []) {
        for down in [true, false] {
            let event = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: down)
            event?.flags = flags
            event?.postToPid(pid)
        }
    }
    key(37, .maskCommand) // Command-L
    Thread.sleep(forTimeInterval: 0.2)
    guard let focus = get(AXUIElementCreateApplication(pid), "FocusedUIElement") else { return }
    let address = focus as! AXUIElement
    let value = text(address, "Value")
    if firefox.isActive && text(address, "Role") == "AXComboBox" &&
        (target(value) || target("https://" + value)) {
        key(36) // Return
    }
}

let opened = !check && (currentPage() == nil || url.queryItems?.contains(where: { $0.name == "t" }) == true)
if opened {
    run("/usr/bin/open", ["-a", "Firefox", args[2]])
}
let start = Date()
var pressed = Set<String>()
repeat {
    if let page = currentPage() {
        if opened && Date().timeIntervalSince(start) > 3 && items(page).isEmpty &&
            pressed.insert("address").inserted {
            submitBlankPage()
        }
        var player = Player()
        player.read(page)
        let controls = player.buttons
        if player.premium, controls["Pause"] != nil, controls["Mute"] != nil, controls["Exit full screen"] != nil {
            let output = volume()
            guard output.hasSuffix(", false") else { fail("AMBEO output muted.") }
            print("EPSON PJ main display, Firefox YouTube Premium, requested video playing full-screen, AMBEO AirPlay \(output.split(separator: ",")[0])% unmuted. Lamp state unknown.")
            exit(0)
        }
        if !check && player.signedOut && !player.premium {
            if let pause = controls["Pause"] { AXUIElementPerformAction(pause, kAXPressAction as CFString) }
            fail("Firefox is signed out of YouTube Premium.")
        }
        if !check && player.premium && selected(row) && airplay() {
            if let name = ["Play", "Unmute", "Full screen"].first(where: { controls[$0] != nil }),
               let button = controls[name], pressed.insert(name).inserted {
                guard AXUIElementPerformAction(button, kAXPressAction as CFString) == .success else {
                    fail("Firefox could not press " + name)
                }
            }
        }
    }
    if check { break }
    RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.25))
} while Date().timeIntervalSince(start) < 15
fail("Cannot confirm Premium playback. Check the requested Firefox tab, YouTube sign-in and player controls.")
#endif
