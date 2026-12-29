"""Replay isolated Marketplace WebSocket responses in hosted Chrome only."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from functools import partial
from hashlib import sha256
from pathlib import Path

from sidebar_browser import (
    WAIT_FOR_STILL_PANEL,
    press_key,
    request,
    run_hosted_browser,
    save_capture,
    screenshot,
    select_at,
)

PANEL = "custom_components/spectrum_observatory/panel.js"
SHELL = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Isolated Marketplace replay</title>
<style>body { margin: 0; background: #101721; font: 16px system-ui, sans-serif; }</style>
<body><script src="panel.js"></script></body></html>"""

# Advance only when the test requests it. A background poll can repeat the
# current response but must obey the same contract as the first request.
MOUNT = """
const [recording, mode] = arguments;
const panel = document.createElement('spectrum-observatory-panel');
const connection = {socket: {}};
const state = window.replay = {
  panel, index: 0, calls: [], errors: [], pending: mode !== 'settings' && Boolean(recording.pending)
};
const user = {id: 'admin', is_admin: true};
function reject(message) {
  state.errors.push(message);
  throw Error(message);
}
async function callWS({type, view, ...extra}) {
  if (mode === 'settings' && type === 'spectrum_observatory/export_rise') {
    const file = recording.settings.files.find(item => item.evidence_id === extra.evidence_id);
    if (!file || file.evidence_id !== recording.settings.frames[state.index].recent_rises?.[0]?.evidence_id)
      reject('Review requested for a retired event');
    return structuredClone(file);
  }
  if (type !== 'spectrum_observatory/snapshot' || Object.keys(extra).length)
    reject('Unexpected command or selection');
  state.calls.push(view ?? 'full');
  if (state.pending) {
    if (mode === 'current' && state.calls.length === 1 && view === 'summary')
      throw structuredClone(recording.pending.error);
    if (view !== undefined) reject('Expected a legacy request');
    return structuredClone(recording.pending.frame);
  }
  const reply = mode === 'old' ? recording.full[state.index]
    : mode === 'bluetooth' ? recording.bluetooth[state.index]
    : mode === 'wifi' ? recording.wifi[state.index]
    : mode === 'mesh' ? recording.mesh[state.index]
    : mode === 'settings' ? recording.settings.frames[state.index]
    : mode === 'empty' ? recording.empty : recording.frames[state.index];
  if (reply?.error && view === 'summary') throw structuredClone(reply.error);
  if (!reply || view !== reply.view) reject('Wrong snapshot after setup or reconnect');
  return structuredClone(reply);
}
const viewer = connected => ({connection, user, connected, callWS, themes: {darkMode: true}});
state.restart = () => {
  panel.hass = viewer(false);
  if (mode === 'current' && !panel.shadowRoot.getElementById('workspace-body').hidden)
    reject('Disconnected readings still visible');
  state.pending = false;
  connection.socket = {};
  panel.hass = viewer(true);
};
panel.narrow = innerWidth < 700;
panel.hass = viewer(true);
document.body.append(panel);
window.scrollTo(0, 0);
"""

