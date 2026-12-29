import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { JSDOM } from 'jsdom';
import { adminViewer, empty, exportFile, exportRise, frame, live, pathView } from './fixtures.mjs';
import { controlTimers, dom, mount, stalledPanel, tick } from './harness.mjs';

test('a refused snapshot hides the workspace until a valid reading or a different viewer', async t => {
  const { node, root, calls, poll, setViewer, polls } = stalledPanel(t, 'events');
  const get = id => root.getElementById(id);
  const authorized = { ...empty, recent_rises: [exportRise] };
  calls[0].resolve(authorized);
  await tick();
  get('rises-rows').querySelector('button').focus();
  poll();
  calls.at(-1).reject({ code: 'unauthorized' });
  await tick();
  const blocked = () => {
    assert.equal(root.activeElement, get('signal-status'));
    assert.equal(root.activeElement.textContent, 'Administrator access required');
    assert.ok(node.hasAttribute('data-restricted'));
    assert.equal(get('rises-rows').childElementCount, 0);
    for (const id of ['workspace-body', 'settings-link', 'refresh', 'workspaces']) assert.ok(get(id).hidden);
  };
  blocked();
  for (const reply of [new Error('offline'), { code: 'not_loaded' }, { ...empty, view: 'survey' }]) {
    poll();
    if (reply.view) calls.at(-1).resolve(reply);
    else calls.at(-1).reject(reply);
    await tick();
    blocked();
  }
  poll();
  calls.at(-1).resolve(authorized);
  await tick();
  assert.equal(node.hasAttribute('data-restricted'), false);
  assert.equal(root.activeElement, get('tab-events'));
  assert.equal(get('rises-rows').childElementCount, 1);
  poll();
  calls.at(-1).reject({ code: 'unauthorized' });
  await tick();
  blocked();
  setViewer({ ...adminViewer, is_admin: false });
  assert.equal(polls.size, 0);
  blocked();
  setViewer({ ...adminViewer, id: 'another-admin' });
  calls.at(-1).resolve(empty);
  await tick();
  assert.equal(get('workspace-body').hidden, false);
  assert.equal(get('rises-rows').childElementCount, 0);
});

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

test('switching summary tabs after sleep hides expired readings before the next timer runs', async t => {
  let wall = 100000;
  t.mock.method(Date, 'now', () => wall);
  t.mock.method(performance, 'now', () => 10);
  const { root, calls, requests, poll } = stalledPanel(t);
  const get = id => root.getElementById(id);
  calls[0].resolve(live);
  await tick();
  assert.match(get('signal-status').textContent, /Sustained/);
  assert.ok(get('as-of').textContent);
  poll();
  wall += 60000;
  get('tab-sources').focus();
  get('tab-sources').click();
  assert.equal(get('readings').hidden, true);
  assert.equal(get('as-of').textContent, '');
  assert.match(get('signal-status').textContent, /Updating/);
  assert.equal(root.activeElement, get('tab-sources'));
  get('tab-events').click();
  assert.deepEqual(requests.map(r => r.view), ['summary', 'summary', 'summary']);
  calls[2].resolve(empty);
  await tick();
  calls[1].resolve(live);
  await tick();
  assert.equal(get('page-events').closest('[hidden]'), null);
  assert.equal(get('signal-status').textContent, 'No recent power readings');
  assert.equal(calls.length, 3);
});

test('reselecting a stale tab uses the current poll without queuing a duplicate', async t => {
  let steady = 0;
  t.mock.method(performance, 'now', () => steady);
  const { root, calls, poll } = stalledPanel(t, 'sources');
  calls[0].resolve(live);
  await tick();
  steady = 4000;
  poll();
  steady = 8000;
  root.getElementById('tab-sources').click();
  assert.equal(root.getElementById('readings').hidden, true);
  calls[1].resolve(empty);
  await tick();
  assert.equal(root.getElementById('readings').hidden, false);
  assert.equal(calls.length, 2);
});

