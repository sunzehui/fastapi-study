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

const store = window.ChatSessions.createClient(window.axios);
const ledger = window.LedgerActions.createClient(window.axios);

let sessionsCache = [];

async function refreshSessions() {
  try {
    sessionsCache = await store.list();
  } catch {
    sessionsCache = [];
  }
  renderSessionList(sessionsCache);
  const active = sessionsCache.find((item) => item.id === activeSessionId);
  if (active) chatTitle.textContent = active.title;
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

function renderPendingCard(bubble, pending) {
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
  bubble.parentElement.append(card);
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

async function streamReply(text, messages, bubble, token, hideTyping, controller) {
  const node = document.createElement("span");
  bubble.append(node);

  let reply = "";
  let failure = null;
  let readOffset = 0;
  const writer = createTypewriter(node, () => token === generation);

  const parser = window.SseParser.createSseParser((payload) => {
    if (token !== generation || payload === "[DONE]") return;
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
    if (data.pending && typeof data.pending.pending_id === "string") {
      hideTyping();
      renderPendingCard(bubble, data.pending);
      return;
    }
    if (typeof data.content !== "string" || data.content === "") return;
    if (!reply) hideTyping();
    reply += data.content;
    writer.push(data.content);
  });

  try {
    const response = await axios.post(
      "/api/chat/stream",
      { q: text, messages, session_id: activeSessionId },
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
    if (token !== generation) {
      writer.cancel();
      return null;
    }
    if (typeof response.data === "string" && response.data.length > readOffset) {
      parser.push(response.data.slice(readOffset));
      readOffset = response.data.length;
    }
  } catch (error) {
    if (token !== generation || axios.isCancel?.(error)) {
      writer.cancel();
      return null;
    }
    failure = failure ?? errorMessage(error);
  }

  if (token !== generation) {
    writer.cancel();
    return null;
  }

  hideTyping();
  await writer.finish();
  if (token !== generation) return null;

  if (failure) {
    node.textContent = reply ? `${reply}\n\n[中断：${failure}]` : `请求失败：${failure}`;
    return null;
  }
  if (!reply) {
    node.textContent = "（模型没有返回内容）";
    return null;
  }
  setMarkdown(bubble, reply);
  return reply;
}

// 发送消息 处理函数
async function send() {
  const text = input.value.trim();
  if (!text || streaming) return;

  const token = ++generation;
  setStreaming(true);
  follow = true;

  input.value = "";
  autoGrow();
  setEmpty(false);

  if (!activeSessionId) {
    try {
      const session = await store.create();
      activeSessionId = session.id;
      store.setActiveId(session.id);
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

  const requestMessages = historyMessage.slice();
  recordMessage("user", text);
  createMessage("user", text);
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
        controller
      );
      if (token !== generation) return;
      if (reply) recordMessage("assistant", reply);
      else if (bubble.textContent) recordMessage("assistant", bubble.textContent);
    } else {
      const { data } = await axios.post(
        "/api/chat",
        { q: text, messages: requestMessages, session_id: activeSessionId },
        { signal: controller.signal }
      );
      if (token !== generation) return;
      const reply = typeof data.content === "string" ? data.content : JSON.stringify(data);
      if (typeof data.content === "string") setMarkdown(bubble, reply);
      else bubble.textContent = reply;
      for (const item of data.pending ?? []) renderPendingCard(bubble, item);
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
  const sessions = await refreshSessions();
  const lastId = store.getActiveId();
  const target = sessions.find((item) => item.id === lastId) ?? sessions[0];
  if (!target) {
    startDraft();
    return;
  }
  try {
    const session = await store.get(target.id);
    activeSessionId = session.id;
    store.setActiveId(session.id);
    renderMessages(session.messages);
    chatTitle.textContent = session.title;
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
  if (event.key === "Escape") closeSidebar();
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

updateSendState();
updateModeState();
autoGrow();
boot();
