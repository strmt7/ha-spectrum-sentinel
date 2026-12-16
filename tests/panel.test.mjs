import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { JSDOM } from 'jsdom';

const source = readFileSync(new URL('../custom_components/spectrum_observatory/panel.js', import.meta.url), 'utf8');
const frame = { id: 'sdr', measured_at: 1800000000, start_hz: 2437000000, step_hz: 20000, unit: 'dBFS', peak_hz: 2437020000, peak_db: -42, rise_hz: 2437020000, values_db: [-73, -42, -58, -76], baseline_db: [-75, -76, -77, -78], waterfall: [{ at: 1799999997, values_db: [-75, -76, -77, -78] }, { at: 1800000000, values_db: [-73, -42, -58, -76] }] };
const empty = { at: 1800000000, alarm: null, feed_enabled: false, power_sources: [], wifi_sources: [], ble: { state: 'no_scanner', scanners: 0, count: null }, trends: [], power: null };
const live = { ...empty, feed_enabled: true, alarm: true, power: frame,
  power_sources: [{ id: 'sdr', state: 'elevated', measured_at: frame.measured_at, start_hz: frame.start_hz, end_hz: 2437060000, unit: 'dBFS' }, { id: 'garage', state: 'stale', measured_at: 1799999930, start_hz: 900e6, end_hz: 901e6, unit: 'dBFS' }],
  wifi_sources: [{ id: '<img src=x onerror=alert(1)>', state: 'fresh', count: 2, interfaces: [{ name: 'wifi0', state: 'fresh', channels: [{ band: '2.4 GHz', channel: 1, frequency_mhz: 2412, count: 2, median_dbm: -60, strongest_dbm: -56 }], survey: [{ frequency_mhz: 2412, noise_dbm: -95, busy_pct: 23.2 }] }] }],
  ble: { state: 'fresh', count: 4, scanners: 2, median_dbm: -70 },
  trends: [{ at: 1799999990, wifi: 1, ble: 3 }, { at: 1800000000, wifi: 2, ble: 4 }] };

const tick = () => new Promise(resolve => setTimeout(resolve, 10));
const adminViewer = { id: 'fixture-admin', is_admin: true };
function mount(t, response) {
  const dom = new JSDOM('<!doctype html>', { runScripts: 'outside-only' });
  t.after(() => dom.window.close());
  dom.window.eval(source);
  const node = dom.window.document.createElement('spectrum-observatory-panel');
  const requests = [];
  const setViewer = user => { node.hass = { user, callWS: async request => { requests.push(request); return response(request, user); } }; };
  setViewer(adminViewer);
  dom.window.document.body.append(node);
  return { dom, node, root: node.shadowRoot, requests, setViewer };
}

test('empty data never implies protection or draws a fake spectrum', async t => {
  const { root } = mount(t, () => empty);
  await tick();
  assert.match(root.querySelector('#signal-status').textContent, /No measured spectrum|Not monitoring/);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.match(root.querySelector('#rf-empty').textContent, /collector|receiver/i);
  assert.equal(root.querySelector('#wifi-hardware').hidden, true);
});

test('renders independent power, waterfall, channel and BLE statistics safely', async t => {
  const { dom, root } = mount(t, () => live);
  await tick();
  assert.match(root.querySelector('#signal-status').textContent, /Sustained power rise/);
  assert.equal(root.querySelector('#rf-body').hidden, false);
  assert.ok(root.querySelector('#trace path.current'));
  assert.ok(root.querySelector('#waterfall path.heat'));
  assert.match(root.querySelector('#wifi-rows').textContent, /2\.4 GHz/);
  assert.match(root.querySelector('#wifi-survey').textContent, /23[.,]2% busy/);
  assert.match(root.querySelector('#ble-count').textContent, /4/);
  assert.equal(root.querySelectorAll('img').length, 0);
  const cursor = root.querySelector('#bin');
  cursor.value = '1';
  cursor.dispatchEvent(new dom.window.Event('input'));
  assert.match(cursor.getAttribute('aria-valuetext'), /-42(?:[.,]0)? dBFS/);
});

