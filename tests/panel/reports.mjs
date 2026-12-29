import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { dbReport, empty, pathView, powerPath, signalPair } from './fixtures.mjs';
import { controlTimers, dom, mount, tick } from './harness.mjs';

function press(target, key, options) {
  const event = new dom.window.KeyboardEvent('keydown', { bubbles: true, cancelable: true, key, ...options });
  target.dispatchEvent(event);
  return event.defaultPrevented;
}

function search(input, text) {
  input.focus();
  input.value = text;
  input.dispatchEvent(new dom.window.Event('input'));
}

test('a typed signal matches only a reported end of the selected Matter channel range', async t => {
  // Use the same public projection as the native Core replay. Each input has one endpoint.
  const file = new URL('../../docs/evidence/matter-replay/profiles-with-roles.json', import.meta.url);
  const profiles = JSON.parse(readFileSync(file, 'utf8'));
  const pairs = profiles.flatMap(({ available, attributes, count }) => {
    const channel = attributes['0/54/3'], signal = attributes['0/54/4'];
    return available && Number.isInteger(channel) && Number.isInteger(signal)
      ? Array(count).fill({ channel, signal }) : [];
  });
  assert.equal(pairs.length, 26);
  const channels = [...new Set(pairs.map(p => p.channel))].sort((a, b) => a - b);
  assert.deepEqual(channels, [1, 3, 6, 10, 11]);
  const levels = pairs.map(p => p.signal);
  const ranges = channels.map(ch => {
    const values = pairs.filter(p => p.channel === ch).map(p => p.signal);
    return [ch, values.length, Math.min(...values), Math.max(...values)];
  });
  const wifi = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter_wifi', state: 'reported',
    source: 'Matter server 1', channels, channel_reports: pairs.length, rssi_reports: pairs.length,
    channel_nodes: ranges.map(([ch, count]) => [ch, count]), channel_rssi_dbm: ranges,
    rssi_dbm: [Math.min(...levels), Math.max(...levels)] };
  const timers = controlTimers(t);
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: pathView(wifi) }), {}, false, 'sources');
  await tick();
  const field = root.getElementById('path-filter'), table = root.getElementById('paths-table');
  for (const [channel, , low, high] of ranges) {
    for (const level of new Set(levels)) {
      const query = 'channel ' + channel + ' ' + level + ' dBm';
      search(field, query);
      assert.equal(!table.hidden, level === low || level === high, query);
    }
  }
  search(field, '−45dBm Matter server 1 channel 6');
  assert.ok(!table.hidden);
  assert.equal(requests.length, 1);
  for (const groups of [[], undefined, ranges]) {
    wifi.channel_rssi_dbm = groups;
    await timers.advance(1);
    assert.equal(!table.hidden, groups === ranges);
    assert.equal(root.getElementById('path-count').textContent.includes('Remove the dBm value'), groups !== ranges);
    assert.equal(root.activeElement, field);
  }
  for (const query of ['channel 12 -45 dBm', 'Matter server 2 channel 6 -45 dBm']) {
    search(field, query);
    assert.equal(root.getElementById('path-count').textContent, 'No results. Try a different search.');
  }
});

test('typed readings keep units, sign, decimal precision and source numbers separate', async t => {
  const scanner = { kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'reported',
    source: 'BLE scanner 1', selected_age_s: 2, selected_dbm: -65.25, cached_tx_dbm: -71 };
  const paths = pathView(signalPair(1, -65, -71), dbReport(2, 10), dbReport(3, -10),
    signalPair(4, 0, -30), dbReport(5, 1.25e-8), scanner);
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }), {}, false, 'sources');
  await tick();
  const field = root.getElementById('path-filter');
  const results = term => {
    search(field, term);
    return [...root.querySelectorAll('#coverage-rows tr:not([hidden])')].map(tr => tr.cells[0].firstChild.textContent);
  };
  assert.deepEqual(results('-65 dBm'), ['HA signal 1']);
  assert.deepEqual(results('-6 dBm'), []);
  assert.deepEqual(results('65 dBm'), []);
  assert.deepEqual(results('10 dB'), ['HA signal 2']);
  assert.deepEqual(results('−10dB'), ['HA signal 3']);
  assert.deepEqual(results('HA signal 4 0 dBm'), ['HA signal 4']);
  assert.deepEqual(results('1.25e-8 dB'), ['HA signal 5']);
  assert.deepEqual(results('1e-999 dBm'), []);
  assert.deepEqual(results('< 1e309 dBm'), []);
  assert.deepEqual(results('HA signal 2 dB'), ['HA signal 2']);
  assert.deepEqual(results('scanner 1 dBm'), ['BLE scanner 1']);
  assert.deepEqual(results('scanner 1 −65,25 DBM'), ['BLE scanner 1']);
  assert.deepEqual(results('-71 dBm'), []);
  assert.deepEqual(results('-65 dBm < -30 dBm'), []);
  assert.equal(field.getAttribute('aria-invalid'), 'true');
  assert.equal(requests.length, 1);
});

