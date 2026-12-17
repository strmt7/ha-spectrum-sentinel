/* Spectrum Observatory: self-contained Home Assistant sidebar component. */
(() => {
  'use strict';
  const TAG = 'spectrum-observatory-panel';
  if (customElements.get(TAG)) return;
  const MAX_CALLS = 2;
  const SNAPSHOT_TIMEOUT = 8000;
  const MAX_HEAT_COLUMNS = 128;
  const connectionWait = 'Waiting for the Home Assistant connection.';
  const transports = new WeakMap();
  const fallbackConnection = {};
  function transportFor(connection) {
    const key = connection && (typeof connection === 'object' || typeof connection === 'function') ? connection : fallbackConnection;
    if (!transports.has(key)) transports.set(key, { inFlight: 0, waiter: undefined });
    return transports.get(key);
  }
  const SVG = 'http://www.w3.org/2000/svg';
  const nformat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
  const fformat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 });
  const clock = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  const eventClock = new Intl.DateTimeFormat(undefined, { dateStyle: 'short', timeStyle: 'medium' });
  const num = value => Number.isFinite(value) ? nformat.format(value) : '—';
  const mhz = hz => Number.isFinite(hz) ? `${fformat.format(hz / 1e6)} MHz` : '—';
  const fmtTime = at => Number.isFinite(at) ? clock.format(new Date(at * 1000)) : '—';
  const stateNames = {
    fresh: 'Reporting', observing: 'Monitoring', candidate: 'Checking rise', elevated: 'Sustained rise', learning: 'Learning baseline',
    stale: 'Stale', waiting: 'No fresh observations', unavailable: 'Not accessible', no_interface: 'No Wi-Fi interface',
    no_iw: 'iw not available', unsupported: 'Linux Wi-Fi required', no_scanner: 'No Bluetooth scanner',
    not_setup: 'Bluetooth not configured', disabled: 'Disabled', partial: 'Partial cache check',
  };
  const stateName = state => stateNames[state] ?? 'Unknown';
  const surveyNames = new Map([
    ['sigmf', 'SigMF recording'], ['rtl_power', 'RTL-SDR CSV'], ['hackrf_sweep', 'HackRF CSV'],
    ['ath9k_fft', 'ath9k FFT recording'], ['ath10k_fft', 'ath10k FFT recording'],
  ]);
  const surveyName = backend => surveyNames.get(backend) ?? 'External survey';
  const pathScope = new Map([['core', 'HA runtime'], ['ha', 'HA Bluetooth'], ['relay', 'Collector input'], ['ha_entity', 'HA sensor'], ['ha_mesh', 'HA integration']]);
  const pathKind = new Map([
    ['wifi_inventory', 'Wi-Fi driver inventory'], ['wifi_interface', 'Wi-Fi interface state'], ['wifi_cache', 'Wi-Fi cache'], ['wifi_survey', 'Wi-Fi channel survey'],
    ['wifi_link', 'Wi-Fi link counters'], ['ble_cache', 'Bluetooth advertisement cache'], ['ble_scanner', 'Bluetooth scanner'], ['rf_power', 'Fixed-band RF power'],
    ['rf_survey', 'Measured RF survey'], ['radio_metrics', 'Radio metrics'], ['ha_signal', 'HA signal strength'], ['mesh_cache', 'Mesh diagnostics'],
  ]);
  const pathState = new Map([
    ['reported', 'Reported'], ['waiting', 'Waiting for first check or report'], ['no_recent', 'No recent records'], ['no_data', 'No readings reported'],
    ['missing', 'Never reported'], ['stale', 'Stale'], ['unavailable', 'Not accessible'], ['unsupported', 'Unsupported here'],
    ['no_interface', 'No visible Wi-Fi interface'], ['no_iw', 'iw unavailable'], ['no_scanner', 'No HA Bluetooth scanner'],
    ['not_setup', 'Bluetooth not set up in HA'], ['disabled', 'Disabled'], ['partial', 'Partial check'],
    ['no_selected', 'No selected cache record'], ['not_configured', 'Not configured'], ['not_loaded', 'Integration not loaded'], ['loaded', 'Integration loaded'],
  ]);
  const pathTime = new Map([['check', 'Checked'], ['report', 'Reported check'], ['sample', 'Measured'], ['survey_end', 'Survey ended'], ['ha_report', 'HA reported'], ['cache_check', 'Cache checked']]);
  const wifiPaths = new Map([['nl80211', 'Linux kernel'], ['iw', 'Linux iw']]);
  const bleModes = new Map([['active', 'Active mode'], ['passive', 'Passive mode']]);
  const bleTypes = new Map([['usb', 'USB adapter'], ['uart', 'UART adapter'], ['remote', 'Remote scanner']]);
  const meshNames = new Map([
    ['zigbee', 'Zigbee · ZHA'], ['zwave', 'Z-Wave JS'], ['matter', 'Matter diagnostics'],
    ['matter_thread', 'Matter Thread cache'], ['matter_wifi', 'Matter Wi-Fi cache'],
    ['matter_ethernet', 'Matter Ethernet cache'], ['thread_router', 'Thread border router'],
  ]);
  const boundedInt = (n, min, max) => Number.isSafeInteger(n) && n >= min && n <= max;
  const rangeText = (pair, min, max) => Array.isArray(pair) && pair.length === 2
    && pair.every(n => boundedInt(n, min, max)) && pair[0] <= pair[1]
    ? pair[0] === pair[1] ? num(pair[0]) : `${num(pair[0])} to ${num(pair[1])}` : '';
  const meshDetail = row => {
    if (row.family === 'thread_router' && row.state === 'loaded' && boundedInt(row.routers, 1, 4)) return `${num(row.routers)} loaded OTBR ${row.routers === 1 ? 'entry' : 'entries'}`;
    if (row.state !== 'reported') return '';
    const values = [];
    if (['zigbee', 'matter_wifi'].includes(row.family)) {
      const rssi = rangeText(row.rssi_dbm, -128, 0);
      const lqi = rangeText(row.lqi, 0, 255);
      if (rssi) values.push(`Cached RSSI ${rssi} dBm`);
      if (row.family === 'zigbee' && lqi) values.push(`LQI ${lqi}`);
    } else if (row.family === 'zwave') {
      const traffic = [['rx', 'RX'], ['tx', 'TX'], ['dropped_rx', 'dropped RX'], ['dropped_tx', 'dropped TX']]
        .filter(([key]) => boundedInt(row[key], 0, Number.MAX_SAFE_INTEGER))
        .map(([key, label]) => `${num(row[key])} ${label}`).join(' / ');
      if (traffic) values.push(`Controller messages: ${traffic}`);
      const radio = Array.isArray(row.background_dbm) ? row.background_dbm.slice(0, 4).filter(pair => Array.isArray(pair) && pair.length === 2
        && boundedInt(pair[0], 0, 3) && boundedInt(pair[1], -128, 0)) : [];
      if (radio.length) values.push(`Cached background: ${radio.map(([slot, rssi]) => `ch ${slot} ${num(rssi)} dBm`).join(' / ')}`);
    } else if (row.family === 'matter_thread') {
      const channels = Array.isArray(row.channels) ? row.channels.slice(0, 16).filter(ch => boundedInt(ch, 11, 26)) : [];
      const errors = rangeText(row.cca_errors, 0, Number.MAX_SAFE_INTEGER);
      if (channels.length) values.push(`${channels.length === 1 ? 'Channel' : 'Channels'} ${channels.map(num).join(', ')}`);
      if (errors && boundedInt(row.cca_reports, 1, 256)) values.push(`Cached CCA errors ${errors} · ${num(row.cca_reports)} ${row.cca_reports === 1 ? 'report' : 'reports'}`);
    } else if (row.family === 'matter_ethernet' && boundedInt(row.wired_reports, 1, 256)) {
      values.push(`${num(row.wired_reports)} wired ${row.wired_reports === 1 ? 'report' : 'reports'} · not RF`);
    }
    return values.join(' · ');
  };
  const radioMetrics = [
    ['rssi_dbm', 'RSSI', ' dBm'], ['snr_db', 'SNR', ' dB'], ['noise_dbm', 'Noise', ' dBm'],
    ['lqi', 'LQI', ''], ['busy_pct', 'Busy', '%'], ['retry_pct', 'Retries', '%'], ['loss_pct', 'Loss', '%'],
  ];
  const metricText = values => radioMetrics.filter(([key]) => Number.isFinite(values[key])).map(([key, label, unit]) => `${label} ${num(values[key])}${unit}`).join(' · ');
  const eventTime = at => {
    const time = new Date(at * 1000);
    return Number.isFinite(at) && Number.isFinite(time.getTime()) ? eventClock.format(time) : '—';
  };
  const hasEvidence = row => typeof row.evidence_id === 'string' && row.evidence_id.length === 32 && /^[a-f0-9]+$/.test(row.evidence_id);
  const palette = ['#132544', '#1b355d', '#205078', '#216c8e', '#218895', '#35a294', '#63b78a', '#92c983', '#c7d782', '#f1da93', '#ffe9b9'];
  const tpl = document.createElement('template');
  // The template below is a fixed literal. Measurements are rendered as text nodes/attributes.
  tpl.innerHTML = `
    <style>
      :host{--ink:var(--primary-text-color,#182532);--muted:var(--secondary-text-color,#506174);--page:var(--primary-background-color,#eff4f6);--panel:var(--ha-card-background,var(--card-background-color,#fff));--line:color-mix(in srgb,var(--ink) 19%,transparent);--wash:color-mix(in srgb,var(--panel) 87%,var(--primary-color,#1883a6));--wave:color-mix(in srgb,var(--primary-color,#1481a3) 76%,var(--ink));--ref:var(--muted);--ble:color-mix(in srgb,#538355 77%,var(--ink));--alert:var(--warning-color,#b86a16);display:block;min-height:100%;color:var(--ink);background:var(--page);font-family:var(--paper-font-body1_-_font-family,inherit);color-scheme:light dark;line-height:1.5}
      *{box-sizing:border-box} [hidden]{display:none!important} ::selection{background:var(--wave);color:var(--panel)}
      header{display:flex;align-items:center;gap:12px;min-height:60px;padding:0 max(16px,calc((100% - 1216px)/2));background:var(--panel);border-bottom:1px solid var(--line)}
      header strong{font-size:1.04rem;font-weight:650;white-space:nowrap} header button{margin-inline-start:auto}
      button,select,input{font:inherit;color:inherit;accent-color:var(--wave)}
      button,select{min-height:40px;border-radius:8px;border:1px solid var(--line);background:var(--panel);padding:6px 12px}
      button:hover,select:hover{background:var(--wash);cursor:pointer} button:disabled{cursor:wait;opacity:.65}
      :focus-visible{outline:2px solid var(--wave);outline-offset:3px}
      main{max-width:1248px;margin:auto;padding:clamp(12px,3vw,28px) clamp(12px,3vw,24px) 36px}
      .strip{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:16px;padding:12px 16px;background:var(--wash);border:1px solid var(--line);border-radius:12px;font-size:.94rem}
      .strip strong::before{content:'';display:inline-block;width:8px;height:8px;background:var(--wave);border-radius:50%;margin-right:10px;vertical-align:2px}
      .strip[data-tone='warning'] strong::before{background:var(--alert)}.strip[data-tone='quiet'] strong::before{background:var(--muted)}
      .receiver-watch{margin:-6px 0 16px;padding:8px 12px;font-size:.86rem;border-radius:8px;background:var(--panel);color:var(--muted);border:1px solid var(--line);overflow-wrap:anywhere}
      .receiver-watch[data-fault='true']{color:var(--ink);border-color:var(--alert)}
      time,.numeric,output,.axis{font-variant-numeric:tabular-nums} .muted,.axis,figcaption{color:var(--muted)}
      .sheet{min-width:0;background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:clamp(12px,2.2vw,23px)}
      .section-top{display:flex;align-items:start;justify-content:space-between;gap:12px;flex-wrap:wrap}
      h1,h2,h3,p,figure{margin:0} h1{font-size:clamp(1.42rem,2.5vw,1.8rem);font-weight:650;letter-spacing:-.03em}h2{font-size:1.22rem;font-weight:650;letter-spacing:-.02em}h3{font-size:.98rem;font-weight:650}
      p{max-width:72ch}.section-top p{font-size:.88rem;margin-top:4px} .control{display:grid;gap:4px;font-size:.82rem;font-weight:600;min-width:0}.control select{max-width:100%;min-width:min(160px,100%);font-size:.91rem;font-weight:500}
      #rf-empty,.empty{padding:20px 14px;margin-top:14px;background:var(--wash);border-radius:9px;font-size:.93rem}
      .wifi-hardware{margin-top:16px;padding-top:12px;border-top:1px solid var(--line)}
      .metrics{display:flex;gap:clamp(12px,3.8vw,38px);margin:14px 0 6px;padding:0 0 9px;border-bottom:1px solid var(--line);flex-wrap:wrap}
      .metrics div{min-width:90px;min-width:min(90px,100%);overflow-wrap:anywhere}.metrics dt{font-size:.76rem;color:var(--muted)}.metrics dd{font-size:.97rem;font-weight:630;margin:0}
      .plot{width:100%;display:block;color:var(--muted);overflow:visible;min-height:124px}.plot text{fill:currentColor;font-size:11px;font-variant-numeric:tabular-nums}.gridline{stroke:var(--line);stroke-width:1}.current{stroke:var(--wave);stroke-width:2;fill:none}.reference{stroke:var(--ref);stroke-width:1.4;stroke-dasharray:4 5;fill:none}.cursor{stroke:var(--wave);stroke-width:1;stroke-dasharray:3 3}.hot{stroke:var(--alert);stroke-width:1.5;stroke-dasharray:3 4}.trend-ble{stroke:var(--ble)}
      .reading{display:grid;grid-template-columns:minmax(120px,1fr) minmax(0,1fr);align-items:center;gap:12px;margin:4px 0 10px;font-size:.83rem}.reading label{display:grid;gap:3px}.reading input{min-height:24px;margin:0}.reading output{text-align:right;overflow-wrap:anywhere}
      .water{padding-top:12px;border-top:1px solid var(--line)}.water h3{margin-bottom:5px}figcaption{font-size:.78rem;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:4px 16px}.legend{display:inline-flex;align-items:center;gap:6px}.line-key{width:16px;border-bottom:2px solid var(--wave)}.baseline-key{border-color:var(--ref);border-bottom-style:dashed}.ble-key{border-color:var(--ble)}.heat-key{display:inline-flex;gap:1px}.heat-key i{display:inline-block;width:9px;height:9px}
      .peak-key,.peak-hold{--peak-ink:color-mix(in srgb,#9163ab 72%,var(--ink))}.peak-key{border-color:var(--peak-ink);border-bottom-style:dotted}.peak-hold{fill:none;stroke:var(--peak-ink);stroke-width:1.7;stroke-dasharray:2 3}
      .capture-gap-back{stroke:#132544;stroke-width:3}.capture-gap{stroke:#ffe9b9;stroke-width:1.5;stroke-dasharray:4 4}.capture-note{font-size:.78rem;margin:4px 0 6px}
      .peak-toggle{min-height:28px;cursor:pointer}.peak-toggle input{margin:0}
      .sweep-sheet{margin-top:16px}.sweep-pickers{display:flex;flex-wrap:wrap;gap:8px 14px;max-width:100%}.sweep-pickers .control select{width:100%;max-width:23ch}.sweep-trace{stroke:var(--wave);stroke-width:1.8;fill:none}.sweep-band-mark{fill:var(--wash);stroke:var(--line);stroke-width:1}
      .paired{margin:16px 0;display:grid;gap:16px;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr)}.stack>*+*{margin-top:16px}.subtle{font-size:.84rem}.scroller{overflow:auto;max-height:330px;margin-top:12px;border-block:1px solid var(--line);scrollbar-color:var(--muted) var(--page)}
      table{width:100%;border-collapse:collapse;font-size:.84rem;text-align:left} th,td{padding:9px 8px;border-bottom:1px solid var(--line);text-align:left}th{font-weight:650;background:var(--panel);position:sticky;top:0;z-index:1}tr:last-child td{border-bottom:0}tr:focus-within{background:var(--wash)}
      td:first-child{overflow-wrap:anywhere}.ap-meter{height:3px;min-width:18px;background:var(--wash);margin-top:3px}.ap-meter span{display:block;height:3px;background:var(--wave)}
      .ble-stats{display:grid;grid-template-columns:1fr 1fr;gap:10px 14px;margin:14px 0 0}.ble-stats dt{font-size:.8rem;color:var(--muted)}.ble-stats dd{font-size:1.18rem;font-weight:620;margin:1px 0 0}
      .coverage{margin-top:16px}.coverage .scroller{max-height:280px}.foot{margin:14px 4px;color:var(--muted);font-size:.8rem}.chart-instructions{line-height:1.35}
      #paths-table td{vertical-align:top;overflow-wrap:anywhere}
      #rises-rows details{min-width:9rem}
      #rises-rows summary{cursor:pointer;font-weight:620}
      #rises-rows summary:focus-visible{outline:2px solid var(--wave);outline-offset:3px}
      #rises-rows ul{list-style:none;margin:8px 0 0;padding:0;line-height:1.5;overflow-wrap:anywhere}
      #rises-rows li+li{margin-top:8px;padding-top:8px;border-top:1px solid var(--line)}
      .evidence-tools{display:flex;align-items:center;flex-wrap:wrap;justify-content:space-between;gap:6px 16px;margin-top:10px}
      .evidence-tools p{overflow-wrap:anywhere}.evidence-tools a{display:inline-flex;align-items:center;min-height:40px;color:var(--wave);text-underline-offset:3px;font-weight:620}
      .evidence-tools a:hover{color:var(--ink)}.prepare-evidence{white-space:nowrap}
      @media(max-width:760px){.paired{grid-template-columns:minmax(0,1fr)}.sheet{border-radius:12px}}
      @media(max-width:410px){header{gap:6px;padding-inline:8px}header strong{font-size:.94rem}.sheet{padding:11px}.reading{grid-template-columns:1fr}.reading output{text-align:left}.section-top .control{width:100%}}
      @media(prefers-reduced-motion:no-preference){button,select{transition:background-color .16s ease-out}}
    </style>
    <header><ha-menu-button id="menu"></ha-menu-button><strong>Spectrum Observatory</strong><button id="refresh" type="button">Refresh</button></header>
    <main>
      <div class="strip" id="strip" data-tone="quiet"><strong id="signal-status" role="status">Loading receivers…</strong><time id="as-of" class="muted"></time></div>
      <p class="receiver-watch" id="receiver-watch" role="status" hidden></p>
      <section class="sheet" aria-labelledby="rf-title">
        <div class="section-top">
          <div><h1 id="rf-title">Measured spectrum</h1><p class="muted">Received RF power per frequency bin. Not Wi-Fi or Bluetooth traffic.</p></div>
          <label class="control" id="receiver-control" hidden>Receiver<select id="receiver"></select></label>
        </div>
        <p id="rf-empty" class="muted">Waiting for a receiver report.</p>
        <div id="rf-body" hidden>
          <dl class="metrics numeric"><div><dt>Strongest mean bin</dt><dd id="peak">—</dd></div><div><dt>Frequency</dt><dd id="peak-freq">—</dd></div><div><dt>Bin spacing</dt><dd id="bin-size">—</dd></div><div><dt>Baseline</dt><dd id="baseline-status">—</dd></div></dl>
          <p id="capture-summary" class="muted capture-note"></p>
          <figure>
            <svg id="trace" class="plot" role="img" aria-label="Mean power, optional peak hold, and baseline by frequency"></svg>
            <figcaption><span class="legend"><span class="line-key"></span>Mean power</span><span class="legend"><span class="line-key baseline-key"></span>Baseline, once learned</span><label class="legend peak-toggle" id="peak-control" hidden><input id="peak-toggle" type="checkbox" checked><span class="line-key peak-key"></span>Peak hold</label><span id="rf-unit"></span></figcaption>
          </figure>
          <div class="reading"><label for="bin">Frequency cursor <input id="bin" type="range" min="0" max="0" step="1"></label><output id="cursor-value" for="bin"></output></div>
          <figure class="water">
            <h3>Power over time</h3>
            <svg id="waterfall" class="plot" role="img" aria-label="Waterfall showing relative strength at each frequency, newest at the top"></svg>
            <figcaption><span class="chart-instructions">Newest at top · strongest bin per column · dashed lines mark known gaps</span><span class="legend" id="heat-scale"></span></figcaption>
          </figure>
        </div>
      </section>
      <section class="sheet sweep-sheet" aria-labelledby="sweep-title">
        <div class="section-top">
          <div><h2 id="sweep-title">Measured surveys</h2><p class="muted">Power from recorded captures and sequential sweeps. Surveys do not feed the live alert.</p></div>
          <div class="sweep-pickers"><label id="sweep-source-control" class="control" hidden>Survey receiver<select id="sweep-source"></select></label><label id="sweep-band-control" class="control" hidden>Frequency range<select id="sweep-band"></select></label></div>
        </div>
        <p id="sweep-empty" class="empty muted">No survey received.</p>
        <div id="sweep-body" hidden>
          <dl class="metrics numeric"><div><dt>Measured bandwidth</dt><dd id="sweep-width">—</dd></div><div><dt>Total span incl. gaps</dt><dd id="sweep-span">—</dd></div><div><dt>Strongest survey bin</dt><dd id="sweep-peak">—</dd></div><div><dt>Bins</dt><dd id="sweep-bins">—</dd></div></dl>
          <p id="sweep-time" class="muted capture-note"></p>
          <figure><svg id="sweep-chart" class="plot" role="img" aria-label="Survey of measured RF power by frequency. Unmeasured ranges have no trace."></svg>
            <figcaption><span id="sweep-unit"></span><span>Blank ranges were not measured</span></figcaption>
          </figure>
        </div>
      </section>
      <div class="paired">
        <section class="sheet" aria-labelledby="wifi-title">
          <div class="section-top"><div><h2 id="wifi-title" tabindex="-1">Wi-Fi channel observations</h2><p class="muted">Recently cached access points, not airtime.</p></div><label class="control" id="wifi-control" hidden>Observer<select id="wifi-select"></select></label></div>
          <p id="wifi-method" class="muted capture-note" hidden></p>
          <p id="wifi-survey" class="muted subtle" style="margin-top:12px" hidden></p>
          <p id="wifi-empty" class="muted empty">No Wi-Fi observer is reporting.</p>
          <div class="scroller" id="wifi-table" tabindex="0" aria-label="Wi-Fi cache observations by channel" hidden>
            <table><thead><tr><th scope="col">Band · channel</th><th scope="col">APs</th><th scope="col">Median RSSI</th><th scope="col">Peak RSSI</th></tr></thead><tbody id="wifi-rows"></tbody></table>
          </div>
          <section class="wifi-hardware" id="wifi-link" aria-labelledby="wifi-link-title" hidden>
            <h3 id="wifi-link-title">Local Wi-Fi links</h3>
            <p class="muted subtle">Driver counters from existing connections, not packet loss or RF power.</p>
            <p id="wifi-link-status" class="muted capture-note" tabindex="-1"></p>
            <div class="scroller" id="wifi-link-table" tabindex="0" aria-label="Local Wi-Fi association signal and transmit counters" hidden>
              <table><thead><tr><th scope="col">Radio</th><th scope="col">Received signal</th><th scope="col">TX counters</th></tr></thead><tbody id="wifi-link-rows"></tbody></table>
            </div>
          </section>
          <section class="wifi-hardware" id="wifi-hardware" aria-labelledby="wifi-hardware-title" hidden>
            <h3 id="wifi-hardware-title">Driver-reported Wi-Fi bands</h3>
            <p id="wifi-hardware-status" class="muted subtle"></p>
            <div class="scroller" id="wifi-hardware-table" tabindex="0" aria-label="Local Wi-Fi driver frequency inventory" hidden>
              <table><thead><tr><th scope="col">PHY</th><th scope="col">Band</th><th scope="col">Lowest to highest center</th><th scope="col">Reported</th><th scope="col">Disabled</th></tr></thead><tbody id="wifi-hardware-rows"></tbody></table>
            </div>
          </section>
        </section>
        <div class="stack">
          <section class="sheet" aria-labelledby="ble-title">
            <div class="section-top"><div><h2 id="ble-title">Bluetooth advertisements</h2><p class="muted" id="ble-status">Waiting for the Home Assistant cache.</p></div></div>
            <dl class="ble-stats numeric"><div><dt>Advertisers · last 60 s</dt><dd id="ble-count">—</dd></div><div><dt>HA scanners</dt><dd id="ble-scanners">—</dd></div><div><dt>Median RSSI</dt><dd id="ble-median">—</dd></div><div><dt>Strongest RSSI</dt><dd id="ble-peak">—</dd></div></dl>
          </section>
          <section class="sheet" aria-labelledby="trend-title">
            <h2 id="trend-title">Observation trends</h2><p class="muted subtle">Rolling 20 minutes · counts, not signal power.</p>
            <p id="trend-empty" class="empty muted">History appears when an observation source reports.</p>
            <figure id="trend-body" hidden><svg id="trend" class="plot" role="img" aria-label="Wi-Fi and Bluetooth observation counts over time"></svg><figcaption><span class="legend"><span class="line-key"></span>Wi-Fi cache reports</span><span class="legend"><span class="line-key ble-key"></span>BLE advertisers</span></figcaption></figure>
          </section>
        </div>
      </div>
      <section class="sheet coverage" id="radio-telemetry" aria-labelledby="radio-title" hidden>
        <h2 id="radio-title">Radio telemetry</h2><p class="muted subtle">Metrics from existing receivers. A reported channel does not indicate spectrum coverage.</p>
        <div class="scroller" tabindex="0" aria-label="External radio telemetry by source">
          <table><thead><tr><th scope="col">Source</th><th scope="col">Medium</th><th scope="col">Reported channel</th><th scope="col">Observations</th><th scope="col">Last report</th></tr></thead><tbody id="radio-rows"></tbody></table>
        </div>
      </section>
      <section class="sheet coverage" aria-labelledby="rises-title">
        <h2 id="rises-title">Recent RF rises</h2><p class="muted subtle">Per-receiver evidence since startup. Overlapping reports show context, not evidence of cause or intrusion.</p>
        <div id="evidence-tools" class="evidence-tools" hidden>
          <div><p id="evidence-privacy" class="muted subtle">JSON includes receiver labels and timestamps. Keep it private.</p>
          <p id="evidence-status" class="subtle" role="status"></p></div>
          <a id="evidence-save" hidden>Save JSON</a>
        </div>
        <p id="rises-empty" class="empty muted" tabindex="-1">No sustained rises recorded in this session.</p>
        <div class="scroller" id="rises-table" tabindex="0" aria-label="Recent sustained RF rises" hidden>
          <table><thead><tr><th scope="col">Measured</th><th scope="col">Receiver</th><th scope="col">Largest rise</th><th scope="col">Frequency</th><th scope="col">Coverage at event</th><th scope="col">Radio context</th><th id="evidence-column" scope="col" hidden>Evidence</th></tr></thead><tbody id="rises-rows"></tbody></table>
        </div>
      </section>
      <section class="sheet coverage" aria-labelledby="coverage-title">
        <h2 id="coverage-title">Receiver paths</h2><p class="muted subtle" id="paths-note">Wi-Fi up/down is interface configuration, not reception. Home Assistant can select a Bluetooth record from one scanner even when others heard it. Mesh values describe existing caches, not live spectrum coverage.</p>
        <p class="empty muted" id="paths-empty" tabindex="-1">Loading receiver paths…</p>
        <div class="scroller" id="paths-table" role="region" tabindex="0" aria-labelledby="coverage-title" aria-describedby="paths-note" hidden>
          <table><thead><tr><th scope="col">Source</th><th scope="col">Evidence</th><th scope="col">State</th><th scope="col">As of</th></tr></thead><tbody id="coverage-rows"></tbody></table>
        </div>
      </section>
      <p class="foot">Ordinary transmitters can raise measured power. This panel does not determine intent or identify an intruder.</p>
    </main>`;

  function svg(tag, attrs = {}, text) {
    const node = document.createElementNS(SVG, tag);
    for (const [key, val] of Object.entries(attrs)) node.setAttribute(key, val);
    if (text !== undefined) node.textContent = text;
    return node;
  }
  const element = (tag, text) => Object.assign(document.createElement(tag), { textContent: text });
  const shortFreq = hz => fformat.format(hz / 1e6);
  const age = (at, now) => Number.isFinite(at) ? `${Math.round(Math.max(0, now - at))} s ago` : '—';
  const dbm = value => Number.isFinite(value) ? `${num(value)} dBm` : '—';
  const duration = seconds => seconds >= 1 ? `${num(seconds)} s` : seconds >= .001 ? `${num(seconds * 1000)} ms` : `${fformat.format(seconds * 1e6)} μs`;
  const gapText = count => `${num(count)} missing ${count === 1 ? 'window' : 'windows'}`;
  const geometry = (chart, h) => {
    const w = Math.max(280, Math.round(chart.clientWidth || 760));
    chart.setAttribute('viewBox', `0 0 ${w} ${h}`);
    chart.setAttribute('height', h);
    return { l: 44, r: w - 13, t: 12, b: h - 25, w };
  };
  const xAt = (g, proportion) => g.l + (g.r - g.l) * proportion;
  const yAt = (g, proportion) => g.b - (g.b - g.t) * proportion;

  function grid(chart, g, yLabel, xLabel) {
    for (const fraction of [0, 0.25, 0.5, 0.75, 1]) {
      const y = yAt(g, fraction);
      chart.append(svg('line', { class: 'gridline', x1: g.l, x2: g.r, y1: y, y2: y }));
      chart.append(svg('text', { x: g.l - 7, y: y + 3, 'text-anchor': 'end' }, yLabel(fraction)));
    }
    for (const f of (g.w < 440 ? [0, .5, 1] : [0, .25, .5, .75, 1])) {
      chart.append(svg('text', { x: xAt(g, f), y: g.b + 18, 'text-anchor': f === 0 ? 'start' : f === 1 ? 'end' : 'middle' }, xLabel(f)));
    }
  }

  function pathFor(points, x, y) {
    let joined = false;
    return points.map((p, i) => {
      if (!Number.isFinite(p)) { joined = false; return ''; }
      const bit = `${joined ? 'L' : 'M'}${x(i).toFixed(2)},${y(p).toFixed(2)}`;
      joined = true;
      return bit;
    }).join(' ');
  }

  class SpectrumPanel extends HTMLElement {
    #hass;
    #data;
    #active;
    #transport = transportFor();
    #timer;
    #observer;
    #selected = '';
    #sweepSource = '';
    #sweepBand = '';
    #sweepKey;
    #wifiSelection = '';
    #risesKey;
    #evidenceViewer;
    #exportState;
    #lastSource;

    constructor() {
      super();
      this.attachShadow({ mode: 'open' }).append(tpl.content.cloneNode(true));
      this.$('refresh').addEventListener('click', () => this.#refresh(false));
      this.$('receiver').addEventListener('change', event => {
        this.#selected = event.target.value;
        this.$('rf-body').hidden = true;
        this.$('rf-empty').hidden = false;
        this.#text('rf-empty', 'Requesting receiver data…');
        this.#refresh();
      });
      this.$('wifi-select').addEventListener('change', event => {
        this.#wifiSelection = event.target.value;
        this.#wifi(this.#data?.wifi_sources ?? []);
      });
      this.$('bin').addEventListener('input', () => this.#cursor());
      this.$('peak-toggle').addEventListener('change', () => {
        if (!this.#data?.power) return;
        this.#trace(this.#data.power);
        this.#cursor();
      });
      this.$('sweep-source').addEventListener('change', event => {
        this.#sweepSource = event.target.value;
        this.#text('sweep-empty', 'Requesting survey data…');
        this.$('sweep-empty').hidden = false;
        this.$('sweep-body').hidden = true;
        this.$('sweep-band-control').hidden = true;
        this.#refresh();
      });
      this.$('sweep-band').addEventListener('change', event => {
        this.#sweepBand = event.target.value;
        if (this.#data?.sweep) this.#wideband(this.#data.sweep);
      });
    }

    $(id) { return this.shadowRoot.getElementById(id); }
    #text(id, text) { if (this.$(id).textContent !== text) this.$(id).textContent = text; }
    set hass(value) {
      const first = !this.#hass;
      const viewer = value?.user?.is_admin === true ? value.user.id : undefined;
      const scopeChanged = viewer !== this.#evidenceViewer || value?.user?.id !== this.#hass?.user?.id ||
        value?.connection !== this.#hass?.connection || !value;
      const changed = scopeChanged || value?.connected !== this.#hass?.connected;
      if (scopeChanged && !first) {
        this.#selected = '';
        this.#sweepSource = '';
        this.#sweepBand = '';
        this.#sweepKey = undefined;
        this.#wifiSelection = '';
        this.#lastSource = undefined;
      }
      this.#evidenceViewer = viewer;
      this.#hass = value;
      this.$('menu').hass = value;
      if (changed && !first) this.#invalidate();
      this.#transport = transportFor(value?.connection);
      if ((first || changed) && this.isConnected) this.#refresh();
    }
    set narrow(value) { this.$('menu').narrow = value; }

    connectedCallback() {
      this.#refresh();
      this.#timer = setInterval(() => this.#refresh(false), 4000);
      if (typeof ResizeObserver === 'function') {
        this.#observer = new ResizeObserver(() => this.#draw());
        this.#observer.observe(this.$('strip'));
      }
    }
    disconnectedCallback() {
      clearInterval(this.#timer);
      this.#observer?.disconnect();
      this.#invalidate();
    }

    #invalidate() {
      if (this.#transport.waiter === this) this.#transport.waiter = undefined;
      this.#releaseRefresh();
      this.#unavailable(connectionWait);
    }

    // A deadline retires the UI request, not the underlying HA transport call.
    async #callWS(request) {
      const transport = this.#transport;
      transport.inFlight++;
      try {
        return await this.#hass.callWS(request);
      } finally {
        transport.inFlight--;
        const waiter = transport.waiter;
        transport.waiter = undefined;
        if (waiter && waiter.#transport === transport) waiter.#refresh();
      }
    }

    #releaseRefresh(runPending = false) {
      const active = this.#active;
      if (!active) return;
      clearTimeout(active.timer);
      this.#active = undefined;
      this.$('refresh').disabled = false;
      if (runPending && active.pending) this.#refresh();
    }

    async #refresh(urgent = true) {
      if (!this.#hass || this.#hass.connected === false || !this.isConnected) return;
      if (this.#active) { this.#active.pending ||= urgent; return; }
      if (this.#transport.inFlight >= MAX_CALLS) {
        if (this.#transport.waiter === this) return;
        // Keep only the latest mount or selection, never a backlog of polls or clicks.
        if (urgent) this.#transport.waiter = this;
        // Local backpressure is not a failed snapshot; do not discard an
        // authorized export that still has time to complete.
        if (!this.#exportState?.pending || performance.now() >= this.#exportState.deadline) {
          this.#unavailable(connectionWait);
        }
        return;
      }
      const active = { pending: false };
      this.#active = active;
      this.$('refresh').disabled = true;
      const wanted = this.#selected;
      const wantedSweep = this.#sweepSource;
      const deadline = performance.now() + SNAPSHOT_TIMEOUT;
      const expire = () => {
        if (this.#active !== active) return;
        this.#unavailable('The Home Assistant connection did not respond.');
        this.#releaseRefresh(true);
      };
      active.timer = setTimeout(expire, SNAPSHOT_TIMEOUT);
      const current = () => {
        if (this.#active !== active) return false;
        if (performance.now() >= deadline) { expire(); return false; }
        return wanted === this.#selected && wantedSweep === this.#sweepSource;
      };
      try {
        const request = { type: 'spectrum_observatory/snapshot' };
        if (wanted) request.source = wanted;
        if (wantedSweep) request.sweep_source = wantedSweep;
        const data = await this.#callWS(request);
        if (current()) this.#render(data);
      } catch {
        if (current()) this.#unavailable('Check the connection and confirm the integration is loaded.');
      } finally {
        if (this.#active === active) this.#releaseRefresh(true);
      }
    }

    #unavailable(message) {
      this.#render({ at: null, alarm: null, power_sources: [], wifi_sources: [], ble: { state: 'unavailable' }, trends: [], power: null }, false);
      const waiting = this.#transport.inFlight >= MAX_CALLS;
      this.#text('signal-status', waiting ? `${connectionWait} Receiver status is unknown.` : 'Unavailable · no current data');
      if (waiting && this.#evidenceViewer) this.#text('paths-empty', connectionWait);
      this.#text('rf-empty', message);
      this.#text('sweep-empty', message);
    }

    #select(select, rows, selected) {
      const matches = select.options.length === rows.length && rows.every(([id, label], i) => select.options[i].value === id && select.options[i].text === label);
      if (!matches) {
        const nodes = rows.map(([id, label]) => {
          const option = element('option', label);
          option.value = id;
          return option;
        });
        select.replaceChildren(...nodes);
      }
      select.value = selected;
    }

    #render(data, online = true) {
      this.#data = data;
      const sources = data.power_sources;
      const elevated = data.alarm === true;
      const hasData = sources.some(s => s.state !== 'stale');
      this.#text('signal-status', elevated ? 'Sustained power rise' : data.alarm === false ? 'Monitoring · no sustained rise in measured bands' : hasData ? 'Learning the power baseline' : data.sweep ? 'Not monitoring live power · survey only' : 'No measured spectrum · monitoring unavailable');
      this.$('strip').dataset.tone = elevated ? 'warning' : data.alarm === false ? 'active' : 'quiet';
      this.#text('as-of', Number.isFinite(data.at) ? `Updated ${fmtTime(data.at)}` : '');
      this.#watch(data.receiver_health);
      this.$('receiver-control').hidden = !sources.length;
      if (online && this.#selected && !sources.some(row => row.id === this.#selected)) {
        this.#selected = '';
        this.#active.pending = true;
      }
      this.#select(this.$('receiver'), [['', 'Automatic · prioritize a rise'], ...sources.map(s => [s.id, `${s.id} · ${stateName(s.state)}`])], this.#selected);
      const frame = data.power;
      this.$('rf-empty').hidden = !!frame;
      this.$('rf-body').hidden = !frame;
      if (frame) {
        const source = sources.find(s => s.id === frame.id);
        this.#text('peak', `${num(frame.peak_db)} ${frame.unit}`);
        this.#text('peak-freq', mhz(frame.peak_hz));
        this.#text('bin-size', `${num(frame.step_hz / 1000)} kHz`);
        this.#text('baseline-status', source?.state === 'learning' ? `${source.baseline_frames ?? 0} / 8 frames` : stateName(source?.state));
        this.#text('rf-unit', `${frame.unit} per bin · frequency in MHz`);
        this.$('peak-control').hidden = !frame.peak_hold_db;
        const capture = frame.capture_mode === 'continuous' ? 'Continuous RX' : frame.capture_mode === 'burst' ? 'Burst RX' : '';
        const window = capture ? `${capture} · ${duration(frame.capture_seconds)} of samples per report` : 'Capture mode not reported';
        const timing = `${frame.id} · measured ${age(frame.measured_at, data.at)} · ${window}`;
        this.#text('capture-summary', Number.isFinite(frame.missing_windows) ? `${timing} · ${gapText(frame.missing_windows)} since first report` : timing);
        const bin = this.$('bin');
        bin.max = String(frame.values_db.length - 1);
        const key = [frame.id, frame.start_hz, frame.step_hz, frame.values_db.length, frame.unit].join(':');
        if (this.#lastSource !== key) {
          bin.value = String(Math.max(0, Math.round((frame.peak_hz - frame.start_hz) / frame.step_hz)));
          this.#lastSource = key;
        }
      } else {
        this.#text('rf-empty', sources.some(r => r.state === 'stale') ? 'Selected or previous receiver data is stale. Check the collector, receiver and connection.' : data.feed_enabled ? 'Collector input is enabled. Waiting for a measured-power frame.' : 'No RF power receiver. Enable collector input in the integration options and connect a compatible receiver.');
      }
      this.#sweep(data, online);
      this.#wifi(data.wifi_sources);
      this.#wifiLinks(data.wifi_link);
      this.#wifiHardware(data.wifi_hardware, data.at);
      this.#radio(data.radio_sources ?? [], data.at);
      this.#text('ble-status', `${stateName(data.ble.state)} · Existing Home Assistant discovery cache.`);
      for (const [id, value] of [['ble-count', num(data.ble.count)], ['ble-scanners', num(data.ble.scanners)], ['ble-median', dbm(data.ble.median_dbm)], ['ble-peak', dbm(data.ble.strongest_dbm)]]) this.#text(id, value);
      this.#receiverPaths(this.#evidenceViewer ? data.receiver_paths : null, data.at,
        !this.#evidenceViewer ? 'Receiver paths require administrator access.' :
        online ? 'Receiver paths are not available in this snapshot.' : 'Receiver paths unavailable. Use Refresh after Home Assistant reconnects.');
      this.#rises(data.recent_rises, online);
      this.#draw();
    }

    #wifi(sources) {
      const observers = sources.flatMap(node => node.interfaces?.length ? node.interfaces.map(iface => ({ key: `${node.id}:${iface.name}`, label: `${node.id} / ${iface.name}`, ...iface, backend: node.backend })) : [{ key: node.id, label: node.id, state: node.state, backend: node.backend, channels: [] }]);
      const observed = observers.find(item => item.key === this.#wifiSelection) || observers.find(item => item.state === 'fresh') || observers[0];
      this.$('wifi-control').hidden = !observers.length;
      this.#select(this.$('wifi-select'), observers.map(item => [item.key, item.label]), observed?.key ?? '');
      const method = observed?.backend === 'nl80211' ? 'Direct Linux kernel cache · no scan requested' : observed?.backend === 'iw' ? 'Linux iw cache · no scan requested' : '';
      this.$('wifi-method').hidden = !method;
      this.#text('wifi-method', method);
      const survey = observed?.survey?.[0];
      this.$('wifi-survey').hidden = !survey;
      if (survey) this.#text('wifi-survey', `Adapter survey · ${num(survey.frequency_mhz)} MHz · ${Number.isFinite(survey.busy_pct) ? `${num(survey.busy_pct)}% busy` : 'busy time not reported'} · ${Number.isFinite(survey.noise_dbm) ? `${dbm(survey.noise_dbm)} noise` : 'noise not reported'}`);
      const rows = observed?.channels ?? [];
      this.$('wifi-empty').hidden = !!rows.length;
      this.$('wifi-table').hidden = !rows.length;
      this.#text('wifi-empty', observed?.state === 'waiting' ? 'No fresh, timestamped access-point records in the existing cache.' : observed ? `${stateName(observed.state)}. Cache data is not available from this observer.` : 'No Wi-Fi observer is reporting. Enable the local cache or use a Linux Wi-Fi collector.');
      const max = Math.max(1, ...rows.map(row => row.count));
      this.$('wifi-rows').replaceChildren(...rows.map(row => {
        const tr = element('tr', '');
        const count = element('td', num(row.count));
        const meter = element('div', '');
        meter.className = 'ap-meter';
        meter.setAttribute('aria-hidden', 'true');
        const fill = element('span', '');
        fill.style.width = `${100 * row.count / max}%`;
        meter.append(fill);
        count.append(meter);
        tr.append(element('td', `${row.band} · ${row.channel ?? `${row.frequency_mhz} MHz`}`), count, element('td', dbm(row.median_dbm)), element('td', dbm(row.strongest_dbm)));
        return tr;
      }));
    }

    #wifiLinks(report) {
      const section = this.$('wifi-link');
      const table = this.$('wifi-link-table');
      const status = this.$('wifi-link-status');
      const active = this.shadowRoot.activeElement;
      const fromTable = table.contains(active);
      const rows = report?.state === 'checked' ? report.links : [];
      section.hidden = !report;
      table.hidden = !rows.length;
      const messages = {
        waiting: 'Waiting for the local driver check.',
        no_interface: 'No managed Wi-Fi interface is visible to Home Assistant.',
        unavailable: 'Local driver readings are unavailable.',
        unsupported: 'Direct Wi-Fi link counters require Linux.',
        stale: 'Local Wi-Fi check is overdue.',
        checked: `Linux driver checked at ${fmtTime(report?.checked_at)}.`,
      };
      this.#text('wifi-link-status', messages[report?.state] ?? '');
      const linkStates = {
        reported: 'Reported', no_metrics: 'No metrics reported', no_association: 'No cached association',
        ambiguous: 'Ambiguous or multi-link association', unavailable: 'Not accessible',
      };
      const txSummary = (retries, failures) => [Number.isFinite(retries) ? `${num(retries)} retries` : '', Number.isFinite(failures) ? `${num(failures)} failures` : ''].filter(Boolean).join(' · ');
      this.$('wifi-link-rows').replaceChildren(...rows.map(row => {
        const tr = element('tr', '');
        const radio = element('td', row.id);
        const note = element('div', linkStates[row.state] ?? 'Unknown');
        note.className = 'muted';
        radio.append(note);
        const signal = [Number.isFinite(row.signal_dbm) ? `Last ${dbm(row.signal_dbm)}` : '', Number.isFinite(row.signal_avg_dbm) ? `Avg ${dbm(row.signal_avg_dbm)}` : ''].filter(Boolean).join(' · ');
        const totals = txSummary(row.tx_retries, row.tx_failed);
        const counters = element('td', totals ? `Total: ${totals}` : '—');
        const delta = txSummary(row.retry_delta, row.failed_delta);
        if (delta && Number.isFinite(row.window_s)) {
          const interval = element('div', `${delta} in ${duration(row.window_s)}`);
          interval.className = 'muted';
          counters.append(interval);
        }
        tr.append(radio, element('td', signal || '—'), counters);
        return tr;
      }));
      if (!report && section.contains(active)) this.$('wifi-title').focus({ preventScroll: true });
      else if (report && !rows.length && fromTable) status.focus({ preventScroll: true });
      else if (rows.length && active === status) table.focus({ preventScroll: true });
    }

    #wifiHardware(hardware, now) {
      const bands = hardware?.state === 'reported' ? hardware.bands : [];
      const status = {
        waiting: 'Waiting for the local driver inventory.',
        not_reported: 'No local Wi-Fi frequencies were reported by the driver.',
        unavailable: 'Could not read the local driver frequency inventory.',
        stale: 'Driver inventory is stale. Waiting for a new check.',
        unsupported: 'Local driver inventory requires Linux.',
      };
      this.$('wifi-hardware').hidden = !hardware;
      this.$('wifi-hardware-table').hidden = !bands.length;
      this.#text('wifi-hardware-status', bands.length ? `Home Assistant runtime · driver metadata, not measured activity · checked ${age(hardware.checked_at, now)}` : status[hardware?.state] ?? 'Driver inventory unavailable.');
      this.$('wifi-hardware-rows').replaceChildren(...bands.map(band => {
        const tr = element('tr', '');
        const low = mhz(band.low_khz * 1000);
        const high = mhz(band.high_khz * 1000);
        const span = band.low_khz === band.high_khz ? low : `${low} – ${high}`;
        tr.append(...[`PHY ${band.phy}`, band.band, span, num(band.reported), num(band.disabled)].map(value => element('td', value)));
        return tr;
      }));
    }

    #radio(rows, now) {
      this.$('radio-telemetry').hidden = !rows.length;
      this.$('radio-rows').replaceChildren(...rows.map(row => {
        const fresh = row.state === 'fresh';
        const observations = fresh ? metricText(row.metrics) : '—';
        const last = [stateName(row.state), age(row.measured_at, now)];
        if (fresh && Number.isFinite(row.window_s)) last.push(`${duration(row.window_s)} window`);
        const tr = element('tr', '');
        tr.append(...[row.id, row.medium, fresh ? mhz(row.center_hz) : '—', observations, last.join(' · ')].map(value => element('td', value)));
        return tr;
      }));
    }

    #watch(health) {
      const status = this.$('receiver-watch');
      status.hidden = !health?.expected;
      status.dataset.fault = String(health?.fault === true);
      if (!health?.expected) { this.#text('receiver-watch', ''); return; }
      if (health.state === 'disabled') {
        this.#text('receiver-watch', 'Receiver watch paused · collector input disabled');
        return;
      }
      const missing = health.receivers.filter(r => r.state === 'stale' || r.state === 'missing').map(r => r.id);
      const coverage = `${num(health.reporting)} of ${num(health.expected)} expected receivers reporting`;
      const detail = missing.length ? ` · not reporting: ${missing.join(', ')}` : health.state === 'waiting' ? ' · waiting for first reports' : '';
      this.#text('receiver-watch', `Coverage · ${coverage}${detail}`);
    }

    #clearExport() {
      if (this.#exportState) {
        if (this.#exportState.pending) clearTimeout(this.#exportState.timer);
        if (this.#exportState.url) URL.revokeObjectURL(this.#exportState.url);
        this.#exportState = undefined;
      }
      const save = this.$('evidence-save');
      save.hidden = true;
      save.removeAttribute('href');
      save.removeAttribute('download');
      this.#text('evidence-status', '');
    }

    async #prepareExport(row) {
      if (!this.#evidenceViewer || !this.isConnected || this.#exportState?.pending) return;
      this.#clearExport();
      if (this.#transport.inFlight >= MAX_CALLS) { this.#text('evidence-status', connectionWait); return; }
      const state = { id: row.evidence_id, pending: true, deadline: performance.now() + SNAPSHOT_TIMEOUT };
      this.#exportState = state;
      const label = `${row.source} · ${eventTime(row.measured_at)}`;
      this.#text('evidence-status', `Preparing JSON for ${label}…`);
      const expire = () => {
        if (this.#exportState !== state || !state.pending) return;
        clearTimeout(state.timer);
        state.pending = false;
        this.#text('evidence-status', 'Home Assistant did not respond. Try again.');
      };
      const current = () => {
        if (this.#exportState !== state || !state.pending) return false;
        if (performance.now() >= state.deadline) { expire(); return false; }
        return true;
      };
      state.timer = setTimeout(expire, SNAPSHOT_TIMEOUT);
      try {
        const file = await this.#callWS({ type: 'spectrum_observatory/export_rise', evidence_id: state.id });
        if (!current()) return;
        if (file?.kind !== 'rf_rise_evidence' || file.version !== 1 || file.evidence_id !== state.id) {
          throw new Error('Unexpected evidence response');
        }
        state.url = URL.createObjectURL(new Blob([JSON.stringify(file, null, 2), '\n'], { type: 'application/json' }));
        const save = this.$('evidence-save');
        save.href = state.url;
        save.download = `spectrum-sentinel-rf-rise-${state.id}.json`;
        save.hidden = false;
        this.#text('evidence-status', `Ready to save: ${label}`);
        if (this.shadowRoot.activeElement?.dataset.evidenceId === state.id) save.focus();
      } catch (error) {
        if (!current()) return;
        this.#text('evidence-status', error?.code === 'not_found'
          ? 'This rise is no longer retained. Refresh history.'
          : 'Could not prepare JSON. Check the connection and try again.');
      } finally {
        if (this.#exportState === state && state.pending) {
          clearTimeout(state.timer);
          state.pending = false;
        }
      }
    }

    #rises(rises, online) {
      const rows = rises ?? [];
      const showExport = online && !!this.#evidenceViewer && rows.some(hasEvidence);
      const key = JSON.stringify([online, showExport, rows]);
      if (this.#risesKey === key) return;
      this.#risesKey = key;
      const table = this.$('rises-table');
      const empty = this.$('rises-empty');
      const body = this.$('rises-rows');
      const open = new Set([...body.querySelectorAll('details[open]')].map(node => node.dataset.riseKey));
      const active = this.shadowRoot.activeElement;
      const fromTable = table.contains(active);
      const fromEmpty = active === empty;
      const focused = fromTable ? active.closest('details')?.dataset.riseKey : null;
      const focusedEvidence = fromTable ? active.dataset.evidenceId : null;
      const clearExport = this.#exportState && (!showExport || !rows.some(row => row.evidence_id === this.#exportState.id));
      const lostSave = clearExport && active === this.$('evidence-save');
      if (clearExport) this.#clearExport();
      this.$('evidence-tools').hidden = !showExport;
      this.$('evidence-column').hidden = !showExport;
      table.hidden = !rows.length;
      empty.hidden = !!rows.length;
      empty.textContent = online ? 'No sustained rises recorded in this session.' : 'RF history is unavailable.';
      let restoreFocus;
      body.replaceChildren(...rows.map(row => {
        const tr = element('tr', '');
        const eventId = row.evidence_id ?? JSON.stringify([row.source, row.measured_at]);
        const coverage = { fault: 'Receiver missing', reporting: 'Expected receivers reporting', waiting: 'Waiting for receivers', disabled: 'Watch paused', not_configured: 'Watch not configured' };
        tr.append(...[eventTime(row.measured_at), row.source, `+${num(row.rise_db)} dB`, mhz(row.frequency_hz), coverage[row.receiver_coverage] ?? 'Unknown'].map(cell => element('td', cell)));
        const reports = row.radio_context ?? [];
        const cell = element('td', reports.length ? '' : 'No retained overlap');
        if (reports.length) {
          const details = element('details', '');
          details.dataset.riseKey = eventId;
          details.open = open.has(eventId);
          const summary = element('summary', `${num(reports.length)} ${reports.length === 1 ? 'report' : 'reports'}`);
          const list = element('ul', '');
          for (const report of reports) {
            const item = element('li', '');
            const band = `${mhz(report.center_hz - report.bandwidth_hz / 2)} – ${mhz(report.center_hz + report.bandwidth_hz / 2)}`;
            item.append(element('strong', `${report.id} · ${report.medium}`), element('div', `${eventTime(report.measured_at)} · ${duration(report.window_s)} window · ${band}`), element('div', metricText(report.metrics)));
            list.append(item);
          }
          details.append(summary, list);
          cell.append(details);
          if (eventId === focused) restoreFocus = summary;
        }
        tr.append(cell);
        if (showExport) {
          const action = element('td', '');
          if (hasEvidence(row)) {
            const button = element('button', 'Prepare JSON');
            button.className = 'prepare-evidence';
            button.type = 'button';
            button.dataset.evidenceId = row.evidence_id;
            button.setAttribute('aria-label', `Prepare JSON for ${row.source}, ${eventTime(row.measured_at)}`);
            button.setAttribute('aria-describedby', 'evidence-privacy');
            button.addEventListener('click', () => this.#prepareExport(row));
            action.append(button);
            if (row.evidence_id === focusedEvidence) restoreFocus = button;
          }
          tr.append(action);
        }
        return tr;
      }));
      if (!rows.length && (fromTable || lostSave)) empty.focus({ preventScroll: true });
      else if (rows.length && (focused || focusedEvidence || fromEmpty || lostSave)) (restoreFocus ?? table).focus({ preventScroll: true });
    }

    #receiverPaths(report, now, emptyText) {
      const table = this.$('paths-table');
      const empty = this.$('paths-empty');
      const active = this.shadowRoot.activeElement;
      const rows = report?.version === 1 && Array.isArray(report.rows)
        ? report.rows.filter(row => row && pathKind.has(row.kind) && pathScope.has(row.scope)) : [];
      table.hidden = !rows.length;
      empty.hidden = !!rows.length;
      this.#text('paths-empty', rows.length ? '' : emptyText);
      this.$('coverage-rows').replaceChildren(...rows.map(row => {
        const tr = element('tr', '');
        const source = element('td', row.source ?? pathScope.get(row.scope));
        if (row.source && (row.scope === 'relay' || row.scope === 'ha_entity')) source.append(Object.assign(element('div', pathScope.get(row.scope)), { className: 'muted' }));
        const evidence = element('td', row.kind === 'mesh_cache' ? meshNames.get(row.family) ?? 'Mesh diagnostics' : pathKind.get(row.kind));
        let detail = wifiPaths.get(row.method);
        if (row.kind === 'wifi_interface') {
          detail = '';
          const [up, down, unknown] = [row.counts?.up, row.counts?.down, row.counts?.unknown];
          if (['reported', 'partial'].includes(row.state) && [up, down, unknown].every(n => Number.isSafeInteger(n) && n >= 0)) {
            detail = `${num(up)} up · ${num(down)} down${unknown ? ` · ${num(unknown)} unreadable` : ''}`;
          }
        }
        if (row.kind === 'ha_signal') detail = row.state === 'reported' && Number.isFinite(row.signal_dbm) ? dbm(row.signal_dbm) : '';
        if (row.kind === 'ble_scanner') {
          detail = '';
          if (['reported', 'no_selected', 'partial'].includes(row.state)) {
            const selected = row.state === 'reported' && Number.isFinite(row.selected_age_s) && row.selected_age_s >= 0
              ? `HA-selected record ${age(0, row.selected_age_s)}` : '';
            detail = [bleTypes.get(row.scanner_type), bleModes.get(row.mode), selected].filter(Boolean).join(' · ');
          }
        }
        if (row.kind === 'radio_metrics') detail = row.medium;
        if (row.kind === 'mesh_cache') detail = meshDetail(row);
        if (row.kind === 'rf_power' && row.state === 'reported' && Number.isFinite(row.start_hz) && Number.isFinite(row.end_hz)) {
          detail = `${mhz(row.start_hz)} – ${mhz(row.end_hz)} · ${row.unit}`;
        }
        if (row.kind === 'rf_survey') {
          detail = surveyName(row.method);
          if (row.state === 'reported' && Number.isFinite(row.covered_hz)) detail += ` · ${mhz(row.covered_hz)} measured`;
        }
        if (detail) evidence.append(Object.assign(element('div', detail), { className: 'muted' }));
        const basis = pathTime.get(row.basis);
        const checked = ['ble_scanner', 'mesh_cache'].includes(row.kind) && Number.isFinite(row.check_age_s) && row.check_age_s >= 0;
        const when = checked ? `${basis ?? 'Checked'} ${age(0, row.check_age_s)}`
          : basis && Number.isFinite(row.at) && Number.isFinite(now) ? `${basis} ${age(row.at, now)}` : '—';
        tr.append(source, evidence, element('td', pathState.get(row.state) ?? 'Unknown'), element('td', when));
        return tr;
      }));
      if (!rows.length && table.contains(active)) empty.focus({ preventScroll: true });
      else if (rows.length && active === empty) table.focus({ preventScroll: true });
    }

    #sweep(data, online) {
      const sources = data.sweep_sources ?? [];
      if (online && this.#sweepSource && !sources.some(row => row.id === this.#sweepSource)) {
        this.#sweepSource = '';
        this.#active.pending = true;
      }
      this.$('sweep-source-control').hidden = !sources.length;
      this.#select(this.$('sweep-source'), [['', 'Automatic · newest survey'], ...sources.map(s => [s.id, `${s.id} · ${stateName(s.state)}`])], this.#sweepSource);
      const view = data.sweep;
      this.$('sweep-body').hidden = !view;
      this.$('sweep-empty').hidden = !!view;
      this.$('sweep-band-control').hidden = !view || view.bands_hz.length < 2;
      if (!view) {
        this.#text('sweep-empty', sources.some(s => s.state === 'stale') ? 'Survey data is stale. Import a recent capture or sweep.' : data.feed_enabled ? 'Waiting for a SigMF capture, receiver sweep, or external survey.' : 'No survey input. Enable collector input to import measured power.');
        return;
      }
      const key = `${view.id}:${view.bands_hz.flat().join(',')}`;
      if (key !== this.#sweepKey) {
        this.#sweepKey = key;
        this.#sweepBand = '';
      }
      const bands = view.bands_hz.map(([lo, hi], index) => [String(index), `${mhz(lo)} – ${mhz(hi)}`]);
      this.#select(this.$('sweep-band'), [['', 'All measured ranges'], ...bands], this.#sweepBand);
      this.#text('sweep-width', mhz(view.covered_hz));
      this.#text('sweep-span', mhz(view.span_hz));
      this.#text('sweep-peak', `${num(view.peak_db)} ${view.unit} · ${mhz(view.peak_hz)}`);
      this.#text('sweep-bins', num(view.bin_count));
      const period = view.first_at === view.measured_at ? fmtTime(view.measured_at) : `${fmtTime(view.first_at)} to ${fmtTime(view.measured_at)}`;
      this.#text('sweep-time', `${view.id} · ${surveyName(view.backend)} · Measured ${period} · newest ${age(view.measured_at, data.at)}`);
      const chipset = view.backend === 'ath9k_fft' || view.backend === 'ath10k_fft';
      this.#text('sweep-unit', chipset ? 'dB relative to the strongest bin in this sample · frequency in MHz' : `${view.unit} per bin · frequency in MHz`);
    }

    #wideband(view) {
      const selected = this.#sweepBand === '' ? null : view.bands_hz[Number(this.#sweepBand)];
      const [lo, hi] = selected ?? [view.low_hz, view.high_hz];
      const segments = selected ? view.segments.filter(([start, end]) => start >= lo && end <= hi) : view.segments;
      const powers = segments.flatMap(segment => segment[3]);
      if (!powers.length) return;
      const chart = this.$('sweep-chart');
      const g = geometry(chart, 184);
      const floor = Math.floor(Math.min(...powers) / 5) * 5 - 5;
      const ceiling = Math.max(floor + 10, Math.ceil(Math.max(...powers) / 5) * 5 + 5);
      const x = hz => xAt(g, (hz - lo) / (hi - lo));
      const y = value => yAt(g, (value - floor) / (ceiling - floor));
      chart.replaceChildren();
      grid(chart, g, f => num(floor + f * (ceiling - floor)), f => shortFreq(lo + f * (hi - lo)));
      for (const [start, end] of (selected ? [selected] : view.bands_hz)) {
        chart.append(svg('rect', { class: 'sweep-band-mark', x: x(start), y: g.b - 5, height: 5, width: x(end) - x(start) }));
      }
      const path = segments.map(([start, end, , values]) => {
        const width = (end - start) / values.length;
        return values.map((value, i) => {
          const row = y(value).toFixed(2);
          return `${i ? 'L' : 'M'}${x(start + i * width).toFixed(2)},${row}L${x(start + (i + 1) * width).toFixed(2)},${row}`;
        }).join('');
      }).join('');
      chart.append(svg('path', { class: 'sweep-trace', d: path }));
    }

    #draw() {
      if (!this.#data) return;
      const frame = this.#data.power;
      if (frame) {
        this.#trace(frame);
        this.#heat(frame);
        this.#cursor();
      }
      if (this.#data.sweep && !this.$('sweep-body').hidden) this.#wideband(this.#data.sweep);
      this.#trend(this.#data.trends);
    }

    #trace(frame) {
      const chart = this.$('trace');
      const g = geometry(chart, 204);
      const hold = this.$('peak-toggle').checked ? frame.peak_hold_db : null;
      const all = [...frame.values_db, ...(frame.baseline_db ?? []), ...(hold ?? [])];
      const lo = Math.floor(Math.min(...all) / 5) * 5 - 5;
      const hi = Math.max(lo + 10, Math.ceil(Math.max(...all) / 5) * 5 + 5);
      chart.replaceChildren();
      const n = frame.values_db.length - 1;
      const x = i => xAt(g, i / n);
      const y = value => yAt(g, (value - lo) / (hi - lo));
      grid(chart, g, f => num(lo + f * (hi - lo)), f => shortFreq(frame.start_hz + frame.step_hz * n * f));
      if (Number.isFinite(frame.rise_hz)) {
        const pos = x((frame.rise_hz - frame.start_hz) / frame.step_hz);
        chart.append(svg('line', { class: 'hot', x1: pos, x2: pos, y1: g.t, y2: g.b }));
      }
      if (frame.baseline_db) chart.append(svg('path', { class: 'reference', d: pathFor(frame.baseline_db, x, y) }));
      if (hold) chart.append(svg('path', { class: 'peak-hold', d: pathFor(hold, x, y) }));
      chart.append(svg('path', { class: 'current', d: pathFor(frame.values_db, x, y) }));
      chart.append(svg('line', { class: 'cursor', y1: g.t, y2: g.b, 'data-axis': `${g.l},${g.r}` }));
    }

    #heat(frame) {
      const chart = this.$('waterfall');
      const g = geometry(chart, 156);
      const rows = frame.waterfall.slice().reverse();
      const hi = Math.ceil(Math.max(...rows.map(row => Math.max(...row.values_db))) / 5) * 5;
      const lo = hi - 50;
      const columns = Math.min(frame.values_db.length, MAX_HEAT_COLUMNS);
      const dx = (g.r - g.l) / columns;
      const dy = (g.b - g.t) / rows.length;
      const paths = palette.map(() => []);
      for (const [j, row] of rows.entries()) {
        for (let i = 0; i < columns; i++) {
          const start = Math.floor(i * row.values_db.length / columns);
          const end = Math.floor((i + 1) * row.values_db.length / columns);
          const value = Math.max(...row.values_db.slice(start, end));
          const color = Math.min(palette.length - 1, Math.max(0, Math.floor((value - lo) / (hi - lo) * palette.length)));
          paths[color].push(`M${(g.l + i * dx).toFixed(2)},${(g.t + j * dy).toFixed(2)}h${(dx + .15).toFixed(2)}v${(dy + .15).toFixed(2)}h-${(dx + .15).toFixed(2)}z`);
        }
      }
      chart.replaceChildren(...paths.map((segments, i) => svg('path', { class: 'heat', fill: palette[i], d: segments.join('') })));
      for (const [j, row] of rows.entries()) {
        if (!row.missing_before) continue;
        const y = g.t + (j + 1) * dy;
        const attrs = { x1: g.l, x2: g.r, y1: y, y2: y };
        chart.append(svg('line', { ...attrs, class: 'capture-gap-back' }));
        const gap = svg('line', { ...attrs, class: 'capture-gap' });
        gap.append(svg('title', {}, gapText(row.missing_before)));
        chart.append(gap);
      }
      const n = frame.values_db.length - 1;
      for (const f of [0, .5, 1]) chart.append(svg('text', { x: xAt(g, f), y: g.b + 18, 'text-anchor': f === 0 ? 'start' : f === 1 ? 'end' : 'middle' }, shortFreq(frame.start_hz + frame.step_hz * n * f)));
      for (const [i, row] of rows.entries()) {
        if (i !== 0 && (i !== rows.length - 1 || rows.length < 4)) continue;
        chart.append(svg('text', { x: g.l - 5, y: i === 0 ? g.t + 10 : g.b - 2, 'text-anchor': 'end' }, age(row.at, frame.measured_at)));
      }
      chart.append(svg('line', { class: 'cursor', style: 'stroke:#fff', y1: g.t, y2: g.b, 'data-axis': `${g.l + dx / 2},${g.r - dx / 2}`, 'data-columns': columns }));
      const key = element('span', '');
      key.className = 'heat-key';
      key.setAttribute('aria-hidden', 'true');
      for (const color of palette) { const block = element('i', ''); block.style.backgroundColor = color; key.append(block); }
      this.$('heat-scale').replaceChildren(element('span', num(lo)), key, element('span', `${num(hi)} ${frame.unit}`));
    }

    #cursor() {
      const f = this.#data?.power;
      if (!f) return;
      const bin = this.$('bin');
      const i = Number(bin.value);
      const peak = this.$('peak-toggle').checked && f.peak_hold_db ? ` · peak ${num(f.peak_hold_db[i])} ${f.unit}` : '';
      const text = `${mhz(f.start_hz + f.step_hz * i)} · mean ${num(f.values_db[i])} ${f.unit}${peak}`;
      this.#text('cursor-value', text);
      bin.setAttribute('aria-valuetext', text);
      for (const line of this.shadowRoot.querySelectorAll('line.cursor')) {
        const [lo, hi] = line.dataset.axis.split(',').map(Number);
        const bins = f.values_db.length;
        const columns = Number(line.dataset.columns);
        // Invert the heatmap's half-open floor boundaries for this bin.
        const fraction = columns ? (Math.ceil((i + 1) * columns / bins) - 1) / (columns - 1) : i / (bins - 1);
        const x = lo + (hi - lo) * fraction;
        line.setAttribute('x1', x);
        line.setAttribute('x2', x);
      }
    }

    #trend(rows) {
      const valid = rows.some(row => Number.isFinite(row.wifi) || Number.isFinite(row.ble));
      this.$('trend-empty').hidden = valid;
      this.$('trend-body').hidden = !valid;
      if (!valid) return;
      const chart = this.$('trend');
      const g = geometry(chart, 139);
      const start = rows[0].at;
      const span = Math.max(1, rows.at(-1).at - start);
      const max = Math.ceil(Math.max(4, ...rows.flatMap(row => [row.wifi ?? 0, row.ble ?? 0])) / 4) * 4;
      chart.replaceChildren();
      grid(chart, g, f => num(f * max), f => fmtTime(start + f * span));
      for (const [series, cls] of [['wifi', 'current'], ['ble', 'current trend-ble']]) {
        const values = rows.map(row => row[series]);
        const x = i => xAt(g, (rows[i].at - start) / span);
        const y = value => yAt(g, value / max);
        chart.append(svg('path', { class: cls, d: pathFor(values, x, y) }));
        for (const [i, value] of values.entries()) if (Number.isFinite(value) && !Number.isFinite(values[i - 1]) && !Number.isFinite(values[i + 1])) chart.append(svg('circle', { cx: x(i), cy: y(value), r: 2.5, fill: series === 'wifi' ? 'var(--wave)' : 'var(--ble)' }));
      }
    }
  }

  customElements.define(TAG, SpectrumPanel);
})();
