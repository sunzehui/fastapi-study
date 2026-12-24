const conversation = document.getElementById("conversation");
const messagesEl = document.getElementById("messages");
const emptyState = document.getElementById("empty-state");
const form = document.getElementById("composer");
const input = document.getElementById("input");
const sendButton = document.getElementById("send-button");
const modeButtons = document.querySelectorAll(".mode-option");
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const sidebar = document.getElementById("sidebar");
const sidebarToggle = document.getElementById("sidebar-toggle");
const sidebarOverlay = document.getElementById("sidebar-overlay");
const newChatButton = document.getElementById("new-chat");
const sessionListEl = document.getElementById("session-list");
const sessionEmpty = document.getElementById("session-empty");
const chatTitle = document.getElementById("chat-title");
const agentSelect = document.getElementById("agent-select");
const kbToggle = document.getElementById("kb-toggle");
const kbToggleCount = document.getElementById("kb-toggle-count");
const kbTray = document.getElementById("kb-tray");
const kbPanel = document.getElementById("kb-panel");
const kbPanelStatus = document.getElementById("kb-panel-status");
const kbPanelList = document.getElementById("kb-panel-list");

const store = window.ChatSessions.createClient(window.axios);
const ledger = window.LedgerActions.createClient(window.axios);
const knowledgePicker = window.KnowledgePicker.createClient(window.axios);

let sessionsCache = [];

async function refreshSessions() {
  try {
    sessionsCache = await store.list();
  } catch {
    sessionsCache = [];
  }
  renderSessionList(sessionsCache);
  const active = sessionsCache.find((item) => item.id === activeSessionId);
  if (active) {
    chatTitle.textContent = active.title;
    syncAgentControl(active.agent);
  }
  return sessionsCache;
}

let mode = "stream";
let streaming = false;
let composing = false;
let follow = true;
let generation = 0;
let activeController = null;
let activeSessionId = null;
const historyMessage = [];

const AGENT_STORAGE_KEY = "fastapi-chat.agent.v1";
let agents = [];
let selectedAgent = readStoredAgent();

function readStoredAgent() {
  try {
    return localStorage.getItem(AGENT_STORAGE_KEY) || "ledger";
  } catch {
    return "ledger";
  }
}

function rememberAgent(name) {
  selectedAgent = name;
  try {
    localStorage.setItem(AGENT_STORAGE_KEY, name);
  } catch {
    // 存储不可用时只保留在当前页面
  }
}

function syncAgentControl(lockedAgent = null) {
  if (lockedAgent) {
    if (lockedAgent.startsWith("kb_") && !agents.some(a => a.name === lockedAgent)) {
      const unavailable = new Option("知识助手不可用", lockedAgent);
      unavailable.disabled = true;
      agentSelect.append(unavailable);
    }
    agentSelect.value = lockedAgent;
    agentSelect.disabled = true;
    renderKbTray();
    return;
  }
  agentSelect.disabled = false;
  if (selectedAgent) agentSelect.value = selectedAgent;
  renderKbTray();
}

async function loadAgents() {
  // 记住重新渲染前的选择，避免接口晚到时把用户已经选好的智能体重置掉
  const previous = agentSelect.value;
  try {
    const { data } = await axios.get("/api/agents");
    agents = Array.isArray(data) ? data : [];
  } catch {
    agents = [];
  }
  agentSelect.replaceChildren();
  for (const agent of agents) {
    const option = document.createElement("option");
    option.value = agent.name;
    option.textContent = agent.label;
    option.title = agent.description || "";
    agentSelect.append(option);
  }
  const preferred = previous || selectedAgent;
  if (agents.length && !agents.some((agent) => agent.name === preferred)) {
    selectedAgent = agents[0].name;
  } else if (preferred) {
    selectedAgent = preferred;
  }
  syncAgentControl();
}

let knowledgeBases = [];
let selectedKnowledgeBases = window.KnowledgePicker.readStoredBases();
let kbLoaded = false;
let kbLoading = false;
let kbError = "";
let kbPanelOpen = false;

