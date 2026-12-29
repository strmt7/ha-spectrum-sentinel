import assert from 'node:assert/strict';
import { test } from 'node:test';
import { adminViewer, empty, pathView, powerPath } from './fixtures.mjs';
import { controlTimers, dom, mount, tick } from './harness.mjs';

const scanner = () => ({
  kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'reported', source: 'BLE scanner 1',
  at: empty.at, check_age_s: 0, selected_age_s: 1, selected_dbm: -69, scanner_type: 'usb',
  selected_count: 2, selected_signal_count: 2, connectable: true, connection_slots: 3, free_slots: 1,
});
const sensor = () => ({
  kind: 'ha_signal', scope: 'ha_entity', state: 'reported', basis: 'ha_report', source: 'HA signal 1',
  signal_dbm: -57, at: empty.at - 1, previous_report: { at: empty.at - 11, signal_dbm: -65 },
});
const radio = () => ({
  kind: 'radio_metrics', scope: 'relay', state: 'reported', basis: 'sample',
  source: 'garden', medium: 'sub-ghz', at: empty.at - 2,
});
const sample = () => ({
  id: 'garden', medium: 'sub-ghz', state: 'fresh', measured_at: empty.at - 2, metrics: { rssi_dbm: -84 },
});

async function setup(t, ...rows) {
  const timers = controlTimers(t);
  const data = { ...empty, receiver_paths: pathView(...rows), radio_sources: [sample()],
    ble: { state: 'fresh', scanners: 1, count: 2, signal_count: 2 } };
  // Polls normally return fresh objects. Do not rely on object identity.
  const panel = mount(t, () => structuredClone(data), {}, false, 'sources');
  await tick();
  const get = id => panel.root.getElementById(id);
  const poll = () => timers.advance(1);
  return { ...panel, data, poll, get, body: get('coverage-rows') };
}

test('radio refresh updates only changed values, clears old measurements and retains headers', async t => {
  const timers = controlTimers(t);
  const source = { ...sample(), center_hz: 868100001, bandwidth_hz: 125000,
    window_s: 2.25, metrics: { rssi_dbm: -84, snr_db: 1.5, loss_pct: 0 } };
  const data = { ...empty, radio_sources: [source] };
  const { root, setViewer } = mount(t, () => structuredClone(data));
  await tick();
  const row = root.querySelector('#radio-rows tr');
  const item = root.querySelector('#radio-preview li');
  const cells = [...row.cells];
  const changes = [];
  const observer = new dom.window.MutationObserver(records => changes.push(...records));
  t.after(() => observer.disconnect());
  for (const node of [row, item]) observer.observe(node, { subtree: true, childList: true, characterData: true, attributes: true });
  await timers.advance(1);
  assert.equal(changes.length, 0, 'unchanged radio caused DOM writes');
  data.at += 4;
  await timers.advance(1);
  assert.ok(changes.length && changes.every(({ target }) =>
    cells[4].contains(target) || item.querySelector('small').contains(target)));
  assert.match(cells[4].textContent, /6 s ago/);
  assert.match(item.textContent, /6 s ago/);
  changes.length = 0;
  source.metrics.rssi_dbm = -73;
  await timers.advance(1);
  assert.ok(changes.length && changes.every(({ target }) =>
    cells[3].contains(target) || item.lastElementChild.contains(target)));
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  for (const node of [row, item]) assert.match(node.textContent, /RSSI -73 dBm.*SNR 1,5 dB.*Loss 0%/);
  source.metrics = { lqi: 0 };
  delete source.window_s;
  delete source.bandwidth_hz;
  await timers.advance(1);
  for (const node of [row, item]) {
    assert.match(node.textContent, /LQI 0/);
    assert.doesNotMatch(node.textContent, /RSSI|SNR|Loss|wide|window/);
  }
  source.state = 'stale';
  await timers.advance(1);
  assert.ok(!item.isConnected && row.isConnected);
  assert.equal(cells[2].textContent, '—');
  assert.equal(cells[3].textContent, '—');
  assert.match(cells[4].textContent, /Stale/);
  source.state = 'fresh';
  source.metrics = { noise_dbm: -96, lqi: 11 };
  await timers.advance(1);
  assert.match(cells[3].textContent, /Noise -96 dBm.*LQI 11/);
  assert.doesNotMatch(row.textContent, /Stale|—|RSSI/);
  assert.ok(cells.every((cell, index) => cell === row.cells[index] &&
    root.getElementById(cell.headers).textContent === cell.dataset.label));
});

