"""Desktop launcher for Windows. The scanner and Web UI are shared with macOS."""

import base64
import ctypes
import hashlib
import json
import logging
import os
from pathlib import Path
import secrets
import sys
from threading import Event, Thread

import webview

from scanner import scan_with_volume, trash
from windows.platform_api import has_webview2, recycle, reveal, volume_uuid
from windows.session import SessionStore, display_result, trash_plan


ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
TITLE = "Duplicate Finder"
LOG = logging.getLogger(__name__)


def html_page(token):
    web = ROOT / "web"
    markup = (web / "index.html").read_text(encoding="utf-8")
    style = (web / "app.css").read_bytes().replace(b"\r\n", b"\n")
    script = (b"window.duplicateFinderWindowsToken = " + json.dumps(token).encode() + b";\n"
              + (web / "app.js").read_bytes().replace(b"\r\n", b"\n"))

    def csp_hash(content):
        return "sha256-" + base64.b64encode(hashlib.sha256(content).digest()).decode()

    logo = base64.b64encode((ROOT / "assets" / "logo.png").read_bytes()).decode()
    return (markup.replace("script-src 'self'", f"script-src '{csp_hash(script)}'")
            .replace("style-src 'self'", f"style-src '{csp_hash(style)}'")
            .replace("img-src 'self'", "img-src data:")
            .replace('<link rel="stylesheet" href="app.css">', f"<style>{style.decode()}</style>")
            .replace('<script src="app.js" defer></script>', "")
            .replace('src="logo.png"', f'src="data:image/png;base64,{logo}"')
            .replace("</body>", f"<script>{script.decode()}</script>\n</body>"))


class Desktop:
    def __init__(self, directory, token):
        self._store = SessionStore(directory)
        self._token = token
        self._window = None
        self._ready = Event()
        self._folder = None
        self._record = None
        self._edits = {}
        self._busy = None
        self._saved = False

    def _send(self, message):
        self._window.run_js(f"window.receive({json.dumps(message, ensure_ascii=True)})")

    def _save_edits(self):
        if not self._saved:
            return False
        try:
            self._store.save_edits(self._record, self._edits)
        except OSError:
            LOG.exception("Could not save selection")
            return False
        return True

    def _restore(self):
        try:
            self._record, self._edits = self._store.load()
            if self._record:
                result = self._record["result"]
                if "pending" in self._edits:
                    trash_plan(result["groups"], self._edits["pending"])
                self._folder = result["root"]
                self._saved = True
                self._send(display_result(self._record, self._edits, restored=True))
        except (OSError, ValueError, KeyError, TypeError):
            LOG.exception("Could not restore scan")
            self._record = None
            self._edits = {}
            self._send({"type": "selectionError", "message": "無法載入上次的掃描紀錄。"})

    def post(self, token, message):
        if not isinstance(token, str) or not secrets.compare_digest(token, self._token):
            return
        action = message.get("action")
        if action == "ready":
            if not self._ready.is_set():
                self._restore()
                self._ready.set()
            return
        if self._busy:
            return

        if action == "choose":
            folders = self._window.create_file_dialog(webview.FileDialog.FOLDER,
                                                      directory=self._folder or "")
            if folders:
                self._folder = folders[0]
                self._record = None
                self._edits = {}
                self._saved = False
                self._send({"type": "folder", "path": self._folder})
        elif action == "scan" and self._folder:
            self._start("scan", self._scan, {
                "root": self._folder, "extensions": message.get("extensions", ""),
                "recursive": message.get("recursive", True),
            })
        elif self._record:
            self._handle_result(action, message)

    def _handle_result(self, action, message):
        result = self._record["result"]
        groups = result["groups"]
        if action == "reveal":
            path = message.get("path")
            if any(path == file["path"] for group in groups for file in [group["keep"], *group["copies"]]):
                try:
                    reveal(path)
                except OSError as error:
                    self._send({"type": "selectionError", "message": str(error)})
            return
        if self._edits.get("cleanup"):
            return
        try:
            if action == "selection" and message.get("id") == self._record["id"]:
                pending = message.get("pending")
                trash_plan(groups, pending)
                self._edits["pending"] = pending
                self._send({"type": "saved", "ok": self._save_edits()})
            elif action == "trash":
                self._confirm_cleanup(message.get("paths"), result)
        except (OSError, ValueError) as error:
            self._send({"type": "selectionError", "message": str(error)})

    def _confirm_cleanup(self, paths, result):
        plan = trash_plan(result["groups"], paths)
        if not plan:
            return
        if not Path(result["root"]).is_dir():
            raise OSError("掃描資料夾目前無法存取。請接回原磁碟後再清理。")
        if not self._window.create_confirmation_dialog(
            "移到資源回收筒", f"將 {len(paths)} 份待移動檔案移到資源回收筒？\n"
            "移動前會重新確認磁碟、檔案狀態及內容。",
        ):
            return
        self._edits.update(pending=paths, cleanup="running")
        if self._saved and not self._save_edits():
            self._edits.pop("cleanup")
            raise OSError("無法儲存清理狀態，請稍後再試。")
        self._start("trash", self._cleanup, {
            "root": result["root"], "volume": result["volume"], "groups": plan,
        })

    def _start(self, action, operation, request):
        self._busy = action
        self._send({"type": "started", "action": action})

        def work():
            try:
                messages = operation(request)
            except Exception:
                LOG.exception("Desktop operation failed")
                messages = [{"type": "error", "message": "處理中斷。請重新掃描確認目前檔案狀態。"}]
            self._busy = None
            for message in messages:
                self._send(message)

        Thread(target=work, daemon=True).start()

    def _scan(self, request):
        self._record = None
        self._edits = {}
        self._saved = False
        try:
            result = scan_with_volume(request, self._send, volume_uuid)
        except (OSError, ValueError) as error:
            return [{"type": "error", "message": str(error)}]
        try:
            self._record = self._store.save_scan(result, request)
            self._saved = True
            self._save_edits()
        except OSError:
            LOG.exception("Could not save scan")
            import time
            self._record = {"id": secrets.token_hex(16), "savedAt": time.time(), "result": result,
                            "extensions": request["extensions"], "recursive": request["recursive"]}
        return [display_result(self._record, self._edits, saved=self._saved)]

    def _cleanup(self, request):
        try:
            outcome = trash(request, self._send, recycle, volume_uuid)
        except OSError as error:
            outcome = {"moved": [], "failed": [], "message": str(error)}
        if not outcome["moved"]:
            self._edits.pop("cleanup", None)
            message = {"type": "cleanupBlocked", "failed": outcome["failed"],
                       "message": outcome.get("message", "這次沒有移動任何檔案。")}
        else:
            self._edits.update(cleanup="finished", outcome=outcome)
            message = {"type": "trashed", **outcome}
        return [message, {"type": "saved", "ok": self._save_edits()}]

    def _can_close(self):
        return self._busy != "trash"


