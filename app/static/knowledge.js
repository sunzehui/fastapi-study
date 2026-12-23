(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(root);
  } else {
    root.KnowledgeDemo = factory(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  const SUPPORTED_SUFFIXES = [".pdf", ".docx", ".epub", ".txt", ".md", ".markdown"];
  const EMBED_DIM = 512;
  const STEP_MS = 450;
  const DEBOUNCE_MS = 400;
  const TEXT_DISPLAY_LIMIT = 100000;
  const CHUNK_DISPLAY_LIMIT = 200;
  const MAX_CHUNK_SIZE = 8000;
  const MAX_CHUNK_OVERLAP_PERCENT = 99;
  const DEFAULT_CHUNK_OVERLAP_PERCENT = 50;
  const MAX_EMBED_CHUNKS = 2500;
  const EMBED_PROGRESS_START = 75;
  const EMBED_PROGRESS_END = 90;
  const MAX_SEARCH_TOP_K = 20;
  const ITEM_PAGE_SIZE = 20;
  const MAX_ITEMS_LIMIT = 100;
  const MAX_BASE_NAME_LEN = 32;
  const MODE_LABELS = {
    fixed: "固定长度",
    line: "按换行",
    paragraph: "按段落",
  };

  function normalizeFileName(name) {
    const value = String(name);
    return value.toLowerCase().endsWith(".epub.zip")
      ? value.slice(0, -".zip".length)
      : value;
  }

  function suffixOf(name) {
    const index = String(name).lastIndexOf(".");
    return index === -1 ? "" : String(name).slice(index).toLowerCase();
  }

  function isSupportedFile(name) {
    return SUPPORTED_SUFFIXES.includes(suffixOf(normalizeFileName(name)));
  }

  function isChunkMode(mode) {
    return Object.hasOwn(MODE_LABELS, mode);
  }

  function overlapFromPercent(size, percent) {
    return Math.floor((size * percent) / 100);
  }

  function validateChunkParams(size, overlapPercent) {
    if (!Number.isInteger(size) || size <= 0) {
      return "Chunk Size 必须是大于 0 的整数";
    }
    if (size > MAX_CHUNK_SIZE) {
      return `Chunk Size 不能超过 ${MAX_CHUNK_SIZE}`;
    }
    if (!Number.isInteger(overlapPercent) || overlapPercent < 0) {
      return "Chunk Overlap 百分比必须是 0–99 的整数";
    }
    if (overlapPercent > MAX_CHUNK_OVERLAP_PERCENT) {
      return "Chunk Overlap 百分比必须小于 100";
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

  function buildEmbedBody(source, chunks) {
    return { source, chunks };
  }

  function embedProgressPercent(done, total) {
    const count = Number(total);
    if (!Number.isFinite(count) || count <= 0) return EMBED_PROGRESS_START;
    const ratio = Math.min(Math.max(Number(done) / count, 0), 1);
    return (
      EMBED_PROGRESS_START +
      Math.round(ratio * (EMBED_PROGRESS_END - EMBED_PROGRESS_START))
    );
  }

  async function readEmbedEvents(body, onProgress) {
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let result = null;

    function handleLine(line) {
      const text = line.trim();
      if (!text) return;
      const event = JSON.parse(text);
      if (event.type === "progress") {
        if (onProgress) onProgress(event.done, event.total);
      } else if (event.type === "error") {
        throw new Error(event.detail || "向量化失败");
      } else if (event.type === "done") {
        result = event;
      }
    }

    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let index;
      while ((index = buffer.indexOf("\n")) !== -1) {
        const line = buffer.slice(0, index);
        buffer = buffer.slice(index + 1);
        handleLine(line);
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) handleLine(buffer);
    if (!result) throw new Error("向量化连接中断");
    return { dim: result.dim, count: result.count, chunks: result.chunks };
  }

  function buildIngestBody(source, points) {
    return { source, points };
  }

  function buildSearchBody(question, topK, mode) {
    return { question, top_k: topK, ...(mode ? { mode } : {}) };
  }

  function routeScore(hit, route) {
    const label = route === "dense" ? "向量相似度" : "BM25 得分";
    const rank = hit[`${route}_rank`];
    return rank == null ? `${label}：未进入候选` :
      `${label} ${hit[`${route}_score`].toFixed(4)} · 第 ${rank} 名`;
  }

  function validateSearchInput(question, topK) {
    if (!String(question).trim()) {
      return "请输入检索问题";
    }
    if (!Number.isInteger(topK) || topK < 1 || topK > MAX_SEARCH_TOP_K) {
      return `Top K 必须是 1–${MAX_SEARCH_TOP_K} 的整数`;
    }
    return null;
  }

  function buildItemsQuery(limit, offset) {
    const params = new URLSearchParams({ limit: String(limit) });
    if (offset != null && offset !== "") {
      params.set("offset", String(offset));
    }
    return `?${params.toString()}`;
  }

  function clearConfirmText(total) {
    return `确定清空知识库中全部 ${total} 块？此操作不可撤销。`;
  }

  function buildBasePath(name) {
    return `/api/knowledge/bases/${encodeURIComponent(String(name))}`;
  }

  function buildRenamePath(name) {
    return `${buildBasePath(name)}/rename`;
  }

  function buildItemPath(name, id) {
    return `${buildBasePath(name)}/items/${encodeURIComponent(String(id))}`;
  }

  function validateBaseName(name) {
    const value = String(name).trim();
    if (!value) return "知识库名称不能为空";
    if (value.length > MAX_BASE_NAME_LEN) {
      return `知识库名称不能超过 ${MAX_BASE_NAME_LEN} 个字符`;
    }
    if (value.includes("/")) return "知识库名称不能包含 /";
    for (const char of value) {
      const code = char.codePointAt(0);
      if (code < 32 || code === 127) return "知识库名称不能包含控制字符";
    }
    return null;
  }

  function baseLabel(base) {
    return `${base.name}（${base.count} 块）`;
  }

  function baseDeleteConfirmText(name, count) {
    return `确定删除知识库「${name}」？其中 ${count} 块将一并删除，不可撤销。`;
  }

  function buildBasePagePath(name) {
    return `/knowledge/base/${encodeURIComponent(String(name))}`;
  }

  function clampStep(step, total) {
    return Math.min(Math.max(1, step), total);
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

  async function requestBases() {
    const response = await fetch("/api/knowledge/bases");
    if (!response.ok) throw new Error(await readError(response));
    return response.json();
  }

  async function requestCreateBase(name) {
    const response = await fetch("/api/knowledge/bases", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    if (!response.ok) throw new Error(await readError(response));
    return response.json();
  }

  async function requestDeleteBase(name) {
    const response = await fetch(buildBasePath(name), { method: "DELETE" });
    if (!response.ok) throw new Error(await readError(response));
    return response.json();
  }

  async function requestRenameBase(oldName, newName) {
    const response = await fetch(buildRenamePath(oldName), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: newName }),
    });
    if (!response.ok) throw new Error(await readError(response));
    return response.json();
  }

  function initDetailPage(doc = root.document, pageBase = "") {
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
    const searchForm = doc.getElementById("search-form");
    const searchQuestion = doc.getElementById("search-question");
    const searchMode = doc.getElementById("search-mode");
    const searchTopK = doc.getElementById("search-top-k");
    const searchSubmit = doc.getElementById("search-submit");
    const searchError = doc.getElementById("search-error");
    const searchStatus = doc.getElementById("search-status");
    const searchEmpty = doc.getElementById("search-empty");
    const searchResults = doc.getElementById("search-results");
    const itemsAll = doc.getElementById("items-all");
    const itemsRefresh = doc.getElementById("items-refresh");
    const itemsClear = doc.getElementById("items-clear");
    const itemsMeta = doc.getElementById("items-meta");
    const itemsStatus = doc.getElementById("items-status");
    const itemsError = doc.getElementById("items-error");
    const itemsEmpty = doc.getElementById("items-empty");
    const itemsList = doc.getElementById("items-list");
    const itemsMore = doc.getElementById("items-more");

    const baseDelete = doc.getElementById("base-delete");
    const baseRename = doc.getElementById("base-rename");
    const baseRecall = doc.getElementById("base-recall");
    const baseItemsAll = doc.getElementById("base-items-all");
    const baseTitle = doc.getElementById("base-title");
    const summaryCollection = doc.getElementById("summary-collection");
    const renameForm = doc.getElementById("rename-form");
    const renameInput = doc.getElementById("rename-input");
    const renameSave = doc.getElementById("rename-save");
    const renameCancel = doc.getElementById("rename-cancel");
    const renameError = doc.getElementById("rename-error");
    const baseMeta = doc.getElementById("base-meta");
    const baseStatus = doc.getElementById("base-status");
    const baseError = doc.getElementById("base-error");

    const editSteps = doc.getElementById("edit-steps");
    const stepPanels = Array.from(doc.querySelectorAll("[data-step-panel]"));
    const stepButtons = editSteps
      ? Array.from(editSteps.querySelectorAll("[data-step-button]"))
      : [];
    const stepPrev = doc.getElementById("step-prev");
    const stepNext = doc.getElementById("step-next");

    if (
      !dropzone ||
      !input ||
      !queue ||
      !runButton ||
      !modeInput ||
      !baseDelete ||
      !baseRename ||
      !baseError ||
      !renameForm ||
      !renameInput ||
      !renameError ||
      !editSteps ||
      stepPanels.length === 0 ||
      !stepPrev ||
      !stepNext
    ) {
      return;
    }

    let currentBase = pageBase;

    const state = {
      items: [],
      selectedId: null,
      running: false,
      uploading: 0,
      searching: false,
      renaming: false,
      itemsLoading: false,
      itemsDeleting: false,
      itemsNextOffset: null,
      itemsTotal: 0,
      itemsToken: 0,
      bases: [],
      baseName: null,
      baseToken: 0,
      step: 1,
      visitedSteps: new Set(),
      token: 0,
    };
    let nextId = 1;
    let debounceId = null;

    function showError(element, message) {
      element.textContent = message || "";
      element.hidden = !message;
    }

    function showStep(next, { focus = false } = {}) {
      const step = clampStep(next, stepPanels.length);
      state.step = step;
      state.visitedSteps.add(step);
      stepPanels.forEach((panel) => {
        panel.hidden = Number(panel.dataset.stepPanel) !== step;
      });
      stepButtons.forEach((button) => {
        const number = Number(button.dataset.stepButton);
        const item = button.closest(".wizard-step");
        if (item) {
          item.classList.toggle("is-current", number === step);
          item.classList.toggle(
            "is-visited",
            number !== step && state.visitedSteps.has(number)
          );
        }
        if (number === step) button.setAttribute("aria-current", "step");
        else button.removeAttribute("aria-current");
      });
      stepPrev.hidden = step === 1;
      stepNext.hidden = step === stepPanels.length;
      if (focus) {
        const target = stepButtons.find(
          (button) => Number(button.dataset.stepButton) === step
        );
        if (target) target.focus();
      }
    }

    function announce(message) {
      if (!queueStatus) return;
      queueStatus.textContent = "";
      setTimeout(() => {
        if (queueStatus) queueStatus.textContent = message;
      }, 0);
    }

    function isReady(item) {
      return (
        item.status === "已解析" ||
        item.status === "已入库" ||
        item.status === "向量化失败" ||
        item.status === "入库失败"
      );
    }

    function isFailed(item) {
      return (
        item.status === "解析失败" ||
        item.status === "向量化失败" ||
        item.status === "入库失败"
      );
    }

    function selectedItem() {
      return state.items.find((item) => item.id === state.selectedId) || null;
    }

    function readNumber(input) {
      const raw = input.value.trim();
      return raw === "" ? Number.NaN : Number(raw);
    }

    function readParams() {
      const size = readNumber(sizeInput);
      const overlapPercent = readNumber(overlapInput);
      return {
        mode: modeInput.value,
        size,
        overlapPercent,
        overlap:
          Number.isInteger(size) && Number.isInteger(overlapPercent)
            ? overlapFromPercent(size, overlapPercent)
            : Number.NaN,
      };
    }

    function currentParamError() {
      const { mode, size, overlapPercent } = readParams();
      if (!isChunkMode(mode)) return "请选择切分方式";
      return validateChunkParams(size, overlapPercent);
    }

    function refreshControls() {
      const error = currentParamError();
      showError(paramError, error);
      const hasReady = state.items.some(isReady);
      const item = selectedItem();
      const hasBase = Boolean(state.baseName);
      const busy =
        state.running ||
        state.uploading > 0 ||
        state.renaming ||
        state.searching ||
        state.itemsDeleting;
      runButton.disabled = busy || !hasBase || !hasReady || Boolean(error);
      baseDelete.disabled = busy || !hasBase;
      baseRename.disabled = busy || !hasBase;
      if (baseRecall) baseRecall.disabled = !hasBase;
      if (baseItemsAll) baseItemsAll.disabled = !hasBase;
      if (!renameForm.hidden) {
        renameInput.disabled = state.renaming;
        renameSave.disabled = state.renaming;
        renameCancel.disabled = state.renaming;
        renameSave.textContent = state.renaming ? "保存中…" : "保存";
      }
      // 空态下检索表单整体禁用（spec「检索表单禁用」）
      searchQuestion.disabled = busy || !hasBase;
      searchMode.disabled = searchTopK.disabled = busy || !hasBase;
      searchSubmit.disabled = busy || !hasBase;
      clearButton.hidden =
        state.items.length === 0 || busy;
      dropzone.classList.toggle(
        "is-disabled",
        busy || !hasBase
      );
      dropzone.setAttribute(
        "aria-disabled",
        busy || !hasBase ? "true" : "false"
      );
      input.disabled = busy || !hasBase;
      sizeInput.disabled = state.running || state.renaming;
      overlapInput.disabled = state.running || state.renaming;
      modeInput.disabled = state.running || state.renaming;
      resplitButton.hidden = !item || !isReady(item);
      resplitButton.disabled = state.running || state.renaming || Boolean(error);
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
          state.items.length
            ? "在「选择文档」步骤点击文件查看预览"
            : "还没有上传文件"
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
      status.dataset.state = isReady(item) && !isFailed(item)
        ? "done"
        : isFailed(item)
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

    async function requestEmbed(source, chunks, onProgress) {
      if (chunks.length > MAX_EMBED_CHUNKS) {
        throw new Error(`块数超过 ${MAX_EMBED_CHUNKS}，无法向量化`);
      }
      const response = await fetch("/api/knowledge/embed/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildEmbedBody(source, chunks)),
      });
      if (!response.ok) throw new Error(await readError(response));
      if (!response.body) throw new Error("当前浏览器不支持流式进度");
      return readEmbedEvents(response.body, onProgress);
    }

    async function requestIngest(base, source, points) {
      const response = await fetch(`${buildBasePath(base)}/ingest`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildIngestBody(source, points)),
      });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function requestSearch(base, question, topK) {
      const response = await fetch(`${buildBasePath(base)}/search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildSearchBody(question, topK, searchMode.value)),
      });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    function clearSearchOutput() {
      showError(searchError, "");
      searchStatus.hidden = true;
      searchStatus.textContent = "";
      searchEmpty.hidden = true;
      searchResults.hidden = true;
      searchResults.replaceChildren();
    }

    function setSearching(flag) {
      state.searching = flag;
      const disabled = flag || state.renaming || !state.baseName;
      searchQuestion.disabled = disabled;
      searchMode.disabled = searchTopK.disabled = disabled;
      searchSubmit.disabled = disabled;
      searchSubmit.textContent = flag ? "检索中…" : "检索";
      if (baseRename) baseRename.disabled = disabled;
      if (baseDelete) baseDelete.disabled = disabled;
    }

    function renderSearchResults(data) {
      searchResults.replaceChildren();
      if (data.hits.length === 0) {
        searchEmpty.hidden = false;
        return;
      }
      searchEmpty.hidden = true;
      searchResults.hidden = false;

      data.hits.forEach((hit, index) => {
        const entry = doc.createElement("li");
        entry.className = "search-hit";

        const head = doc.createElement("div");
        head.className = "hit-head";
        const rank = doc.createElement("span");
        rank.className = "hit-rank";
        rank.textContent = `#${index + 1}`;
        const score = doc.createElement("span");
        score.className = "hit-score";
        const label = hit.rrf_score != null ? "RRF 融合分" :
          hit.bm25_rank != null ? "BM25 得分" : "向量相似度";
        score.textContent = `${label} ${Number(hit.score).toFixed(4)}`;
        const source = doc.createElement("span");
        source.className = "hit-source";
        source.textContent = hit.source || "未知来源";
        source.title = hit.source || "";
        head.append(rank, score, source);

        const text = doc.createElement("p");
        text.className = "hit-text";
        text.textContent = hit.text;

        entry.append(head, text);
        const details = doc.createElement("details");
        details.className = "hit-debug";
        const summary = doc.createElement("summary");
        summary.textContent = `评分详情 · 最终排名 ${hit.rank ?? index + 1}`;
        details.append(summary);
        const lines = [`知识块 ID：${hit.id}`];
        if (hit.dense_rank != null || hit.rrf_score != null) lines.push(routeScore(hit, "dense"));
        if (hit.bm25_rank != null || hit.rrf_score != null) lines.push(routeScore(hit, "bm25"));
        if (hit.rrf_score != null) lines.push(`RRF 融合分 ${hit.rrf_score.toFixed(4)}`);
        for (const line of lines) {
          const row = doc.createElement("div");
          row.textContent = line;
          details.append(row);
        }
        entry.append(details);
        searchResults.append(entry);
      });
    }

    async function runSearch() {
      if (state.searching) return;
      const base = state.baseName;
      if (!base) {
        clearSearchOutput();
        showError(searchError, "请先创建或选择知识库");
        return;
      }
      const baseToken = state.baseToken;
      const question = searchQuestion.value;
      const topK = Number(searchTopK.value);
      const error = validateSearchInput(question, topK);
      if (error) {
        clearSearchOutput();
        showError(searchError, error);
        searchQuestion.focus();
        return;
      }

      clearSearchOutput();
      setSearching(true);
      searchStatus.hidden = false;
      searchStatus.textContent = "检索中…";
      try {
        const data = await requestSearch(base, question.trim(), topK);
        if (baseToken !== state.baseToken) return;
        searchStatus.textContent = `命中 ${data.count} 块`;
        renderSearchResults(data);
        announce(`检索完成：命中 ${data.count} 块`);
      } catch (err) {
        searchStatus.hidden = true;
        showError(searchError, err.message);
      } finally {
        setSearching(false);
        refreshControls();
      }
    }

    async function requestItems(base, limit, offset) {
      const response = await fetch(
        `${buildBasePath(base)}/items${buildItemsQuery(limit, offset)}`
      );
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function requestDeleteItem(base, id) {
      const response = await fetch(buildItemPath(base, id), {
        method: "DELETE",
      });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    async function requestClearItems(base) {
      const response = await fetch(`${buildBasePath(base)}/items`, {
        method: "DELETE",
      });
      if (!response.ok) throw new Error(await readError(response));
      return response.json();
    }

    function resetItemsView(message) {
      // 作废正在进行的条目请求，否则 itemsLoading 早退会让新库永远不加载
      state.itemsToken += 1;
      state.itemsLoading = false;
      state.itemsNextOffset = null;
      state.itemsTotal = 0;
      itemsList.replaceChildren();
      itemsList.hidden = true;
      itemsMeta.hidden = true;
      itemsEmpty.hidden = false;
      itemsEmpty.textContent = message || "知识库还是空的";
      itemsStatus.textContent = "";
      showError(itemsError, "");
      updateItemsControls();
    }

    async function loadBaseInfo() {
      try {
        const data = await requestBases();
        state.bases = data.bases;
        const info = data.bases.find((base) => base.name === currentBase);
        if (!info) throw new Error("知识库不存在");
        showError(baseError, "");
        baseMeta.hidden = false;
        baseMeta.textContent = `共 ${info.count} 块`;
        return true;
      } catch (err) {
        showError(baseError, err.message);
        return false;
      }
    }

    function openRename() {
      const base = state.baseName;
      if (
        !base ||
        state.renaming ||
        state.running ||
        state.uploading > 0 ||
        state.searching ||
        state.itemsDeleting
      ) {
        return;
      }
      showError(renameError, "");
      renameInput.value = base;
      renameForm.hidden = false;
      baseRename.hidden = true;
      refreshControls();
      renameInput.focus();
      renameInput.select();
    }

    function closeRename() {
      renameForm.hidden = true;
      baseRename.hidden = false;
      showError(renameError, "");
      refreshControls();
    }

    async function submitRename(event) {
      if (event) event.preventDefault();
      const oldName = state.baseName;
      if (!oldName || state.renaming) return;
      const error = validateBaseName(renameInput.value);
      if (error) {
        showError(renameError, error);
        renameInput.focus();
        return;
      }
      const newName = renameInput.value.trim();
      if (newName === oldName) {
        closeRename();
        return;
      }

      state.renaming = true;
      showError(renameError, "");
      refreshControls();
      try {
        const data = await requestRenameBase(oldName, newName);
        const info = state.bases.find((item) => item.name === oldName);
        if (info) {
          info.name = data.name;
          info.count = data.count;
        }
        root.RecallLab?.changeBase(data.name);
        state.baseName = data.name;
        currentBase = data.name;
        if (baseTitle) baseTitle.textContent = data.name;
        if (summaryCollection) summaryCollection.textContent = data.name;
        doc.title = `${data.name} · 知识库 · FastAPI Study`;
        if (root.history && root.history.replaceState) {
          root.history.replaceState(null, "", buildBasePagePath(data.name));
        }
        if (baseStatus) baseStatus.textContent = `已改名为「${data.name}」`;
        closeRename();
        state.baseToken += 1;
        await loadItems({ reset: true });
      } catch (err) {
        state.renaming = false;
        refreshControls();
        showError(renameError, err.message);
        renameInput.focus();
      } finally {
        state.renaming = false;
        refreshControls();
      }
    }

    function goToRecall() {
      if (!state.baseName) return;
      showStep(4);
      searchQuestion.focus();
      if (typeof searchQuestion.scrollIntoView === "function") {
        searchQuestion.scrollIntoView({ block: "center" });
      }
    }

    function goToAllItems() {
      if (!state.baseName) return;
      showStep(4);
      if (itemsList && typeof itemsList.scrollIntoView === "function") {
        itemsList.scrollIntoView({ block: "start" });
      }
      if (state.itemsNextOffset) loadAllItems();
    }

    async function deleteBase() {
      const base = state.baseName;
      if (
        !base ||
        state.itemsDeleting ||
        state.renaming ||
        state.running ||
        state.uploading > 0
      ) {
        return;
      }
      const info = state.bases.find((item) => item.name === base);
      const count = info ? info.count : state.itemsTotal;
      if (!root.confirm(baseDeleteConfirmText(base, count))) return;

      state.baseToken += 1;
      try {
        await requestDeleteBase(base);
        root.RecallLab?.changeBase(null);
        state.baseName = null;
        root.location.href = "/knowledge";
      } catch (err) {
        showError(baseError, err.message);
      }
    }

    function updateItemsControls() {
      const busy = state.itemsLoading || state.itemsDeleting;
      itemsRefresh.disabled = busy;
      itemsMore.disabled = busy;
      itemsMore.hidden = busy || !state.itemsNextOffset;
      if (itemsAll) {
        itemsAll.disabled = busy;
        itemsAll.hidden = busy || !state.itemsNextOffset;
      }
      if (itemsClear) itemsClear.disabled = busy || state.itemsTotal === 0;
      itemsList.querySelectorAll(".item-delete").forEach((button) => {
        button.disabled = busy;
      });
    }

    function markSearchStale() {
      if (!searchStatus) return;
      clearSearchOutput();
      searchStatus.hidden = false;
      searchStatus.textContent = "知识库已变更，请重新检索";
    }

    function renderItemEntries(entries, start) {
      entries.forEach((entry, offset) => {
        const item = doc.createElement("li");
        item.className = "search-hit";

        const head = doc.createElement("div");
        head.className = "hit-head";
        const rank = doc.createElement("span");
        rank.className = "hit-rank";
        rank.textContent = `#${start + offset + 1}`;
        const source = doc.createElement("span");
        source.className = "hit-source";
        source.textContent = entry.source || "未知来源";
        source.title = entry.source || "";
        head.append(rank, source);
        if (Number.isInteger(entry.index)) {
          const chunkIndex = doc.createElement("span");
          chunkIndex.className = "hit-index";
          chunkIndex.textContent = `块 ${entry.index}`;
          head.append(chunkIndex);
        }
        const pointId = doc.createElement("span");
        pointId.className = "hit-id";
        pointId.textContent = String(entry.id).slice(0, 8);
        pointId.title = String(entry.id);
        head.append(pointId);

        const remove = doc.createElement("button");
        remove.type = "button";
        remove.className = "remove item-delete";
        remove.textContent = "×";
        remove.setAttribute(
          "aria-label",
          Number.isInteger(entry.index)
            ? `删除知识块 ${entry.index}`
            : `删除知识条目 ${String(entry.id).slice(0, 8)}`
        );
        remove.addEventListener("click", () => deleteItem(entry.id));
        head.append(remove);

        const text = doc.createElement("p");
        text.className = "hit-text";
        text.textContent = entry.text;

        item.append(head, text);
        itemsList.append(item);
      });
    }

    async function loadItems({ reset = false } = {}) {
      if (state.itemsLoading) return;
      const base = state.baseName;
      if (!base) {
        resetItemsView("还没有知识库");
        return;
      }
      const baseToken = state.baseToken;
      const token = ++state.itemsToken;
      if (reset) {
        itemsList.replaceChildren();
        itemsList.hidden = true;
        itemsMeta.hidden = true;
        itemsEmpty.hidden = true;
        state.itemsNextOffset = null;
      }
      showError(itemsError, "");
      state.itemsLoading = true;
      updateItemsControls();
      itemsStatus.textContent = "正在加载知识条目…";

      try {
        const data = await requestItems(
          base,
          ITEM_PAGE_SIZE,
          reset ? null : state.itemsNextOffset
        );
        if (token !== state.itemsToken || baseToken !== state.baseToken) return;
        state.itemsTotal = data.total;
        state.itemsNextOffset = data.next_offset;
        const baseInfo = state.bases.find((item) => item.name === base);
        if (baseInfo) baseInfo.count = state.itemsTotal;
        if (baseMeta) {
          baseMeta.hidden = false;
          baseMeta.textContent = `共 ${state.itemsTotal} 块`;
        }
        const start = itemsList.children.length;
        renderItemEntries(data.items, start);
        if (data.items.length) itemsList.hidden = false;
        const shown = start + data.items.length;
        itemsMeta.hidden = false;
        itemsMeta.textContent = `共 ${state.itemsTotal} 块 · 已显示 ${shown} 块`;
        itemsEmpty.hidden = state.itemsTotal !== 0;
        itemsEmpty.textContent = "知识库还是空的";
        itemsStatus.textContent =
          shown === 0 ? "知识库为空" : `已显示 ${shown} 块`;
      } catch (err) {
        if (token !== state.itemsToken) return;
        itemsStatus.textContent = "";
        showError(itemsError, err.message);
      } finally {
        if (token === state.itemsToken) {
          state.itemsLoading = false;
          updateItemsControls();
        }
      }
    }

    async function loadAllItems() {
      if (state.itemsLoading || state.itemsDeleting) return;
      const base = state.baseName;
      if (!base) {
        resetItemsView("还没有知识库");
        return;
      }
      const baseToken = state.baseToken;
      const token = ++state.itemsToken;
      showError(itemsError, "");
      state.itemsLoading = true;
      updateItemsControls();
      itemsStatus.textContent = "正在加载全部条目…";

      try {
        let nextOffset = state.itemsNextOffset;
        for (;;) {
          const data = await requestItems(base, MAX_ITEMS_LIMIT, nextOffset);
          if (token !== state.itemsToken || baseToken !== state.baseToken) return;
          state.itemsTotal = data.total;
          state.itemsNextOffset = data.next_offset;
          const baseInfo = state.bases.find((item) => item.name === base);
          if (baseInfo) baseInfo.count = state.itemsTotal;
          if (baseMeta) {
            baseMeta.hidden = false;
            baseMeta.textContent = `共 ${state.itemsTotal} 块`;
          }
          const start = itemsList.children.length;
          renderItemEntries(data.items, start);
          if (data.items.length) itemsList.hidden = false;
          const shown = itemsList.children.length;
          itemsMeta.hidden = false;
          itemsMeta.textContent = `共 ${state.itemsTotal} 块 · 已显示 ${shown} 块`;
          itemsEmpty.hidden = state.itemsTotal !== 0;
          itemsEmpty.textContent = "知识库还是空的";
          itemsStatus.textContent =
            shown === 0 ? "知识库为空" : `已显示 ${shown} 块`;
          nextOffset = data.next_offset;
          if (!nextOffset || data.items.length === 0) break;
        }
      } catch (err) {
        if (token !== state.itemsToken) return;
        itemsStatus.textContent = "";
        showError(itemsError, err.message);
      } finally {
        if (token === state.itemsToken) {
          state.itemsLoading = false;
          updateItemsControls();
        }
      }
    }

    async function deleteItem(id) {
      const base = state.baseName;
      if (!base) return;
      const baseToken = state.baseToken;
      if (state.itemsLoading || state.itemsDeleting) return;
      state.itemsDeleting = true;
      showError(itemsError, "");
      updateItemsControls();
      itemsStatus.textContent = "正在删除…";

      try {
        const data = await requestDeleteItem(base, id);
        state.itemsDeleting = false;
        updateItemsControls();
        if (baseToken !== state.baseToken) return;
        markSearchStale();
        await loadItems({ reset: true });
        itemsStatus.textContent = `已删除 ${data.deleted} 块`;
      } catch (err) {
        state.itemsDeleting = false;
        itemsStatus.textContent = "";
        showError(itemsError, err.message);
        updateItemsControls();
      }
    }

    async function clearAllItems() {
      const base = state.baseName;
      if (!base) return;
      const baseToken = state.baseToken;
      if (state.itemsLoading || state.itemsDeleting) return;
      if (state.itemsTotal === 0) return;
      if (!root.confirm(clearConfirmText(state.itemsTotal))) return;

      state.itemsDeleting = true;
      showError(itemsError, "");
      updateItemsControls();
      itemsStatus.textContent = "正在清空…";

      try {
        const data = await requestClearItems(base);
        state.itemsDeleting = false;
        updateItemsControls();
        if (baseToken !== state.baseToken) return;
        markSearchStale();
        await loadItems({ reset: true });
        itemsStatus.textContent = `已清空 ${data.deleted} 块`;
      } catch (err) {
        state.itemsDeleting = false;
        itemsStatus.textContent = "";
        showError(itemsError, err.message);
        updateItemsControls();
      }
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
        form.append("file", file, normalizeFileName(file.name));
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
        const name = normalizeFileName(file.name);
        if (isSupportedFile(name)) accepted.push({ file, name });
        else rejected.push(file.name);
      }
      showError(
        fileError,
        rejected.length ? `已忽略不支持的文件：${rejected.join("、")}` : ""
      );

      for (const { file, name } of accepted) {
        const item = {
          id: String(nextId++),
          name,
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
      const base = state.baseName;
      if (!base) return;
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
            runnable.push({ item, chunks: data.chunks });
          } catch (err) {
            failed.push(`${item.name}（${err.message}）`);
          }
        }

        const stored = [];
        const embedFailed = [];
        const ingestFailed = [];
        for (const { item, chunks } of runnable) {
          for (const step of [
            { status: "解析中", progress: 20 },
            { status: "切分中", progress: 45 },
          ]) {
            item.status = step.status;
            item.progress = step.progress;
            renderQueue();
            await sleep(STEP_MS);
          }

          item.status = "向量化中";
          item.progress = EMBED_PROGRESS_START;
          renderQueue();
          let points;
          try {
            const data = await requestEmbed(item.name, chunks, (done, total) => {
              item.progress = embedProgressPercent(done, total);
              renderQueue();
            });
            points = data.chunks;
          } catch (err) {
            item.status = "向量化失败";
            item.error = err.message;
            embedFailed.push(`${item.name}（${err.message}）`);
            renderQueue();
            continue;
          }
          item.error = null;

          item.status = "入库中";
          item.progress = 92;
          renderQueue();
          try {
            await requestIngest(base, item.name, points);
          } catch (err) {
            item.status = "入库失败";
            item.progress = 92;
            item.error = err.message;
            ingestFailed.push(`${item.name}（${err.message}）`);
            renderQueue();
            continue;
          }
          item.status = "已入库";
          item.progress = 100;
          renderQueue();
          stored.push(item);
        }

        const totalChunks = stored.reduce(
          (sum, item) => sum + (item.chunkCount || 0),
          0
        );
        statFiles.textContent = String(stored.length);
        statChunks.textContent = String(totalChunks);

        const reasons = [];
        if (notReady) reasons.push(`未解析成功 ${notReady} 个`);
        if (empty) reasons.push(`没有可切分文本 ${empty} 个`);
        if (failed.length) {
          reasons.push(`切分失败 ${failed.length} 个：${failed.join("、")}`);
        }
        if (embedFailed.length) {
          reasons.push(
            `向量化失败 ${embedFailed.length} 个：${embedFailed.join("、")}`
          );
        }
        if (ingestFailed.length) {
          reasons.push(
            `入库失败 ${ingestFailed.length} 个：${ingestFailed.join("、")}`
          );
        }
        const skipped =
          notReady +
          empty +
          failed.length +
          embedFailed.length +
          ingestFailed.length;
        summaryNote.hidden = skipped === 0;
        summaryNote.textContent = skipped
          ? `已跳过 ${skipped} 个文件（${reasons.join("；")}）。`
          : "";
        summary.hidden = false;
        announce(`入库完成：${stored.length} 个文件，${totalChunks} 块`);
      } finally {
        state.running = false;
        refreshControls();
        renderQueue();
        resetPreview(selectedItem());
        if (state.baseName === base) loadItems({ reset: true });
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

    if (
      searchForm &&
      searchQuestion &&
      searchTopK &&
      searchSubmit &&
      searchError &&
      searchStatus &&
      searchEmpty &&
      searchResults
    ) {
      searchMode.addEventListener("change", clearSearchOutput);
      searchForm.addEventListener("submit", (event) => {
        event.preventDefault();
        runSearch();
      });
    }

    if (
      itemsRefresh &&
      itemsClear &&
      itemsMeta &&
      itemsStatus &&
      itemsError &&
      itemsEmpty &&
      itemsList &&
      itemsMore &&
      itemsAll
    ) {
      itemsRefresh.addEventListener("click", () => loadItems({ reset: true }));
      itemsClear.addEventListener("click", clearAllItems);
      itemsMore.addEventListener("click", () => loadItems());
      itemsAll.addEventListener("click", loadAllItems);
      loadItems({ reset: true });
    }

    baseDelete.addEventListener("click", deleteBase);
    baseRename.addEventListener("click", openRename);
    renameForm.addEventListener("submit", submitRename);
    renameCancel.addEventListener("click", closeRename);
    if (baseRecall) baseRecall.addEventListener("click", goToRecall);
    if (baseItemsAll) baseItemsAll.addEventListener("click", goToAllItems);
    stepButtons.forEach((button) => {
      button.addEventListener("click", () => {
        showStep(Number(button.dataset.stepButton));
      });
    });
    stepPrev.addEventListener("click", () =>
      showStep(state.step - 1, { focus: true })
    );
    stepNext.addEventListener("click", () =>
      showStep(state.step + 1, { focus: true })
    );

    showStep(1);
    refreshControls();
    renderQueue();
    resetPreview(null);
    state.baseName = null;
    loadBaseInfo().then((exists) => {
      if (!exists) {
        resetItemsView("知识库不存在");
        refreshControls();
        return;
      }
      state.baseName = pageBase;
      currentBase = pageBase;
      refreshControls();
      loadItems({ reset: true });
    });
  }

  function initListPage(doc = root.document) {
    if (!doc) return;
    const list = doc.getElementById("base-list");
    const empty = doc.getElementById("base-empty");
    const loading = doc.getElementById("bases-loading");
    const meta = doc.getElementById("bases-meta");
    const error = doc.getElementById("bases-error");
    if (!list || !empty || !error) return;

    function showError(message) {
      error.textContent = message || "";
      error.hidden = !message;
    }

    function render(bases) {
      list.replaceChildren();
      for (const base of bases) {
        const item = doc.createElement("li");
        const link = doc.createElement("a");
        link.className = "base-card";
        link.href = buildBasePagePath(base.name);
        link.setAttribute("aria-label", baseLabel(base));

        const name = doc.createElement("span");
        name.className = "base-card-name";
        name.textContent = base.name;
        const count = doc.createElement("span");
        count.className = "base-card-count";
        count.textContent = `${base.count} 块`;
        link.append(name, count);
        item.append(link);
        list.append(item);
      }
      list.hidden = bases.length === 0;
      empty.hidden = bases.length !== 0;
      if (meta) {
        meta.hidden = bases.length === 0;
        meta.textContent = `共 ${bases.length} 个知识库`;
      }
    }

    async function load() {
      showError("");
      if (loading) loading.hidden = false;
      try {
        const data = await requestBases();
        render(data.bases);
      } catch (err) {
        list.hidden = true;
        empty.hidden = true;
        if (meta) meta.hidden = true;
        showError(err.message);
      } finally {
        if (loading) loading.hidden = true;
      }
    }

    load();
  }

  function initNewPage(doc = root.document) {
    if (!doc) return;
    const form = doc.getElementById("create-base-form");
    const baseName = doc.getElementById("base-name");
    const baseCreate = doc.getElementById("base-create");
    const baseStatus = doc.getElementById("base-status");
    const baseError = doc.getElementById("base-error");
    if (!form || !baseName || !baseCreate || !baseError) {
      return;
    }

    let creating = false;

    function showError(message) {
      baseError.textContent = message || "";
      baseError.hidden = !message;
    }

    function setBusy(flag) {
      creating = flag;
      baseName.disabled = flag;
      baseCreate.disabled = flag;
      baseCreate.textContent = flag ? "创建中…" : "创建并进入";
    }

    async function create(event) {
      if (event) event.preventDefault();
      if (creating) return;
      const error = validateBaseName(baseName.value);
      if (error) {
        showError(error);
        baseName.focus();
        return;
      }
      const clean = baseName.value.trim();
      setBusy(true);
      showError("");
      if (baseStatus) baseStatus.textContent = `正在创建知识库「${clean}」`;
      try {
        await requestCreateBase(clean);
        if (baseStatus) {
          baseStatus.textContent = `已创建知识库「${clean}」，正在进入…`;
        }
        root.location.href = buildBasePagePath(clean);
      } catch (err) {
        setBusy(false);
        if (baseStatus) baseStatus.textContent = "";
        showError(err.message);
        baseName.focus();
      }
    }

    form.addEventListener("submit", create);
    baseName.focus();
  }

  function initKnowledgePage(doc = root.document) {
    if (!doc) return;
    const page = doc.getElementById("knowledge-page");
    if (!page) return;
    const kind = page.dataset.page;
    if (kind === "list") initListPage(doc);
    else if (kind === "new") initNewPage(doc);
    else initDetailPage(doc, page.dataset.base || "");
  }

  const api = {
    SUPPORTED_SUFFIXES,
    normalizeFileName,
    EMBED_DIM,
    MODE_LABELS,
    MAX_CHUNK_SIZE,
    MAX_CHUNK_OVERLAP_PERCENT,
    DEFAULT_CHUNK_OVERLAP_PERCENT,
    isSupportedFile,
    isChunkMode,
    overlapFromPercent,
    validateChunkParams,
    buildSplitBody,
    buildEmbedBody,
    embedProgressPercent,
    readEmbedEvents,
    buildIngestBody,
    MAX_EMBED_CHUNKS,
    MAX_SEARCH_TOP_K,
    buildSearchBody,
    validateSearchInput,
    ITEM_PAGE_SIZE,
    buildItemsQuery,
    MAX_BASE_NAME_LEN,
    buildBasePath,
    buildRenamePath,
    buildItemPath,
    buildBasePagePath,
    clampStep,
    MAX_ITEMS_LIMIT,
    validateBaseName,
    baseLabel,
    baseDeleteConfirmText,
    clearConfirmText,
    formatBytes,
    readError,
    initPage: initKnowledgePage,
  };

  if (typeof root.document !== "undefined") {
    if (root.document.readyState === "loading") {
      root.document.addEventListener("DOMContentLoaded", () => initKnowledgePage());
    } else {
      initKnowledgePage();
    }
  }

  return api;
});
