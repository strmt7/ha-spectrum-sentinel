// Synthetic scoped snapshots from python -m benchmarks.sidebar_load --mode fixtures.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { mock } from 'node:test';
import { performance } from 'node:perf_hooks';
import { JSDOM } from 'jsdom';

const input = JSON.parse(readFileSync(0, 'utf8'));
assert.equal(input.mode, 'fixtures');
const dom = new JSDOM('<!doctype html>', { pretendToBeVisual: true });
for (const name of ['document', 'HTMLElement', 'customElements', 'URL', 'Blob']) {
  globalThis[name] = dom.window[name];
}
await import('../custom_components/spectrum_observatory/panel.js');
const tick = () => new Promise(resolve => setImmediate(resolve));
const pages = { summary: 'overview', power: 'spectrum', survey: 'surveys' };
const round = value => Number(value.toFixed(3));
function metrics(samples) {
  const values = samples.toSorted((a, b) => a - b);
  const percentile = fraction => {
    const index = (values.length + 1) * fraction - 1;
    const i = Math.floor(index);
    return round(values[i] + (values[i + 1] - values[i]) * (index - i));
  };
  return { p50_ms: percentile(.5), p95_ms: percentile(.95) };
}

async function measure({ payload, ...fixture }) {
  const start = performance.now();
  const panel = document.createElement('spectrum-observatory-panel');
  const root = panel.shadowRoot;
  root.getElementById('tab-' + pages[fixture.view]).click();
  let requests = 0, pending = 0, peak = 0;
  panel.hass = {
    user: { id: 'synthetic', is_admin: true }, connection: {},
    async callWS(request) {
      requests++;
      assert.equal(request.type, 'spectrum_observatory/snapshot');
      assert.equal(request.view, fixture.view);
      peak = Math.max(peak, ++pending);
      await Promise.resolve();
      pending--;
      return payload;
    },
  };
  document.body.append(panel);
  try {
    await tick();
    const mount_ms = round(performance.now() - start);
    const inventoryRows = new Map();
    if (fixture.case === 'inventory') {
      for (const id of ['physical-list', 'antenna-rows', 'role-rows', 'adapter-queue-rows', 'hardware-rows']) {
        const list = root.getElementById('wifi-' + id);
        assert.equal(list.childElementCount, id === 'hardware-rows' ? 11 : 6, list.id);
        inventoryRows.set(list, Array.from(list.children));
      }
      assert.equal(root.querySelectorAll('#wifi-hardware-rows .s1g').length, 1);
    }
    const refresh = root.getElementById('refresh');
    const render = [], lag = [];
    for (let i = 0; i < 40; i++) {
      const t = performance.now();
      refresh.click();
      await tick();
      const elapsed = performance.now() - t;
      render.push(elapsed);
      const idle = performance.now();
      await tick();
      lag.push(performance.now() - idle);
      assert.equal(refresh.disabled, false);
      assert.equal(refresh.hasAttribute('aria-disabled'), false);
      assert.equal(pending, 0);
      for (const [list, rows] of inventoryRows) {
        assert.equal(list.childElementCount, rows.length, list.id);
        assert.ok(list.isConnected && rows.every((row, i) => row === list.children[i]),
          'Unchanged inventory replaced rows in ' + list.id);
      }
    }
    assert.equal(requests, 41);
    assert.equal(peak, 1);
    assert.ok(root.getElementById('as-of').textContent.startsWith('Updated'));
    assert.equal(root.getElementById('rf-body').hidden, !payload.power);
    assert.equal(root.getElementById('sweep-body').hidden, !payload.sweep);
    if (payload.power) assert.ok(root.querySelector('#waterfall path.heat'));
    if (payload.sweep) assert.ok(root.querySelector('#sweep-chart .sweep-trace'));
    if (fixture.history_rows) assert.ok(root.querySelector('#ble-signal .ble-typical'));
    return { ...fixture, mount_ms, refresh_to_tick: metrics(render), idle_tick: metrics(lag),
      requests, peak_pending: peak, rss_bytes: process.memoryUsage().rss };
  } finally {
    panel.remove();
  }
}

async function stalled() {
  const panel = document.createElement('spectrum-observatory-panel');
  const pending = [];
  panel.hass = {
    user: { id: 'synthetic', is_admin: true }, connection: {},
    callWS: () => new Promise(resolve => pending.push(resolve)),
  };
  document.body.append(panel);
  const refresh = panel.shadowRoot.getElementById('refresh');
  try {
    for (let i = 0; i < 60; i++) {
      mock.timers.tick(4000);
      refresh.click();
      await tick();
      assert.ok(pending.length <= 2);
    }
    assert.equal(pending.length, 2);
    panel.remove();
    for (const resolve of pending) resolve(input.cases[0].payload);
    await tick();
    mock.timers.tick(16000);
    assert.equal(pending.length, 2);
    assert.equal(panel.shadowRoot.getElementById('as-of').textContent, '');
    return { simulated_seconds: 240, peak_pending: pending.length, issued: pending.length };
  } finally {
    panel.remove();
  }
}

mock.timers.enable({ apis: ['setInterval', 'setTimeout'] });
const cases = [];
try {
  const scenarios = ['empty', 'passive', 'power', 'multiple', 'survey', 'combined', 'inventory'];
  const expected = scenarios.flatMap(name => Object.keys(pages).map(view => name + '/' + view));
  assert.deepEqual(input.cases.map(row => row.case + '/' + row.view).sort(), expected.sort());
  for (const row of input.cases) cases.push(await measure(row));
  console.log(JSON.stringify({ cases, stalled: await stalled(), peak_rss_kib: process.resourceUsage().maxRSS }));
} finally {
  mock.timers.reset();
  dom.window.close();
}
