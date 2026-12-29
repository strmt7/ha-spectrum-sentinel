import assert from 'node:assert/strict';
import { test } from 'node:test';
import { adminViewer, frame, live } from './fixtures.mjs';
import { controlTimers, dom, mount, stalledPanel, tick, trackChartFocus } from './harness.mjs';

const withPeaks = { ...live, power: { ...frame, peak_hold_db: [-20, -40, -50, -71] } };

for (const change of ['administrator', 'connection', 'role']) {
  test('Peak hold survives reconnect and resets on a change of ' + change, async t => {
    const { root, setViewer, calls, poll } = stalledPanel(t, 'spectrum');
    const get = id => root.getElementById(id);
    const toggle = get('peak-toggle'), bin = get('bin');
    const reply = async () => {
      calls.at(-1).resolve(withPeaks);
      await tick();
    };
    const check = enabled => {
      assert.equal(toggle.checked, enabled);
      assert.equal(!!get('trace').querySelector('.peak-hold'), enabled);
      assert.equal(bin.getAttribute('aria-valuetext'), get('cursor-value').textContent);
      assert.equal(get('cursor-value').textContent.includes('peak -40 dBFS'), enabled);
    };
    await reply();
    check(true);
    toggle.click();
    poll();
    await reply();
    check(false);
    setViewer(adminViewer, false);
    setViewer(adminViewer);
    await reply();
    check(false);
    get('marker-toggle').click();
    poll();
    const old = calls.at(-1);
    if (change === 'administrator') setViewer({ ...adminViewer, id: 'next' });
    if (change === 'connection') setViewer(adminViewer, true, { connection: {} });
    if (change === 'role') {
      setViewer({ ...adminViewer, is_admin: false });
      setViewer(adminViewer);
    }
    assert.ok(toggle.checked);
    assert.equal(bin.max, '0');
    assert.equal(bin.value, '0');
    assert.ok(!bin.hasAttribute('aria-valuetext'));
    assert.equal(get('trace').childElementCount, 0);
    old.resolve(live);
    await tick();
    assert.equal(get('trace').childElementCount, 0);
    await reply();
    check(true);
    assert.equal(get('trace-marker'), null);
    assert.equal(bin.value, '1');
  });
}

test('Peak hold losing its readings keeps keyboard focus at the current frequency', async t => {
  const { root, calls, poll } = stalledPanel(t, 'spectrum');
  const get = id => root.getElementById(id);
  calls[0].resolve(withPeaks);
  await tick();
  const toggle = get('peak-toggle'), bin = get('bin');
  bin.value = '3';
  bin.dispatchEvent(new dom.window.Event('input'));
  toggle.focus();
  poll();
  calls[1].resolve(live);
  await tick();
  assert.ok(get('peak-control').hidden);
  assert.equal(root.activeElement?.id, 'bin');
  assert.equal(bin.value, '3');
  assert.doesNotMatch(bin.getAttribute('aria-valuetext'), /peak/);
  poll();
  calls[2].resolve(withPeaks);
  await tick();
  assert.equal(root.activeElement, bin);
  assert.match(bin.getAttribute('aria-valuetext'), /peak -71 dBFS/);
});

async function pinnedWaterfall(t) {
  const timers = controlTimers(t);
  const [first, latest] = frame.waterfall;
  const power = { ...frame, capture_mode: 'continuous', missing_windows: 2,
    peak_hold_db: [-20, -40, -50, -71],
    waterfall: [first, { ...latest, missing_before: 2 }] };
  const { root, requests } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const report = get('heat-report'), bin = get('bin');
  const change = () => report.dispatchEvent(new dom.window.Event('change'));
  report.value = String(first.at);
  change();
  const value = bin.value;
  const check = () => {
    assert.equal(report.value, String(first.at));
    assert.equal(bin.value, value);
    assert.match(get('heat-reading').textContent, /mean -76 dBFS/);
    assert.match(get('heat-change').textContent, /1 gap since this report/);
    assert.equal(get('heat-latest').disabled, false);
    assert.ok(get('peak-toggle').checked && get('trace').querySelector('.peak-hold'));
  };
  check();
  return { get, report, bin, change, check, requests, refresh: () => timers.advance(1) };
}

