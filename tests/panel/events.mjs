import assert from 'node:assert/strict';
import { test } from 'node:test';
import { adminViewer, empty, exportFile, exportId, exportRise, live } from './fixtures.mjs';
import { checkReservedEscape, controlTimers, dom, mount, stalledPanel, tick, trackChartFocus } from './harness.mjs';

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
  assert.ok(get('rises-table').hidden && get('events-sources').hidden && get('events-spectrum').hidden && get('events-settings').hidden);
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

async function filteredHistory(t, count = 1) {
  const panel = stalledPanel(t, 'events');
  const get = id => panel.root.getElementById(id);
  const picker = get('event-receiver');
  const other = { ...exportRise, evidence_id: 'b'.repeat(32), source: 'Receiver-1' };
  const rows = Array.from({ length: count - 1 }, (_, i) =>
    ({ ...exportRise, evidence_id: String(i).padStart(32, '0'), measured_at: empty.at - i - 1 }));
  const snapshot = { ...empty, recent_rises: [other, exportRise, ...rows] };
  const reply = async (data = snapshot) => {
    panel.calls.at(-1).resolve(data);
    await tick();
  };
  await reply();
  picker.value = exportRise.source;
  picker.dispatchEvent(new dom.window.Event('change'));
  assert.equal(get('rises-rows').childElementCount, count);
  return { ...panel, get, picker, reply, other };
}

for (const interruption of ['disconnect', 'timeout', 'failed poll']) {
  test(interruption + ' clears the file and rows but keeps the confirmed receiver for this viewer', async t => {
    const { get, picker, other, poll, expire, calls, setViewer, reply } = await filteredHistory(t);
    const revoked = [];
    dom.window.URL.createObjectURL = () => 'blob:ready';
    dom.window.URL.revokeObjectURL = url => revoked.push(url);
    get('rises-rows').querySelector('button').click();
    await reply(exportFile);
    assert.equal(get('evidence-save').href, 'blob:ready');
    picker.value = other.source;
    if (interruption === 'disconnect') setViewer(adminViewer, false);
    else {
      poll();
      if (interruption === 'timeout') expire();
      else calls.at(-1).reject(new Error('interrupted'));
    }
    await tick();
    assert.deepEqual(revoked, ['blob:ready']);
    assert.ok(!get('evidence-save').hasAttribute('href'));
    assert.equal(get('rises-rows').childElementCount, 0);
    assert.equal(picker.options.length, 0);
    assert.equal(picker.nextElementSibling.textContent, '');
    if (interruption === 'disconnect') setViewer(adminViewer);
    else poll();
    await reply();
    assert.equal(picker.value, exportRise.source);
    assert.equal(get('event-count').textContent, '1 of 2 events');
    assert.equal(get('rises-rows').querySelector('button').dataset.evidenceId, exportId);
    assert.ok(!get('evidence-save').hasAttribute('href'));
  });
}

for (const reason of ['viewer', 'connection', 'unauthorized', 'not_loaded', 'empty history']) {
  test('clear a paused receiver filter on replacement or loss of access: ' + reason, async t => {
    const { get, picker, poll, calls, setViewer, reply } = await filteredHistory(t);
    poll();
    calls.at(-1).reject(new Error('interrupted'));
    await tick();
    if (reason === 'viewer') setViewer({ ...adminViewer, id: 'another-admin' });
    else if (reason === 'connection') setViewer(adminViewer, true, { connection: {} });
    else {
      poll();
      if (reason === 'empty history') await reply({ ...empty, recent_rises: [] });
      else calls.at(-1).reject({ code: reason });
      await tick();
      poll();
    }
    await reply();
    assert.equal(picker.value, '');
    assert.equal(get('event-count').textContent, '2 events');
  });
}

test('waiting on a middle page pauses both pagers and the receiver filter until an identical reply', async t => {
  const { get, root, picker, poll, readingExpiries, requests, reply } = await filteredHistory(t, 9);
  const buttons = [...root.querySelectorAll('.event-pages button')];
  assert.equal(buttons.length, 4);
  buttons[1].click();
  const first = () => get('rises-rows').querySelector('tr:not([hidden])');
  const row = first();
  picker.focus();
  poll();
  const [expire] = readingExpiries;
  expire();
  assert.equal(root.activeElement, get('events-wait'));
  assert.ok(picker.disabled);
  for (const button of [...buttons, get('events-all')]) {
    assert.equal(button.getAttribute('aria-disabled'), 'true');
    button.click();
    assert.equal(first(), row);
  }
  assert.equal(requests.length, 2);
  await reply();
  assert.equal(root.activeElement, picker);
  assert.ok(!picker.disabled && get('events-wait').hidden);
  assert.ok(!get('events-all').hasAttribute('aria-disabled'));
  assert.ok(buttons.every(button => button.getAttribute('aria-disabled') === 'false'));
  assert.equal(first(), row);
  buttons[3].click();
  assert.notEqual(first(), row);
});

