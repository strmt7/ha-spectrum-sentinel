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

test('choosing airtime on the default adapter keeps that radio through reordering and gaps', async t => {
  const data = wifiFixture();
  const { interfaces } = data.wifi_sources[0];
  const [radio, other] = interfaces;
  const readings = radio.airtime_by_channel;
  other.airtime_by_channel = structuredClone(readings);
  other.airtime_by_channel[1].airtime_ms.rx = 400;
  const { poll } = controlTimers(t);
  const { root, requests, setViewer } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const field = get('wifi-airtime-frequency');
  const meter = () => get('wifi-airtime-bars').querySelector('meter')?.value;
  const update = async () => { poll(); await tick(); };
  await tick();
  field.focus();
  change(field, '2437');
  assert.equal(requests.length, 1);
  interfaces.reverse();
  await update();
  assert.equal(get('wifi-select').value, 'office:wifi0');
  assert.equal(field.value, '2437');
  assert.equal(meter(), 101);
  assert.equal(root.activeElement, field);

  radio.airtime_by_channel = [readings[0], { frequency_mhz: 2462 }];
  await update();
  assert.equal(field.value, '');
  assert.ok(field.selectedOptions[0].disabled);
  assert.equal(meter(), undefined);
  assert.match(get('wifi-airtime-note').textContent, /2,?437 MHz is no longer/);
  assert.equal(root.activeElement, field);
  readings[1].airtime_ms.rx = 202;
  radio.airtime_by_channel = readings;
  await update();
  assert.equal(field.value, '2437');
  assert.equal(meter(), 202);

  delete radio.airtime_by_channel;
  await update();
  assert.ok(get('wifi-airtime').hidden);
  assert.equal(meter(), undefined);
  assert.equal(root.activeElement, get('wifi-title'));
  radio.airtime_by_channel = readings;
  await update();
  assert.equal(field.value, '2437');
  assert.equal(root.activeElement, get('wifi-title'));
  radio.interface_revision = 2;
  await update();
  assert.equal(field.value, '2412');
  change(field, '2437');
  setViewer({ id: 'second', is_admin: true });
  await tick();
  assert.equal(get('wifi-select').value, 'office:wifi1');
  assert.equal(field.value, '2412');
});

test('airtime keeps a visible default but a new choice supersedes a missing one', async t => {
  const data = wifiFixture();
  const [radio] = data.wifi_sources[0].interfaces;
  const [first, second] = radio.airtime_by_channel;
  radio.airtime_by_channel = [{ frequency_mhz: 2412 }, second];
  const { poll } = controlTimers(t);
  const { root } = mount(t, () => data, {}, false, 'sources');
  const field = root.getElementById('wifi-airtime-frequency');
  const update = async rows => {
    radio.airtime_by_channel = rows;
    poll();
    await tick();
  };
  await tick();
  field.focus();
  assert.equal(field.value, '2437');
  await update([first, second]);
  assert.equal(field.value, '2437');
  change(field, '2412');
  await update([second, { frequency_mhz: 2462 }]);
  assert.equal(field.value, '');
  change(field, '2437');
  await update([first, second]);
  assert.equal(field.value, '2437');
  assert.equal(root.activeElement, field);
});

test('a partial Wi-Fi list can restore a pinned frequency only on the same adapter', async t => {
  const data = wifiFixture();
  const [source] = data.wifi_sources;
  const [radio, other] = source.interfaces;
  radio.interface_revision = 1;
  const { advance } = controlTimers(t);
  const { root } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const field = get('wifi-airtime-frequency');
  await tick();
  for (const [gap, expected] of [['partial', '2437'], ['replacement', '2412'], ['removed', '2412']]) {
    if (field.value !== '2437') change(field, '2437');
    source.interface_total = gap === 'removed' ? undefined : 5;
    source.interfaces = [1, 2, 3, 4].map(i => ({ ...other, name: 'wifi' + i }));
    await advance(1);
    assert.equal(get('wifi-select').value, '');
    assert.ok(get('wifi-airtime').hidden && !get('wifi-airtime-bars').childElementCount);
    source.interfaces = [other, radio];
    delete source.interface_total;
    if (gap === 'replacement') radio.interface_revision++;
    await advance(1);
    assert.equal(get('wifi-select').value, 'office:wifi0');
    assert.equal(field.value, expected, gap);
  }
});