async function loadKnowledgeBases({ silent = false } = {}) {
  if (kbLoading) return;
  kbLoading = true;
  kbError = "";
  if (!silent || !kbLoaded) renderKbPanel();
  try {
    knowledgeBases = await knowledgePicker.list();
    kbLoaded = true;
    const next = window.KnowledgePicker.reconcileSelection(
      selectedKnowledgeBases,
      knowledgeBases
    );
    if (next.length !== selectedKnowledgeBases.length) {
      selectedKnowledgeBases = window.KnowledgePicker.writeStoredBases(next);
    }
  } catch (error) {
    kbError = errorMessage(error);
  } finally {
    kbLoading = false;
    renderKbTray();
    renderKbPanel();
  }
}

function setSelectedBases(next) {
  selectedKnowledgeBases = window.KnowledgePicker.writeStoredBases(next);
  renderKbTray();
  syncKbPanelChecks();
}

function renderKbTray() {
  kbTray.replaceChildren();
  kbToggle.disabled = agentSelect.value.startsWith("kb_");
  if (kbToggle.disabled) {
    closeKbPanel();
    kbToggle.classList.remove("has-selection");
    const bases = agents.find(a => a.name === agentSelect.value)?.bases || [];
    kbToggleCount.hidden = true;
    kbToggle.title = "检索范围由知识助手固定";
    kbTray.hidden = false;
    kbTray.textContent = bases.length ? `仅检索：${bases.join("、")}` : "助手不可用，请新建对话";
    return;
  }
  const count = selectedKnowledgeBases.length;
  kbTray.hidden = count === 0;
  kbToggle.classList.toggle("has-selection", count > 0);
  kbToggleCount.hidden = count === 0;
  kbToggleCount.textContent = String(count);
  kbToggle.title = count
    ? `已选 ${count} 个知识库：${selectedKnowledgeBases.join("、")}`
    : "选择知识库";

  for (const name of selectedKnowledgeBases) {
    const chip = document.createElement("span");
    chip.className = "kb-chip";

    const label = document.createElement("span");
    label.className = "kb-chip-name";
    label.textContent = name;
    label.title = name;

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "kb-chip-remove";
    remove.setAttribute("aria-label", `移除知识库：${name}`);
    remove.textContent = "×";
    remove.addEventListener("click", () => {
      setSelectedBases(
        window.KnowledgePicker.toggleBase(selectedKnowledgeBases, name)
      );
    });

    chip.append(label, remove);
    kbTray.append(chip);
  }
}

function kbStatusHint() {
  const count = selectedKnowledgeBases.length;
  if (count >= window.KnowledgePicker.MAX_SELECTED) {
    return `已选 ${count} 个，最多选择 ${window.KnowledgePicker.MAX_SELECTED} 个`;
  }
  return "选中后会先检索知识库资料，再结合资料润色回答。";
}

function renderKbPanel() {
  if (!kbPanelOpen) return;
  kbPanelList.replaceChildren();
  kbPanelStatus.replaceChildren();
  kbPanelStatus.hidden = false;

  if (kbLoading && !kbLoaded) {
    kbPanelStatus.textContent = "正在加载知识库…";
    return;
  }
  if (kbError) {
    kbPanelStatus.append(`加载失败：${kbError} `);
    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "kb-retry";
    retry.textContent = "重试";
    retry.addEventListener("click", () => loadKnowledgeBases());
    kbPanelStatus.append(retry);
    return;
  }
  if (!kbLoaded) {
    kbPanelStatus.textContent = "正在加载知识库…";
    return;
  }
  if (!knowledgeBases.length) {
    kbPanelStatus.textContent = "还没有知识库，去「管理知识库」创建并上传文档后再来选择。";
    return;
  }

  kbPanelStatus.textContent = kbStatusHint();
  const full =
    selectedKnowledgeBases.length >= window.KnowledgePicker.MAX_SELECTED;
  for (const base of knowledgeBases) {
    const item = document.createElement("li");
    const option = document.createElement("label");
    option.className = "kb-option";

    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = base.name;
    box.checked = selectedKnowledgeBases.includes(base.name);
    box.disabled = !box.checked && full;
    box.addEventListener("change", () => {
      setSelectedBases(
        window.KnowledgePicker.toggleBase(selectedKnowledgeBases, base.name)
      );
    });

    const name = document.createElement("span");
    name.className = "kb-option-name";
    name.textContent = base.name;
    name.title = base.name;

    const count = document.createElement("span");
    count.className = "kb-option-count";
    count.textContent = `${base.count ?? 0} 块`;

    option.append(box, name, count);
    item.append(option);
    kbPanelList.append(item);
  }
}

