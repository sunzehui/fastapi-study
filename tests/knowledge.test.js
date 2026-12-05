const test = require("node:test");
const assert = require("node:assert");
const {
  SUPPORTED_SUFFIXES,
  EMBED_DIM,
  MODE_LABELS,
  MAX_CHUNK_SIZE,
  isSupportedFile,
  isChunkMode,
  validateChunkParams,
  buildSplitBody,
  formatBytes,
  readError,
} = require("../app/static/knowledge.js");

test("支持 pdf/docx/txt/markdown，后缀大小写不敏感", () => {
  for (const suffix of SUPPORTED_SUFFIXES) {
    assert.strictEqual(isSupportedFile(`报告${suffix}`), true);
    assert.strictEqual(isSupportedFile(`报告${suffix.toUpperCase()}`), true);
  }
  assert.strictEqual(isSupportedFile("data.csv"), false);
  assert.strictEqual(isSupportedFile("noext"), false);
});

test("embedding 维度与后端 bge-small-zh 一致", () => {
  assert.strictEqual(EMBED_DIM, 512);
});

test("三种切分方式都有中文标签", () => {
  assert.deepStrictEqual(Object.keys(MODE_LABELS).sort(), [
    "fixed",
    "line",
    "paragraph",
  ]);
  assert.strictEqual(isChunkMode("line"), true);
  assert.strictEqual(isChunkMode("sentence"), false);
});

test("isChunkMode 不把原型链上的键当成模式", () => {
  assert.strictEqual(isChunkMode("__proto__"), false);
  assert.strictEqual(isChunkMode("constructor"), false);
  assert.strictEqual(isChunkMode("toString"), false);
});

test("MAX_CHUNK_SIZE 与后端上限一致", () => {
  assert.strictEqual(MAX_CHUNK_SIZE, 8000);
});

test("切分参数校验", () => {
  assert.strictEqual(validateChunkParams(800, 100), null);
  assert.match(validateChunkParams(0, 0), /Chunk Size/);
  assert.match(validateChunkParams(Number.NaN, 0), /Chunk Size/);
  assert.match(validateChunkParams(8001, 0), /8000/);
  assert.match(validateChunkParams(800, -1), /Chunk Overlap/);
  assert.match(validateChunkParams(800, 100.5), /整数/);
  assert.match(validateChunkParams(800, 800), /小于/);
});

test("切分请求体只带后端需要的字段", () => {
  const body = buildSplitBody("正文", { mode: "paragraph", size: 800, overlap: 100 });

  assert.deepStrictEqual(body, {
    text: "正文",
    mode: "paragraph",
    size: 800,
    overlap: 100,
  });
});

test("文件大小格式化", () => {
  assert.strictEqual(formatBytes(0), "0 B");
  assert.strictEqual(formatBytes(500), "500 B");
  assert.strictEqual(formatBytes(1023), "1023 B");
  assert.strictEqual(formatBytes(1024), "1.0 KB");
  assert.strictEqual(formatBytes(1024 * 1024 - 1), "1.0 MB");
  assert.strictEqual(formatBytes(1024 * 1024), "1.0 MB");
  assert.strictEqual(formatBytes(10 * 1024 * 1024), "10 MB");
  assert.strictEqual(formatBytes(Number.NaN), "—");
  assert.strictEqual(formatBytes(-1), "—");
});

test("readError 提取可读的服务端错误", async () => {
  const response = (body, status = 400) => ({
    status,
    json: async () => body,
  });

  assert.strictEqual(
    await readError(response({ detail: "文件超过 10MB 上限" })),
    "文件超过 10MB 上限"
  );
  assert.strictEqual(
    await readError(response({ detail: [{ msg: "a" }, { msg: "b" }] }, 422)),
    "a；b"
  );
  assert.strictEqual(
    await readError(
      response({ detail: [{ msg: "Value error, 文本超过字符上限" }] }, 422)
    ),
    "文本超过字符上限"
  );
  assert.strictEqual(
    await readError(response({ detail: { msg: "x" } }, 422)),
    "请求失败（422）"
  );
  assert.strictEqual(
    await readError({
      status: 500,
      json: async () => {
        throw new Error("not json");
      },
    }),
    "请求失败（500）"
  );
});
