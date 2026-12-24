(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(root);
  } else {
    root.Markdown = factory(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  const ESCAPE = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  let linkHookReady = false;
  let mathReady = false;
  const SANITIZE_OPTIONS = {
    ADD_TAGS: ["semantics", "annotation", "annotation-xml"],
    ADD_ATTR: ["encoding"],
  };

  function escapeHtml(text) {
    return text.replace(/[&<>"']/g, (ch) => ESCAPE[ch]);
  }

  function escapeText(text) {
    return escapeHtml(text).replace(/\n/g, "<br>");
  }

  function renderMath(token, displayMode) {
    const katex = root.katex;
    if (!katex) return escapeHtml(token.raw);
    try {
      return katex.renderToString(token.text, {
        displayMode,
        throwOnError: false,
        strict: "ignore",
      });
    } catch {
      return escapeHtml(token.raw);
    }
  }

  function ensureMathExtension(marked) {
    if (mathReady) return;
    mathReady = true;
    marked.use({
      extensions: [
        {
          name: "mathBlock",
          level: "block",
          start(src) {
            const index = src.search(/\$\$|\\\[/);
            return index < 0 ? undefined : index;
          },
          tokenizer(src) {
            const match = /^(?:\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\])/.exec(src);
            if (!match) return undefined;
            return { type: "mathBlock", raw: match[0], text: (match[1] ?? match[2]).trim() };
          },
          renderer(token) {
            return renderMath(token, true);
          },
        },
        {
          name: "mathInline",
          level: "inline",
          start(src) {
            const index = src.search(/\$|\\\(|\\\[/);
            return index < 0 ? undefined : index;
          },
          tokenizer(src) {
            const match =
              /^(?:\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\$([^\s$](?:[^$\n]*?[^\s$])?)\$|\\\(([\s\S]+?)\\\))/.exec(
                src
              );
            if (!match) return undefined;
            const display = match[1] !== undefined || match[2] !== undefined;
            return {
              type: "mathInline",
              raw: match[0],
              text: (match[1] ?? match[2] ?? match[3] ?? match[4]).trim(),
              display,
            };
          },
          renderer(token) {
            return renderMath(token, token.display);
          },
        },
      ],
    });
  }

  function ensureLinkHook(purify) {
    if (linkHookReady) return;
    linkHookReady = true;
    purify.addHook("afterSanitizeAttributes", (node) => {
      if (node.tagName === "A") {
        node.setAttribute("target", "_blank");
        node.setAttribute("rel", "noopener noreferrer");
      }
    });
  }

  function render(text) {
    const source = typeof text === "string" ? text : "";
    if (!source) return "";
    const marked = root.marked;
    const purify = root.DOMPurify;
    if (!marked || !purify) return escapeText(source);
    ensureLinkHook(purify);
    ensureMathExtension(marked);
    return purify.sanitize(
      marked.parse(source, { gfm: true, breaks: true }),
      SANITIZE_OPTIONS
    );
  }

  return { render };
});