test('radio preview separates channel and time labels as reports change', async t => {
  const timers = controlTimers(t);
  const source = { ...sample(), center_hz: 868100001, bandwidth_hz: 125000, window_s: 2.25 };
  const { root, setViewer } = mount(t, () => ({ ...empty, radio_sources: [{ ...source }] }));
  await tick();
  const facts = root.querySelector('#radio-preview small');
  const labels = () => [...facts.children].map(node => node.textContent);
  const format = number_format => setViewer(adminViewer, true, { locale: { number_format } });
  format('comma_decimal');
  assert.deepEqual(labels(), ['868.100001 MHz', '125 kHz wide', '2 s ago', '2.25 s window']);
  const channel = facts.firstElementChild;
  source.measured_at -= 3;
  await timers.advance(1);
  assert.equal(facts.firstElementChild, channel);
  assert.equal(labels()[2], '5 s ago');
  format('decimal_comma');
  assert.deepEqual(labels(), ['868,100001 MHz', '125 kHz wide', '5 s ago', '2,25 s window']);
  delete source.center_hz;
  delete source.bandwidth_hz;
  delete source.window_s;
  await timers.advance(1);
  assert.deepEqual(labels(), ['5 s ago']);
  assert.doesNotMatch(facts.textContent, /MHz|wide|window|·/);
});

test('moving a radio never disconnects the focused shortcut or table row', async t => {
  const timers = controlTimers(t);
  const data = { ...empty, radio_sources: ['a','b','c','d'].map(id => ({ ...sample(), id })) };
  const { root } = mount(t, () => structuredClone(data));
  await tick();
  root.getElementById('radio-toggle').click();
  const preview = root.getElementById('radio-preview');
  const body = root.getElementById('radio-rows');
  const button = preview.lastElementChild.querySelector('button');
  const row = body.lastElementChild;
  for (const list of [preview, body]) Object.defineProperty(list, 'moveBefore', { value: undefined });
  for (const [list, focused] of [[preview, button], [body, row]]) {
    if (list === body) button.click();
    else button.focus();
    await tick();
    assert.equal(root.activeElement, focused);
    const removed = [];
    const observer = new dom.window.MutationObserver(records => {
      for (const change of records) removed.push(...change.removedNodes);
    });
    observer.observe(list, { childList: true });
    data.radio_sources.reverse();
    await timers.advance(1);
    observer.disconnect();
    assert.equal(root.activeElement, focused);
    assert.ok(!removed.some(item => item.contains(focused)), list.id);
    assert.deepEqual([...list.children].map(node => node.dataset.key),
      data.radio_sources.map(source => source.id + '/' + source.medium));
  }
});

test('report refresh updates ages without disconnecting unchanged controls or losing expanded times', async t => {
  const ble = scanner();
  const { root, data, body, poll, requests } = await setup(t, powerPath('Loft', 1), ble, sensor(), radio());
  const before = [...body.children];
  const toggle = body.querySelector('.signal-time-toggle');
  toggle.click();
  const stamp = body.querySelector('.sensor-at');
  assert.equal(root.activeElement, toggle);
  let blurs = 0;
  toggle.addEventListener('blur', () => blurs++);
  data.at += 4;
  ble.check_age_s += 4;
  ble.selected_age_s += 4;
  await poll();
  assert.equal([...body.children].filter((row, i) => row === before[i]).length, 4);
  assert.equal(root.activeElement, toggle);
  assert.equal(blurs, 0);
  assert.equal(before[1].querySelector('.report-age dd').textContent, '5 s ago');
  assert.equal(body.querySelector('.sensor-at'), stamp);
  assert.equal(body.querySelectorAll('.sensor-at').length, 1);
  assert.equal(stamp.querySelectorAll('time').length, 2);
  assert.match(toggle.getAttribute('aria-label'), /5 s ago/);
  assert.match(before[2].querySelector('.signal-prior-age').textContent, /15 s ago/);
  assert.deepEqual(before.map(row => row.cells[3].querySelector('.signal-current-age')?.textContent ??
    row.cells[3].textContent), ['Measured 5 s ago', 'Checked 4 s ago', '5 s ago', 'Measured 6 s ago']);
  const link = before[3].querySelector('button');
  link.focus();
  ble.free_slots = 0;
  await poll();
  assert.ok(!before[1].isConnected && link.isConnected);
  assert.equal(root.activeElement, link);
  assert.match(body.children[1].textContent, /0 of 3/);
  assert.equal(requests.length, 3);
});

