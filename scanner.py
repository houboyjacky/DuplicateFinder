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


WINDOWS = os.name == "nt"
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


def is_reparse_point(info):
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def stamp(info):
    if not stat.S_ISREG(info.st_mode) or is_reparse_point(info):
        raise OSError("不是一般檔案")
    created_or_changed = getattr(info, "st_birthtime_ns", info.st_ctime_ns) if WINDOWS else info.st_ctime_ns
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, created_or_changed


@contextmanager
def open_checked(file):
    if WINDOWS:
        # Check the path and the opened handle. A replacement between these checks
        # cannot pass unless it still identifies the same file.
        if stamp(os.lstat(file.path)) != file.stamp:
            raise OSError("檔案已變更")
        flags = os.O_RDONLY | os.O_BINARY
    else:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(file.path, flags)
    with os.fdopen(fd, "rb") as stream:
        if stamp(os.fstat(stream.fileno())) != file.stamp:
            raise OSError("檔案已變更")
        yield stream
        if stamp(os.fstat(stream.fileno())) != file.stamp:
            raise OSError("讀取期間檔案已變更")


def digest(file, sampled, advance):
    hasher = hashlib.sha256()
    with open_checked(file) as stream:
        if sampled:
            for offset in (0, (file.size - SAMPLE) // 2, file.size - SAMPLE):
                stream.seek(offset)
                block = stream.read(SAMPLE)
                hasher.update(block)
                advance(len(block))
        else:
            for block in iter(lambda: stream.read(BLOCK), b""):
                hasher.update(block)
                advance(len(block))
    return hasher.digest()


def identical(first, second, advance=None):
    with open_checked(first) as left, open_checked(second) as right:
        while True:
            block = left.read(BLOCK)
            other = right.read(BLOCK)
            if advance is not None:
                advance(len(block))
            if block != other:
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
    scanned = visited = folders = 0
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            with os.scandir(folder) as entries:
                folders += 1
                report("enumerate", visited, folders=folders, found=scanned)
                for entry in entries:
                    visited += 1
                    report("enumerate", visited, folders=folders, found=scanned)
                    try:
                        if WINDOWS and is_reparse_point(entry.stat(follow_symlinks=False)):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if recursive and Path(entry.name).suffix.casefold() not in PACKAGE_SUFFIXES:
                                stack.append(entry.path)
                            continue
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        if suffixes and not any(entry.name.casefold().endswith(ext)
                                                and len(entry.name) > len(ext) for ext in suffixes):
                            continue
                        # Windows directory enumeration omits inode and device IDs.
                        info = stamp(os.lstat(entry.path) if WINDOWS else entry.stat(follow_symlinks=False))
                        if info[1]:
                            if info[:2] in seen:
                                continue
                            seen.add(info[:2])
                        sizes[info[2]].append(File(entry.path, info))
                        scanned += 1
                    except OSError:
                        failed(entry.path)
        except OSError:
            if folder == root:
                raise
            failed(folder)
    report("enumerate", visited, folders=folders, found=scanned, force=True)
    return sizes, scanned


def keep_order(file):
    return file.stamp[3], len(Path(file.path).parts), file.path.casefold(), file.path


class StageProgress:
    def __init__(self, report, phase, total):
        self.report = report
        self.phase = phase
        self.total = total
        self.done = 0
        self.report(phase, 0, total, force=True)

    @contextmanager
    def item(self, size):
        remaining = size

        def advance(count):
            nonlocal remaining
            count = min(remaining, count)
            remaining -= count
            self.done += count
            self.report(self.phase, self.done, self.total)

        try:
            yield advance
        finally:
            advance(remaining)

    def finish(self):
        self.report(self.phase, self.done, self.total, force=True)


def hash_groups(buckets, report, phase, failed):
    def sample(file):
        return phase == "sample" and file.size > 3 * SAMPLE

    def weight(file):
        return 3 * SAMPLE if sample(file) else max(1, file.size)

    progress = StageProgress(report, phase, sum(weight(file) for files in buckets for file in files))
    matches = []
    for files in buckets:
        hashes = defaultdict(list)
        for file in files:
            with progress.item(weight(file)) as advance:
                try:
                    hashes[digest(file, sample(file), advance)].append(file)
                except OSError:
                    failed(file.path)
        matches.extend(group for group in hashes.values() if len(group) > 1)
    progress.finish()
    return matches


def verify_groups(buckets, root, report, failed):
    total = sum(max(1, files[0].size) * (len(files) - 1) for files in buckets)
    progress = StageProgress(report, "verify", total)
    for files in buckets:
        verified = []
        for index, file in enumerate(sorted(files, key=keep_order)):
            with progress.item(max(1, file.size) if index else 0) as advance:
                try:
                    check_location(file, root)
                    for group in verified:
                        # An earlier file may have changed since it became the representative.
                        while group:
                            try:
                                check_location(group[0], root)
                                break
                            except OSError:
                                failed(group.pop(0).path)
                        if not group or identical(group[0], file, advance):
                            group.append(file)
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
                yield {"keep": current[0].payload(),
                       "copies": [file.payload() for file in current[1:]],
                       "size": current[0].size}
    progress.finish()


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

    def report(phase, done, total=None, force=False, **extra):
        nonlocal last_report
        now = time.monotonic()
        if force or now - last_report >= 0.15:
            emit({"type": "progress", "phase": phase, "done": done, "total": total, **extra})
            last_report = now

    suffixes = extensions(request["extensions"])
    report("enumerate", 0, folders=0, found=0, force=True)
    sizes, scanned = collect(root, suffixes, request["recursive"], report, failed)
    buckets = [files for files in sizes.values() if len(files) > 1]
    matches = hash_groups(buckets, report, "sample", failed) if buckets else []
    large = [files for files in matches if files[0].size > 3 * SAMPLE]
    exact = [files for files in matches if files[0].size <= 3 * SAMPLE]
    if large:
        exact.extend(hash_groups(large, report, "hash", failed))
    groups = list(verify_groups(exact, root, report, failed)) if exact else []
    groups.sort(key=lambda group: (-group["size"] * len(group["copies"]), group["keep"]["path"]))
    return {"root": root, "scanned": scanned, "groups": groups,
            "skipped": skipped, "issues": issues}


def check_location(file, root):
    try:
        path = Path(file.path)
        if (os.path.normcase(str(path.resolve(strict=True))) != os.path.normcase(file.path)
                or Path(root) not in path.parents):
            raise OSError("檔案已離開掃描資料夾")
        if stamp(os.lstat(path)) != file.stamp:
            raise OSError("檔案已變更")
    except RuntimeError as error:
        raise OSError("檔案路徑已變更") from error


def cleanup_root(root, expected, uuid_for):
    def identity():
        info = os.lstat(root)
        if not stat.S_ISDIR(info.st_mode) or is_reparse_point(info):
            raise OSError("掃描資料夾已變更。請接回原磁碟或重新掃描。")
        return info.st_dev, info.st_ino

    def volume_error():
        return OSError("無法確認原本的掃描資料夾。請接回原磁碟或重新掃描。")

    device, inode = identity()
    uuid = expected.get("uuid")
    if inode != expected["inode"] or (uuid and uuid != uuid_for(root)):
        raise volume_error()
    if device != expected["device"] and not uuid:
        raise volume_error()

    def assert_current():
        if identity() != (device, inode):
            raise volume_error()

    return device, assert_current


def trash(request, emit, move, uuid_for=None):
    moved = []
    failed = []
    root = request["root"]
    total = sum(len(group["copies"]) for group in request["groups"])
    volume = request.get("volume")
    if volume:
        device, assert_root = cleanup_root(root, volume, uuid_for)

    def saved_file(item):
        original = tuple(item["stamp"])
        if volume and original[0] == volume["device"]:
            original = (device, *original[1:])
        return File(item["path"], original)

    last_report = 0.0
    for group in request["groups"]:
        keep = saved_file(group["keep"])
        for item in group["copies"]:
            copy = saved_file(item)
            try:
                check_location(keep, root)
                check_location(copy, root)
                if not identical(keep, copy):
                    raise OSError("檔案內容已變更")
                check_location(keep, root)
                check_location(copy, root)
                if volume:
                    assert_root()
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


def mac_volume(library):
    get_uuid = library.volume_uuid
    get_uuid.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_char), ctypes.c_size_t]
    get_uuid.restype = ctypes.c_int

    def uuid_for(path):
        buffer = ctypes.create_string_buffer(128)
        if get_uuid(os.fsencode(path), buffer, len(buffer)):
            return buffer.value.decode("ascii")
        return None

    return uuid_for


