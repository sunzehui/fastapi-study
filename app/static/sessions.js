(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(root);
  } else {
    root.ChatSessions = factory(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  const STORAGE_KEYS = {
    active: "fastapi-chat.active.v1",
  };

  function defaultStorage() {
    try {
      return root.localStorage ?? null;
    } catch {
      return null;
    }
  }

  function createClient(http, storage = defaultStorage()) {
    async function list(agent) {
      const query = agent ? `?agent=${encodeURIComponent(agent)}` : "";
      const { data } = await http.get(`/api/sessions${query}`);
      return data;
    }

    async function create(agent) {
      const body = agent ? { agent } : {};
      const { data } = await http.post("/api/sessions", body);
      return data;
    }

    async function get(id) {
      const { data } = await http.get(`/api/sessions/${encodeURIComponent(id)}`);
      return data;
    }

    async function remove(id) {
      await http.delete(`/api/sessions/${encodeURIComponent(id)}`);
    }

    function getActiveId() {
      if (!storage) return null;
      try {
        return storage.getItem(STORAGE_KEYS.active) || null;
      } catch {
        return null;
      }
    }

    function setActiveId(id) {
      if (!storage) return;
      try {
        if (id) storage.setItem(STORAGE_KEYS.active, id);
        else storage.removeItem(STORAGE_KEYS.active);
      } catch {
        // 存储不可用时忽略，不阻断对话
      }
    }

    return { list, create, get, remove, getActiveId, setActiveId };
  }

  return { createClient, STORAGE_KEYS };
});
