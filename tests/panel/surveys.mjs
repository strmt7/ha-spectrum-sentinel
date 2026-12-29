import assert from 'node:assert/strict';
import { test } from 'node:test';
import { adminViewer, empty } from './fixtures.mjs';
import { controlTimers, dom, mount, tick, trackChartFocus } from './harness.mjs';

async function changingSurvey(t) {
  const timers = controlTimers(t);
  const sweep = { id: 'outside', backend: 'sigmf', unit: 'dBFS', low_hz: 90e6, high_hz: 100e6,
    covered_hz: 6e6, bands_hz: [[90e6, 94e6], [98e6, 100e6]],
    segments: [[90e6, 94e6, empty.at, [-70, -51, -65, -62]], [91e6, 93e6, empty.at, [-40, -60]],
      [98e6, 100e6, empty.at, [-73, -55]]] };
  const { root, requests } = mount(t, () => ({ ...empty, sweep,
    sweep_sources: [{ id: sweep.id, state: 'fresh' }] }), {}, false, 'surveys');
  await tick();
  const get = name => root.getElementById('sweep-' + name);
  const slider = get('bin');
  const move = index => {
    slider.value = String(index);
    slider.dispatchEvent(new dom.window.Event('input'));
  };
  const insert = () => {
    sweep.low_hz = 80e6;
    sweep.covered_hz += 2e6;
    sweep.bands_hz.unshift([80e6, 82e6]);
    sweep.segments.unshift([80e6, 82e6, empty.at, [-30, -73]]);
  };
  const check = (index, pattern) => {
    assert.equal(slider.value, String(index));
    assert.match(get('reading').textContent, pattern);
    assert.equal(slider.getAttribute('aria-valuetext'), get('reading').textContent);
    assert.equal(get('chart').querySelector('.cursor').getAttribute('x1'),
      get('chart').querySelector('.trend-point').getAttribute('cx'));
  };
  move(1);
  check(1, /91.5 MHz · -51 dBFS.*Segment 1 of 3/);
  return { root, sweep, get, slider, move, insert, check, requests, refresh: () => timers.advance(1) };
}

test('survey refresh keeps an exact segment and gap when another range precedes them', async t => {
  const { get, insert, sweep, check, refresh, requests } = await changingSurvey(t);
  get('gap-next').click();
  insert();
  sweep.segments[1][3][1] = -47;
  await refresh();
  check(3, /91.5 MHz · -47 dBFS.*Segment 2 of 4/);
  assert.match(get('gap-key').textContent, /Gap 2 of 2 94–98 MHz Cursor unchanged/);
  assert.equal(get('gap-next').textContent, 'Clear gap');
  assert.ok(get('chart').querySelector('.gap-marker'));
  sweep.segments.at(-1)[0] = sweep.bands_hz.at(-1)[0] = 97e6;
  sweep.covered_hz += 1e6;
  await refresh();
  check(3, /91.5 MHz · -47 dBFS/);
  assert.equal(get('chart').querySelector('.gap-marker'), null);
  assert.equal(get('gap-next').textContent, 'Show gap');
  assert.equal(requests.length, 3);
});

for (const name of ['peak', 'gap-next', 'isolate']) {
  test('a retargeted touch cannot activate a replacement survey button: ' + name, async t => {
    const { get, sweep, insert, refresh, check } = await changingSurvey(t);
    const down = () => (get(name).firstElementChild ?? get(name)).dispatchEvent(
      new dom.window.PointerEvent('pointerdown', { bubbles: true, pointerType: 'touch', pointerId: 7, isPrimary: true }));
    const click = () => get(name).dispatchEvent(
      new dom.window.MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 }));
    down();
    insert();
    if (name === 'isolate') sweep.segments[1][3] = [-90, -60];
    await refresh();
    assert.equal(click(), false);
    assert.equal(get('chart').querySelector('.gap-marker'), null);
    assert.equal(get('isolate').textContent, 'Isolate segment');
    if (name !== 'isolate') check(3, /91.5 MHz · -51 dBFS/);
    down();
    assert.equal(click(), true);
    if (name === 'peak') check(0, /80.5 MHz · -30 dBFS/);
    if (name === 'gap-next') assert.match(get('gap-key').textContent, /82–90 MHz/);
    if (name === 'isolate') assert.equal(get('isolate').textContent, 'Show all segments');
  });
}