test('waterfall redraw and missing choices keep the confirmed report time', async t => {
  const { report, change, check, refresh, get } = await pinnedWaterfall(t);
  report.value = '';
  await refresh();
  check();
  report.selectedIndex = -1;
  change();
  check();
  report.disabled = true;
  report.value = '';
  change();
  report.disabled = false;
  check();
  report.value = '';
  change();
  assert.ok(get('heat-latest').disabled && get('heat-change').hidden);
  assert.match(get('heat-reading').textContent, /mean -42 dBFS/);
});

test('waterfall refresh only moves the cursor after slider input', async t => {
  const { bin, check, refresh, get } = await pinnedWaterfall(t);
  bin.value = '0';
  await refresh();
  check();
  bin.value = '0';
  bin.dispatchEvent(new dom.window.Event('input'));
  get('peak-toggle').click();
  await refresh();
  assert.equal(bin.value, '0');
  assert.match(get('cursor-value').textContent, /mean -73 dBFS/);
  assert.ok(!get('peak-toggle').checked && !get('trace').querySelector('.peak-hold'));
});

for (const action of ['Report time', 'Show latest', 'Show gap', 'waterfall plot', 'frequency slider', 'Peak hold']) {
  test('waterfall rejects a delayed action after sleep and recovers at the same bin: ' + action, async t => {
    let now = 0;
    t.mock.method(performance, 'now', () => now);
    const { get, report, bin, change, check, refresh, requests } = await pinnedWaterfall(t);
    report.focus();
    now += 8001;
    if (action === 'Report time') {
      report.value = '';
      change();
    } else if (action === 'waterfall plot') {
      const chart = get('waterfall');
      chart.getScreenCTM = () => ({ inverse: () => ({}) });
      chart.createSVGPoint = () => ({ matrixTransform() { return this; } });
      chart.dispatchEvent(new dom.window.MouseEvent('click', { clientX: 75, clientY: 30 }));
    } else if (action === 'frequency slider') {
      bin.value = '0';
      bin.dispatchEvent(new dom.window.Event('input'));
    } else if (action === 'Peak hold') get('peak-toggle').click();
    else get(action === 'Show latest' ? 'heat-latest' : 'heat-gap-next').click();
    assert.equal(get('readings').hidden, true);
    assert.equal(requests.length, 1);
    check();
    await refresh();
    assert.equal(get('readings').hidden, false);
    check();
    get('heat-gap-next').click();
    assert.match(get('heat-reading').textContent, /2 missing windows/);
  });
}

test('peak shortcut compares only the current mean and keeps the selected waterfall report', async t => {
  const timers = controlTimers(t);
  let power = { ...frame, baseline_db: [-70, -76, -58, -76.01], peak_hold_db: [-20, -40, -50, -71] };
  const { root, dom, requests, setViewer } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const input = get('bin');
  const move = i => {
    input.value = String(i);
    input.dispatchEvent(new dom.window.Event('input'));
    assert.equal(get('cursor-value').textContent, input.getAttribute('aria-valuetext'));
    return get('cursor-value').textContent;
  };
  assert.match(move(0), /mean -73 dBFS · 3 dB below baseline · peak -20 dBFS/);
  assert.match(move(2), /at baseline/);
  assert.match(move(3), /less than 0[.,]1 dB above baseline/);
  const history = get('heat-report');
  history.value = String(frame.waterfall[0].at);
  history.dispatchEvent(new dom.window.Event('change'));
  const calls = requests.length;
  get('peak-jump').click();
  assert.equal(requests.length, calls);
  assert.equal(root.activeElement, input);
  assert.equal(input.value, '1');
  assert.match(input.getAttribute('aria-valuetext'), /mean -42 dBFS · 34 dB above baseline/);
  assert.equal(history.value, String(frame.waterfall[0].at));
  assert.match(get('heat-reading').textContent, /mean -76 dBFS/);
  assert.doesNotMatch(get('heat-reading').textContent, /baseline/);
  power = { ...power, peak_hz: frame.start_hz, peak_db: -30, values_db: [-30, -42, -58, -76] };
  await timers.advance(1);
  assert.equal(input.value, '1');
  get('peak-jump').click();
  assert.equal(input.value, '0');
  assert.match(input.getAttribute('aria-valuetext'), /40 dB above baseline/);
  for (const baseline_db of [null, [-90], [-80, -77, null, -80]]) {
    power = { ...power, baseline_db };
    await timers.advance(1);
    assert.ok(get('trace-baseline').hidden);
    assert.equal(get('trace').querySelector('.reference'), null);
    assert.doesNotMatch(move(0), /baseline/);
  }
  power = frame;
  await timers.advance(1);
  assert.equal(get('trace-baseline').hidden, false);
  assert.match(move(0), /2 dB above baseline/);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(get('cursor-value').textContent, '');
  assert.equal(get('peak-jump').getAttribute('aria-label'), null);
  assert.ok(get('trace-baseline').hidden);
});

