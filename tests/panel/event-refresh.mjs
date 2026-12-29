import assert from 'node:assert/strict';
import { test } from 'node:test';
import { empty, exportFile, exportRise } from './fixtures.mjs';
import { controlTimers, dom, mount, tick } from './harness.mjs';

const event = index => ({ ...exportRise, evidence_id: index.toString(16).padStart(32, '0'),
  measured_at: empty.at - index * 10 });
const related = { id: 'bridge', medium: 'FSK', measured_at: empty.at, window_s: 2, metrics: { snr_db: 14 } };

async function history(t, recent_rises) {
  const timers = controlTimers(t);
  const snapshot = { ...empty, recent_rises };
  const panel = mount(t, request => request.type.endsWith('/snapshot')
    ? structuredClone(snapshot) : exportFile, {}, false, 'events');
  await tick();
  const get = id => panel.root.getElementById(id);
  return { ...panel, get, body: get('rises-rows'), poll: () => timers.advance(1) };
}

test('one arrival in a full history keeps 23 rows connected across a page boundary', async t => {
  const rows = Array.from({ length: 24 }, (_, i) => event(i + 1));
  const { root, body, get, poll, requests } = await history(t, rows);
  const before = [...body.children];
  const button = before[3].querySelector('button');
  button.focus();
  const changes = [];
  const observer = new dom.window.MutationObserver(records => changes.push(...records));
  observer.observe(button, { attributes: true, childList: true, subtree: true, characterData: true });
  t.after(() => observer.disconnect());
  rows.unshift(event(0));
  rows.pop();
  await poll();
  assert.equal(body.childElementCount, 24);
  assert.equal(before.filter(row => row.isConnected).length, 23);
  assert.ok(before.slice(0, -1).every((row, i) => body.children[i + 1] === row));
  assert.equal(root.activeElement, button);
  assert.equal(changes.length, 0);
  assert.equal(button.closest('[hidden]'), null);
  assert.equal(get('event-pages').querySelector('output').textContent, 'Events 5–8 of 24');
  assert.equal(requests.length, 2);
});

test('an expanded event follows its own reports through arrivals, corrections and a new viewer', async t => {
  const rows = [{ ...exportRise, radio_context: [related] }, event(2)];
  const { root, body, poll, setViewer } = await history(t, rows);
  const summary = body.querySelector('summary');
  summary.focus();
  summary.click();
  rows.unshift(event(0));
  await poll();
  assert.equal(root.activeElement, summary);
  assert.ok(summary.parentElement.open);
  const other = body.firstElementChild;
  rows[1].radio_context[0] = { ...related, metrics: { snr_db: 19 } };
  await poll();
  assert.equal(other, body.firstElementChild);
  assert.equal(summary.isConnected, false);
  const updated = body.querySelector('details');
  assert.equal(root.activeElement, updated.querySelector('summary'));
  assert.ok(updated.open);
  assert.match(updated.textContent, /19 dB/);
  setViewer({ id: 'other', is_admin: true });
  await tick();
  assert.ok(!updated.isConnected && !other.isConnected);
  assert.equal(body.querySelector('details').open, false);
});

test('a partial report never establishes overlap and malformed lists leave the event available', async t => {
  const first = { ...related, center_hz: exportRise.frequency_hz, bandwidth_hz: 1 };
  const row = { ...exportRise, radio_context: [first, { ...related, id: 'other' }] };
  const { root, body, poll, get } = await history(t, [row]);
  const summary = body.querySelector('summary');
  summary.focus();
  summary.click();
  const reports = () => [...body.querySelectorAll('li')];
  assert.equal(reports().length, 2);
  assert.doesNotMatch(reports()[0].textContent, /unconfirmed/);
  assert.match(reports()[1].textContent, /other.*14 dB.*Overlap unconfirmed/);
  assert.doesNotMatch(body.textContent, /Related reports overlap/);
  row.radio_context = [{ ...first, center_hz: first.center_hz + 1 }];
  await poll();
  assert.match(body.textContent, /Overlap unconfirmed/);
  assert.equal(body.querySelector('details').open, true);
  for (const invalid of [[null], {}, 'broken', Array(9).fill(first)]) {
    row.radio_context = invalid;
    await poll();
    assert.match(body.textContent, /Radio reports unavailable/);
    assert.doesNotMatch(body.textContent, /14 dB|No matching reports saved/);
    assert.ok(body.querySelector('.prepare-evidence'));
    assert.equal(root.activeElement, get('rises-table'));
  }
  row.radio_context = [first];
  await poll();
  assert.match(body.textContent, /14 dB.*Related reports overlap/);
  assert.equal(body.querySelector('details').open, false);
});