test('a controller number cannot come from a channel, message count or relay name', async t => {
  const mesh = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zwave', state: 'reported',
    background_dbm: [[0, -89], [1, -92]], background_status: [[2, 'saturated']], rx: 12 };
  const rows = [1, 2].map(n => ({ ...mesh, source: 'Controller ' + n }));
  const { root, requests } = mount(t, () => ({ ...empty,
    receiver_paths: pathView(...rows, powerPath('Controller 1 backup', 1)) }), {}, false, 'sources');
  await tick();
  const field = root.getElementById('path-filter');
  const results = term => {
    search(field, term);
    return [...root.querySelectorAll('#coverage-rows tr:not([hidden])')].map(tr => tr.cells[0].firstChild.textContent);
  };
  assert.deepEqual(results('controller'), ['Controller 1', 'Controller 2', 'Controller 1 backup']);
  assert.deepEqual(results('Controller 1'), ['Controller 1']);
  assert.deepEqual(results('channel 1 CONTROLLER 2'), ['Controller 2']);
  assert.deepEqual(results('Controller 1 channel 0'), ['Controller 1']);
  assert.deepEqual(results('Controller 1 channel 3'), []);
  assert.deepEqual(results('Controller 1 Controller 2'), []);
  assert.equal(field.getAttribute('aria-invalid'), 'true');
  assert.match(root.getElementById('path-count').textContent, /one controller or Matter server/);
  assert.deepEqual(results('Controller 2 unavailable'), []);
  assert.ok(!field.hasAttribute('aria-invalid'));
  assert.equal(requests.length, 1);
});

test('numbered Matter searches keep the chosen server through a refresh and old multi-server reports', async t => {
  const timers = controlTimers(t);
  const mesh = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter_wifi', state: 'reported',
    channels: [11], channel_reports: 2, rssi_dbm: [-81, -52], rssi_reports: 2,
    channel_rssi_dbm: [[11, 2, -81, -52]] };
  const first = { ...mesh, source: 'Matter server 1' };
  const second = { ...mesh, source: 'Matter server 2' };
  const thread = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter_thread', state: 'reported',
    source: second.source, channels: [11], channel_reports: 2 };
  let paths = pathView(first, second, thread);
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }), {}, false, 'sources');
  await tick();
  const field = root.getElementById('path-filter');
  const rows = () => [...root.querySelectorAll('#coverage-rows tr:not([hidden])')];
  search(field, 'Matter server 1');
  assert.deepEqual(rows().map(tr => tr.cells[0].firstChild.textContent), ['Matter server 1']);
  search(field, 'channel 11 Matter server 2');
  assert.deepEqual(rows().map(tr => tr.cells[0].firstChild.textContent), ['Matter server 2', 'Matter server 2']);
  search(field, 'Wi-Fi Matter  SERVER 2 < -70 dBm channel 11');
  assert.deepEqual(rows().map(tr => tr.cells[0].firstChild.textContent), ['Matter server 2']);
  paths = pathView(first);
  await timers.advance(1);
  assert.equal(rows().length, 0);
  assert.equal(root.activeElement, field);
  paths = pathView(second, first);
  await timers.advance(1);
  assert.deepEqual(rows().map(tr => tr.cells[0].firstChild.textContent), ['Matter server 2']);
  assert.equal(requests.length, 3);
});

