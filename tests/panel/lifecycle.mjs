import assert from 'node:assert/strict';
import { test } from 'node:test';
import { adminViewer, empty, exportFile, exportRise, live } from './fixtures.mjs';
import { controlTimers, dom, mount, stalledPanel, tick } from './harness.mjs';

test('a late poll cannot extend the displayed alarm past eight seconds', async t => {
  const clock = t.mock.timers;
  clock.enable({ apis: ['Date', 'setInterval', 'setTimeout'], now: 100000 });
  const calls = [];
  const { root, setViewer } = mount(t, () => new Promise(resolve => calls.push(resolve)), {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  clock.tick(250);
  calls[0](live);
  await tick();
  get('bin').focus();
  clock.tick(3750); // First poll after mount. Its response is still on the way.
  assert.equal(calls.length, 2);
  setViewer(adminViewer, true, { locale: { language: 'de' } });
  clock.tick(4249); // Second poll sees a 7.75-second-old reading.
  assert.match(get('signal-status').textContent, /Sustained/);
  assert.equal(root.activeElement, get('bin'));
  clock.tick(1);
  assert.equal(get('readings').hidden, true);
  assert.equal(get('as-of').textContent, '');
  assert.equal(get('strip').dataset.tone, 'quiet');
  assert.match(get('signal-status').textContent, /Updating/);
  assert.equal(root.activeElement, get('tab-spectrum'));
  assert.equal(get('refresh').getAttribute('aria-disabled'), 'true');
  assert.equal(calls.length, 2);
  calls[1](empty);
  await tick();
  assert.equal(get('readings').hidden, false);
  assert.doesNotMatch(get('signal-status').textContent, /Sustained|Updating/);
  assert.equal(calls.length, 2);
  clock.tick(3750);
  assert.equal(calls.length, 3, 'The next scheduled poll is still at 12 seconds');
});

test('only the current reading can expire across refresh, hiding, disconnect and reattachment', async t => {
  const { root, node, calls, setHidden, setViewer, readingExpiries, poll, deadlines } = stalledPanel(t);
  const get = id => root.getElementById(id);
  const current = async () => {
    calls.at(-1).resolve(live);
    await tick();
    assert.equal(readingExpiries.size, 1);
    assert.equal(deadlines.size, 0);
    assert.equal(get('strip').hasAttribute('data-waiting'), false);
    return [...readingExpiries][0];
  };
  let expire = await current();
  for (const [stop, start] of [
    [undefined, poll],
    [() => setHidden(true), () => setHidden(false)],
    [() => setViewer(adminViewer, false), () => setViewer(adminViewer)],
    [() => node.remove(), () => document.body.append(node)],
  ]) {
    const old = expire;
    stop?.();
    assert.equal(readingExpiries.size, stop === undefined ? 1 : 0);
    start();
    expire = await current();
    old();
    assert.match(get('signal-status').textContent, /Sustained/);
    assert.equal(get('readings').hidden, false);
    assert.deepEqual([...readingExpiries], [expire]);
  }
  poll();
  calls.at(-1).reject(Error('offline'));
  await tick();
  assert.equal(readingExpiries.size, 0);
  expire();
  assert.equal(get('signal-status').textContent, 'Readings unavailable');
});

test('reading expiry keeps a prepared event file and the next update in flight', async t => {
  const { root, calls, poll, readingExpiries, deadlines } = stalledPanel(t, 'events');
  const get = id => root.getElementById(id);
  const snapshot = { ...live, recent_rises: [exportRise] };
  const revoked = [];
  dom.window.URL.createObjectURL = () => 'blob:ready';
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  calls[0].resolve(snapshot);
  await tick();
  root.querySelector('.prepare-evidence').click();
  calls[1].resolve(exportFile);
  await tick();
  poll();
  const [expire] = readingExpiries;
  expire();
  assert.equal(readingExpiries.size, 0);
  assert.equal(deadlines.size, 1);
  assert.equal(get('evidence-save').href, 'blob:ready');
  assert.equal(get('evidence-save').closest('[hidden]'), null);
  assert.equal(get('review-refresh').getAttribute('aria-disabled'), 'true');
  get('review-refresh').click();
  assert.equal(calls.length, 3);
  calls[2].resolve(snapshot);
  await tick();
  assert.equal(get('review-refresh').hasAttribute('aria-disabled'), false);
  assert.equal(get('evidence-save').href, 'blob:ready');
  assert.deepEqual(revoked, []);
});

test('Refresh keeps focus during manual and automatic updates without queuing clicks', async t => {
  const { root, refresh, calls, poll, expire } = stalledPanel(t);
  calls[0].resolve(empty);
  await tick();
  refresh.focus();
  assert.equal(root.activeElement, refresh);
  for (const [i, start] of [poll, () => refresh.click()].entries()) {
    start();
    assert.equal(refresh.disabled, false);
    assert.equal(refresh.getAttribute('aria-disabled'), 'true');
    refresh.click();
    refresh.click();
    await tick();
    assert.equal(root.activeElement, refresh);
    assert.equal(calls.length, i + 2);
    calls.at(-1).resolve(empty);
    await tick();
    assert.equal(calls.length, i + 2);
    assert.equal(refresh.hasAttribute('aria-disabled'), false);
    assert.equal(root.activeElement, refresh);
  }
  poll();
  expire();
  assert.equal(refresh.hasAttribute('aria-disabled'), false);
  assert.equal(root.activeElement, refresh);
  refresh.click();
  assert.equal(calls.length, 5);
});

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
  const { root, calls, refresh, deadlines } = stalledPanel(t, 'events');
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

test('hide retires the snapshot deadline and preserves the last visible receiver choice', async t => {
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
  choose('garage');
  setHidden(true);
  assert.equal(deadlines.size, 0);
  choose('sdr');
  assert.equal(select.value, 'garage');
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

test('a slow return explains occupied slots only until a fresh request can start', async t => {
  const { root, calls, setHidden, poll } = stalledPanel(t);
  const get = id => root.getElementById(id);
  calls[0].resolve(live);
  await tick();
  poll();
  for (let i = 0; i < 2; i++) {
    setHidden(true);
    setHidden(false);
  }
  assert.equal(calls.length, 3);
  assert.match(get('signal-status').textContent, /Waiting for the Home Assistant connection/);
  assert.equal(get('signal-detail').textContent, 'Earlier requests are still open.');
  calls[1].resolve(live);
  await tick();
  assert.equal(calls.length, 4);
  assert.equal(get('signal-status').textContent, 'Updating readings…');
  assert.equal(get('signal-detail').textContent, 'Waiting for Home Assistant.');
  calls[3].resolve(empty);
  calls[2].resolve(live);
  await tick();
  assert.equal(get('strip').hasAttribute('data-waiting'), false);
  assert.doesNotMatch(get('signal-status').textContent, /Updating|Sustained/);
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
  const { root, calls, setHidden, setViewer, deadlines } = stalledPanel(t, 'events');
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