test('survey touch cancellation leaves keyboard input and later touches available', async t => {
  const { get, sweep, insert, refresh, check } = await changingSurvey(t);
  const touch = type => get('peak').dispatchEvent(new dom.window.PointerEvent(type,
    { bubbles: true, pointerType: 'touch', pointerId: 7, isPrimary: true }));
  touch('pointerdown');
  insert();
  await refresh();
  get('peak').click();
  check(0, /80.5 MHz · -30 dBFS/);
  get('back').click();
  touch('pointerdown');
  touch('pointercancel');
  sweep.segments[0][3][0] = -24;
  await refresh();
  touch('pointerdown');
  assert.ok(get('peak').dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 })));
  check(0, /80.5 MHz · -24 dBFS/);
});

test('a held Show gap cannot land on a new first gap after a refresh', async t => {
  const { root, get, slider, insert, refresh, check } = await changingSurvey(t);
  const show = get('gap-next');
  show.focus();
  insert();
  await refresh();
  show.click();
  assert.equal(get('chart').querySelector('.gap-marker'), null);
  assert.equal(show.onclick, null);
  assert.equal(root.activeElement, slider);
  check(3, /91.5 MHz · -51 dBFS/);
  get('gap-next').click();
  assert.match(get('gap-key').textContent, /82–90 MHz/);
});

test('a held Next gap keeps the marked gap if only its destination changes', async t => {
  const { root, get, slider, insert, sweep, refresh } = await changingSurvey(t);
  insert();
  await refresh();
  const next = get('gap-next');
  next.focus();
  next.click();
  assert.equal(next.textContent, 'Next gap');
  sweep.segments.at(-1)[0] = sweep.bands_hz.at(-1)[0] = 97e6;
  sweep.covered_hz += 1e6;
  await refresh();
  next.click();
  assert.match(get('gap-key').textContent, /82–90 MHz/);
  assert.equal(root.activeElement, slider);
  get('gap-next').click();
  assert.match(get('gap-key').textContent, /94–97 MHz/);
});

test('segment isolation keeps focus on a renumbered grid and cancels a press on a replacement', async t => {
  const { root, get, slider, insert, sweep, refresh, check } = await changingSurvey(t);
  const isolate = get('isolate');
  isolate.focus();
  insert();
  await refresh();
  assert.equal(root.activeElement, isolate);
  assert.equal(get('isolate'), isolate);
  sweep.segments[1][3] = [-90, -60];
  await refresh();
  isolate.click();
  assert.equal(get('isolate').textContent, 'Isolate segment');
  assert.equal(isolate.onclick, null);
  assert.equal(root.activeElement, slider);
  check(0, /80.5 MHz · -30 dBFS/);
  get('isolate').click();
  assert.equal(get('coverage').textContent, 'Segment 1 of 4');
});

test('survey isolation follows the original grid, never an overlapping bin with the same time and center', async t => {
  const { get, insert, sweep, check, refresh } = await changingSurvey(t);
  get('isolate').click();
  insert();
  await refresh();
  check(1, /91.5 MHz · -51 dBFS.*Segment 2 of 4/);
  assert.equal(get('coverage').textContent, 'Segment 2 of 4');
  assert.equal(get('bins').textContent, '4');
  get('isolate').click();
  check(3, /91.5 MHz · -51 dBFS/);
  sweep.segments[1][3] = [-90, -60];
  await refresh();
  check(0, /80.5 MHz · -30 dBFS/);
});

test('survey range selection follows both edges and discards a removed range', async t => {
  const { get, insert, sweep, check, move, refresh } = await changingSurvey(t);
  const band = get('band');
  band.value = '1';
  band.dispatchEvent(new dom.window.Event('change'));
  move(0);
  insert();
  await refresh();
  assert.equal(band.value, '2');
  assert.equal(band.nextElementSibling.textContent, '98 MHz – 100 MHz');
  check(0, /98.5 MHz · -73 dBFS/);
  sweep.segments.at(-1)[0] = sweep.bands_hz.at(-1)[0] = 97e6;
  sweep.covered_hz += 1e6;
  await refresh();
  assert.equal(band.value, '');
  check(0, /80.5 MHz · -30 dBFS/);
});

for (const [field, replacement] of [['id', 'outside-2'], ['backend', 'external'], ['unit', 'dBm']]) {
  test('survey resets the selected range and isolation on a change of ' + field, async t => {
    const { get, sweep, check, refresh, move } = await changingSurvey(t);
    const band = get('band');
    band.value = '0';
    band.dispatchEvent(new dom.window.Event('change'));
    move(1);
    get('isolate').click();
    sweep[field] = replacement;
    await refresh();
    assert.equal(band.value, '');
    assert.equal(get('isolate').textContent, 'Isolate segment');
    check(2, /91.5 MHz · -40 .*Segment 2 of 3/);
  });
}