test('a single channel cannot take over a different pinned airtime frequency', async t => {
  const data = wifiFixture();
  const [radio] = data.wifi_sources[0].interfaces;
  const channels = radio.airtime_by_channel;
  const { advance } = controlTimers(t);
  const { root, requests } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const field = get('wifi-airtime-frequency');
  const bars = get('wifi-airtime-bars');
  await tick();
  field.focus();
  change(field, '2437');
  delete radio.airtime_by_channel;
  radio.survey = [channels[0]];
  await advance(1);
  assert.equal(bars.childElementCount, 0);
  assert.equal(root.activeElement, field);
  assert.equal(field.value, '');
  assert.deepEqual([...field.options].map(item => item.value), ['', '2412']);
  assert.match(get('wifi-airtime-note').textContent, /2,?437 MHz/);
  radio.survey = [channels[1]];
  await advance(1);
  assert.ok(get('wifi-airtime-control').hidden);
  assert.match(get('wifi-airtime-note').textContent, /2,?437\u00a0MHz/);
  assert.equal(bars.querySelector('meter').value, 101);
  radio.survey = [channels[0]];
  await advance(1);
  field.focus();
  const before = requests.length;
  change(field, '2412');
  assert.equal(requests.length, before);
  assert.ok(get('wifi-airtime-control').hidden);
  assert.equal(root.activeElement, get('wifi-airtime-title'));
  assert.match(get('wifi-airtime-note').textContent, /2,?412\u00a0MHz/);
  assert.equal(bars.querySelector('meter').value, 100);
  radio.survey = [];
  radio.airtime_by_channel = channels;
  await advance(1);
  assert.equal(field.value, '2412');
  delete radio.airtime_by_channel;
  await advance(1);
  assert.equal(root.activeElement, get('wifi-title'));
});

test('a named Overview frequency replaces an earlier choice on that interface', async t => {
  const data = wifiFixture();
  const [radio] = data.wifi_sources[0].interfaces;
  const { advance } = controlTimers(t);
  const { root } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  change(get('wifi-airtime-frequency'), '2437');
  radio.survey = [radio.airtime_by_channel[0]];
  delete radio.airtime_by_channel;
  radio.channels = [];
  await advance(1);
  assert.equal(get('wifi-airtime-frequency').value, '');
  get('tab-overview').click();
  const action = get('wifi-airtime-link');
  assert.match(action.textContent, /2,?412 MHz/);
  action.click();
  assert.equal(get('wifi-select').value, 'office:wifi0');
  assert.equal(get('wifi-airtime-bars').querySelector('meter').value, 100);
  assert.match(get('wifi-airtime-note').textContent, /2,?412\u00a0MHz/);
});

