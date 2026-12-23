const test = require("node:test");
const { parseCases, firstRank, metrics } = require('../app/static/recall-lab.js');

test('批量用例支持预期原文、空行和上限', () => {
  assert.deepStrictEqual(parseCases(' a | b|c\n\n问'), [{question:'a',expected:'b|c'}, {question:'问',expected:''}]);
  assert.throws(() => parseCases(' | text'));
  assert.throws(() => parseCases('x\n'.repeat(31)));
});
test('命中取首次排名，MRR 排除失败与无预期项', () => {
  assert.equal(firstRank([{text:'a'}, {text:'HTTP 422'}], 'http422'), 2);
  assert.equal(firstRank([], 'xyz'), 0);
  assert.equal(firstRank([], ''), null);
  assert.deepStrictEqual(metrics([{rank:2,ms:10},{rank:0,ms:10},{rank:null,ms:10},{error:'failed'}]),
    {count:2,matches:1,mrr:0.25,ms:10,errors:1});
});

test("召回测试传递选定的检索方式", () => {
  for (const mode of ["dense", "bm25", "hybrid"]) {
    assert.deepStrictEqual(buildSearchBody("认证", 3, mode), { question: "认证", top_k: 3, mode });
  }
});
const assert = require("node:assert");
const {
  SUPPORTED_SUFFIXES,
  normalizeFileName,
  EMBED_DIM,
  MODE_LABELS,
  MAX_CHUNK_SIZE,
  MAX_CHUNK_OVERLAP_PERCENT,
  DEFAULT_CHUNK_OVERLAP_PERCENT,
  isSupportedFile,
  isChunkMode,
  overlapFromPercent,
  validateChunkParams,
  buildSplitBody,
  buildEmbedBody,
  embedProgressPercent,
  readEmbedEvents,
  buildIngestBody,
  MAX_EMBED_CHUNKS,
  MAX_SEARCH_TOP_K,
  buildSearchBody,
  validateSearchInput,
  ITEM_PAGE_SIZE,
  buildItemsQuery,
  MAX_BASE_NAME_LEN,
  MAX_ITEMS_LIMIT,
  buildBasePath,
  buildRenamePath,
  buildItemPath,
  buildBasePagePath,
  clampStep,
  validateBaseName,
  baseLabel,
  baseDeleteConfirmText,
  clearConfirmText,
  formatBytes,
  readError,
} = require("../app/static/knowledge.js");

test("支持 pdf/docx/epub/txt/markdown，后缀大小写不敏感", () => {
  for (const suffix of SUPPORTED_SUFFIXES) {
    assert.strictEqual(isSupportedFile(`报告${suffix}`), true);
    assert.strictEqual(isSupportedFile(`报告${suffix.toUpperCase()}`), true);
  }
  assert.strictEqual(isSupportedFile("data.csv"), false);
  assert.strictEqual(isSupportedFile("noext"), false);
});

