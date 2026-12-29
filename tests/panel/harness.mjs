import assert from 'node:assert/strict';
import { after } from 'node:test';
import { JSDOM } from 'jsdom';
import { adminViewer } from './fixtures.mjs';

// Register the real custom element once, without reading or evaluating source text.
const dom = new JSDOM('<!doctype html>', { pretendToBeVisual: true });
for (const name of ['document', 'customElements', 'HTMLElement', 'Blob', 'URL']) {
  const original = Object.getOwnPropertyDescriptor(globalThis, name);
  Object.defineProperty(globalThis, name, { configurable: true, value: dom.window[name] });
  after(() => {
    if (original) Object.defineProperty(globalThis, name, original);
    else delete globalThis[name];
  });
}
after(() => dom.window.close());
await import('../../custom_components/spectrum_observatory/panel.js');

const tick = () => new Promise(resolve => setImmediate(resolve));
// A component inside Home Assistant must leave host shortcuts and input
// composition alone, even when it handles an unmodified Escape itself.
function checkReservedEscape(control, unchanged) {
  const host = control.getRootNode().host;
  for (const key of ['defaultPrevented', 'altKey', 'metaKey', 'ctrlKey', 'shiftKey', 'isComposing']) {
    const event = new dom.window.KeyboardEvent('keydown', {
      key: 'Escape', bubbles: true, composed: true, cancelable: true, [key]: true,
    });
    if (key === 'defaultPrevented') event.preventDefault();
    let reachedHost = false;
    host.addEventListener('keydown', () => { reachedHost = true; }, { once: true });
    control.dispatchEvent(event);
    assert.ok(reachedHost, (control.id || control.className) + ' swallowed ' + key);
    assert.equal(event.defaultPrevented, key === 'defaultPrevented');
    unchanged();
  }
}

// A per-mount cleanup closure can keep the panel and its shadow tree alive
// for the rest of the test run. The document belongs to this serial suite.
function resetDocument() {
  document.body.replaceChildren();
  delete document.hidden;
  delete document.visibilityState;
  delete dom.window.URL.createObjectURL;
  delete dom.window.URL.revokeObjectURL;
}

// Record scrolling without throwing inside event handlers. The hosted
// short-panel checks verify clipping, which jsdom cannot measure.
function trackChartFocus(control) {
  const calls = [];
  control.scrollIntoView = ({block, inline}) => {
    calls.push([control.getRootNode().activeElement === control, block, inline]);
  };
  return (...edges) => assert.deepEqual(calls, edges.map(edge =>
    [true, edge, edge === 'nearest' ? 'nearest' : undefined]));
}

function mount(t, response, connection = {}, hidden = false, page = 'overview') {
  function visibility(value) {
    Object.defineProperties(document, {
      hidden: { configurable: true, value },
      visibilityState: { configurable: true, value: value ? 'hidden' : 'visible' },
    });
  }
  visibility(hidden);
  const node = dom.window.document.createElement('spectrum-observatory-panel');
  t.after(resetDocument);
  const requests = [];
  function setViewer(user, connected = true, profile = {}) {
    async function callWS(request) {
      requests.push(request);
      const result = await response(request, user);
      if (!request.view || !result || 'view' in result) return result;
      const scoped = { ...result, view: request.view };
      if (request.view !== 'power') delete scoped.power;
      if (request.view !== 'survey') delete scoped.sweep;
      else scoped.sweep ??= null;
      return scoped;
    }
    node.hass = { user, connected, connection, callWS, ...profile };
  }
  setViewer(adminViewer);
  if (page !== 'overview') node.shadowRoot.querySelector('#tab-' + page).click();
  dom.window.document.body.append(node);
  function setHidden(value) {
    visibility(value);
    document.dispatchEvent(new dom.window.Event('visibilitychange'));
  }
  return { dom, node, root: node.shadowRoot, requests, setViewer, setHidden };
}

function controlTimers(t) {
  const deadlines = new Set(), readingExpiries = new Set(), polls = new Set();
  for (const [kind, delay, callbacks] of [['Timeout', 8000, deadlines], ['Interval', 4000, polls]]) {
    const set = globalThis[`set${kind}`], clear = globalThis[`clear${kind}`];
    t.mock.method(globalThis, `set${kind}`, (fn, ms, ...args) => {
      if (ms !== delay) return set(fn, ms, ...args);
      // The display timer carries the reading it owns. Request deadlines
      // are independent and can fire while an earlier reading is on screen.
      if (kind === 'Timeout' && args.length) {
        const expire = () => fn(...args);
        readingExpiries.add(expire);
        return expire;
      }
      callbacks.add(fn);
      return fn;
    });
    t.mock.method(globalThis, `clear${kind}`, id => {
      if (!callbacks.delete(id) && !readingExpiries.delete(id)) clear(id);
    });
  }
  return {
    deadlines, readingExpiries, polls,
    expire() {
      assert.equal(deadlines.size, 1);
      const [cutoff] = deadlines;
      deadlines.delete(cutoff);
      cutoff();
    },
    async advance(count) {
      for (let i = 0; i < count; i++) {
        for (const poll of [...polls]) poll();
        await tick();
      }
    },
    poll() {
      assert.equal(polls.size, 1);
      for (const poll of polls) poll();
    },
  };
}

function stalledPanel(t, page = 'overview') {
  const timers = controlTimers(t);
  const calls = [];
  const panel = mount(t, () => new Promise((resolve, reject) => calls.push({ resolve, reject })), {}, false, page);
  return { ...panel, ...timers, calls, refresh: panel.root.querySelector('#refresh') };
}

export { checkReservedEscape, controlTimers, dom, mount, stalledPanel, tick, trackChartFocus };
