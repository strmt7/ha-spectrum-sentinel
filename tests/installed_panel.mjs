// Input comes only from the isolated Marketplace fixture. Keep the actual
// WebSocket responses intact, including their snapshot scope and timestamps.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { adminViewer } from './panel/fixtures.mjs';
import { controlTimers, mount, tick } from './panel/harness.mjs';

const { panel_sha256, frames, pending, empty, bluetooth, wifi, mesh, settings } = JSON.parse(readFileSync(0, 'utf8'));
assert.equal(Boolean(pending), process.argv.includes('--upgrade'));
const file = new URL('../custom_components/spectrum_observatory/panel.js', import.meta.url);
assert.equal(createHash('sha256').update(readFileSync(file)).digest('hex'), panel_sha256);

if (!pending) test('a fresh install without adapters has setup guidance and no signal value', async t => {
  const { root, requests } = mount(t, () => empty);
  const get = id => root.getElementById(id);
  await tick();
  assert.deepEqual(requests, [{ type: 'spectrum_observatory/snapshot', view: 'summary' }]);
  assert.equal(get('signal-status').textContent, 'No recent radio readings');
  assert.equal(get('sensor-readings').querySelector('meter'), null);
  assert.ok(get('page-overview').hasAttribute('data-adapter-help'));
  assert.equal(get('overview-ble-setup').querySelector('a:not([hidden])').getAttribute('href'), '/config/integrations');
  assert.equal(get('go-sources').textContent, 'Source status');
  get('go-sources').click();
  assert.equal(root.activeElement, get('coverage-title'));
  assert.equal(get('coverage-title').textContent, 'Source status');
  assert.equal(get('paths-table').hidden, false);
  assert.equal(get('path-count').textContent, empty.receiver_paths.rows.length + ' entries');
  assert.doesNotMatch(get('paths-note').textContent, /“Up”|Mesh readings/);
});

if (!pending) test('a scanner with no recent addresses stays reachable through loss and return', async t => {
  const timers = controlTimers(t);
  let index = 0;
  const { root, requests } = mount(t, () => bluetooth[index++]);
  const get = id => root.getElementById(id);
  await tick();
  const link = get('ble-count-link');
  assert.equal(get('overview-ble').textContent, '0 addresses seen in the last minute');
  assert.equal(link.hidden, false);
  assert.equal(get('go-sources').textContent, 'View Bluetooth');
  assert.equal(get('signal-status').textContent, 'Bluetooth counts');
  link.click();
  assert.equal(root.activeElement, get('ble-title'));
  assert.equal(get('ble-count').textContent, '0');
  assert.equal(get('ble-scanners').textContent, '1');
  assert.equal(get('ble-peak').textContent, '—');
  await timers.advance(1);
  assert.equal(get('ble-count').textContent, '1');
  assert.equal(get('ble-peak').textContent, '-42 dBm');
  assert.match(get('ble-tx-value').textContent, /^0\s*dBm$/);
  await timers.advance(1);
  assert.equal(get('ble-count').textContent, '1');
  assert.equal(get('ble-peak').textContent, '-42 dBm');
  assert.match(get('signal-detail').textContent, /Saved reports stay visible/);
  await timers.advance(1);
  assert.equal(get('ble-stats').hidden, true);
  assert.equal(get('ble-count').textContent, '—');
  assert.equal(get('ble-peak').textContent, '—');
  assert.equal(get('ble-tx-value').textContent, '');
  assert.equal(link.hidden, true);
  assert.equal(get('ble-setup').querySelector('a:not([hidden])').getAttribute('href'), '/config/bluetooth/adapter-info');
  await timers.advance(1);
  assert.equal(get('ble-count').textContent, '1');
  assert.equal(get('ble-peak').textContent, '-55 dBm');
  assert.match(get('ble-tx-value').textContent, /^8\s*dBm$/);
  assert.equal(root.activeElement, get('ble-title'));
  get('ble-title').nextElementSibling.click();
  assert.equal(root.activeElement, link);
  assert.equal(link.textContent, '1 address seen in the last minute');
  assert.deepEqual(requests, Array(5).fill({ type: 'spectrum_observatory/snapshot', view: 'summary' }));
});