test('labels direct kernel collection without presenting missing cache as a clean channel', async t => {
  const snapshot = { ...empty, wifi_sources: [{ id: 'Home Assistant', state: 'waiting', backend: 'nl80211', count: null, interfaces: [{ name: 'radio-3', state: 'waiting', channels: [] }] }] };
  const { root } = mount(t, () => snapshot);
  await tick();
  assert.match(root.querySelector('#wifi-method').textContent, /Direct Linux kernel cache.*no scan/i);
  assert.match(root.querySelector('#wifi-empty').textContent, /no fresh/i);
  assert.equal(root.querySelector('#wifi-table').hidden, true);
});

test('shows driver frequencies even with an empty cache, without implying RF coverage', async t => {
  const source = { id: 'Home Assistant', state: 'waiting', backend: 'nl80211', count: null, interfaces: [] };
  const bands = [
    { phy: 0, band: '2.4 GHz', low_khz: 2412000, high_khz: 2484000, reported: 14, disabled: 0 },
    { phy: 0, band: '6 GHz', low_khz: 5955000, high_khz: 6115000, reported: 9, disabled: 9 },
  ];
  const snapshot = { ...empty, wifi_sources: [source], wifi_hardware: { state: 'reported', checked_at: empty.at - 4, bands } };
  const { root } = mount(t, () => snapshot);
  await tick();
  assert.equal(root.querySelector('#wifi-hardware').hidden, false);
  assert.match(root.querySelector('#wifi-hardware-status').textContent, /not measured/i);
  assert.match(root.querySelector('#wifi-hardware-rows').textContent, /6 GHz.*9.*9/);
  assert.match(root.querySelector('#wifi-empty').textContent, /no fresh/i);
  assert.equal(root.querySelector('#wifi-table').hidden, true);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.match(root.querySelector('#signal-status').textContent, /monitoring unavailable/);
});

test('separates an unavailable hardware query from a zero-frequency assertion', async t => {
  const snapshot = { ...empty, wifi_hardware: { state: 'unavailable', checked_at: empty.at, bands: [] } };
  const { root } = mount(t, () => snapshot);
  await tick();
  assert.equal(root.querySelector('#wifi-hardware').hidden, false);
  assert.equal(root.querySelector('#wifi-hardware-table').hidden, true);
  assert.match(root.querySelector('#wifi-hardware-status').textContent, /could not read/i);
});

test('keeps the driver inventory local and removes its rows when stale', async t => {
  const relay = { ...live.wifi_sources[0], id: 'relay-fixture', backend: 'iw' };
  const band = { phy: 0, band: '6 GHz', low_khz: 5955000, high_khz: 5955000, reported: 1, disabled: 1 };
  let inventory = { state: 'reported', checked_at: empty.at, bands: [band] };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [relay], wifi_hardware: inventory }));
  await tick();
  assert.match(root.querySelector('#wifi-select').selectedOptions[0].textContent, /relay-fixture/);
  assert.match(root.querySelector('#wifi-hardware-status').textContent, /Home Assistant runtime/);
  assert.equal(root.querySelector('#wifi-hardware-rows').children.length, 1);

  inventory = { ...inventory, state: 'stale', bands: [] };
  root.querySelector('#refresh').click();
  await tick();
  assert.match(root.querySelector('#wifi-hardware-status').textContent, /stale/i);
  assert.equal(root.querySelector('#wifi-hardware-table').hidden, true);
  assert.equal(root.querySelector('#wifi-hardware-rows').children.length, 0);
  assert.equal(root.querySelector('#wifi-table').hidden, false);
});

test('receiver select changes the snapshot scope and makes stale data explicit', async t => {
  const { dom, root, requests } = mount(t, request => request.source === 'garage' ? { ...live, power: null } : live);
  await tick();
  const select = root.querySelector('#receiver');
  select.value = 'garage';
  select.dispatchEvent(new dom.window.Event('change'));
  await tick();
  assert.equal(requests.at(-1).source, 'garage');
  assert.match(root.querySelector('#rf-empty').textContent, /stale/i);
  assert.equal(root.querySelector('#rf-body').hidden, true);
});

