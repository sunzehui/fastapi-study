(() => {
  'use strict';
  function parseCases(text) {
    const lines = text.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
    if (!lines.length || lines.length > 30) throw Error('请输入 1 至 30 条测试问题');
    return lines.map((line, i) => {
      const [q, ...rest] = line.split('|');
      if (!q.trim()) throw Error(`第 ${i + 1} 条缺少问题`);
      return { question: q.trim(), expected: rest.join('|').trim() };
    });
  }
  const norm = s => s.normalize('NFKC').toLowerCase().replace(/\s+/g, '');
  function firstRank(hits, expected) {
    if (!norm(expected)) return null;
    return hits.findIndex(h => norm(h.text).includes(norm(expected))) + 1;
  }
  function metrics(rows) {
    const valid = rows.filter(r => !r.error);
    const labeled = valid.filter(r => r.rank != null);
    const count = labeled.length;
    return {
      count, matches: labeled.filter(r => r.rank > 0).length,
      mrr: count ? labeled.reduce((s, r) => s + (r.rank ? 1 / r.rank : 0), 0) / count : null,
      ms: valid.length ? Math.round(valid.reduce((s, r) => s + r.ms, 0) / valid.length) : null,
      errors: rows.length - valid.length,
    };
  }
  if (typeof module !== 'undefined') {
    module.exports = { parseCases, firstRank, metrics };
    return;
  }
  const get = id => document.getElementById(id);
  const form = get('lab-form'), cases = get('lab-cases'), status = get('lab-status');
  const stop = get('lab-stop'), copy = get('lab-copy'), output = get('lab-results');
  const summary = get('lab-summary'), groups = [...form.querySelectorAll('.lab-group')];
  let base = get('knowledge-page').dataset.base, controller;
  const key = name => `recall-lab:v1:${name}`;
  const fields = group => [...group.querySelectorAll('select,input')];
  function config(group) {
    return Object.fromEntries(fields(group).map(el => [el.name, el.type === 'number' ? Number(el.value) : el.value]));
  }
  function sync() {
    for (const group of groups) {
      const hybrid = group.querySelector('select').value === 'hybrid';
      for (const input of fields(group).slice(2)) input.disabled = !hybrid;
    }
  }
  function save() {
    try {
      localStorage.setItem(key(base), JSON.stringify({ text: cases.value, plans: groups.map(config) }));
      get('lab-storage').textContent = '';
    } catch { get('lab-storage').textContent = '本地保存失败，本次仍可测试。'; }
  }
  try {
    const saved = JSON.parse(localStorage.getItem(key(base)));
    if (saved) {
      cases.value = saved.text;
      groups.forEach((group, i) => fields(group).forEach(el => { el.value = saved.plans[i][el.name]; }));
    }
  } catch { get('lab-storage').textContent = '无法读取本地用例。'; }
  sync();
  window.RecallLab = { changeBase(name) {
    controller?.abort();
    const old = key(base);
    base = name;
    if (name) save();
    try { if (old !== key(name)) localStorage.removeItem(old); } catch { /* storage unavailable */ }
  } };
  form.addEventListener('input', () => {
    sync(); save();
    if (output.childElementCount) status.textContent = '用例或参数已修改，下方仍为上次结果。';
  });
  copy.onclick = () => {
    const q = get('search-question').value.trim();
    if (!q) { status.textContent = '请先在上方检索框填写问题。'; return; }
    cases.value = [cases.value.trimEnd(), q].filter(Boolean).join('\n');
    cases.dispatchEvent(new Event('input', { bubbles: true }));
    cases.focus();
  };
  stop.onclick = () => controller?.abort();
  function add(parent, tag, text, cls = '') {
    const el = document.createElement(tag);
    el.className = cls;
    el.textContent = text;
    parent.append(el);
    return el;
  }
  function describe(p, i) {
    const extra = p.mode === 'hybrid' ? ` · 候选 ×${p.candidate_factor} · k=${p.rrf_k} · 权重 ${p.bm25_weight}` : '';
    return `${'AB'[i]} · ${p.mode} · Top ${p.top_k}${extra}`;
  }
  function report(plans, pairs) {
    summary.replaceChildren();
    plans.forEach((plan, i) => {
      const m = metrics(pairs.map(pair => pair[i]));
      const box = add(summary, 'div', '');
      add(box, 'strong', describe(plan, i));
      add(box, 'div', m.count ? `命中 ${m.matches}/${m.count}（${(100*m.matches/m.count).toFixed(1)}%） · MRR ${m.mrr.toFixed(3)}` : '暂无可评分用例');
      add(box, 'div', `平均请求 ${m.ms ?? '—'} ms · 失败 ${m.errors}`);
    });
  }
  const verdict = r => r.error ? '失败' : r.rank == null ? `${r.hits.length} 块` : r.rank ? `第 ${r.rank} 名命中` : '未命中';
  function render(test, pair, n) {
    const detail = add(output, 'details', '');
    detail.open = n === 1;
    add(detail, 'summary', `${n}. ${test.question}　A：${verdict(pair[0])}　B：${verdict(pair[1])}`);
    if (test.expected) add(detail, 'div', `预期原文：${test.expected}`, 'param-hint');
    const grid = add(detail, 'div', '', 'lab-grid');
    pair.forEach((r, i) => {
      const col = add(grid, 'div', '');
      add(col, 'strong', `${'AB'[i]} · ${r.error || `${r.hits.length} 块 · ${r.ms} ms`}`);
      if (r.error) return;
      r.hits.forEach((h, j) => {
        const item = add(col, 'details', '');
        const match = firstRank([h], test.expected) === 1;
        const label = h.rrf_score != null ? 'RRF' : h.bm25_rank ? 'BM25' : '相似度';
        add(item, 'summary', `#${j+1} ${match ? '命中 · ' : ''}${h.source || '未知来源'} · ${label} ${h.score.toFixed(4)} · ${h.text.slice(0, 55)}`, match ? 'lab-match' : '');
        add(item, 'div', `ID：${h.id}`, 'hit-debug');
        for (const route of ['dense','bm25']) {
          if (h[route+'_rank']) add(item, 'div', `${route} 第 ${h[route+'_rank']} 名 · ${h[route+'_score'].toFixed(4)}`, 'hit-debug');
        }
        add(item, 'p', h.text);
      });
    });
  }
  async function run(test, plan, signal) {
    const start = performance.now();
    try {
      const params = plan.mode === 'hybrid' ? plan : { mode: plan.mode, top_k: plan.top_k };
      const res = await fetch(`/api/knowledge/bases/${encodeURIComponent(base)}/search`, {
        method: 'POST', signal, headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: test.question, ...params }),
      });
      if (!res.ok) throw Error(`请求失败 HTTP ${res.status}`);
      const { hits } = await res.json();
      return { hits, ms: Math.round(performance.now() - start), rank: firstRank(hits, test.expected) };
    } catch (err) {
      if (signal.aborted) throw err;
      return { error: err.message || '请求失败' };
    }
  }
  form.onsubmit = async event => {
    event.preventDefault();
    if (controller) return;
    let tests;
    try { tests = parseCases(cases.value); } catch (e) { status.textContent = e.message; return; }
    const plans = groups.map(config), pairs = [];
    save();
    controller = new AbortController();
    const { signal } = controller;
    get('lab-inputs').disabled = copy.disabled = true;
    stop.hidden = false;
    output.replaceChildren(); summary.replaceChildren();
    try {
      for (const [i, test] of tests.entries()) {
        const pair = [];
        for (const j of (i % 2 ? [1, 0] : [0, 1])) {
          status.textContent = `第 ${i+1}/${tests.length} 题 · 正在运行方案 ${'AB'[j]}…`;
          pair[j] = await run(test, plans[j], signal);
          signal.throwIfAborted();
        }
        pairs.push(pair);
        report(plans, pairs); render(test, pair, pairs.length);
      }
      status.textContent = `已对比 ${pairs.length} 题。仅统计有预期且请求成功的题；忽略空白及大小写。MRR 为首次命中名次倒数的平均值，未命中计 0。`;
    } catch (e) {
      status.textContent = signal.aborted ? `已停止，完成 ${pairs.length} 题。` : e.message;
    } finally {
      controller = null;
      get('lab-inputs').disabled = copy.disabled = false;
      stop.hidden = true;
    }
  };
})();