test('a channel search marks only its bar and explains unpaired Wi-Fi signals across refreshes', async t => {
  const timers = controlTimers(t);
  const wifi = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter_wifi', state: 'reported',
    source: 'Matter server 1', channels: [1, 11], channel_nodes: [[1, 2], [11, 1]], channel_reports: 3,
    rssi_dbm: [-81, -52], rssi_reports: 2 };
  const thread = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter_thread', state: 'reported',
    source: 'Matter server 1', channels: [11, 12], channel_nodes: [[11, 1], [12, 1]], channel_reports: 2 };
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: pathView(wifi, thread) }), {}, false, 'sources');
  await tick();
  const field = root.getElementById('path-filter');
  const note = root.getElementById('paths-note');
  const hits = () => [...root.querySelectorAll('[data-channel-match]')].map(bar => bar.firstElementChild.textContent);
  search(field, 'channel 11');
  assert.deepEqual(hits(), ['Channel 11', 'Channel 11']);
  assert.match(note.textContent, /overall Wi-Fi signal/);
  search(field, 'Wi-Fi channel 1');
  assert.deepEqual(hits(), ['Channel 1']);
  assert.match(note.textContent, /No separate signal reading for channel 1\./);
  const mark = root.querySelector('[data-channel-match]');
  await timers.advance(1);
  assert.equal(root.querySelector('[data-channel-match]'), mark);
  search(field, 'channel 1 < -70 dBm');
  assert.deepEqual(hits(), []);
  assert.ok(root.getElementById('paths-table').hidden);
  wifi.channel_rssi_dbm = [[1, 2, -81, -52]];
  await timers.advance(1);
  assert.deepEqual(hits(), ['Channel 1']);
  assert.doesNotMatch(note.textContent, /No separate|overall Wi-Fi/);
  assert.match(note.textContent, /update at different times/);
  search(field, 'channel 11');
  assert.deepEqual(hits(), ['Channel 11', 'Channel 11']);
  assert.match(root.querySelector('[data-channel-match]').textContent, /No matching signal reading/);
  search(field, '');
  assert.deepEqual(hits(), []);
  search(field, 'channel 12');
  assert.deepEqual(hits(), ['Channel 12']);
  thread.channels = [11];
  delete thread.channel_nodes;
  await timers.advance(1);
  assert.deepEqual(hits(), []);
  assert.equal(root.activeElement, field);
  assert.equal(requests.length, 4);
});

test('text search reads a report once and indexes the replacement even when its alias stays the same', async t => {
  const timers = controlTimers(t);
  const row = { kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'reported',
    source: 'BLE scanner 1', scanner_type: 'usb', selected_dbm: -69, selected_age_s: 2 };
  const data = { ...empty, ble: { state: 'fresh', count: 1, scanners: 1 }, receiver_paths: pathView(row) };
  const { root, requests } = mount(t, () => data, {}, false, 'sources');
  await tick();
  const input = root.getElementById('path-filter');
  const table = root.getElementById('paths-table');
  const field = table.querySelector('.scanner-details dt');
  const read = Object.getOwnPropertyDescriptor(dom.window.Node.prototype, 'textContent').get;
  let reads = 0;
  Object.defineProperty(field, 'textContent', {
    configurable: true, get() { reads++; return read.call(this); },
  });
  search(input, '< -65 dBm');
  assert.equal(reads, 0);
  for (const term of ['u', 'us', 'usb', 'usb -69', '', 'USB']) {
    search(input, term);
    assert.ok(!table.hidden, term);
  }
  assert.equal(reads, 1);
  assert.equal(requests.length, 1);
  Object.assign(row, { scanner_type: 'uart', selected_dbm: -53 });
  await timers.advance(1);
  assert.ok(table.hidden);
  search(input, '-69');
  assert.ok(table.hidden);
  search(input, 'uart -53');
  assert.ok(!table.hidden);
  assert.equal(requests.length, 2);
});

