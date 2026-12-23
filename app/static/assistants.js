(function () {
  const MAX_BASES = 5;
  const listEl = document.getElementById("list");
  const countEl = document.getElementById("count");
  const noticeEl = document.getElementById("notice");
  const dialog = document.querySelector("dialog");
  const form = document.getElementById("editor");
  const titleEl = document.getElementById("editor-title");
  const basesEl = document.getElementById("bases");
  const errorEl = document.getElementById("error");
  const saveButton = document.getElementById("save");
  const labelInput = form.querySelector('[name="label"]');
  const promptInput = form.querySelector('[name="prompt"]');

  let rows = [];
  let editing = null;
  let saving = false;

  function errorText(error) {
    const detail = error?.response?.data?.detail;
    if (Array.isArray(detail)) {
      return detail.map((item) => item?.msg || String(item)).join("；");
    }
    if (typeof detail === "string") return detail;
    return error?.message || "请求失败，请稍后重试";
  }

  function showError(message) {
    errorEl.textContent = message || "";
  }

  function showNotice(message, isError = false) {
    noticeEl.textContent = message;
    noticeEl.classList.toggle("danger", isError);
  }

  function checkedBases() {
    return [...basesEl.querySelectorAll('input[type="checkbox"]:checked')].map(
      (input) => input.value
    );
  }

  function renderBases(selected = []) {
    basesEl.replaceChildren();
    if (!available.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "还没有知识库，请先新建知识库后再配置助手。";
      basesEl.append(empty);
      return;
    }
    for (const base of available) {
      const row = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = base.name;
      input.checked = selected.includes(base.name);
      const text = document.createElement("span");
      text.textContent = `${base.name}（${base.count} 条）`;
      row.append(input, text);
      basesEl.append(row);
    }
  }

  let available = [];

  async function loadBases(selected) {
    basesEl.textContent = "正在加载知识库…";
    try {
      const { data } = await axios.get("/api/knowledge/bases");
      available = Array.isArray(data?.bases) ? data.bases : [];
      renderBases(selected);
    } catch (error) {
      available = [];
      basesEl.textContent = "";
      showError(`知识库加载失败：${errorText(error)}`);
    }
  }

  function openEditor(assistant = null) {
    editing = assistant;
    form.reset();
    showError("");
    titleEl.textContent = assistant ? "编辑知识助手" : "新建知识助手";
    saveButton.textContent = assistant ? "保存修改" : "创建助手";
    labelInput.value = assistant?.label || "";
    promptInput.value = assistant?.prompt || "";
    dialog.showModal();
    loadBases(assistant?.bases || []);
    labelInput.focus();
  }

  function renderList() {
    listEl.replaceChildren();
    countEl.textContent = rows.length
      ? `共 ${rows.length} 个知识助手`
      : "尚未创建知识助手";
    if (!rows.length) {
      const empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "还没有知识助手。新建一个，为它选择知识库并设置提示词。";
      listEl.append(empty);
      return;
    }
    for (const assistant of rows) {
      const item = document.createElement("article");

      const info = document.createElement("div");
      const name = document.createElement("h3");
      name.textContent = assistant.label;
      const scope = document.createElement("p");
      scope.textContent = `检索范围：${(assistant.bases || []).join("、")}`;
      const prompt = document.createElement("small");
      prompt.textContent = `提示词：${assistant.prompt}`;
      prompt.title = assistant.prompt;
      info.append(name, scope, prompt);

      const actions = document.createElement("div");
      actions.className = "actions";
      const edit = document.createElement("button");
      edit.type = "button";
      edit.className = "secondary";
      edit.textContent = "编辑";
      edit.addEventListener("click", () => openEditor(assistant));
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "secondary danger";
      remove.textContent = "删除";
      remove.addEventListener("click", () => removeAssistant(assistant, remove));
      actions.append(edit, remove);

      item.append(info, actions);
      listEl.append(item);
    }
  }

  async function loadAssistants() {
    try {
      const { data } = await axios.get("/api/admin/assistants");
      rows = Array.isArray(data) ? data : [];
      renderList();
    } catch (error) {
      countEl.textContent = "加载失败";
      showNotice(errorText(error), true);
    }
  }

  async function removeAssistant(assistant, button) {
    if (
      !window.confirm(
        `确定删除知识助手「${assistant.label}」吗？已有对话将无法继续提问，历史消息仍会保留。`
      )
    ) {
      return;
    }
    button.disabled = true;
    showNotice("");
    try {
      await axios.delete(`/api/admin/assistants/${encodeURIComponent(assistant.id)}`);
      showNotice(`已删除「${assistant.label}」`);
      await loadAssistants();
    } catch (error) {
      showNotice(errorText(error), true);
      button.disabled = false;
    }
  }

  async function save() {
    if (saving) return;
    showError("");
    const label = labelInput.value.trim();
    const prompt = promptInput.value.trim();
    const bases = checkedBases();
    if (!label) {
      showError("请填写助手名称。");
      labelInput.focus();
      return;
    }
    if (!prompt) {
      showError("请填写自定义提示词。");
      promptInput.focus();
      return;
    }
    if (!bases.length) {
      showError("至少选择一个知识库。");
      return;
    }
    if (bases.length > MAX_BASES) {
      showError(`最多选择 ${MAX_BASES} 个知识库。`);
      return;
    }
    saving = true;
    saveButton.disabled = true;
    try {
      const payload = { label, prompt, bases };
      if (editing) {
        await axios.put(
          `/api/admin/assistants/${encodeURIComponent(editing.id)}`,
          payload
        );
      } else {
        await axios.post("/api/admin/assistants", payload);
      }
      dialog.close();
      showNotice(`已保存「${label}」`);
      await loadAssistants();
    } catch (error) {
      showError(errorText(error));
    } finally {
      saving = false;
      saveButton.disabled = false;
    }
  }

  document.getElementById("create").addEventListener("click", () => openEditor());
  document.getElementById("cancel").addEventListener("click", () => dialog.close());
  document.getElementById("refresh").addEventListener("click", () => {
    showError("");
    loadBases(checkedBases());
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    save();
  });
  basesEl.addEventListener("change", (event) => {
    if (event.target.type !== "checkbox") return;
    if (checkedBases().length > MAX_BASES) {
      event.target.checked = false;
      showError(`最多选择 ${MAX_BASES} 个知识库。`);
    } else {
      showError("");
    }
  });
  dialog.addEventListener("close", () => {
    editing = null;
  });

  loadAssistants();
})();
