const conversation = document.getElementById("conversation");
const messagesEl = document.getElementById("messages");
const emptyState = document.getElementById("empty-state");
const form = document.getElementById("composer");
const input = document.getElementById("input");
const sendButton = document.getElementById("send-button");
const clearButton = document.getElementById("clear-button");
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

let streaming = false;
let composing = false;
let follow = true;
let generation = 0;
const historyMessage = []

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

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

async function typeOut(bubble, text, token) {
  const node = document.createElement("span");
  bubble.append(node);

  if (reduceMotion.matches) {
    node.textContent = text;
    return;
  }

  const step = Math.max(1, Math.ceil(text.length / 110));
  for (let i = 0; i < text.length; i += step) {
    if (token !== generation) return;
    node.textContent = text.slice(0, i + step);
    scrollToBottom();
    await sleep(16);
  }
  node.textContent = text;
}

function errorMessage(error) {
  const detail = error.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg ?? String(item)).join("；");
  return error.message ?? String(error);
}

// 唯一需要改的地方：以后接真实接口时替换这个函数即可。
async function getReply(text) {
  try {
    const { data } = await axios.post("/api/chat", { q: text, messages: historyMessage});
    historyMessage.push(data);
    return data.content ?? JSON.stringify(data);
  } catch (error) {
    return `请求失败：${errorMessage(error)}`;
  }
}

// 发送消息 处理函数
async function send() {
  const text = input.value.trim();
  if (!text || streaming) return;

  const token = ++generation;
  streaming = true;
  follow = true;

  input.value = "";
  autoGrow();
  updateSendState();
  setEmpty(false);
  createMessage("user", text);
  scrollToBottom(true);

  const bubble = createMessage("assistant");
  scrollToBottom(true);
  const hideTyping = showTyping(bubble);

  const reply = await getReply(text);
  if (token !== generation) return;

  hideTyping();
  await typeOut(bubble, reply, token);
  if (token !== generation) return;

  streaming = false;
  updateSendState();
  scrollToBottom();
  input.focus();
}

function clearConversation() {
  generation += 1;
  streaming = false;
  hideTypingAll();
  messagesEl.replaceChildren();
  setEmpty(true);
  updateSendState();
  input.focus();
}

function hideTypingAll() {
  document.querySelectorAll(".typing").forEach((node) => node.remove());
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  send();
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
autoGrow();
input.focus();
