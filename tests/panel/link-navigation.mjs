import assert from 'node:assert/strict';
import { test } from 'node:test';
import { adminViewer, empty } from './fixtures.mjs';
import { checkReservedEscape, controlTimers, dom, mount, tick } from './harness.mjs';

async function matchingLinks(t) {
  const timers = controlTimers(t);
  const local = { id: 'radio-3', link_revision: 4, state: 'reported', tx_retries: 7, interval_reason: 'baseline' };
  const remote = { id: 'radio-3', link_revision: 4, state: 'reported', ack_dbm: -53 };
  const relay = { id: 'local', state: 'no_interface', interfaces: [], measured_at: empty.at - 5,
    station: { state: 'checked', links: [remote] } };
  const data = { ...empty, wifi_sources: [relay], wifi_link: { state: 'checked', checked_at: empty.at, links: [local] } };
  const panel = mount(t, () => data);
  await tick();
  const get = id => panel.root.getElementById(id);
  const select = get('wifi-link-select');
  const choose = value => {
    select.value = value;
    select.dispatchEvent(new dom.window.Event('change'));
  };
  return { ...panel, get, data, local, remote, relay, select, choose, poll: () => timers.advance(1) };
}

for (const change of ['reconnect', 'another host', 'removal and return']) {
  test('link details retire a press after ' + change, async t => {
    const { get, root, local, remote, poll, requests } = await matchingLinks(t);
    const original = get('wifi-detail-link');
    original.focus();
    local.tx_retries++;
    await poll();
    assert.equal(root.activeElement, original);
    if (change === 'reconnect') local.link_revision++;
    if (change === 'another host') {
      local.signal_dbm = -58;
      delete local.tx_retries;
      remote.tx_retries = 14;
      remote.interval_reason = 'baseline';
    }
    if (change === 'removal and return') {
      local.state = 'unavailable';
      await poll();
      assert.ok(get('wifi-detail-link').hidden);
      local.state = 'reported';
    }
    await poll();
    original.click();
    assert.ok(get('page-sources').hidden);
    assert.equal(root.activeElement, get('go-sources'));
    const next = get('wifi-detail-link');
    assert.notEqual(next, original);
    const source = change === 'another host' ? 'Relay local' : 'Home Assistant';
    assert.ok(next.textContent.includes(source) && next.textContent.includes('radio-3'));
    next.click();
    assert.equal(root.activeElement, get('wifi-link-table'));
    assert.ok(root.querySelector('[data-link-detail]').textContent.includes(source));
    assert.equal(requests.length, change === 'removal and return' ? 4 : 3);
  });
}

const escape = node => node.dispatchEvent(new dom.window.KeyboardEvent('keydown',
  { key: 'Escape', bubbles: true, cancelable: true }));

for (const origin of ['go-sources', 'wifi-detail-link']) {
  test('link navigation returns to ' + origin + ' or a visible fallback after replacement', async t => {
    const { root, local, remote, get, poll, select } = await matchingLinks(t);
    const table = get('wifi-link-table');
    const link = get(origin);
    link.click();
    assert.equal(root.activeElement, table);
    checkReservedEscape(table, () => assert.equal(root.activeElement, table));
    assert.equal(escape(select), true);
    assert.equal(escape(table), false);
    assert.equal(root.activeElement, link);
    link.click();
    const row = origin === 'go-sources' ? remote : local;
    row.link_revision++;
    await poll();
    assert.equal(root.activeElement, table);
    assert.equal(escape(table), false);
    assert.equal(root.activeElement, get('go-sources'));
    assert.ok(get('page-sources').hidden);
  });
}

test('link navigation survives the loss of the entire section from a secondary shortcut', async t => {
  const { root, data, get, poll } = await matchingLinks(t);
  get('wifi-detail-link').click();
  data.wifi_sources = [];
  data.wifi_link = null;
  await poll();
  assert.equal(root.activeElement, get('wifi-title'));
  assert.equal(escape(root.activeElement), false);
  assert.equal(root.activeElement, get('go-sources'));
});

for (const action of ['wifi-detail-link', 'wifi-link-return', 'wifi-link-select']) {
  test('link navigation refuses overdue ' + action + ' and preserves a deliberate choice', async t => {
    let now = 0;
    t.mock.method(performance, 'now', () => now);
    const { get, select, choose, poll, requests } = await matchingLinks(t);
    get('tab-sources').click();
    choose('local/radio-3/4');
    get('tab-overview').click();
    const opening = action === 'wifi-detail-link';
    if (!opening) get('wifi-detail-link').click();
    const before = select.value;
    const control = get(action);
    assert.equal(control.closest('[hidden]'), null);
    control.focus();
    now = 8001;
    if (action === 'wifi-link-select') choose('');
    else control.click();
    assert.ok(get('readings').hidden);
    assert.equal(get('page-sources').hidden, opening);
    assert.equal(requests.length, 1);
    await poll();
    assert.equal(select.value, before);
    assert.equal(requests.length, 2);
  });
}