test('events without evidence IDs keep duplicate rows distinct through arrivals', async t => {
  const legacy = { ...exportRise, evidence_id: undefined, radio_context: [related] };
  const rows = [legacy, legacy];
  const { root, get, body, poll } = await history(t, rows);
  assert.equal(body.querySelectorAll('button').length, 0);
  const summary = body.lastElementChild.querySelector('summary');
  summary.focus();
  summary.click();
  rows.unshift(event(0));
  await poll();
  assert.equal(body.childElementCount, 3);
  assert.equal(body.querySelectorAll('button').length, 1);
  assert.equal(body.querySelectorAll('details').length, 2);
  assert.equal(body.querySelectorAll('details[open]').length, 0);
  assert.equal(root.activeElement, get('rises-table'));
  for (const row of body.children) assert.equal(row.cells.length, 7);
});

test('a corrected event cannot redirect a focused review button to another source', async t => {
  const rows = [exportRise];
  const { root, get, body, poll } = await history(t, rows);
  const button = body.querySelector('button');
  button.focus();
  rows[0] = { ...exportRise, source: 'other' };
  await poll();
  assert.equal(button.isConnected, false);
  assert.equal(root.activeElement, get('rises-table'));
  assert.match(body.querySelector('button').getAttribute('aria-label'), /other/);
});

test('only the current event page can start a review or move focus to its file', async t => {
  const rows = [event(1), event(2), event(3), event(4), exportRise];
  const { root, body, get, requests } = await history(t, rows);
  dom.window.URL.createObjectURL = () => 'blob:event';
  dom.window.URL.revokeObjectURL = () => {};
  const hidden = body.lastElementChild.querySelector('button');
  hidden.click();
  await tick();
  assert.equal(requests.length, 1);
  const pages = get('event-pages');
  pages.lastElementChild.click();
  hidden.click();
  await tick();
  assert.equal(requests.length, 2);
  assert.equal(root.activeElement, get('evidence-save'));
  pages.firstElementChild.click();
  hidden.click();
  assert.equal(root.activeElement, pages.firstElementChild);
  assert.equal(get('evidence-save').href, 'blob:event');
  get('review-close').click();
  assert.equal(root.activeElement, hidden);
});

test('delayed polling cannot start a review from an overdue snapshot', async t => {
  let now = 0;
  t.mock.method(performance, 'now', () => now);
  const { root, body, get, requests, poll } = await history(t, [exportRise]);
  const button = body.querySelector('button');
  button.focus();
  now = 8001;
  button.click();
  assert.equal(requests.length, 1);
  assert.ok(get('readings').hidden);
  assert.equal(root.activeElement, button);
  assert.equal(button.getAttribute('aria-disabled'), 'true');
  assert.equal(get('events-wait').closest('[hidden]'), null);
  await poll();
  assert.ok(get('events-wait').hidden);
  assert.equal(root.activeElement, button);
  assert.equal(button.hasAttribute('aria-disabled'), false);
  assert.equal(requests.length, 2);
});

test('a retired workspace or viewer cannot open an event even when its ID returns', async t => {
  const { root, body, get, setViewer, requests } = await history(t, [exportRise]);
  const original = body.querySelector('button');
  get('tab-overview').click();
  original.click();
  assert.equal(requests.length, 1);
  setViewer({ id: 'other', is_admin: true });
  await tick();
  assert.equal(original.isConnected, false);
  get('tab-events').click();
  dom.window.URL.createObjectURL = () => 'blob:second';
  dom.window.URL.revokeObjectURL = () => {};
  body.querySelector('button').click();
  await tick();
  assert.equal(root.activeElement, get('evidence-save'));
  get('review-close').focus();
  original.click();
  assert.equal(root.activeElement, get('review-close'));
  assert.equal(requests.length, 3);
});

test('an overdue list keeps an authorized file readable without refreshing it', async t => {
  let now = 0;
  t.mock.method(performance, 'now', () => now);
  const { root, body, get, requests, poll } = await history(t, [exportRise, event(2)]);
  dom.window.URL.createObjectURL = () => 'blob:saved';
  dom.window.URL.revokeObjectURL = () => {};
  const [ready, other] = body.querySelectorAll('button');
  ready.click();
  await tick();
  now = 8001;
  const refresh = get('review-refresh');
  refresh.focus();
  refresh.click();
  other.click();
  assert.equal(requests.length, 2);
  assert.equal(refresh.getAttribute('aria-disabled'), 'true');
  assert.equal(other.getAttribute('aria-disabled'), 'true');
  assert.equal(ready.hasAttribute('aria-disabled'), false);
  ready.click();
  assert.equal(root.activeElement, get('evidence-save'));
  assert.equal(root.activeElement.href, 'blob:saved');
  await poll();
  assert.equal(refresh.hasAttribute('aria-disabled'), false);
  assert.equal(other.hasAttribute('aria-disabled'), false);
  assert.equal(requests.length, 3);
  assert.equal(root.activeElement.href, 'blob:saved');
});
