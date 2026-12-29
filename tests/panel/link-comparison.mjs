import assert from 'node:assert/strict';
import { test } from 'node:test';
import { Connection } from 'home-assistant-js-websocket';
import { adminViewer, empty } from './fixtures.mjs';
import { controlTimers, dom, mount, tick } from './harness.mjs';

async function comparison(t) {
  const timers = controlTimers(t);
  let now = 0;
  t.mock.method(performance, 'now', () => now);
  const links = [1, 2, 3, 4].map(i => ({
    id: 'radio-' + i, state: 'reported', link_revision: i, signal_dbm: -50 - i,
    rates: { rx: { rate_100kbps: 540, mode: 'he', mcs: i, streams: 2 } },
  }));
  const data = { ...empty, wifi_link: { state: 'checked', interface_total: 6, checked_at: empty.at, links } };
  const panel = mount(t, () => structuredClone(data), {}, false, 'sources');
  await tick();
  const get = id => panel.root.getElementById(id);
  const pair = name => get('wifi-pair-' + name);
  const choose = (side, value) => {
    pair(side).value = value;
    pair(side).dispatchEvent(new dom.window.Event('change'));
  };
  return { ...panel, get, pair, choose, links, expire: () => { now += 8001; }, poll: () => timers.advance(1) };
}

for (const [action, name] of [
  ['open', 'toggle'], ['close', 'toggle'], ['change Link A', 'a'], ['change Link B', 'b'],
  ['show radio details', 'radio'], ['hold', 'hold'], ['release', 'hold'],
]) {
  test('Wi-Fi comparison ignores a late request to ' + action, async t => {
    const { get, root, pair, choose, expire, poll, requests } = await comparison(t);
    if (action !== 'open') pair('toggle').click();
    if (action === 'release') pair('hold').click();
    const control = pair(name);
    assert.equal(control.closest('[hidden]'), null);
    control.focus();
    expire();
    if (name === 'a' || name === 'b') choose(name, '/radio-3/3');
    else control.click();
    assert.ok(get('readings').hidden);
    assert.equal(root.activeElement, get('tab-sources'));
    assert.equal(requests.length, 1);
    await poll();
    assert.equal(requests.length, 2);
    assert.ok(!pair('hold').checked && !pair('radio').checked);
    if (['open', 'release', 'hold'].includes(action)) {
      assert.ok(get('wifi-pair').hidden);
      assert.equal(pair('result').childElementCount, 0);
    } else {
      assert.equal(pair('a').value, '/radio-1/1');
      assert.equal(pair('b').value, '/radio-2/2');
    }
  });
}

test('Wi-Fi comparison clears a held reading when Link B changes too late', async t => {
  const { get, pair, choose, expire, poll, requests } = await comparison(t);
  pair('toggle').click();
  pair('hold').click();
  assert.ok(pair('hold').checked && pair('result').childElementCount);
  expire();
  choose('b', '/radio-4/4');
  assert.ok(get('readings').hidden && get('wifi-pair').hidden);
  assert.ok(!pair('hold').checked && !pair('result').childElementCount);
  await poll();
  assert.ok(!get('readings').hidden && get('wifi-pair').hidden);
  assert.equal(pair('a-time').textContent, '');
  assert.equal(requests.length, 2);
});

test('Wi-Fi comparison ignores controls outside Sources and disabled choices', async t => {
  const { get, pair, choose, requests } = await comparison(t);
  get('tab-overview').click();
  pair('toggle').click();
  assert.ok(get('wifi-pair').hidden);
  get('tab-sources').click();
  assert.ok(get('wifi-pair').hidden);
  pair('radio').click();
  pair('hold').click();
  pair('toggle').click();
  assert.ok(!pair('hold').checked && !pair('radio').checked);
  choose('b', pair('a').value);
  assert.equal(pair('b').value, '/radio-2/2');
  pair('hold').click();
  choose('a', '/radio-3/3');
  assert.equal(pair('a').value, '/radio-1/1');
  assert.ok(pair('hold').checked);
  assert.equal(requests.length, 1);
});

