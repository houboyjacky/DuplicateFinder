"""Windows volume identity, Explorer, and the Recycle Bin."""

import ctypes
from ctypes import wintypes
from pathlib import Path
import winreg


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetVolumePathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
kernel32.GetVolumePathNameW.restype = wintypes.BOOL
kernel32.GetVolumeNameForVolumeMountPointW.argtypes = [
    wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
]
kernel32.GetVolumeNameForVolumeMountPointW.restype = wintypes.BOOL
kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
kernel32.GetDriveTypeW.restype = wintypes.UINT

DRIVE_FIXED = 3
RECYCLE_ON_DELETE = 0x00080000
EARLY_FAILURE = 0x00100000
ADD_UNDO_RECORD = 0x20000000
DELETE_RECYCLE_IF_POSSIBLE = 0x80


def volume_root(path):
    buffer = ctypes.create_unicode_buffer(32768)
    if kernel32.GetVolumePathNameW(path, buffer, len(buffer)):
        return buffer.value
    return None


def volume_uuid(path):
    root = volume_root(path)
    buffer = ctypes.create_unicode_buffer(128)
    if root and kernel32.GetVolumeNameForVolumeMountPointW(root, buffer, len(buffer)):
        return buffer.value.casefold()
    return None


def reveal(path):
    if not Path(path).is_file():
        raise OSError("找不到檔案。請先接回原磁碟。")
    import pythoncom
    from win32com.shell import shell

    pythoncom.CoInitialize()
    try:
        pidl, _ = shell.SHParseDisplayName(path, 0)
        shell.SHOpenFolderAndSelectItems(pidl, [])
    except pythoncom.com_error as error:
        raise OSError("無法在檔案總管中定位檔案。") from error
    finally:
        pythoncom.CoUninitialize()


def recycle(path):
    from win32com.shell import shell, shellcon
    import pythoncom

    root = volume_root(path)
    if not root or kernel32.GetDriveTypeW(root) != DRIVE_FIXED:
        raise OSError("此磁碟不支援安全移到資源回收筒。檔案已保留。")

    pythoncom.CoInitialize()
    try:
        operation = pythoncom.CoCreateInstance(
            shell.CLSID_FileOperation, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IFileOperation,
        )
        operation.SetOperationFlags(
            RECYCLE_ON_DELETE | EARLY_FAILURE | ADD_UNDO_RECORD
            | shellcon.FOF_SILENT | shellcon.FOF_NOERRORUI,
        )
        # Cancel permanent-delete fallbacks regardless of the drive's Recycle Bin settings.
        import winerror
        from win32com.server.policy import DesignatedWrapPolicy

        class RecycleOnly(DesignatedWrapPolicy):
            _com_interfaces_ = [shell.IID_IFileOperationProgressSink]
            _public_methods_ = [
                "StartOperations", "FinishOperations", "PreRenameItem", "PostRenameItem",
                "PreMoveItem", "PostMoveItem", "PreCopyItem", "PostCopyItem", "PreDeleteItem",
                "PostDeleteItem", "PreNewItem", "PostNewItem", "UpdateProgress", "ResetTimer",
                "PauseTimer", "ResumeTimer",
            ]

            def __init__(self):
                self._wrap_(self)
                self.recycled = False

            def PreDeleteItem(self, flags, item):
                # TSF_DELETE_RECYCLE_IF_POSSIBLE indicates the Shell's recycling path.
                if not flags & DELETE_RECYCLE_IF_POSSIBLE:
                    from win32com.server.exception import COMException
                    raise COMException(scode=winerror.E_ABORT)

            def PostDeleteItem(self, flags, item, status, recycled_item):
                self.recycled = status >= 0 and recycled_item is not None

            def __getattr__(self, name):
                if name in self._public_methods_:
                    return lambda *args: None
                raise AttributeError(name)

        sink = RecycleOnly()
        operation.DeleteItem(shell.SHCreateItemFromParsingName(path, None, shell.IID_IShellItem),
                             pythoncom.WrapObject(sink, shell.IID_IFileOperationProgressSink))
        operation.PerformOperations()
        if operation.GetAnyOperationsAborted() or not sink.recycled or Path(path).exists():
            raise OSError("Windows 未將檔案移到資源回收筒。")
    except pythoncom.com_error as error:
        raise OSError("Windows 無法將此檔案移到資源回收筒。") from error
    finally:
        pythoncom.CoUninitialize()


def has_webview2():
    key = r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    views = ((winreg.HKEY_CURRENT_USER, 0), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY))
    for hive, view in views:
        try:
            with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as client:
                version, _ = winreg.QueryValueEx(client, "pv")
            if any(int(part) for part in version.split(".")):
                return True
        except (OSError, ValueError):
            continue
    return False
