import assert from 'node:assert/strict';
import { test } from 'node:test';
import { empty, pathView } from './fixtures.mjs';
import { checkReservedEscape, controlTimers, dom, mount, tick } from './harness.mjs';

const escape = (node, options) => node.dispatchEvent(new dom.window.KeyboardEvent('keydown',
  { key: 'Escape', bubbles: true, cancelable: true, ...options }));

async function measurements(t) {
  const timers = controlTimers(t);
  const scanner = { kind: 'ble_scanner', scope: 'ha', basis: 'check', state: 'reported',
    source: 'BLE scanner 1', selected_age_s: 2, selected_dbm: -55 };
  const available = { ...empty, ble: { state: 'fresh', count: 1, scanners: 1 },
    receiver_paths: pathView(scanner), wifi_link: { state: 'checked', checked_at: empty.at,
      links: [{ id: 'radio-1', state: 'reported', signal_dbm: -62 }] } };
  const missing = { ...empty, receiver_paths: pathView(), wifi_link: { state: 'unavailable', links: [] } };
  let data = available;
  const panel = mount(t, () => data);
  await tick();
  const get = id => panel.root.getElementById(id);
  const poll = async next => {
    data = next;
    await timers.advance(1);
  };
  return { ...panel, get, available, missing, poll };
}

for (const [key, table, status, title] of [
  ['scanner', 'paths-table', 'paths-empty', 'coverage-title'],
  ['link', 'wifi-link-table', 'wifi-link-status', 'wifi-link-title'],
]) {
  test(key + ' measurement keeps Escape when an empty state replaces the focused table', async t => {
    const { root, get, missing, poll, requests } = await measurements(t);
    const button = get('measure-' + key).querySelector('button');
    button.click();
    assert.equal(root.activeElement, get(table));
    await poll(missing);
    assert.equal(button.isConnected, false);
    const message = get(status);
    assert.equal(root.activeElement, message);
    assert.equal(message.closest('[hidden]'), null);
    const back = get(title).nextElementSibling;
    assert.equal(back.getAttribute('aria-label'), 'Back to Overview');
    checkReservedEscape(message, () => assert.equal(root.activeElement, message));
    assert.equal(escape(message, { repeat: true }), true);
    assert.equal(root.activeElement, message);
    assert.equal(escape(message), false);
    assert.equal(root.activeElement, get('go-sources'));
    assert.ok(get('page-sources').hidden && back.hidden);
    assert.equal(requests.length, 2);
  });

  test(key + ' recovery cannot give a replacement shortcut the old return action', async t => {
    const { root, get, available, missing, poll } = await measurements(t);
    const button = () => get('measure-' + key).querySelector('button');
    const old = button();
    old.click();
    await poll(missing);
    await poll(available);
    assert.notEqual(button(), old);
    assert.ok([get(status), get(table)].includes(root.activeElement));
    assert.equal(root.activeElement.closest('[hidden]'), null);
    assert.equal(escape(root.activeElement), false);
    assert.equal(root.activeElement, get('go-sources'));
    old.click();
    assert.ok(get('page-sources').hidden);
    button().click();
    assert.equal(escape(get(table)), false);
    assert.equal(root.activeElement, button());
  });

  test(key + ' status does not take Escape from a reader who used Sections', async t => {
    const { root, get, missing, poll } = await measurements(t);
    get('tab-sources').click();
    get('source-nav-toggle').click();
    const option = get('source-sections').querySelector('[aria-controls="' + title + '"]');
    option.click();
    get(table).focus();
    await poll(missing);
    assert.equal(root.activeElement, get(status));
    assert.equal(escape(root.activeElement), true);
    get(title).nextElementSibling.click();
    assert.equal(root.activeElement, option);
  });
}

test('a scanner interruption and recovery keep visible focus without undoing a deliberate scroll', async t => {
  const { root, get, available, missing, poll } = await measurements(t);
  get('measure-scanner').querySelector('button').click();
  const table = get('paths-table'), message = get('paths-empty');
  Object.defineProperty(document.documentElement, 'clientHeight', { configurable: true, value: 568 });
  t.after(() => { delete document.documentElement.clientHeight; });
  const scrolled = [];
  let visible = table;
  for (const node of [table, message]) {
    node.getBoundingClientRect = () => new dom.window.DOMRect(0, node === visible ? 150 : 620, 250, 90);
    node.scrollIntoView = ({ block }) => scrolled.push([node.id, block]);
  }
  await poll(missing);
  assert.equal(root.activeElement, message);
  assert.deepEqual(scrolled, [['paths-empty', 'center']]);
  visible = message;
  await poll(available);
  assert.equal(root.activeElement, table);
  assert.deepEqual(scrolled, [['paths-empty', 'center'], ['paths-table', 'center']]);
  visible = null;
  await poll(missing);
  await poll(available);
  assert.equal(root.activeElement, table);
  assert.equal(scrolled.length, 2);
});

test('a held Escape in scanner results cannot skip the search box and leave Sources', async t => {
  const { root, get } = await measurements(t);
  get('measure-scanner').querySelector('button').click();
  const input = get('path-filter');
  input.focus();
  input.value = 'scanner';
  input.dispatchEvent(new dom.window.Event('input'));
  input.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
  const table = get('paths-table');
  assert.equal(root.activeElement, table);
  assert.equal(escape(table, { repeat: true }), true);
  assert.equal(root.activeElement, table);
  assert.equal(escape(table), false);
  assert.equal(root.activeElement, input);
  assert.equal(input.value, 'scanner');
});

test('a background Wi-Fi link loss leaves the current Sections return alone', async t => {
  const { root, get, missing, poll } = await measurements(t);
  get('measure-link').querySelector('button').click();
  get('source-nav-toggle').click();
  const option = get('source-sections').querySelector('[aria-controls="wifi-title"]');
  option.click();
  await poll({ ...missing, wifi_link: null });
  const heading = get('wifi-title');
  assert.equal(root.activeElement, heading);
  assert.equal(heading.nextElementSibling.getAttribute('aria-label'), 'Back to sections');
  assert.equal(escape(heading), false);
  assert.equal(root.activeElement, option);
});

for (const focus of ['table', 'message', 'back']) {
  test('removing Wi-Fi links keeps the Overview return from the focused ' + focus, async t => {
    const { root, get, available, missing, poll } = await measurements(t);
    get('measure-link').querySelector('button').click();
    const back = get('wifi-link-title').nextElementSibling;
    if (focus === 'message') await poll(missing);
    if (focus === 'back') back.focus();
    await poll({ ...missing, wifi_link: null });
    assert.ok(get('wifi-link').hidden && back.hidden);
    const parent = get('wifi-title');
    assert.equal(root.activeElement, parent);
    const action = parent.nextElementSibling;
    assert.equal(action.getAttribute('aria-label'), 'Back to Overview');
    assert.equal(action.closest('[hidden]'), null);
    await poll(available);
    assert.equal(root.activeElement, parent);
    assert.ok(back.hidden);
    if (focus === 'back') action.click();
    else assert.equal(escape(parent), false);
    assert.equal(root.activeElement, get('go-sources'));
    assert.ok(action.hidden && get('page-sources').hidden);
  });
}