def main():
    smoke_report = Path(sys.argv[2]).resolve() if len(sys.argv) == 3 and sys.argv[1] == "--smoke-ui" else None
    if not has_webview2():
        if smoke_report:
            smoke_report.write_text("WebView2 Runtime not available", encoding="utf-8")
            return 1
        ctypes.windll.user32.MessageBoxW(None, "請安裝 Microsoft Edge WebView2 Runtime 後再開啟。", TITLE, 0x10)
        return 1

    directory = smoke_report.parent / "smoke-state" if smoke_report else Path(os.environ["LOCALAPPDATA"]) / "DuplicateFinder"
    directory.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=directory / "app.log", encoding="utf-8", level=logging.WARNING)
    token = secrets.token_hex(32)
    desktop = Desktop(directory, token)
    webview.settings["ALLOW_DOWNLOADS"] = False
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    window = webview.create_window(TITLE, html=html_page(token), js_api=desktop,
                                   width=1120, height=780, min_size=(620, 490))
    desktop._window = window
    window.events.closing += desktop._can_close

    def smoke():
        if not desktop._ready.wait(35):
            smoke_report.write_text("The UI did not initialize its bridge.", encoding="utf-8")
        elif window.gui.renderer != "edgechromium":
            smoke_report.write_text("WebView2 renderer was not selected.", encoding="utf-8")
        else:
            smoke_report.write_text("OK", encoding="utf-8")
        window.destroy()

    webview.start(smoke if smoke_report else None, gui="edgechromium",
                  icon=str(ROOT / "assets" / "app.ico") if (ROOT / "assets" / "app.ico").is_file() else None)
    return 0 if not smoke_report or smoke_report.read_text(encoding="utf-8") == "OK" else 1


if __name__ == "__main__":
    raise SystemExit(main())
