import assert from 'node:assert/strict';
import { test } from 'node:test';
import { dbReport, empty, pathView, sensorGap, signalPair } from './fixtures.mjs';
import { controlTimers, dom, mount, tick } from './harness.mjs';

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

function watchList(t, list) {
  const changes = [];
  const observer = new dom.window.MutationObserver(records => changes.push(...records));
  observer.observe(list, { childList: true, subtree: true, attributes: true, characterData: true });
  t.after(() => observer.disconnect());
  return () => changes.splice(0).concat(observer.takeRecords());
}

test('one signal keeps its measurement shortcut in the guide without dropping focus across polls', async t => {
  const timers = controlTimers(t);
  const rows = [signalPair(1, -64, -77)];
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  await tick();
  const get = id => root.getElementById(id);
  const sheet = get('measurement-sheet');
  const guide = get('sensor-guide');
  const shortcut = get('measure-signal').querySelector('button');
  assert.ok(get('page-overview').hasAttribute('data-single-signal'));
  assert.equal(guide.open, false);
  assert.equal(sheet.parentElement, guide);
  assert.equal(sheet.querySelector('h2').getAttribute('aria-level'), '4');
  guide.open = true;
  shortcut.focus();
  rows.push(signalPair(2, -60, -64));
  await timers.advance(1);
  assert.equal(sheet.parentElement, get('source-roster'));
  assert.equal(sheet.querySelector('h2').hasAttribute('aria-level'), false);
  assert.equal(root.activeElement, shortcut);
  assert.equal(get('page-overview').hasAttribute('data-single-signal'), false);
  guide.open = false;
  rows.pop();
  await timers.advance(1);
  assert.equal(sheet.parentElement, guide);
  assert.equal(guide.open, true);
  assert.equal(root.activeElement, shortcut);
  assert.equal(root.querySelectorAll('#measure-signal button').length, 1);
  shortcut.click();
  assert.equal(root.activeElement.dataset.currentSignal, 'HA signal 1');
  root.activeElement.querySelector('.sensor-back').click();
  assert.equal(root.activeElement, shortcut);
  assert.equal(requests.length, 3);
});

test('Back reveals the original measurement if a second sensor disappears during review', async t => {
  const timers = controlTimers(t);
  const rows = [signalPair(1, -64, -77), signalPair(2, -61, -70)];
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  await tick();
  const shortcut = root.querySelector('#measure-signal button');
  shortcut.click();
  const back = root.activeElement.querySelector('.sensor-back');
  back.focus();
  rows.pop();
  await timers.advance(1);
  assert.equal(root.activeElement, back);
  assert.equal(shortcut.closest('details').open, false);
  back.click();
  assert.equal(shortcut.closest('details').open, true);
  assert.equal(root.activeElement, shortcut);
});

test('Back names Overview after another sensor takes over the Measurements shortcut', async t => {
  const timers = controlTimers(t);
  const gap = sensorGap(1, 'unknown');
  const rows = [gap, signalPair(2, -60, -65)];
  const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
  const shortcut = () => root.querySelector('#measure-signal button');
  await tick();
  const original = shortcut();
  original.click();
  const report = root.activeElement;
  assert.equal(report.dataset.currentSignal, 'HA signal 2');
  const back = report.querySelector('.sensor-back');
  assert.equal(back.textContent, 'Back to measurements');
  back.focus();
  rows[0] = signalPair(1, -60, -65);
  await timers.advance(1);
  assert.equal(original.isConnected, false);
  assert.equal(root.activeElement, back);
  assert.equal(back.textContent, 'Back to overview');
  assert.match(shortcut().getAttribute('aria-label'), /HA signal 1/);
  rows[0] = gap;
  await timers.advance(1);
  assert.match(shortcut().getAttribute('aria-label'), /HA signal 2/);
  assert.notEqual(shortcut(), original);
  assert.equal(root.activeElement, back);
  assert.equal(back.textContent, 'Back to overview');
  back.click();
  original.click();
  assert.equal(root.activeElement, root.getElementById('go-sources'));
  assert.equal(root.getElementById('page-sources').hidden, true);
  shortcut().click();
  assert.equal(root.activeElement.dataset.currentSignal, 'HA signal 2');
  assert.equal(root.activeElement.querySelector('.sensor-back').textContent, 'Back to measurements');
  assert.equal(requests.length, 3);
});

