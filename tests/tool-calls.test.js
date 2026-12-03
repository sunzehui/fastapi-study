const test = require("node:test");
const assert = require("node:assert");
const { label, pretty } = require("../app/static/tool-calls.js");

test("已知工具映射为中文名", () => {
  assert.strictEqual(label("ledger_list_entries"), "查询账目");
  assert.strictEqual(label("ledger_create_entry"), "记账");
});

test("未知工具回退到原始名称", () => {
  assert.strictEqual(label("custom_tool"), "custom_tool");
});

test("缺少工具名时显示未知工具", () => {
  assert.strictEqual(label(""), "未知工具");
  assert.strictEqual(label(undefined), "未知工具");
});

test("JSON 字符串被格式化缩进", () => {
  assert.strictEqual(pretty('{"a":1}'), '{\n  "a": 1\n}');
});

test("非 JSON 原文返回", () => {
  assert.strictEqual(pretty("not json"), "not json");
});

test("空值返回空字符串", () => {
  assert.strictEqual(pretty(""), "");
  assert.strictEqual(pretty(undefined), "");
});
