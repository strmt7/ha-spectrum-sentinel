import assert from 'node:assert/strict';
import { test } from 'node:test';
import { Connection, ERR_CONNECTION_LOST } from 'home-assistant-js-websocket';
import { adminViewer, empty, exportFile, exportRise } from './fixtures.mjs';
import { dom, mount, stalledPanel, tick } from './harness.mjs';

const snapshot = { ...empty, recent_rises: [exportRise] };
const file = { ...exportFile, exported_at: empty.at + 1, context_review: { at_detection: [], at_export: [] } };

function downloads() {
  const created = [], revoked = [];
  dom.window.URL.createObjectURL = blob => 'blob:file-' + created.push(blob);
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  return { created, revoked };
}

// Use the same sendMessagePromise path as hass.callWS. No browser, network,
// credentials or automatic reconnects. Let the client produce its own error.
function localConnection() {
  const sent = [];
  const socket = Object.assign(new EventTarget(), {
    OPEN: 1, readyState: 1,
    send(text) { sent.push(JSON.parse(text)); },
    close() {
      this.readyState = 3;
      this.dispatchEvent(new Event('close'));
    },
  });
  const connection = new Connection(socket, {});
  const reply = result => {
    const data = JSON.stringify({ type: 'result', id: sent.at(-1).id, success: true, result });
    socket.dispatchEvent(new MessageEvent('message', { data }));
  };
  return { connection, sent, reply };
}

for (const disconnectFirst of [false, true]) {
  test('review refresh with the HA client when disconnect arrives ' +
    (disconnectFirst ? 'before' : 'after') + ' the rejection', async t => {
    const { connection, sent, reply } = localConnection();
    const { root, setViewer } = mount(t, request => connection.sendMessagePromise(request), connection, false, 'events');
    const { created, revoked } = downloads();
    const get = id => root.getElementById(id);
    reply(snapshot);
    await tick();
    root.querySelector('.prepare-evidence').click();
    reply(file);
    await tick();
    const save = get('evidence-save');
    assert.equal(save.href, 'blob:file-1');
    const prepared = get('evidence-prepared').textContent;
    get('review-refresh').click();
    assert.equal(sent.length, 3);
    assert.equal(sent[2].evidence_id, exportRise.evidence_id);
    connection.close();
    if (disconnectFirst) setViewer(adminViewer, false);
    await tick();
    if (!disconnectFirst) {
      assert.equal(get('evidence-save'), save);
      assert.equal(save.getAttribute('href'), 'blob:file-1');
      assert.equal(get('evidence-prepared').textContent, prepared);
      assert.match(get('evidence-message').textContent, /earlier file/);
      assert.equal(root.activeElement, get('review-refresh'));
      assert.deepEqual(revoked, []);
      setViewer(adminViewer, false);
    }
    assert.equal(created.length, 1);
    assert.deepEqual(revoked, ['blob:file-1']);
    assert.ok(!save.isConnected && !save.hasAttribute('href') && !save.hasAttribute('download'));
    assert.equal(get('context-review').childElementCount, 0);
    assert.equal(get('evidence-status').textContent, '');
    assert.equal(root.activeElement, get('signal-status'));
    assert.equal(sent.length, 3);
  });
}

test('connection errors keep the earlier file while an explicit denial takes priority', async t => {
  const { root, calls } = stalledPanel(t, 'events');
  const { revoked } = downloads();
  const get = id => root.getElementById(id);
  calls[0].resolve(snapshot);
  await tick();
  const open = root.querySelector('.prepare-evidence');
  open.click();
  calls.at(-1).resolve(file);
  await tick();
  for (const reason of [ERR_CONNECTION_LOST, { code: 'connection_lost' }]) {
    get('review-refresh').click();
    calls.at(-1).reject(reason);
    await tick();
    assert.equal(get('evidence-save').href, 'blob:file-1');
    assert.deepEqual(revoked, []);
  }
  get('review-refresh').click();
  calls.at(-1).reject({ code: 'unauthorized', error: { code: ERR_CONNECTION_LOST } });
  await tick();
  assert.deepEqual(revoked, ['blob:file-1']);
  assert.ok(get('evidence-save').hidden);
  assert.match(get('evidence-status').textContent, /administrators/);
  assert.equal(root.activeElement, open);
});

test('a late refresh cannot change a newly prepared file after switching administrators', async t => {
  const { root, calls, setViewer, deadlines } = stalledPanel(t, 'events');
  const { created, revoked } = downloads();
  const get = id => root.getElementById(id);
  calls[0].resolve(snapshot);
  await tick();
  root.querySelector('.prepare-evidence').click();
  calls[1].resolve(file);
  await tick();
  get('review-refresh').click();
  const prior = calls[2];
  setViewer({ id: 'next-admin', is_admin: true }, true, { connection: {} });
  assert.equal(deadlines.size, 1);
  assert.deepEqual(revoked, ['blob:file-1']);
  assert.ok(get('evidence-save').hidden);
  assert.equal(get('context-review').textContent, '');
  calls[3].resolve(snapshot);
  await tick();
  root.querySelector('.prepare-evidence').click();
  calls[4].resolve({ ...file, exported_at: empty.at + 4 });
  await tick();
  const save = get('evidence-save');
  const prepared = get('evidence-prepared').textContent;
  prior.resolve(file);
  await tick();
  assert.equal(created.length, 2);
  assert.equal(get('evidence-save'), save);
  assert.equal(save.href, 'blob:file-2');
  assert.equal(get('evidence-prepared').textContent, prepared);
  assert.equal(deadlines.size, 0);
  get('review-close').click();
  assert.deepEqual(revoked, ['blob:file-1', 'blob:file-2']);
});