test("epub.zip 按 epub 处理并去掉多余的 .zip", () => {
  assert.strictEqual(normalizeFileName("book.epub.zip"), "book.epub");
  assert.strictEqual(normalizeFileName("book.EPUB.ZIP"), "book.EPUB");
  assert.strictEqual(normalizeFileName("book.epub"), "book.epub");
  assert.strictEqual(normalizeFileName("book.zip"), "book.zip");
  assert.strictEqual(normalizeFileName("book.pdf.zip"), "book.pdf.zip");
  assert.strictEqual(isSupportedFile("book.epub.zip"), true);
  assert.strictEqual(isSupportedFile("book.EPUB.ZIP"), true);
  assert.strictEqual(isSupportedFile("book.zip"), false);
  assert.strictEqual(isSupportedFile("book.pdf.zip"), false);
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

test("Chunk Overlap 默认是 Size 的 50%，上限 99%", () => {
  assert.strictEqual(DEFAULT_CHUNK_OVERLAP_PERCENT, 50);
  assert.strictEqual(MAX_CHUNK_OVERLAP_PERCENT, 99);
});

test("Overlap 百分比换算为字符数并向下取整", () => {
  assert.strictEqual(overlapFromPercent(800, 50), 400);
  assert.strictEqual(overlapFromPercent(801, 50), 400);
  assert.strictEqual(overlapFromPercent(800, 0), 0);
  assert.strictEqual(overlapFromPercent(1, 99), 0);
  assert.strictEqual(overlapFromPercent(800, 99), 792);
});

test("切分参数校验", () => {
  assert.strictEqual(validateChunkParams(800, 50), null);
  assert.strictEqual(validateChunkParams(1, 0), null);
  assert.strictEqual(validateChunkParams(1, 99), null);
  assert.match(validateChunkParams(0, 0), /Chunk Size/);
  assert.match(validateChunkParams(Number.NaN, 0), /Chunk Size/);
  assert.match(validateChunkParams(8001, 0), /8000/);
  assert.match(validateChunkParams(800, -1), /Chunk Overlap/);
  assert.match(validateChunkParams(800, 50.5), /整数/);
  assert.match(validateChunkParams(800, Number.NaN), /Chunk Overlap/);
  assert.match(validateChunkParams(800, 100), /Chunk Overlap/);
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

test("向量化请求体带来源与块", () => {
  const chunks = [{ index: 0, chars: 2, text: "ab" }];

  assert.deepStrictEqual(buildEmbedBody("note.txt", chunks), {
    source: "note.txt",
    chunks,
  });
});

test("向量化块数上限与后端一致", () => {
  assert.strictEqual(MAX_EMBED_CHUNKS, 2500);
});

test("向量化进度映射到 75–90 区间", () => {
  assert.strictEqual(embedProgressPercent(0, 10), 75);
  assert.strictEqual(embedProgressPercent(5, 10), 83);
  assert.strictEqual(embedProgressPercent(10, 10), 90);
  assert.strictEqual(embedProgressPercent(12, 10), 90);
  assert.strictEqual(embedProgressPercent(-1, 10), 75);
  assert.strictEqual(embedProgressPercent(1, 0), 75);
});

test("readEmbedEvents 跨分片解析进度并返回最终结果", async () => {
  const encoder = new TextEncoder();
  const lines = [
    JSON.stringify({ type: "progress", done: 1, total: 2 }),
    JSON.stringify({ type: "progress", done: 2, total: 2 }),
    JSON.stringify({
      type: "done",
      dim: 2,
      count: 2,
      chunks: [{ id: 0, vector: [1, 2], payload: { text: "a" } }],
    }),
  ];
  const raw = encoder.encode(`${lines.join("\n")}\n`);
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(raw.slice(0, 7));
      controller.enqueue(raw.slice(7, 25));
      controller.enqueue(raw.slice(25));
      controller.close();
    },
  });
  const progress = [];

  const result = await readEmbedEvents(body, (done, total) => {
    progress.push([done, total]);
  });

  assert.deepStrictEqual(progress, [
    [1, 2],
    [2, 2],
  ]);
  assert.deepStrictEqual(result, {
    dim: 2,
    count: 2,
    chunks: [{ id: 0, vector: [1, 2], payload: { text: "a" } }],
  });
});

test("readEmbedEvents 传播服务端错误事件", async () => {
  const encoder = new TextEncoder();
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(
        encoder.encode(`${JSON.stringify({ type: "error", detail: "模型未就绪" })}\n`)
      );
      controller.close();
    },
  });

  await assert.rejects(readEmbedEvents(body), /模型未就绪/);
});

test("readEmbedEvents 缺少结束事件时报中断", async () => {
  const encoder = new TextEncoder();
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(
        encoder.encode(`${JSON.stringify({ type: "progress", done: 1, total: 2 })}\n`)
      );
      controller.close();
    },
  });

  await assert.rejects(readEmbedEvents(body), /向量化连接中断/);
});

test("入库请求体带来源与向量点", () => {
  const points = [{ id: 0, vector: [0.5, 0.5], payload: { text: "ab" } }];

  assert.deepStrictEqual(buildIngestBody("note.txt", points), {
    source: "note.txt",
    points,
  });
});

test("检索请求体使用后端字段 top_k", () => {
  assert.deepStrictEqual(buildSearchBody("为什么选 FastAPI", 5), {
    question: "为什么选 FastAPI",
    top_k: 5,
  });
});

