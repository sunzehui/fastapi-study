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

  function suffixOf(name) {
    const index = String(name).lastIndexOf(".");
    return index === -1 ? "" : String(name).slice(index).toLowerCase();
  }

  function isSupportedFile(name) {
    return SUPPORTED_SUFFIXES.includes(suffixOf(name));
  }

  function validateChunkParams(size, overlap) {
    if (!Number.isInteger(size) || size <= 0) {
      return "Chunk Size 必须是大于 0 的整数";
    }
    if (!Number.isInteger(overlap) || overlap < 0) {
      return "Chunk Overlap 必须是不小于 0 的整数";
    }
    if (overlap >= size) {
      return "Chunk Overlap 必须小于 Chunk Size";
    }
    return null;
  }

  function estimateChunks(bytes, size, overlap) {
    if (bytes <= 0) return 1;
    return Math.max(1, Math.ceil(bytes / (size - overlap)));
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    const units = ["KB", "MB", "GB"];
    let value = bytes;
    let unit = "B";
    for (const next of units) {
      if (value < 1024) break;
      value /= 1024;
      unit = next;
    }
    return `${value.toFixed(value < 10 ? 1 : 0)} ${unit}`;
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function initPage(doc = root.document) {
    if (!doc) return;

    const dropzone = doc.getElementById("dropzone");
    const input = doc.getElementById("file-input");
    const fileError = doc.getElementById("file-error");
    const sizeInput = doc.getElementById("chunk-size");
    const overlapInput = doc.getElementById("chunk-overlap");
    const paramError = doc.getElementById("param-error");
    const queue = doc.getElementById("queue");
    const queueEmpty = doc.getElementById("queue-empty");
    const clearButton = doc.getElementById("clear");
    const runButton = doc.getElementById("run");
    const summary = doc.getElementById("summary");
    const statFiles = doc.getElementById("stat-files");
    const statChunks = doc.getElementById("stat-chunks");

    if (!dropzone || !input || !queue || !runButton) return;

    const state = { items: [], running: false };
    let nextId = 1;

    function showError(element, message) {
      element.textContent = message || "";
      element.hidden = !message;
    }

    function readParams() {
      return {
        size: Number.parseInt(sizeInput.value, 10),
        overlap: Number.parseInt(overlapInput.value, 10),
      };
    }

    function refreshControls() {
      const { size, overlap } = readParams();
      const error = validateChunkParams(size, overlap);
      showError(paramError, error);
      runButton.disabled =
        state.running || state.items.length === 0 || Boolean(error);
      clearButton.hidden = state.items.length === 0 || state.running;
      dropzone.classList.toggle("is-disabled", state.running);
      dropzone.setAttribute("aria-disabled", state.running ? "true" : "false");
      input.disabled = state.running;
      sizeInput.disabled = state.running;
      overlapInput.disabled = state.running;
    }

    function addFiles(fileList) {
      if (state.running || !fileList) return;
      const rejected = [];
      for (const file of fileList) {
        if (!isSupportedFile(file.name)) {
          rejected.push(file.name);
          continue;
        }
        state.items.push({
          id: String(nextId++),
          name: file.name,
          size: file.size,
          chunks: null,
          status: "待入库",
          progress: 0,
        });
      }
      showError(
        fileError,
        rejected.length ? `已忽略不支持的文件：${rejected.join("、")}` : ""
      );
      renderQueue();
      refreshControls();
    }

    function removeItem(id) {
      if (state.running) return;
      state.items = state.items.filter((item) => item.id !== id);
      renderQueue();
      refreshControls();
    }

    function renderQueue() {
      queue.replaceChildren();
      queueEmpty.hidden = state.items.length !== 0;

      for (const item of state.items) {
        const entry = doc.createElement("li");
        entry.className = "queue-item";

        const row = doc.createElement("div");
        row.className = "file-row";

        const meta = doc.createElement("div");
        meta.className = "file-meta";
        const name = doc.createElement("span");
        name.className = "file-name";
        name.textContent = item.name;
        const size = doc.createElement("span");
        size.className = "file-size";
        size.textContent = formatBytes(item.size);
        meta.append(name, size);

        const status = doc.createElement("span");
        status.className = "file-status";
        status.textContent = item.status;
        status.dataset.state = item.progress === 100 ? "done" : "pending";

        const chunks = doc.createElement("span");
        chunks.className = "file-chunks";
        chunks.textContent = item.chunks == null ? "" : `≈${item.chunks} 块`;

        const remove = doc.createElement("button");
        remove.type = "button";
        remove.className = "remove";
        remove.textContent = "×";
        remove.setAttribute("aria-label", `移除 ${item.name}`);
        remove.disabled = state.running;
        remove.addEventListener("click", () => removeItem(item.id));

        row.append(meta, status, chunks, remove);

        const progress = doc.createElement("div");
        progress.className = "file-progress";
        progress.setAttribute("role", "progressbar");
        progress.setAttribute("aria-valuemin", "0");
        progress.setAttribute("aria-valuemax", "100");
        progress.setAttribute("aria-valuenow", String(item.progress));
        const bar = doc.createElement("span");
        bar.className = "bar";
        bar.style.width = `${item.progress}%`;
        progress.append(bar);

        entry.append(row, progress);
        queue.append(entry);
      }
    }

    async function run() {
      const { size, overlap } = readParams();
      const error = validateChunkParams(size, overlap);
      if (error || state.running || state.items.length === 0) {
        showError(paramError, error);
        return;
      }

      state.running = true;
      summary.hidden = true;
      refreshControls();

      for (const item of state.items) {
        item.chunks = estimateChunks(item.size, size, overlap);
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

      const totalChunks = state.items.reduce((sum, item) => sum + item.chunks, 0);
      statFiles.textContent = String(state.items.length);
      statChunks.textContent = String(totalChunks);
      summary.hidden = false;
      state.running = false;
      refreshControls();
    }

    dropzone.addEventListener("click", () => {
      if (!state.running) input.click();
    });
    dropzone.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        if (!state.running) input.click();
      }
    });
    dropzone.addEventListener("dragover", (event) => {
      event.preventDefault();
      if (!state.running) dropzone.classList.add("is-dragover");
    });
    dropzone.addEventListener("dragleave", () => {
      dropzone.classList.remove("is-dragover");
    });
    dropzone.addEventListener("drop", (event) => {
      event.preventDefault();
      dropzone.classList.remove("is-dragover");
      addFiles(event.dataTransfer?.files);
    });
    input.addEventListener("change", () => {
      addFiles(input.files);
      input.value = "";
    });
    sizeInput.addEventListener("input", refreshControls);
    overlapInput.addEventListener("input", refreshControls);
    runButton.addEventListener("click", run);
    clearButton.addEventListener("click", () => {
      state.items = [];
      summary.hidden = true;
      renderQueue();
      refreshControls();
    });

    refreshControls();
  }

  const api = {
    SUPPORTED_SUFFIXES,
    EMBED_DIM,
    isSupportedFile,
    validateChunkParams,
    estimateChunks,
    formatBytes,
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