test('partial surveys clear the trace but keep the receiver list until recovery', async t => {
  const { get, sweep, check, refresh } = await changingSurvey(t);
  const original = sweep.segments;
  for (const segments of [[], original.slice(0, 2), [original[1], original[0], original[2]],
    [...original.slice(0, 2), [98e6, 100e6, empty.at, []]]]) {
    sweep.segments = segments;
    await refresh();
    assert.ok(get('body').hidden);
    assert.equal(get('empty').textContent, 'Waiting for the next survey update.');
    assert.equal(get('source').options.length, 2);
    assert.equal(get('chart').childElementCount, 0);
    assert.equal(get('reading').textContent, '');
    assert.equal(get('peak').onclick, null);
  }
  sweep.segments = original;
  await refresh();
  check(2, /91.5 MHz · -40 dBFS/);
});

test('a change outside both survey endpoints retires Back but preserves the selected bin', async t => {
  const { get, sweep, check, refresh } = await changingSurvey(t);
  get('peak').click();
  assert.equal(get('back').hidden, false);
  sweep.segments[2][3].push(-57);
  await refresh();
  check(2, /91.5 MHz · -40 dBFS/);
  assert.ok(get('back').hidden);
});

test('survey peak keeps focus through a power change but retires a press on a different bin', async t => {
  const { get, slider, root, sweep, check, refresh, requests } = await changingSurvey(t);
  const button = get('peak');
  button.focus();
  sweep.segments[1][3][0] = -38;
  await refresh();
  assert.equal(get('peak'), button);
  assert.equal(root.activeElement, button);
  assert.equal(button.textContent, '-38 dBFS at 91.5 MHz');
  get('gap-next').click();
  sweep.segments[2][3][1] = -30;
  await refresh();
  button.click();
  assert.equal(button.isConnected, false);
  assert.equal(button.onclick, null);
  assert.equal(root.activeElement, slider);
  assert.ok(get('chart').querySelector('.gap-marker'));
  check(1, /91.5 MHz · -51 dBFS/);
  get('peak').click();
  check(7, /99.5 MHz · -30 dBFS/);
  get('back').click();
  check(1, /91.5 MHz · -51 dBFS/);
  assert.equal(requests.length, 3);
});

test('equal survey peak labels cannot redirect a press to a different segment', async t => {
  const { get, sweep, check, move, refresh } = await changingSurvey(t);
  move(0);
  const old = get('peak');
  const label = old.textContent;
  sweep.segments[0][3][1] = -40;
  await refresh();
  assert.equal(get('peak').textContent, label);
  old.click();
  check(0, /90.5 MHz · -70 dBFS/);
  assert.ok(get('back').hidden);
  get('peak').click();
  check(1, /91.5 MHz · -40 dBFS.*Segment 1 of 3/);
});

test('survey refresh ignores unconfirmed slider changes, including before a peak jump', async t => {
  const { get, slider, check, refresh } = await changingSurvey(t);
  slider.value = '0';
  await refresh();
  check(1, /91.5 MHz · -51 dBFS/);
  slider.value = '0';
  get('peak').click();
  check(2, /91.5 MHz · -40 dBFS/);
  get('back').click();
  check(1, /91.5 MHz · -51 dBFS/);
});

for (const action of ['bin', 'isolate', 'gap-next', 'peak', 'back', 'chart']) {
  test('survey rejects a delayed action after sleep and recovers the reading: ' + action, async t => {
    let now = 0;
    t.mock.method(performance, 'now', () => now);
    const { get, root, slider, move, check, refresh, requests } = await changingSurvey(t);
    if (action === 'back') get('peak').click();
    slider.focus();
    const control = get(action);
    now += 8001;
    if (action === 'bin') move(5);
    else if (action === 'chart') {
      control.getScreenCTM = () => ({ inverse: () => ({}) });
      control.createSVGPoint = () => ({ matrixTransform() { return this; } });
      control.dispatchEvent(new dom.window.MouseEvent('click', { clientX: 100, clientY: 48 }));
    } else control.click();
    assert.ok(root.getElementById('readings').hidden);
    assert.equal(requests.length, 1);
    await refresh();
    assert.ok(!root.getElementById('readings').hidden);
    assert.equal(get('chart').querySelector('.gap-marker'), null);
    assert.equal(get('bins').textContent, '8');
    if (action === 'back') {
      check(2, /91.5 MHz · -40 dBFS/);
      get('back').click();
    }
    check(1, /91.5 MHz · -51 dBFS/);
  });
}

