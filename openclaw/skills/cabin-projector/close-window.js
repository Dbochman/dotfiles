// Terminal keeps completed .command windows open on the cabin Mini.
// Close only this request's single, finished tab. Never read shell contents.
function closeFinishedWindow(terminal, title, wait) {
    if (!/^epson-[a-z0-9_]{8}\.command$/.test(title)) return;
    for (let i = 0; i < 16 && terminal.running(); i++) {
        const matches = terminal.windows.whose({name: {_contains: title}})() || [];
        if (matches.length !== 1) return;
        const window = terminal.windows.byId(matches[0].id());
        // A closed window can briefly remain in Terminal's list with no tabs.
        const tabs = window.tabs() || [];
        if (tabs.length !== 1 || tabs[0].customTitle() !== title) return;
        if (!tabs[0].busy() && tabs[0].processes().length === 0) {
            window.close();
            return;
        }
        wait(0.15);
    }
}

function run(args) {
    if (args.length === 1) closeFinishedWindow(Application("Terminal"), args[0], delay);
}
