const test = require("node:test");
const assert = require("node:assert");
const { createClient } = require("../app/static/ledger.js");

function fakeHttp(handlers = {}) {
  const calls = [];
  async function call(method, url) {
    calls.push({ method, url });
    const handler = handlers[`${method} ${url}`];
    if (!handler) throw new Error(`unexpected ${method} ${url}`);
    return { data: handler() };
  }
  return {
    calls,
    post: (url) => call("POST", url),
  };
}

test("confirm 请求确认接口", async () => {
  const applied = { status: "applied", summary: "进货「苹果」金额 15.00" };
  const http = fakeHttp({ "POST /api/ledger/pending/p1/confirm": () => applied });
  const client = createClient(http);

  assert.deepStrictEqual(await client.confirm("p1"), applied);
  assert.deepStrictEqual(http.calls, [
    { method: "POST", url: "/api/ledger/pending/p1/confirm" },
  ]);
});

test("cancel 请求取消接口", async () => {
  const cancelled = { status: "cancelled" };
  const http = fakeHttp({ "POST /api/ledger/pending/p1/cancel": () => cancelled });
  const client = createClient(http);

  assert.deepStrictEqual(await client.cancel("p1"), cancelled);
});

test("对 pending id 做 URL 编码", async () => {
  const http = fakeHttp({ "POST /api/ledger/pending/a%2Fb/confirm": () => ({ status: "applied" }) });
  const client = createClient(http);

  await client.confirm("a/b");
  assert.deepStrictEqual(http.calls[0].url, "/api/ledger/pending/a%2Fb/confirm");
});

test("接口报错时把错误抛给调用方", async () => {
  const http = {
    async post() {
      throw Object.assign(new Error("Request failed"), {
        response: { data: { detail: "该待确认记录已处理" } },
      });
    },
  };
  const client = createClient(http);

  await assert.rejects(() => client.confirm("p1"), /该待确认记录已处理/);
});