test('gap inspection cycles across unmeasured ranges without shifting the survey reading', async t => {
  const timers = controlTimers(t);
  const bands = [[90e6, 91e6], [92e6, 94e6], [97e6, 100e6]];
  const sweep = { id: 'rx', backend: 'sigmf', unit: 'dBFS', low_hz: 90e6, high_hz: 100e6,
    covered_hz: 6e6, bands_hz: bands, segments: bands.map(([a, b]) => [a, b, empty.at, [-65]]) };
  const { root, requests } = mount(t, () => ({ ...empty, sweep }), {}, false, 'surveys');
  await tick();
  const get = id => root.getElementById('sweep-' + id);
  const next = get('gap-next');
  const marker = () => get('chart').querySelector('.gap-marker');
  const reading = get('reading').textContent;
  next.focus();
  next.click();
  const width = Number(marker().getAttribute('width'));
  assert.ok(width > 0);
  assert.match(get('gap-key').textContent, /Gap 1 of 2 91–92 MHz/);
  assert.equal(next.textContent, 'Next gap');
  next.click();
  assert.match(get('gap-key').textContent, /94–97 MHz/);
  assert.ok(Math.abs(Number(marker().getAttribute('width')) - 3 * width) < .001);
  assert.equal(next.textContent, 'Clear gap');
  assert.equal(get('reading').textContent, reading);
  assert.equal(requests.length, 1);
  await timers.advance(1);
  assert.equal(root.activeElement, next);
  assert.match(get('gap-key').textContent, /94–97 MHz/);
  next.click();
  assert.equal(marker(), null);
  assert.equal(next.textContent, 'Show gap');
  next.click();
  sweep.bands_hz = [[90e6, 100e6]];
  sweep.segments = [[90e6, 100e6, empty.at, [-72]]];
  sweep.covered_hz = 10e6;
  await timers.advance(1);
  assert.equal(root.activeElement, get('bin'));
  assert.equal(marker(), null);
  assert.equal(next.onclick, null);
  assert.ok(get('gaps').hidden);
});

test('survey picks use measured widths, preserve the cursor in gaps and clear on source loss', async t => {
  const timers = controlTimers(t);
  let sweep = { id: 'rx', backend: 'sigmf', unit: 'dBFS', low_hz: 90e6, high_hz: 100e6,
    covered_hz: 7e6, bands_hz: [[90e6, 95e6], [98e6, 100e6]],
    segments: [[90e6, 94e6, empty.at, [-46]], [94e6, 95e6, empty.at, [-62, -64]],
      [98e6, 100e6, empty.at, [-73, -55]]] };
  const { root, requests } = mount(t, () => ({ ...empty, sweep }), {}, false, 'surveys');
  await tick();
  const get = id => root.getElementById('sweep-' + id);
  const chart = get('chart'), slider = get('bin'), hint = get('gap-key');
  const checkScrolls = trackChartFocus(slider);
  chart.getScreenCTM = () => ({ inverse: () => ({}) });
  chart.createSVGPoint = () => ({ matrixTransform() { return this; } });
  const click = x => chart.dispatchEvent(new dom.window.MouseEvent('click', { clientX: x, clientY: 48 }));
  click(747);
  assert.equal(slider.value, '4');
  click(320); // About 93.93 MHz, closer to the next center but still inside the wide bin.
  assert.match(slider.getAttribute('aria-valuetext'), /92 MHz.*-46 dBFS.*4 MHz wide/);
  assert.equal(root.activeElement, slider);
  click(326);
  assert.match(get('reading').textContent, /94.25 MHz.*-62 dBFS/);
  const before = get('reading').textContent;
  click(501);
  assert.match(hint.textContent, /95–98 MHz.*Cursor unchanged/);
  checkScrolls('nearest', 'nearest', 'nearest'); // a gap does not move focus
  assert.equal(get('reading').textContent, before);
  assert.equal(requests.length, 1);
  await timers.advance(1);
  assert.match(hint.textContent, /95–98 MHz/);
  slider.value = '2';
  slider.dispatchEvent(new dom.window.Event('input'));
  assert.match(hint.textContent, /Stripes/);
  click(501);
  get('band').value = '0';
  get('band').dispatchEvent(new dom.window.Event('change'));
  assert.ok(get('gaps').hidden);
  assert.equal(hint.textContent, '');
  click(747);
  assert.match(get('reading').textContent, /94.75 MHz.*-64 dBFS/);
  sweep = null;
  await timers.advance(1);
  assert.equal(chart.onclick, null);
  assert.ok(get('guide').hidden);
  assert.equal(get('guide').textContent, '');
  assert.equal(chart.childElementCount, 0);
  assert.equal(get('reading').textContent, '');
});