test('shows external radio metrics with their units without implying RF measurement', async t => {
  const report = {
    id: 'example-relay', medium: 'ieee802154', state: 'fresh', measured_at: empty.at,
    center_hz: 2440000000, window_s: 8, metrics: { rssi_dbm: -70, busy_pct: 0, snr_db: 12 },
  };
  let rows = [report];
  const { root } = mount(t, () => ({ ...empty, radio_sources: rows }));
  await tick();
  assert.equal(root.querySelector('#radio-telemetry').hidden, false);
  assert.match(root.querySelector('#radio-rows').textContent, /example-relay.*ieee802154/);
  assert.match(root.querySelector('#radio-rows').textContent, /RSSI -70 dBm.*SNR 12 dB.*Busy 0%/);
  assert.match(root.querySelector('#radio-rows').textContent, /8 s window/);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.match(root.querySelector('#signal-status').textContent, /monitoring unavailable/);

  rows = [{ ...report, state: 'stale', metrics: {} }];
  root.querySelector('#refresh').click();
  await tick();
  assert.match(root.querySelector('#radio-rows').textContent, /Stale/i);
  assert.doesNotMatch(root.querySelector('#radio-rows').textContent, /-70 dBm|8 s window/);
});

test('shows peak hold and known coverage gaps independently of the sustained alert', async t => {
  const streaming = { ...frame, peak_hold_db: [-62, -24, -50, -73], capture_mode: 'continuous', capture_seconds: 1, missing_windows: 2,
    waterfall: [frame.waterfall[0], { ...frame.waterfall[1], missing_before: 2 }] };
  const { root } = mount(t, () => ({ ...live, alarm: false, power: streaming }));
  await tick();
  assert.ok(root.querySelector('#trace path.peak-hold'));
  assert.ok(root.querySelector('#waterfall .capture-gap'));
  assert.match(root.querySelector('#capture-summary').textContent, /2 missing windows/);
  assert.match(root.querySelector('#signal-status').textContent, /no sustained rise/);
  assert.match(root.querySelector('#bin').getAttribute('aria-valuetext'), /peak -24 dBFS/);
  root.querySelector('#peak-toggle').click();
  assert.equal(root.querySelector('#trace path.peak-hold'), null);
  assert.doesNotMatch(root.querySelector('#bin').getAttribute('aria-valuetext'), /peak/);
});

test('draws only measured sweep intervals and can zoom to a band', async t => {
  const overview = { id: 'wideband', state: 'fresh', backend: 'rtl_power', unit: 'dB relative', first_at: empty.at - 3, measured_at: empty.at, low_hz: 90e6, high_hz: 112e6, span_hz: 22e6, covered_hz: 4e6, band_count: 2, bin_count: 4 };
  const survey = { ...overview, peak_db: -60, peak_hz: 111.5e6, bands_hz: [[90e6, 92e6], [110e6, 112e6]], segments: [[90e6, 92e6, empty.at - 3, [-82, -76]], [110e6, 112e6, empty.at, [-70, -60]]] };
  const { dom, root } = mount(t, () => ({ ...empty, feed_enabled: true, sweep_sources: [overview], sweep: survey }));
  await tick();
  assert.equal(root.querySelector('#sweep-body').hidden, false);
  assert.match(root.querySelector('#sweep-width').textContent, /4 MHz/);
  const trace = () => root.querySelector('#sweep-chart .sweep-trace').getAttribute('d');
  assert.equal((trace().match(/M/g) ?? []).length, 2);
  const select = root.querySelector('#sweep-band');
  select.value = '1';
  select.dispatchEvent(new dom.window.Event('change'));
  assert.equal((trace().match(/M/g) ?? []).length, 1);
  assert.match(root.querySelector('#signal-status').textContent, /No measured spectrum|Not monitoring/);
});

test('labels SigMF capture power as an imported survey rather than live monitoring', async t => {
  const overview = { id: 'portable', state: 'fresh', backend: 'sigmf', unit: 'dB relative', first_at: empty.at, measured_at: empty.at, low_hz: 90e6, high_hz: 91e6, span_hz: 1e6, covered_hz: 1e6, band_count: 1, bin_count: 2 };
  const capture = { ...overview, peak_db: -16, peak_hz: 90.75e6, bands_hz: [[90e6, 91e6]], segments: [[90e6, 91e6, empty.at, [-63, -16]]] };
  const { root } = mount(t, () => ({ ...empty, feed_enabled: true, sweep_sources: [overview], sweep: capture }));
  await tick();
  assert.match(root.querySelector('#sweep-time').textContent, /SigMF recording/);
  assert.match(root.querySelector('#coverage-rows').textContent, /portable.*SigMF recording/);
  assert.match(root.querySelector('#signal-status').textContent, /Not monitoring live power/);
  assert.ok(root.querySelector('#sweep-chart .sweep-trace'));
});

