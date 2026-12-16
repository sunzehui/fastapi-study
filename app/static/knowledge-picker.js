(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(root);
  } else {
    root.KnowledgePicker = factory(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  const STORAGE_KEY = "fastapi-chat.knowledge-bases.v1";
  const MAX_SELECTED = 5;

  function defaultStorage() {
    try {
      return root.localStorage ?? null;
    } catch {
      return null;
    }
  }

  function normalizeNames(names) {
    const result = [];
    if (!Array.isArray(names)) return result;
    for (const raw of names) {
      if (typeof raw !== "string") continue;
      const name = raw.trim();
      if (!name || result.includes(name)) continue;
      result.push(name);
      if (result.length >= MAX_SELECTED) break;
    }
    return result;
  }

  function readStoredBases(storage = defaultStorage()) {
    if (!storage) return [];
    let raw;
    try {
      raw = storage.getItem(STORAGE_KEY);
    } catch {
      return [];
    }
    if (!raw) return [];
    try {
      return normalizeNames(JSON.parse(raw));
    } catch {
      return [];
    }
  }

  function writeStoredBases(names, storage = defaultStorage()) {
    const clean = normalizeNames(names);
    if (!storage) return clean;
    try {
      if (clean.length) storage.setItem(STORAGE_KEY, JSON.stringify(clean));
      else storage.removeItem(STORAGE_KEY);
    } catch {
      // 存储不可用时只保留在当前页面
    }
    return clean;
  }

  function toggleBase(selected, name) {
    const current = normalizeNames(selected);
    const clean = typeof name === "string" ? name.trim() : "";
    if (!clean) return current;
    if (current.includes(clean)) return current.filter((item) => item !== clean);
    if (current.length >= MAX_SELECTED) return current;
    return [...current, clean];
  }

  function reconcileSelection(selected, available) {
    const names = new Set(
      (Array.isArray(available) ? available : [])
        .map((item) => (item && typeof item.name === "string" ? item.name : null))
        .filter(Boolean)
    );
    return normalizeNames(selected).filter((name) => names.has(name));
  }

  function summarizeKnowledge(knowledge) {
    const bases = normalizeNames(knowledge?.bases);
    const hits = Array.isArray(knowledge?.hits) ? knowledge.hits : [];
    return {
      bases,
      hitCount: hits.length,
      title: bases.length ? `知识库：${bases.join("、")}` : "知识库",
      meta: hits.length ? `命中 ${hits.length} 条资料` : "未检索到相关资料",
    };
  }

  function formatScore(score) {
    const value = Number(score);
    return Number.isFinite(value) ? value.toFixed(3) : "—";
  }

  function createClient(http) {
    async function list() {
      const { data } = await http.get("/api/knowledge/bases");
      return Array.isArray(data?.bases) ? data.bases : [];
    }
    return { list };
  }

  return {
    STORAGE_KEY,
    MAX_SELECTED,
    normalizeNames,
    readStoredBases,
    writeStoredBases,
    toggleBase,
    reconcileSelection,
    summarizeKnowledge,
    formatScore,
    createClient,
  };
});