if (!pending) test('a mesh issue opens its own report and never follows a different outage', async t => {
  const timers = controlTimers(t);
  let index = 0;
  const { root, requests } = mount(t, () => mesh[index++]);
  const get = id => root.getElementById(id);
  const table = get('paths-table');
  const selected = () => table.querySelector('[data-mesh-outage][aria-current]');
  const reports = count => {
    const rows = [...table.querySelectorAll('[data-current-mesh]')];
    assert.equal(rows.length, count);
    assert.ok(rows.some(row => /Zigbee · ZHA.*-68 dBm/.test(row.textContent)));
    assert.ok(rows.some(row => /Controller 2.*-95 dBm/.test(row.textContent)));
    assert.equal(rows.filter(row => row.textContent.includes('Matter server')).length, count === 3 ? 0 : 3);
    assert.equal(get('measure-power').textContent, 'No report');
  };
  await tick();
  reports(5);
  assert.equal(get('signal-status').textContent, 'Check Z-Wave JS');
  const first = get('go-sources');
  first.click();
  assert.equal(root.activeElement, table);
  assert.match(selected().textContent, /Controller 1.*Driver not ready/);
  await timers.advance(1);
  reports(3);
  assert.equal(get('signal-status').textContent, 'Check Matter');
  assert.equal(selected(), null);
  assert.equal(root.activeElement, table);
  assert.ok(!first.isConnected);
  const back = get('coverage-title').nextElementSibling;
  back.click();
  assert.equal(root.activeElement, get('go-sources'));
  get('go-sources').click();
  assert.match(selected().textContent, /Matter server 1.*Device list unavailable/);
  await timers.advance(1);
  reports(6);
  assert.equal(selected(), null);
  assert.equal(table.querySelector('[data-mesh-outage]'), null);
  assert.equal(root.activeElement, table);
  back.click();
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(get('go-sources').textContent, 'View diagnostics');
  assert.equal(get('overview-mesh').textContent, '6 diagnostic reports');
  assert.deepEqual(requests, Array(3).fill({ type: 'spectrum_observatory/snapshot', view: 'summary' }));
});

if (!pending) test('Wi-Fi with no saved networks separates settings, busy time and gaps', async t => {
  const timers = controlTimers(t);
  let index = 0;
  const { root, requests } = mount(t, () => wifi[index++]);
  const get = id => root.getElementById(id);
  await tick();
  assert.equal(get('signal-status').textContent, '5 Wi-Fi adapters found');
  assert.equal(get('trend-title').textContent, 'Wi-Fi bands');
  assert.equal(get('overview-wifi').textContent, 'Transmit power setting');
  assert.equal(get('measure-power').textContent, 'No report');
  assert.equal(get('go-sources').textContent, 'View Wi-Fi');
  get('go-sources').click();
  const picker = get('wifi-select');
  const select = name => {
    picker.value = 'Home Assistant:' + name;
    picker.dispatchEvent(new picker.ownerDocument.defaultView.Event('change'));
  };
  assert.equal(picker.options.length, 4);
  assert.match(get('wifi-method').textContent, /4 of 5 interfaces/);
  assert.equal(get('wifi-tx-levels').textContent, '20 dBm');
  assert.match(get('wifi-queue-readings').textContent, /Packets waiting0Bytes waiting0/);
  select('radio-3');
  assert.equal(picker.selectedOptions[0].textContent, 'radio-3 · Settings');
  assert.match(picker.selectedOptions[0].title, /Transmit power setting/);
  assert.equal(get('wifi-tx-levels').textContent, '0 dBm');
  assert.match(get('wifi-tx-note').textContent, /radio is idle/);
  assert.equal(get('wifi-busy-viz').hidden, true);
  select('radio-2');
  assert.equal(requests.length, 1);
  picker.focus();
  for (const [step, busy] of [null, 0, 24, undefined, null, 37].entries()) {
    await timers.advance(1);
    assert.equal(root.activeElement, picker);
    assert.equal(picker.value, 'Home Assistant:radio-2');
    assert.equal(get('wifi-tx-levels').textContent, '20 dBm');
    assert.equal(get('wifi-channel-viz').hidden, true);
    assert.equal(get('wifi-busy-viz').hidden, busy == null);
    assert.equal(get('wifi-busy-value').textContent, busy == null ? '' : busy + '%');
    assert.equal(get('wifi-noise-value').textContent, busy === undefined ? '' : '-96 dBm');
    if (busy === null) assert.equal(get('wifi-interval').textContent, 'Waiting for a second reading.');
    if (busy == null) {
      assert.equal(get('wifi-busy-meter').getAttribute('aria-valuetext'), null);
    } else {
      assert.equal(get('wifi-busy-meter').value, busy);
      assert.match(get('wifi-busy-meter').getAttribute('aria-valuetext'), new RegExp('^' + busy + '% busy'));
      assert.match(get('wifi-frequency').textContent, /5,180 MHz/);
      assert.match(get('wifi-survey-limits').textContent, /23 dBm/);
      assert.ok(get('wifi-survey').compareDocumentPosition(get('wifi-tx')) & 4);
    }
    assert.equal(requests.length, step + 2);
  }
  get('wifi-title').nextElementSibling.click();
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(get('trend-title').textContent, 'Adapter busy time');
  assert.equal(get('overview-wifi-plot').querySelector('meter').value, 37);
  assert.deepEqual(requests, Array(7).fill({ type:'spectrum_observatory/snapshot', view:'summary' }));
});

