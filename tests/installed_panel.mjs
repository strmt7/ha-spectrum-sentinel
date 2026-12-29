// Input comes only from the isolated Marketplace fixture. Keep the actual
// WebSocket responses intact, including their snapshot scope and timestamps.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { adminViewer } from './panel/fixtures.mjs';
import { controlTimers, mount, tick } from './panel/harness.mjs';

const { panel_sha256, frames, pending, empty, bluetooth } = JSON.parse(readFileSync(0, 'utf8'));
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