CHECK = (
    WAIT_FOR_STILL_PANEL
    + """
const [step, done] = arguments;
const {panel, calls, errors} = window.replay;
const root = panel.shadowRoot, get = id => root.getElementById(id);
function bluetooth(step) {
  const link = get('ble-count-link'), stats = get('ble-stats');
  const count = get('ble-count').textContent, peak = get('ble-peak').textContent;
  if (step === 'ble-start') return link.checkVisibility() &&
    link.textContent === '0 addresses seen in the last minute' &&
    get('go-sources').textContent === 'View Bluetooth';
  if (step === 'ble-back') return root.activeElement === link && link.checkVisibility() &&
    link.textContent === '1 address seen in the last minute';
  if (root.activeElement !== get('ble-title')) return 'Bluetooth heading lost focus';
  const sheet = get('ble-title').closest('section').getBoundingClientRect();
  const wifi = get('wifi-title').closest('section').getBoundingClientRect();
  if (sheet.bottom > wifi.top || Math.abs(sheet.width - wifi.width) > 1)
    return 'Bluetooth shortcut left another report ahead of or beside Bluetooth';
  if (step === 'ble-reading') {
    const graph = get('ble-history').getBoundingClientRect(), summary = stats.getBoundingClientRect();
    const lastLink = get('ble-tx-link').getBoundingClientRect();
    if (!graph.width || (innerWidth > 860 ? graph.left < summary.right || graph.width < summary.width
      : graph.top < lastLink.bottom)) return 'Bluetooth history overlaps or loses space to the summary';
  }
  if (step === 'ble-removed') {
    const setup = get('ble-setup').querySelector('a:not([hidden])');
    return !stats.checkVisibility() && count === '—' && peak === '—' &&
      !get('ble-tx-summary').checkVisibility() && !get('ble-history').checkVisibility() &&
      setup?.getAttribute('href') === '/config/bluetooth/adapter-info' && setup.checkVisibility();
  }
  if (!stats.checkVisibility() || get('ble-scanners').textContent !== '1') return 'Missing scanner count';
  if (step === 'ble-zero') return count === '0' && peak === '—' && !get('ble-peak').checkVisibility() &&
    !get('ble-tx-summary').checkVisibility() && get('ble-status').textContent.includes('last minute');
  const paused = step === 'ble-paused';
  if (get('signal-detail').textContent.includes('Saved reports stay visible') !== paused)
    return 'Unexpected scanner pause status';
  return count === '1' && peak === (step === 'ble-returned' ? '-55 dBm' : '-42 dBm') &&
    get('ble-tx-value').textContent === (step === 'ble-returned' ? '8 dBm' : '0 dBm') &&
    get('ble-peak').checkVisibility() && get('ble-tx-summary').checkVisibility();
}
function settings(step) {
  const state = window.replay, events = get('rises-rows');
  if (step === 'settings-overview') return get('signal-status').textContent === 'Sustained power rise' &&
    (innerWidth < 700 ? get('views-all') : get('tab-events')).checkVisibility();
  const review = events.querySelector('.prepare-evidence'), link = get('evidence-save');
  const title = get('signal-status').textContent, empty = get('rises-empty');
  const restricted = get('workspace-body').hidden;
  if (step === 'settings-denied' || step === 'settings-reload') {
    const old = state.prepared;
    if (!old || old.isConnected || old.hasAttribute('href') || old.hasAttribute('download') ||
        !link.hidden || events.childElementCount || root.textContent.includes('legacy-option'))
      return 'Retired download or receiver still present';
    if (step === 'settings-denied') return restricted && get('settings-link').hidden && get('refresh').hidden &&
      root.activeElement === get('signal-status') && title === 'Administrator access required';
    return !restricted && title === 'Waiting for Spectrum Observatory' && empty.checkVisibility() &&
      root.activeElement === empty && empty.textContent === 'Recent events are unavailable.';
  }
  if (restricted || get('page-events').hidden || !get('settings-link').checkVisibility())
    return 'Events or settings missing';
  if (step === 'settings-reset') return !review && !link.checkVisibility() &&
    get('rises-title').textContent === 'No events yet' && empty.textContent.includes('Waiting for legacy-option') &&
    !get('sensor-readings').querySelector('meter');
  if (events.childElementCount !== 1 || !review?.checkVisibility() ||
      !get('rises-guide').checkVisibility() || !get('rises-guide').textContent.includes('Save events before changing settings'))
    return 'Missing power event or history warning';
  if (step === 'settings-start') {
    state.first = review.dataset.evidenceId;
    return Boolean(state.first) && get('settings-link').getAttribute('href') === '/config/integrations/integration/spectrum_observatory';
  }
  if (step === 'settings-new') return review.dataset.evidenceId !== state.first &&
    root.activeElement === get('rises-table') && link.hidden;
  if (step === 'settings-restored') return review.dataset.evidenceId !== state.first && link.hidden &&
    root.activeElement === get('tab-events') && get('tab-events').getAttribute('aria-selected') === 'true';
  if (!link.checkVisibility() || !link.download.includes(review.dataset.evidenceId) ||
      !link.href.startsWith('blob:') || root.activeElement !== link) return 'Review unavailable';
  if (step === 'settings-unchanged') return state.prepared === link && review.dataset.evidenceId === state.first;
  state.prepared = link;
  return true;
}
function mesh(step) {
  const action = get('go-sources'), table = get('paths-table');
  const controller = step === 'mesh-start' || step === 'mesh-controller';
  const restored = step === 'mesh-recovered' || step === 'mesh-back';
  const count = controller ? 5 : restored ? 6 : 3;
  const reports = [...table.querySelectorAll('[data-current-mesh]')];
  if (reports.length !== count || !reports.some(row => /Zigbee · ZHA.*-68 dBm/.test(row.textContent)) ||
      !reports.some(row => /Controller 2.*-95 dBm/.test(row.textContent)) ||
      get('measure-power').textContent !== 'No report' || !get('measurement-sheet').hidden)
    return 'Lost a sibling report, inferred RF power or showed a contradictory empty list';
  const selected = table.querySelector('[data-mesh-outage][aria-current]');
  const issue = table.querySelector('[data-mesh-outage]');
  if (restored) {
    if (issue || get('overview-mesh').textContent !== '6 diagnostic reports' ||
        action.textContent !== 'View diagnostics') return 'Issue remained after recovery';
    return step === 'mesh-back' ? root.activeElement === action && action.checkVisibility()
      : root.activeElement === table && table.checkVisibility();
  }
  const title = controller ? 'Check Z-Wave JS' : 'Check Matter';
  const symptom = controller ? /Controller 1.*Driver not ready/ : /Matter server 1.*Device list unavailable/;
  if (get('signal-status').textContent !== title || !symptom.test(issue?.textContent) ||
      action.textContent !== 'View issue' || !get('overview-mesh').textContent.includes('Partial coverage'))
    return 'Overview and diagnostics disagree';
  if (step === 'mesh-start' || step === 'mesh-changed') return action.checkVisibility() &&
    action.offsetWidth >= 44 && action.offsetHeight >= 44 && (controller || root.activeElement === action);
  if (root.activeElement !== table || !table.checkVisibility()) return 'Lost report list focus';
  if (step === 'mesh-cleared') return !selected;
  if (selected !== issue || !selected.checkVisibility()) return 'Wrong report selected';
  const bounds = selected.getBoundingClientRect(), region = table.getBoundingClientRect();
  return bounds.top >= Math.max(0, region.top) - 1 && bounds.top < Math.min(innerHeight, region.bottom);
}
function wifi(step) {
  const action = get('go-sources');
  if (step === 'wifi-start') return get('signal-status').textContent === '5 Wi-Fi adapters found' &&
    get('trend-title').textContent === 'Wi-Fi bands' && get('overview-wifi').textContent === 'Transmit power setting' &&
    get('measure-power').textContent === 'No report' && action.textContent === 'View Wi-Fi' &&
    action.checkVisibility() && action.offsetWidth >= 44 && action.offsetHeight >= 44;
  if (step === 'wifi-back') return root.activeElement === action && action.checkVisibility() &&
    get('trend-title').textContent === 'Adapter busy time' &&
    get('overview-wifi-plot').querySelector('meter')?.value === 37;
  if (root.activeElement !== get('wifi-title') || get('wifi-select').value !== 'Home Assistant:radio-2' ||
      get('wifi-select').options.length !== 4 || !get('wifi-method').textContent.includes('4 of 5 interfaces'))
    return 'Lost the selected interface or its coverage';
  const tx = get('wifi-tx'), survey = get('wifi-survey');
  if (!tx.checkVisibility() || get('wifi-tx-levels').textContent !== '20 dBm' ||
      !get('wifi-tx-note').textContent.includes('radio is idle') ||
      !get('wifi-queue-readings').textContent.includes('Packets waiting0Bytes waiting0') ||
      get('wifi-channel-viz').checkVisibility()) return 'Missing setting or queue, or false channel list';
  const meter = get('wifi-busy-meter'), busy = get('wifi-busy-value'), noise = get('wifi-noise-value');
  if (step === 'wifi-settings' || step === 'wifi-gap') {
    const option = get('wifi-select').selectedOptions[0];
    return option.textContent === 'radio-2 · Settings' && option.title.includes('Transmit power setting') &&
      !busy.checkVisibility() && !noise.checkVisibility() && !busy.textContent && !noise.textContent &&
      !meter.hasAttribute('aria-valuetext') && !get('wifi-survey-limits').checkVisibility();
  }
  if (!survey.checkVisibility() || !noise.checkVisibility() || noise.textContent !== '-96 dBm' ||
      !get('wifi-frequency').textContent.includes('5,180 MHz') ||
      survey.getBoundingClientRect().bottom > tx.getBoundingClientRect().top + 1)
    return 'Expected channel measurements before the driver setting';
  if (step === 'wifi-first' || step === 'wifi-resumed')
    return !busy.checkVisibility() && !meter.hasAttribute('aria-valuetext') &&
      get('wifi-interval').textContent === 'Waiting for a second reading.';
  const percent = {'wifi-zero':0, 'wifi-busy':24, 'wifi-returned':37}[step];
  return meter.checkVisibility() && busy.checkVisibility() && meter.value === percent &&
    busy.textContent === percent + '%' && meter.getAttribute('aria-valuetext')?.startsWith(percent + '% busy') &&
    get('wifi-survey-limits').textContent.includes('23 dBm') && get('wifi-survey-limits').checkVisibility();
}
async function verify() {
  await document.fonts.ready;
  if (step === 'settings-restored') {
    // Let the real poll restore access. A hidden Refresh button is not a user action.
    const limit = performance.now() + 5500;
    while (get('workspace-body').hidden && performance.now() < limit)
      await new Promise(resolve => setTimeout(resolve, 50));
  }
  if (!await waitForStillPanel(root)) return 'Panel still moving';
  if (errors.length) return errors.join(', ');
  if (!calls.length || document.documentElement.scrollWidth > innerWidth + 1)
    return 'No snapshot or document overflows';
  const title = get('signal-status').textContent;
  if (step.startsWith('old-')) {
    const before = step === 'old-before';
    const rise = step !== 'old-restart';
    const rows = get('coverage-rows').textContent;
    if (calls.some(view => view !== 'full') ||
        !rows.includes(before ? '-72 dBm' : '-55 dBm') ||
        (!before && rows.includes('-72 dBm')) ||
        (title === 'Sustained power rise') !== rise ||
        get('rises-rows').childElementCount !== Number(rise) ||
        get('rf-body').hidden === rise) return 'Old tab disagrees with Core: ' + title;
    return true;
  }
  const meter = get('sensor-readings').querySelector('meter');
  if (step === 'pending') return meter?.value === -72 &&
    calls[0] === 'summary' && calls[1] === 'full';
  if (calls.at(-1) !== 'summary') return 'Scoped requests did not resume';
  if (step.startsWith('ble-')) return bluetooth(step);
  if (step.startsWith('wifi-')) return wifi(step);
  if (step.startsWith('mesh-')) return mesh(step);
  if (step.startsWith('settings-')) return settings(step);
  if (step === 'empty') {
    const setup = get('overview-ble-setup').querySelector('a:not([hidden])');
    return !meter && get('page-overview').hasAttribute('data-adapter-help') &&
      setup?.getAttribute('href') === '/config/integrations' && setup.offsetHeight >= 44 &&
      setup.offsetWidth >= 44 && get('go-sources').textContent === 'Source status';
  }
  const rows = get('coverage-rows'), reports = [...rows.children].filter(row => !row.hidden);
  const all = rows.childElementCount + ' entries';
  if (['empty-reports', 'report', 'gap', 'returned'].includes(step)) {
    const status = get('coverage-title').closest('section').getBoundingClientRect();
    if (status.bottom > get('wifi-title').getBoundingClientRect().top ||
        status.bottom > get('ble-title').getBoundingClientRect().top)
      return 'An unrelated source precedes the requested report';
  }
  if (step === 'empty-reports') return root.activeElement === get('coverage-title') &&
    reports.flatMap(row => [...row.querySelectorAll('.path-guide')])
      .filter(el => el.checkVisibility() && el.textContent.includes('Wi-Fi adapter')).length === 1 &&
    get('coverage-title').textContent === 'Source status' && get('paths-table').offsetHeight > 0 &&
    get('path-count').textContent === all && !/“Up”|Mesh readings/.test(get('paths-note').textContent) &&
    get('path-groups').querySelector(':checked')?.getAttribute('aria-label') === 'All, ' + all;
  const guide = get('sensor-guide'), shortcut = get('measure-signal').querySelector('button');
  if (step === 'installed' || step === 'restarted') {
    if (step === 'restarted' && (!get('overview-wifi').textContent.includes('Local monitoring is off') ||
        !get('overview-ble').textContent.includes('Monitoring is off'))) return 'Lost opt-outs';
    if (meter?.value !== -64 || !meter.checkVisibility() || !meter.offsetWidth) return 'Missing signal meter';
    if (!get('page-overview').hasAttribute('data-single-signal')) return 'Unexpected overview layout';
    if (guide.open || !guide.contains(shortcut)) return 'Missing collapsed measurement shortcut';
    // Closed details can retain a layout box. Check rendering as well as
    // the native open state, then exercise the same button after expansion.
    return !shortcut.checkVisibility() || 'Duplicate reading visible in closed details';
  }
  if (step === 'details') return guide.open && shortcut.checkVisibility() &&
    shortcut.offsetWidth >= 44 && shortcut.offsetHeight >= 44;
  if (step === 'measurement') return root.activeElement?.dataset.currentSignal === 'HA signal 1' &&
    root.activeElement.querySelector('.sensor-back')?.textContent === 'Back to measurements';
  if (step === 'measurement-back') return root.activeElement === shortcut && guide.open && shortcut.checkVisibility();
  if (step === 'list') return root.activeElement === get('paths-table') && reports.length === 1 &&
    reports[0].dataset.currentSignal === 'HA signal 1' && get('path-count').textContent === '1 of ' + all;
  if (step === 'list-back') return root.activeElement === get('go-sources') &&
    !guide.open && get('path-count').textContent === all;
  if (step === 'back') return meter?.value === -55 && !get('page-overview').hidden &&
    root.activeElement === get('sensor-count-link');
  if (reports.length !== 1 || root.activeElement !== get('coverage-title'))
    return 'Lost the filtered report or keyboard focus';
  const row = reports[0];
  const box = row.getBoundingClientRect();
  if (step === 'report' && (box.top < 0 || box.bottom > innerHeight))
    return 'The first signal is outside the viewport after following its shortcut';
  if (!row.offsetHeight || !row.cells[0].textContent.includes('HA signal 1')) return 'Sensor not visible';
  const value = row.cells[1].textContent;
  if (step === 'report') return value.includes('-64 dBm');
  if (step === 'gap') return !meter && !value.includes('dBm') &&
    row.cells[2].textContent.includes('Sensor unavailable') && row.cells[3].textContent.includes('Last valid report');
  return step === 'returned' && value.includes('-55 dBm') &&
    row.textContent.includes('Reporting again') && !/-64 dBm|Previous/.test(row.textContent);
}
verify().then(done, error => done(error.message));
"""
)


