from pathlib import Path
import os
import tempfile
import unittest

from scanner import BLOCK, scan_with_volume, trash
from windows.session import SessionStore, display_result, trash_plan


class ScanAndSessionTests(unittest.TestCase):
    def test_scan_progress_restore_and_safe_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            root = base / "測試資料"
            nested = root / "另一處"
            nested.mkdir(parents=True)
            data = bytearray(b"\x1a\x00" * (2 * BLOCK))
            original = root / "原檔.BIN"
            copy = nested / "副本.bin"
            original.write_bytes(data)
            copy.write_bytes(data)
            os.utime(original, (1_650_000_000, 1_650_000_000))
            data[BLOCK] = 0xFF
            (root / "不同.bin").write_bytes(data)
            (root / "額外.txt").write_bytes(data)
            os.link(original, root / "硬連結.bin")

            request = {"root": str(root), "extensions": "*.bin", "recursive": True}
            progress = []
            result = scan_with_volume(request, progress.append, lambda _: "fixture-volume")
            self.assertEqual(result["scanned"], 3)
            self.assertEqual(len(result["groups"]), 1)
            group = result["groups"][0]
            self.assertEqual(group["keep"]["folder"], str(root))
            self.assertEqual(group["copies"][0]["path"], str(copy))
            for phase in ("sample", "hash", "verify"):
                events = [event for event in progress if event["phase"] == phase]
                self.assertEqual(events[0]["done"], 0)
                self.assertEqual(events[-1]["done"], events[-1]["total"])

            # The default may be either hard-link name; target the exact retained scan path.
            default = group["keep"]["path"]
            store = SessionStore(base / "state")
            record = store.save_scan(result, request)
            store.save_edits(record, {"pending": [default]})
            root.rename(base / "offline")
            reopened, edits = SessionStore(base / "state").load()
            display = display_result(reopened, edits, restored=True)
            self.assertEqual(display["pending"], [default])
            self.assertNotIn("stamp", display["groups"][0]["keep"])
            (base / "offline").rename(root)

            plan = trash_plan(result["groups"], edits["pending"])
            self.assertEqual(plan[0]["keep"]["path"], str(copy))
            cleanup = {"root": str(root), "volume": result["volume"], "groups": plan}
            moved = []
            with self.assertRaises(OSError):
                trash(cleanup, lambda _: None, moved.append, lambda _: "another-volume")
            self.assertEqual(trash(cleanup, lambda _: None, moved.append, lambda _: "fixture-volume")["moved"], [default])
            self.assertEqual(moved, [default])
            copy.write_text("Changed", encoding="utf-8")
            self.assertTrue(trash(cleanup, lambda _: None, moved.append, lambda _: "fixture-volume")["failed"])
            with self.assertRaises(ValueError):
                trash_plan(result["groups"], [default, str(copy)])

            replacement = store.save_scan(result, request)
            self.assertNotEqual(replacement["id"], record["id"])
            self.assertEqual(store.load()[1], {})


    @unittest.skipUnless(os.name == "nt", "Windows Recycle Bin")
    def test_windows_recycle_bin_on_temporary_file(self):
        from windows.platform_api import recycle, volume_uuid

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.assertTrue(volume_uuid(str(root)))
            copy = root / "測試資源回收筒.txt"
            copy.write_text("Temporary workflow test fixture", encoding="utf-8")
            recycle(str(copy))
            self.assertFalse(copy.exists())


if __name__ == "__main__":
    unittest.main()
