// Input comes only from the isolated Marketplace fixture. Keep the actual
// WebSocket responses intact, including their snapshot scope and timestamps.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { controlTimers, mount, tick } from './panel/harness.mjs';

test('the installed panel follows the first signal through a gap and back to Overview', async t => {
  const { panel_sha256, frames } = JSON.parse(readFileSync(0, 'utf8'));
  const file = new URL('../custom_components/spectrum_observatory/panel.js', import.meta.url);
  assert.equal(createHash('sha256').update(readFileSync(file)).digest('hex'), panel_sha256);
  assert.deepEqual(frames.map(frame => frame.view), ['summary', 'summary', 'summary']);

  const timers = controlTimers(t);
  let index = 0;
  const { root, requests } = mount(t, () => frames[index++]);
  const get = id => root.getElementById(id);
  const meter = () => get('sensor-readings').querySelector('meter');
  const report = () => {
    const visible = [...get('coverage-rows').children].filter(row => !row.hidden);
    assert.equal(visible.length, 1);
    assert.equal(visible[0].cells[0].firstChild.textContent, 'HA signal 1');
    return visible[0].cells;
  };
  await tick();
  assert.equal(get('page-overview').hidden, false);
  assert.equal(meter().value, -64);
  const link = get('sensor-count-link');
  assert.equal(link.hidden, false);
  link.click();
  assert.equal(root.activeElement, get('coverage-title'));
  assert.match(report()[1].textContent, /-64 dBm/);
  assert.equal(report()[2].textContent, 'Reported');

  await timers.advance(1);
  assert.equal(meter(), null);
  assert.doesNotMatch(report()[1].textContent, /dBm/);
  assert.match(report()[2].textContent, /Sensor unavailable/);
  assert.match(report()[3].textContent, /Last valid report/);

  await timers.advance(1);
  assert.match(report()[1].textContent, /-55 dBm/);
  assert.match(get('coverage-rows').textContent, /Reporting again/);
  assert.doesNotMatch(get('coverage-rows').textContent, /-64 dBm|Previous/);
  assert.equal(root.activeElement, get('coverage-title'));
  get('coverage-title').nextElementSibling.click();
  assert.equal(get('page-overview').hidden, false);
  assert.equal(root.activeElement, link);
  assert.equal(meter().value, -55);
  assert.deepEqual(requests, Array(3).fill({ type: 'spectrum_observatory/snapshot', view: 'summary' }));
  console.log('PASS: installed panel showed signal loss and recovery without a false comparison');
});
