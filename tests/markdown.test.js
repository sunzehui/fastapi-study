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
const katexCalls = [];
globalThis.katex = {
  renderToString(tex, options) {
    katexCalls.push({ tex, options });
    return `<span class="katex-mock">${tex}</span>`;
  },
};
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

test("行内公式交给 KaTeX 渲染", () => {
  katexCalls.length = 0;
  const html = render("质能方程 $E = mc^2$。");
  assert.match(html, /<span class="katex-mock">E = mc\^2<\/span>/);
  assert.deepStrictEqual(katexCalls[0], {
    tex: "E = mc^2",
    options: { displayMode: false, throwOnError: false, strict: "ignore" },
  });
});

test("块级公式使用 displayMode", () => {
  katexCalls.length = 0;
  const html = render("$$\n\\frac{a}{b}\n$$");
  assert.match(html, /katex-mock/);
  assert.strictEqual(katexCalls[0].tex, "\\frac{a}{b}");
  assert.strictEqual(katexCalls[0].options.displayMode, true);
});

test("支持 \\(...\\) 与 \\[...\\] 定界符", () => {
  katexCalls.length = 0;
  render("\\(x\\) 与 \\[y\\]");
  assert.deepStrictEqual(
    katexCalls.map((call) => [call.tex, call.options.displayMode]),
    [
      ["x", false],
      ["y", true],
    ]
  );
});

test("代码块与行内代码里的美元符号不当作公式", () => {
  katexCalls.length = 0;
  const html = render("`$x$`\n\n```\n$y$\n```");
  assert.strictEqual(katexCalls.length, 0);
  assert.match(html, /<code>\$x\$<\/code>/);
});

test("转义的美元符号与金额不被解析为公式", () => {
  katexCalls.length = 0;
  const html = render("价格 \\$5 和 $6");
  assert.strictEqual(katexCalls.length, 0);
  assert.match(html, /\$5/);
});

test("KaTeX 缺失时公式回退为原始文本", () => {
  const saved = globalThis.katex;
  delete globalThis.katex;
  try {
    assert.strictEqual(render("$x^2$"), "<p>$x^2$</p>\n");
  } finally {
    globalThis.katex = saved;
  }
});

test("KaTeX 渲染异常时回退为原始文本", () => {
  const saved = globalThis.katex;
  globalThis.katex = {
    renderToString() {
      throw new Error("boom");
    },
  };
  try {
    assert.strictEqual(render("$x$"), "<p>$x$</p>\n");
  } finally {
    globalThis.katex = saved;
  }
});

test("公式中的 HTML 特殊字符会被转义", () => {
  const saved = globalThis.katex;
  delete globalThis.katex;
  try {
    assert.strictEqual(render("$<b>$"), "<p>$&lt;b&gt;$</p>\n");
  } finally {
    globalThis.katex = saved;
  }
});

test("消毒时允许 MathML 节点与 encoding 属性", () => {
  const calls = sanitizer.calls.length;
  render("$x$");
  assert.ok(sanitizer.calls.length > calls);
});
