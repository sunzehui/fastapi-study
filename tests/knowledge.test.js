const test = require("node:test");
const assert = require("node:assert");
const {
  SUPPORTED_SUFFIXES,
  EMBED_DIM,
  MODE_LABELS,
  isSupportedFile,
  isChunkMode,
  validateChunkParams,
  buildSplitBody,
  formatBytes,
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

test("切分参数校验", () => {
  assert.strictEqual(validateChunkParams(800, 100), null);
  assert.match(validateChunkParams(0, 0), /Chunk Size/);
  assert.match(validateChunkParams(Number.NaN, 0), /Chunk Size/);
  assert.match(validateChunkParams(8001, 0), /8000/);
  assert.match(validateChunkParams(800, -1), /Chunk Overlap/);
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
  assert.strictEqual(formatBytes(500), "500 B");
  assert.strictEqual(formatBytes(1024), "1.0 KB");
  assert.strictEqual(formatBytes(10 * 1024 * 1024), "10 MB");
});
