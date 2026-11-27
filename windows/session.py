"""Local state and cleanup planning for the Windows desktop host."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
from uuid import uuid4


class SessionStore:
    def __init__(self, directory):
        self.directory = Path(directory)

    def _read(self, name):
        try:
            return json.loads((self.directory / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def _write(self, name, value):
        self.directory.mkdir(parents=True, exist_ok=True)
        scratch = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.directory, delete=False) as stream:
                scratch = Path(stream.name)
                json.dump(value, stream, ensure_ascii=True, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(scratch, self.directory / name)
        finally:
            if scratch is not None:
                scratch.unlink(missing_ok=True)

    def load(self):
        record = self._read("scan.json")
        if record is None:
            return None, {}
        if record["version"] != 1:
            raise ValueError("Unsupported scan record version")
        edits = self._read("selection.json") or {}
        return record, edits if edits.get("id") == record["id"] else {}

    def save_scan(self, result, request):
        record = {
            "version": 1, "id": str(uuid4()), "savedAt": time.time(),
            "extensions": request["extensions"], "recursive": request["recursive"],
            "result": result,
        }
        self._write("scan.json", record)
        return record

    def save_edits(self, record, edits):
        self._write("selection.json", {**edits, "id": record["id"]})


def trash_plan(groups, selection):
    if not isinstance(selection, list) or any(not isinstance(path, str) for path in selection):
        raise ValueError("清理檔案清單無效。")
    selected = set(selection)
    if len(selected) != len(selection):
        raise ValueError("清理檔案清單有重複路徑。")
    matched = set()
    plan = []
    for group in groups:
        keep = None
        copies = []
        for file in [group["keep"], *group["copies"]]:
            if file["path"] in selected:
                copies.append(file)
                matched.add(file["path"])
            elif keep is None:
                keep = file
        if copies:
            if keep is None:
                raise ValueError("每組至少要留一份檔案。")
            plan.append({"keep": keep, "copies": copies})
    if matched != selected:
        raise ValueError("選取的檔案不在本次掃描結果中。")
    return plan


def display_result(record, edits, *, restored=False, saved=True):
    result = record["result"]
    def display_file(file):
        return {key: value for key, value in file.items() if key != "stamp"}

    groups = [{"keep": display_file(group["keep"]),
               "copies": [display_file(file) for file in group["copies"]],
               "size": group["size"]} for group in result["groups"]]
    return {
        **{key: result[key] for key in ("root", "scanned", "skipped", "issues")},
        **{key: record[key] for key in ("id", "savedAt", "extensions", "recursive")},
        **{key: edits[key] for key in ("pending", "cleanup", "outcome") if key in edits},
        "type": "result", "groups": groups, "restored": restored, "saved": saved,
    }