test('does not display a stale or unavailable sweep as live', async t => {
  const { root } = mount(t, () => ({ ...empty, sweep_sources: [{ id: 'old_sweep', state: 'stale' }], sweep: null }));
  await tick();
  assert.equal(root.querySelector('#sweep-body').hidden, true);
  assert.match(root.querySelector('#sweep-empty').textContent, /stale/i);
});

test('distinguishes receiver coverage loss from elevated RF power', async t => {
  const coverage = { state: 'fault', fault: true, expected: 2, reporting: 1,
    receivers: [{ id: 'sdr', state: 'reporting', measured_at: empty.at }, { id: 'unheard', state: 'missing', measured_at: null }] };
  const { root } = mount(t, () => ({ ...live, alarm: false, receiver_health: coverage }));
  await tick();
  assert.equal(root.querySelector('#receiver-watch').hidden, false);
  assert.match(root.querySelector('#receiver-watch').textContent, /1 of 2 expected receivers reporting/);
  assert.match(root.querySelector('#coverage-rows').textContent, /unheard.*Never reported/);
  assert.match(root.querySelector('#signal-status').textContent, /no sustained rise/);
});

test('shows past RF evidence without turning it into a current alarm', async t => {
  const rises = [{ source: '<img src=x>', measured_at: empty.at - 120, frequency_hz: 2412010000,
    hot_start_hz: 2412000000, hot_end_hz: 2412020000, rise_db: 21.4, receiver_coverage: 'fault' }];
  const { root } = mount(t, () => ({ ...empty, recent_rises: rises }));
  await tick();
  const rows = root.querySelector('#rises-rows');
  assert.match(rows.textContent, /<img src=x>/);
  assert.match(rows.textContent, /21[.,]4 dB/);
  assert.match(rows.textContent, /Receiver missing/);
  assert.equal(rows.querySelectorAll('img').length, 0);
  assert.equal(root.querySelector('#rises-empty').hidden, true);
  assert.match(root.querySelector('#signal-status').textContent, /No measured spectrum|Not monitoring/);
});

test('puts reported overlap behind a stable disclosure without changing RF state', async t => {
  const rise = { source: 'sdr', measured_at: empty.at - 1, frequency_hz: 2440000000, rise_db: 24, receiver_coverage: 'reporting' };
  const link = { id: '<svg onload=x>', medium: 'example-fsk', measured_at: empty.at, window_s: 10, center_hz: 2440000000, bandwidth_hz: 2000000, metrics: { loss_pct: 6, snr_db: 15 } };
  let reports = [link];
  let hasRise = true;
  const { root } = mount(t, () => ({ ...empty, recent_rises: hasRise ? [{ ...rise, radio_context: reports }] : [] }));
  await tick();
  const rows = root.querySelector('#rises-rows');
  const disclosure = rows.querySelector('details');
  assert.match(disclosure.querySelector('summary').textContent, /1 report/i);
  assert.match(disclosure.textContent, /<svg onload=x>.*Loss 6%/);
  assert.equal(rows.querySelectorAll('svg').length, 0);
  assert.match(root.querySelector('#rises-title').parentElement.textContent, /not evidence of cause/i);
  assert.match(root.querySelector('#signal-status').textContent, /No measured spectrum/);
  disclosure.open = true;
  disclosure.querySelector('summary').focus();
  assert.equal(root.activeElement, disclosure.querySelector('summary'));
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(rows.querySelector('details'), disclosure);
  assert.equal(root.activeElement, disclosure.querySelector('summary'));

  reports = [{ ...link, metrics: { loss_pct: 7 } }];
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(rows.querySelector('details').open, true);
  assert.equal(root.activeElement, rows.querySelector('summary'));
  assert.match(rows.textContent, /Loss 7%/);

  reports = [];
  root.querySelector('#refresh').click();
  await tick();
  assert.match(rows.textContent, /no retained overlap/i);
  assert.doesNotMatch(rows.textContent, /Loss/);
  assert.equal(root.activeElement, root.querySelector('#rises-table'));

  hasRise = false;
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(root.activeElement, root.querySelector('#rises-empty'));

  hasRise = true;
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(root.activeElement, root.querySelector('#rises-table'));
});