test('a pending native choice is discarded during a pause and focus follows a cleared history', async t => {
  const { get, root, picker, poll, readingExpiries, other, reply } = await filteredHistory(t);
  picker.focus();
  picker.value = other.source;
  poll();
  const [expire] = readingExpiries;
  expire();
  assert.equal(picker.value, exportRise.source);
  assert.equal(root.activeElement, get('events-wait'));
  await reply({ ...empty, recent_rises: [] });
  assert.equal(root.activeElement, get('rises-empty'));
  assert.ok(get('event-filter').hidden && get('events-wait').hidden);
});

test('a paused filter without matches explains the wait without reclaiming focus', async t => {
  const { get, root, picker, poll, readingExpiries, other, reply } = await filteredHistory(t);
  const missing = { ...empty, recent_rises: [other] };
  poll();
  await reply(missing);
  picker.focus();
  poll();
  const [expire] = readingExpiries;
  expire();
  assert.ok(!get('events-wait').hidden && get('rises-empty').hidden);
  assert.equal(root.activeElement, get('events-wait'));
  get('events-all').focus();
  await reply(missing);
  assert.equal(root.activeElement, get('events-all'));
  assert.ok(get('events-wait').hidden && !get('rises-empty').hidden);
  assert.equal(get('rises-empty').textContent, 'No saved events from this receiver.');
  get('events-all').click();
  assert.equal(picker.value, '');
  assert.equal(get('rises-rows').childElementCount, 1);
});

async function filteredReview(t) {
  const { advance } = controlTimers(t);
  const other = { ...exportRise, evidence_id: 'b'.repeat(32), source: 'Receiver-1' };
  const events = [other, exportRise];
  const revoked = [];
  dom.window.URL.createObjectURL = () => 'blob:chosen';
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  const panel = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...empty, recent_rises: [...events] } : exportFile, {}, false, 'events');
  await tick();
  const get = id => panel.root.getElementById(id);
  const picker = get('event-receiver');
  const choose = source => {
    picker.value = source;
    picker.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
  };
  choose(exportRise.source);
  get('rises-rows').querySelector('button').click();
  await tick();
  const checkReview = () => {
    assert.deepEqual(revoked, []);
    assert.equal(get('evidence-save').href, 'blob:chosen');
    assert.equal(picker.value, exportRise.source);
    assert.equal(picker.nextElementSibling.textContent, exportRise.source);
    assert.equal(get('rises-rows').children.length, 1);
    assert.equal(get('rises-rows').querySelector('[aria-current]').dataset.evidenceId, exportId);
  };
  checkReview();
  return { ...panel, get, checkReview, revoked, events, other, picker, choose, refresh: () => advance(1) };
}

test('latest power event opens the exact row without replacing a filtered review or downloading', async t => {
  const { get, root, requests, picker, other, checkReview, revoked } = await filteredReview(t);
  get('tab-overview').click();
  checkReview();
  const card = get('latest-event');
  assert.equal(card.closest('[hidden]'), null);
  assert.equal(card.querySelector('bdi').textContent, other.source);
  assert.equal(card.querySelector('h2').textContent, 'Latest power event');
  assert.match(card.textContent, /\+24 dB/);
  assert.match(card.textContent, /2,?440 MHz/);
  assert.equal(card.querySelector('time').textContent, get('rises-rows').rows[0].cells[0].textContent);
  assert.doesNotMatch(card.textContent, /live|current|interference|attack/i);
  const latest = card.querySelector('button');
  assert.equal(get(latest.getAttribute('aria-describedby')), card.firstElementChild);
  assert.equal(get(card.getAttribute('aria-labelledby')), card.querySelector('h2'));
  assert.equal(latest.textContent, 'Show all events');
  latest.click();
  assert.ok(get('page-overview').hidden && !get('page-events').hidden);
  assert.equal(picker.value, '');
  assert.equal(root.activeElement.dataset.evidenceId, other.evidence_id);
  assert.equal(root.activeElement.closest('[hidden]'), null);
  assert.equal(get('evidence-save').href, 'blob:chosen');
  assert.deepEqual(revoked, []);
  assert.equal(requests.length, 2);
});

