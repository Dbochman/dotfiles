// Stop the foreground projector video at the source. Never quit a browser,
// switch tabs, inspect history, or change the Mac's shared audio controls.
import AppKit
import ApplicationServices

enum Site { case youtube, netflix }

func watchPage(_ value: String) -> Site? {
    guard let url = URLComponents(string: value), url.scheme == "https",
          url.user == nil, url.password == nil, url.port == nil else { return nil }
    switch url.host {
    case "www.youtube.com", "youtube.com", "m.youtube.com":
        let ids = url.queryItems?.filter { $0.name == "v" } ?? []
        guard url.path == "/watch", ids.count == 1, let id = ids.first?.value,
              id.range(of: "^[a-zA-Z0-9_-]{11}$", options: .regularExpression) != nil else { return nil }
        return .youtube
    case "www.netflix.com", "netflix.com":
        return url.path.range(of: "^/watch/[0-9]+/?$", options: .regularExpression) != nil ? .netflix : nil
    default: return nil
    }
}

// Keep decisions independent of Accessibility so focus changes, failures and
// confirmation can be exercised without touching a live browser.
func stopPlayer(fullScreen: Bool, pauseCount: Int, playCount: Int, keepOpen: Bool,
                current: () -> Bool, pause: () -> Void, paused: () -> Bool,
                closeTab: () -> Bool) -> String {
    guard pauseCount + playCount <= 1 && (fullScreen || pauseCount == 1) else { return "no_match" }
    if pauseCount == 1 {
        guard current() else { return "unverified" }
        pause()
    }
    let quiet = paused()
    guard current() else { return "unverified" }
    if !keepOpen && closeTab() { return "closed" }
    return quiet ? "paused" : "unverified"
}

#if !OFFLINE_TEST
func get(_ element: AXUIElement, _ key: String) -> CFTypeRef? {
    var value: CFTypeRef?
    AXUIElementCopyAttributeValue(element, ("AX" + key) as CFString, &value)
    return value
}
func text(_ element: AXUIElement, _ key: String) -> String { get(element, key) as? String ?? "" }
func children(_ element: AXUIElement) -> [AXUIElement] { get(element, "Children") as? [AXUIElement] ?? [] }
func address(_ page: AXUIElement) -> String {
    (get(page, "URL") as? URL)?.absoluteString ?? text(page, "URL")
}

func onProjector(_ window: AXUIElement) -> Bool {
    var position = CGPoint.zero, size = CGSize.zero
    guard NSScreen.screens.first?.localizedName == "EPSON PJ",
          let p = get(window, "Position"), CFGetTypeID(p) == AXValueGetTypeID(),
          let s = get(window, "Size"), CFGetTypeID(s) == AXValueGetTypeID(),
          AXValueGetValue(p as! AXValue, .cgPoint, &position),
          AXValueGetValue(s as! AXValue, .cgSize, &size) else { return false }
    let frame = CGRect(origin: position, size: size)
    return !frame.isEmpty && CGDisplayBounds(CGMainDisplayID()).contains(CGPoint(x: frame.midX, y: frame.midY))
}

// Stop at each top-level document. An embedded player cannot claim its enclosing tab.
func document(_ window: AXUIElement) -> AXUIElement? {
    var pages = [AXUIElement](), remaining = 500
    func visit(_ el: AXUIElement) {
        guard remaining > 0, pages.count < 2 else { return }
        remaining -= 1
        switch text(el, "Role") {
        case "AXWebArea": pages.append(el)
        case "AXToolbar", "AXMenuBar": break
        default: children(el).forEach(visit)
        }
    }
    visit(window)
    return remaining > 0 && pages.count == 1 ? pages[0] : nil
}

