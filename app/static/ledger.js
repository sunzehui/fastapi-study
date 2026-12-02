(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(root);
  } else {
    root.LedgerActions = factory(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  function detailOf(error) {
    const detail = error?.response?.data?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((item) => item.msg ?? String(item)).join("；");
    return error?.message ?? String(error);
  }

  function createClient(http) {
    async function send(pendingId, verb) {
      const url = `/api/ledger/pending/${encodeURIComponent(pendingId)}/${verb}`;
      try {
        const { data } = await http.post(url);
        return data;
      } catch (error) {
        throw new Error(detailOf(error), { cause: error });
      }
    }

    return {
      confirm: (pendingId) => send(pendingId, "confirm"),
      cancel: (pendingId) => send(pendingId, "cancel"),
    };
  }

  return { createClient };
});