test('latest power event brings a matching filter back to page one', async t => {
  const records = Array.from({length: 6}, (_, i) =>
    ({ ...exportRise, evidence_id: String(i).repeat(32), measured_at: empty.at - i }));
  const { root, requests } = mount(t, () => ({ ...empty, recent_rises: [...records,
    {...exportRise, source: 'other', measured_at: empty.at - 10}] }), {}, false, 'events');
  const get = id => root.getElementById(id);
  await tick();
  const picker = get('event-receiver');
  picker.value = exportRise.source;
  picker.dispatchEvent(new dom.window.Event('change'));
  get('event-pages').lastElementChild.click();
  assert.ok(get('rises-rows').rows[0].hidden);
  get('tab-overview').click();
  const open = get('latest-event').querySelector('button');
  assert.equal(open.textContent, 'View in Events');
  open.click();
  assert.equal(picker.value, exportRise.source);
  assert.equal(root.activeElement.dataset.evidenceId, records[0].evidence_id);
  assert.equal(root.activeElement.closest('[hidden]'), null);
  assert.equal(requests.length, 1);
});

test('latest power event keeps focus through a context update and retires a press on replacement', async t => {
  const { advance } = controlTimers(t);
  const first = { ...exportRise, source: 'rx-01' };
  const newer = { ...first, evidence_id: 'c'.repeat(32), source: 'rx-02', rise_db: 15 };
  const records = [first];
  const { root, setViewer, requests } = mount(t, () => ({ ...empty, recent_rises: structuredClone(records) }));
  await tick();
  const get = id => root.getElementById(id);
  const card = get('latest-event');
  const original = card.querySelector('button');
  const detail = card.firstElementChild;
  original.focus();
  first.radio_context = [{id:'room',medium:'FSK'}];
  await advance(1);
  assert.equal(root.activeElement, original);
  assert.equal(card.firstElementChild, detail);
  records.unshift(newer);
  await advance(1);
  assert.ok(!original.isConnected);
  assert.equal(root.activeElement, get('overview-title'));
  assert.match(card.textContent, /rx-02/);
  original.click();
  assert.ok(get('page-events').hidden);
  const next = card.querySelector('button');
  next.focus();
  newer.frequency_hz += 1000;
  await advance(1);
  assert.ok(!next.isConnected);
  next.click();
  assert.ok(get('page-events').hidden);
  card.querySelector('button').focus();
  records.unshift({...newer});
  await advance(1);
  assert.ok(card.hidden && !card.textContent.trim());
  assert.ok(!card.hasAttribute('aria-labelledby'));
  assert.equal(root.activeElement, get('overview-title'));
  records.splice(0, 2);
  await advance(1);
  assert.ok(!card.hidden);
  setViewer({id:'another-viewer',is_admin:false});
  assert.ok(card.hidden && !card.textContent.trim());
  assert.equal(requests.length, 6);
});

test('latest power event does not substitute an older event or act on an overdue snapshot', async t => {
  const { advance } = controlTimers(t);
  let time = 0;
  t.mock.method(performance, 'now', () => time);
  const latest = { ...exportRise, evidence_id: undefined, source: 'legacy' };
  const { root, requests } = mount(t, () => ({ ...empty, recent_rises: [latest, exportRise] }));
  await tick();
  const get = id => root.getElementById(id);
  const card = get('latest-event');
  assert.ok(card.hidden && !card.textContent.trim());
  latest.evidence_id = 'e'.repeat(32);
  await advance(1);
  const button = card.querySelector('button');
  button.focus();
  time = 8001;
  button.click();
  assert.ok(get('readings').hidden && get('page-events').hidden);
  assert.equal(requests.length, 2);
  await advance(1);
  assert.equal(root.activeElement, get('tab-overview'));
  assert.equal(requests.length, 3);
});

test('a refresh never discards a prepared event file for an unconfirmed receiver', async t => {
  const { picker, events, other, checkReview, refresh, get, choose, revoked, requests } = await filteredReview(t);
  picker.value = other.source;
  await refresh();
  checkReview();
  picker.value = other.source;
  events.unshift({ ...other, evidence_id: 'c'.repeat(32), measured_at: empty.at + 1 });
  await refresh();
  checkReview();
  assert.equal(get('event-count').textContent, '1 of 3 events');
  choose(other.source);
  assert.deepEqual(revoked, ['blob:chosen']);
  assert.equal(get('evidence-save').hasAttribute('href'), false);
  assert.equal(get('event-count').textContent, '2 of 3 events');
  assert.equal(requests.filter(request => request.type.endsWith('/export_rise')).length, 1);
});

