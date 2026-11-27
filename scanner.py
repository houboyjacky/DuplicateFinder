import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass


BLOCK = 1024 * 1024
SAMPLE = 64 * 1024
PACKAGE_SUFFIXES = {".app", ".bundle", ".framework", ".plugin", ".photoslibrary",
                    ".photolibrary", ".pkg", ".appex", ".xcodeproj", ".rtfd"}


@dataclass(frozen=True)
class File:
    path: str
    stamp: tuple

    @property
    def size(self):
        return self.stamp[2]

    def payload(self):
        return {"path": self.path, "folder": os.path.dirname(self.path),
                "name": os.path.basename(self.path), "stamp": self.stamp}


def stamp(info):
    if not stat.S_ISREG(info.st_mode):
        raise OSError("不是一般檔案")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def open_checked(file):
    fd = os.open(file.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if stamp(os.fstat(stream.fileno())) != file.stamp:
            raise OSError("檔案已變更")
        yield stream
        if stamp(os.fstat(stream.fileno())) != file.stamp:
            raise OSError("讀取期間檔案已變更")


def digest(file, sampled):
    hasher = hashlib.sha256()
    with open_checked(file) as stream:
        if sampled:
            for offset in (0, (file.size - SAMPLE) // 2, file.size - SAMPLE):
                stream.seek(offset)
                hasher.update(stream.read(SAMPLE))
        else:
            for block in iter(lambda: stream.read(BLOCK), b""):
                hasher.update(block)
    return hasher.digest()


def identical(first, second):
    with open_checked(first) as left, open_checked(second) as right:
        while True:
            block = left.read(BLOCK)
            if block != right.read(BLOCK):
                return False
            if not block:
                return True


def extensions(value):
    items = re.split(r"[,，;；、\s]+", value.strip())
    if items in ([""], ["*"], ["*.*"]):
        return ()
    cleaned = tuple("." + item.removeprefix("*").lstrip(".").casefold() for item in items if item)
    if not cleaned or any(not re.fullmatch(r"\.[\w+.-]+", item) for item in cleaned):
        raise ValueError("請輸入副檔名，例如 jpg, png, pdf，或留空掃描全部。")
    return cleaned


def collect(root, suffixes, recursive, report, failed):
    sizes = defaultdict(list)
    seen = set()
    scanned = 0
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if recursive and Path(entry.name).suffix.casefold() not in PACKAGE_SUFFIXES:
                                stack.append(entry.path)
                            continue
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        if suffixes and not any(entry.name.casefold().endswith(ext)
                                                and len(entry.name) > len(ext) for ext in suffixes):
                            continue
                        info = stamp(entry.stat(follow_symlinks=False))
                        if info[:2] in seen:
                            continue
                        seen.add(info[:2])
                        sizes[info[2]].append(File(entry.path, info))
                        scanned += 1
                        report("enumerate", scanned)
                    except OSError:
                        failed(entry.path)
        except OSError:
            if folder == root:
                raise
            failed(folder)
    return sizes, scanned


def keep_order(file):
    return file.stamp[3], len(Path(file.path).parts), file.path.casefold(), file.path


def scan(request, emit):
    root = str(Path(request["root"]).resolve(strict=True))
    issues = []
    skipped = 0
    last_report = 0.0

    def failed(path):
        nonlocal skipped
        skipped += 1
        if len(issues) < 30:
            issues.append(path)

    def report(phase, done, total=None, force=False):
        nonlocal last_report
        now = time.monotonic()
        if force or now - last_report >= 0.15:
            emit({"type": "progress", "phase": phase, "done": done, "total": total})
            last_report = now

    suffixes = extensions(request["extensions"])
    sizes, scanned = collect(root, suffixes, request["recursive"], report, failed)
    buckets = [files for files in sizes.values() if len(files) > 1]
    total = sum(map(len, buckets))
    done = 0
    report("compare", done, total, force=True)
    groups = []

    for files in buckets:
        hashes = defaultdict(list)
        for file in files:
            try:
                # Small files can go straight to a full hash.
                sampled = file.size > 3 * SAMPLE
                hashes[digest(file, sampled)].append(file)
            except OSError:
                failed(file.path)
            done += 1
            report("compare", done, total)

        for matches in hashes.values():
            if len(matches) < 2:
                continue
            full_hashes = defaultdict(list)
            if matches[0].size > 3 * SAMPLE:
                for file in matches:
                    try:
                        full_hashes[digest(file, False)].append(file)
                    except OSError:
                        failed(file.path)
            else:
                full_hashes[None] = matches

            for candidates in full_hashes.values():
                verified = []
                for file in sorted(candidates, key=keep_order):
                    try:
                        for index, group in enumerate(verified):
                            # Drop stale representatives and retry against an unchanged member.
                            for representative in group[:]:
                                try:
                                    if stamp(os.lstat(representative.path)) != representative.stamp:
                                        raise OSError("檔案已變更")
                                    break
                                except OSError:
                                    group.remove(representative)
                                    failed(representative.path)
                            if group and identical(group[0], file):
                                group.append(file)
                                break
                            if not group:
                                verified[index] = [file]
                                break
                        else:
                            verified.append([file])
                    except OSError:
                        failed(file.path)

                for group in verified:
                    current = []
                    for file in group:
                        try:
                            check_location(file, root)
                            current.append(file)
                        except OSError:
                            failed(file.path)
                    if len(current) > 1:
                        groups.append({"keep": current[0].payload(),
                                       "copies": [file.payload() for file in current[1:]],
                                       "size": current[0].size})

    groups.sort(key=lambda group: (-group["size"] * len(group["copies"]), group["keep"]["path"]))
    return {"root": root, "scanned": scanned, "groups": groups,
            "skipped": skipped, "issues": issues}


def check_location(file, root):
    try:
        path = Path(file.path)
        if str(path.resolve(strict=True)) != file.path or root not in map(str, path.parents):
            raise OSError("檔案已離開掃描資料夾")
        if stamp(os.lstat(path)) != file.stamp:
            raise OSError("檔案已變更")
    except RuntimeError as error:
        raise OSError("檔案路徑已變更") from error


def trash(request, emit, move):
    moved = []
    failed = []
    root = request["root"]
    total = sum(len(group["copies"]) for group in request["groups"])
    last_report = 0.0
    for group in request["groups"]:
        keep = File(group["keep"]["path"], tuple(group["keep"]["stamp"]))
        for item in group["copies"]:
            copy = File(item["path"], tuple(item["stamp"]))
            try:
                check_location(keep, root)
                check_location(copy, root)
                if not identical(keep, copy):
                    raise OSError("檔案內容已變更")
                check_location(keep, root)
                check_location(copy, root)
                move(copy.path)
                moved.append(copy.path)
            except OSError as error:
                failed.append({"path": copy.path, "reason": str(error)})
            now = time.monotonic()
            if now - last_report >= 0.15:
                emit({"type": "progress", "phase": "trash",
                      "done": len(moved) + len(failed), "total": total})
                last_report = now
    return {"moved": moved, "failed": failed}


def mac_trash():
    library = ctypes.CDLL(str(Path(__file__).with_name("libNativeTrash.dylib")))
    move = library.move_to_trash
    move.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_char), ctypes.c_size_t]
    move.restype = ctypes.c_int

    def native_move(path):
        message = ctypes.create_string_buffer(2048)
        if not move(os.fsencode(path), message, len(message)):
            raise OSError(message.value.decode("utf-8", "replace"))

    return native_move


def main():
    def emit(message):
        print(json.dumps(message), flush=True)

    try:
        request = json.load(sys.stdin)
        result = (trash(request, emit, mac_trash()) if request["action"] == "trash"
                  else scan(request, emit))
        emit({"type": "result", **result})
    except (OSError, ValueError, KeyError) as error:
        emit({"type": "error", "message": str(error)})


if __name__ == "__main__":
    main()