function syncKbPanelChecks() {
  if (!kbPanelOpen || !kbLoaded || kbError || !knowledgeBases.length) return;
  const full =
    selectedKnowledgeBases.length >= window.KnowledgePicker.MAX_SELECTED;
  for (const box of kbPanelList.querySelectorAll("input[type=checkbox]")) {
    const checked = selectedKnowledgeBases.includes(box.value);
    box.checked = checked;
    box.disabled = !checked && full;
  }
  kbPanelStatus.textContent = kbStatusHint();
}

function openKbPanel() {
  if (kbPanelOpen) return;
  kbPanelOpen = true;
  kbPanel.hidden = false;
  kbToggle.setAttribute("aria-expanded", "true");
  renderKbPanel();
  loadKnowledgeBases({ silent: kbLoaded });
}

function closeKbPanel() {
  if (!kbPanelOpen) return;
  kbPanelOpen = false;
  kbPanel.hidden = true;
  kbToggle.setAttribute("aria-expanded", "false");
}

function renderKnowledgeCard(container, knowledge) {
  const summary = window.KnowledgePicker.summarizeKnowledge(knowledge);
  if (!summary.bases.length) return;

  const card = document.createElement("div");
  card.className = "kb-card";

  const head = document.createElement("button");
  head.type = "button";
  head.className = "kb-card-head";
  head.setAttribute("aria-expanded", "false");

  const title = document.createElement("span");
  title.className = "kb-card-title";
  title.textContent = summary.title;

  const meta = document.createElement("span");
  meta.className = "kb-card-meta";
  meta.textContent = summary.meta;

  const detail = document.createElement("div");
  detail.className = "kb-card-detail";
  detail.hidden = true;

  const hits = Array.isArray(knowledge?.hits) ? knowledge.hits : [];
  if (!hits.length) {
    const empty = document.createElement("p");
    empty.className = "kb-hit-empty";
    empty.textContent = "所选知识库中没有检索到与问题相关的资料。";
    detail.append(empty);
  } else {
    for (const hit of hits) {
      const block = document.createElement("div");
      block.className = "kb-hit";

      const row = document.createElement("div");
      row.className = "kb-hit-meta";

      const source = document.createElement("span");
      source.className = "kb-hit-source";
      source.textContent = `来源：${hit.source || "未知来源"}`;

      const base = document.createElement("span");
      base.textContent = `知识库：${hit.base || "—"}`;

      const score = document.createElement("span");
      score.textContent = `相关度：${window.KnowledgePicker.formatScore(hit.score)}`;

      row.append(source, base, score);

      const text = document.createElement("p");
      text.className = "kb-hit-text";
      text.textContent = hit.text || "";

      block.append(row, text);
      detail.append(block);
    }
  }

  head.addEventListener("click", () => {
    const open = head.getAttribute("aria-expanded") === "true";
    head.setAttribute("aria-expanded", String(!open));
    detail.hidden = open;
  });

  head.append(title, meta);
  card.append(head, detail);
  container.append(card);
}

function nearBottom() {
  return (
    conversation.scrollHeight - conversation.scrollTop - conversation.clientHeight <
    80
  );
}

function scrollToBottom(force = false) {
  if (force || follow) conversation.scrollTop = conversation.scrollHeight;
}

conversation.addEventListener("scroll", () => {
  follow = nearBottom();
});

function setEmpty(visible) {
  emptyState.hidden = !visible;
}

