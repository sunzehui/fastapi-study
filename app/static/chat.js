const conversation = document.getElementById("conversation");
const messagesEl = document.getElementById("messages");
const emptyState = document.getElementById("empty-state");
const form = document.getElementById("composer");
const input = document.getElementById("input");
const sendButton = document.getElementById("send-button");
const clearButton = document.getElementById("clear-button");
const modeButtons = document.querySelectorAll(".mode-option");
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

let mode = "stream";
let streaming = false;
let composing = false;
let follow = true;
let generation = 0;
let activeController = null;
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
}

function autoGrow() {
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
}

function createMessage(role, text = "") {
  const wrap = document.createElement("div");
  wrap.className = `message ${role}`;

  if (role === "assistant") {
    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.setAttribute("aria-hidden", "true");
    wrap.append(avatar);
  }

  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;

  wrap.append(bubble);
  messagesEl.append(wrap);
  return bubble;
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

function appendTurn(userText, assistantText) {
  historyMessage.push({ role: "user", content: userText });
  historyMessage.push({ role: "assistant", content: assistantText });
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
    if (typeof data.content !== "string" || data.content === "") return;
    if (!reply) hideTyping();
    reply += data.content;
    writer.push(data.content);
  });

  try {
    const response = await axios.post(
      "/api/chat/stream",
      { q: text, messages },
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
  createMessage("user", text);
  scrollToBottom(true);

  const bubble = createMessage("assistant");
  scrollToBottom(true);
  const hideTyping = showTyping(bubble);

  const requestMessages = historyMessage.slice();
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
      if (reply) appendTurn(text, reply);
    } else {
      const { data } = await axios.post(
        "/api/chat",
        { q: text, messages: requestMessages },
        { signal: controller.signal }
      );
      if (token !== generation) return;
      const reply = typeof data.content === "string" ? data.content : JSON.stringify(data);
      bubble.textContent = reply;
      scrollToBottom();
      appendTurn(text, reply);
    }
  } catch (error) {
    if (token !== generation || axios.isCancel?.(error)) return;
    hideTyping();
    bubble.textContent = `请求失败：${errorMessage(error)}`;
  } finally {
    if (activeController === controller) activeController = null;
    if (token === generation) {
      setStreaming(false);
      scrollToBottom();
      input.focus();
    }
  }
}

function clearConversation() {
  generation += 1;
  activeController?.abort();
  activeController = null;
  setStreaming(false);
  historyMessage.length = 0;
  hideTypingAll();
  messagesEl.replaceChildren();
  setEmpty(true);
  scrollToBottom(true);
  input.focus();
}

function hideTypingAll() {
  document.querySelectorAll(".typing").forEach((node) => node.remove());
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

clearButton.addEventListener("click", clearConversation);

document.querySelectorAll(".suggestion").forEach((button) => {
  button.addEventListener("click", () => {
    input.value = button.dataset.prompt ?? "";
    autoGrow();
    updateSendState();
    send();
  });
});

setEmpty(true);
updateSendState();
updateModeState();
autoGrow();
input.focus();
