param(
    [string] $Python = "python"
)

$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
Push-Location (Join-Path $PSScriptRoot "..")
try {
    $env:DUPLICATE_FINDER_VERSION = (Get-Content VERSION -Raw).Trim()
    $root = (Get-Location).Path
    $staging = Join-Path $root "build/windows"
    New-Item -ItemType Directory -Force $staging, "dist/windows" | Out-Null
    @'
import os
from pathlib import Path
from PIL import Image

out = Path("build/windows")
version = os.environ["DUPLICATE_FINDER_VERSION"]
edition = tuple(map(int, version.split("."))) + (0,)
if len(edition) != 4:
    raise ValueError("VERSION must be major.minor.patch")

with Image.open("assets/logo.png") as logo:
    logo.save(out / "app.ico", sizes=[(16,16), (32,32), (48,48), (64,64), (128,128), (256,256)])
    logo.thumbnail((128, 128), Image.Resampling.LANCZOS)
    logo.save(out / "logo.png")

(out / "version.txt").write_text(f"""
VSVersionInfo(
  ffi=FixedFileInfo(filevers={edition}, prodvers={edition}, mask=0x3f, flags=0,
                    OS=0x40004, fileType=0x1, subtype=0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('ProductName', 'Duplicate Finder'),
    StringStruct('FileDescription', 'Duplicate Finder'),
    StringStruct('FileVersion', '{version}'),
    StringStruct('ProductVersion', '{version}'),
    StringStruct('LegalCopyright', 'Copyright (c) 2026 Jacky Hou')
  ])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
""", encoding="utf-8")
'@ | & $Python -
    if ($LASTEXITCODE -ne 0) { throw "Could not prepare Windows resources." }

    & $Python -m PyInstaller --noconfirm --clean --onefile --windowed --noupx `
        --name "DuplicateFinder-Windows-x64" --paths $root `
        --icon "$staging/app.ico" --version-file "$staging/version.txt" `
        --add-data "$root/web:web" --add-data "$staging/app.ico:assets" `
        --add-data "$staging/logo.png:assets" --add-data "$root/LICENSE:." `
        --collect-all webview --collect-all pythonnet --collect-all clr_loader `
        --hidden-import win32com.shell.shell --hidden-import win32com.server.util `
        --workpath "$staging/pyinstaller" --specpath $staging --distpath "dist/windows" `
        "$root/windows/app.py"
    if ($LASTEXITCODE -ne 0) { throw "Windows packaging failed." }

    $exe = Get-Item "dist/windows/DuplicateFinder-Windows-x64.exe"
    $sha = (Get-FileHash -Algorithm SHA256 $exe).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText((Join-Path $exe.DirectoryName "SHA256SUMS.txt"), "$sha  $($exe.Name)`n", [Text.Encoding]::ASCII)
    Write-Output $exe.FullName
} finally {
    Pop-Location
}