test('a late denial retires only the file still owned by that request', async t => {
  const { root, calls, expire } = stalledPanel(t, 'events');
  const { revoked } = downloads();
  const get = id => root.getElementById(id);
  calls[0].resolve(snapshot);
  await tick();
  const open = root.querySelector('.prepare-evidence');
  for (const [code, message] of [
    ['unauthorized', /administrators/], ['not_found', /no longer available/], ['not_loaded', /unavailable/],
  ]) {
    open.click();
    calls.at(-1).resolve(file);
    await tick();
    const save = get('evidence-save');
    const url = save.getAttribute('href');
    get('review-refresh').click();
    expire();
    assert.equal(save.getAttribute('href'), url);
    assert.ok(!revoked.includes(url));
    calls.at(-1).reject({ code });
    await tick();
    assert.equal(revoked.at(-1), url);
    assert.equal(save.hasAttribute('href'), false);
    assert.equal(get('context-review').childElementCount, 0);
    assert.match(get('evidence-status').textContent, message);
    assert.equal(root.activeElement, open);
  }
  open.click();
  calls.at(-1).resolve(file);
  await tick();
  get('review-refresh').click();
  const prior = calls.at(-1);
  expire();
  get('review-refresh').click();
  calls.at(-1).resolve({ ...file, exported_at: empty.at + 2 });
  await tick();
  prior.reject({ code: 'not_found' });
  await tick();
  assert.equal(get('evidence-save').getAttribute('href'), 'blob:file-5');
  assert.deepEqual(revoked, ['blob:file-1', 'blob:file-2', 'blob:file-3', 'blob:file-4']);
  assert.equal(get('evidence-message').textContent, '');
});

// Runtime.export_rise returns the recorded measurement separately from
// related reports. New reports may arrive after the measurement.
const recorded = {
  source: exportRise.source, measured_at: empty.at, received_at: empty.at + .5,
  frequency_hz: exportRise.frequency_hz, rise_db: 24, power_db: -43, baseline_db: -67,
  hot_start_hz: exportRise.frequency_hz, hot_end_hz: exportRise.frequency_hz + 10000,
  step_hz: 10000, unit: 'dBFS', held_frames: 3, receiver_coverage: 'reporting',
  capture_mode: null, capture_seconds: null, report_interval_s: null, missing_windows: null,
};
const row = { ...exportRise, ...recorded };

test('a matching event ID cannot substitute different recorded measurements in a file', async t => {
  const { root, calls } = stalledPanel(t, 'events');
  const { created } = downloads();
  calls[0].resolve({ ...snapshot, recent_rises: [row] });
  await tick();
  const open = root.querySelector('.prepare-evidence');
  const changed = {
    received_at: empty.at, power_db: -44, baseline_db: -68, unit: 'dBm', step_hz: 5000,
    hot_start_hz: recorded.hot_start_hz - 10000, hot_end_hz: recorded.hot_start_hz,
    held_frames: 2, receiver_coverage: 'fault', capture_mode: 'continuous',
    capture_seconds: .5, report_interval_s: 2, missing_windows: 0,
  };
  for (const [key, value] of Object.entries(changed)) {
    open.click();
    calls.at(-1).resolve({ ...file, rise: { ...recorded, [key]: value } });
    await tick();
    assert.equal(created.length, 0, key);
    assert.match(root.getElementById('evidence-status').textContent, /Could not prepare JSON/, key);
  }
  const missing = { ...recorded };
  delete missing.missing_windows;
  open.click();
  calls.at(-1).resolve({ ...file, rise: missing });
  await tick();
  assert.equal(created.length, 0);
  open.click();
  calls.at(-1).resolve({ ...file, rise: recorded });
  await tick();
  assert.equal(created.length, 1);
});

test('changing related reports keeps a review but corrected event data retires it during a refresh', async t => {
  const { root, calls, poll } = stalledPanel(t, 'events');
  const { created, revoked } = downloads();
  const get = id => root.getElementById(id);
  calls[0].resolve({ ...snapshot, recent_rises: [row] });
  await tick();
  root.querySelector('.prepare-evidence').click();
  calls[1].resolve({ ...file, rise: recorded });
  await tick();
  const save = get('evidence-save');
  get('review-refresh').click();
  const pending = calls[2];
  poll();
  const report = { id: 'later', medium: 'FSK', measured_at: empty.at, window_s: 1, metrics: {} };
  calls[3].resolve({ ...snapshot, recent_rises: [{ ...row, radio_context: [report] }] });
  await tick();
  assert.equal(get('evidence-save'), save);
  assert.deepEqual(revoked, []);
  poll();
  calls[4].resolve({ ...snapshot, recent_rises: [{ ...row, power_db: -44, baseline_db: -68 }] });
  await tick();
  assert.deepEqual(revoked, ['blob:file-1']);
  assert.equal(get('context-review').textContent, '');
  assert.equal(root.activeElement, get('rises-table'));
  pending.resolve({ ...file, rise: recorded });
  await tick();
  assert.equal(created.length, 1);
  assert.equal(get('evidence-save').hidden, true);
});