struct Controls {
    var pause = [AXUIElement](), play = 0, remaining = 1000
    var fullScreen = false
    mutating func read(_ element: AXUIElement, inside: Bool) {
        guard remaining > 0 else { return }
        remaining -= 1
        let role = text(element, "Role")
        let player = inside || text(element, "DOMIdentifier") == "movie_player"
        if player && role == "AXButton" {
            let labels = [text(element, "Title"), text(element, "Description")].map {
                $0.components(separatedBy: " (")[0].components(separatedBy: " keyboard shortcut")[0]
            }
            if labels.contains("Pause") { pause.append(element) }
            if labels.contains("Play") { play += 1 }
            if labels.contains("Exit full screen") { fullScreen = true }
        }
        if !["AXStaticText", "AXTextField", "AXLink", "AXButton"].contains(role) {
            for child in children(element) { read(child, inside: player) }
        }
    }
}

func finish(close: Bool) -> String {
    guard AXIsProcessTrusted() else { return "unverified" }
    guard let app = NSWorkspace.shared.frontmostApplication,
          ["org.mozilla.firefox", "com.apple.Safari", "com.google.Chrome"].contains(app.bundleIdentifier ?? "")
        else { return "no_match" }
    let process = AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(process, 0.5)
    func focusedWindow() -> AXUIElement? {
        guard app.isActive, !app.isTerminated, let focused = get(process, "FocusedWindow"),
              CFGetTypeID(focused) == AXUIElementGetTypeID() else { return nil }
        let window = focused as! AXUIElement
        guard text(window, "Role") == "AXWindow", get(window, "Modal") as? Bool != true,
              (get(window, "Sheets") as? [AXUIElement] ?? []).isEmpty, onProjector(window)
            else { return nil }
        return window
    }
    guard let window = focusedWindow(), let page = document(window) else { return "no_match" }
    let original = address(page)
    guard let site = watchPage(original) else { return "no_match" }
    func current() -> Bool {
        guard let focused = focusedWindow(), CFEqual(window, focused),
              let active = document(focused), CFEqual(active, page) else { return false }
        if let field = get(process, "FocusedUIElement"), CFGetTypeID(field) == AXUIElementGetTypeID(),
           ["AXTextField", "AXTextArea", "AXComboBox", "AXMenuItem"].contains(text(field as! AXUIElement, "Role")) {
            return false
        }
        return address(active) == original && app.isActive
    }
    func controls() -> Controls {
        var state = Controls()
        state.fullScreen = get(window, "FullScreen") as? Bool == true
        state.read(page, inside: site == .netflix)
        return state
    }
    let state = controls()
    return stopPlayer(fullScreen: state.fullScreen, pauseCount: state.pause.count, playCount: state.play,
                      keepOpen: !close, current: current, pause: {
        if let button = state.pause.first {
            AXUIElementPerformAction(button, kAXPressAction as CFString)
            Thread.sleep(forTimeInterval: 0.25)
        }
    }, paused: {
        let after = state.pause.isEmpty ? state : controls()
        return after.pause.isEmpty && after.play == 1
    }, closeTab: { closeAndVerify(app, page) })
}

func closeAndVerify(_ app: NSRunningApplication, _ page: AXUIElement) -> Bool {
    // Dispatch one Close Tab to this process only, after rechecking the exact
    // focused window, document and URL. Never retry against the next tab.
    guard let down = CGEvent(keyboardEventSource: nil, virtualKey: 13, keyDown: true),
          let up = CGEvent(keyboardEventSource: nil, virtualKey: 13, keyDown: false)
        else { return false }
    down.flags = .maskCommand
    up.flags = .maskCommand
    down.postToPid(app.processIdentifier)
    up.postToPid(app.processIdentifier)
    for _ in 0..<15 {
        Thread.sleep(forTimeInterval: 0.1)
        var role: CFTypeRef?
        if app.isTerminated ||
            AXUIElementCopyAttributeValue(page, kAXRoleAttribute as CFString, &role) == .invalidUIElement {
            return true
        }
    }
    return false
}

let args = CommandLine.arguments
guard args.count == 2 && ["pause", "close"].contains(args[1]) else { exit(2) }
print(finish(close: args[1] == "close"))
#endif