test('draws only measured sweep intervals and can zoom to a band', async t => {
  const overview = { id: 'wideband', state: 'fresh', backend: 'rtl_power', unit: 'dB relative', first_at: empty.at - 3, measured_at: empty.at, low_hz: 90e6, high_hz: 112e6, span_hz: 22e6, covered_hz: 4e6, band_count: 2, bin_count: 4 };
  const survey = { ...overview, peak_db: -60, peak_hz: 111.5e6, bands_hz: [[90e6, 92e6], [110e6, 112e6]], segments: [[90e6, 92e6, empty.at - 3, [-82, -76]], [110e6, 112e6, empty.at, [-70, -60]]] };
  const { dom, root } = mount(t, () => ({ ...empty, feed_enabled: true, sweep_sources: [overview], sweep: survey }), {}, false, 'surveys');
  await tick();
  assert.equal(root.querySelector('#sweep-body').hidden, false);
  assert.match(root.querySelector('#sweep-width').textContent, /4 MHz/);
  assert.equal(root.querySelector('#sweep-reading strong')?.textContent, '111.5 MHz');
  assert.equal(root.getElementById('sweep-reading').textContent, root.getElementById('sweep-bin').getAttribute('aria-valuetext'));
  const trace = () => root.querySelector('#sweep-chart .sweep-trace').getAttribute('d');
  assert.equal((trace().match(/M/g) ?? []).length, 2);
  const select = root.querySelector('#sweep-band');
  assert.equal(select.nextElementSibling.textContent, 'All measured ranges');
  select.value = '1';
  select.selectedOptions[0].disabled = true;
  select.dispatchEvent(new dom.window.Event('change'));
  assert.equal(select.value, '');
  assert.equal((trace().match(/M/g) ?? []).length, 2);
  select.options[2].disabled = false;
  select.value = '1';
  select.dispatchEvent(new dom.window.Event('change'));
  assert.equal(select.nextElementSibling.textContent, select.selectedOptions[0].textContent);
  assert.match(select.nextElementSibling.textContent, /110 MHz.*112 MHz/);
  assert.equal((trace().match(/M/g) ?? []).length, 1);
  assert.equal(root.querySelector('#signal-status').textContent, '1 receiver has a recent survey');
  assert.match(root.querySelector('#page-surveys').textContent, /Recorded surveys don’t trigger live alerts/);
});

test('peak and return preserve both ends of a full 4096-bin survey without rebuilding the trace', async t => {
  const values = Array(4096).fill(-100);
  values[4095] = -21;
  const start = 6e9, end = start + 8192;
  const survey = { id: 'rx', backend: 'external', unit: 'dBm', low_hz: start, high_hz: end,
    covered_hz: end - start, bands_hz: [[start, end]], segments: [[start, end, empty.at, values]] };
  const { root, requests } = mount(t, () => ({ ...empty, sweep: survey }), {}, false, 'surveys');
  await tick();
  const get = name => root.getElementById('sweep-' + name);
  const trace = get('chart').querySelector('.sweep-trace');
  get('bin').value = '0';
  get('bin').dispatchEvent(new dom.window.Event('input'));
  get('peak').click();
  assert.equal(get('bin').value, '4095');
  assert.match(get('reading').textContent, /6,000\.008191 MHz · -21 dBm · 2 Hz wide/);
  get('back').click();
  assert.equal(get('bin').value, '0');
  assert.match(get('reading').textContent, /6,000\.000001 MHz · -100 dBm · 2 Hz wide/);
  assert.equal(get('chart').querySelector('.sweep-trace'), trace);
  assert.equal(requests.length, 1);
});

