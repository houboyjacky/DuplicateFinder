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
  for (const id of ["choose", "extensions", "recursive", "trash"]) byId(id).disabled = busy;
  byId("scan").disabled = busy || !folder;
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
  groups = [];
  rendered = 0;
  cleanupFinished = false;
  removed = new Set();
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

function groupCard(group) {
  const card = element("article", "", "group");
  const head = element("div", "", "group-head");
  head.append(element("h3", group.keep.name), element("span", bytes(group.size) + "／份"));
  const keep = element("div", "", "kept");
  const location = element("div");
  location.append(element("strong", "保留資料夾"), element("span", group.keep.folder, "path"));
  const reveal = element("button", "在 Finder 顯示", "secondary");
  reveal.type = "button";
  reveal.addEventListener("click", () => post("reveal", { path: group.keep.path }));
  keep.append(location, reveal);

  const copies = element("details");
  const movedCount = group.copies.filter((copy) => removed.has(copy.path)).length;
  const caption = cleanupFinished
    ? "已移動 " + number.format(movedCount) + "／" + number.format(group.copies.length) + " 份副本"
    : number.format(group.copies.length) + " 份副本";
  copies.append(element("summary", caption));
  copies.addEventListener("toggle", () => {
    if (!copies.open || copies.childElementCount > 1) return;
    const list = element("ul", "", "files");
    let cursor = 0;
    const more = element("button", "顯示更多副本", "secondary");
    more.type = "button";
    function appendCopies() {
      const end = Math.min(cursor + 100, group.copies.length);
      for (; cursor < end; cursor += 1) {
        const copy = group.copies[cursor];
        const item = element("li", copy.name);
        item.append(element("span", copy.folder, "path"));
        if (cleanupFinished) {
          item.append(element("strong", removed.has(copy.path) ? "已移到垃圾桶" : "未移動", "path"));
        }
        list.append(item);
      }
      more.hidden = cursor === group.copies.length;
    }
    more.addEventListener("click", appendCopies);
    copies.append(list, more);
    appendCopies();
  });
  card.append(head, keep, copies);
  return card;
}

function appendGroups() {
  const next = groups.slice(rendered, rendered + pageSize).map(groupCard);
  byId("groups").append(...next);
  rendered += next.length;
  byId("more").hidden = rendered >= groups.length;
}

function showResults(message) {
  resetResults();
  setBusy(false);
  groups = message.groups;
  byId("metrics").hidden = false;
  byId("scanned").textContent = number.format(message.scanned);
  byId("group-count").textContent = number.format(groups.length);
  byId("copy-size").textContent = bytes(groups.reduce((sum, group) => sum + group.size * group.copies.length, 0));
  if (message.skipped) {
    showIssues("有 " + number.format(message.skipped) + " 個項目無法讀取或在掃描時變更", message.issues);
  }
  if (!groups.length) {
    state("找不到重複檔案", "可調整副檔名、包含子資料夾，或選擇其他資料夾再掃描。");
    return;
  }
  byId("status").hidden = true;
  byId("trash").hidden = false;
  appendGroups();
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
        state("正在尋找檔案", "讀取資料夾中…", null);
      } else {
        state("正在移動副本", "重新確認每組保留檔案與副本的內容。", null);
      }
      break;
    case "progress": {
      const titles = { enumerate: "正在尋找檔案", compare: "正在比對內容", trash: "正在移動副本" };
      const count = number.format(message.done);
      const detail = message.total === null
        ? "已找到 " + count + " 個檔案"
        : "已處理 " + count + "／" + number.format(message.total) + " 個檔案";
      state(titles[message.phase], detail, message.total > 0 && message.done < message.total
        ? message.done / message.total : null);
      break;
    }
    case "result":
      showResults(message);
      break;
    case "trashed":
      setBusy(false);
      byId("trash").hidden = true;
      cleanupFinished = true;
      removed = new Set(message.moved);
      byId("groups").replaceChildren();
      rendered = 0;
      appendGroups();
      state("副本整理完成", "已將 " + number.format(removed.size) + " 份副本移到垃圾桶。");
      if (message.failed.length) {
        showIssues("有 " + number.format(message.failed.length) + " 份副本未移動",
          message.failed.map(({ path, reason }) => path + " · " + reason));
      }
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
byId("trash").addEventListener("click", () => post("trash"));
byId("more").addEventListener("click", appendGroups);
