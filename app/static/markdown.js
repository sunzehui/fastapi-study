(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(root);
  } else {
    root.Markdown = factory(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  const ESCAPE = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  let linkHookReady = false;

  function escapeText(text) {
    return text.replace(/[&<>"']/g, (ch) => ESCAPE[ch]).replace(/\n/g, "<br>");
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
    return purify.sanitize(marked.parse(source, { gfm: true, breaks: true }));
  }

  return { render };
});