function updateSendState() {
  sendButton.disabled = streaming || input.value.trim() === "";
}

function updateModeState() {
  modeButtons.forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
    button.disabled = streaming;
  });
}

function setStreaming(value) {
  streaming = value;
  updateSendState();
  updateModeState();
  newChatButton.disabled = value;
  sessionListEl.classList.toggle("is-busy", value);
}

function autoGrow() {
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
}

function setMarkdown(element, text) {
  const html = window.Markdown?.render(text);
  if (typeof html !== "string") {
    element.textContent = text;
    return;
  }
  element.classList.add("md");
  element.innerHTML = html;
}

function createMessage(role, text = "", asMarkdown = false) {
  const wrap = document.createElement("div");
  wrap.className = `message ${role}`;

  const body = document.createElement("div");
  body.className = "message-body";

  if (role === "assistant") {
    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.setAttribute("aria-hidden", "true");
    wrap.append(avatar);
  }

  const bubble = document.createElement("div");
  bubble.className = "bubble";
  if (asMarkdown) setMarkdown(bubble, text);
  else bubble.textContent = text;

  body.append(bubble);
  wrap.append(body);
  messagesEl.append(wrap);
  return bubble;
}

function renderPendingCard(container, pending) {
  const card = document.createElement("div");
  card.className = "pending-card";

  const summary = document.createElement("p");
  summary.className = "pending-summary";
  summary.textContent = pending.summary || "待确认的账目变更";

  const actions = document.createElement("div");
  actions.className = "pending-actions";

  const confirm = document.createElement("button");
  confirm.type = "button";
  confirm.textContent = pending.action === "delete" ? "确认删除" : "确认记账";

  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "secondary";
  cancel.textContent = "取消";

  const status = document.createElement("span");
  status.className = "pending-status";
  status.setAttribute("role", "status");

  async function settle(verb, label) {
    confirm.disabled = cancel.disabled = true;
    status.textContent = "处理中…";
    let result;
    try {
      result =
        verb === "confirm"
          ? await ledger.confirm(pending.pending_id)
          : await ledger.cancel(pending.pending_id);
    } catch (error) {
      confirm.disabled = cancel.disabled = false;
      status.textContent = `${label}失败：${error.message}`;
      return;
    }
    card.classList.add("is-done");
    status.textContent = result?.summary ? `${label}：${result.summary}` : label;
    refreshSessions();
  }

  confirm.addEventListener("click", () => settle("confirm", "已确认"));
  cancel.addEventListener("click", () => settle("cancel", "已取消"));

  actions.append(confirm, cancel);
  card.append(summary, actions, status);
  container.append(card);
}

function renderToolCard(container, tool) {
  const card = document.createElement("div");
  card.className = "tool-card";

  const head = document.createElement("button");
  head.type = "button";
  head.className = "tool-card-head";
  head.setAttribute("aria-expanded", "false");

  const name = document.createElement("span");
  name.className = "tool-card-name";
  name.textContent = window.ToolCalls?.label(tool.name) ?? String(tool.name ?? "");

  const raw = document.createElement("code");
  raw.className = "tool-card-raw";
  raw.textContent = typeof tool.name === "string" ? tool.name : "";

  const detail = document.createElement("div");
  detail.className = "tool-card-detail";
  detail.hidden = true;

  function section(title, value) {
    const box = document.createElement("div");
    box.className = "tool-card-section";
    const label = document.createElement("span");
    label.className = "tool-card-label";
    label.textContent = title;
    const pre = document.createElement("pre");
    pre.textContent = value;
    box.append(label, pre);
    return box;
  }

  const args = window.ToolCalls?.pretty(tool.arguments) ?? "";
  const result = window.ToolCalls?.pretty(tool.result);
  detail.append(section("参数", args || "（无）"));
  if (typeof result === "string") detail.append(section("结果", result || "（空）"));

  head.addEventListener("click", () => {
    const open = head.getAttribute("aria-expanded") === "true";
    head.setAttribute("aria-expanded", String(!open));
    detail.hidden = open;
  });

  head.append(name, raw);
  card.append(head, detail);
  container.append(card);
}