if (pending) test('upgraded settings preserve an unchanged review and clear it on reload or lost access', async t => {
  const timers = controlTimers(t);
  const issued = [], revoked = [];
  let index = 0;
  const { dom, root, requests } = mount(t, request => {
    if (request.type === 'spectrum_observatory/export_rise')
      return settings.files.find(file => file.evidence_id === request.evidence_id);
    const reply = settings.frames[index++];
    if (reply.error) throw reply.error;
    return reply;
  });
  dom.window.URL.createObjectURL = blob => {
    assert.equal(blob.type, 'application/json');
    const url = 'blob:fixture-' + issued.length;
    issued.push(url);
    return url;
  };
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  const get = id => root.getElementById(id);
  const row = () => get('rises-rows').querySelector('.prepare-evidence');
  const review = async file => {
    assert.equal(row().dataset.evidenceId, file.evidence_id);
    row().click();
    await tick();
    const link = get('evidence-save');
    assert.equal(link.href, issued.at(-1));
    assert.equal(root.activeElement, link);
    return link;
  };
  const cleared = link => {
    assert.equal(row(), null);
    assert.equal(link.isConnected, false);
    assert.ok(!link.hasAttribute('href') && !link.hasAttribute('download'));
    assert.deepEqual(revoked, issued);
    assert.doesNotMatch(root.textContent, /legacy-option/);
  };
  await tick();
  get('tab-events').click();
  assert.equal(get('rises-guide').hidden, false);
  assert.match(get('rises-guide').textContent, /Save events before changing settings/);
  const original = await review(settings.files[0]);
  await timers.advance(1);
  assert.equal(original, root.activeElement);
  assert.equal(original.href, issued[0]);
  assert.equal(revoked.length, 0);
  await timers.advance(1);
  cleared(original);
  assert.equal(get('signal-status').textContent, 'Waiting for Spectrum Observatory');
  assert.equal(root.activeElement, get('rises-empty'));
  await timers.advance(1);
  assert.equal(row(), null);
  assert.equal(get('rises-title').textContent, 'No events yet');
  assert.match(get('rises-empty').textContent, /Waiting for legacy-option/);
  assert.equal(get('sensor-readings').querySelector('meter'), null);
  await timers.advance(1);
  assert.equal(root.activeElement, get('rises-table'));
  const latest = await review(settings.files[1]);
  await timers.advance(1);
  cleared(latest);
  assert.equal(issued.length, 2);
  assert.equal(get('signal-status').textContent, 'Administrator access required');
  assert.equal(root.activeElement, get('signal-status'));
  assert.ok(get('workspace-body').hidden && get('settings-link').hidden);
  await timers.advance(1);
  assert.equal(root.activeElement, get('tab-events'));
  assert.equal(get('page-events').hidden, false);
  assert.equal(get('evidence-save').hidden, true);
  assert.equal(row().dataset.evidenceId, settings.files[1].evidence_id);
  assert.equal(requests.length, 9);
  assert.equal(index, settings.frames.length);
  console.log('PASS: installed settings replay preserved the first review and retired both downloads');
});