test('All views after sleep requests only the chosen detail and rejects replies across access changes', async t => {
  let wall = 100000;
  t.mock.method(Date, 'now', () => wall);
  const { root, calls, requests, setViewer, polls } = stalledPanel(t);
  const get = id => root.getElementById(id);
  calls[0].resolve(live);
  await tick();
  const { toggle, list } = pagedViews(root);
  toggle.click();
  wall += 60000;
  list.querySelector('[value="spectrum"]').click();
  assert.deepEqual(requests.map(r => r.view), ['summary', 'power']);
  assert.equal(root.activeElement, get('tab-spectrum'));
  assert.equal(get('as-of').textContent, '');
  assert.equal(get('readings').hidden, true);

  setViewer(adminViewer, false);
  assert.equal(root.activeElement, get('signal-status'));
  assert.equal(polls.size, 0);
  setViewer({ ...adminViewer, is_admin: false });
  calls[1].resolve(live);
  await tick();
  assert.equal(get('signal-status').textContent, 'Administrator access required');
  assert.equal(get('workspace-body').hidden, true);
  assert.equal(get('as-of').textContent, '');
  assert.equal(get('trace').childElementCount, 0);

  setViewer(adminViewer);
  assert.equal(root.activeElement, get('tab-spectrum'));
  assert.deepEqual(requests.map(r => r.view), ['summary', 'power', 'power']);
  calls[2].resolve(empty);
  await tick();
  assert.equal(get('page-spectrum').closest('[hidden]'), null);
  assert.doesNotMatch(get('signal-status').textContent, /Sustained/);
  assert.equal(polls.size, 1);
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
  const { root, calls } = stalledPanel(t, 'events');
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

test('Core may quote the rejected view, but a different error must never request more data', async t => {
  const reason = "extra keys not allowed @ data['view']";
  for (const [page, view] of [['overview', 'summary'], ['spectrum', 'power'], ['surveys', 'survey']]) {
    for (const prefix of ["not a valid option at 'view'", reason]) {
      const { requests } = mount(t, request => {
        if (request.view) throw { code: 'invalid_format', message: prefix + ". Got '" + view + "'" };
        return live;
      }, {}, false, page);
      await tick();
      assert.deepEqual(requests.map(r => r.view), [view, undefined]);
    }
  }
  for (const message of [reason + ". Got 'power'", reason + ". Got 'summary'\nother error",
    "not a valid option at 'view'. Got 'survey'", "not a valid option at 'view'",
    "extra keys not allowed @ data['source']. Got 'summary'"]) {
    const { requests } = mount(t, () => { throw { code: 'invalid_format', message }; });
    await tick();
    assert.deepEqual(requests.map(r => r.view), ['summary']);
  }
});

test('a server restart renegotiates scoped snapshots on a reused Home Assistant connection', async t => {
  const unsupported = { code: 'invalid_format', message: "extra keys not allowed @ data['view']" };
  for (const connection of [{ socket: {} }, {}]) {
    let upgraded = false;
    const { root, requests, setViewer } = mount(t, request => {
      if (!upgraded && request.view) throw unsupported;
      return live;
    }, connection);
    await tick();
    root.getElementById('tab-spectrum').click();
    await tick();
    assert.deepEqual(requests.map(r => r.view), ['summary', undefined, undefined]);
    setViewer(adminViewer, false);
    if (connection.socket) connection.socket = {};
    upgraded = true;
    setViewer(adminViewer);
    await tick();
    assert.equal(requests.length, 4);
    assert.equal(requests.at(-1).view, 'power');
    assert.equal(root.getElementById('rf-body').hidden, false);
  }
});

test('returning to the panel after an unseen restart forgets only the old socket fallback', async t => {
  const connection = { socket: {} };
  const first = mount(t, request => {
    if (request.view) throw { code: 'invalid_format', message: "extra keys not allowed @ data['view']" };
    return live;
  }, connection);
  await tick();
  first.node.remove();
  const second = mount(t, () => live, connection);
  await tick();
  assert.deepEqual(second.requests.map(r => r.view), [undefined]);
  second.node.remove();
  connection.socket = {};
  const third = mount(t, () => live, connection);
  await tick();
  assert.deepEqual(third.requests.map(r => r.view), ['summary']);
});

test('a late response from a replaced socket cannot change readings or the new reply format', async t => {
  for (const reply of [live, { code: 'invalid_format', message: "extra keys not allowed @ data['view']" }]) {
    const connection = { socket: {} };
    const calls = [];
    const { requests, root } = mount(t, () => new Promise((resolve, reject) => {
      calls.push({ resolve, reject });
    }), connection);
    connection.socket = {};
    if (reply.code) calls[0].reject(reply);
    else calls[0].resolve(reply);
    await tick();
    assert.deepEqual(requests.map(r => r.view), ['summary', 'summary']);
    assert.doesNotMatch(root.getElementById('signal-status').textContent, /Sustained/);
    calls[1].resolve(empty);
    await tick();
    assert.equal(root.getElementById('signal-status').textContent, 'No recent radio readings');
  }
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
  // Two 100px tabs fit. Include the 4px gap and both 4px rail insets in
  // the mocked layout, just as the browser does when the arrows appear.
  const width = 100, gap = 4, inset = 4;
  const tabSpan = count => count * width + (count - 1) * gap;
  const viewport = tabSpan(2) + 2 * inset;
  const track = tabSpan(tabs.childElementCount);
  Object.defineProperty(root.getElementById('view-nav'), 'clientWidth', { value: viewport + 3 * 44 });
  Object.defineProperty(tabs, 'offsetWidth', { value: track });
  Object.defineProperties(rail, { clientWidth: { value: viewport }, scrollWidth: { value: track + 2 * inset } });
  rail.getBoundingClientRect = () => ({ left: 0, right: rail.clientWidth });
  Array.from(tabs.children).forEach((tab, i) => {
    tab.getBoundingClientRect = () => {
      const left = inset + i * (width + gap) - rail.scrollLeft;
      return { width, left, right: left + width };
    };
  });
  tabs.firstElementChild.click();
  assert.equal(rail.scrollLeft, 0);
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
  assert.equal(rail.scrollLeft, 312);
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
  assert.equal(rail.scrollLeft, 208);
  assert.equal(back.getAttribute('aria-disabled'), 'false');
  back.click();
  assert.equal(rail.scrollLeft, 0);
  assert.equal(back.getAttribute('aria-disabled'), 'true');
  await tick();
  assert.equal(requests.length, count);
  assert.equal(tabs.firstElementChild.getAttribute('aria-selected'), 'true');
  tabs.lastElementChild.click();
  assert.equal(rail.scrollLeft, 312);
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
  assert.equal(rail.scrollLeft, 312);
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

async function adapterSetup(t) {
  const timers = controlTimers(t);
  // Use the same synthetic snapshot as the hosted keyboard exercise.
  const preview = await JSDOM.fromFile(fileURLToPath(import.meta.resolve('../sidebar_preview.html')), {
    runScripts: 'dangerously',
  });
  t.after(() => preview.window.close());
  const scenario = {};
  const fixture = preview.window.loadFixture('no-interfaces', true, scenario);
  const snapshot = () => fixture.hass.callWS({ type: 'spectrum_observatory/snapshot', view: 'summary' });
  const initial = await snapshot();
  scenario.wifiReturned = true;
  const recovered = await snapshot();
  let data = initial;
  const panel = mount(t, () => data);
  await tick();
  async function update(next) {
    data = next;
    await timers.advance(1);
  }
  return { ...panel, initial, recovered, update };
}

test('Wi-Fi returning keeps the focused setup link visible unless the reader scrolled away', async t => {
  const { root, initial, recovered, update } = await adapterSetup(t);
  const link = root.querySelector('#overview-ble-setup a:not([hidden])');
  const help = root.getElementById('activity-sheet');
  const scrolled = [];
  link.scrollIntoView = ({ block }) => scrolled.push(block);
  Object.defineProperty(document.documentElement, 'clientHeight', { configurable: true, value: 568 });
  t.after(() => { delete document.documentElement.clientHeight; });
  let away = false;
  link.getBoundingClientRect = () => new dom.window.DOMRect(0, away ? -90 : help.hidden ? 320 : 740, 200, 44);
  link.focus();
  await update(recovered);
  assert.equal(root.getElementById('trend-body').closest('[hidden]'), null);
  assert.equal(root.activeElement, link);
  assert.deepEqual(scrolled, ['center']);
  away = true;
  await update(initial);
  await update(recovered);
  assert.equal(root.activeElement, link);
  assert.deepEqual(scrolled, ['center']);
});

const wifiReading = (name, revision) => ({ ...empty, wifi_sources: [{
  ...live.wifi_sources[0], id: 'Home Assistant', backend: 'nl80211',
  interfaces: [{ ...live.wifi_sources[0].interfaces[0], name, interface_revision: revision }],
}] });
const linkReading = revision => ({ ...empty, wifi_link: { state: 'checked', links: [
  { id: 'radio-1', state: 'reported', signal_dbm: -57, link_revision: revision },
] } });

for (const [change, initial, next, destination] of [
  ['different report', empty, { ...empty, ble: live.ble }, 'ble-title'],
  ['different adapter', wifiReading('wifi0', 1), wifiReading('wifi1', 1), 'wifi-title'],
  ['replaced interface', wifiReading('wifi0', 1), wifiReading('wifi0', 2), 'wifi-title'],
  ['reconnected link', linkReading(1), linkReading(2), 'wifi-link-table'],
]) {
  test('Overview shortcut retires a pressed destination after a ' + change, async t => {
    const timers = controlTimers(t);
    let data = initial;
    const { root, requests } = mount(t, () => data);
    const get = id => root.getElementById(id);
    await tick();
    const original = get('go-sources');
    original.focus();
    data = next;
    await timers.advance(1);
    original.click();
    assert.ok(get('page-sources').hidden);
    assert.equal(root.activeElement, root.querySelector('#page-overview h1'));
    const current = get('go-sources');
    assert.notEqual(current, original);
    current.focus();
    data = { ...data, at: data.at + 1 };
    await timers.advance(1);
    assert.equal(root.activeElement, current);
    current.click();
    assert.equal(root.activeElement, get(destination));
    assert.equal(requests.length, 3);
  });
}

test('Overview shortcut returns to the current action after a different adapter takes over', async t => {
  const timers = controlTimers(t);
  let data = wifiReading('wifi0', 1);
  const { root, requests } = mount(t, () => data);
  const get = id => root.getElementById(id);
  await tick();
  const previous = get('go-sources');
  previous.click();
  const title = get('wifi-title');
  assert.equal(root.activeElement, title);
  data = wifiReading('wifi2', 1);
  await timers.advance(1);
  assert.equal(root.activeElement, title);
  assert.equal(previous.isConnected, false);
  title.nextElementSibling.click();
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(requests.length, 2);
});

test('Overview shortcut cannot open a hidden or overdue report', async t => {
  let now = 0;
  t.mock.method(performance, 'now', () => now);
  const { root, requests } = mount(t, () => ({ ...empty, ble: live.ble }));
  const get = id => root.getElementById(id);
  await tick();
  const link = get('go-sources');
  get('tab-events').click();
  link.click();
  assert.ok(!get('page-events').hidden);
  get('tab-overview').click();
  link.focus();
  now = 8001;
  link.click();
  assert.ok(get('readings').hidden && get('page-sources').hidden);
  assert.equal(root.activeElement, get('tab-overview'));
  assert.equal(requests.length, 1);
});

async function secondaryRadios(t) {
  const timers = controlTimers(t);
  const data = wifiReading('wifi0', 1);
  const source = data.wifi_sources[0];
  const [first] = source.interfaces;
  first.radio_times_ms = { elapsed: 500, rx: 120 };
  source.interfaces.push({ ...first, name: 'wifi1' });
  source.count *= 2;
  const panel = mount(t, () => data);
  await tick();
  return { ...panel, get: id => panel.root.getElementById(id),
    radios: source.interfaces, refresh: () => timers.advance(1) };
}

test('secondary Wi-Fi timing follows the named adapter when radios exchange roles', async t => {
  const { get, root, requests, radios, refresh } = await secondaryRadios(t);
  const button = get('wifi-radio-link');
  assert.equal(button.dataset.observer, 'Home Assistant:wifi1');
  button.focus();
  radios[1].radio_times_ms = { elapsed: 500, rx: 180 };
  await refresh();
  assert.equal(root.activeElement, button);
  radios.reverse();
  await refresh();
  button.click();
  assert.ok(get('page-sources').hidden);
  assert.equal(root.activeElement, get('go-sources'));
  const current = get('wifi-radio-link');
  assert.match(current.textContent, /View radio timing for Home Assistant \/ wifi0/);
  assert.equal(get('go-sources').dataset.observer, 'Home Assistant:wifi1');
  current.click();
  assert.equal(get('wifi-select').value, 'Home Assistant:wifi0');
  assert.equal(root.activeElement, get('wifi-title'));
  radios.reverse();
  await refresh();
  get('wifi-title').nextElementSibling.click();
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(requests.length, 4);
});

test('secondary Wi-Fi timing rejects a hidden shortcut and a removed then returning radio', async t => {
  const { get, radios, refresh } = await secondaryRadios(t);
  const button = get('wifi-radio-link');
  get('tab-events').click();
  button.click();
  assert.ok(!get('page-events').hidden);
  get('tab-overview').click();
  const retired = radios.pop();
  await refresh();
  assert.ok(get('wifi-radio-link').hidden);
  radios.push(retired);
  await refresh();
  button.click();
  assert.ok(get('page-sources').hidden);
  get('wifi-radio-link').click();
  assert.equal(get('wifi-select').value, 'Home Assistant:wifi1');
});

test('secondary Wi-Fi timing rejects a replacement behind the same alias', async t => {
  const { get, radios, refresh } = await secondaryRadios(t);
  const button = get('wifi-radio-link');
  radios[1].interface_revision++;
  await refresh();
  button.click();
  assert.ok(get('page-sources').hidden);
  const current = get('wifi-radio-link');
  current.click();
  assert.equal(get('wifi-select').value, 'Home Assistant:wifi1');
  get('wifi-title').nextElementSibling.click();
  assert.equal(current.getRootNode().activeElement, current);
});

test('Overview opens the chosen source first without rearranging an active reader', async t => {
  const { root, initial, update } = await adapterSetup(t);
  const get = id => root.getElementById(id);
  const page = get('page-sources'), pair = page.querySelector('.paired');
  const first = () => get('source-nav').nextElementSibling;
  const status = get('coverage-title').closest('section');
  const bluetooth = get('ble-title').closest('.ble-section');
  const original = [...page.children];
  assert.equal(first(), pair);
  get('go-sources').click();
  assert.equal(first(), status);
  const input = get('path-filter');
  input.focus();
  await update(initial);
  assert.equal(root.activeElement, input);
  assert.equal(first(), status);
  get('coverage-title').nextElementSibling.click();
  assert.deepEqual([...page.children], original);
  const data = { ...initial, ble: { ...live.ble, count: 1 } };
  await update(data);
  get('ble-count-link').click();
  assert.equal(root.activeElement, get('ble-title'));
  assert.equal(pair.firstElementChild, bluetooth);
  await update(initial);
  assert.equal(root.activeElement, get('ble-title'));
  assert.equal(pair.firstElementChild, bluetooth);
  get('tab-overview').click();
  get('tab-sources').click();
  assert.deepEqual([...page.children], original);
  assert.equal(pair.lastElementChild, bluetooth);
  assert.ok(pair.firstElementChild.contains(get('wifi-title')));
});

test('Wi-Fi adapter advice appears once and follows the current filter', async t => {
  const { root, initial, update } = await adapterSetup(t);
  const get = id => root.getElementById(id);
  get('go-sources').click();
  const advice = () => [...get('coverage-rows').querySelectorAll('tr:not([hidden]) .path-guide:not([hidden])')]
    .filter(guide => guide.textContent.includes('Wi-Fi adapter')).map(guide => guide.closest('tr').dataset.pathKind);
  const field = get('path-filter');
  function search(text) {
    field.value = text;
    field.dispatchEvent(new dom.window.Event('input'));
  }
  assert.deepEqual(advice(), ['wifi_interface']);
  search('link counters');
  assert.deepEqual(advice(), ['wifi_link']);
  await update(initial);
  assert.deepEqual(advice(), ['wifi_link']);
  search('Bluetooth');
  assert.deepEqual(advice(), []);
  search('');
  assert.deepEqual(advice(), ['wifi_interface']);
  const relay = { ...initial.receiver_paths.rows.find(row => row.kind === 'wifi_cache'),
    scope: 'relay', source: 'garage' };
  await update({ ...initial, receiver_paths: pathView(...initial.receiver_paths.rows, relay) });
  assert.deepEqual(advice(), ['wifi_interface', 'wifi_cache']);
  search('garage');
  assert.deepEqual(advice(), ['wifi_cache']);
  const note = get('coverage-rows').querySelector('tr:not([hidden]) .path-guide');
  assert.match(note.textContent, /relay can access its Wi-Fi adapter/);
  assert.doesNotMatch(note.textContent, /Home Assistant/);
});

test('no visible interfaces gives setup help and a round trip to receiver reports', async t => {
  const { root, requests, initial, update } = await adapterSetup(t);
  const get = id => root.getElementById(id);
  const action = get('go-sources');
  const rows = () => [...root.querySelectorAll('.roster > div:not([hidden]) dt')].map(dt => dt.textContent);
  assert.deepEqual(rows().slice(0, 2), ['Wi-Fi', 'Bluetooth']);
  assert.ok(get('trend-empty').closest('[hidden]'), 'an empty chart precedes the setup steps');
  assert.ok(get('measurement-sheet').hidden);
  assert.match(get('wifi-summary').textContent, /Wi-Fi.*adapter/);
  assert.match(get('ble-summary').textContent, /proxy/);
  const bluetooth = get('overview-ble-setup').querySelector('a:not([hidden])');
  assert.equal(bluetooth.getAttribute('href'), '/config/bluetooth/adapter-info');
  assert.equal(get('source-settings').getAttribute('href'), get('settings-link').getAttribute('href'));
  assert.equal(get('source-settings').closest('[hidden]'), null);
  assert.equal(action.textContent, get('coverage-title').textContent);
  action.click();
  assert.equal(root.activeElement, get('coverage-title'));
  const back = root.activeElement.nextElementSibling;
  assert.equal(back.getAttribute('aria-label'), 'Back to Overview');
  back.click();
  assert.equal(root.activeElement, action);
  assert.equal(requests.length, 1);
  bluetooth.focus();
  await update({ ...initial, ble: { ...live.ble, count: 0 } });
  assert.equal(rows()[0], 'Signal sensors');
  assert.equal(root.activeElement, get('go-sources'));
  assert.equal(action.isConnected, false);
  assert.match(get('overview-ble').textContent, /0 addresses/);
  assert.equal(get('measurement-sheet').hidden, false);

  await update({ ...initial, ble: { state: 'not_setup', scanners: null, count: null },
    receiver_paths: pathView(...initial.receiver_paths.rows.map(row => row.kind === 'ble_cache'
      ? { ...row, state: 'not_setup', at: null } : row)) });
  assert.ok(get('measurement-sheet').hidden);
  assert.match(get('ble-summary').textContent, /Bluetooth integration/);
  assert.ok(bluetooth.hidden);
  assert.equal(get('overview-ble-setup').querySelector('a:not([hidden])').getAttribute('href'), '/config/integrations');

  for (const extra of [
    { wifi_hardware: { ...initial.wifi_hardware, interfaces: { state: 'partial' } } },
    { wifi_link: { state: 'unavailable', links: [] } },
    { wifi_hardware: { state: 'reported', bands: [], antennas: [{ phy: 7, available_rx: 3 }] } },
    { wifi_link: { state: 'checked', links: [{ id: 'radio-1', state: 'no_association' }] } },
    { wifi_sources: [...initial.wifi_sources, { id: 'relay', state: 'waiting', interfaces: [] }] },
    { trends: [{ at: empty.at, wifi: null, ble: 0 }] },
    { receiver_health: { state: 'disabled', receivers: [] } },
    { recent_rises: [exportRise] },
    { feed_enabled: true },
    { ble: { state: 'unavailable', count: null } },
    { receiver_paths: pathView(...initial.receiver_paths.rows, { kind: 'ble_scanner', scope: 'ha',
      source: 'BLE scanner 1', state: 'reported', selected_dbm: -70, selected_age_s: 2 }) },
  ]) {
    await update({ ...initial, ...extra });
    assert.equal(get('measurement-sheet').hidden, false, Object.keys(extra)[0]);
    assert.equal(get('trend-title').closest('[hidden]'), null);
  }
  await update(initial);
  assert.ok(get('measurement-sheet').hidden);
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
  assert.equal(root.activeElement, get('rises-empty'));
  assert.equal(get('events-spectrum').closest('[hidden]'), null);
  assert.ok(get('events-sources').hidden);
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
