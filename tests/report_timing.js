// Isolate the same 21 replacements used in report_search.mjs. Include
// forced layout in each sample and leave the next paint outside it.
async function measureReports(payload) {
  function check(condition, message) {
    if (!condition) throw Error(message);
  }
  const paint = () => new Promise(resolve => requestAnimationFrame(resolve));
  const rows = payload.receiver_paths.rows;
  const controller = n => rows.findIndex(row => row.family === 'zwave' && row.source === 'Controller ' + n);
  const first = controller(1), second = controller(2);
  check(rows.length === 89 && first >= 0 && second > first, 'Expected two controllers in 89 reports');
  const offline = { kind: 'mesh_cache', scope: 'ha_mesh', family: 'zwave', state: 'unavailable' };
  rows[first] = { ...offline, source: 'Controller 1', server_connected: false };
  rows[second] = { ...offline, source: 'Controller 2', driver_not_ready: true, outage_revision: '0000000000000001' };
  const panel = document.createElement('spectrum-observatory-panel');
  const root = panel.shadowRoot, get = id => root.getElementById(id);
  const requests = [];
  panel.hass = {
    user: { id: 'fixture-admin', is_admin: true }, connected: true, connection: {},
    async callWS(request) {
      requests.push(request);
      return structuredClone({ ...payload, view: request.view });
    }
  };

  // Drive the real callback at frame boundaries, without a wall-clock poll
  // landing between two samples on a slower runner.
  const interval = window.setInterval;
  let poll;
  window.setInterval = (fn, delay, ...args) => {
    if (delay !== 4000) return interval(fn, delay, ...args);
    check(!poll, 'Unexpected second poll timer');
    poll = fn;
    return 0;
  };
  try {
    document.body.append(panel);
    await document.fonts.ready;
    await paint();
    const list = get('mesh-outages'), table = get('paths-table'), notice = get('mesh-change');
    const body = get('coverage-rows'), refresh = get('refresh');
    check(poll && body.childElementCount === rows.length && list.childElementCount === 2, 'Initial reports missing');
    const sibling = list.firstElementChild;
    list.lastElementChild.click();
    const samples = [];
    function selection() {
      const row = body.children[second];
      const links = table.querySelectorAll('tr:not([hidden]) .mesh-action:not([hidden])');
      check(row.getAttribute('aria-current') === 'true' && links.length === 1 && row.contains(links[0]) &&
        links[0].getAttribute('href') === '/config/integrations/integration/zwave_js', 'Wrong report or settings link');
      return links[0];
    }
    for (let i = 0; i < 21; i++) {
      selection().focus();
      const previous = [...body.children], retired = list.lastElementChild;
      rows[second].outage_revision = (i + 2).toString(16).padStart(16, '0');
      await paint();
      const idle = new Promise(resolve => {
        const observer = new MutationObserver(() => {
          if (refresh.hasAttribute('aria-disabled')) return;
          observer.disconnect();
          resolve();
        });
        observer.observe(refresh, { attributeFilter: ['aria-disabled'] });
      });
      const start = performance.now();
      poll();
      await idle;
      const changeBox = notice.getBoundingClientRect();
      const elapsed = performance.now() - start;
      check(changeBox.width && changeBox.height && root.activeElement === notice, 'Missing change notice');
      check(!retired.isConnected && list.firstElementChild === sibling && !table.querySelector('[aria-current]'),
        'Stale selection or changed sibling');
      check(body.childElementCount === 89 && previous.every((row, j) => j === second || body.children[j] === row),
        'Unrelated reports replaced');
      await paint();
      const reopen = performance.now();
      notice.click();
      const box = table.getBoundingClientRect();
      const duration = performance.now() - reopen;
      check(box.width && box.height && root.activeElement === table && notice.hidden, 'Report did not reopen');
      selection();
      samples.push([elapsed, duration]);
    }
    check(requests.length === 22 && requests.every(r =>
      r.type === 'spectrum_observatory/snapshot' && r.view === 'summary'), 'Extra or unscoped request');
    return samples;
  } finally {
    panel.remove();
    window.setInterval = interval;
  }
}
