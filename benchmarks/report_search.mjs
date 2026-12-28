// Feed the JSON from python -m benchmarks.sidebar_load --mode reports on stdin.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { performance } from 'node:perf_hooks';
import { test } from 'node:test';
import { controlTimers, dom, mount, tick } from '../tests/panel/harness.mjs';

function distribution(values) {
  const sorted = values.toSorted((a, b) => a - b);
  const at = p => Number(sorted[Math.ceil(p * sorted.length) - 1].toFixed(3));
  return { samples: values.length, p50_ms: at(.5), p95_ms: at(.95) };
}

test('report search follows refreshed readings and never requests data while typing', async t => {
  const { mode, payload } = JSON.parse(readFileSync(0, 'utf8'));
  assert.equal(mode, 'reports');
  const timers = controlTimers(t);
  const { root, requests } = mount(t, () => payload, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const rows = get('coverage-rows');
  const input = get('path-filter');
  const scanner = payload.receiver_paths.rows.find(row => row.source === 'BLE scanner 1');
  const scannerIndex = payload.receiver_paths.rows.indexOf(scanner);
  const first = [], edits = [], refresh = [], heap = [];
  assert.equal(rows.childElementCount, 89);
  assert.equal(rows.querySelectorAll('.channel-signal').length, 4);
  assert.equal(rows.querySelectorAll('[data-review-scanner]').length, 16);
  assert.equal(rows.children[scannerIndex].dataset.scannerAlias, scanner.source);
  assert.equal(requests.length, 1);
  input.focus();
  const check = (text, count) => {
    assert.equal(root.activeElement, input);
    assert.equal(input.value, text);
    assert.equal(rows.querySelectorAll('tr:not([hidden])').length, count, text);
    assert.equal(get('paths-table').hidden, !count);
  };
  const type = (text, count, samples) => {
    input.value = text;
    const event = new dom.window.Event('input');
    const start = performance.now();
    input.dispatchEvent(event);
    samples.push(performance.now() - start);
    if (count !== null) check(text, count);
  };
  // The repeated edits include both matching and nonmatching prefixes.
  // Refresh while the last query is active, then clear before the next cycle.
  for (let i = 0; i < 21; i++) {
    type('l', null, first);
    type('lo', null, edits);
    for (const prefix of ['lof', 'loft', 'loft-']) type(prefix, 40, edits);
    type('loft-1', 5, edits);
    type('loft-10', 0, edits);
    type('usb', 8, edits);
    type('channel 6 < -70 dBm', 4, edits);
    assert.match(get('paths-note').textContent, /channel and its signal/);
    type('scanner 1', 1, edits);
    assert.doesNotMatch(get('paths-note').textContent, /channel and its signal/);
    type('scanner 1 remote < -80 dBm', i % 2, edits);
    assert.equal(requests.length, i + 1);
    scanner.selected_dbm = i % 2 ? -61 : -92;
    const previous = [...rows.children];
    const start = performance.now();
    await timers.advance(1);
    refresh.push(performance.now() - start);
    assert.equal(rows.childElementCount, previous.length);
    assert.ok(!previous[scannerIndex].isConnected);
    assert.ok(previous.every((row, index) => index === scannerIndex ||
      (row.isConnected && rows.children[index] === row)), 'Replaced an unchanged report');
    check('scanner 1 remote < -80 dBm', 1 - i % 2);
    assert.equal(requests.length, i + 2);
    type('', 89, edits);
    // Run this probe separately. Forced collection perturbs timing and peak RSS.
    if (globalThis.gc && (i + 1) % 7 === 0) {
      input.value = 'loft';
      input.dispatchEvent(new dom.window.Event('input'));
      check('loft', 40);
      await tick();
      globalThis.gc();
      heap.push(process.memoryUsage().heapUsed);
      input.value = '';
      input.dispatchEvent(new dom.window.Event('input'));
    }
  }
  if (heap.length) {
    assert.equal(heap.length, 3);
    t.diagnostic(JSON.stringify({ retained_heap_bytes: heap, requests: requests.length }));
    return;
  }
  t.diagnostic(JSON.stringify({ rows: rows.childElementCount, retained_per_poll: rows.childElementCount - 1,
    requests: requests.length,
    first_text: distribution(first), edits: distribution(edits), refresh: distribution(refresh),
    peak_rss_kib: process.resourceUsage().maxRSS }));
});
