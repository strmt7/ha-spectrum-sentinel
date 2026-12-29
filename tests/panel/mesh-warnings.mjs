import assert from 'node:assert/strict';
import { test } from 'node:test';
import { empty, live, pathView } from './fixtures.mjs';
import { controlTimers, dom, mount, tick } from './harness.mjs';

test('a single mesh issue gets a direct shortcut tied to its source, symptom and revision', async t => {
  const timers = controlTimers(t);
  const base = { kind: 'mesh_cache', scope: 'ha_mesh' };
  const sensor = { ...base, family: 'zigbee', state: 'reported', lqi: [140, 140] };
  const first = { ...base, family: 'zwave', source: 'Controller 1', state: 'unavailable',
    driver_not_ready: true, outage_revision: '0123456789abcdef' };
  const second = { ...first, source: 'Controller 2' };
  let issues = [first];
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(sensor, ...issues) }));
  const get = id => root.getElementById(id);
  const action = () => get('go-sources');
  await tick();
  const start = action();
  assert.equal(get('signal-status').textContent, 'Check Z-Wave JS');
  assert.match(get('signal-detail').textContent, /driver for Controller 1 isn’t ready/);
  assert.equal(start.textContent, 'View issue');
  await timers.advance(1);
  assert.equal(action(), start);
  for (const change of [{ outage_revision: 'aaaaaaaaaaaaaaaa' }, { server_connected: false }, { source: 'Controller 2' }]) {
    const old = action();
    old.focus();
    Object.assign(first, change);
    await timers.advance(1);
    assert.ok(!old.isConnected);
    assert.equal(root.activeElement, get('overview-title'));
    old.click();
    assert.equal(get('page-sources').hidden, true);
  }
  assert.match(get('signal-detail').textContent, /isn’t connected to Controller 2/);
  action().click();
  const table = get('paths-table');
  assert.equal(root.activeElement, table);
  assert.match(table.querySelector('[data-mesh-outage][aria-current]').textContent, /Controller 2.*No server connection/);
  table.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.equal(root.activeElement, action());
  issues = [first, { ...second, source: 'Controller 1' }];
  await timers.advance(1);
  assert.equal(get('signal-status').textContent, '2 reports unavailable');
  assert.equal(action().textContent, 'View diagnostics');
  assert.equal(action().value, '');
  assert.equal(get('mesh-outages').childElementCount, 2);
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

test('Z-Wave driver warning opens the right controller and clears on a status change', async t => {
  const row = {kind:'mesh_cache', scope:'ha_mesh', state:'unavailable', family:'zwave',
    source:'Controller 1', driver_not_ready:true, outage_revision:'1234567890abcdef'};
  const other = {...row, source:'Controller 2', state:'reported', rx:5};
  let paths = pathView(row);
  const {root} = mount(t, () => ({...empty, receiver_paths:paths}));
  const get = id => root.getElementById(id);
  const change = async updates => {
    paths = pathView({...row, ...updates}, other);
    get('refresh').click();
    await tick();
  };
  await tick();
  const list = get('mesh-outages');
  const warning = list.firstElementChild;
  assert.equal(warning.getAttribute('aria-label'), 'Z-Wave JS · Controller 1. Driver not ready. View report');
  assert.match(get('setup-preview').textContent, /Driver not ready/);
  warning.click();
  const report = root.querySelector('[data-mesh-outage][aria-current]');
  assert.match(report.textContent, /every 30 seconds/);
  assert.equal(report.querySelector('a').getAttribute('href'), '/config/integrations/integration/zwave_js');
  assert.equal(root.activeElement, get('paths-table'));
  await change({});
  assert.match(get('coverage-rows').textContent, /Controller 2/);
  assert.match(root.querySelector('[data-mesh-outage][aria-current]').textContent, /Driver not ready/);
  await change({server_connected:false});
  assert.equal(root.querySelector('[data-mesh-outage][aria-current]'), null);
  assert.match(list.textContent, /No server connection/);
  assert.doesNotMatch(get('coverage-rows').textContent, /Driver not ready/);
  for (const updates of [{driver_not_ready:1}, {driver_not_ready:undefined},
    {family:'matter', source:'Matter server 1'}]) {
    await change(updates);
    assert.match(list.textContent, /Cache unavailable/);
  }
  await change({state:'reported', rx:6});
  assert.equal(list.childElementCount, 0);
  assert.doesNotMatch(get('coverage-rows').textContent, /Driver not ready/);
});

