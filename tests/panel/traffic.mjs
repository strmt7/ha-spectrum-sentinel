import assert from 'node:assert/strict';
import { test } from 'node:test';
import { adminViewer, empty } from './fixtures.mjs';
import { checkReservedEscape, controlTimers, dom, mount, tick } from './harness.mjs';

async function traffic(t, multiple = true) {
  const timers = controlTimers(t);
  const groups = Array.from({ length: 17 }, (_, tid) => ({ tid, rx_msdu: tid, failed: 0 }));
  const local = { id: 'radio-1', state: 'reported', link_revision: 3, tid_stats: groups };
  const remote = { ...local, tid_stats: groups.map(row => ({ ...row, failed: 7 })) };
  const relay = { id: 'local', state: 'no_interface', interfaces: [], measured_at: empty.at,
    station: { state: 'checked', links: [remote] } };
  const data = { ...empty, wifi_sources: multiple ? [relay] : [],
    wifi_link: { state: 'checked', checked_at: empty.at, links: [local] } };
  const panel = mount(t, () => structuredClone(data), {}, false, 'sources');
  await tick();
  const get = id => panel.root.getElementById(id);
  const details = get('wifi-tids'), select = get('tid-select');
  const table = get('tid-table'), rows = get('tid-rows');
  const open = () => {
    details.open = true;
    details.dispatchEvent(new dom.window.Event('toggle'));
  };
  const choose = value => {
    select.value = value;
    select.dispatchEvent(new dom.window.Event('change'));
  };
  return { ...panel, get, data, local, remote, details, select, table, rows, choose, open,
    poll: () => timers.advance(1) };
}

for (const reason of ['another view', 'a disabled option', 'a replaced option', 'no selection']) {
  test('Wi-Fi traffic IDs keep the chosen link after a delayed change from ' + reason, async t => {
    const { get, local, select, table, rows, choose, poll, open } = await traffic(t);
    open();
    choose('local/radio-1/3');
    const first = rows.firstChild;
    table.scrollTop = 90;
    if (reason === 'another view') get('tab-overview').click();
    if (reason === 'a disabled option') select.options[1].disabled = true;
    if (reason === 'a replaced option') {
      local.link_revision++;
      await poll();
    }
    choose(reason === 'no selection' ? 'unknown' : '/radio-1/3');
    if (reason === 'another view') get('tab-sources').click();
    assert.equal(get('tid-value').textContent, 'radio-1 · Relay local');
    assert.equal(select.value, 'local/radio-1/3');
    assert.equal(table.scrollTop, 90);
    assert.equal(rows.firstChild, first);
    assert.equal(rows.rows[0].cells[4].textContent, '7');
  });
}

test('Wi-Fi traffic IDs reject a change after the disclosure closes, even before toggle', async t => {
  const { get, details, select, choose, rows, open } = await traffic(t);
  open();
  choose('local/radio-1/3');
  details.open = false;
  choose('/radio-1/3');
  details.dispatchEvent(new dom.window.Event('toggle'));
  assert.equal(rows.childElementCount, 0);
  assert.equal(get('tid-stamp').textContent, '');
  open();
  assert.equal(select.value, '');
  assert.equal(rows.childElementCount, 0);
});

test('Wi-Fi traffic IDs let Escape close the table without intercepting picker or host keys', async t => {
  const { root, details, table, select, choose, open, rows, requests } = await traffic(t);
  const escape = (node, repeat = false) => node.dispatchEvent(new dom.window.KeyboardEvent('keydown',
    { key: 'Escape', repeat, bubbles: true, cancelable: true }));
  open();
  select.focus();
  choose('/radio-1/3');
  assert.ok(escape(select));
  table.focus();
  checkReservedEscape(table, () => assert.equal(root.activeElement, table));
  assert.ok(escape(table, true) && details.open);
  assert.equal(escape(table), false);
  assert.equal(root.activeElement, details.querySelector('summary'));
  assert.ok(!details.open && !rows.childElementCount && !select.options.length);
  assert.equal(requests.length, 1);
});

test('Wi-Fi traffic IDs clear expired choices before the next check and after a viewer change', async t => {
  let now = 0;
  t.mock.method(performance, 'now', () => now);
  const { get, root, open, select, choose, details, rows, poll, requests, setViewer } = await traffic(t);
  open();
  choose('local/radio-1/3');
  select.focus();
  now += 8001;
  choose('/radio-1/3');
  assert.ok(get('readings').hidden && !details.open);
  assert.equal(root.activeElement, get('tab-sources'));
  assert.equal(requests.length, 1);
  await poll();
  open();
  assert.equal(select.value, '');
  choose('local/radio-1/3');
  setViewer({ id: 'other', is_admin: true });
  assert.ok(!details.open && !rows.childElementCount && !select.options.length);
  await tick();
  open();
  assert.equal(select.value, '');
  assert.equal(get('tid-stamp').textContent, '');
});

test('Wi-Fi traffic IDs leave the closed disclosure and unchanged 17-row table untouched', async t => {
  const { open, details, local, rows, poll } = await traffic(t, false);
  const changes = [];
  const observer = new dom.window.MutationObserver(records => changes.push(...records));
  observer.observe(details, { childList: true, attributes: true, characterData: true, subtree: true });
  t.after(() => observer.disconnect());
  local.tid_stats.reverse();
  await poll();
  assert.equal(changes.length, 0);
  open();
  await tick();
  const first = [...rows.children];
  assert.equal(first.length, 17);
  changes.length = 0;
  local.tid_stats.reverse();
  await poll();
  assert.equal(changes.length, 0);
  assert.equal(first.filter(row => row.isConnected).length, 17);
});