test('survey peak jumps to the exact overlapping reading and returns without fetching data', async t => {
  const timers = controlTimers(t);
  const a = [90e6, 94e6, empty.at - 5, [-70, -51, -65, -62]];
  const b = [91e6, 93e6, empty.at, [-40, -60]];
  const survey = { id: 'rx', backend: 'sigmf', unit: 'dBFS', low_hz: 90e6, high_hz: 94e6,
    covered_hz: 4e6, bands_hz: [[90e6, 94e6]], segments: [a, b] };
  const { root, requests, setViewer } = mount(t, () => ({ ...empty, sweep: survey }), {}, false, 'surveys');
  await tick();
  const get = name => root.getElementById('sweep-' + name);
  const slider = get('bin'), peak = get('peak'), back = get('back');
  const move = i => {
    slider.value = String(i);
    slider.dispatchEvent(new dom.window.Event('input'));
  };
  assert.equal(peak.tagName, 'BUTTON');
  assert.equal(peak.textContent, '-40 dBFS at 91.5 MHz');
  assert.ok(peak.getAttribute('aria-label').startsWith(peak.textContent));
  assert.ok(back.hidden);
  peak.click();
  assert.ok(back.hidden);
  move(1);
  const before = slider.getAttribute('aria-valuetext');
  assert.match(before, /91.5 MHz · -51 dBFS.*Segment 1 of 2/);
  const trace = get('chart').querySelector('.sweep-trace');
  peak.focus();
  peak.click();
  assert.equal(root.activeElement, slider);
  assert.match(get('reading').textContent, /91.5 MHz · -40 dBFS.*Segment 2 of 2/);
  assert.equal(slider.value, '2');
  assert.equal(back.hidden, false);
  assert.equal(back.textContent, 'Back to 91.5 MHz in segment 1');
  assert.deepEqual([...back.children].map(part => part.textContent), ['Back to 91.5 MHz', 'in segment 1']);
  assert.deepEqual([...get('segment').children].map(part => part.textContent), ['Selected segment', '91 MHz – 93 MHz']);
  assert.equal(get('chart').querySelector('.sweep-trace'), trace);
  assert.equal(requests.length, 1);
  back.focus();
  await timers.advance(1);
  setViewer(adminViewer, true, { locale: { number_format: 'decimal_comma' } });
  assert.equal(root.activeElement, back);
  assert.match(back.textContent, /91,5 MHz/);
  peak.click();
  assert.ok(!back.hidden);
  back.focus();
  back.click();
  assert.equal(root.activeElement, slider);
  assert.equal(slider.value, '1');
  assert.match(get('reading').textContent, /91,5 MHz · -51 dBFS.*Segment 1 of 2/);
  assert.ok(back.hidden);
  assert.equal(requests.length, 2);
  peak.click();
  move(3);
  assert.ok(back.hidden);
  back.click();
  assert.equal(slider.value, '3');
  get('isolate').click();
  assert.equal(peak.isConnected, false);
  assert.equal(get('peak').textContent, '-51 dBFS at 91,5 MHz');
  get('peak').click();
  assert.equal(slider.value, '1');
  assert.match(get('reading').textContent, /Segment 1 of 2/);
  assert.ok(!back.hidden);
  get('isolate').click();
  assert.ok(back.hidden);
  get('peak').click();
  assert.ok(!back.hidden);
  back.focus();
  a[2]++;
  await timers.advance(1);
  assert.ok(back.hidden);
  assert.equal(root.activeElement, slider);
  assert.equal(back.textContent, '');
  assert.equal(get('reading').textContent, slider.getAttribute('aria-valuetext'));
});

test('survey peak follows the visible range, clears gap outlines and drops obsolete return points', async t => {
  const timers = controlTimers(t);
  const survey = { id: 'outside', state: 'fresh', backend: 'external', unit: 'dBm', low_hz: 90e6, high_hz: 112e6,
    covered_hz: 4e6, bands_hz: [[90e6, 92e6], [110e6, 112e6]],
    segments: [[90e6, 92e6, empty.at - 2, [-80, -70]], [110e6, 112e6, empty.at, [-52, -52]]] };
  const { root, requests } = mount(t, () => ({ ...empty, sweep_sources: [survey], sweep: survey }), {}, false, 'surveys');
  await tick();
  const get = name => root.getElementById('sweep-' + name);
  const slider = get('bin'), peak = get('peak'), back = get('back');
  const jump = () => {
    slider.value = '0';
    slider.dispatchEvent(new dom.window.Event('input'));
    get('peak').click();
  };
  get('gap-next').click();
  assert.ok(get('chart').querySelector('.gap-marker'));
  peak.click();
  assert.equal(get('chart').querySelector('.gap-marker'), null);
  assert.ok(back.hidden);
  jump();
  assert.equal(slider.value, '2'); // First maximum in segment order, including ties.
  assert.equal(back.textContent, 'Back to 90.5 MHz');
  get('band').value = '0';
  get('band').dispatchEvent(new dom.window.Event('change'));
  assert.ok(back.hidden);
  assert.equal(peak.isConnected, false);
  assert.equal(get('peak').textContent, '-70 dBm at 91.5 MHz');
  jump();
  assert.equal(slider.value, '1');
  assert.equal(requests.length, 1);
  survey.segments[0][3][0] = -60;
  await timers.advance(1);
  assert.ok(back.hidden);
  assert.equal(slider.value, '1');
  const updated = get('peak');
  updated.click();
  assert.equal(slider.value, '0');
  assert.equal(back.textContent, 'Back to 91.5 MHz');
  survey.segments[0][3][0] = -61;
  await timers.advance(1);
  assert.ok(back.hidden);
  slider.value = '1';
  slider.dispatchEvent(new dom.window.Event('input'));
  assert.equal(get('peak'), updated);
  updated.click();
  assert.ok(!back.hidden);
  survey.state = 'stale';
  back.focus();
  await timers.advance(1);
  assert.equal(root.activeElement, get('source'));
  assert.ok(back.hidden && get('body').hidden);
  assert.equal(back.textContent, '');
  assert.equal(updated.textContent, '');
  assert.equal(updated.getAttribute('aria-label'), null);
  assert.equal(updated.onclick, null);
  assert.equal(back.onclick, null);
  assert.equal(slider.getAttribute('aria-valuetext'), null);
  survey.state = 'fresh';
  await timers.advance(1);
  assert.equal(updated.isConnected, false);
  assert.equal(updated.onclick, null);
  assert.notEqual(get('peak').textContent, '');
});

