const test = require("node:test");
const assert = require("node:assert");
const { chatPath, normalizeAgents, createClient } = require("../app/static/agents-page.js");

test("chatPath 对助手名做 URL 编码", () => {
  assert.strictEqual(chatPath("pantry"), "/chat/pantry");
  assert.strictEqual(chatPath("kb_a/b"), "/chat/kb_a%2Fb");
});

test("normalizeAgents 过滤非法项并补全字段", () => {
  assert.deepStrictEqual(
    normalizeAgents([
      { name: " pantry ", label: " 食谱助手 ", description: "记食材" },
      { name: "kb_1", label: "售后", bases: ["kb1"] },
      { name: "" },
      null,
      42,
    ]),
    [
      { name: "pantry", label: "食谱助手", logo: "🤖", description: "记食材", bases: null, builtin: true },
      { name: "kb_1", label: "售后", logo: "🤖", description: "", bases: ["kb1"], builtin: false },
    ]
  );
  assert.deepStrictEqual(normalizeAgents({}), []);
  assert.deepStrictEqual(normalizeAgents(null), []);
});

test("createClient 拉取助手列表", async () => {
  const http = {
    async get(url) {
      assert.strictEqual(url, "/api/agents");
      return { data: [{ name: "pantry", label: "食谱助手", logo: "🥕", description: "记食材" }] };
    },
  };
  const client = createClient(http);
  assert.deepStrictEqual(await client.list(), [
    { name: "pantry", label: "食谱助手", logo: "🥕", description: "记食材", bases: null, builtin: true },
  ]);
});

function fakeElement(tag) {
  const listeners = {};
  const el = {
    tagName: tag,
    className: "",
    textContent: "",
    hidden: false,
    scrollHeight: 0,
    clientHeight: 0,
    children: [],
    attributes: {},
    classList: {
      _set: new Set(),
      toggle(name, force) {
        const next = force === undefined ? !this._set.has(name) : force;
        if (next) this._set.add(name);
        else this._set.delete(name);
        return next;
      },
      contains(name) {
        return this._set.has(name);
      },
    },
    append(...nodes) {
      this.children.push(...nodes);
    },
    replaceChildren() {
      this.children = [];
    },
    setAttribute(name, value) {
      this.attributes[name] = String(value);
    },
    addEventListener(type, fn) {
      (listeners[type] ||= []).push(fn);
    },
    dispatch(type, event) {
      for (const fn of listeners[type] || []) fn(event);
    },
    closest(selector) {
      return this.closestResult ?? null;
    },
  };
  return el;
}

function fakeDocument() {
  const ids = {
    "assistant-list": fakeElement("ul"),
    "assistants-loading": fakeElement("p"),
    "assistants-error": fakeElement("p"),
  };
  return {
    ids,
    createElement: (tag) => fakeElement(tag),
    getElementById: (id) => ids[id] || null,
  };
}

test("点击卡片主体也会跳转到聊天页，点展开按钮不跳转", async () => {
  const doc = fakeDocument();
  const { mount } = require("../app/static/agents-page.js");
  global.window = { location: { href: "" } };
  try {
    const client = {
      async list() {
        return [
          {
            name: "pantry",
            label: "食谱助手",
            logo: "🥕",
            description: "很长的介绍",
            bases: null,
          },
        ];
      },
    };
    mount(doc, client);
    await new Promise((resolve) => setTimeout(resolve, 10));

    const card = doc.ids["assistant-list"].children[0].children[0];
    const desc = card.children.find((child) => child.className === "assistant-card-desc");
    card.dispatch("click", { target: desc });
    assert.strictEqual(global.window.location.href, "/chat/pantry");

    global.window.location.href = "";
    const expand = card.children.find((child) => child.className === "assistant-expand");
    const buttonTarget = { closest: () => ({}) };
    card.dispatch("click", { target: buttonTarget });
    assert.strictEqual(global.window.location.href, "");
    assert.strictEqual(card.attributes.role, "link");
  } finally {
    delete global.window;
  }
});

test("createClient 支持知识库列表与绑定接口", async () => {
  const calls = [];
  const http = {
    async get(url) {
      calls.push({ method: "GET", url });
      return { data: { bases: [{ name: "kb1", count: 3 }] } };
    },
    async put(url, body) {
      calls.push({ method: "PUT", url, body });
      return { data: { name: "pantry", bases: body.bases } };
    },
  };
  const client = createClient(http);

  assert.deepStrictEqual(await client.listKnowledgeBases(), [{ name: "kb1", count: 3 }]);
  assert.deepStrictEqual(await client.bindKnowledge("kb_a/b", ["kb1"]), {
    name: "pantry",
    bases: ["kb1"],
  });
  assert.deepStrictEqual(calls, [
    { method: "GET", url: "/api/knowledge/bases" },
    { method: "PUT", url: "/api/agents/kb_a%2Fb/knowledge", body: { bases: ["kb1"] } },
  ]);
});
