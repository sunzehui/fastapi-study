const test = require("node:test");
const assert = require("node:assert");
const marked = require("../app/static/vendor/marked.min.js");

function createSanitizer() {
  return {
    calls: [],
    hooks: {},
    next: null,
    addHook(name, fn) {
      this.hooks[name] = fn;
    },
    sanitize(html) {
      this.calls.push(html);
      return this.next ?? html;
    },
  };
}

const sanitizer = createSanitizer();
globalThis.marked = marked;
globalThis.DOMPurify = sanitizer;
const { render } = require("../app/static/markdown.js");

test("空输入返回空字符串", () => {
  assert.strictEqual(render(""), "");
  assert.strictEqual(render(null), "");
});

test("渲染粗体与链接", () => {
  const html = render("**加粗** 和 [链接](https://example.com)");
  assert.match(html, /<strong>加粗<\/strong>/);
  assert.match(html, /<a href="https:\/\/example\.com"/);
});

test("GFM 表格", () => {
  const html = render("| a | b |\n| --- | --- |\n| 1 | 2 |");
  assert.match(html, /<table>/);
  assert.match(html, /<td>1<\/td>/);
});

test("代码块带语言标记", () => {
  const html = render("```js\nconsole.log(1)\n```");
  assert.match(html, /<pre><code class="language-js">/);
});

test("单个换行渲染为 br", () => {
  assert.match(render("第一行\n第二行"), /第一行<br>第二行/);
});

test("解析后的 HTML 交给消毒函数，并使用其返回值", () => {
  sanitizer.next = "<!--safe-->";
  const html = render("**x**");
  sanitizer.next = null;
  assert.strictEqual(html, "<!--safe-->");
  assert.ok(sanitizer.calls.some((item) => item.includes("<strong>x</strong>")));
});

test("链接会补 target 与 rel", () => {
  render("[链接](https://example.com)");
  const hook = sanitizer.hooks.afterSanitizeAttributes;
  assert.strictEqual(typeof hook, "function");
  const link = { tagName: "A", attrs: {}, setAttribute(k, v) { this.attrs[k] = v; } };
  hook(link);
  assert.strictEqual(link.attrs.target, "_blank");
  assert.strictEqual(link.attrs.rel, "noopener noreferrer");
});

test("非链接节点不会被加属性", () => {
  render("x");
  const hook = sanitizer.hooks.afterSanitizeAttributes;
  const node = { tagName: "SPAN", setAttribute() { throw new Error("不应被调用"); } };
  assert.doesNotThrow(() => hook(node));
});

test("依赖缺失时回退为转义纯文本", () => {
  const saved = globalThis.marked;
  delete globalThis.marked;
  try {
    assert.strictEqual(render("<b>x</b>\ny"), "&lt;b&gt;x&lt;/b&gt;<br>y");
  } finally {
    globalThis.marked = saved;
  }
});