test('hidden and disabled receiver choices cannot replace the event list or its file', async t => {
  const { get, picker, other, choose, refresh, checkReview, setViewer, revoked } = await filteredReview(t);
  get('tab-overview').click();
  choose(other.source);
  await refresh();
  get('tab-events').click();
  checkReview();
  picker.disabled = true;
  choose(other.source);
  picker.disabled = false;
  checkReview();
  choose('removed');
  checkReview();
  setViewer({ id:'other-admin', is_admin:true });
  await tick();
  assert.equal(picker.value, '');
  assert.equal(get('event-count').textContent, '2 events');
  assert.deepEqual(revoked, ['blob:chosen']);
  assert.ok(!get('evidence-save').hasAttribute('href'));
});

test('the waiting message offers a file only while it can be saved', async t => {
  const { get, root, calls, reply, poll, readingExpiries, requests } = await filteredHistory(t);
  const revoked = [];
  dom.window.URL.createObjectURL = () => 'blob:ready';
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  const notice = get('events-wait');
  const origin = get('rises-rows').querySelector('button');
  origin.click();
  const review = calls.at(-1);
  poll();
  const [expire] = readingExpiries;
  expire();
  assert.ok(!notice.hidden);
  assert.doesNotMatch(notice.textContent, /save/i);
  review.resolve(exportFile);
  await tick();
  assert.equal(get('evidence-save').href, 'blob:ready');
  assert.match(notice.textContent, /still save/i);
  get('review-close').click();
  assert.equal(root.activeElement, origin);
  assert.deepEqual(revoked, ['blob:ready']);
  assert.doesNotMatch(notice.textContent, /save/i);
  assert.equal(origin.getAttribute('aria-disabled'), 'true');
  assert.equal(requests.length, 3);
  await reply();
  assert.ok(notice.hidden && !origin.hasAttribute('aria-disabled'));
});

for (const action of ['Show all', 'change receiver']) {
  test('late Events action preserves the last confirmed filter after sleep: ' + action, async t => {
    let now = 0;
    t.mock.method(performance, 'now', () => now);
    const { get, root, picker, other, choose, refresh, checkReview, requests } = await filteredReview(t);
    const button = get('events-all');
    const reset = action === 'Show all';
    const control = reset ? button : picker;
    control.focus();
    now += 8001;
    if (reset) button.click();
    else choose(other.source);
    assert.equal(get('events-wait').hidden, false);
    assert.equal(root.activeElement, reset ? button : get('events-wait'));
    assert.ok(picker.disabled);
    assert.equal(get('review-refresh').getAttribute('aria-disabled'), 'true');
    assert.equal(get('evidence-save').closest('[hidden]'), null);
    assert.equal(requests.length, 2);
    checkReview();
    await refresh();
    assert.ok(get('events-wait').hidden);
    assert.equal(root.activeElement, control);
    assert.ok(!picker.disabled && !get('review-refresh').hasAttribute('aria-disabled'));
    checkReview();
    button.click();
    assert.equal(picker.value, '');
    assert.equal(get('rises-rows').children.length, 2);
    assert.equal(get('evidence-save').href, 'blob:chosen');
  });
}