const exportId = 'a'.repeat(32);
const exportRise = { evidence_id: exportId, source: 'receiver-1', measured_at: empty.at, rise_db: 24,
  frequency_hz: 2440000000, receiver_coverage: 'reporting', radio_context: [] };
const exportFile = { kind: 'rf_rise_evidence', version: 1, evidence_id: exportId, rise: exportRise,
  spectrum: { start_hz: 2440000000, step_hz: 10000, unit: 'dBFS', values_db: [-43, -41], reference_db: [-67, -67] }, radio_context: [] };

test('prepares only the requested rise and provides an explicit local JSON download', async t => {
  let finish;
  const { dom, node, root, requests } = mount(t, request => {
    if (request.type.endsWith('/snapshot')) return { ...empty, recent_rises: [exportRise] };
    return new Promise(resolve => { finish = resolve; });
  });
  let file;
  const revoked = [];
  dom.window.URL.createObjectURL = blob => { file = blob; return 'blob:test-evidence'; };
  dom.window.URL.revokeObjectURL = value => revoked.push(value);
  await tick();
  assert.equal(requests.length, 1);
  const prepare = root.querySelector('#rises-rows button');
  assert.match(prepare.getAttribute('aria-label'), /Prepare JSON for receiver-1/);
  prepare.focus();
  prepare.click();
  prepare.click();
  assert.deepEqual(requests.slice(1).map(request => ({ ...request })), [{ type: 'spectrum_observatory/export_rise', evidence_id: exportId }]);
  const save = root.querySelector('#evidence-save');
  assert.equal(save.hidden, true);
  assert.match(root.querySelector('#evidence-status').textContent, /Preparing JSON/);
  finish(exportFile);
  await tick();
  assert.equal(save.hidden, false);
  assert.equal(root.activeElement, save);
  assert.equal(save.getAttribute('href'), 'blob:test-evidence');
  assert.equal(save.download, `spectrum-sentinel-rf-rise-${exportId}.json`);
  assert.equal(file.type, 'application/json');
  const reader = new dom.window.FileReader();
  const bytes = await new Promise((resolve, reject) => {
    reader.addEventListener('load', () => resolve(reader.result));
    reader.addEventListener('error', reject);
    reader.readAsText(file);
  });
  assert.deepEqual(JSON.parse(bytes), exportFile);
  assert.match(root.querySelector('#evidence-tools').textContent, /keep it private/i);
  assert.match(root.querySelector('#signal-status').textContent, /No measured spectrum/);
  node.remove();
  assert.deepEqual(revoked, ['blob:test-evidence']);
  assert.equal(save.hasAttribute('href'), false);
});

test('rejects a mismatched export and ignores a late response after the row is gone', async t => {
  let hasRise = true;
  let finish;
  const { dom, root } = mount(t, request => {
    if (request.type.endsWith('/snapshot')) return { ...empty, recent_rises: hasRise ? [exportRise] : [] };
    return new Promise(resolve => { finish = resolve; });
  });
  let created = 0;
  dom.window.URL.createObjectURL = () => { created += 1; return 'blob:unexpected'; };
  await tick();
  const prepare = root.querySelector('#rises-rows button');
  prepare.click();
  finish({ ...exportFile, evidence_id: 'b'.repeat(32) });
  await tick();
  assert.match(root.querySelector('#evidence-status').textContent, /Could not prepare JSON/);
  assert.equal(root.querySelector('#evidence-save').hidden, true);
  prepare.focus();
  prepare.click();
  hasRise = false;
  root.querySelector('#refresh').click();
  await tick();
  finish(exportFile);
  await tick();
  assert.equal(root.activeElement, root.querySelector('#rises-empty'));
  assert.equal(root.querySelector('#evidence-tools').hidden, true);
  assert.equal(created, 0);
});