test('a changing scanner list keeps shifted report controls connected and retires removed rows', async t => {
  const ble = scanner();
  const { root, body, data, poll } = await setup(t, ble, radio(), sensor());
  const [original, external, reading] = body.children;
  const toggle = reading.querySelector('.signal-time-toggle');
  toggle.click();
  const times = reading.querySelector('.sensor-at');
  let blurs = 0;
  toggle.addEventListener('blur', () => blurs++);
  // Exercise an embedded browser that only has insertBefore.
  Object.defineProperty(body, 'moveBefore', { value: undefined });
  const rows = data.receiver_paths.rows;
  rows.shift();
  await poll();
  assert.ok(!original.isConnected && external.isConnected && reading.isConnected);
  assert.equal(body.firstElementChild, external);
  rows.reverse();
  await poll();
  assert.equal(body.firstElementChild, reading);
  rows.unshift(ble);
  data.ble.scanner_revision = 'bbbbbbbbbbbbbbbb';
  await poll();
  assert.ok(!original.isConnected && external.isConnected);
  assert.equal(body.children[1], reading);
  assert.equal(times, reading.querySelector('.sensor-at'));
  assert.equal(root.activeElement, toggle);
  assert.equal(blurs, 0);
  const replacement = body.firstElementChild;
  rows.reverse();
  data.ble.scanner_revision = 'cccccccccccccccc';
  await poll();
  assert.ok(!replacement.isConnected && reading.isConnected);
  assert.equal(body.lastElementChild.dataset.scannerAlias, 'BLE scanner 1');
});

test('unchanged receiver reports leave the search controls and announcements untouched', async t => {
  const { get, root, poll, data } = await setup(t, scanner(), sensor());
  const input = get('path-filter');
  const changes = [];
  const observer = new dom.window.MutationObserver(records => changes.push(...records));
  t.after(() => observer.disconnect());
  for (const id of ['path-tools', 'scanner-search-notice', 'paths-note']) {
    observer.observe(get(id), { subtree: true, childList: true, characterData: true, attributes: true });
  }
  for (const text of ['', 'scanner 1', 'channel 6 channel 7']) {
    input.focus();
    input.value = text;
    input.dispatchEvent(new dom.window.Event('input'));
    get('path-tips-toggle').click();
    await tick();
    changes.length = 0;
    await poll();
    assert.equal(root.activeElement, input);
    assert.deepEqual(changes.map(r => [r.target.id || r.target.localName, r.attributeName]), []);
  }
  assert.equal(input.getAttribute('aria-invalid'), 'true');
  get('path-clear').click();
  assert.equal(input.hasAttribute('aria-invalid'), false);
  await tick();
  changes.length = 0;
  data.receiver_paths.rows.shift();
  await poll();
  assert.ok(changes.some(({ target }) => target === get('path-count')));
  assert.equal(get('path-count').textContent, '1 report');
  assert.ok(get('scanner-review-open').hidden);
});

test('a live signal filter follows a shifted sensor and returns focus when its reading stops matching', async t => {
  const reading = sensor();
  const { root, data, body, get, poll, requests } = await setup(t, scanner(), radio(), reading);
  const input = get('path-filter');
  const group = get('path-groups').querySelector('[value="Sensors"]');
  group.click();
  input.value = '≥ -60 dBm';
  input.dispatchEvent(new dom.window.Event('input'));
  const selected = body.lastElementChild;
  const toggle = selected.querySelector('.signal-time-toggle');
  toggle.click();
  const times = selected.querySelector('.sensor-at');
  assert.ok(times && !selected.hidden);
  assert.equal(root.activeElement, toggle);
  data.receiver_paths.rows.shift();
  data.receiver_paths.rows.reverse();
  await poll();
  assert.equal(body.firstElementChild, selected);
  assert.equal(root.activeElement, toggle);
  assert.equal(selected.querySelector('.sensor-at'), times);
  assert.equal(get('path-count').textContent, '1 of 2 reports');
  reading.signal_dbm = -78;
  await poll();
  assert.ok(!selected.isConnected && !times.isConnected);
  assert.equal(root.activeElement, input);
  assert.equal(group.getAttribute('aria-label'), 'Sensors, 0 reports');
  assert.ok(get('paths-table').hidden);
  reading.signal_dbm = -59;
  await poll();
  assert.equal(root.activeElement, input);
  assert.equal(input.value, '≥ -60 dBm');
  assert.ok(group.checked && !body.firstElementChild.hidden);
  assert.match(body.firstElementChild.textContent, /-59/);
  assert.equal(body.querySelector('.sensor-at'), null);
  assert.equal(body.querySelector('.signal-time-toggle').getAttribute('aria-expanded'), 'false');
  assert.equal(requests.length, 4);
});