test('event pages keep the focused event through arrivals, filter every page and reset on access changes', async t => {
  const { advance } = controlTimers(t);
  const event = i => ({ ...exportRise, evidence_id: i.toString(16).padStart(32, '0'),
    measured_at: empty.at - i * 10, source: i % 2 ? 'Kitchen' : 'Hall' });
  let events = Array.from({ length: 24 }, (_, i) => event(i));
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, recent_rises: [...events] }), {}, false, 'events');
  await tick();
  const get = id => root.getElementById(id);
  const visible = () => [...get('rises-rows').querySelectorAll('tr:not([hidden]) button')];
  const ids = () => visible().map(button => parseInt(button.dataset.evidenceId, 16));
  const pages = get('event-pages'), footer = get('event-pages-end');
  const [newer, range, older] = pages.children;
  assert.equal(range.textContent, 'Events 1–4 of 24');
  assert.equal(newer.getAttribute('aria-disabled'), 'true');
  const seen = [];
  for (let i = 0; i < 6; i++) {
    seen.push(...ids());
    footer.lastElementChild.click();
  }
  assert.deepEqual(seen, Array.from({ length: 24 }, (_, i) => i));
  assert.equal(older.getAttribute('aria-disabled'), 'true');
  assert.equal(root.activeElement, older);
  assert.equal(footer.querySelector('output').textContent, 'Events 21–24 of 24');
  newer.click();
  assert.deepEqual(ids(), [16, 17, 18, 19]);
  assert.equal(requests.length, 1);
  visible()[3].focus();
  events = [event(24), ...events.slice(0, -1)];
  await advance(1);
  assert.deepEqual(ids(), [19, 20, 21, 22]);
  assert.equal(root.activeElement, visible()[0]);
  const picker = get('event-receiver');
  picker.focus();
  picker.value = 'Kitchen';
  picker.dispatchEvent(new dom.window.Event('change'));
  assert.deepEqual(ids(), [1, 3, 5, 7]);
  assert.equal(range.textContent, 'Events 1–4 of 11');
  older.click();
  older.click();
  assert.deepEqual(ids(), [17, 19, 21]);
  assert.equal(requests.length, 2);
  older.focus();
  events = events.slice(0, 7);
  await advance(1);
  assert.equal(root.activeElement, get('rises-table'));
  assert.ok(pages.hidden && footer.hidden && !range.textContent);
  assert.deepEqual(ids(), [1, 3, 5]);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(get('rises-rows').children.length, 0);
  assert.ok(!footer.textContent.trim() && !pages.textContent.trim());
});

