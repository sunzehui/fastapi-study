(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.ToolCalls = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  const LABELS = {
    ledger_list_entries: "查询账目",
    ledger_get_entry: "查看账目",
    ledger_create_entry: "记账",
    ledger_update_entry: "修改账目",
    ledger_delete_entry: "删除账目",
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