test('a shifted settings link stays in its guide until its sensor goes away', async t => {
  const missing = { kind: 'ha_signal', scope: 'ha_entity', selected: true, source: 'HA signal 1',
    state: 'waiting', at: null, basis: null, waiting_reason: 'missing' };
  const { root, data, poll, get } = await setup(t, scanner(), missing, radio());
  const link = get('sensor-list-link'), guide = link.parentElement;
  const row = link.closest('tr');
  link.focus();
  let blurs = 0;
  link.addEventListener('blur', () => blurs++);
  data.receiver_paths.rows.shift();
  await poll();
  assert.equal(row.sectionRowIndex, 0);
  assert.equal(link.parentElement, guide);
  assert.equal(root.activeElement, link);
  assert.equal(blurs, 0);
  data.receiver_paths.rows.shift();
  await poll();
  assert.equal(link.parentElement, get('sensor-actions'));
  assert.ok(link.hidden && !row.isConnected);
  assert.equal(root.activeElement, get('paths-table'));
});

test('an ambiguous report cannot inherit a shifted row or give it back after a removal', async t => {
  const { body, data, poll } = await setup(t, radio(), sensor());
  const [original, reading] = body.children;
  data.receiver_paths.rows.unshift(scanner(), radio());
  await poll();
  assert.ok(!original.isConnected && reading.isConnected);
  const duplicates = [...body.querySelectorAll('tr[data-path-kind="radio_metrics"]')];
  assert.equal(duplicates.length, 2);
  data.receiver_paths.rows.splice(0, 2);
  await poll();
  assert.ok(duplicates.every(row => !row.isConnected));
  assert.equal(body.lastElementChild, reading);
});

test('receiver ages stay grouped without moving focus when a check time is lost and restored', async t => {
  const mesh = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter', source: 'Matter server 1',
    state: 'unavailable', node_list_unavailable: true, at: empty.at, check_age_s: 4, basis: 'cache_check' };
  const { root, body, poll } = await setup(t, mesh, scanner(), radio());
  const [matter, ble, relay] = body.children;
  const link = matter.querySelector('.mesh-action');
  const time = matter.cells[3];
  const elapsed = row => row.cells[3].querySelector('.report-elapsed');
  assert.equal(elapsed(ble).textContent, 'just now');
  assert.equal(elapsed(relay).textContent, '2 s ago');
  const original = elapsed(matter);
  assert.equal(original.textContent, '4 s ago');
  link.focus();
  for (const [seconds, value] of [[61, '1 min 1 s ago'], [null, null], [0, 'just now']]) {
    mesh.check_age_s = seconds;
    await poll();
    assert.equal(root.activeElement, link);
    assert.equal(matter.cells[3], time);
    assert.equal(time.textContent, value ? 'Cache checked ' + value : 'Time unknown');
    assert.equal(elapsed(matter)?.textContent ?? null, value);
    if (seconds === 61) assert.equal(elapsed(matter), original);
  }
});