function showTyping(bubble) {
  const dots = document.createElement("span");
  dots.className = "typing";
  dots.setAttribute("aria-label", "正在输入");
  for (let i = 0; i < 3; i += 1) dots.append(document.createElement("i"));
  bubble.append(dots);
  return () => dots.remove();
}

function errorMessage(error) {
  const detail = error.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg ?? String(item)).join("；");
  return error.message ?? String(error);
}

const DELETE_ICON =
  '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">' +
  '<path d="M4.5 4.5l7 7M11.5 4.5l-7 7" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';

function formatTime(timestamp) {
  const date = new Date(timestamp);
  const now = new Date();
  const pad = (value) => String(value).padStart(2, "0");
  if (date.toDateString() === now.toDateString()) {
    return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }
  if (date.getFullYear() === now.getFullYear()) {
    return `${date.getMonth() + 1}月${date.getDate()}日`;
  }
  return `${date.getFullYear()}/${date.getMonth() + 1}/${date.getDate()}`;
}

function recordMessage(role, content) {
  historyMessage.push({ role, content });
}

function renderSessionList(sessions) {
  sessionListEl.replaceChildren();
  sessionEmpty.hidden = sessions.length > 0;

  for (const session of sessions) {
    const item = document.createElement("li");
    item.className = "session-item";
    if (session.id === activeSessionId) item.classList.add("active");

    const open = document.createElement("button");
    open.type = "button";
    open.className = "session-open";
    if (session.id === activeSessionId) open.setAttribute("aria-current", "true");
    const title = document.createElement("span");
    title.className = "session-title";
    title.textContent = session.title;
    const time = document.createElement("span");
    time.className = "session-time";
    time.textContent = formatTime(session.updated_at);
    open.append(title, time);
    open.addEventListener("click", () => openSession(session.id));

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "session-delete";
    remove.title = "删除会话";
    remove.setAttribute("aria-label", `删除会话：${session.title}`);
    remove.innerHTML = DELETE_ICON;
    remove.addEventListener("click", () => removeSession(session.id));

    item.append(open, remove);
    sessionListEl.append(item);
  }
}

function renderMessages(messages) {
  generation += 1;
  activeController?.abort();
  activeController = null;
  setStreaming(false);
  historyMessage.length = 0;
  messagesEl.replaceChildren();
  for (const message of messages) {
    if (message.role !== "user" && message.role !== "assistant") continue;
    historyMessage.push({ role: message.role, content: message.content });
    createMessage(message.role, message.content, message.role === "assistant");
  }
  setEmpty(messages.length === 0);
}

async function openSession(id) {
  if (streaming || id === activeSessionId) {
    closeSidebar();
    return;
  }
  try {
    const session = await store.get(id);
    activeSessionId = session.id;
    store.setActiveId(session.id);
    renderMessages(session.messages);
    chatTitle.textContent = session.title;
    syncAgentControl(session.agent);
    scrollToBottom(true);
    closeSidebar();
    input.focus();
  } catch {
    await refreshSessions();
  }
}

function startDraft() {
  generation += 1;
  activeController?.abort();
  activeController = null;
  setStreaming(false);
  activeSessionId = null;
  store.setActiveId(null);
  historyMessage.length = 0;
  messagesEl.replaceChildren();
  setEmpty(true);
  chatTitle.textContent = "新对话";
  syncAgentControl();
  renderSessionList(sessionsCache);
  scrollToBottom(true);
  input.focus();
}

function newChat() {
  if (streaming) return;
  if (!activeSessionId && historyMessage.length === 0) {
    closeSidebar();
    input.focus();
    return;
  }
  startDraft();
  closeSidebar();
}

async function removeSession(id) {
  if (streaming) return;
  try {
    await store.remove(id);
  } catch {
    return;
  }
  if (id !== activeSessionId) {
    await refreshSessions();
    return;
  }
  activeSessionId = null;
  store.setActiveId(null);
  const sessions = await refreshSessions();
  const next = sessions[0];
  if (!next) {
    startDraft();
    return;
  }
  await openSession(next.id);
}