test('a search survives an empty update and applies to returning reports without moving focus', async t => {
  const timers = controlTimers(t);
  const wifi = { kind: 'wifi_cache', scope: 'core', state: 'reported' };
  let paths = pathView(wifi, ...Array.from({ length: 100 }, (_, i) => powerPath('Loft ' + i, 1)));
  const { root, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  get('tab-sources').click();
  const input = get('path-filter');
  const group = get('path-groups').querySelector('[value="Spectrum"]');
  const table = get('paths-table');
  group.click();
  search(input, 'lof');
  assert.equal(get('path-count').textContent, '100 of 101 entries');
  paths = pathView();
  await timers.advance(1);
  assert.equal(input.value, 'lof');
  assert.ok(group.checked && !group.closest('[hidden]'));
  assert.equal(group.getAttribute('aria-label'), 'Spectrum, 0 entries');
  assert.ok(table.hidden && get('paths-empty').hidden);
  assert.equal(get('coverage-rows').childElementCount, 0);
  assert.equal(root.activeElement, input);
  search(input, 'loft');
  assert.match(get('path-count').textContent, /No entries yet/);
  assert.equal(press(input, 'Enter'), false);
  paths = pathView(wifi);
  await timers.advance(1);
  assert.equal(input.value, 'loft');
  assert.match(get('path-count').textContent, /No results/);
  assert.equal(press(input, 'Enter'), false);
  paths = pathView(wifi, powerPath('Loft', 1));
  await timers.advance(1);
  assert.equal(root.activeElement, input);
  assert.equal(get('path-count').textContent, '1 of 2 entries');
  assert.match(table.querySelector('tbody tr:not([hidden])').textContent, /Loft/);
  table.focus();
  paths = pathView();
  await timers.advance(1);
  assert.equal(root.activeElement, input);
  setViewer({ id: 'guest', is_admin: false });
  assert.ok(get('path-tools').hidden && !group.checked);
  assert.equal(input.value, '');
});

test('a reader can start typing during a gap and leave the search waiting for new reports', async t => {
  const timers = controlTimers(t);
  let paths = pathView(powerPath('Loft', 1));
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  get('tab-sources').click();
  const input = get('path-filter');
  input.focus();
  paths = pathView();
  await timers.advance(1);
  assert.equal(root.activeElement, input);
  assert.ok(!input.closest('[hidden]'));
  search(input, 'Loft');
  get('refresh').focus();
  await timers.advance(1);
  assert.equal(input.value, 'Loft');
  get('path-clear').click();
  assert.equal(root.activeElement, input);
  assert.equal(input.value, '');
  get('refresh').focus();
  await timers.advance(1);
  assert.ok(get('path-tools').hidden);
  assert.ok(!get('paths-empty').hidden);
});

test('a category alone survives a valid gap but unreadable reports and disconnects clear searches', async t => {
  const timers = controlTimers(t);
  const reports = pathView({ kind: 'wifi_cache', scope: 'core', state: 'reported' }, powerPath('Loft', 1));
  let paths = reports;
  const { root } = mount(t, () => {
    if (!paths) throw Error('disconnected');
    return { ...empty, receiver_paths: paths };
  });
  await tick();
  const get = id => root.getElementById(id);
  get('tab-sources').click();
  const group = get('path-groups').querySelector('[value="Spectrum"]');
  const input = get('path-filter');
  for (const invalid of [pathView(null), null]) {
    group.click();
    group.focus();
    paths = pathView();
    await timers.advance(1);
    assert.ok(group.checked && !group.disabled && !group.closest('[hidden]'));
    assert.equal(root.activeElement, group);
    search(input, 'loft');
    paths = invalid;
    await timers.advance(1);
    assert.equal(input.value, '');
    assert.ok(get('path-tools').hidden && !group.checked);
    assert.equal(root.activeElement, get('paths-empty'));
    paths = reports;
    get('refresh').click();
    await tick();
    assert.equal(root.activeElement, get('paths-table'));
  }
});

test('Enter and Escape move between the report search and its first results without another request', async t => {
  const paths = pathView(powerPath('Loft', 1), powerPath('West loft', 2));
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  get('tab-sources').click();
  const input = get('path-filter');
  const table = get('paths-table');
  search(input, 'loft');
  table.scrollTop = 90;
  const reserved = [{ isComposing: true }, { repeat: true }, { metaKey: true }, { ctrlKey: true },
    { shiftKey: true }, { altKey: true }];
  for (const options of reserved) assert.equal(press(input, 'Enter', options), false);
  assert.equal(root.activeElement, input);
  assert.ok(press(input, 'Enter'));
  assert.equal(root.activeElement, table);
  assert.equal(table.scrollTop, 0);
  for (const options of reserved) assert.equal(press(table, 'Escape', options), false);
  assert.equal(root.activeElement, table);
  assert.ok(press(table, 'Escape'));
  assert.equal(root.activeElement, input);
  assert.equal(press(input, 'Escape', { repeat: true }), false);
  assert.equal(input.value, 'loft');
  assert.ok(press(input, 'Enter'));
  input.focus();
  table.focus();
  assert.equal(press(table, 'Escape'), false);
  input.focus();
  assert.ok(press(input, 'Escape'));
  assert.equal(input.value, '');
  assert.equal(requests.length, 1);
});

test('a confirmed loss of every scanner breaks number continuity even without revision labels', async t => {
  const timers = controlTimers(t);
  const row = { kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'no_selected',
    source: 'BLE scanner 1', scanner_type: 'usb' };
  const one = { state: 'fresh', count: 0, scanners: 1 };
  const none = { state: 'no_scanner', scanners: 0 };
  const data = { ...empty, ble: one, receiver_paths: pathView(row) };
  const { root, setViewer } = mount(t, () => data, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const input = get('path-filter');
  const notice = get('scanner-search-change');
  const update = async (ble, ...rows) => {
    data.ble = ble;
    data.receiver_paths = pathView(...rows);
    await timers.advance(1);
  };
  search(input, 'scanner 1');
  for (const [ble, ...rows] of [[one], [{ state: 'stale', scanners: 0 }],
    [{ state: 'no_scanner' }], [{ ...none, scanners: 1 }], [none, row]]) {
    await update(ble, ...rows);
    await update(one, row);
    assert.equal(notice.textContent, '');
    assert.equal(input.value, 'scanner 1');
  }
  await update(none);
  assert.equal(notice.textContent, '');
  assert.ok(get('scanner-review-open').hidden);
  await update(one, row);
  assert.match(notice.textContent, /Scanner 1 may now refer to another adapter/);
  assert.equal(root.activeElement, input);
  get('scanner-search-dismiss').click();
  await update(one, row);
  assert.equal(notice.textContent, '');
  await update(none, { kind: 'ble_cache', scope: 'ha', state: 'no_scanner' });
  await update(one, row);
  assert.match(notice.textContent, /Scanner 1 may now/);
  setViewer({ id: 'another-admin', is_admin: true });
  await tick();
  assert.equal(input.value, '');
  assert.equal(notice.textContent, '');
  search(input, 'scanner 1');
  assert.equal(notice.textContent, '');
});

test('receiver paths distinguish checked inventory, empty cache, unknown radio medium and stale RF', async t => {
  const alias = '<img src=x onerror=alert(1)>';
  const paths = pathView(
    { kind: 'wifi_inventory', scope: 'core', source: null, state: 'reported', at: empty.at - 4, basis: 'check' },
    { kind: 'wifi_cache', scope: 'core', source: null, state: 'no_recent', at: empty.at, basis: 'check', method: 'nl80211' },
    { kind: 'radio_metrics', scope: 'relay', source: alias, state: 'reported', at: empty.at - 1, basis: 'sample', medium: 'example-fsk' },
    { kind: 'rf_power', scope: 'relay', source: alias, state: 'stale', at: empty.at - 90, basis: 'sample', start_hz: 90e6, end_hz: 91e6, unit: 'dBFS' },
  );
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const table = root.querySelector('#paths-table');
  assert.equal(table.hidden, false);
  assert.equal(table.getAttribute('tabindex'), '0');
  assert.equal(table.getAttribute('role'), 'region');
  const rows = [...root.querySelectorAll('#coverage-rows tr')];
  assert.equal(rows.length, 4);
  assert.match(rows[0].textContent, /Wi-Fi driver inventory.*Reported.*Checked.*4 s ago/);
  assert.match(rows[1].textContent, /Wi-Fi cache.*Linux kernel.*No recent records/);
  assert.match(rows[2].textContent, /<img.*Radio readings.*example-fsk.*Measured/);
  assert.match(rows[3].textContent, /<img.*Fixed-band RF power.*Stale/);
  assert.doesNotMatch(rows[3].textContent, /MHz|dBFS/);
  assert.equal(table.querySelectorAll('img').length, 0);
  assert.equal(root.querySelector('#rf-body').hidden, true);
});

test('View signal sensors returns to Overview or restores a displaced source search first', async t => {
  const paths = pathView(signalPair(1, -64, -71), { kind: 'wifi_cache', scope: 'core', state: 'disabled' },
    { kind: 'wifi_interface', scope: 'core', state: 'waiting' });
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  const visible = () => [...get('coverage-rows').children].filter(row => !row.hidden);
  const action = get('go-sources');
  const input = get('path-filter');
  assert.equal(get('path-count').textContent, '3 entries');
  assert.equal(get('path-groups').querySelector(':checked').getAttribute('aria-label'), 'All, 3 entries');
  assert.match(get('paths-note').textContent, /Sensors can repeat old values/);
  assert.doesNotMatch(get('paths-note').textContent, /“Up”|Mesh readings/);
  for (const [query, escape] of [['', true], ['Wi-Fi', true], ['Wi-Fi', false]]) {
    if (query) {
      get('tab-sources').click();
      search(input, query);
      assert.equal(visible().length, 2);
      get('tab-overview').click();
    }
    action.click();
    assert.equal(get('path-groups').querySelector(':checked').value, 'Sensors');
    assert.equal(get('path-count').textContent, '1 of 3 entries');
    assert.equal(input.value, '');
    assert.equal(root.activeElement, get('paths-table'));
    assert.deepEqual(visible().map(row => row.dataset.currentSignal), ['HA signal 1']);
    if (escape) assert.ok(press(get('paths-table'), 'Escape'));
    if (escape && query) {
      assert.equal(root.activeElement, input);
      assert.equal(input.value, query);
      assert.equal(visible().length, 2);
    }
    if (!escape || query) get('coverage-title').nextElementSibling.click();
    assert.equal(root.activeElement, action);
    assert.equal(get('page-overview').hidden, false);
    assert.equal(get('path-groups').querySelector(':checked').value, '');
    assert.equal(input.value, query);
    assert.equal(visible().length, query ? 2 : 3);
  }
  assert.equal(requests.length, 1);
});

test('source status explains only the interface counts and saved mesh readings on screen', async t => {
  const timers = controlTimers(t);
  const row = { kind: 'wifi_interface', scope: 'core', state: 'reported', counts: { up: 0, down: 0, unknown: 0 } };
  const mesh = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zigbee', state: 'reported',
    loaded: 1, eligible: 1, coverage: 'complete', rssi_dbm: [-75, -60] };
  let paths = pathView(row, mesh);
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const note = root.getElementById('paths-note');
  assert.match(note.textContent, /“Up”/);
  assert.match(note.textContent, /Mesh readings/);
  paths = pathView({ ...row, counts: { up: 1 } }, { ...mesh, state: 'disabled' });
  await timers.advance(1);
  assert.equal(note.hidden, true);
  assert.equal(note.textContent, '');
  assert.equal(root.getElementById('path-count').textContent, '2 entries');
});

test('receiver filter matches displayed fields across polls and never requests data', async t => {
  const timers = controlTimers(t);
  const wifi = { kind: 'wifi_cache', scope: 'core', state: 'reported', method: 'nl80211' };
  const failed = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zigbee', state: 'reported',
    loaded: 1, eligible: 2, coverage: 'partial', rssi_dbm: [-75, -60], entry_states: [['setup_error', 1]] };
  let paths = pathView(wifi, failed, powerPath('Shed', 1));
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  get('tab-sources').click();
  const input = get('path-filter');
  const table = get('paths-table');
  const count = get('path-count');
  const search = text => {
    input.value = text;
    input.dispatchEvent(new dom.window.Event('input'));
  };
  const visible = () => [...get('coverage-rows').children].filter(row => !row.hidden);
  input.focus();
  assert.equal(count.textContent, '3 entries');
  assert.equal(count.getAttribute('role'), 'status');
  assert.equal(count.getAttribute('aria-atomic'), 'true');
  table.scrollTop = 73;
  for (const [query, match] of [['  WIFI  Linux ', /Wi-Fi cache/], ['failed ZHA -75', /Zigbee/], ['shed', /Shed/]]) {
    search(query);
    assert.equal(count.textContent, '1 of 3 entries');
    assert.match(visible()[0].textContent, match);
    assert.equal(get('paths-note').hidden, !query.includes('ZHA'));
    assert.equal(table.scrollTop, 0);
  }
  search('Devices & services');
  assert.equal(count.textContent, 'No results. Try a different search.');
  assert.equal(get('paths-note').textContent, '');
  assert.equal(table.hidden, true);
  assert.equal(get('paths-empty').hidden, true);
  assert.equal(requests.length, 1);
  search('ZHA');
  await timers.advance(1);
  assert.equal(root.activeElement, input);
  assert.equal(visible().length, 1);
  assert.equal(input.value, 'ZHA');
  table.focus();
  paths = pathView(wifi);
  await timers.advance(1);
  assert.equal(table.hidden, true);
  assert.equal(root.activeElement, input);
  assert.equal(input.value, 'ZHA');
  paths = pathView(wifi, failed);
  await timers.advance(1);
  assert.equal(count.textContent, '1 of 2 entries');
  assert.match(get('paths-note').textContent, /Mesh readings/);
  assert.equal(table.hidden, false);
  input.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.equal(input.value, '');
  assert.equal(visible().length, 2);
  assert.ok(get('path-clear').hidden);
  search('shed');
  get('path-clear').focus();
  get('path-clear').click();
  assert.equal(root.activeElement, input);
  assert.equal(input.value, '');
  search('private alias');
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(input.value, '');
  assert.equal(get('path-tools').hidden, true);
  assert.equal(count.textContent, '');
  assert.equal(get('coverage-rows').childElementCount, 0);
});