test('link navigation ignores a hidden picker and return button', async t => {
  const { get, select, choose } = await matchingLinks(t);
  get('tab-sources').click();
  choose('local/radio-3/4');
  get('tab-overview').click();
  get('wifi-detail-link').click();
  const back = get('wifi-link-return');
  assert.ok(!back.hidden);
  get('tab-overview').click();
  back.click();
  assert.equal(select.value, '/radio-3/4');
  choose('');
  get('tab-sources').click();
  assert.equal(select.value, '/radio-3/4');
  back.click();
  assert.equal(select.value, 'local/radio-3/4');
});

test('link rendering leaves 40 unchanged rows and the open guide untouched', async t => {
  const timers = controlTimers(t);
  const report = () => ({ state: 'checked', checked_at: empty.at, links: Array.from({ length: 4 }, (_, i) =>
    ({ id: 'radio-' + (i + 1), link_revision: 2, state: 'reported', signal_dbm: -60 - i,
      tx_retries: i, interval_reason: 'baseline' })) });
  const data = { ...empty, wifi_link: report(), wifi_sources: Array.from({ length: 9 }, (_, i) =>
    ({ id: 'loft-' + i, state: 'no_interface', interfaces: [], measured_at: empty.at, station: report() })) };
  const { root, requests } = mount(t, () => structuredClone(data), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const body = get('wifi-link-rows');
  const guide = get('wifi-link-guide');
  guide.open = true;
  const before = [...body.children];
  assert.equal(before.length, 40);
  const changes = [];
  const observer = new dom.window.MutationObserver(records => changes.push(...records));
  for (const node of [get('wifi-link-table'), guide]) {
    observer.observe(node, { attributes: true, childList: true, subtree: true, characterData: true });
  }
  t.after(() => observer.disconnect());
  data.wifi_link.checked_at++;
  await timers.advance(1);
  assert.equal(before.filter(row => row.isConnected).length, 40);
  assert.equal(changes.length, 0);
  data.wifi_sources[8].station.links[3].signal_dbm = -78;
  await timers.advance(1);
  assert.equal(before.filter(row => row.isConnected).length, 39);
  assert.match(body.lastElementChild.textContent, /-78 dBm/);
  assert.equal(guide.open, true);
  assert.equal(requests.length, 3);
});

test('link rendering follows a reordered connection and updates the right labels and terms', async t => {
  const { get, local, remote, data, relay, poll } = await matchingLinks(t);
  const body = get('wifi-link-rows');
  const guide = get('wifi-link-help');
  const [first, second] = body.children;
  data.wifi_link.links.unshift({ ...local, id: 'radio-4' });
  await poll();
  assert.equal(first, body.children[1]);
  assert.equal(second, body.lastElementChild);
  assert.ok(body.firstElementChild.hasAttribute('data-link-detail'));
  assert.ok(!first.hasAttribute('data-link-detail'));
  const previous = second.textContent;
  relay.measured_at += 180;
  await poll();
  assert.notEqual(body.lastElementChild.textContent, previous);
  assert.match(guide.textContent, /ACK/);
  delete remote.ack_dbm;
  remote.state = 'no_association';
  await poll();
  assert.doesNotMatch(guide.textContent, /ACK/);
  assert.equal(body.lastElementChild.cells[1].dataset.label, 'Connection status');
  assert.equal(body.lastElementChild.cells[1].headers, 'link-signal link-counters');
  data.wifi_sources = [];
  await poll();
  assert.doesNotMatch(body.textContent, /Home Assistant|Relay/);
});

test('link rendering cannot reuse another connection, viewer, display format or ambiguous row', async t => {
  const { get, local, data, poll, setViewer } = await matchingLinks(t);
  const body = get('wifi-link-rows');
  const original = body.firstElementChild;
  local.link_revision++;
  await poll();
  assert.ok(!original.isConnected);
  const changed = body.firstElementChild;
  data.wifi_link.links.push({ ...local });
  await poll();
  assert.ok(!changed.isConnected);
  const duplicates = [...body.children];
  assert.equal(duplicates.length, 3);
  data.wifi_link.links.pop();
  await poll();
  assert.ok(duplicates.every(row => !row.isConnected));
  const same = body.firstElementChild;
  setViewer(adminViewer, true, { locale: { language: 'de', time_format: '24' } });
  await tick();
  assert.ok(!same.isConnected);
  const prior = body.firstElementChild;
  setViewer({ id: 'next', is_admin: true });
  await tick();
  assert.ok(!prior.isConnected);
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