test('overlapping survey segments retain the exact bin through isolation, polling and return', async t => {
  const timers = controlTimers(t);
  const a = [90e6, 94e6, empty.at - 5, [-70, -51, -65, -62]];
  const b = [91e6, 93e6, empty.at, [-40, -60]];
  const survey = { id: 'rx', backend: 'sigmf', unit: 'dBFS', low_hz: 90e6, high_hz: 94e6,
    covered_hz: 4e6, bands_hz: [[90e6, 94e6]], segments: [a, b] };
  const { root, requests } = mount(t, () => ({ ...empty, sweep: survey }), {}, false, 'surveys');
  await tick();
  const get = id => root.getElementById('sweep-' + id);
  const text = id => get(id).textContent;
  const slider = get('bin');
  const move = i => {
    slider.value = String(i);
    slider.dispatchEvent(new dom.window.Event('input'));
  };
  const button = get('isolate');
  const chart = get('chart');
  chart.getScreenCTM = () => ({ inverse: () => ({}) });
  chart.createSVGPoint = () => ({ matrixTransform() { return this; } });
  const pick = clientY => chart.dispatchEvent(new dom.window.MouseEvent('click', { clientX: 308, clientY }));
  assert.equal(get('overlap').hidden, false);
  assert.match(text('guide'), /overlap/);
  pick(71);
  assert.match(text('reading'), /91.5 MHz · -51 dBFS.*Segment 1 of 2/);
  pick(30);
  assert.match(text('reading'), /91.5 MHz · -40 dBFS.*Segment 2 of 2/);
  assert.match(text('reading'), /91.5 MHz · -40 dBFS.*Segment 2 of 2/);
  move(1);
  assert.match(text('reading'), /91.5 MHz · -51 dBFS.*Segment 1 of 2/);
  assert.match(text('segment'), /90 MHz – 94 MHz/);
  button.focus();
  button.click();
  assert.equal(root.activeElement, button);
  assert.equal(text('bins'), '4');
  assert.equal(text('peak'), '-51 dBFS at 91.5 MHz');
  assert.match(text('time'), /5 s ago/);
  assert.equal(text('coverage'), 'Segment 1 of 2');
  assert.doesNotMatch(text('guide'), /overlap/);
  pick(30);
  assert.match(text('reading'), /91.5 MHz · -51 dBFS.*Segment 1 of 2/);
  button.focus();
  move(2);
  button.click();
  assert.equal(slider.value, '3');
  assert.match(text('reading'), /92.5 MHz · -65 dBFS.*Segment 1 of 2/);
  move(4);
  button.click();
  assert.equal(requests.length, 1);
  assert.equal(text('width'), '2 MHz');
  assert.equal(text('range'), '91 MHz – 93 MHz');
  assert.equal(text('bins'), '2');
  assert.equal(slider.value, '1');
  b[3][1] = -38;
  await timers.advance(1);
  assert.equal(text('peak'), '-38 dBFS at 92.5 MHz');
  assert.equal(slider.value, '1');
  assert.equal(text('isolate'), 'Show all segments');
  b[3] = [-55];
  await timers.advance(1);
  assert.equal(text('bins'), '5');
  assert.equal(text('isolate'), 'Isolate segment');
  assert.match(text('reading'), /91.5 MHz · -51 dBFS/);
  assert.equal(root.activeElement, slider);
  assert.equal(button.onclick, null);
  const replacement = get('isolate');
  replacement.focus();
  assert.equal(root.activeElement, replacement);
  a[1] = 92e6;
  b[0] = 92e6;
  b[1] = 94e6;
  await timers.advance(1);
  assert.ok(get('overlap').hidden);
  assert.equal(text('segment'), '');
  assert.equal(replacement.onclick, null);
  assert.equal(root.activeElement, root.getElementById('tab-surveys'));
});