function openSidebar() {
  sidebar.classList.add("open");
  sidebarToggle.setAttribute("aria-expanded", "true");
  sidebarOverlay.hidden = false;
}

function closeSidebar() {
  if (!sidebar.classList.contains("open")) return;
  const hadFocus = sidebar.contains(document.activeElement);
  sidebar.classList.remove("open");
  sidebarToggle.setAttribute("aria-expanded", "false");
  sidebarOverlay.hidden = true;
  if (hadFocus) sidebarToggle.focus();
}

function createTypewriter(node, alive) {
  let pending = "";
  let visible = "";
  let timer = null;
  let onIdle = null;

  function settle() {
    if (!onIdle) return;
    const resolve = onIdle;
    onIdle = null;
    resolve();
  }

  function pump() {
    timer = null;
    if (!alive()) {
      pending = "";
      settle();
      return;
    }
    if (!pending) {
      settle();
      return;
    }
    const step = Math.max(1, Math.ceil(pending.length / 40));
    visible += pending.slice(0, step);
    pending = pending.slice(step);
    node.textContent = visible;
    scrollToBottom();
    timer = setTimeout(pump, 16);
  }

  function start() {
    if (!timer) timer = setTimeout(pump, 16);
  }

  return {
    push(chunk) {
      if (reduceMotion.matches) {
        visible += chunk;
        node.textContent = visible;
        scrollToBottom();
        return;
      }
      pending += chunk;
      start();
    },
    finish() {
      if (!pending) return Promise.resolve();
      return new Promise((resolve) => {
        onIdle = resolve;
        start();
      });
    },
    cancel() {
      if (timer) clearTimeout(timer);
      timer = null;
      pending = "";
      settle();
    },
  };
}

async function streamReply(
  text,
  messages,
  bubble,
  token,
  hideTyping,
  controller,
  knowledgeBases = []
) {
  const holder = bubble.parentElement;
  const segments = [];
  let currentBubble = bubble;
  let current = null;
  let reply = "";
  let failure = null;
  let sawTools = false;
  let readOffset = 0;
  let typingVisible = true;

  const alive = () => token === generation;

  function hideTypingOnce() {
    if (!typingVisible) return;
    typingVisible = false;
    hideTyping();
  }

  function ensureSegment() {
    if (current) return current;
    if (!currentBubble) {
      currentBubble = document.createElement("div");
      currentBubble.className = "bubble";
      holder.append(currentBubble);
    }
    const node = document.createElement("span");
    currentBubble.append(node);
    current = {
      bubble: currentBubble,
      text: "",
      writer: createTypewriter(node, alive),
    };
    segments.push(current);
    return current;
  }

  // 收尾当前文字段；没有文字就丢掉（包括还没写入内容的空气泡），下一段文字另起气泡
  function sealSegment() {
    if (current?.text) {
      current = null;
      currentBubble = null;
      return;
    }
    if (current) {
      current.writer.cancel();
      segments.pop();
    }
    currentBubble?.remove();
    current = null;
    currentBubble = null;
  }

  function cancelAll() {
    for (const segment of segments) segment.writer.cancel();
  }

  const parser = window.SseParser.createSseParser((payload) => {
    if (!alive() || payload === "[DONE]") return;
    let data;
    try {
      data = JSON.parse(payload);
    } catch {
      return;
    }
    if (typeof data.error === "string") {
      failure = data.error;
      return;
    }
    if (data.knowledge && Array.isArray(data.knowledge.bases)) {
      hideTypingOnce();
      sealSegment();
      renderKnowledgeCard(holder, data.knowledge);
      return;
    }
    if (Array.isArray(data.tools) && data.tools.length) {
      hideTypingOnce();
      sealSegment();
      for (const tool of data.tools) renderToolCard(holder, tool);
      sawTools = true;
      return;
    }
    if (data.pending && typeof data.pending.pending_id === "string") {
      hideTypingOnce();
      sealSegment();
      renderPendingCard(holder, data.pending);
      return;
    }
    if (typeof data.content !== "string" || data.content === "") return;
    hideTypingOnce();
    const segment = ensureSegment();
    reply += data.content;
    segment.text += data.content;
    segment.writer.push(data.content);
  });

  try {
    const payload = { q: text, messages, session_id: activeSessionId };
    if (knowledgeBases.length) payload.knowledge_bases = knowledgeBases;
    const response = await axios.post(
      "/api/chat/stream",
      payload,
      {
        signal: controller.signal,
        onDownloadProgress: (progress) => {
          const body = progress.event?.target?.responseText;
          if (!body || body.length <= readOffset) return;
          parser.push(body.slice(readOffset));
          readOffset = body.length;
        },
      }
    );
    if (!alive()) {
      cancelAll();
      return null;
    }
    if (typeof response.data === "string" && response.data.length > readOffset) {
      parser.push(response.data.slice(readOffset));
      readOffset = response.data.length;
    }
  } catch (error) {
    if (!alive() || axios.isCancel?.(error)) {
      cancelAll();
      return null;
    }
    failure = failure ?? errorMessage(error);
  }

  if (!alive()) {
    cancelAll();
    return null;
  }

  hideTypingOnce();
  for (const segment of segments) await segment.writer.finish();
  if (!alive()) return null;

  if (failure) {
    for (const segment of segments) setMarkdown(segment.bubble, segment.text);
    const note = document.createElement("p");
    note.className = "message-error";
    note.textContent = reply ? `[中断：${failure}]` : `请求失败：${failure}`;
    holder.append(note);
    return null;
  }
  if (!reply) {
    sealSegment();
    if (!sawTools) {
      const placeholder = document.createElement("div");
      placeholder.className = "bubble";
      placeholder.textContent = "（模型没有返回内容）";
      holder.append(placeholder);
    }
    return null;
  }
  for (const segment of segments) setMarkdown(segment.bubble, segment.text);
  return reply;
}