test('waterfall keeps the selected instant across a clock change and resumes at the same frequency', async t => {
  const timers = controlTimers(t);
  const old = Date.parse('2026-11-01T05:59:59.125Z') / 1000;
  const at = old + 2;
  const power = { ...frame, measured_at: at, waterfall: [
    { ...frame.waterfall[0], at: old }, { ...frame.waterfall[1], at },
  ] };
  const { root, setViewer, requests } = mount(t, () => ({ ...live, at, power }), {}, false, 'spectrum');
  const get = id => root.getElementById(id);
  const zone = time_zone => setViewer(adminViewer, true, {
    locale: { time_zone: 'server', time_format: '24', language: 'en-US' }, config: { time_zone },
  });
  zone('America/New_York');
  await tick();
  const report = get('heat-report'), latest = get('heat-latest'), time = get('heat-at');
  assert.ok(latest.disabled);
  assert.match(report.options[1].textContent, /01:00:01\.125 GMT-5/);
  assert.match(report.options[2].textContent, /01:59:59\.125 GMT-4/);
  report.value = String(old);
  report.dispatchEvent(new dom.window.Event('change'));
  assert.ok(!latest.disabled && !time.hidden);
  assert.match(time.textContent, /01:59:59\.125 GMT-4/);
  assert.equal(time.dateTime, '2026-11-01T05:59:59.125Z');
  latest.focus();
  zone('UTC');
  assert.equal(root.activeElement, latest);
  assert.equal(report.value, String(old));
  assert.equal(time.textContent, '05:59:59.125');
  get('bin').value = '0';
  get('bin').dispatchEvent(new dom.window.Event('input'));
  latest.click();
  assert.equal(root.activeElement, report);
  assert.equal(report.value, '');
  assert.equal(get('bin').value, '0');
  assert.ok(latest.disabled);
  assert.equal(time.textContent, '06:00:01.125');
  assert.equal(requests.length, 1);
  report.value = String(old);
  report.dispatchEvent(new dom.window.Event('change'));
  latest.focus();
  power.unit = 'dB relative';
  await timers.advance(1);
  assert.equal(root.activeElement, report);
  assert.ok(latest.disabled);
  setViewer({ id: 'guest', is_admin: false });
  assert.equal(time.textContent, '');
  assert.equal(time.hasAttribute('datetime'), false);
  assert.equal(report.options.length, 0);
});

test('pinned power compares only the selected bin against a matching latest report', async t => {
  const timers = controlTimers(t);
  const old = { at: frame.measured_at - 5, values_db: [-70, -76, -58, -75.96] };
  const last = { at: frame.measured_at, values_db: frame.values_db };
  let power = { ...frame, waterfall: [old, last] };
  const { root, requests } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const change = get('heat-change'), report = get('heat-report');
  const move = index => {
    get('bin').value = String(index);
    get('bin').dispatchEvent(new dom.window.Event('input'));
    return change.textContent;
  };
  assert.ok(change.hidden);
  report.value = String(old.at);
  report.dispatchEvent(new dom.window.Event('change'));
  assert.ok(!change.hidden);
  assert.match(report.getAttribute('aria-describedby'), /heat-change/);
  assert.match(get('bin').getAttribute('aria-valuetext'), /^Latest/);
  assert.equal(move(0), 'Latest mean is 3 dB lower');
  assert.equal(move(1), 'Latest mean is 34 dB higher');
  assert.equal(move(2), 'Same mean power as the latest report');
  assert.equal(move(3), 'Within 0.1 dB of the latest mean');
  assert.equal(requests.length, 1);
  for (const waterfall of [
    [old, { ...last, at: last.at - 1 }],
    [old, { ...last, values_db: [-73, -42, -58, -77] }],
    [last],
  ]) {
    power = { ...frame, waterfall };
    await timers.advance(1);
    assert.ok(change.hidden);
    assert.equal(change.textContent, '');
  }
  power = { ...frame, waterfall: [old, last] };
  await timers.advance(1);
  assert.ok(!change.hidden);
  get('heat-latest').click();
  assert.ok(change.hidden);
  assert.equal(change.textContent, '');
  assert.doesNotMatch(get('bin').getAttribute('aria-valuetext'), /^Latest/);
});