test('one Z-Wave settings link follows the selected warning across checks and filters', async t => {
  const { poll } = controlTimers(t);
  const base = {kind:'mesh_cache', scope:'ha_mesh', state:'unavailable', family:'zwave'};
  const closed = {...base, source:'Controller 1', server_connected:false};
  const starting = {...base, source:'Controller 2', driver_not_ready:true, outage_revision:'1234567890abcdef'};
  let paths = pathView(closed, starting);
  const {root} = mount(t, () => ({...empty, receiver_paths:paths}));
  const get = id => root.getElementById(id);
  const linkFor = n => {
    const links = get('coverage-rows').querySelectorAll('tr:not([hidden]) .mesh-action:not([hidden])');
    assert.equal(links.length, 1);
    assert.equal(links[0].closest('tr').cells[0].firstChild.textContent, 'Controller ' + n);
    return links[0];
  };
  await tick();
  linkFor(1);
  get('mesh-outages').lastElementChild.click();
  linkFor(2).focus();
  paths = pathView(closed, {...starting, coverage:'partial', loaded:2, eligible:3, entry_states:[['setup_retry',1]]});
  poll();
  await tick();
  assert.equal(root.activeElement, linkFor(2));
  assert.equal(root.activeElement.closest('tr').getAttribute('aria-current'), 'true');
  const filter = get('path-filter');
  filter.focus();
  for (const [query, n] of [['Controller 2',2], ['',1], ['Driver not ready',2]]) {
    filter.value = query;
    filter.dispatchEvent(new dom.window.Event('input'));
    linkFor(n);
    assert.equal(get('coverage-rows').querySelector('[aria-current]'), null);
  }
});