test('an unchanged sensor poll writes nothing to the eight readings, including collapsed rows', async t => {
  const timers = controlTimers(t);
  const rows = [1, 2, 3, 4, 5, 6, 7, 8].map(i => i % 2 ? signalPair(i, -61, -80) : dbReport(i, 12, 8));
  const { root } = mount(t, () => ({ ...empty, receiver_paths: pathView(...structuredClone(rows)) }));
  await tick();
  const list = root.getElementById('sensor-readings');
  assert.equal(list.childElementCount, 8);
  const changes = watchList(t, list);
  await timers.advance(1);
  assert.equal(changes().length, 0);
  const first = list.firstElementChild, second = first.nextElementSibling;
  rows[7] = signalPair(8, -122, -123);
  await timers.advance(1);
  assert.equal(first.querySelector('meter').min, -130);
  assert.equal(first.querySelector('.sensor-prior').style.getPropertyValue('--position'), 50 * 100 / 130 + '%');
  assert.ok(list.lastElementChild.hidden);
  assert.equal(list.lastElementChild.querySelector('meter').value, -122);
  assert.ok(changes().every(record => !second.contains(record.target)));
});

test('advancing ages and losing a comparison update the spoken and visible reading together', async t => {
  const timers = controlTimers(t);
  const rows = [signalPair(1, -60, -65, 119), dbReport(2, 8, 6)];
  let at = empty.at;
  const { root } = mount(t, () => ({ ...empty, at, receiver_paths: pathView(...rows) }));
  await tick();
  const list = root.getElementById('sensor-readings');
  const button = list.querySelector('button'), meter = list.querySelector('meter');
  button.focus();
  assert.match(button.getAttribute('aria-label'), /7 s ago, 5 dB higher/);
  assert.ok(list.querySelector('.sensor-prior'));
  at++;
  rows[1] = dbReport(2, 0);
  await timers.advance(1);
  assert.equal(root.activeElement, button);
  assert.match(button.getAttribute('aria-label'), /-60 dBm, 8 s ago$/);
  assert.equal(meter.getAttribute('aria-valuetext'), '-60 dBm, 8 s ago');
  assert.equal(list.querySelector('.muted').textContent, '8 s ago');
  assert.equal(list.querySelector('.sensor-prior, .sensor-difference'), null);
  assert.equal(list.querySelector('.sensor-reference').textContent, '');
  assert.equal(list.lastElementChild.querySelector('.bar-detail').textContent, '0 dB');
});

for (const quiet of [false, true]) {
  test((quiet ? 'quiet' : 'reporting') + ' sensors keep their shortcuts when a neighbor leaves and returns', async t => {
    const timers = controlTimers(t);
    const rows = [1, 2, 3].map(i => quiet ? { ...sensorGap(i, 'unknown'), selected: true } : signalPair(i, -61, -80));
    const { root, requests } = mount(t, () => ({ ...empty, receiver_paths: pathView(...rows) }));
    await tick();
    const list = root.getElementById(quiet ? 'sensor-outages' : 'sensor-readings');
    const button = list.querySelector('[data-sensor="HA signal 2"]');
    button.focus();
    const changes = watchList(t, list);
    const removed = rows.shift();
    await timers.advance(1);
    assert.equal(root.activeElement, button);
    assert.equal(list.firstElementChild.querySelector('button'), button);
    const removals = changes().flatMap(record => [...record.removedNodes]);
    assert.equal(removals.filter(node => node.contains(button)).length, 0);
    button.click();
    const back = root.querySelector('.sensor-back');
    back.focus();
    rows.unshift(removed);
    await timers.advance(1);
    assert.equal(root.activeElement, root.querySelector('.sensor-back'));
    root.activeElement.click();
    assert.equal(root.activeElement, button);
    assert.equal(list.children[1].querySelector('button'), button);
    assert.equal(requests.length, 3);
  });
}