test('the installed panel follows the first signal through a gap and back to Overview', async t => {
  assert.deepEqual(frames.map(frame => frame.view), ['summary', 'summary', 'summary']);

  const timers = controlTimers(t);
  let index = 0;
  const connection = { socket: {} };
  let restarting = Boolean(pending);
  const { root, requests, setViewer } = mount(t, request => {
    if (!restarting) return frames[index++];
    if (request.view) throw pending.error;
    return pending.frame;
  }, connection);
  const get = id => root.getElementById(id);
  const meter = () => get('sensor-readings').querySelector('meter');
  const report = () => {
    const visible = [...get('coverage-rows').children].filter(row => !row.hidden);
    assert.equal(visible.length, 1);
    assert.equal(visible[0].cells[0].firstChild.textContent, 'HA signal 1');
    return visible[0].cells;
  };
  await tick();
  if (pending) {
    assert.deepEqual(requests.map(r => r.view), ['summary', undefined], pending.error.message);
    assert.equal(meter().value, -72);
    setViewer(adminViewer, false);
    assert.equal(get('workspace-body').hidden, true);
    restarting = false;
    connection.socket = {};
    setViewer(adminViewer);
    await tick();
    assert.match(get('overview-wifi').textContent, /Local monitoring is off/);
    assert.match(get('overview-ble').textContent, /Monitoring is off/);
  }
  assert.equal(get('page-overview').hidden, false);
  assert.equal(meter().value, -64);
  assert.equal(get('page-overview').hasAttribute('data-single-signal'), true);
  assert.equal(get('sensor-guide').open, false);
  assert.equal(get('measurement-sheet').parentElement, get('sensor-guide'));
  const action = get('go-sources');
  action.click();
  assert.equal(root.activeElement, get('paths-table'));
  assert.match(report()[1].textContent, /-64 dBm/);
  get('coverage-title').nextElementSibling.click();
  assert.equal(root.activeElement, action);
  assert.equal(get('path-count').textContent, frames[0].receiver_paths.rows.length + ' entries');
  const link = get('sensor-count-link');
  assert.equal(link.hidden, false);
  link.click();
  assert.equal(root.activeElement, get('coverage-title'));
  assert.match(report()[1].textContent, /-64 dBm/);
  assert.equal(report()[2].textContent, 'Reported');

  await timers.advance(1);
  assert.equal(meter(), null);
  assert.doesNotMatch(report()[1].textContent, /dBm/);
  assert.match(report()[2].textContent, /Sensor unavailable/);
  assert.match(report()[3].textContent, /Last valid report/);

  await timers.advance(1);
  assert.match(report()[1].textContent, /-55 dBm/);
  assert.match(get('coverage-rows').textContent, /Reporting again/);
  assert.doesNotMatch(get('coverage-rows').textContent, /-64 dBm|Previous/);
  assert.equal(root.activeElement, get('coverage-title'));
  get('coverage-title').nextElementSibling.click();
  assert.equal(get('page-overview').hidden, false);
  assert.equal(root.activeElement, link);
  assert.equal(meter().value, -55);
  assert.deepEqual(requests.slice(pending ? 2 : 0), Array(3).fill({ type: 'spectrum_observatory/snapshot', view: 'summary' }));
  if (pending) console.log('PASS: v0.16.0 fallback returned to scoped requests and respected both opt-outs');
  console.log('PASS: installed panel showed signal loss and recovery without a false comparison');
});