test('receiver type and search narrow the same rows and keep a missing type selected', async t => {
  const timers = controlTimers(t);
  const wifi = { kind: 'wifi_cache', scope: 'core', state: 'reported', method: 'nl80211' };
  const shed = powerPath('Shed', 1);
  let paths = pathView(wifi, shed, powerPath('Kitchen', 2));
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  get('tab-sources').click();
  const groups = get('path-groups');
  const spectrum = groups.querySelector('[value="Spectrum"]');
  assert.deepEqual([...groups.querySelectorAll('input:enabled')].map(input => input.value), ['', 'Wi-Fi', 'Spectrum']);
  const totals = () => [...groups.querySelectorAll('input:enabled')].map(input => input.parentElement.querySelector('span').textContent);
  assert.deepEqual(totals(), ['3','1','2']);
  assert.equal(spectrum.getAttribute('aria-label'), 'Spectrum, 2 entries');
  spectrum.click();
  assert.equal(get('path-count').textContent, '2 of 3 entries');
  const input = get('path-filter');
  input.value = 'shed';
  input.dispatchEvent(new dom.window.Event('input'));
  assert.equal(get('path-count').textContent, '1 of 3 entries');
  assert.deepEqual(totals(), ['1','0','1']);
  assert.match(root.querySelector('#coverage-rows tr:not([hidden])').textContent, /Shed/);
  groups.querySelector('[value="Wi-Fi"]').click();
  assert.equal(get('path-count').textContent, 'No results for Wi-Fi. Choose All to see 1 entry.');
  assert.ok(get('paths-table').hidden);
  assert.deepEqual(totals(), ['1','0','1']);
  groups.querySelector('input').click();
  assert.equal(input.value, 'shed');
  assert.equal(get('path-count').textContent, '1 of 3 entries');
  spectrum.click();
  assert.equal(requests.length, 1);
  input.value = '';
  input.dispatchEvent(new dom.window.Event('input'));
  paths = pathView(wifi);
  await timers.advance(1);
  assert.equal(get('path-count').textContent, 'No results for Spectrum. Choose All to see 1 entry.');
  assert.deepEqual(totals(), ['1','1','0']);
  assert.equal(spectrum.getAttribute('aria-label'), 'Spectrum, 0 entries');
  assert.ok(spectrum.checked && !spectrum.closest('[hidden]'));
  paths = pathView(wifi, shed);
  await timers.advance(1);
  assert.equal(get('path-count').textContent, '1 of 2 entries');
  assert.deepEqual(totals(), ['2','1','1']);
  assert.equal(spectrum.getAttribute('aria-label'), 'Spectrum, 1 entry');
  paths = pathView(wifi);
  await timers.advance(1);
  groups.querySelector('input').focus();
  groups.querySelector('input').click();
  assert.ok(groups.hidden && spectrum.disabled);
  assert.equal(root.activeElement, input);
  assert.equal(get('path-count').textContent, '1 entry');
  paths = pathView(wifi, shed);
  await timers.advance(1);
  spectrum.click();
  setViewer({ id: 'guest', is_admin: false });
  assert.ok(!spectrum.checked && get('path-tools').hidden);
  assert.ok([...groups.querySelectorAll('span')].every(badge => !badge.textContent));
  assert.equal(groups.querySelector('input[aria-label]'), null);
});