// 发送消息 处理函数
async function send() {
  const text = input.value.trim();
  if (!text || streaming) return;
  closeKbPanel();

  // 以页面上实际显示的智能体为准；会话锁定时下拉框里就是会话绑定的那个
  const agentName = agentSelect.value || selectedAgent || "ledger";
  if (!agentSelect.disabled) rememberAgent(agentName);

  const token = ++generation;
  setStreaming(true);
  follow = true;

  input.value = "";
  autoGrow();
  setEmpty(false);

  if (!activeSessionId) {
    try {
      const session = await store.create(agentName);
      activeSessionId = session.id;
      store.setActiveId(session.id);
      syncAgentControl(session.agent);
      sessionsCache = [session, ...sessionsCache];
      renderSessionList(sessionsCache);
    } catch {
      setStreaming(false);
      input.value = text;
      autoGrow();
      updateSendState();
      return;
    }
  }

  const assistant = agents.find((item) => item.name === agentName);
  const scoped = Array.isArray(assistant?.bases);
  const kbNames = scoped ? assistant.bases.slice() : selectedKnowledgeBases.slice();
  const requestMessages = historyMessage.slice();
  recordMessage("user", text);
  const userBubble = createMessage("user", text);
  if (kbNames.length) {
    const tag = document.createElement("span");
    tag.className = "kb-message-tag";
    tag.textContent = `知识库：${kbNames.join("、")}`;
    userBubble.parentElement.append(tag);
  }
  scrollToBottom(true);

  const bubble = createMessage("assistant");
  scrollToBottom(true);
  const hideTyping = showTyping(bubble);

  const controller = new AbortController();
  activeController = controller;

  try {
    if (mode === "stream") {
      const reply = await streamReply(
        text,
        requestMessages,
        bubble,
        token,
        hideTyping,
        controller,
        scoped ? [] : kbNames
      );
      if (token !== generation) return;
      if (reply) recordMessage("assistant", reply);
      else if (bubble.textContent) recordMessage("assistant", bubble.textContent);
    } else {
      const payload = {
        q: text,
        messages: requestMessages,
        session_id: activeSessionId,
      };
      if (kbNames.length && !scoped) payload.knowledge_bases = kbNames;
      const { data } = await axios.post("/api/chat", payload, {
        signal: controller.signal,
      });
      if (token !== generation) return;
      if (data.knowledge) {
        renderKnowledgeCard(bubble.parentElement, data.knowledge);
        bubble.parentElement.append(bubble);
      }
      const reply = typeof data.content === "string" ? data.content : JSON.stringify(data);
      if (typeof data.content === "string") setMarkdown(bubble, reply);
      else bubble.textContent = reply;
      for (const item of data.pending ?? []) renderPendingCard(bubble.parentElement, item);
      scrollToBottom();
      recordMessage("assistant", reply);
    }
  } catch (error) {
    if (token !== generation || axios.isCancel?.(error)) return;
    hideTyping();
    const message = `请求失败：${errorMessage(error)}`;
    bubble.textContent = message;
    recordMessage("assistant", message);
  } finally {
    if (activeController === controller) activeController = null;
    if (token === generation) {
      await refreshSessions();
      setStreaming(false);
      scrollToBottom();
      input.focus();
    }
  }
}

