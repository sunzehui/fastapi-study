(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(root);
  } else {
    root.AgentsPage = factory(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  function chatPath(name) {
    return `/chat/${encodeURIComponent(name)}`;
  }

  function normalizeAgents(data) {
    if (!Array.isArray(data)) return [];
    return data
      .filter((item) => item && typeof item.name === "string" && item.name.trim())
      .map((item) => {
        const builtin = item.builtin === undefined ? null : Boolean(item.builtin);
        return {
          name: item.name.trim(),
          label: typeof item.label === "string" && item.label.trim() ? item.label.trim() : item.name.trim(),
          logo: typeof item.logo === "string" && item.logo.trim() ? item.logo.trim() : "🤖",
          description: typeof item.description === "string" ? item.description : "",
          bases: Array.isArray(item.bases) ? item.bases : null,
          builtin: builtin === null ? !String(item.name).startsWith("kb_") : builtin,
        };
      });
  }

  function createClient(http) {
    async function list() {
      const { data } = await http.get("/api/agents");
      return normalizeAgents(data);
    }

    async function listKnowledgeBases() {
      const { data } = await http.get("/api/knowledge/bases");
      return Array.isArray(data?.bases) ? data.bases : [];
    }

    async function bindKnowledge(name, bases) {
      const url = `/api/agents/${encodeURIComponent(name)}/knowledge`;
      const { data } = await http.put(url, { bases });
      return data;
    }

    return { list, listKnowledgeBases, bindKnowledge };
  }

  const MAX_BASES = 5;

  function mount(doc, client) {
    const listEl = doc.getElementById("assistant-list");
    const loadingEl = doc.getElementById("assistants-loading");
    const errorEl = doc.getElementById("assistants-error");
    if (!listEl) return;

    function showError(message) {
      if (loadingEl) loadingEl.hidden = true;
      if (!errorEl) return;
      errorEl.textContent = message;
      errorEl.hidden = !message;
    }

    const dialog = doc.getElementById("bind-dialog");
    const bindForm = doc.getElementById("bind-form");
    const bindTitle = doc.getElementById("bind-title");
    const bindBases = doc.getElementById("bind-bases");
    const bindError = doc.getElementById("bind-error");
    const bindCancel = doc.getElementById("bind-cancel");
    const bindSave = doc.getElementById("bind-save");
    let bindTarget = null;

    function showBindError(message) {
      if (!bindError) return;
      bindError.textContent = message || "";
      bindError.hidden = !message;
    }

    function checkedBindBases() {
      if (!bindBases?.querySelectorAll) return [];
      return [...bindBases.querySelectorAll('input[type="checkbox"]:checked')].map(
        (input) => input.value
      );
    }

    function renderBindBases(available, selected) {
      if (!bindBases) return;
      bindBases.replaceChildren();
      if (!available.length) {
        const empty = doc.createElement("p");
        empty.className = "empty";
        empty.textContent = "还没有知识库，请先在知识库页面创建。";
        bindBases.append(empty);
        return;
      }
      for (const base of available) {
        const row = doc.createElement("label");
        const input = doc.createElement("input");
        input.type = "checkbox";
        input.value = base.name;
        input.checked = selected.includes(base.name);
        const text = doc.createElement("span");
        text.textContent = `${base.name}（${base.count ?? 0} 条）`;
        row.append(input, text);
        bindBases.append(row);
      }
    }

    async function openBind(agent) {
      if (!dialog) return;
      bindTarget = agent;
      showBindError("");
      if (bindTitle) bindTitle.textContent = `为「${agent.label}」绑定知识库`;
      if (bindBases) {
        bindBases.replaceChildren();
        const loading = doc.createElement("p");
        loading.className = "empty";
        loading.textContent = "正在加载知识库…";
        bindBases.append(loading);
      }
      if (typeof dialog.showModal === "function") dialog.showModal();
      try {
        const available = await client.listKnowledgeBases();
        renderBindBases(available, agent.bases || []);
      } catch (error) {
        const detail = error?.response?.data?.detail;
        showBindError(typeof detail === "string" ? detail : error?.message || "知识库加载失败");
      }
    }

    async function saveBind() {
      if (!bindTarget) return;
      const bases = checkedBindBases();
      if (bases.length > MAX_BASES) {
        showBindError(`最多选择 ${MAX_BASES} 个知识库`);
        return;
      }
      showBindError("");
      if (bindSave) bindSave.disabled = true;
      try {
        await client.bindKnowledge(bindTarget.name, bases);
        dialog.close();
        await load();
      } catch (error) {
        const detail = error?.response?.data?.detail;
        showBindError(typeof detail === "string" ? detail : error?.message || "保存失败");
      } finally {
        if (bindSave) bindSave.disabled = false;
      }
    }

    if (bindForm) {
      bindForm.addEventListener("submit", (event) => {
        event.preventDefault();
        saveBind();
      });
      bindForm.addEventListener("click", (event) => {
        event.stopPropagation();
      });
      bindForm.addEventListener("keydown", (event) => {
        event.stopPropagation();
      });
    }
    if (bindCancel) {
      bindCancel.addEventListener("click", () => dialog?.close?.());
    }
    if (bindBases) {
      bindBases.addEventListener("change", (event) => {
        if (event.target?.type !== "checkbox") return;
        if (checkedBindBases().length > MAX_BASES) {
          event.target.checked = false;
          showBindError(`最多选择 ${MAX_BASES} 个知识库`);
        } else {
          showBindError("");
        }
      });
    }

    function render(agents) {
      listEl.replaceChildren();
      const collapsible = [];
      for (const agent of agents) {
        const item = doc.createElement("li");
        item.className = "assistant-item";

        const card = doc.createElement("div");
        card.className = "assistant-card";

        const head = doc.createElement("div");
        head.className = "assistant-card-head";

        const logo = doc.createElement("span");
        logo.className = "assistant-card-logo";
        logo.setAttribute("aria-hidden", "true");
        logo.textContent = agent.logo;

        const name = doc.createElement("a");
        name.className = "assistant-card-name";
        name.href = chatPath(agent.name);
        name.textContent = agent.label;

        head.append(logo, name);

        const desc = doc.createElement("p");
        desc.className = "assistant-card-desc";
        desc.textContent = agent.description || "开始对话";
        desc.title = agent.description || "开始对话";

        const expand = doc.createElement("button");
        expand.type = "button";
        expand.className = "assistant-expand";
        expand.textContent = "展开全部";
        expand.setAttribute("aria-expanded", "false");
        expand.hidden = true;
        expand.addEventListener("click", (event) => {
          event.stopPropagation();
          const expanded = card.classList.toggle("is-expanded");
          expand.setAttribute("aria-expanded", String(expanded));
          expand.textContent = expanded ? "收起" : "展开全部";
        });

        card.addEventListener("click", (event) => {
          if (event.target.closest("a, button")) return;
          window.location.href = chatPath(agent.name);
        });
        card.setAttribute("role", "link");
        card.tabIndex = 0;
        card.addEventListener("keydown", (event) => {
          if (event.target !== card) return;
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            window.location.href = chatPath(agent.name);
          }
        });

        card.append(head, desc);

        const bases = Array.isArray(agent.bases) ? agent.bases : [];
        const scope = doc.createElement("span");
        scope.className = "assistant-card-bases";
        scope.textContent = bases.length
          ? `知识库：${bases.join("、")}`
          : "未绑定知识库";

        if (agent.builtin) {
          const bind = doc.createElement("button");
          bind.type = "button";
          bind.className = "assistant-bind";
          bind.textContent = "绑定知识库";
          bind.addEventListener("click", (event) => {
            event.stopPropagation();
            openBind(agent);
          });
          card.append(scope, bind, expand);
        } else {
          card.append(scope, expand);
        }
        item.append(card);
        listEl.append(item);
        collapsible.push({ desc, expand });
      }
      if (loadingEl) loadingEl.hidden = true;
      listEl.hidden = agents.length === 0;
      if (!agents.length) showError("还没有可用的助手");
      const schedule =
        typeof requestAnimationFrame === "function"
          ? requestAnimationFrame
          : (callback) => setTimeout(callback, 0);
      schedule(() => {
        for (const { desc, expand } of collapsible) {
          expand.hidden = desc.scrollHeight <= desc.clientHeight;
        }
      });
    }

    async function load() {
      showError("");
      try {
        render(await client.list());
      } catch (error) {
        const detail = error?.response?.data?.detail;
        showError(typeof detail === "string" ? detail : error?.message || "助手加载失败");
      }
    }

    load();
    return { load };
  }

  if (typeof window !== "undefined" && window.axios && typeof document !== "undefined") {
    const doc = document;
    if (doc.readyState === "loading") {
      doc.addEventListener("DOMContentLoaded", () => mount(doc, createClient(window.axios)));
    } else {
      mount(doc, createClient(window.axios));
    }
  }

  return { chatPath, normalizeAgents, createClient, mount, MAX_BASES };
});