test('waterfall selection follows report time through new frames and shows expiry without substituting a value', async t => {
  const { poll } = controlTimers(t);
  const old = { ...frame.waterfall[0], missing_before: 2 };
  let power = { ...frame, waterfall: [old, frame.waterfall[1]] };
  const { root, requests } = mount(t, () => ({ ...live, at: power.measured_at, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const report = get('heat-report');
  const select = at => {
    report.value = String(at);
    report.dispatchEvent(new dom.window.Event('change'));
  };
  assert.match(get('heat-reading').textContent, /just now.*mean -42 dBFS/);
  const top = Number(get('heat-point').getAttribute('cy'));
  select(old.at);
  assert.ok(Number(get('heat-point').getAttribute('cy')) > top);
  assert.match(get('heat-reading').textContent, /3 s ago.*mean -76 dBFS · 2 missing windows before/);
  assert.match(get('cursor-value').textContent, /mean -42 dBFS/);
  assert.equal(requests.length, 1);
  const at = power.measured_at + 1;
  power = { ...power, measured_at: at, waterfall: [...power.waterfall, { at, values_db: frame.values_db }] };
  report.focus();
  poll();
  await tick();
  assert.equal(root.activeElement, report);
  assert.equal(report.value, String(old.at));
  assert.match(get('heat-reading').textContent, /4 s ago.*mean -76/);
  power = { ...power, waterfall: power.waterfall.slice(1) };
  poll();
  await tick();
  assert.match(get('heat-reading').textContent, /left the history/);
  assert.doesNotMatch(get('heat-reading').textContent, /dBFS/);
  assert.equal(get('heat-point').getAttribute('display'), 'none');
  get('heat-latest').click();
  assert.equal(root.activeElement, report);
  assert.equal(report.value, '');
  assert.ok(get('heat-latest').disabled);
  assert.match(get('heat-reading').textContent, /mean -42/);
  select(frame.measured_at);
  power = { ...power, unit: 'dB relative' };
  poll();
  await tick();
  assert.equal(report.value, '');
  assert.match(get('heat-reading').textContent, /mean -42 dB relative/);
});

test('waterfall gap shortcuts pin real reports newest first and preserve the frequency', async t => {
  const { poll } = controlTimers(t);
  const [first, latest] = frame.waterfall;
  const older = { ...first, at: first.at + .5, missing_before: 2 };
  const newer = { ...first, at: first.at + 2, missing_before: 1 };
  let power = { ...frame, capture_mode: 'continuous', missing_windows: 3, waterfall: [first, older, newer, latest] };
  const { root, requests } = mount(t, () => ({ ...live, at: power.measured_at, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const report = get('heat-report'), next = get('heat-gap-next'), count = get('heat-gap-count');
  get('bin').value = '2';
  get('bin').dispatchEvent(new dom.window.Event('input'));
  assert.equal(count.textContent, '2 gaps in view');
  assert.equal(next.textContent, 'Show gap');
  next.click();
  assert.equal(root.activeElement, report);
  assert.equal(report.value, String(newer.at));
  assert.equal(count.textContent, 'Gap 1 of 2');
  assert.equal(next.textContent, 'Next gap');
  assert.match(get('heat-reading').textContent, /mean -77 dBFS.*1 missing window before this report/);
  assert.doesNotMatch(get('heat-change').textContent, /gap/);
  next.click();
  assert.equal(report.value, String(older.at));
  assert.equal(count.textContent, 'Gap 2 of 2');
  assert.match(get('heat-change').textContent, /19 dB higher.*1 gap since this report/);
  next.click();
  assert.equal(report.value, String(newer.at));
  report.value = String(first.at);
  report.dispatchEvent(new dom.window.Event('change'));
  assert.match(get('heat-change').textContent, /2 gaps since this report/);
  assert.equal(get('bin').value, '2');
  assert.equal(requests.length, 1);
  next.focus();
  power = { ...power, waterfall: [latest] };
  poll();
  await tick();
  assert.equal(root.activeElement, report);
  assert.ok(get('heat-gaps').hidden);
  assert.match(get('heat-reading').textContent, /left the history/);
  assert.match(get('capture-summary').textContent, /3 missing windows/);
  assert.ok(get('heat-change').hidden);
});

test('waterfall never infers gaps from elapsed time, burst captures or ambiguous timestamps', async t => {
  const { poll } = controlTimers(t);
  const [first, latest] = frame.waterfall;
  const gap = { ...latest, missing_before: 3 };
  let power = frame;
  const { root } = mount(t, () => ({ ...live, at: power.measured_at, power }), {}, false, 'spectrum');
  await tick();
  for (const patch of [
    { waterfall: [first, latest] },
    { waterfall: [first, gap], capture_mode: 'burst' },
    { waterfall: [latest, gap] },
    { waterfall: [first, { ...gap, missing_before: -1 }] },
    { waterfall: [first, { ...gap, missing_before: 1.5 }] },
    { waterfall: [first, gap], measured_at: latest.at + 1 },
  ]) {
    power = { ...frame, ...patch };
    poll();
    await tick();
    assert.ok(root.getElementById('heat-gaps').hidden);
    assert.equal(root.querySelector('#waterfall .capture-gap'), null);
    assert.doesNotMatch(root.getElementById('heat-reading').textContent, /missing/);
  }
});

test('waterfall runs paint every grouped maximum at the full 48 by 512 history limit', async t => {
  // Include single-color rows, alternating cells and runs ending at either edge.
  const waterfall = Array.from({ length: 48 }, (_, j) => ({
    at: frame.measured_at - 47 + j,
    values_db: Array.from({ length: 512 }, (_, i) => {
      const col = Math.floor(i / 4);
      const level = j % 3 === 0 ? 0 : j % 3 === 1 ? col % 2 * 50 : Math.floor((col + j) / 5) % 11 * 5;
      return i % 4 === (col + j) % 4 ? -90 + level : -103;
    }),
  }));
  const values_db = waterfall.at(-1).values_db;
  const power = { ...frame, values_db, baseline_db: null, waterfall,
    peak_db: -40, peak_hz: frame.start_hz + frame.step_hz * values_db.indexOf(-40) };
  const { root } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const heat = root.getElementById('waterfall');
  const area = heat.querySelector('.plot-target');
  const [left, top, width, height] = ['x', 'y', 'width', 'height'].map(attr => Number(area.getAttribute(attr)));
  const paths = [...heat.querySelectorAll('path.heat')];
  const cells = waterfall.map(() => Array(128).fill(null));
  const counts = Array(48).fill(0);
  for (const [color, path] of paths.entries()) {
    const commands = path.getAttribute('d');
    for (const match of commands.matchAll(/M([\d.]+),([\d.]+)h([\d.]+)v([\d.]+)h-\3z/g)) {
      const [x, y, w, h] = match.slice(1).map(Number);
      const row = Math.round((y - top) / height * 48);
      const first = Math.round((x - left) / width * 128);
      const last = Math.round((x + w - left) / width * 128);
      assert.ok(Math.abs(h - height / 48) < .2);
      counts[row]++;
      for (let column = first; column < last; column++) {
        assert.equal(cells[row][column], null);
        cells[row][column] = color;
      }
    }
  }
  for (const [j, row] of waterfall.entries()) {
    const expected = Array.from({ length: 128 }, (_, col) => {
      const max = Math.max(...row.values_db.slice(4 * col, 4 * col + 4));
      return Math.min(paths.length - 1, Math.floor((max + 90) * paths.length / 50));
    });
    assert.deepEqual(cells[47 - j], expected);
    assert.equal(counts[47 - j], expected.filter((value, i) => value !== expected[i - 1]).length);
  }
});

test('waterfall picks the displayed peak, pins its time and keeps it across live frequency changes', async t => {
  const timers = controlTimers(t);
  const old = Array(257).fill(-85);
  old[1] = -40;
  old[0] = -40.01;
  old[255] = old[256] = -60;
  const current = Array(257).fill(-90);
  current[0] = -51;
  const power = { ...frame, values_db: current, baseline_db: null, waterfall: [
    { at: frame.measured_at - 7, values_db: old, missing_before: 2 },
    { at: frame.measured_at, values_db: current },
  ] };
  const { root, requests } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const get = id => root.getElementById(id);
  const bin = get('bin'), report = get('heat-report');
  const checkScrolls = trackChartFocus(bin);
  const pick = (chart, clientX, clientY) => {
    chart.getScreenCTM = () => ({ inverse: () => ({}) });
    chart.createSVGPoint = () => ({ matrixTransform() { return this; } });
    chart.dispatchEvent(new dom.window.MouseEvent('click', { clientX, clientY }));
  };
  pick(get('waterfall'), 73, 100);
  assert.equal(report.value, '');
  pick(get('waterfall'), 75, 100);
  assert.equal(report.value, String(frame.measured_at - 7));
  assert.equal(root.activeElement, report);
  assert.equal(bin.value, '1');
  assert.match(get('heat-reading').textContent, /7 s ago.*mean -40 dBFS · strongest in this column · 2 missing windows/);
  assert.match(get('cursor-value').textContent, /mean -90 dBFS/);
  bin.value = '0';
  bin.dispatchEvent(new dom.window.Event('input'));
  assert.match(get('heat-reading').textContent, /mean -40 dBFS · less than 0.1 dB below the strongest bin/);
  pick(get('trace'), 747, 80);
  checkScrolls('nearest');
  assert.equal(root.activeElement, bin);
  assert.equal(bin.value, '256');
  assert.equal(report.selectedIndex, 2);
  assert.match(get('heat-reading').textContent, /mean -60 dBFS/);
  pick(get('waterfall'), 747, 131);
  assert.equal(bin.value, '255', 'the lower frequency wins a tie in the final column');
  pick(get('waterfall'), 74, 12);
  assert.equal(bin.value, '0');
  assert.equal(report.value, String(frame.measured_at), 'even the newest row is explicitly pinned');
  assert.equal(requests.length, 1);
  power.waterfall.push({ at: frame.measured_at + 1, values_db: old });
  await timers.advance(1);
  assert.equal(report.selectedIndex, 2);
  assert.match(get('heat-reading').textContent, /mean -51 dBFS/);
  root.getElementById('tab-overview').click();
  pick(get('trace'), 747, 80);
  assert.equal(bin.value, '0');
});

test('a single-bin column has no redundant peak label beside grouped columns', async t => {
  const values_db = Array(192).fill(-65);
  const power = { ...frame, values_db, waterfall: [{ at: frame.measured_at, values_db }] };
  const { root } = mount(t, () => ({ ...live, power }), {}, false, 'spectrum');
  await tick();
  const bin = root.getElementById('bin');
  const reading = root.getElementById('heat-reading');
  for (const [index, expected] of [[0, /mean -65 dBFS$/], [1, /mean -65 dBFS · strongest in this column$/]]) {
    bin.value = String(index);
    bin.dispatchEvent(new dom.window.Event('input'));
    assert.match(reading.textContent, expected);
  }
});

test('waterfall cursor stays in the heat column containing the chosen FFT bin', async t => {
  const n = 512;
  const values = Array.from({ length: n }, (_, i) => -80 + i % 5);
  const measured = { ...frame, values_db: values, baseline_db: null,
    waterfall: [{ at: frame.measured_at, values_db: values }] };
  const { root } = mount(t, () => ({ ...live, power: measured }), {}, false, 'spectrum');
  await tick();
  const cursor = root.querySelector('#bin');
  const marker = root.querySelector('#waterfall line.cursor');
  const [first] = marker.dataset.axis.split(',').map(Number);
  cursor.value = 3;
  cursor.dispatchEvent(new dom.window.Event('input'));
  assert.equal(Number(marker.getAttribute('x1')), first);
  assert.equal(Number(root.querySelector('#heat-point').getAttribute('cx')), first);
  assert.match(root.querySelector('#heat-reading').textContent, /mean -77 dBFS · strongest in this column$/);
  cursor.value = 4;
  cursor.dispatchEvent(new dom.window.Event('input'));
  assert.ok(Number(marker.getAttribute('x1')) > first);
  cursor.value = 5;
  cursor.dispatchEvent(new dom.window.Event('input'));
  assert.match(root.querySelector('#heat-reading').textContent, /mean -80 dBFS · column max -76 dBFS/);
});