test('Wi-Fi comparison ignores hidden options when fields disappear and return', async t => {
  const { get, pair, links, poll } = await comparison(t);
  pair('toggle').click();
  pair('radio').click();
  assert.ok(pair('radio').checked);
  const rates = links.map(link => link.rates);
  for (const link of links) delete link.rates;
  await poll();
  assert.ok(get('wifi-pair-options').hidden);
  pair('radio').click();
  links.forEach((link, index) => { link.rates = rates[index]; });
  await poll();
  assert.ok(pair('radio').checked);
  assert.match(pair('result').textContent, /Receive streams/);
});

test('Wi-Fi comparison drops held readings and radio details across administrators', async t => {
  const { get, pair, setViewer, links } = await comparison(t);
  pair('toggle').click();
  pair('radio').click();
  pair('hold').click();
  assert.ok(pair('hold').checked && pair('radio').checked);
  links[0].signal_dbm = -88;
  setViewer({ id: 'other', is_admin: true });
  assert.equal(pair('result').childElementCount, 0);
  await tick();
  assert.ok(get('wifi-pair').hidden);
  pair('toggle').click();
  assert.ok(!pair('hold').checked && !pair('radio').checked);
  assert.match(pair('result').textContent, /-88/);
  assert.doesNotMatch(pair('result').textContent, /-51|Held/);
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

for (const relay of [false, true]) {
  const source = relay ? 'relay' : 'local';

  test('Wi-Fi comparison asks again when an unversioned ' + source + ' number returns', async t => {
    const timers = controlTimers(t);
    const make = n => ({ id: 'radio-' + n, state: 'reported', signal_dbm: -50 - n });
    const report = { state: 'checked', interface_total: 8, checked_at: empty.at, links: [1, 2, 3, 4].map(make) };
    const sibling = { state: 'checked', checked_at: empty.at, links: [{...make(1), signal_dbm: -79}] };
    const data = {
      ...empty, wifi_link: relay ? sibling : report,
      wifi_sources: [{ id: 'local', state: 'no_interface', measured_at: empty.at, interfaces: [],
        station: relay ? report : sibling }],
    };
    const { root, requests } = mount(t, () => structuredClone(data), {}, false, 'sources');
    await tick();
    const pair = key => root.getElementById('wifi-pair-' + key);
    const change = (node, value) => {
      node.value = value;
      node.dispatchEvent(new dom.window.Event('change'));
    };
    const key = (n, remote = relay) => (remote ? 'local' : '') + '/radio-' + n;
    change(root.getElementById('wifi-link-select'), key(1));
    pair('toggle').click();
    change(pair('b'), key(1, !relay));
    pair('hold').click();
    assert.match(pair('result').textContent, /-51 dBm-79 dBm/);
    report.links = [5, 6, 7, 8].map(make);
    await timers.advance(2);
    assert.ok(pair('hold').checked);
    assert.match(pair('result').textContent, /-51 dBm-79 dBm/);
    pair('hold').focus();
    report.links = [{...make(1), signal_dbm: -95}, ...[5, 6, 7].map(make)];
    await timers.advance(1);
    assert.ok(!pair('hold').checked && !pair('a').disabled);
    assert.equal(pair('a').value, 'changed');
    assert.equal(pair('a-time').textContent, '');
    assert.equal(pair('b').value, key(1, !relay));
    assert.equal(pair('result').childElementCount, 0);
    assert.match(pair('status').textContent, /Link A needs a new selection/);
    assert.equal(root.activeElement, pair('toggle'));
    await timers.advance(1);
    assert.equal(pair('a').value, 'changed');
    change(pair('a'), key(1));
    assert.match(pair('result').textContent, /-95 dBm-79 dBm/);
    assert.equal(requests.length, 5);
  });
}

test('Wi-Fi comparison keeps the other link held when B returns without a usable revision', async t => {
  const { root, pair, choose, links, poll } = await comparison(t);
  const old = links[1];
  old.link_revision = 0;
  await poll();
  pair('toggle').click();
  pair('hold').click();
  const stamp = pair('a-time').textContent;
  pair('b').focus();
  links[1] = { ...old, id: 'radio-5', link_revision: 5 };
  await poll();
  assert.equal(pair('b').value, '/radio-2');
  links[1] = { ...old, link_revision: Number.MAX_SAFE_INTEGER + 1, signal_dbm: -98 };
  await poll();
  assert.equal(pair('b').value, 'changed');
  assert.equal(root.activeElement, pair('b'));
  assert.ok(pair('hold').checked && pair('a').disabled);
  assert.equal(pair('a-time').textContent, stamp);
  assert.equal(pair('result').childElementCount, 0);
  assert.match(pair('status').textContent, /Link B needs a new selection/);
  choose('b', '/radio-2');
  assert.match(pair('result').textContent, /-51 dBm-98 dBm/);
  links[1].state = 'no_association';
  await poll();
  assert.match(pair('status').textContent, /Link B has no current readings/);
  links[1].state = 'reported';
  await poll();
  assert.equal(pair('b').value, 'changed');
  assert.ok(pair('hold').checked);
});

test('Wi-Fi comparison checks unversioned choices after a hidden tab or overdue reading', async t => {
  const { pair, choose, links, setHidden, expire, poll } = await comparison(t);
  delete links[1].link_revision;
  await poll();
  pair('toggle').click();
  setHidden(true);
  setHidden(false);
  await tick();
  assert.equal(pair('a').value, '/radio-1/1');
  assert.equal(pair('b').value, 'changed');
  choose('b', '/radio-2');
  expire();
  await poll();
  assert.equal(pair('b').value, 'changed');
  assert.equal(pair('result').childElementCount, 0);
  choose('b', '/radio-2');
  assert.match(pair('result').textContent, /-51 dBm-52 dBm/);
});

for (const trigger of ['next poll', 'Home Assistant update', 'late control']) {
  test('Wi-Fi comparison retires a held link after a socket change on ' + trigger, async t => {
    const timers = controlTimers(t);
    const report = { state: 'checked', interface_total: 8, checked_at: empty.at,
      links: [1, 2, 3, 4].map(n => ({ id: 'radio-' + n, state: 'reported', link_revision: n, signal_dbm: -50 - n })) };
    // Exercise the real client's reconnect path when the shell coalesces
    // both state updates. These two event targets never open a network.
    function socket() {
      return Object.assign(new EventTarget(), {
        readyState: 1, OPEN: 1,
        close() { this.readyState = 3; this.dispatchEvent(new Event('close')); },
        send(text) {
          const { id, view } = JSON.parse(text);
          const result = { ...empty, view, power: undefined, wifi_link: report };
          const data = JSON.stringify({ type: 'result', id, success: true, result });
          queueMicrotask(() => this.dispatchEvent(new MessageEvent('message', { data })));
        },
      });
    }
    const before = socket(), after = socket();
    const connection = new Connection(before, { createSocket: async () => after });
    t.after(() => connection.close());
    const { root, setViewer, requests } = mount(t, request => connection.sendMessagePromise(request),
      connection, false, 'sources');
    await tick();
    const pair = key => root.getElementById('wifi-pair-' + key);
    pair('toggle').click();
    pair('hold').click();
    assert.match(pair('result').textContent, /-51 dBm-52 dBm/);
    const ready = new Promise(resolve => connection.addEventListener('ready', () => resolve()));
    report.links[0].signal_dbm = -85;
    before.close();
    await ready;
    assert.equal(connection.socket, after);
    if (trigger === 'Home Assistant update') {
      setViewer(adminViewer);
      await tick();
    } else {
      if (trigger === 'late control') {
        pair('b').value = '/radio-3/3';
        pair('b').dispatchEvent(new dom.window.Event('change'));
        assert.equal(pair('result').childElementCount, 0);
      }
      await timers.advance(1);
    }
    assert.ok(root.getElementById('wifi-pair').hidden && !pair('hold').checked);
    assert.equal(pair('result').childElementCount, 0);
    assert.equal(requests.length, 2);
    pair('toggle').click();
    assert.match(pair('result').textContent, /-85 dBm-52 dBm/);
    assert.equal(timers.polls.size, 1);
  });
}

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
