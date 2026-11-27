import AppKit
import WebKit

final class DuplicateFinder: NSObject, NSApplicationDelegate, NSWindowDelegate,
    WKScriptMessageHandler, WKNavigationDelegate {
    private var window: NSWindow!
    private var web: WKWebView!
    private var page: URL!
    private var folder: URL?
    private var result: [String: Any]?
    private var task: Process?
    private var trashing = false
    private var cleaned = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        let menu = NSMenu()
        let appItem = NSMenuItem()
        menu.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "結束 Duplicate Finder", action: #selector(NSApplication.terminate(_:)),
                        keyEquivalent: "q")
        appItem.submenu = appMenu
        NSApp.mainMenu = menu

        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(self, name: "duplicateFinder")
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1120, height: 780),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Duplicate Finder"
        window.minSize = NSSize(width: 620, height: 490)
        window.contentView = web
        window.delegate = self
        window.center()
        page = Bundle.main.url(forResource: "index", withExtension: "html", subdirectory: "web")!
        web.loadFileURL(page, allowingReadAccessTo: page.deletingLastPathComponent())
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        trashing ? .terminateCancel : .terminateNow
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { !trashing }

    func applicationWillTerminate(_ notification: Notification) {
        if let task, task.isRunning { task.terminate() }
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(navigationAction.request.url == page ? .allow : .cancel)
    }

    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.frameInfo.request.url == page,
              let body = message.body as? [String: Any], let action = body["action"] as? String else { return }

        switch action {
        case "choose":
            guard task == nil else { return }
            let panel = NSOpenPanel()
            panel.title = "選擇掃描資料夾"
            panel.prompt = "選擇"
            panel.canChooseDirectories = true
            panel.canChooseFiles = false
            panel.directoryURL = folder
            panel.beginSheetModal(for: window) { response in
                guard response == .OK, let url = panel.url else { return }
                self.folder = url
                self.result = nil
                self.send(["type": "folder", "path": url.path])
            }
        case "scan":
            guard task == nil, let folder else { return }
            result = nil
            run(["action": "scan", "root": folder.path,
                 "extensions": body["extensions"] as? String ?? "",
                 "recursive": body["recursive"] as? Bool ?? true])
        case "reveal":
            guard let path = body["path"] as? String,
                  groups.contains(where: { ($0["keep"] as? [String: Any])?["path"] as? String == path })
            else { return }
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
        case "trash":
            guard task == nil, !cleaned, let root = result?["root"] as? String, !groups.isEmpty else { return }
            let count = groups.reduce(0) { $0 + (($1["copies"] as? [[String: Any]])?.count ?? 0) }
            let alert = NSAlert()
            alert.messageText = "將 \(count) 份副本移到垃圾桶？"
            alert.informativeText = "每組會保留畫面上標示的檔案。移動前會重新確認內容及檔案狀態。"
            alert.addButton(withTitle: "移到垃圾桶").hasDestructiveAction = true
            alert.addButton(withTitle: "取消").keyEquivalent = "\u{1b}"
            alert.beginSheetModal(for: window) { response in
                guard response == .alertFirstButtonReturn else { return }
                self.run(["action": "trash", "root": root, "groups": self.groups])
            }
        default:
            break
        }
    }

    private var groups: [[String: Any]] {
        result?["groups"] as? [[String: Any]] ?? []
    }

    private func send(_ message: [String: Any]) {
        web.callAsyncJavaScript("window.receive(message)", arguments: ["message": message],
                                in: nil, in: .page, completionHandler: nil)
    }

    private func receive(_ message: [String: Any], action: String) {
        guard message["type"] as? String == "result" else {
            send(message)
            return
        }
        if action == "trash" {
            cleaned = true
            send(["type": "trashed", "moved": message["moved"] ?? [], "failed": message["failed"] ?? []])
            return
        }
        result = message
        cleaned = false
        var display = message
        display["groups"] = groups.map { group -> [String: Any] in
            var entry = group
            if var keep = group["keep"] as? [String: Any] {
                keep.removeValue(forKey: "stamp")
                entry["keep"] = keep
            }
            if let copies = group["copies"] as? [[String: Any]] {
                entry["copies"] = copies.map { $0.filter { $0.key != "stamp" } }
            }
            return entry
        }
        send(display)
    }

    private func run(_ request: [String: Any]) {
        let action = request["action"] as? String ?? "scan"
        guard let executable = Bundle.main.object(forInfoDictionaryKey: "PythonExecutable") as? String,
              FileManager.default.isExecutableFile(atPath: executable),
              let script = Bundle.main.url(forResource: "scanner", withExtension: "py"),
              let payload = try? JSONSerialization.data(withJSONObject: request) else {
            send(["type": "error", "message": "找不到 Python 或掃描程式。請重新執行 build.sh。"])
            return
        }

        let process = Process()
        let input = Pipe()
        let output = Pipe()
        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = ["-I", script.path]
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice

        do {
            try process.run()
        } catch {
            send(["type": "error", "message": error.localizedDescription])
            return
        }
        task = process
        trashing = action == "trash"
        send(["type": "started", "action": action])

        DispatchQueue.global(qos: .userInitiated).async {
            var terminal: [String: Any]?
            defer {
                DispatchQueue.main.async { [finalMessage = terminal] in
                    self.task = nil
                    self.trashing = false
                    if let finalMessage {
                        self.receive(finalMessage, action: action)
                    } else {
                        if action == "trash" { self.cleaned = true }
                        self.send(["type": "error", "message": "處理中斷，請重新掃描確認目前檔案狀態。"])
                    }
                }
            }

            do {
                try input.fileHandleForWriting.write(contentsOf: payload)
                try input.fileHandleForWriting.close()
                var bytes = Data()
                while let chunk = try output.fileHandleForReading.read(upToCount: 65536), !chunk.isEmpty {
                    bytes.append(chunk)
                    while let newline = bytes.firstIndex(of: 10) {
                        let line = bytes.prefix(upTo: newline)
                        bytes = Data(bytes.suffix(from: bytes.index(after: newline)))
                        guard let value = try JSONSerialization.jsonObject(with: line) as? [String: Any]
                        else { continue }
                        if value["type"] as? String == "progress" {
                            DispatchQueue.main.async { self.send(value) }
                        } else {
                            terminal = value
                        }
                    }
                }
                process.waitUntilExit()
            } catch {
                if process.isRunning { process.terminate() }
            }
        }
    }
}

let app = NSApplication.shared
let controller = DuplicateFinder()
app.delegate = controller
app.run()
