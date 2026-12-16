const test = require("node:test");
const assert = require("node:assert");
const {
  STORAGE_KEY,
  MAX_SELECTED,
  normalizeNames,
  readStoredBases,
  writeStoredBases,
  toggleBase,
  reconcileSelection,
  summarizeKnowledge,
  formatScore,
  createClient,
} = require("../app/static/knowledge-picker.js");

function fakeStorage(seed = {}) {
  const data = new Map(Object.entries(seed));
  return {
    data,
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
  };
}

test("选择上限与存储键保持稳定", () => {
  assert.strictEqual(MAX_SELECTED, 5);
  assert.strictEqual(STORAGE_KEY, "fastapi-chat.knowledge-bases.v1");
});

test("normalizeNames 去空白去重并截断到上限", () => {
  assert.deepStrictEqual(
    normalizeNames([" 产品库 ", "产品库", "", "  ", 42, null, "售后库"]),
    ["产品库", "售后库"]
  );
  assert.deepStrictEqual(normalizeNames(null), []);
  assert.deepStrictEqual(normalizeNames("不是数组"), []);
  const many = Array.from({ length: 8 }, (_, index) => `库${index}`);
  assert.strictEqual(normalizeNames(many).length, MAX_SELECTED);
});

test("readStoredBases 解析存储失败时回退为空", () => {
  const storage = fakeStorage({ [STORAGE_KEY]: '["产品库"," 售后库 ","产品库"]' });
  assert.deepStrictEqual(readStoredBases(storage), ["产品库", "售后库"]);

  assert.deepStrictEqual(readStoredBases(fakeStorage()), []);
  assert.deepStrictEqual(
    readStoredBases(fakeStorage({ [STORAGE_KEY]: "{bad" })),
    []
  );
  assert.deepStrictEqual(
    readStoredBases(fakeStorage({ [STORAGE_KEY]: '{"bases":["a"]}' })),
    []
  );
  assert.deepStrictEqual(readStoredBases(null), []);
  assert.deepStrictEqual(
    readStoredBases({
      getItem() {
        throw new Error("denied");
      },
    }),
    []
  );
});

test("writeStoredBases 空选择会清理存储，异常时不影响页面状态", () => {
  const storage = fakeStorage();
  assert.deepStrictEqual(writeStoredBases([" 产品库 ", "产品库"], storage), [
    "产品库",
  ]);
  assert.strictEqual(storage.getItem(STORAGE_KEY), '["产品库"]');

  assert.deepStrictEqual(writeStoredBases([], storage), []);
  assert.strictEqual(storage.getItem(STORAGE_KEY), null);

  const broken = {
    setItem() {
      throw new Error("quota");
    },
    removeItem() {
      throw new Error("quota");
    },
  };
  assert.deepStrictEqual(writeStoredBases(["产品库"], broken), ["产品库"]);
  assert.deepStrictEqual(writeStoredBases(["产品库"], null), ["产品库"]);
});

test("toggleBase 返回新数组且达到上限后不再添加", () => {
  const original = ["库0", "库1"];
  assert.deepStrictEqual(toggleBase(original, "库2"), ["库0", "库1", "库2"]);
  assert.deepStrictEqual(original, ["库0", "库1"]);

  assert.deepStrictEqual(toggleBase(original, "库0"), ["库1"]);
  assert.deepStrictEqual(toggleBase(original, "  "), ["库0", "库1"]);
  assert.deepStrictEqual(toggleBase(original, null), ["库0", "库1"]);

  const full = ["库0", "库1", "库2", "库3", "库4"];
  assert.deepStrictEqual(toggleBase(full, "库5"), full);
});

test("reconcileSelection 过滤已删除的知识库并保留顺序", () => {
  const available = [{ name: "售后库" }, { name: "产品库" }, { name: "空" }];
  assert.deepStrictEqual(
    reconcileSelection(["产品库", "已删除", "售后库"], available),
    ["产品库", "售后库"]
  );
  assert.deepStrictEqual(reconcileSelection(["x"], []), []);
  assert.deepStrictEqual(reconcileSelection(undefined, null), []);
});

test("summarizeKnowledge 生成卡片标题与命中摘要", () => {
  assert.deepStrictEqual(
    summarizeKnowledge({
      bases: ["产品库", "售后库"],
      hits: [{ text: "a" }, { text: "b" }],
    }),
    {
      bases: ["产品库", "售后库"],
      hitCount: 2,
      title: "知识库：产品库、售后库",
      meta: "命中 2 条资料",
    }
  );
  assert.deepStrictEqual(summarizeKnowledge({ bases: ["产品库"], hits: [] }), {
    bases: ["产品库"],
    hitCount: 0,
    title: "知识库：产品库",
    meta: "未检索到相关资料",
  });
  assert.deepStrictEqual(summarizeKnowledge(null), {
    bases: [],
    hitCount: 0,
    title: "知识库",
    meta: "未检索到相关资料",
  });
});

test("formatScore 保留三位小数，非法值显示占位", () => {
  assert.strictEqual(formatScore(0.91234), "0.912");
  assert.strictEqual(formatScore("0.5"), "0.500");
  assert.strictEqual(formatScore(Number.NaN), "—");
  assert.strictEqual(formatScore(undefined), "—");
});

test("createClient.list 拉取知识库列表", async () => {
  const calls = [];
  const http = {
    async get(url) {
      calls.push(url);
      return { data: { bases: [{ name: "产品库", count: 3 }] } };
    },
  };
  const client = createClient(http);
  assert.deepStrictEqual(await client.list(), [{ name: "产品库", count: 3 }]);
  assert.deepStrictEqual(calls, ["/api/knowledge/bases"]);
});

test("createClient.list 对异常响应返回空数组并透传请求错误", async () => {
  const empty = createClient({
    async get() {
      return { data: {} };
    },
  });
  assert.deepStrictEqual(await empty.list(), []);

  const failing = createClient({
    async get() {
      throw new Error("network down");
    },
  });
  await assert.rejects(() => failing.list(), /network down/);
});