test('Wi-Fi timing updates the visual and spoken intervals without replacing meters', async t => {
  const data = wifiFixture();
  const [source] = data.wifi_sources;
  const [radio] = source.interfaces;
  source.interfaces = [radio];
  radio.channels = [];
  radio.radio_times_ms = { elapsed: 1000, rx: 30 };
  const reading = radio.airtime_by_channel[0];
  const { advance } = controlTimers(t);
  const { root } = mount(t, () => data, {}, false, 'sources');
  await tick();
  const ids = ['overview-wifi-bars', 'wifi-airtime-bars', 'wifi-radio-bars'];
  const lists = ids.map(id => root.getElementById(id));
  const meters = lists.map(list => list.querySelector('meter'));
  const changes = [];
  const watch = new dom.window.MutationObserver(records => changes.push(...records));
  t.after(() => watch.disconnect());
  for (const list of lists) watch.observe(list, { childList: true, attributes: true, subtree: true });
  root.getElementById('tab-overview').click();
  root.getElementById('tab-sources').click();
  await advance(1);
  for (const [i, list] of lists.entries()) assert.equal(list.querySelector('meter'), meters[i], ids[i]);
  assert.equal(changes.length, 0);
  reading.airtime_ms = { active: 50, rx: 0 };
  radio.radio_times_ms = { elapsed: 1500, rx: 1250 };
  await advance(1);
  for (const [i, list] of lists.entries()) {
    const meter = list.querySelector('meter');
    assert.equal(meter, meters[i]);
    assert.equal(meter.value, i === 2 ? 1250 : 0);
    assert.equal(meter.max, i === 2 ? 1500 : 50);
    assert.equal(meter.nextElementSibling.textContent, i === 2 ? '1.25 s' : '0 ms');
    assert.equal(meter.getAttribute('aria-valuetext'), i === 2 ? '1.25 s in 1.5 s elapsed' : '0 ms of 50 ms active');
  }
  reading.airtime_ms = { active: 70, tx: 45 };
  assert.ok(changes.length > 0);
  await advance(1);
  for (const list of lists.slice(0, 2)) {
    assert.equal(list.querySelector('meter').getAttribute('aria-label'), 'Transmitting on this channel');
    assert.doesNotMatch(list.textContent, /Receiving/);
  }
  delete radio.airtime_by_channel;
  await advance(1);
  assert.equal(lists[0].querySelector('meter').getAttribute('aria-label'), 'Receiving for the whole radio');
  assert.equal(lists[1].childElementCount, 0);
  source.state = 'stale';
  await advance(1);
  assert.ok(lists.every(list => !list.childElementCount));
});

test('single-channel iw reports require an unambiguous frequency and supported timers', async t => {
  const data = wifiFixture();
  const [source] = data.wifi_sources;
  source.backend = 'iw';
  const reading = { frequency_mhz: 915, busy_pct: 25, noise_dbm: -91, airtime_ms: { active: 100, rx: 25 } };
  const radio = { name: 'wifi0', state: 'fresh', survey: [reading],
    channels: [{ ...source.interfaces[0].channels[0], frequency_mhz: 915.005, channel: null, band: 'Other' }] };
  source.interfaces = [radio];
  const { poll } = controlTimers(t);
  const { root } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const update = async () => { poll(); await tick(); };
  const check = (measured, timed) => {
    assert.equal(!get('wifi-busy-viz').hidden, measured);
    assert.equal(!get('wifi-noise').hidden, measured);
    assert.equal(!get('wifi-airtime').hidden, timed);
  };
  await tick();
  check(false, false);
  assert.match(get('wifi-survey-issue').textContent, /isn’t precise enough/);
  assert.equal(get('measure-busy').textContent, 'No report');
  assert.equal(get('wifi-channel-bars').childElementCount, 1);
  source.backend = 'nl80211';
  await update();
  check(true, true);
  assert.ok(get('wifi-survey-issue').hidden);
  reading.frequency_mhz = 916.005;
  source.backend = 'iw';
  await update();
  check(false, false);
  Object.assign(reading, { frequency_mhz: 916, busy_pct: 0, noise_dbm: 0,
    channel_times_ms: { active: 100, bss_rx: 0 } });
  await update();
  check(true, false);
  delete source.backend;
  await update();
  check(true, true);
});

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

