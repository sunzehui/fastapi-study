(function () {
  const els = {
    form: document.getElementById("filters"),
    session: document.getElementById("filter-session"),
    model: document.getElementById("filter-model"),
    status: document.getElementById("filter-status"),
    start: document.getElementById("filter-start"),
    end: document.getElementById("filter-end"),
    reset: document.getElementById("reset"),
    body: document.getElementById("logs-body"),
    empty: document.getElementById("empty"),
    error: document.getElementById("error"),
    total: document.getElementById("total-label"),
    page: document.getElementById("page-label"),
    prev: document.getElementById("prev"),
    next: document.getElementById("next"),
    overlay: document.getElementById("overlay"),
    drawer: document.getElementById("drawer"),
    drawerTitle: document.getElementById("drawer-title"),
    drawerBody: document.getElementById("drawer-body"),
    drawerClose: document.getElementById("drawer-close"),
  };

  const state = { offset: 0, limit: 50, total: 0 };

  function detailOf(error) {
    const detail = error?.response?.data?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((item) => item.msg ?? String(item)).join("；");
    return error?.message ?? String(error);
  }

  function shortId(id) {
    return id ? `${id.slice(0, 8)}…` : "—";
  }

  function formatTime(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return iso ?? "—";
    const pad = (value) => String(value).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
      date.getHours()
    )}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  }

  function queryParams() {
    const params = new URLSearchParams();
    const session = els.session.value.trim();
    if (session) params.set("session_id", session);
    const model = els.model.value.trim();
    if (model) params.set("model", model);
    if (els.status.value) params.set("status", els.status.value);
    if (els.start.value) params.set("start", els.start.value);
    if (els.end.value) params.set("end", els.end.value);
    params.set("limit", String(state.limit));
    params.set("offset", String(state.offset));
    return params;
  }

  function cell(text, className) {
    const td = document.createElement("td");
    if (className) td.className = className;
    td.textContent = text;
    return td;
  }

  function statusBadge(status) {
    const span = document.createElement("span");
    span.className = `badge ${status === "error" ? "badge-error" : "badge-ok"}`;
    span.textContent = status;
    return span;
  }

  function renderRow(item) {
    const tr = document.createElement("tr");
    tr.tabIndex = 0;
    tr.className = "log-row";
    tr.append(
      cell(formatTime(item.created_at)),
      cell(shortId(item.session_id)),
      cell(item.endpoint),
      cell(String(item.round)),
      cell(item.model || "—"),
      (() => {
        const td = document.createElement("td");
        td.append(statusBadge(item.status));
        return td;
      })(),
      cell(`${item.duration_ms} ms`),
      cell(item.total_tokens == null ? "—" : String(item.total_tokens)),
      cell(String(item.tool_count))
    );
    tr.addEventListener("click", () => openDetail(item.id));
    tr.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openDetail(item.id);
      }
    });
    return tr;
  }

  function renderPager() {
    const pages = Math.max(1, Math.ceil(state.total / state.limit));
    const page = Math.floor(state.offset / state.limit) + 1;
    els.total.textContent = `共 ${state.total} 条`;
    els.page.textContent = `第 ${page} / ${pages} 页`;
    els.prev.disabled = state.offset <= 0;
    els.next.disabled = state.offset + state.limit >= state.total;
  }

  async function load() {
    els.error.hidden = true;
    try {
      const { data } = await axios.get("/api/admin/llm-logs", { params: queryParams() });
      state.total = data.total;
      els.body.replaceChildren();
      for (const item of data.items) els.body.append(renderRow(item));
      els.empty.hidden = data.items.length > 0;
      renderPager();
    } catch (error) {
      els.body.replaceChildren();
      els.empty.hidden = true;
      els.error.hidden = false;
      els.error.textContent = `加载失败：${detailOf(error)}`;
    }
  }

  function block(title, content) {
    const section = document.createElement("section");
    section.className = "detail-block";
    const heading = document.createElement("h3");
    heading.textContent = title;
    section.append(heading);
    const pre = document.createElement("pre");
    pre.textContent = content;
    section.append(pre);
    return section;
  }

  function messageText(message) {
    if (typeof message?.content === "string" && message.content) return message.content;
    if (Array.isArray(message?.tool_calls) && message.tool_calls.length) {
      const names = message.tool_calls
        .map((call) => call?.function?.name ?? call?.name ?? "?")
        .join(", ");
      return `tool_calls: ${names}`;
    }
    return "（空）";
  }

  function renderMessages(messages) {
    const section = document.createElement("section");
    section.className = "detail-block";
    const heading = document.createElement("h3");
    heading.textContent = `请求 messages（${messages.length}）`;
    section.append(heading);
    for (const message of messages) {
      const item = document.createElement("div");
      item.className = "msg";
      const role = document.createElement("span");
      role.className = "msg-role";
      role.textContent = message?.role ?? "?";
      const pre = document.createElement("pre");
      pre.className = "msg-content";
      pre.textContent = messageText(message);
      item.append(role, pre);
      section.append(item);
    }
    return section;
  }

  function renderTools(tools) {
    const section = document.createElement("section");
    section.className = "detail-block";
    const heading = document.createElement("h3");
    heading.textContent = `工具调用（${tools.length}）`;
    section.append(heading);
    if (!tools.length) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "本次调用没有工具调用";
      section.append(p);
      return section;
    }
    for (const tool of tools) {
      const card = document.createElement("div");
      card.className = "tool-card";
      const head = document.createElement("div");
      head.className = "tool-head";
      const name = document.createElement("strong");
      name.textContent = tool.name || "（未知工具）";
      const meta = document.createElement("span");
      meta.className = "muted";
      const duration = tool.duration_ms == null ? "—" : `${tool.duration_ms} ms`;
      meta.textContent = `${tool.status} · ${duration}`;
      head.append(name, meta);
      card.append(head, block("参数", tool.arguments || "（空）"));
      card.append(block("结果", tool.result == null ? "（未执行）" : tool.result));
      section.append(card);
    }
    return section;
  }

  async function openDetail(id) {
    els.overlay.hidden = false;
    els.drawer.hidden = false;
    els.drawerTitle.textContent = `调用详情 #${id}`;
    els.drawerBody.replaceChildren();
    const loading = document.createElement("p");
    loading.className = "muted";
    loading.textContent = "加载中…";
    els.drawerBody.append(loading);
    try {
      const { data } = await axios.get(`/api/admin/llm-logs/${id}`);
      els.drawerBody.replaceChildren();

      const meta = document.createElement("section");
      meta.className = "detail-block meta";
      const rows = [
        ["turn_id", data.turn_id],
        ["会话", data.session_id || "—"],
        ["模式", data.endpoint],
        ["轮次", String(data.round)],
        ["模型", data.model || "—"],
        ["状态", data.status],
        ["耗时", `${data.duration_ms} ms`],
        ["token", data.total_tokens == null ? "—" : String(data.total_tokens)],
        ["时间", formatTime(data.created_at)],
      ];
      for (const [key, value] of rows) {
        const line = document.createElement("div");
        line.className = "meta-line";
        const k = document.createElement("span");
        k.className = "muted";
        k.textContent = key;
        const v = document.createElement("span");
        v.textContent = value;
        line.append(k, v);
        meta.append(line);
      }
      els.drawerBody.append(meta);

      if (data.error) els.drawerBody.append(block("错误", data.error));
      els.drawerBody.append(
        block("回复内容", data.response_content == null ? "（无回复内容）" : data.response_content)
      );

      if (Array.isArray(data.request_messages)) {
        els.drawerBody.append(renderMessages(data.request_messages));
      } else {
        els.drawerBody.append(block("请求 messages", String(data.request_messages)));
      }

      els.drawerBody.append(renderTools(data.tools ?? []));
    } catch (error) {
      els.drawerBody.replaceChildren();
      const p = document.createElement("p");
      p.className = "error";
      p.textContent = `加载详情失败：${detailOf(error)}`;
      els.drawerBody.append(p);
    }
  }

  function closeDrawer() {
    els.overlay.hidden = true;
    els.drawer.hidden = true;
  }

  els.form.addEventListener("submit", (event) => {
    event.preventDefault();
    state.offset = 0;
    load();
  });

  els.reset.addEventListener("click", () => {
    // 按钮 id="reset" 会遮蔽 form.reset()，这里显式清空各字段
    els.session.value = "";
    els.model.value = "";
    els.status.value = "";
    els.start.value = "";
    els.end.value = "";
    state.offset = 0;
    load();
  });

  els.prev.addEventListener("click", () => {
    state.offset = Math.max(0, state.offset - state.limit);
    load();
  });

  els.next.addEventListener("click", () => {
    if (state.offset + state.limit < state.total) {
      state.offset += state.limit;
      load();
    }
  });

  els.drawerClose.addEventListener("click", closeDrawer);
  els.overlay.addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeDrawer();
  });

  load();
})();