test('paging through events keeps a prepared file and returns to its moved row on close', async t => {
  const { advance } = controlTimers(t);
  const event = i => ({ ...exportRise, evidence_id: i.toString(16).padStart(32, '0'), measured_at: empty.at - i });
  let events = [event(1), event(2), event(3), exportRise, event(4), event(5)];
  const { root, requests } = mount(t, req => req.type.endsWith('/snapshot')
    ? { ...empty, recent_rises: events } : exportFile, {}, false, 'events');
  const revoked = [];
  dom.window.URL.createObjectURL = () => 'blob:event';
  dom.window.URL.revokeObjectURL = url => revoked.push(url);
  await tick();
  const get = id => root.getElementById(id);
  const pages = get('event-pages');
  root.querySelector('[data-evidence-id="' + exportId + '"]').click();
  await tick();
  assert.equal(get('evidence-save').href, 'blob:event');
  events = [event(6), ...events];
  await advance(1);
  pages.firstElementChild.click();
  assert.equal(pages.querySelector('output').textContent, 'Events 1–4 of 7');
  assert.ok(root.querySelector('[aria-current][data-evidence-id]').closest('[hidden]'));
  assert.equal(requests.length, 3);
  assert.deepEqual(revoked, []);
  get('review-close').click();
  assert.equal(root.activeElement.dataset.evidenceId, exportId);
  assert.ok(!root.activeElement.closest('[hidden]'));
  assert.equal(pages.querySelector('output').textContent, 'Events 5–7 of 7');
  assert.deepEqual(revoked, ['blob:event']);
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
    : new Promise(resolve => { finish = resolve; }), {}, false, 'events');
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

for (const enabled of [false, true]) {
  test('empty Events retires a pressed shortcut when reports turn ' + (enabled ? 'off' : 'on'), async t => {
    const timers = controlTimers(t);
    const snapshot = { ...empty, recent_rises: [], feed_enabled: enabled };
    const { root, requests } = mount(t, () => ({ ...snapshot }), {}, false, 'events');
    await tick();
    const action = () => root.querySelector('.event-actions button:not([hidden])');
    const before = action();
    before.focus();
    snapshot.feed_enabled = !enabled;
    await timers.advance(1);
    before.click();
    await tick();
    assert.equal(root.getElementById('tab-events').getAttribute('aria-selected'), 'true');
    assert.ok(requests.every(row => row.view === 'summary'));
    assert.equal(root.activeElement?.id, 'rises-empty');
    assert.notEqual(action(), before);
    assert.equal(action().textContent, enabled ? 'View sources' : 'Open spectrum');
    action().focus();
    snapshot.alarm = true;
    await timers.advance(1);
    assert.equal(root.activeElement, action());
    action().click();
    await tick();
    assert.equal(root.activeElement?.id, enabled ? 'tab-sources' : 'tab-spectrum');
    assert.equal(requests.filter(row => row.view === 'power').length, enabled ? 0 : 1);
  });
}

test('empty Events ignores shortcuts after switching workspaces', async t => {
  const { root, requests } = mount(t, () => ({ ...empty, recent_rises: [], feed_enabled: true }), {}, false, 'events');
  await tick();
  const button = root.querySelector('.event-actions button:not([hidden])');
  root.getElementById('tab-overview').click();
  button.click();
  await tick();
  assert.equal(requests.length, 1);
  assert.equal(root.getElementById('page-overview').hidden, false);
});

for (const label of ['Receiver settings', 'View sources', 'Open spectrum']) {
  test('empty Events pauses overdue ' + label + ' and restores it on an identical reply', async t => {
    const timers = controlTimers(t);
    let now = 0;
    t.mock.method(performance, 'now', () => now);
    const snapshot = { ...empty, recent_rises: [], feed_enabled: label === 'Open spectrum' };
    const { root, requests } = mount(t, () => snapshot, {}, false, 'events');
    await tick();
    const action = [...root.querySelectorAll('.event-actions > *')].find(el => el.textContent === label);
    const notice = root.getElementById('rises-empty');
    const original = notice.textContent;
    action.focus();
    now = 8001;
    const click = new dom.window.MouseEvent('click', { bubbles: true, cancelable: true });
    const allowed = action.dispatchEvent(click);
    assert.ok(!allowed);
    assert.equal(requests.length, 1);
    assert.equal(root.activeElement, notice);
    assert.match(notice.textContent, /Waiting for the latest events/);
    assert.equal(root.querySelector('.event-actions > :not([hidden])'), null);
    await timers.advance(1);
    assert.equal(requests.length, 2);
    assert.equal(notice.textContent, original);
    assert.equal(root.activeElement, notice);
    assert.equal(action.closest('[hidden]'), null);
  });
}

test('empty Events explains coverage changes and only opens receiver details on request', async t => {
  const timers = controlTimers(t);
  let snapshot = { ...empty, recent_rises: [] };
  const { root, requests } = mount(t, () => snapshot, {}, false, 'events');
  const get = id => root.getElementById(id);
  await tick();
  assert.equal(get('signal-status').textContent, 'No recent power readings');
  const shortcut = get('events-sources');
  const spectrum = get('events-spectrum');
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
    if (changes.feed_enabled) {
      assert.equal(root.activeElement, notice);
      assert.ok(shortcut.hidden && !spectrum.hidden);
      spectrum.focus();
    }
    if (changes.alarm === true) assert.equal(get('signal-status').textContent, 'Sustained power rise');
    if (changes.alarm === false) assert.equal(get('signal-status').textContent, 'No sustained rise in power');
    assert.equal(root.activeElement, spectrum);
  }
  snapshot = { ...snapshot, recent_rises: [exportRise] };
  await timers.advance(1);
  assert.equal(root.activeElement, get('rises-table'));
  assert.equal(get('rises-guide').hidden, false);
  assert.ok(shortcut.hidden && spectrum.hidden);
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
  assert.equal(spectrum.textContent, 'Open spectrum');
  assert.ok(!spectrum.hidden && shortcut.hidden);
  assert.ok(requests.every(row => row.view === 'summary'));
  spectrum.click();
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
  const coordinates = { measured_at: empty.at,
    window_s: 2.5, center_hz: 2440000000, bandwidth_hz: 1 };
  const report = { ...coordinates, reason: 'matched', context_index: 0 };
  const file = { ...exportFile, rise, radio_context: [{ ...coordinates, id: 'rx-1', medium: 'FSK', metrics: { busy_pct: 12.25, loss_pct: 1.5e-8 } }],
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
  assert.equal(get('evidence-prepared').textContent, 'File prepared 2027-01-01, 00:00:00.875 GMT+5:45');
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
    assert.equal(get('evidence-prepared').textContent, 'File prepared ' + opened.textContent);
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
  assert.match(get('evidence-event').textContent, /01:30:00 GMT-4/);
  assert.match(get('evidence-prepared').textContent, /01:30:01.125 GMT-5/);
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
  assert.match(get('evidence-prepared').textContent, /12:15:01.125 PM GMT\+5:45/);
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
  checkReservedEscape(slider, () => assert.equal(root.activeElement, slider));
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
  const rise = { ...exportRise, unit: 'dBFS', power_db: -43, baseline_db: -67, step_hz: 10000 };
  const file = { ...exportFile, rise, context_review: { at_detection: [], at_export: [] } };
  const { dom, root } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...live, recent_rises: [rise] } : file, {}, false, 'events');
  dom.window.URL.createObjectURL = () => 'blob:event';
  dom.window.URL.revokeObjectURL = () => {};
  await tick();
  const saved = exportFile.spectrum;
  for (const patch of [null, { unit: 'dBm' }, { step_hz: 0 }, { step_hz: 5000 }, { start_hz: saved.start_hz + 1 },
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
  assert.ok(status.textContent.includes(rise.source));
  assert.match(status.textContent, /File prepared/);
  const identity = get('evidence-file').textContent;
  assert.equal(save.href, 'blob:review-1');
  expire();
  assert.equal(refresh.hasAttribute('aria-disabled'), false);
  assert.match(status.textContent, /earlier file.*try again/);
  assert.equal(get('evidence-file').textContent, identity);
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
  assert.notEqual(get('evidence-file').textContent, identity);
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
  assert.equal(get('evidence-file').textContent, '');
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

test('event list and review show the same exact channel edges, duration and arrival evidence', async t => {
  const narrow = { id: 'rx', medium: 'FSK', measured_at: empty.at + 1,
    window_s: 1.04, center_hz: 2440000000, bandwidth_hz: 1, metrics: { busy_pct: 0 } };
  const wide = { ...narrow, id: 'bridge', bandwidth_hz: 2000000 };
  const reports = [narrow, wide];
  const rise = { ...exportRise, radio_context: reports };
  const file = { ...exportFile, radio_context: reports, context_review: {
    at_detection: ['matched'], at_export: [
      { ...narrow, reason: 'matched', context_index: 0, received_later: true },
      { ...wide, reason: 'matched', context_index: 1, received_later: false },
      { ...wide, reason: 'unknown_band', center_hz: 1e12 + 1, window_s: -2 },
    ],
  } };
  const { root, setViewer, requests } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...empty, recent_rises: [rise] } : file, {}, false, 'events');
  dom.window.URL.createObjectURL = () => 'blob:bands';
  dom.window.URL.revokeObjectURL = () => {};
  const locale = number_format => setViewer(adminViewer, true, { locale: { number_format } });
  locale('comma_decimal');
  await tick();
  root.querySelector('#rises-rows details').open = true;
  root.querySelector('.prepare-evidence').click();
  await tick();
  const history = () => root.querySelector('#rises-rows details');
  const review = root.getElementById('context-review');
  for (const target of [history(), review]) {
    assert.match(target.textContent, /2,439,999,999\.5 – 2,440,000,000\.5 Hz/);
    assert.match(target.textContent, /2,439 – 2,441 MHz/);
    assert.match(target.textContent, /1\.04 s/);
  }
  assert.match(review.textContent, /shortest matching window/);
  assert.doesNotMatch(review.textContent, /Each source shows its latest report/);
  const [late, prior, unknown] = review.querySelectorAll('li');
  assert.match(late.textContent, /Received after detection/);
  assert.match(prior.textContent, /Received before detection/);
  assert.match(unknown.textContent, /Arrival order unknown.*Unknown duration.*Band unknown/);
  assert.doesNotMatch(unknown.textContent, /bridge|Busy|Received before/);
  locale('decimal_comma');
  assert.ok(history().open);
  for (const target of [history(), review]) {
    assert.match(target.textContent, /2\.439\.999\.999,5 – 2\.440\.000\.000,5 Hz/);
    assert.match(target.textContent, /2\.439 – 2\.441 MHz/);
    assert.match(target.textContent, /1,04 s/);
  }
  assert.equal(requests.length, 2);
});

test('partial event reports keep a valid center and raw signals without inventing a width or rate', async t => {
  const partial = { id: 'rx', medium: 'FSK', measured_at: empty.at, center_hz: 433920000,
    metrics: { busy_pct: 100, rssi_dbm: -70 } };
  const tiny = { ...partial, window_s: .99999999999, bandwidth_hz: 2 };
  const row = { ...exportRise, radio_context: [partial, tiny] };
  const { root } = mount(t, () => ({ ...empty, recent_rises: [row] }), {}, false, 'events');
  await tick();
  const [first, second] = root.querySelectorAll('#rises-rows li');
  assert.match(first.textContent, /Unknown duration.*Center 433[.,]92 MHz · Width unknown.*RSSI -70 dBm/);
  assert.doesNotMatch(first.textContent, /Busy/);
  assert.match(second.textContent, /0[.,]99999999999 s window.*Busy 100%/);
});

test('a report can arrive before detection while its end time is ahead of both checks', async t => {
  const rise = { ...exportRise, received_at: empty.at };
  const file = { ...exportFile, rise, exported_at: empty.at + 1,
    context_review: { at_detection: ['future_end'], at_export: [
      { reason: 'future_end', measured_at: empty.at + 2, window_s: 5, received_later: false },
    ] } };
  const { root, setViewer, requests } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...empty, recent_rises: [rise] } : file, {}, false, 'events');
  dom.window.URL.createObjectURL = () => 'blob:early';
  dom.window.URL.revokeObjectURL = () => {};
  await tick();
  root.querySelector('.prepare-evidence').click();
  await tick();
  const reports = root.querySelector('.review-reports');
  const item = reports.querySelector('li');
  const utc = reports.querySelector('details');
  utc.open = true;
  const exact = utc.textContent;
  for (const time_zone of ['UTC', 'Asia/Kathmandu']) {
    setViewer(adminViewer, true, { locale: { time_zone: 'server' }, config: { time_zone } });
    assert.equal(reports.querySelector('h4 + p').textContent, 'Reported end time was after detection');
    assert.equal(item.querySelector('strong').textContent, 'Reported end time is after this check');
    assert.match(reports.textContent, /Home Assistant records when reports arrive/);
    assert.match(item.textContent, /Received before detection.*5 s ending/);
    assert.equal(item.querySelector('time').dateTime, new Date((empty.at + 2) * 1000).toISOString());
    assert.ok(utc.open && utc.isConnected);
    assert.equal(utc.textContent, exact);
  }
  assert.equal(requests.length, 2);
});

