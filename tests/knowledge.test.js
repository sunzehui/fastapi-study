const test = require("node:test");
const assert = require("node:assert");
const {
  SUPPORTED_SUFFIXES,
  EMBED_DIM,
  isSupportedFile,
  validateChunkParams,
  estimateChunks,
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

test("切分参数校验", () => {
  assert.strictEqual(validateChunkParams(800, 100), null);
  assert.match(validateChunkParams(0, 0), /Chunk Size/);
  assert.match(validateChunkParams(Number.NaN, 0), /Chunk Size/);
  assert.match(validateChunkParams(800, -1), /Chunk Overlap/);
  assert.match(validateChunkParams(800, 800), /小于/);
});

test("块数按有效步长估算", () => {
  assert.strictEqual(estimateChunks(0, 800, 100), 1);
  assert.strictEqual(estimateChunks(700, 800, 100), 1);
  assert.strictEqual(estimateChunks(701, 800, 100), 2);
  assert.strictEqual(estimateChunks(1600, 800, 100), 3);
});

test("文件大小格式化", () => {
  assert.strictEqual(formatBytes(500), "500 B");
  assert.strictEqual(formatBytes(1024), "1.0 KB");
  assert.strictEqual(formatBytes(10 * 1024 * 1024), "10 MB");
});