def mac_trash(library):
    move = library.move_to_trash
    move.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_char), ctypes.c_size_t]
    move.restype = ctypes.c_int

    def native_move(path):
        message = ctypes.create_string_buffer(2048)
        if not move(os.fsencode(path), message, len(message)):
            raise OSError(message.value.decode("utf-8", "replace"))

    return native_move


def scan_with_volume(request, emit, uuid_for):
    root = str(Path(request["root"]).resolve(strict=True))
    info = os.lstat(root)
    expected = {"device": info.st_dev, "inode": info.st_ino, "uuid": uuid_for(root)}
    result = scan({**request, "root": root}, emit)
    if result["root"] != root:
        raise OSError("掃描期間資料夾已變更。請重新掃描。")
    device, _ = cleanup_root(root, expected, uuid_for)
    if device != expected["device"]:
        raise OSError("掃描期間磁碟已重新掛載。請重新掃描。")
    return {**result, "volume": expected}


def main():
    def emit(message):
        print(json.dumps(message), flush=True)

    try:
        request = json.load(sys.stdin)
        library_path = Path(__file__).with_name("libNativeTrash.dylib")
        library = ctypes.CDLL(str(library_path)) if library_path.exists() else None
        if request["action"] == "trash":
            if library is None:
                raise OSError("找不到 macOS 清理元件。請重新建置 App。")
            result = trash(request, emit, mac_trash(library), mac_volume(library))
        else:
            uuid_for = mac_volume(library) if library is not None else lambda _: None
            result = scan_with_volume(request, emit, uuid_for)
        emit({"type": "result", **result})
    except (OSError, ValueError, KeyError) as error:
        emit({"type": "error", "message": str(error)})


if __name__ == "__main__":
    main()