test('Matter device list warnings stay separate from a disconnect and clear after recovery', async t => {
  const row = {kind:'mesh_cache', scope:'ha_mesh', state:'unavailable', family:'matter',
    source:'Matter server 1', node_list_unavailable:true, outage_revision:'1234567890abcdef'};
  let paths = pathView(row);
  const {root} = mount(t, () => ({...empty, receiver_paths:paths}));
  const get = id => root.getElementById(id);
  const change = async updates => {
    paths = pathView({...row, ...updates});
    get('refresh').click();
    await tick();
  };
  await tick();
  const list = get('mesh-outages');
  const warning = list.firstElementChild;
  assert.match(warning.textContent, /Device list unavailable/);
  assert.match(get('setup-preview').textContent, /Device list unavailable/);
  warning.click();
  const report = root.querySelector('[data-mesh-outage][aria-current]');
  assert.match(report.textContent, /Open Matter to check your devices/);
  assert.equal(report.querySelector('a').getAttribute('href'), '/config/integrations/integration/matter');
  await change({server_connected:false});
  assert.equal(root.querySelector('[data-mesh-outage][aria-current]'), null);
  assert.match(list.textContent, /No server connection/);
  assert.doesNotMatch(get('coverage-rows').textContent, /Device list unavailable/);
  await change({node_list_unavailable:1});
  assert.match(list.textContent, /Cache unavailable/);
  await change({family:'zwave', source:'Controller 1'});
  assert.match(list.textContent, /Cache unavailable/);
  await change({family:'matter_wifi', state:'reported', rssi_dbm:[-66,-66]});
  assert.equal(list.childElementCount, 0);
  assert.match(get('coverage-rows').textContent, /-66/);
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
  assert.equal(get('path-count').textContent, '1 of 3 entries');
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

test('a replaced warning can open the latest report directly and return to its new shortcut', async t => {
  const timers = controlTimers(t);
  const issue = {kind:'mesh_cache', scope:'ha_mesh', family:'zwave', state:'unavailable',
    source:'Controller 2', driver_not_ready:true, outage_revision:'1111111111111111'};
  const closed = {...issue, source:'Controller 1', server_connected:false};
  const {root, requests} = mount(t, () => ({...empty, receiver_paths:pathView(closed, {...issue})}));
  const get = id => root.getElementById(id);
  await tick();
  const latest = () => get('mesh-outages').lastElementChild;
  const notice = get('mesh-change');
  const selected = () => get('coverage-rows').querySelector('[aria-current]');
  get('tab-sources').click();
  const search = get('path-filter');
  search.value = 'Controller 2';
  search.dispatchEvent(new dom.window.Event('input'));
  get('tab-overview').click();
  const original = latest();
  original.click();
  issue.outage_revision = '2222222222222222';
  await timers.advance(1);
  assert.equal(selected(), null);
  assert.equal(root.activeElement, notice);
  assert.equal(notice.localName, 'button');
  assert.match(notice.textContent, /Controller 2.*View current report/);
  const retired = latest();
  issue.outage_revision = '3333333333333333';
  await timers.advance(1);
  assert.equal(root.activeElement, notice);
  assert.equal(selected(), null);
  assert.ok(!original.isConnected && !retired.isConnected);
  notice.click();
  assert.ok(notice.hidden);
  assert.equal(root.activeElement, get('paths-table'));
  assert.match(selected().textContent, /Controller 2/);
  assert.equal(search.value, 'Controller 2');
  assert.equal(selected().querySelector('.mesh-action').hidden, false);
  get('coverage-title').nextElementSibling.click();
  assert.equal(root.activeElement, latest());
  issue.outage_revision = '4444444444444444';
  await timers.advance(1);
  assert.equal(root.activeElement, notice);
  assert.ok(get('page-overview').contains(notice));
  notice.click();
  assert.equal(root.activeElement, get('paths-table'));
  assert.match(selected().textContent, /Controller 2/);
  issue.state = 'reported';
  await timers.advance(1);
  assert.ok(notice.hidden);
  notice.click();
  assert.equal(selected(), null);
  assert.equal(requests.length, 5);
});

test('reopening a replaced warning preserves the search that hid it until Escape', async t => {
  const timers = controlTimers(t);
  const issue = {
    kind: 'mesh_cache', scope: 'ha_mesh', state: 'unavailable', family: 'matter',
    source: 'Matter server 1', node_list_unavailable: true, outage_revision: '1111111111111111',
  };
  const sibling = {
    kind: 'mesh_cache', scope: 'ha_mesh', state: 'unavailable', family: 'zwave',
    source: 'Controller 2', driver_not_ready: true,
  };
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: pathView(sibling, { ...issue }) }));
  await tick();
  const get = id => root.getElementById(id);
  const field = get('path-filter'), table = get('paths-table'), notice = get('mesh-change');
  get('tab-sources').click();
  field.value = 'Controller 2';
  field.dispatchEvent(new dom.window.Event('input'));
  const original = get('mesh-outages').lastElementChild;
  assert.ok(table.querySelector('[data-mesh-outage][hidden]'));
  get('tab-overview').click();
  original.click();
  assert.equal(field.value, '');
  assert.equal(get('path-restore').hidden, false);
  issue.outage_revision = '2222222222222222';
  await timers.advance(1);
  assert.equal(original.isConnected, false);
  assert.equal(root.activeElement, notice);
  assert.equal(notice.closest('[role="status"]').getAttribute('aria-atomic'), 'true');
  assert.equal(table.querySelector('[aria-current]'), null);
  notice.click();
  assert.equal(root.activeElement, table);
  assert.match(table.querySelector('[aria-current]').textContent, /Matter server 1/);
  table.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.equal(root.activeElement, field);
  assert.equal(field.value, 'Controller 2');
  assert.ok(get('path-restore').hidden);
  assert.equal(table.querySelector('[aria-current]'), null);
  const visible = get('coverage-rows').querySelectorAll('tr:not([hidden])');
  assert.equal(visible.length, 1);
  assert.match(visible[0].textContent, /Controller 2/);
  assert.equal(requests.length, 2);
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
  notice.click();
  assert.equal(get('coverage-rows').querySelector('[aria-current]'), null);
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
    {...row, family:'matter', cache_limit:'first_server'},
    {...row, family:'zwave', cache_limit:'devices'},
    {...row, family:'thread_router', cache_limit:'enabled_entries'}) }));
  await tick();
  const rows = root.querySelectorAll('[data-mesh-limit]');
  assert.equal(rows.length, 7);
  for (const [i, reason] of [/256 devices/, /one loaded ZHA gateway/, /256 nodes.*Retry scheduled/, /8 integration entries/,
    /Only the first Matter server to load/, /first 256 registered devices/, /4 enabled integration entries/].entries()) {
    assert.match(rows[i].textContent, reason);
  }
  assert.match(rows[4].textContent, /Check the other servers in Matter/);
  assert.match(rows[5].textContent, /controller is enabled in Z-Wave JS/);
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