def shell(directory, name, source, digest):
    if sha256(source).hexdigest() != digest:
        raise AssertionError(f"Unexpected {name} panel bytes")
    root = directory / name
    root.mkdir()
    (root / "panel.js").write_bytes(source)
    html = root / "index.html"
    html.write_text(SHELL, encoding="utf-8")
    return html.as_uri()


def exercise(origin, session, output, *, recording):
    def post(path, data):
        return request(origin, session + path, data)

    def js(script, *args):
        return post("/execute/sync", {"script": script, "args": args})

    def activate(target):
        point = js(
            """
            const root = window.replay.panel.shadowRoot;
            const id = arguments[0], target = root.getElementById(id);
            const control = ['coverage-title', 'ble-title', 'wifi-title'].includes(id) ? target.nextElementSibling :
              id === 'sensor-guide' ? target.querySelector('summary') :
              id === 'events-option' ? root.querySelector('#view-list button[value="events"]') :
              id === 'rises-rows' ? target.querySelector('.prepare-evidence') :
              id === 'measure-signal' ? target.querySelector('button') :
              id === 'sensor-back' ? root.querySelector('.sensor-back') : target;
            if (!control) return null;
            control.scrollIntoView({block: 'center', behavior: 'instant'});
            const box = control.getBoundingClientRect();
            const x = Math.floor(box.left + box.width / 2);
            const y = Math.floor(box.top + box.height / 2);
            if (!control.contains(root.elementFromPoint(x, y))) return null;
            if (innerWidth >= 700) control.focus({preventScroll: true});
            return [x, y];
            """,
            target,
        )
        if point is None:
            raise AssertionError(f"Cannot reach {target} at {width}px")
        if width < 700:
            select_at(post, width, *point)
        else:
            press_key(post, "\ue007")

    def start(url, mode):
        post("/url", {"url": url})
        js(MOUNT, recording, mode)

    def check(step, *, capture=True):
        result = post("/execute/async", {"script": CHECK, "args": [step]})
        if capture or result is not True:
            save_capture(
                output / f"{step}-{width}.png",
                screenshot(origin, session, width, height),
            )
        if result is not True:
            raise AssertionError(f"{step} at {width}px: {result}")

    def advance(index):
        js(
            """
            window.replay.index = arguments[0];
            window.replay.panel.shadowRoot.getElementById('refresh').click();
            """,
            index,
        )

    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        current = shell(
            root, "current", Path(PANEL).read_bytes(), recording["panel_sha256"]
        )
        pending = recording.get("pending")
        if pending:
            revision = os.environ["PREVIOUS_INTEGRATION"]
            if not re.fullmatch("[0-9a-f]{40}", revision):
                raise ValueError("Expected the pinned prior revision")
            prior = subprocess.check_output(["git", "show", f"{revision}:{PANEL}"])
            old = shell(root, "old", prior, pending["previous_sha256"])

        for width, height in ((360, 800), (1360, 900)):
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
            if pending:
                start(current, "settings")
                check("settings-overview", capture=False)
                if width < 700:
                    activate("views-all")
                    activate("events-option")
                else:
                    activate("tab-events")
                check("settings-start")
                activate("rises-rows")
                check("settings-review")
                advance(1)
                check("settings-unchanged", capture=False)
                advance(2)
                check("settings-reload")
                advance(3)
                check("settings-reset")
                advance(4)
                check("settings-new")
                activate("rises-rows")
                check("settings-second", capture=False)
                advance(5)
                check("settings-denied")
                js("window.replay.index = 6")
                check("settings-restored")
                start(old, "old")
                check("old-before")
                js("window.replay.restart()")
                check("old-restart")
                advance(1)
                check("old-rise")
                start(current, "current")
                check("pending")
                js("window.replay.restart()")
                check("restarted")
            else:
                start(current, "empty")
                check("empty")
                activate("go-sources")
                check("empty-reports")
                start(current, "bluetooth")
                check("ble-start")
                activate("ble-count-link")
                check("ble-zero")
                for index, state in enumerate(
                    ("reading", "paused", "removed", "returned"), 1
                ):
                    advance(index)
                    check(f"ble-{state}")
                activate("ble-title")
                check("ble-back", capture=False)
                start(current, "wifi")
                check("wifi-start")
                activate("go-sources")
                check("wifi-settings")
                for index, state in enumerate(
                    ("first", "zero", "busy", "gap", "resumed", "returned"), 1
                ):
                    advance(index)
                    check(f"wifi-{state}", capture=state != "resumed")
                activate("wifi-title")
                check("wifi-back")
                start(current, "mesh")
                check("mesh-start")
                activate("go-sources")
                check("mesh-controller")
                advance(1)
                check("mesh-cleared", capture=False)
                activate("coverage-title")
                check("mesh-changed")
                activate("go-sources")
                check("mesh-matter")
                advance(2)
                check("mesh-recovered")
                activate("coverage-title")
                check("mesh-back")
                start(current, "current")
                check("installed")

            activate("sensor-guide")
            check("details")
            activate("measure-signal")
            check("measurement")
            activate("sensor-back")
            check("measurement-back", capture=False)
            activate("sensor-guide")
            activate("go-sources")
            check("list", capture=False)
            activate("coverage-title")
            check("list-back", capture=False)
            activate("sensor-count-link")
            check("report")
            advance(1)
            check("gap")
            advance(2)
            check("returned")
            activate("coverage-title")
            check("back")
            logs = post("/se/log", {"type": "browser"})
            if logs:
                raise AssertionError(f"Browser console at {width}px: {logs[:2]}")
            case = "upgrade" if pending else "first install"
            print(f"PASS: Marketplace {case} browser replay at {width}px")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("output", type=Path)
    parser.add_argument("--upgrade", action="store_true")
    args = parser.parse_args()
    recording = json.load(sys.stdin)
    if ("pending" in recording) != args.upgrade:
        parser.error("Recording does not match the requested install path")
    run_hosted_browser(args.output, partial(exercise, recording=recording))


if __name__ == "__main__":
    main()