async function boot() {
  // 用户可能在加载过程中已经开始新对话/发送，这里用代次快照避免晚到的结果覆盖
  const token = generation;
  loadKnowledgeBases({ silent: true });
  await loadAgents();
  if (token !== generation) return;
  const sessions = await refreshSessions();
  if (token !== generation) return;
  const lastId = store.getActiveId();
  const target = sessions.find((item) => item.id === lastId) ?? sessions[0];
  if (!target) {
    startDraft();
    return;
  }
  try {
    const session = await store.get(target.id);
    if (token !== generation) return;
    activeSessionId = session.id;
    store.setActiveId(session.id);
    renderMessages(session.messages);
    chatTitle.textContent = session.title;
    syncAgentControl(session.agent);
    scrollToBottom(true);
  } catch {
    startDraft();
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  send();
});

modeButtons.forEach((button) => {
  button.addEventListener("click", () => {
    if (streaming || button.dataset.mode === mode) return;
    mode = button.dataset.mode;
    updateModeState();
  });
});

agentSelect.addEventListener("change", () => {
  if (agentSelect.disabled) return;
  rememberAgent(agentSelect.value);
  renderKbTray();
});

input.addEventListener("input", () => {
  autoGrow();
  updateSendState();
});

input.addEventListener("compositionstart", () => {
  composing = true;
});

input.addEventListener("compositionend", () => {
  composing = false;
});

input.addEventListener("keydown", (event) => {
  if (
    event.key === "Enter" &&
    !event.shiftKey &&
    !composing &&
    !event.isComposing
  ) {
    event.preventDefault();
    send();
  }
});

newChatButton.addEventListener("click", newChat);

sidebarToggle.addEventListener("click", () => {
  if (sidebar.classList.contains("open")) closeSidebar();
  else openSidebar();
});

sidebarOverlay.addEventListener("click", closeSidebar);

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  if (kbPanelOpen) {
    closeKbPanel();
    kbToggle.focus();
    return;
  }
  closeSidebar();
});

document.addEventListener("click", (event) => {
  if (!kbPanelOpen) return;
  if (
    kbPanel.contains(event.target) ||
    kbToggle.contains(event.target) ||
    kbTray.contains(event.target)
  ) {
    return;
  }
  closeKbPanel();
});

kbToggle.addEventListener("click", () => {
  if (kbPanelOpen) closeKbPanel();
  else openKbPanel();
});

window
  .matchMedia("(min-width: 769px)")
  .addEventListener("change", (event) => {
    if (event.matches) closeSidebar();
  });

document.querySelectorAll(".suggestion").forEach((button) => {
  button.addEventListener("click", () => {
    input.value = button.dataset.prompt ?? "";
    autoGrow();
    updateSendState();
    send();
  });
});

renderKbTray();
updateSendState();
updateModeState();
autoGrow();
boot();
