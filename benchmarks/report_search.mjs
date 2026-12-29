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

const input = readFileSync(0, 'utf8');

function reports() {
  const { mode, payload } = JSON.parse(input);
  assert.equal(mode, 'reports');
  return payload;
}

test('report search follows refreshed readings and never requests data while typing', async t => {
  const payload = reports();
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

test('losing and regaining the scanner group keeps all 66 later reports mounted', async t => {
  const timers = controlTimers(t);
  const fixture = reports(), missing = reports();
  missing.ble = { state: 'no_scanner', scanners: 0, count: null };
  missing.receiver_paths.rows = missing.receiver_paths.rows.filter(row => row.kind !== 'ble_scanner')
    .map(row => row.kind === 'ble_cache' ? { ...row, state: 'no_scanner', at: null } : row);
  let current = fixture;
  const { root, requests } = mount(t, () => structuredClone(current), {}, false, 'sources');
  await tick();
  const body = root.getElementById('coverage-rows');
  const radios = root.getElementById('radio-rows');
  const cells = [...radios.querySelectorAll('td')];
  assert.equal(cells.length, 40);
  const rows = [...body.children];
  const later = rows.slice(rows.findIndex(row => row.dataset.pathKind === 'mesh_cache'));
  assert.equal(later.length, 66);
  const toggle = later.at(-1).querySelector('.signal-time-toggle');
  toggle.click();
  const times = later.at(-1).querySelector('.sensor-at');
  assert.ok(times);
  for (const snapshot of [missing, fixture]) {
    current = snapshot;
    await timers.advance(1);
    const offset = body.children.length - later.length;
    assert.equal(offset, current === missing ? 6 : 23);
    assert.equal(later.filter((row, i) => row.isConnected && body.children[offset + i] === row).length, 66);
    const refreshed = radios.querySelectorAll('td');
    assert.equal(refreshed.length, cells.length);
    assert.ok(cells.every((cell, i) => cell.isConnected && cell === refreshed[i]), 'Replaced a radio cell');
    assert.equal(root.activeElement, toggle);
    assert.ok(times.isConnected);
  }
  assert.equal(requests.length, 3);
});

test('mesh warning replacement keeps sibling reports and lets the reader reopen the current warning', async t => {
  const timers = controlTimers(t);
  const payload = reports();
  const rows = payload.receiver_paths.rows;
  const controller = n => rows.findIndex(row => row.family === 'zwave' && row.source === 'Controller ' + n);
  const first = controller(1), second = controller(2);
  assert.ok(first >= 0 && second > first);
  const offline = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zwave', state: 'unavailable' };
  rows[first] = { ...offline, source: 'Controller 1', server_connected: false };
  rows[second] = { ...offline, source: 'Controller 2', driver_not_ready: true, outage_revision: '0000000000000001' };
  const { root, requests } = mount(t, () => structuredClone(payload));
  const get = id => root.getElementById(id);
  await tick();
  const list = get('mesh-outages'), table = get('paths-table'), notice = get('mesh-change');
  const body = get('coverage-rows');
  assert.equal(body.childElementCount, 89);
  assert.equal(list.childElementCount, 2);
  const sibling = list.firstElementChild;
  list.lastElementChild.click();
  const refresh = [], reopen = [];
  const selectedLink = () => {
    const row = body.children[second];
    assert.equal(row.getAttribute('aria-current'), 'true');
    const links = table.querySelectorAll('tr:not([hidden]) .mesh-action:not([hidden])');
    assert.equal(links.length, 1);
    assert.ok(row.contains(links[0]));
    return links[0];
  };
  for (let i = 0; i < 21; i++) {
    selectedLink().focus();
    const previous = [...body.children];
    const retired = list.lastElementChild;
    rows[second].outage_revision = (i + 2).toString(16).padStart(16, '0');
    const start = performance.now();
    await timers.advance(1);
    refresh.push(performance.now() - start);
    assert.equal(root.activeElement, notice);
    assert.ok(!retired.isConnected);
    assert.equal(list.firstElementChild, sibling);
    assert.equal(table.querySelector('[aria-current]'), null);
    assert.equal(body.childElementCount, previous.length);
    assert.ok(previous.every((row, index) => index === second || body.children[index] === row));
    const action = performance.now();
    notice.click();
    reopen.push(performance.now() - action);
    assert.equal(root.activeElement, table);
    assert.ok(notice.hidden);
    selectedLink();
    assert.equal(requests.length, i + 2);
  }
  t.diagnostic(JSON.stringify({ replacements: refresh.length, requests: requests.length,
    refresh: distribution(refresh), reopen: distribution(reopen), peak_rss_kib: process.resourceUsage().maxRSS }));
});
