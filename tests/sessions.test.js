const test = require("node:test");
const assert = require("node:assert");
const { createClient, STORAGE_KEYS } = require("../app/static/sessions.js");

function fakeStorage(seed = {}) {
  const data = new Map(Object.entries(seed));
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
  };
}

function fakeHttp(handlers = {}) {
  const calls = [];
  async function call(method, url, body) {
    const entry = { method, url };
    if (body !== undefined) entry.body = body;
    calls.push(entry);
    const handler = handlers[`${method} ${url}`];
    if (!handler) throw new Error(`unexpected ${method} ${url}`);
    return { data: handler(body) };
  }
  return {
    calls,
    get: (url) => call("GET", url),
    post: (url, body) => call("POST", url, body),
    delete: (url) => call("DELETE", url),
  };
}

test("list 请求会话列表接口", async () => {
  const sessions = [{ id: "s1", title: "你好" }];
  const http = fakeHttp({ "GET /api/sessions": () => sessions });
  const client = createClient(http, fakeStorage());

  assert.deepStrictEqual(await client.list(), sessions);
  assert.deepStrictEqual(http.calls, [{ method: "GET", url: "/api/sessions" }]);
});

test("list 带 agent 时按助手筛选", async () => {
  const http = fakeHttp({ "GET /api/sessions?agent=general": () => [] });
  const client = createClient(http, fakeStorage());

  assert.deepStrictEqual(await client.list("general"), []);
  assert.deepStrictEqual(http.calls, [
    { method: "GET", url: "/api/sessions?agent=general" },
  ]);
});

test("create 请求创建接口", async () => {
  const created = { id: "s1", title: "新对话" };
  const http = fakeHttp({ "POST /api/sessions": () => created });
  const client = createClient(http, fakeStorage());

  assert.deepStrictEqual(await client.create(), created);
  assert.deepStrictEqual(http.calls, [
    { method: "POST", url: "/api/sessions", body: {} },
  ]);
});

test("create 带 agent 时发送 agent 字段", async () => {
  const http = fakeHttp({
    "POST /api/sessions": (body) => ({ id: "s1", agent: body.agent }),
  });
  const client = createClient(http, fakeStorage());

  const created = await client.create("general");

  assert.deepStrictEqual(created, { id: "s1", agent: "general" });
  assert.deepStrictEqual(http.calls, [
    { method: "POST", url: "/api/sessions", body: { agent: "general" } },
  ]);
});

test("get 对 id 做 URL 编码", async () => {
  const detail = { id: "a/b", messages: [] };
  const http = fakeHttp({ "GET /api/sessions/a%2Fb": () => detail });
  const client = createClient(http, fakeStorage());

  assert.deepStrictEqual(await client.get("a/b"), detail);
});

test("remove 请求删除接口", async () => {
  const http = fakeHttp({ "DELETE /api/sessions/s1": () => null });
  const client = createClient(http, fakeStorage());

  await client.remove("s1");
  assert.deepStrictEqual(http.calls, [{ method: "DELETE", url: "/api/sessions/s1" }]);
});

test("active 会话 id 可保存、恢复和清除", () => {
  const storage = fakeStorage();
  const client = createClient(fakeHttp(), storage);

  client.setActiveId("s1");
  assert.strictEqual(createClient(fakeHttp(), storage).getActiveId(), "s1");
  assert.strictEqual(storage.getItem(STORAGE_KEYS.active), "s1");

  client.setActiveId(null);
  assert.strictEqual(client.getActiveId(), null);
});

test("storage 抛错时不抛出", () => {
  const broken = {
    getItem() {
      throw new Error("denied");
    },
    setItem() {
      throw new Error("denied");
    },
    removeItem() {
      throw new Error("denied");
    },
  };
  const client = createClient(fakeHttp(), broken);

  assert.strictEqual(client.getActiveId(), null);
  assert.doesNotThrow(() => client.setActiveId("s1"));
});