test('prepared review separates late telemetry, refuses unknown labels and clears with its export', async t => {
  const report = { measured_at: empty.at + 1, window_s: 2, center_hz: 2440000000, bandwidth_hz: 1 };
  const match = { ...report, id: 'rx', medium: 'FSK', metrics: { busy_pct: 0 } };
  const file = { ...exportFile, exported_at: empty.at + 2, radio_context: [match],
    rise: { ...exportRise, received_at: empty.at, power_db: -41, unit: 'dBFS', missing_windows: 0 },
    context_review: { at_detection: ['unknown_band'], at_export: [
      { ...report, reason: 'matched', received_later: true, context_index: 0 },
      { ...report, reason: 'unknown_band', received_later: false, bandwidth_hz: null },
      { reason: 'expired', received_later: false },
      { reason: 'private-label' },
    ] } };
  const { root, setViewer, requests } = mount(t, request => request.type.endsWith('/snapshot')
    ? { ...empty, recent_rises: [exportRise] } : file, {}, false, 'events');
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
  assert.doesNotMatch(review.textContent, /Home Assistant records when reports arrive/);
  assert.match(review.textContent, /Received after detection.*GMT.*999[.,]5.*Busy 0%.*Timestamps in UTC/);
  assert.match(review.textContent, /Center .* MHz · Width unknown.*Report expired/);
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
  root.getElementById('tab-events').click();
  const prepare = root.querySelector('#rises-rows button');
  assert.match(prepare.getAttribute('aria-label'), /Review event for receiver-1/);
  prepare.focus();
  assert.equal(root.activeElement, prepare);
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
  assert.equal(root.getElementById('signal-status').textContent, 'No recent power readings');
  root.getElementById('tab-overview').click();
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
  root.getElementById('tab-events').click();
  const prepare = root.querySelector('#rises-rows button');
  prepare.click();
  finish({ ...exportFile, evidence_id: 'b'.repeat(32) });
  await tick();
  assert.match(root.querySelector('#evidence-status').textContent, /Could not prepare JSON/);
  assert.equal(root.querySelector('#evidence-save').hidden, true);
  prepare.focus();
  assert.equal(root.activeElement, prepare);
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
  root.getElementById('tab-events').click();
  const prepare = root.querySelector('#rises-rows button');
  const save = root.querySelector('#evidence-save');
  prepare.focus();
  assert.equal(root.activeElement, prepare);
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
    : new Promise(resolve => finishes.push(resolve)), {}, false, 'events');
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
  assert.match(status.textContent, /^receiver-2 · /);
  assert.doesNotMatch(status.textContent, /File prepared/);
  assert.match(root.querySelector('#evidence-save').download, new RegExp(nextId));
});

test('expired evidence requests share the panel transport limit with refresh', async t => {
  const { root, calls, refresh, expire, deadlines } = stalledPanel(t, 'events');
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
