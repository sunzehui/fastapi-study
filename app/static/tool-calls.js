(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.ToolCalls = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  const LABELS = {
    pantry_list_items: "查询食材",
    pantry_get_item: "查看食材",
    pantry_create_item: "记录食材",
    pantry_update_item: "修改食材",
    pantry_delete_item: "删除食材",
  };

  function label(name) {
    return LABELS[name] || name || "未知工具";
  }

  function pretty(text) {
    if (typeof text !== "string" || text === "") return "";
    try {
      return JSON.stringify(JSON.parse(text), null, 2);
    } catch {
      return text;
    }
  }

  return { label, pretty };
});