function adapters(t) {
  const timers = controlTimers(t);
  const two = { phy: 0, band: '2.4 GHz', low_khz: 2412000, high_khz: 2484000, reported: 14, disabled: 1 };
  const five = { ...two, band: '5 GHz', low_khz: 5180000, high_khz: 5825000, reported: 24 };
  const other = { ...two, phy: 8, reported: 11, disabled: 0 };
  const hardware = { state: 'reported', bands: [two, five, other], checked_at: empty.at };
  const panel = mount(t, () => ({ ...empty, wifi_hardware: structuredClone(hardware) }), {}, false, 'sources');
  const get = id => panel.root.getElementById(id);
  return { ...panel, ...timers, hardware, two, five, other, get,
    radio: get('wifi-phy-filter'), band: get('wifi-band-filter'), bars: get('wifi-band-bars') };
}

test('a late filter change cannot pick a new adapter, reset a band or follow a reused number', async t => {
  const { hardware, two, five, other, advance, get, radio, band, bars, requests } = adapters(t);
  await tick();
  change(radio, '0');
  change(band, '5 GHz');
  get('tab-overview').click();
  change(radio, '8');
  change(band, '2.4 GHz');
  get('tab-sources').click();
  assert.equal(radio.value, '0');
  assert.equal(band.value, '5 GHz');
  assert.equal(bars.querySelector('meter').value, 23);
  change(radio, 'removed');
  change(band, 'removed');
  assert.equal(radio.value, '0');
  assert.equal(band.value, '5 GHz');
  assert.equal(requests.length, 1);
  hardware.bands = [other];
  await advance(1);
  assert.match(get('wifi-phy-status').textContent, /Adapter 0 is no longer listed/);
  assert.equal(radio.value, '');
  assert.equal(band.value, '');
  change(radio, '0');
  assert.match(get('wifi-phy-status').textContent, /Adapter 0 is no longer listed/);
  hardware.bands = [other, { ...two, disabled: 4 }, five];
  await advance(1);
  assert.equal(radio.value, '');
  assert.equal(band.value, '');
  assert.deepEqual([...bars.querySelectorAll('meter')].map(m => m.value), [11, 10, 23]);
});

test('filtered band meters retain their scale and avoid rebuilding unchanged readings', async t => {
  const { hardware, two, five, other, advance, radio, band, bars, setViewer } = adapters(t);
  await tick();
  change(radio, '0');
  change(band, '2.4 GHz');
  const meter = bars.querySelector('meter');
  const changes = [];
  const observer = new dom.window.MutationObserver(entries => changes.push(...entries));
  observer.observe(bars, { subtree: true, childList: true, attributes: true, characterData: true });
  t.after(() => observer.disconnect());
  hardware.checked_at++;
  other.disabled++;
  await advance(1);
  assert.equal(changes.length, 0);
  assert.equal(bars.querySelector('meter'), meter);
  assert.equal(bars.querySelector('li > span').textContent, 'Not disabled');
  assert.equal(meter.getAttribute('aria-label'), '2.4 GHz · Adapter 0: 13 of 14');
  assert.match(meter.getAttribute('aria-valuetext'), /13 frequencies not disabled/);
  assert.equal(meter.max, 24);
  five.reported = 32;
  await advance(1);
  assert.equal(bars.querySelector('meter').max, 32);
  two.disabled++;
  await advance(1);
  assert.equal(bars.querySelector('meter').value, 12);
  assert.match(bars.querySelector('meter').getAttribute('aria-valuetext'), /2 disabled/);
  setViewer({ id: 'another-admin', is_admin: true });
  await tick();
  assert.equal(radio.value, '');
  assert.equal(band.value, '');
  assert.equal(bars.children.length, 3);
});

test('expired adapter filters keep focus on the active tab and recover the last visible band', async t => {
  let now = 0;
  t.mock.method(performance, 'now', () => now);
  const { root, get, radio, band, advance } = adapters(t);
  await tick();
  change(band, '5 GHz');
  radio.focus();
  now += 8001;
  change(radio, '8');
  assert.equal(root.activeElement, get('tab-sources'));
  assert.ok(get('readings').hidden);
  await advance(1);
  assert.equal(radio.value, '');
  assert.equal(band.value, '5 GHz');
});