test('mesh shortcuts prefer a visible failure and forget a displaced search after an empty report', async t => {
  const timers = controlTimers(t);
  const a = {kind:'mesh_cache',scope:'ha_mesh',family:'zigbee',state:'not_loaded',entry_states:[['setup_error',1]]};
  const b = {...a,family:'matter'};
  const data = {...empty,receiver_paths:pathView(a,b)};
  const {root,dom} = mount(t, () => data);
  await tick();
  const get = id => root.getElementById(id);
  const search = get('path-filter');
  const restore = get('path-restore');
  const open = text => {
    search.value = text;
    search.dispatchEvent(new dom.window.Event('input'));
    get('tab-overview').click();
    get('mesh-entry-link').click();
  };
  open('Matter');
  assert.equal(search.value,'Matter');
  assert.ok(restore.hidden);
  open('no results');
  assert.ok(!restore.hidden);
  restore.focus();
  data.receiver_paths = pathView();
  await timers.advance(1);
  assert.ok(restore.hidden);
  assert.equal(root.activeElement,get('paths-empty'));
  data.receiver_paths = pathView(a,b);
  await timers.advance(1);
  assert.ok(restore.hidden);
  restore.click();
  assert.equal(search.value,'');
});

test('receiver paths clear on connection loss and return keyboard focus after a retry', async t => {
  const paths = pathView({ kind: 'ble_cache', scope: 'ha', source: null, state: 'no_scanner', at: empty.at, basis: 'check' });
  let fail = false;
  const { root } = mount(t, () => {
    if (fail) throw Error('disconnected');
    return { ...empty, receiver_paths: paths };
  });
  await tick();
  const table = root.querySelector('#paths-table');
  const status = root.querySelector('#paths-empty');
  assert.match(table.textContent, /No Bluetooth scanner in Home Assistant/);
  root.getElementById('tab-sources').click();
  table.focus();
  assert.equal(root.activeElement, table);
  fail = true;
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(table.hidden, true);
  assert.equal(root.querySelector('#coverage-rows').childElementCount, 0);
  assert.match(status.textContent, /unavailable/i);
  assert.equal(root.activeElement, status);
  fail = false;
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(table.hidden, false);
  assert.equal(root.activeElement, table);
});

