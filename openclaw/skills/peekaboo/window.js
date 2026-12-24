// JXA. Focus and cleanup need process IDs and the helper's title. Use Peekaboo
// separately when the task calls for interpreting the target window's contents.
function foreground() {
    ObjC.import("AppKit");
    ObjC.import("CoreGraphics");
    const front = Number($.NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier);
    const apps = $.NSRunningApplication.runningApplicationsWithBundleIdentifier("com.apple.Terminal");
    if (Number(apps.count) > 1) return "terminal_visible";
    if (Number(apps.count)) {
        const pid = Number(apps.firstObject.processIdentifier);
        const info = $.CGWindowListCopyWindowInfo($.kCGWindowListOptionOnScreenOnly, $.kCGNullWindowID);
        const windows = ObjC.castRefToObject(info);
        if (pid === front) return "terminal_visible";
        for (let i = 0; i < Number(windows.count); i++) {
            const win = windows.objectAtIndex(i);
            if (Number(ObjC.unwrap(win.objectForKey("kCGWindowOwnerPID"))) === pid &&
                Number(ObjC.unwrap(win.objectForKey("kCGWindowLayer"))) === 0) return "terminal_visible";
        }
    }
    return String(front);
}

// Terminal gives a .command tab the basename as its custom title. Recheck the
// window identity on every poll, including after asking Terminal to close it.
function closeFinishedWindow(terminal, title, wait) {
    if (!/^peekaboo-[a-z0-9_]{8}\.command$/.test(title)) return "unsafe";
    let id = null, closing = false;
    for (let i = 0; i < 40; i++) {
        if (!terminal.running()) return "gone";
        const matches = terminal.windows.whose({name: {_contains: title}})() || [];
        if (matches.length === 0 && id !== null && !terminal.windows.byId(id).exists())
            return "gone";
        if (matches.length !== 1) return "unconfirmed";
        if (id === null) id = matches[0].id();
        if (matches[0].id() !== id) return "unsafe";
        if (!closing) {
            const win = terminal.windows.byId(id);
            const tabs = win.tabs() || [];
            if (tabs.length !== 1 || tabs[0].customTitle() !== title) return "unsafe";
            if (!tabs[0].busy() && tabs[0].processes().length === 0) {
                win.close();
                closing = true;
            }
        }
        wait(0.1);
    }
    return "unconfirmed";
}

function run(args) {
    if (!args.length) return foreground();
    if (args.length === 1) return closeFinishedWindow(Application("Terminal"), args[0], delay);
    return "unsafe";
}
