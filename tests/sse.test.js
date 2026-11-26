const test = require("node:test");
const assert = require("node:assert");
const { createSseParser } = require("../app/static/sse.js");

function collect() {
  const events = [];
  const parser = createSseParser((data) => events.push(data));
  return { events, parser };
}

test("解析单个完整事件", () => {
  const { events, parser } = collect();
  parser.push('data: {"content":"你"}\n\n');
  assert.deepStrictEqual(events, ['{"content":"你"}']);
});

test("跨块拼接被切断的事件", () => {
  const { events, parser } = collect();
  parser.push('data: {"cont');
  parser.push('ent":"你好"}\n\n');
  assert.deepStrictEqual(events, ['{"content":"你好"}']);
});

test("一次推入多个事件", () => {
  const { events, parser } = collect();
  parser.push('data: {"content":"a"}\n\ndata: {"content":"b"}\n\n');
  assert.deepStrictEqual(events, ['{"content":"a"}', '{"content":"b"}']);
});

test("兼容 CRLF 分隔", () => {
  const { events, parser } = collect();
  parser.push('data: {"content":"a"}\r\n\r\n');
  assert.deepStrictEqual(events, ['{"content":"a"}']);
});

test("忽略注释和非 data 字段", () => {
  const { events, parser } = collect();
  parser.push(': keep-alive\n\nevent: message\ndata: hello\n\n');
  assert.deepStrictEqual(events, ["hello"]);
});

test("原样传递 DONE 标记", () => {
  const { events, parser } = collect();
  parser.push("data: [DONE]\n\n");
  assert.deepStrictEqual(events, ["[DONE]"]);
});

test("不完整的事件不触发回调", () => {
  const { events, parser } = collect();
  parser.push('data: {"content":"未完成"}');
  assert.deepStrictEqual(events, []);
});