test('receiver search opens only the radio sample with the same source, label, time and state', async t => {
  const timers = controlTimers(t);
  const sample = {id:'garden', medium:'sub-ghz', state:'fresh', measured_at:empty.at - 4, metrics:{rssi_dbm:-92}};
  const path = {kind:'radio_metrics', scope:'relay', source:sample.id, medium:sample.medium,
    state:'reported', basis:'sample', at:sample.measured_at};
  let rows = [null, {...path, kind:'unknown'}, {...path, source:'garden-east'}, path];
  let reports = [{...sample, id:'garden-east', metrics:{rssi_dbm:-77}}, sample];
  const {root, requests, setViewer} = mount(t, () => ({...empty, receiver_paths:pathView(...rows), radio_sources:reports}));
  await tick();
  const get = id => root.getElementById(id);
  const actions = () => [...get('coverage-rows').querySelectorAll('tr:not([hidden]) button[data-radio-key]')];
  get('tab-sources').click();
  assert.equal(get('coverage-rows').childElementCount, 2);
  assert.equal(actions().length, 2);
  const search = get('path-filter');
  search.value = 'garden-east sub-ghz −77 dBm';
  search.dispatchEvent(new dom.window.Event('input'));
  assert.equal(actions().length, 1);
  assert.equal(actions()[0].getAttribute('aria-label'), 'View readings for garden-east · sub-ghz');
  actions()[0].click();
  assert.equal(root.activeElement, get('radio-rows').firstElementChild);
  assert.match(root.activeElement.textContent, /RSSI -77 dBm/);
  assert.equal(search.value, 'garden-east sub-ghz −77 dBm');
  assert.equal(requests.length, 1);
  get('path-clear').click();
  const old = actions()[1];
  old.focus();
  rows = [path, rows[2]];
  await timers.advance(1);
  assert.equal(root.activeElement, actions()[0]);
  assert.equal(root.activeElement.textContent, 'garden');
  for (const change of [{at:path.at-1},{medium:'other'},{basis:'report'},{state:'stale'},
    {scope:'core'},{source:'unknown'},{kind:'rf_power'}]) {
    rows = [{...path,...change}];
    await timers.advance(1);
    assert.equal(actions().length, 0);
    assert.doesNotMatch(get('coverage-rows').textContent, /RSSI|dBm/);
    assert.equal(root.activeElement, get('paths-table'));
  }
  old.click();
  assert.equal(root.activeElement, get('paths-table'));
  rows = [path];
  reports = [{...sample,state:'stale'}];
  await timers.advance(1);
  assert.equal(actions().length, 0);
  reports = [sample];
  await timers.advance(1);
  actions()[0].focus();
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(actions().length, 0);
  assert.doesNotMatch(root.textContent, /garden|sub-ghz/);
});