test("检索参数校验", () => {
  assert.strictEqual(validateSearchInput("问题", 1), null);
  assert.strictEqual(validateSearchInput("问题", 20), null);
  assert.match(validateSearchInput("", 5), /问题/);
  assert.match(validateSearchInput("   ", 5), /问题/);
  assert.match(validateSearchInput("问题", 0), /1/);
  assert.match(validateSearchInput("问题", 21), /20/);
  assert.match(validateSearchInput("问题", 1.5), /整数/);
  assert.match(validateSearchInput("问题", Number.NaN), /整数/);
});

test("检索 top_k 上限与后端一致", () => {
  assert.strictEqual(MAX_SEARCH_TOP_K, 20);
});

test("知识条目每页条数与后端默认一致", () => {
  assert.strictEqual(ITEM_PAGE_SIZE, 20);
});

test("查看全部条目每页上限与后端一致", () => {
  assert.strictEqual(MAX_ITEMS_LIMIT, 100);
  assert.strictEqual(buildItemsQuery(MAX_ITEMS_LIMIT, null), "?limit=100");
});

test("知识条目查询串带 limit 与可选 offset", () => {
  assert.strictEqual(buildItemsQuery(20, null), "?limit=20");
  assert.strictEqual(buildItemsQuery(20, ""), "?limit=20");
  assert.strictEqual(buildItemsQuery(20, "uuid-2"), "?limit=20&offset=uuid-2");
  assert.strictEqual(
    buildItemsQuery(20, "a b"),
    "?limit=20&offset=a+b"
  );
});

test("清空确认文案带总数", () => {
  assert.strictEqual(
    clearConfirmText(25),
    "确定清空知识库中全部 25 块？此操作不可撤销。"
  );
  assert.strictEqual(
    clearConfirmText(1),
    "确定清空知识库中全部 1 块？此操作不可撤销。"
  );
});

test("知识库名称上限与后端一致", () => {
  assert.strictEqual(MAX_BASE_NAME_LEN, 32);
});

test("知识库路径按段编码名称", () => {
  assert.strictEqual(
    buildBasePath("产品 库"),
    "/api/knowledge/bases/%E4%BA%A7%E5%93%81%20%E5%BA%93"
  );
  assert.strictEqual(
    buildRenamePath("产品 库"),
    "/api/knowledge/bases/%E4%BA%A7%E5%93%81%20%E5%BA%93/rename"
  );
  const uuid = "8f14e45f-ceea-467f-a62e-0b8f0e5f9a11";
  assert.strictEqual(
    buildItemPath("产品 库", uuid),
    `/api/knowledge/bases/%E4%BA%A7%E5%93%81%20%E5%BA%93/items/${uuid}`
  );
  assert.strictEqual(
    buildItemPath("a b", "x/y"),
    "/api/knowledge/bases/a%20b/items/x%2Fy"
  );
});

test("知识库详情页面路径按段编码名称", () => {
  assert.strictEqual(
    buildBasePagePath("产品 库"),
    "/knowledge/base/%E4%BA%A7%E5%93%81%20%E5%BA%93"
  );
  assert.strictEqual(buildBasePagePath("a.b"), "/knowledge/base/a.b");
});

test("步骤序号限制在有效范围内", () => {
  assert.strictEqual(clampStep(1, 4), 1);
  assert.strictEqual(clampStep(3, 4), 3);
  assert.strictEqual(clampStep(4, 4), 4);
  assert.strictEqual(clampStep(0, 4), 1);
  assert.strictEqual(clampStep(-2, 4), 1);
  assert.strictEqual(clampStep(9, 4), 4);
});

test("知识库名称校验", () => {
  assert.strictEqual(validateBaseName("产品文档"), null);
  assert.strictEqual(validateBaseName("  知识 库.v1  "), null);
  assert.match(validateBaseName("   "), /不能为空/);
  assert.match(validateBaseName("x".repeat(33)), /32/);
  assert.match(validateBaseName("a/b"), /不能包含 \//);
  assert.match(validateBaseName("a\u0000b"), /控制字符/);
  assert.match(validateBaseName("a\u007fb"), /控制字符/);
});

test("知识库选项与删除确认文案", () => {
  assert.strictEqual(baseLabel({ name: "产品库", count: 3 }), "产品库（3 块）");
  assert.strictEqual(
    baseDeleteConfirmText("产品库", 3),
    "确定删除知识库「产品库」？其中 3 块将一并删除，不可撤销。"
  );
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