test('range selection updates the peak, time, coverage and cursor together', async t => {
  const timers = controlTimers(t);
  const overview = { id: 'relay', state: 'fresh', backend: 'rtl_power', unit: 'dB relative', first_at: empty.at - 11, measured_at: empty.at, low_hz: 90e6, high_hz: 112e6, span_hz: 22e6, covered_hz: 6e6, band_count: 2, bin_count: 8 };
  const survey = { ...overview, peak_db: -30, peak_hz: 111.5e6, bands_hz: [[90e6, 94e6], [110e6, 112e6]],
    segments: [[90e6, 94e6, empty.at - 11, [-82, -76]], [91e6, 93e6, empty.at - 8, [-70, -63, -61, -65]], [110e6, 112e6, empty.at, [-70, -30]]] };
  const { dom, root } = mount(t, () => ({ ...empty, feed_enabled: true, sweep_sources: [overview], sweep: survey }), {}, false, 'surveys');
  await tick();
  const el = key => root.querySelector('#sweep-' + key);
  const text = key => el(key).textContent;
  const slider = el('bin');
  const select = value => {
    el('band').value = value;
    el('band').dispatchEvent(new dom.window.Event('change'));
  };
  assert.equal(text('coverage'), '1 gap · 16 MHz unmeasured');
  assert.match(el('chart').getAttribute('aria-label'), /16 MHz unmeasured.*111.5 MHz/);
  assert.ok(el('chart').querySelector('.sweep-gap'));
  assert.equal(slider.max, '7');
  assert.equal(slider.value, '7');
  assert.match(text('resolution'), /500 kHz to 2 MHz/);
  el('isolate').click();
  assert.equal(text('width'), '2 MHz');
  assert.equal(text('coverage'), 'Segment 3 of 3');
  assert.equal(el('chart').querySelector('.sweep-gap'), null);
  el('isolate').click();
  assert.ok(el('chart').querySelector('.sweep-gap'));
  assert.match(text('reading'), /1 MHz wide/);
  assert.equal(slider.getAttribute('aria-describedby'), 'sweep-unit sweep-resolution');
  select('1');
  assert.equal(text('resolution'), '');
  const upperTime = text('time');
  select('');
  const allTime = text('time');
  assert.notEqual(allTime, upperTime);
  select('0');
  assert.equal(text('range'), '90 MHz – 94 MHz');
  assert.equal(text('coverage'), 'Range 1 of 2');
  assert.equal(text('width'), '4 MHz');
  assert.equal(text('span'), '4 MHz');
  assert.equal(text('bins'), '6');
  assert.equal(text('peak'), '-61 dB relative at 92.25 MHz');
  assert.notEqual(text('time'), allTime);
  assert.equal(el('chart').querySelector('.sweep-gap'), null);
  assert.ok(el('gaps').hidden);
  assert.equal(el('gap-key').textContent, '');
  assert.equal(el('gap-next').onclick, null);
  assert.equal(el('chart').querySelector('.gap-marker'), null);
  assert.equal(slider.value, '3');
  assert.equal(slider.max, '5');
  for (const [i, hz] of [91, 91.25, 91.75, 92.25, 92.75, 93].entries()) {
    slider.value = String(i);
    slider.dispatchEvent(new dom.window.Event('input'));
    assert.ok(text('reading').includes(hz + ' MHz'));
    assert.ok(text('reading').includes(i === 0 || i === 5 ? '2 MHz wide' : '500 kHz wide'));
    assert.equal(slider.getAttribute('aria-valuetext'), text('reading'));
  }
  survey.segments[0][3][1] = -49;
  await timers.advance(1);
  assert.equal(slider.value, '5');
  assert.match(text('reading'), /93 MHz · -49 dB/);
  survey.segments[0][3] = [-90, -80, -77, -50];
  await timers.advance(1);
  assert.equal(slider.max, '7');
  assert.equal(slider.value, '7');
  assert.match(text('reading'), /93.5 MHz · -50 dB/);
  select('');
  assert.equal(text('time'), allTime);
  assert.equal(text('width'), '6 MHz');
  assert.equal(slider.value, '9');
  root.querySelector('#tab-overview').click();
  await tick();
  assert.equal(text('reading'), '');
  assert.equal(text('resolution'), '');
  assert.equal(slider.oninput, null);
  assert.equal(slider.getAttribute('aria-valuetext'), null);
});
