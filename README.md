# Duplicate Finder

Duplicate Finder 是使用 Python 比對檔案的 macOS 工具。原生視窗內使用 WKWebView 呈現繁體中文介面。

## 使用方式

1. 從 Finder 開啟 `dist/Duplicate Finder.app`。
2. 按「選擇資料夾」，選擇掃描範圍。
3. 副檔名可留空，或填入 `jpg, png, pdf`、`.JPG`、`*.pdf` 等格式。預設包含子資料夾。
4. 按「開始掃描」。每組顯示保留檔案、保留資料夾與副本清單，也能在 Finder 定位保留檔案。
5. 如要清理，按「將副本移到垃圾桶」並確認。可從 macOS 垃圾桶還原副本。

## 比對與保留規則

- 先按檔案大小分組。較大的同尺寸檔案先對開頭、中間與結尾取樣，取樣一致的候選才計算完整 SHA-256。
- Python 的原生雜湊實作用 CPU 計算，並以區塊串流讀取。雜湊一致的候選會逐位元組確認資料內容。
- 每組優先保留最早修改的檔案。同時間依序比較路徑層級及名稱，以固定順序選擇。
- 比對範圍是檔案主要資料內容。延伸屬性、標籤與資源分支可能各自不同。
- 掃描包含隱藏檔案，略過符號連結、常見 macOS 套件目錄與同一實體檔案的硬連結別名。沒讀取權限或掃描時變更的項目會列在結果。
- 移動前會再比對內容、檢查檔案位置及狀態。如果找不到保留檔案或檔案已變更，該副本會留在原位置。

## 在本機建置

需要 macOS 12 或更新版本、Python 3.9 或更新版本與 Xcode 或其 Command Line Tools。建置會記錄本機 Python 的執行檔路徑，並依目前的 Mac 架構編譯 App。

```sh
./build.sh
open "dist/Duplicate Finder.app"
```

也可用 `PYTHON_BIN=/absolute/path/to/python3 ./build.sh` 指定 Python。App 在本機執行，不會連線上傳檔案。Logo 原圖位於 `assets/logo.png`。
