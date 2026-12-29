"""Hosted, synthetic visual checks for the shipped sidebar. No Home Assistant access."""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import time
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

FIXTURE = Path(__file__).with_name("sidebar_preview.html").resolve()
HTTP = build_opener(ProxyHandler({}))


def request(origin, route, data=None, method=None, *, timeout=15):
    req = Request(
        origin + route,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with HTTP.open(req, timeout=timeout) as response:
        raw = response.read(6 * 1024 * 1024 + 1)
    if len(raw) > 6 * 1024 * 1024:
        raise ValueError("WebDriver response exceeded limit")
    return json.loads(raw)["value"]


WAIT_FOR_STILL_PANEL = """
async function waitForStillPanel(root, timeoutMs = 1500) {
  const deadline = performance.now() + timeoutMs;
  let quiet = 0;
  while (quiet < 2) {
    await new Promise(resolve => requestAnimationFrame(resolve));
    if (performance.now() >= deadline) return false;
    // A replacement may start after the previous transition's finished promise settles.
    const moving = root.getAnimations().some(animation => animation.playState !== 'finished');
    quiet = moving ? 0 : quiet + 1;
  }
  return true;
}
"""

CHECK = (
    WAIT_FOR_STILL_PANEL
    + """
const [mode, dark, tab, width, height, narrow] = arguments;
const next = arguments[arguments.length - 1];
const panel = loadFixture(mode, dark);
const root = panel.shadowRoot;
requestAnimationFrame(() => requestAnimationFrame(() => {
  root.querySelector(`#tab-${tab}`).click();
  requestAnimationFrame(async () => {
    await document.fonts.ready;
    if (tab === 'events') {
      root.querySelector('.prepare-evidence').click();
      await new Promise(resolve => requestAnimationFrame(resolve));
    }
    if (!await waitForStillPanel(root)) return next({error: 'Panel still animating at layout check'});
    if (tab === 'sources' && mode === 'activity' && narrow) {
      root.querySelector('#ble-title').closest('section').scrollIntoView({ block: 'center', behavior: 'instant' });
    } else {
      window.scrollTo({ top: 0, behavior: 'instant' });
    }
    requestAnimationFrame(verify);
  });
}));
function verify() {
  const fail = (why) => next({ error: why });
  const visible = target => {
    if (!target) return false;
    const bounds = target.getBoundingClientRect();
    const style = getComputedStyle(target);
    return bounds.width > 0 && bounds.height > 0 && style.visibility === 'visible' && Number(style.opacity) > 0;
  };
  const pathDrawn = (path, attribute) => visible(path) && (path.getAttribute('d') || '').length > 12
    && getComputedStyle(path)[attribute] !== 'none';
  if (root.querySelectorAll('[role=tabpanel]:not([hidden])').length !== 1) return fail('Several workspaces visible');
  if (root.querySelector(`#tab-${tab}`).getAttribute('aria-selected') !== 'true') return fail('Tab is not announced');
  const nav = root.querySelector('#view-nav');
  const rail = root.querySelector('#view-scroll').getBoundingClientRect();
  const current = root.querySelector('[aria-selected=true][role=tab]').getBoundingClientRect();
  if (current.left < rail.left - 1 || current.right > rail.right + 1 ||
      current.height < nav.clientHeight - 1) return fail('Selected tab clipped or wrapped');
  if (visible(root.querySelector('#views-next')) !== narrow) return fail('Wrong tab controls');
  if (visible(root.querySelector('#views-all')) !== narrow || visible(root.querySelector('#view-list')))
    return fail('Unexpected view list or trigger');
  const edge = parseFloat(getComputedStyle(root.querySelector('#view-scroll')).paddingLeft);
  for (const button of root.querySelectorAll('[role=tab]')) {
    const box = button.getBoundingClientRect();
    if (box.right <= rail.left + edge + 1 || box.left >= rail.right - edge - 1) continue;
    if (box.left < rail.left + edge - 1 || box.right > rail.right - edge + 1 ||
        button.scrollWidth > button.clientWidth + 1)
      return fail('Partial tab label ' + button.id + ' at ' + width + 'px');
  }
  for (const list of root.querySelectorAll('.bar-list')) {
    if (!visible(list)) continue;
    const bars = [...list.querySelectorAll('meter')].map(m => m.getBoundingClientRect());
    if (bars.some(b => Math.abs(b.left - bars[0].left) > 1 || Math.abs(b.width - bars[0].width) > 1))
      return fail('Bar scales do not align');
  }
  const expectedColumns = narrow ? 1 : 2;
  if (mode === 'monitoring-off') {
    const link = root.querySelector('#trend-empty #overview-wifi-settings');
    const sources = [...root.querySelectorAll('.roster > div')].filter(visible);
    const columns = width === 1360 ? 4 : 2;
    if (!visible(link) || link.offsetHeight < 44 || link.scrollWidth > link.clientWidth + 1 ||
        link.getBoundingClientRect().bottom > innerHeight || sources.length !== 4)
      return fail('Missing monitoring setup or source descriptions');
    const heading = root.getElementById('trend-title').getBoundingClientRect();
    const instruction = root.getElementById('trend-empty-detail').getBoundingClientRect();
    const action = link.getBoundingClientRect();
    if (visible(root.getElementById('measurement-sheet')) || visible(root.getElementById('roster-title')) ||
        heading.left !== instruction.left || instruction.top < heading.bottom ||
        action.left < instruction.right || action.bottom <= heading.top || action.top >= instruction.bottom)
      return fail('Setup guidance and action must share one row above the choices');
    const boxes = sources.map(source => source.getBoundingClientRect());
    if (new Set(boxes.map(box => box.left)).size !== columns ||
        new Set(boxes.map(box => box.top)).size !== 4 / columns ||
        sources.some(source => source.scrollWidth > source.clientWidth + 1))
      return fail('Misaligned or clipped setup choices');
    for (const [id, term] of [['mesh-summary', 'Z-Wave'], ['sensor-summary', 'dBm or dB']]) {
      const text = root.getElementById(id).firstChild;
      const start = text?.textContent.indexOf(term) ?? -1;
      if (start < 0) return fail('Missing ' + term);
      const range = document.createRange();
      range.setStart(text, start);
      range.setEnd(text, start + term.length);
      if (range.getClientRects().length !== 1) return fail('Split ' + term);
    }
  } else if (mode === 'sensors') {
    const meters = [...root.querySelectorAll('#sensor-preview meter')];
    if (visible(root.querySelector('#trend-empty')) || !meters.every(visible) ||
        meters.map(m => m.value).join() !== '-62,-84,-51' ||
        root.querySelector('#go-sources').textContent !== 'View signal sensors') return fail('Missing sensor preview');
  } else if (tab === 'overview') {
    if (visible(root.querySelector('#trend-note')) !== (mode === 'activity')) return fail('Wrong chart guidance');
    if (mode === 'activity') {
      const actions = [...root.querySelectorAll('.app-actions > *')];
      const rects = actions.map(action => action.getBoundingClientRect());
      if (rects.some(rect => rect.width < 44 || rect.height < 44 ||
          Math.abs(rect.top - rects[0].top) > 1)) return fail('Header controls wrapped or too small');
      if (innerWidth === 390 && root.querySelector('#trend-latest').getBoundingClientRect().bottom > innerHeight)
        return fail('Activity controls below phone viewport');
      if (innerWidth === 1360 && [...root.querySelectorAll('.trend-series .legend')].some(label =>
          label.offsetHeight > parseFloat(getComputedStyle(label).lineHeight) + 1)) return fail('Wrapped desktop legend');
    }
    const marks = ['#trend .trend-wifi', '#trend .trend-ble'];
    const grid = root.querySelector('.overview-layout');
    if (getComputedStyle(grid).gridTemplateColumns.trim().split(/\\s+/).length !== expectedColumns) return fail('Unexpected overview layout');
    if (mode === 'empty' ? !visible(root.querySelector('#trend-empty')) || root.querySelector('#trend path') !== null :
        !marks.every(sel => pathDrawn(root.querySelector(sel), 'stroke'))) return fail('Wrong activity state');
    if (mode === 'empty' && (root.querySelector('#trend-title').textContent !== 'Wi-Fi bands' ||
        root.querySelector('#overview-wifi-plot').getBoundingClientRect().bottom > root.querySelector('#trend-empty').getBoundingClientRect().top ||
        root.querySelector('#trend-empty-title').textContent !== 'Waiting for Wi-Fi results' ||
        !root.querySelector('#trend-empty-detail').textContent.includes('without starting a scan') ||
        root.querySelector('#overview-wifi').textContent !== 'No recent saved results')) return fail('Wrong Wi-Fi guidance');
    if (mode === 'activity' && !root.querySelector('#overview-ble').textContent.includes('1 of 2 scanners')) return fail('Missing scanner selection summary');
    const preview = root.querySelector('#overview-wifi-plot');
    if (preview.dataset.kind !== (mode === 'empty' ? 'inventory' : 'channels') ||
        preview.querySelector('meter')?.value !== (mode === 'empty' ? 13 : 11)) return fail('Wrong overview Wi-Fi evidence');
    if (mode === 'activity') {
      const detail = root.querySelector('#signal-detail');
      const note = root.querySelector('#trend-note');
      if (!note.textContent.replaceAll(String.fromCharCode(160), ' ').includes('115 checks over 19 min. 5 Wi-Fi counts missing.') ||
          note.scrollWidth > note.clientWidth + 1) return fail('Incorrect history span, missing counts or clipped note');
      if (!root.querySelector('#signal-status').textContent.includes('Wi-Fi and Bluetooth activity') ||
          !detail.textContent.includes('saved results') || !detail.textContent.includes('last minute') ||
          detail.textContent.includes('receiver') || detail.scrollWidth > detail.clientWidth + 1)
        return fail('Misleading or clipped nearby activity status');
    }
  }
  if (mode === 'empty') {
    const link = root.querySelector('#page-' + tab + ' .ble-setup a:not([hidden])');
    if (!visible(link) || link.getAttribute('href') !== '/config/bluetooth/adapter-info' ||
        link.getBoundingClientRect().height < 44 || link.scrollWidth > link.clientWidth + 1)
      return fail('Bluetooth adapter shortcut missing or clipped');
  }
  if (tab === 'sources') {
    const graph = root.querySelector(mode === 'empty' ? '#wifi-band-viz meter' : '#wifi-channel-viz meter');
    if (!visible(graph) || graph.value !== (mode === 'empty' ? 13 : 11)) return fail('Wrong Wi-Fi chart');
    if (mode === 'empty') {
      for (const row of root.querySelectorAll('#wifi-band-bars li')) {
        const label = document.createRange();
        label.selectNodeContents(row.firstElementChild);
        const bar = row.querySelector('meter').getBoundingClientRect();
        if (label.getClientRects().length !== 1 || bar.top < label.getBoundingClientRect().bottom ||
            bar.width < row.clientWidth - 1) return fail('Split adapter label or short frequency bar');
      }
      const reason = root.querySelector('#wifi-survey');
      if (!visible(reason) || !reason.textContent.includes('can’t report busy time or noise through a channel survey') ||
          reason.scrollWidth > reason.clientWidth + 1) return fail('Missing or clipped survey outcome');
      const antennas = root.querySelector('#wifi-antennas');
      if (!visible(antennas) || antennas.scrollWidth > antennas.clientWidth + 1 ||
          !antennas.textContent.includes('2 of 3') || !antennas.textContent.includes('2 listed'))
        return fail('Wi-Fi antenna counts missing or clipped');
      const help = root.querySelector('#wifi-band-help summary');
      if (!visible(help) || help.getBoundingClientRect().height < 44) return fail('Wi-Fi help target missing or too small');
      if (help.parentElement.open || visible(root.querySelector('#wifi-comparison')))
        return fail('Wi-Fi help should start closed');
      help.click();
      const table = root.querySelector('#wifi-hardware-table');
      if (!visible(table) || table.scrollWidth > table.clientWidth + 1 || table.scrollHeight > table.clientHeight + 1 ||
          !visible(root.querySelector('#wifi-comparison')) ||
          !visible(root.querySelector('#wifi-limit-guide')) ||
          !table.textContent.includes('11 shared · 2 only on this adapter') ||
          !table.textContent.includes('11 shared · 0 only on this adapter') ||
          !table.textContent.includes('0 shared · 18 only on this adapter')) return fail('Driver details do not fit');
      help.click();
      if (help.parentElement.open || visible(root.querySelector('#wifi-limit-guide'))) return fail('Wi-Fi help did not close');
      const limits = [...table.querySelectorAll('li:last-child dl div')];
      const expected = [
        ['Limits on starting transmissions', '8', ''],
        ['Require radar detection', '12', ''],
        ['Transmit power limit', '17 to 23 dBm', '16 of 18 frequencies'],
        ['Power spectral density limit', '-5 to 0 dBm', '4 of 18 frequencies'],
        ['Check required', '6', ''],
        ['Unavailable', '1', ''],
        ['Check passed', '4', ''],
        ['Status unknown', '1', ''],
        ['Check duration', '60 s to 600 s', '10 of 12 frequencies'],
        ['Indoor use only', '4 of 18', ''],
        ['No 80 MHz channels', '3 of 18', ''],
        ['No contiguous 160 MHz', '12 of 18', ''],
        ['No Wi-Fi 7 mode (EHT)', '6 of 18', ''],
      ];
      if (limits.length !== expected.length || limits.some((pair, i) => {
        const [label, value, coverage] = expected[i];
        const reading = pair.querySelector('dd');
        return !visible(pair) || pair.scrollWidth > pair.clientWidth + 1 ||
          pair.querySelector('dt').textContent !== label || reading.firstChild.textContent !== value ||
          (reading.querySelector('small')?.textContent ?? '') !== coverage;
      })) return fail('Missing or clipped driver restrictions');
    }
    const scale = root.querySelector('#wifi-scale');
    const first = root.querySelector('#wifi-rows tr');
    if (mode === 'empty' ? !scale.hidden : !visible(scale) || !first?.textContent.includes('55/100') ||
        !first.textContent.includes('83/100') || first.textContent.includes('dBm')) return fail('Wrong adapter signal scale');
    if (mode !== 'empty') {
      const row = first.nextElementSibling;
      const score = row.nextElementSibling;
      if (!row.querySelector('th[scope="row"]')?.textContent.includes('Channel 6Signal in dBm') ||
          !score?.querySelector('th[scope="row"]')?.textContent.includes('Channel 6Adapter score') ||
          row.cells[1].textContent !== '9 of 11' || score.cells[1].textContent !== '2 of 11' ||
          !/-68[.,]25 dBm/.test(row.cells[2].textContent) || row.cells[3].textContent !== '-49 dBm' ||
          !/59[.,]5\\/100/.test(score.cells[2].textContent) || score.cells[3].textContent !== '72/100' ||
          [row,score].some(r => getComputedStyle(r.cells[1]).textAlign !== 'end'))
        return fail('Wrong mixed channel readings');
    }
    if (mode === 'activity' && !root.querySelector('#wifi-rows').textContent.includes('915.005 MHz'))
      return fail('Wi-Fi frequency offset lost');
    const busy = root.querySelector('#wifi-busy-viz');
    const meter = root.querySelector('#wifi-busy-meter');
    if (busy.hidden !== (mode === 'empty') || (mode !== 'empty' && (!visible(meter) || meter.value !== 18.2 || meter.max !== 100))) return fail('Wrong busy-time chart');
    const signal = root.querySelector('#ble-history');
    const bluetooth = ['#ble-signal .ble-typical', '#ble-signal .ble-strongest'];
    if (mode === 'empty') {
      if (!signal.hidden || root.querySelector('#ble-signal').childElementCount) return fail('Stale Bluetooth signal');
    } else {
      if (!visible(signal) || !bluetooth.every(sel => pathDrawn(root.querySelector(sel), 'stroke'))) return fail('Missing Bluetooth signal');
      for (const selector of bluetooth) {
        // The fixture omits indices 44 through 50, splitting each line into two runs.
        const commands = root.querySelector(selector).getAttribute('d').match(/[ML]/g).join('');
        if (commands !== 'M' + 'L'.repeat(43) + 'M' + 'L'.repeat(63)) return fail('Bridged a Bluetooth gap');
      }
      const box = signal.getBoundingClientRect();
      if (box.top < 0 || box.bottom > height || box.left < 0 || box.right > width) return fail('Bluetooth history clipped');
      const slider = root.querySelector('#ble-cursor');
      const reading = root.querySelector('#ble-readout');
      if (!visible(slider) || slider.disabled || !visible(reading) || !reading.textContent.includes('dBm')) return fail('Missing Bluetooth readout');
      slider.value = '46';
      slider.dispatchEvent(new Event('input'));
      if (!reading.textContent.includes('No new reading') || reading.textContent.includes('dBm')) return fail('Filled a Bluetooth gap');
      slider.value = slider.max;
      slider.dispatchEvent(new Event('input'));
      const expected = '6\u00a0reports Median -69\u00a0dBm Strongest -54\u00a0dBm';
      if (reading.textContent !== slider.getAttribute('aria-valuetext') || !reading.textContent.endsWith(expected)) return fail('Wrong Bluetooth reading');
      for (const token of ['6\u00a0reports', '-69\u00a0dBm', '-54\u00a0dBm']) {
        const value = [...reading.children].find(el => el.textContent.includes(token))?.firstChild;
        if (!value) return fail('Missing Bluetooth measurement');
        const start = value.textContent.indexOf(token);
        const range = document.createRange();
        range.setStart(value, start);
        range.setEnd(value, start + token.length);
        const box = range.getBoundingClientRect();
        if (range.getClientRects().length !== 1 || box.width <= 0 || box.left < 0 || box.right > innerWidth ||
            box.top < reading.querySelector('span').getBoundingClientRect().bottom - 1)
          return fail('Split Bluetooth measurement');
      }
    }
  }
  if (tab === 'events') {
    const trace = root.querySelector('#event-trace');
    const table = root.querySelector('#rises-table');
    if (!trace || !pathDrawn(trace.querySelector('.current'), 'stroke') ||
        !pathDrawn(trace.querySelector('.reference'), 'stroke') ||
        trace.getBoundingClientRect().bottom > innerHeight || table.scrollWidth > table.clientWidth + 1 ||
        !root.querySelector('#event-value').textContent.includes('23 dB above baseline'))
      return fail('Event trace or event list missing or clipped');
  }
  if (tab === 'spectrum' && (!pathDrawn(root.querySelector('#trace path.current'), 'stroke') ||
      !Array.from(root.querySelectorAll('#waterfall path.heat')).some(path => pathDrawn(path, 'fill')))) return fail('Missing live traces');
  if (tab === 'spectrum') {
    const waterfall = root.querySelector('#waterfall');
    const ages = [...waterfall.querySelectorAll('text[data-age]')];
    if (ages.map(el => el.textContent).join('/') !== 'just now/54 s ago' ||
        ages.some(el => el.getBBox().x < 0)) return fail('Waterfall age missing or clipped');
    const trace = root.querySelector('#trace path.current');
    const points = trace.getAttribute('d').slice(1).split('L').map(pair => pair.split(',').map(Number));
    const highest = points.reduce((a, b) => b[1] < a[1] ? b : a);
    const cursor = Number(root.querySelector('#trace .cursor').getAttribute('x1'));
    if (Math.abs(highest[0] - cursor) > .01) return fail('Cursor missed strongest mean bin');
  }
  if (innerWidth !== width || innerHeight !== height || Math.abs(visualViewport.scale - 1) > .01 ||
      document.documentElement.scrollWidth > innerWidth + 1) return fail('Wrong viewport or horizontal overflow');
  const style = getComputedStyle(panel);
  const surface = root.querySelector('#page-' + tab + ' .sheet');
  if (style.colorScheme !== 'dark' || style.backgroundColor !== 'rgb(12, 16, 22)' ||
      style.color !== 'rgb(237, 242, 248)' || getComputedStyle(surface).backgroundColor !== 'rgb(21, 27, 35)' ||
      getComputedStyle(root.getElementById('refresh')).colorScheme !== 'dark' ||
      document.documentElement.style.colorScheme !== (dark ? 'light' : 'dark'))
    return fail('Panel contrast changed with host theme');
  next({ view: tab, width, mode });
}
"""
)

# Mask only the marks in this fixture. A mask must survive a scheduled redraw.
TOGGLE_MARKS = """
const [selector, hidden] = arguments;
const done = arguments[arguments.length - 1];
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.getElementById('fixture-mark-mask')?.remove();
if (hidden) {
  // Keep the mask on the shadow root across redraws, not on retired SVG nodes.
  const mask = document.createElement('style');
  mask.id = 'fixture-mark-mask';
  mask.textContent = `${selector} { visibility: hidden !important; }`;
  root.append(mask);
}
requestAnimationFrame(() => requestAnimationFrame(() => {
  const nodes = Array.from(root.querySelectorAll(selector));
  const expected = hidden ? 'hidden' : 'visible';
  const boxes = nodes.map(node => {
    const {left, top, right, bottom} = node.getBoundingClientRect();
    return {left, top, right, bottom};
  });
  done({ boxes, correct: nodes.every(node => getComputedStyle(node).visibility === expected) });
}));
"""

# Compare decoded pixels in the union of the marks' visible bounds. Re-encoding
# a PNG or changing an unrelated part of the window must not affect the test.
COMPARE = """
function measure(before, hidden, after, width, height, boxes) {
  const included = new Uint8Array(width * height);
  for (const {left, top, right, bottom} of boxes) {
    const x0 = Math.max(0, Math.floor(left)), x1 = Math.min(width, Math.ceil(right));
    if (x1 <= x0) continue;
    for (let y = Math.max(0, Math.floor(top)); y < Math.min(height, Math.ceil(bottom)); y++) {
      included.fill(1, y * width + x0, y * width + x1);
    }
  }
  // Apply the same 8-bit contrast threshold to both comparisons. Raster
  // variation never counts as a painted pixel, even below this threshold.
  const contrast = 16;
  let changed = 0, unstable = 0, outside = 0, maxDrift = 0;
  for (let i = 0; i < included.length; i++) {
    const offset = i * 4;
    let delta = 0, drift = 0;
    for (let c = offset; c < offset + 4; c++) {
      delta = Math.max(delta, Math.abs(before[c] - hidden[c]));
      drift = Math.max(drift, Math.abs(before[c] - after[c]));
    }
    if (!included[i]) { if (drift) outside++; continue; }
    maxDrift = Math.max(maxDrift, drift);
    if (drift >= contrast) unstable++;
    if (drift === 0 && delta >= contrast) changed++;
  }
  return { changed, unstable, outside, maxDrift };
}
const [images, width, height, boxes, done] = arguments;
async function decode(data) {
  const img = new Image();
  img.src = 'data:image/png;base64,' + data;
  await img.decode();
  if (img.naturalWidth !== width || img.naturalHeight !== height) throw Error('Capture dimensions');
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d', { willReadFrequently: true });
  context.drawImage(img, 0, 0);
  return context.getImageData(0, 0, width, height).data;
}
Promise.all(images.map(decode)).then(pixels => done(measure(...pixels, width, height, boxes)))
  .catch(() => done({ error: 'Could not decode the captured viewport' }));
"""


def save_capture(path: Path, image: bytes) -> None:
    """A later fixture must never replace evidence from an earlier one."""
    with path.open("xb") as target:
        target.write(image)


def screenshot(root, session, width, height):
    # Individual checks can change tabs or controls after the layout check.
    # Read the shadow tree again in case a transition was replaced mid-flight.
    settled = request(
        root,
        session + "/execute/async",
        {
            "script": WAIT_FOR_STILL_PANEL
            + """
              const done = arguments[0];
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              waitForStillPanel(root).then(done);
            """,
            "args": [],
        },
    )
    if settled is not True:
        raise AssertionError("Panel still animating at capture time")
    return capture_viewport(root, session, width, height)


def capture_viewport(root, session, width, height):
    """Validate the image dimensions independently of the page under test."""
    raw = base64.b64decode(request(root, session + "/screenshot"), validate=True)
    if (
        len(raw) < 5000
        or raw[:8] != b"\x89PNG\r\n\x1a\n"
        or struct.unpack_from(">II", raw, 16) != (width, height)
    ):
        raise ValueError("Invalid viewport capture")
    return raw


ACCESSIBILITY = """
const next = arguments[arguments.length - 1];
document.documentElement.style.fontSize = '125%';
const panel = loadFixture('coverage', false);
const root = panel.shadowRoot;
const fail = reason => next({error: reason});
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches ||
      parseFloat(getComputedStyle(document.documentElement).fontSize) < 20) return fail('Preferences missing');
  const tabs = [...root.querySelectorAll('[role=tab]')];
  if (tabs.length !== 5) return fail('Missing tabs');
  const rail = root.querySelector('#view-scroll');
  const back = root.querySelector('#views-back');
  const forward = root.querySelector('#views-next');
  const disabled = button => button.getAttribute('aria-disabled') === 'true';
  await frame();
  if (forward.hidden || back.hidden || !disabled(back) || disabled(forward)) return fail('Missing tab controls');
  const seen = new Set();
  const wholeTabs = () => {
    const viewport = rail.getBoundingClientRect();
    const inset = parseFloat(getComputedStyle(rail).paddingLeft);
    let count = 0;
    for (const tab of tabs) {
      const box = tab.getBoundingClientRect();
      if (box.right <= viewport.left + inset + 1 || box.left >= viewport.right - inset - 1) continue;
      if (box.left < viewport.left + inset - 1 || box.right > viewport.right - inset + 1 ||
          tab.scrollWidth > tab.clientWidth + 1) return false;
      seen.add(tab.id);
      count++;
    }
    return count > 0;
  };
  if (!wholeTabs() || getComputedStyle(rail).scrollSnapType !== 'x mandatory')
    return fail('Tabs do not settle on complete labels');
  for (const button of [forward, back]) {
    button.focus();
    for (let i = 0; i < tabs.length && !disabled(button); i++) {
      const before = rail.scrollLeft;
      button.click();
      await frame();
      if (!wholeTabs()) return fail('A tab label was cut off after scrolling');
      if (before === rail.scrollLeft || root.activeElement !== button ||
          tabs[0].getAttribute('aria-selected') !== 'true') return fail('Tab scroll changed view or stalled');
    }
    if (!disabled(button) || seen.size !== tabs.length) return fail('Could not reach all five tabs');
    seen.clear();
    wholeTabs();
  }
  tabs[0].focus();
  for (const modifier of ['altKey', 'metaKey']) {
    for (const key of ['ArrowLeft', 'ArrowRight']) {
      const event = new KeyboardEvent('keydown', { key, [modifier]: true, bubbles: true, cancelable: true });
      if (!tabs[0].dispatchEvent(event) || root.activeElement !== tabs[0] ||
          tabs[0].getAttribute('aria-selected') !== 'true') return fail('History shortcut changed the view');
    }
  }
  for (let i = 0; i < tabs.length; i++) {
    const tab = tabs[i];
    if (i) {
      tabs[i-1].dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
      await frame();
      if (root.activeElement !== tab || tabs[i-1].getAttribute('aria-selected') !== 'true' ||
          root.getElementById(tabs[i-1].getAttribute('aria-controls')).hidden || !wholeTabs())
        return fail('Browsing loaded a view or clipped a tab ' + tab.id);
      tab.click();
    }
    await frame();
    if (root.activeElement !== tab || tab.getAttribute('aria-selected') !== 'true') return fail('Keyboard focus');
    const box = tab.getBoundingClientRect(), viewport = rail.getBoundingClientRect();
    const inset = parseFloat(getComputedStyle(rail).paddingLeft);
    if (!inset || box.left < viewport.left + inset - 1 || box.right > viewport.right - inset + 1 ||
        box.height !== viewport.height) return fail('Keyboard tab clipped ' + tab.id);
    if (document.documentElement.scrollWidth > innerWidth + 1) return fail('Page overflow ' + tab.id);
    for (const control of root.querySelectorAll('button, select, .action')) {
      if (!control.getClientRects().length) continue;
      if (getComputedStyle(control).transitionDuration !== '0s') return fail('Motion ' + control.id);
      if (control.matches('button, .action') && control.scrollWidth > control.clientWidth + 1) {
        return fail('Clipped label ' + control.id);
      }
    }
  }
  root.querySelector('#tab-sources').click();
  await frame();
  const region = root.querySelector('#paths-table');
  region.focus({preventScroll: true});
  root.querySelector('#coverage-title').closest('section').scrollIntoView({block:'center',behavior:'instant'});
  await frame();
  const row = root.querySelector('#coverage-rows tr');
  if (root.activeElement !== region || !row?.textContent.includes('1 of 2 entries loaded') ||
      !row.textContent.includes('Setup failed (1)') || !row.textContent.includes('Signal -77 to -52') ||
      !row.querySelector('.path-guide')?.getClientRects().length) return fail('Missing coverage guidance');
  const zha = row.querySelector('.mesh-action');
  if (zha?.getAttribute('href') !== '/config/integrations/integration/zha' || zha.offsetHeight < 44)
    return fail('Missing ZHA settings link');
  if (region.scrollWidth > region.clientWidth + 1) return fail('Receiver table overflows');
  for (const guide of region.querySelectorAll('.path-guide')) {
    if (guide.clientWidth < guide.closest('tr').clientWidth * .9 || guide.scrollWidth > guide.clientWidth + 1)
      return fail('Receiver guidance lost space to the source label');
  }
  for (const cell of row.cells) {
    if (!getComputedStyle(cell, '::before').content.includes(cell.dataset.label)) return fail('Missing field label');
  }
  if (!row.cells[1].textContent.includes('Signal -77 to -52 dBm') || row.cells[1].textContent.includes('Setup failed') ||
      !row.cells[2].textContent.includes('Partial coverage') || !row.cells[2].textContent.includes('Setup failed (1)'))
    return fail('Reading and setup status mixed');
  for (const cell of [row.cells[2], row.cells[3]]) {
    const range = document.createRange();
    const words = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
    while (words.nextNode()) {
      const node = words.currentNode;
      for (const match of node.data.matchAll(/[^ ]+/g)) {
        range.setStart(node, match.index);
        range.setEnd(node, match.index + match[0].length);
        if (range.getClientRects().length !== 1) return fail('Split word ' + match[0]);
      }
    }
  }
  const rect = region.getBoundingClientRect();
  if (rect.left < 0 || rect.right > innerWidth || rect.top < 0 || rect.bottom > innerHeight) return fail('Clipped region');
  next({tabs: tabs.length});
})().catch(err => fail(String(err)));
"""


PANEL_WAKE = """
const next = arguments[arguments.length - 1];
const panel = loadFixture('live', true);
const root = panel.shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  const calls = [];
  panel.hass = {user:{id:'fixture',is_admin:true}, themes:{darkMode:true}, connection:{},
    callWS: request => new Promise(resolve => calls.push({request,resolve}))};
  const reply = alarm => ({view:'summary',at:1800000000,alarm,power_sources:[],wifi_sources:[],
    ble:{state:'no_scanner'},trends:[]});
  calls[0].resolve(reply(true));
  await frame();
  const status = root.querySelector('#signal-status');
  const content = root.querySelector('#page-overview');
  if (!status.textContent.includes('Sustained') || !content.getClientRects().length)
    return next('Missing initial alarm');
  window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));
  document.dispatchEvent(new Event('freeze'));
  document.dispatchEvent(new Event('resume'));
  if (calls.length !== 1) return next('Requested a snapshot before pageshow');
  window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));
  await frame();
  if (calls.length !== 2 || calls[1].request.view !== 'summary' || content.getClientRects().length ||
      !status.textContent.includes('Updating') || root.querySelector('#as-of').textContent)
    return next('Stale reading visible or wrong refresh count after restore');
  calls[1].resolve(reply(null));
  await frame();
  if (!content.getClientRects().length || /Updating|Sustained/.test(status.textContent))
    return next('Restored panel did not recover');
  // Capture the display deadline as the reply arrives. The DOM suite
  // exercises the exact clock boundary without shortening real timeouts.
  const refresh = root.getElementById('refresh');
  refresh.click();
  const timers = [];
  const original = window.setTimeout;
  try {
    window.setTimeout = (fn, delay, ...args) => {
      if (delay === 8000) timers.push(() => fn(...args));
      return original(fn, delay, ...args);
    };
    calls[2].resolve(reply(true));
    await frame();
  } finally {
    window.setTimeout = original;
  }
  if (timers.length !== 1 || !status.textContent.includes('Sustained'))
    return next('Expected a new alarm and one display deadline');
  refresh.click();
  root.getElementById('go-sources').focus({preventScroll:true});
  timers[0]();
  window.scrollTo({top:0, behavior:'instant'});
  await frame();
  const strip = root.getElementById('strip');
  const detail = root.getElementById('signal-detail');
  if (calls.length !== 4 || refresh.getAttribute('aria-disabled') !== 'true' ||
      root.activeElement !== root.getElementById('tab-overview') ||
      content.getClientRects().length || root.getElementById('as-of').textContent ||
      strip.dataset.tone !== 'quiet' || !strip.hasAttribute('data-waiting') ||
      status.textContent !== 'Updating readings…' || detail.textContent !== 'Waiting for Home Assistant.' ||
      [strip, status, detail].some(node => !node.getClientRects().length ||
        node.scrollWidth > node.clientWidth + 1 || node.getBoundingClientRect().right > innerWidth + 1))
    return next('Expired alarm, lost focus, clipped message or extra request');
  panel.finishFixturePoll = async () => {
    calls[3].resolve(reply(null));
    await frame();
    timers[0]();
    return content.getClientRects().length > 0 && !strip.hasAttribute('data-waiting') &&
      !/Updating|Sustained/.test(status.textContent) && calls.length === 4;
  };
  next('ok');
})().catch(err => next(String(err)));
"""


BLE_RESET = """
const next = arguments[arguments.length - 1];
const captureScanner = arguments[0] === 'scanner';
const capturePause = arguments[0] === 'pause';
const root = loadFixture('ble-reset', true).shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  if (!root.querySelector('#overview-ble').textContent.includes('3 addresses seen since reset'))
    return next('Bluetooth overview implies a full minute');
  if (capturePause) {
    const link = root.querySelector('#ble-activity-link');
    link.focus();
    link.scrollIntoView({block:'center', behavior:'instant'});
    await frame();
    if (root.activeElement !== link || link.scrollWidth > link.clientWidth + 1 ||
        document.documentElement.scrollWidth > innerWidth + 1 ||
        !root.querySelector('#overview-ble').textContent.includes('1 of 2 scanning at last check'))
      return next('Scanner activity shortcut missing or clipped');
    return next('ok');
  }
  const count = root.querySelector('#ble-count-link');
  count.focus();
  if (root.activeElement !== count || count.scrollWidth > count.clientWidth + 1)
    return next('Bluetooth count shortcut clipped or missing');
  count.click();
  await frame();
  const title = root.querySelector('#ble-title');
  if (root.activeElement !== title || title.getBoundingClientRect().top < 40 ||
      root.querySelector('#ble-count').getBoundingClientRect().bottom > innerHeight)
    return next('Bluetooth shortcut missed the count');
  root.querySelector('#tab-overview').click();
  root.querySelector('#measure-scanner button').click();
  await frame();
  const reading = root.querySelector('[data-scanner-signal]');
  if (root.activeElement?.id !== 'paths-table' || !reading?.textContent.includes('BLE scanner 1') ||
      !reading.textContent.includes('-54 dBm') || reading.getBoundingClientRect().bottom < 40 ||
      reading.getBoundingClientRect().top > innerHeight)
    return next('Bluetooth signal shortcut missed its scanner');
  if (captureScanner) {
    const table = root.querySelector('#paths-table');
    const box = reading.getBoundingClientRect();
    const viewport = table.getBoundingClientRect();
    const details = reading.querySelector('.scanner-details');
    if (!details || details.clientWidth < table.clientWidth * 0.85)
      return next('Scanner details lost the full evidence column');
    if (details.querySelector('strong')?.textContent !== '-54 dBm' ||
        !details.textContent.includes('Received signal -54 dBm') ||
        !details.textContent.includes('Device TX power 0 dBm This saved value may be older than the report.'))
      return next('Received signal or saved device power missing');
    if (!reading.textContent.includes('Requested mode Auto Mode at check Active') ||
        !table.textContent.includes('Requested mode Auto Mode at check Passive'))
      return next('Requested and observed modes missing');
    if ([...details.querySelectorAll('dt, dd')].some(item => item.scrollWidth > item.clientWidth + 1) ||
        table.scrollWidth > table.clientWidth + 1)
      return next('Scanner fields overflow horizontally');
    if (box.top < Math.max(viewport.top, 40) - 1 || box.bottom > Math.min(viewport.bottom, innerHeight) + 1)
      return next('Scanner clipped ' + JSON.stringify({box, viewport, innerHeight}));
    return next('ok');
  }
  const status = root.querySelector('#ble-status');
  const section = status.closest('section');
  const banner = document.querySelector('.fixture').getBoundingClientRect().bottom;
  section.style.scrollMarginTop = banner + 'px';
  section.scrollIntoView({block: 'center', behavior: 'instant'});
  await frame();
  if (root.querySelector('#ble-title').getBoundingClientRect().top < banner ||
      root.querySelector('#ble-history').getBoundingClientRect().bottom > innerHeight)
    return next('Bluetooth heading or chart obscured');
  const activity = root.querySelector('#ble-activity');
  if (activity.hidden || activity.querySelector('dd')?.textContent !== '1 of 2' ||
      activity.querySelector('dt')?.textContent !== 'Scanning at last check' ||
      !activity.textContent.includes('1 paused while connecting') ||
      activity.scrollWidth > activity.clientWidth + 1 || activity.getBoundingClientRect().top < 40 ||
      !root.querySelector('#coverage-rows').textContent.includes('Paused while connecting'))
    return next('Bluetooth scanner activity missing or clipped');
  const support = root.querySelector('#ble-connections');
  if (support.hidden || support.querySelector('dd')?.textContent !== '1 of 2' ||
      support.querySelector('dt')?.textContent !== 'Connection support' ||
      !support.textContent.includes('Free slots') ||
      [...root.querySelectorAll('#scanner-summary dd')].some(cell => cell.scrollWidth > cell.clientWidth + 1) ||
      support.scrollWidth > support.clientWidth + 1 || support.getBoundingClientRect().top < 40 ||
      !root.querySelector('#coverage-rows').textContent.includes('Advertisements only') ||
      !root.querySelector('#coverage-rows').textContent.includes('Connections Supported'))
    return next('Bluetooth scanner capability summary missing or clipped');
  const label = root.querySelector('#ble-line-label');
  const output = root.querySelector('#ble-readout');
  const signalPath = root.querySelector('#ble-signal .ble-typical')?.getAttribute('d');
  if (signalPath?.match(/[ML]/g)?.join('') !== 'MML' ||
      !root.querySelector('#ble-history-note').textContent.includes('scanner coverage changes'))
    return next('Bluetooth chart joined readings from different scanners');
  if (label.textContent !== 'One report per reading' || !root.querySelector('#ble-peak-key').hidden ||
      root.querySelector('#ble-signal .ble-strongest') || !root.querySelector('#ble-signal .ble-typical') ||
      root.querySelectorAll('#ble-signal .trend-point').length !== 1 ||
      !output.textContent.endsWith('1\u00a0report -78\u00a0dBm') || output.textContent.split('dBm').length !== 2 ||
      output.textContent !== root.querySelector('#ble-cursor').getAttribute('aria-valuetext') ||
      label.scrollWidth > label.clientWidth + 1 || output.scrollWidth > output.clientWidth + 1)
    return next('Duplicate or clipped single-report Bluetooth signal');
  const previous = root.querySelector('#ble-previous');
  const forward = root.querySelector('#ble-next');
  const latest = root.querySelector('#ble-latest');
  const slider = root.querySelector('#ble-cursor');
  if (previous.hidden || previous.disabled || !forward.disabled || [previous, forward, latest].some(button =>
      button.scrollWidth > button.clientWidth + 1 || button.getBoundingClientRect().height < 44))
    return next('Bluetooth change controls unavailable or clipped');
  previous.click();
  if (root.activeElement !== slider || slider.value !== '1' || !previous.disabled ||
      !output.textContent.includes('Scanner coverage changed') || output.scrollWidth > output.clientWidth + 1)
    return next('Could not inspect a scanner change');
  slider.value = '0';
  slider.dispatchEvent(new Event('input'));
  forward.click();
  if (root.activeElement !== slider || slider.value !== '1' || !forward.disabled)
    return next('Could not return to the scanner change');
  latest.click();
  if (slider.value !== '2' || latest.getBoundingClientRect().bottom + 6 > output.getBoundingClientRect().top)
    return next('Bluetooth focus outline crowds the time readout');
  const txLink = root.querySelector('#ble-tx-link');
  if (txLink.hidden || txLink.textContent !== 'View transmit power' || txLink.getBoundingClientRect().height < 44 ||
      txLink.scrollWidth > txLink.clientWidth + 1)
    return next('Bluetooth TX shortcut missing or clipped after reset');
  if (!status.textContent.includes('one-minute count restarted after a gap') ||
      !root.querySelector('#ble-count-label').textContent.includes('since reset') ||
      root.querySelector('#ble-count').textContent !== '3' ||
      document.documentElement.scrollWidth > innerWidth + 1 ||
      [...root.querySelectorAll('.ble-stats dt, .ble-stats dd')].some(cell =>
        cell.scrollWidth > cell.clientWidth + 1 || cell.getBoundingClientRect().bottom > innerHeight))
    return next('Bluetooth timing notice or summary clipped');
  next('ok');
})().catch(err => next(String(err)));
"""


WIFI_RELAY = """
const next = arguments[arguments.length - 1];
const root = loadFixture('relay-links', true).shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  root.querySelector('#measure-link button').click();
  await frame();
  const region = root.querySelector('#wifi-link-table');
  const row = region.querySelector('[data-link-signal]');
  const box = row.getBoundingClientRect();
  if (root.activeElement !== region || !row.textContent.includes('Relay studio-upstairs') ||
      !row.textContent.includes('Check started') || !row.textContent.includes('Average ACK -71 dBm') ||
      !row.textContent.includes('Over 20 s 2 retries · 0 failures') || !region.textContent.includes('Home Assistant') ||
      !row.textContent.includes('Driver totals 107 retries · 5 failures') || row.querySelectorAll('.link-counts dd').length !== 2 ||
      box.top < 40 || box.bottom > innerHeight + 1 || region.scrollWidth > region.clientWidth + 1 ||
      [...row.cells].some(cell => cell.scrollWidth > cell.clientWidth + 1))
    return next('Relay station clipped or shortcut missed');
  next('ok');
})().catch(err => next(String(err)));
"""


WIFI_CHAINS = """
const next = arguments[arguments.length - 1];
document.documentElement.style.fontSize = '125%';
const root = loadFixture('chains', true).shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  root.querySelector('#go-sources').click();
  await frame();
  const region = root.querySelector('#wifi-link-table');
  const row = region.querySelector('[data-link-signal]');
  const box = row.getBoundingClientRect();
  const bounds = region.getBoundingClientRect();
  const missing = region.querySelector('.link-state');
  if (!missing || missing.colSpan !== 2 || missing.headers !== 'link-signal link-counters' ||
      !root.querySelector('#ble-stats').hidden || !root.querySelector('#ble-status').textContent.includes('No scanners found'))
    return next('Missing connection or scanner state was replaced by placeholder readings');
  const coverage = root.querySelector('#wifi-link-status');
  if (coverage.hidden || !coverage.textContent.includes('Home Assistant shows 4 of 7 managed interfaces.') ||
      coverage.scrollWidth > coverage.clientWidth + 1)
    return next('Partial link coverage is missing or clipped');
  if (root.activeElement !== region || !row.textContent.includes('Chain 3 average -75 dBm') ||
      !row.textContent.includes('Chain 0 latest -64 dBm') ||
      !row.textContent.includes('Idle at check: 824 ms') || !row.textContent.includes('Beacon average -70 dBm') ||
      !row.textContent.includes('Last ACK -63 dBm') || !row.textContent.includes('Average ACK -66 dBm') ||
      root.querySelector('#wifi-link-note').hidden ||
      !root.querySelector('#wifi-link-help').textContent.includes('driver doesn’t say when it measured') ||
      row.cells[2].textContent !== 'Not reported' || row.querySelectorAll('.link-readings dd').length !== 6 ||
      [...row.querySelectorAll('.link-readings dd')].some(value => value.scrollWidth > value.clientWidth + 1) ||
      document.documentElement.scrollWidth > innerWidth + 1 || region.scrollWidth > region.clientWidth + 1 ||
      box.top < Math.max(40, bounds.top) - 1 || box.bottom > Math.min(innerHeight, bounds.bottom) + 1)
    return next('Local link row clipped or shortcut missed');
  for (const cell of row.cells) {
    if (cell.scrollWidth > cell.clientWidth + 1 || !getComputedStyle(cell, '::before').content.includes(cell.dataset.label) ||
        root.getElementById(cell.headers).textContent !== cell.dataset.label) return next('Missing local link heading');
  }
  next('ok');
})().catch(err => next(String(err)));
"""


WIFI_NOISE = """
const next = arguments[arguments.length - 1];
document.documentElement.style.fontSize = '125%';
const root = loadFixture('noise', true).shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  const preview = root.querySelector('#noise-preview');
  const buttons = Array.from(root.getElementById('noise-list').children);
  const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
  const aligned = buttons.every(button => {
    const value = button.querySelector('strong');
    const frequency = button.querySelector('small');
    return value.getBoundingClientRect().bottom <= frequency.getBoundingClientRect().top + 1 &&
      Math.abs(value.getBoundingClientRect().right - buttons[0].querySelector('strong').getBoundingClientRect().right) <= 1 &&
      value.clientHeight <= parseFloat(getComputedStyle(value).lineHeight) + 1;
  });
  if (innerWidth !== 320 || !fits(document.documentElement) || !fits(preview) ||
      buttons.length !== 3 || !aligned || !buttons.every(fits) || preview.querySelector('meter') ||
      root.getElementById('noise-source').textContent !== 'Source · studio-upstairs' ||
      buttons.some(button => button.textContent.includes('studio-upstairs')) ||
      !buttons[1].getAttribute('aria-label')?.includes('studio-upstairs / radio-2') ||
      !/915[.,]005 MHz/.test(buttons[1].textContent) || !/-88[.,]25 dBm/.test(buttons[1].textContent))
    return next('Missing or clipped noise measurements');
  buttons[1].focus();
  preview.scrollIntoView({block:'center', behavior:'instant'});
  await frame();
  const box = preview.getBoundingClientRect();
  if (root.activeElement !== buttons[1] || box.top < 40 || box.bottom > innerHeight)
    return next('Noise reading outside viewport');
  next('ok');
})().catch(err => next(String(err)));
"""


WIFI_AIRTIME_REFRESH = """
const [step, done] = arguments;
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const field = get('wifi-airtime-frequency');
const bars = get('wifi-airtime-bars');
root.scenario.step = step;
get('refresh').click();
requestAnimationFrame(() => requestAnimationFrame(() => {
  if (root.activeElement !== field || get('wifi-select').value !== 'studio-upstairs:radio-1')
    return done('Airtime lost the focused frequency or switched adapters');
  if (step === 'back') {
    return done(field.value === '5955' && bars.querySelector('meter')?.value === 425
      ? 'ok' : 'Returning frequency did not restore the chosen radio');
  }
  if (step === 'single' && (field.options.length !== 2 || field.options[1].value !== '915.005'))
    return done('The remaining channel is not available in the picker');
  const plot = get('wifi-airtime');
  const note = get('wifi-airtime-note');
  plot.scrollIntoView({block:'center', behavior:'instant'});
  const style = getComputedStyle(field);
  const ring = parseFloat(style.outlineOffset) + parseFloat(style.outlineWidth);
  const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
  done(!field.value && field.selectedOptions[0]?.disabled && !bars.childElementCount &&
    /5,?955 MHz is no longer/.test(note.textContent) && ring > 0 &&
    note.getBoundingClientRect().top > field.getBoundingClientRect().bottom + ring &&
    [document.documentElement, plot, field, note].every(fits)
    ? 'ok' : 'Missing channel left stale bars or an unreadable frequency message');
}));
"""

WIFI_COUNTS = """
const next = arguments[arguments.length - 1];
document.documentElement.style.fontSize = '125%';
const root = loadFixture('wifi-counts', true).shadowRoot;
const get = id => root.getElementById(id);
(async () => {
  await document.fonts.ready;
  await new Promise(resolve => requestAnimationFrame(resolve));
  get('wifi-count-title').click();
  const buttons = [...get('wifi-count-rows').children];
  if (!get('wifi-counts').open || buttons.length !== 2 ||
      get('wifi-count-title').innerText !== 'Compare 2 interfaces' ||
      !get('signal-detail').textContent.includes('same access point') ||
      get('wifi-count-host').textContent !== 'Home Assistant' ||
      buttons.some((button, i) => button.firstElementChild.textContent !== 'Radio ' + (i + 1)) ||
      buttons.reduce((total, b) => total + Number(b.lastElementChild.textContent), 0) !==
        parseInt(get('overview-wifi').textContent, 10)) return next('Inconsistent Wi-Fi totals');
  buttons[1].focus();
  get('wifi-counts').scrollIntoView({block:'center', behavior:'instant'});
  await new Promise(resolve => requestAnimationFrame(resolve));
  if (root.activeElement !== buttons[1] || get('wifi-counts').getBoundingClientRect().top < 40 ||
      buttons[1].getBoundingClientRect().bottom > innerHeight ||
      ![document.documentElement, ...buttons].every(el => el.clientWidth && el.scrollWidth <= el.clientWidth + 1))
    return next('Wi-Fi count controls clipped');
  next('ok');
})().catch(err => next(String(err)));
"""


WIFI_PARTIAL = """
const next = arguments[arguments.length - 1];
document.documentElement.style.fontSize = '125%';
const root = loadFixture('partial-cache', false).shadowRoot;
(async () => {
  await document.fonts.ready;
  await new Promise(resolve => requestAnimationFrame(resolve));
  const bars = [...root.querySelectorAll('#overview-wifi-bars li')];
  const segments = key => root.querySelector('#trend .trend-' + key).getAttribute('d').match(/M/g).length;
  if (segments('wifi') !== 3 || segments('ble') !== 1 ||
      !root.querySelector('#trend-note').textContent.includes('a source changes or resumes reporting'))
    return next('Wi-Fi history should split at a missing reading and a change of interfaces');
  const previous = root.querySelector('#trend-previous');
  if (previous.hidden || previous.disabled) return next('Missing Wi-Fi change button');
  const context = root.querySelector('#trend-coverage');
  previous.click();
  if (root.activeElement !== root.querySelector('#trend-cursor') || root.activeElement.value !== '70' ||
      context.hidden || !context.textContent.includes('This count excludes 1 Wi-Fi interface.') ||
      !root.activeElement.getAttribute('aria-valuetext').includes(context.textContent) ||
      !root.querySelector('#trend-readout').textContent.includes('Wi-Fi sources changed'))
    return next('Wrong Wi-Fi change selected');
  const slider = root.querySelector('#trend-cursor');
  slider.value = '0';
  slider.dispatchEvent(new Event('input'));
  root.querySelector('#trend-next').click();
  if (root.activeElement !== slider || slider.value !== '70')
    return next('Could not return to the Wi-Fi change');
  root.querySelector('#trend-latest').click();
  if (context.hidden || !context.textContent.includes('This count excludes 2 Wi-Fi interfaces.'))
    return next('Previous omissions followed the slider back to the latest report');
  const legible = row => {
    const label = row.querySelector('span').firstChild;
    const start = label.data.indexOf('Channel');
    if (start < 0) return false;
    const word = document.createRange();
    word.setStart(label, start);
    word.setEnd(label, start + 'Channel'.length);
    const meter = row.querySelector('meter').getBoundingClientRect();
    return word.getClientRects().length === 1 && meter.width >= row.clientWidth - 1 &&
      meter.top >= row.querySelector('.bar-detail').getBoundingClientRect().bottom;
  };
  if (bars.length !== 3 || !bars.every(legible))
    return next('Narrow Wi-Fi chart split a channel name or shortened its meter');
  const link = root.querySelector('#wifi-cache-link');
  link.focus();
  link.scrollIntoView({block:'center', behavior:'instant'});
  await new Promise(resolve => requestAnimationFrame(resolve));
  if (root.activeElement !== link || link.textContent !== 'Check missing results for Radio 2' ||
      !root.querySelector('#overview-wifi').textContent.includes('saved Wi-Fi results') ||
      root.querySelector('#overview-wifi-limit').textContent !== '2 interfaces not shown' ||
      root.querySelector('#overview-wifi-limit').getBoundingClientRect().bottom > link.getBoundingClientRect().top + 1 ||
      root.querySelector('#overview-wifi-limit').offsetHeight === 0 ||
      !root.querySelector('#overview-wifi-plot').textContent.includes('Radio 1') ||
      ![document.documentElement, link, link.parentElement].every(el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1))
    return next('Partial Wi-Fi coverage lost a report, keyboard focus or mobile fit');
  next('ok');
})().catch(err => next(String(err)));
"""


WIFI_RADIO = """
const next = arguments[arguments.length - 1];
document.documentElement.style.fontSize = '125%';
const secondary = arguments[0];
const root = loadFixture(secondary ? 'radio-secondary' : 'radio-timing', true).shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
  const check = plot => {
    const bars = Array.from(plot.querySelectorAll('meter'));
    const pages = plot.querySelector('#overview-band-pages');
    return (!pages || (pages.hidden && !pages.querySelector('output').textContent)) &&
      fits(plot) && bars.length === 3 && plot.textContent.includes('Radio activity') &&
      plot.textContent.includes('10 s between checks') && plot.textContent.includes('4.213 s') &&
      bars[2].getAttribute('aria-label') === 'Scan time for the whole radio' &&
      bars.every((bar, i) => bar.max === 10000 && bar.value === [4213, 0, 185][i] &&
        bar.getBoundingClientRect().width > 100) &&
      Array.from(plot.querySelectorAll('li, span')).every(fits);
  };
  const preview = root.querySelector('#overview-wifi-plot');
  const shortcut = root.querySelector(secondary ? '#wifi-radio-link' : '#go-sources');
  if (!fits(document.documentElement) || !fits(shortcut) ||
      (secondary ? preview.dataset.kind !== 'channels' : !check(preview)))
    return next('Missing or clipped Wi-Fi preview or shortcut');
  shortcut.click();
  await frame();
  const plot = root.querySelector('#wifi-radio');
  plot.scrollIntoView({block:'center', behavior:'instant'});
  await frame();
  if (!root.querySelector('#wifi-method').textContent.includes('didn’t request a scan') ||
      !check(plot) || !fits(document.documentElement) || root.activeElement?.id !== 'wifi-title' ||
      plot.getBoundingClientRect().top < 40 || plot.getBoundingClientRect().bottom > innerHeight)
    return next('Missing focus or clipped whole-radio chart');
  if (secondary && root.querySelector('#wifi-observer').textContent !== 'Home Assistant / Radio 2')
    return next('Secondary timing shortcut selected the wrong adapter');
  if (secondary) {
    const picker = root.querySelector('#wifi-select');
    const label = picker.selectedOptions[0].text;
    const context = document.createElement('canvas').getContext('2d');
    context.font = getComputedStyle(picker).font;
    if (label !== 'Radio 2 · Timing' || context.measureText(label).width + 48 > picker.clientWidth)
      return next('Secondary radio label does not fit the source picker');
    root.querySelector('#tab-overview').click();
    const link = root.querySelector('#wifi-airtime-link');
    await frame();
    if (!fits(link) || !link.textContent.includes('5,180 MHz') || link.getBoundingClientRect().height < 44)
      return next('Clipped or missing channel airtime shortcut');
    link.click();
    await frame();
    const bars = root.querySelectorAll('#wifi-airtime meter');
    if (picker.value !== 'Home Assistant:Radio 3' || root.activeElement?.id !== 'wifi-title' ||
        !plot.hidden || bars.length !== 2 || bars[0].value !== 0 || bars[1].value !== 73 ||
        bars[1].max !== 500 || !fits(document.documentElement))
      return next('Channel timing mixed with whole-radio data');
    root.querySelector('#tab-overview').click();
    shortcut.click();
    await frame();
    plot.scrollIntoView({block:'center', behavior:'instant'});
    await frame();
  }
  next('ok');
})().catch(err => next(String(err)));
"""

WIFI_FOCUS = """
const next = arguments[arguments.length - 1];
const scenario = {};
const root = loadFixture('wifi-focus', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  get('tab-sources').click();
  await frame();
  function focus(id) {
    get(id).focus();
    if (root.activeElement !== get(id)) throw Error('Cannot focus ' + id);
  }
  async function check(step, id) {
    scenario.step = step;
    get('refresh').click();
    await frame();
    await frame();
    const target = get(id);
    const box = target.getBoundingClientRect();
    if (root.activeElement !== target || !box.width || box.top >= innerHeight || box.bottom <= 40 ||
        document.documentElement.scrollWidth > innerWidth + 1)
      throw Error(step + ': expected visible ' + id + ', got ' + root.activeElement?.id);
  }
  focus('wifi-table');
  await check('stale', 'wifi-empty');
  if (!get('wifi-empty').textContent.includes('out of date')) throw Error('Missing expiry reason');
  await check('restored', 'wifi-table');
  focus('wifi-select');
  await check('single', 'wifi-title');
  if (!get('wifi-control').hidden || get('wifi-observer').textContent !== 'Home Assistant / Radio 1')
    throw Error('A single source needs a name without a menu');
  await check('restored', 'wifi-title');
  focus('wifi-select');
  await check('removed', 'wifi-empty');
  focus('wifi-antennas');
  await check('bands', 'wifi-hardware-title');
  focus('wifi-hardware-table');
  await check('expired', 'wifi-hardware-title');
  if (!get('wifi-hardware-status').textContent.includes('out of date')) throw Error('Missing inventory reason');
  await check('disabled', 'wifi-title');
  next('ok');
})().catch(err => next(String(err)));
"""


def pick_chart(post, width, chart, fraction, vertical=0.5):
    """Use a native pointer action inside the chart's plotted area."""
    position = post(
        "/execute/async",
        {
            "script": WAIT_FOR_STILL_PANEL
            + """
const [id, fraction, vertical, done] = arguments;
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const plot = root.getElementById(id);
plot.scrollIntoView({block: 'center', behavior: 'instant'});
waitForStillPanel(root).then(settled => {
  if (!settled) return done({id, error:'Chart still moving'});
  const grid = plot.querySelectorAll('.gridline');
  const box = plot.querySelector(id === 'mesh-tracks' ? '.mesh-band' : '.plot-target').getBoundingClientRect();
  if (grid.length) {
    const mid = grid[2].getBoundingClientRect();
    if (Math.abs(mid.left - box.left) > 1 || Math.abs(mid.width - box.width) > 1 ||
        Math.abs(mid.top - (box.top + box.height / 2)) > 1) return done({id, mid, box});
  }
  const x = Math.round(box.left + box.width * fraction), y = Math.round(box.top + box.height * vertical);
  delete plot.dataset.hit;
  const target = root.elementFromPoint(x, y);
  if (!plot.contains(target)) return done({x, y, box, target: target?.localName});
  plot.addEventListener('click', event => {
    plot.dataset.hit = [event.target.localName, event.clientX, event.clientY].join(',');
  }, {once: true, capture: true});
  done([x, y]);
});
""",
            "args": [chart, fraction, vertical],
        },
    )
    if not isinstance(position, list):
        raise AssertionError(f"{chart} target obscured at {width}px: {position}")
    return select_at(post, width, *position)


def select_at(post, width, x, y):
    """Press and release at a measured viewport position."""
    return pointer_actions(
        post,
        width,
        [
            {"type": "pointerMove", "x": x, "y": y, "duration": 0},
            {"type": "pointerDown", "button": 0},
            {"type": "pointerUp", "button": 0},
        ],
    )


def pointer_actions(post, width, actions):
    pointer = "touch" if width < 700 else "mouse"
    post(
        "/actions",
        {
            "actions": [
                {
                    "type": "pointer",
                    "id": f"history-{pointer}",
                    "parameters": {"pointerType": pointer},
                    "actions": actions,
                }
            ]
        },
    )
    return pointer


def check_event_pick(post, width):
    """Inspect saved power without moving the original event marker."""
    pointer = pick_chart(post, width, "event-trace", 6 / 16)
    for index, distance, delta in [(6, "1 MHz", 9), (7, "500 kHz", 19)]:
        if index == 7:
            press_key(post, "\ue014")  # Right
        result = post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const slider = root.getElementById('event-bin');
const chart = root.getElementById('event-trace');
return [root.activeElement === slider, slider.value, slider.getAttribute('aria-valuetext'),
  chart.querySelector('.hot').getAttribute('x1') !== chart.querySelector('.cursor').getAttribute('x1')];
""",
                "args": [],
            },
        )
        if (
            result[:2] != [True, str(index)]
            or (index == 7 and "2.436,5 MHz" not in result[2])
            or f"{distance} below the event frequency" not in result[2]
            or f"{delta} dB above baseline" not in result[2]
            or not result[3]
        ):
            raise AssertionError(f"Saved event {pointer} selection failed: {result}")
    print(f"PASS: saved spectrum by {pointer} and keyboard at {width}px")


def pick_history_time(post, width, chart, fraction, expected):
    """Tap a plotted time directly, then use its focused slider with the keyboard."""
    pointer = pick_chart(post, width, chart, fraction)
    result = post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const slider = root.getElementById(arguments[0]);
const chart = root.getElementById(arguments[1]);
const box = slider.getBoundingClientRect();
return [root.activeElement === slider && box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom + 5 &&
  box.bottom <= innerHeight - 5, slider.value, slider.getAttribute('aria-valuetext'), chart.dataset.hit];
""",
            "args": ["trend-cursor" if chart == "trend" else "ble-cursor", chart],
        },
    )
    if (
        result[:2] != [True, str(expected)]
        or "Selected" not in result[2]
        or not result[3]
    ):
        logs = post("/se/log", {"type": "browser"})
        raise AssertionError(
            f"{pointer} missed {chart} at {width}px: {result} {logs[:3]}"
        )
    print(f"PASS: {pointer} selected {chart} at {width} CSS pixels")
    return result[2]


def check_survey_peak(post, width, overlap=False, capture=None):
    """Jump to a measured peak with Enter and return to the exact bin with Space."""

    def inspect(script):
        return post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.getElementById('sweep-' + id);
          const slider = get('bin'), peak = get('peak'), back = get('back');
          const reading = slider.getAttribute('aria-valuetext');
          const fits = button => {
            const box = button.getBoundingClientRect();
            return box.height >= 44 && box.left >= 0 && box.right <= innerWidth &&
              box.top > 25 && box.bottom < innerHeight && button.scrollWidth <= button.clientWidth + 1;
          };
        """
                + script,
                "args": [overlap],
            },
        )

    before = inspect("return root.activeElement === slider && back.hidden && reading;")
    if not before or ("91.5 MHz · -51 dBFS" if overlap else "106.25 MHz") not in before:
        raise AssertionError(f"Unexpected origin for peak at {width}px: {before}")
    if not overlap:
        press_key(post, "\ue004", shift=True)  # Gap control.
        press_key(post, "\ue007")
        if not inspect("return !!get('chart').querySelector('.gap-marker');"):
            raise AssertionError("Gap selection unavailable before peak")
    press_key(post, "\ue004", shift=True)
    if not inspect("""
      return root.activeElement === peak && fits(peak) &&
        peak.getAttribute('aria-label').startsWith(peak.textContent);
    """):
        raise AssertionError(f"Survey peak missing or clipped at {width}px")
    press_key(post, "\ue007")
    if not inspect("""
      return root.activeElement === slider && !back.hidden && !get('chart').querySelector('.gap-marker') &&
        get('reading').textContent === reading && (arguments[0]
          ? reading.includes('91.5 MHz · -40 dBFS') && back.textContent === 'Back to 91.5 MHz in segment 1'
          : reading.includes('111.5 MHz · -45 dB relative') && back.textContent === 'Back to 106.25 MHz');
    """):
        raise AssertionError(
            f"Survey peak lost its scope or return action at {width}px"
        )
    press_key(post, "\ue004")
    if not inspect("""
      back.scrollIntoView({block:'center', behavior:'instant'});
      const groups = [...back.children];
      return root.activeElement === back && fits(back) && groups.length === (arguments[0] ? 2 : 1) &&
        groups.every(group => {
          const line = document.createRange();
          line.selectNodeContents(group);
          return line.getClientRects().length === 1;
        });
    """):
        raise AssertionError(f"Survey return action missing or clipped at {width}px")
    if capture:
        capture()
    press_key(post, "\ue00d")
    if before != inspect(
        "return root.activeElement === slider && back.hidden && reading;"
    ):
        raise AssertionError(f"Survey return changed the reading at {width}px")
    print(
        f"PASS: survey peak and exact return at {width}px, overlapping readings={overlap}"
    )


def check_survey_picks(post, width, capture_gap=None):
    """Select a wide bin next to a narrow one, then inspect an unmeasured gap."""
    pointer = pick_chart(post, width, "sweep-chart", 17.25 / 22)
    for gap in (False, True):
        if gap:
            pick_chart(post, width, "sweep-chart", 0.5)
        result = post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById('sweep-' + id);
const hint = get('gap-key');
return [get('chart').dataset.hit, get('bin').value, get('reading').textContent,
        hint.textContent, root.activeElement === get('bin'), hint.scrollWidth <= hint.clientWidth + 1];
""",
                "args": [],
            },
        )
        hit, index, reading, note, focused, fits = result
        if not hit or index != "10" or "108 MHz · -68 dB relative" not in reading:
            raise AssertionError(f"{pointer} missed the 2 MHz survey bin: {result}")
        if gap:
            if "98–106 MHz Cursor unchanged" not in note or not fits:
                raise AssertionError(f"Unmeasured range missing or clipped: {result}")
        elif not focused or "Stripes" not in note:
            raise AssertionError(f"Lost survey controls: {result}")
    pick_chart(post, width, "sweep-chart", 16.25 / 22)
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.activeElement === root.getElementById('sweep-bin') &&
  root.getElementById('sweep-reading').textContent.includes('106.25 MHz') &&
  root.getElementById('sweep-gap-key').textContent.includes('Stripes');
""",
            "args": [],
        },
    ):
        raise AssertionError("Selecting a narrow bin did not restore survey controls")
    post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.getElementById('sweep-gap-next').focus({preventScroll: true});
""",
            "args": [],
        },
    )
    for selected in (True, False):
        press_key(post, "\ue007")
        if not post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById('sweep-' + id);
const marker = get('chart').querySelector('.gap-marker');
const bar = get('gaps').getBoundingClientRect();
const action = get('gap-next').getBoundingClientRect();
const label = get('gap-key').getBoundingClientRect();
if (root.activeElement !== get('gap-next') || bar.bottom > innerHeight || bar.top < 25 ||
    action.height < 44 || action.left < label.right || action.bottom <= label.top || action.top >= label.bottom ||
    get('gaps').scrollWidth > get('gaps').clientWidth + 1 ||
    !get('reading').textContent.includes('106.25 MHz')) return false;
if (!arguments[0]) return !marker && get('gap-next').textContent === 'Show gap';
const gap = get('chart').querySelector('.sweep-gap').getBBox();
return marker && Math.abs(marker.getBBox().x - gap.x) < 1 &&
  Math.abs(marker.getBBox().width - gap.width) < 1 &&
  getComputedStyle(marker).stroke !== 'none' && get('gap-next').textContent === 'Clear gap' &&
  get('gap-key').textContent === 'No readings 98–106 MHz Cursor unchanged' &&
  [...get('gap-key').children].every(unit => {
    const line = document.createRange();
    line.selectNodeContents(unit);
    return line.getClientRects().length === 1;
  });
""",
                "args": [selected],
            },
        ):
            raise AssertionError(
                f"Gap outline or keyboard selection failed at {width}px"
            )
        if selected and capture_gap:
            capture_gap()
    press_key(post, "\ue004")  # Tab back to the frequency slider
    check_survey_peak(post, width)
    print(
        f"PASS: {pointer} selected unequal survey bins and preserved a gap at {width}px"
    )


def check_survey_refresh(post, width):
    """Keep the original bin and gap as earlier segments arrive and leave."""
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const scenario = {};
const root = loadFixture('survey', true, scenario).shadowRoot;
const get = id => root.getElementById('sweep-' + id);
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
const refresh = async () => { root.getElementById('refresh').click(); await frame(); };
(async () => {
  await frame();
  root.getElementById('tab-surveys').click();
  await frame();
  const slider = get('bin'), gap = get('gap-next');
  slider.value = '8';
  slider.dispatchEvent(new Event('input'));
  gap.focus();
  gap.click();
  const matches = index => slider.value === String(index) &&
    get('reading').textContent.includes('106.25 MHz · -74 dB relative') &&
    get('reading').textContent === slider.getAttribute('aria-valuetext') &&
    get('gap-key').textContent.includes('98–106 MHz') &&
    gap.textContent === 'Clear gap' && !!get('chart').querySelector('.gap-marker');
  if (!matches(8)) return 'missing original bin or gap';
  scenario.extraRange = true;
  slider.value = '0';
  await refresh();
  if (!matches(10) || !get('gap-key').textContent.startsWith('Gap 2 of 2') ||
      root.activeElement !== gap || !get('peak').textContent.includes('80.5 MHz')) return 'new range moved selection';
  const now = Date.now;
  try {
    Date.now = () => now() + 8001;
    get('peak').click();
  } finally {
    Date.now = now;
  }
  if (!root.getElementById('readings').hidden || !matches(10)) return 'accepted a delayed jump';
  scenario.extraRange = false;
  await refresh();
  if (root.getElementById('readings').hidden || !matches(8)) return 'recovery lost selection';
  const first = get('peak');
  first.focus();
  first.addEventListener('keydown', e => {
    if (e.isTrusted && e.key === ' ') scenario.space = true;
  }, {once:true});
  window.surveyPress = {root, get, slider, first, scenario, matches, refresh};
  return 'ok';
})().then(done).catch(error => done(String(error)));
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Survey refresh at {width}px. {result}")
    print(
        f"PASS: Survey kept its frequency and gap after a new range and a delayed peak jump at {width}px"
    )
    check_survey_press(post, width)


def check_survey_press(post, width):
    """Release Space and a pointer after a refresh changes a survey action."""

    def hold_space_over_refresh():
        send_keys(post, [("keyDown", "\ue00d")])
        try:
            add_range()
        finally:
            send_keys(post, [("keyUp", "\ue00d")])

    def add_range():
        post(
            "/execute/async",
            {
                "script": """
const [done] = arguments;
const {scenario, refresh} = window.surveyPress;
scenario.extraRange = true;
refresh().then(() => requestAnimationFrame(() => done(true)));
""",
                "args": [],
            },
        )

    hold_space_over_refresh()
    position = post(
        "/execute/sync",
        {
            "script": """
const state = window.surveyPress;
const {get, first, root, slider, matches, scenario, refresh} = state;
const second = state.second = get('peak');
if (!scenario.space || first.isConnected || root.activeElement !== slider || !matches(10) ||
    !second.textContent.includes('80.5 MHz')) return null;
second.scrollIntoView({block:'center',behavior:'instant'});
const box = second.getBoundingClientRect();
const x = Math.round(box.left + box.width/2), y = Math.round(box.top + box.height/2);
second.addEventListener('pointerdown', e => {
  if (!e.isTrusted) return;
  scenario.pointer = e.pointerType;
  document.addEventListener('pointerup', up => {
    scenario.released = up.isTrusted && up.pointerId === e.pointerId && !second.isConnected;
  }, {capture:true, once:true});
  scenario.extraRange = false;
  refresh();
}, {once:true});
return second.contains(root.elementFromPoint(x,y)) ? [x,y] : null;
""",
            "args": [],
        },
    )
    if not position:
        raise AssertionError(
            f"A held key followed a different survey peak at {width}px"
        )
    x, y = position
    pointer = pointer_actions(
        post,
        width,
        [
            {"type": "pointerMove", "x": x, "y": y, "duration": 0},
            {"type": "pointerDown", "button": 0},
            {"type": "pause", "duration": 250},
            {"type": "pointerUp", "button": 0},
        ],
    )
    result = post(
        "/execute/async",
        {
            "script": """
const [pointer, done] = arguments;
const {root, get, second, slider, scenario, matches} = window.surveyPress;
requestAnimationFrame(() => {
  const peak = get('peak');
  if (scenario.pointer !== pointer || !scenario.released || second.isConnected || !matches(8) ||
      !peak.textContent.includes('111.5 MHz') || !get('back').hidden)
    return done([scenario.pointer, scenario.released, second.isConnected, slider.value, peak.textContent]);
  peak.focus();
  done(root.activeElement === peak);
});
""",
            "args": [pointer],
        },
    )
    if result is not True:
        raise AssertionError(
            f"Survey peak moved during {pointer} at {width}px. {result}"
        )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const state = window.surveyPress;
const {root, get, slider, scenario} = state;
if (root.activeElement !== slider || !get('reading').textContent.includes('111.5 MHz') ||
    get('back').textContent !== 'Back to 106.25 MHz') return false;
const gap = state.gap = get('gap-next');
gap.focus();
gap.addEventListener('keydown', e => {
  scenario.gapKey = e.isTrusted && e.key === ' ';
}, {once:true});
return root.activeElement === gap && gap.textContent === 'Show gap';
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Fresh peak jump failed after a replacement at {width}px")
    hold_space_over_refresh()
    if not post(
        "/execute/sync",
        {
            "script": """
const {root, get, gap, slider, scenario} = window.surveyPress;
delete window.surveyPress;
if (!scenario.gapKey || gap.isConnected || root.activeElement !== slider ||
    get('chart').querySelector('.gap-marker') || !get('reading').textContent.includes('111.5 MHz')) return false;
get('gap-next').focus();
return root.activeElement === get('gap-next');
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Held Space followed a different gap at {width}px")
    press_key(post, "\ue00d")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.getElementById('sweep-gap-key').textContent.includes('82–90 MHz') &&
  root.getElementById('sweep-reading').textContent.includes('111.5 MHz');
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Fresh gap selection failed at {width}px")
    position = post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const button = root.getElementById('sweep-gap-next');
button.scrollIntoView({block:'center', behavior:'instant'});
const box = button.getBoundingClientRect();
const x = Math.round(box.left + box.width/2), y = Math.round(box.top + box.height/2);
return button.contains(root.elementFromPoint(x,y)) ? [x,y] : null;
""",
            "args": [],
        },
    )
    if not position:
        raise AssertionError(f"Next gap was obscured at {width}px")
    select_at(post, width, *position)
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.getElementById('sweep-gap-key').textContent.includes('98–106 MHz') &&
  root.getElementById('sweep-reading').textContent.includes('111.5 MHz');
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Fresh {pointer} missed Next gap at {width}px")
    print(
        f"PASS: Survey peak and gap ignored held actions and accepted fresh input ({pointer}, {width}px)"
    )


def check_live_marker(post, width, output, root, session):
    """Mark the strongest live bin and compare the first, keeping report 15 pinned."""

    def inspect(script):
        return post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.getElementById(id);
          const slider = get('bin'), toggle = get('marker-toggle');
          const marked = get('marker-value'), delta = get('marker-delta');
          const point = get('trace-marker'), row = get('marker-comparison');
          const reading = slider.getAttribute('aria-valuetext');
        """
                + script,
                "args": [],
            },
        )

    inspect("get('peak-jump').focus();")
    press_key(post, "\ue007")
    press_key(post, "\ue004")
    if not inspect("return root.activeElement === toggle && slider.value === '133';"):
        raise AssertionError(
            f"Marker unreachable from the frequency cursor at {width}px"
        )
    press_key(post, "\ue007")
    if not inspect("""
      return root.activeElement === slider && !row.hidden && point &&
        Math.abs(point.getBoundingClientRect().x + point.getBoundingClientRect().width / 2 -
          get('trace').querySelector('.cursor').getBoundingClientRect().x) < 1 &&
        delta.textContent.includes('Move the cursor');
    """):
        raise AssertionError(f"Marker missed the peak at {width}px")
    press_key(post, "\ue011")  # Home
    if not inspect("""
      slider.closest('.reading').scrollIntoView({block:'center', behavior:'instant'});
      const bounds = node => node.getBoundingClientRect();
      const oneLine = node => {
        const range = document.createRange();
        range.selectNodeContents(node);
        return range.getClientRects().length === 1;
      };
      return root.activeElement === slider && slider.value === '0' && point &&
        oneLine(slider.labels[0]) && oneLine(delta.firstElementChild) &&
        (innerWidth < 1000 || Math.abs(bounds(marked.querySelector('strong')).top - bounds(delta.firstElementChild).top) <= 2) &&
        bounds(marked).height >= 44 && marked.getAttribute('aria-label').startsWith(marked.textContent) &&
        bounds(marked).top >= bounds(slider).bottom + 7 &&
        bounds(point).width >= 10 && bounds(toggle).height >= 44 &&
        bounds(toggle).bottom + 5 <= bounds(slider).top &&
        get('heat-report').selectedIndex === 15 && get('heat-reading').textContent.includes('28 s ago') &&
        marked.textContent.includes('2,436.625 MHz · mean -56.9 dBFS') &&
        delta.textContent === 'Cursor 16.625 MHz lower · 26.1 dB weaker' &&
        reading === [get('cursor-value'), marked, delta].map(node => node.textContent).join(' · ') &&
        [marked, delta, toggle, row].every(node => node.scrollWidth <= node.clientWidth + 1) &&
        bounds(row).bottom < innerHeight && document.documentElement.scrollWidth <= innerWidth + 1;
    """):
        raise AssertionError(
            f"Live comparison clipped or mixed with history at {width}px"
        )
    size = "phone" if width == 320 else "desktop"
    save_capture(output / f"marker-{size}.png", screenshot(root, session, width, 1080))
    press_key(post, "\ue004")
    press_key(post, "\ue004")
    if not inspect("return root.activeElement === marked;"):
        raise AssertionError(f"Marked frequency unreachable at {width}px")
    press_key(post, "\ue007")
    if not inspect("""
      return root.activeElement === slider && slider.value === '133' && point &&
        get('heat-report').selectedIndex === 15 && delta.textContent.includes('Move the cursor');
    """):
        raise AssertionError(
            f"Marker return lost focus or changed history at {width}px"
        )
    press_key(post, "\ue011")
    press_key(post, "\ue004")
    press_key(post, "\ue00d")
    if not inspect("""
      return !point && row.hidden && !marked.textContent && !delta.textContent &&
        root.activeElement === slider && slider.value === '0' && get('heat-report').selectedIndex === 15 &&
        reading === get('cursor-value').textContent;
    """):
        raise AssertionError(
            f"Clearing the marker changed the selected bin at {width}px"
        )
    print(f"PASS: live marker and pinned history at {width}px")


def check_spectrum_picks(post, width):
    """Column 45 contains bins 67 and 68. In report 15, bin 68 is stronger."""
    pointer = pick_chart(post, width, "waterfall", 45.5 / 128, 14.5 / 28)
    for expected in ("waterfall", "trace"):
        if expected == "trace":
            pick_chart(post, width, "trace", 0.5)
        result = post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
return [root.activeElement?.id, get('heat-report').selectedIndex, Number(get('bin').value),
        get('heat-reading').textContent, get(arguments[0]).dataset.hit];
""",
                "args": [expected],
            },
        )
        focus, index, bin_index, text, hit = result
        correct = (
            focus == "heat-report"
            and bin_index == 68
            and "mean -74.7 dBFS · strongest in this column" in text
            if expected == "waterfall"
            else focus == "bin" and bin_index in (95, 96)
        )
        if not hit or not correct or index != 15 or "28 s ago" not in text:
            raise AssertionError(f"{pointer} missed {expected} at {width}px: {result}")
    press_key(post, "\ue014")  # Continue from the selected frequency with Right arrow.
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const bin = root.getElementById('bin');
return root.activeElement === bin && Number(bin.value) === arguments[0] + 1 &&
  root.getElementById('heat-report').selectedIndex === 15 &&
  root.getElementById('heat-reading').textContent.includes('28 s ago');
""",
            "args": [bin_index],
        },
    ):
        raise AssertionError(
            f"Keyboard lost the pinned report after {pointer} selection"
        )
    print(f"PASS: {pointer} selected waterfall peak and retained report at {width}px")


def check_activity_cursor(post, width, capture=None):
    """Read an actual gap and resume the newest sample using the keyboard."""
    result = post(
        "/execute/async",
        {
            "script": """
          const done = arguments[arguments.length - 1];
          const root = loadFixture('activity', true).shadowRoot;
          const get = id => root.getElementById(id);
          requestAnimationFrame(() => requestAnimationFrame(() => {
            const slider = get('trend-cursor');
            if (get('trend-wifi-value').textContent !== '31' || get('trend-ble-value').textContent !== '14' ||
                !get('trend-latest').disabled || get('measure-busy').textContent !== '18.2%' ||
                get('measure-noise').textContent !== '-94 dBm') return done(false);
            slider.focus();
            slider.value = '46';
            slider.dispatchEvent(new Event('input'));
            const fits = el => el.clientWidth && el.scrollWidth <= el.clientWidth + 1;
            done(root.activeElement === slider && !get('trend-latest').disabled &&
              get('trend-wifi-value').textContent === 'no reading' &&
              get('trend-readout').textContent.startsWith('Selected') &&
              slider.getAttribute('aria-valuetext').includes('Wi-Fi: no reading') &&
              ['trend-time','trend-body','measurements'].every(id => fits(get(id))) &&
              fits(document.documentElement));
          }));
        """,
            "args": [],
        },
    )
    if result is not True:
        raise AssertionError(f"Activity selection or measurement mismatch at {width}px")
    press_key(post, "\ue010")  # End, back to live readings
    press_key(post, "\ue004")  # Tab to Show gap
    press_key(post, "\ue007")  # Enter
    result = post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const slider = get('trend-cursor'), gap = get('trend-gap');
const speech = slider.getAttribute('aria-valuetext');
const fits = node => {
  const box = node.getBoundingClientRect();
  return box.height >= 44 && box.width >= 44 && node.scrollWidth <= node.clientWidth + 1 &&
    box.left >= 0 && box.right <= innerWidth + 1;
};
if (root.activeElement !== slider || slider.value !== '44' || !gap.disabled ||
    !speech.includes('Gap') || !speech.includes('Wi-Fi: no reading') ||
    !speech.includes('Bluetooth addresses: 10') || get('trend-ble-value').textContent !== '10' ||
    !get('trend-readout').textContent.includes('Gap') || get('trend-latest').disabled ||
    ![slider, gap, get('trend-latest')].every(fits)) return [slider.value, speech, root.activeElement?.id];
const preview = get('preview-update'), roster = get('roster-update');
const clock = new Intl.DateTimeFormat(undefined, {hour:'2-digit', minute:'2-digit', second:'2-digit'});
const snapshotMs = 1800000000 * 1000;
const updateTime = clock.format(snapshotMs);
const selectedTime = clock.format(snapshotMs - (114 - 44) * 10000);
const inside = node => {
  const box = node.getBoundingClientRect();
  return box.height > 0 && box.left >= 0 && box.right <= innerWidth + 1 &&
    node.scrollWidth <= node.clientWidth + 1;
};
if (![preview, roster, get('preview-clock'), get('roster-title')].every(inside) ||
    !get('trend-readout').textContent.includes(selectedTime) ||
    get('preview-clock').textContent !== updateTime ||
    roster.textContent !== 'Updated ' + updateTime ||
    !get('overview-wifi-bars').textContent.includes('11 results') ||
    preview.getBoundingClientRect().top < get('trend-body').getBoundingClientRect().bottom ||
    preview.getBoundingClientRect().bottom > get('overview-wifi-title').getBoundingClientRect().top)
  return ['Misplaced report time', preview.textContent, roster.textContent, get('trend-readout').textContent];
get('trend-title').scrollIntoView({block:'start', behavior:'instant'});
window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
return 'ok';
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Show gap at {width}px: {result}")
    if capture:
        capture()
    press_key(post, "\ue011")  # Home, away from the gap before the pointer test
    text = pick_history_time(post, width, "trend", 46 / 114, 46)
    if "Wi-Fi: no reading" not in text:
        raise AssertionError(f"Pointer filled a Wi-Fi gap at {width}px")
    press_key(post, "\ue004")  # Tab to Gap start
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.activeElement === root.getElementById('trend-cursor') && root.activeElement.value === '44';
""",
            "args": [],
        },
    ):
        raise AssertionError(
            f"Gap start did not return to the first missing count at {width}px"
        )
    press_key(post, "\ue004")  # Tab
    press_key(post, "\ue007")  # Enter
    if (
        post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.getElementById(id);
          const slider = get('trend-cursor');
          return root.activeElement === slider && slider.value === slider.max &&
            get('trend-readout').textContent.startsWith('Latest') &&
            get('roster-update').hidden && get('preview-update').hidden &&
            !slider.hasAttribute('aria-describedby') &&
            get('trend-wifi-value').textContent === '31' && get('trend-latest').disabled;
        """,
                "args": [],
            },
        )
        is not True
    ):
        raise AssertionError(
            "Show latest did not restore the cursor and keyboard focus"
        )
    print(f"PASS: activity gap and keyboard return to latest at {width} CSS pixels")
    print(f"PASS: Show gap selects the first missing Wi-Fi count at {width}px")
    print(f"PASS: selected check and latest report times at {width}px")


def check_stacked_counts(post):
    """Keep the label and number edges stable as the selected counts change."""
    result = post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const body = root.getElementById('trend-body');
const bounds = body.getBoundingClientRect();
for (const row of body.querySelectorAll('.trend-series:not([hidden])')) {
  const key = row.querySelector('.line-key').getBoundingClientRect();
  const label = row.querySelector('.legend').getBoundingClientRect();
  const value = row.querySelector('strong');
  const text = document.createRange();
  text.selectNodeContents(value);
  const number = text.getBoundingClientRect();
  if (Math.abs(key.left - bounds.left) > 1 || Math.abs(number.right - bounds.right) > 1 ||
      number.left < label.right + 8 || Math.min(label.bottom, number.bottom) <= Math.max(label.top, number.top) ||
      row.scrollWidth > row.clientWidth + 1 || (!value.hasAttribute('data-missing') && text.getClientRects().length !== 1))
    return [value.id, value.textContent, key.left, label.right, number.left, number.right, bounds.width];
}
return root.getElementById('trend-cursor').getBoundingClientRect().top - bounds.top;
""",
            "args": [],
        },
    )
    if not isinstance(result, (float, int)):
        raise AssertionError(f"Unaligned activity counts on the narrow panel: {result}")
    return result


def check_activity_lines(post, width, capture=None, *, coverage=False):
    """Isolate Bluetooth at a Wi-Fi gap and check signal coverage or switch back."""
    position = post(
        "/execute/async",
        {
            "script": """
const [width, coverage, done] = arguments;
if (width === 320) document.documentElement.style.fontSize = '125%';
const root = loadFixture(coverage ? 'activity-coverage' : 'activity', true).shadowRoot;
const get = id => root.getElementById(id);
document.fonts.ready.then(() => requestAnimationFrame(() => {
  const lines = get('trend-lines');
  const slider = get('trend-cursor');
  slider.value = '46';
  slider.dispatchEvent(new Event('input'));
  get('trend-title').scrollIntoView({block:'start', behavior:'instant'});
  window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
  const labels = [...lines.querySelectorAll('label')];
  if (coverage && (get('trend-coverage').hidden || !get('trend-coverage').textContent.includes('7 of 10')))
    return done('Missing Bluetooth comparison hint');
  if (innerWidth !== width || labels.length !== 3 || lines.querySelector(':checked')?.value !== 'both' ||
      labels.some(label => {
        const box = label.getBoundingClientRect();
        const text = document.createRange();
        text.selectNodeContents(label.lastChild);
        return box.width < 44 || box.height < 44 || box.left < 0 || box.right > innerWidth + 1 ||
          text.getClientRects().length !== 1 || label.scrollWidth > label.clientWidth + 1;
      })) return done('Clipped or missing activity controls');
  const box = labels[2].getBoundingClientRect();
  done([Math.round(box.left + box.width / 2), Math.round(box.top + box.height / 2)]);
}));
""",
            "args": [width, coverage],
        },
    )
    if not isinstance(position, list):
        raise AssertionError(f"Activity controls at {width}px: {position}")
    pointer = select_at(post, width, *position)
    for choice, maximum in (("ble", "20"), ("wifi", "32"), ("both", "32")):
        if choice != "ble":
            press_key(post, "\ue012")  # Left, within the native radio group
        result = post(
            "/execute/sync",
            {
                "script": """
const [choice, maximum, coverage] = arguments;
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const input = get('trend-lines').querySelector(':checked');
if (choice === 'ble' && input) input.focus({preventScroll:true});
const chart = get('trend'), slider = get('trend-cursor');
const wifi = choice !== 'ble', ble = choice !== 'wifi';
const compare = coverage && choice === 'ble';
const speech = slider.getAttribute('aria-valuetext');
if (!input || input.value !== choice || root.activeElement !== input || slider.value !== '46' ||
    chart.querySelectorAll('text')[4]?.textContent !== maximum ||
    !!chart.querySelector('.trend-wifi') !== wifi || !!chart.querySelector('.trend-ble') !== ble ||
    speech.includes('Wi-Fi: no reading') !== wifi || speech.includes('Bluetooth addresses: 10') !== ble ||
    !!chart.querySelector('.trend-strength') !== compare ||
    speech.includes('With signal strength: 7') !== compare ||
    get('trend-strength-value').textContent !== (compare ? '7' : '') ||
    !get('trend-coverage').hidden !== (coverage && choice === 'both') ||
    chart.querySelectorAll('.trend-point').length !== Number(ble) + Number(compare))
  return [input?.value, slider.value, speech, chart.textContent];
for (const el of [get('trend-body'), get('trend-lines'), ...root.querySelectorAll('.trend-series:not([hidden])')]) {
  if (el.scrollWidth > el.clientWidth + 1) return 'Overflow in ' + (el.id || el.className);
}
return 'ok';
""",
                "args": [choice, maximum, coverage],
            },
        )
        if result != "ok":
            raise AssertionError(f"Activity {choice} at {width}px: {result}")
        if width == 320:
            slider_top = check_stacked_counts(post)
        if capture and choice == "ble":
            capture("activity-coverage" if coverage else "activity-line")
        if coverage and choice == "ble":
            press_key(post, "\ue004")  # Tab to the time slider
            press_key(post, "\ue012")
            if not post(
                "/execute/sync",
                {
                    "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const slider = root.getElementById('trend-cursor');
return root.activeElement === slider && slider.value === '45' &&
  slider.getAttribute('aria-valuetext').includes('With signal strength: no reading') &&
  root.querySelectorAll('#trend .trend-point').length === 1 &&
  !!root.querySelector('#trend .trend-point.ble');
""",
                    "args": [],
                },
            ):
                raise AssertionError(f"Missing signal count at {width}px was filled in")
            if width == 320 and abs(check_stacked_counts(post) - slider_top) > 1:
                raise AssertionError("Missing signal count moved the time slider")
            press_key(post, "\ue011")  # Home selects a measured zero
            if not post(
                "/execute/sync",
                {
                    "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.getElementById('trend-cursor').value === '0' &&
  root.getElementById('trend-strength-value').textContent === '0' &&
  !!root.querySelector('#trend .trend-point.strength');
""",
                    "args": [],
                },
            ):
                raise AssertionError(f"Measured zero at {width}px was lost")
            if width == 320:
                if abs(check_stacked_counts(post) - slider_top) > 1:
                    raise AssertionError("Measured zero moved the time slider")
                print("PASS: aligned activity counts at 320 CSS pixels with 125% text")
            press_key(post, "\ue004", shift=True)  # Return to the line selector
            for mode in ("wifi", "both"):
                press_key(post, "\ue012")
                if not post(
                    "/execute/sync",
                    {
                        "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const slider = get('trend-cursor'), note = get('trend-coverage');
const mode = arguments[0];
const wifi = get('trend-wifi-note'), ble = get('trend-ble-note');
const w = wifi.getBoundingClientRect(), b = ble.getBoundingClientRect();
const spoken = [wifi.textContent, ble.textContent].filter(Boolean).join(' ');
const columns = note.clientWidth >= 36 * parseFloat(getComputedStyle(document.documentElement).fontSize) + 20;
get('trend-title').scrollIntoView({block:'start', behavior:'instant'});
window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
return root.activeElement.value === mode && slider.value === '0' && !note.hidden &&
  wifi.textContent === 'This count excludes 2 Wi-Fi interfaces.' && w.height > 0 &&
  (mode === 'both' ? ble.textContent.includes('No signal readings for 7 Bluetooth addresses.') &&
    b.height > 0 && (columns ? w.right < b.left && Math.abs(w.top - b.top) < 1 :
      w.bottom < b.top && Math.abs(w.left - b.left) < 1) : !ble.textContent && !b.height) &&
  slider.getAttribute('aria-valuetext').endsWith(spoken) &&
  [note, wifi, ble].every(el => el.scrollWidth <= el.clientWidth + 1) &&
  document.documentElement.scrollWidth <= innerWidth + 1;
""",
                        "args": [mode],
                    },
                ):
                    raise AssertionError(f"Missing {mode} coverage at {width}px")
            if capture:
                capture("activity-interfaces")
            print(f"PASS: selected Wi-Fi omissions at {width} CSS pixels")
            print(
                f"PASS: activity coverage by {pointer} and keyboard at {width} CSS pixels"
            )
            return
    press_key(post, "\ue004")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.activeElement === root.getElementById('trend-cursor') && root.activeElement.value === '46';
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Activity controls lost keyboard position at {width}px")
    print(
        f"PASS: activity line selection by {pointer} and keyboard at {width} CSS pixels"
    )


def check_midnight_history(post, width):
    """The last fixture check is exactly midnight in Pacific standard time."""
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = loadFixture('mesh', true, {midnight:true}).shadowRoot;
const get = id => root.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await frame();
  for (const name of ['trend', 'ble', 'mesh']) {
    if (name === 'ble') {
      get('tab-sources').click();
      await frame();
    }
    const slider = get(name + '-cursor');
    const output = get(name + '-readout');
    if (!slider.getAttribute('aria-valuetext')?.includes('00:00:00 GMT-8')) return done(false);
    slider.value = '0';
    slider.dispatchEvent(new Event('input'));
    if (!output.textContent.includes('23:') || !output.textContent.includes('GMT-8') ||
        !slider.getAttribute('aria-valuetext').includes('GMT-8') ||
        !output.getClientRects().length || document.documentElement.scrollWidth > innerWidth + 1)
      return done(false);
  }
  done(true);
})().catch(() => done(false));
""",
            "args": [],
        },
    ):
        raise AssertionError(
            f"History timestamps missing or clipped across midnight at {width}px"
        )
    print(f"PASS: midnight on activity, Bluetooth and mesh history at {width}px")


def check_mesh_changes(post, width):
    """Start with the focused mesh slider and navigate changes using native keys."""
    # Each action returns focus to the slider. Disabled buttons leave the tab order.
    for expected, change, tabs in (
        (32, "Zigbee Partial check, previously Reported", 1),
        (17, "Z-Wave Reported, previously Not accessible", 1),
        (32, "Zigbee Partial check, previously Reported", 2),
        (39, "Latest", 2),
    ):
        for _ in range(tabs):
            press_key(post, "\ue004")
        press_key(post, "\ue007")
        if not post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.getElementById(id);
          const slider = get('mesh-cursor'), section = get('mesh-history');
          const [index, change] = arguments;
          const marks = [...section.querySelectorAll('[data-selected]')];
          const bounds = section.getBoundingClientRect();
          const readout = get('mesh-readout');
          const whole = el => {
            const range = document.createRange();
            range.selectNodeContents(el);
            return range.getClientRects().length === 1 && el.scrollWidth <= el.clientWidth + 1;
          };
          if (!whole(readout.querySelector('bdi')) || !whole(readout.querySelector('.position')) ||
              !slider.getAttribute('aria-valuetext').startsWith(readout.textContent)) return false;
          return root.activeElement === slider && Number(slider.value) === index &&
            slider.getAttribute('aria-valuetext').includes(change) &&
            get('mesh-readout').textContent.startsWith(index === 39 ? 'Latest' : 'Selected') &&
            section.textContent.includes('→') === (index !== 39) &&
            get('mesh-next').disabled === (index >= 32) &&
            get('reports-update').hidden === (index === 39) &&
            get('mesh-latest').disabled === (index === 39) &&
            marks.length === 4 && marks.every(mark => mark.parentElement.children[index] === mark) &&
            bounds.top >= 25 && bounds.bottom <= innerHeight && section.scrollWidth <= section.clientWidth + 1 &&
            document.documentElement.scrollWidth <= innerWidth + 1;
        """,
                "args": [expected, change],
            },
        ):
            raise AssertionError(
                f"Mesh change {expected} lost selection, focus or layout at {width}px"
            )
    print(f"PASS: keyboard mesh changes and return to latest at {width} CSS pixels")
    pointer = pick_chart(post, width, "mesh-tracks", 32.5 / 40)
    for index in (32, 33):
        if index == 33:
            press_key(post, "\ue014")  # Continue from the tapped check.
        if not post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const control = root.getElementById('mesh-cursor');
const marks = [...root.querySelectorAll('.mesh-band [data-selected]')];
const index = arguments[0];
return root.activeElement === control && Number(control.value) === index &&
  control.getBoundingClientRect().top >= document.querySelector('.fixture').getBoundingClientRect().bottom + 5 &&
  control.getBoundingClientRect().bottom <= innerHeight - 5 &&
  marks.length === 4 && marks.every(mark => mark.parentElement.children[index] === mark) &&
  control.getAttribute('aria-valuetext').includes('Zigbee Partial check') &&
  root.querySelector('.mesh-band').getBoundingClientRect().height >= 24;
""",
                "args": [index],
            },
        ):
            raise AssertionError(f"Mesh {pointer} lost check {index} at {width}px")
    print(f"PASS: mesh history by {pointer} and arrow key at {width}px")


def check_bluetooth_history(post, width):
    """Visit a real reading from an empty check and return to the gap."""
    if not post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = loadFixture('ble-gap', true).shadowRoot;
      const get = id => root.getElementById(id);
      get('tab-sources').click();
      requestAnimationFrame(() => {
        const jump = get('ble-latest');
        jump.focus();
        get('ble-history').scrollIntoView({block:'center', behavior:'instant'});
        requestAnimationFrame(() => {
          const box = get('ble-history').getBoundingClientRect();
          const coverage = get('ble-signal-coverage');
          next(get('ble-previous').hidden &&
            get('ble-cursor').getBoundingClientRect().bottom + 6 <= get('ble-readout').getBoundingClientRect().top &&
            !coverage.hidden && coverage.textContent.includes('9 of 14 addresses') &&
            !get('ble-tx-summary').hidden && get('ble-tx-link').hidden &&
            get('ble-tx-value').textContent.includes('-18 to 0') &&
            get('ble-tx-note').textContent.includes('5 of 14 addresses') &&
            get('ble-tx-summary').scrollWidth <= get('ble-tx-summary').clientWidth + 1 &&
            coverage.scrollWidth <= coverage.clientWidth + 1 &&
            root.activeElement === jump && jump.textContent === 'Last reading' &&
            get('ble-readout').textContent.endsWith('No new reading') &&
            get('ble-cursor').clientWidth > 60 && jump.clientHeight >= 42 &&
            box.top >= 40 && box.bottom <= innerHeight &&
            document.documentElement.scrollWidth <= innerWidth + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(f"Latest Bluetooth gap or controls clipped at {width}px")
    for selected in (True, False):
        press_key(post, "\ue007")  # Enter
        if not post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.getElementById(id);
          const slider = get('ble-cursor'), jump = get('ble-latest');
          const text = get('ble-readout').textContent;
          if (root.activeElement !== slider || slider.getAttribute('aria-valuetext') !== text ||
              document.documentElement.scrollWidth > innerWidth + 1) return false;
          return arguments[0]
            ? text.startsWith('Selected') && text.includes('-63\u00a0dBm') && slider.value === '1' &&
              jump.textContent === 'Show latest'
            : text.startsWith('Latest') && text.endsWith('No new reading') &&
              !text.includes('dBm') && slider.value === slider.max && jump.textContent === 'Last reading';
        """,
                "args": [selected],
            },
        ):
            raise AssertionError(
                f"Bluetooth selection or keyboard focus lost at {width}px (selected={selected})"
            )
        if selected:
            press_key(post, "\ue004")  # Tab back to Show latest.
    print(f"PASS: keyboard Bluetooth last reading and latest gap at {width} CSS pixels")
    text = pick_history_time(post, width, "ble-signal", 2 / 3, 2)
    if not text.endswith("No new reading") or "dBm" in text:
        raise AssertionError("Bluetooth gap acquired a reading")
    press_key(post, "\ue012")  # Left arrow
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.getElementById('ble-cursor').value === '1' &&
  root.getElementById('ble-readout').textContent.includes('-63');
""",
            "args": [],
        },
    ):
        raise AssertionError(
            "Keyboard could not continue from the selected Bluetooth gap"
        )


def check_short_bluetooth_history(root, session, post, output):
    """Tap a signal with its slider below the visible plot."""
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              root.getElementById('ble-signal').scrollIntoView({block:'center', behavior:'instant'});
              return innerHeight === 260 && root.getElementById('ble-cursor').getBoundingClientRect().bottom > innerHeight;
            """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Expected the Bluetooth slider to extend below the short panel"
        )
    text = pick_history_time(post, 320, "ble-signal", 1 / 3, 1)
    if "-63" not in text or not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const slider = root.getElementById('ble-cursor'), box = slider.getBoundingClientRect();
              const output = root.getElementById('ble-readout');
              return box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom + 5 &&
                output.getBoundingClientRect().top >= box.bottom + 5 &&
                output.getBoundingClientRect().bottom <= innerHeight &&
                output.textContent === slider.getAttribute('aria-valuetext');
            """,
            "args": [],
        },
    ):
        raise AssertionError("Bluetooth tap did not reveal the slider and its reading")
    save_capture(output / "bluetooth-short.png", screenshot(root, session, 320, 260))


def check_receiver_warning(post, width):
    """Use a warning from another tab, then change receivers inside Live spectrum."""
    result = post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = loadFixture('watch', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('tab-events').click();
        const actions = get('receiver-actions');
        const button = actions.lastElementChild;
        if (!button || actions.childElementCount !== 2) return next(false);
        button.focus();
        const box = button.getBoundingClientRect();
        next(root.activeElement === button && button.value === 'Studio' &&
          box.height >= 44 && box.width > 0 && box.left >= 0 && box.right <= innerWidth &&
          actions.scrollWidth <= actions.clientWidth + 1 &&
          document.documentElement.scrollWidth <= innerWidth + 1);
      });
    """,
            "args": [],
        },
    )
    if result is not True:
        raise AssertionError(f"Receiver actions unavailable or clipped at {width}px")
    press_key(post, "\ue007")  # Enter
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      if (root.activeElement !== get('tab-spectrum') || get('receiver').value !== 'Studio' ||
          !get('rf-body').hidden || get('rf-empty').querySelector('dd:last-child')?.textContent !== 'studio' ||
          get('watch-settings').hidden)
        return false;
      if (get('receiver-actions').childElementCount !== 1) return false;
      get('receiver-actions').firstElementChild.focus();
      return true;
    """,
            "args": [],
        },
    ):
        raise AssertionError("The warning opened the wrong receiver")
    press_key(post, "\ue00d")  # Space
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      return root.activeElement === get('receiver') && get('rf-body').hidden &&
        get('receiver-actions').childElementCount === 1 &&
        get('receiver-actions').firstElementChild.value === 'Studio' &&
        get('receiver').value === 'north_attic_receiver_12345678901' &&
        get('rf-empty-title').textContent.includes('are out of date') &&
        get('rf-empty').textContent.includes('north_attic_receiver_12345678901 last measured power') &&
        get('receiver-other').textContent === 'View studio' &&
        document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Live spectrum did not follow the second warning")
    print(f"PASS: keyboard receiver warnings at {width} CSS pixels")


def check_mesh_outages(post, width, capture=None):
    """Choose one of three missing sources and follow its own report."""
    ready = post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], root = loadFixture('mesh-outages', true).shadowRoot;
requestAnimationFrame(() => {
  const links = [...root.querySelectorAll('#mesh-outages button')];
  if (links.length !== 3) return done(false);
  links[1].focus();
  root.getElementById('overview-mesh').closest('dd').previousElementSibling
    .scrollIntoView({block:'start', behavior:'instant'});
  window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
  done(links.every((link, index) => {
    const box = link.getBoundingClientRect();
    const reason = index === 1 ? 'No server connection' : 'Cache unavailable';
    const label = ['Controller 1', 'Matter server 2', 'OpenThread Border Router'][index];
    return link.innerText.includes(label) && link.querySelector('small').innerText === reason &&
      box.height >= 44 && box.width >= 44 && box.left >= 0 && box.right <= innerWidth &&
      link.scrollWidth <= link.clientWidth + 1 &&
      (!index || box.top >= links[index - 1].getBoundingClientRect().bottom + 6);
  }));
});
""",
            "args": [],
        },
    )
    if not ready:
        raise AssertionError(f"Missing, clipped or ambiguous mesh shortcuts at {width}")
    if capture:
        capture("mesh-outages")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const selected = root.querySelectorAll('#coverage-rows [aria-current]');
const table = root.getElementById('paths-table');
if (selected.length !== 1 || root.activeElement !== table || selected[0].hidden) return false;
const tr = selected[0], rect = tr.cells[0].getBoundingClientRect();
return tr.cells[0].innerText.includes('Matter server 2') &&
  tr.cells[2].innerText.includes('No server connection') &&
  tr.querySelector('.mesh-action')?.innerText === 'View Matter' &&
  rect.top >= Math.max(document.querySelector('.fixture').offsetHeight,
    table.getBoundingClientRect().top + table.querySelector('thead').offsetHeight) - 1 &&
  rect.bottom <= innerHeight && document.documentElement.scrollWidth <= innerWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Wrong or obscured mesh report at {width}")
    if capture:
        capture("mesh-outage-report")
    post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.getElementById('coverage-title').nextElementSibling.focus();
""",
            "args": [],
        },
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.activeElement === root.querySelectorAll('#mesh-outages button')[1] &&
  !root.querySelector('#coverage-rows [aria-current]');
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Return lost the original mesh shortcut at {width}")
    changed = post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], scenario = {revision: '1111111111111111'};
const root = loadFixture('mesh-outages', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  const [sibling, original] = get('mesh-outages').children;
  original.focus();
  original.click();
  await frame();
  const table = get('paths-table'), notice = get('mesh-change');
  const selected = () => table.querySelector('[data-mesh-outage][aria-current]');
  const held = selected();
  get('refresh').click();
  await frame();
  if (!notice.hidden || root.activeElement !== table || !held || selected() !== held || !original.isConnected)
    return 'Ordinary refresh lost the warning';
  const link = held.querySelector('.mesh-action');
  let lostFocus = false;
  link.focus();
  link.addEventListener('blur', () => { lostFocus = true; }, {once: true});
  scenario.checkAge = 8;
  get('refresh').click();
  await frame();
  await frame();
  if (lostFocus || root.activeElement !== link || selected() !== held || !held.cells[3].textContent.includes('8 s ago'))
    return 'Refreshing the age interrupted the focused Matter link';
  const index = held.sectionRowIndex;
  for (const survey of [true, false]) {
    scenario.survey = survey;
    get('refresh').click();
    await frame();
    await frame();
    const box = link.getBoundingClientRect(), viewport = table.getBoundingClientRect();
    if (lostFocus || root.activeElement !== link || selected() !== held ||
        held.sectionRowIndex !== index + Number(survey) ||
        box.top < Math.max(24, viewport.top + table.querySelector('thead').offsetHeight) - 1 ||
        box.bottom > Math.min(innerHeight, viewport.bottom) + 1)
      return {survey, lostFocus, index, current: held.sectionRowIndex, box, viewport};
  }
  scenario.revision = '2222222222222222';
  get('refresh').click();
  await frame();
  await frame();
  const box = notice.getBoundingClientRect();
  const viewport = table.getBoundingClientRect();
  const top = viewport.top + table.clientTop + table.querySelector('thead').offsetHeight;
  const reports = [...table.querySelectorAll('tbody tr:not([hidden])')];
  const name = reports.find(row => row.cells[0].innerText.includes('Matter server 2')).cells[0].getBoundingClientRect();
  const first = reports.find(row => row.getBoundingClientRect().bottom > top + 1).getBoundingClientRect();
  if (first.top < top - 1 || name.top < top - 1 || name.bottom > Math.min(innerHeight, viewport.bottom) + 1)
    return {first, name, top, viewport, scroll:table.scrollTop};
  if (selected() || held.isConnected || original.isConnected || !sibling.isConnected ||
      root.activeElement !== notice || notice.hidden || !notice.innerText.includes('Matter server 2') ||
      !notice.innerText.includes('View current report') || box.height < 44 ||
      box.top < document.querySelector('.fixture').getBoundingClientRect().bottom + 5 ||
      box.bottom > Math.min(innerHeight, table.getBoundingClientRect().top) - 5 ||
      box.left < 5 || box.right > innerWidth - 5 || notice.scrollWidth > notice.clientWidth + 1 ||
      root.innerHTML.includes(scenario.revision))
    return {box, focus:root.activeElement?.id, hidden:notice.hidden, selected:!!selected()};
  return 'ok';
})().then(done).catch(error => done(String(error)));
""",
            "args": [],
        },
    )
    if changed != "ok":
        raise AssertionError(f"Reused mesh warning at {width}px. {changed}")
    print(
        f"PASS: Matter link kept focus as Wi-Fi survey appeared and left at {width}px"
    )
    if capture:
        capture("mesh-warning-change")
    press_key(post, "\ue004")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.activeElement === root.getElementById('paths-table') &&
  !root.querySelector('#coverage-rows [aria-current]');
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Tab from changed warning missed the reports at {width}")
    press_key(post, "\ue004", shift=True)
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const selected = root.querySelector('#coverage-rows [data-mesh-outage][aria-current]');
const table = root.getElementById('paths-table');
const box = selected?.querySelector('.mesh-action')?.getBoundingClientRect();
return root.activeElement === table && root.getElementById('mesh-change').hidden &&
  selected?.innerText.includes('Matter server 2') && box?.height >= 44 &&
  box.top >= Math.max(24, table.getBoundingClientRect().top + table.querySelector('thead').offsetHeight) - 1 &&
  box.bottom <= Math.min(innerHeight, table.getBoundingClientRect().bottom) + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Enter missed the current Matter report at {width}")
    print(f"PASS: mesh warning replacement and keyboard review at {width} CSS pixels")


def check_source_counts(post, width, capture=None):
    """Open the source behind a count and return to it with a search intact."""
    for mode, source, heading, group, expected in (
        ("coverage", "wifi", "wifi-title", "", 0),
        ("coverage", "mesh", "coverage-title", "Mesh", 1),
        ("sensor-gaps", "sensor", "coverage-title", "Sensors", 6),
    ):
        opened = post(
            "/execute/async",
            {
                "script": """
const [mode, source, done] = arguments;
const root = loadFixture(mode, true).shadowRoot;
const get = id => root.getElementById(id);
requestAnimationFrame(() => {
  get('tab-sources').click();
  get('path-filter').value = 'wifi';
  get('path-filter').dispatchEvent(new Event('input'));
  get('tab-overview').click();
  const link = get(source + '-count-link');
  link.focus();
  get('roster-title').scrollIntoView({block:'start', behavior:'instant'});
  window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
  if (source === 'mesh') {
    const box = link.getBoundingClientRect();
    const style = getComputedStyle(link);
    const outline = parseFloat(style.outlineWidth);
    const ring = parseFloat(style.outlineOffset) + outline;
    const label = link.closest('dd').previousElementSibling.getBoundingClientRect();
    const warning = get('mesh-summary').getBoundingClientRect();
    const gaps = [box.top - label.bottom, warning.top - box.bottom,
      get('mesh-entry-link').getBoundingClientRect().top - warning.bottom];
    if (outline < 2 || gaps.some(gap => gap < ring + 2))
      return done({outline, ring, gaps});
  }
  done(root.activeElement === link && link.getAttribute('aria-label').startsWith(link.innerText) &&
    [...root.querySelectorAll('.source-count:not([hidden])')].every(button => {
      const box = button.getBoundingClientRect();
      return box.left >= 0 && box.right <= innerWidth && box.width >= 44 && box.height >= 44 &&
        button.scrollWidth <= button.clientWidth + 1;
    }));
});
""",
                "args": [mode, source],
            },
        )
        if opened is not True:
            raise AssertionError(
                f"Missing or clipped {source} count at {width}: {opened}"
            )
        if capture and source == "mesh":
            capture("source-counts")
        press_key(post, "\ue007")
        if not post(
            "/execute/sync",
            {
                "script": """
const [heading, group, expected] = arguments;
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id), title = get(heading);
if (root.activeElement !== title || title.nextElementSibling.hidden ||
    title.getBoundingClientRect().top < document.querySelector('.fixture').offsetHeight ||
    document.documentElement.scrollWidth > innerWidth + 1) return false;
if (!group) return get('wifi-observer').textContent.includes('Radio 1');
if (group === 'Sensors' && innerWidth === 320) {
  const count = get('path-count').getBoundingClientRect();
  const clear = get('path-clear').getBoundingClientRect();
  const restore = get('path-restore').getBoundingClientRect();
  if (Math.abs(count.top + count.height/2 - clear.top - clear.height/2) > 1 ||
      clear.left < count.right + 6 || restore.top < clear.bottom + 6 ||
      clear.height < 44 || restore.height < 44) return false;
}
return get('path-groups').querySelector(':checked').value === group &&
  !get('path-filter').value && !get('path-restore').hidden &&
  root.querySelectorAll('#coverage-rows tr:not([hidden])').length === expected;
""",
                "args": [heading, group, expected],
            },
        ):
            raise AssertionError(
                f"Wrong report or misaligned actions from {source} count at {width}"
            )
        if capture and source == "sensor":
            capture("sensor-group")
        press_key(post, "\ue00c")
        if not post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const link = get(arguments[0] + '-count-link'), box = link.getBoundingClientRect();
return root.activeElement === link && box.top >= document.querySelector('.fixture').offsetHeight &&
  box.bottom <= innerHeight && get('path-filter').value === 'wifi' &&
  get('path-groups').querySelector(':checked').value === '' && get('path-restore').hidden;
""",
                "args": [source],
            },
        ):
            raise AssertionError(f"Lost {source} count or previous search at {width}")


def check_signal_filter(post, width, capture=None):
    """Use a limit, replace just its number and clear the search by keyboard."""
    post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], root = loadFixture('many-sensors', true).shadowRoot;
root.getElementById('tab-sources').click();
requestAnimationFrame(() => {
  root.getElementById('path-tips-toggle').focus();
  done(true);
});
""",
            "args": [],
        },
    )
    press_key(post, "\ue007")  # Enter
    press_key(post, "\ue004")  # Tab
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
get('coverage-title').scrollIntoView({block:'start', behavior:'instant'});
window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
const samples = [...get('path-tips').querySelectorAll('button')];
return get('path-tips-toggle').getAttribute('aria-expanded') === 'true' &&
  samples.length === 2 && root.activeElement === samples[0] &&
  [get('path-tips-toggle'), ...samples].every(el => el.offsetHeight >= 44 &&
    el.scrollWidth <= el.clientWidth + 1) &&
  get('path-tools').scrollWidth <= get('path-tools').clientWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError(
            f"Report search examples did not fit or receive focus at {width}"
        )
    if capture:
        capture()
    press_key(post, "\ue007")
    for keys, query, expected in (
        ("", "< -70 dBm", 4),
        ("-90", "< -90 dBm", 2),
        ("\ue00c", "", 8),
    ):
        for key in keys:
            press_key(post, key)
        if not post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id), field = get('path-filter');
return root.activeElement === field && field.value === arguments[0] &&
  !field.hasAttribute('aria-invalid') && get('path-tips').hidden &&
  get('path-tips-toggle').getAttribute('aria-expanded') === 'false' &&
  root.querySelectorAll('#coverage-rows tr:not([hidden])').length === arguments[1];
""",
                "args": [query, expected],
            },
        ):
            raise AssertionError(f"Unexpected results for {query!r} at {width}")


def check_scanner_filters(post, width, capture):
    """Find a scanner with capacity, then lose the last free slot during a search."""
    post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], scenario = {};
const root = loadFixture('ble-slot-order', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
get('refresh').addEventListener('click', () => { scenario.occupied = true; }, {capture:true,once:true});
get('tab-sources').click();
requestAnimationFrame(() => { get('path-tips-toggle').focus(); done(true); });
""",
            "args": [],
        },
    )
    press_key(post, "\ue007")
    for _ in range(3):
        press_key(post, "\ue004")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
get('coverage-title').scrollIntoView({block:'start', behavior:'instant'});
window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
const buttons = [...get('path-connection-tips').querySelectorAll('button')];
const shortcuts = [...get('path-tips').querySelectorAll('button')];
const limits = shortcuts[0].getBoundingClientRect(), slots = buttons[0].getBoundingClientRect();
const first = get('coverage-rows').rows[0].cells[0].getBoundingClientRect();
const field = get('path-filter').getBoundingClientRect(), count = get('path-count').getBoundingClientRect();
const aligned = innerWidth >= 1000
  ? Math.abs(limits.top - slots.top) < 1 && slots.left > limits.right &&
    count.left > field.right && Math.abs(count.top + count.height/2 - field.top - field.height/2) < 1
  : slots.top > limits.bottom && count.top > field.bottom;
return aligned && first.top + 44 <= innerHeight && shortcuts.length === 6 &&
  shortcuts.every(el => el.offsetHeight >= 44 && el.scrollWidth <= el.clientWidth + 1) &&
  buttons.map(el => el.innerText).join('|') === 'Free slots|Slots full|No slot count|Advertisements only' &&
  root.activeElement === buttons[0] && buttons.every(el => el.getBoundingClientRect().bottom <= innerHeight) &&
  field.bottom <= innerHeight && field.top > buttons.at(-1).getBoundingClientRect().bottom &&
  get('path-tools').scrollWidth <= get('path-tools').clientWidth + 1 &&
  document.documentElement.scrollWidth <= innerWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Scanner connection filters did not fit at {width}")
    capture()
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id), field = get('path-filter');
const rows = root.querySelectorAll('#coverage-rows tr:not([hidden])');
return field.value === 'free slots' && field.selectionStart === field.value.length &&
  root.activeElement === field && get('path-tips').hidden && rows.length === 1 &&
  rows[0].dataset.scannerAlias === 'BLE scanner 3' && rows[0].innerText.includes('2 of 3');
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Free slots search missed the remote scanner at {width}")
    press_key(post, "\ue00c")
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id), toggle = get('path-tips-toggle');
toggle.click();
const buttons = get('path-connection-tips'), free = buttons.querySelector('button');
free.focus();
get('refresh').click();
requestAnimationFrame(() => requestAnimationFrame(() => {
  done(!free.isConnected && !buttons.hidden && root.activeElement === toggle &&
    !get('path-filter').value && buttons.querySelectorAll('button').length === 3 &&
    buttons.querySelector('button').value === 'slots full');
}));
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Focus lost when the last free slot filled at {width}")
    print(f"PASS: Bluetooth slot search and focus recovery at {width} CSS pixels")


def check_path_filter(post, width, capture=None, capture_restore=None):
    """Type into the real field and follow an Overview link outside the results."""
    post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = loadFixture('coverage', false).shadowRoot;
root.getElementById('tab-sources').click();
requestAnimationFrame(() => {
  root.querySelector('#path-groups input:checked').focus();
  done(true);
});
""",
            "args": [],
        },
    )
    for _ in range(2):
        press_key(post, "\ue014")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const rows = [...root.querySelectorAll('#coverage-rows tr:not([hidden])')];
return root.activeElement === root.querySelector('#path-groups input:checked') &&
  root.activeElement.value === 'Bluetooth' && rows.length === 2 &&
  root.activeElement.parentElement.querySelector('span').textContent === '2' &&
  rows.every(row => row.dataset.pathKind === 'ble_scanner');
""",
            "args": [],
        },
    ):
        raise AssertionError("Arrow keys did not select both Bluetooth scanners")
    press_key(post, "\ue00c")
    for keys, expected in (("wifi", 2), ("x", 0), ("\ue00c", 5), ("wifi", 2)):
        for key in keys:
            press_key(post, key)
        matches = post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const labels = [...get('path-groups').querySelectorAll('label:not([hidden])')];
if (labels.some(label => label.offsetHeight < 44 || label.scrollWidth > label.clientWidth + 1) ||
    (innerWidth === 320 && new Set(labels.map(label => label.offsetTop)).size !== 2)) return -2;
const counts = labels.map(label => label.querySelector('span').textContent).join(',');
if (counts !== ({5:'5,2,2,1', 2:'2,2,0,0', 0:'0,0,0,0'})[arguments[0]] ||
    root.activeElement !== get('path-filter') ||
    get('path-tools').scrollWidth > get('path-tools').clientWidth + 1 ||
    get('paths-note').hidden !== (arguments[0] !== 5) ||
    get('paths-table').hidden !== (arguments[0] === 0)) return -1;
return [...get('coverage-rows').children].filter(row => row.getClientRects().length).length;
""",
                "args": [expected],
            },
        )
        if matches != expected:
            raise AssertionError(f"Expected {expected} receiver paths, got {matches}")
    if capture:
        post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.getElementById('coverage-title').scrollIntoView({block:'start',behavior:'instant'});
window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
""",
                "args": [],
            },
        )
        capture()
    post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.getElementById('tab-overview').click();
root.getElementById('mesh-entry-link').focus();
""",
            "args": [],
        },
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const failed = root.querySelector('[data-mesh-failed]');
return root.activeElement === get('paths-table') && !get('path-filter').value &&
    failed.getClientRects().length > 0 && failed.getBoundingClientRect().top < innerHeight;
""",
            "args": [],
        },
    ):
        raise AssertionError("Filter hid a setup error after navigation")
    print(f"PASS: keyboard receiver filter and shortcut recovery at {width} CSS pixels")
    press_key(post, "\ue00c")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
if (root.activeElement !== get('path-filter') || get('path-filter').value !== 'wifi' ||
    !get('path-restore').hidden || get('path-count').textContent !== '2 of 5 entries') return false;
get('path-groups').querySelector('input:checked').focus();
return true;
""",
            "args": [],
        },
    ):
        raise AssertionError("Escape did not restore the displaced receiver search")
    press_key(post, "\ue014")
    post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.getElementById('tab-overview').click();
root.getElementById('mesh-entry-link').focus();
""",
            "args": [],
        },
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const restore = get('path-restore');
restore.focus();
get('path-tools').scrollIntoView({block:'center',behavior:'instant'});
const rect = restore.getBoundingClientRect();
return root.activeElement === restore && rect.height >= 44 && rect.left >= 0 &&
    rect.right <= innerWidth && restore.scrollWidth <= restore.clientWidth + 1 &&
    get('paths-note').textContent.includes('Escape') && get('path-clear').hidden;
""",
            "args": [],
        },
    ):
        raise AssertionError("Restore previous filter is missing or clipped")
    if capture_restore:
        capture_restore()
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
return get('path-groups').querySelector(':checked').value === 'Wi-Fi' &&
    root.activeElement === get('path-filter') && get('path-filter').value === 'wifi' &&
    get('path-count').textContent === '2 of 5 entries' && get('path-restore').hidden &&
    !get('paths-note').textContent.includes('Escape');
""",
            "args": [],
        },
    ):
        raise AssertionError("Restore lost the selected group or search terms")
    print(f"PASS: receiver search and group restored at {width} CSS pixels")


def check_peak_visibility(post, width):
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const panel = loadFixture('live', true);
const root = panel.shadowRoot;
const get = id => root.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  const admin = get('menu').hass;
  let peaks = true;
  const callWS = async request => {
    const data = await admin.callWS(request);
    if (!peaks || !data.power) return data;
    const peak_hold_db = data.power.values_db.map(mean => mean + 4);
    return {...data, power: {...data.power, peak_hold_db}};
  };
  panel.hass = {...admin, callWS};
  await frame();
  get('tab-spectrum').click();
  await frame();
  const toggle = get('peak-toggle'), bin = get('bin');
  const overlay = () => get('trace').querySelector('.peak-hold');
  if (!overlay() || !toggle.checked) throw Error('Peak hold missing');
  toggle.click();
  toggle.focus();
  const index = bin.value;
  peaks = false;
  get('refresh').click();
  await frame();
  const box = bin.getBoundingClientRect();
  if (root.activeElement !== bin || bin.value !== index || box.top < 0 || box.bottom > innerHeight ||
      !get('peak-control').hidden || overlay() || bin.getAttribute('aria-valuetext').includes('peak'))
    throw Error('Lost frequency or focus when peak data stopped');
  peaks = true;
  get('refresh').click();
  await frame();
  if (overlay() || toggle.checked || get('peak-control').hidden || root.activeElement !== bin)
    throw Error('Peak hold choice lost when readings resumed');
  panel.hass = {...admin, callWS, user: {...admin.user, id: 'next'}};
  if (bin.max !== '0' || bin.value !== '0' || bin.hasAttribute('aria-valuetext') || overlay())
    throw Error('Previous frequency still present');
  await frame();
  if (!toggle.checked || !overlay() || !bin.getAttribute('aria-valuetext').includes('peak') ||
      bin.getAttribute('aria-valuetext') !== get('cursor-value').textContent)
    throw Error('Peak hold did not reset for the next reader');
  get('trace').scrollIntoView({block:'center', behavior:'instant'});
  await frame();
  done('ok');
})().catch(error => done(String(error)));
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(result)
    print(f"PASS: Peak hold, focus and account changes at {width} CSS pixels")


def check_account_change(post, width):
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const panel = loadFixture('review', true);
const root = panel.shadowRoot;
const get = id => root.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await frame();
  const admin = get('menu').hass;
  const guest = {...admin, user: {...admin.user, is_admin: false}};
  get('tab-events').click();
  await frame();
  const event = get('rises-rows').querySelector('button');
  event.focus();
  if (root.activeElement !== event) throw Error('Event was not focusable');
  panel.hass = guest;
  await frame();
  const status = get('signal-status');
  const box = status.getBoundingClientRect();
  if (root.activeElement !== status || !status.textContent.includes('Administrator') ||
      box.top < 0 || box.bottom > innerHeight || box.right > innerWidth ||
      panel.getBoundingClientRect().bottom < innerHeight ||
      get('signal-detail').getBoundingClientRect().top - box.bottom < 8 ||
      ['refresh','settings-link','view-nav','workspaces','page-events','readings'].some(id => get(id).getClientRects().length))
    throw Error('Access message or focus missing');
  panel.hass = admin;
  await frame();
  if (panel.hasAttribute('data-restricted') || root.activeElement !== get('tab-events') ||
      !get('page-events').getClientRects().length)
    throw Error('Failed to restore Events');
  get('refresh').focus();
  panel.hass = guest;
  await frame();
  if (root.activeElement !== status) throw Error('Lost refresh focus');
  done('ok');
})().catch(error => done(String(error)));
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(result)
    print(f"PASS: account change and keyboard focus at {width} CSS pixels")


def check_sensor_list(post, width):
    """Check that the same readings keep their scale through a keyboard toggle."""
    post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = loadFixture('many-sensors', true).shadowRoot;
requestAnimationFrame(() => {
  root.getElementById('sensor-toggle').focus();
  done(true);
});
""",
            "args": [],
        },
    )
    for key, count in ((None, 3), ("\ue007", 8), ("\ue00d", 3), ("\ue007", 8)):
        if key:
            press_key(post, key)
        valid = post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const toggle = root.getElementById('sensor-toggle');
const meters = [...root.querySelectorAll('#sensor-readings meter')].filter(m => m.getClientRects().length);
const previous = [-68, -80, -51, -92, -110, null, -55.25, -98];
const difference = ['6 dB higher', '4 dB lower', 'No change', '13 dB lower',
  '32 dB higher', 'No comparison', '10.75 dB lower', '4 dB higher'];
const aligned = (meter, index) => {
  const item = meter.closest('li');
  const label = item.querySelector('.sensor-difference');
  const tick = item.querySelector('.sensor-prior');
  if (!label?.offsetHeight || label.innerText !== difference[index] ||
      label.scrollWidth > label.clientWidth + 1 || item.scrollWidth > item.clientWidth + 1 ||
      !meter.getAttribute('aria-valuetext')?.includes(difference[index]) ||
      !item.querySelector('button').getAttribute('aria-label')?.includes(difference[index])) return false;
  if (previous[index] === null) return !tick;
  if (!tick) return false;
  const mark = tick.getBoundingClientRect(), bar = meter.getBoundingClientRect();
  const x = bar.left + bar.width * (previous[index] - meter.min) / (meter.max - meter.min);
  const style = getComputedStyle(tick);
  return style.pointerEvents === 'none' && style.visibility === 'visible' &&
    Number(style.zIndex) > (Number(getComputedStyle(meter).zIndex) || 0) &&
    mark.width >= 2 && Math.abs(mark.left + mark.width / 2 - x) <= 1.5 &&
    Math.abs(mark.top + mark.height / 2 - bar.top - bar.height / 2) <= 1;
};
return root.activeElement === toggle && meters.every(aligned) && toggle.getAttribute('aria-expanded') === String(arguments[0] === 8) &&
    meters.length === arguments[0] && meters.every(m => m.min === -110 && m.max === 0) &&
    meters[0].value === -62 && meters.at(-1).value === (arguments[0] === 8 ? -94 : -51) &&
    meters.every(m => {
      const label = m.previousElementSibling.firstElementChild;
      const line = parseFloat(getComputedStyle(label).lineHeight);
      return label.offsetHeight <= line + 1 &&
          (innerWidth > 320 || m.getBoundingClientRect().top >= label.getBoundingClientRect().bottom);
    }) &&
    root.getElementById('sensor-preview').scrollWidth <= root.getElementById('sensor-preview').clientWidth + 1 &&
    document.documentElement.scrollWidth <= innerWidth + 1;
""",
                "args": [count],
            },
        )
        if not valid:
            raise AssertionError(f"Expected {count} sensors at {width} CSS pixels")
    print(f"PASS: keyboard sensor comparison at {width} CSS pixels")


def check_fourth_sensor(post, *, enlarged_phone=False):
    """Start at the expanded sensor toggle and open the first previously hidden report."""
    for _ in range(4):
        press_key(post, "\ue004")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const row = root.querySelector('#coverage-rows [aria-current]');
        const table = root.getElementById('paths-table');
        if (!row || row !== root.activeElement || row.dataset.currentSignal !== 'HA signal 4') return false;
        const box = row.getBoundingClientRect();
        const bounds = table.getBoundingClientRect();
        const prior = row.querySelector('.signal-prior-value');
        if (!prior || prior.textContent !== '-92 dBm') return false;
        if (arguments[0]) {
          const headers = [...table.querySelectorAll('thead th[scope="col"]')];
          const adjacent = [...table.querySelectorAll('tbody tr')].slice(0, 3);
          if (innerWidth !== 320 || innerHeight !== 1080 ||
              parseFloat(getComputedStyle(document.documentElement).fontSize) < 20 ||
              headers.length !== 4 || adjacent.length !== 3 || adjacent[2].nextElementSibling !== row ||
              ![...adjacent, row].every(item => headers.every((header, i) =>
                header.getClientRects().length && header.id && item.cells[i]?.headers === header.id))) return false;
          const line = document.createRange();
          const fitsLine = (node, text) => {
            if (!node?.textContent.includes(text)) return false;
            line.selectNodeContents(node);
            return line.getClientRects().length === 1;
          };
          if (root.host.getBoundingClientRect().bottom < innerHeight - 1 ||
              getComputedStyle(root.host).backgroundColor !== 'rgb(12, 16, 22)' ||
              ![...adjacent, row].every((item, i) =>
                fitsLine(item.cells[0].firstChild, 'HA signal ' + (i + 1)) &&
                fitsLine(item.querySelector('.signal-current-age'), (i + 1) * 7 + ' s ago') &&
                fitsLine(item.querySelector('.signal-prior-age'), (i + 1) * 7 + 20 + ' s ago'))) return false;
          const age = row.querySelector('.signal-current-age').getBoundingClientRect();
          const peer = adjacent[2].querySelector('.signal-current-age').getBoundingClientRect();
          const parts = row.querySelectorAll('.sensor-at bdi');
          if (Math.abs(age.right - peer.right) > 1 ||
              Math.abs(age.top - row.cells[0].getBoundingClientRect().top) > 5 ||
              parts.length !== 3 || ![...parts].every(part => fitsLine(part, part.textContent)) ||
              parts[0].getBoundingClientRect().top < prior.getBoundingClientRect().bottom - 1) return false;
          // Measure three consecutive summaries together, leaving the selected report room for details.
          const span = adjacent[2].getBoundingClientRect().bottom - adjacent[0].getBoundingClientRect().top;
          if (span > Math.min(table.clientHeight, innerHeight * .6) + 1 ||
              !adjacent.every((item, i) => item.offsetHeight && !item.hasAttribute('aria-current') &&
                item.innerText.includes('HA signal ' + (i + 1)) &&
                item.cells[3].innerText.split(/\\s+/).slice(-3).join(' ') === (i + 1) * 7 + ' s ago' &&
                item.innerText.includes(['-62 dBm', '-84 dBm', '-51 dBm'][i]) &&
                item.innerText.includes(['6 dB higher', '4 dB lower', 'No change'][i]))) return false;
        }
        const unit = document.createRange();
        unit.selectNodeContents(prior);
        const banner = document.querySelector('.fixture').getBoundingClientRect();
        return unit.getClientRects().length === 1 &&
          row.textContent.includes('-105 dBm') && row.cells[3].innerText.includes('28 s ago') &&
          row.querySelector('.signal-comparison')?.textContent.includes('13 dB lower') &&
          row.querySelector('.signal-comparison')?.textContent.includes('-92 dBm · 48 s ago') &&
          row.querySelector('.sensor-at')?.textContent.length > 10 &&
          row.querySelector('.sensor-at').offsetHeight > 0 &&
          box.top >= Math.max(40, banner.bottom, bounds.top) - 1 && box.bottom <= Math.min(innerHeight, bounds.bottom) + 1 &&
          row.querySelector('.sensor-back').offsetHeight >= 44 &&
          table.scrollWidth <= table.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [enlarged_phone],
        },
    ):
        raise AssertionError("Fourth sensor or its comparison was not visible")


def check_sensor_return(post):
    """The original bar must remain visible and focused in the expanded list."""
    if not post(
        "/execute/sync",
        {
            "script": """
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const active = root.activeElement;
        const box = active?.getBoundingClientRect();
        return active?.dataset.sensor === 'HA signal 4' &&
          box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom && box.bottom <= innerHeight &&
          root.getElementById('sensor-toggle').getAttribute('aria-expanded') === 'true' &&
          !root.querySelector('#coverage-rows [aria-current]') && !root.getElementById('page-overview').hidden;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Sensor comparison lost keyboard focus on return")


def check_report_link_focus(post, selector, width):
    """Measure both the text clearance and the visible scroll area on keyboard focus."""
    result = post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const table = root.getElementById('paths-table'), target = root.activeElement;
              if (!target?.matches(arguments[0]) || !target.matches(':focus-visible') || !table.contains(target))
                return 'Keyboard focus missed the action';
              const style = getComputedStyle(target), offset = parseFloat(style.outlineOffset);
              const stroke = parseFloat(style.outlineWidth), ring = stroke + offset;
              const box = target.getBoundingClientRect(), viewport = table.getBoundingClientRect();
              const left = viewport.left + table.clientLeft, right = left + table.clientWidth;
              const top = Math.max(document.querySelector('.fixture').getBoundingClientRect().bottom,
                viewport.top + table.clientTop + table.querySelector('thead').offsetHeight);
              const bottom = Math.min(innerHeight, viewport.top + table.clientTop + table.clientHeight);
              const text = document.createRange();
              text.selectNodeContents(target);
              const glyphs = text.getBoundingClientRect();
              if (stroke < 2 || offset < 2 || box.height < 44 ||
                  glyphs.left < box.left - 1 || glyphs.right > box.right + 1 ||
                  box.left - ring < left - 1 || box.right + ring > right + 1 ||
                  box.top - ring < top - 1 || box.bottom + ring > bottom + 1)
                return JSON.stringify({box, glyphs, left, right, top, bottom, stroke, offset});
              return 'ok';
            """,
            "args": [selector],
        },
    )
    if result != "ok":
        raise AssertionError(f"Report focus {selector} at {width}px: {result}")


def check_sensor_report(post, width, capture=None):
    """Follow a non-leading bar, then return to the expanded comparison."""
    check_fourth_sensor(post, enlarged_phone=width == 320)
    if capture:
        capture()
    press_key(post, "\ue004")
    check_report_link_focus(post, ".sensor-back", width)
    press_key(post, "\ue00c" if width == 320 else "\ue007")
    check_sensor_return(post)
    print(f"PASS: keyboard sensor report and return at {width} CSS pixels")
    position = post(
        "/execute/sync",
        {
            "script": """
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const meter = root.querySelector('#sensor-readings li:nth-child(6) meter');
        meter.scrollIntoView({block:'center', behavior:'instant'});
        const box = meter.getBoundingClientRect();
        return [Math.round(box.left + box.width / 2), Math.round(box.top + box.height / 2)];
    """,
            "args": [],
        },
    )
    pointer = select_at(post, width, *position)
    if not post(
        "/execute/sync",
        {
            "script": """
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const selected = root.activeElement;
        return selected?.dataset.currentSignal === 'HA signal 6' &&
          selected.textContent.includes('-55 dBm') && !selected.querySelector('.signal-prior-value') &&
          selected.querySelector('.signal-comparison')?.textContent === 'No comparison';
    """,
            "args": [],
        },
    ):
        raise AssertionError(f"{pointer} missed the sixth sensor bar at {width}px")
    print(f"PASS: sensor bar by {pointer} at {width} CSS pixels")
    post(
        "/execute/sync",
        {
            "script": """
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        root.getElementById('tab-overview').click();
        root.querySelector('#measure-signal button').focus();
    """,
            "args": [],
        },
    )
    for key, opened in (("\ue007", True), ("\ue00c", False)):
        press_key(post, key)
        if not post(
            "/execute/sync",
            {
                "script": """
            const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
            const active = root.activeElement;
            if (arguments[0]) return active?.dataset.currentSignal === 'HA signal 1' &&
              active.querySelector('.sensor-back')?.innerText === 'Back to measurements' &&
              active.querySelector('.signal-comparison')?.innerText.includes('-68 dBm');
            const shortcut = root.querySelector('#measure-signal button');
            const note = root.getElementById('measurement-note');
            const source = root.getElementById('measure-signal-source');
            const rows = [...root.querySelectorAll('#measurements > div')].filter(row => row.getClientRects().length);
            const fits = node => node.offsetHeight > 0 && node.scrollWidth <= node.clientWidth + 1 &&
              node.scrollHeight <= node.clientHeight + 1;
            const box = shortcut.getBoundingClientRect();
            return active === shortcut && !shortcut.closest('[hidden]') &&
              rows.length === 1 && rows[0].contains(shortcut) && source.innerText === 'HA signal 1' &&
              shortcut.innerText === '-62 dBm' && [source, shortcut, note].every(fits) &&
              box.width >= 44 && box.height >= 44 && box.top >= 0 && box.bottom <= innerHeight &&
              box.left >= 0 && box.right <= innerWidth && note.getBoundingClientRect().top >= box.bottom &&
              ['wi-fi busy time', 'noise', 'live rf power'].every(name => note.innerText.toLowerCase().includes(name)) &&
              !/signal/i.test(note.innerText);
        """,
                "args": [opened],
            },
        ):
            raise AssertionError(
                f"Signal measurement lost its report, return or compact summary at {width}px"
            )
    print(
        f"PASS: previous sensor levels, exact report and return at {width} CSS pixels"
    )


def check_sensor_units(post, width, capture=None, capture_guide=None):
    """Keep ratio readings separate from bars and follow one report by keyboard."""
    ready = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0], root = loadFixture('mixed-units', true).shadowRoot;
              const get = id => root.getElementById(id);
              requestAnimationFrame(() => {
                const list = get('sensor-readings'), meter = list.querySelector('meter');
                const ratios = [...list.querySelectorAll('li[data-relative]')];
                const guide = get('sensor-guide'), summary = guide.querySelector('summary');
                const caption = get('sensor-preview').querySelector('figcaption');
                if (!caption.innerText.includes('when reports arrived') ||
                    caption.scrollWidth > caption.clientWidth + 1 ||
                    caption.offsetHeight > 5 * parseFloat(getComputedStyle(caption).lineHeight) + 1)
                  return done('Missing or crowded signal caption');
                if (list.querySelectorAll('meter').length !== 1 || meter.min !== -100 ||
                    meter.max !== 0 || guide.open || summary.offsetHeight < 44 ||
                    !get('sensor-key').offsetHeight || !get('sensor-scale').offsetHeight ||
                    ratios.length !== 2 ||
                    list.scrollWidth > list.clientWidth + 1) return done('Unexpected scale or layout');
                for (const [i, row] of ratios.entries()) {
                  const ref = row.querySelector('.sensor-reference'), detail = row.querySelector('.bar-detail');
                  const bounds = [row.firstElementChild, ref, detail].map(el => el.getBoundingClientRect());
                  const box = row.getBoundingClientRect();
                  if (row.querySelector('meter,.sensor-prior') || /dBm/.test(row.innerText) ||
                      ref.innerText !== ['Previous 9 dB', 'Previous 0 dB'][i] ||
                      detail.firstChild.textContent !== ['12.5 dB', '-6 dB'][i] ||
                      bounds.some((a, k) => !a.width || !a.height || a.left < box.left - 1 ||
                        a.right > box.right + 1 || bounds.slice(k + 1).some(b =>
                          Math.min(a.right, b.right) > Math.max(a.left, b.left) + 1 &&
                          Math.min(a.bottom, b.bottom) > Math.max(a.top, b.top) + 1)))
                    return done('Mixed or overlapping ratio readings ' + JSON.stringify(bounds));
                }
                ratios[1].querySelector('button').focus();
                get('sensor-preview').scrollIntoView({block:'center'});
                done('ok');
              });
            """,
            "args": [],
        },
    )
    if ready != "ok":
        raise AssertionError(f"Signal units at {width}px. {ready}")
    press_key(post, "\ue004")  # Tab from the last reading.
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const guide = root.getElementById('sensor-guide');
              guide.scrollIntoView({block:'center'});
              return guide.open && root.activeElement === guide.querySelector('summary') &&
                root.getElementById('sensor-relative').offsetHeight > 0 &&
                guide.innerText.includes('gain, loss or signal quality') &&
                guide.innerText.includes('reading itself may be older') &&
                guide.scrollWidth <= guide.clientWidth + 1;
            """,
            "args": [],
        },
    ):
        raise AssertionError(f"Signal guide did not open or fit at {width}px")
    if capture_guide:
        capture_guide()
    press_key(post, "\ue00d")  # Space closes the guide.
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const button = root.querySelector('#sensor-readings li[data-relative] button');
              button.focus();
              root.getElementById('sensor-preview').scrollIntoView({block:'center'});
              const ring = getComputedStyle(button, '::after');
              return !root.getElementById('sensor-guide').open && button.matches(':focus-visible') &&
                parseFloat(ring.outlineWidth) >= 2 && parseFloat(ring.height) >= 44 &&
                parseFloat(ring.width) >= button.closest('li').clientWidth - 1;
            """,
            "args": [],
        },
    ):
        raise AssertionError(f"Signal guide or row focus failed at {width}px")
    if capture:
        capture()
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const row = root.activeElement;
              if (row?.dataset.currentSignal !== 'HA signal 2' || row.querySelectorAll('time').length !== 2 ||
                  row.innerText.includes('dBm') || !row.innerText.includes('3.5 dB higher') ||
                  !row.innerText.includes('9 dB')) return false;
              const filter = root.getElementById('path-filter');
              filter.value = 'dB';
              filter.dispatchEvent(new Event('input'));
              const table = root.getElementById('paths-table');
              return !row.hidden && !row.querySelector('time') &&
                table.querySelectorAll('tbody tr:not([hidden])').length === 2 &&
                table.scrollWidth <= table.clientWidth + 1;
            """,
            "args": [],
        },
    ):
        raise AssertionError(
            f"Relative report, times or unit filter failed at {width}px"
        )
    print(
        f"PASS: dB reports stayed off the dBm scale and opened by keyboard at {width}px"
    )


def check_adapter_press(post, width):
    """Keep Sources on the original section through a held key, pointer and Back."""
    ready = post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], scenario = {revision:1, phy:8};
const root = loadFixture('wifi-radio-shortcut', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
const button = () => get('wifi-view-phy');
requestAnimationFrame(() => {
  get('tab-sources').click();
  const first = button();
  window.adapterPress = {root, get, button, first, scenario};
  first.focus();
  first.addEventListener('keydown', e => {
    if (e.isTrusted && e.key === ' ') scenario.space = true;
  }, {once:true});
  done(first.textContent === 'View Adapter 8' && root.activeElement === first);
});
""",
            "args": [],
        },
    )
    if not ready:
        raise AssertionError(f"Missing adapter shortcut at {width}px")

    def replace_adapter(phy):
        post(
            "/execute/async",
            {
                "script": """
const [phy, done] = arguments;
const {get, scenario} = window.adapterPress;
scenario.phy = phy;
scenario.revision++;
get('refresh').click();
requestAnimationFrame(() => requestAnimationFrame(() => done(true)));
""",
                "args": [phy],
            },
        )

    send_keys(post, [("keyDown", "\ue00d")])
    try:
        replace_adapter(8)
    finally:
        send_keys(post, [("keyUp", "\ue00d")])
    position = post(
        "/execute/sync",
        {
            "script": """
const state = window.adapterPress;
const {root, get, button, first, scenario} = state;
const next = state.next = button();
if (!scenario.space || first.isConnected || next.textContent !== 'View Adapter 8' ||
    root.activeElement !== get('wifi-title') || get('wifi-phy-filter').value) return null;
next.scrollIntoView({block:'center', behavior:'instant'});
const box = next.getBoundingClientRect();
const x = Math.round(box.left + box.width/2), y = Math.round(box.top + box.height/2);
next.addEventListener('pointerdown', e => {
  if (e.isTrusted) scenario.pointer = e.pointerType;
}, {once:true});
return box.height >= 44 && root.elementFromPoint(x,y) === next ? [x,y] : null;
""",
            "args": [],
        },
    )
    if not position:
        raise AssertionError(f"Space followed a replaced interface at {width}px")
    x, y = position
    pointer = pointer_actions(
        post,
        width,
        [
            {"type": "pointerMove", "x": x, "y": y, "duration": 0},
            {"type": "pointerDown", "button": 0},
        ],
    )
    try:
        replace_adapter(0)
    finally:
        pointer_actions(post, width, [{"type": "pointerUp", "button": 0}])
    result = post(
        "/execute/async",
        {
            "script": """
const [x, y, pointer, done] = arguments;
const {root, get, button, next, scenario} = window.adapterPress;
requestAnimationFrame(() => {
  const link = button();
  const selected = get('wifi-phy-filter').value;
  const hit = root.elementFromPoint(x,y);
  if (scenario.pointer !== pointer || next.isConnected || link.textContent !== 'View Adapter 0' ||
      selected || hit !== link)
    return done({pressed:scenario.pointer, selected, old:next.isConnected, hit:hit?.id, text:link.textContent});
  done(true);
});
""",
            "args": [x, y, pointer],
        },
    )
    if result is not True:
        raise AssertionError(f"Adapter changed under {pointer} at {width}px. {result}")
    select_at(post, width, x, y)
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], {root, get} = window.adapterPress;
requestAnimationFrame(() => done(root.activeElement === get('wifi-hardware-title') &&
  get('wifi-phy-filter').value === '0' && get('wifi-hardware-rows').children.length === 2));
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Fresh {pointer} press missed Adapter 0 at {width}px")
    replace_adapter(8)
    press_key(post, "\ue00c")
    if not post(
        "/execute/sync",
        {
            "script": """
const {root, get} = window.adapterPress;
delete window.adapterPress;
const title = get('wifi-title');
const box = title.getBoundingClientRect();
return !get('page-sources').hidden && root.activeElement === title &&
  box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom && box.bottom <= innerHeight;
""",
            "args": [],
        },
    ):
        raise AssertionError(
            f"Back missed Wi-Fi channels after replacement at {width}px"
        )
    print(
        f"PASS: Adapter replacement during Space and {pointer} preserved Back at {width}px"
    )


def check_radio_swap(post, width, *, retune=False):
    """Release on the same spot after the named radio or frequency changes."""
    position = post(
        "/execute/async",
        {
            "script": """
const [retune, done] = arguments, scenario = {};
const root = loadFixture('radio-secondary', true, scenario).shadowRoot;
const position = button => {
  button.scrollIntoView({block:'center', behavior:'instant'});
  const box = button.getBoundingClientRect();
  const x = Math.round(box.left + box.width/2), y = Math.round(box.top + box.height/2);
  return box.height >= 44 && box.left >= 0 && box.right <= innerWidth &&
    button.scrollWidth <= button.clientWidth + 1 && root.elementFromPoint(x,y) === button ? [x,y] : null;
};
requestAnimationFrame(() => {
  const id = retune ? 'wifi-airtime-link' : 'wifi-radio-link';
  const first = root.getElementById(id);
  window.radioSwap = {root, scenario, first, position, id, retune};
  first.addEventListener('pointerdown', event => {
    if (event.isTrusted) scenario.pointer = event.pointerType;
  }, {once:true});
  done(first.textContent.endsWith(retune ? '5,180 MHz' : 'Radio 2') && position(first));
});
""",
            "args": [retune],
        },
    )
    if not position:
        raise AssertionError(f"Clipped radio timing shortcut at {width}px")
    x, y = position
    pointer = pointer_actions(
        post,
        width,
        [
            {"type": "pointerMove", "x": x, "y": y, "duration": 0},
            {"type": "pointerDown", "button": 0},
        ],
    )
    try:
        post(
            "/execute/async",
            {
                "script": """
const done = arguments[0], {root, scenario, retune} = window.radioSwap;
scenario[retune ? 'retune' : 'swap'] = true;
root.getElementById('refresh').click();
requestAnimationFrame(() => requestAnimationFrame(() => done(true)));
""",
                "args": [],
            },
        )
    finally:
        pointer_actions(post, width, [{"type": "pointerUp", "button": 0}])
    current = post(
        "/execute/async",
        {
            "script": """
const [pointer, done] = arguments;
const {root, scenario, first, position, id, retune} = window.radioSwap;
requestAnimationFrame(() => {
  const button = root.getElementById(id);
  if (scenario.pointer !== pointer || first.isConnected || !root.getElementById('page-sources').hidden ||
      !button.textContent.endsWith(retune ? '5,955 MHz' : 'Radio 1'))
    return done({pointer:scenario.pointer, first:first.isConnected, focus:root.activeElement?.id, text:button.textContent});
  done(position(button));
});
""",
            "args": [pointer],
        },
    )
    if not isinstance(current, list):
        raise AssertionError(
            f"Radio changed during {pointer} input at {width}px. {current}"
        )
    select_at(post, width, *current)
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], {root, scenario, retune} = window.radioSwap;
delete window.radioSwap;
const get = id => root.getElementById(id);
requestAnimationFrame(() => {
  const radio = retune ? 'Home Assistant:Radio 3' : 'Home Assistant:Radio 1';
  const chart = retune ? !get('wifi-airtime').hidden && get('wifi-airtime-note').textContent.includes('5,955\u00a0MHz') &&
    get('wifi-airtime-bars').querySelector('meter')?.value === 421 : !get('wifi-radio').hidden;
  if (root.activeElement !== get('wifi-title') || get('wifi-select').value !== radio || !chart) return done(false);
  scenario[retune ? 'retune' : 'swap'] = false;
  get('refresh').click();
  requestAnimationFrame(() => {
    get('wifi-title').nextElementSibling.click();
    const target = get('go-sources'), box = target.getBoundingClientRect();
    done(root.activeElement === target && box.bottom <= innerHeight &&
      box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom &&
      target.dataset.observer === 'Home Assistant:Radio 1');
  });
});
""",
            "args": [],
        },
    ):
        raise AssertionError(
            f"Wrong adapter or return after {pointer} input at {width}px"
        )
    change = "frequency change" if retune else "radio swap"
    print(f"PASS: {pointer} release during a Wi-Fi {change} at {width}px")


def check_link_navigation(post, width, capture=None):
    """Keep local and relayed connections distinct through a reconnect."""
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], scenario = {linkRevision:4};
const root = loadFixture('relay-links', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
const visible = button => {
  const box = button.getBoundingClientRect();
  return box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom &&
    box.bottom <= innerHeight && box.height >= 44 && box.left >= 0 && box.right <= innerWidth &&
    button.scrollWidth <= button.clientWidth + 1;
};
requestAnimationFrame(() => {
  const first = get('wifi-detail-link');
  window.linkNavigation = {scenario, root, get, first, visible};
  first.focus();
  first.scrollIntoView({block:'center', behavior:'instant'});
  done(first.textContent === 'View link for radio-3 · Relay studio-upstairs' &&
    root.activeElement === first && visible(first));
});
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Missing or clipped relay link at {width}px")
    send_keys(post, [("keyDown", "\ue00d")])
    try:
        post(
            "/execute/async",
            {
                "script": """
const done = arguments[0], {scenario, get} = window.linkNavigation;
scenario.linkRevision++;
get('refresh').click();
requestAnimationFrame(() => requestAnimationFrame(() => done(true)));
""",
                "args": [],
            },
        )
    finally:
        send_keys(post, [("keyUp", "\ue00d")])
    if not post(
        "/execute/sync",
        {
            "script": """
const {root, get, first, visible} = window.linkNavigation;
const current = get('wifi-detail-link');
if (first.isConnected || current.textContent !== first.textContent || !get('page-sources').hidden ||
    root.activeElement !== get('go-sources')) return false;
current.focus();
current.scrollIntoView({block:'center', behavior:'instant'});
window.linkNavigation.current = current;
return current.matches(':focus-visible') && visible(current);
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Relay reconnect lost keyboard position at {width}px")
    if capture:
        frame_phone_header(post, "#wifi-detail-link")
        capture()
    press_key(post, "\ue00d")
    if not post(
        "/execute/sync",
        {
            "script": """
const {get, root} = window.linkNavigation;
return root.activeElement === get('wifi-link-table') &&
  root.querySelector('[data-link-detail]')?.textContent.includes('Relay studio-upstairs');
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Wrong Wi-Fi link opened at {width}px")
    press_key(post, "\ue00c")
    if not post(
        "/execute/sync",
        {
            "script": """
const {get, root, current, visible} = window.linkNavigation;
delete window.linkNavigation;
return get('page-sources').hidden && root.activeElement === current &&
  current.matches(':focus-visible') && visible(current);
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Escape lost the relay shortcut at {width}px")
    print(f"PASS: Wi-Fi link reconnect and keyboard return at {width} CSS pixels")


def check_overview_shortcut(post, width):
    """A new interface can have exactly the same label as the previous one."""
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], scenario = {revision:1};
const root = loadFixture('overview-shortcut', true, scenario).shadowRoot;
requestAnimationFrame(() => {
  const first = root.getElementById('go-sources');
  window.overviewShortcut = {scenario, root, first};
  window.scrollTo({top:0, behavior:'instant'});
  first.focus();
  done(first.textContent === 'View Wi-Fi' && root.activeElement === first);
});
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Missing Overview shortcut at {width}px")
    send_keys(post, [("keyDown", "\ue00d")])
    try:
        post(
            "/execute/async",
            {
                "script": """
const done = arguments[0], {scenario, root} = window.overviewShortcut;
scenario.revision++;
root.getElementById('refresh').click();
requestAnimationFrame(() => requestAnimationFrame(() => done(true)));
""",
                "args": [],
            },
        )
    finally:
        send_keys(post, [("keyUp", "\ue00d")])
    if not post(
        "/execute/sync",
        {
            "script": """
const {root, first} = window.overviewShortcut;
const title = root.getElementById('overview-title'), box = title.getBoundingClientRect();
return !first.isConnected && root.activeElement === title && root.getElementById('page-sources').hidden &&
  root.getElementById('go-sources').textContent === first.textContent &&
  box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom && box.bottom <= innerHeight;
""",
            "args": [],
        },
    ):
        raise AssertionError(
            f"Overview followed a replaced Wi-Fi interface at {width}px"
        )
    press_key(post, "\ue004")
    press_key(post, "\ue00d")
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], {scenario, root} = window.overviewShortcut;
delete window.overviewShortcut;
const get = id => root.getElementById(id);
if (root.activeElement !== get('wifi-title')) return done(false);
const previous = get('go-sources');
scenario.revision++;
get('refresh').click();
requestAnimationFrame(() => {
  if (root.activeElement !== get('wifi-title') || previous.isConnected) return done(false);
  get('wifi-title').nextElementSibling.click();
  const current = get('go-sources'), box = current.getBoundingClientRect();
  done(root.activeElement === current && !get('page-overview').hidden && box.height >= 44 &&
    box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom && box.bottom <= innerHeight);
});
""",
            "args": [],
        },
    ):
        raise AssertionError(
            f"Wi-Fi return lost the new Overview shortcut at {width}px"
        )
    print(f"PASS: Overview retired a pressed Wi-Fi shortcut and kept Back at {width}px")


def check_measurement_return(post, width):
    """A retained report may lose its shortcut when another sensor recovers."""
    result = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0], scenario = {firstUnavailable:true};
              const root = loadFixture('many-sensors', true, scenario).shadowRoot;
              const get = id => root.getElementById(id);
              const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
              (async () => {
                await document.fonts.ready;
                await frame();
                const shortcut = get('measure-signal').querySelector('button');
                shortcut.click();
                await frame();
                const report = root.activeElement, back = report.querySelector('.sensor-back');
                if (report.dataset.currentSignal !== 'HA signal 2' || back?.innerText !== 'Back to measurements')
                  return 'Missing measurement return';
                back.focus();
                let blurred = false;
                back.addEventListener('blur', () => { blurred = true; }, {once:true});
                scenario.firstUnavailable = false;
                get('refresh').click();
                await frame();
                if (blurred || root.activeElement !== back || shortcut.isConnected ||
                    back.innerText !== 'Back to overview' || back.scrollWidth > back.clientWidth + 1)
                  return 'Old shortcut or return label survived recovery';
                back.click();
                await frame();
                const target = get('go-sources'), box = target.getBoundingClientRect();
                if (root.activeElement !== target || box.top < document.querySelector('.fixture').getBoundingClientRect().bottom ||
                    box.bottom > innerHeight || get('measure-signal-source').innerText !== 'HA signal 1')
                  return 'Overview fallback out of view or wrong measurement';
                return 'ok';
              })().then(done).catch(error => done(String(error)));
            """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Measurement return at {width}px. {result}")
    print(f"PASS: Back named its new destination after sensor recovery at {width}px")


def check_sensor_reload(post, width, capture=None):
    """Reusing a position must not carry a reader into another sensor's report."""
    result = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0], scenario = {revision:'1111111111111111'};
              const root = loadFixture('selected-sensors', true, scenario).shadowRoot;
              const get = id => root.getElementById(id);
              const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
              (async () => {
                await document.fonts.ready;
                await frame();
                const button = root.querySelector('#sensor-readings [data-sensor="HA signal 3"]');
                button.focus();
                button.click();
                await frame();
                const back = () => root.querySelector('.sensor-back');
                const table = get('paths-table');
                back().focus();
                back().scrollIntoView({block:'center', behavior:'instant'});
                const previous = table.scrollTop;
                if (innerWidth === 320 && previous < 30) return 'Expected a scrolled report';
                const focusedBack = back(), times = root.querySelector('.sensor-at');
                let lostFocus = false;
                focusedBack.addEventListener('blur', () => { lostFocus = true; }, {once: true});
                get('refresh').click();
                await frame();
                const notice = get('signal-change');
                if (!notice.hidden || root.activeElement !== focusedBack || lostFocus ||
                    !times || times !== root.querySelector('.sensor-at') ||
                    Math.abs(table.scrollTop - previous) > 1)
                  return 'Ordinary refresh closed the report';
                scenario.revision = '2222222222222222';
                get('refresh').click();
                await frame();
                await frame();
                const box = notice.getBoundingClientRect();
                const [first, gap, relative] = table.querySelectorAll('tbody tr');
                const name = first.cells[0].getBoundingClientRect();
                const viewport = table.getBoundingClientRect();
                const top = viewport.top + table.clientTop + table.querySelector('thead').offsetHeight;
                if (name.top < top - 1 || name.bottom > Math.min(innerHeight, viewport.bottom) ||
                    first.dataset.currentSignal !== 'HA signal 1' || gap.cells[2].offsetHeight < 24 ||
                    !gap.cells[2].innerText.includes('No reading yet') || !gap.querySelector('.path-guide').offsetHeight ||
                    table.scrollWidth > table.clientWidth + 1)
                  return {name, top, viewport, scroll:table.scrollTop};
                if (innerWidth === 320 && (relative.getBoundingClientRect().bottom > viewport.bottom + 1 ||
                    first.cells[1].getBoundingClientRect().top < name.bottom - 1))
                  return 'The first three sensor summaries should fit without overlap';
                if (notice.hidden || root.activeElement !== notice || button.isConnected || focusedBack.isConnected ||
                    back() || root.querySelector('.sensor-at, [data-signal-alias][aria-current]') ||
                    box.top < document.querySelector('.fixture').getBoundingClientRect().bottom + 5 ||
                    box.bottom > innerHeight - 5 || box.left < 5 || box.right > innerWidth - 5 ||
                    notice.scrollWidth > notice.clientWidth + 1)
                  return {box, focus:root.activeElement?.id, hidden:notice.hidden};
                return 'ok';
              })().then(done).catch(error => done(String(error)));
            """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Signal sensor reload at {width}px. {result}")
    if capture:
        capture()
    press_key(post, "\ue004")  # Source status.
    press_key(post, "\ue004")  # First time toggle.
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              return root.getElementById('signal-change').hidden &&
                root.activeElement?.matches('.signal-time-toggle[aria-expanded="true"]') &&
                !!root.querySelector('.sensor-at');
            """,
            "args": [],
        },
    ):
        raise AssertionError(f"Could not inspect a fresh sensor report at {width}px")


def check_selected_sensors(
    post, width, capture=None, capture_quiet=None, capture_setup=None
):
    """Keep ordered positions readable, including a sensor with no report time."""
    ready = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0], root = loadFixture('selected-sensors', true).shadowRoot;
              const get = id => root.getElementById(id);
              requestAnimationFrame(() => {
                const list = get('sensor-readings'), settings = get('sensor-settings');
                const gap = get('sensor-gap-link'), row = get('overview-sensor-row');
                const aliases = [...list.querySelectorAll('button[data-sensor]')].map(b => b.dataset.sensor);
                if (aliases.join('|') !== 'HA signal 1|HA signal 3' ||
                    get('overview-sensors').textContent !== '2 of 3 reporting' ||
                    row.scrollWidth > row.clientWidth + 1 || settings.offsetHeight < 44 ||
                    gap.offsetHeight < 44 || !settings.innerText.includes('Review sensor list'))
                  return done(false);
                settings.focus();
                get('trend-title').scrollIntoView({block:'start'});
                window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 22);
                done(root.activeElement === settings);
              });
            """,
            "args": [],
        },
    )
    if not ready:
        raise AssertionError(f"Missing sensor selection controls at {width}px")
    if capture:
        capture()
    result = post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const get = id => root.getElementById(id);
              get('sensor-gap-link').click();
              const table = get('paths-table'), row = table.querySelector('[data-signal-gap]');
              return root.activeElement === table && row.dataset.signalAlias === 'HA signal 2' &&
                row.cells[2].innerText.includes('No reading yet') && row.cells[3].textContent === '—' &&
                row.scrollWidth <= row.clientWidth + 1 && get('paths-note').innerText.includes('order in your settings');
            """,
            "args": [],
        },
    )
    if not result:
        raise AssertionError(f"Unclear waiting sensor at {width}px")
    ready = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0];
              const root = loadFixture('selected-sensors', true, {quiet:true}).shadowRoot;
              const get = id => root.getElementById(id);
              requestAnimationFrame(() => {
                const list = get('sensor-outages'), action = get('go-sources');
                const states = [...list.querySelectorAll('dd')].map(el => el.innerText);
                const stacked = list.clientWidth <= 20 * parseFloat(getComputedStyle(list).fontSize);
                for (const pair of list.children) {
                  const [label, status] = [...pair.children].map(el => el.getBoundingClientRect());
                  if (pair.offsetHeight < 44 || !pair.querySelector('button')) return done(false);
                  if (stacked ? status.top < label.bottom - 1 : status.left < label.right + 1)
                    return done(false);
                }
                if (!list.offsetHeight || states.join('|') !== 'Stale|No reading yet|Sensor unavailable' ||
                    get('overview-sensors').innerText !== '0 of 3 reporting' ||
                    get('trend-title').innerText !== 'Signal strength' ||
                    action.dataset.target !== 'sensor-gap' || list.scrollWidth > list.clientWidth + 1 ||
                    !get('overview-wifi-settings').offsetHeight || get('trend-empty').innerText.includes('Wi-Fi'))
                  return done(false);
                list.querySelector('button').focus();
                action.closest('.intro').scrollIntoView({block:'start'});
                window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
                done(root.activeElement === list.querySelector('button'));
              });
            """,
            "args": [],
        },
    )
    if not ready:
        raise AssertionError(f"Missing selected sensor status at {width}px")
    press_key(post, "\ue004")  # Tab to the second sensor, which has no report time.
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const button = root.activeElement;
              if (button?.dataset.sensor !== 'HA signal 2') return false;
              const ring = getComputedStyle(button, '::after');
              const row = button.closest('div').getBoundingClientRect();
              const text = button.closest('dt').nextElementSibling.getBoundingClientRect();
              return parseFloat(ring.outlineWidth) >= 2 && parseFloat(ring.height) >= 44 &&
                row.top > document.querySelector('.fixture').getBoundingClientRect().bottom + 4 &&
                row.bottom < innerHeight - 4 &&
                root.elementFromPoint(text.left + 2, text.top + text.height / 2) === button;
            """,
            "args": [],
        },
    ):
        raise AssertionError(f"Quiet sensor hit area or focus at {width}px")
    if capture_quiet:
        capture_quiet()
    press_key(post, "\ue007")
    press_key(post, "\ue004")
    check_report_link_focus(
        post, '[data-signal-alias="HA signal 2"] .sensor-back', width
    )
    press_key(post, "\ue00c")
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              return root.activeElement?.dataset.sensor === 'HA signal 2' &&
                !root.getElementById('page-overview').hidden && !root.querySelector('.sensor-back');
            """,
            "args": [],
        },
    ):
        raise AssertionError(f"Escape did not return to the quiet sensor at {width}px")
    ready = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0];
              const root = loadFixture('selected-sensors', true, {setup:true}).shadowRoot;
              const get = id => root.getElementById(id);
              requestAnimationFrame(() => {
                get('go-sources').click();
                const list = get('sensor-list-link'), entities = get('sensor-entities-link');
                const table = get('paths-table');
                const rows = [...table.querySelectorAll('[data-signal-gap]')];
                const statuses = rows.map(row => row.cells[2].firstChild.textContent);
                if (root.activeElement !== table || list.offsetHeight < 44 || entities.offsetHeight < 44 ||
                    list.closest('tr') !== rows[0] || entities.closest('tr') !== rows[1] ||
                    table.querySelectorAll('.sensor-action').length !== 2 ||
                    statuses.join('|') !== 'Sensor not found|Sensor disabled|Waiting for setup|Check sensor type' ||
                    rows.some(row => row.scrollWidth > row.clientWidth + 1 || row.cells[3].textContent !== '—'))
                  return done(false);
                const search = get('path-filter');
                for (const [query, visible, hidden] of [['HA signal 2', entities, list], ['HA signal 4', list, entities],
                    ['HA signal 1', list, entities]]) {
                  search.value = query;
                  search.dispatchEvent(new Event('input'));
                  if (visible.offsetHeight < 44 || hidden.offsetHeight ||
                      visible.closest('tr').dataset.signalAlias !== query) return done(false);
                }
                search.value = '';
                search.dispatchEvent(new Event('input'));
                table.focus();
                get('paths-note').scrollIntoView({block:'start'});
                window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
                done(root.activeElement === table && entities.offsetHeight >= 44);
              });
            """,
            "args": [],
        },
    )
    if not ready:
        raise AssertionError(f"Incorrect selected sensor setup links at {width}px")
    press_key(post, "\ue004")
    check_report_link_focus(post, "#sensor-list-link", width)
    if capture_setup:
        capture_setup()
    press_key(post, "\ue004")
    check_report_link_focus(post, "#sensor-entities-link", width)
    ready = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0], root = loadFixture('disabled-sensor', true).shadowRoot;
              const get = id => root.getElementById(id);
              requestAnimationFrame(() => {
                const row = get('overview-sensor-row'), link = get('sensor-disabled-link');
                link.focus();
                done(root.activeElement === link && link.offsetHeight >= 44 &&
                  link.getAttribute('href') === '/config/entities' && row.scrollWidth <= row.clientWidth + 1 &&
                  row.innerText.includes('Disabled sensor found') && !get('sensor-preview').offsetHeight &&
                  !get('sensor-settings').offsetHeight && !get('sensor-gap-link').offsetHeight);
              });
            """,
            "args": [],
        },
    )
    if not ready:
        raise AssertionError(f"Unclear disabled sensor guidance at {width}px")


def check_sensor_gaps(post, width, capture=None, capture_overview=None):
    """Keep the matching gap visible when a keyboard user follows the shortcut."""
    ready = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0];
              const root = loadFixture('sensor-gaps', true).shadowRoot;
              const get = id => root.getElementById(id);
              requestAnimationFrame(() => {
                const list = get('sensor-readings'), item = list.lastElementChild;
                const label = item?.querySelector('.sensor-difference');
                if (list.querySelectorAll('meter').length !== 2 ||
                    !label?.offsetHeight || label.textContent !== 'Reporting again' ||
                    item.querySelector('.sensor-prior') || list.scrollWidth > list.clientWidth + 1 ||
                    get('overview-sensors').textContent !== '2 of 6 reporting' ||
                    get('overview-wifi').textContent !== 'Local monitoring is off')
                  return done(false);
                get('sensor-preview').scrollIntoView({block:'start'});
                window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
                done(true);
              });
            """,
            "args": [],
        },
    )
    if not ready:
        raise AssertionError(f"Missing returning sensor at {width}px")
    if capture_overview:
        capture_overview()
    ready = post(
        "/execute/sync",
        {
            "script": """
                const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
                const get = id => root.getElementById(id);
                get('tab-sources').click();
                const field = get('path-filter');
                field.value = 'HA signal 3';
                field.dispatchEvent(new Event('input'));
                get('tab-overview').click();
                const link = get('sensor-gap-link');
                link.focus();
                return root.activeElement === link && link.offsetHeight >= 44;
            """,
            "args": [],
        },
    )
    if not ready:
        raise AssertionError(f"Missing mixed sensor shortcut at {width}px")
    press_key(post, "\ue007")
    result = post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const get = id => root.getElementById(id);
              const table = get('paths-table'), field = get('path-filter');
              const matches = table.querySelectorAll('tbody tr:not([hidden])');
              const row = matches[0];
              if (matches.length !== 1 || field.value !== 'HA signal 3' ||
                  root.activeElement !== table || row.dataset.signalAlias !== field.value ||
                  row.cells[2].firstChild.textContent !== 'Value unknown' ||
                  row.cells[3].textContent !== 'Last valid report 43 s ago')
                return 'Filter, status, focus or last valid time changed';
              const box = table.getBoundingClientRect(), bounds = row.getBoundingClientRect();
              const top = Math.max(box.top + table.querySelector('thead').offsetHeight,
                document.querySelector('.fixture').getBoundingClientRect().bottom);
              if (bounds.top < top - 1 || bounds.bottom > Math.min(innerHeight, box.bottom) + 1)
                return 'Gap outside scroll area ' + JSON.stringify({bounds, box, top});
              field.value = '';
              field.dispatchEvent(new Event('input'));
              row.scrollIntoView({block:'center'});
              const gaps = [...table.querySelectorAll('[data-signal-gap]')];
              for (const gap of gaps) {
                const age = gap.querySelector('.signal-gap-age');
                if (!age) return 'Missing elapsed time';
                const range = document.createRange();
                range.selectNodeContents(age);
                if (range.getClientRects().length !== 1)
                  return 'Split number or unit in ' + age.textContent;
              }
              if (gaps.length !== 4 || gaps.some(item => item.querySelector('button,.signal-comparison') ||
                  item.cells[1].textContent !== 'Signal strength' ||
                  !item.querySelector('.path-guide')?.offsetHeight || !item.cells[3].offsetHeight ||
                  [...item.cells].some(cell => cell.scrollWidth > cell.clientWidth + 1)) ||
                  table.scrollWidth > table.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth + 1)
                return 'Mixed sensor rows clipped or carrying old values';
              return 'ok';
            """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Sensor gap at {width}px. {result}")
    if capture:
        capture()
    print(f"PASS: sensor gap shortcut kept the selected report visible at {width}px")


def check_sensor_times(post, width, capture=None, *, sensor=4):
    """Open receipt times from a filtered list using the real keyboard and pointer."""
    post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0];
              const root = loadFixture('many-sensors', true).shadowRoot;
              requestAnimationFrame(() => {
                root.getElementById('tab-sources').click();
                requestAnimationFrame(() => {
                  root.getElementById('path-filter').focus();
                  done(true);
                });
              });
            """,
            "args": [],
        },
    )
    query = f"signal {sensor}"
    age = {4: 28, 8: 97}[sensor]
    for key in query:
        press_key(post, key)
    for _ in range(3):  # Clear filter, table, time disclosure.
        press_key(post, "\ue004")
    press_key(post, "\ue007")

    def check(opened):
        result = post(
            "/execute/sync",
            {
                "script": """
                const [opened, query, age] = arguments;
                const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
                const table = root.getElementById('paths-table');
                const rows = table.querySelectorAll('tbody tr:not([hidden])');
                const row = rows[0], toggle = row?.querySelector('.signal-time-toggle');
                if (rows.length !== 1 || row.dataset.currentSignal !== 'HA ' + query ||
                    root.getElementById('path-filter').value !== query ||
                    root.activeElement !== toggle || toggle.getAttribute('aria-expanded') !== String(opened))
                  return 'Selection, filter or focus lost';
                const target = toggle.getBoundingClientRect(), box = table.getBoundingClientRect();
                const name = document.createRange();
                name.selectNodeContents(row.cells[0].firstChild);
                const bounds = name.getBoundingClientRect();
                if (name.toString() !== 'HA ' + query || name.getClientRects().length !== 1 ||
                    bounds.right + 2 > target.left || bounds.left < box.left)
                  return 'Split or obscured sensor name ' + JSON.stringify({bounds,target});
                const elapsed = toggle.querySelector('.signal-current-age');
                const label = elapsed.getBoundingClientRect();
                const style = getComputedStyle(toggle);
                if (label.left - target.left < 12 || target.right - label.right < 4 ||
                    parseFloat(style.paddingInlineStart) < 4 || label.height > target.height ||
                    elapsed.scrollWidth > elapsed.clientWidth + 1 ||
                    elapsed.textContent !== (age === 97 ? '1 min 37 s ago' : '28 s ago'))
                  return 'Age or arrow touches the focus ring ' + JSON.stringify({target,label});
                const top = Math.max(box.top + table.querySelector('thead').offsetHeight,
                  document.querySelector('.fixture').getBoundingClientRect().bottom);
                const bottom = Math.min(innerHeight, box.bottom);
                if (target.width < 44 || target.height < 44 || target.top < top - 1 || target.bottom > bottom + 1 ||
                    table.scrollWidth > table.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth + 1)
                  return 'Disclosure obscured or undersized ' + JSON.stringify({target,top,bottom});
                const details = row.querySelector('.sensor-at');
                if (opened) {
                  if (!details || toggle.getAttribute('aria-describedby') !== details.id ||
                      details.getBoundingClientRect().bottom > bottom + 1 ||
                      details.getBoundingClientRect().top < target.bottom - 1)
                    return 'Receipt times hidden or overlapping';
                  const stamps = [...details.querySelectorAll('time')];
                  if (stamps.length !== 2 || !stamps.every((stamp, i) =>
                      stamp.innerText.includes('GMT') &&
                      Date.parse(stamp.dateTime) === (1800000000 - age - i * 20) * 1000))
                    return 'Missing current or previous clock reading';
                } else if (details || toggle.hasAttribute('aria-describedby')) return 'Stale receipt times';
                return [Math.round(target.left + target.width / 2), Math.round(target.top + target.height / 2)];
                """,
                "args": [opened, query, age],
            },
        )
        if not isinstance(result, list):
            raise AssertionError(f"Report times at {width}px: {result}")
        return result

    check(True)
    if capture:
        capture()
    press_key(post, "\ue00c")
    pointer = select_at(post, width, *check(False))
    check(True)
    press_key(post, "\ue00c")
    check(False)
    print(
        f"PASS: {query} receipt times by keyboard and {pointer} at {width} CSS pixels"
    )


def check_sensor_forced_colors(post):
    """Keep the phone's reduced motion preference while checking the prior tick."""
    reduced = {"name": "prefers-reduced-motion", "value": "reduce"}

    def media(*features):
        post(
            "/goog/cdp/execute",
            {
                "cmd": "Emulation.setEmulatedMedia",
                "params": {"features": [reduced, *features]},
            },
        )

    try:
        media({"name": "forced-colors", "value": "active"})
        if not post(
            "/execute/sync",
            {
                "script": """
                  const panel = document.querySelector('spectrum-observatory-panel');
                  const tick = panel.shadowRoot.querySelector('#sensor-readings .sensor-prior');
                  const style = getComputedStyle(tick);
                  return matchMedia('(forced-colors: active)').matches &&
                    style.forcedColorAdjust === 'none' && style.visibility === 'visible' &&
                    tick.offsetWidth >= 2 && tick.offsetHeight > 0 && Number(style.zIndex) > 0 &&
                    style.backgroundColor !== 'rgba(0, 0, 0, 0)' &&
                    style.backgroundColor !== getComputedStyle(panel).backgroundColor;
                """,
                "args": [],
            },
        ):
            raise AssertionError("Previous sensor tick lost in forced colors")
    finally:
        media()
    print("PASS: previous sensor tick has a distinct fill in forced colors")


def check_sensor_report_scroll(post):
    """Reading another report should survive a poll while focus stays on a sensor."""
    result = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0];
              const root = loadFixture('many-sensors', true).shadowRoot;
              const get = id => root.getElementById(id);
              const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
              (async () => {
                await document.fonts.ready;
                await frame();
                const shortcut = root.querySelector('#sensor-readings [data-sensor="HA signal 1"]');
                shortcut.focus();
                shortcut.click();
                await frame();
                const table = get('paths-table');
                const selected = () => table.querySelector('[aria-current][data-current-signal="HA signal 1"]');
                const last = () => table.querySelector('[data-current-signal="HA signal 8"]').getBoundingClientRect();
                table.scrollIntoView({block:'center', behavior:'instant'});
                table.scrollTop = table.scrollHeight;
                await frame();
                const inner = table.scrollTop, outer = window.scrollY, bottom = last().bottom;
                const bounds = table.getBoundingClientRect();
                if (innerWidth !== 320 || innerHeight !== 720 ||
                    parseFloat(getComputedStyle(document.documentElement).fontSize) < 20 ||
                    !selected() || root.activeElement !== selected() || selected().getBoundingClientRect().bottom > bounds.top ||
                    inner <= 0 || outer <= 0 || bottom > innerHeight || Math.abs(bottom - bounds.bottom) > 2)
                  return 'Expected sensor 1 focused above the table and sensor 8 in view';
                const refresh = get('refresh');
                refresh.click();
                if (refresh.getAttribute('aria-disabled') !== 'true') return 'Refresh did not start';
                await frame();
                await frame();
                if (refresh.hasAttribute('aria-disabled') || !selected() || root.activeElement !== selected() ||
                    Math.abs(table.scrollTop - inner) > 1 || Math.abs(window.scrollY - outer) > 1 ||
                    Math.abs(last().bottom - bottom) > 1)
                  return {active:root.activeElement?.dataset.currentSignal, before:[inner, outer, bottom],
                    after:[table.scrollTop, window.scrollY, last().bottom]};
                refresh.focus();
                refresh.click();
                if (root.activeElement !== refresh || refresh.getAttribute('aria-disabled') !== 'true')
                  return 'Refresh lost focus during the request';
                await frame();
                if (root.activeElement !== refresh || refresh.hasAttribute('aria-disabled'))
                  return 'Refresh lost focus or remained unavailable after the reply';
                return 'ok';
              })().then(done).catch(error => done(String(error)));
            """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Sensor report scroll at 320px: {result}")
    print("PASS: sensor refresh kept focus and the report being read in view")


def check_sensor_focus_loss(post):
    """Keep focus across a neighbor's removal, then recover if the focused sensor goes away."""
    result = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0], scenario = {};
              const root = loadFixture('many-sensors', true, scenario).shadowRoot;
              const get = id => root.getElementById(id);
              const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
              (async () => {
                await document.fonts.ready;
                await frame();
                get('sensor-toggle').click();
                const list = get('sensor-readings');
                const neighbor = list.querySelector('[data-sensor="HA signal 7"]');
                neighbor.focus();
                let blurred = false;
                neighbor.addEventListener('blur', () => { blurred = true; }, {once:true});
                scenario.removeLast = true;
                get('refresh').click();
                await frame();
                if (blurred || root.activeElement !== neighbor || list.childElementCount !== 7)
                  return 'Removing another sensor interrupted focus';
                neighbor.click();
                await frame();
                const back = root.querySelector('.sensor-back');
                if (root.activeElement?.dataset.currentSignal !== 'HA signal 7' || !back)
                  return 'Wrong report after removal';
                back.focus();
                scenario.removeLast = false;
                get('refresh').click();
                await frame();
                if (root.activeElement !== back || list.childElementCount !== 8)
                  return 'Returning sensor interrupted Back';
                back.click();
                await frame();
                if (root.activeElement !== neighbor || neighbor.getBoundingClientRect().bottom > innerHeight ||
                    neighbor.getBoundingClientRect().top < document.querySelector('.fixture').getBoundingClientRect().bottom)
                  return 'Sensor shortcut out of view after Back';
                const last = list.querySelector('li:last-child button');
                const fallback = get('go-sources');
                last.focus();
                last.scrollIntoView({block:'center', behavior:'instant'});
                await frame();
                const header = document.querySelector('.fixture').getBoundingClientRect().bottom;
                if (innerWidth !== 320 || innerHeight !== 1080 ||
                    parseFloat(getComputedStyle(document.documentElement).fontSize) < 20 ||
                    root.activeElement !== last || last.dataset.sensor !== 'HA signal 8' ||
                    fallback.getBoundingClientRect().bottom > 0) return 'Missing offscreen precondition';
                scenario.removeLast = true;
                get('refresh').click();
                await frame();
                const box = fallback.getBoundingClientRect();
                if (last.isConnected || get('sensor-readings').childElementCount !== 7 ||
                    root.activeElement !== fallback || box.height < 44 || box.top < header ||
                    box.bottom > innerHeight || box.left < 0 || box.right > innerWidth)
                  return {active:root.activeElement?.id, top:box.top, bottom:box.bottom};
                return 'ok';
              })().then(done).catch(error => done(String(error)));
            """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Sensor focus recovery at 320px: {result}")
    print("PASS: focus stayed on sensor 7 through removal and return of sensor 8")
    print("PASS: focus returned to a visible shortcut after sensor removal")


def check_reconnect(post, width):
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], root = loadFixture('live', false).shadowRoot;
root.getElementById('tab-spectrum').click();
requestAnimationFrame(() => {
  const bin = root.getElementById('bin');
  bin.focus();
  done(root.activeElement === bin);
});
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Cannot focus live cursor at {width}px")
    # Establish keyboard input even when the previous check used touch.
    press_key(post, "\ue012")
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const panel = document.querySelector('spectrum-observatory-panel');
const get = id => panel.shadowRoot.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  const admin = get('menu').hass;
  const offline = {...admin, connected: false};
  if (!get('bin').matches(':focus-visible')) throw Error('Missing keyboard focus on cursor');
  panel.hass = offline;
  await frame();
  const status = get('signal-status');
  const focused = () => panel.shadowRoot.activeElement === status && status.matches(':focus-visible') &&
    parseFloat(getComputedStyle(status).outlineWidth) > 0;
  if (!focused() || !status.textContent.includes('Disconnected') ||
      get('refresh').getClientRects().length || get('workspace-body').getClientRects().length ||
      !get('signal-detail').textContent.includes('automatically') ||
      get('strip').scrollWidth > get('strip').clientWidth) throw Error('Missing disconnect notice');
  panel.hass = admin;
  await frame();
  if (panel.shadowRoot.activeElement !== get('tab-spectrum') ||
      !get('rf-body').getClientRects().length || !get('trace').childElementCount)
    throw Error('Failed to restore live chart');
  panel.hass = offline;
  await frame();
  if (!focused()) throw Error('Missing keyboard focus on repeat disconnect');
  done('ok');
})().catch(error => done(String(error)));
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(result)
    print(f"PASS: disconnect and automatic recovery at {width} CSS pixels")


def check_wifi_focus(post, width, capture_restrictions=None):
    result = post("/execute/async", {"script": WIFI_FOCUS, "args": []})
    if result != "ok":
        raise AssertionError(result)
    print(f"PASS: Wi-Fi cache and inventory focus recovery at {width} CSS pixels")
    if not post(
        "/execute/async",
        {
            "script": """
              const done = arguments[arguments.length - 1];
              const root = loadFixture('empty', false).shadowRoot;
              requestAnimationFrame(() => {
                const button = root.querySelector('#overview-wifi-bars button[data-band="5 GHz"]');
                if (!button) return done(false);
                button.focus();
                const row = button.closest('li');
                const meter = row.querySelector('meter');
                const stripe = meter.nextElementSibling;
                done(root.activeElement === button && button.offsetHeight >= 44 &&
                  button.scrollWidth <= button.clientWidth + 1 &&
                  (innerWidth > 320 || meter.clientWidth >= row.clientWidth - 1) &&
                  Math.abs(stripe.getBoundingClientRect().width - meter.clientWidth / 4) <= 1);
              });
            """,
            "args": [],
        },
    ):
        raise AssertionError(f"Wi-Fi band shortcut clipped at {width}px")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const meter = root.querySelector('#wifi-band-bars meter');
              return root.activeElement.id === 'wifi-hardware-title' &&
                root.getElementById('wifi-band-filter').value === '5 GHz' &&
                root.getElementById('wifi-hardware-rows').children.length === 1 &&
                meter.value === 18 && meter.max === 24 && meter.getBoundingClientRect().bottom <= innerHeight;
            """,
            "args": [],
        },
    ):
        raise AssertionError(
            f"Overview did not open the matching Wi-Fi band at {width}px"
        )
    if not post(
        "/execute/sync",
        {
            "script": """
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const list = root.querySelector('#wifi-hardware-rows .restrictions');
        const checks = root.querySelector('#wifi-hardware-rows .radar-checks');
        if (!list || !checks || checks.children.length !== 5 ||
            [...checks.children].some(row => row.scrollWidth > row.clientWidth + 1)) return false;
        const counts = root.querySelectorAll('#wifi-hardware-rows .channel-count');
        if (counts.length !== 2 || ![...counts].every(row => {
          const label = row.firstElementChild.getBoundingClientRect();
          const value = row.lastElementChild.getBoundingClientRect();
          return label.right <= value.left && Math.abs(label.top - value.top) < 1;
        })) return false;
        checks.lastElementChild.scrollIntoView({block:'center', behavior:'instant'});
        const headers = [...root.querySelectorAll('#wifi-antennas thead th')];
        if (headers.length !== 3 || !headers.every(header => {
          const range = document.createRange();
          range.selectNodeContents(header);
          return range.getClientRects().length === 1 && header.scrollWidth <= header.clientWidth + 1;
        })) return false;
        return [...list.querySelectorAll('dd')].map(e => e.textContent).join() === '4 of 18,3 of 18,12 of 18,6 of 18' &&
          [...list.children].every(row => row.firstElementChild.getBoundingClientRect().right <=
            row.lastElementChild.getBoundingClientRect().left && row.scrollWidth <= row.clientWidth + 1);
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            f"Wi-Fi restrictions or antenna headings missing or clipped at {width}px"
        )
    if capture_restrictions:
        capture_restrictions()
    print(f"PASS: direct Wi-Fi band shortcut at {width} CSS pixels")
    result = post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = loadFixture('empty', false).shadowRoot;
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      (async () => {
        await frame();
        root.querySelector('#go-sources').click();
        await frame();
        await frame();
        const heading = root.querySelector('#wifi-hardware-title');
        const first = root.querySelector('#wifi-band-bars meter').getBoundingClientRect();
        const top = document.querySelector('.fixture').getBoundingClientRect().bottom;
        if (root.activeElement !== heading || heading.getBoundingClientRect().top < top ||
            first.top < top || first.bottom > innerHeight || first.width <= 0)
          throw Error('Band shortcut did not show the heading and first count');
        const filter = root.querySelector('#wifi-band-filter');
        filter.focus();
        const bars = [...root.querySelectorAll('#wifi-band-bars meter')];
        for (const [index, meter] of bars.entries()) {
          const disabled = [1, 0, 6][index];
          const stripe = meter.nextElementSibling;
          const fill = getComputedStyle(meter);
          const box = meter.getBoundingClientRect();
          const [width, height] = fill.backgroundSize.split(' ');
          if (!fill.backgroundImage.includes('linear-gradient') || fill.backgroundRepeat !== 'no-repeat' ||
              height !== '100%' || !width.endsWith('%') ||
              !(Math.abs(parseFloat(width) - 100 * meter.value / 24) < .001))
            return next('Incorrect frequency count width');
          if (!disabled && !stripe) continue;
          if (!stripe || !disabled) return next('Incorrect disabled segment');
          const rect = stripe.getBoundingClientRect();
          if (Math.abs(box.height - rect.height) > 1 || Math.abs(box.top - rect.top) > 1)
            return next('Mismatched frequency count heights');
          if (Math.abs(rect.left - box.left - box.width * meter.value / 24) > 1 ||
              Math.abs(rect.width - box.width * disabled / 24) > 1 ||
              rect.height < 4 || !getComputedStyle(stripe).backgroundImage.includes('repeating-linear-gradient'))
            return next('Wrong Wi-Fi band scale or pattern');
        }
        next(root.activeElement === filter && bars.map(m => m.value).join() === '13,11,18' &&
          bars.every(m => m.max === 24) && filter.options.length === 3);
      })().catch(err => next(String(err)));
    """,
            "args": [],
        },
    )
    if result is not True:
        raise AssertionError(f"Missing common Wi-Fi scale at {width}px: {result}")
    press_key(post, "\ue015")  # Arrow down to the first band.
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const filter = get('wifi-band-filter');
      const bars = [...get('wifi-band-bars').querySelectorAll('meter')];
      const rows = get('wifi-hardware-rows');
      get('wifi-band-viz').scrollIntoView({block:'center',behavior:'instant'});
      const bounds = filter.getBoundingClientRect();
      return bounds.left >= 0 && bounds.right <= innerWidth && bounds.top >= 25 && bounds.bottom <= innerHeight &&
        root.activeElement === filter && filter.value === '2.4 GHz' &&
        bars.map(m => m.value).join() === '13,11' && bars.every(m => m.max === 24) &&
        bars.map(m => m.closest('li').firstElementChild.textContent).join() === 'Adapter 0,Adapter 8' &&
        !bars[1].nextElementSibling && bars[0].nextElementSibling &&
        get('wifi-band-key').textContent.includes('disabled frequencies') &&
        bars.every(m => m.getAttribute('aria-label').startsWith('2.4 GHz · Adapter ')) &&
        rows.children.length === 2 && !rows.textContent.includes('5 GHz') &&
        get('wifi-band-summary').textContent.includes('2.4 GHz') &&
        document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            f"Wi-Fi comparison lost selection, scale or layout at {width}px"
        )
    print(f"PASS: keyboard Wi-Fi band comparison at {width} CSS pixels")


WIFI_STALE = """
const next = arguments[arguments.length - 1];
const root = loadFixture('stale-wifi', true).shadowRoot;
const get = id => root.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  const link = get('wifi-stale-link');
  if (link.hidden || !link.clientWidth || link.scrollWidth > link.clientWidth + 1 ||
      get('overview-wifi-plot').dataset.kind !== 'channels' || !get('wifi-cache-link').hidden)
    return next('Stale source hid the healthy Wi-Fi chart or counted as a cache failure');
  link.click();
  await frame();
  get('wifi-select').scrollIntoView({block:'center', behavior:'instant'});
  await frame();
  const status = get('wifi-empty');
  const action = get('wifi-alternative');
  const box = action.getBoundingClientRect();
  if (action.hidden || action.textContent !== 'View channels from Home Assistant / Radio 1' ||
      box.height < 44 || box.bottom > innerHeight || box.left < 0 || box.right > innerWidth)
    return next('Wi-Fi recovery action is missing or clipped');
  if (root.activeElement !== get('wifi-title') || get('wifi-select').value !== 'studio-upstairs' ||
      !get('wifi-table').hidden || !get('wifi-radio').hidden || !get('wifi-survey').hidden ||
      status.hidden || !status.textContent.includes('GMT') || status.scrollWidth > status.clientWidth + 1 ||
      status.getBoundingClientRect().bottom > innerHeight || get('wifi-title').getBoundingClientRect().top < 40 ||
      document.documentElement.scrollWidth > document.documentElement.clientWidth + 1)
    return next('Stale Wi-Fi report has incorrect focus, retained measurements or clipped status');
  next('ok');
})().catch(err => next(String(err)));
"""

WIFI_REMOVAL = """
const next = arguments[arguments.length - 1];
const scenario = {};
const root = loadFixture('radio-secondary', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  get('wifi-radio-link').click();
  const select = get('wifi-select');
  if (get('wifi-radio').hidden || select.value !== 'Home Assistant:Radio 2')
    return next('No initial secondary radio');
  select.focus();
  scenario.rotate = true;
  get('refresh').click();
  await frame();
  if (root.activeElement !== select || select.value || !get('wifi-radio').hidden ||
      !get('wifi-table').hidden || !get('wifi-observer').textContent.includes('Radio 2 isn’t in this update') ||
      !get('wifi-method').textContent.includes('Showing 4 of 6 interfaces for Home Assistant') ||
      get('wifi-observer').scrollWidth > get('wifi-observer').clientWidth + 1 ||
      document.documentElement.scrollWidth > document.documentElement.clientWidth + 1)
    return next('Partial interface report lost the selection or substituted readings');
  scenario.rotate = false;
  get('refresh').click();
  await frame();
  if (root.activeElement !== select || select.value !== 'Home Assistant:Radio 2' ||
      get('wifi-radio').hidden || get('wifi-method').textContent.includes('4 of 6'))
    return next('Returning interface did not recover its own timing');
  scenario.removeSecondary = true;
  get('refresh').click();
  await frame();
  select.scrollIntoView({block:'center', behavior:'instant'});
  await frame();
  const message = get('wifi-empty');
  if (root.activeElement !== select || select.value || !select.selectedOptions[0]?.disabled ||
      !get('wifi-radio').hidden || !get('wifi-table').hidden || message.hidden ||
      !message.textContent.includes('Choose another source') ||
      message.getBoundingClientRect().bottom > innerHeight || select.getBoundingClientRect().top < 40 ||
      document.documentElement.scrollWidth > document.documentElement.clientWidth + 1)
    return next('Missing selection lost focus, substituted readings or clipped recovery text');
  next('ok');
})().catch(err => next(String(err)));
"""


def check_channel_search(post, output, root, session):
    """Use actual keystrokes to find both signal scales in a long channel list."""
    result = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[arguments.length - 1];
              document.documentElement.style.fontSize = '125%';
              const panel = loadFixture('channel-search', true).shadowRoot;
              requestAnimationFrame(() => {
                panel.getElementById('tab-sources').click();
                requestAnimationFrame(() => {
                  const input = panel.getElementById('channel-filter');
                  input.focus();
                  input.scrollIntoView({block:'center', behavior:'instant'});
                  done(panel.activeElement === input);
                });
              });
            """,
            "args": [],
        },
    )
    if result is not True:
        raise AssertionError("Wi-Fi channel search unavailable")
    for keys, expected in (("2437", 2), ("9", 0), ("\ue00c", 15)):
        for key in keys:
            press_key(post, key)
        result = post(
            "/execute/sync",
            {
                "script": """
                  const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
                  const get = id => root.getElementById(id);
                  const rows = [...get('wifi-rows').rows].filter(row => !row.hidden);
                  const search = get('channel-filter');
                  const count = get('channel-count').textContent;
                  if (rows.length === 2) {
                    const handled = new KeyboardEvent('keydown', {key:'Escape', bubbles:true, cancelable:true});
                    handled.preventDefault();
                    search.dispatchEvent(handled);
                    if (search.value !== '2437' || root.activeElement !== search) return 'Handled key cleared search';
                  }
                  const fits = el => el.clientWidth && el.scrollWidth <= el.clientWidth + 1;
                  if (rows.length !== arguments[0] || root.activeElement !== search ||
                      get('wifi-table').hidden !== !rows.length || !fits(document.documentElement) ||
                      !fits(get('channel-tools')) || !fits(search)) return 'Layout or focus';
                  if (!rows.length) return count.includes('No matching channels') ? 'ok' : 'Missing empty state';
                  if (rows.length === 15)
                    return !search.value && get('channel-clear').hidden && count === '14 channels' ? 'ok' : 'Reset';
                  if (count !== '1 of 14 channels' || !rows.every(row => row.textContent.includes('Channel 6') &&
                      [...row.cells].every(fits)) || !rows[0].textContent.includes('9 of 11') ||
                      !rows[1].textContent.includes('2 of 11')) return 'Incorrect channel or scale';
                  return 'ok';
                """,
                "args": [expected],
            },
        )
        if result != "ok":
            raise AssertionError(f"Wi-Fi search with {expected} rows: {result}")
        if expected == 2:
            save_capture(
                output / "wifi-search-phone.png", screenshot(root, session, 320, 1080)
            )
    print("PASS: Wi-Fi channel search and Escape at 320 CSS pixels")
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const scenario = {revision: 1};
const panel = loadFixture('channel-search', true, scenario).shadowRoot;
const get = id => panel.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await frame();
  get('tab-sources').click();
  const search = get('channel-filter');
  search.value = '2437';
  search.dispatchEvent(new Event('input'));
  const first = () => get('wifi-channel-bars').querySelector('details');
  first().open = true;
  const summary = first().querySelector('summary');
  summary.focus();
  get('refresh').click();
  await frame();
  if (panel.activeElement !== summary || !first().open || search.value !== '2437')
    return done('Ordinary update lost channel state');
  scenario.revision = 3;
  get('refresh').click();
  await frame();
  const title = get('wifi-title');
  if (panel.activeElement !== title || title.getBoundingClientRect().bottom > innerHeight ||
      first().open || search.value || get('channel-count').textContent !== '14 channels')
    return done('Replacement retained the previous filter or lost focus');
  done('ok');
})().catch(err => done(String(err)));
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(result)
    print("PASS: same-name Wi-Fi replacement reset channel state and restored focus")


WIFI_SIGNALS = """
const next = arguments[arguments.length - 1];
document.documentElement.style.fontSize = '125%';
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const table = root.getElementById('wifi-table');
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  table.focus();
  table.scrollIntoView({block: 'center', behavior: 'instant'});
  await frame();
  const rows = [...root.querySelectorAll('#wifi-rows tr')];
  const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
  const mixed = rows.slice(1, 3);
  const singleLine = el => {
    if (!el) return false;
    const style = getComputedStyle(el);
    const padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
    return el.clientHeight <= parseFloat(style.lineHeight) + padding + 1;
  };
  if (root.activeElement !== table || rows.length !== 7 || !fits(table) || !fits(document.documentElement) ||
      !singleLine(rows[0]?.cells[1]) || !mixed.every(row =>
        singleLine(row.querySelector('th .muted')) && singleLine(row.cells[1])) ||
      !rows.every(row => [...row.cells].every(fits)) ||
      getComputedStyle(rows[1].cells[2], '::before').content.indexOf('Median') === -1 ||
      rows[2].cells[3].getBoundingClientRect().bottom > table.getBoundingClientRect().bottom + 1)
    return next('Missing or clipped channel measurements');
  next('ok');
})().catch(err => next(String(err)));
"""

WIFI_AIRTIME = """
const next = arguments[arguments.length - 1];
document.documentElement.style.fontSize = '125%';
const channelScan = arguments[0];
const root = loadFixture('airtime', true, {channelScan}).shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
  const check = plot => {
    const bars = Array.from(plot.querySelectorAll('meter'));
    return fits(plot) && bars.length === (channelScan ? 5 : 4) &&
      (!channelScan || (bars[4].value === 185 && bars[4].getAttribute('aria-label') === 'Scan time on this channel')) &&
      bars[0].value === 4213 && bars[1].value === 690 &&
      bars[2].value === 1329 && bars[3].value === 0 &&
      plot.textContent.includes('Received on this network') && plot.textContent.includes('Extension channel busy') &&
      bars.every(bar => bar.max === 10000 && bar.getBoundingClientRect().width > 100) &&
      Array.from(plot.querySelectorAll('li, span')).every(fits);
  };
  if (!fits(document.documentElement) || !check(root.querySelector('#overview-wifi-plot')))
    return next('Missing or clipped airtime preview');
  root.querySelector('#measure-noise button').click();
  await frame();
  const selected = () => root.querySelector('#wifi-observer').textContent;
  const picker = root.querySelector('#wifi-select');
  if (picker.selectedOptions[0].text !== 'Radio 2 · Noise' ||
      selected() !== 'Home Assistant / Radio 2' || !root.querySelector('#wifi-survey').textContent.includes('-89'))
    return next('Noise shortcut selected a different adapter');
  root.querySelector('#tab-overview').click();
  await frame();
  const preview = root.querySelector('#overview-wifi-plot');
  if (!check(preview) || !preview.textContent.includes('Home Assistant / Radio 1'))
    return next('Inspector replaced the airtime preview');
  root.querySelector('#go-sources').click();
  await frame();
  if (selected() !== 'Home Assistant / Radio 1' || root.activeElement?.id !== 'wifi-title')
    return next('Airtime shortcut lost its adapter or focus');
  const context = document.createElement('canvas').getContext('2d');
  context.font = getComputedStyle(picker).font;
  if (picker.selectedOptions[0].text !== 'Radio 1 · Airtime')
    return next('Missing airtime label: ' + picker.selectedOptions[0].text);
  for (const option of picker.options) {
    const required = context.measureText(option.text).width + 48;
    if (required > picker.clientWidth)
      return next(option.text + ' needs ' + required + 'px, picker has ' + picker.clientWidth + 'px');
  }
  if (!root.querySelector('#wifi-empty').textContent.includes('couldn’t read the saved Wi-Fi results'))
    return next('Lost access point list status');
  const plot = root.querySelector('#wifi-airtime');
  plot.scrollIntoView({block:'center', behavior:'instant'});
  await frame();
  if (!check(plot) || !fits(document.documentElement) || !root.querySelector('#wifi-busy-viz').hidden ||
      plot.getBoundingClientRect().top < 40 || plot.getBoundingClientRect().bottom > innerHeight)
    return next('Missing or clipped interval chart');
  next('ok');
})().catch(err => next(String(err)));
"""


WIFI_BUSY = """
const next = arguments[arguments.length - 1];
document.documentElement.style.fontSize = '125%';
const root = loadFixture('busy', false).shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  const preview = root.querySelector('#overview-wifi-plot');
  const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
  if (!fits(preview) || !fits(document.documentElement) || preview.dataset.kind !== 'busy' ||
      preview.querySelector('meter')?.value !== 0.01) return next('Missing busy interval preview');
  root.querySelector('#measure-busy button').click();
  await frame();
  const meter = root.querySelector('#wifi-busy-meter');
  const detail = root.querySelector('#wifi-survey');
  const observer = root.querySelector('#wifi-observer');
  if (!fits(observer) || observer.textContent !== 'Home Assistant / Radio 1' ||
      !root.querySelector('#wifi-select').selectedOptions[0].textContent.startsWith('Radio 1'))
    return next('Selected observer is ambiguous');
  detail.scrollIntoView({block:'center', behavior:'instant'});
  await frame();
  if (!fits(document.documentElement) || !fits(detail) || !fits(root.querySelector('#wifi-busy-viz')) ||
      detail.textContent.split('%').length !== 2 || detail.textContent.split('MHz').length !== 2 ||
      meter.getBoundingClientRect().bottom > root.querySelector('#wifi-empty').getBoundingClientRect().top ||
      root.getElementById('wifi-interval').textContent !== '1 ms busy out of 10 s' ||
      !/0[.,]01%/.test(root.querySelector('#wifi-busy-value').textContent) ||
      !meter.getAttribute('aria-valuetext')?.includes('1 ms busy') ||
      meter.getBoundingClientRect().width < 200 ||
      meter.getBoundingClientRect().bottom > innerHeight || detail.getBoundingClientRect().top < 40)
    return next('Missing or clipped busy duration');
  next('ok');
})().catch(err => next(String(err)));
"""


MATTER_CHANNELS = """
const next = arguments[arguments.length - 1];
const [width, reports] = arguments;
const root = reports ? document.querySelector('spectrum-observatory-panel').shadowRoot :
  loadFixture('matter-channels', true).shadowRoot;
if (reports) root.getElementById('go-sources').click();
document.fonts.ready.then(() => requestAnimationFrame(() => {
  const view = root.getElementById(reports ? 'coverage-rows' : 'mesh-preview');
  if (!reports) {
    view.scrollIntoView({block:'start', behavior:'instant'});
    window.scrollBy({top:-45, behavior:'instant'});
  } else if (root.activeElement?.id !== 'paths-table') return next('Lost focus on receiver reports');
  const meters = [...view.querySelectorAll('.matter-channels meter')];
  const values = view => [...view.querySelectorAll('.matter-channels meter')]
    .map(m => m.value + '/' + m.max).sort().join(' ');
  const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
  if (innerWidth !== width || (width === 320 && parseFloat(getComputedStyle(document.documentElement).fontSize) < 20) ||
      !fits(document.documentElement) || !fits(reports ? root.getElementById('paths-table') : view) ||
      !view.textContent.includes('A node can appear') ||
      values(view) !== '1/5 1/5 1/8 2/8 3/5 6/8' ||
      meters.some(m => m.min !== 0 || !fits(m.parentElement) || m.clientWidth < 40 ||
        m.previousElementSibling.getBoundingClientRect().right > m.getBoundingClientRect().left ||
        m.nextElementSibling.getBoundingClientRect().left < m.getBoundingClientRect().right))
    return next('Incorrect or clipped Matter channel bars');
  const lines = [...view.querySelectorAll('.channel-signal')];
  const captions = lines.map(line => line.parentElement.firstElementChild.textContent + ' ' + line.textContent);
  if (captions.join('|') !== 'Channel 1 -71 to -64 dBm 2 nodes|Channel 6 -61 to -53 dBm 3 of 6 nodes|Channel 11 No matching signal reading')
    return next('Wrong Matter channel or signal ' + captions.join('|'));
  for (const line of lines) {
    const box = line.getBoundingClientRect();
    if (!fits(line) || box.left < 0 || box.right > innerWidth + 1 ||
        box.top < line.parentElement.querySelector('meter').getBoundingClientRect().bottom)
      return next('Clipped or overlapping signal ' + line.textContent);
    if (!line.children.length) continue;
    const [range, count] = [...line.children].map(el => el.getBoundingClientRect());
    if (range.left < box.left - 1 || count.right > box.right + 1 ||
        (range.right > count.left && range.bottom > count.top))
      return next('Overlapping Matter signal and count ' + line.textContent);
  }
  const total = [...view.querySelectorAll('.node-reading')].find(el => el.textContent.startsWith('Signal '));
  if (!total || total.textContent !== 'Signal -71 to -53 dBm 5 nodes') return next('Missing overall signal');
  const range = document.createRange();
  range.selectNodeContents(total.firstChild);
  if (range.getClientRects().length !== 1 || !fits(total) ||
      range.getBoundingClientRect().right > total.querySelector('small').getBoundingClientRect().left)
    return next('Split or crowded overall signal');
  next('ok');
}));
"""


def check_matter_channels(post, width, capture=None):
    for reports in (False, True):
        result = post(
            "/execute/async", {"script": MATTER_CHANNELS, "args": [width, reports]}
        )
        if result != "ok":
            raise AssertionError(f"{width} px, reports={reports}: {result}")
        if capture:
            capture("matter-channel-signals" if reports else "matter-channels")
    result = post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
get('path-tips-toggle').click();
const hint = get('path-channel-tip');
if (!hint.offsetHeight || hint.scrollWidth > hint.clientWidth + 1 ||
    !hint.innerText.includes('channel 6 < -70 dBm')) return 'Missing or clipped channel search tip';
const field = get('path-filter');
field.focus();
const search = query => {
  field.value = query;
  field.dispatchEvent(new Event('input'));
  return [...get('coverage-rows').querySelectorAll('tr:not([hidden])')].map(tr => tr.cells[1].firstChild.textContent).join();
};
if (search('channel 1') !== 'Matter · Wi-Fi' || search('channel 15') !== 'Matter · Thread' ||
    search('channel 5') || search('channel 6 < -70 dBm') || search('channel 1 < -70 dBm') !== 'Matter · Wi-Fi' ||
    search('channel 6 -71 dBm') || search('channel 6 -61 dBm') !== 'Matter · Wi-Fi' ||
    search('channel 1 −71dBm') !== 'Matter · Wi-Fi' || search('channel 11 -53 dBm') ||
    root.activeElement !== field || !get('path-tips').hidden)
  return 'Incorrect channel match or focus';
const status = get('path-count');
if (!status.innerText.includes('Remove the dBm value to see reports for channel 11.') ||
    !status.offsetHeight || status.scrollWidth > status.clientWidth + 1 ||
    search('channel 11') !== 'Matter · Wi-Fi' || root.activeElement !== field)
  return 'Missing or clipped channel search guidance';
return 'ok';
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"{width} px: {result}")
    print(f"PASS: Exact mesh channel search at {width} CSS pixels")
    print(f"PASS: Matter Wi-Fi channel signal ranges at {width} CSS pixels")


DIAGNOSTICS = """
const next = arguments[arguments.length - 1];
const panel = loadFixture('diagnostics', true);
const root = panel.shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await document.fonts.ready;
  await frame();
  const preview = root.querySelector('#mesh-preview');
  const action = root.querySelector('#go-sources');
  const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
  if (innerWidth !== 320 || parseFloat(getComputedStyle(document.documentElement).fontSize) < 20 ||
      !fits(document.documentElement) || !fits(preview) || !fits(action) ||
      preview.childElementCount !== 2 || !preview.textContent.includes('-64 dBm') ||
      !preview.textContent.includes('Busy channel errors 0 to 3')) return next('Missing or clipped diagnostics');
  const rssi = preview.querySelector('li span:nth-of-type(2)');
  const range = document.createRange();
  const counts = [...preview.querySelectorAll('.node-reading small')];
  if (counts.map(el => el.textContent.trim()).join('|') !==
      '4 nodes|2 nodes|1 node|2 nodes|2 nodes|1 node|3 nodes|2 nodes|1 node|2 nodes|1 node' ||
      !preview.textContent.includes('Role · Sleepy end device 2 nodes') ||
      !preview.textContent.includes('Role · Router-eligible end device 1 node') ||
      !preview.textContent.includes('Wi-Fi 802.11n 2 nodes') ||
      !preview.textContent.includes('Wi-Fi 802.11ax 1 node') ||
      counts.some(el => !fits(el.parentElement) || el.getClientRects().length !== 1))
    return next('Incorrect or clipped Matter node counts');
  range.selectNodeContents(rssi.firstChild);
  if (rssi.firstChild.textContent !== 'Signal -64 dBm' || range.getClientRects().length !== 1 ||
      range.getBoundingClientRect().right > counts[1].getBoundingClientRect().left ||
      root.querySelector('#overview-wifi').textContent !== 'No saved Wi-Fi results') return next('Ambiguous Wi-Fi reading');
  action.focus();
  preview.closest('section').scrollIntoView({block:'center',behavior:'instant'});
  await frame();
  const box = preview.getBoundingClientRect();
  if (box.top < 40 || box.bottom > innerHeight) return next('Preview outside viewport');
  next('ok');
})().catch(err => next(String(err)));
"""

EXTERNAL = """
const next = arguments[arguments.length - 1];
const panel = loadFixture('external', true);
const root = panel.shadowRoot;
requestAnimationFrame(() => requestAnimationFrame(() => {
  const preview = root.querySelector('#radio-preview');
  const action = root.querySelector('#go-sources');
  action.focus();
  preview.closest('section').scrollIntoView({block:'center',behavior:'instant'});
  const box = preview.getBoundingClientRect();
  if (innerWidth !== 320 || box.top < 40 || box.bottom > innerHeight ||
      preview.scrollWidth > preview.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth + 1 ||
      action.scrollWidth > action.clientWidth + 1 || action.textContent !== 'View radio details' ||
      preview.childElementCount !== 2 || preview.textContent.includes('expired') ||
      !preview.textContent.includes('125 kHz') || !/Loss 0[.,]02%/.test(preview.textContent) ||
      !preview.textContent.includes('Busy 0%') || root.querySelector('#measure-power').textContent !== 'No report')
    return next('Ambiguous or clipped external telemetry');
  if (preview.firstElementChild.querySelectorAll('small span').length !== 4 ||
      preview.lastElementChild.querySelectorAll('small span').length !== 2)
    return next('Missing channel or timing labels');
  for (const span of preview.querySelectorAll('span')) {
    const range = document.createRange();
    range.selectNodeContents(span);
    if (range.getClientRects().length !== 1) return next('Split metric ' + span.textContent);
  }
  next('ok');
}));
"""

EXTERNAL_TARGET = """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.querySelector('#go-sources').click();
const target = root.querySelector('[data-current-radio]');
const table = root.querySelector('#radio-table');
const box = target.getBoundingClientRect();
const column = target.cells[0].firstElementChild.getBoundingClientRect().left;
return root.activeElement === table && target.textContent.includes('relay-north') &&
  table.scrollWidth <= table.clientWidth + 1 && box.bottom > 0 && box.top < innerHeight &&
  box.height <= table.clientHeight + 1 && root.getElementById('radio-medium').textContent === 'Radio label' &&
  document.documentElement.scrollWidth <= innerWidth + 1 &&
  [...target.cells].every(cell => {
    const header = root.getElementById(cell.headers);
    const label = getComputedStyle(cell, '::before');
    const value = cell.firstElementChild.getBoundingClientRect();
    const bounds = cell.getBoundingClientRect();
    const words = header.textContent.split(' ').length;
    return header.scope === 'col' && label.content.includes(header.textContent) &&
      Math.abs(value.left - column) < 1 && value.left > bounds.left + parseFloat(label.width) &&
      value.top < bounds.top + parseFloat(label.lineHeight) && value.right <= bounds.right + 1 &&
      parseFloat(label.height) <= words * parseFloat(label.lineHeight) + 1 &&
      cell.scrollWidth <= cell.clientWidth + 1;
  });
"""

MESH_GAP = """
const [mode, shortcut, expectedStatus, expectedDetail, next] = arguments;
const root = loadFixture(mode, false).shadowRoot;
requestAnimationFrame(() => requestAnimationFrame(() => {
  const link = shortcut === 'outage'
    ? [...root.querySelectorAll('#mesh-outages button')].find(button => button.innerText.includes(expectedStatus))
    : root.querySelector('#mesh-' + shortcut + '-link');
  const status = root.querySelector('#overview-mesh');
  if (!link || link.hidden || !status.textContent.includes('1 diagnostic report') ||
      !status.textContent.includes(expectedStatus) ||
      status.getAttribute('role') !== 'status' || status.getAttribute('aria-atomic') !== 'true' ||
      document.documentElement.scrollWidth > innerWidth + 1) return next('Missing mesh notice for ' + mode);
  link.click();
  const target = root.querySelector(shortcut === 'outage'
    ? '[data-mesh-outage][aria-current]' : '[data-mesh-' + shortcut + ']');
  if (!target) return next('No selected report for ' + mode);
  const box = target.getBoundingClientRect();
  const controller = mode === 'controller-limit' || mode === 'controller-startup';
  const source = {'controller-limit':'Controller 1', 'controller-startup':'Controller 2', 'matter-first':'Matter diagnostics',
    'matter-inventory':'Matter server 1'}[mode] ?? 'Matter server 2';
  const action = target.querySelector('.mesh-action');
  if (mode === 'controller-startup' && (root.querySelectorAll('#coverage-rows .mesh-action:not([hidden])').length !== 1 ||
      !target.textContent.includes('even with the panel closed'))) return next('Missing driver guidance or duplicate links');
  const integration = controller ? 'zwave_js' : 'matter';
  const age = target.cells[3].querySelector('.report-elapsed');
  const lines = cell => {
    const range = document.createRange();
    range.selectNodeContents(cell.firstChild);
    return [...range.getClientRects()];
  };
  for (const row of root.querySelectorAll('#coverage-rows tr:not([hidden])')) {
    const [name, type, state] = row.cells;
    if (innerWidth > 700) {
      if (Array.from(row.cells).some(cell => cell.scrollWidth > cell.clientWidth + 1) ||
          name.getBoundingClientRect().right > type.getBoundingClientRect().left + 1 ||
          type.getBoundingClientRect().right > state.getBoundingClientRect().left + 1)
        return next('Overlapping report columns for ' + mode);
      continue;
    }
    const start = lines(state)[0].left;
    for (const cell of [name, type]) {
      if (lines(cell).some(rect => Math.abs(rect.left - start) > 1))
        return next('Wrapped value under ' + cell.dataset.label + ' for ' + mode);
    }
    const guide = name.querySelector('.path-guide');
    if (!guide || guide.clientWidth < name.clientWidth * .9 ||
        parseFloat(getComputedStyle(guide).fontSize) >= parseFloat(getComputedStyle(name).fontSize))
      return next('Missing or crowded guidance for ' + mode);
  }
  if (mode === 'matter-inventory' && lines(target.nextElementSibling.cells[0]).length < 2)
    return next('Expected a wrapped integration name');
  if (!age || age.textContent !== '4 s ago') return next('Missing cache age for ' + mode);
  const units = document.createRange();
  units.selectNodeContents(age);
  if (units.getClientRects().length !== 1 || age.scrollWidth > age.clientWidth + 1 ||
      target.cells[3].textContent !== 'Cache checked 4 s ago') return next('Split cache age for ' + mode);
  if (!action || action.hidden || action.getAttribute('href') !== '/config/integrations/integration/' + integration ||
      action.getBoundingClientRect().height < 44 || target.scrollWidth > target.clientWidth + 1 ||
      root.activeElement.id !== 'paths-table' || !target.textContent.includes(source) ||
      !target.textContent.includes(expectedDetail) || box.bottom > innerHeight || box.top < 28 ||
      document.documentElement.scrollWidth > innerWidth + 1) return next('Wrong mesh target for ' + mode);
  next('ok');
}));
"""

THREAD_SETUP = """
const next = arguments[arguments.length - 1];
const panel = loadFixture('thread-setup', false);
const root = panel.shadowRoot;
requestAnimationFrame(() => requestAnimationFrame(() => {
  const preview = root.querySelector('#setup-preview');
  const links = preview.querySelectorAll('.mesh-action');
  if (links.length !== 1 || links[0].getAttribute('href') !== '/config/integrations/integration/otbr' ||
      links[0].offsetHeight < 44) return next('Missing Thread settings link');
  const action = root.querySelector('#go-sources');
  action.focus();
  preview.closest('section').scrollIntoView({block:'center',behavior:'instant'});
  const box = preview.getBoundingClientRect();
  if (innerWidth !== 320 || box.top < 40 || box.bottom > innerHeight ||
      preview.scrollWidth > preview.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth + 1 ||
      action.scrollWidth > action.clientWidth + 1 || action.textContent !== 'Check setup' ||
      !root.querySelector('#mesh-preview').hidden || !root.querySelector('#trend-empty').hidden ||
      !preview.textContent.includes('1 of 3 entries loaded') || !preview.textContent.includes('Setup failed for 1 entry.') ||
      !preview.textContent.includes('Home Assistant will retry setup for another entry.') ||
      !preview.textContent.includes('1 entry is starting.') || preview.textContent.includes('Integration not loaded') ||
      root.querySelector('#measure-power').textContent !== 'No report') return next('Ambiguous or clipped setup status');
  next('ok');
}));
"""

SETUP_TARGET = """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.querySelector('#go-sources').click();
const target = root.querySelector('[data-mesh-setup]');
const box = target.getBoundingClientRect();
return root.activeElement.id === 'paths-table' && target.textContent.includes('Thread border router') &&
  target.textContent.includes('Setup failed (1)') && box.bottom > 0 && box.top < innerHeight &&
  document.documentElement.scrollWidth <= innerWidth + 1;
"""

ZIGBEE = """
const next = arguments[arguments.length - 1];
const panel = loadFixture('zigbee', true);
const root = panel.shadowRoot;
requestAnimationFrame(() => requestAnimationFrame(() => {
  const preview = root.querySelector('#mesh-preview');
  preview.closest('section').scrollIntoView({block:'center',behavior:'instant'});
  const box = preview.getBoundingClientRect();
  if (innerWidth !== 320 || box.top < 40 || box.bottom > innerHeight ||
      preview.scrollWidth > preview.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth + 1 ||
      !preview.textContent.includes('Signal -86 to -62 dBm 3 devices') ||
      !preview.textContent.includes('Link quality 0 to 157 7 devices') ||
      !preview.textContent.includes('Devices with readings · 8') ||
      [...preview.querySelectorAll('meter')].map(m => m.value + '/' + m.max).join('|') !== '2/8|5/8|1/8' ||
      [...preview.querySelectorAll('.bar-list li')].some(item => {
        const [label, meter, count] = [...item.children].map(el => el.getBoundingClientRect());
        return label.right > meter.left || meter.right > count.left || count.right > box.right;
      }) ||
      !root.querySelector('#coverage-rows').textContent.includes('Devices with readings · 8') ||
      !preview.textContent.includes('Coordinator settings') ||
      !preview.textContent.includes('Network channel 15') || !preview.textContent.includes('Transmit setting 0 dBm') ||
      root.querySelector('#measure-power').textContent !== 'No report') return next('Ambiguous or clipped Zigbee evidence');
  next('ok');
}));
"""

CONTROLLER_SETTINGS = """
const next = arguments[arguments.length - 1];
const root = loadFixture('controller-settings', true).shadowRoot;
requestAnimationFrame(() => requestAnimationFrame(() => {
  const preview = root.querySelector('#setup-preview');
  preview.closest('section').scrollIntoView({block:'center',behavior:'instant'});
  const box = preview.getBoundingClientRect();
  const values = [...preview.querySelectorAll('.controller-settings dd')];
  if (values.length !== 5 || values.some(el => {
    const range = document.createRange();
    range.selectNodeContents(el);
    return range.getClientRects().length !== 1 || el.scrollWidth > el.clientWidth + 1;
  })) return next('Split Z-Wave setting or unit');
  if (innerWidth !== 320 || box.top < 40 || box.bottom > innerHeight ||
      preview.scrollWidth > preview.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth + 1 ||
      !preview.textContent.includes('Long Range channel Auto') || !preview.textContent.includes('Long Range transmit limit 12.3 dBm') ||
      !preview.textContent.includes('150 bytes') || !preview.textContent.includes('46 bytes') ||
      root.querySelector('#measure-power').textContent !== 'No report' || !root.querySelector('#mesh-preview').hidden)
    return next('Missing, clipped or promoted controller settings');
  next('ok');
}));
"""

CONTROLLER = """
const next = arguments[arguments.length - 1];
const panel = loadFixture('controller', false);
const root = panel.shadowRoot;
requestAnimationFrame(() => requestAnimationFrame(() => {
  const preview = root.querySelector('#mesh-preview');
  const text = preview.textContent;
  const levels = [...preview.querySelectorAll('dd')].filter(el => el.textContent.includes('dBm'));
  if (levels.length !== 4 || levels.some(el => {
    const range = document.createRange();
    range.selectNodeContents(el);
    return range.getClientRects().length !== 1;
  })) return next('Split Z-Wave value and unit');
  preview.closest('section').scrollIntoView({block:'center',behavior:'instant'});
  const box = preview.getBoundingClientRect();
  if (innerWidth !== 320 || box.top < 40 || box.bottom > innerHeight ||
      preview.scrollWidth > preview.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth + 1 ||
      !text.includes('Channel 0 -89 dBm Estimated average -94 dBm') ||
      !text.includes('Channel 1 -92 dBm Estimated average -90 dBm') ||
      !text.includes('receiver saturated') || !text.includes('Driver update') ||
      !text.includes('No acknowledgement 3') || !root.querySelector('#rf-body').hidden) return next('Controller evidence missing or clipped');
  next('ok');
}));
"""

DIAGNOSTIC_TARGET = """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.querySelector('#go-sources').click();
const target = root.querySelector('[data-current-mesh]');
const box = target.getBoundingClientRect();
const lines = [...target.querySelectorAll('.mesh-readings .node-reading')];
const aligned = lines.every(line => {
  const reading = document.createRange();
  reading.selectNodeContents(line.firstChild);
  const count = line.querySelector('small').getBoundingClientRect();
  return reading.getClientRects().length === 1 && reading.getBoundingClientRect().right <= count.left &&
    Math.abs(count.right - line.getBoundingClientRect().right) < 1;
});
return aligned && root.activeElement.id === 'paths-table' && target.textContent.includes('Beacons received 47')
  && target.textContent.includes('Wi-Fi 802.11ax 1 node')
  && lines.length === 6
  && lines.every(el => el.scrollWidth <= el.clientWidth + 1)
  && box.bottom > 0 && box.top < innerHeight && document.documentElement.scrollWidth <= innerWidth + 1;
"""


MESH_HISTORY = """
const next = arguments[arguments.length - 1];
const panel = loadFixture('mesh', true);
const root = panel.shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await frame();
  const link = root.querySelector('#mesh-history-link');
  if (link.hidden || !link.clientWidth || link.scrollWidth > link.clientWidth + 1)
    return next('Missing mesh history shortcut');
  link.click();
  const section = root.querySelector('#mesh-history');
  const cursor = root.querySelector('#mesh-cursor');
  await frame();
  const box = section.getBoundingClientRect();
  const marks = [...section.querySelectorAll('.mesh-band i')];
  const legend = [...section.querySelectorAll('.mesh-legend i')];
  const loaded = section.querySelector('.mesh-legend [data-state="loaded"]');
  if (section.querySelector('#mesh-history-summary').textContent !== '4 changes in 40 checks.' ||
      loaded.parentElement.textContent !== 'Loaded only' || getComputedStyle(loaded).borderStyle !== 'solid' ||
      loaded.offsetHeight === section.querySelector('.mesh-legend [data-state="reported"]').offsetHeight ||
      legend.length !== 4 || !legend.every(key => {
    const sample = marks.find(mark => mark.dataset.state === (key.dataset.state || 'not_loaded'));
    return sample && key.offsetHeight > 0 && key.offsetHeight === sample.offsetHeight &&
      getComputedStyle(key).borderStyle === getComputedStyle(sample).borderStyle &&
      getComputedStyle(key).backgroundColor === getComputedStyle(sample).backgroundColor;
  })) return next('Mesh legend does not match the chart');
  if ([...section.querySelectorAll('.history-time button')].some(button =>
      button.getBoundingClientRect().height < 44 || button.scrollWidth > button.clientWidth + 1))
    return next('Mesh change controls unavailable or clipped');
  if (root.activeElement !== cursor || !cursor.getAttribute('aria-valuetext')?.includes('Partial check') ||
      marks.length !== 160 || marks.some(mark => mark.getBoundingClientRect().width < 2) ||
      box.left < 0 || box.right > innerWidth || box.top < 0 || box.bottom > innerHeight ||
      section.scrollWidth > section.clientWidth + 1) return next('Invalid availability layout');
  next('ok');
})().catch(err => next(String(err)));
"""


SURVEY = """
const next = arguments[arguments.length - 1];
const desktop = arguments[0] === 1360;
const panel = loadFixture('survey', true);
const root = panel.shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await frame();
  root.querySelector('#tab-surveys').click();
  await frame();
  await frame();
  const get = id => root.querySelector('#sweep-' + id);
  const slider = get('bin');
  slider.focus({preventScroll:true});
  get('body').scrollIntoView({block:'center',behavior:'instant'});
  window.scrollBy({top:-20,behavior:'instant'});
  await frame();
  const body = get('body').getBoundingClientRect();
  const source = get('source');
  const label = document.createElement('span');
  label.style.cssText = 'position:fixed;visibility:hidden;white-space:nowrap';
  label.style.font = getComputedStyle(source).font;
  label.textContent = source.selectedOptions[0].textContent;
  document.body.append(label);
  const labelWidth = label.getBoundingClientRect().width;
  label.remove();
  if (label.textContent !== 'Newest survey' || labelWidth + 40 > source.clientWidth)
    throw Error('Survey receiver label clipped');
  for (const select of [source, get('band')]) {
    const value = select.nextElementSibling;
    if (value.textContent !== select.selectedOptions[0].text || value.getAttribute('aria-hidden') !== 'true' ||
        value.scrollWidth > value.clientWidth + 1 || value.clientHeight < 42 ||
        select.offsetWidth !== value.offsetWidth || select.offsetHeight !== value.offsetHeight)
      throw Error('Survey label and native control do not overlap');
  }
  const gap = get('chart').querySelector('.sweep-gap');
  const newest = get('time').lastElementChild;
  const ageRange = document.createRange();
  if (newest?.textContent !== 'Newest sample 4 s ago') throw Error('Survey age missing');
  ageRange.selectNodeContents(newest);
  if (ageRange.getClientRects().length !== 1) throw Error('Survey sample age split across lines');
  if (!desktop) {
    const lines = [...get('time').children];
    if (lines.length !== 3 || lines.some((line, i) => i &&
        line.getBoundingClientRect().top < lines[i - 1].getBoundingClientRect().bottom - 1))
      throw Error('Survey source, time and age need separate lines');
    const power = get('peak').firstElementChild.getBoundingClientRect();
    const frequency = get('peak').lastElementChild.getBoundingClientRect();
    const count = document.createRange();
    count.selectNodeContents(get('bins'));
    if (get('peak').offsetTop !== get('bins').offsetTop ||
        count.getBoundingClientRect().left - power.right < 24 || frequency.top < power.bottom - 1)
      throw Error('Survey peak, frequency and bin count need distinct positions');
  }
  for (const id of ['peak', 'reading', 'range']) {
    const units = get(id).querySelectorAll('span');
    if (units.length < 2 || [...units].some(unit => {
      const range = document.createRange();
      range.selectNodeContents(unit);
      return range.getClientRects().length !== 1;
    })) throw Error('Survey unit split in ' + id);
  }
  if (root.activeElement !== slider || !gap || gap.getBBox().width < 10 ||
      !getComputedStyle(gap).fill.includes('survey-hatch') ||
      !get('coverage').textContent.includes('8 MHz unmeasured') ||
      !slider.getAttribute('aria-valuetext')?.includes('111.5 MHz') ||
      !slider.getAttribute('aria-valuetext')?.includes('1 MHz wide') ||
      !get('resolution').textContent.includes('500 kHz to 2 MHz') ||
      !get('unit').textContent.includes('source-specific scale') ||
      body.left < 0 || body.right > innerWidth || body.top < 40 || body.bottom > innerHeight ||
      document.documentElement.scrollWidth > innerWidth + 1 ||
      (!desktop && parseFloat(getComputedStyle(document.documentElement).fontSize) < 20))
    throw Error('Survey coverage, selection or layout: ' + JSON.stringify(body));
  next('ok');
})().catch(err => next(String(err)));
"""


REVIEW = """
const next = arguments[arguments.length - 1];
document.documentElement.style.fontSize = '100%';
const panel = loadFixture('review', false);
const root = panel.shadowRoot;
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await frame();
  root.querySelector('#tab-events').click();
  await frame();
  const prepare = root.querySelector('.prepare-evidence');
  prepare.focus();
  prepare.click();
  await frame();
  const section = root.querySelector('#context-review');
  section.querySelector('#event-trace').scrollIntoView({block:'center',behavior:'instant'});
  await frame();
  const box = section.getBoundingClientRect();
  const [later, earlier] = section.querySelectorAll('.review-reports li');
  if (section.querySelector('.review-reports h4 + p')?.textContent !== 'Reported end time was after detection' ||
      !section.textContent.includes('Home Assistant records when reports arrive.') ||
      !later?.textContent.includes('Received after detection') ||
      !earlier?.textContent.includes('Incomplete frequency range') ||
      !earlier.textContent.includes('Received before detection') ||
      !earlier.querySelector('time')?.textContent.includes('13:44:49.000 GMT+5:45'))
    return next('Incorrect arrival order or report end time');
  if (root.activeElement !== root.querySelector('#evidence-save') ||
      !section.querySelector('time').textContent.includes('2027-01-15, 13:44:48.000 GMT+5:45') ||
      !root.querySelector('#evidence-status').textContent.includes('2027-01-15, 13:44:48 GMT+5:45') ||
      !section.textContent.includes('shortest matching window') ||
      !section.textContent.includes('2.436 – 2.438 MHz') ||
      section.querySelectorAll('li').length !== 2 ||
      box.left < 0 || box.right > innerWidth || section.scrollWidth > section.clientWidth + 1 ||
      document.documentElement.scrollWidth > innerWidth + 1) return next('Invalid review layout');
  next('ok');
})().catch(err => next(String(err)));
"""


SCENARIOS = {
    "A": "diagnostics",
    "B": "sensors",
    "C": "coverage",
    "D": "empty",
    "E": "live",
    "F": "many-sensors",
}


def frame_phone_header(post, selector):
    """Keep the test banner clear of the header in top-of-page captures."""
    visible = post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      window.scrollTo({top: 0, behavior: 'instant'});
      const header = root.querySelector('.app-bar').getBoundingClientRect();
      const banner = document.querySelector('.fixture').getBoundingClientRect();
      const target = root.querySelector(arguments[0]).getBoundingClientRect();
      return header.height > 0 && header.top >= banner.bottom - 1 &&
        target.height > 0 && target.top >= header.bottom && target.bottom <= innerHeight;
    """,
            "args": [selector],
        },
    )
    if not visible:
        raise AssertionError(f"Clipped header or {selector} in phone capture")


def check_setup_pages(root, session, post, output):
    """Reach a skipped cache and a failed integration after four controllers."""
    ready = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[0];
      const root = loadFixture('setup-pages', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => requestAnimationFrame(() => {
        window.scrollTo({top:0, behavior:'instant'});
        get('overview-setup-next').focus({preventScroll:true});
        done(get('overview-setup-range').textContent === 'Reports 1–4 of 6' &&
          get('setup-preview').textContent.includes('Controller 4') &&
          get('setup-preview').querySelectorAll('a:not([hidden])').length === 1 &&
          get('signal-status').textContent === 'Check OpenThread Border Router');
      }));
    """,
            "args": [],
        },
    )
    if not ready:
        raise AssertionError("Missing controller page or Thread failure")
    press_key(post, "\ue007")
    fits = post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const pages = get('overview-setup-pages'), list = get('setup-preview');
      const button = get('overview-setup-next');
      const links = [...list.querySelectorAll('.mesh-action:not([hidden])')];
      return innerWidth === 320 && parseFloat(getComputedStyle(document.documentElement).fontSize) >= 20 &&
        root.activeElement === button && button.getAttribute('aria-disabled') === 'true' &&
        get('overview-setup-range').textContent === 'Reports 5–6 of 6' &&
        [...pages.querySelectorAll('button')].every(b => b.offsetHeight >= 44 && b.offsetWidth >= 44) &&
        [pages, list, document.documentElement].every(el => el.scrollWidth <= el.clientWidth + 1) &&
        list.childElementCount === 2 && list.textContent.includes('Matter server 1') &&
        list.textContent.includes('4,096 endpoints') && list.textContent.includes('Setup failed for 1 entry') &&
        links.length === 2 && links[0].getAttribute('href') === '/config/integrations/integration/matter' &&
        links[1].getAttribute('href') === '/config/integrations/integration/otbr' &&
        links.every(link => link.offsetHeight >= 44 && link.getBoundingClientRect().bottom <= innerHeight) &&
        pages.getBoundingClientRect().top >= 25;
    """,
            "args": [],
        },
    )
    if not fits:
        raise AssertionError("Missing or clipped second setup page")
    save_capture(output / "setup-pages-phone.png", screenshot(root, session, 320, 1080))
    for domain in ("matter", "otbr"):
        press_key(post, "\ue004")
        if not post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const link = root.activeElement;
          return !!link?.closest('#setup-preview') &&
            link.getAttribute('href') === '/config/integrations/integration/' + arguments[0];
        """,
                "args": [domain],
            },
        ):
            raise AssertionError(f"Tab missed {domain} on the second setup page")
    print("PASS: setup pages and keyboard focus at 320 CSS pixels and 125% text")


def check_event_list(post, width, font):
    result = post(
        "/execute/async",
        {
            "script": """
      const [width, font, next] = arguments;
      document.documentElement.style.fontSize = font;
      const root = loadFixture('review', true).shadowRoot;
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      (async () => {
        await frame();
        root.querySelector('#tab-events').click();
        await frame();
        const table = root.querySelector('#rises-table');
        const row = table.querySelector('tbody tr');
        row.querySelector('summary').click();
        row.scrollIntoView({block:'center', behavior:'instant'});
        await frame();
        const cells = [...row.cells];
        const action = row.querySelector('button').getBoundingClientRect();
        next(innerWidth === width && cells.length === 7 &&
          row.querySelector('details').open && row.textContent.includes('Bridge-1') &&
          row.textContent.includes('2.436 – 2.438 MHz') &&
          action.height >= 44 && action.left >= 0 && action.right <= width &&
          cells.every(cell => {
            const rect = cell.getBoundingClientRect();
            const label = getComputedStyle(cell, '::before').content;
            return rect.width > 0 && rect.left >= 0 && rect.right <= width &&
              cell.scrollWidth <= cell.clientWidth + 1 &&
              (cell === cells[6] || label.includes(cell.dataset.label));
          }) && table.scrollWidth <= table.clientWidth + 1 &&
          document.documentElement.scrollWidth <= width + 1);
      })().catch(err => next(String(err)));
    """,
            "args": [width, font],
        },
    )
    if result is not True:
        raise AssertionError(f"Clipped event or missing label at {width}px: {result}")


def check_event_shortcuts(post, width):
    """Keep a real Space press across an update, then choose the new action."""
    for action in ("sources", "spectrum", "settings"):
        if not post(
            "/execute/async",
            {
                "script": """
const [action, done] = arguments;
const scenario = {enabled:action === 'spectrum', views:[]};
const root = loadFixture('event-setup', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
const target = get('events-' + action);
const keys = [];
for (const type of ['keydown', 'keyup']) {
  root.addEventListener(type, event => {
    if (event.isTrusted && event.key === ' ') keys.push([type, event.target.id]);
  });
}
window.eventSetup = {scenario, root, keys};
requestAnimationFrame(() => {
  get('tab-events').click();
  requestAnimationFrame(() => {
    target.focus();
    target.scrollIntoView({block:'center', behavior:'instant'});
    done(root.activeElement === target && target.offsetHeight >= 44);
  });
});
""",
                "args": [action],
            },
        ):
            raise AssertionError(f"Cannot focus Events {action} at {width}px")
        # Receiver settings is a link. Space scrolls the page there.
        hold = action != "settings"
        if hold:
            send_keys(post, [("keyDown", "\ue00d")])
        try:
            post(
                "/execute/async",
                {
                    "script": """
const {scenario, root} = window.eventSetup, done = arguments[0];
scenario.enabled = !scenario.enabled;
root.getElementById('refresh').click();
requestAnimationFrame(() => requestAnimationFrame(() => done(true)));
""",
                    "args": [],
                },
            )
        finally:
            if hold:
                send_keys(post, [("keyUp", "\ue00d")])
        result = post(
            "/execute/sync",
            {
                "script": """
const {scenario, root, keys} = window.eventSetup, notice = root.getElementById('rises-empty');
const box = notice.getBoundingClientRect();
return {keys, stayed:root.activeElement === notice && !root.getElementById('page-events').hidden &&
  box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom && box.bottom <= innerHeight &&
  scenario.views.length >= 2 && scenario.views.every(view => view === 'summary')};
""",
                "args": [],
            },
        )
        expected = [["keydown", "events-" + action], ["keyup", "rises-empty"]]
        if not result["stayed"] or result["keys"] != (expected if hold else []):
            raise AssertionError(
                f"Events {action} changed during input at {width}px. {result}"
            )
        press_key(post, "\ue004")
        press_key(post, "\ue00d")
        if not post(
            "/execute/sync",
            {
                "script": """
const {scenario, root} = window.eventSetup;
delete window.eventSetup;
const page = scenario.enabled ? 'spectrum' : 'sources';
return root.activeElement === root.getElementById('tab-' + page) &&
  !root.getElementById('page-' + page).hidden &&
  scenario.views.at(-1) === (scenario.enabled ? 'power' : 'summary');
""",
                "args": [],
            },
        ):
            raise AssertionError(
                f"Tab and Space failed after Events {action} at {width}px"
            )
    print(f"PASS: Events changed shortcuts without redirecting a held key at {width}px")


def check_latest_event(post):
    """Release Space after a new event arrives, then open it deliberately."""

    def frame(script):
        return post(
            "/execute/async",
            {
                "script": """
const done = arguments[0];
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
"""
                + script
                + "})();",
                "args": [],
            },
        )

    if not frame("""
const scenario = {fullHistory:true};
const root = loadFixture('review', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
window.eventPreview = {scenario, get, root};
await document.fonts.ready;
await frame();
const card = get('latest-event'), button = card.querySelector('button');
button?.focus();
const bounds = card.getBoundingClientRect();
done(root.activeElement === button && button.value === 'a'.repeat(32) && button.offsetHeight >= 44 &&
  card.scrollWidth <= card.clientWidth + 1 && bounds.left >= 0 && bounds.right <= innerWidth);
"""):
        raise AssertionError("Latest event does not fit at 320px with large text")
    send_keys(post, [("keyDown", "\ue00d")])
    try:
        stayed = frame("""
const {scenario, get, root} = window.eventPreview;
scenario.arrival = true;
get('refresh').click();
await frame();
await frame();
done(root.activeElement === get('overview-title') && get('page-events').hidden);
""")
    finally:
        send_keys(post, [("keyUp", "\ue00d")])
    if not stayed or not frame("""
const {get, root} = window.eventPreview;
await frame();
const next = get('latest-event').querySelector('button');
next?.focus();
done(get('page-events').hidden && root.activeElement === next && next.value === 'b'.repeat(32));
"""):
        raise AssertionError("A held key followed the incoming event")
    press_key(post, "\ue007")
    if not frame("""
const {get, root} = window.eventPreview;
delete window.eventPreview;
await frame();
const button = get('rises-rows').querySelector('.prepare-evidence');
const box = button.getBoundingClientRect();
done(root.activeElement === button && !get('page-events').hidden &&
  button.dataset.evidenceId === 'b'.repeat(32) && !button.closest('[hidden]') &&
  box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom &&
  box.bottom <= innerHeight && box.left >= 0 && box.right <= innerWidth);
"""):
        raise AssertionError("Enter did not reveal the new event")


def check_event_pages(root, session, post, output, width, height):
    """Page by keyboard at both ends, including the final event in a full history."""
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = loadFixture('review', true, {fullHistory:true}).shadowRoot;
const get = id => root.getElementById(id);
requestAnimationFrame(() => {
  get('tab-events').click();
  requestAnimationFrame(() => {
    const bar = get('event-pages-end');
    window.scrollTo({top:0, behavior:'instant'});
    bar.lastElementChild.focus({preventScroll:true});
    bar.scrollIntoView({block:'nearest', behavior:'instant'});
    done(root.activeElement === bar.lastElementChild && get('event-filter').hidden &&
      bar.querySelector('output').textContent === 'Events 1–4 of 24' &&
      bar.firstElementChild.getAttribute('aria-disabled') === 'true');
  });
});
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Missing event history controls at {width}px")
    for start in range(5, 22, 4):
        press_key(post, "\ue007")
        if not post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const top = get('event-pages'), bottom = get('event-pages-end'), start = arguments[0];
const buttons = [...root.querySelectorAll('.event-pages button')];
const rows = [...get('rises-rows').children].filter(row => row.getClientRects().length);
const range = 'Events ' + start + '–' + (start + 3) + ' of 24';
return root.activeElement === top.lastElementChild && rows.length === 4 &&
  (innerWidth !== 1360 || window.scrollY === 0) &&
  top.getBoundingClientRect().top >= document.querySelector('.fixture').getBoundingClientRect().bottom &&
  rows[0].getBoundingClientRect().top < innerHeight && get('rises-table').scrollTop === 0 &&
  rows.every((row, i) => parseInt(row.querySelector('button').dataset.evidenceId, 16) === start + i - 1) &&
  [top, bottom].every(bar => bar.querySelector('output').textContent === range &&
    bar.lastElementChild.getAttribute('aria-disabled') === String(start === 21) &&
    bar.scrollWidth <= bar.clientWidth + 1) &&
  buttons.every(button => button.offsetHeight >= 44 && button.offsetWidth >= 44) &&
  document.documentElement.scrollWidth <= innerWidth + 1;
""",
                "args": [start],
            },
        ):
            raise AssertionError(
                f"Event page starting at {start} lost focus or order at {width}px"
            )
    name = "phone" if width == 320 else "desktop"
    save_capture(
        output / f"event-pages-{name}.png", screenshot(root, session, width, height)
    )
    press_key(post, "\ue007")  # Stay on the last page.
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const bar = root.getElementById('event-pages');
if (bar.querySelector('output').textContent !== 'Events 21–24 of 24') return false;
bar.firstElementChild.focus();
return root.activeElement === bar.firstElementChild;
""",
            "args": [],
        },
    ):
        raise AssertionError("Event pages wrapped past the oldest event")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.querySelector('#event-pages output').textContent === 'Events 17–20 of 24' &&
  root.activeElement.getAttribute('aria-label') === 'Newer events';
""",
            "args": [],
        },
    ):
        raise AssertionError("Could not return to newer events")
    print(f"PASS: keyboard access to all 24 events at {width}px")
    result = post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0], scenario = {fullHistory:true};
              const root = loadFixture('review', true, scenario).shadowRoot;
              const get = id => root.getElementById(id);
              const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
              (async () => {
                await document.fonts.ready;
                await frame();
                get('tab-events').click();
                await frame();
                const rows = [...get('rises-rows').children], button = rows[3].querySelector('button');
                button.focus();
                button.scrollIntoView({block:'center', behavior:'instant'});
                await frame();
                let blurred = false;
                button.addEventListener('blur', () => { blurred = true; }, {once:true});
                scenario.arrival = true;
                get('refresh').click();
                await frame();
                await frame();
                const box = button.getBoundingClientRect();
                const table = get('rises-table'), bounds = table.getBoundingClientRect();
                const top = Math.max(document.querySelector('.fixture').getBoundingClientRect().bottom,
                  bounds.top + table.querySelector('thead').offsetHeight);
                if (blurred || root.activeElement !== button || button.closest('[hidden]') ||
                    rows.filter(row => row.isConnected).length !== 23 ||
                    get('event-pages').querySelector('output').innerText !== 'Events 5–8 of 24' ||
                    box.top < top || box.bottom > Math.min(innerHeight, bounds.bottom))
                  return {blurred, active:root.activeElement?.outerHTML.slice(0,160), box, top, bounds};
                return 'ok';
              })().then(done).catch(error => done(String(error)));
            """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Focused event moved out of view at {width}px. {result}")
    print(f"PASS: a new event kept the focused review button on page two at {width}px")
    check_event_shortcuts(post, width)


def check_event_filter(root, session, post, output):
    """Choose one of two long receiver IDs and return to the whole list."""
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = loadFixture('review', true, {multiple:true}).shadowRoot;
const get = id => root.getElementById(id);
requestAnimationFrame(() => {
  get('tab-events').click();
  requestAnimationFrame(() => {
    const picker = get('event-receiver');
    picker.focus();
    get('rises-title').scrollIntoView({block:'start',behavior:'instant'});
    window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
    done(root.activeElement === picker && picker.options.length === 4 &&
      get('event-count').textContent === '3 events' && get('evidence-privacy').hidden);
  });
});
""",
            "args": [],
        },
    ):
        raise AssertionError("Missing receiver picker for three event sources")
    press_key(post, "\ue010")  # End selects the lowercase receiver.
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const picker = get('event-receiver'), label = picker.nextElementSibling;
const rows = get('rises-rows').children, reset = get('events-all');
const count = get('event-count').getBoundingClientRect(), action = reset.getBoundingClientRect();
return root.activeElement === picker && picker.value === 'upstairs-' + 'x'.repeat(22) + 'b' &&
  label.textContent === picker.value && label.scrollWidth <= label.clientWidth + 1 &&
  label.getBoundingClientRect().height >= 44 && reset.getBoundingClientRect().height >= 44 &&
  count.right < action.left && count.top >= action.top && count.bottom <= action.bottom &&
  Math.abs(action.right - label.getBoundingClientRect().right) <= 1 &&
  get('event-count').textContent === '1 of 3 events' &&
  rows.length === 1 && rows[0].cells[1].textContent === picker.value &&
  !get('rises-rows').querySelector('details') &&
  document.documentElement.scrollWidth <= innerWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError("Event filter clipped or mixed long receiver IDs")
    save_capture(
        output / "event-filter-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue004")  # Tab to Show all.
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
return root.activeElement === get('event-receiver') && !get('event-receiver').value &&
  get('events-all').hidden && get('rises-rows').childElementCount === 3 &&
  get('rises-rows').querySelector('details').textContent.includes('Related reports');
""",
            "args": [],
        },
    ):
        raise AssertionError("Show all lost focus or left events out")
    print(
        "PASS: keyboard event filtering by exact receiver at 320px with enlarged text"
    )
    press_key(post, "\ue015")  # Receiver-1 has a saved file in this fixture.
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[0];
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const picker = get('event-receiver');
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  if (picker.value !== 'Receiver-1') return 'wrong initial receiver';
  get('rises-rows').querySelector('.prepare-evidence').click();
  await frame();
  const file = get('evidence-save').href;
  if (!file.startsWith('blob:')) return 'review did not open';
  const intact = () => get('evidence-save').href === file && !get('context-review').hidden &&
    picker.value === 'Receiver-1' && picker.nextElementSibling.textContent === 'Receiver-1' &&
    get('rises-rows').children.length === 1 && get('event-count').textContent === '1 of 3 events';
  picker.selectedIndex = 2;
  get('refresh').click();
  await frame();
  if (!intact()) return 'unconfirmed choice replaced the review';
  get('tab-overview').click();
  picker.selectedIndex = 3;
  picker.dispatchEvent(new Event('change', {bubbles:true}));
  get('tab-events').click();
  if (!intact()) return 'hidden choice replaced the review';
  picker.focus();
  const now = Date.now;
  try {
    Date.now = () => now() + 8001;
    get('events-all').click();
  } finally {
    Date.now = now;
  }
  const notice = get('events-wait');
  if (notice.hidden || !intact()) return 'late reset changed the review';
  get('refresh').click();
  await frame();
  if (!notice.hidden || !intact() || root.activeElement !== picker) return 'refresh lost the review or focus';
  // Keep the next automatic update from racing the screenshot.
  document.dispatchEvent(new Event('freeze'));
  if (root.activeElement !== notice || !picker.disabled ||
      get('events-all').getAttribute('aria-disabled') !== 'true' ||
      get('review-refresh').getAttribute('aria-disabled') !== 'true' ||
      get('evidence-save').closest('[hidden]')) return 'wrong actions while waiting';
  const bounds = notice.getBoundingClientRect();
  const gap = bounds.top - get('rises-title').getBoundingClientRect().bottom;
  if (gap < 8 || bounds.bottom + 8 > get('event-filter').getBoundingClientRect().top ||
      bounds.left < 0 || bounds.right > innerWidth || notice.scrollWidth > notice.clientWidth + 1 ||
      !notice.textContent.includes('still save')) return 'crowded or incomplete waiting message';
  get('rises-title').scrollIntoView({block:'start',behavior:'instant'});
  window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
  window.resumeEventFilter = async () => {
    document.dispatchEvent(new Event('resume'));
    await frame();
    return notice.hidden && intact() && root.activeElement === picker && !picker.disabled &&
      !get('events-all').hasAttribute('aria-disabled') && !get('review-refresh').hasAttribute('aria-disabled');
  };
  return 'ok';
})().then(done).catch(error => done(String(error)));
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Event receiver selection during review. {result}")
    save_capture(output / "events-wait-phone.png", screenshot(root, session, 320, 1080))
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0];
window.resumeEventFilter().then(done).catch(() => done(false));
delete window.resumeEventFilter;
""",
            "args": [],
        },
    ):
        raise AssertionError("A resumed event review lost focus, controls or the file")
    print("PASS: Event filter paused and resumed with keyboard focus and the same file")
    press_key(post, "\ue010")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
return root.activeElement === get('event-receiver') &&
  get('event-receiver').value === 'upstairs-' + 'x'.repeat(22) + 'b' &&
  !get('evidence-save').hasAttribute('href') && get('context-review').hidden &&
  get('evidence-privacy').hidden;
""",
            "args": [],
        },
    ):
        raise AssertionError("A confirmed receiver change kept an excluded event file")
    print(
        "PASS: Event file survived late choices and closed on a confirmed receiver change"
    )


def check_review_actions(root, session, post, output):
    """Follow a failed review through retry, then close from beside the download."""
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const scenario = {failReview:true};
      const root = loadFixture('review', true, scenario).shadowRoot;
      const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const get = id => root.getElementById(id);
      const bounds = node => node.getBoundingClientRect();
      (async () => {
        await frame();
        get('tab-events').click();
        await frame();
        const open = root.querySelector('.prepare-evidence');
        open.scrollIntoView({block:'center', behavior:'instant'});
        open.click();
        if (root.activeElement !== open || open.getAttribute('aria-disabled') !== 'true' ||
            open.textContent !== 'Opening review') return done('Missing pending state');
        await frame();
        scenario.failReview = false;
        // After the first successful open, fail one refresh, then allow a retry.
        get('review-refresh').addEventListener('click', () => {
          scenario.failReview = !scenario.failReview;
        }, {capture:true});
        const note = open.parentElement.querySelector('.review-issue');
        const box = bounds(note);
        if (innerWidth !== 320 || getComputedStyle(document.documentElement).fontSize !== '20px' ||
            !note.textContent.includes('try again') || note.textContent !== get('evidence-status').textContent ||
            root.activeElement !== open || open.hasAttribute('aria-disabled') ||
            box.top < bounds(open).bottom || box.bottom > innerHeight || box.height < 1 ||
            box.left < 0 || box.right > innerWidth || !get('evidence-save').hidden)
          return done('Error misplaced or missing');
        done('ok');
      })().catch(error => done(String(error)));
    """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Event review feedback: {result}")
    save_capture(
        output / "review-retry-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")  # Retry the selected event.
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        const save = get('evidence-save'), close = get('review-back'), refresh = get('review-refresh');
        const visible = node => {
          const box = node.getBoundingClientRect();
          return box.height >= 44 && box.top >= 0 && box.bottom <= innerHeight &&
            box.left >= 0 && box.right <= innerWidth && node.scrollWidth <= node.clientWidth + 1;
        };
        const a = close.getBoundingClientRect(), b = save.getBoundingClientRect();
        const r = refresh.getBoundingClientRect();
        done(root.activeElement === save && visible(save) && visible(close) && visible(refresh) &&
          (r.right + 6 <= a.left || r.bottom + 6 <= a.top) &&
          (a.right + 6 <= b.left || a.bottom + 6 <= b.top) &&
          !get('context-review').hidden && root.querySelector('.review-issue').hidden &&
          !get('evidence-privacy').hidden && root.querySelector('.prepare-evidence').textContent === 'Back to review' &&
          refresh.textContent === 'Refresh review' &&
          get('evidence-tools').scrollWidth <= get('evidence-tools').clientWidth + 1 &&
          document.documentElement.scrollWidth <= innerWidth + 1);
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Review actions clipped after retry")
    save_capture(
        output / "review-actions-phone.png", screenshot(root, session, 320, 1080)
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const refresh = get('review-refresh'), save = get('evidence-save'), url = save.href;
      if (!url.startsWith('blob:')) return done(false);
      refresh.click();
      requestAnimationFrame(() => {
        const status = get('evidence-status'), box = status.getBoundingClientRect();
        const available = root.activeElement === refresh && !refresh.hasAttribute('aria-disabled') &&
          status.textContent.includes('earlier file') && box.top >= 0 && box.bottom <= innerHeight &&
          get('evidence-event').textContent === 'Receiver-1 · 2027-01-15, 13:44:48 GMT+5:45' &&
          get('evidence-prepared').textContent.includes('File prepared 2027-01-15, 13:45:00') &&
          box.left >= 0 && box.right <= innerWidth && save.isConnected && !save.hidden && save.href === url;
        if (!available) return done(false);
        // Read only the original local Blob. A link can retain its href after revocation.
        fetch(url).then(response => response.json()).then(file => {
          done(file.kind === 'rf_rise_evidence' && file.version === 1 &&
            file.evidence_id === root.querySelector('.prepare-evidence').dataset.evidenceId &&
            file.exported_at === 1800000000 && file.rise.frequency_hz === 2437000000);
        }).catch(() => done(false));
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "A failed refresh lost the earlier file, its contents or its status"
        )
    print(
        "PASS: the original event JSON remained readable after an interrupted refresh"
    )
    save_capture(
        output / "review-refresh-phone.png", screenshot(root, session, 320, 1080)
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const old = get('evidence-save'), url = old.href;
      get('review-refresh').click();
      old.focus();
      requestAnimationFrame(() => {
        const save = get('evidence-save');
        done(!old.isConnected && !old.hasAttribute('href') && !save.hidden && save.href.startsWith('blob:') &&
          save.href !== url && root.activeElement === save && !get('evidence-status').hasAttribute('data-issue'));
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Refresh failed to replace the file or preserve focus")
    press_key(post, "\ue004", shift=True)  # Shift+Tab from Save JSON.
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      return root.activeElement === root.getElementById('review-back');
    """,
            "args": [],
        },
    ):
        raise AssertionError("Shift+Tab from the download missed Close review")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      return root.activeElement === root.querySelector('.prepare-evidence') &&
        root.getElementById('review-back').hidden && root.getElementById('review-close').hidden &&
        root.getElementById('context-review').hidden && !root.getElementById('evidence-save').hasAttribute('href');
    """,
            "args": [],
        },
    ):
        raise AssertionError("Top close action lost the event or retained the download")
    print("PASS: review feedback, retry and close at 320px with enlarged text")


def check_review_conflict(root, session, post, output):
    """Keep the original event reachable after rejecting a mismatched radio report."""
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1], scenario = {};
const root = loadFixture('review', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
(async () => {
  await frame();
  get('tab-events').click();
  await frame();
  const open = root.querySelector('.prepare-evidence');
  open.click();
  await frame();
  const save = get('evidence-save');
  if (!save.href.startsWith('blob:') || root.activeElement !== save) return 'Missing original file';
  scenario.conflictingWindow = true;
  get('review-refresh').click();
  await frame();
  const note = open.parentElement.querySelector('.review-issue');
  const box = note.getBoundingClientRect();
  if (innerWidth !== 320 || getComputedStyle(document.documentElement).fontSize !== '20px' ||
      root.activeElement !== open || open.hasAttribute('aria-disabled') ||
      open.getAttribute('aria-describedby') !== 'evidence-status' ||
      !note.textContent.includes('radio reports') || note.textContent !== get('evidence-status').textContent ||
      box.top < open.getBoundingClientRect().bottom || box.bottom > innerHeight || !box.height ||
      box.left < 0 || box.right > innerWidth || note.scrollWidth > note.clientWidth + 1 ||
      !get('context-review').hidden || !get('evidence-save').hidden || save.isConnected || save.hasAttribute('href'))
    return {box, focus:root.activeElement?.textContent, message:note.textContent};
  scenario.conflictingWindow = false;
  return 'ok';
})().then(done).catch(error => done(String(error)));
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Conflicting radio report at 320px. {result}")
    save_capture(
        output / "review-conflict-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
requestAnimationFrame(() => {
  const save = root.getElementById('evidence-save');
  done(root.activeElement === save && save.href.startsWith('blob:') &&
    root.querySelector('.review-issue').hidden &&
    root.querySelector('.review-reports li')?.textContent.includes('10 s ending'));
});
""",
            "args": [],
        },
    ):
        raise AssertionError("Enter did not restore the validated radio report")
    print("PASS: conflicting radio window rejected and retried at 320px")


def check_review_status(root, session, post, output):
    """Keep unfamiliar radio checks distinct from an empty review."""
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const scenario = { additionalCheck: { reason:'private-label', received_later:true } };
const root = loadFixture('review', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
const reports = () => root.querySelector('.review-reports');
const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
(async () => {
  await frame();
  get('tab-events').click();
  await frame();
  root.querySelector('.prepare-evidence').click();
  await frame();
  const notice = [...reports().querySelectorAll('p')].find(p => p.textContent === 'Unknown status (1 report)');
  if (!notice || reports().textContent.includes('private-label') ||
      !reports().textContent.includes('Bridge-1') || reports().querySelectorAll('li').length !== 2 ||
      root.activeElement !== get('evidence-save')) return 'Incorrect review';
  scenario.additionalCheck = null;
  notice.scrollIntoView({block:'center', behavior:'instant'});
  await frame();
  const box = notice.getBoundingClientRect();
  if (innerWidth !== 320 || getComputedStyle(document.documentElement).fontSize !== '20px' ||
      box.top < 0 || box.bottom > innerHeight || !box.height || box.left < 0 ||
      box.right > innerWidth || notice.scrollWidth > notice.clientWidth + 1) return box;
  return 'ok';
})().then(done).catch(error => done(String(error)));
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Unknown radio status at 320px. {result}")
    save_capture(
        output / "review-status-phone.png", screenshot(root, session, 320, 1080)
    )
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const save = root.getElementById('evidence-save');
root.getElementById('review-refresh').click();
requestAnimationFrame(() => {
  const reports = root.querySelector('.review-reports');
  done(!save.isConnected && !save.hasAttribute('href') &&
    !reports.textContent.includes('Unknown status') && reports.textContent.includes('Bridge-1'));
});
""",
            "args": [],
        },
    ):
        raise AssertionError("Unknown radio status remained after refresh")
    print("PASS: unknown radio status counted and cleared at 320px")


def check_sample_spectrum(root, session, post, output, phone_height):
    """Use the sample from a small panel, then return to real radio sources."""
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('activity', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('tab-spectrum').click();
        requestAnimationFrame(() => {
          const toggle = get('example-toggle');
          toggle.focus();
          done(root.activeElement === toggle && get('example-spectrum').hidden &&
            !get('rf-setup').open && innerWidth === 320 &&
            getComputedStyle(document.documentElement).fontSize === '20px');
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Sample or setup already open, unavailable or wrong size")

    def check(expression):
        return post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.getElementById(id);
          const slider = get('example-bin');
          const value = slider.getAttribute('aria-valuetext');
        """
                + expression,
                "args": [],
            },
        )

    press_key(post, "\ue007")  # Enter opens the sample.
    press_key(post, "\ue004")  # Tab into the chart.
    for key, index, mhz in (("\ue011", 0, "400 MHz"), ("\ue010", 80, "424 MHz")):
        press_key(post, key)
        if not check(
            f"return root.activeElement === slider && slider.value === '{index}'"
            f" && value.startsWith('Simulated') && value.includes('{mhz}');"
        ):
            raise AssertionError(f"Sample frequency at {index} unavailable")
    press_key(post, "\ue004")  # Set marker.
    press_key(post, "\ue004")
    press_key(post, "\ue007")  # Back to peak.
    if not check("""
      const sample = get('example-spectrum');
      get('rf-empty-title').scrollIntoView({block:'start', behavior:'instant'});
      window.scrollBy({top:-document.querySelector('.fixture').offsetHeight - 10, behavior:'instant'});
      const box = sample.getBoundingClientRect();
      return root.activeElement === slider && value.includes('412.9 MHz') &&
        box.top >= document.querySelector('.fixture').offsetHeight && box.bottom <= innerHeight &&
        box.left >= 0 && box.right <= innerWidth && get('rf-body').hidden;
    """):
        raise AssertionError("Sample or its simulation label clipped at peak")
    save_capture(output / "sample-phone.png", screenshot(root, session, 320, 1080))
    press_key(post, "\ue004")
    press_key(post, "\ue007")  # Mark the simulated peak.
    press_key(post, "\ue011")  # Home compares the first bin.
    if not check("""
      const sample = get('example-spectrum');
      sample.scrollIntoView({block:'center', behavior:'instant'});
      const bounds = node => node.getBoundingClientRect();
      return root.activeElement === slider && slider.value === '0' && get('example-trace-marker') &&
        value.startsWith('Simulated') && value.includes('Cursor 12.9 MHz lower · 27.2 dB weaker') &&
        !get('trace-marker') && !get('marker-value').textContent &&
        bounds(get('example-note')).top >= document.querySelector('.fixture').offsetHeight &&
        bounds(get('example-marker-delta')).bottom < innerHeight && sample.scrollWidth <= sample.clientWidth + 1;
    """):
        raise AssertionError("Sample marker clipped or mixed with a live reading")
    save_capture(
        output / "sample-marker-phone.png", screenshot(root, session, 320, 1080)
    )
    if not check("""
      const event = new KeyboardEvent('keydown', {key:'Escape', shiftKey:true, bubbles:true, cancelable:true});
      return slider.dispatchEvent(event) && root.activeElement === slider &&
        get('example-trace-marker') && slider.getAttribute('aria-valuetext') === value &&
        get('example-toggle').getAttribute('aria-expanded') === 'true';
    """):
        raise AssertionError("Modified Escape changed the sample or its marker")
    press_key(post, "\ue004")
    press_key(post, "\ue004")
    press_key(post, "\ue00d")  # Return to the simulated peak.
    if not check(
        "return root.activeElement === slider && slider.value === '43' && value.includes('Move the cursor');"
    ):
        raise AssertionError("Sample marker return missed the peak")

    # Start with the cursor below the plot, then above the peak button.
    # Check the result of each action before touching the scroll position again.
    phone_height(320)
    if not check("""
      get('example-trace').scrollIntoView({block:'center', behavior:'instant'});
      return innerHeight === 320 && slider.getBoundingClientRect().top >= innerHeight;
    """):
        raise AssertionError("Short panel did not put the sample slider below the fold")
    pick_chart(post, 320, "example-trace", 0.25)
    visible = """
      const box = slider.getBoundingClientRect(), output = get('example-reading');
      const label = output.firstElementChild, frequency = output.querySelector('strong');
      const header = document.querySelector('.fixture').getBoundingClientRect().bottom;
      const tools = [slider.labels[0], get('example-marker-toggle')];
      return root.activeElement === slider && box.top >= header + 5 && box.bottom <= innerHeight - 5 &&
        tools.every(el => el.getBoundingClientRect().top >= header + 5 &&
          el.getBoundingClientRect().bottom <= box.top - 5) &&
        box.left >= 5 && box.right <= innerWidth - 5 && label.textContent === 'Simulated' &&
        frequency && output.getBoundingClientRect().top >= header &&
        output.getBoundingClientRect().bottom <= innerHeight &&
        value.startsWith(output.textContent) && get('example-note').getBoundingClientRect().bottom <= header;
    """
    if not check(visible) or not check(
        "return Math.abs(Number(slider.value) - 20) <= 1 && !!get('example-trace').dataset.hit;"
    ):
        raise AssertionError(
            "Sample tap left the slider or simulated reading out of view"
        )
    for _ in range(3):  # Clear marker, marker reading, Back to peak.
        press_key(post, "\ue004")
    if not check("""
      const peak = get('example-peak');
      peak.scrollIntoView({block:'center', behavior:'instant'});
      return root.activeElement === peak && slider.getBoundingClientRect().bottom <= 0;
    """):
        raise AssertionError("Short panel did not put the slider above Back to peak")
    press_key(post, "\ue007")
    if not check(visible) or not check(
        "return slider.value === '43' && slider.matches(':focus-visible');"
    ):
        raise AssertionError(
            "Back to peak left the slider or simulated reading out of view"
        )
    save_capture(output / "sample-short.png", screenshot(root, session, 320, 320))
    phone_height(1080)
    press_key(post, "\ue00c")  # Escape.
    if not check("""
      if (root.activeElement !== get('example-toggle') || !get('example-spectrum').hidden || value ||
          get('example-trace-marker') || get('example-marker-value').textContent) return false;
      get('rf-sources').click();
      return root.activeElement === get('source-nav-toggle') && !get('source-sections').hidden;
    """):
        raise AssertionError("Lost focus leaving the sample or opening radio sources")
    print(
        "PASS: sample spectrum keyboard controls and radio sources at 320px with enlarged text"
    )


def build_sessions(output, revision):
    """Make independent, self-contained files without participant answers."""
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Expected the tested Git SHA")
    panel = (
        FIXTURE.parent.parent / "custom_components/spectrum_observatory/panel.js"
    ).read_text(encoding="utf-8")
    template = FIXTURE.read_text(encoding="utf-8")
    before, marker, after = template.partition(
        '<script src="../custom_components/spectrum_observatory/panel.js"></script>'
    )
    if not marker or after.count("<script>") != 1 or "</script" in panel.lower():
        raise ValueError("Unexpected script layout")
    fixture = after.split("<script>")[1].split("</script>")[0]
    output.mkdir(exist_ok=False)
    for code, mode in SCENARIOS.items():
        startup = (
            fixture
            + f"""
  const sessionPanel = loadFixture('{mode}', false);
  for (const link of sessionPanel.shadowRoot.querySelectorAll('a[href^="/config/"]')) {{
    link.removeAttribute('href');
    link.tabIndex = -1;
    link.setAttribute('role', 'link');
    link.setAttribute('aria-disabled', 'true');
    link.title = 'Settings are unavailable in this exercise';
    link.style.opacity = '.55';
  }}
  const banner = document.querySelector('.fixture');
  new ResizeObserver(() => {{
    document.documentElement.style.scrollPaddingTop = (banner.offsetHeight + 8) + 'px';
  }}).observe(banner);
"""
        )
        scripts = (panel, startup)
        hashes = " ".join(
            "'sha256-"
            + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
            + "'"
            for script in scripts
        )
        policy = (
            "default-src 'none'; base-uri 'none'; form-action 'none'; "
            "connect-src 'none'; style-src 'unsafe-inline'; script-src " + hashes
        )
        head = before.replace(
            "<title>",
            f'<meta http-equiv="Content-Security-Policy" content="{policy}">\n<title>',
        )
        head = head.replace(
            "Spectrum Observatory visual test", f"Exercise {code} · {revision[:12]}"
        )
        head = head.replace(
            "Synthetic fixture · no live radio data",
            f"Exercise {code} · Synthetic data · Frozen in time",
        )
        html = (
            head
            + "".join(f"<script>{script}</script>\n" for script in scripts)
            + "</html>\n"
        )
        (output / f"{code}.html").write_text(html, encoding="utf-8", newline="\n")


SESSION_CHECK = """
const [code] = arguments;
const done = arguments[arguments.length - 1];
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  const panel = document.querySelector('spectrum-observatory-panel');
  const root = panel.shadowRoot;
  const get = selector => root.querySelector(selector);
  await frame();
  const settings = get('#settings-link');
  if (settings.hasAttribute('href') || settings.getAttribute('aria-disabled') !== 'true' ||
      root.querySelector('a[href]') || [...root.querySelectorAll('.ble-setup a, .wifi-settings, #rf-setup a, #watch-settings, .mesh-action')].some(link =>
        link.getAttribute('aria-disabled') !== 'true' || link.tabIndex >= 0) ||
      document.querySelector('script[src]') || !document.querySelector('.fixture').textContent.includes('Synthetic data'))
    throw Error('Exercise isolation failed');
  const [target, evidence, text] = {
    A: ['#go-sources', '#paths-table', 'Matter server 1'],
    B: ['#go-sources', '#paths-table', 'HA signal 1'],
    C: ['#tab-sources', '#coverage-rows', '1 of 2 entries loaded'],
    D: ['#tab-sources', '#wifi-band-viz meter', ''],
    E: ['#tab-spectrum', '#trace path.current', ''],
    F: ['#sensor-toggle', '#coverage-rows [aria-current][data-current-signal="HA signal 6"]', '-55 dBm'],
  }[code];
  if (code === 'F' && root.querySelectorAll('#sensor-readings li:not([hidden])').length !== 3)
    throw Error('Expected three initial signal readings');
  get(target).click();
  if (code === 'F') {
    const third = get('[data-sensor="HA signal 3"]').closest('li');
    const sixth = get('[data-sensor="HA signal 6"]');
    if (root.querySelectorAll('#sensor-readings li:not([hidden])').length !== 8 ||
        !third.querySelector('.sensor-prior') || third.querySelector('.sensor-difference')?.innerText !== 'No change' ||
        sixth.closest('li').querySelector('.sensor-prior') ||
        sixth.closest('li').querySelector('.sensor-difference')?.innerText !== 'No comparison')
      throw Error('Missing distinction between repeated and unpaired reports');
    sixth.click();
  }
  await frame();
  await frame();
  if (root.querySelector('a[href]') || (code === 'C' &&
      !get('#coverage-rows .mesh-action[aria-disabled="true"][tabindex="-1"]')))
    throw Error('Exercise settings isolation after navigation');
  const result = get(evidence);
  const banner = document.querySelector('.fixture');
  if (!result?.getClientRects().length || !result.textContent.includes(text))
    throw Error('Missing scenario evidence ' + evidence);
  if (code === 'F') {
    const repeated = get('#coverage-rows [data-current-signal="HA signal 3"]');
    if (repeated.cells[1].querySelector('.muted')?.innerText !== '-51 dBm' ||
        repeated.querySelector('.signal-current-age')?.innerText !== '21 s ago' ||
        repeated.querySelector('.signal-prior-value')?.innerText !== '-51 dBm' ||
        repeated.querySelector('.signal-prior-age')?.innerText !== '41 s ago')
      throw Error('Incorrect repeated report for HA signal 3');
    if (result.querySelector('.signal-prior-value') ||
        result.querySelector('.signal-comparison')?.textContent !== 'No comparison' ||
        result.querySelector('.signal-current-age')?.innerText !== '42 s ago')
      throw Error('Incorrect single report for HA signal 6');
  }
  result.scrollIntoView({block:'center', behavior:'instant'});
  await frame();
  if (banner.getBoundingClientRect().top !== 0 || document.documentElement.scrollWidth > innerWidth + 1)
    throw Error('Exercise label or width');
  done('ok');
})().catch(err => done(String(err)));
"""


def press_key(post, key, *, shift=False):
    keys = ["\ue008", key] if shift else [key]
    send_keys(
        post,
        [("keyDown", value) for value in keys]
        + [("keyUp", value) for value in reversed(keys)],
    )


def send_keys(post, actions):
    post(
        "/actions",
        {
            "actions": [
                {
                    "type": "key",
                    "id": "exercise-keyboard",
                    "actions": [
                        {"type": action, "value": value} for action, value in actions
                    ],
                }
            ]
        },
    )


def activate_exercise_shortcut(post, code, shortcut):
    """Reach the first action by Tab alone, then activate it with Enter."""
    for _ in range(24):
        press_key(post, "\ue004")
        reached = post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const control = root.activeElement;
          if (control?.id !== arguments[0]) return false;
          const box = control.getBoundingClientRect();
          return box.top < innerHeight && box.bottom > document.querySelector('.fixture').getBoundingClientRect().bottom;
        """,
                "args": [shortcut],
            },
        )
        if reached:
            break
    else:
        raise AssertionError(f"Exercise {code}: Tab did not reach visible {shortcut}")
    press_key(post, "\ue007")


def check_keyboard_path(post, code):
    """Inspect the focused evidence without scripted scrolling."""
    if code == "F":
        activate_exercise_shortcut(post, code, "sensor-toggle")
        check_fourth_sensor(post)
        press_key(post, "\ue00c")  # Escape from the selected report itself.
        check_sensor_return(post)
        return
    shortcut, focus, evidence = {
        "A": ("go-sources", "paths-table", "[data-current-mesh]"),
        "B": ("go-sources", "paths-table", "[data-current-signal]"),
        "C": ("mesh-entry-link", "paths-table", "[data-mesh-failed]"),
        "D": ("go-sources", "wifi-hardware-title", "#wifi-band-viz meter"),
        "E": ("go-spectrum", "tab-spectrum", "#peak"),
    }[code]
    activate_exercise_shortcut(post, code, shortcut)
    result = post(
        "/execute/async",
        {
            "script": """
      const [code, focus, evidence, done] = arguments;
      requestAnimationFrame(() => requestAnimationFrame(() => {
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const focused = root.activeElement;
        const target = root.querySelector(evidence);
        const top = document.querySelector('.fixture').getBoundingClientRect().bottom;
        if (focused?.id !== focus || !target) return done('Missing focus or evidence');
        const rect = focused.getBoundingClientRect();
        const box = target.getBoundingClientRect();
        const table = target.closest('#paths-table');
        if (rect.top >= innerHeight || rect.bottom <= top ||
            box.top >= Math.min(innerHeight, table ? rect.bottom : innerHeight) ||
            box.bottom <= Math.max(top, table ? rect.top : top))
          return done('Focus or evidence outside visible area');
        const text = target.textContent;
        const valid = {
          A: text.includes('Matter server 1') && text.includes('Cache checked'),
          B: text.includes('HA signal 1') && text.includes('-62 dBm'),
          C: text.includes('Setup failed (1)') && text.includes('1 of 2 entries loaded') && text.includes('Signal -77 to -52 dBm'),
          D: target.value === 13 && root.querySelector('#wifi-hardware-status').textContent.includes('don’t show channel activity'),
          E: text.includes('dBFS') && root.querySelector('#next-step-detail').textContent.includes('sender runs on the device connected to your receiver'),
        };
        done(valid[code] ? 'ok' : 'Missing scenario detail: ' + text.slice(0, 150));
      }));
    """,
            "args": [code, focus, evidence],
        },
    )
    if result != "ok":
        raise AssertionError(f"Exercise {code}: {result}")


def check_sessions(post, output):
    revision = os.environ["GITHUB_SHA"]
    build_sessions(output, revision)
    for code in SCENARIOS:
        uri = (output / f"{code}.html").resolve().as_uri()
        post("/url", {"url": uri})
        result = post("/execute/async", {"script": SESSION_CHECK, "args": [code]})
        if result != "ok":
            raise AssertionError(f"Exercise {code}: {result}")
        post("/url", {"url": uri})
        check_keyboard_path(post, code)
        print(f"PASS: exercise {code} keyboard shortcut, focus and evidence")
    print(f"PASS: {len(SCENARIOS)} self-contained exercises and their evidence paths")


# Change only the room left for the panel, as when HA opens its sidebar.
# Keep the desktop viewport fixed so media queries cannot pass for container queries.
PANEL_WIDTHS = """
const [mode, tab, hostDark, font, widths, review, done] = arguments;
const html = document.documentElement;
const prior = html.style.fontSize;
html.style.fontSize = font;
const panel = loadFixture(mode, hostDark, {dense:['ble-signal-coverage','ble-unmatched'].includes(mode)});
const root = panel.shadowRoot;
const get = id => root.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
const bounds = el => el.getBoundingClientRect();
const page = get('page-' + tab);
const selected = get('tab-' + tab);
const size = el => parseFloat(getComputedStyle(el).fontSize);
const results = [];
async function measure() {
  await document.fonts.ready;
  await frame();
  selected.click();
  if (tab === 'sources') get('source-nav-toggle').click();
  await frame();
  let slider;
  const sample = tab === 'spectrum' && mode === 'empty';
  const live = tab === 'spectrum' && mode === 'live';
  if (live) {
    get('marker-toggle').click();
    slider = get('bin');
    slider.value = '0';
    slider.dispatchEvent(new Event('input'));
  }
  if (sample) {
    get('example-toggle').click();
    get('rf-setup').open = true;
    slider = get('example-bin');
    get('example-marker-toggle').click();
    slider.value = '23';
    slider.dispatchEvent(new Event('input'));
  }
  if (review) {
    root.querySelector('.prepare-evidence').click();
    await frame();
    get('context-review').querySelector('details').open = true;
    slider = get('event-bin');
    slider.focus({preventScroll:true});
    slider.value = '5';
    slider.dispatchEvent(new Event('input'));
  }
  if (mode === 'measurements') get('wifi-surveys').open = true;
  if (mode === 'noise-pages') get('overview-noise-next').click();
  if (mode === 'wifi-pages') {
    for (const kind of ['limit', 'count', 'survey']) {
      get('wifi-' + kind + 's').open = true;
      get('overview-' + kind + '-next').click();
    }
  }
  for (const width of widths) {
    panel.style.width = width + 'px';
    panel.narrow = width < 600;
    // Model the occupied slot of HA's native menu in a narrow shell.
    get('menu').style.width = width < 600 ? '44px' : '0';
    await frame();
    const host = bounds(panel);
    const rail = bounds(get('view-scroll'));
    const control = bounds(selected);
    const issue = why => results.push(width + 'px ' + why);
    if (innerWidth !== 1920 || host.width !== width || page.hidden || selected.getAttribute('aria-selected') !== 'true')
      issue('wrong panel or viewport');
    if (panel.scrollWidth > width + 1 || page.scrollWidth > page.clientWidth + 1) issue('overflow');
    if (control.left < rail.left - 1 || control.right > rail.right + 1 || control.height < 44)
      issue('selected tab clipped');
    const app = bounds(root.querySelector('.app-inner'));
    const main = bounds(root.querySelector('main'));
    if (Math.abs(app.left - main.left) > 1 || Math.abs(app.right - main.right) > 1)
      issue('header and main edges differ');
    for (const node of root.querySelectorAll('.app-actions > *, .sheet, .section-top, .intro, .strip, .plot, #source-nav button')) {
      const box = bounds(node);
      if (box.width && (box.left < host.left - 1 || box.right > host.right + 1))
        issue((node.id || node.className) + ' outside panel');
    }
    for (const chart of page.querySelectorAll('.plot')) {
      const box = bounds(chart);
      if (!box.width) continue;
      const labels = [...chart.querySelectorAll('text')].filter(el => el.textContent);
      const positions = labels.map(bounds);
      for (const [i, rect] of positions.entries()) {
        const name = chart.id + ' ' + labels[i].textContent;
        if (rect.left < box.left - 1 || rect.top < box.top - 1 ||
            rect.right > box.right + 1 || rect.bottom > box.bottom + 1) issue('clipped ' + name);
        if (size(labels[i]) < size(html) * .75 || rect.height < size(html) * .7) issue('small ' + name);
        for (const other of positions.slice(0, i)) {
          if (other.right + 3 > rect.left && rect.right + 3 > other.left &&
              other.bottom > rect.top && rect.bottom > other.top) issue('overlap ' + name);
        }
      }
    }
    if (live) {
      const button = bounds(get('marker-toggle')), point = get('trace-marker');
      const area = bounds(get('trace').querySelector('.plot-target'));
      const delta = get('marker-delta');
      if (!point || Math.abs(bounds(point).left + bounds(point).width / 2 - area.left - area.width * 133 / 191) > 1 ||
          button.height < 44 || button.left < bounds(page.querySelector('label[for="bin"]')).right + 5 ||
          bounds(get('marker-value')).height < 44 || bounds(slider).top < button.bottom + 5 ||
          delta.scrollWidth > delta.clientWidth + 1 || !delta.textContent.includes('26.1 dB weaker') ||
          root.activeElement !== slider || slider.value !== '0') issue('live marker moved or comparison clipped');
    }
    for (const output of page.querySelectorAll('.reading output, .marker-value, #heat-reading')) {
      if (!output.getClientRects().length) continue;
      const parts = [...output.children].filter(part => !part.classList.contains('separator'));
      const box = bounds(output);
      if (parts.length < 3 || !output.querySelector('strong')?.textContent.endsWith(' MHz') ||
          parts.map(part => part.textContent).join(' · ') !== output.textContent ||
          [...output.querySelectorAll('.separator')].some(item => bounds(item).width > 1) ||
          output.scrollWidth > output.clientWidth + 1) issue('ungrouped or clipped ' + output.id);
      for (const part of parts) {
        const rect = bounds(part);
        if (rect.left < box.left - 1 || rect.right > box.right + 1 || !rect.height)
          issue('value outside ' + output.id);
      }
    }
    if (tab === 'surveys') {
      const peak = get('sweep-peak'), button = bounds(peak), count = bounds(get('sweep-bins'));
      if (button.height < 44 || button.right + 4 > count.left || peak.scrollWidth > peak.clientWidth + 1 ||
          !peak.getAttribute('aria-label').startsWith(peak.textContent)) issue('survey peak clipped or too close to count');
    }
    if (sample) {
      const chart = get('example-trace');
      if (!get('example-trace-marker') || !get('example-marker-delta').textContent.includes('6 MHz lower') ||
          get('example-spectrum').hidden || !get('rf-setup').open || root.activeElement !== slider ||
          slider.value !== '23' || !slider.getAttribute('aria-valuetext').includes('406.9 MHz') ||
          Math.abs(chart.viewBox.baseVal.width - bounds(chart).width) > 1)
        issue('sample selection, setup or trace lost');
      if (!get('watch-settings').hidden) issue('watch settings without a watch');
      for (const control of get('rf-welcome').querySelectorAll('button:not([hidden]),input,summary,a:not([hidden])')) {
        const box = bounds(control);
        if (box.height < 44 || box.left < host.left || box.right > host.right ||
            control.scrollWidth > control.clientWidth + 1) issue('clipped sample action ' + control.id);
      }
    }
    if (review) {
      const section = get('context-review');
      const comparison = section.querySelector('.review-comparison');
      const figure = bounds(comparison.querySelector('figure'));
      const reports = bounds(comparison.querySelector('.review-reports'));
      const sideBySide = bounds(comparison).width >= 56 * size(html);
      if (sideBySide ? figure.right + 16 > reports.left || Math.abs(figure.top - reports.top) > 1
                     : reports.top < figure.bottom + 12 || Math.abs(figure.width - reports.width) > 1)
        issue('event chart and reports misaligned');
      if (section.scrollWidth > section.clientWidth + 1 || !section.querySelector('details').open ||
          get('event-bin') !== slider || root.activeElement !== slider || slider.value !== '5' ||
          get('event-value').textContent !== slider.getAttribute('aria-valuetext') ||
          Math.abs(get('event-trace').viewBox.baseVal.width - bounds(get('event-trace')).width) > 1)
        issue('review clipped, redrawn at the wrong width or selection lost');
    }
    const grid = page.querySelector('.overview-layout, .paired');
    if (grid) {
      const [a,b] = [...grid.children].map(bounds);
      if (width <= 760 ? b.top < a.bottom : width >= 1080 && Math.abs(a.top - b.top) > 1)
        issue('columns failed to reflow');
    }
    if (mode === 'noise-pages') {
      const buttons = [...get('noise-list').children];
      const [back, range, next] = [...get('overview-noise-pages').children].map(bounds);
      if (range.left < back.right || range.right > next.left || range.height > back.height + 1)
        issue('clipped interface range');
      if (buttons.length !== 2 || buttons[1].dataset.observer !== 'kitchen:radio-1')
        issue('missing noise report from the second source');
      for (const button of buttons) {
        const [name, frequency, level] = [...button.children].map(bounds);
        const overlap = (a,b) => a.right > b.left + 1 && b.right > a.left + 1 &&
          a.bottom > b.top + 1 && b.bottom > a.top + 1;
        if (button.scrollWidth > button.clientWidth + 1 || bounds(button).height < 44 ||
            overlap(name, level) || overlap(frequency, level) || overlap(name, frequency))
          issue('clipped or overlapping noise reading');
        if (width === 320 && (name.height > parseFloat(getComputedStyle(button.firstElementChild).lineHeight) + 1 ||
            name.bottom > Math.min(frequency.top, level.top) || frequency.bottom <= level.top || level.bottom <= frequency.top))
          issue('split radio name or displaced noise reading');
      }
    }
    if (mode === 'wifi-pages') {
      const limits = get('wifi-limits'), title = get('overview-wifi-limit');
      const list = get('wifi-limit-rows'), controls = [...limits.querySelectorAll('button')];
      const host = bounds(get('wifi-limit-host')), count = bounds(get('wifi-limit-count'));
      if (title.innerText !== '45 interfaces not shown' || get('overview-limit-range').innerText !== 'Source 2 of 9' ||
          get('wifi-limit-host').innerText !== 'studio-upstairs' || get('wifi-limit-count').innerText !== '4 of 6 shown' ||
          list.children.length !== 4 || controls.length !== 6 ||
          [...list.children].some((button, i) => button.dataset.observer !== 'studio-upstairs:radio-' + (i + 1)))
        issue('wrong page of partial Wi-Fi reports');
      if (get('wifi-count-title').innerText !== 'Compare 36 interfaces' ||
          !get('trend-readout').innerText.includes('Wi-Fi sources changed'))
        issue('interface count or source change is unclear');
      for (const summary of [title, get('wifi-count-title')]) {
        const words = document.createRange();
        words.selectNodeContents(summary);
        if (width === 320 && words.getClientRects().length !== 1)
          issue('split Wi-Fi heading ' + summary.id);
        if (bounds(summary).height < 44 || size(summary) < size(get('wifi-summary')))
          issue('small Wi-Fi heading ' + summary.id);
      }
      if ([title, ...controls].some(el => {
        const b = bounds(el), box = bounds(limits);
        return b.height < 44 || b.width < 44 || b.left < box.left - 1 || b.right > box.right + 1 ||
          el.scrollWidth > el.clientWidth + 1;
      }) || (host.right > count.left && host.bottom > count.top) || count.bottom > bounds(list).top)
        issue('clipped partial Wi-Fi report');
      for (const kind of ['count', 'survey']) {
        const group = get('wifi-' + kind + 's'), box = bounds(group);
        const range = get('overview-' + kind + '-range');
        const list = get('wifi-' + kind + '-rows');
        const buttons = [...group.querySelectorAll('button')];
        if (range.innerText !== 'Rows 4–6 of 36' || list.childElementCount !== 3 ||
            list.children[1].dataset.observer !== 'studio-upstairs:radio-1' || buttons.length !== 6)
          issue('wrong comparison page ' + kind);
        if (kind === 'count') {
          for (const button of list.children) {
            const names = button.querySelectorAll('bdi');
            const range = document.createRange();
            if (names.length !== 2 || [...names].some(node => {
              range.selectNodeContents(node);
              return range.getClientRects().length !== 1 || bounds(node).right > bounds(button.lastElementChild).left;
            })) issue('split host or interface name');
          }
        }
        if (buttons.some(button => {
          const b = bounds(button);
          return b.height < 44 || b.width < 44 || b.left < box.left - 1 || b.right > box.right + 1 ||
            b.bottom > box.bottom + 1 || button.scrollWidth > button.clientWidth + 1;
        }) || bounds(range).left < bounds(buttons[0]).right || bounds(range).right > bounds(buttons[1]).left ||
            bounds(buttons[2]).bottom > bounds(list).top || box.bottom > bounds(group.closest('.sheet')).bottom)
          issue('clipped comparison controls ' + kind);
      }
    }
    if (mode === 'measurements') {
      const list = get('measurements'), card = bounds(list.closest('.sheet'));
      const rows = [...list.querySelectorAll('div:not([hidden])')];
      if (rows.length !== 7 || bounds(list).bottom > card.bottom || card.bottom > bounds(page.querySelector('.next-step')).top)
        issue('missing or clipped measurement rows');
      for (const button of list.querySelectorAll('button')) {
        const row = bounds(button.closest('div')), box = bounds(button);
        if (box.height < 44 || box.width < 44 || box.left < row.left - 1 || box.right > row.right + 1 ||
            box.top < row.top - 1 || box.bottom > row.bottom + 1 || button.scrollWidth > button.clientWidth + 1)
          issue('clipped measurement ' + button.parentElement.id);
      }
      const comparison = get('wifi-surveys'), buttons = [...get('wifi-survey-rows').children];
      if (!comparison.querySelector('.wifi-page-tools').hidden) issue('unnecessary controls for three rows');
      const statistic = get('measure-link-stat'), range = document.createRange();
      range.selectNodeContents(statistic);
      if (statistic.innerText !== 'Last packet' || range.getClientRects().length !== 1 ||
          size(statistic) !== size(get('measure-link-source')) || size(statistic) >= size(get('measure-link-label')))
        issue('split or oversized link statistic');
      if (comparison.hidden || !comparison.open || buttons.length !== 3 ||
          bounds(comparison).bottom > card.bottom || bounds(get('wifi-survey-title')).height < 44)
        issue('missing or clipped adapter comparison');
      const reference = [...(buttons[0]?.children ?? [])].map(bounds);
      for (const button of buttons) {
        const box = bounds(button), cells = [...button.children];
        for (const cell of cells.slice(1)) {
          const subdued = getComputedStyle(cell).color === getComputedStyle(cell.firstElementChild).color;
          if (subdued !== cell.innerText.includes('No report')) issue('missing value looks like a reading');
        }
        if (box.height < 44 || box.width < 44 || box.left < card.left || box.right > card.right ||
            cells.length !== 3 || cells.some((cell, i) => cell.scrollWidth > cell.clientWidth + 1 ||
              !reference[i] || Math.abs(bounds(cell).right - reference[i].right) > 1 || bounds(cell).bottom > box.bottom))
          issue('clipped or misaligned adapter comparison');
      }
    }
    if (mode === 'ble-unmatched') {
      const list = get('ble-unmatched'), total = get('ble-unmatched-count'), note = get('ble-unmatched-note');
      const label = total.previousElementSibling;
      const range = document.createRange();
      range.selectNodeContents(total);
      if (list.hidden || total.textContent !== '1,024 of 2,048' || range.getClientRects().length !== 1 ||
          bounds(label).right + 5 > bounds(total).left || Math.abs(bounds(total).right - bounds(list).right) > 1 ||
          bounds(note).top < bounds(label).bottom || size(note) >= size(total) ||
          [list,label,note].some(el => el.scrollWidth > el.clientWidth + 1))
        issue('clipped or misaligned unmatched Bluetooth count');
    }
    if (mode === 'ble-signal-coverage') {
      const rows = [...get('coverage-rows').querySelectorAll('[data-scanner-gap]')];
      if (rows.length !== 2 || get('ble-signal-gap-link').hidden) issue('missing scanner signal counts');
      for (const [i,row] of rows.entries()) {
        const details = row.querySelector('.scanner-details');
        const earlier = details.querySelector('.scanner-earlier');
        if (i ? earlier : !earlier || !earlier.textContent.includes('-61 dBm') ||
            !earlier.textContent.includes('13 s ago') || earlier.scrollWidth > earlier.clientWidth + 1 ||
            size(earlier.lastElementChild) >= size(earlier.querySelector('dd')))
          issue('wrong or clipped earlier scanner signal');
        const pairs = [...details.children].slice(0,2);
        const values = pairs.map(pair => pair.querySelector('dd'));
        if (values.map(el => el.textContent).join('|') !== (i ? '2|1' : '2,046|2,045'))
          issue('wrong scanner totals');
        for (const value of values) {
          const label = value.previousElementSibling;
          const range = document.createRange();
          range.selectNodeContents(value);
          if (Math.abs(bounds(value).right - bounds(details).right) > 1 ||
              Math.abs(bounds(value).top - bounds(label).top) > 3 || bounds(label).right + 5 > bounds(value).left ||
              range.getClientRects().length !== 1 || label.scrollWidth > label.clientWidth + 1)
            issue('scanner count detached from its label');
          if (size(row.querySelector('.path-guide')) >= size(value) || size(label) >= size(value))
            issue('scanner explanation competes with the count');
        }
      }
    }
    if (mode === 'ble-slot-order') {
      const toggle = get('path-tips-toggle'), tools = get('path-tools');
      toggle.click();
      const readings = bounds(get('path-reading-tips')), connections = bounds(get('path-connection-tips'));
      const buttons = [...get('path-tips').querySelectorAll('button')];
      const stacked = connections.top >= readings.bottom + 5;
      const beside = connections.left >= readings.right + 5 && Math.abs(connections.top - readings.top) < 1;
      if ((!stacked && !beside) || (width <= 760 && !stacked) || (width >= 1280 && !beside))
        issue('search tips ignore panel width');
      if (tools.scrollWidth > tools.clientWidth + 1 || buttons.length !== 6 ||
          buttons.some(el => bounds(el).height < 44 || el.scrollWidth > el.clientWidth + 1 ||
            bounds(el).left < host.left + 5 || bounds(el).right > host.right - 5) ||
          bounds(get('path-filter')).top < Math.max(readings.bottom, connections.bottom) + 5)
        issue('clipped search shortcuts');
      toggle.click();
      const field = get('path-filter'), open = get('scanner-review-open'), clear = get('path-clear');
      for (const [query, label] of [['scanner 1','Review scanner'], ['active scan','Compare scanners'], ['active','Review scanners']]) {
        field.value = query;
        field.dispatchEvent(new Event('input'));
        const a = bounds(open), b = bounds(clear);
        if (open.innerText !== label || Math.abs(a.top - b.top) > 1 || a.right + 6 > b.left ||
            b.right > bounds(tools).right + 1 || clear.getAttribute('aria-label') !== 'Clear filter' ||
            !['Clear', 'Clear filter'].includes(clear.innerText) || (width >= 480 && clear.innerText !== 'Clear filter') ||
            [open, clear].some(el => bounds(el).height < 44 || bounds(el).width < 44 || el.scrollWidth > el.clientWidth + 1))
          issue('misaligned search controls for ' + query);
      }
      clear.click();
    }
    if (tab === 'sources') {
      const list = get('source-sections');
      for (const shortcut of list.querySelectorAll('button:not([hidden])')) {
        const heading = get(shortcut.getAttribute('aria-controls'));
        shortcut.click();
        const back = heading.nextElementSibling;
        const box = bounds(back), title = bounds(heading);
        // Reserve the focus ring outside the control even when labels wrap.
        if (root.activeElement !== heading || box.height < 44 || box.left < host.left ||
            box.right > host.right || back.scrollWidth > back.clientWidth + 1 ||
            (box.left < title.right + 6 && box.top < title.bottom + 6)) issue('return overlaps ' + heading.id);
        back.click();
        if (list.hidden || root.activeElement !== shortcut) issue('return missed ' + heading.id);
      }
    }
    const text = size(get('signal-detail'));
    if (text < size(html) * .75 || text >= size(panel) || size(panel) < size(html) * .875)
      issue('description scale ' + text);
    if (getComputedStyle(panel).colorScheme !== 'dark') issue('theme changed');
    for (const control of page.querySelectorAll('button, input, select, summary')) {
      if (control.getClientRects().length && getComputedStyle(control).colorScheme !== 'dark')
        issue('control did not inherit dark palette ' + control.id);
    }
  }
  return results;
}
measure().catch(e => [String(e)]).then(result => {
  panel.remove();
  html.style.fontSize = prior;
  done(result);
});
"""


def check_panel_widths(post):
    post(
        "/goog/cdp/execute",
        {
            "cmd": "Emulation.setDeviceMetricsOverride",
            "params": {
                "width": 1920,
                "height": 1080,
                "deviceScaleFactor": 1,
                "mobile": False,
            },
        },
    )
    views = (
        ("activity", "overview", False),
        ("measurements", "overview", False),
        ("wifi-pages", "overview", False),
        ("noise-pages", "overview", False),
        ("live", "spectrum", False),
        ("empty", "spectrum", False),
        ("survey", "surveys", False),
        ("activity", "sources", False),
        ("ble-slot-order", "sources", False),
        ("ble-signal-coverage", "sources", False),
        ("ble-unmatched", "sources", False),
        ("review", "events", False),
        ("review", "events", True),
    )
    widths = [320, 360, 390, 450, 480, 600, 720, 760, 834, 960, 1080, 1280, 1440, 1920]
    failures = []
    for mode, tab, review in views:
        for host_dark, font in ((False, "100%"), (True, "125%")):
            result = post(
                "/execute/async",
                {
                    "script": PANEL_WIDTHS,
                    "args": [mode, tab, host_dark, font, widths, review],
                },
            )
            if result != []:
                failures.append((mode, tab, font, review, result))
    if failures:
        raise AssertionError(f"Panel sizing: {failures}")
    print(
        f"PASS: {len(views) * len(widths) * 2} embedded panel layouts in a fixed desktop viewport"
    )


def check_setup_spacing(post, width):
    """Keep the separate receiver card aligned with the setup card at every width."""
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const box = selector => root.querySelector(selector).getBoundingClientRect();
              const setup = box('.overview-layout'), title = box('#trend-title');
              const card = box('.next-step'), icon = box('.next-step > svg'), action = box('#go-spectrum');
              return innerWidth === arguments[0] && card.top >= setup.bottom + 12 &&
                card.left === setup.left && card.right === setup.right &&
                icon.left === title.left && icon.left >= card.left + 12 && icon.top >= card.top + 12 &&
                action.height >= 44 && action.right <= card.right - 12 && action.bottom <= card.bottom - 12;
            """,
            "args": [width],
        },
    ):
        raise AssertionError(f"Receiver card lost its spacing at {width}px")


def check_missing_measurements(post, width):
    """Keep each missing reading and its punctuation on the same line."""
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const labels = [...root.querySelectorAll('#measurement-note > span')];
              const names = ['Wi-Fi busy time', 'noise', 'signal strength', 'live RF power'];
              const line = document.createRange();
              return innerWidth === arguments[0] && labels.length === names.length && labels.every((label, i) => {
                line.selectNodeContents(label);
                const rects = line.getClientRects();
                if (label.textContent !== names[i] || rects.length !== 1 || rects[0].width <= 0 ||
                    rects[0].left < 0 || rects[0].right > innerWidth) return false;
                const suffix = label.nextSibling;
                if (suffix?.nodeType !== Node.TEXT_NODE || suffix.data[0] !== (i === names.length - 1 ? '.' : ','))
                  return false;
                line.setStart(suffix, 0);
                line.setEnd(suffix, 1);
                const mark = line.getBoundingClientRect();
                return mark.width > 0 && Math.abs(mark.top - rects[0].top) <= 1;
              });
            """,
            "args": [width],
        },
    ):
        raise AssertionError(f"Measurement label or punctuation wrapped at {width}px")


def check_measurements(root, session, post, output):
    """Follow three interfaces, two with the same alias, and four forms of signal strength."""

    def focused(key):
        return post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const button = root.querySelector('#measure-' + arguments[0] + ' button');
const box = button.getBoundingClientRect();
return root.activeElement === button && !button.closest('[hidden]') &&
  box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom &&
  box.bottom <= innerHeight && parseFloat(getComputedStyle(button).outlineWidth) > 0;
""",
                "args": [key],
            },
        )

    readings = [
        ("busy", "Home Assistant", "2,412 MHz", "0%"),
        ("noise", "studio-upstairs", "5,180.005 MHz", "-94 dBm"),
    ]
    for name, width, font in (("phone", 320, "125%"), ("desktop", 1360, "100%")):
        post(
            "/goog/cdp/execute",
            {
                "cmd": "Emulation.setDeviceMetricsOverride",
                "params": {
                    "width": width,
                    "height": 1080,
                    "deviceScaleFactor": 1,
                    "mobile": width == 320,
                },
            },
        )
        result = post(
            "/execute/async",
            {
                "script": """
              const [width, font, readings, done] = arguments;
              const html = document.documentElement;
              html.style.fontSize = font;
              const root = loadFixture('measurements', true).shadowRoot;
              document.fonts.ready.then(() => requestAnimationFrame(() => {
                const list = root.getElementById('measurements');
                list.scrollIntoView({block:'center', behavior:'instant'});
                const top = document.querySelector('.fixture').getBoundingClientRect().bottom;
                if (innerWidth !== width || html.scrollWidth > width + 1 ||
                    (width === 320 && parseFloat(getComputedStyle(html).fontSize) < 20))
                  return done('Wrong viewport, overflow or text scale');
                const signals = [
                  ['signal', 'HA signal 1', '0 dB'], ['channel', 'Home Assistant / radio-1', 'By channel'],
                  ['link', 'radio-1 · Home Assistant', '-69 dBm'], ['scanner', 'BLE scanner 1', '-54 dBm'],
                ];
                for (const [key, name, value] of signals) {
                  const cell = root.getElementById('measure-' + key);
                  const label = root.getElementById('measure-' + key + '-label');
                  const source = root.getElementById('measure-' + key + '-source');
                  const button = cell?.querySelector('button');
                  if (!button || button.innerText !== value || source.innerText !== name ||
                      !button.getAttribute('aria-label')?.includes(value + ', ' + name))
                    return done('Wrong reading or source for ' + key);
                  const box = button.getBoundingClientRect(), text = document.createRange();
                  text.selectNodeContents(button);
                  const line = text.getBoundingClientRect();
                  if (text.getClientRects().length !== 1 || box.width < 44 || box.height < 44 ||
                      box.top < top || box.bottom > innerHeight || label.getBoundingClientRect().right > box.left ||
                      Math.abs(line.right - list.getBoundingClientRect().right) > 1 ||
                      [button, source, label].some(node => node.scrollWidth > node.clientWidth + 1))
                    return done(['Clipped or misplaced signal', key, box, line, list.getBoundingClientRect()]);
                }
                for (const [key, source, frequency, value] of readings) {
                  const cell = root.getElementById('measure-' + key);
                  const label = cell.parentElement.querySelector('.measurement-source');
                  const button = cell.querySelector('button');
                  if (!button || !label) return done('Missing action or source: ' + key);
                  const cue = label.getBoundingClientRect(), box = button.getBoundingClientRect();
                  const range = document.createRange();
                  range.selectNodeContents(button);
                  const fits = rect => rect.width > 0 && rect.height > 0 && rect.left >= 0 &&
                    rect.right <= width && rect.top >= top && rect.bottom <= innerHeight;
                  const groups = label.querySelectorAll('bdi');
                  if (groups.length !== 2 || groups[0].innerText !== source + ' / radio-1' ||
                      groups[1].innerText !== '(' + frequency + ')' || [...groups].some(group => {
                        const text = document.createRange();
                        text.selectNodeContents(group);
                        return text.getClientRects().length !== 1;
                      })) return done('Split adapter name or frequency for ' + key);
                  const separate = width === 320
                    ? cue.top >= box.bottom - 1 && cue.width >= list.clientWidth - 1
                    : cue.right <= box.left;
                  if (!fits(cue) || !fits(box) || !separate ||
                      label.scrollWidth > label.clientWidth + 1 || button.scrollWidth > button.clientWidth + 1 ||
                      box.height < 44 || box.width < 44 || range.getClientRects().length !== 1 ||
                      button.textContent !== value || !button.getAttribute('aria-label')?.includes(label.textContent))
                    return done({key, label:label.innerText, value:button.textContent, cue, box});
                }
                root.querySelector('#measure-noise button').focus({preventScroll:true});
                done(null);
              }));
            """,
                "args": [width, font, readings],
            },
        )
        if result is not None:
            raise AssertionError(f"Overview measurements at {width}px: {result}")
        for key, source, frequency, value in readings:
            press_key(post, "\ue004", shift=key == "busy")
            if not focused(key):
                raise AssertionError(f"Tab missed {key} at {width}px")
            if key == "busy":
                save_capture(
                    output / f"measurements-{name}.png",
                    screenshot(root, session, width, 1080),
                )
            press_key(post, "\ue007")
            if not post(
                "/execute/sync",
                {
                    "script": """
                      const [key, source, frequency, value] = arguments;
                      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
                      const get = id => root.getElementById(id);
                      const reading = get('wifi-' + key + '-value');
                      return root.activeElement === get('wifi-title') &&
                        get('wifi-observer').textContent === source + ' / radio-1' &&
                        get('wifi-frequency').textContent === 'Operating channel ' + frequency &&
                        !reading.closest('[hidden]') && reading.textContent === value;
                    """,
                    "args": [key, source, frequency, value],
                },
            ):
                raise AssertionError(f"Wrong Wi-Fi report for {key} at {width}px")
            press_key(post, "\ue00c")
            if not focused(key):
                raise AssertionError(f"Escape did not restore {key} at {width}px")
        for key, target in (
            ("signal", '[data-current-signal="HA signal 1"]'),
            ("channel", "#wifi-title"),
            ("link", "#wifi-link-table"),
            ("scanner", "#paths-table"),
        ):
            press_key(post, "\ue004")
            if not focused(key):
                raise AssertionError(f"Tab missed {key} at {width}px")
            press_key(post, "\ue007")
            if not post(
                "/execute/sync",
                {
                    "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.activeElement?.matches(arguments[0]) && !root.getElementById('page-sources').hidden;
""",
                    "args": [target],
                },
            ):
                raise AssertionError(f"Wrong signal report for {key} at {width}px")
            press_key(post, "\ue00c")
            if not focused(key):
                raise AssertionError(f"Escape did not restore {key} at {width}px")
        print(f"PASS: four signal sources in Measurements at {width} CSS pixels")
        check_adapter_comparison(root, session, post, output, name, width)
        check_comparison_pages(root, session, post, output, name, width)
        check_wifi_issues(root, session, post, output, name, width)
        check_adapter_roles(root, session, post, output, name, width)
        check_halow(root, session, post, output, name, width)
        check_overview_channel(root, session, post, output, name, width)
    print("PASS: Overview linked both adapters and kept channel details independent")


def check_radio_return(post, width):
    """Keep the measurement return when a live snapshot loses the focused table."""
    for loss, expected in (
        ("scanner", "paths-empty"),
        ("link", "wifi-link-status"),
        ("section", "wifi-title"),
    ):
        result = post(
            "/execute/async",
            {
                "script": """
              const [loss, expected, done] = arguments, scenario = {};
              const root = loadFixture('measurements', true, scenario).shadowRoot;
              const get = id => root.getElementById(id);
              const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
              (async () => {
                await document.fonts.ready;
                await frame();
                const scanner = loss === 'scanner';
                const shortcut = get(scanner ? 'measure-scanner' : 'measure-link').querySelector('button');
                shortcut.focus();
                shortcut.click();
                await frame();
                if (root.activeElement !== get(scanner ? 'paths-table' : 'wifi-link-table'))
                  return 'Measurement did not open the table';
                scenario.loss = loss;
                get('refresh').click();
                await frame();
                const target = get(expected), box = target.getBoundingClientRect();
                const heading = get(scanner ? 'coverage-title' : loss === 'link' ? 'wifi-link-title' : 'wifi-title');
                const back = heading.nextElementSibling;
                const top = document.querySelector('.fixture').getBoundingClientRect().bottom;
                if (shortcut.isConnected || root.activeElement !== target || !box.height ||
                    box.top < top || box.bottom > innerHeight || target.scrollWidth > target.clientWidth + 1 ||
                    back.closest('[hidden]') || back.getAttribute('aria-label') !== 'Back to Overview')
                  return {active:root.activeElement?.id, top, box, back:back.outerHTML};
                return 'ok';
              })().then(done).catch(error => done(String(error)));
            """,
                "args": [loss, expected],
            },
        )
        if result != "ok":
            raise AssertionError(f"Lost {loss} return at {width}px. {result}")
        press_key(post, "\ue00c")
        if not post(
            "/execute/sync",
            {
                "script": """
                  const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
                  const target = root.getElementById('go-sources'), box = target.getBoundingClientRect();
                  return root.activeElement === target && root.getElementById('page-sources').hidden &&
                    box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom &&
                    box.bottom <= innerHeight && target.matches(':focus-visible');
                """,
                "args": [],
            },
        ):
            raise AssertionError(f"Escape after losing {loss} at {width}px")
    print(
        f"PASS: Escape after scanner, Wi-Fi signal and link section loss at {width}px"
    )


def check_adapter_comparison(root, session, post, output, name, width):
    """Reach a third radio with the keyboard and return to the same reading."""

    def check(expression):
        return post(
            "/execute/sync",
            {
                "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const details = get('wifi-surveys'), row = get('wifi-survey-rows').lastElementChild;
"""
                + expression,
                "args": [],
            },
        )

    press_key(post, "\ue004")
    if not check(
        "return !details.open && root.activeElement === get('wifi-survey-title');"
    ):
        raise AssertionError(f"Tab missed the adapter comparison at {width}px")
    press_key(post, "\ue007")
    for _ in range(3):
        press_key(post, "\ue004")
    if not check("""
details.scrollIntoView({block:'center', behavior:'instant'});
const box = details.getBoundingClientRect();
return details.open && root.activeElement === row && parseFloat(getComputedStyle(row).outlineWidth) > 0 &&
  box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom && box.bottom <= innerHeight &&
  row.getAttribute('aria-label') === 'studio-upstairs / radio-2, 5,180.006 MHz, Busy time, 25%, Noise, -87.5 dBm' &&
  row.innerText.includes('5,180.006 MHz') && row.innerText.includes('25%') && row.innerText.includes('-87.5 dBm');
"""):
        raise AssertionError(f"Wrong adapter comparison at {width}px")
    save_capture(
        output / f"wifi-adapters-{name}.png",
        screenshot(root, session, width, 1080),
    )
    press_key(post, "\ue007")
    if not check("""
return root.activeElement === get('wifi-title') && get('wifi-observer').innerText === 'studio-upstairs / radio-2' &&
  get('wifi-frequency').innerText === 'Operating channel 5,180.006 MHz' &&
  get('wifi-busy-value').innerText === '25%' && get('wifi-noise-value').innerText === '-87.5 dBm';
"""):
        raise AssertionError(f"Opened the wrong adapter at {width}px")
    press_key(post, "\ue00c")
    if not check("return details.open && root.activeElement === row;"):
        raise AssertionError(f"Lost the adapter on return at {width}px")
    print(f"PASS: three Wi-Fi adapters in Measurements at {width} CSS pixels")


def check_comparison_pages(root, session, post, output, name, width):
    """Check a partial report, compare all rows and return to the same interface."""
    post(
        "/execute/async",
        {
            "script": """
const done = arguments[0];
loadFixture('wifi-pages', true);
document.fonts.ready.then(() => requestAnimationFrame(() => done(null)));
""",
            "args": [],
        },
    )
    tab, enter, escape = "\ue004", "\ue007", "\ue00c"
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const jump = get('trend-latest'), slider = get('trend-cursor');
if (!get('trend-previous').hidden || !get('trend-next').hidden ||
    jump.textContent !== 'Before change' || jump.getBoundingClientRect().height < 44 ||
    jump.scrollWidth > jump.clientWidth + 1) return false;
jump.click();
if (root.activeElement !== slider || Number(slider.value) !== Number(slider.max) - 1 ||
    jump.textContent !== 'Show latest' || !get('trend-coverage').hidden) return false;
jump.click();
return root.activeElement === slider && slider.value === slider.max &&
  get('trend-wifi-note').textContent === 'This count excludes 45 Wi-Fi interfaces.';
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Latest Wi-Fi change comparison failed at {width}px")
    print(f"PASS: compare both sides of the latest Wi-Fi change at {width}px")
    for kind in ("limit", "count", "survey"):

        def verify(expression, kind=kind):
            if not post(
                "/execute/sync",
                {
                    "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const prefix = 'wifi-' + arguments[0], list = get(prefix + '-rows');
const title = list.closest('details').querySelector('summary');
const limited = arguments[0] === 'limit';
const target = list.children[limited ? 0 : 1];
const all = get(prefix + '-all'), details = title.parentElement;
const next = get('overview-' + arguments[0] + '-next');
"""
                    + expression,
                    "args": [kind],
                },
            ):
                raise AssertionError(
                    f"Comparison {kind} at {width}px failed {expression}"
                )

        verify("title.focus(); return !details.open && root.activeElement === title;")
        for key in (enter, tab, tab, enter):
            press_key(post, key)
        verify(
            "return root.activeElement === next && target.dataset.observer === 'studio-upstairs:radio-1';"
        )
        press_key(post, tab)
        if kind != "limit":
            press_key(post, enter)
            verify(
                "return root.activeElement === all && list.childElementCount === 36 && all.getAttribute('aria-expanded') === 'true';"
            )
            for key in (enter, tab, tab):
                press_key(post, key)
        verify("""
details.scrollIntoView({block:'center', behavior:'instant'});
const box = details.getBoundingClientRect();
const ring = getComputedStyle(target);
return parseFloat(ring.outlineWidth) >= 2 && Number(ring.zIndex) > 0 &&
  list.childElementCount === (limited ? 4 : 3) && root.activeElement === target &&
  root.activeElement.dataset.observer === 'studio-upstairs:radio-1' &&
  box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom && box.bottom <= innerHeight;
""")
        save_capture(
            output / f"wifi-{kind}-pages-{name}.png",
            screenshot(root, session, width, 1080),
        )
        press_key(post, enter)
        verify(
            "return root.activeElement === get('wifi-title') && get('wifi-select').value === 'studio-upstairs:radio-1';"
        )
        if kind == "limit":
            verify(
                "return get('wifi-method').textContent.includes('4 of 6 interfaces for studio-upstairs');"
            )
        press_key(post, escape)
        verify("return details.open && root.activeElement === target;")
        if kind == "limit":
            print(f"PASS: Wi-Fi interface coverage by source at {width} CSS pixels")
            verify("title.click(); return !details.open;")
    print(f"PASS: both Wi-Fi comparisons with 36 interfaces at {width} CSS pixels")


def check_wifi_issues(root, session, post, output, name, width):
    """Follow both issue counts, select the second report and restore all sources."""
    post(
        "/execute/async",
        {
            "script": """
const done = arguments[0];
loadFixture('wifi-issues', true);
document.fonts.ready.then(() => requestAnimationFrame(() => done(null)));
""",
            "args": [],
        },
    )
    tab, enter, escape, down = "\ue004", "\ue007", "\ue00c", "\ue015"
    for kind, second in (("cache", "garden:radio-2"), ("stale", "upstairs")):

        def verify(expression, kind=kind, second=second):
            if not post(
                "/execute/sync",
                {
                    "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const link = get('wifi-' + arguments[0] + '-link'), second = arguments[1];
const title = get('wifi-title'), select = get('wifi-select'), clear = get('wifi-filter-clear');
const filter = get('wifi-filter'), note = get('wifi-filter-note');
"""
                    + expression,
                    "args": [kind, second],
                },
            ):
                raise AssertionError(
                    f"Wi-Fi {kind} filter at {width}px failed {expression}"
                )

        verify("link.focus(); return !link.hidden && root.activeElement === link;")
        press_key(post, enter)
        verify(
            "return root.activeElement === title && !filter.hidden && select.length === 2;"
        )
        for key in (tab, tab, down, tab):
            press_key(post, key)
        verify("""
title.closest('.sheet').scrollIntoView({block:'start', behavior:'instant'});
const top = document.querySelector('.fixture').getBoundingClientRect().bottom;
window.scrollBy(0, -top - 8);
const fits = node => {
  const box = node.getBoundingClientRect();
  return box.left >= 0 && box.right <= innerWidth && box.top >= top && box.bottom <= innerHeight &&
    node.scrollWidth <= node.clientWidth + 1;
};
const bar = filter.getBoundingClientRect(), action = clear.getBoundingClientRect();
const label = note.getBoundingClientRect(), style = getComputedStyle(clear);
const ring = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset);
return root.activeElement === clear && select.value === second &&
  [select, filter, note, clear].every(fits) && action.height >= 44 && action.width >= 44 &&
  parseFloat(style.outlineWidth) >= 2 && action.top - ring >= bar.top && action.bottom + ring <= bar.bottom &&
  action.left - ring >= label.right && action.right + ring <= bar.right &&
  Math.abs((label.top + label.bottom - action.top - action.bottom) / 2) <= 1 &&
  (arguments[0] === 'cache' ? get('wifi-survey').textContent.includes('-90') :
    get('wifi-observer').textContent.includes('Stale'));
""")
        save_capture(
            output / f"wifi-issues-{kind}-{name}.png",
            screenshot(root, session, width, 1080),
        )
        press_key(post, enter)
        verify("""
return root.activeElement === select && filter.hidden && select.length === 5 && select.value === second;
""")
        press_key(post, tab, shift=True)
        verify("return root.activeElement === title.nextElementSibling;")
        press_key(post, escape)
        verify("return root.activeElement === link;")
    print(f"PASS: Wi-Fi issue filters and keyboard return at {width} CSS pixels")


def check_adapter_focus(post, section):
    """Keep the keyboard outline clear of both the filter and the explanation."""
    issue = post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const details = root.getElementById(arguments[0]);
const title = details.querySelector('summary');
const style = getComputedStyle(title);
const width = parseFloat(style.outlineWidth);
const ring = width + parseFloat(style.outlineOffset);
const rect = title.getBoundingClientRect();
let before = details.previousElementSibling;
while (before && !before.getBoundingClientRect().height) before = before.previousElementSibling;
const above = rect.top - ring - before.getBoundingClientRect().bottom;
const below = title.nextElementSibling.getBoundingClientRect().top - rect.bottom - ring;
return root.activeElement === title && width >= 2 && above >= 3 && below >= 3
  ? null : {width, above, below, previous:before.id, focus:root.activeElement?.id};
""",
            "args": [section],
        },
    )
    if issue is not None:
        raise AssertionError(f"Focus clearance for {section} failed with {issue}")


def check_adapter_roles(root, session, post, output, name, width):
    """Compare two adapters without changing the radio or the selected band."""
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], root = loadFixture('wifi-adapter-roles', true).shadowRoot;
requestAnimationFrame(() => {
  root.getElementById('go-sources').click();
  requestAnimationFrame(() => {
    const title = root.getElementById('wifi-role-title');
    title.focus();
    done(root.activeElement === title && !title.parentElement.open);
  });
});
""",
            "args": [],
        },
    ):
        raise AssertionError(f"Could not focus supported roles at {width}px")
    press_key(post, "\ue007")
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const details = root.getElementById('wifi-roles');
details.scrollIntoView({block:'center', behavior:'instant'});
requestAnimationFrame(() => requestAnimationFrame(() => {
  const cards = [...details.querySelectorAll('section')];
  const labels = cards.map(card => card.querySelector('small')?.previousElementSibling?.innerText);
  const box = details.getBoundingClientRect();
  done(details.open && root.activeElement === details.querySelector('summary') &&
    box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom && box.bottom <= innerHeight &&
    labels.join('/') === 'Monitor/Access point VLAN' &&
    cards.map(card => card.querySelectorAll('li').length).join('/') === '4/7' &&
    [details, ...details.querySelectorAll('li, span, small')].every(node => {
      const rect = node.getBoundingClientRect();
      return rect.width > 0 && rect.left >= 0 && rect.right <= innerWidth && node.scrollWidth <= node.clientWidth + 1;
    }));
}));
""",
            "args": [],
        },
    ):
        raise AssertionError(
            f"Wi-Fi role labels or software markers misplaced at {width}px"
        )
    check_adapter_focus(post, "wifi-roles")
    filename = {
        "phone": "wifi-adapter-roles-phone.png",
        "desktop": "wifi-adapter-roles-desktop.png",
    }[name]
    save_capture(output / filename, screenshot(root, session, width, 1080))
    print(f"PASS: Wi-Fi roles by adapter at {width} CSS pixels")


def check_halow(root, session, post, output, name, width):
    """Keep each HaLow report readable, including independent values on conflict."""
    issue = post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], root = loadFixture('wifi-halow', true).shadowRoot;
requestAnimationFrame(() => {
  root.getElementById('go-sources').click();
  requestAnimationFrame(() => {
    const reports = [...root.querySelectorAll('#wifi-hardware-rows .s1g')];
    if (reports.length !== 2) return done('missing reports');
    const values = reports.map(list => [...list.querySelectorAll('dd')].map(node => node.textContent).join('/'));
    if (values[0] !== '16 MHz/1, 2, 4, 8, 16 MHz/2/1/Request and respond' ||
        values[1] !== 'Conflicting reports/1, 2, 4 MHz/1/Request') return done(values);
    reports[0].scrollIntoView({block:'center', behavior:'instant'});
    for (const list of reports) {
      if (list.scrollWidth > list.clientWidth + 1) return done('overflow');
      for (const value of list.querySelectorAll('dd')) {
        const box = value.getBoundingClientRect();
        const label = value.previousElementSibling.getBoundingClientRect();
        if (!box.height || label.left < 0 || box.right > innerWidth ||
            (label.right > box.left && label.bottom > box.top + 1)) return done(value.textContent);
      }
    }
    done(null);
  });
});
""",
            "args": [],
        },
    )
    if issue is not None:
        raise AssertionError(f"HaLow capabilities at {width}px failed with {issue}")
    filename = {"phone": "wifi-halow-phone.png", "desktop": "wifi-halow-desktop.png"}[
        name
    ]
    save_capture(output / filename, screenshot(root, session, width, 1080))
    print(f"PASS: HaLow capabilities and conflicting widths at {width} CSS pixels")


def check_overview_channel(root, session, post, output, name, width):
    """Use the measurement viewport and text scale for the activity fixture."""
    if not post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0], root = loadFixture('activity', true).shadowRoot;
              document.fonts.ready.then(() => requestAnimationFrame(() => {
                const item = root.querySelector('#overview-wifi-bars details');
                const summary = item?.querySelector('summary');
                summary?.focus();
                summary?.scrollIntoView({block:'center', behavior:'instant'});
                done(!!summary && root.activeElement === summary && !item.open &&
                  summary.innerText.includes('Channel 6') && summary.innerText.includes('11 results') &&
                  summary.getAttribute('aria-label')?.includes('11 results'));
              }));
            """,
            "args": [],
        },
    ):
        raise AssertionError(f"Missing Overview channel 6 at {width}px")
    for key, expanded in (("\ue007", True), ("\ue00d", False)):
        press_key(post, key)
        result = post(
            "/execute/sync",
            {
                "script": """
                  const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
                  const item = root.querySelector('#overview-wifi-bars details');
                  const summary = item.querySelector('summary'), info = item.querySelector('details > div');
                  const inspector = root.querySelector('#wifi-channel-bars details');
                  if (item.open !== arguments[0] || root.activeElement !== summary ||
                      !inspector || inspector.open || !root.getElementById('page-sources').hidden)
                    return 'Wrong disclosure, workspace or focus';
                  if (!item.open) return info.offsetHeight === 0 ? null : 'Details still visible';
                  const labels = root.querySelectorAll('#overview-wifi-bars summary > span:first-child');
                  if (labels.length !== 3) return 'Missing channel labels';
                  for (const [i, span] of labels.entries()) {
                    const text = span.firstChild, band = i === 2 ? '5 GHz' : '2.4 GHz';
                    const match = text?.data?.match(/Channel\\s([0-9]+)/);
                    if (!match || match[1] !== ['6', '1', '44'][i] || !text.data.includes(band))
                      return 'Wrong band or channel: ' + span.textContent;
                    const range = document.createRange();
                    range.setStart(text, match.index);
                    range.setEnd(text, match.index + match[0].length);
                    if (range.getClientRects().length !== 1) return 'Split ' + match[0];
                  }
                  const top = document.querySelector('.fixture').getBoundingClientRect().bottom;
                  for (const node of [summary, info, ...info.querySelectorAll('p, dt, dd')]) {
                    const box = node.getBoundingClientRect();
                    if (!box.height || box.top < top || box.bottom > innerHeight || box.left < 0 ||
                        box.right > innerWidth || node.scrollWidth > node.clientWidth + 1)
                      return 'Clipped ' + node.tagName + ': ' + node.textContent;
                  }
                  const [power, scores] = info.querySelectorAll('dl');
                  if (summary.offsetHeight < 44 || !info.innerText.includes('2,437 MHz') ||
                      power?.getAttribute('aria-label') !== '9 readings in dBm' ||
                      scores?.getAttribute('aria-label') !== '2 adapter scores' ||
                      ![power, scores].every(group => info.innerText.includes(group.getAttribute('aria-label'))) ||
                      !power.innerText.includes('-68.25 dBm') || !scores.innerText.includes('72/100') ||
                      power.innerText.includes('/100') || scores.innerText.includes('dBm'))
                    return 'Missing frequency or mixed signal groups';
                  if (arguments[1] === 'desktop') {
                    const box = node => node.getBoundingClientRect();
                    const level = (a, b) => Math.abs(box(a).top - box(b).top) <= 1;
                    const rows = root.querySelectorAll('#measurements > div');
                    if ([...rows].some(row => box(row).height > 96))
                      return 'Expanding a channel stretched the measurement rows';
                    if (box(scores).left < box(power).right ||
                        !level(power.previousElementSibling, scores.previousElementSibling) ||
                        !level(power.querySelector('dt'), scores.querySelector('dt')))
                      return 'Signal headings and readings must align in separate columns';
                  }
                  return null;
                """,
                "args": [expanded, name],
            },
        )
        if result is not None:
            raise AssertionError(f"Overview channel at {width}px: {result}")
        if expanded:
            save_capture(
                output / f"overview-channel-{name}.png",
                screenshot(root, session, width, 1080),
            )


def check_traffic_label(root, session, post):
    """Ask the browser for the name exposed by the table, including its source."""
    table, label, stamp = post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              return [root.querySelector('#tid-table table'), root.getElementById('tid-link').textContent,
                root.getElementById('tid-time').textContent.trim()];
            """,
            "args": [],
        },
    )
    element = table["element-6066-11e4-a52e-4f735466cecf"]
    name = request(root, session + f"/element/{element}/computedlabel")
    # Accessible names collapse whitespace between words and timestamps.
    name, label, stamp = (" ".join(text.split()) for text in (name, label, stamp))
    if not label or not stamp or name.count(label) != 1 or stamp not in name:
        raise AssertionError(f"Traffic table lost its source or check time in {name!r}")


def check_traffic_ids(root, session, post, output):
    """Open the native disclosure with a keyboard at both layout extremes."""
    for name, width, font in (
        ("phone", 320, "125%"),
        ("tablet", 740, "100%"),
        ("split", 960, "100%"),
        ("enlarged", 1360, "125%"),
        ("desktop", 1360, "100%"),
    ):
        post(
            "/goog/cdp/execute",
            {
                "cmd": "Emulation.setDeviceMetricsOverride",
                "params": {
                    "width": width,
                    "height": 1080,
                    "deviceScaleFactor": 1,
                    "mobile": width == 320,
                },
            },
        )
        if not post(
            "/execute/async",
            {
                "script": """
              const [font, full, done] = arguments;
              document.documentElement.style.fontSize = font;
              const root = loadFixture('link-traffic', true, {tids:true, full}).shadowRoot;
              document.fonts.ready.then(() => requestAnimationFrame(() => {
                root.getElementById('tab-sources').click();
                const summary = root.querySelector('#wifi-tids > summary');
                summary.focus();
                done(root.activeElement === summary && !root.getElementById('tid-rows').childElementCount);
              }));
            """,
                "args": [font, name == "split"],
            },
        ):
            raise AssertionError(f"Traffic by ID did not start collapsed at {width}px")
        press_key(post, "\ue007")
        result = post(
            "/execute/async",
            {
                "script": """
              const [width, layout, done] = arguments;
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const details = root.getElementById('wifi-tids');
              requestAnimationFrame(() => requestAnimationFrame(() => {
                const region = root.getElementById('tid-table');
                const rows = root.getElementById('tid-rows').rows;
                details.scrollIntoView({block:'center',behavior:'instant'});
                const display = rows.length && getComputedStyle(rows[0]).display;
                const count = document.createRange();
                const full = layout === 'split';
                const expected = full ? 17 : 3;
                const wide = rows[full ? 6 : 1];
                if (wide) count.selectNodeContents(wide.cells[1]);
                const clipped = [details, region, ...region.querySelectorAll('tbody th,td')]
                  .filter(node => !node.clientWidth || node.scrollWidth > node.clientWidth + 1);
                const focused = root.activeElement === details.querySelector('summary');
                const estimate = root.querySelector('#wifi-link-rows .link-rates dt');
                const label = document.createRange();
                if (estimate) label.selectNodeContents(estimate);
                const stamps = ['#wifi-link-rows .link-checked span', '#tid-link', '#tid-time'];
                const broken = stamps.flatMap(selector => {
                  const part = root.querySelector(selector);
                  if (!part?.textContent.trim()) return [{selector, missing:true}];
                  const range = document.createRange();
                  range.selectNodeContents(part);
                  const lines = range.getClientRects().length;
                  return lines === 1 && part.scrollWidth <= part.clientWidth + 1 ? [] :
                    [{selector, lines, available:part.clientWidth, required:part.scrollWidth}];
                });
                const valid = innerWidth === width && details.open && !region.hidden && focused && !broken.length &&
                  label.getClientRects().length === 1 && (region.scrollHeight > region.clientHeight + 1) === full &&
                  rows.length === expected && rows[0].cells[4].textContent === '0' &&
                  wide.cells[1].textContent === '9,007,199,254,740,991' &&
                  wide.cells[4].getAttribute('aria-label') === 'Not reported' &&
                  rows[expected - 1].cells[0].textContent === 'Non-QoS' &&
                  display === (layout === 'desktop' ? 'table-row' : 'grid') &&
                  count.getClientRects().length === 1 && !clipped.length;
                done(valid ? null : {display, focused, broken, rows:rows.length, available:region.clientWidth,
                  lines:count.getClientRects().length, labelLines:label.getClientRects().length,
                  scroll:region.scrollHeight - region.clientHeight, overflow:clipped.map(node => node.tagName)});
              }));
            """,
                "args": [width, name],
            },
        )
        if result is not None:
            raise AssertionError(f"Traffic by ID at {width}px: {result}")
        check_traffic_label(root, session, post)
        press_key(post, "\ue004")  # Tab into the counts region.
        if name == "split":
            if not post(
                "/execute/sync",
                {
                    "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const table = root.getElementById('tid-table');
              const row = root.getElementById('tid-rows').rows[6];
              const heading = row.cells[0];
              const top = table.getBoundingClientRect().top + table.clientTop;
              table.scrollTop += row.getBoundingClientRect().top - top + heading.offsetHeight + 4;
              const box = heading.getBoundingClientRect();
              const pinned = Math.abs(box.top - top) <= 1 && row.getBoundingClientRect().top < top &&
                box.bottom < row.getBoundingClientRect().bottom && heading.textContent === 'ID 6';
              table.scrollTop = 0;
              return pinned;
            """,
                    "args": [],
                },
            ):
                raise AssertionError("Traffic ID scrolled away from its counts")
            press_key(post, "\ue010")  # End must reach the non-QoS group.
        if not post(
            "/execute/async",
            {
                "script": """
              const [full, done] = arguments;
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const region = root.getElementById('tid-table');
              let frames = 60;
              function check() {
                if (root.activeElement !== region) return done(false);
                if (!full || region.scrollTop + region.clientHeight >= region.scrollHeight - 1) return done(true);
                if (!--frames) return done(false);
                requestAnimationFrame(check);
              }
              requestAnimationFrame(check);
            """,
                "args": [name == "split"],
            },
        ):
            raise AssertionError(f"Traffic counts unreachable by keyboard at {width}px")
        save_capture(
            output / f"wifi-tids-{name}.png", screenshot(root, session, width, 1080)
        )
        press_key(post, "\ue00c")
        if not post(
            "/execute/sync",
            {
                "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const details = root.getElementById('wifi-tids');
              const summary = details.querySelector('summary');
              return !details.open && root.activeElement === summary && summary.matches(':focus-visible') &&
                !root.getElementById('tid-rows').childElementCount && !root.getElementById('tid-stamp').textContent;
            """,
                "args": [],
            },
        ):
            raise AssertionError(f"Escape lost the traffic disclosure at {width}px")
        if name == "phone":
            check_traffic_picker(root, session, post, output)
    print(
        "PASS: Traffic by ID kept zeroes, missing counts, sticky IDs and keyboard return"
    )


def check_traffic_picker(root, session, post, output):
    """Same radio number on the host and a relay, then a replacement."""
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], scenario = {tids:true, dual:true, revision:3};
const root = loadFixture('link-traffic', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
window.trafficPicker = {root, get, scenario};
requestAnimationFrame(() => {
  get('tab-sources').click();
  const summary = get('wifi-tids').querySelector('summary');
  summary.focus();
  done(root.activeElement === summary);
});
""",
            "args": [],
        },
    ):
        raise AssertionError("Traffic chooser unavailable")
    press_key(post, "\ue007")
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], {get} = window.trafficPicker;
requestAnimationFrame(() => requestAnimationFrame(() => {
  done(get('tid-select').options.length === 3 && get('tid-table').hidden && get('tid-note').hidden);
}));
""",
            "args": [],
        },
    ):
        raise AssertionError("Traffic chose a host automatically")
    press_key(post, "\ue004")
    press_key(post, "\ue010")
    if not post(
        "/execute/sync",
        {
            "script": """
const {get, root} = window.trafficPicker;
const details = get('wifi-tids'), picker = get('tid-select');
details.scrollIntoView({block:'center',behavior:'instant'});
const box = get('tid-value').getBoundingClientRect();
return root.activeElement === picker && picker.matches(':focus-visible') &&
  picker.value === 'studio-upstairs/radio-3/3' && get('tid-link').textContent === 'radio-3 · Relay studio-upstairs' &&
  get('tid-value').textContent === get('tid-link').textContent &&
  getComputedStyle(get('tid-link')).clipPath !== 'none' && get('tid-link').offsetWidth <= 1 &&
  get('tid-time').getBoundingClientRect().top >= box.bottom &&
  get('tid-rows').rows[0].cells[4].textContent === '0' && !get('tid-note').hidden &&
  box.height >= 44 && box.left >= 0 && box.right <= innerWidth &&
  box.top > document.querySelector('.fixture').getBoundingClientRect().bottom && box.bottom <= innerHeight &&
  get('tid-value').scrollWidth <= get('tid-value').clientWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError("Traffic picker clipped or opened the wrong radio")
    check_traffic_label(root, session, post)
    save_capture(
        output / "wifi-tids-picker-phone.png", screenshot(root, session, 320, 1080)
    )
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[0], {get, root, scenario} = window.trafficPicker;
delete window.trafficPicker;
scenario.revision++;
get('refresh').click();
requestAnimationFrame(() => requestAnimationFrame(() => {
  done(!get('wifi-tids').open && !get('tid-stamp').textContent && !get('tid-rows').childElementCount &&
    !get('tid-select').options.length && root.activeElement === get('wifi-link-table'));
}));
""",
            "args": [],
        },
    ):
        raise AssertionError("Traffic followed a replaced radio or lost keyboard focus")
    print(
        "PASS: Traffic picker separated matching radios and kept the accessible table name at 320px"
    )


def check_view_list(root, session, post, output):
    """Reach a hidden view directly, then resize while a shortcut has focus."""
    post(
        "/goog/cdp/execute",
        {
            "cmd": "Emulation.setDeviceMetricsOverride",
            "params": {
                "width": 320,
                "height": 1080,
                "deviceScaleFactor": 1,
                "mobile": True,
            },
        },
    )
    setup = """
      const panel = document.querySelector('spectrum-observatory-panel'), root = panel.shadowRoot;
      const get = id => root.getElementById(id);
      const toggle = get('views-all'), list = get('view-list');
      const current = () => get('workspaces').querySelector('[aria-selected="true"]');
      const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    """

    def check(script, message):
        if not post("/execute/sync", {"script": setup + script, "args": []}):
            raise AssertionError(message)

    post(
        "/execute/async",
        {
            "script": """
              document.documentElement.style.fontSize = '125%';
              loadFixture('activity', true);
            """
            + setup
            + """
              get('menu').style.width = '44px';
              frame().then(() => {
                window.scrollTo(0, 0);
                toggle.focus({preventScroll:true});
                arguments[0](true);
              });
            """,
            "args": [],
        },
    )
    press_key(post, "\ue007")
    press_key(post, "\ue004")
    check(
        """
        const choices = [...list.children], box = toggle.getBoundingClientRect();
        return root.activeElement === choices[0] && choices.length === 5 &&
          choices[1].value === 'sources' && choices[2].querySelector('small').textContent === 'Try a sample chart' &&
          choices[4].querySelector('small').textContent === 'No recent power events' &&
          box.width >= 44 && box.height >= 44 && box.right <= innerWidth &&
          toggle.getAttribute('aria-expanded') === 'true' &&
          list.querySelector('[aria-current="page"]') === choices[0] &&
          list.getBoundingClientRect().bottom <= get('strip').getBoundingClientRect().top + 1 &&
          choices.every((button, i) => {
            const tab = get('workspaces').children[i];
            const text = button.querySelector('span').getBoundingClientRect();
            const hint = button.querySelector('small').getBoundingClientRect();
            return button.value === tab.dataset.page && button.offsetHeight >= 44 &&
              button.scrollWidth <= button.clientWidth + 1 && text.bottom <= hint.top &&
              text.height > 0 && hint.height > 0 && hint.bottom < innerHeight;
          });
        """,
        "All views did not fit or follow the tabs at 320px with 125% text",
    )
    save_capture(output / "all-views-phone.png", screenshot(root, session, 320, 1080))
    press_key(post, "\ue00c")
    check(
        """
        return root.activeElement === toggle && list.hidden &&
          toggle.getAttribute('aria-expanded') === 'false' && current() === get('tab-overview');
        """,
        "Escape failed to return from All views",
    )
    press_key(post, "\ue00d")
    for _ in range(2):
        press_key(post, "\ue004")
    press_key(post, "\ue007")
    check(
        """
        const box = current().getBoundingClientRect(), rail = get('view-scroll').getBoundingClientRect();
        return list.hidden && root.activeElement === get('tab-sources') &&
          current() === root.activeElement && !get('page-sources').hidden &&
          box.left >= rail.left - 1 && box.right <= rail.right + 1;
        """,
        "Choosing Sources did not reveal its tab and move focus",
    )
    press_key(post, "\ue014")  # Right to Spectrum, still reading Sources.
    check(
        """
        const target = get('tab-spectrum'), box = target.getBoundingClientRect();
        const rail = get('view-scroll').getBoundingClientRect();
        return root.activeElement === target && current() === get('tab-sources') &&
          !get('page-sources').hidden && get('page-spectrum').hidden &&
          target.matches(':focus-visible') && getComputedStyle(target).outlineWidth === '2px' &&
          target.getAttribute('aria-describedby') === 'view-help' &&
          box.left >= rail.left - 1 && box.right <= rail.right + 1;
        """,
        "Focused Spectrum was clipped or replaced Sources before activation",
    )
    press_key(post, "\ue00c")  # Escape to the active tab.
    check(
        "return root.activeElement === get('tab-sources') && current() === root.activeElement;",
        "Escape failed to return to the open view",
    )
    press_key(post, "\ue011")  # Home to Overview, before the active tab.
    press_key(post, "\ue004")  # Leave the tab list without activating anything.
    check(
        "return root.activeElement === get('views-next') && current() === get('tab-sources');",
        "Tab stopped twice in the tab list or switched views",
    )
    press_key(post, "\ue004", shift=True)
    check(
        "return root.activeElement === get('tab-sources');",
        "Shift+Tab did not return to the selected tab",
    )
    press_key(post, "\ue014")
    press_key(post, "\ue007")
    check(
        "return current() === get('tab-spectrum') && !get('page-spectrum').hidden;",
        "Enter did not open the focused tab",
    )
    press_key(post, "\ue012")
    press_key(post, "\ue00d")
    check(
        "return current() === get('tab-sources') && !get('page-sources').hidden;",
        "Space did not open the focused tab",
    )
    if not post(
        "/execute/async",
        {
            "script": setup
            + """
              const done = arguments[0];
              (async () => {
                document.documentElement.style.fontSize = '200%';
                await frame();
                toggle.click();
                list.lastElementChild.focus();
                await frame();
                if (list.scrollWidth > list.clientWidth + 1 ||
                    list.querySelector('[aria-current="page"]')?.value !== 'sources' ||
                    root.activeElement !== list.lastElementChild) return done(false);
                document.documentElement.style.removeProperty('font-size');
                panel.style.width = '600px';
                await frame();
                done(toggle.hidden && list.hidden && root.activeElement === get('tab-sources'));
              })().catch(() => done(false));
            """,
            "args": [],
        },
    ):
        raise AssertionError("All views overflow at 200% or lost focus on resize")
    print("PASS: All views keyboard selection, Escape and focus after resize")


def check_tab_resize(root, session, post, output):
    """Expand a narrow panel while focus is on a control about to disappear."""
    post(
        "/goog/cdp/execute",
        {
            "cmd": "Emulation.setDeviceMetricsOverride",
            "params": {
                "width": 600,
                "height": 960,
                "deviceScaleFactor": 1,
                "mobile": False,
            },
        },
    )
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[0], html = document.documentElement;
      const panel = loadFixture('activity', false);
      const root = panel.shadowRoot;
      const get = id => root.getElementById(id);
      const tabs = [...get('workspaces').children];
      const labels = tabs.map(tab => tab.textContent.trim());
      const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      async function resize() {
        await document.fonts.ready;
        html.style.fontSize = '200%';
        panel.style.width = '320px';
        await frame();
        for (const tab of tabs) {
          tab.click();
          await frame();
          const rail = get('view-scroll').getBoundingClientRect();
          const box = tab.getBoundingClientRect();
          if (box.left < rail.left - 1 || box.right > rail.right + 1 ||
              tab.scrollWidth > tab.clientWidth + 1 || tab.scrollHeight > tab.clientHeight + 1 ||
              parseFloat(getComputedStyle(tab).fontSize) < 28 || !tab.innerText.trim())
            return 'Clipped or reduced tab at 200%: ' + tab.id;
        }
        get('tab-sources').click();
        get('source-nav-toggle').click();
        await frame();
        const arrow = get('views-back');
        arrow.focus();
        if (root.activeElement !== arrow || arrow.getAttribute('aria-disabled') !== 'false')
          return 'Back arrow unavailable';
        html.style.fontSize = '100%';
        panel.style.width = '600px';
        await frame();
        if (root.activeElement !== get('tab-sources') || !arrow.hidden || !get('views-next').hidden)
          return 'Focus lost or arrows remained at 600px';
        const rail = get('view-scroll').getBoundingClientRect();
        for (const [i, tab] of tabs.entries()) {
          const box = tab.getBoundingClientRect();
          if (box.height < 44 || box.left < rail.left - 1 || box.right > rail.right + 1 ||
              tab.innerText.trim() !== labels[i] || tab.scrollWidth > tab.clientWidth + 1 ||
              tab.scrollHeight > tab.clientHeight + 1)
            return 'Missing or clipped label at 600px: ' + tab.id;
        }
        window.scrollTo(0, 0);
        return 'ok';
      }
      resize().then(done, error => done(String(error)));
    """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(result)
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      return !root.getElementById('source-sections').hidden &&
        root.activeElement === root.getElementById('tab-sources') &&
        getComputedStyle(root.getElementById('tab-sources').querySelector('svg')).display === 'none';
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Reselecting the compact tab lost the section list or focus"
        )
    save_capture(
        output / "workspace-tabs-compact.png", screenshot(root, session, 600, 960)
    )
    press_key(post, "\ue014")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[0], panel = document.querySelector('spectrum-observatory-panel');
      const root = panel.shadowRoot, get = id => root.getElementById(id);
      const focused = get('tab-spectrum'), selected = get('tab-sources');
      const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const intact = () => {
        const rail = get('view-scroll').getBoundingClientRect(), box = focused.getBoundingClientRect();
        return root.activeElement === focused && focused.tabIndex === 0 && selected.tabIndex === -1 &&
          selected.getAttribute('aria-selected') === 'true' && !get('source-sections').hidden &&
          box.left >= rail.left - 1 && box.right <= rail.right + 1 && focused.scrollWidth <= focused.clientWidth + 1;
      };
      (async () => {
        panel.style.width = '320px';
        document.documentElement.style.fontSize = '200%';
        await frame();
        if (!intact() || get('views-all').hidden) return done(false);
        document.documentElement.style.fontSize = '100%';
        panel.style.width = '600px';
        await frame();
        done(intact() && get('views-all').hidden &&
          getComputedStyle(focused).outlineColor !== getComputedStyle(selected).borderBottomColor);
      })().catch(() => done(false));
    """,
            "args": [],
        },
    ):
        raise AssertionError("Resizing lost the focused tab or activated it")
    save_capture(
        output / "workspace-tabs-focus.png", screenshot(root, session, 600, 960)
    )
    press_key(post, "\ue00c")
    post(
        "/execute/sync",
        {
            "script": "document.documentElement.style.removeProperty('font-size');",
            "args": [],
        },
    )
    print("PASS: tab labels at 200%, arrow focus recovery and five full names at 600px")


def check_source_navigation(root, session, post, output):
    """Use real keyboard events in a narrow, enlarged workspace."""
    post(
        "/goog/cdp/execute",
        {
            "cmd": "Emulation.setDeviceMetricsOverride",
            "params": {
                "width": 320,
                "height": 1080,
                "deviceScaleFactor": 1,
                "mobile": True,
            },
        },
    )
    prior = post(
        "/execute/async",
        {
            "script": """
        const done = arguments[0], html = document.documentElement;
        const prior = html.style.fontSize;
        html.style.fontSize = '125%';
        const panel = loadFixture('activity', false);
        const get = id => panel.shadowRoot.getElementById(id);
        requestAnimationFrame(() => {
          get('tab-sources').click();
          requestAnimationFrame(() => {
            window.scrollTo(0, 0);
            get('source-nav-toggle').focus({preventScroll:true});
            done(prior);
          });
        });
    """,
            "args": [],
        },
    )

    def check(script):
        result = post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.getElementById(id);
          const list = get('source-sections');
          const buttons = [...list.querySelectorAll('button:not([hidden])')];
        """
                + script,
                "args": [],
            },
        )
        if result is not True:
            raise AssertionError(("Radio section navigation", result))

    press_key(post, "\ue007")
    press_key(post, "\ue004")
    check("""
        return !list.hidden && buttons.length >= 3 && root.activeElement === buttons[0] &&
          buttons.every(button => {
            const box = button.getBoundingClientRect();
            const target = get(button.getAttribute('aria-controls'));
            return box.left >= 0 && box.right <= innerWidth && box.height >= 44 &&
              box.bottom <= innerHeight && button.scrollWidth <= button.clientWidth + 1 &&
              !target.closest('[hidden]') && target.textContent === button.textContent;
          });
    """)
    save_capture(
        output / "source-sections-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue00c")
    check("return list.hidden && root.activeElement === get('source-nav-toggle');")
    press_key(post, "\ue007")
    check("""buttons.find(b => b.getAttribute('aria-controls') === 'ble-title').focus();
             return root.activeElement.parentElement === list;""")
    press_key(post, "\ue007")
    check("""
        const heading = get('ble-title'), box = heading.getBoundingClientRect();
        return list.hidden && root.activeElement === heading && box.top >= 24 && box.bottom <= innerHeight;
    """)
    press_key(post, "\ue004")
    check("""
        const back = root.activeElement, title = get('ble-title').getBoundingClientRect();
        const box = back.getBoundingClientRect();
        const style = getComputedStyle(back);
        const ring = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset);
        return back === get('ble-title').nextElementSibling && back.textContent === 'Sections' &&
          box.top >= 24 && box.bottom <= innerHeight && box.height >= 44 && ring > 0 &&
          (box.left - ring > title.right || box.top - ring > title.bottom) &&
          box.bottom + ring < get('ble-status').getBoundingClientRect().top;
    """)
    save_capture(
        output / "bluetooth-return-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    check("""
        const item = root.activeElement, box = item.getBoundingClientRect();
        return !list.hidden && item.parentElement === list &&
          item.getAttribute('aria-controls') === 'ble-title' &&
          box.top >= 24 && box.bottom <= innerHeight;
    """)
    save_capture(
        output / "sections-restored-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    press_key(post, "\ue00c")
    check("""
        return !list.hidden && root.activeElement.getAttribute('aria-controls') === 'ble-title';
    """)
    check("""
        get('tab-overview').click();
        get('ble-count-link').focus();
        return root.activeElement === get('ble-count-link');
    """)
    press_key(post, "\ue007")
    check("""
        return root.activeElement === get('ble-title') &&
          get('ble-title').nextElementSibling.textContent === 'Overview';
    """)
    press_key(post, "\ue00c")
    check("""
        const box = get('ble-count-link').getBoundingClientRect();
        return root.activeElement === get('ble-count-link') && !get('page-overview').hidden &&
          box.top >= 24 && box.bottom <= innerHeight;
    """)
    save_capture(
        output / "overview-restored-phone.png", screenshot(root, session, 320, 1080)
    )
    post(
        "/execute/sync",
        {
            "script": """
        document.documentElement.style.fontSize = arguments[0];
        document.querySelector('spectrum-observatory-panel').remove();
        window.scrollTo(0, 0);
    """,
            "args": [prior],
        },
    )
    print("PASS: Radio sources shortcuts, Escape and focus at 320px with enlarged text")


def check_adapter_help(root, session, post, output):
    """Follow a local check to Sources and back with a keyboard."""
    for width, height, name in ((1280, 800, "desktop"), (320, 568, "phone")):
        post(
            "/goog/cdp/execute",
            {
                "cmd": "Emulation.setDeviceMetricsOverride",
                "params": {
                    "width": width,
                    "height": height,
                    "deviceScaleFactor": 1,
                    "mobile": width == 320,
                },
            },
        )
        result = post(
            "/execute/async",
            {
                "script": """
              const done = arguments[0], html = document.documentElement;
              html.style.fontSize = innerWidth === 320 ? '125%' : '100%';
              window.adapterScenario = {};
              const root = loadFixture('no-interfaces', innerWidth === 320, window.adapterScenario).shadowRoot;
              const get = id => root.getElementById(id);
              window.scrollTo(0, 0);
              document.fonts.ready.then(() => requestAnimationFrame(() => requestAnimationFrame(() => {
                const rows = [...root.querySelectorAll('.roster > div')].filter(row => row.offsetHeight);
                const boxes = rows.map(row => row.getBoundingClientRect());
                const aligned = innerWidth === 320
                  ? boxes.every((box, i) => box.left === boxes[0].left && (!i || box.top >= boxes[i-1].bottom))
                  : boxes.every((box, i) => box.top === boxes[0].top && (!i || box.left >= boxes[i-1].right));
                const link = get('overview-ble-setup').querySelector('a:not([hidden])');
                done(rows.length === 4 && aligned && html.scrollWidth <= innerWidth &&
                  rows[0].contains(get('roster-wifi')) && rows[1].contains(get('roster-ble')) &&
                  !get('measurement-sheet').offsetHeight && !get('activity-sheet').offsetHeight &&
                  link?.getAttribute('href') === '/config/bluetooth/adapter-info' &&
                  link.offsetHeight >= 44 && get('source-settings').offsetHeight >= 44 &&
                  get('go-sources').textContent === get('coverage-title').textContent &&
                  (innerWidth !== 320 || parseFloat(getComputedStyle(html).fontSize) >= 20));
              })));
            """,
                "args": [],
            },
        )
        if result is not True:
            raise AssertionError(("Missing or clipped adapter guidance", width))
        save_capture(
            output / f"adapter-help-{name}.png",
            screenshot(root, session, width, height),
        )
        post(
            "/execute/sync",
            {
                "script": """
              document.querySelector('spectrum-observatory-panel').shadowRoot
                .getElementById('page-overview').focus({preventScroll: true});
            """,
                "args": [],
            },
        )
        for key, target in (
            ("\ue004", "go-sources"),
            ("\ue007", "coverage-title"),
            ("\ue004", "back"),
            ("\ue007", "go-sources"),
        ):
            press_key(post, key)
            result = post(
                "/execute/sync",
                {
                    "script": """
                  const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
                  const id = arguments[0], heading = root.getElementById('coverage-title');
                  if (id === 'back') {
                    const choices = root.querySelectorAll('#path-groups label:not([hidden])');
                    if (choices.length !== 6) return 'Missing receiver filters';
                    for (const choice of choices) {
                      const range = document.createRange();
                      range.selectNodeContents(choice.querySelector('input').nextSibling);
                      const lines = [...range.getClientRects()].filter(box => box.width);
                      const badge = choice.querySelector('span').getBoundingClientRect();
                      if (lines.length !== 1 || lines[0].right >= badge.left ||
                          choice.scrollWidth > choice.clientWidth + 1 || choice.offsetHeight < 44)
                        return 'Broken filter label: ' + choice.textContent;
                    }
                  }
                  const target = id === 'back' ? heading.nextElementSibling : root.getElementById(id);
                  const box = target.getBoundingClientRect();
                  const banner = document.querySelector('.fixture').getBoundingClientRect();
                  const style = getComputedStyle(target);
                  const outline = parseFloat(style.outlineWidth);
                  const ring = outline + parseFloat(style.outlineOffset);
                  if (target !== root.activeElement || box.top - ring < banner.bottom ||
                      box.bottom + ring > innerHeight || box.left - ring < 0 || box.right + ring > innerWidth ||
                      box.height === 0 || (id !== 'coverage-title' && (box.height < 44 || !outline)) ||
                      (id === 'back' && target.getAttribute('aria-label') !== 'Back to Overview'))
                    return {active: root.activeElement?.id, box, ring};
                  return true;
                """,
                    "args": [target],
                },
            )
            if result is not True:
                raise AssertionError(("Lost adapter help focus", width, target, result))
            if target == "back" and width == 320:
                save_capture(
                    output / "adapter-reports-phone.png",
                    screenshot(root, session, width, height),
                )
    # On a short screen the new chart can push an unchanged link out of view.
    press_key(post, "\ue004")
    result = post(
        "/execute/async",
        {
            "script": """
          const done = arguments[0];
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const link = root.querySelector('#overview-ble-setup a:not([hidden])');
          const visible = () => {
            const box = link.getBoundingClientRect();
            return root.activeElement === link && box.height >= 44 &&
              box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom + 3 &&
              box.bottom + 3 <= innerHeight;
          };
          if (root.activeElement !== link) return done('Unexpected setup link order');
          link.scrollIntoView({block: 'center', behavior: 'instant'});
          if (!visible()) return done('Bluetooth link not visible before refresh');
          window.adapterScenario.wifiReturned = true;
          root.getElementById('refresh').click();
          requestAnimationFrame(() => requestAnimationFrame(() => {
            done(visible() && root.getElementById('trend-body').offsetHeight > 0);
          }));
        """,
            "args": [],
        },
    )
    if result is not True:
        raise AssertionError(("Lost Bluetooth setup link after Wi-Fi returned", result))
    save_capture(
        output / "adapter-recovery-phone.png", screenshot(root, session, 320, 568)
    )
    post(
        "/execute/sync",
        {
            "script": """
          delete window.adapterScenario;
          document.documentElement.style.removeProperty('font-size');
          document.querySelector('spectrum-observatory-panel').remove();
          window.scrollTo(0, 0);
        """,
            "args": [],
        },
    )
    print(
        "PASS: missing interfaces, receiver reports and keyboard return at 320 and 1280px"
    )


def check_radio_reorder(post):
    """Keep the same shortcut and selected radio mounted when reports change order."""
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const scenario = {moreRadios:true};
const root = loadFixture('external', true, scenario).shadowRoot;
const get = id => root.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
(async () => {
  await frame();
  const toggle = get('radio-toggle');
  toggle.click();
  const preview = get('radio-preview');
  const button = preview.lastElementChild.querySelector('button');
  const body = get('radio-rows');
  const row = body.lastElementChild;
  const cells = [...row.cells];
  let blurs = 0;
  const blur = () => blurs++;
  button.focus();
  button.scrollIntoView({block:'center', behavior:'instant'});
  button.addEventListener('blur', blur);
  scenario.reverseReports = true;
  get('refresh').click();
  await frame();
  button.removeEventListener('blur', blur);
  if (blurs || root.activeElement !== button || !preview.firstElementChild.contains(button) ||
      !button.textContent.includes('garden-east') || button.closest('[hidden]')) return 'Shortcut moved out of focus';
  button.click();
  await frame();
  if (root.activeElement !== row || body.firstElementChild !== row) return 'Wrong report opened';
  row.addEventListener('blur', blur);
  scenario.reverseReports = false;
  get('refresh').click();
  await frame();
  const box = row.getBoundingClientRect(), table = get('radio-table').getBoundingClientRect();
  if (blurs || root.activeElement !== row || body.lastElementChild !== row ||
      row.getAttribute('aria-current') !== 'true' || !row.textContent.includes('RSSI -89 dBm') ||
      !cells.every((cell, i) => row.cells[i] === cell) ||
      box.bottom <= Math.max(24,table.top) || box.top >= Math.min(table.bottom,innerHeight))
    return {box, table, blurs, focus:root.activeElement?.id};
  return 'ok';
})().then(done).catch(error => done(String(error)));
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Radio focus during reorder at 320px. {result}")
    print("PASS: radio shortcut, cells and focus retained across reorder at 320px")


def check_report_search(root, session, post, output):
    """Keep an active search through an empty snapshot at enlarged phone size."""
    post(
        "/goog/cdp/execute",
        {
            "cmd": "Emulation.setDeviceMetricsOverride",
            "params": {
                "width": 320,
                "height": 568,
                "deviceScaleFactor": 1,
                "mobile": True,
            },
        },
    )
    post(
        "/execute/async",
        {
            "script": """
          const done = arguments[0];
          document.documentElement.style.fontSize = '125%';
          window.reportScenario = {};
          const root = loadFixture('report-search', true, window.reportScenario).shadowRoot;
          const get = id => root.getElementById(id);
          get('tab-sources').click();
          requestAnimationFrame(() => requestAnimationFrame(() => {
            get('path-groups').querySelector('[value="Spectrum"]').click();
            get('path-filter').focus();
            get('path-filter').scrollIntoView({block: 'center', behavior: 'instant'});
            done(true);
          }));
        """,
            "args": [],
        },
    )
    for key in "loft":
        press_key(post, key)
    for phase in (
        "initial",
        "empty",
        "wifi",
        "no-match",
        "returned",
        "results",
        "back",
    ):
        if phase in ("no-match", "results", "back"):
            press_key(post, "\ue00c" if phase == "back" else "\ue007")
        result = post(
            "/execute/async",
            {
                "script": """
              const [phase, done] = arguments;
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const get = id => root.getElementById(id);
              if (['empty', 'wifi', 'returned'].includes(phase)) {
                window.reportScenario.phase = phase;
                get('refresh').click();
              }
              requestAnimationFrame(() => requestAnimationFrame(() => {
                const table = get('paths-table'), input = get('path-filter');
                const status = get('path-count').textContent;
                const group = get('path-groups').querySelector(':checked');
                const matches = !['empty', 'wifi', 'no-match'].includes(phase);
                const expected = phase === 'results' ? table : input;
                const box = expected.getBoundingClientRect();
                const banner = document.querySelector('.fixture').getBoundingClientRect();
                const style = getComputedStyle(expected);
                const ring = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset);
                if (root.activeElement !== expected || !box.height || box.top - ring < banner.bottom ||
                    box.bottom + ring > innerHeight || box.left - ring < 0 || box.right + ring > innerWidth ||
                    document.documentElement.scrollWidth > innerWidth || (phase === 'results' && !ring))
                  return done({active: root.activeElement?.id, box, ring});
                if (input.value !== 'loft' || group.value !== 'Spectrum' || !group.parentElement.offsetHeight ||
                    group.parentElement.scrollWidth > group.parentElement.clientWidth + 1 ||
                    group.parentElement.querySelector('span').textContent !== (matches ? '100' : '0') ||
                    table.hidden === matches || (matches && status !== '100 of 101 entries') ||
                    (phase === 'empty' && status !== 'No entries yet. New matches will appear here.') ||
                    (['wifi', 'no-match'].includes(phase) && status !== 'No results. Try a different search.'))
                  return done({query: input.value, group: group.value, status});
                if (phase === 'results') {
                  const first = get('coverage-rows').querySelector('tr:not([hidden])');
                  const name = first.cells[0].getBoundingClientRect();
                  if (table.scrollTop || !first.textContent.includes('Loft 1') ||
                      name.top < box.top || name.bottom > box.bottom) return done({box, name});
                }
                done(true);
              }));
            """,
                "args": [phase],
            },
        )
        if result is not True:
            raise AssertionError(("Report search", phase, result))
        if phase in ("initial", "empty", "results", "back"):
            save_capture(
                output / f"report-{phase}-phone.png",
                screenshot(root, session, 320, 568),
            )
    post(
        "/execute/sync",
        {
            "script": """
          delete window.reportScenario;
          document.documentElement.style.removeProperty('font-size');
          document.querySelector('spectrum-observatory-panel').remove();
          window.scrollTo(0, 0);
        """,
            "args": [],
        },
    )
    print(
        "PASS: report search, empty update, return, Enter and Escape at 320px and 125%"
    )


def check_capture_motion(post):
    """Wait through a replacement transition but reject a paused one."""
    result = post(
        "/execute/async",
        {
            "script": WAIT_FOR_STILL_PANEL
            + """
const done = arguments[0];
const host = document.body.appendChild(document.createElement('div'));
const root = host.attachShadow({mode:'open'});
const target = root.appendChild(document.createElement('button'));
const fade = () => target.animate({opacity:[0,1]}, 80);
(async () => {
  const first = fade();
  let replacement;
  first.finished.then(() => { replacement = fade(); });
  if (!await waitForStillPanel(root) || replacement?.playState !== 'finished') return false;
  const paused = fade();
  paused.pause();
  return !await waitForStillPanel(root, 150) && paused.playState === 'paused';
})().finally(() => host.remove()).then(done);
""",
            "args": [],
        },
    )
    if result is not True:
        raise AssertionError(
            "Capture did not distinguish replacement and paused animations"
        )
    print(
        "PASS: capture waited through a replacement animation and rejected a paused one"
    )


def exercise(root, session, output):
    def post(route, data):
        return request(root, session + route, data)

    def check_panel_wake(name, width, height):
        result = post("/execute/async", {"script": PANEL_WAKE, "args": []})
        if result != "ok":
            raise AssertionError(result)
        save_capture(
            output / f"updating-{name}.png", screenshot(root, session, width, height)
        )
        recovered = post(
            "/execute/async",
            {
                "script": """
                const done = arguments[0];
                document.querySelector('spectrum-observatory-panel').finishFixturePoll().then(done);
                """,
                "args": [],
            },
        )
        if recovered is not True:
            raise AssertionError("A retired display timer hid the latest readings")
        print(
            f"PASS: synthetic page lifecycle and alarm expiry during a slow poll at {width}px"
        )

    post("/url", {"url": FIXTURE.as_uri()})
    if (
        request(root, session + "/title") != "Spectrum Observatory visual test"
        or request(root, session + "/url") != FIXTURE.as_uri()
    ):
        raise AssertionError("Unexpected sidebar fixture")
    if (
        post("/execute/sync", {"script": "return typeof loadFixture", "args": []})
        != "function"
    ):
        raise AssertionError("The shipped panel fixture did not load")
    check_capture_motion(post)
    check_panel_widths(post)
    check_measurements(root, session, post, output)
    check_traffic_ids(root, session, post, output)
    check_view_list(root, session, post, output)
    check_tab_resize(root, session, post, output)
    check_source_navigation(root, session, post, output)
    check_adapter_help(root, session, post, output)
    check_report_search(root, session, post, output)
    cases = (
        ("overview-desktop", "activity", False, "overview", 1360, 1150),
        ("overview-tablet", "activity", True, "overview", 960, 1200),
        ("monitoring-off-desktop", "monitoring-off", True, "overview", 1360, 900),
        ("monitoring-off-tablet", "monitoring-off", False, "overview", 960, 980),
        ("wifi-desktop", "activity", False, "sources", 1360, 1050),
        ("spectrum-desktop", "live", True, "spectrum", 1360, 1080),
        ("event-review-desktop", "review", True, "events", 1360, 1240),
        ("sensors-desktop", "sensors", False, "overview", 1360, 960),
        ("sensors-phone", "sensors", True, "overview", 390, 980),
        ("overview-phone", "activity", True, "overview", 390, 920),
        ("overview-empty-phone", "empty", False, "overview", 390, 1170),
        ("wifi-no-cache-phone", "empty", True, "sources", 390, 1870),
        ("bluetooth-phone", "activity", True, "sources", 390, 920),
    )
    marks = {
        ("overview", "activity"): ("#trend .trend-wifi", "#trend .trend-ble"),
        ("overview", "sensors"): ("#sensor-preview meter",),
        ("overview", "empty"): ("#overview-wifi-plot meter",),
        ("overview", "monitoring-off"): ("#overview-wifi-settings",),
        ("sources", "activity"): ("#wifi-channel-viz meter", "#wifi-busy-meter"),
        ("sources", "empty"): ("#wifi-band-viz meter",),
        ("spectrum", "live"): ("#trace path.current", "#waterfall path.heat"),
        ("events", "review"): (
            "#event-trace path.current",
            "#event-trace path.reference",
        ),
    }
    failures = []
    for name, mode, dark, page, width, height in cases:
        post(
            "/goog/cdp/execute",
            {
                "cmd": "Emulation.setDeviceMetricsOverride",
                "params": {
                    "width": width,
                    "height": height,
                    "deviceScaleFactor": 1,
                    "mobile": width < 700,
                },
            },
        )
        if name == "overview-desktop":
            check_panel_wake("desktop", width, height)
        if name == "wifi-desktop":
            result = post(
                "/execute/async",
                {
                    "script": MESH_GAP,
                    "args": [
                        "controller-startup",
                        "outage",
                        "Driver not ready",
                        "every 30 seconds",
                    ],
                },
            )
            if result != "ok":
                raise AssertionError(result)
            save_capture(
                output / "controller-startup-desktop.png",
                screenshot(root, session, width, height),
            )
            print(f"PASS: controller-startup shortcut at {width} CSS pixels")
            result = post("/execute/async", {"script": MESH_HISTORY, "args": []})
            if result != "ok":
                raise AssertionError(result)
            check_mesh_changes(post, width)
            check_bluetooth_history(post, width)
            check_midnight_history(post, width)
            check_receiver_warning(post, width)
            check_sensor_list(post, width)
            check_sensor_report(post, width)
            check_sensor_times(post, width)
            check_sensor_units(post, width)
            check_selected_sensors(post, width)
            check_mesh_outages(
                post,
                width,
                lambda label, width=width, height=height: save_capture(
                    output / f"{label}-desktop.png",
                    screenshot(root, session, width, height),
                ),
            )
            check_matter_channels(post, width)
            check_source_counts(post, width)
            check_signal_filter(post, width)
            check_scanner_filters(
                post,
                width,
                lambda width=width, height=height: save_capture(
                    output / "scanner-filters-desktop.png",
                    screenshot(root, session, width, height),
                ),
            )
            check_radio_return(post, width)
            check_overview_shortcut(post, width)
            check_radio_swap(post, width)
            check_radio_swap(post, width, retune=True)
            check_adapter_press(post, width)
            check_link_navigation(post, width)
            check_measurement_return(post, width)
            check_sensor_reload(post, width)
            check_sensor_gaps(post, width)
            check_reconnect(post, width)
            check_path_filter(post, width)
            check_peak_visibility(post, width)
            save_capture(
                output / "peak-hold-desktop.png",
                screenshot(root, session, width, height),
            )
            check_account_change(post, width)
            check_wifi_focus(post, width)
            check_activity_cursor(post, width)
            check_activity_lines(post, width)
            check_activity_lines(
                post,
                width,
                lambda label: save_capture(
                    output / f"{label}-desktop.png",
                    screenshot(root, session, 1360, 1050),
                ),
                coverage=True,
            )
        result = post(
            "/execute/async",
            {"script": CHECK, "args": [mode, dark, page, width, height, width < 700]},
        )
        if result != {"view": page, "mode": mode, "width": width}:
            raise AssertionError((name, result))
        if name == "overview-empty-phone":
            check_missing_measurements(post, width)
        if mode == "monitoring-off":
            check_setup_spacing(post, width)
        selectors = marks.get((page, mode), ())
        if page == "overview" and mode == "activity" and width >= 700:
            selectors += ("#overview-wifi-plot meter",)
        if page == "sources" and mode == "activity":
            bluetooth = ("#ble-signal .ble-typical", "#ble-signal .ble-strongest")
            selectors = bluetooth if width < 700 else selectors + bluetooth
        if not selectors:
            raise AssertionError(f"{name} lacks a paint check")
        failed = []
        for selector in selectors:
            # Prime this selector before measuring it. Otherwise its first
            # masked frame follows a full-page paint or a different graph's
            # repaint, while its second follows this graph's restoration.
            # Validate all three cycles; measure both states of the last two.
            frames = []
            bounds = None
            for cycle in range(3):
                masked = post(
                    "/execute/async", {"script": TOGGLE_MARKS, "args": [selector, True]}
                )
                try:
                    if not masked["boxes"] or not masked["correct"]:
                        raise AssertionError(f"{name}: could not mask {selector}")
                    if bounds is None:
                        bounds = masked["boxes"]
                    if bounds != masked["boxes"]:
                        raise AssertionError(
                            f"{name}: moved during masking: {selector}"
                        )
                    if cycle:
                        frames.append(screenshot(root, session, width, height))
                finally:
                    restored = post(
                        "/execute/async",
                        {"script": TOGGLE_MARKS, "args": [selector, False]},
                    )
                if restored["boxes"] != bounds or not restored["correct"]:
                    raise AssertionError(f"{name}: could not restore {selector}")
                if cycle:
                    raw = screenshot(root, session, width, height)
                    frames.append(raw)
            for i, state in enumerate(("masked", "visible")):
                images = [
                    base64.b64encode(frame).decode("ascii")
                    for frame in frames[i : i + 3]
                ]
                result = post(
                    "/execute/async",
                    {"script": COMPARE, "args": [images, width, height, bounds]},
                )
                print(f"Paint: {name} {selector} {state} {result}", flush=True)
                if result.get("changed", 0) < 32 or result["unstable"]:
                    failed.append(f"{selector} ({state})")
        if failed:
            failures.append((name, failed))
        else:
            save_capture(output / f"{name}.png", raw)
            print(f"PASS: {name} at {width}×{height}", flush=True)
        if name == "event-review-desktop":
            check_event_pick(post, width)
            press_key(post, "\ue00c")  # Escape
            if not post(
                "/execute/sync",
                {
                    "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.activeElement === root.querySelector('.prepare-evidence') &&
  root.getElementById('context-review').hidden && !root.getElementById('evidence-save').hasAttribute('href');
""",
                    "args": [],
                },
            ):
                raise AssertionError(
                    "Escape did not close the event review and restore focus"
                )
            check_event_pages(root, session, post, output, width, height)
        if name == "spectrum-desktop":
            check_spectrum_picks(post, width)
            check_live_marker(post, width, output, root, session)
            result = post("/execute/async", {"script": SURVEY, "args": [width]})
            if result != "ok":
                raise AssertionError(result)
            check_survey_picks(post, width)
            check_survey_refresh(post, width)
            request(root, session + "/actions", method="DELETE")
            if not post(
                "/execute/async",
                {
                    "script": """
              const done = arguments[arguments.length - 1];
              const root = loadFixture('empty', false).shadowRoot;
              const get = id => root.getElementById(id);
              const box = id => get(id).getBoundingClientRect();
              requestAnimationFrame(() => {
                get('tab-spectrum').click();
                requestAnimationFrame(() => {
                  get('example-toggle').click();
                  get('rf-setup').open = true;
                  window.scrollTo({top:0, behavior:'instant'});
                  const action = box('rf-sources'), toggle = box('example-toggle');
                  const chart = box('example-spectrum'), setup = box('rf-setup');
                  done(action.height >= 44 && action.left > box('rf-empty').right &&
                    Math.abs(action.top - toggle.top) < 1 && chart.top > toggle.bottom &&
                    chart.height > 200 && setup.top > chart.bottom && setup.bottom <= innerHeight &&
                    Math.abs(toggle.right - chart.right) < 1 && Math.abs(setup.left - chart.left) < 1);
                });
              });
            """,
                    "args": [],
                },
            ):
                raise AssertionError(
                    "Desktop sample actions, chart or setup misaligned"
                )
            save_capture(
                output / "sample-desktop.png", screenshot(root, session, width, height)
            )
        if mode == "sensors":
            result = post(
                "/execute/sync",
                {
                    "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              root.getElementById('go-sources').click();
              const row = root.querySelector('[data-current-signal]');
              const box = row.getBoundingClientRect();
              return root.activeElement.id === 'paths-table' && !root.getElementById('page-sources').hidden &&
                row.textContent.includes('-62 dBm') && box.bottom > 0 && box.top < innerHeight;
            """,
                    "args": [],
                },
            )
            if result is not True:
                raise AssertionError(
                    "Sensor shortcut did not focus the reported measurement"
                )
    if failures:
        raise AssertionError(f"Missing or unstable chart pixels: {failures}")

    # Keep the original seven paint cases intact. Check text and keyboard
    # behavior separately at the phone viewport with reduced motion.
    post(
        "/goog/cdp/execute",
        {
            "cmd": "Emulation.setEmulatedMedia",
            "params": {
                "features": [{"name": "prefers-reduced-motion", "value": "reduce"}]
            },
        },
    )
    result = post("/execute/async", {"script": ACCESSIBILITY, "args": []})
    if result != {"tabs": 5}:
        raise AssertionError(result)
    save_capture(
        output / "coverage-large-text-phone.png",
        screenshot(root, session, width, height),
    )
    print(
        "PASS: keyboard navigation and partial coverage at 125% root text with reduced motion"
    )

    result = post("/execute/async", {"script": MESH_HISTORY, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "mesh-large-text-phone.png", screenshot(root, session, width, height)
    )
    print("PASS: mesh availability with 40 checks on phone at 125% root text")
    press_key(post, "\ue004")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const output = root.getElementById('mesh-readout');
          const clock = output.querySelector('bdi'), position = output.querySelector('.position');
          const range = document.createRange();
          range.selectNodeContents(clock);
          if (range.getClientRects().length !== 1 || !clock.textContent.includes('AM')) return false;
          range.selectNodeContents(position);
          return position.textContent === 'Check 33 of 40' && range.getClientRects().length === 1 &&
            output.scrollWidth <= output.clientWidth + 1 && root.activeElement.id === 'mesh-cursor';
        """,
            "args": [],
        },
    ):
        raise AssertionError("Enlarged mesh time or check number split across lines")
    save_capture(
        output / "mesh-change-phone.png", screenshot(root, session, width, height)
    )

    def phone_height(height):
        post(
            "/goog/cdp/execute",
            {
                "cmd": "Emulation.setDeviceMetricsOverride",
                "params": {
                    "width": 320,
                    "height": height,
                    "deviceScaleFactor": 1,
                    "mobile": True,
                },
            },
        )

    phone_height(1080)
    check_panel_wake("phone", 320, 1080)
    result = post("/execute/async", {"script": BLE_RESET, "args": ["pause"]})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "bluetooth-activity-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    result = post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const table = root.querySelector('#paths-table');
          const paused = table.querySelector('[data-scanner-stopped]');
          if (root.activeElement !== table || !paused?.textContent.includes('BLE scanner 2') ||
              !paused.textContent.includes('Paused while connecting') ||
              paused.hasAttribute('data-scanner-signal')) return false;
          const box = paused.querySelector('.scanner-details').getBoundingClientRect();
          const clip = table.getBoundingClientRect();
          return box.top >= Math.max(clip.top, 40) - 1 && box.bottom <= Math.min(clip.bottom, innerHeight) + 1 &&
            table.scrollWidth <= table.clientWidth + 1;
        """,
            "args": [],
        },
    )
    if result is not True:
        raise AssertionError("Scanner activity did not reveal the connection pause")
    print("PASS: scanner pause shortcut and Enter navigation at 320 CSS pixels")
    result = post("/execute/async", {"script": BLE_RESET, "args": ["scanner"]})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "bluetooth-modes-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: requested and current Bluetooth modes at 320 CSS pixels")
    result = post("/execute/async", {"script": BLE_RESET, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "bluetooth-reset-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: shorter Bluetooth observation window at 320 CSS pixels")
    if not post(
        "/execute/async",
        {
            "script": """
            const next = arguments[arguments.length - 1];
            const root = loadFixture('ble-no-strength', true).shadowRoot;
            const get = id => root.getElementById(id);
            get('tab-sources').click();
            requestAnimationFrame(() => {
              const link = get('ble-tx-link');
              const note = get('ble-signal-coverage');
              link.focus();
              link.scrollIntoView({block:'center', behavior:'instant'});
              requestAnimationFrame(() => next(
                get('ble-count').textContent === '1' && !note.hidden &&
                note.textContent.includes('No signal reading for this address') &&
                !get('ble-tx-summary').hidden && get('ble-tx-value').textContent.startsWith('-8') &&
                get('ble-tx-note').textContent.includes('older than the report') &&
                get('ble-tx-summary').scrollWidth <= get('ble-tx-summary').clientWidth + 1 &&
                note.scrollWidth <= note.clientWidth + 1 &&
                get('ble-median').parentElement.hidden && get('ble-peak').parentElement.hidden &&
                get('ble-history').hidden && get('ble-history-note').hidden &&
                root.activeElement === link && document.documentElement.scrollWidth <= innerWidth + 1));
            });
            """,
            "args": [],
        },
    ):
        raise AssertionError("Bluetooth count or TX power lost without RSSI")
    save_capture(
        output / "bluetooth-no-strength-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Bluetooth without RSSI kept TX power and a single explanation")
    if not post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = loadFixture('ble-unmatched', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        const link = get('ble-count-link');
        link.focus();
        const summary = get('ble-unmatched-summary');
        next(root.activeElement === link && summary.textContent === 'No matching scanner for 2 reports' &&
          summary.clientWidth > 0 && summary.scrollWidth <= summary.clientWidth + 1);
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Overview lost the unmatched reports")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const list = get('ble-unmatched'), box = list.getBoundingClientRect();
      return root.activeElement === get('ble-title') && !list.hidden &&
        get('ble-unmatched-count').textContent === '2 of 5' &&
        get('ble-unmatched-note').textContent.includes('1 included signal strength') &&
        get('ble-signal-coverage').textContent.includes('4 of 5 addresses') &&
        get('ble-signal-gap-link').hidden && box.top >= 40 && box.bottom <= innerHeight &&
        document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Unmatched Bluetooth reports obscured the selected minute")
    save_capture(
        output / "bluetooth-unmatched-minute-phone.png",
        screenshot(root, session, 320, 1080),
    )
    print("PASS: unmatched Bluetooth reports from Overview at 320px")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('link-overview', true).shadowRoot;
      const get = id => root.getElementById(id);
      document.fonts.ready.then(() => requestAnimationFrame(() => {
        window.scrollTo({top:0, behavior:'instant'});
        const panel = get('link-preview');
        const action = get('go-sources');
        action.focus({preventScroll:true});
        const fields = [...panel.querySelectorAll('dl > div')].map(node => node.textContent);
        done(root.activeElement === action && action.textContent === 'View Wi-Fi link' &&
          get('trend-title').textContent === 'Wi-Fi link' && panel.dataset.primary === 'true' &&
          panel.querySelector('p')?.textContent === 'Relay studio-upstairs · radio-3' &&
          panel.querySelector('strong')?.textContent === 'Over 20 s' &&
          fields.join('|') === 'Frames received 52|Failed frame checks 0|Beacons received 196|Beacon loss events 1|Receive airtime 12.5 ms|Retries 2|Failed transmissions 0' &&
          get('measure-signal').textContent === 'No report' && get('measure-power').textContent === 'No report' &&
          get('trend-empty-title').hidden && get('trend-empty-detail').getBoundingClientRect().bottom < innerHeight &&
          document.documentElement.scrollWidth <= innerWidth + 1 &&
          [action, panel, ...panel.querySelectorAll('dt,dd')].every(node =>
            node.clientWidth > 0 && node.scrollWidth <= node.clientWidth + 1));
      }));
    """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi link preview clipped or mixed sources and totals")
    save_capture(
        output / "wifi-link-overview-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      requestAnimationFrame(() => {
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const table = root.getElementById('wifi-link-table');
        const row = table.querySelector('[data-link-detail]');
        const source = row.cells[0].getBoundingClientRect();
        const bounds = table.getBoundingClientRect();
        done(root.activeElement === table && row.textContent.includes('Relay studio-upstairsradio-3') &&
          source.top >= Math.max(25, bounds.top) - 1 && source.bottom <= Math.min(innerHeight, bounds.bottom) &&
          table.scrollWidth <= table.clientWidth + 1);
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Wi-Fi shortcut missed a relay with a matching local alias"
        )
    print("PASS: Wi-Fi overview opened the matching relay by keyboard without RSSI")
    panel_script = """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
    """

    def check_panel(script, *, asynchronous=False):
        route = "/execute/async" if asynchronous else "/execute/sync"
        return post(route, {"script": panel_script + script, "args": []})

    def check_link(script, *, asynchronous=False):
        link_script = """
      const select = get('wifi-link-select');
      const table = get('wifi-link-table');
      const back = get('wifi-link-return');
      const rows = get('wifi-link-rows');
    """
        return check_panel(link_script + script, asynchronous=asynchronous)

    if not check_link("""
      select.focus();
      return select.options.length === 6 && root.activeElement === select && !select.value;
    """):
        raise AssertionError("Wi-Fi link picker did not list all five connections")
    for _ in range(3):
        press_key(post, "\ue015")
    if not check_link("""
      if (root.activeElement !== select || select.value !== '/radio-3' || rows.children.length !== 1 ||
          !rows.textContent.includes('Home Assistantradio-3') || !rows.textContent.includes('999 retries') ||
          get('wifi-link-result').textContent !== 'Showing 1 of 5 links.' || table.scrollTop !== 0) return false;
      get('tab-overview').click();
      get('go-sources').focus();
      return root.activeElement === get('go-sources');
    """):
        raise AssertionError("Keyboard selection mixed local and remote Wi-Fi links")
    press_key(post, "\ue007")
    if not check_link("""
      if (root.activeElement !== table || select.value !== 'studio-upstairs/radio-3' ||
          rows.children.length !== 1 || !rows.textContent.includes('Relay studio-upstairsradio-3') ||
          rows.textContent.includes('999 retries') || back.hidden ||
          back.textContent !== 'Back to radio-3 · Home Assistant') return false;
      back.focus();
      get('wifi-link-title').scrollIntoView({block:'start', behavior:'instant'});
      window.scrollBy({top:-45, behavior:'instant'});
      return root.activeElement === back && innerWidth === 320 &&
        [select, back, get('wifi-link-tools'), table].every(node => {
          const box = node.getBoundingClientRect();
          return box.left >= 0 && box.right <= innerWidth && box.top >= 24 &&
            node.clientWidth > 0 && node.scrollWidth <= node.clientWidth + 1;
        });
    """):
        raise AssertionError(
            "Wi-Fi shortcut lost the filtered link or clipped the return action"
        )
    save_capture(
        output / "wifi-link-picker-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not check_link("""
      return root.activeElement === select && select.value === '/radio-3' &&
        rows.children.length === 1 && rows.textContent.includes('Home Assistantradio-3') && back.hidden;
    """):
        raise AssertionError("Wi-Fi link return failed to restore the previous radio")
    print("PASS: Wi-Fi link picker restored a matching local alias by keyboard")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('link-compare', true).shadowRoot;
      document.fonts.ready.then(() => requestAnimationFrame(() => {
        root.getElementById('tab-sources').click();
        const toggle = root.getElementById('wifi-pair-toggle');
        toggle.focus();
        done(root.activeElement === toggle && !toggle.hidden);
      }));
            """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi comparison action was unavailable")
    press_key(post, "\ue007")
    if not check_link("""
      const toggle = get('wifi-pair-toggle');
      return root.activeElement === toggle && toggle.getAttribute('aria-expanded') === 'true' &&
        get('wifi-link-list').hidden && !get('wifi-pair').hidden &&
        get('wifi-pair-a').value === '/radio-3' && get('wifi-pair-b').value === '/radio-5';
    """):
        raise AssertionError("Wi-Fi comparison failed to open by keyboard")
    for side in ("a", "b"):
        press_key(post, "\ue004")
        if not check_link(f"return root.activeElement === get('wifi-pair-{side}');"):
            raise AssertionError(f"Tab missed Wi-Fi comparison selector {side}")
    press_key(post, "\ue010")
    if not check_link("""
      const output = get('wifi-pair-result');
      const b = get('wifi-pair-b');
      const pair = label => [...output.querySelectorAll('th[scope="row"]')].find(
        node => node.textContent === label)?.parentElement.textContent;
      get('wifi-link-title').scrollIntoView({block:'start',behavior:'instant'});
      window.scrollBy({top:-45,behavior:'instant'});
      const estimate = [...output.querySelectorAll('th')].find(cell => cell.textContent === 'Estimated throughput');
      const word = document.createRange();
      word.setStart(estimate.firstChild, 'Estimated '.length);
      word.setEnd(estimate.firstChild, estimate.textContent.length);
      return word.getClientRects().length === 1 &&
        root.activeElement === b && b.value === 'studio-upstairs/radio-3' &&
        b.options[0].disabled && get('wifi-pair-a').options[2].disabled &&
        pair('Last packet') === 'Last packet-51 dBm-65 dBm' && pair('Interval') === 'Interval20 s30 s' &&
        pair('Connected for').replaceAll(' ', ' ') === 'Connected for1 d 2 h 3 min 4 s1 min 5 s' &&
        pair('Beacon interval') === 'Beacon interval102.4 ms204.8 ms' &&
        pair('DTIM period') === 'DTIM periodEvery 3 beaconsEvery beacon' &&
        pair('Airtime weight') === 'Airtime weight25665,535' &&
        output.textContent.includes('Each adapter uses its own weights') &&
        pair('Retries') === 'Retries01' && output.querySelectorAll('caption').length === 2 &&
        innerWidth === 320 && [get('wifi-pair'), ...get('wifi-pair').querySelectorAll(
          '.link-value,th,td,table')].every(node => {
          const box = node.getBoundingClientRect();
          return box.left >= 0 && box.right <= innerWidth && node.clientWidth > 0 &&
            node.scrollWidth <= node.clientWidth + 1;
        });
    """):
        raise AssertionError("Wi-Fi link comparison clipped or mixed the two sources")
    save_capture(
        output / "wifi-link-comparison-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Wi-Fi link comparison kept hosts and intervals separate at 320px")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('link-compare-radio', true).shadowRoot;
      document.fonts.ready.then(() => requestAnimationFrame(() => {
        root.getElementById('tab-sources').click();
        root.getElementById('wifi-pair-toggle').click();
        const b = root.getElementById('wifi-pair-b');
        b.focus();
        done(root.activeElement === b);
      }));
            """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi radio details fixture failed to open")
    press_key(post, "\ue004")
    if not check_link("""
      return root.activeElement === get('wifi-pair-radio') && !get('wifi-pair-radio').checked &&
        !get('wifi-pair-result').textContent.includes('Receive guard interval');
    """):
        raise AssertionError("Wi-Fi radio detail option missed keyboard focus")
    press_key(post, "\ue00d")
    if not check_link("""
      const output = get('wifi-pair-result');
      get('wifi-link-title').scrollIntoView({block:'start',behavior:'instant'});
      window.scrollBy({top:-45,behavior:'instant'});
      return root.activeElement === get('wifi-pair-radio') && get('wifi-pair-radio').checked &&
        output.textContent.includes('Receive guard interval0.8 µs1.6 µs') &&
        output.textContent.includes('Transmit guard intervalShort3.2 µs') &&
        output.textContent.includes('Receive formatHE · MCS 2EHT · MCS 7') &&
        [...output.querySelectorAll('td,th,table')].every(node => node.scrollWidth <= node.clientWidth + 1);
    """):
        raise AssertionError(
            "Wi-Fi radio comparison mixed formats or clipped a reading"
        )
    save_capture(
        output / "wifi-link-radio-comparison-phone.png",
        screenshot(root, session, 320, 1080),
    )
    print("PASS: Wi-Fi radio details by direction and keyboard at 320px")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('link-options', true).shadowRoot;
      document.fonts.ready.then(() => requestAnimationFrame(() => {
        root.getElementById('tab-sources').click();
        const button = root.getElementById('wifi-pair-toggle');
        button.focus();
        done(root.activeElement === button);
      }));
            """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi option comparison was unavailable")
    press_key(post, "\ue007")
    if not check_link("""
      const output = get('wifi-pair-result');
      const pairs = [...output.querySelectorAll('tbody tr')].map(tr =>
        [...tr.cells].map(cell => cell.textContent).join('|'));
      get('wifi-link-title').scrollIntoView({block:'start',behavior:'instant'});
      window.scrollBy({top:-45,behavior:'instant'});
      return innerWidth === 320 && root.activeElement === get('wifi-pair-toggle') &&
        get('wifi-pair-a').value === '/radio-3' && get('wifi-pair-b').value === 'studio-upstairs/radio-3' &&
        pairs.join('/') === 'CTS protection|On|—/Short preamble|On|On/Short slot time|—|On' &&
        output.textContent.includes('option may still be on') &&
        [document.documentElement,output,...output.querySelectorAll('td,th,table,p')].every(node =>
          node.clientWidth > 0 && node.scrollWidth <= node.clientWidth + 1) &&
        output.getBoundingClientRect().bottom <= innerHeight;
    """):
        raise AssertionError("Wi-Fi options clipped or treated missing flags as off")
    save_capture(
        output / "wifi-link-options-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Wi-Fi protection and timing options compared by keyboard at 320px")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('link-cache', false).shadowRoot;
      document.fonts.ready.then(() => requestAnimationFrame(() => {
        const get = id => root.getElementById(id);
        get('tab-sources').click();
        const button = get('wifi-pair-toggle');
        button.focus();
        const rows = get('wifi-link-rows');
        done(root.activeElement === button && rows.children.length === 2 &&
          rows.querySelectorAll('[data-link-signal]').length === 1 &&
          rows.children[0].innerText.includes('Saved access point') &&
          rows.children[1].innerText.includes('Adapter score') &&
          [...rows.querySelectorAll('dt,dd')].every(cell => cell.scrollWidth <= cell.clientWidth + 1));
      }));
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Cache-only Wi-Fi report clipped or became a packet signal"
        )
    press_key(post, "\ue007")
    if not check_link("""
      const output = get('wifi-pair-result');
      const saved = output.querySelector('table:last-of-type tbody');
      const singleLine = cell => {
        const range = document.createRange();
        range.selectNodeContents(cell);
        return range.getClientRects().length === 1;
      };
      const pairs = [...output.querySelectorAll('tbody tr')].map(tr =>
        [...tr.cells].map(cell => cell.textContent).join('|'));
      get('wifi-link-title').scrollIntoView({block:'start',behavior:'instant'});
      window.scrollBy({top:-45,behavior:'instant'});
      return innerWidth === 320 && root.activeElement === get('wifi-pair-toggle') &&
        [...output.querySelectorAll('caption')].map(el => el.textContent).join('|') === 'Latest readings|Saved access point' &&
        pairs.join('/') === 'Last packet|-53 dBm|—/Entry age (s)|16.25|0.85/Signal (dBm)|-60.17|—/Score (0–100)|—|72/Chain 3 (dBm)|-62|—' &&
        saved.querySelectorAll('th[scope="row"]').length === 4 &&
        [...saved.querySelectorAll('td')].every(singleLine) &&
        output.textContent.includes('signal can be older') &&
        [document.documentElement,output,...output.querySelectorAll('td,th,table,p')].every(node =>
          node.clientWidth > 0 && node.scrollWidth <= node.clientWidth + 1) &&
        output.getBoundingClientRect().bottom <= innerHeight;
    """):
        raise AssertionError(
            "Wi-Fi comparison clipped or combined saved and station readings"
        )
    save_capture(
        output / "wifi-link-cache-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: saved Wi-Fi levels and age stayed apart from station signals at 320px")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      window.linkGroup = {next:false};
      const root = loadFixture('link-groups', true, window.linkGroup).shadowRoot;
      document.fonts.ready.then(() => requestAnimationFrame(() => {
        root.getElementById('tab-sources').click();
        root.getElementById('wifi-pair-toggle').click();
        const a = root.getElementById('wifi-pair-a');
        a.focus();
        done(root.activeElement === a && a.value === '/radio-1/101');
      }));
            """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi comparison missed the first group")
    press_key(post, "\ue004")
    if not check_link("""
      return root.activeElement === get('wifi-pair-hold') && !get('wifi-pair-hold').checked;
    """):
        raise AssertionError("Tab missed Hold Link A")
    press_key(post, "\ue00d")
    if not check_link(
        """
      const done = arguments[arguments.length - 1];
      const time = get('wifi-pair-a-time').textContent;
      window.linkGroup.next = true;
      get('refresh').click();
      requestAnimationFrame(() => requestAnimationFrame(() => {
        done(root.activeElement === get('wifi-pair-hold') && get('wifi-pair-hold').checked &&
          get('wifi-pair-a').disabled && get('wifi-pair-a-time').textContent === time &&
          time.startsWith('Held') && get('wifi-pair-status').textContent.includes('Link B isn’t in this update') &&
          !get('wifi-pair-result').childElementCount && rows.textContent.includes('radio-8'));
      }));
        """,
        asynchronous=True,
    ):
        raise AssertionError("A Wi-Fi group change displaced the held reading or focus")
    press_key(post, "\ue004")
    press_key(post, "\ue011")  # Home selects the first link in the new group.
    if not check_link("""
      const result = get('wifi-pair-result');
      get('wifi-link-title').scrollIntoView({block:'start',behavior:'instant'});
      window.scrollBy({top:-45,behavior:'instant'});
      return root.activeElement === get('wifi-pair-b') && get('wifi-pair-b').value === '/radio-5/105' &&
        result.textContent.includes('Readings at each check') && result.textContent.includes('Last packet-51 dBm-55 dBm') &&
        get('wifi-pair-a-time').textContent !== get('wifi-pair-b-time').textContent &&
        innerWidth === 320 && [get('wifi-pair'),...get('wifi-pair').querySelectorAll(
          '.link-value,#wifi-pair-controls p,th,td,table')].every(node => {
          const box = node.getBoundingClientRect();
          return box.left >= 0 && box.right <= innerWidth && node.clientWidth > 0 &&
            node.scrollWidth <= node.clientWidth + 1;
        });
    """):
        raise AssertionError(
            "Wi-Fi comparison clipped or mixed readings from two groups"
        )
    save_capture(
        output / "wifi-link-hold-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Held Wi-Fi link compared across rotating groups by keyboard")
    if not check_link("""
      const second = get('wifi-pair-b');
      if (root.activeElement !== second || !get('wifi-pair-hold').checked) return false;
      // Simulate waking from sleep between choosing B and handling the change.
      const now = Date.now;
      try {
        Date.now = () => now() + 8001;
        second.value = '/radio-6/106';
        if (second.selectedIndex < 0) return false;
        second.dispatchEvent(new Event('change', {bubbles:true}));
      } finally {
        Date.now = now;
      }
      return root.activeElement === get('tab-sources') && get('readings').hidden &&
        get('wifi-pair').hidden && !get('wifi-pair-hold').checked &&
        !get('wifi-pair-result').childElementCount && !get('wifi-pair-a-time').textContent;
    """):
        raise AssertionError("A late selection kept the held Wi-Fi comparison open")
    if not check_link(
        """
      const done = arguments[arguments.length - 1];
      get('refresh').click();
      requestAnimationFrame(() => requestAnimationFrame(() => {
        done(!get('readings').hidden && get('wifi-pair').hidden &&
          !get('wifi-pair-hold').checked && !get('wifi-pair-result').childElementCount &&
          rows.textContent.includes('radio-5') && !rows.textContent.includes('radio-1'));
      }));
        """,
        asynchronous=True,
    ):
        raise AssertionError("Wi-Fi recovery restored an expired comparison")
    print("PASS: Late Link B selection cleared the held comparison through recovery")
    if not check_link(
        """
      const done = arguments[arguments.length - 1];
      const update = async (next, elapsed) => {
        Object.assign(window.linkGroup, {next, elapsed, unversioned:true});
        get('refresh').click();
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      };
      (async () => {
        await update(false, 80);
        const toggle = get('wifi-pair-toggle'), hold = get('wifi-pair-hold');
        const first = get('wifi-pair-a'), second = get('wifi-pair-b');
        toggle.click();
        hold.focus();
        hold.click();
        await update(true, 120);
        if (!hold.checked || !first.disabled || first.value !== '/radio-1') return false;
        await update(false, 160);
        return root.activeElement === toggle && !hold.checked && !first.disabled &&
          first.value === 'changed' && first.selectedOptions[0].disabled &&
          second.value === '/radio-2/102' && !get('wifi-pair-a-time').textContent &&
          get('wifi-pair-status').textContent.includes('Link A needs a new selection') &&
          !get('wifi-pair-result').childElementCount;
      })().then(done, () => done(false));
    """,
        asynchronous=True,
    ):
        raise AssertionError(
            "A returning Wi-Fi number silently resumed a held comparison"
        )
    print("PASS: Wi-Fi comparison requested a new selection for the returning number")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      window.linkScenario = {relayName:'r'.repeat(31) + '7', revision:80};
      const root = loadFixture('link-overview', true, window.linkScenario).shadowRoot;
      document.fonts.ready.then(() => requestAnimationFrame(() => {
        root.getElementById('tab-sources').click();
        const select = root.getElementById('wifi-link-select');
        select.focus();
        done(root.activeElement === select);
      }));
    """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi link picker could not take focus")
    press_key(post, "\ue010")  # End selects the relay.
    if not check_link("""
      get('wifi-link-title').scrollIntoView({block:'start', behavior:'instant'});
      window.scrollBy({top:-45, behavior:'instant'});
      const value = get('wifi-link-value');
      const box = value.getBoundingClientRect();
      const bounds = select.getBoundingClientRect();
      const text = document.createRange();
      text.selectNodeContents(value);
      const lines = [...text.getClientRects()];
      return root.activeElement === select && innerWidth === 320 &&
        value.textContent === 'radio-3 · Relay ' + 'r'.repeat(31) + '7' &&
        value.textContent === select.selectedOptions[0].text &&
        getComputedStyle(value).outlineStyle === 'solid' && box.height >= 44 &&
        box.left >= 0 && box.right <= innerWidth && box.top >= 24 && box.bottom < innerHeight &&
        lines.length > 1 && lines.every(rect => rect.left >= box.left && rect.right <= box.right &&
          rect.top >= box.top && rect.bottom <= box.bottom) &&
        bounds.width === box.width && bounds.height === box.height &&
        root.elementFromPoint(box.left + 5, box.top + 5) === select &&
        root.elementFromPoint(box.right - 10, box.bottom - 10) === select &&
        document.documentElement.scrollWidth <= innerWidth + 1;
    """):
        raise AssertionError(
            "Wi-Fi relay alias clipped, unfocused or outside the native control"
        )
    save_capture(
        output / "wifi-link-long-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Wi-Fi link picker kept the full 32-character name and native hit area")
    if not check_link(
        """
      const done = arguments[arguments.length - 1];
      window.linkScenario.revision++;
      get('refresh').click();
      requestAnimationFrame(() => requestAnimationFrame(() => {
        get('wifi-link-title').scrollIntoView({block:'start', behavior:'instant'});
        window.scrollBy({top:-45, behavior:'instant'});
        const note = get('wifi-empty');
        done(root.activeElement === select && table.hidden && !rows.childElementCount &&
          !note.hidden && note.textContent.includes('See Wi-Fi links below') &&
          !note.textContent.includes('adapter') && note.scrollWidth <= note.clientWidth + 1 &&
          select.selectedOptions[0]?.disabled && get('wifi-link-value').textContent === 'Choose a link' &&
          get('wifi-link-result').textContent.includes('different link') &&
          document.documentElement.scrollWidth <= innerWidth + 1);
      }));
        """,
        asynchronous=True,
    ):
        raise AssertionError("Wi-Fi link picker followed a replacement interface")
    save_capture(
        output / "wifi-link-replaced-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue010")
    if not check_link("""
      return root.activeElement === select && select.value.endsWith('/radio-3/81') &&
        rows.childElementCount === 1 && !table.hidden && rows.textContent.includes('107 retries');
    """):
        raise AssertionError("Could not choose the replacement Wi-Fi link by keyboard")
    print(
        "PASS: Wi-Fi link picker required a fresh selection after interface replacement"
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('link-rates', true).shadowRoot;
      const get = id => root.getElementById(id);
      document.fonts.ready.then(() => requestAnimationFrame(() => {
        const panel = get('link-preview');
        const action = get('go-sources');
        action.focus();
        const rates = [...panel.querySelectorAll('.link-rates dd')].map(node => node.textContent);
        done(root.activeElement === action && rates.join('|') === '866.7 Mbit/s|1,201 Mbit/s' &&
          get('measure-signal').textContent === 'No report' && get('measure-power').textContent === 'No report' &&
          panel.scrollWidth <= panel.clientWidth + 1);
      }));
    """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi rates missing or confused with signal strength")
    press_key(post, "\ue007")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      requestAnimationFrame(() => {
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const table = root.getElementById('wifi-link-table');
        const rates = table.querySelector('[data-link-detail] .link-rates');
        if (!rates) return done(false);
        const box = rates.getBoundingClientRect();
        const bounds = table.getBoundingClientRect();
        const notes = [...rates.querySelectorAll('.rate-note span')];
        const singleLine = node => {
          const value = document.createRange();
          value.selectNodeContents(node);
          const rects = [...value.getClientRects()];
          return rects.length > 0 && Math.max(...rects.map(rect => rect.top)) < Math.min(...rects.map(rect => rect.bottom));
        };
        done(root.activeElement === table && !table.querySelector('[data-link-signal]') &&
          innerWidth === 320 && getComputedStyle(document.documentElement).fontSize === '20px' &&
          notes.map(node => node.textContent).join('|') ===
            'VHT · MCS 9|2 streams · 80 MHz|HE · MCS 11|2 streams · 80 MHz' &&
          notes.every(singleLine) && [...rates.querySelectorAll('dd:not(.rate-note)')].every(singleLine) &&
          table.querySelector('.link-state').previousElementSibling.dataset.label === 'Radio' &&
          box.top >= Math.max(25, bounds.top) - 1 && box.bottom <= Math.min(innerHeight, bounds.bottom) &&
          [...rates.querySelectorAll('dt,dd')].every(cell => cell.clientWidth > 0 &&
            cell.scrollWidth <= cell.clientWidth + 1) && table.scrollWidth <= table.clientWidth + 1);
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi rate shortcut clipped the radio details")
    save_capture(output / "wifi-rates-phone.png", screenshot(root, session, 320, 1080))
    print("PASS: Wi-Fi link rates and stream counts opened by keyboard on a phone")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('link-traffic', true).shadowRoot;
      const get = id => root.getElementById(id);
      document.fonts.ready.then(() => requestAnimationFrame(() => {
        const panel = get('link-preview');
        const action = get('go-sources');
        action.focus({preventScroll:true});
        panel.scrollIntoView({block:'center',behavior:'instant'});
        const fields = [...panel.querySelectorAll('dd')].map(node => node.textContent);
        done(root.activeElement === action && innerWidth === 320 &&
          fields.join('|') === '52.123 Mbit/s|1.25 MB|0 B|1,200|1' &&
          panel.textContent.includes('Estimated throughput') && panel.textContent.includes('Over 20 s') &&
          panel.getBoundingClientRect().top >= 25 && panel.getBoundingClientRect().bottom <= innerHeight &&
          [panel,...panel.querySelectorAll('dt,dd')].every(node => node.clientWidth > 0 &&
            node.scrollWidth <= node.clientWidth + 1));
      }));
    """,
            "args": [],
        },
    ):
        raise AssertionError("Traffic summary lost units, zeroes or the estimate")
    save_capture(
        output / "wifi-traffic-overview-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not check_link("""
      const bytes = table.querySelector('.link-receive-wide');
      const packets = table.querySelector('.link-receive');
      if (!bytes || !packets) return false;
      table.scrollIntoView({block:'center',behavior:'instant'});
      table.scrollTop = 0;
      const amounts = [...bytes.querySelectorAll('dd')];
      const edges = amounts.map(node => node.getBoundingClientRect().right);
      return root.activeElement === table && innerWidth === 320 &&
        table.querySelector('.link-rates dd')?.textContent === '52.123 Mbit/s' &&
        bytes.textContent.includes('Bytes received Last 20 s 1,250,000 Total 1,099,511,627,776') &&
        bytes.textContent.includes('Bytes sent Last 20 s 0 Total 4,000') &&
        amounts.length === 4 && Math.max(...edges) - Math.min(...edges) < 1 &&
        bytes.getBoundingClientRect().bottom <= table.getBoundingClientRect().bottom &&
        packets.caption?.textContent === 'Packets' && packets.rows[1].cells[1].textContent === '1,200' &&
        packets.rows[2].cells[0].scope === 'row' &&
        [table,bytes,packets,...bytes.querySelectorAll('dd'),...packets.querySelectorAll('th,td')]
          .every(node => node.clientWidth > 0 && node.scrollWidth <= node.clientWidth + 1);
    """):
        raise AssertionError(
            "Traffic details lost the original counters or clipped a phone table"
        )
    save_capture(
        output / "wifi-traffic-phone.png", screenshot(root, session, 320, 1080)
    )
    print(
        "PASS: Wi-Fi traffic showed exact totals and separate throughput estimates at 320 px"
    )
    for fixture, expected in (
        ("format", "HT · MCS 32|40 MHz|HE · MCS 0|2 streams · 80 MHz"),
        (
            "modulation",
            "EHT · MCS 11|2 streams 3 × 996 + 484 tones Guard 0.8 µs|HE · MCS 0|1 stream 106 tones Guard 3.2 µs",
        ),
    ):
        if not post(
            "/execute/async",
            {
                "script": """
          const done = arguments[arguments.length - 1];
          const [fixture, receive] = arguments;
          const root = loadFixture(fixture, true).shadowRoot;
          document.fonts.ready.then(() => requestAnimationFrame(() => {
            const panel = root.getElementById('link-preview');
            const action = root.getElementById('go-sources');
            action.focus();
            done(root.activeElement === action && panel.textContent.includes(receive) &&
              panel.textContent.includes('HE · MCS 0') && !/Mbit|Guard|tones/.test(panel.textContent) &&
              panel.scrollWidth <= panel.clientWidth + 1);
          }));
        """,
                "args": ["link-" + fixture, expected.split("|")[0]],
            },
        ):
            raise AssertionError(
                "Wi-Fi format appeared as a speed or overflowed Overview"
            )
        press_key(post, "\ue007")
        if not post(
            "/execute/async",
            {
                "script": """
          const done = arguments[arguments.length - 1];
          const [expected] = arguments;
          requestAnimationFrame(() => {
            const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
            const table = root.getElementById('wifi-link-table');
            const formats = table.querySelector('[data-link-detail] .link-rates');
            if (!formats) return done(false);
            const box = formats.getBoundingClientRect();
            const pairs = [...formats.querySelectorAll('dt')];
            const aligned = pairs.length === 2 && pairs.every((term, index) => {
              const label = term.getBoundingClientRect();
              const value = term.nextElementSibling.getBoundingClientRect();
              return term.textContent === ['Receive', 'Transmit'][index] &&
                term.getAttribute('aria-label') === term.textContent + ' format' &&
                Math.abs(label.top - value.top) < 1 && label.right < value.left;
            });
            done(root.activeElement === table && innerWidth === 320 &&
              aligned && !table.textContent.includes('Mbit') &&
              [...formats.querySelectorAll('dd')].map(node => node.textContent).join('|') === expected &&
              [...formats.querySelectorAll('.rate-note span')].every(node => {
                const range = document.createRange();
                range.selectNodeContents(node);
                const rects = [...range.getClientRects()];
                return rects.length && rects.every(rect => Math.abs(rect.top - rects[0].top) < 1);
              }) &&
              box.top >= 24 && box.bottom <= innerHeight &&
              [...formats.querySelectorAll('dt,dd')].every(cell => cell.clientWidth > 0 &&
                cell.scrollWidth <= cell.clientWidth + 1) && table.scrollWidth <= table.clientWidth + 1);
          });
        """,
                "args": [expected],
            },
        ):
            raise AssertionError(
                "Wi-Fi format shortcut lost or clipped the driver report"
            )
        save_capture(
            output / f"wifi-{fixture}-phone.png", screenshot(root, session, 320, 1080)
        )
    print("PASS: Wi-Fi resource units and guard intervals fit the phone layout")
    print("PASS: Wi-Fi formats without a speed opened by keyboard on a phone")
    result = post("/execute/async", {"script": WIFI_RELAY, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(output / "wifi-relay-phone.png", screenshot(root, session, 320, 1080))
    print("PASS: relayed station counters and shortcut at 320 CSS pixels")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('link-airtime', true).shadowRoot;
      requestAnimationFrame(() => {
        root.querySelector('#measure-link button').click();
        requestAnimationFrame(() => {
          const table = root.getElementById('wifi-link-table');
          const reading = table.querySelector('[data-link-signal] .link-airtime');
          if (!reading) return done(false);
          reading.scrollIntoView({block:'center', behavior:'instant'});
          const bounds = table.getBoundingClientRect();
          const box = reading.getBoundingClientRect();
          done(root.activeElement === table && reading.textContent.includes('Airtime over 20 s Received 12.5 ms · Sent 0 μs') &&
            reading.textContent.includes('Total airtime Received 2.1 s · Sent 148 ms') &&
            box.top >= Math.max(40, bounds.top) && box.bottom <= Math.min(innerHeight, bounds.bottom) &&
            table.scrollWidth <= table.clientWidth + 1 &&
            root.getElementById('wifi-link-help').textContent.includes('Link airtime'));
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Wi-Fi link airtime clipped or lost the zero transmit interval"
        )
    save_capture(
        output / "wifi-link-airtime-phone.png", screenshot(root, session, 320, 1080)
    )
    print(
        "PASS: relay link airtime kept interval and cumulative times distinct on a phone"
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('link-receive', true).shadowRoot;
      requestAnimationFrame(() => {
        root.querySelector('#measure-link button').click();
        requestAnimationFrame(() => {
          const region = root.getElementById('wifi-link-table');
          const [table, beacons] = region.querySelectorAll('[data-link-signal] .link-receive');
          if (!table || !beacons || beacons.caption.textContent !== 'Wi-Fi beacons') return done(false);
          table.scrollIntoView({block:'center', behavior:'instant'});
          const bounds = region.getBoundingClientRect();
          const box = table.getBoundingClientRect();
          const readings = grid => [...grid.rows].map(row => [...row.cells].map(cell => cell.textContent).join('|')).join('/');
          const period = document.createRange();
          period.selectNodeContents(table.tHead.rows[0].cells[1].querySelector('span'));
          const rows = [...table.tBodies[0].rows];
          const ruled = rows.every((row, i) => [...row.cells].every(cell =>
            (parseFloat(getComputedStyle(cell).borderBottomWidth) > 0) === (i < rows.length - 1)));
          done(root.activeElement === region &&
            readings(beacons) === 'Reading|Last 20 s|Total/Received|196|487/Loss events|1|3' &&
            readings(table) ===
            'Reading|Last 20 s|Total/Frames|52|820/FCS errors|0|2/Drops|—|1' &&
            period.getClientRects().length === 1 && ruled &&
            box.top >= Math.max(40, bounds.top) && box.bottom <= Math.min(innerHeight, bounds.bottom) &&
            region.scrollWidth <= region.clientWidth + 1 &&
            [...region.querySelectorAll('.link-receive :is(th,td)')].every(cell =>
              cell.offsetWidth > 15 && cell.scrollWidth <= cell.clientWidth + 1));
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Wi-Fi receive counts lost a reading, split a unit or broke phone table alignment"
        )
    save_capture(
        output / "wifi-receive-phone.png", screenshot(root, session, 320, 1080)
    )
    print(
        "PASS: Wi-Fi receive counts kept zero and unavailable readings distinct on a phone"
    )
    result = post("/execute/async", {"script": WIFI_CHAINS, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(output / "wifi-chains-phone.png", screenshot(root, session, 320, 1080))
    press_key(post, "\ue004")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const guide = root.getElementById('wifi-link-guide');
        guide.scrollIntoView({block:'center',behavior:'instant'});
        return guide.open && root.activeElement === guide.querySelector('summary') &&
          root.activeElement.offsetHeight >= 44 && guide.scrollWidth <= guide.clientWidth + 1 &&
          [...guide.querySelectorAll('dl dt')].map(term => term.textContent).join('|') ===
            'Signal strength|Beacon average|ACK|Chain|Idle time' &&
          !guide.textContent.includes('Driver totals') && document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Wi-Fi guide clipped, unreachable or unrelated to the displayed readings"
        )
    save_capture(
        output / "wifi-link-help-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    print("PASS: keyboard Wi-Fi link guide at 320 CSS pixels")
    print(
        "PASS: sparse Wi-Fi chain signals at 320 CSS pixels and 125% root text with beacon, ACK and inactivity"
    )
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[arguments.length - 1];
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const link = root.querySelector('#ble-setup a:not([hidden])');
          if (!link || link.getAttribute('href') !== '/config/bluetooth/adapter-info')
            return done(false);
          link.focus({preventScroll: true});
          link.scrollIntoView({block:'center', behavior:'instant'});
          requestAnimationFrame(() => {
            const box = link.getBoundingClientRect();
            done(root.activeElement === link && box.top >= 40 && box.bottom <= innerHeight &&
              box.height >= 44 && box.left >= 0 && box.right <= innerWidth &&
              link.scrollWidth <= link.clientWidth + 1);
          });
        """,
            "args": [],
        },
    ):
        raise AssertionError("Bluetooth adapter link lost focus or did not fit")
    save_capture(
        output / "bluetooth-setup-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Bluetooth adapter link at 320 CSS pixels and 125% root text")
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[arguments.length - 1];
          const root = loadFixture('monitoring-off', false).shadowRoot;
          const get = id => root.getElementById(id);
          requestAnimationFrame(() => {
            const link = get('overview-wifi-settings');
            const links = get('page-overview').querySelectorAll('a[href^="/config/"]:not([hidden])');
            if (innerWidth !== 320 || getComputedStyle(document.documentElement).fontSize !== '20px')
              return done(false);
            if (links.length !== 1 || link !== links[0] || link.parentElement !== get('trend-empty') ||
                link.textContent !== 'Choose data sources' || get('signal-detail').textContent ||
                get('signal-status').textContent !== 'Nearby monitoring is off' ||
                get('roster-title').textContent !== 'What you can monitor' ||
                ['sensor', 'wifi', 'ble', 'mesh'].some((kind, index) => {
                  const name = get('roster-' + kind), summary = get(kind + '-summary');
                  const label = ['Signal strength sensors', 'Nearby Wi-Fi', 'Nearby Bluetooth', 'Mesh and Matter diagnostics'][index];
                  return name.textContent !== label || !name.offsetHeight || !summary.offsetHeight ||
                    [name, summary].some(el => el.getBoundingClientRect().right > innerWidth);
                }) ||
                !get('measurements').hidden || get('measurement-sheet').offsetHeight || get('roster-title').offsetHeight ||
                !get('ble-summary').textContent.includes('One device can use several') ||
                !get('wifi-summary').textContent.includes('without starting a scan') ||
                link.getAttribute('href') !== get('settings-link').getAttribute('href') ||
                !get('trend-empty-detail').textContent.includes('Configure (the gear icon)')) return done(false);
            link.focus({preventScroll: true});
            window.scrollTo({top:0, behavior:'instant'});
            const box = link.getBoundingClientRect();
            done(root.activeElement === link && box.top >= 40 && box.bottom <= Math.min(720, innerHeight) &&
              get('trend-title').textContent === 'Set up monitoring' && get('trend-empty-title').hidden &&
              box.height >= 44 && box.left >= 0 && box.right <= innerWidth &&
              link.scrollWidth <= link.clientWidth + 1);
          });
        """,
            "args": [],
        },
    ):
        raise AssertionError("Missing or clipped local monitoring settings")
    check_setup_spacing(post, 320)
    save_capture(
        output / "monitoring-off-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: one settings link for disabled local monitoring at 320 CSS pixels")
    # With monitoring on but no readings, all four measurement names still need to fit.
    if not post(
        "/execute/async",
        {
            "script": """
              const done = arguments[0];
              const panel = loadFixture('empty', false);
              requestAnimationFrame(() => done(
                getComputedStyle(document.documentElement).fontSize === '20px' &&
                panel.shadowRoot.getElementById('measurement-note').offsetHeight > 0));
            """,
            "args": [],
        },
    ):
        raise AssertionError("Missing measurement guidance while waiting for readings")
    check_missing_measurements(post, 320)
    result = post("/execute/async", {"script": WIFI_NOISE, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(output / "wifi-noise-phone.png", screenshot(root, session, 320, 1080))
    press_key(post, "\ue007")
    result = post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          return root.activeElement?.id === 'wifi-title' &&
            root.querySelector('#wifi-observer').textContent === 'studio-upstairs / radio-2' &&
            /-88[.,]25 dBm/.test(root.querySelector('#wifi-survey').textContent);
        """,
            "args": [],
        },
    )
    if result is not True:
        raise AssertionError("Noise reading lost its adapter on Enter")
    print(
        "PASS: Wi-Fi noise values and Enter navigation at 320 CSS pixels and 125% text"
    )
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[arguments.length - 1];
          window.noiseScenario = {};
          const root = loadFixture('noise-pages', true, window.noiseScenario).shadowRoot;
          requestAnimationFrame(() => {
            const next = root.getElementById('overview-noise-next');
            next.focus();
            done(root.activeElement === next &&
              root.getElementById('overview-noise-range').textContent === 'Interfaces 1–3 of 5');
          });
        """,
            "args": [],
        },
    ):
        raise AssertionError("Missing Wi-Fi noise pages")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.getElementById(id);
          const preview = get('noise-preview');
          const readings = [...get('noise-list').children];
          const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
          if (root.activeElement !== get('overview-noise-next') || !get('noise-source').hidden ||
              get('overview-noise-range').textContent !== 'Interfaces 4–5 of 5' || readings.length !== 2 ||
              !readings[0].textContent.includes('studio-upstairs / radio-4') ||
              !readings[1].textContent.includes('kitchen / radio-1') ||
              ![document.documentElement, preview, ...readings].every(fits)) return false;
          readings[1].focus();
          preview.scrollIntoView({block:'center', behavior:'instant'});
          return root.activeElement === readings[1] && innerWidth === 320 &&
            parseFloat(getComputedStyle(document.documentElement).fontSize) >= 20;
        """,
            "args": [],
        },
    ):
        raise AssertionError("Missing or clipped noise readings on page two")
    save_capture(
        output / "wifi-noise-pages-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[0];
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const selected = () => root.activeElement?.id === 'wifi-title' &&
            root.getElementById('wifi-observer').textContent === 'kitchen / radio-1' &&
            root.getElementById('wifi-survey').textContent.includes('-89 dBm');
          if (!selected()) return done(false);
          window.noiseScenario.reorder = true;
          root.getElementById('refresh').click();
          requestAnimationFrame(() => done(selected() &&
            root.getElementById('overview-noise-range').textContent === 'Interfaces 1–3 of 5'));
        """,
            "args": [],
        },
    ):
        raise AssertionError("Noise navigation opened the wrong radio")
    press_key(post, "\ue00c")
    if not post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const first = root.querySelector('#noise-list button');
          const box = first.getBoundingClientRect();
          return root.activeElement === first && first.dataset.observer === 'kitchen:radio-1' &&
            box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom &&
            box.bottom <= innerHeight && parseFloat(getComputedStyle(first).outlineWidth) >= 2;
        """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Escape lost the selected Wi-Fi noise reading after reordering"
        )
    save_capture(
        output / "wifi-noise-return-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Wi-Fi noise return followed the interface to another page")
    print(
        "PASS: Wi-Fi noise page two opens the correct source with a repeated radio name"
    )
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[0], root = loadFixture('noise-adapters', true).shadowRoot;
          const get = id => root.getElementById(id);
          requestAnimationFrame(() => {
            const list = [...get('noise-list').children];
            const expected = ['Adapter 0 / wifi0', 'Adapter 0 / wifi1', 'Adapter 8 / wifi2'];
            if (list.length !== 3 || get('noise-source').innerText !== 'Source · Home Assistant' ||
                get('overview-noise-range').innerText !== 'Interfaces 1–3 of 5') return done(false);
            list[1].focus();
            get('noise-preview').scrollIntoView({block:'center', behavior:'instant'});
            done(root.activeElement === list[1] && list.every((button, i) => {
              const label = button.firstElementChild, style = getComputedStyle(label);
              return label.textContent === expected[i] && button.scrollWidth <= button.clientWidth + 1 &&
                label.clientHeight <= parseFloat(style.lineHeight) + 1 &&
                button.getAttribute('aria-label').includes('Home Assistant / ' + expected[i]);
            }));
          });
        """,
            "args": [],
        },
    ):
        raise AssertionError("Interface labels lost their adapter groups in Overview")
    save_capture(
        output / "wifi-noise-adapters-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const select = root.getElementById('wifi-select');
          return root.activeElement === root.getElementById('wifi-title') &&
            select.value === 'Home Assistant:wifi1' && select.selectedOptions[0].parentElement.label === 'Home Assistant · Adapter 0' &&
            root.getElementById('wifi-observer').innerText === 'Home Assistant / Adapter 0 / wifi1';
        """,
            "args": [],
        },
    ):
        raise AssertionError("The inspector disagreed with the adapter in Overview")
    print("PASS: Wi-Fi noise groups local interfaces consistently in both views")
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[arguments.length - 1];
          const root = loadFixture('noise-channels', true).shadowRoot;
          requestAnimationFrame(() => {
            const button = root.querySelector('#noise-list button');
            if (!button) return done(false);
            button.focus();
            button.scrollIntoView({block:'center', behavior:'instant'});
            const name = button.querySelector('.noise-name');
            const radio = name?.querySelector('bdi');
            const pair = button.querySelector('.noise-pair');
            done(root.activeElement === button && button.scrollWidth <= button.clientWidth + 1 &&
              name && pair && name.clientWidth === pair.clientWidth &&
              radio?.textContent === 'radio-1' && radio.offsetHeight <= parseFloat(getComputedStyle(radio).lineHeight) + 1 &&
              name.offsetHeight <= 2 * parseFloat(getComputedStyle(name).lineHeight) + 1 &&
              button.getAttribute('aria-label').startsWith('View all 4 channels, studio-upstairs / radio-1') &&
              button.querySelectorAll('.noise-pair').length === 3 &&
              button.textContent.includes('View all 4 channels') &&
              !button.textContent.includes('-97 dBm') && root.getElementById('measure-busy').textContent === 'No report');
          });
        """,
            "args": [],
        },
    ):
        raise AssertionError(
            "In-use frequencies lost the noise preview or invented busy time"
        )
    save_capture(
        output / "wifi-channel-noise-overview-phone.png",
        screenshot(root, session, 320, 1080),
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const group = root.getElementById('wifi-channel-noise');
          group.parentElement.scrollIntoView({block:'center', behavior:'instant'});
          const rows = [...group.querySelectorAll('dl > div')];
          const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
          return innerWidth === 320 && parseFloat(getComputedStyle(document.documentElement).fontSize) >= 20 &&
            root.activeElement?.id === 'wifi-title' && [document.documentElement, group, ...rows].every(fits) &&
            rows.map(el => el.querySelector('dd').textContent).join('|') === '-103 dBm|-91 dBm|No reading|-97 dBm' &&
            /915[.,]005 MHz/.test(rows[0].textContent) && rows.every(el =>
              el.querySelector('dt').getBoundingClientRect().right <= el.querySelector('dd').getBoundingClientRect().left) &&
            root.getElementById('wifi-busy-viz').hidden && root.getElementById('wifi-current-results').hidden;
        """,
            "args": [],
        },
    ):
        raise AssertionError("Channel noise readings clipped or mismatched on a phone")
    save_capture(
        output / "wifi-channel-noise-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Wi-Fi noise by frequency at 320 CSS pixels and 125% text")
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[arguments.length - 1];
          const root = loadFixture('busy-channels', true).shadowRoot;
          requestAnimationFrame(() => {
            const button = root.querySelector('#measure-busy button');
            if (!button) return done(false);
            button.focus();
            const bars = [...root.querySelectorAll('#overview-wifi-bars meter')];
            done(root.activeElement === button && button.textContent === 'By channel' &&
              bars.map(m => m.value).join('|') === '0|0.0005|70' &&
              bars.every(m => m.offsetWidth > 0 && m.parentElement.scrollWidth <= m.parentElement.clientWidth + 1));
          });
        """,
            "args": [],
        },
    ):
        raise AssertionError("Busy time preview merged or clipped channel intervals")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const group = root.getElementById('wifi-channel-busy');
          group.scrollIntoView({block:'start', behavior:'instant'});
          window.scrollBy({top:-45, behavior:'instant'});
          const rows = [...group.querySelectorAll('li')];
          const meters = [...group.querySelectorAll('meter')];
          const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
          return innerWidth === 320 && parseFloat(getComputedStyle(document.documentElement).fontSize) >= 20 &&
            root.activeElement?.id === 'wifi-title' && [document.documentElement, group, ...rows].every(fits) &&
            rows.length === 4 && meters.map(m => m.value).join('|') === '0|0.0005|70' &&
            /915[.,]005 MHz/.test(meters[0].getAttribute('aria-label')) &&
            meters[1].getAttribute('aria-valuetext').includes('1 ms busy out of 200 s on this channel') &&
            !rows[2].querySelector('meter') && rows[2].textContent.includes('logged no time on this channel') &&
            !root.getElementById('wifi-channel-noise').hidden && root.getElementById('wifi-busy-viz').hidden &&
            meters.every(m => m.offsetWidth > 0 &&
              m.previousElementSibling.getBoundingClientRect().right <= m.nextElementSibling.getBoundingClientRect().left &&
              m.getBoundingClientRect().bottom <= m.parentElement.querySelector('small').getBoundingClientRect().top &&
              m.parentElement.querySelector('small').offsetHeight <=
                parseFloat(getComputedStyle(m.parentElement.querySelector('small')).lineHeight) + 1);
        """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Busy intervals clipped or appeared on the wrong frequency"
        )
    save_capture(
        output / "wifi-busy-channels-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Wi-Fi busy time by channel at 320 CSS pixels and 125% text")
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[arguments.length - 1];
          const root = loadFixture('airtime-channels', true).shadowRoot;
          requestAnimationFrame(() => {
            const button = root.getElementById('go-sources');
            const preview = root.querySelector('#overview-wifi-bars meter');
            if (!preview || preview.value !== 0 || !/915[.,]005 MHz/.test(root.getElementById('overview-wifi-note').textContent))
              return done(false);
            button.click();
            const select = root.getElementById('wifi-airtime-frequency');
            select.focus();
            done(root.activeElement === select && select.value === '915.005' && select.options.length === 3 &&
              select.labels[0].textContent === 'Frequency' &&
              root.getElementById('wifi-method').textContent.includes('didn’t request a scan'));
          });
        """,
            "args": [],
        },
    ):
        raise AssertionError("Missing or mislabeled channel airtime selector")
    press_key(post, "\ue010")  # End moves to the highest frequency.
    if not post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const plot = root.getElementById('wifi-airtime');
          const select = root.getElementById('wifi-airtime-frequency');
          plot.scrollIntoView({block:'center',behavior:'instant'});
          const bars = [...plot.querySelectorAll('meter')];
          const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
          const style = getComputedStyle(select);
          const ring = parseFloat(style.outlineOffset) + parseFloat(style.outlineWidth);
          const box = select.getBoundingClientRect();
          const label = select.labels[0].getBoundingClientRect();
          const context = document.createElement('canvas').getContext('2d');
          context.font = style.font;
          const widest = Math.max(...[...select.options].map(opt => context.measureText(opt.text).width));
          return innerWidth === 320 && parseFloat(getComputedStyle(document.documentElement).fontSize) >= 20 &&
            root.activeElement === select && select.value === '5955' && ring > 0 &&
            widest + 44 <= select.clientWidth &&
            (label.bottom < box.top - ring || label.right < box.left - ring) &&
            root.getElementById('wifi-airtime-note').getBoundingClientRect().top > box.bottom + ring &&
            /scan time at 915[.,]005 MHz/.test(root.getElementById('wifi-method').textContent) &&
            [document.documentElement, plot, select, ...plot.querySelectorAll('li')].every(fits) &&
            bars.map(m => m.value).join('|') === '425|90|12|23|0' &&
            bars.every(m => m.max === 500 && m.offsetWidth > 0 &&
              m.previousElementSibling.getBoundingClientRect().right <= m.nextElementSibling.getBoundingClientRect().left) &&
            root.getElementById('wifi-airtime-note').textContent.includes('Times can overlap') &&
            root.getElementById('wifi-survey').hidden && root.getElementById('wifi-radio').hidden;
        """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Channel selection lost focus or displayed the wrong airtime"
        )
    save_capture(
        output / "wifi-airtime-channels-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue013")  # Arrow up selects the channel without a reading.
    if not post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const select = root.getElementById('wifi-airtime-frequency');
          return root.activeElement === select && select.value === '2412' &&
            !root.querySelector('#wifi-airtime meter') &&
            root.getElementById('wifi-airtime-note').textContent.includes('No airtime reading');
        """,
            "args": [],
        },
    ):
        raise AssertionError("Channel with no reading kept another channel’s airtime")
    print("PASS: Wi-Fi airtime by channel at 320 CSS pixels and 125% text")
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[arguments.length - 1];
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.getElementById(id);
          const select = get('wifi-airtime-frequency');
          const change = () => {
            select.value = '5955';
            select.dispatchEvent(new Event('change', {bubbles:true}));
          };
          get('tab-overview').click();
          change();
          if (select.value !== '2412' || get('wifi-airtime-bars').childElementCount) return done(false);
          get('tab-sources').click();
          select.focus();
          const now = Date.now;
          try {
            Date.now = () => now() + 8001;
            change();
          } finally {
            Date.now = now;
          }
          if (!get('readings').hidden || root.activeElement !== get('tab-sources')) return done(false);
          get('refresh').click();
          requestAnimationFrame(() => requestAnimationFrame(() => {
            done(!get('readings').hidden && select.value === '2412' &&
              !get('wifi-airtime-bars').childElementCount &&
              get('wifi-airtime-note').textContent.includes('No airtime reading'));
          }));
        """,
            "args": [],
        },
    ):
        raise AssertionError(
            "A late frequency choice replaced the channel after recovery"
        )
    print(
        "PASS: Wi-Fi airtime ignored hidden and expired frequency changes through recovery"
    )
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[0], scenario = {};
          const root = loadFixture('airtime-channels', true, scenario).shadowRoot;
          root.scenario = scenario;
          requestAnimationFrame(() => {
            root.getElementById('tab-sources').click();
            const field = root.getElementById('wifi-airtime-frequency');
            field.focus();
            done(root.activeElement === field && field.value === '915.005');
          });
        """,
            "args": [],
        },
    ):
        raise AssertionError("Could not choose airtime on the default radio")
    press_key(post, "\ue010")
    for step in ("missing", "back", "single"):
        result = post(
            "/execute/async", {"script": WIFI_AIRTIME_REFRESH, "args": [step]}
        )
        if result != "ok":
            raise AssertionError(result)
        if step == "missing":
            save_capture(
                output / "wifi-airtime-missing-phone.png",
                screenshot(root, session, 320, 1080),
            )
    press_key(post, "\ue010")
    if not post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.getElementById(id);
          const title = get('wifi-airtime-title'), note = get('wifi-airtime-note');
          get('wifi-airtime').scrollIntoView({block:'center', behavior:'instant'});
          const style = getComputedStyle(title);
          const ring = parseFloat(style.outlineOffset) + parseFloat(style.outlineWidth);
          const frequency = note.textContent.match(/915[.,]005\u00a0MHz/);
          if (!frequency) return false;
          const range = document.createRange();
          range.setStart(note.firstChild, frequency.index);
          range.setEnd(note.firstChild, frequency.index + frequency[0].length);
          return root.activeElement === title && get('wifi-airtime-control').hidden &&
            get('wifi-airtime-bars').querySelector('meter')?.value === 0 &&
            range.getClientRects().length === 1 && ring > 0 &&
            title.getBoundingClientRect().bottom + ring < note.getBoundingClientRect().top &&
            document.documentElement.scrollWidth <= innerWidth + 1;
        """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Choosing the last remaining channel lost focus or displayed the wrong reading"
        )
    save_capture(
        output / "wifi-airtime-single-phone.png", screenshot(root, session, 320, 1080)
    )
    print(
        "PASS: Wi-Fi airtime recovered its frequency and accepted a single channel by keyboard"
    )
    result = post("/execute/async", {"script": WIFI_COUNTS, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(output / "wifi-counts-phone.png", screenshot(root, session, 320, 1080))
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              return root.activeElement?.id === 'wifi-title' &&
                root.querySelector('#wifi-select').value === 'Home Assistant:Radio 2' &&
                root.querySelector('#wifi-rows').children.length === 1 &&
                root.querySelector('#wifi-channel-bars meter').value === 5;
            """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi result count opened another adapter")
    print("PASS: keyboard Wi-Fi result comparison at 320 CSS pixels and 125% text")
    result = post("/execute/async", {"script": WIFI_PARTIAL, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "wifi-partial-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    result = post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          return root.activeElement?.id === 'wifi-title' &&
            root.querySelector('#wifi-observer').textContent === 'Home Assistant / Radio 2' &&
            root.querySelector('#wifi-method').textContent.includes('Showing 4 of 6 interfaces for Home Assistant.') &&
            !root.querySelector('#wifi-method').hidden &&
            root.querySelector('#wifi-empty').textContent.includes('couldn’t read the saved Wi-Fi results') &&
            root.querySelector('#wifi-survey').textContent.includes('-89') &&
            document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1;
        """,
            "args": [],
        },
    )
    if result is not True:
        raise AssertionError("Cache shortcut lost its observer or separate survey")
    print("PASS: partial Wi-Fi coverage and Enter navigation at 320 CSS pixels")
    for secondary, name in ((False, "wifi-radio"), (True, "wifi-secondary")):
        result = post("/execute/async", {"script": WIFI_RADIO, "args": [secondary]})
        if result != "ok":
            raise AssertionError(f"{name}: {result}")
        save_capture(output / f"{name}-phone.png", screenshot(root, session, 320, 1080))
    print("PASS: whole-radio timing at 320 CSS pixels and 125% root text")
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const panel = loadFixture('wifi-tx', true).shadowRoot;
const get = id => panel.getElementById(id);
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
(async () => {
  await frame();
  const link = get('wifi-tx-link');
  const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
  if (!fits(link) || !link.textContent.includes('studio / Radio 2')) return done('Missing transmit shortcut');
  link.click();
  await frame();
  const picker = get('wifi-select');
  const selected = picker.selectedOptions[0];
  const context = document.createElement('canvas').getContext('2d');
  context.font = getComputedStyle(picker).font;
  if (selected.parentElement.label !== 'studio' || selected.text !== 'Radio 2 · Settings' ||
      !selected.title.includes('Transmit power setting') ||
      context.measureText(selected.text).width + 48 > picker.clientWidth)
    return done('Transmit power setting label clipped or missing source');
  const box = get('wifi-tx');
  const rows = [...get('wifi-tx-levels').children];
  if (rows.length !== 2 || !rows.every(fits) ||
      !rows[0].textContent.includes('5,180 MHz') || !rows[0].textContent.includes('80 + 80 MHz') ||
      !rows[1].textContent.includes('5,955 MHz') || !rows[1].textContent.includes('320 MHz'))
    return done('Control frequencies or widths misaligned with Wi-Fi links');
  const settings = [...box.querySelectorAll('.setting bdi')];
  if (settings.map(el => el.textContent).join('|') !== '5,180 MHz|80 + 80 MHz|5,955 MHz|320 MHz' ||
      !settings.every(el => {
        const range = document.createRange();
        range.selectNodeContents(el);
        const rect = el.getBoundingClientRect();
        return range.getClientRects().length === 1 && fits(el) &&
          Math.abs(rect.right - settings[0].getBoundingClientRect().right) < 1;
      })) return done('A Wi-Fi channel value wrapped away from its unit or lost alignment');
  const missing = get('wifi-links-missing');
  const id = missing.querySelector('strong'), explanation = missing.querySelector('span');
  if (!fits(missing) || id?.textContent !== 'Link 7' || explanation?.textContent !== 'No settings reported' ||
      id.getClientRects().length !== 1 || explanation.getClientRects().length !== 1 ||
      id.getBoundingClientRect().top >= explanation.getBoundingClientRect().top)
    return done('Missing Wi-Fi link omitted or misidentified');
  if (!rows[0].textContent.includes('5,170–5,250 MHz5,735–5,815 MHz') ||
      !rows[1].textContent.includes('5,945–6,265 MHz') ||
      rows[1].textContent.includes('5,735–5,815 MHz')) return done('Wrong Wi-Fi block boundaries');
  const strip = rows[1].querySelector('.channel-segments');
  if (!strip || !fits(strip) || strip.children.length !== 16 ||
      [...strip.children].map(el => el.className ? 1 : 0).join('') !== '0011000000000000' ||
      !rows[1].textContent.includes('Disabled: 5,985–6,025 MHz') || rows[0].querySelector('.channel-segments'))
    return done('Disabled Wi-Fi segments missing or on wrong link');
  box.scrollIntoView({block:'center', behavior:'instant'});
  await frame();
  if (panel.activeElement !== get('wifi-title') || get('wifi-select').value !== 'studio:Radio 2' ||
      ![box, get('wifi-tx-levels'), document.documentElement].every(fits) ||
      !box.textContent.includes('Link 0 · 0 dBm') || !box.textContent.includes('Link 14 · 17.75 dBm') ||
      box.getBoundingClientRect().bottom > innerHeight || box.getBoundingClientRect().top < 40)
    return done('Missing or clipped Wi-Fi transmit levels');
  done('ok');
})().catch(err => done(String(err)));
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "wifi-transmit-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Wi-Fi transmit levels on a secondary adapter at 320 CSS pixels")
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const picker = root.getElementById('wifi-select');
      picker.value = 'studio:Radio 3';
      picker.dispatchEvent(new Event('change'));
      requestAnimationFrame(() => {
        const box = root.getElementById('wifi-tx');
        box.scrollIntoView({block:'center', behavior:'instant'});
        const lines = [...root.querySelectorAll('#wifi-tx-levels span')];
        done(!box.hidden && box.clientWidth > 0 && lines.length === 5 &&
          lines.every(line => line.clientWidth > 0 && line.scrollWidth <= line.clientWidth + 1) &&
          [...box.querySelectorAll('.setting bdi')].every(el => {
            const range = document.createRange();
            range.selectNodeContents(el);
            return range.getClientRects().length === 1;
          }) && lines.map(line => line.textContent).join('|') ===
          'Control frequency 914 MHz|Width 4 MHz|Channel center 915.5 MHz|913.5–917.5 MHz|Primary channel 2 MHz' &&
          !box.textContent.includes('dBm') && root.getElementById('wifi-links-missing').hidden);
      });
    """,
            "args": [],
        },
    )
    if not result:
        raise AssertionError(
            "S1G settings missing, clipped or mixed with previous radio"
        )
    save_capture(output / "wifi-s1g-phone.png", screenshot(root, session, 320, 1080))
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-edmg', false).shadowRoot;
      requestAnimationFrame(() => {
        root.getElementById('go-sources').click();
        requestAnimationFrame(() => {
          const list = root.querySelector('#wifi-hardware-rows .edmg');
          if (!list) return done(false);
          list.scrollIntoView({block:'center', behavior:'instant'});
          const pairs = [...list.querySelectorAll('dd span')];
          const intact = pairs.length === 2 && pairs.every(pair => {
            const range = document.createRange();
            range.selectNodeContents(pair);
            return range.getClientRects().length === 1 && pair.scrollWidth <= pair.clientWidth + 1;
          });
          done(intact && list.clientWidth > 0 && [...list.children].every(row => row.scrollWidth <= row.clientWidth + 1) &&
            [...list.querySelectorAll('dd')].map(e => e.textContent).join('|') ===
            '1, 2, 3, 4, 5, 6|2.16, 4.32, 6.48, 8.64 GHz|2 × 2.16 GHz, 2 × 4.32 GHz');
        });
      });
    """,
            "args": [],
        },
    )
    if not result:
        raise AssertionError("60 GHz capabilities missing or clipped on phone")
    save_capture(output / "wifi-edmg-phone.png", screenshot(root, session, 320, 1080))
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-band-streams', true).shadowRoot;
      requestAnimationFrame(() => {
        root.getElementById('go-sources').click();
        requestAnimationFrame(() => {
          const details = root.querySelector('#wifi-hardware-rows details');
          if (!details) return done(false);
          details.querySelector('summary').click();
          details.scrollIntoView({block:'center', behavior:'instant'});
          const rows = [...details.querySelectorAll('tr')];
          const range = document.createRange();
          range.selectNodeContents(details.querySelector('summary'));
          done(details.open && range.getClientRects().length === 1 &&
            details.querySelector('table').getAttribute('aria-label') === 'Streams by mode, 5 GHz, Adapter 1' &&
            rows.map(row => row.textContent).join('|') ===
            'ModeReceiveSend|Wi-Fi 42—|Wi-Fi 532' && details.scrollWidth <= details.clientWidth + 1 &&
            [...details.querySelectorAll('td, th, summary')].every(cell =>
              cell.clientWidth > 0 && cell.scrollWidth <= cell.clientWidth + 1));
        });
      });
    """,
            "args": [],
        },
    )
    if not result:
        raise AssertionError("Band stream limits missing or clipped on phone")
    save_capture(
        output / "wifi-band-streams-phone.png", screenshot(root, session, 320, 1080)
    )
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-roles', true).shadowRoot;
      requestAnimationFrame(() => {
        root.getElementById('go-sources').click();
        requestAnimationFrame(() => {
          const list = root.querySelector('#wifi-hardware-rows .wifi-modes');
          if (!list) return done(false);
          list.scrollIntoView({block:'center', behavior:'instant'});
          const rows = [...list.children];
          done(list.clientWidth > 0 && rows.every(row => row.scrollWidth <= row.clientWidth + 1) &&
            rows.map(row => row.textContent).join('|') ===
            'No role listedWi-Fi 4, Wi-Fi 5|ClientWi-Fi 6, Wi-Fi 7|Access pointWi-Fi 6|MeshWi-Fi 6|Wi-Fi Direct clientWi-Fi 6, Wi-Fi 7');
        });
      });
    """,
            "args": [],
        },
    )
    if not result:
        raise AssertionError("Wi-Fi modes crossed roles or were clipped on phone")
    save_capture(output / "wifi-roles-phone.png", screenshot(root, session, 320, 1080))
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const details = root.querySelector('#wifi-hardware-rows details');
      details.querySelector('summary').click();
      requestAnimationFrame(() => {
        details.scrollIntoView({block:'center', behavior:'instant'});
        const rows = [...details.querySelectorAll('tbody tr')];
        const headings = [...details.querySelectorAll('thead th')];
        const widths = [...details.querySelectorAll('tbody th small span')];
        const singleLine = cell => {
          const range = document.createRange();
          range.selectNodeContents(cell);
          return range.getClientRects().length === 1;
        };
        done(details.open && rows.length === 4 && details.scrollWidth <= details.clientWidth + 1 &&
          headings.length === 3 && headings.every(singleLine) &&
          widths.length === rows.length && widths.every(singleLine) &&
          rows[0].textContent === 'ClientUp to 80 MHz21' &&
          rows[3].textContent === 'Wi-Fi Direct client80+80 MHz1—' &&
          [...details.querySelectorAll('td, th, summary')].every(cell =>
            cell.clientWidth > 0 && cell.scrollWidth <= cell.clientWidth + 1));
      });
    """,
            "args": [],
        },
    )
    if not result:
        raise AssertionError("Wi-Fi stream limits missing or clipped on phone")
    save_capture(
        output / "wifi-streams-phone.png", screenshot(root, session, 320, 1080)
    )
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-eht', true).shadowRoot;
      requestAnimationFrame(() => {
        root.getElementById('go-sources').click();
        requestAnimationFrame(() => {
          const [he, eht] = root.querySelectorAll('#wifi-hardware-rows details');
          if (!eht) return done(false);
          const summary = eht.querySelector('summary');
          summary.click();
          eht.scrollIntoView({block:'center', behavior:'instant'});
          const rows = [...eht.querySelectorAll('tbody tr')];
          done(!he.open && eht.open && summary.textContent === 'Wi-Fi 7 spatial streams' &&
            rows.length === 4 && rows[2].textContent === 'Client320 MHz21' &&
            rows[3].textContent === 'Access pointUp to 80 MHz2—' &&
            eht.scrollWidth <= eht.clientWidth + 1 &&
            [...eht.querySelectorAll('td, th, summary')].every(cell =>
              cell.clientWidth > 0 && cell.scrollWidth <= cell.clientWidth + 1));
        });
      });
    """,
            "args": [],
        },
    )
    if not result:
        raise AssertionError("Wi-Fi 7 stream limits mixed with Wi-Fi 6 or clipped")
    save_capture(output / "wifi-eht-phone.png", screenshot(root, session, 320, 1080))
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const scenario = {};
      const root = loadFixture('wifi-stream-refresh', true, scenario).shadowRoot;
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      (async () => {
        await frame();
        root.getElementById('go-sources').click();
        await frame();
        const list = root.getElementById('wifi-hardware-rows');
        const details = list.querySelectorAll('details')[1];
        const control = details.querySelector('summary');
        control.click();
        control.focus();
        control.scrollIntoView({block:'center', behavior:'instant'});
        for (const step of ['other', 'reorder', 'changed', 'removed']) {
          scenario.step = step;
          root.getElementById('refresh').click();
          await frame();
          await frame();
          if (step === 'removed') {
            if (root.activeElement?.id !== 'wifi-hardware-title' || list.querySelector('details[open]'))
              throw Error('Removed radio kept focus or transferred open state');
            break;
          }
          const rect = control.getBoundingClientRect();
          if (root.activeElement !== control || !details.open || rect.top < 40 || rect.bottom > innerHeight ||
              !list.children[step === 'reorder' ? 1 : 0].contains(control) ||
              list.querySelectorAll('details[open]').length !== 1)
            throw Error('Stream focus or location lost at ' + step);
          if (step === 'changed' && details.querySelector('tbody td').textContent !== '4')
            throw Error('Old stream count after refresh');
        }
        return 'ok';
      })().then(done, error => done(error.message));
    """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(result)
    print(
        "PASS: stream focus followed the radio through updates, reordering and removal"
    )
    result = post("/execute/async", {"script": MESH_HISTORY, "args": []})
    if result != "ok":
        raise AssertionError(result)
    check_mesh_changes(post, 320)
    check_bluetooth_history(post, 320)
    save_capture(
        output / "bluetooth-coverage-phone.png", screenshot(root, session, 320, 1080)
    )
    phone_height(260)
    check_short_bluetooth_history(root, session, post, output)
    phone_height(1080)
    check_midnight_history(post, 320)
    check_receiver_warning(post, 320)
    check_sensor_list(post, 320)
    post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.getElementById('trend-title').scrollIntoView({block:'start', behavior:'instant'});
window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
""",
            "args": [],
        },
    )
    save_capture(output / "sensor-list-phone.png", screenshot(root, session, 320, 1080))
    check_sensor_report(
        post,
        320,
        lambda: save_capture(
            output / "sensor-report-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    check_sensor_times(
        post,
        320,
        lambda: save_capture(
            output / "sensor-times-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    check_sensor_times(
        post,
        320,
        lambda: save_capture(
            output / "sensor-minutes-phone.png", screenshot(root, session, 320, 1080)
        ),
        sensor=8,
    )
    check_sensor_units(
        post,
        320,
        lambda: save_capture(
            output / "sensor-units-phone.png", screenshot(root, session, 320, 1080)
        ),
        lambda: save_capture(
            output / "sensor-guide-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    check_selected_sensors(
        post,
        320,
        lambda: save_capture(
            output / "selected-sensors-phone.png", screenshot(root, session, 320, 1080)
        ),
        lambda: save_capture(
            output / "quiet-sensors-phone.png", screenshot(root, session, 320, 1080)
        ),
        lambda: save_capture(
            output / "sensor-setup-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    check_mesh_outages(
        post,
        320,
        lambda name: save_capture(
            output / f"{name}-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    check_source_counts(
        post,
        320,
        lambda name: save_capture(
            output / f"{name}-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    check_signal_filter(
        post,
        320,
        lambda: save_capture(
            output / "report-search-tips-phone.png",
            screenshot(root, session, 320, 1080),
        ),
    )
    check_scanner_filters(
        post,
        320,
        lambda: save_capture(
            output / "scanner-filters-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    check_sensor_reload(
        post,
        320,
        lambda: save_capture(
            output / "sensor-reload-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    check_sensor_gaps(
        post,
        320,
        lambda: save_capture(
            output / "sensor-gaps-phone.png", screenshot(root, session, 320, 1080)
        ),
        lambda: save_capture(
            output / "sensor-return-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    try:
        phone_height(720)
        check_sensor_report_scroll(post)
    finally:
        phone_height(1080)
    check_sensor_focus_loss(post)
    check_sensor_forced_colors(post)
    check_radio_return(post, 320)
    check_overview_shortcut(post, 320)
    check_radio_swap(post, 320)
    check_radio_swap(post, 320, retune=True)
    check_adapter_press(post, 320)
    check_link_navigation(
        post,
        320,
        lambda: save_capture(
            output / "wifi-connection-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    check_measurement_return(post, 320)
    check_reconnect(post, 320)
    frame_phone_header(post, "#signal-status")
    save_capture(
        output / "disconnected-phone.png", screenshot(root, session, 320, 1080)
    )
    check_path_filter(
        post,
        320,
        lambda: save_capture(
            output / "filtered-paths-phone.png", screenshot(root, session, 320, 1080)
        ),
        lambda: save_capture(
            output / "restore-filter-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    check_peak_visibility(post, 320)
    save_capture(output / "peak-hold-phone.png", screenshot(root, session, 320, 1080))
    check_account_change(post, 320)
    save_capture(output / "access-phone.png", screenshot(root, session, 320, 1080))
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('band-pages', false).shadowRoot;
      requestAnimationFrame(() => {
        const get = id => root.getElementById(id);
        const next = get('overview-band-next');
        next.focus();
        done(get('signal-status').textContent === '2 Wi-Fi adapters found' &&
          get('overview-band-range').textContent === 'Rows 1–3 of 5' &&
          get('overview-band-back').getAttribute('aria-disabled') === 'true' &&
          root.activeElement === next);
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi band pages missing or wrong adapter count")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const next = get('overview-band-next');
      const bars = get('overview-wifi-bars');
      const controls = get('overview-band-pages');
      const meters = [...bars.querySelectorAll('meter')];
      const target = controls.closest('.activity-sheet');
      target.scrollIntoView({block:'center', behavior:'instant'});
      return innerWidth === 320 && root.activeElement === next &&
        next.getAttribute('aria-disabled') === 'true' &&
        get('overview-band-back').getAttribute('aria-disabled') === 'false' &&
        get('overview-band-range').textContent === 'Rows 4–5 of 5' &&
        get('overview-band-range').clientWidth > 0 &&
        get('overview-band-range').scrollWidth <= get('overview-band-range').clientWidth + 1 &&
        meters.map(m => m.value + '/' + m.max).join() === '8/24,12/24' &&
        bars.textContent.includes('6 GHz · Adapter 8') &&
        [...controls.querySelectorAll('button')].every(b => b.offsetWidth >= 44 && b.offsetHeight >= 44) &&
        controls.scrollWidth <= controls.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi overview paging lost focus, clipped or rescaled")
    save_capture(
        output / "wifi-band-pages-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue004")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      return root.activeElement === root.getElementById('wifi-hardware-title') &&
        root.getElementById('wifi-band-filter').value === '5 GHz' &&
        root.getElementById('wifi-hardware-rows').children.length === 2;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Second page missed the matching adapter comparison")
    print("PASS: Wi-Fi band pages keep scale and open both adapters at 320 CSS pixels")
    check_wifi_focus(
        post,
        320,
        lambda: save_capture(
            output / "wifi-restrictions-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    save_capture(
        output / "wifi-comparison-phone.png", screenshot(root, session, 320, 1080)
    )
    post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      root.getElementById('wifi-phy-filter').focus();
    """,
            "args": [],
        },
    )
    press_key(post, "\ue015")  # First radio, numbered zero.
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const filter = get('wifi-phy-filter');
      const bars = [...get('wifi-band-bars').querySelectorAll('meter')];
      get('wifi-inventory-filters').scrollIntoView({block:'center',behavior:'instant'});
      const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
      return root.activeElement === filter && filter.value === '0' &&
        get('wifi-band-filter').value === '2.4 GHz' && bars.length === 1 &&
        bars[0].value === 13 && bars[0].max === 24 &&
        bars[0].closest('li').firstElementChild.textContent === 'Not disabled' &&
        bars[0].getAttribute('aria-label') === '2.4 GHz · Adapter 0: 13 of 14' &&
        bars[0].getAttribute('aria-valuetext').includes('13 frequencies not disabled') &&
        get('wifi-band-scope').textContent === 'Adapter 0 · 2.4 GHz' &&
        get('wifi-band-axis').textContent === 'Scale 0–24 frequencies' &&
        [get('wifi-band-scope'), get('wifi-band-axis'), get('wifi-band-bars')].every(fits) &&
        get('wifi-hardware-rows').children.length === 1 &&
        get('wifi-antenna-rows').rows.length === 1 &&
        [filter,get('wifi-band-filter')].every(el => {
          const box = el.getBoundingClientRect();
          return box.height > 0 && box.left >= 0 && box.right <= innerWidth;
        }) && document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Radio and band selection lost scope, scale or keyboard focus"
        )
    save_capture(
        output / "wifi-radio-filter-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue015")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      return get('wifi-phy-filter').value === '8' && !get('wifi-band-control').hidden &&
        get('wifi-band-filter').value === '2.4 GHz' && get('wifi-band-filter').options.length === 2 &&
        get('wifi-band-bars').querySelector('meter').value === 11 &&
        get('wifi-antennas').hidden && get('wifi-antenna-rows').rows.length === 0;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Antenna counts crossed radios")
    print("PASS: keyboard radio filter kept antenna and frequency reports together")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const meter = get('wifi-band-bars').querySelector('meter');
      get('tab-overview').click();
      for (const id of ['wifi-phy-filter','wifi-band-filter']) {
        const select = get(id);
        select.value = '';
        select.dispatchEvent(new Event('change', {bubbles:true}));
      }
      get('tab-sources').click();
      get('refresh').click();
      requestAnimationFrame(() => requestAnimationFrame(() => {
        done(get('wifi-phy-filter').value === '8' && get('wifi-band-filter').value === '2.4 GHz' &&
          get('wifi-band-bars').querySelector('meter') === meter && meter.value === 11 && meter.max === 24);
      }));
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "A hidden filter or an unchanged refresh replaced the selected band"
        )
    print(
        "PASS: Adapter and band retained the same meter after hidden input and refresh"
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-physical-radios', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('go-sources').click();
        requestAnimationFrame(() => {
          const filter = get('wifi-phy-filter');
          filter.value = '8';
          filter.dispatchEvent(new Event('change'));
          const list = get('wifi-physical-list');
          list.scrollIntoView({block:'center', behavior:'instant'});
          const buttons = [...get('wifi-interface-list').children];
          done(buttons.length === 2 && buttons[0].querySelector('small')?.textContent === 'Allowed on Radio 1' &&
            buttons[1].querySelector('small')?.textContent === 'All radios allowed' &&
            buttons.every(b => {
              const name = document.createRange();
              name.selectNodeContents(b.firstChild);
              const caption = b.querySelector('small').getBoundingClientRect();
              return b.scrollWidth <= b.clientWidth + 1 && b.getBoundingClientRect().right <= innerWidth &&
                caption.top >= name.getBoundingClientRect().bottom + 2 && caption.bottom <= b.getBoundingClientRect().bottom;
            }) &&
            get('wifi-allowed').textContent.startsWith('Allowed on Radio 1.') &&
            filter.selectedOptions[0]?.text === 'Adapter 8' && list.children.length === 2 &&
            list.querySelectorAll('span').length === 3 && list.textContent.includes('4 antennas') &&
            !list.textContent.includes('Adapter 0') && list.clientHeight > 0 &&
            list.getBoundingClientRect().right <= innerWidth && list.scrollWidth <= list.clientWidth + 1 &&
            list.scrollHeight <= list.clientHeight + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Physical radios crossed adapters or lost a frequency range"
        )
    save_capture(
        output / "wifi-physical-radios-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: physical radios and their frequency ranges fit on a narrow phone")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const scenario = {};
      const root = loadFixture('wifi-physical-radios', true, scenario).shadowRoot;
      const get = id => root.getElementById('wifi-' + id);
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      (async () => {
        await frame();
        root.getElementById('go-sources').click();
        await frame();
        const jump = get('view-phy');
        jump.focus();
        if (root.activeElement !== jump) return false;
        scenario.replaced = true;
        root.getElementById('refresh').click();
        await frame();
        await frame();
        const note = get('match-note');
        const box = note.getBoundingClientRect();
        return root.activeElement === get('title') && jump.hidden && get('allowed').hidden &&
          !note.hidden && note.textContent.includes('hasn’t confirmed') &&
          box.top >= 24 && box.bottom <= innerHeight && note.scrollWidth <= note.clientWidth + 1 &&
          get('interface-note').innerText.includes('One local interface') &&
          !get('interface-list').textContent.includes('radio-17') &&
          get('interface-list').textContent.includes('radio-4') &&
          get('select').value === 'Home Assistant:radio-17';
      })().then(done, () => done(false));
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "A replacement kept its previous adapter shortcut or lost focus"
        )
    save_capture(
        output / "wifi-match-pending-phone.png", screenshot(root, session, 320, 1080)
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-interface-groups', true).shadowRoot;
      const get = id => root.getElementById('wifi-' + id);
      requestAnimationFrame(() => {
        root.getElementById('go-sources').click();
        requestAnimationFrame(() => {
          const menu = get('select');
          menu.focus();
          menu.value = 'Home Assistant:wifi2';
          menu.dispatchEvent(new Event('change'));
          get('title').scrollIntoView({block:'start'});
          window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
          const label = get('observer');
          done(root.activeElement === menu && menu.options.length === 3 &&
            menu.options[0].parentElement === menu.options[1].parentElement &&
            menu.options[1].parentElement.label === 'Adapter 0' &&
            menu.options[2].parentElement.label === 'Adapter 8' &&
            label.innerText === 'Home Assistant / Adapter 0 / wifi2' &&
            label.scrollWidth <= label.clientWidth + 1 &&
            get('tx-levels').innerText.includes('14.5') && get('view-phy').hidden);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Wi-Fi source groups lost a sibling, focus or adapter label"
        )
    save_capture(
        output / "wifi-interface-groups-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Wi-Fi interfaces grouped by adapter without a hardware inventory")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-interface-groups', false, {partial:true}).shadowRoot;
      const get = id => root.getElementById('wifi-' + id);
      requestAnimationFrame(() => {
        root.getElementById('go-sources').click();
        requestAnimationFrame(() => {
          const list = get('interface-list');
          const button = list.children[1];
          if (!button) return done(false);
          button.click();
          const menu = get('select');
          const opened = root.activeElement === get('title') && menu.value === 'Home Assistant:wifi1' &&
            menu.selectedOptions[0].parentElement.label === 'Adapter 8' &&
            get('tx-levels').innerText.includes('13.5') && get('view-phy').hidden &&
            get('match-note').innerText.includes('no details for Adapter 8');
          button.focus();
          get('hardware-title').scrollIntoView({block:'start'});
          window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
          done(opened && root.activeElement === button && list.children.length === 3 &&
            button.innerText.includes('No adapter details') && button.getBoundingClientRect().bottom <= innerHeight &&
            [button,list,document.documentElement].every(el => el.scrollWidth <= el.clientWidth + 1));
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("A partial Wi-Fi inventory hid or mislabeled an interface")
    save_capture(
        output / "wifi-partial-inventory-phone.png",
        screenshot(root, session, 320, 1080),
    )
    print(
        "PASS: a partial Wi-Fi inventory kept independent interface readings on a phone"
    )
    for issue, message, filename in (
        ("missingId", "Linux didn’t report a device ID", "wifi-missing-id-phone.png"),
        (
            "unknownPhy",
            "couldn’t read the adapter number",
            "wifi-unknown-phy-phone.png",
        ),
    ):
        if not post(
            "/execute/async",
            {
                "script": """
          const [issue, message, done] = arguments;
          const root = loadFixture('wifi-physical-radios', false, {[issue]:true}).shadowRoot;
          const get = id => root.getElementById('wifi-' + id);
          requestAnimationFrame(() => {
            root.getElementById('go-sources').click();
            requestAnimationFrame(() => {
              get('title').scrollIntoView({block:'start'});
              window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
              const note = get('match-note');
              const summary = get('interface-note');
              const noise = get('noise-value');
              const survey = issue !== 'unknownPhy' || (noise.innerText.includes('95') &&
                noise.getBoundingClientRect().height > 0 && noise.getBoundingClientRect().bottom <= innerHeight);
              const empty = get('empty');
              done(survey && note.innerText.includes(message) &&
                empty.innerText.includes('nearby access points') && empty.scrollWidth <= empty.clientWidth + 1 &&
                note.getBoundingClientRect().bottom <= innerHeight &&
                note.scrollWidth <= note.clientWidth + 1 && get('view-phy').hidden &&
                summary.innerText.includes('One local interface') &&
                summary.scrollWidth <= summary.clientWidth + 1);
            });
          });
        """,
                "args": [issue, message],
            },
        ):
            raise AssertionError(f"Wi-Fi details did not fit for {issue}")
        save_capture(output / filename, screenshot(root, session, 320, 1080))
    print(
        "PASS: an unconfirmed interface lost its adapter shortcut and kept keyboard focus in Wi-Fi channels"
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-adapter-queues', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('go-sources').click();
        requestAnimationFrame(() => {
          const filter = get('wifi-phy-filter');
          filter.value = '8';
          filter.dispatchEvent(new Event('change'));
          get('wifi-adapter-queue-title').focus();
          done(!get('wifi-adapter-queues').open && root.activeElement === get('wifi-adapter-queue-title'));
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Could not focus the adapter queue summary")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const box = root.getElementById('wifi-adapter-queues');
      box.scrollIntoView({block:'center', behavior:'instant'});
      const meter = box.querySelector('meter');
      const values = [...box.querySelectorAll('dd')];
      return box.open && box.querySelectorAll('section').length === 1 &&
        box.querySelector('h4').textContent === 'Adapter 8' && meter.value === 32 && meter.max === 128 &&
        meter.getBoundingClientRect().width > 0 && values.length === 5 &&
        values.every(value => {
          const label = value.previousElementSibling.getBoundingClientRect();
          const rect = value.getBoundingClientRect();
          return rect.right <= innerWidth && (rect.top >= label.bottom || rect.left >= label.right);
        }) && box.scrollWidth <= box.clientWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Adapter queue values or meter clipped after keyboard expansion"
        )
    check_adapter_focus(post, "wifi-adapter-queues")
    save_capture(
        output / "wifi-adapter-queues-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: adapter queue limits and backlog fit on a narrow phone")
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const scenario = {};
      const root = loadFixture('wifi-adapter-queues', true, scenario).shadowRoot;
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      const get = id => root.getElementById(id);
      (async () => {
        await frame();
        get('go-sources').click();
        await frame();
        const radio = get('wifi-phy-filter');
        const band = get('wifi-band-filter');
        const box = get('wifi-adapter-queues');
        radio.value = '0';
        radio.dispatchEvent(new Event('change'));
        band.value = '2.4 GHz';
        band.dispatchEvent(new Event('change'));
        box.open = true;
        band.focus();
        for (const step of ['alone', 'returned', 'removed']) {
          scenario.step = step;
          get('refresh').click();
          await frame();
          await frame();
          if (step === 'removed') {
            if (box.open || radio.value || band.value || root.activeElement !== get('wifi-hardware-title') ||
                !get('wifi-phy-status').textContent.includes('Adapter 0 is no longer listed'))
              throw Error('Removed adapter transferred queue details or lost focus');
            break;
          }
          const options = step === 'alone' ? 2 : 3;
          if (root.activeElement !== band || radio.value !== '0' || band.value !== '2.4 GHz' ||
              radio.options.length !== options || band.options.length !== options ||
              !box.open || box.querySelector('h4').textContent !== 'Adapter 0' ||
              get('wifi-hardware-rows').children.length !== 1)
            throw Error('Lost a filter or queue at ' + step);
        }
        return 'ok';
      })().then(done, error => done(error.message));
    """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(result)
    print("PASS: adapter and band filters survived unrelated hardware changes")
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const scenario = {};
      const root = loadFixture('wifi-adapter-queues', true, scenario).shadowRoot;
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      const get = id => root.getElementById(id);
      (async () => {
        await frame();
        get('go-sources').click();
        await frame();
        for (const [id, value] of [['wifi-phy-filter','0'],['wifi-band-filter','2.4 GHz']]) {
          get(id).value = value;
          get(id).dispatchEvent(new Event('change'));
        }
        get('wifi-band-filter').focus();
        scenario.step = 'lost-band';
        get('refresh').click();
        await frame();
        await frame();
        const link = get('wifi-band-other');
        if (root.activeElement !== get('wifi-hardware-title') ||
            get('wifi-phy-filter').value !== '0' || !get('wifi-band-control').hidden ||
            !get('wifi-band-status').textContent.includes('2.4 GHz. Showing 5 GHz.') || link.hidden)
          throw Error('Missing band fallback changed adapter or lost focus');
        link.focus();
        link.scrollIntoView({block:'center', behavior:'instant'});
        const rect = link.getBoundingClientRect();
        if (root.activeElement !== link || rect.height < 44 || rect.left < 0 ||
            rect.right > innerWidth || link.scrollWidth > link.clientWidth + 1)
          throw Error('Missing band action clipped or hard to reach');
        return 'ok';
      })().then(done, error => done(error.message));
    """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "wifi-missing-band-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      return root.activeElement === get('wifi-band-filter') &&
        get('wifi-band-filter').value === '2.4 GHz' && !get('wifi-phy-filter').value &&
        get('wifi-hardware-rows').children.length === 1 &&
        get('wifi-band-bars').textContent.includes('Adapter 8') &&
        get('wifi-band-other').hidden && !get('wifi-band-status').textContent;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Missing band action selected the wrong adapter or band")
    print("PASS: missing band opened across adapters by keyboard")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-narrow-widths', true).shadowRoot;
      requestAnimationFrame(() => {
        root.getElementById('go-sources').click();
        requestAnimationFrame(() => {
          const widths = root.querySelector('#wifi-hardware-rows .narrow-widths');
          if (!widths) return done(false);
          widths.scrollIntoView({block:'center', behavior:'instant'});
          const values = [...widths.querySelectorAll('dd')];
          done(values.length === 5 && values[0].textContent === '24 of 24' &&
            values[4].textContent === '1 of 24' && values.every(value => {
              const label = value.previousElementSibling.getBoundingClientRect();
              const rect = value.getBoundingClientRect();
              return rect.height > 0 && label.left >= 0 && rect.right <= innerWidth &&
                label.right <= rect.left;
            }) && widths.scrollWidth <= widths.clientWidth + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Narrow channel widths or frequency counts clipped on a phone"
        )
    save_capture(
        output / "wifi-narrow-widths-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: narrow width counts fit on a phone")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const limits = root.querySelector('#wifi-hardware-rows dl');
      limits.scrollIntoView({block:'center',behavior:'instant'});
      const box = limits.getBoundingClientRect();
      return limits.textContent.includes('Lowest at 2 frequencies') &&
        limits.textContent.includes('Highest at 902.501 MHz') &&
        limits.textContent.includes('Highest at 905.5 MHz') &&
        box.top >= 40 && box.bottom <= innerHeight &&
        [...limits.querySelectorAll('small')].every(node => node.scrollWidth <= node.clientWidth + 1 &&
          node.getBoundingClientRect().right <= innerWidth);
    """,
            "args": [],
        },
    ):
        raise AssertionError("Wi-Fi limit frequencies missing or clipped")
    save_capture(
        output / "wifi-limit-centers-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Wi-Fi limit frequencies and ties fit on a phone")
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[arguments.length - 1];
          const root = loadFixture('wifi-limits', true).shadowRoot;
          requestAnimationFrame(() => {
            root.getElementById('go-sources').click();
            requestAnimationFrame(() => {
              const limits = root.getElementById('wifi-survey-limits');
              const survey = root.getElementById('wifi-survey');
              survey.scrollIntoView({block:'center', behavior:'instant'});
              const box = survey.getBoundingClientRect();
              const rows = [...limits.querySelectorAll('dl > div')];
              done(!limits.hidden && limits.querySelector('h4').textContent === 'Adapter 2 power limits' &&
                rows.length === 2 && rows[0].lastElementChild.textContent === '17.5 dBm' &&
                rows[1].lastElementChild.textContent === '-6 dBm' &&
                root.getElementById('wifi-noise-value').textContent === '-92 dBm' &&
                box.top >= 40 && box.bottom <= innerHeight && survey.scrollWidth <= survey.clientWidth + 1 &&
                rows.every(row => row.firstElementChild.getBoundingClientRect().right <=
                  row.lastElementChild.getBoundingClientRect().left && row.getBoundingClientRect().right <= innerWidth));
            });
          });
        """,
            "args": [],
        },
    ):
        raise AssertionError("Operating channel limits missing or clipped on a phone")
    save_capture(
        output / "wifi-survey-limits-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: operating channel limits and noise fit together on a phone")
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[arguments.length - 1];
          const root = loadFixture('wifi-group-limits', true).shadowRoot;
          requestAnimationFrame(() => {
            root.getElementById('go-sources').click();
            requestAnimationFrame(() => {
              const limits = root.getElementById('wifi-survey-limits');
              const survey = root.getElementById('wifi-survey');
              const table = limits.querySelector('table');
              if (!table) return done(false);
              survey.scrollIntoView({block:'center', behavior:'instant'});
              const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
              const cells = [...table.querySelectorAll('tbody :is(th,td)')];
              const font = el => parseFloat(getComputedStyle(el).fontSize);
              const rows = [...table.tBodies[0].rows];
              const line = el => {
                const range = document.createRange();
                range.selectNodeContents(el);
                return range.getClientRects().length === 1;
              };
              done(innerWidth === 320 && parseFloat(getComputedStyle(document.documentElement).fontSize) >= 20 &&
                root.activeElement?.id === 'wifi-title' && !survey.hidden && !limits.hidden &&
                table.getAttribute('aria-label') === 'Adapter 2 power limits' &&
                table.querySelectorAll('th[scope=col]').length === 3 && rows.length === 4 &&
                rows.every(row => row.cells[0].scope === 'row') &&
                rows.map(row => row.cells[1].textContent + '/' + row.cells[2].textContent).join('|') ===
                  '12/Unknown|17.5/-6|Unknown/0|20/Unknown' &&
                [document.documentElement,survey,limits,table,...cells].every(fits) && cells.every(line) &&
                font(table) >= 15 && [...table.tHead.rows[0].cells].every(th => font(th) <= font(table)) &&
                limits.getBoundingClientRect().top >= 40 && limits.getBoundingClientRect().bottom <= innerHeight &&
                root.getElementById('wifi-channel-noise').querySelectorAll('dd').length === 4);
            });
          });
        """,
            "args": [],
        },
    ):
        raise AssertionError(
            "In-use channel limits clipped, wrapped or changed frequency"
        )
    save_capture(
        output / "wifi-group-limits-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: power limits by in-use frequency at 320 CSS pixels and 125% text")
    if not post(
        "/execute/async",
        {
            "script": """
          const done = arguments[arguments.length - 1];
          const root = loadFixture('wifi-setting-limits', true).shadowRoot;
          const get = id => root.getElementById(id);
          requestAnimationFrame(() => {
            // This home has live Bluetooth activity but only Wi-Fi settings.
            if (get('go-sources').textContent !== 'View Bluetooth') return done(false);
            get('go-sources').click();
            if (root.activeElement !== get('ble-title')) return done(false);
            get('ble-title').nextElementSibling.click();
            const link = get('wifi-tx-link');
            if (!link.checkVisibility() || link.offsetHeight < 44 ||
                link.textContent !== 'View power setting for Home Assistant / radio-17') return done(false);
            link.click();
            requestAnimationFrame(() => {
              const settings = get('wifi-tx');
              const levels = get('wifi-tx-levels');
              const issue = get('wifi-survey-issue');
              settings.scrollIntoView({block:'center', behavior:'instant'});
              const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
              const terms = [...levels.querySelectorAll('dt')];
              const values = [...levels.querySelectorAll('dd')];
              const aligned = (el,i) => {
                const range = document.createRange();
                range.selectNodeContents(el);
                const box = el.getBoundingClientRect();
                return terms[i].nextElementSibling === el && range.getClientRects().length === 1 &&
                  Math.abs(box.right - values[0].getBoundingClientRect().right) < 1 &&
                  terms[i].getBoundingClientRect().right < box.left;
              };
              done(innerWidth === 320 && parseFloat(getComputedStyle(document.documentElement).fontSize) >= 20 &&
                root.activeElement?.id === 'wifi-title' && !settings.hidden && !issue.hidden &&
                [...levels.querySelectorAll('span')].map(el => el.textContent).join('|') ===
                  'Control frequency 5,975 MHz|Width 80 MHz' &&
                terms.map(el => el.textContent).join('|') === 'Transmit setting|Transmit limit|Power spectral density limit' &&
                values.map(el => el.textContent).join('|') === '12.5 dBm|17.5 dBm|-6 dBm' && values.every(aligned) &&
                issue.textContent.includes('can’t report busy time') &&
                ['wifi-noise','wifi-survey-limits','wifi-busy-viz'].every(id => get(id).hidden) &&
                [document.documentElement,settings,levels,issue,...levels.querySelectorAll('span'),...terms,...values].every(fits) &&
                settings.getBoundingClientRect().top >= 40 && settings.getBoundingClientRect().bottom <= innerHeight);
            });
          });
        """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Control frequency limits clipped or confused with settings or activity"
        )
    save_capture(
        output / "wifi-setting-limits-phone.png", screenshot(root, session, 320, 1080)
    )
    print(
        "PASS: control frequency limits without a survey at 320 CSS pixels and 125% text"
    )
    for fixture, selector, expected in (
        (
            "wifi-map",
            ".channel-frequencies",
            [
                ["5260.001", "Listed"],
                [
                    "5280",
                    [
                        "Disabled",
                        "Starting a transmission is restricted",
                        "Radar check required",
                    ],
                ],
                ["5300", "Also on adapter 8"],
            ],
        ),
        (
            "wifi-rules",
            ".width-frequencies",
            [
                ["902.501", "1, 2, 4, 8, 16"],
                ["915.5", "1"],
                ["927.5", "1, 2, 4, 8, 16"],
            ],
        ),
        (
            "wifi-rules",
            ".restriction-frequencies",
            [
                ["915.5", ["No 4 MHz channels", "No 8 MHz channels"]],
                ["916.5", "No primary channel below 1 GHz (S1G)"],
            ],
        ),
        (
            "wifi-radar",
            ".radar-frequencies",
            [
                ["5260.001", "Check required 0 ms", "60 s"],
                ["5280", "Unavailable 2\u00a0min 5\u00a0s", "Unknown"],
                ["5300", "Check passed 2\u00a0h 15\u00a0min", "600 s"],
                ["5320", "Unknown", "60 s"],
            ],
        ),
        (
            "wifi-limits",
            ".power-frequencies",
            [
                ["5955", "12", "Unknown"],
                ["5975", "17.5", "-6"],
                ["5995", "Unknown", "0"],
                ["6015", "20", "Unknown"],
            ],
        ),
    ):
        if not post(
            "/execute/async",
            {
                "script": """
          const done = arguments[arguments.length - 1];
          const root = loadFixture(arguments[0], true).shadowRoot;
          requestAnimationFrame(() => {
            root.getElementById('go-sources').click();
            requestAnimationFrame(() => {
              const summary = root.querySelector(arguments[1] + ' summary');
              if (!summary) return done(false);
              summary.focus();
              done(root.activeElement === summary && summary.getBoundingClientRect().height >= 44);
            });
          });
        """,
                "args": [fixture, selector],
            },
        ):
            raise AssertionError(f"{fixture} details not keyboard accessible")
        press_key(post, "\ue007")
        if not post(
            "/execute/async",
            {
                "script": """
          const done = arguments[arguments.length - 1];
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const details = root.querySelector(arguments[0]);
          const expected = arguments[1];
          const inspect = () => requestAnimationFrame(() => {
            details.scrollIntoView({block:'center',behavior:'instant'});
            const box = details.getBoundingClientRect();
            const rows = [...details.querySelectorAll('tbody tr')];
            const summary = details.querySelector('summary');
            const values = rows.map(row => [...row.cells].map((cell, index) => {
              if (!index) return cell.textContent.replaceAll(',', '');
              const labels = [...cell.querySelectorAll('ul > li')];
              return labels.length ? labels.map(label => label.textContent) : cell.textContent;
            }));
            const words = document.createTreeWalker(details.querySelector('table'), NodeFilter.SHOW_TEXT);
            const range = document.createRange();
            while (words.nextNode()) {
              const node = words.currentNode;
              for (const match of node.data.matchAll(/[^ \\n]+/g)) {
                range.setStart(node, match.index);
                range.setEnd(node, match.index + match[0].length);
                if (range.getClientRects().length !== 1) return done(false);
              }
            }
            done(details.open && root.activeElement === summary &&
              parseFloat(getComputedStyle(summary).outlineOffset) <= -2 &&
              details.querySelectorAll('thead th[scope="col"]').length === expected[0].length &&
              rows.every(row => row.querySelector('th[scope="row"]')) &&
              JSON.stringify(values) === JSON.stringify(expected) &&
              box.top >= 40 && box.bottom <= innerHeight &&
              rows.every(row => row.scrollWidth <= row.clientWidth + 1 && row.getBoundingClientRect().right <= innerWidth));
          });
          if (details.querySelector('table')) inspect();
          else details.addEventListener('toggle', inspect, {once:true});
        """,
                "args": [selector, expected],
            },
        ):
            raise AssertionError(
                f"{fixture} frequency details missing, split or clipped on a phone"
            )
        capture = f"wifi{selector}" if fixture == "wifi-rules" else fixture
        save_capture(
            output / f"{capture}-phone.png", screenshot(root, session, 320, 1080)
        )
        print(f"PASS: {capture} frequency details opened by keyboard on a phone")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('ble-slots', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('ble-count-link').click();
        requestAnimationFrame(() => {
          const link = get('ble-slots-link');
          link.focus();
          link.scrollIntoView({block:'center', behavior:'instant'});
          const rect = link.getBoundingClientRect();
          done(root.activeElement === link && rect.height >= 44 && rect.left >= 0 &&
            rect.right <= innerWidth && link.scrollWidth <= link.clientWidth + 1 &&
            get('ble-connections').textContent.includes('1 of 2 had a free slot at last check.') &&
            [...get('scanner-summary').querySelectorAll('dd')].every(cell => cell.scrollWidth <= cell.clientWidth + 1));
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Bluetooth slot summary or link clipped on a phone")
    save_capture(
        output / "bluetooth-slots-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const table = root.getElementById('paths-table');
      const free = root.querySelector('[data-scanner-slots="free"]');
      const full = root.querySelector('[data-scanner-slots="full"]');
      const box = free.querySelector('.scanner-details').getBoundingClientRect();
      const bounds = table.getBoundingClientRect();
      return root.activeElement === table && free.textContent.includes('USB adapter') &&
        free.textContent.includes('Free slots at last check 2 of 4') &&
        full.textContent.includes('Free slots at last check 0 of 3') &&
        free.textContent.includes('Connection attempts in progress 0') &&
        full.textContent.includes('Connection attempts in progress 1') &&
        box.top >= Math.max(40, bounds.top) - 1 && box.bottom <= Math.min(innerHeight, bounds.bottom) + 1 &&
        table.scrollWidth <= table.clientWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Bluetooth slot link missed the scanner with capacity")
    save_capture(
        output / "bluetooth-free-slots-phone.png", screenshot(root, session, 320, 1080)
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('ble-mixed-scanners', false).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('ble-count-link').click();
        requestAnimationFrame(() => {
          const activity = get('ble-reported-link');
          const slots = get('ble-slots-link');
          activity.focus();
          get('ble-title').scrollIntoView({block:'start'});
          window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
          done(root.activeElement === activity && get('scanner-summary').hidden &&
            get('ble-activity-link').hidden && [activity,slots].every(link => {
              const box = link.getBoundingClientRect();
              return get('ble-reporting').innerText === 'Scanners reporting' &&
                link.getAttribute('aria-label').includes('reported by 1 of 2 scanners') &&
                link.lastElementChild.innerText === '1 of 2' && box.height >= 44 &&
                link.firstElementChild.getBoundingClientRect().right < link.lastElementChild.getBoundingClientRect().left &&
                box.left >= 0 && box.right <= innerWidth && box.bottom <= innerHeight &&
                link.scrollWidth <= link.clientWidth + 1;
            }));
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Mixed Bluetooth scanner links clipped or showed totals")
    save_capture(
        output / "bluetooth-mixed-scanners-phone.png",
        screenshot(root, session, 320, 1080),
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const table = root.getElementById('paths-table');
      const paused = table.querySelector('[data-scanner-activity]');
      const box = paused.querySelector('.scanner-details').getBoundingClientRect();
      const bounds = table.getBoundingClientRect();
      return root.activeElement === table && paused.textContent.includes('USB adapter') &&
        paused.textContent.includes('Paused while connecting') &&
        !paused.hasAttribute('data-scanner-slots') &&
        box.top >= Math.max(40, bounds.top) - 1 && box.bottom <= Math.min(innerHeight, bounds.bottom) + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Mixed scanner shortcut missed the paused USB adapter")
    print(
        "PASS: mixed Bluetooth scanner reports kept individual activity and slot links"
    )
    print("PASS: Bluetooth slot shortcut opened the available scanner by keyboard")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('ble-groups', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('ble-count-link').click();
        requestAnimationFrame(() => {
          const link = get('ble-group-link');
          link.focus();
          link.scrollIntoView({block:'center', behavior:'instant'});
          const rect = link.getBoundingClientRect();
          done(root.activeElement === link && rect.height >= 44 && rect.left >= 0 &&
            rect.right <= innerWidth && link.scrollWidth <= link.clientWidth + 1 &&
            get('ble-group').textContent.includes('Group 2 of 2') &&
            get('ble-group').scrollWidth <= get('ble-group').clientWidth + 1 &&
            get('ble-reporting').innerText === 'Reporting in this group' &&
            [get('ble-reported-link'),get('ble-slots-link')].every(button =>
              button.getAttribute('aria-label')?.endsWith('1 of 2 scanners in group 2 of 2') &&
              button.getBoundingClientRect().height >= 44 && button.scrollWidth <= button.clientWidth + 1 &&
              button.firstElementChild.getBoundingClientRect().right < button.lastElementChild.getBoundingClientRect().left) &&
            get('scanner-summary').hidden);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Bluetooth group summary or link clipped on a phone")
    save_capture(
        output / "bluetooth-groups-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const table = root.getElementById('paths-table');
      const scanner = root.querySelector('[data-scanner-group]');
      return root.activeElement === table && scanner.textContent.includes('BLE scanner 17') &&
        table.scrollWidth <= table.clientWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Bluetooth group link missed the scanner")
    print("PASS: Bluetooth scanner group opened by keyboard on a phone")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const slots = root.getElementById('ble-slots-link');
      slots.focus();
      return root.activeElement === slots;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Group connection slots could not receive focus")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const table = root.getElementById('paths-table');
      const scanner = table.querySelector('[data-scanner-group][data-scanner-slots="free"]');
      const box = scanner.querySelector('.scanner-details').getBoundingClientRect();
      const bounds = table.getBoundingClientRect();
      return root.activeElement === table && scanner.textContent.includes('BLE scanner 17') &&
        scanner.textContent.includes('Free slots at last check 2 of 3') &&
        box.top >= Math.max(40, bounds.top) - 1 && box.bottom <= Math.min(innerHeight, bounds.bottom) + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Group slot shortcut missed the available proxy")
    print("PASS: Bluetooth group slot count opened the available proxy by keyboard")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const link = root.getElementById('ble-tx-link');
      link.focus();
      return root.activeElement === link && link.getBoundingClientRect().height >= 44 &&
        link.scrollWidth <= link.clientWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Bluetooth TX link clipped on a phone")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const table = root.getElementById('paths-table');
      const scanner = root.querySelector('[data-scanner-tx]');
      const box = scanner.querySelector('.scanner-details').getBoundingClientRect();
      const bounds = table.getBoundingClientRect();
      return root.activeElement === table && scanner.textContent.includes('BLE scanner 18') &&
        scanner.textContent.includes('Received signal -68 dBm') &&
        scanner.textContent.includes('Device TX power 0 dBm') &&
        box.top >= Math.max(40, bounds.top) - 1 && box.bottom <= Math.min(innerHeight, bounds.bottom) + 1 &&
        table.scrollWidth <= table.clientWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Bluetooth TX shortcut missed the device power reading")
    save_capture(
        output / "bluetooth-group-tx-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Bluetooth TX shortcut found the grouped reading on a phone")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('ble-contributors', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('ble-count-link').click();
        requestAnimationFrame(() => {
          get('ble-previous').click();
          const control = get('ble-cursor');
          const output = get('ble-readout');
          output.scrollIntoView({block:'center', behavior:'instant'});
          const box = output.getBoundingClientRect();
          done(root.activeElement === control && control.value === '1' &&
            output.textContent.replaceAll(String.fromCharCode(160), ' ').includes('17 reports from 17 scanners') &&
            output.textContent.includes('Scanner coverage changed') &&
            output.textContent === control.getAttribute('aria-valuetext') &&
            box.top >= 40 && box.bottom <= innerHeight && output.scrollWidth <= output.clientWidth + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Bluetooth chart missed a contributor change or clipped its readout"
        )
    save_capture(
        output / "bluetooth-contributors-phone.png",
        screenshot(root, session, 320, 1080),
    )
    print("PASS: Bluetooth chart showed 17 contributors at the selected handoff")
    press_key(post, "\ue012")  # Left, before the handoff
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const control = root.getElementById('ble-cursor');
      const output = root.getElementById('ble-readout');
      const text = output.textContent.replaceAll(String.fromCharCode(160), ' ');
      return control.value === '0' && text.includes('17 reports') &&
        text.includes('2 without a matching scanner') && !text.includes('from 17 scanners') &&
        root.querySelectorAll('#ble-signal polygon.trend-point').length === 2 &&
        root.getElementById('ble-history-note').textContent.includes('Diamonds') &&
        output.textContent === control.getAttribute('aria-valuetext') &&
        output.scrollWidth <= output.clientWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Bluetooth chart lost the unmatched reports before a handoff"
        )
    save_capture(
        output / "bluetooth-unmatched-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Bluetooth chart distinguished unmatched reports from scanner counts")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('ble-partial-group', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('ble-count-link').click();
        requestAnimationFrame(() => {
          const note = get('ble-group');
          const link = get('ble-group-link');
          link.focus();
          link.scrollIntoView({block:'center', behavior:'instant'});
          done(root.activeElement === link && note.textContent.includes('17 of 18 scanners') &&
            note.textContent.includes('Showing 1 in group 2 of 2') &&
            get('ble-reported-link').getAttribute('aria-label') === 'Activity reported by 1 scanner in group 2 of 2' &&
            get('ble-slots-link').hidden && get('scanner-summary').hidden &&
            get('coverage-rows').textContent.includes('Partial check') &&
            note.getBoundingClientRect().top >= 40 && link.getBoundingClientRect().height >= 44 &&
            [link,note].every(node => node.scrollWidth <= node.clientWidth + 1));
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Incomplete Bluetooth groups missing or clipped")
    save_capture(
        output / "bluetooth-partial-group-phone.png",
        screenshot(root, session, 320, 1080),
    )
    print(
        "PASS: partial Bluetooth groups separated visible and available scanners on a phone"
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const scenario = {};
      const root = loadFixture('ble-groups', true, scenario).shadowRoot;
      const get = id => root.getElementById(id);
      get('refresh').addEventListener('click', () => {
        if (scenario.firstGroup) scenario.replaced = true;
        scenario.firstGroup = true;
      }, {capture:true});
      requestAnimationFrame(() => {
        get('tab-sources').click();
        requestAnimationFrame(() => {
          get('path-filter').focus();
          done(root.activeElement === get('path-filter'));
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Scanner search could not receive focus")
    for key in "scanner 1":
        press_key(post, key)
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const status = root.getElementById('path-count');
      status.scrollIntoView({block:'center', behavior:'instant'});
      return root.getElementById('paths-table').hidden &&
        status.textContent.includes('next scanner group') &&
        status.scrollWidth <= status.clientWidth + 1 &&
        document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Scanner 1 matched scanner 17 or the rotation notice clipped"
        )
    save_capture(
        output / "scanner-search-wait-phone.png", screenshot(root, session, 320, 1080)
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      get('refresh').click();
      requestAnimationFrame(() => requestAnimationFrame(() => {
        const rows = root.querySelectorAll('#coverage-rows tr:not([hidden])');
        get('path-count').scrollIntoView({block:'center', behavior:'instant'});
        done(root.activeElement === get('path-filter') && get('path-filter').value === 'scanner 1' &&
          rows.length === 1 && rows[0].dataset.scannerAlias === 'BLE scanner 1' &&
          !get('scanner-search-change').textContent && get('scanner-search-dismiss').hidden &&
          Math.abs(get('scanner-review-open').getBoundingClientRect().top - get('path-clear').getBoundingClientRect().top) < 1 &&
          get('paths-note').textContent.includes('Group 1 of 2') &&
          !get('paths-table').hidden && get('paths-table').scrollWidth <= get('paths-table').clientWidth + 1);
      }));
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Scanner search lost the query, focus or exact report after rotation"
        )
    save_capture(
        output / "scanner-search-match-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: scanner search followed the exact number through a group change")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      get('refresh').click();
      requestAnimationFrame(() => requestAnimationFrame(() => {
        const note = get('scanner-search-change'), dismiss = get('scanner-search-dismiss');
        const field = get('path-filter');
        note.scrollIntoView({block:'center', behavior:'instant'});
        done(root.activeElement === field && field.value === 'scanner 1' &&
          note.innerText.includes('Scanner 1 may now') && field.getAttribute('aria-describedby').includes(note.id) &&
          get('path-count').getBoundingClientRect().bottom <= note.getBoundingClientRect().top &&
          dismiss.getBoundingClientRect().height >= 44 &&
          dismiss.getBoundingClientRect().bottom <= get('paths-table').getBoundingClientRect().top &&
          [note, dismiss, get('scanner-search-notice')].every(el => el.scrollWidth <= el.clientWidth + 1) &&
          document.documentElement.scrollWidth <= innerWidth + 1);
      }));
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Scanner change notice lost focus or clipped the live result"
        )
    save_capture(
        output / "scanner-search-change-phone.png", screenshot(root, session, 320, 1080)
    )
    for _ in range(3):  # Review scanner, Clear filter, Dismiss
        press_key(post, "\ue004")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      return root.activeElement === get('path-filter') && get('path-filter').value === 'scanner 1' &&
        !get('scanner-search-change').textContent && get('scanner-search-dismiss').hidden &&
        root.querySelector('#coverage-rows tr:not([hidden])')?.dataset.scannerAlias === 'BLE scanner 1';
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Dismissing the scanner notice lost the query, focus or result"
        )
    print(
        "PASS: scanner search aligned Review and Clear, warned about number reuse and kept the keyboard search"
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const scenario = {};
      const root = loadFixture('ble-groups', true, scenario).shadowRoot;
      const get = id => root.getElementById(id);
      get('refresh').addEventListener('click', () => { scenario.firstGroup = true; }, {capture:true,once:true});
      requestAnimationFrame(() => {
        get('tab-sources').click();
        requestAnimationFrame(() => {
          const open = get('scanner-review-open');
          open.focus();
          done(root.activeElement === open && open.getBoundingClientRect().height >= 44 &&
            open.scrollWidth <= open.clientWidth + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Scanner review could not receive focus")
    press_key(post, "\ue007")
    review_checks = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const review = get('scanner-review');
      const held = review.innerText;
      get('refresh').click();
      requestAnimationFrame(() => requestAnimationFrame(() => {
        const back = get('scanner-review-close');
        done({
          focus: root.activeElement === back, touch: back.getBoundingClientRect().height >= 44,
          hidden: get('path-live').hidden, rotated: get('ble-group').textContent.includes('Group 1 of 2'),
          stable: held === review.innerText, group: held.includes('Group 2 of 2'),
          scanners: held.includes('BLE scanner 17') && held.includes('BLE scanner 18'),
          age: held.includes('Report age at capture') && !held.includes(' ago'),
          top: get('coverage-title').getBoundingClientRect().top >= 40,
          bottom: review.getBoundingClientRect().bottom <= innerHeight,
          width: review.scrollWidth <= review.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth + 1,
        });
      }));
    """,
            "args": [],
        },
    )
    if not review_checks or not all(review_checks.values()):
        raise AssertionError(
            f"Held scanner group failed during rotation: {review_checks}"
        )
    save_capture(
        output / "scanner-review-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue00c")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      return root.activeElement === get('scanner-review-open') && !get('path-live').hidden &&
        !get('scanner-review-rows').childElementCount && get('paths-note').textContent.includes('Group 1 of 2');
    """,
            "args": [],
        },
    ):
        raise AssertionError("Escape did not return to the latest scanner group")
    print(
        "PASS: held scanner review survived rotation and returned to live reports by keyboard"
    )
    boundary = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const scenario = {};
      const root = loadFixture('ble-groups', true, scenario).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('tab-sources').click();
        requestAnimationFrame(() => {
          get('scanner-review-open').click();
          const table = get('scanner-review-rows').querySelector('table');
          const readings = table?.innerText;
          scenario.singleList = true;
          get('refresh').click();
          requestAnimationFrame(() => requestAnimationFrame(() => {
            const review = get('scanner-review');
            review.scrollIntoView({block:'center', behavior:'instant'});
            const box = review.getBoundingClientRect();
            done({
              focus: root.activeElement === get('scanner-review-close'),
              stable: !!table?.isConnected && table.innerText === readings && readings.includes('BLE scanner 17'),
              changed: get('scanner-review-change').innerText.includes('18 to 16 scanners'),
              live: get('ble-group').hidden && get('path-live').hidden,
              top: box.top >= document.querySelector('.fixture').getBoundingClientRect().bottom,
              bottom: box.bottom <= innerHeight,
              width: review.scrollWidth <= review.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth + 1,
            });
          }));
        });
      });
    """,
            "args": [],
        },
    )
    if not boundary or not all(boundary.values()):
        raise AssertionError(f"Scanner comparison lost when groups ended: {boundary}")
    save_capture(
        output / "scanner-list-boundary-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue00c")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const rows = root.querySelectorAll('#coverage-rows [data-review-scanner]:not([hidden])');
      return root.activeElement === get('scanner-review-open') && !get('path-live').hidden &&
        !get('scanner-review-rows').childElementCount && !get('scanner-review-change').textContent &&
        rows.length === 16 && rows[15].dataset.scannerAlias === 'BLE scanner 16';
    """,
            "args": [],
        },
    ):
        raise AssertionError("Escape did not return to the single live scanner list")
    print(
        "PASS: scanner comparison stayed open when the live list shrank from 18 to 16"
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('ble-local-pair', false).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('tab-sources').click();
        requestAnimationFrame(() => {
          const active = get('ble-active'), passive = get('ble-passive');
          active.focus();
          get('ble-activity').scrollIntoView({block:'center',behavior:'instant'});
          done(innerWidth === 320 && root.activeElement === active &&
            active.textContent === 'Active · 1' && passive.textContent === 'Passive · 1' &&
            [active,passive].every(button => button.getBoundingClientRect().height >= 44 &&
              button.scrollWidth <= button.clientWidth + 1 &&
              button.getAttribute('aria-label').startsWith(button.textContent)) &&
            document.documentElement.scrollWidth <= innerWidth + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Active and passive scan modes were missing or clipped")
    if not check_panel("""
      const stats = get('ble-stats');
      const readings = [...stats.querySelectorAll('dd')];
      const edge = stats.getBoundingClientRect().right;
      return readings.length === 4 && readings.every(value => {
        const label = value.previousElementSibling;
        const text = label.getBoundingClientRect();
        const number = value.getBoundingClientRect();
        const range = document.createRange();
        range.selectNodeContents(value);
        return Math.abs(number.right - edge) <= 1 && text.right + 6 <= number.left &&
          Math.abs(text.top - number.top) <= 2 && label.scrollWidth <= label.clientWidth + 1 &&
          range.getClientRects().length === 1;
      });
    """):
        raise AssertionError(
            "Bluetooth readings lost alignment or split a number from its unit"
        )
    press_key(post, "\ue004")  # Tab
    if not check_panel("""
      const active = get('ble-active').getBoundingClientRect();
      const passive = get('ble-passive').getBoundingClientRect();
      return root.activeElement === get('ble-passive') && active.top >= 40 &&
        passive.bottom <= innerHeight && active.right + 6 <= passive.left;
    """):
        raise AssertionError("Scan mode links overlap or lost keyboard focus")
    save_capture(
        output / "scanner-modes-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")  # Enter
    if not check_panel("""
      const reports = get('paths-table');
      const scanner = reports.querySelector('[data-scan-mode="passive"]');
      const box = scanner.querySelector('.scanner-details').getBoundingClientRect();
      const bounds = reports.getBoundingClientRect();
      return root.activeElement === reports && scanner.textContent.includes('BLE scanner 2') &&
        scanner.textContent.includes('Mode at check Passive') &&
        box.top >= Math.max(40, bounds.top) - 1 && box.bottom <= Math.min(innerHeight, bounds.bottom) + 1;
    """):
        raise AssertionError("Passive scan shortcut missed the USB adapter")
    print("PASS: active and passive scan counts and keyboard navigation at 320px")
    if not check_panel("""
      const open = get('scanner-review-open');
      open.focus();
      return root.activeElement === open && open.textContent === 'Compare scanners' &&
        open.getBoundingClientRect().height >= 44 && open.scrollWidth <= open.clientWidth + 1;
    """):
        raise AssertionError("Two local Bluetooth adapters could not be compared")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const table = get('scanner-review-rows').querySelector('table');
      const readings = Object.fromEntries([...table.tBodies[0].rows].map(row =>
        [row.querySelector('th[scope="row"]').textContent, [...row.cells].slice(1).map(cell => cell.textContent).join('|')]));
      return root.activeElement === get('scanner-review-close') &&
        table.querySelectorAll('th[scope="col"]').length === 3 &&
        readings.Adapter === 'UART|USB' && readings['Free slots'] === '0 of 3|—' &&
        readings['Attempts in progress'] === '1|—' &&
        readings.Scanning === 'Yes|Yes' && readings['Reports chosen'] === '14|0' &&
        readings['With signal strength'] === '9|0' &&
        !('Report chosen' in readings) && get('scanner-review-rows').textContent.includes('one report per address') &&
        readings['Device TX power'] === '0 dBm|—' && readings['Received signal'] === '-55 dBm|—' &&
        [...table.querySelectorAll('th,td')].every(cell => {
          if (cell.scrollWidth > cell.clientWidth + 1) return false;
          // A narrow cell can fit its box while wrapping a word onto two lines.
          const range = document.createRange();
          for (const word of cell.textContent.matchAll(/[^ ]+/g)) {
            range.setStart(cell.firstChild, word.index);
            range.setEnd(cell.firstChild, word.index + word[0].length);
            if (range.getClientRects().length > 1) return false;
          }
          return true;
        }) && table.getBoundingClientRect().bottom <= innerHeight &&
        document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Scanner comparison clipped or mixed up the two adapters")
    save_capture(
        output / "scanner-comparison-phone.png", screenshot(root, session, 320, 1080)
    )
    print(
        "PASS: UART and USB scanner comparison kept zeros and missing measurements distinct"
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('ble-signal-coverage', false).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('tab-sources').click();
        requestAnimationFrame(() => {
          const link = get('ble-signal-gap-link');
          link.focus();
          link.scrollIntoView({block:'center',behavior:'instant'});
          done(root.activeElement === link && link.getBoundingClientRect().height >= 44 &&
            link.scrollWidth <= link.clientWidth + 1 &&
            get(link.getAttribute('aria-describedby')).textContent.includes('3 of 5 addresses'));
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Bluetooth signal coverage shortcut missing or clipped")
    press_key(post, "\ue007")
    if not check_panel("""
      const reports = get('paths-table');
      const first = reports.querySelector('[data-scanner-gap]');
      const details = first.querySelector('.scanner-details');
      const box = details.getBoundingClientRect(), bounds = reports.getBoundingClientRect();
      const counts = [...details.querySelectorAll('dd')].slice(0, 2);
      return root.activeElement === reports && first.dataset.scannerAlias === 'BLE scanner 1' &&
        counts.every(value => Math.abs(value.getBoundingClientRect().right - box.right) <= 1) &&
        details.textContent.includes('Reports chosen in the last minute 3') &&
        details.textContent.includes('With signal strength 2') &&
        details.textContent.includes('Missing from latest report') && !details.textContent.includes('dBm') &&
        box.top >= Math.max(40, bounds.top) - 1 && box.bottom <= Math.min(innerHeight, bounds.bottom) + 1 &&
        details.scrollWidth <= details.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth + 1;
    """):
        raise AssertionError("Scanner signal coverage shortcut lost the latest report")
    save_capture(
        output / "scanner-signal-coverage-phone.png",
        screenshot(root, session, 320, 1080),
    )
    print("PASS: scanner signal coverage kept earlier readings separate at 320px")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('ble-signal-coverage', true, {earlierSignal:true}).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('tab-sources').click();
        requestAnimationFrame(() => {
          get('ble-signal-gap-link').click();
          const details = get('coverage-rows').querySelector('.scanner-details');
          const earlier = details.querySelector('.scanner-earlier');
          const latest = details.querySelector('.report-age');
          const open = get('scanner-review-open');
          open.focus({preventScroll:true});
          get('coverage-title').scrollIntoView({block:'start',behavior:'instant'});
          window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
          done(root.activeElement === open && latest.innerText.includes('3 s ago') &&
            latest.nextElementSibling.innerText.includes('Missing from latest report') &&
            !latest.nextElementSibling.innerText.includes('dBm') &&
            earlier?.innerText.includes('-61 dBm') && earlier.innerText.includes('13 s ago') &&
            earlier.innerText.includes('different device') &&
            earlier.getBoundingClientRect().bottom <= Math.min(innerHeight,get('paths-table').getBoundingClientRect().bottom) &&
            details.scrollWidth <= details.clientWidth + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Earlier Bluetooth signal replaced the newest report or lost its age"
        )
    save_capture(
        output / "scanner-earlier-signal-phone.png",
        screenshot(root, session, 320, 1080),
    )
    press_key(post, "\ue007")
    if not check_panel("""
      const review = get('scanner-review-rows');
      const table = review.querySelector('table');
      const readings = Object.fromEntries([...table.tBodies[0].rows].map(row =>
        [row.cells[0].textContent,[...row.cells].slice(1).map(cell => cell.textContent).join('|')]));
      return root.activeElement === get('scanner-review-close') &&
        readings['Report age at capture'] === '3 s|3 s' && readings['Received signal'] === '—|-55 dBm' &&
        readings['Earlier signal'] === '-61 dBm|—' && readings['Earlier report age'] === '13 s|—' &&
        !review.innerText.includes('ago') && table.getBoundingClientRect().bottom <= innerHeight &&
        [...table.querySelectorAll('th,td')].every(cell => cell.scrollWidth <= cell.clientWidth + 1) &&
        document.documentElement.scrollWidth <= innerWidth + 1;
    """):
        raise AssertionError("Scanner comparison mixed the latest and earlier signal")
    save_capture(
        output / "scanner-earlier-comparison-phone.png",
        screenshot(root, session, 320, 1080),
    )
    print(
        "PASS: earlier scanner signal and age stayed separate in live and compared reports"
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('ble-slot-order', true).shadowRoot;
      const get = id => root.getElementById(id);
      document.fonts.ready.then(() => requestAnimationFrame(() => {
        get('tab-sources').click();
        get('scanner-review-open').click();
        const order = get('scanner-free-first');
        order.focus();
        done(root.activeElement === order && !order.checked &&
          get('scanner-order').getBoundingClientRect().height >= 44);
      }));
            """,
            "args": [],
        },
    ):
        raise AssertionError("Scanner ordering was unavailable")
    press_key(post, "\ue00d")  # Space
    press_key(post, "\ue004")  # Tab
    if not check_panel("""
      const list = get('scanner-review-rows');
      const labels = [...list.querySelectorAll('summary')];
      const facts = [...list.querySelectorAll('summary > span + span > *')];
      const singleLine = el => {
        const range = document.createRange();
        range.selectNodeContents(el);
        return range.getClientRects().length === 1;
      };
      get('coverage-title').scrollIntoView({block:'start',behavior:'instant'});
      return innerWidth === 320 && get('scanner-free-first').checked &&
        labels.length === 4 && root.activeElement === labels[0] &&
        labels[0].textContent.includes('BLE scanner 3') && labels[0].textContent.includes('Free slots 2 of 3') &&
        labels[1].textContent.includes('Free slots 0 of 3') && labels[2].textContent.includes('No slot count') &&
        labels[3].textContent.includes('Advertisements only') &&
        labels[0].textContent.includes('Passive scan') && labels[1].textContent.includes('Active scan') &&
        labels[2].textContent.includes('Paused while connecting') && !labels[2].textContent.includes('Active scan') &&
        labels[3].textContent.includes('Active scan') &&
        facts.length === 8 && facts.every(singleLine) &&
        labels.every((el,i) => !el.parentElement.open && el.getBoundingClientRect().height >= 44 &&
          (!i || el.getBoundingClientRect().top >= labels[i-1].getBoundingClientRect().bottom)) &&
        list.getBoundingClientRect().bottom <= innerHeight &&
        [document.documentElement,list,get('scanner-order'),...labels].every(el => el.scrollWidth <= el.clientWidth + 1);
    """):
        raise AssertionError(
            "Scanner order clipped, split a reading or lost the first available scanner"
        )
    save_capture(
        output / "scanner-order-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")  # Enter
    if not check_panel("""
      const card = get('scanner-review-rows').querySelector('details');
      return card.open && root.activeElement === card.querySelector('summary') &&
        card.innerText.includes('Free slots at last check') && card.innerText.includes('2 of 3') &&
        card.scrollWidth <= card.clientWidth + 1;
    """):
        raise AssertionError("Keyboard could not expand the selected scanner")
    press_key(post, "\ue00c")  # Escape
    if not check_panel("""
      return root.activeElement === get('scanner-review-open') && !get('scanner-free-first').checked &&
        !get('scanner-review-rows').childElementCount;
    """):
        raise AssertionError("Closing the scanner review kept the captured order")
    print("PASS: scanner slot ordering, disclosure and keyboard return at 320px")
    if not check_panel("""
      get('path-filter').focus();
      return root.activeElement === get('path-filter') && !get('path-filter').value;
    """):
        raise AssertionError("Could not search the live scanner list")
    for key in "active":
        press_key(post, key)
    if not check_panel("""
      const note = get('paths-note');
      return get('path-count').textContent === '3 of 4 entries' &&
        note.innerText.includes('“active scan”') && note.scrollWidth <= note.clientWidth + 1;
    """):
        raise AssertionError("A mode search did not explain how to check activity")
    for key in " scan":
        press_key(post, key)
    if not check_panel("""
      const found = [...get('coverage-rows').querySelectorAll('tr:not([hidden])')];
      const input = get('path-filter');
      return root.activeElement === input && input.value === 'active scan' &&
        get('path-count').getAttribute('role') === 'status' &&
        get('path-count').textContent === '2 of 4 entries' && get('paths-note').hidden &&
        found.map(row => row.dataset.scannerAlias).join('|') === 'BLE scanner 1|BLE scanner 4' &&
        get('scanner-review-open').textContent === 'Compare scanners' &&
        document.documentElement.scrollWidth <= innerWidth + 1;
    """):
        raise AssertionError("Active scans included a paused scanner or lost focus")
    print("PASS: typing active scan excludes the paused adapter at 320px")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const scenario = {};
      const root = loadFixture('ble-three', true, scenario).shadowRoot;
      const get = id => root.getElementById(id);
      get('refresh').addEventListener('click', () => { scenario.removeRemote = true; }, {capture:true,once:true});
      requestAnimationFrame(() => {
        get('tab-sources').click();
        requestAnimationFrame(() => {
          get('scanner-review-open').click();
          const toggle = get('scanner-pair-toggle');
          toggle.focus();
          done(root.activeElement === toggle && toggle.getBoundingClientRect().height >= 44);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Could not start a comparison from three scanners")
    press_key(post, "\ue007")  # Enter
    press_key(post, "\ue004")  # Tab
    press_key(post, "\ue010")  # End
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      get('scanner-pair').scrollIntoView({block:'center', behavior:'instant'});
      const first = get('scanner-first'), second = get('scanner-second');
      const headings = [...get('scanner-pair-result').querySelectorAll('thead th')];
      return root.activeElement === first && first.value === 'BLE scanner 3' &&
        second.value === 'BLE scanner 2' && second.options[2].disabled &&
        headings.map(cell => cell.textContent).join('|') === 'Reading|BLE scanner 3|BLE scanner 2' &&
        [first,second].every(control => control.getBoundingClientRect().height >= 44 &&
          control.scrollWidth <= control.clientWidth + 1) &&
        document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Keyboard selection failed or the scanner pair overflowed")
    save_capture(
        output / "scanner-pair-phone.png", screenshot(root, session, 320, 1080)
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const table = get('scanner-pair-result').querySelector('table');
      const held = table.innerText;
      get('refresh').click();
      requestAnimationFrame(() => requestAnimationFrame(() => {
        const note = get('scanner-review-change');
        const actions = [...get('scanner-review-actions').children].map(el => el.getBoundingClientRect());
        const review = get('scanner-review');
        review.scrollIntoView({block:'center', behavior:'instant'});
        done(root.activeElement === get('scanner-first') &&
          table.isConnected && table.innerText === held && held.includes('Remote') &&
          !get('coverage-rows').textContent.includes('BLE scanner 3') &&
          note.innerText.includes('numbers can be reused') && note.getBoundingClientRect().height > 0 &&
          note.scrollWidth <= note.clientWidth + 1 && review.scrollWidth <= review.clientWidth + 1 &&
          actions.every(rect => rect.height >= 44 && rect.width >= review.clientWidth - 1) &&
          actions[0].bottom < actions[1].top && document.documentElement.scrollWidth <= innerWidth + 1);
      }));
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "A changed live list displaced or relabeled the held scanner pair"
        )
    save_capture(
        output / "scanner-list-change-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue00c")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      return root.activeElement === root.getElementById('scanner-review-open') &&
        root.activeElement.textContent === 'Compare scanners' &&
        !root.getElementById('scanner-review-change').textContent && !root.querySelector('#scanner-pair option');
    """,
            "args": [],
        },
    ):
        raise AssertionError("Escape did not clear the pair and restore focus")
    print("PASS: keyboard scanner pair selection and return to live reports")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('ble-unattributed', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('tab-sources').click();
        requestAnimationFrame(() => {
          get('scanner-review-open').click();
          const table = get('scanner-review-rows').querySelector('table');
          if (!table) return done(false);
          const cells = Object.fromEntries([...table.tBodies[0].rows].map(row =>
            [row.cells[0].textContent, [...row.cells].slice(1)]));
          const values = name => cells[name]?.map(cell => cell.textContent).join('|');
          if (values('Report chosen') !== 'Yes|Unknown' || values('Free slots') !== '—|0 of 3' ||
              values('Scanning') !== 'Yes|Paused') return done(false);
          const range = document.createRange();
          range.selectNodeContents(cells['Report chosen'][1].firstChild);
          done(range.getClientRects().length === 1 &&
            table.getBoundingClientRect().bottom <= innerHeight &&
            document.documentElement.scrollWidth <= innerWidth + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Incomplete Bluetooth report attribution hid or clipped scanner diagnostics"
        )
    save_capture(
        output / "scanner-unknown-phone.png", screenshot(root, session, 320, 1080)
    )
    print(
        "PASS: missing report attribution kept scanner activity and zero free slots visible"
    )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-queue', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        const link = get('wifi-queue-link');
        if (get('go-sources').textContent !== 'View Bluetooth' || !link.checkVisibility() ||
            link.offsetHeight < 44 || link.textContent !== 'View transmit queue for Home Assistant / radio-2')
          return done(false);
        link.click();
        requestAnimationFrame(() => {
          if (root.activeElement !== get('wifi-title')) return done(false);
          const box = get('wifi-queue');
          box.scrollIntoView({block:'center', behavior:'instant'});
          const values = [...get('wifi-queue-readings').querySelectorAll('dd')];
          const more = get('wifi-queue-more');
          more.querySelector('summary').focus();
          done(!more.open && !more.hidden && !box.hidden && box.getBoundingClientRect().height > 0 &&
            box.querySelectorAll('h4').length === 2 && values.length === 5 &&
            values[3].textContent.replace(/[^0-9]/g, '') === '4294967295' &&
            values.every(value => {
              const label = value.previousElementSibling.getBoundingClientRect();
              const rect = value.getBoundingClientRect();
              return rect.right <= innerWidth && (rect.top >= label.bottom || rect.left >= label.right);
            }) && box.scrollWidth <= box.clientWidth + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Wi-Fi transmit queue groups or numbers overlap on a phone"
        )
    save_capture(output / "wifi-queue-phone.png", screenshot(root, session, 320, 1080))
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const more = root.getElementById('wifi-queue-more');
      const box = root.getElementById('wifi-queue');
      box.scrollIntoView({block:'center', behavior:'instant'});
      const values = [...more.querySelectorAll('dd')];
      return more.open && root.activeElement === more.querySelector('summary') &&
        values.length === 4 && values.every(value => {
          const label = value.previousElementSibling.getBoundingClientRect();
          const rect = value.getBoundingClientRect();
          return rect.width > 0 && rect.right <= innerWidth &&
            (rect.top >= label.bottom || rect.left >= label.right);
        }) && box.scrollWidth <= box.clientWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Extra transmit queue counters overlapped or did not open by keyboard"
        )
    save_capture(
        output / "wifi-queue-expanded-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: transmit queue backlog and interval counts fit on a narrow phone")
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-radio-shortcut', true).shadowRoot;
      requestAnimationFrame(() => {
        root.getElementById('go-sources').click();
        requestAnimationFrame(() => {
          const button = root.getElementById('wifi-view-phy');
          button.focus();
          button.scrollIntoView({block:'center', behavior:'instant'});
          done(root.activeElement === button && button.textContent === 'View Adapter 8' &&
            button.getBoundingClientRect().right <= innerWidth && button.scrollWidth <= button.clientWidth + 1);
        });
      });
    """,
            "args": [],
        },
    )
    if not result:
        raise AssertionError("Missing or clipped local interface shortcut")
    save_capture(
        output / "wifi-radio-shortcut-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      return root.activeElement === get('wifi-hardware-title') && get('wifi-phy-filter').value === '8' &&
        get('wifi-hardware-rows').children.length === 1 && get('wifi-band-bars').querySelector('meter').value === 11;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Interface shortcut did not focus the matching radio")
    print("PASS: local interface shortcut selected the reported radio by keyboard")
    result = post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('wifi-radio-interfaces', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('go-sources').click();
        requestAnimationFrame(() => {
          const filter = get('wifi-phy-filter');
          filter.value = '8';
          filter.dispatchEvent(new Event('change'));
          const buttons = [...get('wifi-interface-list').children];
          buttons[1]?.focus();
          buttons[1]?.scrollIntoView({block:'center', behavior:'instant'});
          done(buttons.map(b => b.textContent).join() === 'radio-17,radio-4' &&
            root.activeElement === buttons[1] && get('wifi-interface-note').innerText.includes('4 of 6') &&
            buttons.every(b => b.getBoundingClientRect().right <= innerWidth &&
              b.getBoundingClientRect().height >= 44 && b.scrollWidth <= b.clientWidth + 1));
        });
      });
    """,
            "args": [],
        },
    )
    if not result:
        raise AssertionError("Missing or clipped interfaces on the selected radio")
    save_capture(
        output / "wifi-radio-interfaces-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      return root.activeElement === root.getElementById('wifi-title') &&
        root.getElementById('wifi-select').value === 'Home Assistant:radio-4';
    """,
            "args": [],
        },
    ):
        raise AssertionError("Radio shortcut did not open the chosen local interface")
    print("PASS: radio interface selected by keyboard on a shared adapter")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const scenario = {revision: 1};
      const root = loadFixture('wifi-radio-interfaces', true, scenario).shadowRoot;
      const get = id => root.getElementById(id);
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      (async () => {
        await frame();
        get('go-sources').click();
        await frame();
        const button = get('wifi-interface-list').children[1];
        button.focus();
        for (const revision of [1,2]) {
          scenario.revision = revision;
          get('refresh').click();
          await frame();
          await frame();
          if (revision === 1 && root.activeElement !== button) return false;
        }
        const next = get('wifi-interface-list').children[1];
        return !button.isConnected && next.textContent === button.textContent &&
          root.activeElement === get('wifi-hardware-title') &&
          root.activeElement.getBoundingClientRect().top >= 0 &&
          root.activeElement.getBoundingClientRect().bottom <= innerHeight;
      })().then(done, () => done(false));
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "A same-name interface replacement inherited keyboard focus"
        )
    print("PASS: radio interface focus survived refresh and left a replacement")
    check_activity_cursor(
        post,
        320,
        lambda: save_capture(
            output / "activity-gap-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    for coverage in (False, True):
        check_activity_lines(
            post,
            320,
            lambda name: save_capture(
                output / f"{name}-phone.png", screenshot(root, session, 320, 1080)
            ),
            coverage=coverage,
        )
    result = post("/execute/async", {"script": WIFI_STALE, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(output / "wifi-stale-phone.png", screenshot(root, session, 320, 1080))
    for selector in ("#wifi-title + .source-back", "#wifi-select", "#wifi-alternative"):
        press_key(post, "\ue004")
        if not post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const control = root.querySelector(arguments[0]);
          if (!control || root.activeElement !== control) return false;
          const box = control.getBoundingClientRect();
          return box.top >= 24 && box.bottom <= innerHeight && box.left >= 0 && box.right <= innerWidth &&
            (!control.classList.contains('source-back') || control.textContent === 'Overview');
        """,
                "args": [selector],
            },
        ):
            raise AssertionError(f"Stale Wi-Fi keyboard recovery missed {selector}")
    press_key(post, "\ue007")  # Enter
    if not post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.getElementById(id);
          return root.activeElement === get('wifi-title') && get('wifi-select').value === 'Home Assistant:Radio 1' &&
            !get('wifi-channel-viz').hidden && get('wifi-empty').hidden && get('wifi-alternative').hidden;
        """,
            "args": [],
        },
    ):
        raise AssertionError("Keyboard recovery did not open the named Wi-Fi adapter")
    press_key(post, "\ue00c")
    if not post(
        "/execute/sync",
        {
            "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const link = root.getElementById('wifi-stale-link');
          const box = link.getBoundingClientRect();
          return root.activeElement === link && box.top >= 24 && box.bottom <= innerHeight;
        """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Recovery did not return to the stale report shortcut on Overview"
        )
    print(
        "PASS: stale Wi-Fi source beside a working adapter and keyboard recovery at 320 CSS pixels"
    )
    result = post("/execute/async", {"script": WIFI_REMOVAL, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "wifi-removal-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue015")  # Arrow down to the remaining observer.
    if (
        post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const select = root.getElementById('wifi-select');
          const title = root.getElementById('wifi-title');
          const box = title.getBoundingClientRect();
          return root.activeElement === title && box.height > 0 && box.top >= 40 && box.bottom <= innerHeight &&
            root.getElementById('wifi-control').hidden && select.value === 'Home Assistant:Radio 1' &&
            !root.getElementById('wifi-table').hidden && root.getElementById('wifi-empty').hidden &&
            root.getElementById('wifi-observer').textContent === 'Home Assistant / Radio 1';
        """,
                "args": [],
            },
        )
        is not True
    ):
        raise AssertionError(
            "Keyboard selection failed after the secondary observer disappeared"
        )
    print("PASS: missing Wi-Fi observer and keyboard recovery on a narrow screen")
    result = post("/execute/async", {"script": WIFI_SIGNALS, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "wifi-signals-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: mixed Wi-Fi signal scales at 320 CSS pixels and 125% root text")
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const shortcut = root.getElementById('wifi-current-results');
              shortcut.focus();
              return root.activeElement === shortcut && shortcut.textContent === 'View 11 results on channel 6' &&
                shortcut.scrollWidth <= shortcut.clientWidth + 1;
            """,
            "args": [],
        },
    ):
        raise AssertionError("Operating channel shortcut missing or clipped")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
              const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
              const row = root.querySelector('#wifi-channel-bars [data-frequency="2437"]');
              const box = row.getBoundingClientRect();
              return row.querySelector('details').open && root.activeElement === row.querySelector('summary') &&
                box.top > 40 && box.bottom < innerHeight;
            """,
            "args": [],
        },
    ):
        raise AssertionError("Operating channel did not reveal its signal details")
    press_key(post, "\ue007")
    print("PASS: operating channel shortcut opens matching Wi-Fi readings")
    post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const summary = root.querySelector('#wifi-channel-bars summary');
      summary.focus();
      summary.scrollIntoView({block:'center', behavior:'instant'});
    """,
            "args": [],
        },
    )
    for key, expanded in (("\ue007", True), ("\ue00d", False)):
        press_key(post, key)
        result = post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const item = root.querySelector('#wifi-channel-bars details');
          const summary = item.querySelector('summary');
          const info = item.querySelector('details > div');
          const box = info.getBoundingClientRect();
          if (root.activeElement !== summary) return 'focus left the channel';
          if (!summary.getAttribute('aria-label')?.includes('11 results')) return 'missing count label';
          const channel = root.querySelectorAll('#wifi-channel-bars summary')[2].firstElementChild;
          if (channel.clientHeight > parseFloat(getComputedStyle(channel).lineHeight) + 1)
            return 'channel number wrapped';
          if (item.open !== arguments[0]) return 'wrong open state';
          if (summary.offsetHeight < 44 || summary.scrollWidth > summary.clientWidth + 1)
            return 'channel size ' + [summary.offsetHeight, summary.scrollWidth, summary.clientWidth];
          if (!item.open) return box.height === 0 ? 'ok' : 'collapsed height ' + box.height;
          if (!box.height || box.bottom > innerHeight || info.scrollWidth > info.clientWidth + 1)
            return 'details bounds ' + [box.height, box.bottom, innerHeight, info.scrollWidth, info.clientWidth];
          const [power, scores] = info.querySelectorAll('dl');
          if (power?.getAttribute('aria-label') !== '9 readings in dBm' ||
              scores?.getAttribute('aria-label') !== '2 adapter scores' ||
              !/-68[.,]25 dBm/.test(power.textContent) || !scores.textContent.includes('72/100') ||
              power.textContent.includes('/100') || scores.textContent.includes('dBm') ||
              [...info.querySelectorAll('p')].some(p => p.textContent !== p.nextElementSibling.getAttribute('aria-label')))
            return 'missing mixed signal readings';
          return 'ok';
        """,
                "args": [expanded],
            },
        )
        if result != "ok":
            raise AssertionError(f"Wi-Fi channel expanded={expanded}: {result}")
        if expanded:
            save_capture(
                output / "wifi-channel-details-phone.png",
                screenshot(root, session, 320, 1080),
            )
    print("PASS: keyboard channel details at 320 CSS pixels")
    check_channel_search(post, output, root, session)
    for scan, name in ((False, "wifi-airtime"), (True, "wifi-channel-scan")):
        result = post("/execute/async", {"script": WIFI_AIRTIME, "args": [scan]})
        if result != "ok":
            raise AssertionError(f"{name}: {result}")
        save_capture(output / f"{name}-phone.png", screenshot(root, session, 320, 1080))
    print("PASS: independent Wi-Fi RX and TX at 320 CSS pixels and 125% root text")
    print("PASS: noise and airtime shortcuts preserved distinct adapters and focus")
    result = post("/execute/async", {"script": WIFI_BUSY, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(output / "wifi-busy-phone.png", screenshot(root, session, 320, 1080))
    print("PASS: Wi-Fi busy duration at 320 CSS pixels and 125% root text")
    result = post("/execute/async", {"script": DIAGNOSTICS, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "diagnostics-large-text-phone.png",
        screenshot(root, session, 320, 1080),
    )
    press_key(post, "\ue004")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const guide = root.getElementById('matter-guide');
        guide.scrollIntoView({block:'start',behavior:'instant'});
        return guide.open && root.activeElement === guide.querySelector('summary') &&
          root.activeElement.offsetHeight >= 44 && guide.scrollWidth <= guide.clientWidth + 1 &&
          guide.textContent.includes('Frame check failures') && !guide.textContent.includes('Failed channel checks') &&
          document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Matter guide missed a reading, keyboard input or phone bounds"
        )
    save_capture(
        output / "matter-guide-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    print("PASS: keyboard Matter guide at 320 CSS pixels")
    if post("/execute/sync", {"script": DIAGNOSTIC_TARGET, "args": []}) is not True:
        raise AssertionError("Diagnostic shortcut missed the first usable row")
    save_capture(
        output / "matter-report-phone.png", screenshot(root, session, 320, 1080)
    )
    print(
        "PASS: cached Matter diagnostics and source focus at 320 CSS pixels and 125% text"
    )
    check_matter_channels(
        post,
        320,
        lambda name: save_capture(
            output / f"{name}-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    print("PASS: Matter channel bars at 320 CSS pixels and 125% text")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('mesh-pages', true).shadowRoot;
      requestAnimationFrame(() => {
        const next = root.getElementById('overview-mesh-next');
        next.focus();
        done(root.activeElement === next &&
          root.getElementById('overview-mesh-range').textContent === 'Reports 1–3 of 5');
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Missing first page of Matter reports")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const next = get('overview-mesh-next');
      const controls = get('overview-mesh-pages');
      const list = get('mesh-preview');
      const fits = el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1;
      controls.scrollIntoView({block:'start', behavior:'instant'});
      window.scrollBy({top:-45, behavior:'instant'});
      return innerWidth === 320 && parseFloat(getComputedStyle(document.documentElement).fontSize) >= 20 &&
        root.activeElement === next && next.getAttribute('aria-disabled') === 'true' &&
        get('overview-mesh-range').textContent === 'Reports 4–5 of 5' &&
        [...controls.querySelectorAll('button')].every(b => b.offsetHeight >= 44 && b.offsetWidth >= 44) &&
        [controls, list, document.documentElement].every(fits) && list.childElementCount === 2 &&
        [...list.children].every(item => item.children[1].textContent === 'Matter server 2') &&
        list.textContent.includes('-64') && !list.textContent.includes('Matter server 1');
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Second Matter server missed keyboard focus, readings or phone bounds"
        )
    save_capture(output / "mesh-pages-phone.png", screenshot(root, session, 320, 1080))
    print("PASS: Matter server paging at 320 CSS pixels and 125% text")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.getElementById('tab-sources').click();
const field = root.getElementById('path-filter');
field.focus();
field.value = 'Matter server 2 channel 11';
field.dispatchEvent(new Event('input'));
return root.activeElement === field && root.getElementById('path-count').textContent === '1 of 5 entries';
""",
            "args": [],
        },
    ):
        raise AssertionError("Search mixed a Matter server number with a node count")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const table = root.getElementById('paths-table');
const rows = table.querySelectorAll('tbody tr:not([hidden])');
const rect = table.getBoundingClientRect();
const marked = table.querySelectorAll('[data-channel-match]');
if (marked.length !== 1) return false;
const label = marked[0].firstElementChild;
const meter = marked[0].querySelector('meter');
const note = root.getElementById('paths-note');
return root.activeElement === table && rows.length === 1 &&
  rows[0].cells[0].firstChild.textContent === 'Matter server 2' &&
  rows[0].cells[1].textContent.includes('Matter · Wi-Fi') &&
  label.textContent === 'Channel 11' && Number(getComputedStyle(label).fontWeight) >= 650 &&
  label.getBoundingClientRect().right <= meter.getBoundingClientRect().left && meter.value === 1 &&
  note.textContent.includes('No separate signal reading for channel 11.') &&
  note.getBoundingClientRect().top > 24 && note.scrollWidth <= note.clientWidth + 1 &&
  table.getAttribute('aria-describedby').split(' ').includes(note.id) &&
  table.scrollWidth <= table.clientWidth + 1 && rect.top > 24 && rect.bottom <= innerHeight;
""",
            "args": [],
        },
    ):
        raise AssertionError(
            "Enter missed the matching Matter server or clipped the report"
        )
    save_capture(output / "mesh-search-phone.png", screenshot(root, session, 320, 1080))
    print("PASS: exact Matter server and channel with keyboard at 320 CSS pixels")
    check_radio_reorder(post)
    result = post("/execute/async", {"script": EXTERNAL, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "external-large-text-phone.png", screenshot(root, session, 320, 1080)
    )
    if post("/execute/sync", {"script": EXTERNAL_TARGET, "args": []}) is not True:
        raise AssertionError("Telemetry shortcut or table headers failed")
    save_capture(
        output / "external-table-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue004")  # Back to overview
    press_key(post, "\ue004")  # Reading guide
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const help = root.getElementById('radio-help');
help.scrollIntoView({block:'center', behavior:'instant'});
const notes = [...help.querySelectorAll('[data-metric]')].filter(note => note.getClientRects().length);
const snr = help.querySelector('[data-metric="snr_db"]').lastChild;
const start = snr.textContent.indexOf('0 dB');
if (start < 0) return false;
const unit = document.createRange();
unit.setStart(snr, start);
unit.setEnd(snr, start + 4);
return help.open && root.activeElement === help.querySelector('summary') &&
  unit.getClientRects().length === 1 &&
  root.activeElement.offsetHeight >= 44 && help.scrollWidth <= help.clientWidth + 1 &&
  notes.map(note => note.dataset.metric).join() === 'rssi_dbm,snr_db,lqi,busy_pct,loss_pct' &&
  document.documentElement.scrollWidth <= innerWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError(
            "Keyboard radio help lost the current metrics or overflowed"
        )
    save_capture(
        output / "external-help-phone.png", screenshot(root, session, 320, 1080)
    )
    print(
        "PASS: external radio metrics, table headers and selection at 320 CSS pixels and 125% text"
    )
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = loadFixture('external', false, {moreRadios:true}).shadowRoot;
requestAnimationFrame(() => {
  const toggle = root.getElementById('radio-toggle');
  toggle.focus();
  done(root.activeElement === toggle && toggle.textContent === 'Show all 4 reports' &&
    root.querySelectorAll('#radio-preview li:not([hidden])').length === 3);
});
""",
            "args": [],
        },
    ):
        raise AssertionError("Missing external radio disclosure")
    press_key(post, "\ue007")
    for _ in range(4):
        press_key(post, "\ue004")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const buttons = [...root.querySelectorAll('#radio-preview li:not([hidden]) button')];
return buttons.length === 4 && root.activeElement === buttons[3] &&
  root.activeElement.textContent.includes('garden-east') &&
  buttons.every(button => button.offsetHeight >= 44 && button.scrollWidth <= button.clientWidth + 1);
""",
            "args": [],
        },
    ):
        raise AssertionError("Could not reach the fourth radio by keyboard")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const row = root.activeElement;
const box = row.getBoundingClientRect();
const table = root.getElementById('radio-table').getBoundingClientRect();
return row.matches('tr[data-current-radio]') && row.cells[0].textContent === 'garden-east' &&
  row.textContent.includes('RSSI -89 dBm') && box.top >= table.top - 1 && box.bottom <= table.bottom + 1 &&
  box.top >= 24 && box.bottom <= innerHeight && document.documentElement.scrollWidth <= innerWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError("Radio selection missed or clipped the chosen report")
    save_capture(
        output / "external-selected-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue00c")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const button = root.activeElement;
return button === root.querySelector('#radio-preview li:last-child button') &&
  root.getElementById('radio-toggle').getAttribute('aria-expanded') === 'true' &&
  button.getBoundingClientRect().top >= 24 && button.getBoundingClientRect().bottom <= innerHeight;
""",
            "args": [],
        },
    ):
        raise AssertionError("Escape did not return to the fourth Overview source")
    press_key(post, "\ue007")
    print("PASS: expanded radio shortcuts and fourth report focus at 320 CSS pixels")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const rows = root.getElementById('coverage-rows');
root.getElementById('path-filter').focus();
return rows.children.length === 5 && !rows.firstElementChild.querySelector('button') &&
  rows.querySelectorAll('button[data-radio-key]').length === 4;
""",
            "args": [],
        },
    ):
        raise AssertionError("External radio reports disagree with the receiver list")
    for key in "garden -89":
        press_key(post, key)
    press_key(post, "\ue004")  # Clear filter
    press_key(post, "\ue004")  # Source status region
    press_key(post, "\ue004")  # Matching source
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const button = root.activeElement;
const table = root.getElementById('paths-table');
root.getElementById('coverage-title').scrollIntoView({block:'start', behavior:'instant'});
return button.matches('button[data-radio-key]') && button.textContent === 'garden-east' &&
  button.offsetHeight >= 44 && table.scrollWidth <= table.clientWidth + 1 &&
  button.closest('td').querySelector('.radio-facts')?.textContent.includes('RSSI -89 dBm') &&
  root.getElementById('path-count').textContent === '1 of 5 entries' &&
  document.documentElement.scrollWidth <= innerWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError("Filtered radio source was clipped or unreachable")
    save_capture(
        output / "external-filtered-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.activeElement.matches('tr[data-current-radio]') &&
  root.activeElement.cells[0].textContent === 'garden-east' &&
  root.getElementById('path-filter').value === 'garden -89';
""",
            "args": [],
        },
    ):
        raise AssertionError("Search missed the requested report or lost its filter")
    press_key(post, "\ue004")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const back = root.getElementById('radio-back');
const current = root.querySelectorAll('#radio-rows [aria-current="true"]');
return current.length === 1 && current[0].cells[0].textContent === 'garden-east' &&
  getComputedStyle(current[0]).boxShadow !== 'none' &&
  root.activeElement === back && back.textContent === 'Back to results' &&
  back.offsetHeight >= 44 && back.scrollWidth <= back.clientWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError("Missing or clipped return to search results")
    save_capture(
        output / "external-return-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const button = root.activeElement;
return !root.querySelector('#radio-rows [aria-current]') &&
  button === root.querySelector('#coverage-rows tr:not([hidden]) button') &&
  button.textContent === 'garden-east' && root.getElementById('path-filter').value === 'garden -89' &&
  button.getBoundingClientRect().top >= 24 && button.getBoundingClientRect().bottom <= innerHeight;
""",
            "args": [],
        },
    ):
        raise AssertionError("Return lost the filtered result")
    print("PASS: keyboard search to matching external radio and back at 320 CSS pixels")
    for mode, shortcut, status, detail in (
        ("mesh-limit", "limit", "Some checks were skipped", "4,096 endpoints"),
        (
            "matter-first",
            "limit",
            "Some checks were skipped",
            "first Matter server to load",
        ),
        (
            "controller-limit",
            "limit",
            "Some checks were skipped",
            "first 256 registered devices",
        ),
        (
            "controller-startup",
            "outage",
            "Driver not ready",
            "every 30 seconds",
        ),
        (
            "matter-inventory",
            "outage",
            "Device list unavailable",
            "Open Matter to check your devices",
        ),
        (
            "mesh-connection",
            "outage",
            "No server connection",
            "No server connection",
        ),
    ):
        result = post(
            "/execute/async",
            {"script": MESH_GAP, "args": [mode, shortcut, status, detail]},
        )
        if result != "ok":
            raise AssertionError(result)
        save_capture(
            output / f"{mode}-large-text-phone.png",
            screenshot(root, session, 320, 1080),
        )
        print(f"PASS: {mode} shortcut at 320 CSS pixels and 125% text")
    result = post("/execute/async", {"script": THREAD_SETUP, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "thread-setup-large-text-phone.png",
        screenshot(root, session, 320, 1080),
    )
    if post("/execute/sync", {"script": SETUP_TARGET, "args": []}) is not True:
        raise AssertionError("Setup shortcut missed the Thread entry")
    press_key(post, "\ue004")
    if (
        post(
            "/execute/sync",
            {
                "script": """
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const link = root.activeElement;
        return link?.closest('[data-mesh-setup]') &&
          link.getAttribute('href') === '/config/integrations/integration/otbr' &&
          link.getBoundingClientRect().bottom <= innerHeight && link.getBoundingClientRect().top >= 0;
    """,
                "args": [],
            },
        )
        is not True
    ):
        raise AssertionError("Tab missed the Thread settings link")
    print("PASS: mixed Thread setup and source focus at 320 CSS pixels and 125% text")
    check_setup_pages(root, session, post, output)
    result = post("/execute/async", {"script": ZIGBEE, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "zigbee-large-text-phone.png", screenshot(root, session, 320, 1080)
    )
    post(
        "/execute/sync",
        {
            "script": "document.querySelector('spectrum-observatory-panel').shadowRoot.getElementById('go-sources').focus()",
            "args": [],
        },
    )
    press_key(post, "\ue004")
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const guide = root.getElementById('zigbee-guide');
        guide.scrollIntoView({block:'center',behavior:'instant'});
        return guide.open && root.activeElement === guide.querySelector('summary') &&
          guide.scrollWidth <= guide.clientWidth + 1 && guide.textContent.includes('LQI') &&
          guide.textContent.includes('RSSI') && root.getElementById('matter-guide').hidden &&
          document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Zigbee guide clipped, mixed with Matter or unreachable")
    save_capture(
        output / "zigbee-guide-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: ZHA diagnostics and keyboard guide at 320 CSS pixels and 125% text")
    result = post("/execute/async", {"script": CONTROLLER_SETTINGS, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "controller-settings-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: cached Z-Wave controller settings without readings at 320 CSS pixels")
    result = post("/execute/async", {"script": CONTROLLER, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "controller-large-text-phone.png", screenshot(root, session, 320, 1080)
    )
    if not post(
        "/execute/sync",
        {
            "script": """
        const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
        const groups = id => [...root.querySelectorAll(id + ' .controller-values')];
        const overview = groups('#mesh-preview');
        root.getElementById('go-sources').click();
        const report = groups('#coverage-rows');
        const table = root.getElementById('paths-table');
        const source = table.querySelector('[data-current-mesh]').getBoundingClientRect();
        const bounds = table.getBoundingClientRect();
        return root.activeElement === table && report.length === 3 &&
          source.height > table.clientHeight && source.top >= Math.max(40, bounds.top) - 1 &&
          report[0].getBoundingClientRect().bottom <= Math.min(innerHeight, bounds.bottom) + 1 &&
          report.every((group, i) => group.textContent === overview[i].textContent &&
            group.scrollWidth <= group.clientWidth + 1 &&
            [...group.querySelectorAll('dd')].every(value => value.scrollWidth <= value.clientWidth + 1)) &&
          document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Z-Wave report missed focus, a controller group or phone bounds"
        )
    save_capture(
        output / "controller-report-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: Z-Wave controller cache at 320 CSS pixels and 125% text")
    result = post("/execute/async", {"script": SURVEY, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(output / "survey-phone.png", screenshot(root, session, 320, 1080))
    check_survey_picks(
        post,
        320,
        lambda: save_capture(
            output / "survey-gap-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    press_key(post, "\ue011")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      return root.activeElement.id === 'sweep-bin' &&
        root.activeElement.getAttribute('aria-valuetext').includes('90.5 MHz');
    """,
            "args": [],
        },
    ):
        raise AssertionError("Home did not select the first survey bin")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.querySelector('#sweep-' + id);
      const select = get('band');
      select.focus({preventScroll:true});
      select.value = '0';
      select.dispatchEvent(new Event('change'));
      get('body').scrollIntoView({block:'center',behavior:'instant'});
      return get('peak').textContent === '-58 dB relative at 92.5 MHz' &&
        get('width').textContent === '8 MHz' && get('bins').textContent === '8' &&
        !get('chart').querySelector('.sweep-gap') && get('bin').value === '2' &&
        !get('resolution').textContent && get('reading').textContent.includes('1 MHz wide') &&
        get('coverage').textContent === 'Range 1 of 2' && document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError("Selected survey range retained global readings")
    save_capture(
        output / "survey-range-phone.png", screenshot(root, session, 320, 1080)
    )
    result = post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.querySelector('#sweep-' + id);
      const source = get('source');
      source.value = 'attic';
      source.dispatchEvent(new Event('change'));
      requestAnimationFrame(() => requestAnimationFrame(() => {
        get('newest').focus({preventScroll:true});
        get('empty').closest('section').scrollIntoView({block:'center',behavior:'instant'});
        if (get('chart').childElementCount || !get('body').hidden ||
            !get('empty').textContent.includes('attic is out of date') ||
            root.querySelector('#signal-status').textContent !== 'Survey available from studio' ||
            root.querySelector('#signal-detail').textContent !== 'Still following attic.' ||
            get('other').textContent !== 'View studio' || root.activeElement !== get('newest') ||
            get('other').offsetWidth !== get('newest').offsetWidth ||
            get('newest').getBoundingClientRect().bottom > innerHeight ||
            document.documentElement.scrollWidth > innerWidth + 1)
          return next('Stale survey message or focus missing');
        next('ok');
      }));
    """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(result)
    save_capture(
        output / "survey-stale-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.querySelector('#sweep-' + id);
      requestAnimationFrame(() => requestAnimationFrame(() => next(
        root.activeElement === get('source') && get('source').value === '' &&
        get('newest').hidden && !get('body').hidden && get('time').textContent.includes('studio') &&
        get('band').value === '' && get('bins').textContent === '14'
      )));
    """,
            "args": [],
        },
    ):
        raise AssertionError("Keyboard switch to newest survey failed")
    print("PASS: stale survey stays empty until explicit keyboard switch")
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.querySelector('#sweep-' + id);
get('source').value = 'attic';
get('source').dispatchEvent(new Event('change'));
requestAnimationFrame(() => {
  get('other')?.focus();
  done(!!get('other') && root.activeElement === get('other') && get('body').hidden);
});
""",
            "args": [],
        },
    ):
        raise AssertionError("Named survey shortcut unavailable")
    press_key(post, "\ue007")
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.querySelector('#sweep-' + id);
requestAnimationFrame(() => done(root.activeElement === get('source') &&
  get('source').value === 'studio' && get('actions').hidden && !get('other') &&
  !get('body').hidden && get('time').textContent.includes('studio') &&
  get('band').value === '' && get('bins').textContent === '14'));
""",
            "args": [],
        },
    ):
        raise AssertionError("Named survey shortcut did not preserve the receiver ID")
    print("PASS: keyboard shortcut pins the named survey receiver")
    print("PASS: survey gaps and keyboard readings at 320 CSS pixels and 125% text")
    check_survey_refresh(post, 320)
    request(root, session + "/actions", method="DELETE")
    if not post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = loadFixture('overlap', false).shadowRoot;
      const get = id => root.querySelector('#sweep-' + id);
      requestAnimationFrame(() => {
        root.getElementById('tab-surveys').click();
        requestAnimationFrame(() => requestAnimationFrame(() => {
          get('bin').focus({preventScroll:true});
          get('chart').scrollIntoView({block:'center',behavior:'instant'});
          next(get('reading').textContent.includes('91.5 MHz · -40 dBFS') &&
            get('segment').textContent.includes('91 MHz – 93 MHz'));
        }));
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Missing second segment at the shared frequency")
    for vertical, power in ((0.4, "-51"), (0.125, "-40")):
        pick_chart(post, 320, "sweep-chart", 0.375, vertical)
        result = post(
            "/execute/async",
            {
                "script": """
const [power, done] = arguments;
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const plot = root.getElementById('sweep-chart');
const deadline = performance.now() + 1000;
function inspect() {
  const hit = plot.dataset.hit;
  if (!hit && performance.now() < deadline) return requestAnimationFrame(inspect);
  const focus = root.activeElement?.id, reading = root.getElementById('sweep-reading').textContent;
  done(hit && focus === 'sweep-bin' && reading.includes('91.5 MHz · ' + power + ' dBFS')
    ? true : {hit, focus, reading, power});
}
inspect();
""",
                "args": [power],
            },
        )
        if result is not True:
            raise AssertionError(
                f"Touch missed the selected trace at a shared frequency. {result}"
            )
    press_key(post, "\ue012")  # Left selects the other reading at 91.5 MHz.
    check_survey_peak(
        post,
        320,
        overlap=True,
        capture=lambda: save_capture(
            output / "survey-peak-phone.png", screenshot(root, session, 320, 1080)
        ),
    )
    press_key(post, "\ue004")
    for step, isolated in enumerate((False, True, False)):
        if not post(
            "/execute/sync",
            {
                "script": """
          const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
          const get = id => root.querySelector('#sweep-' + id);
          const isolated = arguments[0];
          const button = get('isolate');
          const rect = button.getBoundingClientRect();
          return root.activeElement === button && rect.top > 25 && rect.bottom < innerHeight &&
            get('reading').textContent.includes('91.5 MHz · -51 dBFS') &&
            get('segment').textContent.includes('90 MHz – 94 MHz') &&
            get('bins').textContent === (isolated ? '4' : '6') &&
            get('peak').textContent.startsWith(isolated ? '-51 dBFS' : '-40 dBFS') &&
            button.textContent === (isolated ? 'Show all segments' : 'Isolate segment') &&
            document.documentElement.scrollWidth <= innerWidth + 1;
        """,
                "args": [isolated],
            },
        ):
            raise AssertionError("Keyboard inspection lost the selected survey segment")
        if isolated:
            save_capture(
                output / "survey-isolated-phone.png",
                screenshot(root, session, 320, 1080),
            )
        if step < 2:
            press_key(post, "\ue007")
    print("PASS: keyboard isolation preserves coincident survey bins")
    result = post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = loadFixture('live-recovery', false).shadowRoot;
      const get = id => root.getElementById(id);
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      (async () => {
        await frame();
        get('tab-spectrum').click();
        await frame();
        if (!get('trace').querySelector('.current')) throw Error('Missing initial live trace');
        get('receiver').value = 'attic';
        get('receiver').dispatchEvent(new Event('change'));
        await frame();
        get('receiver-auto').focus({preventScroll:true});
        get('rf-welcome').closest('section').scrollIntoView({block:'center',behavior:'instant'});
        await frame();
        if (get('trace').childElementCount || get('waterfall').childElementCount ||
            !get('rf-body').hidden || get('capture-summary').textContent ||
            !get('signal-detail').textContent.includes('studio measured') ||
            !get('rf-empty-title').textContent.includes('are out of date') ||
            !get('rf-empty').textContent.includes('attic last measured power') ||
            get('receiver-other').textContent !== 'View studio' ||
            root.activeElement !== get('receiver-auto') ||
            get('receiver-auto').getBoundingClientRect().bottom > innerHeight ||
            document.documentElement.scrollWidth > innerWidth + 1)
          throw Error('Pinned live recovery or rise attribution missing');
        next('ok');
      })().catch(err => next(String(err)));
    """,
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(result)
    save_capture(output / "live-stale-phone.png", screenshot(root, session, 320, 1080))
    press_key(post, "\ue007")
    if not post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => requestAnimationFrame(() => next(
        root.activeElement === get('receiver') && get('receiver').value === '' &&
        get('rf-welcome').hidden && !get('rf-body').hidden &&
        get('capture-summary').textContent.includes('studio') &&
        !!get('trace').querySelector('.current') && !!get('waterfall').childElementCount
      )));
    """,
            "args": [],
        },
    ):
        raise AssertionError("Keyboard return to automatic live selection failed")
    print(
        "PASS: live receiver selection preserves rise attribution and keyboard recovery"
    )
    post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      root.getElementById('heat-inspector').scrollIntoView({block:'center',behavior:'instant'});
      root.getElementById('heat-report').focus({preventScroll:true});
    """,
            "args": [],
        },
    )
    press_key(post, "\ue010")  # End selects the oldest retained report.
    oldest = post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const point = get('heat-point');
      const reading = get('heat-reading').textContent;
      if (root.activeElement !== get('heat-report') || get('heat-report').selectedIndex !== 28)
        return 'Report focus or selection';
      if (!reading.includes('54 s ago') || !reading.includes('strongest in this column')) return reading;
      const change = get('heat-change');
      if (!get('cursor-value').textContent.startsWith('Latest') || change.hidden ||
          !change.textContent.includes('Within 0.1 dB of the latest mean') ||
          !change.textContent.includes('1 gap since this report')) return 'Comparison: ' + change.textContent;
      if (change.getBoundingClientRect().bottom > innerHeight)
        return 'Comparison below viewport by ' + (change.getBoundingClientRect().bottom - innerHeight);
      if (!(Number(point.getAttribute('cy')) > 125) ||
          point.getAttribute('cx') !== get('waterfall').querySelector('.cursor').getAttribute('x1'))
        return 'Chart marker position';
      return document.documentElement.scrollWidth <= innerWidth + 1 || 'Page overflow';
    """,
            "args": [],
        },
    )
    if oldest is not True:
        raise AssertionError(f"Oldest waterfall report: {oldest}")
    save_capture(output / "waterfall-phone.png", screenshot(root, session, 320, 1080))
    print("PASS: waterfall keyboard reading at 320 CSS pixels and 125% text")
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const picker = get('heat-report'), bin = get('bin');
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
const selection = () => [picker.value, bin.value, get('heat-reading').textContent,
  get('heat-change').textContent, bin.getAttribute('aria-valuetext'),
  get('heat-point').getAttribute('cy')];
(async () => {
  const before = selection();
  const same = () => selection().every((value, i) => value === before[i]);
  picker.selectedIndex = 0;
  bin.value = bin.value === '0' ? '1' : '0';
  get('refresh').click();
  await frame();
  if (!same()) return 'redraw changed the pinned reading';
  const now = Date.now;
  try {
    Date.now = () => now() + 8001;
    get('heat-latest').click();
  } finally {
    Date.now = now;
  }
  if (!get('readings').hidden || !same()) return 'late Show latest changed the reading';
  get('refresh').click();
  await frame();
  if (get('readings').hidden || !same()) return 'refresh lost the pinned reading';
  return 'ok';
})().then(done).catch(error => done(String(error)));
""",
            "args": [],
        },
    )
    if result != "ok":
        raise AssertionError(f"Waterfall report recovery. {result}")
    print(
        "PASS: Waterfall kept the selected report and frequency through a delayed reset"
    )
    post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const bin = root.getElementById('bin');
      bin.value = '0';
      bin.dispatchEvent(new Event('input'));
      root.getElementById('peak-jump').focus();
    """,
            "args": [],
        },
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      const value = get('cursor-value').textContent;
      return root.activeElement === get('bin') && get('bin').value === '133' &&
        value.includes('28.4 dB above baseline') && get('bin').getAttribute('aria-valuetext') === value &&
        get('heat-report').selectedIndex === 28 && get('heat-reading').textContent.includes('54 s ago') &&
        !get('heat-reading').textContent.includes('baseline') && document.documentElement.scrollWidth <= innerWidth + 1;
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Peak shortcut changed the report or lost the live comparison"
        )
    print("PASS: keyboard peak jump and baseline comparison with pinned history")
    post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.getElementById('heat-report').focus();
""",
            "args": [],
        },
    )
    press_key(post, "\ue004")  # Tab to Show latest.
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
return root.activeElement === get('heat-report') && get('heat-report').value === '' &&
  get('heat-latest').disabled && get('heat-change').hidden && get('bin').value === '133' &&
  get('heat-reading').textContent.includes('just now') &&
  document.documentElement.scrollWidth <= innerWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError("Returning to the latest report lost focus or frequency")
    print("PASS: keyboard return to latest waterfall reading at the selected frequency")
    press_key(post, "\ue004", shift=True)  # Show gap, just before Report time.
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
const button = get('heat-gap-next');
return root.activeElement === get('heat-report') && get('heat-report').selectedIndex === 19 &&
  button.disabled && button.getBoundingClientRect().height >= 44 &&
  get('heat-gap-count').textContent === '1 gap in view' &&
  get('heat-reading').textContent.includes('2 missing windows before this report') &&
  !get('heat-change').textContent.includes('gap') && get('bin').value === '133' &&
  get('heat-change').getBoundingClientRect().bottom <= innerHeight + 1 &&
  document.documentElement.scrollWidth <= innerWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError("Show gap lost the report, focus or selected frequency")
    save_capture(
        output / "waterfall-gap-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue004")  # Show latest.
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
return root.activeElement === get('heat-report') && get('heat-report').value === '' &&
  !get('heat-gap-next').disabled && get('bin').value === '133';
""",
            "args": [],
        },
    ):
        raise AssertionError("Could not resume live readings after a gap")
    print("PASS: keyboard inspection of a waterfall gap and return to live readings")
    check_spectrum_picks(post, 320)
    check_live_marker(post, 320, output, root, session)
    learning = post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = loadFixture('learning', false).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('tab-spectrum').click();
        requestAnimationFrame(() => {
          get('rf-body').scrollIntoView({block:'start',behavior:'instant'});
          window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
          requestAnimationFrame(() => {
            const metrics = get('rf-body').querySelector('.metrics');
            const bounds = metrics.getBoundingClientRect();
            const bar = metrics.querySelector('progress');
            const note = get('baseline-note');
            const box = note.getBoundingClientRect();
            const aligned = [...metrics.children].every(row => {
              const label = row.querySelector('dt').getBoundingClientRect();
              const value = row.querySelector('dd').getBoundingClientRect();
              return Math.abs(value.right - bounds.right) <= 1 && label.right + 8 <= value.left;
            });
            const intact = ['peak','peak-freq','bin-size','baseline-status'].every(id => {
              const range = document.createRange();
              range.selectNodeContents(get(id));
              return range.getClientRects().length === 1;
            });
            if (!aligned || !intact || bounds.top < document.querySelector('.fixture').offsetHeight ||
                get('peak-jump').getBoundingClientRect().height < 44)
              return next('Narrow live metrics: aligned=' + aligned + ', intact=' + intact + ', top=' + bounds.top);
            if (!bar || bar.value !== 3 || bar.max !== 8 || bar.getBoundingClientRect().width < 44 ||
                bar.getBoundingClientRect().height < 4 || bar.closest('[role="status"]'))
              return next('Missing or misplaced live baseline progress');
            next(box.top >= 0 && box.bottom < innerHeight && box.height > 0 &&
              parseFloat(getComputedStyle(note).fontSize) < parseFloat(getComputedStyle(get('peak')).fontSize) &&
              document.documentElement.scrollWidth <= innerWidth + 1 &&
              note.textContent.includes('power reference changed') &&
              note.textContent.includes('studio starts after 8 comparable reports') &&
              get('baseline-status').textContent === '3 of 8 reports' &&
              get('trace-baseline').hidden && !get('cursor-value').textContent.includes('baseline') &&
              !!get('trace').querySelector('.current') && !get('trace').querySelector('.reference'));
          });
        });
      });
    """,
            "args": [],
        },
    )
    if learning is not True:
        raise AssertionError(
            f"Learning explanation, progress or current trace missing: {learning}"
        )
    save_capture(output / "baseline-phone.png", screenshot(root, session, 320, 1080))
    for size, name in (
        (200, "waterfall-large-text-phone.png"),
        (125, "precision-phone.png"),
    ):
        precision = post(
            "/execute/async",
            {
                "script": """
          const [size, done] = arguments;
          document.documentElement.style.fontSize = size + '%';
          const root = loadFixture('live', true, {precision:true}).shadowRoot;
          const get = id => root.getElementById(id);
          const bounds = node => node.getBoundingClientRect();
          requestAnimationFrame(() => {
            get('tab-spectrum').click();
            requestAnimationFrame(() => {
              get('trace').scrollIntoView({block:'start',behavior:'instant'});
              window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
              requestAnimationFrame(() => {
                if (innerWidth !== 320 || parseFloat(getComputedStyle(document.documentElement).fontSize) !== size * .16)
                  return done('Wrong phone size or text scale');
                for (const id of ['trace', 'waterfall']) {
                  const chart = get(id);
                  const box = bounds(chart);
                  const ticks = [...chart.querySelectorAll('.axis-label')];
                  const labels = ticks.map(tick => tick.textContent);
                  if (labels.join('|') !== '60,123.456781|60,123.456972') return done(id + ' ' + labels);
                  const [first, last] = ticks.map(bounds);
                  if (first.bottom + 2 > last.top || first.left < box.left || first.right > box.right ||
                      last.left < box.left || last.right > box.right || last.bottom > box.bottom ||
                      first.height < size * .112 || last.height < size * .112) return done(id + ' endpoint layout');
                  const area = bounds(chart.querySelector('.plot-target'));
                  if (area.width < box.width / 2) return done(id + ' drawing area too narrow');
                  for (const value of chart.querySelectorAll('text:not(.axis-label)')) {
                    const label = bounds(value);
                    if (label.left < box.left - 1 || label.right > area.left - 2 || label.bottom > first.top)
                      return done(id + ' vertical label ' + value.textContent);
                  }
                }
                const ages = [...get('waterfall').querySelectorAll('text[data-age]')];
                if (ages.map(el => el.textContent).join('/') !== 'just now/54 s ago' ||
                    bounds(ages[0]).bottom + 4 > bounds(ages[1]).top ||
                    Math.abs(bounds(get('trace').querySelector('.plot-target')).left -
                      bounds(get('waterfall').querySelector('.plot-target')).left) > 1)
                  return done('Age labels or chart alignment');
                if (size === 200) {
                  const marker = bounds(get('marker-toggle'));
                  if (marker.top < bounds(get('bin')).bottom || marker.height < 44 ||
                      marker.left < 0 || marker.right > innerWidth) return done('Live marker at large text');
                  const picker = bounds(get('heat-report'));
                  const button = bounds(get('heat-latest'));
                  const scale = get('heat-scale');
                  if (button.top < picker.bottom || button.height < 44 || scale.scrollWidth > scale.clientWidth + 1)
                    return done('Waterfall controls or scale');
                  get('waterfall').scrollIntoView({block:'start',behavior:'instant'});
                  window.scrollBy(0, -document.querySelector('.fixture').offsetHeight - 8);
                }
                const bin = get('bin');
                bin.value = bin.max;
                bin.dispatchEvent(new Event('input'));
                done(get('cursor-value').textContent.includes('60,123.456972 MHz') &&
                  document.documentElement.scrollWidth <= innerWidth + 1);
              });
            });
          });
        """,
                "args": [size],
            },
        )
        if precision is not True:
            raise AssertionError(
                f"One-hertz frequency labels or cursor at {size}%: {precision}"
            )
        save_capture(output / name, screenshot(root, session, 320, 1080))
    if not post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = loadFixture('mixed-power', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('go-spectrum').focus({preventScroll:true});
        get('next-step-title').closest('section').scrollIntoView({block:'center',behavior:'instant'});
        requestAnimationFrame(() => {
          const buttons = [...get('power-coverage').querySelectorAll('button')];
          const bar = get('power-coverage').querySelector('progress');
          next(get('signal-detail').textContent.includes('1 of 3 receivers can trigger alerts') &&
            buttons.length === 3 && !buttons[0].textContent.includes('MHz') &&
            buttons[0].textContent.includes('Last measured 1 min 20 s ago') &&
            buttons[1].textContent.includes('Learning · 3 of 8 reports') &&
            bar?.value === 3 && bar.max === 8 && bar.getAttribute('aria-label').includes('garage') &&
            bar.offsetWidth > 0 && bar.getBoundingClientRect().right <= innerWidth &&
            buttons[2].textContent.includes('Monitoring') &&
            buttons.every(button => {
              const box = button.getBoundingClientRect();
              return box.height >= 44 && box.top >= 0 && box.bottom <= innerHeight;
            }) && document.documentElement.scrollWidth <= innerWidth + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Mixed receiver coverage missing or clipped")
    press_key(post, "\ue004")
    save_capture(
        output / "receiver-coverage-phone.png", screenshot(root, session, 320, 1080)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => requestAnimationFrame(() => next(
        root.activeElement === get('tab-spectrum') && get('receiver').value === 'attic' &&
        get('rf-empty-title').textContent.includes('are out of date') &&
        get('rf-empty').textContent.includes('attic last measured power') && get('rf-body').hidden
      )));
    """,
            "args": [],
        },
    ):
        raise AssertionError("Keyboard inspection showed another receiver")
    print("PASS: mixed receiver coverage and keyboard inspection at 320 CSS pixels")
    if not post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = loadFixture('missing-power', false).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        const buttons = get('power-coverage').querySelectorAll('button');
        if (buttons.length !== 2 || !buttons[0].textContent.includes('No report received') ||
            buttons[0].textContent.includes('MHz') ||
            !get('signal-detail').textContent.includes('1 of 2 receivers can trigger alerts')) return next(false);
        buttons[0].click();
        requestAnimationFrame(() => {
          get('rf-welcome').closest('section').scrollIntoView({block:'center',behavior:'instant'});
          requestAnimationFrame(() => {
            const box = get('rf-empty').getBoundingClientRect();
            next(get('receiver').value === 'attic_receiver_north' && get('rf-body').hidden &&
              get('receiver-other').textContent === 'View studio' &&
              get('watch-settings').offsetHeight >= 44 && get('watch-settings').textContent === 'Review receiver IDs' &&
              get('watch-settings').href === get('settings-link').href &&
              get('rf-empty').textContent.includes('ID must match “attic_receiver_north” exactly') &&
              !get('receiver-auto').hidden && box.height > 0 && box.top >= 0 && box.bottom <= innerHeight &&
              document.documentElement.scrollWidth <= innerWidth + 1);
          });
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Missing receiver unavailable or another source substituted"
        )
    save_capture(
        output / "missing-receiver-phone.png", screenshot(root, session, 320, 1080)
    )
    post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
root.getElementById('receiver-other').focus();
""",
            "args": [],
        },
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const get = id => root.getElementById(id);
requestAnimationFrame(() => requestAnimationFrame(() => done(
  root.activeElement === get('receiver') && get('receiver').value === 'studio' &&
  !get('receiver-other') && get('watch-settings').hidden && get('rf-welcome').hidden && !get('rf-body').hidden &&
  get('capture-summary').textContent.includes('studio') && !!get('trace').querySelector('.current')
)));
""",
            "args": [],
        },
    ):
        raise AssertionError("Keyboard shortcut did not pin the named receiver")
    print("PASS: expected receiver without a report stays selectable on phone")
    print("PASS: keyboard shortcut pins the named live receiver")
    if not post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
const currentId = 'West'.repeat(8);
const missingId = 'East'.repeat(8);
const root = loadFixture('missing-power', true, {currentId, missingId}).shadowRoot;
const get = id => root.getElementById(id);
const fits = node => node.scrollWidth <= node.clientWidth + 1;
requestAnimationFrame(() => {
  const item = [...get('power-coverage').children].find(row => row.dataset.id === missingId);
  if (!item) return done(false);
  item.firstElementChild.click();
  requestAnimationFrame(() => {
    const button = get('receiver-other');
    const select = get('receiver'), value = select.nextElementSibling;
    if (!button || button.textContent !== 'View ' + currentId ||
        !get('rf-empty').textContent.includes(missingId) ||
        value.textContent !== missingId + ' · Missing' || value.offsetHeight <= 44 ||
        value.offsetHeight !== select.offsetHeight || value.offsetWidth !== select.offsetWidth ||
        ![value, button, get('rf-empty'), get('rf-welcome')].every(fits) ||
        button.offsetWidth !== get('receiver-auto').offsetWidth ||
        document.documentElement.scrollWidth > innerWidth + 1) return done(false);
    button.click();
    requestAnimationFrame(() => done(
      get('receiver').value === currentId && !get('rf-body').hidden &&
      value.textContent === select.selectedOptions[0].text && value.textContent.includes(currentId) &&
      fits(value) && getComputedStyle(value).outlineStyle !== 'none' &&
      get('capture-summary').textContent.includes(currentId) &&
      fits(get('capture-summary')) && document.documentElement.scrollWidth <= innerWidth + 1
    ));
  });
});
""",
            "args": [],
        },
    ):
        raise AssertionError("Long receiver IDs clipped the shortcut or live reading")
    print("PASS: long receiver IDs fit before and after selection at 320 CSS pixels")
    if not post(
        "/execute/async",
        {
            "script": """
      const next = arguments[arguments.length - 1];
      const root = loadFixture('case-power', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        const item = [...get('power-coverage').children].find(row => row.dataset.id === 'Studio');
        if (!item?.textContent.includes('Check ID capitalization')) return next(false);
        item.querySelector('button').click();
        requestAnimationFrame(() => {
          get('rf-welcome').closest('section').scrollIntoView({block:'center',behavior:'instant'});
          requestAnimationFrame(() => {
            const box = get('rf-empty').getBoundingClientRect();
            const ids = get('rf-empty').querySelectorAll('dd');
            const link = get('watch-settings');
            link.focus({ preventScroll: true });
            next(get('receiver').value === 'Studio' && get('rf-body').hidden &&
              get('receiver').selectedOptions[0].textContent === 'Studio · Missing' &&
              get('receiver-message').textContent === 'No reports from Studio yet.' &&
              get('receiver-actions').childElementCount === 0 &&
              ids.length === 2 && ids[0].textContent === 'Studio' && ids[1].textContent === 'studio' &&
              ids[0].querySelector('mark')?.textContent === 'S' && ids[1].querySelector('mark')?.textContent === 's' &&
              ids[0].getBoundingClientRect().left === ids[1].getBoundingClientRect().left &&
              get('rf-empty').textContent.includes('Receiver IDs to watch') &&
              root.activeElement === link && link.offsetHeight >= 44 && link.getBoundingClientRect().bottom <= innerHeight &&
              link.getBoundingClientRect().top - box.bottom >= 8 &&
              get('receiver-other').getBoundingClientRect().top - link.getBoundingClientRect().bottom >= 8 &&
              link.scrollWidth <= link.clientWidth + 1 && get('receiver-other').textContent === 'View studio' &&
              get('receiver-watch').dataset.fault === 'true' &&
              box.height > 0 && box.top >= 0 && box.bottom <= innerHeight &&
              document.documentElement.scrollWidth <= innerWidth + 1);
          });
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Case-sensitive receiver selection was lost")
    save_capture(output / "receiver-id-phone.png", screenshot(root, session, 320, 1080))
    print("PASS: case-only spelling difference preserves the selected ID and fault")
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const missingId = 'West'.repeat(8), currentId = missingId.toLowerCase();
      const root = loadFixture('case-power', true, {currentId, missingId}).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        const button = [...get('power-coverage').children].find(row => row.dataset.id === missingId);
        if (!button) return done(false);
        button.firstElementChild.click();
        requestAnimationFrame(() => {
          const ids = [...get('rf-empty').querySelectorAll('dd')];
          done(ids.length === 2 && ids[0].textContent === missingId && ids[1].textContent === currentId &&
            ids.every(node => node.querySelectorAll('mark').length === 8 && node.scrollWidth <= node.clientWidth + 1) &&
            get('receiver-other').value === currentId && document.documentElement.scrollWidth <= innerWidth + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError(
            "Long case differences overflowed or lost the matching sender"
        )
    if not post(
        "/execute/async",
        {
            "script": """
      const done = arguments[arguments.length - 1];
      const root = loadFixture('paused-power', true).shadowRoot;
      const get = id => root.getElementById(id);
      requestAnimationFrame(() => {
        get('tab-spectrum').click();
        requestAnimationFrame(() => {
          const link = get('watch-settings');
          link.focus();
          const value = get('receiver').nextElementSibling;
          done(root.activeElement === link && link.href === get('settings-link').href &&
            value.textContent === 'Automatic (power rises first)' && value.scrollWidth <= value.clientWidth + 1 &&
            value.offsetHeight === get('receiver').offsetHeight &&
            link.textContent === 'Receiver settings' && link.offsetHeight >= 44 &&
            get('receiver-watch').dataset.fault === 'false' && get('rf-setup').hidden &&
            get('rf-empty').textContent.includes('Allow external receiver reports') &&
            get('rf-body').hidden && !get('example-toggle').hidden && document.documentElement.scrollWidth <= innerWidth + 1);
        });
      });
    """,
            "args": [],
        },
    ):
        raise AssertionError("Paused receiver settings unavailable")
    save_capture(
        output / "receiver-paused-phone.png", screenshot(root, session, 320, 1080)
    )
    print("PASS: watch settings and maximum-length ID comparison fit at 320 CSS pixels")
    check_event_list(post, 320, "125%")
    save_capture(
        output / "events-large-text-phone.png", screenshot(root, session, 320, 1080)
    )
    check_event_filter(root, session, post, output)
    check_latest_event(post)
    check_event_pages(root, session, post, output, 320, 1080)
    check_review_actions(root, session, post, output)
    check_review_conflict(root, session, post, output)
    check_review_status(root, session, post, output)
    check_sample_spectrum(root, session, post, output, phone_height)

    post(
        "/goog/cdp/execute",
        {
            "cmd": "Emulation.setDeviceMetricsOverride",
            "params": {
                "width": width,
                "height": height,
                "deviceScaleFactor": 1,
                "mobile": True,
            },
        },
    )
    result = post(
        "/execute/async",
        {
            "script": """
const done = arguments[arguments.length - 1];
document.documentElement.style.fontSize = '100%';
const root = loadFixture('activity', false).shadowRoot;
root.querySelector('#tab-events').click();
requestAnimationFrame(() => requestAnimationFrame(() => {
  const button = root.querySelector('#events-sources');
  button.focus();
  const box = button.getBoundingClientRect();
  const copy = root.querySelector('#rises-empty').getBoundingClientRect();
  const settings = root.querySelector('#events-settings');
  const link = settings.getBoundingClientRect();
  done(root.activeElement === button && box.height >= 44 && box.bottom <= innerHeight &&
    root.querySelector('#signal-status').textContent === 'No recent power readings' &&
    box.top - copy.bottom >= 12 && button.textContent === 'View sources' &&
    settings.textContent === 'Receiver settings' && settings.href === root.querySelector('#settings-link').href &&
    link.height >= 44 && link.left >= 0 && link.right <= innerWidth && link.bottom <= innerHeight &&
    (link.top >= box.bottom + 7 || link.left >= box.right + 7) &&
    box.left >= 0 && box.right <= innerWidth && root.querySelector('#rises-guide').hidden &&
    root.querySelector('#rises-empty').textContent.includes('External reports are off'));
}));
""",
            "args": [],
        },
    )
    if not result:
        raise AssertionError("Missing or clipped receiver guidance on Events")
    frame_phone_header(post, "#events-settings")
    save_capture(
        output / "events-empty-phone.png", screenshot(root, session, width, height)
    )
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
return root.activeElement === root.querySelector('#tab-sources') && !root.querySelector('#page-sources').hidden;
""",
            "args": [],
        },
    ):
        raise AssertionError("Events shortcut did not focus Radio sources")
    check_event_list(post, width, "100%")
    frame_phone_header(post, "#rises-table .prepare-evidence")
    save_capture(output / "events-phone.png", screenshot(root, session, width, height))
    result = post("/execute/async", {"script": REVIEW, "args": []})
    if result != "ok":
        raise AssertionError(result)
    save_capture(output / "review-phone.png", screenshot(root, session, width, height))
    print("PASS: prepared evidence and late telemetry on phone")
    press_key(post, "\ue004")  # Tab from Save JSON to the saved spectrum.
    press_key(post, "\ue010")  # End
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      return root.activeElement === get('event-bin') && get('event-bin').value === '16' &&
        get('event-value').textContent.includes('at baseline') &&
        get('event-trace').querySelector('.hot').getAttribute('x1') !==
          get('event-trace').querySelector('.cursor').getAttribute('x1');
    """,
            "args": [],
        },
    ):
        raise AssertionError("Keyboard selection missed the last event bin")
    check_event_pick(post, width)
    save_capture(
        output / "review-selected-phone.png", screenshot(root, session, width, height)
    )
    press_key(post, "\ue004")
    press_key(post, "\ue007")  # Event frequency
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      const get = id => root.getElementById(id);
      return root.activeElement === get('event-bin') && get('event-bin').value === '8' &&
        get('event-bin').getAttribute('aria-valuetext').includes('23 dB above baseline') &&
        get('event-trace').querySelector('.hot').getAttribute('x1') ===
          get('event-trace').querySelector('.cursor').getAttribute('x1');
    """,
            "args": [],
        },
    ):
        raise AssertionError("Keyboard return missed the event frequency")
    print("PASS: saved spectrum keyboard comparison and return to event frequency")
    press_key(post, "\ue004")  # Event frequency
    press_key(post, "\ue004")  # Exact UTC timestamps
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
const details = root.querySelector('#context-review details');
return details.open && details.textContent.includes('07:59:48.500 UTC') &&
  root.activeElement === details.querySelector('summary') && details.scrollWidth <= details.clientWidth + 1;
""",
            "args": [],
        },
    ):
        raise AssertionError("Exact UTC timestamps were inaccessible or clipped")
    press_key(post, "\ue004")  # Close review
    press_key(post, "\ue007")
    if not post(
        "/execute/sync",
        {
            "script": """
      const root = document.querySelector('spectrum-observatory-panel').shadowRoot;
      return root.activeElement === root.querySelector('.prepare-evidence') &&
        root.querySelector('#review-close').hidden && root.querySelector('#context-review').hidden &&
        !root.querySelector('#evidence-save').hasAttribute('href');
    """,
            "args": [],
        },
    ):
        raise AssertionError("Closing a review lost the event or retained its download")
    print("PASS: mobile event labels and keyboard return from review")
    check_sessions(post, output / "exercises")
    logs = post("/se/log", {"type": "browser"})
    if logs:
        raise AssertionError(f"Unexpected browser warnings or errors: {logs[:3]}")
    print("PASS: sensor shortcuts and clean fixture console")


def run_hosted_browser(output, check):
    if (
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
    ):
        raise SystemExit("This check launches a browser only on a GitHub-hosted runner")
    driver = shutil.which("chromedriver")
    if driver is None:
        raise SystemExit("The runner must provide ChromeDriver on PATH")
    output.mkdir(parents=True, exist_ok=False)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    with subprocess.Popen(
        [driver, f"--port={port}"], stdin=subprocess.DEVNULL
    ) as process:
        session = None
        try:
            for _ in range(40):
                if process.poll() is not None:
                    raise RuntimeError("ChromeDriver exited")
                try:
                    if request(origin, "/status")["ready"]:
                        break
                except OSError:
                    pass
                time.sleep(0.125)
            else:
                raise TimeoutError("ChromeDriver did not start")
            # A ready driver still needs to launch a fresh Chrome process.
            # Do not retry a creation request that may already own a session.
            started = time.monotonic()
            result = request(
                origin,
                "/session",
                {
                    "capabilities": {
                        "alwaysMatch": {
                            "browserName": "chrome",
                            "goog:loggingPrefs": {"browser": "WARNING"},
                            "timeouts": {"script": 8000, "pageLoad": 8000},
                            "goog:chromeOptions": {
                                "args": [
                                    "--headless",
                                    "--disable-background-networking",
                                    "--disable-dev-shm-usage",
                                    "--no-first-run",
                                    "--hide-scrollbars",
                                ]
                            },
                        }
                    }
                },
                timeout=60,
            )
            print(
                f"Chrome session created in {time.monotonic() - started:.2f} s",
                flush=True,
            )
            session_id = result["sessionId"]
            if not session_id.isalnum() or len(session_id) > 64:
                raise ValueError("Unexpected WebDriver session ID")
            session = "/session/" + session_id
            check(origin, session, output)
        finally:
            try:
                if session is not None:
                    request(origin, session, method="DELETE")
            finally:
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=4)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run_hosted_browser(parser.parse_args().output, exercise)


if __name__ == "__main__":
    main()