test('losing admin rights for the same user revokes a prepared file and restores focus', async t => {
  const { dom, root, setViewer } = mount(t, (request, viewer) => {
    if (!viewer.is_admin) throw { code: 'unauthorized' };
    return request.type.endsWith('/snapshot') ? { ...empty, recent_rises: [exportRise] } : exportFile;
  });
  const revoked = [];
  dom.window.URL.createObjectURL = () => 'blob:admin-evidence';
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  await tick();
  const prepare = root.querySelector('#rises-rows button');
  const save = root.querySelector('#evidence-save');
  prepare.focus();
  prepare.click();
  await tick();
  assert.equal(root.activeElement, save);
  setViewer({ ...adminViewer, is_admin: false });
  assert.equal(root.activeElement, root.querySelector('#rises-empty'));
  assert.equal(save.hidden, true);
  assert.equal(save.hasAttribute('href'), false);
  assert.equal(save.hasAttribute('download'), false);
  assert.deepEqual(revoked, ['blob:admin-evidence']);
  await tick();
  assert.equal(root.querySelector('#rises-rows button'), null);
});

test('clears a timed-out row status on eviction and ignores its late reply during a new export', async t => {
  const nextId = 'c'.repeat(32);
  const other = { ...exportRise, evidence_id: nextId, source: 'receiver-2' };
  let rows = [exportRise, other];
  const finishes = [];
  const { dom, root } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...empty, recent_rises: rows }
    : new Promise(resolve => finishes.push(resolve)));
  await tick();
  const setTimeout = dom.window.setTimeout.bind(dom.window);
  let timeout;
  dom.window.setTimeout = (handler, delay, ...args) => {
    if (delay === 8000) timeout = handler;
    return setTimeout(handler, delay, ...args);
  };
  let created = 0;
  dom.window.URL.createObjectURL = () => `blob:evidence-${++created}`;
  dom.window.URL.revokeObjectURL = () => {};
  root.querySelector('#rises-rows button').click();
  timeout();
  const status = root.querySelector('#evidence-status');
  assert.match(status.textContent, /did not respond/);
  rows = [other];
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(status.textContent, '');
  root.querySelector('#rises-rows button').click();
  finishes[1]({ ...exportFile, evidence_id: nextId, rise: other });
  await tick();
  finishes[0](exportFile);
  await tick();
  assert.equal(created, 1);
  assert.match(status.textContent, /Ready to save: receiver-2/);
  assert.match(root.querySelector('#evidence-save').download, new RegExp(nextId));
});

test('shows passive driver link counts and hides stale readings without assigning a loss rate', async t => {
  let data = { state: 'checked', checked_at: empty.at, links: [
    { id: '<img src=x>', state: 'reported', frequency_khz: 5955125, signal_dbm: -64, signal_avg_dbm: -69,
      tx_retries: 21, tx_failed: 3, retry_delta: 7, failed_delta: 0, window_s: 20 },
    { id: 'radio-9', state: 'no_association' },
  ] };
  const { root } = mount(t, () => ({ ...empty, wifi_link: data }));
  await tick();
  const section = root.querySelector('#wifi-link');
  const table = root.querySelector('#wifi-link-table');
  const status = root.querySelector('#wifi-link-status');
  assert.equal(section.hidden, false);
  assert.match(section.textContent, /driver counters.*not packet loss/is);
  assert.doesNotMatch(table.textContent, /MHz|Primary frequency/);
  assert.match(table.textContent, /-64 dBm.*-69 dBm/);
  assert.match(table.textContent, /7 retries.*0 failures.*20 s/);
  assert.match(table.textContent, /no cached association/i);
  assert.equal(table.querySelector('img'), null);
  assert.match(root.querySelector('#signal-status').textContent, /No measured spectrum/);
  table.focus();
  assert.equal(root.activeElement, table);
  data = { state: 'stale', checked_at: empty.at, links: [] };
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(table.hidden, true);
  assert.doesNotMatch(table.textContent, /-64|7 retries/);
  assert.match(status.textContent, /local Wi-Fi check is overdue/i);
  assert.equal(root.activeElement, status);
});

test('bus errors hide stale readings and can be retried', async t => {
  let canRead = false;
  const { root } = mount(t, () => { if (!canRead) throw Error('connection'); return live; });
  await tick();
  assert.match(root.querySelector('#signal-status').textContent, /Unavailable/);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  canRead = true;
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(root.querySelector('#rf-body').hidden, false);
});
