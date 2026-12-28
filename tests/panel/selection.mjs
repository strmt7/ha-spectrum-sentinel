import assert from 'node:assert/strict';
import { test } from 'node:test';
import { adminViewer, empty, live } from './fixtures.mjs';
import { controlTimers, dom, mount, stalledPanel, tick } from './harness.mjs';

function change(select, value) {
  select.value = value;
  select.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
}

const receivers = { ...live, sweep_sources: [{ id: 'wide', state: 'fresh' }] };
for (const [page, id, key, pin, reset] of [
  ['spectrum', 'receiver', 'source', 'sdr', 'receiver-auto'],
  ['surveys', 'sweep-source', 'sweep_source', 'wide', 'sweep-newest'],
]) {
  test(page + ' ignores hidden, duplicate and unavailable receiver changes', async t => {
    const { root, requests, setViewer } = mount(t, () => receivers);
    const get = name => root.getElementById(name);
    const select = get(id);
    await tick();
    change(select, pin);
    assert.equal(requests.length, 1);
    assert.equal(select.value, '');
    get('tab-' + page).click();
    await tick();
    assert.equal(requests.at(-1)[key], undefined);
    change(select, pin);
    await tick();
    assert.equal(requests.at(-1)[key], pin);
    const count = requests.length;
    const label = select.nextElementSibling.textContent;
    change(select, pin);
    change(select, 'removed');
    select.options[0].disabled = true;
    change(select, '');
    select.options[0].disabled = false;
    select.disabled = true;
    change(select, '');
    select.disabled = false;
    assert.ok(get(reset).hidden);
    get(reset).click();
    assert.equal(requests.length, count);
    assert.equal(select.value, pin);
    assert.equal(select.nextElementSibling.textContent, label);
    setViewer(adminViewer, false);
    change(select, '');
    setViewer(adminViewer);
    await tick();
    assert.equal(requests.at(-1)[key], pin);
    setViewer({ id: 'second', is_admin: true });
    change(select, pin);
    await tick();
    get('refresh').click();
    await tick();
    assert.equal(requests.at(-1)[key], undefined);
    assert.equal(select.value, '');
  });

  test(page + ' drops an expired change before it can queue a snapshot', async t => {
    let now = 0;
    t.mock.method(performance, 'now', () => now);
    const { poll } = controlTimers(t);
    const { root, requests } = mount(t, () => receivers, {}, false, page);
    await tick();
    now += 8001;
    change(root.getElementById(id), pin);
    assert.equal(requests.length, 1);
    assert.ok(root.getElementById('readings').hidden);
    poll();
    await tick();
    assert.equal(requests.at(-1)[key], undefined);
    assert.equal(root.getElementById(id).value, '');
  });
}

test('a queued survey choice survives a timeout without requesting live power', async t => {
  const { calls, requests, root, refresh, expire } = stalledPanel(t, 'surveys');
  calls[0].resolve(receivers);
  await tick();
  refresh.click();
  change(root.getElementById('sweep-source'), 'wide');
  assert.equal(calls.length, 2);
  expire();
  assert.equal(calls.length, 3);
  assert.deepEqual(requests[2], { type: 'spectrum_observatory/snapshot', view: 'survey', sweep_source: 'wide' });
  calls[2].resolve(receivers);
  await tick();
  assert.equal(root.getElementById('sweep-source').value, 'wide');
  assert.equal(calls.length, 3);
});

function wifiFixture() {
  const radio = structuredClone(live.wifi_sources[0].interfaces[0]);
  radio.survey = [];
  radio.channels = Array.from({ length: 13 }, (_, i) =>
    ({ ...radio.channels[0], channel: i + 1, frequency_mhz: 2412 + 5 * i }));
  radio.airtime_by_channel = [2412, 2437].map((frequency_mhz, i) =>
    ({ frequency_mhz, airtime_ms: { active: 500, rx: 100 + i } }));
  return { ...empty, wifi_sources: [
    { id: 'office', state: 'fresh', backend: 'nl80211', interfaces: [radio, { ...radio, name: 'wifi1' }] },
    { id: 'studio', state: 'waiting', backend: 'iw', interfaces: [] },
  ] };
}

test('a hidden Wi-Fi workspace retains only the last accepted source, search and frequency', async t => {
  const { root, requests, setViewer } = mount(t, wifiFixture, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const source = get('wifi-select'), frequency = get('wifi-airtime-frequency');
  const field = get('channel-filter');
  const input = value => {
    field.value = value;
    field.dispatchEvent(new dom.window.Event('input'));
  };
  await tick();
  change(source, 'office:wifi1');
  change(frequency, '2437');
  input('6');
  const count = get('channel-count').textContent;
  assert.match(count, /1 of 13/);
  const check = () => {
    assert.equal(source.value, 'office:wifi1');
    assert.equal(frequency.value, '2437');
    assert.equal(get('wifi-airtime-bars').querySelector('meter').value, 101);
    assert.equal(field.value, '6');
    assert.equal(get('channel-count').textContent, count);
  };
  check();
  get('tab-overview').click();
  input('11');
  get('channel-clear').click();
  change(frequency, '2412');
  change(source, 'office:wifi0');
  get('tab-sources').click();
  check();
  const group = source.selectedOptions[0].parentElement;
  assert.equal(group.localName, 'optgroup');
  group.disabled = true;
  change(source, 'office:wifi0');
  assert.equal(source.value, 'office:wifi1');
  group.disabled = false;
  change(frequency, 'gone');
  change(source, 'gone');
  check();
  assert.equal(requests.length, 1);
  setViewer({ id: 'other', is_admin: true });
  await tick();
  assert.equal(field.value, '');
  assert.equal(source.value, 'office:wifi0');
  assert.equal(frequency.value, '2412');
});

test('a refresh never adopts an uncommitted frequency or an expired search', async t => {
  let now = 0;
  t.mock.method(performance, 'now', () => now);
  const { poll } = controlTimers(t);
  const { root } = mount(t, wifiFixture, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const frequency = get('wifi-airtime-frequency');
  change(frequency, '2437');
  frequency.value = '2412';
  poll();
  await tick();
  assert.equal(frequency.value, '2437');
  now += 8001;
  const field = get('channel-filter');
  field.value = '6';
  field.dispatchEvent(new dom.window.Event('input'));
  assert.ok(get('readings').hidden);
  change(frequency, '2412');
  poll();
  await tick();
  assert.equal(field.value, '');
  assert.equal(frequency.value, '2437');
  assert.equal(get('wifi-airtime-bars').querySelector('meter').value, 101);
});

test('a late receiver shortcut cannot leave Overview or replace a new account’s selection', async t => {
  const { root, requests, setViewer } = mount(t, () => live);
  await tick();
  const shortcut = root.querySelector('#power-coverage button');
  assert.ok(shortcut && !shortcut.closest('[hidden]'));
  setViewer({ id: 'other', is_admin: true });
  await tick();
  assert.equal(shortcut.isConnected, false);
  const before = requests.length;
  shortcut.click();
  assert.equal(requests.length, before);
  assert.equal(root.getElementById('page-overview').hidden, false);
  root.getElementById('tab-spectrum').click();
  await tick();
  assert.equal(requests.at(-1).source, undefined);
});
