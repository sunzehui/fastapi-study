(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(root);
  } else {
    root.KnowledgeDemo = factory(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  const SUPPORTED_SUFFIXES = [".pdf", ".docx", ".txt", ".md", ".markdown"];
  const EMBED_DIM = 512;
  const STEP_MS = 450;
  const DEBOUNCE_MS = 400;
  const TEXT_DISPLAY_LIMIT = 100000;
  const CHUNK_DISPLAY_LIMIT = 200;
  const MAX_CHUNK_SIZE = 8000;
  const MODE_LABELS = {
    fixed: "固定长度",
    line: "按换行",
    paragraph: "按段落",
  };

  function suffixOf(name) {
    const index = String(name).lastIndexOf(".");
    return index === -1 ? "" : String(name).slice(index).toLowerCase();
  }

  function isSupportedFile(name) {
    return SUPPORTED_SUFFIXES.includes(suffixOf(name));
  }

  function isChunkMode(mode) {
    return Object.hasOwn(MODE_LABELS, mode);
  }

  function validateChunkParams(size, overlap) {
    if (!Number.isInteger(size) || size <= 0) {
      return "Chunk Size 必须是大于 0 的整数";
    }
    if (size > MAX_CHUNK_SIZE) {
      return `Chunk Size 不能超过 ${MAX_CHUNK_SIZE}`;
    }
    if (!Number.isInteger(overlap) || overlap < 0) {
      return "Chunk Overlap 必须是不小于 0 的整数";
    }
    if (overlap >= size) {
      return "Chunk Overlap 必须小于 Chunk Size";
    }
    return null;
  }

  function buildSplitBody(text, params) {
    return {
      text,
      mode: params.mode,
      size: params.size,
      overlap: params.overlap,
    };
  }

  function formatBytes(bytes) {
    const value = Number(bytes);
    if (!Number.isFinite(value) || value < 0) return "—";
    if (value < 1024) return `${Math.round(value)} B`;
    const units = ["KB", "MB", "GB"];
    let size = value;
    for (let index = 0; index < units.length; index += 1) {
      size /= 1024;
      const digits = size < 10 ? 1 : 0;
      if (Number(size.toFixed(digits)) < 1024 || index === units.length - 1) {
        return `${size.toFixed(digits)} ${units[index]}`;
      }
    }
    return `${size.toFixed(0)} GB`;
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  async function readError(response) {
    try {
      const data = await response.json();
      if (Array.isArray(data.detail)) {
        return data.detail
          .map((item) => (item.msg || String(item)).replace(/^Value error, /, ""))
          .join("；");
      }
      if (typeof data.detail === "string" && data.detail) {
        return data.detail;
      }
      return `请求失败（${response.status}）`;
    } catch {
      return `请求失败（${response.status}）`;
    }
  }

  function initPage(doc = root.document) {
    if (!doc) return;

    const dropzone = doc.getElementById("dropzone");
    const input = doc.getElementById("file-input");
    const fileError = doc.getElementById("file-error");
    const modeInput = doc.getElementById("chunk-mode");
    const sizeInput = doc.getElementById("chunk-size");
    const overlapInput = doc.getElementById("chunk-overlap");
    const paramError = doc.getElementById("param-error");
    const queue = doc.getElementById("queue");
    const queueEmpty = doc.getElementById("queue-empty");
    const queueStatus = doc.getElementById("queue-status");
    const clearButton = doc.getElementById("clear");
    const previewPanel = doc.getElementById("preview");
    const previewEmpty = doc.getElementById("preview-empty");
    const previewName = doc.getElementById("preview-name");
    const previewStats = doc.getElementById("preview-stats");
    const previewMode = doc.getElementById("preview-mode");
    const previewStatus = doc.getElementById("preview-status");
    const previewError = doc.getElementById("preview-error");
    const previewBody = doc.getElementById("preview-body");
    const previewText = doc.getElementById("preview-text");
    const previewNote = doc.getElementById("preview-note");
    const chunkList = doc.getElementById("chunk-list");
    const chunkNote = doc.getElementById("chunk-note");
    const resplitButton = doc.getElementById("resplit");
    const runButton = doc.getElementById("run");
    const summary = doc.getElementById("summary");
    const summaryNote = doc.getElementById("summary-note");
    const statFiles = doc.getElementById("stat-files");
    const statChunks = doc.getElementById("stat-chunks");

    if (!dropzone || !input || !queue || !runButton || !modeInput) return;

    const state = {
      items: [],
      selectedId: null,
      running: false,
      uploading: 0,
      token: 0,
    };
    let nextId = 1;
    let debounceId = null;

    function showError(element, message) {
      element.textContent = message || "";
      element.hidden = !message;
    }

    function announce(message) {
      if (!queueStatus) return;
      queueStatus.textContent = "";
      setTimeout(() => {
        if (queueStatus) queueStatus.textContent = message;
      }, 0);
    }

    function isReady(item) {
      return item.status === "已解析" || item.status === "已入库";
    }

    function selectedItem() {
      return state.items.find((item) => item.id === state.selectedId) || null;
    }

    function readParams() {
      return {
        mode: modeInput.value,
        size: Number.parseInt(sizeInput.value, 10),
        overlap: Number.parseInt(overlapInput.value, 10),
      };
    }

    function currentParamError() {
      const { mode, size, overlap } = readParams();
      if (!isChunkMode(mode)) return "请选择切分方式";
      return validateChunkParams(size, overlap);
    }

    function refreshControls() {
      const error = currentParamError();
      showError(paramError, error);
      const hasReady = state.items.some(isReady);
      const item = selectedItem();
      runButton.disabled =
        state.running || state.uploading > 0 || !hasReady || Boolean(error);
      clearButton.hidden =
        state.items.length === 0 || state.running || state.uploading > 0;
      dropzone.classList.toggle(
        "is-disabled",
        state.running || state.uploading > 0
      );
      dropzone.setAttribute(
        "aria-disabled",
        state.running || state.uploading > 0 ? "true" : "false"
      );
      input.disabled = state.running || state.uploading > 0;
      sizeInput.disabled = state.running;
      overlapInput.disabled = state.running;
      modeInput.disabled = state.running;
      resplitButton.hidden = !item || !isReady(item);
      resplitButton.disabled = state.running || Boolean(error);
    }

    function showPreviewEmpty(message) {
      state.token += 1;
      previewPanel.hidden = true;
      previewEmpty.hidden = false;
      previewEmpty.textContent = message;
    }

    function showPreviewLoading(item) {
      previewPanel.hidden = false;
      previewEmpty.hidden = true;
      previewName.textContent = item.name;
      previewStats.textContent = `${item.chars} 字符 · 切分中…`;
      previewMode.textContent = MODE_LABELS[readParams().mode] || "";
      previewStatus.hidden = false;
      previewStatus.textContent = "正在切分…";
      previewError.hidden = true;
      previewBody.hidden = true;
    }

    function resetPreview(item) {
      state.token += 1;
      if (!item) {
        showPreviewEmpty(
          state.items.length ? "选择一个文件查看预览" : "还没有选择文件"
        );
        return;
      }
      if (item.status === "解析中") {
        showPreviewEmpty(`正在解析 ${item.name}…`);
        return;
      }
      if (item.status === "解析失败") {
        showPreviewEmpty(`解析失败：${item.error || "未知错误"}`);
        return;
      }
      showPreviewLoading(item);
      scheduleSplit(item.id, 0);
    }

    function createQueueEntry(item) {
      const entry = doc.createElement("li");
      entry.className = "queue-item";
      entry.dataset.id = item.id;

      const row = doc.createElement("div");
      row.className = "file-row";

      const select = doc.createElement("button");
      select.type = "button";
      select.className = "queue-select";
      select.addEventListener("click", () => selectItem(item.id));

      const meta = doc.createElement("span");
      meta.className = "file-meta";
      const name = doc.createElement("span");
      name.className = "file-name";
      name.textContent = item.name;
      const size = doc.createElement("span");
      size.className = "file-size";
      meta.append(name, size);

      const status = doc.createElement("span");
      status.className = "file-status";

      const chunks = doc.createElement("span");
      chunks.className = "file-chunks";

      select.append(meta, status, chunks);

      const remove = doc.createElement("button");
      remove.type = "button";
      remove.className = "remove";
      remove.textContent = "×";
      remove.addEventListener("click", () => removeItem(item.id));

      row.append(select, remove);

      const progress = doc.createElement("div");
      progress.className = "file-progress";
      progress.setAttribute("role", "progressbar");
      progress.setAttribute("aria-valuemin", "0");
      progress.setAttribute("aria-valuemax", "100");
      const bar = doc.createElement("span");
      bar.className = "bar";
      progress.append(bar);

      entry.append(row, progress);
      updateQueueEntry(entry, item);
      return entry;
    }

    function updateQueueEntry(entry, item) {
      entry.dataset.selected = item.id === state.selectedId ? "true" : "false";

      const select = entry.querySelector(".queue-select");
      select.disabled = state.running;
      select.setAttribute(
        "aria-pressed",
        item.id === state.selectedId ? "true" : "false"
      );
      select.setAttribute("aria-label", `预览 ${item.name}`);

      entry.querySelector(".file-name").textContent = item.name;
      entry.querySelector(".file-size").textContent =
        item.chars == null
          ? formatBytes(item.size)
          : `${formatBytes(item.size)} · ${item.chars} 字符`;

      const status = entry.querySelector(".file-status");
      status.textContent = item.status;
      status.dataset.state = isReady(item)
        ? "done"
        : item.status === "解析失败"
          ? "error"
          : "pending";
      status.title = item.error || "";

      entry.querySelector(".file-chunks").textContent =
        item.chunkCount == null ? "" : `${item.chunkCount} 块`;

      const remove = entry.querySelector(".remove");
      remove.disabled = state.running;
      remove.setAttribute("aria-label", `移除 ${item.name}`);

      entry
        .querySelector(".file-progress")
        .setAttribute("aria-valuenow", String(item.progress));
      entry.querySelector(".bar").style.width = `${item.progress}%`;
    }

    function renderQueue() {
      queueEmpty.hidden = state.items.length !== 0;

      const existing = new Map(
        Array.from(queue.children, (entry) => [entry.dataset.id, entry])
      );
      let previous = null;
      for (const item of state.items) {
        let entry = existing.get(item.id);
        if (entry) existing.delete(item.id);
        else entry = createQueueEntry(item);
        updateQueueEntry(entry, item);

        const expected = previous ? previous.nextSibling : queue.firstChild;
        if (entry !== expected) queue.insertBefore(entry, expected);
        previous = entry;
      }
      for (const entry of existing.values()) entry.remove();
    }

    function renderPreview(item, data) {
      previewPanel.hidden = false;
      previewEmpty.hidden = true;
      previewName.textContent = item.name;
      previewStats.textContent = `${data.char_count} 字符 · ${data.chunk_count} 块`;
      previewMode.textContent = MODE_LABELS[data.mode];
      previewStatus.hidden = true;
      previewError.hidden = true;
      previewBody.hidden = false;

      previewText.textContent = item.text.slice(0, TEXT_DISPLAY_LIMIT);
      previewNote.hidden = item.text.length <= TEXT_DISPLAY_LIMIT;
      previewNote.textContent = `仅展示前 ${TEXT_DISPLAY_LIMIT.toLocaleString()} 字符，完整文本仍参与切分。`;

      chunkList.replaceChildren();
      chunkNote.hidden = true;

      if (data.chunks.length === 0) {
        const empty = doc.createElement("li");
        empty.className = "empty";
        empty.textContent = "没有可切分的文本";
        chunkList.append(empty);
        return;
      }

      for (const chunk of data.chunks.slice(0, CHUNK_DISPLAY_LIMIT)) {
        const entry = doc.createElement("li");
        entry.className = "chunk-item";
        const head = doc.createElement("span");
        head.className = "chunk-head";
        head.textContent = `#${chunk.index + 1} · ${chunk.chars} 字`;
        const text = doc.createElement("p");
        text.className = "chunk-text";
        text.textContent = chunk.text;
        entry.append(head, text);
        chunkList.append(entry);
      }

      if (data.chunk_count > CHUNK_DISPLAY_LIMIT) {
        chunkNote.hidden = false;
        chunkNote.textContent = `仅展示前 ${CHUNK_DISPLAY_LIMIT} 块，共 ${data.chunk_count} 块。`;
      }
    }

    async function requestSplit(text, params) {
      const response = await fetch("/api/knowledge/split", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildSplitBody(text, params)),
      });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function runSplit() {
      const item = selectedItem();
      if (!item || !isReady(item) || state.running) return;
      const params = readParams();
      if (currentParamError()) return;
      if (debounceId != null) {
        clearTimeout(debounceId);
        debounceId = null;
      }

      const token = ++state.token;
      showPreviewLoading(item);

      try {
        const data = await requestSplit(item.text, params);
        if (token !== state.token) return;
        item.chunkCount = data.chunk_count;
        renderPreview(item, data);
        renderQueue();
      } catch (err) {
        if (token !== state.token) return;
        previewStatus.hidden = true;
        previewBody.hidden = true;
        previewError.hidden = false;
        previewError.textContent = err.message;
      }
    }

    function scheduleSplit(itemId, delay = DEBOUNCE_MS) {
      const item = state.items.find((entry) => entry.id === itemId);
      if (!item || !isReady(item)) return;
      if (debounceId != null) clearTimeout(debounceId);
      debounceId = setTimeout(() => {
        debounceId = null;
        if (state.selectedId === itemId) runSplit();
      }, delay);
    }

    async function uploadItem(item, file) {
      state.uploading += 1;
      refreshControls();
      try {
        const form = new FormData();
        form.append("file", file, file.name);
        const response = await fetch("/api/knowledge/upload", {
          method: "POST",
          body: form,
        });
        if (!response.ok) throw new Error(await readError(response));
        const data = await response.json();
        if (!state.items.includes(item)) return;
        item.text = data.text;
        item.chars = data.chars;
        item.status = "已解析";
        if (!state.selectedId) state.selectedId = item.id;
      } catch (err) {
        if (!state.items.includes(item)) return;
        item.status = "解析失败";
        item.error = err.message;
      } finally {
        state.uploading -= 1;
        renderQueue();
        refreshControls();
        if (!state.items.includes(item)) return;
        announce(
          item.status === "已解析"
            ? `${item.name} 解析完成`
            : `${item.name} 解析失败：${item.error}`
        );
        if (state.selectedId === item.id) resetPreview(item);
      }
    }

    async function addFiles(fileList) {
      if (state.running || !fileList) return;
      summary.hidden = true;
      summaryNote.hidden = true;
      const rejected = [];
      const accepted = [];
      for (const file of fileList) {
        if (isSupportedFile(file.name)) accepted.push(file);
        else rejected.push(file.name);
      }
      showError(
        fileError,
        rejected.length ? `已忽略不支持的文件：${rejected.join("、")}` : ""
      );

      for (const file of accepted) {
        const item = {
          id: String(nextId++),
          name: file.name,
          size: file.size,
          text: "",
          chars: null,
          status: "解析中",
          error: null,
          chunkCount: null,
          progress: 0,
        };
        state.items.push(item);
        renderQueue();
        refreshControls();
        await uploadItem(item, file);
      }
    }

    function selectItem(id) {
      if (state.running) return;
      state.selectedId = id;
      renderQueue();
      refreshControls();
      resetPreview(selectedItem());
    }

    function removeItem(id) {
      if (state.running) return;
      const focusedRow = doc.activeElement
        ? doc.activeElement.closest(".queue-item")
        : null;
      const hadFocus = focusedRow?.dataset.id === id;
      const target = state.items.find((item) => item.id === id);
      state.items = state.items.filter((item) => item.id !== id);
      if (state.selectedId === id) {
        const next = state.items.find(isReady) || state.items[0] || null;
        state.selectedId = next ? next.id : null;
      }
      if (debounceId != null) {
        clearTimeout(debounceId);
        debounceId = null;
      }
      state.token += 1;
      summary.hidden = true;
      summaryNote.hidden = true;
      renderQueue();
      refreshControls();
      resetPreview(selectedItem());
      if (hadFocus) {
        const nextRow = queue.querySelector(".queue-select");
        if (nextRow) nextRow.focus();
        else dropzone.focus();
      }
      if (target) announce(`已移除 ${target.name}`);
    }

    function onParamsChanged() {
      state.token += 1;
      refreshControls();
      const item = selectedItem();
      if (!item || !isReady(item) || currentParamError()) return;
      showPreviewLoading(item);
      scheduleSplit(item.id);
    }

    async function run() {
      const error = currentParamError();
      if (error || state.running) {
        showError(paramError, error);
        return;
      }
      const ready = state.items.filter(isReady);
      if (ready.length === 0) return;

      if (debounceId != null) {
        clearTimeout(debounceId);
        debounceId = null;
      }
      state.token += 1;
      state.running = true;
      summary.hidden = true;
      summaryNote.hidden = true;
      refreshControls();
      renderQueue();

      const params = readParams();
      const runnable = [];
      const failed = [];
      const notReady = state.items.length - ready.length;
      let empty = 0;

      try {
        for (const item of ready) {
          try {
            const data = await requestSplit(item.text, params);
            if (data.chunk_count === 0) {
              empty += 1;
              continue;
            }
            item.chunkCount = data.chunk_count;
            runnable.push(item);
          } catch (err) {
            failed.push(`${item.name}（${err.message}）`);
          }
        }

        for (const item of runnable) {
          const steps = [
            { status: "解析中", progress: 20 },
            { status: "切分中", progress: 45 },
            { status: "向量化中", progress: 75 },
            { status: "入库中", progress: 92 },
          ];
          for (const step of steps) {
            item.status = step.status;
            item.progress = step.progress;
            renderQueue();
            await sleep(STEP_MS);
          }
          item.status = "已入库";
          item.progress = 100;
          renderQueue();
        }

        const totalChunks = runnable.reduce(
          (sum, item) => sum + (item.chunkCount || 0),
          0
        );
        statFiles.textContent = String(runnable.length);
        statChunks.textContent = String(totalChunks);

        const reasons = [];
        if (notReady) reasons.push(`未解析成功 ${notReady} 个`);
        if (empty) reasons.push(`没有可切分文本 ${empty} 个`);
        if (failed.length) {
          reasons.push(`切分失败 ${failed.length} 个：${failed.join("、")}`);
        }
        const skipped = notReady + empty + failed.length;
        summaryNote.hidden = skipped === 0;
        summaryNote.textContent = skipped
          ? `已跳过 ${skipped} 个文件（${reasons.join("；")}）。`
          : "";
        summary.hidden = false;
        announce(`入库完成：${runnable.length} 个文件，${totalChunks} 块`);
      } finally {
        state.running = false;
        refreshControls();
        renderQueue();
        resetPreview(selectedItem());
      }
    }

    function canPickFiles() {
      return !state.running && state.uploading === 0;
    }

    dropzone.addEventListener("click", (event) => {
      if (event.target === input) return;
      if (canPickFiles()) input.click();
    });
    dropzone.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        if (canPickFiles()) input.click();
      }
    });
    dropzone.addEventListener("dragover", (event) => {
      event.preventDefault();
      if (canPickFiles()) dropzone.classList.add("is-dragover");
    });
    dropzone.addEventListener("dragleave", () => {
      dropzone.classList.remove("is-dragover");
    });
    dropzone.addEventListener("drop", (event) => {
      event.preventDefault();
      dropzone.classList.remove("is-dragover");
      if (canPickFiles()) addFiles(event.dataTransfer?.files);
    });
    input.addEventListener("change", () => {
      addFiles(input.files);
      input.value = "";
    });
    sizeInput.addEventListener("input", onParamsChanged);
    overlapInput.addEventListener("input", onParamsChanged);
    modeInput.addEventListener("change", onParamsChanged);
    resplitButton.addEventListener("click", runSplit);
    runButton.addEventListener("click", run);
    clearButton.addEventListener("click", () => {
      state.items = [];
      state.selectedId = null;
      if (debounceId != null) {
        clearTimeout(debounceId);
        debounceId = null;
      }
      state.token += 1;
      summary.hidden = true;
      summaryNote.hidden = true;
      showError(fileError, "");
      renderQueue();
      refreshControls();
      resetPreview(null);
      announce("已清空文件列表");
    });

    refreshControls();
    renderQueue();
    resetPreview(null);
  }

  const api = {
    SUPPORTED_SUFFIXES,
    EMBED_DIM,
    MODE_LABELS,
    MAX_CHUNK_SIZE,
    isSupportedFile,
    isChunkMode,
    validateChunkParams,
    buildSplitBody,
    formatBytes,
    readError,
    initPage,
  };

  if (typeof root.document !== "undefined") {
    if (root.document.readyState === "loading") {
      root.document.addEventListener("DOMContentLoaded", () => initPage());
    } else {
      initPage();
    }
  }

  return api;
});
