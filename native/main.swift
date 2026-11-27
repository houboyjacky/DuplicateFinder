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
    private let store = ScanStore.applicationStore()
    private var snapshot: [String: Any]?
    private var edits: [String: Any] = [:]
    private var didRestore = false
    private var cleaned: Bool { edits["cleanup"] != nil }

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
        case "ready":
            restore()
        case "selection":
            guard task == nil, !cleaned, let id = body["id"] as? String,
                  id == snapshot?["id"] as? String, let pending = body["pending"] as? [String] else { return }
            edits["pending"] = pending
            sendSaved(saveEdits())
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
                self.clearActiveScan()
                self.send(["type": "folder", "path": url.path])
            }
        case "scan":
            guard task == nil, let folder else { return }
            clearActiveScan()
            run(["action": "scan", "root": folder.path,
                 "extensions": body["extensions"] as? String ?? "",
                 "recursive": body["recursive"] as? Bool ?? true])
        case "reveal":
            guard let path = body["path"] as? String,
                  groups.contains(where: { group in
                      files(in: group).contains { ($0["path"] as? String)?.utf8.elementsEqual(path.utf8) == true }
                  }) else { return }
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
        case "trash":
            guard task == nil, window.attachedSheet == nil, !cleaned,
                  let root = result?["root"] as? String,
                  let requested = body["paths"] as? [String], !requested.isEmpty else { return }
            guard let plan = trashPlan(requested) else {
                send(["type": "selectionError", "message": "清理選擇已失效。請每組至少保留一份，或重新掃描。"])
                return
            }
            var isDirectory: ObjCBool = false
            guard FileManager.default.fileExists(atPath: root, isDirectory: &isDirectory), isDirectory.boolValue else {
                send(["type": "selectionError", "message": "掃描資料夾目前無法存取。請接回原磁碟後再清理。"])
                return
            }
            let count = requested.count
            let alert = NSAlert()
            alert.messageText = "將 \(count) 份副本移到垃圾桶？"
            alert.informativeText = "只會移動畫面上列為待移動的檔案。移動前會重新確認內容及檔案狀態。"
            alert.addButton(withTitle: "移到垃圾桶").hasDestructiveAction = true
            alert.addButton(withTitle: "取消").keyEquivalent = "\u{1b}"
            alert.beginSheetModal(for: window) { response in
                guard response == .alertFirstButtonReturn else { return }
                self.edits["pending"] = requested
                var request: [String: Any] = ["action": "trash", "root": root, "groups": plan]
                request["volume"] = self.result?["volume"]
                self.run(request)
            }
        default:
            break
        }
    }

    private var groups: [[String: Any]] {
        result?["groups"] as? [[String: Any]] ?? []
    }

    private func files(in group: [String: Any]) -> [[String: Any]] {
        guard let keep = group["keep"] as? [String: Any],
              let copies = group["copies"] as? [[String: Any]] else { return [] }
        return [keep] + copies
    }

    private func trashPlan(_ requested: [String]) -> [[String: Any]]? {
        // Compare the exact path bytes, including on volumes that distinguish Unicode forms.
        let paths = Set(requested.map { Data($0.utf8) })
        guard paths.count == requested.count else { return nil }
        var matched = Set<Data>()
        var plan: [[String: Any]] = []
        for group in groups {
            var keep: [String: Any]?
            var copies: [[String: Any]] = []
            for file in files(in: group) {
                guard let path = file["path"] as? String else { return nil }
                let key = Data(path.utf8)
                if paths.contains(key) {
                    guard matched.insert(key).inserted else { return nil }
                    copies.append(file)
                } else if keep == nil {
                    keep = file
                }
            }
            guard !copies.isEmpty else { continue }
            guard let keep else { return nil }
            plan.append(["keep": keep, "copies": copies])
        }
        return matched == paths ? plan : nil
    }

    private func send(_ message: [String: Any]) {
        web.callAsyncJavaScript("window.receive(message)", arguments: ["message": message],
                                in: nil, in: .page, completionHandler: nil)
    }

    private func clearActiveScan() {
        result = nil
        snapshot = nil
        edits = [:]
    }

    private func saveEdits() -> Bool {
        guard let id = snapshot?["id"] as? String, snapshot?["saved"] as? Bool == true else { return false }
        edits["id"] = id
        do {
            try store.saveEdits(edits)
            return true
        } catch {
            return false
        }
    }

    private func sendSaved(_ saved: Bool) {
        send(["type": "saved", "ok": saved])
    }

    private func restore() {
        guard !didRestore else { return }
        didRestore = true
        do {
            guard let stored = try store.load(), let scan = stored.scan["result"] as? [String: Any],
                  let path = scan["root"] as? String else { return }
            snapshot = stored.scan
            snapshot?["saved"] = true
            result = scan
            folder = URL(fileURLWithPath: path, isDirectory: true)
            edits = stored.edits ?? [:]
            if let pending = edits["pending"] as? [String], trashPlan(pending) == nil {
                edits.removeValue(forKey: "pending")
            }
            displayScan(scan, restored: true)
        } catch {
            send(["type": "selectionError", "message": "無法載入上次儲存的掃描。重新掃描後可建立新的紀錄。"])
        }
    }

    private func receive(_ message: [String: Any], request: [String: Any], action: String) {
        guard message["type"] as? String == "result" else {
            if action == "trash" {
                // The worker only emits a top-level error when cleanup could not begin.
                edits.removeValue(forKey: "cleanup")
                send(["type": "cleanupBlocked", "message": message["message"] ?? "無法開始清理。"])
                sendSaved(saveEdits())
            } else {
                send(message)
            }
            return
        }
        if action == "trash" {
            let moved = message["moved"] as? [String] ?? []
            let failed = message["failed"] as? [[String: Any]] ?? []
            if moved.isEmpty && !failed.isEmpty {
                edits.removeValue(forKey: "cleanup")
                send(["type": "cleanupBlocked", "message": "這次沒有移動檔案。請檢查下列項目後再試。",
                      "failed": failed])
                sendSaved(saveEdits())
                return
            }
            let outcome: [String: Any] = ["moved": moved, "failed": failed]
            edits["cleanup"] = "finished"
            edits["outcome"] = outcome
            send(["type": "trashed"].merging(outcome) { current, _ in current })
            sendSaved(saveEdits())
            return
        }

        result = message
        edits = [:]
        let record: [String: Any] = [
            "version": 1, "id": UUID().uuidString, "savedAt": Date().timeIntervalSince1970,
            "extensions": request["extensions"] ?? "", "recursive": request["recursive"] ?? true,
            "result": message
        ]
        snapshot = record
        do {
            try store.saveScan(record)
            snapshot?["saved"] = true
            // Reset the edit record only after the replacement scan is committed.
            _ = saveEdits()
        } catch {
            snapshot?["saved"] = false
        }
        displayScan(message, restored: false)
    }

    private func displayScan(_ message: [String: Any], restored: Bool) {
        var display = message
        display.removeValue(forKey: "volume")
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
        display["id"] = snapshot?["id"]
        display["savedAt"] = snapshot?["savedAt"]
        display["restored"] = restored
        display["saved"] = snapshot?["saved"]
        display["extensions"] = snapshot?["extensions"]
        display["recursive"] = snapshot?["recursive"]
        display["pending"] = edits["pending"]
        display["cleanup"] = edits["cleanup"]
        display["outcome"] = edits["outcome"]
        send(display)
    }

    private var pythonExecutable: URL? {
        let bundle = Bundle.main
        guard let path = bundle.object(forInfoDictionaryKey: "PythonExecutable") as? String else { return nil }
        if path.hasPrefix("/") {
            return URL(fileURLWithPath: path)
        }
        return bundle.resourceURL?.appendingPathComponent(path)
    }

    private func run(_ request: [String: Any]) {
        let action = request["action"] as? String ?? "scan"
        guard let executable = pythonExecutable,
              FileManager.default.isExecutableFile(atPath: executable.path),
              let script = Bundle.main.url(forResource: "scanner", withExtension: "py"),
              let payload = try? JSONSerialization.data(withJSONObject: request) else {
            send(["type": action == "trash" ? "selectionError" : "error",
                  "message": "找不到 Python 或掃描程式。請重新下載 App 或重新建置。"])
            return
        }

        let process = Process()
        let input = Pipe()
        let output = Pipe()
        process.executableURL = executable
        process.arguments = ["-I", "-B", script.path]
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice

        do {
            try process.run()
        } catch {
            send(["type": action == "trash" ? "selectionError" : "error", "message": error.localizedDescription])
            return
        }
        if action == "trash" {
            // The worker is waiting for stdin. Record the attempt before sending files.
            edits["cleanup"] = "running"
            if snapshot?["saved"] as? Bool == true && !saveEdits() {
                edits.removeValue(forKey: "cleanup")
                process.terminate()
                send(["type": "selectionError", "message": "無法儲存清理狀態，請稍後再試。"])
                return
            }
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
                        self.receive(finalMessage, request: request, action: action)
                    } else {
                        self.send(["type": "error", "message": "處理中斷，請重新掃描確認目前檔案狀態。"])
                    }
                }
            }

            do {
                try input.fileHandleForWriting.write(contentsOf: payload)
                try input.fileHandleForWriting.close()
                var bytes = Data()
                var searchStart = 0
                // Read what the worker has emitted now, without waiting to fill a large buffer.
                while true {
                    let chunk = output.fileHandleForReading.availableData
                    guard !chunk.isEmpty else { break }
                    bytes.append(chunk)
                    while let newline = bytes[searchStart...].firstIndex(of: 10) {
                        let line = bytes.prefix(upTo: newline)
                        bytes = Data(bytes.suffix(from: bytes.index(after: newline)))
                        searchStart = 0
                        guard let value = try JSONSerialization.jsonObject(with: line) as? [String: Any]
                        else { continue }
                        if value["type"] as? String == "progress" {
                            DispatchQueue.main.async { self.send(value) }
                        } else {
                            terminal = value
                        }
                    }
                    searchStart = bytes.count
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
