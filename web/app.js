"use strict";

const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("zh-TW");
const pageSize = 36;
let folder = "";
let groups = [];
let rendered = 0;
let busy = false;
let cleanupFinished = false;
let removed = new Set();
let pending = new Set();
let pendingBytes = 0;
let scanId = null;
let sessionCaption = "";

function post(action, values = {}) {
  const bridge = window.webkit?.messageHandlers?.duplicateFinder;
  if (!bridge) {
    showError("請從 macOS 的 Duplicate Finder App 開啟此介面。");
    return;
  }
  bridge.postMessage({ action, ...values });
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function bytes(size) {
  if (size < 1024) return number.format(size) + " B";
  const units = ["KiB", "MiB", "GiB", "TiB", "PiB"];
  let unit = 0;
  size /= 1024;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return new Intl.NumberFormat("zh-TW", { maximumFractionDigits: 1 }).format(size) + " " + units[unit];
}

function setBusy(value) {
  busy = value;
  for (const id of ["choose", "extensions", "recursive", "groups"]) byId(id).disabled = busy;
  byId("scan").disabled = busy || !folder;
  byId("trash").disabled = busy || !pending.size;
}

function state(title, description, progress) {
  byId("status").hidden = false;
  if (byId("status-title").textContent !== title) byId("status-title").textContent = title;
  if (byId("status-body").textContent !== description) byId("status-body").textContent = description;
  const bar = byId("progress");
  bar.hidden = progress === undefined;
  if (progress === null || progress === undefined) bar.removeAttribute("value");
  else bar.value = progress;
}

function showError(message) {
  byId("error").textContent = message;
  byId("error").hidden = false;
}

function resetResults() {
  scanId = null;
  byId("session-status").hidden = true;
  groups = [];
  rendered = 0;
  cleanupFinished = false;
  removed = new Set();
  pending = new Set();
  pendingBytes = 0;
  byId("groups").replaceChildren();
  for (const id of ["metrics", "trash", "more", "issues", "error"]) byId(id).hidden = true;
}

function showIssues(title, messages) {
  const issues = byId("issues");
  issues.open = false;
  issues.hidden = false;
  byId("issues-title").textContent = title;
  byId("issue-list").replaceChildren(...messages.slice(0, 30).map((message) => element("li", message)));
}

function showSelection() {
  const count = number.format(pending.size);
  byId("trash").textContent = pending.size ? "移到垃圾桶（" + count + " 份）" : "移到垃圾桶";
  byId("trash").disabled = busy || !pending.size;
  byId("size-label").textContent = "待移動大小";
  byId("copy-size").textContent = bytes(pendingBytes);
}

function groupCard(group) {
  const card = element("article", "", "group");
  const head = element("div", "", "group-head");
  const title = element("h3");
  head.append(title, element("span", bytes(group.size) + "／份"));
  const keep = element("div", "", "kept");
  const location = element("div");
  const folders = element("span", "", "path");
  location.append(element("strong", "保留資料夾"), folders);
  const firstRetained = () => group.files.find((file) => group.retained.has(file));
  const reveal = element("button", "在 Finder 顯示", "secondary");
  reveal.type = "button";
  reveal.addEventListener("click", () => {
    const first = firstRetained();
    post("reveal", { path: first.path });
  });
  keep.append(location, reveal);

  const choices = element("details");
  const summary = element("summary");
  const inputs = new Map();
  choices.append(summary);

  function refresh() {
    const first = firstRetained();
    const additional = group.retained.size - 1;
    title.textContent = first.name;
    folders.textContent = first.folder + (additional ? "（另保留 " + number.format(additional) + " 份）" : "");
    summary.textContent = cleanupFinished
      ? "檢視 " + number.format(group.files.length) + " 份檔案的整理結果"
      : "調整保留檔案（" + number.format(group.files.length - group.retained.size) + " 份待移動）";
    for (const [file, input] of inputs) {
      input.disabled = group.retained.size === 1 && group.retained.has(file);
    }
  }

  function fileRow(file) {
    const row = element("li");
    const name = element("div", "", "file-name");
    name.append(element("strong", file.name), element("span", file.folder, "path"));
    row.append(name);
    if (cleanupFinished) {
      const outcome = group.retained.has(file) ? "已保留" : removed.has(file.path) ? "已移到垃圾桶" : "未移動";
      row.append(element("span", outcome, "file-outcome"));
      return row;
    }

    const label = element("label", "", "checkbox file-option");
    const input = element("input");
    input.type = "checkbox";
    input.checked = group.retained.has(file);
    input.setAttribute("aria-label", "保留 " + file.path);
    inputs.set(file, input);
    input.addEventListener("change", () => {
      if (input.checked) {
        group.retained.add(file);
        pending.delete(file.path);
        pendingBytes -= group.size;
      } else if (group.retained.size > 1) {
        group.retained.delete(file);
        pending.add(file.path);
        pendingBytes += group.size;
      } else {
        input.checked = true;
      }
      refresh();
      showSelection();
      if (scanId) post("selection", { id: scanId, pending: [...pending] });
    });
    label.append(input, element("span", "保留"));
    row.append(label);
    return row;
  }

  choices.addEventListener("toggle", () => {
    if (!choices.open || choices.childElementCount > 1) return;
    const list = element("ul", "", "files");
    let cursor = 0;
    const more = element("button", "顯示更多檔案", "secondary file-more");
    more.type = "button";
    function appendFiles() {
      const next = group.files.slice(cursor, cursor + 100);
      list.append(...next.map(fileRow));
      cursor += next.length;
      more.hidden = cursor === group.files.length;
      refresh();
    }
    more.addEventListener("click", appendFiles);
    if (!cleanupFinished) choices.append(element("p", "每組至少保留一份。未勾選的檔案會列為待移動。", "selection-hint"));
    choices.append(list, more);
    appendFiles();
  });
  card.append(head, keep, choices);
  refresh();
  return card;
}

function appendGroups() {
  const next = groups.slice(rendered, rendered + pageSize).map(groupCard);
  byId("groups").append(...next);
  rendered += next.length;
  byId("more").hidden = rendered >= groups.length;
}

function savedStatus(ok) {
  const status = byId("session-status");
  status.hidden = false;
  status.textContent = ok ? sessionCaption : "無法儲存目前狀態，重開後可能會回到上次儲存的內容。";
  status.classList.toggle("session-warning", !ok);
}

function showResults(message) {
  resetResults();
  scanId = message.id;
  if (message.restored) {
    folder = message.root;
    byId("folder-path").textContent = folder;
    byId("extensions").value = message.extensions ?? "";
    byId("recursive").checked = message.recursive ?? true;
  }
  setBusy(false);
  const date = new Intl.DateTimeFormat("zh-TW", { dateStyle: "medium", timeStyle: "short" });
  sessionCaption = (message.restored ? "已載入上次掃描" : "掃描與勾選已儲存")
    + " · " + date.format(new Date(message.savedAt * 1000));
  savedStatus(message.saved);
  const savedPending = Array.isArray(message.pending) ? new Set(message.pending) : null;
  groups = message.groups.map(({ keep, copies, size }) => {
    const files = [keep, ...copies];
    const retained = new Set();
    for (const file of files) {
      if (savedPending ? savedPending.has(file.path) : file !== keep) {
        pending.add(file.path);
        pendingBytes += size;
      } else {
        retained.add(file);
      }
    }
    return { files, retained, size };
  });
  showSelection();
  byId("metrics").hidden = false;
  byId("scanned").textContent = number.format(message.scanned);
  byId("group-count").textContent = number.format(groups.length);
  if (message.skipped) {
    showIssues("有 " + number.format(message.skipped) + " 個項目無法讀取或在掃描時變更", message.issues);
  }
  if (!groups.length) {
    state("找不到重複檔案", "可調整副檔名、包含子資料夾，或選擇其他資料夾再掃描。");
    return;
  }
  byId("status").hidden = true;
  byId("trash").hidden = false;
  if (message.cleanup === "finished" && message.outcome) {
    showCleanup(message.outcome);
  } else {
    appendGroups();
    if (message.cleanup === "running") {
      byId("trash").hidden = true;
      byId("groups").disabled = true;
      state("上次清理中斷", "重新掃描以確認哪些檔案仍在原位。");
    }
  }
}

function showCleanup(message) {
  setBusy(false);
  byId("trash").hidden = true;
  cleanupFinished = true;
  removed = new Set(message.moved);
  let movedBytes = 0;
  for (const group of groups) {
    for (const file of group.files) {
      if (removed.has(file.path)) movedBytes += group.size;
    }
  }
  byId("size-label").textContent = "已移動大小";
  byId("copy-size").textContent = bytes(movedBytes);
  byId("groups").replaceChildren();
  rendered = 0;
  appendGroups();
  state("副本整理完成", "已將 " + number.format(removed.size) + " 份副本移到垃圾桶。");
  if (message.failed.length) {
    showIssues("有 " + number.format(message.failed.length) + " 份副本未移動",
      message.failed.map(({ path, reason }) => path + " · " + reason));
  }
}

window.receive = (message) => {
  switch (message.type) {
    case "folder":
      folder = message.path;
      byId("folder-path").textContent = folder;
      resetResults();
      setBusy(false);
      state("準備掃描", "按下「開始掃描」檢查指定資料夾。");
      break;
    case "started":
      setBusy(true);
      byId("error").hidden = true;
      if (message.action === "scan") {
        resetResults();
        state("正在尋找檔案", "正在開啟資料夾…", null);
      } else {
        state("正在移動副本", "重新確認每組保留檔案與副本的內容。", null);
      }
      break;
    case "progress": {
      if (message.phase === "enumerate") {
        const found = number.format(message.found);
        const folders = number.format(message.folders);
        const visited = number.format(message.done);
        state("正在尋找檔案", "已讀取 " + folders + " 個資料夾、檢查 " + visited + " 個項目，找到 " + found + " 個符合的檔案。", null);
        break;
      }
      const titles = {
        sample: "正在篩選同大小的檔案", hash: "正在計算完整雜湊",
        verify: "正在逐位元組確認", trash: "正在移動副本"
      };
      const progress = Math.min(1, message.done / message.total);
      const percent = number.format(Math.floor(progress * 100)) + "%";
      const detail = message.phase === "trash"
        ? number.format(message.done) + "／" + number.format(message.total) + " 份 · " + percent
        : "本階段進度 " + percent;
      state(titles[message.phase], detail, progress);
      break;
    }
    case "result":
      showResults(message);
      break;
    case "trashed":
      showCleanup(message);
      break;
    case "saved":
      savedStatus(message.ok);
      break;
    case "cleanupBlocked":
      setBusy(false);
      byId("status").hidden = true;
      if (message.failed?.length) {
        showIssues("有 " + number.format(message.failed.length) + " 份副本未移動",
          message.failed.map(({ path, reason }) => path + " · " + reason));
      }
      showError(message.message);
      break;
    case "selectionError":
      showError(message.message);
      break;
    case "error":
      setBusy(false);
      if (groups.length) byId("trash").hidden = true;
      state("處理未完成", "請檢查下方訊息後重新掃描。");
      showError(message.message);
      break;
  }
};

byId("choose").addEventListener("click", () => post("choose"));
byId("scan-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (folder && !busy) {
    post("scan", { extensions: byId("extensions").value, recursive: byId("recursive").checked });
  }
});
byId("trash").addEventListener("click", () => {
  if (!busy && !cleanupFinished && pending.size) post("trash", { paths: [...pending] });
});
byId("more").addEventListener("click", appendGroups);

if (window.webkit?.messageHandlers?.duplicateFinder) post("ready");