test('external readings and roster changes invalidate search even when the path stays the same', async t => {
  const { root, data, body, poll, get } = await setup(t, scanner(), radio());
  const [ble, link] = body.children;
  const search = get('path-filter');
  search.value = '-84';
  search.dispatchEvent(new dom.window.Event('input'));
  assert.ok(!link.hidden && ble.hidden);
  data.radio_sources[0].metrics.rssi_dbm = -58;
  await poll();
  assert.ok(!link.isConnected && ble.isConnected);
  assert.ok(get('paths-table').hidden);
  assert.doesNotMatch(body.textContent, /-84/);
  search.value = '';
  search.dispatchEvent(new dom.window.Event('input'));
  const changed = body.children[1];
  assert.match(changed.textContent, /-58/);
  assert.match(ble.textContent, /With signal strength/);
  data.ble.signal_count = 1;
  await poll();
  assert.ok(!ble.isConnected && changed.isConnected);
  assert.doesNotMatch(body.textContent, /With signal strength/);
  const next = body.firstElementChild;
  changed.querySelector('button').focus();
  data.radio_sources = [];
  data.ble.scanner_revision = '0123456789abcdef';
  await poll();
  assert.ok(!next.isConnected && !changed.isConnected);
  assert.equal(root.activeElement, get('paths-table'));
  assert.equal(body.querySelector('button[data-radio-key]'), null);
});

test('a format change, a sensor revision or a new viewer cannot carry old report controls forward', async t => {
  const { body, data, poll, setViewer } = await setup(t, sensor(), powerPath('Loft', 1));
  const original = [...body.children];
  await poll();
  assert.ok(original.every(row => row.isConnected));
  const profile = { locale: { language: 'de', number_format: 'decimal_comma' } };
  setViewer(adminViewer, true, profile);
  assert.ok(original.every(row => !row.isConnected));
  const [reading, power] = body.children;
  reading.querySelector('button').click();
  data.receiver_paths.signal_revision = 'aaaaaaaaaaaaaaaa';
  await poll();
  assert.ok(!reading.isConnected && power.isConnected);
  assert.equal(body.querySelector('.sensor-at'), null);
  const rows = [...body.children];
  setViewer({ id: 'other', is_admin: true }, true, profile);
  assert.equal(body.childElementCount, 0);
  await tick();
  assert.equal(body.childElementCount, 2);
  assert.ok(rows.every(row => !row.isConnected));
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(body.childElementCount, 0);
});

test('a refreshed table matches a fresh mount after age, eligibility, layout and source changes', async t => {
  const ble = scanner();
  delete ble.selected_dbm;
  Object.assign(ble, { selected_signal_count: 1, earlier_signal_dbm: -76, earlier_signal_age_s: 9 });
  const wifi = { kind: 'wifi_cache', scope: 'core', state: 'disabled', at: null, basis: null };
  const mesh = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter_wifi', state: 'reported',
    channels: [6], channel_reports: 3, rssi_dbm: [-81, -52], rssi_reports: 2,
    channel_rssi_dbm: [[6, 2, -81, -52]], at: empty.at, check_age_s: 1 };
  const signal = sensor();
  const { data, body, poll, get } = await setup(t, ble, wifi, mesh, signal, radio());
  data.ble.signal_count = 1;
  await poll();
  const check = async () => {
    await poll();
    const other = mount(t, () => structuredClone(data), {}, false, 'sources');
    await tick();
    try {
      for (const id of ['coverage-rows', 'paths-note', 'path-groups', 'path-channel-tip', 'scanner-review-open']) {
        assert.ok(get(id).isEqualNode(other.root.getElementById(id)), id);
      }
    } finally {
      other.node.remove();
    }
  };
  const before = [...body.children];
  data.at += 3;
  ble.at += 3;
  mesh.at += 3;
  ble.selected_age_s += 3;
  ble.earlier_signal_age_s += 3;
  mesh.check_age_s += 3;
  await check();
  assert.ok(before.every(row => row.isConnected));
  assert.match(body.querySelector('.scanner-earlier').textContent, /12 s ago/);
  ble.earlier_signal_age_s = 61;
  data.receiver_paths.rows.push({ ...wifi });
  await check();
  assert.ok(!before[0].isConnected && !before[1].isConnected);
  assert.equal(body.querySelector('.scanner-earlier'), null);
  data.at = signal.previous_report.at + 120;
  ble.selected_age_s = 61;
  data.radio_sources[0].state = 'stale';
  mesh.state = 'stale';
  await check();
  assert.equal(body.querySelector('.signal-prior-age, .channel-signal, .report-age, .radio-facts'), null);
  data.receiver_paths.rows.reverse();
  await check();
  data.receiver_paths = pathView();
  await check();
  assert.equal(body.childElementCount, 0);
});