test('Wi-Fi traffic IDs update one counter in place and preserve the rest of the table', async t => {
  const { open, rows, table, local, poll, setViewer } = await traffic(t, false);
  open();
  const before = [...rows.rows];
  table.scrollTop = 64;
  const row = before[6];
  local.tid_stats[6].tx_msdu = 0;
  await poll();
  assert.equal(before.filter(item => item.isConnected).length, 17);
  assert.equal(row.cells[2].textContent, '0');
  assert.ok(!row.cells[2].hasAttribute('aria-label') && !row.cells[2].classList.contains('muted'));
  assert.equal(table.scrollTop, 64);
  delete local.tid_stats[6].tx_msdu;
  local.tid_stats[6].rx_msdu = 12345;
  local.tid_stats.splice(1, 1);
  await poll();
  assert.equal(rows.rows[5], row);
  assert.equal(row.cells[2].getAttribute('aria-label'), 'Not reported');
  assert.ok(row.cells[2].classList.contains('muted'));
  assert.equal(row.cells[1].textContent, '12,345');
  setViewer({id:'other',is_admin:true});
  assert.ok(!row.isConnected);
});

test('Wi-Fi traffic IDs never carry rows across links or identical aliases', async t => {
  const { open, choose, rows, local, remote, data, poll, details } = await traffic(t);
  open();
  choose('/radio-1/3');
  const first = rows.firstChild;
  remote.tid_stats = structuredClone(local.tid_stats);
  await poll();
  choose('local/radio-1/3');
  assert.ok(!first.isConnected);
  const relay = rows.firstChild;
  data.wifi_link.links.push({ ...local });
  await poll();
  assert.ok(!relay.isConnected && !details.open && details.hidden);
  data.wifi_link.links.pop();
  await poll();
  assert.ok(!details.open && !details.hidden && !rows.childElementCount);
});

test('Wi-Fi traffic IDs refresh the selected counts and guide with the viewer’s display settings', async t => {
  const { get, open, rows, choose, poll, setViewer, remote } = await traffic(t);
  open();
  assert.ok(get('tid-note').hidden);
  choose('local/radio-1/3');
  assert.ok(!get('tid-note').hidden);
  remote.tid_stats[2].failed = 12345;
  await poll();
  const row = rows.rows[2];
  assert.equal(row.cells[4].textContent, '12,345');
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  await tick();
  assert.equal(rows.rows[2], row);
  assert.equal(row.cells[4].textContent, '12.345');
  choose('');
  assert.ok(get('tid-note').hidden && !row.isConnected);
});

test('Wi-Fi traffic IDs render only the chosen group of 17 across 40 reporting links', async t => {
  const timers = controlTimers(t);
  const report = () => ({ state: 'checked', checked_at: empty.at,
    links: Array.from({ length: 4 }, (_, i) => ({
      id: 'radio-' + (i + 1), state: 'reported', link_revision: 3,
      tid_stats: Array.from({ length: 17 }, (_, tid) => ({
        tid, rx_msdu: tid, tx_msdu: Number.MAX_SAFE_INTEGER, retries: 0, failed: 1,
      })),
    })) });
  const data = { ...empty, wifi_link: report(), wifi_sources: Array.from({ length: 9 }, (_, i) => ({
    id: 'rack-' + i, state: 'no_interface', interfaces: [], measured_at: empty.at, station: report(),
  })) };
  const { root, requests } = mount(t, () => structuredClone(data), {}, false, 'sources');
  await tick();
  const get = id => root.getElementById(id);
  const details = get('wifi-tids'), select = get('tid-select'), rows = get('tid-rows');
  const mutations = [];
  const observer = new dom.window.MutationObserver(records => mutations.push(...records));
  observer.observe(details, { attributes: true, childList: true, subtree: true, characterData: true });
  t.after(() => observer.disconnect());
  data.wifi_sources[8].station.links[3].tid_stats[16].failed = 12;
  await timers.advance(1);
  assert.equal(mutations.length, 0);
  assert.equal(rows.childElementCount + select.options.length, 0);
  details.open = true;
  details.dispatchEvent(new dom.window.Event('toggle'));
  assert.equal(select.options.length, 41);
  assert.equal(rows.childElementCount, 0);
  select.value = 'rack-8/radio-4/3';
  select.dispatchEvent(new dom.window.Event('change'));
  await tick();
  assert.equal(rows.childElementCount, 17);
  assert.equal(rows.lastElementChild.cells[4].textContent, '12');
  mutations.length = 0;
  data.wifi_link.links[3].tid_stats[16].failed = 11;
  await timers.advance(1);
  assert.equal(mutations.length, 0);
  data.wifi_sources[8].station.links[3].tid_stats[16].failed = 13;
  await timers.advance(1);
  assert.equal(mutations.length, 1);
  assert.equal(mutations[0].target, rows.lastElementChild.cells[4]);
  assert.equal(mutations[0].target.textContent, '13');
  assert.equal(requests.length, 4);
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