test('radio search covers the displayed measurements and window without indexing age or expired values', async t => {
  const timers = controlTimers(t);
  const sample = {id:'office', medium:'relay', state:'fresh', measured_at:empty.at - 23,
    center_hz:868100001, bandwidth_hz:125000, window_s:2.25, metrics:{busy_pct:0,loss_pct:0.02,lqi:256}};
  let reports = [sample];
  const row = {kind:'radio_metrics', scope:'relay', source:sample.id, medium:sample.medium,
    state:'reported', basis:'sample', at:sample.measured_at};
  const {root, requests} = mount(t, () => ({...empty, receiver_paths:pathView(row), radio_sources:reports}));
  await tick();
  const facts = root.querySelector('.radio-facts');
  assert.match(facts.textContent, /868[.,]100001 MHz.*125 kHz wide.*Busy 0%.*Loss 0[.,]02%.*2[.,]25 s window/);
  assert.doesNotMatch(facts.textContent, /23 s|256/);
  const search = root.querySelector('#path-filter');
  const table = root.querySelector('#paths-table');
  for (const term of ['23 s', 'LQI', 'Busy 0% 125 kHz window']) {
    search.value = term;
    search.dispatchEvent(new dom.window.Event('input'));
    assert.equal(table.hidden, !term.startsWith('Busy'));
  }
  assert.equal(requests.length, 1);
  reports = [{...sample, state:'stale'}];
  await timers.advance(1);
  assert.ok(table.hidden);
  assert.equal(root.querySelector('.radio-facts'), null);
  assert.doesNotMatch(table.textContent, /MHz|kHz|Busy|Loss|window/);
});

test('receiver list distinguishes a valid empty table from unreadable rows while radio readings remain', async t => {
  const timers = controlTimers(t);
  let rows = [];
  const {root} = mount(t, () => ({...empty, receiver_paths:pathView(...rows),
    radio_sources:[{id:'desk',medium:'test',state:'fresh',measured_at:empty.at,metrics:{lqi:0}}]}));
  await tick();
  const status = root.querySelector('#paths-empty');
  assert.match(status.textContent, /No sources yet/);
  rows = [null, {kind:'unknown',scope:'core'}];
  await timers.advance(1);
  assert.match(status.textContent, /couldn’t read the source list/);
  assert.match(root.querySelector('#radio-rows').textContent, /desk.*LQI 0/);
  assert.ok(root.querySelector('#path-tools').hidden);
});

test('receiver paths do not treat an unknown schema as zero devices', async t => {
  const { root } = mount(t, () => ({ ...empty, receiver_paths: { version: 2, rows: [powerPath('unsupported', 4)] } }));
  await tick();
  assert.equal(root.querySelector('#paths-table').hidden, true);
  assert.equal(root.querySelector('#coverage-rows').childElementCount, 0);
  assert.match(root.querySelector('#paths-empty').textContent, /couldn’t read the source list.*Refresh/i);
});
