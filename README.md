# Duplicate Finder

離線桌面工具，依檔案內容找出重複副本。Windows 與 macOS 共用繁體中文 Web UI 和 Python 掃描核心。

## 下載與啟動

- **Windows 10／11 x64**：從 [GitHub Releases](https://github.com/houboyjacky/DuplicateFinder/releases/latest) 下載 `DuplicateFinder-Windows-x64.exe` 並開啟。執行檔內含 Python，電腦需要 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download-section)。每版附有 `SHA256SUMS.txt`，可用 PowerShell 的 `Get-FileHash -Algorithm SHA256` 核對。此版本使用未簽章的執行檔。
- **macOS 12 或更新版本**：從 [GitHub Releases](https://github.com/houboyjacky/DuplicateFinder/releases/latest) 下載對應 ZIP。Apple Silicon 選 `DuplicateFinder-macOS-arm64.zip`，Intel 選 `DuplicateFinder-macOS-x64.zip`。解壓後可把 `Duplicate Finder.app` 移到「應用程式」。App 內附 Python。發佈版使用本機簽章（ad hoc），未經 Apple 公證，初次開啟可能出現 [macOS 安全提示](https://support.apple.com/102445)。

## 掃描及清理

1. 選擇資料夾。副檔名可留空掃描全部，也可填入 `jpg, png, pdf` 或 `*.pdf`。預設包含子資料夾。
2. 開始掃描。尋找階段會更新資料夾和檔案數。進入篩選、完整雜湊及逐位元組比對後，會顯示各階段百分比。
3. 每組預選最早修改的檔案。時間相同時優先保留路徑較淺的一份，再按路徑排序。展開「調整保留檔案」可單選另一份，或選「略過這組，保留全部」。畫面會顯示保留資料夾，也能用 Finder 或檔案總管定位。早期版本存下的多份保留選擇會維持到你改選該組。
4. 確認後，App 會重新核對磁碟、檔案狀態與內容，再將待移動檔案送到 Windows 資源回收筒或 macOS 垃圾桶。無法安全回收的檔案會留在原處。Windows 網路磁碟與未提供資源回收筒的卸除式磁碟可掃描，清理時會保留副本。

### 鍵盤選擇模式

掃描後按「進入選擇模式」，一次檢視一組的檔名與完整資料夾路徑。先切到英文輸入模式，按 `1`–`9` 選擇要保留的檔案，或按 `0` 保留整組。每次選擇會自動進到下一組並儲存。左右方向鍵可換組，`Page Up`／`Page Down` 可瀏覽同組的其他檔案，`Esc` 回掃描結果。選擇完成後可在結果頁確認並清理。

## 接續上次掃描

App 會自動儲存最近一次完成的掃描及保留選擇。重開後可以離線檢視和改選。清理前請接回原磁碟。Windows 請使用原磁碟代號，macOS 請使用原掛載路徑。新的完整掃描會取代上次紀錄。

紀錄只留在這台電腦。Windows 使用 `%LOCALAPPDATA%\DuplicateFinder`，macOS 使用 `~/Library/Application Support/local.duplicates.finder`。

## 比對方式

先按大小分組，大檔案用開頭、中間和結尾的取樣縮小候選，再計算完整 SHA-256，最後逐位元組確認。全程由 CPU 分段處理檔案內容。延伸屬性、資源分支、標籤及替代資料流可能不同。掃描略過符號連結、Windows 重新解析點、常見 macOS 套件目錄和同一實體檔案的硬連結別名。

## 本機開發與發佈

Windows 建置需要 x64 Python 3.13、PowerShell 7 和 WebView2 Runtime。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r windows/requirements-build.txt
.\windows\build.ps1 -Python .\.venv\Scripts\python.exe
```

Windows 輸出位於 `dist/windows/`。可執行 `python -m unittest discover -s tests -v` 驗證掃描和工作階段。macOS 本機開發需要 Python 3.9 以上與 Xcode 或 Command Line Tools。執行 `./build.sh` 會使用本機 Python 建置，並可透過 `PYTHON_BIN` 指定直譯器。執行 `./native/package-release.sh` 會打包目前架構的獨立版 ZIP，並在不同路徑解壓後驗證。

GitHub Actions 在 pull request 和 `main` 更新時執行測試，並打包 Windows x64、macOS Apple Silicon 和 macOS Intel。發佈時更新 `VERSION`，將對應的 `v<major>.<minor>.<patch>` tag 推到 GitHub。三項建置都通過後，工作流程會在同一版本頁發佈執行檔、ZIP 和 SHA-256 校驗檔。

### 啟用 macOS Developer ID 簽章與公證

需要有效的 [Apple Developer Program 會員及 Developer ID Application 憑證](https://developer.apple.com/developer-id/)，以及可提交公證的 App Store Connect 團隊 API 金鑰。準備好後，在 GitHub 儲存庫的 Actions Secrets 設定：

| Secret | 內容 |
| --- | --- |
| `MACOS_CERTIFICATE_P12_BASE64` | 含私鑰的 Developer ID Application `.p12`，以 Base64 編碼 |
| `MACOS_CERTIFICATE_PASSWORD` | `.p12` 的匯出密碼 |
| `APPLE_NOTARY_KEY_P8_BASE64` | App Store Connect 團隊 API `.p8`，以 Base64 編碼 |
| `APPLE_NOTARY_KEY_ID` | 該 API 金鑰的 Key ID |
| `APPLE_NOTARY_ISSUER_ID` | 該 API 金鑰的 Issuer ID |

設定後將 Actions 變數 `MACOS_NOTARIZE` 設為 `true`。之後推送版本 tag 時，兩個 macOS 架構會先以 Developer ID 和 Hardened Runtime 簽署，再提交 Apple 公證、附加公證票證，最後對解壓後的 App 驗證 Gatekeeper 評估。若任一架構簽章或公證失敗，該版本會停止發佈。請透過 GitHub Secrets 設定私鑰及密碼，並將私鑰檔案保存在儲存庫之外。

## 授權

本專案採 [MIT License](LICENSE)。第三方元件適用各自的授權。Windows 發佈附件附有 `THIRD-PARTY-NOTICES.txt`。macOS App 使用 [Python Build Standalone](https://github.com/astral-sh/python-build-standalone)，隨附其 Python 授權。
