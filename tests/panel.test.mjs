import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { after, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { JSDOM } from 'jsdom';

// Register the real custom element once, without reading or evaluating source text.
const dom = new JSDOM('<!doctype html>', { pretendToBeVisual: true });
for (const name of ['document', 'customElements', 'HTMLElement', 'Blob', 'URL']) {
  const original = Object.getOwnPropertyDescriptor(globalThis, name);
  Object.defineProperty(globalThis, name, { configurable: true, value: dom.window[name] });
  after(() => {
    if (original) Object.defineProperty(globalThis, name, original);
    else delete globalThis[name];
  });
}
after(() => dom.window.close());
await import('../custom_components/spectrum_observatory/panel.js');

const frame = { id: 'sdr', measured_at: 1800000000, start_hz: 2437000000, step_hz: 20000, unit: 'dBFS', peak_hz: 2437020000, peak_db: -42, rise_hz: 2437020000, values_db: [-73, -42, -58, -76], baseline_db: [-75, -76, -77, -78], waterfall: [{ at: 1799999997, values_db: [-75, -76, -77, -78] }, { at: 1800000000, values_db: [-73, -42, -58, -76] }] };
const empty = { at: 1800000000, alarm: null, feed_enabled: false, power_sources: [], wifi_sources: [], ble: { state: 'no_scanner', scanners: 0, count: null }, trends: [], power: null };
const live = { ...empty, feed_enabled: true, alarm: true, power: frame,
  power_sources: [{ id: 'sdr', state: 'elevated', measured_at: frame.measured_at, start_hz: frame.start_hz, end_hz: 2437060000, unit: 'dBFS' }, { id: 'garage', state: 'stale', measured_at: 1799999930, start_hz: 900e6, end_hz: 901e6, unit: 'dBFS' }],
  wifi_sources: [{ id: '<img src=x onerror=alert(1)>', state: 'fresh', count: 2, interfaces: [{ name: 'wifi0', state: 'fresh', channels: [{ band: '2.4 GHz', channel: 1, frequency_mhz: 2412, count: 2, median_dbm: -60, strongest_dbm: -56 }], survey: [{ frequency_mhz: 2412, noise_dbm: -95, busy_pct: 23.2 }] }] }],
  ble: { state: 'fresh', count: 4, scanners: 2, median_dbm: -70 },
  trends: [{ at: 1799999990, wifi: 1, ble: 3 }, { at: 1800000000, wifi: 2, ble: 4 }] };

const tick = () => new Promise(resolve => setImmediate(resolve));
const adminViewer = { id: 'fixture-admin', is_admin: true };
const pathView = (...rows) => ({ version: 1, rows });
// A per-mount cleanup closure can keep the panel and its shadow tree alive
// for the rest of the test run. The document belongs to this serial suite.
function resetDocument() {
  document.body.replaceChildren();
  delete document.hidden;
  delete document.visibilityState;
  delete dom.window.URL.createObjectURL;
  delete dom.window.URL.revokeObjectURL;
}

// Record scrolling without throwing inside event handlers. The hosted
// short-panel checks verify clipping, which jsdom cannot measure.
function trackChartFocus(control) {
  const calls = [];
  control.scrollIntoView = ({block, inline}) => {
    calls.push([control.getRootNode().activeElement === control, block, inline]);
  };
  return (...edges) => assert.deepEqual(calls, edges.map(edge =>
    [true, edge, edge === 'nearest' ? 'nearest' : undefined]));
}

function mount(t, response, connection = {}, hidden = false, page = 'overview') {
  function visibility(value) {
    Object.defineProperties(document, {
      hidden: { configurable: true, value },
      visibilityState: { configurable: true, value: value ? 'hidden' : 'visible' },
    });
  }
  visibility(hidden);
  const node = dom.window.document.createElement('spectrum-observatory-panel');
  t.after(resetDocument);
  const requests = [];
  function setViewer(user, connected = true, profile = {}) {
    async function callWS(request) {
      requests.push(request);
      const result = await response(request, user);
      if (!request.view || !result || 'view' in result) return result;
      const scoped = { ...result, view: request.view };
      if (request.view !== 'power') delete scoped.power;
      if (request.view !== 'survey') delete scoped.sweep;
      else scoped.sweep ??= null;
      return scoped;
    }
    node.hass = { user, connected, connection, callWS, ...profile };
  }
  setViewer(adminViewer);
  if (page !== 'overview') node.shadowRoot.querySelector('#tab-' + page).click();
  dom.window.document.body.append(node);
  function setHidden(value) {
    visibility(value);
    document.dispatchEvent(new dom.window.Event('visibilitychange'));
  }
  return { dom, node, root: node.shadowRoot, requests, setViewer, setHidden };
}

function controlTimers(t) {
  const deadlines = new Set(), polls = new Set();
  for (const [kind, delay, callbacks] of [['Timeout', 8000, deadlines], ['Interval', 4000, polls]]) {
    const set = globalThis[`set${kind}`], clear = globalThis[`clear${kind}`];
    t.mock.method(globalThis, `set${kind}`, (fn, ms, ...args) => {
      if (ms !== delay) return set(fn, ms, ...args);
      callbacks.add(fn);
      return fn;
    });
    t.mock.method(globalThis, `clear${kind}`, id => {
      if (!callbacks.delete(id)) clear(id);
    });
  }
  return {
    deadlines, polls,
    expire() {
      assert.equal(deadlines.size, 1);
      const [cutoff] = deadlines;
      deadlines.delete(cutoff);
      cutoff();
    },
    async advance(count) {
      for (let i = 0; i < count; i++) {
        for (const poll of [...polls]) poll();
        await tick();
      }
    },
    poll() {
      assert.equal(polls.size, 1);
      for (const poll of polls) poll();
    },
  };
}

function stalledPanel(t, page = 'overview') {
  const timers = controlTimers(t);
  const calls = [];
  const panel = mount(t, () => new Promise((resolve, reject) => calls.push({ resolve, reject })), {}, false, page);
  return { ...panel, ...timers, calls, refresh: panel.root.querySelector('#refresh') };
}

test('a visible panel issues no snapshots over 15 hidden ticks and resumes once', async t => {
  const { polls, advance } = controlTimers(t);
  const { requests, setHidden } = mount(t, () => empty);
  await tick();
  const snapshot = { type: 'spectrum_observatory/snapshot', view: 'summary' };
  assert.deepEqual(requests, [snapshot]);
  for (let cycle = 1; cycle <= 3; cycle++) {
    setHidden(true);
    await advance(15);
    assert.deepEqual(requests, Array(cycle).fill(snapshot));
    assert.equal(polls.size, 0);
    setHidden(false);
    setHidden(false);
    await tick();
    assert.deepEqual(requests, Array(cycle + 1).fill(snapshot));
    assert.equal(polls.size, 1);
  }
});

test('hidden mount, reconnect and remount share one listener and one eligible refresh', async t => {
  const { polls } = controlTimers(t);
  const add = t.mock.method(document, 'addEventListener');
  const remove = t.mock.method(document, 'removeEventListener');
  const listeners = method => method.mock.calls.filter(c => c.arguments[0] === 'visibilitychange').map(c => c.arguments[1]);
  const { node, requests, setHidden, setViewer } = mount(t, () => empty, {}, true);
  assert.equal(polls.size, 0);
  setViewer(adminViewer, false);
  setViewer(adminViewer);
  assert.equal(requests.length, 0);
  setHidden(false);
  setViewer(adminViewer);
  await tick();
  assert.equal(requests.length, 1);
  node.remove();
  assert.equal(polls.size, 0);
  assert.equal(listeners(add).length, 1);
  assert.deepEqual(listeners(remove), listeners(add));
  setHidden(true);
  document.body.append(node);
  setViewer(adminViewer, false);
  setHidden(false);
  assert.equal(requests.length, 1);
  setViewer(adminViewer);
  await tick();
  assert.equal(requests.length, 2);
  assert.equal(polls.size, 1);
  node.remove();
  assert.equal(listeners(add).length, 2);
  assert.deepEqual(listeners(remove), listeners(add));
});

test('returning from another app withholds the alarm, age and live views until a new snapshot', async t => {
  const { root, setHidden, calls, requests } = stalledPanel(t, 'spectrum');
  const get = id => root.getElementById(id);
  calls[0].resolve({ ...live, receiver_health: { state: 'reporting', expected: 1, reporting: 1, receivers: [] } });
  await tick();
  assert.match(get('signal-status').textContent, /Sustained/);
  assert.equal(get('receiver-watch').hidden, false);
  get('bin').focus();
  setHidden(true);
  setHidden(false);
  assert.equal(requests.length, 2);
  assert.equal(get('receiver-watch').hidden, true);
  assert.equal(get('as-of').textContent, '');
  assert.equal(get('strip').dataset.tone, 'quiet');
  assert.match(get('signal-status').textContent, /Updating/);
  for (const id of ['page-overview', 'page-spectrum', 'page-surveys', 'page-sources']) {
    assert.ok(get(id).parentElement.closest('[hidden]'));
  }
  assert.equal(root.activeElement, get('tab-spectrum'));
  calls[1].resolve(empty);
  await tick();
  assert.equal(get('page-spectrum').closest('[hidden]'), null);
  assert.equal(get('rf-body').hidden, true);
  assert.doesNotMatch(get('signal-status').textContent, /Sustained|Updating/);
});

test('page cache and freeze events coalesce, ignore old work and detach from the owning window', async t => {
  const { node, root, calls, polls, deadlines, setHidden } = stalledPanel(t);
  const fire = (target, name) => target.dispatchEvent(new dom.window.Event(name));
  const page = name => fire(dom.window, name);
  page('pageshow');
  assert.equal(calls.length, 1);
  page('pagehide');
  fire(document, 'freeze');
  assert.equal(polls.size, 0);
  assert.equal(deadlines.size, 0);
  fire(document, 'resume');
  assert.equal(calls.length, 1);
  setHidden(true);
  page('pageshow');
  assert.equal(calls.length, 1);
  setHidden(false);
  page('pageshow');
  assert.equal(calls.length, 2);
  assert.equal(polls.size, 1);
  calls[1].resolve(empty);
  calls[0].resolve(live);
  await tick();
  assert.doesNotMatch(root.getElementById('signal-status').textContent, /Sustained/);
  fire(document, 'freeze');
  assert.equal(polls.size, 0);
  fire(document, 'resume');
  assert.equal(calls.length, 3);
  assert.equal(polls.size, 1);
  node.remove();
  page('pagehide');
  page('pageshow');
  fire(document, 'resume');
  assert.equal(calls.length, 3);
  assert.equal(polls.size, 0);
});

test('sleeping performance clock cannot revive an overdue snapshot or export', async t => {
  let wall = 100000;
  t.mock.method(Date, 'now', () => wall);
  t.mock.method(performance, 'now', () => 1);
  const { root, calls, refresh, deadlines } = stalledPanel(t);
  calls[0].resolve({ ...live, recent_rises: [exportRise] });
  await tick();
  let created = 0;
  dom.window.URL.createObjectURL = () => { created++; return 'blob:unexpected'; };
  dom.window.URL.revokeObjectURL = () => {};
  root.querySelector('#rises-rows button').click();
  refresh.click();
  wall += 8000;
  calls[1].resolve(exportFile);
  await tick();
  assert.equal(created, 0);
  assert.match(root.getElementById('evidence-status').textContent, /did not respond/);
  calls[2].resolve(live);
  await tick();
  assert.equal(root.getElementById('signal-status').textContent, 'Readings unavailable');
  root.querySelector('#tab-events').click();
  assert.equal(root.getElementById('signal-status').textContent, 'Readings unavailable');
  assert.equal(deadlines.size, 0);
});

test('focus after a wall clock jump updates once and preserves a prepared historical download', async t => {
  let wall = 100000;
  t.mock.method(Date, 'now', () => wall);
  t.mock.method(performance, 'now', () => 10);
  const { root, calls, setHidden, node } = stalledPanel(t, 'events');
  const focus = () => dom.window.dispatchEvent(new dom.window.Event('focus'));
  const snapshot = { ...live, recent_rises: [exportRise] };
  const revoked = [];
  dom.window.URL.createObjectURL = () => 'blob:history';
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  calls[0].resolve(snapshot);
  await tick();
  root.querySelector('#rises-rows button').click();
  calls[1].resolve(exportFile);
  await tick();
  focus();
  assert.equal(calls.length, 2);
  wall -= 60000;
  focus();
  focus();
  assert.equal(calls.length, 3);
  assert.equal(root.getElementById('readings').hidden, true);
  assert.equal(root.getElementById('evidence-save').closest('[hidden]'), null);
  calls[2].resolve(snapshot);
  await tick();
  setHidden(true);
  wall += 60000;
  focus();
  assert.equal(calls.length, 3);
  setHidden(false);
  assert.equal(calls.length, 4);
  calls[3].resolve(snapshot);
  await tick();
  assert.deepEqual(revoked, []);
  assert.equal(root.getElementById('evidence-save').href, 'blob:history');
  node.remove();
  assert.deepEqual(revoked, ['blob:history']);
});

test('delayed poll after sleep retires a stalled request without freeing its transport slot', async t => {
  let wall = 100000;
  t.mock.method(Date, 'now', () => wall);
  t.mock.method(performance, 'now', () => 10);
  const { root, calls, polls, poll, deadlines } = stalledPanel(t);
  calls[0].resolve(live);
  await tick();
  poll();
  wall += 60000;
  poll();
  assert.equal(calls.length, 3);
  assert.equal(polls.size, 1);
  assert.equal(deadlines.size, 1);
  assert.match(root.getElementById('signal-status').textContent, /Updating/);
  calls[1].resolve(live);
  await tick();
  assert.match(root.getElementById('signal-status').textContent, /Updating/);
  calls[2].resolve(empty);
  await tick();
  assert.equal(root.getElementById('page-overview').closest('[hidden]'), null);
  assert.doesNotMatch(root.getElementById('signal-status').textContent, /Updating|Sustained/);
});

test('hide retires the snapshot deadline and pending selection, retaining the latest source', async t => {
  const { root, requests, calls, setHidden, deadlines, polls, poll, refresh } = stalledPanel(t, 'spectrum');
  calls[0].resolve(live);
  await tick();
  const [queuedPoll] = polls;
  poll();
  const [lateTimeout] = deadlines;
  const select = root.querySelector('#receiver');
  const choose = id => {
    select.value = id;
    select.dispatchEvent(new dom.window.Event('change'));
  };
  choose('sdr');
  setHidden(true);
  assert.equal(deadlines.size, 0);
  choose('garage');
  queuedPoll();
  lateTimeout();
  refresh.click();
  assert.equal(calls.length, 2);
  setHidden(false);
  assert.deepEqual(requests[2], { type: 'spectrum_observatory/snapshot', view: 'power', source: 'garage' });
  calls[2].resolve({ ...live, power: null });
  await tick();
  calls[1].resolve(live);
  await tick();
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.equal(calls.length, 3);
});

test('hide detaches a blocked waiter without freeing either transport slot', async t => {
  const { calls, setHidden, deadlines, node } = stalledPanel(t);
  for (let i = 0; i < 3; i++) {
    setHidden(true);
    setHidden(false);
  }
  assert.equal(calls.length, 2);
  assert.equal(deadlines.size, 0);
  setHidden(true);
  calls[0].resolve(live);
  await tick();
  assert.equal(calls.length, 2);
  setHidden(false);
  assert.equal(calls.length, 3);
  setHidden(true);
  setHidden(false);
  node.remove();
  calls[1].resolve(live);
  calls[2].resolve(live);
  await tick();
  assert.equal(calls.length, 3);
  assert.equal(deadlines.size, 0);
});

test('a pending export survives hiding but loses access on a hidden role change', async t => {
  const { root, calls, setHidden, setViewer, deadlines } = stalledPanel(t);
  const revoked = [];
  dom.window.URL.createObjectURL = () => 'blob:hidden-export';
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  calls[0].resolve({ ...empty, recent_rises: [exportRise] });
  await tick();
  root.querySelector('#rises-rows button').click();
  root.querySelector('#refresh').click();
  setHidden(true);
  assert.equal(deadlines.size, 1);
  calls[2].resolve(empty);
  await tick();
  calls[1].resolve(exportFile);
  await tick();
  assert.equal(root.querySelector('#evidence-save').hidden, false);
  setViewer({ ...adminViewer, is_admin: false });
  assert.deepEqual(revoked, ['blob:hidden-export']);
  assert.equal(root.querySelector('#evidence-save').hidden, true);
  setHidden(false);
  assert.equal(calls.length, 3);
});

const powerPath = (source, seconds) => ({ kind: 'rf_power', scope: 'relay', source, state: 'reported', at: empty.at - seconds, basis: 'sample' });

test('workspace switches retire both old requests and coalesce the latest visible scope', async t => {
  const { root, requests, calls, setHidden } = stalledPanel(t);
  const tab = name => root.querySelector('#tab-' + name).click();
  tab('spectrum');
  tab('overview');
  tab('spectrum');
  assert.deepEqual(requests.map(r => r.view), ['summary', 'power']);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.match(root.querySelector('#rf-empty').textContent, /requesting/i);
  calls[0].resolve(live);
  await tick();
  assert.equal(requests[2].view, 'power');
  calls[2].resolve({ ...live, power: { ...frame, peak_db: -30 } });
  await tick();
  calls[1].resolve(live);
  await tick();
  assert.match(root.querySelector('#peak').textContent, /-30/);
  setHidden(true);
  tab('surveys');
  assert.equal(requests.length, 3);
  setHidden(false);
  assert.equal(requests[3].view, 'survey');
  calls[3].resolve(empty);
  await tick();
});

test('tab status separates nearby activity, saved events and live power without extra reads', async t => {
  const { root, requests } = mount(t, () => ({
    ...empty, wifi_sources: live.wifi_sources, ble: live.ble, recent_rises: [exportRise],
  }));
  const get = id => root.getElementById(id);
  await tick();
  get('tab-events').click();
  assert.equal(get('signal-status').textContent, 'No recent power readings');
  assert.match(get('signal-detail').textContent, /review past events/);
  get('tab-sources').click();
  assert.equal(get('signal-status').textContent, 'Wi-Fi and Bluetooth activity');
  assert.equal(requests.length, 1);
  get('tab-spectrum').click();
  await tick();
  assert.match(get('signal-detail').textContent, /Live readings need a receiver/);
  get('tab-surveys').click();
  await tick();
  assert.equal(get('signal-status').textContent, 'No recent survey');
  assert.deepEqual(requests.map(row => row.view), ['summary', 'power', 'survey']);
});

test('summary workspaces reuse one reply and preserve survey status without bins', async t => {
  const { root, requests } = mount(t, () => ({ ...empty, sweep_sources: [{ id: 'rx', state: 'fresh' }] }));
  await tick();
  for (const id of ['events', 'sources', 'overview']) root.querySelector('#tab-' + id).click();
  assert.equal(requests.length, 1);
  assert.match(root.querySelector('#signal-status').textContent, /survey only/);
});

test('returning to the same selection cannot render the original pending power reply', async t => {
  const { root, calls, requests, refresh } = stalledPanel(t, 'spectrum');
  calls[0].resolve(live);
  await tick();
  refresh.click();
  const select = root.querySelector('#receiver');
  for (const source of ['garage', '']) {
    select.value = source;
    select.dispatchEvent(new dom.window.Event('change'));
  }
  calls[1].resolve(live);
  await tick();
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.equal(requests.length, 3);
  assert.equal(requests[2].view, 'power');
  calls[2].resolve(empty);
  await tick();
});

test('switching to a detail while exporting retains the pending evidence', async t => {
  const { root, calls } = stalledPanel(t);
  dom.window.URL.createObjectURL = () => 'blob:switch';
  dom.window.URL.revokeObjectURL = () => {};
  const data = { ...live, recent_rises: [exportRise] };
  calls[0].resolve(data);
  await tick();
  root.querySelector('#rises-rows button').click();
  root.querySelector('#tab-spectrum').click();
  calls[2].resolve(data);
  await tick();
  calls[1].resolve(exportFile);
  await tick();
  assert.equal(root.querySelector('#evidence-save').getAttribute('href'), 'blob:switch');
});

test('only an unsupported view field selects legacy mode once per connection', async t => {
  const unsupported = { code: 'invalid_format', message: "extra keys not allowed @ data['view']" };
  const { root, requests } = mount(t, request => {
    if (request.view) throw unsupported;
    return live;
  });
  await tick();
  root.querySelector('#tab-spectrum').click();
  await tick();
  assert.deepEqual(requests.map(r => r.view), ['summary', undefined, undefined]);
  assert.equal(root.querySelector('#rf-body').hidden, false);
  for (const error of [{ ...unsupported, code: 'unauthorized' }, { ...unsupported, message: 'other' }, Error('offline')]) {
    const panel = mount(t, () => { throw error; });
    await tick();
    assert.equal(panel.requests.length, 1);
  }
  const malformed = mount(t, () => ({ ...live, view: 'survey' }));
  await tick();
  assert.equal(malformed.requests.length, 1);
  assert.equal(malformed.root.querySelector('#signal-status').textContent, 'Readings unavailable');
});

test('browsing workspaces keeps the current report and requests only the activated scope', async t => {
  const { dom, root, requests } = mount(t, () => live);
  await tick();
  const tabs = Array.from(root.querySelectorAll('[role="tab"]'));
  assert.deepEqual(tabs.map(tab => tab.textContent.trim()), ['Overview', 'Sources', 'Spectrum', 'Surveys', 'Events']);
  const visible = () => Array.from(root.querySelectorAll('[role="tabpanel"]')).filter(page => !page.hidden);
  assert.equal(visible().length, 1);
  assert.match(visible()[0].textContent, /Nearby activity/);
  assert.equal(tabs[0].getAttribute('aria-selected'), 'true');

  const browse = (key, focus, selected) => {
    const event = new dom.window.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true });
    root.activeElement.dispatchEvent(event);
    assert.ok(event.defaultPrevented);
    assert.equal(root.activeElement, tabs[focus]);
    assert.deepEqual(tabs.filter(tab => tab.tabIndex === 0).map(tab => tab.id), [tabs[focus].id]);
    assert.deepEqual(tabs.filter(tab => tab.getAttribute('aria-selected') === 'true').map(tab => tab.id), [tabs[selected].id]);
    assert.deepEqual(visible().map(panel => panel.id), [tabs[selected].getAttribute('aria-controls')]);
  };
  tabs[0].focus();
  browse('ArrowRight', 1, 0);
  tabs[1].click();
  await tick();
  assert.deepEqual(requests.map(r => r.view), ['summary']);
  root.getElementById('source-nav-toggle').click();
  browse('ArrowRight', 2, 1);
  browse('ArrowRight', 3, 1);
  browse('End', 4, 1);
  browse('ArrowRight', 0, 1);
  browse('ArrowLeft', 4, 1);
  browse('Home', 0, 1);
  browse('Escape', 1, 1);
  assert.equal(root.getElementById('source-sections').hidden, false);
  browse('End', 4, 1);
  tabs[4].click();
  await tick();
  assert.deepEqual(requests.map(r => r.view), ['summary']);
  browse('ArrowLeft', 3, 4);
  browse('ArrowLeft', 2, 4);
  tabs[2].click();
  await tick();
  assert.deepEqual(requests.map(r => r.view), ['summary', 'power']);
  browse('Home', 0, 2);
  tabs[0].click();
  await tick();
  assert.deepEqual(requests.map(r => r.view), ['summary', 'power', 'summary']);
});

test('tab navigation leaves browser shortcuts, composition and handled keys alone', async t => {
  const { dom, root, requests } = mount(t, () => live);
  const tab = root.getElementById('tab-overview');
  await tick();
  tab.focus();
  const keydown = (key, options = {}) => new dom.window.KeyboardEvent('keydown', {
    key, bubbles: true, cancelable: true, ...options,
  });
  for (const modifier of ['altKey', 'metaKey', 'ctrlKey', 'shiftKey', 'isComposing']) {
    for (const key of ['ArrowLeft', 'ArrowRight', 'Home', 'End', 'Escape']) {
      const event = keydown(key, { [modifier]: true });
      assert.equal(tab.dispatchEvent(event), true, modifier + ' ' + key);
      assert.equal(root.activeElement, tab);
      assert.equal(tab.getAttribute('aria-selected'), 'true');
    }
  }
  const handled = keydown('ArrowRight');
  handled.preventDefault();
  tab.dispatchEvent(handled);
  assert.equal(root.activeElement, tab);
  await tick();
  assert.deepEqual(requests.map(request => request.view), ['summary']);
  assert.equal(tab.dispatchEvent(keydown('ArrowRight')), false);
  assert.equal(root.activeElement, root.getElementById('tab-sources'));
  assert.equal(tab.getAttribute('aria-selected'), 'true');
  await tick();
  assert.deepEqual(requests.map(request => request.view), ['summary']);
});

function pagedViews(root) {
  const rail = root.getElementById('view-scroll');
  const tabs = root.getElementById('workspaces');
  const back = root.getElementById('views-back');
  const next = root.getElementById('views-next');
  Object.defineProperty(root.getElementById('view-nav'), 'clientWidth', { value: 276 });
  Object.defineProperty(tabs, 'offsetWidth', { value: 500 });
  Object.defineProperties(rail, { clientWidth: { value: 200 }, scrollWidth: { value: 500 } });
  rail.getBoundingClientRect = () => ({ left: 0, right: 200 });
  Array.from(tabs.children).forEach((tab, i) => {
    tab.getBoundingClientRect = () => ({ width: 100, left: i * 100 - rail.scrollLeft, right: (i + 1) * 100 - rail.scrollLeft });
  });
  tabs.firstElementChild.click();
  return { rail, tabs, back, next, toggle: root.getElementById('views-all'), list: root.getElementById('view-list') };
}

test('passing a receiver tab leaves a pending summary intact and restores the active tab on exit', async t => {
  const { root, calls, requests } = stalledPanel(t);
  const { rail, tabs } = pagedViews(root);
  const active = tabs.firstElementChild;
  active.focus();
  const key = name => root.activeElement.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: name, bubbles: true }));
  key('End');
  key('ArrowLeft');
  assert.equal(root.activeElement.id, 'tab-surveys');
  assert.equal(rail.scrollLeft, 300);
  assert.match(root.getElementById(root.activeElement.getAttribute('aria-describedby')).textContent, /Enter or Space/);
  assert.deepEqual(requests.map(r => r.view), ['summary']);
  calls[0].resolve(live);
  await tick();
  assert.equal(root.activeElement.id, 'tab-surveys');
  assert.equal(root.getElementById('page-overview').hidden, false);
  assert.equal(root.getElementById('trend-body').hidden, false);
  root.getElementById('refresh').focus();
  assert.equal(rail.scrollLeft, 0);
  assert.equal(tabs.querySelector('[tabindex="0"]'), active);
  assert.equal(tabs.querySelector('[aria-describedby]'), null);
  assert.equal(requests.length, 1);
});

test('scrolling to see more tabs keeps the current reading and makes no requests', async t => {
  const { root, requests } = mount(t, () => live);
  await tick();
  const { rail, tabs, back, next } = pagedViews(root);
  const count = requests.length;
  assert.equal(next.hidden, false);
  assert.equal(tabs.style.getPropertyValue('--tab-width'), '100px');
  next.click();
  assert.equal(rail.scrollLeft, 200);
  assert.equal(back.getAttribute('aria-disabled'), 'false');
  back.click();
  assert.equal(rail.scrollLeft, 0);
  assert.equal(back.getAttribute('aria-disabled'), 'true');
  await tick();
  assert.equal(requests.length, count);
  assert.equal(tabs.firstElementChild.getAttribute('aria-selected'), 'true');
  tabs.lastElementChild.click();
  assert.equal(rail.scrollLeft, 300);
  assert.equal(next.getAttribute('aria-disabled'), 'true');
});

test('all views lists the real tabs and loads only the chosen scope', async t => {
  const { dom, root, requests } = mount(t, () => live);
  await tick();
  const { tabs, toggle, list, rail } = pagedViews(root);
  const scopes = () => requests.map(request => request.view);
  const selected = () => tabs.querySelector('[aria-selected="true"]');
  const current = () => list.querySelector('[aria-current="page"]');
  assert.equal(toggle.hidden, false);
  assert.equal(toggle.getAttribute('aria-controls'), list.id);
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  toggle.click();
  assert.equal(toggle.getAttribute('aria-expanded'), 'true');
  assert.equal(list.hidden, false);
  assert.equal(current().value, 'overview');
  assert.equal(list.childElementCount, 5);
  for (const [i, tab] of [...tabs.children].entries()) {
    const choice = list.children[i];
    assert.equal(choice.querySelector('span').textContent, tab.textContent.trim());
    assert.ok(choice.querySelector('small').textContent);
    assert.equal(choice.getAttribute('aria-controls'), tab.getAttribute('aria-controls'));
  }
  const events = list.lastElementChild;
  events.focus();
  const shortcut = new dom.window.KeyboardEvent('keydown', {
    key: 'Escape', shiftKey: true, bubbles: true, cancelable: true,
  });
  assert.ok(events.dispatchEvent(shortcut));
  assert.equal(root.activeElement, events);
  assert.equal(list.hidden, false);
  const escape = new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
  events.dispatchEvent(escape);
  assert.ok(escape.defaultPrevented && list.hidden);
  assert.equal(root.activeElement, toggle);
  assert.equal(selected().dataset.page, 'overview');
  toggle.click();
  list.lastElementChild.querySelector('svg').dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true }));
  assert.equal(root.activeElement, selected());
  assert.equal(selected().dataset.page, 'events');
  assert.equal(rail.scrollLeft, 300);
  assert.equal(list.hidden, true);
  toggle.click();
  assert.equal(current().value, 'events');
  list.querySelector('[value="sources"] small').click();
  root.getElementById('source-nav-toggle').click();
  toggle.click();
  current().click();
  assert.equal(root.activeElement, root.getElementById('tab-sources'));
  assert.equal(root.getElementById('source-sections').hidden, false);
  await tick();
  assert.deepEqual(scopes(), ['summary']);
  toggle.click();
  list.querySelector('[value="surveys"]').click();
  await tick();
  assert.deepEqual(scopes(), ['summary', 'survey']);
  toggle.click();
  list.querySelector('[value="spectrum"]').click();
  await tick();
  assert.deepEqual(scopes(), ['summary', 'survey', 'power']);
});

test('all views updates availability in place and withholds old counts on resume', async t => {
  const { root, requests, calls, setHidden, advance } = stalledPanel(t);
  const { list, toggle } = pagedViews(root);
  const hint = view => list.querySelector('[value="' + view + '"] small').textContent;
  const survey = { id: 'private-label', state: 'fresh', measured_at: empty.at };
  const old = { ...survey, id: 'earlier', state: 'stale' };
  toggle.click();
  const events = list.lastElementChild;
  events.focus();
  const descriptions = list.textContent;
  assert.equal(hint('spectrum'), 'Live power or a sample');
  calls[0].resolve({ ...live, sweep_sources: [survey, old], recent_rises: [exportRise] });
  await tick();
  assert.equal(root.activeElement, events);
  assert.equal(hint('spectrum'), 'Live power available');
  assert.equal(hint('surveys'), '1 recent survey');
  assert.equal(hint('events'), '1 event in history');
  assert.doesNotMatch(list.textContent, /private-label|receiver-1|sdr|garage/);
  await advance(1);
  calls[1].resolve({ ...empty, feed_enabled: true, power_sources: [live.power_sources[1]],
    sweep_sources: [old], recent_rises: [] });
  await tick();
  assert.equal(root.activeElement, events);
  assert.equal(hint('spectrum'), 'No recent power readings');
  assert.equal(hint('surveys'), 'No recent surveys');
  assert.equal(hint('events'), 'No recent power events');
  setHidden(true);
  assert.equal(list.textContent, descriptions);
  setHidden(false);
  assert.equal(list.textContent, descriptions);
  calls[2].resolve(empty);
  await tick();
  assert.equal(hint('spectrum'), 'Try a sample chart');
  assert.equal(hint('surveys'), 'Recorded frequency sweeps');
  assert.equal(hint('events'), 'Recent power increases');
  assert.deepEqual(requests.map(r => r.view), ['summary', 'summary', 'summary']);
});

test('changing accounts cancels an uncommitted tab choice without requesting it', async t => {
  const { root, setViewer, requests } = mount(t, () => live);
  await tick();
  const { tabs } = pagedViews(root);
  const overview = tabs.firstElementChild;
  overview.focus();
  for (const key of ['End', 'ArrowLeft']) {
    root.activeElement.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key, bubbles: true }));
  }
  assert.equal(root.activeElement.id, 'tab-surveys');
  setViewer({ ...adminViewer, id: 'another-admin' });
  await tick();
  assert.equal(root.activeElement, overview);
  assert.equal(tabs.querySelector('[aria-describedby]'), null);
  assert.equal(tabs.querySelector('[tabindex="0"]'), overview);
  assert.deepEqual(requests.map(r => r.view), ['summary', 'summary']);
});

test('all views closes on arrow navigation, account changes and loss of access', async t => {
  const { root, setViewer, requests } = mount(t, () => live);
  await tick();
  const { tabs, next, toggle, list } = pagedViews(root);
  toggle.click();
  next.click();
  assert.ok(list.hidden);
  toggle.click();
  list.lastElementChild.focus();
  setViewer({ ...adminViewer, id: 'another-admin' });
  await tick();
  assert.ok(list.hidden);
  assert.equal(root.activeElement, tabs.firstElementChild);
  toggle.click();
  list.lastElementChild.focus();
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(root.activeElement.id, 'signal-status');
  const count = requests.length;
  toggle.click();
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  assert.ok(list.hidden && !list.childElementCount);
  await tick();
  assert.equal(requests.length, count);
  setViewer(adminViewer);
  await tick();
  assert.ok(list.hidden);
  assert.equal(root.activeElement, tabs.firstElementChild);
});

test('five full labels fit before the tab bar spends space on scroll controls', async t => {
  const {root,requests} = mount(t, () => empty);
  await tick();
  const get = id => root.getElementById(id);
  const tabs = get('workspaces'), rail = get('view-scroll'), next = get('views-next');
  const current = get('tab-overview');
  const before = requests.length;
  let width = 560;
  Object.defineProperty(get('view-nav'), 'clientWidth', {get: () => width});
  Object.defineProperty(tabs, 'offsetWidth', {get: () => tabs.hasAttribute('data-compact') ? 500 : 700});
  rail.getBoundingClientRect = () => ({left:0,right:width - 100});
  for (const [i,tab] of Array.from(tabs.children).entries()) {
    tab.getBoundingClientRect = () => ({width:100,left:i*100,right:i*100+100});
  }
  current.click();
  assert.ok(next.hidden && get('views-back').hidden);
  assert.ok(get('views-all').hidden);
  get('views-all').click();
  assert.ok(get('view-list').hidden);
  assert.ok(tabs.hasAttribute('data-compact') && !tabs.hasAttribute('data-paged'));
  width = 700;
  current.click();
  assert.ok(next.hidden && !tabs.hasAttribute('data-compact'));
  width = 480;
  current.click();
  assert.ok(!next.hidden && !get('views-back').hidden);
  assert.ok(tabs.hasAttribute('data-compact') && tabs.hasAttribute('data-paged'));
  assert.equal(requests.length,before);
});

test('selecting the active tab keeps scanner comparisons and the section list intact', async t => {
  const a = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',state:'no_selected'};
  const data = {...empty,ble:{state:'fresh',count:0,scanners:3},
    receiver_paths:pathView(a,{...a,source:'BLE scanner 2'},{...a,source:'BLE scanner 3'})};
  const {root,dom,requests} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const before = requests.length;
  const tab = get('tab-sources'), toggle = get('source-nav-toggle');
  toggle.click();
  assert.equal(toggle.getAttribute('aria-expanded'),'true');
  tab.click();
  assert.equal(toggle.getAttribute('aria-expanded'),'true');
  toggle.click();
  get('scanner-review-open').click();
  get('scanner-pair-toggle').click();
  const first = get('scanner-first');
  first.selectedIndex = 2;
  first.dispatchEvent(new dom.window.Event('change'));
  const table = get('scanner-pair-result').querySelector('table');
  assert.match(table.textContent,/BLE scanner 3/);
  tab.focus();
  tab.querySelector('svg').dispatchEvent(new dom.window.MouseEvent('click',{bubbles:true}));
  assert.equal(root.activeElement,tab);
  assert.ok(!get('scanner-review').hidden);
  assert.equal(get('scanner-pair-result').querySelector('table'),table);
  assert.equal(first.selectedIndex,2);
  get('tab-overview').click();
  assert.ok(get('scanner-review').hidden && !table.isConnected);
  assert.equal(requests.length,before);
});

test('empty data never implies protection or draws a fake spectrum', async t => {
  const { root } = mount(t, () => empty);
  await tick();
  assert.match(root.querySelector('#signal-status').textContent, /No recent radio readings|Recorded survey only/);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.match(root.querySelector('#rf-empty').textContent, /collector|receiver/i);
  assert.equal(root.querySelector('#wifi-hardware').hidden, true);
});

test('Overview channel details keep the result count and separate signal scales without navigating', async t => {
  const timers = controlTimers(t);
  const source = structuredClone(live.wifi_sources[0]);
  source.id = 'loft';
  const channel = source.interfaces[0].channels[0];
  Object.assign(channel, { count: 3, median_dbm: -57.25, strongest_dbm: -57.25,
    relative_signal: { count: 2, median: 62.5, strongest: 80 } });
  const { root, requests } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const list = root.getElementById('overview-wifi-bars');
  const summary = list.querySelector('summary');
  assert.ok(summary);
  assert.match(summary.textContent, /Channel 1.*3 results/);
  assert.equal(summary.querySelector('meter').value, 3);
  assert.match(summary.getAttribute('aria-label'), /2,?412 MHz/);
  summary.click();
  assert.ok(list.querySelector('details').open);
  assert.equal(requests.length, 1);
  assert.equal(root.querySelector('#wifi-channel-bars details').open, false);
  assert.match(list.textContent, /2,?412 MHz.*1 reading in dBm.*-57\.25 dBm.*2 adapter scores.*62\.5\/100.*80\/100/s);
  const meter = list.querySelector('meter');
  await timers.advance(1);
  assert.equal(list.querySelector('meter'), meter);
  Object.assign(channel, { median_dbm: null, strongest_dbm: null,
    relative_signal: { count: 3, median: 0, strongest: 0 } });
  await timers.advance(1);
  assert.match(list.textContent, /3 adapter scores.*0\/100/);
  assert.doesNotMatch(list.textContent, /dBm/);
  assert.ok(list.querySelector('details').open);
});

test('Overview channel details retain counts but never turn invalid readings into a signal measurement', async t => {
  const timers = controlTimers(t);
  const source = structuredClone(live.wifi_sources[0]);
  const radio = source.interfaces[0];
  const [base] = radio.channels;
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const list = root.getElementById('overview-wifi-bars');
  list.querySelector('summary').click();
  for (const invalid of [
    { relative_signal: { count: 3, median: 50, strongest: 60 } },
    { relative_signal: { count: 2, median: 80, strongest: 70 } },
    { relative_signal: { count: 1, median: 60, strongest: 62 } },
    { median_dbm: -128 }, { strongest_dbm: 1 }, { median_dbm: -50, strongest_dbm: -60 },
    { median_dbm: null, strongest_dbm: null },
  ]) {
    radio.channels = [{ ...base, ...invalid }];
    await timers.advance(1);
    assert.equal(list.querySelector('meter').value, 2);
    for (const id of ['overview-wifi-note', 'wifi-channel-chart-note']) {
      assert.match(root.getElementById(id).textContent, /No signal readings for this channel/);
    }
    assert.match(list.querySelector('details').textContent, /Signal unavailable/);
    for (const id of ['overview-wifi-bars', 'wifi-channel-bars', 'wifi-rows']) {
      const row = root.getElementById(id);
      assert.doesNotMatch(row.textContent, /dBm|\/100/);
      assert.match(row.textContent, /—/);
    }
    assert.equal(root.getElementById('measure-signal').textContent, 'No report');
  }
  radio.channels = [{ ...base, median_dbm: -127, strongest_dbm: 0 }];
  await timers.advance(1);
  assert.match(list.textContent, /-127 dBm.*0 dBm/);
  assert.match(root.getElementById('overview-wifi-note').textContent, /Open the channel to see signal strength/);
  assert.doesNotMatch(list.textContent, /Signal unavailable/);
  assert.equal(root.getElementById('measure-channel').textContent, '-127 dBm');
  radio.channels.push({ ...base, channel: 6, frequency_mhz: 2437, median_dbm: null, strongest_dbm: null });
  await timers.advance(1);
  for (const id of ['overview-wifi-note', 'wifi-channel-chart-note']) {
    assert.match(root.getElementById(id).textContent, /any available signal readings/);
  }
  assert.equal(list.querySelectorAll('details').length, 2);
  assert.match(list.lastElementChild.textContent, /Signal unavailable/);
});

test('Overview channel details track the exact frequency through ranking changes and close on replacement', async t => {
  const timers = controlTimers(t);
  const source = structuredClone(live.wifi_sources[0]);
  source.id = 'loft';
  const radio = source.interfaces[0];
  const [base] = radio.channels;
  radio.channel_revision = 1;
  radio.interface_revision = 1;
  radio.channels = [base, { ...base, band:'6 GHz', frequency_mhz:5955, count:5 },
    ...[915.005, 915.006].map((frequency_mhz, i) => ({...base, channel:null, frequency_mhz, count:4-i}))];
  const { root } = mount(t, () => ({ ...empty, wifi_sources:[source] }));
  const get = id => root.getElementById(id);
  await tick();
  const list = get('overview-wifi-bars');
  const open = frequency => {
    const details = list.querySelector('[data-frequency="' + frequency + '"] details');
    details.open = true;
    const action = details.querySelector('summary');
    action.focus();
    return action;
  };
  assert.equal(list.children.length, 3);
  const first = open(915.005);
  base.count = 7;
  await timers.advance(1);
  assert.equal(root.activeElement, first);
  assert.ok(first.parentElement.open);
  assert.equal(list.lastElementChild.querySelector('summary'), first);
  assert.equal(list.firstElementChild.querySelector('details').open, false);
  radio.channels[3].count = 6;
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(list.querySelector('details[open]'), null);
  for (const field of ['interface_revision', 'channel_revision']) {
    open(5955);
    radio[field]++;
    await timers.advance(1);
    assert.equal(root.activeElement, get('go-sources'));
    assert.equal(list.querySelector('details[open]'), null);
  }
  open(2412);
  source.state = 'stale';
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(list.children.length, 0);
});

test('overview leads with observed channels, never with a missing spectrum receiver', async t => {
  let snapshot = { ...empty, wifi_sources: live.wifi_sources, ble: live.ble, trends: live.trends };
  const { root, requests } = mount(t, () => snapshot);
  await tick();
  assert.match(root.querySelector('#signal-status').textContent, /Wi-Fi and Bluetooth activity/);
  assert.match(root.querySelector('#signal-detail').textContent, /Wi-Fi uses saved results.*Bluetooth counts addresses seen in the last minute/);
  const plot = root.querySelector('#overview-wifi-plot');
  assert.equal(plot.hidden, false);
  assert.match(plot.textContent, /Wi-Fi results by channel.*Channel 1.*2 results/s);
  assert.equal(plot.querySelector('meter').value, 2);
  assert.equal(plot.querySelectorAll('img').length, 0);
  assert.equal(requests.length, 1);
  snapshot = { ...live };
  root.querySelector('#refresh').click();
  await tick();
  assert.match(root.querySelector('#signal-status').textContent, /Sustained power rise/);
  snapshot = { ...empty, wifi_sources: [{ ...live.wifi_sources[0], state: 'stale' }] };
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(plot.hidden, true);
  assert.equal(plot.querySelectorAll('meter').length, 0);
  assert.equal(root.querySelector('#signal-status').textContent, 'No recent radio readings');
});

test('Thread setup shows entry state without claiming reception and clears after expiry or logout', async t => {
  const base = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'thread_router', state: 'loaded',
    routers: 1, check_age_s: 3, basis: 'cache_check', coverage: 'partial', loaded: 1, eligible: 3,
    entry_states: [['setup_retry', 1], ['setup_error', 1]] };
  let paths = pathView({ ...base, family: 'zigbee', state: 'not_configured', coverage: undefined }, base);
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  const update = async row => {
    paths = pathView(row);
    get('refresh').click();
    await tick();
  };
  const list = get('setup-preview');
  assert.equal(get('mesh-preview').hidden, true);
  assert.equal(get('trend-title').textContent, 'Integration status');
  assert.match(list.textContent, /Thread border router.*1 of 3 entries loaded.*Setup failed for 1 entry\. Home Assistant will retry setup for another entry\./s);
  assert.match(get('trend-note').textContent, /no recent signal reading/i);
  assert.doesNotMatch(get('signal-status').textContent, /reporting|diagnostics available/i);
  assert.equal(get('measure-power').textContent, 'No report');
  assert.equal(get('go-sources').textContent, 'Check setup');
  get('go-sources').click();
  assert.equal(root.activeElement.id, 'paths-table');
  assert.equal(root.querySelector('[data-mesh-setup]'), get('coverage-rows').children[1]);
  assert.match(get('coverage-rows').textContent, /Retry scheduled.*Setup failed/);
  assert.equal(requests.length, 1);
  get('tab-overview').click();
  const loaded = { ...base, coverage: undefined, entry_states: undefined };
  await update(loaded);
  assert.match(list.textContent, /1 loaded OTBR entry/);
  assert.doesNotMatch(list.textContent, /Retry|failed/);
  await update({ ...loaded, state: 'not_loaded', entry_states: [['setup_retry', 2]] });
  assert.match(list.textContent, /Home Assistant will retry setup for 2 entries\./);
  await update({ ...loaded, state: 'not_loaded', entry_states: [['migration_error', 1], ['setup_retry', 1]] });
  assert.match(list.textContent, /couldn’t migrate 1 entry\. Home Assistant will retry setup for another entry\./);
  await update({ ...loaded, state: 'not_loaded', entry_states: [['setup_in_progress', 1]] });
  assert.match(list.textContent, /1 entry is starting\./);
  assert.doesNotMatch(list.textContent, /not loaded|retry|failed/i);
  await update({ ...loaded, state: 'not_loaded', entry_states: [['failed_unload', 2], ['unload_in_progress', 1]] });
  assert.match(list.textContent, /couldn’t unload 2 entries\. They may still be running\. Home Assistant is unloading 1 entry\./);
  await update({ ...loaded, state: 'not_loaded', entry_states: [['not_loaded', 1], ['unknown', 2]] });
  assert.match(list.textContent, /1 entry hasn’t loaded\. No status for 2 entries\./);
  assert.doesNotMatch(list.textContent, /1 loaded OTBR/);
  await update({ ...base, state: 'stale' });
  assert.equal(list.childElementCount, 0);
  assert.equal(get('trend-empty').hidden, false);
  assert.doesNotMatch(get('coverage-rows').textContent, /Retry scheduled|Setup failed/);
  await update(base);
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.equal(list.childElementCount, 0);
  assert.doesNotMatch(get('page-overview').textContent, /OTBR|retry setup|Setup failed|No status for/);
});

test('setup pages reveal later failures and follow the focused integration across refreshes', async t => {
  const timers = controlTimers(t);
  const closed = { kind: 'mesh_cache', scope: 'ha_mesh', state: 'unavailable', server_connected: false };
  const controllers = [1, 2, 3, 4].map(n => ({ ...closed, family: 'zwave', source: 'Controller ' + n }));
  const servers = [1, 2].map(n => ({ ...closed, family: 'matter', source: 'Matter server ' + n }));
  const thread = { kind: 'mesh_cache', scope: 'ha_mesh', state: 'not_loaded', family: 'thread_router',
    entry_states: [['setup_error', 1]] };
  let rows = [...controllers, ...servers, thread];
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  const get = id => root.getElementById(id);
  await tick();
  const list = get('setup-preview'), range = get('overview-setup-range');
  const next = get('overview-setup-next'), back = get('overview-setup-back');
  const links = () => [...list.querySelectorAll('.mesh-action:not([hidden])')];
  assert.equal(get('signal-status').textContent, 'Check OpenThread Border Router');
  assert.equal(range.textContent, 'Reports 1–4 of 7');
  assert.equal(list.childElementCount, 4);
  assert.equal(links().length, 1);
  assert.equal(next.getAttribute('aria-controls'), list.id);
  assert.equal(back.getAttribute('aria-disabled'), 'true');
  next.focus();
  next.click();
  next.click();
  assert.equal(root.activeElement, next);
  assert.equal(range.textContent, 'Reports 5–7 of 7');
  assert.equal(next.getAttribute('aria-disabled'), 'true');
  assert.deepEqual(links().map(a => a.textContent), ['View Matter', 'View OpenThread Border Router']);
  assert.match(list.textContent, /Matter server 1.*Matter server 2.*Setup failed for 1 entry/);
  assert.equal(requests.length, 1);
  await timers.advance(1);
  assert.equal(range.textContent, 'Reports 5–7 of 7');
  links()[1].focus();
  rows = [thread, ...controllers, ...servers];
  await timers.advance(1);
  assert.equal(range.textContent, 'Reports 1–4 of 7');
  assert.equal(root.activeElement, links()[0]);
  assert.equal(root.activeElement.textContent, 'View OpenThread Border Router');
  next.focus();
  next.click();
  rows = servers;
  await timers.advance(1);
  assert.ok(get('overview-setup-pages').hidden);
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(range.textContent, '');
  assert.doesNotMatch(get('signal-status').textContent, /OpenThread/);
  rows = [...controllers, ...servers, thread];
  await timers.advance(1);
  assert.equal(range.textContent, 'Reports 1–4 of 7');
  next.click();
  rows = [{ ...thread, family: 'zigbee', state: 'reported', lqi: [10, 35] }, ...rows];
  await timers.advance(1);
  assert.ok(list.hidden && get('overview-setup-pages').hidden);
  assert.equal(range.textContent + list.textContent, '');
  rows.shift();
  await timers.advance(1);
  next.focus();
  next.click();
  setViewer({ id:'guest', is_admin:false });
  next.click();
  assert.ok(list.hidden && get('overview-setup-pages').hidden);
  assert.equal(range.textContent + list.textContent, '');
  assert.equal(root.activeElement, get('signal-status'));
});

test('check setup opens the displayed page unless a confirmed integration failure takes priority', async t => {
  const timers = controlTimers(t);
  const closed = { kind: 'mesh_cache', scope: 'ha_mesh', state: 'unavailable', server_connected: false };
  const controllers = [1, 2, 3, 4].map(n => ({ ...closed, family: 'zwave', source: 'Controller ' + n }));
  const thread = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'thread_router', state: 'not_loaded' };
  const server = { ...closed, family:'matter', source:'Matter server 1' };
  let paths = pathView(...controllers, server, { ...thread, entry_states: [['setup_retry', 1]] });
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths:paths }));
  const get = id => root.getElementById(id);
  await tick();
  const jumps = [];
  const open = () => {
    for (const tr of get('coverage-rows').children) tr.scrollIntoView = () => jumps.push(tr);
    get('go-sources').click();
    assert.equal(root.activeElement, get('paths-table'));
    get('tab-overview').click();
  };
  assert.equal(get('signal-status').textContent, 'No recent mesh readings');
  assert.ok(get('trend-note').hidden);
  get('overview-setup-next').click();
  open();
  assert.match(jumps.at(-1).textContent, /Matter server 1/);
  get('overview-setup-back').click();
  paths = pathView(...controllers, server, { ...thread, entry_states: [['migration_error', 1]] });
  await timers.advance(1);
  assert.equal(get('signal-status').textContent, 'Check OpenThread Border Router');
  assert.equal(get('overview-setup-range').textContent, 'Reports 1–4 of 6');
  open();
  assert.match(jumps.at(-1).textContent, /Thread border router.*Migration failed/);
  assert.equal(requests.length, 2);
});

test('a repeated Matter setup error keeps the focused server page after a poll', async t => {
  const timers = controlTimers(t);
  const base = { kind:'mesh_cache', scope:'ha_mesh' };
  const controllers = [1, 2, 3].map(n => ({ ...base, family:'zwave', source:'Controller ' + n,
    state:'unavailable', server_connected:false }));
  const servers = [1, 2].map(n => ({ ...base, family:'matter', source:'Matter server ' + n,
    state:'partial', cache_limit:'nodes', coverage:'partial', loaded:2, eligible:3, entry_states:[['setup_error',1]] }));
  let rows = [...controllers, ...servers];
  const { root } = mount(t, () => ({ ...empty, receiver_paths:pathView(...rows) }));
  await tick();
  const get = id => root.getElementById(id);
  assert.equal(get('signal-status').textContent, 'Check Matter');
  get('overview-setup-next').click();
  const link = () => get('setup-preview').querySelector('.mesh-action:not([hidden])');
  link().focus();
  await timers.advance(1);
  assert.equal(get('overview-setup-range').textContent, 'Report 5 of 5');
  assert.match(get('setup-preview').textContent, /Matter server 2/);
  assert.equal(root.activeElement, link());
  rows = [servers[1], ...controllers, servers[0]];
  await timers.advance(1);
  assert.equal(get('overview-setup-range').textContent, 'Reports 1–4 of 5');
  assert.equal(root.activeElement, link());
  assert.equal(root.activeElement.textContent, 'View Matter');
  rows.push({ ...base, family:'zigbee', state:'not_loaded', entry_states:[['failed_unload', 1]] });
  await timers.advance(1);
  assert.equal(get('signal-status').textContent, 'Check 2 integrations');
});

test('mesh setup rejects inconsistent counts and yields to device evidence', async t => {
  const setup = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'thread_router', state: 'not_loaded' };
  const report = { ...setup, family: 'zigbee', state: 'reported', lqi: [12, 12] };
  let paths = pathView(setup, report);
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  assert.equal(root.querySelector('#trend-title').textContent, 'Device diagnostics');
  assert.equal(root.querySelector('#go-sources').textContent, 'View diagnostics');
  for (const entry_states of [[['setup_retry', true]], [['setup_retry', 5]], [['setup_retry', 1], ['setup_retry', 1]], [['private-fixture', 1]], [[null, 1]], [null]]) {
    paths = pathView({ ...setup, entry_states });
    root.querySelector('#refresh').click();
    await tick();
    assert.doesNotMatch(root.textContent, /private-fixture|Retry scheduled/);
  }
});

test('Matter channels count each node once per channel in both views', async t => {
  const thread = {kind:'mesh_cache', scope:'ha_mesh', family:'matter_thread', state:'reported',
    channels:[11,26], channel_reports:2, channel_nodes:[[11,1],[26,2]]};
  const wifi = {...thread, family:'matter_wifi', channels:[1,6], channel_nodes:[[1,1],[6,1]]};
  let paths = pathView(thread, wifi);
  const {root, setViewer} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  const views = ['#mesh-preview','#coverage-rows'].map(selector => root.querySelector(selector));
  const refresh = async changes => {
    paths = pathView({...wifi, ...changes});
    root.querySelector('#refresh').click();
    await tick();
  };
  for (const view of views) {
    const charts = [...view.querySelectorAll('.matter-channels')];
    assert.equal(charts.length, 2);
    const meters = charts.flatMap(chart => [...chart.querySelectorAll('meter')]);
    assert.deepEqual(meters.map(m => m.getAttribute('aria-valuetext')).sort(),
      ['1 of 2 nodes','1 of 2 nodes','1 of 2 nodes','2 of 2 nodes']);
    assert.ok(meters.some(m => m.getAttribute('aria-label') === 'Channel 26: 2'));
    assert.equal(view.textContent.split('A node can appear').length, 2);
  }
  for (const channel_nodes of [null, [], [[1,1]], [[1,1],[1,1]], [[1,1],[6,0]],
    [[1,true],[6,1]], [[1,3],[6,1]], [[1,1],['private',1]], [[1,1],[6,1,1]]]) {
    await refresh({channel_nodes});
    for (const view of views) {
      assert.equal(view.querySelector('.matter-channels'), null);
      assert.match(view.textContent, /Channels 1, 6/);
      assert.doesNotMatch(view.textContent, /private/);
    }
  }
  for (const change of [{state:'stale'}, {channel_reports:3}, {channels_truncated:true},
    {channels:[1,1],channel_nodes:[[1,1],[1,1]]}, {channels:[6,1],channel_nodes:[[6,1],[1,1]]}]) {
    await refresh(change);
    for (const view of views) assert.equal(view.querySelector('.matter-channels'), null);
  }
  const channels = Array.from({length:16}, (_, i) => i+1);
  await refresh({channels, channels_truncated:true, channel_reports:17, channel_nodes:channels.map(ch => [ch,1])});
  for (const view of views) {
    assert.equal(view.querySelectorAll('.matter-channels meter').length, 16);
    assert.equal(view.querySelector('.matter-channels meter').getAttribute('aria-valuetext'), '1 of 17 nodes');
    assert.match(view.textContent, /Only the first 16 channels/);
  }
  setViewer({id:'limited',is_admin:false});
  await tick();
  for (const view of views) assert.equal(view.querySelector('.matter-channels'), null);
});

test('Matter Wi-Fi keeps each signal range with its channel in both views and search', async t => {
  const wifi = {kind:'mesh_cache', scope:'ha_mesh', family:'matter_wifi', state:'reported', source:'Matter server 1',
    channels:[1,6,11], channel_nodes:[[1,2],[6,6],[11,1]], channel_reports:8, rssi_dbm:[-71,-53], rssi_reports:5,
    channel_rssi_dbm:[[1,2,-71,-64],[6,3,-61,-53]]};
  let paths = pathView(wifi);
  const {root, setViewer} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  const get = id => root.getElementById(id);
  const views = [get('mesh-preview'),get('coverage-rows')];
  const refresh = async changes => {
    paths = pathView({...wifi, ...changes});
    get('refresh').click();
    await tick();
  };
  const visible = term => {
    const field = get('path-filter');
    field.value = term;
    field.dispatchEvent(new dom.window.Event('input'));
    return !!get('coverage-rows').querySelector('tr:not([hidden])');
  };
  for (const view of views) {
    assert.deepEqual([...view.querySelectorAll('.channel-signal')].map(line => line.textContent),
      ['-71 to -64 dBm 2 nodes','-61 to -53 dBm 3 of 6 nodes','No matching signal reading']);
    assert.match(view.textContent, /Signal -71 to -53 dBm 5 nodes/);
  }
  assert.match(get('matter-guide').textContent, /same endpoint/);
  assert.ok(!get('path-channel-tip').hidden && !get('path-channel-tip').querySelector('span').hidden);
  for (const term of ['= -61 dBm','channel 6 = −61 dBm','<= -64 dBm channel 1','channel 6 > -54 dBm']) {
    assert.equal(visible(term), true, term);
  }
  for (const term of ['= -60 dBm','channel 1 = -61 dBm','channel 6 < -62 dBm','channel 11 > -100 dBm']) {
    assert.equal(visible(term), false, term);
  }
  visible('');
  await refresh({channel_rssi_dbm:[]});
  assert.ok(!get('path-channel-tip').hidden && get('path-channel-tip').querySelector('span').hidden);
  for (const view of views) assert.match(view.textContent, /No signal readings match these channels/);
  assert.equal(visible('channel 1 = -71 dBm'), false);
  assert.equal(visible('= -71 dBm'), true);
  visible('');
  const single = {channels:[1], channel_reports:2, channel_nodes:undefined, channel_rssi_dbm:[[1,2,-71,-64]]};
  await refresh(single);
  for (const view of views) assert.equal(view.querySelector('.channel-signal').textContent, '-71 to -64 dBm 2 nodes');
  await refresh({...single, rssi_reports:2, rssi_dbm:[-71,-64]});
  for (const view of views) {
    assert.equal(view.querySelector('.channel-signal'), null);
    assert.equal(view.textContent.match(/-71 to -64 dBm/g).length, 1);
  }
  assert.equal(visible('channel 1 = -64 dBm'), true);
  visible('');
  for (const channel_rssi_dbm of [null, undefined, [[1,1,-71]], [[1,1,-71,-64],[1,1,-70,-64]],
    [[6,3,-53,-61]], [[1,3,-71,-64]], [[11,1,-80,-70]], [[2,1,-71,-64]], [[1,true,-71,-64]],
    [[1,2,-71,-64],[6,5,-61,-53]], [[6,1,-61,'private-fixture']]]) {
    await refresh({channel_rssi_dbm});
    for (const view of views) {
      assert.equal(view.querySelector('.channel-signal'), null);
      assert.equal(view.querySelectorAll('.matter-channels meter').length, 3);
      assert.doesNotMatch(view.textContent, /private-fixture|No signal readings match/);
    }
    assert.equal(visible('channel 6 = -53 dBm'), false);
    visible('');
  }
  for (const changes of [{state:'stale'}, {scope:'relay'}, {rssi_reports:0}, {channels_truncated:true}]) {
    await refresh(changes);
    for (const view of views) assert.equal(view.querySelector('.channel-signal'), null);
  }
  const channels = Array.from({length:16}, (_, i) => i+1);
  await refresh({channels, channels_truncated:true, channel_reports:17, channel_nodes:channels.map(ch => [ch,1]),
    channel_rssi_dbm:[[16,1,-61,-61]]});
  assert.equal(visible('channel 16 = -61 dBm'), true);
  assert.equal(visible('channel 1 = -61 dBm'), false);
  setViewer({id:'limited',is_admin:false});
  await tick();
  for (const view of views) assert.equal(view.querySelector('.channel-signal'), null);
  assert.doesNotMatch(get('matter-guide').textContent, /same endpoint/);
  assert.ok(get('path-channel-tip').hidden);
});

test('receiver searches use the exact displayed mesh channel, including zero and older reports', async t => {
  const mesh = {kind:'mesh_cache', scope:'ha_mesh', state:'reported'};
  const wifi = {...mesh, family:'matter_wifi', source:'Matter server 1', channels:[11,65534],
    rssi_dbm:[-81,-55], rssi_reports:2};
  const bridge = {...mesh, family:'matter_thread', source:'Matter server 2', channels:[11,15],
    channel_reports:3, channel_nodes:[[11,1],[15,2]]};
  const controller = {...mesh, family:'zwave', source:'Controller 1',
    background_dbm:[[0,-90]], background_status:[[2,'saturated']]};
  const zigbee = {...mesh, family:'zigbee', state:'no_data', network_channel:15, tx_power_dbm:1};
  let paths = pathView(wifi,bridge,controller,zigbee);
  const {root, requests} = mount(t, () => ({...empty, receiver_paths:paths}), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const field = get('path-filter');
  const results = term => {
    field.value = term;
    field.dispatchEvent(new dom.window.Event('input'));
    return [...get('coverage-rows').querySelectorAll('tr:not([hidden])')].map(tr => tr.cells[0].firstChild.textContent);
  };
  assert.deepEqual(results('channel 1'), []);
  assert.deepEqual(results('Channel 11'), ['Matter server 1','Matter server 2']);
  assert.deepEqual(results('channel 65534'), ['Matter server 1']);
  assert.deepEqual(results('Thread channel 15'), ['Matter server 2']);
  assert.equal(results('channel 15').length, 2);
  assert.deepEqual(results('channel 0'), ['Controller 1']);
  assert.deepEqual(results('channel 2'), ['Controller 1']);
  assert.deepEqual(results('channel 0 < -80 dBm'), []);
  assert.deepEqual(results('channel 11 < -70 dBm'), []);
  assert.deepEqual(results('channel 11 channel 15'), []);
  assert.match(get('path-count').textContent, /one channel/);
  assert.deepEqual(results('channel 11'), ['Matter server 1','Matter server 2']);
  assert.equal(requests.length, 1);
  paths = pathView({...wifi, state:'stale'}, {...bridge,channels:[15]}, {...controller, state:'unavailable'},
    {...zigbee, network_channel:5});
  get('refresh').click();
  await tick();
  assert.equal(field.value, 'channel 11');
  assert.equal(get('coverage-rows').querySelectorAll('tr:not([hidden])').length, 0);
  assert.deepEqual(results('channel 5'), []);
  assert.deepEqual(results('channel 2'), []);
  assert.deepEqual(results('channel 15'), ['Matter server 2']);
});

test('Matter Thread roles require current channel evidence and administrator access', async t => {
  const labels = ['Unassigned', 'Sleepy end device', 'End device', 'Router-eligible end device', 'Router', 'Leader'];
  const thread = {kind:'mesh_cache', scope:'ha_mesh', family:'matter_thread', state:'reported',
    channels:[11,26], channel_reports:2, thread_roles:labels.map((_, i) => [i+1, i%2+1])};
  let paths = pathView(thread);
  const {root, setViewer} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  const views = ['#mesh-preview','#coverage-rows'].map(selector => root.querySelector(selector));
  for (const view of views) {
    for (const [i, label] of labels.entries()) {
      assert.ok(view.textContent.includes('Role · ' + label + ' ' +
        (i % 2 ? '2 nodes' : '1 node')));
    }
  }
  assert.match(views[1].textContent, /roles can change.*don’t tell you which border router or route/);
  const refresh = async changes => {
    paths = pathView({...thread, ...changes});
    root.querySelector('#refresh').click();
    await tick();
  };
  for (const bad of [null, [[0,1]], [[7,1]], [[3,3]], [[1,true]], [[1,1],[1,1]], [[3,1],[2,1]], [['private',1]], [[]]]) {
    await refresh({thread_roles:bad});
    for (const view of views) {
      assert.match(view.textContent, /Channels 11, 26/);
      assert.doesNotMatch(view.textContent, /Role ·|private|Cached roles/);
    }
  }
  for (const change of [{state:'stale'}, {channels:[11,27]}, {channels:Array(17).fill(11)}, {channel_reports:null}, {family:'matter_wifi'}]) {
    await refresh(change);
    for (const view of views) assert.doesNotMatch(view.textContent, /Role ·|Cached roles/);
  }
  await refresh({});
  setViewer({id:'limited',is_admin:false});
  await tick();
  for (const view of views) assert.doesNotMatch(view.textContent, /Role ·|Cached roles/);
});

test('Matter Wi-Fi version counts require current channel context and known codes', async t => {
  const versions = ['a','b','g','n','ac','ax','ah'];
  const wifi = {kind:'mesh_cache', scope:'ha_mesh', family:'matter_wifi', state:'reported',
    channels:[6,11], channel_reports:2, wifi_versions:versions.map((_, code) => [code, code % 2 + 1])};
  let paths = pathView(wifi);
  const {root} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  const views = ['#mesh-preview','#coverage-rows'].map(selector => root.querySelector(selector));
  for (const view of views) {
    for (const [i, suffix] of versions.entries()) {
      assert.ok(view.textContent.includes('Wi-Fi 802.11' + suffix + ' ' +
        (i % 2 ? '2 nodes' : '1 node')));
    }
  }
  for (const bad of [null, [[7,1]], [[3,3]], [[0,true]], [[1,1],[1,1]], [[3,1],[2,1]], [['private',1]], [[]]]) {
    paths = pathView({...wifi, wifi_versions:bad});
    root.querySelector('#refresh').click();
    await tick();
    for (const view of views) {
      assert.match(view.textContent, /Channels 6, 11/);
      assert.doesNotMatch(view.textContent, /802\.11|private/);
    }
  }
  for (const change of [{state:'stale'}, {channels:[0]}, {channel_reports:null}, {family:'matter_thread'}]) {
    paths = pathView({...wifi, ...change});
    root.querySelector('#refresh').click();
    await tick();
    for (const view of views) assert.doesNotMatch(view.textContent, /802\.11/);
  }
});

test('Matter node counts follow individual fields in previews and paths', async t => {
  const wifi = {kind:'mesh_cache', scope:'ha_mesh', family:'matter_wifi', state:'reported',
    channels:[6,11], channel_reports:1, rssi_dbm:[-75,-52], rssi_reports:2,
    beacons_lost:[0,0], beacons_lost_reports:1, beacons_received:[3,17], beacons_received_reports:256};
  const thread = {kind:'mesh_cache', scope:'ha_mesh', family:'matter_thread', state:'reported',
    busy_errors:[0,2], busy_reports:3, fcs_errors:[0,0], fcs_reports:1, cca_reports:4, cca_errors:[0,10]};
  let paths = pathView(wifi, thread);
  const {root} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  const views = ['#mesh-preview','#coverage-rows'].map(selector => root.querySelector(selector));
  for (const view of views) {
    for (const pattern of [/Channels 6, 11.*1 node/, /-75 to -52 dBm.*2 nodes/, /Beacons lost 0.*1 node/,
        /Beacons received 3 to 17.*256 nodes/, /Busy channel errors 0 to 2.*3 nodes/, /Frame check failures 0.*1 node/,
        /Failed channel checks 0 to 10.*4 nodes/]) assert.match(view.textContent, pattern);
  }
  paths = pathView({...wifi, channel_reports:true, rssi_reports:257, beacons_lost_reports:0,
    beacons_received:null}, {...thread, state:'stale'});
  root.querySelector('#refresh').click();
  await tick();
  for (const view of views) {
    assert.match(view.textContent, /-75 to -52 dBm/);
    assert.doesNotMatch(view.textContent, /nodes?|Frame check failures|Beacons received/);
  }
});

test('Matter help follows visible fields and restores focus when readings expire', async t => {
  const timers = controlTimers(t);
  const thread = {kind:'mesh_cache', scope:'ha_mesh', family:'matter_thread', state:'reported',
    channels:[11], channel_reports:2, thread_roles:[[2,1]], fcs_errors:[0,0], fcs_reports:1,
    busy_errors:[-1,2], cca_errors:[0,1], cca_reports:true};
  let paths = pathView(thread);
  const {root, requests, setViewer} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  const guide = root.getElementById('matter-guide');
  const terms = () => [...guide.querySelectorAll('dt')].map(term => term.textContent);
  const summary = guide.querySelector('summary');
  summary.focus();
  summary.click();
  assert.ok(guide.open && !guide.hidden);
  assert.equal(requests.length, 1);
  assert.deepEqual(terms(), ['Node counts','Channel','Frame check failures','Sleepy end device','Reading the totals']);
  assert.match(guide.textContent, /count once.*FCS.*packet loss/);
  const lines = selector => [...root.querySelectorAll(selector + ' .node-reading')].map(el => el.textContent);
  assert.equal(root.querySelectorAll('#coverage-rows ul.mesh-readings > li').length, 3);
  assert.deepEqual(lines('#coverage-rows'), lines('#mesh-preview'));
  assert.deepEqual(lines('#coverage-rows'), ['Channel 11 2 nodes','Frame check failures 0 1 node','Role · Sleepy end device 1 node']);
  paths = pathView({...thread, family:'matter_wifi', channels:[6], rssi_dbm:[-66,-58]});
  await timers.advance(1);
  assert.ok(guide.open);
  assert.deepEqual(terms(), ['Node counts','Channel','Signal']);
  paths = pathView({...thread,state:'stale'});
  await timers.advance(1);
  assert.ok(guide.hidden && !guide.open);
  assert.deepEqual(terms(), []);
  assert.equal(root.activeElement.id, 'go-sources');
  paths = pathView(thread);
  await timers.advance(1);
  assert.ok(!guide.hidden && !guide.open);
  setViewer({id:'guest',is_admin:false});
  await tick();
  assert.ok(guide.hidden);
  assert.deepEqual(terms(), []);
});

test('a saved Matter signal cannot mask the local Wi-Fi monitor state', async t => {
  const timers = controlTimers(t);
  const matter = { kind: 'mesh_cache', scope: 'ha_mesh', source: 'Matter server 1', family: 'matter_wifi',
    basis: 'cache_check', state: 'reported', channels: [6], rssi_dbm: [-64, -64], check_age_s: 6 };
  const cache = { kind: 'wifi_cache', scope: 'core', source: null, state: 'disabled' };
  let wifi = [];
  const { root } = mount(t, () => ({ ...empty, wifi_sources: wifi, receiver_paths: pathView(matter, cache) }));
  await tick();
  const get = id => root.getElementById(id);
  assert.equal(get('overview-wifi').textContent, 'Local monitoring is off');
  assert.equal(get('overview-wifi-settings').hidden, false);
  assert.equal(get('go-sources').textContent, 'View diagnostics');
  assert.match(get('mesh-preview').textContent, /Matter · Wi-Fi.*-64 dBm/);
  for (const [state, expected] of [['waiting', 'Waiting for first check'], ['no_recent', 'No recent saved results'],
    ['no_interface', 'No Wi-Fi interface'], ['unavailable', 'Not accessible']]) {
    cache.state = state;
    wifi = state === 'unavailable' ? [{ id: 'radio-1', state, count: null }] : [];
    await timers.advance(1);
    assert.equal(get('overview-wifi').textContent, expected);
    assert.equal(get('overview-wifi-settings').hidden, true);
  }
  wifi = [{ id: 'radio-1', state: 'fresh', count: 0, channels: [] }];
  await timers.advance(1);
  assert.equal(get('overview-wifi').textContent, '0 saved Wi-Fi results');
});

test('mesh-only overview identifies cached diagnostics and leads to their first usable row', async t => {
  const thread = { kind: 'mesh_cache', scope: 'ha_mesh', source: 'Matter server 1', family: 'matter_thread',
    basis: 'cache_check', state: 'reported', channels: [18], check_age_s: 6 };
  const wifi = { ...thread, family: 'matter_wifi', channels: [6], rssi_dbm: [-64, -64] };
  const stale = { ...thread, channels: [22], state: 'stale' };
  let paths = pathView(stale, { ...wifi, channels: [], rssi_dbm: [-121, -5] }, thread, wifi);
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  assert.match(get('signal-status').textContent, /Cached diagnostics/);
  assert.match(get('signal-detail').textContent, /Home Assistant saved these reports/);
  assert.equal(get('overview-mesh').textContent, '2 diagnostic reports');
  assert.equal(get('overview-wifi').textContent, 'No saved Wi-Fi results');
  assert.deepEqual([...get('mesh-preview').lastElementChild.querySelectorAll('span')].map(el => el.textContent),
    ['Channel 6', 'Signal -64 dBm']);
  assert.equal(get('trend-empty').hidden, true);
  assert.match(get('trend-note').textContent, /doesn’t know when they were taken/i);
  const list = get('mesh-preview');
  assert.equal(list.hidden, false);
  assert.equal(list.childElementCount, 2);
  assert.match(list.textContent, /Matter · Thread.*Channel 18.*Matter · Wi-Fi.*-64 dBm/s);
  assert.doesNotMatch(list.textContent, /22|121/);
  assert.equal(get('go-sources').textContent, 'View diagnostics');
  get('go-sources').click();
  assert.equal(root.activeElement.id, 'paths-table');
  assert.equal(root.querySelector('[data-current-mesh]'), get('coverage-rows').children[2]);
  assert.equal(requests.length, 1);
  get('tab-overview').click();
  paths = pathView(stale);
  get('refresh').click();
  await tick();
  assert.equal(list.hidden, true);
  assert.equal(list.childElementCount, 0);
  assert.equal(get('trend-empty').hidden, false);
  assert.equal(get('go-sources').textContent, 'View data sources');
  paths = pathView(thread);
  get('refresh').click();
  await tick();
  assert.equal(list.childElementCount, 1);
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.equal(list.childElementCount, 0);
  assert.doesNotMatch(get('page-overview').textContent, /Matter server|Channel 18/);
});

test('mesh preview bounds reports, keeps partial coverage and yields to history', async t => {
  const row = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zigbee', state: 'reported',
    coverage: 'partial', loaded: 1, eligible: 2, lqi: [0, 0] };
  const receiver_paths = pathView(row, ...[1,2,3,4].map(i => ({ ...row, family: 'zwave', source: 'Controller ' + i, rx: 0 })));
  let trends = [];
  const { root } = mount(t, () => ({ ...empty, receiver_paths, trends }));
  await tick();
  const preview = root.querySelector('#mesh-preview');
  assert.equal(preview.childElementCount, 3);
  assert.match(preview.textContent, /Link quality 0.*1 of 2 entries loaded/);
  const range = root.getElementById('overview-mesh-range');
  assert.equal(range.textContent, 'Reports 1–3 of 5');
  root.getElementById('overview-mesh-next').click();
  assert.equal(range.textContent, 'Reports 4–5 of 5');
  assert.match(preview.textContent, /Controller 3.*Controller 4/);
  trends = [{ at: empty.at, wifi: 0, ble: null }];
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(preview.hidden, true);
  assert.equal(range.textContent, '');
  assert.equal(root.getElementById('overview-mesh-pages').hidden, true);
  assert.equal(root.querySelector('#trend-body').hidden, false);
});

test('mesh preview pages reach every server, open the visible report and follow changes in coverage', async t => {
  const base = { kind:'mesh_cache', scope:'ha_mesh', state:'reported' };
  const controllers = [1,2,3,4].map(i => ({...base, family:'zwave', source:'Controller ' + i, rx:0}));
  const matter = [1,2,3,4].flatMap(i => {
    const row = {...base, source:'Matter server ' + i, coverage:'partial', loaded:1, eligible:2,
      entry_states:[['migration_error',1]]};
    return [{...row, family:'matter_thread', channels:[15], channel_reports:1},
      {...row, family:'matter_wifi', channels:[6], channel_reports:1},
      {...row, family:'matter_ethernet', wired_reports:1}];
  });
  const all = [{...base, family:'zigbee', source:'ZHA', lqi:[0,0]}, ...controllers, ...matter];
  const stale = {...matter[0], state:'stale'};
  let paths = pathView(stale, ...all);
  const {root, requests, setViewer} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  const get = id => root.getElementById(id);
  const preview = get('mesh-preview'), pages = get('overview-mesh-pages');
  const range = get('overview-mesh-range'), back = get('overview-mesh-back'), next = get('overview-mesh-next');
  const sources = () => [...preview.children].map(item => item.children[1].textContent);
  const actions = id => get(id).querySelectorAll('.mesh-action:not([hidden])').length;
  assert.deepEqual([...range.htmlFor], [back.id, next.id]);
  assert.equal(back.getAttribute('aria-disabled'), 'true');
  back.click();
  const seen = sources();
  next.focus();
  for (let i = 1; i < 6; i++) {
    next.click();
    assert.equal(root.activeElement, next);
    assert.equal(actions('mesh-preview'), 1);
    seen.push(...sources());
  }
  assert.deepEqual(seen, all.map(row => row.source));
  assert.equal(next.getAttribute('aria-disabled'), 'true');
  next.click();
  assert.equal(range.textContent, 'Reports 16–17 of 17');
  back.click();
  assert.equal(range.textContent, 'Reports 13–15 of 17');
  const destinations = [];
  for (const row of get('coverage-rows').children) row.scrollIntoView = () => destinations.push(row);
  const filter = get('path-filter');
  filter.value = 'ZHA';
  filter.dispatchEvent(new filter.ownerDocument.defaultView.Event('input'));
  get('go-sources').click();
  assert.equal(root.activeElement, get('paths-table'));
  assert.equal(destinations.at(-1), get('coverage-rows').children[13]);
  assert.ok(!get('path-restore').hidden);
  assert.equal(requests.length, 1);
  get('tab-overview').click();
  const refresh = async (...rows) => {
    paths = pathView(...rows);
    get('refresh').click();
    await tick();
  };
  back.focus();
  await refresh(...controllers);
  assert.equal(range.textContent, 'Report 4 of 4');
  assert.deepEqual(sources(), ['Controller 4']);
  assert.equal(root.activeElement, back);
  await refresh(...matter.slice(0, 3).map(({family}) => ({
    ...base, family, state:'not_loaded', loaded:0, eligible:1, entry_states:[['migration_error',1]],
  })));
  assert.equal(pages.hidden, true);
  assert.equal(range.textContent, '');
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(actions('setup-preview'), 1);
  await refresh(...matter);
  assert.equal(range.textContent, 'Reports 1–3 of 12');
  assert.equal(actions('mesh-preview'), 1);
  next.click();
  assert.deepEqual(sources(), Array(3).fill('Matter server 2'));
  setViewer({id:'guest', is_admin:false});
  await tick();
  next.click();
  assert.ok(pages.hidden && preview.hidden);
  assert.equal(range.textContent + preview.textContent, '');
});

test('overview distinguishes a quiet receiver, delayed reports, paused intake and first setup', async t => {
  let snapshot = { ...live, alarm: false, power_sources: [{ id: 'one', state: 'observing' }] };
  const { root, requests } = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  await tick();
  assert.match(get('signal-status').textContent, /no sustained rise/i);
  assert.match(get('next-step-title').textContent, /Live power/i);
  for (const [data, explanation] of [
    [{ feed_enabled: true, power_sources: [{ id: 'one', state: 'stale' }] }, /out of date.*sender is running.*device connected to your receiver/],
    [{ feed_enabled: true }, /Home Assistant address and access key.*sender/],
    [{ receiver_health: { state: 'disabled', expected: 1 } }, /paused.*sender/i],
    [{}, /separate spectrum receiver/],
  ]) {
    snapshot = { ...empty, ...data };
    get('refresh').click();
    await tick();
    assert.match(get('next-step-detail').textContent, explanation);
    assert.equal(get('go-spectrum').dataset.live, 'false');
    assert.equal(get('example-spectrum').hidden, true);
  }
  assert.ok(requests.every(r => r.view === 'summary'));
});

test('signal disclosure keeps one scale, survives updates and releases focus when reports expire', async t => {
  const timers = controlTimers(t);
  const rows = [-61, -76, -85, -109, -50, -72, -88, 2].map((signal_dbm, i) => ({
    kind: 'ha_signal', scope: 'ha_entity', state: 'reported', basis: 'ha_report',
    source: 'HA signal ' + (i + 1), signal_dbm, at: empty.at - i,
  }));
  let snapshot = { ...live, receiver_paths: pathView(...rows) };
  const { root, requests, setViewer } = mount(t, () => snapshot);
  await tick();
  const get = id => root.getElementById(id);
  const toggle = get('sensor-toggle');
  const visible = () => [...get('sensor-readings').querySelectorAll('li:not([hidden]) meter')];
  assert.equal(toggle.hidden, false);
  assert.equal(toggle.textContent, 'Show all 8 sensors');
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  assert.equal(get('sensor-title').hidden, false);
  assert.match(get('sensor-preview').textContent, /reading itself may be older/);
  assert.equal(visible().length, 3);
  assert.deepEqual(visible().map(m => [m.min, m.max]), Array(3).fill([-110, 10]));
  const fourth = get('coverage-rows').children[3].querySelector('td[headers="path-time"]');
  assert.equal(fourth.querySelector('.signal-current-age').textContent, '3 s ago');
  assert.equal(fourth.textContent, 'Received by Home Assistant 3 s ago');
  toggle.focus();
  toggle.click();
  assert.equal(requests.length, 1);
  assert.equal(toggle.getAttribute('aria-expanded'), 'true');
  assert.deepEqual(visible().map(m => m.value), rows.map(r => r.signal_dbm));
  assert.ok(visible().every(m => m.min === -110 && m.max === 10));
  assert.match(visible()[3].getAttribute('aria-valuetext'), /-109 dBm.*\b3 s ago/);
  rows[4].signal_dbm = -44;
  await timers.advance(1);
  assert.equal(root.activeElement, toggle);
  assert.equal(visible()[4].value, -44);
  toggle.click();
  assert.equal(visible().length, 3);
  toggle.click();
  snapshot = { ...empty, receiver_paths: pathView(...rows.slice(0, 3)) };
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.ok(toggle.hidden);
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  snapshot = { ...empty, receiver_paths: pathView(...rows) };
  await timers.advance(1);
  assert.equal(visible().length, 3);
  toggle.click();
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(get('sensor-readings').childElementCount, 0);
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
});

test('sensor preview and details reject the same invalid reports and private labels', async t => {
  const report = { kind: 'ha_signal', scope: 'ha_entity', state: 'reported', basis: 'ha_report',
    source: 'HA signal 1', signal_dbm: -70, at: empty.at };
  const rows = [{ source: 'sensor.private_room' }, { signal_dbm: 101 }, { signal_dbm: -201 },
    { at: null }, { basis: 'sample' }, { scope: 'relay' }].map(change => ({ ...report, ...change }));
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  await tick();
  assert.equal(root.getElementById('sensor-preview').hidden, true);
  assert.equal(root.getElementById('coverage-rows').childElementCount, rows.length);
  assert.doesNotMatch(root.getElementById('coverage-rows').textContent, /private_room|dBm|Measured/);
  for (const row of root.getElementById('coverage-rows').children) {
    assert.equal(row.cells[2].textContent, 'Reading unavailable');
    assert.equal(row.cells[3].textContent, '—');
  }
});

function signalPair(index, latest, previous, seconds = 27) {
  return { kind: 'ha_signal', scope: 'ha_entity', state: 'reported', basis: 'ha_report',
    source: 'HA signal ' + index, signal_dbm: latest, at: empty.at - 7,
    previous_report: { at: empty.at - seconds, signal_dbm: previous } };
}

function sensorGap(index, issue) {
  return { kind: 'ha_signal', scope: 'ha_entity', state: issue === 'stale' ? 'stale' : 'unavailable',
    basis: 'ha_report', source: 'HA signal ' + index, at: empty.at - (issue === 'stale' ? 126 : 36),
    ...(issue && issue !== 'stale' ? { reading_issue: issue } : {}) };
}

test('sensor gaps show why a reading is missing and preserve a matching search through recovery', async t => {
  const timers = controlTimers(t);
  const current = signalPair(1, -60, -65);
  let paths = pathView(current, sensorGap(2, 'stale'), sensorGap(3, 'unknown'), sensorGap(4, 'unavailable'),
    sensorGap(5, 'invalid'), sensorGap(6), sensorGap(7, 'private-fixture'), signalPair(8, 0, -49));
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  const link = get('sensor-gap-link'), filter = get('path-filter'), rows = get('coverage-rows');
  assert.equal(get('overview-sensors').textContent, '2 of 8 reporting');
  assert.equal(get('sensor-limit').hidden, false);
  assert.equal(get('sensor-settings').hidden, false);
  assert.equal(get('sensor-settings').textContent, 'Choose sensors');
  assert.equal(link.hidden, false);
  assert.equal(get('go-sources').textContent, 'View signal sensors');
  assert.equal(get('sensor-readings').querySelectorAll('meter').length, 2);
  const gaps = [...rows.querySelectorAll('[data-signal-gap]')];
  assert.deepEqual(gaps.map(row => row.cells[2].firstChild.textContent), ['Stale', 'Value unknown',
    'Sensor unavailable', 'Invalid reading', 'Reading unavailable', 'Reading unavailable']);
  assert.equal(gaps[1].cells[3].textContent, 'Last valid report 36 s ago');
  assert.equal(gaps[0].querySelector('.signal-gap-age').textContent, '2 min 6 s ago');
  assert.equal(gaps[0].querySelector('.signal-current-age'), null);
  assert.match(gaps[0].textContent, /only when the value changes/);
  assert.match(gaps[3].textContent, /−200 to 100 dBm/);
  assert.doesNotMatch(rows.textContent, /private-fixture/);
  for (const row of gaps) assert.equal(row.querySelector('button,.signal-comparison'), null);
  const search = query => {
    filter.value = query;
    filter.dispatchEvent(new filter.ownerDocument.defaultView.Event('input'));
  };
  let destination;
  for (const row of rows.children) row.scrollIntoView = () => { destination = row; };
  search('HA signal 3 unknown');
  link.click();
  assert.equal(root.activeElement, get('paths-table'));
  assert.equal(destination, gaps[1]);
  assert.equal(filter.value, 'HA signal 3 unknown');
  assert.equal(requests.length, 1);
  search('HA signal 1');
  get('tab-overview').click();
  link.click();
  assert.equal(destination, gaps[0]);
  assert.equal(filter.value, '');
  get('path-restore').click();
  assert.equal(filter.value, 'HA signal 1');
  get('tab-overview').click();
  link.focus();
  paths = pathView(signalPair(3, -45, -49), current);
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(link.hidden, true);
  assert.equal(get('sensor-limit').hidden, true);
  assert.equal(get('sensor-settings').hidden, true);
  assert.equal(get('overview-sensors').textContent, '2 recent reports');
  assert.equal(rows.querySelector('[data-signal-gap]'), null);
});

test('sensor gaps remain reachable when all reports lapse and clear on loss of access', async t => {
  const timers = controlTimers(t);
  const gap = sensorGap(1, 'stale');
  let paths = pathView(gap);
  const { root, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  assert.equal(get('sensor-preview').hidden, true);
  assert.equal(get('overview-sensors').textContent, '0 of 1 reporting');
  assert.equal(get('sensor-gap-link').hidden, true);
  assert.equal(get('go-sources').textContent, 'Check signal sensors');
  get('go-sources').click();
  assert.equal(root.activeElement, get('paths-table'));
  get('tab-overview').click();
  paths = pathView(gap, signalPair(1, -54, -65), { ...gap, source: 'sensor.private-room' },
    { ...gap, source: 'HA signal 2', at: null }, { ...gap, source: 'HA signal 3', scope: 'relay' });
  await timers.advance(1);
  assert.equal(get('overview-sensor-row').hidden, true);
  assert.equal(root.querySelector('[data-signal-gap], [data-current-signal]'), null);
  assert.doesNotMatch(get('coverage-rows').textContent, /private-room|-54|-65/);
  paths = pathView(gap, signalPair(2, -54, -65));
  await timers.advance(1);
  assert.equal(get('sensor-gap-link').hidden, false);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(get('overview-sensors').textContent, '');
  assert.equal(get('overview-sensor-row').hidden, true);
  assert.equal(root.querySelector('[data-signal-gap]'), null);
});

test('a returning sensor never compares across a gap in either view or a timestamp disclosure', async t => {
  const timers = controlTimers(t);
  const pair = signalPair(1, -58, -82);
  let paths = pathView(pair);
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  const preview = get('sensor-readings'), table = get('coverage-rows');
  const button = preview.querySelector('button');
  assert.ok(preview.querySelector('.sensor-prior'));
  button.click();
  assert.equal(table.querySelectorAll('time').length, 2);
  // The change can be shorter than a UI poll. Reject a contradictory prior too.
  paths = pathView({ ...pair, resumed_after_gap: true });
  await timers.advance(1);
  for (const view of [preview, table]) {
    assert.match(view.textContent, /Reporting again/);
    assert.doesNotMatch(view.textContent, /-82|24 dB|Previous/);
  }
  assert.equal(table.querySelectorAll('time').length, 1);
  assert.equal(preview.querySelector('.sensor-prior'), null);
  assert.match(button.getAttribute('aria-label'), /Reporting again$/);
  assert.match(preview.querySelector('meter').getAttribute('aria-valuetext'), /Reporting again$/);
  assert.equal(get('sensor-key').textContent, '');
  assert.equal(get('overview-sensors').textContent, '1 recent report');
  assert.equal(get('sensor-gap-link').hidden, true);
  paths = pathView(signalPair(1, -55, -58), { ...sensorGap(2, 'unknown'), resumed_after_gap: true });
  await timers.advance(1);
  assert.ok(preview.querySelector('.sensor-prior'));
  assert.equal(table.querySelectorAll('time').length, 2);
  for (const view of [preview, table]) {
    assert.match(view.textContent, /3 dB higher/);
    assert.doesNotMatch(view.textContent, /Reporting again|-82/);
  }
  paths = pathView({ ...pair, resumed_after_gap: 'private-value' });
  await timers.advance(1);
  assert.match(table.textContent, /24 dB higher/);
  assert.doesNotMatch(table.textContent, /Reporting again|private-value/);
});

function dbReport(index, latest, previous) {
  return { kind: 'ha_signal_db', scope: 'ha_entity', state: 'reported', basis: 'ha_report',
    source: 'HA signal ' + index, signal_db: latest, at: empty.at - 7,
    ...(previous === undefined ? {} : { previous_report: { at: empty.at - 29, signal_db: previous } }) };
}

test('selected sensors keep their numbers through missing reports and reset to automatic', async t => {
  const timers = controlTimers(t);
  const gap = { kind: 'ha_signal', scope: 'ha_entity', selected: true, source: 'HA signal 2',
    state: 'waiting', basis: null, at: null };
  const ratio = { ...dbReport(1, 15), selected: true };
  const power = { ...signalPair(3, -58, -66), selected: true };
  let paths = pathView(ratio, gap, power);
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  assert.equal(get('overview-sensors').textContent, '2 of 3 reporting');
  assert.match(get('sensor-names').textContent, /order in your Signal sensors list/);
  assert.deepEqual([...get('sensor-readings').querySelectorAll('button[data-sensor]')].map(b => b.dataset.sensor),
    ['HA signal 1', 'HA signal 3']);
  const settings = get('sensor-settings');
  assert.equal(settings.textContent, 'Review sensor list');
  assert.equal(settings.getAttribute('href'), '/config/integrations/integration/spectrum_observatory');
  const missing = get('coverage-rows').querySelector('[data-signal-gap]');
  assert.match(missing.cells[2].textContent, /No reading yet/);
  assert.equal(missing.cells[3].textContent, '—');
  assert.equal(missing.querySelector('.signal-gap-age'), null);
  assert.match(get('paths-note').textContent, /order in your settings/);
  assert.equal(requests.length, 1);
  paths = pathView(gap, { ...gap, source: 'HA signal 9' }, { ...gap, source: 'HA signal 4', selected: false });
  await timers.advance(1);
  assert.equal(get('overview-sensors').textContent, '0 of 1 reporting');
  assert.equal(get('sensor-preview').hidden, true);
  assert.equal(get('go-sources').textContent, 'Check signal sensors');
  assert.equal(get('sensor-outages').hidden, false);
  assert.equal(get('sensor-outages').textContent, 'HA signal 2No reading yet');
  assert.equal(get('signal-status').textContent, 'No recent signal readings');
  assert.doesNotMatch(get('trend-empty-detail').textContent, /Bluetooth|Wi-Fi/);
  settings.focus();
  paths = pathView(signalPair(1, -60, -64));
  await timers.advance(1);
  assert.equal(settings.hidden, true);
  assert.equal(get('sensor-outages').hidden, true);
  assert.equal(get('sensor-outages').childElementCount, 0);
  assert.equal(root.activeElement, get('go-sources'));
  assert.match(get('sensor-names').textContent, /keep your sensor names private/);
  assert.doesNotMatch(get('paths-note').textContent, /order in your settings/);
});

test('selected sensor setup guidance follows the visible gaps and keyboard focus on recovery', async t => {
  const timers = controlTimers(t);
  const pending = ['missing', 'disabled', 'restored', 'incompatible', 'unknown', 'unavailable', 'invalid', 'private-reason']
    .map((reason, i) => ({ kind: 'ha_signal', scope: 'ha_entity', selected: true, source: 'HA signal ' + (i + 1),
      state: 'waiting', basis: null, at: null, waiting_reason: reason }));
  let paths = pathView(...pending);
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  const labels = ['Sensor not found', 'Sensor disabled', 'Waiting for setup', 'Check sensor type',
    'Value unknown', 'Sensor unavailable', 'Invalid reading', 'No reading yet'];
  assert.deepEqual([...get('sensor-outages').querySelectorAll('dd')].map(el => el.textContent), labels);
  assert.match(get('sensor-limit').textContent, /Missing sensors keep/);
  const rows = [...get('coverage-rows').children];
  assert.deepEqual(rows.map(row => row.cells[2].firstChild.textContent), labels);
  assert.ok(rows.every(row => row.cells[3].textContent === '—' && !row.querySelector('time,meter')));
  assert.doesNotMatch(get('coverage-rows').textContent, /private-reason/);
  const entities = get('sensor-entities-link'), settings = get('sensor-list-link');
  const actions = () => get('coverage-rows').querySelectorAll('a.sensor-action:not([hidden])');
  assert.equal(entities.getAttribute('href'), '/config/entities');
  assert.equal(settings.getAttribute('href'), get('settings-link').getAttribute('href'));
  get('go-sources').click();
  assert.equal(get('paths-table'), root.activeElement);
  assert.equal(actions().length, 2);
  assert.equal(settings.closest('tr'), rows[0]);
  assert.equal(entities.closest('tr'), rows[1]);
  assert.match(get('paths-note').textContent, /Missing sensors keep/);
  const field = get('path-filter');
  const search = term => {
    field.value = term;
    field.dispatchEvent(new field.ownerDocument.defaultView.Event('input'));
  };
  search('HA signal 4');
  assert.equal(actions().length, 1);
  assert.equal(settings.closest('tr'), rows[3]);
  search('Review sensor list');
  assert.equal(get('paths-table').hidden, true);
  search('HA signal 3');
  assert.equal(actions().length, 0);
  search('HA signal 2');
  assert.equal(actions().length, 1);
  assert.equal(settings.hidden, true);
  assert.equal(entities.hidden, false);
  assert.equal(requests.length, 1);
  entities.focus();
  await timers.advance(1);
  assert.equal(root.activeElement, entities);
  assert.equal(entities.closest('tr').dataset.signalAlias, 'HA signal 2');
  paths = pathView({ ...dbReport(2, 18), selected: true }, pending[0]);
  await timers.advance(1);
  assert.equal(root.activeElement, get('paths-table'));
  assert.equal(actions().length, 0);
  assert.match(get('sensor-names').textContent, /skip missing/);
  search('Sensor not found');
  assert.equal(settings.hidden, false);
  assert.equal(entities.hidden, true);
  settings.focus();
  paths = pathView({ ...signalPair(1, -60, -64), selected: true, waiting_reason: 'missing' });
  await timers.advance(1);
  assert.equal(root.activeElement, field);
  assert.equal(actions().length, 0);
  assert.equal(field.value, 'Sensor not found');
  assert.doesNotMatch(get('sensor-limit').textContent, /Missing/);
  search('');
  paths = pathView(pending[0], pending[3]);
  await timers.advance(1);
  settings.focus();
  paths = pathView(pending[3]);
  await timers.advance(1);
  assert.equal(settings.closest('tr').dataset.signalAlias, 'HA signal 4');
  assert.equal(root.activeElement, get('paths-table'), 'a reused link must not carry focus to another sensor');
});

test('a quiet selection explains each gap while keeping the main action and any activity history', async t => {
  const timers = controlTimers(t);
  const missing = [sensorGap(1, 'stale'), sensorGap(2, 'unknown'), sensorGap(3, 'unavailable')];
  const paths = pathView(...missing.map(row => ({ ...row, selected: true })),
    { kind: 'wifi_cache', scope: 'core', state: 'disabled', source: null });
  let trends = [];
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths, trends, ble: { state: 'disabled' } }));
  await tick();
  const get = id => root.getElementById(id);
  const list = get('sensor-outages');
  assert.equal(get('trend-title').textContent, 'Signal strength');
  assert.equal(get('trend-empty').hidden, false);
  assert.deepEqual([...list.querySelectorAll('dd')].map(el => el.textContent), ['Stale', 'Value unknown', 'Sensor unavailable']);
  assert.equal(get('overview-wifi-settings').parentElement, get('overview-wifi').parentElement);
  assert.equal(get('go-sources').dataset.target, 'sensor-gap');
  assert.equal(requests.length, 1);
  trends = [{ at: empty.at - 10, wifi: 2, ble: null }];
  await timers.advance(1);
  assert.equal(get('trend-empty').hidden, true);
  assert.equal(list.hidden, true);
  assert.equal(list.childElementCount, 0);
  assert.equal(get('go-sources').dataset.target, 'sensor-gap');
});

test('a quiet sensor opens its own report and returns to the same position through refresh and recovery', async t => {
  const timers = controlTimers(t);
  const stale = { ...sensorGap(1, 'stale'), selected: true };
  const disabled = { kind: 'ha_signal', scope: 'ha_entity', selected: true, source: 'HA signal 3',
    state: 'waiting', basis: null, at: null, waiting_reason: 'disabled' };
  let paths = pathView(stale, disabled);
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  const gap = () => get('sensor-outages').querySelector('[data-sensor="HA signal 3"]');
  const field = get('path-filter'), origin = gap();
  assert.equal(origin.getAttribute('aria-label'), 'HA signal 3, Sensor disabled. Open report');
  field.value = 'HA signal 1';
  field.dispatchEvent(new field.ownerDocument.defaultView.Event('input'));
  origin.click();
  const row = root.activeElement;
  assert.equal(row.dataset.signalAlias, 'HA signal 3');
  assert.equal(row.hidden, false);
  assert.equal(row.hasAttribute('data-current-signal'), false);
  assert.equal(row.querySelector('time, .signal-time-toggle'), null);
  assert.equal(row.cells[2].querySelector('.sensor-back').textContent, 'Back to sensors');
  assert.equal(field.value, '');
  assert.equal(get('path-restore').hidden, false);
  assert.equal(requests.length, 1);
  const link = get('sensor-entities-link');
  link.focus();
  await timers.advance(1);
  assert.equal(root.activeElement, link);
  assert.equal(link.closest('tr').dataset.signalAlias, 'HA signal 3');
  const back = root.querySelector('.sensor-back');
  back.focus();
  await timers.advance(1);
  assert.equal(root.activeElement, root.querySelector('.sensor-back'));
  root.activeElement.click();
  assert.equal(root.activeElement, origin);
  paths = pathView(stale, { ...disabled, waiting_reason: 'restored' });
  await timers.advance(1);
  assert.equal(root.activeElement, origin);
  assert.match(origin.getAttribute('aria-label'), /Waiting for setup/);
  paths = pathView(stale, { ...dbReport(3, 5), selected: true });
  await timers.advance(1);
  assert.equal(root.activeElement, get('sensor-readings').querySelector('button'));
  assert.equal(root.activeElement.dataset.sensor, 'HA signal 3');
  paths = pathView(stale, disabled);
  await timers.advance(1);
  assert.equal(root.activeElement, gap());
  gap().click();
  get('path-restore').click();
  assert.equal(field.value, 'HA signal 1');
  assert.equal(root.querySelector('.sensor-back'), null);
  get('tab-overview').click();
  get('sensor-outages').querySelector('button').click();
  assert.equal(field.value, 'HA signal 1');
  assert.equal(root.activeElement.dataset.signalAlias, 'HA signal 1');
  root.activeElement.dispatchEvent(new field.ownerDocument.defaultView.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.equal(root.activeElement, get('sensor-outages').querySelector('button'));
});

test('relative sensor levels have no power scale and never stretch the dBm bars', async t => {
  const timers = controlTimers(t);
  const ratio = dbReport(1, 125.5, 120), power = signalPair(2, -60, -65);
  let paths = pathView(ratio, power, dbReport(3, 0), dbReport(4, -5, -290));
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  const list = get('sensor-readings'), meter = list.querySelector('meter');
  assert.equal(get('overview-sensors').textContent, '4 recent reports');
  assert.equal(get('sensor-scale').textContent, 'Bars show -100 to 0 dBm.');
  assert.equal(list.querySelectorAll('meter').length, 1);
  assert.equal(list.querySelectorAll('.sensor-prior').length, 1);
  assert.deepEqual([meter.min, meter.max, meter.value], [-100, 0, -60]);
  assert.equal(get('sensor-relative').hidden, false);
  assert.equal(get('measure-signal-label').textContent, 'Relative level');
  assert.match(list.children[0].textContent, /Previous 120 dB.*125\.5 dB.*5\.5 dB higher/);
  assert.match(list.children[2].textContent, /0 dB.*No comparison/);
  assert.doesNotMatch(list.children[2].textContent, /dBm/);
  get('sensor-toggle').click();
  assert.equal(list.children[3].hidden, false);
  assert.equal(meter.min, -100);
  const origin = list.children[0].querySelector('button');
  assert.match(origin.getAttribute('aria-label'), /125\.5 dB, 7 s ago, 5\.5 dB higher, previous report 120 dB, 29 s ago/);
  origin.click();
  assert.equal(root.activeElement.dataset.currentSignal, 'HA signal 1');
  assert.equal(root.activeElement.querySelectorAll('time').length, 2);
  assert.doesNotMatch(root.activeElement.textContent, /dBm/);
  assert.equal(requests.length, 1);
  root.activeElement.querySelector('.sensor-back').click();
  assert.equal(root.activeElement, origin);
  paths = pathView(dbReport(1, 0, -2.25));
  await timers.advance(1);
  assert.equal(list.querySelector('meter'), null);
  assert.equal(get('sensor-note').hidden, true);
  assert.equal(get('sensor-scale').textContent, '');
  assert.equal(get('sensor-key').textContent, '');
  assert.equal(get('sensor-preview').hidden, false);
  assert.doesNotMatch(get('sensor-preview').textContent + get('signal-detail').textContent, /dBm|weak to strong/);
  assert.match(list.textContent, /2\.25 dB higher/);
  get('measure-signal').querySelector('button').click();
  assert.equal(root.activeElement.dataset.currentSignal, 'HA signal 1');
  assert.equal(root.activeElement.querySelectorAll('time').length, 2);
  paths = pathView(power);
  await timers.advance(1);
  assert.equal(get('sensor-relative').hidden, true);
  assert.equal(get('sensor-relative').textContent, '');
  assert.equal(list.querySelector('meter').value, -60);
});

test('sensor guide follows the visible units and returns focus when reports expire', async t => {
  const timers = controlTimers(t);
  const power = [1, 2, 3].map(i => signalPair(i, -61, -70));
  let paths = pathView(...power, dbReport(4, 12, 9));
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  const guide = get('sensor-guide'), summary = guide.querySelector('summary');
  assert.equal(guide.open, false);
  assert.equal(get('trend-note').hidden, true);
  assert.match(get('sensor-preview').querySelector('figcaption').textContent, /when reports arrived/);
  assert.equal(get('sensor-key').textContent, 'Previous report');
  assert.equal(get('sensor-relative').hidden, true);
  summary.click();
  assert.equal(guide.open, true);
  assert.match(guide.textContent, /keep your sensor names private/);
  get('sensor-toggle').click();
  assert.equal(get('sensor-relative').hidden, false);
  assert.match(get('sensor-relative').textContent, /gain, loss or signal quality/);
  assert.equal(requests.length, 1);
  summary.focus();
  paths = pathView(...power);
  await timers.advance(1);
  assert.equal(guide.open, true);
  assert.equal(root.activeElement, summary);
  assert.equal(get('sensor-relative').hidden, true);
  assert.equal(get('sensor-relative').textContent, '');
  paths = pathView();
  await timers.advance(1);
  assert.equal(guide.open, false);
  assert.equal(root.activeElement, get('go-sources'));
  paths = pathView(...power);
  await timers.advance(1);
  assert.equal(get('sensor-preview').hidden, false);
  assert.equal(guide.open, false);
});

test('sensor value searches distinguish dB from dBm and exclude prior values and changes', async t => {
  const rows = [dbReport(1, -60, -30), signalPair(2, -60, -70), dbReport(3, 10, 0)];
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const field = get('path-filter');
  const results = term => {
    field.value = term;
    field.dispatchEvent(new dom.window.Event('input'));
    return [...root.querySelectorAll('#coverage-rows tr:not([hidden])')].map(row => row.dataset.currentSignal);
  };
  assert.deepEqual(results('dB'), ['HA signal 1', 'HA signal 3']);
  assert.match(get('paths-note').textContent, /gain, loss/);
  assert.deepEqual(results('-60 dBm'), ['HA signal 2']);
  assert.doesNotMatch(get('paths-note').textContent, /gain, loss/);
  assert.deepEqual(results('−60 dB'), ['HA signal 1']);
  assert.deepEqual(results('HA signal 2 dB'), []);
  assert.deepEqual(results('10 dB'), ['HA signal 3']);
  assert.deepEqual(results('-30 dB'), []);
});

test('signal comparisons use current report values, separate units and respect range endpoints', async t => {
  const timers = controlTimers(t);
  const relay = { id: 'garden', medium: 'sub-ghz', state: 'fresh', measured_at: empty.at - 4,
    metrics: { rssi_dbm: -92, noise_dbm: -105, snr_db: 11 } };
  const radio = { kind: 'radio_metrics', scope: 'relay', source: relay.id, medium: relay.medium,
    state: 'reported', basis: 'sample', at: relay.measured_at };
  const scanner = { kind: 'ble_scanner', scope: 'ha', source: 'BLE scanner 1', state: 'reported',
    selected_age_s: 2, selected_dbm: -55.25, cached_tx_dbm: -102 };
  const mesh = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zigbee', state: 'reported', rssi_dbm: [-90, -50] };
  let paths = pathView(signalPair(1, -60, -107), dbReport(2, 10, 0), dbReport(3, 0, 10),
    { ...sensorGap(4, 'stale'), signal_dbm: -101 }, scanner, radio, mesh,
    { ...mesh, family: 'matter_wifi', rssi_dbm: [-40, -110] });
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths, radio_sources: [relay] }), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const field = get('path-filter');
  const visible = () => [...root.querySelectorAll('#coverage-rows tr:not([hidden])')]
    .map(row => row.dataset.currentSignal ?? row.dataset.pathKind);
  const results = term => {
    field.value = term;
    field.dispatchEvent(new dom.window.Event('input'));
    assert.ok(!field.hasAttribute('aria-invalid'), term);
    return visible();
  };
  assert.deepEqual(results('< -100 dBm'), []);  // previous, stale, TX, noise and malformed range
  assert.deepEqual(results('<=−90dBm'), ['radio_metrics', 'mesh_cache']);
  assert.match(get('paths-note').textContent, /either end/);
  assert.deepEqual(results('= -70 dBm'), []);  // inside the range, no reported value
  assert.deepEqual(results('≥ -50 dBm'), ['mesh_cache']);
  assert.deepEqual(results('HA signal 1 < -60 dBm'), []);
  assert.deepEqual(results('≤ -60 dBm HA signal 1'), ['HA signal 1']);
  assert.match(get('paths-note').textContent, /transmit power/);
  assert.deepEqual(results('Bluetooth < -55.2 dBm'), ['ble_scanner']);
  assert.doesNotMatch(get('paths-note').textContent, /Some sensors/);
  assert.match(get('coverage-rows').querySelector('[data-scanner-signal]').textContent, /-55\.25/);
  assert.deepEqual(results('scanner 1 = -55,25 DBM'), ['ble_scanner']);
  assert.deepEqual(results('scanner 1 > -55.25 dBm'), []);
  assert.deepEqual(results('>= +10 dB'), ['HA signal 2', 'radio_metrics']);
  assert.deepEqual(results('= 0 dB'), ['HA signal 3']);
  assert.deepEqual(results('>10dB'), ['radio_metrics']);
  assert.equal(requests.length, 1);
  paths = pathView({ ...radio, at: radio.at - 1 }, { ...scanner, state: 'partial' },
    { ...mesh, family: 'matter_wifi' }, dbReport(2, 11));
  await timers.advance(1);
  assert.deepEqual(visible(), ['HA signal 2']);
  assert.deepEqual(results('< 0 dBm'), ['mesh_cache']);
  assert.deepEqual(results('> -90 dBm'), ['mesh_cache']);
});

test('report search tips help correct invalid limits and close without losing the query', async t => {
  const timers = controlTimers(t);
  const paths = pathView(signalPair(1, -73, -60), dbReport(2, 12, 0));
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const field = get('path-filter'), toggle = get('path-tips-toggle'), tips = get('path-tips');
  const [below, above] = tips.querySelectorAll('button');
  const escape = control => control.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.ok(tips.hidden);
  for (const invalid of ['<', '> -70', '>=0dBW', '=1e309 dB', '!= 0 dB', '< 0 dBm > -50 dBm', 'HA signal 1 < 10 dB?']) {
    field.value = invalid;
    field.dispatchEvent(new dom.window.Event('input'));
    assert.equal(field.getAttribute('aria-invalid'), 'true', invalid);
    assert.match(get('path-count').textContent, /one comparison with a unit/);
    assert.ok(get('paths-table').hidden);
  }
  toggle.click();
  assert.equal(toggle.getAttribute('aria-expanded'), 'true');
  below.focus();
  escape(below);
  assert.equal(root.activeElement, toggle);
  assert.equal(field.value, 'HA signal 1 < 10 dB?');
  for (const [sample, number, match] of [[below, '-70', 'HA signal 1'], [above, '10', 'HA signal 2']]) {
    toggle.click();
    sample.click();
    assert.equal(root.activeElement, field);
    assert.equal(field.value.slice(field.selectionStart, field.selectionEnd), number);
    assert.equal(field.value, sample.value);
    assert.ok(!field.hasAttribute('aria-invalid') && tips.hidden);
    assert.equal(toggle.getAttribute('aria-expanded'), 'false');
    assert.equal(get('path-count').textContent, '1 of 2 reports');
    assert.equal(get('coverage-rows').querySelector('tr:not([hidden])').dataset.currentSignal, match);
  }
  assert.equal(requests.length, 1);
  toggle.click();
  above.focus();
  await timers.advance(1);
  assert.equal(root.activeElement, above);
  assert.ok(!tips.hidden);
  get('tab-overview').click();
  assert.ok(tips.hidden);
  get('sensor-readings').querySelector('[data-sensor="HA signal 1"]').click();
  assert.ok(!get('path-restore').hidden);
  get('path-restore').click();
  assert.equal(field.value, above.value);
  assert.equal(get('path-count').textContent, '1 of 2 reports');
  escape(field);
  assert.equal(field.value, '');
  toggle.click();
  setViewer({ id: 'guest', is_admin: false });
  assert.ok(tips.hidden && get('path-tools').hidden);
});

test('relative sensors reject mixed fields, unsafe values and ambiguous aliases', async t => {
  const rows = [dbReport(1, 20, -40), signalPair(1, -30, -40),
    { ...dbReport(2, 0), signal_dbm: -70 }, { ...signalPair(3, -50, -60), signal_db: -50 },
    dbReport(4, 301), dbReport(5, -300.01), dbReport(6, '25'), dbReport(7, NaN),
    { ...dbReport(8, 20), source: 'private-sensor' }, { ...dbReport(9, 20), scope: 'relay' },
    { ...dbReport(10, -300), previous_report: { at: empty.at - 20, signal_dbm: -55 } },
    { ...dbReport(11, 300), previous_report: { at: empty.at - 15, signal_db: 2, signal_dbm: -55 } },
    { ...sensorGap(12, 'invalid'), kind: 'ha_signal_db' }];
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  await tick();
  const list = root.getElementById('sensor-readings'), table = root.getElementById('coverage-rows');
  assert.equal(list.children.length, 2);
  assert.equal(root.getElementById('overview-sensors').textContent, '2 of 3 reporting');
  assert.equal(table.querySelectorAll('[data-current-signal]').length, 2);
  assert.equal(table.querySelector('.signal-comparison'), null);
  assert.match(table.querySelector('[data-signal-gap]').textContent, /−300 to 300 dB\./);
  assert.doesNotMatch(list.textContent + table.textContent, /private-sensor|-55|301|dBm/);
});

test('sensor comparisons distinguish higher, lower and equal reports and share a scale', async t => {
  const timers = controlTimers(t);
  const rows = [signalPair(1, -62, -68.25), signalPair(2, -84, -80), signalPair(3, 0, 0),
    signalPair(4, -93, -106), signalPair(5, -12, 1)];
  const { root, setViewer } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  await tick();
  const get = id => root.getElementById(id);
  const list = get('sensor-readings');
  const changes = () => [...list.querySelectorAll('.sensor-difference')].map(node => node.textContent);
  assert.deepEqual(changes(), ['6.25 dB higher', '4 dB lower', 'No change', '13 dB higher', '13 dB lower']);
  assert.ok([...list.querySelectorAll('meter')].every(m => m.min === -110 && m.max === 10));
  assert.equal(list.querySelectorAll('.sensor-prior').length, 5);
  assert.match(get('sensor-note').textContent, /previous report/i);
  const first = list.querySelector('button');
  const label = first.getAttribute('aria-label');
  assert.match(label, /HA signal 1, -62 dBm.*6\.25 dB higher/);
  for (const reading of [label, list.querySelector('meter').getAttribute('aria-valuetext')]) {
    assert.match(reading, /-62 dBm.*\b7 s ago.*previous report.*-68\.25 dBm.*\b27 s ago/i);
    assert.deepEqual(reading.match(/\b\d+ s ago/g), ['7 s ago', '27 s ago']);
  }
  assert.match(get('coverage-rows').textContent, /-62 dBm.*6\.25 dB higher.*-68\.25 dBm.*27 s ago/);
  first.focus();
  rows[0] = signalPair(1, -62.25, -62);
  await timers.advance(1);
  assert.equal(root.activeElement, first);
  assert.match(first.getAttribute('aria-label'), /-62\.25 dBm.*0\.25 dB lower/);
  setViewer(adminViewer, true, {locale: { number_format: 'decimal_comma' }});
  assert.equal(changes()[0], '0,25 dB lower');
  assert.equal(get('measure-signal').textContent, '-62,25 dBm');
  assert.match(get('coverage-rows').textContent, /-62,25 dBm/);
  setViewer({id:'limited',is_admin:false});
  assert.equal(list.childElementCount, 0);
  assert.doesNotMatch(get('coverage-rows').textContent, /previous|dBm/i);
});

test('one reading is distinct from two equal reports in the chart and receiver list', async t => {
  const timers = controlTimers(t);
  const rows = [signalPair(1, -64, -64), signalPair(2, -57, -61)];
  delete rows[1].previous_report;
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  await tick();
  const item = root.querySelector('#sensor-readings li:last-child');
  const button = item.querySelector('button');
  const meter = item.querySelector('meter');
  const reports = () => [...root.querySelectorAll('#coverage-rows .signal-comparison')];
  assert.equal(reports()[0].firstChild.textContent, 'No change');
  assert.equal(reports()[1].textContent, 'No comparison');
  assert.equal(item.querySelector('.sensor-difference').textContent, 'No comparison');
  assert.equal(item.querySelector('.sensor-prior'), null);
  for (const label of [button.getAttribute('aria-label'), meter.getAttribute('aria-valuetext')]) {
    assert.match(label, /-57 dBm, 7 s ago, No comparison$/);
  }
  button.click();
  assert.equal(reports()[1].closest('tr'), root.activeElement);
  rows[1] = signalPair(2, -57, -61);
  await timers.advance(1);
  assert.ok(item.querySelector('.sensor-prior'));
  assert.match(reports()[1].textContent, /4 dB higher/);
  assert.match(button.getAttribute('aria-label'), /4 dB higher/);
  assert.doesNotMatch(meter.getAttribute('aria-valuetext'), /No comparison/);
  for (const row of rows) delete row.previous_report;
  await timers.advance(1);
  assert.equal(reports().length, 0);
  assert.equal(item.querySelector('.sensor-difference'), null);
  assert.doesNotMatch(meter.getAttribute('aria-valuetext'), /comparison|higher|previous/i);
});

test('sensor comparisons ignore gaps, invalid timestamps and stale values without hiding a good reading', async t => {
  const timers = controlTimers(t);
  const current = signalPair(1, -62, -70);
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(current) }));
  await tick();
  const list = root.getElementById('sensor-readings');
  const paths = root.getElementById('coverage-rows');
  assert.ok(list.querySelector('.sensor-prior'));
  for (const previous of [undefined, null, {}, {at: current.at}, {at: current.at + 1},
    {at: empty.at - 120}, {at: 0}, {at: NaN}, {signal_dbm: '-68'}, {signal_dbm: -201},
    {signal_dbm: 101}, {signal_dbm: Infinity}]) {
    current.previous_report = previous && {at: empty.at - 17, signal_dbm: -70, ...previous};
    if (previous && !Object.keys(previous).length) current.previous_report = {};
    await timers.advance(1);
    assert.equal(list.querySelector('.sensor-prior'), null);
    assert.equal(list.querySelector('.sensor-difference'), null);
    assert.equal(paths.querySelector('.signal-comparison'), null);
    assert.match(list.textContent, /-62 dBm/);
    assert.doesNotMatch(root.getElementById('sensor-note').textContent, /previous report/i);
  }
  current.previous_report = {at: empty.at - 20, signal_dbm: -62.0000001};
  await timers.advance(1);
  assert.equal(list.querySelector('.sensor-difference').textContent, '<0.000001 dB higher');
  current.at = empty.at + 1;
  await timers.advance(1);
  assert.equal(list.querySelector('.sensor-difference'), null);
  current.state = 'stale';
  await timers.advance(1);
  assert.equal(list.childElementCount, 0);
  assert.doesNotMatch(paths.textContent, /dBm/);
});

test('sensor report search distinguishes aliases, current values and previous reports', async t => {
  const rows = [signalPair(1, -62, -78.25), signalPair(10, -60, -74), signalPair(2, -88, -60)];
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  await tick();
  const field = root.getElementById('path-filter');
  const results = term => {
    field.value = term;
    field.dispatchEvent(new dom.window.Event('input'));
    return [...root.querySelectorAll('#coverage-rows tr:not([hidden])')].map(row => row.dataset.currentSignal);
  };
  assert.deepEqual(results('signal 2'), ['HA signal 2']);
  assert.deepEqual(results('signal 1'), ['HA signal 1', 'HA signal 10']);
  assert.deepEqual(results('ha signal 1'), ['HA signal 1']);
  assert.deepEqual(results('HA signal 10 reported'), ['HA signal 10']);
  assert.deepEqual(results('HA signal 10 stale'), []);
  assert.deepEqual(results('-60 dBm'), ['HA signal 10']);
  assert.deepEqual(results('-78.25'), []);
  assert.deepEqual(results('27 s ago'), []);
});

test('sensor times open in search results and follow only current matches through refresh', async t => {
  const timers = controlTimers(t);
  const one = signalPair(1, -64, -64), ten = signalPair(10, -70, -75);
  let paths = pathView(one, ten);
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, receiver_paths:paths }), {}, false, 'sources');
  await tick();
  const field = root.getElementById('path-filter');
  const table = root.getElementById('paths-table');
  const toggle = n => table.querySelector('[data-current-signal="HA signal ' + n + '"] .signal-time-toggle');
  const search = term => {
    field.value = term;
    field.dispatchEvent(new dom.window.Event('input'));
  };
  search('signal 1');
  assert.equal(toggle(1).getAttribute('aria-expanded'), 'false');
  assert.match(toggle(10).getAttribute('aria-label'), /7 s ago.*report times for HA signal 10/);
  toggle(1).click();
  toggle(10).querySelector('span').click();
  assert.equal(root.activeElement, toggle(10));
  assert.equal(table.querySelectorAll('.sensor-at').length, 2);
  assert.equal(table.querySelector('[aria-current]'), null);
  assert.equal(requests.length, 1);
  for (const n of [1, 10]) {
    assert.equal(toggle(n).getAttribute('aria-expanded'), 'true');
    const stamp = root.getElementById(toggle(n).getAttribute('aria-describedby'));
    assert.equal(stamp.closest('tr'), toggle(n).closest('tr'));
    assert.deepEqual([...stamp.querySelectorAll('time')].map(node => node.dateTime),
      [7, 27].map(age => new Date((empty.at - age) * 1000).toISOString()));
  }
  const next = { ...ten, at:empty.at - 1 };
  delete next.previous_report;
  paths = pathView(next, one);
  await timers.advance(1);
  assert.equal(root.activeElement, toggle(10));
  assert.equal(toggle(10).getAttribute('aria-expanded'), 'true');
  const stamp = toggle(10).nextElementSibling;
  assert.equal(stamp.querySelectorAll('time').length, 1);
  assert.equal(stamp.querySelector('time').dateTime, new Date(next.at * 1000).toISOString());
  assert.doesNotMatch(stamp.textContent, /Previous/);
  const escape = options => toggle(10).dispatchEvent(new dom.window.KeyboardEvent('keydown',
    {key:'Escape', bubbles:true, cancelable:true, ...options}));
  assert.equal(escape({isComposing:true}), true);
  assert.equal(toggle(10).getAttribute('aria-expanded'), 'true');
  assert.equal(escape(), false);
  assert.equal(root.activeElement, toggle(10));
  assert.equal(toggle(10).hasAttribute('aria-describedby'), false);
  assert.equal(toggle(10).getAttribute('aria-expanded'), 'false');
  assert.equal(toggle(1).getAttribute('aria-expanded'), 'true');
  assert.equal(field.value, 'signal 1');
  assert.equal(requests.length, 2);
  await timers.advance(1);
  assert.equal(root.activeElement, toggle(10));
  assert.equal(toggle(10).getAttribute('aria-expanded'), 'false');
  search('HA signal 10');
  assert.equal(table.querySelector('.sensor-at'), null);
  toggle(10).click();
  paths = pathView(one);
  await timers.advance(1);
  assert.equal(root.activeElement, field);
  assert.ok(table.hidden);
  assert.equal(field.value, 'HA signal 10');
  paths = pathView(one, ten);
  await timers.advance(1);
  assert.equal(toggle(10).getAttribute('aria-expanded'), 'false');
  toggle(10).click();
  setViewer({id:'limited',is_admin:false});
  assert.equal(table.querySelector('.sensor-at, .signal-time-toggle'), null);
});

test('report times use the HA profile, retain offsets at clock changes and separate calendar days', async t => {
  const timers = controlTimers(t);
  let at = Date.parse('2026-11-01T06:00:10.125Z') / 1000;
  const { root, setViewer } = mount(t, () => ({ ...empty, at:at + 1, receiver_paths:pathView({
    ...signalPair(4, -59, -61), at, previous_report:{at:at - 20, signal_dbm:-61},
  }) }), {}, false, 'sources');
  await tick();
  const zone = time_zone => setViewer(adminViewer, true, {
    locale:{language:'en-US', time_format:'24', time_zone:'server', date_format:'custom', date_format_custom:'YYYY-MM-DD'},
    config:{time_zone},
  });
  zone('America/New_York');
  root.querySelector('.signal-time-toggle').click();
  const formatted = () => [...root.querySelectorAll('.sensor-at bdi')].map(node =>
    node.textContent.replace(/ GMT\+0$/, ' GMT'));
  assert.deepEqual(formatted(), ['2026-11-01', '01:00:10.125 GMT-5', '2026-11-01', '01:59:50.125 GMT-4']);
  zone('UTC');
  assert.deepEqual(formatted(), ['2026-11-01', '06:00:10.125 GMT', '05:59:50.125 GMT']);
  at = Date.parse('2027-01-01T00:00:10Z') / 1000;
  await timers.advance(1);
  assert.deepEqual(formatted(), ['2027-01-01', '00:00:10 GMT', '2026-12-31', '23:59:50 GMT']);
});

test('direct sensor times keep the original Overview return path and ignore ambiguous reports', async t => {
  const timers = controlTimers(t);
  const one = signalPair(1, -67, -71), two = signalPair(2, -74, -73);
  let paths = pathView(one, two);
  const { root } = mount(t, () => ({ ...empty, receiver_paths:paths }));
  await tick();
  const origin = root.querySelector('#sensor-readings [data-sensor="HA signal 1"]');
  const table = root.getElementById('paths-table');
  origin.click();
  assert.equal(root.activeElement.querySelector('.signal-time-toggle'), null);
  const other = table.querySelector('.signal-time-toggle');
  other.click();
  assert.equal(table.querySelectorAll('.sensor-at').length, 2);
  await timers.advance(1);
  assert.equal(root.activeElement.closest('tr').dataset.currentSignal, 'HA signal 2');
  assert.equal(table.querySelectorAll('.sensor-at').length, 2);
  table.querySelector('.sensor-back').click();
  assert.equal(root.activeElement, origin);
  assert.equal(table.querySelector('.sensor-at'), null);
  assert.equal(table.querySelectorAll('.signal-time-toggle').length, 2);
  root.getElementById('tab-sources').click();
  table.querySelector('.signal-time-toggle').click();
  paths = pathView(one, { ...one, signal_dbm:-80 }, { ...two, state:'stale' });
  await timers.advance(1);
  assert.equal(table.querySelector('.sensor-at, .signal-time-toggle'), null);
  assert.equal(root.activeElement, table);
});

test('compact sensor reports allow missing readings but keep other source types fully labelled', async t => {
  const timers = controlTimers(t);
  const one = signalPair(1, -62, -68), ten = signalPair(10, -70, -75);
  const mixed = pathView(one, ten,
    { kind:'ha_signal', scope:'ha_entity', basis:'ha_report', source:'HA signal 3', state:'stale', at:empty.at - 150 },
    { kind:'wifi_cache', scope:'core', state:'waiting' });
  let paths = mixed;
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths:paths }), {}, false, 'sources');
  await tick();
  const table = root.getElementById('paths-table');
  const field = root.getElementById('path-filter');
  const search = term => {
    field.value = term;
    field.dispatchEvent(new dom.window.Event('input'));
  };
  const check = (count, compact) => {
    assert.equal(table.querySelectorAll('tbody tr:not([hidden])').length, count);
    assert.equal(table.hidden, count === 0);
    assert.equal(table.hasAttribute('data-signals-only'), compact);
  };
  check(4, false);
  root.querySelector('#path-groups input[value="Sensors"]').click();
  check(3, true);
  const gap = table.querySelector('tr[data-signal-gap]');
  assert.equal(gap.hasAttribute('data-current-signal'), false);
  assert.match(gap.cells[2].textContent, /Stale.*only when the value changes/);
  search('HA signal 3');
  check(1, false);
  search('reported');
  check(2, true);
  search('HA signal 1 reported');
  check(1, true);
  const row = table.querySelector('tbody tr:not([hidden])');
  assert.equal(row.dataset.currentSignal, 'HA signal 1');
  assert.match(row.textContent, /Home Assistant sensor.*Signal strength.*-62 dBm.*Reported.*Received by Home Assistant 7 s ago/);
  root.getElementById('path-clear').click();
  check(4, false);
  search('signal 1');
  check(2, true);
  search('HA signal 9');
  check(0, false);
  root.getElementById('path-clear').click();
  paths = pathView(one, ten);
  await timers.advance(1);
  check(2, true);
  paths = mixed;
  await timers.advance(1);
  check(4, false);
  assert.equal(requests.length, 3);
});

test('sensor legend follows visible comparisons and clears the marker on an ordinary refresh', async t => {
  const timers = controlTimers(t);
  const rows = [1, 2, 3, 4].map(i => signalPair(i, -61, -80));
  for (const row of rows.slice(0, 3)) delete row.previous_report;
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  await tick();
  const note = root.getElementById('sensor-note');
  assert.doesNotMatch(note.textContent, /previous report/i);
  root.getElementById('sensor-toggle').click();
  assert.match(note.textContent, /previous report/i);
  const meter = root.querySelector('#sensor-readings li:last-child meter');
  delete rows[3].previous_report;
  rows[3].signal_dbm = -63;
  await timers.advance(1);
  assert.doesNotMatch(note.textContent, /previous report/i);
  assert.doesNotMatch(meter.getAttribute('aria-label'), /-61/);
  for (const reading of [meter.getAttribute('aria-valuetext'), meter.closest('li').querySelector('button').getAttribute('aria-label')]) {
    assert.match(reading, /-63 dBm.*\b7 s ago/);
    assert.doesNotMatch(reading, /previous report|27 s ago/i);
  }
  assert.equal(root.querySelector('#sensor-readings .sensor-prior'), null);
});

test('sensor preview reveals promoted rows after a reorder while the list is collapsed', async t => {
  const timers = controlTimers(t);
  const rows = [1, 2, 3, 4].map(i => signalPair(i, -61, -80));
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  await tick();
  const visible = () => [...root.querySelectorAll('#sensor-readings li:not([hidden]) button')].map(b => b.dataset.sensor);
  assert.deepEqual(visible(), ['HA signal 1', 'HA signal 2', 'HA signal 3']);
  rows.reverse();
  await timers.advance(1);
  assert.deepEqual(visible(), ['HA signal 4', 'HA signal 3', 'HA signal 2']);
  assert.equal(root.getElementById('sensor-toggle').getAttribute('aria-expanded'), 'false');
});

test('sensor preview keeps offscreen focus without scrolling back when another sensor disappears', async t => {
  const timers = controlTimers(t);
  const rows = [1, 2, 3].map(i => signalPair(i, -61, -80));
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  await tick();
  const list = root.getElementById('sensor-readings');
  const button = list.querySelector('[data-sensor="HA signal 2"]');
  button.focus();
  Object.defineProperty(document.documentElement, 'clientHeight', { configurable:true, value:dom.window.innerHeight });
  t.after(() => { delete document.documentElement.clientHeight; });
  button.getBoundingClientRect = () => new dom.window.DOMRect(0, -100, 150, 44);
  let scrolls = 0;
  button.scrollIntoView = () => scrolls++;
  rows.pop();
  await timers.advance(1);
  assert.equal(list.childElementCount, 2);
  assert.equal(root.activeElement, button);
  assert.equal(scrolls, 0);
});

test('sensor list shortcut keeps a compatible search and scrolls to the visible sensor', async t => {
  const paths = pathView(signalPair(1, -62, -68), signalPair(2, -88, -88),
    { kind: 'wifi_cache', scope: 'core', state: 'disabled' });
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const sensors = get('path-groups').querySelector('[value="Sensors"]');
  const search = get('path-filter');
  sensors.click();
  search.value = 'HA signal 2';
  search.dispatchEvent(new dom.window.Event('input'));
  const destinations = [];
  for (const row of get('coverage-rows').children) row.scrollIntoView = () => destinations.push(row.dataset.currentSignal);
  get('tab-overview').click();
  assert.equal(get('go-sources').textContent, 'View signal sensors');
  get('go-sources').click();
  assert.equal(root.activeElement, get('paths-table'));
  assert.equal(search.value, 'HA signal 2');
  assert.ok(sensors.checked && get('path-restore').hidden);
  assert.deepEqual(destinations, ['HA signal 2']);
  const visible = root.querySelectorAll('#coverage-rows tr:not([hidden])');
  assert.equal(visible.length, 1);
  assert.equal(visible[0].dataset.currentSignal, 'HA signal 2');
  assert.equal(requests.length, 1);
});

test('receiver report refresh respects scroll position for sensor rows, Back, radio and mesh', async t => {
  const timers = controlTimers(t);
  const sample = {id:'garden', medium:'sub-ghz', state:'fresh', measured_at:empty.at - 4, metrics:{rssi_dbm:-92}};
  const paths = pathView(signalPair(1, -62, -68),
    {kind:'radio_metrics', scope:'relay', source:sample.id, medium:sample.medium,
      state:'reported', basis:'sample', at:sample.measured_at},
    {kind:'mesh_cache', scope:'ha_mesh', family:'zigbee', state:'not_loaded', entry_states:[['setup_error',1]]});
  const { root } = mount(t, () => ({ ...empty, receiver_paths:paths, radio_sources:[sample] }));
  await tick();
  root.querySelector('#sensor-readings [data-sensor="HA signal 1"]').click();
  const table = root.getElementById('paths-table');
  const body = root.getElementById('coverage-rows');
  const head = table.querySelector('thead');
  const row = 'tr[data-current-signal][aria-current]';
  assert.equal(root.activeElement, body.querySelector(row));

  // The scrollport runs from 100 to 400, with 1 px borders and a 30 px sticky header.
  const viewport = dom.window.innerHeight;
  Object.defineProperty(document.documentElement, 'clientHeight', { configurable:true, value:viewport });
  Object.defineProperties(table, { clientTop: { value:1 }, clientHeight: { value:300 } });
  Object.defineProperty(head, 'offsetHeight', { value:30 });
  const scrolled = [];
  const proto = dom.window.HTMLElement.prototype;
  const original = Object.getOwnPropertyDescriptor(proto, 'scrollIntoView');
  proto.scrollIntoView = function () { if (table.contains(this)) scrolled.push(this); };
  t.after(() => {
    delete document.documentElement.clientHeight;
    if (original) Object.defineProperty(proto, 'scrollIntoView', original);
    else delete proto.scrollIntoView;
  });
  let offset, previous, before, after;
  const rect = (top, height) => new dom.window.DOMRect(0, top + offset, 240, height);
  const bounds = dom.window.Element.prototype.getBoundingClientRect;
  t.mock.method(dom.window.Element.prototype, 'getBoundingClientRect', function () {
    if (this === table) return rect(99, 302);
    if (head.contains(this)) return rect(100, 30);
    if (body.contains(this)) return rect(this === previous ? before : after, 20);
    return bounds.call(this);
  });
  async function refresh(selector, from, to, expectScroll, pageOffset = 0) {
    offset = pageOffset;
    before = from;
    after = to;
    previous = body.querySelector(selector);
    previous.focus({ preventScroll:true });
    scrolled.length = 0;
    await timers.advance(1);
    const restored = body.querySelector(selector);
    assert.ok(restored && root.activeElement === restored, selector);
    assert.equal(scrolled.length, Number(expectScroll), `${selector} from ${from} to ${to} at offset ${offset}`);
    if (expectScroll) assert.equal(scrolled[0], restored);
  }
  await refresh(row, 105, 410, false); // Fully behind the header.
  await refresh(row, 120, 410, true);  // Partially visible below it.
  await refresh(row, 400, 410, false); // Starts exactly at the bottom border.
  await refresh('.sensor-back', 410, 420, false);
  await refresh('.sensor-back', 390, 105, true);
  await refresh('button[data-radio-key]', 200, 410, false, viewport);
  await refresh('button[data-radio-key]', 200, 410, true, viewport - 210);
  await refresh('.mesh-action', 410, 420, false);
  await refresh('.mesh-action', 180, 410, true);
  await refresh(row, 180, 200, false);
});

test('sensor measurement opens its named report and returns to the same action only while it exists', async t => {
  const timers = controlTimers(t);
  const one = signalPair(1, -62, -68);
  const two = signalPair(2, -88, -88);
  let paths = pathView(one, two);
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  const get = id => root.getElementById(id);
  const action = () => get('measure-signal').querySelector('button');
  const escape = () => root.activeElement.dispatchEvent(new dom.window.KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
  await tick();
  const filter = get('path-filter');
  filter.value = 'signal 2';
  filter.dispatchEvent(new dom.window.Event('input'));
  const shortcut = action();
  shortcut.click();
  assert.equal(requests.length, 1);
  assert.equal(root.activeElement?.dataset.currentSignal, 'HA signal 1');
  assert.equal(filter.value, '');
  assert.equal(root.activeElement.querySelector('.sensor-back').textContent, 'Back to measurements');
  await timers.advance(1);
  escape();
  assert.equal(root.activeElement, shortcut);
  shortcut.click();
  paths = pathView(two, one);
  await timers.advance(1);
  assert.equal(root.activeElement?.dataset.currentSignal, 'HA signal 1');
  assert.notEqual(action(), shortcut);
  root.activeElement.querySelector('.sensor-back').click();
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(requests.length, 3);
});

test('sensor Escape returns to Measurements while table Escape restores the displaced report search', async t => {
  const timers = controlTimers(t);
  const sensor = signalPair(1, -62, -68);
  let paths = pathView(powerPath('Shed', 1), sensor, powerPath('Patio', 2));
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }), {}, false, 'sources');
  const get = id => root.getElementById(id);
  const escape = () => root.activeElement.dispatchEvent(new dom.window.KeyboardEvent('keydown',
    { key: 'Escape', bubbles: true, cancelable: true }));
  await tick();
  const search = get('path-filter');
  const spectrum = get('path-groups').querySelector('[value="Spectrum"]');
  const restore = get('path-restore');
  spectrum.click();
  search.value = 'Shed';
  search.dispatchEvent(new dom.window.Event('input'));
  get('tab-overview').click();
  const shortcut = get('measure-signal').querySelector('button');
  shortcut.click();
  const row = root.activeElement;
  assert.equal(row.dataset.currentSignal, 'HA signal 1');
  assert.ok(!restore.hidden && !spectrum.checked);
  const note = get(row.getAttribute('aria-describedby'));
  assert.ok(note.textContent.includes('Choose Restore previous filter to return to your search. Escape restores it when the table itself has focus.'));
  assert.equal(escape(), false);
  assert.equal(root.activeElement, shortcut);
  assert.equal(search.value, '');

  shortcut.click();
  root.activeElement.querySelector('.sensor-back').focus();
  paths = pathView(sensor, powerPath('Patio', 2), powerPath('Shed-west', 1));
  await timers.advance(1);
  assert.equal(root.activeElement.textContent, 'Back to measurements');
  assert.equal(escape(), false);
  assert.equal(root.activeElement, shortcut);
  assert.ok(!restore.hidden && !spectrum.checked);

  get('tab-sources').click();
  get('paths-table').focus();
  assert.equal(escape(), false);
  assert.equal(root.activeElement, search);
  assert.ok(restore.hidden && spectrum.checked);
  assert.equal(search.value, 'Shed');
  assert.equal(get('path-count').textContent, '1 of 3 reports');
  assert.match(root.querySelector('#coverage-rows tr:not([hidden])').textContent, /Shed-west/);
  assert.doesNotMatch(note.textContent, /Restore previous filter/);
  assert.equal(requests.length, 2);
});

test('sensor bars open the matching report and return by alias across polling and filtering', async t => {
  const timers = controlTimers(t);
  const rows = [1, 2, 3, 10].map(i => ({ kind:'ha_signal', scope:'ha_entity', state:'reported',
    basis:'ha_report', source:'HA signal ' + i, at:empty.at - i, signal_dbm:-50 - i }));
  let paths = pathView(...rows);
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, receiver_paths:paths }));
  await tick();
  const get = id => root.getElementById(id);
  const button = () => get('sensor-readings').querySelector('[data-sensor="HA signal 10"]');
  const current = () => get('coverage-rows').querySelector('tr[aria-current]');
  const filter = get('path-filter');
  const search = term => {
    filter.value = term;
    filter.dispatchEvent(new filter.ownerDocument.defaultView.Event('input'));
  };
  search('unknown');
  assert.ok(get('paths-note').hidden);
  search('signal 2');
  get('sensor-toggle').click();
  assert.match(button().getAttribute('aria-label'), /HA signal 10, -60 dBm/);
  button().focus();
  button().click();
  assert.equal(requests.length, 1);
  assert.equal(filter.value, '');
  assert.equal(current(), get('coverage-rows').lastElementChild);
  assert.equal(root.activeElement, current());
  assert.match(current().textContent, /HA signal 10.*-60 dBm.*Received by Home Assistant 10 s ago/);
  const stamp = current().querySelector('.sensor-at');
  assert.equal(stamp.querySelectorAll('bdi').length, 2);
  assert.match(stamp.firstElementChild.textContent, /,$/);
  assert.match(stamp.lastElementChild.textContent, /GMT|UTC/);
  assert.equal(current().querySelector('.path-guide'), null);
  assert.match(get('paths-note').textContent, /Sensors can repeat.*frequency/);
  assert.equal(current().getAttribute('aria-describedby'), 'paths-note');
  assert.equal(current().cells[3].lastElementChild.className, 'sensor-back');
  current().querySelector('.sensor-back').focus();
  paths = pathView({...rows[3],signal_dbm:-72}, ...rows.slice(0,3));
  await timers.advance(1);
  assert.equal(current(), get('coverage-rows').firstElementChild);
  assert.equal(root.activeElement, current().querySelector('.sensor-back'));
  assert.match(current().textContent, /-72 dBm/);
  root.activeElement.click();
  assert.equal(root.activeElement, button());
  assert.equal(current(), null);
  assert.equal(get('sensor-toggle').getAttribute('aria-expanded'), 'true');
  get('sensor-toggle').click();
  assert.equal(button().closest('li').hidden, false);
  paths = pathView(...rows);
  await timers.advance(1);
  assert.equal(root.activeElement, button());
  assert.equal(get('sensor-toggle').getAttribute('aria-expanded'), 'true');
  assert.equal(button().closest('li').hidden, false);
  search('signal 1');
  button().click();
  assert.equal(filter.value, 'signal 1');
  assert.equal(current().dataset.currentSignal, 'HA signal 10');
  current().dispatchEvent(new filter.ownerDocument.defaultView.KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
  assert.equal(root.activeElement, button());
  button().click();
  paths = pathView(...rows.slice(0,3));
  await timers.advance(1);
  assert.equal(current(), null);
  assert.equal(root.activeElement, get('paths-table'));
  assert.equal(get('coverage-rows').querySelector('.sensor-back'), null);
  setViewer({id:'limited',is_admin:false});
  assert.equal(get('coverage-rows').childElementCount, 0);
  assert.equal(get('sensor-readings').childElementCount, 0);
});

test('a sensor reload retires the selected row even if its number, unit and reading are unchanged', async t => {
  const timers = controlTimers(t);
  const sensor = { ...signalPair(1, -60, -64), selected: true };
  let revision = '0123456789abcdef';
  const { root, requests } = mount(t, () => ({ ...empty,
    receiver_paths: { ...pathView(sensor, dbReport(2, 8)), signal_revision: revision } }));
  await tick();
  const get = id => root.getElementById(id);
  const measurement = () => get('measure-signal').querySelector('button');
  const preview = () => get('sensor-readings').querySelector('button');
  const notice = get('signal-change'), shortcut = measurement(), button = preview();
  assert.equal(notice.hidden, true);
  shortcut.click();
  root.querySelector('.sensor-back').focus();
  await timers.advance(1);
  assert.equal(root.activeElement, root.querySelector('.sensor-back'));
  assert.equal(root.querySelectorAll('.sensor-at time').length, 2);
  assert.equal(measurement(), shortcut);
  assert.equal(preview(), button);
  revision = 'fedcba9876543210';
  await timers.advance(1);
  assert.equal(root.activeElement, notice);
  assert.equal(notice.closest('[hidden]'), null);
  assert.equal(notice.closest('[role="tabpanel"]'), get('page-sources'));
  assert.match(notice.textContent, /Sensor numbers may have changed/);
  assert.equal(root.querySelector('.sensor-back, .sensor-at, [data-signal-alias][aria-current]'), null);
  assert.equal(shortcut.isConnected, false);
  assert.equal(button.isConnected, false);
  shortcut.click();
  assert.equal(root.activeElement, notice);
  assert.doesNotMatch(root.innerHTML, /0123456789abcdef|fedcba9876543210/);
  const toggle = () => get('coverage-rows').querySelector('.signal-time-toggle');
  toggle().click();
  assert.equal(notice.hidden, true);
  await timers.advance(1);
  assert.equal(root.activeElement, toggle());
  assert.equal(toggle().getAttribute('aria-expanded'), 'true');
  revision = '2222222222222222';
  await timers.advance(1);
  assert.equal(root.activeElement, notice);
  assert.equal(toggle().getAttribute('aria-expanded'), 'false');
  assert.equal(requests.length, 5);
  get('tab-overview').click();
  assert.equal(notice.hidden, true);
  measurement().click();
  assert.equal(root.activeElement.dataset.currentSignal, 'HA signal 1');
});

test('reused sensor numbers release preview and settings focus while preserving a typed search', async t => {
  const timers = controlTimers(t);
  let revision = '1111111111111111';
  let sensor = dbReport(1, 8);
  const { root, setViewer } = mount(t, () => ({ ...empty,
    receiver_paths: { ...pathView(sensor), signal_revision: revision } }));
  await tick();
  const get = id => root.getElementById(id);
  const notice = get('signal-change');
  for (const id of ['measure-signal', 'sensor-readings', 'sensor-outages']) {
    if (id === 'sensor-outages') {
      sensor = { kind: 'ha_signal', scope: 'ha_entity', selected: true, source: 'HA signal 1',
        state: 'waiting', basis: null, at: null, waiting_reason: 'disabled' };
      await timers.advance(1);
    }
    const old = get(id).querySelector('button');
    old.focus();
    revision = revision === '1111111111111111' ? '2222222222222222' : '1111111111111111';
    await timers.advance(1);
    assert.equal(root.activeElement, notice);
    assert.equal(notice.closest('[hidden]'), null);
    assert.equal(notice.closest('[role="tabpanel"]'), get('page-overview'));
    assert.equal(old.isConnected, false);
    get(id).querySelector('button').click();
    assert.equal(notice.hidden, true);
    get('tab-overview').click();
  }
  get('go-sources').click();
  const search = get('path-filter');
  search.value = 'HA signal 1';
  search.dispatchEvent(new dom.window.Event('input'));
  get('sensor-entities-link').focus();
  revision = '4444444444444444';
  await timers.advance(1);
  assert.equal(root.activeElement, notice);
  assert.equal(search.value, 'HA signal 1');
  search.focus();
  revision = '5555555555555555';
  await timers.advance(1);
  assert.equal(root.activeElement, search);
  assert.equal(notice.hidden, false);
  assert.equal(search.value, 'HA signal 1');
  get('path-clear').click();
  assert.equal(notice.hidden, true);
  get('sensor-entities-link').focus();
  revision = '6666666666666666';
  await timers.advance(1);
  assert.equal(root.activeElement, notice);
  setViewer({ id:'limited', is_admin:false });
  assert.equal(notice.hidden, true);
  assert.equal(root.activeElement, get('signal-status'));
});

test('a sensor reload leaves the reader in place after scrolling past the focused sensor', async t => {
  const timers = controlTimers(t);
  let revision = '1111111111111111';
  const paths = pathView(signalPair(1, -60, -62), signalPair(2, -70, -74));
  const { root } = mount(t, () => ({ ...empty, receiver_paths: { ...paths, signal_revision: revision } }));
  await tick();
  root.querySelector('#sensor-readings button').click();
  const table = root.getElementById('paths-table'), notice = root.getElementById('signal-change');
  Object.defineProperty(table, 'clientHeight', { value: 300 });
  table.getBoundingClientRect = () => new dom.window.DOMRect(0, 100, 240, 300);
  root.activeElement.getBoundingClientRect = () => new dom.window.DOMRect(0, -50, 240, 100);
  table.scrollTop = 150;
  const reveal = t.mock.fn();
  notice.scrollIntoView = reveal;
  revision = '2222222222222222';
  await timers.advance(1);
  assert.equal(root.activeElement, notice);
  assert.equal(reveal.mock.callCount(), 0);
  assert.equal(table.scrollTop, 150);
});

test('older snapshots keep sensor details only across other unmarked snapshots', async t => {
  const timers = controlTimers(t);
  let paths = pathView(signalPair(1, -63, -61));
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }), {}, false, 'sources');
  await tick();
  const notice = root.getElementById('signal-change');
  const toggle = () => root.querySelector('.signal-time-toggle');
  toggle().click();
  await timers.advance(1);
  assert.equal(toggle().getAttribute('aria-expanded'), 'true');
  for (const revision of ['0000000000000001', undefined, 'invalid-marker', 'invalid-marker']) {
    paths = { ...paths, signal_revision: revision };
    await timers.advance(1);
    assert.equal(root.activeElement, notice);
    assert.equal(toggle().getAttribute('aria-expanded'), 'false');
    assert.doesNotMatch(root.innerHTML, /invalid-marker/);
    toggle().click();
  }
});

test('duplicate signal aliases cannot link to another reading or inherit keyboard focus', async t => {
  const timers = controlTimers(t);
  const row = {kind:'ha_signal', scope:'ha_entity', state:'reported', source:'HA signal 1',
    at:empty.at, basis:'ha_report', signal_dbm:-68};
  let paths = pathView(row);
  const {root} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  root.querySelector('#sensor-readings button').focus();
  paths = pathView(row, {...row,signal_dbm:-76});
  await timers.advance(1);
  assert.equal(root.activeElement.id, 'go-sources');
  assert.equal(root.querySelector('#sensor-readings button'), null);
  assert.equal(root.querySelector('[data-current-signal]'), null);
  assert.doesNotMatch(root.querySelector('#coverage-rows').textContent, /dBm/);
});

test('sensor-only overview shows reported dBm and jumps to evidence without another request', async t => {
  const report = { kind: 'ha_signal', scope: 'ha_entity', source: 'HA signal 1', state: 'reported', at: empty.at - 3, basis: 'ha_report', signal_dbm: -67 };
  let snapshot = { ...empty, receiver_paths: pathView(report, { ...report, source: 'HA signal 2', signal_dbm: -92 }) };
  const { root, requests, setViewer } = mount(t, () => snapshot);
  await tick();
  const get = id => root.getElementById(id);
  const plot = get('sensor-preview');
  assert.equal(plot.hidden, false);
  assert.equal(get('trend-empty').hidden, true);
  assert.match(plot.textContent, /HA signal 1.*-67 dBm.*HA signal 2.*-92 dBm/s);
  assert.deepEqual([...plot.querySelectorAll('meter')].map(m => [m.min,m.max,m.value]), [[-100,0,-67],[-100,0,-92]]);
  assert.match(get('signal-status').textContent, /2 signal sensors/);
  assert.equal(get('overview-sensors').textContent, '2 recent reports');
  assert.equal(get('go-sources').textContent, 'View signal sensors');
  get('go-sources').click();
  assert.equal(root.activeElement.id, 'paths-table');
  assert.equal(get('page-sources').hidden, false);
  assert.equal(requests.length, 1);
  get('tab-overview').click();
  get('measure-signal').querySelector('button').click();
  assert.equal(root.activeElement, get('paths-table').querySelector('[aria-current]'));
  assert.equal(root.activeElement.dataset.currentSignal, report.source);
  get('tab-overview').click();
  get('measure-signal').querySelector('button').focus();
  snapshot = { ...empty, receiver_paths: pathView({ ...report, state: 'stale' }, { ...report, signal_dbm: 101 }, { ...report, signal_dbm: null }) };
  get('refresh').click();
  await tick();
  assert.equal(plot.hidden, true);
  assert.equal(plot.querySelectorAll('meter').length, 0);
  assert.equal(root.activeElement.id, 'go-sources');
  assert.equal(get('measure-signal').querySelector('button'), null);
  assert.equal(get('overview-sensor-row').hidden, true);
  assert.equal(get('overview-sensors').textContent, '');
  assert.doesNotMatch(plot.textContent, /HA signal 1|-67/);
  assert.equal(get('trend-empty').hidden, false);
  snapshot = { ...empty, receiver_paths: pathView(report) };
  get('refresh').click();
  await tick();
  assert.equal(plot.hidden, false);
  setViewer({id:'limited',is_admin:false});
  assert.equal(plot.hidden,true);
  await tick();
  assert.equal(plot.querySelectorAll('meter').length,0);
  assert.doesNotMatch(get('page-overview').textContent, /HA signal 1|-67/);
});

test('passive shortcut follows Bluetooth, then Wi-Fi, then setup when reports stop', async t => {
  let snapshot = { ...empty, ble: live.ble };
  const { root, requests } = mount(t, () => snapshot);
  await tick();
  const get = id => root.getElementById(id);
  for (const [view,label,focus] of [[snapshot,'View Bluetooth','ble-title'],[live,'View Wi-Fi','wifi-title'],[empty,'View data sources','coverage-title']]) {
    snapshot = view;
    get('refresh').click();
    await tick();
    const before = requests.length;
    assert.equal(get('go-sources').textContent, label);
    get('go-sources').click();
    assert.equal(root.activeElement.id,focus);
    assert.equal(requests.length,before);
    get('tab-overview').click();
  }
  assert.match(get('trend-empty-detail').textContent,/Settings/);
  assert.match(get('next-step-detail').textContent,/separate/);
});

test('empty activity follows local checks and gives current counts priority over setup', async t => {
  const local = state => ({ kind: 'wifi_cache', scope: 'core', state });
  const relay = { ...local('no_recent'), scope: 'relay' };
  const off = { ...empty, ble: { state: 'disabled', count: null } };
  let snapshot = { ...off, receiver_paths: pathView(relay, local('disabled')) };
  const { root } = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  await tick();
  assert.equal(get('trend-empty-detail').textContent, 'Turn on Nearby Wi-Fi or Nearby Bluetooth to see activity here.');
  for (const [state, expected] of [
    ['waiting', /checked for saved Wi-Fi results/], ['no_recent', /without starting a scan/],
    ['no_interface', /can see your Wi-Fi adapter/], ['stale', /Sources/],
    ['unavailable', /Sources/],
  ]) {
    snapshot = { ...empty, receiver_paths: pathView(relay, local(state)) };
    get('refresh').click();
    await tick();
    assert.match(get('trend-empty-detail').textContent, expected);
    assert.doesNotMatch(get('trend-empty-detail').textContent, /turn on/);
  }
  snapshot = { ...off, receiver_paths: pathView(local('disabled')),
    wifi_sources: [{ id: 'relay', state: 'fresh', count: 0, interfaces: [] }] };
  get('refresh').click();
  await tick();
  assert.equal(get('overview-wifi').textContent, '0 saved Wi-Fi results');
  assert.equal(get('trend-empty-title').textContent, 'Waiting for activity history');
  snapshot = live;
  get('refresh').click();
  await tick();
  assert.equal(get('trend-empty').hidden, true);
});

test('disabled monitoring names the shipped options and offers one route back to setup', async t => {
  const { poll } = controlTimers(t);
  const file = new URL('../custom_components/spectrum_observatory/translations/en.json', import.meta.url);
  const { config, options } = JSON.parse(readFileSync(file, 'utf8'));
  const off = { state: 'disabled', source: null, at: null, basis: null };
  const sensor = { ...off, kind: 'ha_signal', scope: 'ha_entity' };
  const mesh = { ...off, kind: 'mesh_cache', scope: 'ha_mesh', family: 'mesh' };
  const wifi = { ...off, kind: 'wifi_cache', scope: 'core' };
  const ble = { ...off, kind: 'ble_cache', scope: 'ha' };
  const snapshot = { ...empty, ble: { state: 'disabled' }, receiver_paths: pathView(sensor, mesh, wifi, ble) };
  const { root, setViewer } = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const update = async (...rows) => { snapshot.receiver_paths = pathView(...rows); poll(); await tick(); };
  const links = () => [...get('page-overview').querySelectorAll('a:not([hidden])')]
    .filter(link => link.getAttribute('href') === get('settings-link').getAttribute('href'));
  await tick();
  assert.equal(get('signal-status').textContent, 'Nearby monitoring is off');
  assert.equal(get('trend-title').textContent, 'Set up monitoring');
  assert.match(get('trend-empty-detail').textContent, /On the next page, select the gear/);
  assert.equal(get('roster-title').textContent, 'What you can monitor');
  assert.match(get('overview-mesh').textContent, /Zigbee, Z-Wave, Thread and Matter/);
  assert.equal(get('overview-sensor-row').hidden, false);
  assert.match(get('overview-sensors').textContent, /8 sensors.*dBm or dB/);
  assert.match(get('overview-ble').textContent, /addresses.*last minute/);
  assert.match(get('overview-wifi').textContent, /Linux adapters/);
  assert.equal(get('sensor-disabled-link').hidden, true);
  assert.equal(get('signal-detail').textContent, '');
  assert.equal(get('go-sources').textContent, 'View source details');
  assert.deepEqual(links(), [get('overview-wifi-settings')]);
  assert.equal(links()[0].textContent, config.step.user.title);
  const guides = [...get('coverage-rows').querySelectorAll('.path-guide')];
  for (const [index, key] of ['use_ha_signal_strength', 'use_mesh_diagnostics', 'use_local_wifi', 'use_bluetooth'].entries()) {
    const label = options.step.init.data[key];
    assert.equal(label, config.step.user.data[key]);
    assert.equal(get('roster-' + ['sensor', 'mesh', 'wifi', 'ble'][index]).textContent, label);
    assert.ok(guides[index].textContent.includes('“' + label + '”'), guides[index].textContent);
  }
  for (const extra of [
    { trends: [{ at: empty.at, wifi: 0, ble: null }] },
    { feed_enabled: true },
    { receiver_health: { state: 'disabled', receivers: [] } },
    { wifi_sources: live.wifi_sources },
    { power_sources: live.power_sources },
  ]) {
    Object.assign(snapshot, extra);
    await update(sensor, mesh, wifi, ble);
    assert.equal(get('page-overview').hasAttribute('data-local-setup'), false);
    assert.equal(get('roster-title').textContent, 'Sources');
    assert.equal(get('roster-ble').textContent, 'Bluetooth');
    assert.equal(get('overview-mesh').textContent, 'Diagnostics are off');
    assert.equal(get('overview-sensors').textContent, 'Monitoring is off');
    for (const key of Object.keys(extra)) delete snapshot[key];
    Object.assign(snapshot, empty, { ble: { state: 'disabled' } });
  }
  await update(sensor, mesh, wifi, ble);
  assert.equal(get('trend-title').textContent, 'Set up monitoring');
  snapshot.ble = live.ble;
  for (const rows of [[sensor, mesh], [mesh], [sensor]]) {
    await update(...rows);
    assert.equal(get('page-overview').hasAttribute('data-local-setup'), false);
    assert.deepEqual(links(), [get('source-settings')]);
  }
  get('source-settings').focus();
  await update(sensor, mesh, { ...sensor, kind: 'ha_signal_db', state: 'waiting' }, { ...mesh, family: 'zigbee', state: 'loaded' });
  assert.equal(root.activeElement, get('go-sources'));
  for (const rows of [[sensor, sensor, mesh, mesh], [{ ...sensor, selected: true }, { ...mesh, source: 'Controller 1' }],
    [{ ...sensor, signal_dbm: -70 }, { ...mesh, at: empty.at }], [{ ...sensor, scope: 'relay' }, { ...mesh, scope: 'relay' }]]) {
    await update(...rows);
    assert.equal(get('overview-sensor-row').hidden, true);
    assert.doesNotMatch(get('overview-mesh').textContent, /off/);
    assert.deepEqual(links(), []);
    assert.doesNotMatch(get('coverage-rows').textContent, /Signal strength sensors|Mesh and Matter diagnostics/);
  }
  await update(sensor, mesh);
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.equal(get('overview-sensor-row').hidden, true);
  assert.deepEqual(links(), []);
});

test('disabled mesh integrations lead to their own settings and unconfigured ones stay optional', async t => {
  const { poll } = controlTimers(t);
  const row = { kind: 'mesh_cache', scope: 'ha_mesh', state: 'not_configured', source: null, at: empty.at, basis: 'cache_check' };
  const families = ['zigbee', 'zwave', 'matter', 'thread_router'];
  let rows = families.map(family => ({ ...row, family }));
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  await tick();
  const get = id => root.getElementById(id);
  const reports = get('coverage-rows');
  assert.equal(get('overview-mesh').textContent, 'No mesh integrations set up');
  assert.equal(reports.querySelector('a'), null);
  assert.doesNotMatch(reports.textContent, /checked for updates|loaded integration/i);
  rows[0] = { ...rows[0], state: 'disabled' };
  poll(); await tick();
  assert.equal(get('overview-mesh').textContent, 'ZHA is disabled');
  assert.equal(reports.querySelectorAll('a:not([hidden])').length, 1);
  rows = rows.map(item => ({ ...item, state: 'disabled' }));
  poll(); await tick();
  assert.equal(get('overview-mesh').textContent, 'Mesh integrations are disabled');
  assert.equal(get('source-settings').hidden, true);
  assert.deepEqual([...reports.querySelectorAll('a:not([hidden])')].map(link => link.getAttribute('href')),
    ['zha', 'zwave_js', 'matter', 'otbr'].map(domain => '/config/integrations/integration/' + domain));
  assert.doesNotMatch(reports.textContent, /integration options/);
  get('tab-sources').click();
  reports.querySelector('a').focus();
  poll(); await tick();
  assert.equal(root.activeElement, reports.querySelector('a'));
  rows = [rows[0], rows[0], rows[1], rows[2]];
  poll(); await tick();
  assert.equal(root.activeElement, get('paths-table'));
  assert.equal(get('overview-mesh').textContent, 'No readings reported');
  assert.equal(reports.querySelectorAll('a:not([hidden])').length, 2);
  rows = [{ ...row, state: 'disabled', family: 'matter_thread' }, { ...row, state: 'disabled', family: 'unknown' },
    { ...row, state: 'disabled', family: 'zwave', source: 'Controller 1' }, { ...row, state: 'disabled', family: 'zigbee', at: null }];
  poll(); await tick();
  assert.equal(reports.querySelector('a'), null);
  assert.equal(get('overview-mesh').textContent, 'No readings reported');
});

test('only an explicit local Wi-Fi setting offers setup and relay readings stay independent', async t => {
  const { poll } = controlTimers(t);
  const local = { kind: 'wifi_cache', scope: 'core', state: 'disabled' };
  const relay = { ...local, scope: 'relay' };
  const snapshot = { ...empty, receiver_paths: pathView(local), ble: { state: 'disabled' } };
  const { root, setViewer } = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const update = async paths => { snapshot.receiver_paths = paths; poll(); await tick(); };
  await tick();
  const link = get('overview-wifi-settings');
  assert.equal(link.parentElement, get('trend-empty'));
  assert.equal(get('trend-title').textContent, 'Nearby activity');
  assert.equal(get('trend-empty-title').hidden, true);
  assert.equal(get('measurements').hidden, true);
  assert.match(get('measurement-note').textContent, /No current readings/);
  const setup = get('wifi-settings');
  for (const action of [link, setup]) {
    assert.equal(action.hidden, false);
    assert.equal(action.getAttribute('href'), get('settings-link').getAttribute('href'));
  }
  assert.equal(get('overview-ble-setup').querySelectorAll('a:not([hidden])').length, 0);
  assert.match(get('wifi-empty').textContent, /Nearby Wi-Fi is off/);
  link.focus();
  snapshot.trends = [{ at: empty.at, wifi: 0, ble: null }];
  await update(pathView(local));
  assert.equal(get('trend-empty').hidden, true);
  assert.equal(link.parentElement, get('overview-wifi').parentElement);
  assert.equal(get('trend-title').textContent, 'Nearby activity');
  assert.equal(root.activeElement, get('go-sources'));
  snapshot.trends = [];
  await update(pathView(local));
  assert.equal(link.parentElement, get('trend-empty'));
  link.focus();
  await update(pathView(relay));
  assert.equal(root.activeElement, get('go-sources'));
  for (const paths of [pathView(relay), pathView(local, { ...local, state: 'waiting' }),
    { version: 2, rows: [local] }, null]) {
    await update(paths);
    assert.ok(link.hidden && setup.hidden);
    assert.doesNotMatch(get('wifi-empty').textContent, /is off/);
  }
  snapshot.ble = live.ble;
  snapshot.wifi_sources = [{ ...live.wifi_sources[0], id: 'relay' }];
  await update(pathView(local));
  assert.equal(get('overview-wifi').textContent, '2 saved Wi-Fi results');
  assert.equal(link.parentElement, get('overview-wifi').parentElement);
  assert.equal(get('measurements').hidden, false);
  assert.equal(get('wifi-local-off').hidden, false);
  assert.equal(get('wifi-table').hidden, false);
  assert.equal(get('wifi-empty').hidden, true);
  assert.equal(setup.hidden, false);
  get('tab-sources').click();
  setup.focus();
  await update(pathView({ ...local, state: 'waiting' }));
  assert.equal(root.activeElement, get('wifi-title'));
  assert.ok(get('wifi-local-off').hidden && setup.hidden);
  await update(pathView(local));
  setup.focus();
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.ok(link.hidden && setup.hidden);
  assert.equal(root.activeElement, get('signal-status'));
});

test('Wi-Fi setup distinguishes first check, missing interfaces and unavailable readers', async t => {
  const { poll } = controlTimers(t);
  const snapshot = { ...empty };
  const { root } = mount(t, () => snapshot);
  await tick();
  for (const [state, detail] of [
    ['waiting', /hasn’t checked/], ['no_interface', /No Wi-Fi interface/],
    ['no_iw', /iw tool/], ['unsupported', /requires Linux/], ['unavailable', /couldn’t read/],
  ]) {
    snapshot.receiver_paths = pathView({ kind: 'wifi_cache', scope: 'core', state });
    snapshot.wifi_sources = state === 'waiting' ? [] : [{ id: 'Home Assistant', state, interfaces: [] }];
    poll();
    await tick();
    assert.match(root.getElementById('wifi-empty').textContent, detail);
    assert.equal(root.getElementById('wifi-settings').hidden, true);
  }
});

test('a channel check with no interface only points to current links from that source', async t => {
  const timers = controlTimers(t);
  const local = {id:'Home Assistant',state:'no_interface',interfaces:[]};
  const link = {state:'checked',links:[{id:'radio-3',state:'no_association'}]};
  const relay = {...local,id:'studio',station:link};
  const data = {...empty,wifi_sources:[local,relay],wifi_link:{state:'no_interface',links:[]},
    receiver_paths:pathView({kind:'wifi_cache',scope:'core',state:'no_interface'})};
  const {root,dom,requests} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const message = () => get('wifi-empty').textContent;
  await tick();
  const select = get('wifi-select');
  const choose = id => {
    select.value = id;
    select.dispatchEvent(new dom.window.Event('change'));
  };
  assert.match(message(),/No Wi-Fi interface appeared in the channel check/);
  assert.match(get('trend-empty-detail').textContent,/adapter/);
  choose('studio');
  assert.match(message(),/See Wi-Fi links below/);
  assert.doesNotMatch(message(),/adapter/);
  assert.equal(requests.length,1);
  data.wifi_link = link;
  relay.station = {state:'stale',links:link.links};
  await timers.advance(1);
  assert.match(message(),/No Wi-Fi interface/);
  assert.doesNotMatch(message(),/links below/);
  choose('Home Assistant');
  assert.match(message(),/See Wi-Fi links below/);
  assert.equal(get('trend-empty-title').textContent,'No local channel results');
  assert.match(get('trend-empty-detail').textContent,/local Wi-Fi links/);
  data.wifi_link = {state:'unavailable',links:[]};
  await timers.advance(1);
  assert.match(message(),/No Wi-Fi interface/);
  assert.doesNotMatch(get('trend-empty-detail').textContent,/local Wi-Fi links/);
});

test('switching to a viewer removes local setup advice with the admin controls', async t => {
  const snapshot = { ...empty, ble: { state: 'disabled', count: null },
    receiver_paths: pathView({ kind: 'wifi_cache', scope: 'core', state: 'disabled' }) };
  const { root, setViewer } = mount(t, () => snapshot);
  await tick();
  const detail = root.getElementById('trend-empty-detail');
  assert.match(detail.textContent, /^Turn on Nearby/);
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.equal(root.getElementById('settings-link').hidden, true);
  assert.match(detail.textContent, /administrator/);
  assert.doesNotMatch(detail.textContent, /turn on Nearby|Refresh|reconnect/i);
  setViewer(adminViewer);
  await tick();
  assert.match(detail.textContent, /^Turn on Nearby/);
});

test('access changes hide every workspace and return focus only when the panel owns it', async t => {
  const { root, setViewer, requests } = mount(t, () => live);
  const get = id => root.getElementById(id);
  const guest = { ...adminViewer, is_admin: false };
  await tick();
  for (const page of ['overview', 'spectrum', 'surveys', 'sources', 'events']) {
    const tab = get('tab-' + page);
    tab.click();
    await tick();
    const content = get('page-' + page);
    content.focus();
    const before = requests.length;
    setViewer(guest);
    assert.equal(root.activeElement, get('signal-status'));
    assert.equal(root.activeElement.closest('[hidden]'), null);
    for (const id of ['workspaces', 'refresh', 'settings-link', 'receiver-watch', 'page-' + page]) {
      assert.ok(get(id).closest('[hidden]'), id);
    }
    assert.equal(get('menu').closest('[hidden]'), null);
    assert.match(get('signal-detail').textContent, /administrator account/);
    await tick();
    assert.equal(requests.length, before);
    setViewer(adminViewer);
    await tick();
    assert.equal(root.activeElement, tab);
    assert.equal(content.closest('[hidden]'), null);
    assert.equal(get('refresh').hidden, false);
  }
  get('settings-link').focus();
  setViewer(guest);
  assert.equal(root.activeElement, get('signal-status'));
  get('menu').tabIndex = 0;
  get('menu').focus();
  setViewer(adminViewer);
  await tick();
  assert.equal(root.activeElement, get('menu'));
});

test('Overview distinguishes zero counts, overlapping sources, a reset and disabled monitoring', async t => {
  const snapshot = { ...empty, wifi_sources: [{ id: 'relay', state: 'fresh', count: 0 }],
    ble: { state: 'fresh', count: 1, scanners: 1, window_reset: true } };
  const { root } = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  assert.equal(get('signal-status').textContent, 'Wi-Fi and Bluetooth counts');
  assert.equal(get('signal-detail').textContent, '0 saved Wi-Fi results · 1 address since the last reset');
  snapshot.wifi_sources.push(...live.wifi_sources);
  await refresh();
  assert.match(get('signal-detail').textContent, /same access point.*since the last reset/);
  assert.doesNotMatch(get('signal-detail').textContent, /last minute|receiver/);
  assert.match(get('next-step-detail').textContent, /separate spectrum receiver/);
  snapshot.wifi_sources = [];
  snapshot.ble = { state: 'disabled', count: null };
  snapshot.receiver_paths = pathView({ kind: 'wifi_cache', scope: 'core', state: 'disabled' });
  await refresh();
  assert.equal(get('signal-status').textContent, 'Nearby monitoring is off');
  snapshot.receiver_health = { state: 'disabled', expected: 1, receivers: [] };
  await refresh();
  assert.equal(get('signal-status').textContent, 'Receiver reports paused');
  delete snapshot.receiver_health;
  snapshot.feed_enabled = true;
  await refresh();
  assert.equal(get('signal-status').textContent, 'Waiting for the first reading');
  assert.match(get('signal-detail').textContent, /sender/);
});

test('overview distinguishes a fresh zero from unavailable and points to setup', async t => {
  const snapshot = { ...empty, ble: { state: 'fresh', count: 0, scanners: 1 } };
  const { root } = mount(t, () => snapshot);
  await tick();
  assert.match(root.querySelector('#overview-wifi').textContent, /Not reporting/);
  assert.match(root.querySelector('#overview-ble').textContent, /0 addresses/);
  assert.equal(root.querySelector('#signal-status').textContent, 'Bluetooth counts');
  assert.equal(root.querySelector('#trend-empty-title').textContent, 'Waiting for activity history');
  assert.match(root.querySelector('#trend-empty-detail').textContent, /latest count/);
  assert.equal(root.querySelector('#trend-body').hidden, true);
  assert.equal(root.querySelector('#trend-note').hidden, true);
  assert.equal(root.querySelector('#settings-link').getAttribute('aria-label'), 'Settings');
  assert.equal(root.querySelector('#refresh').getAttribute('aria-label'), 'Refresh');
  assert.equal(root.querySelector('#settings-link').getAttribute('href'), '/config/integrations/integration/spectrum_observatory');
  root.querySelector('#go-spectrum').click();
  assert.equal(root.querySelector('#page-spectrum').hidden, false);
  assert.equal(root.activeElement.id, 'tab-spectrum');
});

test('activity, Bluetooth and mesh keep the selected instant across a repeated hour and profile change', async t => {
  const at = Date.parse('2026-11-01T06:00:10Z') / 1000;
  const times = [at - 30, at - 20, at];
  const snapshot = { ...empty, at, ble: live.ble,
    trends: times.map((at, i) => ({ at, wifi: i === 1 ? null : i, ble: 2 })),
    ble_signal_history: times.map((at, i) => i === 1 ? { at } : { at, count: 1, median_dbm: -70, strongest_dbm: -70 }),
    mesh_history: { at: times, zigbee: [[0, 'reported'], [1, 'partial'], [2, 'reported']] },
  };
  const { root, setViewer, requests } = mount(t, () => snapshot);
  const zone = time_zone => setViewer(adminViewer, true, {
    locale: { time_zone: 'server', time_format: '24', language: 'en-US' }, config: { time_zone },
  });
  const get = id => root.getElementById(id);
  const select = name => {
    const control = get(name + '-cursor');
    assert.match(control.getAttribute('aria-valuetext'), /01:00:10 GMT-5/);
    control.focus();
    control.value = '1';
    control.dispatchEvent(new dom.window.Event('input'));
    assert.match(control.getAttribute('aria-valuetext'), /01:59:50 GMT-4/);
    assert.match(get(name + '-readout').textContent, /Selected.*01:59:50 GMT-4/);
  };
  zone('America/New_York');
  await tick();
  select('trend');
  assert.match(get('trend').textContent, /30 s ago.*just now/);
  assert.match(get('trend-cursor').getAttribute('aria-valuetext'), /Wi-Fi: no reading/);
  get('tab-sources').click();
  select('ble');
  assert.match(get('ble-signal').textContent, /30 s ago.*just now/);
  assert.match(get('ble-readout').textContent, /No new reading/);
  select('mesh');
  const mark = get('mesh-tracks').querySelector('[data-selected]');
  zone('UTC');
  assert.equal(root.activeElement, get('mesh-cursor'));
  assert.equal(get('mesh-tracks').querySelector('[data-selected]'), mark);
  assert.match(get('mesh-cursor').getAttribute('aria-valuetext'), /05:59:50.*Partial check/);
  for (const name of ['mesh', 'ble', 'trend']) {
    if (name === 'trend') get('tab-overview').click();
    assert.equal(get(name + '-cursor').value, '1');
    assert.match(get(name + '-readout').textContent, /Selected.*05:59:50/);
    assert.doesNotMatch(get(name + '-readout').textContent, /GMT/);
  }
  assert.equal(requests.length, 1);
});

test('unchanged mesh checks acquire a date when the Home Assistant clock passes midnight', async t => {
  const timers = controlTimers(t);
  const at = Date.parse('2026-12-31T23:59:59Z') / 1000;
  const data = { ...empty, at, mesh_history: { at: [at - 30, at], zigbee: [[0, 'reported']] } };
  const { root, setViewer } = mount(t, () => data, {}, false, 'sources');
  setViewer(adminViewer, true, { locale: { time_format: '24', language: 'en-US' }, config: { time_zone: 'UTC' } });
  await tick();
  const output = root.getElementById('mesh-readout');
  assert.match(output.textContent, /Latest · 23:59:59 · Check 2 of 2/);
  const clock = output.querySelector('bdi');
  assert.equal(clock.textContent, '23:59:59');
  data.at += 2;
  await timers.advance(1);
  assert.match(output.textContent, /Latest.*2026.*23:59:59 GMT.*Check 2 of 2/);
  assert.match(clock.textContent, /2026.*23:59:59 GMT/);
  assert.equal(output.querySelector('.position').textContent, 'Check 2 of 2');
  assert.ok(root.getElementById('mesh-cursor').getAttribute('aria-valuetext').startsWith(output.textContent));
});

test('Bluetooth signal history shows only new RSSI, retains the cursor and breaks both lines at gaps', async t => {
  const row = (offset, median, strongest) => ({ at: empty.at + offset, count: 3, median_dbm: median, strongest_dbm: strongest });
  const signal = [row(-40, -62, -45), row(-30, -73.5, -42), { at: empty.at - 20 }, row(-10, -85, -55), row(0, -58, -41)];
  const snapshot = { ...empty, ble: live.ble, ble_signal_history: signal };
  const { dom, root, requests } = mount(t, () => snapshot);
  await tick();
  root.querySelector('#tab-sources').click();
  const get = id => root.querySelector(`#${id}`);
  const control = get('ble-cursor'), readout = get('ble-readout');
  assert.equal(get('ble-history').hidden, false);
  assert.equal(control.value, '4');
  assert.match(readout.textContent, /3\u00a0reports.*-58\u00a0dBm.*-41\u00a0dBm/);
  assert.equal(get('ble-median').textContent, '-70 dBm');
  for (const cls of ['ble-typical', 'ble-strongest']) {
    const path = get('ble-signal').querySelector(`.${cls}`).getAttribute('d');
    assert.equal(path.match(/M/g).length, 2);
    assert.equal(path.match(/L/g).length, 2);
  }
  control.value = '2';
  control.dispatchEvent(new dom.window.Event('input'));
  assert.match(readout.textContent, /No new reading/);
  assert.doesNotMatch(readout.textContent, /dBm/);
  assert.equal(control.getAttribute('aria-valuetext'), readout.textContent);
  control.value = '1';
  control.dispatchEvent(new dom.window.Event('input'));
  assert.match(readout.textContent, /-73.5\u00a0dBm/);
  assert.equal(requests.length, 1);
  signal.shift();
  signal.push({ at: empty.at + 10 });
  get('refresh').click();
  await tick();
  assert.equal(control.value, '0');
  assert.match(readout.textContent, /-73.5\u00a0dBm/);
  assert.equal(get('rf-body').hidden, true);
});

test('Bluetooth readings use scanner counts from the selected interval only', async t => {
  const timers = controlTimers(t);
  const point = {at:empty.at, count:19, contributing_scanners:17, median_dbm:-55, strongest_dbm:-42};
  const snapshot = {...empty,ble:{...live.ble,scanners:1},ble_signal_history:[
    {...point,at:empty.at-10,count:1,contributing_scanners:1,strongest_dbm:-55},point,
  ]};
  const {root,dom} = mount(t, () => snapshot, {}, false, 'sources');
  await tick();
  const control = root.getElementById('ble-cursor');
  const output = root.getElementById('ble-readout');
  assert.match(output.textContent,/19\sreports from 17\sscanners/);
  assert.equal(control.getAttribute('aria-valuetext'),output.textContent);
  control.value='0';
  control.dispatchEvent(new dom.window.Event('input'));
  assert.match(output.textContent,/1\sreport from 1\sscanner /);
  root.getElementById('ble-latest').click();
  for (const n of [undefined,0,-1,'2',true,1.5,20,129]) {
    point.count = n === 129 ? 130 : 19;
    point.contributing_scanners = n;
    await timers.advance(1);
    assert.doesNotMatch(output.textContent,/from|scanner/);
    assert.match(output.textContent,/Median -55/);
    assert.equal(control.getAttribute('aria-valuetext'),output.textContent);
  }
  point.contributing_scanners = 128;
  await timers.advance(1);
  assert.match(output.textContent,/130\sreports from 128\sscanners/);
});

test('Bluetooth identifies unmatched reports only for the selected signal interval', async t => {
  const timers = controlTimers(t);
  const point = {at:empty.at,count:5,unmatched_reports:3,median_dbm:-55,strongest_dbm:-40};
  const snapshot = {...empty,ble:live.ble,ble_signal_history:[
    {...point,at:empty.at-10,count:1,unmatched_reports:1,strongest_dbm:-55},point,
  ]};
  const {root,dom} = mount(t, () => snapshot, {}, false, 'sources');
  await tick();
  const control = root.getElementById('ble-cursor');
  const output = root.getElementById('ble-readout');
  assert.match(output.textContent,/5\sreports.*3\swithout a matching scanner/);
  assert.equal(control.getAttribute('aria-valuetext'),output.textContent);
  control.value='0';
  control.dispatchEvent(new dom.window.Event('input'));
  assert.match(output.textContent,/1\sreport.*No matching scanner/);
  assert.equal(control.getAttribute('aria-valuetext'),output.textContent);
  root.getElementById('ble-latest').click();
  for (const extra of [{contributing_scanners:1}, ...[0,6,-1,true,1.2,'1',null,undefined].map(unmatched_reports => ({unmatched_reports}))]) {
    Object.assign(point,{contributing_scanners:undefined},extra);
    await timers.advance(1);
    assert.doesNotMatch(output.textContent,/scanner/);
    assert.match(output.textContent,/Median -55/);
  }
});

test('unmatched Bluetooth readings stand alone without inventing a scanner change', async t => {
  const timers = controlTimers(t);
  const rows = Array.from({length:6}, (_, i) => ({
    at:empty.at-50+i*10,count:2,median_dbm:-70+i,strongest_dbm:-60+i,
  }));
  rows[2].unmatched_reports = 1;
  rows[3].unmatched_reports = 2;
  const {root,dom} = mount(t, () => ({...empty,ble:live.ble,ble_signal_history:rows}), {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const plot = get('ble-signal');
  const path = cls => plot.querySelector('.'+cls).getAttribute('d').match(/[ML]/g).join('');
  for (const cls of ['ble-typical','ble-strongest']) assert.equal(path(cls),'MLMMML');
  assert.equal(plot.querySelectorAll('polygon').length,4);
  assert.ok(get('ble-previous').hidden);
  assert.match(get('ble-history-note').textContent,/Diamonds/);
  const control = get('ble-cursor');
  control.value = '2';
  control.dispatchEvent(new dom.window.Event('input'));
  assert.equal(plot.querySelectorAll('polygon.trend-point').length,2);
  assert.match(control.getAttribute('aria-valuetext'),/without a matching scanner/);
  rows[2].unmatched_reports = 3;
  rows[3].contributing_scanners = 1;
  await timers.advance(1);
  assert.equal(path('ble-typical'),'MLLLLL');
  assert.equal(plot.querySelectorAll('polygon').length,0);
  assert.doesNotMatch(get('ble-history-note').textContent,/Diamonds/);
});

test('Bluetooth keeps adjacent signals separate when scanner coverage changes', async t => {
  const snapshot = { ...empty, ble: live.ble, ble_signal_history: [
    { at: empty.at - 20, count: 2, median_dbm: -70, strongest_dbm: -61 },
    { at: empty.at - 10, count: 2, median_dbm: -65, strongest_dbm: -51, scanner_changed: true },
    { at: empty.at, count: 2, median_dbm: -64, strongest_dbm: -50 },
  ] };
  const { dom, root } = mount(t, () => snapshot, {}, false, 'sources');
  await tick();
  for (const cls of ['ble-typical', 'ble-strongest']) {
    const path = root.querySelector('#ble-signal .' + cls).getAttribute('d');
    assert.deepEqual(path.match(/[ML]/g), ['M', 'M', 'L']);
  }
  assert.equal(root.querySelectorAll('#ble-signal circle[r="3"]').length, 2);
  assert.match(root.getElementById('ble-history-note').textContent, /scanner coverage changes/);
  const control = root.getElementById('ble-cursor');
  control.value = '1';
  control.dispatchEvent(new dom.window.Event('input'));
  const previous = root.getElementById('ble-previous');
  assert.equal(previous.disabled, true);
  root.getElementById('ble-latest').click();
  assert.equal(previous.hidden, false);
  assert.equal(previous.disabled, false);
  previous.click();
  assert.equal(root.activeElement, control);
  assert.equal(control.value, '1');
  const detail = root.getElementById('ble-readout').textContent;
  assert.match(detail, /-65.*-51.*Scanner coverage changed/);
  assert.equal(control.getAttribute('aria-valuetext'), detail);
});

test('Bluetooth jumps to the last usable signal without treating an empty check as a reading', async t => {
  const { advance } = controlTimers(t);
  const point = (offset, level) => ({ at: empty.at + offset, count: 1, median_dbm: level, strongest_dbm: level });
  const history = [point(-30, -70), point(-20, -64), point(-10, 0), { at: empty.at }];
  const snapshot = { ...empty, ble: live.ble, ble_signal_history: history };
  const { root, requests } = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const slider = get('ble-cursor'), jump = get('ble-latest'), output = get('ble-readout');
  const checkScrolls = trackChartFocus(slider);
  await tick();
  assert.match(output.textContent, /^Latest .*No new reading$/);
  assert.equal(jump.textContent, 'Last reading');
  assert.equal(jump.disabled, false);
  jump.focus();
  jump.click();
  assert.equal(root.activeElement, slider);
  assert.equal(slider.value, '1');
  assert.match(output.textContent, /^Selected .*1\u00a0report.*-64\u00a0dBm/);
  assert.equal(output.textContent, slider.getAttribute('aria-valuetext'));
  assert.equal(jump.textContent, 'Show latest');
  assert.equal(requests.length, 1);
  checkScrolls('nearest');
  history.shift();
  history.push({ at: empty.at + 10 });
  await advance(1);
  assert.equal(slider.value, '0');
  checkScrolls('nearest'); // a moving Bluetooth window must not move the reader
  assert.match(output.textContent, /^Selected .*1\u00a0report.*-64\u00a0dBm/);
  jump.click();
  checkScrolls('nearest', 'nearest');
  assert.equal(slider.value, slider.max);
  assert.match(output.textContent, /^Latest .*No new reading$/);
  assert.doesNotMatch(output.textContent, /dBm/);
  assert.equal(get('ble-signal').querySelectorAll('.trend-point').length, 0);
  assert.equal(requests.length, 2);
  jump.focus();
  history.push(point(20, -59));
  await advance(1);
  checkScrolls('nearest', 'nearest', 'center'); // The focused jump just became disabled.
  assert.equal(root.activeElement, slider);
  assert.match(output.textContent, /^Latest .*-59\u00a0dBm/);
  assert.equal(jump.disabled, true);
  history.splice(0, history.length - 1);
  await advance(1);
  assert.ok(slider.disabled);
  assert.equal(root.activeElement, get('ble-title'));
});

test('the Bluetooth address count opens its explanation and keeps focus through updates', async t => {
  const timers = controlTimers(t);
  const snapshot = { ...live };
  const { root, requests } = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  await tick();
  const link = get('ble-count-link');
  assert.equal(link.hidden, false);
  link.focus();
  snapshot.ble = { ...live.ble, count: 1 };
  await timers.advance(1);
  assert.equal(root.activeElement, link);
  assert.equal(link.textContent, '1 address seen in the last minute');
  assert.ok(link.getAttribute('aria-label').startsWith(link.textContent));
  const before = requests.length;
  link.click();
  await tick();
  assert.equal(root.activeElement, get('ble-title'));
  assert.equal(get('ble-count').textContent, '1');
  assert.match(get('ble-status').textContent, /Each address counts once.*device can change its address/);
  assert.equal(requests.length, before);
  get('tab-overview').click();
  link.focus();
  snapshot.ble = { state: 'stale' };
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.ok(link.hidden);
  assert.equal(link.textContent, '');
  assert.equal(link.getAttribute('aria-label'), '');
  link.click();
  assert.equal(get('page-overview').hidden, false);
});

test('Bluetooth setup opens the matching local settings page and retires links on recovery', async t => {
  const { poll } = controlTimers(t);
  const snapshot = { ...empty };
  const { root, setViewer } = mount(t, () => snapshot);
  await tick();
  const get = id => root.getElementById(id);
  const links = id => [...get(id).querySelectorAll('a:not([hidden])')];
  const expectRoute = path => {
    for (const id of ['ble-setup', 'overview-ble-setup']) {
      assert.deepEqual(links(id).map(link => link.getAttribute('href')), path ? [path] : []);
    }
  };
  const show = async state => {
    snapshot.ble = { state };
    poll();
    await tick();
  };
  expectRoute('/config/bluetooth/adapter-info');
  links('overview-ble-setup')[0].focus();
  await show('not_setup');
  assert.equal(root.activeElement, get('go-sources'));
  expectRoute('/config/integrations');
  get('tab-sources').click();
  links('ble-setup')[0].focus();
  await show('disabled');
  assert.equal(root.activeElement, get('ble-title'));
  expectRoute(get('settings-link').getAttribute('href'));
  for (const state of ['waiting', 'stale', 'partial', 'unavailable', 'unknown']) {
    await show(state);
    expectRoute(null);
  }
  await show('no_scanner');
  links('ble-setup')[0].focus();
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  expectRoute(null);
  assert.equal(root.activeElement, get('signal-status'));
  setViewer(adminViewer);
  await tick();
  expectRoute('/config/bluetooth/adapter-info');
  snapshot.ble = live.ble;
  poll();
  await tick();
  expectRoute(null);
});

test('Bluetooth explains missing coverage and clears both history actions on loss of data', async t => {
  const { advance } = controlTimers(t);
  const snapshot = { ...empty, ble: live.ble, ble_signal_history: [
    { at: empty.at - 10, count: 1, median_dbm: -70, strongest_dbm: -70 }, { at: empty.at },
  ] };
  const { root } = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  assert.match(get('ble-status').textContent, /several scanners/);
  get('ble-latest').focus();
  for (const [state, detail] of [
    ['stale', /out of date/], ['disabled', /turn on Nearby Bluetooth/],
    ['no_scanner', /adapters or proxies/], ['partial', /too many reports/],
    ['not_setup', /Set up Bluetooth/], ['unavailable', /unavailable/],
  ]) {
    snapshot.ble = { state };
    await advance(1);
    assert.equal(root.activeElement, get('ble-title'));
    assert.match(get('ble-status').textContent, detail);
    assert.ok(get('ble-history').hidden && get('ble-latest').disabled && get('ble-cursor').disabled);
    assert.equal(get('ble-readout').textContent, '');
  }
});

test('Bluetooth combines identical lines and preserves a selected check as the history changes', async t => {
  const reading = (offset, level, count = 1) => ({
    at: empty.at + offset, count, median_dbm: level, strongest_dbm: level,
  });
  const history = [reading(-30, -73), { at: empty.at - 20 }, reading(-10, -63, 2), reading(0, -57)];
  const { root, dom } = mount(t, () => ({ ...empty, ble: live.ble, ble_signal_history: history }), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  const slider = get('ble-cursor');
  const output = get('ble-readout');
  const chart = get('ble-signal');
  assert.equal(get('ble-line-label').textContent, 'Median and strongest');
  assert.equal(get('ble-peak-key').hidden, true);
  assert.equal(chart.querySelector('.ble-strongest'), null);
  assert.equal(chart.querySelectorAll('.trend-point').length, 1);
  assert.equal(chart.querySelector('.ble-typical').getAttribute('d').match(/M/g).length, 2);
  assert.match(output.textContent, /1\u00a0report -57\u00a0dBm$/);
  slider.value = '2';
  slider.dispatchEvent(new dom.window.Event('input'));
  const selected = output.textContent;
  assert.match(selected, /2\u00a0reports Median and strongest -63\u00a0dBm$/);
  history[3] = { ...reading(0, -57.04, 3), strongest_dbm: -57 };
  await refresh();
  assert.equal(get('ble-line-label').textContent, 'Median');
  assert.equal(get('ble-peak-key').hidden, false);
  assert.ok(chart.querySelector('.ble-strongest'));
  assert.equal(slider.getAttribute('aria-valuetext'), selected);
  get('ble-latest').click();
  assert.match(output.textContent, /Median -57[.,]04\u00a0dBm Strongest -57\u00a0dBm/);
  history[3] = reading(0, -57);
  history[2] = reading(-10, -63);
  await refresh();
  assert.equal(get('ble-line-label').textContent, 'One report per reading');
  assert.equal(get('ble-peak-key').hidden, true);
  assert.equal(chart.querySelector('.ble-strongest'), null);
  assert.equal(chart.querySelectorAll('.trend-point').length, 1);
});

test('Bluetooth single reading is a point, clears on stale, incomplete and offline states', async t => {
  let snapshot = { ...empty, ble: live.ble, ble_signal_history: [{ at: empty.at, count: 1, median_dbm: -66, strongest_dbm: -66 }] };
  const { root, setViewer } = mount(t, () => snapshot);
  await tick();
  root.querySelector('#tab-sources').click();
  const chart = root.querySelector('#ble-signal'), figure = root.querySelector('#ble-history');
  const refresh = async () => { root.querySelector('#refresh').click(); await tick(); };
  const cleared = () => {
    assert.equal(figure.hidden, true);
    assert.equal(chart.childElementCount, 0);
    assert.equal(root.querySelector('#ble-readout').textContent, '');
    assert.equal(root.querySelector('#ble-cursor').hasAttribute('aria-valuetext'), false);
  };
  assert.ok(chart.querySelector('circle'));
  assert.equal(root.querySelector('#ble-cursor').disabled, true);
  assert.match(root.querySelector('#ble-readout').textContent, /1\u00a0report -66\u00a0dBm/);
  for (const state of ['stale', 'unavailable', 'partial', 'no_scanner', 'disabled']) {
    snapshot.ble = { state };
    await refresh();
    cleared();
  }
  snapshot.ble = live.ble;
  await refresh();
  assert.equal(figure.hidden, false);
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  cleared();
  setViewer(adminViewer);
  await tick();
  assert.equal(figure.hidden, false);
  snapshot = null;
  await refresh();
  cleared();
});

test('after a timing reset Bluetooth reports describe the shorter window until it refills', async t => {
  const data = { ...empty, ble: { ...live.ble, state: 'waiting', count: null, window_reset: true } };
  const { root } = mount(t, () => data);
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  assert.match(get('overview-ble').textContent, /Waiting for new reports after reset/);
  assert.equal(get('ble-status').textContent, 'A timing gap reset the one-minute count.');
  for (const id of ['ble-count-label', 'ble-median-label', 'ble-peak-label']) {
    assert.match(get(id).textContent, /since reset/);
  }
  assert.equal(get('ble-count').textContent, '—');
  assert.equal(get('ble-peak').textContent, '—');
  data.ble = { ...live.ble, window_reset: true };
  await refresh();
  assert.match(get('overview-ble').textContent, /4 addresses seen since reset/);
  for (const id of ['ble-count-label', 'ble-median-label', 'ble-peak-label']) {
    assert.match(get(id).textContent, /since reset/);
  }
  assert.equal(get('ble-count').textContent, '4');
  data.ble = live.ble;
  await refresh();
  assert.match(get('overview-ble').textContent, /4 addresses seen in the last minute/);
  assert.doesNotMatch(get('ble-status').textContent, /timing gap|since the reset/);
  for (const id of ['ble-count-label', 'ble-median-label', 'ble-peak-label']) {
    assert.match(get(id).textContent, /last minute/);
  }
});

test('Bluetooth separates the number of addresses from usable signal readings', async t => {
  const snapshot = { ...empty, ble: { ...live.ble, signal_count: 2 } };
  const { root } = mount(t, () => snapshot, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const note = get('ble-signal-coverage');
  assert.equal(note.hidden, false);
  assert.match(note.textContent, /2 of 4 addresses/);
  assert.equal(get('ble-count').textContent, '4');
  assert.equal(get('ble-signal').getAttribute('aria-describedby'), 'ble-history-note');
  snapshot.ble = { ...live.ble, signal_count: 0, median_dbm: null };
  get('refresh').click();
  await tick();
  assert.equal(get('ble-median').parentElement.hidden, true);
  assert.equal(get('ble-count').textContent, '4');
  assert.equal(get('ble-peak').parentElement.hidden, true);
  assert.equal(note.textContent, 'No signal readings for these addresses.');
  assert.equal(get('ble-history-note').hidden, true);
  snapshot.ble = { ...snapshot.ble, count: 1 };
  snapshot.ble_signal_history = [
    { at: empty.at - 70, count: 1, median_dbm: -66, strongest_dbm: -66 },
    { at: empty.at },
  ];
  get('refresh').click();
  await tick();
  assert.equal(note.textContent, 'No signal reading for this address.');
  assert.equal(get('ble-history').hidden, false);
  assert.equal(get('ble-history-note').hidden, false);
  assert.equal(get('ble-peak').parentElement.hidden, true);
  for (const signal_count of [undefined, 4, 5, -1, 1.5, true]) {
    snapshot.ble = { ...live.ble, signal_count };
    get('refresh').click();
    await tick();
    assert.equal(note.hidden, true);
    assert.equal(note.textContent, '');
  }
});

test('a retained Bluetooth count or gap-only window never draws a signal', async t => {
  const data = { ...empty, ble: live.ble, ble_signal_history: [{ at: empty.at }] };
  const { root } = mount(t, () => data);
  await tick();
  root.querySelector('#tab-sources').click();
  assert.equal(root.querySelector('#ble-signal').childElementCount, 0);
  assert.equal(root.querySelector('#ble-history').hidden, true);
  assert.match(root.querySelector('#ble-history-note').textContent, /new signal/i);
  assert.equal(root.querySelector('#ble-count').textContent, '4');
});

test('malformed interval or missing strength never connects two valid Bluetooth readings', async t => {
  const point = offset => ({ at: empty.at + offset, count: 2, median_dbm: -69, strongest_dbm: -40 });
  const data = { ...empty, ble: live.ble, ble_signal_history: [point(-40), { ...point(-30), count: 0 }, point(-20), { ...point(-10), strongest_dbm: null }, point(0)] };
  const { root, dom } = mount(t, () => data);
  await tick();
  root.querySelector('#tab-sources').click();
  const plot = root.querySelector('#ble-signal');
  assert.doesNotMatch(plot.querySelector('.ble-strongest').getAttribute('d'), /L/);
  assert.doesNotMatch(plot.querySelector('.ble-typical').getAttribute('d'), /L/);
  const control = root.querySelector('#ble-cursor');
  control.value = '3';
  control.dispatchEvent(new dom.window.Event('input'));
  assert.match(control.getAttribute('aria-valuetext'), /No new reading/);
  data.ble_signal_history = [point(-10), point(-30), point(0)];
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(plot.childElementCount, 0);
});

test('Bluetooth shows only available statistics and keeps a measured zero distinct from no scanner', async t => {
  const timers = controlTimers(t);
  const data = { ...empty };
  const { root } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const visible = () => [...get('ble-stats').querySelectorAll('dd')].filter(cell => !cell.closest('[hidden]'))
    .map(cell => [cell.id, cell.textContent]);
  await tick();
  assert.equal(get('ble-stats').hidden, true);
  assert.match(get('ble-status').textContent, /No scanners found/);
  data.ble = { state: 'waiting', scanners: 1, count: 0, median_dbm: -40 };
  await timers.advance(1);
  assert.deepEqual(visible(), [['ble-count', '0'], ['ble-scanners', '1']]);
  data.ble = { ...live.ble, strongest_dbm: -42 };
  await timers.advance(1);
  assert.deepEqual(visible(), [['ble-count', '4'], ['ble-scanners', '2'], ['ble-median', '-70 dBm'], ['ble-peak', '-42 dBm']]);
  data.ble.state = 'partial';
  await timers.advance(1);
  assert.deepEqual(visible(), [['ble-scanners', '2']]);
  data.ble.state = 'disabled';
  await timers.advance(1);
  assert.equal(get('ble-stats').hidden, true);
  assert.match(get('ble-status').textContent, /Nearby Bluetooth/);
  assert.doesNotMatch(get('ble-stats').textContent, /dBm/);
});

test('a stale Bluetooth source cannot show cached strengths, counts or an old chart as current', async t => {
  const data = { ...empty, ble: { ...live.ble, state: 'stale', strongest_dbm: -28 }, ble_signal_history: [{ at: empty.at, count: 1, median_dbm: -56, strongest_dbm: -56 }] };
  const { root } = mount(t, () => data);
  await tick();
  root.querySelector('#tab-sources').click();
  for (const id of ['ble-median', 'ble-peak', 'ble-count', 'ble-scanners']) {
    assert.equal(root.querySelector(`#${id}`).textContent, '—');
  }
  assert.equal(root.querySelector('#ble-history').hidden, true);
  assert.equal(root.querySelector('#ble-history-note').textContent, '');
});

test('both cursors return to the newest check after eviction and follow later updates', async t => {
  const snapshot = { ...empty, ble: live.ble };
  const load = start => {
    const times = [start, start + 1, start + 2].map(n => empty.at + n * 10);
    snapshot.at = times.at(-1);
    snapshot.trends = times.map((at, i) => ({ at, wifi: start + i, ble: 4 }));
    snapshot.ble_signal_history = times.map((at, i) => ({ at, count: 2, median_dbm: -70 + start + i, strongest_dbm: -40 }));
  };
  load(0);
  const { dom, root } = mount(t, () => snapshot);
  await tick();
  const select = i => {
    for (const [tab, name] of [['overview', 'trend'], ['sources', 'ble']]) {
      root.querySelector(`#tab-${tab}`).click();
      const control = root.querySelector(`#${name}-cursor`);
      control.value = String(i);
      control.dispatchEvent(new dom.window.Event('input'));
    }
  };
  const advance = async start => {
    load(start);
    root.querySelector('#refresh').click();
    await tick();
    for (const name of ['trend', 'ble']) assert.equal(root.querySelector(`#${name}-cursor`).value, '2');
    assert.equal(root.querySelector('#trend-wifi-value').textContent, String(start + 2));
    assert.match(root.querySelector('#trend-readout').textContent, /Latest/);
    assert.equal(root.querySelector('#trend-latest').disabled, true);
    assert.ok(root.querySelector('#ble-readout').textContent.includes(`Median ${-70 + start + 2}\u00a0dBm`));
  };
  select(0);
  await advance(1);
  await advance(2);
  select(1);
  select(2);
  await advance(3);
});

test('chart clicks snap to check times across gaps, preserve selection on refresh and resume live', async t => {
  const timers = controlTimers(t);
  const trends = [
    { at: empty.at - 100, wifi: 5, ble: 2 },
    { at: empty.at - 90, wifi: null, ble: 0 },
    { at: empty.at - 10, wifi: 7, ble: 4 },
    { at: empty.at, wifi: 8, ble: 1 },
  ];
  const { root, requests } = mount(t, () => ({ ...empty, trends: [...trends] }));
  await tick();
  const get = id => root.getElementById(id);
  const chart = get('trend'), slider = get('trend-cursor');
  // Simulate an offset chart at half scale in the DOM fixture.
  const checkScrolls = trackChartFocus(slider);
  chart.getScreenCTM = () => ({ inverse: () => ({ scale: 2, left: 30, top: 50 }) });
  chart.createSVGPoint = () => ({
    matrixTransform({ scale, left, top }) {
      return { x: (this.x - left) * scale, y: (this.y - top) * scale };
    },
  });
  const click = (clientX, clientY = 80, button = 0) => chart.dispatchEvent(
    new dom.window.MouseEvent('click', { clientX, clientY, button }));
  click(40);
  click(60, 53);
  click(60, 80, 2);
  assert.equal(slider.value, '3');
  click(60);
  assert.equal(slider.value, '0');
  click(90);
  assert.equal(slider.value, '1');
  assert.equal(root.activeElement, slider);
  assert.match(slider.getAttribute('aria-valuetext'), /Wi-Fi: no reading.*Bluetooth addresses: 0/);
  assert.equal(requests.length, 1);
  trends.shift();
  trends.push({ at: empty.at + 10, wifi: 3, ble: 4 });
  await timers.advance(1);
  assert.equal(slider.value, '0');
  assert.equal(get('trend-wifi-value').textContent, 'no reading');
  checkScrolls('nearest', 'nearest'); // only actual time picks reveal the slider
  click(402);
  assert.equal(slider.value, slider.max);
  assert.ok(get('trend-latest').disabled);
  trends.splice(0, 3);
  await timers.advance(1);
  assert.ok(slider.disabled);
  assert.equal(get('trend-note').textContent, '1 check.');
  assert.doesNotMatch(get('trend-note').textContent, /Select a time/);
  assert.equal(chart.querySelector('rect[cursor]'), null);
  click(90);
  assert.equal(slider.value, '0');
});

test('activity line choices rescale uneven counts and keep the selected check, gaps and changes', async t => {
  const { advance } = controlTimers(t);
  const trends = [
    { at: empty.at - 40, wifi: 401, ble: 2 },
    { at: empty.at - 29, wifi: 317, ble: 0, wifi_changed: true },
    { at: empty.at - 21, wifi: null, ble: 3 },
    { at: empty.at - 10, wifi: 308, ble: null },
    { at: empty.at, wifi: 304, ble: null },
  ];
  const { root, requests } = mount(t, () => ({ ...empty, trends: [...trends] }));
  await tick();
  const get = id => root.getElementById(id);
  const chart = get('trend'), slider = get('trend-cursor'), lines = get('trend-lines');
  const select = name => lines.querySelector('[value="' + name + '"]').click();
  const ticks = () => [...chart.querySelectorAll('text')].slice(0, 5).map(node => node.textContent);
  const speech = () => slider.getAttribute('aria-valuetext');
  assert.ok(!lines.hidden);
  assert.equal(lines.querySelector(':checked').value, 'both');
  assert.deepEqual(ticks(), ['0','101','202','303','404']);
  const note = () => get('trend-note').textContent.replaceAll('\u00a0', ' ');
  assert.match(note(), /^5 checks over 40 s\. No Wi-Fi count for 1 check\. No Bluetooth count for 2 checks\./);
  const original = chart.querySelector('.trend-wifi').getAttribute('d');
  get('trend-previous').click();
  assert.equal(slider.value, '1');
  assert.match(speech(), /Wi-Fi: 317 \(new series\).*Bluetooth addresses: 0/);
  const instant = get('trend-readout').textContent.split(' · New')[0];
  const at = chart.querySelector('.activity-cursor').getAttribute('x1');
  select('ble');
  assert.deepEqual(ticks(), ['0','1','2','3','4']);
  assert.equal(get('trend-readout').textContent, instant);
  assert.equal(chart.querySelector('.activity-cursor').getAttribute('x1'), at);
  assert.equal(chart.querySelector('.trend-wifi'), null);
  assert.equal(chart.querySelectorAll('.trend-point.ble').length, 1);
  assert.equal(get('trend-ble-value').textContent, '0');
  assert.equal(get('trend-wifi-value').textContent, '');
  assert.ok(get('trend-wifi-value').parentElement.hidden);
  assert.doesNotMatch(speech() + get('trend-note').textContent + chart.getAttribute('aria-label'), /Wi-Fi/);
  assert.equal(note(), '5 checks over 40 s. No Bluetooth count for 2 checks. Select a time for details.');
  assert.match(speech(), /Bluetooth addresses: 0/);
  assert.ok(get('trend-previous').hidden);
  get('trend-latest').click();
  assert.equal(slider.value, '4');
  assert.match(speech(), /Latest.*Bluetooth addresses: no reading/);
  assert.equal(chart.querySelectorAll('.trend-point').length, 0);
  assert.equal(get('trend-latest').textContent, 'Last reading');
  get('trend-latest').click();
  assert.equal(slider.value, '2');
  assert.match(speech(), /Selected.*Bluetooth addresses: 3/);
  select('wifi');
  assert.equal(chart.querySelector('.trend-wifi').getAttribute('d'), original);
  assert.match(note(), /No Wi-Fi count for 1 check/);
  assert.doesNotMatch(note(), /Bluetooth/);
  assert.equal(chart.querySelector('.trend-ble'), null);
  assert.match(speech(), /Wi-Fi: no reading/);
  assert.doesNotMatch(speech(), /Bluetooth/);
  assert.ok(!get('trend-previous').disabled);
  assert.equal(requests.length, 1);
  trends.shift();
  trends.push({ at: empty.at + 10, wifi: 305, ble: 18 });
  await advance(1);
  assert.equal(lines.querySelector(':checked').value, 'wifi');
  assert.equal(slider.value, '1');
  assert.match(speech(), /Selected.*Wi-Fi: no reading/);
  assert.equal(ticks().at(-1), '320');
  select('both');
  assert.match(speech(), /Wi-Fi: no reading.*Bluetooth addresses: 3/);
  assert.equal(chart.querySelectorAll('path.current').length, 2);
  assert.equal(requests.length, 2);
});

test('activity separates Wi-Fi and Bluetooth notes and explains zero signal readings', async t => {
  const trends = [1, 2, 7].map((ble, i) => ({
    at: empty.at - 10 * (2 - i), wifi: 9, wifi_omitted: i + 1, ble, ble_signals: i === 1 ? 1 : 0,
  }));
  const { root } = mount(t, () => ({ ...empty, trends }));
  await tick();
  const get = id => root.getElementById(id);
  const slider = get('trend-cursor'), container = get('trend-coverage');
  for (const [i, expected] of [
    [2, 'No signal readings for 7 Bluetooth addresses.'],
    [1, '1 of 2 Bluetooth addresses had a signal reading.'],
    [0, 'No signal reading for this Bluetooth address.'],
  ]) {
    slider.value = String(i);
    slider.dispatchEvent(new dom.window.Event('input'));
    assert.equal(container.querySelectorAll('p').length, 2);
    const wifi = get('trend-wifi-note').textContent, ble = get('trend-ble-note').textContent;
    assert.equal(wifi, (i + 1) + ' Wi-Fi ' + (i ? 'interfaces' : 'interface') + ' left out.');
    assert.equal(ble, expected + ' Choose Bluetooth to compare.');
    assert.ok(slider.getAttribute('aria-valuetext').endsWith(wifi + ' ' + ble));
  }
});

test('activity keeps Wi-Fi omissions with the selected check through refresh and line changes', async t => {
  const { advance } = controlTimers(t);
  const trends = [
    { at: empty.at - 30, wifi: 12, ble: 2 },
    { at: empty.at - 20, wifi: 12, wifi_omitted: 1, wifi_changed: true, ble: 3, ble_signals: 1 },
    { at: empty.at - 10, wifi: null, wifi_omitted: 4, ble: 2 },
    { at: empty.at, wifi: 12, wifi_omitted: 2, ble: 2 },
  ];
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, trends: [...trends] }));
  await tick();
  const get = id => root.getElementById(id);
  const slider = get('trend-cursor'), note = get('trend-coverage');
  const select = name => get('trend-lines').querySelector('[value="' + name + '"]').click();
  const speech = () => slider.getAttribute('aria-valuetext');
  assert.equal(note.textContent, '2 Wi-Fi interfaces left out.');
  assert.ok(!note.hidden && speech().includes(note.textContent));
  get('trend-previous').click();
  assert.equal(slider.value, '1');
  assert.match(speech(), /Wi-Fi: 12 \(new series\).*1 Wi-Fi interface left out\. 1 of 3 Bluetooth addresses/);
  select('ble');
  assert.ok(note.hidden && !note.textContent);
  assert.doesNotMatch(speech(), /Wi-Fi|interface/);
  select('wifi');
  assert.equal(note.textContent, '1 Wi-Fi interface left out.');
  assert.doesNotMatch(speech(), /Bluetooth/);
  assert.equal(requests.length, 1);
  trends.shift();
  trends.push({ at: empty.at + 10, wifi: 14, ble: null });
  await advance(1);
  assert.equal(slider.value, '0');
  assert.match(speech(), /1 Wi-Fi interface left out\./);
  slider.value = '1';
  slider.dispatchEvent(new dom.window.Event('input'));
  assert.match(speech(), /no reading/);
  assert.ok(note.hidden && !note.textContent);
  get('trend-latest').click();
  assert.match(speech(), /Latest.*Wi-Fi: 14/);
  assert.doesNotMatch(speech(), /interface/);
  trends[3] = { ...trends[3], wifi_omitted: 3 };
  await advance(1);
  assert.match(speech(), /3 Wi-Fi interfaces left out/);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(note.textContent, '');
  assert.equal(speech(), null);
});

test('activity ignores invalid and missing Wi-Fi omission counts without inferring full coverage', async t => {
  const max = 9 * (0x7fffffff - 4);
  const invalid = [undefined, null, false, '1', 1.5, 0, -1, max + 1];
  const trends = [...invalid, max].map((wifi_omitted, i) => ({
    at: empty.at - 10 * (invalid.length - i), wifi: 5, wifi_omitted, ble: null,
  }));
  const { root } = mount(t, () => ({ ...empty, trends }));
  await tick();
  const slider = root.getElementById('trend-cursor'), note = root.getElementById('trend-coverage');
  assert.equal(note.textContent.replace(/\D/g, ''), String(max));
  for (const i of invalid.keys()) {
    slider.value = String(i);
    slider.dispatchEvent(new dom.window.Event('input'));
    assert.ok(note.hidden && !note.textContent);
    assert.doesNotMatch(slider.getAttribute('aria-valuetext'), /interface/);
  }
});

test('activity compares signal coverage in the same Bluetooth window, including zero and reset', async t => {
  const { advance } = controlTimers(t);
  const trends = [
    { at: empty.at - 40, wifi: 201, ble: null, ble_reset: true },
    { at: empty.at - 30, wifi: 201, ble: 2, ble_signals: 0, ble_reset: true },
    { at: empty.at - 20, wifi: 105, ble: 3, ble_signals: 3 },
    { at: empty.at - 10, wifi: 105, ble: 0, ble_signals: 0 },
    { at: empty.at, wifi: 104, ble: 3, ble_signals: 1 },
  ];
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, trends: [...trends] }));
  await tick();
  const get = id => root.getElementById(id);
  const chart = get('trend'), slider = get('trend-cursor'), context = get('trend-coverage');
  const select = name => get('trend-lines').querySelector('[value="' + name + '"]').click();
  const speech = () => slider.getAttribute('aria-valuetext');
  const pick = i => {
    slider.value = String(i);
    slider.dispatchEvent(new dom.window.Event('input'));
  };
  assert.match(context.textContent, /1 of 3 Bluetooth addresses.*Choose Bluetooth/);
  assert.match(get('trend-note').textContent, /5 checks over 40\s+s.*Select a time/);
  assert.ok(speech().includes(context.textContent));
  assert.equal(chart.querySelectorAll('path.current').length, 2);
  assert.equal(chart.querySelector('.trend-strength'), null);
  select('ble');
  assert.ok(context.hidden && !context.textContent);
  assert.equal(chart.querySelectorAll('path.current').length, 2);
  assert.equal(chart.querySelector('.trend-wifi'), null);
  assert.ok(chart.querySelector('.trend-strength'));
  assert.match(speech(), /Bluetooth addresses: 3.*With signal strength: 1/);
  assert.match(get('trend-note').textContent, /No Bluetooth count for 1 check.*Each count covers up to a minute.*Select a time/);
  assert.equal(chart.querySelectorAll('text')[4].textContent, '4');
  pick(0);
  assert.match(speech(), /no reading.*no reading.*resumed/);
  assert.equal(chart.querySelectorAll('.trend-point').length, 0);
  pick(1);
  assert.match(speech(), /addresses: 2.*With signal strength: 0.*resumed/);
  assert.match(context.textContent, /resumed/);
  assert.equal(chart.querySelectorAll('.trend-point').length, 2);
  assert.equal(get('trend-strength-value').textContent, '0');
  select('wifi');
  assert.ok(context.hidden && !context.textContent);
  assert.doesNotMatch(speech(), /Bluetooth|signal|resumed/);
  assert.doesNotMatch(get('trend-note').textContent, /covers up to a minute/);
  assert.equal(get('trend-strength-value').textContent, '');
  select('ble');
  pick(2);
  assert.match(speech(), /addresses: 3.*With signal strength: 3/);
  pick(3);
  assert.match(speech(), /addresses: 0.*With signal strength: 0/);
  assert.equal(requests.length, 1);
  trends.shift();
  trends.push({ at: empty.at + 10, wifi: 99, ble: null });
  await advance(1);
  assert.equal(slider.value, '2');
  assert.match(speech(), /addresses: 0.*With signal strength: 0/);
  get('trend-latest').click();
  assert.equal(get('trend-latest').textContent, 'Last reading');
  get('trend-latest').click();
  assert.match(speech(), /addresses: 3.*With signal strength: 1/);
  select('both');
  assert.ok(!context.hidden);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(context.textContent, '');
  assert.equal(get('trend-strength-value').textContent, '');
  assert.equal(slider.getAttribute('aria-valuetext'), null);
});

test('Bluetooth-only activity compares automatically and leaves invalid or older coverage blank', async t => {
  const { advance } = controlTimers(t);
  const invalid = [undefined, null, false, '0', 0.5, -1, 2000];
  const trends = invalid.map((ble_signals, i) => ({
    at: empty.at - 90 + 10 * i, wifi: null, ble: 3, ble_signals,
  }));
  trends.push({ at: empty.at - 20, wifi: null, ble: 3, ble_signals: 1 },
    { at: empty.at - 10, wifi: null, ble: 2, ble_signals: 1 },
    { at: empty.at, wifi: null, ble: null, ble_signals: 1 });
  const { root } = mount(t, () => ({ ...empty, trends: [...trends] }));
  await tick();
  const get = id => root.getElementById(id);
  const chart = get('trend'), slider = get('trend-cursor');
  assert.ok(get('trend-lines').hidden);
  assert.equal(chart.querySelector('.trend-wifi'), null);
  assert.match(get('trend-note').textContent, /10 checks over 1\s+min 30\s+s.*No Bluetooth count for 1 check.*No signal count for 7 checks/);
  assert.equal(chart.querySelectorAll('text')[4].textContent, '4');
  assert.equal(chart.querySelectorAll('.trend-point').length, 0);
  assert.equal(get('trend-latest').textContent, 'Last reading');
  for (const i of invalid.keys()) {
    slider.value = String(i);
    slider.dispatchEvent(new dom.window.Event('input'));
    assert.equal(get('trend-strength-value').textContent, 'no reading');
    assert.equal(chart.querySelectorAll('.trend-point').length, 1);
    assert.match(slider.getAttribute('aria-valuetext'), /addresses: 3.*With signal strength: no reading/);
  }
  assert.equal(trends[invalid.length - 1].ble_signals, 2000);
  trends.splice(-3, 3, { at: empty.at, wifi: 7, ble: 2, ble_signals: 2 });
  await advance(1);
  get('trend-lines').querySelector('[value="ble"]').click();
  assert.equal(chart.querySelectorAll('path.current').length, 1);
  assert.ok(get('trend-coverage').hidden);
  get('trend-latest').click();
  assert.match(get('trend-coverage').textContent, /Every address/);
  assert.equal(chart.querySelector('.trend-strength'), null);
});

test('activity last reading uses the visible lines and never fills in the latest gap', async t => {
  const { root } = mount(t, () => ({ ...empty, trends: [
    { at:empty.at - 33, wifi:1, ble:0 }, { at:empty.at - 27, wifi:0, ble:null },
    { at:empty.at - 5, wifi:null, ble:null }, { at:empty.at, wifi:null, ble:null },
  ] }));
  await tick();
  const get = id => root.getElementById(id);
  const jump = get('trend-latest'), slider = get('trend-cursor');
  for (const [choice, index] of [['both','1'],['ble','0'],['wifi','1']]) {
    get('trend-lines').querySelector('[value="' + choice + '"]').click();
    assert.equal(jump.textContent, 'Last reading');
    assert.equal(get('trend').querySelectorAll('.trend-point').length, 0);
    jump.click();
    assert.equal(root.activeElement, slider);
    assert.equal(slider.value, index);
    assert.match(slider.getAttribute('aria-valuetext'), /: 0/);
    assert.equal(jump.textContent, 'Show latest');
    jump.click();
    assert.equal(slider.value, '3');
    assert.equal(get('trend').querySelectorAll('.trend-point').length, 0);
  }
});

test('activity choices release focus and reset when a line disappears or access changes', async t => {
  const { advance } = controlTimers(t);
  const available = [{ at:empty.at - 10, wifi:0, ble:null }, { at:empty.at, wifi:null, ble:1 }];
  let trends = available;
  const { root, setViewer } = mount(t, () => ({ ...empty, trends }));
  await tick();
  const get = id => root.getElementById(id);
  const lines = get('trend-lines'), wifi = lines.querySelector('[value="wifi"]');
  wifi.focus();
  wifi.click();
  assert.equal(get('trend-latest').textContent, 'Last reading');
  assert.equal(get('trend').querySelectorAll('circle[r="3"]').length, 1);
  trends = available.map(row => ({ ...row, wifi:null }));
  await advance(1);
  assert.equal(root.activeElement, get('trend-cursor'));
  assert.ok(lines.hidden);
  assert.equal(lines.querySelector(':checked').value, 'both');
  assert.equal(get('trend-ble-value').textContent, '1');
  trends = [{ at:empty.at, wifi:1, ble:2 }];
  await advance(1);
  assert.ok(lines.hidden && get('trend-cursor').disabled);
  trends = available;
  await advance(1);
  assert.ok(!lines.hidden);
  wifi.click();
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(lines.hidden);
  assert.equal(lines.querySelector(':checked').value, 'both');
  assert.equal(get('trend').childElementCount, 0);
  assert.equal(get('trend-cursor').getAttribute('aria-valuetext'), null);
  setViewer(adminViewer);
  await tick();
  assert.ok(!lines.hidden);
  assert.equal(get('trend').querySelectorAll('path.current').length, 2);
});

test('a change of Wi-Fi interfaces keeps both readings and the Bluetooth line', async t => {
  const { dom, root } = mount(t, () => ({ ...empty, trends: [
    { at: empty.at - 30, wifi: 4, ble: 8 }, { at: empty.at - 20, wifi: 3, ble: 0, wifi_changed: true },
    { at: empty.at - 10, wifi: 7, ble: 3, wifi_changed: true }, { at: empty.at, wifi: 9, ble: 4 },
  ] }));
  await tick();
  const commands = key => root.querySelector('#trend .trend-' + key).getAttribute('d').match(/[ML]/g);
  assert.deepEqual(commands('wifi'), ['M', 'M', 'M', 'L']);
  assert.deepEqual(commands('ble'), ['M', 'L', 'L', 'L']);
  assert.equal(root.querySelectorAll('#trend circle[r="3"]').length, 2);
  assert.match(root.getElementById('trend-note').textContent, /a source changes or resumes reporting/);
  assert.doesNotMatch(root.getElementById('trend-note').textContent, /No Wi-Fi count|No Bluetooth count/);
  const control = root.getElementById('trend-cursor');
  control.value = '1';
  control.dispatchEvent(new dom.window.Event('input'));
  assert.match(control.getAttribute('aria-valuetext'), /Wi-Fi: 3 \(new series\).*Bluetooth addresses: 0/);
  const previous = root.getElementById('trend-previous');
  root.getElementById('trend-latest').click();
  for (const index of ['2', '1']) {
    assert.equal(previous.hidden || previous.disabled, false);
    previous.click();
    assert.equal(root.activeElement, control);
    assert.equal(control.value, index);
    assert.match(root.getElementById('trend-readout').textContent, /New Wi-Fi series/);
  }
  assert.equal(previous.disabled, true);
});

test('Bluetooth change navigation releases focus when the earlier comparison rolls out', async t => {
  const { advance } = controlTimers(t);
  const history = [-81, -62, -64].map((level, i) => ({
    at: empty.at + (i - 2) * 10, count: 1, median_dbm: level, strongest_dbm: level,
    scanner_changed: i === 1,
  }));
  const data = { ...empty, ble: live.ble, ble_signal_history: history };
  const { root } = mount(t, () => data, {}, false, 'sources');
  await tick();
  const previous = root.getElementById('ble-previous');
  previous.focus();
  assert.equal(root.activeElement, previous);
  history.shift();
  await advance(1);
  assert.equal(root.activeElement, root.getElementById('ble-cursor'));
  assert.ok(previous.hidden && previous.disabled);
  history.push({ at: empty.at + 10 }, { ...history[0], at: empty.at + 20 }, { at: empty.at + 30 });
  await advance(1);
  assert.ok(previous.hidden && previous.disabled);
  assert.equal(root.getElementById('ble-latest').textContent, 'Last reading');
});

test('activity cursor reads real samples and leaves gaps in each series', async t => {
  const { dom, root } = mount(t, () => ({ ...empty, trends: [
    { at: empty.at - 30, wifi: 4, ble: 8 }, { at: empty.at - 20, wifi: null, ble: 0 },
    { at: empty.at - 10, wifi: 7, ble: 3 }, { at: empty.at, wifi: 8, ble: 4 },
  ] }));
  await tick();
  const control = root.querySelector('#trend-cursor');
  assert.equal(control.value, '3');
  assert.equal(root.querySelector('#trend .trend-wifi').getAttribute('d').match(/M/g).length, 2);
  control.value = '1';
  control.dispatchEvent(new dom.window.Event('input'));
  const get = id => root.getElementById(id);
  assert.equal(get('trend-wifi-value').textContent, 'no reading');
  assert.equal(get('trend-wifi-value').hasAttribute('data-missing'), true);
  assert.equal(get('trend-ble-value').textContent, '0');
  assert.match(get('trend-readout').textContent, /^Selected/);
  assert.match(control.getAttribute('aria-valuetext'), /Wi-Fi: no reading.*Bluetooth addresses: 0/);
  assert.equal(root.querySelectorAll('#trend circle.trend-point').length, 1);
  const latest = get('trend-latest');
  latest.focus();
  latest.click();
  assert.equal(control.value, '3');
  assert.equal(root.activeElement, control);
  assert.equal(latest.disabled, true);
  assert.match(get('trend-readout').textContent, /^Latest/);
  assert.equal(get('trend-wifi-value').textContent, '8');
  assert.equal(get('trend-ble-value').textContent, '4');
  assert.equal(get('trend-wifi-value').hasAttribute('data-missing'), false);
  assert.equal(root.querySelectorAll('#trend circle.trend-point').length, 2);
});

test('disconnect pauses polling and reconnect resumes the selected tab without a click', async t => {
  const { polls } = controlTimers(t);
  const { root, setViewer, requests } = mount(t, () => live, {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  await tick();
  get('bin').focus();
  setViewer(adminViewer, false);
  assert.equal(polls.size, 0);
  assert.equal(root.activeElement, get('signal-status'));
  assert.equal(get('signal-status').textContent, 'Disconnected from Home Assistant');
  assert.match(get('signal-detail').textContent, /automatically/);
  assert.equal(get('workspace-body').hidden, true);
  assert.equal(get('refresh').hidden, true);
  assert.equal(get('as-of').textContent, '');
  assert.equal(get('trace').childElementCount, 0);
  const before = requests.length;
  get('refresh').click();
  setViewer(adminViewer, false);
  await tick();
  assert.equal(requests.length, before);
  setViewer(adminViewer);
  assert.equal(root.activeElement, get('tab-spectrum'));
  assert.equal(get('signal-status').textContent, 'Updating readings…');
  await tick();
  assert.equal(requests.length, before + 1);
  assert.equal(requests.at(-1).view, 'power');
  assert.equal(polls.size, 1);
  assert.equal(get('rf-body').closest('[hidden]'), null);
  assert.match(get('signal-status').textContent, /Sustained/);
});

test('first mount offline and role changes never offer a refresh that cannot run', async t => {
  const { node, root, requests, setViewer } = mount(t, () => live, {}, true);
  node.hass = undefined;
  setViewer(adminViewer, false);
  assert.match(root.getElementById('signal-status').textContent, /Disconnected/);
  setViewer({ ...adminViewer, is_admin: false }, false);
  assert.equal(root.getElementById('signal-status').textContent, 'Administrator access required');
  setViewer(adminViewer, false);
  assert.match(root.getElementById('signal-status').textContent, /Disconnected/);
  assert.equal(root.getElementById('refresh').hidden, true);
  assert.equal(requests.length, 0);
});

test('connection loss clears the observation chart and roster, not just the RF status', async t => {
  let failed = false;
  const { root } = mount(t, () => { if (failed) throw new Error('fixture offline'); return live; });
  await tick();
  assert.match(root.querySelector('#overview-ble').textContent, /4 addresses/);
  failed = true;
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(root.querySelector('#trend').childElementCount, 0);
  for (const id of ['trend-wifi-value', 'trend-ble-value', 'trend-readout']) {
    assert.equal(root.getElementById(id).textContent, '');
  }
  assert.equal(root.getElementById('trend-latest').disabled, true);
  assert.equal(root.querySelector('#trace').childElementCount, 0);
  assert.equal(root.querySelector('#waterfall').childElementCount, 0);
  assert.match(root.querySelector('#overview-ble').textContent, /Unavailable/);
  assert.match(root.querySelector('#trend-empty').textContent, /Waiting for readings/);
  assert.match(root.querySelector('#signal-detail').textContent, /try again automatically/);
  assert.doesNotMatch(root.querySelector('main').textContent, /reconnect/i);
});

test('renders independent power, waterfall, channel and BLE statistics safely', async t => {
  const { dom, root } = mount(t, () => live, {}, false, 'spectrum');
  await tick();
  assert.match(root.querySelector('#signal-status').textContent, /Sustained power rise/);
  assert.equal(root.querySelector('#rf-body').hidden, false);
  assert.ok(root.querySelector('#trace path.current'));
  assert.ok(root.querySelector('#waterfall path.heat'));
  assert.match(root.querySelector('#wifi-rows').textContent, /2\.4 GHz/);
  assert.match(root.querySelector('#wifi-survey').textContent, /Busy time[\s\S]*23[.,]2%/);
  assert.match(root.querySelector('#ble-count').textContent, /4/);
  assert.equal(root.querySelectorAll('img').length, 0);
  const cursor = root.querySelector('#bin');
  cursor.value = '1';
  cursor.dispatchEvent(new dom.window.Event('input'));
  assert.match(cursor.getAttribute('aria-valuetext'), /-42(?:[.,]0)? dBFS/);
});

test('overview distinguishes unknown mesh evidence from an empty mesh cache', async t => {
  let paths = pathView();
  const { root, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const status = root.querySelector('#overview-mesh');
  assert.match(status.textContent, /No readings reported/);
  paths = { version: 99, rows: [] };
  root.querySelector('#refresh').click();
  await tick();
  assert.match(status.textContent, /Unavailable/);
  setViewer({ id: 'fixture-limited', is_admin: false });
  await tick();
  assert.match(status.textContent, /Administrator access required/);
});

test('stale Wi-Fi source does not resurrect nested fresh channel observations', async t => {
  const source = { ...live.wifi_sources[0], state: 'stale' };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  root.querySelector('#go-sources').click();
  assert.equal(root.querySelector('#wifi-channel-viz').hidden, true);
  assert.equal(root.querySelector('#wifi-busy-viz').hidden, true);
  assert.match(root.querySelector('#wifi-empty').textContent, /out of date/i);
});

test('a missing access-point cache does not discredit a current Wi-Fi survey', async t => {
  const local = live.wifi_sources[0];
  const source = { ...local, state: 'waiting', count: null, interfaces: [{ ...local.interfaces[0], state: 'waiting', channels: [] }] };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  root.querySelector('#go-sources').click();
  assert.equal(root.querySelector('#wifi-busy-viz').hidden, false);
  assert.equal(root.querySelector('#wifi-busy-meter').value, 23.2);
  assert.equal(root.querySelector('#wifi-channel-viz').hidden, true);
  const survey = root.querySelector('#overview-wifi-plot');
  assert.equal(survey.querySelector('h3').textContent, 'Adapter busy time');
  assert.match(survey.querySelector('li').textContent, /2,?412 MHz/);
  assert.equal(survey.querySelector('meter').max, 100);
  assert.equal(survey.querySelector('meter').value, 23.2);
  assert.match(root.querySelector('#wifi-empty').textContent, /No recent signal readings for nearby access points.*without starting a scan/i);
});

test('survey and overview keep a kilohertz offset below the normal display precision', async t => {
  const snapshot = structuredClone(live);
  const iface = snapshot.wifi_sources[0].interfaces[0];
  iface.channels = [];
  iface.survey[0].frequency_mhz = 915.005;
  const { root } = mount(t, () => snapshot);
  await tick();
  for (const id of ['wifi-frequency', 'wifi-survey', 'overview-wifi-bars']) {
    assert.match(root.getElementById(id).textContent, /915[.,]005 MHz/);
  }
});

test('relative Wi-Fi signal stays on its own scale and expires with the adapter', async t => {
  const snapshot = structuredClone(live);
  const source = snapshot.wifi_sources[0];
  const channel = source.interfaces[0].channels[0];
  Object.assign(channel, { median_dbm: null, strongest_dbm: null, relative_signal: {count: 2, median: 0, strongest: 0} });
  const { root } = mount(t, () => snapshot);
  await tick();
  assert.equal(root.querySelector('#measure-channel button').textContent, '0/100');
  root.querySelector('#measure-channel button').click();
  const table = root.querySelector('#wifi-rows');
  assert.equal(root.querySelector('#wifi-scale').hidden, false);
  assert.match(table.textContent, /0\/100/);
  assert.equal(table.querySelector('th').scope, 'row');
  assert.equal(table.querySelector('.muted'), null);
  assert.doesNotMatch(root.querySelector('#wifi-scale').textContent, /parentheses/);
  assert.doesNotMatch(table.textContent, /dBm/);
  channel.relative_signal = {count: 1, median: 62, strongest: 62};
  Object.assign(channel, {median_dbm: -57, strongest_dbm: -57});
  root.querySelector('#refresh').click();
  await tick();
  assert.match(table.textContent, /-57 dBm.*62\/100/s);
  const rows = [...table.rows];
  assert.deepEqual(rows.map(row => row.querySelector('th .muted').textContent), ['Signal in dBm', 'Adapter score']);
  assert.deepEqual(rows.map(row => [...row.cells].slice(1).map(cell => cell.textContent)), [
    ['1 of 2', '-57 dBm', '-57 dBm'], ['1 of 2', '62/100', '62/100'],
  ]);
  const details = root.querySelector('#wifi-channel-bars details');
  details.open = true;
  const scales = () => [...details.querySelectorAll('dl')].map(list => [
    list.getAttribute('aria-label'), ...Array.from(list.querySelectorAll('dd'), value => value.textContent),
  ]);
  assert.deepEqual(scales(), [['1 reading in dBm', '-57 dBm', '-57 dBm'], ['1 adapter score', '62/100', '62/100']]);
  channel.median_dbm = -57.25;
  delete channel.relative_signal;
  root.querySelector('#refresh').click();
  await tick();
  assert.match(table.textContent, /-57[.,]25 dBm/);
  assert.doesNotMatch(table.textContent, /score|\/100/);
  assert.equal(table.rows.length, 1);
  assert.ok(details.open);
  assert.equal(scales().length, 1);
  assert.equal(scales()[0][0], '2 readings in dBm');
  assert.doesNotMatch(details.textContent, /score|\/100/);
  assert.equal(root.querySelector('#wifi-scale').hidden, true);
  source.state = 'stale';
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(table.textContent, '');
  assert.equal(root.querySelector('#wifi-scale').hidden, true);
  assert.equal(root.querySelector('#measure-signal').textContent, 'No report');
});

test('coverage opens a current receiver even if a stale receiver was listed first', async t => {
  const { root, requests } = mount(t, () => ({ ...live, power_sources: [...live.power_sources].reverse() }));
  await tick();
  root.querySelector('#measure-power button').click();
  await tick();
  assert.equal(requests.at(-1).source, 'sdr');
  assert.equal(root.activeElement.id, 'tab-spectrum');
});

test('a Wi-Fi source count opens only the interface that accounts for all results', async t => {
  const timers = controlTimers(t);
  const [adapter] = live.wifi_sources[0].interfaces;
  const other = { ...adapter, name: 'wifi1', channels: [], state: 'unavailable' };
  const host = { ...live.wifi_sources[0], id: 'Home Assistant', interfaces: [other, adapter] };
  const data = { ...empty, wifi_sources: [host] };
  const { root, requests } = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  const link = get('wifi-count-link'), title = get('wifi-title');
  assert.equal(link.textContent, '2 saved Wi-Fi results');
  assert.match(link.getAttribute('aria-label'), /^2 saved Wi-Fi results.*Home Assistant \/ wifi0/);
  get('wifi-cache-link').click();
  assert.equal(get('wifi-select').value, 'Home Assistant:wifi1');
  get('tab-overview').click();
  link.click();
  assert.equal(get('wifi-select').value, 'Home Assistant:wifi0');
  assert.equal(root.activeElement, title);
  assert.equal(requests.length, 1);
  title.nextElementSibling.click();
  assert.equal(root.activeElement, link);
  host.interfaces = [adapter];
  await timers.advance(1);
  assert.equal(root.activeElement, link);
  host.interfaces = [{ ...adapter, name: 'new-radio' }];
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  link.click();
  host.interfaces = [adapter];
  await timers.advance(1);
  title.nextElementSibling.click();
  assert.equal(root.activeElement, get('go-sources'));
  for (const sources of [
    [{ ...host, count: 3 }], [{ ...host, interfaces: [adapter, { ...other, name: adapter.name }] }],
    [{ ...host, count: 4, interfaces: [adapter, { ...adapter, name: 'wifi1' }] }],
    [host, host], [{ ...host, state: 'stale' }], [{ ...host, interfaces: [] }],
  ]) {
    data.wifi_sources = sources;
    await timers.advance(1);
    assert.ok(link.hidden && !link.dataset.observer && !link.textContent);
    assert.equal(link.getAttribute('aria-label'), '');
    assert.ok(get('wifi-summary').textContent);
    link.click();
    assert.ok(get('page-sources').hidden);
  }
});

test('mesh and sensor source counts temporarily show their full group and restore searches on return', async t => {
  const timers = controlTimers(t);
  const mesh = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zigbee', state: 'reported', rssi_dbm: [-79, -54] };
  const offline = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter', state: 'unavailable',
    source: 'Matter server 1', server_connected: false };
  let paths = pathView(mesh, offline, signalPair(1, -60, -65), sensorGap(2, 'stale'));
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const heading = get('coverage-title'), back = heading.nextElementSibling;
  const group = () => get('path-groups').querySelector(':checked').value;
  const field = get('path-filter'), restore = get('path-restore');
  const visible = () => [...get('coverage-rows').children].filter(row => !row.hidden).map(row => row.dataset.pathKind);
  const diagnostic = get('mesh-count-link'), sensors = get('sensor-count-link');
  const escape = el => el.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.equal(diagnostic.textContent, '1 diagnostic report');
  assert.match(get('mesh-summary').textContent, /Partial coverage/);
  assert.equal(sensors.textContent, '1 of 2 reporting');
  assert.ok(sensors.getAttribute('aria-label').startsWith(sensors.textContent));
  field.value = '< -70 dBm';
  field.dispatchEvent(new dom.window.Event('input'));
  assert.deepEqual(visible(), ['mesh_cache']);
  for (const [link, name, kind] of [[diagnostic, 'Mesh', 'mesh_cache'], [sensors, 'Sensors', 'ha_signal']]) {
    get('tab-overview').click();
    link.click();
    assert.equal(root.activeElement, heading);
    assert.equal(group(), name);
    assert.deepEqual(visible(), [kind, kind]);
    assert.equal(field.value, '');
    assert.ok(!restore.hidden);
    assert.equal(back.textContent, 'Overview');
    escape(heading);
    assert.equal(root.activeElement, link);
    assert.equal(group(), '');
    assert.equal(field.value, '< -70 dBm');
    assert.deepEqual(visible(), ['mesh_cache']);
  }
  assert.equal(requests.length, 1);
  sensors.click();
  paths = pathView(signalPair(1, -81, -60), offline, mesh);
  await timers.advance(1);
  assert.equal(group(), 'Sensors');
  assert.deepEqual(visible(), ['ha_signal']);
  back.click();
  assert.equal(root.activeElement, sensors);
  assert.deepEqual(visible(), ['ha_signal', 'mesh_cache']);
  diagnostic.click();
  field.value = 'Zigbee';
  field.dispatchEvent(new dom.window.Event('input'));
  assert.ok(restore.hidden);
  get('tab-overview').click();
  assert.equal(group(), 'Mesh');
  assert.equal(field.value, 'Zigbee');
  sensors.click();
  restore.click();
  assert.equal(root.activeElement, field);
  assert.equal(group(), 'Mesh');
  assert.equal(field.value, 'Zigbee');
  get('tab-overview').click();
  sensors.click();
  setViewer({ id: 'guest', is_admin: false });
  assert.ok(diagnostic.hidden && sensors.hidden && restore.hidden);
  assert.equal(diagnostic.getAttribute('aria-label'), '');
  assert.equal(sensors.getAttribute('aria-label'), '');
  get('tab-overview').click();
  assert.equal(field.value, '');
  assert.equal(group(), '');
});

test('a group shortcut clears its temporary selection when the last report leaves', async t => {
  const timers = controlTimers(t);
  let paths = pathView(sensorGap(1, 'stale'), { kind: 'wifi_cache', scope: 'core', state: 'reported' });
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  const link = get('sensor-count-link');
  link.click();
  assert.equal(get('path-count').textContent, '1 of 2 reports');
  assert.ok(get('path-restore').hidden);
  paths = pathView(paths.rows[1]);
  await timers.advance(1);
  assert.match(get('path-count').textContent, /No results for Sensors/);
  get('coverage-title').nextElementSibling.click();
  assert.equal(root.activeElement, get('go-sources'));
  assert.ok(get('path-clear').hidden);
  assert.equal(get('path-count').textContent, '1 report');
});

test('Wi-Fi results reconcile by adapter and open the exact source even after reordering', async t => {
  const timers = controlTimers(t);
  const local = { ...live.wifi_sources[0], id: 'Home Assistant' };
  const [first] = local.interfaces;
  const adapter = (name, count) => ({ ...first, name, channels: [{ ...first.channels[0], count }] });
  const second = adapter('wifi1', 1);
  const third = adapter('wifi2', 4);
  const source = { ...local, interfaces: [first, second], count: 3 };
  const snapshot = { ...empty, wifi_sources: [source] };
  const { root, requests } = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const details = get('wifi-counts');
  const list = get('wifi-count-rows');
  await tick();
  assert.match(get('signal-detail').textContent, /same access point/);
  assert.equal(get('overview-wifi').textContent, '3 saved Wi-Fi results');
  assert.equal(details.hidden, false);
  assert.equal(details.open, false);
  assert.equal(get('wifi-count-title').textContent, 'Compare 2 interfaces');
  assert.match(details.querySelector('p').textContent, /two interfaces see the same access point/);
  details.open = true;
  const button = list.lastElementChild;
  assert.match(button.getAttribute('aria-label'), /wifi1, 1 saved Wi-Fi result\./);
  button.focus();
  source.interfaces = [second, first, third];
  source.count = 7;
  await timers.advance(1);
  assert.ok(details.open);
  assert.equal(root.activeElement, button);
  assert.equal(list.firstElementChild, button);
  const before = requests.length;
  button.firstElementChild.click();
  await tick();
  assert.equal(get('wifi-select').value, 'Home Assistant:wifi1');
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(requests.length, before);
  get('tab-overview').click();
  button.focus();
  source.interfaces = [first, third];
  source.count = 6;
  await timers.advance(1);
  assert.equal(root.activeElement, get('wifi-count-title'));
  assert.equal(list.children.length, 2);
  assert.ok(!button.isConnected);
  list.lastElementChild.focus();
  source.count = 8;
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(details.hidden, true);
  assert.equal(details.open, false);
  assert.equal(list.children.length, 0);
  assert.equal(get('overview-wifi').textContent, '8 saved Wi-Fi results');
});

function fullWifiRoster() {
  const [sample] = live.wifi_sources[0].interfaces;
  return Array.from({length:9}, (_, host) => ({
    id: host ? 'relay-' + host : 'Home Assistant', backend:'nl80211', state:'fresh', count:8,
    interfaces: Array.from({length:4}, (_, i) => ({
      ...sample, name:'radio-' + (i + 1), interface_revision:1,
      survey:[{frequency_mhz:2412, busy_pct:host * 4 + i, noise_dbm:-90}],
    })),
  }));
}

for (const kind of ['count', 'survey']) {
  test('Wi-Fi comparison pages reach all 36 interfaces and follow the return button across polls: ' + kind, async t => {
    const timers = controlTimers(t);
    const sources = fullWifiRoster();
    const {root, requests, setViewer} = mount(t, () => ({...empty, wifi_sources:sources}));
    await tick();
    const get = id => root.getElementById(id);
    const list = get('wifi-' + kind + '-rows');
    const title = get('wifi-' + kind + '-title');
    const details = list.closest('details');
    details.open = true;
    assert.equal(list.childElementCount, 3, 'a long comparison opens with one page');
    const control = part => get('overview-' + kind + '-' + part);
    const back = control('back'), next = control('next'), range = control('range');
    const all = get('wifi-' + kind + '-all');
    assert.equal(all.getAttribute('aria-controls'), list.id);
    assert.equal(all.getAttribute('aria-expanded'), 'false');
    assert.equal(all.textContent, 'Show all 36');
    assert.equal(all.getAttribute('aria-label'), kind === 'count' ? 'Show all 36 Wi-Fi interfaces' : 'Show all 36 Wi-Fi readings');
    assert.equal(next.getAttribute('aria-controls'), list.id);
    assert.deepEqual([...range.htmlFor], [back.id, next.id]);
    assert.equal(range.textContent, 'Rows 1–3 of 36');
    assert.equal(back.getAttribute('aria-disabled'), 'true');
    const visited = new Set();
    for (let page = 0; page < 12; page++) {
      for (const button of list.children) visited.add(button.dataset.observer);
      next.click();
    }
    assert.equal(visited.size, 36);
    assert.equal(range.textContent, 'Rows 34–36 of 36');
    assert.equal(next.getAttribute('aria-disabled'), 'true');
    const other = kind === 'count' ? 'survey' : 'count';
    assert.equal(get('overview-' + other + '-range').textContent, 'Rows 1–3 of 36');
    assert.equal(requests.length, 1);
    const last = list.lastElementChild;
    assert.equal(last.dataset.observer, 'relay-8:radio-4');
    last.click();
    assert.equal(get('wifi-select').value, last.dataset.observer);
    assert.equal(root.activeElement, get('wifi-title'));
    sources.reverse();
    await timers.advance(1);
    root.activeElement.dispatchEvent(new dom.window.KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
    assert.equal(root.activeElement, last);
    assert.equal(range.textContent, 'Rows 4–6 of 36');
    sources[0].interfaces.reverse();
    await timers.advance(1);
    assert.equal(range.textContent, 'Rows 1–3 of 36');
    assert.equal(root.activeElement, last);
    sources[0].interfaces[0].interface_revision++;
    await timers.advance(1);
    assert.equal(root.activeElement, title);
    assert.ok(!last.isConnected);
    last.click();
    assert.ok(get('page-sources').hidden);
    next.click();
    all.focus();
    all.click();
    assert.equal(list.childElementCount, 36);
    assert.equal(all.getAttribute('aria-expanded'), 'true');
    assert.equal(all.textContent, 'Show 3 at a time');
    assert.ok(control('pages').hidden);
    assert.equal(root.activeElement, all);
    all.click();
    assert.equal(list.childElementCount, 3);
    assert.equal(range.textContent, 'Rows 4–6 of 36');
    assert.equal(requests.length, 4);
    sources.splice(1);
    await timers.advance(1);
    assert.equal(range.textContent, 'Row 4 of 4');
    next.focus();
    sources[0].interfaces.pop();
    sources[0].count = 6;
    await timers.advance(1);
    assert.equal(root.activeElement, title);
    assert.ok(control('pages').hidden && all.hidden);
    assert.equal(range.textContent, '');
    assert.equal(list.childElementCount, 3);
    sources.push(fullWifiRoster()[2]);
    await timers.advance(1);
    all.click();
    assert.equal(list.childElementCount, 7);
    setViewer(adminViewer, false);
    await tick();
    assert.ok(details.hidden && !details.open);
    assert.equal(list.childElementCount, 0);
    assert.equal(all.getAttribute('aria-expanded'), 'false');
    assert.equal(all.textContent, '');
    assert.equal(all.getAttribute('aria-label'), null);
    assert.equal(range.textContent, '');
    setViewer(adminViewer);
    await tick();
    assert.equal(range.textContent, 'Rows 1–3 of 7');
    assert.equal(list.childElementCount, 3);
  });
}

test('Wi-Fi comparison pages ignore closed controls and reject overdue snapshots', async t => {
  const timers = controlTimers(t);
  let wall = 100000;
  t.mock.method(Date, 'now', () => wall);
  const data = {...empty, wifi_sources:fullWifiRoster().slice(0, 2)};
  const {root, requests} = mount(t, () => data);
  await tick();
  const get = id => root.getElementById(id);
  const range = get('overview-survey-range');
  const next = get('overview-survey-next');
  const all = get('wifi-survey-all');
  const list = get('wifi-survey-rows');
  next.click();
  all.click();
  assert.equal(range.textContent, 'Rows 1–3 of 8');
  assert.equal(list.childElementCount, 3);
  get('wifi-surveys').open = true;
  for (const button of [next, all, list.firstElementChild]) {
    wall += 8000;
    button.focus();
    const before = requests.length;
    button.click();
    assert.ok(get('readings').hidden && get('page-sources').hidden);
    assert.equal(root.activeElement, get('tab-overview'));
    assert.equal(requests.length, before);
    await timers.advance(1);
    assert.ok(!get('readings').hidden);
    assert.equal(range.textContent, 'Rows 1–3 of 8');
    assert.equal(list.childElementCount, 3);
  }
});

test('Wi-Fi comparisons distinguish matching interface names on different hosts', async t => {
  const timers = controlTimers(t);
  const local = { ...live.wifi_sources[0], id: 'Home Assistant' };
  const remote = { ...local, id: 'kitchen' };
  const snapshot = { ...empty, wifi_sources: [local, remote] };
  const { root } = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  await tick();
  const details = get('wifi-counts');
  details.open = true;
  const list = get('wifi-count-rows');
  assert.ok(get('wifi-count-host').hidden);
  assert.deepEqual(Array.from(list.children, button => button.firstElementChild.textContent),
    ['Home Assistant / wifi0', 'kitchen / wifi0']);
  const parts = button => [...button.querySelectorAll('bdi')].map(node => node.textContent);
  assert.deepEqual(parts(list.firstElementChild), ['Home Assistant', 'wifi0']);
  assert.deepEqual(parts(list.lastElementChild), ['kitchen', 'wifi0']);
  assert.equal(list.lastElementChild.lastElementChild.textContent, '2');
  list.lastElementChild.click();
  assert.equal(get('wifi-select').value, 'kitchen:wifi0');
  get('tab-overview').click();
  remote.state = 'stale';
  await timers.advance(1);
  assert.ok(details.hidden);
  assert.equal(list.childElementCount, 0);
  assert.equal(get('overview-wifi').textContent, '2 saved Wi-Fi results');
  snapshot.wifi_sources = [{...local, count:4, interfaces:[local.interfaces[0], {...local.interfaces[0],name:'wifi1'}]}];
  await timers.advance(1);
  assert.deepEqual(parts(list.firstElementChild), ['wifi0']);
  assert.equal(get('wifi-count-host').textContent, 'Home Assistant');
});

test('Wi-Fi coverage pages keep all four interfaces together and follow a returning reader', async t => {
  const timers = controlTimers(t);
  const sources = fullWifiRoster().map((source, i) => ({...source, interface_total:5 + i}));
  const {root, requests, setViewer} = mount(t, () => ({...empty, wifi_sources:sources}));
  await tick();
  const get = id => root.getElementById(id);
  const title = get('overview-wifi-limit'), details = title.parentElement;
  assert.equal(title.localName, 'summary');
  assert.equal(title.textContent, '45 interfaces not shown');
  assert.equal(details.localName, 'details');
  assert.equal(details.open, false);
  const list = get('wifi-limit-rows'), host = get('wifi-limit-host');
  const pages = get('overview-limit-pages'), next = get('overview-limit-next');
  const range = get('overview-limit-range'), back = get('overview-limit-back');
  assert.equal(next.getAttribute('aria-controls'), list.id);
  assert.equal(back.getAttribute('aria-disabled'), 'true');
  next.click();
  list.firstElementChild.click();
  assert.ok(get('page-sources').hidden);
  assert.equal(host.textContent, 'Home Assistant');
  title.click();
  const visited = new Set();
  for (let i = 0; i < 9; i++) {
    assert.equal(range.textContent, 'Source ' + (i + 1) + ' of 9');
    assert.equal(host.textContent, sources[i].id);
    assert.equal(get('wifi-limit-count').textContent, '4 of ' + (5 + i) + ' shown');
    assert.equal(list.childElementCount, 4);
    for (const button of list.children) {
      assert.ok(button.dataset.observer.startsWith(sources[i].id + ':'));
      assert.equal(button.getAttribute('aria-label'),
        button.firstElementChild.textContent + ' 2 results, ' + sources[i].id + '. View Wi-Fi interface');
      visited.add(button.dataset.observer);
    }
    next.click();
  }
  assert.equal(visited.size, 36);
  assert.equal(next.getAttribute('aria-disabled'), 'true');
  assert.equal(get('wifi-count-title').textContent, 'Compare 36 interfaces');
  assert.equal(get('overview-count-next').getAttribute('aria-label'), 'Next Wi-Fi interfaces');
  assert.equal(get('overview-count-range').textContent, 'Rows 1–3 of 36');
  const last = list.lastElementChild;
  last.firstElementChild.click();
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(get('wifi-select').value, 'relay-8:radio-4');
  assert.match(get('wifi-method').textContent, /4 of 13 interfaces for relay-8/);
  assert.equal(requests.length, 1);
  sources.reverse();
  sources[0].interfaces.reverse();
  sources[0].interface_total = 17;
  await timers.advance(1);
  root.activeElement.dispatchEvent(new dom.window.KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
  assert.equal(root.activeElement, last);
  assert.equal(list.firstElementChild, last);
  assert.equal(range.textContent, 'Source 1 of 9');
  assert.equal(get('wifi-limit-count').textContent, '4 of 17 shown');
  sources[0].interfaces[0].interface_revision++;
  await timers.advance(1);
  assert.equal(root.activeElement, title);
  assert.ok(!last.isConnected);
  last.click();
  assert.ok(get('page-sources').hidden);
  next.focus();
  sources.splice(1);
  await timers.advance(1);
  assert.equal(root.activeElement, title);
  assert.ok(pages.hidden && !range.textContent && details.open);
  list.firstElementChild.focus();
  sources[0].state = 'stale';
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.ok(details.hidden && !details.open && !host.textContent && !list.childElementCount);
  sources[0].state = 'fresh';
  await timers.advance(1);
  assert.ok(!details.hidden && !details.open);
  title.click();
  setViewer({id:'guest', is_admin:false});
  assert.ok(details.hidden && !details.open && !host.textContent && !list.childElementCount);
});

test('Wi-Fi coverage names only unambiguous reported interfaces and never borrows station totals', async t => {
  const timers = controlTimers(t);
  const [a, b, c, d] = fullWifiRoster();
  a.station = {state:'checked', interface_total:8, links:[]};
  b.interface_total = 6;
  b.interfaces[0].name = b.interfaces[1].name;
  c.interface_total = 7;
  d.interface_total = 8;
  const sources = [a, b, c, {...c}, d];
  const {root} = mount(t, () => ({...empty, wifi_sources:sources}));
  await tick();
  const get = id => root.getElementById(id);
  const title = get('overview-wifi-limit');
  assert.equal(title.textContent, '4 interfaces not shown');
  title.click();
  assert.equal(get('wifi-limit-host').textContent, d.id);
  assert.ok(get('overview-limit-pages').hidden);
  const list = get('wifi-limit-rows');
  assert.doesNotMatch(list.textContent, /2 results/);
  sources.splice(0, 4);
  d.count = 4;
  Object.assign(d.interfaces[0], {state:'unavailable', channels:[]});
  Object.assign(d.interfaces[1], {state:'waiting', channels:[]});
  await timers.advance(1);
  assert.deepEqual([...list.children].map(button => button.lastElementChild.textContent),
    ['Unavailable', 'No recent results', '2 results', '2 results']);
  list.firstElementChild.click();
  assert.equal(get('wifi-select').value, 'relay-3:radio-1');
  assert.match(get('wifi-empty').textContent, /couldn’t read/);
});

test('Wi-Fi coverage rejects old actions and drops names on disconnect', async t => {
  const timers = controlTimers(t);
  let wall = 100000;
  t.mock.method(Date, 'now', () => wall);
  const sources = fullWifiRoster().slice(1, 3).map(row => ({...row, interface_total:6}));
  const {root, requests, setViewer} = mount(t, () => ({...empty, wifi_sources:sources}));
  await tick();
  const get = id => root.getElementById(id);
  const details = get('wifi-limits'), list = get('wifi-limit-rows');
  for (const action of [() => get('overview-limit-next'), () => list.firstElementChild]) {
    details.open = true;
    const before = requests.length;
    const button = action();
    wall += 8000;
    button.focus();
    button.click();
    assert.ok(get('readings').hidden && get('page-sources').hidden);
    assert.equal(root.activeElement, get('tab-overview'));
    assert.equal(requests.length, before);
    await timers.advance(1);
    assert.equal(get('wifi-limit-host').textContent, 'relay-1');
  }
  const saved = list.firstElementChild;
  setViewer(adminViewer, false);
  await tick();
  assert.ok(details.hidden && !details.open);
  assert.equal(get('overview-limit-range').textContent, '');
  assert.equal(get('wifi-limit-count').textContent, '');
  assert.equal(list.childElementCount, 0);
  assert.doesNotMatch(details.textContent, /relay-/);
  saved.click();
  assert.ok(get('page-sources').hidden);
});

test('Wi-Fi coverage separates omitted interfaces from failed reads and expires per source', async t => {
  const make = (id, total) => ({ id, backend: 'iw', state: 'waiting', interface_total: total,
    interfaces: [1, 2, 3, 4].map(i => ({ name: 'wifi' + i, state: 'waiting', channels: [], survey: [] })) });
  const a = make('Home Assistant', 6);
  const b = make('studio', 5);
  const { root, setViewer } = mount(t, () => ({ ...empty, wifi_sources: [a, b] }));
  await tick();
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  const notice = get('overview-wifi-limit');
  assert.equal(notice.hidden, false);
  assert.equal(notice.textContent, '3 interfaces not shown');
  assert.ok(get('wifi-cache-link').hidden);
  assert.match(get('wifi-method').textContent, /Showing 4 of 6 interfaces for Home Assistant/);
  get('wifi-select').value = 'studio:wifi1';
  get('wifi-select').dispatchEvent(new root.ownerDocument.defaultView.Event('change'));
  assert.match(get('wifi-method').textContent, /Showing 4 of 5 interfaces for studio/);
  a.state = 'stale';
  await refresh();
  assert.equal(notice.textContent, '1 interface not shown');
  for (const total of [undefined, '5', 4, 6.5, 2 ** 31]) {
    b.interface_total = total;
    await refresh();
    assert.ok(notice.hidden);
    assert.equal(notice.textContent, '');
    assert.doesNotMatch(get('wifi-method').textContent, /Showing/);
  }
  b.interface_total = 6;
  b.interfaces.pop();
  await refresh();
  assert.ok(notice.hidden);
  b.interfaces.push({ name: 'wifi4', state: 'waiting', channels: [], survey: [] });
  await refresh();
  assert.match(get('wifi-method').textContent, /Showing/);
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.doesNotMatch(get('wifi-method').textContent, /Showing|studio/);
  assert.ok(notice.hidden);
  assert.equal(notice.textContent, '');
});

test('Wi-Fi issue shortcuts narrow the source menu and keep the selected interface when cleared', async t => {
  const timers = controlTimers(t);
  const sources = fullWifiRoster();
  const original = sources[5].interfaces[1];
  for (const index of [1, 5, 8]) {
    sources[index].count -= 2;
    sources[index].interfaces[1] = {
      name:'radio-2', state:'unavailable', channels:[], survey:[{frequency_mhz:5180, noise_dbm:-90 + index}],
    };
  }
  const {root, requests, dom} = mount(t, () => ({...empty, wifi_sources:sources}));
  await tick();
  const get = id => root.getElementById(id);
  const select = get('wifi-select'), link = get('wifi-cache-link');
  const values = () => [...select.options].map(option => option.value);
  const refresh = async () => { timers.poll(); await tick(); };
  const count = requests.length;
  assert.equal(select.length, 36);
  link.click();
  assert.equal(root.activeElement, get('wifi-title'));
  assert.deepEqual(values(), ['relay-1:radio-2', 'relay-5:radio-2', 'relay-8:radio-2']);
  assert.deepEqual([...select.querySelectorAll('optgroup')].map(group => group.label), ['relay-1', 'relay-5', 'relay-8']);
  const filter = get('wifi-filter'), clear = get('wifi-filter-clear');
  assert.ok(!filter.hidden);
  assert.equal(get('wifi-filter-note').textContent, '3 interfaces with missing results');
  assert.match(select.getAttribute('aria-describedby'), /wifi-filter-note/);
  select.value = 'relay-5:radio-2';
  select.dispatchEvent(new dom.window.Event('change'));
  assert.match(get('wifi-survey').textContent, /-85/);
  assert.equal(requests.length, count);
  sources.reverse();
  await refresh();
  assert.equal(select.value, 'relay-5:radio-2');
  assert.equal(select.length, 3);
  clear.focus();
  clear.click();
  assert.equal(root.activeElement, select);
  assert.ok(filter.hidden);
  assert.equal(get('wifi-filter-note').textContent, '');
  assert.equal(select.length, 36);
  assert.equal(select.value, 'relay-5:radio-2');
  get('tab-overview').click();
  link.click();
  get('wifi-alternative').click();
  assert.ok(filter.hidden);
  assert.equal(select.length, 36);
  assert.ok(!get('wifi-table').hidden);
  get('tab-overview').click();
  link.click();
  select.value = 'relay-5:radio-2';
  select.dispatchEvent(new dom.window.Event('change'));
  clear.focus();
  const recovered = sources.find(item => item.id === 'relay-5');
  recovered.count += 2;
  recovered.interfaces[1] = original;
  await refresh();
  assert.equal(root.activeElement, select);
  assert.equal(select.value, 'relay-5:radio-2');
  assert.equal(select.length, 36, 'recovery keeps the selection even with two other failures');
  assert.ok(filter.hidden && !get('wifi-table').hidden);
  get('tab-overview').click();
  link.click();
  assert.equal(select.length, 2);
  get('tab-overview').click();
  get('tab-sources').click();
  assert.ok(filter.hidden);
  assert.equal(select.length, 36);
});

test('Wi-Fi issue shortcuts count each stale host once and release the filter on expiry or disconnect', async t => {
  const timers = controlTimers(t);
  let wall = 100000;
  t.mock.method(Date, 'now', () => wall);
  const local = {...live.wifi_sources[0], id:'Home Assistant'};
  const stale = {id:'studio', state:'stale', count:null, interfaces:[]};
  const legacy = {...stale, id:'older', interfaces:[local.interfaces[0], {...local.interfaces[0], name:'wifi1'}]};
  const sources = [local, stale, legacy];
  const {root, requests, setViewer} = mount(t, () => ({...empty, wifi_sources:sources}));
  await tick();
  const get = id => root.getElementById(id);
  const select = get('wifi-select'), link = get('wifi-stale-link');
  link.click();
  assert.deepEqual([...select.options].map(option => option.value), ['studio', 'older:wifi0']);
  assert.equal(get('wifi-filter-note').textContent, '2 stale sources');
  const clear = get('wifi-filter-clear');
  clear.focus();
  sources.splice(2, 1);
  timers.poll();
  await tick();
  assert.equal(root.activeElement, select);
  assert.equal(select.value, 'studio');
  assert.ok(get('wifi-filter').hidden);
  sources.push(legacy);
  timers.poll();
  await tick();
  assert.equal(select.length, 4, 'new failures do not silently reapply a filter');
  get('tab-overview').click();
  const count = requests.length;
  wall += 8000;
  link.focus();
  link.click();
  assert.ok(get('readings').hidden && get('page-sources').hidden);
  assert.equal(requests.length, count);
  await timers.advance(1);
  link.click();
  assert.equal(select.length, 2);
  clear.focus();
  wall += 8000;
  clear.click();
  assert.ok(get('readings').hidden);
  await timers.advance(1);
  assert.equal(select.length, 4);
  assert.equal(select.value, 'studio');
  get('tab-overview').click();
  link.click();
  setViewer(adminViewer, false);
  await tick();
  assert.ok(get('wifi-filter').hidden);
  assert.equal(get('wifi-filter-note').textContent, '');
  assert.equal(select.length, 0);
});

test('Overview links only current cache failures and keeps separate surveys and healthy channels', async t => {
  const local = { ...live.wifi_sources[0], id: 'Home Assistant' };
  const lost = { name: 'radio-2', state: 'unavailable', channels: [], survey: [{ frequency_mhz: 5180, noise_dbm: -89 }] };
  const relay = { id: 'relay', state: 'unavailable', interfaces: [{ ...lost, survey: [] }] };
  const source = { ...local, interfaces: [lost, ...local.interfaces] };
  const snapshot = { ...empty, wifi_sources: [source, relay, { id: 'unknown', state: 'unavailable', interfaces: [] }] };
  const { root, requests, setViewer } = mount(t, () => snapshot);
  await tick();
  const get = id => root.getElementById(id);
  const link = get('wifi-cache-link');
  const select = get('wifi-select');
  const refresh = async () => { get('refresh').click(); await tick(); };
  assert.equal(link.hidden, false);
  assert.equal(link.textContent, 'Check missing results (2 interfaces)');
  assert.equal(get('overview-wifi').textContent, '2 saved Wi-Fi results');
  assert.match(get('overview-wifi-plot').textContent, /wifi0/);
  const count = requests.length;
  link.click();
  assert.equal(root.activeElement.id, 'wifi-title');
  assert.equal(select.value, 'Home Assistant:radio-2');
  assert.equal([...select.options].filter(o => o.getAttribute('aria-description')?.includes('Access point list unavailable')).length, 2);
  assert.match(get('wifi-empty').textContent, /couldn’t read the saved Wi-Fi results/);
  assert.match(get('wifi-survey').textContent, /-89/);
  get('tab-overview').click();
  get('go-sources').click();
  assert.equal(select.value, 'Home Assistant:wifi0');
  assert.equal(requests.length, count);
  get('tab-overview').click();
  lost.state = 'waiting';
  await refresh();
  assert.equal(link.textContent, 'Check missing results for relay / radio-2');
  link.click();
  assert.equal(select.value, 'relay:radio-2');
  assert.doesNotMatch(get('wifi-empty').textContent, /separately/);
  get('tab-overview').click();
  link.focus();
  relay.state = 'stale';
  await refresh();
  assert.equal(link.hidden, true);
  assert.equal(link.dataset.observer, '');
  assert.equal(root.activeElement.id, 'go-sources');
  assert.equal([...select.options].some(o => o.title.includes('Access point list unavailable')), false);
  relay.state = 'unavailable';
  await refresh();
  assert.equal(link.hidden, false);
  setViewer(adminViewer, false);
  await tick();
  assert.equal(link.hidden, true);
  assert.equal(link.dataset.observer, '');
});

test('Overview follows the reporting adapter independently of the Sources selection', async t => {
  const local = live.wifi_sources[0];
  const idle = { name: 'idle', state: 'waiting', channels: [], survey: [] };
  const cached = { ...local.interfaces[0], survey: [] };
  const source = { ...local, interfaces: [idle, cached] };
  const relay = { id: 'relay', state: 'waiting', interfaces: [
    { ...idle, name: 'noise', survey: [{ frequency_mhz: 2412, noise_dbm: -89 }] },
    { ...idle, name: 'air', survey: [{ frequency_mhz: 5180, airtime_ms: { active: 500, rx: 30 } }] },
  ] };
  const { root, dom } = mount(t, () => ({ ...empty, wifi_sources: [source, relay] }));
  await tick();
  const get = id => root.getElementById(id);
  const select = get('wifi-select');
  const plot = get('overview-wifi-plot');
  function chooseIdle() {
    get('tab-sources').click();
    select.value = local.id + ':idle';
    select.dispatchEvent(new dom.window.Event('change'));
    get('tab-overview').click();
  }
  chooseIdle();
  assert.equal(plot.dataset.kind, 'channels');
  assert.match(plot.textContent, /wifi0/);
  get('go-sources').click();
  assert.equal(select.value, local.id + ':wifi0');
  chooseIdle();
  source.state = 'stale';
  get('refresh').click();
  await tick();
  assert.equal(select.value, local.id + ':idle');
  assert.equal(plot.dataset.kind, 'airtime');
  assert.match(plot.textContent, /relay \/ air/);
  get('go-sources').click();
  assert.equal(root.activeElement.id, 'wifi-title');
  assert.equal(select.value, 'relay:air');
  get('tab-overview').click();
  get('measure-noise').querySelector('button').click();
  assert.equal(select.value, 'relay:noise');
  assert.match(get('wifi-survey').textContent, /-89/);
  get('tab-overview').click();
  assert.equal(plot.dataset.kind, 'airtime');
  relay.interfaces.pop();
  get('refresh').click();
  await tick();
  assert.ok(plot.hidden);
  get('go-sources').click();
  assert.equal(select.value, 'relay:noise');
});

test('Noise rows with matching radio names retain their source as adapters change', async t => {
  const sources = ['studio', 'kitchen'].map(id => ({
    id, state: 'waiting', interfaces: [{ name: 'radio-1', state: 'waiting', channels: [],
      survey: [{ frequency_mhz: 2412, noise_dbm: -89 }] }],
  }));
  const { root } = mount(t, () => ({ ...empty, wifi_sources: sources }));
  await tick();
  const label = root.getElementById('noise-source');
  const list = root.getElementById('noise-list');
  assert.equal(label.hidden, true);
  assert.equal(label.textContent, '');
  assert.match(list.textContent, /studio \/ radio-1.*kitchen \/ radio-1/);
  sources.pop();
  root.getElementById('refresh').click();
  await tick();
  assert.equal(label.hidden, true);
  assert.match(list.textContent, /studio \/ radio-1/);
  assert.doesNotMatch(list.textContent, /kitchen/);
});

test('busy time by channel keeps separate intervals and clears expired readings', async t => {
  const first = {frequency_mhz:915.005, active_ms:2500, busy_ms:0};
  const second = {frequency_mhz:2412, active_ms:200000, busy_ms:1};
  const missing = {frequency_mhz:5180, busy_issue:'no_reading'};
  const last = {frequency_mhz:5955, active_ms:500, busy_ms:350};
  const intervals = [last, missing, second, first];
  const iface = {name:'radio-1', state:'waiting', channels:[], survey:[], busy_by_channel:intervals};
  const source = {id:'office', state:'waiting', interfaces:[iface], backend:'nl80211'};
  const {root, requests, setViewer} = mount(t, () => ({...empty, wifi_sources:[source]}));
  const get = id => root.getElementById(id);
  const refresh = async () => {get('refresh').click(); await tick();};
  await tick();
  const group = get('wifi-channel-busy');
  const meters = id => [...get(id).querySelectorAll('meter')];
  assert.equal(get('overview-wifi').textContent, 'Busy time by channel');
  assert.equal(get('measure-noise').textContent, 'No report');
  assert.equal(get('measure-busy').textContent, 'By channel');
  assert.deepEqual(meters('overview-wifi-bars').map(m => m.value), [0, .0005, 70]);
  assert.match(get('overview-wifi-note').textContent, /3 of 4 channels/);
  get('measure-busy').querySelector('button').click();
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(requests.length, 1);
  assert.ok(!group.hidden && !get('wifi-survey').hidden && get('wifi-busy-viz').hidden);
  assert.equal(group.querySelectorAll('li').length, 4);
  const values = meters('wifi-channel-busy');
  assert.deepEqual(values.map(m => m.value), [0, .0005, 70]);
  assert.match(values[0].getAttribute('aria-label'), /^915[.,]005 MHz$/);
  assert.match(values[0].getAttribute('aria-valuetext'), /0% busy · 0 ms busy out of 2[.,]5 s on this channel/);
  assert.match(values[1].getAttribute('aria-valuetext'), /<0[.,]001% busy · 1 ms busy out of 200 s on this channel/);
  assert.match(group.textContent, /5,?180 MHzNo busy time reported\..*5,?955 MHz70%350 ms busy out of 500 ms/);
  iface.noise_by_channel = [...intervals].reverse().map(({frequency_mhz}) => ({frequency_mhz, noise_dbm:-90}));
  await refresh();
  assert.ok(!group.hidden && !get('wifi-channel-noise').hidden);
  assert.equal(get('noise-list').textContent, '');
  source.state = 'stale';
  await refresh();
  assert.ok(group.hidden && !group.textContent.trim() && !get('wifi-channel-noise').textContent);
  assert.equal(get('measure-busy').textContent, 'No report');
  source.state = 'waiting';
  delete iface.noise_by_channel;
  iface.busy_by_channel = [missing, {frequency_mhz:2412, busy_issue:'baseline'}];
  await refresh();
  assert.match(group.textContent, /Waiting for a second reading/);
  assert.equal(get('measure-busy').textContent, 'No report');
  assert.equal(meters('wifi-channel-busy').length, 0);
  setViewer({id:'guest', is_admin:false});
  await tick();
  assert.ok(group.hidden && !group.textContent.trim());
});

test('busy groups reject malformed times, ambiguous centers and partial matches', async t => {
  const a = {frequency_mhz:2412, active_ms:1000, busy_ms:500};
  const b = {frequency_mhz:5180, busy_issue:'gap'};
  const iface = {name:'radio-1', state:'waiting', channels:[], survey:[], busy_by_channel:[a,b]};
  const source = {id:'office', state:'waiting', interfaces:[iface], backend:'iw'};
  const {root} = mount(t, () => ({...empty, wifi_sources:[source]}));
  const get = id => root.getElementById(id);
  const refresh = async () => {get('refresh').click(); await tick();};
  await tick();
  assert.match(get('wifi-channel-busy').textContent, /two checks less than 40 seconds apart/);
  for (const bad of [null, [], [a], [a,a], [a,null], [a,{...b, busy_issue:'__proto__'}],
    [{...a,busy_ms:1001},b], [{...a,busy_ms:false},b], [{...a,active_ms:'1000'},b],
    [{...a,active_ms:2 ** 32},b], [{...a,busy_pct:50},b], [{...a,frequency_mhz:915.005},b],
    [a,b].map(({frequency_mhz}) => ({frequency_mhz,busy_issue:'no_reading'})),
    Array.from({length:17}, (_,i) => ({...a, frequency_mhz:5000+i}))]) {
    iface.busy_by_channel = bad;
    await refresh();
    assert.ok(get('wifi-survey').hidden && !get('wifi-channel-busy').textContent.trim());
    assert.equal(get('measure-busy').textContent, 'No report');
  }
  iface.busy_by_channel = [a,b];
  iface.noise_by_channel = [2412,5955].map(frequency_mhz => ({frequency_mhz,noise_dbm:-90}));
  await refresh();
  assert.ok(get('wifi-survey').hidden && !get('noise-list').textContent);
  delete iface.noise_by_channel;
  iface.survey = [{frequency_mhz:2412,busy_pct:25}];
  await refresh();
  assert.ok(get('wifi-survey').hidden);
});

test('multiple in-use channels show each noise floor without a shared busy time', async t => {
  const level = (frequency_mhz, noise_dbm) => ({frequency_mhz, noise_dbm});
  const levels = [level(5180, 0), level(915.005, -91), level(2412, null), level(915, -127)];
  const iface = {name:'radio-1', state:'unavailable', channels:[], survey:[], noise_by_channel:levels};
  const source = {id:'office', state:'unavailable', interfaces:[iface], backend:'nl80211'};
  const {root, requests, setViewer} = mount(t, () => ({...empty, wifi_sources:[source]}));
  const get = id => root.getElementById(id);
  const refresh = async () => {get('refresh').click(); await tick();};
  await tick();
  const group = get('wifi-channel-noise'), list = get('noise-list');
  assert.equal(get('overview-wifi').textContent, 'Noise by channel');
  assert.equal(get('measure-noise').textContent, 'By channel');
  assert.equal(get('measure-busy').textContent, 'No report');
  assert.equal(get('measure-power').textContent, 'No report');
  assert.match(list.textContent, /office \/ radio-1.*915 MHz-127 dBm.*915[.,]005 MHz-91 dBm.*No reading.*View all 4 channels/);
  assert.equal(list.textContent.match(/4 channels/g).length, 1);
  assert.equal(list.querySelector('.noise-name bdi').textContent, 'radio-1');
  assert.match(list.firstElementChild.getAttribute('aria-label'), /^View all 4 channels, office \/ radio-1, 915 MHz -127 dBm/);
  list.firstElementChild.click();
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(requests.length, 1);
  assert.ok(!get('wifi-survey').hidden && !group.hidden);
  assert.equal(get('wifi-frequency').textContent, 'Noise by channel');
  assert.deepEqual([...group.querySelectorAll('dd')].map(e => e.textContent),
    ['-127 dBm', '-91 dBm', 'No reading', '0 dBm']);
  for (const id of ['wifi-busy-viz','wifi-noise','wifi-survey-limits','wifi-current-results','wifi-interval','wifi-survey-issue']) {
    assert.ok(get(id).hidden, id);
  }
  for (const bad of [null, [], [levels[0]], [levels[0], levels[0]], [null, levels[0]],
    [levels[0], level(5000, -128)], [levels[0], level(5000, true)], [levels[0], level(5000.0001, -88)],
    [levels[0], {...levels[1], link:1}], [levels[2],level(5180,null)],
    Array.from({length:17}, (_,i) => level(5000 + i, -80))]) {
    iface.noise_by_channel = bad;
    await refresh();
    assert.ok(group.hidden && !group.textContent && !list.textContent);
  }
  iface.noise_by_channel = levels;
  source.backend = 'iw';
  await refresh();
  assert.ok(group.hidden);
  iface.noise_by_channel = levels.slice(2);
  await refresh();
  assert.ok(!group.hidden);
  assert.equal(list.querySelector('.noise-action').textContent, 'View 2 channels');
  assert.match(list.firstElementChild.getAttribute('aria-label'), /^View 2 channels, office \/ radio-1/);
  source.state = iface.state = 'fresh';
  source.count = 1;
  iface.channels = [{frequency_mhz:915.001, count:1}];
  await refresh();
  assert.ok(group.hidden && !list.textContent);
  iface.channels = [{frequency_mhz:916.001, count:1}];
  await refresh();
  assert.ok(!group.hidden);
  source.state = iface.state = 'unavailable';
  delete source.count;
  iface.channels = [];
  iface.survey = [level(2412, -89)];
  await refresh();
  assert.ok(group.hidden && get('wifi-survey').hidden);
  delete iface.noise_by_channel;
  await refresh();
  assert.match(get('wifi-survey').textContent, /-89 dBm/);
  assert.equal(group.textContent, '');
  Object.assign(iface, {survey:[], noise_by_channel:levels.slice(2)});
  source.state = 'stale';
  await refresh();
  assert.ok(group.hidden && !group.textContent && !list.textContent);
  source.state = 'waiting';
  await refresh();
  assert.ok(!group.hidden);
  setViewer({id:'guest', is_admin:false});
  await tick();
  assert.ok(group.hidden && !group.textContent && !list.textContent);
});

test('Wi-Fi continuity keeps a noise return on the right page and retires replaced readings', async t => {
  const {poll} = controlTimers(t);
  const sources = fullWifiRoster().map(host => ({
    ...host, state:'waiting', count:null,
    interfaces:host.interfaces.map(row => ({
      ...row, state:'waiting', channels:[], survey:[{frequency_mhz:2412, noise_dbm:-90}],
    })),
  }));
  const local = sources[0], radio = local.interfaces[0];
  radio.local_phy = 0;
  const {root, requests} = mount(t, () => ({...empty, wifi_sources:sources}));
  const get = id => root.getElementById(id);
  const refresh = async () => { poll(); await tick(); };
  await tick();
  const list = get('noise-list'), back = get('wifi-title').nextElementSibling;
  const origin = list.firstElementChild;
  origin.click();
  sources.reverse();
  local.interfaces.reverse();
  radio.survey[0].noise_dbm = -91;
  await refresh();
  const before = requests.length;
  back.click();
  assert.equal(get('overview-noise-range').textContent, 'Interfaces 34–36 of 36');
  assert.equal(root.activeElement, origin);
  assert.equal(list.lastElementChild, origin);
  assert.match(origin.textContent, /-91 dBm/);
  assert.equal(requests.length, before);
  for (const change of [
    () => radio.interface_revision++, () => radio.local_phy++, () => local.backend = 'iw',
    () => radio.survey[0].frequency_mhz = 5180,
  ]) {
    const current = list.lastElementChild;
    current.focus();
    change();
    await refresh();
    assert.equal(root.activeElement, get('go-sources'));
    assert.ok(!current.isConnected);
    current.click();
    assert.ok(get('page-sources').hidden, 'an old button cannot inspect a replacement');
  }
  list.lastElementChild.click();
  radio.interface_revision++;
  await refresh();
  assert.equal(get('wifi-select').value, 'Home Assistant:radio-1', 'the name stays selected in Sources');
  back.click();
  assert.equal(root.activeElement, get('go-sources'));
});

test('Wi-Fi continuity keeps a multi-channel noise button only for the same set of frequencies', async t => {
  const {poll} = controlTimers(t);
  const levels = [2412, 5180, 5955, 5975].map(frequency_mhz => ({frequency_mhz, noise_dbm:-95}));
  const radio = {name:'radio-1', state:'waiting', channels:[], survey:[], noise_by_channel:levels};
  const host = {id:'office', state:'waiting', backend:'nl80211', interfaces:[radio]};
  const {root} = mount(t, () => ({...empty, wifi_sources:[host]}));
  const get = id => root.getElementById(id);
  const refresh = async () => { poll(); await tick(); };
  await tick();
  const list = get('noise-list'), button = list.firstElementChild, name = button.firstElementChild;
  button.focus();
  levels.reverse();
  await refresh();
  assert.equal(root.activeElement, button);
  assert.equal(button.firstElementChild, name, 'an unchanged preview keeps its contents');
  levels.at(-1).noise_dbm = -80;
  await refresh();
  assert.equal(root.activeElement, button);
  assert.match(button.textContent, /-80 dBm/);
  levels[0].frequency_mhz = 6115;
  await refresh();
  assert.equal(root.activeElement, get('go-sources'), 'even the fourth channel is part of the report');
  assert.ok(!button.isConnected);
  host.interfaces.push({...radio, interface_revision:2});
  await refresh();
  assert.ok(get('noise-preview').hidden, 'duplicate interface names on one host are ambiguous');
  assert.equal(list.childElementCount, 0);
});

test('Wi-Fi continuity moves focus off shortcuts when the same names report a different interface', async t => {
  const {poll} = controlTimers(t);
  const source = structuredClone(live.wifi_sources[0]);
  source.id = 'Home Assistant';
  source.backend = 'nl80211';
  const [radio] = source.interfaces;
  Object.assign(radio, {local_phy:0, interface_revision:1, channel_revision:1, tx_levels:[{mbm:1250}]});
  const missing = {name:'other', state:'unavailable', channels:[], survey:[], local_phy:1, interface_revision:1};
  source.interfaces.push(missing);
  const {root} = mount(t, () => ({...empty, wifi_sources:[source]}));
  const get = id => root.getElementById(id);
  const refresh = async () => { poll(); await tick(); };
  await tick();
  for (const [id, adapter, field] of [
    ['wifi-count-link', radio, 'channel_revision'], ['wifi-tx-link', radio, 'interface_revision'],
    ['wifi-cache-link', missing, 'local_phy'],
  ]) {
    const link = get(id);
    assert.ok(!link.hidden);
    link.focus();
    source.interfaces.reverse();
    await refresh();
    assert.equal(root.activeElement, link);
    adapter[field]++;
    await refresh();
    assert.equal(root.activeElement, get('go-sources'), id);
    link.click();
    assert.equal(root.activeElement, get('wifi-title'));
    adapter[field]++;
    await refresh();
    get('wifi-title').nextElementSibling.click();
    assert.equal(root.activeElement, get('go-sources'), 'return from ' + id);
  }
  get('wifi-cache-link').click();
  const alternative = get('wifi-alternative');
  alternative.focus();
  await refresh();
  assert.equal(root.activeElement, alternative);
  radio.channel_revision++;
  await refresh();
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(get('wifi-select').value, 'Home Assistant:other');
  alternative.click();
  assert.equal(get('wifi-select').value, 'Home Assistant:wifi0');
});

test('Wi-Fi noise counts interfaces and shares the inspector’s local adapter grouping without rebuilding on clicks', async t => {
  const {poll} = controlTimers(t);
  const interfaces = [0, 0, 8, 8].map((local_phy, i) => ({
    name:'wifi' + i, local_phy, state:'waiting', channels:[], interface_revision:1,
    survey:[{frequency_mhz:2412, noise_dbm:-90 - i}],
  }));
  let reads = 0;
  const source = {id:'Home Assistant', backend:'nl80211', state:'waiting', get interfaces() { reads++; return interfaces; }};
  const relay = {id:'studio', backend:'nl80211', state:'waiting', interfaces:[{...interfaces[3], inventory_matched:true}]};
  const data = {...empty, wifi_sources:[source, relay]};
  const {root, requests, setViewer} = mount(t, () => data);
  await tick();
  const get = id => root.getElementById(id);
  const list = get('noise-list'), range = get('overview-noise-range');
  const before = reads;
  assert.equal(range.textContent, 'Interfaces 1–3 of 5');
  assert.equal(get('noise-source').textContent, 'Source · Home Assistant');
  assert.deepEqual([...list.children].map(node => node.firstElementChild.textContent),
    ['Adapter 0 / wifi0', 'Adapter 0 / wifi1', 'Adapter 8 / wifi2']);
  const label = 'Home Assistant / Adapter 0 / wifi1';
  const button = list.children[1];
  assert.ok(button.getAttribute('aria-label').includes(label));
  button.click();
  assert.equal(get('wifi-observer').textContent, label);
  get('wifi-title').nextElementSibling.click();
  get('overview-noise-next').click();
  assert.equal(range.textContent, 'Interfaces 4–5 of 5');
  assert.equal(list.firstElementChild.firstElementChild.textContent, 'Home Assistant / Adapter 8 / wifi3');
  assert.equal(list.lastElementChild.firstElementChild.textContent, 'studio / wifi3');
  assert.doesNotMatch(list.lastElementChild.getAttribute('aria-label'), /Adapter/);
  get('overview-noise-back').click();
  assert.equal(requests.length, 1);
  assert.equal(reads, before, 'paging and inspection share the same interface projection');
  data.wifi_hardware = {state:'reported', bands:[
    {band:'2.4 GHz', phy:0, low_khz:2412000, high_khz:2484000, reported:14, disabled:0},
  ]};
  interfaces[0].inventory_matched = true;
  interfaces[1].inventory_matched = false;
  poll();
  await tick();
  assert.match(list.firstElementChild.textContent, /Adapter 0/);
  assert.doesNotMatch(list.children[1].textContent + list.children[1].getAttribute('aria-label'), /Adapter/);
  list.children[1].click();
  assert.equal(get('wifi-observer').textContent, 'Home Assistant / wifi1');
  setViewer(adminViewer, false);
  await tick();
  assert.equal(list.childElementCount, 0);
  assert.equal(range.textContent + get('noise-source').textContent + get('wifi-observer').textContent, '');
});

test('noise pages keep duplicate radio names with the right source across page boundaries', async t => {
  const radio = (name, noise_dbm) => ({ name, state:'waiting', channels:[],
    survey:[{frequency_mhz:5180, noise_dbm}] });
  const a = {id:'office', state:'waiting', interfaces:[
    radio('radio-1', -97), radio('radio-2', -91), radio('radio-3', -92), radio('radio-4', -93),
  ]};
  const b = {id:'kitchen', state:'waiting', interfaces:[
    radio('radio-1', -88), radio('radio-2', null), radio('radio-3', -128),
  ]};
  const sources = [a,b];
  const {root, requests, setViewer} = mount(t, () => ({...empty, wifi_sources:sources}));
  await tick();
  const get = id => root.getElementById(id);
  const list = get('noise-list'), label = get('noise-source');
  const pages = get('overview-noise-pages'), range = get('overview-noise-range');
  assert.ok(get('wifi-surveys').hidden, 'the noise preview already covers every source');
  const back = get('overview-noise-back'), next = get('overview-noise-next');
  const refresh = async () => { get('refresh').click(); await tick(); };
  assert.deepEqual([...range.htmlFor], [back.id, next.id]);
  assert.equal(next.getAttribute('aria-controls'), list.id);
  assert.equal(next.getAttribute('aria-label'), 'Next noise readings');
  assert.equal(range.textContent, 'Interfaces 1–3 of 5');
  assert.equal(label.textContent, 'Source · office');
  list.firstElementChild.focus();
  next.click();
  assert.equal(root.activeElement, next);
  assert.equal(range.textContent, 'Interfaces 4–5 of 5');
  assert.equal(next.getAttribute('aria-disabled'), 'true');
  assert.ok(label.hidden);
  assert.match(list.textContent, /office \/ radio-4.*-93 dBm.*kitchen \/ radio-1.*-88 dBm/);
  list.lastElementChild.click();
  assert.equal(get('wifi-select').value, 'kitchen:radio-1');
  assert.match(get('wifi-survey').textContent, /-88 dBm/);
  assert.equal(requests.length, 1);
  get('tab-overview').click();
  list.lastElementChild.focus();
  sources.reverse();
  await refresh();
  assert.equal(root.activeElement, list.firstElementChild);
  assert.equal(root.activeElement.dataset.observer, 'kitchen:radio-1');
  assert.equal(range.textContent, 'Interfaces 1–3 of 5');
  next.click();
  assert.equal(label.textContent, 'Source · office');
  back.focus();
  a.interfaces.splice(1);
  await refresh();
  assert.ok(pages.hidden && label.hidden);
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(range.textContent, '');
  assert.match(list.textContent, /kitchen \/ radio-1.*office \/ radio-1/);
  a.interfaces.push(radio('radio-2', -90), radio('radio-3', -87));
  await refresh();
  next.click();
  assert.equal(range.textContent, 'Interface 4 of 4');
  assert.match(list.textContent, /office \/ radio-3.*-87 dBm/);
  setViewer({id:'guest', is_admin:false});
  await tick();
  back.click();
  assert.ok(pages.hidden);
  assert.equal(range.textContent + list.textContent + label.textContent, '');
});

test('noise-only preview keeps measured values, adapter identity and focus through changes', async t => {
  const iface = (name, noise_dbm, frequency_mhz = 915.005) => ({
    name, state: 'waiting', channels: [], survey: [{ frequency_mhz, noise_dbm }],
  });
  const a = iface('first', -127);
  const b = iface('<b>second</b>', 0);
  const source = { id: 'relay', state: 'waiting', interfaces: [
    iface('bad', -128), iface('missing', null), iface('wrong', -92, 0), a, b,
    iface('third', -85), iface('fourth', -96),
  ] };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const get = id => root.getElementById(id);
  const preview = get('noise-preview');
  const buttons = () => [...get('noise-list').children];
  const refresh = async () => { get('refresh').click(); await tick(); };
  assert.equal(preview.hidden, false);
  assert.equal(buttons().length, 3);
  assert.equal(preview.querySelector('meter, b'), null);
  assert.equal(get('overview-noise-range').textContent, 'Interfaces 1–3 of 4');
  assert.equal(get('noise-source').textContent, 'Source · relay');
  assert.equal(get('noise-source').hidden, false);
  assert.doesNotMatch(buttons()[0].textContent, /relay/);
  assert.match(buttons()[0].getAttribute('aria-label'), /relay \/ first/);
  assert.match(buttons()[0].textContent, /first.*915[.,]005 MHz.*-127 dBm/);
  assert.match(buttons()[1].textContent, /second.*0 dBm/);
  assert.equal(get('measure-power').textContent, 'No report');
  const focused = buttons()[1];
  focused.focus();
  b.survey[0].noise_dbm = -88.25;
  await refresh();
  assert.equal(root.activeElement, focused);
  assert.match(focused.textContent, /-88[.,]25 dBm/);
  source.interfaces = [b, a];
  await refresh();
  assert.equal(root.activeElement, buttons()[0]);
  buttons()[0].click();
  assert.equal(root.activeElement.id, 'wifi-title');
  assert.equal(get('wifi-select').value, 'relay:' + b.name);
  assert.match(get('wifi-survey').textContent, /-88[.,]25 dBm/);
  get('tab-overview').click();
  buttons()[0].focus();
  source.state = 'stale';
  await refresh();
  assert.equal(root.activeElement.id, 'go-sources');
  assert.ok(preview.hidden);
  assert.equal(buttons().length, 0);
  assert.doesNotMatch(preview.textContent, /relay|dBm/);
  source.state = 'waiting';
  b.survey[0].noise_dbm = -1e-8;
  await refresh();
  assert.match(buttons()[0].textContent, />-0[.,]000001 dBm/);
  a.survey[0].busy_pct = 0;
  await refresh();
  assert.ok(preview.hidden);
  assert.equal(get('overview-wifi-plot').dataset.kind, 'busy');
  assert.equal(get('overview-wifi-plot').querySelector('meter').value, 0);
});

function measurementSource(id, reading) {
  return { id, state: 'waiting', measured_at: empty.at, interfaces: [
    { name: 'radio-1', state: 'waiting', channels: [], survey: [reading] },
  ] };
}

test('Overview measurements keep sensor, access point, link and scanner readings independently reachable', async t => {
  const timers = controlTimers(t);
  const sensor = dbReport(2, 0);
  const scanner = { kind:'ble_scanner', scope:'ha', basis:'check', source:'BLE scanner 1',
    state:'reported', selected_age_s:2, selected_dbm:-55, cached_tx_dbm:4 };
  const link = { id:'radio-2', state:'reported', link_revision:3, signal_dbm:-70, ack_avg_dbm:-75 };
  const radio = structuredClone(live.wifi_sources[0]);
  radio.id = 'loft';
  const data = { ...empty, wifi_sources:[radio], wifi_link:{state:'checked',checked_at:empty.at,links:[link]},
    ble:{state:'fresh',count:1,scanners:1}, receiver_paths:pathView(sensor,scanner) };
  const { root, requests, setViewer } = mount(t, () => data);
  await tick();
  const get = id => root.getElementById(id);
  const action = key => get('measure-' + key).querySelector('button');
  const visible = () => [...get('measurements').querySelectorAll('div:not([hidden]) > dd')].map(dd => dd.textContent);
  assert.deepEqual(visible(), ['23.2%', '-95 dBm', '0 dB', '-60 dBm', '-70 dBm', '-55 dBm', 'No report']);
  const buttons = ['signal', 'channel', 'link', 'scanner'].map(action);
  assert.match(buttons[0].getAttribute('aria-label'), /Relative level, 0 dB, HA signal 2/);
  assert.match(buttons[1].getAttribute('aria-label'), /Median access point signal, -60 dBm, loft \/ wifi0.*2,412 MHz/);
  assert.match(buttons[2].getAttribute('aria-label'), /Wi-Fi link signal.*Last packet.*-70 dBm.*radio-2/);
  assert.equal(get('measure-link-label').textContent, 'Wi-Fi link signal Last packet');
  assert.equal(get('measure-link-stat').textContent, 'Last packet');
  assert.match(buttons[3].getAttribute('aria-label'), /Bluetooth scanner signal, -55 dBm, BLE scanner 1/);
  for (const [i, id] of ['paths-table', 'wifi-title', 'wifi-link-table', 'paths-table'].entries()) {
    buttons[i].click();
    assert.ok(get('page-overview').hidden);
    if (i === 0) assert.equal(root.activeElement.dataset.currentSignal, sensor.source);
    else assert.equal(root.activeElement, get(id));
    if (i === 1) assert.equal(get('wifi-select').value, 'loft:wifi0');
    if (i === 2) assert.match(root.querySelector('[data-link-signal]').textContent, /Last packet -70 dBm/);
    if (i === 3) assert.match(root.querySelector('[data-scanner-signal]').textContent, /BLE scanner 1.*-55 dBm/);
    root.activeElement.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key:'Escape', bubbles:true }));
    assert.ok(!get('page-overview').hidden, 'Escape from ' + id);
    assert.equal(root.activeElement, buttons[i]);
  }
  assert.equal(requests.length, 1);
  buttons[2].focus();
  scanner.state = 'partial';
  sensor.state = 'stale';
  radio.state = 'stale';
  link.signal_dbm = -73;
  await timers.advance(1);
  assert.deepEqual(visible(), ['-73 dBm']);
  assert.equal(root.activeElement, buttons[2]);
  for (const button of [buttons[0], buttons[1], buttons[3]]) {
    assert.ok(!button.isConnected);
    button.click();
    assert.ok(!get('page-overview').hidden);
  }
  assert.doesNotMatch(get('measurements').textContent, /scanner 1|loft|HA signal 2|-55 dBm|-60 dBm/);
  assert.doesNotMatch(get('measurement-note').textContent, /signal strength/);
  delete link.signal_dbm;
  await timers.advance(1);
  assert.deepEqual(visible(), ['-75 dBm']);
  assert.match(action('link').getAttribute('aria-label'), /Average ACK/);
  assert.equal(root.activeElement, get('go-sources'));
  buttons[2].click();
  assert.ok(!get('page-overview').hidden);
  setViewer({id:'limited',is_admin:false});
  assert.doesNotMatch(get('measurements').textContent, /radio-2|dBm/);
  assert.deepEqual(visible(), Array(4).fill('Unavailable'));
});

test('Overview scanner shortcut restores a displaced search before returning and rejects a replaced scanner', async t => {
  const timers = controlTimers(t);
  const scanner = { kind:'ble_scanner', scope:'ha', basis:'check', state:'reported', source:'BLE scanner 1',
    selected_age_s:2, selected_dbm:-55 };
  const ble = {state:'fresh',count:1,scanners:1,scanner_revision:'1111111111111111'};
  const { root } = mount(t, () => ({ ...empty, ble, receiver_paths:pathView(scanner,signalPair(1,-62,-68)) }));
  const get = id => root.getElementById(id);
  const escape = () => root.activeElement.dispatchEvent(new dom.window.KeyboardEvent('keydown',
    {key:'Escape', bubbles:true, cancelable:true}));
  await tick();
  get('tab-sources').click();
  const field = get('path-filter');
  field.value = 'HA signal 1';
  field.dispatchEvent(new dom.window.Event('input'));
  get('tab-overview').click();
  const origin = get('measure-scanner').querySelector('button');
  origin.click();
  assert.equal(root.activeElement, get('paths-table'));
  assert.equal(field.value, '');
  assert.equal(escape(), false);
  assert.equal(root.activeElement, field);
  assert.equal(field.value, 'HA signal 1');
  assert.ok(!get('page-sources').hidden);
  ble.scanner_revision = '2222222222222222';
  await timers.advance(1);
  assert.ok(!origin.isConnected);
  get('paths-table').focus();
  assert.equal(escape(), false);
  assert.equal(root.activeElement, get('go-sources'));
});

test('Overview access point signal distinguishes frequencies, statistics, and adapter scores', async t => {
  const timers = controlTimers(t);
  const radio = structuredClone(live.wifi_sources[0]);
  const adapter = radio.interfaces[0], channel = adapter.channels[0];
  const { root } = mount(t, () => ({ ...empty, wifi_sources:[radio] }));
  const get = id => root.getElementById(id);
  const button = () => get('measure-channel').querySelector('button');
  await tick();
  const old = button();
  old.focus();
  channel.frequency_mhz = 2412.001;
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.match(button().getAttribute('aria-label'), /2,412\.001 MHz/);
  old.click();
  assert.ok(get('page-sources').hidden);
  const current = button();
  current.focus();
  channel.median_dbm = -58.25;
  await timers.advance(1);
  assert.equal(root.activeElement, current);
  assert.equal(current.textContent, '-58.25 dBm');
  channel.median_dbm = null;
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.match(button().getAttribute('aria-label'), /Strongest access point signal, -56 dBm/);
  channel.strongest_dbm = null;
  channel.relative_signal = { count: 2, median: 0, strongest: 0 };
  await timers.advance(1);
  assert.match(button().getAttribute('aria-label'), /Median adapter score, 0\/100/);
  channel.relative_signal = { count: 1, median: 58, strongest: 58 };
  channel.median_dbm = channel.strongest_dbm = -57;
  await timers.advance(1);
  assert.equal(button().textContent, 'dBm and score');
  adapter.channels.push({ ...channel, frequency_mhz: 2412.002 });
  await timers.advance(1);
  assert.equal(button().textContent, 'By channel');
  assert.doesNotMatch(get('measure-channel-source').textContent, /MHz/);
  assert.equal(get('measure-signal').parentElement.hidden, true);
  adapter.channels.length = 0;
  await timers.advance(1);
  assert.equal(button(), null);
  assert.ok(get('measure-channel').parentElement.hidden);
  assert.match(get('measurement-note').textContent, /signal strength/);
});

test('Overview compact measurements summarize only missing readings and preserve a focused zero', async t => {
  const timers = controlTimers(t);
  const reading = { frequency_mhz: 2412, busy_pct: 0 };
  const data = { ...empty, wifi_sources: [measurementSource('loft', reading)] };
  const { root, setViewer } = mount(t, () => data);
  const list = root.getElementById('measurements');
  const note = root.getElementById('measurement-note');
  const missing = () => Array.from(note.children, label => {
    assert.equal(label.localName, 'span');
    return label.textContent;
  });
  const visible = () => [...list.querySelectorAll('div:not([hidden]) > dd')].map(value => value.textContent);
  await tick();
  assert.ok(!list.hidden && !note.hidden);
  assert.deepEqual(visible(), ['0%']);
  assert.deepEqual(missing(), ['Wi-Fi noise', 'signal strength', 'live RF power']);
  assert.match(note.textContent, /^No current readings for Wi-Fi noise, signal strength,? or live RF power\.$/);
  const first = note.firstElementChild;
  await timers.advance(1);
  assert.equal(note.firstElementChild, first);

  const busy = root.querySelector('#measure-busy button');
  busy.focus();
  reading.noise_dbm = -94;
  await timers.advance(1);
  assert.equal(root.activeElement, busy);
  assert.deepEqual(visible(), ['0%', '-94 dBm']);
  assert.ok(!note.hidden);
  assert.deepEqual(missing(), ['signal strength', 'live RF power']);
  assert.equal(note.textContent, 'No current readings for signal strength or live RF power.');

  data.receiver_paths = pathView(signalPair(1, -62, -68));
  await timers.advance(1);
  assert.deepEqual(visible(), ['0%', '-94 dBm', '-62 dBm', 'No report']);
  assert.ok(note.hidden);
  assert.equal(note.childNodes.length, 0);
  data.feed_enabled = true;
  data.power_sources = live.power_sources;
  await timers.advance(1);
  assert.deepEqual(visible(), ['0%', '-94 dBm', '-62 dBm', 'View spectrum']);
  assert.ok(note.hidden);
  assert.equal(note.childNodes.length, 0);

  data.wifi_sources = [];
  data.power_sources = [];
  await timers.advance(1);
  assert.deepEqual(visible(), ['-62 dBm']);
  assert.ok(!note.hidden);
  assert.deepEqual(missing(), ['Wi-Fi busy time', 'noise', 'live RF power']);
  assert.match(note.textContent, /Wi-Fi busy time, noise,? or live RF power/i);

  Object.assign(data, empty, { receiver_paths: pathView() });
  await timers.advance(1);
  assert.ok(list.hidden && !note.hidden);
  assert.deepEqual(missing(), ['Wi-Fi busy time', 'noise', 'signal strength', 'live RF power']);
  assert.match(note.textContent, /No current readings for Wi-Fi busy time, noise, signal strength,? or live RF power/i);
  setViewer(adminViewer, false);
  await tick();
  assert.ok(!list.hidden && note.hidden);
  assert.equal(note.childNodes.length, 0);
  assert.deepEqual(visible(), Array(4).fill('Unavailable'));
});

test('Overview Wi-Fi measurements name each adapter and operating frequency, including shared sources', async t => {
  const timers = controlTimers(t);
  const local = { frequency_mhz: 2412, busy_pct: 0 };
  const relay = measurementSource('loft', { frequency_mhz: 5180.005, noise_dbm: -94 });
  const data = { ...empty, wifi_sources: [measurementSource('Home Assistant', local), relay] };
  const { root } = mount(t, () => data);
  const cue = key => root.getElementById('measure-' + key).parentElement.querySelector('.measurement-source');
  const check = (key, label) => {
    const source = cue(key);
    assert.ok(source && !source.closest('[hidden]'), 'Visible source for ' + key);
    assert.match(source.textContent, label);
  };
  await tick();
  const home = /Home Assistant \/ radio-1.*2,?412\sMHz/;
  check('busy', home);
  check('noise', /loft \/ radio-1.*5,?180\.005\sMHz/);
  const parts = key => [...cue(key).querySelectorAll('bdi')].map(part => part.textContent);
  assert.deepEqual(parts('noise'), ['loft / radio-1', '(5,180.005 MHz)']);
  assert.equal(root.querySelector('#measure-busy button').textContent, '0%');
  assert.equal(root.querySelector('#measure-noise button').textContent, '-94 dBm');
  relay.state = 'stale';
  local.noise_dbm = -82;
  await timers.advance(1);
  check('busy', home);
  check('noise', home);
  assert.deepEqual(parts('noise'), ['Home Assistant / radio-1', '(2,412 MHz)']);
  delete local.noise_dbm;
  await timers.advance(1);
  assert.ok(!cue('noise')?.textContent);
  check('busy', home);
});

test('Overview adapter comparison keeps simultaneous surveys reachable without a new request', async t => {
  const timers = controlTimers(t);
  const home = measurementSource('Home Assistant', {frequency_mhz:2412, busy_pct:0});
  const loft = measurementSource('loft', {frequency_mhz:5180.005, noise_dbm:-94});
  const reading = {frequency_mhz:5180.006, busy_pct:25, noise_dbm:-87.5};
  const studio = measurementSource('studio', reading);
  const data = {...empty, wifi_sources:[home, loft, studio]};
  const {root, requests, setViewer} = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  assert.equal(get('measure-busy').textContent, '0%');
  assert.equal(get('measure-noise').textContent, '-94 dBm');
  const compare = get('wifi-surveys');
  assert.ok(compare && !compare.hidden, 'The third adapter has no shortcut in Measurements');
  assert.equal(compare.open, false);
  compare.open = true;
  const list = get('wifi-survey-rows');
  const [first, second, third] = list.children;
  assert.equal(first.getAttribute('aria-label'), 'Home Assistant / radio-1, 2,412 MHz, Busy time, 0%, Noise, No report');
  assert.equal(second.getAttribute('aria-label'), 'loft / radio-1, 5,180.005 MHz, Busy time, No report, Noise, -94 dBm');
  assert.deepEqual([...list.querySelectorAll('span.muted')], [first.children[2], second.children[1]]);
  assert.match(third.textContent, /studio \/ radio-1.*5,180.006 MHz.*25%.*-87.5 dBm/);
  third.focus();
  reading.busy_pct = 51;
  data.wifi_sources = [studio, home, loft];
  await timers.advance(1);
  assert.equal(list.firstElementChild, third);
  assert.equal(root.activeElement, third);
  assert.match(third.getAttribute('aria-label'), /Busy time, 51%/);
  const before = requests.length;
  third.firstElementChild.click();
  assert.equal(get('wifi-select').value, 'studio:radio-1');
  assert.equal(root.activeElement, get('wifi-title'));
  const back = () => root.activeElement.dispatchEvent(new dom.window.KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
  back();
  assert.equal(root.activeElement, third);
  assert.equal(requests.length, before);
  reading.frequency_mhz = 5180.007;
  await timers.advance(1);
  assert.equal(root.activeElement, compare.querySelector('summary'));
  third.click();
  assert.ok(get('page-sources').hidden);
  list.firstElementChild.click();
  studio.interfaces[0].interface_revision = 2;
  await timers.advance(1);
  back();
  assert.equal(root.activeElement, get('go-sources'));
  first.focus();
  studio.state = 'stale';
  await timers.advance(1);
  assert.ok(compare.hidden && !compare.open);
  assert.equal(list.childElementCount, 0);
  assert.equal(root.activeElement, get('go-sources'));
  studio.state = 'waiting';
  await timers.advance(1);
  assert.ok(!compare.hidden && !compare.open);
  compare.open = true;
  setViewer(adminViewer, false);
  await tick();
  assert.ok(compare.hidden && !compare.open);
  assert.equal(list.childElementCount, 0);
});

test('Overview adapter comparison keeps channel groups separate and rejects ambiguous aliases', async t => {
  const timers = controlTimers(t);
  const home = measurementSource('Home Assistant', {frequency_mhz:2412, busy_pct:0});
  const loft = measurementSource('loft', {frequency_mhz:2412, busy_pct:101});
  const [radio] = loft.interfaces;
  loft.backend = 'nl80211';
  const data = {...empty, wifi_sources:[home,loft]};
  const {root} = mount(t, () => data);
  await tick();
  const compare = root.getElementById('wifi-surveys');
  assert.ok(compare?.hidden);
  radio.survey = [];
  radio.busy_by_channel = [{frequency_mhz:2412, busy_issue:'baseline'}, {frequency_mhz:2437, busy_issue:'gap'}];
  await timers.advance(1);
  assert.ok(compare.hidden);
  radio.busy_by_channel[1] = {frequency_mhz:2437, active_ms:1000, busy_ms:0};
  radio.noise_by_channel = [{frequency_mhz:2437, noise_dbm:null}, {frequency_mhz:2412, noise_dbm:-90}];
  await timers.advance(1);
  assert.ok(!compare.hidden);
  compare.open = true;
  const button = compare.querySelector('#wifi-survey-rows button:last-child');
  assert.equal(button.getAttribute('aria-label'), 'loft / radio-1, 2 channels, Busy time, By channel, Noise, By channel');
  assert.doesNotMatch(button.textContent, /0%|-90 dBm/);
  button.focus();
  radio.busy_by_channel[1].frequency_mhz = radio.noise_by_channel[0].frequency_mhz = 2462;
  await timers.advance(1);
  assert.equal(root.activeElement, compare.querySelector('summary'));
  loft.interfaces.push({...radio, survey:[], busy_by_channel:undefined, noise_by_channel:undefined});
  await timers.advance(1);
  assert.ok(compare.hidden);
  assert.equal(compare.querySelector('#wifi-survey-rows button'), null);
  assert.ok(compare.querySelector('.wifi-page-tools').hidden);
});

test('Overview Wi-Fi measurements keep focus for new values but never retarget a focused shortcut', async t => {
  const timers = controlTimers(t);
  const reading = { frequency_mhz: 2412, busy_pct: 10 };
  const data = { ...empty, wifi_sources: [measurementSource('loft', reading)] };
  const { root } = mount(t, () => data);
  await tick();
  const busy = root.querySelector('#measure-busy button');
  busy.focus();
  reading.busy_pct = 25;
  await timers.advance(1);
  assert.equal(root.activeElement, busy);
  assert.equal(busy.textContent, '25%');
  data.wifi_sources = [measurementSource('studio', reading)];
  await timers.advance(1);
  assert.equal(root.activeElement, root.getElementById('go-sources'));
  root.querySelector('#measure-busy button').click();
  assert.equal(root.getElementById('wifi-observer').textContent, 'studio / radio-1');
});

test('Overview Wi-Fi measurements restore focus only to shortcuts for the original adapter', async t => {
  const timers = controlTimers(t);
  const reading = { frequency_mhz: 5180, noise_dbm: -90 };
  const data = { ...empty, wifi_sources: [measurementSource('loft', reading)] };
  const { root, requests } = mount(t, () => data);
  await tick();
  const noise = root.querySelector('#measure-noise button');
  const title = root.getElementById('wifi-title');
  const escape = () => title.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  noise.click();
  assert.equal(root.activeElement, title);
  escape();
  assert.equal(root.activeElement, noise);
  noise.click();
  data.wifi_sources = [measurementSource('studio', reading)];
  await timers.advance(1);
  escape();
  assert.equal(root.activeElement, root.getElementById('go-sources'));
  assert.equal(requests.length, 2);
});

test('Overview Wi-Fi measurements distinguish retuning, adapter replacement and by-channel results', async t => {
  const timers = controlTimers(t);
  const local = measurementSource('Home Assistant', {frequency_mhz:2412,noise_dbm:-90});
  local.backend = 'nl80211';
  const [radio] = local.interfaces;
  radio.local_phy = 0;
  radio.interface_revision = 8;
  const {root, requests} = mount(t, () => ({...empty, wifi_sources:[local]}));
  const get = id => root.getElementById(id);
  await tick();
  const noise = () => get('measure-noise').querySelector('button');
  const first = noise();
  first.focus();
  radio.survey[0].frequency_mhz = 5180;
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  first.click();
  assert.ok(get('page-sources').hidden, 'an obsolete shortcut cannot reopen a replaced report');
  noise().focus();
  radio.interface_revision++;
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  noise().focus();
  radio.survey = [];
  radio.noise_by_channel = [{frequency_mhz:2412, noise_dbm:-82},{frequency_mhz:2437,noise_dbm:-88}];
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(noise().textContent, 'By channel');
  assert.equal(get('measure-noise').parentElement.querySelector('.measurement-source').textContent, 'Home Assistant / radio-1');
  assert.equal(requests.length,4);
});

test('Overview measurement actions reject recycled scanner aliases', async t => {
  const timers = controlTimers(t);
  const ble = { state:'fresh', count:1, scanners:1, scanner_revision:'1111111111111111' };
  const scanner = { kind:'ble_scanner', scope:'ha', basis:'check', source:'BLE scanner 1',
    state:'reported', selected_age_s:2, selected_dbm:-55 };
  const data = { ...empty, ble, receiver_paths:pathView(scanner) };
  const { root } = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  const button = get('measure-scanner').querySelector('button');
  assert.equal(get('measure-scanner-source').textContent, scanner.source);
  assert.equal(button.textContent, '-55 dBm');
  button.focus();
  scanner.selected_dbm = -60;
  await timers.advance(1);
  assert.equal(root.activeElement, button);
  assert.equal(button.textContent, '-60 dBm');
  ble.scanner_revision = '2222222222222222';
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.doesNotMatch(root.innerHTML, /1111111111111111|2222222222222222/);
  button.click();
  assert.ok(get('page-sources').hidden);
});

test('Overview measurement actions identify their actual source and expire with it', async t => {
  const timers = controlTimers(t);
  const link = {id:'radio-2',state:'reported',link_revision:3,signal_dbm:-70};
  const data = {...empty,feed_enabled:true,power_sources:[{id:'desk',state:'observing'}],
    wifi_link:{state:'checked',checked_at:empty.at,links:[link]}};
  const {root, setViewer} = mount(t, () => data);
  const get = id => root.getElementById(id);
  const caption = key => get('measure-' + key).parentElement.querySelector('.measurement-source')?.textContent;
  await tick();
  assert.equal(caption('link'), 'radio-2 · Home Assistant');
  assert.equal(caption('power'), 'desk');
  get('measure-link').querySelector('button').focus();
  link.link_revision++;
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  get('measure-power').querySelector('button').focus();
  data.power_sources[0].id = 'attic';
  await timers.advance(1);
  assert.equal(caption('power'), 'attic');
  assert.equal(root.activeElement, get('go-sources'));
  link.state = 'no_metrics';
  data.receiver_paths = pathView({kind:'ha_signal', scope:'ha_entity', state:'reported', basis:'ha_report',
    source:'HA signal 1', signal_dbm:-62, at:empty.at});
  await timers.advance(1);
  assert.equal(caption('signal'),'HA signal 1');
  assert.match(get('wifi-link-rows').textContent,/No readings in this report/);
  setViewer({id:'limited',is_admin:false});
  assert.ok(!caption('signal') && !caption('power'));
});

test('coverage follows actual driver fields across interfaces and drops stale reports', async t => {
  const local = live.wifi_sources[0];
  const iface = { name: 'other', state: 'unavailable', channels: [], survey: [{ frequency_mhz: 2412, busy_pct: 0 }] };
  const source = { ...local, interfaces: [{ ...local.interfaces[0], survey: [] }, iface] };
  const snapshot = { ...live, wifi_sources: [source] };
  const { root } = mount(t, () => snapshot);
  const values = () => Array.from(root.querySelectorAll('#measurements dd'), el => el.textContent).filter(Boolean);
  await tick();
  assert.deepEqual(values(), ['0%', 'No report', '-60 dBm', 'View spectrum']);
  assert.equal(root.getElementById('measurements').hidden, false);
  assert.ok(root.getElementById('measurement-note').hidden);
  assert.ok(!root.getElementById('measure-noise').closest('[hidden]'));
  assert.match(root.querySelector('#measure-busy button').getAttribute('aria-label'), /Wi-Fi busy time, 0%, .*other/);
  root.querySelector('#measure-busy button').click();
  assert.equal(root.querySelector('#wifi-select').value, local.id + ':other');
  assert.equal(root.querySelector('#wifi-observer').textContent, local.id + ' / other');
  assert.match(root.querySelector('#wifi-select').selectedOptions[0].textContent, /^other/);
  assert.equal(root.querySelector('#wifi-busy-meter').value, 0);
  assert.equal(root.activeElement.id, 'wifi-title');
  root.querySelector('#tab-overview').click();
  root.querySelector('#measure-channel button').click();
  assert.equal(root.querySelector('#wifi-select').value, local.id + ':wifi0');
  assert.equal(root.querySelector('#wifi-observer').textContent, local.id + ' / wifi0');
  assert.equal(root.querySelector('#wifi-observer').childElementCount, 0);
  root.querySelector('#tab-overview').click();
  iface.survey[0] = { frequency_mhz: 2412, busy_pct: 101, noise_dbm: -89 };
  snapshot.power_sources = [{ state: 'unknown' }];
  root.querySelector('#refresh').click();
  await tick();
  assert.deepEqual(values(), ['No report', '-89 dBm', '-60 dBm', 'No report']);
  source.state = 'stale';
  root.querySelector('#refresh').click();
  await tick();
  assert.deepEqual(values(), Array(4).fill('No report'));
  assert.ok(root.getElementById('measurements').hidden);
  assert.equal(root.getElementById('measurement-note').hidden, false);
});

test('control frequency limits stay with their links when a survey is unsupported', async t => {
  const iface = {name:'radio-4',state:'waiting',local_phy:17,inventory_matched:true,channels:[],
    survey:[],survey_issue:'not_supported',reported_links:[0,1,3,7,9,10],
    tx_levels:[{link:0,mbm:1250},{link:7,mbm:0}],
    operating_channels:[{link:3,frequency_mhz:5180.005},{link:0,frequency_mhz:5180,width_mhz:'80+80'},
      {link:1,frequency_mhz:5180.006},{link:9,frequency_mhz:5180}],
    channel_centers:[{link:0,centers_mhz:[5210,5530]}]};
  const source = {id:'Home Assistant',state:'waiting',backend:'nl80211',interfaces:[iface]};
  const band = {phy:17,band:'5 GHz',low_khz:5180000,high_khz:5530000,reported:4,disabled:0,
    no_ir:0,radar_required:0,channel_map:[5180000,5180005,5210000,5530000].map(khz => [khz,false,false,false]),
    tx_limits:{count:3,low_mbm:0,high_mbm:2300},psd_limits:{count:2,low_dbm:-6,high_dbm:0},
    power_centers:[[5180000,1750,-6],[5180005,0,0],[5210000,null,null],[5530000,2300,null]]};
  const hardware = {state:'reported',checked_at:empty.at-4,bands:[band]};
  const {root} = mount(t, () => ({...empty,wifi_sources:[source],wifi_hardware:hardware}), {}, false, 'sources');
  const get = id => root.getElementById(id);
  const rows = () => [...get('wifi-tx-levels').children].map(el => el.textContent);
  const refresh = async () => {get('refresh').click(); await tick();};
  await tick();
  const expected = rows();
  assert.equal(expected.length,5);
  const metrics = () => [...get('wifi-tx-levels').children].map(link =>
    [...link.querySelectorAll('dl > div')].map(pair => [pair.querySelector('dt').textContent,pair.querySelector('dd').textContent]));
  const limits = [['Transmit limit','17.5 dBm'],['Power spectral density limit','-6 dBm']];
  const comparison = [
    [['Transmit setting','12.5 dBm'],...limits], [],
    [['Transmit limit','0 dBm'],['Power spectral density limit','0 dBm']],
    [['Transmit setting','0 dBm']], limits,
  ];
  assert.deepEqual(metrics(),comparison);
  assert.match(expected[0],/^Link 0Control frequency 5,180 MHzWidth 80 \+ 80 MHz/);
  assert.doesNotMatch(expected.join(' '),/23 dBm/);
  assert.equal(expected[1],'Link 1Control frequency 5,180.006 MHz');
  assert.equal(get('wifi-tx-levels').children[1].querySelector('dl'),null);
  assert.match(expected[2],/^Link 3Control frequency 5,180.005 MHz/);
  assert.match(expected[3],/^Link 7Transmit setting/);
  assert.match(expected[4],/^Link 9Control frequency 5,180 MHz/);
  assert.match(get('wifi-links-missing').textContent,/Link 10No settings reported/);
  assert.equal(get('wifi-tx-note').textContent,
    'Adapter 17 · Checked 4 s ago. Limits apply at the control frequency. Actual output can vary.');
  assert.match(get('wifi-survey-issue').textContent,/can’t report busy time/);
  for (const id of ['wifi-busy-viz','wifi-noise','wifi-survey-limits']) assert.ok(get(id).hidden);
  assert.equal(get('measure-power').textContent,'No report');
  for (const [object,key,value] of [
    [source,'backend','iw'],[source,'id','relay'],[source,'state','stale'],[iface,'local_phy',9],
    [iface,'inventory_matched',false],[iface,'inventory_matched',undefined],[iface,'inventory_issue','missing_wdev'],
    [hardware,'checked_at',empty.at+1],[iface,'reported_links',[0,1,7,9]],[iface,'reported_links',[0,1,3,7,9,9]],
    [iface,'operating_channels',[...iface.operating_channels,iface.operating_channels[0]]],
    [iface,'survey',null],[iface,'survey',[{}]],[iface,'noise_by_channel',[]],[iface,'airtime_by_channel',null],
  ]) {
    const saved = object[key];
    object[key] = value;
    await refresh();
    assert.doesNotMatch(rows().join(' '),/limit/,key);
    assert.doesNotMatch(get('wifi-tx-note').textContent,/Checked/,key);
    object[key] = saved;
  }
  await refresh();
  assert.deepEqual(rows(),expected);
  assert.deepEqual(metrics(),comparison);
});

test('settings never borrow the surveyed frequency or fall back from an unmatched survey', async t => {
  const iface = {name:'radio-4',state:'waiting',local_phy:17,inventory_matched:true,channels:[],
    survey:[],operating_channels:[{frequency_mhz:5180,width_mhz:80}]};
  const source = {id:'Home Assistant',state:'waiting',backend:'nl80211',interfaces:[iface]};
  const band = {phy:17,band:'5 GHz',low_khz:5180000,high_khz:5180000,reported:1,disabled:0,
    no_ir:0,radar_required:0,channel_map:[[5180000,false,false,false]],tx_limits:{count:1,low_mbm:1750,high_mbm:1750}};
  const hardware = {state:'reported',checked_at:empty.at-4,bands:[band]};
  const {root} = mount(t, () => ({...empty,wifi_sources:[source],wifi_hardware:hardware}), {}, false, 'sources');
  const get = id => root.getElementById(id);
  const refresh = async () => {get('refresh').click(); await tick();};
  await tick();
  assert.equal(get('wifi-tx-title').textContent,'Wi-Fi channel settings');
  assert.equal(get('wifi-tx-levels').querySelector('dt').textContent,'Transmit limit');
  assert.equal(get('wifi-tx-levels').querySelector('dd').textContent,'17.5 dBm');
  assert.ok(get('wifi-survey').hidden);
  iface.survey = [{frequency_mhz:5180.001,noise_dbm:-90}];
  await refresh();
  assert.ok(get('wifi-survey-limits').hidden && !get('wifi-noise').hidden);
  assert.doesNotMatch(get('wifi-tx-levels').textContent,/limit/);
  iface.survey[0].frequency_mhz = 5180;
  await refresh();
  assert.match(get('wifi-survey-limits-values').textContent,/17.5 dBm/);
  assert.doesNotMatch(get('wifi-tx-levels').textContent,/limit/);
  iface.survey = [];
  delete iface.operating_channels;
  await refresh();
  assert.ok(get('wifi-tx').hidden && get('wifi-survey').hidden);
  assert.equal(get('wifi-tx-levels').textContent,'');
  assert.equal(get('wifi-survey-limits-values').textContent,'');
});

test('channel limits match exact in-use centers without borrowing across adapters or gaps', async t => {
  const values = [5180,5180.005,5200,5220,5955];
  const iface = {name:'radio-4',state:'waiting',local_phy:17,inventory_matched:true,channels:[],survey:[],
    noise_by_channel:values.map(frequency_mhz => ({frequency_mhz,noise_dbm:-92})).reverse()};
  const source = {id:'Home Assistant',state:'waiting',backend:'nl80211',interfaces:[iface]};
  const band = {phy:17,band:'5 GHz',low_khz:5180000,high_khz:5220000,reported:4,disabled:1,
    no_ir:0,radar_required:0,channel_map:[5180000,5180005,5200000,5220000].map(khz => [khz,khz === 5200000,false,false]),
    tx_limits:{count:2,low_mbm:0,high_mbm:1750},psd_limits:{count:2,low_dbm:-6,high_dbm:0},
    power_centers:[[5180000,1750,null],[5180005,0,-6],[5220000,null,0]]};
  const single = (phy,khz,power) => ({phy,band:'6 GHz',low_khz:khz,high_khz:khz,reported:1,disabled:0,
    no_ir:0,radar_required:0,channel_map:[[khz,false,false,false]],tx_limits:{count:1,low_mbm:power,high_mbm:power}});
  const other = single(9,5180000,2100);
  const hardware = {state:'reported',checked_at:empty.at-4,bands:[other,band,single(17,5955000,-125)]};
  const {root,setViewer} = mount(t, () => ({...empty,wifi_sources:[source],wifi_hardware:hardware}), {}, false, 'sources');
  const get = id => root.getElementById(id);
  const panel = get('wifi-survey-limits');
  const refresh = async () => {get('refresh').click(); await tick();};
  const rows = () => [...panel.querySelectorAll('tbody tr')].map(tr => [...tr.cells].map(cell => cell.textContent));
  await tick();
  const expected = [
    ['5,180','17.5','Unknown'],['5,180.005','0','-6'],['5,200','Unknown','Unknown'],
    ['5,220','Unknown','0'],['5,955','-1.25','Unknown'],
  ];
  assert.deepEqual(rows(),expected);
  assert.equal(panel.querySelector('table').getAttribute('aria-label'),'Adapter 17 power limits');
  assert.deepEqual([...panel.querySelectorAll('[scope=col]')].map(th => th.textContent),
    ['Frequency MHz','Transmit dBm','Density dBm']);
  assert.equal(panel.querySelectorAll('[scope=row]').length,5);
  assert.ok(get('wifi-survey-limits-values').hidden);
  assert.match(get('wifi-survey-limits-note').textContent,/Checked 4 s ago.*Actual output can vary/);
  assert.equal(get('measure-power').textContent,'No report');
  hardware.bands.push(single(17,5180000,1750));
  await refresh();
  assert.deepEqual(rows(),[['5,180','Unknown','Unknown'], ...expected.slice(1)]);
  hardware.bands.pop();
  band.tx_limits.low_mbm = -1;
  await refresh();
  assert.deepEqual(rows()[1],['5,180.005','Unknown','-6']);
  band.tx_limits.low_mbm = 0;
  iface.local_phy = 9;
  await refresh();
  assert.deepEqual(rows(),expected.map(([f],i) => [f,i ? 'Unknown' : '21']));
  iface.local_phy = 17;
  for (const [object,key,value] of [
    [source,'backend','iw'],[source,'id','relay'],[source,'state','stale'],[iface,'local_phy',undefined],
    [iface,'inventory_matched',undefined],[iface,'inventory_matched',false],[iface,'inventory_issue','missing_wdev'],
    [hardware,'state','stale'],[hardware,'checked_at',empty.at+1],
    [iface,'busy_by_channel',[5180,5200].map(frequency_mhz => ({frequency_mhz,active_ms:20,busy_ms:5}))],
  ]) {
    const saved = object[key];
    object[key] = value;
    await refresh();
    assert.ok(panel.hidden && !panel.textContent.trim() && !panel.querySelector('table'), key);
    object[key] = saved;
    await refresh();
    assert.deepEqual(rows(),expected);
  }
  setViewer({id:'guest',is_admin:false});
  await tick();
  assert.ok(panel.hidden && !panel.textContent.trim() && !panel.querySelector('table'));
});

test('channel limits work with airtime or busy time alone and disappear on ambiguous matches', async t => {
  const iface = {name:'radio-1',state:'unavailable',local_phy:0,inventory_matched:true,channels:[],survey:[],
    airtime_by_channel:[{frequency_mhz:2412,airtime_ms:{active:200,tx:0}},{frequency_mhz:2437}]};
  const source = {id:'Home Assistant',state:'unavailable',backend:'nl80211',interfaces:[iface]};
  const band = {phy:0,band:'2.4 GHz',low_khz:2412000,high_khz:2437000,reported:2,disabled:0,
    no_ir:0,radar_required:0,channel_map:[[2412000,false,false,false],[2437000,false,false,false]],
    tx_limits:{count:2,low_mbm:1000,high_mbm:1500},power_centers:[[2412000,1000,null],[2437000,1500,null]]};
  const hardware = {state:'reported',checked_at:empty.at,bands:[band]};
  const {root} = mount(t, () => ({...empty,wifi_sources:[source],wifi_hardware:hardware}), {}, false, 'sources');
  const get = id => root.getElementById(id);
  const refresh = async () => {get('refresh').click(); await tick();};
  const limits = get('wifi-survey-limits');
  await tick();
  assert.ok(!get('wifi-survey').hidden && !limits.hidden && !get('wifi-airtime').hidden);
  assert.equal(limits.querySelectorAll('tbody td').length,2);
  assert.ok(get('wifi-frequency').hidden);
  iface.inventory_matched = false;
  await refresh();
  assert.ok(get('wifi-survey').hidden && !get('wifi-airtime').hidden);
  iface.inventory_matched = true;
  delete iface.airtime_by_channel;
  iface.busy_by_channel = [2412,2437].map(frequency_mhz => ({frequency_mhz,active_ms:200,busy_ms:0}));
  await refresh();
  assert.equal(limits.querySelectorAll('tbody td').length,2);
  assert.ok(!get('wifi-channel-busy').hidden && get('wifi-airtime').hidden);
  hardware.bands.push({...band});
  await refresh();
  assert.ok(limits.hidden && !get('wifi-channel-busy').hidden);
  hardware.bands.pop();
  delete band.power_centers;
  await refresh();
  assert.ok(limits.hidden && !get('wifi-channel-busy').hidden);
});

test('channel limits keep enabled rows aligned through every four-channel disable mask', async t => {
  const khz = Array.from({length:16}, (_,i) => 915000 + i);
  const iface = {name:'radio-1',state:'waiting',local_phy:1,inventory_matched:true,channels:[],survey:[],
    noise_by_channel:khz.map(value => ({frequency_mhz:value / 1000,noise_dbm:-90})).reverse()};
  const source = {id:'Home Assistant',state:'waiting',backend:'nl80211',interfaces:[iface]};
  const band = {phy:1,band:'Sub-1 GHz',low_khz:khz[0],high_khz:khz.at(-1),reported:16,no_ir:0,radar_required:0};
  const hardware = {state:'reported',checked_at:empty.at,bands:[band]};
  const {root} = mount(t, () => ({...empty,wifi_sources:[source],wifi_hardware:hardware}), {}, false, 'sources');
  await tick();
  for (let mask = 0; mask < 16; mask++) {
    const disabled = i => Boolean(mask & (1 << (i % 4)));
    band.channel_map = khz.map((value,i) => [value,disabled(i),false,false]);
    band.power_centers = khz.flatMap((value,i) => disabled(i) ? [] : [[value,i*100,null]]);
    const count = band.power_centers.length;
    band.disabled = khz.length - count;
    band.tx_limits = count ? {count,low_mbm:band.power_centers[0][1],high_mbm:band.power_centers.at(-1)[1]} : null;
    root.getElementById('refresh').click();
    await tick();
    const cells = root.querySelectorAll('#wifi-survey-limits-table tbody td');
    assert.deepEqual([...cells].map(cell => cell.textContent),
      count ? khz.map((_,i) => disabled(i) ? 'Unknown' : String(i)) : [], 'mask ' + mask);
  }
  assert.equal(root.querySelectorAll('#wifi-channel-noise dd').length,16);
});

test('operating limits follow one native adapter and exact center without borrowing a band range', async t => {
  const reading = {frequency_mhz:5260.001,noise_dbm:-92};
  const iface = {name:'radio-17',state:'waiting',local_phy:0,inventory_matched:true,channels:[],survey:[reading]};
  const source = {id:'Home Assistant',state:'waiting',backend:'nl80211',interfaces:[iface]};
  const band = {phy:0,band:'5 GHz',low_khz:5260000,high_khz:5300000,reported:4,disabled:1,
    no_ir:0,radar_required:0,channel_map:[5260000,5260001,5280000,5300000].map(khz => [khz,khz === 5280000,false,false]),
    tx_limits:{count:2,low_mbm:-125,high_mbm:1700},psd_limits:{count:2,low_dbm:-6,high_dbm:0},
    power_centers:[[5260000,1700,null],[5260001,-125,-6],[5300000,null,0]]};
  const single = {phy:8,band:'5 GHz',low_khz:5260001,high_khz:5260001,reported:1,disabled:0,
    no_ir:0,radar_required:0,channel_map:[[5260001,false,false,false]],tx_limits:{count:1,low_mbm:0,high_mbm:0}};
  const hardware = {state:'reported',checked_at:empty.at-4,bands:[band,single]};
  const {root} = mount(t, () => ({...empty,wifi_sources:[source],wifi_hardware:hardware}), {}, false, 'sources');
  await tick();
  const panel = root.getElementById('wifi-survey-limits');
  const rows = () => [...panel.querySelectorAll('dl > div')].map(row => [...row.children].map(cell => cell.textContent));
  const refresh = async () => {
    root.getElementById('refresh').click();
    await tick();
  };
  const hidden = async () => {
    await refresh();
    assert.ok(panel.hidden);
    assert.equal(panel.textContent.trim(),'');
  };
  assert.match(panel.textContent,/Adapter 0 power limits/);
  assert.match(panel.textContent,/Checked 4 s ago/);
  assert.deepEqual(rows(),[['Transmit','-1.25 dBm'],['Power spectral density','-6 dBm']]);
  reading.frequency_mhz = 5260;
  await refresh();
  assert.deepEqual(rows(),[['Transmit','17 dBm']]);
  reading.frequency_mhz = 5300;
  await refresh();
  assert.deepEqual(rows(),[['Power spectral density','0 dBm']]);
  for (const frequency of [5260.002,5280,5260.0001]) {
    reading.frequency_mhz = frequency;
    await hidden();
  }
  reading.frequency_mhz = 5260.001;
  iface.local_phy = 8;
  await refresh();
  assert.match(panel.textContent,/Adapter 8 power limits/);
  assert.deepEqual(rows(),[['Transmit','0 dBm']]);
  single.tx_limits.high_mbm = 100;
  await hidden();
  iface.local_phy = 0;
  hardware.bands.push({...band});
  await hidden();
  hardware.bands.pop();
  band.tx_limits.low_mbm = -124;
  await refresh();
  assert.deepEqual(rows(),[['Power spectral density','-6 dBm']]);
  for (const [object,key,value] of [
    [source,'backend','iw'],[source,'id','relay'],[source,'state','stale'],[iface,'local_phy',undefined],
    [iface,'inventory_matched',undefined],[iface,'inventory_matched',false],[iface,'inventory_matched',1],
    [hardware,'state','stale'],[hardware,'checked_at',empty.at+1],[band,'channel_map',undefined],
    [band,'power_centers',undefined],[iface,'survey',[]],
  ]) {
    const saved = object[key];
    object[key] = value;
    await hidden();
    object[key] = saved;
    await refresh();
    assert.ok(!panel.hidden);
  }
  assert.equal(root.getElementById('wifi-noise-value').textContent,'-92 dBm');
});

test('Channel details follow partial readings and clear when the frequency cannot be trusted', async t => {
  const iface = { name: 'adapter', state: 'unavailable', channels: [], survey: [] };
  const source = { id: 'relay', state: 'unavailable', interfaces: [iface] };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const get = id => root.getElementById('wifi-' + id);
  const show = async fields => {
    iface.survey = [{ frequency_mhz: 2412, ...fields }];
    root.querySelector('#refresh').click();
    await tick();
  };
  const busy = { busy_pct: 25, busy_ms: 1, active_ms: 4 };
  const meter = get('busy-meter');
  await show(busy);
  assert.equal(get('survey').textContent.match(/%/g).length, 1);
  assert.equal(meter.getAttribute('aria-labelledby'), 'wifi-frequency wifi-busy-label');
  assert.equal(get('busy-label').textContent, 'Busy time');
  assert.match(root.getElementById('signal-detail').textContent, /sensed activity/);
  assert.equal(get('noise').hidden, true);
  await show({ noise_dbm: -90 });
  assert.equal(get('noise-value').textContent, '-90 dBm');
  assert.match(root.getElementById('signal-detail').textContent, /background noise/);
  assert.equal(meter.value, 0);
  assert.equal(meter.hasAttribute('aria-valuetext'), false);
  assert.doesNotMatch(get('survey').textContent, /%|ms active/);
  for (const frequency_mhz of [null, 99, 2412.0001, 100001, '2412']) {
    await show({ ...busy, frequency_mhz, noise_dbm: -90 });
    assert.equal(get('survey').hidden, true);
    assert.equal(get('survey').textContent.trim(), '');
    assert.equal(get('busy-viz').hidden, true);
    assert.equal(get('airtime').hidden, true);
  }
  await show({ busy_pct: 0 });
  assert.equal(get('busy-value').textContent, '0%');
  assert.equal(get('interval').hidden, true);
  source.state = 'stale';
  await show(busy);
  assert.equal(get('survey').textContent.trim(), '');
  assert.equal(meter.hasAttribute('aria-valuetext'), false);
});

test('Wi-Fi survey keeps exact busy durations and distinguishes rounded endpoints', async t => {
  const iface = { name: 'adapter', state: 'waiting', channels: [], survey: [] };
  const source = { id: 'relay', state: 'waiting', interfaces: [iface] };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const show = async fields => {
    iface.survey = [{ frequency_mhz: 2412, ...fields }];
    root.querySelector('#refresh').click();
    await tick();
  };
  const meter = root.querySelector('#wifi-busy-meter');
  for (const [busy_ms, label] of [[1, '0.01%'], [9999, '99.99%'], [0, '0%'], [10000, '100%']]) {
    const busy_pct = busy_ms / 100;
    await show({ busy_pct, busy_ms, active_ms: 10000 });
    assert.equal(meter.value, busy_pct);
    assert.equal(root.querySelector('#wifi-busy-value').textContent.replace(',', '.'), label);
    assert.equal(root.querySelector('#overview-wifi-plot meter').value, busy_pct);
    assert.ok(root.querySelector('#overview-wifi-plot').textContent.replace(',', '.').includes(label));
    const amount = busy_ms < 1000 ? busy_ms + ' ms' : busy_ms / 1000 + ' s';
    const interval = amount + ' busy out of 10 s';
    for (const item of [meter, root.querySelector('#overview-wifi-plot meter')]) {
      assert.ok(item.getAttribute('aria-valuetext').replaceAll(',', '.').includes(interval + ' on this channel'));
    }
    assert.equal(root.querySelector('#wifi-interval').textContent.replace(',', '.'), interval);
  }
  for (const [busy_pct, label] of [[1e-8, '<0.001%'], [99.999999, '>99.999%'], [100/3, '33.333%']]) {
    await show({ busy_pct });
    assert.equal(root.querySelector('#wifi-busy-value').textContent.replace(',', '.'), label);
    assert.doesNotMatch(meter.getAttribute('aria-valuetext'), /ms/);
  }
  await show({ busy_pct: 0, busy_ms: 1, active_ms: 10000, noise_dbm: -89 });
  assert.equal(root.querySelector('#wifi-busy-viz').hidden, true);
  assert.equal(meter.hasAttribute('aria-valuetext'), false);
  assert.match(root.querySelector('#wifi-survey').textContent, /No busy time reported[\s\S]*-89/);
});

test('expired Wi-Fi sources stay distinct from removed interfaces and healthy caches', async t => {
  const { poll } = controlTimers(t);
  const local = { ...live.wifi_sources[0], id: 'Home Assistant' };
  const relay = { ...local, id: 'studio', backend: 'nl80211', measured_at: empty.at - 60 };
  const stale = { ...relay, state: 'stale', count: null, interfaces: [] };
  const legacy = { ...stale, id: 'older', interfaces: [local.interfaces[0], { ...local.interfaces[0], name: 'wifi1' }] };
  let sources = [local, relay];
  const { root, dom, requests } = mount(t, () => ({ ...empty, wifi_sources: sources }), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const select = get('wifi-select');
  const refresh = async list => { sources = list; poll(); await tick(); };
  select.value = 'studio:wifi0';
  select.dispatchEvent(new dom.window.Event('change'));
  select.focus();
  await refresh([local, stale, legacy]);
  assert.equal(root.activeElement, select);
  assert.equal(select.value, 'studio');
  assert.match(get('wifi-observer').textContent, /studio.*Stale/);
  assert.match(get('wifi-empty').textContent, /Last report.*\d{2}:\d{2}:\d{2}\.\d{3}.*GMT/);
  assert.ok(get('wifi-channel-viz').hidden && get('wifi-busy-viz').hidden);
  assert.equal(get('overview-wifi').textContent, '2 saved Wi-Fi results');
  const link = get('wifi-stale-link');
  assert.equal(link.textContent, 'Check 2 stale sources');
  assert.ok(get('wifi-cache-link').hidden);
  await refresh([local, { ...relay, interfaces: [{ ...relay.interfaces[0], name: 'wifi1' }] }]);
  assert.equal(select.value, '');
  assert.match(get('wifi-observer').textContent, /unavailable/);
  await refresh([local, relay]);
  assert.equal(select.value, 'studio:wifi0');
  get('tab-overview').click();
  await refresh([local, stale]);
  assert.equal(link.textContent, 'Check 1 stale source');
  const count = requests.length;
  link.click();
  assert.equal(root.activeElement.id, 'wifi-title');
  assert.equal(select.value, 'studio');
  assert.equal(requests.length, count);
  await refresh([local, relay]);
  assert.equal(select.value, 'studio:wifi0');
  assert.equal(get('wifi-table').hidden, false);
  get('tab-overview').click();
  await refresh([local, stale]);
  link.focus();
  await refresh([local]);
  assert.equal(root.activeElement.id, 'go-sources');
  assert.ok(link.hidden);
  assert.equal(link.dataset.observer, '');
  assert.doesNotMatch(get('wifi-empty').textContent, /Last report/);
});

test('a source returning with several interfaces requires a choice and never claims an unknown time', async t => {
  const { poll } = controlTimers(t);
  const local = { ...live.wifi_sources[0], id: 'Home Assistant' };
  const stale = { id: 'studio', state: 'stale', count: null, interfaces: [] };
  let report = stale;
  const { root, dom } = mount(t, () => ({ ...empty, wifi_sources: [local, report] }));
  await tick();
  const get = id => root.getElementById(id);
  get('wifi-stale-link').click();
  const select = get('wifi-select');
  for (const measured_at of [undefined, null, NaN, 1e15]) {
    report = { ...stale, measured_at };
    poll();
    await tick();
    assert.doesNotMatch(get('wifi-empty').textContent, /Last report|UTC|unknown|NaN/i);
  }
  report = { ...local, id: 'studio', interfaces: [
    local.interfaces[0], { ...local.interfaces[0], name: 'wifi1' },
  ] };
  poll();
  await tick();
  assert.equal(select.value, '');
  assert.match(get('wifi-observer').textContent, /Select an interface for studio/);
  assert.match(get('wifi-empty').textContent, /several interfaces/);
  assert.ok(get('wifi-table').hidden);
  select.value = 'studio:wifi1';
  select.dispatchEvent(new dom.window.Event('change'));
  assert.equal(get('wifi-observer').textContent, 'studio / wifi1');
  assert.equal(get('wifi-table').hidden, false);
});

test('a partial Wi-Fi report keeps the exact pin separate from a removed interface', async t => {
  const local = { ...live.wifi_sources[0], id: 'relay' };
  const make = name => ({ name, state: 'waiting', channels: [], survey: [] });
  const selected = { ...local.interfaces[0], name: 'wifi0', survey: [{ frequency_mhz: 5180, noise_dbm: -92 }] };
  const relay = { ...local, id: 'relay-west', interface_total: 6,
    interfaces: [selected, make('wifi1'), make('wifi2'), make('wifi3')] };
  const { root, dom, setViewer } = mount(t, () => ({ ...empty, wifi_sources: [local, relay] }), {}, false, 'sources');
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  const select = get('wifi-select');
  select.value = 'relay-west:wifi0';
  select.dispatchEvent(new dom.window.Event('change'));
  select.focus();
  relay.interfaces[0] = make('wifi4');
  await refresh();
  assert.equal(get('wifi-observer').textContent, 'relay-west / wifi0 isn’t in this update.');
  assert.match(get('wifi-method').textContent, /4 of 6 interfaces for relay-west/);
  assert.match(get('wifi-empty').textContent, /if this interface appears again/);
  assert.equal(select.value, '');
  assert.equal(root.activeElement, select);
  assert.ok(get('wifi-table').hidden && get('wifi-survey').hidden);
  assert.equal(get('wifi-noise-value').textContent, '');
  for (const total of [undefined, 4, '6']) {
    relay.interface_total = total;
    await refresh();
    assert.equal(get('wifi-observer').textContent, 'Selected source unavailable');
    assert.ok(get('wifi-method').hidden);
  }
  relay.interface_total = 6;
  relay.interfaces[2] = selected;
  await refresh();
  assert.equal(select.value, 'relay-west:wifi0');
  assert.equal(get('wifi-noise-value').textContent, '-92 dBm');
  relay.interfaces[2] = make('wifi5');
  await refresh();
  setViewer({ id: 'other', is_admin: true });
  await tick();
  assert.equal(select.value, 'relay:wifi0');
  assert.doesNotMatch(get('wifi-method').textContent, /relay-west/);
});

test('a missing Wi-Fi selection never borrows another observer’s readings', async t => {
  const { poll } = controlTimers(t);
  const local = { ...live.wifi_sources[0], id: 'Home Assistant' };
  const relay = { ...local, id: 'relay', backend: 'nl80211', interfaces: [{
    ...local.interfaces[0], radio_times_ms: { elapsed: 1000, tx: 50 },
    survey: [{ frequency_mhz: 5180, busy_pct: 12, airtime_ms: { active: 500, rx: 100 } }],
  }] };
  let sources = [local, relay];
  const { root, dom, requests, setViewer } = mount(t, () => ({ ...empty, wifi_sources: sources }), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const select = get('wifi-select');
  const choose = value => {
    select.value = value;
    select.dispatchEvent(new dom.window.Event('change'));
  };
  const refresh = async list => { sources = list; poll(); await tick(); };
  choose('relay:wifi0');
  select.focus();
  assert.equal(get('wifi-radio').hidden, false);
  await refresh([local]);
  assert.equal(select.value, '');
  assert.equal(select.selectedOptions[0].disabled, true);
  assert.equal(get('wifi-control').hidden, false);
  assert.equal(root.activeElement, select);
  assert.equal(get('wifi-observer').getAttribute('role'), 'status');
  assert.match(get('wifi-observer').textContent, /unavailable/i);
  assert.match(get('wifi-empty').textContent, /Choose another source/);
  assert.doesNotMatch(select.textContent, /relay/);
  for (const id of ['wifi-table', 'wifi-channel-viz', 'wifi-busy-viz', 'wifi-method', 'wifi-survey', 'wifi-airtime', 'wifi-radio']) {
    assert.ok(get(id).hidden, id);
  }
  for (const id of ['wifi-rows', 'wifi-airtime-bars', 'wifi-radio-bars', 'wifi-channel-bars']) {
    assert.equal(get(id).childElementCount, 0, id);
  }
  assert.match(get('overview-wifi-plot').textContent, /Home Assistant/);
  await refresh([relay, local]);
  assert.equal(select.value, 'relay:wifi0');
  assert.equal(get('wifi-radio').hidden, false);
  assert.equal(get('wifi-empty').hidden, true);
  await refresh([local]);
  const count = requests.length;
  choose('Home Assistant:wifi0');
  assert.equal(get('wifi-control').hidden, true);
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(requests.length, count);
  await refresh([relay, local]);
  assert.equal(select.value, 'Home Assistant:wifi0');
  assert.equal(get('wifi-radio').hidden, true);
  await refresh([relay]);
  setViewer({ id: 'new-viewer', is_admin: true });
  await tick();
  assert.equal(select.value, 'relay:wifi0');
  assert.equal(get('wifi-observer').textContent, 'relay / wifi0');
});

test('a partial inventory keeps confirmed interfaces reachable without borrowing radio data', async t => {
  const timers = controlTimers(t);
  const iface = (name, local_phy) => ({name, local_phy, state:'waiting', inventory_matched:true,
    local_radio_mask:1, channels:[], survey:[{frequency_mhz:5180,noise_dbm:-90,busy_pct:null}]});
  const first = iface('wifi1',0), other = iface('wifi2',8), sibling = iface('wifi3',0);
  const local = {id:'Home Assistant', backend:'nl80211', state:'waiting', interfaces:[first,other,sibling]};
  const unit = phy => ({phy,index:0,ranges_khz:[]});
  const hardware = {state:'reported',checked_at:empty.at-4,physical_radios:[unit(0)],
    bands:[{phy:0,band:'5 GHz',low_khz:5180000,high_khz:5180000,reported:1,disabled:0,
      no_ir:0,radar_required:0,tx_limits:{count:1,low_mbm:1700,high_mbm:1700},
      channel_map:[[5180000,false,false,false]]}]};
  const {root,dom,requests} = mount(t, () => ({...empty,wifi_sources:[local],wifi_hardware:hardware}), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById('wifi-' + id);
  const select = get('select');
  const list = get('interface-list');
  const [a,b,c] = list.children;
  assert.equal(list.children.length,3);
  assert.ok(!get('survey-limits').hidden);
  assert.match(get('survey-limits-values').textContent,/17 dBm/);
  assert.match(a.textContent,/wifi1 · Adapter 0.*Allowed on Radio 0/);
  assert.match(c.textContent,/wifi3 · Adapter 0/);
  assert.match(b.getAttribute('aria-label'),/wifi2 · Adapter 8.*No adapter details/);
  assert.match(get('hardware-status').textContent,/checked local adapters/);
  assert.deepEqual([...select.options].map(row => row.parentElement.label),['Adapter 0','Adapter 0','Adapter 8']);
  const before = requests.length;
  b.click();
  assert.equal(requests.length,before);
  assert.equal(root.activeElement,get('title'));
  assert.equal(select.value,'Home Assistant:wifi2');
  assert.match(get('noise-value').textContent,/90/);
  assert.match(get('match-note').textContent,/no details for Adapter 8/);
  assert.ok(get('view-phy').hidden && get('allowed').hidden && get('survey-limits').hidden);
  assert.deepEqual([...get('phy-filter').options].map(option => option.value),['','0']);
  b.focus();
  const option = select.selectedOptions[0];
  hardware.physical_radios.push(unit(8));
  await timers.advance(1);
  assert.equal(root.activeElement,b);
  assert.equal(select.selectedOptions[0],option);
  assert.match(b.textContent,/Allowed on Radio 0/);
  assert.equal(get('view-phy').textContent,'View Adapter 8');
  assert.ok(get('match-note').hidden && get('survey-limits').hidden);
  hardware.physical_radios.pop();
  await timers.advance(1);
  assert.equal(root.activeElement,b);
  assert.match(b.textContent,/No adapter details/);
  assert.ok(get('allowed').hidden);
  hardware.physical_radios.push(unit(10));
  await timers.advance(1);
  assert.ok(!get('phy-control').hidden);
  get('phy-filter').focus();
  get('phy-filter').value = '0';
  get('phy-filter').dispatchEvent(new dom.window.Event('change'));
  assert.equal(list.children.length,2);
  assert.doesNotMatch(list.textContent,/wifi2/);
  get('phy-filter').value = '';
  get('phy-filter').dispatchEvent(new dom.window.Event('change'));
  list.children[1].focus();
  other.inventory_matched = false;
  await timers.advance(1);
  assert.equal(root.activeElement,get('hardware-title'));
  assert.equal(list.children.length,2);
  assert.match(get('interface-note').textContent,/One local interface/);
  delete other.inventory_matched;
  await timers.advance(1);
  assert.equal(list.children.length,2);
  assert.ok(get('interface-note').hidden);
});

test('a current interface list groups siblings without an inventory and keeps relays separate', async t => {
  const timers = controlTimers(t);
  const iface = (name, local_phy) => ({name, local_phy, state:'waiting', inventory_matched:false, channels:[]});
  const first = iface('wifi1',0), other = iface('wifi2',8), sibling = iface('wifi3',0);
  const local = {id:'Home Assistant', backend:'iw', state:'waiting', interfaces:[first,other,sibling]};
  const relay = {...local, id:'office', interfaces:[iface('wifi3',0)]};
  const data = {...empty, wifi_sources:[local,relay], wifi_hardware:{state:'unavailable',bands:[]}};
  const {root,dom,requests} = mount(t, () => data, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById('wifi-' + id);
  const select = get('select');
  const groups = () => [...select.querySelectorAll('optgroup')].map(group => group.label);
  assert.deepEqual(groups(),['Home Assistant · Adapter 0','Home Assistant · Adapter 8','office']);
  assert.deepEqual([...select.options].map(row => row.value),
    ['Home Assistant:wifi1','Home Assistant:wifi3','Home Assistant:wifi2','office:wifi3']);
  const before = requests.length;
  select.focus();
  select.value = 'Home Assistant:wifi3';
  select.dispatchEvent(new dom.window.Event('change'));
  assert.equal(requests.length,before);
  assert.equal(get('observer').textContent,'Home Assistant / Adapter 0 / wifi3');
  assert.ok(get('view-phy').hidden && get('interfaces').hidden);
  const pinned = select.selectedOptions[0];
  await timers.advance(1);
  assert.equal(select.selectedOptions[0],pinned);
  sibling.local_phy = 8;
  await timers.advance(1);
  assert.equal(select.value,'Home Assistant:wifi3');
  assert.equal(get('observer').textContent,'Home Assistant / Adapter 8 / wifi3');
  assert.equal(root.activeElement,select);
  data.wifi_hardware = {state:'reported',bands:[],antennas:[{phy:8,available_rx:1}]};
  sibling.inventory_issue = 'incomplete_identity';
  await timers.advance(1);
  assert.deepEqual(groups(),['Home Assistant','office']);
  assert.ok(get('view-phy').hidden);
  assert.match(get('match-note').textContent,/both IDs/);
  delete sibling.inventory_issue;
  sibling.inventory_matched = true;
  await timers.advance(1);
  assert.equal(get('view-phy').textContent,'View Adapter 8');
  assert.ok(get('match-note').hidden);
  data.wifi_hardware = undefined;
  data.wifi_sources = [local];
  local.backend = 'nl80211';
  await timers.advance(1);
  assert.deepEqual(groups(),['Adapter 0','Adapter 8']);
  assert.ok(get('view-phy').hidden);
  local.state = 'stale';
  await timers.advance(1);
  assert.deepEqual(groups(),[]);
  assert.doesNotMatch(get('observer').textContent,/Adapter/);
});

test('Wi-Fi choices omit a shared source only while its name is visible above the menu', async t => {
  const { poll } = controlTimers(t);
  const local = { ...live.wifi_sources[0], id: 'Home Assistant' };
  const channel = local.interfaces[0];
  const timing = { name: 'wifi1', state: 'waiting', channels: [], radio_times_ms: { elapsed: 500, rx: 120 } };
  const combined = { ...local, backend: 'nl80211', interfaces: [channel, timing] };
  let sources = [combined];
  const { root, dom } = mount(t, () => ({ ...empty, wifi_sources: sources }), {}, false, 'sources');
  await tick();
  const select = root.getElementById('wifi-select');
  const choices = () => [...select.options].map(option => option.text);
  const refresh = async list => { sources = list; poll(); await tick(); };
  assert.deepEqual(choices(), ['wifi0 · Channels', 'wifi1 · Timing']);
  select.value = 'Home Assistant:wifi1';
  select.dispatchEvent(new dom.window.Event('change'));
  select.focus();
  await refresh([combined, { ...local, id: 'relay' }]);
  assert.deepEqual(choices(), ['wifi0 · Channels', 'wifi1 · Timing', 'wifi0 · Channels']);
  assert.deepEqual([...select.querySelectorAll('optgroup')].map(group => group.label), ['Home Assistant', 'relay']);
  assert.deepEqual([...select.options].map(option => option.parentElement.label), ['Home Assistant', 'Home Assistant', 'relay']);
  const pinned = select.selectedOptions[0];
  await refresh([combined, { ...local, id: 'relay' }]);
  assert.equal(select.selectedOptions[0], pinned);
  assert.equal(select.value, 'Home Assistant:wifi1');
  assert.equal(root.activeElement, select);
  await refresh([{ ...local, interfaces: [channel, { ...channel, name: 'wifi2' }] }]);
  assert.deepEqual(choices(), ['Choose a source', 'wifi0 · Channels', 'wifi2 · Channels']);
  assert.equal(select.options[0].parentElement, select);
  assert.equal(select.options[1].parentElement.label, 'Home Assistant');
  await refresh([combined]);
  assert.equal(select.value, 'Home Assistant:wifi1');
  assert.equal(root.getElementById('wifi-observer').textContent, 'Home Assistant / wifi1');
  assert.deepEqual(choices(), ['wifi0 · Channels', 'wifi1 · Timing']);
});

test('Wi-Fi menu distinguishes working surveys even when every saved list failed', async t => {
  const { poll } = controlTimers(t);
  const source = { id: 'relay', state: 'unavailable', backend: 'nl80211', interfaces: [
    { busy_pct: 0 }, { noise_dbm: -89 }, { airtime_ms: { active: 500, rx: 0 } }, null,
  ].map((reading, index) => ({
    name: 'Radio ' + index, state: 'unavailable', channels: [],
    survey: reading ? [{ frequency_mhz: 2412, ...reading }] : [],
  })) };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }), {}, false, 'sources');
  await tick();
  const select = root.getElementById('wifi-select');
  const choices = () => [...select.options].map(option => option.text);
  assert.deepEqual(choices(), ['Radio 0 · Busy time', 'Radio 1 · Noise', 'Radio 2 · Airtime', 'Radio 3 · No list']);
  assert.match(root.getElementById('wifi-empty').textContent, /couldn’t read the saved Wi-Fi results/);
  source.state = 'stale';
  poll();
  await tick();
  assert.deepEqual(choices(), source.interfaces.map(item => item.name + ' · Stale'));
});

test('Wi-Fi keeps links with no settings visible without promising a power or channel reading', async t => {
  const iface = {name: 'wifi0', state: 'waiting', channels: [], survey: [], reported_links: [14, 0, 7]};
  const relay = {id: 'desk', state: 'waiting', backend: 'iw', interfaces: [iface]};
  const {root} = mount(t, () => ({...empty, wifi_sources: [relay]}));
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  assert.equal(get('wifi-tx-title').textContent, 'Wi-Fi links');
  assert.equal(get('wifi-links-missing').querySelector('strong').textContent, 'Links 0, 7, 14');
  assert.equal(get('wifi-links-missing').querySelector('span').textContent, 'No settings reported');
  assert.ok(get('wifi-tx-link').hidden && get('wifi-tx-levels').hidden);
  assert.doesNotMatch(get('signal-status').textContent, /channel settings|transmit power/i);
  iface.tx_levels = [{link: 0, mbm: 0}];
  iface.operating_channels = [{link: 14, frequency_mhz: 5955}];
  await refresh();
  assert.equal(get('wifi-links-missing').querySelector('strong').textContent, 'Link 7');
  assert.equal(get('wifi-tx-levels').children.length, 2);
  for (const ids of [undefined, [0, 0, 7, 14], [0, 7], [0, 14, 15], [0, 14, true], [0, 14]]) {
    iface.reported_links = ids;
    await refresh();
    assert.ok(get('wifi-links-missing').hidden);
    assert.equal(get('wifi-tx-levels').children.length, 2);
  }
  iface.reported_links = [0, 7, 14];
  relay.state = 'stale';
  await refresh();
  assert.ok(get('wifi-tx').hidden);
  assert.equal(get('wifi-links-missing').textContent, '');
});

test('sub-1 GHz layouts preserve kHz precision without guessing the primary width', async t => {
  const row = {link: 3, frequency_mhz: 913.505, width_mhz: 4};
  const layout = {link: 3, center_khz: 915005};
  const iface = {name: 'wifi0', state: 'waiting', channels: [], survey: [],
    operating_channels: [row], s1g_channels: [layout]};
  const relay = {id: 'desk', state: 'waiting', backend: 'nl80211', interfaces: [iface]};
  const {root} = mount(t, () => ({...empty, wifi_sources: [relay]}));
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  get('wifi-tx-link').click();
  const text = () => get('wifi-tx-levels').textContent;
  assert.match(text(), /Channel center 915.005 MHz913.005–917.005 MHz$/);
  layout.primary_2mhz = true;
  await refresh();
  assert.match(text(), /Primary channel 2 MHz$/);
  assert.deepEqual([...get('wifi-tx-levels').querySelectorAll('bdi')].map(el => el.textContent),
    ['913.505 MHz', '4 MHz', '915.005 MHz', '2 MHz']);
  for (const invalid of [{link: 0}, {center_khz: 915006}, {center_khz: 915005.1}, {primary_2mhz: 1}]) {
    iface.s1g_channels = [{...layout, ...invalid}];
    await refresh();
    assert.match(text(), /Width 4 MHz$/);
  }
  row.frequency_mhz = 914;
  iface.s1g_channels = [{...layout, center_khz: 915500}];
  relay.backend = 'iw';
  await refresh();
  assert.match(text(), /Width 4 MHz$/);
});

test('Wi-Fi settings pair sparse links by ID and keep control frequency separate from survey power', async t => {
  const iface = { name: 'wifi0', state: 'waiting', channels: [], survey: [],
    operating_channels: [{ frequency_mhz: 915 }] };
  const relay = { id: 'relay', state: 'waiting', backend: 'iw', interfaces: [iface] };
  const { root, requests } = mount(t, () => ({ ...empty, wifi_sources: [relay] }));
  const get = id => root.getElementById(id);
  const rows = () => [...get('wifi-tx-levels').children].map(el => el.textContent);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  assert.equal(get('signal-status').textContent, 'Wi-Fi channel settings available');
  assert.equal(get('wifi-tx-link').textContent, 'View channel settings for relay / wifi0');
  const before = requests.length;
  get('wifi-tx-link').click();
  assert.equal(requests.length, before);
  assert.deepEqual(rows(), ['Control frequency 915 MHz']);
  assert.match(get('wifi-tx-note').textContent, /whole MHz only/);
  assert.doesNotMatch(get('wifi-tx').textContent, /dBm|power/i);
  assert.equal(get('measure-power').textContent, 'No report');
  iface.operating_channels = [{ frequency_mhz: 915.005 }];
  await refresh();
  assert.ok(get('wifi-tx').hidden);
  relay.backend = 'nl80211';
  iface.survey = [{frequency_mhz: 2412, noise_dbm: -89}];
  iface.tx_levels = [{ link: 14, mbm: 1775 }, { link: 0, mbm: 0 }];
  const a = { link: 1, frequency_mhz: 915.005, width_mhz: 1 };
  const b = { link: 14, frequency_mhz: 5180, width_mhz: '80+80' };
  iface.operating_channels = [b, a];
  await refresh();
  assert.deepEqual(rows(), ['Link 0 · 0 dBm', 'Link 1Control frequency 915.005 MHzWidth 1 MHz',
    'Link 14 · 17.75 dBmControl frequency 5,180 MHzWidth 80 + 80 MHz']);
  assert.deepEqual([...get('wifi-tx-levels').querySelectorAll('bdi')].map(el => el.textContent),
    ['915.005 MHz', '1 MHz', '5,180 MHz', '80 + 80 MHz']);
  assert.match(get('wifi-frequency').textContent, /2,412 MHz/);
  assert.doesNotMatch(get('wifi-tx-note').textContent, /whole MHz/);
  const blocks = {link: 14, centers_mhz: [5210, 5775]};
  iface.channel_centers = [blocks];
  await refresh();
  assert.match(rows()[2], /5,170–5,250 MHz5,735–5,815 MHz$/);
  for (const centers_mhz of [[5210], [5210, 5290], [5210, 5230], [5775, 5210], [5210, null]]) {
    iface.channel_centers = [{link: 14, centers_mhz}];
    await refresh();
    assert.match(rows()[2], /Width 80 \+ 80 MHz$/);
  }
  iface.operating_channels = [{...b, frequency_mhz: 5745}, a];
  iface.channel_centers = [{link: 14, centers_mhz: [5775, 5210]}];
  await refresh();
  assert.match(rows()[2], /5,735–5,815 MHz5,170–5,250 MHz$/);
  delete iface.channel_centers;
  iface.operating_channels = [{...b, width_mhz: 80}, a];
  const layout = {link: 14, center_mhz: 5210, bitmap: 8};
  iface.puncturing = [layout];
  await refresh();
  assert.match(rows()[2], /Disabled: 5,230–5,250 MHz/);
  for (const bad of [[layout, layout], [{...layout, link: 1}], [{...layout, bitmap: 1}],
    [{...layout, bitmap: 16}], [{...layout, center_mhz: 5211}]]) {
    iface.puncturing = bad;
    await refresh();
    assert.match(rows()[2], /Width 80 MHz$/);
  }
  delete iface.puncturing;
  for (const bad of [[a, a], [{...b, link: 15}], [{...a, frequency_mhz: 915.0001}],
    [{...b, width_mhz: 240}], [{frequency_mhz: 2412}]]) {
    iface.operating_channels = bad;
    await refresh();
    assert.deepEqual(rows(), ['Link 0 · 0 dBm', 'Link 14 · 17.75 dBm']);
  }
  iface.operating_channels = [a];
  relay.state = 'stale';
  await refresh();
  assert.ok(get('wifi-tx').hidden && get('wifi-tx-link').hidden);
  assert.deepEqual(rows(), []);
});

test('Wi-Fi transmit levels remain driver settings even without a cache or survey', async t => {
  const iface = { name: 'wifi0', state: 'unavailable', channels: [], survey: [], tx_levels: [{ mbm: -125 }] };
  const relay = { id: 'relay', state: 'unavailable', backend: 'iw', interfaces: [iface] };
  let sources = [relay];
  const { root, requests } = mount(t, () => ({ ...empty, wifi_sources: sources }));
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  const link = get('wifi-tx-link');
  assert.equal(get('signal-status').textContent, 'Wi-Fi transmit power available');
  assert.equal(get('measure-power').textContent, 'No report');
  assert.equal(get('measure-signal').textContent, 'No report');
  assert.equal(get('overview-wifi').textContent, 'Transmit power available');
  assert.equal(get('go-sources').dataset.observer, 'relay:wifi0');
  assert.equal(get('wifi-tx-levels').textContent, '-1.25 dBm');
  assert.equal(get('wifi-tx').hidden, false);
  assert.match(get('wifi-tx').textContent, /Actual output can vary/);
  const local = structuredClone(live.wifi_sources[0]);
  local.id = 'Home Assistant';
  local.backend = 'nl80211';
  local.interfaces[0].operating_channels = [{ frequency_mhz: 2412 }];
  sources = [local, relay];
  relay.backend = 'nl80211';
  iface.tx_levels = [{ link: 0, mbm: 0 }, { link: 14, mbm: 1775 }];
  await refresh();
  assert.deepEqual([...get('wifi-tx-levels').children].map(el => el.textContent), ['Control frequency 2,412 MHz']);
  assert.equal(link.textContent, 'View transmit power for relay / wifi0');
  delete local.interfaces[0].operating_channels;
  const before = requests.length;
  link.click();
  assert.equal(get('wifi-select').value, 'relay:wifi0');
  assert.equal(requests.length, before);
  assert.deepEqual([...get('wifi-tx-levels').children].map(el => el.textContent),
    ['Link 0 · 0 dBm', 'Link 14 · 17.75 dBm']);
  assert.ok(get('wifi-radio').hidden && get('wifi-airtime').hidden);
  for (const bad of [[{ mbm: false }], [{ mbm: 10001 }], [{ mbm: 1.5 }],
    [{ link: 0, mbm: 0 }, { link: 0, mbm: 100 }], [{ link: 15, mbm: 10 }], [{ mbm: 100 }, { link: 1, mbm: 0 }]]) {
    iface.tx_levels = bad;
    await refresh();
    assert.ok(get('wifi-tx').hidden && link.hidden);
    assert.equal(get('wifi-tx-levels').textContent, '');
  }
  iface.tx_levels = [{ mbm: 0 }];
  await refresh();
  get('tab-overview').click();
  link.focus();
  relay.state = 'stale';
  await refresh();
  assert.equal(root.activeElement, get('go-sources'));
  assert.ok(get('wifi-tx').hidden && link.hidden);
  assert.equal(get('wifi-tx-levels').textContent, '');
  assert.equal(link.dataset.observer, '');
});

test('airtime by channel follows frequency, preserves focus and clears unavailable data', async t => {
  const absent = {frequency_mhz:915};
  const first = {frequency_mhz:915.005, airtime_ms:{active:500, rx:0, tx:125}};
  const second = {frequency_mhz:5180, channel_times_ms:{active:200, bss_rx:15, ext_busy:3},
    channel_scan_ms:{active:200,scan:5}};
  const iface = {name:'radio-1', state:'waiting', survey:[], channels:[],
    airtime_by_channel:[second, absent, first], interface_revision:1};
  const source = {id:'office', state:'waiting', interfaces:[iface], backend:'nl80211'};
  const {root, requests, setViewer} = mount(t, () => ({...empty, wifi_sources:[source]}));
  const get = id => root.getElementById(id);
  const refresh = async () => {get('refresh').click(); await tick();};
  const select = get('wifi-airtime-frequency');
  const choose = value => {
    select.value = value;
    select.dispatchEvent(new dom.window.Event('change'));
  };
  const bars = () => [...get('wifi-airtime-bars').querySelectorAll('meter')].map(m => [m.value,m.max]);
  await tick();
  assert.equal(get('overview-wifi').textContent, 'Airtime by channel');
  assert.match(get('overview-wifi-note').textContent, /915[.,]005 MHz/);
  assert.equal(get('measure-busy').textContent, 'No report');
  assert.equal(get('measure-noise').textContent, 'No report');
  get('go-sources').click();
  assert.ok(get('wifi-survey').hidden && !get('wifi-airtime').hidden);
  assert.match(get('wifi-method').textContent, /scan time at 5,?180 MHz.*didn’t request a scan/);
  assert.deepEqual([...select.options].map(o => o.value), ['915','915.005','5180']);
  assert.equal(select.value,'915.005');
  assert.deepEqual(bars(), [[0,500],[125,500]]);
  select.focus();
  choose('915');
  assert.match(get('wifi-airtime-note').textContent, /No airtime reading/);
  assert.deepEqual(bars(),[]);
  choose('5180');
  assert.equal(requests.length,1);
  assert.equal(root.activeElement,select);
  assert.deepEqual(bars(),[[15,200],[3,200],[5,200]]);
  assert.match(get('wifi-airtime-note').textContent,/overlap/);
  const option = select.selectedOptions[0];
  iface.airtime_by_channel.reverse();
  second.channel_scan_ms.scan = 0;
  await refresh();
  assert.equal(select.selectedOptions[0],option);
  assert.equal(root.activeElement,select);
  assert.match(get('wifi-method').textContent, /without requesting a scan/);
  assert.deepEqual(bars(),[[15,200],[3,200],[0,200]]);
  iface.airtime_by_channel = [first, absent];
  await refresh();
  assert.equal(select.value,'');
  assert.match(get('wifi-airtime-note').textContent,/no longer in this report/);
  assert.deepEqual(bars(),[]);
  iface.interface_revision++;
  await refresh();
  assert.equal(select.value,'915.005');
  assert.deepEqual(bars(),[[0,500],[125,500]]);
  source.state='stale';
  await refresh();
  assert.ok(get('wifi-airtime').hidden && !select.options.length && !bars().length);
  assert.equal(get('wifi-airtime').textContent.trim(), '');
  assert.equal(root.activeElement,get('wifi-title'));
  source.state='waiting';
  await refresh();
  assert.deepEqual(bars(),[[0,500],[125,500]]);
  setViewer({id:'guest',is_admin:false});
  await tick();
  assert.ok(get('wifi-airtime').hidden && !select.options.length && !bars().length);
});

test('scan time identifies only the channels with positive scan intervals', async t => {
  const reading = (frequency_mhz, scan) => ({frequency_mhz, channel_scan_ms:{active:300, scan}});
  const a = reading(915,0), b = reading(915.005,1);
  const iface = {name:'radio-1',state:'waiting',survey:[],channels:[],
    radio_times_ms:{elapsed:500,scan:50},airtime_by_channel:[a,b]};
  const source = {id:'office',state:'waiting',interfaces:[iface],backend:'nl80211'};
  const {root, setViewer} = mount(t, () => ({...empty, wifi_sources:[source]}));
  const get = id => root.getElementById(id);
  const refresh = async () => {get('refresh').click(); await tick();};
  await tick();
  setViewer(adminViewer, true, {locale:{number_format:'decimal_comma'}});
  await tick();
  assert.equal(get('wifi-airtime-frequency').value,'915');
  assert.equal(get('wifi-airtime-bars').querySelector('meter').value,0);
  assert.match(get('wifi-method').textContent,/scan time at 915,005 MHz.*didn’t request a scan/);
  a.channel_scan_ms.scan = 25;
  await refresh();
  assert.match(get('wifi-method').textContent,/scan time on 2 channels/);
  a.channel_scan_ms.scan = b.channel_scan_ms.scan = 0;
  await refresh();
  assert.match(get('wifi-method').textContent,/radio reported scan time without a frequency/);
  assert.doesNotMatch(get('wifi-method').textContent,/MHz/);
  iface.radio_times_ms.scan = 0;
  await refresh();
  assert.match(get('wifi-method').textContent,/without requesting a scan/);
  source.state = 'stale';
  await refresh();
  assert.equal(get('wifi-method').textContent,'');
});

test('airtime groups must match the frequency and duration of each busy reading', async t => {
  const a = {frequency_mhz:2412, airtime_ms:{active:300,tx:120}};
  const b = {frequency_mhz:5180};
  const valid = [b,a];
  const iface = {name:'radio-1', state:'waiting', survey:[], channels:[], airtime_by_channel:valid,
    busy_by_channel:[{frequency_mhz:2412,active_ms:300,busy_ms:0},{...b,busy_issue:'gap'}]};
  const source = {id:'office', state:'waiting', interfaces:[iface], backend:'iw'};
  const {root,requests} = mount(t, () => ({...empty, wifi_sources:[live.wifi_sources[0],source]}));
  const get = id => root.getElementById(id);
  const refresh = async () => {get('refresh').click(); await tick();};
  await tick();
  const link = get('wifi-airtime-link');
  assert.equal(link.getAttribute('aria-label'),'View airtime by channel, office / radio-1');
  link.click();
  assert.equal(requests.length,1);
  assert.equal(get('wifi-select').value,'office:radio-1');
  assert.equal(get('wifi-airtime-bars').querySelector('meter').value,120);
  assert.equal(get('wifi-channel-busy-values').querySelector('meter').value,0);
  for (const bad of [null, [], [a], [a,a], [{frequency_mhz:2412},b], [a,{frequency_mhz:5955}],
    [a,{...b,airtime_ms:{active:500,rx:1}}], [a,{...b,private:true}],
    [{...a,airtime_ms:{active:301,tx:120}},b], [{...a,airtime_ms:{active:300,rx:false}},b],
    [{...a,channel_times_ms:{active:300,bss_rx:10}},b], [{...a,channel_scan_ms:{active:300,scan:10}},b]]) {
    iface.airtime_by_channel = bad;
    await refresh();
    assert.ok(get('wifi-airtime').hidden && get('wifi-channel-busy').hidden && link.hidden);
    assert.equal(get('wifi-airtime-frequency').options.length,0);
  }
  iface.airtime_by_channel = valid;
  await refresh();
  assert.ok(!get('wifi-airtime').hidden && !get('wifi-channel-busy').hidden);
});

test('channel airtime follows the reporting adapter independently of the cache and radio timers', async t => {
  const local = { ...live.wifi_sources[0], id: 'Home Assistant' };
  const make = (id, frequency_mhz, rx) => ({
    id, state: 'unavailable', backend: 'nl80211', interfaces: [{
      name: 'wifi0', state: 'unavailable', channels: [],
      survey: [{ frequency_mhz, airtime_ms: { active: 500, rx } }],
    }],
  });
  const a = make('porch', 915.005, 0), b = make('desk', 868, 90);
  const sources = [local, a, b];
  const { root, requests } = mount(t, () => ({ ...empty, wifi_sources: sources }));
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  const link = get('wifi-airtime-link');
  assert.equal(link.hidden, false);
  assert.equal(link.getAttribute('aria-label'), 'View airtime at 915.005 MHz, porch / wifi0');
  assert.equal(get('overview-wifi-plot').dataset.kind, 'channels');
  const count = requests.length;
  link.click();
  assert.equal(requests.length, count);
  assert.equal(get('wifi-select').value, 'porch:wifi0');
  assert.match(get('wifi-select').selectedOptions[0].text, /Airtime/);
  assert.equal(get('wifi-airtime-bars').querySelector('meter').value, 0);
  assert.ok(get('wifi-radio').hidden);
  get('tab-overview').click();
  link.focus();
  sources.splice(1, 2, b, a);
  await refresh();
  assert.equal(root.activeElement, link);
  assert.equal(link.dataset.observer, 'porch:wifi0');
  a.state = 'stale';
  await refresh();
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(link.getAttribute('aria-label'), 'View airtime at 868 MHz, desk / wifi0');
  link.click();
  assert.equal(get('wifi-select').value, 'desk:wifi0');
  assert.equal(get('wifi-airtime-bars').querySelector('meter').value, 90);
  get('tab-overview').click();
  link.focus();
  b.interfaces[0].survey[0].airtime_ms.rx = 501;
  await refresh();
  assert.equal(root.activeElement, get('go-sources'));
  assert.ok(link.hidden);
  assert.equal(link.dataset.observer, '');
  assert.equal(link.getAttribute('aria-label'), null);
  assert.equal(link.textContent, '');
});

test('transmit queues separate waiting packets from changes and clear on expiry', async t => {
  const timers = controlTimers(t);
  const local = {...live.wifi_sources[0], id:'Home Assistant'};
  const iface = {name:'radio-2',state:'unavailable',channels:[],survey:[],
    tx_queue:{backlog_packets:0,backlog_bytes:0,elapsed_ms:1250,drops:4,dequeued_packets:15,overlimit:1}};
  const relay = {id:'relay',state:'unavailable',backend:'nl80211',interfaces:[iface]};
  const data = {...empty,wifi_sources:[local,relay]};
  const {root, requests} = mount(t, () => data);
  await tick();
  const get = id => root.getElementById(id);
  const link = get('wifi-queue-link');
  const body = get('wifi-queue-readings');
  const before = requests.length;
  assert.equal(link.textContent,'View transmit queue for relay / radio-2');
  link.click();
  assert.equal(root.activeElement,get('wifi-title'));
  assert.equal(get('wifi-select').selectedOptions[0].text,'radio-2 · Queue');
  assert.equal(requests.length,before);
  assert.deepEqual([...body.querySelectorAll('h4')].map(e => e.textContent),['At last check','Between checks · 1.25 s']);
  assert.deepEqual([...body.querySelectorAll('dd')].map(e => e.textContent),['0','0','15','4']);
  const more = get('wifi-queue-more');
  const summary = more.querySelector('summary');
  assert.ok(!more.hidden && !more.open);
  assert.equal(get('wifi-queue-extra').textContent,'Queue overflow drops1');
  assert.match(get('wifi-queue-hint').textContent,/overlap/);
  summary.focus();
  summary.click();
  iface.tx_queue.overlimit = 2;
  await timers.advance(1);
  assert.ok(more.open);
  assert.equal(root.activeElement,summary);
  assert.equal(get('wifi-queue-extra').textContent,'Queue overflow drops2');
  assert.match(get('wifi-queue-note').textContent,/delivery/);
  iface.tx_queue = {backlog_packets:0};
  await timers.advance(1);
  assert.equal(body.textContent,'At last checkPackets waiting0');
  assert.ok(get('wifi-queue-note').hidden);
  assert.ok(more.hidden && !more.open);
  assert.equal(root.activeElement,get('wifi-title'));
  assert.equal(get('wifi-queue-extra').textContent,'');
  for (const bad of [{drops:2},{elapsed_ms:0,drops:1},{elapsed_ms:40000,drops:1},{backlog_packets:-1},
      {backlog_bytes:true},{elapsed_ms:1},{backlog_bytes:2**32},{backlog_packets:1,unknown:3},null]) {
    iface.tx_queue = bad;
    await timers.advance(1);
    assert.ok(get('wifi-queue').hidden);
    assert.equal(body.textContent,'');
  }
  iface.tx_queue = {elapsed_ms:20000,drops:0};
  relay.backend = 'iw';
  await timers.advance(1);
  assert.ok(get('wifi-queue').hidden);
  relay.backend = 'nl80211';
  await timers.advance(1);
  assert.equal(body.textContent,'Between checks · 20 sPackets dropped0');
  get('tab-overview').click();
  link.focus();
  relay.state = 'stale';
  await timers.advance(1);
  assert.ok(link.hidden);
  assert.equal(root.activeElement,get('go-sources'));
  assert.equal(body.textContent,'');
  assert.equal(link.textContent,'');
});

test('queue-only reports lead to Wi-Fi without creating channel activity', async t => {
  const iface = {name:'radio-2',state:'waiting',channels:[],survey:[],tx_queue:{backlog_bytes:300}};
  const source = {id:'Home Assistant',state:'waiting',backend:'nl80211',interfaces:[iface]};
  const {root} = mount(t, () => ({...empty,wifi_sources:[source]}));
  await tick();
  const get = id => root.getElementById(id);
  assert.equal(get('go-sources').textContent,'View Wi-Fi');
  assert.ok(get('wifi-queue-link').hidden);
  get('go-sources').click();
  assert.equal(root.activeElement,get('wifi-title'));
  assert.equal(get('wifi-queue-readings').textContent,'At last checkBytes waiting300');
  assert.ok(get('wifi-channel-viz').hidden);
  assert.ok(get('wifi-radio').hidden);
});

test('a secondary radio remains reachable beside cached channels and retires its shortcut on expiry', async t => {
  const local = { ...live.wifi_sources[0], id: 'Home Assistant' };
  const radio = { name: 'radio-2', state: 'waiting', channels: [], survey: [], radio_times_ms: { elapsed: 500, rx: 120 } };
  const relay = { id: 'relay', state: 'waiting', backend: 'nl80211', interfaces: [radio] };
  const { root, requests } = mount(t, () => ({ ...empty, wifi_sources: [local, relay] }));
  await tick();
  const get = id => root.getElementById(id);
  const link = get('wifi-radio-link');
  const count = requests.length;
  assert.equal(link.hidden, false);
  link.click();
  assert.equal(root.activeElement.id, 'wifi-title');
  assert.equal(get('wifi-select').value, 'relay:radio-2');
  assert.equal(get('wifi-select').selectedOptions[0].text, 'radio-2 · Timing');
  assert.equal(get('wifi-select').selectedOptions[0].parentElement.label, 'relay');
  assert.equal(get('wifi-radio-bars').querySelector('meter').value, 120);
  get('tab-overview').click();
  assert.match(get('overview-wifi-plot').textContent, /wifi0/);
  get('go-sources').click();
  assert.equal(get('wifi-select').value, 'Home Assistant:wifi0');
  assert.equal(requests.length, count);
  get('tab-overview').click();
  link.focus();
  relay.state = 'stale';
  get('refresh').click();
  await tick();
  assert.equal(link.hidden, true);
  assert.equal(link.dataset.observer, '');
  assert.equal(root.activeElement.id, 'go-sources');
  assert.doesNotMatch(get('wifi-select').textContent, /timing/i);
});

test('whole-radio intervals stay independent of frequency, busy time and power', async t => {
  const times = { elapsed: 1000, rx: 123, tx: 0, scan: 45 };
  const iface = { name: 'adapter', state: 'waiting', channels: [], survey: [], radio_times_ms: times };
  const source = { id: 'Home Assistant', backend: 'nl80211', state: 'waiting', interfaces: [iface] };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const get = id => root.getElementById(id);
  assert.equal(get('overview-wifi-plot').dataset.kind, 'airtime');
  assert.equal(get('measure-busy').textContent, 'No report');
  assert.equal(get('measure-power').textContent, 'No report');
  get('go-sources').click();
  assert.equal(root.activeElement.id, 'wifi-title');
  const bars = () => [...get('wifi-radio-bars').querySelectorAll('meter')];
  assert.deepEqual(bars().map(bar => [bar.value, bar.max]), [[123, 1000], [0, 1000], [45, 1000]]);
  assert.match(get('wifi-method').textContent, /driver recorded time spent scanning.*didn’t request a scan/);
  assert.doesNotMatch(get('wifi-radio-note').textContent + get('wifi-empty').textContent, /scan/i);
  for (const change of [{ elapsed: 40000 }, { rx: true }, { scan: -1 }, { tx: 1001 }, { busy: 1 }]) {
    iface.radio_times_ms = { ...times, ...change };
    get('refresh').click();
    await tick();
    assert.equal(bars().length, 0);
  }
  iface.radio_times_ms = times;
  source.state = 'stale';
  get('refresh').click();
  await tick();
  assert.ok(get('wifi-radio').hidden);
});

test('channel scanning and whole-radio scanning use independent intervals and expire together', async t => {
  const { poll } = controlTimers(t);
  const survey = { frequency_mhz: 5180, channel_scan_ms: { active: 500, scan: 0 } };
  const iface = { name: 'adapter', state: 'waiting', channels: [], survey: [survey],
    radio_times_ms: { elapsed: 1000, scan: 45 } };
  const source = { id: 'relay', state: 'waiting', backend: 'nl80211', interfaces: [iface] };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const get = id => root.getElementById(id);
  const bar = id => get(id).querySelector('meter');
  assert.match(get('overview-wifi-plot').textContent, /Channel activity.*Scan time/s);
  assert.equal(get('measure-busy').textContent, 'No report');
  assert.equal(get('measure-power').textContent, 'No report');
  get('go-sources').click();
  assert.equal(bar('wifi-airtime').getAttribute('aria-valuetext'), '0 ms of 500 ms active');
  assert.equal(bar('wifi-radio').value, 45);
  assert.equal(bar('wifi-radio').max, 1000);
  assert.match(get('wifi-method').textContent, /driver recorded time spent scanning.*didn’t request a scan/i);
  for (const change of [{ scan: 501 }, { scan: true }, { scan: -1 }, { active: 0 }, { tx: 5 }]) {
    survey.channel_scan_ms = { active: 500, scan: 25, ...change };
    poll();
    await tick();
    assert.ok(get('wifi-airtime').hidden);
    assert.equal(bar('wifi-radio').value, 45);
  }
  survey.channel_scan_ms = { active: 500, scan: 25 };
  source.backend = 'iw';
  poll();
  await tick();
  assert.ok(get('wifi-airtime').hidden && get('wifi-radio').hidden);
  source.backend = 'nl80211';
  poll();
  await tick();
  assert.equal(bar('wifi-airtime').value, 25);
  source.state = 'stale';
  poll();
  await tick();
  assert.equal(bar('wifi-airtime'), null);
  assert.equal(bar('wifi-radio'), null);
});

test('Wi-Fi time labels keep millisecond precision and distinguish a past scan from a request', async t => {
  const { poll } = controlTimers(t);
  const survey = { frequency_mhz: 5180, channel_scan_ms: { active: 10001, scan: 4213 } };
  const iface = { name: 'adapter', state: 'waiting', channels: [], survey: [survey],
    radio_times_ms: { elapsed: 39999, scan: 0 } };
  const source = { id: 'relay', state: 'waiting', backend: 'nl80211', interfaces: [iface] };
  const { root, setViewer } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const get = id => root.getElementById(id);
  const meter = id => get(id).querySelector('meter');
  assert.equal(meter('overview-wifi-plot').getAttribute('aria-valuetext'), '4.213 s of 10.001 s active');
  assert.equal(meter('wifi-airtime').getAttribute('aria-label'), 'Scan time on this channel');
  assert.equal(meter('wifi-radio').getAttribute('aria-label'), 'Scan time for the whole radio');
  assert.equal(meter('wifi-radio').getAttribute('aria-valuetext'), '0 ms in 39.999 s elapsed');
  assert.match(get('wifi-method').textContent, /driver recorded time spent scanning/);
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  await tick();
  for (const id of ['overview-wifi-plot', 'wifi-airtime']) {
    assert.equal(meter(id).value, 4213);
    assert.equal(meter(id).max, 10001);
    assert.equal(meter(id).getAttribute('aria-valuetext'), '4,213 s of 10,001 s active');
    assert.equal(get(id).querySelector('.bar-detail').textContent, '4,213 s');
  }
  for (const scan of [0, -1, 10002, '1']) {
    survey.channel_scan_ms.scan = scan;
    poll();
    await tick();
    assert.equal(get('wifi-airtime').hidden, scan !== 0);
    assert.doesNotMatch(get('wifi-method').textContent, /recorded time spent scanning/);
    assert.match(get('wifi-method').textContent, /without requesting a scan/);
  }
  source.state = 'stale';
  poll();
  await tick();
  for (const id of ['wifi-airtime', 'wifi-radio']) {
    assert.equal(get(id).hidden, true);
    assert.equal(get(id).textContent.trim(), '');
  }
});

test('channel counters do not imply primary busy time or signal power', async t => {
  const survey = { frequency_mhz: 5180, channel_times_ms: {active: 200, ext_busy: 0, bss_rx: 14} };
  const iface = { name: 'adapter', state: 'waiting', channels: [], survey: [survey] };
  const source = { id: 'relay', state: 'waiting', interfaces: [iface] };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const get = id => root.getElementById(id);
  assert.equal(get('overview-wifi-plot').dataset.kind, 'airtime');
  assert.equal(get('measure-busy').textContent, 'No report');
  assert.equal(get('measure-power').textContent, 'No report');
  get('go-sources').click();
  const bars = () => [...get('wifi-airtime-bars').querySelectorAll('meter')];
  assert.deepEqual(bars().map(bar => [bar.value, bar.max]), [[14, 200], [0, 200]]);
  assert.match(get('wifi-airtime-note').textContent, /overlap/);
  survey.airtime_ms = {active: 200, rx: 30};
  for (const change of [{active: 199}, {ext_busy: true}, {bss_rx: -1}, {tx: 12}, {bss_rx: 201}]) {
    survey.channel_times_ms = {active: 200, bss_rx: 14, ...change};
    get('refresh').click();
    await tick();
    assert.equal(bars().length, 0);
  }
  delete survey.channel_times_ms;
  get('refresh').click();
  await tick();
  assert.equal(bars().length, 1);
  assert.doesNotMatch(get('wifi-airtime-note').textContent, /overlap/);
});

test('independent receive and transmit time works without a busy or noise reading', async t => {
  const survey = { frequency_mhz: 2412, airtime_ms: { active: 500, rx: 0, tx: 220 } };
  const iface = { name: 'adapter', state: 'unavailable', channels: [], survey: [survey] };
  const source = { id: 'relay', state: 'unavailable', interfaces: [{ ...iface, name: 'other', survey: [] }, iface] };
  const { root, dom } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const get = id => root.getElementById(id);
  assert.equal(get('overview-wifi-plot').dataset.kind, 'airtime');
  assert.equal(get('signal-status').textContent, 'Wi-Fi channel readings');
  assert.match(get('overview-wifi-note').textContent, /2,412 MHz/);
  assert.ok(get('wifi-airtime-link').hidden);
  assert.equal(get('measure-busy').textContent, 'No report');
  assert.equal(get('measure-power').textContent, 'No report');
  const select = get('wifi-select');
  select.value = 'relay:other';
  select.dispatchEvent(new dom.window.Event('change'));
  assert.ok(get('wifi-airtime').hidden);
  get('go-sources').click();
  assert.equal(select.value, 'relay:adapter');
  assert.equal(root.activeElement.id, 'wifi-title');
  assert.equal(get('wifi-airtime').hidden, false);
  assert.equal(get('wifi-busy-viz').hidden, true);
  const bars = () => [...get('wifi-airtime-bars').querySelectorAll('meter')];
  assert.deepEqual(bars().map(bar => [bar.value, bar.max]), [[0, 500], [220, 500]]);
  assert.equal(bars()[0].getAttribute('aria-valuetext'), '0 ms of 500 ms active');
  const refresh = async () => { get('refresh').click(); await tick(); };
  for (const airtime_ms of [{ active: 0, rx: 0 }, { active: 100, rx: 101 }, { active: 100, tx: false }, { active: 100, rx: 1, extra: 1 }]) {
    survey.airtime_ms = airtime_ms;
    await refresh();
    assert.ok(get('wifi-airtime').hidden);
    assert.equal(bars().length, 0);
  }
  survey.airtime_ms = { active: 100, tx: 10 };
  await refresh();
  assert.equal(bars().length, 1);
  assert.match(get('wifi-airtime-bars').textContent, /Transmitting/);
  source.state = 'stale';
  await refresh();
  assert.equal(bars().length, 0);
  assert.ok(get('overview-wifi-plot').hidden);
});

test('Wi-Fi recovery names a reporting adapter and never silently switches the selected source', async t => {
  const { poll } = controlTimers(t);
  const local = live.wifi_sources[0];
  const relay = { ...local, id: 'relay' };
  const lost = { id: 'upstairs', state: 'stale', interfaces: [] };
  let sources = [local, lost, relay];
  const { root, dom, requests } = mount(t, () => ({ ...empty, wifi_sources: sources }), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const action = get('wifi-alternative');
  const select = get('wifi-select');
  const refresh = async list => { sources = list; poll(); await tick(); };
  assert.equal(action.hidden, true);
  select.value = lost.id;
  select.dispatchEvent(new dom.window.Event('change'));
  assert.equal(action.hidden, false);
  assert.equal(action.textContent, `View channels from ${local.id} / wifi0`);
  assert.equal(action.childElementCount, 0);
  action.focus();
  await refresh([relay, local, lost]);
  assert.equal(action.value, `${local.id}:wifi0`);
  assert.equal(root.activeElement, action);
  await refresh([relay, lost]);
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(action.value, 'relay:wifi0');
  assert.equal(select.value, lost.id);
  action.focus();
  await refresh([{ ...relay, state: 'stale' }, lost]);
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(action.hidden, true);
  assert.equal(action.value, '');
  assert.equal(action.textContent, '');
  action.click();
  assert.equal(select.value, lost.id);
  await refresh([local]);
  assert.equal(select.value, '');
  const before = requests.length;
  action.click();
  assert.equal(requests.length, before);
  assert.equal(select.value, `${local.id}:wifi0`);
  assert.equal(get('wifi-table').hidden, false);
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(action.hidden, true);
  await refresh([relay, lost, local]);
  assert.equal(select.value, `${local.id}:wifi0`);
});

test('channel survey explanations follow the selected adapter and clear on expiry or recovery', async t => {
  const local = live.wifi_sources[0];
  const iface = { ...local.interfaces[0], survey: [], survey_issue: 'denied' };
  const source = { ...local, backend: 'nl80211', interfaces: [iface] };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const status = root.querySelector('#wifi-survey');
  const update = async () => { root.querySelector('#refresh').click(); await tick(); };
  source.interfaces.push({ ...iface, name: 'other', survey_issue: 'timeout' });
  await update();
  const select = root.querySelector('#wifi-select');
  select.value = source.id + ':other';
  select.dispatchEvent(new dom.window.Event('change'));
  assert.match(status.textContent, /took too long/);
  select.value = source.id + ':' + iface.name;
  select.dispatchEvent(new dom.window.Event('change'));
  assert.match(status.textContent, /denied access/);
  for (const [backend, issue, label] of [
    ['nl80211', 'denied', /denied access/], ['nl80211', 'not_supported', /can’t report busy time or noise through a channel survey/],
    ['iw', 'imprecise_frequency', /isn’t precise enough/], ['iw', 'timeout', /took too long/],
    ['iw', 'no_reading', /didn’t provide a usable reading/], ['nl80211', 'unavailable', /couldn’t read the channel survey/],
  ]) {
    source.backend = backend;
    iface.survey_issue = issue;
    await update();
    assert.equal(status.hidden, false);
    assert.match(status.textContent, label);
    assert.equal(root.querySelector('#wifi-busy-viz').hidden, true);
    assert.equal(root.querySelector('#wifi-channel-viz').hidden, false);
  }
  for (const issue of ['private', 'imprecise_frequency', null, ['denied']]) {
    iface.survey_issue = issue;
    await update();
    assert.equal(status.hidden, true);
    assert.equal(status.textContent.trim(), '');
  }
  iface.survey_issue = 'denied';
  source.state = 'stale';
  await update();
  assert.equal(status.hidden, true);
  source.state = 'fresh';
  iface.survey = [{frequency_mhz: 2412, busy_pct: 0, noise_dbm: -90}];
  await update();
  assert.match(status.textContent, /Busy time[\s\S]*0%/);
  assert.doesNotMatch(status.textContent, /denied/);
});

test('a denied AP dump can still supply an operating-channel survey', async t => {
  const local = live.wifi_sources[0];
  const iface = { ...local.interfaces[0], state: 'unavailable', channels: [] };
  const source = { ...local, state: 'unavailable', count: null, interfaces: [iface] };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  assert.match(root.querySelector('#wifi-survey').textContent, /Operating channel[\s\S]*Busy time[\s\S]*23[.,]2%/);
  assert.equal(root.querySelector('#wifi-channel-viz').hidden, true);
  assert.equal(root.querySelector('#go-sources').textContent, 'View Wi-Fi');
  iface.survey = [{ frequency_mhz: 2412, noise_dbm: -95, busy_pct: 101 }];
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(root.querySelector('#wifi-busy-viz').hidden, true);
  assert.match(root.querySelector('#wifi-survey').textContent, /No busy time reported[\s\S]*-95/);
});

test('busy counter explanations expire and never substitute for a percentage', async t => {
  const local = live.wifi_sources[0];
  const survey = { frequency_mhz: 5180, noise_dbm: -90 };
  const source = { ...local, interfaces: [{ ...local.interfaces[0], survey: [survey] }] };
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [source] }));
  await tick();
  const status = root.querySelector('#wifi-survey');
  for (const [code, label] of [
    ['baseline', /second reading/], ['gap', /two checks less than 40 seconds apart/],
    ['no_active_time', /logged no time on this channel/], ['channel_changed', /second reading on the new channel/],
    ['counters_decreased', /counter went backwards/], ['invalid_interval', /reported inconsistent times/],
    ['unknown_identity', /match readings to this adapter without a stable ID/], ['__proto__', /No busy time reported/],
  ]) {
    survey.busy_issue = code;
    root.querySelector('#refresh').click();
    await tick();
    assert.match(status.textContent, label);
    assert.match(status.textContent, /-90/);
    assert.equal(root.querySelector('#wifi-busy-viz').hidden, true);
  }
  survey.busy_issue = 'baseline';
  source.state = 'stale';
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(status.textContent.trim(), '');
});

test('Wi-Fi draws cached channel counts and measured busy time on separate scales', async t => {
  const { root } = mount(t, () => live);
  await tick();
  root.querySelector('#go-sources').click();
  const plot = root.querySelector('#wifi-channel-viz');
  assert.equal(plot.hidden, false);
  assert.match(plot.querySelector('summary').getAttribute('aria-label'), /2\.4 GHz.*Channel 1.*2 results/s);
  assert.equal(plot.querySelector('.bar-detail').textContent, '2');
  assert.equal(plot.querySelector('meter').value, 2);
  assert.equal(root.querySelector('#wifi-busy-meter').value, 23.2);
  assert.equal(root.querySelector('#wifi-busy-meter').max, 100);
});

test('channel state survives ordinary updates but resets on same-name cache replacement', async t => {
  const timers = controlTimers(t);
  const local = structuredClone(live.wifi_sources[0]);
  const radio = local.interfaces[0];
  const base = radio.channels[0];
  radio.channels = Array.from({ length: 13 }, (_, i) =>
    ({ ...base, channel: i + 1, frequency_mhz: 2412 + 5 * i }));
  radio.channel_revision = 7;
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [local] }), {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const field = get('channel-filter');
  const table = get('wifi-table');
  const first = () => get('wifi-channel-bars').querySelector('details');
  const expand = () => {
    field.value = '6';
    field.dispatchEvent(new field.ownerDocument.defaultView.Event('input'));
    first().open = true;
    first().querySelector('summary').focus();
    table.scrollTop = 42;
  };
  expand();
  await timers.advance(1);
  assert.equal(first().open, true);
  assert.equal(field.value, '6');
  assert.equal(table.scrollTop, 42);
  radio.channel_revision = 9;
  await timers.advance(1);
  assert.equal(first().open, false);
  assert.equal(field.value, '');
  assert.equal(table.scrollTop, 0);
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(get('channel-count').textContent, '13 channels');
  expand();
  delete radio.channel_revision;
  await timers.advance(1);
  assert.equal(first().open, false);
  expand();
  await timers.advance(1);
  assert.equal(first().open, true);
  local.backend = local.backend === 'iw' ? 'nl80211' : 'iw';
  await timers.advance(1);
  assert.equal(field.value, '');
  assert.equal(first().open, false);
});

test('Wi-Fi table reuses unchanged channels across workspaces and refreshes changed readings', async t => {
  const timers = controlTimers(t);
  const source = structuredClone(live.wifi_sources[0]);
  source.id = 'relay';
  const radio = source.interfaces[0];
  radio.channel_revision = 7;
  radio.channels = Array.from({ length: 13 }, (_, i) => ({
    ...radio.channels[0], channel: i + 1, frequency_mhz: 2412 + 5 * i, count: 3,
    relative_signal: { count: 1, median: 70, strongest: 70 },
  }));
  source.count = 39;
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, wifi_sources: [structuredClone(source)] }));
  const get = id => root.getElementById(id);
  await tick();
  const table = get('wifi-table');
  const body = get('wifi-rows');
  const field = get('channel-filter');
  const originals = [...body.rows];
  assert.equal(originals.length, 26);
  assert.ok(get('page-sources').hidden);
  await timers.advance(1);
  assert.ok(originals.every((row, i) => row === body.rows[i]), 'unchanged hidden rows were replaced');
  const before = requests.length;
  get('tab-sources').click();
  field.value = '6';
  field.dispatchEvent(new dom.window.Event('input'));
  table.scrollTop = 42;
  get('tab-overview').click();
  await timers.advance(1);
  get('tab-sources').click();
  assert.equal(requests.length, before + 1);
  assert.ok(originals.every((row, i) => row === body.rows[i]));
  assert.equal(table.scrollTop, 42);
  assert.equal(field.value, '6');
  const visible = () => [...body.rows].filter(row => !row.hidden);
  assert.equal(visible().length, 2);
  assert.match(visible()[1].textContent, /70\/100/);
  radio.channels[5].median_dbm = -66.5;
  await timers.advance(1);
  assert.equal(visible().length, 2);
  assert.match(visible()[0].textContent, /66\.5 dBm/);
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  assert.match(visible()[0].textContent, /66,5 dBm/);
  radio.channel_revision++;
  await timers.advance(1);
  assert.equal(field.value, '');
  assert.equal(visible().length, 26);
  source.state = 'stale';
  await timers.advance(1);
  assert.equal(body.rows.length, 0);
  source.state = 'fresh';
  await timers.advance(1);
  assert.equal(body.rows.length, 26);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(body.rows.length, 0);
});

test('Wi-Fi table search keeps both scales together and uses exact channel and localized MHz values', async t => {
  const timers = controlTimers(t);
  const local = structuredClone(live.wifi_sources[0]);
  local.id = 'local';
  const radio = local.interfaces[0];
  const base = radio.channels[0];
  const channels = Array.from({ length: 13 }, (_, i) =>
    ({ ...base, channel: i + 1, frequency_mhz: 2412 + 5 * i }));
  channels[5].relative_signal = { count: 1, median: 70, strongest: 70 };
  channels.push({ ...base, channel: 1, band: '6 GHz', frequency_mhz: 5955 },
    { ...base, channel: null, band: 'Other', frequency_mhz: 915.005 });
  radio.channels = channels;
  local.count = 30;
  const remote = { ...local, id: 'relay' };
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, wifi_sources: [local, remote] }), {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const field = get('channel-filter');
  const table = get('wifi-table');
  const visible = () => [...get('wifi-rows').rows].filter(row => !row.hidden);
  const search = text => {
    field.value = text;
    field.dispatchEvent(new field.ownerDocument.defaultView.Event('input'));
    return visible();
  };
  assert.equal(get('channel-tools').hidden, false);
  const before = requests.length;
  field.focus();
  assert.equal(search('1').length, 2);
  assert.match(visible()[1].textContent, /6 GHz/);
  assert.equal(search(' Channel 6 ').length, 2);
  assert.equal(get('channel-count').textContent, '1 of 15 channels');
  assert.match(visible()[0].textContent, /dBm/);
  assert.match(visible()[1].textContent, /70\/100/);
  assert.equal(search('2,437 MHz').length, 2);
  assert.equal(search('2437').length, 2);
  assert.equal(search('915').length, 0);
  assert.equal(table.hidden, true);
  assert.match(get('channel-count').textContent, /No matching channels/);
  assert.equal(get('wifi-channel-bars').childElementCount, 12);
  assert.equal(requests.length, before);
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  assert.equal(search('915,005 MHz').length, 1);
  assert.equal(search('2.437').length, 2);
  assert.equal(search('915.005').length, 1);
  await timers.advance(1);
  assert.equal(root.activeElement, field);
  assert.equal(visible().length, 1);
  table.focus();
  radio.channels = channels.slice(0, 4);
  await timers.advance(1);
  assert.equal(table.hidden, true);
  assert.equal(root.activeElement, field);
  get('channel-clear').click();
  assert.equal(visible().length, 4);
  assert.equal(root.activeElement, field);
  search('1');
  const select = get('wifi-select');
  select.value = 'relay:wifi0';
  select.dispatchEvent(new field.ownerDocument.defaultView.Event('change'));
  assert.equal(field.value, '');
  assert.equal(get('channel-tools').hidden, true);
  assert.equal(visible().length, 4);
  radio.channels = channels;
  await timers.advance(1);
  field.focus();
  search('6');
  remote.state = 'stale';
  await timers.advance(1);
  assert.equal(field.value, '');
  assert.equal(get('channel-tools').hidden, true);
  assert.equal(root.activeElement, get('wifi-empty'));
});

test('Operating channel opens its exact frequency even below the twelve leading channels', async t => {
  const timers = controlTimers(t);
  const local = structuredClone(live.wifi_sources[0]);
  const radio = local.interfaces[0];
  const make = (frequency_mhz, count) => ({
    ...radio.channels[0], band: 'Other', channel: null, frequency_mhz, count,
  });
  const leaders = Array.from({ length: 12 }, (_, i) => make(915 + i, 3));
  const exact = make(915.005, 1);
  radio.channels = [...leaders, exact];
  radio.survey[0].frequency_mhz = 915.005;
  local.count = 37;
  const { root, requests } = mount(t, () => ({ ...empty, wifi_sources: [local] }), {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const link = get('wifi-current-results');
  const list = get('wifi-channel-bars');
  assert.equal(link.hidden, false);
  assert.equal(link.textContent, 'View 1 result on this frequency');
  assert.equal(list.children.length, 13);
  assert.match(get('wifi-channel-chart-note').textContent, /plus the operating channel/);
  const before = requests.length;
  link.click();
  const target = list.lastElementChild;
  assert.equal(target.dataset.frequency, '915.005');
  assert.ok(target.querySelector('details').open);
  assert.equal(root.activeElement, target.querySelector('summary'));
  assert.equal(requests.length, before);
  link.focus();
  radio.survey[0].frequency_mhz = 915.006;
  await timers.advance(1);
  assert.equal(link.hidden, true);
  assert.equal(link.value, '');
  assert.equal(link.textContent, '');
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(list.children.length, 12);
  link.click();
  assert.equal(list.querySelector('details[open]'), null);
  radio.survey[0].frequency_mhz = 915;
  await timers.advance(1);
  assert.equal(link.textContent, 'View 3 results on this frequency');
  assert.equal(list.children.length, 12);
  local.state = 'stale';
  await timers.advance(1);
  assert.ok(link.hidden);
  assert.equal(list.childElementCount, 0);
});

test('Expanded Wi-Fi channels follow the frequency through new rankings and expire with their source', async t => {
  const { poll } = controlTimers(t);
  const local = structuredClone(live.wifi_sources[0]);
  const channels = local.interfaces[0].channels;
  channels.push({ ...channels[0], band: 'Other', channel: null, frequency_mhz: 915.005, count: 3 });
  const relay = { ...structuredClone(local), id: 'relay' };
  const data = { ...empty, wifi_sources: [local, relay] };
  const { root } = mount(t, () => data, {}, false, 'sources');
  await tick();
  const bars = root.getElementById('wifi-channel-bars');
  const first = bars.querySelector('summary');
  assert.match(first.textContent, /915[.,]005 MHz/);
  first.parentNode.open = true;
  first.focus();
  channels[1].count = 1;
  channels[1].median_dbm = -63.25;
  poll();
  await tick();
  assert.equal(root.activeElement, first);
  assert.equal(bars.lastElementChild.querySelector('summary'), first);
  assert.equal(first.parentNode.open, true);
  assert.match(first.nextElementSibling.textContent, /-63[.,]25 dBm/);
  assert.equal(bars.querySelector('details').open, false);
  channels.pop();
  poll();
  await tick();
  assert.equal(root.activeElement.id, 'wifi-title');
  assert.doesNotMatch(bars.textContent, /915/);
  bars.querySelector('details').open = true;
  const select = root.getElementById('wifi-select');
  select.value = 'relay:wifi0';
  select.dispatchEvent(new select.ownerDocument.defaultView.Event('change'));
  assert.ok([...bars.querySelectorAll('details')].every(item => !item.open));
  bars.querySelector('summary').focus();
  relay.state = 'stale';
  poll();
  await tick();
  assert.equal(root.activeElement.id, 'wifi-empty');
  assert.equal(bars.childElementCount, 0);
});

test('Wi-Fi focus follows a disappearing reading without taking over visible controls', async t => {
  const { poll } = controlTimers(t);
  const local = live.wifi_sources[0];
  const data = { ...empty, wifi_sources: [local] };
  const { root } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const refresh = async sources => { data.wifi_sources = sources; poll(); await tick(); };
  await tick();
  get('wifi-table').focus();
  await refresh([local]);
  assert.equal(root.activeElement, get('wifi-table'));
  await refresh([{ ...local, state: 'stale', count: null, interfaces: [] }]);
  assert.equal(root.activeElement, get('wifi-empty'));
  assert.match(root.activeElement.textContent, /Wi-Fi data is out of date/);
  await refresh([local]);
  assert.equal(root.activeElement, get('wifi-table'));
  const pair = [local, { ...local, id: 'relay' }];
  await refresh(pair);
  assert.equal(get('wifi-control').hidden, false);
  get('wifi-select').focus();
  await refresh([local]);
  assert.ok(get('wifi-control').hidden);
  assert.equal(root.activeElement, get('wifi-title'));
  await refresh(pair);
  get('wifi-select').focus();
  await refresh([]);
  assert.equal(root.activeElement, get('wifi-empty'));
  assert.match(root.activeElement.textContent, /No Wi-Fi results yet/);
  get('refresh').focus();
  await refresh([local]);
  assert.equal(root.activeElement, get('refresh'));
});

test('Wi-Fi driver tables return focus to visible context on partial or total removal', async t => {
  const { poll } = controlTimers(t);
  const band = { phy: 0, band: '5 GHz', low_khz: 5180000, high_khz: 5180000, reported: 1, disabled: 0 };
  const hardware = { state: 'reported', bands: [band], antennas: [{ phy: 0, available_rx: 2, allowed_rx: 1 }] };
  const data = { ...empty, wifi_hardware: hardware };
  const { root } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const refresh = async value => { data.wifi_hardware = value; poll(); await tick(); };
  await tick();
  get('wifi-antennas').focus();
  assert.equal(root.activeElement, get('wifi-antennas'));
  await refresh({ ...hardware, antennas: [] });
  assert.equal(root.activeElement, get('wifi-hardware-title'));
  const help = get('wifi-band-help');
  assert.equal(help.hidden, false);
  help.querySelector('summary').click();
  await refresh(hardware);
  assert.equal(help.open, true);
  help.querySelector('summary').focus();
  await refresh({ state: 'stale', bands: [] });
  assert.equal(help.hidden, true);
  assert.equal(root.activeElement, get('wifi-hardware-title'));
  await refresh(hardware);
  get('wifi-hardware-table').focus();
  await refresh({ state: 'stale', bands: [] });
  assert.equal(root.activeElement, get('wifi-hardware-title'));
  assert.match(get('wifi-hardware-status').textContent, /out of date/i);
  await refresh(null);
  assert.equal(root.activeElement, get('wifi-title'));
});

test('antenna-only inventory stays separate from chain signals and expires without leaving counts', async t => {
  const radio = { phy: 7, available_rx: 3, allowed_rx: 2, available_tx: 2, allowed_tx: null };
  const hardware = { state: 'reported', bands: [], checked_at: empty.at, antennas: [radio] };
  const { root, requests } = mount(t, () => ({ ...empty, wifi_hardware: hardware }));
  await tick();
  const get = id => root.getElementById(id);
  assert.equal(get('go-sources').textContent, 'View antennas');
  assert.match(get('signal-detail').textContent, /antenna settings but didn’t list any frequencies/);
  assert.equal(get('measure-power').textContent, 'No report');
  const before = requests.length;
  get('go-sources').click();
  assert.equal(root.activeElement, get('wifi-hardware-title'));
  assert.equal(requests.length, before);
  assert.equal(get('wifi-band-viz').hidden, true);
  const table = get('wifi-antennas');
  const cells = () => [...table.querySelectorAll('td')].map(cell => cell.textContent);
  assert.deepEqual(cells(), ['7', '2 of 3', '2 listed']);
  assert.doesNotMatch(table.textContent, /dBm|MHz/);
  const refresh = async antennas => {
    hardware.antennas = antennas;
    get('refresh').click();
    await tick();
  };
  await refresh([{ ...radio, allowed_rx: 4, available_tx: '2' }]);
  assert.deepEqual(cells(), ['7', '3 listed', '—']);
  for (const invalid of [[radio, radio], [null], [{ ...radio, phy: 'private' }],
      [{ phy: 0, available_rx: 0, available_tx: 33 }], Array.from({ length: 129 }, (_, phy) => ({ ...radio, phy }))]) {
    await refresh(invalid);
    assert.equal(table.hidden, true);
    assert.deepEqual(cells(), []);
  }
  await refresh([radio]);
  hardware.state = 'stale';
  await refresh([radio]);
  assert.equal(table.hidden, true);
  assert.deepEqual(cells(), []);
  assert.equal(get('go-sources').textContent, 'View data sources');
});

test('unreadable adapter numbers preserve Wi-Fi readings without guessing from the only radio', async t => {
  const timers = controlTimers(t);
  const target = {name:'radio-17',inventory_issue:'unknown_phy',state:'waiting',channels:[],
    survey:[{frequency_mhz:5180,noise_dbm:-95,busy_pct:null}]};
  const source = {id:'Home Assistant',backend:'nl80211',state:'waiting',interfaces:[target]};
  const hardware = {state:'reported',bands:[],antennas:[{phy:0, available_rx:2}]};
  const {root} = mount(t, () => ({...empty,wifi_sources:[source],wifi_hardware:hardware}), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById('wifi-' + id);
  const note = get('match-note');
  assert.match(note.textContent,/couldn’t read the adapter number/);
  assert.match(get('empty').textContent,/nearby access points/);
  assert.match(get('interface-note').textContent,/One local interface/);
  assert.match(get('noise-value').textContent,/95/);
  assert.ok(get('view-phy').hidden && get('survey-limits').hidden);
  assert.equal(get('interface-list').children.length,0);
  Object.assign(target,{local_phy:8,inventory_matched:true});
  await timers.advance(1);
  assert.match(note.textContent,/couldn’t read/);
  delete target.inventory_issue;
  await timers.advance(1);
  assert.equal(note.textContent,'This update has no details for Adapter 8.');
  assert.ok(get('view-phy').hidden && get('interface-note').hidden);
  hardware.antennas = [{phy:8,available_rx:1}];
  await timers.advance(1);
  assert.ok(note.hidden && !get('view-phy').hidden);
  assert.equal(get('interface-list').children.length,1);
  delete target.local_phy;
  delete target.inventory_matched;
  target.inventory_issue = 'unknown_phy';
  hardware.state = 'stale';
  await timers.advance(1);
  assert.ok(note.hidden && get('interfaces').hidden);
  assert.match(get('noise-value').textContent,/95/);
});

test('missing Wi-Fi IDs stay separate from confirmed adapters through rotation and filtering', async t => {
  const timers = controlTimers(t);
  const target = {name:'radio-17',local_phy:8,local_radio_mask:1,inventory_matched:false,
    inventory_issue:'missing_wdev',state:'waiting',channels:[],survey:[]};
  const peers = [1,2,3].map(i => ({name:'radio-' + i,local_phy:0,inventory_matched:true,
    state:'waiting',channels:[],survey:[]}));
  const source = {id:'Home Assistant',backend:'nl80211',state:'waiting',interface_total:7,interfaces:[target,...peers]};
  const relay = {...source,id:'elsewhere',interfaces:[target]};
  const hardware = {state:'reported',bands:[],physical_radios:[0,8].map(phy => ({phy,index:0,ranges_khz:[]}))};
  const {root,dom} = mount(t, () => ({...empty,wifi_sources:[source,relay],wifi_hardware:hardware}), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById('wifi-' + id);
  const note = get('interface-note');
  assert.match(get('match-note').textContent,/Linux didn’t report a device ID/);
  assert.match(note.textContent,/^One local interface has no confirmed adapter.*4 of 7/);
  const filter = get('phy-filter');
  filter.value = '8';
  filter.dispatchEvent(new dom.window.Event('change'));
  assert.equal(get('interface-list').children.length,0);
  assert.match(note.textContent,/^No confirmed matches for this adapter.*One local interface.*4 of 7/);
  assert.doesNotMatch(note.textContent,/radio-17|None listed/);
  target.inventory_matched = true;
  await timers.advance(1);
  assert.ok(get('view-phy').hidden && get('allowed').hidden);
  delete target.inventory_issue;
  await timers.advance(1);
  assert.equal(get('interface-list').children.length,1);
  assert.equal(note.textContent,'This update covers 4 of 7 local interfaces.');
  assert.ok(get('match-note').hidden && !get('view-phy').hidden);
  source.state = 'stale';
  await timers.advance(1);
  assert.ok(get('interfaces').hidden && get('match-note').hidden);
  assert.equal(note.textContent,'');
});

test('an unconfirmed adapter loses both shortcuts and permissions without hiding the interface', async t => {
  const timers = controlTimers(t);
  const target = {name:'radio-17',local_phy:8,local_radio_mask:1,inventory_matched:true,
    state:'waiting',channels:[],survey:[]};
  const peer = {...target,name:'radio-4',local_radio_mask:0};
  const source = {id:'Home Assistant',backend:'nl80211',state:'waiting',interfaces:[target,peer]};
  const hardware = {state:'reported',bands:[],physical_radios:[{phy:8,index:0,ranges_khz:[]}]};
  const {root,dom} = mount(t, () => ({...empty,wifi_sources:[source],wifi_hardware:hardware}), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById('wifi-' + id);
  const jump = get('view-phy');
  const list = get('interface-list');
  const [first,other] = list.children;
  assert.equal(jump.textContent,'View Adapter 8');
  assert.match(first.textContent,/Allowed on Radio 0/);
  first.focus();
  target.inventory_matched = false;
  await timers.advance(1);
  assert.equal(root.activeElement,get('hardware-title'));
  assert.ok(!first.isConnected);
  assert.deepEqual([...list.children],[other]);
  assert.match(other.textContent,/All radios allowed/);
  assert.equal(get('select').value,'Home Assistant:radio-17');
  assert.match(get('match-note').textContent,/hasn’t confirmed/);
  for (const invalid of [false,null,1,'true']) {
    target.inventory_matched = invalid;
    await timers.advance(1);
    assert.ok(jump.hidden && get('allowed').hidden);
    assert.equal(jump.dataset.phy,undefined);
    assert.equal(jump.dataset.interface,undefined);
    assert.equal(get('allowed').textContent,'');
    assert.equal(list.children.length,1);
  }
  target.inventory_matched = true;
  await timers.advance(1);
  assert.equal(list.children.length,2);
  assert.ok(!jump.hidden && get('match-note').hidden);
  assert.equal(get('match-note').textContent,'');
  jump.focus();
  target.inventory_matched = false;
  await timers.advance(1);
  assert.equal(root.activeElement,get('title'));
  const select = get('select');
  select.value = 'Home Assistant:radio-4';
  select.dispatchEvent(new dom.window.Event('change'));
  assert.ok(!jump.hidden && get('match-note').hidden);
  assert.match(get('allowed').textContent,/All radios allowed/);
  peer.inventory_matched = false;
  await timers.advance(1);
  assert.ok(!get('interfaces').hidden);
  assert.equal(get('interface-note').textContent,'2 local interfaces have no confirmed adapter.');
  assert.equal(list.children.length,0);
  hardware.state = 'stale';
  await timers.advance(1);
  assert.ok(get('match-note').hidden);
});

test('allowed radios require current local reports and never borrow a missing bit from another adapter', async t => {
  const timers = controlTimers(t);
  const unit = (phy,index) => ({phy,index,ranges_khz:[]});
  const hardware = {state:'reported', bands:[], physical_radios:[unit(8,0),unit(8,31),unit(9,1)]};
  const iface = {name:'radio-4', local_phy:8, local_radio_mask:0x80000001, state:'waiting', channels:[], survey:[]};
  const local = {id:'Home Assistant', backend:'nl80211', state:'waiting', interfaces:[iface]};
  const data = {...empty, wifi_hardware:hardware, wifi_sources:[local,{...local,id:'relay'}]};
  const {root,dom} = mount(t, () => data, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const select = get('wifi-select');
  const note = get('wifi-allowed');
  const button = get('wifi-interface-list').firstElementChild;
  const caption = () => button.querySelector('small')?.textContent;
  assert.equal(caption(),'Allowed on radios 0, 31');
  assert.match(note.textContent,/Allowed on radios 0, 31/);
  select.value = 'relay:radio-4';
  select.dispatchEvent(new dom.window.Event('change'));
  assert.ok(note.hidden);
  button.click();
  assert.equal(select.value,'Home Assistant:radio-4');
  assert.ok(!note.hidden);
  button.focus();
  for (const mask of [3,0x100000000,-1,1.5,true,'1',null,undefined]) {
    iface.local_radio_mask = mask;
    await timers.advance(1);
    assert.equal(root.activeElement,button);
    assert.equal(caption(),undefined);
    assert.ok(note.hidden);
    assert.doesNotMatch(button.getAttribute('aria-label'), /allowed/i);
  }
  iface.local_radio_mask = 0;
  await timers.advance(1);
  assert.equal(caption(),'All radios allowed');
  iface.local_radio_mask = 0x80000000;
  await timers.advance(1);
  assert.equal(caption(),'Allowed on Radio 31');
  assert.match(button.getAttribute('aria-label'),/Allowed on Radio 31/);
  hardware.physical_radios.pop();
  hardware.physical_radios.pop();
  await timers.advance(1);
  assert.equal(caption(),undefined);
  assert.ok(note.hidden);
  iface.local_radio_mask = 1;
  local.backend = 'iw';
  await timers.advance(1);
  assert.ok(note.hidden);
  local.backend = 'nl80211';
  await timers.advance(1);
  assert.match(note.textContent,/Allowed on Radio 0/);
  hardware.state = 'stale';
  await timers.advance(1);
  assert.ok(note.hidden);
  assert.equal(note.textContent,'');
  assert.equal(get('wifi-interface-list').children.length,0);
});

test('Wi-Fi inventory keeps unchanged tables and refreshes changed fields, locale and expiry', async t => {
  const timers = controlTimers(t);
  const hardware = {state:'reported',bands:[],checked_at:empty.at,
    physical_radios:[{phy:0,index:0,ranges_khz:[[2400000,2500000]],antennas:2}],
    antennas:[{phy:0,available_rx:2,allowed_rx:1}],interface_roles:[{phy:0,roles:['ap']}],
    tx_queues:[{phy:0,packet_limit:2048}]};
  const {root,setViewer} = mount(t, () => ({...empty,wifi_hardware:structuredClone(hardware)}));
  setViewer(adminViewer,true,{locale:{number_format:'comma_decimal'}});
  await tick();
  const rows = () => ['physical-list','antenna-rows','role-rows','adapter-queue-rows']
    .map(id => root.getElementById('wifi-' + id).firstElementChild);
  const initial = rows();
  assert.ok(initial.every(Boolean));
  hardware.checked_at++;
  await timers.advance(1);
  assert.deepEqual(rows().map((row, i) => row === initial[i]), [true,true,true,true]);
  hardware.tx_queues[0].packet_limit = 4096;
  await timers.advance(1);
  assert.deepEqual(rows().map((row, i) => row === initial[i]), [true,true,true,false]);
  assert.match(rows()[3].textContent,/4,096/);
  setViewer(adminViewer,true,{locale:{number_format:'decimal_comma'}});
  await tick();
  assert.match(rows()[3].textContent,/4\.096/);
  hardware.state = 'stale';
  await timers.advance(1);
  assert.deepEqual(rows(),[null,null,null,null]);
});

test('Wi-Fi roles in the adapter and band previews reach different sections', async t => {
  // Only run the checked-in fixture's inline script. External resource loading stays disabled.
  const preview = await JSDOM.fromFile(fileURLToPath(import.meta.resolve('./sidebar_preview.html')), {
    runScripts: 'dangerously',
  });
  try {
    for (const [mode, adapter] of [['wifi-adapter-roles', true], ['wifi-roles', false]]) {
      const fixture = preview.window.loadFixture(mode, true);
      const {root, node} = mount(t, request => fixture.hass.callWS(request));
      await tick();
      root.getElementById('go-sources').click();
      await tick();
      const roles = root.getElementById('wifi-roles');
      assert.equal(roles.hidden, !adapter, mode);
      assert.equal(roles.querySelectorAll('section').length, adapter ? 2 : 0);
      assert.equal(Boolean(root.querySelector('#wifi-hardware-rows .wifi-modes')), !adapter);
      if (adapter) {
        const title = root.getElementById('wifi-role-title');
        title.focus();
        assert.equal(root.activeElement, title);
        assert.deepEqual([...roles.querySelectorAll('small')].map(tag => tag.previousElementSibling.textContent),
          ['Monitor','Access point VLAN']);
      }
      node.remove();
    }
  } finally {
    preview.window.close();
  }
});

test('Wi-Fi roles work without bands and follow the adapter selection until expiry', async t => {
  const timers = controlTimers(t);
  const a = {phy:0,roles:['client','mesh']};
  const b = {phy:8,roles:['monitor','ap'],software:['monitor']};
  const hardware = {state:'reported',bands:[],interface_roles:[a,b]};
  const {root,dom,requests} = mount(t, () => ({...empty,wifi_hardware:hardware,receiver_paths:pathView()}));
  await tick();
  const get = id => root.getElementById(id);
  const details = get('wifi-roles');
  const list = get('wifi-role-rows');
  const filter = get('wifi-phy-filter');
  const before = requests.length;
  assert.equal(get('go-sources').textContent,'View Wi-Fi roles');
  get('go-sources').click();
  assert.equal(root.activeElement,get('wifi-role-title'));
  assert.ok(details.open && !details.hidden);
  assert.equal(list.children.length,2);
  assert.equal(list.firstElementChild.textContent,'Adapter 0ClientMesh');
  filter.value = '8';
  filter.dispatchEvent(new dom.window.Event('change'));
  assert.equal(requests.length,before);
  assert.equal(list.textContent,'Adapter 8Access pointMonitorSoftware');
  assert.equal(get('wifi-phy-status').textContent,'No channel list for this adapter.');
  const card = list.firstElementChild;
  hardware.interface_roles = [b,a];
  await timers.advance(1);
  assert.equal(filter.value,'8');
  assert.equal(list.firstElementChild,card);
  assert.ok(details.open);
  hardware.interface_roles = [a];
  await timers.advance(1);
  assert.ok(!details.hidden && !details.open);
  assert.equal(list.textContent,'Adapter 0ClientMesh');
  assert.match(get('wifi-phy-status').textContent,/Adapter 8.*Showing all adapters/);
  details.open = true;
  hardware.state = 'stale';
  await timers.advance(1);
  assert.ok(details.hidden && !details.open);
  assert.equal(list.children.length,0);
  assert.equal(root.activeElement,get('wifi-hardware-title'));
});

test('Wi-Fi roles stay adapter-wide when a band filter narrows the frequency list', async t => {
  const timers = controlTimers(t);
  const names = ['client','ap','mesh','adhoc','monitor','ocb','wds','pd','ap_vlan',
    'p2p_owner','p2p_device','p2p_client','nan','nan_data'];
  const roles = Array.from({length:128}, (_,phy) => ({phy,roles:phy ? ['client'] : names}));
  const hardware = {state:'reported', interface_roles:roles, bands:['2.4 GHz','5 GHz'].map((band,phy) =>
    ({phy,band,reported:1,disabled:0,low_khz:phy?5180000:2412000,high_khz:phy?5180000:2412000}))};
  const {root,dom} = mount(t, () => ({...empty,wifi_hardware:hardware,receiver_paths:pathView()}));
  await tick();
  const get = id => root.getElementById(id);
  assert.equal(get('go-sources').textContent,'View Wi-Fi bands');
  const list = get('wifi-role-rows');
  assert.equal(list.tabIndex,0);
  assert.equal(list.children.length,128);
  assert.equal(list.firstElementChild.querySelectorAll('li').length,14);
  const filter = get('wifi-band-filter');
  filter.selectedIndex = 1;
  filter.dispatchEvent(new dom.window.Event('change'));
  assert.equal(get('wifi-hardware-rows').children.length,1);
  assert.equal(list.children.length,128);
  hardware.interface_roles = [{phy:1,roles:['ap']}];
  await timers.advance(1);
  assert.equal(list.textContent,'Adapter 1Access point');
  const adapter = get('wifi-phy-filter');
  adapter.value = '0';
  adapter.dispatchEvent(new dom.window.Event('change'));
  assert.ok(get('wifi-roles').hidden);
  assert.equal(list.children.length,0);
});

test('Wi-Fi roles ignore unknown names, duplicate reports and invalid software claims', async t => {
  const timers = controlTimers(t);
  const a = {phy:2,roles:['client']};
  const hardware = {state:'reported',bands:[],interface_roles:[
    a,a,{phy:false,roles:['mesh']},{phy:0,roles:['client','client']},
    {phy:1,roles:['ap','private','__proto__'],software:['ap','mesh']},
    {phy:3,roles:['ocb'],software:'ocb'},{phy:4,roles:[['client']]},
    {phy:5,roles:['mesh',...Array(20).fill('unknown')]},
  ]};
  const {root} = mount(t, () => ({...empty,wifi_hardware:hardware,receiver_paths:pathView()}));
  await tick();
  const list = root.getElementById('wifi-role-rows');
  assert.equal(list.textContent,'Adapter 1Access pointAdapter 3OCB');
  for (const invalid of [Array(129).fill(a), true, undefined]) {
    hardware.interface_roles = invalid;
    await timers.advance(1);
    assert.ok(root.getElementById('wifi-roles').hidden);
    assert.equal(list.children.length,0);
  }
});

test('adapter queues keep limits separate from partial and out-of-range readings', async t => {
  const timers = controlTimers(t);
  const a = {phy:0,backlog_packets:0,packet_limit:128,backlog_bytes:0,memory_limit_bytes:65536};
  const b = {phy:8,packet_limit:0,quantum_bytes:300,flow_buckets:64};
  const hardware = {state:'reported', bands:[], tx_queues:[a,b]};
  const data = {...empty, wifi_hardware:hardware, receiver_paths:pathView()};
  const {root,dom,requests} = mount(t, () => data);
  await tick();
  const get = id => root.getElementById(id);
  const box = get('wifi-adapter-queues');
  const list = get('wifi-adapter-queue-rows');
  const filter = get('wifi-phy-filter');
  const before = requests.length;
  assert.equal(get('go-sources').textContent,'View adapter queues');
  get('go-sources').click();
  assert.equal(root.activeElement,get('wifi-adapter-queue-title'));
  assert.ok(box.open && !box.hidden);
  assert.equal(list.children.length,2);
  assert.equal(list.querySelectorAll('meter').length,1);
  assert.equal(list.querySelector('meter').getAttribute('aria-valuetext'),'0 of 128');
  assert.match(list.textContent,/Bytes queued0Memory limit/);
  filter.value = '8';
  filter.dispatchEvent(new dom.window.Event('change'));
  assert.equal(requests.length,before);
  assert.equal(list.textContent,'Adapter 8Packet limit0Bytes per flow per round300Flow buckets64');
  assert.ok(box.open);
  hardware.tx_queues = [a,a,{...b,backlog_packets:4,packet_limit:2,backlog_bytes:0xffffffff,
    quantum_bytes:true,flow_buckets:-1,memory_limit_bytes:2**32}];
  await timers.advance(1);
  assert.equal(list.textContent.replace(/[^a-z0-9]/gi,''),'Adapter8Packetswaiting4Packetlimit2Bytesqueued4294967295');
  assert.equal(list.querySelector('meter'),null);
  hardware.tx_queues = [a];
  await timers.advance(1);
  assert.ok(!box.open && !box.hidden);
  assert.match(get('wifi-phy-status').textContent,/Adapter 8.*Showing all adapters/);
  assert.equal(root.activeElement,get('wifi-adapter-queue-title'));
  box.open = true;
  hardware.state = 'stale';
  await timers.advance(1);
  assert.ok(box.hidden && !box.open);
  assert.equal(list.children.length,0);
});

test('physical radio ranges stay with their adapter even without channel or antenna tables', async t => {
  const timers = controlTimers(t);
  const a = {phy:0, index:0, ranges_khz:[[902500,928000]], antennas:1};
  const b = {phy:8, index:0, ranges_khz:[[2400000,2500000]], antennas:2};
  const c = {phy:8, index:1, ranges_khz:[[5150000,5895000],[5925000,7125000]], antennas:null};
  const hardware = {state:'reported', bands:[], physical_radios:[a,b,c]};
  const data = {...empty, wifi_hardware:hardware, receiver_paths:pathView()};
  const {root,dom,requests} = mount(t, () => data);
  await tick();
  const get = id => root.getElementById(id);
  const action = get('go-sources');
  const list = get('wifi-physical-list');
  const filter = get('wifi-phy-filter');
  const before = requests.length;
  assert.equal(action.textContent,'View Wi-Fi radios');
  action.click();
  assert.equal(root.activeElement,get('wifi-hardware-title'));
  assert.equal(list.children.length,3);
  assert.match(list.firstElementChild.textContent,/Adapter 0 · Radio 0.*902\.5 – 928 MHz1 antenna$/);
  filter.value = '8';
  filter.dispatchEvent(new dom.window.Event('change'));
  assert.equal(requests.length,before);
  assert.equal(list.children.length,2);
  assert.match(list.textContent,/Adapter 8 · Radio 0.*2 antennasAdapter 8 · Radio 1/);
  assert.equal(list.lastElementChild.querySelectorAll('span').length,2);
  assert.ok(get('wifi-hardware-table').hidden);
  assert.match(get('wifi-phy-status').textContent,/No channel list/);
  hardware.physical_radios = [a,b,b,{...c,ranges_khz:[[9,8],[0,true]],antennas:33}];
  await timers.advance(1);
  assert.equal(list.children.length,1);
  assert.match(list.textContent,/Radio 1No frequency range reported$/);
  hardware.physical_radios = [a];
  await timers.advance(1);
  assert.ok(filter.closest('[hidden]'));
  assert.match(get('wifi-phy-status').textContent,/Adapter 8.*all adapters/);
  assert.equal(list.children.length,1);
  hardware.state = 'stale';
  await timers.advance(1);
  assert.ok(get('wifi-physical').hidden);
  assert.equal(list.children.length,0);
});

test('inventory-only overview leads to the local driver and yields to readings', async t => {
  const hardware = { state:'reported', bands:[{phy:0,band:'5 GHz',low_khz:5180000,high_khz:5180000,reported:1,disabled:1}] };
  let snapshot = {...empty, wifi_hardware:hardware, receiver_paths:pathView()};
  const {root, requests} = mount(t, () => snapshot);
  await tick();
  const get = id => root.getElementById(id);
  const action = get('go-sources');
  const before = requests.length;
  assert.equal(action.textContent, 'View Wi-Fi bands');
  assert.match(get('trend-empty-detail').textContent, /each adapter supports.*saved Wi-Fi results or a Bluetooth count/);
  assert.doesNotMatch(get('trend-empty-detail').textContent, /Settings/);
  assert.equal(get('measure-power').textContent, 'No report');
  action.click();
  assert.equal(requests.length, before);
  assert.equal(root.activeElement, get('wifi-hardware-title'));
  assert.equal(get('wifi-hardware-title').getAttribute('aria-describedby'), 'wifi-hardware-status');
  assert.equal(get('wifi-band-viz').hidden, false);
  snapshot = empty;
  get('refresh').click();
  await tick();
  assert.equal(get('wifi-hardware').hidden, true);
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(root.activeElement.closest('[hidden]'), null);
  get('tab-overview').click();
  for (const [view, label] of [
    [{...empty, wifi_hardware:{...hardware,state:'stale'}},'View data sources'],
    [{...empty, wifi_hardware:{...hardware,bands:[]}},'View data sources'],
    [{...empty, wifi_hardware:hardware,ble:{state:'fresh',count:0}},'View Bluetooth'],
    [{...live,wifi_hardware:hardware},'View Wi-Fi'],
  ]) {
    snapshot = view;
    get('refresh').click();
    await tick();
    assert.equal(action.textContent, label);
  }
});

test('Overview leads with available Wi-Fi readings until activity history arrives', async t => {
  const snapshot = { ...empty, wifi_sources: structuredClone(live.wifi_sources) };
  const { root } = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const update = async () => { get('refresh').click(); await tick(); };
  await tick();
  const plot = get('overview-wifi-plot');
  assert.equal(get('trend-title').textContent, 'Wi-Fi results by channel');
  assert.equal(plot.getAttribute('aria-labelledby'), 'trend-title');
  assert.equal(get('overview-wifi-title').hidden, true);
  assert.equal(get('trend-empty').hidden, false);
  snapshot.trends = live.trends;
  await update();
  assert.equal(get('trend-title').textContent, 'Nearby activity');
  assert.equal(get('trend-empty').hidden, true);
  assert.equal(plot.getAttribute('aria-labelledby'), 'overview-wifi-title');
  assert.equal(get('overview-wifi-title').hidden, false);
  snapshot.trends = [];
  const iface = snapshot.wifi_sources[0].interfaces[0];
  iface.channels = [];
  delete iface.survey[0].busy_pct;
  await update();
  assert.equal(get('trend-title').textContent, 'Operating channel noise');
  assert.equal(get('noise-preview').getAttribute('aria-labelledby'), 'trend-title');
  snapshot.wifi_sources = [];
  await update();
  assert.equal(get('trend-title').textContent, 'Nearby activity');
  assert.equal(get('noise-preview').hidden, true);
  assert.equal(get('noise-title').hidden, false);
});

test('Wi-Fi plots driver inventory even when the cache is empty and removes it when stale', async t => {
  let state = 'reported';
  const wifi = { id: 'Home Assistant', state: 'waiting', backend: 'nl80211', interfaces: [] };
  const inventory = [{ phy: 0, band: '5 GHz', low_khz: 5180000, high_khz: 5320000, reported: 8, disabled: 2 }];
  const { root } = mount(t, () => ({ ...empty, wifi_sources: [wifi], wifi_hardware: { state, bands: inventory, checked_at: empty.at } }));
  await tick();
  const overview = root.querySelector('#overview-wifi-plot');
  assert.equal(overview.hidden, false);
  assert.match(overview.textContent, /Wi-Fi bands.*Striped sections show disabled frequencies.*0 to 8 frequencies/i);
  assert.match(root.querySelector('#signal-detail').textContent, /don’t show channel activity.*transmit/);
  assert.equal(overview.querySelector('meter').value, 6);
  assert.equal(overview.querySelector('meter').max, 8);
  assert.equal(root.querySelector('#trend').childElementCount, 0);
  root.querySelector('#go-sources').click();
  assert.equal(root.querySelector('#wifi-channel-viz').hidden, true);
  const inventoryPlot = root.querySelector('#wifi-band-viz');
  assert.equal(inventoryPlot.hidden, false);
  assert.match(root.querySelector('#wifi-hardware-status').textContent, /settings don’t show channel activity/);
  assert.match(inventoryPlot.textContent, /6 of 8/);
  assert.match(inventoryPlot.querySelector('meter').getAttribute('aria-valuetext'), /6 frequencies, 8 listed · 2 disabled/);
  assert.equal(inventoryPlot.querySelector('meter').value, 6);
  const flags = root.querySelector('#wifi-hardware-rows');
  const hint = root.querySelector('#wifi-count-missing');
  const restrictions = () => [...flags.querySelectorAll('dl div')].map(pair =>
    [pair.querySelector('dt').textContent, pair.querySelector('dd').textContent]);
  assert.deepEqual(restrictions(), [['Limits on starting transmissions', '—'], ['Require radar detection', '—']]);
  assert.equal(hint.hidden, false);
  assert.doesNotMatch(inventoryPlot.textContent, /radar detection/);
  for (const [no_ir, radar_required, expected] of [
    [0, 0, ['0', '0']],
    [8, 8, ['8', '8']],
    [0, 9, ['0', '—']],
    [9, -1, ['—', '—']],
    [true, '0', ['—', '—']],
  ]) {
    Object.assign(inventory[0], { no_ir, radar_required });
    root.querySelector('#refresh').click();
    await tick();
    assert.deepEqual(restrictions().map(([, count]) => count), expected);
    assert.equal(hint.hidden, !expected.includes('—'));
  }
  state = 'stale';
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(inventoryPlot.hidden, true);
  assert.equal(inventoryPlot.querySelectorAll('meter').length, 0);
  assert.equal(overview.hidden, true);
  assert.equal(overview.querySelectorAll('meter').length, 0);
});

test('Overview opens the exact band and retains focus by radio and frequency through updates', async t => {
  const timers = controlTimers(t);
  const a = { band: 'Band 9', phy: 0, low_khz: 1300000, high_khz: 1300000, reported: 1, disabled: 0 };
  const b = { ...a, low_khz: 1300125, high_khz: 1300125 };
  const c = { ...b, phy: 3 };
  const hardware = { state: 'reported', bands: [a, b, c], checked_at: empty.at };
  const { root, requests } = mount(t, () => ({ ...empty, wifi_hardware: hardware }));
  await tick();
  const get = id => root.getElementById(id);
  const buttons = () => [...get('overview-wifi-bars').querySelectorAll('button')];
  assert.equal(buttons().length, 3);
  assert.equal(get('overview-wifi-note').textContent,
    'None of the frequencies shown are disabled. Bars run from 0 to 1 frequency.');
  buttons()[1].focus();
  hardware.bands = [c, a, b];
  await timers.advance(1);
  assert.equal(root.activeElement, buttons()[2]);
  const before = requests.length;
  root.activeElement.click();
  assert.equal(requests.length, before);
  assert.equal(root.activeElement, get('wifi-hardware-title'));
  assert.equal(get('wifi-band-filter').value, JSON.stringify(['Band 9', 1300125]));
  assert.match(get('wifi-band-summary').textContent, /0–1 frequency$/);
  assert.equal(get('wifi-hardware-rows').children.length, 2);
  const back = get('wifi-hardware-title').nextElementSibling;
  hardware.bands = [a, b, c];
  await timers.advance(1);
  back.click();
  assert.equal(root.activeElement, buttons()[1]);
  buttons()[1].click();
  hardware.bands = [a, c];
  await timers.advance(1);
  back.click();
  assert.equal(root.activeElement, get('go-sources'));
  hardware.bands = [c, a, b];
  await timers.advance(1);
  buttons()[2].click();
  get('tab-overview').click();
  buttons()[2].focus();
  hardware.bands = [a, c];
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  hardware.bands = [c];
  await timers.advance(1);
  assert.equal(buttons().length, 0);
});

test('Overview pages through every adapter band without reloading or rescaling', async t => {
  const timers = controlTimers(t);
  const bands = Array.from({length:7}, (_, i) => ({
    phy:i,band:i < 4 ? '5 GHz' : '6 GHz',reported:i ? 6 : 24,disabled:i === 4 ? 1 : 0,
    low_khz:i < 4 ? 5180000 : 5955000,high_khz:i < 4 ? 5825000 : 6055000,
  }));
  const hardware = {state:'reported',bands,antennas:[{phy:6,available_rx:1},{phy:8,available_tx:2}]};
  const snapshot = {...empty,wifi_hardware:hardware};
  const {root,requests} = mount(t, () => snapshot);
  await tick();
  const get = id => root.getElementById(id);
  const back = get('overview-band-back'), next = get('overview-band-next');
  const controls = get('overview-band-pages');
  const range = get('overview-band-range');
  assert.equal(range.localName,'output');
  assert.deepEqual([...range.htmlFor], [back.id,next.id]);
  const bars = get('overview-wifi-bars');
  const buttons = () => [...bars.querySelectorAll('button')];
  const before = requests.length;
  const note = () => get('overview-wifi-note').textContent;
  const clearPage = 'None of the frequencies shown are disabled. Bars run from 0 to 24 frequencies.';
  assert.equal(get('signal-status').textContent,'8 Wi-Fi adapters found');
  assert.equal(note(), clearPage);
  assert.equal(controls.hidden,false);
  assert.equal(back.getAttribute('aria-disabled'),'true');
  back.click();
  assert.equal(range.textContent,'Rows 1–3 of 7');
  next.focus();
  next.click();
  assert.equal(root.activeElement,next);
  assert.equal(range.textContent,'Rows 4–6 of 7');
  assert.deepEqual(buttons().map(b => b.dataset.radio),['3','4','5']);
  assert.equal(note(), 'Striped sections show disabled frequencies. Only the total includes them. Bars run from 0 to 24 frequencies.');
  assert.deepEqual([...bars.querySelectorAll('meter')].map(m => [m.value,m.max]),[[6,24],[5,24],[6,24]]);
  next.click();
  assert.equal(next.getAttribute('aria-disabled'),'true');
  next.click();
  assert.equal(range.textContent,'Row 7 of 7');
  assert.equal(note(), clearPage);
  assert.equal(bars.children.length,1);
  assert.equal(bars.querySelector('meter').max,24);
  assert.equal(requests.length,before);
  back.click();
  buttons()[1].focus();
  hardware.bands = [bands[4], ...bands.filter(row => row.phy !== 4)];
  await timers.advance(1);
  assert.equal(root.activeElement,buttons()[0]);
  assert.equal(root.activeElement.dataset.radio,'4');
  assert.equal(range.textContent,'Rows 1–3 of 7');
  next.click();
  assert.equal(root.activeElement,next);
  assert.equal(range.textContent,'Rows 4–6 of 7');
  buttons()[2].click();
  assert.equal(get('wifi-band-filter').value,'6 GHz');
  assert.equal(get('wifi-hardware-rows').children.length,3);
  assert.equal(root.activeElement,get('wifi-hardware-title'));
  get('tab-overview').click();
  next.focus();
  next.click();
  hardware.bands = bands.slice(0,4);
  await timers.advance(1);
  assert.equal(range.textContent,'Row 4 of 4');
  assert.equal(root.activeElement,next);
  hardware.bands = bands.slice(0,2);
  await timers.advance(1);
  assert.ok(controls.hidden);
  assert.equal(root.activeElement,get('go-sources'));
  assert.equal(range.textContent,'');
  hardware.bands = bands;
  await timers.advance(1);
  next.focus();
  next.click();
  snapshot.wifi_sources = live.wifi_sources;
  await timers.advance(1);
  assert.equal(root.activeElement,get('go-sources'));
  assert.ok(controls.hidden);
  assert.equal(get('overview-wifi-plot').dataset.kind,'channels');
  snapshot.wifi_sources = [];
  await timers.advance(1);
  assert.equal(range.textContent,'Rows 1–3 of 7');
  hardware.state = 'stale';
  await timers.advance(1);
  assert.ok(controls.hidden);
  assert.equal(range.textContent,'');
  assert.equal(bars.childElementCount,0);
});

test('single-band inventories reach the last adapter and reset between viewers', async t => {
  const hardware = {state:'reported',bands:Array.from({length:128}, (_, phy) => ({
    phy, band:'2.4 GHz', reported:14, disabled:phy === 127 ? 14 : 0,
    low_khz:2412000, high_khz:2484000,
  }))};
  const {root,requests,setViewer} = mount(t, () => ({...empty,wifi_hardware:hardware}));
  const get = id => root.getElementById(id);
  await tick();
  const before = requests.length;
  const seen = [];
  for (let page = 0; page < 43; page++) {
    const rows = [...get('overview-wifi-bars').children];
    assert.ok(rows.length <= 3);
    seen.push(...rows.map(item => item.firstElementChild.textContent));
    get('overview-band-next').click();
  }
  assert.equal(requests.length,before);
  assert.deepEqual(seen,hardware.bands.map(row => '2.4 GHz · Adapter ' + row.phy));
  assert.equal(get('overview-band-range').textContent,'Rows 127–128 of 128');
  assert.equal(get('overview-wifi-bars').lastElementChild.querySelector('meter').value,0);
  assert.equal(get('overview-wifi-bars').querySelector('button'),null);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(get('overview-band-pages').hidden);
  assert.equal(get('overview-wifi-bars').childElementCount,0);
  setViewer({id:'other',is_admin:true});
  await tick();
  assert.equal(get('overview-band-range').textContent,'Rows 1–3 of 128');
});

test('radio details open only matching local interfaces and keep focus tied to the pair', async t => {
  const timers = controlTimers(t);
  const iface = (name, local_phy) => ({name, local_phy, state:'waiting', channels:[], survey:[]});
  const first = iface('radio-17',8);
  const second = iface('radio-4',8);
  const zero = iface('radio-8',0);
  const unknown = iface('radio-6');
  const local = {id:'Home Assistant', backend:'iw', state:'waiting', interface_total:6,
    interfaces:[first,second,zero,unknown]};
  const relay = {...local, id:'relay', interfaces:[first]};
  const hardware = {state:'reported', antennas:[{phy:0, available_rx:2},{phy:6, available_rx:1}],
    bands:[{band:'2.4 GHz', phy:8, low_khz:2412000, high_khz:2484000, reported:14, disabled:0}]};
  const data = {...empty, wifi_hardware:hardware, wifi_sources:[local,relay]};
  const {root,dom,requests} = mount(t, () => data, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const list = get('wifi-interface-list');
  const labels = () => [...list.children].map(item => item.textContent);
  const filter = value => {
    get('wifi-phy-filter').value = value;
    get('wifi-phy-filter').dispatchEvent(new dom.window.Event('change'));
  };
  assert.deepEqual(labels(),['radio-17 · Adapter 8','radio-4 · Adapter 8','radio-8 · Adapter 0']);
  filter('0');
  assert.deepEqual(labels(),['radio-8']);
  filter('6');
  assert.deepEqual(labels(),[]);
  assert.match(get('wifi-interface-note').textContent,/None listed.*4 of 6/);
  filter('8');
  assert.deepEqual(labels(),['radio-17','radio-4']);
  const button = list.lastElementChild;
  button.focus();
  local.interfaces = [second,zero,first,unknown];
  await timers.advance(1);
  assert.equal(list.firstElementChild,button);
  assert.equal(root.activeElement,button);
  const before = requests.length;
  button.click();
  assert.equal(requests.length,before);
  assert.equal(root.activeElement,get('wifi-title'));
  assert.equal(get('wifi-select').value,'Home Assistant:radio-4');
  get('wifi-view-phy').focus();
  second.local_phy = 0;
  await timers.advance(1);
  assert.equal(root.activeElement,get('wifi-title'));
  assert.equal(get('wifi-view-phy').textContent,'View Adapter 0');
  assert.deepEqual(labels(),['radio-17']);
  list.firstElementChild.focus();
  local.interfaces = [second,zero,first,first];
  await timers.advance(1);
  assert.deepEqual(labels(),[]);
  assert.equal(root.activeElement,get('wifi-hardware-title'));
  local.interfaces = [first];
  await timers.advance(1);
  assert.ok(get('wifi-interface-note').hidden);
  assert.deepEqual(labels(),['radio-17']);
  local.state = 'stale';
  await timers.advance(1);
  assert.ok(get('wifi-interfaces').hidden);
  assert.deepEqual(labels(),[]);
});

test('same-name Wi-Fi replacements release both shortcuts even with no channels', async t => {
  const timers = controlTimers(t);
  const iface = {name:'radio-17', local_phy:8, interface_revision:1, state:'waiting', channels:[], survey:[]};
  const source = {id:'Home Assistant', backend:'nl80211', state:'waiting', interfaces:[iface]};
  const data = {...empty, wifi_sources:[source],
    wifi_hardware:{state:'reported', bands:[], antennas:[{phy:8,available_rx:2}]}};
  const {root} = mount(t, () => data, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const list = get('wifi-interface-list');
  const first = list.firstElementChild;
  first.focus();
  iface.channel_revision = 7;
  await timers.advance(1);
  assert.equal(root.activeElement,first);
  iface.interface_revision = 8;
  await timers.advance(1);
  assert.equal(root.activeElement,get('wifi-hardware-title'));
  assert.ok(!first.isConnected);
  assert.equal(list.firstElementChild.textContent,'radio-17');
  const jump = get('wifi-view-phy');
  jump.focus();
  await timers.advance(1);
  assert.equal(root.activeElement,jump);
  iface.interface_revision = 9;
  await timers.advance(1);
  assert.equal(root.activeElement,get('wifi-title'));
  assert.ok(!jump.hidden);
  jump.click();
  assert.equal(root.activeElement, get('wifi-hardware-title'));
  iface.interface_revision = 10;
  await timers.advance(1);
  get('wifi-hardware-title').nextElementSibling.click();
  assert.equal(root.activeElement, get('wifi-title'));
  delete iface.interface_revision;
  await timers.advance(1);
  list.firstElementChild.focus();
  source.backend = 'iw';
  await timers.advance(1);
  assert.equal(root.activeElement,get('wifi-hardware-title'));
});

test('channel shortcut follows explicit local radio numbers only and resets old filters', async t => {
  const timers = controlTimers(t);
  const a = {band:'2.4 GHz', phy:0, low_khz:2412000, high_khz:2484000, reported:14, disabled:0};
  const b = {...a, phy:8};
  const c = {...a, band:'5 GHz', low_khz:5180000, high_khz:5825000};
  const hardware = {state:'reported', bands:[a,b,c], antennas:[{phy:6, available_rx:2}]};
  const iface = {name:'radio-8', local_phy:0, state:'waiting', channels:[], survey:[]};
  const local = {id:'Home Assistant', backend:'nl80211', state:'waiting', interfaces:[iface]};
  const relay = {...local, id:'relay'};
  const data = {...empty, wifi_hardware:hardware, wifi_sources:[local]};
  const {root,dom,requests} = mount(t, () => data, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const jump = get('wifi-view-phy');
  const select = (id,value) => {
    get(id).value = value;
    get(id).dispatchEvent(new dom.window.Event('change'));
  };
  select('wifi-band-filter','5 GHz');
  assert.equal(jump.textContent, 'View Adapter 0');
  const before = requests.length;
  jump.click();
  assert.equal(requests.length, before);
  assert.equal(get('wifi-phy-filter').value,'0');
  assert.equal(get('wifi-band-filter').value,'');
  assert.equal(get('wifi-hardware-rows').children.length,2);
  assert.equal(root.activeElement, get('wifi-hardware-title'));
  data.wifi_sources = [local,relay];
  await timers.advance(1);
  select('wifi-select','relay:radio-8');
  assert.ok(jump.hidden);
  select('wifi-select','Home Assistant:radio-8');
  assert.ok(!jump.hidden);
  jump.focus();
  hardware.state = 'stale';
  await timers.advance(1);
  assert.ok(jump.hidden);
  assert.equal(root.activeElement,get('wifi-title'));
  hardware.state = 'reported';
  for (const id of [9, '0', null, undefined, -1, false]) {
    iface.local_phy = id;
    await timers.advance(1);
    assert.ok(jump.hidden);
    assert.equal(jump.dataset.phy, undefined);
  }
  iface.local_phy = 6;
  local.backend = 'iw';
  await timers.advance(1);
  jump.click();
  assert.equal(get('wifi-phy-filter').value,'6');
  assert.ok(get('wifi-band-viz').hidden);
  assert.ok(!get('wifi-antennas').hidden);
  local.interfaces = [iface, {...iface, local_phy:8}];
  await timers.advance(1);
  assert.ok(jump.hidden);
  local.interfaces = [iface];
  local.state = 'stale';
  await timers.advance(1);
  assert.ok(jump.hidden);
});

test('a missing band can be found on another adapter without transferring the selection', async t => {
  const timers = controlTimers(t);
  const a = {band:'2.4 GHz', phy:0, low_khz:2412000, high_khz:2484000, reported:14, disabled:1};
  const b = {band:'Band 9', phy:0, low_khz:1300125, high_khz:1300125, reported:1, disabled:0};
  const other = {...b,phy:8};
  const adjacent = {...b,low_khz:1300000,high_khz:1300000};
  const hardware = {state:'reported', bands:[a,b,other]};
  const {root,dom,requests,setViewer} = mount(t, () => ({...empty,wifi_hardware:hardware}));
  await tick();
  const get = id => root.getElementById(id);
  get('go-sources').click();
  const radio = get('wifi-phy-filter');
  const band = get('wifi-band-filter');
  const note = get('wifi-band-status');
  const link = get('wifi-band-other');
  const key = JSON.stringify(['Band 9',1300125]);
  const choose = (control,value) => {
    control.value = value;
    control.dispatchEvent(new dom.window.Event('change'));
  };
  choose(radio,'0');
  choose(band,key);
  hardware.bands = [a,adjacent,other];
  await timers.advance(1);
  assert.equal(radio.value,'0');
  assert.equal(band.value,'');
  assert.match(note.textContent,/Adapter 0.*Band 9 · 1,300.125 MHz.*Showing all bands/);
  assert.ok(!link.hidden);
  link.focus();
  setViewer(adminViewer,true,{locale:{number_format:'decimal_comma'}});
  assert.match(link.textContent,/1\.300,125 MHz/);
  const before = requests.length;
  link.click();
  assert.equal(requests.length,before);
  assert.equal(radio.value,'');
  assert.equal(band.value,key);
  assert.equal(root.activeElement,band);
  assert.equal(get('wifi-hardware-rows').children.length,1);
  assert.ok(link.hidden && !note.textContent);
  choose(radio,'0');
  assert.ok(!link.hidden);
  link.focus();
  hardware.bands = [a,adjacent,{...adjacent,phy:8}];
  await timers.advance(1);
  assert.ok(link.hidden);
  assert.equal(root.activeElement,get('wifi-hardware-title'));
  assert.match(note.textContent,/Adapter 0.*Band 9/);
  hardware.bands = [a,b,other];
  await timers.advance(1);
  assert.equal(note.textContent,'');
  assert.equal(band.value,'');
  choose(radio,'');
  choose(band,key);
  hardware.bands = [a];
  await timers.advance(1);
  assert.match(note.textContent,/Band 9.*Showing 2\.4 GHz/);
  assert.ok(link.hidden);
  hardware.state = 'stale';
  await timers.advance(1);
  assert.equal(note.textContent,'');
  assert.equal(link.textContent,'');
});

test('adapter and band filters survive an unrelated unplug and reconnect', async t => {
  const timers = controlTimers(t);
  const a = {band:'2.4 GHz', phy:0, low_khz:2412000, high_khz:2484000, reported:14, disabled:1};
  const b = {...a,phy:8};
  const c = {...a,band:'5 GHz',low_khz:5180000,high_khz:5825000,reported:24};
  const hardware = {state:'reported', bands:[a,b,c], tx_queues:[{phy:0,packet_limit:10},{phy:8,packet_limit:20}]};
  const {dom,root,requests} = mount(t, () => ({...empty, wifi_hardware:hardware}));
  await tick();
  const get = id => root.getElementById(id);
  get('go-sources').click();
  const radio = get('wifi-phy-filter');
  const band = get('wifi-band-filter');
  const choose = (control, value) => {
    control.focus();
    control.value = value;
    control.dispatchEvent(new dom.window.Event('change'));
  };
  choose(radio,'0');
  choose(band,a.band);
  get('wifi-adapter-queues').open = true;
  hardware.tx_queues = hardware.tx_queues.slice(0,1);
  for (const rows of [[a],[b,c,a]]) {
    hardware.bands = rows;
    await timers.advance(1);
    assert.equal(radio.value,'0');
    assert.equal(band.value,a.band);
    assert.ok(!radio.closest('[hidden]') && !band.closest('[hidden]'));
    assert.equal(root.activeElement,band);
    assert.equal(get('wifi-hardware-rows').children.length,1);
    assert.match(get('wifi-band-summary').textContent,/Adapter 0 · 2.4 GHz/);
    assert.ok(get('wifi-adapter-queues').open);
  }
  hardware.bands = [a];
  await timers.advance(1);
  const before = requests.length;
  for (const control of [band,radio]) {
    choose(control,'');
    assert.ok(control.closest('[hidden]'));
    assert.equal(root.activeElement,get('wifi-hardware-title'));
  }
  assert.equal(requests.length,before);
  hardware.bands = [b,c,a];
  await timers.advance(1);
  assert.equal(get('wifi-hardware-rows').children.length,3);
  assert.equal(radio.value,'');
  assert.equal(band.value,'');
});

test('radio selection scopes bands and antennas without fetching or rescaling', async t => {
  const timers = controlTimers(t);
  const a = { band:'2.4 GHz', phy:0, low_khz:2412000, high_khz:2484000,
    reported:14, disabled:1, shared_centers:11 };
  const b = { ...a, phy:7, reported:11, disabled:0 };
  const c = { ...a, band:'5 GHz', reported:24, disabled:6, shared_centers:0, low_khz:5180000, high_khz:5825000 };
  const hardware = { state:'reported', bands:[b,a,c], checked_at:empty.at,
    antennas:[{phy:12,available_tx:3},{phy:0,available_rx:1}] };
  const { dom, root, requests, setViewer } = mount(t, () => ({ ...empty, wifi_hardware:hardware }));
  await tick();
  const get = id => root.getElementById(id);
  get('go-sources').click();
  await tick();
  const radio = get('wifi-phy-filter');
  const band = get('wifi-band-filter');
  const note = get('wifi-phy-status');
  const rows = get('wifi-hardware-rows');
  const antennas = get('wifi-antenna-rows');
  const select = (el, value) => {
    el.value = value;
    el.dispatchEvent(new dom.window.Event('change'));
  };
  const before = requests.length;
  assert.deepEqual([...radio.options].map(opt => opt.text), ['All adapters','Adapter 0','Adapter 7','Adapter 12']);
  radio.focus();
  select(radio, '0');
  assert.equal(antennas.rows.length, 1);
  assert.equal(antennas.rows[0].cells[0].textContent, '0');
  assert.equal(rows.children.length, 2);
  assert.match(rows.textContent, /11 shared · 2 only on this adapter/);
  select(band, '5 GHz');
  assert.equal(rows.children.length, 1);
  assert.match(get('wifi-band-summary').textContent, /Adapter 0 · 5 GHz/);
  select(radio, '7');
  assert.equal(band.value, '');
  assert.equal(get('wifi-band-control').hidden, true);
  assert.equal(get('wifi-band-bars').querySelector('meter').max, 24);
  assert.equal(antennas.rows.length, 0);
  assert.match(note.textContent, /Adapter 7.*antenna/);
  select(radio, '12');
  assert.equal(get('wifi-band-viz').hidden, true);
  assert.equal(rows.children.length, 0);
  assert.equal(antennas.rows[0].cells[0].textContent, '12');
  assert.match(note.textContent, /Adapter 12 reports antennas only/);
  assert.equal(requests.length, before);
  hardware.bands = [c,b,a];
  await timers.advance(1);
  assert.equal(radio.value, '12');
  assert.equal(root.activeElement, radio);
  hardware.antennas = [];
  await timers.advance(1);
  assert.equal(radio.value, '');
  assert.equal(rows.children.length, 3);
  assert.match(note.textContent, /Adapter 12.*Showing all adapters/);
  select(radio, '7');
  get('tab-overview').click();
  get('overview-wifi-bars').querySelector('button[data-radio="0"]').click();
  assert.equal(radio.value, '');
  assert.equal(band.value, '5 GHz');
  select(radio, '7');
  hardware.bands = [a,c];
  radio.focus();
  await timers.advance(1);
  assert.equal(get('wifi-phy-control').hidden, true);
  assert.equal(root.activeElement, get('wifi-hardware-title'));
  assert.match(note.textContent, /Adapter 7.*Showing all adapters/);
  hardware.bands = [a,b,c];
  await timers.advance(1);
  assert.equal(note.hidden, true);
  assert.equal(radio.value, '');
  select(radio, '7');
  setViewer({id:'another-admin',is_admin:true});
  await tick();
  assert.equal(radio.value, '');
  assert.equal(rows.children.length, 3);
  select(radio, '0');
  hardware.state = 'stale';
  await timers.advance(1);
  assert.equal(radio.value, '');
  assert.equal(note.textContent, '');
  assert.equal(rows.children.length, 0);
});

test('Wi-Fi frequency counts share a scale across radios, views and band filters', async t => {
  const timers = controlTimers(t);
  const a = { band: '2.4 GHz', phy: 0, low_khz: 2412000, high_khz: 2484000, reported: 14, disabled: 1, shared_centers: 11 };
  const b = { ...a, phy: 7, reported: 11, disabled: 0 };
  const c = { ...a, band: '5 GHz', reported: 24, disabled: 6, shared_centers: 0, low_khz: 5180000, high_khz: 5825000 };
  const hardware = { state: 'reported', bands: [a, b, c], checked_at: empty.at };
  const { dom, root, requests, setViewer } = mount(t, () => ({ ...empty, wifi_hardware: hardware }));
  await tick();
  const get = id => root.getElementById(id);
  const meters = id => [...get(id).querySelectorAll('meter')].map(m => [m.value, m.max]);
  const all = [[13, 24], [11, 24], [18, 24]];
  const checkSegments = (id, rows, max) => {
    const scales = [...get(id).querySelectorAll('.band-scale')];
    assert.equal(scales.length, rows.length);
    for (const [i, scale] of scales.entries()) {
      const meter = scale.querySelector('meter');
      const stripes = scale.querySelector('i');
      const { reported, disabled } = rows[i];
      assert.equal(meter.value, reported - disabled);
      assert.equal(meter.max, max);
      assert.equal(Boolean(stripes), disabled > 0);
      const extent = parseFloat(scale.style.getPropertyValue('--count-width'));
      assert.ok(Math.abs(extent - 100 * meter.value / max) < .001);
      if (!stripes) continue;
      assert.equal(stripes.getAttribute('aria-hidden'), 'true');
      assert.ok(Math.abs(parseFloat(stripes.style.width) - 100 * disabled / max) < .001);
    }
  };
  checkSegments('overview-wifi-bars', hardware.bands, 24);
  assert.deepEqual(meters('overview-wifi-bars'), all);
  get('go-sources').click();
  await tick();
  const filter = get('wifi-band-filter');
  const select = value => {
    filter.value = value;
    filter.dispatchEvent(new dom.window.Event('change'));
  };
  assert.deepEqual([...filter.options].map(option => option.textContent), ['All bands', '2.4 GHz', '5 GHz']);
  assert.deepEqual(meters('wifi-band-bars'), all);
  const count = requests.length;
  filter.focus();
  select(a.band);
  assert.equal(requests.length, count);
  assert.equal(root.activeElement, filter);
  assert.deepEqual(meters('wifi-band-bars'), all.slice(0, 2));
  checkSegments('wifi-band-bars', [a, b], 24);
  const labels = id => [...get(id).querySelectorAll('li > span:first-child')].map(el => el.textContent);
  assert.deepEqual(labels('wifi-band-bars'), ['Adapter 0', 'Adapter 7']);
  assert.deepEqual(labels('overview-wifi-bars'), ['2.4 GHz · Adapter 0', '2.4 GHz · Adapter 7', '5 GHz · Adapter 0']);
  assert.equal(get('wifi-band-bars').querySelector('meter').getAttribute('aria-label'), '2.4 GHz · Adapter 0: 13 of 14');
  assert.deepEqual(meters('overview-wifi-bars'), all);
  assert.equal(get('wifi-hardware-rows').children.length, 2);
  assert.match(get('wifi-hardware-rows').textContent, /11 shared · 2 only on this adapter/);
  assert.doesNotMatch(get('wifi-hardware-rows').textContent, /5 GHz/);
  hardware.bands = [c, b, a];
  await timers.advance(1);
  assert.equal(filter.value, a.band);
  assert.deepEqual(meters('wifi-band-bars'), [[11, 24], [13, 24]]);
  select(c.band);
  assert.match(get('wifi-band-summary').textContent, /5 GHz/);
  assert.deepEqual(meters('wifi-band-bars'), [[18, 24]]);
  hardware.bands = [a, b];
  await timers.advance(1);
  assert.equal(filter.value, '');
  assert.ok(get('wifi-band-control').hidden);
  assert.equal(root.activeElement, get('wifi-hardware-title'));
  assert.deepEqual(meters('wifi-band-bars'), [[13, 14], [11, 14]]);
  hardware.bands = [a, b, { ...c, band: 'Other band 17', disabled: 24 }];
  await timers.advance(1);
  select('Other band 17');
  assert.deepEqual(meters('wifi-band-bars'), [[0, 24]]);
  checkSegments('wifi-band-bars', [hardware.bands[2]], 24);
  assert.ok(get('wifi-comparison').hidden);
  hardware.bands = [a, b, { ...c, band: 'Band 9', low_khz: 1300000, high_khz: 1300000, reported: 1, disabled: 0 },
    { ...c, band: 'Band 9', low_khz: 1300125, high_khz: 1300125, reported: 1, disabled: 0 }];
  await timers.advance(1);
  assert.equal(filter.value, '');
  assert.equal(filter.options.length, 4);
  assert.notEqual(filter.options[2].value, filter.options[3].value);
  select(filter.options[2].value);
  assert.deepEqual(meters('wifi-band-bars'), [[1, 14]]);
  assert.match(get('wifi-band-summary').textContent, /Band 9.*MHz.*0–14 frequencies/);
  const selectedKey = filter.options[3].value;
  select(selectedKey);
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  assert.equal(filter.value, selectedKey);
  assert.match(get('wifi-band-summary').textContent, /Band 9 · 1\.300,125 MHz/);
  assert.deepEqual(meters('wifi-band-bars'), [[1, 14]]);
  hardware.state = 'stale';
  await timers.advance(1);
  assert.deepEqual(meters('wifi-band-bars'), []);
  assert.equal(filter.value, '');
  assert.equal(get('wifi-band-summary').textContent, '');
  assert.equal(get('wifi-band-key').textContent, '');
  assert.equal(get('wifi-band-bars').querySelector('.band-scale'), null);
  hardware.state = 'reported';
  await timers.advance(1);
  select(a.band);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(filter.value, '');
  assert.equal(get('wifi-hardware-rows').textContent, '');
});

test('short Wi-Fi inventories expand and large inventories retain bounded scrolling', async t => {
  const bands = Array.from({ length: 13 }, (_, phy) => ({
    phy, band: '5 GHz', low_khz: 5180000, high_khz: 5320000, reported: 8, disabled: 2,
  }));
  const hardware = { state: 'reported', bands, checked_at: empty.at };
  const { root } = mount(t, () => ({ ...empty, wifi_hardware: hardware, wifi_sources: [{ id: 'Home Assistant', state: 'waiting', backend: 'nl80211', interfaces: [] }] }));
  await tick();
  root.querySelector('#go-sources').click();
  const table = root.querySelector('#wifi-hardware-table');
  for (const size of [13, 3, 4, 2]) {
    hardware.bands = bands.slice(0, size);
    root.querySelector('#refresh').click();
    await tick();
    assert.equal(table.hasAttribute('data-compact'), size <= 3);
    assert.equal(table.tabIndex, size <= 3 ? -1 : 0);
    assert.equal(table.querySelectorAll('li dl').length, size);
    assert.equal(root.querySelectorAll('#wifi-band-bars meter').length, Math.min(12, size));
    assert.equal(root.querySelector('#wifi-band-summary').textContent.includes('First 12 of 13'), size > 12);
  }
});

test('Wi-Fi compares only complete current multi-radio center counts', async t => {
  const base = { phy: 0, band: '2.4 GHz', low_khz: 2412000, high_khz: 2484000, reported: 14, disabled: 1, shared_centers: 11 };
  const second = { ...base, phy: 7, reported: 11, disabled: 0 };
  const hardware = { state: 'reported', bands: [base, second], checked_at: empty.at };
  const { root } = mount(t, () => ({ ...empty, wifi_hardware: hardware }));
  await tick();
  root.querySelector('#go-sources').click();
  const caption = root.querySelector('#wifi-comparison');
  const rows = root.querySelector('#wifi-hardware-rows');
  assert.equal(caption.hidden, false);
  assert.equal(root.getElementById('wifi-band-guide').hidden, false);
  assert.equal(root.getElementById('wifi-limit-guide').hidden, true);
  assert.match(rows.textContent, /11 shared · 2 only on this adapter/);
  assert.match(rows.textContent, /11 shared · 0 only on this adapter/);
  for (const change of [{phy: 0}, {shared_centers: undefined}, {shared_centers: 10}, {shared_centers: 12},
    {shared_centers: -1}, {shared_centers: true}, {shared_centers: '11'}]) {
    hardware.bands = [base, {...second, ...change}];
    root.querySelector('#refresh').click();
    await tick();
    assert.equal(caption.hidden, true);
    assert.doesNotMatch(rows.textContent, /shared/);
    assert.match(rows.textContent, /14 listed/);
  }
  hardware.bands = [base, second, {...second, phy: 10}];
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(caption.hidden, false);
  hardware.state = 'stale';
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(caption.hidden, true);
  assert.equal(rows.textContent, '');
});

function reportedLimit(rows, label) {
  const term = [...rows.querySelectorAll('dt')].find(node => node.textContent === label);
  if (!term) return undefined;
  const reading = term.nextElementSibling;
  return [reading.firstChild.textContent, reading.querySelector('small').textContent];
}

test('local radio modes are scoped to a role, hide bad rows and expire with inventory', async t => {
  const band = { phy: 0, band: '5 GHz', low_khz: 5180000, high_khz: 5825000,
    reported: 24, disabled: 4, no_ir: 8, radar_required: 12 };
  const hardware = { state: 'reported', bands: [band], checked_at: empty.at };
  const { root } = mount(t, () => ({ ...empty, wifi_hardware: hardware }));
  await tick();
  root.querySelector('#go-sources').click();
  const view = () => root.querySelector('#wifi-hardware-rows .wifi-modes');
  const refresh = async modes => {
    band.modes_by_role = modes;
    root.querySelector('#refresh').click();
    await tick();
  };
  assert.equal(view(), null);
  band.band_modes = ['vht', 'ht'];
  await refresh(undefined);
  assert.equal(view().textContent, 'No role listedWi-Fi 4, Wi-Fi 5');
  for (const bad of [[], ['ht', 'ht'], ['he'], ['ht', 'fake'], 'ht']) {
    band.band_modes = bad;
    await refresh({ap: ['he']});
    assert.equal(view().textContent, 'Access pointWi-Fi 6');
  }
  band.band_modes = ['ht'];
  band.band = '6 GHz';
  await refresh(undefined);
  assert.equal(view(), null);
  band.band = '5 GHz';
  const modes = {ap: ['he'], client: ['he','eht'], mesh: ['he','eht','uhr'], unknown: ['he']};
  await refresh(modes);
  assert.deepEqual([...view().children].map(el => el.textContent),
    ['No role listedWi-Fi 4','ClientWi-Fi 6, Wi-Fi 7','Access pointWi-Fi 6','MeshWi-Fi 6, Wi-Fi 7, UHR']);
  delete band.band_modes;
  for (const invalid of [null, [], ['eht'], ['he','he'], ['fake'], 'he']) {
    await refresh({client: invalid, ap: ['he']});
    assert.equal(view().textContent, 'Access pointWi-Fi 6');
  }
  hardware.state = 'stale';
  await refresh(modes);
  assert.equal(view(), null);
});

test('band stream counts need matching modes and never imply a role or width', async t => {
  const band = { phy: 2, band:'5 GHz', low_khz:5180000, high_khz:5825000,
    reported:24, disabled:0, no_ir:0, radar_required:0, band_modes:['ht','vht'],
    band_streams:{ht:{rx:2,tx:5},vht:{rx:8,tx:2},he:{rx:4,tx:4}} };
  const hardware = { state:'reported', bands:[band], checked_at:empty.at };
  const { root } = mount(t, () => ({ ...empty, wifi_hardware:hardware }));
  await tick();
  root.querySelector('#go-sources').click();
  const rows = () => [...root.querySelectorAll('#wifi-hardware-rows details tr')]
    .map(row => [...row.cells].map(cell => cell.textContent));
  const refresh = async () => { root.querySelector('#refresh').click(); await tick(); };
  const head = ['Mode','Receive','Send'];
  assert.equal(root.querySelector('#wifi-hardware-rows table').getAttribute('aria-label'),
    'Streams by mode, 5 GHz, Adapter 2');
  assert.deepEqual(rows(), [head,['Wi-Fi 4','2','—'],['Wi-Fi 5','8','2']]);
  band.band_modes = ['ht'];
  await refresh();
  assert.deepEqual(rows(), [head,['Wi-Fi 4','2','—']]);
  band.band_modes = ['ht','ht'];
  await refresh();
  assert.deepEqual(rows(), []);
  band.band_modes = ['ht','vht'];
  band.band = '6 GHz';
  await refresh();
  assert.deepEqual(rows(), []);
  band.band = '5 GHz';
  hardware.state = 'stale';
  await refresh();
  assert.deepEqual(rows(), []);
});

test('Wi-Fi 7 stream limits require the matching role, generation and band', async t => {
  const limits = {80:{rx:4,tx:2},160:{rx:2,tx:1},320:{rx:1,tx:9},'80+80':{rx:4,tx:4}};
  const band = { phy: 2, band:'6 GHz', low_khz:5955000, high_khz:7115000,
    reported:59, disabled:0, no_ir:0, radar_required:0,
    modes_by_role:{client:['he','eht'],ap:['he'],mesh:['eht']},
    he_streams:{client:{80:{rx:2,tx:1},320:{rx:4,tx:4}}},
    eht_streams:{client:limits,ap:limits,mesh:limits} };
  const hardware = { state:'reported', bands:[band], checked_at:empty.at };
  const { root } = mount(t, () => ({ ...empty, wifi_hardware:hardware }));
  await tick();
  root.querySelector('#go-sources').click();
  const tables = () => [...root.querySelectorAll('#wifi-hardware-rows details')];
  const rows = table => [...table.querySelectorAll('tbody tr')].map(tr => tr.textContent);
  const refresh = async () => { root.querySelector('#refresh').click(); await tick(); };
  const [he, eht] = tables();
  assert.deepEqual(tables().map(node => node.querySelector('table').getAttribute('aria-label')),
    ['Wi-Fi 6 spatial streams, 6 GHz, Adapter 2', 'Wi-Fi 7 spatial streams, 6 GHz, Adapter 2']);
  assert.deepEqual(rows(he), ['ClientUp to 80 MHz21']);
  assert.deepEqual(rows(eht), ['ClientUp to 80 MHz42','Client160 MHz21','Client320 MHz1—']);
  band.band = '5 GHz';
  band.low_khz = 5180000;
  band.high_khz = 5825000;
  delete band.he_streams;
  await refresh();
  assert.equal(tables().length, 1);
  assert.equal(tables()[0].querySelector('summary').textContent, 'Wi-Fi 7 spatial streams');
  assert.deepEqual(rows(tables()[0]), ['ClientUp to 80 MHz42','Client160 MHz21']);
  hardware.state = 'stale';
  await refresh();
  assert.equal(tables().length, 0);
});

test('Wi-Fi 6 stream limits preserve focus on refresh and clear on adapter removal', async t => {
  const band = { phy: 0, band: '5 GHz', low_khz: 5180000, high_khz: 5825000,
    reported: 24, disabled: 4, no_ir: 8, radar_required: 12,
    modes_by_role: {client:['he'], mesh:['uhr'], ap:['he','he']},
    he_streams: {client: {80:{rx:2, tx:1},160:{rx:9, tx:2}, '80+80':{rx:0, tx:'2'},320:{rx:8}},
      mesh:{80:{rx:1}}, ap:{80:{rx:1}}, unknown:{80:{tx:1}}} };
  const hardware = { state:'reported', bands:[band], checked_at: empty.at };
  const { root } = mount(t, () => ({ ...empty, wifi_hardware: hardware }));
  await tick();
  root.querySelector('#go-sources').click();
  const view = () => root.querySelector('#wifi-hardware-rows details');
  const summary = view().querySelector('summary');
  summary.focus();
  summary.click();
  const rows = () => [...view().querySelectorAll('tbody tr')].map(tr => [...tr.cells].map(cell => cell.textContent));
  assert.deepEqual(rows(), [['ClientUp to 80 MHz','2','1'],['Client160 MHz','—','2']]);
  const refresh = async () => { root.querySelector('#refresh').click(); await tick(); };
  await refresh();
  assert.equal(root.activeElement === summary, true);
  assert.ok(view().open);
  band.he_streams.client[80].rx = 4;
  await refresh();
  assert.equal(rows()[0][1], '4');
  assert.equal(root.activeElement === summary, true);
  assert.ok(view().open);
  hardware.bands = [];
  await refresh();
  assert.equal(view(), null);
});

test('stream tables stay with a unique radio, band and generation across changing polls', async t => {
  const band = { phy: 2, band:'5 GHz', low_khz:5180000, high_khz:5825000,
    reported:24, disabled:0, no_ir:0, radar_required:0,
    modes_by_role:{client:['he','eht']}, he_streams:{client:{80:{rx:1,tx:1}}},
    eht_streams:{client:{80:{rx:2,tx:2}}} };
  const other = { ...band, phy:7 };
  const six = { ...band, band:'6 GHz', low_khz:5955000, high_khz:7115000 };
  const hardware = { state:'reported', bands:[band,other,six], checked_at:empty.at };
  const { root, setViewer } = mount(t, () => ({ ...empty, wifi_hardware:hardware }));
  await tick();
  root.querySelector('#go-sources').click();
  const items = () => [...root.querySelectorAll('#wifi-hardware-rows > li')];
  const refresh = async bands => {
    hardware.bands = bands;
    root.querySelector('#refresh').click();
    await tick();
  };
  const original = items()[0];
  const [he,eht] = original.querySelectorAll('details');
  const summary = eht.querySelector('summary');
  he.open = true;
  summary.focus();
  summary.click();
  other.disabled = 3;
  await refresh([band, other, six]);
  assert.ok(original === items()[0] && root.activeElement === summary && he.open && eht.open);
  await refresh([six,other,band]);
  assert.ok(items()[2] === original && root.activeElement === summary);
  assert.equal(root.querySelectorAll('#wifi-hardware-rows details[open]').length, 2);
  const updated = {...band, he_streams:undefined, eht_streams:{client:{80:{rx:4,tx:1}}}};
  await refresh([updated,six,other]);
  assert.ok(root.activeElement === summary && eht.open && !he.isConnected);
  assert.equal(eht.querySelector('tbody tr').textContent, 'ClientUp to 80 MHz41');
  await refresh([updated,{...updated},other]);
  assert.equal(root.querySelectorAll('#wifi-hardware-rows details[open]').length, 0);
  assert.equal(root.activeElement?.id, 'wifi-hardware-title');
  await refresh([updated]);
  assert.equal(root.querySelectorAll('#wifi-hardware-rows details[open]').length, 0);
  const last = items()[0].querySelector('summary');
  last.focus();
  last.click();
  await refresh([]);
  assert.equal(root.activeElement?.id, 'wifi-hardware-title');
  await refresh([updated]);
  const returned = items()[0].querySelector('details');
  assert.equal(returned.open, false);
  returned.open = true;
  setViewer({id:'another-admin',is_admin:true});
  await tick();
  assert.equal(returned.isConnected, false);
  assert.equal(items()[0].querySelector('details').open, false);
});

test('Wi-Fi HaLow keeps band capabilities separate from active widths and missing stream counts', async t => {
  const timers = controlTimers(t);
  const s1g = {max_width_mhz:8,short_gi_mhz:[1,2,8],rx:1,tx:null,twt_request:true,twt_respond:true};
  const band = {phy:8,band:'Sub-1 GHz',low_khz:902500,high_khz:927500,reported:2,disabled:1,
    no_ir:0,radar_required:0,s1g};
  const hardware = {state:'reported',bands:[band,{...band,phy:4,s1g:undefined}]};
  const {root} = mount(t, () => ({...empty,wifi_hardware:hardware}));
  await tick();
  root.getElementById('go-sources').click();
  const rows = () => [...root.querySelectorAll('#wifi-hardware-rows .s1g div')].map(row =>
    [...row.children].map(node => node.textContent));
  assert.deepEqual(rows(), [
    ['Maximum width','8 MHz'],['Short guard interval','1, 2, 8 MHz'],
    ['Receive streams','1'],['Target wake time','Request and respond'],
  ]);
  for (const [request,respond,role] of [[true,false,'Request'],[false,true,'Respond'],[false,false,null]]) {
    band.s1g = {...s1g,max_width_mhz:null,rx:0,tx:4,twt_request:request,twt_respond:respond};
    await timers.advance(1);
    assert.deepEqual(rows(), [['Maximum width','Conflicting reports'],['Short guard interval','1, 2, 8 MHz'],
      ['Transmit streams','4'],...(role ? [['Target wake time',role]] : [])]);
  }
  for (const bad of [true,0,32,'8',undefined]) {
    band.s1g = {...s1g,max_width_mhz:bad};
    await timers.advance(1);
    assert.deepEqual(rows(),[]);
  }
  band.s1g = {...s1g,short_gi_mhz:[1,1,7],rx:true,tx:5,twt_request:'true'};
  await timers.advance(1);
  assert.deepEqual(rows(),[['Maximum width','8 MHz']]);
  band.s1g = s1g;
  for (const [name,high] of [['5 GHz',927500],['Sub-1 GHz',1000000]]) {
    Object.assign(band,{band:name,high_khz:high});
    await timers.advance(1);
    assert.deepEqual(rows(),[]);
  }
});

test('60 GHz radio capabilities keep single blocks separate from paired widths and live settings', async t => {
  const band = { phy: 5, band: '60 GHz', low_khz: 58320000, high_khz: 69120000,
    reported: 6, disabled: 1, no_ir: 0, radar_required: 0 };
  const hardware = { state: 'reported', bands: [band], checked_at: empty.at };
  const { root } = mount(t, () => ({ ...empty, wifi_hardware: hardware }));
  await tick();
  root.querySelector('#go-sources').click();
  const view = () => root.querySelector('#wifi-hardware-rows .edmg');
  const refresh = async (mask, config) => {
    band.edmg = {channel_mask:mask, bw_config:config};
    root.querySelector('#refresh').click();
    await tick();
  };
  assert.equal(view(), null);
  const widths = ['2.16 GHz', '2.16, 4.32 GHz', '2.16, 4.32, 6.48 GHz', '2.16, 4.32, 6.48, 8.64 GHz'];
  for (let config = 4; config <= 15; config++) {
    await refresh(37, config);
    const readings = [...view().querySelectorAll('dd')].map(e => e.textContent);
    const expected = ['1, 3, 6', widths[(config - 4) % 4]];
    if (config >= 8) expected.push(config >= 12 ? '2 × 2.16 GHz, 2 × 4.32 GHz' : '2 × 2.16 GHz');
    assert.deepEqual(readings, expected);
    assert.deepEqual([...view().querySelectorAll('dd span')].map(e => e.textContent),
      config >= 8 ? expected[2].split(', ') : []);
    assert.ok(root.querySelector('#wifi-tx').hidden);
  }
  for (const [mask, config] of [[0, 5], [64, 5], [1, 3], [1, 16], [true, 5], [3, 5.5]]) {
    await refresh(mask, config);
    assert.equal(view(), null);
  }
  band.band = '5 GHz';
  await refresh(3, 5);
  assert.equal(view(), null);
  band.band = '60 GHz';
  hardware.state = 'stale';
  await refresh(3, 5);
  assert.equal(view(), null);
});

test('radar frequencies follow one adapter and reject inconsistent check details', async t => {
  const dfs = {total:3,needs_check:1,unavailable:1,checked:0,
    check_duration:{count:2,low_ms:750,high_ms:60001},
    centers:[[5260001,0,750],[5280000,1,null],[5300000,null,60001]]};
  const band = {phy:1,band:'5 GHz',low_khz:5260000,high_khz:5320000,reported:4,disabled:1,radar_required:4,no_ir:1,dfs};
  const hardware = {state:'reported',bands:[band],checked_at:empty.at};
  const {root,requests} = mount(t, () => ({...empty,wifi_hardware:hardware}));
  await tick();
  const get = id => root.getElementById(id);
  get('go-sources').click();
  const details = () => root.querySelector('.radar-frequencies');
  const refresh = async centers => {
    band.dfs = {...dfs,centers};
    get('refresh').click();
    await tick();
    if (details()?.open && !details().querySelector('table')) {
      await new Promise(resolve => details().addEventListener('toggle',resolve,{once:true}));
    }
  };
  const summary = details().querySelector('summary');
  const before = requests.length;
  assert.equal(details().querySelector('table'),null);
  summary.focus();
  const opened = new Promise(resolve => details().addEventListener('toggle',resolve,{once:true}));
  summary.click();
  await opened;
  assert.equal(requests.length,before);
  const headers = () => [...details().querySelectorAll('th[scope="col"]')].map(cell => cell.textContent);
  const rows = () => [...details().querySelectorAll('tbody tr')].map(row => [...row.cells].map(cell => cell.textContent));
  assert.deepEqual(headers(),['Frequency MHz','Status','Time']);
  assert.deepEqual(rows(),[['5,260.001','Check required','750 ms'],['5,280','Unavailable','Unknown'],['5,300','Unknown','60.001 s']]);
  assert.equal(details().querySelectorAll('th[scope="row"]').length,3);
  const [a,b,c] = dfs.centers;
  const times = [[a[0],0,0], [b[0],1,4294967295]];
  dfs.state_elapsed_ms = times;
  await refresh(dfs.centers);
  assert.deepEqual(headers(), ['Frequency MHz','Status','Check']);
  assert.deepEqual(rows(), [['5,260.001','Check required 0 ms','750 ms'],
    ['5,280','Unavailable 49 d 17 h 2 min 47 s','Unknown'],['5,300','Unknown','60.001 s']]);
  assert.match(details().textContent, /required listening time/);
  dfs.state_elapsed_ms = [[b[0],1,1500]];
  await refresh(dfs.centers);
  assert.equal(details().querySelectorAll('tbody small').length,1);
  assert.equal(rows()[1][1],'Unavailable 1.5 s');
  for (const invalid of [[], [times[0],times[0]], times.slice().reverse(), [[b[0]+1,1,100]],
    [[b[0],0,100]], [[c[0],null,100]], [[a[0],true,0]], [[b[0],1,-1]], [[b[0],1,2**32]],
    [[b[0],1,false]], [times[0],['private']], [[b[0],1,1,1]]]) {
    dfs.state_elapsed_ms = invalid;
    await refresh(dfs.centers);
    assert.deepEqual(headers(), ['Frequency MHz','Status','Time']);
    assert.equal(details().querySelector('tbody small'), null);
    assert.deepEqual(rows()[0], ['5,260.001','Check required','750 ms']);
  }
  dfs.state_elapsed_ms = times;
  await refresh([[a[0],1,750],[b[0],0,null],c]);
  assert.equal(root.activeElement,summary);
  assert.ok(details().open);
  assert.deepEqual(rows()[0],['5,260.001','Unavailable','750 ms']);
  for (const centers of [undefined, [a,b], [b,a,c], [a,a,c], [[1,0,750],b,c],
    [[a[0],2,750],b,c], [a,b,[c[0],null,60000]], [a,b,[c[0],null,false]]]) {
    await refresh(centers);
    assert.equal(details(),null);
    assert.match(root.querySelector('.radar-checks').textContent,/750 ms to 60\.001 s/);
  }
  await refresh(dfs.centers);
  assert.equal(details().open,false);
  hardware.state = 'stale';
  await refresh(dfs.centers);
  assert.equal(details(),null);
});

test('DFS counts preserve unknown states and validate check lengths independently', async t => {
  const band = { phy: 1, band: '5 GHz', low_khz: 5260000, high_khz: 5320000, reported: 4, disabled: 1,
    radar_required: 4, no_ir: 2 };
  const hardware = { state: 'reported', bands: [band], checked_at: empty.at };
  const { root } = mount(t, () => ({ ...empty, wifi_hardware: hardware }));
  await tick();
  root.querySelector('#go-sources').click();
  const view = () => root.querySelector('#wifi-hardware-rows .radar-checks');
  const refresh = async dfs => {
    band.dfs = dfs;
    root.querySelector('#refresh').click();
    await tick();
  };
  assert.equal(view(), null);
  const state = {total: 3, needs_check: 1, unavailable: 0, checked: 1};
  const check_duration = {count: 2, low_ms: 750, high_ms: 60001};
  await refresh({...state, check_duration});
  assert.deepEqual([...view().querySelectorAll('dt')].map(e => e.textContent),
    ['Check required', 'Check passed', 'Status unknown', 'Check duration']);
  assert.deepEqual(reportedLimit(view(), 'Check duration'), ['750 ms to 60.001 s', '2 of 3 frequencies']);
  for (const invalid of [{count: 4}, {count: 1}, {low_ms: 0}, {high_ms: 749}, {low_ms: true}]) {
    await refresh({...state, check_duration: {...check_duration, ...invalid}});
    assert.match(view().textContent, /Check required/);
    assert.doesNotMatch(view().textContent, /duration/);
  }
  for (const invalid of [{total: 2}, {total: 4}, {unavailable: 2}, {checked: true}, {needs_check: -1}]) {
    await refresh({...state, ...invalid});
    assert.equal(view(), null);
  }
  await refresh({...state, checked: 3, check_duration});
  assert.deepEqual([...view().querySelectorAll('dt')].map(e => e.textContent), ['Check duration']);
  hardware.state = 'stale';
  await refresh(state);
  assert.equal(view(), null);
});

test('narrow widths count reported centers independently of restrictions and current width', async t => {
  const timers = controlTimers(t);
  const band = {phy:8, band:'Sub-1 GHz', low_khz:902500, high_khz:927500, reported:5, disabled:1,
    width_counts_mhz:{1:4,2:2,4:2,8:1,16:1,32:3}, restrictions:{no_4mhz:2,no_8mhz:4}};
  const hardware = {state:'reported', bands:[band]};
  const {root} = mount(t, () => ({...empty, wifi_hardware:hardware}));
  await tick();
  root.getElementById('go-sources').click();
  const table = root.getElementById('wifi-hardware-rows');
  const metrics = () => [...table.querySelectorAll('.narrow-widths div')].map(row =>
    [row.firstElementChild.textContent, row.lastElementChild.textContent]);
  assert.deepEqual(metrics(), [['1 MHz','4 of 4'],['2 MHz','2 of 4'],['4 MHz','2 of 4'],['16 MHz','1 of 4']]);
  assert.match(table.querySelector('.restrictions').textContent,/No 8 MHz channels4 of 4/);
  for (const counts of [undefined, [0,1], {1:0,2:true,4:'2',8:1,16:5}, {1:1.5,2:-1}]) {
    band.width_counts_mhz = counts;
    await timers.advance(1);
    assert.deepEqual(metrics(),[]);
    assert.doesNotMatch(table.textContent,/Channel widths reported/);
  }
  band.width_counts_mhz = {1:1};
  hardware.state = 'stale';
  await timers.advance(1);
  assert.deepEqual(metrics(),[]);
});

function frequencyCells(details) {
  return [...details.querySelectorAll('tbody tr')].map(row => [...row.cells].map(cell => {
    const labels = cell.querySelectorAll('ul > li');
    return labels.length ? [...labels].map(label => label.textContent) : cell.textContent;
  }));
}

test('channel maps match exact frequencies across adapters even when filtered and refreshed', async t => {
  const local = {phy:0,band:'5 GHz',low_khz:5260001,high_khz:5300000,reported:3,
    disabled:1,no_ir:1,radar_required:1,shared_centers:1,channel_map:[
      [5260001,false,false,false],[5280000,true,true,true],[5300000,false,false,false]]};
  const peer = {phy:8,band:'5 GHz',low_khz:5260000,high_khz:5300000,reported:3,
    disabled:0,no_ir:0,radar_required:0,shared_centers:1,channel_map:[
      [5260000,false,false,false],[5280000,false,false,false],[5300000,false,false,false]]};
  const hardware = {state:'reported',bands:[local,peer]};
  const {root,dom,requests} = mount(t, () => ({...empty,wifi_hardware:hardware}), {}, false, 'sources');
  await tick();
  const filter = root.getElementById('wifi-phy-filter');
  filter.value = '0';
  filter.dispatchEvent(new dom.window.Event('change'));
  const details = () => root.querySelector('.channel-frequencies');
  assert.equal(root.querySelectorAll('.channel-frequencies').length,1);
  const rows = () => frequencyCells(details());
  const before = requests.length;
  const summary = details().querySelector('summary');
  assert.equal(details().querySelector('table'),null);
  const opened = new Promise(resolve => details().addEventListener('toggle',resolve,{once:true}));
  summary.focus();
  summary.click();
  await opened;
  assert.equal(requests.length,before);
  assert.deepEqual(rows(),[['5,260.001','Listed'],['5,280',['Disabled','Starting a transmission is restricted','Radar check required']],
    ['5,300','Also on adapter 8']]);
  const refresh = async () => {
    root.getElementById('refresh').click();
    await tick();
    if (details()?.open && !details().querySelector('table')) {
      await new Promise(resolve => details().addEventListener('toggle',resolve,{once:true}));
    }
  };
  peer.phy = 12;
  await refresh();
  assert.equal(root.activeElement,summary);
  assert.equal(rows()[2][1],'Also on adapter 12');
  hardware.bands.push({...peer,phy:4,shared_centers:3});
  peer.shared_centers = 3;
  await refresh();
  assert.equal(rows()[2][1],'Also on adapters 4, 12');
  const inventory = root.getElementById('wifi-hardware-rows');
  assert.match(inventory.textContent,/1 shared/);
  peer.shared_centers = 2;
  await refresh();
  assert.equal(rows()[2][1],'Listed');
  assert.doesNotMatch(inventory.textContent,/shared/);
  assert.equal(root.getElementById('wifi-comparison').hidden,true);
  peer.shared_centers = 3;
  delete peer.channel_map;
  await refresh();
  assert.equal(rows()[2][1],'Listed');
  assert.doesNotMatch(inventory.textContent,/shared/);
  const [a,b,c] = local.channel_map;
  for (const map of [undefined,[],[a,b],[a,null,c],[a,a,c],[a,c,b],[[5260000,false,false,false],b,c],
      [a,[5280000,true,1,true],c],[a,[5280000,true,false,true],c],[a,[5280000,false,true,true],c]]) {
    local.channel_map = map;
    await refresh();
    assert.equal(details(),null);
    assert.match(root.getElementById('wifi-hardware-rows').textContent,/3 listed · 1 disabled/);
  }
  local.channel_map = [a,b,c];
  hardware.state = 'stale';
  await refresh();
  assert.equal(details(),null);
});

test('channel maps bound power, radar checks and restrictions to the exact eligible frequencies', async t => {
  const map = [[5260000,false,false,true],[5280000,true,false,true],[5300000,false,false,false]];
  const tx = {count:2,low_mbm:1000,high_mbm:1800,lowest:{khz:5260000},highest:{khz:5300000}};
  const psd = {count:2,low_dbm:-6,high_dbm:0,lowest:{khz:5300000},highest:{khz:5260000}};
  const power = [[5260000,1000,0],[5300000,1800,-6]];
  const dfs = {total:1,needs_check:1,unavailable:0,checked:0,centers:[[5260000,0,60000]],
    check_duration:{count:1,low_ms:60000,high_ms:60000}};
  const rules = khz => [{centers_khz:[khz],widths_mhz:[1],restrictions:['indoor_only']}];
  const base = {phy:8,band:'5 GHz',low_khz:5260000,high_khz:5300000,reported:3,disabled:1,
    no_ir:0,radar_required:2,channel_map:map,tx_limits:tx,psd_limits:psd,power_centers:power,
    dfs,width_counts_mhz:{1:1},restrictions:{indoor_only:1},frequency_rules:rules(5300000)};
  const hardware = {state:'reported',bands:[base]};
  const {root} = mount(t, () => ({...empty,wifi_hardware:hardware}), {}, false, 'sources');
  await tick();
  const list = root.getElementById('wifi-hardware-rows');
  const tables = () => [...list.querySelectorAll('.frequency-details summary')].map(node => node.textContent);
  const all = ['All listed frequencies','Power limits by frequency','Check times by frequency',
    'Widths by frequency','Restrictions by frequency'];
  const refresh = async changes => {
    hardware.bands = [{...base,...changes}];
    root.getElementById('refresh').click();
    await tick();
    assert.match(list.textContent,/10 to 18 dBm/);
    assert.match(list.textContent,/Indoor use only1 of 2/);
  };
  assert.deepEqual(tables(),all);
  for (const khz of [5280000,5260001]) {
    await refresh({power_centers:[[khz,1000,0],power[1]],tx_limits:{...tx,lowest:{khz}},psd_limits:{...psd,highest:{khz}}});
    assert.deepEqual(tables(),all.filter(name => !name.startsWith('Power')));
    assert.doesNotMatch(list.textContent,/Lowest at|Highest at/);
    await refresh({frequency_rules:rules(khz)});
    assert.deepEqual(tables(),all.slice(0,3));
  }
  for (const khz of [5280000,5260001,5300000]) {
    await refresh({dfs:{...dfs,centers:[[khz,0,60000]]}});
    assert.deepEqual(tables(),all.filter(name => !name.startsWith('Check')));
  }
  await refresh({dfs:{...dfs,total:2,centers:[...dfs.centers,[5300000,null,null]]}});
  assert.equal(list.querySelector('.radar-checks'),null);
  await refresh({tx_limits:{...tx,lowest:{khz:5280000}}});
  assert.doesNotMatch(list.textContent,/Lowest at 5,280/);
  assert.match(list.textContent,/Lowest at 5,300/);
  assert.deepEqual(tables(),all);
  await refresh({channel_map:map.slice(0,2)});
  assert.deepEqual(tables(),[]);
  assert.match(list.textContent,/channel list is inconsistent/);
  assert.doesNotMatch(list.textContent,/Lowest at|Highest at/);
  await refresh({channel_map:undefined});
  assert.doesNotMatch(list.textContent,/channel list is inconsistent/);
  assert.deepEqual(tables(),all.slice(1));
  await refresh({});
  assert.deepEqual(tables(),all);
});

test('frequency rules keep widths and restrictions on their exact centers through refresh', async t => {
  const first = {centers_khz:[902501,927500], widths_mhz:[1,4], restrictions:[]};
  const second = {centers_khz:[915500], widths_mhz:[1], restrictions:['no_4mhz','no_8mhz']};
  const band = {phy:8, band:'Sub-1 GHz', low_khz:902501, high_khz:927500, reported:4, disabled:1,
    width_counts_mhz:{1:3,4:2}, restrictions:{no_4mhz:1,no_8mhz:1}, frequency_rules:[first, second]};
  const {root, requests} = mount(t, () => ({...empty, wifi_hardware:{state:'reported', bands:[band]}}));
  await tick();
  root.getElementById('go-sources').click();
  const widths = () => root.querySelector('.width-frequencies');
  const limits = () => root.querySelector('.restriction-frequencies');
  const rows = frequencyCells;
  const before = requests.length;
  for (const details of [widths(),limits()]) {
    assert.equal(details.querySelector('table'),null);
    const opened = new Promise(resolve => details.addEventListener('toggle',resolve,{once:true}));
    details.querySelector('summary').click();
    await opened;
  }
  assert.equal(requests.length,before);
  assert.deepEqual(rows(widths()),[['902.501','1, 4'],['915.5','1'],['927.5','1, 4']]);
  assert.deepEqual(rows(limits()),[['915.5',['No 4 MHz channels','No 8 MHz channels']]]);
  const summary = limits().querySelector('summary');
  summary.focus();
  const refresh = async groups => {
    band.frequency_rules = groups;
    root.getElementById('refresh').click();
    await tick();
    for (const details of [widths(),limits()]) {
      if (details?.open && !details.querySelector('table')) {
        await new Promise(resolve => details.addEventListener('toggle',resolve,{once:true}));
      }
    }
  };
  await refresh([first,{...second, centers_khz:[915501]}]);
  assert.equal(root.activeElement,summary);
  assert.deepEqual(rows(limits()),[['915.501',['No 4 MHz channels','No 8 MHz channels']]]);
  assert.equal(widths().open,true);
  for (const groups of [undefined, [], [null], [first], [first,first], [first, {...second,centers_khz:[902501]}],
    [first,{...second,centers_khz:[927501]}], [first,{...second,widths_mhz:[1,1]}],
    [first,{...second,restrictions:['no_4mhz','unknown']}], [first,{...second,widths_mhz:[4]}],
    [first,{...second,restrictions:['no_4mhz','no_4mhz']}], [first,{...second,widths_mhz:[true]}]]) {
    await refresh(groups);
    assert.equal(widths(),null);
    assert.equal(limits(),null);
    assert.match(root.querySelector('.narrow-widths').textContent,/3 of 3/);
  }
});

test('radio restrictions count overlapping flags and never infer support from a missing flag', async t => {
  const band = { phy: 1, band: '6 GHz', low_khz: 5955000, high_khz: 6015000, reported: 4, disabled: 1,
    restrictions: { indoor_only: 2, no_320mhz: 3, no_eht: 1, no_he: true, no_160mhz: 4, no_80mhz: 0, unknown: 2 } };
  const hardware = { state: 'reported', bands: [band], checked_at: empty.at };
  const { root } = mount(t, () => ({ ...empty, wifi_hardware: hardware }));
  await tick();
  root.querySelector('#go-sources').click();
  const table = root.querySelector('#wifi-hardware-rows');
  const metrics = () => [...table.querySelectorAll('.restrictions div')].map(row =>
    [row.firstElementChild.textContent, row.lastElementChild.textContent]);
  assert.deepEqual(metrics(), [['Indoor use only','2 of 3'], ['No 320 MHz channels','3 of 3'], ['No Wi-Fi 7 mode (EHT)','1 of 3']]);
  for (const flags of [undefined, {}, {no_he: '1'}, {no_he: 1.5}, {no_eht: -1}]) {
    band.restrictions = flags;
    root.querySelector('#refresh').click();
    await tick();
    assert.doesNotMatch(table.textContent, /Other restrictions/);
  }
  band.restrictions = {no_he: 2};
  hardware.state = 'stale';
  root.querySelector('#refresh').click();
  await tick();
  assert.deepEqual(metrics(), []);
});

test('regulatory density uses signed dBm independently of mBm and measured power', async t => {
  const band = { phy: 1, band: '6 GHz', low_khz: 5955000, high_khz: 6015000, reported: 4, disabled: 1,
    tx_limits: {count: 3, low_mbm: 1700, high_mbm: 1700} };
  const hardware = { state: 'reported', bands: [band], checked_at: empty.at };
  const { root } = mount(t, () => ({ ...empty, wifi_hardware: hardware }));
  await tick();
  root.querySelector('#go-sources').click();
  const table = root.querySelector('#wifi-hardware-rows');
  assert.doesNotMatch(table.textContent, /spectral density/);
  for (const [count, low_dbm, high_dbm, expected] of [
    [1, 0, 0, ['0 dBm', '1 of 3 frequencies']], [2, -5, 0, ['-5 to 0 dBm', '2 of 3 frequencies']],
    [3, -128, 127, ['-128 to 127 dBm', '3 of 3 frequencies']], [1, -3, 0], [4, -5, 0],
    [0, 0, 0], [1, 128, 128], [2, -129, 1], [1, true, true], [2, 0.1, 1],
    [1, '0', '0'], [2, 1, 0],
  ]) {
    band.psd_limits = {count, low_dbm, high_dbm};
    root.querySelector('#refresh').click();
    await tick();
    assert.deepEqual(reportedLimit(table, 'Transmit power limit'), ['17 dBm', '3 of 3 frequencies']);
    assert.deepEqual(reportedLimit(table, 'Power spectral density limit'), expected);
  }
  hardware.state = 'stale';
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(table.textContent, '');
});

test('frequency limits separate transmit and density, retain focus and drop stale data', async t => {
  const limits = {count:3,low_mbm:-125,high_mbm:1900,lowest:{khz:5180001},highest:{khz:5240000}};
  const centers = [[5180001,-125,null],[5200000,0,-6],[5220000,null,0],[5240000,1900,null]];
  const band = {phy:0,band:'5 GHz',low_khz:5180001,high_khz:5260000,reported:5,disabled:1,
    tx_limits:limits,psd_limits:{count:2,low_dbm:-6,high_dbm:0},power_centers:centers};
  const hardware = {state:'reported',bands:[band],checked_at:empty.at};
  const {root,requests} = mount(t, () => ({...empty,wifi_hardware:hardware}));
  await tick();
  root.getElementById('go-sources').click();
  const details = () => root.querySelector('.power-frequencies');
  const refresh = async entries => {
    band.power_centers = entries;
    root.getElementById('refresh').click();
    await tick();
    if (details()?.open && !details().querySelector('table')) {
      await new Promise(resolve => details().addEventListener('toggle',resolve,{once:true}));
    }
  };
  const summary = details().querySelector('summary');
  const before = requests.length;
  assert.equal(details().querySelector('table'),null);
  const opened = new Promise(resolve => details().addEventListener('toggle',resolve,{once:true}));
  summary.focus();
  summary.click();
  await opened;
  assert.equal(requests.length,before);
  const values = () => [...details().querySelectorAll('tbody tr')].map(row => [...row.cells].map(cell => cell.textContent));
  const headers = () => [...details().querySelectorAll('th[scope="col"]')].map(cell => cell.textContent);
  assert.deepEqual(headers(),['Frequency MHz','Transmit dBm','Density dBm']);
  assert.equal(details().querySelectorAll('th[scope="row"]').length,4);
  assert.deepEqual(values(),[['5,180.001','-1.25','Unknown'],['5,200','0','-6'],['5,220','Unknown','0'],['5,240','19','Unknown']]);
  const [a,b,c,d] = centers;
  await refresh([a,[5200000,250,-6],c,d]);
  assert.equal(root.activeElement,summary);
  assert.deepEqual(values()[1],['5,200','2.5','-6']);
  await refresh([a,[5200000,5000,-6],c,d]);
  assert.doesNotMatch(details().textContent,/Transmit/);
  assert.deepEqual(headers(),['Frequency MHz','Density dBm']);
  assert.deepEqual(values()[1],['5,200','-6']);
  await refresh([a,b,[5220000,null,false],d]);
  assert.deepEqual(headers(),['Frequency MHz','Transmit dBm']);
  assert.deepEqual(values()[1],['5,200','0']);
  assert.doesNotMatch(details().textContent,/Density/);
  for (const invalid of [undefined, [a,b,c], [a,b,b,d], [b,a,c,d], [[1,-125,null],b,c,d]]) {
    await refresh(invalid);
    assert.equal(details(),null);
    assert.match(root.getElementById('wifi-hardware-rows').textContent,/-1.25 to 19 dBm/);
  }
  await refresh(centers);
  assert.equal(details().open,false);
  hardware.state = 'stale';
  await refresh(centers);
  assert.equal(details(),null);
});

test('Wi-Fi limit locations preserve fractional MHz and reject contradictory endpoints', async t => {
  const limits = {count:3,low_mbm:-125,high_mbm:0,lowest:{count:2},highest:{khz:902501}};
  const band = {phy:0,band:'Sub-1 GHz',low_khz:902500,high_khz:927500,reported:4,disabled:1,tx_limits:limits,
    psd_limits:{count:2,low_dbm:-6,high_dbm:2,lowest:{khz:903500},highest:{khz:905500}}};
  const hardware = {state:'reported',bands:[band],checked_at:empty.at};
  const {root} = mount(t, () => ({...empty,wifi_hardware:hardware}));
  await tick();
  root.getElementById('go-sources').click();
  const text = () => root.getElementById('wifi-hardware-rows').textContent;
  assert.match(text(),/Lowest at 2 frequenciesHighest at 902\.501 MHz/);
  assert.match(text(),/Lowest at 903\.5 MHzHighest at 905\.5 MHz/);
  for (const lowest of [{khz:902501},{khz:902499},{khz:927501},{count:3},{count:1},{count:2,khz:902500},undefined]) {
    band.tx_limits = {...limits,lowest};
    root.getElementById('refresh').click();
    await tick();
    assert.match(text(),/-1\.25 to 0 dBm/);
    assert.doesNotMatch(text(),/Highest at 902/);
    assert.match(text(),/Highest at 905\.5 MHz/);
  }
});

test('Wi-Fi transmit limits preserve precision, coverage and separation from measured power', async t => {
  const band = { phy: 0, band: '5 GHz', low_khz: 5180000, high_khz: 5320000, reported: 8, disabled: 2 };
  const hardware = { state: 'reported', bands: [band], checked_at: empty.at };
  const { root } = mount(t, () => ({ ...empty, wifi_hardware: hardware, wifi_sources: [{ id: 'Home Assistant', state: 'waiting', backend: 'nl80211', interfaces: [] }] }));
  await tick();
  root.querySelector('#go-sources').click();
  const table = root.querySelector('#wifi-hardware-rows');
  assert.doesNotMatch(table.textContent, /Transmit power limit/);
  for (const [count, low_mbm, high_mbm, expected] of [
    [6, 0, 0, ['0 dBm', '6 of 6 frequencies']],
    [2, -125, 1725, ['-1.25 to 17.25 dBm', '2 of 6 frequencies']],
    [1, 0, 20], [7, 0, 0], [0, 0, 0], [2, 1, 0], [2, '0', 0],
    [2, -10001, 0], [2, 0, 10001], [false, 0, 0], [1, 0.01, 0.01],
    [1, 2000, 2000, ['20 dBm', '1 of 6 frequencies']],
  ]) {
    band.tx_limits = { count, low_mbm, high_mbm };
    root.querySelector('#refresh').click();
    await tick();
    assert.equal(root.getElementById('wifi-limit-guide').hidden, !expected);
    assert.equal(root.getElementById('wifi-band-guide').hidden, !expected);
    assert.doesNotMatch(table.textContent, /disabled flag/);
    assert.deepEqual(reportedLimit(table, 'Transmit power limit'), expected);
    assert.doesNotMatch(root.querySelector('#overview-wifi-plot').textContent, /dBm/);
    assert.equal(root.querySelector('#trend').childElementCount, 0);
  }
  band.disabled = 7;
  band.tx_limits = {count: 1, low_mbm: 0, high_mbm: 0};
  root.querySelector('#refresh').click();
  await tick();
  assert.deepEqual(reportedLimit(table, 'Transmit power limit'), ['0 dBm', '1 of 1 frequency']);
  hardware.state = 'stale';
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(table.childElementCount, 0);
});

test('live spectrum distinguishes setup, a delayed first report and an interrupted receiver', async t => {
  const timers = controlTimers(t);
  let snapshot = empty;
  const { root, setViewer } = mount(t, () => snapshot, {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  await tick();
  assert.equal(get('rf-empty-title').textContent, 'Receiver reports are off');
  assert.match(get('signal-detail').textContent, /Live readings need a receiver that measures power across frequencies/);
  assert.match(get('rf-empty').textContent, /without a spectrum receiver/);
  assert.ok(get('trace-guide').hidden);
  snapshot = { ...empty, feed_enabled: true };
  await timers.advance(1);
  assert.match(get('rf-empty-title').textContent, /first reading/);
  assert.match(get('rf-empty').textContent, /Home Assistant address and access key/);
  snapshot = live;
  await timers.advance(1);
  assert.equal(get('trace-guide').hidden, false);
  snapshot = { ...empty, feed_enabled: true, power_sources: [live.power_sources[1]] };
  await timers.advance(1);
  assert.match(get('rf-empty-title').textContent, /No recent power readings/);
  assert.match(get('rf-empty').textContent, /receiver and its connection/);
  assert.ok(get('trace-guide').hidden);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(get('rf-empty-title').textContent, 'Live spectrum unavailable');
  assert.equal(get('rf-empty').textContent, 'Administrator access required');
});

test('first-use navigation names the destination and offers receiver setup only where needed', async t => {
  const timers = controlTimers(t);
  let data = { ...empty, recent_rises: [] };
  const { root, requests, setViewer } = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  assert.deepEqual([...get('workspaces').children].map(el => el.textContent.trim()),
    ['Overview', 'Sources', 'Spectrum', 'Surveys', 'Events']);
  assert.equal(get('go-spectrum').textContent, 'Open spectrum');
  assert.equal(get('next-step-title').textContent, 'Spectrum receiver');
  get('tab-events').click();
  assert.equal(get('rises-title').textContent, 'No events yet');
  const settings = get('events-settings');
  assert.equal(settings.closest('[hidden]'), null);
  assert.equal(settings.getAttribute('href'), get('settings-link').getAttribute('href'));
  assert.equal(settings.textContent, 'Receiver settings');
  assert.equal(requests.length, 1);
  settings.focus();
  data = { ...data, feed_enabled: true };
  await timers.advance(1);
  assert.ok(settings.hidden);
  assert.equal(root.activeElement?.id, 'events-next');
  data = { ...data, recent_rises: [exportRise] };
  await timers.advance(1);
  assert.equal(get('rises-title').textContent, 'Power events');
  assert.ok(settings.hidden);
  data = { ...empty, recent_rises: [], feed_enabled: undefined };
  await timers.advance(1);
  assert.ok(settings.hidden);
  data = { ...empty, recent_rises: [] };
  await timers.advance(1);
  settings.focus();
  data = { ...data, feed_enabled: true, recent_rises: [exportRise] };
  await timers.advance(1);
  assert.equal(root.activeElement?.id, 'rises-table');
  assert.ok(settings.hidden);
  data = { ...empty, recent_rises: [] };
  await timers.advance(1);
  settings.focus();
  setViewer({ id:'guest', is_admin:false });
  assert.ok(settings.hidden);
  assert.equal(root.activeElement?.id, 'signal-status');
});

test('the sample spectrum is opt-in and never replaces missing measurements or events', async t => {
  const { root, requests } = mount(t, () => empty);
  await tick();
  root.querySelector('#go-spectrum').click();
  await tick();
  const demo = root.querySelector('#example-spectrum');
  const button = root.querySelector('#example-toggle');
  assert.equal(demo.hidden, true);
  assert.equal(button.closest('[hidden]'), null);
  const count = requests.length;
  button.click();
  assert.equal(button.getAttribute('aria-expanded'), 'true');
  assert.equal(demo.hidden, false);
  assert.match(demo.textContent, /Simulated readings.*not from your radios/s);
  const output = root.getElementById('example-reading');
  assert.match(output.textContent, /^Simulated · /);
  assert.equal(root.getElementById('example-bin').getAttribute('aria-valuetext'), output.textContent);
  assert.ok(demo.querySelector('path.current'));
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.equal(root.querySelector('#rises-rows').children.length, 0);
  button.click();
  assert.equal(demo.hidden, true);
  assert.equal(requests.length, count);
});

test('chart readings keep each measurement together and highlight the selected frequency', async t => {
  const { root, setViewer } = mount(t, () => live, {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  await tick();
  const check = (id, frequency) => {
    const output = get(id);
    const values = [...output.children].filter(part => !part.classList.contains('separator'));
    assert.equal(output.querySelector('strong')?.textContent, frequency);
    assert.ok(values.length >= 3);
    assert.equal(values.map(part => part.textContent).join(' · '), output.textContent);
    assert.equal(output.querySelectorAll('.separator').length, values.length - 1);
  };
  check('cursor-value', '2,437.02 MHz');
  check('heat-reading', '2,437.02 MHz');
  get('heat-report').value = String(frame.waterfall[0].at);
  get('heat-report').dispatchEvent(new dom.window.Event('change'));
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  assert.match(get('cursor-value').textContent, /^Latest · /);
  check('cursor-value', '2.437,02 MHz');
  check('heat-reading', '2.437,02 MHz');
  assert.match(get('heat-reading').textContent, /mean -76 dBFS/);
  assert.equal(get('bin').getAttribute('aria-valuetext'), get('cursor-value').textContent);
});

test('sample markers survive summary polls without repainting and cannot carry over to an actual receiver', async t => {
  const timers = controlTimers(t);
  let snapshot = empty;
  const { root, requests, setViewer, setHidden } = mount(t, () => snapshot, {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  await tick();
  const calls = requests.length;
  const slider = get('example-bin'), toggle = get('example-marker-toggle');
  const marked = get('example-marker-value'), text = () => slider.getAttribute('aria-valuetext');
  const checkScrolls = trackChartFocus(slider);
  const move = index => {
    slider.value = String(index);
    slider.dispatchEvent(new dom.window.Event('input'));
  };
  get('example-toggle').click();
  toggle.click();
  const trace = get('example-trace').querySelector('.current'), point = get('example-trace-marker');
  move(0);
  assert.equal(root.activeElement, slider);
  assert.match(text(), /^Simulated · 2,400 MHz · mean -80 dB relative/);
  assert.match(text(), /Marker · 2,412\.9 MHz · mean -52\.8 dB relative · Cursor 12\.9 MHz lower · 27\.2 dB weaker$/);
  assert.equal(get('trace-marker'), null);
  assert.equal(get('marker-value').textContent, '');
  assert.equal(requests.length, calls);
  await timers.advance(2);
  assert.equal(requests.length, calls + 2);
  assert.ok(point && trace);
  assert.equal(get('example-trace-marker'), point);
  assert.equal(get('example-trace').querySelector('.current'), trace);
  checkScrolls('nearest'); // polls and slider inputs leave scrolling to the reader
  setHidden(true);
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  setHidden(false);
  await tick();
  assert.match(text(), /Marker · 2\.412,9 MHz .*27,2 dB weaker$/);
  marked.click();
  checkScrolls('nearest', 'nearest');
  assert.equal(slider.value, '43');
  assert.match(text(), /Move the cursor/);
  toggle.click();
  assert.equal(get('example-trace-marker'), null);
  assert.doesNotMatch(text(), /Marker/);
  toggle.click();
  marked.focus();
  snapshot = live;
  await timers.advance(1);
  assert.equal(root.activeElement, get('bin'));
  assert.equal(text(), null);
  assert.equal(marked.textContent, '');
  assert.equal(marked.getAttribute('aria-label'), null);
  assert.equal(root.querySelector('.trace-marker'), null);
  assert.doesNotMatch(get('bin').getAttribute('aria-valuetext'), /Simulated|Marker|relative/);
  const position = get('bin').value;
  marked.click();
  assert.equal(get('bin').value, position);
});

test('the sample keeps the selected frequency across updates and gives way to live readings', async t => {
  const timers = controlTimers(t);
  let snapshot = empty;
  const { root, requests, setViewer } = mount(t, () => snapshot, {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  await tick();
  const toggle = get('example-toggle'), range = get('example-bin'), chart = get('example-trace');
  const checkScrolls = trackChartFocus(range);
  const reading = () => range.getAttribute('aria-valuetext');
  const count = requests.length;
  toggle.click();
  const peak = reading();
  assert.match(peak, /^Simulated · .*412\.9 MHz .*31\.1 dB above baseline/);
  assert.equal(get('example-reading').querySelector('strong')?.textContent, '2,412.9 MHz');
  assert.equal(range.max, '80');
  range.value = '0';
  range.dispatchEvent(new dom.window.Event('input'));
  assert.match(reading(), /400 MHz/);
  const target = chart.querySelector('.plot-target');
  const left = Number(target.getAttribute('x'));
  assert.equal(Number(chart.querySelector('.cursor').getAttribute('x1')), left);
  chart.getScreenCTM = () => ({ inverse: () => ({}) });
  chart.createSVGPoint = () => ({ matrixTransform() { return this; } });
  chart.dispatchEvent(new dom.window.MouseEvent('click', { clientX: left + Number(target.getAttribute('width')), clientY: 45 }));
  assert.equal(root.activeElement, range);
  assert.match(reading(), /424 MHz/);
  get('example-peak').click();
  checkScrolls('nearest', 'nearest'); // point selection and peak return both reveal the cursor
  assert.equal(reading(), peak);
  assert.equal(root.activeElement, range);
  range.value = '1';
  range.dispatchEvent(new dom.window.Event('input'));
  assert.equal(requests.length, count);
  await timers.advance(1);
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  assert.equal(range.value, '1');
  assert.match(reading(), /400,3 MHz/);
  assert.equal(get('rf-body').hidden, true);
  snapshot = live;
  await timers.advance(1);
  assert.equal(root.activeElement, get('bin'));
  assert.equal(get('bin').value, '1');
  assert.match(get('bin').getAttribute('aria-valuetext'), /437,02 MHz .*dBFS/);
  assert.ok(get('example-spectrum').hidden && toggle.hidden);
  assert.equal(chart.children.length, 0);
  assert.equal(get('example-reading').textContent, '');
  assert.equal(reading(), null);
  toggle.click();
  assert.ok(get('example-spectrum').hidden);
});

test('first-use actions stay local until navigating to radio sources, and close on access loss', async t => {
  const { root, requests, setViewer } = mount(t, () => empty, {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  await tick();
  const setup = get('rf-setup'), toggle = get('example-toggle');
  const count = requests.length;
  assert.ok(!setup.hidden && !setup.open);
  setup.querySelector('summary').click();
  assert.ok(setup.open);
  assert.match(setup.textContent, /External receivers/);
  assert.equal(setup.querySelector('a').getAttribute('href'), get('settings-link').getAttribute('href'));
  toggle.click();
  get('example-bin').focus();
  get('example-bin').dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.equal(root.activeElement, toggle);
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  toggle.click();
  assert.equal(requests.length, count);
  get('rf-sources').click();
  await tick();
  assert.equal(requests.length, count + 1);
  assert.equal(requests.at(-1).view, 'summary');
  assert.equal(root.activeElement, get('source-nav-toggle'));
  assert.equal(get('source-nav-toggle').getAttribute('aria-expanded'), 'true');
  assert.ok(!get('source-sections').hidden);
  assert.ok(!setup.open && get('example-spectrum').hidden);
  get('tab-spectrum').click();
  await tick();
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  toggle.click();
  get('example-bin').focus();
  setViewer({ id: 'guest', is_admin: false });
  assert.ok(toggle.hidden && setup.hidden && get('rf-sources').hidden);
  assert.ok(get('example-spectrum').hidden);
  assert.equal(root.activeElement, get('signal-status'));
});

test('labels direct kernel collection without presenting missing cache as a clean channel', async t => {
  const snapshot = { ...empty, wifi_sources: [{ id: 'Home Assistant', state: 'waiting', backend: 'nl80211', count: null, interfaces: [{ name: 'radio-3', state: 'waiting', channels: [] }] }] };
  const { root } = mount(t, () => snapshot);
  await tick();
  assert.match(root.querySelector('#wifi-method').textContent, /Linux Wi-Fi driver.*without requesting a scan/i);
  assert.equal(root.querySelector('#wifi-empty').textContent, 'No recent signal readings for nearby access points.');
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
  const status = root.querySelector('#wifi-hardware-status');
  assert.match(status.textContent, /checked the adapter 4 s ago.*don’t show channel activity/i);
  snapshot.wifi_hardware.checked_at = empty.at + 1;
  root.querySelector('#refresh').click();
  await tick();
  assert.match(status.textContent, /^Timestamp is ahead of Home Assistant\./);
  snapshot.wifi_hardware.checked_at = null;
  root.querySelector('#refresh').click();
  await tick();
  assert.match(status.textContent, /^Time unknown\./);
  assert.match(root.querySelector('#wifi-hardware-rows').textContent, /6 GHz.*9.*9/);
  assert.match(root.querySelector('#wifi-empty').textContent, /no recent signal readings for nearby access points/i);
  assert.equal(root.querySelector('#wifi-table').hidden, true);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.match(root.querySelector('#signal-detail').textContent, /settings don’t show channel activity.*transmit/);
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
  assert.match(root.querySelector('#wifi-hardware-status').textContent, /Home Assistant checked the adapter/);
  assert.equal(root.querySelector('#wifi-hardware-rows').children.length, 1);

  inventory = { ...inventory, state: 'stale', bands: [] };
  root.querySelector('#refresh').click();
  await tick();
  assert.match(root.querySelector('#wifi-hardware-status').textContent, /out of date/i);
  assert.equal(root.querySelector('#wifi-hardware-table').hidden, true);
  assert.equal(root.querySelector('#wifi-hardware-rows').children.length, 0);
  assert.equal(root.querySelector('#wifi-table').hidden, false);
});

test('trace and waterfall keep precise endpoints while intermediate labels adapt to space', async t => {
  const start = 60123456781;
  const power = { ...frame, start_hz: start, step_hz: 4, peak_hz: start + 4, rise_hz: start + 4 };
  const {root, setViewer, requests} = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  const charts = ['trace', 'waterfall'].map(id => root.getElementById(id));
  let width = 242;
  for (const chart of charts) Object.defineProperty(chart, 'clientWidth', { get: () => width });
  const locale = number_format => setViewer(adminViewer, true, { locale: { number_format, language: 'en-US' } });
  locale('decimal_comma');
  await tick();
  const before = requests.length;
  const labels = chart => [...chart.querySelectorAll('.axis-label')];
  for (const chart of charts) {
    const ticks = labels(chart);
    assert.deepEqual(ticks.map(el => el.textContent), ['60.123,456781', '60.123,456793']);
    assert.ok(+ticks[0].getAttribute('y') < +ticks[1].getAttribute('y'));
    assert.equal(+chart.getAttribute('viewBox').split(' ')[2], width);
    assert.ok(+chart.getAttribute('height') > +ticks[1].getAttribute('y'));
  }
  const cursor = root.getElementById('bin');
  cursor.value = '3';
  cursor.dispatchEvent(new dom.window.Event('input'));
  for (const [w, count, style] of [[465, 3, 'comma_decimal'], [900, 5, 'decimal_comma']]) {
    width = w;
    locale(style);
    await tick();
    for (const chart of charts) {
      const ticks = labels(chart);
      assert.equal(ticks.length, count);
      assert.equal(new Set(ticks.map(el => el.getAttribute('y'))).size, 1);
      assert.equal(ticks.at(-1).textContent, count === 3 ? '60,123.456793' : '60.123,456793');
    }
    assert.equal(cursor.value, '3');
  }
  assert.equal(requests.length, before);
});

test('one hertz bins never repeat rounded ticks or lose a lone history timestamp', async t => {
  const start = 1000000000;
  const power = { ...frame, start_hz: start, step_hz: 1, peak_hz: start + 1, rise_hz: start + 1 };
  const {root} = mount(t, () => ({ ...live, power, trends: [live.trends[1]] }), {}, false, 'spectrum');
  await tick();
  for (const id of ['trace', 'waterfall']) {
    const labels = [...root.querySelectorAll('#' + id + ' .axis-label')].map(el => el.textContent);
    assert.equal(labels.length, 3);
    assert.equal(new Set(labels).size, 3);
  }
  root.getElementById('tab-overview').click();
  await tick();
  const times = root.querySelectorAll('#trend .axis-label');
  assert.equal(times.length, 1);
  assert.match(times[0].textContent, /\d\d:\d\d/);
  assert.equal(times[0].getAttribute('text-anchor'), 'middle');
});

test('large text leaves room for the power trace and keeps both time labels with their rows', async t => {
  const values_db = frame.values_db;
  const waterfall = [1200, 900, 600, 0].map(seconds => ({ at: frame.measured_at - seconds, values_db }));
  const { root } = mount(t, () => ({ ...live, power: { ...frame, waterfall } }), {}, false, 'spectrum');
  const trace = root.getElementById('trace'), heat = root.getElementById('waterfall');
  for (const chart of [trace, heat]) {
    Object.defineProperty(chart, 'clientWidth', { value: 252 });
    chart.style.fontSize = '24px';
  }
  await tick();
  const ages = [...heat.querySelectorAll('text[data-age]')];
  assert.deepEqual(ages.map(el => el.textContent), ['just now', '20 min ago']);
  assert.deepEqual(ages.map(el => el.getAttribute('aria-label')), ['just now', '20 min ago']);
  assert.equal(ages[1].querySelector('tspan').textContent, ' ago');
  const left = +ages[0].getAttribute('x') + 5;
  for (const chart of [trace, heat]) {
    const target = chart.querySelector('.plot-target');
    assert.equal(+target.getAttribute('x'), left);
    assert.ok(+target.getAttribute('width') > chart.clientWidth / 2);
    const bottom = +target.getAttribute('y') + +target.getAttribute('height');
    assert.ok(+chart.querySelector('.axis-label').getAttribute('y') >= bottom + 36);
  }
});

test('waterfall ages include delay since the last frame and reserve space for the whole label', async t => {
  const values_db = frame.values_db;
  const waterfall = [1200, 900, 600, 0].map(seconds => ({ at: frame.measured_at - seconds, values_db }));
  const { root } = mount(t, () => ({ ...live, at: frame.measured_at + 7, power: { ...frame, waterfall } }), {}, false, 'spectrum');
  await tick();
  const ages = Array.from(root.querySelectorAll('#waterfall text[data-age]'));
  assert.deepEqual(ages.map(el => el.textContent), ['7 s ago', '20 min ago']);
  assert.equal(ages[1].getAttribute('aria-label'), '20 min 7 s ago');
  assert.ok(ages.every(el => Number(el.getAttribute('x')) >= 65));
  const trace = root.querySelector('#trace .cursor');
  assert.equal(Number(trace.dataset.axis.split(',')[0]), Number(ages[0].getAttribute('x')) + 5);
});

test('a live marker compares current means without moving a pinned report or repainting either plot', async t => {
  const timers = controlTimers(t);
  let power = { ...frame, peak_hold_db: [-50, -23, -10, -20] };
  const { root, requests, setViewer } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const marker = get('marker-toggle'), cursor = get('bin'), report = get('heat-report');
  const move = i => {
    cursor.value = String(i);
    cursor.dispatchEvent(new dom.window.Event('input'));
    const comparison = get('marker-delta').textContent;
    assert.equal(cursor.getAttribute('aria-valuetext'),
      [get('cursor-value'), get('marker-value'), get('marker-delta')].map(el => el.textContent).join(' · '));
    return comparison;
  };
  report.value = String(frame.waterfall[0].at);
  report.dispatchEvent(new dom.window.Event('change'));
  const calls = requests.length;
  const trace = get('trace').querySelector('.current'), heat = get('waterfall').querySelector('.heat');
  marker.click();
  const position = get('trace-marker').getAttribute('transform');
  assert.equal(root.activeElement, cursor);
  assert.equal(marker.textContent, 'Clear marker');
  assert.equal(get('marker-comparison').hidden, false);
  assert.equal(get('marker-value').textContent, 'Marker · 2,437.02 MHz · mean -42 dBFS');
  assert.match(move(1), /Move the cursor/);
  assert.equal(move(0), 'Cursor 20 kHz lower · 31 dB weaker');
  assert.equal(move(3), 'Cursor 40 kHz higher · 34 dB weaker');
  const jump = get('marker-value');
  assert.ok(jump.getAttribute('aria-label').startsWith(jump.textContent));
  jump.focus();
  jump.click();
  assert.equal(root.activeElement, cursor);
  assert.equal(cursor.value, '1');
  assert.match(get('marker-delta').textContent, /Move the cursor/);
  move(3);
  assert.equal(get('trace-marker').getAttribute('transform'), position);
  assert.equal(get('trace').querySelector('.current'), trace);
  assert.equal(get('waterfall').querySelector('.heat'), heat);
  assert.equal(report.value, String(frame.waterfall[0].at));
  assert.equal(requests.length, calls);

  power = { ...power, values_db: [-43, -43, -43.01, -27], peak_db: -27,
    peak_hz: frame.start_hz + 3 * frame.step_hz, measured_at: frame.measured_at + 1 };
  await timers.advance(1);
  assert.match(get('marker-value').textContent, /mean -43 dBFS/);
  assert.notEqual(get('trace-marker').getAttribute('transform'), position);
  assert.equal(get('marker-delta').textContent, 'Cursor 40 kHz higher · 16 dB stronger');
  assert.equal(move(0), 'Cursor 20 kHz lower · same mean power');
  assert.match(move(2), /less than 0\.1 dB weaker/);
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  assert.match(get('marker-value').textContent, /2\.437,02 MHz/);
  assert.match(get('marker-delta').textContent, /less than 0,1 dB weaker/);
  get('peak-jump').click();
  assert.equal(get('marker-delta').textContent, 'Cursor 40 kHz higher · 16 dB stronger');
  assert.equal(report.value, String(frame.waterfall[0].at));
  marker.click();
  assert.equal(root.activeElement, cursor);
  assert.equal(cursor.value, '3');
  assert.equal(get('trace-marker'), null);
  assert.equal(get('marker-value').textContent + get('marker-delta').textContent, '');
  assert.equal(cursor.getAttribute('aria-valuetext'), get('cursor-value').textContent);
  assert.equal(requests.length, calls + 1);

  power = { ...frame, values_db: [-73.1, -73, -58, -76] };
  await timers.advance(1);
  cursor.value = '1';
  marker.click();
  assert.equal(move(0), 'Cursor 20 kHz lower · 0,1 dB weaker');
});

test('a marker belongs to one receiver, frequency grid, power unit and authorized view', async t => {
  const timers = controlTimers(t);
  let power = frame;
  const { root, setViewer } = mount(t, () => ({ ...live, power,
    power_sources: [{ ...live.power_sources[0], id: power.id, start_hz: power.start_hz,
      end_hz: power.start_hz + (power.values_db.length - 1) * power.step_hz, unit: power.unit }],
  }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const mark = () => {
    get('marker-toggle').click();
    assert.ok(get('trace-marker'));
  };
  const cleared = () => {
    assert.equal(get('trace-marker'), null);
    assert.equal(get('marker-toggle').textContent, 'Set marker');
    assert.equal(get('marker-value').getAttribute('aria-label'), null);
    assert.ok(get('marker-comparison').hidden);
    assert.equal(get('marker-value').textContent + get('marker-delta').textContent, '');
    assert.doesNotMatch(get('bin').getAttribute('aria-valuetext') ?? '', /marker/i);
  };
  for (const change of [{ id: 'garage' }, { unit: 'dBm' }, { start_hz: 433e6 }, { step_hz: 2 },
    { values_db: [-80, -60], waterfall: [{ at: frame.measured_at, values_db: [-80, -60] }] }]) {
    mark();
    get('marker-value').focus();
    power = { ...power, ...change };
    power.peak_hz = power.start_hz + power.step_hz;
    power.baseline_db = null;
    power.rise_hz = power.peak_hz;
    power.peak_db = power.values_db[1];
    await timers.advance(1);
    cleared();
    assert.equal(root.activeElement, get('bin'));
  }
  mark();
  get('bin').value = '0';
  get('bin').dispatchEvent(new dom.window.Event('input'));
  assert.equal(get('marker-delta').textContent, 'Cursor 2 Hz lower · 20 dB weaker');
  get('marker-value').focus();
  power = { ...power, state: 'stale' };
  await timers.advance(1);
  cleared();
  assert.equal(root.activeElement, get('receiver'));
  power = frame;
  await timers.advance(1);
  mark();
  get('tab-overview').click();
  cleared();
  get('tab-spectrum').click();
  await tick();
  mark();
  setViewer({ id: 'guest', is_admin: false });
  cleared();
  get('marker-toggle').click();
  cleared();
});

test('peak shortcut compares only the current mean and keeps the selected waterfall report', async t => {
  const timers = controlTimers(t);
  let power = { ...frame, baseline_db: [-70, -76, -58, -76.01], peak_hold_db: [-20, -40, -50, -71] };
  const { root, dom, requests, setViewer } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const input = get('bin');
  const move = i => {
    input.value = String(i);
    input.dispatchEvent(new dom.window.Event('input'));
    assert.equal(get('cursor-value').textContent, input.getAttribute('aria-valuetext'));
    return get('cursor-value').textContent;
  };
  assert.match(move(0), /mean -73 dBFS · 3 dB below baseline · peak -20 dBFS/);
  assert.match(move(2), /at baseline/);
  assert.match(move(3), /less than 0[.,]1 dB above baseline/);
  const history = get('heat-report');
  history.value = String(frame.waterfall[0].at);
  history.dispatchEvent(new dom.window.Event('change'));
  const calls = requests.length;
  get('peak-jump').click();
  assert.equal(requests.length, calls);
  assert.equal(root.activeElement, input);
  assert.equal(input.value, '1');
  assert.match(input.getAttribute('aria-valuetext'), /mean -42 dBFS · 34 dB above baseline/);
  assert.equal(history.value, String(frame.waterfall[0].at));
  assert.match(get('heat-reading').textContent, /mean -76 dBFS/);
  assert.doesNotMatch(get('heat-reading').textContent, /baseline/);
  power = { ...power, peak_hz: frame.start_hz, peak_db: -30, values_db: [-30, -42, -58, -76] };
  await timers.advance(1);
  assert.equal(input.value, '1');
  get('peak-jump').click();
  assert.equal(input.value, '0');
  assert.match(input.getAttribute('aria-valuetext'), /40 dB above baseline/);
  for (const baseline_db of [null, [-90], [-80, -77, null, -80]]) {
    power = { ...power, baseline_db };
    await timers.advance(1);
    assert.ok(get('trace-baseline').hidden);
    assert.equal(get('trace').querySelector('.reference'), null);
    assert.doesNotMatch(move(0), /baseline/);
  }
  power = frame;
  await timers.advance(1);
  assert.equal(get('trace-baseline').hidden, false);
  assert.match(move(0), /2 dB above baseline/);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(get('cursor-value').textContent, '');
  assert.equal(get('peak-jump').getAttribute('aria-label'), null);
  assert.ok(get('trace-baseline').hidden);
});

test('waterfall keeps the selected instant across a clock change and resumes at the same frequency', async t => {
  const timers = controlTimers(t);
  const old = Date.parse('2026-11-01T05:59:59.125Z') / 1000;
  const at = old + 2;
  const power = { ...frame, measured_at: at, waterfall: [
    { ...frame.waterfall[0], at: old }, { ...frame.waterfall[1], at },
  ] };
  const { root, setViewer, requests } = mount(t, () => ({ ...live, at, power }), {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  const zone = time_zone => setViewer(adminViewer, true, {
    locale: { time_zone: 'server', time_format: '24', language: 'en-US' }, config: { time_zone },
  });
  zone('America/New_York');
  await tick();
  const report = get('heat-report'), latest = get('heat-latest'), time = get('heat-at');
  assert.ok(latest.disabled);
  assert.match(report.options[1].textContent, /01:00:01\.125 GMT-5/);
  assert.match(report.options[2].textContent, /01:59:59\.125 GMT-4/);
  report.value = String(old);
  report.dispatchEvent(new dom.window.Event('change'));
  assert.ok(!latest.disabled && !time.hidden);
  assert.match(time.textContent, /01:59:59\.125 GMT-4/);
  assert.equal(time.dateTime, '2026-11-01T05:59:59.125Z');
  latest.focus();
  zone('UTC');
  assert.equal(root.activeElement, latest);
  assert.equal(report.value, String(old));
  assert.equal(time.textContent, '05:59:59.125');
  get('bin').value = '0';
  get('bin').dispatchEvent(new dom.window.Event('input'));
  latest.click();
  assert.equal(root.activeElement, report);
  assert.equal(report.value, '');
  assert.equal(get('bin').value, '0');
  assert.ok(latest.disabled);
  assert.equal(time.textContent, '06:00:01.125');
  assert.equal(requests.length, 1);
  report.value = String(old);
  report.dispatchEvent(new dom.window.Event('change'));
  latest.focus();
  power.unit = 'dB relative';
  await timers.advance(1);
  assert.equal(root.activeElement, report);
  assert.ok(latest.disabled);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(time.textContent, '');
  assert.equal(time.hasAttribute('datetime'), false);
  assert.equal(report.options.length, 0);
});

test('pinned power compares only the selected bin against a matching latest report', async t => {
  const timers = controlTimers(t);
  const old = { at: frame.measured_at - 5, values_db: [-70, -76, -58, -75.96] };
  const last = { at: frame.measured_at, values_db: frame.values_db };
  let power = { ...frame, waterfall: [old, last] };
  const { root, requests } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const change = get('heat-change'), report = get('heat-report');
  const move = index => {
    get('bin').value = String(index);
    get('bin').dispatchEvent(new dom.window.Event('input'));
    return change.textContent;
  };
  assert.ok(change.hidden);
  report.value = String(old.at);
  report.dispatchEvent(new dom.window.Event('change'));
  assert.ok(!change.hidden);
  assert.match(report.getAttribute('aria-describedby'), /heat-change/);
  assert.match(get('bin').getAttribute('aria-valuetext'), /^Latest/);
  assert.equal(move(0), 'Latest mean is 3 dB lower');
  assert.equal(move(1), 'Latest mean is 34 dB higher');
  assert.equal(move(2), 'Same mean power as the latest report');
  assert.equal(move(3), 'Within 0.1 dB of the latest mean');
  assert.equal(requests.length, 1);
  for (const waterfall of [
    [old, { ...last, at: last.at - 1 }],
    [old, { ...last, values_db: [-73, -42, -58, -77] }],
    [last],
  ]) {
    power = { ...frame, waterfall };
    await timers.advance(1);
    assert.ok(change.hidden);
    assert.equal(change.textContent, '');
  }
  power = { ...frame, waterfall: [old, last] };
  await timers.advance(1);
  assert.ok(!change.hidden);
  get('heat-latest').click();
  assert.ok(change.hidden);
  assert.equal(change.textContent, '');
  assert.doesNotMatch(get('bin').getAttribute('aria-valuetext'), /^Latest/);
});

test('waterfall selection follows report time through new frames and shows expiry without substituting a value', async t => {
  const { poll } = controlTimers(t);
  const old = { ...frame.waterfall[0], missing_before: 2 };
  let power = { ...frame, waterfall: [old, frame.waterfall[1]] };
  const { root, requests } = mount(t, () => ({ ...live, at: power.measured_at, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const report = get('heat-report');
  const select = at => {
    report.value = String(at);
    report.dispatchEvent(new dom.window.Event('change'));
  };
  assert.match(get('heat-reading').textContent, /just now.*mean -42 dBFS/);
  const top = Number(get('heat-point').getAttribute('cy'));
  select(old.at);
  assert.ok(Number(get('heat-point').getAttribute('cy')) > top);
  assert.match(get('heat-reading').textContent, /3 s ago.*mean -76 dBFS · 2 missing windows before/);
  assert.match(get('cursor-value').textContent, /mean -42 dBFS/);
  assert.equal(requests.length, 1);
  const at = power.measured_at + 1;
  power = { ...power, measured_at: at, waterfall: [...power.waterfall, { at, values_db: frame.values_db }] };
  report.focus();
  poll();
  await tick();
  assert.equal(root.activeElement, report);
  assert.equal(report.value, String(old.at));
  assert.match(get('heat-reading').textContent, /4 s ago.*mean -76/);
  power = { ...power, waterfall: power.waterfall.slice(1) };
  poll();
  await tick();
  assert.match(get('heat-reading').textContent, /left the history/);
  assert.doesNotMatch(get('heat-reading').textContent, /dBFS/);
  assert.equal(get('heat-point').getAttribute('display'), 'none');
  get('heat-latest').click();
  assert.equal(root.activeElement, report);
  assert.equal(report.value, '');
  assert.ok(get('heat-latest').disabled);
  assert.match(get('heat-reading').textContent, /mean -42/);
  select(frame.measured_at);
  power = { ...power, unit: 'dB relative' };
  poll();
  await tick();
  assert.equal(report.value, '');
  assert.match(get('heat-reading').textContent, /mean -42 dB relative/);
});

test('waterfall gap shortcuts pin real reports newest first and preserve the frequency', async t => {
  const { poll } = controlTimers(t);
  const [first, latest] = frame.waterfall;
  const older = { ...first, at: first.at + .5, missing_before: 2 };
  const newer = { ...first, at: first.at + 2, missing_before: 1 };
  let power = { ...frame, capture_mode: 'continuous', missing_windows: 3, waterfall: [first, older, newer, latest] };
  const { root, requests } = mount(t, () => ({ ...live, at: power.measured_at, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const report = get('heat-report'), next = get('heat-gap-next'), count = get('heat-gap-count');
  get('bin').value = '2';
  assert.equal(count.textContent, '2 gaps in view');
  assert.equal(next.textContent, 'Show gap');
  next.click();
  assert.equal(root.activeElement, report);
  assert.equal(report.value, String(newer.at));
  assert.equal(count.textContent, 'Gap 1 of 2');
  assert.equal(next.textContent, 'Next gap');
  assert.match(get('heat-reading').textContent, /mean -77 dBFS.*1 missing window before this report/);
  assert.doesNotMatch(get('heat-change').textContent, /gap/);
  next.click();
  assert.equal(report.value, String(older.at));
  assert.equal(count.textContent, 'Gap 2 of 2');
  assert.match(get('heat-change').textContent, /19 dB higher.*1 gap since this report/);
  next.click();
  assert.equal(report.value, String(newer.at));
  report.value = String(first.at);
  report.dispatchEvent(new dom.window.Event('change'));
  assert.match(get('heat-change').textContent, /2 gaps since this report/);
  assert.equal(get('bin').value, '2');
  assert.equal(requests.length, 1);
  next.focus();
  power = { ...power, waterfall: [latest] };
  poll();
  await tick();
  assert.equal(root.activeElement, report);
  assert.ok(get('heat-gaps').hidden);
  assert.match(get('heat-reading').textContent, /left the history/);
  assert.match(get('capture-summary').textContent, /3 missing windows/);
  assert.ok(get('heat-change').hidden);
});

test('waterfall never infers gaps from elapsed time, burst captures or ambiguous timestamps', async t => {
  const { poll } = controlTimers(t);
  const [first, latest] = frame.waterfall;
  const gap = { ...latest, missing_before: 3 };
  let power = frame;
  const { root } = mount(t, () => ({ ...live, at: power.measured_at, power }), {}, false, 'spectrum');
  await tick();
  for (const patch of [
    { waterfall: [first, latest] },
    { waterfall: [first, gap], capture_mode: 'burst' },
    { waterfall: [latest, gap] },
    { waterfall: [first, { ...gap, missing_before: -1 }] },
    { waterfall: [first, { ...gap, missing_before: 1.5 }] },
    { waterfall: [first, gap], measured_at: latest.at + 1 },
  ]) {
    power = { ...frame, ...patch };
    poll();
    await tick();
    assert.ok(root.getElementById('heat-gaps').hidden);
    assert.equal(root.querySelector('#waterfall .capture-gap'), null);
    assert.doesNotMatch(root.getElementById('heat-reading').textContent, /missing/);
  }
});

test('waterfall runs paint every grouped maximum at the full 48 by 512 history limit', async t => {
  // Include single-color rows, alternating cells and runs ending at either edge.
  const waterfall = Array.from({ length: 48 }, (_, j) => ({
    at: frame.measured_at - 47 + j,
    values_db: Array.from({ length: 512 }, (_, i) => {
      const col = Math.floor(i / 4);
      const level = j % 3 === 0 ? 0 : j % 3 === 1 ? col % 2 * 50 : Math.floor((col + j) / 5) % 11 * 5;
      return i % 4 === (col + j) % 4 ? -90 + level : -103;
    }),
  }));
  const values_db = waterfall.at(-1).values_db;
  const power = { ...frame, values_db, baseline_db: null, waterfall,
    peak_db: -40, peak_hz: frame.start_hz + frame.step_hz * values_db.indexOf(-40) };
  const { root } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const heat = root.getElementById('waterfall');
  const area = heat.querySelector('.plot-target');
  const [left, top, width, height] = ['x', 'y', 'width', 'height'].map(attr => Number(area.getAttribute(attr)));
  const paths = [...heat.querySelectorAll('path.heat')];
  const cells = waterfall.map(() => Array(128).fill(null));
  const counts = Array(48).fill(0);
  for (const [color, path] of paths.entries()) {
    const commands = path.getAttribute('d');
    for (const match of commands.matchAll(/M([\d.]+),([\d.]+)h([\d.]+)v([\d.]+)h-\3z/g)) {
      const [x, y, w, h] = match.slice(1).map(Number);
      const row = Math.round((y - top) / height * 48);
      const first = Math.round((x - left) / width * 128);
      const last = Math.round((x + w - left) / width * 128);
      assert.ok(Math.abs(h - height / 48) < .2);
      counts[row]++;
      for (let column = first; column < last; column++) {
        assert.equal(cells[row][column], null);
        cells[row][column] = color;
      }
    }
  }
  for (const [j, row] of waterfall.entries()) {
    const expected = Array.from({ length: 128 }, (_, col) => {
      const max = Math.max(...row.values_db.slice(4 * col, 4 * col + 4));
      return Math.min(paths.length - 1, Math.floor((max + 90) * paths.length / 50));
    });
    assert.deepEqual(cells[47 - j], expected);
    assert.equal(counts[47 - j], expected.filter((value, i) => value !== expected[i - 1]).length);
  }
});

test('waterfall picks the displayed peak, pins its time and keeps it across live frequency changes', async t => {
  const timers = controlTimers(t);
  const old = Array(257).fill(-85);
  old[1] = -40;
  old[0] = -40.01;
  old[255] = old[256] = -60;
  const current = Array(257).fill(-90);
  current[0] = -51;
  const power = { ...frame, values_db: current, baseline_db: null, waterfall: [
    { at: frame.measured_at - 7, values_db: old, missing_before: 2 },
    { at: frame.measured_at, values_db: current },
  ] };
  const { root, requests } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const bin = get('bin'), report = get('heat-report');
  const checkScrolls = trackChartFocus(bin);
  const pick = (chart, clientX, clientY) => {
    chart.getScreenCTM = () => ({ inverse: () => ({}) });
    chart.createSVGPoint = () => ({ matrixTransform() { return this; } });
    chart.dispatchEvent(new dom.window.MouseEvent('click', { clientX, clientY }));
  };
  pick(get('waterfall'), 73, 100);
  assert.equal(report.value, '');
  pick(get('waterfall'), 75, 100);
  assert.equal(report.value, String(frame.measured_at - 7));
  assert.equal(root.activeElement, report);
  assert.equal(bin.value, '1');
  assert.match(get('heat-reading').textContent, /7 s ago.*mean -40 dBFS · strongest in this column · 2 missing windows/);
  assert.match(get('cursor-value').textContent, /mean -90 dBFS/);
  bin.value = '0';
  bin.dispatchEvent(new dom.window.Event('input'));
  assert.match(get('heat-reading').textContent, /mean -40 dBFS · less than 0.1 dB below the strongest bin/);
  pick(get('trace'), 747, 80);
  checkScrolls('nearest');
  assert.equal(root.activeElement, bin);
  assert.equal(bin.value, '256');
  assert.equal(report.selectedIndex, 2);
  assert.match(get('heat-reading').textContent, /mean -60 dBFS/);
  pick(get('waterfall'), 747, 131);
  assert.equal(bin.value, '255', 'the lower frequency wins a tie in the final column');
  pick(get('waterfall'), 74, 12);
  assert.equal(bin.value, '0');
  assert.equal(report.value, String(frame.measured_at), 'even the newest row is explicitly pinned');
  assert.equal(requests.length, 1);
  power.waterfall.push({ at: frame.measured_at + 1, values_db: old });
  await timers.advance(1);
  assert.equal(report.selectedIndex, 2);
  assert.match(get('heat-reading').textContent, /mean -51 dBFS/);
  root.getElementById('tab-overview').click();
  pick(get('trace'), 747, 80);
  assert.equal(bin.value, '0');
});

test('a single-bin column has no redundant peak label beside grouped columns', async t => {
  const values_db = Array(192).fill(-65);
  const power = { ...frame, values_db, waterfall: [{ at: frame.measured_at, values_db }] };
  const { root } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const bin = root.getElementById('bin');
  const reading = root.getElementById('heat-reading');
  for (const [index, expected] of [[0, /mean -65 dBFS$/], [1, /mean -65 dBFS · strongest in this column$/]]) {
    bin.value = String(index);
    bin.dispatchEvent(new dom.window.Event('input'));
    assert.match(reading.textContent, expected);
  }
});

test('waterfall cursor stays in the heat column containing the chosen FFT bin', async t => {
  const n = 512;
  const values = Array.from({ length: n }, (_, i) => -80 + i % 5);
  const measured = { ...frame, values_db: values, baseline_db: null,
    waterfall: [{ at: frame.measured_at, values_db: values }] };
  const { root } = mount(t, () => ({ ...live, power: measured }), {}, false, 'spectrum');
  await tick();
  const cursor = root.querySelector('#bin');
  const marker = root.querySelector('#waterfall line.cursor');
  const [first] = marker.dataset.axis.split(',').map(Number);
  cursor.value = 3;
  cursor.dispatchEvent(new dom.window.Event('input'));
  assert.equal(Number(marker.getAttribute('x1')), first);
  assert.equal(Number(root.querySelector('#heat-point').getAttribute('cx')), first);
  assert.match(root.querySelector('#heat-reading').textContent, /mean -77 dBFS · strongest in this column$/);
  cursor.value = 4;
  cursor.dispatchEvent(new dom.window.Event('input'));
  assert.ok(Number(marker.getAttribute('x1')) > first);
  cursor.value = 5;
  cursor.dispatchEvent(new dom.window.Event('input'));
  assert.match(root.querySelector('#heat-reading').textContent, /mean -80 dBFS · column max -76 dBFS/);
});

for (const [page, control, data, target = 'tab-' + page] of [
  ['spectrum', 'receiver', live],
  ['spectrum', 'bin', live],
  ['spectrum', 'peak-jump', live],
  ['spectrum', 'heat-report', live],
  ['surveys', 'sweep-source', { ...empty, sweep_sources: [{ id: 'rx', state: 'fresh' }] }],
  ['sources', 'wifi-select', { ...live, wifi_sources: [...live.wifi_sources, { ...live.wifi_sources[0], id: 'relay' }] }, 'wifi-empty'],
]) {
  test(`focus moves to ${target} when ${control} disappears`, async t => {
    const { poll } = controlTimers(t);
    let current = data;
    const { root, requests } = mount(t, () => current, {}, false, page);
    await tick();
    const field = root.getElementById(control);
    assert.equal(field.closest('[hidden]'), null);
    field.focus();
    assert.equal(root.activeElement, field);
    current = empty;
    poll();
    await tick();
    assert.ok(field.closest('[hidden]'));
    if (control === 'wifi-select') assert.equal(root.querySelector('#wifi-observer').textContent, '');
    assert.equal(root.activeElement, root.getElementById(target));
    assert.equal(root.activeElement.closest('[hidden]'), null);
    assert.equal(requests.length, 2);
  });
}

test('Overview uses the same receiver priority as automatic live power', async t => {
  for (const [first, second] of [['learning', 'observing'], ['observing', 'candidate'], ['candidate', 'elevated'], ['elevated', 'elevated']]) {
    const rows = [{ id: 'alpha', state: first }, { id: 'beta', state: second }];
    const { root, requests } = mount(t, () => ({ ...empty, power_sources: rows }));
    await tick();
    root.querySelector('#measure-power button').click();
    await tick();
    assert.equal(requests.at(-1).source, first === second ? 'alpha' : 'beta');
  }
});

test('one receiver shows only valid learning counts and keeps focus through updates', async t => {
  const timers = controlTimers(t);
  const row = { id: 'office', state: 'learning', baseline_frames: 2, baseline_target: 6,
    measured_at: empty.at - 5, start_hz: 433e6, end_hz: 434e6 };
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, feed_enabled: true, power_sources: [row] }));
  await tick();
  const get = id => root.getElementById(id);
  const list = get('power-coverage');
  const button = list.querySelector('button');
  const bar = list.querySelector('progress');
  assert.match(bar.getAttribute('aria-label'), /office/);
  assert.equal(bar.getAttribute('aria-valuetext'), '2 of 6 reports');
  assert.equal(bar.closest('[role="status"], [aria-live]'), null);
  button.focus();
  row.baseline_frames++;
  await timers.advance(1);
  assert.equal(list.querySelector('progress'), bar);
  assert.equal(bar.value, 3);
  assert.equal(bar.max, 6);
  assert.match(button.textContent, /3 of 6 reports/);
  for (const target of [undefined, '8', 3, -1, 4.5]) {
    row.baseline_target = target;
    await timers.advance(1);
    assert.equal(list.querySelector('progress'), null);
    assert.match(button.textContent, /Learning baseline/);
    assert.doesNotMatch(button.textContent, /reports/);
  }
  Object.assign(row, { baseline_frames: 1, baseline_target: 8 });
  await timers.advance(1);
  assert.match(button.textContent, /1 of 8 reports/);
  Object.assign(row, { state: 'stale', measured_at: empty.at - 90 });
  await timers.advance(1);
  assert.equal(list.querySelector('progress'), null);
  assert.match(button.textContent, /Last measured 1 min 30 s ago/);
  assert.doesNotMatch(button.textContent, /MHz/);
  assert.equal(root.activeElement, button);
  row.state = 'observing';
  await timers.advance(1);
  assert.equal(list.children.length, 0);
  assert.equal(root.activeElement, get('go-spectrum'));
  assert.ok(requests.every(r => r.view === 'summary' && !r.source));
  row.state = 'learning';
  await timers.advance(1);
  assert.ok(list.querySelector('progress'));
  setViewer({ id: 'limited', is_admin: false });
  await tick();
  assert.equal(list.children.length, 0);
});

test('mixed receiver coverage keeps monitoring separate from learning and stale ranges', async t => {
  const timers = controlTimers(t);
  const monitoring = { ...live.power_sources[0], state: 'observing' };
  const learning = { id: 'studio', state: 'learning', start_hz: 433920001, end_hz: 433922001, baseline_frames: 3, baseline_target: 10 };
  const stale = live.power_sources[1];
  let rows = [monitoring, learning, stale];
  const { root, requests } = mount(t, request => ({
    ...live, alarm: false, power_sources: rows,
    power: request.source === 'studio' ? { ...frame, id: 'studio', baseline_db: null } : frame,
  }));
  await tick();
  const get = id => root.getElementById(id);
  const button = id => get('power-coverage').querySelector('[data-id="' + id + '"] button');
  assert.match(get('signal-detail').textContent, /1 of 3 receivers can trigger alerts/);
  assert.equal(get('signal-status').textContent, 'No sustained rise in power');
  assert.match(get('signal-detail').textContent, /Each needs recent readings and a baseline/);
  assert.match(button('sdr').textContent, /Monitoring/);
  assert.match(button('studio').getAttribute('aria-label'), /433.920001 MHz.*433.922001 MHz.*Learning · 3 of 10 reports/);
  assert.match(button('garage').textContent, /Last measured 1 min 10 s ago.*Out of date/);
  assert.doesNotMatch(button('garage').textContent, /MHz/);
  const studio = button('studio');
  studio.focus();
  rows = [learning, { id: 'attic', state: 'candidate' }, monitoring];
  await timers.advance(1);
  assert.equal(root.activeElement, studio);
  assert.match(button('attic').textContent, /Frequency range unavailable.*Checking a possible rise/);
  assert.equal(get('signal-status').textContent, 'Checking a possible rise');
  assert.match(get('signal-detail').textContent, /2 of 3 receivers can trigger alerts/);
  assert.ok(requests.every(r => r.view === 'summary' && !r.source));
  studio.click();
  await tick();
  assert.equal(requests.at(-1).source, 'studio');
  assert.equal(get('receiver').value, 'studio');
  assert.match(get('baseline-note').textContent, /studio/);
  assert.equal(root.activeElement, get('tab-spectrum'));
});

test('expected receivers remain selectable through startup, outage, first report and pause', async t => {
  const timers = controlTimers(t);
  const id = 'Probe_A';
  let state = 'waiting';
  const { root, requests } = mount(t, () => {
    const reported = state === 'reporting';
    return { ...empty, feed_enabled: state !== 'disabled',
      receiver_health: { state: state === 'missing' ? 'fault' : state, expected: 1,
        fault: state === 'missing', reporting: Number(reported), receivers: [{ id, state }] },
      power_sources: reported ? [{ id, state: 'learning', baseline_frames: 1 }] : [],
      // An inconsistent legacy reply must not turn a watch entry into a reading.
      power: { ...frame, id, baseline_db: null },
    };
  });
  const get = id => root.getElementById(id);
  await tick();
  const button = get('power-coverage').querySelector('button');
  assert.match(button.textContent, /Probe_A.*Expected receiver.*Waiting for first report/);
  assert.match(get('next-step-detail').textContent, /startup or reload/);
  assert.equal(get('measure-power').textContent, 'No report');
  assert.equal(get('go-spectrum').dataset.live, 'false');
  button.focus();
  state = 'missing';
  await timers.advance(1);
  assert.equal(root.activeElement, button);
  assert.match(button.textContent, /No report received/);
  assert.equal(get('receiver-message').textContent, 'No reports from Probe_A yet.');
  button.click();
  await tick();
  assert.equal(requests.at(-1).source, id);
  assert.ok(get('rf-body').hidden);
  assert.match(get('rf-empty').textContent, /sender is running.*ID must match “Probe_A” exactly/);
  assert.equal(get('receiver').value, id);
  assert.equal(get('receiver').selectedOptions[0].textContent, 'Probe_A · Missing');
  assert.equal(get('receiver-actions').childElementCount, 0);
  state = 'reporting';
  await timers.advance(1);
  assert.equal(get('rf-body').hidden, false);
  assert.equal(get('receiver').options.length, 2);
  assert.equal(get('receiver-message').textContent, 'Probe_A is reporting.');
  assert.equal(get('receiver').value, id);
  assert.match(get('baseline-note').textContent, /Probe_A/);
  state = 'disabled';
  await timers.advance(1);
  assert.ok(get('rf-body').hidden);
  assert.equal(get('trace').childElementCount, 0);
  assert.equal(get('rf-empty-title').textContent, 'Reports paused');
  assert.match(get('rf-empty').textContent, /sender may still be running/);
  assert.match(get('receiver').selectedOptions[0].textContent, /Reports paused/);
  assert.equal(get('receiver-watch').dataset.fault, 'false');
  assert.match(get('receiver-message').textContent, /paused because external reports are off/);
  assert.equal(get('receiver-actions').childElementCount, 0);
  assert.ok(get('receiver-auto').hidden);
});

test('receiver warnings open the requested ID and discard late replies from another receiver', async t => {
  const { root, calls, requests, poll } = stalledPanel(t);
  const get = id => root.getElementById(id);
  const receivers = [{ id: 'attic', state: 'missing' }, { id: 'garage', state: 'stale' }];
  const data = { ...live, receiver_health: { expected: 2, reporting: 0, state: 'fault', fault: true, receivers } };
  calls[0].resolve(data);
  await tick();
  const [attic, garage] = get('receiver-actions').children;
  assert.match(get('receiver-message').textContent, /No current reports from attic, garage/);
  assert.equal(attic.textContent, 'Check attic');
  assert.equal(garage.textContent, 'Check garage');
  garage.focus();
  poll();
  calls[1].resolve({ ...data, receiver_health: { ...data.receiver_health, receivers: [...receivers].reverse() } });
  await tick();
  assert.equal(root.activeElement, garage);
  garage.click();
  assert.equal(requests.at(-1).source, 'garage');
  calls[2].resolve(data);
  await tick();
  assert.equal(root.activeElement, get('tab-spectrum'));
  assert.match(get('rf-empty-title').textContent, /out of date/);
  assert.match(get('rf-empty').textContent, /garage last measured power/);
  assert.deepEqual([...get('receiver-actions').children], [attic]);
  poll();
  attic.click();
  assert.equal(root.activeElement, get('receiver'));
  assert.equal(get('receiver').value, 'attic');
  assert.ok(get('rf-body').hidden);
  assert.doesNotMatch(get('rf-empty').textContent, /garage/);
  calls[3].resolve(data);
  await tick();
  assert.equal(requests.at(-1).source, 'attic');
  assert.ok(get('rf-body').hidden);
  calls[4].resolve(data);
  await tick();
  assert.match(get('rf-empty').textContent, /ID must match “attic” exactly/);
  assert.deepEqual([...get('receiver-actions').children].map(button => button.value), ['garage']);
  attic.click();
  assert.equal(requests.length, 5);
  get('tab-overview').click();
  calls[5].resolve(data);
  await tick();
  assert.equal(get('receiver-actions').childElementCount, 2);
});

test('receiver warnings keep focus on recovery and disappear when the view expires', async t => {
  const { root, calls, poll, setHidden } = stalledPanel(t);
  const get = id => root.getElementById(id);
  const missing = { ...empty, feed_enabled: true, receiver_health: { expected: 1, reporting: 0, fault: true,
    state: 'fault', receivers: [{ id: 'sdr', state: 'missing' }] } };
  calls[0].resolve(missing);
  await tick();
  const actions = get('receiver-actions');
  assert.equal(actions.firstChild.getAttribute('aria-label'), 'Check receiver sdr');
  actions.firstChild.focus();
  poll();
  calls[1].resolve({ ...live, receiver_health: { expected: 1, reporting: 1, fault: false,
    state: 'reporting', receivers: [{ id: 'sdr', state: 'reporting' }] } });
  await tick();
  assert.equal(actions.childElementCount, 0);
  assert.equal(root.activeElement, get('receiver-message'));
  assert.equal(root.activeElement.textContent, 'sdr is reporting.');
  poll();
  calls[2].resolve(missing);
  await tick();
  actions.firstChild.focus();
  setHidden(true);
  assert.equal(get('receiver-watch').hidden, true);
  assert.equal(actions.childElementCount, 0);
  assert.equal(root.activeElement, get('tab-overview'));
});

test('missing expected IDs count once alongside current sources without claiming their bands', async t => {
  const current = { ...live.power_sources[0], id: 'probe', state: 'observing' };
  const { root } = mount(t, () => ({ ...live, alarm: false, power_sources: [current], power: null,
    receiver_health: { expected: 2, reporting: 1, state: 'fault', fault: true,
      receivers: [{ id: 'Probe', state: 'missing' }, { id: 'probe', state: 'reporting' }] },
  }));
  await tick();
  const get = id => root.getElementById(id);
  assert.match(get('signal-detail').textContent, /1 of 2 receivers can trigger alerts/);
  assert.equal(get('power-coverage').childElementCount, 2);
  const missing = [...get('power-coverage').children].find(item => item.dataset.id === 'Probe').firstElementChild;
  assert.match(missing.textContent, /^ProbeExpected receiverNo report received$/);
  assert.doesNotMatch(missing.textContent, /MHz/);
  missing.click();
  await tick();
  assert.match(get('rf-empty').textContent, /ID must match “Probe” exactly/);
  assert.equal(get('receiver-other').textContent, 'View probe');
  assert.equal(get('receiver-auto').hidden, false);
});

test('a live shortcut pins the named receiver and never retargets a focused button', async t => {
  const timers = controlTimers(t);
  const old = { ...live.power_sources[1], state: 'stale', measured_at: null };
  const studio = { ...live.power_sources[0], id: 'studio', state: 'observing' };
  const roof = { ...studio, id: 'roof', state: 'elevated' };
  let rows = [studio, old];
  const { root, requests, setViewer } = mount(t, request => ({
    ...live, power_sources: rows, power: request.source === old.id ? null : { ...frame, id: request.source || studio.id },
  }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const select = get('receiver');
  select.value = old.id;
  select.dispatchEvent(new dom.window.Event('change'));
  await tick();
  assert.equal(get('rf-empty').textContent, 'No measurement time is available for garage.');
  const first = get('receiver-other');
  assert.equal(first.textContent, 'View studio');
  first.focus();
  await timers.advance(1);
  assert.equal(root.activeElement, first);
  rows = [studio, old, roof];
  await timers.advance(1);
  assert.equal(root.activeElement, select);
  assert.equal(get('receiver-other').textContent, 'View roof');
  assert.equal(first.isConnected, false);
  const before = requests.length;
  first.click();
  assert.equal(requests.length, before);
  assert.equal(select.value, old.id);
  get('receiver-other').click();
  assert.equal(root.activeElement, select);
  assert.equal(get('receiver-other'), null);
  await tick();
  rows = [{ ...studio, state: 'elevated' }, old, { ...roof, state: 'observing' }];
  await timers.advance(1);
  assert.equal(requests.at(-1).source, 'roof');
  assert.equal(select.value, 'roof');
  assert.match(get('capture-summary').textContent, /roof/);
  select.value = old.id;
  select.dispatchEvent(new dom.window.Event('change'));
  await tick();
  assert.equal(get('receiver-other').value, 'studio');
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(get('receiver-other'), null);
});

test('receiver ID comparison offers the matching sender while automatic selection keeps the alarm first', async t => {
  const timers = controlTimers(t);
  const expected = 'Loft_NORTH', actual = 'loft_North';
  const sender = { ...live.power_sources[0], id: actual, state: 'observing' };
  const health = { expected: 1, reporting: 0, state: 'fault', fault: true, receivers: [{ id: expected, state: 'missing' }] };
  const snapshot = { ...live, power_sources: [live.power_sources[0], sender], receiver_health: health };
  const { root, requests, setViewer, setHidden } = mount(t, request => ({
    ...snapshot, power: request.source === actual ? { ...frame, id: actual } : frame,
  }));
  const get = id => root.getElementById(id);
  await tick();
  get('receiver-actions').firstElementChild.click();
  await tick();
  assert.equal(get('receiver-other').value, actual);
  assert.equal(get('receiver').value, expected);
  assert.equal(get('rf-body').hidden, true);
  assert.match(get('signal-detail').textContent, /sdr measured a sustained increase/);
  const link = get('watch-settings');
  assert.equal(link.hidden, false);
  assert.equal(link.getAttribute('href'), get('settings-link').getAttribute('href'));
  const compare = get('rf-empty').querySelector('dl');
  assert.deepEqual([...compare.querySelectorAll('dd')].map(node => node.textContent), [expected, actual]);
  assert.deepEqual([...compare.querySelectorAll('dd')].map(node => [...node.querySelectorAll('mark')].map(part => part.textContent).join('')),
    ['LORTH', 'lorth']);
  assert.equal(get('rf-empty').getAttribute('aria-atomic'), 'true');
  link.focus();
  await timers.advance(1);
  assert.equal(root.activeElement, link);
  assert.equal(get('rf-empty').querySelector('dl'), compare);
  setHidden(true);
  assert.equal(link.hidden, true);
  assert.doesNotMatch(get('rf-empty').textContent, /loft/i);
  setHidden(false);
  await tick();
  assert.equal(link.hidden, false);
  const other = get('receiver-other');
  other.focus();
  snapshot.power_sources.push({ ...sender, id: 'LOFT_NORTH' });
  await timers.advance(1);
  assert.equal(root.activeElement, get('receiver'));
  assert.equal(get('receiver-other').value, 'sdr');
  assert.equal(get('rf-empty').querySelector('dl'), null);
  const count = requests.length;
  other.click();
  assert.equal(requests.length, count);
  snapshot.power_sources.pop();
  await timers.advance(1);
  get('receiver-other').click();
  assert.equal(link.hidden, true);
  assert.equal(get('rf-empty').querySelector('dl'), null);
  await tick();
  assert.equal(requests.at(-1).source, actual);
  assert.match(get('capture-summary').textContent, /loft_North/);
  assert.equal(get('receiver-watch').dataset.fault, 'true');
  get('receiver-actions').firstElementChild.click();
  await tick();
  get('receiver-auto').click();
  await tick();
  assert.equal(requests.at(-1).source, undefined);
  assert.match(get('capture-summary').textContent, /sdr/);
  get('receiver-actions').firstElementChild.click();
  await tick();
  assert.equal(link.hidden, false);
  link.focus();
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(link.hidden, true);
  assert.equal(get('rf-empty').querySelector('dl'), null);
  assert.doesNotMatch(get('rf-empty').textContent, /loft/i);
});

test('receiver settings are available for confirmed missing and paused watches and follow live recovery', async t => {
  const timers = controlTimers(t);
  const id = 'Roof';
  const health = { expected: 1, reporting: 0, state: 'fault', fault: true, receivers: [{ id, state: 'missing' }] };
  const snapshot = { ...empty, feed_enabled: true, receiver_health: health };
  const { root } = mount(t, () => snapshot, {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  await tick();
  const link = get('watch-settings');
  assert.equal(link.hidden, false);
  assert.equal(link.textContent, 'Review receiver IDs');
  assert.equal(get('rf-setup').hidden, true);
  assert.equal(get('example-toggle').hidden, false);
  link.focus();
  for (const fields of [{ state: 'waiting', fault: null, receivers: [{ id, state: 'waiting' }] },
    { expected: 2 }, { fault: false }, { receivers: [{ id, state: 'stale' }] },
    { expected: 2, receivers: [...health.receivers, ...health.receivers] }, { receivers: [{ id: 'bad id', state: 'missing' }] }]) {
    snapshot.receiver_health = { ...health, ...fields };
    await timers.advance(1);
    assert.equal(link.hidden, true);
  }
  snapshot.receiver_health = { ...health, state: 'disabled', fault: null, receivers: [{ id, state: 'disabled' }] };
  await timers.advance(1);
  assert.equal(link.hidden, true);
  snapshot.feed_enabled = false;
  await timers.advance(1);
  assert.equal(link.hidden, false);
  assert.equal(link.textContent, 'Receiver settings');
  assert.match(get('rf-empty').textContent, /Allow external receiver reports.*access key/);
  const file = new URL('../custom_components/spectrum_observatory/translations/en.json', import.meta.url);
  const fields = JSON.parse(readFileSync(file, 'utf8')).options.step.init.sections.external_receivers.data;
  assert.ok(get('rf-empty').textContent.includes(fields.collector_enabled));
  link.focus();
  Object.assign(snapshot, live, { receiver_health: undefined });
  await timers.advance(1);
  assert.equal(link.hidden, true);
  assert.equal(root.activeElement, get('bin'));
});

test('capitalization hints require one live unwatched ID and one missing expectation', async t => {
  const timers = controlTimers(t);
  const current = { ...live.power_sources[0], id: 'probe_A', state: 'observing' };
  const expected = { id: 'Probe_A', state: 'missing' };
  let rows = [current], watch = [expected];
  const { root, requests } = mount(t, () => ({ ...live, alarm: false, power_sources: rows, power: null,
    receiver_health: { expected: watch.length, reporting: 0, state: 'fault', fault: true, receivers: watch },
  }));
  await tick();
  const get = id => root.getElementById(id);
  const shortcut = [...get('power-coverage').children].find(item => item.dataset.id === expected.id).firstElementChild;
  assert.match(shortcut.textContent, /Check ID capitalization/);
  shortcut.click();
  await tick();
  assert.match(get('rf-empty').textContent, /Expected IDProbe_A.*Sender IDprobe_A.*same receiver.*capitalization/);
  assert.equal(get('receiver').value, expected.id);
  assert.ok(get('rf-body').hidden);
  for (const [sources, watched] of [
    [[current, { ...current, id: 'PROBE_A' }], [expected]],
    [[current], [expected, { id: current.id, state: 'reporting' }]],
    [[{ ...current, state: 'stale' }], [expected]],
    [[current], [{ ...expected, state: 'waiting' }]],
    [[{ ...current, id: 'probe-a' }], [expected]],
  ]) {
    rows = sources;
    watch = watched;
    await timers.advance(1);
    assert.doesNotMatch(get('rf-empty').textContent, /capitalization/);
    assert.doesNotMatch(shortcut.textContent, /capitalization/);
    assert.equal(requests.at(-1).source, expected.id);
  }
  rows = [current, { ...current, id: expected.id, state: 'learning' }];
  watch = [{ ...expected, state: 'reporting' }];
  await timers.advance(1);
  assert.match(shortcut.textContent, /Learning baseline/);
  assert.doesNotMatch(shortcut.getAttribute('aria-label'), /capitalization/);
});

test('coverage preserves rise attribution and clears obsolete shortcuts on removal and disconnect', async t => {
  const timers = controlTimers(t);
  let rows = [...live.power_sources];
  const { root, setViewer } = mount(t, () => ({ ...live, power_sources: rows, power: null }));
  const get = id => root.getElementById(id);
  await tick();
  const list = get('power-coverage');
  const stale = list.querySelector('[data-id="garage"] button');
  stale.click();
  await tick();
  assert.match(get('rf-empty-title').textContent, /out of date/);
  assert.match(get('rf-empty').textContent, /garage last measured power/);
  assert.match(get('signal-detail').textContent, /sdr measured/);
  get('tab-overview').click();
  await tick();
  stale.focus();
  rows = [live.power_sources[0]];
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-spectrum'));
  assert.ok(list.hidden);
  assert.equal(list.childElementCount, 0);
  rows = live.power_sources;
  await timers.advance(1);
  assert.equal(list.childElementCount, 2);
  setViewer(adminViewer, false);
  assert.equal(list.childElementCount, 0);
  assert.ok(list.hidden);
});

test('live baseline progress follows the selected receiver and clears with the reading', async t => {
  const timers = controlTimers(t);
  const reading = { ...frame, baseline_db:null, baseline_target:10 };
  const receiver = { ...live.power_sources[0], state:'learning', baseline_frames:2 };
  let power = reading;
  const {root, requests, setViewer} = mount(t, () => ({ ...live, alarm:null, power,
    power_sources:[receiver] }), {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  const progress = () => get('rf-body').querySelector('progress');
  await tick();
  const bar = progress();
  const before = requests.length;
  assert.ok(bar);
  assert.equal(bar.getAttribute('aria-valuetext'), '2 of 10 reports');
  assert.match(bar.getAttribute('aria-label'), /sdr/);
  assert.equal(bar.closest('[aria-live], [role="status"]'),null);
  get('peak-jump').focus();
  receiver.baseline_frames++;
  await timers.advance(1);
  assert.equal(progress(),bar);
  assert.equal(bar.value,3);
  assert.equal(bar.max,10);
  assert.equal(root.activeElement,get('peak-jump'));
  assert.equal(requests.length,before+1);
  reading.id = receiver.id = 'workshop';
  receiver.baseline_frames = 1;
  reading.baseline_target = 6;
  await timers.advance(1);
  assert.match(progress().getAttribute('aria-label'), /workshop/);
  assert.equal(progress().getAttribute('aria-valuetext'), '1 of 6 reports');
  assert.equal(progress().max,6);
  assert.equal(progress().value,1);
  for (const count of [undefined, '1', 0, 6, 2.5]) {
    receiver.baseline_frames = count;
    await timers.advance(1);
    assert.equal(progress(),null);
    assert.equal(get('baseline-status').textContent,'Learning baseline');
  }
  receiver.baseline_frames = 2;
  await timers.advance(1);
  assert.ok(progress());
  power = null;
  await timers.advance(1);
  assert.equal(progress(),null);
  power = reading;
  await timers.advance(1);
  assert.ok(progress());
  setViewer({id:'limited',is_admin:false});
  assert.equal(progress(),null);
  assert.doesNotMatch(get('rf-body').textContent,/workshop/);
});

test('learning explains the selected baseline without announcing every new frame', async t => {
  const timers = controlTimers(t);
  const source = { ...live.power_sources[0], state: 'learning', baseline_frames: 2 };
  const power = { ...frame, baseline_db: null, baseline_reason: 'reference', baseline_target: 10 };
  const { root } = mount(t, () => ({ ...live, alarm: null, power, power_sources: [source] }), {}, false, 'spectrum');
  await tick();
  const note = root.getElementById('baseline-note');
  const progress = root.getElementById('baseline-status');
  assert.equal(note.getAttribute('role'), 'status');
  assert.equal(note.getAttribute('aria-atomic'), 'true');
  assert.match(note.textContent, /power reference changed.*sdr.*10 comparable reports/);
  const text = note.firstChild;
  source.baseline_frames++;
  await timers.advance(1);
  assert.equal(progress.textContent, '3 of 10 reports');
  assert.equal(note.firstChild, text);
  for (const [reason, message] of [
    ['grid', /frequencies changed/], ['unit', /unit changed/], ['capture', /capture details changed/],
    ['session', /new capture session/], ['expired', /reading expired/], ['continuity', /interrupted/],
  ]) {
    power.baseline_reason = reason;
    await timers.advance(1);
    assert.match(note.textContent, message);
  }
  delete power.baseline_target;
  power.baseline_reason = 'private unknown';
  await timers.advance(1);
  assert.match(note.textContent, /^Rise detection for sdr starts after 8 comparable reports/);
  delete power.baseline_reason;
  await timers.advance(1);
  assert.equal(progress.textContent, '3 of 8 reports');
  assert.equal(root.querySelector('#rf-body progress').max, 8);
  source.state = 'observing';
  await timers.advance(1);
  assert.equal(note.textContent, '');
  assert.equal(progress.textContent, 'Monitoring');
  assert.equal(root.querySelector('#rf-body progress'), null);
});

test('pinned live receiver stays independent of a rise elsewhere across loss, return and explicit recovery', async t => {
  const timers = controlTimers(t);
  const current = { ...live.power_sources[1], state: 'observing' };
  let garage = current, mismatch = false;
  const { root, requests } = mount(t, request => {
    const rows = garage ? [garage, live.power_sources[0]] : [live.power_sources[0]];
    const selected = request.source === 'garage';
    const power = selected && !mismatch ? garage ? { ...frame, id: 'garage', peak_db: -55 } : null : frame;
    return { ...live, power, power_sources: rows };
  }, {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const select = get('receiver');
  select.value = 'garage';
  select.dispatchEvent(new dom.window.Event('change'));
  assert.equal(get('trace').childElementCount, 0);
  assert.equal(get('waterfall').childElementCount, 0);
  assert.equal(get('heat-report').options.length, 0);
  assert.equal(get('heat-reading').textContent, '');
  assert.equal(get('peak').textContent, '');
  assert.equal(get('bin').getAttribute('aria-valuetext'), null);
  await tick();
  assert.match(get('capture-summary').textContent, /garage/);
  assert.match(get('signal-detail').textContent, /sdr measured a sustained increase/);
  assert.equal(get('peak').textContent, '-55 dBFS');
  get('bin').focus();
  garage = live.power_sources[1];
  await timers.advance(1);
  assert.ok(get('rf-body').hidden);
  assert.equal(root.activeElement, get('tab-spectrum'));
  assert.match(get('rf-empty-title').textContent, /out of date/);
  assert.match(get('rf-empty').textContent, /garage last measured power on .*2027/);
  assert.equal(get('receiver-other').textContent, 'View sdr');
  assert.ok(get('example-toggle').hidden);
  assert.equal(get('receiver-auto').hidden, false);
  get('receiver-auto').focus();
  const count = requests.length;
  garage = null;
  await timers.advance(2);
  assert.equal(requests.length, count + 2);
  assert.equal(requests.at(-1).source, 'garage');
  assert.equal(select.value, 'garage');
  assert.match(get('rf-empty').textContent, /garage is no longer listed/);
  assert.equal(root.activeElement, get('receiver-auto'));
  garage = current;
  mismatch = true;
  await timers.advance(1);
  assert.ok(get('rf-body').hidden);
  assert.equal(get('capture-summary').textContent, '');
  mismatch = false;
  await timers.advance(1);
  assert.match(get('capture-summary').textContent, /garage/);
  garage = null;
  await timers.advance(1);
  get('receiver-auto').click();
  assert.equal(root.activeElement, select);
  await tick();
  assert.equal(requests.at(-1).source, undefined);
  assert.equal(select.value, '');
  assert.match(get('capture-summary').textContent, /sdr/);
  assert.equal(get('rf-body').hidden, false);
});

test('legacy combined replies keep the live and survey cursors isolated across redraws', async t => {
  const timers = controlTimers(t);
  const sweep = { id: 'csv', backend: 'rtl_power', unit: 'dB relative', first_at: empty.at, measured_at: empty.at,
    low_hz: 90e6, high_hz: 92e6, covered_hz: 2e6, bands_hz: [[90e6, 92e6]], segments: [[90e6, 92e6, empty.at, [-80, -55]]] };
  const { root, requests } = mount(t, request => {
    if (request.view) throw { code: 'invalid_format', message: "extra keys not allowed @ data['view']" };
    return { ...live, sweep, sweep_sources: [{ id: 'csv', state: 'fresh' }] };
  }, {}, false, 'surveys');
  await tick();
  await timers.advance(2);
  assert.ok(root.querySelector('#sweep-chart .cursor'));
  assert.equal(root.querySelector('#trace').childElementCount, 0);
  root.querySelector('#tab-spectrum').click();
  await tick();
  await timers.advance(2);
  assert.ok(root.querySelector('#trace .cursor'));
  assert.equal(root.querySelector('#sweep-chart').childElementCount, 0);
  assert.equal(requests.filter(row => row.view).length, 1);
});

test('receiver select changes the snapshot scope and makes stale data explicit', async t => {
  const { dom, root, requests } = mount(t, request => request.source === 'garage' ? { ...live, power: null } : live, {}, false, 'spectrum');
  await tick();
  const select = root.querySelector('#receiver');
  select.value = 'garage';
  select.dispatchEvent(new dom.window.Event('change'));
  await tick();
  assert.equal(requests.at(-1).source, 'garage');
  assert.match(root.querySelector('#rf-empty-title').textContent, /out of date/);
  assert.match(root.querySelector('#rf-empty').textContent, /garage last measured power/);
  assert.equal(root.querySelector('#rf-body').hidden, true);
});

test('radio help follows valid readings, retains focus through expiry and clears on removal', async t => {
  const timers = controlTimers(t);
  const base = {id:'relay', medium:'unknown-label', state:'fresh', measured_at:empty.at, metrics:{lqi:0, busy_pct:0}};
  let rows = [base, {...base, id:'other', metrics:{noise_dbm:-95, rssi_dbm:-67, snr_db:-3, loss_pct:5}}];
  const {root, requests} = mount(t, () => ({...empty, radio_sources:rows}));
  await tick();
  const get = id => root.getElementById(id);
  get('go-sources').click();
  const help = get('radio-help');
  const summary = help.querySelector('summary');
  const visible = () => [...help.querySelectorAll('[data-metric]:not([hidden])')].map(note => note.dataset.metric);
  assert.equal(help.open, false);
  summary.focus();
  summary.click();
  assert.equal(help.open, true);
  assert.deepEqual(visible(), ['rssi_dbm', 'snr_db', 'noise_dbm', 'lqi']);
  assert.ok(get('radio-window').hidden && get('radio-expiry').hidden);
  assert.equal(requests.length, 1);
  rows = [{...base, window_s:1, metrics:{busy_pct:0, retry_pct:100, loss_pct:0, lqi:256}},
    {...rows[1], state:'stale'}];
  await timers.advance(1);
  assert.deepEqual(visible(), ['busy_pct', 'retry_pct', 'loss_pct']);
  assert.ok(!get('radio-window').hidden && !get('radio-expiry').hidden);
  assert.equal(root.activeElement, summary);
  assert.ok(help.open);
  rows = [rows[1]];
  await timers.advance(1);
  assert.deepEqual(visible(), []);
  assert.ok(get('radio-window').hidden && !get('radio-expiry').hidden);
  rows = [];
  await timers.advance(1);
  assert.equal(help.open, false);
  assert.equal(root.activeElement, get('coverage-title'));
});

test('radio-only overview leads to fresh external evidence and preserves precision, scope and units', async t => {
  const report = { id: 'relay-a', medium: 'chirp', state: 'fresh', measured_at: empty.at - 4,
    center_hz: 868100001, bandwidth_hz: 125000, window_s: 2.25,
    metrics: { rssi_dbm: -103, snr_db: -4.25, loss_pct: 0.02, retry_pct: 0, busy_pct: 99.99 } };
  let rows = [{ ...report, id: 'expired', state: 'stale' }, report];
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, radio_sources: rows }));
  await tick();
  const get = id => root.getElementById(id);
  const preview = get('radio-preview');
  assert.match(get('signal-status').textContent, /External radio readings/);
  assert.equal(get('trend-empty').hidden, true);
  assert.equal(get('trend-title').textContent, 'Radio details');
  assert.match(preview.textContent, /relay-a.*chirp.*868[.,]100001 MHz.*125 kHz.*2[.,]25 s window/);
  assert.match(preview.textContent, /RSSI -103 dBm.*SNR -4[.,]25 dB.*Busy 99[.,]99%.*Retries 0%.*Loss 0[.,]02%/);
  assert.doesNotMatch(preview.textContent, /expired/);
  assert.equal(get('measure-power').textContent, 'No report');
  assert.equal(get('measure-busy').textContent, 'No report');
  assert.equal(get('go-sources').textContent, 'View radio details');
  get('go-sources').click();
  assert.equal(root.activeElement.id, 'radio-table');
  assert.equal(root.querySelector('[data-current-radio]'), get('radio-rows').children[1]);
  assert.equal(requests.length, 1);
  assert.match(get('radio-rows').textContent, /125 kHz.*Loss 0[.,]02%/);
  assert.doesNotMatch(get('radio-rows').firstElementChild.textContent, /MHz|kHz|dBm|window/);
  get('tab-overview').click();
  rows = [{ ...report, state: 'stale' }];
  get('refresh').click();
  await tick();
  assert.equal(preview.hidden, true);
  assert.equal(preview.childElementCount, 0);
  assert.equal(get('trend-empty').hidden, false);
  assert.match(get('overview-radio').textContent, /Stale/);
  assert.doesNotMatch(root.textContent, /-103 dBm|125 kHz/);
  rows = [report];
  get('refresh').click();
  await tick();
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.equal(get('radio-rows').childElementCount, 0);
  assert.equal(preview.childElementCount, 0);
  assert.doesNotMatch(root.textContent, /relay-a|-103 dBm/);
});

test('external telemetry retains its source link alongside activity and bounds optional fields', async t => {
  const report = { id: 'test', medium: 'generic', state: 'fresh', measured_at: empty.at + 2,
    center_hz: null, bandwidth_hz: 1, window_s: null, metrics: { lqi: 0, loss_pct: 2, noise_dbm: -98, rssi_dbm: 78 } };
  let snapshot = { ...live, radio_sources: [report] };
  const { root } = mount(t, () => snapshot);
  await tick();
  const get = id => root.getElementById(id);
  assert.match(get('signal-status').textContent, /Sustained power rise/);
  assert.equal(get('radio-preview').hidden, true);
  get('overview-radio').querySelector('button').click();
  assert.equal(root.activeElement.id, 'radio-table');
  assert.match(get('radio-rows').textContent, /Noise -98 dBm.*LQI 0.*ahead/);
  assert.doesNotMatch(get('radio-rows').textContent, /Loss|78 dBm|1 Hz|0 s ago/);
  get('tab-overview').click();
  snapshot = { ...empty, radio_sources: Array.from({length: 8}, (_, i) => ({ ...report, id: 'relay-' + i })) };
  get('refresh').click();
  await tick();
  assert.equal(get('radio-preview').querySelectorAll('li:not([hidden])').length, 3);
  assert.equal(get('radio-toggle').textContent, 'Show all 8 reports');
  assert.match(get('trend-note').textContent, /3 of 8/);
  assert.match(get('overview-radio').textContent, /8/);
  assert.equal(get('radio-rows').childElementCount, 8);
  snapshot = { ...empty, radio_sources: [{ ...report, metrics: null }, { ...report, metrics: { loss_pct: 1 } }] };
  get('refresh').click();
  await tick();
  assert.equal(get('radio-preview').childElementCount, 0);
  assert.equal(get('radio-telemetry').hidden, true);
});

test('radio shortcuts follow the selected source through reordering, expiry and replacement', async t => {
  const timers = controlTimers(t);
  const report = i => ({id:'relay-' + i, medium:'generic', state:'fresh', measured_at:empty.at, metrics:{lqi:i}});
  let rows = Array.from({length:8}, (_, i) => report(i));
  const {root, requests, setViewer} = mount(t, () => ({...empty, radio_sources:rows}));
  await tick();
  const get = id => root.getElementById(id);
  const toggle = get('radio-toggle');
  const buttons = () => [...get('radio-preview').querySelectorAll('li:not([hidden]) button')];
  const update = async next => { rows = next; await timers.advance(1); };
  toggle.click();
  assert.equal(toggle.getAttribute('aria-expanded'), 'true');
  assert.equal(buttons().length, 8);
  assert.doesNotMatch(get('trend-note').textContent, /3 of 8/);
  const last = buttons()[7];
  assert.equal(last.getAttribute('aria-label'), 'View readings for relay-7 · generic');
  last.focus();
  assert.equal(requests.length, 1);
  await update(rows.slice().reverse());
  assert.equal(root.activeElement, last);
  assert.equal(buttons()[0], last);
  last.click();
  assert.equal(requests.length, 2);
  const row = get('radio-rows').firstElementChild;
  assert.equal(root.activeElement, row);
  assert.match(row.textContent, /relay-7.*LQI 7/);
  await update([report(1), {...report(7), metrics:{lqi:95}}]);
  assert.equal(root.activeElement, row);
  assert.match(row.textContent, /LQI 95/);
  await update([report(1), {...report(7), state:'stale'}]);
  assert.equal(root.activeElement, row);
  assert.match(row.textContent, /Stale/);
  assert.doesNotMatch(row.textContent, /LQI/);
  await update([report(1), {...report(7), medium:'different'}]);
  assert.equal(root.activeElement, get('radio-table'));
  assert.ok(toggle.hidden);
  get('tab-overview').click();
  last.click();
  assert.equal(get('page-overview').hidden, false);
  buttons()[1].focus();
  await update([report(1), report(7), {...report(7), medium:'different'}]);
  assert.equal(buttons().length, 1);
  assert.equal(root.activeElement, get('go-sources'));
  buttons()[0].click();
  await update([]);
  assert.equal(root.activeElement, get('coverage-title'));
  await update([report(3)]);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(root.querySelector('#radio-rows [data-key], #radio-preview [data-key]'), null);
  assert.ok(toggle.hidden);
});

test('collapsed radio shortcuts never transfer focus to a different source at the preview boundary', async t => {
  const timers = controlTimers(t);
  const report = id => ({id, medium:'link', state:'fresh', measured_at:empty.at, metrics:{lqi:5}});
  let rows = ['a','b','c','d'].map(report);
  const {root} = mount(t, () => ({...empty, radio_sources:rows}));
  await tick();
  const toggle = root.querySelector('#radio-toggle');
  const third = root.querySelector('#radio-preview li:nth-child(3) button');
  third.focus();
  rows.unshift(report('z'));
  await timers.advance(1);
  assert.equal(root.activeElement, toggle);
  third.click();
  assert.equal(root.querySelector('#page-overview').hidden, false);
  toggle.click();
  assert.equal(third.closest('[hidden]'), null);
  toggle.click();
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  assert.ok(third.closest('[hidden]'));
  rows = rows.slice(0, 3);
  await timers.advance(1);
  assert.ok(toggle.hidden);
  assert.equal(root.activeElement.id, 'go-sources');
});

test('radio return follows the Overview control across refreshes and respects manual navigation', async t => {
  const timers = controlTimers(t);
  const radio = id => ({id,medium:'test',state:'fresh',measured_at:empty.at,metrics:{lqi:5}});
  let rows = ['north','east','south','west'].map(radio);
  const {root, requests, setViewer} = mount(t, () => ({...empty, radio_sources:rows}));
  await tick();
  const get = id => root.getElementById(id);
  const back = get('radio-back');
  assert.ok(back.hidden);
  for (const control of [get('go-sources'), get('overview-radio').querySelector('button')]) {
    control.click();
    assert.equal(back.textContent, 'Back to overview');
    assert.ok(!back.hidden);
    back.click();
    assert.equal(root.activeElement, control);
    assert.ok(back.hidden);
  }
  get('radio-toggle').click();
  const west = get('radio-preview').lastElementChild.querySelector('button');
  west.click();
  assert.equal(requests.length, 1);
  rows.reverse();
  await timers.advance(1);
  const marked = () => [...get('radio-rows').querySelectorAll('[aria-current="true"]')];
  assert.deepEqual(marked(), [get('radio-rows').firstElementChild]);
  get('radio-help').querySelector('summary').focus();
  assert.match(marked()[0].textContent, /west/);
  const escape = new dom.window.KeyboardEvent('keydown', {key:'Escape', bubbles:true, cancelable:true});
  root.activeElement.dispatchEvent(escape);
  assert.equal(marked().length, 0);
  assert.ok(escape.defaultPrevented);
  assert.equal(root.activeElement, west);
  assert.equal(get('radio-toggle').getAttribute('aria-expanded'), 'true');
  west.click();
  rows.shift();
  await timers.advance(1);
  assert.equal(marked().length, 0);
  back.click();
  assert.equal(root.activeElement, get('go-sources'));
  get('go-sources').click();
  get('tab-overview').click();
  get('tab-sources').click();
  assert.ok(back.hidden);
  back.click();
  assert.equal(get('page-sources').hidden, false);
  get('tab-overview').click();
  get('go-sources').click();
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(back.hidden);
});

test('return to radio search restores a visible match or falls back to the original search', async t => {
  const timers = controlTimers(t);
  const radios = ['garden','garden-east'].map(id => ({
    id, medium:'test', state:'fresh', measured_at:empty.at, metrics:{rssi_dbm:-92}
  }));
  let paths = radios.map(({id,medium,measured_at}) => ({
    kind:'radio_metrics', scope:'relay', source:id, medium, state:'reported', basis:'sample', at:measured_at
  }));
  const {root, requests} = mount(t, () => ({...empty, receiver_paths:pathView(...paths), radio_sources:radios}));
  await tick();
  const get = id => root.getElementById(id);
  const back = get('radio-back');
  const search = get('path-filter');
  const first = () => get('coverage-rows').querySelector('button');
  get('tab-sources').click();
  get('source-nav-toggle').click();
  get('source-sections').querySelector('[aria-controls="radio-title"]').click();
  const sectionBack = get('radio-title').nextElementSibling;
  assert.ok(!sectionBack.hidden);
  first().click();
  assert.ok(sectionBack.hidden);
  assert.equal(back.textContent, 'Back to receiver reports');
  back.click();
  assert.equal(root.activeElement, first());
  search.value = 'garden -92';
  search.dispatchEvent(new dom.window.Event('input'));
  first().click();
  assert.equal(back.textContent, 'Back to results');
  paths.reverse();
  await timers.advance(1);
  back.click();
  assert.equal(root.activeElement.textContent, 'garden');
  assert.equal(get('radio-rows').querySelector('[aria-current]'), null);
  assert.equal(root.activeElement.closest('tr'), get('coverage-rows').lastElementChild);
  root.activeElement.click();
  radios[0].metrics.rssi_dbm = -75;
  await timers.advance(1);
  back.focus();
  back.dispatchEvent(new dom.window.KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
  assert.equal(root.activeElement, search);
  assert.equal(search.value, 'garden -92');
  assert.equal(get('path-count').textContent, '1 of 2 reports');
  assert.equal(requests.length, 3);
  first().click();
  get('path-clear').click();
  assert.ok(back.hidden);
  first().click();
  paths = [];
  await timers.advance(1);
  back.click();
  assert.equal(root.activeElement, get('paths-empty'));
});

test('radio percentages preserve near-zero and near-full rates and reject missing windows', async t => {
  const report = { id: 'relay', medium: 'test', state: 'fresh', measured_at: empty.at,
    center_hz: 433920000, bandwidth_hz: 1, window_s: 0.001,
    metrics: { retry_pct: 1e-8, busy_pct: 99.99999999, loss_pct: 100 } };
  let rows = [report];
  const { root } = mount(t, () => ({ ...empty, radio_sources: rows }));
  await tick();
  const preview = root.querySelector('#radio-preview');
  assert.match(preview.textContent, /1 Hz wide.*1 ms window/);
  assert.match(preview.textContent, /Busy 99[.,]99999999%.*Retries 1e-8%.*Loss 100%/);
  const control = root.querySelector('#overview-radio button');
  control.focus();
  rows = [{ ...report, window_s: 0 }];
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(preview.hidden, true);
  assert.equal(root.activeElement.id, 'go-sources');
  assert.equal(root.querySelector('#overview-radio-row').hidden, true);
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
  assert.match(root.querySelector('#signal-detail').textContent, /individual radio links.*time/);

  rows = [{ ...report, state: 'stale', metrics: {} }];
  root.querySelector('#refresh').click();
  await tick();
  assert.match(root.querySelector('#radio-rows').textContent, /Stale/i);
  assert.doesNotMatch(root.querySelector('#radio-rows').textContent, /-70 dBm|8 s window/);
});

test('shows peak hold and known coverage gaps independently of the sustained alert', async t => {
  const streaming = { ...frame, peak_hold_db: [-62, -24, -50, -73], capture_mode: 'continuous', capture_seconds: 1, missing_windows: 2,
    waterfall: [frame.waterfall[0], { ...frame.waterfall[1], missing_before: 2 }] };
  const { root } = mount(t, () => ({ ...live, alarm: false, power: streaming }), {}, false, 'spectrum');
  await tick();
  assert.ok(root.querySelector('#trace path.peak-hold'));
  assert.ok(root.querySelector('#waterfall .capture-gap'));
  assert.match(root.querySelector('#capture-summary').textContent, /2 missing windows/);
  assert.match(root.querySelector('#signal-status').textContent, /No sustained rise in power/);
  assert.match(root.querySelector('#bin').getAttribute('aria-valuetext'), /peak -24 dBFS/);
  root.querySelector('#peak-toggle').click();
  assert.equal(root.querySelector('#trace path.peak-hold'), null);
  assert.doesNotMatch(root.querySelector('#bin').getAttribute('aria-valuetext'), /peak/);
});

test('gap inspection cycles across unmeasured ranges without shifting the survey reading', async t => {
  const timers = controlTimers(t);
  const bands = [[90e6, 91e6], [92e6, 94e6], [97e6, 100e6]];
  const sweep = { id: 'rx', backend: 'sigmf', unit: 'dBFS', low_hz: 90e6, high_hz: 100e6,
    covered_hz: 6e6, bands_hz: bands, segments: bands.map(([a, b]) => [a, b, empty.at, [-65]]) };
  const { root, requests } = mount(t, () => ({ ...empty, sweep }), {}, false, 'surveys');
  await tick();
  const get = id => root.getElementById('sweep-' + id);
  const next = get('gap-next');
  const marker = () => get('chart').querySelector('.gap-marker');
  const reading = get('reading').textContent;
  next.focus();
  next.click();
  const width = Number(marker().getAttribute('width'));
  assert.ok(width > 0);
  assert.match(get('gap-key').textContent, /91 MHz and 92 MHz/);
  assert.equal(next.textContent, 'Next gap');
  next.click();
  assert.match(get('gap-key').textContent, /94 MHz and 97 MHz/);
  assert.ok(Math.abs(Number(marker().getAttribute('width')) - 3 * width) < .001);
  assert.equal(next.textContent, 'Clear');
  assert.equal(get('reading').textContent, reading);
  assert.equal(requests.length, 1);
  await timers.advance(1);
  assert.equal(root.activeElement, next);
  assert.match(get('gap-key').textContent, /94 MHz and 97 MHz/);
  next.click();
  assert.equal(marker(), null);
  assert.equal(next.textContent, 'Show gap');
  next.click();
  sweep.bands_hz = [[90e6, 100e6]];
  sweep.segments = [[90e6, 100e6, empty.at, [-72]]];
  sweep.covered_hz = 10e6;
  await timers.advance(1);
  assert.equal(root.activeElement, get('bin'));
  assert.equal(marker(), null);
  assert.equal(next.onclick, null);
  assert.ok(get('gaps').hidden);
});

test('survey picks use measured widths, preserve the cursor in gaps and clear on source loss', async t => {
  const timers = controlTimers(t);
  let sweep = { id: 'rx', backend: 'sigmf', unit: 'dBFS', low_hz: 90e6, high_hz: 100e6,
    covered_hz: 7e6, bands_hz: [[90e6, 95e6], [98e6, 100e6]],
    segments: [[90e6, 94e6, empty.at, [-46]], [94e6, 95e6, empty.at, [-62, -64]],
      [98e6, 100e6, empty.at, [-73, -55]]] };
  const { root, requests } = mount(t, () => ({ ...empty, sweep }), {}, false, 'surveys');
  await tick();
  const get = id => root.getElementById('sweep-' + id);
  const chart = get('chart'), slider = get('bin'), hint = get('gap-key');
  const checkScrolls = trackChartFocus(slider);
  chart.getScreenCTM = () => ({ inverse: () => ({}) });
  chart.createSVGPoint = () => ({ matrixTransform() { return this; } });
  const click = x => chart.dispatchEvent(new dom.window.MouseEvent('click', { clientX: x, clientY: 48 }));
  click(747);
  assert.equal(slider.value, '4');
  click(320); // About 93.93 MHz, closer to the next center but still inside the wide bin.
  assert.match(slider.getAttribute('aria-valuetext'), /92 MHz.*-46 dBFS.*4 MHz wide/);
  assert.equal(root.activeElement, slider);
  click(326);
  assert.match(get('reading').textContent, /94.25 MHz.*-62 dBFS/);
  const before = get('reading').textContent;
  click(501);
  assert.match(hint.textContent, /95 MHz and 98 MHz.*hasn’t moved/);
  checkScrolls('nearest', 'nearest', 'nearest'); // a gap does not move focus
  assert.equal(get('reading').textContent, before);
  assert.equal(requests.length, 1);
  await timers.advance(1);
  assert.match(hint.textContent, /95 MHz and 98 MHz/);
  slider.value = '2';
  slider.dispatchEvent(new dom.window.Event('input'));
  assert.match(hint.textContent, /Stripes/);
  click(501);
  get('band').value = '0';
  get('band').dispatchEvent(new dom.window.Event('change'));
  assert.ok(get('gaps').hidden);
  assert.equal(hint.textContent, '');
  click(747);
  assert.match(get('reading').textContent, /94.75 MHz.*-64 dBFS/);
  sweep = null;
  await timers.advance(1);
  assert.equal(chart.onclick, null);
  assert.ok(get('guide').hidden);
  assert.equal(get('guide').textContent, '');
  assert.equal(chart.childElementCount, 0);
  assert.equal(get('reading').textContent, '');
});

test('receiver labels follow native selection immediately during slow requests and clear on access loss', async t => {
  const { root, calls, requests, setViewer } = stalledPanel(t, 'spectrum');
  const get = id => root.getElementById(id);
  const id = 'East'.repeat(8);
  const snapshot = { ...live, power_sources: [...live.power_sources, { id, state: 'stale' }] };
  calls[0].resolve(snapshot);
  await tick();
  const select = get('receiver'), label = select.nextElementSibling;
  assert.equal(label.getAttribute('aria-hidden'), 'true');
  assert.equal(label.textContent, 'Automatic (power rises first)');
  select.value = id;
  select.dispatchEvent(new dom.window.Event('change'));
  assert.equal(label.textContent, id + ' · Stale');
  assert.equal(requests.at(-1).source, id);
  calls[1].resolve({ ...snapshot, power: null });
  await tick();
  get('receiver-other').click();
  assert.equal(label.textContent, select.selectedOptions[0].textContent);
  assert.match(label.textContent, /^sdr · /);
  assert.equal(root.activeElement, select);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(get('receiver-control').hidden, true);
  assert.doesNotMatch(label.textContent, /East|sdr/);
});

test('draws only measured sweep intervals and can zoom to a band', async t => {
  const overview = { id: 'wideband', state: 'fresh', backend: 'rtl_power', unit: 'dB relative', first_at: empty.at - 3, measured_at: empty.at, low_hz: 90e6, high_hz: 112e6, span_hz: 22e6, covered_hz: 4e6, band_count: 2, bin_count: 4 };
  const survey = { ...overview, peak_db: -60, peak_hz: 111.5e6, bands_hz: [[90e6, 92e6], [110e6, 112e6]], segments: [[90e6, 92e6, empty.at - 3, [-82, -76]], [110e6, 112e6, empty.at, [-70, -60]]] };
  const { dom, root } = mount(t, () => ({ ...empty, feed_enabled: true, sweep_sources: [overview], sweep: survey }), {}, false, 'surveys');
  await tick();
  assert.equal(root.querySelector('#sweep-body').hidden, false);
  assert.match(root.querySelector('#sweep-width').textContent, /4 MHz/);
  assert.equal(root.querySelector('#sweep-reading strong')?.textContent, '111.5 MHz');
  assert.equal(root.getElementById('sweep-reading').textContent, root.getElementById('sweep-bin').getAttribute('aria-valuetext'));
  const trace = () => root.querySelector('#sweep-chart .sweep-trace').getAttribute('d');
  assert.equal((trace().match(/M/g) ?? []).length, 2);
  const select = root.querySelector('#sweep-band');
  assert.equal(select.nextElementSibling.textContent, 'All measured ranges');
  select.value = '1';
  select.dispatchEvent(new dom.window.Event('change'));
  assert.equal(select.nextElementSibling.textContent, select.selectedOptions[0].textContent);
  assert.match(select.nextElementSibling.textContent, /110 MHz.*112 MHz/);
  assert.equal((trace().match(/M/g) ?? []).length, 1);
  assert.equal(root.querySelector('#signal-status').textContent, '1 receiver has a recent survey');
  assert.match(root.querySelector('#page-surveys').textContent, /Recorded surveys don’t trigger live alerts/);
});

test('live power explains the reported scale and preserves narrow bin spacing', async t => {
  const { poll } = controlTimers(t);
  let power;
  const { root } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  for (const [step_hz, spacing, unit, reference] of [
    [1, '1 Hz', 'dBFS', 'digital full scale'],
    [12.5, '12.5 Hz', 'dB relative', 'source-specific scale'],
    [1001, '1.001 kHz', 'dBm', '0 dBm = 1 mW'],
    [2000000, '2 MHz', 'dBFS', 'digital full scale'],
  ]) {
    power = { ...frame, unit, step_hz, peak_hz: frame.start_hz + step_hz };
    await tick();
    poll();
    await tick();
    assert.equal(root.getElementById('bin-size').textContent.replace(',', '.'), spacing);
    assert.ok(root.getElementById('rf-unit').textContent.includes(reference));
    assert.match(root.getElementById('rf-unit').textContent, /\. Frequency in MHz\.$/);
    assert.equal(root.getElementById('bin').getAttribute('aria-describedby'), 'rf-unit');
  }
});

test('inactive charts clear once and stay untouched during summary polls', async t => {
  const timers = controlTimers(t);
  const survey = { id: 'rx', backend: 'sigmf', unit: 'dBFS', low_hz: 90e6, high_hz: 92e6,
    covered_hz: 2e6, bands_hz: [[90e6, 92e6]], segments: [[90e6, 92e6, empty.at, [-70, -51]]] };
  const { root, requests } = mount(t, () => ({ ...live, sweep: survey }), {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  await tick();
  assert.ok(get('trace').childElementCount);
  get('tab-surveys').click();
  await tick();
  assert.ok(get('sweep-chart').childElementCount);
  get('tab-overview').click();
  await tick();
  assert.equal(get('trace').childElementCount + get('sweep-chart').childElementCount, 0);
  assert.equal(get('sweep-peak').onclick, null);
  const bodies = [get('rf-body'), get('sweep-body')];
  const changes = [];
  const observer = new dom.window.MutationObserver(records => {
    for (const { target } of records) if (!bodies.includes(target)) changes.push(target.id);
  });
  for (const body of bodies) observer.observe(body, { subtree: true, childList: true, attributes: true });
  const calls = requests.length;
  await timers.advance(2);
  observer.disconnect();
  assert.equal(requests.length, calls + 2);
  assert.deepEqual(changes, []);
  get('tab-surveys').click();
  await tick();
  assert.equal(get('sweep-peak').textContent, '-51 dBFS at 91.5 MHz');
  get('tab-spectrum').click();
  await tick();
  assert.equal(get('bin').value, '1');
  assert.match(get('cursor-value').textContent, /mean -42 dBFS/);
});

test('peak and return preserve both ends of a full 4096-bin survey without rebuilding the trace', async t => {
  const values = Array(4096).fill(-100);
  values[4095] = -21;
  const start = 6e9, end = start + 8192;
  const survey = { id: 'rx', backend: 'external', unit: 'dBm', low_hz: start, high_hz: end,
    covered_hz: end - start, bands_hz: [[start, end]], segments: [[start, end, empty.at, values]] };
  const { root, requests } = mount(t, () => ({ ...empty, sweep: survey }), {}, false, 'surveys');
  await tick();
  const get = name => root.getElementById('sweep-' + name);
  const trace = get('chart').querySelector('.sweep-trace');
  get('bin').value = '0';
  get('bin').dispatchEvent(new dom.window.Event('input'));
  get('peak').click();
  assert.equal(get('bin').value, '4095');
  assert.match(get('reading').textContent, /6,000\.008191 MHz · -21 dBm · 2 Hz wide/);
  get('back').click();
  assert.equal(get('bin').value, '0');
  assert.match(get('reading').textContent, /6,000\.000001 MHz · -100 dBm · 2 Hz wide/);
  assert.equal(get('chart').querySelector('.sweep-trace'), trace);
  assert.equal(requests.length, 1);
});

test('survey peak jumps to the exact overlapping reading and returns without fetching data', async t => {
  const timers = controlTimers(t);
  const a = [90e6, 94e6, empty.at - 5, [-70, -51, -65, -62]];
  const b = [91e6, 93e6, empty.at, [-40, -60]];
  const survey = { id: 'rx', backend: 'sigmf', unit: 'dBFS', low_hz: 90e6, high_hz: 94e6,
    covered_hz: 4e6, bands_hz: [[90e6, 94e6]], segments: [a, b] };
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, sweep: survey }), {}, false, 'surveys');
  await tick();
  const get = name => root.getElementById('sweep-' + name);
  const slider = get('bin'), peak = get('peak'), back = get('back');
  const move = i => {
    slider.value = String(i);
    slider.dispatchEvent(new dom.window.Event('input'));
  };
  assert.equal(peak.tagName, 'BUTTON');
  assert.equal(peak.textContent, '-40 dBFS at 91.5 MHz');
  assert.ok(peak.getAttribute('aria-label').startsWith(peak.textContent));
  assert.ok(back.hidden);
  peak.click();
  assert.ok(back.hidden);
  move(1);
  const before = slider.getAttribute('aria-valuetext');
  assert.match(before, /91.5 MHz · -51 dBFS.*Segment 1 of 2/);
  const trace = get('chart').querySelector('.sweep-trace');
  peak.focus();
  peak.click();
  assert.equal(root.activeElement, slider);
  assert.match(get('reading').textContent, /91.5 MHz · -40 dBFS.*Segment 2 of 2/);
  assert.equal(slider.value, '2');
  assert.equal(back.hidden, false);
  assert.equal(back.textContent, 'Back to 91.5 MHz in segment 1');
  assert.deepEqual([...back.children].map(part => part.textContent), ['Back to 91.5 MHz', 'in segment 1']);
  assert.deepEqual([...get('segment').children].map(part => part.textContent), ['Selected segment', '91 MHz – 93 MHz']);
  assert.equal(get('chart').querySelector('.sweep-trace'), trace);
  assert.equal(requests.length, 1);
  back.focus();
  await timers.advance(1);
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  assert.equal(root.activeElement, back);
  assert.match(back.textContent, /91,5 MHz/);
  peak.click();
  assert.ok(!back.hidden);
  back.focus();
  back.click();
  assert.equal(root.activeElement, slider);
  assert.equal(slider.value, '1');
  assert.match(get('reading').textContent, /91,5 MHz · -51 dBFS.*Segment 1 of 2/);
  assert.ok(back.hidden);
  assert.equal(requests.length, 2);
  peak.click();
  move(3);
  assert.ok(back.hidden);
  back.click();
  assert.equal(slider.value, '3');
  get('isolate').click();
  assert.equal(peak.textContent, '-51 dBFS at 91,5 MHz');
  peak.click();
  assert.equal(slider.value, '1');
  assert.match(get('reading').textContent, /Segment 1 of 2/);
  assert.ok(!back.hidden);
  get('isolate').click();
  assert.ok(back.hidden);
  peak.click();
  assert.ok(!back.hidden);
  back.focus();
  a[2]++;
  await timers.advance(1);
  assert.ok(back.hidden);
  assert.equal(root.activeElement, slider);
  assert.equal(back.textContent, '');
  assert.equal(get('reading').textContent, slider.getAttribute('aria-valuetext'));
});

test('survey peak follows the visible range, clears gap outlines and drops obsolete return points', async t => {
  const timers = controlTimers(t);
  const survey = { id: 'outside', state: 'fresh', backend: 'external', unit: 'dBm', low_hz: 90e6, high_hz: 112e6,
    covered_hz: 4e6, bands_hz: [[90e6, 92e6], [110e6, 112e6]],
    segments: [[90e6, 92e6, empty.at - 2, [-80, -70]], [110e6, 112e6, empty.at, [-52, -52]]] };
  const { root, requests } = mount(t, () => ({ ...empty, sweep_sources: [survey], sweep: survey }), {}, false, 'surveys');
  await tick();
  const get = name => root.getElementById('sweep-' + name);
  const slider = get('bin'), peak = get('peak'), back = get('back');
  const jump = () => {
    slider.value = '0';
    slider.dispatchEvent(new dom.window.Event('input'));
    peak.click();
  };
  get('gap-next').click();
  assert.ok(get('chart').querySelector('.gap-marker'));
  peak.click();
  assert.equal(get('chart').querySelector('.gap-marker'), null);
  assert.ok(back.hidden);
  jump();
  assert.equal(slider.value, '2'); // First maximum in segment order, including ties.
  assert.equal(back.textContent, 'Back to 90.5 MHz');
  get('band').value = '0';
  get('band').dispatchEvent(new dom.window.Event('change'));
  assert.ok(back.hidden);
  assert.equal(peak.textContent, '-70 dBm at 91.5 MHz');
  jump();
  assert.equal(slider.value, '1');
  assert.equal(requests.length, 1);
  survey.segments[0][3][0] = -60;
  await timers.advance(1);
  assert.ok(back.hidden);
  assert.equal(slider.value, '1');
  peak.click();
  assert.equal(slider.value, '0');
  assert.equal(back.textContent, 'Back to 91.5 MHz');
  survey.segments[0][3][0] = -61;
  await timers.advance(1);
  assert.ok(back.hidden);
  slider.value = '1';
  slider.dispatchEvent(new dom.window.Event('input'));
  peak.click();
  assert.ok(!back.hidden);
  survey.state = 'stale';
  back.focus();
  await timers.advance(1);
  assert.equal(root.activeElement, get('source'));
  assert.ok(back.hidden && get('body').hidden);
  assert.equal(back.textContent, '');
  assert.equal(peak.textContent, '');
  assert.equal(peak.getAttribute('aria-label'), null);
  assert.equal(peak.onclick, null);
  assert.equal(back.onclick, null);
  assert.equal(slider.getAttribute('aria-valuetext'), null);
});

test('overlapping survey segments retain the exact bin through isolation, polling and return', async t => {
  const timers = controlTimers(t);
  const a = [90e6, 94e6, empty.at - 5, [-70, -51, -65, -62]];
  const b = [91e6, 93e6, empty.at, [-40, -60]];
  const survey = { id: 'rx', backend: 'sigmf', unit: 'dBFS', low_hz: 90e6, high_hz: 94e6,
    covered_hz: 4e6, bands_hz: [[90e6, 94e6]], segments: [a, b] };
  const { root, requests } = mount(t, () => ({ ...empty, sweep: survey }), {}, false, 'surveys');
  await tick();
  const get = id => root.getElementById('sweep-' + id);
  const text = id => get(id).textContent;
  const slider = get('bin');
  const move = i => {
    slider.value = String(i);
    slider.dispatchEvent(new dom.window.Event('input'));
  };
  const button = get('isolate');
  const chart = get('chart');
  chart.getScreenCTM = () => ({ inverse: () => ({}) });
  chart.createSVGPoint = () => ({ matrixTransform() { return this; } });
  const pick = clientY => chart.dispatchEvent(new dom.window.MouseEvent('click', { clientX: 308, clientY }));
  assert.equal(get('overlap').hidden, false);
  assert.match(text('guide'), /overlap/);
  pick(71);
  assert.match(text('reading'), /91.5 MHz · -51 dBFS.*Segment 1 of 2/);
  pick(30);
  assert.match(text('reading'), /91.5 MHz · -40 dBFS.*Segment 2 of 2/);
  assert.match(text('reading'), /91.5 MHz · -40 dBFS.*Segment 2 of 2/);
  move(1);
  assert.match(text('reading'), /91.5 MHz · -51 dBFS.*Segment 1 of 2/);
  assert.match(text('segment'), /90 MHz – 94 MHz/);
  button.focus();
  button.click();
  assert.equal(root.activeElement, button);
  assert.equal(text('bins'), '4');
  assert.equal(text('peak'), '-51 dBFS at 91.5 MHz');
  assert.match(text('time'), /5 s ago/);
  assert.equal(text('coverage'), 'Segment 1 of 2');
  assert.doesNotMatch(text('guide'), /overlap/);
  pick(30);
  assert.match(text('reading'), /91.5 MHz · -51 dBFS.*Segment 1 of 2/);
  button.focus();
  move(2);
  button.click();
  assert.equal(slider.value, '3');
  assert.match(text('reading'), /92.5 MHz · -65 dBFS.*Segment 1 of 2/);
  move(4);
  button.click();
  assert.equal(requests.length, 1);
  assert.equal(text('width'), '2 MHz');
  assert.equal(text('range'), '91 MHz – 93 MHz');
  assert.equal(text('bins'), '2');
  assert.equal(slider.value, '1');
  b[3][1] = -38;
  await timers.advance(1);
  assert.equal(text('peak'), '-38 dBFS at 92.5 MHz');
  assert.equal(slider.value, '1');
  assert.equal(text('isolate'), 'Show all segments');
  b[3] = [-55];
  await timers.advance(1);
  assert.equal(text('bins'), '5');
  assert.equal(text('isolate'), 'Isolate segment');
  assert.match(text('reading'), /91.5 MHz · -51 dBFS/);
  a[1] = 92e6;
  b[0] = 92e6;
  b[1] = 94e6;
  await timers.advance(1);
  assert.ok(get('overlap').hidden);
  assert.equal(text('segment'), '');
  assert.equal(button.onclick, null);
  assert.equal(root.activeElement, root.getElementById('tab-surveys'));
});

test('range selection updates the peak, time, coverage and cursor together', async t => {
  const timers = controlTimers(t);
  const overview = { id: 'relay', state: 'fresh', backend: 'rtl_power', unit: 'dB relative', first_at: empty.at - 11, measured_at: empty.at, low_hz: 90e6, high_hz: 112e6, span_hz: 22e6, covered_hz: 6e6, band_count: 2, bin_count: 8 };
  const survey = { ...overview, peak_db: -30, peak_hz: 111.5e6, bands_hz: [[90e6, 94e6], [110e6, 112e6]],
    segments: [[90e6, 94e6, empty.at - 11, [-82, -76]], [91e6, 93e6, empty.at - 8, [-70, -63, -61, -65]], [110e6, 112e6, empty.at, [-70, -30]]] };
  const { dom, root } = mount(t, () => ({ ...empty, feed_enabled: true, sweep_sources: [overview], sweep: survey }), {}, false, 'surveys');
  await tick();
  const el = key => root.querySelector('#sweep-' + key);
  const text = key => el(key).textContent;
  const slider = el('bin');
  const select = value => {
    el('band').value = value;
    el('band').dispatchEvent(new dom.window.Event('change'));
  };
  assert.equal(text('coverage'), '1 gap · 16 MHz unmeasured');
  assert.match(el('chart').getAttribute('aria-label'), /16 MHz unmeasured.*111.5 MHz/);
  assert.ok(el('chart').querySelector('.sweep-gap'));
  assert.equal(slider.max, '7');
  assert.equal(slider.value, '7');
  assert.match(text('resolution'), /500 kHz to 2 MHz/);
  el('isolate').click();
  assert.equal(text('width'), '2 MHz');
  assert.equal(text('coverage'), 'Segment 3 of 3');
  assert.equal(el('chart').querySelector('.sweep-gap'), null);
  el('isolate').click();
  assert.ok(el('chart').querySelector('.sweep-gap'));
  assert.match(text('reading'), /1 MHz wide/);
  assert.equal(slider.getAttribute('aria-describedby'), 'sweep-unit sweep-resolution');
  select('1');
  assert.equal(text('resolution'), '');
  const upperTime = text('time');
  select('');
  const allTime = text('time');
  assert.notEqual(allTime, upperTime);
  select('0');
  assert.equal(text('range'), '90 MHz – 94 MHz');
  assert.equal(text('coverage'), 'Range 1 of 2');
  assert.equal(text('width'), '4 MHz');
  assert.equal(text('span'), '4 MHz');
  assert.equal(text('bins'), '6');
  assert.equal(text('peak'), '-61 dB relative at 92.25 MHz');
  assert.notEqual(text('time'), allTime);
  assert.equal(el('chart').querySelector('.sweep-gap'), null);
  assert.ok(el('gaps').hidden);
  assert.equal(el('gap-key').textContent, '');
  assert.equal(el('gap-next').onclick, null);
  assert.equal(el('chart').querySelector('.gap-marker'), null);
  assert.equal(slider.value, '3');
  assert.equal(slider.max, '5');
  for (const [i, hz] of [91, 91.25, 91.75, 92.25, 92.75, 93].entries()) {
    slider.value = String(i);
    slider.dispatchEvent(new dom.window.Event('input'));
    assert.ok(text('reading').includes(hz + ' MHz'));
    assert.ok(text('reading').includes(i === 0 || i === 5 ? '2 MHz wide' : '500 kHz wide'));
    assert.equal(slider.getAttribute('aria-valuetext'), text('reading'));
  }
  survey.segments[0][3][1] = -49;
  await timers.advance(1);
  assert.equal(slider.value, '5');
  assert.match(text('reading'), /93 MHz · -49 dB/);
  survey.segments[0][3] = [-90, -80, -77, -50];
  await timers.advance(1);
  assert.equal(slider.max, '7');
  assert.equal(slider.value, '7');
  assert.match(text('reading'), /93.5 MHz · -50 dB/);
  select('');
  assert.equal(text('time'), allTime);
  assert.equal(text('width'), '6 MHz');
  assert.equal(slider.value, '9');
  root.querySelector('#tab-overview').click();
  await tick();
  assert.equal(text('reading'), '');
  assert.equal(text('resolution'), '');
  assert.equal(slider.oninput, null);
  assert.equal(slider.getAttribute('aria-valuetext'), null);
});

test('labels SigMF capture power as an imported survey rather than live monitoring', async t => {
  const overview = { id: 'portable', state: 'fresh', backend: 'sigmf', unit: 'dB relative', first_at: empty.at, measured_at: empty.at, low_hz: 90e6, high_hz: 91e6, span_hz: 1e6, covered_hz: 1e6, band_count: 1, bin_count: 2 };
  const capture = { ...overview, peak_db: -16, peak_hz: 90.75e6, bands_hz: [[90e6, 91e6]], segments: [[90e6, 91e6, empty.at, [-63, -16]]] };
  const paths = pathView({ kind: 'rf_survey', scope: 'relay', source: 'portable', state: 'reported', at: empty.at, basis: 'survey_end', method: 'sigmf', covered_hz: 1e6 });
  const { root } = mount(t, () => ({ ...empty, feed_enabled: true, sweep_sources: [overview], sweep: capture, receiver_paths: paths }), {}, false, 'surveys');
  await tick();
  assert.match(root.querySelector('#sweep-time').textContent, /SigMF recording/);
  assert.match(root.querySelector('#coverage-rows').textContent, /portable.*SigMF recording/);
  assert.equal(root.querySelector('#signal-status').textContent, '1 receiver has a recent survey');
  assert.match(root.querySelector('#page-surveys').textContent, /Recorded surveys don’t trigger live alerts/);
  assert.ok(root.querySelector('#sweep-chart .sweep-trace'));
});

for (const half of ['lower', 'upper']) {
  test(`explains the ath9k HT40 ${half} half scale and center gap`, async t => {
    const bins = half === 'lower' ? 63 : 62;
    const low = 2452e6 + (half === 'lower' ? -64.5 : 1.5) * 343750;
    const high = low + bins * 343750;
    const sweep = { id: 'ht40', state: 'fresh', backend: 'ath9k_ht40_' + half, unit: 'dB relative', first_at: empty.at, measured_at: empty.at, low_hz: low, high_hz: high, span_hz: high - low, covered_hz: high - low, band_count: 1, bin_count: bins, peak_db: 0, peak_hz: low + 171875, bands_hz: [[low, high]], segments: [[low, high, empty.at, [0, ...Array(bins - 1).fill(-120)]]] };
    const { root } = mount(t, () => ({ ...empty, feed_enabled: true, sweep_sources: [sweep], sweep }), {}, false, 'surveys');
    await tick();
    assert.ok(root.querySelector('#sweep-time').textContent.includes('ath9k HT40 ' + half + ' half'));
    assert.match(root.querySelector('#sweep-unit').textContent, /this half only.*Center and two adjacent bins omitted.*120 dB/);
    assert.ok(root.querySelector('#sweep-chart .sweep-trace'));
  });
}

test('labels chipset FFT imports as recordings and not live RF measurements', async t => {
  const overview = { id: 'wifi-fft', state: 'fresh', backend: 'ath10k_fft', unit: 'dB relative', first_at: empty.at, measured_at: empty.at, low_hz: 5170e6, high_hz: 5190e6, span_hz: 20e6, covered_hz: 20e6, band_count: 1, bin_count: 2 };
  const capture = { ...overview, peak_db: 0, peak_hz: 5185e6, bands_hz: [[5170e6, 5190e6]], segments: [[5170e6, 5190e6, empty.at, [-20, 0]]] };
  const paths = pathView({ kind: 'rf_survey', scope: 'relay', source: 'wifi-fft', state: 'reported', at: empty.at, basis: 'survey_end', method: 'ath10k_fft', covered_hz: 20e6 });
  let activity = {};
  const { root } = mount(t, () => ({ ...empty, ...activity, feed_enabled: true, sweep_sources: [overview], sweep: capture, receiver_paths: paths }), {}, false, 'surveys');
  await tick();
  assert.match(root.querySelector('#sweep-time').textContent, /ath10k FFT recording/);
  assert.match(root.querySelector('#coverage-rows').textContent, /wifi-fft.*ath10k FFT recording/);
  assert.match(root.querySelector('#sweep-unit').textContent, /relative to the strongest bin in this sample\. Frequency in MHz\./);
  assert.equal(root.querySelector('#signal-status').textContent, '1 receiver has a recent survey');
  assert.match(root.querySelector('#page-surveys').textContent, /Recorded surveys don’t trigger live alerts/);
  assert.ok(root.querySelector('#sweep-chart .sweep-trace'));
  activity = { wifi_sources: live.wifi_sources, ble: live.ble };
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(root.querySelector('#signal-status').textContent, '1 receiver has a recent survey');
  assert.match(root.querySelector('#signal-detail').textContent, /Following the newest survey/);
  assert.match(root.querySelector('#sweep-time').textContent, /ath10k FFT recording/);
  assert.equal(root.querySelector('#rf-body').hidden, true);
});

test('survey timestamps disambiguate midnight and offset changes in the chart and cursor', async t => {
  const timers = controlTimers(t);
  let start = Date.parse('2026-11-01T05:59:59.125Z') / 1000;
  const { root, setViewer, requests } = mount(t, () => {
    const sweep = { id: 'desk', state: 'fresh', backend: 'rtl_power', unit: 'dB relative',
      first_at: start, measured_at: start + 2, low_hz: 90e6, high_hz: 92e6, covered_hz: 2e6,
      bands_hz: [[90e6, 92e6]], segments: [[90e6, 91e6, start, [-52]], [91e6, 92e6, start + 2, [-72]]] };
    return { ...empty, at: start + 6, sweep_sources: [sweep], sweep };
  }, {}, false, 'surveys');
  const zone = time_zone => setViewer(adminViewer, true, {
    locale: { time_zone: 'server', time_format: '24', language: 'en-US' }, config: { time_zone },
  });
  const get = id => root.getElementById('sweep-' + id);
  zone('America/New_York');
  await tick();
  const bin = get('bin');
  assert.match(get('time').textContent, /01:59:59\.125 GMT-4 to .*01:00:01\.125 GMT-5/);
  assert.match(bin.getAttribute('aria-valuetext'), /01:59:59\.125 GMT-4/);
  bin.focus();
  bin.value = '1';
  bin.dispatchEvent(new dom.window.Event('input'));
  assert.match(get('reading').textContent, /01:00:01\.125 GMT-5/);
  assert.equal(bin.getAttribute('aria-valuetext'), get('reading').textContent);
  zone('UTC');
  assert.equal(requests.length, 1);
  assert.equal(root.activeElement, bin);
  assert.equal(bin.value, '1');
  assert.match(get('time').textContent, /05:59:59\.125 to 06:00:01\.125/);
  assert.doesNotMatch(get('reading').textContent, /GMT/);
  start = Date.parse('2026-12-31T23:59:59Z') / 1000;
  await timers.advance(1);
  assert.match(get('time').textContent, /2026.*23:59:59 GMT(?:\+0)? to .*2027.*00:00:01 GMT/);
  assert.match(get('reading').textContent, /2027.*00:00:01 GMT/);
  assert.equal(get('time').lastElementChild.textContent, 'Newest sample 4 s ago');
  start -= 4;
  await timers.advance(1);
  assert.match(get('reading').textContent, /2026.*23:59:57 GMT/);
});

test('survey shortcuts follow measurement time and ID until the user pins a receiver', async t => {
  const timers = controlTimers(t);
  const survey = { state: 'fresh', backend: 'rtl_power', unit: 'dB relative', first_at: empty.at - 5,
    measured_at: empty.at, low_hz: 90e6, high_hz: 92e6, covered_hz: 2e6,
    bands_hz: [[90e6, 92e6]], segments: [[90e6, 92e6, empty.at, [-82, -60]]] };
  const old = { ...survey, id: 'desk', state: 'stale' };
  const porch = { ...survey, id: 'porch' };
  const yard = { ...survey, id: 'yard', measured_at: empty.at - 1 };
  let rows = [old, yard, porch];
  const { root, requests, setViewer } = mount(t, request => ({
    ...empty, feed_enabled: true, sweep_sources: rows,
    sweep: request.sweep_source
      ? rows.find(row => row.id === request.sweep_source && row.state === 'fresh') ?? null : porch,
  }), {}, false, 'surveys');
  await tick();
  const get = id => root.getElementById('sweep-' + id);
  const select = get('source');
  select.value = old.id;
  select.dispatchEvent(new dom.window.Event('change'));
  await tick();
  const first = get('other');
  assert.equal(first.textContent, 'View porch');
  assert.equal(root.getElementById('signal-status').textContent, '2 receivers have recent surveys');
  assert.equal(root.getElementById('signal-detail').textContent, 'Still following desk.');
  assert.match(get('empty').textContent, /2 other receivers/);
  first.focus();
  rows = [old, porch, yard];
  await timers.advance(1);
  assert.equal(root.activeElement, first);
  rows = [old, { ...yard, measured_at: empty.at }, porch];
  await timers.advance(1);
  assert.equal(root.activeElement, select);
  assert.equal(get('other').textContent, 'View yard');
  const before = requests.length;
  first.click();
  assert.equal(requests.length, before);
  get('other').click();
  assert.equal(root.activeElement, select);
  assert.equal(get('other'), null);
  assert.ok(get('actions').hidden);
  assert.equal(requests.at(-1).sweep_source, 'yard');
  await tick();
  rows = [old, porch, yard];
  await timers.advance(1);
  assert.equal(select.value, 'yard');
  assert.match(get('time').textContent, /yard/);
  assert.equal(requests.at(-1).sweep_source, 'yard');
  rows = [old, porch];
  await timers.advance(1);
  assert.equal(get('other').value, 'porch');
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(get('other'), null);
  assert.equal(get('newest').hidden, true);
});

test('holds the chosen survey through expiry, eviction and return until explicitly switched', async t => {
  const timers = controlTimers(t);
  const a = { id: 'desk', state: 'fresh', backend: 'rtl_power', unit: 'dB relative', first_at: empty.at, measured_at: empty.at,
    low_hz: 90e6, high_hz: 92e6, span_hz: 2e6, covered_hz: 2e6, band_count: 1, bin_count: 2 };
  const b = { ...a, id: 'porch' };
  const detail = source => ({ ...source, peak_db: -60, peak_hz: 91.5e6, bands_hz: [[90e6, 92e6]], segments: [[90e6, 92e6, empty.at, [-82, -60]]] });
  let rows = [a, b], wrong = false;
  const { dom, root, requests, setViewer } = mount(t, request => {
    const source = rows.find(row => row.id === request.sweep_source && row.state === 'fresh');
    const sweep = wrong || !request.sweep_source ? detail(b) : source ? detail(source) : null;
    return { ...empty, feed_enabled: true, sweep_sources: rows, sweep };
  }, {}, false, 'surveys');
  await tick();
  const get = id => root.querySelector('#sweep-' + id);
  const chooseDesk = () => {
    get('source').value = 'desk';
    get('source').dispatchEvent(new dom.window.Event('change'));
  };
  assert.equal(root.querySelector('#signal-status').textContent, '2 receivers have recent surveys');
  chooseDesk();
  assert.match(root.querySelector('#signal-detail').textContent, /desk only/);
  assert.equal(get('reading').textContent, '');
  assert.equal(get('chart').childElementCount, 0);
  await tick();
  assert.match(get('time').textContent, /desk/);
  get('bin').focus();
  rows = [{ ...a, state: 'stale' }, b];
  await timers.advance(1);
  assert.equal(root.activeElement, root.querySelector('#tab-surveys'));
  assert.ok(get('body').hidden);
  assert.equal(get('reading').textContent, '');
  assert.equal(get('bin').getAttribute('aria-valuetext'), null);
  assert.match(get('empty').textContent, /desk is out of date.*It ended on .*2027/);
  assert.equal(get('other').textContent, 'View porch');
  assert.equal(root.querySelector('#signal-status').textContent, 'Survey available from porch');
  assert.equal(root.querySelector('#signal-detail').textContent, 'Still following desk.');
  assert.equal(get('empty').getAttribute('role'), 'status');
  assert.equal(get('newest').hidden, false);
  get('newest').focus();
  const count = requests.length;
  rows = [b];
  await timers.advance(2);
  assert.equal(requests.length, count + 2);
  assert.equal(root.activeElement, get('newest'));
  assert.equal(requests.at(-1).sweep_source, 'desk');
  assert.equal(get('source').value, 'desk');
  assert.match(get('empty').textContent, /desk is no longer listed/);
  assert.equal(root.querySelector('#signal-detail').textContent, 'Still following desk.');
  assert.equal(get('other').textContent, 'View porch');
  rows = [a, b];
  wrong = true;
  await timers.advance(1);
  assert.ok(get('body').hidden);
  assert.equal(get('chart').childElementCount, 0);
  wrong = false;
  await timers.advance(1);
  assert.match(get('time').textContent, /desk/);
  assert.equal(root.activeElement, get('source'));
  assert.ok(get('newest').hidden);
  rows = [];
  await timers.advance(1);
  assert.ok(get('newest').hidden);
  assert.equal(get('source').value, 'desk');
  assert.equal(get('empty').textContent, 'desk is no longer listed. Waiting for a new report from this receiver.');
  rows = [b];
  await timers.advance(1);
  get('newest').focus();
  get('newest').click();
  assert.equal(root.activeElement, get('source'));
  await tick();
  assert.equal(requests.at(-1).sweep_source, undefined);
  assert.match(get('time').textContent, /porch/);
  assert.equal(get('source').value, '');
  rows = [a, b];
  await timers.advance(1);
  chooseDesk();
  await tick();
  rows = [b];
  await timers.advance(1);
  setViewer({ id: 'new-viewer', is_admin: true });
  await tick();
  assert.equal(requests.at(-1).sweep_source, undefined);
  assert.doesNotMatch(get('source').textContent, /desk/);
});

test('does not display a stale or unavailable sweep as live', async t => {
  const { root } = mount(t, () => ({ ...empty, sweep_sources: [{ id: 'old_sweep', state: 'stale' }], sweep: null }));
  await tick();
  assert.equal(root.querySelector('#sweep-body').hidden, true);
  assert.equal(root.querySelector('#sweep-empty').textContent, 'The last survey is out of date. Import a recent capture or sweep.');
});

test('survey setup names the switch in Home Assistant and stops prompting once enabled', async t => {
  const timers = controlTimers(t);
  let enabled = false;
  const { root, setViewer } = mount(t, () => ({ ...empty, feed_enabled: enabled, sweep_sources: [], sweep: null }), {}, false, 'surveys');
  await tick();
  const status = root.querySelector('#sweep-empty');
  assert.match(status.textContent, /“Allow external receiver reports” in Settings/);
  enabled = true;
  await timers.advance(1);
  assert.match(status.textContent, /^Waiting for your receiver to send a SigMF capture/);
  assert.doesNotMatch(status.textContent, /Settings/);
  enabled = false;
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.equal(status.textContent, 'Administrator access required');
  assert.equal(root.querySelector('#signal-status').textContent, status.textContent);
  assert.equal(root.querySelector('#rf-empty').textContent, status.textContent);
  assert.equal(root.querySelector('#rises-empty').textContent, status.textContent);
  assert.doesNotMatch(status.textContent, /Settings/);
});

test('distinguishes receiver coverage loss from elevated RF power', async t => {
  const coverage = { state: 'fault', fault: true, expected: 2, reporting: 1,
    receivers: [{ id: 'sdr', state: 'reporting', measured_at: empty.at }, { id: 'unheard', state: 'missing', measured_at: null }] };
  const paths = pathView({ kind: 'rf_power', scope: 'relay', source: 'unheard', state: 'missing', at: null, basis: null });
  const { root } = mount(t, () => ({ ...live, alarm: false, receiver_health: coverage, receiver_paths: paths }));
  await tick();
  assert.equal(root.querySelector('#receiver-watch').hidden, false);
  assert.match(root.querySelector('#receiver-watch').textContent, /1 of 2 expected receivers is reporting/);
  assert.match(root.querySelector('#coverage-rows').textContent, /unheard.*Never reported/);
  assert.match(root.querySelector('#signal-status').textContent, /No sustained rise in power/);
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
  assert.equal(count.textContent, '3 reports');
  assert.equal(count.getAttribute('role'), 'status');
  assert.equal(count.getAttribute('aria-atomic'), 'true');
  table.scrollTop = 73;
  for (const [query, match] of [['  WIFI  Linux ', /Wi-Fi cache/], ['failed ZHA -75', /Zigbee/], ['shed', /Shed/]]) {
    search(query);
    assert.equal(count.textContent, '1 of 3 reports');
    assert.match(visible()[0].textContent, match);
    assert.equal(get('paths-note').hidden, !query.includes('ZHA'));
    assert.equal(table.scrollTop, 0);
  }
  search('Devices & services');
  assert.equal(count.textContent, 'No reports match. Try a different search.');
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
  assert.equal(count.textContent, '1 of 2 reports');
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
  assert.equal(spectrum.getAttribute('aria-label'), 'Spectrum, 2 reports');
  spectrum.click();
  assert.equal(get('path-count').textContent, '2 of 3 reports');
  const input = get('path-filter');
  input.value = 'shed';
  input.dispatchEvent(new dom.window.Event('input'));
  assert.equal(get('path-count').textContent, '1 of 3 reports');
  assert.deepEqual(totals(), ['1','0','1']);
  assert.match(root.querySelector('#coverage-rows tr:not([hidden])').textContent, /Shed/);
  groups.querySelector('[value="Wi-Fi"]').click();
  assert.equal(get('path-count').textContent, 'No results for Wi-Fi. Choose All to see 1 report.');
  assert.ok(get('paths-table').hidden);
  assert.deepEqual(totals(), ['1','0','1']);
  groups.querySelector('input').click();
  assert.equal(input.value, 'shed');
  assert.equal(get('path-count').textContent, '1 of 3 reports');
  spectrum.click();
  assert.equal(requests.length, 1);
  input.value = '';
  input.dispatchEvent(new dom.window.Event('input'));
  paths = pathView(wifi);
  await timers.advance(1);
  assert.equal(get('path-count').textContent, 'No results for Spectrum. Choose All to see 1 report.');
  assert.deepEqual(totals(), ['1','1','0']);
  assert.equal(spectrum.getAttribute('aria-label'), 'Spectrum, 0 reports');
  assert.ok(spectrum.checked && !spectrum.closest('[hidden]'));
  paths = pathView(wifi, shed);
  await timers.advance(1);
  assert.equal(get('path-count').textContent, '1 of 2 reports');
  assert.deepEqual(totals(), ['2','1','1']);
  assert.equal(spectrum.getAttribute('aria-label'), 'Spectrum, 1 report');
  paths = pathView(wifi);
  await timers.advance(1);
  groups.querySelector('input').focus();
  groups.querySelector('input').click();
  assert.ok(groups.hidden && spectrum.disabled);
  assert.equal(root.activeElement, input);
  assert.equal(get('path-count').textContent, '1 report');
  paths = pathView(wifi, shed);
  await timers.advance(1);
  spectrum.click();
  setViewer({ id: 'guest', is_admin: false });
  assert.ok(!spectrum.checked && get('path-tools').hidden);
  assert.ok([...groups.querySelectorAll('span')].every(badge => !badge.textContent));
  assert.equal(groups.querySelector('input[aria-label]'), null);
});

test('Bluetooth slot shortcuts prefer a visible match and restore a displaced report search', async t => {
  const timers = controlTimers(t);
  const a = {kind:'ble_scanner',scope:'ha',source:'BLE scanner 1',state:'reported',
    connectable:true,connection_slots:3,free_slots:1,scanner_type:'remote'};
  const b = {...a,source:'BLE scanner 2',scanner_type:'usb'};
  const shed = powerPath('Shed',1);
  const data = {...empty,ble:{state:'fresh',count:1,scanners:2},receiver_paths:pathView(a,b,shed)};
  const {root,dom,requests,setViewer} = mount(t, () => data);
  await tick();
  const get = id => root.getElementById(id);
  get('tab-sources').click();
  const search = get('path-filter');
  const spectrum = get('path-groups').querySelector('[value="Spectrum"]');
  const restore = get('path-restore');
  const open = () => get('ble-slots-link').click();
  const type = value => {
    search.value = value;
    search.dispatchEvent(new dom.window.Event('input'));
  };
  type('USB');
  open();
  assert.equal(search.value,'USB');
  assert.ok(restore.hidden);
  assert.equal(root.querySelector('#coverage-rows tr:not([hidden])').dataset.scannerSlots,'free');

  spectrum.click();
  type('Shed');
  const before = requests.length;
  open();
  assert.equal(search.value,'');
  assert.ok(!restore.hidden && !spectrum.checked);
  assert.equal(root.activeElement,get('paths-table'));
  assert.equal(requests.length,before);
  data.receiver_paths = pathView(a,b);
  await timers.advance(1);
  assert.ok(!restore.hidden && spectrum.disabled);
  restore.click();
  assert.equal(root.activeElement,search);
  assert.ok(restore.hidden && spectrum.checked && !spectrum.disabled);
  assert.equal(search.value,'Shed');
  assert.ok(get('paths-table').hidden);
  data.receiver_paths = pathView(b,shed,a);
  await timers.advance(1);
  assert.equal(get('path-count').textContent,'1 of 3 reports');
  open();
  const escape = isComposing => get('paths-table').dispatchEvent(new dom.window.KeyboardEvent('keydown',
    {key:'Escape',isComposing,bubbles:true,cancelable:true}));
  assert.equal(escape(true),true);
  assert.ok(!restore.hidden);
  assert.equal(escape(false),false);
  assert.equal(search.value,'Shed');
  assert.ok(spectrum.checked);
  open();
  type('USB');
  assert.ok(restore.hidden);
  assert.equal(escape(false),true);
  assert.equal(search.value,'USB');
  type('private search');
  open();
  assert.ok(!restore.hidden);
  setViewer({id:'another-admin',is_admin:true});
  await tick();
  assert.ok(restore.hidden);
  restore.click();
  assert.equal(search.value,'');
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

test('Overview shortcuts reveal their target without discarding a compatible receiver filter', async t => {
  const row = {kind: 'mesh_cache', scope: 'ha_mesh', family: 'zigbee', state: 'not_loaded', entry_states: [['setup_error', 1]]};
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: pathView(powerPath('office', 2), row) }));
  await tick();
  const get = id => root.getElementById(id);
  const input = get('path-filter');
  for (const [text, expected] of [['office', ''], ['missing', ''], ['Zigbee', 'Zigbee']]) {
    get('tab-sources').click();
    input.value = text;
    input.dispatchEvent(new dom.window.Event('input'));
    get('tab-overview').click();
    get('mesh-entry-link').click();
    assert.equal(input.value, expected);
    assert.equal(root.activeElement, get('paths-table'));
    assert.equal(root.querySelector('[data-mesh-failed]').closest('[hidden]'), null);
  }
  assert.equal(requests.length, 1);
});

test('compact receiver rows retain header associations and matching field labels', async t => {
  const paths = pathView(powerPath('receiver', 1), { kind: 'wifi_cache', scope: 'core', state: 'waiting' });
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const headers = [...root.querySelectorAll('#paths-table th')];
  assert.deepEqual(headers.map(th => th.textContent), ['Source', 'Type', 'Status', 'Time']);
  for (const row of root.querySelectorAll('#coverage-rows tr')) {
    assert.equal(row.cells.length, headers.length);
    for (const [i, cell] of [...row.cells].entries()) {
      assert.equal(cell.dataset.label, headers[i].textContent);
      assert.equal(root.getElementById(cell.getAttribute('headers')), headers[i]);
    }
  }
});

test('Wi-Fi cache times identify who checked and do not date the saved results', async t => {
  const local = { kind: 'wifi_cache', scope: 'core', state: 'reported', basis: 'check', at: empty.at };
  const paths = pathView(local,
    { ...local, scope: 'relay', source: 'Office', basis: 'report', at: empty.at - 12 },
    { ...local, kind: 'wifi_survey' });
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const [core, relay, survey] = root.querySelector('#coverage-rows').children;
  for (const row of [core, relay]) assert.match(row.querySelector('.path-guide').textContent, /Saved results can be older/);
  assert.equal(core.cells[3].textContent, 'Checked just now');
  assert.equal(relay.cells[3].textContent, 'Sender checked 12 s ago');
  assert.match(survey.querySelector('.path-guide').textContent, /one channel/);
});

test('path guidance explains missing observations without another query', async t => {
  const paths = pathView(
    { kind: 'wifi_cache', scope: 'core', state: 'no_recent', has_survey: false },
    { kind: 'wifi_interface', scope: 'core', state: 'reported', counts: { up: 0, down: 1, unknown: 0 } },
    { kind: 'rf_survey', scope: 'relay', state: 'reported' },
    { kind: 'rf_power', scope: 'relay', state: 'stale' },
    { kind: 'wifi_inventory', scope: 'core', state: 'reported' },
    { kind: 'rf_power', scope: 'relay', state: 'reported' },
  );
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  root.querySelector('#tab-sources').click();
  const guides = [...root.querySelectorAll('#coverage-rows .path-guide')].map(node => node.textContent);
  assert.equal(guides.length, 6);
  assert.match(guides[0], /no channel survey/i);
  assert.match(guides[1], /interface is turned off in the host settings/i);
  assert.match(guides[2], /recording/i);
  assert.match(guides[3], /expired/i);
  assert.match(guides[4], /disabled/i);
  assert.match(guides[5], /measured band/i);
  assert.equal(requests.length, 1);
});

test('receiver paths distinguish Wi-Fi administrative flags from measured RF', async t => {
  const row = { kind: 'wifi_interface', scope: 'core', source: null, state: 'partial', at: empty.at - 7, basis: 'check', counts: { up: 0, down: 1, unknown: 1 } };
  let paths = pathView(row);
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const rows = root.querySelector('#coverage-rows');
  assert.match(rows.textContent, /Wi-Fi interface state.*0 up.*1 down.*1 unreadable.*Partial check.*7 s ago/);
  assert.match(root.querySelector('#paths-note').textContent, /interface is enabled.*doesn’t tell you whether the adapter receives a signal/);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.match(root.querySelector('#signal-status').textContent, /No recent radio readings/);

  paths = pathView(
    { ...row, state: 'stale' },
    { ...row, state: 'unsupported' },
    { ...row, state: 'partial', counts: { up: '0', down: 1, unknown: 1 } },
  );
  root.querySelector('#refresh').click();
  await tick();
  assert.match(rows.children[0].textContent, /Stale/);
  assert.match(rows.children[1].textContent, /Unsupported here/);
  assert.doesNotMatch(rows.textContent, /\d (?:up|down|unreadable)|MHz|Measured/);
});

test('overview distinguishes HA scanner selection, partial attribution and hidden metadata', async t => {
  const scanner = {kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'reported', source: 'BLE scanner 1', selected_age_s: 2, mode: 'auto'};
  const other = { ...scanner, source: 'BLE scanner 2', state: 'no_selected' };
  const snapshot = { ...empty, ble: {state: 'fresh', count: 4, scanners: 2}, receiver_paths: pathView(scanner,other) };
  const { root, setViewer } = mount(t, () => snapshot);
  const overview = root.querySelector('#overview-ble');
  await tick();
  assert.match(overview.textContent, /4 addresses.*1 of 2 scanners/);
  assert.match(root.querySelector('#coverage-rows').textContent, /Mode at check Auto/);
  snapshot.receiver_paths = pathView(scanner, {kind:'ble_scanner',scope:'ha',source:null,state:'partial'});
  root.querySelector('#refresh').click();
  await tick();
  assert.match(overview.textContent, /4 addresses.*incomplete/i);
  assert.doesNotMatch(overview.textContent, /1 of 2/);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.doesNotMatch(overview.textContent, /incomplete|scanners/);
});

test('scanner searches distinguish a running scan from a mode setting or a pause', async t => {
  const timers = controlTimers(t);
  const scanner = (n,mode,scan_state) => ({kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner '+n,
    state:'no_selected',mode,scan_state,scanner_type:'remote'});
  const rows = [
    scanner(1,'active','scanning'), scanner(2,'passive','scanning'), scanner(3,'active','connecting'),
    scanner(4,'active','not_scanning'), scanner(5,'passive'), scanner(6,'auto','scanning'),
    {...scanner(7,'passive','scanning'),requested_mode:'active'},scanner(8,'active','private'),
  ];
  const snapshot = {...empty,ble:{state:'fresh',count:0,scanners:rows.length},receiver_paths:pathView(...rows)};
  const {root,dom,requests,setViewer} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const input = get('path-filter'), start = get('scanner-review-open');
  const matches = () => [...get('coverage-rows').children].filter(row => !row.hidden).map(row => row.dataset.scannerAlias);
  const filter = (value,...indices) => {
    input.value = value;
    input.dispatchEvent(new dom.window.Event('input'));
    assert.deepEqual(matches(), indices.map(i => 'BLE scanner '+i),value);
  };
  await tick();
  const before = requests.length;
  input.focus();
  filter('active scan',1);
  filter('Remote PASSIVE   SCAN',2,7);
  assert.equal(start.textContent,'Compare scanners');
  filter('BLE scanner 1 active scanning',1);
  filter('scanner 7 active scan');
  filter('scanning',1,2,6,7);
  filter('not scanning',4);
  filter('paused',3);
  filter('activity unknown',5,8);
  assert.doesNotMatch(get('coverage-rows').textContent,/private/);
  filter('active',1,3,4,7,8);
  assert.match(get('paths-note').textContent,/“active scan”/);
  filter('scanner 8 active',8);
  assert.doesNotMatch(get('paths-note').textContent,/“active scan”/);
  filter('active scan',1);
  assert.equal(root.activeElement,input);
  assert.equal(requests.length,before);
  start.click();
  rows[0].scan_state = 'connecting';
  rows[3].scan_state = 'scanning';
  await timers.advance(1);
  assert.match(get('scanner-review-rows').textContent,/BLE scanner 1.*Activity Scanning/);
  get('scanner-review-close').click();
  assert.equal(input.value,'active scan');
  assert.deepEqual(matches(),['BLE scanner 4']);
  filter('activity unknown',5,8);
  start.click();
  assert.match(get('scanner-review-rows').textContent,/Neither scanner reported whether it was scanning/);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(input.value,'');
  assert.equal(get('scanner-review-rows').textContent,'');
  assert.equal(get('coverage-rows').childElementCount,0);
});

test('scanner search matches readings and modes without following the report timer', async t => {
  const timers = controlTimers(t);
  const scanner = { kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'reported', source: 'BLE scanner 1',
    requested_mode: 'auto', mode: 'active', selected_dbm: -48, cached_tx_dbm: 0, selected_age_s: 37 };
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(scanner) }));
  await tick();
  root.getElementById('tab-sources').click();
  const input = root.getElementById('path-filter');
  const search = query => {
    input.value = query;
    input.dispatchEvent(new dom.window.Event('input'));
    return root.getElementById('paths-table').hidden;
  };
  const values = () => [...root.querySelectorAll('.scanner-details > div')].map(pair =>
    [pair.querySelector('dt').textContent, ...[...pair.querySelectorAll('dd')].map(node => node.textContent)]);
  assert.deepEqual(values(), [
    ['Requested mode', 'Auto'], ['Mode at check', 'Active'], ['Activity', 'Unknown'], ['Report received', '37 s ago'],
    ['Received signal', '-48 dBm'], ['Device TX power', '0 dBm', 'This saved value may be older than the report.'],
  ]);
  assert.equal(search('37'), true);
  assert.equal(search('ago'), true);
  assert.equal(search('auto active -48 tx'), false);
  scanner.selected_age_s = 38;
  await timers.advance(1);
  assert.equal(root.getElementById('paths-table').hidden, false);
  assert.equal(values()[3][1], '38 s ago');
  scanner.mode = 'passive';
  await timers.advance(1);
  assert.equal(root.getElementById('paths-table').hidden, true);
  assert.equal(search('passive tx'), false);
});

test('cached advertiser TX stays separate from received signal and live power', async t => {
  const scanner = {kind:'ble_scanner', scope:'ha', basis:'check', state:'reported', source:'BLE scanner 1', selected_age_s:60, cached_tx_dbm:0};
  const snapshot = {...empty, ble:{state:'fresh', count:1, scanners:1}, receiver_paths:pathView(scanner)};
  const {root, setViewer} = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const refresh = async changes => {
    snapshot.receiver_paths = pathView({...scanner,...changes});
    get('refresh').click();
    await tick();
  };
  await tick();
  assert.match(get('coverage-rows').textContent, /Device TX power 0 dBm This saved value may be older than the report/);
  assert.doesNotMatch(get('coverage-rows').textContent, /Received signal/);
  assert.equal(get('measure-power').textContent, 'No report');
  assert.equal(get('measure-signal').textContent, 'No report');
  assert.equal(root.querySelector('[data-scanner-signal]'), null);
  for (const change of [{selected_age_s:61},{selected_age_s:-1},{state:'stale'},{state:'partial'},{source:null},
    {cached_tx_dbm:-127},{cached_tx_dbm:127},{cached_tx_dbm:0.5},{cached_tx_dbm:false},{cached_tx_dbm:'10'}]) {
    await refresh(change);
    assert.doesNotMatch(get('coverage-rows').textContent, /Device TX power/);
  }
  await refresh({selected_dbm:-48, cached_tx_dbm:-10});
  assert.match(get('coverage-rows').textContent, /Received signal -48 dBm.*Device TX power -10 dBm/);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.doesNotMatch(get('coverage-rows').textContent, /Device TX power/);
});

test('signal coverage selects the named Bluetooth scanner and clears when its record expires', async t => {
  const scanner = {kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'reported', source: 'BLE scanner 2', selected_dbm: -65, selected_age_s: 60};
  const first = {...scanner, source: 'BLE scanner 1', selected_dbm: 0};
  const snapshot = {...empty, ble: {state: 'fresh', count: 2, scanners: 2}, receiver_paths: pathView(first, scanner)};
  const { root, setViewer } = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const refresh = async extra => {
    snapshot.receiver_paths = pathView(first, {...scanner, ...extra});
    get('refresh').click();
    await tick();
  };
  await tick();
  const link = get('measure-scanner').querySelector('button');
  assert.match(link.getAttribute('aria-label'), /Bluetooth scanner signal/);
  assert.equal(link.textContent, '-65 dBm');
  link.click();
  assert.equal(root.activeElement.id, 'paths-table');
  assert.match(root.querySelector('[data-scanner-signal]').textContent, /BLE scanner 2.*Report received 1 min ago.*-65 dBm/);
  assert.equal(get('measure-power').textContent, 'No report');
  get('tab-overview').click();
  link.focus();
  for (const extra of [{selected_age_s: 61}, {state: 'partial'}, {state: 'stale'}, {selected_dbm: -127}, {selected_dbm: 21}, {selected_dbm: false}]) {
    await refresh(extra);
    assert.equal(get('measure-signal').textContent, 'No report');
    assert.equal(get('measure-scanner').textContent, '');
    assert.equal(root.querySelector('[data-scanner-signal]'), null);
    assert.equal(root.activeElement.id, 'go-sources');
  }
  await refresh({});
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(get('measure-signal').textContent, 'Unavailable');
  assert.equal(root.querySelector('[data-scanner-signal]'), null);
});

test('scan modes count running scanners and lead to matching Bluetooth reports without another poll', async t => {
  const timers = controlTimers(t);
  const scanner = (n,mode,extra={}) => ({kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner '+n,
    state:'no_selected',scan_state:'scanning',mode,...extra});
  const rows = [
    scanner(1,'active',{scan_state:'connecting'}), scanner(2,'passive',{scan_state:'not_scanning'}),
    scanner(3,'passive',{scanner_type:'uart',connectable:true}),
    scanner(4,'active',{requested_mode:'auto',scanner_type:'remote',connectable:false}),
    scanner(5,'auto',{requested_mode:'active'}), scanner(6,undefined), scanner(7,'unsupported'),
    scanner(8,'passive',{scanner_type:'usb'}),
  ];
  const snapshot = {...empty,ble:{state:'fresh',count:0,scanners:rows.length},receiver_paths:pathView(...rows)};
  const {root,dom,requests,setViewer} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const active = get('ble-active'), passive = get('ble-passive');
  await tick();
  assert.equal(get('ble-activity-count').textContent,'6 of 8');
  assert.equal(get('ble-activity-note').textContent,'Mode unknown for 3 · 1 paused while connecting');
  assert.equal(active.getAttribute('aria-label'),'Active · 1 scanner. View report');
  assert.equal(passive.getAttribute('aria-label'),'Passive · 2 scanners. View report');
  assert.ok(!active.hidden && !passive.hidden);
  const destinations = [];
  for (const row of get('coverage-rows').children) row.scrollIntoView = () => destinations.push(row);
  const before = requests.length;
  const search = get('path-filter');
  search.value = 'scanner 8';
  search.dispatchEvent(new dom.window.Event('input'));
  passive.click();
  assert.match(destinations.at(-1).textContent,/BLE scanner 8.*Mode at check Passive/);
  assert.equal(search.value,'scanner 8');
  active.click();
  assert.match(destinations.at(-1).textContent,/BLE scanner 4.*Requested mode Auto.*Mode at check Active.*Advertisements only/);
  assert.equal(root.activeElement,get('paths-table'));
  assert.ok(!get('path-restore').hidden);
  assert.equal(requests.length,before);
  active.focus();
  rows[2].mode = 'active';
  await timers.advance(1);
  assert.equal(root.activeElement,active);
  assert.equal(active.textContent,'Active · 2');
  assert.equal(passive.textContent,'Passive · 1');
  rows[2].scan_state = 'not_scanning';
  rows[3].mode = 'passive';
  await timers.advance(1);
  assert.equal(root.activeElement,get('ble-title'));
  assert.ok(active.hidden && !active.hasAttribute('aria-label'));
  assert.equal(passive.textContent,'Passive · 2');
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(get('ble-mode-info').hidden && passive.hidden);
  assert.equal(get('ble-mode-info').textContent,'');
  assert.ok(!passive.hasAttribute('aria-label'));
});

test('scan mode shortcuts require a complete, current list and explicit scanning activity', async t => {
  const timers = controlTimers(t);
  const base = {kind:'ble_scanner',scope:'ha',basis:'check',state:'reported',source:'BLE scanner 1',
    scan_state:'scanning',mode:'active',selected_age_s:2};
  const ble = {state:'fresh',count:1,scanners:1};
  const snapshot = {...empty,ble,receiver_paths:pathView(base)};
  const {root} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  assert.equal(get('ble-active').textContent,'Active · 1');
  for (const [changes,rows] of [
    [{state:'stale'},[base]], [{state:'partial'},[base]], [{scanners:2},[base,base]],
    [{scanners:2},[base,{...base,source:'BLE scanner 2',scan_state:undefined}]],
    [{scanners:17,scanner_groups:2,scanner_group:2},[base,{...base,source:null,state:'partial'}]],
    [{},[{...base,state:'partial'}]], [{},[{...base,mode:'auto'}]], [{},[{...base,scan_state:'not_scanning'}]],
  ]) {
    snapshot.ble = {...ble,...changes};
    snapshot.receiver_paths = pathView(...rows);
    await timers.advance(1);
    assert.ok(get('ble-mode-info').hidden && get('ble-active').hidden && get('ble-passive').hidden);
    assert.equal(get('ble-mode-info').textContent,'');
  }
});

test('Bluetooth scanner activity stays independent of cached records, mode and connection support', async t => {
  const first = {kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'reported', source: 'BLE scanner 1', mode: 'active', scan_state: 'not_scanning'};
  const other = {...first, source: 'BLE scanner 2', state: 'no_selected', mode: 'passive', scan_state: 'connecting'};
  const snapshot = {...empty, ble: {state: 'fresh', count: 1, scanners: 2}, receiver_paths: pathView(first, other)};
  const { root, setViewer } = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const refresh = async extra => {
    snapshot.receiver_paths = pathView(first, {...other, ...extra});
    get('refresh').click();
    await tick();
  };
  await tick();
  assert.match(get('overview-ble').textContent, /1 address.*1 of 2 scanners.*None scanning/);
  assert.match(get('signal-status').textContent, /Recent Bluetooth reports/);
  assert.equal(get('scanner-summary').hidden, false);
  assert.deepEqual([...get('ble-activity').children].map(el => el.textContent),
    ['Scanning at last check', '0 of 2', '1 paused while connecting']);
  assert.ok(get('ble-connections').hidden);
  assert.match(get('coverage-rows').textContent, /Mode at check Active.*Activity Not scanning.*Mode at check Passive.*Activity Paused while connecting/);
  await refresh({scan_state: 'scanning'});
  assert.match(get('signal-status').textContent, /Bluetooth activity/);
  assert.equal(get('ble-activity').querySelector('dd').textContent, '1 of 2');
  assert.doesNotMatch(get('ble-activity').textContent, /paused/);
  for (const extra of [{scan_state: 'private'}, {scan_state: undefined}, {state: 'stale'}, {state: 'partial'}]) {
    await refresh(extra);
    assert.ok(get('ble-activity').hidden);
    assert.ok(get('scanner-summary').hidden);
    assert.equal(get('ble-activity').textContent, '');
    assert.doesNotMatch(get('coverage-rows').textContent, /private/);
    if (extra.state === 'partial') {
      assert.match(get('coverage-rows').textContent, /Paused while connecting.*Partial check/);
    } else {
      assert.doesNotMatch(get('coverage-rows').textContent, /Paused while connecting/);
    }
  }
  snapshot.ble = {state: 'waiting', count: 0, scanners: 2};
  first.state = 'no_selected';
  await refresh({});
  assert.match(get('signal-status').textContent, /No Bluetooth scanning at last check/);
  assert.match(get('signal-detail').textContent, /One scanner paused while connecting/);
  first.scan_state = 'connecting';
  await refresh({});
  assert.match(get('signal-detail').textContent, /All scanners paused while connecting/);
  assert.doesNotMatch(get('signal-detail').textContent, /idle/);
  get('go-sources').click();
  assert.equal(root.activeElement.id, 'ble-title');
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(get('ble-activity').textContent, '');
  assert.doesNotMatch(get('overview-ble').textContent, /scanning/);
});

test('Bluetooth activity opens the stopped scanner independently of selected records', async t => {
  const active = {kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'reported', source: 'BLE scanner 1',
    scan_state: 'scanning', selected_dbm: -57, selected_age_s: 2};
  const paused = {...active, source: 'BLE scanner 2', state: 'no_selected', scan_state: 'connecting'};
  const snapshot = {...empty, ble: {state: 'fresh', count: 1, scanners: 2}, receiver_paths: pathView(active, paused)};
  const {root, requests, setViewer} = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const inspect = get('ble-activity-link');
  const refresh = async (...rows) => {
    snapshot.receiver_paths = pathView(...rows);
    get('refresh').click();
    await tick();
  };
  await tick();
  const before = requests.length;
  assert.equal(inspect.hidden, false);
  assert.match(get('overview-ble').textContent, /1 address.*1 of 2 scanners.*1 of 2 scanning at last check/);
  inspect.click();
  assert.equal(root.activeElement.id, 'paths-table');
  assert.match(root.querySelector('[data-scanner-stopped]').textContent, /scanner 2.*Check again.*Paused while connecting/);
  get('tab-overview').click();
  get('measure-scanner').querySelector('button').click();
  assert.match(root.querySelector('[data-scanner-signal]').textContent, /scanner 1.*-57 dBm/);
  assert.equal(requests.length, before);
  get('tab-overview').click();
  await refresh({...paused, scan_state:'scanning'}, {...active, scan_state:'not_scanning'});
  assert.match(root.querySelector('[data-scanner-stopped]').textContent, /scanner 1.*Scanning may have paused briefly.*-57 dBm/);
  assert.doesNotMatch(get('coverage-rows').textContent, /Scanning can pause during a connection/);
  inspect.focus();
  await refresh(active, {...paused, scan_state:'scanning'});
  assert.equal(root.activeElement.id, 'go-sources');
  assert.equal(root.querySelector('[data-scanner-stopped]'), null);
  for (const extra of [{scan_state:'scanning'}, {scan_state:undefined}, {state:'stale'}, {state:'partial'}, {source:active.source}]) {
    await refresh(active, {...paused, ...extra});
    assert.equal(inspect.hidden, true);
    assert.doesNotMatch(get('overview-ble').textContent, /scanning at last check/);
  }
  await refresh(paused);
  assert.equal(inspect.hidden, true);
  await refresh(active, paused);
  assert.equal(inspect.hidden, false);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(inspect.hidden, true);
  assert.equal(root.querySelector('[data-scanner-stopped]'), null);
  assert.doesNotMatch(get('overview-ble').textContent, /scanning at last check/);
});

test('Bluetooth requested mode stays separate from the last check and scan activity', async t => {
  const scanner = {kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'no_selected',
    source: 'BLE scanner 1', requested_mode: 'auto', mode: 'passive', scan_state: 'not_scanning'};
  const snapshot = {...empty, ble: {state: 'waiting', count: 0, scanners: 1}, receiver_paths: pathView(scanner)};
  const { root, setViewer } = mount(t, () => snapshot);
  const rows = () => root.getElementById('coverage-rows').textContent;
  const refresh = async changes => {
    snapshot.receiver_paths = pathView({...scanner, ...changes});
    root.getElementById('refresh').click();
    await tick();
  };
  await tick();
  assert.match(rows(), /Requested mode Auto.*Mode at check Passive.*Activity Not scanning/);
  await refresh({mode: 'active', scan_state: 'scanning'});
  assert.match(rows(), /Requested mode Auto.*Mode at check Active.*Activity Scanning/);
  await refresh({state: 'reported', mode: 'active', selected_dbm: -51, selected_age_s: 2});
  assert.match(rows(), /Auto can use active scans to get more details/);
  assert.equal(root.querySelector('.scanner-details strong').textContent, '-51 dBm');
  await refresh({mode: undefined, requested_mode: 'passive'});
  assert.match(rows(), /Requested mode Passive/);
  assert.doesNotMatch(rows(), /Mode at check/);
  await refresh({requested_mode: 'private'});
  assert.match(rows(), /Mode at check Passive/);
  assert.doesNotMatch(rows(), /Requested|private/);
  await refresh({state: 'stale'});
  assert.doesNotMatch(rows(), /Requested|Mode at check Passive/);
  await refresh({});
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.doesNotMatch(rows(), /Requested|Mode at check Passive/);
});

test('device transmit power covers all cached addresses without inventing a scanner match', async t => {
  const snapshot = { ...empty, ble: { ...live.ble, advertiser_tx: { count: 3, min_dbm: -18, max_dbm: 0 } } };
  const { root, setViewer } = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const summary = get('ble-tx-summary');
  const refresh = async (tx, state = 'fresh') => {
    snapshot.ble = { ...live.ble, state, advertiser_tx: tx };
    get('refresh').click();
    await tick();
  };
  assert.equal(summary.hidden, false);
  assert.match(summary.textContent, /Device transmit power/);
  assert.match(summary.textContent, /-18 to 0\s*dBm/);
  assert.match(summary.textContent, /3 of 4 addresses/);
  assert.equal(get('ble-tx-link').hidden, true);
  const single = { count: 1, min_dbm: 0, max_dbm: 0 };
  await refresh(single);
  assert.match(summary.textContent, /0\s*dBm/);
  assert.doesNotMatch(summary.textContent, / to /);
  for (const tx of [undefined, null, {}, ...[
    {count:0}, {count:5}, {count:true}, {count:1.5}, {min_dbm:-127}, {max_dbm:127},
    {min_dbm:'private'}, {min_dbm:-1}, {count:2,min_dbm:5}, {count:2,max_dbm:0.5},
  ].map(patch => ({...single,...patch}))]) {
    await refresh(tx);
    assert.ok(summary.hidden);
    assert.doesNotMatch(summary.textContent, /dBm|private|addresses/);
  }
  for (const state of ['partial','waiting','stale','disabled']) {
    await refresh(single, state);
    assert.ok(summary.hidden);
  }
  await refresh(single);
  assert.equal(summary.hidden, false);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(summary.hidden);
  assert.doesNotMatch(summary.textContent, /dBm|addresses/);
});

test('device TX shortcut follows valid readings as scanner groups change', async t => {
  const timers = controlTimers(t);
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const a = {...marker,source:'BLE scanner 17',state:'reported',selected_age_s:2,selected_dbm:-55};
  const b = {...a,source:'BLE scanner 18',cached_tx_dbm:0};
  const snapshot = {...empty,ble:{state:'fresh',count:2,scanners:18,scanner_group:2,scanner_groups:2},
    receiver_paths:pathView(a,b,marker)};
  const {root,dom,requests,setViewer} = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  await tick();
  get('ble-count-link').click();
  const link = get('ble-tx-link');
  assert.equal(link.hidden,false);
  assert.equal(link.textContent, 'View TX report');
  assert.equal(link.getAttribute('aria-label'), 'View TX report for a Bluetooth device');
  const search = get('path-filter');
  search.value = 'scanner 17';
  search.dispatchEvent(new dom.window.Event('input'));
  const before = requests.length;
  link.click();
  assert.equal(requests.length,before);
  assert.equal(root.activeElement,get('paths-table'));
  assert.equal(search.value,'');
  assert.match(root.querySelector('[data-scanner-tx]').textContent,/BLE scanner 18.*Device TX power 0 dBm/s);
  get('path-restore').click();
  assert.equal(search.value,'scanner 17');
  link.focus();
  snapshot.ble.scanner_group = 1;
  snapshot.receiver_paths = pathView(...Array.from({length:16},(_,i) => ({...a,source:'BLE scanner '+(i+1)})),marker);
  await timers.advance(1);
  assert.ok(link.hidden);
  assert.equal(root.activeElement,get('ble-title'));
  assert.equal(root.querySelector('[data-scanner-tx]'),null);
  snapshot.ble = {state:'fresh',count:1,scanners:1};
  snapshot.receiver_paths = pathView({...b,cached_tx_dbm:127});
  await timers.advance(1);
  assert.ok(link.hidden);
  snapshot.receiver_paths = pathView(b);
  await timers.advance(1);
  assert.equal(link.hidden,false);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(link.hidden);
  assert.equal(root.querySelector('[data-scanner-tx]'),null);
});

test('two local Bluetooth adapters compare cached readings without treating missing values as zero', async t => {
  const timers = controlTimers(t);
  const local = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',
    state:'reported',selected_age_s:2,scanner_type:'uart',connectable:true,
    connection_slots:3,free_slots:0,connection_attempts:1,scan_state:'scanning',selected_dbm:-55,cached_tx_dbm:0};
  const usb = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 2',
    state:'no_selected',scanner_type:'usb',connectable:false,mode:'passive',selected_dbm:-12,cached_tx_dbm:3};
  const snapshot = {...empty,ble:{state:'fresh',count:3,scanners:2},receiver_paths:pathView(local,usb)};
  const {root,requests,dom} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const open = get('scanner-review-open');
  assert.equal(open.hidden,false);
  assert.equal(open.textContent,'Compare scanners');
  const before = requests.length;
  open.click();
  assert.equal(requests.length,before);
  const table = get('scanner-review-rows').querySelector('table');
  assert.ok(table);
  assert.deepEqual([...table.querySelectorAll('th[scope="col"]')].map(th => th.textContent),
    ['Reading','BLE scanner 1','BLE scanner 2']);
  const values = Object.fromEntries([...table.tBodies[0].rows].map(row =>
    [row.querySelector('th[scope="row"]').textContent,[...row.cells].slice(1).map(cell => cell.textContent)]));
  assert.deepEqual(values.Adapter,['UART','USB']);
  assert.deepEqual(values.Scanning,['Yes','—']);
  assert.deepEqual(values['Report chosen'],['Yes','No']);
  assert.deepEqual(values['Can connect'],['Yes','No']);
  assert.deepEqual(values['Free slots'],['0 of 3','—']);
  assert.deepEqual(values['Attempts in progress'],['1','—']);
  assert.deepEqual(values['Received signal'],['-55 dBm','—']);
  assert.deepEqual(values['Device TX power'],['0 dBm','—']);
  assert.deepEqual(values['Mode at check'],['—','Passive']);
  assert.deepEqual(values['Report age at capture'],['2 s','—']);
  assert.ok(!('Mode set' in values));
  assert.match(get('scanner-review').textContent,/older than/);
  assert.doesNotMatch(get('scanner-review').textContent,/Group|3 dBm|-12 dBm/);
  snapshot.receiver_paths = pathView({...local,free_slots:2,connection_attempts:0,scan_state:'connecting'}, {...usb,scan_state:'not_scanning'});
  await timers.advance(1);
  assert.match(table.textContent,/0 of 3/);
  assert.match(table.textContent,/Attempts in progress1—/);
  get('scanner-review-close').click();
  assert.equal(root.activeElement,open);
  assert.match(get('coverage-rows').textContent,/2 of 3/);
  open.click();
  const comparison = get('scanner-review-rows');
  assert.match(comparison.textContent,/ScanningPausedNo/);
  assert.match(comparison.textContent,/Attempts in progress0—/);
  assert.match(comparison.textContent,/Scanning paused while connecting/);
  get('scanner-review-close').click();
  const filter = get('path-filter');
  filter.value = 'USB';
  filter.dispatchEvent(new dom.window.Event('input'));
  assert.equal(open.textContent,'Review scanner');
  open.click();
  assert.doesNotMatch(get('scanner-review').textContent,/UART|Group/);
  assert.match(get('scanner-review').textContent,/USB adapter/);
  snapshot.receiver_paths = pathView(local,local);
  await timers.advance(1);
  assert.ok(open.hidden && get('scanner-review').hidden);
  assert.equal(get('scanner-review-rows').childElementCount,0);
});

test('scanner review puts verified free slots first without losing open rows or a chosen pair', async t => {
  const timers = controlTimers(t);
  const scanner = (n,extra = {}) => ({kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner '+n,
    state:'reported',selected_age_s:2,scanner_type:'remote',connectable:true,connection_slots:3,...extra});
  const rows = [
    scanner(1,{free_slots:0,scan_state:'scanning',connection_attempts:1}),
    scanner(2,{free_slots:1,scan_state:'connecting',selected_dbm:-55}),
    scanner(3,{free_slots:4}),scanner(4,{free_slots:3,connectable:false}),
    scanner(5,{free_slots:3}),scanner(6,{free_slots:true}),scanner(7,{free_slots:1,connectable:undefined}),
  ];
  const snapshot = {...empty,ble:{state:'fresh',count:7,scanners:7},receiver_paths:pathView(...rows)};
  const {root,dom,requests,setViewer} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const list = get('scanner-review-rows'), order = get('scanner-free-first'), toggle = get('scanner-pair-toggle');
  const first = get('scanner-first'), second = get('scanner-second');
  const headings = () => [...get('scanner-pair-result').querySelectorAll('thead th')].slice(1).map(th => th.textContent);
  const sequence = () => [...list.querySelectorAll('summary')].map(el => el.firstChild.firstChild.data);
  const names = (...ids) => ids.map(id => 'BLE scanner '+id);
  await tick();
  const before = requests.length;
  get('scanner-review-open').click();
  assert.ok(!get('scanner-order').hidden && !order.checked);
  const cards = [...list.querySelectorAll('details')];
  assert.equal(cards.length,7);
  assert.ok(cards.every(card => !card.open));
  const summary = i => cards[i].querySelector('summary').textContent;
  assert.match(summary(0),/Scanning.*Free slots 0 of 3/);
  assert.match(summary(1),/Paused while connecting.*Free slots 1 of 3/);
  assert.match(summary(2),/No slot count/);
  assert.match(summary(3),/Advertisements only/);
  assert.doesNotMatch(summary(3)+summary(5)+summary(6),/Free slots/);
  assert.match(cards[0].textContent,/Connection attempts in progress 1/);
  cards[0].open = cards[1].open = true;
  order.focus();
  order.click();
  const expected = names(2,5,1,3,4,6,7);
  assert.equal(root.activeElement,order);
  assert.deepEqual(sequence(),expected);
  assert.deepEqual([...first.options].map(opt => opt.value),expected);
  assert.ok(list.children[0].open && list.children[2].open);
  toggle.click();
  assert.ok(get('scanner-order').hidden);
  assert.deepEqual(headings(),names(2,5));
  second.value = 'BLE scanner 1';
  second.dispatchEvent(new dom.window.Event('change'));
  assert.equal(requests.length,before);
  rows[0].free_slots = 3;
  rows[1].free_slots = 0;
  await timers.advance(1);
  assert.deepEqual(headings(),names(2,1));
  assert.match(get('scanner-pair-result').textContent,/Free slots1 of 30 of 3/);
  toggle.click();
  assert.ok(order.checked && !get('scanner-order').hidden);
  order.click();
  assert.deepEqual(sequence(),names(1,2,3,4,5,6,7));
  assert.ok(list.children[1].open);
  toggle.click();
  assert.deepEqual(headings(),names(2,1));
  assert.ok(second.options[1].disabled && first.options[0].disabled);
  assert.equal(requests.length,before+1);
  toggle.click();
  order.click();
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(get('scanner-order').hidden && !order.checked && !list.childElementCount);
  assert.equal(get('scanner-order-label').textContent,'');
  assert.equal(first.options.length+second.options.length,0);
});

test('partial scanner reviews keep incomplete checks visible and skip empty disclosures', async t => {
  const base = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial'};
  const rows = [
    {...base,source:'BLE scanner 1',scanner_type:'uart'},
    {...base,source:'BLE scanner 2',connectable:true,connection_slots:1,free_slots:1},
    {...base,source:'BLE scanner 3',scan_state:'scanning'},
  ];
  const snapshot = {...empty,ble:{state:'partial',count:1,scanners:3},receiver_paths:pathView(...rows)};
  const {root} = mount(t, () => snapshot, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  get('scanner-review-open').click();
  const list = get('scanner-review-rows');
  assert.match(list.querySelector('article').textContent,/BLE scanner 1.*UART adapter.*Partial check/);
  assert.equal(list.querySelectorAll('details').length,2);
  get('scanner-free-first').click();
  assert.match(list.firstChild.querySelector('summary').textContent,/Partial check.*Free slots 1 of 1/);
  assert.match(list.lastChild.querySelector('summary').textContent,/Partial check.*Scanning/);
  assert.equal(list.querySelectorAll('details dl:empty').length,0);
});

test('scanner ordering is scoped to the current group and shown only when useful', async t => {
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const rows = Array.from({length:16},(_,i) => ({...marker,source:'BLE scanner '+(i+1),state:'no_selected',
    connectable:true,connection_slots:1,free_slots:i === 15 ? 1 : 0}));
  const snapshot = {...empty,ble:{state:'fresh',count:1,scanners:17,scanner_group:1,scanner_groups:2},
    receiver_paths:pathView(...rows,marker)};
  const {root} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  get('scanner-review-open').click();
  const list = get('scanner-review-rows'), order = get('scanner-free-first');
  order.click();
  assert.equal(list.querySelectorAll('details').length,16);
  assert.match(list.querySelector('summary').textContent,/BLE scanner 16.*Free slots 1 of 1/);
  get('scanner-review-close').click();
  assert.ok(!order.checked && get('scanner-order').hidden);
  for (const active of [0,1,16]) {
    rows.forEach((row,i) => {row.free_slots = i < active ? 1 : 0;});
    snapshot.receiver_paths = pathView(...rows,marker);
    get('refresh').click();
    await tick();
    get('scanner-review-open').click();
    assert.equal(list.querySelectorAll('details').length,16);
    assert.ok(get('scanner-order').hidden);
    get('scanner-review-close').click();
  }
});

test('a scanner pair stays with the filtered snapshot through live rotation and access changes', async t => {
  const timers = controlTimers(t);
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const scanner = n => ({...marker,source:'BLE scanner '+n,state:'reported',selected_age_s:2,
    scanner_type:n === 19 ? 'usb' : 'remote',selected_dbm:-30-n,connectable:true,
    connection_slots:4,free_slots:n === 18 ? 0 : 1});
  const snapshot = {...empty,ble:{state:'fresh',count:3,scanners:20,scanner_group:2,scanner_groups:2},
    receiver_paths:pathView(scanner(17),scanner(18),scanner(19),scanner(20),marker)};
  const {root,dom,requests,setViewer} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const search = get('path-filter');
  search.value = 'remote';
  search.dispatchEvent(new dom.window.Event('input'));
  const before = requests.length;
  get('scanner-review-open').click();
  const toggle = get('scanner-pair-toggle'), left = get('scanner-first'), right = get('scanner-second');
  const output = get('scanner-pair-result');
  const headings = () => [...output.querySelectorAll('th[scope="col"]')].map(cell => cell.textContent);
  assert.equal(toggle.hidden,false);
  assert.equal(toggle.getAttribute('aria-expanded'),'false');
  assert.equal(get('scanner-review-rows').childElementCount,3);
  assert.deepEqual([...left.options].map(option => option.value),['BLE scanner 17','BLE scanner 18','BLE scanner 20']);
  toggle.click();
  assert.ok(get('scanner-review-rows').hidden && !get('scanner-pair').hidden);
  assert.equal(toggle.getAttribute('aria-expanded'),'true');
  assert.deepEqual(headings(),['Reading','BLE scanner 17','BLE scanner 18']);
  assert.ok(left.options[1].disabled && right.options[0].disabled);
  const choose = (control,index) => {
    control.focus();
    control.selectedIndex = index;
    control.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  };
  choose(left,2);
  assert.equal(root.activeElement,left);
  assert.deepEqual(headings(),['Reading','BLE scanner 20','BLE scanner 18']);
  assert.ok(right.options[2].disabled && !right.options[0].disabled);
  assert.match(output.textContent,/Free slots1 of 40 of 4/);
  assert.equal(requests.length,before);
  snapshot.ble.scanner_group = 1;
  snapshot.receiver_paths = pathView(...Array.from({length:16},(_,i) => scanner(i+1)),marker);
  await timers.advance(1);
  assert.equal(root.activeElement,left);
  choose(right,0);
  assert.deepEqual(headings(),['Reading','BLE scanner 20','BLE scanner 17']);
  assert.match(output.textContent,/Received signal-50 dBm-47 dBm/);
  assert.equal(requests.length,before+1);
  toggle.click();
  assert.ok(!get('scanner-review-rows').hidden && get('scanner-pair').hidden);
  toggle.click();
  assert.deepEqual(headings(),['Reading','BLE scanner 20','BLE scanner 17']);
  choose(right,2);
  assert.notEqual(left.value,right.value);
  assert.deepEqual(headings(),['Reading','BLE scanner 20','BLE scanner 17']);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(left.options.length+right.options.length,0);
  assert.equal(output.childElementCount,0);
  assert.ok(toggle.hidden && get('scanner-review').hidden);
});

function liveScannerList(count, group = 1, identified) {
  const marker = {kind:'ble_scanner', scope:'ha', basis:'check', source:null, state:'partial'};
  const rows = Array.from({length:identified ?? count}, (_, i) => ({
    ...marker, source:'BLE scanner ' + (i + 1), state:'no_selected', scanner_type:i === 16 ? 'remote' : 'usb',
  }));
  const ble = {state:'fresh', count:0, scanners:count};
  if (count > 16 && identified === undefined) {
    ble.scanner_group = group;
    ble.scanner_groups = Math.ceil(count / 16);
  } else if (count > 16) {
    ble.scanner_identified = identified;
    ble.scanner_partial_group = group;
  }
  const shown = rows.slice((group - 1) * 16, group * 16);
  if (count > 16 || identified !== undefined) shown.push(marker);
  return {...empty, ble, receiver_paths:pathView(...shown)};
}

for (const [from, to] of [[16, 17], [17, 16]]) {
  test('scanner review keeps the chosen pair across the group boundary ' + from + ' to ' + to, async t => {
    const timers = controlTimers(t);
    let data = liveScannerList(from);
    const {root, dom, requests, setViewer} = mount(t, () => data, {}, false, 'sources');
    const get = id => root.getElementById(id);
    await tick();
    const before = requests.length;
    get('scanner-review-open').click();
    get('scanner-pair-toggle').click();
    const select = get('scanner-first'), review = get('scanner-review'), note = get('scanner-review-change');
    select.focus();
    select.selectedIndex = 15;
    select.dispatchEvent(new dom.window.Event('change'));
    const table = get('scanner-pair-result').querySelector('table');
    const held = table.textContent;
    assert.match(held, /BLE scanner 16BLE scanner 2/);
    data = liveScannerList(to, to > 16 ? 2 : 1);
    await timers.advance(1);
    assert.ok(!review.hidden, 'a valid list changing size does not release the review');
    assert.equal(root.activeElement, select);
    assert.equal(select.value, 'BLE scanner 16');
    assert.equal(note.textContent, 'The live list changed from ' + from + ' to ' + to + ' scanners. Scanner numbers can be reused.');
    const message = note.firstChild;
    data = liveScannerList(from);
    await timers.advance(1);
    assert.equal(note.firstChild, message, 'announce only the first change');
    assert.equal(get('scanner-pair-result').querySelector('table'), table);
    assert.equal(table.textContent, held);
    assert.equal(requests.length, before + 2);
    setViewer({id:'limited', is_admin:false});
    await tick();
    assert.ok(review.hidden && !note.textContent && !select.options.length && !table.isConnected);
  });
}

test('scanner review keeps a filtered result across partial lists without inferring removal', async t => {
  const timers = controlTimers(t);
  let data = liveScannerList(18, 2);
  const {root, dom} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const filter = get('path-filter'), note = get('scanner-review-change'), close = get('scanner-review-close');
  filter.value = 'scanner 17';
  filter.dispatchEvent(new dom.window.Event('input'));
  get('scanner-review-open').click();
  const card = get('scanner-review-rows').firstElementChild;
  assert.match(card.textContent, /BLE scanner 17/);
  for (const partial of [liveScannerList(19, 1, 16), liveScannerList(16, 1, 15), liveScannerList(18, 1)]) {
    data = partial;
    await timers.advance(1);
    assert.equal(root.activeElement, close);
    assert.equal(note.textContent, '');
    assert.equal(get('scanner-review-rows').firstElementChild, card);
  }
  data = liveScannerList(16);
  await timers.advance(1);
  assert.match(note.textContent, /18 to 16 scanners/);
  assert.equal(get('scanner-review-title').textContent, 'Scanner review · Group 2 of 2');
  close.dispatchEvent(new dom.window.KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
  assert.equal(root.activeElement, filter);
  assert.equal(filter.value, 'scanner 17');
  assert.equal(get('path-count').textContent, 'No reports match. Try a different search.');
  assert.ok(!card.isConnected && !note.textContent);
});

test('a review started with an incomplete scanner list keeps its label until the data goes stale', async t => {
  const timers = controlTimers(t);
  let data = liveScannerList(17, 1, 2);
  const {root} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  get('scanner-review-open').click();
  const held = get('scanner-review-rows').querySelector('table');
  assert.ok(held);
  data = liveScannerList(16);
  await timers.advance(1);
  assert.ok(held.isConnected);
  assert.match(get('scanner-review-time').textContent, /Incomplete scanner list/);
  assert.equal(get('scanner-review-change').textContent, '');
  data.ble.state = 'stale';
  await timers.advance(1);
  assert.ok(!held.isConnected && get('scanner-review').hidden);
  assert.equal(get('scanner-review-time').textContent, '');
});

test('a scanner leaving and returning does not relabel or resume a held pair', async t => {
  const timers = controlTimers(t);
  const rows = ['uart','usb','remote'].map((scanner_type,i) => ({kind:'ble_scanner',scope:'ha',basis:'check',
    source:'BLE scanner '+(i+1),scanner_type,state:'reported',selected_age_s:1,selected_dbm:-55-i}));
  const snapshot = {...empty,ble:{state:'fresh',count:3,scanners:3},receiver_paths:pathView(...rows)};
  const {root,dom,requests,setViewer} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const before = requests.length;
  const open = get('scanner-review-open'), notice = get('scanner-review-change');
  open.click();
  get('scanner-pair-toggle').click();
  const first = get('scanner-first');
  first.focus();
  first.selectedIndex = 2;
  first.dispatchEvent(new dom.window.Event('change'));
  const pair = get('scanner-pair-result').querySelector('table');
  assert.match(pair.textContent,/BLE scanner 3BLE scanner 2AdapterRemoteUSB/);
  const held = pair.textContent;
  snapshot.ble.scanners = 2;
  snapshot.receiver_paths = pathView(...rows.slice(0,2));
  await timers.advance(1);
  assert.equal(notice.getAttribute('role'),'status');
  assert.match(notice.textContent,/live list changed.*numbers can be reused/);
  const message = notice.firstChild;
  snapshot.ble.scanners = 3;
  snapshot.receiver_paths = pathView(...rows);
  await timers.advance(1);
  assert.equal(notice.firstChild,message);
  assert.equal(root.activeElement,first);
  assert.equal(get('scanner-pair-result').querySelector('table'),pair);
  assert.equal(pair.textContent,held);
  get('scanner-review-close').click();
  assert.equal(root.activeElement,open);
  assert.equal(notice.textContent,'');
  open.click();
  assert.equal(notice.textContent,'');
  snapshot.receiver_paths = pathView(rows[0],rows[1],{...rows[2],scanner_type:'usb'});
  await timers.advance(1);
  assert.match(notice.textContent,/live list changed/);
  assert.equal(requests.length,before+3);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(notice.textContent,'');
  assert.equal(get('scanner-review-rows').childElementCount,0);
});

test('a new registration revision flags same-type replacements without exposing the marker', async t => {
  const timers = controlTimers(t);
  const a = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',state:'no_selected',scanner_type:'usb'};
  const ble = {state:'fresh',count:0,scanners:1,scanner_revision:'1111111111111111'};
  const snapshot = {...empty,ble,receiver_paths:pathView(a)};
  const {root,requests} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const before = requests.length;
  get('scanner-review-open').click();
  const held = get('scanner-review-rows').firstChild;
  for (const revision of [ble.scanner_revision,undefined,'bad',1234567890123456,'f'.repeat(17)]) {
    snapshot.ble = {...ble,scanner_revision:revision};
    await timers.advance(1);
    assert.equal(get('scanner-review-change').textContent,'');
  }
  snapshot.ble = {...ble,scanner_revision:'2222222222222222'};
  await timers.advance(1);
  assert.match(get('scanner-review-change').textContent,/live list changed/);
  assert.equal(get('scanner-review-rows').firstChild,held);
  assert.doesNotMatch(root.innerHTML,/1111111111111111|2222222222222222/);
  assert.equal(requests.length,before+6);
});

test('a filtered review checks the complete live list, independent of order and search matches', async t => {
  const timers = controlTimers(t);
  const a = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',state:'no_selected',scanner_type:'usb'};
  const b = {...a,source:'BLE scanner 2',scanner_type:'uart'};
  const snapshot = {...empty,ble:{state:'fresh',count:0,scanners:2},receiver_paths:pathView(a,b)};
  const {root,dom} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const filter = get('path-filter'), notice = get('scanner-review-change');
  filter.value = 'USB';
  filter.dispatchEvent(new dom.window.Event('input'));
  get('scanner-review-open').click();
  for (const scanner_type of ['usb',undefined,'unsupported']) {
    snapshot.receiver_paths = pathView(b,{...a,scanner_type});
    await timers.advance(1);
    assert.equal(notice.textContent,'');
  }
  snapshot.receiver_paths = pathView(b,{...a,source:'BLE scanner 4'});
  await timers.advance(1);
  assert.match(notice.textContent,/live list changed/);
  assert.match(get('scanner-review-rows').textContent,/BLE scanner 1/);
  assert.doesNotMatch(get('scanner-review').textContent,/scanner 4/);
  get('scanner-review-close').click();
  assert.equal(filter.value,'USB');
  get('scanner-review-open').click();
  assert.match(get('scanner-review-rows').textContent,/BLE scanner 4/);
  assert.equal(notice.textContent,'');
});

test('scanner rotation and incomplete registrations are not evidence of a list change', async t => {
  const timers = controlTimers(t);
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const scanner = n => ({...marker,source:'BLE scanner '+n,state:'no_selected'});
  const snapshot = {...empty,ble:{state:'fresh',count:0,scanners:18,scanner_group:2,scanner_groups:2},
    receiver_paths:pathView(scanner(17),scanner(18),marker)};
  const {root} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  get('scanner-review-open').click();
  const notice = get('scanner-review-change');
  snapshot.ble.scanner_group = 1;
  snapshot.receiver_paths = pathView(...Array.from({length:16},(_,i) => scanner(i+1)),marker);
  await timers.advance(1);
  assert.equal(notice.textContent,'');
  const full = snapshot.ble;
  snapshot.ble = {state:'fresh',count:0,scanners:20,scanner_identified:17,scanner_partial_group:1};
  await timers.advance(1);
  assert.equal(notice.textContent,'');
  snapshot.ble = {...full,scanners:20};
  await timers.advance(1);
  assert.match(notice.textContent,/live list changed/);
  assert.match(get('scanner-review-title').textContent,/Group 2 of 2/);
});

test('losing every scanner closes the review and a reused number opens with new readings', async t => {
  const timers = controlTimers(t);
  const a = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',state:'no_selected',scanner_type:'usb'};
  const snapshot = {...empty,ble:{state:'fresh',count:0,scanners:1},receiver_paths:pathView(a)};
  const {root} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  get('scanner-review-open').click();
  assert.match(get('scanner-review-rows').textContent,/USB adapter/);
  snapshot.ble = {state:'no_scanner',scanners:0};
  snapshot.receiver_paths = pathView();
  await timers.advance(1);
  assert.equal(root.activeElement,get('coverage-title'));
  assert.ok(get('scanner-review').hidden);
  assert.equal(get('scanner-review-rows').textContent,'');
  snapshot.ble = {state:'fresh',count:0,scanners:1};
  snapshot.receiver_paths = pathView({...a,scanner_type:'uart'});
  await timers.advance(1);
  assert.ok(get('scanner-review').hidden);
  get('scanner-review-open').click();
  assert.equal(get('scanner-review-change').textContent,'');
  assert.match(get('scanner-review-rows').textContent,/UART adapter/);
  assert.doesNotMatch(get('scanner-review-rows').textContent,/USB/);
});

test('a stale scanner list clears both menus and moves keyboard focus out of the review', async t => {
  const timers = controlTimers(t);
  const rows = [1,2,3].map(n => ({kind:'ble_scanner',scope:'ha',basis:'check',
    source:'BLE scanner '+n,state:'no_selected'}));
  const snapshot = {...empty,ble:{state:'fresh',count:0,scanners:3},receiver_paths:pathView(...rows)};
  const {root} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  get('scanner-review-open').click();
  get('scanner-pair-toggle').click();
  get('scanner-second').focus();
  assert.equal(root.activeElement,get('scanner-second'));
  assert.equal(get('scanner-second').options.length,3);
  snapshot.ble.state = 'stale';
  await timers.advance(1);
  assert.equal(root.activeElement,get('coverage-title'));
  assert.ok(get('scanner-review').hidden);
  assert.equal(get('scanner-pair').querySelectorAll('option,table').length,0);
});

test('missing Bluetooth attribution preserves verified scanner settings without a negative match', async t => {
  const timers = controlTimers(t);
  const local = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',
    state:'reported',selected_age_s:2,scanner_type:'uart',scan_state:'scanning',connectable:false};
  const proxy = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 2',
    state:'partial',scanner_type:'remote',scan_state:'connecting',connectable:true,
    connection_slots:3,free_slots:0};
  const snapshot = {...empty,ble:{state:'fresh',count:2,scanners:2},receiver_paths:pathView(local,proxy)};
  const {root,requests} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const open = get('scanner-review-open');
  assert.equal(open.hidden,false);
  assert.match(get('ble-selection').textContent,/couldn’t match/);
  assert.ok(get('scanner-summary').hidden && get('ble-activity-link').hidden);
  assert.equal(get('ble-reported-link').textContent,'View scan activity');
  assert.equal(get('ble-slots-link').textContent,'View connection slots');
  const before = requests.length;
  get('ble-slots-link').click();
  assert.equal(root.activeElement,get('paths-table'));
  open.click();
  const review = get('scanner-review');
  assert.match(review.textContent,/Report chosenYesUnknown/);
  assert.match(review.textContent,/Free slots—0 of 3/);
  assert.doesNotMatch(review.textContent,/Incomplete scanner list/);
  assert.equal(requests.length,before);
  get('scanner-review-close').click();
  snapshot.ble = {state:'partial',scanners:2};
  snapshot.receiver_paths = pathView(...[1,2].map(n => ({kind:'ble_scanner',scope:'ha',
    source:'BLE scanner '+n,state:'partial',basis:'check'})));
  await timers.advance(1);
  assert.equal(open.hidden,false);
  assert.doesNotMatch(get('ble-selection').textContent,/used reports/);
  open.click();
  assert.match(review.textContent,/Report chosenUnknownUnknown/);
  assert.doesNotMatch(review.textContent,/Free slots|Received signal|Report age/);
  for (const patch of [{source:'private'},{source:local.source},{state:'stale'},{scope:'relay'}]) {
    snapshot.receiver_paths = pathView(local,{...proxy,...patch});
    await timers.advance(1);
    assert.ok(open.hidden && review.hidden && get('ble-slots-link').hidden);
  }
  snapshot.ble.state = 'fresh';
  snapshot.receiver_paths = pathView(local,{...proxy,state:'no_selected'});
  await timers.advance(1);
  assert.match(get('ble-selection').textContent,/used reports from 1 of 2/);
});

test('scanner review rejects stale, ambiguous, malformed and unbounded scanner lists', async t => {
  const timers = controlTimers(t);
  const row = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',state:'no_selected'};
  const snapshot = {...empty,ble:{state:'waiting',count:0,scanners:1},receiver_paths:pathView(row)};
  const {root} = mount(t, () => snapshot, {}, false, 'sources');
  await tick();
  const open = root.getElementById('scanner-review-open');
  assert.equal(open.hidden,false);
  for (const patch of [{source:'private'},{source:'BLE scanner 129'},{state:'stale'},{scope:'relay'}]) {
    snapshot.receiver_paths = pathView({...row,...patch});
    await timers.advance(1);
    assert.ok(open.hidden);
  }
  snapshot.receiver_paths = pathView(row);
  snapshot.ble.scanner_group = 1;
  await timers.advance(1);
  assert.ok(open.hidden);
  delete snapshot.ble.scanner_group;
  snapshot.ble.scanners = 17;
  snapshot.receiver_paths = pathView(...Array.from({length:17},(_,i) => ({...row,source:'BLE scanner '+(i+1)})));
  await timers.advance(1);
  assert.ok(open.hidden);
  snapshot.receiver_paths = pathView(row,{...row,source:null,state:'partial'});
  await timers.advance(1);
  assert.equal(open.hidden,false);
  open.click();
  assert.match(root.getElementById('scanner-review').textContent,/Incomplete scanner list/);
});

test('reviewing a filtered scanner group holds only matching reports while live polling continues', async t => {
  const timers = controlTimers(t);
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const scanner = n => ({...marker,source:'BLE scanner '+n,state:'reported',selected_age_s:2,
    scanner_type:'usb',selected_dbm:-61,connectable:true,connection_slots:3,free_slots:1,cached_tx_dbm:0});
  const snapshot = {...empty,ble:{state:'fresh',count:1,scanners:18,scanner_group:2,scanner_groups:2},
    receiver_paths:pathView(scanner(17),scanner(18),marker)};
  const {root,dom,requests} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const search = get('path-filter'), start = get('scanner-review-open');
  const review = get('scanner-review'), back = get('scanner-review-close');
  const type = value => {
    search.value = value;
    search.dispatchEvent(new dom.window.Event('input'));
  };
  type('scanner 1');
  assert.ok(start.hidden);
  type('scanner 17');
  assert.equal(start.hidden,false);
  const before = requests.length;
  start.click();
  assert.equal(requests.length,before);
  assert.ok(get('path-live').hidden && !review.hidden);
  assert.equal(root.activeElement,back);
  assert.match(review.textContent,/Group 2 of 2/);
  assert.match(review.textContent,/BLE scanner 17.*USB adapter.*1 of 3.*2 s.*-61.*0\s*dBm/s);
  assert.doesNotMatch(review.textContent,/scanner 18| ago|just now/);
  const held = review.textContent;
  snapshot.ble.scanner_group = 1;
  snapshot.receiver_paths = pathView(...Array.from({length:16},(_,i) => scanner(i+1)),marker);
  await timers.advance(2);
  assert.equal(requests.length,before+2);
  assert.equal(review.textContent,held);
  assert.equal(root.activeElement,back);
  assert.match(get('ble-group').textContent,/Group 1 of 2/);
  back.dispatchEvent(new dom.window.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  assert.ok(review.hidden && !get('path-live').hidden);
  assert.equal(get('scanner-review-rows').childElementCount,0);
  assert.equal(root.activeElement,search);
  assert.equal(search.value,'scanner 17');
  assert.match(get('path-count').textContent,/next scanner group/);
  type('');
  start.click();
  assert.equal(get('scanner-review-rows').childElementCount,16);
  back.click();
  assert.equal(root.activeElement,start);
  assert.equal(requests.length,before+2);
});

test('scanner review clears on live shortcuts, loss of a group, navigation and access changes', async t => {
  const timers = controlTimers(t);
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const row = {...marker,source:'BLE scanner 17',state:'reported',scan_state:'scanning',selected_age_s:3};
  const ble = {state:'fresh',count:1,scanners:17,scanner_group:2,scanner_groups:2};
  const snapshot = {...empty,ble,receiver_paths:pathView(row,marker)};
  const {root,setViewer,setHidden} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const start = () => {
    get('scanner-review-open').click();
    assert.match(get('scanner-review').textContent,/BLE scanner 17/);
  };
  const cleared = () => {
    assert.ok(get('scanner-review').hidden && !get('path-live').hidden);
    assert.doesNotMatch(get('scanner-review').textContent,/BLE scanner 17|Group 2/);
  };
  start();
  get('ble-group-link').click();
  cleared();
  assert.equal(root.activeElement,get('paths-table'));
  start();
  get('tab-overview').click();
  cleared();
  get('tab-sources').click();
  start();
  snapshot.ble = {...ble,state:'stale'};
  await timers.advance(1);
  cleared();
  assert.equal(root.activeElement,get('coverage-title'));
  assert.ok(get('scanner-review-open').hidden);
  snapshot.ble = ble;
  await timers.advance(1);
  start();
  setHidden(true);
  cleared();
  setHidden(false);
  await tick();
  start();
  setViewer({id:'limited',is_admin:false});
  await tick();
  cleared();
});

test('scanner number changes are announced once per list without disturbing a live search', async t => {
  const timers = controlTimers(t);
  const data = liveScannerList(2);
  data.ble.scanner_revision = '1111111111111111';
  const { root, dom, requests, setViewer } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const field = get('path-filter');
  const search = text => {
    field.value = text;
    field.dispatchEvent(new dom.window.Event('input'));
  };
  field.focus();
  search('scanner 1');
  field.setSelectionRange(3, 5);
  data.ble.scanner_revision = '2222222222222222';
  await timers.advance(1);
  const note = get('scanner-search-change'), dismiss = get('scanner-search-dismiss');
  assert.match(note?.textContent ?? '', /Scanner 1 may now/);
  assert.equal(note.getAttribute('role'), 'status');
  assert.equal(note.getAttribute('aria-atomic'), 'true');
  for (const control of [field, get('paths-table'), get('scanner-review-open')]) {
    assert.ok(control.getAttribute('aria-describedby').split(' ').includes(note.id));
  }
  assert.equal(root.activeElement, field);
  assert.deepEqual([field.selectionStart, field.selectionEnd], [3, 5]);
  assert.equal(get('path-count').textContent, '1 of 2 reports');
  assert.equal(get('path-clear').getAttribute('aria-label'), 'Clear filter');
  assert.equal(get('path-clear').textContent, 'Clear filter');
  assert.equal(get('scanner-review-open').nextElementSibling, get('path-clear'));
  assert.doesNotMatch(get('path-live').textContent, /1111111111111111|2222222222222222/);
  const message = note.firstChild;
  search('BLE scanner 1 USB');
  dismiss.focus();
  await timers.advance(1);
  assert.equal(note.firstChild, message);
  assert.equal(root.activeElement, dismiss);
  get('scanner-review-open').click();
  assert.match(get('scanner-review-time').textContent, /Scanner 1 may now/);
  assert.equal(get('scanner-review-change').textContent, '');
  get('scanner-review-close').click();
  dismiss.click();
  assert.equal(root.activeElement, field);
  assert.equal(field.value, 'BLE scanner 1 USB');
  assert.equal(note.textContent, '');
  assert.ok(dismiss.hidden);
  await timers.advance(1);
  assert.equal(note.textContent, '');
  data.ble.scanner_revision = '3333333333333333';
  await timers.advance(1);
  assert.match(note.textContent, /Scanner 1 may now/);
  search('scanner 2');
  assert.equal(note.textContent, '');
  data.ble.scanner_revision = '4444444444444444';
  await timers.advance(1);
  assert.match(note.textContent, /Scanner 2 may now/);
  assert.equal(requests.length, 6);
  setViewer({ id: 'limited', is_admin: false });
  await tick();
  assert.equal(note.textContent, '');
  assert.ok(dismiss.hidden);
  assert.equal(field.value, '');
});

test('scanner number changes survive a shortcut and require more than rotation or partial lists', async t => {
  const timers = controlTimers(t);
  let data = liveScannerList(18, 2);
  Object.assign(data.receiver_paths.rows[1], {
    state: 'reported', selected_age_s: 2, selected_dbm: -55, cached_tx_dbm: 0,
  });
  data.ble.count = 1;
  data.ble.scanner_revision = '1111111111111111';
  const { root, dom } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const field = get('path-filter'), note = get('scanner-search-change');
  field.value = 'scanner 17';
  field.dispatchEvent(new dom.window.Event('input'));
  get('ble-tx-link').click();
  assert.equal(field.value, '');
  data = liveScannerList(18, 1);
  data.ble.scanner_revision = '2222222222222222';
  await timers.advance(1);
  assert.equal(note.textContent, '');
  data = liveScannerList(18, 1);
  await timers.advance(1);
  get('path-restore').click();
  assert.equal(field.value, 'scanner 17');
  assert.match(note.textContent, /Scanner 17 may now/);
  get('scanner-search-dismiss').click();
  data = liveScannerList(18, 2);
  data.ble.scanner_revision = '2222222222222222';
  await timers.advance(1);
  assert.equal(note.textContent, '');
  get('scanner-review-open').click();
  for (const snapshot of [liveScannerList(19, 1, 16), liveScannerList(18, 1), liveScannerList(18, 2)]) {
    data = snapshot;
    data.ble.scanner_revision = 'invalid';
    await timers.advance(1);
    assert.equal(note.textContent, '');
  }
  data.receiver_paths.rows[0].scanner_type = 'usb';
  await timers.advance(1);
  assert.match(get('scanner-review-change').textContent, /live list changed/);
  get('scanner-review-close').click();
  assert.match(note.textContent, /Scanner 17 may now/);
  assert.equal(root.activeElement, get('scanner-review-open'));
  get('path-clear').click();
  assert.equal(note.textContent, '');
});

test('scanner number changes use confirmed evidence even when earlier reports lacked a revision', async t => {
  const timers = controlTimers(t);
  const data = liveScannerList(2);
  const { root, dom } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const field = get('path-filter'), note = get('scanner-search-change');
  field.value = 'scanner 1';
  field.dispatchEvent(new dom.window.Event('input'));
  data.receiver_paths.rows.reverse();
  for (const revision of ['legacy', '1111111111111111', undefined]) {
    data.ble.scanner_revision = revision;
    await timers.advance(1);
    assert.equal(note.textContent, '');
  }
  data.ble.scanner_revision = '2222222222222222';
  await timers.advance(1);
  assert.match(note.textContent, /Scanner 1 may now/);
  const dismiss = get('scanner-search-dismiss');
  dismiss.focus();
  data.ble.state = 'stale';
  await timers.advance(1);
  assert.equal(note.textContent, '');
  assert.equal(root.activeElement, field);
  data.ble.state = 'fresh';
  await timers.advance(1);
  assert.match(note.textContent, /Scanner 1 may now/);
  dismiss.click();
  data.ble.scanner_revision = undefined;
  data.receiver_paths.rows[1].source = 'BLE scanner 3';
  await timers.advance(1);
  assert.match(note.textContent, /Scanner 1 may now/);
  assert.ok(get('paths-table').hidden);
});

test('numbered scanner searches exclude similar relay names without hiding a rotating scanner hint', async t => {
  const timers = controlTimers(t);
  const relay = powerPath('ble-scanner-17-usb', 1);
  const marker = { kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'partial', source: null };
  const scanner = n => ({ ...marker, source: 'BLE scanner ' + n, scanner_type: 'usb',
    state: 'no_selected', selected_count: 0 });
  const snapshot = { ...empty, ble: { state: 'fresh', count: 0, scanners: 17, scanner_group: 2, scanner_groups: 2 },
    receiver_paths: pathView(relay, scanner(17), marker) };
  const { root, requests } = mount(t, () => snapshot, {}, false, 'sources');
  await tick();
  const field = root.getElementById('path-filter');
  const count = root.getElementById('path-count');
  const spectrum = root.querySelector('#path-groups input[value="Spectrum"]');
  const visible = () => [...root.querySelectorAll('#coverage-rows tr:not([hidden])')];
  const search = text => {
    field.value = text;
    field.dispatchEvent(new dom.window.Event('input'));
  };
  field.focus();
  search(relay.source);
  assert.deepEqual(visible().map(row => row.dataset.pathKind), ['rf_power']);
  const queries = ['scanner 1', 'BLE scanner 1', 'Bluetooth scanner 1 USB', 'scanner 1 USB'];
  for (const query of queries) {
    search(query);
    assert.equal(visible().length, 0, query);
    assert.equal(spectrum.getAttribute('aria-label'), 'Spectrum, 0 reports');
    assert.match(count.textContent, /next scanner group/);
  }
  assert.equal(requests.length, 1);
  snapshot.ble.scanner_group = 1;
  snapshot.receiver_paths = pathView(relay, ...Array.from({ length: 16 }, (_, i) => scanner(i + 1)), marker);
  await timers.advance(1);
  assert.equal(root.activeElement, field);
  assert.equal(field.value, 'scanner 1 USB');
  for (const query of queries) {
    search(query);
    assert.deepEqual(visible().map(row => row.dataset.scannerAlias), ['BLE scanner 1'], query);
    assert.equal(count.textContent, '1 of 18 reports');
    assert.equal(spectrum.getAttribute('aria-label'), 'Spectrum, 0 reports');
  }
  assert.equal(requests.length, 2);
});

test('numbered scanner searches follow the exact alias across rotating reports', async t => {
  const timers = controlTimers(t);
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const scanner = n => ({...marker,source:'BLE scanner '+n,state:'reported',selected_age_s:2,
    scanner_type:n === 1 ? 'usb' : 'remote',selected_dbm:-61,connectable:true,connection_slots:3,free_slots:1});
  const first = Array.from({length:16},(_,i) => scanner(i+1));
  const snapshot = {...empty,ble:{state:'fresh',count:1,scanners:18,scanner_group:2,scanner_groups:2},
    receiver_paths:pathView(scanner(17),scanner(18),marker)};
  const {root,dom,requests,setViewer} = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const search = get('path-filter');
  const status = get('path-count');
  const visible = () => [...get('coverage-rows').children].filter(row => !row.hidden);
  const type = value => {
    search.value = value;
    search.dispatchEvent(new dom.window.Event('input'));
  };
  await tick();
  get('tab-sources').click();
  search.focus();
  const before = requests.length;
  type('scanner 1');
  assert.equal(visible().length,0);
  assert.match(status.textContent,/next scanner group/);
  assert.equal(requests.length,before);
  snapshot.ble.scanner_group = 1;
  snapshot.receiver_paths = pathView(...first,marker);
  await timers.advance(1);
  assert.equal(root.activeElement,search);
  assert.equal(search.value,'scanner 1');
  assert.equal(visible().length,1);
  assert.match(visible()[0].textContent,/USB adapter/);
  assert.match(get('paths-note').textContent,/Bluetooth · Group 1 of 2/);
  assert.doesNotMatch(status.textContent,/next scanner group/);
  for (const query of ['BLE scanner 1','  Bluetooth   scanner  1 USB','scanner 1 -61']) {
    type(query);
    assert.equal(visible().length,1);
    assert.match(visible()[0].textContent,/USB adapter/);
  }
  type('scanner 1 remote');
  assert.equal(visible().length,0);
  assert.doesNotMatch(status.textContent,/next scanner group/);
  type('scanner 1');
  get('paths-table').focus();
  snapshot.ble.scanner_group = 2;
  snapshot.receiver_paths = pathView(scanner(17),scanner(18),marker);
  await timers.advance(1);
  assert.equal(root.activeElement,search);
  assert.match(status.textContent,/next scanner group/);
  type('scanner 129');
  assert.doesNotMatch(status.textContent,/next scanner group/);
  type('scanner 1');
  snapshot.ble = {state:'fresh',count:1,scanners:18,scanner_identified:2,scanner_partial_group:1};
  await timers.advance(1);
  assert.doesNotMatch(status.textContent,/next scanner group/);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(search.value,'');
  assert.equal(status.textContent,'');
});

test('partial Bluetooth groups distinguish unavailable scanners from the current page', async t => {
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const row = {...marker,source:'BLE scanner 17',state:'reported',selected_age_s:2,scan_state:'scanning'};
  const ble = {state:'fresh',count:1,scanners:18,scanner_identified:17,scanner_partial_group:2};
  const snapshot = {...empty,ble,receiver_paths:pathView(row,marker)};
  const {root,requests} = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const refresh = async changes => {
    snapshot.ble = {...ble,...changes};
    get('refresh').click();
    await tick();
  };
  await tick();
  get('ble-count-link').click();
  assert.equal(get('ble-selection').textContent,'Details available for 17 of 18 scanners');
  assert.match(get('ble-group').textContent,/Showing 1 in group 2 of 2/);
  assert.ok(get('scanner-summary').hidden);
  assert.match(get('coverage-rows').textContent,/Partial check/);
  const link = get('ble-group-link');
  assert.equal(link.textContent,'View scanner details');
  const before = requests.length;
  link.click();
  assert.equal(requests.length,before);
  assert.equal(root.activeElement,get('paths-table'));
  for (const changes of [{scanner_identified:18},{scanner_identified:'17'},{scanner_group:2},
    {scanner_partial_group:1},{scanner_partial_group:3},{scanner_identified:0}]) {
    await refresh(changes);
    assert.ok(link.hidden);
    assert.equal(get('ble-selection').textContent,'Scanner check incomplete');
  }
  await refresh({scanner_identified:1,scanner_partial_group:1});
  assert.equal(get('ble-group').textContent,'Details available for 1 of 18 scanners.');
  await refresh({scanner_identified:undefined,scanner_partial_group:undefined,scanners:17,scanner_group:2,scanner_groups:2});
  assert.equal(link.textContent,'View this group');
  assert.doesNotMatch(get('coverage-rows').textContent,/Partial check/);
});

test('Bluetooth groups show only current scanners and never extrapolate totals', async t => {
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const row = {...marker,source:'BLE scanner 17',state:'reported',scan_state:'scanning',connectable:true};
  const ble = {state:'fresh',count:1,scanners:17,scanner_group:2,scanner_groups:2};
  const snapshot = {...empty,ble,receiver_paths:pathView(row,marker)};
  const {root,requests} = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const refresh = async (changes,...rows) => {
    snapshot.ble = {...ble,...changes};
    snapshot.receiver_paths = pathView(...rows);
    get('refresh').click();
    await tick();
  };
  await tick();
  assert.equal(get('ble-selection').textContent,'Showing 1 of 17 scanners');
  get('ble-count-link').click();
  const link = get('ble-group-link');
  assert.match(get('ble-group').textContent,/Group 2 of 2/);
  assert.ok(get('scanner-summary').hidden);
  assert.equal(link.hidden,false);
  const before = requests.length;
  link.click();
  assert.equal(requests.length,before);
  assert.equal(root.activeElement,get('paths-table'));
  assert.match(get('coverage-rows').textContent,/BLE scanner 17.*Group 2 of 2/s);
  const first = Array.from({length:16},(_,i) => ({...row,source:'BLE scanner '+(i+1)}));
  await refresh({scanner_group:1},...first,marker);
  assert.equal(get('ble-selection').textContent,'Showing 16 of 17 scanners');
  assert.ok(get('scanner-summary').hidden);
  await refresh({scanner_group:1},...Array(16).fill(row),marker);
  assert.ok(link.hidden);
  await refresh({},row);
  assert.ok(link.hidden);
  await refresh({scanner_groups:3},row,marker);
  assert.ok(link.hidden);
  await refresh({},row,marker);
  assert.equal(link.hidden,false);
  await refresh({state:'stale'},row,marker);
  assert.ok(link.hidden);
  assert.equal(get('ble-group').textContent,'');
});

test('Bluetooth diagnostic shortcuts follow the displayed group and clear when its evidence disappears', async t => {
  const timers = controlTimers(t);
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const proxy = {...marker,source:'BLE scanner 17',state:'reported',scan_state:'scanning',
    connectable:true,connection_slots:3,free_slots:2};
  const usb = {...proxy,source:'BLE scanner 18',state:'partial',scan_state:'connecting',free_slots:0};
  const ble = {state:'fresh',count:3,scanners:18,scanner_group:2,scanner_groups:2};
  const snapshot = {...empty,ble,receiver_paths:pathView(proxy,usb,marker)};
  const {root,requests,setViewer,dom} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const activity = get('ble-reported-link'), slots = get('ble-slots-link');
  await tick();
  assert.equal(get('ble-reporting').textContent,'Reporting in this group');
  assert.equal(activity.getAttribute('aria-label'),'Activity reported by 2 of 2 scanners in group 2 of 2');
  assert.equal(slots.getAttribute('aria-label'),'Connection slots reported by 2 of 2 scanners in group 2 of 2');
  assert.ok(!slots.hidden && !activity.hidden && get('scanner-summary').hidden);
  assert.ok(get('ble-activity-link').hidden);
  assert.doesNotMatch(get('overview-ble').textContent,/scanning at last check/);
  const destinations = [];
  for (const row of get('coverage-rows').children) row.scrollIntoView = () => destinations.push(row);
  const search = get('path-filter');
  search.value = 'scanner 4';
  search.dispatchEvent(new dom.window.Event('input'));
  const before = requests.length;
  activity.click();
  assert.equal(root.activeElement,get('paths-table'));
  assert.match(destinations.at(-1).textContent,/BLE scanner 18.*Paused while connecting/);
  assert.ok(!get('path-restore').hidden);
  slots.click();
  assert.match(destinations.at(-1).textContent,/BLE scanner 17.*Free slots at last check 2 of 3/);
  assert.equal(requests.length,before);
  slots.focus();
  snapshot.ble = {...ble,scanner_group:1};
  snapshot.receiver_paths = pathView(...Array.from({length:16},(_,i) =>
    ({...proxy,source:'BLE scanner '+(i+1),scan_state:undefined,free_slots:i ? -1 : 0})),marker);
  await timers.advance(1);
  assert.equal(root.activeElement,slots);
  assert.ok(activity.hidden && !activity.hasAttribute('aria-label'));
  assert.equal(slots.getAttribute('aria-label'),'Connection slots reported by 1 of 16 scanners in group 1 of 2');
  snapshot.ble = {...ble,scanners:32,scanner_group:2};
  await timers.advance(1);
  assert.equal(slots.getAttribute('aria-label'),'Connection slots reported by 1 of 16 scanners in group 2 of 2');
  snapshot.ble = {state:'fresh',count:3,scanners:18,scanner_identified:17,scanner_partial_group:2};
  snapshot.receiver_paths = pathView(usb,marker);
  await timers.advance(1);
  assert.equal(slots.getAttribute('aria-label'),'Connection slots reported by 1 scanner in group 2 of 2');
  assert.deepEqual([...activity.children].map(node => node.textContent),['Activity','1 of 1']);
  assert.ok(get('scanner-summary').hidden);
  snapshot.receiver_paths = pathView(usb,usb,marker);
  await timers.advance(1);
  assert.equal(root.activeElement,get('ble-title'));
  assert.ok(slots.hidden && activity.hidden && get('ble-reporting').hidden);
  snapshot.receiver_paths = pathView(usb,marker);
  await timers.advance(1);
  assert.equal(activity.hidden,false);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(slots.hidden && activity.hidden && get('ble-reporting').hidden);
  assert.ok(!slots.hasAttribute('aria-label') && !activity.hasAttribute('aria-label'));
});

test('an incomplete scanner list can open individual diagnostics without assuming a total', async t => {
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const row = {...marker,source:'BLE scanner 1',scan_state:'connecting',connectable:true,
    connection_slots:2,free_slots:1};
  const snapshot = {...empty,ble:{state:'fresh',count:2,scanners:3},receiver_paths:pathView(row,marker)};
  const {root,requests} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const activity = get('ble-reported-link'), slots = get('ble-slots-link');
  assert.equal(get('ble-selection').textContent,'Scanner check incomplete');
  assert.equal(get('ble-reporting').textContent,'Available scanner reports');
  assert.equal(activity.textContent,'View scan activity');
  snapshot.ble.scanners = 129;
  get('refresh').click();
  await tick();
  assert.equal(activity.textContent,'View scan activity');
  assert.equal(slots.textContent,'View connection slots');
  assert.ok(!slots.hidden && !activity.hidden && get('scanner-summary').hidden);
  assert.ok(!slots.hasAttribute('aria-label') && !activity.hasAttribute('aria-label'));
  const before = requests.length;
  for (const link of [activity,slots]) {
    link.click();
    assert.equal(root.activeElement,get('paths-table'));
  }
  assert.equal(requests.length,before);
  assert.match(root.querySelector('[data-scanner-activity][data-scanner-slots]').textContent,/Paused while connecting.*1 of 2/);
  for (const rows of [[row,row,marker],[row,marker,marker],[{...row,source:'unknown'},marker],
    [{...row,state:'stale'},marker],[row,{...marker,state:'unsupported'}], [row]]) {
    snapshot.receiver_paths = pathView(...rows);
    get('refresh').click();
    await tick();
    assert.ok(slots.hidden && activity.hidden && get('ble-reporting').hidden);
  }
});

test('mixed Bluetooth reporting opens only known activity and slot readings without fleet totals', async t => {
  const timers = controlTimers(t);
  const remote = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',state:'reported',
    scanner_type:'remote',scan_state:'scanning',connectable:true,connection_slots:3,free_slots:2};
  const usb = {...remote,source:'BLE scanner 2',state:'no_selected',scanner_type:'usb',
    scan_state:'connecting',free_slots:0};
  const legacy = {...usb,source:'BLE scanner 3',scan_state:undefined,connectable:undefined};
  const snapshot = {...empty,ble:{state:'fresh',count:1,scanners:3},receiver_paths:pathView(remote,usb,legacy)};
  const {root,requests,setViewer,dom} = mount(t, () => snapshot, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const activity = get('ble-reported-link'), slots = get('ble-slots-link');
  assert.ok(!get('ble-reporting').hidden);
  assert.equal(activity.getAttribute('aria-label'),'Activity reported by 2 of 3 scanners');
  assert.equal(slots.getAttribute('aria-label'),'Connection slots reported by 2 of 3 scanners');
  assert.deepEqual([...activity.children].map(node => node.textContent),['Activity','2 of 3']);
  assert.deepEqual([...slots.children].map(node => node.textContent),['Connection slots','2 of 3']);
  assert.ok(!activity.hidden && !slots.hidden && get('scanner-summary').hidden);
  assert.ok(get('ble-activity-link').hidden);
  assert.doesNotMatch(get('overview-ble').textContent,/None scanning|scanning at last check/);
  const destinations = [];
  for (const row of get('coverage-rows').children) row.scrollIntoView = () => destinations.push(row);
  const search = get('path-filter');
  search.value = 'scanner 3';
  search.dispatchEvent(new dom.window.Event('input'));
  const before = requests.length;
  activity.click();
  assert.equal(root.activeElement,get('paths-table'));
  assert.match(destinations.at(-1).textContent,/BLE scanner 2.*Paused while connecting/);
  assert.ok(!get('path-restore').hidden);
  slots.click();
  assert.match(destinations.at(-1).textContent,/BLE scanner 1.*Free slots at last check 2 of 3/);
  assert.equal(requests.length,before);
  assert.equal(get('coverage-rows').children[2].dataset.scannerSlots,undefined);
  activity.focus();
  legacy.scan_state = 'scanning';
  await timers.advance(1);
  assert.ok(activity.hidden && !get('ble-activity').hidden);
  assert.equal(root.activeElement,get('ble-title'));
  assert.equal(activity.textContent,'');
  legacy.connectable = false;
  slots.focus();
  await timers.advance(1);
  assert.equal(root.activeElement,slots);
  assert.ok(get('ble-reporting').hidden);
  assert.equal(slots.textContent,'View connection slots');
  assert.ok(!slots.hasAttribute('aria-label') && !slots.hasAttribute('data-coverage'));
  delete legacy.connectable;
  delete legacy.scan_state;
  slots.focus();
  for (const extra of [{state:'partial'},{state:'stale'},{source:usb.source}]) {
    snapshot.receiver_paths = pathView(remote,usb,{...legacy,...extra});
    await timers.advance(1);
    assert.ok(slots.hidden && activity.hidden);
    assert.equal(root.activeElement,get('ble-title'));
  }
  snapshot.receiver_paths = pathView(remote,{...usb,scan_state:'unknown'},legacy);
  await timers.advance(1);
  assert.equal(activity.getAttribute('aria-label'),'Activity reported by 1 of 3 scanners');
  assert.equal(root.querySelectorAll('[data-scanner-activity]').length,1);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(slots.hidden && activity.hidden);
  assert.equal(activity.textContent,'');
  assert.doesNotMatch(slots.textContent,/of 3/);
  assert.ok(get('ble-reporting').hidden);
  assert.ok(!slots.hasAttribute('aria-label') && !activity.hasAttribute('aria-label'));
});

test('Bluetooth unmatched reports cover the minute across rotation without counting off-page scanners', async t => {
  const timers = controlTimers(t);
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const row = {...marker,source:'BLE scanner 17',state:'reported',selected_age_s:2,
    selected_count:1,selected_signal_count:1,selected_dbm:-55};
  const idle = i => ({...marker,source:'BLE scanner '+i,state:'no_selected',selected_count:0,selected_signal_count:0});
  const ble = {state:'fresh',count:5,signal_count:4,scanners:17,scanner_revision:'0123456789abcdef',
    scanner_group:2,scanner_groups:2,unmatched_count:2,unmatched_signal_count:1};
  const snapshot = {...empty,ble,receiver_paths:pathView(row,marker)};
  const {root,requests,setViewer} = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  await tick();
  assert.match(get('overview-ble').textContent,/Showing 1 of 17 scanners.*No matching scanner for 2 reports/);
  const before = requests.length;
  get('ble-count-link').click();
  const note = get('ble-unmatched');
  assert.equal(note.hidden,false);
  assert.equal(get('ble-unmatched-count').textContent,'2 of 5');
  assert.match(note.textContent,/1 included signal strength.*disconnects/);
  assert.ok(get('ble-signal-gap-link').hidden);
  assert.equal(requests.length,before);
  get('scanner-review-open').click();
  snapshot.ble = {...ble,scanner_group:1};
  snapshot.receiver_paths = pathView({...row,source:'BLE scanner 1',selected_count:2,selected_signal_count:2},
    ...Array.from({length:15},(_,i)=>idle(i+2)),marker);
  await timers.advance(1);
  assert.ok(!note.hidden && !get('scanner-review').hidden);
  assert.equal(get('ble-unmatched-count').textContent,'2 of 5');
  assert.equal(get('scanner-review-change').textContent,'');
  assert.match(get('scanner-review-rows').textContent,/BLE scanner 17/);
  snapshot.ble = {...snapshot.ble,count:4,signal_count:3,unmatched_count:1,unmatched_signal_count:0};
  await timers.advance(1);
  assert.match(get('overview-ble').textContent,/No matching scanner for 1 report$/);
  assert.equal(get('ble-unmatched-count').textContent,'1 of 4');
  assert.match(note.textContent,/No signal reading/);
  snapshot.ble = {...snapshot.ble,count:3,unmatched_count:undefined,unmatched_signal_count:undefined};
  await timers.advance(1);
  assert.ok(note.hidden);
  assert.equal(get('ble-unmatched-count').textContent+get('ble-unmatched-note').textContent,'');
  assert.doesNotMatch(get('overview-ble').textContent,/No matching scanner/);
  snapshot.ble = ble;
  snapshot.receiver_paths = pathView(row,marker);
  await timers.advance(1);
  assert.equal(note.hidden,false);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(note.hidden);
  assert.equal(get('ble-unmatched-count').textContent+get('ble-unmatched-note').textContent,'');
  assert.doesNotMatch(get('overview-ble').textContent,/No matching scanner/);
});

test('Bluetooth unmatched reports need consistent totals and a complete current scanner list', async t => {
  const timers = controlTimers(t);
  const scanner = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',
    state:'no_selected',selected_count:0,selected_signal_count:0};
  const ble = {state:'fresh',scanners:1,count:3,signal_count:3,unmatched_count:3,unmatched_signal_count:3,
    scanner_revision:'0123456789abcdef'};
  const snapshot = {...empty,ble,receiver_paths:pathView(scanner)};
  const {root} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const note = get('ble-unmatched');
  await tick();
  assert.equal(note.hidden,false);
  assert.match(note.textContent,/All 3 included signal strength/);
  assert.doesNotMatch(get('overview-ble').textContent,/0 of 1 scanner/);
  const expectHidden = async () => {
    await timers.advance(1);
    assert.ok(note.hidden);
    assert.equal(get('ble-unmatched-count').textContent+get('ble-unmatched-note').textContent,'');
    assert.doesNotMatch(get('overview-ble').textContent,/No matching scanner|private/);
  };
  for (const change of [{state:'stale'},{state:'partial'},{window_reset:true},{scanner_revision:undefined},
    {scanners:2},{signal_count:2},{unmatched_count:2,unmatched_signal_count:2},
    ...[null,undefined,true,0,-1,'private',1.5,4].flatMap(n=>[{unmatched_count:n},{unmatched_signal_count:n}])]) {
    snapshot.ble = {...ble,...change};
    await expectHidden();
  }
  snapshot.ble = ble;
  snapshot.receiver_paths = pathView({...scanner,state:'reported',selected_age_s:1,selected_count:1,selected_dbm:-45,selected_signal_count:1});
  await expectHidden();
  snapshot.receiver_paths = pathView(scanner,{...scanner,source:null,state:'partial'});
  await expectHidden();
  snapshot.receiver_paths = pathView({...scanner,state:'partial',selected_count:undefined,selected_signal_count:undefined});
  await timers.advance(1);
  assert.equal(note.hidden,false);
  assert.equal(get('ble-unmatched-count').textContent,'3 of 3');
  assert.doesNotMatch(get('overview-ble').textContent,/couldn’t match/);
  snapshot.receiver_paths = pathView({...scanner,state:'reported',selected_age_s:1,
    selected_count:undefined,selected_signal_count:undefined});
  snapshot.ble = {...ble,unmatched_count:2,unmatched_signal_count:1};
  await expectHidden();
  snapshot.ble = {...ble,unmatched_count:2,unmatched_signal_count:2,signal_count:2};
  await timers.advance(1);
  assert.equal(note.hidden,false);
  assert.match(note.textContent,/Both included signal strength/);
});

test('Bluetooth scanner signal coverage opens a matching report and stays frozen in a comparison', async t => {
  const timers = controlTimers(t);
  const a = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',
    state:'reported',selected_age_s:2,selected_count:3,selected_signal_count:2};
  const b = {...a,source:'BLE scanner 2',selected_count:2,selected_signal_count:1,selected_dbm:-55};
  const snapshot = {...empty,ble:{state:'fresh',count:5,signal_count:3,scanners:2},receiver_paths:pathView(a,b)};
  const {root,dom,requests,setViewer} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const link = get('ble-signal-gap-link'), search = get('path-filter');
  const rows = [...get('coverage-rows').children], destinations = [];
  for (const row of rows) row.scrollIntoView = () => destinations.push(row);
  assert.match(rows[0].textContent,/Reports chosen in the last minute 3.*With signal strength 2.*Missing from latest report/s);
  assert.doesNotMatch(rows[0].textContent,/dBm/);
  assert.match(rows[1].textContent,/With signal strength 1.*Received signal -55 dBm/s);
  assert.equal(link.hidden,false);
  const before = requests.length;
  const find = value => {
    search.value = value;
    search.dispatchEvent(new dom.window.Event('input'));
  };
  find('-55 dBm');
  link.click();
  assert.equal(root.activeElement,get('paths-table'));
  assert.equal(destinations.at(-1),rows[1]);
  assert.equal(search.value,'-55 dBm');
  find('scanner 3');
  link.click();
  assert.equal(destinations.at(-1),rows[0]);
  assert.equal(search.value,'');
  get('path-restore').click();
  assert.equal(search.value,'scanner 3');
  find('');
  get('scanner-review-open').click();
  assert.equal(requests.length,before);
  const held = () => get('scanner-review-rows').textContent;
  assert.match(held(),/Reports chosen32With signal strength21/);
  assert.match(held(),/Received signal—-55 dBm/);
  a.selected_dbm = -66;
  a.selected_signal_count = 3;
  snapshot.ble.signal_count = 4;
  await timers.advance(1);
  assert.match(held(),/With signal strength21/);
  get('scanner-review-close').click();
  assert.match(get('coverage-rows').textContent,/With signal strength 3.*Received signal -66 dBm/s);
  link.focus();
  b.selected_signal_count = 2;
  snapshot.ble.signal_count = 5;
  await timers.advance(1);
  assert.ok(link.hidden);
  assert.equal(root.activeElement,get('ble-title'));
  get('scanner-review-open').click();
  assert.match(held(),/With signal strength32/);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(held()+get('coverage-rows').textContent,'');
  assert.ok(link.hidden);
});

test('Bluetooth earlier signal has its own age and never satisfies a latest signal search', async t => {
  const timers = controlTimers(t);
  const a = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',
    state:'reported',selected_age_s:2,selected_count:3,selected_signal_count:2,
    earlier_signal_dbm:-81,earlier_signal_age_s:13,cached_tx_dbm:0};
  const b = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 2',
    state:'reported',selected_age_s:4,selected_count:1,selected_signal_count:1,selected_dbm:-55};
  const snapshot = {...empty,ble:{state:'fresh',count:4,signal_count:3,scanners:2},receiver_paths:pathView(a,b)};
  const {root,dom,requests,setViewer} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const details = () => get('coverage-rows').querySelector('.scanner-details');
  assert.match(details().textContent,/Report received 2 s ago.*Missing from latest report.*Device TX power 0 dBm.*Earlier signal -81 dBm.*13 s ago/s);
  assert.match(details().textContent,/different device/);
  const field = get('path-filter');
  const find = value => {
    field.value = value;
    field.dispatchEvent(new dom.window.Event('input'));
    return [...get('coverage-rows').querySelectorAll('tr:not([hidden])')].map(row => row.dataset.scannerAlias);
  };
  for (const query of ['< -70 dBm', '-81 dBm', '13 s ago']) assert.deepEqual(find(query), [], query);
  assert.deepEqual(find('>= -60 dBm'), ['BLE scanner 2']);
  assert.deepEqual(find('earlier signal'), ['BLE scanner 1']);
  get('scanner-review-open').click();
  const held = get('scanner-review-rows');
  assert.match(held.textContent.replaceAll('\u00a0',' '),/Earlier signal -81 dBm.*13 s at capture/s);
  assert.doesNotMatch(held.textContent,/ago/);
  get('scanner-review-close').click();
  find('');
  get('scanner-review-open').click();
  const readings = () => Object.fromEntries([...held.querySelectorAll('tbody tr')].map(row =>
    [row.cells[0].textContent,[...row.cells].slice(1).map(cell => cell.textContent)]));
  assert.deepEqual(readings()['Received signal'], ['—','-55 dBm']);
  assert.deepEqual(readings()['Device TX power'], ['0 dBm','—']);
  assert.deepEqual(readings()['Earlier signal'], ['-81 dBm','—']);
  assert.deepEqual(readings()['Earlier report age'], ['13 s','—']);
  assert.equal(requests.length,1);
  a.selected_dbm = -44;
  await timers.advance(1);
  assert.deepEqual(readings()['Earlier signal'], ['-81 dBm','—']);
  get('scanner-review-close').click();
  assert.doesNotMatch(details().textContent,/Earlier signal|-81 dBm/);
  assert.match(details().textContent,/Received signal -44 dBm/);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(held.textContent+get('coverage-rows').textContent,'');
});

test('Bluetooth earlier signal requires a coherent pair and a complete registration group', async t => {
  const timers = controlTimers(t);
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const row = {...marker,source:'BLE scanner 17',state:'reported',selected_age_s:1,
    selected_count:2,selected_signal_count:1,earlier_signal_dbm:-63,earlier_signal_age_s:60};
  const ble = {state:'fresh',count:4,signal_count:2,scanners:17,scanner_group:2,scanner_groups:2};
  const snapshot = {...empty,ble,receiver_paths:pathView(row,marker)};
  const {root} = mount(t, () => snapshot, {}, false, 'sources');
  await tick();
  const details = () => root.getElementById('coverage-rows').textContent;
  assert.match(details(),/Earlier signal -63 dBm/);
  for (const change of [{selected_dbm:0},{selected_dbm:-42},{selected_signal_count:0},{selected_count:1},
    ...[undefined,null,true,0,-127,127,'private'].map(earlier_signal_dbm=>({earlier_signal_dbm})),
    ...[undefined,null,true,1,0,60.1,'12'].map(earlier_signal_age_s=>({earlier_signal_age_s}))]) {
    snapshot.receiver_paths = pathView({...row,...change},marker);
    await timers.advance(1);
    assert.doesNotMatch(details(), /Earlier signal|private/);
  }
  snapshot.receiver_paths = pathView(row,marker);
  snapshot.ble = {...ble,state:'partial'};
  await timers.advance(1);
  assert.doesNotMatch(details(), /Earlier signal/);
});

test('Bluetooth scanner signal counts require coherent reports in the current group', async t => {
  const timers = controlTimers(t);
  const row = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 17',
    state:'reported',selected_age_s:60,selected_count:2,selected_signal_count:0};
  const marker = {kind:'ble_scanner',scope:'ha',basis:'check',state:'partial',source:null};
  const ble = {state:'fresh',count:4,signal_count:2,scanners:17,scanner_group:2,scanner_groups:2};
  const snapshot = {...empty,ble,receiver_paths:pathView(row,marker)};
  const {root} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const link = get('ble-signal-gap-link'), rows = get('coverage-rows');
  assert.equal(link.hidden,false);
  assert.match(rows.textContent,/With signal strength 0/);
  for (const change of [{selected_age_s:61},{selected_count:undefined},{state:'partial'},
    {selected_dbm:-42},{state:'no_selected',selected_count:0,selected_signal_count:1},
    ...[undefined,true,-1,2,3,'private',1.5].map(selected_signal_count=>({selected_signal_count}))]) {
    snapshot.receiver_paths = pathView({...row,...change},marker);
    await timers.advance(1);
    assert.ok(link.hidden);
    assert.doesNotMatch(rows.textContent,/With signal strength|private/);
  }
  snapshot.receiver_paths = pathView({...row,selected_signal_count:2,selected_dbm:-42},marker);
  await timers.advance(1);
  assert.ok(link.hidden);
  assert.match(rows.textContent,/With signal strength 2/);
  snapshot.receiver_paths = pathView(row,marker);
  for (const change of [{window_reset:true},{state:'stale'},{state:'partial'},{scanner_group:1},
    {signal_count:3},{signal_count:undefined},{signal_count:'private'},
    {scanner_group:undefined,scanner_groups:undefined,scanner_identified:1,scanner_partial_group:1}]) {
    snapshot.ble = {...ble,...change};
    await timers.advance(1);
    assert.ok(link.hidden);
    assert.doesNotMatch(rows.textContent,/With signal strength/);
  }
});

test('Scanner counts belong to the selected minute and stay frozen in a comparison', async t => {
  const timers = controlTimers(t);
  const a = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',
    state:'reported',selected_age_s:60,selected_count:2048};
  const b = {...a,source:'BLE scanner 2',selected_age_s:undefined,state:'no_selected',selected_count:0};
  const snapshot = {...empty,ble:{state:'fresh',count:2048,scanners:2},receiver_paths:pathView(a,b)};
  const {root,requests,setViewer} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const live = () => get('coverage-rows').textContent;
  const held = () => get('scanner-review-rows').textContent;
  await tick();
  assert.match(live(),/Reports chosen in the last minute 2,048/);
  assert.match(live(),/Reports chosen in the last minute 0/);
  const before = requests.length;
  get('scanner-review-open').click();
  assert.equal(requests.length,before);
  assert.match(held(),/Reports chosen2,0480/);
  assert.match(held(),/one report per address/);
  a.selected_count = 1;
  snapshot.ble.count = 1;
  await timers.advance(1);
  assert.match(held(),/Reports chosen2,0480/);
  get('scanner-review-close').click();
  assert.match(live(),/Reports chosen in the last minute 1/);
  for (const change of [{selected_age_s:61},{state:'partial'},{state:'stale'},
    ...[undefined,true,false,0,-1,'private',1.5,2049].map(selected_count=>({selected_count}))]) {
    snapshot.receiver_paths = pathView({...a,...change},{...b,selected_count:1});
    await timers.advance(1);
    assert.doesNotMatch(live(),/Reports chosen|private/);
  }
  snapshot.receiver_paths = pathView(a,b);
  await timers.advance(1);
  get('scanner-review-open').click();
  assert.match(held(),/Reports chosen10/);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(held()+live(),'');
});

test('Bluetooth attempts need a current connectable scanner and no slot estimate', async t => {
  const scanner = {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner 1',
    state:'no_selected',connectable:true,connection_attempts:0};
  const snapshot = {...empty,ble:{state:'fresh',count:1,scanners:1},receiver_paths:pathView(scanner)};
  const {root,setViewer} = mount(t, () => snapshot, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const rows = get('coverage-rows');
  const refresh = async changes => {
    snapshot.receiver_paths = pathView({...scanner,...changes});
    get('refresh').click();
    await tick();
  };
  await tick();
  assert.match(rows.textContent,/Connection attempts in progress 0/);
  assert.doesNotMatch(rows.textContent,/Free slots|Paused/);
  for (const bad of [{connectable:1}, {connectable:false}, {state:'stale'}, {source:null},
    ...[true,-1,1.5,2**32,'private',undefined].map(connection_attempts => ({connection_attempts}))]) {
    await refresh(bad);
    assert.doesNotMatch(rows.textContent,/attempts in progress|private/);
  }
  await refresh({state:'partial',connection_attempts:2,scan_state:'scanning'});
  assert.match(rows.textContent,/Scanning.*Connection attempts in progress 2/);
  assert.ok(get('ble-slots-link').hidden);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(rows.childElementCount,0);
});

function scannerCapacity(number, details) {
  return {kind:'ble_scanner',scope:'ha',basis:'check',source:'BLE scanner ' + number,
    state:'reported',selected_age_s:2,scanner_type:'remote',connectable:true,...details};
}

test('Bluetooth slot searches use free capacity, never the label, total, attempts or relay name', async t => {
  const timers = controlTimers(t);
  const rows = [
    scannerCapacity(1, {connection_slots:3,free_slots:0,connection_attempts:2}),
    scannerCapacity(2, {connection_slots:4,free_slots:2,selected_dbm:-78}),
    scannerCapacity(3, {scanner_type:'usb',connection_slots:2,free_slots:1,selected_dbm:-55}),
    scannerCapacity(4, {connection_attempts:0}),
    scannerCapacity(5, {connectable:false,connection_slots:3,free_slots:2}),
    scannerCapacity(6, {connectable:undefined}),
    scannerCapacity(7, {connection_slots:1,free_slots:2}),
    scannerCapacity(8, {connection_slots:2,free_slots:false}),
    scannerCapacity(9, {connection_slots:0,free_slots:0}),
  ];
  const snapshot = {...empty,ble:{state:'fresh',count:9,scanners:9},
    receiver_paths:pathView(...rows,powerPath('free-slots',1))};
  const {root, dom, requests} = mount(t, () => snapshot, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const field = get('path-filter');
  const visible = () => [...get('coverage-rows').children].filter(row => !row.hidden).map(row => row.dataset.scannerAlias);
  const find = value => {
    field.value = value;
    field.dispatchEvent(new dom.window.Event('input'));
    return visible();
  };
  for (const [query, expected] of [
    ['free slots',[2,3]], ['Slots full',[1]], ['no free slots',[1]], ['no slot count',[4,7,8,9]],
    ['no slots free',[1]], ['slots free',[2,3]], ['free slot',[2,3]],
    ['advertisements only',[5]], ['Bluetooth USB free slots',[3]], ['scanner 2 FREE   SLOTS < -70 dBm',[2]],
    ['scanner 1 free slots',[]], ['slots full < -30 dBm',[]],
    ['≥ 2 slots',[2]], ['>0 slots',[2,3]], ['<= 1 SLOT',[1,3]], ['= 0 free slots',[1]],
    ['< 1 slot',[1]], ['remote >= 2 slots',[2]], ['scanner 2 = 4 slots',[]],
  ]) {
    assert.deepEqual(find(query),expected.map(n => 'BLE scanner ' + n),query);
    assert.ok(!field.hasAttribute('aria-invalid'),query);
  }
  for (const query of ['>= -1 slots','> 1.5 slots','>= 4294967296 slots','= 2 slots < -70 dBm','free slots slots full']) {
    assert.deepEqual(find(query),[],query);
    assert.equal(field.getAttribute('aria-invalid'),'true');
  }
  assert.equal(requests.length,1);
  find('free slots');
  get('scanner-review-open').click();
  const comparison = get('scanner-review-rows').querySelector('table');
  assert.match(comparison.textContent,/BLE scanner 2BLE scanner 3.*Free slots2 of 41 of 2/);
  rows[1].free_slots = 0;
  await timers.advance(1);
  assert.match(comparison.textContent,/Free slots2 of 41 of 2/);
  get('scanner-review-close').click();
  assert.equal(field.value,'free slots');
  assert.deepEqual(visible(),['BLE scanner 3']);
  assert.equal(get('scanner-review-open').textContent,'Review scanner');
  rows[2].free_slots = 0;
  await timers.advance(1);
  assert.equal(get('path-count').textContent,'No scanner reported a free slot at the last check.');
  assert.ok(get('scanner-review-open').hidden);
  root.querySelector('#path-groups input[value="Spectrum"]').click();
  get('path-tips-toggle').click();
  assert.ok(get('path-connection-tips').hidden);
  get('path-tips-toggle').click();
  root.querySelector('#path-groups input[value="Bluetooth"]').click();
  get('path-tips-toggle').click();
  assert.ok(!get('path-connection-tips').hidden);
  find('No slot count');
  assert.match(get('paths-note').textContent,/free slot count is unknown/);
});

test('Bluetooth connection tips follow current scanner readings without moving focus on every poll', async t => {
  const timers = controlTimers(t);
  const free = scannerCapacity(1, {connection_slots:2,free_slots:1});
  const full = scannerCapacity(2, {connection_slots:1,free_slots:0});
  const unknown = scannerCapacity(3, {});
  const ads = scannerCapacity(4, {connectable:false});
  const snapshot = {...empty,ble:{state:'fresh',count:4,scanners:4},
    receiver_paths:pathView(ads,unknown,full,free)};
  const {root, requests, setViewer} = mount(t, () => snapshot, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id), field = get('path-filter'), toggle = get('path-tips-toggle');
  const choices = () => [...root.querySelectorAll('#path-connection-tips button')];
  const terms = ['free slots','slots full','no slot count','advertisements only'];
  for (const [i, term] of terms.entries()) {
    toggle.click();
    assert.deepEqual(choices().map(b => b.value),terms);
    choices()[i].click();
    assert.ok(get('path-tips').hidden);
    assert.equal(root.activeElement,field);
    assert.equal(field.value,term);
    assert.equal(field.selectionStart,term.length);
    assert.equal(field.selectionEnd,term.length);
    assert.equal(get('path-count').textContent,'1 of 4 reports');
    assert.equal(root.querySelector('#coverage-rows tr:not([hidden])').dataset.scannerAlias,'BLE scanner ' + (i + 1));
  }
  assert.equal(requests.length,1);
  toggle.click();
  const first = choices()[0];
  first.focus();
  snapshot.receiver_paths = pathView(free,full,unknown,ads);
  await timers.advance(1);
  assert.equal(root.activeElement,first);
  free.free_slots = 0;
  await timers.advance(1);
  assert.equal(root.activeElement,toggle);
  assert.deepEqual(choices().map(b => b.value),terms.slice(1));
  first.click();
  assert.equal(field.value,terms[3]);
  snapshot.ble.state = 'stale';
  await timers.advance(1);
  assert.ok(get('path-connection-tips').hidden && !choices().length);
  assert.ok(get('paths-table').hidden);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(get('path-tools').hidden && !field.value && !choices().length);
});

test('Bluetooth slot searches follow rotating groups without treating missing counts as zero', async t => {
  const timers = controlTimers(t);
  let data = liveScannerList(18, 2);
  Object.assign(data.receiver_paths.rows[0],{connectable:true,connection_slots:3,free_slots:0});
  const {root, dom} = mount(t, () => data, {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id), field = get('path-filter');
  field.focus();
  field.value = '>= 2 slots';
  field.dispatchEvent(new dom.window.Event('input'));
  assert.match(get('path-count').textContent,/next scanner group/);
  data = liveScannerList(18,1,16);
  Object.assign(data.receiver_paths.rows[1],{connectable:true,connection_slots:3,free_slots:2});
  await timers.advance(1);
  assert.equal(root.activeElement,field);
  assert.equal(get('path-count').textContent,'1 of 17 reports');
  assert.equal(root.querySelector('#coverage-rows tr:not([hidden])').dataset.scannerAlias,'BLE scanner 2');
  data.ble.scanner_identified = 15;
  await timers.advance(1);
  assert.ok(get('paths-table').hidden,'malformed group cannot prove capacity');
});

test('Bluetooth slot counts stay with the scanner and never imply shared capacity', async t => {
  const full = {kind:'ble_scanner',scope:'ha',basis:'check',state:'reported',source:'BLE scanner 1',
    connectable:true,connection_slots:3,free_slots:0};
  const free = {...full,source:'BLE scanner 2',state:'no_selected',connection_slots:4,free_slots:2};
  const snapshot = {...empty,ble:{state:'fresh',count:1,scanners:2},receiver_paths:pathView(full,free)};
  const {root,requests,setViewer} = mount(t, () => snapshot);
  const get = id => root.getElementById(id);
  const refresh = async (a,b) => {
    snapshot.receiver_paths = pathView(a,b);
    get('refresh').click();
    await tick();
  };
  await tick();
  get('ble-count-link').click();
  const link = get('ble-slots-link');
  const summary = get('ble-connections');
  const rows = get('coverage-rows');
  assert.match(summary.textContent,/1 of 2 had a free slot at last check/);
  assert.match(rows.children[0].textContent,/Free slots at last check 0 of 3/);
  assert.match(rows.children[1].textContent,/Free slots at last check 2 of 4/);
  const before = requests.length;
  link.click();
  assert.equal(requests.length,before);
  assert.equal(root.activeElement,get('paths-table'));
  assert.equal(rows.children[1].dataset.scannerSlots,'free');
  await refresh(full,{...free,free_slots:5});
  assert.match(summary.textContent,/Slot counts reported by 1 of 2/);
  assert.doesNotMatch(rows.children[1].textContent,/Free slots/);
  await refresh(full,{...free,connectable:false});
  assert.match(summary.textContent,/0 of 3 slots free at last check/);
  assert.doesNotMatch(rows.children[1].textContent,/Free slots/);
  link.focus();
  await refresh({...full,connection_slots:0},{...free,free_slots:false});
  assert.ok(link.hidden);
  assert.equal(root.activeElement,get('ble-title'));
  assert.doesNotMatch(rows.textContent,/Free slots/);
  await refresh({...full,state:'stale'},free);
  assert.ok(link.hidden);
  assert.doesNotMatch(rows.children[0].textContent,/Free slots/);
  await refresh(full,free);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.ok(link.hidden);
  assert.equal(summary.textContent,'');
  assert.equal(rows.childElementCount,0);
});

test('Bluetooth connection support is independent of scanning mode, selection and free slots', async t => {
  const active = {kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'reported', source: 'BLE scanner 1', mode: 'active', connectable: false};
  const passive = {...active, source: 'BLE scanner 2', state: 'no_selected', mode: 'passive', connectable: true};
  const snapshot = {...empty, ble: {state: 'fresh', count: 1, scanners: 2}, receiver_paths: pathView(active, passive)};
  const { root, setViewer } = mount(t, () => snapshot);
  const summary = root.getElementById('ble-connections');
  const rows = root.getElementById('coverage-rows');
  const refresh = async () => { root.getElementById('refresh').click(); await tick(); };
  await tick();
  assert.equal(summary.hidden, false);
  assert.deepEqual([...summary.children].map(el => el.textContent),
    ['Connection support', '1 of 2', 'Free slots aren’t shown.']);
  assert.match(rows.children[0].textContent, /Mode at check Active.*Connections Advertisements only/);
  assert.match(rows.children[1].textContent, /Mode at check Passive.*Connections Supported/);
  for (const extra of [{connectable: 1}, {connectable: undefined}, {state: 'stale'}, {source: active.source}, {state: 'partial'}]) {
    snapshot.receiver_paths = pathView(active, {...passive, ...extra});
    await refresh();
    assert.ok(summary.hidden);
    assert.equal(summary.textContent, '');
    if (extra.state === 'stale' || 'connectable' in extra) assert.doesNotMatch(rows.textContent, /Connections Supported/);
  }
  snapshot.receiver_paths = pathView(active, {...passive, connectable: false});
  await refresh();
  assert.equal(summary.querySelector('dd').textContent, '0 of 2');
  assert.equal(summary.querySelectorAll('dd').length, 1);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(summary.textContent, '');
  assert.equal(rows.childElementCount, 0);
});

test('Bluetooth receiver paths distinguish HA-selected records, registrations and stale checks', async t => {
  const seen = { kind: 'ble_scanner', scope: 'ha', source: 'BLE scanner 1', state: 'reported', at: empty.at + 60, basis: 'check', check_age_s: 3, selected_age_s: 9, mode: 'active', scanner_type: 'usb' };
  const noMatch = { ...seen, source: 'BLE scanner 2', state: 'no_selected', scanner_type: 'remote', mode: 'passive' };
  let paths = pathView(seen, noMatch);
  const { root, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const rows = root.querySelector('#coverage-rows');
  assert.match(rows.children[0].textContent, /BLE scanner 1.*USB adapter.*Mode at check Active.*Report received 9 s ago.*Checked 3 s ago/);
  assert.match(rows.children[1].textContent, /BLE scanner 2.*may have used another scanner’s report.*Remote Bluetooth scanner.*Mode at check Passive.*No report selected/);
  assert.ok(root.querySelector('#paths-note').hidden);
  assert.equal(root.querySelector('#paths-note').textContent, '');
  assert.doesNotMatch(rows.children[1].textContent, /9 s ago|no reception|offline/i);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.match(root.querySelector('#signal-status').textContent, /No recent radio readings/);

  paths = pathView({ ...seen, state: 'stale', check_age_s: 49 });
  root.querySelector('#refresh').click();
  await tick();
  assert.match(rows.textContent, /Stale.*Checked 49 s ago/);
  assert.doesNotMatch(rows.textContent, /USB adapter|Mode at check|Report received|BLE scanner 2/);
  setViewer({ id: 'other-viewer', is_admin: false });
  await tick();
  assert.equal(rows.childElementCount, 0);
});

test('closed server links stay visible alongside usable Matter reports and clear on recovery', async t => {
  const base = {kind:'mesh_cache', scope:'ha_mesh', state:'unavailable', family:'matter', source:'Matter server 2', server_connected:false};
  const wifi = {...base, family:'matter_wifi', source:'Matter server 1', state:'reported', rssi_dbm:[-66,-66]};
  const thread = {...wifi, family:'matter_thread', channels:[12]};
  let paths = pathView(wifi, thread, base);
  const {root, setViewer} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  const get = id => root.getElementById(id);
  assert.match(get('overview-mesh').textContent, /2 diagnostic reports.*Partial coverage.*Matter server 2.*No server connection/);
  assert.match(get('mesh-preview').textContent, /-66/);
  const outages = get('mesh-outages');
  const link = outages.firstElementChild;
  assert.equal(link.hidden, false);
  link.click();
  const target = root.querySelector('[data-mesh-outage][aria-current]');
  assert.equal(root.activeElement.id, 'paths-table');
  assert.match(target.textContent, /Matter server 2.*No server connection/);
  get('tab-overview').click();
  const change = async (...rows) => { paths = pathView(...rows); get('refresh').click(); await tick(); };
  await change({...base, family:'zwave', source:'Controller 1'});
  assert.match(get('setup-preview').textContent, /Controller 1.*No server connection/);
  assert.doesNotMatch(get('overview-mesh').textContent, /Partial coverage|No readings/);
  await change(base, {...base, family:'zigbee', source:null});
  assert.deepEqual([...outages.children].map(button => button.getAttribute('aria-label')), [
    'Matter server 2. No server connection. View report', 'ZHA. Cache unavailable. View report',
  ]);
  assert.ok(!link.isConnected);
  for (const server_connected of [undefined, 0, true, 'false']) {
    await change({...base, server_connected});
    assert.equal(outages.childElementCount, 1);
    assert.equal(outages.firstElementChild.getAttribute('aria-label'), 'Matter server 2. Cache unavailable. View report');
    assert.doesNotMatch(get('coverage-rows').textContent, /no server connection/i);
  }
  outages.firstElementChild.focus();
  await change(wifi, thread, {...base,state:'stale'});
  assert.equal(root.activeElement.id, 'go-sources');
  assert.equal(outages.childElementCount, 0);
  assert.equal(get('overview-mesh').textContent, '2 diagnostic reports');
  await change(base);
  assert.equal(outages.childElementCount, 1);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(outages.childElementCount, 0);
  assert.doesNotMatch(get('setup-preview').textContent, /no server connection/i);
});

test('mesh outage shortcuts follow the selected symptom and server through filters and refreshes', async t => {
  const timers = controlTimers(t);
  const base = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter', state: 'unavailable' };
  const cache = { ...base, source: 'Matter server 1' };
  const closed = { ...base, source: 'Matter server 2', server_connected: false };
  const controller = { ...closed, family: 'zwave', source: 'Controller 3' };
  let paths = pathView(cache, closed, controller);
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const choices = get('mesh-outages');
  const [unreadable, disconnected, zwave] = choices.children;
  const table = get('paths-table'), field = get('path-filter'), back = get('coverage-title').nextElementSibling;
  const selected = () => table.querySelector('[data-mesh-outage][aria-current]');
  const search = text => {
    field.value = text;
    field.dispatchEvent(new dom.window.Event('input'));
  };
  search('Cache unavailable');
  assert.equal(get('path-count').textContent, '1 of 3 reports');
  get('tab-overview').click();
  disconnected.querySelector('small').click();
  assert.equal(root.activeElement, table);
  assert.equal(field.value, '');
  assert.equal(selected(), get('coverage-rows').children[1]);
  assert.match(selected().textContent, /Matter server 2.*No server connection/);
  assert.equal(requests.length, 1);
  paths = pathView(closed, controller, cache);
  await timers.advance(1);
  assert.equal(selected(), get('coverage-rows').firstElementChild);
  assert.equal(choices.firstElementChild, disconnected);
  get('path-restore').click();
  assert.equal(field.value, 'Cache unavailable');
  assert.equal(selected(), null);
  back.click();
  assert.equal(root.activeElement, disconnected);
  paths = pathView(controller, cache, closed);
  await timers.advance(1);
  assert.equal(root.activeElement, disconnected);
  unreadable.click();
  assert.equal(field.value, 'Cache unavailable');
  assert.equal(selected().cells[2].textContent, 'Cache unavailable');
  assert.equal(selected().querySelector('.mesh-action'), null);
  back.click();
  assert.equal(root.activeElement, unreadable);
  zwave.click();
  assert.match(selected().textContent, /Controller 3.*No server connection/);
  assert.equal(selected().querySelector('.mesh-action').textContent, 'View Z-Wave JS');
  paths = pathView({ ...controller, server_connected: true }, cache, closed);
  await timers.advance(1);
  assert.ok(!zwave.isConnected);
  assert.equal(selected(), null);
  back.click();
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(requests.length, 4);
});

test('a later warning in the same slot cannot inherit the selected report or its return target', async t => {
  const timers = controlTimers(t);
  const issue = { kind: 'mesh_cache', scope: 'ha_mesh', state: 'unavailable', server_connected: false };
  const controller = { ...issue, family: 'zwave', source: 'Controller 3', outage_revision: '0123456789abcdef' };
  const matter = { ...issue, family: 'matter', source: 'Matter server 2', outage_revision: 'aaaaaaaaaaaaaaaa' };
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: pathView({ ...controller }, { ...matter }) }));
  await tick();
  const get = id => root.getElementById(id);
  const list = get('mesh-outages'), table = get('paths-table'), notice = get('mesh-change');
  const [first, second] = list.children;
  const selected = () => table.querySelector('[data-mesh-outage][aria-current]');
  second.click();
  const field = get('path-filter');
  field.value = 'Matter server 2';
  field.dispatchEvent(new dom.window.Event('input'));
  get('tab-overview').click();
  second.click();
  assert.ok(selected());
  controller.outage_revision = 'bbbbbbbbbbbbbbbb';
  await timers.advance(1);
  assert.equal(first.isConnected, false);
  assert.equal(list.lastElementChild, second);
  assert.equal(root.activeElement, table);
  assert.match(selected().textContent, /Matter server 2/);
  assert.ok(notice.hidden);
  const sibling = list.firstElementChild;
  selected().querySelector('.mesh-action').focus();
  matter.outage_revision = 'cccccccccccccccc';
  await timers.advance(1);
  assert.equal(selected(), null);
  assert.equal(root.activeElement, notice);
  assert.equal(notice.hidden, false);
  assert.match(notice.textContent, /Matter server 2/);
  assert.equal(field.value, 'Matter server 2');
  assert.equal(list.firstElementChild, sibling);
  assert.equal(second.isConnected, false);
  assert.doesNotMatch(root.innerHTML, /aaaaaaaaaaaaaaaa|bbbbbbbbbbbbbbbb|cccccccccccccccc/);
  await timers.advance(1);
  assert.equal(root.activeElement, notice);
  get('coverage-title').nextElementSibling.click();
  assert.equal(root.activeElement, get('go-sources'));
  assert.ok(notice.hidden);
  sibling.focus();
  controller.outage_revision = 'dddddddddddddddd';
  await timers.advance(1);
  assert.equal(root.activeElement, notice);
  assert.match(notice.textContent, /Controller 3/);
  assert.ok(get('page-overview').contains(notice));
  assert.ok(!sibling.isConnected);
  list.firstElementChild.click();
  assert.ok(notice.hidden);
  assert.match(selected().textContent, /Controller 3/);
  assert.equal(requests.length, 5);
});

test('a malformed or missing mesh marker cannot carry focus into another numbered warning', async t => {
  const timers = controlTimers(t);
  const issue = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zwave', state: 'unavailable',
    source: 'Controller 4', outage_revision: '1111111111111111' };
  const { setViewer, root } = mount(t, () => ({ ...empty, receiver_paths: pathView({ ...issue }) }));
  await tick();
  const get = id => root.getElementById(id);
  const notice = get('mesh-change'), list = get('mesh-outages');
  for (const marker of [undefined, 'private-entry', 'private-entry', null, 2, '2222222222222222']) {
    const old = list.firstElementChild;
    old.focus();
    issue.outage_revision = marker;
    await timers.advance(1);
    assert.ok(!old.isConnected);
    assert.equal(root.activeElement, notice);
    assert.ok(!notice.hidden);
    assert.doesNotMatch(root.innerHTML, /private-entry/);
  }
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.equal(list.childElementCount, 0);
  assert.ok(notice.hidden);
  assert.equal(notice.textContent, '');
  assert.equal(root.activeElement, get('signal-status'));
  assert.equal(root.activeElement.textContent, 'Administrator access required');
});

test('a replaced setup warning retires its focused link and leaves unrelated controls alone', async t => {
  const timers = controlTimers(t);
  const row = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter', state: 'unavailable',
    server_connected: false, source: 'Matter server 1', outage_revision: '1111111111111111' };
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView({ ...row }) }));
  await tick();
  const get = id => root.getElementById(id);
  const notice = get('mesh-change');
  const link = () => get('setup-preview').querySelector('.mesh-action');
  link().focus();
  await timers.advance(1);
  assert.equal(root.activeElement, link());
  row.outage_revision = '2222222222222222';
  await timers.advance(1);
  assert.equal(root.activeElement, notice);
  assert.equal(notice.hidden, false);
  assert.ok(get('page-overview').contains(notice));
  row.state = 'stale';
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.ok(notice.hidden);
  row.state = 'unavailable';
  await timers.advance(1);
  get('refresh').focus();
  row.outage_revision = '3333333333333333';
  await timers.advance(1);
  assert.equal(root.activeElement, get('refresh'));
  assert.ok(notice.hidden);
});

test('mesh outage labels accept only known anonymous slots, with one setup error per integration', async t => {
  const row = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter', state: 'unavailable', server_connected: false };
  const error = { ...row, state: 'reported', coverage: 'partial', eligible: 2, loaded: 1, entry_states: [['setup_error', 1]] };
  const paths = pathView(
    { ...row, source: 'private-server' }, { ...row, family: 'zwave', source: 'Controller 5' },
    { ...row, family: 'thread_router', source: 'Matter server 2' },
    { ...row, family: 'zigbee', state: 'stale' }, { ...row, scope: 'relay' },
    { ...error, family: 'matter_thread', channels: [18] },
    { ...error, family: 'matter_wifi', rssi_dbm: [-81, -63] },
    { ...error, family: 'zigbee', eligible: 3, entry_states: [['setup_error', 2]], rssi_dbm: [-67, -60] },
  );
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const status = root.getElementById('overview-mesh');
  assert.equal(root.getElementById('mesh-summary').textContent,
    'Partial coverage. Matter setup failed for 1 entry. ZHA setup failed for 2 entries.');
  assert.deepEqual([...status.querySelectorAll('#mesh-outages button')].map(button => button.getAttribute('aria-label')), [
    'Matter. Cache unavailable. View report', 'Z-Wave JS. Cache unavailable. View report',
    'OpenThread Border Router. Cache unavailable. View report',
  ]);
  assert.doesNotMatch(status.innerHTML, /private-server|Controller 5|Matter server 2|No server connection/);
  assert.doesNotMatch(root.getElementById('coverage-rows').textContent, /private-server|Controller 5|Matter server 2|No server connection/);
});

test('mesh limits retain other reports and link to the affected server until recovery', async t => {
  const limited = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter', source: 'Matter server 2', state: 'partial', cache_limit: 'endpoints' };
  const working = { ...limited, family: 'matter_wifi', state: 'reported', source: 'Matter server 1', rssi_dbm: [-62, -62] };
  let paths = pathView(working, limited);
  const { root, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const status = root.querySelector('#overview-mesh');
  assert.match(status.textContent, /1 diagnostic report.*partial coverage/i);
  const link = root.querySelector('#mesh-limit-link');
  assert.equal(link.hidden, false);
  assert.match(root.querySelector('#mesh-preview').textContent, /-62/);
  const target = root.querySelector('[data-mesh-limit]');
  assert.match(target.textContent, /Matter server 2.*4,096 endpoints/);
  link.click();
  assert.equal(root.activeElement.id, 'paths-table');
  root.querySelector('#tab-overview').click();
  paths = pathView(limited);
  root.querySelector('#refresh').click();
  await tick();
  assert.match(root.querySelector('#setup-preview').textContent, /Matter server 2.*4,096 endpoints/);
  paths = pathView({ ...limited, source: 'private-server' }, { ...limited, source: 'Matter server 5' });
  root.querySelector('#refresh').click();
  await tick();
  assert.doesNotMatch(root.querySelector('#setup-preview').textContent, /private-server|Matter server 5/);
  assert.match(root.querySelector('#setup-preview').textContent, /Matter diagnostics.*4,096 endpoints/);
  assert.doesNotMatch(status.textContent, /No readings/);
  link.focus();
  paths = pathView(working);
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(link.hidden, true);
  assert.equal(root.activeElement.id, 'go-sources');
  assert.doesNotMatch(status.textContent, /partial/i);
  paths = pathView(limited);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(link.hidden, true);
  assert.doesNotMatch(root.querySelector('#coverage-rows').textContent, /endpoints/);
});

test('mesh limits distinguish device, gateway and integration entry budgets', async t => {
  const row = {kind:'mesh_cache', scope:'ha_mesh', family:'zigbee', state:'partial'};
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(
    {...row, cache_limit:'nodes'}, {...row, cache_limit:'gateways'},
    {...row, family:'matter', cache_limit:'nodes', coverage:'partial', loaded:1, eligible:2, entry_states:[['setup_retry',1]]},
    {...row, family:'zwave', cache_limit:'registry'},
    {...row, family:'thread_router', cache_limit:'enabled_entries'}) }));
  await tick();
  const rows = root.querySelectorAll('[data-mesh-limit]');
  assert.equal(rows.length, 5);
  for (const [i, reason] of [/256 devices/, /one loaded ZHA gateway/, /256 nodes.*Retry scheduled/, /8 integration entries/, /4 enabled integration entries/].entries()) {
    assert.match(rows[i].textContent, reason);
  }
  assert.match(root.querySelector('#overview-mesh').textContent, /Some checks were skipped.*not loaded/);
  assert.match(root.querySelector('#trend-note').textContent, /skipped/);
});

test('skipped checks offer integration links without displacing failures or requesting data', async t => {
  const timers = controlTimers(t);
  const row = {kind:'mesh_cache', scope:'ha_mesh', state:'partial'};
  const skipped = { ...row, family:'matter', source:'Matter server 1', cache_limit:'endpoints' };
  const closed = { ...row, family:'matter', source:'Matter server 2', state:'unavailable', server_connected:false };
  let paths = pathView(skipped, closed);
  const {root, requests, setViewer} = mount(t, () => ({ ...empty, receiver_paths:paths }));
  const get = id => root.getElementById(id);
  const links = id => [...get(id).querySelectorAll('.mesh-action:not([hidden])')];
  await tick();
  for (const id of ['setup-preview', 'paths-table']) {
    assert.equal(links(id).length, 1);
    assert.match(links(id)[0].closest('li, tr').textContent, /Matter server 2/);
  }
  get('tab-sources').click();
  const filter = get('path-filter');
  for (const [term, server] of [['Matter server 1', 'Matter server 1'], ['', 'Matter server 2']]) {
    filter.value = term;
    filter.dispatchEvent(new filter.ownerDocument.defaultView.Event('input'));
    assert.equal(links('paths-table').length, 1);
    const [link] = links('paths-table');
    assert.ok(link.closest('tr').textContent.includes(server));
    assert.equal(link.getAttribute('href'), '/config/integrations/integration/matter');
  }
  assert.equal(requests.length, 1);
  get('tab-overview').click();
  paths = pathView(skipped, {...row, family:'zigbee', cache_limit:'gateways'},
    {...row, family:'zwave', cache_limit:'registry'}, {...row, family:'thread_router', cache_limit:'enabled_entries'});
  await timers.advance(1);
  for (const id of ['setup-preview', 'paths-table']) {
    assert.deepEqual(links(id).map(link => link.getAttribute('href')),
      ['matter','zha','zwave_js','otbr'].map(domain => '/config/integrations/integration/' + domain));
  }
  links('setup-preview')[0].focus();
  paths = pathView({ ...skipped, state:'stale' });
  await timers.advance(1);
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(links('setup-preview').length + links('paths-table').length, 0);
  paths = pathView(skipped);
  await timers.advance(1);
  assert.equal(links('setup-preview').length, 1);
  setViewer({id:'limited',is_admin:false});
  assert.equal(links('setup-preview').length + links('paths-table').length, 0);
});

test('mesh limit notices reject unrelated and stale codes', async t => {
  const row = {kind:'mesh_cache', scope:'ha_mesh', family:'zigbee', state:'partial'};
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(
    {...row, cache_limit:'endpoints'}, {...row, cache_limit:'private'},
    {...row, cache_limit:'nodes', state:'stale'}, {...row, cache_limit:['nodes']}) }));
  await tick();
  assert.equal(root.querySelector('#mesh-limit-link').hidden, true);
  assert.equal(root.querySelector('#coverage-rows .mesh-action'), null);
  assert.doesNotMatch(root.querySelector('#coverage-rows').textContent, /private|256 devices|endpoints/);
});

test('mesh failures link to the affected integration and keep focus across polls', async t => {
  const { poll } = controlTimers(t);
  const failed = family => ({kind:'mesh_cache', scope:'ha_mesh', family, state:'not_loaded', entry_states:[['setup_error',1]]});
  const rows = ['zigbee','zwave','thread_router','matter'].map(failed);
  let paths = pathView(...rows);
  const {root, setViewer} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  const get = id => root.getElementById(id);
  const update = async (...reports) => { paths = pathView(...reports); poll(); await tick(); };
  const links = id => [...get(id).querySelectorAll('.mesh-action:not([hidden])')];
  const routes = ['zha','zwave_js','otbr','matter'].map(domain => '/config/integrations/integration/' + domain);
  for (const id of ['setup-preview','paths-table']) {
    assert.deepEqual(links(id).map(link => link.getAttribute('href')), routes);
  }
  links('setup-preview')[1].focus();
  await update(...rows.slice().reverse());
  assert.equal(root.activeElement, links('setup-preview')[2]);
  await update(rows[0]);
  assert.equal(root.activeElement, get('go-sources'));
  get('tab-sources').click();
  links('paths-table')[0].focus();
  await update(rows[2], rows[0]);
  assert.equal(root.activeElement, links('paths-table')[1]);
  await update({...rows[0], state:'stale'}, {...rows[1], entry_states:[['setup_retry',1]]},
    {...rows[2], entry_states:[['migration_error',0]]}, failed('../unknown'));
  assert.equal(root.activeElement, get('paths-table'));
  assert.equal(links('paths-table').length, 0);
  await update({...rows[3], state:'unavailable', source:'Matter server 1', server_connected:false});
  assert.equal(links('paths-table')[0].getAttribute('href'), routes[3]);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(root.querySelector('main .mesh-action'), null);
});

test('filtering Matter reports keeps one settings link on the first visible failure', async t => {
  const paths = pathView(...['matter_wifi','matter_thread','matter_ethernet'].map(family => ({
    kind:'mesh_cache', scope:'ha_mesh', family, state:'reported', coverage:'partial',
    loaded:1, eligible:2, entry_states:[['migration_error',1]], rssi_dbm:[-70,-63],
  })));
  const {root, requests} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  const get = id => root.getElementById(id);
  const links = id => [...get(id).querySelectorAll('.mesh-action:not([hidden])')];
  assert.equal(links('mesh-preview').length, 1);
  get('tab-sources').click();
  const filter = get('path-filter');
  for (const [term, index] of [['Thread',1], ['Ethernet',2], ['',0]]) {
    filter.value = term;
    filter.dispatchEvent(new filter.ownerDocument.defaultView.Event('input'));
    const visible = links('paths-table');
    assert.equal(visible.length, 1);
    assert.equal(visible[0].closest('tr'), get('coverage-rows').children[index]);
    assert.equal(visible[0].getAttribute('href'), '/config/integrations/integration/matter');
  }
  assert.equal(requests.length, 1);
});

test('entry shortcut prioritizes a confirmed failure over pending setup and clears on recovery', async t => {
  const row = {kind:'mesh_cache', scope:'ha_mesh', family:'zigbee', state:'reported',
    coverage:'partial', loaded:1, eligible:2, lqi:[45,50], entry_states:[['setup_error',1]]};
  const retry = {kind:'mesh_cache', scope:'ha_mesh', family:'matter', state:'not_loaded', entry_states:[['setup_retry',1]]};
  let paths = pathView(retry, row);
  const {root, requests, setViewer} = mount(t, () => ({...live, receiver_paths:paths}));
  await tick();
  const get = id => root.getElementById(id);
  const link = get('mesh-entry-link');
  assert.equal(link.hidden, false);
  assert.equal(link.textContent, 'Check integration errors');
  assert.equal(get('go-sources').textContent, 'View Wi-Fi');
  assert.match(get('overview-mesh').textContent, /1 diagnostic report.*setup failed/i);
  const before = requests.length;
  link.click();
  assert.equal(requests.length, before);
  assert.equal(root.activeElement, get('paths-table'));
  assert.equal(root.querySelector('[data-mesh-failed]'), get('coverage-rows').children[1]);
  assert.match(root.querySelector('[data-mesh-failed]').textContent, /Link quality.*1 of 2 entries loaded.*Setup failed/);
  get('tab-overview').click();
  const change = async (...rows) => { paths = pathView(...rows); get('refresh').click(); await tick(); };
  await change({...row, entry_states:[['setup_error',2]]});
  assert.equal(link.textContent, 'Check inactive integrations');
  assert.doesNotMatch(get('overview-mesh').textContent, /failed/);
  await change(retry);
  assert.equal(link.hidden, false);
  assert.equal(link.textContent, 'Check inactive integrations');
  link.focus();
  await change({...row,state:'stale'});
  assert.equal(link.hidden, true);
  assert.equal(root.activeElement, get('go-sources'));
  await change(row);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(link.hidden, true);
  assert.doesNotMatch(get('overview-mesh').textContent, /failed/i);
});

test('mesh shortcuts distinguish migration and unload problems from automatic retries', async t => {
  const timers = controlTimers(t);
  const retry = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter',
    state: 'not_loaded', entry_states: [['setup_retry', 1]] };
  const failed = { ...retry, family: 'thread_router', state: 'loaded', coverage: 'partial',
    routers: 1, loaded: 1, eligible: 4, entry_states: [['migration_error', 1], ['failed_unload', 1], ['setup_retry', 1]] };
  let paths = pathView(retry, failed);
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  const row = get('coverage-rows').children[1];
  assert.equal(get('mesh-entry-link').textContent, 'Check integration errors');
  assert.match(get('overview-mesh').textContent, /migration failed.*couldn’t unload/);
  assert.doesNotMatch(get('overview-mesh').textContent, /setup failed/i);
  assert.doesNotMatch(row.cells[1].textContent, /failed|scheduled|Partial coverage/);
  assert.match(row.cells[2].textContent, /Partial coverage.*1 of 4 entries loaded/);
  assert.deepEqual([...row.querySelectorAll('.entry-error')].map(e => e.textContent),
    ['Migration failed (1)', 'Unload failed (1)']);
  assert.match(row.cells[2].textContent, /Retry scheduled/);
  const destinations = [];
  for (const item of get('coverage-rows').children) item.scrollIntoView = () => destinations.push(item);
  for (const id of ['go-sources', 'mesh-entry-link']) {
    get(id).click();
    assert.equal(root.activeElement, get('paths-table'));
    assert.equal(destinations.at(-1), row);
    get('tab-overview').click();
  }
  assert.equal(destinations.length, 2);
  assert.equal(requests.length, 1);
  paths = pathView(retry, { ...failed, eligible: 2 });
  await timers.advance(1);
  assert.equal(get('mesh-entry-link').textContent, 'Check inactive integrations');
  assert.equal(root.querySelector('[data-mesh-failed]'), null);
  assert.doesNotMatch(get('coverage-rows').textContent, /Migration failed|Unload failed/);
  paths = pathView({ ...failed, state: 'stale' });
  await timers.advance(1);
  assert.ok(get('mesh-entry-link').hidden);
  assert.equal(root.querySelector('.entry-error'), null);
});

test('partial mesh coverage keeps loaded values and explains missing entries', async t => {
  const row = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zigbee', state: 'reported',
    coverage: 'partial', loaded: 1, eligible: 2, lqi: [45, 50] };
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(row) }));
  await tick();
  assert.match(root.querySelector('#coverage-rows').textContent, /Link quality.*1 of 2 entries loaded/i);
  assert.match(root.querySelector('#overview-mesh').textContent, /partial/i);
});

test('mesh availability follows the selected check until eviction and clears on logout', async t => {
  const point = (index, zigbee) => ({ at: empty.at + index * 30, zigbee, matter: 'not_configured', thread_router: 'loaded' });
  let history = [point(-3, 'unavailable'), point(-2, 'partial'), point(-1, 'reported')];
  const { root, setViewer } = mount(t, () => ({ ...empty, mesh_history: {
    at: history.map(point => point.at), zigbee: history.map((point, i) => [i, point.zigbee]),
    thread_router: [[0, 'loaded']],
  } }));
  await tick();
  const tracks = root.querySelector('#mesh-tracks');
  const control = root.querySelector('#mesh-cursor');
  const link = root.getElementById('mesh-history-link');
  assert.equal(link.hidden, false);
  link.click();
  assert.equal(root.activeElement, control);
  assert.equal(tracks.children.length, 2);
  assert.equal(control.value, '2');
  control.value = '1';
  control.dispatchEvent(new dom.window.Event('input'));
  assert.match(control.getAttribute('aria-valuetext'), /Zigbee Partial check.*Thread router Integration loaded/);
  history = [...history.slice(1), point(0, 'reported')];
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(control.value, '0');
  history = history.slice(1);
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(control.value, '1');
  assert.equal(tracks.querySelectorAll('[data-selected]').length, 2);
  assert.doesNotMatch(tracks.textContent, /MHz|dBm|Matter/);
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.equal(tracks.childElementCount, 0);
  assert.equal(control.hasAttribute('aria-valuetext'), false);
  assert.equal(root.querySelector('#mesh-history').hidden, true);
  assert.ok(link.hidden);
});

test('mesh row picks snap across gaps and keep the same check on every track', async t => {
  const timers = controlTimers(t);
  const history = { at: [1, 2, 3, 4], zigbee: [[0, 'reported'], [2, 'partial']], zwave: [[0, 'loaded']] };
  const { root, requests } = mount(t, () => ({ ...empty, mesh_history: history }), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const control = get('mesh-cursor');
  const checkScrolls = trackChartFocus(control);
  const band = root.querySelectorAll('.mesh-band')[1];
  band.getBoundingClientRect = () => ({ left: 10, right: 90, top: 20, bottom: 48 });
  const first = () => ({ left: 10, right: 28 });
  const last = () => ({ left: 72, right: 90 });
  band.firstElementChild.getBoundingClientRect = first;
  band.lastElementChild.getBoundingClientRect = last;
  const pick = (target, clientX, clientY = 34, button = 0) =>
    target.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true, clientX, clientY, button }));
  pick(band.firstElementChild, 11);
  assert.equal(control.value, '0');
  assert.equal(root.activeElement, control);
  pick(band, 50);
  assert.equal(control.value, '2');
  assert.match(control.getAttribute('aria-valuetext'), /Zigbee Partial check, previously Reported/);
  for (const track of root.querySelectorAll('.mesh-band')) assert.ok(track.children[2].hasAttribute('data-selected'));
  pick(band, 91);
  pick(band, 12, 49);
  pick(band, 12, 34, 2);
  pick(band.parentElement, 12);
  assert.equal(control.value, '2');
  band.firstElementChild.getBoundingClientRect = last;
  band.lastElementChild.getBoundingClientRect = first;
  pick(band, 70);
  assert.equal(control.value, '1');
  assert.equal(requests.length, 1);
  history.at.push(5);
  await timers.advance(1);
  assert.equal(control.value, '1');
  checkScrolls('nearest', 'nearest', 'nearest'); // ignore misses and background changes
  assert.equal(root.activeElement, control);
});

test('mesh navigation skips repeated checks, groups simultaneous changes and resumes live updates', async t => {
  const { advance } = controlTimers(t);
  const at = Array.from({ length: 7 }, (_, i) => empty.at + i * 30);
  const history = {
    at, zigbee: [[0, 'reported'], [1, 'reported'], [2, 'partial'], [4, 'reported']],
    zwave: [[0, 'no_data'], [4, 'reported']], thread_router: [[0, 'loaded']],
  };
  const { root, requests } = mount(t, () => ({ ...empty, mesh_history: history }), {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const control = get('mesh-cursor'), back = get('mesh-previous'), latest = get('mesh-latest');
  const output = get('mesh-readout'), tracks = get('mesh-tracks');
  const marks = [...tracks.querySelectorAll('i')];
  assert.match(output.textContent, /^Latest .*Check 7 of 7$/);
  assert.ok(latest.disabled);
  back.focus();
  back.click();
  assert.equal(root.activeElement, control);
  assert.equal(control.value, '4');
  assert.match(output.textContent, /^Selected .*Check 5 of 7$/);
  assert.match(tracks.textContent, /ZigbeePartial check → Reported.*Z-WaveNo readings reported → Reported/);
  assert.match(control.getAttribute('aria-valuetext'), /Check 5 of 7.*Zigbee Reported, previously Partial check.*Z-Wave Reported, previously No readings reported/);
  back.click();
  assert.equal(control.value, '2');
  assert.ok(back.disabled);
  assert.equal(tracks.querySelectorAll('[data-selected]').length, 3);
  assert.equal(requests.length, 1);
  await advance(1);
  assert.ok(marks.every((mark, i) => mark === tracks.querySelectorAll('i')[i]));
  at.push(empty.at + 210);
  await advance(1);
  assert.equal(control.value, '2');
  assert.match(output.textContent, /^Selected .*Check 3 of 8$/);
  latest.focus();
  latest.click();
  assert.equal(root.activeElement, control);
  assert.ok(latest.disabled);
  assert.equal(control.value, '7');
  at.push(empty.at + 240);
  await advance(1);
  assert.equal(control.value, '8');
  back.click();
  control.value = control.max;
  control.dispatchEvent(new dom.window.Event('input'));
  at.push(empty.at + 270);
  await advance(1);
  assert.equal(control.value, '9');
  assert.match(output.textContent, /^Latest .*Check 10 of 10$/);
  assert.equal(requests.length, 5);
});

test('mesh controls recover focus as changes expire and history disappears', async t => {
  const { advance } = controlTimers(t);
  let history = { at: [100, 130, 160], matter: [[0, 'not_loaded'], [1, 'reported']] };
  const { root } = mount(t, () => ({ ...empty, mesh_history: history }), {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const back = get('mesh-previous'), control = get('mesh-cursor');
  back.focus();
  history = { at: [130, 160, 190], matter: [[0, 'reported']] };
  await advance(1);
  assert.ok(back.disabled);
  assert.equal(root.activeElement, control);
  assert.doesNotMatch(get('mesh-tracks').textContent, /→/);
  history = undefined;
  await advance(1);
  assert.equal(root.activeElement, get('coverage-title'));
  assert.ok(get('mesh-history').hidden);
  assert.equal(get('mesh-readout').textContent, '');
  assert.equal(control.hasAttribute('aria-valuetext'), false);
  assert.ok(back.disabled && get('mesh-latest').disabled);
});

test('interrupted mesh checks clear the preview and chart together and recover on a new pass', async t => {
  const reading = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'matter_wifi', state: 'reported',
    basis: 'cache_check', at: empty.at, source: 'Matter server 1', rssi_dbm: [-64, -64], channels: [6] };
  const history = { at: [empty.at - 30, empty.at], matter: [[0, 'reported']] };
  let data = { ...empty, receiver_paths: pathView(reading), mesh_history: history };
  const { root } = mount(t, () => data);
  await tick();
  const get = id => root.getElementById(id);
  assert.match(get('mesh-preview').textContent, /-64 dBm/);
  assert.equal(get('mesh-history').hidden, false);
  get('mesh-history-link').focus();
  data = { ...empty, receiver_paths: pathView(...['zigbee', 'zwave', 'matter', 'thread_router'].map(family => ({
    kind: 'mesh_cache', scope: 'ha_mesh', family, state: 'stale', at: null, basis: null, source: null,
  }))) };
  get('refresh').click();
  await tick();
  assert.equal(get('mesh-preview').hidden, true);
  assert.equal(get('mesh-history').hidden, true);
  assert.equal(get('mesh-tracks').childElementCount, 0);
  assert.ok(get('mesh-history-link').hidden);
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(get('mesh-cursor').hasAttribute('aria-valuetext'), false);
  assert.doesNotMatch(get('coverage-rows').textContent, /server 1|dBm|Channel 6|ago/i);
  assert.equal(get('coverage-rows').children.length, 4);
  for (const row of get('coverage-rows').children) {
    assert.match(row.textContent, /Wait for the next local cache check/);
    assert.equal(row.lastElementChild.textContent, '—');
  }
  data = { ...empty, receiver_paths: pathView({ ...reading, rssi_dbm: [-70, -70] }),
    mesh_history: { at: [empty.at], matter: [[0, 'reported']] } };
  get('refresh').click();
  await tick();
  assert.match(get('mesh-preview').textContent, /-70 dBm/);
  assert.doesNotMatch(get('coverage-rows').textContent, /-64 dBm|Checks paused/);
});

test('mesh history rejects invalid transitions and excessive checks without stale marks', async t => {
  const valid = { at: [empty.at - 30, empty.at], zigbee: [[0, 'reported']] };
  let history = valid;
  const { root } = mount(t, () => ({ ...empty, mesh_history: history }));
  await tick();
  const section = root.querySelector('#mesh-history');
  assert.equal(section.hidden, false);
  for (history of [
    { ...valid, zigbee: [[1, 'reported']] },
    { ...valid, zigbee: [[0, 'reported'], [0, 'partial']] },
    { ...valid, zigbee: [[0, 'private']] },
    { ...valid, matter: [[0, 'reported', 'extra']] },
    { ...valid, matter: [[0, 'reported'], [1, 'partial'], [2, 'reported']] },
    { ...valid, matter: null },
    { ...valid, at: [empty.at, empty.at] },
    { ...valid, at: Array.from({ length: 41 }, (_, i) => empty.at - 40 + i) },
    undefined,
  ]) {
    root.querySelector('#refresh').click();
    await tick();
    assert.equal(section.hidden, true);
    assert.equal(section.querySelectorAll('.mesh-band i').length, 0);
    assert.equal(root.getElementById('mesh-tracks').childElementCount, 0);
    assert.ok(root.getElementById('mesh-history-link').hidden);
    assert.doesNotMatch(section.textContent, /private/);
  }
});

test('ZHA device roles count distinct contributors across both metrics and clear on expiry', async t => {
  const roles = {routers:1,end_devices:2,unknown:1};
  const row = {kind:'mesh_cache', scope:'ha_mesh', family:'zigbee', state:'reported',
    rssi_dbm:[-86,-62], rssi_reports:2, lqi:[0,157], lqi_reports:3, device_roles:roles};
  let paths = pathView(row);
  const {root, setViewer} = mount(t, () => ({...empty, receiver_paths:paths}));
  const views = ['#mesh-preview','#coverage-rows'].map(selector => root.querySelector(selector));
  const refresh = async changes => {
    paths = pathView({...row, ...changes});
    root.querySelector('#refresh').click();
    await tick();
  };
  await tick();
  for (const view of views) assert.match(view.textContent, /Devices with readings · 4.*Routers\s*1.*End devices\s*2.*Unclassified\s*1/);
  const meters = () => [...views[0].querySelectorAll('meter')];
  assert.deepEqual(meters().map(m => [m.value,m.max,m.getAttribute('aria-valuetext')]),
    [[1,4,'1 of 4'],[2,4,'2 of 4'],[1,4,'1 of 4']]);
  for (const bad of [null, [], {...roles, unknown:true}, {...roles, routers:3}, {...roles, end_devices:0},
                     {...roles, private:1}, {routers:0,end_devices:0,unknown:4}]) {
    await refresh({device_roles:bad});
    for (const view of views) {
      assert.match(view.textContent, /Signal -86 to -62 dBm/);
      assert.doesNotMatch(view.textContent, /Devices with readings|Unclassified|private/);
    }
  }
  for (const change of [{state:'stale'}, {state:'no_data'}, {family:'matter_wifi'}, {lqi_reports:null}, {lqi:[-1,2]}]) {
    await refresh(change);
    for (const view of views) assert.doesNotMatch(view.textContent, /Devices with readings|Unclassified/);
  }
  await refresh({});
  setViewer({id:'limited',is_admin:false});
  await tick();
  for (const view of views) assert.doesNotMatch(view.textContent, /Devices with readings|Unclassified/);
});

test('Zigbee explains only displayed fields and keeps device counts separate from Matter nodes', async t => {
  const timers = controlTimers(t);
  const zigbee = {kind:'mesh_cache', scope:'ha_mesh', family:'zigbee', state:'reported',
    lqi:[0,157], lqi_reports:7, rssi_dbm:[-86,-62], rssi_reports:3, tx_power_dbm:0,
    device_roles:{routers:2,end_devices:5,unknown:1}};
  const matter = {...zigbee, family:'matter_wifi', rssi_reports:1};
  let paths = pathView(zigbee, matter);
  const {root, requests} = mount(t, () => ({...empty,receiver_paths:paths}));
  await tick();
  const guide = root.getElementById('zigbee-guide');
  const terms = () => [...guide.querySelectorAll('dt')].map(term => term.textContent);
  const summary = guide.querySelector('summary');
  summary.focus();
  summary.click();
  assert.ok(guide.open && !guide.hidden);
  assert.equal(requests.length, 1);
  assert.deepEqual(terms(), ['Device counts','Signal','Link quality','Devices with readings','Transmit setting']);
  assert.match(guide.textContent, /RSSI.*LQI.*once.*power/);
  assert.doesNotMatch(root.getElementById('matter-guide').textContent, /Device counts|LQI|Transmit setting/);
  for (const id of ['mesh-preview','coverage-rows']) {
    assert.deepEqual([...root.getElementById(id).querySelectorAll('.node-reading')].map(el => el.textContent),
      ['Signal -86 to -62 dBm 3 devices','Link quality 0 to 157 7 devices','Signal -86 to -62 dBm 1 node']);
  }
  paths = pathView({...zigbee,lqi:[-1,300],tx_power_dbm:99,rssi_reports:null});
  await timers.advance(1);
  assert.deepEqual(terms(), ['Signal']);
  assert.ok(guide.open && root.getElementById('matter-guide').hidden);
  paths = pathView(matter);
  await timers.advance(1);
  assert.ok(!guide.open && guide.hidden);
  assert.deepEqual(terms(), []);
  assert.equal(root.activeElement.id, 'go-sources');
});

test('ZHA settings stay separate from received signal and survive only current checks', async t => {
  const row = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zigbee', state: 'reported', basis: 'cache_check',
    rssi_dbm: [-86, -86], lqi: [0, 157], rssi_reports: 1, lqi_reports: 3, network_channel: 15, tx_power_dbm: 0 };
  let paths = pathView(row);
  const { root, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const preview = root.querySelector('#mesh-preview');
  const evidence = () => root.querySelector('#coverage-rows').textContent;
  assert.match(preview.textContent, /Signal -86 dBm.*1 device.*Link quality 0 to 157.*3 devices/);
  assert.match(preview.textContent, /Network channel 15.*Transmit setting 0 dBm/);
  assert.match(evidence(), /Network channel 15.*Transmit setting 0 dBm/);
  assert.equal(root.querySelector('#measure-power').textContent, 'No report');
  for (const state of ['no_data','stale','unavailable']) {
    paths = pathView({ ...row, state });
    root.querySelector('#refresh').click();
    await tick();
    assert.equal(preview.hidden, true);
    const setup = root.querySelector('#setup-preview');
    assert.equal(setup.hidden, state !== 'no_data');
    assert.doesNotMatch(setup.textContent + evidence(), /Signal -86|Link quality 0/);
    if (state === 'no_data') assert.match(evidence(), /Network channel 15.*Transmit setting 0 dBm.*No readings/);
    else assert.doesNotMatch(evidence(), /Network channel|Transmit setting/);
  }
  paths = pathView({ ...row, network_channel: 27, tx_power_dbm: 255, rssi_reports: true, lqi_reports: 257 });
  root.querySelector('#refresh').click();
  await tick();
  assert.doesNotMatch(evidence(), /Network channel|Transmit setting|devices/);
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.equal(preview.childElementCount, 0);
  assert.equal(evidence(), '');
});

test('Z-Wave controller configuration is distinct from measured power and disappears on disconnect', async t => {
  const info = {long_range:true,auto_channel:true,channel:255,max_tx_dbm:12.3,lr_bytes:150,explorer_bytes:46};
  const row = {kind:'mesh_cache', scope:'ha_mesh', family:'zwave', source:'Controller 1',
    state:'no_data', controller_info:info};
  let paths = pathView(row);
  const {root, setViewer} = mount(t, () => ({...empty, receiver_paths:paths}));
  const get = id => root.getElementById(id);
  const refresh = async changes => {
    paths = pathView({...row, ...changes});
    get('refresh').click();
    await tick();
  };
  await tick();
  assert.equal(get('mesh-preview').hidden, true);
  assert.equal(get('signal-status').textContent, 'No recent mesh readings');
  assert.match(get('setup-preview').textContent, /Controller 1.*No readings.*Long Range supported.*Long Range channel Auto.*12.3 dBm.*150 bytes.*46 bytes/);
  assert.equal(get('measure-power').textContent, 'No report');
  get('go-sources').click();
  assert.equal(root.activeElement.id, 'paths-table');
  assert.match(get('coverage-rows').textContent, /Long Range channel Auto/);
  assert.deepEqual([...get('setup-preview').querySelectorAll('dd')].map(el => el.textContent),
    ['supported', 'Auto', '12.3 dBm', '150 bytes', '46 bytes']);
  for (const [channel, label] of [[0,'unavailable in configured region'],[1,'channel A'],[2,'channel B'],[255,'channel Auto']]) {
    await refresh({state:'reported',rx:0,controller_info:{...info,channel,max_tx_dbm:30}});
    assert.ok(get('mesh-preview').textContent.includes(label));
    assert.match(get('mesh-preview').textContent, /Received 0.*Saved controller settings.*30 dBm/);
    assert.equal(get('measure-power').textContent, 'No report');
  }
  await refresh({controller_info:{...info,long_range:false}});
  assert.match(get('setup-preview').textContent, /Long Range unsupported.*46 bytes/);
  assert.doesNotMatch(get('coverage-rows').textContent, /Long Range channel|dBm|150 bytes/);
  await refresh({controller_info:{...info,auto_channel:false,channel:255,max_tx_dbm:12.34,lr_bytes:256}});
  assert.match(get('coverage-rows').textContent, /Auto selection unsupported/);
  assert.doesNotMatch(get('coverage-rows').textContent, /channel Auto|dBm|256 bytes/);
  for (const changes of [{state:'stale'}, {state:'unavailable'}, {source:null}, {family:'zigbee'},
      {controller_info:{long_range:1,channel:1,max_tx_dbm:0,explorer_bytes:'private'}}]) {
    await refresh(changes);
    assert.doesNotMatch(get('coverage-rows').textContent + get('setup-preview').textContent, /Long Range|dBm|private|payload limit/);
  }
  await refresh({});
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.equal(get('coverage-rows').textContent + get('setup-preview').textContent,'');
});

test('Z-Wave channel status wins over a number, and an average needs its own reading', async t => {
  const row = {kind:'mesh_cache', scope:'ha_mesh', family:'zwave', source:'Controller 1',
    state:'reported', background_dbm:[[3,0],[1,-82]], background_average_dbm:[[0,-73],[1,-93]],
    background_status:[[1,'saturated'],[2,'unavailable']]};
  let paths = pathView(row);
  const {root} = mount(t, () => ({...empty, receiver_paths:paths}));
  await tick();
  const views = ['#mesh-preview','#coverage-rows'].map(selector => root.querySelector(selector));
  for (const view of views) {
    assert.deepEqual([...view.querySelectorAll('.controller-values > div')].map(pair => pair.textContent),
      ['Channel 1 receiver saturated','Channel 2 unavailable','Channel 3 0 dBm']);
    assert.doesNotMatch(view.textContent, /average|Driver update|Counts start|Channel 0|-82|-93/);
  }
  const guide = () => views[1].querySelector('.path-guide').textContent;
  assert.match(guide(), /Channel numbers.*radio frequency/);
  assert.doesNotMatch(guide(), /counts|traffic|messages/i);
  paths = pathView({...row, background_dbm:[], background_status:[], rx:0, tx:5, dropped_rx:1, dropped_tx:0});
  root.querySelector('#refresh').click();
  await tick();
  for (const view of views) {
    assert.deepEqual([...view.querySelectorAll('.controller-values > div')].map(pair => pair.textContent),
      ['Received 0','Sent 5','Dropped on receipt 1','Couldn’t send 0']);
    assert.match(view.textContent, /Counts start/);
    assert.doesNotMatch(view.textContent, /dBm|saturated|background signal/);
  }
  assert.match(guide(), /messages between the driver and the controller/);
  assert.doesNotMatch(guide(), /Channel numbers/);
  paths = pathView({...row, background_dbm:[], background_status:[], tx:true});
  root.querySelector('#refresh').click();
  await tick();
  assert.doesNotMatch(guide(), /Channel numbers|messages between/);
  assert.equal(views[1].querySelector('[data-current-mesh]'), null);
});

test('Z-Wave background values, driver estimates and host counters keep distinct meanings', async t => {
  const row = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zwave', source: 'Controller 1',
    state: 'reported', basis: 'cache_check', check_age_s: 2, at: empty.at,
    background_dbm: [[0, 124], [2, -95], [3, 125]], background_average_dbm: [[0, -89], [1, 0], [2, -94.5]],
    background_status: [[1, 'saturated'], [3, 'no_signal'], [5, 'private-fixture']],
    background_updated_ms: 1800000000000, nak: 1, can: 2, timeout_ack: 3, timeout_response: 4, timeout_callback: 5 };
  let paths = pathView(row);
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const evidence = () => root.querySelector('#coverage-rows').textContent;
  const preview = root.querySelector('#mesh-preview');
  for (const view of [preview, root.querySelector('#coverage-rows')]) {
    const groups = [...view.querySelectorAll('.controller-values')];
    assert.deepEqual(groups.map(group => group.getAttribute('aria-label')), ['Saved background signal','Controller link errors']);
    assert.deepEqual([...groups[0].children].map(pair => [...pair.children].map(el => el.textContent)), [
      ['Channel 0', '124 dBm', 'Estimated average -89 dBm'],
      ['Channel 1', 'receiver saturated'],
      ['Channel 2', '-95 dBm', 'Estimated average ' + (-94.5).toLocaleString() + ' dBm'],
      ['Channel 3', 'no signal detected'],
    ]);
    assert.match(view.textContent, /controller link and can’t measure wireless packet loss/);
  }
  assert.match(evidence(), /Channel numbers.*Driver update.*Cache checked 2 s ago/);
  assert.match(evidence(), /Rejected messages 1.*Message collisions 2.*No acknowledgement 3.*Response timeouts 4.*Callback timeouts 5/);
  assert.doesNotMatch(evidence(), /125 dBm|Channel 1 0 dBm|private-fixture|%/);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  paths = pathView({ ...row, background_updated_ms: Number.MAX_SAFE_INTEGER, background_dbm: [[0, true]],
    background_status: [[0, 'private-fixture']], nak: true, can: -1 });
  root.querySelector('#refresh').click();
  await tick();
  assert.doesNotMatch(evidence(), /Driver update|average|private-fixture|Rejected|collisions/);
  paths = pathView({ ...row, state: 'stale' });
  root.querySelector('#refresh').click();
  await tick();
  assert.doesNotMatch(root.querySelector('#page-overview').textContent + evidence(), /Driver update|average|saturated|No acknowledgement|124 dBm/);
});

test('mesh sources show cached units and never imply measured spectrum', async t => {
  const observation = { kind: 'mesh_cache', scope: 'ha_mesh', state: 'reported', basis: 'cache_check', at: empty.at + 60, check_age_s: 5 };
  let paths = pathView(
    { ...observation, family: 'zigbee', rssi_dbm: [-78, -54], lqi: [0, 192] },
    { ...observation, family: 'zwave', source: 'Controller 1', rx: 0, background_dbm: [[0, -96], [1, 127]] },
    { ...observation, family: 'matter_thread', source: 'Matter server 1', channels: [20], cca_reports: 1, cca_errors: [0, 9], busy_errors: [0, 3], fcs_errors: [4, 4] },
    { ...observation, family: 'matter_ethernet', wired_reports: 1 },
    { ...observation, family: 'thread_router', state: 'loaded', routers: 1 },
    { ...observation, family: 'matter_wifi', channels: [6, 11], channels_truncated: true, rssi_dbm: [-121, -5], beacons_lost: [0, 0], beacons_received: [12, 12] },
  );
  const { root, setViewer } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const rows = root.querySelector('#coverage-rows');
  assert.equal(rows.childElementCount, 6);
  assert.match(rows.children[2].textContent, /Busy channel errors 0 to 3.*Frame check failures 4/);
  assert.match(rows.children[5].textContent, /Channels 6, 11.*more.*Beacons lost 0.*Beacons received 12/);
  assert.doesNotMatch(rows.children[5].textContent, /RSSI|dBm|%/);
  assert.match(rows.children[0].textContent, /Zigbee.*Signal.*dBm.*Link quality.*192.*Cache checked 5 s ago/);
  assert.match(rows.children[1].textContent, /Z-Wave.*Channel 0.*96 dBm.*Received 0/);
  assert.doesNotMatch(rows.children[1].textContent, /Channel 1|127 dBm/);
  assert.match(rows.children[2].textContent, /Matter · Thread.*Channel 20.*Failed channel checks.*9/);
  assert.match(rows.children[3].textContent, /Matter · Ethernet.*Wired/);
  assert.match(rows.children[4].textContent, /Thread border router.*Integration loaded/);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  paths = pathView({ ...observation, family: 'zigbee', state: 'stale', rssi_dbm: [-78, -54] });
  root.querySelector('#refresh').click();
  await tick();
  assert.match(rows.textContent, /Zigbee.*Stale.*Cache checked/);
  assert.doesNotMatch(rows.textContent, /dBm|Link quality/);
  setViewer({ id: 'other-viewer', is_admin: false });
  await tick();
  assert.equal(rows.childElementCount, 0);
});

test('receiver times distinguish the Home Assistant update, check and reading', async t => {
  const report = { kind: 'ha_signal', scope: 'ha_entity', state: 'reported', basis: 'ha_report', signal_dbm: -67 };
  const scanner = { kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'reported', at: empty.at };
  const paths = pathView(
    { ...report, source: 'HA signal 1', at: empty.at + 0.1 },
    { ...report, source: 'HA signal 2', at: empty.at - 90061 },
    { ...scanner, source: 'BLE scanner 1', check_age_s: 0, selected_age_s: 47 },
    { ...scanner, source: 'BLE scanner 2', check_age_s: -1, selected_age_s: 60.01 },
    { kind: 'mesh_cache', scope: 'ha_mesh', basis: 'cache_check', state: 'reported', at: empty.at, check_age_s: null },
  );
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const rows = [...root.querySelector('#coverage-rows').children];
  assert.deepEqual(rows.map(row => row.cells[3].textContent), [
    'Timestamp is ahead of Home Assistant', 'Received by Home Assistant 1 d 1 h 1 min 1 s ago',
    'Checked just now', 'Time unknown', 'Time unknown',
  ]);
  assert.match(rows[2].textContent, /Report received 47 s ago/);
  assert.doesNotMatch(rows[3].textContent, /Report received/);
});

test('only confirmed disabled signal sensors offer Entities in automatic mode', async t => {
  const timers = controlTimers(t);
  const hint = { kind: 'ha_signal', scope: 'ha_entity', state: 'waiting', disabled_signal: true, source: null, at: null, basis: null };
  let paths = pathView(hint);
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const get = id => root.getElementById(id);
  const action = get('sensor-disabled-link');
  assert.equal(get('overview-sensor-row').hidden, false);
  assert.equal(get('overview-sensors').textContent, 'Disabled sensor found');
  assert.match(get('sensor-limit').textContent, /Filter by Disabled/);
  assert.equal(action.getAttribute('href'), '/config/entities');
  assert.equal(action.hidden, false);
  assert.equal(get('sensor-gap-link').hidden, true);
  assert.equal(get('sensor-settings').hidden, true);
  assert.equal(get('sensor-preview').hidden, true);
  assert.equal(get('sensor-entities-link').hidden, false);
  assert.equal(get('coverage-rows').firstElementChild.cells[2].textContent, 'Disabled sensor found');
  assert.equal(requests.length, 1);
  action.focus();
  for (const change of [{ disabled_signal: 'yes' }, { selected: true }, { source: 'HA signal 1' },
    { state: 'disabled' }, { kind: 'ha_signal_db' }, { at: empty.at }, { scope: 'relay' }]) {
    paths = pathView({ ...hint, ...change });
    await timers.advance(1);
    assert.equal(get('overview-sensor-row').hidden, true);
    assert.equal(get('coverage-rows').querySelector('.sensor-action'), null);
    assert.equal(action.hidden, true);
    assert.doesNotMatch(get('coverage-rows').textContent, /Disabled sensor found/);
  }
  assert.equal(root.activeElement, get('go-sources'));
  paths = pathView(signalPair(1, -60, -64));
  await timers.advance(1);
  assert.equal(action.hidden, true);
  assert.equal(get('overview-sensors').textContent, '1 recent report');
});

test('waiting signal sensors give passive entity guidance without changing other reports or search results', async t => {
  const timers = controlTimers(t);
  const sensor = { kind:'ha_signal', scope:'ha_entity', state:'waiting', source:null, at:null, basis:'ha_report' };
  let paths = pathView(sensor, { ...sensor, scope:'relay' }, { kind:'wifi_cache', scope:'core', state:'waiting' });
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths:paths }), {}, false, 'sources');
  await tick();
  const rows = root.getElementById('coverage-rows');
  const guide = index => rows.children[index].querySelector('.path-guide').textContent;
  assert.match(guide(0), /Settings → Devices & services → Entities/);
  assert.match(guide(0), /disabled/i);
  assert.match(guide(0), /dBm or dB/);
  assert.equal(rows.querySelector('a, button, input, [role="button"]'), null);
  assert.equal(guide(1), 'The first update will appear here.');
  assert.equal(guide(2), 'The first update will appear here.');
  const filter = root.getElementById('path-filter');
  for (const term of ['Entities', 'disabled', 'dBm']) {
    filter.value = term;
    filter.dispatchEvent(new dom.window.Event('input'));
    assert.equal(rows.querySelector('tr:not([hidden])'), null, term);
  }
  root.getElementById('path-clear').click();
  assert.equal(requests.length, 1);
  paths = pathView({ ...sensor, state:'disabled', basis:null });
  await timers.advance(1);
  assert.match(guide(0), /“Signal strength sensors” in Spectrum Observatory settings/);
  assert.doesNotMatch(guide(0), /Entities|dBm/);
  paths = pathView(signalPair(1, -62, -68));
  await timers.advance(1);
  assert.equal(rows.querySelector('.path-guide'), null);
  assert.equal(requests.length, 3);
});

test('receiver paths show only reported finite HA signal strength without implying measured RF', async t => {
  const report = { kind: 'ha_signal', scope: 'ha_entity', source: 'HA signal 1', state: 'reported', at: empty.at - 3, basis: 'ha_report', signal_dbm: -67 };
  let paths = pathView(report);
  const { root } = mount(t, () => ({ ...empty, receiver_paths: paths }));
  await tick();
  const rows = root.querySelector('#coverage-rows');
  assert.equal(root.querySelector('#paths-table').hidden, false);
  const [source, evidence, state, when] = rows.firstElementChild.cells;
  assert.equal(source.firstChild.textContent, 'HA signal 1');
  assert.equal(source.querySelector('.muted').textContent, 'Home Assistant sensor');
  assert.equal(evidence.firstChild.textContent, 'Signal strength');
  assert.equal(evidence.querySelector('.muted').textContent, '-67 dBm');
  assert.equal(state.textContent, 'Reported');
  assert.equal(when.textContent, 'Received by Home Assistant 3 s ago');
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.equal(root.querySelector('#trace path.current'), null);
  assert.equal(root.querySelector('#signal-status').textContent, '1 signal sensor is reporting');
  assert.match(root.querySelector('#signal-detail').textContent, /same sensor.*−60\s*dBm is stronger than −80\s*dBm/);

  paths = pathView(
    { ...report, state: 'stale', method: 'iw' },
    { ...report, source: null, state: 'unavailable', signal_dbm: -81 },
    { ...report, source: 'HA signal 2', signal_dbm: '-72' },
    { ...report, source: 'HA signal 3', signal_dbm: Infinity },
  );
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(rows.childElementCount, 4);
  assert.match(rows.children[0].textContent, /Stale/);
  assert.equal(rows.children[1].cells[0].firstChild.textContent, 'Home Assistant sensor');
  assert.match(rows.children[1].cells[0].querySelector('.path-guide').textContent, /source sensor/);
  assert.match(rows.children[1].textContent, /Not accessible/);
  for (const row of rows.children) assert.equal(row.cells[1].textContent, 'Signal strength');
  assert.doesNotMatch(rows.textContent, /-67|-81|-72|Infinity|dBm|Measured|MHz/);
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
  table.focus();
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
  assert.match(status.textContent, /No sources are listed in this table/);
  rows = [null, {kind:'unknown',scope:'core'}];
  await timers.advance(1);
  assert.match(status.textContent, /couldn’t read the receiver list/);
  assert.match(root.querySelector('#radio-rows').textContent, /desk.*LQI 0/);
  assert.ok(root.querySelector('#path-tools').hidden);
});

test('receiver paths do not treat an unknown schema as zero devices', async t => {
  const { root } = mount(t, () => ({ ...empty, receiver_paths: { version: 2, rows: [powerPath('unsupported', 4)] } }));
  await tick();
  assert.equal(root.querySelector('#paths-table').hidden, true);
  assert.equal(root.querySelector('#coverage-rows').childElementCount, 0);
  assert.match(root.querySelector('#paths-empty').textContent, /couldn’t read the receiver list.*Refresh/i);
});

test('a snapshot deadline clears ages and permits a fresh retry that a late reply cannot replace', async t => {
  const { calls, root, refresh, poll, expire, deadlines } = stalledPanel(t);
  const old = { ...live, receiver_paths: pathView(powerPath('old', 45)) };
  const rows = root.querySelector('#coverage-rows');
  calls[0].resolve(old);
  await tick();
  assert.match(rows.textContent, /old.*45 s ago/);
  refresh.click();
  poll();
  assert.equal(calls.length, 2);
  assert.equal(refresh.disabled, true);
  expire();
  assert.equal(rows.childElementCount, 0);
  assert.equal(root.querySelector('#as-of').textContent, '');
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.equal(refresh.disabled, false);
  refresh.click();
  calls[2].resolve({ ...empty, receiver_paths: pathView(powerPath('fresh', 1)) });
  await tick();
  assert.match(rows.textContent, /fresh.*1 s ago/);
  const fresh = rows.firstChild;
  calls[1].resolve(old);
  await tick();
  assert.equal(rows.firstChild, fresh);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.equal(refresh.disabled, false);
  assert.equal(deadlines.size, 0);
  assert.equal(calls.length, 3);
});

test('an overdue reply is discarded even when its timer callback was delayed', async t => {
  let now = 0;
  t.mock.method(performance, 'now', () => now);
  const { calls, root, refresh, deadlines } = stalledPanel(t);
  now = 8001;
  calls[0].resolve({ ...live, receiver_paths: pathView(powerPath('overdue', 12)) });
  await tick();
  assert.equal(root.querySelector('#coverage-rows').childElementCount, 0);
  assert.match(root.querySelector('#rf-empty').textContent, /did not respond/i);
  assert.equal(refresh.disabled, false);
  assert.equal(deadlines.size, 0);
});

test('a late error cannot release the retry lock or cancel its deadline', async t => {
  const { calls, root, refresh, expire, deadlines } = stalledPanel(t);
  expire();
  refresh.click();
  const message = root.querySelector('#rf-empty').textContent;
  calls[0].reject(Error('late'));
  await tick();
  assert.equal(root.querySelector('#rf-empty').textContent, message);
  assert.equal(refresh.disabled, true);
  expire();
  assert.equal(refresh.disabled, false);
  assert.equal(deadlines.size, 0);
});

test('repeated timeouts, polls and clicks never exceed two unsettled calls', async t => {
  const { calls, root, refresh, poll, expire, deadlines } = stalledPanel(t, 'spectrum');
  expire();
  poll();
  assert.equal(calls.length, 2);
  expire();
  assert.match(root.querySelector('#signal-status').textContent, /waiting.*Home Assistant/i);
  for (let i = 0; i < 10; i++) {
    poll();
    refresh.click();
  }
  assert.equal(calls.length, 2);
  assert.equal(deadlines.size, 0);
  calls[0].resolve(live);
  await tick();
  assert.equal(calls.length, 2);
  assert.equal(refresh.disabled, false);
  poll();
  assert.equal(calls.length, 3);
  expire();
  poll();
  assert.equal(calls.length, 3);
  calls[1].reject(Error('late'));
  await tick();
  refresh.click();
  calls[3].resolve(live);
  await tick();
  assert.equal(root.querySelector('#rf-body').hidden, false);
  assert.equal(deadlines.size, 0);
});

test('a queued selection survives timeout and never filters receiver paths', async t => {
  const { calls, requests, root, refresh, expire } = stalledPanel(t, 'spectrum');
  const snapshot = { ...live, sweep_sources: [{ id: 'wide', state: 'fresh' }],
    receiver_paths: pathView(powerPath('sdr', 2), powerPath('garage', 5)) };
  calls[0].resolve(snapshot);
  await tick();
  refresh.click();
  for (const [id, value] of [['receiver', 'garage'], ['sweep-source', 'wide']]) {
    const select = root.getElementById(id);
    select.value = value;
    select.dispatchEvent(new dom.window.Event('change'));
  }
  assert.equal(calls.length, 2);
  expire();
  assert.equal(calls.length, 3);
  assert.equal(requests[2].source, 'garage');
  assert.equal(requests[2].view, 'power');
  assert.equal(requests[2].sweep_source, undefined);
  calls[2].resolve({ ...snapshot, power: null });
  await tick();
  assert.equal(root.querySelector('#receiver').value, 'garage');
  assert.equal(root.querySelector('#sweep-source').value, 'wide');
  assert.match(root.querySelector('#coverage-rows').textContent, /sdr.*garage/);
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.equal(calls.length, 3);
});

test('a queued selection resumes once when a stalled export frees a slot, without polling', async t => {
  const { calls, requests, root, refresh, expire, deadlines } = stalledPanel(t, 'spectrum');
  calls[0].resolve({ ...live, recent_rises: [exportRise] });
  await tick();
  root.querySelector('#rises-rows button').click();
  expire();
  refresh.click();
  const select = root.querySelector('#receiver');
  for (const source of ['sdr', 'garage']) {
    select.value = source;
    select.dispatchEvent(new dom.window.Event('change'));
  }
  expire();
  assert.equal(calls.length, 3);
  assert.equal(deadlines.size, 0);
  calls[1].reject(Error('late export'));
  await tick();
  assert.equal(calls.length, 4);
  assert.equal(requests[3].source, 'garage');
  calls[2].resolve(live);
  calls[3].resolve({ ...live, power: null });
  await tick();
  assert.equal(select.value, 'garage');
  assert.equal(root.querySelector('#rf-body').hidden, true);
  assert.equal(calls.length, 4);
  assert.equal(deadlines.size, 0);
});

for (const connection of [{}, null]) {
  test(`replacement panels share two slots on ${connection ? 'the same connection' : 'the fallback connection'}`, async t => {
    const { deadlines, polls } = controlTimers(t);
    const calls = [];
    const start = () => mount(t, () => new Promise(resolve => calls.push(resolve)), connection);
    const old = [];
    for (let i = 0; i < 4; i++) {
      const panel = start();
      panel.node.remove();
      old.push(panel.root);
    }
    const current = start();
    assert.equal(calls.length, 2);
    assert.match(current.root.getElementById('signal-detail').textContent,
      /Earlier requests are still open.*try again automatically/);
    assert.equal(polls.size, 1);
    assert.equal(deadlines.size, 0);
    calls[0]({ ...live, receiver_paths: pathView(powerPath('obsolete', 5)) });
    await tick();
    assert.equal(calls.length, 3);
    assert.equal(current.requests.length, 1);
    calls[1](live);
    calls[2]({ ...empty, receiver_paths: pathView(powerPath('current', 1)) });
    await tick();
    assert.match(current.root.querySelector('#coverage-rows').textContent, /current/);
    for (const root of old) assert.equal(root.querySelector('#as-of').textContent, '');
    assert.equal(calls.length, 3);
    assert.equal(deadlines.size, 0);
  });
}

test('moving a waiting panel to a new connection leaves the old slots on the original connection', async t => {
  const { expire } = controlTimers(t);
  const connection = {};
  const calls = [];
  const response = () => new Promise(resolve => calls.push(resolve));
  const first = mount(t, response, connection);
  expire();
  first.root.querySelector('#refresh').click();
  first.node.remove();
  const next = mount(t, response, connection, false, 'spectrum');
  assert.equal(calls.length, 2);
  next.node.hass = { user: adminViewer, connection: {}, callWS: response };
  assert.equal(calls.length, 3);
  calls[2]({ ...live, view: 'power' });
  await tick();
  calls[0](empty);
  calls[1](empty);
  await tick();
  assert.equal(calls.length, 3);
  assert.equal(next.root.querySelector('#rf-body').hidden, false);
});

test('detachment cancels timers and reattachment cannot revive an old snapshot', async t => {
  const { node, calls, root, deadlines, polls, refresh } = stalledPanel(t);
  node.remove();
  assert.equal(deadlines.size, 0);
  assert.equal(polls.size, 0);
  dom.window.document.body.append(node);
  assert.equal(calls.length, 2);
  calls[0].resolve({ ...live, receiver_paths: pathView(powerPath('detached', 9)) });
  await tick();
  assert.equal(root.querySelector('#coverage-rows').childElementCount, 0);
  assert.equal(refresh.disabled, true);
  assert.equal(deadlines.size, 1);
  calls[1].resolve(empty);
  await tick();
  assert.equal(refresh.disabled, false);
  assert.equal(deadlines.size, 0);
});

test('a same-viewer reconnect invalidates the old request but ordinary hass updates do not', async t => {
  const { node, calls, setViewer, root, deadlines } = stalledPanel(t);
  setViewer(adminViewer);
  assert.equal(calls.length, 1);
  node.hass = null;
  assert.equal(deadlines.size, 0);
  setViewer(adminViewer);
  assert.equal(calls.length, 2);
  calls[1].resolve({ ...empty, receiver_paths: pathView(powerPath('reconnected', 1)) });
  await tick();
  calls[0].resolve(live);
  await tick();
  assert.match(root.querySelector('#coverage-rows').textContent, /reconnected/);
  assert.equal(deadlines.size, 0);
});

test('switching away and back cannot revive the first viewer request or bypass the call limit', async t => {
  const { root, calls, setViewer, refresh, deadlines } = stalledPanel(t);
  setViewer({ id: 'other', is_admin: true });
  setViewer(adminViewer);
  assert.equal(calls.length, 2);
  assert.equal(deadlines.size, 0);
  calls[0].resolve({ ...live, receiver_paths: pathView(powerPath('old session', 15)) });
  await tick();
  assert.equal(root.querySelector('#coverage-rows').childElementCount, 0);
  refresh.click();
  calls[2].resolve({ ...empty, receiver_paths: pathView(powerPath('new session', 1)) });
  await tick();
  calls[1].reject(Error('old viewer'));
  await tick();
  assert.match(root.querySelector('#coverage-rows').textContent, /new session/);
});

test('receiver paths clear on a role change and ignore the previous account response', async t => {
  let resolvePending, block = false;
  const paths = pathView({ kind: 'radio_metrics', scope: 'relay', source: 'private-fixture', state: 'reported', medium: 'example-fsk', at: empty.at, basis: 'sample' });
  const snapshot = { ...empty, receiver_paths: paths };
  const { root, setViewer } = mount(t, () => block ? new Promise(resolve => { resolvePending = resolve; }) : snapshot);
  await tick();
  assert.match(root.querySelector('#coverage-rows').textContent, /private-fixture/);
  block = true;
  root.querySelector('#refresh').click();
  assert.equal(typeof resolvePending, 'function');
  const finishPrevious = resolvePending;
  block = false;
  setViewer({ id: adminViewer.id, is_admin: false });
  assert.equal(root.querySelector('#coverage-rows').childElementCount, 0);
  finishPrevious(snapshot);
  await tick();
  assert.equal(root.querySelector('#paths-table').hidden, true);
  assert.match(root.querySelector('#paths-empty').textContent, /administrator/i);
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
  assert.match(root.querySelector('#signal-status').textContent, /No recent radio readings|Recorded survey only/);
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
  assert.match(root.querySelector('#rises-title').parentElement.textContent, /can’t tell you what caused the increase/i);
  assert.match(root.querySelector('#signal-status').textContent, /No recent radio readings/);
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
  assert.match(rows.textContent, /no matching reports saved/i);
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

test('event receiver filter keeps exact IDs through reorder, eviction and return without fetching', async t => {
  const { advance } = controlTimers(t);
  const other = { ...exportRise, evidence_id: 'b'.repeat(32), source: 'Receiver-1' };
  const older = { ...exportRise, evidence_id: 'c'.repeat(32), measured_at: empty.at - 60 };
  let events = [other, exportRise, older];
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, recent_rises: events }), {}, false, 'events');
  await tick();
  const get = id => root.getElementById(id);
  const picker = get('event-receiver'), reset = get('events-all'), rows = get('rises-rows');
  const select = id => {
    picker.focus();
    picker.value = id;
    picker.dispatchEvent(new dom.window.Event('change'));
  };
  const ids = () => [...rows.querySelectorAll('button')].map(button => button.dataset.evidenceId);
  assert.equal(picker.options.length, 3);
  assert.equal(picker.nextElementSibling.textContent, 'All receivers');
  assert.equal(get('event-count').textContent, '3 events');
  assert.ok(reset.hidden && get('evidence-privacy').hidden);
  select(exportRise.source);
  assert.equal(root.activeElement, picker);
  assert.equal(picker.nextElementSibling.textContent, exportRise.source);
  assert.equal(get('event-count').textContent, '2 of 3 events');
  assert.deepEqual(ids(), [exportId, older.evidence_id]);
  assert.equal(requests.length, 1);
  events = [older, other, exportRise];
  await advance(1);
  assert.deepEqual(ids(), [older.evidence_id, exportId]);
  rows.querySelector('button').focus();
  events = [other];
  await advance(1);
  assert.equal(root.activeElement, picker);
  assert.equal(picker.value, exportRise.source);
  assert.deepEqual(ids(), []);
  assert.ok(get('rises-table').hidden && get('events-next').hidden && get('events-settings').hidden);
  assert.equal(get('rises-empty').textContent, 'No saved events from this receiver.');
  assert.equal(get('rises-title').textContent, 'Power events');
  assert.ok(!reset.hidden);
  events = [other, exportRise];
  await advance(1);
  assert.deepEqual(ids(), [exportId]);
  const before = requests.length;
  reset.focus();
  reset.click();
  assert.equal(root.activeElement, picker);
  assert.deepEqual(ids(), [other.evidence_id, exportId]);
  assert.equal(requests.length, before);
  select(other.source);
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.ok(get('event-filter').hidden);
  assert.equal(picker.options.length, 0);
  assert.equal(picker.nextElementSibling.textContent, '');
  assert.equal(get('event-count').textContent, '');
  setViewer(adminViewer);
  await tick();
  assert.equal(picker.value, '');
  assert.deepEqual(ids(), [other.evidence_id, exportId]);
});

test('filtering a full event history keeps older rows without downloads and recovers when the picker closes', async t => {
  const { advance } = controlTimers(t);
  const legacy = { ...exportRise, source: 'old', evidence_id: undefined, measured_at: empty.at - 500 };
  let events = Array.from({ length: 23 }, (_, i) => ({
    ...exportRise, measured_at: empty.at - i * 10, evidence_id: i.toString(16).padStart(32, '0'),
  }));
  events.push(legacy);
  const { root, requests } = mount(t, () => ({ ...empty, recent_rises: events }), {}, false, 'events');
  await tick();
  const get = id => root.getElementById(id);
  const picker = get('event-receiver');
  picker.value = 'old';
  picker.dispatchEvent(new dom.window.Event('change'));
  assert.equal(get('event-count').textContent, '1 of 24 events');
  assert.equal(get('rises-rows').firstElementChild.cells[1].textContent, 'old');
  assert.ok(get('evidence-column').hidden && get('evidence-tools').hidden);
  assert.equal(get('rises-rows').querySelector('button'), null);
  events = [exportRise];
  await advance(1);
  get('events-all').focus();
  get('events-all').click();
  assert.equal(root.activeElement, get('rises-table'));
  assert.ok(get('event-filter').hidden);
  assert.equal(picker.options.length, 0);
  assert.equal(get('rises-rows').querySelector('button').dataset.evidenceId, exportId);
  assert.equal(requests.length, 2);
});

test('event receiver filter retires excluded requests and downloads, preserving a matching review', async t => {
  const { root, calls } = stalledPanel(t, 'events');
  const other = { ...exportRise, evidence_id: 'b'.repeat(32), source: 'other' };
  const get = id => root.getElementById(id);
  const picker = get('event-receiver');
  const filter = source => {
    picker.focus();
    picker.value = source;
    picker.dispatchEvent(new dom.window.Event('change'));
    assert.equal(root.activeElement, picker);
  };
  const revoked = [];
  let created = 0;
  dom.window.URL.createObjectURL = () => 'blob:event-' + ++created;
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  calls[0].resolve({ ...empty, recent_rises: [exportRise, other] });
  await tick();
  get('rises-rows').querySelector('button').click();
  filter(other.source);
  calls[1].resolve(exportFile);
  await tick();
  assert.equal(created, 0);
  assert.equal(get('evidence-status').textContent, '');
  filter(exportRise.source);
  get('rises-rows').querySelector('button').click();
  calls[2].resolve({ ...exportFile, context_review: { at_detection: [], at_export: [] } });
  await tick();
  assert.equal(get('evidence-privacy').hidden, false);
  filter('');
  assert.equal(get('evidence-save').href, 'blob:event-1');
  const current = get('rises-rows').querySelector('[aria-current="true"]');
  assert.equal(current.dataset.evidenceId, exportId);
  assert.equal(current.textContent, 'Back to review');
  current.click();
  assert.equal(root.activeElement, get('evidence-save'));
  assert.equal(calls.length, 3);
  get('review-refresh').click();
  filter(other.source);
  calls[3].resolve(exportFile);
  await tick();
  assert.equal(created, 1);
  assert.deepEqual(revoked, ['blob:event-1']);
  assert.ok(get('evidence-privacy').hidden && get('context-review').hidden);
  assert.equal(get('evidence-save').hasAttribute('href'), false);
  assert.equal(get('rises-rows').querySelector('[aria-current]'), null);
  assert.equal(calls.length, 4);
});

test('viewer changes never send the previous viewer receiver selections', async t => {
  const composite = { ...live, sweep_sources: [{ id: 'prior-survey', state: 'fresh' }] };
  const { root, requests, setViewer } = mount(t, () => composite, {}, false, 'spectrum');
  await tick();
  const receiver = root.querySelector('#receiver');
  receiver.value = 'sdr';
  receiver.dispatchEvent(new dom.window.Event('change'));
  await tick();
  assert.equal(requests.at(-1).source, 'sdr');
  root.querySelector('#tab-surveys').click();
  await tick();
  const survey = root.querySelector('#sweep-source');
  survey.value = 'prior-survey';
  survey.dispatchEvent(new dom.window.Event('change'));
  assert.match(survey.nextElementSibling.textContent, /prior-survey/);
  await tick();
  assert.equal(requests.at(-1).source, undefined);
  assert.equal(requests.at(-1).sweep_source, 'prior-survey');
  setViewer({ id: 'another-admin', is_admin: true });
  assert.deepEqual(requests.at(-1), { type: 'spectrum_observatory/snapshot', view: 'survey' });
  await tick();
  assert.equal(survey.nextElementSibling.textContent, 'Newest survey');
});

test('ignores an overdue evidence reply even when the timeout callback is delayed', async t => {
  const { deadlines } = controlTimers(t);
  let now = 0;
  t.mock.method(performance, 'now', () => now);
  let finish;
  const { root } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...empty, recent_rises: [exportRise] }
    : new Promise(resolve => { finish = resolve; }));
  await tick();
  let created = 0;
  dom.window.URL.createObjectURL = () => { created += 1; return 'blob:unexpected'; };
  dom.window.URL.revokeObjectURL = () => {};
  root.querySelector('#rises-rows button').click();
  assert.equal(deadlines.size, 1);
  now = 8001;
  finish(exportFile);
  await tick();
  assert.equal(created, 0);
  assert.equal(deadlines.size, 0);
  assert.equal(root.querySelector('#evidence-save').hasAttribute('href'), false);
  assert.match(root.querySelector('#evidence-status').textContent, /did not respond/);
});

test('empty Events explains coverage changes and only opens receiver details on request', async t => {
  const timers = controlTimers(t);
  let snapshot = { ...empty, recent_rises: [] };
  const { root, requests } = mount(t, () => snapshot, {}, false, 'events');
  const get = id => root.getElementById(id);
  await tick();
  assert.equal(get('signal-status').textContent, 'No recent power readings');
  const shortcut = get('events-next');
  const notice = get('rises-empty');
  assert.match(notice.textContent, /External reports are off.*spectrum receiver/);
  assert.equal(get('rises-guide').hidden, true);
  assert.equal(get('rises-limit').hidden, true);
  assert.equal(shortcut.hidden, false);
  assert.equal(shortcut.textContent, 'View sources');
  shortcut.click();
  assert.equal(root.activeElement, get('tab-sources'));
  assert.equal(requests.length, 1);
  get('tab-events').click();
  shortcut.focus();
  for (const [changes, text] of [
    [{ feed_enabled: true }, /Waiting for power readings/],
    [{ receiver_health: { state: 'fault', expected: 1, reporting: 0,
      receivers: [{ id: 'attic', state: 'missing' }] } }, /ID must match “attic” exactly/],
    [{ receiver_health: undefined, power_sources: [{ id: 'rx', state: 'stale' }] }, /out of date/],
    [{ power_sources: [{ id: 'rx', state: 'learning' }] }, /learning the usual power level/],
    [{ alarm: false, power_sources: [{ id: 'rx', state: 'observing' }] }, /No sustained increases.*frequencies/],
    [{ alarm: true, power_sources: [{ id: 'rx', state: 'elevated' }] }, /elevated now/],
  ]) {
    snapshot = { ...snapshot, ...changes };
    await timers.advance(1);
    assert.match(notice.textContent, text);
    if (changes.alarm === true) assert.equal(get('signal-status').textContent, 'Sustained power rise');
    if (changes.alarm === false) assert.equal(get('signal-status').textContent, 'No sustained rise in power');
    assert.equal(root.activeElement, shortcut);
  }
  snapshot = { ...snapshot, recent_rises: [exportRise] };
  await timers.advance(1);
  assert.equal(root.activeElement, get('rises-table'));
  assert.equal(get('rises-guide').hidden, false);
  assert.equal(shortcut.hidden, true);
  snapshot = { ...empty, recent_rises: [] };
  await timers.advance(1);
  assert.equal(root.activeElement, notice);
  shortcut.focus();
  snapshot = empty;
  await timers.advance(1);
  assert.equal(shortcut.hidden, true);
  assert.equal(root.activeElement, notice);
  assert.match(notice.textContent, /unavailable/);
  snapshot = { ...empty, feed_enabled: true, recent_rises: [] };
  await timers.advance(1);
  assert.equal(shortcut.textContent, 'Open spectrum');
  assert.ok(requests.every(row => row.view === 'summary'));
  shortcut.click();
  await tick();
  assert.equal(root.activeElement, get('tab-spectrum'));
  assert.equal(requests.at(-1).view, 'power');
});

test('an offset-only WebView uses the server zone for historical times even with an invalid language tag', async t => {
  const intl = Intl.DateTimeFormat.prototype;
  const original = intl.resolvedOptions;
  t.mock.method(intl, 'resolvedOptions', function () {
    return { ...original.call(this), timeZone: '+00:00' };
  });
  const { root, setViewer, requests } = mount(t, () => ({ ...live, recent_rises: [exportRise] }), {}, false, 'events');
  const profile = { locale: { time_zone: 'local', time_format: '24', language: 'en-US' },
    config: { time_zone: 'Asia/Kathmandu' } };
  setViewer(adminViewer, true, profile);
  await tick();
  assert.match(root.getElementById('rises-rows').textContent, /13:45:00 GMT\+5:45/);
  setViewer(adminViewer, true, { ...profile, locale: { ...profile.locale, language: 'bad_tag' } });
  const expected = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit',
    hourCycle: 'h23', timeZone: 'Asia/Kathmandu' }).format(empty.at * 1000);
  assert.equal(root.getElementById('as-of').textContent, 'Updated ' + expected);
  assert.equal(requests.length, 1);
});

test('changing clock preferences cannot extend or revive a stale snapshot', async t => {
  let wall = 100000;
  t.mock.method(Date, 'now', () => wall);
  const { root, setViewer, calls, poll } = stalledPanel(t, 'events');
  const data = { ...live, recent_rises: [exportRise] };
  calls[0].resolve(data);
  await tick();
  const server = zone => setViewer(adminViewer, true, {
    locale: { time_zone: 'server', time_format: '24', language: 'en-US' }, config: { time_zone: zone },
  });
  wall += 7000;
  server('UTC');
  assert.equal(calls.length, 1);
  assert.equal(root.getElementById('readings').hidden, false);
  wall += 1000;
  poll();
  assert.equal(root.getElementById('readings').hidden, true);
  server('Asia/Kathmandu');
  assert.equal(root.getElementById('readings').hidden, true);
  assert.equal(calls.length, 2);
  calls[1].resolve(data);
  await tick();
  assert.match(root.getElementById('rises-rows').textContent, /GMT\+5:45/);
});

test('Home Assistant number preferences stay local to each panel and preserve raw chart values', async t => {
  const panel = mount(t, () => live, {}, false, 'spectrum');
  const other = mount(t, () => live, {}, false, 'spectrum');
  const profile = (number_format, language = 'en-US') => ({ locale: { language, number_format } });
  other.setViewer(adminViewer, true, profile('none'));
  await tick();
  const get = id => panel.root.getElementById(id);
  const path = () => get('trace').querySelector('.current').getAttribute('d');
  const original = path();
  for (const [style, language, freq, busy] of [
    ['comma_decimal', 'de', '2,437.02', '23.2'],
    ['decimal_comma', 'en', '2.437,02', '23,2'],
    ['quote_decimal', 'en', (2437.02).toLocaleString('de-CH'), '23.2'],
    ['space_comma', 'en', (2437.02).toLocaleString('fr'), '23,2'],
    ['none', 'fr', '2437.02', '23.2'],
    ['language', 'de', '2.437,02', '23,2'],
    ['system', 'de', (2437.02).toLocaleString(), (23.2).toLocaleString()],
  ]) {
    panel.setViewer(adminViewer, true, profile(style, language));
    assert.equal(get('peak-freq').textContent, freq + ' MHz');
    assert.ok(get('wifi-busy-meter').getAttribute('aria-valuetext').includes(busy + '% busy'));
    assert.equal(path(), original);
    assert.equal(other.root.getElementById('peak-freq').textContent, '2437.02 MHz');
  }
  assert.equal(panel.requests.length, 1);
  assert.equal(other.requests.length, 1);
});

test('changing separators updates saved measurements and axes in place without rewriting the download', async t => {
  const rise = { ...exportRise, unit: 'dBFS', power_db: -43, baseline_db: -67 };
  const report = { reason: 'matched', context_index: 0, measured_at: empty.at,
    window_s: 2.5, center_hz: 2440000000, bandwidth_hz: 1 };
  const file = { ...exportFile, rise, radio_context: [{ id: 'rx-1', metrics: { busy_pct: 12.25, loss_pct: 1.5e-8 } }],
    context_review: { at_detection: [], at_export: [report] } };
  const { dom, root, requests, setViewer } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...live, recent_rises: [rise] } : file, {}, false, 'events');
  const get = id => root.getElementById(id);
  const downloads = [];
  dom.window.URL.createObjectURL = blob => { downloads.push(blob); return 'blob:measurements'; };
  dom.window.URL.revokeObjectURL = () => {};
  setViewer(adminViewer, true, { locale: { number_format: 'comma_decimal' } });
  await tick();
  root.querySelector('.prepare-evidence').click();
  await tick();
  const slider = get('event-bin');
  slider.value = '1';
  slider.dispatchEvent(new dom.window.Event('input'));
  slider.focus();
  assert.match(get('event-value').textContent, /2,440\.01 MHz/);
  assert.match(get('event-trace').textContent, /2,440/);
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  assert.equal(root.activeElement, slider);
  assert.equal(slider.value, '1');
  assert.match(slider.getAttribute('aria-valuetext'), /2\.440,01 MHz/);
  assert.match(get('event-trace').textContent, /2\.440/);
  assert.match(get('context-review').textContent, /2\.440 MHz.*2,5 s ending.*2\.439\.999\.999,5.*Busy 12,25%.*Loss 1,5e-8%/);
  assert.equal(get('evidence-save').getAttribute('href'), 'blob:measurements');
  assert.equal(downloads.length, 1);
  assert.equal(requests.length, 2);
});

test('date preferences follow the server calendar across midnight without replacing an open review', async t => {
  const measured = Date.parse('2026-12-31T18:14:59.875Z') / 1000;
  const rise = { ...exportRise, measured_at: measured, received_at: measured + .25,
    unit: 'dBFS', power_db: -43, baseline_db: -67 };
  const file = { ...exportFile, rise, exported_at: measured + 1, context_review: { at_detection: [], at_export: [] } };
  const { dom, root, requests, setViewer } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...live, at: file.exported_at, recent_rises: [rise] } : file, {}, false, 'events');
  dom.window.URL.createObjectURL = () => 'blob:dates';
  dom.window.URL.revokeObjectURL = () => {};
  const profile = (order, pattern, language = 'en-US') => setViewer(adminViewer, true, {
    locale: { date_format: order, date_format_custom: pattern, time_zone: 'server', time_format: '24', language },
    config: { time_zone: 'Asia/Kathmandu' },
  });
  const get = id => root.getElementById(id);
  profile('custom', 'YYYY-MM-DD');
  await tick();
  root.querySelector('.prepare-evidence').click();
  await tick();
  const review = get('context-review');
  const [first, second, opened] = review.querySelectorAll('time');
  assert.equal(first.textContent, '2026-12-31, 23:59:59.875 GMT+5:45');
  assert.equal(second.textContent, '2027-01-01, 00:00:00.125 GMT+5:45');
  const utc = review.querySelector('details').textContent;
  assert.match(utc, /Received 2026-12-31 18:15:00.125 UTC/);
  const slider = get('event-bin');
  slider.focus();
  for (const [order, pattern, previous, next] of [
    ['DMY', undefined, '31/12/2026', '1/1/2027'],
    ['MDY', undefined, '12/31/2026', '1/1/2027'],
    ['YMD', undefined, '2026/12/31', '2027/1/1'],
    ['custom', 'D.M.YY', '31.12.26', '1.1.27'],
    ['custom', 'DD / MM / YYYY', '31 / 12 / 2026', '01 / 01 / 2027'],
    ['custom', 'YYYYMMDD', '20261231', '20270101'],
  ]) {
    profile(order, pattern);
    assert.ok(first.textContent.startsWith(previous + ', '));
    assert.ok(second.textContent.startsWith(next + ', '));
    assert.ok(opened.textContent.startsWith(next + ', '));
    assert.ok(get('rises-rows').firstElementChild.cells[0].textContent.startsWith(previous + ', '));
    assert.ok(get('evidence-status').textContent.includes(previous + ', '));
    assert.ok(root.querySelector('.prepare-evidence').getAttribute('aria-label').includes(previous + ', '));
  }
  profile('language', undefined, 'de-DE');
  assert.match(first.textContent, /^31\.12\.2026, /);
  profile('system', undefined, 'de-DE');
  const system = new Intl.DateTimeFormat(undefined, { timeZone: 'Asia/Kathmandu' });
  assert.ok(first.textContent.startsWith(system.format(measured * 1000) + ', '));
  for (const pattern of [undefined, 7, '', 'DD-MM', 'DD.MM.DD', 'YYYY-M-D-Y', 'YYYY/MM/DD<img>', ' '.repeat(64) + 'YYMMDD']) {
    profile('custom', pattern);
    assert.match(first.textContent, /^12\/31\/2026, /);
  }
  assert.equal(review.querySelector('img'), null);
  assert.equal(review.querySelector('details').textContent, utc);
  assert.equal(root.activeElement, slider);
  assert.equal(get('evidence-save').getAttribute('href'), 'blob:dates');
  assert.equal(requests.length, 2);
});

test('event review distinguishes the repeated hour and keeps the selected bin through clock changes', async t => {
  const measured = Date.parse('2026-11-01T05:30:00.125Z') / 1000;
  const rise = { ...exportRise, measured_at: measured, received_at: measured + 3600,
    unit: 'dBFS', power_db: -43, baseline_db: -67 };
  const file = { ...exportFile, rise, exported_at: measured + 3601, context_review: { at_detection: [], at_export: [] } };
  const { dom, root, requests, setViewer } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...live, at: measured + 3601, recent_rises: [rise] } : file, {}, false, 'events');
  const profile = (zone, format = '24', choice = 'server') => setViewer(adminViewer, true, {
    locale: { time_zone: choice, time_format: format, language: 'en-US' }, config: { time_zone: zone },
  });
  const get = id => root.getElementById(id);
  dom.window.URL.createObjectURL = () => 'blob:event';
  dom.window.URL.revokeObjectURL = () => {};
  profile('America/New_York');
  await tick();
  const button = root.querySelector('.prepare-evidence');
  assert.match(button.getAttribute('aria-label'), /01:30:00 GMT-4/);
  button.click();
  await tick();
  const stamps = get('context-review').querySelectorAll('time');
  assert.match(stamps[0].textContent, /01:30:00.125 GMT-4/);
  assert.match(stamps[1].textContent, /01:30:00.125 GMT-5/);
  assert.equal(stamps[1].dateTime, '2026-11-01T06:30:00.125Z');
  const exact = get('context-review').querySelector('details');
  assert.match(exact.textContent, /05:30:00.125 UTC.*06:30:00.125 UTC/);
  exact.open = true;
  const slider = get('event-bin');
  slider.value = '1';
  slider.dispatchEvent(new dom.window.Event('input'));
  slider.focus();
  profile('Asia/Kathmandu', '12');
  assert.match(get('as-of').textContent, /12:15:01 PM/);
  assert.match(get('rises-rows').textContent, /11:15:00 AM GMT\+5:45/);
  assert.match(get('evidence-status').textContent, /11:15:00 AM GMT\+5:45/);
  assert.match(stamps[0].textContent, /11:15:00.125 AM GMT\+5:45/);
  assert.equal(root.activeElement, slider);
  assert.equal(slider.value, '1');
  assert.equal(exact.open, true);
  assert.equal(get('evidence-save').getAttribute('href'), 'blob:event');
  profile('Invalid/Zone');
  assert.match(stamps[0].textContent, /05:30:00.125 GMT/);
  profile('Asia/Kathmandu', '24', 'local');
  const local = new Intl.DateTimeFormat('en-US', { hourCycle: 'h23', hour: '2-digit', minute: '2-digit', second: '2-digit' });
  assert.equal(get('as-of').textContent, 'Updated ' + local.format(file.exported_at * 1000));
  assert.equal(requests.length, 2);
});

test('event chart follows the archived measurements through live updates and clears on expiry', async t => {
  const timers = controlTimers(t);
  const rise = { ...exportRise, unit: 'dBFS', power_db: -43, baseline_db: -67 };
  const file = { ...exportFile, rise, context_review: { at_detection: [], at_export: [] } };
  let rows = [rise];
  const { dom, root, requests } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...live, recent_rises: rows } : file, {}, false, 'events');
  dom.window.URL.createObjectURL = () => 'blob:event';
  dom.window.URL.revokeObjectURL = () => {};
  const get = id => root.getElementById(id);
  await tick();
  get('rises-rows').querySelector('button').click();
  await tick();
  const calls = requests.length;
  const slider = get('event-bin');
  assert.equal(slider.value, '0');
  assert.match(slider.getAttribute('aria-valuetext'), /24 dB above baseline.*event frequency.*Mean -43 dBFS.*Baseline -67 dBFS/);
  const chart = get('event-trace');
  const comparison = get('context-review').querySelector('.review-comparison');
  assert.ok(comparison.firstElementChild.contains(chart));
  assert.match(comparison.lastElementChild.textContent, /At detection.*Last checked/);
  assert.ok(chart.querySelector('.reference'));
  const position = name => chart.querySelector(name).getAttribute('x1');
  const checkScrolls = trackChartFocus(slider);
  assert.equal(position('.cursor'), position('.hot'));
  chart.getScreenCTM = () => ({ inverse: () => ({}) });
  chart.createSVGPoint = () => ({ matrixTransform() { return this; } });
  const bounds = chart.querySelector('.plot-target');
  const right = Number(bounds.getAttribute('x')) + Number(bounds.getAttribute('width'));
  const pick = x => chart.dispatchEvent(new dom.window.MouseEvent('click', { clientX: x, clientY: 48 }));
  pick(right + 1);
  assert.equal(slider.value, '0');
  pick(right - 1);
  checkScrolls('nearest'); // a miss outside the plot does not move focus
  assert.equal(root.activeElement, slider);
  assert.equal(slider.value, '1');
  assert.match(slider.getAttribute('aria-valuetext'), /above the event frequency/);
  assert.notEqual(position('.cursor'), position('.hot'));
  assert.equal(get('event-value').querySelector('strong').textContent, '26 dB above baseline');
  assert.match(get('event-value').textContent, /Mean -41 dBFS.*Baseline -67 dBFS/);
  assert.equal(requests.length, calls);
  slider.focus();
  await timers.advance(1);
  assert.equal(root.activeElement, slider);
  assert.equal(slider.value, '1');
  assert.equal(get('event-value').textContent, slider.getAttribute('aria-valuetext'));
  checkScrolls('nearest'); // live updates leave the event reader in place
  get('event-reset').click();
  checkScrolls('nearest', 'nearest');
  assert.equal(root.activeElement, slider);
  assert.equal(slider.value, '0');
  slider.value = '1';
  slider.dispatchEvent(new dom.window.Event('input'));
  assert.match(get('event-value').textContent, /26 dB above/);
  const escape = options => new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true, ...options });
  slider.dispatchEvent(escape({ isComposing: true }));
  assert.equal(root.activeElement, slider);
  slider.dispatchEvent(escape());
  assert.equal(root.activeElement, get('rises-rows').querySelector('button'));
  assert.equal(get('event-trace'), null);
  root.activeElement.click();
  await tick();
  assert.equal(get('event-bin').value, '0');
  get('event-bin').focus();
  rows = [];
  await timers.advance(1);
  assert.equal(get('event-trace'), null);
  assert.equal(root.activeElement, get('rises-empty'));
});

test('a missing or inconsistent saved spectrum never borrows the live trace', async t => {
  const rise = { ...exportRise, unit: 'dBFS', power_db: -43, baseline_db: -67 };
  const file = { ...exportFile, rise, context_review: { at_detection: [], at_export: [] } };
  const { dom, root } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...live, recent_rises: [rise] } : file, {}, false, 'events');
  dom.window.URL.createObjectURL = () => 'blob:event';
  dom.window.URL.revokeObjectURL = () => {};
  await tick();
  const saved = exportFile.spectrum;
  for (const patch of [null, { unit: 'dBm' }, { step_hz: 0 }, { start_hz: saved.start_hz + 1 },
    { values_db: [-43, NaN] }, { reference_db: [-67] }, { reference_db: [-66, -67] },
    { values_db: Array(513).fill(-43), reference_db: Array(513).fill(-67) }]) {
    file.spectrum = patch && { ...saved, ...patch };
    const refresh = root.getElementById('review-refresh');
    (refresh.hidden ? root.querySelector('.prepare-evidence') : refresh).click();
    await tick();
    assert.equal(root.querySelector('#event-trace'), null);
    const comparison = root.querySelector('#context-review .review-comparison');
    assert.equal(comparison.childElementCount, 1);
    assert.match(comparison.textContent, /At detection.*No saved radio reports/);
    assert.equal(root.getElementById('evidence-save').hidden, false);
    assert.equal(root.getElementById('context-review').hidden, false);
  }
});

test('review feedback stays with its event through reorder, timeout, retry and a late reply', async t => {
  const { root, calls, expire, advance } = stalledPanel(t, 'events');
  const other = { ...exportRise, evidence_id: 'b'.repeat(32), source: 'other' };
  const reviewed = { ...exportFile, context_review: { at_detection: [], at_export: [] } };
  const get = id => root.getElementById(id);
  const buttons = () => [...get('rises-rows').querySelectorAll('button')];
  const revoked = [];
  let created = 0;
  dom.window.URL.createObjectURL = () => 'blob:event-' + ++created;
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  calls[0].resolve({ ...empty, recent_rises: [exportRise, other] });
  await tick();
  buttons()[0].click();
  assert.equal(root.activeElement, buttons()[0]);
  assert.equal(buttons()[0].textContent, 'Opening review');
  assert.match(buttons()[0].getAttribute('aria-label'), /Opening review for receiver-1/);
  assert.ok(buttons().every(el => el.getAttribute('aria-disabled') === 'true'));
  buttons()[1].click();
  assert.equal(calls.length, 2);
  await advance(1);
  calls[2].resolve({ ...empty, recent_rises: [other, exportRise] });
  await tick();
  assert.equal(root.activeElement, buttons()[1]);
  assert.equal(buttons()[1].textContent, 'Opening review');
  expire();
  assert.ok(buttons().every(el => !el.hasAttribute('aria-disabled') && el.textContent === 'Review event'));
  const [unrelated, issue] = get('rises-rows').querySelectorAll('.review-issue');
  assert.ok(unrelated.hidden && !issue.hidden);
  assert.match(issue.textContent, /did not respond/);
  assert.equal(issue.textContent, get('evidence-status').textContent);
  assert.match(buttons()[1].getAttribute('aria-describedby'), /evidence-status/);
  buttons()[1].click();
  assert.ok(issue.hidden && !issue.textContent);
  calls[1].resolve(reviewed);
  await tick();
  assert.equal(created, 0);
  assert.equal(buttons()[1].textContent, 'Opening review');
  calls[3].resolve(reviewed);
  await tick();
  assert.equal(root.activeElement, get('evidence-save'));
  assert.ok(!get('review-back').hidden && !get('review-close').hidden);
  assert.equal(get('evidence-save').getAttribute('aria-describedby'), 'evidence-status evidence-privacy');
  get('review-back').focus();
  get('review-back').click();
  assert.equal(root.activeElement, buttons()[1]);
  assert.deepEqual(revoked, ['blob:event-1']);
  assert.ok(get('context-review').hidden && get('review-back').hidden && get('review-close').hidden);
  assert.equal(calls.length, 4);
});

test('refresh keeps a usable file on timeout, ignores late replies and updates the review in place', async t => {
  const {root, calls, expire, advance} = stalledPanel(t, 'events');
  const rise = { ...exportRise, unit: 'dBFS', power_db: -43, baseline_db: -67 };
  const file = { ...exportFile, rise, exported_at: empty.at + 1, context_review: { at_detection: [], at_export: [] } };
  const get = id => root.getElementById(id);
  const revoked = [], files = [];
  dom.window.URL.createObjectURL = blob => 'blob:review-' + files.push(blob);
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  calls[0].resolve({ ...empty, recent_rises: [rise] });
  await tick();
  root.querySelector('.prepare-evidence').click();
  calls[1].resolve(file);
  await tick();
  const save = get('evidence-save'), refresh = get('review-refresh'), status = get('evidence-status');
  const slider = get('event-bin');
  slider.value = '1';
  slider.dispatchEvent(new dom.window.Event('input'));
  get('context-review').querySelector('details').open = true;
  refresh.click();
  refresh.click();
  assert.equal(calls.length, 3);
  assert.equal(refresh.getAttribute('aria-disabled'), 'true');
  assert.match(status.textContent, /Checking.*earlier file/);
  assert.equal(save.href, 'blob:review-1');
  expire();
  assert.equal(refresh.hasAttribute('aria-disabled'), false);
  assert.match(status.textContent, /earlier file.*try again/);
  assert.equal(root.activeElement, refresh);
  assert.equal(get('event-bin'), slider);
  assert.equal(save.href, 'blob:review-1');
  assert.deepEqual(revoked, []);
  await advance(1);
  calls[3].resolve({ ...empty, recent_rises: [{ ...rise, evidence_id: 'b'.repeat(32) }, rise] });
  await tick();
  refresh.click();
  calls[2].resolve(file);
  await tick();
  assert.equal(files.length, 1);
  assert.equal(save.href, 'blob:review-1');
  slider.focus();
  const updated = { ...file, exported_at: empty.at + 10, context_review: { at_detection: [], at_export: [{reason:'expired'}] } };
  calls[4].resolve(updated);
  await tick();
  assert.equal(root.activeElement, get('event-bin'));
  assert.equal(get('event-bin').value, '1');
  assert.match(get('event-value').textContent, /26 dB above/);
  assert.ok(get('context-review').querySelector('details').open);
  assert.match(get('context-review').textContent, /Report expired/);
  assert.ok(!save.isConnected && !save.hasAttribute('href'));
  assert.equal(get('evidence-save').href, 'blob:review-2');
  assert.deepEqual(revoked, ['blob:review-1']);
  const reader = new dom.window.FileReader();
  const text = await new Promise((resolve, reject) => {
    reader.onload = () => resolve(reader.result);
    reader.onerror = reject;
    reader.readAsText(files[1]);
  });
  assert.deepEqual(JSON.parse(text), updated);
  refresh.click();
  get('review-back').click();
  calls[5].resolve(updated);
  await tick();
  assert.equal(files.length, 2);
  assert.deepEqual(revoked, ['blob:review-1', 'blob:review-2']);
  assert.ok(refresh.hidden && get('evidence-save').hidden);
  assert.equal(root.activeElement.dataset.evidenceId, exportId);
});

test('refresh retires a mismatched or denied review and returns focus to the event', async t => {
  const {root, calls, advance} = stalledPanel(t, 'events');
  const file = { ...exportFile, context_review: { at_detection: [], at_export: [] } };
  const get = id => root.getElementById(id);
  const revoked = [];
  let created = 0;
  dom.window.URL.createObjectURL = () => 'blob:event-' + ++created;
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  calls[0].resolve({ ...empty, recent_rises: [exportRise] });
  await tick();
  const open = root.querySelector('.prepare-evidence');
  for (const change of [{source:'different'}, {measured_at:empty.at + 1}, {frequency_hz:1000}, {rise_db:0}, null]) {
    open.click();
    calls.at(-1).resolve(file);
    await tick();
    const save = get('evidence-save');
    assert.ok(!save.hidden);
    get('review-refresh').click();
    if (change) calls.at(-1).resolve({ ...file, rise: { ...exportRise, ...change } });
    else calls.at(-1).reject({ code: 'unauthorized' });
    await tick();
    assert.equal(root.activeElement, open);
    assert.ok(!save.isConnected && !save.hasAttribute('href'));
    assert.ok(get('context-review').hidden && get('review-refresh').hidden);
    assert.match(get('evidence-status').textContent, change ? /Could not prepare JSON/ : /administrators/);
    assert.equal(revoked.length, created);
  }
  open.click();
  calls.at(-1).resolve(file);
  await tick();
  get('review-refresh').click();
  const pending = calls.at(-1);
  await advance(1);
  calls.at(-1).resolve({ ...empty, recent_rises: [{ ...exportRise, source: 'other' }] });
  await tick();
  pending.resolve(file);
  await tick();
  assert.equal(created, 6);
  assert.equal(revoked.length, 6);
  assert.ok(get('evidence-save').hidden && get('context-review').hidden);
  assert.equal(root.activeElement, get('rises-table'));
});

test('review replies leave a different focused control alone and stale errors retire with their row', async t => {
  const {root, calls, advance} = stalledPanel(t, 'events');
  const get = id => root.getElementById(id);
  const revoked = [];
  dom.window.URL.createObjectURL = () => 'blob:ready';
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  calls[0].resolve({ ...empty, recent_rises: [exportRise] });
  await tick();
  const open = root.querySelector('.prepare-evidence');
  open.click();
  get('refresh').focus();
  calls[1].resolve(exportFile);
  await tick();
  assert.equal(root.activeElement, get('refresh'));
  assert.ok(!get('evidence-save').hidden && get('review-back').hidden && !get('review-close').hidden);
  get('review-refresh').click();
  assert.deepEqual(revoked, []);
  get('refresh').focus();
  calls[2].reject({ code: 'not_found' });
  await tick();
  assert.deepEqual(revoked, ['blob:ready']);
  assert.ok(get('evidence-save').hidden && get('review-refresh').hidden);
  assert.equal(root.activeElement, get('refresh'));
  assert.match(root.querySelector('.review-issue').textContent, /no longer available/);
  assert.ok(!open.hasAttribute('aria-disabled'));
  await advance(1);
  calls[3].resolve({ ...empty, recent_rises: [] });
  await tick();
  assert.equal(get('evidence-status').textContent, '');
  assert.equal(root.querySelector('.review-issue'), null);
  assert.ok(get('evidence-tools').hidden);
  assert.equal(root.activeElement, get('refresh'));
});

test('closing a prepared review revokes the file and returns to the same event after a reorder', async t => {
  const timers = controlTimers(t);
  const next = { ...exportRise, evidence_id: 'b'.repeat(32), source: 'other' };
  let rows = [exportRise];
  const { dom, root, requests } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...empty, recent_rises: rows } : { ...exportFile, context_review: { at_detection: [], at_export: [] } }, {}, false, 'events');
  const revoked = [];
  dom.window.URL.createObjectURL = () => 'blob:event';
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  const get = id => root.getElementById(id);
  await tick();
  const close = get('review-close');
  assert.ok(close.hidden);
  const row = get('rises-rows').firstElementChild;
  assert.equal(row.getAttribute('role'), 'row');
  assert.equal(row.cells.length, 7);
  for (const cell of row.cells) {
    const header = get(cell.headers);
    assert.equal(header.getAttribute('role'), 'columnheader');
    assert.equal(cell.dataset.label, header.textContent);
    assert.equal(cell.getAttribute('role'), 'cell');
  }
  row.querySelector('button').click();
  await tick();
  assert.equal(close.hidden, false);
  assert.match(get('context-review').textContent, /receiver-1.*\+24 dB.*No saved radio reports/);
  close.focus();
  rows = [next, exportRise];
  await timers.advance(1);
  assert.equal(root.activeElement, close);
  const count = requests.length;
  close.click();
  assert.equal(requests.length, count);
  assert.equal(root.activeElement, get('rises-rows').lastElementChild.querySelector('button'));
  assert.ok(close.hidden);
  assert.equal(get('context-review').textContent, '');
  assert.equal(get('evidence-status').textContent, '');
  assert.equal(get('evidence-save').hasAttribute('href'), false);
  assert.deepEqual(revoked, ['blob:event']);
  root.activeElement.click();
  await tick();
  close.focus();
  rows = [next];
  await timers.advance(1);
  assert.equal(root.activeElement, get('rises-table'));
  assert.ok(close.hidden);
  assert.deepEqual(revoked, ['blob:event', 'blob:event']);
});

test('prepared review separates late telemetry, refuses unknown labels and clears with its export', async t => {
  const match = { id: '<img src=x>', metrics: { busy_pct: 0 } };
  const report = { measured_at: empty.at + 1, window_s: 2, center_hz: 2440000000, bandwidth_hz: 1 };
  const file = { ...exportFile, exported_at: empty.at + 2, radio_context: [match],
    rise: { ...exportRise, received_at: empty.at, power_db: -41, unit: 'dBFS', missing_windows: 0 },
    context_review: { at_detection: ['unknown_band'], at_export: [
      { ...report, reason: 'matched', received_later: true, context_index: 0 },
      { ...report, reason: 'unknown_band', received_later: false, bandwidth_hz: null },
      { reason: 'expired', received_later: false },
      { reason: 'private-label' },
    ] } };
  const { root, setViewer, requests } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...empty, recent_rises: [exportRise] } : file);
  dom.window.URL.createObjectURL = () => 'blob:review';
  dom.window.URL.revokeObjectURL = () => {};
  await tick();
  const review = root.querySelector('#context-review');
  assert.equal(review.hidden, true);
  root.querySelector('#rises-rows button').click();
  await tick();
  assert.equal(requests.length, 2);
  assert.equal(review.hidden, false);
  assert.match(review.textContent, /-41 dBFS.*No gaps.*At detection.*Incomplete frequency range.*Last checked/);
  assert.match(review.textContent, /Received after detection.*GMT.*999[.,]5.*Busy 0%.*Timestamps in UTC/);
  assert.match(review.textContent, /Band unknown.*Report expired/);
  assert.equal(review.querySelectorAll('li').length, 3);
  assert.equal(review.querySelector('img'), null);
  assert.doesNotMatch(review.textContent, /private-label/);
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.equal(review.hidden, true);
  assert.equal(review.textContent, '');
});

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
  assert.match(prepare.getAttribute('aria-label'), /Review event for receiver-1/);
  prepare.focus();
  prepare.click();
  prepare.click();
  assert.deepEqual(requests.slice(1).map(request => ({ ...request })), [{ type: 'spectrum_observatory/export_rise', evidence_id: exportId }]);
  const save = root.querySelector('#evidence-save');
  assert.equal(save.hidden, true);
  assert.match(root.querySelector('#evidence-status').textContent, /Preparing review/);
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
  assert.match(root.querySelector('#evidence-tools').textContent, /keep the JSON file private.*receiver labels and timestamps/i);
  assert.match(root.querySelector('#signal-status').textContent, /No recent radio readings/);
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
  assert.equal(root.activeElement, root.querySelector('#signal-status'));
  assert.ok(root.querySelector('#rises-empty').closest('[hidden]'));
  assert.equal(save.hidden, true);
  assert.equal(save.hasAttribute('href'), false);
  assert.equal(save.hasAttribute('download'), false);
  assert.deepEqual(revoked, ['blob:admin-evidence']);
  await tick();
  assert.equal(root.querySelector('#rises-rows button'), null);
});

test('clears a timed-out row status on eviction and ignores its late reply during a new export', async t => {
  const { expire } = controlTimers(t);
  const nextId = 'c'.repeat(32);
  const other = { ...exportRise, evidence_id: nextId, source: 'receiver-2' };
  let rows = [exportRise, other];
  const finishes = [];
  const { dom, root } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...empty, recent_rises: rows }
    : new Promise(resolve => finishes.push(resolve)));
  await tick();

  let created = 0;
  dom.window.URL.createObjectURL = () => `blob:evidence-${++created}`;
  dom.window.URL.revokeObjectURL = () => {};
  root.querySelector('#rises-rows button').click();
  expire();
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

test('expired evidence requests share the panel transport limit with refresh', async t => {
  const { root, calls, refresh, expire, deadlines } = stalledPanel(t);
  calls[0].resolve({ ...empty, recent_rises: [exportRise] });
  await tick();
  const prepare = root.querySelector('#rises-rows button');
  prepare.click();
  expire();
  refresh.click();
  prepare.click();
  assert.equal(calls.length, 3);
  assert.match(root.querySelector('#evidence-status').textContent, /waiting.*Home Assistant/i);
  expire();
  refresh.click();
  assert.equal(calls.length, 3);
  assert.equal(deadlines.size, 0);
});

test('radio section shortcuts follow visible reports and preserve keyboard focus across updates', async t => {
  const timers = controlTimers(t);
  const data = { ...empty, wifi_link: { state: 'checked', checked_at: empty.at,
    links: [{ id: 'radio-1', state: 'reported', signal_dbm: -55 }] } };
  const { root, requests, setViewer } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const toggle = get('source-nav-toggle'), list = get('source-sections');
  const labels = () => [...list.querySelectorAll('button:not([hidden])')].map(button => button.textContent);
  assert.ok(list.hidden);
  toggle.click();
  assert.equal(toggle.getAttribute('aria-expanded'), 'true');
  assert.deepEqual(labels(), ['Wi-Fi channels', 'Local Wi-Fi links', 'Bluetooth nearby', 'Receiver reports']);
  const shortcut = list.querySelector('[aria-controls="wifi-link-title"]');
  shortcut.focus();
  await timers.advance(1);
  assert.equal(root.activeElement, shortcut);
  delete data.wifi_link;
  await timers.advance(1);
  assert.equal(root.activeElement, toggle);
  assert.deepEqual(labels(), ['Wi-Fi channels', 'Bluetooth nearby', 'Receiver reports']);
  assert.ok(shortcut.hidden && !shortcut.textContent);
  shortcut.click();
  assert.equal(root.activeElement, toggle);
  list.firstElementChild.focus();
  list.firstElementChild.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.ok(list.hidden);
  assert.equal(root.activeElement, toggle);
  toggle.click();
  get('tab-overview').click();
  get('tab-sources').click();
  assert.ok(list.hidden);
  toggle.click();
  setViewer({ id: 'limited', is_admin: false });
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  assert.ok(list.hidden && !list.textContent);
  assert.equal(requests.length, 3);
});

test('returning to Radio sources restores the chosen shortcut and leaves nested controls alone', async t => {
  const timers = controlTimers(t);
  const data = { ...empty, wifi_link: { state: 'checked', checked_at: empty.at,
    links: [{ id: 'radio-1', state: 'reported', signal_dbm: -55 }] } };
  const { root, requests, setViewer } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const escape = (node, options) => node.dispatchEvent(new dom.window.KeyboardEvent('keydown',
    { key: 'Escape', bubbles: true, cancelable: true, ...options }));
  await tick();
  const toggle = get('source-nav-toggle'), list = get('source-sections');
  const shortcut = list.querySelector('[aria-controls="wifi-link-title"]');
  const heading = get('wifi-link-title'), back = heading.nextElementSibling;
  assert.ok(back.hidden);
  toggle.click();
  shortcut.click();
  assert.equal(back.getAttribute('aria-label'), 'Back to sections');
  assert.equal(root.activeElement, heading);
  assert.ok(escape(heading, { isComposing: true }));
  assert.ok(escape(get('wifi-link-select')));
  assert.ok(list.hidden);
  assert.equal(escape(heading), false);
  assert.ok(!list.hidden && back.hidden);
  assert.equal(root.activeElement, shortcut);
  shortcut.click();
  back.focus();
  await timers.advance(1);
  assert.equal(root.activeElement, back);
  back.click();
  assert.equal(root.activeElement, shortcut);
  shortcut.click();
  back.focus();
  delete data.wifi_link;
  await timers.advance(1);
  assert.equal(root.activeElement, toggle);
  assert.ok(back.hidden);
  toggle.click();
  list.firstElementChild.click();
  const wifiBack = get('wifi-title').nextElementSibling;
  assert.equal(wifiBack.textContent, 'Sections');
  setViewer({ id: 'limited', is_admin: false });
  assert.ok(wifiBack.hidden && !wifiBack.textContent && !wifiBack.hasAttribute('aria-label'));
  assert.equal(requests.length, 3);
});

test('returning from a report resolves the original Overview action or a visible fallback', async t => {
  const timers = controlTimers(t);
  const data = { ...live, ble: { state: 'fresh', count: 2, scanners: 1 } };
  const { root, requests } = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  const count = get('ble-count-link'), title = get('ble-title'), back = title.nextElementSibling;
  count.click();
  assert.equal(root.activeElement, title);
  assert.equal(back.textContent, 'Overview');
  back.click();
  assert.equal(root.activeElement, count);
  assert.ok(get('page-sources').hidden && back.hidden);
  count.click();
  data.ble = empty.ble;
  await timers.advance(1);
  assert.ok(count.hidden);
  back.click();
  assert.equal(root.activeElement, get('go-sources'));
  get('go-sources').click();
  const wifi = get('wifi-title');
  assert.equal(root.activeElement, wifi);
  wifi.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.equal(root.activeElement, get('go-sources'));
  get('tab-sources').click();
  assert.ok(wifi.nextElementSibling.hidden);
  assert.equal(requests.length, 2);
});

test('following a scanner report keeps a held link and returns through Bluetooth to the menu', async t => {
  const links = [1, 2, 3, 4].map(n => ({ id: 'radio-' + n, state: 'reported', signal_dbm: -50 - n }));
  const scanner = { kind: 'ble_scanner', scope: 'ha', basis: 'check', source: 'BLE scanner 1',
    state: 'no_selected', scan_state: 'scanning', mode: 'active' };
  const data = { ...empty, ble: { state: 'fresh', count: 0, scanners: 1 }, receiver_paths: pathView(scanner),
    wifi_link: { state: 'checked', interface_total: 6, checked_at: empty.at, links } };
  const { root, requests } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  get('wifi-pair-toggle').click();
  get('wifi-pair-hold').click();
  get('source-nav-toggle').click();
  const shortcut = get('source-sections').querySelector('[aria-controls="ble-title"]');
  shortcut.click();
  const active = get('ble-active');
  active.click();
  assert.equal(root.activeElement, get('paths-table'));
  assert.ok(get('wifi-pair-hold').checked);
  const back = get('coverage-title').nextElementSibling;
  assert.equal(back.textContent, 'Bluetooth');
  back.click();
  assert.equal(root.activeElement, active);
  get('ble-title').nextElementSibling.click();
  assert.equal(root.activeElement, shortcut);
  assert.ok(get('wifi-pair-hold').checked);
  assert.equal(requests.length, 1);
});

test('jumping to another radio report preserves a held link without a new request', async t => {
  const links = [1, 2, 3, 4].map(n => ({ id: 'radio-' + n, state: 'reported', signal_dbm: -50 - n }));
  const data = { ...empty, wifi_link: { state: 'checked', interface_total: 6, checked_at: empty.at, links } };
  const { root, requests } = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  get('wifi-pair-toggle').click();
  get('wifi-pair-hold').click();
  const held = get('wifi-pair-a-time').textContent;
  assert.match(held, /Held/);
  for (const id of ['ble-title', 'coverage-title', 'wifi-link-title']) {
    get('source-nav-toggle').click();
    get('source-sections').querySelector('[aria-controls="' + id + '"]').click();
    assert.equal(root.activeElement, get(id));
    assert.ok(get('source-sections').hidden);
    assert.ok(get('wifi-pair-hold').checked);
    assert.equal(get('wifi-pair-a-time').textContent, held);
  }
  assert.equal(requests.length, 1);
});

test('managed link coverage belongs to each current report, independent of cache limits', async t => {
  const report = total => ({
    state: 'checked', checked_at: empty.at, interface_total: total,
    links: [1, 2, 3, 4].map(i => ({ id: 'radio-' + i, state: 'no_association' })),
  });
  const local = report(9);
  const remote = { id: 'garage', state: 'waiting', interface_total: 17,
    interfaces: [1, 2, 3, 4].map(i => ({ name: 'wifi' + i, state: 'waiting', channels: [], survey: [] })),
    station: report(7) };
  const { root, setViewer } = mount(t, () => ({ ...empty, wifi_link: local, wifi_sources: [remote] }), {}, false, 'sources');
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  const status = get('wifi-link-status');
  assert.match(status.textContent, /Home Assistant shows 4 of 9 managed interfaces.*garage shows 4 of 7 managed interfaces/);
  assert.match(get('overview-wifi-limit').textContent, /13 interfaces not shown/);
  local.state = 'stale';
  await refresh();
  assert.doesNotMatch(status.textContent, /4 of 9/);
  assert.match(status.textContent, /garage shows 4 of 7/);
  for (const total of [undefined, '5', 4, 5.2, 2 ** 31]) {
    remote.station.interface_total = total;
    await refresh();
    assert.doesNotMatch(status.textContent, /managed interfaces/);
  }
  remote.station = report(6);
  remote.station.links.pop();
  await refresh();
  assert.doesNotMatch(status.textContent, /4 of/);
  remote.station = report(8);
  remote.state = 'stale';
  await refresh();
  assert.doesNotMatch(status.textContent, /garage/);
  remote.state = 'waiting';
  await refresh();
  assert.match(status.textContent, /garage shows 4 of 8/);
  setViewer({ id: 'guest', is_admin: false });
  await tick();
  assert.doesNotMatch(status.textContent, /garage|4 of/);
});

test('Wi-Fi link comparison separates hosts, windows, signals and estimates without another request', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-3',state:'reported',signal_dbm:-55,signal_avg_dbm:-57,expected_kbps:52123,
    traffic:{rx_bytes:2**40,rx_delta_bytes:1250000,tx_bytes:300,tx_delta_bytes:0,window_s:20},
    tx_retries:999,retry_delta:0,window_s:20,rates:{tx:{rate_100kbps:541}}};
  const link = {id:'radio-3',state:'reported',signal_dbm:-69,beacon_avg_dbm:-71,
    coding:{rx:{mode:'he',mcs:2}},tx_retries:870,retry_delta:1,window_s:30,
    packets:{tx_packets:80,tx_delta_packets:23,window_s:30}};
  const third = {id:'radio-5',state:'reported',ack_dbm:-83,tx_retries:669,interval_reason:'baseline'};
  const relay = {id:'studio',state:'no_interface',interfaces:[],measured_at:empty.at-5,station:{state:'checked',links:[link,third]}};
  const data = {...empty,wifi_sources:[relay],wifi_link:{state:'checked',checked_at:empty.at-2,links:[local]}};
  const {root,dom,requests,setViewer} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const toggle = get('wifi-pair-toggle');
  const output = get('wifi-pair-result');
  const a = get('wifi-pair-a'), b = get('wifi-pair-b');
  const select = get('wifi-link-select');
  const choose = (control,value) => {
    control.focus();
    control.value = value;
    control.dispatchEvent(new dom.window.Event('change'));
    assert.equal(root.activeElement,control);
  };
  choose(select,'studio/radio-3');
  assert.ok(!toggle.hidden && !output.childElementCount);
  toggle.focus();
  toggle.click();
  assert.equal(toggle.getAttribute('aria-expanded'),'true');
  assert.ok(get('wifi-link-list').hidden && !get('wifi-pair').hidden);
  assert.equal(root.activeElement,toggle);
  assert.equal(a.value,'studio/radio-3');
  assert.equal(b.value,'/radio-3');
  assert.ok(a.options[0].disabled && b.options[1].disabled);
  assert.match(get('wifi-pair-a-time').textContent,/Check started/);
  assert.match(get('wifi-pair-b-time').textContent,/Checked at/);
  const [current,changes] = output.querySelectorAll('table');
  assert.equal(current.caption.textContent,'Latest readings');
  assert.equal(changes.caption.textContent,'Changes between checks');
  assert.equal(current.tHead.rows[0].cells[1].getAttribute('aria-label'),'Link A · radio-3 · Relay studio');
  assert.equal(changes.tHead.rows[0].cells[2].getAttribute('aria-label'),'Link B · radio-3 · Home Assistant');
  const values = name => [...output.querySelectorAll('th[scope="row"]')].find(cell =>
    cell.textContent === name).parentElement.cells;
  const pair = name => [...values(name)].slice(1).map(cell => cell.textContent);
  assert.deepEqual(pair('Last packet'),['-69 dBm','-55 dBm']);
  assert.deepEqual(pair('Average'),['—','-57 dBm']);
  assert.equal(values('Average')[1].getAttribute('aria-label'),'Unavailable');
  assert.deepEqual(pair('Beacon average'),['-71 dBm','—']);
  assert.deepEqual(pair('Transmit rate'),['—','54.1 Mbit/s']);
  assert.deepEqual(pair('Receive format'),['HE · MCS 2','—']);
  assert.deepEqual(pair('Estimated throughput'),['—','52.123 Mbit/s']);
  assert.deepEqual(pair('Interval'),['30 s','20 s']);
  assert.deepEqual(pair('Retries'),['1','0']);
  assert.match(output.textContent,/longer interval/);
  choose(a,b.value);
  assert.equal(a.value,'studio/radio-3');
  assert.deepEqual(pair('Data received'),['—','1.25 MB']);
  assert.deepEqual(pair('Data sent'),['—','0 B']);
  assert.deepEqual(pair('Packets sent'),['23','—']);
  assert.doesNotMatch(output.textContent,/999|870|669|1,099,511/);
  choose(a,'studio/radio-5');
  assert.deepEqual(pair('Last ACK'),['-83 dBm','—']);
  assert.equal(requests.length,1);
  relay.station.links.reverse();
  third.ack_dbm = -85;
  await timers.advance(1);
  assert.equal(root.activeElement,a);
  assert.equal(a.value,'studio/radio-5');
  assert.deepEqual(pair('Last ACK'),['-85 dBm','—']);
  toggle.click();
  assert.ok(!get('wifi-link-list').hidden && get('wifi-pair').hidden);
  assert.equal(select.value,'studio/radio-3');
  assert.equal(get('wifi-pair').querySelectorAll('option,table').length,0);
  toggle.click();
  get('tab-overview').click();
  assert.ok(get('wifi-pair').hidden && !output.childElementCount);
  get('go-sources').click();
  assert.equal(root.activeElement,get('wifi-link-table'));
  assert.equal(select.value,'/radio-3');
  toggle.click();
  setViewer({id:'guest',is_admin:false});
  await tick();
  assert.ok(get('wifi-pair').hidden && toggle.hidden);
  assert.doesNotMatch(get('wifi-pair').textContent,/studio|radio-3|dBm|Checked at/);
  assert.equal(get('wifi-pair').querySelectorAll('option,table').length,0);
});

test('Wi-Fi link comparison aligns radio formats with or without bitrate, preserving direction and focus', async t => {
  const timers = controlTimers(t);
  const a = {id:'radio-1',state:'reported',
    rates:{rx:{rate_100kbps:541,mode:'he',mcs:2,streams:2,width_mhz:80},
      tx:{rate_100kbps:8667,mode:'vht',mcs:9,streams:2,width_mhz:80}},
    modulation:{rx:{guard_ns:800},tx:{short_gi:true}}};
  const b = {id:'radio-2',state:'reported',coding:{rx:{mode:'eht',mcs:7,streams:1}},
    rates:{tx:{rate_100kbps:12010,mode:'he',mcs:11,streams:2,width_mhz:80}},
    modulation:{rx:{guard_ns:1600,ru_tones:[996,996,484]},tx:{guard_ns:3200}}};
  const {root,requests} = mount(t, () => ({...empty,wifi_link:{state:'checked',links:[a,b]}}), {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const toggle = get('wifi-pair-toggle'), details = get('wifi-pair-radio');
  const output = get('wifi-pair-result'), options = get('wifi-pair-options');
  const pair = name => [...output.querySelectorAll('tbody tr')].find(
    tr => tr.cells[0].textContent === name)?.textContent.slice(name.length).replaceAll(' ',' ');
  toggle.click();
  assert.ok(!options.hidden && !details.checked);
  assert.equal(pair('Receive rate'),'54.1 Mbit/s—');
  assert.equal(pair('Receive format'),'HE · MCS 2EHT · MCS 7');
  assert.equal(pair('Transmit format'),undefined);
  assert.equal(pair('Receive streams'),undefined);
  details.focus();
  details.click();
  assert.equal(requests.length,1);
  assert.equal(root.activeElement,details);
  assert.equal(pair('Receive width'),'80 MHz—');
  assert.equal(pair('Receive streams'),'21');
  assert.equal(pair('Receive tones'),'—2 × 996 + 484');
  assert.equal(pair('Receive guard interval'),'0.8 µs1.6 µs');
  assert.equal(pair('Transmit format'),'VHT · MCS 9HE · MCS 11');
  assert.equal(pair('Transmit streams'),'22');
  assert.equal(pair('Transmit guard interval'),'Short3.2 µs');
  b.modulation.rx.ru_tones = [26,26];
  await timers.advance(1);
  assert.ok(details.checked && root.activeElement === details);
  assert.equal(pair('Receive tones'),undefined);
  assert.equal(pair('Receive guard interval'),'0.8 µs—');
  assert.equal(pair('Transmit guard interval'),'Short3.2 µs');
  for (const link of [a,b]) {
    link.rates = {rx:{rate_100kbps:100}};
    delete link.coding;
    delete link.modulation;
  }
  await timers.advance(1);
  assert.ok(options.hidden);
  assert.equal(root.activeElement,toggle);
  assert.equal(pair('Receive rate'),'10 Mbit/s10 Mbit/s');
  assert.equal(pair('Receive format'),undefined);
  toggle.click();
  assert.ok(!details.checked);
});

test('Hold Link A compares disjoint groups without polling or treating the held check as live', async t => {
  const timers = controlTimers(t);
  const make = i => ({id:'radio-'+i, state:'reported', link_revision:100+i, signal_dbm:-50-i,
    tx_retries:50, retry_delta:i, window_s:20, connected_s:i*60, beacon_interval_tu:i*100, dtim_period:i, airtime_weight:i*100,
    cached_ap:{age_ms:i,chains:[{index:1,signal_dbm:-40-i}]},
    bss_flags:[i === 1 ? 'cts_protection' : 'short_slot_time'],
    rates:{rx:{rate_100kbps:i*100,mode:'he',mcs:2}}, modulation:{rx:{ru_tones:[106]}}});
  const report = {state:'checked',interface_total:8,checked_at:empty.at,links:[1,2,3,4].map(make)};
  const data = {...empty,wifi_link:report};
  const {root,dom,requests} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const a = get('wifi-pair-a'), b = get('wifi-pair-b'), hold = get('wifi-pair-hold');
  const result = get('wifi-pair-result'), status = get('wifi-pair-status');
  const pair = label => [...result.querySelectorAll('tbody tr')].find(
    tr => tr.cells[0].textContent === label)?.textContent.slice(label.length).replaceAll(' ',' ');
  get('wifi-pair-toggle').click();
  assert.ok(!hold.checked && !hold.closest('[hidden]'));
  hold.focus();
  hold.click();
  const captured = get('wifi-pair-a-time').textContent;
  assert.match(captured,/Held · Checked at/);
  assert.ok(a.disabled && hold.checked && !b.disabled);
  assert.equal(root.activeElement,hold);
  assert.equal(requests.length,1);
  assert.equal(result.querySelector('caption').textContent,'Readings at each check');
  assert.equal(result.querySelector('thead tr').cells[1].getAttribute('aria-label'),'Link A (held) · radio-1 · Home Assistant');
  report.links[0].signal_dbm = -100;
  report.links[0].modulation.rx.ru_tones[0] = 26;
  report.links[0].connected_s = 1200;
  report.links[0].beacon_interval_tu = 500;
  report.links[0].dtim_period = 6;
  report.links[0].airtime_weight = 875;
  report.links[0].cached_ap.chains[0].signal_dbm = -99;
  report.links[0].bss_flags[0] = 'short_preamble';
  report.checked_at += 20;
  await timers.advance(1);
  assert.equal(pair('Last packet'),'-51 dBm-52 dBm');
  assert.equal(pair('Connected for'),'1 min2 min');
  assert.equal(pair('Beacon interval'),'102.4 ms204.8 ms');
  assert.equal(pair('DTIM period'),'Every beaconEvery 2 beacons');
  assert.equal(pair('Airtime weight'),'100200');
  assert.equal(pair('Chain 1 (dBm)'),'-41-42');
  assert.equal(pair('CTS protection'),'On—');
  assert.equal(pair('Short slot time'),'—On');
  assert.equal(pair('Short preamble'),undefined);
  assert.equal(get('wifi-pair-a-time').textContent,captured);
  a.value = '/radio-3/103';
  a.dispatchEvent(new dom.window.Event('change'));
  assert.equal(a.value,'/radio-1/101');
  report.links = [5,6,7,8].map(make);
  report.checked_at += 20;
  await timers.advance(1);
  assert.ok(hold.checked && a.disabled);
  assert.equal(b.value,'/radio-2/102');
  assert.equal(result.childElementCount,0);
  assert.match(status.textContent,/Link B isn’t in this update/);
  b.focus();
  b.value = '/radio-8/108';
  b.dispatchEvent(new dom.window.Event('change'));
  assert.equal(requests.length,3);
  assert.equal(root.activeElement,b);
  assert.equal(pair('Last packet'),'-51 dBm-58 dBm');
  assert.equal(pair('Retries'),'18');
  assert.equal(pair('Receive rate'),'10 Mbit/s80 Mbit/s');
  get('wifi-pair-radio').click();
  assert.equal(pair('Receive tones'),'106106');
  assert.doesNotMatch(result.textContent,/Latest readings/);
  assert.equal(get('wifi-pair-a-time').textContent,captured);
  assert.doesNotMatch(get('wifi-link-rows').textContent,/radio-1/);
  report.links[3].signal_dbm = -67;
  report.checked_at += 20;
  await timers.advance(1);
  assert.equal(pair('Last packet'),'-51 dBm-67 dBm');
  hold.focus();
  hold.click();
  assert.ok(!hold.checked && !a.disabled && hold.closest('[hidden]'));
  assert.equal(root.activeElement,a);
  assert.match(status.textContent,/Link A isn’t in this update/);
  assert.equal(result.childElementCount,0);
  assert.equal(get('wifi-pair-a-time').textContent,'');
  a.value = '/radio-6/106';
  a.dispatchEvent(new dom.window.Event('change'));
  assert.equal(pair('Last packet'),'-56 dBm-67 dBm');
  assert.equal(result.querySelector('caption').textContent,'Latest readings');
});

test('one reporting interface can be held until another group arrives, with no automatic substitute', async t => {
  const timers = controlTimers(t);
  const group = id => Array.from({length:4}, (_,i) => i
    ? {id:'radio-'+(id+i),state:'no_association'}
    : {id:'radio-'+id,state:'reported',signal_dbm:-60-id});
  const station = {state:'checked',links:group(1),interface_total:8};
  const relay = {id:'loft',state:'no_interface',measured_at:empty.at,interfaces:[],station};
  const data = {...empty,wifi_sources:[relay]};
  const {root,dom} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const toggle = get('wifi-pair-toggle'), hold = get('wifi-pair-hold');
  const result = get('wifi-pair-result'), b = get('wifi-pair-b');
  toggle.click();
  assert.equal(b.value,'');
  assert.ok([...b.options].every(option => option.disabled));
  assert.match(get('wifi-pair-status').textContent,/Hold Link A/);
  hold.click();
  assert.match(get('wifi-pair-a-time').textContent,/Held · Check started/);
  station.links = group(5);
  relay.measured_at += 40;
  await timers.advance(1);
  assert.equal(b.value,'');
  assert.equal(result.childElementCount,0);
  assert.equal(get('wifi-pair-status').textContent,'Choose Link B.');
  b.value = 'loft/radio-5';
  b.dispatchEvent(new dom.window.Event('change'));
  assert.match(result.textContent,/-61 dBm-65 dBm/);
  relay.state = 'stale';
  await timers.advance(1);
  assert.ok(!hold.checked && toggle.hidden);
  assert.doesNotMatch(get('wifi-pair').textContent,/loft|dBm|Held ·/);
  relay.state = 'no_interface';
  delete relay.measured_at;
  await timers.advance(1);
  assert.ok(toggle.hidden);
  relay.measured_at = empty.at;
  delete station.interface_total;
  await timers.advance(1);
  assert.ok(toggle.hidden);
});

test('a held Wi-Fi reading ends on replacement, suspension, removal, navigation or loss of access', async t => {
  const timers = controlTimers(t);
  const make = i => ({id:'radio-'+i, state:'reported', link_revision:i, signal_dbm:-60-i});
  const report = {state:'checked',interface_total:8,checked_at:empty.at,links:[1,2,3,4].map(make)};
  const data = {...empty,wifi_link:report};
  const {root,setViewer,setHidden} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const toggle = get('wifi-pair-toggle'), hold = get('wifi-pair-hold');
  const result = get('wifi-pair-result'), a = get('wifi-pair-a');
  function open() {
    toggle.click();
    hold.focus();
    hold.click();
    assert.ok(hold.checked && a.disabled);
  }
  function cleared() {
    assert.ok(!hold.checked && !a.disabled);
    assert.equal(result.childElementCount,0);
    assert.doesNotMatch(get('wifi-pair-a-time').textContent,/Held/);
  }
  open();
  report.links[0].link_revision = 22;
  await timers.advance(1);
  cleared();
  assert.equal(a.value,'changed');
  assert.equal(root.activeElement,toggle);
  toggle.click();
  open();
  report.links = [2,3,4].map(make);
  delete report.interface_total;
  await timers.advance(1);
  cleared();
  assert.equal(a.value,'missing');
  toggle.click();
  report.links = [1,2,3,4].map(make);
  report.interface_total = 8;
  await timers.advance(1);
  open();
  get('tab-overview').click();
  cleared();
  get('tab-sources').click();
  open();
  setHidden(true);
  cleared();
  setHidden(false);
  await tick();
  open();
  setViewer({id:'another-viewer',is_admin:false});
  await tick();
  cleared();
  assert.doesNotMatch(get('wifi-pair').textContent,/radio-1|Home Assistant|dBm/);
});

test('Hold Link A refuses an overdue snapshot and releases a held check on a failed refresh', async t => {
  const timers = controlTimers(t);
  let wall = 100000;
  t.mock.method(Date, 'now', () => wall);
  t.mock.method(performance, 'now', () => 1);
  const links = [1,2,3,4].map(i => ({id:'radio-'+i,state:'reported',signal_dbm:-55-i}));
  const data = {...empty,wifi_link:{state:'checked',interface_total:5,checked_at:empty.at,links}};
  let failed = false;
  const {root,requests} = mount(t, () => {
    if (failed) throw new Error('test outage');
    return data;
  }, {}, false, 'sources');
  const get = id => root.getElementById(id);
  const toggle = get('wifi-pair-toggle'), hold = get('wifi-pair-hold');
  await tick();
  toggle.click();
  wall += 8000;
  hold.click();
  assert.ok(get('readings').hidden && get('wifi-pair').hidden && !hold.checked);
  assert.equal(requests.length,1);
  await timers.advance(1);
  toggle.click();
  hold.click();
  assert.ok(hold.checked && !get('readings').hidden);
  failed = true;
  await timers.advance(1);
  assert.ok(!hold.checked && get('wifi-pair').hidden);
  assert.doesNotMatch(get('wifi-pair').textContent,/radio-1|dBm|Held ·/);
});

test('Wi-Fi link comparison waits for rotated rows and requires a choice after replacement or expiry', async t => {
  const timers = controlTimers(t);
  const make = i => ({id:'radio-'+i,state:'reported',link_revision:i,signal_dbm:-50-i});
  const report = {state:'checked',interface_total:8,links:[1,2,3,4].map(make)};
  const data = {...empty,wifi_link:report};
  const {root,dom} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const toggle = get('wifi-pair-toggle'), output = get('wifi-pair-result');
  const status = get('wifi-pair-status'), b = get('wifi-pair-b');
  toggle.click();
  b.focus();
  assert.equal(b.value,'/radio-2/2');
  report.links = [1,5,6,7].map(make);
  await timers.advance(1);
  assert.equal(root.activeElement,b);
  assert.equal(b.value,'/radio-2/2');
  assert.match(status.textContent,/Link B isn’t in this update/);
  assert.equal(output.childElementCount,0);
  report.links = [4,3,2,1].map(make);
  await timers.advance(1);
  assert.match(output.textContent,/-51 dBm-52 dBm/);
  report.links[2].link_revision = 99;
  await timers.advance(1);
  assert.equal(root.activeElement,b);
  assert.equal(b.value,'changed');
  assert.ok(b.selectedOptions[0].disabled);
  assert.match(status.textContent,/Link B needs a new selection/);
  assert.equal(output.childElementCount,0);
  b.value = '/radio-2/99';
  b.dispatchEvent(new dom.window.Event('change'));
  assert.match(output.textContent,/-51 dBm-52 dBm/);
  report.links[2].state = 'no_association';
  await timers.advance(1);
  assert.match(status.textContent,/Link B has no current readings/);
  assert.equal(output.childElementCount,0);
  report.links = [make(1)];
  await timers.advance(1);
  assert.equal(b.value,'missing');
  assert.equal(root.activeElement,b);
  toggle.click();
  assert.ok(toggle.hidden && get('wifi-pair').hidden);
  assert.equal(root.activeElement,get('wifi-link-table'));
  report.links = [make(1),make(2)];
  await timers.advance(1);
  toggle.click();
  b.focus();
  report.links = [{...make(1),id:'invalid'}];
  await timers.advance(1);
  assert.ok(toggle.hidden && get('wifi-pair').hidden && !output.childElementCount);
  report.links = [make(1),make(1)];
  await timers.advance(1);
  assert.ok(toggle.hidden);
  report.links = [make(1),make(2)];
  await timers.advance(1);
  toggle.click();
  b.focus();
  report.state = 'stale';
  await timers.advance(1);
  assert.ok(toggle.hidden && get('wifi-pair').hidden);
  assert.equal(root.activeElement,get('wifi-link-status'));
  assert.equal(get('wifi-pair').querySelectorAll('option,table').length,0);
});

test('Wi-Fi link picker keeps local and relay aliases separate and restores a displaced choice', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-3',state:'reported',tx_retries:7,interval_reason:'baseline'};
  const relay = {id:'local',state:'no_interface',interfaces:[],measured_at:empty.at-5,
    station:{state:'checked',links:[{id:'radio-3',state:'reported',ack_dbm:-53}]}};
  const data = {...empty,wifi_sources:[relay],wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root,dom,requests,setViewer} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const select = get('wifi-link-select');
  const rows = get('wifi-link-rows');
  const table = get('wifi-link-table');
  const back = get('wifi-link-return');
  const choose = value => {
    select.focus();
    select.value = value;
    select.dispatchEvent(new dom.window.Event('change'));
    assert.equal(root.activeElement,select);
  };
  assert.deepEqual([...select.options].map(opt => opt.text),['All links (2)','radio-3 · Home Assistant','radio-3 · Relay local']);
  const option = select.options[1];
  const value = get('wifi-link-value');
  assert.equal(value.getAttribute('aria-hidden'),'true');
  assert.equal(value.textContent,'All links (2)');
  table.scrollTop = 500;
  choose('/radio-3');
  assert.equal(table.scrollTop,0);
  assert.equal(rows.childElementCount,1);
  assert.match(rows.textContent,/Home Assistantradio-3.*7 retries/);
  assert.doesNotMatch(rows.textContent,/Relay|dBm/);
  assert.ok(get('wifi-link-note').hidden);
  assert.doesNotMatch(get('wifi-link-help').textContent,/ACK/);
  assert.equal(get('wifi-link-result').textContent,'Showing 1 of 2 links.');
  assert.equal(get('wifi-link-result').getAttribute('role'),'status');
  assert.equal(requests.length,1);
  local.tx_retries = 9;
  await timers.advance(1);
  assert.equal(root.activeElement,select);
  assert.equal(select.options[1],option);
  assert.match(rows.textContent,/9 retries/);
  get('tab-overview').click();
  assert.match(get('link-preview').textContent,/Relay local.*-53 dBm/);
  get('go-sources').click();
  assert.equal(root.activeElement,table);
  assert.equal(select.value,'local/radio-3');
  assert.equal(value.textContent,'radio-3 · Relay local');
  assert.equal(rows.childElementCount,1);
  assert.match(rows.textContent,/Relay localradio-3Check started.*Last ACK -53 dBm/);
  assert.ok(get('wifi-link-status').hidden);
  assert.doesNotMatch(get('wifi-link-help').textContent,/Driver totals/);
  assert.equal(back.textContent,'Back to radio-3 · Home Assistant');
  assert.equal(back.hidden,false);
  back.click();
  assert.equal(root.activeElement,select);
  assert.equal(select.value,'/radio-3');
  assert.ok(back.hidden);
  choose('local/radio-3');
  get('tab-overview').click();
  get('wifi-detail-link').click();
  assert.equal(root.activeElement,table);
  assert.equal(select.value,'/radio-3');
  assert.equal(rows.firstElementChild,root.querySelector('[data-link-detail]'));
  assert.equal(back.textContent,'Back to radio-3 · Relay local');
  assert.equal(requests.length,2);
  back.focus();
  relay.station.state = 'stale';
  await timers.advance(1);
  assert.ok(back.hidden && !back.textContent);
  assert.equal(root.activeElement,select);
  assert.doesNotMatch(get('wifi-link').textContent,/Relay local/);
  setViewer({id:'guest',is_admin:false});
  await tick();
  assert.equal(select.options.length,0);
  assert.equal(value.textContent,'');
  assert.equal(get('wifi-link-result').textContent,'');
  relay.station.state = 'checked';
  setViewer(adminViewer);
  await tick();
  assert.equal(select.value,'');
  assert.equal(rows.childElementCount,2);
});

test('Wi-Fi link picker cancels replaced choices and shortcuts even within a partial update', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-3',state:'reported',tx_retries:7,interval_reason:'baseline',link_revision:19};
  const link = {id:'radio-3',state:'reported',ack_dbm:-53,link_revision:19};
  const others = [1,2,4].map(i => ({id:'radio-'+i,state:'no_association'}));
  const station = {state:'checked',interface_total:8,links:[...others,link]};
  const relay = {id:'loft',state:'no_interface',interfaces:[],measured_at:empty.at-5,station};
  const data = {...empty,wifi_sources:[relay],wifi_link:{state:'checked',links:[local]}};
  const {root,dom} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const select = get('wifi-link-select');
  const rows = get('wifi-link-rows');
  const back = get('wifi-link-return');
  const choose = value => {
    select.focus();
    select.value = value;
    select.dispatchEvent(new dom.window.Event('change'));
  };
  choose('/radio-3/19');
  get('tab-overview').click();
  get('go-sources').click();
  assert.equal(select.value,'loft/radio-3/19');
  assert.equal(back.textContent,'Back to radio-3 · Home Assistant');
  back.focus();
  local.link_revision++;
  await timers.advance(1);
  assert.ok(back.hidden && !back.textContent);
  assert.equal(root.activeElement,select);
  assert.match(rows.textContent,/-53 dBm/);
  station.links = [...others,{id:'radio-5',state:'unavailable'}];
  await timers.advance(1);
  assert.match(get('wifi-link-result').textContent,/isn’t in this update/);
  station.links = [...others,{...link,link_revision:20,ack_dbm:-73}];
  await timers.advance(1);
  assert.equal(select.value,'changed');
  assert.ok(select.selectedOptions[0].disabled && !rows.childElementCount);
  assert.equal(root.activeElement,select);
  await timers.advance(1);
  assert.match(get('wifi-link-result').textContent,/different link/);
  choose('loft/radio-3/20');
  assert.equal(get('wifi-link-value').textContent,'radio-3 · Relay loft');
  assert.match(rows.textContent,/-73 dBm/);
  delete station.links.at(-1).link_revision;
  await timers.advance(1);
  assert.equal(select.value,'changed');
  choose('/radio-3/20');
  data.wifi_link = {state:'no_interface',links:[]};
  data.wifi_sources = [];
  await timers.advance(1);
  assert.equal(select.options.length,0);
  data.wifi_link = {state:'checked',links:[{...local,link_revision:21}]};
  await timers.advance(1);
  assert.equal(select.value,'missing');
  assert.equal(rows.childElementCount,0);
  choose('/radio-3/21');
  assert.match(rows.textContent,/7 retries/);
});

test('Wi-Fi traffic IDs appear on demand, separate non-QoS and never replace packet totals', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-1', state:'reported', tid_stats:[
    {tid:16, retries:5, failed:0}, {tid:0, rx_msdu:0, tx_msdu:Number.MAX_SAFE_INTEGER}]};
  const data = {...empty, wifi_link:{state:'checked', checked_at:empty.at, links:[local]}};
  const {root, requests, setViewer} = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  assert.match(get('link-preview').textContent, /Traffic groups.*2/);
  assert.match(get('signal-detail').textContent, /Traffic by ID/);
  get('go-sources').click();
  await tick();
  const details = get('wifi-tids'), rows = get('tid-rows');
  const before = requests.length;
  assert.ok(!details.hidden && !details.open && !rows.childElementCount);
  assert.equal(get('wifi-link-rows').rows[0].cells[2].textContent, '2 traffic groups');
  details.open = true;
  details.dispatchEvent(new dom.window.Event('toggle'));
  assert.equal(requests.length, before);
  assert.ok(get('tid-control').hidden && !get('tid-table').hidden);
  assert.equal(get('tid-link').textContent, 'radio-1 · Home Assistant');
  assert.match(get('tid-time').textContent.trim(), /^Checked /);
  assert.deepEqual([...rows.rows].map(tr => [...tr.cells].map(td => td.textContent)), [
    ['ID 0','0','9,007,199,254,740,991','—','—'], ['Non-QoS','—','—','5','0']]);
  assert.equal(rows.rows[0].cells[0].scope, 'row');
  assert.equal(rows.rows[0].cells[3].getAttribute('aria-label'), 'Not reported');
  assert.equal(rows.rows[1].cells[4].dataset.label, 'Failed');
  const first = rows.firstChild;
  await timers.advance(1);
  assert.equal(rows.firstChild, first);
  local.tid_stats = Array.from({length:17}, (_,tid) => ({tid,rx_msdu:tid}));
  await timers.advance(1);
  assert.equal(rows.rows.length, 17);
  details.open = false;
  details.dispatchEvent(new dom.window.Event('toggle'));
  await timers.advance(1);
  assert.equal(rows.childElementCount, 0);
  details.open = true;
  details.dispatchEvent(new dom.window.Event('toggle'));
  const table = get('tid-table');
  table.focus();
  // Model browsers that drop focus as soon as the disclosure is hidden.
  Object.defineProperty(details, 'hidden', {
    get() { return this.hasAttribute('hidden'); },
    set(hidden) {
      this.toggleAttribute('hidden', hidden);
      if (hidden) table.blur();
    },
  });
  setViewer({id:'another-viewer',is_admin:false});
  assert.ok(!details.open && !rows.childElementCount && !get('tid-stamp').textContent);
  assert.equal(root.activeElement, get('signal-status'));
});

test('Wi-Fi traffic IDs defer hidden updates, keep the selected link and follow a disappearing picker', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-1',state:'reported',link_revision:3,tid_stats:[{tid:0,failed:1}]};
  const remote = {...local,tid_stats:[{tid:0,failed:2}]};
  const relay = {id:'loft',state:'no_interface',interfaces:[],measured_at:empty.at,
    station:{state:'checked',links:[remote]}};
  const data = {...empty,wifi_sources:[relay],wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root, requests} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const details = get('wifi-tids'), rows = get('tid-rows'), select = get('tid-select');
  details.open = true;
  details.dispatchEvent(new dom.window.Event('toggle'));
  select.value = 'loft/radio-1/3';
  select.dispatchEvent(new dom.window.Event('change'));
  const first = rows.firstChild;
  get('tab-overview').click();
  remote.tid_stats[0].failed = 4;
  await timers.advance(1);
  assert.equal(rows.firstChild, first);
  const before = requests.length;
  get('tab-sources').click();
  assert.equal(requests.length, before);
  assert.equal(select.value, 'loft/radio-1/3');
  assert.equal(rows.rows[0].cells[4].textContent, '4');
  select.focus();
  delete local.tid_stats;
  await timers.advance(1);
  assert.ok(get('tid-control').hidden && !get('tid-table').hidden);
  assert.equal(root.activeElement, get('tid-table'));
  get('tab-overview').click();
  remote.link_revision = 4;
  await timers.advance(1);
  assert.ok(!details.open && !rows.childElementCount && !get('tid-stamp').textContent);
  get('tab-sources').click();
  assert.ok(!details.open && get('tid-table').hidden);
});

test('Wi-Fi traffic IDs reject overdue readings even before the next poll', async t => {
  const timers = controlTimers(t);
  let wall = 100000;
  t.mock.method(Date, 'now', () => wall);
  const row = {id:'radio-1',state:'reported',tid_stats:[{tid:0,failed:1}]};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[row]}};
  const {root, requests} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const details = get('wifi-tids');
  details.querySelector('summary').focus();
  wall += 8000;
  details.open = true;
  details.dispatchEvent(new dom.window.Event('toggle'));
  assert.ok(!details.open && get('readings').hidden && !get('tid-rows').childElementCount);
  assert.equal(root.activeElement, get('tab-sources'));
  assert.equal(requests.length, 1);
  await timers.advance(1);
  assert.ok(!get('readings').hidden && !details.hidden && !details.open);
});

test('Wi-Fi traffic IDs follow the link filter and close on replacement, rotation or expiry', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-1', state:'reported', link_revision:4, tid_stats:[{tid:0,failed:9}]};
  const remote = {...local, tid_stats:[{tid:0,failed:12}]};
  const relay = {id:'loft',state:'no_interface',interfaces:[],measured_at:empty.at-5,
    station:{state:'checked',links:[remote]}};
  const data = {...empty,wifi_sources:[relay],wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const details = get('wifi-tids'), table = get('tid-table'), select = get('tid-select');
  function open() {
    details.open = true;
    details.dispatchEvent(new dom.window.Event('toggle'));
  }
  function choose(node, value) {
    node.value = value;
    node.dispatchEvent(new dom.window.Event('change'));
  }
  open();
  assert.deepEqual([...select.options].map(item => item.value), ['', '/radio-1/4', 'loft/radio-1/4']);
  assert.ok(table.hidden);
  choose(select, 'loft/radio-1/4');
  assert.equal(get('tid-link').textContent, 'radio-1 · Relay loft');
  assert.match(get('tid-time').textContent.trim(), /^Check started /);
  assert.equal(get('tid-rows').rows[0].cells[4].textContent, '12');
  table.focus();
  remote.link_revision = 5;
  await timers.advance(1);
  assert.ok(!details.open && table.hidden && !select.options.length && !get('tid-rows').childElementCount);
  assert.equal(root.activeElement, get('wifi-link-table'));
  choose(get('wifi-link-select'), 'loft/radio-1/5');
  open();
  assert.ok(get('tid-control').hidden);
  assert.equal(get('tid-rows').rows[0].cells[4].textContent, '12');
  relay.station = {state:'checked',interface_total:6,links:[2,3,4,5].map(i=>({...remote,id:'radio-'+i,link_revision:i+10}))};
  await timers.advance(1);
  assert.ok(details.hidden && !details.open && !get('tid-stamp').textContent);
  choose(get('wifi-link-select'), '/radio-1/4');
  open();
  assert.equal(get('tid-rows').rows[0].cells[4].textContent, '9');
  data.wifi_link = {state:'stale',links:[local]};
  await timers.advance(1);
  assert.ok(details.hidden && !details.open && !get('tid-rows').childElementCount);
});

test('Wi-Fi traffic IDs reject malformed groups and preserve signal', async t => {
  const timers = controlTimers(t);
  const row = {id:'radio-2',state:'reported',signal_dbm:-53};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[row]}};
  const {root} = mount(t, () => data, {}, false, 'sources');
  await tick();
  const group = {tid:0,tx_msdu:1};
  for (const bad of [null, {}, [], [null], [group, group], [group, {tid:1}], [{tid:17,rx_msdu:0}],
    [{...group,unknown:0}], [{...group,failed:-1}], [{...group,rx_msdu:2**53}], [{...group,retries:true}]]) {
    row.tid_stats = bad;
    await timers.advance(1);
    assert.ok(root.getElementById('wifi-tids').hidden);
    assert.match(root.getElementById('wifi-link-rows').textContent, /-53 dBm/);
  }
});

test('Wi-Fi link picker waits through rotation and never switches to a reused alias after removal', async t => {
  const timers = controlTimers(t);
  const links = numbers => numbers.map(i => ({id:'radio-'+i,state:'reported',signal_dbm:-40-i}));
  const station = {state:'checked',interface_total:8,links:links([1,2,3,4])};
  const relay = {id:'loft',state:'no_interface',interfaces:[],measured_at:empty.at-5,station};
  const data = {...empty,wifi_sources:[relay],wifi_link:{state:'checked',links:links([3])}};
  const {root,dom} = mount(t, () => data, {}, false, 'sources');
  const get = id => root.getElementById(id);
  await tick();
  const select = get('wifi-link-select');
  const rows = get('wifi-link-rows');
  const table = get('wifi-link-table');
  const result = get('wifi-link-result');
  const choose = value => {
    select.value = value;
    select.dispatchEvent(new dom.window.Event('change'));
  };
  choose('loft/radio-3');
  assert.match(rows.textContent,/Relay loftradio-3.*-43 dBm/);
  table.focus();
  station.links = links([5,6,7,8]);
  await timers.advance(1);
  assert.equal(select.value,'loft/radio-3');
  assert.match(result.textContent,/radio-3 · Relay loft isn’t in this update/);
  assert.equal(root.activeElement,select);
  assert.ok(table.hidden && !rows.childElementCount && get('wifi-link-guide').hidden);
  assert.match(get('wifi-link-status').textContent,/loft shows 4 of 8/);
  station.links = links([4,3,2,1]);
  await timers.advance(1);
  assert.equal(select.value,'loft/radio-3');
  assert.equal(root.activeElement,select);
  assert.equal(rows.childElementCount,1);
  assert.match(rows.textContent,/Relay loftradio-3/);
  station.links = links([4,2,1]);
  await timers.advance(1);
  assert.ok(table.hidden && !rows.textContent);
  assert.match(result.textContent,/no longer available/);
  assert.equal(get('wifi-link-value').textContent,'Choose a link');
  assert.equal(select.selectedOptions[0].disabled,true);
  station.links = links([2,3,4,5]);
  await timers.advance(1);
  assert.ok(table.hidden && !rows.textContent);
  choose('');
  assert.equal(rows.childElementCount,5);
  assert.equal(result.textContent,'');
  assert.ok(get('wifi-link-return').hidden);
  select.focus();
  relay.state = 'stale';
  await timers.advance(1);
  assert.ok(get('wifi-link-tools').hidden);
  assert.equal(root.activeElement,table);
  assert.equal(select.options.length,0);
  assert.doesNotMatch(get('wifi-link').textContent,/loft/);
});

test('relay station identity, time, shortcut and expiry stay separate from the local adapter and cache', async t => {
  const local = { state: 'checked', checked_at: empty.at, links: [{ id: 'radio-3', state: 'no_association' }] };
  const relay = { id: 'studio', state: 'no_interface', interfaces: [], measured_at: empty.at - 9,
    station: { state: 'checked', links: [{ id: 'radio-3', state: 'reported', ack_dbm: -66, tx_retries: 12 }] } };
  const data = { ...empty, wifi_link: local, wifi_sources: [relay] };
  const { root } = mount(t, () => data);
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  assert.match(get('signal-status').textContent, /Wi-Fi signal from a relay/);
  assert.equal(get('measure-power').textContent, 'No report');
  assert.equal(get('overview-wifi').textContent, 'Relayed link signal');
  assert.match(get('measure-link').querySelector('button').getAttribute('aria-label'), /Last ACK.*-66 dBm.*Relay studio/);
  get('measure-link').querySelector('button').click();
  assert.equal(root.activeElement, get('wifi-link-table'));
  const rows = get('wifi-link-rows');
  assert.equal(rows.childElementCount, 2);
  assert.match(rows.firstChild.textContent, /Home Assistantradio-3/);
  assert.match(rows.lastChild.textContent, /Relay studioradio-3Check started.*Last ACK -66 dBm.*12 retries/);
  data.wifi_link = null;
  await refresh();
  assert.equal(rows.childElementCount, 1);
  relay.station.state = 'stale';
  await refresh();
  assert.equal(rows.childElementCount, 0);
  assert.equal(root.activeElement, get('wifi-link-status'));
  assert.match(root.activeElement.textContent, /Relay studio.*expired/);
  assert.equal(get('measure-signal').textContent, 'No report');
  relay.state = 'stale';
  relay.station.state = 'checked';
  await refresh();
  assert.equal(get('wifi-link').hidden, true);
  assert.equal(rows.childElementCount, 0);
  assert.equal(root.activeElement, get('wifi-title'));
});

test('Wi-Fi traffic and packet changes share one interval without treating an estimate as measured speed', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-2',state:'reported',expected_kbps:52123,
    traffic:{rx_bytes:2**40,rx_delta_bytes:1250000,tx_bytes:4000,tx_delta_bytes:0,window_s:20},
    packets:{rx_packets:1350,rx_delta_packets:1200,tx_packets:3,tx_delta_packets:1,window_s:20}};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root,requests,setViewer} = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  const preview = get('link-preview');
  assert.match(preview.textContent,/Estimated throughput 52\.123 Mbit\/s.*Over 20 s.*Data received 1\.25 MB.*Data sent 0 B.*Packets received 1,200.*Packets sent 1/);
  assert.doesNotMatch(preview.textContent,/Driver totals|dBm|Idle time|Transmit rate/);
  assert.equal(get('measure-power').textContent,'No report');
  assert.equal(get('measure-signal').textContent,'No report');
  assert.equal(requests.length,1);
  get('go-sources').click();
  assert.equal(root.activeElement,get('wifi-link-table'));
  const detail = get('wifi-link-rows');
  assert.match(detail.textContent,/Estimated throughput 52\.123 Mbit\/s.*Bytes received Last 20 s 1,250,000 Total 1,099,511,627,776/);
  const bytes = detail.querySelector('.link-receive-wide');
  assert.equal(bytes.getAttribute('aria-label'),'Bytes');
  assert.deepEqual([...bytes.querySelectorAll('dl')].map(node => node.getAttribute('aria-label')),['Bytes received','Bytes sent']);
  assert.deepEqual([...bytes.querySelectorAll('dd')].map(node => node.textContent),['1,250,000','1,099,511,627,776','0','4,000']);
  assert.match(detail.textContent,/PacketsReadingLast 20 sTotalReceived1,2001,350Sent13/);
  assert.match(get('wifi-link-help').textContent,/Wi-Fi headers.*speed test.*management messages/);
  local.traffic = {tx_bytes32:4294967295,interval_reason:'totals_only'};
  delete local.packets;
  delete local.expected_kbps;
  await timers.advance(1);
  assert.match(preview.textContent,/Driver totals.*Data sent 4\.29 GB/);
  assert.match(detail.textContent,/Bytes sent \(32-bit\) Total 4,294,967,295/);
  assert.match(get('wifi-link-help').textContent,/32-bit counter can wrap/);
  assert.doesNotMatch(detail.textContent,/Mbit|Packets|Last 20/);
  local.traffic = {rx_bytes32:0,tx_bytes:80,tx_delta_bytes:1,window_s:20};
  await timers.advance(1);
  assert.match(detail.textContent,/Bytes received \(32-bit\) Last 20 s No comparison Total 0/);
  assert.match(detail.textContent,/Bytes sent Last 20 s 1 Total 80/);
  assert.match(preview.textContent,/Data sent 1 B/);
  assert.doesNotMatch(preview.textContent,/Data received/);
  setViewer({id:'guest',is_admin:false});
  await tick();
  assert.equal(detail.childElementCount,0);
  assert.equal(preview.textContent,'');
});

test('Wi-Fi throughput estimates stand alone and malformed traffic never creates a comparison', async t => {
  const timers = controlTimers(t);
  const link = {id:'radio-3',state:'reported',expected_kbps:1};
  const source = {id:'studio',state:'no_interface',interfaces:[],measured_at:empty.at-5,
    station:{state:'checked',links:[link]}};
  const data = {...empty,wifi_sources:[source]};
  const {root} = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  const preview = get('link-preview');
  assert.match(preview.textContent,/Relay studio.*To your access pointEstimated throughput 1 kbit\/s/);
  assert.match(get('signal-detail').textContent,/sending data to your Wi-Fi access point/);
  assert.doesNotMatch(preview.textContent,/Driver totals|Idle time/);
  const rows = get('wifi-link-rows');
  link.rates = {tx:{rate_100kbps:541}};
  for (const [expected, traffic] of [
    [0, {rx_bytes:2**53,interval_reason:'baseline'}],
    [true, {rx_bytes:7,rx_bytes32:7,interval_reason:'baseline'}],
    [2**32, {tx_bytes32:0,interval_reason:'baseline'}],
    [1.25, {rx_bytes32:7,rx_delta_bytes:6,window_s:20}],
    ['55', {tx_bytes:4,tx_delta_bytes:7,window_s:20}],
  ]) {
    Object.assign(link,{expected_kbps:expected,traffic});
    await timers.advance(1);
    assert.match(rows.textContent,/Transmit rate 54\.1 Mbit\/s/);
    assert.doesNotMatch(rows.textContent,/Estimated throughput|Bytes|Last 20/);
  }
  link.traffic = {rx_bytes:8,rx_delta_bytes:0,window_s:20};
  link.packets = {tx_packets:2,tx_delta_packets:1,window_s:21};
  await timers.advance(1);
  assert.doesNotMatch(rows.textContent,/Packets|Bytes/);
  source.station.state = 'stale';
  await timers.advance(1);
  assert.equal(rows.childElementCount,0);
});

test('Wi-Fi link rates stand alone without signal, power, traffic counts or a speed test', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-2',state:'reported',rates:{
    rx:{rate_100kbps:8667,width_mhz:80,mode:'vht',mcs:9,streams:2},
    tx:{rate_100kbps:12010,width_mhz:80,mode:'he',mcs:11,streams:2},
  }};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root,requests,setViewer} = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  const preview = get('link-preview');
  assert.match(get('signal-detail').textContent,/Internet speeds can be slower/);
  assert.equal(get('measure-signal').textContent,'No report');
  assert.equal(get('measure-power').textContent,'No report');
  assert.ok(get('trend-body').hidden);
  assert.equal(requests.length,1);
  assert.deepEqual([...preview.querySelectorAll('dd')].map(el => el.textContent),['866.7 Mbit/s','1,201 Mbit/s']);
  assert.doesNotMatch(preview.textContent,/dBm|Driver totals|MCS|Idle time|Last /);
  get('go-sources').click();
  assert.equal(root.activeElement,get('wifi-link-table'));
  const detail = () => get('wifi-link-rows').querySelector('[data-link-detail]');
  assert.equal(detail().cells[0].dataset.label,'Radio and link rates');
  assert.equal(detail().cells[1].textContent,'Not reported');
  assert.equal(detail().cells[2].textContent,'Not reported');
  assert.deepEqual([...detail().querySelectorAll('.rate-note')].map(el => el.textContent),
    ['VHT · MCS 9 2 streams · 80 MHz','HE · MCS 11 2 streams · 80 MHz']);
  assert.match(get('wifi-link-help').textContent,/internet speed.*modulation and coding.*Streams.*width/);
  delete local.rates.tx;
  local.rates.rx = {rate_100kbps:1};
  await timers.advance(1);
  assert.match(detail().textContent,/Receive rate 0\.1 Mbit\/s/);
  assert.doesNotMatch(detail().textContent,/Transmit rate|MHz/);
  assert.doesNotMatch(get('wifi-link-help').textContent,/MCS|Streams|width/);
  setViewer(adminViewer,true,{locale:{number_format:'decimal_comma'}});
  await tick();
  assert.match(detail().textContent,/0,1 Mbit\/s/);
  data.wifi_link.state = 'stale';
  await timers.advance(1);
  assert.equal(detail(),null);
  assert.ok(preview.hidden && !preview.textContent);
  assert.equal(get('link-radio').textContent,'Radio');
  assert.equal(get('wifi-link-help').textContent,'');
  assert.equal(root.activeElement,get('wifi-link-status'));
});

test('Wi-Fi formats without a rate stay distinct on Overview and the connection table', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-2',state:'reported',coding:{rx:{mode:'ht',mcs:32,width_mhz:40}}};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root} = mount(t, () => data);
  const get = id => root.getElementById(id);
  const detail = () => get('wifi-link-rows').querySelector('[data-link-detail]');
  await tick();
  const preview = get('link-preview');
  assert.match(preview.textContent,/Wi-Fi formatReceive HT · MCS 32/);
  assert.equal(preview.querySelector('dt').getAttribute('aria-label'),'Receive format');
  assert.doesNotMatch(preview.textContent,/Mbit|MHz|dBm/);
  assert.match(get('signal-detail').textContent,/didn’t give a link rate/);
  assert.equal(get('link-radio').textContent,'Radio and format');
  assert.deepEqual([...detail().querySelectorAll('.link-rates dd')].map(el => el.textContent),['HT · MCS 32','40 MHz']);
  assert.match(get('wifi-link-help').textContent,/Missing rate.*modulation and coding/);
  assert.doesNotMatch(get('wifi-link-help').textContent,/internet speed/);
  local.rates = {tx:{rate_100kbps:540}};
  await timers.advance(1);
  assert.match(preview.textContent,/Link rate and format.*Receive HT · MCS 32.*Transmit rate 54 Mbit/);
  get('go-sources').click();
  assert.equal(root.activeElement,get('wifi-link-table'));
  assert.match(detail().textContent,/Receive HT · MCS 32.*Transmit rate 54 Mbit/);
  assert.equal(detail().querySelector('.link-rates dt').getAttribute('aria-label'),'Receive format');
  for (const invalid of [{},{mcs:0},{mode:'ht',mcs:32},{mode:'ht',mcs:77},
      {mode:'ht',mcs:1,rate_100kbps:10},{mode:'ht',mcs:1,rate_100kbps:null},
      {mode:'he',mcs:0,streams:false},{mode:'he',mcs:1,name:'private'}]) {
    local.coding = {rx:invalid};
    await timers.advance(1);
    assert.doesNotMatch(detail().textContent,/Receive |private/);
    assert.match(detail().textContent,/Transmit rate 54 Mbit/);
  }
  local.coding = {tx:{mode:'he',mcs:0},rx:{mode:'ht',mcs:76}};
  await timers.advance(1);
  assert.match(detail().textContent,/Receive HT · MCS 76/);
  assert.doesNotMatch(detail().querySelector('.link-rates').textContent,/Transmit/);
  data.wifi_link.state = 'stale';
  await timers.advance(1);
  assert.equal(detail(),null);
  assert.ok(preview.hidden && !preview.textContent);
});

test('Wi-Fi tones and guard intervals stay in the details of the matching direction', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-2',state:'reported',
    rates:{rx:{rate_100kbps:540,mode:'eht',mcs:2,streams:2}},
    coding:{tx:{mode:'he',mcs:0}},
    modulation:{rx:{guard_ns:800,ru_tones:[996,996,996,484]},tx:{guard_ns:3200,ru_tones:[106]}}};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root,setViewer} = mount(t, () => data);
  const get = id => root.getElementById(id);
  const notes = () => [...get('wifi-link-rows').querySelectorAll('.rate-note')].map(node => node.textContent);
  await tick();
  assert.doesNotMatch(get('link-preview').textContent,/tones|Guard|µs/);
  get('go-sources').click();
  assert.deepEqual(notes(),['EHT · MCS 2 2 streams 3 × 996 + 484 tones Guard 0.8 µs','106 tones Guard 3.2 µs']);
  assert.match(get('wifi-link-help').textContent,/resource unit.*Guard interval.*echoes/);
  assert.doesNotMatch(get('wifi-link-help').textContent,/Reported width/);
  setViewer(adminViewer,true,{locale:{number_format:'decimal_comma'}});
  await tick();
  assert.match(notes()[0],/Guard 0,8 µs/);
  for (const invalid of [{guard_ns:0},{guard_ns:'800'},{short_gi:true},{guard_ns:400},
      {ru_tones:[52,26]},{ru_tones:[26,52]},{ru_tones:['26']},{ru_tones:[996,996,996,996,996]},
      {ru_tones:[26],peer:'private'},{ru_tones:null}]) {
    local.modulation.tx = invalid;
    await timers.advance(1);
    assert.deepEqual(notes(),['EHT · MCS 2 2 streams 3 × 996 + 484 tones Guard 0,8 µs']);
    assert.match(get('wifi-link-rows').textContent,/HE · MCS 0/);
  }
  local.rates.rx.mcs = 14;
  local.coding.tx = {mode:'s1g',mcs:1};
  local.modulation.tx = {short_gi:true};
  await timers.advance(1);
  assert.deepEqual(notes(),['EHT · MCS 14 2 streams','Short guard']);
  local.modulation.rx = {ru_tones:[996,996]};
  await timers.advance(1);
  assert.match(notes()[0],/2 × 996 tones/);
  local.rates.rx.width_mhz = 80;
  local.modulation.tx = {short_gi:1};
  await timers.advance(1);
  assert.deepEqual(notes(),['EHT · MCS 14 2 streams · 80 MHz']);
  assert.doesNotMatch(get('wifi-link-help').textContent,/Guard interval|resource unit/);
  delete local.rates;
  local.coding.tx = {mode:'uhr',mcs:23};
  local.modulation.tx = {guard_ns:1600,ru_tones:[52,26]};
  await timers.advance(1);
  assert.deepEqual(notes(),['52 + 26 tones Guard 1,6 µs']);
  data.wifi_link.state = 'stale';
  await timers.advance(1);
  assert.deepEqual(notes(),[]);
  assert.equal(get('wifi-link-help').textContent,'');
});

test('A malformed rate leaves the other direction, signal and counters independent', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-1',state:'reported',signal_dbm:-55,tx_retries:7,interval_reason:'baseline',
    rates:{rx:{rate_100kbps:72058,mode:'eht',mcs:13,streams:3,width_mhz:320}}};
  const {root} = mount(t, () => ({...empty,wifi_link:{state:'checked',links:[local]}}));
  const get = id => root.getElementById(id);
  await tick();
  const row = () => get('wifi-link-rows').firstElementChild;
  for (const fields of [{rate_100kbps:false},{rate_100kbps:0},{rate_100kbps:2**32},
      {rate_100kbps:1.5},{mode:'other',mcs:0},{mode:'uhr',mcs:16},{streams:1},
      {mode:'ht',mcs:0,streams:1},{mode:'s1g',mcs:10,streams:5},{mode:'he',mcs:14},
      {mode:'vht',mcs:0,streams:null},{mcs:1},{width_mhz:20},{width_mhz:0},{foo:1},
      {mode:'he',mcs:0,width_mhz:320},{mode:'uhr',mcs:14,width_mhz:40},{mode:'s1g',mcs:10,width_mhz:4}]) {
    local.rates.tx = {rate_100kbps:650,...fields};
    await timers.advance(1);
    assert.match(row().textContent,/7,205\.8 Mbit\/s.*320 MHz.*-55 dBm.*7 retries/);
    assert.doesNotMatch(row().textContent,/Transmit rate/);
    assert.match(get('link-preview').textContent,/7,205\.8 Mbit\/s.*-55 dBm/);
  }
  local.rates.tx = {rate_100kbps:100,mode:'uhr',mcs:23,streams:1};
  await timers.advance(1);
  assert.match(row().textContent,/Transmit rate 10 Mbit\/sUHR · MCS 23 1 stream/);
  local.rates = {rx:{rate_100kbps:1,mode:'s1g',mcs:0,width_mhz:1}};
  await timers.advance(1);
  assert.match(row().textContent,/S1G · MCS 0 1 MHz/);
  local.state = 'unavailable';
  await timers.advance(1);
  assert.doesNotMatch(row().textContent,/Mbit|S1G/);
  assert.ok(get('link-preview').hidden);
});

test('Overview shows comparable Wi-Fi readings from one link without inventing signal or power', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-3',state:'reported',tx_retries:999,interval_reason:'baseline'};
  const remote = {id:'radio-3',state:'reported',tx_failed:7,failed_delta:0,window_s:20,
    receive:{frames:900,frames_delta:52,fcs_errors:2,fcs_errors_delta:0,drops:1,window_s:20},
    airtime:{rx_us:1000000,rx_delta_us:12500,window_s:20},
    beacons:{received:800,loss_events:3,loss_events_delta:1,window_s:20}};
  const relay = {id:'studio', state:'no_interface',interfaces:[],measured_at:empty.at-7,
    station:{state:'checked',links:[remote]}};
  const data = {...empty,wifi_sources:[relay],wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root,requests,setViewer} = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  const preview = get('link-preview');
  assert.equal(preview.hidden,false);
  assert.equal(preview.dataset.primary,'true');
  assert.equal(get('trend-title').textContent,'Wi-Fi link');
  assert.match(get('signal-status').textContent,/Wi-Fi report from a relay/);
  assert.equal(get('overview-wifi').textContent,'Link reported by a relay');
  assert.equal(get('measure-signal').textContent,'No report');
  assert.equal(get('measure-power').textContent,'No report');
  assert.ok(get('trend-empty-title').hidden);
  assert.match(get('trend-empty-detail').textContent,/Activity appears when saved Wi-Fi results or Bluetooth counts arrive/);
  assert.equal(preview.querySelector('p').textContent,'Relay studio · radio-3');
  assert.equal(preview.querySelector('strong').textContent,'Over 20 s');
  assert.deepEqual([...preview.querySelectorAll('dl > div')].map(node => node.textContent),
    ['Frames received 52','Failed frame checks 0','Beacon loss events 1','Receive airtime 12.5 ms','Failed transmissions 0']);
  assert.doesNotMatch(preview.textContent,/999|900|Packets dropped|Beacons received|%|dBm/);
  assert.equal(get('wifi-detail-link').hidden,true);
  assert.equal(get('go-sources').textContent,'View Wi-Fi link');
  assert.equal(requests.length,1);
  get('go-sources').click();
  assert.equal(root.activeElement,get('wifi-link-table'));
  assert.equal(root.querySelector('[data-link-detail]'),get('wifi-link-rows').lastElementChild);
  get('tab-overview').click();
  relay.station.state = 'stale';
  await timers.advance(1);
  assert.match(preview.textContent,/Home Assistant · radio-3Driver totals.*Retries 999/);
  assert.doesNotMatch(preview.textContent,/studio|Failed frame checks|Over/);
  assert.equal(get('overview-wifi').textContent,'Local link reported');
  data.wifi_link.state = 'stale';
  await timers.advance(1);
  assert.ok(preview.hidden && !preview.textContent);
  assert.equal(root.querySelector('[data-link-detail]'),null);
  assert.equal(get('go-sources').textContent,'View data sources');
  assert.equal(get('trend-title').textContent,'Nearby activity');
  assert.ok(!get('trend-empty-title').hidden);
  assert.doesNotMatch(get('trend-empty-detail').textContent,/Activity appears when/);
  relay.station.state = 'checked';
  await timers.advance(1);
  assert.match(preview.textContent,/studio/);
  setViewer({id:'guest',is_admin:false});
  await tick();
  assert.ok(preview.hidden && !preview.textContent);
  assert.doesNotMatch(get('wifi-link-rows').textContent,/studio/);
  assert.equal(get('signal-status').textContent,'Administrator access required');
});

test('saved access point readings keep cache age and adapter units apart from station signal', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-2',state:'reported',cached_ap:{age_ms:0,signal_mbm:-6017,
    chains:[{index:3,signal_dbm:-55},{index:0,signal_dbm:-62}]}};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root,requests,setViewer} = mount(t, () => data);
  const get = id => root.getElementById(id);
  const text = id => get(id).textContent;
  await tick();
  assert.match(text('link-preview'),/Saved access pointEntry age 0 ms.*Signal -60.17 dBm.*Chain 0 -62 dBm/);
  assert.match(text('signal-detail'),/older than the entry/);
  assert.equal(get('go-sources').dataset.target,'wifi-link-detail');
  assert.equal(text('measure-power'),'No report');
  const before = requests.length;
  get('go-sources').click();
  assert.equal(requests.length,before);
  assert.match(text('wifi-link-rows'),/Chain 0 -62 dBm.*Chain 3 -55 dBm/);
  assert.equal(root.querySelector('[data-link-signal]'),null);
  assert.match(text('wifi-link-help'),/without replacing the signal/);
  const peer = {id:'radio-2',state:'reported',cached_ap:{age_ms:120000,score:0}};
  const source = {id:'loft',state:'no_interface',measured_at:empty.at-5,interfaces:[],
    station:{state:'checked',links:[peer]}};
  data.wifi_sources = [source];
  local.signal_dbm = -40;
  local.chains = [{index:3,signal_dbm:-45}];
  await timers.advance(1);
  assert.match(text('wifi-link-rows'),/Last packet -40 dBm.*Chain 3 latest -45 dBm.*Saved access point/);
  assert.match(text('wifi-link-help'),/different scales/);
  get('wifi-pair-toggle').click();
  const result = get('wifi-pair-result');
  const tables = () => [...result.querySelectorAll('table')];
  assert.deepEqual(tables().map(table => table.caption.textContent),['Latest readings','Saved access point']);
  assert.doesNotMatch(tables()[0].textContent,/60.17|score|Entry age/);
  const savedRows = () => [...tables()[1].tBodies[0].rows].map(row => [...row.cells].map(cell => cell.textContent));
  assert.deepEqual(savedRows(), [
    ['Entry age (s)','0','120'], ['Signal (dBm)','-60.17','—'], ['Score (0–100)','—','0'],
    ['Chain 0 (dBm)','-62','—'], ['Chain 3 (dBm)','-55','—'],
  ]);
  assert.doesNotMatch(result.textContent,/Changes between checks|%/);
  assert.match(result.textContent,/signal can be older than the saved entry.*Compare scores only on the same adapter/);
  assert.doesNotMatch(result.textContent,/older than the checks/);
  local.cached_ap.age_ms = 1;
  peer.cached_ap.age_ms = 119999;
  await timers.advance(1);
  assert.deepEqual(savedRows()[0], ['Entry age (s)','0.001','119.999']);
  delete local.cached_ap;
  source.state = 'stale';
  await timers.advance(1);
  assert.doesNotMatch(text('wifi-link-rows') + text('wifi-link-help') + result.textContent,/Saved access point|Adapter score/);
  local.cached_ap = {age_ms:5,signal_mbm:-6123};
  await timers.advance(1);
  assert.match(text('wifi-link-rows'),/-61.23 dBm/);
  setViewer({id:'limited',is_admin:false});
  await tick();
  assert.doesNotMatch(text('wifi-link-rows') + text('link-preview') + text('wifi-link-help'),/Saved access point|61.23/);
});

test('invalid saved signals never hide independent station metrics or enable signal actions', async t => {
  const timers = controlTimers(t);
  const row = {id:'radio-1',state:'reported',inactive_ms:5};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[row]}};
  const {root} = mount(t, () => data, {}, false, 'sources');
  const text = () => root.getElementById('wifi-link-rows').textContent;
  await tick();
  const chain = {index:1,signal_dbm:-72};
  for (const raw of [
    {}, {age_ms:0}, {age_ms:true,score:1}, {age_ms:-1,score:1}, {age_ms:120001,score:1},
    {age_ms:1,signal_mbm:-5200,score:0}, {age_ms:0,signal_mbm:0}, {age_ms:1,signal_mbm:-12701},
    {age_ms:1,score:101}, {age_ms:1,score:'8'}, {age_ms:1,score:90,ssid:'hidden'},
    {age_ms:2,chains:[]}, {age_ms:2,chains:[chain,chain]}, {age_ms:2,chains:[{...chain,index:4}]},
    {age_ms:2,chains:[{...chain,signal_dbm:-129}]}, {age_ms:2,chains:[{...chain,signal_avg_dbm:-64}]},
  ]) {
    row.cached_ap = raw;
    await timers.advance(1);
    assert.doesNotMatch(text(),/Saved access point|hidden|dBm/);
    assert.match(text(),/Idle at check: 5 ms/);
    assert.equal(root.querySelector('[data-link-signal]'),null);
  }
  row.cached_ap = {age_ms:2,chains:[chain]};
  await timers.advance(1);
  assert.match(text(),/Entry age 2 ms.*Chain 1 -72 dBm/);
  row.state = 'unavailable';
  await timers.advance(1);
  assert.doesNotMatch(text(),/Saved access point|dBm/);
});

test('airtime weight stays a per-adapter setting even when it is the only link detail', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-2',state:'reported',airtime_weight:256};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root,requests} = mount(t, () => data);
  const get = id => root.getElementById(id);
  const text = id => get(id).textContent;
  await tick();
  assert.match(text('link-preview'),/At last checkAirtime weight 256/);
  assert.match(text('signal-detail'),/schedule traffic.*airtime the link used/);
  assert.doesNotMatch(text('link-preview'),/beacon|Driver totals|received|%|dBm/i);
  assert.equal(text('measure-power'),'No report');
  const count = requests.length;
  get('go-sources').click();
  assert.equal(requests.length,count);
  assert.match(text('wifi-link-rows'),/Airtime weight 256/);
  assert.match(text('wifi-link-help'),/same adapter/);
  for (const bad of [false,null,1.9,-1,0,'20',65536,undefined]) {
    local.airtime_weight = bad;
    await timers.advance(1);
    assert.doesNotMatch(text('wifi-link-rows') + text('wifi-link-help'),/Airtime weight/);
    assert.ok(get('link-preview').hidden);
  }
  local.airtime_weight = 65535;
  const peer = {id:'radio-2',state:'reported',airtime_weight:1};
  const source = {id:'loft',state:'no_interface',measured_at:empty.at-5,interfaces:[],
    station:{state:'checked',links:[peer]}};
  data.wifi_sources = [source];
  await timers.advance(1);
  get('wifi-pair-toggle').click();
  assert.match(text('wifi-pair-result'),/Airtime weight65,5351.*Each adapter uses its own weights/);
  assert.doesNotMatch(text('wifi-pair-result'),/Changes between checks|%/);
  delete peer.airtime_weight;
  peer.airtime = {tx_us:0,interval_reason:'baseline'};
  await timers.advance(1);
  assert.match(text('wifi-pair-result'),/Airtime weight65,535—/);
  assert.match(text('wifi-link-rows'),/Total airtime Sent 0 μs/);
  source.state = 'stale';
  local.state = 'no_association';
  await timers.advance(1);
  assert.equal(text('wifi-pair-result'),'');
  assert.ok(get('link-preview').hidden);
  assert.doesNotMatch(text('wifi-link-rows') + text('wifi-link-help'),/Airtime weight/);
});

test('Wi-Fi options show only confirmed flags and keep blank comparisons distinct from off', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-2',state:'reported',bss_flags:['short_slot_time','cts_protection']};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root,requests} = mount(t, () => data);
  const get = id => root.getElementById(id);
  const text = id => get(id).textContent;
  await tick();
  assert.match(text('link-preview'),/At last checkCTS protection On Short slot time On/);
  assert.match(text('signal-detail'),/Wi-Fi options.*enabled/);
  assert.doesNotMatch(text('link-preview'),/Short preamble|Off|dBm|%/);
  const count = requests.length;
  get('go-sources').click();
  assert.equal(requests.length,count);
  assert.match(text('wifi-link-help'),/clear-to-send.*shorter steps/);
  assert.doesNotMatch(text('wifi-link-help'),/Short preamble/);
  local.dtim_period = 1;
  for (const bad of [false,null,{},'short_preamble',[1],['cts_protection',false],['short_preamble','unknown'],
      ['short_preamble','short_preamble'],['__proto__'],[],undefined]) {
    local.bss_flags = bad;
    await timers.advance(1);
    assert.doesNotMatch(text('wifi-link-rows') + text('wifi-link-help'),/CTS protection|Short preamble|Short slot time/);
    assert.match(text('wifi-link-rows'),/Every beacon/);
  }
  local.bss_flags = ['cts_protection','short_preamble'];
  const peer = {id:'radio-2',state:'reported',bss_flags:['short_preamble','short_slot_time']};
  const source = {id:'loft',state:'no_interface',measured_at:empty.at-5,interfaces:[],
    station:{state:'checked',links:[peer]}};
  data.wifi_sources = [source];
  await timers.advance(1);
  get('wifi-pair-toggle').click();
  assert.match(text('wifi-pair-result'),/CTS protectionOn—Short preambleOnOnShort slot time—On/);
  assert.match(text('wifi-pair-result'),/option may still be on/);
  assert.doesNotMatch(text('wifi-pair-result'),/Changes between checks|Off/);
  peer.bss_flags = [...local.bss_flags];
  await timers.advance(1);
  assert.match(text('wifi-pair-result'),/DTIM periodEvery beacon—.*A dash means no reading/);
  assert.doesNotMatch(text('wifi-pair-result'),/option may still be on/);
  source.state = 'stale';
  local.state = 'no_association';
  await timers.advance(1);
  assert.equal(text('wifi-pair-result'),'');
  assert.ok(get('link-preview').hidden);
  assert.doesNotMatch(text('wifi-link-rows') + text('wifi-link-help'),/CTS protection|Short slot time|Short preamble/);
});

test('Wi-Fi beacon schedules stand alone and never imply reception or a wake schedule', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-2',state:'reported',beacon_interval_tu:100,dtim_period:3};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root,requests} = mount(t, () => data);
  const get = id => root.getElementById(id);
  const text = id => get(id).textContent;
  await tick();
  assert.match(text('link-preview'),/At last checkBeacon interval 102\.4 ms DTIM period Every 3 beacons/);
  assert.match(text('signal-detail'),/beacon schedule.*wake up/);
  assert.doesNotMatch(text('link-preview'),/Idle|Driver totals|received|loss|dBm/i);
  assert.match(text('wifi-link-help'),/time unit.*1\.024 ms.*multicast/);
  const count = requests.length;
  get('go-sources').click();
  assert.equal(requests.length,count);
  assert.match(text('wifi-link-rows'),/102\.4 ms \(100 TU\).*Every 3 beacons/);
  for (const bad of [false,null,1.9,-1,0,'20',65536]) {
    local.beacon_interval_tu = bad;
    await timers.advance(1);
    assert.doesNotMatch(text('wifi-link-rows') + text('wifi-link-help'),/Beacon interval/);
    assert.match(text('wifi-link-rows'),/Every 3 beacons/);
    local.beacon_interval_tu = 1;
    local.dtim_period = bad === 65536 ? 256 : bad;
    await timers.advance(1);
    assert.match(text('wifi-link-rows'),/1\.024 ms \(1 TU\)/);
    assert.doesNotMatch(text('wifi-link-rows') + text('wifi-link-help'),/DTIM period/);
    local.dtim_period = 3;
  }
  local.beacon_interval_tu = 65535;
  local.dtim_period = 255;
  const station = {state:'checked',links:[{id:'radio-2',state:'reported',dtim_period:1}]};
  const source = {id:'loft',state:'no_interface',measured_at:empty.at-5,interfaces:[],station};
  data.wifi_sources = [source];
  await timers.advance(1);
  get('wifi-pair-toggle').click();
  assert.match(text('wifi-pair-result'),/Beacon interval67,107\.84 ms—DTIM periodEvery 255 beaconsEvery beacon/);
  assert.doesNotMatch(text('wifi-pair-result'),/Changes between checks/);
  source.state = 'stale';
  local.state = 'no_association';
  await timers.advance(1);
  assert.equal(text('wifi-pair-result'),'');
  assert.ok(get('link-preview').hidden);
  assert.doesNotMatch(text('wifi-link-rows') + text('wifi-link-help'),/Beacon interval|DTIM period/);
});

test('Wi-Fi connection time stays at the check and separate from idle time, totals and stale links', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-2',state:'reported',connected_s:0};
  const data = {...empty,wifi_link:{state:'checked',checked_at:empty.at,links:[local]}};
  const {root,requests} = mount(t, () => data);
  const get = id => root.getElementById(id);
  const text = id => get(id).textContent.replaceAll(' ',' ');
  await tick();
  assert.match(text('link-preview'),/At last checkConnected for 0 s/);
  assert.match(text('signal-detail'),/access point.*Sleep time/);
  assert.doesNotMatch(text('link-preview'),/Idle|Driver totals|signal/i);
  assert.match(text('wifi-link-help'),/time spent asleep/);
  await timers.advance(1);
  assert.match(text('link-preview'),/Connected for 0 s/);
  for (const bad of [false,null,1.9,-1,2**32,'20']) {
    local.connected_s = bad;
    await timers.advance(1);
    assert.ok(get('link-preview').hidden);
    assert.doesNotMatch(text('wifi-link-rows') + text('wifi-link-help'),/Connected for/);
  }
  Object.assign(local, {connected_s:93784, inactive_ms:0});
  await timers.advance(1);
  assert.match(text('link-preview'),/Connected for 1 d 2 h 3 min 4 s Idle time 0 ms/);
  assert.equal(text('go-sources'),'View Wi-Fi link');
  get('go-sources').click();
  assert.match(text('wifi-link-rows'),/Connected for 1 d 2 h 3 min 4 sIdle at check: 0 ms/);
  const station = {state:'checked',links:[{id:'radio-2',state:'reported',connected_s:2**32-1}]};
  const source = {id:'loft',state:'no_interface',measured_at:empty.at-5,interfaces:[],station};
  data.wifi_sources = [source];
  await timers.advance(1);
  const count = requests.length;
  get('wifi-pair-toggle').click();
  assert.equal(requests.length,count);
  assert.match(text('wifi-pair-result'),/Connected for1 d 2 h 3 min 4 s49,710 d 6 h 28 min 15 sIdle time0 ms—/);
  local.connected_s = 1;
  await timers.advance(1);
  assert.match(text('wifi-pair-result'),/Connected for1 s49,710 d/);
  assert.doesNotMatch(text('wifi-pair-result'),/Changes between checks|reset|disconnected/i);
  source.state = 'stale';
  await timers.advance(1);
  assert.equal(text('wifi-pair-result'),'');
  assert.doesNotMatch(text('wifi-link-rows'),/49,710/);
  get('wifi-pair-toggle').click();
  local.state = 'no_association';
  await timers.advance(1);
  assert.doesNotMatch(text('wifi-link-rows'),/Connected for/);
});

test('Idle time and baseline airtime stay useful without counters, even at zero', async t => {
  const timers = controlTimers(t);
  const row = {id:'radio-2',state:'reported',inactive_ms:0};
  const data = {...empty,wifi_link:{state:'checked',links:[row]}};
  const {root} = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  const preview = get('link-preview');
  assert.match(preview.textContent,/At last checkIdle time 0 ms/);
  assert.match(get('signal-detail').textContent,/Idle time/);
  row.airtime = {tx_us:0,rx_us:2500000,interval_reason:'reset'};
  await timers.advance(1);
  assert.match(preview.textContent,/Driver totals.*Receive airtime 2.5 s.*Transmit airtime 0 μs/);
  assert.doesNotMatch(preview.textContent,/Idle time/);
  row.airtime = {tx_us:false,interval_reason:'baseline'};
  row.inactive_ms = -1;
  row.tx_retries = 2**32;
  await timers.advance(1);
  assert.ok(preview.hidden && !preview.textContent);
  assert.match(get('signal-status').textContent,/No recent radio readings/);
  row.tx_retries = 3;
  row.retry_delta = 4;
  row.window_s = 20;
  await timers.advance(1);
  assert.match(preview.textContent,/Driver totals.*Retries 3/);
  assert.doesNotMatch(preview.textContent,/Over|Retries 4/);
  Object.assign(row, {retry_delta:0, tx_failed:3, failed_delta:2});
  await timers.advance(1);
  assert.deepEqual([...preview.querySelectorAll('dl > div')].map(node => node.textContent),
    ['Retries 0','Failed transmissions 2']);
  row.failed_delta = null;
  await timers.advance(1);
  assert.match(preview.textContent,/Over 20 sRetries 0/);
  assert.doesNotMatch(preview.textContent,/Failed transmissions/);
  row.state = 'no_association';
  await timers.advance(1);
  assert.ok(preview.hidden && !preview.textContent);
});

test('Secondary Wi-Fi link shortcut respects signal, chart and alert priority and recovers focus', async t => {
  const timers = controlTimers(t);
  const signal = {id:'radio-1',state:'reported',signal_dbm:-55};
  const other = {id:'radio-2',state:'reported',beacons:{loss_events:0,interval_reason:'baseline'}};
  const data = {...empty,wifi_link:{state:'checked',links:[signal,other]}};
  const {root} = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  const link = get('wifi-detail-link');
  assert.equal(get('go-sources').textContent,'View link signal');
  assert.ok(!link.hidden && !get('link-preview').hidden);
  assert.match(get('link-preview').textContent,/radio-1Signal strengthLast packet -55 dBm/);
  assert.doesNotMatch(get('link-preview').textContent,/radio-2|events/);
  link.click();
  assert.equal(root.activeElement,get('wifi-link-table'));
  assert.match(root.querySelector('[data-link-detail]').textContent,/radio-2/);
  assert.match(root.querySelector('[data-link-signal]').textContent,/radio-1/);
  get('tab-overview').click();
  link.focus();
  signal.signal_dbm = null;
  data.trends = [{at:empty.at,ble:2}];
  data.alarm = true;
  data.ble = {state:'fresh',count:2};
  await timers.advance(1);
  assert.equal(root.activeElement,link);
  assert.equal(get('go-sources').textContent,'View Bluetooth');
  assert.match(get('signal-status').textContent,/Sustained power rise/);
  assert.ok(get('link-preview').hidden && !get('trend-body').hidden);
  other.state = 'unavailable';
  await timers.advance(1);
  assert.equal(root.activeElement,get('go-sources'));
  assert.ok(link.hidden);
  link.click();
  assert.equal(get('page-overview').hidden,false);
});

test('station inactivity is separate from beacon and acknowledgement signal and sample time', async t => {
  const local = { id: 'radio-3', state: 'reported', inactive_ms: 0 };
  const report = { state: 'checked', checked_at: empty.at, links: [local] };
  const { root } = mount(t, () => ({ ...empty, wifi_link: report }));
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  const rows = get('wifi-link-rows');
  assert.match(rows.textContent, /Idle at check: 0 ms/);
  assert.match(get('wifi-link-help').textContent, /since the radio last sent or received/);
  assert.doesNotMatch(get('wifi-link-help').textContent, /ACK|Chain|Signal/);
  assert.equal(get('measure-signal').textContent, 'No report');
  for (const [field, expected] of [['beacon_avg_dbm', 'Beacon average'], ['ack_dbm', 'Last ACK'], ['ack_avg_dbm', 'Average ACK']]) {
    local[field] = -71;
    local.inactive_ms = 824;
    await refresh();
    assert.equal(get('measure-link').textContent, '-71 dBm');
    assert.ok(get('measure-link-label').textContent.includes(expected));
    assert.equal(get('measure-power').textContent, 'No report');
    const reading = rows.querySelector('[data-link-signal] .link-readings');
    assert.equal(reading.querySelector('dt').textContent, expected);
    assert.equal(reading.querySelector('dd').textContent, '-71 dBm');
    assert.match(rows.textContent, /Idle at check: 824 ms/);
    assert.match(get('wifi-link-help').textContent, /driver doesn’t say when it measured the signal/);
    assert.deepEqual([...get('wifi-link-help').querySelectorAll('dl dt')].map(term => term.textContent),
      ['Signal strength', field.startsWith('ack') ? 'ACK' : 'Beacon average', 'Idle time']);
    delete local[field];
  }
  Object.assign(local, { inactive_ms: 2 ** 32, ack_dbm: -129, ack_avg_dbm: false, beacon_avg_dbm: 0.1 });
  await refresh();
  assert.doesNotMatch(rows.textContent, /Idle at check|dBm/);
  assert.equal(get('measure-signal').textContent, 'No report');
  Object.assign(local, { inactive_ms: 201, ack_dbm: -79, state: 'unavailable' });
  await refresh();
  assert.doesNotMatch(rows.textContent, /Idle at check|dBm/);
  report.state = 'stale';
  await refresh();
  assert.equal(rows.childElementCount, 0);
  assert.equal(get('wifi-link-help').textContent, '');
  assert.equal(get('wifi-link-guide').hidden, true);
  assert.equal(get('wifi-link-note').hidden, true);
});

test('Wi-Fi link reporting distinguishes missing signals, zero counts and unusable intervals', async t => {
  const local = { id: 'radio-1', state: 'reported', tx_retries: 1, tx_failed: 1, retry_delta: 0, failed_delta: 1, window_s: 20 };
  const report = { state: 'checked', checked_at: empty.at, links: [local] };
  const { root } = mount(t, () => ({ ...empty, wifi_link: report }), {}, false, 'sources');
  const get = id => root.getElementById(id);
  const cells = () => get('wifi-link-rows').firstElementChild.cells;
  const refresh = async changes => {
    Object.assign(local, changes);
    get('refresh').click();
    await tick();
  };
  await tick();
  assert.equal(cells()[1].textContent, 'Not reported');
  assert.match(cells()[2].textContent, /Over 20 s 0 retries · 1 failure.*Driver totals 1 retry · 1 failure/);
  await refresh({ signal_dbm: -127, signal_avg_dbm: 0, tx_retries: 0, tx_failed: 0, failed_delta: 0 });
  assert.match(cells()[1].textContent, /Last packet -127 dBm.*Average 0 dBm/);
  assert.match(cells()[2].textContent, /Over 20 s 0 retries · 0 failures.*Driver totals 0 retries · 0 failures/);
  for (const invalid of [-1, 0.5, 1, 2 ** 32, true]) {
    await refresh({ retry_delta: invalid });
    assert.doesNotMatch(cells()[2].textContent, /Over /);
  }
  await refresh({ retry_delta: 0, interval_reason: 'reset' });
  assert.match(cells()[2].textContent, /counter restarted/);
  assert.doesNotMatch(cells()[2].textContent, /Over /);
  for (const state of ['no_metrics', 'unavailable', 'ambiguous', 'no_association']) {
    await refresh({ state });
    assert.equal(cells().length, 2);
    assert.equal(cells()[1].colSpan, 2);
    assert.equal(cells()[1].headers, 'link-signal link-counters');
    assert.doesNotMatch(cells()[1].textContent, /dBm|retries|failures|reset/);
    assert.ok(cells()[1].textContent.length > 0);
    assert.equal(get('measure-signal').textContent, 'No report');
  }
  await refresh({ state: 'reported', tx_retries: undefined, tx_failed: null, interval_reason: 'no_counters' });
  assert.equal(cells()[2].textContent, 'Not reported');
});

test('Wi-Fi beacon loss events stay distinct from missed beacons and packet counts', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-1',state:'reported',beacons:{
    received:70,received_delta:30,loss_events:2,loss_events_delta:0,window_s:20}};
  const report = {state:'checked',checked_at:empty.at,links:[local]};
  const {root,requests} = mount(t, () => ({...empty,wifi_link:report}), {}, false, 'sources');
  await tick();
  const links = root.getElementById('wifi-link-rows');
  const help = root.getElementById('wifi-link-help');
  const captions = () => [...links.querySelectorAll('caption')].map(node => node.textContent);
  assert.deepEqual(captions(),['Wi-Fi beacons']);
  assert.deepEqual([...links.querySelectorAll('td td')].map(cell => cell.textContent),['30','70','0','2']);
  assert.match(help.textContent,/Power saving.*One event can cover several missed beacons/);
  assert.doesNotMatch(links.textContent,/%|dBm|missed|Frames/);
  assert.equal(requests.length,1);
  local.receive = {frames:80,frames_delta:5,window_s:20};
  await timers.advance(1);
  assert.deepEqual(captions(),['Receive counts','Wi-Fi beacons']);
  local.beacons.window_s = 18;
  await timers.advance(1);
  assert.deepEqual(captions(),[]);
  local.beacons = {received:1,interval_reason:'changed'};
  await timers.advance(1);
  assert.deepEqual(captions(),[]);
  local.beacons = {loss_events:1,interval_reason:'reset'};
  await timers.advance(1);
  assert.deepEqual(captions(),['Receive counts','Wi-Fi beacons']);
  assert.match(links.textContent,/Loss events.*restarted/);
  assert.doesNotMatch(help.textContent,/Power saving/);
  local.beacons = {loss_events:2**32,interval_reason:'reset'};
  await timers.advance(1);
  assert.deepEqual(captions(),['Receive counts']);
  assert.doesNotMatch(help.textContent,/Beacon loss events/);
});

test('Wi-Fi receive counters distinguish missing intervals, zeroes and independent resets', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-1',state:'reported',receive:{frames:300,frames_delta:10,
    fcs_errors:2,fcs_errors_delta:0,drops:1,window_s:20}};
  const report = {state:'checked',checked_at:empty.at,links:[local]};
  const {root,requests} = mount(t, () => ({...empty,wifi_link:report}), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const table = () => get('wifi-link-rows').querySelector('.link-receive');
  const values = () => [...table().rows].map(row => [...row.cells].map(cell => cell.textContent));
  assert.deepEqual(values(),[['Reading','Last 20 s','Total'],['Frames','10','300'],['FCS errors','0','2'],['Drops','—','1']]);
  assert.equal(table().caption.textContent,'Receive counts');
  assert.equal(table().querySelectorAll('th[scope="row"]').length,3);
  assert.equal(table().querySelectorAll('th[scope="col"]').length,3);
  assert.equal(get('measure-signal').textContent,'No report');
  assert.equal(get('measure-power').textContent,'No report');
  assert.match(get('wifi-link-help').textContent,/FCS errors.*Drops/);
  assert.doesNotMatch(table().textContent,/%|loss|dBm/);
  assert.equal(requests.length,1);
  local.receive = {drops:0,interval_reason:'reset'};
  Object.assign(local,{tx_retries:7,retry_delta:1,window_s:20});
  await timers.advance(1);
  assert.deepEqual(values(),[['Reading','Total'],['Drops','0']]);
  assert.doesNotMatch(get('wifi-link-help').textContent,/FCS errors/);
  assert.match(get('wifi-link-rows').textContent,/1 retry.*restarted/);
  for (const extra of [{frames:true},{frames:2**32},{fcs_errors:-1},{drops:2**53},
      {frames_delta:9},{window_s:19},{interval_reason:'gap'},{drops_delta:0}]) {
    local.receive = {frames:8,frames_delta:1,window_s:20,...extra};
    await timers.advance(1);
    assert.equal(table(),null);
    assert.match(get('wifi-link-rows').textContent,/1 retry/);
  }
  local.receive = {frames:8,frames_delta:1,window_s:20};
  local.airtime = {rx_us:30,rx_delta_us:10,window_s:20};
  await timers.advance(1);
  assert.ok(table() && root.querySelector('.link-airtime'));
  local.receive = {frames:34,drops:2**40,drops_delta:0,window_s:20};
  await timers.advance(1);
  assert.equal(table(),null);
  const wide = root.querySelector('.link-receive-wide');
  assert.equal(wide.getAttribute('aria-label'),'Receive counts');
  assert.match(wide.textContent,/Frames received Last 20 s No comparison.*Total 34/);
  assert.match(wide.textContent,/Packets dropped Last 20 s 0/);
  assert.ok(wide.textContent.replace(/\D/g,'').endsWith(String(2**40)));
  report.state='stale';
  report.links=[];
  await timers.advance(1);
  assert.equal(get('wifi-link-rows').textContent,'');
  assert.equal(get('wifi-link-help').textContent,'');
});

test('Wi-Fi link airtime separates totals, comparable windows and absent directions', async t => {
  const timers = controlTimers(t);
  const local = {id:'radio-1',state:'reported',airtime:{rx_us:2000001,tx_us:500,rx_delta_us:12500,tx_delta_us:0,window_s:20}};
  const report = {state:'checked',checked_at:empty.at,links:[local]};
  const {root} = mount(t, () => ({...empty,wifi_link:report}), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const text = () => get('wifi-link-rows').textContent;
  assert.match(text(),/Airtime over 20 s Received 12.5 ms · Sent 0 μs/);
  assert.match(get('wifi-link-help').textContent,/counter didn’t advance/);
  assert.match(text(),/Total airtime Received 2.000001 s · Sent 500 μs/);
  assert.doesNotMatch(text(),/retry|failure|%/);
  assert.equal(get('measure-signal').textContent,'No report');
  assert.match(get('wifi-link-help').textContent,/access point/);
  local.airtime = {tx_us:0,interval_reason:'baseline'};
  await timers.advance(1);
  assert.match(text(),/Total airtime Sent 0 μs.*next check/);
  assert.doesNotMatch(text(),/Received|Airtime over/);
  Object.assign(local,{tx_retries:7,retry_delta:1,window_s:20});
  for (const extra of [{tx_us:true},{tx_us:2**53},{tx_us:-1},{tx_delta_us:1,window_s:20},
      {tx_delta_us:0,window_s:40},{rx_delta_us:1,window_s:10},{interval_reason:'reset',window_s:20,tx_delta_us:0}]) {
    local.airtime = {tx_us:0,...extra};
    await timers.advance(1);
    assert.doesNotMatch(text(),/airtime/i);
    assert.match(text(),/Over 20 s 1 retry/);
  }
  local.airtime = {rx_us:55,rx_delta_us:10,window_s:19};
  await timers.advance(1);
  assert.doesNotMatch(text(),/airtime/i);
  local.airtime = {rx_us:55,interval_reason:'reset'};
  await timers.advance(1);
  assert.match(text(),/Total airtime Received 55 μs.*restarted/);
  assert.match(text(),/Over 20 s 1 retry/);
  report.state = 'stale';
  report.links = [];
  await timers.advance(1);
  assert.equal(text(),'');
  assert.ok(get('wifi-link-guide').hidden);
});

test('link comparisons need a valid time span and only explain fields that survived validation', async t => {
  const timers = controlTimers(t);
  const local = { id:'radio-1', state:'reported', tx_retries:7, tx_failed:1, retry_delta:2, window_s:0.25,
    chains:[{index:4,signal_dbm:-90}], ack_dbm:128 };
  const report = {state:'checked', checked_at:empty.at, links:[local]};
  const {root, requests} = mount(t, () => ({...empty, wifi_link:report}), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const guide = get('wifi-link-guide');
  const help = get('wifi-link-help');
  const counts = () => [...get('wifi-link-rows').querySelectorAll('.link-counts > div')].map(pair => pair.textContent);
  assert.deepEqual(counts(), ['Over 250 ms 2 retries','Driver totals 7 retries · 1 failure']);
  assert.ok(get('wifi-link-note').hidden);
  assert.doesNotMatch(help.textContent, /\bACK\b|chain|signal strength/i);
  guide.querySelector('summary').focus();
  guide.querySelector('summary').click();
  assert.ok(guide.open && !guide.hidden);
  assert.equal(requests.length, 1);
  for (const window_s of [null, 0, -1, 40, 40.1, true, '20', Infinity]) {
    local.window_s = window_s;
    await timers.advance(1);
    assert.deepEqual(counts(), ['Driver totals 7 retries · 1 failure']);
    assert.doesNotMatch(help.textContent, /between checks/);
  }
  Object.assign(local, {window_s:39.99, retry_delta:null, failed_delta:0, ack_dbm:-70});
  await timers.advance(1);
  assert.deepEqual(counts(), ['Under 40 s 0 failures','Driver totals 7 retries · 1 failure']);
  assert.match(help.textContent, /ACK.*between checks/);
  assert.ok(guide.open && !get('wifi-link-note').hidden);
  local.state = 'no_metrics';
  await timers.advance(1);
  assert.ok(guide.hidden && !guide.open && get('wifi-link-note').hidden);
  assert.equal(help.textContent, '');
  assert.equal(root.activeElement, get('wifi-link-table'));
});

test('sparse chain signals link to the right local driver row and disappear on expiry', async t => {
  const local = { id: 'radio-3', state: 'reported', chains: [
    { index: 3, signal_avg_dbm: -75 },
    { index: 0, signal_dbm: -64, signal_avg_dbm: -68 },
  ] };
  const report = { state: 'checked', checked_at: empty.at, links: [{ id: 'radio-1', state: 'no_metrics' }, local] };
  const { root } = mount(t, () => ({ ...empty, wifi_link: report }));
  const get = id => root.getElementById(id);
  const refresh = async () => { get('refresh').click(); await tick(); };
  await tick();
  assert.match(get('signal-status').textContent, /Local Wi-Fi signal/);
  assert.equal(get('measure-power').textContent, 'No report');
  assert.equal(get('measure-link').textContent, 'By chain');
  assert.equal(get('measure-link-stat').textContent, '');
  get('measure-link').querySelector('button').click();
  assert.equal(root.activeElement, get('wifi-link-table'));
  const selected = root.querySelector('[data-link-signal]');
  assert.equal(get('link-preview').querySelectorAll('dd').length,3);
  assert.equal(selected.cells[1].headers, 'link-signal');
  assert.equal(selected.cells[1].dataset.label, 'Received signal');
  assert.deepEqual([...selected.cells[1].querySelectorAll('dl > div')].map(el => el.textContent),
    ['Chain 0 latest -64 dBm', 'Chain 0 average -68 dBm', 'Chain 3 average -75 dBm']);
  const chain = local.chains[0];
  for (const invalid of [[chain, chain], [{ index: 4, signal_dbm: -1 }], [{ index: 1, signal_dbm: 128 }], Array(5).fill(chain)]) {
    local.chains = invalid;
    await refresh();
    assert.equal(get('measure-signal').textContent, 'No report');
    assert.doesNotMatch(get('wifi-link-rows').textContent, /Chain/);
  }
  local.chains = [chain];
  local.state = 'unavailable';
  await refresh();
  assert.doesNotMatch(get('wifi-link-rows').textContent, /Chain/);
  local.state = 'reported';
  await refresh();
  get('tab-overview').click();
  get('go-sources').click();
  assert.equal(root.activeElement, get('wifi-link-table'));
  report.state = 'stale';
  await refresh();
  assert.equal(get('wifi-link-rows').childElementCount, 0);
  assert.equal(get('measure-signal').textContent, 'No report');
});

test('shows passive driver link counts and hides stale readings without assigning a loss rate', async t => {
  let data = { state: 'checked', checked_at: empty.at, links: [
    { id: '<img src=x>', state: 'reported', frequency_khz: 5955125, signal_dbm: -64, signal_avg_dbm: -69,
      tx_retries: 21, tx_failed: 3, retry_delta: 7, failed_delta: 0, window_s: 20 },
    { id: 'radio-9', state: 'no_association' },
    { id: 'radio-10', state: 'reported', tx_failed: 3, interval_reason: 'reset' },
    { id: 'radio-11', state: 'reported', interval_reason: '<private>' },
  ] };
  const { root } = mount(t, () => ({ ...empty, wifi_link: data }), {}, false, 'sources');
  await tick();
  const section = root.querySelector('#wifi-link');
  const table = root.querySelector('#wifi-link-table');
  const status = root.querySelector('#wifi-link-status');
  assert.equal(section.hidden, false);
  assert.match(section.textContent, /These totals can reset.*counts don’t measure packet loss or signal power/is);
  assert.doesNotMatch(table.textContent, /MHz|Primary frequency/);
  assert.match(table.textContent, /-64 dBm.*-69 dBm/);
  assert.match(table.textContent, /Over 20 s.*7 retries.*0 failures/);
  assert.match(table.textContent, /didn’t report an active Wi-Fi connection/i);
  assert.match(table.textContent, /counter restarted or rolled over/);
  assert.doesNotMatch(table.textContent, /private/);
  assert.equal(table.querySelector('img'), null);
  assert.match(root.querySelector('#signal-detail').textContent, /not a spectrum measurement/);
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

test('a failed request on an open connection recovers on the next poll', async t => {
  const timers = controlTimers(t);
  let failed = true;
  const { root, requests } = mount(t, () => {
    if (failed) throw new Error('private failure details');
    return live;
  });
  await tick();
  const status = root.getElementById('signal-status');
  assert.equal(status.textContent, 'Readings unavailable');
  assert.match(root.getElementById('signal-detail').textContent, /try again automatically/);
  assert.doesNotMatch(root.textContent, /private failure details|reconnect/i);
  assert.equal(root.getElementById('refresh').hidden, false);
  failed = false;
  await timers.advance(1);
  assert.equal(requests.length, 2);
  assert.match(status.textContent, /Sustained/);
});

test('bus errors hide stale readings and can be retried', async t => {
  let canRead = false;
  const { root } = mount(t, () => { if (!canRead) throw Error('connection'); return live; }, {}, false, 'spectrum');
  await tick();
  assert.equal(root.querySelector('#signal-status').textContent, 'Readings unavailable');
  assert.equal(root.querySelector('#rf-body').hidden, true);
  canRead = true;
  root.querySelector('#refresh').click();
  await tick();
  assert.equal(root.querySelector('#rf-body').hidden, false);
});
