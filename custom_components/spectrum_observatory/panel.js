/* Spectrum Observatory: self-contained Home Assistant sidebar component. */
(() => {
  'use strict';
  const TAG = 'spectrum-observatory-panel';
  if (customElements.get(TAG)) return;
  const MAX_CALLS = 2;
  const SNAPSHOT_TIMEOUT = 8000;
  // Some browser clocks pause during sleep. Wall time can retire a request
  // early, but a clock adjustment can never extend its monotonic budget.
  const startedNow = () => ({ steady: performance.now(), wall: Date.now() });
  function overdue(start) {
    const elapsed = Date.now() - start.wall;
    return elapsed >= SNAPSHOT_TIMEOUT || elapsed < -1000 || performance.now() - start.steady >= SNAPSHOT_TIMEOUT;
  }
  const MAX_HEAT_COLUMNS = 128;
  const connectionWait = 'Waiting for the Home Assistant connection.';
  const updating = 'Updating readings…';
  const waitingEvents = 'Waiting for the latest events from Home Assistant.';
  const transports = new WeakMap();
  // Home Assistant reuses its Connection when a restarted server replaces
  // the socket. Keep the request budget on the connection and the reply
  // format on the peer that actually rejected the scoped request.
  const legacyPeers = new WeakSet();
  const snapshotPeer = connection => connection?.socket ?? connection;
  function unsupportedView(error, view) {
    if (error?.code !== 'invalid_format') return false;
    const reason = "extra keys not allowed @ data['view']";
    const value = ". Got '" + view + "'";
    return error.message === "not a valid option at 'view'" + value ||
      error.message === reason || error.message === reason + value;
  }
  const fallbackConnection = {};
  function transportFor(connection) {
    const key = connection && (typeof connection === 'object' || typeof connection === 'function') ? connection : fallbackConnection;
    if (!transports.has(key)) transports.set(key, { inFlight: 0, waiter: undefined });
    return transports.get(key);
  }
  const SVG = 'http://www.w3.org/2000/svg';
  const dateFields = { D: 'day', M: 'month', Y: 'year' };

  function customDate(pattern, language, timeZone) {
    if (typeof pattern !== 'string' || pattern.length > 64) return;
    const tokens = pattern.match(/YYYY|YY|MM?|DD?|[-/. ]+/g);
    if (!tokens || tokens.join('') !== pattern) return;
    const fields = tokens.filter(token => dateFields[token[0]]);
    if (fields.length !== 3 || new Set(fields.map(token => token[0])).size !== 3) return;
    // A combined date formatter can override the width of individual fields.
    const parts = tokens.map(token => {
      const field = dateFields[token[0]];
      if (!field) return token;
      const style = token.length === 2 ? '2-digit' : 'numeric';
      const formatter = new Intl.DateTimeFormat(language, { timeZone, [field]: style });
      return date => formatter.formatToParts(date).find(part => part.type === field)?.value;
    });
    return date => {
      const values = parts.map(part => typeof part === 'string' ? part : part(date));
      return values.includes(undefined) ? undefined : values.join('');
    };
  }

  function profileDate(order, pattern, language, timeZone) {
    const numeric = new Intl.DateTimeFormat(order === 'system' ? undefined : language,
      { timeZone, year: 'numeric', month: 'numeric', day: 'numeric' });
    if (order === 'custom') {
      const custom = customDate(pattern, language, timeZone);
      if (custom) return date => custom(date) ?? numeric.format(date);
    }
    if (!['DMY', 'MDY', 'YMD'].includes(order)) return numeric.format;
    const fields = Array.from(order, key => dateFields[key]);
    return date => {
      const parts = numeric.formatToParts(date);
      const values = fields.map(field => parts.find(part => part.type === field)?.value);
      if (values.includes(undefined)) return numeric.format(date);
      const separator = parts.find(part => part.type === 'literal')?.value ?? '/';
      const last = parts.at(-1);
      const suffix = last.type === 'literal' && !(language === 'bg' && order === 'YMD') ? last.value : '';
      return values.join(separator) + suffix;
    };
  }

  // Keep formatting local to this panel. Home Assistant can replace hass on every state change.
  class PanelFormat {
    constructor() { this.configure(); }

    configure(hass) {
      const locale = hass?.locale;
      const server = hass?.config?.time_zone;
      const local = locale?.time_zone === 'local';
      const language = locale?.language;
      const format = locale?.time_format;
      const numbers = locale?.number_format;
      const order = locale?.date_format;
      const pattern = order === 'custom' ? locale.date_format_custom : undefined;
      if (this.short && server === this.server && local === this.local &&
          language === this.language && format === this.format &&
          order === this.order && pattern === this.pattern && numbers === this.numbers) return false;
      const resetNumbers = !this.num || this.language !== language || this.numbers !== numbers;
      this.numbers = numbers;
      this.order = order;
      this.pattern = pattern;
      this.server = server;
      this.local = local;
      this.language = language;
      this.format = format;
      const time = { hour: '2-digit', minute: '2-digit', second: '2-digit',
        hourCycle: format === '24' ? 'h23' : format === '12' ? 'h12' : undefined };
      const system = new Intl.DateTimeFormat(undefined, { hour: 'numeric' }).resolvedOptions();
      if (format === 'system') time.hourCycle = system.hourCycle;
      // A raw offset from a WebView cannot describe past daylight-saving changes.
      const deviceZone = system.timeZone;
      const useDevice = local && deviceZone && !/^[+-]/.test(deviceZone);
      time.timeZone = useDevice ? deviceZone : server;
      let lang;
      try {
        lang = Intl.getCanonicalLocales(language)[0];
      } catch {
        // A malformed language tag should not change the selected time zone.
      }
      try {
        this.short = new Intl.DateTimeFormat(lang, time);
      } catch {
        // A zone missing from this browser's timezone database must not hide readings.
        time.timeZone = 'UTC';
        this.short = new Intl.DateTimeFormat(lang, time);
      }
      if (resetNumbers) this.configureNumbers(numbers, lang);
      const date = profileDate(order, pattern, lang, time.timeZone);
      const clock = options => new Intl.DateTimeFormat(lang, { ...time, timeZoneName: 'shortOffset', ...options }).format;
      const seconds = clock();
      const millis = clock({ fractionalSecondDigits: 3 });
      // Compare days and offsets independently of custom display formats.
      this.dayAndOffset = new Intl.DateTimeFormat('en-CA', {
        timeZone: time.timeZone, year: 'numeric', month: '2-digit', day: '2-digit', timeZoneName: 'shortOffset',
      }).format;
      this.shortMillis = new Intl.DateTimeFormat(lang, { ...time, fractionalSecondDigits: 3 }).format;
      this.datedParts = instant => [date(instant), (instant.getMilliseconds() ? millis : seconds)(instant)];
      this.dated = instant => date(instant) + ', ' + seconds(instant);
      this.precise = instant => date(instant) + ', ' + millis(instant);
      return true;
    }

    configureNumbers(style, language) {
      let locales = language;
      switch (style) {
        case 'comma_decimal': locales = ['en-US', 'en']; break;
        case 'decimal_comma': locales = ['de', 'es', 'it']; break;
        case 'space_comma': locales = ['fr', 'sv', 'cs']; break;
        case 'quote_decimal': locales = 'de-CH'; break;
        case 'system': locales = undefined; break;
        case 'none': locales = 'en-US'; break;
      }
      const formatter = options => new Intl.NumberFormat(locales,
        style === 'none' ? { ...options, useGrouping: false } : options).format;
      const rounded = formatter({ maximumFractionDigits: 1 });
      this.num = value => Number.isFinite(value) ? rounded(value) : '—';
      this.fine = formatter({ maximumFractionDigits: 6 });
      this.ungrouped = formatter({ maximumFractionDigits: 6, useGrouping: false });
      this.limit = formatter({ maximumFractionDigits: 2 });
      this.busy = formatter({ maximumFractionDigits: 3 });
      // Preserve very small nonzero measurements without expanding them into long runs of zeros.
      const precise = formatter({ maximumSignificantDigits: 17 });
      this.metricNumber = value => {
        if (!value || Math.abs(value) >= .000001) return precise(value);
        const [mantissa, exponent] = value.toExponential().split('e');
        return precise(Number(mantissa)) + 'e' + exponent;
      };
    }

    shortFreq(hz) { return this.fine(hz / 1e6); }
    mhz(hz) { return Number.isFinite(hz) ? this.shortFreq(hz) + ' MHz' : '—'; }
    frequencyWidth(hz) {
      return hz >= 1e6 ? this.mhz(hz) : hz >= 1000 ? this.fine(hz / 1000) + ' kHz' : this.fine(hz) + ' Hz';
    }
    dbm(value) { return Number.isFinite(value) ? this.num(value) + ' dBm' : '—'; }
    duration(seconds) {
      return seconds >= 1 ? this.num(seconds) + ' s' : seconds >= .001
        ? this.num(seconds * 1000) + ' ms' : this.fine(seconds * 1e6) + ' μs';
    }
    gapText(count) { return this.num(count) + (count === 1 ? ' missing window' : ' missing windows'); }

    stamp(at, formatter = this.dated, fallback = '—') {
      if (!Number.isFinite(at) || Math.abs(at) > 8640000000000) return fallback;
      return formatter(new Date(at * 1000));
    }

    historyClock(first, last, now) {
      const current = this.stamp(now, this.dayAndOffset);
      const dated = this.stamp(first, this.dayAndOffset) !== current || this.stamp(last, this.dayAndOffset) !== current;
      const seconds = dated ? this.dated : this.short.format;
      const millis = dated ? this.precise : this.shortMillis;
      return { dated, format: at => this.stamp(at, Number.isInteger(at) ? seconds : millis) };
    }

    time = at => this.stamp(at, this.short.format);
  }
  function powerCaption(unit) {
    const reference = unit === 'dBFS' ? 'digital full scale'
      : unit === 'dBm' ? '0 dBm = 1 mW' : 'source-specific scale';
    return `${unit} per bin (${reference}). Frequency in MHz.`;
  }
  const stateNames = {
    fresh: 'Reporting', reporting: 'Reporting', observing: 'Monitoring', candidate: 'Checking a possible rise', elevated: 'Sustained rise', learning: 'Learning baseline',
    stale: 'Stale', waiting: 'No fresh observations', unavailable: 'Not accessible', no_interface: 'No Wi-Fi interface',
    no_iw: 'iw not available', unsupported: 'Linux Wi-Fi required', no_scanner: 'No Bluetooth scanner',
    not_setup: 'Bluetooth not configured', disabled: 'Disabled', partial: 'Partial cache check',
  };
  const stateName = state => stateNames[state] ?? 'Unknown';
  const surveyNames = new Map([
    ['sigmf', 'SigMF recording'], ['rtl_power', 'RTL-SDR CSV'], ['hackrf_sweep', 'HackRF CSV'],
    ['ath9k_ht40_lower', 'ath9k HT40 lower half'], ['ath9k_ht40_upper', 'ath9k HT40 upper half'],
    ['ath9k_fft', 'ath9k FFT recording'], ['ath10k_fft', 'ath10k FFT recording'],
  ]);
  const surveyName = backend => surveyNames.get(backend) ?? 'External survey';
  const pathScope = new Map([['core', 'Home Assistant'], ['ha', 'Home Assistant Bluetooth'], ['relay', 'External sender'], ['ha_entity', 'Home Assistant sensor'], ['ha_mesh', 'Home Assistant integration']]);
  const pathKind = new Map([
    ['wifi_inventory', 'Wi-Fi driver inventory'], ['wifi_interface', 'Wi-Fi interface state'], ['wifi_cache', 'Wi-Fi cache'], ['wifi_survey', 'Wi-Fi channel survey'],
    ['wifi_link', 'Wi-Fi link counters'], ['ble_cache', 'Bluetooth advertisement cache'], ['ble_scanner', 'Bluetooth scanner'], ['rf_power', 'Fixed-band RF power'],
    ['rf_survey', 'Measured RF survey'], ['radio_metrics', 'Radio readings'], ['ha_signal', 'Signal strength'],
    ['ha_signal_db', 'Relative level'], ['mesh_cache', 'Mesh diagnostics'],
  ]);
  const pathGroups = new Map([
    ['Wi-Fi', ['wifi_inventory', 'wifi_interface', 'wifi_cache', 'wifi_survey', 'wifi_link']],
    ['Bluetooth', ['ble_scanner', 'ble_cache']], ['Mesh', ['mesh_cache']],
    ['Spectrum', ['rf_power', 'rf_survey']], ['Sensors', ['ha_signal', 'ha_signal_db']], ['Radio links', ['radio_metrics']],
  ]);
  const pathState = new Map([
    ['reported', 'Reported'], ['waiting', 'Waiting for first check or report'], ['no_recent', 'No recent records'], ['no_data', 'No readings reported'],
    ['missing', 'Never reported'], ['stale', 'Stale'], ['unavailable', 'Not accessible'], ['unsupported', 'Unsupported here'],
    ['no_interface', 'No visible Wi-Fi interface'], ['no_iw', 'iw unavailable'], ['no_scanner', 'No Bluetooth scanner in Home Assistant'],
    ['not_setup', 'Bluetooth isn’t set up in Home Assistant'], ['disabled', 'Disabled'], ['partial', 'Partial check'],
    ['no_selected', 'No report selected'], ['not_configured', 'Not configured'], ['not_loaded', 'Integration not loaded'], ['loaded', 'Integration loaded'],
  ]);
  const pathLimits = new Map([
    ['wifi_inventory', 'The driver can list disabled channels. Open Wi-Fi for channel counts.'],
    ['wifi_interface', 'An enabled interface can still be idle.'],
    ['wifi_cache', 'The time shows the last cache check. Saved results can be older.'],
    ['wifi_survey', 'Each reading covers one channel. Open Wi-Fi to see its frequency.'],
    ['wifi_link', 'Compare retries with signal strength on the same connection.'],
    ['ble_cache', 'See Bluetooth history for recent signal readings.'],
    ['ble_scanner', 'The selected report can be older than the scanner check.'],
    ['mesh_cache', 'Home Assistant checked for updates. Device readings can be older.'],
    ['radio_metrics', 'No matching readings are available for this report.'],
    ['rf_power', 'Open Spectrum to check for gaps in the measured band.'],
    ['rf_survey', 'Open Surveys to see gaps in the recording or sweep.'],
  ]);
  function pathGuide(fmt, row, controller, options) {
    if (options?.labels.has(row)) {
      return 'Turn on “' + options.labels.get(row) + '” in Spectrum Observatory settings.';
    }
    if (options?.providers.has(row)) {
      const name = meshIntegration.get(row.family);
      return row.state === 'disabled' ? name + ' is disabled in Devices & services.'
        : name + ' isn’t set up in Home Assistant.';
    }
    if (row.state === 'disabled') {
      if (row.kind === 'rf_power' && row.scope === 'relay') return 'External receiver reports are off.';
      if (row.scope === 'core' && ['wifi_inventory', 'wifi_interface', 'wifi_link'].includes(row.kind)) return 'Nearby Wi-Fi is off.';
      return 'This source is disabled.';
    }
    if (row.state === 'not_configured') return 'This source hasn’t been set up.';
    if (row.state === 'missing') return 'Check that the receiver and its collector are running.';
    if (row.kind === 'mesh_cache' && row.state === 'stale' && row.at == null) return 'Checks paused. Wait for the next local cache check.';
    if (row.state === 'stale') return 'The reading expired. Check when the source last sent an update.';
    if (row.state === 'waiting' && row.kind === 'ha_signal' && row.scope === 'ha_entity') {
      if (disabledSignal(row)) return 'In Entities, filter by Disabled. A sensor needs to report dBm or dB to appear here.';
      return 'Look for signal sensors in Settings → Devices & services → Entities. Some are disabled by default. Reports can use dBm or dB.';
    }
    if (row.state === 'waiting') return 'The first update will appear here.';
    if (sensorKind(row) && !currentSignal(row)) return 'Check whether the source sensor is reporting signal strength to Home Assistant.';
    if (row.state === 'no_interface') return row.scope === 'relay'
      ? 'Check whether the relay can access its Wi-Fi adapter.'
      : 'Check whether Home Assistant can access the Wi-Fi adapter.';
    if (row.kind === 'wifi_inventory' && row.state === 'no_data') return '';
    if (row.state === 'no_scanner') return 'Check Settings → Connectivity → Bluetooth → Adapters.';
    if (row.state === 'not_setup') return 'Check Bluetooth in Settings → Devices & services.';
    if (row.kind === 'ble_scanner') {
      const auto = row.state === 'reported' && row.requested_mode === 'auto' && ['passive', 'active'].includes(row.mode)
        ? 'Auto can use active scans to get more details.' : '';
      const advice = row.scan_state === 'connecting' ? 'Scanning can pause during a connection. Check again when it ends.'
        : 'Scanning may have paused briefly. Check again after the next update.';
      if (scannerStopped(row)) return [auto, advice].filter(Boolean).join(' ');
      if (row.state === 'no_selected') return 'Home Assistant may have used another scanner’s report for the same device.';
      if (auto) return auto;
    }
    if (row.kind === 'wifi_interface' && row.counts?.down > 0) return 'At least one interface is turned off in the host settings.';
    if (row.kind === 'wifi_cache' && row.has_radio_times) return 'Wi-Fi totals cover the whole radio, even if several interfaces share it.';
    if (row.kind === 'wifi_cache' && row.has_survey === false) return 'No channel survey was available.';
    if (meshEntryGap(row)) {
      const states = entryStates(row);
      const has = key => states.some(([name]) => name === key);
      if (has('failed_unload')) return 'Home Assistant couldn’t unload an entry. It may still be running.';
      if (has('setup_error') || has('migration_error')) return 'Review the failed entry in Home Assistant.';
      if (has('setup_retry')) return 'Home Assistant will retry setup automatically.';
      if (has('setup_in_progress') || has('unload_in_progress')) return 'Home Assistant is updating the integration. Check again shortly.';
    }
    if (row.kind === 'mesh_cache' && row.family === 'matter_thread' && channelCounts(row).length) return 'Thread roles can change. They don’t tell you which border router or route a device uses.';
    if (row.kind === 'mesh_cache' && row.family === 'matter_wifi' && channelCounts(row).length) return 'The Wi-Fi version alone can’t tell you the current route or the fastest mode the radio supports.';
    const issue = meshServerIssue(row);
    if (issue) return issue.guide;
    if (meshUnavailable(row)) return 'Check Devices & services. Signal strength is unknown.';
    if (meshLimit(row)) {
      if (row.cache_limit === 'first_server') return 'Check the other servers in Matter.';
      if (row.cache_limit === 'devices') return 'Check that your controller is enabled in Z-Wave JS.';
      return 'Open the integration to check its devices.';
    }
    if (row.kind === 'mesh_cache' && row.state === 'not_loaded') return 'Check the integration in Settings → Devices & services.';
    if (controllerSettings(fmt, row).length) return 'Controller settings can change. They don’t tell you the range or actual transmit power.';
    if (row.kind === 'mesh_cache' && row.family === 'zigbee' && zigbeeSettings(fmt, row).length) return 'These settings apply to the coordinator. Open ZHA for device details.';
    if (controller?.some(group => group.kind === 'background')) return 'Channel numbers come from the driver. They don’t tell you the radio frequency.';
    if (controller?.some(group => group.kind === 'messages')) return 'These counts cover messages between the driver and the controller.';
    if (row.kind === 'mesh_cache' && row.family === 'thread_router') return 'A loaded integration can’t confirm reception. Check OpenThread Border Router in Devices & services.';
    return pathLimits.get(row.kind);
  }
  const pathTime = new Map([['check', 'Checked'], ['report', 'Sender checked'], ['sample', 'Measured'], ['survey_end', 'Survey ended'], ['ha_report', 'Received by Home Assistant'], ['cache_check', 'Cache checked']]);
  const wifiPaths = new Map([['nl80211', 'Linux kernel'], ['iw', 'Linux iw']]);
  const scanStates = new Map([['scanning', 'Scanning'], ['not_scanning', 'Not scanning'], ['connecting', 'Paused while connecting']]);
  const bleModes = new Map([['active', 'Active'], ['passive', 'Passive'], ['auto', 'Auto']]);

  function measurementList(className) {
    const list = element('dl', '');
    list.className = className;

    function field(name, value) {
      if (value == null || value === '') return;
      const pair = element('div', '');
      const reading = element('dd', '');
      reading.append(value);
      pair.append(element('dt', name), ' ', reading);
      list.append(pair, ' ');
      return pair;
    }

    return { list, field };
  }

  function connectableScanner(row) {
    return row.scope === 'ha' && row.source && row.connectable === true &&
      ['reported', 'no_selected', 'partial'].includes(row.state);
  }

  function scannerSlots(row) {
    return connectableScanner(row) &&
      boundedInt(row.connection_slots, 1, 0xffffffff) && boundedInt(row.free_slots, 0, row.connection_slots);
  }

  function scannerReadings(fmt, row, review, coverage) {
    const measured = scannerSignalCount(row, coverage);
    const latest = scannerSignal(row);
    const earlier = measured > 0 && !('selected_dbm' in row) && validScannerDbm(row.earlier_signal_dbm) &&
      Number.isFinite(row.earlier_signal_age_s) && row.earlier_signal_age_s > row.selected_age_s &&
      row.earlier_signal_age_s <= 60;
    const reportAge = seconds => review ? fmt.duration(seconds) : age(0, seconds);
    return {
      requested: bleModes.get(row.requested_mode),
      mode: bleModes.get(row.mode),
      activity: scanStates.get(row.scan_state),
      connectable: typeof row.connectable === 'boolean' ? row.connectable : undefined,
      slots: scannerSlots(row) ? fmt.num(row.free_slots) + ' of ' + fmt.num(row.connection_slots) : undefined,
      attempts: connectableScanner(row) && boundedInt(row.connection_attempts, 0, 0xffffffff)
        ? fmt.num(row.connection_attempts) : undefined,
      chosen: scannerCount(row) ? fmt.num(row.selected_count) : undefined,
      withSignal: measured !== undefined ? fmt.num(measured) : undefined,
      signalGap: measured !== undefined && measured < row.selected_count,
      missingLatest: measured > 0 && !latest,
      received: selectedScanner(row) ? reportAge(row.selected_age_s) : undefined,
      signal: latest ? fmt.metricNumber(row.selected_dbm) + ' dBm' : undefined,
      earlierSignal: earlier ? fmt.metricNumber(row.earlier_signal_dbm) + ' dBm' : undefined,
      earlierAge: earlier ? reportAge(row.earlier_signal_age_s) : undefined,
      tx: scannerTx(row) ? fmt.dbm(row.cached_tx_dbm) : undefined,
    };
  }

  const earlierSignalNote = when => when + ' · May be from a different device.';
  function scannerDetails(row, values, review = false) {
    const { list, field } = measurementList('scanner-details');
    if (!row.source) return list;
    field('Requested mode', values.requested);
    field('Mode at check', values.mode);
    field('Activity', values.activity ?? (values.mode ? 'Unknown' : undefined));
    if (values.connectable !== undefined) field('Connections', values.connectable ? 'Supported' : 'Advertisements only');
    field('Free slots at last check', values.slots);
    const count = (label, value) => field(label, value)?.classList.add('scanner-count');
    count('Connection attempts in progress', values.attempts);
    count('Reports chosen in the last minute', values.chosen);
    count('With signal strength', values.withSignal);
    if (values.received) field(review ? 'Report age at capture' : 'Report received', values.received).className = 'report-age';
    if (values.signal) field('Received signal', element('strong', values.signal));
    else if (values.missingLatest) field('Received signal', 'Missing from latest report');
    if (values.tx) {
      const tx = field('Device TX power', values.tx);
      tx.append(' ', element('dd', 'This saved value may be older than the report.'));
    }
    if (values.earlierSignal) {
      const earlier = field('Earlier signal', values.earlierSignal);
      earlier.className = 'scanner-earlier';
      const when = values.earlierAge + (review ? ' at capture' : '');
      earlier.append(' ', element('dd', earlierSignalNote(when)));
    }
    return list;
  }

  const scannerTypes = new Map([['usb', 'USB'], ['uart', 'UART'], ['remote', 'Remote']]);
  const scanningAtCheck = new Map([['scanning', 'Yes'], ['not_scanning', 'No'], ['connecting', 'Paused']]);
  const reportSelected = new Map([['reported', 'Yes'], ['no_selected', 'No'], ['partial', 'Unknown']]);

  function scannerArticle(row, details) {
    const card = element('article', '');
    const description = [bleTypes.get(row.scanner_type), pathState.get(row.state)].filter(Boolean);
    const status = element('p', description.join(' · '));
    status.className = 'muted subtle';
    card.append(element('h4', row.source), status);
    if (details.childElementCount) card.append(details);
    return card;
  }

  function scannerDisclosure(row, values) {
    const details = scannerDetails(row, values, true);
    if (!details.childElementCount) return scannerArticle(row, details);
    const card = element('details', '');
    const summary = element('summary', '');
    const title = element('span', row.source);
    const type = scannerTypes.get(row.scanner_type);
    if (type) title.append(element('span', type));
    const status = pathState.get(row.state);
    const slots = values.slots ? 'Free slots ' + values.slots
      : values.connectable === false ? 'Advertisements only' : values.connectable ? 'No slot count' : '';
    const line = element('span', '');
    const showStatus = (!values.activity && !slots) || row.state === 'partial';
    if (showStatus) line.append(element('span', status));
    const mode = runningScanMode(row);
    if (values.activity) line.append(element('span', mode ? values.mode + ' scan' : values.activity));
    else if (values.mode) line.append(element('span', 'Activity unknown'));
    if (slots) line.append(element(values.slots && row.free_slots > 0 ? 'strong' : 'span', slots));
    summary.append(title, line);
    card.append(summary);
    if (!showStatus) card.append(element('p', status));
    card.append(details);
    return card;
  }

  function scannerColumn(row, values) {
    return {
      ...values, source: row.source, adapter: scannerTypes.get(row.scanner_type),
      status: reportSelected.get(row.state), activity: scanningAtCheck.get(row.scan_state),
      uncertainField: row.state === 'partial' ? 'status' : null, paused: row.scan_state === 'connecting',
      connections: values.connectable === undefined ? undefined : values.connectable ? 'Yes' : 'No',
    };
  }

  function comparisonGrid(columns, fields) {
    const table = element('table', '');
    const header = table.createTHead().insertRow();
    header.append(Object.assign(element('th', 'Reading'), { scope: 'col' }));
    for (const column of columns) {
      const heading = Object.assign(element('th', column.source), { scope: 'col' });
      if (column.description) heading.setAttribute('aria-label', column.source + ' · ' + column.description);
      header.append(heading);
    }
    const body = table.createTBody();
    let missing = false;
    for (const [key, title] of fields) {
      if (!columns.some(values => values[key])) continue;
      const line = body.insertRow();
      line.append(Object.assign(element('th', title), { scope: 'row' }));
      for (const values of columns) {
        const cell = line.insertCell();
        cell.textContent = values[key] ?? '—';
        if (key === values.uncertainField) cell.className = 'unknown-report';
        if (!values[key]) {
          missing = true;
          cell.setAttribute('aria-label', 'Unavailable');
          cell.className = 'muted';
        }
      }
    }
    return { table, missing };
  }

  function scannerComparison(columns) {
    const showCounts = columns.every(column => column.chosen !== undefined);
    const { table, missing } = comparisonGrid(columns, [
      ['adapter', 'Adapter'], ['requested', 'Mode set'], ['mode', 'Mode at check'],
      ['activity', 'Scanning'], ['connections', 'Can connect'], ['slots', 'Free slots'],
      ['attempts', 'Attempts in progress'],
      showCounts ? ['chosen', 'Reports chosen'] : ['status', 'Report chosen'],
      ...(showCounts ? [['withSignal', 'With signal strength']] : []),
      ['received', 'Report age at capture'], ['signal', 'Received signal'], ['tx', 'Device TX power'],
      ['earlierSignal', 'Earlier signal'], ['earlierAge', 'Earlier report age'],
    ]);
    table.setAttribute('aria-labelledby', 'scanner-review-title');
    const notes = [];
    if (missing) notes.push('A dash means no reading.');
    if (showCounts) notes.push('Home Assistant chose one report per address in the last minute.');
    if (columns.some(column => column.missingLatest)) notes.push('The latest report can lack a signal reading even when earlier reports had one.');
    if (columns.some(column => column.uncertainField)) notes.push('Unknown means the check couldn’t confirm a report.');
    if (columns.some(column => column.mode) && columns.every(column => !column.activity)) {
      notes.push('Neither scanner reported whether it was scanning.');
    }
    if (columns.some(column => column.paused)) notes.push('Scanning paused while connecting.');
    if (columns.every(values => values.received) || columns.some(values => values.earlierSignal)) {
      notes.push('Reports may come from different devices.');
    }
    if (columns.some(values => values.tx)) notes.push('Saved TX power may be older than the report.');
    const comparison = element('div', '');
    comparison.className = 'scanner-comparison reading-comparison';
    comparison.append(table);
    if (notes.length) {
      const note = element('p', notes.join(' '));
      note.className = 'muted subtle';
      comparison.append(note);
    }
    return comparison;
  }
  const bleTypes = new Map([['usb', 'USB adapter'], ['uart', 'UART adapter'], ['remote', 'Remote Bluetooth scanner']]);
  const PREVIEW_SIZE = 3;
  const SETUP_PAGE_SIZE = 4;
  const meshNames = new Map([
    ['zigbee', 'Zigbee · ZHA'], ['zwave', 'Z-Wave JS'], ['matter', 'Matter diagnostics'],
    ['matter_thread', 'Matter · Thread'], ['matter_wifi', 'Matter · Wi-Fi'],
    ['matter_ethernet', 'Matter · Ethernet'], ['thread_router', 'Thread border router'],
  ]);
  const boundedInt = (n, min, max) => Number.isSafeInteger(n) && n >= min && n <= max;
  const rangeText = (fmt, pair, min, max) => Array.isArray(pair) && pair.length === 2
    && pair.every(n => boundedInt(n, min, max)) && pair[0] <= pair[1]
    ? pair[0] === pair[1] ? fmt.num(pair[0]) : `${fmt.num(pair[0])} to ${fmt.num(pair[1])}` : '';
  const partialMesh = row => row.kind === 'mesh_cache' &&
    ['loaded', 'reported', 'no_data', 'unavailable', 'partial'].includes(row.state) &&
    row.coverage === 'partial' && boundedInt(row.loaded, 1, 3) && boundedInt(row.eligible, row.loaded + 1, 4);
  const entryLabels = new Map([
    ['setup_retry', 'Retry scheduled'], ['setup_error', 'Setup failed'],
    ['migration_error', 'Migration failed'], ['failed_unload', 'Unload failed'],
    ['setup_in_progress', 'Starting'], ['unload_in_progress', 'Unloading'],
    ['not_loaded', 'Not loaded'], ['unknown', 'Unknown state'],
  ]);
  const meshEntryGap = row => row.kind === 'mesh_cache' && row.scope === 'ha_mesh' && meshNames.has(row.family) &&
    (row.state === 'not_loaded' || partialMesh(row));
  // Setup belongs to the integration. Matter can repeat it on several transports.
  const meshIntegration = new Map([
    ['zigbee', 'ZHA'], ['zwave', 'Z-Wave JS'], ['thread_router', 'OpenThread Border Router'],
    ['matter', 'Matter'], ['matter_wifi', 'Matter'], ['matter_thread', 'Matter'], ['matter_ethernet', 'Matter'],
  ]);
  const entryErrors = new Map([
    ['setup_error', (name, entries) => name + ' setup failed for ' + entries + '.'],
    ['migration_error', (name, entries) => name + ' migration failed for ' + entries + '.'],
    ['failed_unload', (name, entries) => 'Home Assistant couldn’t unload ' + entries + ' for ' + name + '.'],
  ]);
  function entryStates(row) {
    const pairs = row.entry_states;
    if (!meshEntryGap(row) || !Array.isArray(pairs) || !boundedInt(pairs.length, 1, 4)) return [];
    const seen = new Set();
    let total = 0;
    for (const pair of pairs) {
      if (!Array.isArray(pair) || pair.length !== 2 || !entryLabels.has(pair[0]) ||
          seen.has(pair[0]) || !boundedInt(pair[1], 1, 4)) return [];
      seen.add(pair[0]);
      total += pair[1];
    }
    if (total > 4 || (partialMesh(row) && total !== row.eligible - row.loaded)) return [];
    return pairs;
  }
  // Explain failures first, even when Home Assistant lists a pending retry first.
  const setupMessages = new Map([
    ['setup_error', entries => 'Setup failed for ' + entries + '.'],
    ['migration_error', entries => 'Home Assistant couldn’t migrate ' + entries + '.'],
    ['failed_unload', (entries, n) => 'Home Assistant couldn’t unload ' + entries + '. ' +
      (n === 1 ? 'It may still be running.' : 'They may still be running.')],
    ['setup_retry', (entries, n, afterFailure) => 'Home Assistant will retry setup for ' +
      (afterFailure && n === 1 ? 'another entry' : entries) + '.'],
    ['setup_in_progress', (entries, n) => entries + (n === 1 ? ' is starting.' : ' are starting.')],
    ['unload_in_progress', entries => 'Home Assistant is unloading ' + entries + '.'],
    ['not_loaded', (entries, n) => entries + (n === 1 ? ' hasn’t loaded.' : ' haven’t loaded.')],
    ['unknown', entries => 'No status for ' + entries + '.'],
  ]);
  function setupDescription(fmt, row) {
    const counts = new Map(entryStates(row));
    const sentences = [];
    for (const [key, describe] of setupMessages) {
      const n = counts.get(key);
      if (n) sentences.push(describe(fmt.num(n) + (n === 1 ? ' entry' : ' entries'), n, sentences.length > 0));
    }
    return sentences.join(' ');
  }
  const entryLabel = (fmt, [key, count]) => entryLabels.get(key) + ' (' + fmt.num(count) + ')';
  const entrySummary = (fmt, row) => entryStates(row).map(entry => entryLabel(fmt, entry)).join(' · ');
  const meshUnavailable = row => row.kind === 'mesh_cache' && row.scope === 'ha_mesh' &&
    row.state === 'unavailable' && ['matter', 'zwave', 'zigbee', 'thread_router'].includes(row.family);
  function meshServerAlias(row) {
    if (typeof row.source !== 'string') return '';
    return (row.family === 'matter' && /^Matter server [1-4]$/.test(row.source)) ||
      (row.family === 'zwave' && /^Controller [1-4]$/.test(row.source)) ? row.source : '';
  }
  const serverConnectionIssue = {
    key: 'connection', reason: 'No server connection',
    detail: alias => 'Home Assistant isn’t connected to ' + alias + '.',
    guide: 'Check the connection to the server. Signal strength is unknown.',
  };
  const matterListIssue = {
    key: 'inventory', reason: 'Device list unavailable',
    detail: alias => alias + ' didn’t return a device list.',
    guide: 'Open Matter to check your devices. The list may be incomplete.',
  };
  const zwaveDriverIssue = {
    key: 'driver', reason: 'Driver not ready',
    detail: alias => 'The driver for ' + alias + ' isn’t ready.',
    guide: 'Checks run every 30 seconds, even with the panel closed.',
  };
  function meshServerIssue(row) {
    if (!meshUnavailable(row) || !meshServerAlias(row)) return null;
    if (row.server_connected === false) return serverConnectionIssue;
    if (row.family === 'zwave' && row.driver_not_ready === true) return zwaveDriverIssue;
    return row.family === 'matter' && row.node_list_unavailable === true ? matterListIssue : null;
  }
  function meshOutage(row) {
    if (!meshUnavailable(row)) return null;
    const alias = meshServerAlias(row);
    const issue = meshServerIssue(row);
    const integration = meshIntegration.get(row.family);
    const name = alias && row.family === 'zwave' ? 'Z-Wave JS · ' + alias : alias || integration;
    // Both the source and the symptom must still match after the next refresh.
    const key = row.family + ':' + alias + ':' + (issue?.key ?? 'cache');
    const revision = alias && row.outage_revision !== undefined ? observationRevision(row.outage_revision) ?? null : undefined;
    return { key, name, alias, revision, integration, reason: issue?.reason ?? 'Cache unavailable',
      detail: issue?.detail(alias) ?? 'Home Assistant couldn’t read the saved reports' + (alias ? ' from ' + alias : '') + '.' };
  }
  function meshLimit(row) {
    if (row.kind !== 'mesh_cache' || row.scope !== 'ha_mesh' || row.state !== 'partial' ||
        !['matter', 'zigbee', 'thread_router', 'zwave'].includes(row.family)) return '';
    switch (row.cache_limit) {
      case 'registry': return 'More than 8 integration entries, including disabled entries';
      case 'enabled_entries': return 'More than 4 enabled integration entries';
      case 'gateways': return row.family === 'zigbee' ? 'More than one loaded ZHA gateway' : '';
      case 'first_server': return row.family === 'matter' ? 'Only the first Matter server to load is included.' : '';
      case 'devices': return row.family === 'zwave' ? 'No controller found among the first 256 registered devices.' : '';
      case 'nodes': return row.family === 'matter' ? 'More than 256 nodes on this server'
        : row.family === 'zigbee' ? 'More than 256 devices in the ZHA cache' : '';
      case 'endpoints': return row.family === 'matter' ? 'More than 4,096 endpoints on this server' : '';
      default: return '';
    }
  }
  const meshSetup = (fmt, row) => row.kind === 'mesh_cache' && row.scope === 'ha_mesh' && meshNames.has(row.family) &&
    (Boolean(meshServerIssue(row)) || Boolean(meshLimit(row)) || row.state === 'not_loaded' || (row.family === 'thread_router' && row.state === 'loaded' && boundedInt(row.routers, 1, 4)) ||
      (row.state === 'no_data' && (zigbeeSettings(fmt, row).length > 0 || controllerSettings(fmt, row).length > 0)));
  const backgroundStatus = new Map([
    ['no_signal', 'no signal detected'], ['saturated', 'receiver saturated'], ['unavailable', 'unavailable'],
  ]);
  function channelPairs(input, valid) {
    const pairs = new Map();
    if (Array.isArray(input)) for (const pair of input.slice(0, 4)) {
      if (Array.isArray(pair) && pair.length === 2 && boundedInt(pair[0], 0, 3) && valid(pair[1])) {
        pairs.set(pair[0], pair[1]);
      }
    }
    return pairs;
  }
  function controllerSettings(fmt, row) {
    const info = row.controller_info;
    if (row.kind !== 'mesh_cache' || row.scope !== 'ha_mesh' || row.family !== 'zwave' ||
        !['reported','no_data'].includes(row.state) || typeof row.source !== 'string' ||
        !/^Controller [1-4]$/.test(row.source) || !info || typeof info !== 'object' || Array.isArray(info)) return [];
    const settings = [];
    if (typeof info.long_range === 'boolean') settings.push(['Long Range', info.long_range ? 'supported' : 'unsupported']);
    if (info.long_range === true) {
      if (info.channel === 0) settings.push(['Long Range channel', 'unavailable in configured region']);
      if (info.channel === 1 || info.channel === 2) settings.push(['Long Range channel', info.channel === 1 ? 'A' : 'B']);
      if (info.channel === 255 && info.auto_channel === true) settings.push(['Long Range channel', 'Auto']);
      else if (typeof info.auto_channel === 'boolean') settings.push(['Auto selection', info.auto_channel ? 'supported' : 'unsupported']);
      const limit = info.max_tx_dbm;
      if (Number.isFinite(limit) && limit >= -10 && limit <= 30 && Number.isInteger(limit * 10)) {
        settings.push(['Long Range transmit limit', fmt.num(limit) + ' dBm']);
      }
      if (boundedInt(info.lr_bytes, 1, 255)) settings.push(['Long Range payload limit', fmt.num(info.lr_bytes) + ' bytes']);
    }
    if (boundedInt(info.explorer_bytes, 1, 255)) settings.push(['Explorer payload limit', fmt.num(info.explorer_bytes) + ' bytes']);
    return settings;
  }
  function appendControllerSettings(item, settings) {
    if (!settings.length) return;
    const list = element('dl', '');
    list.className = 'controller-settings';
    list.setAttribute('aria-label', 'Saved controller settings');
    for (const [label, value] of settings) {
      list.append(element('dt', label), ' ', element('dd', value));
    }
    item.append(list);
  }
  function controllerGroups(fmt, row) {
    if (row.state !== 'reported') return [];
    const groups = [];
    function counts(title, fields) {
      const pairs = fields.filter(([key]) => boundedInt(row[key], 0, Number.MAX_SAFE_INTEGER))
        .map(([key, name]) => [name, fmt.num(row[key])]);
      if (pairs.length) groups.push({ kind: 'messages', title, pairs });
    }
    const radio = channelPairs(row.background_dbm, n => boundedInt(n, -128, 124));
    const averages = channelPairs(row.background_average_dbm, n => Number.isFinite(n) && n >= -128 && n <= 124);
    const statuses = channelPairs(row.background_status, code => backgroundStatus.has(code));
    const channels = [], slots = [];
    for (let slot = 0; slot < 4; slot++) {
      if (!statuses.has(slot) && !radio.has(slot)) continue;
      slots.push(slot);
      const label = 'Channel ' + fmt.num(slot);
      if (statuses.has(slot)) {
        channels.push([label, backgroundStatus.get(statuses.get(slot))]);
      } else {
        const estimate = averages.has(slot) ? 'Estimated average ' + fmt.num(averages.get(slot)) + ' dBm' : '';
        channels.push([label, fmt.num(radio.get(slot)) + ' dBm', estimate]);
      }
    }
    if (channels.length) {
      const updated = boundedInt(row.background_updated_ms, 1e12, 1e13 - 1)
        ? 'Driver update ' + fmt.stamp(row.background_updated_ms / 1000) : '';
      groups.push({ kind: 'background', title: 'Saved background signal', pairs: channels, slots, updated });
    }
    counts('Controller messages', [
      ['rx', 'Received'], ['tx', 'Sent'], ['dropped_rx', 'Dropped on receipt'], ['dropped_tx', 'Couldn’t send'],
    ]);
    counts('Controller link errors', [
      ['nak', 'Rejected messages'], ['can', 'Message collisions'], ['timeout_ack', 'No acknowledgement'],
      ['timeout_response', 'Response timeouts'], ['timeout_callback', 'Callback timeouts'],
    ]);
    return groups;
  }

  function appendControllerReport(parent, fmt, row, groups = controllerGroups(fmt, row)) {
    for (const {title, pairs, updated} of groups) {
      const { list, field } = measurementList('controller-values');
      list.setAttribute('aria-label', title);
      for (const [name, value, estimate] of pairs) {
        const pair = field(name, value);
        if (estimate) pair.append(' ', element('dd', estimate));
      }
      parent.append(Object.assign(element('div', title), { className: 'controller-heading' }), list);
      if (updated) parent.append(element('small', updated));
    }
    if (groups.some(group => group.kind === 'messages')) {
      parent.append(element('small', 'Counts start at the last driver restart or reset. They describe the controller link and can’t measure wireless packet loss.'));
    }
    const settings = controllerSettings(fmt, row);
    if (settings.length) parent.append(element('small', 'Saved controller settings'));
    appendControllerSettings(parent, settings);
  }
  const zigbeeNetworkChannel = row => row.family === 'zigbee' && ['reported', 'no_data'].includes(row.state) &&
    boundedInt(row.network_channel, 11, 26) ? row.network_channel : undefined;
  function zigbeeSettings(fmt, row) {
    if (row.family !== 'zigbee' || !['reported', 'no_data'].includes(row.state)) return [];
    const settings = [];
    const channel = zigbeeNetworkChannel(row);
    if (channel !== undefined) settings.push('Network channel ' + fmt.num(channel));
    if (boundedInt(row.tx_power_dbm, -10, 20)) settings.push('Transmit setting ' + fmt.num(row.tx_power_dbm) + ' dBm');
    return settings;
  }
  function zigbeeRoles(fmt, row) {
    const roles = row.device_roles;
    if (row.family !== 'zigbee' || row.state !== 'reported' || !roles || typeof roles !== 'object' ||
        Array.isArray(roles) || Object.keys(roles).length !== 3) return null;
    const {routers, end_devices: ends, unknown} = roles;
    if (![routers, ends, unknown].every(n => boundedInt(n, 0, 256)) || !(routers || ends)) return null;
    const counts = [];
    if (rangeText(fmt, row.rssi_dbm, -128, 0)) counts.push(row.rssi_reports);
    if (rangeText(fmt, row.lqi, 0, 255)) counts.push(row.lqi_reports);
    const total = routers + ends + unknown;
    if (!counts.length || !counts.every(n => boundedInt(n, 1, total)) ||
        total > Math.min(256, counts.reduce((sum, n) => sum + n, 0))) return null;
    const groups = [['Routers', routers], ['End devices', ends], ['Unclassified', unknown]].filter(([, n]) => n);
    return { total, groups, heading: 'Devices with readings · ' + fmt.num(total) };
  }
  function zigbeeRoleSummary(fmt, row) {
    const roles = zigbeeRoles(fmt, row);
    return roles ? [roles.heading, ...roles.groups.map(([label, count]) => label + ' ' + fmt.num(count))] : [];
  }
  const wifiVersionNames = ['a', 'b', 'g', 'n', 'ac', 'ax', 'ah'];
  const threadRoleNames = [null, 'Unassigned', 'Sleepy end device', 'End device', 'Router-eligible end device', 'Router', 'Leader'];
  function channelCounts(row) {
    const wifi = row.family === 'matter_wifi';
    const pairs = wifi ? row.wifi_versions : row.thread_roles;
    if ((!wifi && row.family !== 'matter_thread') || row.state !== 'reported' ||
        !boundedInt(row.channel_reports, 1, 256) || !Array.isArray(row.channels) ||
        !boundedInt(row.channels.length, 1, 16) ||
        !row.channels.every(ch => wifi ? boundedInt(ch, 1, 65534) : boundedInt(ch, 11, 26)) ||
        !Array.isArray(pairs) || pairs.length > (wifi ? 7 : 6)) return [];
    let last = wifi ? -1 : 0;
    for (const pair of pairs) {
      if (!Array.isArray(pair) || pair.length !== 2 ||
          !boundedInt(pair[0], last + 1, 6) ||
          !boundedInt(pair[1], 1, row.channel_reports)) return [];
      last = pair[0];
    }
    return pairs;
  }
  function matterChannelSignals(row, pairs, truncated, total) {
    const groups = row.channel_rssi_dbm, range = row.rssi_dbm, reports = row.rssi_reports;
    if (row.family !== 'matter_wifi' || row.scope !== 'ha_mesh' || !Array.isArray(groups) ||
        groups.length > pairs.length || !boundedInt(reports, 1, 256) ||
        !Array.isArray(range) || range.length !== 2 ||
        !boundedInt(range[0], -120, 0) || !boundedInt(range[1], range[0], 0)) return;
    const counts = new Map(pairs);
    const signals = new Map();
    let previous = 0, paired = 0;
    for (const group of groups) {
      if (!Array.isArray(group) || group.length !== 4) return;
      const [ch, count, low, high] = group;
      if (!counts.has(ch) || ch <= previous || !boundedInt(count, 1, Math.min(counts.get(ch), reports)) ||
          !boundedInt(low, range[0], range[1]) || !boundedInt(high, low, range[1])) return;
      signals.set(ch, { count, range: [low, high] });
      paired += count;
      previous = ch;
    }
    if (!truncated && paired > reports + pairs.reduce((sum, pair) => sum + pair[1], 0) - total) return;
    return signals;
  }
  function channelDistribution(row, channels) {
    const pairs = row.channel_nodes;
    const total = row.channel_reports;
    const truncated = row.channels_truncated === true;
    if (channels.length !== row.channels.length || !boundedInt(total, 1, 256) ||
        (truncated && (row.family !== 'matter_wifi' || channels.length !== 16))) return;
    if (channels.length === 1) {
      const channel = channels[0];
      const signals = matterChannelSignals(row, [[channel, total]], false, total);
      if (!signals) return;
      const match = signals.get(channel);
      // The usual single-channel report already shows the exact same values.
      const compact = match && match.count === row.rssi_reports && match.count === total &&
        match.range.every((value, i) => value === row.rssi_dbm[i]);
      return { single: true, compact, total, signals, pairs: [[channel, total]] };
    }
    if (!Array.isArray(pairs) || pairs.length !== channels.length) return;
    let sum = 0;
    for (const [i, pair] of pairs.entries()) {
      if (!Array.isArray(pair) || pair.length !== 2 || pair[0] !== channels[i] ||
          (i && channels[i] <= channels[i - 1]) || !boundedInt(pair[1], 1, total)) return;
      sum += pair[1];
    }
    if (truncated ? sum >= 4096 : sum < total || sum > 4096) return;
    return { pairs, total, truncated, overlap: sum > total, signals: matterChannelSignals(row, pairs, truncated, total) };
  }
  const meshMeasurements = (fmt, row) => {
    if (row.family === 'thread_router' && row.state === 'loaded' && boundedInt(row.routers, 1, 4)) return [{ text: `${fmt.num(row.routers)} loaded OTBR ${row.routers === 1 ? 'entry' : 'entries'}` }];
    if (row.state !== 'reported') return [];
    const values = [];
    function add(text, count, term, channels) {
      const unit = row.family === 'zigbee' ? 'device' : 'node';
      const nodes = boundedInt(count, 1, 256) ? fmt.num(count) + ' ' + unit + (count === 1 ? '' : 's') : '';
      values.push({ text, nodes, term, channels, distribution: channels && channelDistribution(row, channels) });
    }
    if (['matter_thread', 'matter_wifi'].includes(row.family) && Array.isArray(row.channels)) {
      const wifi = row.family === 'matter_wifi';
      const channels = row.channels.slice(0, 16).filter(ch => wifi ? boundedInt(ch, 1, 65534) : boundedInt(ch, 11, 26));
      const more = wifi && row.channels_truncated === true ? ' and more' : '';
      if (channels.length) add(`${channels.length === 1 ? 'Channel' : 'Channels'} ${channels.map(fmt.num).join(', ')}${more}`, row.channel_reports, 'channel', channels);
    }
    if (['zigbee', 'matter_wifi'].includes(row.family)) {
      const rssi = rangeText(fmt, row.rssi_dbm, row.family === 'zigbee' ? -128 : -120, 0);
      const lqi = rangeText(fmt, row.lqi, 0, 255);
      if (rssi) add(`Signal ${rssi} dBm`, row.rssi_reports, 'signal');
      if (row.family === 'zigbee' && lqi) add('Link quality ' + lqi, row.lqi_reports, 'quality');
      if (row.family === 'matter_wifi') {
        const lost = rangeText(fmt, row.beacons_lost, 0, 0xfffffffe);
        const received = rangeText(fmt, row.beacons_received, 0, 0xfffffffe);
        if (lost) add('Beacons lost ' + lost, row.beacons_lost_reports, 'beacons');
        if (received) add('Beacons received ' + received, row.beacons_received_reports, 'beacons');
        for (const [code, count] of channelCounts(row)) add('Wi-Fi 802.11' + wifiVersionNames[code], count, 'standard');
      }
    } else if (row.family === 'matter_thread') {
      const errors = rangeText(fmt, row.cca_errors, 0, 0xffffffff);
      if (errors && boundedInt(row.cca_reports, 1, 256)) add('Failed channel checks ' + errors, row.cca_reports, 'cca');
      const busy = rangeText(fmt, row.busy_errors, 0, 0xffffffff);
      const fcs = rangeText(fmt, row.fcs_errors, 0, 0xffffffff);
      if (busy) add('Busy channel errors ' + busy, row.busy_reports, 'busy');
      if (fcs) add('Frame check failures ' + fcs, row.fcs_reports, 'fcs');
      for (const [code, count] of channelCounts(row)) add('Role · ' + threadRoleNames[code], count, 'role' + code);
    } else if (row.family === 'matter_ethernet' && boundedInt(row.wired_reports, 1, 256)) {
      add('Wired traffic counter', row.wired_reports, 'wired');
    }
    return values;
  };
  function channelSignalLine(fmt, match, count) {
    const line = element('small', '');
    line.className = 'channel-signal';
    if (!match) {
      line.textContent = 'No matching signal reading';
      return line;
    }
    const { range, count: contributors } = match;
    const share = (contributors < count ? fmt.num(contributors) + ' of ' : '') +
      fmt.num(count) + (count === 1 ? ' node' : ' nodes');
    line.append(element('span', rangeText(fmt, range, -120, 0) + ' dBm'), ' ', element('span', share));
    return line;
  }
  function appendChannelBars(parent, fmt, { pairs, total, truncated, overlap, signals, single }, nodes) {
    if (single) {
      parent.append(channelSignalLine(fmt, signals.get(pairs[0][0]), total));
      return;
    }
    const bars = element('ul', '');
    bars.className = 'bar-list matter-channels';
    bars.setAttribute('aria-label', 'Nodes by channel');
    for (const [channel, count] of pairs) {
      const bar = meterRow('Channel ' + fmt.num(channel), count, total, fmt.num(count));
      bar.querySelector('meter').setAttribute('aria-valuetext', fmt.num(count) + ' of ' + nodes);
      if (signals?.size) bar.append(channelSignalLine(fmt, signals.get(channel), count));
      bars.append(bar);
    }
    parent.append(bars);
    if (signals && !signals.size) parent.append(element('small', 'No signal readings match these channels.'));
    if (truncated) parent.append(element('small', 'Only the first 16 channels are shown.'));
    if (overlap) parent.append(element('small', 'A node can appear on more than one channel.'));
  }
  function appendMeshReadings(parent, fmt, readings, terms) {
    for (const { text, nodes, term, distribution } of readings) {
      const wrap = distribution && !distribution.compact && parent.localName === 'ul';
      const target = wrap ? element('li', '') : parent;
      const reading = element(target.localName === 'ul' ? 'li' : 'span', distribution && !distribution.single ? 'By channel' : text);
      if (distribution?.signals) terms?.add('channelSignal');
      if (term) terms?.add(term);
      if (nodes) {
        terms?.add('nodes');
        reading.className = 'node-reading';
        reading.append(element('small', ' ' + nodes));
      }
      target.append(reading);
      if (distribution && !distribution.compact) appendChannelBars(target, fmt, distribution, nodes);
      if (wrap) parent.append(target);
    }
  }

  function updateGuide(guide, list) {
    guide.hidden = !list.childElementCount;
    if (guide.hidden) guide.open = false;
    guide.querySelector('div').replaceChildren(list);
  }

  function zigbeeGuide(guide, terms) {
    const { list, field } = measurementList('link-terms');
    if (terms.has('nodes')) field('Device counts', 'Each line counts the devices that supplied that reading. A device can supply more than one reading.');
    if (terms.has('signal')) field('Signal', 'Received signal strength (RSSI) can describe just one hop. On the same radio, −60 dBm is stronger than −80 dBm.');
    if (terms.has('quality')) field('Link quality', 'Radios calculate the link quality indicator (LQI) differently. Compare readings from the same radio over time.');
    if (terms.has('roles')) field('Devices with readings', 'The chart counts each device once. Routers pass messages along. End devices rely on a parent to do that.');
    if (terms.has('power')) field('Transmit setting', 'This is the power set on the coordinator. It doesn’t tell you how much power reached a device.');
    updateGuide(guide, list);
  }

  function matterGuide(guide, terms) {
    const { list, field } = measurementList('link-terms');
    if (terms.has('nodes')) field('Node counts', 'Each line counts the nodes that supplied that reading. A bridge can report several values and count once. Don’t add the counts together.');
    if (terms.has('channel')) field('Channel', 'A channel number alone may not identify the frequency band.');
    if (terms.has('channelSignal')) field('Signal by channel', 'A signal appears under a channel only when the same endpoint reported both. They can update at different times. The overall signal range also includes readings without a matching channel.');
    if (terms.has('signal')) field('Signal', 'On the same radio, −60 dBm is stronger than −80 dBm.');
    if (terms.has('beacons')) field('Beacons', 'Wi-Fi access points send regular announcements. Devices count how many they received or missed.');
    if (terms.has('standard')) field('Wi-Fi standard', 'The 802.11 version a device reported. It may support others too.');
    if (terms.has('cca')) field('Failed channel checks', 'The radio checked before sending and found the channel busy. This check is called clear channel assessment (CCA).');
    if (terms.has('busy')) field('Busy channel errors', 'The radio couldn’t send because the channel stayed busy.');
    if (terms.has('fcs')) field('Frame check failures', 'The receiver dropped frames that failed the frame check sequence (FCS) test.');
    const roles = [
      null, 'The device didn’t have a role when it reported.',
      'This device wakes up to check for messages, then goes back to sleep.',
      'This device relies on a parent to pass messages along.',
      'This device can become a router if the network needs one.',
      'A router passes messages between devices.',
      'The leader manages the routers in its part of the network.',
    ];
    roles.forEach((meaning, code) => {
      if (terms.has('role' + code)) field(threadRoleNames[code], meaning);
    });
    if (terms.has('wired')) field('Ethernet', 'These nodes reported wired traffic counters. Ethernet gives no radio readings.');
    if (['beacons', 'cca', 'busy', 'fcs'].some(term => terms.has(term))) field('Reading the totals', 'Counters can reset at different times or come from different devices. You can’t use these totals to calculate packet loss.');
    updateGuide(guide, list);
  }

  const meshReadings = (fmt, row) => meshMeasurements(fmt, row).map(({ text, nodes }) =>
    nodes ? text + ' · ' + nodes : text);
  const currentMesh = (fmt, row, controller) => row.kind === 'mesh_cache' && row.scope === 'ha_mesh' &&
    row.state === 'reported' && (row.family === 'zwave' ? controller ?? controllerGroups(fmt, row) : meshMeasurements(fmt, row)).length > 0;
  const meshReports = (fmt, paths) => paths?.filter(row => currentMesh(fmt, row)) ?? [];
  const setupReports = (fmt, paths) => paths?.filter(row => meshSetup(fmt, row)) ?? [];
  const hasEntryError = row => entryStates(row).some(([key]) => entryErrors.has(key));
  // One integration error can repeat on server rows across a page boundary.
  function focusedSetupIndex(list, rows) {
    const link = list.getRootNode().activeElement;
    if (!list.contains(link) || !link.matches('.mesh-action')) return -1;
    const { issue, source } = link.closest('li').dataset;
    if (issue) return rows.findIndex(row => meshOutage(row)?.key === issue);
    const families = link.dataset.families.split(' ');
    return rows.findIndex(row => families.includes(row.family) && (hasEntryError(row) || meshLimit(row)) &&
      (!source || meshServerAlias(row) === source));
  }
  const entryProgress = (fmt, row) => fmt.num(row.loaded) + ' of ' + fmt.num(row.eligible) + ' entries loaded';
  const meshCoverage = (fmt, row) => [
    meshServerIssue(row)?.reason,
    meshLimit(row),
    partialMesh(row) ? 'Partial coverage · ' + entryProgress(fmt, row) : '',
    entrySummary(fmt, row),
  ].filter(Boolean).join(' · ');
  function meshStatus(fmt, paths, count) {
    const outages = new Map();
    const failures = new Set();
    let limited = false, pending = false, partial = false;
    for (const row of paths) {
      if (row.kind !== 'mesh_cache' || row.scope !== 'ha_mesh') continue;
      const outage = meshOutage(row);
      if (outage) outages.set(outage.key, outage);
      if (meshLimit(row)) limited = true;
      if (!meshEntryGap(row)) continue;
      pending = true;
      if (partialMesh(row)) partial = true;
      for (const [key, n] of entryStates(row)) {
        const describe = entryErrors.get(key);
        if (describe) failures.add(describe(meshIntegration.get(row.family), fmt.num(n) + (n === 1 ? ' entry' : ' entries')));
      }
    }
    const gaps = [];
    if (limited) gaps.push('Some checks were skipped.');
    const failed = failures.size > 0;
    if (failed) gaps.push(...failures);
    else if (pending) gaps.push('Some entries have not loaded.');
    const reports = count ? fmt.num(count) + (count === 1 ? ' diagnostic report' : ' diagnostic reports') : '';
    if ((gaps.length || outages.size) && (reports || limited || partial)) gaps.unshift('Partial coverage.');
    const message = gaps.join(' ') || (reports || outages.size ? '' : 'No readings reported');
    return { reports, message, limited, pending, failed, outages };
  }
  const radioMetrics = [
    ['rssi_dbm', 'RSSI', ' dBm', -180, 50], ['snr_db', 'SNR', ' dB', -100, 150],
    ['noise_dbm', 'Noise', ' dBm', -220, 50], ['lqi', 'LQI', '', 0, 255],
    ['busy_pct', 'Busy', '%', 0, 100], ['retry_pct', 'Retries', '%', 0, 100], ['loss_pct', 'Loss', '%', 0, 100],
  ];
  function radioReadings(fmt, values, hasWindow) {
    return radioMetrics.filter(([key, , unit, low, high]) => (unit !== '%' || hasWindow) &&
      Number.isFinite(values?.[key]) && values[key] >= low && values[key] <= high)
      .map(([key, label, unit]) => ({ key, value: values[key], text: label + ' ' + fmt.metricNumber(values[key]) + unit }));
  }
  const metricText = (fmt, values, seconds) =>
    radioReadings(fmt, values, validWindow(seconds)).map(reading => reading.text).join(' · ');
  const radioID = value => typeof value === 'string' && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}$/.test(value);
  function matchingBandButton(list, origin) {
    const matches = Array.from(list.querySelectorAll('button[data-band]')).filter(button =>
      button.dataset.radio === origin.dataset.radio && button.dataset.band === origin.dataset.band);
    return matches.length === 1 ? matches[0] : null;
  }

  function visibleRadioButton(container, key) {
    return Array.from(container.querySelectorAll('button[data-radio-key]'))
      .find(button => button.dataset.radioKey === key && !button.closest('[hidden]'));
  }
  function radioButton(report, includeLabel = false) {
    const label = report.id + ' · ' + report.medium;
    const button = element('button', includeLabel ? label : report.id);
    button.type = 'button';
    button.dataset.radioKey = report.key;
    button.setAttribute('aria-label', 'View readings for ' + label);
    return button;
  }

  // radioReports has already removed duplicate sources. Reuse only
  // mounted rows for the same source and medium, never a former index.
  function radioItems(list, reports, tag, active, update) {
    const mounted = new Map(Array.from(list.children, item => [item.dataset.key, item]));
    const items = reports.map(report => {
      let item = mounted.get(report.key);
      if (!item) {
        item = element(tag, '');
        item.dataset.key = report.key;
      }
      update(item, report);
      return item;
    });
    orderRows(list, items, active?.closest(tag));
  }

  function radioLines(parent, tag, lines) {
    while (parent.childElementCount > lines.length) parent.lastElementChild.remove();
    lines.forEach((text, index) => {
      const line = parent.children[index];
      if (!line) parent.append(element(tag, text));
      else if (line.textContent !== text) line.textContent = text;
    });
  }

  function radioPreview(item, report) {
    if (!item.childElementCount) {
      item.append(radioButton(report, true), element('small', ''), element('div', ''));
    }
    radioLines(item.children[1], 'span', [...report.channel, ...report.timing]);
    radioLines(item.lastElementChild, 'span', report.readings.map(reading => reading.text));
  }

  function radioRow(tr, report, headers) {
    if (!tr.cells.length) {
      tr.tabIndex = -1;
      headers.forEach(() => tr.insertCell().append(element('div', '')));
      labelTableRow(tr, headers);
    }
    tr.toggleAttribute('data-current-radio', report.fresh);
    const cells = [[report.id], [report.medium], report.channel, report.readings.map(reading => reading.text),
      report.fresh ? report.timing : ['Stale', ...report.timing]];
    cells.forEach((lines, index) => {
      radioLines(tr.cells[index].firstElementChild, 'div', lines.length ? lines : ['—']);
    });
  }

  const validChannel = (center, width) => boundedInt(center, 1, 1e12) && boundedInt(width, 1, 2e12) &&
    width < 2 * center && 2 * center + width <= 2e12;
  const validWindow = seconds => Number.isFinite(seconds) && seconds >= .001 && seconds <= 300;

  function reportBand(fmt, { center_hz: center, bandwidth_hz: width }) {
    if (!boundedInt(center, 1, 1e12)) return 'Band unknown';
    if (!validChannel(center, width)) return 'Center ' + fmt.mhz(center) + ' · Width unknown';
    const low = center - width / 2, high = center + width / 2;
    // Six places in MHz preserve whole hertz. An odd width has half-Hz edges.
    return width % 2 || width < 1000 ? fmt.fine(low) + ' – ' + fmt.fine(high) + ' Hz'
      : fmt.shortFreq(low) + ' – ' + fmt.shortFreq(high) + ' MHz';
  }

  function reportWindow(fmt, seconds) {
    if (!validWindow(seconds)) return '';
    const nanos = Math.round(seconds * 1e9);
    if (seconds < 1 && nanos / 1e9 === seconds) return fmt.fine(nanos / 1e6) + ' ms';
    return fmt.metricNumber(seconds) + ' s';
  }

  function radioReports(fmt, data) {
    if (!Array.isArray(data.radio_sources)) return [];
    const reports = [];
    for (const row of data.radio_sources.slice(0, 8)) {
      if (!radioID(row?.id) || !radioID(row.medium) || !Number.isFinite(row.measured_at) ||
          !['fresh', 'stale'].includes(row.state)) continue;
      const fresh = row.state === 'fresh';
      const center = row.center_hz;
      const width = row.bandwidth_hz;
      const channel = [];
      if (fresh && boundedInt(center, 1, 1e12)) {
        channel.push(fmt.mhz(center));
        if (validChannel(center, width)) {
          const label = fmt.frequencyWidth(width);
          channel.push(label + ' wide');
        }
      }
      const duration = fresh ? reportWindow(fmt, row.window_s) : '';
      const readings = fresh ? radioReadings(fmt, row.metrics, !!duration) : [];
      if (fresh && !readings.length) continue;
      const windowLabel = duration ? duration + ' window' : '';
      const timing = [age(row.measured_at, data.at), windowLabel].filter(Boolean);
      reports.push({ id: row.id, medium: row.medium, measuredAt: row.measured_at,
        key: row.id + '/' + row.medium, fresh, channel, readings, timing, windowLabel });
    }
    // The relay contract permits one aggregate per source. Never guess which duplicate to open.
    const ids = new Set();
    const duplicates = new Set();
    for (const { id } of reports) {
      if (ids.has(id)) duplicates.add(id);
      ids.add(id);
    }
    return reports.filter(report => !duplicates.has(report.id));
  }
  const contextReasons = new Map([
    ['matched', 'Time and frequency match'],
    ['expired', 'Report expired'],
    ['future_end', 'Reported end time is after this check'],
    ['unknown_window', 'No reported time window'],
    ['unknown_band', 'Incomplete frequency range'],
    ['outside_window', 'Rise outside the time window'],
    ['outside_band', 'Event frequency outside the channel'],
  ]);
  function reportCount(fmt, name, count) {
    if (name && count === 1) return name;
    return `${name ?? 'Unknown status'} (${fmt.num(count)} ${count === 1 ? 'report' : 'reports'})`;
  }
  const utcStamp = (at, fallback = 'Time unknown') => Number.isFinite(at) && Math.abs(at) <= 8640000000000
    ? new Date(at * 1000).toISOString().replace('T', ' ').replace('Z', ' UTC') : fallback;
  const hasEvidence = row => typeof row.evidence_id === 'string' && row.evidence_id.length === 32 && /^[a-f0-9]+$/.test(row.evidence_id);
  // _RecordedRise.event_data() is fixed at detection. Compare everything
  // the snapshot supplied, including explicit nulls. Older snapshots can
  // omit capture fields, and radio_context is recomputed at export time.
  const recordedFields = [
    'received_at', 'receiver_coverage', 'power_db', 'baseline_db', 'unit',
    'hot_start_hz', 'hot_end_hz', 'step_hz', 'held_frames', 'capture_mode',
    'capture_seconds', 'report_interval_s', 'missing_windows',
  ];
  const sameRise = (row, rise) => rise != null && row.source === rise.source &&
    row.measured_at === rise.measured_at && row.frequency_hz === rise.frequency_hz &&
    row.rise_db === rise.rise_db &&
    recordedFields.every(key => !Object.hasOwn(row, key) || row[key] === rise[key]);

  // Match radio_telemetry._reason. Keep the unrounded timestamp and bin
  // center. A one-hertz channel has half-hertz edges.
  function coversRise({ measured_at: end, window_s: seconds, center_hz: center, bandwidth_hz: width }, rise) {
    const at = rise.measured_at, hz = rise.frequency_hz;
    return Number.isFinite(at) && Number.isFinite(end) && validWindow(seconds) &&
      end - seconds < at && at <= end && Number.isFinite(hz) && validChannel(center, width) &&
      center - width / 2 <= hz && hz < center + width / 2;
  }

  const reportCoordinates = ['measured_at', 'window_s', 'center_hz', 'bandwidth_hz'];

  function consistentReview(file) {
    // Older version 1 files have no review. A new review describes the
    // reports in this export, independent of the currently displayed list.
    if (!Object.hasOwn(file, 'context_review')) return true;
    const { context_review: review, radio_context: reports } = file;
    if (file.context_basis !== undefined && file.context_basis !== 'reported_timestamp_and_bin_center') return false;
    if (file.exported_at !== undefined && !Number.isFinite(file.exported_at)) return false;
    if (![review?.at_detection, review?.at_export, reports].every(rows => Array.isArray(rows) && rows.length <= 8)) return false;
    const sources = new Set();
    for (const check of review.at_export) {
      if (!check || typeof check.reason !== 'string') return false;
      if (check.reason !== 'matched') {
        if (Object.hasOwn(check, 'context_index')) return false;
        continue;
      }
      if (!boundedInt(check.context_index, 0, reports.length - 1)) return false;
      const report = reports[check.context_index];
      if (!radioID(report?.id) || !radioID(report.medium) || sources.has(report.id) ||
          !reportCoordinates.every(key => report[key] === check[key]) || !coversRise(report, file.rise) ||
          (file.exported_at !== undefined && report.measured_at > file.exported_at)) return false;
      sources.add(report.id);
    }
    return sources.size === reports.length;
  }

  const reviewUnavailable = new Map([
    ['not_found', 'This event is no longer available. Select Refresh to update the list.'],
    ['unauthorized', 'Only Home Assistant administrators can review events.'],
    ['not_loaded', 'Spectrum Observatory is unavailable. Reopen Events after the integration loads.'],
  ]);
  // hass.callWS forwards home-assistant-js-websocket rejections. An
  // interrupted call can arrive before the panel receives hass.connected.
  // A direct server response (especially a denial) takes precedence.
  const ERR_CONNECTION_LOST = 3;
  function interruptedReview(error) {
    if (error?.code != null) return error.code === 'connection_lost';
    return error === ERR_CONNECTION_LOST || error?.error?.code === ERR_CONNECTION_LOST;
  }
  const palette = ['#132544', '#1b355d', '#205078', '#216c8e', '#218895', '#35a294', '#63b78a', '#92c983', '#c7d782', '#f1da93', '#ffe9b9'];
  const tpl = document.createElement('template');
  // The template below is a fixed literal. Measurements are rendered as text nodes/attributes.
  tpl.innerHTML = `
    <style>
      :host {
        /* Stable contrast in both Home Assistant shells. Respect user text scaling. */
        color-scheme: dark;
        --page: #0c1016;
        --panel: #151b23;
        --neutral-wash: #10161e;
        --line: #2e3946;
        --edge-color: #3a4756;
        --field-edge: #697e90;
        --ink: #edf2f8;
        --muted: #aab8ca;
        --wave: #54e6d5;
        --ble: #c7a6ff;
        --alert: #ffbf78;
        --positive: #6de0ac;
        --ref: #bac9dc;
        --wash: #1c3038;
        --caption: max(.75rem, var(--ha-font-size-s, 12px));
        --note: max(.8125rem, var(--caption));
        --body: max(.875rem, var(--ha-font-size-m, 14px));
        --title: max(1rem, var(--ha-font-size-l, 16px));
        --heading: max(1.5rem, var(--ha-font-size-2xl, 24px));
        --gutter: var(--ha-content-gutter, 16px);
        --wide: calc(var(--ha-content-width-wide, 1280px) + 2 * var(--gutter));
        --radius: 10px;
        --inset: clamp(12px, 2cqw, 20px);
        display: block;
        min-height: 100%;
        min-block-size: 100dvh;
        container: observatory / inline-size;
        color: var(--ink);
        background: var(--page);
        font: var(--body)/1.45 var(--paper-font-body1_-_font-family, system-ui, sans-serif);
        -webkit-font-smoothing: antialiased;
      }
      *, *::before, *::after { box-sizing: border-box; }
      [hidden] { display: none !important; }
      ::selection { background: var(--wave); color: var(--panel); }
      :focus-visible { outline: 2px solid var(--wave); outline-offset: 3px; }
      .app-bar { background: var(--neutral-wash); border-bottom: 1px solid var(--line); }
      .app-inner, main {
        margin-inline: auto; max-width: var(--wide);
        padding-inline: var(--gutter);
      }
      .app-inner {
        min-height: 56px; padding-block: 6px; display: flex; align-items: center;
        flex-wrap: wrap; gap: 4px 12px;
      }
      @container observatory (width > 38rem) {
        .app-inner { column-gap: 0; }
        .brand-mark { margin-inline-end: 12px; }
        .app-inner strong { margin-inline-end: 8px; }
      }
      #menu {
        --primary-text-color: var(--ink); --secondary-text-color: var(--muted);
        --app-header-text-color: var(--ink); color: var(--ink); flex: none;
      }
      .app-inner strong { font-size: var(--title); font-weight: 650; letter-spacing: -.018em; min-width: 0; }
      .brand-mark { inline-size: 30px; block-size: 28px; flex: none; color: var(--wave); }
      .brand-mark path { fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
      .app-actions { margin-inline-start: auto; display: flex; gap: 8px; align-items: center; }
      .app-actions:has(a:not([hidden])) > button { position: relative; }
      .app-actions:has(a:not([hidden])) > button::before {
        position: absolute; content: ''; width: 1px; height: 18px; inset-inline-start: -5px; background: var(--edge-color);
      }
      button, select, input, .action { font: inherit; color: inherit; accent-color: var(--wave); }
      button, select, .action {
        display: inline-flex; align-items: center; justify-content: center;
        min-height: 44px; max-width: 100%; border: 1px solid var(--edge-color);
        border-radius: 7px; padding: 7px 12px; background: var(--panel);
        font-size: var(--body); font-weight: 550; line-height: 1.35;
        text-decoration: none; text-align: center; overflow-wrap: anywhere;
      }
      select { text-align: start; min-width: 0; padding-inline: 10px; }
      select, input[type="search"], .link-field .link-value {
        background: var(--neutral-wash); border-color: var(--field-edge); color: var(--ink);
      }
      input::placeholder { color: var(--muted); opacity: 1; }
      input:is([type="checkbox"],[type="radio"]) { width: 16px; height: 16px; flex: none; }
      :is(button, select, input, .action, summary) { -webkit-tap-highlight-color: transparent; }
      :is(button, .action, a, summary) { text-decoration-thickness: 1px; text-underline-offset: .22em; }
      :is(button, select, input, .action, summary):focus-visible { outline-color: var(--wave); }
      :is(button, .action, summary)[aria-expanded="true"] { color: var(--wave); }
      summary { cursor: pointer; color: var(--wave); }
      summary::marker { color: var(--wave); }
      a { color: var(--wave); }
      #wifi-select { text-overflow: ellipsis; }
      #wifi-filter {
        display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
        column-gap: 6px; margin-block: 10px 6px; padding: 4px; padding-inline-start: 10px;
        font-size: var(--note); background: var(--wash); border-radius: 7px;
      }
      #wifi-filter-note { flex: 1 1 7em; padding-block: 4px; text-wrap: balance; overflow-wrap: anywhere; }
      #wifi-filter-clear { font-size: inherit; color: var(--wave); border: 0; background: transparent; padding-inline: 6px; }
      #wifi-filter-clear:focus-visible { outline-offset: 0; }
      #wifi-filter-clear:hover { text-decoration: underline; }
      #wifi-airtime figcaption { display: block; }
      #wifi-airtime-title:focus-visible { border-radius: 2px; }
      #wifi-airtime-control[hidden] + #wifi-airtime-note { margin-top: 8px; }
      #wifi-airtime-control {
        display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; margin-block: 10px 12px;
      }
      #wifi-airtime-frequency { flex: 1 1 auto; min-width: min(100%, 8.5em); max-width: min(100%, 20em); }
      #wifi-airtime-bars span:first-child { text-wrap: balance; }
      #wifi-airtime-bars .bar-detail { font-weight: 600; }
      button:enabled:hover, select:enabled:hover, .action:hover { background-color: var(--wash); cursor: pointer; }
      button:disabled, select:disabled { cursor: default; opacity: .7; }
      #refresh[aria-disabled=true] { cursor: wait; opacity: .7; }
      #rf-sources, #receiver-other, #sweep-other, .event-actions button, #go-spectrum[data-live='true'] { color: var(--panel); background: var(--wave); border-color: var(--wave); }
      #rf-sources:hover, #receiver-other:hover, #sweep-other:hover, .event-actions button:hover, #go-spectrum[data-live='true']:hover { background: color-mix(in srgb, var(--wave) 88%, var(--ink)); }
      #go-spectrum[data-live='false'], #events-settings { color: var(--wave); background: transparent; }
      #go-spectrum[data-live='false']:hover, #events-settings:hover { background: var(--wash); }
      main { padding-bottom: 44px; min-width: 0; }
      .nav-icon { inline-size: 20px; block-size: 20px; margin-inline-end: 9px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
      .app-actions :is(.action, button) { color: var(--ink); background: transparent; border-color: transparent; padding-inline: 10px; }
      #go-sources { color: var(--wave); background: transparent; border-color: transparent; padding-inline: 8px; }
      #go-sources:hover, .app-actions :is(.action, button):hover { background-color: var(--wash); }
      #go-sources::after, #go-spectrum::after { content: '→'; margin-inline-start: 10px; }
      #view-nav { display: flex; direction: ltr; border-bottom: 1px solid var(--edge-color); }
      #view-nav button:focus-visible { outline-offset: -3px; }
      #view-nav > button { flex: 0 0 44px; padding: 0; border: 0; background: transparent; color: var(--wave); }
      #view-nav > button[aria-disabled=true] { color: var(--muted); opacity: .45; cursor: default; background: transparent; }
      #view-nav > button svg { margin: 0; }
      #view-nav > #views-all {
        position: relative; border-radius: 0; color: var(--ink);
      }
      #views-all::before {
        content: ""; position: absolute; inset-inline-start: 0; height: 20px; border-inline-start: 1px solid var(--line);
      }
      #view-nav > #views-all[aria-expanded=true] { color: var(--wave); background: var(--wash); }
      #view-list { margin-block: 8px; border: 1px solid var(--line); border-radius: 10px; background: var(--panel); }
      #view-list button {
        display: grid; width: 100%; grid-template-columns: auto minmax(0, 1fr) 16px; gap: 2px 12px;
        align-items: center; padding: 10px 12px; text-align: start; border: 0; background: transparent;
      }
      #view-list svg { grid-row: span 2; margin: 0; }
      #view-list small { grid-column: 2; color: var(--muted); font-size: var(--caption); font-weight: 400; line-height: 1.4; }
      #view-list button:is(:hover, [aria-current]) { background: var(--wash); }
      #view-list button[aria-current] { color: var(--wave); }
      #view-list button[aria-current]::after {
        content: ""; grid-area: 1 / 3 / span 2; width: 8px; height: 14px;
        border: solid currentColor; border-width: 0 2px 2px 0; transform: rotate(45deg);
      }
      #view-list button:focus-visible { outline-offset: -2px; }
      #view-scroll { flex: 1; min-width: 0; overflow-x: auto; scrollbar-width: none; }
      #views-back:not([hidden]) + #view-scroll {
        --edge: 4px;
        padding-inline: var(--edge);
        scroll-padding-inline: var(--edge);
        scroll-snap-type: x mandatory;
        clip-path: inset(0 var(--edge));
      }
      .workspaces[data-compact] .nav-icon { display: none; }
      .workspaces[data-compact] button { padding-inline: 5px; }
      .workspaces[data-compact]:not([data-paged]) { min-width: 100%; }
      .workspaces[data-compact]:not([data-paged]) button { flex-grow: 1; }
      .workspaces[data-paged] button {
        width: var(--tab-width, max-content); flex: none; scroll-snap-align: start; padding-inline: 2px; font-weight: 500;
        white-space: normal; overflow-wrap: anywhere;
      }
      .workspaces { display: flex; gap: 4px; width: max-content; }
      .workspaces button {
        border: 0; border-bottom: 2px solid transparent; border-radius: 0;
        background: transparent; color: var(--muted); white-space: nowrap;
        padding-inline: clamp(12px, 1.8cqw, 24px); font-weight: 550;
      }
      .workspaces button[aria-selected='true'] { color: var(--wave); border-bottom-color: currentColor; }
      .workspaces button[aria-selected='false']:focus-visible {
        color: var(--ink); outline-color: currentColor; background: var(--wash);
      }
      .workspaces button:hover { background: var(--wash); color: var(--ink); }
      .strip {
        display: flex; justify-content: space-between; align-items: center; gap: 4px 16px;
        flex-wrap: wrap; margin-bottom: 16px; padding: 12px 0; border-bottom: 1px solid var(--line);
      }
      .strip > div { min-width: 0; overflow-wrap: anywhere; }
      #as-of, #preview-clock, #roster-update, #reports-update { display: inline-flex; gap: 7px; align-items: center; }
      :is(#as-of, #preview-clock, #roster-update, #reports-update):not(:empty)::before,
      #strip[data-waiting] > div::before {
        content: ''; width: 14px; height: 14px; flex: none;
        border: 1.5px solid currentColor; border-radius: 50%;
        background: linear-gradient(currentColor 0 0) 50% 30% / 1px 4px no-repeat,
          linear-gradient(currentColor 0 0) 70% 55% / 4px 1px no-repeat;
      }
      #strip[data-waiting] > div { position: relative; padding-inline-start: 24px; }
      #strip[data-waiting] > div::before { position: absolute; inset-inline-start: 0; top: .22em; color: var(--wave); }
      #strip[data-waiting] strong::before { display: none; }
      @container observatory (min-width: 64rem) {
        :host(:not([data-restricted])) .strip > div {
          display: grid; grid-template-columns: fit-content(40%) minmax(0, 1fr);
          flex: 1 1 38rem; gap: 4px 16px; align-items: baseline;
        }
        .strip p:not(:empty) { padding-inline-start: 16px; border-inline-start: 1px solid var(--edge-color); }
      }
      .strip strong { font-size: var(--body); display: block; }
      .strip strong::before { content: ''; display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: var(--muted); margin-inline-end: 8px; vertical-align: .09em; }
      .strip[data-tone='active'] strong::before { background: var(--positive); }
      .strip[data-tone='warning'] { padding-inline: 12px; border-bottom-color: var(--alert); background: color-mix(in srgb, var(--alert) 8%, var(--panel)); }
      .strip[data-tone='warning'] strong::before { background: var(--alert); }
      #signal-detail { font-size: var(--note); }
      #as-of { font-size: var(--caption); }
      #signal-detail { margin-top: 2px; overflow-wrap: anywhere; }
      :host([data-restricted]) { min-height: 100vh; min-height: 100dvh; }
      :host([data-restricted]) .strip {
        display: block; max-width: 32rem; margin: clamp(24px, 12vh, 112px) auto 0;
        padding: 24px 16px; text-align: center; text-wrap: balance; border: 1px solid var(--line); background: var(--panel); border-radius: var(--radius);
      }
      :host([data-restricted]) #signal-status { font-size: 1.15rem; line-height: 1.3; }
      :host([data-restricted]) #signal-status::before { display: none; }
      :host([data-restricted]) #signal-detail { margin-top: 14px; font-size: var(--body); }
      #receiver-actions, .receiver-watch { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; }
      #receiver-absent { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
      #receiver-actions:empty { display: none; }
      #receiver-actions { min-width: 0; }
      #receiver-actions button { padding: 5px 8px; overflow-wrap: anywhere; color: var(--wave); }
      #receiver-message { flex: 1 1 15rem; min-width: 0; }
      .receiver-watch { padding: 8px 14px; margin: -5px 0 15px; background: var(--panel); border-radius: 8px; border: 1px solid var(--line); color: var(--muted); font-size: var(--note); overflow-wrap: anywhere; }
      .receiver-watch[data-fault='true'] { border-color: var(--alert); color: var(--ink); }
      h1, h2, h3, p, figure { margin: 0; }
      h1, h2, h3, h4 { overflow-wrap: anywhere; line-height: 1.3; font-weight: 650; }
      h1 { font-size: var(--heading); letter-spacing: -.025em; }
      h2 { font-size: var(--title); letter-spacing: -.012em; }
      h3, h4 { font-size: var(--body); }
      p { max-width: 74ch; line-height: 1.5; text-wrap: pretty; }
      p.muted, .muted p, .chart-instructions, small { font-size: var(--note); }
      p.muted, .muted p { overflow-wrap: anywhere; }
      .muted, .axis, figcaption { color: var(--muted); }
      time, .numeric, output, .axis { font-variant-numeric: tabular-nums; }
      .intro { margin-block: -6px 12px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; }
      #setup-preview { margin: 0; padding: 0; list-style: none; overflow-wrap: anywhere; }
      #setup-preview li { display: grid; gap: .45rem; padding: .8rem 0; }
      #setup-preview li + li { border-top: 1px solid var(--line); }
      #setup-preview small { font-size: var(--note); color: var(--muted); line-height: 1.4; }
      #mesh-preview { margin: 0; padding: 0; list-style: none; overflow-wrap: anywhere; }
      #mesh-preview .bar-list { grid-template-columns: minmax(0, 1.4fr) minmax(2rem, 1fr) auto; margin: 0; }
      #mesh-preview .matter-channels, .mesh-readings .matter-channels { grid-template-columns: minmax(0, max-content) minmax(2rem, 1fr) auto; margin: 0; }
      .mesh-readings .matter-channels ~ small { display: block; color: var(--muted); }
      .matter-channels [data-channel-match] { background: var(--wash); }
      .matter-channels [data-channel-match] > span:first-child { color: var(--wave); font-weight: 700; }
      .channel-signal {
        display: flex; grid-column: 1 / -1; flex-wrap: wrap; align-items: baseline; justify-content: space-between;
        gap: 2px .5rem; margin-top: .2rem; color: var(--muted); font-size: var(--note);
        line-height: 1.4; font-variant-numeric: tabular-nums;
      }
      .channel-signal span:first-child { color: var(--ink); }
      .channel-signal span { text-wrap: nowrap; }
      #mesh-preview > li { display: grid; gap: .3rem; padding: .8rem 0; }
      #mesh-preview > li + li { border-top: 1px solid var(--line); }
      #mesh-preview strong { color: var(--wave); }
      #mesh-preview span { line-height: 1.35; text-wrap: pretty; font-variant-numeric: tabular-nums; }
      .node-reading { display: grid; grid-template-columns: minmax(0, 1fr) max-content; align-items: baseline; column-gap: .5rem; text-wrap: pretty; }
      .node-reading small { color: var(--muted); font-size: var(--note); white-space: nowrap; }
      .controller-heading { font-size: var(--note); font-weight: 650; margin-top: .6rem; }
      .controller-values { margin: 0; font-size: var(--note); line-height: 1.4; font-variant-numeric: tabular-nums; }
      .controller-values > div, dl.controller-settings {
        display: grid; grid-template-columns: minmax(0, 1fr) fit-content(48%); column-gap: .5rem;
        padding-block: .2rem; border-bottom: 1px solid var(--line);
      }
      .controller-values dt, .controller-settings dt { color: var(--muted); }
      .controller-values dd, .controller-settings dd { margin: 0; text-align: end; font-weight: 600; }
      .controller-values dd + dd { grid-column: 1 / -1; color: var(--muted); font-weight: 400; font-size: var(--note); }
      dl.controller-settings {
        row-gap: .45rem; margin: .25rem 0; padding-block: .6rem; border-top: 1px solid var(--line);
        font-size: var(--note); line-height: 1.4; font-variant-numeric: tabular-nums;
      }
      .controller-report small { display: block; color: var(--muted); font-size: var(--note); margin-block: .35rem; }
      .reading-guide { scroll-margin-block-start: 3rem; }
      .mesh-readings { display: grid; grid-template-columns: minmax(0, 1fr); gap: .35rem; margin: .5rem 0 0; padding: 0; list-style: none; font-variant-numeric: tabular-nums; }
      #mesh-preview span + small { margin-top: .35rem; }
      #mesh-preview small { color: var(--muted); font-size: var(--note); }
      #sensor-preview { overflow-wrap: anywhere; container: signals / inline-size; }
      #sensor-note { display: flex; flex-wrap: wrap; gap: 0 16px; }
      #sensor-key:empty { display: none; }
      #sensor-key::before { content: ""; height: .9rem; border-inline-start: 2px solid var(--ink); }
      #sensor-guide { border-top: 1px solid var(--line); }
      #sensor-guide p + p { margin-top: .5rem; }
      #sensor-guide #measurement-sheet {
        margin-top: 12px; padding: 12px 0 0; border: 0; border-top: 1px solid var(--line); border-radius: 0;
        color: var(--ink);
      }
      #sensor-guide #measurement-sheet > h2 { font-size: var(--body); }
      .activity-sheet .channel-plot[data-primary="true"] { border: 0; background: none; padding: 0; margin-bottom: 0; }
      #sensor-preview .bar-list { grid-template-columns: minmax(7.5rem, .7fr) minmax(2rem, 1.3fr) fit-content(36%); }
      #sensor-readings li { position: relative; min-height: 44px; padding-block: 9px; }
      #sensor-readings li > span:first-child > span, .sensor-difference {
        display: block; font-size: var(--note); color: var(--muted); font-weight: 400;
      }
      #sensor-readings .bar-detail { font-weight: 650; }
      #sensor-readings .sensor-reference { grid-area: 1 / 2; font-size: var(--note); color: var(--muted); }
      #sensor-readings .sensor-reference + .bar-detail { grid-column: -2; }
      #sensor-readings .sensor-reference:empty { display: none; }
      #sensor-readings :is(meter, .sensor-prior) { grid-area: 1 / 2; }
      .sensor-prior {
        position: relative; z-index: 1;
        width: 2px; height: .9rem; justify-self: start; border-radius: 2px; pointer-events: none;
        background: var(--ink); box-shadow: 0 0 0 1px var(--neutral-wash);
        margin-inline-start: clamp(0px, var(--position) - 1px, 100% - 2px);
      }
      @media (forced-colors: active) {
        .sensor-prior { forced-color-adjust: none; background: CanvasText; box-shadow: 0 0 0 1px Canvas; }
      }
      .signal-prior-value, .signal-prior-age, .signal-current-age, .signal-gap-age, .report-elapsed {
        display: inline-block; max-width: 100%;
      }
      .signal-gap-age, .report-elapsed { font-variant-numeric: tabular-nums; text-wrap: balance; }
      #coverage-rows .path-guide, #coverage-rows td:first-child > .muted { font-size: var(--note); text-wrap: pretty; }
      .signal-comparison {
        font-size: var(--note); color: var(--muted); font-variant-numeric: tabular-nums; margin-top: .25rem;
      }
      :is(#sensor-readings, #sensor-outages) button, .sensor-back {
        border: 0; padding: 0; background: transparent; color: var(--wave); text-align: start;
        text-decoration: underline; text-underline-offset: 3px; font-size: inherit;
      }
      :is(#sensor-readings, #sensor-outages) button { min-height: 0; display: block; }
      :is(#sensor-readings, #sensor-outages) button:active { translate: none; }
      :is(#sensor-readings, #sensor-outages) button::after { content: ""; position: absolute; inset: 0; z-index: 1; }
      :is(#sensor-readings, #sensor-outages) button:focus-visible { outline: none; }
      :is(#sensor-readings, #sensor-outages) button:focus-visible::after {
        outline: 2px solid var(--wave); outline-offset: 2px; border-radius: 4px;
      }
      #sensor-readings li:is(:hover, :focus-within), #sensor-outages div:is(:hover, :focus-within) { background: var(--wash); }
      .sensor-back { display: block; }
      .signal-time-toggle {
        gap: .35em; background: transparent; padding: 0 .3rem; border: 0; font: inherit;
        color: var(--wave); font-variant-numeric: tabular-nums; text-align: end;
      }
      .signal-time-toggle::before {
        content: ""; flex: none; width: .38em; height: .38em; border: solid currentColor;
        border-width: 0 1.5px 1.5px 0; transform: translateY(-.1em) rotate(45deg);
      }
      .signal-time-toggle[aria-expanded=true]::before { transform: translateY(.1em) rotate(225deg); }
      .sensor-at {
        margin-top: .35rem; font-variant-numeric: tabular-nums; color: var(--muted);
        font-size: var(--note); border-top: 1px solid var(--line); padding-block-start: .35rem;
      }
      .sensor-at bdi { display: inline-block; max-inline-size: 100%; }
      .sensor-at > div { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0 .4rem; }
      .sensor-at time { color: var(--ink); }
      #coverage-rows [data-current-signal] td[headers="path-evidence"] .muted {
        color: var(--ink); font-weight: 650; font-variant-numeric: tabular-nums;
      }
      #sensor-toggle, #radio-toggle { background: transparent; color: var(--wave); border: 0; padding-inline: 0; }
      #sensor-toggle:hover, #radio-toggle:hover { text-decoration: underline; }
      #sensor-preview meter::-webkit-meter-optimum-value { background: var(--positive); }
      #sensor-preview meter::-moz-meter-bar { background: var(--positive); }
      .section-note { margin-top: 4px; font-size: var(--note); }
      .overview-layout { display: grid; grid-template-columns: minmax(0, 1.9fr) minmax(290px, 1fr); gap: 16px; align-items: start; }
      .overview-primary { display: grid; grid-template-columns: minmax(0, 1fr); min-width: 0; gap: inherit; }
      [data-adapter-help] .overview-primary { display: none; }
      #latest-event {
        display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
        gap: 12px 20px; overflow-wrap: anywhere;
      }
      #latest-event > div { flex: 1 1 18rem; min-width: 0; }
      #latest-event .numeric {
        display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 8px; margin-block: 8px 4px;
      }
      #latest-event strong { font-size: var(--heading); color: var(--wave); letter-spacing: -.025em; }
      #latest-event .muted { display: flex; flex-wrap: wrap; column-gap: 12px; }
      #latest-event bdi { color: var(--ink); }
      #latest-event button { color: var(--wave); }
      .sheet {
        min-width: 0; background: var(--panel); border: 1px solid var(--line);
        border-radius: var(--radius); padding: var(--inset);
      }
      .source-roster { display: grid; grid-template-columns: minmax(0,1fr); gap: 16px; min-width: 0; }
      [data-single-signal] .overview-layout { grid-template-columns: minmax(0, 1fr); }
      [data-adapter-help] .source-roster { grid-column: 1 / -1; }
      @container observatory (width > 36rem) {
        [data-adapter-help] .roster {
          display: grid; grid-template-columns: repeat(auto-fit, minmax(15rem, 1fr)); gap: 16px;
          padding-top: 16px;
        }
        [data-adapter-help] .roster > div { border: 0; padding-block: 0; }
        [data-single-signal] .roster {
          display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px;
          padding-top: 16px;
        }
        [data-single-signal] .roster > div { border: 0; padding-block: 0; }
      }
      @container observatory (width > 68rem) {
        [data-single-signal] .roster { grid-template-columns: repeat(4, minmax(0, 1fr)); }
      }
      @container observatory (width > 52rem) {
        .overview-layout:has(#trend-body:not([hidden])) .source-roster {
          align-self: stretch; grid-template-rows: max-content auto;
        }
        /* Open channel details can make the neighbouring chart much taller. */
        .source-roster .sheet:has(#measurements) {
          display: flex; flex-direction: column; min-block-size: min-content; max-block-size: 26rem;
        }
        .source-roster .sheet:has(#measurement-note:not([hidden]), #wifi-surveys[open]) {
          align-self: start; max-block-size: none;
        }
        #measurements { flex: auto; display: grid; }
      }
      #ble-count-link, #measurement-note, #next-step-detail { text-wrap: balance; }
      .roster-heading, .source-roster .sheet > h2 { padding-bottom: 12px; border-bottom: 1px solid var(--edge-color); }
      .roster-heading, #preview-update {
        display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
        gap: 4px 12px; font-size: var(--caption); overflow-wrap: anywhere; font-variant-numeric: tabular-nums;
      }
      #preview-update { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--edge-color); }
      #preview-update strong { font-weight: 600; }
      #preview-clock, #roster-update, #reports-update { min-width: 0; }
      #reports-update { font-size: var(--caption); overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
      #measurements { font-size: var(--body); margin: 0; container: readings / inline-size; }
      #measurement-note {
        margin-top: 12px; font-size: var(--caption); overflow-wrap: anywhere;
        container: measurement-note / inline-size;
      }
      /* Inline text keeps a following comma on the same line. Let names reflow in tighter spaces. */
      @container measurement-note (min-width: 10em) {
        #measurement-note > span { white-space: nowrap; }
      }
      #measurements > div:not([hidden]) ~ div { border-top: 1px solid var(--line); }
      #measurements > div {
        display: grid; grid-template-columns: minmax(0, 1fr) fit-content(47%);
        gap: 10px; align-items: center; min-height: 44px; overflow-wrap: anywhere;
      }
      #measurements dt { padding-block: .45rem; }
      #measure-link-label { display: flex; flex-wrap: wrap; align-items: baseline; column-gap: .5em; }
      #measure-link-stat { font-size: var(--caption); color: var(--muted); }
      .measurement-source {
        display: block; margin-top: .15rem; color: var(--muted); text-wrap: pretty;
        font-size: var(--caption); line-height: 1.4; font-variant-numeric: tabular-nums;
      }
      .measurement-source:empty { display: none; }
      .measurement-source bdi { display: inline-block; max-inline-size: 100%; vertical-align: top; }
      #measurements dd { margin: 0; color: var(--muted); font-weight: 620; text-align: end; }
      #measurements dd[data-present="true"] { color: var(--wave); }
      #measurements button {
        min-inline-size: 44px; max-inline-size: 100%; justify-content: flex-end; overflow-wrap: anywhere;
        font-variant-numeric: tabular-nums; color: inherit; border: 0; padding: 0;
        text-decoration: underline; text-underline-offset: 3px;
      }
      @container readings (max-width: 20rem) {
        #measurements > div { row-gap: 0; padding-block: 4px 8px; }
        /* Keep the term and its source together, with the value beside the term. */
        #measurements dt {
          grid-area: 1 / 1 / 3 / -1; display: grid; align-self: stretch; align-items: center;
          grid-template-columns: subgrid; grid-template-rows: subgrid; padding: 0;
        }
        #measurements dd { grid-area: 1 / 2; }
        .measurement-source { grid-area: 2 / 1 / 3 / -1; margin: 0; text-wrap: balance; }
      }
      #wifi-surveys { border-top: 1px solid var(--line); margin-top: 8px; overflow-wrap: anywhere; }
      #wifi-surveys p { margin: 0 0 8px; font-size: var(--caption); }
      #wifi-survey-rows {
        display: grid; grid-template-columns: minmax(0, 1fr) fit-content(26%) fit-content(28%);
        column-gap: 12px; container: surveys / inline-size;
      }
      #wifi-survey-rows button {
        grid-column: 1 / -1; display: grid; grid-template-columns: subgrid; align-items: start;
        padding: 10px 0; border: 0; border-top: 1px solid var(--line); border-radius: 0;
        text-align: end; font-size: var(--body); font-variant-numeric: tabular-nums; color: var(--ink);
      }
      #wifi-survey-rows small { display: block; font-size: var(--caption); color: var(--muted); font-weight: 400; }
      #wifi-survey-rows span:first-child { text-align: start; }
      #wifi-survey-rows bdi { color: var(--wave); text-decoration: underline; text-underline-offset: 3px; }
      @container surveys (max-width: 22rem) {
        #wifi-survey-rows button { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
        #wifi-survey-rows span:first-child { grid-column: 1 / -1; }
        #wifi-survey-rows span:nth-child(2) { text-align: start; }
      }
      .roster { margin: 0; }
      .roster > div { padding-block: 12px; border-bottom: 1px solid var(--line); }
      .roster > div:last-child { padding-bottom: 0; border: 0; }
      .roster dt { display: flex; align-items: center; font-weight: 650; }
      .roster .nav-icon { color: var(--muted); }
      .roster dt:has(+ dd #overview-wifi) .nav-icon { color: var(--wave); }
      .roster dt:has(+ dd #overview-ble) .nav-icon { color: var(--ble); }
      .roster dd { font-size: var(--note); margin: 2px 0 0; margin-inline-start: 29px; color: var(--muted); }
      .roster dd:has(.source-count:not([hidden])) { margin-block-start: 6px; }
      .roster :is(button, a, summary):focus-visible { outline-offset: 1px; }
      .roster dd > :is(button, a), .roster .ble-setup a {
        margin-block-start: 6px; font-size: inherit; text-wrap: balance;
      }
      #mesh-summary:not(:empty), #sensor-limit { display: block; text-wrap: balance; }
      #mesh-count-link:not([hidden]) + #mesh-summary:not(:empty),
      #overview-sensors:has(.source-count:not([hidden])) + #sensor-limit { margin-block-start: 6px; }
      .roster .source-count {
        display: flex; width: 100%; gap: 12px; justify-content: space-between;
        color: var(--wave); background: transparent; padding: 5px 4px 5px 0; border: 0;
        text-align: start; font-size: inherit; font-weight: 600;
      }
      .source-count::after {
        content: ''; flex: none; width: .5rem; height: .5rem; margin-inline-end: 2px;
        border: solid currentColor; border-width: 2px 2px 0 0; transform: rotate(45deg);
      }
      #mesh-outages:not(:empty) { display: grid; gap: 8px; margin-block-start: 8px; }
      #mesh-outages button { padding: 8px 10px; background: var(--neutral-wash); border: 1px solid var(--line); }
      #mesh-outages button:hover { background: var(--wash); }
      #mesh-outages button span { display: grid; min-width: 0; gap: 2px; }
      #mesh-outages small { font-size: inherit; color: var(--alert); font-weight: 500; }
      .next-step {
        margin-top: 16px; display: grid; grid-template-columns: auto minmax(0, 1fr) auto;
        gap: 12px 16px; align-items: center; padding-block: 12px;
      }
      #power-coverage { grid-column: 1 / -1; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 22rem), 1fr)); gap: 10px 24px; padding: 0; margin: 0; list-style: none; }
      #power-coverage button { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 3px 8px; width: 100%; text-align: start; padding: 10px 4px; border: 0; border-top: 1px solid var(--line); border-radius: 0; overflow-wrap: anywhere; }
      #power-coverage button::after { content: '→'; grid-column: 2; grid-row: 1 / 4; color: var(--wave); }
      #power-coverage small { color: var(--muted); font-size: var(--note); font-weight: 450; }
      #power-coverage span { color: var(--positive); font-size: var(--note); }
      #power-coverage [data-state="elevated"] span { color: var(--alert); }
      #power-coverage [data-state="candidate"] span { color: var(--ink); }
      :is(#power-coverage, #rf-body) progress { display: block; height: 7px; accent-color: var(--wave); }
      #power-coverage progress { width: calc(100% - 8px); margin: 0 4px 8px; }
      #power-coverage :is([data-state="learning"], [data-state="stale"], [data-state="waiting"], [data-state="disabled"]) span { color: var(--muted); }
      #power-coverage [data-state="missing"] span { color: var(--alert); }
      .next-step svg { width: 30px; height: 30px; color: var(--wave); }
      .next-step p { margin-top: 4px; font-size: var(--note); }
      @container observatory (min-width: 64rem) {
        .next-step > div { display: flex; align-items: center; gap: 16px; }
        .next-step h2 { flex: none; max-width: 42%; }
        .next-step p { margin: 0; padding-inline-start: 16px; border-inline-start: 1px solid var(--edge-color); }
      }
      .section-top { display: flex; align-items: start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
      .section-top p { font-size: var(--note); margin-top: 4px; }
      .section-top > * { min-width: 0; max-width: 100%; }
      .control { display: grid; gap: 4px; font-size: var(--note); font-weight: 620; min-width: 0; max-width: 100%; }
      .control select { max-width: 100%; min-width: min(160px,100%); }
      #receiver-control, .sweep-pickers .control { width: min(100%, 17rem); gap: 8px; }
      .chart-module, #rf-body figure, #sweep-body figure { margin-top: 14px; padding: 10px 11px; background: var(--neutral-wash); border: 1px solid var(--line); border-radius: 10px; }
      #trace + figcaption, #context-review .chart-module figcaption { justify-content: flex-start; }
      #rf-unit, #context-review .chart-module figcaption > :last-child { margin-inline-start: auto; }
      .chart-legend { justify-content: flex-start; padding: 0 3px 5px; }
      #trend-note > span { display: inline-block; max-width: 100%; text-wrap: pretty; }
      #trend-body { container: activity / inline-size; margin-top: 12px; padding: 0; border: 0; background: transparent; }
      #trend-coverage { display: grid; gap: 6px 20px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 18rem), 1fr)); align-items: start; }
      #trend-coverage p { padding-inline-start: 10px; border-inline-start: 2px solid var(--wave); }
      #trend-coverage p:empty { display: none; }
      #trend-coverage #trend-ble-note { border-color: var(--ble); }
      #trend-body figcaption { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 18px; align-items: start; padding: 12px 0; border-top: 1px solid var(--line); }
      .trend-series { display: grid; gap: 2px; min-width: 0; overflow-wrap: anywhere; }
      .trend-series strong { font-size: max(1.75rem, var(--heading)); line-height: 1.2; letter-spacing: -.025em; color: var(--wave); }
      .trend-series strong[data-missing] { font-size: 1rem; line-height: 1.98; color: var(--muted); }
      #trend-ble-value:not([data-missing]) { color: var(--ble); }
      #trend-strength-value:not([data-missing]) { color: var(--ref); }
      .trend-series .line-key { flex: 0 0 18px; border-width: 3px; }
      .trend-tools { grid-column: 1 / -1; display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; }
      #trend-readout { flex: 1 1 auto; color: var(--muted); font-weight: 500; overflow-wrap: anywhere; }
      #trend-body[data-historical] #trend-readout { color: var(--ink); }
      #trend-lines {
        display: grid; grid-template-columns: 1fr 1fr 1.5fr; width: min(100%, 16rem); gap: 2px;
        margin: 0; padding: 2px; min-width: 0; border-radius: 9px; background: var(--page);
      }
      #trend-lines label {
        position: relative; display: grid; place-items: center; min-height: 44px; padding: 3px;
        font-weight: 600; overflow-wrap: anywhere; border: 1px solid transparent; border-radius: 7px;
      }
      #trend-lines input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: pointer; }
      #trend-lines label:hover { color: var(--ink); background: var(--panel); }
      #trend-lines label:has(:checked) { background: var(--wash); color: var(--wave); border-color: currentColor; }
      #trend-lines label:has(:focus-visible) { outline: 2px solid var(--ink); outline-offset: -4px; }
      #trend-body:where([data-single]) .trend-series {
        grid-column: 1 / -1; display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px;
        border: 0; padding: 0;
      }
      #trend-body[data-bluetooth] .activity-cursor { stroke: var(--ble); }
      #trend-body[data-bluetooth] #trend-cursor { accent-color: var(--ble); }
      @container activity (max-width: 28rem) {
        #trend-lines { width: 100%; }
      }
      @container activity (max-width: 12rem) {
        #trend-lines { grid-template-columns: 1fr; }
      }
      @container activity (min-width: 34rem) {
        .trend-series { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; }
        .trend-series:not([hidden]) + .trend-series { border-inline-start: 1px solid var(--edge-color); padding-inline-start: 20px; }
      }
      @container activity (max-width: 17rem) {
        #trend-body figcaption { grid-template-columns: minmax(0, 1fr); }
        #trend-body .trend-series {
          display: grid; grid-template-columns: minmax(0, 1fr) fit-content(45%);
          gap: 10px; align-items: center; min-height: 2.1rem; line-height: 1.28;
        }
        .trend-series strong { grid-area: 1 / 2; text-align: end; }
        .trend-series strong[data-missing] { font-size: var(--note); line-height: 1.35; }
        .trend-series .legend { min-width: 0; }
      }
      .history-time { display: flex; flex-wrap: wrap; align-items: center; gap: 0 12px; border-top: 1px solid var(--line); font-size: var(--body); }
      .history-time button { color: var(--wave); border: none; background: transparent; padding-inline: 5px; font-size: inherit; }
      .history-time button:disabled { color: var(--muted); cursor: default; opacity: 1; }
      .history-time button:enabled:hover { background: var(--wash); }
      .history-time input { flex: 1 1 5rem; max-width: 100%; min-width: 0; margin: 0; min-height: 44px; }
      .empty { padding: 17px; margin-top: 14px; border: 1px solid var(--line); background: var(--neutral-wash); border-radius: 9px; font-size: var(--body); }
      .plot-empty { min-height: 240px; display: grid; align-content: center; justify-items: start; gap: 6px; padding: clamp(16px, 3cqw, 32px); }
      .plot-empty svg { width: 34px; height: 34px; color: var(--wave); margin-bottom: 5px; }
      .plot-empty strong { font-size: 1.07rem; }
      #trend-empty[data-setup] { min-height: 0; margin-top: 8px; padding: 0; border: 0; background: none; }
      #trend-empty[data-setup] svg { display: none; }
      [data-local-setup] #overview-wifi-settings {
        margin-top: 8px; padding: 8px 16px; border-radius: 8px;
        background: var(--wave); color: var(--page); text-decoration: none; text-align: center;
      }
      [data-local-setup] #overview-wifi-settings:hover { text-decoration: underline; }
      [data-local-setup] .overview-layout {
        grid-template-columns: minmax(0, 1fr); gap: var(--inset);
        background: var(--panel); border: 1px solid var(--line);
        border-radius: var(--radius); padding: var(--inset);
      }
      [data-local-setup] .overview-layout .sheet { border: 0; padding: 0; }
      [data-local-setup] .roster-heading { display: none; }
      [data-local-setup] .roster { border-top: 1px solid var(--edge-color); }
      [data-local-setup] .roster dd { text-wrap: balance; }
      @container observatory (width > 36rem) {
        [data-local-setup] .roster { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 20px; }
        [data-local-setup] .roster > div { border: 0; padding-bottom: 0; }
      }
      @container observatory (width > 72rem) {
        [data-local-setup] .roster { grid-template-columns: repeat(4, minmax(0, 1fr)); }
      }
      @container observatory (width > 52rem) {
        [data-local-setup] .activity-sheet {
          display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 4px 20px;
        }
        [data-local-setup] #trend-empty { display: contents; }
        [data-local-setup] #overview-wifi-settings {
          grid-area: 1 / 2 / 3; align-self: center; margin-top: 0;
        }
      }
      #sensor-outages { width: 100%; margin: 0; font-size: var(--body); container: sensor-gaps / inline-size; }
      #sensor-outages div {
        position: relative; min-height: 45px; /* 44px hit area plus the divider */
        display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between;
        gap: 2px 12px; padding-block: 9px; border-top: 1px solid var(--line);
      }
      #sensor-outages dt { font-weight: 620; }
      #sensor-outages dd { margin: 0; color: var(--muted); overflow-wrap: anywhere; }
      @container sensor-gaps (max-width: 20em) {
        #sensor-outages div { flex-direction: column; align-items: start; }
        #sensor-outages dd { font-size: var(--note); }
      }
      .channel-plot[data-primary="true"] ~ .plot-empty {
        min-height: 0; padding: 12px 0 0; border: 0; border-top: 1px solid var(--line); border-radius: 0; background: none;
      }
      .channel-plot[data-primary="true"] ~ .plot-empty strong { font-size: var(--body); }
      .channel-plot[data-primary="true"] ~ .plot-empty svg { display: none; }
      #link-preview { overflow-wrap: anywhere; }
      #link-preview[data-primary="true"] ~ .plot-empty p { font-size: var(--body); margin-top: 0; }
      #link-preview strong { display: block; color: var(--wave); margin-block: .8rem .25rem; }
      #link-preview .link-readings { max-width: none; }
      #link-preview .link-readings > div { align-items: baseline; padding-block: .4rem; }
      #link-preview dd { margin-inline-start: auto; }
      #noise-preview { container: noise-preview / inline-size; overflow-wrap: anywhere; }
      #noise-source { margin-top: 10px; font-size: var(--body); font-weight: 600; }
      #noise-list { display: grid; gap: 8px; margin-top: 8px; }
      #noise-list button {
        display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: baseline;
        column-gap: 8px; text-align: start; overflow-wrap: anywhere;
      }
      #noise-list small { grid-column: 1 / -1; color: var(--muted); font-weight: 400; }
      #noise-list strong {
        grid-column: 2; grid-row: 1; text-align: end; font-size: 1.1rem;
        color: var(--wave); font-variant-numeric: tabular-nums;
      }
      #noise-list bdi { display: inline-block; vertical-align: top; max-width: 100%; }
      #noise-list .noise-name { grid-column: 1 / -1; margin-bottom: .3rem; }
      #noise-list .noise-pair { display: flex; flex-wrap: wrap; justify-content: space-between; gap: .25rem; }
      #noise-list .noise-pair span { font-variant-numeric: tabular-nums; color: var(--ink); }
      #noise-list .noise-action { color: var(--wave); font-weight: 600; margin-top: .35rem; }
      @container noise-preview (max-width: 24rem) {
        #noise-list button:has(.noise-path) {
          display: flex; flex-wrap: wrap; justify-content: space-between; row-gap: 3px;
        }
        #noise-list .noise-path { flex-basis: 100%; font-size: var(--note); }
        #noise-list .noise-path ~ strong { margin-inline-start: auto; font-size: var(--body); }
      }
      #overview-wifi-plot { margin-bottom: 0; overflow-wrap: anywhere; }
      #overview-wifi-plot h3 { color: var(--ink); }
      #overview-wifi-plot[data-kind="channels"] { container: channel-preview / inline-size; }
      .overview-pages { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-top: 8px; }
      .overview-pages button { padding: 0; min-width: 44px; color: var(--wave); }
      .overview-pages button[aria-disabled=true] { color: var(--muted); background: transparent; cursor: default; }
      .overview-pages .nav-icon { margin: 0; }
      .overview-pages:dir(rtl) .nav-icon { transform: scaleX(-1); }
      .overview-pages output { font-size: var(--note); text-align: center; font-variant-numeric: tabular-nums; }
      .wifi-page-tools {
        display: flex; flex-wrap: wrap; align-items: center; justify-content: center;
        column-gap: 12px; margin-block: 4px 8px;
      }
      .wifi-page-tools .overview-pages { flex: 1 1 13rem; min-width: 0; margin: 0; }
      .wifi-page-tools > button { padding: 0 4px; background: transparent; color: var(--wave); border: 0; }
      .wifi-page-tools > button:hover { text-decoration: underline; }
      #receiver-other, #rf-empty, #capture-summary, #sweep-other, #sweep-empty, #sweep-time { overflow-wrap: anywhere; min-width: 0; }
      .receiver-empty p { margin-top: 6px; }
      .inline-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 13px; }
      #rf-welcome { padding: clamp(10px, 2cqw, 18px); }
      #rf-empty, #rf-setup p { max-width: 68ch; font-size: var(--note); }
      #rf-empty { margin-top: 6px; line-height: 1.5; text-wrap: pretty; }
      #rf-empty dl {
        display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: baseline;
        gap: 4px 12px; margin: 10px 0; padding-block: 10px; border-block: 1px solid var(--line);
      }
      #rf-empty dd {
        min-width: 0; margin: 0; color: var(--ink); font-family: ui-monospace, monospace;
        font-variant-ligatures: none; text-wrap: wrap;
      }
      #rf-empty mark { background: transparent; color: var(--alert); text-decoration: underline; text-underline-offset: .2em; }
      #watch-settings { margin-top: 8px; }
      #watch-settings:not([hidden]) + .inline-actions { margin-top: 10px; }
      @container observatory (min-width: 62rem) {
        #rf-welcome:has(#rf-sources:not([hidden])) {
          display: grid; grid-template-columns: minmax(0, 1fr) auto; column-gap: 24px;
        }
        #rf-welcome:has(#rf-sources:not([hidden])) .inline-actions {
          grid-area: 1 / 2 / 3 / 3; align-self: center; margin: 0;
        }
        #rf-setup, #example-spectrum { grid-column: 1 / -1; min-width: 0; }
      }
      #rf-setup { margin-top: 12px; border-top: 1px solid var(--line); }
      #rf-setup summary { min-height: 44px; padding-block: 12px; font-weight: 600; overflow-wrap: anywhere; }
      #rf-setup p { margin: 0 0 8px; overflow-wrap: anywhere; }
      #example-spectrum { border-color: var(--edge-color); }
      #example-reading { column-gap: .6rem; }
      #example-reading > :first-child { color: var(--muted); font-size: var(--caption); font-weight: 600; }
      #example-note { display: grid; color: var(--muted); overflow-wrap: anywhere; margin-bottom: 8px; }
      #example-note strong { font-size: var(--body); color: var(--ink); }
      .sample-key { display: flex; flex-wrap: wrap; gap: 4px 14px; margin-bottom: 10px; font-size: var(--note); color: var(--muted); }
      .sample-key > :last-child { margin-inline-start: auto; }
      #example-peak { margin-top: 6px; font-size: var(--note); }
      @container observatory (max-width: 28.125rem) {
        #rf-sources, #example-toggle, #example-peak { width: 100%; }
        .sample-key > :last-child { margin-inline-start: 0; }
      }
      .wifi-hardware { margin-top: 18px; padding-top: 12px; border-top: 1px solid var(--line); }
      .metrics {
        display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px 20px;
        margin: 16px 0 8px; padding: 12px 0; border-block: 1px solid var(--line);
      }
      @container observatory (max-width: 54rem) {
        .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 12px; }
      }
      .metrics div { min-width: 0; overflow-wrap: anywhere; }
      .metrics dt, .ble-stats dt { font-size: var(--caption); color: var(--muted); line-height: 1.4; }
      .metrics dd { font-size: var(--title); font-weight: 620; margin: 2px 0 0; }
      #rf-body .metrics dd { display: flex; align-items: center; min-height: 44px; }
      #peak-jump, #sweep-peak { font: inherit; color: var(--wave); text-decoration: underline; text-underline-offset: .2em; padding: 0; text-align: start; background: transparent; border-color: transparent; }
      #rf-body .metrics .learning-value { flex-direction: column; justify-content: center; align-items: start; gap: 2px; }
      #rf-body progress { width: 0; min-width: 100%; }
      #baseline-note { font-size: var(--note); overflow-wrap: anywhere; }
      #peak-jump:hover, #sweep-peak:hover { background: var(--wash); }
      #peak-jump:focus-visible, #sweep-peak:focus-visible { outline: 2px solid var(--wave); }
      .plot { width: 100%; display: block; color: var(--muted); min-height: 112px; font-size: var(--caption); direction: ltr; }
      .plot text { fill: currentColor; font-variant-numeric: tabular-nums; }
      .gridline { stroke: var(--line); stroke-width: 1; }
      .current, .reference, .peak-hold { fill: none; stroke-linecap: round; stroke-linejoin: round; }
      .current { stroke: var(--wave); stroke-width: 2.4; }
      .reference { stroke: var(--ref); stroke-width: 1.4; stroke-dasharray: 5 5; }
      .cursor, .activity-cursor { stroke: var(--wave); stroke-width: 1.2; stroke-dasharray: 3 3; }
      .hot { stroke: var(--alert); stroke-width: 1.5; stroke-dasharray: 3 4; }
      .trend-ble { stroke: var(--ble); stroke-dasharray: 6 4; }
      .trend-strength { stroke: var(--ref); }
      .trend-point { stroke: var(--panel); stroke-width: 2; fill: var(--wave); }
      .trend-point.ble { fill: var(--ble); }
      .reading { display: grid; grid-template-columns: minmax(120px,1fr) minmax(0,1fr); align-items: center; gap: 5px 14px; padding: 9px 4px 2px; font-size: var(--body); }
      .reading label { display: grid; gap: 1px; }
      .cursor-tools {
        display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center;
        gap: 5px 8px; overflow-wrap: anywhere;
      }
      .reading.frequency-control { padding-block: 4px 7px; row-gap: 9px; }
      .cursor-tools input { grid-column: 1 / -1; }
      .marker-toggle {
        grid-area: 1 / 2; padding: 4px; background: transparent; border-color: transparent;
        font-size: var(--note); color: var(--wave);
      }
      .marker-toggle:hover { background: var(--wash); }
      .trace-marker { fill: var(--ink); stroke: var(--panel); stroke-width: 1.8; pointer-events: none; }
      .marker-comparison { border-top: 1px solid var(--line); padding-block: 5px; row-gap: 8px; }
      .marker-value {
        justify-self: start; align-content: center; min-width: 0; justify-content: start; text-align: start; font-weight: inherit;
        padding: 3px 0; background: transparent; border-color: transparent; line-height: inherit;
      }
      .marker-value:hover { background: var(--wash); }
      .marker-value strong { text-decoration: underline; text-underline-offset: .2em; }
      .marker-delta { text-wrap: balance; }
      .marker-value > :first-child::before {
        display: inline-block; content: ""; width: .56em; height: .56em;
        background: currentColor; transform: rotate(45deg); margin: 0 .55em .08em .15em;
      }
      .reading input { min-height: 44px; min-width: 0; width: 100%; margin: 0; }
      input[type="range"] {
        cursor: pointer;
        scroll-margin-block: min(4.5rem, 26vh) min(7rem, 40vh);
        scroll-margin-inline: 6px;
      }
      /* These histories put their time readout above the slider. */
      #trend-cursor, #mesh-cursor { scroll-margin-block: min(7rem, 40vh) 8px; }
      input[type="range"]:disabled { cursor: default; }
      .reading output, .marker-value, .marker-delta, #heat-reading, #event-value .levels { font-size: var(--note); overflow-wrap: anywhere; }
      .reading output, .marker-value, .marker-delta, #heat-reading {
        display: flex; flex-wrap: wrap; align-items: baseline; gap: .125rem 1rem;
        font-variant-numeric: tabular-nums;
      }
      .reading output, .marker-delta { justify-content: end; text-align: end; }
      .reading output strong, .marker-value strong, #heat-reading strong { font-weight: 650; color: var(--wave); }
      .chart-reading { border-top: 1px solid var(--line); }
      .water { padding-top: 12px; }
      #heat-gaps { justify-content: space-between; margin-top: 6px; }
      #heat-gap-count { font-size: var(--note); }
      #heat-gap-count::before { content: ""; display: inline-block; width: 1.5rem;
        margin-inline-end: 8px; border-top: 2px dashed #ffe9b9; vertical-align: middle; }
      #heat-inspector { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 18px; padding-top: 10px;
        scroll-margin-block-end: 12px; font-size: var(--body); }
      #heat-controls { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center;
        gap: 0 8px; border: 0; min-width: 0; flex: 1 1 16rem; font-size: inherit; font-weight: 620; }
      #heat-report { grid-column: 1 / -1; grid-row: 2; width: 100%; min-width: 0; text-align: start; }
      #heat-latest { grid-column: 2; grid-row: 1; }
      #heat-inspector .numeric { flex: 2 1 22ch; min-width: 0; overflow-wrap: anywhere; }
      #heat-at { display: block; margin-bottom: 4px; }
      #heat-change { margin-top: 4px; font-weight: 620; }
      .water h3 { margin-bottom: 5px; }
      figcaption { font-size: var(--note); display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 4px 15px; }
      .legend { display: inline-flex; align-items: center; gap: 6px; }
      .line-key { width: 19px; border-bottom: 2px solid var(--wave); }
      .baseline-key { border-color: var(--ref); border-bottom-style: dashed; }
      .ble-key { border-color: var(--ble); border-bottom-style: dashed; }
      .strength-key { border-color: var(--ref); }
      .ble-typical { stroke: var(--ble); }
      .signal-key { border-color: var(--ble); }
      #ble-signal-title { width: 100%; margin-bottom: 4px; }
      #ble-history input { accent-color: var(--ble); }
      :is(#ble-history, #trend-body) .history-time { padding-top: 6px; row-gap: 6px; }
      .history-time:has(.previous-change:not([hidden])) {
        display: grid; grid-template-columns: minmax(0, 1.25fr) repeat(2, minmax(0, 1fr));
        font-size: var(--note); column-gap: 6px;
      }
      .history-time:has(.previous-change:not([hidden])) input { grid-column: 1 / -1; width: 100%; }
      .history-time:has(.previous-change:not([hidden])) button { padding: 2px; line-height: 1.2; overflow-wrap: anywhere; }
      #trend-time:has(#trend-gap:not([hidden])) { font-size: var(--note); gap: 4px 8px; }
      #trend-time:has(#trend-gap:not([hidden])):has(#trend-previous:not([hidden])) {
        grid-template-columns: repeat(4, minmax(0, 1fr));
      }
      @container activity (width < 28rem) {
        #trend-time:has(#trend-gap:not([hidden])):has(#trend-previous:not([hidden])) {
          grid-template-columns: repeat(2, minmax(0, 1fr));
        }
      }
      @container activity (width < 20rem) {
        #trend-time:has(#trend-gap:not([hidden])) input { flex-basis: 100%; }
        #trend-time:has(#trend-gap:not([hidden])) button { flex: 1 1 0; padding-inline: 2px; overflow-wrap: anywhere; }
      }
      #ble-readout {
        display: flex; flex-wrap: wrap; gap: 2px 12px; font-size: var(--body); margin-top: 8px;
        overflow-wrap: anywhere; font-variant-numeric: tabular-nums; min-height: 2.8em;
      }
      #ble-readout span:first-child { flex-basis: 100%; color: var(--muted); }
      #ble-history .activity-cursor { stroke: var(--ble); }
      .trend-point.strongest, .trend-point.strength { fill: var(--ref); }
      #ble-history-note { margin: 12px 0 0; }
      .heat-key { display: inline-flex; gap: 1px; }
      .heat-key i { display: inline-block; width: 9px; height: 9px; }
      .peak-key { border-color: var(--ble); border-bottom-style: dotted; }
      .peak-hold { stroke: var(--ble); stroke-width: 1.7; stroke-dasharray: 2 3; }
      .capture-gap-back { stroke: #132544; stroke-width: 3; }
      .capture-gap { stroke: #ffe9b9; stroke-width: 1.5; stroke-dasharray: 4 4; }
      .capture-note { font-size: var(--note); margin: 6px 0; overflow-wrap: anywhere; }
      .peak-toggle { min-height: 44px; cursor: pointer; }
      .peak-toggle input { margin: 0; }
      .sweep-pickers { display: flex; flex-wrap: wrap; gap: 8px 14px; max-width: 100%; }
      #sweep-range-line { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 14px; font-size: var(--body); margin-bottom: 8px; overflow-wrap: anywhere; }
      #sweep-time { display: flex; flex-wrap: wrap; column-gap: 1.25rem; }
      #sweep-time span, #sweep-peak span, #sweep-range span { display: inline-block; max-width: 100%; vertical-align: top; }
      #sweep-coverage { color: var(--wave); }
      #sweep-peak { display: block; }
      #sweep-back { display: block; margin: 6px 0 10px auto; font-size: var(--note); }
      #sweep-overlap { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 16px; padding: 8px 0; font-size: var(--body); }
      #sweep-segment { flex: 1 1 25ch; display: grid; overflow-wrap: anywhere; }
      #sweep-segment span:first-child { font-size: var(--note); color: var(--muted); }
      #sweep-back span { display: inline-block; max-width: 100%; }
      #sweep-unit, #rf-unit { text-wrap: pretty; overflow-wrap: anywhere; }
      #sweep-gaps { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 6px; font-size: var(--note); }
      #sweep-gap-key { overflow-wrap: anywhere; padding-block: 5px; }
      #sweep-gap-key span { display: inline-block; max-width: 100%; }
      #sweep-gap-key span:nth-child(2) { color: var(--ink); font-weight: 600; }
      #sweep-gap-next { padding-inline: 3px; border: 0; font-size: inherit; background: transparent; color: var(--wave); }
      #sweep-gap-next:hover { background: var(--wash); }
      #sweep-gap-next:focus-visible { outline-offset: 0; }
      .gap-marker { fill: none; stroke: var(--ink); stroke-width: 2; pointer-events: none; }
      .sweep-gap { fill: url(#survey-hatch); }
      .sweep-trace { stroke: var(--wave); stroke-width: 2.1; fill: none; }
      .sweep-band-mark { fill: var(--wash); stroke: var(--line); stroke-width: 1; }
      .paired { display: grid; gap: 16px; grid-template-columns: minmax(0,1.6fr) minmax(284px,1fr); align-items: start; }
      .paired > .sheet { container: source / inline-size; }
      .paired h2 { display: flex; align-items: center; gap: 10px; }
      .paired h2 .nav-icon { color: var(--wave); margin: 0; flex: none; }
      #ble-title .nav-icon { color: var(--ble); }
      .subtle { font-size: var(--note); }
      .scroller {
        max-width: 100%; overflow: auto; max-height: clamp(280px, 46dvh, 480px);
        margin-top: 12px; border-block: 1px solid var(--line); scrollbar-color: var(--field-edge) var(--page);
      }
      table { width: 100%; border-collapse: collapse; font-size: var(--body); text-align: start; }
      th, td { padding: 9px 8px; border-bottom: 1px solid var(--line); text-align: start; }
      th { font-weight: 600; background: var(--panel); position: sticky; inset-block-start: 0; z-index: 1; }
      thead th { font-size: min(1em, var(--note)); background: var(--neutral-wash); color: var(--muted); }
      tbody tr:hover { background: color-mix(in srgb, var(--wash) 60%, transparent); }
      .scroller :focus-visible { outline-offset: -2px; }
      :is(td, dd, output) { font-variant-numeric: tabular-nums; }
      tr:last-child > td { border-bottom: 0; }
      tr:focus-within { background: var(--wash); }
      td:first-child { overflow-wrap: anywhere; }
      #wifi-table { container: channels / inline-size; font-variant-numeric: tabular-nums; }
      #wifi-table :is(td, th:not(:first-child)) { text-align: end; }
      #wifi-rows th { position: static; background: transparent; font-weight: 580; }
      #wifi-rows tr:last-child th { border-bottom: 0; }
      #wifi-rows tr:hover { background: var(--wash); }
      #wifi-rows .muted { font-size: var(--note); font-weight: 500; }
      @container channels (max-width: 32rem) {
        #wifi-table table, #wifi-rows { display: block; }
        #wifi-table thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
        #wifi-rows tr { display: grid; padding: .5rem 0; border-bottom: 1px solid var(--line); }
        #wifi-rows tr:last-child { border-bottom: 0; }
        #wifi-rows :is(th, td) { padding: .2rem .25rem; border: 0; overflow-wrap: anywhere; }
        #wifi-rows td { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr); gap: .5rem; }
        #wifi-rows td::before { content: attr(data-label) / ""; text-align: start; color: var(--muted); }
        #wifi-rows td:first-of-type { grid-template-columns: minmax(0, 1fr) auto; row-gap: 0; }
      }
      .channel-plot { margin: 12px 0; padding: 12px; background: var(--neutral-wash); border: 1px solid var(--line); border-radius: 8px; }
      .activity-sheet .channel-plot:not([data-primary="true"]) {
        background: transparent; padding: 12px 0 0; margin: 8px 0 0;
        border: 0; border-top: 1px solid var(--line); border-radius: 0;
      }
      #preview-update:not([hidden]) ~ :nth-child(1 of .channel-plot:not([hidden])) {
        border-top: 0; padding-top: 0;
      }
      #overview-wifi-note { margin-top: 4px; font-size: var(--caption); }
      .bar-list { list-style: none; padding: 0; margin: 9px 0 0; }
      .queue dl { margin: 8px 0 0; font-variant-numeric: tabular-nums; }
      .queue dl > div { display: flex; flex-wrap: wrap; gap: 2px 12px; align-items: baseline; margin: 4px 0; }
      .queue dd { margin-inline-start: auto; font-weight: 650; overflow-wrap: anywhere; }
      .queue h4 { margin: 10px 0 0; font-size: .9em; font-weight: 600; color: var(--muted); }
      .queue dl + h4 { border-top: 1px solid var(--line); padding-top: 10px; }
      #wifi-survey, #wifi-tx { display: grid; gap: 8px; }
      #wifi-tx-levels { display: grid; gap: 10px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
      .channel-segments { display: flex; gap: 2px; height: 12px; margin: 4px 0; direction: ltr; color: var(--wave); }
      .channel-segments > i { flex: 1; background: currentColor; border-radius: 2px; }
      .channel-segments > .disabled { border: 1px solid; background: repeating-linear-gradient(135deg, transparent 0 2px, currentColor 2px 3px); }
      @media (forced-colors: active) { .channel-segments > i { forced-color-adjust: none; color: CanvasText; } }
      #wifi-tx-levels > div { display: grid; gap: 5px; }
      #wifi-tx-levels .setting {
        display: grid; grid-template-columns: minmax(0, 1fr) fit-content(70%);
        gap: 10px; align-items: baseline; color: var(--muted); font-size: var(--note);
      }
      #wifi-tx-levels bdi { color: var(--ink); font-size: var(--body); text-align: end; }
      #wifi-tx-title, #wifi-observer { text-wrap: balance; }
      #wifi-tx-levels dl > div { align-items: baseline; }
      #wifi-tx-levels dt { color: var(--muted); }
      #wifi-tx-levels:not([hidden]) + #wifi-links-missing, #wifi-tx-levels > div + div { border-top: 1px solid var(--line); padding-top: 10px; }
      #wifi-survey-limits { border-top: 1px solid var(--line); padding-top: 10px; }
      #wifi-survey-limits h4 { margin: 0; font-size: var(--body); }
      #wifi-survey-limits-table { container-type: inline-size; }
      #wifi-survey-limits table {
        margin-block: 6px; font-size: clamp(var(--caption), 5.7cqi, var(--body));
        font-variant-numeric: tabular-nums;
      }
      #wifi-survey-limits :is(th, td) { padding: 7px 1px; overflow-wrap: anywhere; }
      #wifi-survey-limits :is(th, td):not(:first-child) { text-align: end; padding-inline-start: 4px; }
      #wifi-survey-limits th { position: static; background: transparent; vertical-align: bottom; }
      /* Reserve enough space for each value before wrapping longer headings. */
      #wifi-survey-limits tbody :is(th,td) { overflow-wrap: break-word; }
      #wifi-survey-limits thead small { display: block; font-size: var(--caption); font-weight: 400; color: var(--muted); }
      #wifi-survey-limits tbody th { font-weight: 550; }
      #wifi-survey-limits tbody tr:last-child th { border: 0; }
      #wifi-channel-busy-values { grid-template-columns: minmax(0, 1fr) auto; }
      #wifi-channel-busy-values li { row-gap: 4px; overflow-wrap: anywhere; }
      #wifi-channel-busy-values :is(meter, small) { grid-column: 1 / -1; }
      #wifi-channel-busy-values meter { grid-row: 2; }
      #wifi-channel-busy-values small { font-size: var(--note); }
      #wifi-channel-busy-values small, #wifi-interval { text-wrap: pretty; }
      :is(#wifi-survey, #wifi-tx-levels) dl { display: grid; gap: 5px; margin: 8px 0; font-size: var(--body); }
      :is(#wifi-survey, #wifi-tx-levels) dl > div { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px; }
      :is(#wifi-survey, #wifi-tx-levels) dt { text-wrap: balance; overflow-wrap: anywhere; }
      :is(#wifi-survey, #wifi-tx-levels) dd { margin: 0; font-weight: 600; font-variant-numeric: tabular-nums; }
      #wifi-noise { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px; font-size: var(--body); }
      .bar-list, .busy-plot { display: grid; grid-template-columns: minmax(5.5rem, 1fr) minmax(2rem, 1fr) minmax(4.5rem, auto); align-items: center; gap: 8px; font-size: var(--body); }
      .bar-list { row-gap: 0; }
      .bar-list li { display: grid; grid-column: 1 / -1; grid-template-columns: subgrid; align-items: center; padding-block: 6px; border-top: 1px solid var(--line); }
      :is(#wifi-radio-bars, #wifi-airtime-bars, #overview-wifi-plot[data-kind="airtime"] .bar-list) li {
        grid-template-columns: minmax(0, 1fr) auto; gap: 4px 8px; overflow-wrap: anywhere;
      }
      :is(#wifi-radio-bars, #wifi-airtime-bars, #overview-wifi-plot[data-kind="airtime"] .bar-list) meter { grid-row: 2; grid-column: 1 / -1; }
      .channel-results li { padding: 0; }
      .channel-results :is(details, summary) { display: grid; grid-column: 1 / -1; grid-template-columns: subgrid; }
      .channel-results summary { align-items: center; color: var(--ink); cursor: pointer; min-height: 44px; padding-block: 6px; }
      .channel-results details::details-content { grid-column: 1 / -1; }
      .channel-results summary:focus-visible { position: relative; z-index: 1; outline-offset: 2px; }
      #wifi-band-status:empty { margin: 0; }
      #wifi-band-other { min-height: 44px; }
      #wifi-band-other, #wifi-alternative { max-width: 100%; margin-top: 8px; overflow-wrap: anywhere; text-align: start; }
      #wifi-interfaces { margin-top: 14px; }
      #wifi-interface-list { display: flex; flex-wrap: wrap; gap: 6px; margin-block: 6px; }
      #wifi-interface-list button:has(small) { flex: 1 1 10rem; flex-direction: column; align-items: flex-start; text-align: start; gap: 4px; }
      #wifi-interface-list button small { color: var(--muted); font-weight: 400; }
      #wifi-interface-list button { min-height: 44px; max-width: 100%; color: var(--wave); overflow-wrap: anywhere; }
      #wifi-busy-value { text-align: end; }
      #wifi-frequency { text-wrap: balance; }
      #wifi-band-other, #wifi-view-phy, #wifi-current-results, #wifi-alternative {
        justify-self: start; color: var(--wave); background: transparent; border: 0; padding: 0;
        text-align: start; text-wrap: balance; text-decoration: underline; text-underline-offset: 3px;
      }
      .channel-results summary::-webkit-details-marker { display: none; }
      .channel-results summary > span:first-child { display: flex; align-items: center; gap: .6rem; text-wrap: balance; }
      .channel-results summary > span:first-child::before {
        content: ""; flex: none; width: .42rem; height: .42rem; border: solid var(--wave);
        border-width: 0 2px 2px 0; transform: rotate(-45deg);
      }
      .channel-results details[open] summary > span:first-child::before { transform: rotate(45deg); }
      .channel-results :is(summary:hover, details[open] summary) { color: var(--wave); }
      .channel-results details:not([open]) > div { display: none; }
      .channel-results details > div {
        grid-column: 1 / -1; margin: 0 0 10px; padding: 10px; background: var(--panel); border-radius: 6px;
        overflow-wrap: anywhere; font-variant-numeric: tabular-nums;
      }
      .channel-results dl { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr); gap: 6px; margin: 0; }
      .channel-results dt { color: var(--muted); }
      .channel-results p { margin: 0 0 6px; font-weight: 650; }
      .channel-results dl + p { padding-top: 8px; margin-top: 8px; border-top: 1px solid var(--line); }
      .channel-results dd { margin: 0; text-align: end; }
      #overview-wifi-bars details > div { margin-block-start: 4px; background: var(--neutral-wash); }
      #overview-wifi-bars .channel-frequency {
        grid-column: 1 / -1; color: var(--muted); font-size: var(--note); font-weight: 550;
      }
      @container channel-preview (min-width: 32rem) {
        /* Align both scale headings while retaining each heading before its readings in the DOM. */
        .channel-results details[open] > div:has(dl + p) {
          display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 1.5rem;
        }
        .channel-results p { order: -1; }
        .channel-results dl + p { padding: 0; margin: 0 0 6px; border: 0; }
        .channel-results :is(dl + p, dl + p + dl) { padding-inline-start: 1.5rem; border-inline-start: 1px solid var(--line); }
        .channel-results dl:only-of-type { grid-template-columns: auto 1fr auto 1fr; column-gap: 1rem; }
      }
      #wifi-inventory-filters { display: flex; flex-wrap: wrap; gap: 10px; }
      #wifi-inventory-filters .control { flex: 1 1 10rem; margin-top: 10px; }
      #wifi-inventory-filters select { width: 100%; text-overflow: ellipsis; }
      #page-sources :is(h2,h3)[tabindex="-1"] { scroll-margin-block-start: 4rem; }
      :is(#source-nav-toggle, #path-tips-toggle) {
        display: inline-flex; gap: 12px; align-items: center; padding-inline: 8px;
        background: transparent; color: var(--wave); border-color: transparent;
      }
      :is(#source-nav-toggle, #path-tips-toggle)::after {
        content: ''; width: .45rem; height: .45rem; flex: none; margin-block-end: 3px;
        border: solid currentColor; border-width: 0 2px 2px 0; transform: rotate(45deg);
      }
      :is(#source-nav-toggle, #path-tips-toggle)[aria-expanded="true"]::after { transform: rotate(225deg); margin-block: 4px 0; }
      #source-sections {
        display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr));
        gap: 8px 12px; margin-block: -4px 16px; padding-block: 8px;
        border-block: 1px solid var(--line);
      }
      #source-sections button {
        display: flex; align-items: center; justify-content: space-between; gap: 8px;
        background: transparent; border: 0; text-align: start; overflow-wrap: anywhere;
      }
      #source-sections button::after { content: '↓'; color: var(--wave); }
      #source-nav button:hover, .source-back:hover { background: var(--wash); }
      .source-heading { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; }
      .source-heading:has(.source-back:not([hidden])) { margin-bottom: 6px; }
      .source-heading > :is(h2,h3) { min-width: 0; overflow-wrap: anywhere; }
      .source-back {
        display: inline-flex; align-items: center; gap: 6px; padding-inline: 4px;
        border: 0; background: transparent; color: var(--wave); font-size: var(--note);
      }
      .source-back::before { content: '←' / ''; font-size: var(--title); }
      .source-back[data-menu]::before { content: '↑' / ''; }
      .source-heading:has(.source-back:not([hidden])) > :is(h2,h3) { flex: auto; }
      #wifi-band-summary { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 12px; width: 100%; }
      #wifi-band-scope { font-weight: 650; color: var(--ink); }
      #wifi-band-axis { font-size: var(--note); font-variant-numeric: tabular-nums; }
      #wifi-band-bars .bar-detail, #overview-wifi-plot[data-kind="inventory"] .bar-detail { font-weight: 650; }
      .bar-detail { text-align: end; }
      meter { width: 100%; height: .85rem; accent-color: var(--wave); }
      meter::-webkit-meter-bar { background: var(--line); border: 0; border-radius: 4px; }
      meter::-webkit-meter-optimum-value { background: var(--wave); border-radius: 4px; }
      meter::-moz-meter-bar { background: var(--wave); border-radius: 4px; }
      .band-scale { position: relative; display: block; min-width: 0; }
      /* Size both segments against the same box, independent of the browser's native fill height. */
      .band-scale meter {
        display: block; appearance: none; height: .65rem; border: 0; border-radius: 2px;
        background: linear-gradient(var(--positive), var(--positive)) left center / var(--count-width) 100% no-repeat;
      }
      .band-scale meter:dir(rtl) { background-position: right center; }
      .band-scale meter::-webkit-meter-bar { background: transparent; }
      #overview-wifi-bars button {
        justify-content: start; padding: 0; border: 0; text-align: start; color: var(--wave);
        font-size: inherit; text-decoration: underline; text-underline-offset: 3px; overflow-wrap: anywhere;
      }
      @container (max-width: 32rem) {
        :is(#wifi-band-bars, #overview-wifi-plot[data-kind="inventory"]) li {
          grid-template-columns: minmax(0, 1fr) auto; gap: 0 8px; padding-block: 4px 10px;
        }
        #wifi-band-bars li { gap: 4px 8px; text-wrap: balance; }
        .band-scale { grid-row: 2; grid-column: 1 / -1; }
      }
      .band-scale meter::-webkit-meter-optimum-value { background: var(--positive); border-radius: 2px; }
      .band-scale meter::-moz-meter-bar { background: var(--positive); border-radius: 2px; }
      .band-scale i {
        position: absolute; inset-block: 0; border-radius: 2px; pointer-events: none;
        inset-inline-start: var(--count-width);
        background: repeating-linear-gradient(120deg, var(--muted) 0 2px, transparent 2px 4px);
      }
      @media (forced-colors: active) {
        .band-scale i { background: none; border: 1px dashed CanvasText; }
      }
      .ble-stats { display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 12px; margin: 16px 0 0; padding-top: 12px; border-top: 1px solid var(--line); }
      .ble-stats > div { min-width: 0; overflow-wrap: anywhere; }
      .ble-stats dd { font-size: var(--title); font-weight: 650; margin: 4px 0 0; }
      @container (max-width: 24rem) {
        .ble-stats { grid-template-columns: 1fr; gap: 6px; margin-top: 12px; }
        .ble-stats > div {
          display: grid; grid-template-columns: minmax(0, 1fr) max-content;
          align-items: baseline; column-gap: 8px;
        }
        .ble-stats dt { text-wrap: balance; }
        .ble-stats dd { margin: 0; font-size: var(--note); }
      }
      #ble-tx-summary { border-top: 1px solid var(--line); margin: 12px 0 0; padding-block-start: 10px; }
      #ble-tx-summary div { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 2px 12px; }
      #ble-tx-summary dt { font-size: var(--body); }
      #ble-tx-summary dd { margin: 0; }
      #ble-tx-value { font-weight: 650; }
      #ble-tx-note { flex-basis: 100%; font-size: var(--note); }
      #scanner-summary, #ble-unmatched { margin: 12px 0 0; font-size: var(--body); }
      :is(#scanner-summary, #ble-unmatched) > div {
        display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 2px 8px;
        border-top: 1px solid var(--line); padding-block: 7px;
      }
      #ble-mode-info { display: flex; align-items: center; flex-wrap: wrap; gap: 2px 14px; }
      #ble-mode-info button {
        min-height: 44px; padding: 0; border: 0; color: var(--wave);
        text-decoration: underline; text-underline-offset: 3px; font-size: var(--body);
      }
      :is(#scanner-summary, #ble-unmatched) dd { margin: 0; font-weight: 650; }
      :is(#scanner-summary, #ble-unmatched) dd + dd { grid-column: 1 / -1; color: var(--muted); font-weight: 400; font-size: var(--note); }
      #ble-unmatched dt { text-wrap: balance; }
      #ble-unmatched-note { text-wrap: pretty; }
      .source-page .coverage { margin-top: 16px; }
      #source-nav + .coverage { margin-top: 0; }
      .coverage + .paired { margin-top: 16px; }
      .paired:has(> .ble-section:first-child) { grid-template-columns: minmax(0, 1fr); }
      @container observatory (min-width: 860px) {
        .paired > .ble-section:first-child .ble-body:has(#ble-history:not([hidden])) {
          display: grid; grid-template-columns: minmax(300px, 1fr) minmax(0, 1.6fr);
          gap: 20px; align-items: start;
        }
      }
      #scanner-review { margin-top: 12px; overflow-wrap: anywhere; }
      #scanner-review p { margin: 4px 0 10px; }
      #scanner-review-change, #scanner-search-change {
        color: var(--alert); font-size: var(--note); text-wrap: pretty;
      }
      #scanner-review-change:not(:empty), #scanner-search-change:not(:empty) {
        border-inline-start: 2px solid currentColor; padding-inline-start: 10px;
      }
      #scanner-review-change:not(:empty) { margin-block-end: 12px; }
      #scanner-search-notice { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; }
      #scanner-search-notice:has(button:not([hidden])) { margin-block: 10px; }
      #scanner-search-dismiss { font-size: var(--note); min-height: 44px; }
      #scanner-review-actions { display: flex; flex-wrap: wrap; gap: 10px; }
      @container observatory (max-width: 32rem) {
        #scanner-review-actions button { flex: 1 1 100%; }
      }
      #scanner-pair fieldset { margin: 16px 0; padding: 0; border: 0; min-width: 0; max-width: 46rem; }
      #scanner-pair legend { padding: 0; font-weight: 650; }
      #scanner-pair fieldset > div {
        display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr));
        gap: 10px; margin-top: 6px;
      }
      #scanner-pair label { display: block; color: var(--muted); font-size: var(--note); }
      #scanner-pair select { width: 100%; margin-top: 3px; text-overflow: ellipsis; }
      #scanner-review-rows {
        display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 20rem), 1fr));
        gap: 16px 24px; margin-top: 16px;
      }
      .reading-comparison { grid-column: 1 / -1; max-width: 46rem; min-width: 0; }
      .reading-comparison table { table-layout: fixed; font-variant-numeric: tabular-nums; }
      .reading-comparison :is(th,td) { padding: 6px 2px; vertical-align: middle; line-height: 1.25; }
      .reading-comparison :is(th,td):not(:first-child) { text-align: center; }
      .reading-comparison tbody td { font-weight: 500; }
      .scanner-comparison .unknown-report { font-size: var(--caption); }
      .reading-comparison tbody td + td { border-inline-start: 1px solid var(--line); }
      .reading-comparison thead th { color: var(--wave); }
      .reading-comparison th:first-child { width: 36%; }
      .reading-comparison tbody th { position: static; color: var(--muted); font-weight: 500; }
      .scanner-comparison tbody th { font-size: var(--note); text-wrap: balance; }
      .reading-comparison tbody tr:last-child > th { border-bottom: 0; }
      .reading-comparison tbody tr:hover > :is(th,td) { background: var(--wash); }
      #scanner-review .scanner-comparison p { margin: 10px 0 0; line-height: 1.35; }
      #scanner-order { display: flex; align-items: center; gap: 8px; min-height: 44px; margin-top: 8px; cursor: pointer; }
      #scanner-order input { width: 1.1rem; height: 1.1rem; accent-color: var(--wave); margin: 0; }
      #scanner-review-rows:has(details) { align-items: start; row-gap: 0; margin-top: 8px; }
      #scanner-review-rows details { min-width: 0; border-top: 1px solid var(--line); }
      #scanner-review-rows details[open] { padding-block-end: 14px; }
      #scanner-review-rows summary {
        display: grid; grid-template-columns: minmax(0,1fr) auto; align-items: center;
        gap: 3px 12px; min-height: 44px; padding: 12px 4px; cursor: pointer; list-style: none;
      }
      #scanner-review-rows summary::-webkit-details-marker { display: none; }
      #scanner-review-rows summary::after {
        content: ""; grid-column: 2; grid-row: 1 / 3; width: .44rem; height: .44rem;
        border: solid var(--wave); border-width: 0 2px 2px 0; transform: rotate(45deg);
      }
      #scanner-review-rows details[open] summary::after { transform: rotate(225deg); }
      #scanner-review-rows summary:hover { background: var(--wash); }
      #scanner-review-rows summary > span {
        display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 2px 10px;
      }
      #scanner-review-rows summary > span:first-child { font-weight: 650; }
      #scanner-review-rows summary > span:first-child > span, #scanner-review-rows summary > span + span {
        font-size: var(--note); font-weight: 400; color: var(--muted); font-variant-numeric: tabular-nums;
      }
      #scanner-review-rows summary strong { color: var(--wave); font-weight: 600; }
      #scanner-review-rows article { border-top: 1px solid var(--line); padding-top: 12px; }
      #scanner-review-rows h4 { margin: 0; font-size: 1rem; }
      #scanner-review-open, #scanner-review-close { min-height: 44px; max-width: 100%; }
      .adapter-details { margin-block-start: 10px; }
      .adapter-details > summary { border-radius: 6px; outline-offset: 2px; }
      .adapter-details > summary:focus-visible { background: var(--wash); }
      .adapter-details > p { margin-block: 8px 10px; }
      #wifi-adapter-queue-rows, #wifi-role-rows { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 290px), 1fr)); gap: 12px 24px; }
      :is(#wifi-adapter-queue-rows, #wifi-role-rows) section { border-top: 1px solid var(--line); }
      #wifi-role-rows[tabindex="0"] { max-height: 24rem; overflow: auto; }
      #wifi-role-rows h4 { font-size: var(--body); margin: 10px 0 6px; }
      #wifi-role-rows ul { list-style: none; padding: 0; margin: 0; font-size: var(--note); line-height: 1.5; }
      #wifi-role-rows li { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 8px; padding: 3px 0; overflow-wrap: anywhere; }
      #wifi-role-rows li::before { content: ''; width: 5px; height: 5px; align-self: center; background: var(--wave); border-radius: 50%; }
      #wifi-role-rows small { margin-inline-start: auto; padding-inline: 6px; border-radius: 4px; background: var(--wash); color: var(--muted); font-size: var(--caption); }
      #wifi-adapter-queue-rows meter { display: block; margin-block: 4px 8px; }
      #wifi-physical { margin-top: 16px; }
      #wifi-physical-list { display: grid; gap: 0 18px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr)); margin: 8px 0; max-height: 22rem; overflow: auto; padding: 0; list-style: none; }
      #wifi-physical-list[tabindex="-1"] { max-height: none; }
      #wifi-physical-title { margin: 0; font-size: inherit; }
      #wifi-physical-list li { display: grid; align-content: start; gap: 4px; border-top: 1px solid var(--line); padding: 10px 0; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
      #wifi-physical-list small { color: var(--muted); font-size: .9em; }
      #wifi-antennas[tabindex="-1"] { max-height: none; }
      #wifi-antennas :is(th, td) { padding-inline: 3px; }
      #wifi-antennas thead th { overflow-wrap: normal; }
      #wifi-antennas tbody td { overflow-wrap: anywhere; }
      #wifi-antennas caption { text-align: start; padding: 10px 0; color: var(--muted); }
      #wifi-hardware-table[data-compact] { max-height: none; }
      #wifi-hardware-table { font-size: var(--body); line-height: 1.45; overflow-wrap: anywhere; }
      #wifi-hardware-rows { list-style: none; padding: 0; margin: 0; }
      #wifi-hardware-rows > li { padding: 12px 0; border-top: 1px solid var(--line); }
      #wifi-hardware-rows h4 { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 2px 12px; font-size: inherit; margin: 0 0 4px; }
      #wifi-hardware-rows h4 span, #wifi-hardware-rows dt, #wifi-hardware-rows small { font-weight: 400; color: var(--muted); }
      #wifi-hardware-rows dl { margin: 6px 0 0; font-variant-numeric: tabular-nums; }
      #wifi-hardware-rows dl div { display: flex; flex-wrap: wrap; gap: 0 8px; margin-top: 4px; }
      #wifi-hardware-rows dd { margin: 0; margin-inline-start: auto; text-align: end; font-weight: 620; }
      #wifi-hardware-rows h5 { font: inherit; font-weight: 620; margin: 12px 0 0; }
      #wifi-hardware-rows :is(.edmg, .wifi-modes, .s1g) dd span { display: inline-block; max-width: 100%; }
      #wifi-hardware-rows .s1g { border-inline-start: 2px solid var(--wave); padding-inline-start: 10px; }
      #wifi-hardware-rows .s1g [data-conflict] dd { color: var(--alert); }
      #wifi-hardware-rows summary { cursor: pointer; min-height: 44px; padding-block: 10px; color: var(--wave); font-weight: 650; }
      #wifi-hardware-rows table { font-variant-numeric: tabular-nums; }
      #wifi-hardware-rows :is(th, td) { padding: 7px 2px; position: static; background: transparent; }
      #wifi-hardware-rows :is(th, td):not(:first-child) { width: 1%; text-align: end; padding-inline-start: 10px; }
      #wifi-hardware-rows thead th { overflow-wrap: normal; }
      #wifi-hardware-rows small span { white-space: nowrap; }
      #wifi-hardware-rows tbody th { font-weight: 500; }
      #wifi-hardware-rows tr:last-child th[scope="row"] { border: 0; }
      #wifi-hardware-rows .frequency-details { margin-block: 10px; container: frequencies / inline-size; }
      #wifi-hardware-rows .frequency-details summary { padding-inline: 6px; border-radius: 6px; outline-offset: -2px; }
      #wifi-hardware-rows .frequency-details summary:focus-visible { background: var(--wash); }
      #wifi-hardware-rows .frequency-details > small { margin-block: 6px 10px; }
      #wifi-hardware-rows .frequency-details table { font-size: var(--note); }
      #wifi-hardware-rows .frequency-details thead th { position: sticky; inset-block-start: 0; background: var(--panel); overflow-wrap: anywhere; vertical-align: bottom; }
      #wifi-hardware-rows .frequency-details thead small { font-size: var(--caption); }
      #wifi-hardware-rows .radar-frequencies td small { font-size: inherit; }
      #wifi-hardware-rows .frequency-details tbody tr:hover { background: var(--wash); }
      #wifi-hardware-rows .frequency-details :is(th, td):not(:first-child) { width: auto; padding-inline-start: 4px; }
      #wifi-hardware-rows .frequency-details tbody th { font-weight: 600; }
      #wifi-hardware-rows :is(.radar-frequencies, .restriction-frequencies, .channel-frequencies) :is(th, td):nth-child(2) { text-align: start; }
      #wifi-hardware-rows :is(.restriction-frequencies, .channel-frequencies) th:first-child { width: 40%; }
      #wifi-hardware-rows :is(.restriction-frequencies, .channel-frequencies) tbody th { vertical-align: top; }
      #wifi-hardware-rows .frequency-details ul { list-style: disc; margin: 0; padding-inline-start: 1em; }
      #wifi-hardware-rows .frequency-details li + li { margin-block-start: 6px; }
      #wifi-hardware-rows .frequency-details li::marker { color: var(--muted); }
      @container frequencies (max-width: 15rem) {
        #wifi-hardware-rows .radar-frequencies table { font-size: var(--caption); letter-spacing: -.012em; }
      }
      @container frequencies (min-width: 13rem) {
        #wifi-hardware-rows .frequency-details table :is(th, td) { overflow-wrap: break-word; }
      }
      #wifi-hardware-rows :is(.restrictions, .channel-count) dt { text-wrap: balance; }
      #wifi-hardware-rows :is(.restrictions div, .channel-count) { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px; }
      #wifi-hardware-rows small { display: block; font-size: var(--note); }
      .coverage .scroller { max-height: clamp(260px, 44dvh, 460px); }
      .foot { margin: 12px 2px; color: var(--muted); font-size: var(--note); }
      #mesh-tracks { display: grid; gap: 10px; margin: 18px 0 12px; }
      .mesh-track { display: flex; flex-wrap: wrap; gap: 4px 12px; align-items: baseline; justify-content: space-between; }
      .mesh-track > span { color: var(--muted); overflow-wrap: anywhere; }
      .mesh-band {
        display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr);
        gap: 2px; flex-basis: 100%; min-width: 0; height: 28px; align-items: center; cursor: crosshair;
      }
      .mesh-legend { display: flex; flex-wrap: wrap; gap: 5px 16px; margin-top: 8px; }
      .mesh-legend span { display: inline-flex; gap: 6px; align-items: center; overflow-wrap: anywhere; }
      .mesh-legend i { width: 10px; flex: none; }
      :is(.mesh-legend, .mesh-band) i { background: var(--muted); height: 3px; border-radius: 2px; }
      :is(.mesh-legend, .mesh-band) i[data-state="reported"] { background: var(--positive); height: 14px; }
      :is(.mesh-legend, .mesh-band) i[data-state="loaded"] { background: transparent; border: 1px solid var(--ref); height: 12px; }
      :is(.mesh-legend, .mesh-band) i[data-state="partial"] { background: var(--alert); height: 8px; }
      .mesh-band i[data-selected] { outline: 2px solid var(--ink); outline-offset: 1px; }
      @media (forced-colors: active) {
        :is(.mesh-legend, .mesh-band) i { forced-color-adjust: none; }
        :is(.mesh-legend, .mesh-band) i:not([data-state="loaded"]) { background: CanvasText; }
        :is(.mesh-legend, .mesh-band) i[data-state="loaded"] { border-color: CanvasText; }
        .mesh-band i[data-selected] { outline-color: Highlight; }
      }
      #mesh-history input { width: 100%; margin: 0; min-height: 44px; accent-color: var(--wave); }
      #mesh-history .history-time { justify-content: end; gap: 4px; }
      @container observatory (width < 15rem) {
        .history-time:has(.previous-change:not([hidden])) { grid-template-columns: minmax(0, 1fr); }
      }
      #mesh-readout {
        display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between;
        gap: 4px 12px; font-size: var(--note); font-variant-numeric: tabular-nums;
        margin-bottom: 6px; overflow-wrap: anywhere;
      }
      #mesh-readout bdi { display: inline-block; max-width: 100%; font-weight: 620; }
      #mesh-readout .position { color: var(--muted); }
      /* Keep the spoken separator out of the way when the count wraps to its own line. */
      #mesh-readout .separator, .reading .separator, #heat-reading .separator { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
      #wifi-link-status, #wifi-link-result, #wifi-link-return { overflow-wrap: anywhere; }
      #wifi-link-tools { display: flex; flex-wrap: wrap; align-items: end; gap: .6rem .8rem; margin-block: .5rem; }
      #wifi-link-control { width: min(100%, 22rem); }
      /* Keep the native menu and hit area. Its single-line display can cut
         off the only characters that distinguish two relay names. */
      .link-field { position: relative; min-width: 0; }
      .link-field select { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; z-index: 1; }
      .link-value {
        display: flex; align-items: center; justify-content: space-between; gap: .6rem;
        min-height: 44px; padding: 7px 13px; border: 1px solid var(--line); border-radius: 8px;
        background: var(--panel); font-size: var(--body); line-height: 1.4; overflow-wrap: anywhere; text-wrap: balance;
      }
      .link-value::after {
        content: ''; flex: none; width: .43rem; height: .43rem; transform: translateY(-2px) rotate(45deg);
        border: solid currentColor; border-width: 0 2px 2px 0;
      }
      .link-field select:hover + .link-value { background: var(--wash); }
      .link-field select:focus + .link-value { outline: 2px solid var(--wave); outline-offset: 3px; }
      @media (forced-colors: active) {
        .link-value { border-color: ButtonText; }
        .link-field select:focus + .link-value { outline-color: Highlight; }
      }
      #wifi-pair-toggle { color: var(--wave); margin-block: .4rem; }
      #wifi-pair { max-width: 46rem; overflow-wrap: anywhere; }
      #wifi-pair-controls { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(15rem,100%),1fr)); gap: .7rem; }
      #wifi-pair-controls > div { min-width: 0; }
      #wifi-pair-controls p { margin: .2rem 0 0; }
      #wifi-pair .legend { min-height: 44px; cursor: pointer; }
      #wifi-pair .legend input { margin: 0; }
      #wifi-pair-hold-note { line-height: 1.4; }
      #wifi-pair-a:disabled + .link-value { border-style: dashed; background: var(--wash); }
      #wifi-pair-a:disabled + .link-value::after { display: none; }
      #wifi-pair-controls [data-held] { color: var(--wave); }
      #wifi-pair-result caption { text-align: start; font-size: var(--body); font-weight: 650; padding: .8rem 0 .25rem; }
      #wifi-pair-result :is(th,td) { position: static; text-wrap: balance; }
      #wifi-pair-result tbody tr:last-child > th { border-bottom: 0; }
      #wifi-pair-result p { margin: .65rem 0 0; }
      @container source (max-width: 24rem) {
        #wifi-pair-result table { font-size: var(--note); }
        #wifi-pair-result th:first-child { width: 40%; }
        #wifi-pair-result .saved-levels th:first-child { width: 44%; }
      }
      #wifi-link-return { text-align: start; color: var(--wave); }
      #radio-preview { margin: 0; padding: 0; list-style: none; overflow-wrap: anywhere; }
      #radio-preview li { display: grid; gap: .45rem; padding: .8rem 0; }
      #radio-preview li + li { border-top: 1px solid var(--line); }
      #radio-preview button { width: 100%; justify-content: space-between; gap: .5rem; border: 0;
        padding: 0; color: var(--wave); font-weight: 650; text-align: start; overflow-wrap: anywhere; }
      #radio-preview button::after { content: '→' / ''; }
      #radio-preview button:hover { text-decoration: underline; }
      #coverage-rows button[data-radio-key] {
        color: var(--wave); text-align: start; border: 0; padding: 0; overflow-wrap: anywhere;
        text-decoration: underline; text-underline-offset: 3px; font-size: inherit;
      }
      :is(#radio-rows, #coverage-rows) tr[aria-current] { background: var(--wash); box-shadow: inset 3px 0 var(--wave); }
      :is(#radio-rows, #coverage-rows) tr:focus { outline: 2px solid var(--wave); outline-offset: -2px; box-shadow: none; }
      #radio-preview li > :is(small, div) { display: flex; flex-wrap: wrap; font-variant-numeric: tabular-nums; }
      #radio-preview small { color: var(--muted); line-height: 1.4; font-size: var(--note); gap: .125rem .75rem; }
      #radio-preview li > div { gap: .35rem .85rem; }
      #radio-preview span { max-width: 100%; }
      #coverage-rows .radio-facts { display: flex; flex-wrap: wrap; gap: .25rem .75rem; margin-top: .3rem;
        font-weight: 400; font-variant-numeric: tabular-nums; }
      #coverage-rows .radio-facts span { max-width: 100%; }
      #sensor-gap-link, #ble-signal-gap-link, #ble-tx-link, #ble-group-link, #ble-reported-link, #ble-slots-link, #ble-activity-link, #wifi-cache-link, #wifi-tx-link, #wifi-airtime-link, #wifi-radio-link, #wifi-queue-link, #wifi-detail-link, #wifi-stale-link, #mesh-limit-link, #mesh-entry-link, #mesh-history-link { display: block; max-width: 100%; text-align: start; color: var(--wave); border: 0; padding: 0; text-decoration: underline; text-underline-offset: 3px; }
      #ble-reporting { margin: 14px 0 4px; font-size: var(--body); font-weight: 600; }
      #ble-reported-link[data-coverage], #ble-slots-link[data-coverage] {
        display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center;
        gap: 8px; width: 100%; padding: 8px 2px; min-height: 44px; font-size: var(--body);
        border-top: 1px solid var(--line); border-radius: 0; text-decoration: none; overflow-wrap: anywhere;
      }
      :is(#ble-reported-link, #ble-slots-link) > span:first-child { text-decoration: underline; text-underline-offset: 3px; }
      :is(#ble-reported-link, #ble-slots-link) > span:last-child { color: var(--ink); font-variant-numeric: tabular-nums; }
      #overview-radio button { border: 0; padding: 0; color: var(--wave); text-decoration: underline; text-underline-offset: 3px; }
      :is(.adapter-details,#wifi-queue-more,#wifi-counts,#wifi-band-help,#radio-help,#wifi-link-guide,#wifi-tids,.reading-guide) > summary {
        display: flex; align-items: center; gap: 10px; min-height: 44px; padding-block: 10px;
        color: var(--wave); font-size: var(--body); font-weight: 550; list-style: none;
      }
      :is(.adapter-details,#wifi-queue-more,#wifi-counts,#wifi-band-help,#radio-help,#wifi-link-guide,#wifi-tids,.reading-guide) > summary::before {
        content: ''; width: 8px; height: 8px; flex: none; border: solid currentColor;
        border-width: 0 2px 2px 0; transform: rotate(-45deg);
      }
      :is(.adapter-details,#wifi-queue-more,#wifi-counts,#wifi-band-help,#radio-help,#wifi-link-guide,#wifi-tids,.reading-guide)[open] > summary::before {
        transform: rotate(45deg);
      }
      :is(.reading-guide,#wifi-link-guide,#radio-help,#wifi-band-help,.link-terms) { font-size: var(--note); }
      summary:hover { background-color: var(--wash); }
      #radio-back { margin-top: 10px; }
      #radio-back::before { content: '←' / ''; margin-inline-end: .5rem; }
      #radio-help { margin-top: 8px; }
      #radio-help[open] summary { margin-bottom: 8px; }
      #wifi-band-help:not([open]) > :not(summary) { display: none; }
      #wifi-counts p, #wifi-band-help p, #radio-help p { margin: 0 0 8px; }
      #wifi-count-rows { container: wifi-counts / inline-size; }
      :is(#wifi-count-rows, #wifi-limit-rows) button {
        display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; align-items: center;
        width: 100%; padding: 6px 0; border: 0; border-top: 1px solid var(--line); border-radius: 0;
        color: var(--wave); text-align: start; font-size: inherit; overflow-wrap: anywhere;
      }
      :is(#wifi-count-rows, #wifi-limit-rows) bdi {
        display: inline-block; max-inline-size: 100%; vertical-align: top;
        text-decoration: underline; text-underline-offset: 3px;
      }
      #wifi-count-rows strong { color: var(--ink); font-size: var(--body); font-variant-numeric: tabular-nums; }
      #wifi-limit-source { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 2px 8px; margin-block: 8px; }
      #wifi-limit-host { color: var(--ink); font-weight: 650; overflow-wrap: anywhere; }
      #wifi-limit-rows button { display: flex; flex-wrap: wrap; justify-content: space-between; row-gap: 2px; }
      #wifi-limit-rows span { color: var(--muted); font-weight: 450; font-variant-numeric: tabular-nums; }
      #wifi-limits .overview-pages { margin-top: 0; }
      #wifi-limits > summary, #wifi-counts > summary { font-size: var(--note); font-weight: 600; text-wrap: balance; }
      @container wifi-counts (max-width: 20rem) {
        #wifi-count-rows .wifi-divider { display: none; }
        #wifi-count-rows .wifi-divider + bdi {
          display: block; color: var(--muted); font-size: var(--caption); font-weight: 400; text-decoration: none;
        }
      }
      /* Keep the lower edge of the focus outline above the following row. */
      :is(#wifi-count-rows, #wifi-survey-rows, #wifi-limit-rows) button:focus-visible { position: relative; z-index: 1; }
      .ble-setup a, .wifi-settings, #rf-setup a, #watch-settings, .mesh-action {
        display: flex; align-items: center; min-height: 44px; width: fit-content; max-width: 100%;
        color: var(--wave); font-size: var(--body); font-weight: 620; text-underline-offset: 3px; overflow-wrap: anywhere;
      }
      #overview-ble > span { display: block; }
      #overview-ble > span:empty { display: none; }
      #overview-ble > span + span { margin-top: .35rem; }
      #path-groups { display: flex; flex-wrap: wrap; gap: 6px; min-width: 0; padding: 0; margin: 0 0 6px; border: 0; }
      #path-groups label { display: inline-flex; align-items: center; gap: 6px; min-height: 44px;
        padding-inline: 10px; border: 1px solid var(--line); border-radius: 8px; cursor: pointer; }
      #path-groups span { margin-inline-start: auto; min-width: 1.5em; padding-inline: .3em; border-radius: 1em;
        text-align: center; font-size: var(--note); font-variant-numeric: tabular-nums; font-weight: 550;
        background: color-mix(in srgb, var(--ink) 8%, var(--panel)); }
      #path-groups :checked ~ span { background: var(--wave); color: var(--panel); }
      #path-groups input { margin: 0; accent-color: var(--wave); }
      #path-groups label:has(:checked) { border-color: var(--wave); background: color-mix(in srgb, var(--wave) 9%, var(--panel)); }
      #path-groups label:has(:focus-visible) { outline: 2px solid var(--wave); outline-offset: 2px; }
      #path-tools, #channel-tools { display: grid; gap: 6px; margin-top: 12px; max-width: 32rem; }
      #path-tools label, #channel-tools label { font-size: var(--body); font-weight: 620; text-wrap: balance; }
      #path-tools > div, #channel-tools > div { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
      #path-buttons { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
      #path-buttons:not(:has(button:not([hidden]))) { display: none; }
      #path-tips-toggle { font-size: var(--note); }
      #path-tips { display: grid; gap: 10px; padding: 12px; border: 1px solid var(--line); border-radius: 8px;
        background: var(--neutral-wash); font-size: var(--note); overflow-wrap: anywhere; }
      #path-tips section { display: grid; gap: 10px; min-width: 0; align-content: start; }
      #path-tips p, #path-tips h3 { font-size: inherit; margin: 0; }
      #path-tips > p { grid-column: 1 / -1; }
      #path-tips p strong { display: inline-block; max-width: 100%; color: var(--ink); }
      #path-tips div { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
      #path-tips button { min-width: 0; padding: 5px 8px; min-height: 44px; color: var(--wave);
        font-size: inherit; text-wrap: balance; }
      #path-connection-tips { border-top: 1px solid var(--line); padding-top: 10px; }
      #path-connection-tips button:last-child:nth-child(odd) { grid-column: 1 / -1; }
      @container observatory (width < 30rem) {
        #path-connection-tips div { display: flex; flex-wrap: wrap; }
        #path-connection-tips button { flex: 1 1 max-content; min-width: calc(50% - 5px); }
        #scanner-review-open { padding-inline: 8px; font-size: var(--note); }
      }
      @container observatory (max-width: 20rem) {
        #scanner-review-open:not([hidden]) + #path-clear { min-width: 44px; font-size: var(--note); }
        #scanner-review-open:not([hidden]) + #path-clear .filter-word { display: none; }
      }
      @container observatory (min-width: 56rem) {
        #path-tools { max-width: none; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: center; column-gap: 24px; }
        #path-groups, #path-search-heading, #path-tips { grid-column: 1 / -1; }
        #path-tools #path-actions { justify-content: flex-start; gap: 12px; }
        #path-tips { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px; padding: 16px; }
        #path-connection-tips { border-top: none; padding-top: 0; border-inline-start: 1px solid var(--line); padding-inline-start: 24px; }
        #path-tips:has(#path-connection-tips[hidden]) #path-reading-tips {
          grid-column: 1 / -1; grid-template-columns: subgrid; align-items: center;
        }
        #path-reading-tips div { grid-column: 1; }
        #path-tips:has(#path-connection-tips[hidden]) #path-reading-tips p:first-of-type { grid-column: 2; grid-row: 1; }
      }
      #paths-note { margin-top: 6px; }
      #signal-change, #mesh-change {
        display: block;
        margin-block: 10px; padding: 8px 12px; background: var(--wash);
        border-inline-start: 3px solid var(--wave); border-radius: 4px; text-wrap: pretty;
        scroll-margin-block-start: 4rem;
      }
      #mesh-change {
        display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
        gap: 4px 16px; width: 100%; color: var(--ink); text-align: start; font-weight: 400;
      }
      #mesh-change strong { color: var(--wave); font-weight: 620; }
      #mesh-change:hover strong { text-decoration: underline; }
      #coverage-rows .sensor-action { margin-block: 6px 3px; }
      /* Text links use the cell gutter for focus. Insetting the ring
         would paint over the first and last letters on unpadded links. */
      #coverage-rows :is(.sensor-action, .sensor-back, .mesh-action, button[data-radio-key]):focus-visible {
        outline-offset: 2px; border-radius: 3px;
      }
      #path-filter, #channel-filter { min-width: 0; width: 100%; min-height: 44px; padding: 8px 12px;
        border: 1px solid var(--field-edge); border-radius: 7px; background: var(--neutral-wash); font-size: var(--body); }
      @media (pointer: coarse) {
        :is(input[type="search"], #path-filter, #channel-filter, select) { font-size: max(16px, var(--body)); }
      }
      #path-count, #channel-count { font-size: var(--body); }
      #path-restore, #path-clear, #channel-clear { background: transparent; padding-inline: 4px; color: var(--wave); border: 0; }
      #path-restore:hover, #path-clear:hover, #channel-clear:hover { text-decoration: underline; }
      #paths-table td, #radio-table td, #wifi-link-table td { vertical-align: top; overflow-wrap: anywhere; }
      #coverage-rows td[headers="path-state"] > div { margin-top: .2rem; }
      #coverage-rows .entry-error { color: var(--alert); font-weight: 650; }
      .scanner-details { margin: .4rem 0 0; font-size: var(--body); font-variant-numeric: tabular-nums; }
      :is(.scanner-details, .link-readings) > div { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0 .6rem; padding-block: .16rem; }
      :is(.scanner-details, .link-readings) dt { color: var(--muted); }
      :is(.scanner-details, .link-readings) dd { margin: 0; }
      .scanner-details dt { font-size: var(--note); text-wrap: pretty; }
      .scanner-details > .scanner-count { flex-wrap: nowrap; align-items: baseline; }
      .scanner-count dd { flex: none; max-inline-size: 55%; text-align: end; }
      .link-readings { margin: 0; max-width: 24rem; font-variant-numeric: tabular-nums; }
      .link-readings dd { font-weight: 600; }
      /* Nested counter tables shouldn't squeeze the radio and signal labels. */
      @container source (width > 40rem) {
        #wifi-link-table > table { table-layout: fixed; }
        #link-radio { width: 28%; }
        #link-signal { width: 24%; }
      }
      #wifi-link-rows .link-rates { margin-top: .55rem; }
      .link-rates .rate-note {
        display: flex; flex-wrap: wrap; column-gap: .8rem; flex-basis: 100%;
        font-size: var(--body); font-weight: 400;
      }
      .link-rates .rate-note span { max-width: 100%; }
      .link-rates > div + div { margin-top: .25rem; padding-top: .4rem; }
      .link-counts { font-variant-numeric: tabular-nums; }
      .link-receive { table-layout: fixed; font-variant-numeric: tabular-nums; }
      .link-receive caption { text-align: start; font-weight: 650; padding-bottom: .35rem; }
      .link-receive :is(th,td) { position: static; padding: .3rem .1rem; text-align: end; overflow-wrap: anywhere; }
      .link-receive th:first-child { width: 37%; text-align: start; }
      .link-receive th { font-weight: 500; color: var(--muted); text-wrap: balance; }
      .link-receive th span { display: inline-block; max-width: 100%; }
      .link-receive tr:last-child th[scope="row"] { border-bottom: 0; }
      .link-receive-wide { font-variant-numeric: tabular-nums; }
      .link-receive-wide dl { margin: .15rem 0 0; }
      .link-receive-wide dl + strong { display: block; margin-top: .55rem; }
      .link-receive-wide dl > div { display: flex; flex-wrap: wrap; column-gap: .6rem; padding-block: .1rem; }
      .link-receive-wide dt { color: var(--muted); }
      .link-receive-wide dd { margin: 0; margin-inline-start: auto; text-align: end; }
      #wifi-link-rows :is(.link-airtime,.link-receive,.link-receive-wide):not(:first-child) {
        margin-top: .65rem; padding-top: .65rem; border-top: 1px solid var(--line);
      }
      .link-counts, .link-terms { margin: 0; }
      .link-terms dt { color: var(--ink); font-weight: 650; }
      .link-terms dd { margin: 0 0 .6rem; }
      .link-counts dt { font-weight: 650; }
      .link-counts dd { margin: 0; }
      .link-counts > div + div, .link-counts + div { margin-top: .5rem; }
      #wifi-tids, #wifi-tids[hidden] + #wifi-link-guide { margin-top: 8px; }
      #wifi-tids { font-size: var(--note); overflow-wrap: anywhere; }
      #wifi-tids[open] > summary { margin-bottom: .45rem; }
      #tid-control { width: min(100%, 22rem); margin-block: .4rem; }
      #tid-stamp {
        display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between;
        gap: .15rem 1rem; margin: 6px 0; max-width: none; font-variant-numeric: tabular-nums;
      }
      #tid-link { color: var(--ink); }
      /* With a picker the radio is already visible. Keep its name in
         the table label when a screen reader jumps straight to it. */
      #tid-control:not([hidden]) + #tid-stamp #tid-link {
        position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap;
      }
      #tid-time:empty { display: none; }
      .link-checked { margin-top: .15rem; font-size: var(--note); font-variant-numeric: tabular-nums; }
      .link-checked span { display: inline-block; max-width: 100%; }
      #tid-table {
        container: tid / inline-size; margin-top: .6rem; max-height: clamp(16rem, 60dvh, 32rem);
        border: 1px solid var(--line); border-radius: 8px; scroll-padding-block-start: 2rem;
      }
      #tid-table table { font-size: var(--note); }
      #tid-table :is(td, th:not(:first-child)) { text-align: end; }
      #tid-table thead th:first-child { width: 5.5rem; }
      #tid-table :where(td, th) { padding-inline: .6rem; }
      #tid-rows th { position: static; background: transparent; color: var(--wave); }
      #tid-rows tr:last-child th { border-bottom: 0; }
      #tid-rows td { font-variant-numeric: tabular-nums; }
      #tid-note { margin: .55rem 0; line-height: 1.5; max-width: 76ch; }
      /* The wide two-column Sources view gives Wi-Fi about 46rem. Let
         a long count borrow space from shorter columns in that view. */
      @container tid (max-width: 44rem) {
        #tid-table :is(table, tbody, th[scope="row"]) { display: block; }
        #tid-table thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
        #tid-rows tr { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr));
          column-gap: .6rem; padding-bottom: .4rem; }
        #tid-rows tr + tr { border-top: 1px solid var(--line); }
        #tid-rows th {
          grid-column: 1 / -1; position: sticky; inset-block-start: 0; background: var(--neutral-wash);
          padding: .4rem .55rem; margin-bottom: .25rem; border: 0;
        }
        #tid-rows td { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: end;
          gap: 0 .5rem; padding: .15rem .55rem; border: 0; }
        #tid-rows td::before { content: attr(data-label) / ""; color: var(--muted); margin-inline-end: auto; }
      }
      #wifi-link-guide[open] summary, .reading-guide[open] summary { margin-bottom: 8px; }
      .link-readings > div + div { border-top: 1px solid var(--line); }
      .scanner-details dd + dd { flex-basis: 100%; color: var(--muted); font-size: var(--body); }
      .scanner-details :is(.report-age, .scanner-earlier) { border-top: 1px solid var(--line); margin-top: .25rem; padding-top: .4rem; }
      .scanner-details .scanner-earlier dd + dd { font-size: var(--note); text-wrap: pretty; }
      .scanner-details strong { color: var(--wave); font-variant-numeric: tabular-nums; }
      #events-wait {
        margin-top: 10px; padding: 8px 12px; border-radius: 6px;
        background: var(--wash); outline-offset: -2px;
      }
      #event-filter { display: flex; flex-wrap: wrap; align-items: end; gap: 4px 16px; margin-block: 12px; }
      #event-filter .control { width: min(100%, 20rem); }
      #event-filter .history-time {
        flex: 1 1 13em; max-width: 20rem; justify-content: space-between;
        border: 0; min-height: 44px; font-size: var(--note);
      }
      #event-count { font-variant-numeric: tabular-nums; }
      #event-receiver:disabled { cursor: progress; }
      #event-receiver:disabled + .link-value { color: var(--muted); background: var(--neutral-wash); }
      #events-all[aria-disabled=true] { color: var(--muted); background: transparent; cursor: progress; }
      #event-receiver:disabled + .link-value::after { display: none; }
      .event-pages { max-width: 24rem; margin-inline: auto; scroll-margin-block-start: 2.5rem; }
      .event-pages + #rises-table { margin-top: 8px; }
      #rises-rows summary { color: var(--wave); }
      #rises-rows details p { font-size: var(--note); max-width: 42ch; margin-top: 4px; overflow-wrap: anywhere; }
      #rises-rows details { min-width: 9rem; }
      #rises-rows summary, #context-review summary { cursor: pointer; font-weight: 650; padding-block: .75rem; min-height: 44px; }
      #rises-rows ul { list-style: none; margin: 8px 0 0; padding: 0; overflow-wrap: anywhere; }
      #rises-rows li+li { margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--line); }
      .evidence-tools { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 16px; margin-top: 10px; }
      #context-review { container: review / inline-size; margin-top: 16px; padding: var(--inset); border: 1px solid var(--edge-color); border-radius: var(--radius); overflow-wrap: anywhere; }
      #context-review h3 { font-size: var(--title); }
      #context-review p { font-size: var(--note); color: var(--muted); }
      .review-summary, .review-comparison { display: grid; grid-template-columns: minmax(0, 1fr); align-items: start; column-gap: 20px; }
      .review-summary { font-variant-numeric: tabular-nums; }
      .review-comparison { margin-top: 12px; row-gap: 16px; }
      .review-comparison > * { min-width: 0; }
      @container review (min-width: 56rem) {
        .review-summary, .review-comparison:has(.chart-module) {
          grid-template-columns: minmax(0, 3fr) minmax(0, 2fr);
        }
      }
      #context-review h4 { margin: 14px 0 4px; color: var(--wave); }
      #context-review p { margin: 6px 0; }
      #context-review .review-summary p { margin: 4px 0 0; }
      #context-review .review-reports > h4:first-child { margin-top: 0; }
      #context-review .review-reports time { font-variant-numeric: tabular-nums; }
      #context-review .review-reports details { margin-top: 6px; border-top: 1px solid var(--line); }
      #context-review ul { list-style: none; padding: 0; margin: 0; }
      #context-review li { padding: 10px 0; border-top: 1px solid var(--line); }
      #context-review li:last-child { padding-bottom: 0; }
      .evidence-tools > div { min-width: 0; }
      .evidence-tools p { overflow-wrap: anywhere; }
      .evidence-tools:not(:has(#evidence-save[hidden])) { border-top: 1px solid var(--line); padding-top: 12px; }
      #evidence-status { font-variant-numeric: tabular-nums; }
      #evidence-file { display: block; font-size: var(--body); }
      #evidence-file > span { display: block; font-size: var(--note); color: var(--muted); }
      #evidence-status[data-issue] #evidence-message { color: var(--alert); }
      #evidence-privacy { margin-top: 4px; }
      #review-refresh[aria-disabled=true] { color: var(--muted); cursor: progress; }
      .review-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
      .review-actions:has(#evidence-save[hidden]) { display: none; }
      .evidence-tools:has(#evidence-save[hidden]) {
        position: absolute; width: 1px; height: 1px; margin: 0; overflow: hidden; clip-path: inset(50%);
      }
      #rises-table .prepare-evidence[aria-current] { color: var(--wave); border-color: currentColor; }
      #rises-table .prepare-evidence[aria-disabled=true] { color: var(--muted); cursor: progress; background: var(--neutral-wash); }
      .review-issue { margin: 6px 0 0; color: var(--alert); font-size: var(--note); max-width: 32ch; }
      .review-issue:not([hidden]) { min-width: min(12rem, 100%); }
      .evidence-tools a {
        display: inline-flex; min-height: 44px; padding: 6px 16px; border-radius: 7px; align-items: center;
        color: var(--page); background: var(--wave); text-decoration: none; font-weight: 650;
      }
      .evidence-tools a:hover { background: color-mix(in srgb, var(--wave) 85%, var(--ink)); }
      #rises-empty { margin: 8px 0 16px; max-width: 56ch; overflow-wrap: anywhere; }
      .event-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
      #rises-table td { overflow-wrap: anywhere; }
      #review-close { margin-top: 12px; }
      #context-review .chart-module { margin: 0; }
      #context-review .chart-module h4 { margin: 0 0 8px; color: var(--ink); }
      .event-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; margin-block: 8px; }
      #event-bin { flex: 1 1 9rem; min-width: 0; margin: 0; min-height: 44px; }
      #event-reset { font-size: var(--note); }
      #event-value { display: grid; gap: 3px; font-size: var(--body); font-variant-numeric: tabular-nums; }
      #event-value strong { font-size: 1rem; }
      #event-value .levels { display: flex; flex-wrap: wrap; gap: 2px 16px; }
      @container (max-width: 56rem) {
        #rises-table thead {
          position: absolute; width: 1px; height: 1px; overflow: hidden;
          clip-path: inset(50%); white-space: nowrap;
        }
        #rises-table { max-height: none; overflow: visible; }
        #rises-table :is(table, tbody, tr, td) { display: block; }
        #rises-rows tr { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 16px; padding: 14px 3px; }
        #rises-rows tr:not([hidden]) + tr { border-top: 1px solid var(--line); }
        #rises-rows td { border: 0; padding: 0; }
        #rises-rows td:nth-child(n+5) { grid-column: 1 / -1; }
        #rises-rows td:nth-child(-n+6)::before { content: attr(data-label) / ""; display: block; color: var(--muted); font-size: var(--note); }
        #rises-rows td:nth-child(3) { font-size: 1.1rem; font-weight: 650; }
        #rises-rows td:nth-child(4) { font-size: 1.1rem; }
        #rises-rows td:nth-child(3)::before { font-weight: 400; }
        #rises-rows details { min-width: 0; }
        #context-review summary { color: var(--wave); }
        #rises-rows td:empty { display: none; }
        .prepare-evidence, .review-actions, #review-close { width: 100%; }
        .review-actions > * { flex: 1 1 8rem; justify-content: center; }
        .review-issue { max-width: none; }
      }
      @container (max-width: 19rem) {
        #rises-rows td:nth-child(-n+2) { grid-column: 1 / -1; }
        #rises-rows td:is(:nth-child(3), :nth-child(4)) { font-size: var(--body); }
      }
      @container (max-width: 13rem) {
        #rises-rows tr { grid-template-columns: minmax(0, 1fr); }
      }
      @container observatory (max-width: 52rem) {
        .overview-layout, .paired { grid-template-columns: minmax(0,1fr); }
        .next-step { grid-template-columns: auto minmax(0,1fr); }
        .next-step > button { grid-column: 2; justify-self: start; }
      }
      @container (max-width: 40rem) {
        #paths-table, #radio-table, #wifi-link-table, #wifi-table { max-height: 60vh; }
        :is(#radio-table, #wifi-link-table) > table,
        :is(#radio-rows, #wifi-link-rows), :is(#radio-rows, #wifi-link-rows) > tr,
        #wifi-link-rows > tr > td { display: block; }
        :is(#radio-rows, #wifi-link-rows) > tr { padding: .7rem 0; border-bottom: 1px solid var(--line); }
        #wifi-link-rows .link-state::before { display: none; }
        #wifi-link-rows td.link-state { padding-top: 0; }
        :is(#radio-rows, #wifi-link-rows) > tr > td { border: 0; padding: .35rem .25rem; line-height: 1.4; }
        :is(#radio-rows, #wifi-link-rows) > tr > td::before { content: attr(data-label) / ""; display: block; color: var(--muted); font-weight: 650; }
        #radio-rows > tr > td { display: grid; grid-template-columns: min(5.1rem, 36%) minmax(0, 1fr);
          column-gap: .5rem; padding-block: .25rem; font-variant-numeric: tabular-nums; }
        #radio-rows > tr > td::before { align-self: start; font-size: var(--note); }
        #radio-rows > tr > td:first-child { font-weight: 650; color: var(--wave); }
        #paths-table :is(table, tbody, tr, td) { display: block; }
        #paths-table thead, #radio-table thead, #wifi-link-table > table > thead {
          position: absolute; width: 1px; height: 1px; overflow: hidden;
          clip-path: inset(50%); white-space: nowrap;
        }
        #coverage-rows tr { --label-width: 5.15rem; padding-block: .6rem; border-bottom: 1px solid var(--line); }
        #coverage-rows td {
          position: relative; padding: .25rem; padding-inline-start: calc(.25rem + var(--label-width));
          border: 0; min-height: 1.8rem;
        }
        #coverage-rows td::before {
          content: attr(data-label) / ""; position: absolute; inset-inline-start: .25rem;
          font-weight: 650; color: var(--muted);
        }
        #coverage-rows td:first-child { font-weight: 650; }
        /* The label and name share a line. Details use the full row below them. */
        #coverage-rows :is(td:first-child, td.mesh-evidence) {
          padding-inline-start: .25rem; display: grid; align-items: baseline;
          grid-template-columns: var(--label-width) minmax(0, 1fr);
        }
        #coverage-rows :is(td:first-child, td.mesh-evidence)::before { position: static; }
        #coverage-rows td:first-child > div, #coverage-rows td.mesh-evidence > * { grid-column: 1 / -1; }
        #coverage-rows td .muted { font-weight: 400; }
        #coverage-rows .path-guide { margin-top: .2rem; }
        #coverage-rows [data-signal-gap] {
          display: grid; grid-template-columns: minmax(0, 1fr) fit-content(52%);
          align-items: baseline; gap: .25rem .4rem; padding-inline: .3rem;
        }
        #coverage-rows [data-signal-gap] td { min-height: 0; padding: 0; }
        #coverage-rows [data-signal-gap] td:first-child { display: block; }
        #coverage-rows [data-signal-gap] td::before { content: none; }
        #coverage-rows [data-signal-gap] td:first-child .muted {
          position: absolute; inset: 0 auto auto 0; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%);
        }
        #coverage-rows [data-signal-gap] td[headers="path-evidence"] {
          color: var(--muted); font-size: var(--note); text-align: end;
        }
        #coverage-rows [data-signal-gap] :is(td[headers="path-state"],td[headers="path-time"]) { grid-column: 1 / -1; }
        #coverage-rows [data-signal-gap] td[headers="path-time"] {
          display: flex; flex-wrap: wrap; column-gap: .4rem; justify-content: space-between;
          color: var(--muted); font-size: var(--note);
        }
        #coverage-rows [data-signal-gap] td[headers="path-time"][data-no-report] { display: none; }
        #coverage-rows [data-current-signal] .sensor-at,
        #coverage-rows [data-current-signal] .sensor-back { margin-inline-start: calc(-1 * var(--label-width)); }
        #coverage-rows [data-current-signal] .sensor-at { font-size: var(--note); }
        /* Group repeated labels only on readings. Missing sensors keep their status and guidance. */
        #paths-table[data-signals-only] #coverage-rows [data-current-signal] {
          position: relative; display: grid; grid-template-columns: minmax(0, 1fr) fit-content(55%);
          gap: .15rem .25rem; padding: .6rem .3rem;
        }
        #paths-table[data-signals-only] #coverage-rows [data-current-signal] td { padding: 0; min-height: 0; }
        #paths-table[data-signals-only] [data-current-signal] td:first-child { display: block; text-wrap: balance; }
        #paths-table[data-signals-only] #coverage-rows [data-current-signal] td::before { content: none; }
        #paths-table[data-signals-only] #coverage-rows [data-current-signal] :is(td:first-child .muted, td[headers="path-state"], .signal-shared,
            .signal-received) {
          position: absolute; inset: 0 auto auto 0; width: 1px; height: 1px; overflow: hidden;
          clip-path: inset(50%); white-space: nowrap;
        }
        #paths-table[data-signals-only] #coverage-rows [data-current-signal] td[headers="path-evidence"] {
          grid-column: 1 / -1; grid-row: 2; display: grid; align-items: baseline;
          grid-template-columns: minmax(0, .85fr) minmax(0, 1.15fr); gap: .15rem .35rem;
        }
        #paths-table[data-signals-only] .signal-comparison { display: contents; text-align: end; }
        #paths-table[data-signals-only] .signal-comparison > div {
          grid-column: 1 / -1; display: flex; flex-wrap: wrap; justify-content: space-between;
          column-gap: .35rem; font-size: var(--caption);
        }
        #paths-table[data-signals-only] [data-current-signal] td[headers="path-time"] {
          grid-column: 2; grid-row: 1; align-self: baseline; text-align: end;
          color: var(--muted); font-size: var(--note);
        }
        /* Keep the age beside the alias. Only the exact timestamp and return action span the row. */
        #paths-table[data-signals-only] [data-current-signal]:is([data-times-open], [aria-current]) td:first-child { grid-area: 1 / 1; }
        #paths-table[data-signals-only] [data-current-signal]:is([data-times-open], [aria-current]) td[headers="path-time"] {
          grid-area: 1 / 1 / 5 / -1; display: grid; align-self: stretch;
          grid-template-columns: subgrid; grid-template-rows: subgrid; pointer-events: none;
        }
        #paths-table[data-signals-only] td > :is(.signal-current-age, .signal-time-toggle) {
          grid-area: 1 / 2; align-self: baseline; justify-self: end; pointer-events: auto;
        }
        /* Inset the focus ring without shifting the age away from the value column. */
        #paths-table[data-signals-only] .signal-time-toggle {
          margin-block: -.35rem; margin-inline-end: -.3rem; max-inline-size: calc(100% + .3rem);
          text-wrap: balance;
        }
        #paths-table[data-signals-only] #coverage-rows [data-current-signal] :is(.sensor-at, .sensor-back) {
          grid-column: 1 / -1; margin-inline-start: 0; text-align: start; pointer-events: auto;
        }
        #paths-table[data-signals-only] .sensor-at { grid-row: 3; }
        #paths-table[data-signals-only] .sensor-back { grid-row: 4; justify-self: start; font-size: var(--body); }
        #coverage-rows .scanner-row td:nth-child(2) { padding-inline-start: .25rem; }
        #coverage-rows .scanner-row td:nth-child(2)::before { position: static; display: block; }
      }
      @container source (max-width: 28rem) {
        #wifi-control, #wifi-select { width: 100%; }
      }
      @container observatory (max-width: 38rem) {
        .app-inner { flex-wrap: nowrap; gap: 4px 8px; }
        .app-inner strong { font-size: var(--body); overflow-wrap: anywhere; }
        .app-actions { flex: none; gap: 4px; }
        .app-actions > button::before { display: none; }
        .app-actions :is(.action, button) { width: 44px; padding: 0; }
        .app-actions .nav-icon { margin: 0; }
        .brand-mark { width: 24px; height: 24px; }
        .app-actions span { display: none; }
      }
      @container observatory (max-width: 28.125rem) {
        main, .app-inner { padding-inline: 12px; }
        .intro { gap: 0 4px; margin-block: -4px 8px; }
        #source-nav-toggle, #go-sources { padding-inline-start: 0; }
        .strip { margin-bottom: 12px; }
        #signal-detail { font-size: var(--caption); }
        .source-roster, .overview-layout, .paired { gap: 12px; }
        .control:has(select) { width: 100%; }
        .control select { width: 100%; }
        .metrics dd { font-size: var(--body); }
        #rf-body .metrics { grid-template-columns: minmax(0, 1fr); gap: 0; padding-block: 4px; }
        #rf-body .metrics > div {
          display: flex; flex-wrap: wrap; align-items: center; gap: 0 10px;
          min-height: 36px; padding-block: 2px;
        }
        #rf-body .metrics > div + div { border-block-start: 1px solid var(--line); }
        #rf-body .metrics dt { flex: 1 1 5rem; min-width: 0; text-wrap: balance; }
        #rf-body .metrics dd {
          min-height: 0; min-width: 0; max-width: 100%; margin: 0; margin-inline-start: auto;
          justify-content: end; text-align: end;
        }
        #rf-body .metrics .learning-value { align-items: end; }
        #peak-jump { text-align: end; }
        .next-step { gap: 4px 12px; }
        .next-step svg { width: 24px; }
        #rf-body figure, #sweep-body figure, .chart-module, .channel-plot { padding: 8px; }
        .inline-actions :is(#receiver-other, #receiver-auto, #sweep-other, #sweep-newest) { width: 100%; }
        h1 { font-size: max(1.25rem, var(--title)); }
        .reading { grid-template-columns: minmax(0,1fr); }
        .reading output, .marker-delta { justify-content: start; text-align: start; }
        #sweep-time { display: grid; grid-template-columns: minmax(0, 1fr); }
        #sweep-body .metrics { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 8px; }
        #sweep-body .metrics > div { grid-column: span 3; min-width: 0; }
        #sweep-body .metrics > div:nth-child(3) { grid-column: span 4; }
        #sweep-body .metrics > div:nth-child(even) { text-align: end; }
        #sweep-body .metrics > div:nth-child(4) { grid-column: span 2; }
        #sweep-peak span:last-child { display: block; font-size: var(--body); font-weight: 500; }
        #sweep-back, #sweep-isolate { width: 100%; }
        #sweep-body .metrics dd { overflow-wrap: anywhere; }
        .bar-list, .busy-plot { grid-template-columns: minmax(0,1fr) minmax(2.5rem, .7fr) minmax(4.2rem, auto); }
      }
      @container (max-width: 24rem) {
        .mesh-readings .node-reading { font-size: var(--note); }
        /* Wrap whole controls before breaking a source name to fit a fixed column. */
        #path-tools #path-groups label { flex: 1 1 max-content; min-width: 0; gap: 4px; padding-inline: 5px;
          font-size: var(--note); overflow-wrap: anywhere; }
        #sensor-readings li { grid-template-columns: minmax(0, 1fr) fit-content(50%); gap: 4px 8px; }
        #sensor-readings :is(meter, .sensor-prior, .sensor-reference) { grid-area: 2 / 1 / 3 / -1; }
        .channel-results li { grid-template-columns: minmax(0, 1fr) auto; gap: 4px 8px; overflow-wrap: anywhere; }
        #overview-wifi-plot[data-kind="busy"] .bar-list li {
          grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px 8px; text-wrap: balance;
        }
        #wifi-busy-viz { grid-template-columns: minmax(0, 1fr) auto; gap: 4px 8px; }
        :is(#wifi-channel-bars, #overview-wifi-plot, #wifi-busy-viz) meter {
          grid-column: 1 / -1; grid-row: 2;
        }
      }
      @container observatory (max-width: 21rem) {
        .brand-mark { display: none; }
        .cursor-tools label { font-size: var(--note); }
        .app-inner strong { font-size: var(--note); }
      }
      @container observatory (max-width: 14rem) {
        .cursor-tools, #heat-controls { grid-template-columns: minmax(0, 1fr); gap: 6px; }
        .marker-toggle { grid-area: 3 / 1; }
        #heat-latest { grid-column: 1; grid-row: 3; }
        #heat-scale { display: grid; width: 100%; grid-template-columns: auto minmax(0, 1fr); }
        #heat-scale .heat-key { grid-column: 1 / -1; grid-row: 1; }
        #heat-scale .heat-key i { flex: 1; }
        #heat-scale span:last-child { text-align: end; overflow-wrap: anywhere; }
      }
      @media (prefers-reduced-motion: no-preference) {
        button, select, .action, summary, .evidence-tools a {
          transition: background-color .14s ease-out, color .14s ease-out, border-color .14s ease-out;
        }
        button:enabled:active, .action:active { translate: 0 1px; }
      }
      @media (forced-colors: active) {
        :focus-visible { outline-color: Highlight; }
        #trend-lines label { border-color: Canvas; }
        #trend-lines label:has(:checked) { border-color: Highlight; text-decoration: underline; }
        #trend-lines label:has(:focus-visible) { outline-color: CanvasText; }
        .workspaces button[aria-selected="true"] { border-color: Highlight; }
        .current, .reference, .peak-hold, .cursor { stroke: CanvasText; }
        .trace-marker { fill: CanvasText; stroke: Canvas; }
      }
    </style>
    <header class="app-bar"><div class="app-inner">
      <ha-menu-button id="menu"></ha-menu-button>
      <svg class="brand-mark" viewBox="0 0 28 28" aria-hidden="true" focusable="false"><path d="M1 15h5l4-11 5 20 4-14 3 5h5"/></svg>
      <strong>Spectrum Observatory</strong>
      <div class="app-actions"><a id="settings-link" hidden aria-label="Settings" title="Settings" class="action secondary" href="/config/integrations/integration/spectrum_observatory"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M3 7h6m4 0h8M3 17h10m4 0h4M9 4v6h4V4zM13 14v6h4v-6z"/></svg><span>Settings</span></a><button id="refresh" hidden title="Refresh" aria-label="Refresh" type="button"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M20 10a8 8 0 1 0-1 6M20 4v6h-6"/></svg><span>Refresh</span></button></div>
    </div></header>
    <div hidden id="mesh-destinations">
      <a class="mesh-action" data-families="zigbee" href="/config/integrations/integration/zha">View ZHA</a>
      <a class="mesh-action" data-families="zwave" href="/config/integrations/integration/zwave_js">View Z-Wave JS</a>
      <a class="mesh-action" data-families="matter matter_thread matter_wifi matter_ethernet" href="/config/integrations/integration/matter">View Matter</a>
      <a class="mesh-action" data-families="thread_router" href="/config/integrations/integration/otbr">View OpenThread Border Router</a>
    </div>
    <main>
      <div id="view-nav" hidden>
      <button type="button" id="views-back" aria-label="Scroll tabs left" aria-controls="workspaces" hidden><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m15 5-7 7 7 7"/></svg></button>
      <div id="view-scroll">
      <div id="workspaces" hidden class="workspaces" role="tablist" aria-label="Spectrum Observatory views">
        <button type="button" role="tab" id="tab-overview" aria-controls="page-overview" aria-selected="true" data-page="overview"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M2 11 12 3l10 8M5 10v11h5v-6h4v6h5V10"/></svg>Overview</button>
        <button type="button" role="tab" id="tab-sources" aria-controls="page-sources" aria-selected="false" tabindex="-1" data-page="sources"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M8 21l4-13 4 13M9 18h6M8 5a5 5 0 0 0 0 6m8-6a5 5 0 0 1 0 6M5 2a9 9 0 0 0 0 12M19 2a9 9 0 0 1 0 12"/></svg>Sources</button>
        <button type="button" role="tab" id="tab-spectrum" aria-controls="page-spectrum" aria-selected="false" tabindex="-1" data-page="spectrum"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M1 12h6l3-9 4 18 3-9h6"/></svg>Spectrum</button>
        <button type="button" role="tab" id="tab-surveys" aria-controls="page-surveys" aria-selected="false" tabindex="-1" data-page="surveys"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M2 8l10-5 10 5-10 5zM2 12l10 5 10-5M2 16l10 5 10-5"/></svg>Surveys</button>
        <button type="button" role="tab" id="tab-events" aria-controls="page-events" aria-selected="false" tabindex="-1" data-page="events"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M4 5h16v16H4zM4 10h16M8 3v4m8-4v4M8 15h3"/></svg>Events</button>
      </div>
      </div>
      <button type="button" id="views-next" aria-label="Scroll tabs right" aria-controls="workspaces" hidden><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 7 7-7 7"/></svg></button>
      <button type="button" id="views-all" aria-label="All views" title="All views" aria-expanded="false" aria-controls="view-list" hidden>
        <svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M3 4h3v3H3zM10 5.5h11M3 10.5h3v3H3zM10 12h11M3 17h3v3H3zM10 18.5h11"/></svg>
      </button>
      </div>
      <div id="view-list" role="group" aria-label="All views" hidden></div>
      <span id="view-help" hidden>Press Enter or Space to open this view. Escape returns to the current view.</span>
      <div class="strip" id="strip" data-tone="quiet"><div><strong id="signal-status" role="status" tabindex="-1" aria-describedby="signal-detail">Connecting to Home Assistant…</strong><p id="signal-detail" class="muted">Waiting for the first update.</p></div><time id="as-of" class="muted"></time></div>
      <div id="workspace-body" hidden>
      <div class="receiver-watch" id="receiver-watch" hidden>
        <p id="receiver-message" role="status" tabindex="-1"><span id="receiver-summary"></span><span id="receiver-absent"></span></p>
        <div id="receiver-actions"></div>
      </div>
      <template id="overview-page-controls">
        <button type="button"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m15 5-7 7 7 7"/></svg></button>
        <output aria-atomic="true"></output>
        <button type="button"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 7 7-7 7"/></svg></button>
      </template>
      <div id="readings">
      <div id="page-overview" role="tabpanel" aria-labelledby="tab-overview" tabindex="0">
        <div class="intro">
          <h1 id="overview-title" tabindex="-1">Overview</h1>
          <button id="go-sources" class="secondary" type="button" data-target="coverage-title">View data sources</button>
        </div>
        <div class="overview-layout">
          <div class="overview-primary">
          <section class="sheet" id="latest-event" hidden></section>
          <section class="sheet activity-sheet" id="activity-sheet" aria-labelledby="trend-title">
            <h2 id="trend-title">Nearby activity</h2><p id="trend-note" class="muted section-note"></p>
            <div id="overview-setup-pages" class="overview-pages" role="group" aria-label="Integration status" hidden></div>
            <ul id="setup-preview" aria-labelledby="trend-title" hidden></ul>
            <button type="button" id="radio-toggle" aria-controls="radio-preview" aria-expanded="false" hidden>Show all reports</button>
            <ul id="radio-preview" aria-labelledby="trend-title" hidden></ul>
            <div id="overview-mesh-pages" class="overview-pages" role="group" aria-label="Device diagnostics" hidden></div>
            <ul id="mesh-preview" aria-labelledby="trend-title" hidden></ul>
            <details id="zigbee-guide" class="muted reading-guide" hidden>
              <summary>How to read Zigbee reports</summary>
              <div></div>
            </details>
            <details id="matter-guide" class="muted reading-guide" hidden>
              <summary>How to read Matter reports</summary>
              <div></div>
            </details>
            <figure id="trend-body" class="chart-module" hidden>
              <figcaption>
                <div class="trend-tools">
                  <output id="trend-readout" for="trend-cursor" aria-live="off"></output>
                  <div id="trend-lines" role="radiogroup" aria-label="Activity shown on the chart" hidden>
                    <label><input type="radio" name="activity" value="both" aria-controls="trend" checked>Both</label>
                    <label><input type="radio" name="activity" value="wifi" aria-controls="trend">Wi-Fi</label>
                    <label><input type="radio" name="activity" value="ble" aria-controls="trend">Bluetooth</label>
                  </div>
                </div>
                <span class="trend-series"><strong id="trend-wifi-value" class="numeric"></strong><span class="legend"><span class="line-key"></span>Saved Wi-Fi results</span></span>
                <span class="trend-series"><strong id="trend-ble-value" class="numeric"></strong><span class="legend"><span class="line-key ble-key"></span>Bluetooth addresses</span></span>
                <span class="trend-series" hidden><strong id="trend-strength-value" class="numeric"></strong><span class="legend"><span class="line-key strength-key"></span>With signal strength</span></span>
              </figcaption>
              <svg id="trend" class="plot" role="img" aria-label="Nearby activity over time"></svg>
              <div id="trend-time" class="history-time">
                <span id="trend-scope" hidden>Only this chart shows the selected time. Other readings follow the latest update.</span>
                <input id="trend-cursor" aria-label="Time in activity chart" type="range" min="0" max="0" value="0" step="1">
                <button id="trend-gap" type="button" aria-describedby="trend-note" hidden disabled>Show gap</button>
                <button id="trend-previous" class="previous-change" type="button" aria-label="Previous change in Wi-Fi sources" hidden disabled>Previous change</button>
                <button id="trend-next" type="button" aria-label="Next change in Wi-Fi sources" hidden disabled>Next change</button>
                <button id="trend-latest" type="button" disabled>Show latest</button>
              </div>
              <div id="trend-coverage" class="muted section-note" hidden><p id="trend-wifi-note"></p><p id="trend-ble-note"></p></div>
            </figure>
            <div id="preview-update" class="muted" hidden><strong>Latest update</strong><span id="preview-clock"></span></div>
            <figure id="sensor-preview" class="channel-plot" aria-labelledby="sensor-title" hidden>
              <figcaption>
                <div><h3 id="sensor-title">Signal strength from Home Assistant sensors</h3>
                  <p>Times show when reports arrived.</p>
                  <p id="sensor-note"><span id="sensor-scale"></span> <span id="sensor-key" class="legend"></span></p>
                </div>
                <button type="button" id="sensor-toggle" aria-controls="sensor-readings" aria-expanded="false" hidden>Show all sensors</button>
              </figcaption>
              <ul class="bar-list" id="sensor-readings"></ul>
              <details id="sensor-guide" class="muted reading-guide">
                <summary>About these readings</summary>
                <p>Select a sensor to see when Home Assistant received its reports. The reading itself may be older.</p>
                <p id="sensor-relative" hidden></p>
                <p id="sensor-names">Temporary numbers keep your sensor names private.</p>
              </details>
            </figure>
            <section id="noise-preview" class="channel-plot" aria-labelledby="noise-title" hidden>
              <h3 id="noise-title">Operating channel noise</h3>
              <p class="muted" id="noise-note"></p>
              <div id="overview-noise-pages" class="overview-pages" role="group" aria-label="Wi-Fi noise readings" hidden></div>
              <p id="noise-source" hidden></p>
              <div id="noise-list"></div>
            </section>
            <section id="link-preview" class="channel-plot" aria-labelledby="trend-title" hidden></section>
            <figure id="overview-wifi-plot" class="channel-plot" aria-labelledby="overview-wifi-title" hidden>
              <figcaption><div><h3 id="overview-wifi-title"></h3><p id="overview-wifi-note" class="muted"></p></div></figcaption>
              <div id="overview-band-pages" class="overview-pages" role="group" aria-label="Wi-Fi bands" hidden></div>
              <ul id="overview-wifi-bars" class="bar-list"></ul>
            </figure>
            <div id="trend-empty" class="empty plot-empty">
              <svg viewBox="0 0 32 32" aria-hidden="true" focusable="false"><path d="M5 5v22h22M11 21v-5m6 5V9m6 12v-8" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
              <strong id="trend-empty-title">No recent readings</strong><p id="trend-empty-detail" class="muted">The chart will fill in as readings arrive.</p>
              <dl id="sensor-outages" hidden></dl>
            </div>
          </section>
          </div>
          <aside class="source-roster" id="source-roster" aria-labelledby="roster-title">
            <div class="sheet">
            <div class="roster-heading"><h2 id="roster-title">Sources</h2><span id="roster-update" class="muted" hidden></span></div>
            <dl class="roster">
              <div id="overview-radio-row" hidden><dt><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M2 12h5l3-8 4 16 3-8h5"/></svg>External radios</dt><dd id="overview-radio"></dd></div>
              <div id="overview-sensor-row" hidden><dt id="overview-sensor-label"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M4 20v-3m5 3v-8m5 8V8m5 12V3"/></svg><span id="roster-sensor">Signal sensors</span></dt>
                <dd><span id="overview-sensors" role="status" aria-labelledby="overview-sensor-label" aria-atomic="true"><button class="source-count" id="sensor-count-link" type="button" aria-controls="page-sources" hidden></button><span id="sensor-summary"></span></span>
                  <div id="sensor-limit" hidden></div>
                  <button type="button" id="sensor-gap-link" hidden>Check missing readings</button>
                  <a class="wifi-settings" id="sensor-settings" href="/config/integrations/integration/spectrum_observatory" hidden>Choose sensors</a>
                  <a class="wifi-settings" id="sensor-disabled-link" href="/config/entities" hidden>Open Entities</a>
                </dd>
              </div>
              <div><dt><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M2 8q10-9 20 0M5 12q7-6 14 0M8 16q4-3 8 0M12 20h.1"/></svg><span id="roster-wifi">Wi-Fi</span></dt><dd><span id="overview-wifi"><button class="source-count" id="wifi-count-link" type="button" aria-controls="page-sources" hidden></button><span id="wifi-summary">Waiting for an update</span></span>
                <details id="wifi-limits" class="reading-guide" hidden>
                  <summary id="overview-wifi-limit" hidden></summary>
                  <div class="overview-pages" id="overview-limit-pages" role="group" aria-label="Sources with omitted interfaces" hidden></div>
                  <div id="wifi-limit-source"><bdi id="wifi-limit-host"></bdi><span id="wifi-limit-count"></span></div>
                  <div id="wifi-limit-rows" role="group" aria-labelledby="wifi-limit-host wifi-limit-count"></div>
                  <p>The four interfaces shown can change between checks.</p>
                </details>
                <a class="wifi-settings" id="overview-wifi-settings" href="/config/integrations/integration/spectrum_observatory" hidden>Choose data sources</a>
                <details id="wifi-counts" hidden>
                  <summary id="wifi-count-title"></summary>
                  <p>If two interfaces see the same access point, both results count.</p>
                  <strong id="wifi-count-host" hidden></strong>
                  <div class="wifi-page-tools" hidden>
                    <div class="overview-pages" id="overview-count-pages" role="group" aria-label="Saved Wi-Fi results by interface" hidden></div>
                    <button id="wifi-count-all" type="button" aria-controls="wifi-count-rows" aria-expanded="false" hidden></button>
                  </div>
                  <div id="wifi-count-rows"></div>
                </details>
                <button id="wifi-tx-link" type="button" hidden></button>
                <button id="wifi-airtime-link" type="button" hidden></button>
                <button id="wifi-detail-link" type="button" aria-controls="page-sources" hidden></button>
                <button id="wifi-queue-link" type="button" hidden></button>
                <button id="wifi-radio-link" type="button" hidden></button>
                <button id="wifi-cache-link" type="button" hidden></button>
                <button id="wifi-stale-link" type="button" hidden></button></dd></div>
              <div><dt><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M6 6l12 11-6 5V2l6 5L6 18"/></svg><span id="roster-ble">Bluetooth</span></dt><dd><span id="overview-ble"><button class="source-count" id="ble-count-link" type="button" aria-controls="page-sources" hidden></button><span id="ble-summary">Waiting for an update</span><span id="ble-selection"></span><span id="ble-unmatched-summary"></span><span id="ble-stopped"></span></span><button id="ble-activity-link" type="button" hidden>View scanner activity</button><span id="overview-ble-setup" class="ble-setup"></span></dd></div>
              <div><dt><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M11 7 6 16m12 0-5-9M8 18h8M9 5a3 3 0 1 0 6 0 3 3 0 1 0-6 0M2 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0M16 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0"/></svg><span id="roster-mesh">Mesh networks</span></dt><dd><span id="overview-mesh" role="status" aria-atomic="true"><button class="source-count" id="mesh-count-link" type="button" aria-controls="page-sources" hidden></button><span id="mesh-summary">Waiting for an update</span><span id="mesh-outages"></span></span>
                <button id="mesh-limit-link" type="button" hidden>See what was skipped</button>
                <button id="mesh-entry-link" type="button" hidden>Check inactive integrations</button>
                <button id="mesh-history-link" type="button" hidden>View mesh history</button></dd></div>
            </dl>
            <a class="wifi-settings" id="source-settings" href="/config/integrations/integration/spectrum_observatory" hidden>Choose data sources</a>
            </div>
            <div class="sheet" id="measurement-sheet">
            <h2>Measurements</h2>
            <dl id="measurements">
              <div><dt><span id="measure-busy-label">Wi-Fi busy time</span><span class="measurement-source" id="measure-busy-source"></span></dt><dd id="measure-busy"></dd></div>
              <div><dt><span id="measure-noise-label">Wi-Fi noise</span><span class="measurement-source" id="measure-noise-source"></span></dt><dd id="measure-noise"></dd></div>
              <div><dt><span id="measure-signal-label">Signal strength</span><span class="measurement-source" id="measure-signal-source"></span></dt><dd id="measure-signal"></dd></div>
              <div hidden><dt><span id="measure-channel-label"></span><span class="measurement-source" id="measure-channel-source"></span></dt><dd id="measure-channel"></dd></div>
              <div hidden><dt><span id="measure-link-label">Wi-Fi link signal <small id="measure-link-stat"></small></span><span class="measurement-source" id="measure-link-source"></span></dt><dd id="measure-link"></dd></div>
              <div hidden><dt><span id="measure-scanner-label">Bluetooth scanner signal</span><span class="measurement-source" id="measure-scanner-source"></span></dt><dd id="measure-scanner"></dd></div>
              <div><dt><span id="measure-power-label">Live RF power</span><span class="measurement-source" id="measure-power-source"></span></dt><dd id="measure-power"></dd></div>
            </dl>
            <p id="measurement-note" class="muted"></p>
            <details class="reading-guide" id="wifi-surveys" hidden>
              <summary id="wifi-survey-title">Compare Wi-Fi readings</summary>
              <p class="muted">Readings can cover different time periods.</p>
              <div class="wifi-page-tools" hidden>
                <div class="overview-pages" id="overview-survey-pages" role="group" aria-label="Wi-Fi busy time and noise" hidden></div>
                <button id="wifi-survey-all" type="button" aria-controls="wifi-survey-rows" aria-expanded="false" hidden></button>
              </div>
              <div id="wifi-survey-rows"></div>
            </details>
            </div>
          </aside>
        </div>
        <section class="sheet next-step" aria-labelledby="next-step-title">
          <svg viewBox="0 0 28 28" aria-hidden="true" focusable="false"><path d="M4 22h20M6 19v-5m4 5V9m4 10V4m4 15V7m4 12v-7" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>
          <div><h2 id="next-step-title">Spectrum receiver</h2><p id="next-step-detail" class="muted">Live power needs a compatible receiver.</p></div>
          <button id="go-spectrum" type="button">Open spectrum</button>
          <ul id="power-coverage" aria-label="Inspect receiver coverage" hidden></ul>
        </section>
      </div>
      <div id="page-spectrum" role="tabpanel" aria-labelledby="tab-spectrum" tabindex="0" hidden>
      <section class="sheet" aria-labelledby="rf-title">
        <div class="section-top">
          <div><h1 id="rf-title">Spectrum</h1><p id="trace-guide" class="muted" hidden>Select a frequency to see the average power in that bin.</p></div>
          <label class="control" id="receiver-control" hidden>Receiver
            <span class="link-field">
              <select id="receiver"></select>
              <span class="link-value" aria-hidden="true"></span>
            </span>
          </label>
        </div>
        <div id="rf-welcome" class="empty receiver-empty">
          <h2 id="rf-empty-title">Live spectrum needs a receiver</h2>
          <div id="rf-empty" role="status" aria-atomic="true" class="muted">Waiting for a receiver report.</div>
          <a id="watch-settings" href="/config/integrations/integration/spectrum_observatory" hidden>Receiver settings</a>
          <div class="inline-actions">
            <button id="receiver-auto" type="button" hidden>Select automatically</button>
            <button id="rf-sources" type="button" hidden>View sources</button>
            <button id="example-toggle" type="button" aria-controls="example-spectrum" aria-expanded="false" hidden>Show sample</button>
          </div>
          <figure id="example-spectrum" class="chart-module" hidden>
            <figcaption id="example-note">
              <strong>Sample spectrum</strong>
              <span>Simulated readings are not from your radios. They won’t be saved or trigger alerts.</span>
            </figcaption>
            <svg id="example-trace" class="plot" role="img" aria-label="Simulated power by frequency compared with an example baseline"></svg>
            <div class="sample-key">
              <span class="legend"><span class="line-key"></span>Mean power</span>
              <span class="legend"><span class="line-key baseline-key"></span>Baseline</span>
              <span>Frequency in MHz</span>
            </div>
            <div class="reading frequency-control chart-reading">
              <div class="cursor-tools">
                <label for="example-bin">Frequency</label>
                <input id="example-bin" aria-label="Frequency in sample" aria-describedby="example-note" type="range" min="0" step="1">
                <button type="button" class="marker-toggle" id="example-marker-toggle" aria-controls="example-marker-comparison">Set marker</button>
              </div>
              <output id="example-reading" for="example-bin" aria-live="off"></output>
            </div>
            <div id="example-marker-comparison" class="marker-comparison reading numeric" hidden>
              <button type="button" class="marker-value" id="example-marker-value" aria-describedby="example-note" title="Move the cursor to the marker"></button>
              <div class="marker-delta" id="example-marker-delta"></div>
            </div>
            <button type="button" id="example-peak">Back to peak</button>
          </figure>
          <details id="rf-setup" hidden>
            <summary>Connect a spectrum receiver</summary>
            <p class="muted">Run a sender on the computer connected to your receiver. It sends power readings to Home Assistant.</p>
            <p class="muted">In <strong>External receivers</strong>, turn on reports and enter the same access key as the sender. Home Assistant won’t start the sender for you.</p>
            <a href="/config/integrations/integration/spectrum_observatory">Receiver settings</a>
          </details>
        </div>
        <div id="rf-body" hidden>
          <dl class="metrics numeric">
            <div><dt>Highest average power</dt><dd id="peak">—</dd></div>
            <div>
              <dt>Peak frequency</dt>
              <dd><button type="button" title="Move the cursor to this frequency" id="peak-jump"><span id="peak-freq">—</span></button></dd>
            </div>
            <div><dt>Bin spacing</dt><dd id="bin-size">—</dd></div>
            <div><dt>Detection</dt><dd class="learning-value"><span id="baseline-status">—</span></dd></div>
          </dl>
          <div id="baseline-note" role="status" aria-atomic="true"></div>
          <p id="capture-summary" class="muted capture-note"></p>
          <figure>
            <svg id="trace" class="plot" role="img" aria-label="Mean power, optional peak hold, and baseline by frequency. Use the frequency cursor to inspect bins."></svg>
            <figcaption><span class="legend"><span class="line-key"></span>Mean power</span><span id="trace-baseline" class="legend" hidden><span class="line-key baseline-key"></span>Baseline</span><label class="legend peak-toggle" id="peak-control" hidden><input id="peak-toggle" type="checkbox" checked><span class="line-key peak-key"></span>Peak hold</label><span id="rf-unit"></span></figcaption>
          </figure>
          <div class="reading frequency-control">
            <div class="cursor-tools">
              <label for="bin">Frequency</label>
              <input id="bin" aria-describedby="rf-unit" type="range" min="0" max="0" step="1">
              <button type="button" class="marker-toggle" id="marker-toggle" aria-controls="marker-comparison">Set marker</button>
            </div>
            <output id="cursor-value" for="bin" aria-live="off"></output>
          </div>
          <div id="marker-comparison" class="marker-comparison reading numeric" hidden>
            <button type="button" class="marker-value" id="marker-value" title="Move the cursor to the marker"></button>
            <div class="marker-delta" id="marker-delta"></div>
          </div>
          <figure class="water">
            <h3>Power over time</h3>
            <svg id="waterfall" class="plot" role="img" aria-label="Power over time, newest at the top. Choose a report time and move the frequency cursor to inspect a reading."></svg>
            <figcaption><span class="chart-instructions">Newest at the top. Select a color to see which frequency had the most power.</span><span class="legend" id="heat-scale"></span></figcaption>
          </figure>
          <div id="heat-gaps" class="history-time" hidden>
            <span id="heat-gap-count"></span>
            <button type="button" id="heat-gap-next" aria-describedby="heat-gap-count">Show gap</button>
          </div>
          <div id="heat-inspector">
            <div id="heat-controls" class="history-time">
              <label for="heat-report">Report time</label>
              <select id="heat-report" aria-describedby="heat-at heat-reading heat-change"></select>
              <button id="heat-latest" type="button" disabled>Show latest</button>
            </div>
            <div class="numeric">
              <time id="heat-at" hidden></time>
              <div id="heat-reading"></div>
              <div id="heat-change" hidden></div>
            </div>
          </div>
        </div>
      </section>
      </div>
      <div id="page-surveys" role="tabpanel" aria-labelledby="tab-surveys" tabindex="0" hidden>
      <section class="sheet sweep-sheet" aria-labelledby="sweep-title">
        <div class="section-top">
          <div><h2 id="sweep-title">Spectrum surveys</h2><p class="muted"><span id="sweep-guide" hidden></span>Recorded surveys don’t trigger live alerts.</p></div>
          <div class="sweep-pickers">
            <label id="sweep-source-control" class="control" hidden>Survey receiver
              <span class="link-field">
                <select id="sweep-source"></select>
                <span class="link-value" aria-hidden="true"></span>
              </span>
            </label>
            <label id="sweep-band-control" class="control" hidden>Frequency range
              <span class="link-field">
                <select id="sweep-band"></select>
                <span class="link-value" aria-hidden="true"></span>
              </span>
            </label>
          </div>
        </div>
        <p id="sweep-empty" class="empty muted" role="status">Waiting for a capture or sweep.</p>
        <div class="inline-actions" id="sweep-actions" hidden>
          <button id="sweep-newest" type="button" hidden>Follow latest</button>
        </div>
        <div id="sweep-body" hidden>
          <dl class="metrics numeric"><div><dt>Measured</dt><dd id="sweep-width">—</dd></div><div><dt>Full span</dt><dd id="sweep-span">—</dd></div><div><dt>Peak in view</dt><dd><button id="sweep-peak" type="button" title="Move to the peak in this view">—</button></dd></div><div><dt>Bins</dt><dd id="sweep-bins">—</dd></div></dl>
          <p id="sweep-time" class="muted capture-note"></p>
          <figure>
            <div id="sweep-range-line" class="numeric"><strong id="sweep-range"></strong><span id="sweep-coverage"></span></div>
            <svg id="sweep-chart" class="plot" role="img" aria-label="Survey of measured RF power by frequency. Unmeasured ranges have no trace."></svg>
            <div id="sweep-gaps" hidden>
              <span id="sweep-gap-key" class="muted" role="status"></span>
              <button id="sweep-gap-next" type="button" aria-describedby="sweep-gap-key">Show gap</button>
            </div>
            <div class="reading chart-reading"><label for="sweep-bin">Frequency bin<input type="range" min="0" max="0" step="1" id="sweep-bin" aria-describedby="sweep-unit sweep-resolution"></label><output id="sweep-reading" for="sweep-bin" class="numeric"></output></div>
            <button type="button" class="secondary" id="sweep-back" hidden></button>
            <div id="sweep-overlap" hidden>
              <span id="sweep-segment" class="numeric"></span>
              <button id="sweep-isolate" class="secondary" type="button" aria-describedby="sweep-segment">Isolate segment</button>
            </div>
            <figcaption><span id="sweep-unit"></span><span id="sweep-resolution"></span></figcaption>
          </figure>
        </div>
      </section>
      </div>
      <div id="page-sources" class="source-page" role="tabpanel" aria-labelledby="tab-sources" tabindex="0" hidden>
      <nav id="source-nav" aria-label="Radio source sections">
        <div class="intro">
          <h1>Sources</h1>
          <button type="button" id="source-nav-toggle" aria-expanded="false" aria-controls="source-sections">Jump to</button>
        </div>
        <div id="source-sections" hidden></div>
      </nav>
      <div class="paired">
        <section class="sheet" aria-labelledby="wifi-title">
          <div class="section-top"><div><div class="source-heading"><h2 id="wifi-title" tabindex="-1"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M2 8q10-9 20 0M5 12q7-6 14 0M8 16q4-3 8 0M12 20h.1"/></svg>Wi-Fi channels</h2></div><p class="muted capture-note" id="wifi-observer" role="status" aria-atomic="true" hidden></p></div><label class="control" id="wifi-control" hidden>Source<select id="wifi-select" aria-describedby="wifi-observer wifi-filter-note"></select></label></div>
          <div id="wifi-filter" hidden>
            <span id="wifi-filter-note"></span>
            <button type="button" id="wifi-filter-clear" aria-controls="wifi-select">Clear filter</button>
          </div>
          <p id="wifi-method" class="muted capture-note" hidden></p>
          <p id="wifi-match-note" class="muted capture-note" hidden></p>
          <p id="wifi-allowed" class="muted capture-note" hidden></p>
          <button type="button" id="wifi-view-phy" aria-describedby="wifi-allowed" aria-controls="wifi-hardware" hidden></button>
          <div id="wifi-survey" class="channel-plot" hidden>
            <section id="wifi-channel-busy" aria-labelledby="wifi-channel-busy-title" hidden>
              <h3 id="wifi-channel-busy-title"></h3>
              <ul class="bar-list" id="wifi-channel-busy-values"></ul>
            </section>
            <h3 id="wifi-frequency"></h3>
            <div id="wifi-channel-noise" hidden></div>
            <div id="wifi-busy-viz" class="busy-plot" hidden>
              <label for="wifi-busy-meter" id="wifi-busy-label"></label>
              <meter id="wifi-busy-meter" aria-labelledby="wifi-frequency wifi-busy-label" min="0" max="100" value="0"></meter>
              <span id="wifi-busy-value" class="numeric"></span>
            </div>
            <p id="wifi-interval" class="muted subtle" hidden></p>
            <div id="wifi-noise" hidden><span id="wifi-noise-label"></span><span id="wifi-noise-value" class="numeric"></span></div>
            <section id="wifi-survey-limits" aria-labelledby="wifi-survey-limits-title" hidden>
              <h4 id="wifi-survey-limits-title"></h4>
              <dl id="wifi-survey-limits-values"></dl>
              <div id="wifi-survey-limits-table" hidden></div>
              <p class="muted subtle" id="wifi-survey-limits-note"></p>
            </section>
            <p id="wifi-survey-issue" class="muted subtle" hidden></p>
            <button type="button" id="wifi-current-results" aria-controls="wifi-channel-bars" hidden></button>
          </div>
          <figure id="wifi-airtime" class="channel-plot" aria-labelledby="wifi-airtime-title" hidden>
            <figcaption>
              <h3 id="wifi-airtime-title" tabindex="-1" aria-describedby="wifi-airtime-note"></h3>
              <div id="wifi-airtime-control" hidden>
                <label for="wifi-airtime-frequency" id="wifi-airtime-label" class="muted subtle"></label>
                <select id="wifi-airtime-frequency" aria-describedby="wifi-airtime-note" aria-controls="wifi-airtime-bars"></select>
              </div>
              <p class="muted" id="wifi-airtime-note"></p>
            </figcaption>
            <ul id="wifi-airtime-bars" class="bar-list"></ul>
          </figure>
          <figure id="wifi-radio" class="channel-plot" aria-labelledby="wifi-radio-title" hidden>
            <figcaption><div><h3 id="wifi-radio-title"></h3><p class="muted" id="wifi-radio-note"></p></div></figcaption>
            <ul id="wifi-radio-bars" class="bar-list"></ul>
          </figure>
          <section id="wifi-tx" class="channel-plot" aria-labelledby="wifi-tx-title" hidden>
            <h3 id="wifi-tx-title">Transmit power setting</h3>
            <div id="wifi-tx-levels"></div>
            <p id="wifi-links-missing" hidden></p>
            <p class="muted subtle" id="wifi-tx-note"></p>
          </section>
          <section id="wifi-queue" class="channel-plot queue" aria-labelledby="wifi-queue-title" hidden>
            <h3 id="wifi-queue-title">Transmit queue</h3>
            <div id="wifi-queue-readings"></div>
            <details id="wifi-queue-more" hidden>
              <summary>More queue counters</summary>
              <dl id="wifi-queue-extra"></dl>
              <p class="muted subtle" id="wifi-queue-hint"></p>
            </details>
            <p class="muted subtle" id="wifi-queue-note" hidden></p>
          </section>
          <p id="wifi-empty" class="muted empty" tabindex="-1">No Wi-Fi observer is reporting.</p>
          <button type="button" id="wifi-alternative" aria-controls="wifi-select wifi-channel-viz" hidden></button>
          <figure id="wifi-channel-viz" class="channel-plot" aria-labelledby="wifi-channel-chart-title" hidden>
            <figcaption><div><h3 id="wifi-channel-chart-title">Wi-Fi results by channel</h3><p id="wifi-channel-chart-note" class="muted"></p></div></figcaption>
            <ul id="wifi-channel-bars" class="bar-list channel-results"></ul>
          </figure>
          <p id="wifi-scale" class="muted" hidden>A higher score means a stronger signal. Compare scores from the same adapter. Readings in dBm use a different scale.</p>
          <div id="channel-tools" hidden>
            <label for="channel-filter">Find a channel or frequency (MHz)</label>
            <input id="channel-filter" type="text" role="searchbox" maxlength="40" autocomplete="off"
              inputmode="search" spellcheck="false" autocapitalize="off" placeholder="6 or 2437"
              aria-controls="wifi-table" aria-describedby="channel-count">
            <div>
              <span class="muted" id="channel-count" role="status" aria-atomic="true"></span>
              <button type="button" id="channel-clear" hidden>Clear search</button>
            </div>
          </div>
          <div class="scroller" id="wifi-table" role="region" tabindex="0" aria-label="Wi-Fi signal by channel" hidden>
            <table aria-label="Wi-Fi signal by channel"><thead><tr><th scope="col">Band and channel</th><th scope="col">Results</th><th scope="col">Median signal</th><th scope="col">Strongest signal</th></tr></thead><tbody id="wifi-rows"></tbody></table>
          </div>
          <p id="wifi-local-off" class="muted" hidden>Nearby Wi-Fi is off on this Home Assistant host. Relay reports still appear here.</p>
          <a class="wifi-settings" id="wifi-settings" href="/config/integrations/integration/spectrum_observatory" hidden>Choose data sources</a>
          <section class="wifi-hardware" id="wifi-link" aria-labelledby="wifi-link-title" hidden>
            <div class="source-heading"><h3 id="wifi-link-title" tabindex="-1">Local Wi-Fi links</h3></div>
            <button type="button" id="wifi-pair-toggle" aria-expanded="false" aria-controls="wifi-pair" hidden>Compare two links</button>
            <div id="wifi-pair" hidden>
              <div id="wifi-pair-controls">
                <div>
                  <label class="control">Link A
                    <span class="link-field">
                      <select id="wifi-pair-a" aria-controls="wifi-pair-result" aria-describedby="wifi-pair-a-time wifi-pair-status"></select>
                      <span class="link-value" aria-hidden="true"></span>
                    </span>
                  </label>
                  <p class="muted subtle" id="wifi-pair-a-time"></p>
                  <div id="wifi-pair-hold-control" hidden>
                    <label class="legend">
                      <input type="checkbox" id="wifi-pair-hold" aria-controls="wifi-pair-result"
                        aria-describedby="wifi-pair-a-time wifi-pair-hold-note">
                      Hold Link A
                    </label>
                    <p class="muted subtle" id="wifi-pair-hold-note"></p>
                  </div>
                </div>
                <div>
                  <label class="control">Link B
                    <span class="link-field">
                      <select id="wifi-pair-b" aria-controls="wifi-pair-result" aria-describedby="wifi-pair-b-time wifi-pair-status"></select>
                      <span class="link-value" aria-hidden="true"></span>
                    </span>
                  </label>
                  <p class="muted subtle" id="wifi-pair-b-time"></p>
                </div>
              </div>
              <p class="muted capture-note" id="wifi-pair-status" role="status" aria-atomic="true" hidden></p>
              <label id="wifi-pair-options" class="legend" hidden>
                <input type="checkbox" id="wifi-pair-radio" aria-controls="wifi-pair-result">
                Show radio details
              </label>
              <div id="wifi-pair-result" class="reading-comparison"></div>
            </div>
            <div id="wifi-link-list">
              <div id="wifi-link-tools" hidden>
                <label class="control" id="wifi-link-control">Show link
                  <span class="link-field" id="wifi-link-field">
                    <select id="wifi-link-select" aria-controls="wifi-link-table" aria-describedby="wifi-link-result"></select>
                    <span class="link-value" id="wifi-link-value" aria-hidden="true"></span>
                  </span>
                </label>
                <button type="button" id="wifi-link-return" aria-controls="wifi-link-table" hidden></button>
              </div>
              <p id="wifi-link-result" class="muted capture-note" role="status" aria-atomic="true" hidden></p>
              <p id="wifi-link-note" class="muted subtle" hidden>The driver may have measured the signal before this check.</p>
              <p id="wifi-link-status" class="muted capture-note" tabindex="-1"></p>
              <div class="scroller" id="wifi-link-table" role="region" tabindex="0" aria-label="Local Wi-Fi association signal and transmit counters" hidden>
                <table role="table"><thead role="rowgroup"><tr role="row">
                  <th id="link-radio" scope="col" role="columnheader">Radio</th>
                  <th id="link-signal" scope="col" role="columnheader">Received signal</th>
                  <th id="link-counters" scope="col" role="columnheader">Transmit counts</th>
                </tr></thead><tbody id="wifi-link-rows" role="rowgroup"></tbody></table>
              </div>
              <details id="wifi-tids" hidden>
                <summary>Traffic by ID</summary>
                <label class="control" id="tid-control" hidden>Wi-Fi link
                  <span class="link-field">
                    <select id="tid-select" aria-controls="tid-table"></select>
                    <span class="link-value" id="tid-value" aria-hidden="true"></span>
                  </span>
                </label>
                <p id="tid-stamp" class="muted" hidden><span id="tid-link"></span><span id="tid-time"></span></p>
                <div class="scroller" id="tid-table" role="region" tabindex="0" aria-label="Traffic by ID" aria-describedby="tid-stamp tid-note" hidden>
                  <table role="table" aria-labelledby="tid-stamp"><thead role="rowgroup"><tr role="row">
                    <th scope="col" role="columnheader">Traffic ID</th>
                    <th scope="col" role="columnheader">Received</th>
                    <th scope="col" role="columnheader">Attempted</th>
                    <th scope="col" role="columnheader">Retries</th>
                    <th scope="col" role="columnheader">Failed</th>
                  </tr></thead><tbody id="tid-rows" role="rowgroup"></tbody></table>
                </div>
                <p class="muted" id="tid-note" hidden>These totals count data units (MSDUs) and can reset. Retries count only extra attempts. Non‑QoS traffic has no ID. A dash means no reading.</p>
              </details>
              <details id="wifi-link-guide" class="muted" hidden>
                <summary>What do these Wi-Fi readings mean?</summary>
                <div id="wifi-link-help"></div>
              </details>
            </div>
          </section>
          <section class="wifi-hardware" id="wifi-hardware" aria-labelledby="wifi-hardware-title" hidden>
            <div class="source-heading"><h3 id="wifi-hardware-title" tabindex="-1" aria-describedby="wifi-hardware-status">Local Wi-Fi bands</h3></div>
            <p id="wifi-hardware-status" class="muted subtle"></p>
            <div id="wifi-inventory-filters">
              <label id="wifi-phy-control" class="control" hidden>Adapter<select id="wifi-phy-filter" aria-describedby="wifi-phy-status"></select></label>
              <label id="wifi-band-control" class="control" hidden>Compare by band<select id="wifi-band-filter" aria-describedby="wifi-band-status wifi-band-summary"></select></label>
            </div>
            <p id="wifi-phy-status" class="muted subtle" role="status" hidden></p>
            <p id="wifi-band-status" class="muted subtle" role="status" aria-atomic="true"></p>
            <button type="button" id="wifi-band-other" aria-controls="wifi-phy-filter wifi-band-filter" hidden></button>
            <div id="wifi-interfaces" role="group" aria-labelledby="wifi-interface-label" hidden>
              <strong id="wifi-interface-label">Local interfaces</strong>
              <div id="wifi-interface-list"></div>
              <p id="wifi-interface-note" class="muted subtle" hidden></p>
            </div>
            <section id="wifi-physical" aria-labelledby="wifi-physical-title" hidden>
              <h4 id="wifi-physical-title">Radios by adapter</h4>
              <ul id="wifi-physical-list" aria-labelledby="wifi-physical-title"></ul>
              <p class="muted subtle">These ranges describe the hardware. Some channels may be disabled.</p>
            </section>
            <details id="wifi-roles" class="adapter-details" hidden>
              <summary id="wifi-role-title">Supported Wi-Fi roles</summary>
              <p class="muted subtle">Roles can vary by band. Some can’t run together. Active roles aren’t shown.</p>
              <div id="wifi-role-rows" role="group" aria-labelledby="wifi-role-title"></div>
            </details>
            <details id="wifi-adapter-queues" class="queue adapter-details" hidden>
              <summary id="wifi-adapter-queue-title">Adapter transmit queues</summary>
              <p class="muted subtle">The totals include all interfaces on each adapter. The first limit reached applies.</p>
              <div id="wifi-adapter-queue-rows"></div>
            </details>
            <figure id="wifi-band-viz" class="channel-plot" aria-labelledby="wifi-band-summary" hidden>
              <figcaption><span id="wifi-band-summary" role="status" aria-atomic="true"><span id="wifi-band-scope"></span><span id="wifi-band-axis"></span></span>
                <span id="wifi-band-key"></span></figcaption>
              <ul id="wifi-band-bars" class="bar-list"></ul>
            </figure>
            <details id="wifi-band-help" class="muted subtle" hidden>
              <summary>How to read these counts</summary>
              <p>A disabled frequency can still count toward both the radar and transmission restrictions. Linux may limit when a radio can send the first signal, such as a probe or a beacon (NO_IR). Exceptions depend on the radio and its settings.</p>
              <p>A required radar check doesn’t mean the radio detected radar. The duration tells you how long the radio must listen. It doesn’t count down.</p>
              <p>Drivers can leave out restrictions. A missing row doesn’t mean the radio supports that channel width or mode.</p>
              <div id="wifi-band-guide" hidden>
                <p id="wifi-comparison" hidden>Shared means at least two adapters list the same frequency without marking it disabled.</p>
                <p id="wifi-limit-guide" hidden>“4 of 18” means the driver gave a power limit for four frequencies. The total excludes disabled frequencies. Actual transmit power can vary.</p>
              </div>
            </details>
            <div class="scroller" id="wifi-hardware-table" role="region" aria-label="Wi-Fi frequencies and limits by adapter" hidden>
              <p id="wifi-count-missing" class="muted" hidden>A dash means the count is unknown.</p>
              <ul id="wifi-hardware-rows" role="list"></ul>
            </div>
            <div class="scroller" id="wifi-antennas" role="region" aria-label="Wi-Fi antenna configuration" hidden>
              <table><caption>Local antennas. “2 of 3” means the driver allows two of three antennas. “2 listed” means it gave only the total.</caption>
                <thead><tr><th scope="col">Adapter</th><th scope="col">Receive</th><th scope="col">Transmit</th></tr></thead>
                <tbody id="wifi-antenna-rows"></tbody>
              </table>
            </div>
          </section>
        </section>
        <div class="ble-section">
          <section class="sheet" aria-labelledby="ble-title">
            <div class="section-top"><div><div class="source-heading"><h2 id="ble-title" tabindex="-1"><svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 11-6 5V2l6 5L6 18"/></svg>Bluetooth nearby</h2></div><p class="muted" id="ble-status">Waiting for Bluetooth reports from Home Assistant.</p></div></div>
            <div id="ble-setup" class="ble-setup">
              <a data-ble-state="no_scanner" href="/config/bluetooth/adapter-info" hidden>View Bluetooth adapters</a>
              <a data-ble-state="not_setup" href="/config/integrations" hidden>Open Devices &amp; services</a>
              <a data-ble-state="disabled" href="/config/integrations/integration/spectrum_observatory" hidden>Choose data sources</a>
            </div>
            <div class="ble-body">
              <div>
                <dl id="ble-stats" class="ble-stats numeric" hidden>
                  <div><dt id="ble-count-label">Addresses in the last minute</dt><dd id="ble-count">—</dd></div>
                  <div><dt>Scanners in Home Assistant</dt><dd id="ble-scanners">—</dd></div>
                  <div><dt id="ble-median-label">Median · last minute</dt><dd id="ble-median">—</dd></div>
                  <div><dt id="ble-peak-label">Strongest · last minute</dt><dd id="ble-peak">—</dd></div>
                </dl>
                <p class="muted capture-note" id="ble-signal-coverage" hidden></p>
                <button type="button" id="ble-signal-gap-link" aria-controls="paths-table" aria-describedby="ble-signal-coverage" hidden>View affected scanner</button>
                <dl id="ble-unmatched" class="numeric" hidden>
                  <div><dt>Reports with no scanner match</dt><dd id="ble-unmatched-count"></dd><dd id="ble-unmatched-note"></dd></div>
                </dl>
                <p class="muted capture-note" id="ble-group" hidden></p>
                <button type="button" id="ble-group-link" aria-controls="paths-table" hidden>View this group</button>
                <dl id="scanner-summary" class="numeric" aria-label="Bluetooth scanners" hidden>
                  <div id="ble-activity" hidden><dt id="ble-activity-label"></dt><dd id="ble-activity-count"></dd><dd
                    id="ble-mode-info" hidden><button type="button" id="ble-active" aria-controls="paths-table" hidden></button><button
                    type="button" id="ble-passive" aria-controls="paths-table" hidden></button><span id="ble-activity-note"></span></dd></div>
                  <div id="ble-connections" hidden></div>
                </dl>
                <p id="ble-reporting" class="muted" hidden>Scanners reporting</p>
                <button type="button" id="ble-reported-link" aria-controls="paths-table" hidden></button>
                <button type="button" id="ble-slots-link" aria-controls="paths-table" hidden>View connection slots</button>
                <dl id="ble-tx-summary" class="numeric" hidden>
                  <div><dt>Device transmit power</dt><dd id="ble-tx-value"></dd><dd id="ble-tx-note" class="muted"></dd></div>
                </dl>
                <button type="button" id="ble-tx-link" aria-controls="paths-table" aria-label="View transmit power reported by a Bluetooth device" hidden>View transmit power</button>
              </div>
              <div>
                <figure id="ble-history" class="chart-module" aria-labelledby="ble-signal-title" hidden>
                  <figcaption class="chart-legend">
                    <h3 id="ble-signal-title">New signals (dBm)</h3>
                    <span class="legend"><span class="line-key signal-key"></span><span id="ble-line-label">Median</span></span>
                    <span class="legend" id="ble-peak-key"><span class="line-key baseline-key"></span>Strongest</span>
                  </figcaption>
                  <svg id="ble-signal" class="plot" role="img" aria-label="Bluetooth signal strength in dBm by check time." aria-describedby="ble-history-note"></svg>
                  <div class="history-time">
                    <input id="ble-cursor" aria-label="Time in Bluetooth signal chart" type="range" min="0" max="0" value="0" step="1">
                    <button id="ble-previous" class="previous-change" type="button" aria-label="Previous change in Bluetooth scanner coverage" hidden disabled>Previous change</button>
                    <button id="ble-next" type="button" aria-label="Next change in Bluetooth scanner coverage" hidden disabled>Next change</button>
                    <button id="ble-latest" type="button" disabled>Show latest</button>
                  </div>
                  <output id="ble-readout" for="ble-cursor" aria-live="off"></output>
                </figure>
                <p class="muted capture-note" id="ble-history-note" hidden></p>
              </div>
            </div>
          </section>
        </div>
      </div>
      <section class="sheet coverage" id="radio-telemetry" aria-labelledby="radio-title" hidden>
        <div class="source-heading"><h2 id="radio-title" tabindex="-1">Radio readings</h2></div><p class="muted subtle">The reported channel shows where the radio operates. It doesn’t measure power across the band.</p>
        <div class="scroller" id="radio-table" role="region" tabindex="0" aria-label="Radio readings by source">
          <table role="table" aria-labelledby="radio-title"><thead role="rowgroup"><tr role="row">
            <th scope="col" role="columnheader" id="radio-source">Source</th>
            <th scope="col" role="columnheader" id="radio-medium">Radio label</th>
            <th scope="col" role="columnheader" id="radio-channel">Channel</th>
            <th scope="col" role="columnheader" id="radio-values">Readings</th>
            <th scope="col" role="columnheader" id="radio-time">Last report</th>
          </tr></thead><tbody id="radio-rows" role="rowgroup"></tbody></table>
        </div>
        <button type="button" class="secondary" id="radio-back" hidden>Back to overview</button>
        <details id="radio-help" class="muted">
          <summary>What do these readings mean?</summary>
          <p>The radio label comes from the sender. It can name a network or a signal type.</p>
          <p data-metric="rssi_dbm"><strong>RSSI</strong> is the received signal strength. On one receiver, −60 dBm is stronger than −80 dBm.</p>
          <p data-metric="snr_db"><strong>SNR</strong> compares the signal with background noise. Below 0 dB, the noise is stronger.</p>
          <p data-metric="noise_dbm"><strong>Noise</strong> is the background level the receiver reports. Different radios may estimate it differently.</p>
          <p data-metric="lqi"><strong>LQI</strong> is a link quality score. Check the receiver’s scale before comparing devices.</p>
          <p data-metric="busy_pct"><strong>Busy</strong> shows how much of the time the channel was in use.</p>
          <p data-metric="retry_pct"><strong>Retries</strong> are attempts to send the same data again.</p>
          <p data-metric="loss_pct"><strong>Loss</strong> is the share of traffic reported as lost.</p>
          <p id="radio-window" hidden>Percentages cover the window under <strong>Last report</strong>. Missing readings are left out. A reported zero appears as 0%.</p>
          <p id="radio-expiry" hidden>After 45 seconds, the readings expire. You can still see the source, radio label and age.</p>
        </details>
      </section>
      <section class="sheet coverage" id="mesh-history" aria-labelledby="mesh-title" hidden>
        <div class="source-heading"><h2 id="mesh-title" tabindex="-1">Mesh history</h2></div>
        <p class="muted subtle"><span id="mesh-history-summary"></span> Select a mark to compare networks.</p>
        <div class="mesh-legend muted subtle">
          <span hidden><i data-state="reported" aria-hidden="true"></i>Reported</span>
          <span hidden><i data-state="partial" aria-hidden="true"></i>Partial check</span>
          <span hidden><i data-state="loaded" aria-hidden="true"></i>Loaded only</span>
          <span hidden><i aria-hidden="true"></i>No reading</span>
        </div>
        <div id="mesh-tracks"></div>
        <output id="mesh-readout" for="mesh-cursor" aria-live="off"></output>
        <input id="mesh-cursor" aria-label="Time of mesh check" aria-describedby="mesh-history-summary" type="range" min="0" max="0" step="1" value="0">
        <div class="history-time">
          <button type="button" id="mesh-previous" class="previous-change" hidden disabled>Previous change</button>
          <button type="button" id="mesh-next" hidden disabled>Next change</button>
          <button type="button" id="mesh-latest" disabled>Show latest</button>
        </div>
      </section>
      <section class="sheet coverage" aria-labelledby="coverage-title">
        <div class="source-heading"><h2 id="coverage-title" tabindex="-1">Source status</h2><span id="reports-update" class="muted" hidden></span></div>
        <section id="scanner-review" aria-labelledby="scanner-review-title" hidden>
          <h3 id="scanner-review-title"></h3>
          <p class="muted subtle" id="scanner-review-time"></p>
          <div id="scanner-review-change" role="status" aria-atomic="true"></div>
          <div id="scanner-review-actions">
            <button type="button" id="scanner-review-close" aria-describedby="scanner-review-title scanner-review-time scanner-review-change">Back to live reports</button>
            <button type="button" id="scanner-pair-toggle" aria-expanded="false" aria-controls="scanner-pair" hidden>Compare two scanners</button>
          </div>
          <label id="scanner-order" hidden>
            <input id="scanner-free-first" type="checkbox" aria-controls="scanner-review-rows">
            <span id="scanner-order-label"></span>
          </label>
          <div id="scanner-pair" hidden>
            <fieldset>
              <legend>Compare scanners</legend>
              <div>
                <div><label for="scanner-first">First scanner</label><select id="scanner-first" aria-controls="scanner-pair-result"></select></div>
                <div><label for="scanner-second">Second scanner</label><select id="scanner-second" aria-controls="scanner-pair-result"></select></div>
              </div>
            </fieldset>
            <div id="scanner-pair-result"></div>
          </div>
          <div id="scanner-review-rows"></div>
        </section>
        <div id="path-live">
          <div id="path-tools" hidden>
            <fieldset id="path-groups" aria-label="Source type" hidden></fieldset>
            <div id="path-search-heading">
              <label for="path-filter">Search sources</label>
              <button type="button" id="path-tips-toggle" aria-label="Search tips" aria-controls="path-tips" aria-expanded="false">Tips</button>
            </div>
            <section id="path-tips" aria-label="Search tips" hidden>
              <p>Press Enter in the search box to reach the first match. Escape takes you back.</p>
              <section id="path-reading-tips" aria-labelledby="path-reading-title">
                <h3 id="path-reading-title">Signal and power</h3>
                <div>
                  <button type="button" value="&lt; -70 dBm">Below −70&nbsp;dBm</button>
                  <button type="button" value="≥ 10 dB">At least 10&nbsp;dB</button>
                </div>
                <p>Combine a name and a limit, like <strong>Bluetooth &lt; -70 dBm</strong>.</p>
                <p class="muted">Use dBm for power and dB for differences.</p>
                <p id="path-channel-tip" hidden>Try <strong>channel 6</strong> for mesh reports.<span hidden> For Matter Wi-Fi, use <strong>channel 6 &lt; -70 dBm</strong> to check its signal.</span></p>
              </section>
              <section id="path-connection-tips" aria-labelledby="path-connection-title" hidden>
                <h3 id="path-connection-title">Bluetooth connections</h3>
                <div></div>
                <p class="muted" hidden>For two or more free slots, try <strong>&gt;= 2 slots</strong>.</p>
              </section>
            </section>
            <input id="path-filter" type="text" role="searchbox" inputmode="search" enterkeyhint="search"
              aria-keyshortcuts="Enter" maxlength="96" autocomplete="off"
              spellcheck="false" autocapitalize="off" aria-controls="paths-table" aria-describedby="path-count scanner-search-change">
            <div id="path-actions">
              <span class="muted" id="path-count" role="status" aria-atomic="true"></span>
              <div id="path-buttons">
                <button type="button" id="scanner-review-open" aria-controls="scanner-review" aria-describedby="scanner-search-change" hidden>Review scanners</button>
                <button type="button" id="path-clear" aria-label="Clear filter" hidden><span>Clear<span class="filter-word"> filter</span></span></button>
              </div>
              <button type="button" id="path-restore" aria-controls="path-filter path-groups paths-table" hidden>Restore previous filter</button>
            </div>
          </div>
          <div id="scanner-search-notice">
            <span id="scanner-search-change" role="status" aria-atomic="true"></span>
            <button type="button" id="scanner-search-dismiss" aria-label="Dismiss scanner list change" hidden>Dismiss</button>
          </div>
          <p class="subtle" id="signal-change" role="status" tabindex="-1" hidden>Sensor numbers may have changed. Check them before comparing readings.</p>
          <span id="mesh-change-status" role="status" aria-atomic="true">
            <button type="button" class="subtle" id="mesh-change" aria-controls="paths-table" hidden></button>
          </span>
          <p class="muted subtle" id="paths-note" hidden></p>
          <div id="sensor-actions" hidden>
            <a class="wifi-settings sensor-action" id="sensor-list-link" href="/config/integrations/integration/spectrum_observatory" hidden>Review sensor list</a>
            <a class="wifi-settings sensor-action" id="sensor-entities-link" href="/config/entities" hidden>Open Entities</a>
          </div>
          <p class="empty muted" id="paths-empty" tabindex="-1">Loading receiver reports…</p>
          <div class="scroller" id="paths-table" role="region" tabindex="0" aria-labelledby="coverage-title" aria-describedby="paths-note scanner-search-change" hidden>
            <table role="table">
              <thead role="rowgroup"><tr role="row">
                <th role="columnheader" id="path-source" scope="col">Source</th>
                <th role="columnheader" id="path-evidence" scope="col">Type</th>
                <th role="columnheader" id="path-state" scope="col">Status</th>
                <th role="columnheader" id="path-time" scope="col">Time</th>
              </tr></thead>
              <tbody id="coverage-rows" role="rowgroup"></tbody>
            </table>
          </div>
        </div>
      </section>
      </div>
      </div>
      <div id="page-events" role="tabpanel" aria-labelledby="tab-events" tabindex="0" hidden>
      <section class="sheet coverage" aria-labelledby="rises-title">
        <h2 id="rises-title">Power events</h2>
        <p id="events-wait" class="muted" role="status" tabindex="-1" hidden></p>
        <p id="rises-guide" class="muted subtle" hidden>Reloading the integration clears this list. Save events before changing settings.</p>
        <div id="event-filter" hidden>
          <label class="control">Receiver
            <span class="link-field">
              <select id="event-receiver" aria-controls="rises-table" aria-describedby="event-count"></select>
              <span class="link-value" aria-hidden="true"></span>
            </span>
          </label>
          <div class="history-time">
            <span id="event-count" class="muted" role="status"></span>
            <button type="button" id="events-all" hidden>Show all</button>
          </div>
        </div>
        <div id="evidence-tools" class="evidence-tools" hidden>
          <div>
            <p id="evidence-status" class="subtle" role="status" aria-atomic="true"><span id="evidence-file"><strong id="evidence-event"></strong><span id="evidence-prepared"></span></span><span id="evidence-message"></span></p>
            <p id="evidence-privacy" class="muted subtle" hidden>Keep the JSON file private. It includes receiver labels and timestamps.</p>
          </div>
          <div class="review-actions">
            <button type="button" id="review-refresh" aria-describedby="evidence-status" hidden>Refresh review</button>
            <button type="button" id="review-back" hidden>Close review</button>
            <a id="evidence-save" aria-describedby="evidence-status evidence-privacy" hidden>Save JSON</a>
          </div>
        </div>
        <section id="context-review" aria-label="Event review" hidden></section>
        <button id="review-close" type="button" hidden>Close review</button>
        <p id="rises-empty" class="muted" tabindex="-1"></p>
        <div class="event-actions">
          <button id="events-sources" type="button" aria-describedby="rises-empty" hidden>View sources</button>
          <button id="events-spectrum" type="button" aria-describedby="rises-empty" hidden>Open spectrum</button>
          <a id="events-settings" class="action" href="/config/integrations/integration/spectrum_observatory" hidden>Receiver settings</a>
        </div>
        <div id="event-pages" class="overview-pages event-pages" role="group" aria-label="Event history" hidden></div>
        <div class="scroller" id="rises-table" role="region" tabindex="0" aria-labelledby="rises-title" hidden>
          <table role="table">
            <thead role="rowgroup"><tr role="row">
              <th role="columnheader" scope="col" id="rise-when">Measured</th>
              <th role="columnheader" scope="col" id="rise-source">Receiver</th>
              <th role="columnheader" scope="col" id="rise-delta">Largest rise</th>
              <th role="columnheader" scope="col" id="rise-frequency">Frequency</th>
              <th role="columnheader" scope="col" id="rise-coverage">Receiver status</th>
              <th role="columnheader" scope="col" id="rise-context">Related reports</th>
              <th role="columnheader" scope="col" id="evidence-column" hidden>Evidence</th>
            </tr></thead>
            <tbody id="rises-rows" role="rowgroup"></tbody>
          </table>
        </div>
        <div id="event-pages-end" class="overview-pages event-pages" role="group" aria-label="Event history" hidden></div>
      </section>
      <p id="rises-limit" class="foot" hidden>Ordinary devices can cause a rise. A power reading alone can’t identify a person or their intent.</p>
      </div>
      </div>
    </main>`;

  function svg(tag, attrs = {}, text) {
    const node = document.createElementNS(SVG, tag);
    for (const [key, val] of Object.entries(attrs)) node.setAttribute(key, val);
    if (text !== undefined) node.textContent = text;
    return node;
  }
  const element = (tag, text) => Object.assign(document.createElement(tag), { textContent: text });
  // Match the visible source, reading and status, excluding advice and changing ages.
  const pathSearchText = text => text.toLowerCase().replace(/wi[-‑ ]fi/g, 'wifi').replace(/−/g, '-');
  function preferredReport(table, selector) {
    return table.querySelector(selector + ':not([hidden])') ?? table.querySelector(selector);
  }

  // Updates can reorder the list. Keep the actual button and keyboard focus with its source.
  function sourceButtons(list, items, fallback, render) {
    const root = list.getRootNode();
    const focused = root.activeElement;
    const hadFocus = list.contains(focused);
    const existing = new Map(Array.from(list.children, button => [button.value, button]));
    let index = 0;
    for (const item of items) {
      const identity = item.identity ?? item.key;
      let button = existing.get(identity);
      if (!button) {
        button = element('button', '');
        button.type = 'button';
        button.value = identity;
      }
      existing.delete(identity);
      render(button, item);
      if (list.children[index] !== button) list.insertBefore(button, list.children[index] ?? null);
      index++;
    }
    for (const button of existing.values()) button.remove();
    if (hadFocus && root.activeElement !== focused) {
      (list.contains(focused) ? focused : fallback).focus({ preventScroll: true });
    }
  }

  const connectionChoices = ['Free slots', 'Slots full', 'No slot count', 'Advertisements only']
    .map(label => ({ key: label.toLowerCase(), label }));
  const connectionPhrase = /(?:^| )((?:no )?(?:free slots?|slots? free)|slots full|no slot count|advertisements only)(?= |$)/;

  function setScannerFilters(tr, row, review) {
    const readings = {};
    const slots = scannerSlots(row);
    if (slots) tr.dataset.scannerSlots = row.free_slots ? 'free' : 'full';
    if (scannerSignal(row)) {
      tr.dataset.scannerSignal = '';
      readings.dbm = [row.selected_dbm];
    }
    if (review && row.source && row.scope === 'ha') {
      tr.dataset.reviewScanner = '';
      if (slots) {
        readings.slots = [row.free_slots];
        readings.connection = row.free_slots ? 'free slots' : 'slots full';
      } else if (typeof row.connectable === 'boolean') {
        readings.connection = row.connectable ? 'no slot count' : 'advertisements only';
      }
    }
    if (readings.dbm || readings.connection) pathReadings.set(tr, readings);
  }

  // Keep only measurements already validated for this rendered report.
  // Parsing cell text would also accept transmit power, noise and old values.
  const pathReadings = new WeakMap();
  function levelMatches(row, { unit, operator, limit }, channel) {
    const readings = pathReadings.get(row);
    const values = channel === undefined ? readings?.[unit] :
      unit === 'dbm' && readings?.signals?.get(channel)?.range;
    return Array.isArray(values) && values.some(value => {
      switch (operator) {
        case '<': return value < limit;
        case '>': return value > limit;
        case '≤': case '<=': return value <= limit;
        case '≥': case '>=': return value >= limit;
        case '=': return value === limit;
      }
    });
  }

  function reportLevel(text) {
    // A complete value with a unit is an exact comparison. Keep "scanner 1 dBm"
    // and similar numbered labels available to the source and channel filters.
    const reading = /(?:^| )(?:(<=|>=|[<>=≤≥]) *)?([+-]?(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:e[+-]?\d+)?) *(dbm?|(?:free )?slots?)(?= |$)/g;
    let search = text, level;
    for (const match of text.matchAll(reading)) {
      const [phrase, operator, value, unit] = match;
      const slots = unit.includes('slot');
      const before = text.slice(0, match.index);
      if (!operator) {
        if (slots) continue;
        if (/^\d+$/.test(value) && /(?:^| )channel$/.test(before)) continue;
        if (/^[1-9]\d*$/.test(value) && /(?:^| )(?:scanner|signal|matter server|controller)$/.test(before)) continue;
      }
      if (level) return { invalid: true };
      const limit = Number(value.replace(',', '.'));
      if (slots && (!/^\d+$/.test(value) || !boundedInt(limit, 0, 0xffffffff))) return { invalid: 'slots' };
      if (!Number.isFinite(limit) || (limit === 0 && /[1-9]/.test(value.split('e')[0]))) return { invalid: true };
      level = { operator: operator ?? '=', limit, unit: slots ? 'slots' : unit };
      search = before + ' ' + text.slice(match.index + phrase.length);
    }
    return /[<>=≤≥]/.test(search) ? { invalid: true } : { search, level };
  }

  function pathQuery(text) {
    const { search, level, invalid } = reportLevel(pathSearchText(text).trim().replace(/\s+/g, ' '));
    if (invalid) return { terms: [], invalid };
    // Match the reading, not the "Free slots at last check" field label.
    const phrase = connectionPhrase.exec(search);
    if (!phrase) return reportTerms(search, level);
    const rest = search.replace(phrase[0], ' ');
    if (connectionPhrase.test(rest)) return { terms: [], invalid: 'connection' };
    const connection = !phrase[1].includes('free') ? phrase[1]
      : phrase[1].startsWith('no ') ? 'slots full' : 'free slots';
    return { ...reportTerms(rest, level), connection };
  }

  function reportTerms(search, level) {
    // A channel is a numeric field. A server name, count or larger channel
    // number containing the same digits cannot establish a match.
    const channelPattern = /(?:^|\s)channel\s+(\d+)(?=\s|$)/;
    const channel = channelPattern.exec(search);
    if (channel) {
      search = search.replace(channel[0], ' ');
      if (channelPattern.test(search)) return { terms: [], invalid: 'channel' };
    }
    // A channel number or device count cannot identify the controller or server.
    const sourcePattern = /(?:^|\s)((?:matter server|controller) [1-9]\d*)(?=\s|$)/;
    const source = sourcePattern.exec(search);
    if (source) {
      search = search.replace(source[0], ' ');
      if (sourcePattern.test(search)) return { terms: [], invalid: 'source' };
    }
    const terms = search.split(/\s+/).filter(Boolean);
    if (channel || source) {
      return { terms, level, channel: channel ? Number(channel[1]) : undefined, meshSource: source?.[1] };
    }
    // Typing a number can narrow a sensor list. The full label is an exact match.
    const offset = terms[0] === 'ha' ? 1 : 0;
    if (terms[offset] === 'signal' && /^[1-9]\d*$/.test(terms[offset + 1])) {
      return { terms, level, signal: 'HA signal ' + terms[offset + 1], exact: offset === 1, rest: terms.slice(offset + 2) };
    }
    const start = ['bluetooth', 'ble'].includes(terms[0]) ? 1 : 0;
    const number = terms[start + 1];
    if (terms[start] !== 'scanner' || !/^[1-9]\d*$/.test(number)) return { terms, level };
    return { terms, level, scanner: 'BLE scanner ' + number, number: Number(number), rest: terms.slice(start + 2) };
  }

  function scannerTermsMatch(row, terms) {
    // "Active scan" must not match "requested mode active" plus "scanner".
    // Unqualified mode names still search both requested and current settings.
    return terms.every((term, index) => {
      const previous = terms[index - 1];
      if ((term === 'scan' || term === 'scanning') && (previous === 'active' || previous === 'passive')) {
        return row.dataset.scanMode === previous;
      }
      if (term === 'scanning') return row.dataset.scannerActivity === (previous === 'not' ? 'not_scanning' : 'scanning');
      if (term === 'unknown' && previous === 'activity') return !row.dataset.scannerActivity;
      return true;
    });
  }

  function pathMatches(row, query) {
    if (query.invalid || (query.meshSource && row.dataset.meshSource !== query.meshSource) ||
        (query.connection && pathReadings.get(row)?.connection !== query.connection) ||
        (query.channel !== undefined && !pathReadings.get(row)?.channels?.includes(query.channel)) ||
        (query.level && !levelMatches(row, query.level, query.channel))) return false;
    let { terms } = query;
    if (!terms.length) return true;
    if (query.signal) {
      const alias = row.dataset.signalAlias;
      if (!alias || (query.exact ? alias !== query.signal : !alias.startsWith(query.signal))) return false;
      terms = query.rest;
      if (!terms.length) return true;
    }
    if (query.scanner) {
      // A number identifies a scanner, even if a relay name also contains it.
      if (row.dataset.scannerAlias !== query.scanner) return false;
      terms = query.rest;
      if (!terms.length) return true;
    }
    if (row.dataset.pathKind === 'ble_scanner' && !scannerTermsMatch(row, terms)) return false;
    const text = reportText(row);
    return terms.every(term => term === 'db' ? /\bdb\b/.test(text) : text.includes(term));
  }

  // Only index fields that stay fixed for the lifetime of the row.
  // Ages, open details and navigation controls can change between polls.
  const reportTexts = new WeakMap();
  function reportText(row) {
    const cached = reportTexts.get(row);
    if (cached !== undefined) return cached;
    const fields = [];
    for (const cell of [row.cells[0], row.cells[1], row.cells[2]]) {
      for (const node of cell.childNodes) {
        if (node.classList?.contains('path-guide') || node.classList?.contains('signal-comparison') ||
            node.classList?.contains('sensor-back')) continue;
        if (node.classList?.contains('scanner-details')) {
          for (const field of node.querySelectorAll('dt, div:not(.report-age, .scanner-earlier) > dd:first-of-type')) {
            fields.push(field.textContent);
          }
        } else fields.push(node.textContent);
      }
    }
    const text = pathSearchText(fields.join(' '));
    reportTexts.set(row, text);
    return text;
  }

  function appendMeshReportReadings(tr, evidence, fmt, row) {
    const readings = meshMeasurements(fmt, row);
    let list;
    if (readings.length) {
      list = element('ul', '');
      list.className = 'mesh-readings';
      list.setAttribute('role', 'list');
      appendMeshReadings(list, fmt, readings);
      evidence.classList.add('mesh-evidence');
      evidence.append(list);
    }
    // A Zigbee network can report a channel without any device measurements.
    if (row.scope !== 'ha_mesh') return;
    const matter = readings.find(item => item.term === 'channel');
    const zigbee = zigbeeNetworkChannel(row);
    const channels = zigbee === undefined ? matter?.channels : [zigbee];
    const signals = matter?.distribution?.signals;
    const dbm = readings.some(item => item.term === 'signal') ? [...row.rssi_dbm] : undefined;
    if (!channels && !dbm) return;
    for (const match of signals?.values() ?? []) dbm.push(...match.range);
    // Empty pairs are an explicit result. Older reports can omit the field.
    const unpaired = row.family === 'matter_wifi' && !!dbm && !signals;
    // Only validated distributions render bars, in the same order as their channels.
    const bars = matter?.distribution && !matter.distribution.single
      ? list.querySelector('.matter-channels').children : undefined;
    pathReadings.set(tr, { dbm, channels, signals, bars, unpaired });
  }

  function markReportChannel(readings, channel) {
    if (!readings?.bars) return;
    const next = channel === undefined ? undefined : readings.bars[readings.channels.indexOf(channel)];
    if (next === readings.marked) return;
    readings.marked?.removeAttribute('data-channel-match');
    next?.setAttribute('data-channel-match', '');
    readings.marked = next;
  }

  function matchReportRows(rows, query, kinds, rotating) {
    const { terms } = query;
    const channelOnly = query.channel !== undefined && query.level?.unit === 'dbm'
      ? { ...query, level: undefined } : undefined;
    let channelFound = false;
    const filtering = Boolean(terms.length || query.meshSource || query.level || query.connection ||
      query.channel !== undefined || query.invalid);
    let waitingForScanner = rotating && boundedInt(query.number, 1, 128);
    const matches = new Map();
    const visible = new Set();
    const guides = new Map();
    const scanners = new Set();
    let adapterAdvice = false;
    let total = 0, signals = 0, gaps = 0, unpaired = 0, hasRelative = false, hasSelected = false, hasMissing = false;
    // Keep every available kind in the map, including those with no matches.
    // Count search hits before narrowing by group. Only visible rows supply notes and actions.
    for (const row of rows) {
      const kind = row.dataset.pathKind;
      if (waitingForScanner && row.dataset.scannerAlias === query.scanner) waitingForScanner = false;
      const found = !filtering || pathMatches(row, query);
      matches.set(kind, (matches.get(kind) ?? 0) + Number(found));
      if (found) total++;
      const hidden = !found || (!!kinds && !kinds.includes(kind));
      if (row.hidden !== hidden) row.hidden = hidden;
      if (kind === 'mesh_cache') {
        const readings = pathReadings.get(row);
        if (channelOnly && !total && !channelFound && (!kinds || kinds.includes(kind))) {
          channelFound = pathMatches(row, channelOnly);
        }
        markReportChannel(readings, hidden ? undefined : query.channel);
        if (!hidden && query.channel !== undefined && readings?.unpaired) unpaired++;
      }
      const sensor = kind === 'ha_signal' || kind === 'ha_signal_db';
      if (sensor && row.hasAttribute('data-missing-sensor')) hasMissing = true;
      if (hidden) continue;
      visible.add(kind);
      if (row.hasAttribute('data-adapter-advice')) {
        const guide = row.querySelector('.path-guide');
        if (guide.hidden !== adapterAdvice) guide.hidden = adapterAdvice;
        adapterAdvice = true;
      }
      if (row.hasAttribute('data-review-scanner')) scanners.add(row.dataset.scannerAlias);
      if (!sensor) continue;
      if (row.hasAttribute('data-current-signal')) {
        signals++;
        if (kind === 'ha_signal_db') hasRelative = true;
      } else if (row.hasAttribute('data-signal-gap')) gaps++;
      if (row.hasAttribute('data-selected-sensor')) hasSelected = true;
      const action = row.dataset.sensorAction;
      if (action && !guides.has(action)) {
        const guide = row.querySelector('.path-guide');
        if (guide) guides.set(action, guide);
      }
    }
    return { matches, total, waitingForScanner, visible, guides, scanners, channelFound,
      signals, gaps, unpaired, hasRelative, hasSelected, hasMissing };
  }

  function reportKey(row, context, model) {
    const { options, kind, group, signalRevision, scannerRevision } = context;
    const { match, change, splitTime, readings } = model;
    const { check_age_s, ...fields } = row;
    // Sensors expose exact timestamps and radios join samples by time.
    // On other rows a new positive timestamp only changes the age label.
    if (!sensorKind(row) && row.kind !== 'radio_metrics' && Number.isFinite(row.at) && row.at > 0) fields.at = 1;
    let extra = null;
    if (sensorKind(row)) {
      if (signalRevision !== undefined && !observationRevision(signalRevision)) return;
      extra = [signalRevision ?? null, change, splitTime];
    } else if (row.kind === 'ble_scanner') {
      if (scannerRevision !== undefined && !observationRevision(scannerRevision)) return;
      // Scanner ages affect which measurements are eligible. Compare the
      // resulting fields even though their running ages update separately.
      delete fields.selected_age_s;
      delete fields.earlier_signal_age_s;
      extra = [scannerRevision ?? null, kind ?? null, group?.label ?? null, !!group?.partial,
        readings?.withSignal ?? null, !!readings?.received, !!readings?.earlierSignal];
    } else if (match) {
      // The radio sample travels separately. Its age is already in the time cell.
      extra = [match.key, match.channel, match.readings, match.windowLabel];
    }
    // The wire format is JSON. Bypass reuse for malformed values that
    // stringify would silently drop, round to zero or turn into null.
    let valid = true;
    const key = JSON.stringify([fields, options.labels.get(row) ?? null, options.providers.has(row), extra],
      (_, value) => {
        if (value === undefined || (typeof value === 'number' && (!Number.isFinite(value) || Object.is(value, -0)))) valid = false;
        return value;
      });
    return valid ? key : undefined;
  }

  function reportModel(row, { radio, comparisons, now, fmt, coverage }) {
    const validSignal = currentSignal(row);
    const gap = sensorGapDetail(row);
    const invalidSignal = sensorKind(row) && row.state === 'reported' && !validSignal;
    const checked = ['ble_scanner', 'mesh_cache'].includes(row.kind) && row.check_age_s !== undefined;
    const basis = invalidSignal ? null : gap ? 'Last valid report' : pathTime.get(row.basis) ?? (checked ? 'Checked' : null);
    const when = checked ? age(0, row.check_age_s >= 0 ? row.check_age_s : null, basis)
      : basis && Number.isFinite(row.at) ? age(row.at, now, basis) : '—';
    const splitTime = !!(validSignal || gap) && when.startsWith(basis + ' ');
    const change = validSignal && comparisonLabel(row, comparisons);
    // A shared alias alone cannot identify a radio sample in this snapshot.
    const match = row.kind === 'radio_metrics' && row.scope === 'relay' &&
      row.state === 'reported' && row.basis === 'sample' && radio.find(report =>
        report.id === row.source && report.medium === row.medium && report.measuredAt === row.at);
    const readings = row.kind === 'ble_scanner' && ['reported', 'no_selected', 'partial'].includes(row.state)
      ? scannerReadings(fmt, row, false, coverage) : undefined;
    return { validSignal, gap, invalidSignal, basis, when, splitTime, change, match, readings };
  }

  function setReportTime(time, basis, when) {
    // Keep a short age together. A Back button may share this cell.
    const label = basis && when.startsWith(basis + ' ') ? basis + ' ' : '';
    const text = label || when;
    if (time.firstChild.data !== text) time.firstChild.data = text;
    const child = time.firstElementChild;
    const elapsed = child?.classList.contains('report-elapsed') ? child : null;
    if (!label) {
      elapsed?.remove();
      return;
    }
    const value = when.slice(label.length);
    if (!elapsed) {
      const span = element('span', value);
      span.className = 'report-elapsed';
      time.firstChild.after(span);
    } else if (elapsed.textContent !== value) elapsed.textContent = value;
  }

  function refreshReportTime(tr, { when, basis, splitTime, readings }, comparison) {
    if (readings?.received) {
      const received = tr.querySelector('.report-age dd');
      if (received.textContent !== readings.received) received.textContent = readings.received;
    }
    if (readings?.earlierAge) {
      const earlier = tr.querySelector('.scanner-earlier dd:last-child');
      const note = earlierSignalNote(readings.earlierAge);
      if (earlier.textContent !== note) earlier.textContent = note;
    }
    const time = tr.cells[3];
    if (!splitTime) {
      setReportTime(time, basis, when);
      return;
    }
    const elapsed = time.querySelector('.signal-current-age, .signal-gap-age');
    const value = when.slice(basis.length + 1);
    if (elapsed.textContent !== value) {
      elapsed.textContent = value;
      time.querySelector('.signal-time-toggle')?.setAttribute('aria-label',
        value + ', report times for ' + tr.dataset.currentSignal);
    }
    const prior = comparison && tr.querySelector('.signal-prior-age');
    if (prior && prior.textContent !== comparison.age) prior.textContent = comparison.age;
  }

  function labelTableRow(row, headers) {
    row.setAttribute('role', 'row');
    [...row.cells].forEach((cell, index) => {
      cell.setAttribute('role', 'cell');
      cell.headers = headers[index].id;
      cell.dataset.label = headers[index].textContent;
    });
  }

  function readingRow(label, reading, detail) {
    const item = element('li', '');
    const name = element('span', label);
    const count = element('span', detail);
    count.className = 'bar-detail numeric';
    item.append(name, reading, count);
    return item;
  }
  function meterRow(label, value, max, detail, min = 0) {
    const meter = document.createElement('meter');
    meter.min = min;
    meter.max = max;
    meter.value = value;
    meter.setAttribute('aria-label', `${label}: ${detail}`);
    return readingRow(label, meter, detail);
  }
  const signalAlias = value => typeof value === 'string' && /^HA signal [1-9][0-9]*$/.test(value);
  const MAX_SIGNAL_SENSORS = 8;
  const isDbSensor = row => row?.kind === 'ha_signal_db';
  const sensorKind = row => row?.kind === 'ha_signal' || isDbSensor(row);
  const relativeGuide = 'dB can describe gain, loss or signal quality. Compare readings from the same sensor.';
  function sensorLevel(row, reading = row) {
    if (isDbSensor(row)) {
      const value = reading?.signal_db;
      if (reading?.signal_dbm === undefined && Number.isFinite(value) && Math.abs(value) <= 300) return value;
    } else {
      const value = reading?.signal_dbm;
      if (reading?.signal_db === undefined && Number.isFinite(value) && value >= -200 && value <= 100) return value;
    }
  }
  const trackedSensor = row => sensorKind(row) && row.scope === 'ha_entity' && signalAlias(row.source);
  const selectedSensor = row => trackedSensor(row) && row.selected === true && /^HA signal [1-8]$/.test(row.source);
  const disabledSignal = row => row.kind === 'ha_signal' && row.scope === 'ha_entity' && row.state === 'waiting' &&
    row.disabled_signal === true && row.source === null && row.selected !== true && row.at === null && row.basis === null;
  const sensorReport = row => trackedSensor(row) && row.basis === 'ha_report' && Number.isFinite(row.at) && row.at > 0;
  const currentSignal = row => sensorReport(row) && row.state === 'reported' && sensorLevel(row) !== undefined;
  const signalGap = row => (sensorReport(row) && (row.state === 'stale' || row.state === 'unavailable')) ||
    (selectedSensor(row) && row.state === 'waiting' && row.at === null && row.basis === null);
  const sensorIssues = new Map([
    ['unknown', { status: 'Value unknown', guide: 'Wait for the sensor’s next update.' }],
    ['unavailable', { status: 'Sensor unavailable', guide: 'Check the sensor’s integration in Devices & services.' }],
    ['invalid', { status: 'Invalid reading', guide: 'Expected a number from −200 to 100 dBm.' }],
  ]);
  const waitingReasons = new Map([
    ['missing', { status: 'Sensor not found', guide: 'Open Configure → Signal sensors to choose a replacement.', action: 'list' }],
    ['disabled', { status: 'Sensor disabled', guide: 'In Entities, filter by Disabled.', action: 'entities' }],
    ['restored', { status: 'Waiting for setup', guide: 'Check whether the sensor’s integration has loaded.' }],
    ['incompatible', { status: 'Check sensor type', guide: 'Choose a signal strength sensor that reports dBm or dB.', action: 'list' }],
    ['unknown', sensorIssues.get('unknown')],
    ['unavailable', sensorIssues.get('unavailable')],
    ['invalid', { status: 'Invalid reading', guide: 'Check that this sensor reports a number in dBm or dB.' }],
  ]);
  function sensorGapDetail(row) {
    if (!signalGap(row)) return;
    if (row.state === 'waiting') return waitingReasons.get(row.waiting_reason) ??
      { status: 'No reading yet', guide: 'Check that this sensor is enabled and reports dBm or dB.' };
    if (row.state === 'stale') return { status: 'Stale', guide: 'Some sensors report only when the value changes.' };
    if (isDbSensor(row) && row.reading_issue === 'invalid') {
      return { status: 'Invalid reading', guide: 'Expected a number from −300 to 300 dB.' };
    }
    return sensorIssues.get(row.reading_issue) ?? {
      status: 'Reading unavailable', guide: 'Check the sensor’s latest state in Home Assistant.',
    };
  }
  const sensorValue = (fmt, row, value) => fmt.metricNumber(value === 0 ? 0 : value) + (isDbSensor(row) ? ' dB' : ' dBm');
  const comparisonLabel = (row, comparisons) => row.resumed_after_gap === true
    ? 'Reporting again' : comparisons.get(row)?.label ?? (comparisons.size ? 'No comparison' : '');

  function sensorItems(list) {
    return new Map(Array.from(list.children, item => [item.querySelector('button').dataset.sensor, item]));
  }

  function sensorButton(source) {
    const button = element('button', source);
    button.type = 'button';
    button.dataset.sensor = source;
    return button;
  }

  function sensorMark(row) {
    const relative = isDbSensor(row);
    const gauge = relative ? element('span', '') : document.createElement('meter');
    if (relative) gauge.className = 'sensor-reference';
    else gauge.setAttribute('aria-label', row.source);
    const mark = readingRow('', gauge, '');
    mark.toggleAttribute('data-relative', relative);
    mark.firstElementChild.append(sensorButton(row.source), Object.assign(element('span', ''), { className: 'muted' }));
    return mark;
  }

  function updateSensorMark(mark, row, comparisons, now, fmt, low, high) {
    const name = mark.firstElementChild;
    const button = name.firstElementChild;
    const received = age(row.at, now);
    if (name.lastElementChild.textContent !== received) name.lastElementChild.textContent = received;
    const value = sensorValue(fmt, row, sensorLevel(row));
    const comparison = comparisons.get(row);
    const label = comparisonLabel(row, comparisons);
    const detail = mark.querySelector('.bar-detail');
    if (detail.textContent !== value + label) {
      detail.textContent = value;
      if (label) {
        const difference = element('span', label);
        difference.className = 'sensor-difference';
        detail.append(difference);
      }
    }
    const reading = value + ', ' + received + (comparison
      ? ', ' + comparison.label + ', previous report ' + comparison.value + ', ' + comparison.age
      : label ? ', ' + label : '');
    const action = 'View report for ' + row.source + ', ' + reading;
    if (button.getAttribute('aria-label') !== action) button.setAttribute('aria-label', action);
    const gauge = name.nextElementSibling;
    if (isDbSensor(row)) {
      const previous = comparison ? 'Previous ' + comparison.value : '';
      if (gauge.textContent !== previous) gauge.textContent = previous;
      return;
    }
    // The full list sets the scale. A hidden reading can move a visible tick.
    for (const [field, number] of [['min', low], ['max', high], ['value', row.signal_dbm]]) {
      if (gauge.getAttribute(field) !== String(number)) gauge.setAttribute(field, number);
    }
    if (gauge.getAttribute('aria-valuetext') !== reading) gauge.setAttribute('aria-valuetext', reading);
    let tick = mark.querySelector('.sensor-prior');
    if (!comparison) {
      tick?.remove();
      return;
    }
    if (!tick) {
      tick = element('span', '');
      tick.className = 'sensor-prior';
      tick.setAttribute('aria-hidden', 'true');
      mark.append(tick);
    }
    const position = (comparison.level - low) * 100 / (high - low) + '%';
    if (tick.style.getPropertyValue('--position') !== position) tick.style.setProperty('--position', position);
  }

  // Only Core can pair writes by registry owner. Never join aliases across snapshots.
  function sensorComparison(fmt, row, now) {
    if (row.resumed_after_gap === true || !row.previous_report) return;
    const prior = row.previous_report;
    const level = sensorLevel(row, prior);
    if (level === undefined || !Number.isFinite(prior.at) || !Number.isFinite(now) ||
        prior.at <= 0 || prior.at >= row.at || row.at > now || now - prior.at >= 120) return;
    const delta = sensorLevel(row) - level;
    const amount = Math.abs(delta) < .000001 ? '<' + fmt.fine(.000001) : fmt.fine(Math.abs(delta));
    const label = delta === 0 ? 'No change' : amount + (delta > 0 ? ' dB higher' : ' dB lower');
    return { at: prior.at, level, label, value: sensorValue(fmt, row, level), age: age(prior.at, now) };
  }

  function antennaRows(fmt, hardware) {
    const rows = hardware?.antennas;
    if (hardware?.state !== 'reported' || !Array.isArray(rows) || rows.length > 128) return [];
    const direction = (available, allowed) => !boundedInt(available, 1, 32) ? null
      : boundedInt(allowed, 1, available) ? `${fmt.num(allowed)} of ${fmt.num(available)}` : `${fmt.num(available)} listed`;
    const radios = new Map();
    for (const row of rows) {
      if (!boundedInt(row?.phy, 0, 0xffffffff)) continue;
      if (radios.has(row.phy)) {
        radios.set(row.phy, null);
        continue;
      }
      const rx = direction(row.available_rx, row.allowed_rx);
      const tx = direction(row.available_tx, row.allowed_tx);
      radios.set(row.phy, rx || tx ? [String(row.phy), rx ?? '—', tx ?? '—'] : null);
    }
    return [...radios.values()].filter(Boolean);
  }
  function adapterQueues(hardware) {
    const rows = hardware?.tx_queues;
    if (hardware?.state !== 'reported' || !Array.isArray(rows) || rows.length > 128) return [];
    const fields = ['backlog_packets', 'packet_limit', 'backlog_bytes', 'memory_limit_bytes', 'quantum_bytes', 'flow_buckets'];
    const queues = new Map();
    for (const row of rows) {
      if (!boundedInt(row?.phy, 0, 0xffffffff)) continue;
      const phy = String(row.phy);
      const keys = fields.filter(key => boundedInt(row[key], 0, 0xffffffff));
      const valid = keys.length && !queues.has(phy);
      queues.set(phy, valid ? {phy, ...Object.fromEntries(keys.map(key => [key, row[key]]))} : null);
    }
    return [...queues.values()].filter(Boolean);
  }

  function queueRow(label, detail) {
    const row = element('div', '');
    row.append(element('dt', label), element('dd', detail));
    return row;
  }

  function adapterQueueCard(fmt, queue) {
    const card = element('section', '');
    const name = 'Adapter ' + queue.phy;
    const list = element('dl', '');
    card.append(element('h4', name), list);
    const add = (label, value) => {
      if (value !== undefined) list.append(queueRow(label, fmt.num(value)));
    };
    const {backlog_packets: packets, packet_limit: limit} = queue;
    if (limit > 0 && packets !== undefined && packets <= limit) {
      const detail = fmt.num(packets) + ' of ' + fmt.num(limit);
      const row = queueRow('Packets waiting', detail);
      const meter = document.createElement('meter');
      meter.max = limit;
      meter.value = packets;
      meter.setAttribute('aria-label', name + ' · Packets waiting');
      meter.setAttribute('aria-valuetext', detail);
      row.lastElementChild.append(meter);
      list.append(row);
    } else {
      add('Packets waiting', packets);
      add('Packet limit', limit);
    }
    // Backlog accounting varies by driver. Only packets have a comparable denominator.
    add('Bytes queued', queue.backlog_bytes);
    add('Memory limit (bytes)', queue.memory_limit_bytes);
    add('Bytes per flow per round', queue.quantum_bytes);
    add('Flow buckets', queue.flow_buckets);
    return card;
  }

  function adapterInventory(fmt, hardware) {
    const all = inventoryRows(hardware);
    const antennaData = antennaRows(fmt, hardware);
    const units = physicalRadios(hardware);
    const queues = adapterQueues(hardware);
    const roles = adapterRoles(hardware);
    const ids = new Set(antennaData.map(([id]) => id));
    for (const unit of units) ids.add(unit.phy);
    for (const queue of queues) ids.add(queue.phy);
    for (const row of roles) ids.add(row.phy);
    for (const band of all) {
      if (boundedInt(band.phy, 0, 0xffffffff)) ids.add(String(band.phy));
    }
    const primary = all.length ? 'bands' : units.length ? 'radios' : antennaData.length ? 'antennas'
      : queues.length ? 'queues' : roles.length ? 'roles' : '';
    return {all, antennaData, units, queues, roles, ids, primary};
  }

  function physicalRadios(hardware) {
    const rows = hardware?.physical_radios;
    if (hardware?.state !== 'reported' || !Array.isArray(rows) || rows.length > 128) return [];
    const units = new Map();
    let ranges = 0;
    for (const row of rows) {
      if (!boundedInt(row?.phy, 0, 0xffffffff) || !boundedInt(row.index, 0, 31)) continue;
      const key = row.phy + '/' + row.index;
      const spans = row.ranges_khz;
      if (units.has(key) || !Array.isArray(spans) || spans.length > 16) {
        units.set(key, null);
        continue;
      }
      ranges += spans.length;
      if (ranges > 256) return [];
      units.set(key, {
        phy: String(row.phy), index: row.index,
        antennas: boundedInt(row.antennas, 1, 32) ? row.antennas : null,
        spans: spans.filter(pair => Array.isArray(pair) && pair.length === 2 &&
          boundedInt(pair[0], 0, 0xffffffff) && boundedInt(pair[1], pair[0] + 1, 0xffffffff)),
      });
    }
    return [...units.values()].filter(Boolean);
  }
  function allowedRadios(row, units) {
    const mask = row.local_radio_mask;
    if (row.backend !== 'nl80211' || !boundedInt(mask, 0, 0xffffffff)) return '';
    const radios = units.filter(unit => unit.phy === String(row.local_phy));
    if (!radios.length) return '';
    // Zero is explicitly unrestricted. A missing mask has no such meaning.
    if (!mask) return 'All radios allowed';
    const allowed = radios.filter(unit => (mask >>> unit.index) & 1).map(unit => unit.index);
    // The interface and hardware lists refresh independently. Never show a
    // partial permission list if the driver refers to an unlisted radio.
    if (allowed.reduce((bits, index) => bits + 2 ** index, 0) !== mask) return '';
    return (allowed.length === 1 ? 'Allowed on Radio ' : 'Allowed on radios ') + allowed.join(', ');
  }
  function inventoryRows(hardware) {
    if (hardware?.state !== 'reported' || !Array.isArray(hardware.bands)) return [];
    return hardware.bands.filter(row => Number.isSafeInteger(row?.reported) && row.reported > 0 && boundedInt(row.disabled, 0, row.reported));
  }
  function comparableRadios(bands) {
    const shared = new Map();
    for (const row of bands) {
      const total = row.reported - row.disabled;
      if (!boundedInt(row.phy, 0, 0xffffffff) || !boundedInt(row.shared_centers, 0, total)) return false;
      shared.set(row.phy, (shared.get(row.phy) ?? 0) + row.shared_centers);
    }
    if (shared.size < 2 || shared.size > 128) return false;
    const counts = [...shared.values()];
    // Every shared center must appear on at least one other radio.
    return Math.max(...counts) * 2 <= counts.reduce((sum, n) => sum + n, 0);
  }
  // A missing map is a legacy snapshot. A supplied but invalid map cannot
  // establish which centers may have power, width or radar details.
  function channelIndex(band) {
    const rows = band.channel_map;
    if (rows === undefined) return;
    const enabled = new Set(), checks = new Set();
    if (!Array.isArray(rows) || rows.length !== band.reported ||
        !boundedInt(rows.length, 1, 4096) || !boundedInt(band.phy, 0, 0xffffffff)) return null;
    let previous = 0, disabled = 0, restricted = 0, radar = 0;
    for (const row of rows) {
      if (!Array.isArray(row) || row.length !== 4 || !boundedInt(row[0], 100000, 100000000) ||
          row[0] <= previous || typeof row[1] !== 'boolean' || typeof row[2] !== 'boolean' ||
          typeof row[3] !== 'boolean') return null;
      previous = row[0];
      if (!row[1]) {
        enabled.add(row[0]);
        if (row[3]) checks.add(row[0]);
      }
      if (row[1]) disabled++;
      if (row[2]) restricted++;
      if (row[3]) radar++;
    }
    if (rows[0][0] !== band.low_khz || previous !== band.high_khz ||
        disabled !== band.disabled || restricted !== band.no_ir || radar !== band.radar_required) return null;
    return { enabled, checks };
  }

  // Match across the full inventory before filtering to the selected adapter.
  function channelPeers(bands, indexes) {
    const owners = new Map(), seen = new Set();
    for (const band of bands) {
      if (!indexes.get(band)) return;
      for (const [khz, disabled] of band.channel_map) {
        const key = band.phy + '/' + khz;
        if (seen.has(key) || seen.size >= 4096) return;
        seen.add(key);
        if (disabled) continue;
        if (!owners.has(khz)) owners.set(khz, []);
        owners.get(khz).push(band.phy);
      }
    }
    for (const ids of owners.values()) ids.sort((a, b) => a - b);
    const matches = new Map();
    for (const band of bands) {
      const byCenter = band.channel_map.map(([khz, disabled]) => disabled ? null : owners.get(khz));
      if (byCenter.filter(ids => ids?.length > 1).length !== band.shared_centers) return;
      matches.set(band, byCenter);
    }
    return matches;
  }

  function appendChannelMap(item, fmt, band, peers) {
    frequencyDetails(item, 'channel-frequencies', 'All listed frequencies',
      'The driver can omit restrictions. A listing alone doesn’t mean you can transmit.',
      [['Driver report']], add => {
        for (const [index, [khz, disabled, restricted, radar]] of band.channel_map.entries()) {
          const labels = [];
          if (disabled) labels.push('Disabled');
          if (restricted) labels.push('Starting a transmission is restricted');
          if (radar) labels.push('Radar check required');
          if (peers?.[index]?.length > 1) {
            const others = peers[index].filter(id => id !== band.phy);
            if (others.length) labels.push((others.length === 1 ? 'Also on adapter ' : 'Also on adapters ') + others.join(', '));
          }
          add(fmt.shortFreq(khz * 1000), [labels.length ? labels : 'Listed']);
        }
      });
  }

  const frequencyRestrictions = [
    ['indoor_only', 'Indoor use only'],
    ['no_4mhz', 'No 4 MHz channels'],
    ['no_8mhz', 'No 8 MHz channels'],
    ['no_10mhz', 'No 10 MHz channels'],
    ['no_16mhz', 'No 16 MHz channels'],
    ['no_20mhz', 'No 20 MHz channels'],
    ['no_ht40_minus', 'No 40 MHz extension below'],
    ['no_ht40_plus', 'No 40 MHz extension above'],
    ['no_80mhz', 'No 80 MHz channels'],
    ['no_160mhz', 'No contiguous 160 MHz'],
    ['no_320mhz', 'No 320 MHz channels'],
    ['no_he', 'No Wi-Fi 6 mode (HE)'],
    ['no_eht', 'No Wi-Fi 7 mode (EHT)'],
    ['no_uhr', 'No UHR mode'],
    ['no_6ghz_vlp_client', 'Can’t join 6 GHz VLP access points'],
    ['no_6ghz_afc_client', 'Can’t join 6 GHz AFC access points'],
    ['s1g_no_primary', 'No primary channel below 1 GHz (S1G)'],
  ];

  const wifiRoles = [
    ['client', 'Client'], ['ap', 'Access point'], ['mesh', 'Mesh'],
    ['p2p_client', 'Wi-Fi Direct client'], ['p2p_owner', 'Wi-Fi Direct owner'],
    ['adhoc', 'Ad hoc'], ['nan', 'Wi-Fi Aware'], ['nan_data', 'Wi-Fi Aware data'],
  ];
  const interfaceRoles = [
    ...wifiRoles, ['p2p_device', 'Wi-Fi Direct device'], ['ap_vlan', 'Access point VLAN'],
    ['wds', 'Wireless distribution (WDS)'], ['monitor', 'Monitor'], ['ocb', 'OCB'],
    ['pd', 'Proximity detection'],
  ];

  function adapterRoles(hardware) {
    const rows = hardware?.interface_roles;
    if (hardware?.state !== 'reported' || !Array.isArray(rows) || rows.length > 128) return [];
    const valid = names => Array.isArray(names) && names.length <= interfaceRoles.length && new Set(names).size === names.length;
    const adapters = new Map();
    for (const row of rows) {
      if (!boundedInt(row?.phy, 0, 0xffffffff)) continue;
      const phy = String(row.phy);
      if (adapters.has(phy) || !valid(row.roles)) {
        adapters.set(phy, null);
        continue;
      }
      const software = valid(row.software) && row.software.every(key => row.roles.includes(key)) ? row.software : [];
      const roles = interfaceRoles.filter(([key]) => row.roles.includes(key))
        .map(([key, label]) => ({label, software: software.includes(key)}));
      adapters.set(phy, roles.length ? {phy, roles} : null);
    }
    return [...adapters.values()].filter(Boolean).sort((a, b) => Number(a.phy) - Number(b.phy));
  }

  function adapterRoleCard({phy, roles}) {
    const card = element('section', '');
    const list = element('ul', '');
    list.setAttribute('role', 'list');
    for (const {label, software} of roles) {
      const item = element('li', '');
      item.append(element('span', label));
      if (software) item.append(element('small', 'Software'));
      list.append(item);
    }
    card.append(element('h4', 'Adapter ' + phy), list);
    return card;
  }

  const wifiModes = [['he', 'Wi-Fi 6'], ['eht', 'Wi-Fi 7'], ['uhr', 'UHR']];

  function streamRow(rows, label, width, pair, max) {
    const rx = boundedInt(pair?.rx, 1, max) ? pair.rx : null;
    const tx = boundedInt(pair?.tx, 1, max) ? pair.tx : null;
    if (rx || tx) rows.push([label, width, rx, tx]);
  }

  function streamRows(rows, label, limits, widths) {
    if (!limits) return;
    for (const width of widths) streamRow(rows, label, width, limits[width], 8);
  }

  function appendStreams(item, band, generation, rows) {
    if (!rows.length) return;
    const details = element('details', '');
    const table = element('table', '');
    details.dataset.streams = generation ?? 'band';
    const title = generation ? generation + ' spatial streams' : 'Streams by mode';
    table.setAttribute('aria-label', `${title}, ${band.band}, Adapter ${band.phy}`);
    const head = table.createTHead().insertRow();
    for (const label of [generation ? 'Role' : 'Mode', 'Receive', 'Send']) {
      const col = element('th', label);
      col.scope = 'col';
      head.append(col);
    }
    const body = table.createTBody();
    for (const [label, width, rx, tx] of rows) {
      const row = body.insertRow();
      const rowHeader = element('th', label);
      rowHeader.scope = 'row';
      if (width) {
        const range = element('small', width === '40' || width === '80' ? 'Up to ' : '');
        range.append(element('span', width + ' MHz'));
        rowHeader.append(range);
      }
      row.append(rowHeader, element('td', rx ?? '—'), element('td', tx ?? '—'));
    }
    const explanation = generation
      ? 'The most streams this adapter can receive or send at once for each channel width.'
      : 'The number of spatial streams can vary with channel width.';
    details.append(element('summary', title),
      element('small', explanation + ' A dash means the limit is unknown.'), table);
    item.append(details);
  }

  function appendWifiModes(item, band) {
    if (!['2.4 GHz', '4.9 GHz', '5 GHz', '6 GHz'].includes(band.band)) return;
    const roles = band.modes_by_role ?? {};
    const general = band.band_modes;
    const list = element('dl', '');
    list.className = 'wifi-modes';
    const byMode = [], he = [], eht = [];
    const base = band.band === '2.4 GHz' ? ['20', '40'] : ['20', '80', '160'];
    const heWidths = band.band === '2.4 GHz' ? base : [...base, '80+80'];
    const ehtWidths = band.band === '6 GHz' ? [...base, '320'] : base;
    if (band.band !== '6 GHz' && Array.isArray(general) && general.length > 0 && general.length <= 2) {
      const modes = [['ht', 'Wi-Fi 4', 4], ['vht', 'Wi-Fi 5', 8]].filter(([key]) => general.includes(key));
      if (modes.length === general.length) {
        list.append(driverMetric('No role listed', modes.map(([, label]) => label)));
        for (const [mode, label, max] of modes) streamRow(byMode, label, null, band.band_streams?.[mode], max);
      }
    }
    for (const [role, label] of wifiRoles) {
      const modes = roles[role];
      if (!Array.isArray(modes) || !modes.length || modes.length > wifiModes.length ||
          (modes.includes('eht') && !modes.includes('he'))) continue;
      const names = wifiModes.filter(([key]) => modes.includes(key)).map(([, name]) => name);
      if (names.length !== modes.length) continue;
      list.append(driverMetric(label, names));
      if (modes.includes('he')) streamRows(he, label, band.he_streams?.[role], heWidths);
      if (modes.includes('eht')) streamRows(eht, label, band.eht_streams?.[role], ehtWidths);
    }
    if (list.childElementCount) {
      item.append(element('h5', 'Wi-Fi modes'),
        element('small', 'Your driver reports these modes for this band. Your connection may use a different mode.'), list);
      appendStreams(item, band, null, byMode);
      appendStreams(item, band, 'Wi-Fi 6', he);
      appendStreams(item, band, 'Wi-Fi 7', eht);
    }
  }

  function appendHaLow(item, fmt, band) {
    const report = band.s1g;
    if (!report || band.band !== 'Sub-1 GHz' || !boundedInt(band.phy, 0, 0xffffffff) ||
        !boundedInt(band.low_khz, 100000, 999999) || !boundedInt(band.high_khz, band.low_khz, 999999)) return;
    const {max_width_mhz: max, short_gi_mhz: short, rx, tx, twt_request: request, twt_respond: respond} = report;
    const widths = [1, 2, 4, 8, 16];
    if (max !== null && ![2, 4, 8, 16].includes(max)) return;
    const valid = Array.isArray(short) && short.length && short.length <= widths.length &&
      short.every((w, i) => widths.includes(w) && (!i || w > short[i - 1]));
    const conflict = max === null || (valid && short.at(-1) > max) ||
      widths.some(w => w > max && boundedInt(band.width_counts_mhz?.[w], 1, band.reported - band.disabled));
    const list = element('dl', '');
    list.className = 's1g';
    const limit = driverMetric('Maximum width', conflict ? 'Conflicting reports' : fmt.num(max) + ' MHz');
    limit.toggleAttribute('data-conflict', conflict);
    list.append(limit);
    if (valid) list.append(driverMetric('Short guard interval',
      short.map((w, i) => fmt.num(w) + (i === short.length - 1 ? ' MHz' : ''))));
    if (boundedInt(rx, 1, 4)) list.append(driverMetric('Receive streams', fmt.num(rx)));
    if (boundedInt(tx, 1, 4)) list.append(driverMetric('Transmit streams', fmt.num(tx)));
    if (typeof request === 'boolean' && typeof respond === 'boolean' && (request || respond)) {
      list.append(driverMetric('Target wake time', request && respond ? 'Request and respond' : request ? 'Request' : 'Respond'));
    }
    item.append(element('h5', 'Wi-Fi HaLow (802.11ah)'),
      element('small', conflict ? 'The driver lists a wider channel than its stated maximum.' :
        'These are adapter capabilities. The current connection may use different settings.'), list);
  }

  function appendEdmg(item, fmt, band) {
    const { channel_mask: mask, bw_config: config } = band.edmg ?? {};
    if (band.band !== '60 GHz' || !boundedInt(mask, 1, 63) || !boundedInt(config, 4, 15) ||
        !boundedInt(band.low_khz, 57000000, 71000000) ||
        !boundedInt(band.high_khz, band.low_khz, 71000000)) return;
    const channels = [];
    for (let bit = 0; bit < 6; bit++) {
      if (mask & (1 << bit)) channels.push(fmt.num(bit + 1));
    }
    // Linux configurations 4–7, 8–11 and 12–15 repeat the single-block
    // widths, with successive groups adding separate pairs of blocks.
    const widths = [2.16, 4.32, 6.48, 8.64].slice(0, 1 + config % 4);
    const list = element('dl', '');
    list.className = 'edmg';
    list.append(driverMetric('Channel numbers', channels.join(', ')),
      driverMetric('Single block', widths.map(n => fmt.fine(n)).join(', ') + ' GHz'));
    if (config >= 8) {
      const pairs = config >= 12 ? [2.16, 4.32] : [2.16];
      list.append(driverMetric('Two blocks', pairs.map(n => '2 × ' + fmt.fine(n) + ' GHz')));
    }
    item.append(element('h5', '802.11ay (EDMG)'),
      element('small', 'These are the adapter’s capabilities. The list can include disabled channels.'), list);
  }

  function frequencyTable(title, headings, populate) {
    const table = element('table', '');
    table.setAttribute('aria-label', title);
    const header = table.createTHead().insertRow();
    for (const [label, unit] of [['Frequency', 'MHz'], ...headings]) {
      const cell = element('th', label);
      cell.scope = 'col';
      if (unit) cell.append(' ', element('small', unit));
      header.append(cell);
    }
    const body = table.createTBody();
    populate((frequency, values) => {
      const row = body.insertRow();
      const key = element('th', frequency);
      key.scope = 'row';
      row.append(key);
      for (const value of values) {
        const cell = row.insertCell();
        if (Array.isArray(value) && value.length > 1) {
          const list = element('ul', '');
          for (const label of value) list.append(element('li', label));
          cell.append(list);
        } else {
          cell.textContent = (Array.isArray(value) ? value[0] : value) ?? 'Unknown';
          if (value === null) cell.className = 'muted';
        }
      }
      return row;
    });
    return table;
  }

  function frequencyDetails(item, name, title, note, headings, populate) {
    const details = element('details', '');
    details.className = 'frequency-details ' + name;
    details.append(element('summary', title));
    details.addEventListener('toggle', () => {
      if (!details.isConnected || !details.open || details.querySelector('table')) return;
      const table = frequencyTable(title, headings, populate);
      details.append(element('small', note), table);
    });
    item.append(details);
  }

  function radarFrequencies(band, states, channels) {
    const { centers, total, check_duration: duration } = band.dfs;
    if (!Array.isArray(centers) || centers.length !== total || total > 4096) return;
    let previous = 0, count = 0, low = Infinity, high = 0;
    const counts = [0, 0, 0];
    for (const entry of centers) {
      if (!Array.isArray(entry) || entry.length !== 3) return;
      const [khz, state, ms] = entry;
      if (!boundedInt(khz, band.low_khz, band.high_khz) || khz <= previous ||
          (channels && !channels.checks.has(khz))) return;
      previous = khz;
      if (state !== null) {
        if (!boundedInt(state, 0, 2)) return;
        counts[state]++;
      }
      if (ms !== null) {
        if (!boundedInt(ms, 1, 0xffffffff)) return;
        count++;
        low = Math.min(low, ms);
        high = Math.max(high, ms);
      }
    }
    if (states.some(([, n], i) => n !== counts[i])) return;
    if (count ? duration?.count !== count || duration.low_ms !== low || duration.high_ms !== high
      : duration !== undefined) return;
    return centers;
  }

  function radarElapsed(centers, times) {
    if (!Array.isArray(times) || !times.length || times.length > centers.length) return;
    const elapsed = new Map();
    let index = 0;
    for (const entry of times) {
      if (!Array.isArray(entry) || entry.length !== 3) return;
      const [khz, state, ms] = entry;
      if (!Number.isInteger(khz) || !boundedInt(state, 0, 2) || !boundedInt(ms, 0, 0xffffffff)) return;
      while (index < centers.length && centers[index][0] < khz) index++;
      if (centers[index]?.[0] !== khz || centers[index][1] !== state) return;
      elapsed.set(khz, ms);
      index++;
    }
    return elapsed;
  }

  function appendRadarChecks(item, fmt, band, channels) {
    const { dfs, reported, disabled, radar_required: radar } = band;
    if (!dfs || (channels && dfs.total !== channels.checks.size) || !boundedInt(radar, 1, reported) ||
        !boundedInt(dfs.total, Math.max(1, radar - disabled), Math.min(radar, reported - disabled))) return;
    const list = element('dl', '');
    list.className = 'radar-checks';
    const states = [['Check required', dfs.needs_check], ['Unavailable', dfs.unavailable],
      ['Check passed', dfs.checked]];
    if (states.every(([, n]) => boundedInt(n, 0, dfs.total))) {
      const known = states.reduce((sum, [, n]) => sum + n, 0);
      if (known > 0 && known <= dfs.total) {
        for (const [label, count] of [...states, ['Status unknown', dfs.total - known]]) {
          if (count) list.append(driverMetric(label, fmt.num(count)));
        }
      }
    }
    const { count, low_ms: low, high_ms: high } = dfs.check_duration ?? {};
    if (boundedInt(count, 1, dfs.total) && boundedInt(low, 1, 0xffffffff) &&
        boundedInt(high, low, 0xffffffff) && (count > 1 || low === high)) {
      const duration = wifiDuration(fmt, low) + (low === high ? '' : ' to ' + wifiDuration(fmt, high));
      list.append(driverMetric('Check duration', duration,
        fmt.num(count) + ' of ' + fmt.num(dfs.total) + (dfs.total === 1 ? ' frequency' : ' frequencies')));
    }
    if (list.childElementCount) {
      item.append(element('h5', 'Radar checks (DFS)'),
        element('small', 'Last reported status for frequencies that require a radar check. Disabled frequencies are excluded.'), list);
      if (channels === null) return;
      const centers = radarFrequencies(band, states, channels);
      if (!centers) return;
      const elapsed = radarElapsed(centers, dfs.state_elapsed_ms);
      const note = elapsed
        ? 'Status includes time in that state at the last report. Check shows the required listening time.'
        : 'Time is how long the radio must listen for radar.';
      frequencyDetails(item, 'radar-frequencies', 'Check times by frequency',
        note, [['Status'], [elapsed ? 'Check' : 'Time']], add => {
          for (const [khz, state, ms] of centers) {
            const row = add(fmt.shortFreq(khz * 1000), [
              state === null ? null : states[state][0],
              ms === null ? null : wifiDuration(fmt, ms),
            ]);
            const age = elapsed?.get(khz);
            if (age !== undefined) {
              const text = age < 60000 ? wifiDuration(fmt, age) : durationText(Math.floor(age / 1000), { fmt });
              row.cells[1].append(' ', element('small', text));
            }
          }
        });
    }
  }

  const narrowWidths = [1, 2, 4, 8, 16];
  const restrictionLabels = new Map(frequencyRestrictions);

  function frequencyRules(band, channels) {
    const groups = band.frequency_rules;
    const total = band.reported - band.disabled;
    if (!Array.isArray(groups) || !boundedInt(total, 1, 4096) || !boundedInt(groups.length, 1, total)) return;
    const rows = new Map();
    const counts = new Map();
    for (const group of groups) {
      const { centers_khz: centers, widths_mhz: widths, restrictions: flags } = group ?? {};
      if (!Array.isArray(centers) || !boundedInt(centers.length, 1, total - rows.size) ||
          !Array.isArray(widths) || widths.length > narrowWidths.length ||
          !Array.isArray(flags) || flags.length > restrictionLabels.size ||
          !(widths.length || flags.length) || new Set(widths).size !== widths.length ||
          new Set(flags).size !== flags.length || flags.some(key => !restrictionLabels.has(key)) ||
          widths.some(w => !narrowWidths.includes(w) || flags.includes('no_' + w + 'mhz'))) return;
      for (const key of [...widths, ...flags]) counts.set(key, (counts.get(key) ?? 0) + centers.length);
      const rules = {
        widths: narrowWidths.filter(w => widths.includes(w)).join(', '),
        restrictions: frequencyRestrictions.filter(([key]) => flags.includes(key)).map(([, label]) => label),
      };
      for (const khz of centers) {
        if (!boundedInt(khz, band.low_khz, band.high_khz) || rows.has(khz) ||
            (channels && !channels.enabled.has(khz))) return;
        rows.set(khz, rules);
      }
    }
    for (const key of [...narrowWidths, ...restrictionLabels.keys()]) {
      const summary = typeof key === 'number' ? band.width_counts_mhz : band.restrictions;
      if (counts.get(key) !== summary?.[key]) return;
    }
    return [...rows].sort(([a], [b]) => a - b);
  }

  function appendRuleTable(item, fmt, rows, type) {
    if (!rows?.some(([, rules]) => rules[type].length)) return;
    const widths = type === 'widths';
    frequencyDetails(item, widths ? 'width-frequencies' : 'restriction-frequencies',
      widths ? 'Widths by frequency' : 'Restrictions by frequency',
      widths ? 'For the width in use, open Wi-Fi channels.'
        : 'Only frequencies with a reported restriction appear here.',
      widths ? [['Widths', 'MHz']] : [['Restrictions']], add => {
        for (const [khz, rules] of rows) {
          if (rules[type].length) add(fmt.shortFreq(khz * 1000), [rules[type]]);
        }
      });
  }

  function appendNarrowWidths(item, fmt, band, rules) {
    const counts = band.width_counts_mhz;
    if (!counts || typeof counts !== 'object' || Array.isArray(counts)) return;
    const total = band.reported - band.disabled;
    const list = element('dl', '');
    list.className = 'narrow-widths';
    for (const width of narrowWidths) {
      const count = counts[width];
      const excluded = band.restrictions?.['no_' + width + 'mhz'] ?? 0;
      if (!boundedInt(excluded, 0, total) || !boundedInt(count, 1, total - excluded)) continue;
      list.append(driverMetric(width + ' MHz', fmt.num(count) + ' of ' + fmt.num(total)));
    }
    if (list.childElementCount) {
      item.append(element('h5', 'Channel widths reported by the driver'),
        element('small', 'Each count is for one width. Disabled frequencies don’t count.'), list);
      appendRuleTable(item, fmt, rules, 'widths');
    }
  }

  function appendRestrictions(item, fmt, band, rules) {
    if (!band.restrictions) return;
    const total = band.reported - band.disabled;
    const list = element('dl', '');
    list.className = 'restrictions';
    for (const [key, label] of frequencyRestrictions) {
      const count = band.restrictions[key];
      if (boundedInt(count, 1, total)) {
        list.append(driverMetric(label, fmt.num(count) + ' of ' + fmt.num(total)));
      }
    }
    if (list.childElementCount) {
      item.append(element('h5', 'Other restrictions'),
        element('small', 'Counts exclude disabled frequencies. A frequency can appear in more than one row.'), list);
      appendRuleTable(item, fmt, rules, 'restrictions');
    }
  }

  function powerColumn(centers, column, limits) {
    if (!limits) return false;
    const [low, high, floor, ceiling] = column === 1
      ? [limits.low_mbm, limits.high_mbm, -10000, 10000]
      : [limits.low_dbm, limits.high_dbm, -128, 127];
    if (!boundedInt(low, floor, ceiling) || !boundedInt(high, low, ceiling)) return false;
    let count = 0, lows = 0, highs = 0, lowAt, highAt;
    for (const entry of centers) {
      const value = entry[column];
      if (value === null) continue;
      if (!boundedInt(value, low, high)) return false;
      count++;
      if (value === low) { lows++; lowAt = entry[0]; }
      if (value === high) { highs++; highAt = entry[0]; }
    }
    const matches = (location, n, khz) => location === undefined || (n === 1
      ? location?.khz === khz && location.count === undefined
      : location?.count === n && location.khz === undefined);
    return count === limits.count && lows > 0 && highs > 0 &&
      matches(limits.lowest, lows, lowAt) && matches(limits.highest, highs, highAt);
  }

  function powerDetails(band, channels) {
    const centers = band.power_centers;
    if (!Array.isArray(centers) || centers.length !== band.reported - band.disabled ||
        !boundedInt(centers.length, 1, 4096)) return;
    let previous = 0;
    for (const entry of centers) {
      if (!Array.isArray(entry) || entry.length !== 3 ||
          !boundedInt(entry[0], band.low_khz, band.high_khz) || entry[0] <= previous ||
          (channels && !channels.enabled.has(entry[0]))) return;
      previous = entry[0];
    }
    const tx = powerColumn(centers, 1, band.tx_limits);
    const psd = powerColumn(centers, 2, band.psd_limits);
    if (tx || psd) return { centers, tx, psd };
  }

  function channelPowerLimits(hardware, observed, now, bands, frequencies) {
    // Only the native reader preserves sub-MHz offsets. The inventory and
    // interface refresh independently, so require a confirmed match.
    if (observed.backend !== 'nl80211' || observed.inventory_matched !== true || !frequencies?.length ||
        !Number.isFinite(hardware?.checked_at) || !Number.isFinite(now) || hardware.checked_at > now) return;
    const centers = frequencies.map(mhz => Math.round(mhz * 1000));
    const matches = new Map();
    for (const band of bands) {
      if (band.phy !== observed.local_phy) continue;
      const candidates = centers.filter(khz => khz >= band.low_khz && khz <= band.high_khz);
      if (!candidates.length) continue;
      const channels = channelIndex(band);
      if (!channels) {
        for (const khz of candidates) matches.set(khz, null);
        continue;
      }
      const details = powerDetails(band, channels);
      const single = band.reported === 1 && band.power_centers === undefined;
      const tx = powerRange(band, false);
      const psd = powerRange(band, true);
      const wanted = new Set(candidates);
      // Both validated lists are in ascending kHz. Only enabled centers
      // occupy a row in the power table, including those with no values.
      let position = 0;
      for (const [khz, disabled] of band.channel_map) {
        const entry = disabled ? undefined : details?.centers[position++];
        if (!wanted.has(khz)) continue;
        if (matches.has(khz) || disabled) {
          matches.set(khz, null);
          continue;
        }
        const power = single ? tx?.low : (tx && details?.tx ? entry[1] : null);
        const density = single ? psd?.low : (psd && details?.psd ? entry[2] : null);
        matches.set(khz, [power ?? null, density ?? null]);
      }
    }
    const rows = centers.map(khz => [khz, ...(matches.get(khz) ?? [null, null])]);
    const tx = rows.some(row => row[1] !== null);
    const psd = rows.some(row => row[2] !== null);
    if (tx || psd) return { centers: rows, tx, psd };
  }

  function powerLimitRows(fmt, [, power, density], suffix = '') {
    const rows = [];
    if (power !== null) rows.push(driverMetric('Transmit' + suffix, fmt.limit(power / 100) + ' dBm'));
    if (density !== null) rows.push(driverMetric('Power spectral density' + suffix, fmt.limit(density) + ' dBm'));
    return rows;
  }

  function powerTable(fmt, { centers, tx, psd }) {
    const headings = [];
    if (tx) headings.push(['Transmit', 'dBm']);
    if (psd) headings.push(['Density', 'dBm']);
    const populate = add => {
      for (const [khz, power, density] of centers) {
        const values = [];
        if (tx) values.push(power === null ? null : fmt.limit(power / 100));
        if (psd) values.push(density === null ? null : fmt.limit(density));
        add(fmt.shortFreq(khz * 1000), values);
      }
    };
    return { headings, populate };
  }

  function appendPowerCenters(item, fmt, details) {
    const { headings, populate } = powerTable(fmt, details);
    frequencyDetails(item, 'power-frequencies', 'Power limits by frequency',
      'The driver reports these limits. Actual output can differ.', headings, populate);
  }

  function powerRange(row, density) {
    const { count, low_mbm, high_mbm, low_dbm, high_dbm, lowest, highest } = (density ? row.psd_limits : row.tx_limits) ?? {};
    const [low, high, floor, ceiling, scale, label] = density
      ? [low_dbm, high_dbm, -128, 127, 1, 'Power spectral density limit']
      : [low_mbm, high_mbm, -10000, 10000, 100, 'Transmit power limit'];
    const total = row.reported - row.disabled;
    if (!boundedInt(count, 1, total) || !boundedInt(low, floor, ceiling) ||
        !boundedInt(high, low, ceiling) || (count === 1 && low !== high)) return null;
    return { count, low, high, scale, label, total, lowest, highest };
  }

  function driverPowerLimit(fmt, row, density, details) {
    const rangeInfo = powerRange(row, density);
    if (!rangeInfo) return null;
    const { count, low, high, scale, label, total, lowest, highest } = rangeInfo;
    const min = fmt.limit(low / scale);
    const range = low === high ? min : min + ' to ' + fmt.limit(high / scale);
    const metric = driverMetric(label, range + ' dBm', `${fmt.num(count)} of ${fmt.num(total)} ${total === 1 ? 'frequency' : 'frequencies'}`);
    // Older reports could include extrema without the complete list.
    const verified = row.channel_map === undefined || (density ? details?.psd : details?.tx);
    if (verified && low !== high && lowest && highest) {
      const endpoint = item => {
        if (item.count === undefined && boundedInt(item.khz, row.low_khz, row.high_khz)) return fmt.mhz(item.khz * 1000);
        if (item.khz === undefined && boundedInt(item.count, 2, count - 1)) return fmt.num(item.count) + ' frequencies';
      };
      const first = endpoint(lowest);
      const last = endpoint(highest);
      if (first && last && (lowest.count ?? 1) + (highest.count ?? 1) <= count &&
          (lowest.khz === undefined || lowest.khz !== highest.khz)) {
        metric.lastElementChild.append(element('small', 'Lowest at ' + first), element('small', 'Highest at ' + last));
      }
    }
    return metric;
  }
  function driverMetric(label, value, coverage) {
    const pair = element('div', '');
    const reading = element('dd', '');
    if (Array.isArray(value)) {
      value.forEach((option, index) => {
        if (index) reading.append(', ');
        reading.append(element('span', option));
      });
    } else reading.textContent = value;
    if (coverage) reading.append(element('small', coverage));
    pair.append(element('dt', label), reading);
    return pair;
  }
  const inventoryCounts = (fmt, row) => `${fmt.num(row.reported)} listed · ${fmt.num(row.disabled)} disabled`;

  // Unmapped centers can share a driver band ID without belonging to one band.
  const singleCenter = row => typeof row.band === 'string' && /^Band [0-9]+$/.test(row.band) &&
    Number.isFinite(row.low_khz) && row.low_khz === row.high_khz;
  const inventoryKey = row => singleCenter(row) ? JSON.stringify([row.band, row.low_khz]) : row.band;
  const inventoryBand = (fmt, row) => singleCenter(row)
    ? row.band + ' · ' + fmt.mhz(row.low_khz * 1000) : row.band;

  // A user can scroll away from a focused report without moving keyboard focus.
  function reportInView(control, table) {
    const rect = control.getBoundingClientRect();
    let top = 0, bottom = control.ownerDocument.documentElement.clientHeight;
    if (control !== table && table?.contains(control)) {
      const start = table.getBoundingClientRect().top + table.clientTop;
      top = Math.max(top, start + table.querySelector('thead').offsetHeight);
      bottom = Math.min(bottom, start + table.clientHeight);
    }
    return Math.max(rect.top, top) < Math.min(rect.bottom, bottom);
  }

  function restoreReportFocus(same, fallback, table, wasVisible) {
    const target = same ?? fallback;
    target.focus({ preventScroll: true });
    if (!same) target.scrollIntoView?.({ block: 'nearest' });
    else if (wasVisible && !reportInView(same, table)) same.scrollIntoView?.({ block: 'center' });
  }

  function streamControlVisible(control, table) {
    const rect = control.getBoundingClientRect();
    const bounds = table.getBoundingClientRect();
    return rect.height > 0 && rect.top >= Math.max(0, bounds.top) &&
      rect.bottom <= Math.min(control.ownerDocument.documentElement.clientHeight, bounds.bottom);
  }

  function uniqueBandKeys(bands) {
    const keys = bands.map(row => boundedInt(row.phy, 0, 0xffffffff) && typeof row.band === 'string'
      ? JSON.stringify([row.phy, inventoryKey(row)]) : null);
    const seen = new Set(), duplicates = new Set();
    for (const key of keys) {
      if (seen.has(key)) duplicates.add(key);
      seen.add(key);
    }
    return keys.map(key => duplicates.has(key) ? null : key);
  }

  function retainBandControls(previous, item) {
    for (const selector of ['.channel-frequencies', '.radar-frequencies', '.power-frequencies', '.width-frequencies', '.restriction-frequencies']) {
      const current = previous.querySelector(selector);
      const next = item.querySelector(selector);
      if (!current || !next) continue;
      next.firstElementChild.replaceWith(current.firstElementChild);
      next.open = current.open;
    }
    const controls = new Map([...previous.querySelectorAll('details[data-streams]')]
      .map(details => [details.dataset.streams, details]));
    for (const next of item.querySelectorAll('details[data-streams]')) {
      const current = controls.get(next.dataset.streams);
      if (!current) continue;
      const table = current.querySelector('table');
      const updated = next.querySelector('table');
      if (!table.isEqualNode(updated)) table.replaceWith(updated);
      next.replaceWith(current);
    }
  }

  function orderRows(list, items, focused) {
    const keep = new Set(items);
    for (const child of [...list.children]) if (!keep.has(child)) child.remove();
    let before = list.firstElementChild;
    for (const item of items) {
      // Move siblings around the focused row. Even a temporary removal by
      // insertBefore in an older browser can interrupt keyboard navigation.
      if (before === item || item === focused) {
        before = item.nextElementSibling;
        continue;
      }
      if (item.parentNode === list && list.moveBefore) list.moveBefore(item, before);
      else list.insertBefore(item, before);
    }
  }

  function inventoryOptions(fmt, rows, selected = '') {
    const names = new Map(rows.map(row => [inventoryKey(row), inventoryBand(fmt, row)]));
    return (names.size > 1 || names.has(selected)) && [...names.values()].every(name => typeof name === 'string' && name.trim())
      ? names : new Map();
  }

  // Keep the count axis fixed across radios, views and filters.
  const inventoryScale = rows => rows.reduce((largest, row) => Math.max(largest, row.reported), 0);
  const frequencyCount = (fmt, count) => fmt.num(count) + (count === 1 ? ' frequency' : ' frequencies');
  const inventoryKeyText = rows => rows.some(row => row.disabled)
    ? 'Striped sections show disabled frequencies. Only the total includes them.'
    : 'None of the frequencies shown are disabled.';
  function inventoryMeters(fmt, rows, max, { filtered = false, single = false } = {}) {
    return rows.map(row => {
      const count = row.reported - row.disabled;
      const radio = `Adapter ${row.phy}`;
      const label = `${inventoryBand(fmt, row)} · ${radio}`;
      const detail = `${fmt.num(count)} of ${fmt.num(row.reported)}`;
      const item = meterRow(single ? 'Not disabled' : filtered ? radio : label, count, max, detail);
      const meter = item.querySelector('meter');
      if (filtered) meter.setAttribute('aria-label', `${label}: ${detail}`);
      const value = frequencyCount(fmt, count) + (single ? ' not disabled' : '');
      meter.setAttribute('aria-valuetext', `${value}, ${inventoryCounts(fmt, row)}`);
      const scale = element('span', '');
      scale.className = 'band-scale';
      scale.style.setProperty('--count-width', (100 * count / max) + '%');
      meter.replaceWith(scale);
      scale.append(meter);
      // The unlisted part of the shared axis stays blank. Other driver
      // restrictions can overlap, so they cannot be stacked here.
      if (row.disabled) {
        const disabled = element('i', '');
        disabled.setAttribute('aria-hidden', 'true');
        disabled.style.width = (100 * row.disabled / max) + '%';
        scale.append(disabled);
      }
      return item;
    });
  }
  const channelName = (fmt, row) => row.band + ' · ' +
    (row.channel == null ? fmt.fine(row.frequency_mhz) + ' MHz' : 'Channel ' + row.channel);
  const channelMeter = (fmt, row, maximum) => meterRow(
    channelName(fmt, row),
    row.count, maximum, `${fmt.num(row.count)} ${row.count === 1 ? 'result' : 'results'}`,
  );
  function wifiBusy(fmt, survey) {
    const rate = survey?.busy_pct;
    if (!Number.isFinite(rate) || rate < 0 || rate > 100) return null;
    const label = rate > 0 && rate < .001 ? '<' + fmt.busy(.001)
      : rate > 99.999 && rate < 100 ? '>' + fmt.busy(99.999)
      : fmt.busy(rate);
    let interval = '';
    if ('active_ms' in survey || 'busy_ms' in survey) {
      const { active_ms: active, busy_ms: busy } = survey;
      if (!boundedInt(active, 1, 0xffffffff) || !boundedInt(busy, 0, active) || 100 * busy / active !== rate) return null;
      interval = wifiDuration(fmt, busy) + ' busy out of ' + wifiDuration(fmt, active);
    }
    const detail = label + '% busy' + (interval ? ' · ' + interval + ' on this channel' : '');
    return { label: label + '%', detail, interval, rate };
  }
  const linkRows = report => report?.state === 'checked' && Array.isArray(report.links) ? report.links.slice(0, 4) : [];
  const partialLinks = report => report.state === 'checked' && report.links?.length === 4 &&
    boundedInt(report.interface_total, 5, 0x7fffffff);

  // Neither source aliases nor radio IDs can contain a slash. An empty
  // source is local, even when a relay happens to be named "local".
  const linkAlias = row => (row.relay ?? '') + '/' + row.id;
  const linkKey = row => linkAlias(row) + (boundedInt(row.link_revision, 1, Number.MAX_SAFE_INTEGER)
    ? '/' + row.link_revision : '');
  function linkLabel(key) {
    const [relay, radio] = key.split('/');
    return radio + ' · ' + (relay ? 'Relay ' + relay : 'Home Assistant');
  }

  const needsLinkChoice = key => key === 'missing' || key === 'changed';
  function linkPicker(fmt, station, choice, previous) {
    const { rows, reports } = station;
    const keys = new Set(rows.map(linkKey));
    const aliases = new Set(rows.map(linkAlias));
    const valid = aliases.size === rows.length && rows.every(row =>
      /^radio-[1-9][0-9]{0,9}$/.test(row.id) &&
      (row.relay === null || /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}$/.test(row.relay)));
    if (!valid || !rows.length || (rows.length === 1 && !choice && !previous)) {
      return { options: [], choice: choice ? 'missing' : '', previous: '', result: '', rows, invalid: !valid };
    }
    // A visible alias with a different revision is a break in continuity,
    // even if the rest of that source's inventory is still rotating.
    const aliasVisible = key => aliases.has(key.split('/', 2).join('/'));
    const rotating = key => !aliasVisible(key) &&
      reports.some(({ relay, report }) => partialLinks(report) && key.startsWith((relay ?? '') + '/'));
    const options = [['', 'All links (' + fmt.num(rows.length) + ')'],
      ...Array.from(keys, key => [key, linkLabel(key)])];
    let result = '';
    if (choice && !keys.has(choice)) {
      if (rotating(choice)) {
        options.push([choice, linkLabel(choice)]);
        result = linkLabel(choice) + ' isn’t in this update. Wait for the next check or choose another link.';
      } else {
        // A deliberate selection is required before showing this number again.
        choice = choice === 'changed' || aliasVisible(choice) ? 'changed' : 'missing';
        options.unshift([choice, 'Choose a link']);
        result = choice === 'changed'
          ? 'A different link may now use this radio number. Choose a link again.'
          : 'That link is no longer available. Choose another link or show all links.';
      }
    } else if (choice) {
      result = rows.length > 1 ? 'Showing 1 of ' + fmt.num(rows.length) + ' links.' : 'Only this link is available.';
    }
    if (!keys.has(previous) && !rotating(previous)) previous = '';
    return { options, choice, previous, result, rows: choice ? rows.filter(row => linkKey(row) === choice) : rows };
  }

  // Browsing from Overview may temporarily displace an explicit choice.
  // Let the picker reconcile both keys against the same inventory.
  class WifiLinkSelection {
    choice = '';
    previous = '';

    choose(key) {
      this.choice = key;
      this.previous = '';
    }

    inspect(row) {
      if (!row || !this.choice) return false;
      const key = linkKey(row);
      if (key === this.choice) return false;
      this.previous = key === this.previous ? '' : this.previous || this.choice;
      this.choice = key;
      return true;
    }

    reconcile(fmt, station) {
      const picker = linkPicker(fmt, station, this.choice, this.previous);
      this.choice = picker.choice;
      this.previous = picker.previous;
      return picker;
    }
  }

  // The signature and renderer consume the same projection. Keep raw
  // reports, unused driver fields and per-traffic-group details out of it.
  function linkTableReading(row) {
    const { id, relay, state } = row;
    const source = { id, relay, state, at: relay && Number.isFinite(row.at) ? row.at : undefined };
    if (state !== 'reported') return source;
    const { signals, totals, change, connected, idle, rates, estimate, beaconTu,
      dtim, weight, options, cached, groups, counters } = row;
    return {
      ...source, signals, totals, change, connected, idle, rates, estimate, beaconTu,
      dtim, weight, options, cached, groups, counters, trafficCount: row.trafficIds.length,
      connected_s: connected ? row.connected_s : undefined,
      inactive_ms: idle ? row.inactive_ms : undefined,
      window_s: change ? row.window_s : undefined,
      reason: totals ? intervalReasons.get(row.interval_reason) : undefined,
    };
  }

  const linkStates = {
    no_metrics: 'No readings in this report.', no_association: 'The driver didn’t report an active Wi-Fi connection.',
    ambiguous: 'The driver couldn’t identify a single link.', unavailable: 'Can’t read this connection.',
  };

  function wifiLinkRow(fmt, row, headers, relayed, fields) {
    const tr = element('tr', '');
    const radio = element('td', row.id);
    if (relayed) {
      radio.prepend(element('strong', row.relay ? 'Relay ' + row.relay : 'Home Assistant'), element('br', ''));
      if (row.relay) {
        const started = element('div', 'Check started ');
        started.className = 'link-checked muted';
        started.append(element('span', fmt.time(row.at)));
        radio.append(started);
      }
    }
    if (row.state !== 'reported') {
      const note = element('td', linkStates[row.state] ?? 'Connection status unknown.');
      note.className = 'muted link-state';
      note.colSpan = 2;
      tr.append(radio, note);
      labelTableRow(tr, headers);
      radio.dataset.label = 'Radio';
      note.headers = 'link-signal link-counters';
      note.dataset.label = 'Connection status';
      return tr;
    }
    if (row.connected) {
      fields.add('connected');
      radio.append(element('div', 'Connected for ' + durationText(row.connected_s, { fmt })));
    }
    if (row.idle) {
      fields.add('idle');
      radio.append(element('div', 'Idle at check: ' + fmt.num(row.inactive_ms) + ' ms'));
    }
    if (row.rates.length || row.estimate) {
      radio.append(rateReadings(fmt, row, fields));
    }
    if (row.beaconTu || row.dtim || row.weight || row.options.length) {
      const { list, field } = measurementList('link-readings');
      for (const [label, value] of stationSettings(fmt, row, true)) {
        fields.add(label);
        field(label, value);
      }
      radio.append(list);
    }
    const { signals, totals, change } = row;
    const signal = element('td', signals.length || row.cached ? '' : 'Not reported');
    if (signals.length) {
      tr.dataset.linkSignal = '';
      const { list, field } = measurementList('link-readings');
      fields.add('signal');
      for (const [name, level, kind] of signals) {
        fields.add(kind);
        field(name, fmt.dbm(level));
      }
      signal.append(list);
    }
    if (row.cached) {
      const { list, field } = measurementList('link-readings');
      fields.add('cached');
      if (row.cached.levels.length) fields.add('chain');
      if (row.cached.score !== undefined) fields.add('score');
      for (const [label, value] of savedReadings(fmt, row.cached)) field(label, value);
      signal.append(element('strong', 'Saved access point'), list);
    }
    const { airtime, receive, beacons, traffic, packets } = row.groups;
    const counters = element('td', row.counters || row.trafficCount ? '' : 'Not reported');
    if (totals) {
      fields.add('counts');
      const { list, field } = measurementList('link-counts');
      if (change) {
        fields.add('change');
        const span = fmt.duration(row.window_s);
        field((span === fmt.duration(40) ? 'Under ' : 'Over ') + span, describeTransmits(fmt, change));
      }
      field('Driver totals', describeTransmits(fmt, totals));
      counters.append(list);
    }
    for (const [group, title] of [[traffic, 'Bytes'], [packets, 'Packets'], [receive, 'Receive counts'], [beacons, 'Wi-Fi beacons']]) {
      if (!group) continue;
      group.values.forEach(item => fields.add(item.key));
      counters.append(linkCountTable(fmt, group, title));
    }
    if (airtime) {
      fields.add('airtime');
      if (airtime.values.some(item => item.delta === 0)) fields.add('unchanged');
      counters.append(linkAirtime(fmt, airtime));
    }
    if (row.trafficCount) {
      const count = row.trafficCount;
      counters.append(element('div', count === 1 ? '1 traffic group' : fmt.num(count) + ' traffic groups'));
    }
    const optional = Object.values(row.groups);
    if (optional.some(group => group?.compared)) fields.add('change');
    const reasons = new Set([totals && row.reason, ...optional.map(group => group?.reason)]);
    for (const reason of reasons) {
      if (reason) counters.append(Object.assign(element('div', reason), { className: 'muted' }));
    }
    tr.append(radio, signal, counters);
    labelTableRow(tr, headers);
    if (!hasBitrate(row)) radio.dataset.label = row.estimate ? 'Radio and estimate' : row.rates.length ? 'Radio and format' : 'Radio';
    return tr;
  }

  function wifiLinkGuide(guide, fields) {
    const { list, field } = measurementList('link-terms');
    if (fields.has('signal')) field('Signal strength', 'On the same radio, −60 dBm is stronger than −80 dBm. The driver doesn’t say when it measured the signal.');
    if (fields.has('rates')) field('Link rates', 'Receive shows the rate of the last data frame from your access point. Transmit shows the rate your adapter reports for sending data. Both can be older than the last check. These readings don’t measure internet speed.');
    if (fields.has('formatOnly')) field('Missing rate', 'When you see a format alone, the adapter didn’t give a link rate for that direction.');
    if (fields.has('estimate')) field('Estimated throughput', 'How much data your adapter expects it can send to the access point each second, including Wi-Fi headers. No speed test runs.');
    if (fields.has('coding')) field('Radio format and MCS', 'The letters identify the Wi-Fi format. The modulation and coding scheme (MCS) tells you how the radio encodes data. Compare indices only within the same format.');
    if (fields.has('streams')) field('Streams', 'How many data streams the radio used in that direction. Your adapter may support more.');
    if (fields.has('width')) field('Reported width', 'The bandwidth for this direction can be narrower than the channel.');
    if (fields.has('tones')) field('Tones', 'A tone is a narrow slice of a Wi-Fi channel. The radio gets a group of tones called a resource unit. A plus sign joins groups used together. For example, 52 + 26 means two groups.');
    if (fields.has('guard')) field('Guard interval', 'The radio adds a little extra time to each symbol to help the receiver handle echoes. Some adapters only tell you when the interval is short.');
    if (fields.has('beacon')) field('Beacon average', 'The average strength of announcements from your Wi-Fi access point.');
    if (fields.has('ack')) field('ACK', 'The strength of the reply confirming your data arrived.');
    if (fields.has('cached')) field('Saved access point', 'Entry age shows how old the saved record was at the check. The adapter can update it without replacing the signal.');
    if (fields.has('score')) field('Adapter score', 'This adapter reports signal on a scale from 0 to 100. Other adapters can use different scales.');
    if (fields.has('chain')) field('Chain', 'Each number identifies a separate receive path on this adapter.');
    if (fields.has('received')) field('Beacons received', 'Your access point sends regular announcements. Power saving can filter some of them before the driver counts them.');
    if (fields.has('loss_events')) field('Beacon loss events', 'The adapter stopped hearing announcements from the access point. One event can cover several missed beacons. The connection may have stayed up.');
    const shortBytes = fields.has('rx_bytes32') || fields.has('tx_bytes32');
    if (shortBytes || fields.has('rx_bytes') || fields.has('tx_bytes')) {
      field('Bytes', 'Data sent over this Wi-Fi connection includes Wi-Fi headers and can include local traffic.' +
        (shortBytes ? ' A 32-bit counter can wrap between checks, so only its total is shown.' : ''));
    }
    if (fields.has('rx_packets') || fields.has('tx_packets')) field('Packets', 'These counts include Wi-Fi management messages. A packet can span several frames, so dividing retries by packets won’t give a loss rate.');
    if (fields.has('frames')) field('Frames', 'Wi-Fi frames received from your access point. One transfer can use many frames.');
    if (fields.has('fcs_errors')) field('FCS errors', 'Frames that failed an integrity check. If the sender’s address was damaged, the adapter may have missed the error.');
    if (fields.has('drops')) field('Drops', 'The adapter discarded these packets without giving a reason. This count can overlap with other errors.');
    if (fields.has('airtime')) field('Link airtime', 'Time spent receiving from or sending to your access point. Other devices can use the channel too.' +
      (fields.has('unchanged') ? ' A zero means the counter didn’t advance. Some drivers leave it at zero even during traffic.' : ''));
    if (fields.has('connected')) field('Connected for', 'How long the adapter had been connected to this access point at the last check. Some drivers leave out time spent asleep.');
    if (fields.has('idle')) field('Idle time', 'Milliseconds since the radio last sent or received data.');
    if (fields.has('Beacon interval')) field('Beacon interval', 'How far apart the access point schedules its beacons. One Wi-Fi time unit (TU) is 1.024 ms.');
    if (fields.has('Airtime weight')) field('Airtime weight', 'How much priority the adapter gives this link when scheduling traffic. A higher weight can give it more airtime when links compete on the same adapter.');
    if (fields.has('CTS protection')) field('CTS protection', 'A clear-to-send message can ask other Wi-Fi devices to wait during a transmission.');
    if (fields.has('Short preamble')) field('Short preamble', 'Some Wi-Fi frames can start with a shorter signal to help the receiver get in sync.');
    if (fields.has('Short slot time')) field('Short slot time', 'Devices can count down in shorter steps while waiting for a turn to send.');
    if (fields.has('DTIM period')) field('DTIM period', 'How often a beacon announces queued broadcasts and multicast traffic. Each device can follow its own wake schedule.');
    if (fields.has('change')) field('Time between checks', 'We compare each counter only if the connection and channel stayed the same and both checks included it.');
    if (fields.has('counts')) {
      field('Retries and failures', 'A retry is another attempt to send data. A failure means the radio ran out of retries without a reply.');
      field('Driver totals', 'These totals can reset. The counts don’t measure packet loss or signal power.');
    }
    updateGuide(guide, list);
  }

  class WifiLinkTable {
    #records = new Map();
    #terms;

    constructor(root, fmt) {
      this.fmt = fmt;
      this.body = root.getElementById('wifi-link-rows');
      this.guide = root.getElementById('wifi-link-guide');
      this.note = root.getElementById('wifi-link-note');
    }

    render(picker, detail, relayed, headers) {
      const current = new Map();
      const terms = new Set();
      const labels = Array.from(headers, header => header.textContent);
      const format = this.fmt.short;
      const elements = picker.rows.map(source => {
        const key = linkKey(source);
        const row = linkTableReading(source);
        const signature = picker.invalid ? undefined : JSON.stringify([labels, relayed, row],
          (_, value) => Object.is(value, -0) ? '-0' : value);
        let entry = this.#records.get(key);
        if (picker.invalid || !entry || entry.signature !== signature || entry.format !== format) {
          const fields = new Set();
          const tr = wifiLinkRow(this.fmt, row, headers, relayed, fields);
          entry = { tr, fields, signature, format };
        }
        // Never keep a disconnected row or carry an ambiguous alias forward.
        if (!picker.invalid) current.set(key, entry);
        for (const field of entry.fields) terms.add(field);
        entry.tr.toggleAttribute('data-link-detail', source === detail);
        return entry.tr;
      });
      this.#records = current;
      orderRows(this.body, elements);
      if (this.#terms?.size === terms.size && [...terms].every(field => this.#terms.has(field))) return;
      this.#terms = terms;
      this.note.hidden = !terms.has('signal');
      wifiLinkGuide(this.guide, terms);
    }
  }

  function canHoldLink(station, row) {
    return row?.state === 'reported' && Number.isFinite(row.at) && Math.abs(row.at) <= 8640000000000 &&
      station.reports.some(({ relay, report }) => row.relay === relay && partialLinks(report));
  }

  // Keep only one validated reading in this panel. The nested measurements
  // are freshly projected by stationModel, apart from the raw tone arrays.
  function heldLinkReading(row) {
    const { id, relay, at, link_revision, signals, rates, estimate, connected, connected_s,
      idle, inactive_ms, beaconTu, dtim, weight, options, cached, elapsed, change, groups } = row;
    return {
      id, relay, at, state: 'reported', signals, estimate, connected, idle, beaconTu, dtim, weight, options, cached, elapsed, change, groups,
      link_revision: boundedInt(link_revision, 1, Number.MAX_SAFE_INTEGER) ? link_revision : undefined,
      connected_s: connected ? connected_s : undefined, inactive_ms: idle ? inactive_ms : undefined,
      rates: rates.map(rate => ({ ...rate, tones: rate.tones?.slice() })),
    };
  }

  // Keep the choices and the optional held reading together. A DOM event
  // is a request to change them, never the record of an earlier choice.
  class WifiLinkComparison {
    held;
    showRadio = false;
    #gaps = [];

    static open(station, choice) {
      const available = station.rows.filter(row => row.state === 'reported');
      const first = available.find(row => linkKey(row) === choice)
        ?? available.find(row => canHoldLink(station, row)) ?? available[0];
      if (!first) return;
      return new WifiLinkComparison(first, available.find(row => row !== first));
    }

    constructor(first, second) {
      this.keys = [linkKey(first), second ? linkKey(second) : ''];
    }

    hold(station, checked) {
      const row = station.rows.find(item => linkKey(item) === this.keys[0]);
      this.held = checked && canHoldLink(station, row) ? heldLinkReading(row) : undefined;
    }

    pause() {
      this.#gaps = [...this.keys];
    }

    reconcile(fmt, station, available) {
      const sides = this.keys.map((key, index) => {
        if (!key) return {
          choice: '', rows: [], options: [['', 'Choose a link'], ...available.map(row => [linkKey(row), linkLabel(linkKey(row))])],
        };
        const side = linkPicker(fmt, station, key, '');
        const row = side.rows[0];
        // A radio number alone can be reused. Let a held sample span a
        // rotation, but don't join a returning number to the old comparison
        // without either a matching revision or an explicit selection.
        if (this.#gaps[index] === key && row?.state === 'reported' && key === linkAlias(row)) {
          return linkPicker(fmt, station, 'changed', '');
        }
        return side;
      });
      this.#gaps = sides.map(side => side.rows[0]?.state === 'reported' ? '' : side.choice);
      this.keys = sides.map(side => side.choice);
      // A rotating inventory can omit A. A new revision, complete removal
      // or explicit loss of the connection ends the hold.
      const latest = sides[0].rows[0];
      if (this.held && (this.keys[0] !== linkKey(this.held) || (latest && latest.state !== 'reported'))) {
        this.held = undefined;
      }
      return sides;
    }
  }

  function stationReports(data) {
    const reports = data.wifi_link ? [{ report: data.wifi_link, relay: null, at: data.wifi_link.checked_at }] : [];
    for (const source of data.wifi_sources.slice(0, 9)) {
      if (source.station && source.state !== 'stale' && source.id) {
        reports.push({ report: source.station, relay: source.id, at: source.measured_at });
      }
    }
    return reports;
  }
  function linkSignals(row) {
    if (row?.state !== 'reported') return [];
    const readings = [];
    const add = (name, value, kind = 'packet') => {
      if (boundedInt(value, -128, 127)) readings.push([name, value, kind]);
    };
    add('Last packet', row.signal_dbm);
    add('Average', row.signal_avg_dbm);
    add('Beacon average', row.beacon_avg_dbm, 'beacon');
    add('Last ACK', row.ack_dbm, 'ack');
    add('Average ACK', row.ack_avg_dbm, 'ack');
    if (!Array.isArray(row.chains) || row.chains.length > 4) return readings;
    const chains = new Map();
    for (const chain of row.chains) {
      if (!boundedInt(chain?.index, 0, 3) || chains.has(chain.index)) return readings;
      chains.set(chain.index, chain);
    }
    for (const [index, chain] of [...chains].sort(([a], [b]) => a - b)) {
      add('Chain ' + index + ' latest', chain.signal_dbm, 'chain');
      add('Chain ' + index + ' average', chain.signal_avg_dbm, 'chain');
    }
    return readings;
  }

  // A cache entry can be updated without replacing its signal. Never use
  // its age as a packet timestamp or an adapter score as a dBm reading.
  function cachedAccessPoint(raw) {
    if (!boundedInt(raw?.age_ms, 0, 120000) ||
        Object.keys(raw).some(key => !['age_ms', 'signal_mbm', 'score', 'chains'].includes(key))) return;
    const { age_ms: age, signal_mbm: power, score, chains = [] } = raw;
    if ((power !== undefined && !boundedInt(power, -12700, -1)) ||
        (score !== undefined && !boundedInt(score, 0, 100)) ||
        (power !== undefined && score !== undefined) ||
        !Array.isArray(chains) || chains.length > 4 || (raw.chains !== undefined && !chains.length)) return;
    const levels = new Map();
    for (const chain of chains) {
      if (!boundedInt(chain?.index, 0, 3) || levels.has(chain.index) ||
          !boundedInt(chain.signal_dbm, -128, 127) || Object.keys(chain).length !== 2) return;
      levels.set(chain.index, chain.signal_dbm);
    }
    if (power === undefined && score === undefined && !levels.size) return;
    return { age, power, score, levels: [...levels].sort(([a], [b]) => a - b) };
  }

  function savedReadings(fmt, { age, power, score, levels }) {
    const values = [['Entry age', age < 1000 ? fmt.num(age) + ' ms' : fmt.fine(age / 1000) + ' s']];
    if (power !== undefined) values.push(['Signal', fmt.limit(power / 100) + ' dBm']);
    if (score !== undefined) values.push(['Adapter score', fmt.num(score) + ' / 100']);
    for (const [index, level] of levels) values.push(['Chain ' + index, fmt.dbm(level)]);
    return values;
  }

  function transmitCounts(retries, failures) {
    const counts = {};
    if (boundedInt(retries, 0, 0xffffffff)) counts.retries = retries;
    if (boundedInt(failures, 0, 0xffffffff)) counts.failures = failures;
    return counts.retries !== undefined || counts.failures !== undefined ? counts : null;
  }

  function describeTransmits(fmt, { retries, failures }) {
    const parts = [];
    if (retries !== undefined) parts.push(fmt.num(retries) + (retries === 1 ? ' retry' : ' retries'));
    if (failures !== undefined) parts.push(fmt.num(failures) + (failures === 1 ? ' failure' : ' failures'));
    return parts.join(' · ');
  }

  function transmitInterval(row) {
    // Match the local and relay station contract (LINK_STALE_S).
    if (row.interval_reason != null || !Number.isFinite(row.window_s) || row.window_s <= 0 || row.window_s >= 40) return null;
    for (const [delta, total] of [[row.retry_delta, row.tx_retries], [row.failed_delta, row.tx_failed]]) {
      if (delta != null && (!boundedInt(total, 0, 0xffffffff) || !boundedInt(delta, 0, total))) return null;
    }
    return transmitCounts(row.retry_delta, row.failed_delta);
  }

  const receiveFields = [
    ['Frames', 'frames', 'frames_delta', 0xffffffff],
    ['FCS errors', 'fcs_errors', 'fcs_errors_delta', 0xffffffff],
    ['Drops', 'drops', 'drops_delta', Number.MAX_SAFE_INTEGER],
  ];
  const beaconFields = [
    ['Received', 'received', 'received_delta', Number.MAX_SAFE_INTEGER],
    ['Loss events', 'loss_events', 'loss_events_delta', 0xffffffff],
  ];
  const packetFields = [
    ['Received', 'rx_packets', 'rx_delta_packets', 0xffffffff],
    ['Sent', 'tx_packets', 'tx_delta_packets', 0xffffffff],
  ];
  const trafficFields = [
    ['Received', 'rx_bytes', 'rx_delta_bytes', Number.MAX_SAFE_INTEGER],
    ['Received', 'rx_bytes32', null, 0xffffffff],
    ['Sent', 'tx_bytes', 'tx_delta_bytes', Number.MAX_SAFE_INTEGER],
    ['Sent', 'tx_bytes32', null, 0xffffffff],
  ];
  const airtimeFields = [
    ['Received', 'rx_us', 'rx_delta_us', Number.MAX_SAFE_INTEGER],
    ['Sent', 'tx_us', 'tx_delta_us', Number.MAX_SAFE_INTEGER],
  ];

  function linkCounters(row, data, fields, reasons) {
    if (row.state !== 'reported' || !data || typeof data !== 'object') return;
    const interrupted = ['gap', 'changed', 'unknown_identity'];
    if (row.window_s != null && (interrupted.includes(data.interval_reason) ||
        (data.window_s !== undefined && data.window_s !== row.window_s))) return;
    if (data.window_s !== undefined && interrupted.includes(row.interval_reason)) return;
    const values = [];
    for (const [label, key, deltaKey, maximum] of fields) {
      const total = data[key], delta = deltaKey ? data[deltaKey] : undefined;
      if (total === undefined && delta === undefined) continue;
      if (!boundedInt(total, 0, maximum) || (delta !== undefined && !boundedInt(delta, 0, total))) return;
      values.push({ label, key, total, delta });
    }
    if (!values.length) return;
    if (fields === trafficFields) {
      if (['rx', 'tx'].some(dir => data[dir + '_bytes'] !== undefined && data[dir + '_bytes32'] !== undefined)) return;
      const shortOnly = values.every(value => value.key.endsWith('32'));
      if (shortOnly !== (data.interval_reason === 'totals_only')) return;
      if (shortOnly) return data.window_s === undefined ? { values, compared: false } : undefined;
    }
    const reason = reasons.get(data.interval_reason);
    const compared = values.some(value => value.delta !== undefined);
    if (compared) {
      if (data.interval_reason !== undefined || !Number.isFinite(data.window_s) ||
          data.window_s <= 0 || data.window_s >= 40) return;
    } else if (data.window_s !== undefined || !reason) return;
    return { values, reason, compared, window: data.window_s, interrupted: interrupted.includes(data.interval_reason) };
  }

  function linkGroups(row, reasons) {
    const airtime = linkCounters(row, row.airtime, airtimeFields, reasons);
    const receive = linkCounters(row, row.receive, receiveFields, reasons);
    const beacons = linkCounters(row, row.beacons, beaconFields, reasons);
    const traffic = linkCounters(row, row.traffic, trafficFields, reasons);
    const packets = linkCounters(row, row.packets, packetFields, reasons);
    const groups = [airtime, receive, beacons, traffic, packets].filter(Boolean);
    const windows = new Set(groups.filter(group => group.compared).map(group => group.window));
    // With no transmit interval, the optional groups must still agree.
    if (windows.size > 1 || (windows.size && groups.some(group => group.interrupted))) return {};
    return { airtime, receive, beacons, traffic, packets };
  }

  const intervalReasons = new Map([
    ['baseline', 'The next check can show what changed.'],
    ['unknown_identity', 'The driver couldn’t confirm the connection or channel.'],
    ['gap', 'The previous check was too long ago to compare.'],
    ['changed', 'The connection or channel changed between checks.'],
    ['reset', 'A counter restarted or rolled over. Waiting for the next check.'],
  ]);

  const rateWidths = new Set([1, 2, 4, 5, 8, 10, 16, 40, 80, 160, 320]);
  const rateModes = new Map([
    ['ht', [31, [40]]], ['vht', [11, [40, 80, 160]]], ['he', [13, [40, 80, 160]]],
    ['eht', [15, [40, 80, 160, 320]]], ['uhr', [15, [40, 80, 160, 320]]], ['s1g', [10, [1, 2, 4, 8, 16]]],
  ]);
  function rateDirections(data) {
    return data && typeof data === 'object' && !Array.isArray(data) &&
      Object.keys(data).every(key => key === 'rx' || key === 'tx') ? data : {};
  }

  function hasBitrate(row) {
    return row.rates.some(rate => rate.mbps !== undefined);
  }

  const heTones = new Set(['26', '52', '106', '242', '484', '996', '996+996']);
  const ehtTones = new Set([...heTones, '52+26', '106+26', '484+242', '996+484', '996+484+242',
    '996+996+484', '996+996+996', '996+996+996+484', '996+996+996+996']);

  function linkModulation(data, mode, mcs, width) {
    if (!mode || !data || typeof data !== 'object' || Array.isArray(data) ||
        Object.keys(data).some(key => !['short_gi', 'guard_ns', 'ru_tones'].includes(key))) return {};
    const { short_gi: short, guard_ns: guard, ru_tones: tones } = data;
    const modern = ['he', 'eht', 'uhr'].includes(mode);
    if (short !== undefined && (short !== true || modern)) return {};
    if (guard !== undefined && (!modern || ![800, 1600, 3200].includes(guard))) return {};
    if (tones !== undefined) {
      if (!modern || width !== undefined || !Array.isArray(tones) || !boundedInt(tones.length, 1, 4) ||
          !tones.every(Number.isInteger) || !(mode === 'he' ? heTones : ehtTones).has(tones.join('+'))) return {};
      if (mcs === 14 && (tones.length === 3 || !tones.every(t => t === 996))) return {};
    }
    return { short, guard, tones };
  }

  function linkRates(row) {
    if (row.state !== 'reported') return [];
    const numeric = rateDirections(row.rates);
    const coding = rateDirections(row.coding);
    const modulation = rateDirections(row.modulation);
    const rates = [];
    for (const [direction, name] of [['rx', 'Receive'], ['tx', 'Transmit']]) {
      const formatOnly = Object.hasOwn(coding, direction);
      if (formatOnly === Object.hasOwn(numeric, direction)) continue;
      const rate = (formatOnly ? coding : numeric)[direction];
      if (!rate || typeof rate !== 'object' || Array.isArray(rate) ||
          Object.keys(rate).some(key => !['rate_100kbps', 'width_mhz', 'mode', 'mcs', 'streams'].includes(key))) continue;
      if (formatOnly ? Object.hasOwn(rate, 'rate_100kbps') : !boundedInt(rate.rate_100kbps, 1, 0xffffffff)) continue;
      const { mode, mcs, streams, width_mhz: width } = rate;
      if (width !== undefined && !rateWidths.has(width)) continue;
      if (formatOnly || mode !== undefined || mcs !== undefined || streams !== undefined) {
        const extra = mode === 'uhr' && [17, 19, 20, 23].includes(mcs);
        if (!rateModes.has(mode)) continue;
        const [maxMcs, widths] = rateModes.get(mode);
        if (!extra && !boundedInt(mcs, 0, formatOnly && mode === 'ht' ? 76 : maxMcs)) continue;
        if (mode === 'ht' && mcs === 32 && width !== 40) continue;
        if (width !== undefined && (!widths.includes(width) || (mode === 's1g' && mcs === 10 && width !== 1) ||
            (mcs === 14 && width === 40 && ['eht', 'uhr'].includes(mode)))) continue;
        if (streams !== undefined && (mode === 'ht' || !boundedInt(streams, 1, mode === 's1g' ? 4 : 8))) continue;
      }
      const label = formatOnly ? name : name + ' rate';
      rates.push({ name, label, mbps: formatOnly ? undefined : rate.rate_100kbps / 10, width, mode, mcs, streams,
        ...linkModulation(modulation[direction], mode, mcs, width) });
    }
    return rates;
  }

  function toneGroups(fmt, tones) {
    const repeats = tones.filter(count => count === 996).length;
    const groups = tones.map(count => fmt.num(count));
    if (repeats > 1) groups.splice(0, repeats, fmt.num(repeats) + ' × ' + fmt.num(996));
    return groups.join(' + ');
  }

  function rateReadings(fmt, {rates, estimate}, fields) {
    const { list, field } = measurementList('link-readings link-rates');
    for (const { label, mbps, width, mode, mcs, streams, short, guard, tones } of rates) {
      const format = mode && mode.toUpperCase() + ' · MCS ' + fmt.num(mcs);
      const reading = field(label, mbps === undefined ? format : fmt.num(mbps) + ' Mbit/s');
      if (mbps === undefined) reading.firstElementChild.setAttribute('aria-label', label + ' format');
      if (!fields) continue;
      fields.add(mbps === undefined ? 'formatOnly' : 'rates');
      const note = element('dd', '');
      note.className = 'muted rate-note';
      const add = text => {
        if (note.childElementCount) note.append(' ');
        note.append(element('span', text));
      };
      if (format) {
        if (mbps !== undefined) add(format);
        fields.add('coding');
      }
      const parts = [];
      if (streams) {
        parts.push(fmt.num(streams) + (streams === 1 ? ' stream' : ' streams'));
        fields.add('streams');
      }
      if (width) {
        parts.push(fmt.num(width) + ' MHz');
        fields.add('width');
      }
      if (parts.length) add(parts.join(' · '));
      if (tones) {
        add(toneGroups(fmt, tones) + ' tones');
        fields.add('tones');
      }
      if (short || guard) {
        add(short ? 'Short guard' : 'Guard ' + fmt.num(guard / 1000) + ' µs');
        fields.add('guard');
      }
      if (note.childElementCount) reading.append(note);
    }
    if (estimate) {
      field('Estimated throughput', linkEstimate(fmt, estimate));
      fields?.add('estimate');
    }
    return list;
  }

  const tidCounts = ['rx_msdu', 'tx_msdu', 'retries', 'failed'];
  function trafficById(raw) {
    if (!Array.isArray(raw) || !raw.length || raw.length > 17) return [];
    // IDs 0–15 and the non-QoS slot form a bounded, naturally ordered index.
    // Validate even while collapsed, without sorting or filling absent counts.
    const groups = [];
    for (const item of raw) {
      const tid = item?.tid;
      if (!boundedInt(tid, 0, 16) || groups[tid] || !Object.hasOwn(item, 'tid')) return [];
      const keys = Object.keys(item);
      if (keys.length < 2 || keys.length > tidCounts.length + 1) return [];
      const group = { tid };
      for (const key of keys) {
        if (key === 'tid') continue;
        const count = item[key];
        if (!tidCounts.includes(key) || !boundedInt(count, 0, Number.MAX_SAFE_INTEGER)) return [];
        group[key] = count;
      }
      groups[tid] = group;
    }
    return groups.filter(Boolean);
  }

  class WifiTraffic {
    #links = [];
    #choice = '';
    #rows = new Map();
    #format;

    constructor(root, fmt, fillSelect, currentReading) {
      const get = id => root.getElementById(id);
      this.fmt = fmt;
      this.fillSelect = fillSelect;
      this.currentReading = currentReading;
      this.details = get('wifi-tids');
      this.select = get('tid-select');
      this.control = get('tid-control');
      this.stamp = get('tid-stamp');
      this.note = get('tid-note');
      this.label = get('tid-link');
      this.time = get('tid-time');
      this.table = get('tid-table');
      this.body = get('tid-rows');
      this.headers = this.table.querySelector('thead tr').cells;
      this.details.addEventListener('toggle', () => this.render());
      this.select.addEventListener('change', () => this.#choose());
      this.table.addEventListener('keydown', event => {
        if (event.target !== this.table || !plainEscape(event) || event.repeat ||
            !this.details.open || this.table.closest('[hidden]')) return;
        event.preventDefault();
        event.stopPropagation();
        this.details.open = false;
        this.render();
        this.details.querySelector('summary').focus();
      });
    }

    update(rows) {
      this.#links = rows.filter(row => row.trafficIds.length)
        .map(row => ({ key: linkKey(row), counts: row.trafficIds, at: row.at }));
      this.details.toggleAttribute('hidden', !this.#links.length);
      // Check continuity even when the reader is on another tab. Never
      // transfer an open report to the last remaining radio on removal.
      if (!this.#links.length || (this.#choice && !this.#links.some(link => link.key === this.#choice))) {
        this.details.open = false;
      }
      this.render();
    }

    #choose() {
      const select = this.select;
      const option = select.selectedOptions[0];
      if (!this.details.open || !this.currentReading(select) || select.disabled ||
          !option || option.disabled || (option.value && !this.#links.some(link => link.key === option.value))) {
        select.value = this.#choice;
        return;
      }
      if (this.#choice === option.value) return;
      this.#resetRows();
      this.#choice = option.value;
      this.render();
    }

    #resetRows() {
      this.#rows.clear();
      this.table.scrollTop = 0;
    }

    render() {
      const open = this.details.open && !this.details.hidden;
      if (open && !this.currentReading(this.details)) return;
      if (!open && !this.#choice && !this.select.options.length) return;
      const links = open ? this.#links : [];
      const multiple = links.length > 1;
      this.control.toggleAttribute('hidden', !multiple);
      if (!multiple) this.#choice = links[0]?.key ?? '';
      const options = multiple ? [['', 'Choose a link'], ...links.map(({ key }) => [key, linkLabel(key)])] : [];
      this.fillSelect(this.select, options, multiple ? this.#choice : '');
      const link = links.find(item => item.key === this.#choice);
      this.table.toggleAttribute('hidden', !link);
      this.stamp.toggleAttribute('hidden', !link);
      this.note.toggleAttribute('hidden', !link);
      const label = link ? linkLabel(link.key) : '';
      const when = link?.key.startsWith('/') ? ' Checked ' : ' Check started ';
      const stamp = Number.isFinite(link?.at) ? when + this.fmt.time(link.at) : '';
      if (this.label.textContent !== label) this.label.textContent = label;
      if (this.time.textContent !== stamp) this.time.textContent = stamp;
      if (!link) {
        this.#resetRows();
        if (this.body.childElementCount) this.body.replaceChildren();
        return;
      }
      const current = new Map();
      const elements = link.counts.map(group => {
        const previous = this.#rows.get(group.tid);
        const tr = this.#row(group, previous);
        current.set(group.tid, { tr, group });
        return tr;
      });
      this.#rows = current;
      this.#format = this.fmt.num;
      orderRows(this.body, elements);
    }

    #row(group, previous) {
      const tr = previous?.tr ?? element('tr', '');
      if (!previous) {
        tr.setAttribute('role', 'row');
        const id = element('th', '');
        id.scope = 'row';
        id.setAttribute('role', 'rowheader');
        tr.append(id);
        for (const header of Array.from(this.headers).slice(1)) {
          const td = element('td', '');
          td.setAttribute('role', 'cell');
          td.dataset.label = header.textContent;
          tr.append(td);
        }
      }
      const reformat = !previous || this.#format !== this.fmt.num;
      if (reformat) tr.cells[0].textContent = group.tid === 16 ? 'Non-QoS' : 'ID ' + this.fmt.num(group.tid);
      tidCounts.forEach((key, index) => {
        const value = group[key];
        if (!reformat && value === previous.group[key]) return;
        const td = tr.cells[index + 1];
        td.textContent = value === undefined ? '—' : this.fmt.num(value);
        td.classList.toggle('muted', value === undefined);
        if (value === undefined) td.setAttribute('aria-label', 'Not reported');
        else td.removeAttribute('aria-label');
      });
      return tr;
    }
  }

  function stationModel(data) {
    const reports = stationReports(data);
    const rows = reports.flatMap(({ report, relay, at }) => linkRows(report)
      .filter(row => row && typeof row === 'object')
      .map(row => {
        const reported = row.state === 'reported';
        const groups = reported ? linkGroups(row, intervalReasons) : {};
        const totals = reported && transmitCounts(row.tx_retries, row.tx_failed);
        const change = totals && transmitInterval(row);
        const idle = reported && boundedInt(row.inactive_ms, 0, 0xffffffff);
        const connected = reported && boundedInt(row.connected_s, 0, 0xffffffff);
        const beaconTu = reported && boundedInt(row.beacon_interval_tu, 1, 65535) ? row.beacon_interval_tu : null;
        const dtim = reported && boundedInt(row.dtim_period, 1, 255) ? row.dtim_period : null;
        const weight = reported && boundedInt(row.airtime_weight, 1, 65535) ? row.airtime_weight : null;
        const options = reported ? stationOptions(row.bss_flags) : [];
        const cached = reported ? cachedAccessPoint(row.cached_ap) : undefined;
        const trafficIds = reported ? trafficById(row.tid_stats) : [];
        const counters = Boolean(totals || Object.values(groups).some(Boolean));
        const elapsed = change ? row.window_s : Object.values(groups).find(group => group?.compared)?.window;
        const estimate = reported && boundedInt(row.expected_kbps, 1, 0xffffffff) ? row.expected_kbps : null;
        return { ...row, relay, at, signals: linkSignals(row), rates: linkRates(row), estimate, groups, totals, change, idle, connected, beaconTu, dtim, weight, options, cached, trafficIds, counters, elapsed };
      }));
    const signal = rows.find(row => row.signals.length);
    // Compare one connection at a time. Radio aliases can repeat across hosts.
    const detail = rows.find(row => row.elapsed)
      ?? rows.find(row => row.counters)
      ?? rows.find(hasBitrate)
      ?? rows.find(row => row.estimate)
      ?? rows.find(row => row.rates.length)
      ?? rows.find(row => row.connected || row.idle)
      ?? rows.find(row => row.beaconTu || row.dtim)
      ?? rows.find(row => row.weight)
      ?? rows.find(row => row.options.length)
      ?? rows.find(row => row.cached)
      ?? rows.find(row => row.trafficIds.length);
    return { reports, rows, signal, detail };
  }

  // Keep the summary short. The link table retains exact byte counts.
  function linkBytes(fmt, bytes) {
    for (const [factor, unit] of [[1e15, 'PB'], [1e12, 'TB'], [1e9, 'GB'], [1e6, 'MB'], [1e3, 'kB']]) {
      if (bytes >= factor) return fmt.limit(bytes / factor) + ' ' + unit;
    }
    return fmt.num(bytes) + ' B';
  }

  function linkTime(fmt, us) {
    return us >= 2 ** 52 ? fmt.num(us) + ' μs'
      : us >= 1000000 ? fmt.fine(us / 1000000) + ' s'
      : us >= 1000 ? fmt.fine(us / 1000) + ' ms' : fmt.num(us) + ' μs';
  }

  function linkAirtime(fmt, counters) {
    const time = us => linkTime(fmt, us);
    const { list, field } = measurementList('link-counts link-airtime');
    if (counters.compared) {
      const span = fmt.duration(counters.window);
      const changes = counters.values.filter(item => item.delta !== undefined);
      field((span === fmt.duration(40) ? 'Airtime under ' : 'Airtime over ') + span,
        changes.map(item => item.label + ' ' + time(item.delta)).join(' · '));
    }
    field('Total airtime', counters.values.map(item => item.label + ' ' + time(item.total)).join(' · '));
    return list;
  }

  const linkCountLabels = {
    rx_bytes: 'Bytes received', tx_bytes: 'Bytes sent',
    rx_bytes32: 'Bytes received (32-bit)', tx_bytes32: 'Bytes sent (32-bit)',
    rx_packets: 'Packets received', tx_packets: 'Packets sent',
    frames: 'Frames received', fcs_errors: 'Failed frame checks', drops: 'Packets dropped',
    received: 'Beacons received', loss_events: 'Beacon loss events',
    rx_us: 'Receive airtime', tx_us: 'Transmit airtime',
  };

  function linkEstimate(fmt, kbps) {
    return kbps < 1000 ? fmt.num(kbps) + ' kbit/s' : fmt.fine(kbps / 1000) + ' Mbit/s';
  }

  const bssOptions = new Map([
    ['cts_protection', 'CTS protection'],
    ['short_preamble', 'Short preamble'],
    ['short_slot_time', 'Short slot time'],
  ]);

  function stationOptions(flags) {
    if (!Array.isArray(flags) || !flags.length || flags.length > bssOptions.size ||
        new Set(flags).size !== flags.length || !flags.every(key => bssOptions.has(key))) return [];
    return [...bssOptions].filter(([key]) => flags.includes(key)).map(([, label]) => label);
  }

  function stationSettings(fmt, { beaconTu, dtim, weight, options }, showUnits = false) {
    const readings = [];
    if (beaconTu) {
      const ms = fmt.fine(beaconTu * 1024 / 1000) + ' ms';
      readings.push(['Beacon interval', showUnits ? ms + ' (' + fmt.num(beaconTu) + ' TU)' : ms]);
    }
    if (dtim) readings.push(['DTIM period', dtim === 1 ? 'Every beacon' : 'Every ' + fmt.num(dtim) + ' beacons']);
    if (weight) readings.push(['Airtime weight', fmt.num(weight)]);
    for (const label of options) readings.push([label, 'On']);
    return readings;
  }

  // Compare only like readings. A driver's running total has no common
  // starting point with another link, so it stays in the detailed list.
  function linkComparison(fmt, rows, expanded, held) {
    const current = new Map(), changes = new Map();
    const saved = [
      ['cachedAge', 'Entry age (s)'], ['cachedDbm', 'Signal (dBm)'], ['cachedScore', 'Score (0–100)'],
      ...[0, 1, 2, 3].map(index => ['cachedChain' + index, 'Chain ' + index + ' (dBm)']),
    ];
    const rates = rows.flatMap(row => row.rates);
    // Keep an MCS-only report visible even with details collapsed. Include
    // the other link's matching format if it supplied both speed and MCS.
    const formats = new Set(rates.filter(rate => rate.mbps === undefined).map(rate => rate.name));
    const columns = rows.map((row, i) => {
      const source = i ? 'Link B' : held ? 'Link A (held)' : 'Link A';
      const column = { source, description: linkLabel(linkKey(row)) };
      for (const [name, level] of row.signals) {
        current.set(name, name);
        column[name] = fmt.dbm(level);
      }
      for (const { name, mbps, mode, mcs, width, streams, tones, short, guard } of row.rates) {
        if (mbps !== undefined) column[name + ' rate'] = fmt.num(mbps) + ' Mbit/s';
        if (mode && (expanded || formats.has(name))) column[name + ' format'] = mode.toUpperCase() + ' · MCS ' + fmt.num(mcs);
        if (!expanded) continue;
        if (width) column[name + ' width'] = fmt.num(width) + ' MHz';
        if (streams) column[name + ' streams'] = fmt.num(streams);
        if (tones) column[name + ' tones'] = toneGroups(fmt, tones);
        if (short || guard) column[name + ' guard interval'] = short ? 'Short' : fmt.num(guard / 1000) + ' µs';
      }
      if (row.estimate) column.estimate = linkEstimate(fmt, row.estimate).replace(' ', ' ');
      if (row.connected) column.connected = durationText(row.connected_s, { fmt });
      if (row.idle) column.idle = fmt.num(row.inactive_ms) + ' ms';
      for (const [label, value] of stationSettings(fmt, row)) column[label] = value;
      if (row.cached) {
        const { age, power, score, levels } = row.cached;
        column.cachedAge = fmt.fine(age / 1000);
        if (power !== undefined) column.cachedDbm = fmt.limit(power / 100);
        if (score !== undefined) column.cachedScore = fmt.num(score);
        for (const [index, level] of levels) column['cachedChain' + index] = fmt.num(level);
      }
      if (row.elapsed) {
        const span = fmt.duration(row.elapsed);
        column.duration = span === fmt.duration(40) ? 'Under ' + span : span;
        for (const group of Object.values(row.groups)) {
          if (!group?.compared) continue;
          for (const { key, delta } of group.values) {
            if (delta === undefined) continue;
            const traffic = group === row.groups.traffic;
            changes.set(key, traffic ? (key === 'rx_bytes' ? 'Data received' : 'Data sent') : linkCountLabels[key]);
            column[key] = traffic ? linkBytes(fmt, delta).replace(' ', ' ')
              : group === row.groups.airtime ? linkTime(fmt, delta) : fmt.num(delta);
          }
        }
        if (row.change?.retries !== undefined) column.retries = fmt.num(row.change.retries);
        if (row.change?.failures !== undefined) column.failures = fmt.num(row.change.failures);
      }
      return column;
    });
    for (const direction of ['Receive', 'Transmit']) {
      for (const metric of ['rate', 'format', 'width', 'streams', 'tones', 'guard interval']) {
        const name = direction + ' ' + metric;
        current.set(name, name);
      }
    }
    current.set('estimate', 'Estimated throughput').set('connected', 'Connected for').set('idle', 'Idle time')
      .set('Beacon interval', 'Beacon interval').set('DTIM period', 'DTIM period')
      .set('Airtime weight', 'Airtime weight');
    for (const label of bssOptions.values()) current.set(label, label);
    const result = document.createDocumentFragment();
    let missing = false;
    for (const [caption, fields] of [
      [held ? 'Readings at each check' : 'Latest readings', current],
      ['Saved access point', saved],
      ['Changes between checks', [['duration', 'Interval'], ...changes, ['retries', 'Retries'], ['failures', 'Failed sends']]],
    ]) {
      const grid = comparisonGrid(columns, fields);
      if (!grid.table.tBodies[0].rows.length) continue;
      grid.table.createCaption().textContent = caption;
      if (fields === saved) grid.table.className = 'saved-levels';
      result.append(grid.table);
      missing ||= grid.missing;
    }
    const notes = [];
    if (!result.childElementCount) notes.push('No readings to compare yet. The link list shows the driver totals.');
    else {
      if (missing) {
        const missingOption = [...bssOptions.values()].some(label => columns[0][label] !== columns[1][label]);
        notes.push(missingOption ? 'A dash means the driver didn’t report a value. The option may still be on.'
          : 'A dash means no reading.');
      }
      if (rows.every(row => row.elapsed) && columns[0].duration !== columns[1].duration) {
        notes.push('One link was checked over a longer interval, so its counts may be higher.');
      }
      if (rows.some(row => row.cached)) notes.push('The signal can be older than the saved entry.');
      else if (rows.some(row => row.signals.length)) notes.push('Signal readings can be older than the checks.');
      if (rows.some(row => row.cached?.score !== undefined)) notes.push('Compare scores only on the same adapter.');
      if (rows.some(row => row.weight)) notes.push('Each adapter uses its own weights to schedule traffic. They don’t show airtime used.');
    }
    if (notes.length) result.append(Object.assign(element('p', notes.join(' ')), { className: 'muted subtle' }));
    const more = rates.some(rate => rate.width || rate.streams || rate.tones || rate.short || rate.guard ||
      (rate.mode && !formats.has(rate.name)));
    return { result, more };
  }

  function linkCountTable(fmt, counters, title) {
    const span = counters.compared ? fmt.duration(counters.window) : '';
    const prefix = span === fmt.duration(40) ? 'Under ' : 'Last ';
    const period = prefix + span;
    // Large totals and short counters need room for the full reading and its units.
    if (counters.values.some(item => fmt.num(item.total).length > 6 || item.key.endsWith('32'))) {
      const group = element('div', '');
      group.className = 'link-receive-wide';
      group.setAttribute('role', 'group');
      group.setAttribute('aria-label', title);
      for (const { key, total, delta } of counters.values) {
        const { list, field } = measurementList('link-totals');
        const label = linkCountLabels[key];
        list.setAttribute('aria-label', label);
        if (counters.compared) field(period, delta === undefined ? 'No comparison' : fmt.num(delta));
        field('Total', fmt.num(total));
        group.append(element('strong', label), ' ', list);
      }
      return group;
    }
    const table = element('table', '');
    table.className = 'link-receive';
    table.createCaption().textContent = title;
    const header = table.createTHead().insertRow();
    const column = title => Object.assign(element('th', title), { scope: 'col' });
    header.append(column('Reading'));
    if (counters.compared) {
      const interval = column(prefix);
      interval.append(element('span', span));
      header.append(interval);
    }
    header.append(column('Total'));
    const body = table.createTBody();
    for (const { label, total, delta } of counters.values) {
      const line = body.insertRow();
      line.append(Object.assign(element('th', label), { scope: 'row' }));
      if (counters.compared) {
        const cell = line.insertCell();
        cell.textContent = fmt.num(delta);
        if (delta === undefined) cell.setAttribute('aria-label', 'No comparison');
      }
      line.insertCell().textContent = fmt.num(total);
    }
    return table;
  }

  const airtimeLabels = new Map([
    ['airtime_ms', [['rx', 'Receiving'], ['tx', 'Transmitting']]],
    ['channel_times_ms', [['bss_rx', 'Received on this network'], ['ext_busy', 'Extension channel busy']]],
    ['channel_scan_ms', [['scan', 'Scan time']]],
  ]);

  function wifiAirtime(survey, backend) {
    if (!survey || typeof survey !== 'object') return null;
    if ('channel_scan_ms' in survey && backend !== 'nl80211') return null;
    if (backend === 'iw' && survey.channel_times_ms?.bss_rx !== undefined) return null;
    const rows = [];
    let active = survey.active_ms;
    for (const [group, labels] of airtimeLabels) {
      if (!(group in survey)) continue;
      const times = survey[group];
      if (!boundedInt(times?.active, 1, 0xffffffff) ||
          (active !== undefined && active !== times.active) ||
          Object.keys(times).some(key => key !== 'active' && !labels.some(([name]) => name === key))) return null;
      active = times.active;
      const start = rows.length;
      for (const [key, label] of labels) {
        if (!(key in times)) continue;
        if (!boundedInt(times[key], 0, active)) return null;
        rows.push({ label, value: times[key] });
      }
      if (rows.length === start) return null;
    }
    return rows.length ? { rows, active, hasScanTime: survey.channel_scan_ms?.scan > 0 } : null;
  }
  function linkValues(rows, format) {
    const values = new Map();
    if (!Array.isArray(rows) || !rows.length || rows.length > 15) return values;
    for (const row of rows) {
      if (!row || typeof row !== 'object') return new Map();
      const linked = Object.hasOwn(row, 'link');
      if (linked ? !boundedInt(row.link, 0, 14) : rows.length !== 1) return new Map();
      const value = format(row);
      if (!value || values.has(row.link)) return new Map();
      values.set(row.link, value);
    }
    return values;
  }

  function channelRanges(fmt, frequency, width, values) {
    const split = width === '80+80';
    const span = split ? 80 : width;
    if (![40, 80, 160, 320].includes(span) || !Array.isArray(values) ||
        values.length !== (split ? 2 : 1)) return [];
    const edge = span / 2 - 10;
    if (!values.every(center => boundedInt(center, 100 + edge, 100000 - edge)) ||
        !boundedInt((frequency - values[0] + edge) / 20, 0, span / 20 - 1) ||
        (split && Math.abs(values[0] - values[1]) <= 80)) return [];
    return values.map(center =>
      ['', fmt.num(center - span / 2) + '–' + fmt.num(center + span / 2) + ' MHz']);
  }

  function channelSegments(fmt, channel, layout) {
    if (!layout) return;
    const { center_mhz: center, bitmap } = layout;
    const { frequency_mhz: frequency, width_mhz: width } = channel;
    if (![80, 160, 320].includes(width) || !boundedInt(center, 100, 100000)) return;
    const count = width / 20;
    const start = center - width / 2;
    const primary = (frequency - start - 10) / 20;
    if (!boundedInt(bitmap, 1, (1 << count) - 1) || !boundedInt(primary, 0, count - 1) ||
        (bitmap & (1 << primary)) || start + 10 < 100 || start + width - 10 > 100000) return;
    const ranges = [];
    const disabled = Array.from({ length: count }, (_, i) => Boolean(bitmap & (1 << i)));
    for (let i = 0; i < count; i++) {
      if (!disabled[i]) continue;
      const low = start + i * 20;
      while (disabled[i + 1]) i++;
      ranges.push(fmt.num(low) + '–' + fmt.num(start + (i + 1) * 20) + ' MHz');
    }
    return { disabled, label: 'Disabled: ' + ranges.join(', ') };
  }

  function s1gSettings(fmt, frequency, width, layout) {
    if (!layout || ![1, 2, 4, 8, 16].includes(width)) return [];
    const center = layout.center_khz;
    const half = width * 500;
    if (!boundedInt(center, 100000 + half, 1000000 - half) ||
        (Object.hasOwn(layout, 'primary_2mhz') && (layout.primary_2mhz !== true || width === 1))) return [];
    const offset = Math.round(frequency * 1000) - (center - half);
    if (offset < 0 || offset >= 2 * half || offset % 1000 !== 500) return [];
    const lines = [['Channel center', fmt.fine(center / 1000) + ' MHz'],
      ['', fmt.fine((center - half) / 1000) + '–' + fmt.fine((center + half) / 1000) + ' MHz']];
    if (layout.primary_2mhz) lines.push(['Primary channel', '2 MHz']);
    return lines;
  }

  function wifiSettings(fmt, observer) {
    if (!observer.tx_levels && !observer.operating_channels && !observer.reported_links) return;
    if (!['iw', 'nl80211'].includes(observer.backend) ||
        !['fresh', 'waiting', 'unavailable'].includes(observer.state)) return;
    const power = linkValues(observer.tx_levels, row =>
      boundedInt(row.mbm, -10000, 10000) && fmt.fine(row.mbm / 100) + ' dBm');
    const narrow = linkValues(observer.backend === 'nl80211' && observer.s1g_channels, row => row);
    const centers = linkValues(observer.channel_centers, row => row.centers_mhz);
    const layouts = linkValues(observer.puncturing, row => row);
    const channels = linkValues(observer.operating_channels, row => {
      const { frequency_mhz: frequency, width_mhz: width } = row;
      if (!Number.isFinite(frequency) || frequency < 100 || frequency > 100000 ||
          Math.round(frequency * 1000) / 1000 !== frequency ||
          (observer.backend === 'iw' && !Number.isInteger(frequency))) return;
      const parts = [['Control frequency', fmt.fine(frequency) + ' MHz']];
      if (width !== undefined) {
        if (![1, 2, 4, 5, 8, 10, 16, 20, 40, 80, '80+80', 160, 320].includes(width)) return;
        parts.push(['Width', (width === '80+80' ? '80 + 80' : fmt.num(width)) + ' MHz']);
      }
      const layout = layouts.get(row.link);
      const segments = channelSegments(fmt, row, layout);
      const values = segments ? [layout.center_mhz] : centers.get(row.link);
      parts.push(...channelRanges(fmt, frequency, width, values));
      if (narrow.size) parts.push(...s1gSettings(fmt, frequency, width, narrow.get(row.link)));
      return { frequency, lines: parts, segments };
    });
    if (power.size && channels.size && power.has(undefined) !== channels.has(undefined)) channels.clear();
    const links = [...new Set([...power.keys(), ...channels.keys()])].sort((a, b) => a - b);
    const ids = observer.reported_links;
    const valid = Array.isArray(ids) && ids.length > 0 && ids.length <= 15 &&
      ids.every(id => boundedInt(id, 0, 14)) && new Set(ids).size === ids.length &&
      links.every(id => ids.includes(id));
    const missing = valid ? ids.filter(id => !links.includes(id)).sort((a, b) => a - b) : [];
    if (!links.length && !missing.length) return;
    return {
      missing: missing.length ? (missing.length === 1 ? 'Link ' : 'Links ') +
        missing.map(id => fmt.num(id)).join(', ') : '',
      power: power.size > 0, channels: channels.size > 0,
      controls: ids === undefined || valid ? [...new Set([...channels.values()].map(row => row.frequency))] : [],
      rows: links.map(link => ({
        label: link !== undefined ? 'Link ' + fmt.num(link) : '', setting: power.get(link),
        lines: [], ...channels.get(link),
      })),
    };
  }

  const queueGauges = [['backlog_packets', 'Packets waiting'], ['backlog_bytes', 'Bytes waiting']];
  const queueChanges = [
    ['dequeued_packets', 'Packets leaving queue'], ['dequeued_bytes', 'Bytes leaving queue'],
    ['drops', 'Packets dropped'],
  ];
  const queueExtras = [
    ['overlimit', 'Queue overflow drops'],
    ['ecn_marks', 'Congestion marks'], ['flows', 'New flows'], ['collisions', 'Flow hash collisions'],
  ];
  function transmitQueue(observer) {
    const stats = observer.tx_queue;
    const localFallback = observer.backend === 'iw' && observer.sourceId === 'Home Assistant';
    if ((!localFallback && observer.backend !== 'nl80211') || !['fresh', 'waiting', 'unavailable'].includes(observer.state) ||
        !stats || typeof stats !== 'object' || Array.isArray(stats)) return;
    const readings = fields => fields.filter(([key]) => Object.hasOwn(stats, key))
      .map(([key, label]) => [label, stats[key]]);
    const waiting = readings(queueGauges);
    const changes = readings(queueChanges);
    const extra = readings(queueExtras);
    const interval = changes.length + extra.length > 0;
    const rows = [...waiting, ...changes, ...extra];
    if (!rows.length || Object.keys(stats).length !== rows.length + Number(interval) ||
        !rows.every(([, value]) => boundedInt(value, 0, 0xffffffff))) return;
    if (interval && !boundedInt(stats.elapsed_ms, 1, 39999)) return;
    const hints = [];
    if ('overlimit' in stats && 'drops' in stats) hints.push('Drop counts can overlap. Don’t add them together.');
    if ('ecn_marks' in stats) hints.push('A congestion mark asks the sender to slow down.');
    if ('collisions' in stats) hints.push('A hash collision means two flows mapped to the same queue bucket. It doesn’t indicate radio interference.');
    return { waiting, changes, extra, hint: hints.join(' '), elapsed: stats.elapsed_ms };
  }

  function radioTiming(observer) {
    const times = observer.radio_times_ms;
    if (observer.backend !== 'nl80211' || !['fresh', 'waiting', 'unavailable'].includes(observer.state) ||
        !boundedInt(times?.elapsed, 1, 39999)) return null;
    const rows = [];
    for (const [key, label] of [['active', 'Radio on'], ['rx', 'Receiving'], ['tx', 'Transmitting'], ['scan', 'Scan time']]) {
      if (!Object.hasOwn(times, key)) continue;
      if (!boundedInt(times[key], 0, times.elapsed)) return null;
      rows.push({ label, value: times[key] });
    }
    return rows.length && Object.keys(times).length === rows.length + 1 ? { rows, elapsed: times.elapsed, hasScanTime: times.scan > 0 } : null;
  }
  // Preserve every millisecond, including a reported zero.
  function wifiDuration(fmt, ms) {
    return ms < 1000 ? fmt.num(ms) + ' ms' : fmt.fine(ms / 1000) + ' s';
  }
  function wifiMethod(fmt, observed) {
    if (!observed || !['fresh', 'waiting', 'unavailable'].includes(observed.state)) return '';
    const disclaimer = ' This integration didn’t request a scan.';
    const scanned = observed.airtimeChannels?.filter(item => item.reading?.hasScanTime);
    if (scanned?.length) {
      const where = scanned.length === 1 ? 'at ' + scanned[0].label
        : 'on ' + fmt.num(scanned.length) + ' channels';
      return 'The adapter logged scan time ' + where + '.' + disclaimer;
    }
    if (observed.radioTiming?.hasScanTime && observed.airtimeChannels) {
      return 'The radio reported scan time without a frequency.' + disclaimer;
    }
    if (observed.airtime?.hasScanTime || observed.radioTiming?.hasScanTime) {
      return 'The Linux Wi-Fi driver recorded time spent scanning.' + disclaimer;
    }
    const backend = observed.backend === 'nl80211' ? 'the Linux Wi-Fi driver' : observed.backend === 'iw' ? 'iw' : '';
    return backend ? 'Checked ' + backend + ' without requesting a scan.' : '';
  }

  function timingChart(fmt, { rows, active, elapsed }, frequency) {
    const channel = active !== undefined;
    const total = channel ? active : elapsed;
    const duration = wifiDuration(fmt, total);
    const scope = channel ? ' on this channel' : ' for the whole radio';
    const interval = channel ? ' of ' + duration + ' active' : ' in ' + duration + ' elapsed';
    const marks = rows.map(({ label, value }) => {
      const detail = wifiDuration(fmt, value);
      return { label, value, total, detail, name: label + scope, spoken: detail + interval };
    });
    const overlap = rows.length > 1 ? ' Times can overlap.' : '';
    const activity = frequency == null ? ' active on this channel.' : ' active at ' + fmt.fine(frequency) + '\u00a0MHz.';
    return {
      title: channel ? 'Channel activity' : 'Radio activity',
      note: duration + (channel ? activity : ' between checks.') + overlap,
      marks,
    };
  }

  // The preview also hosts inventory and signal rows. Reuse only timing
  // meters with the same activity and scope in the same position.
  function renderTiming(list, marks = []) {
    const same = list.childElementCount === marks.length && marks.every(({ name }, i) => {
      const meter = list.children[i].children[1];
      return meter?.localName === 'meter' && meter.getAttribute('aria-label') === name;
    });
    if (!same) {
      list.replaceChildren(...marks.map(({ label, value, total, detail, name, spoken }) => {
        const row = meterRow(label, value, total, detail);
        const meter = row.children[1];
        meter.setAttribute('aria-label', name);
        meter.setAttribute('aria-valuetext', spoken);
        return row;
      }));
      return;
    }
    marks.forEach(({ value, total, detail, spoken }, i) => {
      const meter = list.children[i].children[1];
      if (meter.max !== total) meter.max = total;
      if (meter.getAttribute('value') !== String(value)) meter.value = value;
      if (meter.nextElementSibling.textContent !== detail) meter.nextElementSibling.textContent = detail;
      if (meter.getAttribute('aria-valuetext') !== spoken) meter.setAttribute('aria-valuetext', spoken);
    });
  }

  const busyIssues = new Map([
    ['unknown_identity', 'Can’t match readings to this adapter without a stable ID.'],
    ['baseline', 'Waiting for a second reading.'],
    ['channel_changed', 'Waiting for a second reading on the new channel.'],
    ['gap', 'Busy time needs two checks less than 40 seconds apart.'],
    ['counters_decreased', 'A counter went backwards. Waiting for the next reading.'],
    ['no_active_time', 'The adapter logged no time on this channel since the last check.'],
    ['invalid_interval', 'The adapter reported inconsistent times.'],
  ]);
  const surveyIssues = new Map([
    ['not_supported', 'This driver can’t report busy time or noise through a channel survey.'],
    ['denied', 'Linux denied access to the channel survey.'],
    ['timeout', 'The driver took too long to report channel activity.'],
    ['unavailable', 'Home Assistant couldn’t read the channel survey.'],
    ['no_reading', 'The driver didn’t provide a usable reading for this channel.'],
    ['imprecise_frequency', 'The reported frequency isn’t precise enough to identify this channel.'],
  ]);
  function surveyIssue(row) {
    if (!['fresh', 'waiting', 'unavailable'].includes(row?.state) ||
        !['iw', 'nl80211'].includes(row.backend) || row.survey?.length) return '';
    if (row.backend === 'iw' && ['not_supported', 'denied'].includes(row.survey_issue)) return '';
    if (row.backend !== 'iw' && row.survey_issue === 'imprecise_frequency') return '';
    return surveyIssues.get(row.survey_issue) ?? '';
  }
  function surveyFrequency(frequency) {
    return Number.isFinite(frequency) && frequency >= 100 && frequency <= 100000 &&
      Math.round(frequency * 1000) / 1000 === frequency;
  }

  // iw prints whole MHz in surveys, even when its cache shows an offset.
  function iwSurveyConflict(observed, centers) {
    if (observed.backend !== 'iw') return false;
    if (centers.some(frequency => !Number.isInteger(frequency))) return true;
    return Array.isArray(observed.channels) && observed.channels.some(row => {
      const frequency = row?.frequency_mhz;
      return surveyFrequency(frequency) && !Number.isInteger(frequency) && centers.includes(Math.floor(frequency));
    });
  }

  function channelGroup(fmt, observed, rows, kind) {
    if (!Array.isArray(rows) || rows.length < 2 || rows.length > 16) return;
    const values = new Map();
    let reported = false;
    for (const row of rows) {
      const frequency = row?.frequency_mhz;
      if (!surveyFrequency(frequency) || values.has(frequency)) return;
      const fields = Object.keys(row).length;
      const label = fmt.fine(frequency) + ' MHz';
      if (kind === 'airtime') {
        if (Object.keys(row).some(key => key !== 'frequency_mhz' && !airtimeLabels.has(key))) return;
        const reading = wifiAirtime(row, observed.backend);
        if (!reading && fields > 1) return;
        values.set(frequency, { frequency, label, reading });
        if (reading) reported = true;
      } else if (kind === 'noise') {
        const level = wifiNoise(fmt, row);
        if ((!level && row.noise_dbm !== null) || fields !== 2) return;
        values.set(frequency, [label, level ?? 'No reading']);
        if (level) reported = true;
      } else if (fields === 2) {
        const missing = row.busy_issue === 'no_reading';
        const issue = missing ? 'No busy time reported.' : busyIssues.get(row.busy_issue);
        if (!issue) return;
        values.set(frequency, { label, issue, code: row.busy_issue });
        if (!missing) reported = true;
      } else {
        const { active_ms, busy_ms } = row;
        if (fields !== 3 || !boundedInt(active_ms, 1, 0xffffffff) || !boundedInt(busy_ms, 0, active_ms)) return;
        const reading = wifiBusy(fmt, { active_ms, busy_ms, busy_pct: 100 * busy_ms / active_ms });
        values.set(frequency, { label, reading, active: active_ms });
        reported = true;
      }
    }
    if (!reported) return;
    return [...values].sort(([a], [b]) => a - b);
  }

  const surveyGroups = ['noise', 'busy', 'airtime'];
  const hasChannelGroup = row => surveyGroups.some(key => row[key + '_by_channel'] !== undefined);

  function channelSurvey(fmt, observed) {
    if (!hasChannelGroup(observed) || !['fresh', 'waiting', 'unavailable'].includes(observed.state) ||
        !['iw', 'nl80211'].includes(observed.backend) || observed.survey_issue !== undefined ||
        !Array.isArray(observed.survey) || observed.survey.length) return {};
    const groups = {};
    let centers;
    for (const kind of surveyGroups) {
      const rows = observed[kind + '_by_channel'];
      if (rows === undefined) continue;
      const group = channelGroup(fmt, observed, rows, kind);
      if (!group || (centers && (centers.length !== group.length || group.some(([f], i) => f !== centers[i])))) return {};
      centers ??= group.map(([f]) => f);
      groups[kind] = group.map(([, value]) => value);
    }
    if (iwSurveyConflict(observed, centers)) return {};
    const { noise: noiseChannels, busy: busyChannels, airtime: airtimeChannels } = groups;
    if (busyChannels && airtimeChannels && airtimeChannels.some(({ reading }, index) => {
      if (!reading) return false;
      const { code, active } = busyChannels[index];
      return ['unknown_identity', 'channel_changed', 'gap', 'no_active_time'].includes(code) ||
        (active !== undefined && active !== reading.active);
    })) return {};
    return { noiseChannels, busyChannels, airtimeChannels, surveyFrequencies: centers,
      channelBusy: busyChannels?.filter(item => item.reading) };
  }

  function busyMeter({ label, reading }) {
    const row = meterRow(label, reading.rate, 100, reading.label);
    const meter = row.querySelector('meter');
    meter.setAttribute('aria-label', label);
    meter.setAttribute('aria-valuetext', reading.detail);
    return row;
  }

  function operatingSurvey(observed) {
    if (!['fresh', 'waiting', 'unavailable'].includes(observed.state) ||
        !Array.isArray(observed.survey) || observed.survey.length !== 1) return;
    const reading = observed.survey[0];
    if (!hasChannelGroup(observed) && surveyFrequency(reading?.frequency_mhz)) return reading;
  }

  function wifiNoise(fmt, survey) {
    const value = survey?.noise_dbm;
    if (!Number.isFinite(value) || value < -127 || value > 0) return null;
    return (value < 0 && value > -0.000001 ? '>' + fmt.fine(-0.000001) : fmt.fine(value)) + ' dBm';
  }

  const rankedChannelLimit = 12;

  function limitedWifiSources(sources) {
    const limited = new Map();
    if (!sources.some(node => node.interface_total != null)) return limited;
    const seen = new Set();
    for (const node of sources) {
      // An interface shortcut must identify exactly one row in the source picker.
      if (seen.has(node.id)) {
        limited.delete(node.id);
        continue;
      }
      seen.add(node.id);
      if (!['fresh', 'waiting', 'unavailable'].includes(node.state) || node.interfaces?.length !== 4 ||
          !boundedInt(node.interface_total, 5, 0x7fffffff) || typeof node.id !== 'string' || !node.id.trim() || node.id.includes(':')) continue;
      const names = node.interfaces.map(row => row.name);
      if (names.every(name => typeof name === 'string' && name.trim()) && new Set(names).size === names.length) {
        limited.set(node.id, node.interface_total);
      }
    }
    return limited;
  }

  // Pure snapshot projection shared by the overview and adapter inspector.
  function wifiObservers(fmt, sources) {
    const limited = limitedWifiSources(sources);
    const omitted = [...limited.values()].reduce((sum, total) => sum + total - 4, 0);
    const observers = sources.flatMap(node => node.interfaces?.length ? node.interfaces.map(iface => ({
      key: `${node.id}:${iface.name}`, label: `${node.id} / ${iface.name}`, option: `${iface.name} · ${node.id}`,
      ...iface, sourceId: node.id, measuredAt: node.measured_at, backend: node.backend,
      state: node.state === 'stale' ? 'stale' : iface.state,
    })) : [{ key: node.id, sourceId: node.id, label: node.id, state: node.state,
      measuredAt: node.measured_at, backend: node.backend, channels: [] }]);
    const adapters = observers.map(observed => {
      const single = operatingSurvey(observed);
      const imprecise = single && iwSurveyConflict(observed, [single.frequency_mhz]);
      const survey = imprecise ? undefined : single;
      const { noiseChannels, busyChannels, channelBusy, airtimeChannels, surveyFrequencies } = channelSurvey(fmt, observed);
      const firstAirtime = airtimeChannels?.find(item => item.reading);
      const measuredBusy = wifiBusy(fmt, survey);
      const channels = observed.state === 'fresh' ? observed.channels ?? [] : [];
      let top;
      return {
        ...observed, channels, settings: wifiSettings(fmt, observed), queue: transmitQueue(observed),
        radioTiming: radioTiming(observed), surveyReading: survey, surveyFrequencies,
        surveyMessage: imprecise ? surveyIssues.get('imprecise_frequency') : surveyIssue(observed),
        noiseChannels, busyChannels, channelBusy,
        noiseLabel: noiseChannels ? 'By channel' : wifiNoise(fmt, survey), measuredBusy,
        busyLabel: measuredBusy?.label ?? (channelBusy?.length ? 'By channel' : null),
        airtimeChannels, airtime: firstAirtime?.reading ?? wifiAirtime(survey, observed.backend),
        airtimeFrequency: firstAirtime?.frequency ?? survey?.frequency_mhz,
        // Only rank channels for visible adapters, once per snapshot projection.
        get top() {
          return top ??= channels.filter(row => Number.isSafeInteger(row.count) && row.count > 0)
            .sort((a, b) => b.count - a.count || a.frequency_mhz - b.frequency_mhz).slice(0, rankedChannelLimit);
        },
      };
    });
    // Only interfaces report individual cache failures. An unavailable source
    // with no interface list cannot tell us how many adapters were affected.
    const unavailableCaches = adapters.filter(item => item.name && item.state === 'unavailable');
    // Older snapshots can retain several interface rows for one expired source.
    const staleSources = new Map();
    for (const item of adapters) {
      if (item.state === 'stale' && !staleSources.has(item.sourceId)) staleSources.set(item.sourceId, item);
    }
    const busy = adapters.find(item => item.busyLabel);
    const noise = adapters.find(item => item.noiseLabel);
    const surveySource = busy ?? adapters.find(item => item.airtime) ?? noise ?? adapters.find(item => item.busyChannels);
    // The preview and its shortcut share one choice, independent of the inspector.
    const radioSource = adapters.find(item => item.radioTiming);
    const queueSource = adapters.find(item => item.queue);
    const settingsSource = adapters.find(item => item.settings?.power) ?? adapters.find(item => item.settings?.channels);
    const primary = adapters.find(item => item.top.length) ?? surveySource ?? radioSource ?? settingsSource ?? queueSource
      ?? adapters.find(item => item.state === 'fresh');
    const noisePreview = primary?.noiseLabel && !primary.top.length && !primary.busyLabel && !primary.airtime
      ? wifiSurveyRows(adapters, item => item.noiseLabel) : [];
    return { adapters, primary, surveySource, radioSource, settingsSource, queueSource, busy, noise, unavailableCaches, limited, omitted,
      noisePreview, staleSources: [...staleSources.values()] };
  }

  // Single readings already have a shortcut. Noise-only previews list every adapter.
  function surveyComparison({ adapters, busy, noise, noisePreview }) {
    if (noisePreview.length || !adapters.some(row => (row.busyLabel && row !== busy) || (row.noiseLabel && row !== noise))) return [];
    return wifiSurveyRows(adapters, row => row.busyLabel || row.noiseLabel);
  }

  function wifiSurveyRows(adapters, include) {
    // The inspector selects by source and interface, even when revisions differ.
    if (new Set(adapters.map(row => row.key)).size !== adapters.length) return [];
    return adapters.filter(include).map(row => ({
      key: row.key,
      identity: wifiSurveyKey(row),
      row,
    }));
  }

  // Only offer a breakdown when the channels explain each source's total.
  // Never infer a missing adapter's count by subtracting other adapters.
  function wifiContributions(sources, adapters) {
    if (!sources.length) return [];
    const remaining = new Map(sources.map(node => [node.id, node.count]));
    if (remaining.size !== sources.length || new Set(adapters.map(item => item.key)).size !== adapters.length) return [];
    const rows = [];
    for (const adapter of adapters) {
      const { key, sourceId, label, name, channels } = adapter;
      if (!remaining.has(sourceId) || !channels.length) continue;
      let count = 0;
      for (const row of channels) {
        if (!Number.isSafeInteger(row.count) || row.count < 0) return [];
        count += row.count;
      }
      remaining.set(sourceId, remaining.get(sourceId) - count);
      rows.push({ key, sourceId, label, name, count, identity: wifiChannelKey(adapter) });
    }
    return [...remaining.values()].every(value => value === 0) ? rows : [];
  }

  function wifiLimitGroups({ observers, contributions }) {
    const groups = new Map();
    for (const [id, total] of observers.limited) groups.set(id, { id, total, rows: [] });
    const counts = new Map(contributions.map(row => [row.key, row.count]));
    for (const row of observers.adapters) {
      const group = groups.get(row.sourceId);
      if (!group) continue;
      group.rows.push({
        identity: wifiInterfaceKey(row), key: row.key, name: row.name,
        count: counts.get(row.key), status: row.state === 'unavailable' ? 'Unavailable'
          : row.channels.length ? 'Saved results' : 'No recent results',
      });
    }
    return [...groups.values()];
  }

  function wifiSourceMessage(source, localState, data) {
    // When a source is selected, describe only that source.
    switch (source ? source.state : localState) {
      case 'disabled': return source ? 'This source has Wi-Fi monitoring turned off.'
        : 'Nearby Wi-Fi is off. Turn it on to see saved Wi-Fi results from this Home Assistant host.';
      case 'waiting': return 'Home Assistant hasn’t checked for saved Wi-Fi results yet.';
      case 'no_recent': return 'No recent Wi-Fi results. Home Assistant waits for updates without starting a scan.';
      case 'no_interface': {
        // The channel and managed-link checks run independently, even on one host.
        const host = source?.sourceId ?? 'Home Assistant';
        const match = stationReports(data).find(({ relay }) => (relay ?? 'Home Assistant') === host);
        if (linkRows(match?.report).some(row => row && typeof row === 'object')) {
          return 'No saved channel results. See Wi-Fi links below for the latest connection check.';
        }
        return 'No Wi-Fi interface appeared in the channel check. Make sure this source can access the adapter.';
      }
      case 'unsupported': return 'Reading saved Wi-Fi results requires Linux on the reporting host.';
      case 'no_iw': return 'The Wi-Fi reader needs the iw tool on this host. It couldn’t find it.';
      case 'unavailable': return 'This source couldn’t read the saved Wi-Fi results. Wait for the next check.';
      case 'stale': return 'Wi-Fi data is out of date. Waiting for a new report.';
      default: return source ? 'No recent Wi-Fi results from this source.' : 'No Wi-Fi results yet. Check whether Home Assistant can see your adapter.';
    }
  }

  function localWifiInterfaces({adapters, limited}, ids) {
    const candidates = adapters.filter(row =>
      row.sourceId === 'Home Assistant' && row.name &&
      ['iw', 'nl80211'].includes(row.backend) &&
      ['fresh', 'waiting', 'unavailable'].includes(row.state) &&
      (boundedInt(row.local_phy, 0, 0xffffffff) || row.inventory_issue === 'unknown_phy') &&
      adapters.filter(other => other.key === row.key).length === 1);
    const grouped = new Set();
    const linked = new Set();
    const rows = [];
    let unmatched = 0;
    for (const row of candidates) {
      // A current listing can group siblings without a separate inventory.
      // Only a confirmed identity may bridge gaps in a partial inventory.
      const confirmed = row.inventory_issue === undefined && row.inventory_matched === true;
      if (confirmed || (!ids.size && row.inventory_issue !== 'unknown_phy')) grouped.add(row);
      if (!ids.size) continue;
      const legacy = row.inventory_issue === undefined && row.inventory_matched === undefined;
      if (!confirmed && !legacy) {
        unmatched++;
        continue;
      }
      if (ids.has(String(row.local_phy))) linked.add(row);
      else if (legacy) continue;
      rows.push(row);
    }
    return { candidates, grouped, linked, rows, unmatched, total: limited.get('Home Assistant') };
  }

  function localAdapterName(local, row) {
    return local.grouped.has(row) ? 'Adapter ' + row.local_phy : '';
  }

  function wifiSourceChoices(observers, local, observed, missing) {
    const grouped = !observed || observers.some(row => row.sourceId !== observed.sourceId);
    const multiple = observers.length > 1 || missing;
    const groups = new Map();
    let label = observed?.label ?? '';
    for (const row of observers) {
      const choice = wifiChoice(row, grouped, multiple);
      const adapter = localAdapterName(local, row);
      if (adapter) {
        if (row === observed) label = row.sourceId + ' / ' + adapter + ' / ' + row.name;
        if (multiple) choice[2] = grouped ? row.sourceId + ' · ' + adapter : adapter;
      }
      const key = choice[2] || '';
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(choice);
    }
    return { label, options: [...groups.values()].flat() };
  }

  function wifiChoice(item, grouped, multiple) {
    if (!item.name || !multiple) {
      const suffix = item.state === 'stale' ? ' · Stale' : '';
      return [item.key, (item.option ?? item.label) + suffix];
    }
    // A missing access point list can coexist with useful measurements.
    // Show one useful distinction here and the full status in the details.
    const reading = item.state === 'stale' ? 'Stale'
      : item.radioTiming ? 'Timing'
      : item.channels.length ? 'Channels'
      : item.measuredBusy || item.channelBusy?.length ? 'Busy time'
      : item.airtime ? 'Airtime'
      : item.noiseLabel ? 'Noise'
      : item.settings?.power ? 'Settings'
      : item.settings?.channels ? 'Channel'
      : item.queue ? 'Queue'
      : item.settings?.missing ? 'Links'
      : item.state === 'unavailable' ? 'No list' : '';
    const label = reading ? item.name + ' · ' + reading : item.name;
    const detail = [
      item.state === 'unavailable' && 'Access point list unavailable',
      item.settings?.power && 'Transmit power setting',
      item.airtime && reading !== 'Airtime' && 'Airtime',
      item.radioTiming && reading !== 'Timing' && 'Radio timing',
      item.queue && reading !== 'Queue' && 'Transmit queue',
    ].filter(Boolean).join(' · ');
    return [item.key, label, grouped ? item.sourceId : '', detail];
  }

  function wifiInterfaceKey(row) {
    const revision = boundedInt(row.interface_revision, 1, Number.MAX_SAFE_INTEGER)
      ? row.interface_revision : null;
    return JSON.stringify([row.key, row.backend, row.local_phy, revision]);
  }

  function wifiSurveyKey(row) {
    return JSON.stringify([wifiInterfaceKey(row), row.surveyReading?.frequency_mhz ?? row.surveyFrequencies]);
  }

  function wifiChannelKey(row) {
    const revision = boundedInt(row.channel_revision, 1, Number.MAX_SAFE_INTEGER)
      ? row.channel_revision : null;
    return JSON.stringify([wifiInterfaceKey(row), revision]);
  }

  function wifiInspection({ adapters, primary, limited }, selection) {
    if (!selection) return { observed: primary ?? adapters[0] };
    const exact = adapters.find(item => item.key === selection);
    if (exact) return { observed: exact };

    // Expiry removes interface rows. Keep the interface pin while displaying
    // the parent status. Source IDs cannot contain the colon delimiter.
    const parent = adapters.find(item => !item.name && item.state === 'stale' &&
      selection.startsWith(item.sourceId + ':'));
    if (parent) return { observed: parent };

    // A partial report cannot tell us whether the pinned interface still exists.
    const separator = selection.indexOf(':');
    const source = selection.slice(0, separator);
    if (separator > 0 && limited.has(source)) {
      return { partial: source, absent: selection.slice(separator + 1) };
    }

    // A source selected while empty has no interface pin yet. Only resolve
    // that selection automatically if there is exactly one possible match.
    const returned = adapters.filter(item => item.sourceId === selection);
    if (returned.length === 1) return { observed: returned[0], pin: returned[0].key };
    return { chooseInterface: returned.length > 1 };
  }

  // Keep the requested frequency separate from the native picker's visible
  // value. A partial list can omit the entire adapter for several polls.
  class WifiAirtimeSelection {
    #choice;
    value = '';

    choose(row, frequency) {
      this.#choice = { key: wifiInterfaceKey(row), frequency, pinned: true };
    }

    reconcile(fmt, row, partial) {
      this.value = '';
      if (partial) return;
      const key = row && wifiInterfaceKey(row);
      if (this.#choice?.key !== key || row?.state === 'stale') this.#choice = undefined;
      let channels = row?.airtimeChannels;
      if (!channels) {
        if (!this.#choice?.pinned) this.#choice = undefined;
        if (!row?.airtime || !this.#choice || this.#choice.frequency === row.airtimeFrequency) return;
        // A report with just one other channel still needs an explicit choice.
        const frequency = row.airtimeFrequency;
        channels = [{ frequency, label: fmt.fine(frequency) + ' MHz', reading: row.airtime }];
      }
      let current = channels.find(item => item.frequency === this.#choice?.frequency);
      if (!current && !this.#choice?.pinned) {
        current = channels.find(item => item.reading);
        this.#choice = { key, frequency: current.frequency, pinned: false };
      }
      const options = channels.map(item => [String(item.frequency), item.label]);
      if (current) this.value = String(current.frequency);
      else options.unshift(['', 'Choose a frequency']);
      return { options, current, frequency: this.#choice.frequency };
    }
  }

  function relativeSignal(row) {
    const group = row.relative_signal;
    if (!boundedInt(group?.count, 1, row.count) || !boundedInt(group.strongest, 0, 100)) return null;
    const { count, median, strongest } = group;
    // The adapter scores are integers. Only an even sample can have a half-step median.
    if (!Number.isFinite(median) || median < 0 || median > strongest ||
        !Number.isInteger(median * (count % 2 ? 1 : 2)) ||
        (count === 1 && median !== strongest) || (count === 2 && 2 * median < strongest)) return null;
    return group;
  }

  function channelLevels(row) {
    const relative = relativeSignal(row);
    // Without a reliable split we cannot assign the total count to either scale.
    if (row.relative_signal != null && !relative) return;
    const absoluteCount = row.count - (relative?.count ?? 0);
    const { median_dbm: median, strongest_dbm: strongest } = row;
    const valid = value => Number.isFinite(value) && value >= -127 && value <= 0;
    const absolute = absoluteCount > 0 && (valid(median) || valid(strongest)) &&
      (median == null || strongest == null || (valid(median) && valid(strongest) && median <= strongest));
    if (relative || absolute) return { relative, absoluteCount, absolute };
  }

  function channelGuidance(rows) {
    if (!rows.length) return '';
    const withLevels = rows.filter(channelLevels).length;
    if (!withLevels) return rows.length === 1 ? 'No signal readings for this channel.' : 'No signal readings for these channels.';
    if (withLevels < rows.length) return 'Open a channel to see any available signal readings.';
    return rows.length === 1 ? 'Open the channel to see signal strength.' : 'Open a channel to see signal strength.';
  }

  // A channel can contain two independent populations. Keep each count
  // with its own statistics in both the expanded chart and the table.
  function channelSignals(fmt, row) {
    const levels = channelLevels(row);
    if (!levels) return [{ title: 'Signal unavailable', count: row.count, median: '—', strongest: '—' }];
    const { relative, absoluteCount, absolute } = levels;
    const groups = [];
    if (absoluteCount > 0) {
      const dbm = value => absolute && Number.isFinite(value) ? fmt.metricNumber(value) + ' dBm' : '—';
      groups.push({
        scale: 'Signal in dBm', count: absoluteCount,
        title: fmt.num(absoluteCount) + (absoluteCount === 1 ? ' reading in dBm' : ' readings in dBm'),
        median: dbm(row.median_dbm), strongest: dbm(row.strongest_dbm),
      });
    }
    if (relative) {
      groups.push({
        scale: 'Adapter score', count: relative.count,
        title: fmt.num(relative.count) + (relative.count === 1 ? ' adapter score' : ' adapter scores'),
        median: fmt.num(relative.median) + '/100', strongest: fmt.num(relative.strongest) + '/100',
      });
    }
    return groups;
  }

  const channelTerm = text => text.trim().toLowerCase().replace(/\s+/gu, ' ');

  function channelTerms(fmt, row) {
    const mhz = row.frequency_mhz;
    const terms = new Set([String(mhz), fmt.fine(mhz), fmt.ungrouped(mhz)].map(channelTerm));
    for (const value of [...terms]) {
      terms.add(value + ' mhz');
      terms.add(value + 'mhz');
    }
    if (row.channel != null) {
      terms.add(String(row.channel));
      terms.add(fmt.ungrouped(row.channel));
      terms.add('channel ' + row.channel);
    }
    return terms;
  }

  function wifiChannelRows(fmt, row, showFrequency) {
    const groups = channelSignals(fmt, row);
    return groups.map(group => {
      const tr = element('tr', '');
      const heading = element('th', channelName(fmt, row));
      heading.scope = 'row';
      if (showFrequency && row.channel != null) {
        const frequency = element('div', fmt.fine(row.frequency_mhz) + ' MHz');
        frequency.className = 'muted';
        heading.append(frequency);
      }
      if (groups.length > 1) {
        const scale = element('div', group.scale);
        scale.className = 'muted';
        heading.append(scale);
      }
      tr.append(heading);
      const count = fmt.num(group.count) + (groups.length > 1 ? ' of ' + fmt.num(row.count) : '');
      for (const [label, value] of [['Results', count], ['Median', group.median], ['Strongest', group.strongest]]) {
        const td = element('td', '');
        td.dataset.label = label;
        td.append(element('div', value));
        tr.append(td);
      }
      return tr;
    });
  }

  const rebuildingBluetooth = ble => ble.window_reset === true && ['fresh', 'waiting'].includes(ble.state);

  function bluetoothAddressCount(ble) {
    // A fresh cache total stands on its own without scanner diagnostics.
    // A waiting window is empty only after a check with a scanner.
    if (ble.count === 0 && rebuildingBluetooth(ble)) return null;
    if (ble.state === 'fresh' && boundedInt(ble.count, 0, 2048)) return ble.count;
    if (ble.state === 'waiting' && ble.count === 0 &&
        Number.isSafeInteger(ble.scanners) && ble.scanners > 0) return 0;
    return null;
  }

  const missingBluetoothStrength = ble => ble.state === 'fresh' &&
    boundedInt(ble.count, 1, 2048) && ble.signal_count === 0;

  function advertiserPower(ble) {
    const tx = ble.advertiser_tx;
    if (ble.state !== 'fresh' || !boundedInt(ble.count, 1, 2048) ||
        !boundedInt(tx?.count, 1, ble.count) || !boundedInt(tx.min_dbm, -126, 126) ||
        !boundedInt(tx.max_dbm, tx.min_dbm, 126) ||
        (tx.count === 1 && tx.min_dbm !== tx.max_dbm)) return null;
    return tx;
  }

  function bluetoothStatus(ble) {
    if (rebuildingBluetooth(ble)) return 'The one-minute count restarted after a gap.';
    switch (ble.state) {
      case 'fresh': return 'Each address counts once, even if several scanners hear it. A device can change its address.';
      case 'waiting': return bluetoothAddressCount(ble) === 0
        ? 'Home Assistant hasn’t reported any Bluetooth addresses in the last minute.'
        : 'Waiting for a new Bluetooth report from Home Assistant.';
      case 'disabled': return 'To see readings, turn on Nearby Bluetooth in Spectrum Observatory settings.';
      case 'not_setup': return 'Set up Bluetooth in Home Assistant. In Devices & services, choose Add integration and search for Bluetooth.';
      case 'no_scanner': return 'No scanners found. Check whether your Bluetooth adapters or proxies are connected.';
      case 'partial': return 'There were too many reports to check them all. The total and signal readings are unavailable.';
      case 'stale': return 'The last Bluetooth check is out of date. Wait for the next update.';
      default: return 'Bluetooth readings are unavailable. Check Bluetooth in Home Assistant.';
    }
  }

  const selectedScanner = row => row.kind === 'ble_scanner' && row.scope === 'ha' && row.source &&
    row.state === 'reported' && Number.isFinite(row.selected_age_s) && row.selected_age_s >= 0 && row.selected_age_s <= 60;
  const scannerCount = row => selectedScanner(row) ? boundedInt(row.selected_count, 1, 2048)
    : row.kind === 'ble_scanner' && row.scope === 'ha' && row.source && row.state === 'no_selected' && row.selected_count === 0;
  const scannerTx = row => selectedScanner(row) && boundedInt(row.cached_tx_dbm, -126, 126);
  const validScannerDbm = value => Number.isFinite(value) && value > -127 && value <= 20 && value !== 0;
  const scannerSignal = row => selectedScanner(row) && validScannerDbm(row.selected_dbm);

  function scannerCoverage(ble, kind, group) {
    if ((kind === 'list' || (kind === 'group' && !group?.partial)) &&
        ['fresh', 'waiting'].includes(ble.state) && !rebuildingBluetooth(ble) &&
        boundedInt(ble.count, 0, 2048) && boundedInt(ble.signal_count, 0, ble.count)) return ble;
  }

  function scannerSignalCount(row, coverage) {
    if (!coverage || !scannerCount(row)) return;
    const count = row.selected_signal_count;
    const latest = scannerSignal(row);
    // Both the measured and missing reports must fit the same minute.
    const max = row.selected_count - (row.state === 'reported' && !latest ? 1 : 0);
    if (boundedInt(count, latest ? 1 : 0, max) && count <= coverage.signal_count &&
        row.selected_count - count <= coverage.count - coverage.signal_count) return count;
  }

  const scannerActivity = row => row.kind === 'ble_scanner' && row.scope === 'ha' && row.source &&
    ['reported', 'no_selected', 'partial'].includes(row.state) && scanStates.has(row.scan_state);
  const scannerStopped = row => scannerActivity(row) && row.scan_state !== 'scanning';

  // An adapter can keep its mode while paused. Auto alone doesn't tell us
  // whether the scanner was listening or asking devices for more details.
  function runningScanMode(row) {
    if (scannerActivity(row) && row.scan_state === 'scanning' &&
        (row.mode === 'active' || row.mode === 'passive')) return row.mode;
  }

  function observationRevision(revision) {
    if (typeof revision === 'string' && /^[a-f0-9]{16}$/.test(revision)) return revision;
  }

  function scannerBaseline({ count, revision, types }, sources) {
    return { count, revision, entries: Array.from(sources, source => ({ source, type: types.get(source) })) };
  }

  function scannerListChanged(held, live) {
    if (held.count !== live.count || (held.revision && live.revision && held.revision !== live.revision)) return true;
    return held.entries.some(({ source, type }) => {
      // Other groups can still contain this number.
      if (!live.types.has(source)) return !live.grouped;
      const current = live.types.get(source);
      return type && current && type !== current;
    });
  }

  function trackScannerSearch(search, live) {
    if (!search || !live || search.warning) return;
    const { alias, baseline } = search;
    if (!baseline) {
      // Wait until the requested number has appeared in a confirmed group.
      if (live.types.has(alias)) search.baseline = scannerBaseline(live, [alias]);
    } else if (scannerListChanged(baseline, live)) {
      search.warning = 'The scanner list changed. Scanner ' + search.number + ' may now refer to another adapter.';
    } else {
      // Older reports may omit these fields. Keep the first known values.
      baseline.revision ??= live.revision;
      baseline.entries[0].type ??= live.types.get(alias);
    }
  }

  function validScannerNames(rows) {
    return rows.length <= 16 && new Set(rows.map(row => row.source)).size === rows.length &&
      rows.every(row => typeof row.source === 'string' && /^BLE scanner ([1-9]\d?|1[01]\d|12[0-8])$/.test(row.source));
  }

  function scannerSubset(rows) {
    // Exactly one anonymous partial marker accompanies up to 16 named rows.
    if (rows.length < 2 || rows.length > 17 ||
        !rows.some(row => row.source === null && row.state === 'partial')) return;
    const named = rows.filter(row => row.source !== null);
    if (named.length !== rows.length - 1 || !validScannerNames(named) ||
        named.some(row => !['reported', 'no_selected', 'partial'].includes(row.state))) return;
    return named;
  }

  function scannerGroup(fmt, ble, named) {
    const { scanners, scanner_identified: identified, scanner_partial_group: partialGroup } = ble;
    if (!boundedInt(scanners, 17, 128)) return;
    const partial = identified !== undefined || partialGroup !== undefined;
    if (partial && (!boundedInt(identified, 1, scanners - 1) ||
        ble.scanner_group !== undefined || ble.scanner_groups !== undefined)) return;
    const total = partial ? identified : scanners;
    const groups = Math.ceil(total / 16);
    const number = partial ? partialGroup : ble.scanner_group;
    if (!boundedInt(number, 1, groups) || (!partial && ble.scanner_groups !== groups)) return;
    const expected = Math.min(16, total - (number - 1) * 16);
    if (named.length !== expected) return;
    const label = 'Group ' + fmt.num(number) + ' of ' + fmt.num(groups);
    const count = partial
      ? 'Details available for ' + fmt.num(total) + ' of ' + fmt.num(scanners) + ' scanners'
      : 'Showing ' + fmt.num(expected) + ' of ' + fmt.num(scanners) + ' scanners';
    const note = partial
      ? count + '.' + (groups > 1 ? ' Showing ' + fmt.num(expected) + ' in group ' + fmt.num(number) + ' of ' + fmt.num(groups) + '.' : '')
      : label + ' · ' + count + '. The next check shows another group.';
    return { label, count, note, partial, rotating: groups > 1, size: named.length };
  }

  function individualScannerReports(rows, review, selection) {
    return {
      selection, incomplete: true, review,
      hasActivity: rows.some(scannerActivity), slots: rows.some(scannerSlots),
    };
  }

  function scannerSummary(fmt, ble, paths) {
    if (!paths) return {};
    // A confirmed zero releases all scanner numbers, including on older
    // snapshots without a revision. Missing diagnostics alone prove nothing.
    if (ble.state === 'no_scanner' && ble.scanners === 0 &&
        !paths.some(row => row.kind === 'ble_scanner' && row.scope === 'ha')) return { emptyRoster: true };
    if (!['fresh', 'waiting', 'partial'].includes(ble.state)) return {};
    const rows = paths.filter(row => row.kind === 'ble_scanner' && row.scope === 'ha');
    if (!rows.length) return {};
    const subset = scannerSubset(rows);
    const group = subset && scannerGroup(fmt, ble, subset);
    const tx = ble.state === 'fresh' && rows.some(scannerTx);
    if (group) {
      // Only named registrations in this group supplied diagnostics. The
      // anonymous marker describes the roster and never counts as a scanner.
      const coverage = predicate => {
        const reported = subset.filter(predicate).length;
        return reported ? fmt.num(reported) + ' of ' + fmt.num(group.size) : undefined;
      };
      return {
        selection: group.count, group, review: 'group', tx: !group.partial && tx,
        activityCoverage: coverage(scannerActivity), slotCoverage: coverage(scannerSlots),
      };
    }
    const ungrouped = [ble.scanner_group, ble.scanner_groups, ble.scanner_identified, ble.scanner_partial_group]
      .every(value => value === undefined);
    if (ungrouped && subset && Number.isSafeInteger(ble.scanners) && ble.scanners > 0) {
      // The manager's count and roster may disagree. Offer direct links only.
      return individualScannerReports(subset, 'partial', 'Scanner check incomplete');
    }
    // A cache read can end early or lack sources even with a complete
    // registration list. Offer individual readings without fleet totals.
    if (ble.state === 'partial' || rows.some(row => row.state === 'partial')) {
      if (!ungrouped || rows.length !== ble.scanners || !validScannerNames(rows) ||
          rows.some(row => !['reported', 'partial'].includes(row.state))) return { selection: 'Scanner check incomplete' };
      return individualScannerReports(rows, 'list', ble.state === 'partial'
        ? 'Only some Bluetooth reports were checked.'
        : 'Home Assistant couldn’t match every report to a scanner.');
    }
    if (rows.length !== ble.scanners ||
        rows.some(row => !['reported', 'no_selected'].includes(row.state) || !row.source) ||
        new Set(rows.map(row => row.source)).size !== rows.length) return { selection: 'Scanner check incomplete' };
    const selected = rows.filter(row => row.state === 'reported').length;
    const total = fmt.num(rows.length) + (rows.length === 1 ? ' scanner' : ' scanners');
    const selection = !selected && !ble.count ? ''
      : 'Home Assistant used reports from ' + fmt.num(selected) + ' of ' + total;
    // A complete registration list can still contain different capabilities.
    // Keep individual readings reachable without inferring any missing flags.
    const activity = rows.filter(scannerActivity);
    const known = rows.filter(scannerSlots);
    const summary = { selection, tx, slots: known.length > 0 };
    if (ungrouped && validScannerNames(rows)) summary.review = 'list';
    if (activity.length && activity.length < rows.length) {
      summary.activityCoverage = fmt.num(activity.length) + ' of ' + fmt.num(rows.length);
    }
    if (activity.length === rows.length) {
      const scanning = rows.filter(row => row.scan_state === 'scanning').length;
      summary.noneScanning = scanning === 0;
      if (scanning < rows.length) {
        summary.stopped = scanning ? fmt.num(scanning) + ' of ' + fmt.num(rows.length) + ' scanning at last check' : 'None scanning at last check';
      }
      const paused = rows.filter(row => row.scan_state === 'connecting').length;
      if (summary.noneScanning && paused) {
        summary.pause = paused === rows.length
          ? (paused === 1 ? 'The scanner paused' : 'All scanners paused') + ' while connecting.'
          : (paused === 1 ? 'One scanner' : fmt.num(paused) + ' scanners') + ' paused while connecting.';
      }
      const modes = { active: 0, passive: 0 };
      if (summary.review === 'list') {
        for (const row of activity) {
          const mode = runningScanMode(row);
          if (mode) modes[mode]++;
        }
      }
      const knownModes = modes.active + modes.passive;
      const notes = [];
      if (knownModes && knownModes < scanning) notes.push('Mode unknown for ' + fmt.num(scanning - knownModes));
      if (paused) notes.push(fmt.num(paused) + ' paused while connecting');
      summary.activity = {
        value: fmt.num(scanning) + ' of ' + fmt.num(rows.length),
        modes, note: notes.join(' · '),
      };
    }
    if (rows.every(row => typeof row.connectable === 'boolean')) {
      const supported = rows.filter(row => row.connectable);
      let note = supported.length ? 'Free slots aren’t shown.' : '';
      if (known.length) {
        const coverage = fmt.num(known.length) + ' of ' + fmt.num(supported.length);
        const available = known.filter(row => row.free_slots > 0).length;
        note = known.length < supported.length
          ? 'Slot counts reported by ' + coverage + ' connection-capable scanners.'
          : supported.length === 1
            ? fmt.num(known[0].free_slots) + ' of ' + fmt.num(known[0].connection_slots) + ' slots free at last check.'
            : fmt.num(available) + ' of ' + fmt.num(supported.length) + ' had a free slot at last check.';
      }
      summary.connections = {
        value: fmt.num(supported.length) + ' of ' + fmt.num(rows.length), note,
      };
    } else if (known.length) {
      summary.slotCoverage = fmt.num(known.length) + ' of ' + fmt.num(rows.length);
    }
    return summary;
  }

  function unmatchedScannerReports(fmt, ble, scanners, paths) {
    const { unmatched_count: count, unmatched_signal_count: signals } = ble;
    if (count === undefined || !observationRevision(ble.scanner_revision) ||
        !scannerCoverage(ble, scanners.review, scanners.group) || ble.state !== 'fresh' ||
        !boundedInt(count, 1, ble.count) || !boundedInt(signals, 0, count)) return;
    // A rotating group is a subset. Never infer a missing scanner by subtracting
    // its totals from the full cache. Only check the supplied breakdown fits.
    let remaining = ble.count - count, measured = ble.signal_count - signals;
    let uncountedScanners = 0;
    for (const row of paths) {
      if (row.kind !== 'ble_scanner' || row.scope !== 'ha' || !row.source) continue;
      const withSignal = scannerSignalCount(row, ble);
      if (withSignal === undefined) {
        if (row.selected_count !== undefined || row.selected_signal_count !== undefined) return;
        // An unidentified source can hide the per-scanner counts while the
        // list itself is complete. A positive match still needs one report.
        if (row.state === 'reported') uncountedScanners++;
      } else {
        remaining -= row.selected_count;
        measured -= withSignal;
      }
    }
    if (measured < 0 || measured > remaining || remaining < uncountedScanners) return;
    if (!scanners.group && !uncountedScanners && remaining) return;
    const amount = fmt.num(count);
    const signalNote = !signals ? (count === 1 ? 'No signal reading.' : 'None included signal strength.')
      : count === 1 ? 'This report included signal strength.'
      : count === 2 && signals === 2 ? 'Both included signal strength.'
      : (signals === count ? 'All ' : '') + fmt.num(signals) + ' included signal strength.';
    return {
      all: count === ble.count,
      summary: 'No matching scanner for ' + amount + (count === 1 ? ' report' : ' reports'),
      value: amount + ' of ' + fmt.num(ble.count),
      note: signalNote + ' Reports can still count after a scanner disconnects.',
    };
  }

  const hasActivity = row => Number.isFinite(row.wifi) || Number.isFinite(row.ble);

  const localSourceNames = {
    wifi: 'Nearby Wi-Fi', ble: 'Nearby Bluetooth',
    sensor: 'Signal strength sensors', mesh: 'Mesh and Matter diagnostics',
  };

  // Only an anonymous, unchecked placeholder describes a local opt-out.
  // A checked provider or an individual sensor can be disabled independently.
  function sourceOptions(paths, bleState) {
    const labels = new Map(), providers = new Set();
    const wifi = [], ble = [], sensors = [], mesh = [];
    for (const row of paths ?? []) {
      if (row.kind === 'wifi_cache' && row.scope === 'core') wifi.push(row);
      if (row.kind === 'ble_cache' && row.scope === 'ha') ble.push(row);
      if (sensorKind(row) && row.scope === 'ha_entity') sensors.push(row);
      if (row.kind === 'mesh_cache' && row.scope === 'ha_mesh') mesh.push(row);
    }
    const off = rows => rows.length === 1 && rows[0].state === 'disabled' &&
      rows[0].source == null && rows[0].at == null && rows[0].basis == null;
    const localWifi = wifi.length === 1 && (wifi[0].state !== 'disabled' || off(wifi)) ? wifi[0].state : undefined;
    if (localWifi === 'disabled') labels.set(wifi[0], localSourceNames.wifi);
    if (off(ble) && bleState === 'disabled') labels.set(ble[0], localSourceNames.ble);
    const sensor = sensors[0];
    const sensorsOff = off(sensors) && sensor.kind === 'ha_signal' && sensor.selected == null &&
      sensor.waiting_reason == null && sensor.disabled_signal == null && sensor.signal_dbm == null && sensor.signal_db == null;
    if (sensorsOff) labels.set(sensor, localSourceNames.sensor);
    const meshOff = off(mesh) && mesh[0].family === 'mesh' && mesh[0].check_age_s == null;
    if (meshOff) labels.set(mesh[0], localSourceNames.mesh);

    // Matter can report several transports. A single transport cannot
    // establish the state of the entire integration.
    for (const [family] of meshFamilies) {
      const rows = mesh.filter(row => meshIntegration.get(row.family) === meshIntegration.get(family));
      const row = rows[0];
      if (rows.length === 1 && row.family === family && row.source == null && row.basis === 'cache_check' &&
          Number.isFinite(row.at) && row.at > 0 && ['disabled', 'not_configured'].includes(row.state)) providers.add(row);
    }
    let meshSummary = meshOff ? 'Diagnostics are off' : '';
    if (mesh.length === meshFamilies.length && providers.size === mesh.length) {
      const disabled = mesh.filter(row => row.state === 'disabled');
      meshSummary = !disabled.length ? 'No mesh integrations set up'
        : disabled.length === 1 ? meshIntegration.get(disabled[0].family) + ' is disabled' : 'Mesh integrations are disabled';
    }
    return { localWifi, labels, providers, sensorsOff, meshOff, meshSummary };
  }

  function receiverRows(report) {
    if (report?.version !== 1 || !Array.isArray(report.rows)) return null;
    const rows = report.rows.filter(row => row && pathKind.has(row.kind) && pathScope.has(row.scope));
    if (report.rows.length && !rows.length) return null;
    // An ambiguous alias cannot identify a bar or its report, even across a refresh.
    const counts = new Map();
    for (const row of rows) {
      if (trackedSensor(row)) counts.set(row.source, (counts.get(row.source) ?? 0) + 1);
    }
    return rows.map(row => trackedSensor(row) && counts.get(row.source) > 1 ? { ...row, source: null } : row);
  }

  // A measurement can come from a different adapter than the channel chart.
  // Keep the destination stable for value updates, never across replacements.
  const measurementNames = { busy: 'Wi-Fi busy time', noise: 'Wi-Fi noise', signal: 'signal strength', power: 'live RF power' };
  const missingMeasurements = new Intl.ListFormat('en', { type: 'disjunction' });

  // A channel median only describes one unit at one frequency. Otherwise
  // lead to the separate distributions in the adapter inspector.
  function channelMeasurement(fmt, source) {
    const channel = source.channels.length === 1 && source.channels[0];
    if (!channel || !surveyFrequency(channel.frequency_mhz)) {
      return { title: 'Access point signal', reading: 'By channel' };
    }
    const frequency = channel.frequency_mhz;
    const { relative, absolute } = channelLevels(channel);
    if (relative && absolute) return { frequency, title: 'Access point signal', reading: 'dBm and score' };
    if (relative) return { frequency, title: 'Median adapter score', reading: fmt.num(relative.median) + '/100' };
    const median = Number.isFinite(channel.median_dbm);
    const reading = fmt.metricNumber(median ? channel.median_dbm : channel.strongest_dbm) + ' dBm';
    return { frequency, title: median ? 'Median access point signal' : 'Strongest access point signal', reading };
  }

  function measurementTarget(fmt, key, source, ble) {
    if (key === 'power') return { identity: ['power', source.id], label: source.id, target: 'spectrum', reading: 'View spectrum' };
    if (key === 'link') {
      const link = linkKey(source);
      const [name, level, kind] = source.signals[0];
      const chains = kind === 'chain' && source.signals.length > 1;
      return {
        identity: ['link', link, chains ? 'chains' : name], label: linkLabel(link), target: 'wifi-link-table',
        statistic: chains ? '' : name,
        reading: chains ? 'By chain' : fmt.dbm(level),
      };
    }
    if (key === 'signal') {
      return { identity: [source.kind, source.source], label: source.source, target: 'paths-table',
        title: isDbSensor(source) ? 'Relative level' : 'Sensor signal', reading: sensorValue(fmt, source, sensorLevel(source)) };
    }
    if (key === 'scanner') {
      return { identity: [source.kind, source.source, ble.scanners, observationRevision(ble.scanner_revision)],
        label: source.source, target: 'scanner-signal', reading: fmt.metricNumber(source.selected_dbm) + ' dBm' };
    }
    const channel = key === 'channel' ? channelMeasurement(fmt, source) : null;
    const frequency = channel ? channel.frequency : source.surveyReading?.frequency_mhz;
    const context = channel ? [source.channel_revision, frequency, channel.title] : frequency || source.surveyFrequencies;
    return {
      identity: ['wifi', wifiInterfaceKey(source), context],
      label: source.label,
      title: channel?.title,
      reading: channel ? channel.reading : key === 'busy' ? source.busyLabel : source.noiseLabel,
      frequency: frequency ? '(' + fmt.fine(frequency) + ' MHz)' : '',
      target: 'wifi-title',
    };
  }

  function observationModel(fmt, data, evidenceViewer) {
    const wifi = data.wifi_sources.filter(row => row.state === 'fresh' && Number.isFinite(row.count));
    const paths = evidenceViewer ? receiverRows(data.receiver_paths) : null;
    const reports = evidenceViewer ? radioReports(fmt, data) : [];
    const radio = reports.filter(row => row.fresh);
    const mesh = meshReports(fmt, paths);
    const setup = setupReports(fmt, paths);
    const wifiCount = wifi.reduce((sum, row) => sum + row.count, 0);
    const bleCount = bluetoothAddressCount(data.ble);
    const receivers = data.receivers ?? data.power_sources;
    const power = preferredPower(receivers);
    const hasPower = Boolean(power);
    const sensors = [];
    const selectedGaps = [];
    let signalGaps = 0;
    // Both views use the exact same pairs from this snapshot, including after a locale change.
    const comparisons = new Map();
    for (const row of paths ?? []) {
      if (!currentSignal(row)) {
        if (signalGap(row)) {
          signalGaps++;
          if (selectedSensor(row)) selectedGaps.push(row);
        }
        continue;
      }
      if (sensors.length < MAX_SIGNAL_SENSORS) sensors.push(row);
      const pair = sensorComparison(fmt, row, data.at);
      if (pair) comparisons.set(row, pair);
    }
    const observers = wifiObservers(fmt, data.wifi_sources);
    const { adapters, busy, noise, surveySource } = observers;
    const contributions = wifiContributions(wifi, adapters);
    const station = stationModel(data);
    const linkSignal = station.signal;
    const measurements = {
      busy, noise, signal: sensors[0],
      channel: adapters.find(adapter => adapter.state === 'fresh' && adapter.channels.some(channelLevels)),
      link: linkSignal, scanner: paths?.find(scannerSignal),
      power,
    };
    const inventory = adapterInventory(fmt, data.wifi_hardware);
    const scanners = scannerSummary(fmt, data.ble, paths);
    scanners.unmatched = unmatchedScannerReports(fmt, data.ble, scanners, paths);
    const options = sourceOptions(paths, data.ble.state);
    return { wifi, paths, options, localWifi: options.localWifi, reports, radio, mesh, setup, wifiCount, contributions, bleCount, scanners, hasPower, receivers, sensors, signalGaps, selectedGaps, comparisons, measurements, observers, surveySource, linkSignal, station, inventory };
  }

  function overviewGuide(data, model, hasChart, target) {
    // Keep history, partial observations and receiver recovery in the regular view.
    if (target !== 'coverage-title' || hasChart || Object.values(model.measurements).some(Boolean) ||
        model.reports.length || model.receivers.length || data.feed_enabled ||
        data.sweep_sources?.length || data.recent_rises?.length || data.receiver_health?.state === 'disabled') return;
    if (model.options.labels.size === 4 && !data.wifi_sources.length) return 'disabled';

    // A channel check alone cannot tell whether another driver path saw an adapter.
    const [local] = data.wifi_sources;
    if (model.localWifi === 'no_interface' && data.wifi_sources.length === 1 &&
        local.state === 'no_interface' && !local.interfaces?.length &&
        data.wifi_hardware?.state === 'not_reported' && data.wifi_hardware.interfaces?.state === 'no_interface' &&
        data.wifi_link?.state === 'no_interface' && !data.wifi_link.links?.length &&
        (data.ble.state === 'no_scanner' || data.ble.state === 'not_setup') &&
        !data.ble.scanners && !model.paths.some(row => row.kind === 'ble_scanner')) return 'adapters';
  }

  function activityMessage(online, model, ble, cache) {
    if (!online) return ['Waiting for readings', 'The chart will return when the panel receives new readings.'];
    if (model.wifi.length || Number.isFinite(model.bleCount)) {
      return ['Waiting for activity history', 'Check Sources for the latest count. The chart fills in as readings arrive.'];
    }
    if (model.observers.radioSource || model.surveySource || model.linkSignal || model.station.detail || model.observers.settingsSource || model.observers.queueSource) {
      return ['No activity history yet', 'History starts when Home Assistant has Wi-Fi results or Bluetooth addresses to count.'];
    }
    if (cache === 'waiting') return ['Checking Wi-Fi', 'Home Assistant hasn’t checked for saved Wi-Fi results yet.'];
    if (cache === 'no_recent') {
      return ['Waiting for Wi-Fi results', 'Home Assistant checks saved results without starting a scan. None are recent enough to show.'];
    }
    if (cache === 'disabled' && ble.state === 'disabled') {
      return ['Nearby activity', 'Turn on Nearby Wi-Fi or Nearby Bluetooth to see activity here.', true];
    }
    if (cache === 'disabled') return ['Add Wi-Fi to the chart', 'Turn on Nearby Wi-Fi to include saved results from this host.', true];
    if (cache === 'no_interface') {
      const checked = model.station.rows.some(row => row.relay === null);
      return ['No local channel results', checked
        ? 'Open Sources to check the local Wi-Fi links.'
        : 'Check that Home Assistant can see your Wi-Fi adapter and that Wi-Fi is on.'];
    }
    if (cache === 'no_iw') return ['Wi-Fi reader unavailable', 'Home Assistant couldn’t use the Linux driver directly. The fallback tool, iw, is missing.'];
    if (cache === 'unsupported') return ['Local Wi-Fi needs Linux', 'Home Assistant can still display Wi-Fi reports from a relay.'];
    if (cache === 'stale' || cache === 'unavailable') {
      return ['No recent Wi-Fi count', 'Open Sources to check when Home Assistant last read the Wi-Fi results.'];
    }
    if (model.inventory.primary && !cache) {
      return ['No recent counts', 'The driver lists what each adapter supports. Activity history needs saved Wi-Fi results or a Bluetooth count.'];
    }
    if (ble.state === 'no_scanner') return ['No Bluetooth scanner', 'Check your adapters or proxies under Settings → Connectivity → Bluetooth → Adapters.'];
    if (ble.state !== 'disabled') return ['No recent counts', bluetoothStatus(ble)];
    return ['No recent counts', 'Open Sources to check Wi-Fi, or turn on Nearby Bluetooth in Settings.'];
  }

  const wifiResultCount = (fmt, count) => fmt.num(count) + (count === 1 ? ' saved Wi-Fi result' : ' saved Wi-Fi results');
  const addressCount = (fmt, count) => fmt.num(count) + (count === 1 ? ' address' : ' addresses');

  function nearbySummary(fmt, data, model) {
    const wifi = model.wifi.length > 0;
    const bluetooth = Number.isFinite(model.bleCount);
    const noneScanning = bluetooth && model.scanners.noneScanning;
    const pause = model.scanners.pause;
    const status = 'No Bluetooth scanning at last check';
    const period = rebuildingBluetooth(data.ble) ? 'since the last reset' : 'in the last minute';
    if (!wifi && noneScanning) {
      if (model.bleCount === 0) return [status, [pause, 'No Bluetooth addresses seen ' + period + '.'].filter(Boolean).join(' '), 'quiet'];
      return ['Recent Bluetooth reports', (pause || 'No scans were in progress at the last check.') + ' Saved reports stay visible until they expire.', 'quiet'];
    }
    const title = wifi && bluetooth && !noneScanning ? 'Wi-Fi and Bluetooth' : wifi ? 'Wi-Fi' : 'Bluetooth';
    if ((wifi && model.wifiCount === 0) || (bluetooth && !noneScanning && model.bleCount === 0)) {
      const counts = [];
      if (wifi) counts.push(wifiResultCount(fmt, model.wifiCount));
      if (noneScanning) counts.push(status);
      else if (bluetooth) counts.push(addressCount(fmt, model.bleCount) + ' ' + period);
      return [title + ' counts', counts.join(' · '), 'quiet'];
    }
    const notes = [];
    if (wifi) notes.push(model.wifi.length > 1 || model.contributions.length > 1
      ? 'Wi-Fi results can include the same access point more than once.'
      : 'Wi-Fi uses saved results.');
    if (noneScanning) {
      notes.push(status + '.');
      if (pause) notes.push(pause);
    } else if (bluetooth) notes.push('Bluetooth counts addresses seen ' + period + '.');
    return [title + ' activity', notes.join(' '), 'quiet'];
  }

  function recordedSurvey(data) {
    return data.sweep || data.sweep_sources?.some(row => row.state === 'fresh');
  }

  const surveyStatus = ['Recorded survey only', 'This recording can’t trigger live alerts.', 'quiet'];

  function signalSummary(fmt, data, model) {
    if (data.alarm === true) {
      const elevated = data.power_sources.filter(row => row.state === 'elevated');
      const source = elevated.length === 1 ? elevated[0].id : elevated.length ? `${elevated.length} receivers` : 'A receiver';
      return ['Sustained power rise', `${source} measured a sustained increase. Its cause is unknown.`, 'warning'];
    }
    const limits = 'Alerts cover only the frequencies your receivers measure.';
    if (data.alarm === false) {
      const monitored = data.power_sources.filter(row => row.state === 'observing' || row.state === 'candidate').length;
      const total = model.receivers.length;
      const checking = data.power_sources.some(row => row.state === 'candidate');
      const coverage = monitored && monitored < total
        ? `${fmt.num(monitored)} of ${fmt.num(total)} receivers can trigger alerts.` : '';
      if (checking) return ['Checking a possible rise',
        [coverage, 'Power increased. More readings will show whether it lasts.'].filter(Boolean).join(' '), 'quiet'];
      return ['No sustained rise in power', coverage
        ? coverage + ' Each needs recent readings and a baseline.' : limits, 'active'];
    }
    if (model.hasPower) return ['Learning the usual power level', 'Alerts start once a receiver has enough readings to compare.', 'quiet'];
    return null;
  }

  function activitySummary(fmt, data, model, outages) {
    const { sensors, mesh, setup } = model;
    const sensorCount = sensors.length;
    if (model.wifi.length || model.bleCount > 0) return nearbySummary(fmt, data, model);
    if (recordedSurvey(data)) return surveyStatus;
    if (sensorCount) {
      const summary = sensorCount === 1 ? '1 signal sensor is reporting' : fmt.num(sensorCount) + ' signal sensors are reporting';
      return [summary, sensors.some(isDbSensor)
        ? 'For dB readings, a higher value can mean more gain or more loss.'
        : 'On the same sensor, −60 dBm is stronger than −80 dBm.', 'quiet'];
    }
    if (model.observers.radioSource) return ['Wi-Fi radio timing available', 'These times cover the whole radio, including scans started by other apps.', 'quiet'];
    if (model.surveySource) {
      const reading = model.surveySource;
      const detail = reading.measuredBusy ? 'The percentage shows how much of the time your adapter sensed activity on this channel.'
        : reading.channelBusy?.length ? 'Each percentage shows how often your adapter sensed activity while it was on that channel.'
        : reading.airtimeChannels ? 'Choose a frequency to see how the adapter spent its time there.'
        : reading.busyChannels && !reading.noiseLabel ? 'Open the Wi-Fi adapter to see what’s missing on each channel.'
        : reading.airtime ? 'Airtime measures how long your adapter spent on each activity.'
        : 'The noise floor tells you how much background noise your adapter picked up.';
      return ['Wi-Fi channel readings', detail, 'quiet'];
    }
    if (model.linkSignal?.relay) return ['Wi-Fi signal from a relay', 'The relay shows when it checked the link. The signal reading may be older. This is not a spectrum measurement.', 'quiet'];
    if (model.linkSignal) return ['Local Wi-Fi signal', 'Home Assistant shows when it checked the link. The signal reading may be older. This is not a spectrum measurement.', 'quiet'];
    if (model.station.detail) {
      const row = model.station.detail;
      return [row.relay ? 'Wi-Fi report from a relay' : 'Local Wi-Fi connection',
        row.estimate ? 'The estimate is for sending data to your Wi-Fi access point. Internet speeds can be slower.'
          : hasBitrate(row) ? 'Link rates describe the Wi-Fi connection to your access point. Internet speeds can be slower.'
          : row.rates.length ? 'The adapter reported how it encodes data but didn’t give a link rate.'
          : row.cached ? 'The adapter saved a reading for this access point. The signal can be older than the entry.'
          : row.counters ? 'These readings cover one connection. The adapter didn’t report signal strength.'
          : row.connected ? 'The adapter reports how long it’s been connected to the access point. Sleep time may be excluded.'
          : row.idle ? 'Idle time shows how long it’s been since the adapter sent or received data.'
          : row.beaconTu || row.dtim ? 'The adapter reports the beacon schedule. It doesn’t tell us how often your devices wake up.'
          : row.weight ? 'The adapter uses this weight to schedule traffic. It doesn’t tell you how much airtime the link used.'
          : row.trafficIds.length ? 'Open Traffic by ID to see how your adapter counts data on this link.'
          : 'These are the Wi-Fi options the adapter reports as enabled.', 'quiet'];
    }
    if (model.radio.length) return ['External radio readings', 'These readings describe individual radio links. Check the time of each report before comparing them.', 'quiet'];
    if (mesh.length) {
      if (outages.size === 1) {
        const issue = outages.values().next().value;
        return ['Check ' + issue.integration, issue.detail + ' Other reports are still available.', 'quiet'];
      }
      if (outages.size) return [fmt.num(outages.size) + ' reports unavailable', 'You can still check the other devices.', 'quiet'];
      return ['Saved device reports', 'Home Assistant checks for updates every 30 seconds.', 'quiet'];
    }
    if (setup.length) {
      const failures = new Set(setup.filter(hasEntryError).map(row => meshIntegration.get(row.family)));
      const title = failures.size > 1 ? 'Check ' + fmt.num(failures.size) + ' integrations'
        : failures.size ? 'Check ' + failures.values().next().value : 'No recent mesh readings';
      return [title, '', 'quiet'];
    }
    if (model.bleCount === 0) return nearbySummary(fmt, data, model);
    if (model.scanners.noneScanning) return ['No Bluetooth scanning at last check', model.scanners.pause || 'Scanning may have paused briefly. Check the next update.', 'quiet'];
    const count = model.inventory.ids.size;
    const adapterTitle = count > 1 ? fmt.num(count) + ' Wi-Fi adapters found'
      : count === 1 ? 'Wi-Fi adapter found' : 'Wi-Fi settings available';
    if (model.inventory.primary === 'bands' && (model.observers.settingsSource || model.observers.queueSource)) {
      return [adapterTitle, 'No recent channel readings. You can still check the adapter settings.', 'quiet'];
    }
    if (model.inventory.primary === 'queues') return ['Wi-Fi transmit queues', 'Your driver reported queue details without a list of channels.', 'quiet'];
    if (model.inventory.primary === 'radios') return [adapterTitle, 'The driver listed individual radios without a channel list.', 'quiet'];
    if (model.inventory.primary === 'antennas') return [adapterTitle, 'The driver reported antenna settings but didn’t list any frequencies.', 'quiet'];
    if (model.inventory.primary === 'roles') return [adapterTitle, 'The driver listed supported Wi-Fi roles but didn’t report any channels.', 'quiet'];
    if (model.observers.settingsSource && !model.observers.settingsSource.settings.power) {
      return ['Wi-Fi channel settings available', 'The driver reports which channel the adapter is using.', 'quiet'];
    }
    if (model.observers.settingsSource) return ['Wi-Fi transmit power setting', 'The driver can report this setting even when the radio is idle.', 'quiet'];
    if (model.observers.queueSource) return ['Wi-Fi transmit queue', 'Open Wi-Fi to see what the driver reported about outgoing traffic.', 'quiet'];
    if (model.inventory.primary) return [adapterTitle, 'These settings don’t show channel activity or tell you where you can transmit.', 'quiet'];
    if (model.selectedGaps.length) return ['No recent signal readings', 'Readings return when Home Assistant receives a fresh report.', 'quiet'];
    if (data.receiver_health?.state === 'disabled') {
      return ['Receiver reports paused', 'External reports are off. Your sender may still be running.', 'quiet'];
    }
    if (data.feed_enabled || model.receivers.length) {
      const recovery = powerRecovery(model.receivers, '', data.feed_enabled, fmt);
      return [recovery.title, recovery.message, 'quiet'];
    }
    if (data.ble.state === 'disabled' && model.localWifi === 'disabled') {
      return ['Nearby monitoring is off', '', 'quiet'];
    }
    return ['No recent radio readings', 'Check Sources to see what Home Assistant can read.', 'quiet'];
  }
  // Compare with the snapshot, never the browser clock. Check ages can also
  // come directly from Home Assistant's monotonic clock.
  const ageUnits = [[86400, 'd'], [3600, 'h'], [60, 'min'], [1, 's']];
  function age(at, now, label = '', { axis = false } = {}) {
    if (!Number.isFinite(at) || !Number.isFinite(now)) return axis ? '—' : 'Time unknown';
    if (at > now) return axis ? 'Later' : 'Timestamp is ahead of Home Assistant';
    const seconds = Math.round(now - at);
    if (!Number.isSafeInteger(seconds)) return axis ? '—' : 'Time unknown';
    const prefix = label ? label + ' ' : '';
    if (!seconds) return prefix + 'just now';
    return prefix + durationText(seconds, { axis }) + ' ago';
  }
  function durationText(seconds, { axis = false, fmt } = {}) {
    if (!seconds) return fmt ? fmt.num(0) + ' s' : '0 s';
    const parts = [];
    let left = seconds;
    for (const [size, unit] of ageUnits) {
      const count = Math.floor(left / size);
      if (count) parts.push((fmt ? fmt.num(count) + ' ' : count + ' ') + unit);
      if (axis && count) break;
      left %= size;
    }
    return parts.join(' ');
  }
  const columnStart = (column, bins, columns) => Math.floor(column * bins / columns);
  function columnPeak(values, column, columns) {
    const start = columnStart(column, values.length, columns);
    const end = columnStart(column + 1, values.length, columns);
    let peak = start;
    for (let i = start + 1; i < end; i++) if (values[i] > values[peak]) peak = i;
    return peak;
  }

  function columnPower(values, column, columns) {
    return values[columnPeak(values, column, columns)];
  }
  // Merge only adjacent cells of the same color within one report. Picking
  // still reads the original bins, even when a whole row is one rectangle.
  function waterfallPaths(rows, columns, g, lo, hi) {
    const dx = (g.r - g.l) / columns;
    const dy = (g.b - g.t) / rows.length;
    const height = (dy + .15).toFixed(2);
    const starts = Array.from({ length: columns }, (_, i) => (g.l + i * dx).toFixed(2));
    const widths = Array.from({ length: columns + 1 }, (_, count) => (count * dx + .15).toFixed(2));
    const paths = palette.map(() => []);
    const colorAt = (row, column) => {
      const value = columnPower(row.values_db, column, columns);
      const level = Math.floor((value - lo) / (hi - lo) * palette.length);
      return Math.min(palette.length - 1, Math.max(0, level));
    };
    for (const [j, row] of rows.entries()) {
      const top = (g.t + j * dy).toFixed(2);
      let start = 0, color = colorAt(row, 0);
      for (let i = 1; i <= columns; i++) {
        const next = i < columns ? colorAt(row, i) : -1;
        if (next === color) continue;
        const width = widths[i - start];
        paths[color].push(`M${starts[start]},${top}h${width}v${height}h-${width}z`);
        start = i;
        color = next;
      }
    }
    return paths.map((segments, i) => svg('path', { class: 'heat', fill: palette[i], d: segments.join('') }));
  }

  const plotFont = chart => chart.clientWidth && parseFloat(chart.ownerDocument.defaultView.getComputedStyle(chart).fontSize) || 12;
  function geometry(chart, h, left = 44, font = plotFont(chart)) {
    const w = chart.clientWidth || 760;
    const l = Math.min(Math.ceil(left * font / 12), w - 24);
    const t = Math.max(12, font);
    return { l, r: w - 13, t, b: Math.max(h - 25, t + Math.ceil(5.5 * font)), w, font };
  }
  // Align the power trace and waterfall even when the time labels need two lines.
  function powerGeometry(chart, height, font = plotFont(chart)) {
    const wrapAge = chart.clientWidth > 0 && chart.clientWidth < 24 * font;
    return { ...geometry(chart, height, wrapAge ? 48 : 74, font), wrapAge };
  }
  // Keep the hit area with the drawn marks so a cleared plot cannot be picked.
  function plotTarget(chart, g) {
    chart.append(svg('rect', {
      class: 'plot-target', x: g.l, y: g.t, width: g.r - g.l, height: g.b - g.t,
      fill: 'transparent', cursor: 'crosshair',
    }));
  }

  function plotPoint(event) {
    const chart = event.currentTarget;
    if (event.button !== 0 || chart.closest('[hidden]')) return;
    const target = chart.querySelector('.plot-target');
    if (!target) return;
    const matrix = chart.getScreenCTM();
    if (!matrix) return;
    const screen = chart.createSVGPoint();
    screen.x = event.clientX;
    screen.y = event.clientY;
    const point = screen.matrixTransform(matrix.inverse());
    const x = (point.x - Number(target.getAttribute('x'))) / Number(target.getAttribute('width'));
    const y = (point.y - Number(target.getAttribute('y'))) / Number(target.getAttribute('height'));
    if (x >= 0 && x <= 1 && y >= 0 && y <= 1) return { x, y };
  }

  const xAt = (g, proportion) => g.l + (g.r - g.l) * proportion;
  const yAt = (g, proportion) => g.b - (g.b - g.t) * proportion;

  // Measure the localized strings together. A wider unit or font can make even
  // three labels too many. Keep the plot and its pointer target in the same units.
  function horizontalAxis(chart, g, format) {
    // A long first label can extend under the bottom value on the vertical scale.
    const y = g.b + Math.ceil(1.6 * g.font);
    const ticks = [];
    for (const f of [0, .25, .5, .75, 1]) {
      const label = format(f);
      if (!label) continue;
      const x = xAt(g, f);
      const node = svg('text', { class: 'axis-label', x, y,
        'text-anchor': f === 0 ? 'start' : f === 1 ? 'end' : 'middle' }, label);
      ticks.push({ f, x, node, label });
    }
    chart.append(...ticks.map(tick => tick.node));
    const gap = Math.max(8, g.font * .7);
    for (const tick of ticks) {
      const width = tick.node.getComputedTextLength?.() || tick.label.length * g.font * .65;
      const offset = tick.f === 0 ? 0 : tick.f === 1 ? width : width / 2;
      tick.left = tick.x - offset;
      tick.right = tick.left + width;
    }
    const fits = list => list.every((tick, i) => !i ||
      (tick.label !== list[i - 1].label && tick.left >= list[i - 1].right + gap));
    let visible = ticks;
    if (!fits(visible)) visible = ticks.filter(tick => tick.f !== .25 && tick.f !== .75);
    if (!fits(visible)) visible = visible.filter(tick => tick.f !== .5);
    for (const tick of ticks) if (!visible.includes(tick)) tick.node.remove();

    // Two long endpoints get separate lines rather than losing significant digits.
    let height = y + Math.ceil(g.font * .55);
    if (!fits(visible)) {
      const line = Math.ceil(g.font * 1.5);
      visible[1].node.setAttribute('y', y + line);
      height += line;
    }
    for (const { node, x, left, right } of visible) {
      if (right > g.w - 2) node.setAttribute('x', x - (right - g.w + 2));
      else if (left < 2) node.setAttribute('x', x + (2 - left));
    }
    chart.setAttribute('viewBox', `0 0 ${g.w} ${height}`);
    chart.setAttribute('height', height);
  }

  function grid(chart, g, yLabel, xLabel) {
    for (const fraction of [0, 0.25, 0.5, 0.75, 1]) {
      const y = yAt(g, fraction);
      chart.append(svg('line', { class: 'gridline', x1: g.l, x2: g.r, y1: y, y2: y }));
      chart.append(svg('text', { x: g.l - 5, y: y + g.font / 3, 'text-anchor': 'end' }, yLabel(fraction)));
    }
    horizontalAxis(chart, g, xLabel);
  }

  // Match build_snapshot's automatic receiver priority, retaining source order on ties.
  function preferredPower(sources) {
    for (const state of ['elevated', 'candidate', 'observing', 'learning']) {
      const current = sources.find(row => row.state === state);
      if (current) return current;
    }
  }

  // A watch entry alone carries no power data. Keep the reported rows first
  // so automatic selection continues to match Core on equal priority.
  const pendingReceivers = new Map([
    ['waiting', 'Waiting for first report'],
    ['missing', 'No report received'],
    ['disabled', 'Reports paused'],
  ]);

  const watchOptionLabels = new Map([
    ['waiting', 'Waiting'],
    ['missing', 'Missing'],
    ['disabled', 'Reports paused'],
  ]);

  // Keep the offer tied to an expected ID. A reported power row alone
  // must never supply a settings action or the target of an ID comparison.
  const watchIssue = Symbol('watchIssue');

  function receiverRoster(data) {
    const rows = new Map(data.power_sources.map(row => [row.id, row]));
    const health = data.receiver_health;
    const expected = health?.receivers ?? [];
    const complete = health?.expected === expected.length && boundedInt(expected.length, 1, 8) &&
      expected.every(row => radioID(row.id)) && new Set(expected.map(row => row.id)).size === expected.length;
    const paused = complete && health.state === 'disabled' && data.feed_enabled === false &&
      !rows.size && expected.every(row => row.state === 'disabled');
    const fault = complete && health.state === 'fault' && health.fault === true && data.feed_enabled === true;
    for (const { id, state } of expected) {
      if (rows.has(id) || !pendingReceivers.has(state)) continue;
      const pending = { id, state };
      if (paused) pending[watchIssue] = { paused: true };
      // Only flag a unique pair. Case is significant and either ID can be intentional.
      if (fault && state === 'missing') {
        pending[watchIssue] = { id };
        const sameSpelling = row => radioID(row.id) && row.id.toLowerCase() === id.toLowerCase();
        const matches = data.power_sources.filter(sameSpelling);
        if (matches.length === 1 && expected.filter(sameSpelling).length === 1 && preferredPower(matches)) {
          pending[watchIssue].caseMatch = matches[0].id;
        }
      }
      rows.set(id, pending);
    }
    return [...rows.values()];
  }

  function pendingReceiver(sources) {
    return sources.find(row => row.state === 'missing') ?? sources.find(row => pendingReceivers.has(row.state));
  }

  function receiverMessage(fmt, health) {
    if (!health?.expected) return '';
    if (health.state === 'disabled') return 'Receiver alerts are paused because external reports are off.';
    if (health.expected === 1 && health.receivers?.length === 1) {
      const [{ id, state }] = health.receivers;
      if (state === 'waiting') return `Waiting for the first report from ${id}.`;
      if (state === 'missing') return `No reports from ${id} yet.`;
      if (state === 'stale') return `Reports from ${id} are out of date.`;
      if (state === 'reporting') return `${id} is reporting.`;
      return `No status available for ${id}.`;
    }
    const count = `${fmt.num(health.reporting)} of ${fmt.num(health.expected)} expected receivers ${health.reporting === 1 ? 'is' : 'are'} reporting.`;
    return health.state === 'waiting' ? count + ' Waiting for the first reports.' : count;
  }

  function receiverAdvice(row) {
    if (row.state === 'waiting') return `Waiting for ${row.id} to send its first report after startup or reload.`;
    const match = row[watchIssue]?.caseMatch;
    if (match) return `Home Assistant expects “${row.id}”. The sender reports as “${match}”. If it’s the same receiver, match the capitalization.`;
    if (row.state === 'missing') return `Check that the sender is running. Its ID must match “${row.id}” exactly.`;
    if (row.state === 'disabled') return 'Reports are paused. The sender may still be running.';
  }

  function showReceiverIDs(container, expected, actual) {
    // Keep an unchanged comparison intact between polls, including any text selection.
    const values = container.querySelectorAll('dd');
    if (values[0]?.textContent === expected && values[1]?.textContent === actual) return;
    const list = element('dl', '');
    for (const [label, id] of [['Expected ID', expected], ['Sender ID', actual]]) {
      const value = element('dd', '');
      value.dir = 'ltr';
      let start = 0;
      for (let i = 1; i <= id.length; i++) {
        const differs = expected[start] !== actual[start];
        if (i < id.length && differs === (expected[i] !== actual[i])) continue;
        const part = id.slice(start, i);
        value.append(differs ? element('mark', part) : part);
        start = i;
      }
      list.append(element('dt', label), value);
    }
    container.replaceChildren(list, element('p', 'If this is the same receiver, match the capitalization in “Receiver IDs to watch”.'));
  }

  function peakIndex(frame) {
    return Math.max(0, Math.round((frame.peak_hz - frame.start_hz) / frame.step_hz));
  }

  function traceBaseline(frame) {
    const values = frame.baseline_db;
    return Array.isArray(values) && values.length === frame.values_db.length && values.every(Number.isFinite)
      ? values : null;
  }

  // Subtracting two levels in the supported −250 to 100 range can round
  // an exact tenth just below 0.1 (for example, −73.1 minus −73).
  const belowTenth = delta => .1 - Math.abs(delta) > 250 * Number.EPSILON;
  const dbAmount = (fmt, delta) => belowTenth(delta) ? 'less than ' + fmt.num(.1) : fmt.num(Math.abs(delta));

  function waterfallGapTimes(frame, newestFirst) {
    // Only explicit sequence gaps with an unambiguous report time can be pinned.
    if ((frame.capture_mode != null && frame.capture_mode !== 'continuous') ||
        newestFirst[0]?.at !== frame.measured_at ||
        !newestFirst.every((row, i) => Number.isFinite(row.at) && (!i || row.at < newestFirst[i - 1].at))) return [];
    return newestFirst.filter(row => row.values_db.length === frame.values_db.length &&
      boundedInt(row.missing_before, 1, Number.MAX_SAFE_INTEGER)).map(row => row.at);
  }

  function waterfallChange(fmt, frame, row, bin) {
    const latest = frame.waterfall.at(-1);
    // Compare the same bin within this track, never a grouped column maximum.
    if (!row || latest.at !== frame.measured_at || row.at >= latest.at ||
        row.values_db.length !== frame.values_db.length || latest.values_db.length !== frame.values_db.length ||
        latest.values_db[bin] !== frame.values_db[bin]) return '';
    const delta = frame.values_db[bin] - row.values_db[bin];
    if (!Number.isFinite(delta)) return '';
    if (!delta) return 'Same mean power as the latest report';
    if (belowTenth(delta)) return 'Within ' + fmt.num(.1) + ' dB of the latest mean';
    return 'Latest mean is ' + fmt.num(Math.abs(delta)) + (delta > 0 ? ' dB higher' : ' dB lower');
  }

  function baselineComparison(fmt, mean, reference) {
    if (!Number.isFinite(mean) || !Number.isFinite(reference)) return '';
    const delta = mean - reference;
    if (!delta) return 'at baseline';
    return `${dbAmount(fmt, delta)} dB ${delta > 0 ? 'above' : 'below'} baseline`;
  }

  function baselineProgress(fmt, source, frame) {
    if (source?.state !== 'learning') return null;
    // Older detail responses used a fixed eight-report baseline. Overview never guesses.
    const target = frame?.baseline_target ?? source.baseline_target ?? (frame ? 8 : null);
    const count = source.baseline_frames;
    if (!Number.isSafeInteger(target) || !boundedInt(count, 1, target - 1)) return null;
    return { count, target, label: fmt.num(count) + ' of ' + fmt.num(target) + ' reports' };
  }

  // Keep the changing count outside the live region that explains a reset.
  function showBaselineProgress(anchor, progress, id) {
    const next = anchor.nextElementSibling;
    let bar = next?.localName === 'progress' ? next : null;
    if (!progress) {
      bar?.remove();
      return;
    }
    if (!bar) {
      bar = document.createElement('progress');
      anchor.after(bar);
    }
    const label = 'Learning the usual power level for ' + id;
    if (bar.getAttribute('aria-label') !== label) bar.setAttribute('aria-label', label);
    if (bar.max !== progress.target) bar.max = progress.target;
    if (bar.value !== progress.count) bar.value = progress.count;
    if (bar.getAttribute('aria-valuetext') !== progress.label) bar.setAttribute('aria-valuetext', progress.label);
  }

  const baselineReasons = new Map([
    ['grid', 'The measured frequencies changed.'],
    ['unit', 'The power unit changed.'],
    ['session', 'A new capture session started.'],
    ['reference', 'The reported power reference changed.'],
    ['capture', 'The capture details changed.'],
    ['continuity', 'Monitoring was interrupted.'],
    ['expired', 'The previous reading expired.'],
  ]);

  function emptyEvents(data, sources) {
    if (data.alarm === true) return 'Power is elevated now. There’s no saved event to review.';
    if (data.alarm === false) return 'No sustained increases since startup on the frequencies your receivers monitor.';
    if (sources.some(row => row.state === 'learning')) return 'Your receiver is learning the usual power level before it can detect an increase.';
    if (data.feed_enabled === false) return 'External reports are off. Connect a spectrum receiver to record sustained increases in power.';
    const pending = pendingReceiver(sources);
    if (pending) return receiverAdvice(pending);
    if (sources.some(row => row.state === 'stale')) return 'Power readings are out of date. Check that the receiver is connected and its sender is running.';
    if (data.feed_enabled) return 'Waiting for power readings. Check that your sender is running.';
    return 'No recent power readings. Receiver status is unknown.';
  }

  function powerRecovery(sources, selected, enabled, clock) {
    const pinned = sources.find(row => row.id === selected);
    const current = preferredPower(sources);
    const alternative = selected && preferredPower(sources.filter(row => row.id !== selected));
    if (selected) {
      let message;
      if (!pinned) {
        message = `${selected} is no longer listed.`;
      } else if (pendingReceivers.has(pinned.state)) {
        message = receiverAdvice(pinned);
      } else if (pinned.state === 'stale') {
        message = Number.isFinite(pinned.measured_at)
          ? `${selected} last measured power on ${clock.stamp(pinned.measured_at)}.`
          : `No measurement time is available for ${selected}.`;
      } else {
        message = `Waiting for current readings from ${selected}.`;
      }
      if (!alternative && (!pinned || pinned.state === 'stale')) {
        message += ' Check that the sender is running and connected.';
      }
      const title = pinned?.state === 'stale' ? 'Readings are out of date'
        : pendingReceivers.get(pinned?.state) ?? 'No current reading';
      // The named shortcut can inspect a possible match. Automatic selection
      // still follows the highest-priority reading and never edits the watch.
      const watch = pinned?.[watchIssue];
      return { title, message, alternative: watch?.caseMatch ?? alternative?.id, preview: !current, watch };
    }
    if (current) return { title: 'Waiting for receiver details', message: 'Waiting for the next receiver update.' };
    const expected = pendingReceiver(sources);
    if (expected) return { title: pendingReceivers.get(expected.state), message: receiverAdvice(expected), preview: true, watch: expected[watchIssue] };
    if (sources.some(row => row.state === 'stale')) {
      return { title: 'No recent power readings', message: 'Check the receiver and its connection.', preview: true };
    }
    if (enabled) {
      return { title: 'Waiting for the first reading', message: 'Check that your sender uses the Home Assistant address and access key you set up.', preview: true };
    }
    return { title: enabled === false ? 'Receiver reports are off' : 'No live readings yet', message: 'You can still check Wi-Fi, Bluetooth and sensor readings without a spectrum receiver.', preview: true, setup: true };
  }

  function receiverOptions(sources, pinned, labels) {
    const options = sources.map(s => [s.id, `${s.id} · ${labels?.get(s.state) ?? stateName(s.state)}`]);
    if (pinned && !sources.some(row => row.id === pinned)) options.unshift([pinned, `${pinned} · Unavailable`]);
    return options;
  }

  // Match Sweep.from_json's merged bands in one pass. A partial reply
  // must not offer an empty frequency range or hide the receiver list.
  function hasSurveyBins({ bands_hz: bands, segments }) {
    if (!Array.isArray(bands) || !Array.isArray(segments) || !segments.length) return false;
    let band = -1, edge = -Infinity, previousStart = -Infinity;
    for (const part of segments) {
      if (!Array.isArray(part)) return false;
      const [start, end, , values] = part;
      if (!Number.isFinite(start) || !Number.isFinite(end) || start < previousStart || start >= end ||
          !Array.isArray(values) || !values.length) return false;
      previousStart = start;
      if (start > edge) {
        if (band >= 0 && bands[band][1] !== edge) return false;
        band++;
        if (!Array.isArray(bands[band]) || bands[band][0] !== start) return false;
      }
      edge = Math.max(edge, end);
    }
    return band === bands.length - 1 && bands[band][1] === edge;
  }

  // Older servers send both charts. Expose only the requested workspace and
  // never display a different receiver under an explicit selection.
  function selectedSnapshot(data, view, powerId, surveyId) {
    const { power, sweep, ...summary } = data;
    const valid = (detail, sources, requested) => detail && (!requested || detail.id === requested) &&
      detail.state !== 'stale' && !sources?.some(row => row.id === detail.id && row.state === 'stale');
    summary.receivers = receiverRoster(data);
    if (view === 'power') {
      const row = summary.receivers.find(source => source.id === power?.id);
      summary.power = !pendingReceivers.has(row?.state) && valid(power, summary.receivers, powerId) ? power : null;
    }
    if (view === 'survey') summary.sweep = valid(sweep, data.sweep_sources, surveyId) && hasSurveyBins(sweep) ? sweep : null;
    return summary;
  }

  function surveyRecovery(sources, requested, enabled, clock) {
    const pinned = sources.find(row => row.id === requested);
    const fresh = sources.filter(row => row.state === 'fresh' && row.id !== requested);
    // Match SweepFeed.detail's (measurement time, source ID) priority.
    const alternative = requested && fresh.reduce((best, row) => {
      if (!best) return row;
      const time = Number.isFinite(row.measured_at) ? row.measured_at : -Infinity;
      const latest = Number.isFinite(best.measured_at) ? best.measured_at : -Infinity;
      return time > latest || (time === latest && row.id > best.id) ? row : best;
    }, null);
    let message;
    if (requested && !pinned) {
      message = `${requested} is no longer listed.`;
    } else if (pinned?.state === 'stale') {
      message = `The survey from ${requested} is out of date.`;
      if (Number.isFinite(pinned.measured_at)) message += ` It ended on ${clock.stamp(pinned.measured_at)}.`;
    } else if (pinned || fresh.length) {
      message = pinned ? `Waiting for survey details from ${requested}.` : 'Waiting for the next survey update.';
    } else if (sources.some(row => row.state === 'stale')) {
      message = 'The last survey is out of date.';
    } else if (enabled) {
      message = 'Waiting for your receiver to send a SigMF capture, sweep or survey.';
    } else {
      message = 'To receive surveys, turn on “Allow external receiver reports” in Settings.';
    }
    let next;
    if (alternative) {
      if (fresh.length > 1) next = `${clock.num(fresh.length)} other receivers have current surveys.`;
    } else if (requested && (!pinned || pinned.state === 'stale')) {
      next = 'Waiting for a new report from this receiver.';
    } else if (!requested && !fresh.length && sources.some(row => row.state === 'stale')) {
      next = 'Import a recent capture or sweep.';
    }
    return { message: next ? [message, next].join(' ') : message, alternative: alternative?.id };
  }

  // Lay out complete quantities. Keep punctuation in text alternatives and copied text.
  function chartReading(node, frequency, fields) {
    const parts = fields.filter(Boolean);
    const text = parts.join(' · ');
    if (node.textContent !== text) {
      const row = [];
      for (const part of parts) {
        if (row.length) {
          const separator = element('span', ' · ');
          separator.className = 'separator';
          row.push(separator);
        }
        row.push(element(part === frequency ? 'strong' : 'span', part));
      }
      node.replaceChildren(...row);
    }
    return text;
  }

  function measurementText(node, parts, separator) {
    if (node.textContent === parts.join(separator)) return;
    const units = parts.map(part => element('span', part));
    node.replaceChildren(...units.flatMap((unit, i) => i ? [separator, unit] : [unit]));
  }

  // Survey segments can overlap or have different resolutions. Keep each
  // measurement and its own time, using the merged bands for coverage only.
  // A wide bin can contain the pointer even when a narrower neighbor's
  // center is closer. Compare power only between bins covering this frequency.
  function surveyIndex(scope, hz, db, current) {
    let best = -1;
    let distance = Infinity;
    for (const [index, bin] of scope.bins.entries()) {
      const [start, end, , values] = scope.available[bin.segment];
      if (hz < start || hz > end || (hz === end && end !== scope.hi)) continue;
      const position = hz === end ? values.length - 1 : Math.floor((hz - start) * values.length / (end - start));
      if (bin.position !== position) continue;
      const delta = Math.abs(bin.db - db);
      if (delta < distance || (delta === distance && index === current)) {
        best = index;
        distance = delta;
      }
    }
    return best;
  }

  function sameSurveyBin(saved, current) {
    return current && saved.segment === current.segment && saved.position === current.position &&
      saved.at === current.at && saved.db === current.db;
  }

  class SurveyActions {
    #targets = new Map();
    #press;

    constructor(root) {
      // Touch can synthesize a click on the new element under the finger
      // even after the original button was removed. Track only the action
      // name, never a detached button or its previous receiver data.
      root.addEventListener('pointerdown', event => {
        const id = event.target.closest('button')?.id;
        this.#press = event.pointerType === 'touch' && this.#targets.has(id)
          ? { id, pointer: event.pointerId, cancelled: false } : undefined;
      }, true);
      root.addEventListener('pointercancel', event => {
        if (event.pointerId === this.#press?.pointer) this.#press = undefined;
      }, true);
      root.addEventListener('click', event => {
        if (!event.detail || !this.#press) return;
        const { cancelled } = this.#press;
        this.#press = undefined;
        if (!cancelled) return;
        event.preventDefault();
        event.stopImmediatePropagation();
      }, true);
    }

    clear() {
      if (this.#press) this.#press.cancelled = true;
      for (const id of this.#targets.keys()) this.#targets.set(id, null);
    }

    retired(button) {
      return this.#targets.has(button?.id) && !button.isConnected;
    }

    bind(button, target, deliberate = false) {
      const { id } = button;
      const previous = this.#targets.get(id);
      this.#targets.set(id, target);
      if (previous === undefined || previous === target) return button;
      if (this.#press?.id === id) this.#press.cancelled = true;
      // Preserve keyboard focus while the user advances a control.
      if (deliberate || !target) return button;
      button.onclick = null;
      const next = button.cloneNode(false);
      button.replaceWith(next);
      return next;
    }
  }

  // Keep the receiver and the geometry of the chosen bin, never a previous
  // survey. Segment ordinals can change even when this frequency did not.
  class SurveySelection {
    #source;
    #range;
    #cursor;
    #gap;
    band = '';
    isolated = false;
    index = 0;
    gap = 0;
    previous;

    clear() {
      this.#cursor = this.#gap = this.previous = undefined;
      this.index = this.gap = 0;
      this.isolated = false;
    }

    chooseBand(view, band) {
      this.clear();
      this.band = band;
      this.#range = band === '' ? undefined : [...view.bands_hz[Number(band)]];
    }

    update(view) {
      const { id, backend, unit, bands_hz: bands } = view;
      const source = this.#source;
      if (!source || id !== source.id || backend !== source.backend || unit !== source.unit) {
        this.#source = { id, backend, unit };
        this.chooseBand(view, '');
      } else if (this.#range) {
        const [start, end] = this.#range;
        const index = bands.findIndex(([a, b]) => a === start && b === end);
        if (index < 0 || bands.length === 1) this.chooseBand(view, '');
        else this.band = String(index);
      }
    }

    window(fmt, view) {
      const cursor = this.#cursor;
      const scope = surveyWindow(fmt, view, this.band, this.isolated, cursor);
      this.isolated = scope.isolated;
      const index = cursor && scope.segment >= 0
        ? scope.bins.findIndex(bin => bin.segment === scope.segment && bin.position === cursor.position) : -1;
      if (index < 0) this.clear();
      this.move(scope, index < 0 ? scope.peakIndex : index);
      const saved = this.previous;
      if (saved && (!sameSurveyBin(saved.from, scope.bins[saved.index]) ||
          !sameSurveyBin(saved.to, scope.peak) || !this.#sameGrid(view, saved.grid))) {
        this.previous = undefined;
      }
      if (this.#gap) {
        const [from, to] = this.#gap;
        const bands = view.bands_hz;
        const gap = scope.gaps && bands.findIndex(([start], i) => i && start === to && bands[i - 1][1] === from);
        this.markGap(bands, gap > 0 ? gap : 0);
      }
      return scope;
    }

    move(scope, index) {
      const { segment, position } = scope.bins[index];
      const [start, end, , values] = scope.available[segment];
      this.#cursor = { start, end, count: values.length, position };
      this.index = index;
    }

    markGap(bands, index) {
      this.gap = index;
      this.#gap = index ? [bands[index - 1][1], bands[index][0]] : undefined;
    }

    toggleSegment() {
      this.isolated = !this.isolated;
      this.previous = this.#gap = undefined;
      this.gap = 0;
    }

    #sameGrid(view, grid) {
      return view.segments.length === grid.length && view.segments.every(([start, end, , values], i) =>
        start === grid[i][0] && end === grid[i][1] && values.length === grid[i][2]);
    }

    remember(view, scope) {
      const index = this.index;
      if (index !== scope.peakIndex) {
        const grid = view.segments.map(([start, end, , values]) => [start, end, values.length]);
        this.previous = { index, from: scope.bins[index], to: scope.peak, grid };
      }
    }
  }

  function surveyWindow(fmt, view, band, isolate, cursor) {
    const rangeBand = band === '' ? null : view.bands_hz[Number(band)];
    const available = rangeBand ? view.segments.filter(([start, end]) => start >= rangeBand[0] && end <= rangeBand[1]) : view.segments;
    // The survey feed sorts by lower edge. Touching edges share no bandwidth.
    const overlap = available.some(([start], i) => i > 0 && start < available[i - 1][1]);
    const segment = cursor ? available.findIndex(([start, end, , values]) =>
      start === cursor.start && end === cursor.end && values.length === cursor.count) : -1;
    const isolated = isolate && overlap && segment >= 0;
    const segments = isolated ? [available[segment]] : available;
    const selected = isolated ? segments[0].slice(0, 2) : rangeBand;
    const [lo, hi] = selected ?? [view.low_hz, view.high_hz];
    const bins = [];
    let first = Infinity, last = -Infinity, lowest = Infinity, peak;
    let narrowest = Infinity, widest = 0;
    for (const [part, [start, end, at, values]] of segments.entries()) {
      first = Math.min(first, at);
      last = Math.max(last, at);
      const width = (end - start) / values.length;
      narrowest = Math.min(narrowest, width);
      widest = Math.max(widest, width);
      const widthLabel = fmt.frequencyWidth(width);
      values.forEach((db, i) => {
        const bin = { db, at, widthLabel, segment: isolated ? segment : part, position: i, hz: start + (i + .5) * (end - start) / values.length };
        bins.push(bin);
        lowest = Math.min(lowest, db);
        if (!peak || db > peak.db) peak = bin;
      });
    }
    if (overlap && !isolated) bins.sort((a, b) => a.hz - b.hz);
    const covered = selected ? hi - lo : view.covered_hz;
    const gaps = selected ? 0 : view.bands_hz.length - 1;
    const range = [fmt.mhz(lo), fmt.mhz(hi)];
    const coverage = isolated ? `Segment ${segment + 1} of ${available.length}` :
      gaps ? `${gaps} gap${gaps === 1 ? '' : 's'} · ${fmt.mhz(hi - lo - covered)} unmeasured` :
      selected ? `Range ${Number(band) + 1} of ${view.bands_hz.length}` : 'Single measured range';
    const minWidth = fmt.frequencyWidth(narrowest), maxWidth = fmt.frequencyWidth(widest);
    const resolution = minWidth === maxWidth ? '' :
      `Bin widths range from ${minWidth} to ${maxWidth}. Compare noise only in bins of the same width.`;
    return { selected, lo, hi, segments, bins, first, last, lowest, peak, peakIndex: bins.indexOf(peak),
      covered, gaps, range, coverage, resolution, available, overlap, segment, isolated };
  }

  function pathFor(points, x, y, breakBefore) {
    let joined = false;
    return points.map((p, i) => {
      if (!Number.isFinite(p)) { joined = false; return ''; }
      const bit = `${joined && !breakBefore?.(i) ? 'L' : 'M'}${x(i).toFixed(2)},${y(p).toFixed(2)}`;
      joined = true;
      return bit;
    }).join(' ');
  }

  // This local illustration has no receiver identity, timestamp or observation history.
  function sampleSpectrum() {
    const baseline_db = Array.from({ length: 81 }, (_, i) => -82 + Math.sin(i * .73) * 1.8 + Math.cos(i * .21) * 2);
    const values_db = baseline_db.map((noise, i) => noise + 32 * Math.exp(-((i - 42) ** 2) / 34) + 13 * Math.exp(-((i - 23) ** 2) / 14));
    return { start_hz: 2400000000, step_hz: 300000, unit: 'dB relative', values_db, baseline_db, peak: values_db.indexOf(Math.max(...values_db)) };
  }

  function moveCursor(line, fraction) {
    const [left, right] = line.dataset.axis.split(',').map(Number);
    const x = left + (right - left) * fraction;
    line.setAttribute('x1', x);
    line.setAttribute('x2', x);
    return x;
  }

  function drawPowerTrace(fmt, chart, frame, baseline, hold, font) {
    const g = powerGeometry(chart, 204, font);
    const all = [...frame.values_db, ...(baseline ?? []), ...(hold ?? [])];
    const lo = Math.floor(Math.min(...all) / 5) * 5 - 5;
    const hi = Math.max(lo + 10, Math.ceil(Math.max(...all) / 5) * 5 + 5);
    chart.replaceChildren();
    const n = frame.values_db.length - 1;
    const x = i => xAt(g, i / n);
    const y = value => yAt(g, (value - lo) / (hi - lo));
    grid(chart, g, f => fmt.num(lo + f * (hi - lo)), f => fmt.shortFreq(frame.start_hz + frame.step_hz * n * f));
    if (Number.isFinite(frame.rise_hz)) {
      const pos = x((frame.rise_hz - frame.start_hz) / frame.step_hz);
      chart.append(svg('line', { class: 'hot', x1: pos, x2: pos, y1: g.t, y2: g.b }));
    }
    if (baseline) chart.append(svg('path', { class: 'reference', d: pathFor(baseline, x, y) }));
    if (hold) chart.append(svg('path', { class: 'peak-hold', d: pathFor(hold, x, y) }));
    chart.append(svg('path', { class: 'current', d: pathFor(frame.values_db, x, y) }));
    chart.append(svg('line', { class: 'cursor', y1: g.t, y2: g.b, 'data-axis': `${g.l},${g.r}` }));
    return { ...g, x, y };
  }

  // Bind one marker to one chart. A sample can never supply the live
  // cursor's frequency, scale or readings, even while a report arrives.
  function traceMarker(root, fmt, prefix, pick, cursor, available = () => true) {
    const get = id => root.getElementById(prefix + id);
    const chart = get('trace'), toggle = get('marker-toggle');
    const comparison = get('marker-comparison'), button = get('marker-value'), delta = get('marker-delta');
    let marked, frame, scale;

    function clear() {
      if (marked === undefined) return;
      marked = undefined;
      toggle.textContent = 'Set marker';
      comparison.hidden = true;
      get('trace-marker')?.remove();
      button.removeAttribute('aria-label');
      button.replaceChildren();
      delta.replaceChildren();
    }

    // Only the frequency stays fixed. Both means always belong to this trace.
    function draw() {
      const mean = frame.values_db[marked];
      const frequency = fmt.mhz(frame.start_hz + marked * frame.step_hz);
      const reading = chartReading(button, frequency, ['Marker', frequency, `mean ${fmt.num(mean)} ${frame.unit}`]);
      button.setAttribute('aria-label', reading + '. Move the cursor here');
      chart.append(svg('path', {
        id: prefix + 'trace-marker', class: 'trace-marker',
        transform: `translate(${scale.x(marked)} ${scale.y(mean)})`,
        d: 'M0,-7 L7,0 0,7 -7,0 Z',
      }));
    }

    const ready = () => frame && !chart.closest('[hidden]') && available();
    toggle.addEventListener('click', () => {
      if (!ready()) return;
      const index = cursor();
      if (marked === undefined) {
        marked = index;
        toggle.textContent = 'Clear marker';
        comparison.hidden = false;
        draw();
      } else clear();
      pick(index);
    });
    button.addEventListener('click', () => {
      if (marked !== undefined && ready()) pick(marked);
    });

    return {
      reset() {
        clear();
        frame = scale = undefined;
      },
      // The new SVG replaces all paths, including the previous diamond.
      update(next, geometry) {
        frame = next;
        scale = geometry;
        if (marked !== undefined) draw();
      },
      describe(index) {
        if (marked === undefined) return '';
        const offset = (index - marked) * frame.step_hz;
        const change = frame.values_db[index] - frame.values_db[marked];
        const parts = offset ? [
          `Cursor ${fmt.frequencyWidth(Math.abs(offset))} ${offset > 0 ? 'higher' : 'lower'}`,
          change ? `${dbAmount(fmt, change)} dB ${change > 0 ? 'stronger' : 'weaker'}` : 'same mean power',
        ] : ['Move the cursor to compare mean power.'];
        return ' · ' + button.textContent + ' · ' + chartReading(delta, null, parts);
      },
    };
  }

  // A review is tied to one saved decision. Never fill gaps from current receiver data.
  function eventSpectrum(file) {
    const { spectrum, rise } = file;
    if (!spectrum || !rise || !['dBm', 'dBFS', 'dB relative'].includes(rise.unit) ||
        spectrum.unit !== rise.unit) return null;
    const { start_hz: start, step_hz: step, values_db: values, reference_db: reference } = spectrum;
    const valid = value => Number.isFinite(value) && value >= -250 && value <= 100;
    if (!Array.isArray(values) || !Array.isArray(reference) || values.length !== reference.length ||
        values.length < 2 || values.length > 512 || !values.every(valid) || !reference.every(valid) ||
        !Number.isFinite(start) || start < 1000 || !Number.isFinite(step) || step < 1 || step > 1e8 ||
        (Object.hasOwn(rise, 'step_hz') && step !== rise.step_hz) ||
        start + step * (values.length - 1) > 1e11) return null;
    const index = Math.round((rise.frequency_hz - start) / step);
    if (!boundedInt(index, 0, values.length - 1) || start + step * index !== rise.frequency_hz ||
        values[index] !== rise.power_db || reference[index] !== rise.baseline_db ||
        !Number.isFinite(rise.rise_db) || Math.abs(values[index] - reference[index] - rise.rise_db) > .000501) return null;
    return { ...spectrum, rise_hz: rise.frequency_hz, index };
  }

  const traceIndex = (point, frame) => Math.round(point.x * (frame.values_db.length - 1));

  // Only for deliberate chart actions. Never recenter a reader on a refresh.
  function focusChartCursor(slider) {
    slider.focus({ preventScroll: true });
    slider.scrollIntoView?.({ block: 'nearest', inline: 'nearest', behavior: 'instant' });
  }

  // A fixed trace only needs new geometry after a layout or number-format
  // change. The caller owns the cursor and any marker for this exact frame.
  function fixedPowerPlot(fmt, chart, frame, baseline, onDraw) {
    let width, lastFont, lastFormatter;
    return () => {
      const font = plotFont(chart);
      if (width === chart.clientWidth && lastFont === font && lastFormatter === fmt.num) return;
      lastFont = font;
      lastFormatter = fmt.num;
      width = chart.clientWidth;
      const geometry = drawPowerTrace(fmt, chart, frame, baseline, null, font);
      plotTarget(chart, geometry);
      onDraw(geometry);
    };
  }

  // The example owns only its simulated frame. No snapshot, live marker,
  // receiver selection or transport crosses this boundary.
  function bindSampleSpectrum(root, fmt) {
    const get = id => root.getElementById('example-' + id);
    const toggle = get('toggle'), figure = get('spectrum'), chart = get('trace');
    const slider = get('bin'), output = get('reading');
    const marker = traceMarker(root, fmt, 'example-', pick, () => Number(slider.value));
    let frame, draw;

    function inspect() {
      if (!frame) return;
      const index = Number(slider.value);
      moveCursor(chart.querySelector('.cursor'), index / (frame.values_db.length - 1));
      const frequency = fmt.mhz(frame.start_hz + index * frame.step_hz);
      const mean = frame.values_db[index];
      const delta = baselineComparison(fmt, mean, frame.baseline_db[index]);
      const text = chartReading(output, frequency, [
        'Simulated', frequency, `mean ${fmt.num(mean)} ${frame.unit}`, delta,
      ]);
      slider.setAttribute('aria-valuetext', text + marker.describe(index));
    }

    function pick(index) {
      slider.value = String(index);
      inspect();
      focusChartCursor(slider);
    }

    function open() {
      if (toggle.closest('[hidden]')) return;
      figure.hidden = false;
      toggle.setAttribute('aria-expanded', 'true');
      toggle.textContent = 'Hide sample';
      frame = sampleSpectrum();
      slider.max = String(frame.values_db.length - 1);
      slider.value = String(frame.peak);
      draw = fixedPowerPlot(fmt, chart, frame, frame.baseline_db, geometry => {
        marker.update(frame, geometry);
        inspect();
      });
      draw();
    }

    function close() {
      if (!frame) return;
      figure.hidden = true;
      toggle.setAttribute('aria-expanded', 'false');
      toggle.textContent = 'Show sample';
      frame = draw = undefined;
      marker.reset();
      chart.replaceChildren();
      output.replaceChildren();
      slider.removeAttribute('aria-valuetext');
      slider.value = '0';
    }

    toggle.addEventListener('click', () => frame ? close() : open());
    slider.addEventListener('input', inspect);
    get('peak').addEventListener('click', () => {
      if (frame) pick(frame.peak);
    });
    chart.addEventListener('click', event => {
      const point = plotPoint(event);
      if (frame && point) pick(traceIndex(point, frame));
    });
    figure.addEventListener('keydown', event => {
      if (!frame || !plainEscape(event)) return;
      event.preventDefault();
      event.stopPropagation();
      close();
      toggle.focus();
    });

    return {
      setAvailable(available) {
        toggle.hidden = !available;
        if (!available) close();
      },
      draw() { draw?.(); },
    };
  }

  function buildEventPlot(fmt, section, frame, selectedHz) {
    const figure = element('figure', '');
    figure.className = 'chart-module';
    const chart = svg('svg', { id: 'event-trace', class: 'plot', role: 'img',
      'aria-label': 'Average power and baseline at detection. The marked frequency triggered the event.' });
    const caption = element('figcaption', '');
    for (const [name, key] of [['Mean power', ''], ['Baseline', 'baseline-key']]) {
      const legend = element('span', name);
      legend.className = 'legend';
      const line = element('span', '');
      line.className = 'line-key ' + key;
      legend.prepend(line);
      caption.append(legend);
    }
    caption.append(element('span', powerCaption(frame.unit)));
    const slider = element('input', '');
    const selected = (selectedHz - frame.start_hz) / frame.step_hz;
    Object.assign(slider, { id: 'event-bin', type: 'range', min: '0',
      max: String(frame.values_db.length - 1), step: '1',
      value: String(boundedInt(selected, 0, frame.values_db.length - 1) ? selected : frame.index) });
    slider.setAttribute('aria-label', 'Inspect saved frequency');
    const reset = element('button', 'Back to event frequency');
    reset.type = 'button';
    reset.id = 'event-reset';
    const controls = element('div', '');
    controls.className = 'event-controls';
    controls.append(slider, reset);
    const output = element('output', '');
    output.id = 'event-value';
    output.setAttribute('for', slider.id);
    output.setAttribute('aria-live', 'off');
    figure.append(element('h4', 'Spectrum at detection'),
      element('p', 'Use the chart or slider to compare frequencies.'), chart, caption, controls, output);
    section.append(figure);
    function inspect() {
      const index = Number(slider.value);
      moveCursor(chart.querySelector('.cursor'), index / (frame.values_db.length - 1));
      slider.dataset.frequency = String(frame.start_hz + index * frame.step_hz);
      const mean = frame.values_db[index], reference = frame.reference_db[index];
      const offset = (index - frame.index) * frame.step_hz;
      const location = offset === 0 ? 'event frequency'
        : fmt.frequencyWidth(Math.abs(offset)) + (offset < 0 ? ' below' : ' above') + ' the event frequency';
      const frequency = fmt.mhz(frame.start_hz + index * frame.step_hz) + ' (' + location + ')';
      const levels = element('span', '');
      levels.className = 'levels muted';
      levels.append(element('span', 'Mean ' + fmt.num(mean) + ' ' + frame.unit),
        ' ', element('span', 'Baseline ' + fmt.num(reference) + ' ' + frame.unit));
      output.replaceChildren(element('strong', baselineComparison(fmt, mean, reference)), ' ',
        element('span', frequency), ' ', levels);
      slider.setAttribute('aria-valuetext', output.textContent);
    }
    chart.addEventListener('click', event => {
      const point = plotPoint(event);
      if (!point || !chart.isConnected) return;
      slider.value = String(traceIndex(point, frame));
      inspect();
      focusChartCursor(slider);
    });
    slider.addEventListener('input', inspect);
    reset.addEventListener('click', () => {
      slider.value = String(frame.index);
      inspect();
      focusChartCursor(slider);
    });
    return fixedPowerPlot(fmt, chart, frame, frame.reference_db, inspect);
  }

  const wifiActivity = { key: 'wifi', label: 'Wi-Fi', breakKey: 'wifi_changed', style: 'current trend-wifi', marker: 'wifi', color: 'var(--wave)' };
  const bleActivity = { key: 'ble', label: 'Bluetooth addresses', style: 'current trend-ble', marker: 'ble', color: 'var(--ble)' };
  const signalActivity = { key: 'ble_signals', label: 'With signal strength', style: 'current trend-strength', marker: 'strength', color: 'var(--ref)' };
  const activityReadings = [wifiActivity, bleActivity, signalActivity];
  const validCoverage = row => boundedInt(row.ble, 0, 2048) && boundedInt(row.ble_signals, 0, row.ble);
  const partialCoverage = row => validCoverage(row) && row.ble_signals < row.ble;

  function activityCoverage(fmt, rows, series) {
    const span = Math.round(rows.at(-1).at - rows[0].at);
    const duration = Number.isSafeInteger(span) && span > 0 ? ' over ' + durationText(span, { fmt }) : '';
    const notes = [fmt.num(rows.length) + (rows.length === 1 ? ' check' : ' checks') + duration + '.'];
    // Consecutive checks form one gap until the set of missing lines changes.
    // Without a Bluetooth total we can't assess signal coverage separately.
    const lines = activityReadings.filter(line => series.includes(line));
    const missing = new Map(lines.map(line => [line, 0]));
    const gaps = [];
    let previous = 0;
    for (const [index, row] of rows.entries()) {
      let mask = 0;
      for (const [bit, line] of lines.entries()) {
        if (Number.isFinite(row[line.key]) || (line === signalActivity && !Number.isFinite(row.ble))) continue;
        missing.set(line, missing.get(line) + 1);
        mask |= 1 << bit;
      }
      if (mask && mask !== previous) gaps.push({ start: index, end: index });
      else if (mask) gaps.at(-1).end = index;
      previous = mask;
    }
    for (const [line, total] of missing) if (total) {
      const name = line === wifiActivity ? 'Wi-Fi' : line === bleActivity ? 'Bluetooth' : 'signal';
      notes.push(fmt.num(total) + ' ' + name + (total === 1 ? ' count missing.' : ' counts missing.'));
    }
    if (series.includes(signalActivity)) notes.push('Each count covers up to a minute.');
    if (series.includes(wifiActivity) && rows.some(row => row.wifi_changed === true)) {
      notes.push('The Wi-Fi line breaks when a source changes or resumes reporting.');
    }
    if (!gaps.length && rows.length > 1) notes.push('Select a time for details.');
    return { notes, gaps };
  }
  // One local report and up to eight relays, each listing four interfaces.
  const maxWifiOmissions = 9 * (0x7fffffff - 4);

  function wifiActivityNote(row, series, count) {
    if (!series.includes(wifiActivity) || !Number.isSafeInteger(row.wifi) || row.wifi < 1 ||
        !boundedInt(row.wifi_omitted, 1, maxWifiOmissions)) return '';
    return `This count excludes ${count(row.wifi_omitted)} Wi-Fi ${row.wifi_omitted === 1 ? 'interface' : 'interfaces'}.`;
  }

  function bluetoothActivityNote(row, series, canChoose, count) {
    if (!series.includes(bleActivity)) return '';
    const notes = [];
    if (partialCoverage(row) && !series.includes(signalActivity)) {
      if (row.ble_signals === 0) {
        notes.push(row.ble === 1 ? 'No signal reading for this Bluetooth address.' :
          `No signal readings for ${count(row.ble)} Bluetooth addresses.`);
      } else {
        const readings = row.ble_signals === 1 ? 'a signal reading' : 'signal readings';
        notes.push(`${count(row.ble_signals)} of ${count(row.ble)} Bluetooth addresses had ${readings}.`);
      }
      if (canChoose) notes.push('Choose Bluetooth to compare.');
    } else if (series.length === 1 && validCoverage(row) && row.ble > 0) {
      notes.push('Every address had a signal reading.');
    }
    if (row.ble_reset === true) notes.push('Bluetooth counts only include reports since monitoring resumed.');
    return notes.join(' ');
  }

  function unmatchedSignal(row) {
    return row?.contributing_scanners === undefined && boundedInt(row?.unmatched_reports, 1, row?.count);
  }

  function historyMarker(x, y, radius, diamond, attributes) {
    if (!diamond) return svg('circle', { cx: x, cy: y, r: radius, ...attributes });
    const r = radius + 1;
    return svg('polygon', { points: `${x},${y-r} ${x+r},${y} ${x},${y+r} ${x-r},${y}`, ...attributes });
  }

  const medianSignal = { key: 'median_dbm', breakKey: 'scanner_changed', isolate: unmatchedSignal, style: 'current ble-typical', marker: 'ble', color: 'var(--ble)' };
  const strongestSignal = { key: 'strongest_dbm', breakKey: 'scanner_changed', isolate: unmatchedSignal, style: 'reference ble-strongest', marker: 'strongest', color: 'var(--ref)' };

  function bluetoothReading(fmt, row) {
    if (!row.count) return ['No new reading'];
    let count = fmt.num(row.count) + (row.count === 1 ? '\u00a0report' : '\u00a0reports');
    const scanners = row.contributing_scanners;
    const unmatched = row.unmatched_reports;
    if (unmatched === undefined && boundedInt(scanners, 1, Math.min(128, row.count))) {
      count += ' from ' + fmt.num(scanners) + (scanners === 1 ? '\u00a0scanner' : '\u00a0scanners');
    }
    const reports = [count];
    if (unmatchedSignal(row)) {
      reports.push(unmatched === row.count ? 'No matching scanner'
        : fmt.num(unmatched) + '\u00a0without a matching scanner');
    }
    const level = value => fmt.metricNumber(value) + '\u00a0dBm';
    if (row.median_dbm === row.strongest_dbm) {
      return [...reports, (row.count === 1 ? '' : 'Median and strongest ') + level(row.median_dbm)];
    }
    return [...reports, 'Median ' + level(row.median_dbm), 'Strongest ' + level(row.strongest_dbm)];
  }

  // Both directions use the same list of observed transitions. Endpoints
  // stop at the edge of the retained window instead of wrapping around.
  class HistoryButtons {
    constructor(previous, next, jump, select) {
      this.previous = previous;
      this.next = next;
      this.jump = jump;
      previous.addEventListener('click', () => {
        if (!previous.disabled) select(this.before);
      });
      next.addEventListener('click', () => {
        if (!next.disabled) select(this.after);
      });
      jump.addEventListener('click', () => {
        if (!jump.disabled) select(this.target);
      });
    }

    update(changes, index, last, lastReading = last) {
      // When the only change just happened, compare the two sides with
      // one button. A separate Next change would duplicate Show latest.
      const single = changes.length === 1 && changes[0] === last;
      this.before = changes.findLast(i => i < index);
      this.after = changes.find(i => i > index);
      this.previous.hidden = this.next.hidden = single || !changes.length;
      this.previous.disabled = this.before === undefined;
      this.next.disabled = single || this.after === undefined;
      const compare = single && index === last;
      this.target = index !== last ? last : compare ? last - 1 : lastReading;
      this.jump.disabled = this.target < 0 || this.target === index;
      this.jump.textContent = compare ? 'Before change'
        : !this.jump.disabled && this.target < index ? 'Last reading' : 'Show latest';
    }
  }

  // The selection follows a check timestamp, never an index in a moving window.
  class HistoryPlot {
    #at;
    #plot;

    constructor({ chart, control, output, jump, previous, next, gap, describe, renderValues, hasReading, onSelection, fmt }) {
      this.fmt = fmt;
      this.hasReading = hasReading;
      this.buttons = new HistoryButtons(previous, next, jump, index => this.#select(index));
      this.onSelection = onSelection;
      this.gap = gap;
      gap?.addEventListener('click', () => {
        if (!this.#plot || gap.disabled) return;
        const { gaps } = this.#plot;
        const next = gaps.find(item => item.start > Number(control.value)) ?? gaps[0];
        this.#select(next.start);
      });
      this.renderValues = renderValues;
      this.chart = chart;
      this.control = control;
      this.output = output;
      this.describe = describe;
      control.addEventListener('input', () => this.#read(true));
      chart.addEventListener('click', event => this.#pick(event));
    }

    #pick(event) {
      const { control } = this;
      if (!this.#plot || control.disabled) return;
      const point = plotPoint(event);
      if (!point) return;
      const { rows, x, g } = this.#plot;
      const selectedX = xAt(g, point.x);
      // Checks can be unevenly spaced. Snap to a recorded time, including
      // checks without a value. A tie goes to the more recent check.
      let nearest = 0;
      for (let i = 1; i < rows.length; i++) {
        if (Math.abs(x(i) - selectedX) <= Math.abs(x(nearest) - selectedX)) nearest = i;
      }
      this.#select(nearest);
    }

    #select(index) {
      this.control.value = String(index);
      this.#read(true);
      focusChartCursor(this.control);
    }

    get selectedAt() { return this.#at; }

    clear() {
      this.#plot = this.#at = undefined;
      this.chart.replaceChildren();
      this.output.textContent = '';
      this.renderValues?.();
      this.buttons.update([], 0, 0);
      this.onSelection?.();
      if (this.gap) {
        this.gap.hidden = this.gap.disabled = true;
        this.gap.textContent = 'Show gap';
      }
      this.control.disabled = true;
      this.control.max = this.control.value = '0';
      this.control.removeAttribute('aria-valuetext');
    }

    draw(rows, low, high, height, series, now, gaps = []) {
      const { chart, control } = this;
      chart.replaceChildren();
      const g = geometry(chart, height);
      const start = rows[0].at;
      const span = rows.at(-1).at - start;
      const clock = this.fmt.historyClock(start, rows.at(-1).at, now);
      const x = i => xAt(g, span > 0 ? (rows[i].at - start) / span : .5);
      const y = value => yAt(g, (value - low) / (high - low));
      grid(chart, g, f => this.fmt.num(low + f * (high - low)), f => {
        // Clock labels alone can run backwards across midnight or an offset change.
        if (clock.dated) {
          if (span < 1) return f === .5 ? age(start, now, '', { axis: true }) : '';
          if (f !== 0 && f !== 1) return '';
          return age(f ? rows.at(-1).at : start, now, '', { axis: true });
        }
        if (span < 1) return f === .5 ? this.fmt.time(start) : '';
        return this.fmt.time(start + f * span);
      });
      for (const { key, style, color, breakKey, isolate } of series) {
        // An uncertain point breaks both segments without claiming a handoff.
        const split = i => (breakKey && rows[i]?.[breakKey] === true) ||
          isolate?.(rows[i]) || isolate?.(rows[i - 1]);
        const values = rows.map(row => row[key]);
        chart.append(svg('path', { class: style, d: pathFor(values, x, y, split) }));
        // A single observation between gaps has no line segment of its own.
        for (const [i, value] of values.entries()) {
          if (Number.isFinite(value) && (split(i) || !Number.isFinite(values[i - 1])) &&
              (split(i + 1) || !Number.isFinite(values[i + 1]))) {
            chart.append(historyMarker(x(i), y(value), 3, isolate?.(rows[i]), { fill: color }));
          }
        }
      }
      const cursor = svg('g');
      chart.append(cursor);
      if (rows.length > 1) plotTarget(chart, g);
      // The first retained check has no earlier point to compare against.
      const changes = [];
      for (let i = 1; i < rows.length; i++) {
        if (series.some(({ key, breakKey }) => breakKey && rows[i][breakKey] === true &&
            Number.isFinite(rows[i - 1][key]) && Number.isFinite(rows[i][key]))) changes.push(i);
      }
      this.#plot = { rows, x, y, g, cursor, series, clock, changes, gaps };
      const previous = this.#at === undefined ? -1 : rows.findIndex(row => row.at === this.#at);
      control.max = String(rows.length - 1);
      control.value = String(previous < 0 ? rows.length - 1 : previous);
      control.disabled = rows.length <= 1;
      if (previous < 0 || previous === rows.length - 1) this.#at = undefined;
      this.#read();
    }

    #read(fromInput = false) {
      if (!this.#plot) return;
      const { rows, x, y, g, cursor } = this.#plot;
      const index = Number(this.control.value);
      const row = rows[index];
      if (!row) return;
      if (fromInput) this.#at = index === rows.length - 1 ? undefined : row.at;
      const latest = index === rows.length - 1;
      // A latest check can have no new signal. Keep the last reading reachable.
      const lastReading = latest && this.hasReading
        ? rows.findLastIndex(row => this.hasReading(row, this.#plot.series)) : undefined;
      this.buttons.update(this.#plot.changes, index, rows.length - 1, lastReading);
      this.onSelection?.();
      let time = (latest ? 'Latest' : 'Selected') + ' · ' + this.#plot.clock.format(row.at);
      if (this.gap) {
        const { gaps } = this.#plot;
        const position = gaps.findIndex(item => item.start <= index && index <= item.end);
        const multiple = gaps.length > 1;
        this.gap.hidden = !gaps.length;
        this.gap.disabled = !gaps.length || (!multiple && index === gaps[0].start);
        this.gap.textContent = position < 0 || this.gap.disabled ? 'Show gap' : multiple ? 'Next gap' : 'Gap start';
        if (position >= 0) time += multiple
          ? ' · Gap ' + this.fmt.num(position + 1) + ' of ' + this.fmt.num(gaps.length) : ' · Gap';
      }
      const { series } = this.#plot;
      const detail = this.describe(row, series);
      if (this.renderValues) {
        const context = this.renderValues(row, series, latest ? null : this.#plot.clock);
        if (context) detail.push(context);
        const change = row.wifi_changed === true && series.some(item => item.key === 'wifi');
        this.output.textContent = change ? time + ' · Wi-Fi sources changed' : time;
      } else {
        this.output.replaceChildren(element('span', time), ...detail.map(value => element('span', ' ' + value)));
      }
      this.control.setAttribute('aria-valuetext', this.renderValues ? time + ' · ' + detail.join(' · ') : this.output.textContent);
      cursor.replaceChildren(svg('line', { class: 'activity-cursor', x1: x(index), x2: x(index), y1: g.t, y2: g.b }));
      for (const { key, marker, isolate } of this.#plot.series) if (Number.isFinite(row[key])) {
        cursor.append(historyMarker(x(index), y(row[key]), 5, isolate?.(row), { class: `trend-point ${marker}` }));
      }
    }
  }

  function bluetoothIntervals(data) {
    const rows = data.ble_signal_history;
    if (!['fresh', 'waiting'].includes(data.ble.state) || !Array.isArray(rows) || rows.length > 120) return [];
    if (!rows.every((row, i) => Number.isFinite(row?.at) && Math.abs(row.at) <= 8.64e12 && (!i || row.at > rows[i - 1].at))) return [];
    return rows.map(row => boundedInt(row.count, 1, 2048) && Number.isFinite(row.median_dbm) &&
      Number.isFinite(row.strongest_dbm) && row.median_dbm > -127 && row.median_dbm <= row.strongest_dbm &&
      row.strongest_dbm !== 0 && row.strongest_dbm <= 20 ? row : { at: row.at });
  }

  const meshFamilies = [['zigbee', 'Zigbee'], ['zwave', 'Z-Wave'], ['matter', 'Matter'], ['thread_router', 'Thread router']];
  function meshChecks(history) {
    const times = history?.at;
    if (!Array.isArray(times) || times.length > 40 || times.some((at, i) =>
      !Number.isFinite(at) || at <= 0 || at > 8640000000000 || (i && at <= times[i - 1]))) return [];
    const rows = times.map(at => ({ at }));
    for (const [family] of meshFamilies) {
      const changes = history[family];
      if (changes === undefined) continue;
      if (!Array.isArray(changes) || !changes.length || changes.length > rows.length) return [];
      let next = 0;
      let state;
      for (const [i, row] of rows.entries()) {
        const change = changes[next];
        if (change && change[0] === i) {
          if (!Array.isArray(change) || change.length !== 2 || !pathState.has(change[1])) return [];
          state = change[1];
          next++;
        }
        if (!state) return [];
        row[family] = state;
      }
      if (next !== changes.length) return [];
    }
    return rows;
  }

  // The slider visits every check. Both shortcuts skip repeated states.
  class MeshHistory {
    #rows = [];
    #tracks = [];
    #at;
    #changes = [];

    get selectedAt() { return this.#at; }

    constructor(section, fmt, onSelection) {
      this.fmt = fmt;
      this.section = section;
      this.onSelection = onSelection;
      this.summary = section.querySelector('#mesh-history-summary');
      this.legend = new Map(Array.from(section.querySelectorAll('.mesh-legend i'),
        key => [key.dataset.state, key.parentElement]));
      this.control = section.querySelector('#mesh-cursor');
      this.output = section.querySelector('#mesh-readout');
      this.clock = element('bdi', '');
      this.prefix = document.createTextNode('');
      this.position = element('span', '');
      this.position.className = 'position';
      this.separator = element('span', '');
      this.separator.className = 'separator';
      const selection = element('span', '');
      selection.append(this.prefix, this.clock);
      this.output.append(selection, this.separator, this.position);
      this.buttons = new HistoryButtons(section.querySelector('#mesh-previous'),
        section.querySelector('#mesh-next'), section.querySelector('#mesh-latest'), index => this.#select(index, true));
      this.container = section.querySelector('#mesh-tracks');
      this.container.addEventListener('click', event => this.#pick(event));
      this.control.addEventListener('input', () => this.#select(Number(this.control.value)));
    }

    #pick(event) {
      const band = event.target.closest('.mesh-band');
      if (!band || event.button !== 0 || band.closest('[hidden]') || this.#rows.length < 2) return;
      const bounds = band.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right ||
          event.clientY < bounds.top || event.clientY > bounds.bottom) return;
      // Use rendered centers so gaps, scaling and reversed layouts share the same hit test.
      const center = mark => {
        const rect = mark.getBoundingClientRect();
        return (rect.left + rect.right) / 2;
      };
      const first = center(band.firstElementChild);
      const span = center(band.lastElementChild) - first;
      if (!span) return;
      const last = this.#rows.length - 1;
      const index = Math.round((event.clientX - first) / span * last);
      this.#select(Math.max(0, Math.min(last, index)), true);
    }

    #summarize() {
      const count = this.#changes.length;
      const changes = count ? this.fmt.num(count) + (count === 1 ? ' change' : ' changes') : 'No changes';
      const text = changes + ' in ' + this.fmt.num(this.#rows.length) + ' checks.';
      if (this.summary.textContent !== text) this.summary.textContent = text;
    }

    update(history, now) {
      const rows = meshChecks(history);
      const families = meshFamilies.filter(([key]) => rows.some(row => row[key] && row[key] !== 'not_configured'));
      const visible = families.length > 0 && rows.length > 1;
      this.section.hidden = !visible;
      if (!visible) {
        this.#rows = [];
        this.#tracks = [];
        this.#at = undefined;
        this.#changes = [];
        this.buttons.update([], 0, 0);
        this.summary.textContent = '';
        for (const item of this.legend.values()) item.hidden = true;
        this.container.replaceChildren();
        this.control.max = this.control.value = '0';
        this.control.removeAttribute('aria-valuetext');
        this.onSelection();
        this.prefix.data = this.clock.textContent = this.separator.textContent = this.position.textContent = '';
        return;
      }
      this.time = this.fmt.historyClock(rows[0].at, rows.at(-1).at, now).format;
      if (rows.length === this.#rows.length && rows.every((row, i) =>
        row.at === this.#rows[i].at && meshFamilies.every(([key]) => row[key] === this.#rows[i][key]))) {
        // A profile change or a new day can relabel a check without changing its state.
        this.#summarize();
        const index = Number(this.control.value);
        if (this.output.textContent !== this.#label(index).join(' · ')) this.#select(index);
        return;
      }
      this.#rows = rows;
      // Changes across several networks at one check are one destination.
      this.#changes = [];
      for (let i = 1; i < rows.length; i++) {
        if (families.some(([key]) => rows[i][key] !== rows[i - 1][key])) this.#changes.push(i);
      }
      this.#summarize();
      const keys = new Set();
      this.control.max = String(rows.length - 1);
      this.#tracks = families.map(([key, name]) => {
        const track = element('div', '');
        track.className = 'mesh-track';
        const state = element('span', '');
        const band = element('div', '');
        band.className = 'mesh-band';
        band.setAttribute('aria-hidden', 'true');
        for (const row of rows) {
          const mark = element('i', '');
          mark.dataset.state = row[key];
          keys.add(this.legend.has(row[key]) ? row[key] : undefined);
          band.append(mark);
        }
        track.append(element('strong', name), state, band);
        return { key, name, track, state, band };
      });
      for (const [key, item] of this.legend) item.hidden = !keys.has(key);
      this.container.replaceChildren(...this.#tracks.map(item => item.track));
      const pinned = rows.findIndex(row => row.at === this.#at);
      this.#select(pinned < 0 ? rows.length - 1 : pinned);
    }

    #label(index) {
      const rows = this.#rows;
      const prefix = index === rows.length - 1 ? 'Latest' : 'Selected';
      return [prefix, this.time(rows[index].at), `Check ${index + 1} of ${rows.length}`];
    }

    #select(index, focus = false) {
      const rows = this.#rows;
      const row = rows[index];
      if (!row) return;
      const latest = index === rows.length - 1;
      this.#at = latest ? undefined : row.at;
      this.control.value = String(index);
      this.buttons.update(this.#changes, index, rows.length - 1);
      this.onSelection();
      const [prefix, time, position] = this.#label(index);
      this.prefix.data = prefix + ' · ';
      this.clock.textContent = time;
      this.separator.textContent = ' · ';
      this.position.textContent = position;
      const labels = [this.output.textContent];
      for (const { key, name, state, band } of this.#tracks) {
        band.querySelector('[data-selected]')?.removeAttribute('data-selected');
        band.children[index].setAttribute('data-selected', '');
        const current = pathState.get(row[key]);
        const before = index && row[key] !== rows[index - 1][key] ? pathState.get(rows[index - 1][key]) : '';
        state.textContent = before ? `${before} → ${current}` : current;
        labels.push(name + ' ' + current + (before ? ', previously ' + before : ''));
      }
      this.control.setAttribute('aria-valuetext', labels.join(' · '));
      if (focus) focusChartCursor(this.control);
    }
  }

  // Leave browser history, host shortcuts and input composition alone.
  function plainKey(event) {
    return !(event.defaultPrevented || event.isComposing || event.altKey || event.metaKey ||
      event.ctrlKey || event.shiftKey);
  }

  const plainEscape = event => event.key === 'Escape' && plainKey(event);

  // The overview shortcuts and the reports table share one warning selection.
  // Retire changed identities while the old rows still hold the user's focus.
  class MeshWarnings {
    #root;
    #list;
    #notice;
    #table;
    #revisions = new WeakMap();

    constructor(root, inspect) {
      this.#root = root;
      this.#list = root.getElementById('mesh-outages');
      this.#notice = root.getElementById('mesh-change');
      this.#table = root.getElementById('paths-table');
      this.#list.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (button && !button.closest('[hidden]')) inspect(button);
      });
      this.#notice.addEventListener('click', ({ currentTarget }) => {
        if (currentTarget.closest('[hidden]')) return;
        // Resolve on activation. A second check may have replaced the
        // shortcut again while the reader was considering the notice.
        const key = currentTarget.dataset.issue;
        const origin = Array.from(this.#list.children).find(button => button.value === key);
        if (origin && this.report(key)) inspect(origin);
      });
    }

    report(key) {
      return [...this.#table.querySelectorAll('[data-mesh-outage]')].find(row => row.dataset.meshOutage === key);
    }

    get #selected() {
      return this.#table.querySelector('[data-mesh-outage][aria-current]');
    }

    get selectedKey() {
      return this.#selected?.dataset.meshOutage;
    }

    select(row) {
      row.setAttribute('aria-current', 'true');
      this.syncSettings(this.#table);
    }

    clear() {
      const current = this.#selected;
      if (current) {
        current.removeAttribute('aria-current');
        this.syncSettings(this.#table);
      }
      this.#clearNotice();
    }

    #clearNotice() {
      const notice = this.#notice;
      if (notice.hidden) return;
      if (this.#root.activeElement === notice) {
        const overview = this.#root.getElementById('page-sources').hidden;
        this.#root.getElementById(overview ? 'go-sources' : 'coverage-title').focus({ preventScroll: true });
      }
      notice.hidden = true;
      notice.textContent = '';
      delete notice.dataset.issue;
    }

    #retire(button, issue) {
      const table = this.#table;
      const row = this.report(issue.key);
      const active = this.#root.activeElement;
      const fromOverview = active === button || active?.closest('#setup-preview li')?.dataset.issue === issue.key;
      const selected = row?.hasAttribute('aria-current');
      const moveFocus = fromOverview || row?.contains(active) || (selected && active === table);
      const visible = fromOverview && reportInView(active);
      row?.removeAttribute('aria-current');
      button.remove();
      const notice = this.#notice;
      if (!moveFocus && (!selected || active === notice)) return;
      const anchor = fromOverview ? this.#root.getElementById('overview-mesh') : table;
      anchor.before(this.#root.getElementById('mesh-change-status'));
      notice.dataset.issue = issue.key;
      notice.replaceChildren(element('span', issue.alias + ' may have changed.'), element('strong', 'View current report'));
      notice.hidden = false;
      if (moveFocus) {
        notice.focus({ preventScroll: true });
        if (visible) notice.scrollIntoView?.({ block: 'center', behavior: 'instant' });
      }
    }

    update(outages) {
      const list = this.#list;
      const notice = this.#notice;
      if (!notice.hidden && !outages.has(notice.dataset.issue)) this.#clearNotice();
      if (!list.childElementCount && !outages.size) return;
      for (const button of Array.from(list.children)) {
        const issue = outages.get(button.value);
        // Two legacy snapshots can both omit the marker. Never match a
        // malformed value or carry focus across an upgrade or downgrade.
        if (issue && (issue.revision === null || issue.revision !== this.#revisions.get(button))) {
          this.#retire(button, issue);
        }
      }
      sourceButtons(list, outages.values(), this.#root.getElementById('go-sources'), (button, { name, reason, revision }) => {
        if (button.firstChild) return;
        this.#revisions.set(button, revision);
        button.className = 'source-count';
        button.setAttribute('aria-controls', 'paths-table');
        button.setAttribute('aria-label', name + '. ' + reason + '. View report');
        const label = element('span', name);
        label.append(element('small', reason));
        button.append(label);
      });
    }

    appendSettings(parent, row, disabled = false) {
      const failure = meshServerIssue(row) || hasEntryError(row);
      if (!failure && !disabled && !meshLimit(row)) return;
      const destination = Array.from(this.#root.getElementById('mesh-destinations').children)
        .find(item => item.dataset.families.split(' ').includes(row.family));
      if (!destination) return;
      const link = destination.cloneNode(true);
      link.toggleAttribute('data-skipped', !failure && !disabled);
      parent.append(link);
    }

    // Keep the single settings link beside the selected warning. Otherwise
    // prefer the first visible failure to a skipped check.
    syncSettings(container) {
      const chosen = new Map();
      const links = container.querySelectorAll('.mesh-action');
      for (const link of links) {
        const row = link.closest('tr');
        if (row?.hidden) continue;
        const key = link.dataset.families;
        const previous = chosen.get(key);
        if (!previous || row?.hasAttribute('aria-current') ||
            (previous.hasAttribute('data-skipped') && !link.hasAttribute('data-skipped'))) chosen.set(key, link);
      }
      // Avoid hiding a focused link even briefly while comparing siblings.
      for (const link of links) link.hidden = chosen.get(link.dataset.families) !== link;
    }
  }

  // Own the mounted rows and their controls. The panel decides which
  // snapshot to show and restores focus after the filters have run.
  class ReportRows {
    #body;
    #headers;
    #channelTip;
    #sensorActions;
    #fmt;
    #meshWarnings;
    #keys = new WeakMap();

    constructor(root, fmt, meshWarnings) {
      this.#body = root.getElementById('coverage-rows');
      this.#headers = root.getElementById('paths-table').querySelectorAll('th');
      this.#channelTip = root.getElementById('path-channel-tip');
      this.#sensorActions = root.getElementById('sensor-actions');
      this.#fmt = fmt;
      this.#meshWarnings = meshWarnings;
    }

    update(rows, context, active) {
      const next = this.#reconcile(rows, { ...context, fmt: this.#fmt });
      // Preserve the real HA settings links before retiring their parent rows.
      for (const link of this.#body.querySelectorAll('.sensor-action')) {
        if (!next.includes(link.closest('tr'))) this.#sensorActions.append(link);
      }
      orderRows(this.#body, next, active?.closest('tr'));
      let hasChannels = false, hasChannelSignals = false;
      for (const row of next) {
        const readings = pathReadings.get(row);
        if (readings?.channels) hasChannels = true;
        if (readings?.signals?.size) hasChannelSignals = true;
        if (hasChannels && hasChannelSignals) break;
      }
      this.#channelTip.toggleAttribute('hidden', !hasChannels);
      this.#channelTip.querySelector('span').toggleAttribute('hidden', !hasChannelSignals);
    }

    // Only unambiguous rows receive a key. Look them up in the current table,
    // so a removed device can't reclaim a detached control on a later poll.
    #reconcile(rows, context) {
      const mounted = new Map();
      const format = context.fmt.short;
      for (const tr of this.#body.children) {
        const cached = this.#keys.get(tr);
        if (cached && cached.format === format) mounted.set(cached.signature, tr);
      }
      const seen = new Set(), duplicates = new Set();
      const reports = rows.map(row => {
        const model = reportModel(row, context);
        const signature = reportKey(row, context, model);
        if (seen.has(signature)) duplicates.add(signature);
        seen.add(signature);
        return { row, model, signature };
      });
      return reports.map(({ row, model, signature }) => {
        const unique = signature && !duplicates.has(signature);
        const previous = unique && mounted.get(signature);
        if (previous) {
          refreshReportTime(previous, model, context.comparisons.get(row));
          return previous;
        }
        const tr = this.#create(row, context, model);
        if (unique) this.#keys.set(tr, { signature, format });
        return tr;
      });
    }

    signal(alias, gap = false) {
      return Array.from(this.#body.children).find(row => gap
        ? row.dataset.signalAlias === alias && row.matches('[data-signal-gap][data-selected-sensor]')
        : row.dataset.currentSignal === alias);
    }

    enableTimes(row) {
      const age = row.querySelector('.signal-current-age');
      const at = Number(row.dataset.reportAt);
      if (!age || !(at > 0 && at <= 8640000000000)) return;
      const toggle = element('button', '');
      toggle.type = 'button';
      toggle.className = 'signal-time-toggle';
      toggle.setAttribute('aria-label', age.textContent + ', report times for ' + row.dataset.currentSignal);
      toggle.setAttribute('aria-expanded', 'false');
      age.replaceWith(toggle);
      toggle.append(age);
    }

    showTimes(row, open) {
      const toggle = row.querySelector('.signal-time-toggle');
      row.toggleAttribute('data-times-open', open);
      toggle?.setAttribute('aria-expanded', String(open));
      if (!open) {
        toggle?.removeAttribute('aria-describedby');
        row.querySelector('.sensor-at')?.remove();
        return;
      }
      const stamp = element('div', '');
      stamp.className = 'sensor-at';
      stamp.id = 'signal-times-' + row.dataset.currentSignal.slice('HA signal '.length);
      const latest = Number(row.dataset.reportAt);
      const prior = Number(row.dataset.previousAt);
      const paired = Number.isFinite(prior);
      let day;
      for (const at of paired ? [latest, prior] : [latest]) {
        const parts = this.#fmt.stamp(at, this.#fmt.datedParts, null);
        if (!parts) continue;
        const key = this.#fmt.stamp(at, this.#fmt.dayAndOffset);
        if (day !== key) stamp.append(element('bdi', parts[0] + (paired ? '' : ',')), ' ');
        day = key;
        const time = element('time', '');
        time.dateTime = new Date(at * 1000).toISOString();
        time.append(element('bdi', parts[1]));
        if (paired) {
          const line = element('div', '');
          line.append(at === latest ? 'Latest ' : 'Previous ', time);
          stamp.append(line);
        } else stamp.append(time);
      }
      row.cells[3].append(stamp);
      toggle?.setAttribute('aria-describedby', stamp.id);
    }

    restoreTimes(expanded) {
      // Rebuild open details only from the latest visible reports. Aliases never supply readings.
      for (const previous of expanded) {
        const row = this.signal(previous.dataset.currentSignal);
        if (row && row !== previous && !row.hidden && row.querySelector('.signal-time-toggle')) this.showTimes(row, true);
      }
    }

    #reportSource(tr, row, { validSignal, gap, match }, options, outage, controller) {
      const label = outage ? outage.alias || null : sensorKind(row) && !signalAlias(row.source) ? null : row.source;
      if (sensorKind(row) && label) tr.dataset.signalAlias = label;
      if (row.kind === 'ble_scanner' && label) tr.dataset.scannerAlias = label;
      if (row.kind === 'mesh_cache' && row.scope === 'ha_mesh' && typeof label === 'string') {
        tr.dataset.meshSource = pathSearchText(label);
      }
      const source = element('td', label ?? pathScope.get(row.scope));
      if (match) source.replaceChildren(radioButton(match));
      if (label && (row.scope === 'relay' || row.scope === 'ha_entity')) {
        source.append(Object.assign(element('div', pathScope.get(row.scope)), { className: 'muted' }));
      }
      if (match) {
        const levels = {};
        for (const { key, value } of match.readings) {
          if (key === 'rssi_dbm') levels.dbm = [value];
          if (key === 'snr_db') levels.db = [value];
        }
        pathReadings.set(tr, levels);
        const facts = element('div', '');
        facts.className = 'radio-facts';
        const values = [...match.channel, ...match.readings.map(reading => reading.text)];
        if (match.windowLabel) values.push(match.windowLabel);
        for (const text of values) {
          facts.append(element('span', text), ' ');
        }
        source.append(facts);
      } else if (!validSignal && !gap) {
        const guide = element('div', pathGuide(this.#fmt, row, controller, options));
        guide.className = 'muted path-guide';
        if (row.scope === 'core' && row.state === 'no_interface') tr.dataset.adapterAdvice = '';
        if (row.kind === 'mesh_cache') {
          this.#meshWarnings.appendSettings(guide, row, row.state === 'disabled' && options.providers.has(row));
        }
        source.append(guide);
      }
      return source;
    }

    #create(row, { options, comparisons, kind, group }, model) {
      const { validSignal, gap, invalidSignal, basis, when, splitTime, change } = model;
      const tr = element('tr', '');
      tr.dataset.pathKind = row.kind;
      const outage = meshOutage(row);
      const controller = row.kind === 'mesh_cache' && row.family === 'zwave' ? controllerGroups(this.#fmt, row) : undefined;
      if (gap) tr.dataset.signalGap = '';
      if (gap?.action) tr.dataset.sensorAction = gap.action;
      if (disabledSignal(row)) tr.dataset.sensorAction = 'entities';
      if (gap && row.state === 'waiting' && row.waiting_reason === 'missing') tr.dataset.missingSensor = '';
      if (selectedSensor(row) && (validSignal || gap)) tr.dataset.selectedSensor = '';
      const source = this.#reportSource(tr, row, model, options, outage, controller);
      const evidence = element('td', row.kind === 'mesh_cache' ? meshNames.get(row.family) ?? 'Mesh diagnostics' : pathKind.get(row.kind));
      let detail = wifiPaths.get(row.method);
      if (row.kind === 'wifi_interface') {
        detail = '';
        const [up, down, unknown] = [row.counts?.up, row.counts?.down, row.counts?.unknown];
        if (['reported', 'partial'].includes(row.state) && [up, down, unknown].every(n => Number.isSafeInteger(n) && n >= 0)) {
          detail = `${this.#fmt.num(up)} up · ${this.#fmt.num(down)} down${unknown ? ` · ${this.#fmt.num(unknown)} unreadable` : ''}`;
          tr.dataset.interfaceCounts = '';
        }
      }
      if (validSignal) {
        pathReadings.set(tr, { [isDbSensor(row) ? 'db' : 'dbm']: [sensorLevel(row)] });
        evidence.replaceChildren(Object.assign(element('span', evidence.textContent), { className: 'signal-shared' }));
        tr.dataset.currentSignal = row.source;
        tr.setAttribute('aria-describedby', 'paths-note');
        tr.dataset.reportAt = String(row.at);
      }
      if (sensorKind(row)) detail = validSignal ? sensorValue(this.#fmt, row, sensorLevel(row)) : '';
      if (row.kind === 'ble_scanner') {
        tr.className = 'scanner-row';
        if (scannerStopped(row)) tr.dataset.scannerStopped = '';
        if (scannerActivity(row)) tr.dataset.scannerActivity = row.scan_state;
        const mode = runningScanMode(row);
        if (mode) tr.dataset.scanMode = mode;
        detail = '';
        if (model.readings) {
          if (group && row.source && row.scope === 'ha') tr.dataset.scannerGroup = '';
          if (scannerTx(row)) tr.dataset.scannerTx = '';
          setScannerFilters(tr, row, kind);
          const type = bleTypes.get(row.scanner_type);
          if (row.scanner_type === 'remote') evidence.textContent = type;
          else if (type) evidence.append(' · ' + type);
          const readings = model.readings;
          if (readings.signalGap) tr.dataset.scannerGap = '';
          const details = scannerDetails(row, readings);
          if (details.childElementCount) evidence.append(details);
        }
      }
      if (row.kind === 'radio_metrics') detail = row.medium;
      if (row.kind === 'mesh_cache') {
        if (currentMesh(this.#fmt, row, controller)) tr.dataset.currentMesh = '';
        if (meshSetup(this.#fmt, row)) tr.dataset.meshSetup = '';
        if (meshLimit(row)) tr.dataset.meshLimit = '';
        if (outage) tr.dataset.meshOutage = outage.key;
        if (meshEntryGap(row)) tr.dataset.meshEntry = '';
        if (row.family === 'zwave') {
          evidence.classList.add('controller-report', 'mesh-evidence');
          appendControllerReport(evidence, this.#fmt, row, controller);
          const channels = controller.find(group => group.kind === 'background')?.slots;
          if (row.scope === 'ha_mesh' && channels) pathReadings.set(tr, { channels });
        } else if (['zigbee', 'matter_thread', 'matter_wifi', 'matter_ethernet'].includes(row.family)) {
          appendMeshReportReadings(tr, evidence, this.#fmt, row);
          if (row.family === 'zigbee') {
            detail = [...zigbeeRoleSummary(this.#fmt, row), ...zigbeeSettings(this.#fmt, row)].join(' · ');
          }
        } else detail = meshReadings(this.#fmt, row).join(' · ');
      }
      if (row.kind === 'rf_power' && row.state === 'reported' && Number.isFinite(row.start_hz) && Number.isFinite(row.end_hz)) {
        detail = `${this.#fmt.mhz(row.start_hz)} – ${this.#fmt.mhz(row.end_hz)} · ${row.unit}`;
      }
      if (row.kind === 'rf_survey') {
        detail = surveyName(row.method);
        if (row.state === 'reported' && Number.isFinite(row.covered_hz)) detail += ` · ${this.#fmt.mhz(row.covered_hz)} measured`;
      }
      if (detail) evidence.append(Object.assign(element('div', detail), { className: 'muted' }));
      if (change) {
        const comparison = comparisons.get(row);
        const previous = element('div', '');
        previous.className = 'signal-comparison';
        previous.append(element('span', change));
        if (comparison) {
          tr.dataset.previousAt = String(comparison.at);
          const report = element('div', '');
          const title = element('span', 'Previous');
          title.append(Object.assign(element('span', ' report'), { className: 'signal-shared' }));
          const detail = element('span', '');
          const value = element('span', comparison.value);
          value.className = 'signal-prior-value';
          const elapsed = element('span', comparison.age);
          elapsed.className = 'signal-prior-age';
          detail.append(value, ' · ', elapsed);
          report.append(title, ' ', detail);
          previous.append(report);
        }
        evidence.append(previous);
      }
      const status = element('td', invalidSignal ? 'Reading unavailable' : disabledSignal(row) ? 'Disabled sensor found'
        : gap?.status ?? pathState.get(row.state) ?? 'Unknown');
      if (gap) status.append(Object.assign(element('div', gap.guide), { className: 'muted path-guide' }));
      if (group && !group.partial && row.kind === 'ble_scanner' && row.scope === 'ha' && row.source === null) {
        status.textContent = group.label;
      }
      if (row.kind === 'mesh_cache') {
        if (partialMesh(row) && ['reported', 'loaded'].includes(row.state)) status.textContent = 'Partial coverage';
        if (outage) status.textContent = outage.reason;
        if (meshLimit(row)) status.append(element('div', meshLimit(row)));
        if (partialMesh(row)) status.append(element('div', entryProgress(this.#fmt, row)));
        for (const pair of entryStates(row)) {
          const line = element('div', entryLabel(this.#fmt, pair));
          if (entryErrors.has(pair[0])) {
            tr.dataset.meshFailed = '';
            line.className = 'entry-error';
          }
          status.append(line);
        }
      }
      const time = element('td', when);
      if (gap && row.state === 'waiting') time.dataset.noReport = '';
      if (splitTime) {
        const prefix = element('span', basis + ' ');
        prefix.className = 'signal-received';
        const elapsed = element('span', when.slice(basis.length + 1));
        elapsed.className = gap ? 'signal-gap-age' : 'signal-current-age';
        time.replaceChildren(prefix, elapsed);
      } else setReportTime(time, basis, when);
      tr.append(source, evidence, status, time);
      if (validSignal) this.enableTimes(tr);
      labelTableRow(tr, this.#headers);
      return tr;
    }
  }

  // Search belongs to the reader. A shortcut can displace it until the
  // reader edits the filter, returns to Overview or loses access to reports.
  class ReportFilters {
    #root;
    #fmt;
    #meshWarnings;
    #onEdit;
    #groups;
    #filter;
    #table;
    #scanners = {};
    #scannerSearch;
    #previous;
    #temporaryGroup;

    constructor(root, fmt, meshWarnings, { currentReading, onEdit }) {
      this.#root = root;
      this.#fmt = fmt;
      this.#meshWarnings = meshWarnings;
      this.#onEdit = onEdit;
      this.#table = root.getElementById('paths-table');
      this.#groups = root.getElementById('path-groups');
      this.#filter = root.getElementById('path-filter');
      const filter = this.#filter;
      filter.addEventListener('input', () => this.#render(true));
      const tips = this.#get('path-tips');
      const toggleTips = this.#get('path-tips-toggle');
      toggleTips.addEventListener('click', () => this.#showTips(tips.hidden));
      tips.addEventListener('click', event => {
        const sample = event.target.closest('button');
        if (!sample || sample.closest('[hidden]')) return;
        const connection = sample.closest('#path-connection-tips');
        filter.value = sample.value;
        this.#render(true);
        filter.focus();
        if (connection) filter.setSelectionRange(filter.value.length, filter.value.length);
        else filter.setSelectionRange(filter.value.indexOf(' ') + 1, filter.value.lastIndexOf(' '));
      });
      this.#get('scanner-search-dismiss').addEventListener('click', () => {
        this.#scannerSearch = undefined;
        this.#checkScannerSearch(pathQuery(filter.value));
        filter.focus();
      });
      const groups = this.#groups;
      for (const value of ['', ...pathGroups.keys()]) {
        const input = Object.assign(document.createElement('input'), {
          type: 'radio', name: 'path-kind', value, checked: !value, id: 'path-kind-' + groups.childElementCount,
        });
        const label = element('label', (value || 'All') + ' ');
        label.htmlFor = input.id;
        label.prepend(input);
        label.append(element('span', ''));
        groups.append(label);
      }
      groups.addEventListener('change', () => this.#render(true));
      this.#get('path-tools').addEventListener('keydown', event => {
        if (!plainEscape(event) || event.repeat) return;
        if (tips.hidden && this.#get('path-clear').hidden) return;
        event.preventDefault();
        event.stopPropagation();
        if (!tips.hidden) {
          if (tips.contains(event.target)) toggleTips.focus();
          this.#showTips(false);
          return;
        }
        this.clear();
        filter.focus();
      });
      this.#get('path-restore').addEventListener('click', () => this.#restore());
      const results = this.#table;
      let fromSearch = false;
      filter.addEventListener('keydown', event => {
        if (event.key !== 'Enter' || event.repeat || !plainKey(event) || results.closest('[hidden]')) return;
        if (!currentReading(filter)) return;
        event.preventDefault();
        event.stopPropagation();
        this.#showTips(false);
        results.scrollTop = 0;
        results.focus({ preventScroll: true });
        fromSearch = true;
        results.scrollIntoView?.({ block: 'center', behavior: 'instant' });
      });
      results.addEventListener('blur', () => { fromSearch = false; });
      results.addEventListener('keydown', event => {
        if (!plainEscape(event) || event.repeat || event.target !== results || !(fromSearch || this.#previous)) return;
        event.preventDefault();
        event.stopPropagation();
        if (fromSearch) {
          filter.focus({ preventScroll: true });
          filter.scrollIntoView?.({ block: 'center', behavior: 'instant' });
        } else this.#restore();
      });
      this.#get('path-clear').addEventListener('click', () => {
        this.clear();
        filter.focus();
      });
    }

    #get(id) { return this.#root.getElementById(id); }

    #text(id, text) {
      const node = this.#get(id);
      if (node.textContent !== text) node.textContent = text;
    }

    get scanners() { return this.#scanners; }
    get warning() { return this.#scannerSearch?.warning; }

    keepSearch() {
      // Only a valid, empty update can keep a reader's own search alive.
      const filter = this.#filter;
      return !this.#get('path-tools').hidden && !this.#temporaryGroup && !this.#previous &&
        (this.#root.activeElement === filter || !!filter.value || !!this.#groups.querySelector(':checked').value);
    }

    leavePage() {
      this.#showTips(false);
      if (this.#temporaryGroup) this.#apply(this.#temporaryGroup);
    }

    refresh(scanners) {
      this.#scanners = scanners;
      // A shortcut may displace a numbered search across several live checks.
      trackScannerSearch(this.#previous?.scanner, scanners.roster);
      this.#render();
    }

    #checkScannerSearch({ scanner, number }) {
      const alias = boundedInt(number, 1, 128) ? scanner : undefined;
      if (alias !== this.#scannerSearch?.alias) this.#scannerSearch = alias ? { alias, number } : undefined;
      trackScannerSearch(this.#scannerSearch, this.#scanners.roster);
      const warning = this.#scanners.kind && this.#scannerSearch?.warning;
      this.#text('scanner-search-change', warning || '');
      this.#get('scanner-search-dismiss').toggleAttribute('hidden', !warning);
    }

    #snapshot() {
      return {
        group: this.#groups.querySelector(':checked'),
        query: this.#filter.value, scanner: this.#scannerSearch,
      };
    }

    #apply({ group, query, previous, scanner }, returnTo) {
      group.checked = true;
      this.#filter.value = query;
      this.#scannerSearch = scanner;
      this.#render(true, previous, returnTo);
    }

    showSensorList() {
      // Respect a search that already leads to a reading. Otherwise show
      // just the sensor entries until the reader edits the filter or leaves.
      if (this.#groups.hidden || (!this.#get('path-clear').hidden &&
          this.#table.querySelector('[data-current-signal]:not([hidden])'))) return;
      this.inspectGroup('Sensors');
    }

    inspectGroup(name, navigate) {
      const group = [...this.#groups.querySelectorAll('input')].find(input => input.value === name);
      if (!group || group.disabled) return;
      navigate?.();
      const saved = this.#snapshot();
      if (saved.group !== group || saved.query) {
        // A count opens the entire group. Leave the prior search intact until the reader edits.
        const previous = this.#get('path-clear').hidden ? this.#previous : saved;
        const original = { ...saved, previous: this.#previous };
        this.#apply({ group, query: '', previous }, original);
      }
      if (navigate) this.#get('coverage-title').scrollIntoView?.({ block: 'start', behavior: 'instant' });
    }

    clear(remember = false) {
      const previous = remember && !this.#get('path-clear').hidden ? this.#snapshot() : undefined;
      this.#apply({ group: this.#groups.querySelector('input'), query: '', previous });
    }

    #restore() {
      if (!this.#previous) return;
      this.#apply(this.#previous);
      this.#filter.focus();
    }

    #showTips(open) {
      const tips = this.#get('path-tips');
      if (tips.hidden === !open) return;
      tips.toggleAttribute('hidden', !open);
      this.#get('path-tips-toggle').setAttribute('aria-expanded', String(open));
      if (open) this.#connectionTips();
      else this.#get('path-connection-tips').querySelector('div').replaceChildren();
    }

    #connectionTips() {
      const tips = this.#get('path-connection-tips');
      const group = this.#groups.querySelector(':checked').value;
      const keys = new Set();
      if (!group || group === 'Bluetooth') {
        // A new search replaces the current terms, so include hidden matches.
        for (const row of this.#get('coverage-rows').querySelectorAll('[data-review-scanner]')) {
          keys.add(pathReadings.get(row)?.connection);
        }
      }
      const choices = connectionChoices.filter(item => keys.has(item.key));
      sourceButtons(tips.querySelector('div'), choices, this.#get('path-tips-toggle'), (button, item) => {
        if (button.textContent !== item.label) button.textContent = item.label;
      });
      tips.toggleAttribute('hidden', !choices.length);
      tips.querySelector('p').toggleAttribute('hidden', !keys.has('free slots') && !keys.has('slots full'));
    }

    #render(resetScroll = false, previous, returnTo) {
      if (resetScroll) this.#onEdit();
      const table = this.#table;
      const filter = this.#filter;
      const rows = this.#get('coverage-rows').children;
      const groups = this.#groups;
      const searchable = !this.#get('path-tools').hidden;
      if (resetScroll || !searchable) {
        this.#showTips(false);
        this.#temporaryGroup = rows.length ? returnTo : undefined;
        this.#previous = rows.length ? previous : undefined;
      }
      this.#get('path-restore').toggleAttribute('hidden', !this.#previous);
      if (!searchable) {
        filter.value = '';
        groups.querySelector('input').checked = true;
      }
      const selected = groups.querySelector(':checked').value;
      const kinds = pathGroups.get(selected);
      const query = pathQuery(filter.value);
      this.#checkScannerSearch(query);
      const { terms } = query;
      if (!this.#get('path-tips').hidden) this.#connectionTips();
      const rotating = this.#scanners.group?.rotating && (!selected || selected === 'Bluetooth');
      const result = matchReportRows(rows, query, kinds, rotating);
      const { matches, total, waitingForScanner } = result;
      const count = this.#updateGroups(result, searchable, kinds);
      this.#get('path-clear').toggleAttribute('hidden', !filter.value && !kinds);
      if (!query.invalid) filter.removeAttribute('aria-invalid');
      else if (!filter.hasAttribute('aria-invalid')) filter.setAttribute('aria-invalid', 'true');
      const waitingForCapacity = rotating && !query.scanner && !query.meshSource && (query.connection || query.level?.unit === 'slots');
      const waitingForGroup = !total && (waitingForScanner || waitingForCapacity);
      const freeOnly = query.connection === 'free slots' && !terms.length && !query.meshSource && !query.level && query.channel === undefined;
      this.#text('path-count', !searchable ? ''
        : query.invalid === 'channel' ? 'Search for one channel at a time, like channel 6.'
        : query.invalid === 'source' ? 'Search for one controller or Matter server at a time.'
        : query.invalid === 'slots' ? 'Use a whole number of free slots, like ≥ 2 slots.'
        : query.invalid === 'connection' ? 'Choose one Bluetooth connection filter at a time.'
        : query.invalid ? 'Use one comparison with a unit, like < -70 dBm or ≥ 10 dB.'
        : !rows.length ? 'No entries yet. New matches will appear here.'
        : waitingForGroup ? 'No match in this group. Your search will check the next scanner group.'
        : !total && freeOnly ? 'No scanner reported a free slot at the last check.'
        : !total && result.channelFound ? 'No matching signal. Remove the dBm value to see reports for channel ' + this.#fmt.num(query.channel) + '.'
        : !total ? 'No results. Try a different search.'
        : !count ? 'No results for ' + selected + '. Choose All to see ' + this.#entries(total) + '.'
        : count < rows.length ? this.#fmt.num(count) + ' of ' + this.#entries(rows.length) : this.#entries(count));
      this.#updateNotes(query, result, { count, rotating, waitingForGroup });
      if (matches.has('mesh_cache')) this.#meshWarnings.syncSettings(table);
      table.toggleAttribute('hidden', !count);
      this.#updateActions(result);
      if (resetScroll) table.scrollTop = 0;
    }

    #entries(n) {
      // A disabled input and a check without a reading both have a row.
      return this.#fmt.num(n) + (n === 1 ? ' entry' : ' entries');
    }

    #updateGroups({ matches, total }, searchable, kinds) {
      const groups = this.#groups;
      const active = this.#root.activeElement;
      let choices = 0;
      let count = total;
      for (const input of groups.querySelectorAll('input')) {
        const group = pathGroups.get(input.value);
        const size = group ? group.reduce((sum, kind) => sum + (matches.get(kind) ?? 0), 0) : total;
        if (input.checked) count = size;
        // A selected source stays available through a temporary loss of reports.
        const hide = !input.checked && !!group && !group.some(kind => matches.has(kind));
        input.toggleAttribute('disabled', hide);
        input.parentElement.toggleAttribute('hidden', hide);
        const badge = input.parentElement.lastElementChild;
        const number = hide || !searchable ? '' : this.#fmt.num(size);
        if (badge.textContent !== number) {
          badge.textContent = number;
          if (number) input.setAttribute('aria-label', (input.value || 'All') + ', ' + this.#entries(size));
          else input.removeAttribute('aria-label');
        }
        if (!hide && input.value) choices++;
      }
      groups.toggleAttribute('hidden', !kinds && choices < 2);
      if (searchable && groups.contains(active)) {
        if (groups.hidden) this.#filter.focus();
        else if (active.disabled) groups.querySelector(':checked').focus();
      }
      return count;
    }

    #updateNotes(query, result, { count, rotating, waitingForGroup }) {
      const table = this.#table;
      const { visible } = result;
      const { terms } = query;
      const notes = [];
      if (query.level?.unit === 'dbm' && table.querySelector('[data-current-mesh]:not([hidden])')) {
        notes.push('A range matches if either end meets the limit.');
      }
      if (this.#previous) notes.push(this.#temporaryGroup && !this.#temporaryGroup.previous
        ? 'Back to Overview restores your filter.'
        : 'Choose Restore previous filter to return to your search. Escape restores it when the table itself has focus.');
      const mode = terms.length === 1 && (terms[0] === 'active' || terms[0] === 'passive') ? terms[0] : null;
      if (mode && table.querySelector('[data-path-kind="ble_scanner"]:not([hidden]):not([data-scan-mode="' + mode + '"])')) {
        notes.push('This includes mode settings. Search for “' + mode + ' scan” to find scanners running in that mode at the last check.');
      }
      if (rotating && !waitingForGroup) notes.push('Bluetooth · ' + this.#scanners.group.label + '. Reports rotate with each check.');
      if (count && query.connection === 'no slot count') notes.push('Connection support is confirmed. The free slot count is unknown.');
      if (count && query.level?.unit === 'slots') notes.push('The limit applies to free slots per scanner at the last check.');
      if (visible.has('wifi_interface') && table.querySelector('[data-interface-counts]:not([hidden])')) {
        notes.push('“Up” means the Wi-Fi interface is enabled. It doesn’t tell you whether the adapter receives a signal.');
      }
      if (visible.has('mesh_cache')) {
        if (result.unpaired && result.unpaired === count) {
          notes.push('No separate signal reading for channel ' + this.#fmt.num(query.channel) + '. Signal covers the whole report.');
        } else if (result.unpaired) notes.push('Some reports show only an overall Wi-Fi signal.');
        else if (table.querySelector('[data-current-mesh]:not([hidden])')) notes.push('Mesh readings come from saved reports.');
        if (table.querySelector('tr:not([hidden]) .channel-signal')) notes.push('A channel and its signal can update at different times.');
      }
      const signalsOnly = result.signals > 0 && result.signals + result.gaps === count;
      table.toggleAttribute('data-signals-only', signalsOnly);
      if (result.hasSelected) {
        notes.push(result.hasMissing ? 'Missing sensors keep their numbers until you change your list.'
          : 'Sensor numbers follow the order in your settings.');
      }
      if (result.signals) {
        if (signalsOnly) notes.push('Times show when reports arrived.');
        if (result.hasRelative) {
          notes.push('dB can mean gain, loss or signal quality. Compare readings from one sensor.');
        }
        if (query.level?.unit === 'dbm') notes.push('Some sensors report transmit power.');
        notes.push('Sensors can repeat old values. Signal strength doesn’t tell you the frequency.');
      }
      this.#text('paths-note', notes.join(' '));
      this.#get('paths-note').toggleAttribute('hidden', !notes.length);
    }

    #updateActions(result) {
      // Keep one native link per destination. Place it inside the first
      // matching explanation so it stays out of the report search text.
      const actions = this.#get('sensor-actions');
      for (const action of ['list', 'entities']) {
        const link = this.#get('sensor-' + action + '-link');
        const guide = result.guides.get(action);
        const destination = guide ?? actions;
        if (link.parentElement !== destination) destination.append(link);
        link.toggleAttribute('hidden', !guide);
      }
      const available = result.scanners.size;
      this.#get('scanner-review-open').toggleAttribute('hidden', !available);
      this.#text('scanner-review-open', available === 2 ? 'Compare scanners'
        : available === 1 ? 'Review scanner' : 'Review scanners');
    }
  }

  // One return per report. Keep the actual caller, never a row number that
  // could point to a different radio after a refresh.
  class SourceNavigation {
    #reports = new Map();
    #destination;
    #restoreOrder;

    constructor(root, showOverview, onJump) {
      this.showOverview = showOverview;
      this.toggle = root.getElementById('source-nav-toggle');
      this.sections = root.getElementById('source-sections');
      this.fallback = root.getElementById('go-sources');
      this.overviewTitle = root.getElementById('overview-title');
      this.bands = root.getElementById('overview-wifi-bars');
      const page = root.getElementById('page-sources');
      this.toggle.addEventListener('click', () => this.#expand(this.sections.hidden));
      page.addEventListener('keydown', event => {
        if (!plainEscape(event) || event.repeat) return;
        if (!this.sections.hidden && event.target.closest('#source-nav')) {
          this.#expand(false);
          this.toggle.focus();
        } else {
          // Measurements can focus the report's table directly. Nested controls
          // and the table's own search restoration still get Escape first.
          const report = this.#report(event.target);
          if (!report?.origin || !this.#returnTarget(report, event.target)) return;
          this.#return(report);
        }
        event.preventDefault();
        event.stopPropagation();
      });
      for (const heading of page.querySelectorAll('.source-heading > :is(h2,h3)')) {
        const shortcut = element('button', '');
        shortcut.type = 'button';
        shortcut.setAttribute('aria-controls', heading.id);
        const back = element('button', '');
        back.type = 'button';
        back.className = 'source-back';
        back.hidden = true;
        const report = { heading, shortcut, back };
        this.#reports.set(heading.id, report);
        shortcut.addEventListener('click', () => {
          if (shortcut.closest('[hidden]') || heading.closest('[hidden]')) return;
          this.#expand(false);
          onJump(heading.id);
          this.remember(heading, shortcut);
          heading.focus({ preventScroll: true });
          heading.scrollIntoView?.({ block: 'start', behavior: 'instant' });
        });
        back.addEventListener('click', () => this.#return(report));
        this.sections.append(shortcut);
        heading.after(back);
      }
    }

    // Order the actual sections before focus moves into the page. Keyboard
    // and screen-reader navigation then follow the visible order. Polling
    // must not reshuffle sections while someone is reading or pressing.
    leadWith(target) {
      const section = target.closest('.paired > .ble-section, #page-sources > .coverage');
      if (!section || this.#restoreOrder) return;
      const parent = section.parentElement;
      const first = parent.id === 'page-sources' ? parent.querySelector('#source-nav').nextElementSibling
        : parent.firstElementChild;
      if (section === first) return;
      const next = section.nextElementSibling;
      this.#restoreOrder = () => parent.insertBefore(section, next);
      parent.insertBefore(section, first);
    }

    restoreOrder() {
      this.#restoreOrder?.();
      this.#restoreOrder = undefined;
    }

    // Keep an unchanged shortcut connected. A new report or adapter gets
    // a new button so an unfinished press cannot follow it across a poll.
    setOverviewAction(label, target, observer, identity, focused) {
      const current = this.fallback;
      if (current.dataset.target === target && current.textContent === label &&
          this.#destination === identity) return;
      const next = current.cloneNode(false);
      next.textContent = label;
      next.dataset.target = target;
      next.dataset.observer = observer ?? '';
      if (target === 'mesh-outage') next.value = identity.value;
      else next.removeAttribute('value');
      this.#destination = identity;
      const active = current.getRootNode().activeElement === current;
      const visible = active && reportInView(current);
      this.fallback = next;
      current.replaceWith(next);
      if (active) {
        // A disappearing control elsewhere may already have handed off
        // focus during this update. Keep that handoff on the new shortcut.
        const destination = current === focused ? this.overviewTitle : next;
        destination.focus({ preventScroll: true });
        if (visible && !reportInView(destination)) destination.scrollIntoView?.({ block: 'center', behavior: 'instant' });
      }
    }

    #report(node) {
      return this.#reports.get(node.closest('section[aria-labelledby]')?.getAttribute('aria-labelledby'));
    }

    #returnTarget(report, target) {
      if (target === report.heading || target === report.back) return true;
      // Shortcuts that land on the table can return from its empty state.
      // Leave Escape on native pickers and nested actions alone.
      if (!report.region) return false;
      return target === report.region ||
        (report.region.id === 'paths-table' && target.id === 'paths-empty') ||
        (report.region.id === 'wifi-link-table' && target.id === 'wifi-link-status');
    }

    #expand(open) {
      if (!open && this.sections.hidden) return;
      this.sections.hidden = !open;
      this.toggle.setAttribute('aria-expanded', String(open));
      for (const { heading, shortcut } of this.#reports.values()) {
        const visible = open && !heading.closest('[hidden]');
        shortcut.hidden = !visible;
        const label = visible ? heading.textContent : '';
        if (shortcut.textContent !== label) shortcut.textContent = label;
      }
    }

    browse() {
      this.#expand(true);
      this.toggle.focus();
    }

    remember(target, origin) {
      const report = this.#report(target);
      if (!report || !origin) return;
      const menu = origin === report.shortcut;
      const from = this.#report(origin);
      if (from === report) return;
      const label = menu ? 'Sections' : from?.heading.id === 'ble-title' ? 'Bluetooth'
        : from ? from.heading.textContent : 'Overview';
      report.origin = origin;
      // The button may be detached before Back is used. Keep its section.
      report.originHeading = from?.heading;
      const direct = target.id === 'wifi-link-table' || origin.closest('#measurements') ||
        (target.id === 'paths-table' && origin === this.fallback &&
          (origin.dataset.target === target.id || origin.dataset.target === 'mesh-outage'));
      report.region = direct && target.matches('[role="region"]') ? target : undefined;
      report.source = origin.dataset.interface ?? origin.dataset.observer;
      report.back.textContent = label;
      report.back.toggleAttribute('data-menu', menu);
      report.back.setAttribute('aria-label', 'Back to ' + (menu ? 'sections' : label));
      report.back.hidden = false;
    }

    origin(id) {
      return this.#reports.get(id)?.origin;
    }

    forget(id) {
      const report = this.#reports.get(id);
      if (!report?.origin) return;
      report.origin = report.originHeading = report.source = report.region = undefined;
      report.back.hidden = true;
      report.back.removeAttribute('data-menu');
      report.back.textContent = '';
      report.back.removeAttribute('aria-label');
    }

    #return(report) {
      const { origin, originHeading, shortcut, source } = report;
      if (!origin || report.back.closest('[hidden]')) return;
      this.forget(report.heading.id);
      if (origin === shortcut) this.#expand(true);
      else if (!originHeading) this.showOverview();
      // Overview rebuilds its band buttons on each poll. A replaced adapter
      // or a missing band must not transfer focus to a different measurement.
      const current = origin.dataset.band ? matchingBandButton(this.bands, origin) : origin;
      const usable = current?.isConnected && !current.disabled && !current.closest('[hidden], details:not([open])') &&
        (current.dataset.interface ?? current.dataset.observer) === source;
      const fallback = originHeading ?? (origin === shortcut ? this.toggle : this.fallback);
      const target = usable ? current : fallback;
      target.focus({ preventScroll: true });
      target.scrollIntoView?.({ block: 'center', behavior: 'instant' });
    }

    refresh(online, focused) {
      if (!this.sections.hidden) this.#expand(online);
      let replacement;
      for (const report of this.#reports.values()) {
        if (!report.origin || (online && !report.heading.closest('[hidden]'))) continue;
        // The entire link section can disappear, leaving only Wi-Fi channels.
        // Transfer the return action only if its reader was still here.
        if (online && focused && report.region?.id === 'wifi-link-table' && this.#returnTarget(report, focused)) {
          replacement = this.#reports.get('wifi-title').heading;
          this.remember(replacement, report.origin);
        }
        this.forget(report.heading.id);
      }
      return replacement;
    }
  }

  // A tab can change the snapshot scope. Scrolling or browsing the complete
  // list must never activate the views between the origin and destination.
  class WorkspaceNavigation {
    #candidate;

    constructor(root, showPage, hints) {
      this.root = root;
      this.hints = hints;
      this.tabs = root.getElementById('workspaces');
      this.nav = root.getElementById('view-nav');
      this.rail = root.getElementById('view-scroll');
      this.back = root.getElementById('views-back');
      this.next = root.getElementById('views-next');
      this.toggle = root.getElementById('views-all');
      this.list = root.getElementById('view-list');
      this.rail.addEventListener('scroll', () => this.#updateArrows());
      this.back.addEventListener('click', () => this.#scrollTabs(-1));
      this.next.addEventListener('click', () => this.#scrollTabs(1));
      this.tabs.addEventListener('click', event => {
        const tab = event.target.closest('[role="tab"]');
        if (tab) showPage(tab.dataset.page);
      });
      this.tabs.addEventListener('focusout', event => {
        if (!this.#candidate || this.tabs.contains(event.relatedTarget)) return;
        this.#resetFocus();
        this.reveal();
      });
      this.tabs.addEventListener('keydown', event => {
        if (!plainKey(event)) return;
        const tabs = Array.from(this.tabs.children);
        const index = tabs.indexOf(event.target);
        if (index < 0) return;
        const last = tabs.length - 1;
        const next = {
          ArrowLeft: index === 0 ? last : index - 1, ArrowRight: index === last ? 0 : index + 1,
          Home: 0, End: last, Escape: this.#candidate ? tabs.indexOf(this.selected) : undefined,
        }[event.key];
        if (!Number.isInteger(next)) return;
        event.preventDefault();
        if (event.key === 'Escape') event.stopPropagation();
        // The native button click handles Enter and Space. Browsing can
        // cross both receiver views without loading either set of arrays.
        this.close();
        const target = tabs[next];
        if (target !== this.selected) {
          this.#candidate = target;
          this.selected.tabIndex = -1;
          target.tabIndex = 0;
          target.setAttribute('aria-describedby', 'view-help');
        }
        target.focus({ preventScroll: true });
        this.reveal();
      });
      this.toggle.addEventListener('click', () => {
        if (this.nav.hidden || this.toggle.hidden) return;
        if (!this.list.hidden) return this.close();
        this.#open();
      });
      this.list.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (button && !this.list.hidden) showPage(button.value, true);
      });
      for (const control of [this.toggle, this.list]) {
        control.addEventListener('keydown', event => {
          if (!plainEscape(event) || this.list.hidden) return;
          event.preventDefault();
          event.stopPropagation();
          this.close();
          this.toggle.focus();
        });
      }
    }

    get selected() { return this.tabs.querySelector('[aria-selected="true"]'); }

    #resetFocus() {
      if (!this.#candidate) return;
      this.#candidate.removeAttribute('aria-describedby');
      this.#candidate.tabIndex = -1;
      this.#candidate = undefined;
      this.selected.tabIndex = 0;
    }

    updateHints() {
      if (this.list.hidden) return;
      const hints = this.hints();
      for (const button of this.list.children) {
        const note = button.querySelector('small');
        if (note.textContent !== hints[button.value]) note.textContent = hints[button.value];
      }
    }

    #open() {
      const buttons = Array.from(this.tabs.children, tab => {
        const button = element('button', '');
        button.type = 'button';
        button.value = tab.dataset.page;
        button.setAttribute('aria-controls', tab.getAttribute('aria-controls'));
        if (tab.getAttribute('aria-selected') === 'true') button.setAttribute('aria-current', 'page');
        button.append(tab.querySelector('svg').cloneNode(true), element('span', tab.textContent.trim()),
          element('small', ''));
        return button;
      });
      this.list.replaceChildren(...buttons);
      this.list.hidden = false;
      this.updateHints();
      this.toggle.setAttribute('aria-expanded', 'true');
    }

    close() {
      this.#resetFocus();
      this.#hideList();
    }

    #hideList() {
      if (this.list.hidden) return;
      this.list.hidden = true;
      this.list.replaceChildren();
      this.toggle.setAttribute('aria-expanded', 'false');
    }

    select(name, focus) {
      this.close();
      for (const tab of this.tabs.children) {
        const selected = tab.dataset.page === name;
        tab.tabIndex = selected ? 0 : -1;
        tab.setAttribute('aria-selected', String(selected));
        this.root.getElementById(tab.getAttribute('aria-controls')).hidden = !selected;
        if (selected && focus) tab.focus();
      }
      this.reveal();
    }

    #updateArrows() {
      const rail = this.rail;
      this.back.setAttribute('aria-disabled', String(rail.scrollLeft <= 1));
      this.next.setAttribute('aria-disabled', String(rail.scrollLeft + rail.clientWidth >= rail.scrollWidth - 1));
    }
    #tabWindow(rail) {
      const { left, right } = rail.getBoundingClientRect();
      const inset = parseFloat(rail.ownerDocument.defaultView.getComputedStyle(rail).paddingLeft) || 0;
      return { left: left + inset, right: right - inset };
    }
    #scrollTabs(direction) {
      this.close();
      const rail = this.rail;
      const bounds = this.#tabWindow(rail);
      const tabs = Array.from(this.tabs.children);
      if (direction < 0) tabs.reverse();
      for (const tab of tabs) {
        const rect = tab.getBoundingClientRect();
        if (direction > 0 ? rect.right > bounds.right + 1 : rect.left < bounds.left - 1) {
          const delta = direction > 0 ? rect.left - bounds.left : rect.right - bounds.right;
          rail.scrollLeft += direction * delta > 1 ? delta : direction * rail.clientWidth;
          break;
        }
      }
      this.#updateArrows();
    }
    reveal(resize = false) {
      const nav = this.nav;
      if (nav.hidden) return;
      const tabs = this.tabs;
      const selected = this.selected;
      const rail = this.rail;
      if (resize || !tabs.hasAttribute('data-paged')) {
        // Keep all five names in reach before spending space on scroll controls.
        // Measure against the full panel, even if arrows occupy the rail right now.
        tabs.removeAttribute('data-paged');
        tabs.removeAttribute('data-compact');
        const width = nav.clientWidth;
        if (tabs.offsetWidth > width) tabs.setAttribute('data-compact', '');
        const fits = tabs.offsetWidth <= width;
        const controls = [this.back, this.next, this.toggle];
        if (fits && (controls.includes(this.root.activeElement) || this.list.contains(this.root.activeElement))) {
          selected.focus({ preventScroll: true });
        }
        for (const control of controls) control.hidden = fits;
        tabs.style.removeProperty('--tab-width');
        if (fits) {
          this.#hideList();
          return;
        }
        tabs.setAttribute('data-paged', '');
        const { left, right } = this.#tabWindow(rail);
        const gap = parseFloat(tabs.ownerDocument.defaultView.getComputedStyle(tabs).columnGap) || 0;
        const widest = Math.max(...Array.from(tabs.children, tab => tab.getBoundingClientRect().width));
        const available = right - left;
        if (!(available > 0 && widest > 0)) return;
        const slots = Math.max(1, Math.floor((available + gap) / (widest + gap)));
        tabs.style.setProperty('--tab-width', ((available + gap) / slots - gap) + 'px');
      }
      const bounds = this.#tabWindow(rail);
      const rect = (this.#candidate ?? selected).getBoundingClientRect();
      if (rect.left < bounds.left) rail.scrollLeft += rect.left - bounds.left;
      else if (rect.right > bounds.right) rail.scrollLeft += rect.right - bounds.right;
      this.#updateArrows();
    }
  }

  const eventKey = row => row.evidence_id ?? JSON.stringify([row.source, row.measured_at, row.frequency_hz, row.rise_db]);

  function eventReportCell(fmt, row, expanded) {
    const { radio_context: reports = [] } = row;
    if (!Array.isArray(reports) || reports.length > 8 ||
        !reports.every(report => typeof report?.id === 'string' && typeof report.medium === 'string')) {
      return element('td', 'Radio reports unavailable');
    }
    if (!reports.length) return element('td', 'No matching reports saved');
    const cell = element('td', '');
    const details = element('details', '');
    details.open = expanded;
    const summary = element('summary', `${fmt.num(reports.length)} ${reports.length === 1 ? 'report' : 'reports'}`);
    const list = element('ul', '');
    let confirmed = true;
    for (const report of reports) {
      const item = element('li', '');
      const duration = reportWindow(fmt, report.window_s);
      item.append(element('strong', `${report.id} · ${report.medium}`),
        element('div', fmt.stamp(report.measured_at) + ' · ' + (duration ? duration + ' window' : 'Unknown duration')),
        element('div', reportBand(fmt, report)), element('div', metricText(fmt, report.metrics, report.window_s)));
      if (!coversRise(report, row)) {
        confirmed = false;
        item.append(element('div', 'Overlap unconfirmed'));
      }
      list.append(item);
    }
    const note = element('p', confirmed
      ? 'Related reports overlap in time and frequency. They can’t tell you what caused the increase.'
      : 'A match requires both the time and frequency to overlap. It can’t tell you what caused the increase.');
    note.className = 'muted';
    details.append(summary, list, note);
    cell.append(details);
    return cell;
  }

  function eventRow(fmt, row, showExport, headers, expanded) {
    const tr = element('tr', '');
    tr.dataset.eventKey = eventKey(row);
    const coverage = { fault: 'Receiver missing', reporting: 'All expected receivers reported', waiting: 'Waiting for receivers', disabled: 'Watch paused', not_configured: 'Watch not configured' };
    tr.append(...[fmt.stamp(row.measured_at), row.source, `+${fmt.num(row.rise_db)} dB`, fmt.mhz(row.frequency_hz), coverage[row.receiver_coverage] ?? 'Unknown'].map(cell => element('td', cell)));
    tr.append(eventReportCell(fmt, row, expanded));
    if (showExport) {
      const action = element('td', '');
      if (hasEvidence(row)) {
        const button = element('button', 'Review event');
        button.className = 'prepare-evidence';
        button.type = 'button';
        button.dataset.evidenceId = row.evidence_id;
        button.dataset.eventLabel = row.source + ', ' + fmt.stamp(row.measured_at);
        // The one live region announces the same feedback without repeating it on refresh.
        const note = element('p', '');
        note.className = 'review-issue';
        note.setAttribute('aria-hidden', 'true');
        action.append(button, note);
      }
      tr.append(action);
    }
    labelTableRow(tr, headers);
    return tr;
  }

  // Keep the entire filtered history in the table so a change of page
  // preserves open reports and never starts or cancels an export.
  class EventPages {
    #start = 0;
    static size = 4;
    #receiver = '';
    #records = new WeakMap();
    #latestKey;
    #latestFormat;

    constructor(root, fmt, current, review) {
      this.fmt = fmt;
      this.preview = root.getElementById('latest-event');
      this.table = root.getElementById('rises-table');
      this.body = root.getElementById('rises-rows');
      this.body.addEventListener('click', event => {
        const button = event.target.closest('.prepare-evidence');
        if (!button || button.closest('[hidden]')) return;
        const record = this.#records.get(button.closest('tr'));
        if (record) review(record.row, button);
      });
      this.bars = root.querySelectorAll('.event-pages');
      this.wait = root.getElementById('events-wait');
      for (const bar of this.bars) {
        bar.append(root.getElementById('overview-page-controls').content.cloneNode(true));
        const [back, range, next] = bar.children;
        // Announce the range once even though it appears at both ends.
        if (bar !== this.bars[0]) range.setAttribute('aria-live', 'off');
        for (const [button, step, label] of [[back, -1, 'Newer events'], [next, 1, 'Older events']]) {
          button.setAttribute('aria-label', label);
          button.title = label;
          button.setAttribute('aria-controls', this.table.id);
          button.addEventListener('click', () => {
            if (button.closest('[hidden]') || button.getAttribute('aria-disabled') === 'true' || !current()) return;
            this.#show(this.#start + step * EventPages.size);
            this.table.scrollTop = 0;
            const top = this.bars[0];
            (step < 0 ? top.firstElementChild : top.lastElementChild).focus({ preventScroll: true });
            if (bar !== top) top.scrollIntoView?.({ block: 'nearest', behavior: 'instant' });
          });
        }
      }
    }

    // Runtime supplies newest first. Show the recorded increase and time,
    // independently of the current alarm and the live receiver's peak.
    updatePreview(rows, receiver) {
      const row = rows[0];
      const stamp = row && this.fmt.stamp(row.measured_at, this.fmt.dated, '');
      const valid = stamp && hasEvidence(row) && typeof row.source === 'string' && row.source &&
        Number.isFinite(row.rise_db) && row.rise_db > 0 && Number.isFinite(row.frequency_hz) && row.frequency_hz > 0 &&
        !rows.some((item, index) => index > 0 && item.evidence_id === row.evidence_id);
      const label = valid && receiver && receiver !== row.source ? 'Show all events' : 'View in Events';
      const key = valid ? JSON.stringify([row.evidence_id, row.source, row.measured_at, row.frequency_hz,
        row.rise_db, ...recordedFields.map(field => row[field]), label]) : undefined;
      const card = this.preview;
      const same = key === this.#latestKey;
      if (same && (!valid || this.#latestFormat === this.fmt.short)) return;
      const root = card.getRootNode();
      const focused = card.contains(root.activeElement);
      this.#latestKey = key;
      this.#latestFormat = this.fmt.short;
      card.hidden = !valid;
      if (!valid) {
        card.removeAttribute('aria-labelledby');
        card.replaceChildren();
      } else {
        const info = element('div', '');
        info.id = 'latest-event-detail';
        const title = element('h2', 'Latest power event');
        title.id = 'latest-event-title';
        card.setAttribute('aria-labelledby', title.id);
        const reading = element('p', '');
        reading.className = 'numeric';
        reading.append(element('strong', '+' + this.fmt.num(row.rise_db) + ' dB'),
          element('span', 'above baseline at ' + this.fmt.mhz(row.frequency_hz)));
        const origin = element('p', '');
        origin.className = 'muted';
        origin.append(element('bdi', row.source), element('time', stamp));
        info.append(title, reading, origin);
        if (same) card.firstElementChild.replaceWith(info);
        else {
          const button = element('button', label);
          button.type = 'button';
          button.value = row.evidence_id;
          button.setAttribute('aria-describedby', info.id);
          card.replaceChildren(info, button);
        }
      }
      // Replacing a pressed button must never activate the incoming event.
      if (focused && !same) root.getElementById('overview-title').focus();
    }

    render(rows, showExport, headers, active) {
      // Old snapshots can have indistinguishable events. Only carry state
      // across an unambiguous match in both histories.
      const previous = new Map();
      for (const tr of this.body.children) {
        const key = tr.dataset.eventKey;
        previous.set(key, previous.has(key) ? null : tr);
      }
      const keys = rows.map(eventKey);
      const unique = new Set();
      for (const key of keys) {
        if (unique.has(key)) previous.delete(key);
        unique.add(key);
      }
      let restoreFocus;
      const events = rows.map((row, i) => {
        const signature = JSON.stringify([showExport, row]);
        const format = this.fmt.short;
        const old = previous.get(keys[i]);
        const saved = this.#records.get(old);
        // Related reports can change without altering the recorded event.
        const same = saved && sameRise(saved.row, row) && sameRise(row, saved.row);
        const tr = same && saved.signature === signature && saved.format === format
          ? old : eventRow(this.fmt, row, showExport, headers, !!(same && old.querySelector('details[open]')));
        if (same && old.contains(active)) {
          restoreFocus = tr.querySelector(active.closest('details') ? 'summary' : '.prepare-evidence');
        }
        this.#records.set(tr, { row, signature, format });
        return tr;
      });
      return { events, restoreFocus };
    }

    get receiver() { return this.#receiver; }
    resetReceiver() { this.#receiver = ''; }

    updateSteps() {
      const waiting = !this.wait.hidden;
      const last = this.#start + EventPages.size >= this.body.childElementCount;
      for (const bar of this.bars) {
        bar.firstElementChild.setAttribute('aria-disabled', String(waiting || !this.#start));
        bar.lastElementChild.setAttribute('aria-disabled', String(waiting || last));
      }
    }

    replace(rows, receiver, focus) {
      // Follow the newest events on the first page. Keep a focused row
      // visible even if new arrivals move it past a page boundary.
      const anchor = receiver === this.#receiver && this.#start ? this.body.children[this.#start]?.dataset.eventKey : null;
      const focused = focus?.closest('tr');
      const index = rows.findIndex(row => focused ? row === focused : row.dataset.eventKey === anchor);
      orderRows(this.body, rows);
      this.#receiver = receiver;
      this.#show(index < 0 ? 0 : index);
    }

    reveal(button) {
      const row = button?.closest('tr');
      if (row?.hidden) this.#show(row.sectionRowIndex);
    }

    #show(index) {
      const rows = this.body.children;
      const count = rows.length;
      const start = Math.floor(index / EventPages.size) * EventPages.size;
      this.#start = start;
      const end = Math.min(start + EventPages.size, count);
      for (let i = 0; i < count; i++) rows[i].toggleAttribute('hidden', i < start || i >= end);
      const num = this.fmt.num;
      const range = end === start + 1 ? 'Event ' + num(end) : 'Events ' + num(start + 1) + '–' + num(end);
      for (const bar of this.bars) {
        const output = bar.children[1];
        bar.hidden = count <= EventPages.size;
        const label = bar.hidden ? '' : range + ' of ' + num(count);
        if (output.textContent !== label) output.textContent = label;
      }
      this.updateSteps();
    }
  }

  class SpectrumPanel extends HTMLElement {
    #views;
    #sourceNav;
    #hass;
    #reportFilters;
    #reportRows;
    #reviewRoster;
    #scannerPair;
    #radioOrigin;
    #fmt = new PanelFormat();
    #data;
    #summaryStatus;
    #accessDenied = false;
    #active;
    #transport = transportFor();
    #timer;
    #pollDocument;
    #lastSnapshot;
    #expireReading = snapshot => {
      if (this.#lastSnapshot === snapshot) this.#holdReadings();
    };
    #away = false;
    #frozen = false;
    #visibilityChanged = () => this.#syncPolling();
    #pageHide = () => { this.#away = true; this.#syncPolling(); };
    #pageShow = () => { this.#away = this.#frozen = false; this.#syncPolling(); };
    #refreshIfOverdue = () => {
      // A device can sleep without a tab switch or a visibility event.
      if (this.#lastSnapshot && !this.#freshSnapshot()) this.#refresh(false);
    };
    #freeze = () => { this.#frozen = true; this.#syncPolling(); };
    #resume = () => { this.#frozen = false; this.#syncPolling(); };
    #observer;
    #view = 'summary';
    #selectionRevision = 0;
    #selected = '';
    #sweepSource = '';
    #survey = new SurveySelection();
    #surveyCleared = false;
    #surveyActions;
    #wifiSelection = '';
    #wifiObserved;
    #wifiFilter = '';
    #airtime = new WifiAirtimeSelection();
    #links = new WifiLinkSelection();
    #linkTable;
    #traffic;
    #linkPair;
    #channelIndex = [];
    #measurementIds = new WeakMap();
    #signalOrigin;
    #meshWarnings;
    #channelLists = new WeakMap();
    #channelSource;
    #channelQuery = '';
    #channelSignature;
    #wifiPhy = '';
    #adapterSignatures = new Map();
    #removedPhy = '';
    #wifiBand = '';
    #previewPage = {};
    #compareCounts;
    #showWifiLimits;
    #compareSurveys;
    #bandChoice;
    #wifiReport;
    #wifiRows = new Map();
    #risesKey;
    #eventPages;
    #evidenceViewer;
    #exportState;
    #drawEvent;
    #reviewLabels = [];
    #lastSource;
    #sample;
    #traceReference;
    #liveMarker;
    #cursorBin = 0;
    #showPeaks;
    #pinnedTime = '';
    #heatClock;
    #heatGaps = [];
    #activity;
    #signals;
    #meshHistory;

    constructor() {
      super();
      this.attachShadow({ mode: 'open' }).append(tpl.content.cloneNode(true));
      this.#surveyActions = new SurveyActions(this.shadowRoot);
      this.#meshWarnings = new MeshWarnings(this.shadowRoot, button => this.#inspectSource('mesh-outage', button));
      this.#reportRows = new ReportRows(this.shadowRoot, this.#fmt, this.#meshWarnings);
      for (const link of this.$('ble-setup').children) {
        this.$('overview-ble-setup').append(link.cloneNode(true));
      }
      this.#linkTable = new WifiLinkTable(this.shadowRoot, this.#fmt);
      this.#traffic = new WifiTraffic(this.shadowRoot, this.#fmt,
        this.#select.bind(this), this.#currentReading.bind(this));
      this.#sourceNav = new SourceNavigation(this.shadowRoot, () => this.#showPage('overview'), id => {
        if (id === 'radio-title') this.#clearRadioOrigin();
        if (id === 'coverage-title') this.#clearReportSelection();
      });
      this.#views = new WorkspaceNavigation(this.shadowRoot, (page, focus) => this.#showPage(page, focus),
        () => this.#viewHints());
      this.$('radio-toggle').addEventListener('click', ({ currentTarget }) => {
        if (!currentTarget.hidden) this.#showRadios(currentTarget.getAttribute('aria-expanded') !== 'true');
      });
      const openRadio = event => {
        const button = event.target.closest('button[data-radio-key]');
        if (!button || button.closest('[hidden]')) return;
        const row = Array.from(this.$('radio-rows').children).find(item =>
          item.hasAttribute('data-current-radio') && item.dataset.key === button.dataset.radioKey);
        if (!row) return;
        if (this.$('page-sources').hidden) {
          this.#sourceNav.leadWith(row);
          this.#showPage('sources');
        }
        this.#rememberRadioOrigin(event.currentTarget.id, button.dataset.radioKey);
        row.setAttribute('aria-current', 'true');
        row.focus({ preventScroll: true });
        row.scrollIntoView?.({ block: 'center' });
      };
      this.$('radio-preview').addEventListener('click', openRadio);
      this.$('coverage-rows').addEventListener('click', openRadio);
      this.$('radio-back').addEventListener('click', () => this.#returnFromRadio());
      this.$('radio-telemetry').addEventListener('keydown', event => {
        if (!this.#radioOrigin || !plainEscape(event)) return;
        event.preventDefault();
        event.stopPropagation();
        this.#returnFromRadio();
      });
      for (const id of ['sensor-readings', 'sensor-outages']) {
        this.$(id).addEventListener('click', event => {
          const button = event.target.closest('button[data-sensor]');
          if (!button || button.closest('[hidden]')) return;
          const row = this.#reportRows.signal(button.dataset.sensor, id === 'sensor-outages');
          if (row) this.#inspectSource('paths-table', button, row);
        });
      }
      this.$('coverage-rows').addEventListener('click', event => {
        const toggle = event.target.closest('.signal-time-toggle');
        if (!toggle || toggle.closest('[hidden]')) return;
        this.$('signal-change').hidden = true;
        const row = toggle.closest('tr');
        const open = !row.hasAttribute('data-times-open');
        this.#reportRows.showTimes(row, open);
        toggle.focus({ preventScroll: true });
        if (open) {
          row.scrollIntoView?.({ block: 'nearest' });
          if (!reportInView(toggle, this.$('paths-table'))) toggle.scrollIntoView?.({ block: 'center' });
        }
      });
      this.$('coverage-rows').addEventListener('keydown', event => {
        if (!plainEscape(event)) return;
        const toggle = event.target.closest('.signal-time-toggle[aria-expanded="true"]');
        if (toggle) {
          event.preventDefault();
          event.stopPropagation();
          this.#reportRows.showTimes(toggle.closest('tr'), false);
          return;
        }
        const row = event.target.closest('tr[data-signal-alias][aria-current]');
        if (!row) return;
        event.preventDefault();
        event.stopPropagation();
        this.#returnToSensor(row.dataset.signalAlias);
      });
      this.$('sensor-toggle').addEventListener('click', event => {
        this.#showSensors(event.currentTarget.getAttribute('aria-expanded') !== 'true');
      });
      this.#compareCounts = this.#bindWifiComparison('count', 'Wi-Fi interfaces', (button, item) =>
        this.#countButton(button, item));
      this.#showWifiLimits = this.#bindWifiLimits();
      this.#compareSurveys = this.#bindWifiComparison('survey', 'Wi-Fi readings', (button, item) =>
        this.#surveyButton(button, item.row));
      for (const [id, target] of [
        ['ble-count-link', 'ble-title'], ['ble-tx-link', 'scanner-tx'], ['ble-group-link', 'scanner-group'],
        ['ble-signal-gap-link', 'scanner-gap'],
        ['ble-reported-link', 'scanner-activity'], ['ble-slots-link', 'scanner-slots'],
        ['ble-active', 'scanner-active'], ['ble-passive', 'scanner-passive'], ['ble-activity-link', 'scanner-stopped'],
        ['mesh-history-link', 'mesh-cursor'], ['mesh-entry-link', 'mesh-entry'],
        ['mesh-limit-link', 'mesh-limit'],
        ['sensor-gap-link', 'sensor-gap'],
      ]) {
        this.$(id).addEventListener('click', ({ currentTarget }) => {
          if (!currentTarget.closest('[hidden]')) this.#inspectSource(target, currentTarget);
        });
      }
      for (const [id, group] of [['mesh-count-link', 'Mesh'], ['sensor-count-link', 'Sensors']]) {
        this.$(id).addEventListener('click', ({ currentTarget }) => {
          if (currentTarget.closest('[hidden]')) return;
          this.#reportFilters.inspectGroup(group, () => this.#inspectSource('coverage-title', currentTarget));
        });
      }
      const channelFilter = this.$('channel-filter');
      channelFilter.addEventListener('input', () => {
        if (!this.#currentReading(channelFilter)) {
          channelFilter.value = this.#channelQuery;
          return;
        }
        this.#channelQuery = channelFilter.value;
        this.#filterChannels(true);
      });
      const clearChannels = () => {
        this.#channelQuery = channelFilter.value = '';
        this.#filterChannels(true);
        channelFilter.focus({ preventScroll: true });
      };
      this.$('channel-clear').addEventListener('click', ({ currentTarget }) => {
        if (this.#currentReading(currentTarget)) clearChannels();
      });
      this.$('channel-tools').addEventListener('keydown', event => {
        if (!plainEscape(event) || !this.#channelQuery || !this.#currentReading(channelFilter)) return;
        event.preventDefault();
        event.stopPropagation();
        clearChannels();
      });
      this.#reportFilters = new ReportFilters(this.shadowRoot, this.#fmt, this.#meshWarnings, {
        currentReading: control => this.#currentReading(control),
        onEdit: () => {
          this.#clearReportSelection();
          if (this.#radioOrigin?.id === 'coverage-rows') this.#clearRadioOrigin();
        },
      });
      this.$('scanner-review-open').addEventListener('click', () => this.#reviewScanners());
      this.$('scanner-review-close').addEventListener('click', () => this.#closeScannerReview(true));
      this.$('scanner-free-first').addEventListener('change', () => {
        if (this.#scannerPair?.sortable && this.$('scanner-pair').hidden) this.#orderScanners();
      });
      this.$('scanner-pair-toggle').addEventListener('click', () => {
        if (this.#scannerPair) this.#showScannerPair(this.$('scanner-pair').hidden);
      });
      for (const [index, id] of ['scanner-first', 'scanner-second'].entries()) {
        this.$(id).addEventListener('change', event => {
          const pair = this.#scannerPair;
          if (!pair || this.$('scanner-pair').hidden) return;
          const choice = pair.items[event.target.selectedIndex];
          if (choice && pair.selected[1 - index] !== choice) pair.selected[index] = choice;
          this.#showScannerPair(true);
        });
      }
      this.$('scanner-review').addEventListener('keydown', event => {
        if (!plainEscape(event)) return;
        event.preventDefault();
        event.stopPropagation();
        this.#closeScannerReview(true);
      });
      this.$('go-sources').parentElement.addEventListener('click', event => {
        const action = this.$('go-sources');
        if (event.target !== action || !this.#currentReading(action)) return;
        if (action.dataset.observer) this.#inspectWifi(action.dataset.observer, action);
        else this.#inspectSource(action.dataset.target, action);
      });
      this.$('go-spectrum').addEventListener('click', () => this.#showPage('spectrum', true));
      const count = value => Number.isFinite(value) ? this.#fmt.num(value) : 'no reading';
      this.$('trend-lines').addEventListener('change', () => {
        if (this.#data && !this.$('trend-lines').hidden) this.#trend(this.#data.trends);
      });
      this.#activity = new HistoryPlot({
        fmt: this.#fmt,
        chart: this.$('trend'), control: this.$('trend-cursor'),
        gap: this.$('trend-gap'), next: this.$('trend-next'),
        output: this.$('trend-readout'), jump: this.$('trend-latest'), previous: this.$('trend-previous'),
        hasReading: (row, series) => series.some(({ key }) => Number.isFinite(row[key])),
        describe: (row, series) => activityReadings.filter(item => series.includes(item))
          .map(({ key, label }) => label + ': ' + count(row[key]) +
            (key === 'wifi' && row.wifi_changed === true ? ' (sources changed)' : '')),
        renderValues: (row, series = [], historicalClock) => {
          this.#activityScope(historicalClock, row?.at);
          for (const item of activityReadings) {
            const { key, marker } = item;
            const value = this.$('trend-' + marker + '-value');
            const visible = series.includes(item);
            value.parentElement.hidden = !visible;
            value.textContent = visible ? count(row[key]) : '';
            value.toggleAttribute('data-missing', !Number.isFinite(row?.[key]));
          }
          const wifi = wifiActivityNote(row, series, count);
          const bluetooth = bluetoothActivityNote(row, series, !this.$('trend-lines').hidden, count);
          this.#text('trend-wifi-note', wifi);
          this.#text('trend-ble-note', bluetooth);
          this.$('trend-coverage').hidden = !wifi && !bluetooth;
          return [wifi, bluetooth].filter(Boolean).join(' ');
        },
      });
      this.#signals = new HistoryPlot({
        fmt: this.#fmt,
        next: this.$('ble-next'), onSelection: () => this.#reportTime(),
        chart: this.$('ble-signal'), control: this.$('ble-cursor'),
        output: this.$('ble-readout'), jump: this.$('ble-latest'), previous: this.$('ble-previous'),
        hasReading: row => row.count > 0,
        describe: row => row.scanner_changed === true
          ? [...bluetoothReading(this.#fmt, row), 'Scanner coverage changed']
          : bluetoothReading(this.#fmt, row),
      });
      this.$('rf-sources').addEventListener('click', ({ currentTarget }) => {
        if (currentTarget.closest('[hidden]')) return;
        this.#showPage('sources');
        this.#sourceNav.browse();
      });
      this.#sample = bindSampleSpectrum(this.shadowRoot, this.#fmt);
      // Automatic polls must not remove focus from the reader's button.
      // aria-disabled keeps it in the tab order, so guard activation here.
      this.$('refresh').addEventListener('click', () => {
        if (!this.#active) this.#refresh(false);
      });
      this.$('receiver-actions').addEventListener('click', event => {
        const button = event.target.closest('button');
        if (button && this.#currentReading(button)) this.#inspectPower(button.value);
      });
      this.#bindChoice('receiver', () => this.#selected, value => this.#chooseReceiver(value));
      this.$('receiver-auto').addEventListener('click', ({ currentTarget }) => {
        if (this.#currentReading(currentTarget)) this.#inspectPower('');
      });
      this.$('wifi-pair-hold').addEventListener('change', ({ currentTarget }) => {
        if (!this.#linkPair || !this.#currentReading(currentTarget)) {
          // A late request to hold cannot be replayed on the next sample.
          if (!this.#lastSnapshot) this.#closeLinkComparison();
          currentTarget.checked = Boolean(this.#linkPair?.held);
          return;
        }
        const station = stationModel(this.#data);
        this.#linkPair.hold(station, currentTarget.checked);
        this.#wifiLinks(station);
        if (this.$('wifi-pair-hold-control').hidden) this.$('wifi-pair-a').focus();
      });
      this.$('wifi-pair-radio').addEventListener('change', ({ currentTarget }) => {
        if (!this.#linkPair || !this.#currentReading(currentTarget)) {
          currentTarget.checked = this.#linkPair?.showRadio ?? false;
          return;
        }
        this.#linkPair.showRadio = currentTarget.checked;
        this.#wifiLinks(stationModel(this.#data));
      });
      this.$('wifi-pair-toggle').addEventListener('click', event => {
        if (!this.#currentReading(event.currentTarget)) return;
        const station = stationModel(this.#data);
        this.#linkPair = this.#linkPair ? undefined : WifiLinkComparison.open(station, this.#links.choice);
        this.#wifiLinks(station);
        if (event.currentTarget.hidden) {
          this.$(this.$('wifi-link-tools').hidden ? 'wifi-link-table' : 'wifi-link-select').focus();
        }
      });
      for (const [index, id] of ['wifi-pair-a', 'wifi-pair-b'].entries()) {
        this.#bindChoice(id, () => this.#linkPair?.keys[index] ?? '', value => {
          if (!this.#linkPair) return;
          this.#linkPair.keys[index] = value;
          this.#wifiLinks(stationModel(this.#data));
        });
      }
      this.#bindChoice('wifi-link-select', () => this.#links.choice, value => this.#chooseLink(value));
      this.$('wifi-link-return').addEventListener('click', ({ currentTarget }) => {
        if (!this.#links.previous || !this.#currentReading(currentTarget)) return;
        this.#chooseLink(this.#links.previous);
        this.$('wifi-link-select').focus();
      });
      this.#bindChoice('wifi-airtime-frequency', () => this.#airtime.value, value => {
        this.#wifiSelection = this.#wifiObserved.key;
        this.#airtime.choose(this.#wifiObserved, Number(value));
        this.#wifiAirtime(this.#wifiObserved);
      });
      this.#bindChoice('wifi-select', () => this.#wifiObserved?.key ?? '', (value, select) => {
        const focused = this.shadowRoot.activeElement === select;
        this.#wifiSelection = value;
        this.#wifi();
        if (focused && this.$('wifi-control').hidden) this.$('wifi-title').focus();
      });
      this.$('wifi-filter-clear').addEventListener('click', ({ currentTarget }) => {
        if (!this.#wifiFilter || !this.#currentReading(currentTarget)) return;
        this.#wifiFilter = '';
        this.#wifi();
        this.$('wifi-select').focus();
      });
      this.#bindPreviewPages('band', 'overview-wifi-bars', 'Wi-Fi bands', () =>
        this.#wifiPreview(null, inventoryRows(this.#data.wifi_hardware)));
      this.#bindPreviewPages('noise', 'noise-list', 'noise readings', () => this.#noisePreview());
      this.#bindWifiRows(this.$('noise-list'));
      this.#bindPreviewPages('mesh', 'mesh-preview', 'diagnostic reports', () => {
        if (this.#evidenceViewer) this.#meshPreview(meshReports(this.#fmt, receiverRows(this.#data.receiver_paths)));
      });
      this.#bindPreviewPages('setup', 'setup-preview', 'integration reports', () => {
        if (this.#evidenceViewer) this.#setupPreview(setupReports(this.#fmt, receiverRows(this.#data.receiver_paths)));
      });
      this.$('overview-wifi-bars').addEventListener('click', event => {
        const button = event.target.closest('button[data-band]');
        if (!button || !this.#data?.wifi_hardware || !this.#currentReading(button)) return;
        this.#wifiPhy = this.#removedPhy = '';
        this.#wifiBand = button.dataset.band;
        this.#wifiBands();
        this.#inspectSource('wifi-hardware-title', button);
      });
      this.$('wifi-interface-list').addEventListener('click', event => {
        const button = event.target.closest('button[data-observer]');
        if (button && event.currentTarget.contains(button) && this.#currentReading(button)) {
          this.#inspectWifi(button.dataset.observer);
        }
      });
      const changeFilter = (value, select) => {
        const focused = this.shadowRoot.activeElement === select;
        this.#removedPhy = '';
        if (!this.#wifiBand || select.id === 'wifi-band-filter') this.#bandChoice = undefined;
        if (select.id === 'wifi-phy-filter') this.#wifiPhy = value;
        else this.#wifiBand = value;
        this.#wifiBands();
        if (focused && select.closest('[hidden]')) this.$('wifi-hardware-title').focus();
      };
      this.#bindChoice('wifi-phy-filter', () => this.#wifiPhy, changeFilter);
      this.#bindChoice('wifi-band-filter', () => this.#wifiBand, changeFilter);
      this.#meshHistory = new MeshHistory(this.$('mesh-history'), this.#fmt, () => this.#reportTime());
      for (const id of ['trace', 'waterfall']) {
        this.$(id).addEventListener('click', event => this.#pickPower(event));
      }
      const pinReport = (time, focus = false) => {
        this.#pinnedTime = time;
        this.#cursor();
        if (focus) this.$('heat-report').focus({ preventScroll: true });
        this.$('heat-inspector').scrollIntoView?.({ block: 'nearest' });
      };
      this.$('heat-gap-next').addEventListener('click', ({ currentTarget }) => {
        const gaps = this.#heatGaps;
        if (!gaps.length || currentTarget.disabled || !this.#currentReading(currentTarget)) return;
        const index = this.#pinnedTime ? gaps.indexOf(Number(this.#pinnedTime)) : -1;
        pinReport(String(gaps[(index + 1) % gaps.length]), true);
      });
      this.#bindChoice('heat-report', () => this.#pinnedTime, value => pinReport(value));
      this.$('heat-latest').addEventListener('click', ({ currentTarget }) => {
        if (!currentTarget.disabled && this.#currentReading(currentTarget)) pinReport('', true);
      });
      this.$('bin').addEventListener('input', ({ currentTarget }) => {
        if (this.#currentReading(currentTarget)) this.#cursor(Number(currentTarget.value));
        else currentTarget.value = String(this.#cursorBin);
      });
      const eventReceiver = this.$('event-receiver');
      const currentEvents = () => {
        if (this.#freshSnapshot()) return true;
        this.#holdReadings();
        return false;
      };
      for (const action of ['sources', 'spectrum', 'settings']) {
        this.$('events-' + action).addEventListener('click', event => {
          if (event.currentTarget.closest('[hidden]') || !currentEvents()) event.preventDefault();
          else if (action !== 'settings') this.#showPage(action, true);
        });
      }
      this.#eventPages = new EventPages(this.shadowRoot, this.#fmt, currentEvents, (row, button) => {
        if (this.#exportState?.url && this.#exportState.id === row.evidence_id) this.#showDownload();
        else if (currentEvents()) this.#prepareExport(row, button);
      });
      const filterEvents = source => {
        this.#rises(this.#data, true, this.#data.power_sources, source);
        this.$('rises-table').scrollTop = 0;
      };
      this.$('latest-event').addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button || !this.#currentReading(button)) return;
        const latest = this.#data.recent_rises?.[0];
        if (!latest || latest.evidence_id !== button.value) return;
        this.#showPage('events');
        filterEvents(this.#eventPages.receiver === latest.source ? latest.source : '');
        const action = this.$('rises-rows').firstElementChild?.querySelector('.prepare-evidence');
        if (action?.dataset.evidenceId !== latest.evidence_id) return;
        this.#eventPages.reveal(action);
        action.focus({ preventScroll: true });
        action.scrollIntoView?.({ block: 'center', behavior: 'instant' });
      });
      this.#bindChoice('event-receiver', () => this.#eventPages.receiver, filterEvents);
      this.$('events-all').addEventListener('click', ({ currentTarget }) => {
        if (!this.#currentReading(currentTarget)) return;
        filterEvents('');
        if (!eventReceiver.closest('[hidden]')) eventReceiver.focus();
      });
      this.$('page-events').addEventListener('keydown', event => {
        if (!plainEscape(event) || this.$('review-close').hidden || !this.#inReview(event.target)) return;
        event.preventDefault();
        event.stopPropagation();
        this.$('review-close').click();
      });
      const closeReview = () => {
        const origin = this.#reviewOrigin();
        this.#clearExport();
        (origin ?? this.$('rises-table')).focus();
      };
      this.$('review-refresh').addEventListener('click', event => {
        if (this.#exportState?.url && !event.currentTarget.closest('[hidden]') && currentEvents()) {
          this.#prepareExport(this.#exportState.row, event.currentTarget);
        }
      });
      this.$('review-back').addEventListener('click', closeReview);
      this.$('review-close').addEventListener('click', closeReview);
      const currentTrace = () => {
        if (!this.#lastSnapshot || this.$('rf-body').closest('[hidden]')) return false;
        if (this.#freshSnapshot()) return true;
        this.#holdReadings();
        return false;
      };
      const moveCursorTo = index => {
        this.#cursor(index);
        focusChartCursor(this.$('bin'));
      };
      this.#liveMarker = traceMarker(this.shadowRoot, this.#fmt, '', moveCursorTo, () => this.#cursorBin, currentTrace);
      this.$('peak-jump').addEventListener('click', () => {
        if (this.#data?.power && currentTrace()) moveCursorTo(peakIndex(this.#data.power));
      });
      const peaks = this.$('peak-toggle');
      this.#showPeaks = peaks.defaultChecked;
      peaks.addEventListener('change', ({ currentTarget }) => {
        if (!this.#data?.power || !this.#currentReading(currentTarget)) {
          currentTarget.checked = this.#showPeaks;
          return;
        }
        this.#showPeaks = currentTarget.checked;
        this.#trace(this.#data.power);
        this.#cursor();
      });
      this.#bindChoice('sweep-source', () => this.#sweepSource, value => this.#chooseSurvey(value));
      this.$('sweep-newest').addEventListener('click', ({ currentTarget }) => {
        if (this.#currentReading(currentTarget)) this.#chooseSurvey('');
      });
      this.#bindChoice('sweep-band', () => this.#survey.band, (value, select) => {
        if (!this.#data?.sweep || this.$('sweep-body').hidden) return;
        this.#survey.chooseBand(this.#data.sweep, value);
        this.#syncSelectLabel(select);
        this.#wideband(this.#data.sweep);
      });
    }

    $(id) { return this.shadowRoot.getElementById(id); }
    #text(id, text) { if (this.$(id).textContent !== text) this.$(id).textContent = text; }

    #scanActivity(activity) {
      this.$('ble-activity').hidden = !activity;
      this.#text('ble-activity-label', activity ? 'Scanning at last check' : '');
      this.#text('ble-activity-count', activity?.value || '');
      this.#text('ble-activity-note', activity?.note || '');
      this.$('ble-mode-info').hidden = !activity?.note && !activity?.modes.active && !activity?.modes.passive;
      for (const mode of ['active', 'passive']) {
        const count = activity?.modes[mode];
        const id = 'ble-' + mode;
        const button = this.$(id);
        button.hidden = !count;
        const text = count ? bleModes.get(mode) + ' · ' + this.#fmt.num(count) : '';
        this.#text(id, text);
        if (!count) button.removeAttribute('aria-label');
        else button.setAttribute('aria-label', text + (count === 1 ? ' scanner' : ' scanners') + '. View report');
      }
    }

    #scannerCoverage(id, label, count, group, fallback = '') {
      const button = this.$(id);
      button.hidden = !count && !fallback;
      if (!count) {
        button.removeAttribute('data-coverage');
        button.removeAttribute('aria-label');
        this.#text(id, fallback);
      } else {
        const reporters = group?.size === 1 ? this.#fmt.num(1) + ' scanner' : count + ' scanners';
        const scope = group ? ' in ' + group.label.toLowerCase() : '';
        const name = label + ' reported by ' + reporters + scope;
        if (button.getAttribute('aria-label') !== name) button.setAttribute('aria-label', name);
        if (button.dataset.coverage !== count) {
          button.dataset.coverage = count;
          button.replaceChildren(element('span', label), element('span', count));
        }
      }
    }
    #closeLinkComparison() {
      if (!this.#linkPair) return;
      this.#linkPair = undefined;
      this.#wifiLinks(stationModel(this.#data));
    }
    // Use only the shared snapshot. The list never requests receiver details
    // and falls back to descriptions when readings are held or unavailable.
    #viewHints() {
      const hints = {
        overview: 'Activity and signals',
        sources: 'Adapters and device reports',
        spectrum: 'Live power or a sample',
        surveys: 'Recorded frequency sweeps',
        events: 'Recent power increases',
      };
      if (!this.#freshSnapshot() || !this.#evidenceViewer) return hints;
      const data = this.#data;
      hints.spectrum = preferredPower(data.power_sources) ? 'Live power available'
        : data.feed_enabled ? 'No recent power readings' : 'Try a sample chart';
      if (Array.isArray(data.sweep_sources)) {
        const count = data.sweep_sources.filter(row => row.state === 'fresh').length;
        hints.surveys = !count ? 'No recent surveys' : count === 1 ? '1 recent survey' : this.#fmt.num(count) + ' recent surveys';
      }
      if (Array.isArray(data.recent_rises)) {
        const count = data.recent_rises.length;
        hints.events = !count ? 'No recent power events' : count === 1 ? '1 event in history' : this.#fmt.num(count) + ' events in history';
      }
      return hints;
    }

    #showPage(name, focus = false) {
      const view = name === 'spectrum' ? 'power' : name === 'surveys' ? 'survey' : 'summary';
      // Activation can precede the first poll after wake. Switching to
      // another snapshot scope already starts its own refresh below.
      if (view === this.#view) this.#refreshIfOverdue();
      const current = this.#views.selected;
      if (current?.dataset.page === name) {
        this.#views.close();
        if (focus) current.focus();
        this.#views.reveal();
        return;
      }
      this.#sourceNav.refresh(false);
      if (this.#wifiFilter && name !== 'sources') {
        this.#wifiFilter = '';
        this.#wifi();
      }
      this.#closeScannerReview();
      this.#reportFilters.leavePage();
      this.#closeLinkComparison();
      this.#clearRadioOrigin();
      this.#clearReportSelection();
      this.#views.select(name, focus);
      if (name !== 'sources') this.#sourceNav.restoreOrder();
      this.#showStatus();
      if (name === 'sources' && this.$('wifi-tids').open) this.#traffic.render();
      if (name !== 'spectrum') this.#receiverHelp();
      if (view !== this.#view) {
        this.#view = view;
        this.#offerReceiver('survey');
        this.#offerReceiver('power');
        this.#releaseRefresh();
        this.$('rf-body').hidden = true;
        this.$('sweep-body').hidden = true;
        this.$('sweep-band-control').hidden = true;
        if (view === 'power') {
          this.$('rf-welcome').hidden = true;
          this.$('rf-empty').hidden = false;
          this.#text('rf-empty', 'Requesting receiver data…');
        } else if (view === 'survey') {
          this.$('sweep-empty').hidden = false;
          this.#text('sweep-empty', 'Requesting survey data…');
        }
        this.#refresh();
      }
      this.#draw();
    }
    #receiverHelp(recovery) {
      const { preview, setup, watch } = recovery ?? {};
      const review = this.#evidenceViewer && watch;
      const paused = review?.paused;
      this.$('watch-settings').hidden = !review;
      this.#text('watch-settings', paused ? 'Receiver settings' : 'Review receiver IDs');
      if (review?.caseMatch) {
        this.#text('rf-empty-title', 'Check the receiver ID');
        showReceiverIDs(this.$('rf-empty'), watch.id, watch.caseMatch);
      } else {
        if (recovery) this.#text('rf-empty-title', recovery.title);
        this.#text('rf-empty', paused
          ? 'Your sender may still be running. To resume, turn on “Allow external receiver reports” and enter an access key.'
          : recovery?.message ?? 'Waiting for a receiver report.');
      }
      this.#sample.setAvailable(preview);
      this.$('rf-sources').hidden = this.$('rf-setup').hidden = !setup;
      if (!setup) this.$('rf-setup').open = false;
    }

    // A reconnect on the same HA connection keeps the reader's choices.
    #resetViewerChoices() {
      this.#eventPages.resetReceiver();
      this.#selected = '';
      this.#lastSource = undefined;
      const peaks = this.$('peak-toggle');
      this.#showPeaks = peaks.checked = peaks.defaultChecked;
      this.#sweepSource = '';
      this.#survey = new SurveySelection();
      this.#wifiSelection = '';
      this.#airtime = new WifiAirtimeSelection();
      this.#wifiFilter = '';
      this.#links.choose('');
      this.#linkPair = undefined;
      this.$('wifi-queue-more').open = false;
      this.$('wifi-adapter-queues').open = false;
      this.$('wifi-roles').open = false;
      this.#wifiPhy = this.#removedPhy = '';
      this.#wifiBand = '';
      this.#previewPage = {};
      this.#bandChoice = undefined;
    }

    #showWorkspace(available) {
      const focused = this.shadowRoot.activeElement;
      const status = this.$('signal-status');
      const restoreTab = available && ((focused === status && this.$('workspaces').hidden) ||
        this.#views.list.contains(focused) || this.#views.tabs.contains(focused));
      const moveToStatus = !available && focused && focused !== this.$('menu') && focused !== status;
      for (const id of ['view-nav', 'workspaces', 'workspace-body', 'refresh', 'settings-link']) {
        this.$(id).hidden = !available;
      }
      this.toggleAttribute('data-restricted', !available);
      if (moveToStatus) status.focus();
      if (restoreTab) this.#views.selected.focus();
    }

    set hass(value) {
      const first = !this.#hass;
      const viewer = value?.user?.is_admin === true ? value.user.id : undefined;
      const scopeChanged = viewer !== this.#evidenceViewer || value?.user?.id !== this.#hass?.user?.id ||
        value?.connection !== this.#hass?.connection || !value;
      const changed = scopeChanged || value?.connected !== this.#hass?.connected ||
        this.#peerChanged(value?.connection);
      if (scopeChanged && !first) {
        this.#accessDenied = false;
        this.#resetViewerChoices();
      }
      this.#evidenceViewer = viewer;
      this.#hass = value;
      const formatChanged = this.#fmt.configure(value);
      if (changed || formatChanged) {
        this.#wifiRows.clear();
        this.#adapterSignatures.clear();
        this.#channelSignature = undefined;
      }
      this.$('menu').hass = value;
      if (changed) {
        const available = Boolean(viewer) && value.connected !== false && !this.#accessDenied;
        this.#showWorkspace(available);
        if (!first || !available) this.#invalidate();
      }
      this.#transport = transportFor(value?.connection);
      if (value?.connected === false) legacyPeers.delete(snapshotPeer(value.connection));
      if (formatChanged && !changed) {
        this.#risesKey = undefined;
        if (this.#lastSnapshot) {
          if (!this.#freshSnapshot()) this.#holdReadings();
          else this.#render(this.#data, true, false);
        }
        this.#reviewTimes();
        for (const update of this.#reviewLabels) update();
      }
      if (first || changed) this.#syncPolling();
    }
    set narrow(value) { this.$('menu').narrow = value; }

    connectedCallback() {
      this.#pollDocument = this.ownerDocument;
      this.#away = this.#frozen = false;
      this.#pollDocument.addEventListener('visibilitychange', this.#visibilityChanged);
      this.#pollDocument.addEventListener('freeze', this.#freeze);
      this.#pollDocument.addEventListener('resume', this.#resume);
      this.#pollDocument.defaultView?.addEventListener('focus', this.#refreshIfOverdue);
      this.#pollDocument.defaultView?.addEventListener('pagehide', this.#pageHide);
      this.#pollDocument.defaultView?.addEventListener('pageshow', this.#pageShow);
      this.#syncPolling();
      if (typeof ResizeObserver === 'function') {
        this.#observer = new ResizeObserver(entries => {
          if (entries.some(entry => entry.target === this.$('strip'))) this.#draw();
          if (entries.some(entry => entry.target !== this.$('strip'))) this.#views.reveal(true);
        });
        this.#observer.observe(this.$('view-nav'));
        this.#observer.observe(this.$('workspaces'));
        this.#observer.observe(this.$('strip'));
      }
    }
    disconnectedCallback() {
      this.#pollDocument.removeEventListener('visibilitychange', this.#visibilityChanged);
      this.#pollDocument.removeEventListener('freeze', this.#freeze);
      this.#pollDocument.removeEventListener('resume', this.#resume);
      this.#pollDocument.defaultView?.removeEventListener('focus', this.#refreshIfOverdue);
      this.#pollDocument.defaultView?.removeEventListener('pagehide', this.#pageHide);
      this.#pollDocument.defaultView?.removeEventListener('pageshow', this.#pageShow);
      this.#pollDocument = undefined;
      this.#observer?.disconnect();
      this.#observer = undefined;
      this.#invalidate();
    }

    #canPoll() {
      return this.isConnected && !this.#away && !this.#frozen && this.#pollDocument?.visibilityState === 'visible' &&
        this.#evidenceViewer && this.#hass.connected !== false;
    }

    #syncPolling() {
      if (!this.#canPoll()) {
        this.#stopPolling();
        this.#holdReadings();
        return;
      }
      if (this.#timer !== undefined) return;
      const timer = setInterval(() => {
        if (timer === this.#timer) this.#refresh(false);
      }, 4000);
      this.#timer = timer;
      this.#refresh();
    }

    // The shell can deliver the connected state both before and after a
    // reconnect. A fresh clock alone cannot validate a reading across it.
    #peerChanged(connection) {
      return this.#lastSnapshot && this.#lastSnapshot.peer !== snapshotPeer(connection);
    }

    #freshSnapshot() {
      return this.#lastSnapshot && !this.#peerChanged(this.#hass?.connection) && !overdue(this.#lastSnapshot);
    }

    #currentReading(control) {
      if (!control.isConnected || control.closest('[hidden]')) return false;
      if (this.#freshSnapshot()) return true;
      this.#holdReadings();
      return false;
    }

    // The four-second poll is aligned to mount, not to the last reply.
    // Expiring a reading must leave any newer request and its deadline intact.
    #setReadingDeadline(online) {
      if (this.#lastSnapshot) clearTimeout(this.#lastSnapshot.timer);
      this.#lastSnapshot = online ? startedNow() : undefined;
      if (online) {
        this.#lastSnapshot.peer = snapshotPeer(this.#hass?.connection);
        this.#lastSnapshot.timer = setTimeout(this.#expireReading, SNAPSHOT_TIMEOUT, this.#lastSnapshot);
      }
    }

    // Retain selectors and authorized historical exports while live values
    // are out of date. Switching workspaces must not reveal those values.
    #holdReadings() {
      if (!this.#lastSnapshot) return;
      const reconnected = this.#peerChanged(this.#hass?.connection);
      this.#setReadingDeadline(false);
      this.#views.updateHints();
      this.#wifiFilter = '';
      if (!this.$('rises-table').hidden || !this.$('event-filter').hidden || this.#exportState?.url) {
        this.#setEventWaiting(true);
      } else if (!this.$('events-sources').hidden || !this.$('events-spectrum').hidden) {
        this.#risesKey = undefined;
        this.#eventNotice(waitingEvents);
      }
      const readings = this.$('readings');
      if (readings.contains(this.shadowRoot.activeElement)) {
        this.#views.selected.focus({ preventScroll: true });
      }
      this.#closeScannerReview();
      if (reconnected || this.#linkPair?.held) this.#closeLinkComparison();
      else this.#linkPair?.pause();
      this.#traffic.update([]);
      this.#sourceNav.refresh(false);
      readings.hidden = true;
      this.#summaryStatus = undefined;
      this.#watch();
      // Discard watch details while the page is hidden. A sample marker
      // belongs to the reader and can survive a temporary polling pause.
      this.$('watch-settings').hidden = true;
      this.#text('rf-empty', 'Waiting for a receiver report.');
      this.#text('as-of', '');
      this.$('strip').dataset.tone = 'quiet';
      this.$('strip').toggleAttribute('data-waiting', true);
      this.#waitingStatus();
    }

    #waitingStatus(blocked = false) {
      this.#text('signal-status', blocked ? connectionWait : updating);
      this.#text('signal-detail', blocked ? 'Earlier requests are still open.' : 'Waiting for Home Assistant.');
    }

    // Visibility only retires snapshot work. Exports keep their own deadline.
    #stopPolling() {
      clearInterval(this.#timer);
      this.#timer = undefined;
      if (this.#transport.waiter === this) this.#transport.waiter = undefined;
      this.#releaseRefresh();
    }

    #invalidate() {
      this.#views.close();
      this.#stopPolling();
      this.#unavailable();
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
      this.$('refresh').removeAttribute('aria-disabled');
      if (runPending && active.pending) this.#refresh();
    }

    async #refresh(urgent = true) {
      if (!this.#canPoll()) return;
      if (this.#lastSnapshot && !this.#freshSnapshot()) this.#holdReadings();
      if (this.#active && overdue(this.#active.started)) {
        urgent ||= this.#active.pending;
        this.#releaseRefresh();
      }
      if (this.#active) { this.#active.pending ||= urgent; return; }
      if (this.#transport.inFlight >= MAX_CALLS) {
        if (this.$('readings').hidden) this.#waitingStatus(true);
        if (this.#transport.waiter === this) return;
        // Keep only the latest mount or selection, never a backlog of polls or clicks.
        if (urgent) this.#transport.waiter = this;
        // Local backpressure is not a failed snapshot; do not discard an
        // authorized export that still has time to complete.
        if ((!urgent || !this.#data) && (!this.#exportState?.pending || overdue(this.#exportState.started))) {
          this.#unavailable(connectionWait);
        }
        return;
      }
      if (this.$('readings').hidden) this.#waitingStatus();
      const active = { pending: false, started: startedNow() };
      this.#active = active;
      this.$('refresh').setAttribute('aria-disabled', 'true');
      const view = this.#view;
      const revision = this.#selectionRevision;
      const peer = snapshotPeer(this.#hass.connection);
      const scoped = !legacyPeers.has(peer);
      const wanted = this.#selected;
      const wantedSweep = this.#sweepSource;
      const expire = () => {
        if (this.#active !== active) return;
        this.#unavailable('Home Assistant did not respond in time.');
        this.#releaseRefresh(true);
      };
      active.timer = setTimeout(expire, SNAPSHOT_TIMEOUT);
      const current = () => {
        if (this.#active !== active || !this.#canPoll()) return false;
        if (overdue(active.started)) { expire(); return false; }
        if (peer !== snapshotPeer(this.#hass.connection)) {
          active.pending = true;
          return false;
        }
        return revision === this.#selectionRevision && view === this.#view;
      };
      try {
        const request = { type: 'spectrum_observatory/snapshot' };
        if (scoped) request.view = view;
        if (wanted && view === 'power') request.source = wanted;
        if (wantedSweep && view === 'survey') request.sweep_source = wantedSweep;
        const data = await this.#callWS(request);
        if (!current()) return;
        if (request.view && (data?.view !== view ||
            ('power' in data) !== (view === 'power') || ('sweep' in data) !== (view === 'survey'))) {
          throw Error('Unexpected snapshot scope');
        }
        this.#render(selectedSnapshot(data, view, wanted, wantedSweep));
        if (this.#accessDenied) {
          this.#accessDenied = false;
          this.#showWorkspace(true);
        }
      } catch (error) {
        if (!current()) return;
        if (scoped && peer && typeof peer === 'object' && unsupportedView(error, view)) {
          legacyPeers.add(peer);
          active.pending = true;
        } else {
          if (error?.code === 'unauthorized') {
            // A snapshot can be refused before Home Assistant updates the
            // viewer. Only a successful reply can reopen the same session.
            this.#accessDenied = true;
            this.#showWorkspace(false);
            this.#views.close();
            this.#resetViewerChoices();
          } else if (error?.code === 'not_loaded') {
            this.#eventPages.resetReceiver();
          }
          this.#unavailable('Home Assistant couldn’t provide the latest readings.', error?.code);
        }
      } finally {
        if (this.#active === active) this.#releaseRefresh(true);
      }
    }

    #unavailable(message, code) {
      this.#render({ at: null, alarm: null, power_sources: [], wifi_sources: [], ble: { state: 'unavailable' }, trends: [], power: null }, false);
      this.#text('rf-empty-title', 'Live spectrum unavailable');
      if (this.#accessDenied || this.#hass?.user?.is_admin === false) {
        this.#text('signal-status', 'Administrator access required');
        this.#text('trend-empty-title', 'Activity is hidden');
        this.#text('trend-empty-detail', 'Only Home Assistant administrators can view these readings.');
        this.#text('signal-detail', 'To see readings and events, switch to an administrator account in Home Assistant.');
        for (const id of ['rf-empty', 'sweep-empty', 'rises-empty']) this.#text(id, 'Administrator access required');
        return;
      }
      if (this.#hass?.connected === false) {
        this.#text('signal-status', 'Disconnected from Home Assistant');
        this.#text('signal-detail', 'Readings will update automatically when Home Assistant reconnects.');
        return;
      }
      const waiting = message && this.#transport.inFlight >= MAX_CALLS;
      const stopped = code === 'not_loaded';
      const title = stopped ? 'Waiting for Spectrum Observatory'
        : waiting ? connectionWait : message ? 'Readings unavailable' : updating;
      const detail = stopped ? 'The integration isn’t running. If you just changed settings, it may take a moment to restart.'
        : message
        ? (waiting ? 'Earlier requests are still open.' : message) + ' The panel will try again automatically.'
        : 'Waiting for the latest readings from Home Assistant.';
      this.#text('signal-status', title);
      this.#text('signal-detail', detail);
      if (waiting && this.#evidenceViewer) this.#text('paths-empty', connectionWait);
      this.#text('rf-empty', message ?? detail);
      this.#text('sweep-empty', message ?? detail);
    }

    // The browser changes the native value before delivering the event.
    // An empty value can mean either Automatic or a removed option.
    #bindChoice(id, previous, choose) {
      const select = this.$(id);
      select.addEventListener('change', event => {
        if (event.target !== select) return;
        const option = select.selectedOptions[0];
        if (!this.#currentReading(select) || !option || option.closest('[disabled], [hidden]')) {
          select.value = previous();
          this.#syncSelectLabel(select);
          return;
        }
        if (select.value !== previous()) choose(select.value, select);
      });
    }

    #select(select, rows, selected) {
      const matches = select.options.length === rows.length && rows.every(([id, label, group, detail], i) => {
        const option = select.options[i];
        return option.value === id && option.text === label && option.title === (detail || '') &&
          (option.parentElement === select ? '' : option.parentElement.label) === (group || '');
      });
      if (!matches) {
        const nodes = document.createDocumentFragment();
        let parent = nodes;
        for (const [id, label, group, detail] of rows) {
          if (!group) parent = nodes;
          else if (parent.label !== group) {
            parent = document.createElement('optgroup');
            parent.label = group;
            nodes.append(parent);
          }
          const option = element('option', label);
          option.value = id;
          if (detail) {
            option.title = detail;
            option.setAttribute('aria-description', detail);
          }
          parent.append(option);
        }
        select.replaceChildren(nodes);
      }
      select.value = selected;
      this.#syncSelectLabel(select);
    }

    // Keep the native picker and its accessible name. The visible text can
    // wrap and follows local choices even before the next snapshot arrives.
    #syncSelectLabel(select) {
      const label = select.nextElementSibling;
      if (!label?.classList.contains('link-value')) return;
      const text = select.selectedOptions[0]?.text ?? '';
      if (label.textContent !== text) label.textContent = text;
    }

    #render(data, online = true, received = true) {
      const model = observationModel(this.#fmt, data, this.#evidenceViewer);
      const revealChange = received && this.#checkSignalList(data, model);
      // A browser can drop focus immediately when a parent becomes hidden.
      const focused = this.shadowRoot.activeElement;
      const hadVisibleFocus = focused && !focused.closest('[hidden]') && !focused.disabled;
      const sensorFocus = hadVisibleFocus && focused.dataset.sensor;
      const sensorVisible = sensorFocus && reportInView(focused);
      const keepVisible = hadVisibleFocus && focused.matches('#overview-ble-setup a, #source-settings, #path-filter') &&
        reportInView(focused);
      const interfaceFocus = hadVisibleFocus && this.$('wifi-interface-list').contains(focused);
      const streamFocus = hadVisibleFocus && this.$('wifi-hardware-rows').contains(focused);
      const streamVisible = streamFocus && streamControlVisible(focused, this.$('wifi-hardware-table'));
      const meshPage = hadVisibleFocus && focused.classList.contains('mesh-action')
        ? focused.closest('[role="tabpanel"]') : null;
      const reportVisible = hadVisibleFocus && (meshPage || focused === this.$('paths-empty') ||
        this.$('paths-table').contains(focused) || this.$('path-tools').contains(focused)) &&
        reportInView(focused, this.$('paths-table'));
      // A hidden panel can miss a locale or layout change. Redraw once on return.
      const keepSample = received && !!this.#lastSnapshot;
      if (received) this.#setReadingDeadline(online);
      this.$('strip').removeAttribute('data-waiting');
      this.$('readings').hidden = false;
      this.#data = data;
      this.#views.updateHints();
      // The local adapter groups refer to these exact rows. Keep both views
      // on one projection until a refresh, locale change or invalidation.
      const { observers, inventory, localWifi } = model;
      this.#wifiReport = { observers, inventory, localWifi, local: localWifiInterfaces(observers, inventory.ids) };
      this.#text('as-of', Number.isFinite(data.at) ? `Updated ${this.#fmt.time(data.at)}` : '');
      const sources = model.receivers;
      this.#meshHistory.update(online && this.#evidenceViewer ? data.mesh_history : null, data.at);
      this.#overview(data, online, model, focused);
      this.#watch(data.receiver_health);
      const selected = online ? this.#selected : '';
      const options = receiverOptions(sources, selected, watchOptionLabels);
      this.$('receiver-control').hidden = !options.length;
      this.#select(this.$('receiver'), [['', 'Automatic (power rises first)'], ...options], selected);
      const frame = data.power;
      this.$('rf-empty').hidden = !!frame;
      this.$('rf-welcome').hidden = !!frame;
      this.$('rf-body').hidden = !frame;
      this.$('trace-guide').hidden = !frame;
      if (frame) {
        this.#offerReceiver('power');
        this.#receiverHelp();
        const source = sources.find(s => s.id === frame.id);
        this.#text('peak', `${this.#fmt.num(frame.peak_db)} ${frame.unit}`);
        this.#text('peak-freq', this.#fmt.mhz(frame.peak_hz));
        this.$('peak-jump').setAttribute('aria-label', `Move the cursor to ${this.#fmt.mhz(frame.peak_hz)}, the highest average power`);
        this.#text('bin-size', this.#fmt.frequencyWidth(frame.step_hz));
        const learning = source?.state === 'learning';
        const progress = baselineProgress(this.#fmt, source, frame);
        this.#text('baseline-status', progress?.label ?? stateName(source?.state));
        showBaselineProgress(this.$('baseline-status'), progress, frame.id);
        const reason = baselineReasons.get(frame.baseline_reason);
        const requirement = progress ? this.#fmt.num(progress.target) + ' comparable reports' : 'enough comparable reports';
        this.#text('baseline-note', learning
          ? `${reason ? reason + ' ' : ''}Rise detection for ${frame.id} starts after ${requirement}.`
          : '');
        this.#text('rf-unit', powerCaption(frame.unit));
        this.$('peak-control').hidden = !frame.peak_hold_db;
        const capture = frame.capture_mode === 'continuous' ? 'Continuous capture' : frame.capture_mode === 'burst' ? 'Short capture' : '';
        const window = capture ? `${capture} · ${this.#fmt.duration(frame.capture_seconds)} of samples per report` : 'Capture mode not reported';
        const timing = `${frame.id} · ${age(frame.measured_at, data.at, 'Measured')} · ${window}`;
        this.#text('capture-summary', Number.isFinite(frame.missing_windows) ? `${timing} · ${this.#fmt.gapText(frame.missing_windows)} since first report` : timing);
        const bin = this.$('bin');
        bin.max = String(frame.values_db.length - 1);
        const key = [frame.id, frame.start_hz, frame.step_hz, frame.values_db.length, frame.unit].join(':');
        if (this.#lastSource !== key) {
          this.#liveMarker.reset();
          this.#cursorBin = peakIndex(frame);
          this.#pinnedTime = '';
          this.#lastSource = key;
        }
      } else {
        const recovery = powerRecovery(sources, selected, data.feed_enabled, this.#fmt);
        this.#offerReceiver('power', this.#view === 'power' ? recovery.alternative : undefined);
        const available = online && this.#view === 'power';
        this.#receiverHelp(available ? recovery : undefined);
      }
      this.#sweep(data, online);
      this.#wifi();
      const localOff = online && model.localWifi === 'disabled';
      this.$('wifi-settings').hidden = !localOff;
      this.$('wifi-local-off').hidden = !localOff || !model.observers.adapters.length;
      this.#wifiLinks(model.station);
      this.#wifiHardware(data.wifi_hardware, data.at, inventory);
      const rebuilding = rebuildingBluetooth(data.ble);
      const period = rebuilding ? 'since reset' : 'last minute';
      this.#text('ble-status', online ? bluetoothStatus(data.ble) : 'Bluetooth readings are unavailable.');
      for (const group of [this.$('ble-setup'), this.$('overview-ble-setup')]) {
        for (const link of group.children) {
          const sharedSettings = localOff && group === this.$('overview-ble-setup') && data.ble.state === 'disabled';
          link.hidden = !online || !this.#evidenceViewer || sharedSettings || link.dataset.bleState !== data.ble.state;
        }
      }
      this.#text('ble-count-label', rebuilding ? 'Addresses since reset' : 'Addresses in the last minute');
      this.#text('ble-median-label', 'Median · ' + period);
      this.#text('ble-peak-label', 'Strongest · ' + period);
      this.#bluetoothStats(data.ble);
      this.#receiverPaths(model, data.at, online, reportVisible);
      this.#rises(data, online, sources);
      const returnHeading = this.#sourceNav.refresh(online, hadVisibleFocus && focused);
      this.#draw({ keepSample });
      const current = this.shadowRoot.activeElement;
      if (keepVisible && current === focused && !focused.closest('[hidden]') && !reportInView(focused)) {
        focused.scrollIntoView?.({ block: 'center', behavior: 'instant' });
      }
      if (revealChange && current === this.$('signal-change')) this.#revealReportChange(current);
      if (reportVisible && current !== focused && current === this.$('mesh-change') && !this.$('page-sources').hidden) {
        this.#revealReportChange(current);
      }
      if (sensorFocus) {
        // A reading can move between the chart and the missing sensor list.
        const target = this.#sensorTarget(sensorFocus);
        if (target !== current) target.focus({ preventScroll: true });
        if (target !== focused || (sensorVisible && !reportInView(target))) {
          target.scrollIntoView?.({ block: 'center' });
        }
        return;
      }
      if ((streamFocus || interfaceFocus) && (!current || current === focused) && online) {
        const target = focused.isConnected ? focused
          : this.$(this.$('wifi-hardware').hidden ? 'wifi-title' : 'wifi-hardware-title');
        if (!target.closest('[hidden]')) {
          if (current !== target) target.focus({ preventScroll: !interfaceFocus || target === focused });
          if (streamVisible && (target !== focused || !streamControlVisible(target, this.$('wifi-hardware-table')))) {
            target.scrollIntoView?.({ block: 'center', behavior: 'instant' });
          }
        }
      }
      if (meshPage && (!current || current === focused)) {
        const same = Array.from(meshPage.querySelectorAll('.mesh-action'))
          .find(link => link.dataset.families === focused.dataset.families && !link.closest('[hidden]'));
        const fallback = meshPage.id === 'page-overview' ? 'go-sources'
          : !this.$('paths-table').hidden ? 'paths-table' : this.$('path-tools').hidden ? 'paths-empty' : 'path-filter';
        restoreReportFocus(same, this.$(fallback), this.$('paths-table'), reportVisible);
      }
      if (hadVisibleFocus && (!current || current === focused) &&
          (focused.closest('[hidden]') || (focused.disabled && focused.closest('.history-time')))) {
        const target = returnHeading ?? this.#readingFocusTarget(focused);
        if (target && !target.closest('[hidden]')) {
          target.focus({ preventScroll: true });
          target.scrollIntoView?.({ block: 'center' });
        } else {
          this.#views.selected.focus({ preventScroll: true });
        }
      }
    }

    #readingFocusTarget(focused) {
      if (focused === this.$('wifi-airtime-title')) return this.$('wifi-title');
      if (this.$('source-sections').contains(focused) || focused.classList.contains('source-back')) return this.$('source-nav-toggle');
      if (focused === this.$('scanner-review-open') || this.$('scanner-review').contains(focused)) return this.$('coverage-title');
      if (['ble-active', 'ble-passive', 'ble-reported-link', 'ble-slots-link', 'ble-group-link', 'ble-tx-link', 'ble-signal-gap-link'].includes(focused?.id)) return this.$('ble-title');
      if (this.$('wifi-queue').contains(focused)) return this.$('wifi-title');
      if (focused.closest('.reading-guide') || this.$('overview-ble-setup').contains(focused)) return this.$('go-sources');
      if (this.$('ble-setup').contains(focused)) return this.$('ble-title');
      if (this.$('radio-telemetry').contains(focused)) return this.$('coverage-title');
      if (focused === this.$('wifi-settings')) return this.$('wifi-title');
      if (focused === this.$('marker-value') || focused === this.$('marker-toggle') || focused === this.$('peak-toggle')) {
        return this.$(this.$('rf-body').hidden ? 'receiver' : 'bin');
      }
      if (focused === this.$('heat-latest') || focused === this.$('heat-gap-next')) return this.$('heat-report');
      if (focused === this.$('sweep-newest')) return this.$('sweep-source');
      if (focused === this.$('receiver-auto')) return this.$('receiver');
      if (this.$('rf-welcome').contains(focused)) {
        if (!this.$('rf-body').hidden) return this.$('bin');
        if (!this.$('receiver-control').hidden) return this.$('receiver');
        return this.$(this.$('example-toggle').hidden ? 'tab-spectrum' : 'example-toggle');
      }
      if (focused === this.$('sweep-back') || focused === this.$('sweep-peak')) {
        return this.$(this.$('sweep-body').hidden ? 'sweep-source' : 'sweep-bin');
      }
      if (focused === this.$('sweep-gap-next') && !this.$('sweep-body').hidden) return this.$('sweep-bin');
      if (focused.closest('.event-pages')) return this.$(this.$('rises-table').hidden ? 'rises-empty' : 'rises-table');
      if (focused === this.$('sensor-toggle') || focused === this.$('radio-toggle') ||
          focused.closest('.overview-pages')) return this.$('go-sources');
      if (this.$('mesh-history').contains(focused)) {
        return this.$(this.$('mesh-history').hidden ? 'coverage-title' : 'mesh-cursor');
      }
      if (this.$('ble-history').contains(focused)) {
        return this.$(this.$('ble-cursor').disabled ? 'ble-title' : 'ble-cursor');
      }
      if (this.$('trend-body').contains(focused) && !this.$('trend-cursor').disabled) return this.$('trend-cursor');
      // Keep readers beside the evidence that replaced the hidden control.
      if (this.$('wifi-hardware').contains(focused)) {
        return this.$(this.$('wifi-hardware').hidden ? 'wifi-title' : 'wifi-hardware-title');
      }
      if (this.$('wifi-link').contains(focused)) {
        if (this.$('wifi-link').hidden) return this.$('wifi-title');
        if (this.#linkPair) return this.$('wifi-pair-toggle');
        if (focused === this.$('tid-select') && !this.$('tid-table').hidden) return this.$('tid-table');
        if (focused === this.$('wifi-link-return') && !this.$('wifi-link-tools').hidden) return this.$('wifi-link-select');
        if (this.$('wifi-link-table').hidden && !this.$('wifi-link-tools').hidden) return this.$('wifi-link-select');
        return this.$(this.$('wifi-link-table').hidden ? 'wifi-link-status' : 'wifi-link-table');
      }
      if (this.$('channel-tools').contains(focused) || focused === this.$('wifi-table')) {
        if (!this.$('channel-tools').hidden) return this.$('channel-filter');
        return this.$(this.$('wifi-table').hidden ? 'wifi-empty' : 'wifi-table');
      }
      if (focused === this.$('wifi-view-phy') || focused === this.$('wifi-alternative') || focused === this.$('wifi-current-results')) return this.$('wifi-title');
      if (focused === this.$('wifi-empty')) return this.$('wifi-table');
      if (focused === this.$('wifi-filter-clear')) return this.$(this.$('wifi-control').hidden ? 'wifi-title' : 'wifi-select');
      if (focused === this.$('wifi-select')) {
        return this.$(this.$('wifi-observer').hidden ? 'wifi-empty' : 'wifi-title');
      }
      return null;
    }

    #offerReceiver(view, id) {
      const survey = view === 'survey';
      const auto = this.$(survey ? 'sweep-newest' : 'receiver-auto');
      const name = survey ? 'sweep-other' : 'receiver-other';
      if (survey) this.$('sweep-actions').hidden = !id;
      auto.hidden = !id;
      const previous = this.$(name);
      if (previous?.value === id) return;
      // Never change a focused or pressed button to target a different receiver.
      if (previous && previous === this.shadowRoot.activeElement) this.$(survey ? 'sweep-source' : 'receiver').focus();
      previous?.remove();
      if (!id) return;
      const button = element('button', 'View ' + id);
      button.id = name;
      button.value = id;
      button.type = 'button';
      button.addEventListener('click', () => {
        if (button !== this.$(name) || this.#view !== view || !this.#currentReading(button)) return;
        if (survey) this.#chooseSurvey(id);
        else this.#inspectPower(id);
      });
      auto.before(button);
    }

    #chooseReceiver(source) {
      this.#selectionRevision++;
      this.#selected = source;
      this.#syncSelectLabel(this.$('receiver'));
      this.#clearPower();
      this.#receiverHelp();
      this.#offerReceiver('power');
      this.#text('rf-empty-title', 'Updating live spectrum');
      this.$('rf-body').hidden = true;
      this.$('rf-welcome').hidden = false;
      this.$('rf-empty').hidden = false;
      this.#text('rf-empty', 'Requesting receiver data…');
      this.#refresh();
    }

    #inspectPower(id) {
      if (this.#view === 'power') {
        const select = this.$('receiver');
        select.value = id;
        select.focus();
        if (this.#selected !== id) this.#chooseReceiver(id);
        return;
      }
      this.#selected = id;
      this.#selectionRevision++;
      this.#showPage('spectrum', true);
    }

    #powerCoverage(sources, now) {
      const list = this.$('power-coverage');
      const single = sources[0]?.state;
      const show = sources.length > 1 || pendingReceivers.has(single) || single === 'learning' || single === 'stale';
      const rows = show ? [...sources].sort((a, b) => a.id.localeCompare(b.id)) : [];
      const focused = this.shadowRoot.activeElement;
      const existing = new Map(Array.from(list.children, item => [item.dataset.id, item]));
      const ids = new Set(rows.map(row => row.id));
      for (const [id, item] of existing) {
        if (ids.has(id)) continue;
        if (item.contains(focused)) this.$('go-spectrum').focus({ preventScroll: true });
        item.remove();
      }
      list.hidden = !rows.length;
      // Preserve the focused node even when a new receiver sorts before it.
      for (const [index, row] of rows.entries()) {
        const { id, state, start_hz: start, end_hz: end } = row;
        let item = existing.get(id);
        if (!item) {
          item = document.createElement('li');
          item.dataset.id = id;
          const control = document.createElement('button');
          control.type = 'button';
          control.append(element('strong', id), element('small', ''), element('span', ''));
          control.onclick = () => {
            if (this.#currentReading(control)) this.#inspectPower(id);
          };
          item.append(control);
        }
        if (list.children[index] !== item) list.insertBefore(item, list.children[index] ?? null);
        const button = item.firstElementChild;
        const [, range, status] = button.children;
        button.dataset.state = state;
        const bounds = pendingReceivers.has(state) ? 'Expected receiver'
          : state === 'stale' ? (Number.isFinite(row.measured_at) && row.measured_at <= now
            ? age(row.measured_at, now, 'Last measured') : 'No current readings')
          : Number.isFinite(start) && Number.isFinite(end) && end >= start
            ? start === end ? this.#fmt.mhz(start) : `${this.#fmt.mhz(start)} – ${this.#fmt.mhz(end)}`
            : 'Frequency range unavailable';
        if (range.textContent !== bounds) range.textContent = bounds;
        const progress = baselineProgress(this.#fmt, row);
        const label = row[watchIssue]?.caseMatch ? 'Check ID capitalization'
          : state === 'stale' ? 'Out of date'
          : progress ? 'Learning · ' + progress.label
          : pendingReceivers.get(state) ?? stateName(state);
        if (status.textContent !== label) status.textContent = label;
        showBaselineProgress(button, progress, id);
        const description = `Inspect ${id} · ${bounds} · ${label}`;
        if (button.getAttribute('aria-label') !== description) button.setAttribute('aria-label', description);
      }
    }

    #coverageLinks(model, online) {
      const { measurements } = model;
      // Independent shortcuts share one missing-signal message.
      const hasSignal = measurements.signal || measurements.channel || measurements.link || measurements.scanner;
      const categories = Object.keys(measurementNames);
      const missing = categories.filter(key => !(key === 'signal' ? hasSignal : measurements[key]))
        .map(key => key === 'noise' && !measurements.busy ? 'noise' : measurementNames[key]);
      const compact = online && missing.length >= 2 && missing.length < categories.length;
      for (const [key, source] of Object.entries(measurements)) {
        const id = 'measure-' + key;
        const value = this.$(id);
        const destination = online && source ? measurementTarget(this.#fmt, key, source, this.#data.ble) : null;
        const identity = destination && JSON.stringify(destination.identity);
        if (key === 'link') this.#text('measure-link-stat', destination?.statistic ?? '');
        if (key === 'signal' || key === 'channel') {
          this.#text(id + '-label', destination?.title ?? (key === 'signal' ? 'Signal strength' : ''));
        }
        const caption = this.$(id + '-source');
        const name = destination?.label ?? '';
        const frequency = destination?.frequency;
        const description = frequency ? name + ' ' + frequency : name;
        if (caption.textContent !== description) {
          if (frequency) caption.replaceChildren(element('bdi', name), ' ', element('bdi', frequency));
          else caption.textContent = name;
        }
        value.dataset.present = String(Boolean(destination));
        const optional = !categories.includes(key) || (key === 'signal' && hasSignal && !source);
        value.parentElement.hidden = !destination && (compact || optional);
        let button = value.querySelector('button');
        if (button && this.#measurementIds.get(button) !== identity) {
          if (button === this.shadowRoot.activeElement) this.$('go-sources').focus();
          // SourceNavigation can then tell that the original action is gone,
          // even if the same alias returns after another poll.
          button.onclick = null;
          button = null;
        }
        if (!destination) {
          this.#text(id, optional ? '' : online ? 'No report' : 'Unavailable');
          continue;
        }
        if (!button) {
          button = document.createElement('button');
          button.type = 'button';
          this.#measurementIds.set(button, identity);
          const { target } = destination;
          const selection = target === 'spectrum' ? source.id : source.key;
          const sensor = target === 'paths-table' ? source.source : null;
          button.onclick = () => {
            if (!this.#freshSnapshot()) return this.#holdReadings();
            if (target === 'spectrum') this.#inspectPower(selection);
            else if (target === 'wifi-title') this.#inspectWifi(selection, button);
            else if (sensor) {
              const row = this.#reportRows.signal(sensor);
              if (row) this.#inspectSource(target, button, row);
            } else this.#inspectSource(target, button);
          };
          value.replaceChildren(button);
        }
        const { reading } = destination;
        if (button.textContent !== reading) button.textContent = reading;
        const label = [this.$(id + '-label').textContent.trimEnd(), reading, description].filter(Boolean).join(', ');
        if (button.getAttribute('aria-label') !== label) button.setAttribute('aria-label', label);
      }
      this.$('measurements').hidden = online && missing.length === categories.length;
      const note = this.$('measurement-note');
      const show = online && missing.length >= 2;
      if (!show) {
        if (note.firstChild) note.replaceChildren();
      } else if (note.childElementCount !== missing.length ||
          missing.some((name, i) => note.children[i].textContent !== name)) {
        const parts = missingMeasurements.formatToParts(missing).map(({ type, value }) =>
          type === 'element' ? element('span', value) : value);
        note.replaceChildren('No current readings for ', ...parts, '.');
      }
      note.hidden = !show;
    }

    #sourceCount(kind, text, action, note = '') {
      const link = this.$(kind + '-count-link');
      if (!action && this.shadowRoot.activeElement === link) this.$('go-sources').focus({ preventScroll: true });
      this.#text(link.id, action ? text : '');
      const label = action ? text + '. ' + action : '';
      if (link.getAttribute('aria-label') !== label) link.setAttribute('aria-label', label);
      link.hidden = !action;
      this.#text(kind + '-summary', action ? note : text);
    }

    #bindWifiRows(list) {
      list.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button || button.closest('[hidden], details:not([open])')) return;
        this.#inspectWifi(button.dataset.observer, button);
      });
    }

    // Keep each host's reported interfaces together, even across a reorder.
    #bindWifiLimits() {
      const title = this.$('overview-wifi-limit');
      const details = title.parentElement;
      const list = this.$('wifi-limit-rows');
      const pages = this.$('overview-limit-pages');
      let groups = [];
      let selected;
      const draw = (index = -1) => {
        const [group] = this.#previewRows('limit', groups, index);
        selected = group?.id;
        this.#text('wifi-limit-host', selected ?? '');
        this.#text('wifi-limit-count', group ? '4 of ' + this.#fmt.num(group.total) + ' shown' : '');
        sourceButtons(list, group?.rows ?? [], title, (button, row) => {
          const { count } = row;
          const status = count == null ? row.status : this.#fmt.num(count) + (count === 1 ? ' result' : ' results');
          const label = row.name + ' ' + status + ', ' + group.id + '. View Wi-Fi interface';
          if (button.getAttribute('aria-label') === label) return;
          button.dataset.observer = row.key;
          button.setAttribute('aria-label', label);
          button.replaceChildren(element('bdi', row.name), element('span', status));
        });
      };
      this.#bindPreviewPages('limit', list.id, 'Wi-Fi source', draw);
      this.#bindWifiRows(list);
      return model => {
        const omitted = model?.observers.omitted ?? 0;
        if (!omitted && details.hidden) return;
        const active = this.shadowRoot.activeElement;
        groups = omitted ? wifiLimitGroups(model) : [];
        if (!omitted) {
          if (details.contains(active)) this.$('go-sources').focus({ preventScroll: true });
          details.open = false;
        } else if (groups.length === 1 && pages.contains(active)) title.focus({ preventScroll: true });
        details.hidden = title.hidden = !omitted;
        this.#text(title.id, omitted ? this.#fmt.num(omitted) +
          (omitted === 1 ? ' interface not shown' : ' interfaces not shown') : '');
        draw(groups.findIndex(group => group.id === selected));
      };
    }

    // Page the already validated rows. A poll can move a focused source
    // or the return destination of the open inspector to a different page.
    #wifiPageIndex(list, rows) {
      const active = this.shadowRoot.activeElement;
      const origin = list.contains(active) ? active : this.#sourceNav.origin('wifi-title');
      return list.contains(origin) ? rows.findIndex(item => item.identity === origin.value) : -1;
    }

    #bindWifiComparison(kind, label, render) {
      const prefix = 'wifi-' + kind;
      const title = this.$(prefix + '-title');
      const details = title.parentElement;
      const list = this.$(prefix + '-rows');
      const all = this.$(prefix + '-all');
      const tools = all.parentElement;
      let rows = [];
      const draw = () => {
        const active = this.shadowRoot.activeElement;
        const match = this.#wifiPageIndex(list, rows);
        const multiple = rows.length > PREVIEW_SIZE;
        const expanded = multiple && all.getAttribute('aria-expanded') === 'true';
        if (!multiple && tools.contains(active)) title.focus({ preventScroll: true });
        tools.hidden = all.hidden = !multiple;
        all.setAttribute('aria-expanded', String(expanded));
        const action = expanded ? 'Show ' + this.#fmt.num(PREVIEW_SIZE) + ' at a time' : 'Show all ' + this.#fmt.num(rows.length);
        this.#text(all.id, multiple ? action : '');
        if (multiple) all.setAttribute('aria-label', action + (expanded ? ', ' : ' ') + label);
        else all.removeAttribute('aria-label');
        const shown = this.#previewRows(kind, rows, match, expanded);
        sourceButtons(list, shown, title, (button, item) => {
          if (button.dataset.observer !== item.key) button.dataset.observer = item.key;
          render(button, item);
        });
      };
      this.#bindPreviewPages(kind, list.id, label, draw);
      all.addEventListener('click', () => {
        if (all.hidden || !details.open) return;
        if (!this.#freshSnapshot()) return this.#holdReadings();
        if (list.contains(this.shadowRoot.activeElement)) all.focus({ preventScroll: true });
        all.setAttribute('aria-expanded', String(all.getAttribute('aria-expanded') !== 'true'));
        draw();
      });
      this.#bindWifiRows(list);
      return items => {
        if (items.length < 2 && details.hidden) return;
        rows = items.length > 1 ? items : [];
        if (!rows.length) {
          if (details.contains(this.shadowRoot.activeElement)) this.$('go-sources').focus({ preventScroll: true });
          details.open = false;
        }
        details.hidden = !rows.length;
        draw();
      };
    }

    #surveyButton(button, row) {
      const frequency = row.surveyReading ? this.#fmt.fine(row.surveyReading.frequency_mhz) + ' MHz'
        : this.#fmt.num(row.surveyFrequencies.length) + ' channels';
      const label = [row.label, frequency, 'Busy time', row.busyLabel ?? 'No report',
        'Noise', row.noiseLabel ?? 'No report'].join(', ');
      if (button.getAttribute('aria-label') === label) return;
      button.setAttribute('aria-label', label);
      const name = element('span', '');
      name.append(element('bdi', row.label), element('small', frequency));
      const metric = (title, reading) => {
        const value = element('span', reading ?? 'No report');
        if (reading == null) value.className = 'muted';
        value.prepend(element('small', title));
        return value;
      };
      button.replaceChildren(name, metric('Busy time', row.busyLabel), metric('Noise', row.noiseLabel));
    }

    #wifiCounts(rows) {
      const host = rows.length > 1 && rows.every(row => row.name && row.sourceId === rows[0].sourceId)
        ? rows[0].sourceId : '';
      this.#text('wifi-count-host', host);
      this.$('wifi-count-host').hidden = !host;
      this.#text('wifi-count-title', rows.length > 1 ? 'Compare ' + this.#fmt.num(rows.length) + ' interfaces' : '');
      this.#compareCounts(rows);
    }

    #countButton(button, { label, name, sourceId, count }) {
      const showHost = this.$('wifi-count-host').hidden;
      const heading = showHost ? label : name;
      const value = this.#fmt.num(count);
      if (button.lastElementChild?.textContent !== value || button.firstElementChild?.textContent !== heading) {
        const title = element('span', '');
        if (showHost) {
          const divider = element('span', ' / ');
          divider.className = 'wifi-divider';
          title.append(element('bdi', sourceId), divider);
        }
        title.append(element('bdi', name));
        button.replaceChildren(title, element('strong', value));
        button.setAttribute('aria-label', label + ', ' + wifiResultCount(this.#fmt, count) + '. View channels');
      }
    }

    // A native press belongs to one destination, even if a replacement
    // has the same label. Keep the node when only the readings change.
    #wifiAction(id, identity, fallback, activate) {
      const current = this.$(id);
      if (current.dataset.interface === identity) return current;
      if (this.shadowRoot.activeElement === current) this.$(fallback).focus();
      current.onclick = null;
      delete current.dataset.interface;
      if (!identity) return current;
      const next = current.cloneNode(false);
      next.dataset.interface = identity;
      next.onclick = () => {
        if (this.#currentReading(next)) activate(next);
      };
      current.replaceWith(next);
      return next;
    }

    #wifiTarget(id, candidates, identify = wifiInterfaceKey) {
      const previous = this.$(id).dataset.observer;
      const target = candidates.find(item => item.key === previous) ?? candidates[0];
      this.#wifiShortcut(id, target && identify(target), target?.key);
      return target;
    }

    #wifiShortcut(id, identity, observer) {
      const link = this.#wifiAction(id, identity, 'go-sources', button => {
        if (observer) this.#inspectWifi(observer, button);
        else this.#inspectSource('wifi-link-detail', button);
      });
      if (link.dataset.observer !== (observer ?? '')) link.dataset.observer = observer ?? '';
    }

    #inspectWifi(key, origin) {
      if (!this.#freshSnapshot()) return this.#holdReadings();
      this.#wifiFilter = origin?.id === 'wifi-cache-link' ? 'missing'
        : origin?.id === 'wifi-stale-link' ? 'stale' : '';
      this.#wifiSelection = key;
      if (origin?.id === 'wifi-airtime-link') {
        const row = this.#wifiReport.observers.adapters.find(item => item.key === key);
        if (row?.airtime && !row.airtimeChannels) this.#airtime.choose(row, row.airtimeFrequency);
      }
      this.#wifi();
      this.#inspectSource('wifi-title', origin);
    }

    #rememberRadioOrigin(id, key) {
      this.#clearRadioOrigin();
      this.#sourceNav.forget('radio-title');
      this.#radioOrigin = { id, key };
      this.#text('radio-back', id === 'coverage-rows'
        ? (this.$('path-clear').hidden ? 'Back to receiver reports' : 'Back to results')
        : 'Back to overview');
      this.$('radio-back').hidden = false;
    }

    #clearRadioOrigin() {
      if (!this.#radioOrigin) return;
      this.$('radio-rows').querySelector('[aria-current]')?.removeAttribute('aria-current');
      this.#radioOrigin = undefined;
      this.$('radio-back').hidden = true;
    }

    #returnFromRadio() {
      if (!this.#radioOrigin) return;
      const { id, key } = this.#radioOrigin;
      if (id === 'coverage-rows') this.#clearRadioOrigin();
      else this.#showPage('overview');
      // Polling replaces search rows. Resolve the original source again, never its position.
      const origin = this.$(id);
      let target = key ? visibleRadioButton(origin, key)
        : id === 'overview-radio' ? origin.querySelector('button') : origin;
      if (!target || target.closest('[hidden]')) {
        target = id === 'coverage-rows'
          ? this.$(this.$('path-tools').hidden ? 'paths-empty' : 'path-filter')
          : this.$('go-sources');
      }
      target.focus({ preventScroll: true });
      target.scrollIntoView?.({ block: 'center' });
    }

    #checkSignalList(data, model) {
      const notice = this.$('signal-change');
      if (!model.sensors.length && !model.signalGaps) {
        if (notice.hidden) return;
        if (this.shadowRoot.activeElement === notice) {
          this.$(this.$('page-sources').hidden ? 'go-sources' : 'coverage-title').focus();
        }
        notice.hidden = true;
        return;
      }
      const before = this.#data?.receiver_paths?.signal_revision;
      const after = data.receiver_paths.signal_revision;
      // Older integrations omit the marker. Never use malformed values
      // to carry an open report into a new snapshot.
      if (before === after && (after === undefined || observationRevision(after))) return;
      const rows = this.$('coverage-rows');
      if (!rows.querySelector('[data-signal-alias]')) return;

      const active = this.shadowRoot.activeElement;
      const readings = this.$('sensor-readings');
      const measurement = readings.childElementCount && this.$('measure-signal').querySelector('button');
      const inReport = active?.closest('[data-signal-alias]');
      const inPreview = active?.dataset.sensor || (measurement && active === measurement);
      const moveFocus = inPreview || inReport || active === notice;
      const visible = moveFocus && reportInView(active, this.$('paths-table'));
      const reviewing = rows.querySelector('[data-signal-alias]:is([aria-current], [data-times-open])');
      const searching = !this.$('page-sources').hidden && pathQuery(this.$('path-filter').value).signal;
      this.#clearSignalRow();
      // Retire controls as well as details. Even an identical value and
      // timestamp can now belong to a different owner of the same number.
      if (measurement) this.#measurementIds.delete(measurement);
      readings.replaceChildren();
      this.$('sensor-outages').replaceChildren();
      if (moveFocus || reviewing || searching) {
        this.$(this.$('page-sources').hidden ? 'sensor-preview' : 'paths-table').before(notice);
        notice.hidden = false;
        if (moveFocus) notice.focus({ preventScroll: true });
      }
      return visible;
    }

    #revealReportChange(notice) {
      // Rebuild first. An old scroll offset can put a different source's
      // reading directly under the notice with its name out of view.
      if (!this.$('page-sources').hidden) {
        const table = this.$('paths-table');
        const row = notice.dataset.issue ? this.#meshWarnings.report(notice.dataset.issue)
          : table.querySelector('[data-signal-alias]:not([hidden])');
        if (row && !row.hidden) {
          const viewport = table.getBoundingClientRect().top + table.clientTop;
          const top = viewport + table.querySelector('thead').offsetHeight;
          const desired = table.scrollTop + Math.floor(row.getBoundingClientRect().top - top);
          const limit = table.scrollHeight - table.clientHeight;
          let start = desired;
          // Near the end there may be too little content below this row.
          // Include whole preceding reports if the target name still fits.
          if (desired > limit && limit > 0) {
            const bottom = table.scrollTop + row.cells[0].getBoundingClientRect().bottom - viewport;
            for (let previous = row.previousElementSibling; previous; previous = previous.previousElementSibling) {
              if (previous.hidden) continue;
              const offset = table.scrollTop + Math.floor(previous.getBoundingClientRect().top - top);
              if (offset > limit) continue;
              if (bottom - offset <= table.clientHeight) start = offset;
              break;
            }
          }
          table.scrollTop = start;
        }
      }
      notice.scrollIntoView?.({ block: 'start', behavior: 'instant' });
    }

    #clearReportSelection() {
      this.#meshWarnings.clear();
      this.#clearSignalRow();
    }

    #clearSignalRow() {
      this.$('signal-change').hidden = true;
      this.#signalOrigin = undefined;
      for (const toggle of this.$('coverage-rows').querySelectorAll('.signal-time-toggle[aria-expanded="true"]')) {
        this.#reportRows.showTimes(toggle.closest('tr'), false);
      }
      const row = this.$('coverage-rows').querySelector('[data-signal-alias][aria-current]');
      if (!row) return;
      row.removeAttribute('aria-current');
      row.removeAttribute('tabindex');
      row.querySelector('.sensor-back').remove();
      this.#reportRows.showTimes(row, false);
      this.#reportRows.enableTimes(row);
    }

    #markSignalRow(row) {
      let label = 'Back to sensors';
      if (this.#signalOrigin) label = this.#signalOrigin.isConnected ? 'Back to measurements' : 'Back to overview';
      // Measurements can switch sensors while this report stays open.
      const current = row.querySelector('.sensor-back');
      if (current) {
        if (current.textContent !== label) current.textContent = label;
        return current;
      }
      row.tabIndex = -1;
      row.setAttribute('aria-current', 'true');
      const back = element('button', label);
      back.type = 'button';
      back.className = 'sensor-back';
      back.addEventListener('click', () => this.#returnToSensor(row.dataset.signalAlias));
      const toggle = row.querySelector('.signal-time-toggle');
      if (toggle) {
        toggle.replaceWith(toggle.firstElementChild);
        this.#reportRows.showTimes(row, true);
      }
      // Waiting sensors have no time cell on narrow screens.
      row.cells[row.hasAttribute('data-signal-gap') ? 2 : 3].append(back);
      return back;
    }

    #returnToSensor(alias) {
      const origin = this.#signalOrigin;
      this.#showPage('overview');
      const target = !origin ? this.#sensorTarget(alias) : origin.isConnected ? origin : this.$('go-sources');
      if (this.$('sensor-guide').contains(target)) this.$('sensor-guide').open = true;
      target.focus({ preventScroll: true });
      target.scrollIntoView?.({ block: 'center' });
    }

    #inspectSource(id, origin, signalRow) {
      const mesh = ['mesh-report', 'mesh-setup', 'mesh-limit', 'mesh-outage', 'mesh-entry'].includes(id);
      const scanner = ['scanner-signal', 'scanner-stopped', 'scanner-active', 'scanner-passive', 'scanner-activity', 'scanner-slots', 'scanner-group', 'scanner-tx', 'scanner-gap'].includes(id);
      const target = this.$(id === 'wifi-link-detail' ? 'wifi-link-table' : mesh || scanner || id === 'sensor-gap' ? 'paths-table' : id);
      if (this.$('page-sources').hidden) {
        this.#sourceNav.leadWith(target);
        this.#showPage('sources');
      }
      if (this.#links.choice && (id === 'wifi-link-table' || id === 'wifi-link-detail')) {
        const station = stationModel(this.#data);
        const link = id === 'wifi-link-table' ? station.signal : station.detail;
        if (this.#links.inspect(link)) this.#wifiLinks(station);
      }
      if (id === 'wifi-adapter-queue-title') this.$('wifi-adapter-queues').open = true;
      if (id === 'wifi-role-title') this.$('wifi-roles').open = true;
      if (id === 'radio-table') this.#rememberRadioOrigin(origin.id);
      if (target.id === 'paths-table') {
        this.#closeScannerReview();
        this.#clearReportSelection();
        if (id === 'paths-table' && origin === this.$('go-sources')) this.#reportFilters.showSensorList();
      }
      if (!signalRow && id !== 'radio-table') this.#sourceNav.remember(target, origin);
      const row = signalRow ?? (id === 'radio-table' ? target.querySelector('[data-current-radio]')
        : id === 'sensor-gap' ? preferredReport(target, '[data-signal-gap]')
        : id === 'scanner-signal' ? target.querySelector('[data-scanner-signal]')
        : id === 'scanner-active' ? preferredReport(target, '[data-scan-mode="active"]')
        : id === 'scanner-passive' ? preferredReport(target, '[data-scan-mode="passive"]')
        : id === 'scanner-stopped' ? preferredReport(target, '[data-scanner-stopped]')
        : id === 'scanner-activity' ? preferredReport(target, '[data-scanner-stopped]') ?? preferredReport(target, '[data-scanner-activity]')
        : id === 'scanner-tx' ? preferredReport(target, '[data-scanner-tx]')
        : id === 'scanner-gap' ? preferredReport(target, '[data-scanner-gap]')
        : id === 'scanner-group' ? preferredReport(target, '[data-scanner-group]')
        : id === 'scanner-slots' ? preferredReport(target, '[data-scanner-slots="free"]') ?? preferredReport(target, '[data-scanner-slots]')
        : id === 'wifi-link-detail' ? target.querySelector('[data-link-detail]')
        : id === 'wifi-link-table' ? target.querySelector('[data-link-signal]')
        : id === 'mesh-entry' ? preferredReport(target, '[data-mesh-failed]') ?? preferredReport(target, '[data-mesh-entry]')
        : id === 'mesh-outage' ? this.#meshWarnings.report(origin.value)
        : id === 'mesh-limit' ? preferredReport(target, '[data-mesh-limit]')
        : id === 'mesh-setup' ? preferredReport(target, '[data-mesh-failed]') ??
          (this.$('overview-setup-pages').hidden ? preferredReport(target, '[data-mesh-setup]')
            : target.querySelectorAll('[data-mesh-setup]')[this.#previewPage.setup * SETUP_PAGE_SIZE])
        : mesh && !this.$('overview-mesh-pages').hidden
          ? target.querySelectorAll('[data-current-mesh]')[this.#previewPage.mesh * PREVIEW_SIZE]
        : mesh ? preferredReport(target, '[data-current-mesh]')
        : id === 'paths-table' && preferredReport(target, '[data-current-signal]'));
      if (target.id === 'paths-table' && (row?.hidden || target.hidden)) this.#reportFilters.clear(true);
      if (id === 'mesh-outage' && row) this.#meshWarnings.select(row);
      if (signalRow) {
        if (this.$('measure-signal').contains(origin)) this.#signalOrigin = origin;
        this.#markSignalRow(signalRow);
      }
      (signalRow ?? target).focus();
      if (row) {
        row.scrollIntoView?.({ block: 'center' });
        // A report may be taller than its scroll region. Keep its source below the sticky header.
        const header = target.querySelector('thead')?.offsetHeight ?? 0;
        const top = target.getBoundingClientRect().top + target.clientTop + header;
        const clipped = top - row.getBoundingClientRect().top;
        if (clipped > 0) target.scrollTop -= Math.ceil(clipped);
      }
      if (id === 'mesh-cursor') this.$('mesh-history').scrollIntoView?.({ block: 'center' });
      if (id === 'ble-title' || id === 'wifi-hardware-title' || origin?.id === 'wifi-count-link' ||
          (id === 'coverage-title' && origin?.id === 'go-sources')) {
        target.scrollIntoView?.({ block: 'start', behavior: 'instant' });
      }
    }

    #setupPreview(rows) {
      const list = this.$('setup-preview');
      if (!rows.length && list.hidden) return;
      const shown = this.#previewRows('setup', rows, focusedSetupIndex(list, rows));
      list.hidden = !rows.length;
      list.dataset.notice = rows.some(meshLimit) ? 'Some diagnostics were skipped. Radio reception is unknown.'
        : rows.some(hasEntryError) ? 'No recent signal readings.' : '';
      list.replaceChildren(...shown.map(row => {
        const item = element('li', '');
        const outage = meshOutage(row);
        if (outage) item.dataset.issue = outage.key;
        const controller = controllerSettings(this.#fmt, row);
        const reason = meshServerIssue(row)?.reason ?? meshLimit(row);
        const source = reason || controller.length ? meshServerAlias(row) : '';
        if (source) item.dataset.source = source;
        const name = source && row.family === 'zwave' ? 'Z-Wave JS · ' + source : source || meshNames.get(row.family);
        item.append(element('strong', name));
        if (reason) item.append(element('span', reason));
        const status = partialMesh(row) ? entryProgress(this.#fmt, row)
          : reason ? '' : meshReadings(this.#fmt, row)[0] || pathState.get(row.state);
        const description = setupDescription(this.#fmt, row);
        if (status && (!description || row.state !== 'not_loaded')) item.append(element('span', status));
        for (const setting of zigbeeSettings(this.#fmt, row)) item.append(element('span', setting));
        appendControllerSettings(item, controller);
        item.append(element('small', description || pathGuide(this.#fmt, row)));
        this.#meshWarnings.appendSettings(item, row);
        return item;
      }));
      this.#meshWarnings.syncSettings(list);
    }

    #showStatus() {
      if (!this.#summaryStatus) return;
      const { power, activity } = this.#summaryStatus;
      const [title, detail, tone] = power ?? this.#pageStatus(activity);
      this.#text('signal-status', title);
      this.#text('signal-detail', detail);
      this.$('strip').dataset.tone = tone;
    }

    #pageStatus(activity) {
      if (!this.$('page-events').hidden) {
        return ['No recent power readings', this.#data.recent_rises?.length
          ? 'You can still review past events. New alerts need live readings.'
          : '', 'quiet'];
      }
      if (!this.$('page-surveys').hidden) {
        const fresh = this.#data.sweep_sources?.filter(row => row.state === 'fresh') ?? [];
        const selected = this.#sweepSource;
        const count = fresh.length;
        if (count) {
          const waiting = selected && !fresh.some(row => row.id === selected);
          const title = waiting && count === 1 ? 'Survey available from ' + fresh[0].id
            : count === 1 ? '1 receiver has a recent survey'
            : this.#fmt.num(count) + ' receivers have recent surveys';
          const detail = !selected ? 'Following the newest survey from any receiver.'
            : waiting ? 'Still following ' + selected + '.'
            : 'Following ' + selected + ' only.';
          return [title, detail, 'quiet'];
        }
        return this.#data.sweep ? surveyStatus
          : ['No recent survey', 'Surveys show recorded power across a range of frequencies.', 'quiet'];
      }
      if (!this.$('page-spectrum').hidden) {
        return ['No recent power readings', 'Live readings need a receiver that measures power across frequencies.', 'quiet'];
      }
      return activity;
    }

    #meshPreview(rows) {
      const shown = this.#previewRows('mesh', rows);
      const preview = this.$('mesh-preview');
      const zigbeeTerms = new Set();
      const matterTerms = new Set();
      preview.hidden = !shown.length;
      preview.replaceChildren(...shown.map(row => {
        const item = element('li', '');
        item.append(element('strong', meshNames.get(row.family)));
        if (row.source) item.append(element('small', row.source));
        if (row.family === 'zwave') {
          appendControllerReport(item, this.#fmt, row);
        } else {
          appendMeshReadings(item, this.#fmt, meshMeasurements(this.#fmt, row), row.family === 'zigbee' ? zigbeeTerms : matterTerms);
          const roles = zigbeeRoles(this.#fmt, row);
          if (roles) {
            zigbeeTerms.add('roles');
            const { heading, groups, total } = roles;
            const bars = element('ul', '');
            bars.className = 'bar-list';
            bars.setAttribute('aria-label', heading);
            for (const [label, count] of groups) {
              const bar = meterRow(label, count, total, this.#fmt.num(count));
              bar.querySelector('meter').setAttribute('aria-valuetext', this.#fmt.num(count) + ' of ' + this.#fmt.num(total));
              bars.append(bar);
            }
            item.append(element('small', heading), bars);
          }
          const settings = zigbeeSettings(this.#fmt, row);
          if (settings.length) {
            if (boundedInt(row.tx_power_dbm, -10, 20)) zigbeeTerms.add('power');
            item.append(element('small', 'Coordinator settings'),
              ...settings.map(setting => element('span', setting)));
          }
        }
        const context = meshCoverage(this.#fmt, row);
        if (context) item.append(element('small', context));
        this.#meshWarnings.appendSettings(item, row);
        return item;
      }));
      zigbeeGuide(this.$('zigbee-guide'), zigbeeTerms);
      matterGuide(this.$('matter-guide'), matterTerms);
      this.#meshWarnings.syncSettings(preview);
    }

    #placeMeasurements(singleSignal) {
      // Keep the same button and return destination when the number of
      // sources changes. A poll must never collapse a focused action.
      const sheet = this.$('measurement-sheet');
      const parent = this.$(singleSignal ? 'sensor-guide' : 'source-roster');
      if (sheet.parentElement === parent) return;
      const active = this.shadowRoot.activeElement;
      const restore = sheet.contains(active);
      if (restore && singleSignal) parent.open = true;
      const heading = sheet.querySelector('h2');
      if (singleSignal) heading.setAttribute('aria-level', '4');
      else heading.removeAttribute('aria-level');
      parent.append(sheet);
      if (restore) active.focus({ preventScroll: true });
    }

    #overview(data, online, model, focused) {
      const { primary, adapters } = model.observers;
      this.#wifiPreview(primary, model.inventory.all);
      this.#noisePreview();
      const { wifi, paths, mesh, setup, wifiCount, bleCount, hasPower, sensors } = model;
      // Check focused warnings before the setup preview replaces its links.
      const status = meshStatus(this.#fmt, online && paths ? paths : [], online ? mesh.length : 0);
      this.#meshWarnings.update(status.outages);
      // A single sensor already opens its own report from the chart.
      // Keep the measurements list when there is anything else to compare.
      const hasActivityChart = sensors.length <= 1 && data.trends.some(hasActivity);
      const singleSignal = online && sensors.length === 1 && !model.signalGaps &&
        !hasActivityChart && !wifi.length && !Number.isFinite(bleCount) &&
        !model.radio.length && !mesh.length && !setup.length &&
        !Object.entries(model.measurements).some(([key, source]) => key !== 'signal' && source);
      this.#coverageLinks(model, online);
      this.#compareSurveys(online ? surveyComparison(model.observers) : []);
      const hasSurvey = model.surveySource || model.observers.radioSource;
      const missingSelection = model.selectedGaps.some(row => row.state === 'waiting' && row.waiting_reason === 'missing');
      this.#sensorPreview(sensors, model.comparisons, data.at, missingSelection);
      const hasChart = sensors.length || hasActivityChart;
      this.#radio(model.reports, model.radio, !hasChart);
      const shown = hasChart || model.radio.length ? [] : mesh;
      this.#setupPreview(hasChart || model.radio.length || shown.length ? [] : setup);
      this.#meshPreview(shown);
      if (online) {
        const power = signalSummary(this.#fmt, data, model);
        this.#summaryStatus = { power, activity: power ? null : activitySummary(this.#fmt, data, model, status.outages) };
        this.#showStatus();
      } else {
        this.#summaryStatus = undefined;
        this.$('strip').dataset.tone = 'quiet';
      }
      const [label, target] = wifi.length || hasSurvey ? ['View Wi-Fi', 'wifi-title']
        : bleCount > 0 ? ['View Bluetooth', 'ble-title']
        : sensors.length ? ['View signal sensors', 'paths-table']
        : model.linkSignal ? [model.linkSignal.relay ? 'View relay signal' : 'View link signal', 'wifi-link-table']
        : model.station.detail ? ['View Wi-Fi link', 'wifi-link-detail']
        : model.radio.length ? ['View radio details', 'radio-table']
        : mesh.length && status.outages.size === 1 ? ['View issue', 'mesh-outage']
        : mesh.length ? ['View diagnostics', 'mesh-report']
        : setup.length ? ['Check setup', 'mesh-setup']
        : bleCount === 0 || model.scanners.noneScanning ? ['View Bluetooth', 'ble-title']
        : model.observers.settingsSource || model.observers.queueSource ? ['View Wi-Fi', 'wifi-title']
        : model.signalGaps ? ['Check signal sensors', 'sensor-gap']
        : model.inventory.primary === 'queues' ? ['View adapter queues', 'wifi-adapter-queue-title']
        : model.inventory.primary === 'radios' ? ['View Wi-Fi radios', 'wifi-hardware-title']
        : model.inventory.primary === 'antennas' ? ['View antennas', 'wifi-hardware-title']
        : model.inventory.primary === 'roles' ? ['View Wi-Fi roles', 'wifi-role-title']
        : model.inventory.primary === 'bands' ? ['View Wi-Fi bands', 'wifi-hardware-title']
        : model.options.labels.size ? ['View source details', 'coverage-title']
        : ['View data sources', 'coverage-title'];
      const previewLink = target === 'wifi-link-detail' ? model.station.detail
        : target === 'wifi-link-table' ? model.linkSignal : null;
      this.#linkPreview(online && !hasChart && !model.radio.length && !shown.length && !setup.length ? previewLink : null);
      const help = online && overviewGuide(data, model, hasChart, target);
      const guide = help === 'disabled';
      const adapterHelp = help === 'adapters';
      const observer = target === 'wifi-title' ? primary : null;
      // The warning button survives a refresh only while the same source,
      // symptom and revision are present. Retire its shortcut with it.
      const identity = target === 'mesh-outage' ? this.$('mesh-outages').firstElementChild
        : observer ? wifiInterfaceKey(observer) : previewLink ? linkKey(previewLink)
        : target === 'radio-table' ? model.radio[0].key : undefined;
      this.#sourceNav.setOverviewAction(adapterHelp ? 'Source status' : label, target, observer?.key, identity, focused);
      const cache = model.localWifi;
      this.$('page-overview').toggleAttribute('data-local-setup', guide);
      this.$('page-overview').toggleAttribute('data-adapter-help', adapterHelp);
      this.$('page-overview').toggleAttribute('data-single-signal', singleSignal);
      this.$('activity-sheet').hidden = adapterHelp;
      // A list of missing live measurements can appear to contradict the
      // saved signal strengths beside it. Keep every usable shortcut.
      this.$('measurement-sheet').hidden = Boolean(help) || (shown.length > 0 && this.$('measurements').hidden);
      this.#placeMeasurements(singleSignal);
      this.#text('roster-title', guide ? 'What you can monitor' : adapterHelp ? 'Check your sources' : 'Sources');
      this.#text('roster-wifi', guide ? localSourceNames.wifi : 'Wi-Fi');
      this.#text('roster-ble', guide ? localSourceNames.ble : 'Bluetooth');
      this.#text('roster-sensor', guide ? localSourceNames.sensor : 'Signal sensors');
      this.#text('roster-mesh', guide ? localSourceNames.mesh : 'Mesh networks');
      const wifiMessage = adapterHelp ? 'Check that Wi-Fi is on and your adapter is connected.'
        : wifi.length ? wifiResultCount(this.#fmt, wifiCount)
        : model.observers.radioSource ? 'Whole-radio timing available'
        : model.surveySource?.channelBusy?.length ? 'Busy time by channel'
        : model.surveySource?.airtimeChannels ? 'Airtime by channel'
        : model.surveySource?.noiseChannels ? 'Noise by channel'
        : model.surveySource?.busyChannels ? 'Waiting for busy time'
        : hasSurvey ? 'Operating channel only'
        : model.linkSignal ? (model.linkSignal.relay ? 'Relayed link signal' : 'Local link signal')
        : model.station.detail ? (model.station.detail.relay ? 'Link reported by a relay' : 'Local link reported')
        : model.observers.settingsSource ? (model.observers.settingsSource.settings.power ? 'Transmit power setting' : 'Channel settings available')
        : model.observers.queueSource ? 'Transmit queue available'
        : cache === 'no_recent' ? 'No recent saved results'
        : cache === 'waiting' ? 'Waiting for first check'
        : cache === 'disabled' ? 'Local monitoring is off'
        : Object.hasOwn(stateNames, cache) ? stateName(cache)
        : !cache && mesh.some(row => row.family === 'matter_wifi') ? 'No saved Wi-Fi results' : 'Not reporting';
      const rebuilding = rebuildingBluetooth(data.ble);
      const bleMessage = adapterHelp && data.ble.state === 'not_setup' ? 'In Devices & services, add the Bluetooth integration.'
        : adapterHelp ? 'No scanner found. Check your Bluetooth adapter or proxy.'
        : Number.isFinite(bleCount)
        ? addressCount(this.#fmt, bleCount) + (rebuilding ? ' seen since reset' : ' seen in the last minute')
        : rebuilding ? 'Waiting for new reports after reset' : data.ble.state === 'disabled' ? 'Monitoring is off' : stateName(data.ble.state);
      const omitted = online ? model.observers.omitted : 0;
      // Only a fully reconciled count can take the reader to a particular interface.
      const single = online && !omitted && wifi.length === 1 && model.contributions.length === 1;
      const channelSource = this.#wifiTarget('wifi-count-link', single ? model.contributions : [], item => item.identity);
      this.#sourceCount('wifi', guide ? 'See saved results and link quality from Linux adapters without starting a scan.' : online ? wifiMessage : 'Unavailable',
        channelSource && 'View channels for ' + channelSource.label);
      this.#showWifiLimits(omitted ? model : null);
      this.#wifiCounts(online ? model.contributions : []);
      const secondary = online ? adapters.filter(item => item !== observer) : [];
      const showPower = model.observers.settingsSource?.settings.power;
      const tx = this.#wifiTarget('wifi-tx-link', online
        ? adapters.filter(item => showPower ? item.settings?.power : item.settings?.channels) : [],
        item => JSON.stringify([wifiInterfaceKey(item), showPower ? 'power' : 'channels']));
      const action = tx?.settings.power ? 'View power setting for ' : 'View channel settings for ';
      this.#text('wifi-tx-link', tx ? action + tx.label : '');
      const otherQueue = this.#wifiTarget('wifi-queue-link', secondary.filter(item => item.queue));
      this.#text('wifi-queue-link', otherQueue ? 'View transmit queue for ' + otherQueue.label : '');
      const otherRadio = this.#wifiTarget('wifi-radio-link', secondary.filter(item => item.radioTiming));
      this.#text('wifi-radio-link', otherRadio ? 'View radio timing for ' + otherRadio.label : '');
      const detail = online && model.station.detail && model.station.detail !== previewLink
        ? linkKey(model.station.detail) : undefined;
      this.#wifiShortcut('wifi-detail-link', detail);
      this.#text('wifi-detail-link', detail ? 'View link for ' + linkLabel(detail) : '');
      const otherChannel = this.#wifiTarget('wifi-airtime-link', secondary.filter(item => item.airtime), wifiSurveyKey);
      const airtimeLink = this.$('wifi-airtime-link');
      const airtimeLabel = otherChannel
        ? (otherChannel.airtimeChannels ? 'View airtime by channel'
          : 'View airtime at ' + this.#fmt.fine(otherChannel.airtimeFrequency) + ' MHz') : '';
      this.#text('wifi-airtime-link', airtimeLabel);
      if (otherChannel) airtimeLink.setAttribute('aria-label', airtimeLabel + ', ' + otherChannel.label);
      else airtimeLink.removeAttribute('aria-label');
      const missing = online ? model.observers.unavailableCaches : [];
      const firstMissing = this.#wifiTarget('wifi-cache-link', missing);
      const duplicateName = firstMissing && adapters.some(item => item !== firstMissing && item.name === firstMissing.name);
      this.#text('wifi-cache-link', missing.length > 1
        ? 'Check missing results (' + this.#fmt.num(missing.length) + ' interfaces)'
        : firstMissing ? 'Check missing results for ' + (duplicateName ? firstMissing.label : firstMissing.name) : '');
      const stale = online ? model.observers.staleSources : [];
      const staleCount = stale.length;
      this.#wifiTarget('wifi-stale-link', stale);
      this.#text('wifi-stale-link', staleCount ? 'Check ' + this.#fmt.num(staleCount) + (staleCount === 1 ? ' stale source' : ' stale sources') : '');
      const scanners = online ? model.scanners : {};
      const showCount = online && Number.isFinite(bleCount);
      this.#sourceCount('ble', guide ? 'Count addresses seen in the last minute. One device can use several.' : online ? bleMessage : 'Unavailable',
        showCount && 'View Bluetooth readings');
      const { unmatched } = scanners;
      const redundant = unmatched && !scanners.group && (unmatched.all || scanners.incomplete);
      this.#text('ble-selection', redundant ? '' : scanners.selection || '');
      this.#text('ble-unmatched-summary', unmatched?.summary || '');
      this.$('ble-unmatched').hidden = !unmatched;
      this.#text('ble-unmatched-count', unmatched?.value || '');
      this.#text('ble-unmatched-note', unmatched?.note || '');
      this.#text('ble-stopped', scanners.stopped || '');
      const group = scanners.group;
      this.$('ble-group-link').hidden = !group;
      this.$('ble-group').hidden = !group;
      this.#text('ble-group', group?.note || '');
      this.#text('ble-group-link', group?.partial ? 'View scanner details' : 'View this group');
      this.$('ble-tx-link').hidden = !scanners.tx;
      this.$('ble-reporting').hidden = scanners.incomplete ? !scanners.hasActivity && !scanners.slots
        : !scanners.activityCoverage && !scanners.slotCoverage;
      this.#text('ble-reporting', group ? 'Reporting in this group'
        : scanners.incomplete ? 'Available scanner reports' : 'Scanners reporting');
      this.#scannerCoverage('ble-reported-link', 'Activity', scanners.activityCoverage, group,
        scanners.hasActivity ? 'View scan activity' : '');
      this.#scannerCoverage('ble-slots-link', 'Connection slots', scanners.slotCoverage, group,
        scanners.slots ? 'View connection slots' : '');
      this.$('scanner-summary').hidden = !scanners.activity && !scanners.connections;
      this.#scanActivity(scanners.activity);
      const connections = this.$('ble-connections');
      connections.hidden = !scanners.connections;
      connections.replaceChildren();
      if (scanners.connections) {
        connections.append(element('dt', 'Connection support'), element('dd', scanners.connections.value));
        if (scanners.connections.note) connections.append(element('dd', scanners.connections.note));
      }
      const tracked = sensors.length + model.signalGaps;
      const selected = model.selectedGaps.length > 0 || sensors.some(selectedSensor);
      const disabled = online && !tracked && paths?.some(disabledSignal);
      const sensorsOff = online && model.options.sensorsOff;
      const sensorSummary = sensorsOff ? 'Monitoring is off' : disabled ? 'Disabled sensor found' : selected || model.signalGaps
        ? this.#fmt.num(sensors.length) + ' of ' + this.#fmt.num(tracked) + ' reporting'
        : tracked ? this.#fmt.num(tracked) + (tracked === 1 ? ' recent report' : ' recent reports') : '';
      this.#sourceCount('sensor', guide ? 'Track up to ' + this.#fmt.num(MAX_SIGNAL_SENSORS) + ' sensors in dBm or dB.' : sensorSummary,
        online && tracked && 'View all signal sensor reports');
      this.$('sensor-limit').hidden = !disabled && !selected && tracked !== MAX_SIGNAL_SENSORS;
      this.#text('sensor-limit', disabled ? 'Filter by Disabled in Entities.' : missingSelection ? 'Missing sensors keep their numbers.'
        : selected ? 'Numbers match your list in settings.' : tracked === MAX_SIGNAL_SENSORS
        ? 'Up to ' + this.#fmt.num(MAX_SIGNAL_SENSORS) + ' sensors are tracked at a time.' : '');
      this.#text('sensor-settings', selected ? 'Review sensor list' : 'Choose sensors');
      this.#text('mesh-entry-link', status.failed ? 'Check integration errors' : 'Check inactive integrations');
      const sensorSettings = selected || tracked === MAX_SIGNAL_SENSORS;
      const sourceSettings = online && (sensorsOff || model.options.meshOff) &&
        !sensorSettings && cache !== 'disabled' && data.ble.state !== 'disabled';
      for (const [id, visible] of [
        ['sensor-gap-link', model.signalGaps && target !== 'sensor-gap'],
        ['sensor-settings', sensorSettings],
        ['source-settings', sourceSettings],
        ['sensor-disabled-link', disabled],
        ['overview-wifi-settings', online && cache === 'disabled'],
        ['ble-activity-link', Boolean(scanners.stopped)],
        ['wifi-cache-link', missing.length > 0],
        ['wifi-stale-link', staleCount > 0],
        ['wifi-tx-link', Boolean(tx)],
        ['wifi-airtime-link', Boolean(otherChannel)],
        ['wifi-radio-link', Boolean(otherRadio)],
        ['wifi-queue-link', Boolean(otherQueue)],
        ['wifi-detail-link', Boolean(detail)],
        ['mesh-history-link', !this.$('mesh-history').hidden],
        ['mesh-entry-link', status.pending],
        ['mesh-limit-link', status.limited],
      ]) {
        const link = this.$(id);
        if (!visible && this.shadowRoot.activeElement === link) this.$('go-sources').focus({ preventScroll: true });
        link.hidden = !visible;
      }
      const sensorRow = this.$('overview-sensor-row');
      sensorRow.hidden = !tracked && !disabled && !sensorsOff;
      // Move only the inactive row. The focused Bluetooth link stays mounted.
      const beforeSensors = adapterHelp && sensorsOff ? this.$('roster-ble').closest('div') : this.$('overview-radio-row');
      if (sensorRow.previousElementSibling !== beforeSensors) beforeSensors.after(sensorRow);
      const meshSummary = this.#hass?.user && !this.#evidenceViewer ? 'Administrator access required'
        : !online || !paths ? 'Unavailable' : model.options.meshSummary || status.message;
      this.#sourceCount('mesh', guide ? 'Check Zigbee, Z-Wave, Thread and Matter reports.' : status.reports || meshSummary,
        status.reports && 'View mesh reports', status.message);
      const showGaps = online && !hasChart && target === 'sensor-gap' && model.selectedGaps.length > 0;
      this.#sensorOutages(showGaps ? model.selectedGaps : []);
      const [activityTitle, activityDetail, offerSettings] = guide
        ? ['Set up monitoring', 'On the next page, select Configure (the gear icon) and turn on the sources you want.', true]
        : showGaps ? ['Signal strength', 'Choose a sensor to see what to check.']
        : activityMessage(online, model, data.ble, cache);
      // Keep one settings link. When a chart or another preview fills the
      // activity area, the same action stays accessible in Sources.
      const inline = offerSettings && !hasChart && !shown.length && !setup.length && !model.radio.length;
      const link = this.$('overview-wifi-settings');
      const place = inline ? this.$('trend-empty') : this.$('overview-wifi').parentElement;
      if (link.parentElement !== place) {
        const focused = this.shadowRoot.activeElement === link;
        place.append(link);
        if (focused) this.$('go-sources').focus({ preventScroll: true });
      }
      this.#text('trend-empty-title', activityTitle);
      this.#text('trend-empty-detail', this.$('link-preview').hidden ? activityDetail
        : 'Activity appears when saved Wi-Fi results or Bluetooth counts arrive.');
      this.$('go-spectrum').dataset.live = String(hasPower);
      this.#powerCoverage(online ? model.receivers : [], data.at);
      const multiple = online && model.receivers.length > 1;
      const pending = pendingReceiver(model.receivers);
      this.#text('next-step-title', multiple || pending ? 'Receiver coverage' : hasPower ? 'Live power'
        : data.feed_enabled ? 'Waiting for receiver data' : guide ? 'Sample spectrum' : 'Spectrum receiver');
      this.#text('next-step-detail', !online ? 'Receiver status is unknown.'
        : multiple && hasPower ? 'Select a receiver. Each range runs from the first to the last frequency measured.'
        : hasPower ? 'View power by frequency. The sender runs on the device connected to your receiver.'
        : pending ? receiverAdvice(pending)
        : data.receiver_health?.state === 'disabled' ? 'Reports are paused. Your sender may still be running.'
        : data.power_sources.some(row => row.state === 'stale') ? 'The last reading is out of date. Check that the sender is running on the device connected to your receiver.'
        : data.feed_enabled ? 'Check the Home Assistant address and access key on your sender.'
        : guide ? 'Open Spectrum and select “Show sample” to try the chart. Live readings need a separate spectrum receiver.'
        : 'Live readings need a separate spectrum receiver. A sample chart is available.');
    }

    #sensorOutages(rows) {
      const list = this.$('sensor-outages');
      if (!rows.length && list.hidden) return;
      list.toggleAttribute('hidden', !rows.length);
      const existing = sensorItems(list);
      const items = rows.map(row => {
        let pair = existing.get(row.source);
        if (!pair) {
          pair = element('div', '');
          const name = element('dt', '');
          name.append(sensorButton(row.source));
          pair.append(name, element('dd', ''));
        }
        const { status } = sensorGapDetail(row);
        if (pair.lastElementChild.textContent !== status) {
          pair.lastElementChild.textContent = status;
          pair.querySelector('button').setAttribute('aria-label', row.source + ', ' + status + '. Open report');
        }
        return pair;
      });
      orderRows(list, items);
    }

    #sensorTarget(alias) {
      const list = this.$(this.$('sensor-outages').hidden ? 'sensor-readings' : 'sensor-outages');
      const button = Array.from(list.querySelectorAll('button'))
        .find(item => item.dataset.sensor === alias);
      if (button?.closest('li')?.hidden) this.#showSensors(true);
      return button ?? this.$('go-sources');
    }

    #sensorPreview(rows, comparisons, now, missingSelection) {
      // Only dBm has a common reference. Include hidden bars so expanding
      // the list never changes the scale of the visible bars.
      const levels = [];
      for (const row of rows) {
        if (isDbSensor(row)) continue;
        levels.push(row.signal_dbm);
        if (comparisons.has(row)) levels.push(comparisons.get(row).level);
      }
      const low = Math.min(-100, Math.floor(Math.min(...levels) / 10) * 10);
      const high = Math.max(0, Math.ceil(Math.max(...levels) / 10) * 10);
      this.$('sensor-preview').hidden = !rows.length;
      this.#text('sensor-names', missingSelection ? 'Numbers skip missing sensors until you change your list.' : rows.some(selectedSensor)
        ? 'Numbers follow the order in your Signal sensors list.' : 'Temporary numbers keep your sensor names private.');
      if (!rows.length) this.$('sensor-guide').open = false;
      const scale = 'Bars show ' + this.#fmt.num(low) + ' to ' + this.#fmt.num(high) + ' dBm.';
      this.#text('sensor-scale', levels.length ? scale : '');
      this.#text('sensor-relative', rows.some(isDbSensor) ? relativeGuide : '');
      const list = this.$('sensor-readings');
      const existing = sensorItems(list);
      const items = rows.map(row => {
        let mark = existing.get(row.source);
        if (!mark || mark.hasAttribute('data-relative') !== isDbSensor(row)) mark = sensorMark(row);
        updateSensorMark(mark, row, comparisons, now, this.#fmt, low, high);
        return mark;
      });
      orderRows(list, items);
      this.#showSensors(this.$('sensor-toggle').getAttribute('aria-expanded') === 'true');
    }

    #showSensors(expanded) {
      const toggle = this.$('sensor-toggle');
      const items = this.$('sensor-readings').children;
      const preview = 3;
      toggle.hidden = items.length <= preview;
      const open = expanded && !toggle.hidden;
      toggle.setAttribute('aria-expanded', String(open));
      this.#text('sensor-toggle', open ? 'Show fewer sensors' : 'Show all ' + this.#fmt.num(items.length) + ' sensors');
      // A previously hidden row can move into the first three after a refresh.
      for (let i = 0; i < items.length; i++) items[i].toggleAttribute('hidden', !open && i >= preview);
      const previous = this.$('sensor-readings').querySelector('li:not([hidden]) .sensor-prior');
      this.$('sensor-note').hidden = !this.$('sensor-readings').querySelector('li:not([hidden]) meter');
      this.$('sensor-relative').hidden = !this.$('sensor-readings').querySelector('li[data-relative]:not([hidden])');
      this.#text('sensor-key', previous ? 'Previous report' : '');
    }

    #offerWifiChannels({ adapters, primary }, rowCount) {
      // Keep the named destination across reordering. Never change the
      // action under keyboard focus when that destination goes away.
      let target;
      if (!rowCount && primary?.top.length) {
        const key = this.$('wifi-alternative').value;
        const previous = adapters.find(item => item.key === key);
        target = previous?.top.length ? previous : primary;
      }
      const button = this.#wifiAction('wifi-alternative', target && wifiChannelKey(target),
        'wifi-title', link => this.#inspectWifi(link.value));
      button.hidden = !target;
      button.value = target?.key ?? '';
      this.#text('wifi-alternative', target ? 'View channels from ' + target.label : '');
    }

    #wifiQueue(observed) {
      const queue = observed?.queue;
      this.$('wifi-queue').hidden = !queue;
      const body = this.$('wifi-queue-readings');
      const more = this.$('wifi-queue-more');
      const key = queue ? wifiInterfaceKey(observed) : '';
      if (key !== more.dataset.source || !queue?.extra.length) more.open = false;
      more.dataset.source = key;
      more.hidden = !queue?.extra.length;
      const rows = readings => readings.map(([label, value]) => queueRow(label, this.#fmt.num(value)));
      const group = (title, readings) => {
        body.append(element('h4', title));
        if (!readings.length) return;
        const list = element('dl', '');
        list.append(...rows(readings));
        body.append(list);
      };
      body.replaceChildren();
      if (queue?.waiting.length) group('At last check', queue.waiting);
      if (queue?.elapsed) group('Between checks · ' + wifiDuration(this.#fmt, queue.elapsed), queue.changes);
      this.$('wifi-queue-extra').replaceChildren(...rows(queue?.extra ?? []));
      this.#text('wifi-queue-hint', queue?.hint ?? '');
      this.$('wifi-queue-hint').hidden = !queue?.hint;
      this.$('wifi-queue-note').hidden = !queue?.changes.length;
      this.#text('wifi-queue-note', queue?.changes.length ? 'Leaving the queue doesn’t guarantee delivery.' : '');
    }

    #wifiAirtime(observed, partial) {
      const select = this.$('wifi-airtime-frequency');
      const picker = this.#airtime.reconcile(this.#fmt, observed, partial);
      const focused = this.shadowRoot.activeElement === select;
      this.$('wifi-airtime-control').hidden = !picker;
      this.#text('wifi-airtime-label', picker ? 'Frequency' : '');
      this.#select(select, picker?.options ?? [], this.#airtime.value);
      if (!picker) {
        this.#wifiTiming('wifi-airtime', observed?.airtime, observed?.airtimeFrequency);
        if (focused) this.$(observed?.airtime ? 'wifi-airtime-title' : 'wifi-title').focus();
        return;
      }
      const { current, frequency } = picker;
      if (!current) select.options[0].disabled = true;
      const chart = current?.reading && timingChart(this.#fmt, current.reading);
      this.$('wifi-airtime').hidden = false;
      this.#text('wifi-airtime-title', 'Airtime by channel');
      this.#text('wifi-airtime-note', chart?.note ?? (current
        ? 'No airtime reading for ' + current.label + '.'
        : this.#fmt.fine(frequency) + ' MHz is no longer in this report. Choose another frequency or wait for it to return.'));
      renderTiming(this.$('wifi-airtime-bars'), chart?.marks);
    }

    #wifiTiming(id, reading, frequency) {
      const chart = reading && timingChart(this.#fmt, reading, frequency);
      this.$(id).hidden = !chart;
      this.#text(id + '-title', chart?.title ?? '');
      const shared = reading?.elapsed ? ' Several interfaces can share this radio.' : '';
      this.#text(id + '-note', chart ? chart.note + shared : '');
      renderTiming(this.$(id + '-bars'), chart?.marks);
    }

    #wifiLimits(observed, bands) {
      if (!this.#wifiReport.local.linked.has(observed)) return {};
      const { wifi_hardware, at } = this.#data;
      const survey = observed.surveyReading ? [observed.surveyReading.frequency_mhz] : observed.surveyFrequencies;
      if (survey) return { survey: channelPowerLimits(wifi_hardware, observed, at, bands, survey) };
      // Never reinterpret an invalid survey as an empty one.
      if (!Array.isArray(observed.survey) || observed.survey.length || hasChannelGroup(observed)) return {};
      return { settings: channelPowerLimits(wifi_hardware, observed, at, bands, observed.settings?.controls) };
    }

    #wifiSettings(observed, limits) {
      const settings = observed?.settings;
      this.$('wifi-tx').hidden = !settings;
      this.#text('wifi-tx-title', settings?.channels
        ? settings.power ? 'Channel and power settings' : 'Wi-Fi channel settings'
        : settings?.power ? 'Transmit power setting' : 'Wi-Fi links');
      this.$('wifi-links-missing').replaceChildren(...(settings?.missing
        ? [element('strong', settings.missing), element('br', ''), element('span', 'No settings reported')]
        : []));
      this.$('wifi-links-missing').hidden = !settings?.missing;
      this.$('wifi-tx-levels').hidden = !settings?.rows.length;
      const notes = [];
      if (limits) {
        notes.push('Adapter ' + observed.local_phy + ' · ' + age(this.#data.wifi_hardware.checked_at, this.#data.at, 'Checked') + '.',
          'Limits apply at the control frequency. Actual output can vary.');
      } else if (settings?.power) notes.push('The driver can report this setting even when the radio is idle. Actual output can vary.');
      if (settings?.channels && observed.backend === 'iw') notes.push('iw shows whole MHz only.');
      this.#text('wifi-tx-note', notes.join(' '));
      this.$('wifi-tx-note').hidden = !notes.length;
      this.$('wifi-tx-levels').replaceChildren(...(settings?.rows ?? []).map(({ label, setting, frequency, lines, segments }) => {
        const row = element('div', '');
        const title = limits ? label : [label, setting].filter(Boolean).join(' · ');
        if (title) row.append(element('strong', title));
        for (const [name, value] of lines) {
          const line = element('span', name ? name + ' ' : value);
          if (name) {
            line.className = 'setting';
            line.append(element('bdi', value));
          }
          row.append(line);
        }
        if (segments) {
          const strip = element('div', '');
          strip.className = 'channel-segments';
          strip.setAttribute('aria-hidden', 'true');
          for (const disabled of segments.disabled) {
            const segment = element('i', '');
            if (disabled) segment.className = 'disabled';
            strip.append(segment);
          }
          row.append(strip, element('span', segments.label));
        }
        if (limits) {
          const list = element('dl', '');
          if (setting) list.append(driverMetric('Transmit setting', setting));
          const match = limits.centers.find(([khz]) => khz === Math.round(frequency * 1000));
          if (match) list.append(...powerLimitRows(this.#fmt, match, ' limit'));
          if (list.childElementCount) row.append(list);
        }
        return row;
      }));
    }

    #wifiSurvey(observed, limits) {
      const survey = observed?.surveyReading;
      const busy = observed?.measuredBusy;
      const noise = survey && observed.noiseLabel;
      const channels = observed?.noiseChannels;
      const intervals = observed?.busyChannels;
      const issue = observed?.surveyMessage ?? '';
      this.$('wifi-channel-busy').hidden = !intervals;
      this.#text('wifi-channel-busy-title', intervals ? 'Busy time by channel' : '');
      this.$('wifi-channel-busy-values').replaceChildren(...(intervals ?? []).map(item => {
        const row = item.reading ? busyMeter(item) : element('li', '');
        if (!item.reading) row.append(element('span', item.label));
        const note = element('small', item.reading?.interval ?? item.issue);
        note.className = 'muted';
        row.append(note);
        return row;
      }));
      this.$('wifi-frequency').hidden = !survey && !channels;
      this.#text('wifi-frequency', channels ? 'Noise by channel'
        : survey ? 'Operating channel ' + this.#fmt.fine(survey.frequency_mhz) + ' MHz' : '');
      const group = this.$('wifi-channel-noise');
      group.hidden = !channels;
      group.replaceChildren();
      if (channels) {
        const { list, field } = measurementList('channel-noise');
        for (const [frequency, level] of channels) field(frequency, level);
        group.append(list);
        if (!intervals) {
          const note = element('p', 'The driver didn’t report busy time for these channels.');
          note.className = 'muted subtle';
          group.append(note);
        }
      }
      this.$('wifi-busy-viz').hidden = !busy;
      const meter = this.$('wifi-busy-meter');
      meter.value = busy?.rate ?? 0;
      if (busy) meter.setAttribute('aria-valuetext', busy.detail);
      else meter.removeAttribute('aria-valuetext');
      this.#text('wifi-busy-label', busy ? 'Busy time' : '');
      this.#text('wifi-busy-value', busy?.label ?? '');
      const interval = busy ? busy.interval : survey ? busyIssues.get(survey.busy_issue) ?? 'No busy time reported.' : '';
      this.$('wifi-interval').hidden = !interval;
      this.#text('wifi-interval', interval);
      this.$('wifi-noise').hidden = !noise;
      this.#text('wifi-noise-label', noise ? 'Noise floor' : '');
      this.#text('wifi-noise-value', noise ?? '');
      const hardware = this.#data?.wifi_hardware;
      const now = this.#data?.at;
      const multiple = limits?.centers.length > 1;
      this.$('wifi-survey').hidden = !survey && !issue && !channels && !intervals && !limits;
      this.$('wifi-survey-limits').hidden = !limits;
      const title = limits ? 'Adapter ' + observed.local_phy + ' power limits' : '';
      this.#text('wifi-survey-limits-title', title);
      const values = this.$('wifi-survey-limits-values');
      values.hidden = !limits || multiple;
      values.replaceChildren(...(values.hidden ? [] : powerLimitRows(this.#fmt, limits.centers[0])));
      const table = this.$('wifi-survey-limits-table');
      table.hidden = !multiple;
      table.replaceChildren();
      if (multiple) {
        const { headings, populate } = powerTable(this.#fmt, limits);
        table.append(frequencyTable(title, headings, populate));
      }
      this.#text('wifi-survey-limits-note', limits
        ? age(hardware.checked_at, now, 'Checked') + '. Actual output can vary.' : '');
      this.$('wifi-survey-issue').hidden = !issue;
      this.#text('wifi-survey-issue', issue);
    }

    #wifiRadioShortcut(observed, {ids, units}) {
      const {candidates, linked: matches} = this.#wifiReport.local;
      const phy = observed?.local_phy;
      const linked = matches.has(observed);
      let note = '';
      if (!linked && ids.size && candidates.includes(observed)) {
        if (observed.inventory_issue === 'unknown_phy') {
          note = 'Home Assistant couldn’t read the adapter number for this interface.';
        } else if (observed.inventory_issue === 'incomplete_identity') {
          note = 'The interface list didn’t include both IDs needed to confirm the adapter.';
        } else if (observed.inventory_issue === 'missing_wdev') {
          note = 'Linux didn’t report a device ID, so Home Assistant can’t match this interface to an adapter.';
        } else if (observed.inventory_matched === true && !ids.has(String(phy))) {
          note = 'This update has no details for Adapter ' + phy + '.';
        } else if (observed.inventory_matched !== undefined) {
          note = 'Home Assistant hasn’t confirmed which adapter this interface uses.';
        }
      }
      this.$('wifi-match-note').hidden = !note;
      this.#text('wifi-match-note', note);
      const permission = linked ? allowedRadios(observed, units) : '';
      this.$('wifi-allowed').hidden = !permission;
      this.#text('wifi-allowed', permission ? permission + '. This setting doesn’t show which radio is in use.' : '');
      const identity = linked ? wifiInterfaceKey(observed) : undefined;
      const button = this.#wifiAction('wifi-view-phy', identity, 'wifi-title', link => {
        this.#bandChoice = undefined;
        this.#wifiBand = this.#removedPhy = '';
        this.#wifiPhy = link.dataset.phy;
        this.#wifiBands();
        this.#inspectSource('wifi-hardware-title', link);
      });
      button.hidden = !linked;
      if (linked) button.dataset.phy = String(phy);
      else delete button.dataset.phy;
      this.#text('wifi-view-phy', linked ? 'View Adapter ' + phy : '');
    }

    #wifiInterfaceButtons(ids, units) {
      const list = this.$('wifi-interface-list');
      const previous = [...list.children];
      const buttons = [];
      const {rows, linked, unmatched, total} = this.#wifiReport.local;
      const showAdapter = !this.#wifiPhy && (ids.size > 1 || rows.length !== linked.size);
      for (const row of rows) {
        const phy = String(row.local_phy);
        if (this.#wifiPhy && phy !== this.#wifiPhy) continue;
        const key = wifiInterfaceKey(row);
        const button = previous.find(item => item.dataset.interface === key)
          ?? document.createElement('button');
        button.type = 'button';
        button.dataset.observer = row.key;
        button.dataset.interface = key;
        button.setAttribute('aria-controls', 'wifi-select wifi-title');
        const label = showAdapter ? row.name + ' · Adapter ' + phy : row.name;
        const detail = linked.has(row) ? allowedRadios(row, units) : 'No adapter details';
        const description = 'Open Wi-Fi channels for ' + label + (detail ? '. ' + detail : '');
        if (button.getAttribute('aria-label') !== description) {
          button.setAttribute('aria-label', description);
          button.textContent = label;
          if (detail) button.append(element('small', detail));
        }
        buttons.push(button);
      }
      orderRows(list, buttons);
      const notes = [];
      if (unmatched) {
        // This count covers the host. An unconfirmed number cannot place
        // an interface under a specific adapter, even with a filter set.
        if (this.#wifiPhy && !buttons.length) notes.push('No confirmed matches for this adapter.');
        notes.push(unmatched === 1
          ? 'One local interface has no confirmed adapter.'
          : unmatched + ' local interfaces have no confirmed adapter.');
      }
      if (total && (unmatched || rows.length)) {
        if (!buttons.length && !unmatched) notes.push('None listed for this adapter.');
        notes.push('This update covers 4 of ' + total + ' local interfaces.');
      }
      this.$('wifi-interfaces').hidden = !buttons.length && !notes.length;
      this.$('wifi-interface-note').hidden = !notes.length;
      this.#text('wifi-interface-note', notes.join(' '));
    }

    #wifiChoices(model, observed) {
      // Narrow only the menu. Keep the full set for surveys and alternate channels.
      const stale = this.#wifiFilter === 'stale';
      const rows = stale ? model.staleSources : this.#wifiFilter === 'missing' ? model.unavailableCaches : null;
      const filtered = rows?.length > 1 && rows.length < model.adapters.length && rows.includes(observed);
      // If the selection recovers or disappears, never jump to another failure.
      if (!filtered) this.#wifiFilter = '';
      this.$('wifi-filter').hidden = !filtered;
      this.#text('wifi-filter-note', filtered ? this.#fmt.num(rows.length) +
        (stale ? ' stale sources' : ' interfaces with missing results') : '');
      return filtered ? rows : model.adapters;
    }

    #wifi() {
      if (!this.#wifiReport) return;
      const { observers: model, local, inventory, localWifi } = this.#wifiReport;
      const observers = model.adapters;
      const { observed, chooseInterface, pin, partial, absent } = wifiInspection(model, this.#wifiSelection);
      this.#wifiObserved = observed;
      if (pin) this.#wifiSelection = pin;
      const missing = observers.length > 0 && !observed;
      this.$('wifi-control').hidden = observers.length < 2 && !missing;
      const choices = this.#wifiChoices(model, observed);
      const {label, options} = wifiSourceChoices(choices, local, observed, missing);
      this.$('wifi-observer').hidden = !observers.length;
      const stale = observed?.state === 'stale';
      this.#text('wifi-observer', chooseInterface ? 'Select an interface for ' + this.#wifiSelection
        : partial ? partial + ' / ' + absent + ' isn’t in this update.'
        : missing ? 'Selected source unavailable'
        : stale ? observed.label + ' · Stale' : label);
      if (missing) options.unshift(['', 'Choose a source']);
      const select = this.$('wifi-select');
      this.#select(select, options, observed?.key ?? '');
      if (missing) select.options[0].disabled = true;
      const method = wifiMethod(this.#fmt, observed);
      const sourceId = observed?.sourceId ?? partial;
      const total = model.limited.get(sourceId);
      const coverage = total ? 'Showing 4 of ' + this.#fmt.num(total) + ' interfaces for ' + sourceId + '. The list can change between checks.' : '';
      this.$('wifi-method').hidden = !method && !coverage;
      this.#text('wifi-method', [coverage, method].filter(Boolean).join(' '));
      this.#wifiRadioShortcut(observed, inventory);
      const limits = this.#wifiLimits(observed, inventory.all);
      this.#wifiSettings(observed, limits.settings);
      this.#wifiSurvey(observed, limits.survey);
      this.#wifiAirtime(observed, partial);
      this.#wifiTiming('wifi-radio', observed?.radioTiming);
      this.#wifiQueue(observed);
      const rows = observed?.state === 'fresh' ? observed.channels ?? [] : [];
      this.$('wifi-empty').hidden = !!rows.length;
      this.$('wifi-scale').hidden = !rows.some(relativeSignal);
      const stamp = stale ? this.#fmt.stamp(observed.measuredAt, this.#fmt.precise, '') : '';
      const cacheMessage = stale ? 'Wi-Fi data is out of date.' + (stamp ? ' Last report ' + stamp + '.' : ' Waiting for a new report.')
        : chooseInterface ? 'This source now reports several interfaces. Choose one to inspect its readings.'
        : partial ? 'Readings will return here if this interface appears again. You can also choose another source.'
        : missing ? 'Choose another source or wait for this one to return.'
        : observed?.state === 'waiting' ? 'No recent signal readings for nearby access points.' +
          (method ? '' : ' Home Assistant waits for updates without starting a scan.')
        : observed?.state === 'fresh' ? 'This source didn’t include signal readings for nearby access points.'
        : observed?.name && observed.state === 'unavailable'
          ? 'This interface couldn’t read the saved Wi-Fi results.'
        : wifiSourceMessage(observed, localWifi, this.#data);
      this.#text('wifi-empty', cacheMessage);
      this.#offerWifiChannels(model, rows.length);
      this.$('wifi-empty').classList.toggle('empty', this.$('wifi-survey').hidden);
      const top = observed?.top ?? [];
      // A frequency offset can distinguish two channels. Match the exact
      // reading from this interface, never the nearest numbered channel.
      const frequency = observed?.surveyReading?.frequency_mhz;
      const current = frequency == null ? null : rows.find(row =>
        row.frequency_mhz === frequency && Number.isSafeInteger(row.count) && row.count > 0);
      const cache = observed && wifiChannelKey(observed);
      const identity = current ? JSON.stringify([cache, frequency]) : undefined;
      const shortcut = this.#wifiAction('wifi-current-results', identity, 'wifi-title', link => {
        const row = Array.from(this.$('wifi-channel-bars').children)
          .find(item => item.dataset.frequency === link.value);
        if (!row) return;
        row.querySelector('details').open = true;
        row.querySelector('summary').focus({ preventScroll: true });
        row.scrollIntoView?.({ block: 'center' });
      });
      shortcut.hidden = !current;
      shortcut.value = current ? String(frequency) : '';
      this.#text('wifi-current-results', current
        ? 'View ' + this.#fmt.num(current.count) + (current.count === 1 ? ' result' : ' results') +
          (current.channel == null ? ' on this frequency' : ' on channel ' + current.channel)
        : '');
      const extra = current && !top.includes(current);
      const limit = rows.length > rankedChannelLimit
        ? 'Showing the ' + this.#fmt.num(rankedChannelLimit) + ' channels with the most results' +
          (extra ? ' plus the operating channel. ' : '. ') + 'Search all channels below. ' : '';
      const shown = extra ? [...top, current] : top;
      this.#text('wifi-channel-chart-note', limit +
        'One access point can broadcast several network names. ' + channelGuidance(shown));
      // Keep the user's selection by name, but scope local view state to this cache.
      this.#channelBars(this.$('wifi-channel-bars'), cache, shown);
      this.$('wifi-channel-viz').hidden = !top.length;
      this.#channelTable(cache, rows);
    }

    #channelTable(source, rows) {
      const tools = this.$('channel-tools');
      const changed = this.#channelSource !== source;
      // Keep search available as the same adapter's saved results fluctuate.
      const hidden = !rows.length || (rows.length <= rankedChannelLimit && (changed || tools.hidden));
      // Revisions track continuity, so compare the actual readings too.
      // Search input and clear already update the existing rows in place.
      const signature = rows.length ? JSON.stringify([source, hidden, rows]) : undefined;
      if (signature && signature === this.#channelSignature) return;
      this.#channelSource = source;
      if (changed || !rows.length) this.#channelQuery = '';
      const field = this.$('channel-filter');
      if (field.value !== this.#channelQuery) field.value = this.#channelQuery;
      tools.hidden = hidden;
      this.#channelIndex = rows.map(row => ({
        row,
        elements: wifiChannelRows(this.#fmt, row, !tools.hidden),
      }));
      this.$('wifi-rows').replaceChildren(...this.#channelIndex.flatMap(group => group.elements));
      this.#filterChannels(changed);
      this.#channelSignature = signature;
    }

    #filterChannels(resetScroll) {
      const query = channelTerm(this.#channelQuery);
      const table = this.$('wifi-table');
      const total = this.#channelIndex.length;
      let count = total;
      // Both scales belong to the same channel and must stay together.
      if (query || resetScroll) {
        for (const group of this.#channelIndex) {
          if (query) group.terms ??= channelTerms(this.#fmt, group.row);
          const hide = Boolean(query && !group.terms.has(query));
          if (hide) count--;
          for (const row of group.elements) if (row.hidden !== hide) row.hidden = hide;
        }
      }
      this.$('channel-clear').hidden = !this.#channelQuery;
      this.#text('channel-count', this.$('channel-tools').hidden ? '' :
        !count ? 'No matching channels. Try a channel number or a frequency in MHz.' :
        query && total > 1 ? this.#fmt.num(count) + ' of ' + this.#fmt.num(total) + ' channels' :
        this.#fmt.num(total) + (total === 1 ? ' channel' : ' channels'));
      table.hidden = !count;
      if (resetScroll) table.scrollTop = 0;
    }

    #channelBars(list, source, rows) {
      const preview = list.id === 'overview-wifi-bars';
      const last = this.#channelLists.get(list);
      const sameSource = last && last.source === source;
      const signature = JSON.stringify([this.#fmt.language, this.#fmt.numbers, rows]);
      if (sameSource && last.signature === signature) return;
      const focused = this.shadowRoot.activeElement;
      const hadFocus = list.contains(focused);
      // A new report can reorder the bars without changing which channels are open.
      const previous = new Map(Array.from(list.children, item => [item.dataset.frequency, item]));
      const items = rows.map(row => {
        const key = String(row.frequency_mhz);
        const mark = channelMeter(this.#fmt, row, rows[0].count);
        const item = (sameSource && previous.get(key)) || element('li', '');
        item.dataset.frequency = key;
        if (!item.firstElementChild) {
          const details = element('details', '');
          details.append(element('summary', ''), element('div', ''));
          item.append(details);
        }
        const summary = item.querySelector('summary');
        const meter = mark.querySelector('meter');
        const frequency = preview && row.channel != null && surveyFrequency(row.frequency_mhz)
          ? this.#fmt.fine(row.frequency_mhz) + ' MHz' : '';
        const name = meter.getAttribute('aria-label');
        summary.setAttribute('aria-label', frequency ? name + ', ' + frequency : name);
        meter.setAttribute('aria-hidden', 'true');
        if (!preview) mark.lastElementChild.textContent = this.#fmt.num(row.count);
        summary.replaceChildren(...mark.children);
        const info = item.querySelector('details > div');
        const groups = channelSignals(this.#fmt, row);
        info.replaceChildren(...groups.flatMap(group => {
          const metrics = element('dl', '');
          metrics.setAttribute('aria-label', group.title);
          metrics.append(element('dt', 'Median'), element('dd', group.median),
            element('dt', 'Strongest'), element('dd', group.strongest));
          const showScale = !group.scale || groups.length > 1 || (preview && group.scale === 'Adapter score');
          return showScale ? [element('p', group.title), metrics] : [metrics];
        }));
        if (frequency) {
          const center = element('p', frequency);
          center.className = 'channel-frequency';
          info.prepend(center);
        }
        return item;
      });
      if (items.length !== list.children.length || items.some((item, index) => item !== list.children[index])) {
        list.replaceChildren(...items);
        if (hadFocus) {
          const fallback = preview ? 'go-sources' : rows.length ? 'wifi-title' : 'wifi-empty';
          const target = list.contains(focused) ? focused : this.$(fallback);
          target.focus({ preventScroll: true });
          target.scrollIntoView?.({ block: 'nearest' });
        }
      }
      this.#channelLists.set(list, { source, signature });
    }

    #noisePreview() {
      const { observers: { noisePreview: readings }, local } = this.#wifiReport;
      const section = this.$('noise-preview');
      if (!readings.length && section.hidden) return;
      const list = this.$('noise-list');
      const shown = this.#previewRows('noise', readings, this.#wifiPageIndex(list, readings));
      const source = this.$('noise-source');
      const sharedSource = shown.length > 1 && shown.every(({ row }) => row.name && row.sourceId === shown[0].row.sourceId);
      const regrouped = source.hidden === sharedSource;
      source.hidden = !sharedSource;
      this.#text('noise-source', sharedSource ? 'Source · ' + shown[0].row.sourceId : '');
      sourceButtons(list, shown, this.$('go-sources'), (button, { row: adapter }) => {
        const group = localAdapterName(local, adapter);
        const path = group ? [adapter.sourceId, group, adapter.name].join(' / ') : adapter.label;
        const channels = adapter.noiseChannels;
        const preview = channels?.slice(0, PREVIEW_SIZE);
        const action = preview && (channels.length > preview.length ? 'View all ' : 'View ') +
          this.#fmt.num(channels.length) + ' channels';
        const frequency = !preview && this.#fmt.fine(adapter.surveyReading.frequency_mhz) + ' MHz';
        const label = preview ? [action, path, ...preview.map(pair => pair.join(' '))].join(', ')
          : ['View Wi-Fi noise', path, frequency, adapter.noiseLabel].join(', ');
        // The spoken label always includes the host, even when it moves to the heading.
        if (!regrouped && button.getAttribute('aria-label') === label) return;
        button.dataset.observer = adapter.key;
        button.setAttribute('aria-label', label);
        const name = element('span', '');
        if (!sharedSource && adapter.name) name.append(adapter.sourceId + ' / ');
        if (group) name.append(group + ' / ');
        name.append(element('bdi', adapter.name || adapter.label));
        if (!preview) {
          if (group || !sharedSource) name.className = 'noise-path';
          button.replaceChildren(name, element('small', frequency), element('strong', adapter.noiseLabel));
          return;
        }
        name.className = 'noise-name';
        const more = element('small', action);
        more.className = 'noise-action';
        const rows = preview.map(([center, level]) => {
          const row = element('small', center);
          row.className = 'noise-pair';
          row.append(element('span', level));
          return row;
        });
        button.replaceChildren(name, ...rows, more);
      });
      section.hidden = !shown.length;
      this.#text('noise-note', shown.length ? 'Choose an interface for details. Noise alone doesn’t prove interference.' : '');
    }

    #linkPreview(row) {
      const section = this.$('link-preview');
      section.hidden = !row;
      section.replaceChildren();
      if (!row) return;
      const { receive, beacons, airtime, traffic, packets } = row.groups;
      const groups = [traffic, packets, receive, beacons, airtime].filter(Boolean);
      const { elapsed } = row;
      const source = (row.relay ? 'Relay ' + row.relay : 'Home Assistant') + ' · ' + row.id;
      const { list, field } = measurementList('link-readings');
      section.append(element('p', source));
      if (row.rates.length || row.estimate) {
        const title = row.estimate ? (row.rates.length ? 'Wi-Fi connection' : 'To your access point')
          : !hasBitrate(row) ? 'Wi-Fi format'
          : row.rates.some(rate => rate.mbps === undefined) ? 'Link rate and format' : 'Link rates';
        section.append(element('strong', title), rateReadings(this.#fmt, row));
        if (!row.signals.length && !row.counters) return;
      }
      if (row.signals.length) {
        for (const [name, level] of row.signals.slice(0, 3)) field(name, this.#fmt.dbm(level));
        section.append(element('strong', 'Signal strength'), list);
        return;
      }
      for (const group of groups) {
        for (const item of group.values) {
          const value = elapsed ? item.delta : item.total;
          if (value === undefined) continue;
          if (group === traffic) {
            field(item.key.startsWith('rx_') ? 'Data received' : 'Data sent', linkBytes(this.#fmt, value));
          } else {
            field(linkCountLabels[item.key], group === airtime ? linkTime(this.#fmt, value) : this.#fmt.num(value));
          }
        }
      }
      const sent = elapsed ? row.change : row.totals;
      if (sent?.retries !== undefined) field('Retries', this.#fmt.num(sent.retries));
      if (sent?.failures !== undefined) field('Failed transmissions', this.#fmt.num(sent.failures));
      let period = 'Driver totals';
      if (elapsed) {
        const span = this.#fmt.duration(elapsed);
        period = (span === this.#fmt.duration(40) ? 'Under ' : 'Over ') + span;
      } else if (!sent && !groups.length) {
        period = 'At last check';
        if (row.connected) field('Connected for', durationText(row.connected_s, { fmt: this.#fmt }));
        if (row.idle) field('Idle time', this.#fmt.num(row.inactive_ms) + ' ms');
        for (const [label, value] of stationSettings(this.#fmt, row)) field(label, value);
        if (!list.childElementCount && !row.cached && row.trafficIds.length) field('Traffic groups', this.#fmt.num(row.trafficIds.length));
        if (!list.childElementCount && row.cached) {
          period = 'Saved access point';
          for (const [label, value] of savedReadings(this.#fmt, row.cached).slice(0, 3)) field(label, value);
        }
      }
      section.append(element('strong', period), list);
    }

    #bindPreviewPages(kind, listId, label, render) {
      const id = 'overview-' + kind + '-';
      const pages = this.$(id + 'pages');
      pages.append(this.$('overview-page-controls').content.cloneNode(true));
      const [back, range, next] = pages.children;
      back.id = id + 'back';
      next.id = id + 'next';
      range.id = id + 'range';
      range.setAttribute('for', back.id + ' ' + next.id);
      for (const [button, step, action] of [[back, -1, 'Previous'], [next, 1, 'Next']]) {
        button.setAttribute('aria-controls', listId);
        button.setAttribute('aria-label', action + ' ' + label);
        button.addEventListener('click', () => {
          if (button.closest('[hidden], details:not([open])') || button.getAttribute('aria-disabled') === 'true') return;
          if (!this.#freshSnapshot()) return this.#holdReadings();
          if (this.$(listId).contains(this.shadowRoot.activeElement)) button.focus({ preventScroll: true });
          this.#previewPage[kind] += step;
          render();
        });
      }
    }

    #previewRows(kind, rows, focusedIndex = -1, showAll = false) {
      const id = 'overview-' + kind + '-';
      const size = kind === 'limit' ? 1 : kind === 'setup' ? SETUP_PAGE_SIZE : PREVIEW_SIZE;
      const page = focusedIndex >= 0 ? Math.floor(focusedIndex / size) : this.#previewPage[kind] ?? 0;
      this.#previewPage[kind] = Math.max(0, Math.min(page, Math.ceil(rows.length / size) - 1));
      const start = this.#previewPage[kind] * size;
      const end = Math.min(start + size, rows.length);
      const num = this.#fmt.num;
      const noun = kind === 'mesh' || kind === 'setup' ? 'Report' : kind === 'noise' ? 'Interface' : kind === 'limit' ? 'Source' : 'Row';
      const range = end === start + 1 ? noun + ' ' + num(end) : noun + 's ' + num(start + 1) + '–' + num(end);
      this.#text(id + 'range', rows.length > size ? range + ' of ' + num(rows.length) : '');
      this.$(id + 'back').setAttribute('aria-disabled', String(start === 0));
      this.$(id + 'next').setAttribute('aria-disabled', String(end === rows.length));
      this.$(id + 'pages').hidden = showAll || rows.length <= size;
      return showAll ? rows : rows.slice(start, end);
    }

    #bandPreview(inventory) {
      const focused = this.shadowRoot.activeElement;
      const match = this.$('overview-wifi-bars').contains(focused)
        ? inventory.findIndex(row => String(row.phy) === focused.dataset.radio && inventoryKey(row) === focused.dataset.band)
        : -1;
      return this.#previewRows('band', inventory, match);
    }

    #wifiPreview(observer, inventory) {
      const channels = observer?.top ?? [];
      const survey = observer?.measuredBusy ? observer.surveyReading : null;
      const plot = this.$('overview-wifi-plot');
      let kind = '', title = '', note = '', marks = [];
      if (channels.length) {
        kind = 'channels';
        title = 'Wi-Fi results by channel';
        marks = channels.slice(0, 3);
        note = observer.label + ' · ' + (channels.length > 3 ? '3 channels with the most results. ' : '') +
          channelGuidance(marks);
      } else if (survey) {
        kind = 'busy';
        title = 'Adapter busy time';
        note = `${observer.label} · Time the adapter sensed activity on this channel.`;
        const busy = observer.measuredBusy;
        const row = meterRow(`${this.#fmt.fine(survey.frequency_mhz)} MHz`, busy.rate, 100, busy.label);
        row.querySelector('meter').setAttribute('aria-valuetext', busy.detail);
        marks = [row];
      } else if (observer?.channelBusy?.length) {
        kind = 'busy';
        title = 'Busy time by channel';
        const shown = observer.channelBusy.slice(0, PREVIEW_SIZE);
        const total = observer.busyChannels.length;
        note = observer.label + ' · ' + (shown.length === total ? 'Time the adapter sensed activity on each channel.'
          : 'Showing ' + this.#fmt.num(shown.length) + ' of ' + this.#fmt.num(total) + ' channels.');
        marks = shown.map(busyMeter);
      } else if (observer?.airtime || observer?.radioTiming) {
        kind = 'airtime';
        const chart = timingChart(this.#fmt, observer.airtime ?? observer.radioTiming);
        title = chart.title;
        const frequency = observer.airtime ? this.#fmt.fine(observer.airtimeFrequency) + ' MHz · ' : '';
        note = observer.label + ' · ' + frequency + chart.note;
        marks = chart.marks;
      } else if (inventory.length) {
        kind = 'inventory';
        const max = inventoryScale(inventory);
        title = 'Wi-Fi bands';
        const preview = this.#bandPreview(inventory);
        note = inventoryKeyText(preview) + ' Bars run from 0 to ' + frequencyCount(this.#fmt, max) + '.';
        marks = inventoryMeters(this.#fmt, preview, max);
        if (inventoryOptions(this.#fmt, inventory).size) {
          marks.forEach((item, index) => {
            const row = preview[index];
            const name = item.firstElementChild;
            const button = element('button', name.textContent);
            button.type = 'button';
            button.dataset.band = inventoryKey(row);
            button.dataset.radio = String(row.phy);
            button.setAttribute('aria-label', name.textContent + ', compare this band');
            name.replaceChildren(button);
          });
        }
      }
      if (kind !== 'inventory') {
        this.#previewRows('band', []);
      }
      plot.hidden = !marks.length;
      plot.dataset.kind = kind;
      this.#text('overview-wifi-title', title);
      this.#text('overview-wifi-note', note);
      const list = this.$('overview-wifi-bars');
      list.classList.toggle('channel-results', kind === 'channels');
      if (kind === 'channels') {
        this.#channelBars(list, wifiChannelKey(observer), marks);
        return;
      }
      this.#channelLists.delete(list);
      const focused = this.shadowRoot.activeElement;
      const restore = list.contains(focused);
      if (kind === 'airtime') renderTiming(list, marks);
      else list.replaceChildren(...marks);
      if (restore) {
        (matchingBandButton(list, focused) ?? this.$('go-sources')).focus();
      }
    }

    #chooseLink(key) {
      this.#links.choose(key);
      this.#wifiLinks(stationModel(this.#data));
      this.$('wifi-link-table').scrollTop = 0;
      if (this.$('wifi-link-tools').hidden) this.$('wifi-link-table').focus();
    }

    #renderLinkHold(station, first) {
      const latest = first?.rows[0];
      const held = Boolean(this.#linkPair?.held);
      const offer = held || canHoldLink(station, latest);
      this.$('wifi-pair-hold-control').hidden = !offer;
      this.$('wifi-pair-hold').checked = held;
      this.$('wifi-pair-a').disabled = held;
      this.$('wifi-pair-a-time').toggleAttribute('data-held', held);
      this.#text('wifi-pair-hold-note', !offer ? '' : held
        ? 'Only Link B updates. Uncheck this box to update both links.'
        : 'This source checks four links at a time. Hold Link A to compare it with the next group.');
      return held;
    }

    #wifiComparison(station, picker) {
      const toggle = this.$('wifi-pair-toggle');
      const available = station.rows.filter(row => row.state === 'reported');
      // Reconcile each side while its source is still reporting. Losing
      // the entire inventory or seeing conflicting aliases ends the pair.
      if (!station.rows.length || picker.invalid) this.#linkPair = undefined;
      const active = Boolean(this.#linkPair);
      const single = available.length === 1 && canHoldLink(station, available[0]);
      toggle.hidden = !active && ((!single && available.length < 2) || needsLinkChoice(picker.choice) ||
        (picker.choice && picker.rows[0]?.state !== 'reported') || !picker.options.length);
      toggle.setAttribute('aria-expanded', String(active));
      this.#text('wifi-pair-toggle', active ? 'Back to link list' : 'Compare two links');
      const panel = this.$('wifi-pair');
      this.$('wifi-link-list').hidden = active;
      if (!active && panel.hidden) return;
      panel.hidden = !active;
      const result = this.$('wifi-pair-result');
      result.replaceChildren();
      const notes = [];
      const sides = this.#linkPair?.reconcile(this.#fmt, station, available);
      const held = this.#renderLinkHold(station, sides?.[0]);
      const rows = sides?.map((side, index) => !index && held ? this.#linkPair.held : side.rows[0]);
      const keys = new Set(available.map(linkKey));
      for (const [index, id] of ['wifi-pair-a', 'wifi-pair-b'].entries()) {
        const select = this.$(id);
        const side = sides?.[index];
        const choice = side?.choice ?? '';
        const row = rows?.[index];
        const options = side?.options.filter(([key]) => key === choice || keys.has(key)) ?? [];
        this.#select(select, options, choice);
        for (const option of select.options) {
          option.disabled = !option.value || needsLinkChoice(option.value) || option.value === sides[1 - index].choice;
        }
        const prefix = row?.relay ? 'Check started ' : 'Checked at ';
        const stamp = row && (held ? this.#fmt.stamp(row.at) : this.#fmt.time(row.at));
        this.#text(id + '-time', row ? (held && !index ? 'Held · ' : '') + prefix + stamp : '');
        if (!side) continue;
        const name = index ? 'Link B' : 'Link A';
        if (!row) {
          if (!choice) {
            if (available.some(item => linkKey(item) !== sides[0].choice)) notes.push('Choose Link B.');
            else if (held) notes.push('Choose Link B when another link reports.');
            else if (canHoldLink(station, rows[0])) notes.push('Hold Link A to compare it with the next group.');
            else notes.push('Waiting for another link to report.');
          } else if (choice === 'changed') notes.push(name + ' needs a new selection. The radio number may have been reused.');
          else if (choice === 'missing') notes.push(name + ' is no longer available. Choose another link.');
          else notes.push(name + ' isn’t in this update. Wait for the next check or choose another link.');
        } else if (row.state !== 'reported') {
          notes.push(name + ' has no current readings.');
        }
      }
      this.#text('wifi-pair-status', notes.join(' '));
      this.$('wifi-pair-status').hidden = !notes.length;
      const showRadio = this.#linkPair?.showRadio ?? false;
      this.$('wifi-pair-radio').checked = showRadio;
      const grid = active && !notes.length
        ? linkComparison(this.#fmt, rows, showRadio, held) : null;
      this.$('wifi-pair-options').hidden = !grid?.more;
      if (grid) result.append(grid.result);
    }

    #wifiLinks(station) {
      const { reports, detail } = station;
      const picker = this.#links.reconcile(this.#fmt, station);
      const { rows, options, choice, previous, result } = picker;
      this.#wifiComparison(station, picker);
      this.#traffic.update(picker.invalid || this.#linkPair ? [] : rows);
      const select = this.$('wifi-link-select');
      this.#select(select, options, choice);
      if (needsLinkChoice(choice) && options.length) select.options[0].disabled = true;
      this.$('wifi-link-tools').hidden = !options.length;
      this.$('wifi-link-return').hidden = !previous;
      this.#text('wifi-link-return', previous ? 'Back to ' + linkLabel(previous) : '');
      this.$('wifi-link-result').hidden = !result;
      this.#text('wifi-link-result', result);
      const section = this.$('wifi-link');
      const table = this.$('wifi-link-table');
      const status = this.$('wifi-link-status');
      const relayed = reports.some(item => item.relay);
      this.#text('wifi-link-title', relayed ? 'Wi-Fi links' : 'Local Wi-Fi links');
      const headers = table.querySelector('table').tHead.rows[0].cells;
      section.hidden = !reports.length;
      table.hidden = !rows.length;
      const messages = {
        waiting: 'Waiting for the local driver check.',
        no_interface: 'No managed Wi-Fi interface is visible to Home Assistant.',
        unavailable: 'Local driver readings are unavailable.',
        unsupported: 'Direct Wi-Fi link counters require Linux.',
        stale: 'Local Wi-Fi check is overdue.',
      };
      const relayStates = {
        no_interface: 'No managed interface visible.', unavailable: 'Driver unavailable.',
        unsupported: 'Linux required.', stale: 'Check expired.',
      };
      const notices = reports.map(({ relay, report }) => {
        if (choice && !needsLinkChoice(choice) && !choice.startsWith((relay ?? '') + '/')) return '';
        if (report.state !== 'checked') {
          return relay ? 'Relay ' + relay + ' · ' + (relayStates[report.state] ?? 'Unknown status.') : messages[report.state];
        }
        const partial = partialLinks(report);
        const timing = relay ? '' : 'Checked at ' + this.#fmt.time(report.checked_at) + '.';
        if (!partial) return timing;
        const source = relay || 'Home Assistant';
        const coverage = source + ' shows 4 of ' + this.#fmt.num(report.interface_total) + ' managed interfaces.';
        return timing ? coverage + ' ' + timing : coverage;
      }).filter(Boolean);
      status.hidden = !notices.length && (rows.length > 0 || !!result);
      this.#text('wifi-link-status', notices.join(' '));
      const hasRates = rows.some(hasBitrate);
      const hasEstimate = rows.some(row => row.estimate);
      const hasFormats = rows.some(row => row.rates.length);
      this.#text('link-radio', hasRates ? 'Radio and link rates' : hasEstimate ? 'Radio and estimate' : hasFormats ? 'Radio and format' : 'Radio');
      const hasAirtime = rows.some(row => row.groups.airtime);
      const extended = hasAirtime || rows.some(row => row.groups.receive || row.groups.beacons || row.groups.traffic || row.groups.packets || row.trafficIds.length);
      this.#text('link-counters', extended ? 'Link counters' : 'Transmit counts');
      const description = (relayed ? '' : 'Local ') +
        (hasRates ? 'Wi-Fi rates, signal and counters'
          : hasEstimate ? 'Wi-Fi throughput estimate, signal and counters'
          : hasFormats ? 'Wi-Fi format, signal and counters'
          : extended ? 'Wi-Fi signal and link counters' : 'Wi-Fi association signal and transmit counters');
      if (table.getAttribute('aria-label') !== description) table.setAttribute('aria-label', description);
      this.#linkTable.render(picker, detail, relayed, headers);
    }

    #wifiHardware(hardware, now, inventory) {
      const status = {
        waiting: 'Waiting for the first adapter check.',
        not_reported: 'No local Wi-Fi frequencies were reported by the driver.',
        unavailable: 'Could not read the Wi-Fi bands from this adapter.',
        stale: 'The last adapter check is out of date. Waiting for an update.',
        unsupported: 'Home Assistant needs Linux to read Wi-Fi adapter settings.',
      };
      this.$('wifi-hardware').hidden = !hardware;
      const details = inventory.antennaData.length || inventory.units.length || inventory.queues.length || inventory.roles.length;
      const {rows, linked} = this.#wifiReport.local;
      const multiple = inventory.ids.size > 1 || rows.length > linked.size;
      this.#text('wifi-hardware-title', details || multiple ? 'Local Wi-Fi adapters' : 'Local Wi-Fi bands');
      const checked = multiple ? 'Last checked' : 'Home Assistant checked the adapter';
      this.#text('wifi-hardware-status', inventory.all.length || details ? `${age(hardware.checked_at, now, checked)}. These settings don’t show channel activity.` : status[hardware?.state] ?? 'Wi-Fi settings are unavailable.');
      this.#wifiBands();
    }

    // Keep only the latest normalized values for each independent adapter list.
    #adapterListChanged(name, rows) {
      const signature = JSON.stringify(rows);
      if (this.#adapterSignatures.get(name) === signature) return false;
      this.#adapterSignatures.set(name, signature);
      return true;
    }

    #wifiPhysicalRadios(rows) {
      if (!this.#adapterListChanged('radios', rows)) return;
      this.$('wifi-physical').hidden = !rows.length;
      const list = this.$('wifi-physical-list');
      list.tabIndex = rows.length > 2 || rows.some(row => row.spans.length > 3) ? 0 : -1;
      list.replaceChildren(...rows.map(({ phy, index, spans, antennas }) => {
        const item = element('li', '');
        item.append(element('strong', 'Adapter ' + phy + ' · Radio ' + index));
        for (const [low, high] of spans) {
          item.append(element('span', this.#fmt.shortFreq(low * 1000) + ' – ' + this.#fmt.mhz(high * 1000)));
        }
        if (!spans.length) item.append(element('span', 'No frequency range reported'));
        if (antennas) item.append(element('small', antennas === 1 ? '1 antenna' : antennas + ' antennas'));
        return item;
      }));
    }

    #wifiRoles(rows) {
      const details = this.$('wifi-roles');
      details.hidden = !rows.length;
      if (details.hidden) details.open = false;
      if (!this.#adapterListChanged('roles', rows)) return;
      const list = this.$('wifi-role-rows');
      list.tabIndex = rows.length > 2 ? 0 : -1;
      list.replaceChildren(...rows.map(adapterRoleCard));
      list.scrollTop = 0;
    }

    #filterWifiRadio({all, antennaData, units, queues, roles, ids}) {
      if (!ids.size || ids.has(this.#removedPhy)) this.#removedPhy = '';
      if (this.#wifiPhy && !ids.has(this.#wifiPhy)) {
        this.#removedPhy = ids.size ? this.#wifiPhy : '';
        this.#wifiPhy = this.#wifiBand = '';
        this.#bandChoice = undefined;
        this.$('wifi-adapter-queues').open = false;
        this.$('wifi-roles').open = false;
      }
      const radios = [...ids].sort((a, b) => Number(a) - Number(b)).map(id => [id, 'Adapter ' + id]);
      // Keep an explicit filter visible and reversible even with one option left.
      this.$('wifi-phy-control').hidden = ids.size < 2 && !this.#wifiPhy;
      this.#select(this.$('wifi-phy-filter'), [['', 'All adapters'], ...radios], this.#wifiPhy);
      const selected = this.#wifiPhy ? all.filter(row => row.phy === Number(this.#wifiPhy)) : all;
      const antennas = this.#wifiPhy ? antennaData.filter(([id]) => id === this.#wifiPhy) : antennaData;
      const visible = this.#wifiPhy ? units.filter(row => row.phy === this.#wifiPhy) : units;
      this.#wifiPhysicalRadios(visible);
      const supported = this.#wifiPhy ? roles.filter(row => row.phy === this.#wifiPhy) : roles;
      this.#wifiRoles(supported);
      const shown = this.#wifiPhy ? queues.filter(row => row.phy === this.#wifiPhy) : queues;
      const details = this.$('wifi-adapter-queues');
      details.hidden = !shown.length;
      if (details.hidden) details.open = false;
      if (this.#adapterListChanged('queues', shown)) {
        this.$('wifi-adapter-queue-rows').replaceChildren(...shown.map(row => adapterQueueCard(this.#fmt, row)));
      }
      let note = '';
      if (this.#removedPhy) note = `Adapter ${this.#removedPhy} is no longer listed. Showing all adapters.`;
      else if (this.#wifiPhy && !selected.length && (visible.length || shown.length || supported.length)) note = 'No channel list for this adapter.';
      else if (this.#wifiPhy && !selected.length) note = `Adapter ${this.#wifiPhy} reports antennas only.`;
      else if (this.#wifiPhy && !antennas.length && antennaData.length && !visible.length) note = `Adapter ${this.#wifiPhy} didn’t report antenna counts.`;
      this.#text('wifi-phy-status', note);
      this.$('wifi-phy-status').hidden = !note;
      this.#wifiInterfaceButtons(ids, visible);
      this.#wifiAntennas(antennas);
      return selected;
    }

    #wifiAntennas(antennas) {
      if (!this.#adapterListChanged('antennas', antennas)) return;
      const antennaTable = this.$('wifi-antennas');
      antennaTable.hidden = !antennas.length;
      antennaTable.tabIndex = antennas.length > 3 ? 0 : -1;
      this.$('wifi-antenna-rows').replaceChildren(...antennas.map(values => {
        const tr = element('tr', '');
        tr.append(...values.map(value => element('td', value)));
        return tr;
      }));
    }

    #bandStatus(all, selected) {
      // Keep just the label and exact center needed to explain a lost selection.
      // Never restore a filter automatically when the band reappears.
      if (this.#wifiBand) {
        const {band, low_khz, high_khz} = selected.find(row => inventoryKey(row) === this.#wifiBand);
        this.#bandChoice = {band, low_khz, high_khz};
      } else if (this.#bandChoice && (!all.length ||
          selected.some(row => inventoryKey(row) === inventoryKey(this.#bandChoice)))) {
        this.#bandChoice = undefined;
      }
      const missing = !this.#wifiBand && this.#bandChoice;
      const label = missing && inventoryBand(this.#fmt, missing);
      const source = this.#wifiPhy ? 'Adapter ' + this.#wifiPhy : 'The latest report';
      const fallback = !missing || !selected.length ? '' : selected.length === 1
        ? ' Showing ' + inventoryBand(this.#fmt, selected[0]) + '.' : ' Showing all bands.';
      this.#text('wifi-band-status', missing ? source + ' doesn’t list ' + label + '.' + fallback : '');
      const elsewhere = missing && this.#wifiPhy && all.some(row =>
        boundedInt(row.phy, 0, 0xffffffff) && inventoryKey(row) === inventoryKey(missing));
      const key = elsewhere ? inventoryKey(missing) : undefined;
      const identity = elsewhere ? JSON.stringify([this.#wifiPhy, key]) : undefined;
      const link = this.#wifiAction('wifi-band-other', identity, 'wifi-hardware-title', () => {
        this.#wifiPhy = this.#removedPhy = '';
        this.#wifiBand = key;
        this.#wifiBands();
        this.$('wifi-band-filter').focus();
      });
      link.hidden = !elsewhere;
      this.#text('wifi-band-other', elsewhere ? 'Show ' + label + ' across adapters' : '');
    }

    #bandChart(bands, max, band) {
      const shown = bands.slice(0, 12);
      const single = Boolean(this.#wifiPhy && band && bands.length === 1);
      const scope = this.#wifiPhy ? 'Adapter ' + this.#wifiPhy + ' · ' : '';
      const limit = bands.length > shown.length
        ? ` · First ${shown.length} of ${this.#fmt.num(bands.length)} rows. See the full list below.` : '';
      this.$('wifi-band-viz').hidden = !bands.length;
      this.#text('wifi-band-scope', bands.length ? scope + (band || 'All bands') : '');
      this.#text('wifi-band-axis', bands.length ? 'Scale 0–' + frequencyCount(this.#fmt, max) + limit : '');
      this.#text('wifi-band-key', !bands.length ? '' : single && shown[0].disabled
        ? 'Stripes mark disabled frequencies. Other limits may apply.' : inventoryKeyText(shown));
      // Include the shared axis, but leave channel maps and limits to the detail rows.
      const values = shown.map(row => [row.phy, inventoryKey(row), row.reported, row.disabled]);
      if (!this.#adapterListChanged('bands', [max, band, single, values])) return;
      this.$('wifi-band-bars').replaceChildren(...inventoryMeters(this.#fmt, shown, max, {
        filtered: Boolean(band), single,
      }));
    }

    #wifiBands() {
      const hardware = this.#data.wifi_hardware;
      const {inventory} = this.#wifiReport;
      const {all} = inventory;
      const selected = this.#filterWifiRadio(inventory);
      const names = inventoryOptions(this.#fmt, selected, this.#wifiBand);
      if (!names.has(this.#wifiBand)) this.#wifiBand = '';
      this.#bandStatus(all, selected);
      this.$('wifi-band-control').hidden = !names.size;
      this.#select(this.$('wifi-band-filter'), [['', 'All bands'], ...names], this.#wifiBand);
      const bands = this.#wifiBand ? selected.filter(row => inventoryKey(row) === this.#wifiBand) : selected;
      const table = this.$('wifi-hardware-table');
      table.hidden = !bands.length;
      this.$('wifi-band-help').hidden = !bands.length;
      table.toggleAttribute('data-compact', bands.length <= 3);
      table.tabIndex = bands.length <= 3 ? -1 : 0;
      this.#bandChart(bands, inventoryScale(all), names.get(this.#wifiBand));
      const comparable = all.length === hardware?.bands?.length && comparableRadios(all)
        && bands.some(row => row.reported > row.disabled);
      const mapped = all.some(band => band.channel_map !== undefined);
      // Single-adapter inventories need an index only when a visible band changes.
      const indexes = comparable && mapped ? new Map(all.map(band => [band, channelIndex(band)])) : undefined;
      const peers = indexes && channelPeers(all, indexes);
      const compare = comparable && (!mapped || !!peers);
      this.$('wifi-comparison').hidden = !compare;
      const keys = uniqueBandKeys(bands);
      const next = new Map();
      const rows = bands.map((band, index) => {
        const key = keys[index];
        const previous = this.#wifiRows.get(key);
        const matches = peers?.get(band);
        const signature = JSON.stringify([compare, band, matches]);
        if (previous?.signature === signature) {
          next.set(key, previous);
          return previous;
        }
        let hasLimits = false;
        let missingCount = false;
        const item = element('li', '');
        const low = this.#fmt.mhz(band.low_khz * 1000);
        const high = this.#fmt.mhz(band.high_khz * 1000);
        const span = band.low_khz === band.high_khz ? low : `${low} – ${high}`;
        const heading = element('h4', `${band.band} · Adapter ${band.phy}`);
        heading.append(element('span', span));
        item.append(heading, element('div', inventoryCounts(this.#fmt, band)));
        const total = band.reported - band.disabled;
        if (compare && total) {
          item.append(element('div', `${this.#fmt.num(band.shared_centers)} shared · ${this.#fmt.num(total - band.shared_centers)} only on this adapter`));
        }
        const limits = element('dl', '');
        for (const [label, count] of [['Limits on starting transmissions', band.no_ir], ['Require radar detection', band.radar_required]]) {
          const known = boundedInt(count, 0, band.reported);
          if (!known) missingCount = true;
          const pair = driverMetric(label, known ? this.#fmt.num(count) : '—');
          pair.className = 'channel-count';
          limits.append(pair);
        }
        const channels = indexes ? indexes.get(band) : channelIndex(band);
        const power = channels === null ? undefined : powerDetails(band, channels);
        for (const density of [false, true]) {
          const limit = driverPowerLimit(this.#fmt, band, density, power);
          if (!limit) continue;
          hasLimits = true;
          limits.append(limit);
        }
        item.append(limits);
        if (channels === null) {
          item.append(element('small', 'The channel list is inconsistent. Details for individual frequencies are hidden.'));
        } else if (channels) {
          appendChannelMap(item, this.#fmt, band, matches);
        }
        if (power) appendPowerCenters(item, this.#fmt, power);
        appendWifiModes(item, band);
        appendHaLow(item, this.#fmt, band);
        appendEdmg(item, this.#fmt, band);
        appendRadarChecks(item, this.#fmt, band, channels);
        const rules = channels === null ? undefined : frequencyRules(band, channels);
        appendNarrowWidths(item, this.#fmt, band, rules);
        appendRestrictions(item, this.#fmt, band, rules);
        if (previous) retainBandControls(previous.item, item);
        const row = { item, signature, missingCount, hasLimits };
        if (key) next.set(key, row);
        return row;
      });
      orderRows(this.$('wifi-hardware-rows'), rows.map(row => row.item));
      this.#wifiRows = next;
      const hasLimits = rows.some(row => row.hasLimits);
      this.$('wifi-count-missing').hidden = !rows.some(row => row.missingCount);
      this.$('wifi-limit-guide').hidden = !hasLimits;
      this.$('wifi-band-guide').hidden = !compare && !hasLimits;
    }

    #radio(reports, fresh, primary) {
      const preview = this.$('radio-preview');
      const body = this.$('radio-rows');
      const table = this.$('radio-table');
      const active = this.shadowRoot.activeElement;
      const fromPreview = preview.contains(active);
      const fromTable = body.contains(active);
      const wasVisible = (fromPreview || fromTable) && reportInView(active, table);
      this.$('radio-telemetry').hidden = !reports.length;
      const help = this.$('radio-help');
      if (!reports.length) {
        help.open = false;
        this.#clearRadioOrigin();
      }
      const metrics = new Set(fresh.flatMap(report => report.readings.map(reading => reading.key)));
      for (const note of help.querySelectorAll('[data-metric]')) note.hidden = !metrics.has(note.dataset.metric);
      this.$('radio-window').hidden = !radioMetrics.some(([key, , unit]) => unit === '%' && metrics.has(key));
      this.$('radio-expiry').hidden = fresh.length === reports.length;
      const status = this.$('overview-radio');
      if (fresh.length) {
        const button = status.querySelector('button') ?? document.createElement('button');
        if (!button.parentNode) {
          button.type = 'button';
          button.onclick = () => this.#inspectSource('radio-table', this.$('overview-radio'));
          status.replaceChildren(button);
        }
        const label = 'View ' + this.#fmt.num(fresh.length) + (fresh.length === 1 ? ' current report' : ' current reports');
        if (button.textContent !== label) button.textContent = label;
      } else {
        if (status.contains(this.shadowRoot.activeElement)) this.$('go-sources').focus({ preventScroll: true });
        status.textContent = reports.length ? 'Stale · waiting for a new report' : '';
      }
      this.$('overview-radio-row').hidden = !reports.length;
      preview.hidden = !primary || !fresh.length;
      radioItems(preview, preview.hidden ? [] : fresh, 'li', active, radioPreview);
      const toggle = this.$('radio-toggle');
      this.#showRadios(toggle.getAttribute('aria-expanded') === 'true');
      const headers = table.querySelectorAll('th');
      radioItems(body, reports, 'tr', active, (tr, report) => radioRow(tr, report, headers));
      if (fromPreview || fromTable) {
        const fallback = fromPreview ? (toggle.hidden ? 'go-sources' : 'radio-toggle')
          : reports.length ? 'radio-table' : 'coverage-title';
        const same = active.isConnected && !active.closest('[hidden]') ? active : null;
        restoreReportFocus(same, this.$(fallback), table, wasVisible);
      }
    }

    #showRadios(expanded) {
      const toggle = this.$('radio-toggle');
      const preview = this.$('radio-preview');
      const items = preview.children;
      toggle.hidden = items.length <= 3;
      const open = expanded && !toggle.hidden;
      toggle.setAttribute('aria-expanded', String(open));
      this.#text('radio-toggle', open ? 'Show fewer reports' : 'Show all ' + this.#fmt.num(items.length) + ' reports');
      for (let i = 0; i < items.length; i++) {
        const hide = !open && i >= 3;
        if (items[i].hidden !== hide) items[i].hidden = hide;
      }
      if (!preview.hidden) {
        const limit = !toggle.hidden && !open ? 'Showing ' + this.#fmt.num(3) + ' of ' + this.#fmt.num(items.length) + ' reports. ' : '';
        this.#text('trend-note', limit + 'Choose a source to see its report and what the numbers mean.');
      }
    }

    #watch(health) {
      const status = this.$('receiver-watch');
      const actions = this.$('receiver-actions');
      const rows = health?.receivers ?? [];
      const paused = health?.state === 'disabled';
      const failures = health?.expected && !paused
        ? rows.filter(row => row.state === 'missing' || row.state === 'stale') : [];
      const focused = this.shadowRoot.activeElement;
      const restoring = status.contains(focused);
      const single = health?.expected === 1 && rows.length === 1;
      const message = receiverMessage(this.#fmt, health);
      this.#text('receiver-summary', message);
      this.#text('receiver-absent', !single && failures.length
        ? ` No current reports from ${failures.map(row => row.id).join(', ')}.` : '');
      status.hidden = !message;
      status.dataset.fault = String(health?.fault === true);

      // Keep focus tied to the same ID even when a different receiver recovers.
      const existing = new Map(Array.from(actions.children, button => [button.value, button]));
      const checks = this.#view === 'power' ? failures.filter(row => row.id !== this.#selected) : failures;
      for (const [index, { id }] of checks.entries()) {
        const button = existing.get(id) ?? document.createElement('button');
        existing.delete(id);
        if (!button.parentNode) {
          button.type = 'button';
          button.value = id;
        }
        const label = single ? 'Check receiver' : `Check ${id}`;
        if (button.textContent !== label) button.textContent = label;
        if (single) button.setAttribute('aria-label', `Check receiver ${id}`);
        else button.removeAttribute('aria-label');
        if (actions.children[index] !== button) actions.insertBefore(button, actions.children[index] ?? null);
      }
      for (const button of existing.values()) button.remove();
      if (restoring && (status.hidden || this.shadowRoot.activeElement !== focused)) {
        const fallback = status.hidden ? this.#views.selected : this.$('receiver-message');
        (actions.contains(focused) ? focused : fallback).focus({ preventScroll: true });
      }
    }

    #reviewTimes() {
      for (const node of this.$('context-review').querySelectorAll('time[datetime]')) {
        node.textContent = this.#fmt.precise(new Date(node.dateTime));
      }
      const state = this.#exportState;
      if (state) {
        const label = state.row.source + ' · ' + this.#fmt.stamp(state.row.measured_at);
        const prepared = this.#fmt.stamp(state.preparedAt, this.#fmt.precise, '');
        this.#text('evidence-event', state.url ? label : '');
        this.#text('evidence-prepared', state.url && prepared ? 'File prepared ' + prepared : '');
        const message = state.issue || (state.pending && state.url ? 'Checking for new reports. You can still save the earlier file.'
          : state.url ? '' : 'Preparing review for ' + label + '…');
        this.$('evidence-status').toggleAttribute('data-issue', !!state.issue);
        this.#text('evidence-message', message);
      }
    }

    #contextReview(file, selectedHz) {
      this.#drawEvent = undefined;
      this.#reviewLabels = [];
      const section = this.$('context-review');
      section.hidden = true;
      section.replaceChildren();
      const review = file?.context_review;
      if (!Array.isArray(review?.at_detection) || !Array.isArray(review.at_export)) return;
      const rise = file.rise;
      // Keep the focused review and selected bin intact when display preferences change.
      const labelNode = read => {
        if (typeof read !== 'function') return read;
        const text = document.createTextNode(read());
        this.#reviewLabels.push(() => { text.data = read(); });
        return text;
      };
      const labelled = (tag, read) => {
        const node = element(tag, '');
        node.append(labelNode(read));
        return node;
      };
      const exact = element('details', '');
      exact.append(element('summary', 'Timestamps in UTC'));
      const timestamp = (label, at, prefix = label + ' ', suffix = '') => {
        const line = labelled('p', prefix);
        const utc = utcStamp(at, '');
        if (utc) {
          const time = element('time', '');
          time.dateTime = new Date(at * 1000).toISOString();
          line.append(time);
          exact.append(element('p', label + ' ' + utc));
        } else line.append('Time unknown');
        line.append(labelNode(suffix));
        return line;
      };
      const measured = timestamp('Measured', rise.measured_at);
      const counts = new Map();
      const original = review.at_detection.slice(0, 8);
      for (const reason of original) {
        const name = reason === 'future_end' ? 'Reported end time was after detection'
          : contextReasons.get(reason);
        counts.set(name, (counts.get(name) ?? 0) + 1);
      }
      const detected = () => [...counts].map(([name, count]) => reportCount(this.#fmt, name, count)).join(' · ');
      const gap = () => boundedInt(rise.missing_windows, 0, Number.MAX_SAFE_INTEGER)
        ? (rise.missing_windows ? this.#fmt.gapText(rise.missing_windows) : 'No gaps') : 'Gap count unknown';
      const power = () => Number.isFinite(rise.power_db) && ['dBFS', 'dBm', 'dB relative'].includes(rise.unit)
        ? this.#fmt.num(rise.power_db) + ' ' + rise.unit : 'Power unknown';
      const received = timestamp('Received', rise.received_at, 'Received ', () => ' · ' + gap());
      const exported = timestamp('Last checked', file.exported_at, '');
      const list = element('ul', '');
      const checks = review.at_export.slice(0, 8);
      let unknown = 0;
      for (const check of checks) {
        // A newer reader may return a status this panel cannot interpret.
        // Count those checks without displaying their raw labels or fields.
        const status = contextReasons.get(check.reason);
        if (!status) {
          unknown++;
          continue;
        }
        const item = element('li', '');
        const report = check.reason === 'matched' && boundedInt(check.context_index, 0, 7)
          ? file.radio_context?.[check.context_index] : null;
        const label = report ? report.id + ' · ' : '';
        item.append(element('strong', label + status));
        const timing = check.received_later === true ? 'Received after detection'
          : check.received_later === false ? 'Received before detection' : 'Arrival order unknown';
        item.append(element('div', timing));
        if (check.reason !== 'expired') {
          const windowText = () => reportWindow(this.#fmt, check.window_s) || 'Unknown duration';
          item.append(timestamp('Report ' + (list.childElementCount + 1) + ' ended', check.measured_at, () => windowText() + ' ending '),
            labelled('div', () => reportBand(this.#fmt, check)));
        }
        if (report) item.append(labelled('div', () => metricText(this.#fmt, report.metrics, check.window_s)));
        list.append(item);
      }
      const summary = element('div', '');
      summary.className = 'review-summary';
      const measurement = element('div', '');
      measurement.append(labelled('h3', () => rise.source + ' · +' + this.#fmt.num(rise.rise_db) + ' dB'),
        labelled('p', () => this.#fmt.mhz(rise.frequency_hz) + ' · ' + power()));
      const times = element('div', '');
      times.append(measured, received);
      summary.append(measurement, times);
      const comparison = element('div', '');
      comparison.className = 'review-comparison';
      const spectrum = eventSpectrum(file);
      if (spectrum) this.#drawEvent = buildEventPlot(this.#fmt, comparison, spectrum, selectedHz);
      const reports = element('div', '');
      reports.className = 'review-reports';
      reports.append(element('h4', 'At detection'), labelled('p', () => detected() || 'No saved radio reports.'),
        element('h4', 'Last checked'), exported);
      if (unknown) reports.append(labelled('p', () => reportCount(this.#fmt, undefined, unknown)));
      if (list.childElementCount) {
        reports.append(element('p', 'Each source shows its shortest matching window. If none matched, you see its latest report. Sources can share a radio.'));
        if (original.includes('future_end') || checks.some(check => check?.reason === 'future_end')) {
          reports.append(element('p', 'Home Assistant records when reports arrive. Each source supplies its own end time.'));
        }
        reports.append(list);
      } else if (!checks.length) reports.append(element('p', 'No saved radio reports.'));
      if (exact.childElementCount > 1) reports.append(exact);
      comparison.append(reports);
      section.append(summary, comparison);
      section.hidden = false;
      this.#drawEvent?.();
    }

    #inReview(target) {
      return this.$('evidence-tools').contains(target) || target === this.$('review-close') ||
        this.$('context-review').contains(target);
    }

    #reviewOrigin() {
      const buttons = this.$('rises-rows').querySelectorAll('.prepare-evidence');
      const origin = [...buttons].find(button => button.dataset.evidenceId === this.#exportState?.id);
      this.#eventPages.reveal(origin);
      return origin;
    }

    #showDownload() {
      this.$('evidence-save').focus();
      this.$('evidence-tools').scrollIntoView?.({ block: 'nearest' });
    }

    #reviewActions() {
      const state = this.#exportState;
      const waiting = !this.$('events-wait').hidden;
      if (waiting) this.#text('events-wait', state?.url
        ? 'Waiting for the latest events. You can still save this file.' : waitingEvents);
      const refresh = this.$('review-refresh');
      refresh.hidden = !state?.url;
      if ((waiting || state?.pending) && state?.url) refresh.setAttribute('aria-disabled', 'true');
      else refresh.removeAttribute('aria-disabled');
      for (const button of this.$('rises-rows').querySelectorAll('.prepare-evidence')) {
        const selected = state?.id === button.dataset.evidenceId;
        const ready = selected && state.url;
        const issue = selected && !ready && state.issue;
        const label = ready ? (this.$('context-review').hidden ? 'Back to file' : 'Back to review')
          : selected && state.pending ? 'Opening review' : 'Review event';
        const description = label + ' for ' + button.dataset.eventLabel;
        if (button.textContent !== label) button.textContent = label;
        if (button.getAttribute('aria-label') !== description) button.setAttribute('aria-label', description);
        if (ready) button.setAttribute('aria-current', 'true');
        else button.removeAttribute('aria-current');
        if (issue) button.setAttribute('aria-describedby', 'evidence-status');
        else button.removeAttribute('aria-describedby');
        // Keep focus on the initiating button while the single request is in flight.
        if ((waiting || state?.pending) && !ready) button.setAttribute('aria-disabled', 'true');
        else button.removeAttribute('aria-disabled');
        const note = button.parentElement.querySelector('.review-issue');
        note.toggleAttribute('hidden', !issue);
        if (note.textContent !== (issue || '')) note.textContent = issue || '';
      }
    }

    #reviewIssue(state, message, retryable = false) {
      if (state.timer !== undefined) clearTimeout(state.timer);
      state.pending = false;
      const lostFocus = state.url && !retryable && this.#inReview(this.shadowRoot.activeElement);
      if (!retryable) this.#discardDownload();
      state.issue = state.url ? 'Couldn’t refresh the review. Save the earlier file or try again.' : message;
      this.#reviewTimes();
      this.#reviewActions();
      if (lostFocus) this.#reviewOrigin()?.focus();
      const active = this.shadowRoot.activeElement;
      if (active?.dataset.evidenceId === state.id) active.parentElement.scrollIntoView?.({ block: 'nearest' });
    }

    // Each prepared file owns a link. Retire both the link and its blob URL
    // together, even when a new review replaces it without an intervening close.
    #retireDownload(url) {
      const link = this.$('evidence-save');
      link.hidden = true;
      link.removeAttribute('href');
      link.removeAttribute('download');
      const next = link.cloneNode(true);
      link.replaceWith(next);
      URL.revokeObjectURL(url);
      return next;
    }

    #discardDownload() {
      this.#contextReview();
      if (this.#exportState?.url) {
        this.#retireDownload(this.#exportState.url);
        this.#exportState.url = undefined;
      }
      this.$('evidence-privacy').hidden = true;
      this.$('review-back').hidden = true;
      this.$('review-close').hidden = true;
    }

    #clearExport() {
      if (this.#exportState?.pending) clearTimeout(this.#exportState.timer);
      this.#discardDownload();
      this.#exportState = undefined;
      this.#reviewActions();
      this.$('evidence-status').removeAttribute('data-issue');
      for (const id of ['evidence-event', 'evidence-prepared', 'evidence-message']) this.#text(id, '');
    }

    #replaceDownload(state, file) {
      const section = this.$('context-review');
      const active = this.shadowRoot.activeElement;
      const restore = section.contains(active) && (active.id || 'summary');
      const frequency = Number(this.$('event-bin')?.dataset.frequency);
      const expanded = section.querySelector('details')?.open;
      const blob = new Blob([JSON.stringify(file, null, 2), '\n'], { type: 'application/json' });
      this.#contextReview(file, frequency);
      const previous = state.url;
      state.url = URL.createObjectURL(blob);
      state.preparedAt = file.exported_at;
      const save = previous ? this.#retireDownload(previous) : this.$('evidence-save');
      save.href = state.url;
      save.download = `spectrum-sentinel-rf-rise-${state.id}.json`;
      save.hidden = false;
      this.$('evidence-privacy').hidden = false;
      this.$('review-back').hidden = section.hidden;
      this.$('review-close').hidden = false;
      if (previous) {
        const details = section.querySelector('details');
        if (expanded && details) details.open = true;
        if (active?.id === 'evidence-save' || (active === this.$('review-back') && section.hidden)) {
          save.focus({ preventScroll: true });
        } else if (restore) {
          const target = restore === 'summary' ? section.querySelector('summary') : this.$(restore);
          (target ?? save).focus({ preventScroll: true });
        }
      } else if (active?.dataset.evidenceId === state.id) {
        this.#showDownload();
      }
    }

    async #prepareExport(row, button) {
      if (!this.#evidenceViewer || !this.isConnected || this.#exportState?.pending || !button.isConnected) return;
      // Some browsers leave pointer focus outside the button. Only follow the
      // reply if the user is still on this event when it arrives.
      button.focus({ preventScroll: true });
      // Only a refresh of this exact event may keep its prepared download.
      // Each request gets a new identity so a late reply cannot replace it.
      const previous = this.#exportState?.row === row ? this.#exportState.url : undefined;
      if (!previous) this.#clearExport();
      const state = { id: row.evidence_id, row, url: previous, preparedAt: this.#exportState?.preparedAt,
        pending: true, started: startedNow() };
      this.#exportState = state;
      if (this.#transport.inFlight >= MAX_CALLS) return this.#reviewIssue(state, connectionWait, true);
      this.#reviewTimes();
      this.#reviewActions();
      const expire = () => {
        if (this.#exportState !== state || !state.pending) return;
        this.#reviewIssue(state, 'Home Assistant did not respond. Try again.', true);
      };
      const current = () => {
        if (this.#exportState !== state || !state.pending) return false;
        if (overdue(state.started)) { expire(); return false; }
        return true;
      };
      state.timer = setTimeout(expire, SNAPSHOT_TIMEOUT);
      try {
        const file = await this.#callWS({ type: 'spectrum_observatory/export_rise', evidence_id: state.id });
        if (!current()) return;
        if (file?.kind !== 'rf_rise_evidence' || file.version !== 1 || file.evidence_id !== state.id || !sameRise(row, file.rise)) {
          this.#reviewIssue(state, 'Could not prepare JSON for this event. Refresh the list and try again.');
          return;
        }
        if (!consistentReview(file)) {
          this.#reviewIssue(state, 'The radio reports don’t match the review. Refresh the event list and try again.');
          return;
        }
        this.#replaceDownload(state, file);
      } catch (error) {
        if (this.#exportState !== state) return;
        // A timeout may leave the earlier file available. An explicit
        // refusal still retires it, but never a subsequent request's file.
        const reason = reviewUnavailable.get(error?.code);
        if (reason && state.url) this.#reviewIssue(state, reason);
        else if (current()) {
          this.#reviewIssue(state, reason ?? 'Could not open this review. Check your connection and try again.',
            interruptedReview(error));
        }
      } finally {
        if (this.#exportState === state && state.pending) {
          clearTimeout(state.timer);
          state.pending = false;
          this.#reviewTimes();
          this.#reviewActions();
        }
      }
    }

    #updateEventFilter(all, selected, shown) {
      // Keep an explicit choice when its last event leaves the bounded history.
      // New arrivals must not silently switch the user to another receiver.
      const ids = new Set(all.map(row => row.source));
      if (selected) ids.add(selected);
      const hidden = !selected && ids.size < 2;
      this.$('event-filter').hidden = hidden;
      const options = hidden ? [] : [['', 'All receivers'], ...[...ids].sort().map(id => [id, id])];
      this.#select(this.$('event-receiver'), options, selected);
      this.$('events-all').hidden = !selected;
      const total = this.#fmt.num(all.length) + (all.length === 1 ? ' event' : ' events');
      this.#text('event-count', hidden ? '' : selected ? this.#fmt.num(shown) + ' of ' + total : total);
    }

    // Never change a button's destination between keydown and keyup.
    // When a shortcut disappears, Tab from the explanation to the new one.
    #eventNotice(message, action, setup = false) {
      const active = this.shadowRoot.activeElement;
      const focused = active?.closest('.event-actions');
      const visible = focused && reportInView(active);
      this.#text('rises-empty', message);
      this.$('events-sources').hidden = action !== 'sources';
      this.$('events-spectrum').hidden = action !== 'spectrum';
      this.$('events-settings').hidden = !setup;
      if (focused && message) {
        const target = active.hidden ? this.$('rises-empty') : active;
        if (target !== active) target.focus({ preventScroll: true });
        if (visible && !reportInView(target)) target.scrollIntoView?.({ block: 'center', behavior: 'instant' });
      }
    }

    #setEventWaiting(waiting) {
      const notice = this.$('events-wait');
      const picker = this.$('event-receiver');
      const reset = this.$('events-all');
      const empty = this.$('rises-empty');
      const active = this.shadowRoot.activeElement;
      this.$('rises-guide').hidden = waiting || this.$('rises-table').hidden;
      // Disabling a focused native select drops keyboard focus. Return it
      // only if the reader hasn't already moved on to another control.
      if (waiting) {
        notice.hidden = false;
        this.#reviewActions();
        if (picker.value !== this.#eventPages.receiver) {
          picker.value = this.#eventPages.receiver;
          this.#syncSelectLabel(picker);
        }
        if (active === picker || active === empty) notice.focus();
        picker.disabled = true;
        reset.setAttribute('aria-disabled', 'true');
      } else {
        picker.disabled = false;
        if (active === notice) picker.focus();
        notice.hidden = true;
        reset.removeAttribute('aria-disabled');
        this.#reviewActions();
      }
      empty.hidden = waiting || !this.$('rises-table').hidden;
      this.#eventPages.updateSteps();
    }

    #rises(data, online, sources, receiver = this.#eventPages.receiver) {
      if (!this.$('events-wait').hidden) this.#setEventWaiting(false);
      const available = online && Array.isArray(data.recent_rises);
      const all = available ? data.recent_rises : [];
      const picker = this.$('event-receiver');
      // Refresh the displayed page. A pending native choice must not
      // exclude an open review and revoke its download on the next poll.
      const selected = all.length ? receiver : '';
      const rows = selected ? all.filter(row => row.source === selected) : all;
      const showExport = !!this.#evidenceViewer && rows.some(hasEvidence);
      const message = !available ? 'Recent events are unavailable.' : rows.length ? '' :
        selected ? 'No saved events from this receiver.' : emptyEvents(data, sources);
      const action = !available || all.length ? null : data.feed_enabled === false ? 'sources' : 'spectrum';
      const setup = action === 'sources' && !!this.#evidenceViewer;
      const key = JSON.stringify([available, showExport, all, selected, message, action, setup]);
      if (this.#risesKey === key) {
        if (picker.value !== selected) picker.value = selected;
        return;
      }
      this.#risesKey = key;
      this.#eventPages.updatePreview(this.#evidenceViewer ? all : [], selected);
      const table = this.$('rises-table');
      const empty = this.$('rises-empty');
      const body = this.$('rises-rows');
      const headers = table.querySelectorAll('th');
      const active = this.shadowRoot.activeElement;
      const fromTable = table.contains(active);
      const filter = this.$('event-filter');
      const fromFilter = filter.contains(active);
      this.#updateEventFilter(all, selected, rows.length);
      const fromEmpty = active === empty || active?.closest('.event-actions');
      const fromRow = body.contains(active);
      const wasVisible = fromRow && reportInView(active, table);
      const clearExport = this.#exportState && (!showExport || !rows.some(row =>
        row.evidence_id === this.#exportState.id && sameRise(this.#exportState.row, row)));
      const lostReview = clearExport && this.#inReview(active);
      if (clearExport) this.#clearExport();
      this.$('evidence-tools').hidden = !showExport;
      this.$('evidence-column').hidden = !showExport;
      this.#text('rises-title', available && !all.length ? 'No events yet' : 'Power events');
      table.hidden = !rows.length;
      empty.hidden = !!rows.length;
      this.#eventNotice(message, action, setup);
      this.$('rises-guide').hidden = !rows.length;
      this.$('rises-limit').hidden = !rows.length;
      const { events, restoreFocus } = this.#eventPages.render(rows, showExport, headers, active);
      // A transport failure clears every visible label, row and download.
      // Only a successful history can confirm that the list is empty.
      this.#eventPages.replace(events, available ? selected : receiver, restoreFocus);
      if (showExport) this.#reviewActions();
      if (fromFilter && filter.hidden) (rows.length ? table : empty).focus({ preventScroll: true });
      else if (!rows.length && selected && (fromTable || lostReview)) picker.focus();
      else if (!rows.length && (fromTable || lostReview)) empty.focus({ preventScroll: true });
      else if (rows.length && (fromRow || fromEmpty || lostReview)) {
        const target = restoreFocus ?? table;
        if (target !== this.shadowRoot.activeElement) target.focus({ preventScroll: true });
        if (wasVisible && !reportInView(target, table)) target.scrollIntoView?.({ block: 'center', behavior: 'instant' });
      }
    }

    #visibleScanners() {
      return new Set(Array.from(this.$('coverage-rows').querySelectorAll('[data-review-scanner]:not([hidden])'),
        row => row.dataset.scannerAlias));
    }

    #reviewScanners() {
      const { group, kind, roster } = this.#reportFilters.scanners;
      if (!kind || this.$('scanner-review-open').closest('[hidden]') ||
          !this.#evidenceViewer || !this.#lastSnapshot) return;
      if (!this.#freshSnapshot()) return this.#holdReadings();
      const visible = this.#visibleScanners();
      const rows = receiverRows(this.#data.receiver_paths)?.filter(row =>
        row.kind === 'ble_scanner' && row.scope === 'ha' && visible.has(row.source));
      if (!rows?.length || rows.length > 16) return;
      // Keep formatted readings from one check. The live group can rotate.
      const coverage = scannerCoverage(this.#data.ble, kind, group);
      const readings = rows.map(row => scannerReadings(this.#fmt, row, true, coverage));
      if (rows.length > 2) {
        const items = rows.map((row, index) => {
          const values = readings[index];
          return {
            index, free: scannerSlots(row) && row.free_slots > 0,
            column: scannerColumn(row, values),
            card: scannerDisclosure(row, values),
          };
        });
        const sortable = items.some((item, index) => item.free && index > 0 && !items[index - 1].free);
        this.#scannerPair = { items, sortable };
        this.#orderScanners();
        this.#text('scanner-order-label', sortable ? 'Free slots first' : '');
        this.$('scanner-order').hidden = !sortable;
        this.$('scanner-pair-toggle').hidden = false;
      } else {
        const item = rows.length === 2
          ? scannerComparison(rows.map((row, index) => scannerColumn(row, readings[index])))
          : scannerArticle(rows[0], scannerDetails(rows[0], readings[0], true));
        this.$('scanner-review-rows').replaceChildren(item);
      }
      const title = rows.length === 2 ? 'Scanner comparison' : 'Scanner review';
      this.#text('scanner-review-title', group ? title + ' · ' + group.label : title);
      const partial = kind === 'partial' || group?.partial;
      this.#text('scanner-review-time', (partial ? 'Incomplete scanner list. ' : '') +
        'Snapshot from ' + this.#fmt.stamp(this.#data.at) + '.' +
        (this.#reportFilters.warning ? ' ' + this.#reportFilters.warning : ''));
      if (roster) this.#reviewRoster = scannerBaseline(roster, visible);
      this.$('path-live').hidden = true;
      this.$('scanner-review').hidden = false;
      this.$('scanner-review-close').focus({ preventScroll: true });
      this.$('coverage-title').scrollIntoView?.({ block: 'start' });
    }

    #orderScanners() {
      const { items } = this.#scannerPair;
      const freeFirst = this.$('scanner-free-first').checked;
      // Keep the DOM, keyboard order and both menus in sync. Reuse open details.
      items.sort((a, b) => freeFirst && a.free !== b.free ? (a.free ? -1 : 1) : a.index - b.index);
      this.$('scanner-review-rows').replaceChildren(...items.map(item => item.card));
      for (const id of ['scanner-first', 'scanner-second']) {
        this.$(id).replaceChildren(...items.map(({ column: { source, adapter } }) =>
          Object.assign(element('option', source.replace(/^BLE scanner /, 'Scanner ') + (adapter ? ' · ' + adapter : '')), { value: source })));
      }
    }

    #showScannerPair(open) {
      this.$('scanner-order').hidden = open || !this.#scannerPair?.sortable;
      this.$('scanner-pair').hidden = !open;
      this.$('scanner-review-rows').hidden = open;
      this.$('scanner-pair-toggle').setAttribute('aria-expanded', String(open));
      this.#text('scanner-pair-toggle', open ? 'Show scanner list' : 'Compare two scanners');
      const output = this.$('scanner-pair-result');
      if (!open) {
        output.replaceChildren();
        return;
      }
      const { items } = this.#scannerPair;
      const selected = this.#scannerPair.selected ??= items.slice(0, 2);
      for (const [index, id] of ['scanner-first', 'scanner-second'].entries()) {
        const control = this.$(id);
        for (const option of control.options) option.disabled = items[option.index] === selected[1 - index];
        control.selectedIndex = items.indexOf(selected[index]);
      }
      output.replaceChildren(scannerComparison(selected.map(item => item.column)));
    }

    #checkReviewRoster(roster) {
      const held = this.#reviewRoster;
      if (!held || !roster || !scannerListChanged(held, roster)) return;
      const { count } = roster;
      // A returning number may now belong to another scanner. Announce once per review.
      this.#reviewRoster = undefined;
      const detail = count === held.count ? '' : ' from ' + this.#fmt.num(held.count) +
        ' to ' + this.#fmt.num(count) + (count === 1 ? ' scanner' : ' scanners');
      this.#text('scanner-review-change', 'The live list changed' + detail + '. Scanner numbers can be reused.');
    }

    #closeScannerReview(restoreFocus = false) {
      if (this.$('scanner-review').hidden) return;
      this.$('scanner-review').hidden = true;
      if (this.#scannerPair) {
        this.#scannerPair = undefined;
        this.$('scanner-free-first').checked = false;
        this.#text('scanner-order-label', '');
        this.#showScannerPair(false);
        this.$('scanner-pair-toggle').hidden = true;
        this.$('scanner-first').replaceChildren();
        this.$('scanner-second').replaceChildren();
      }
      this.$('scanner-review-rows').replaceChildren();
      this.#text('scanner-review-title', '');
      this.#text('scanner-review-time', '');
      this.#reviewRoster = undefined;
      this.#text('scanner-review-change', '');
      this.$('path-live').hidden = false;
      if (restoreFocus) this.$(this.$('scanner-review-open').hidden ? 'path-filter' : 'scanner-review-open').focus();
    }

    #receiverPaths({ paths, options, radio, comparisons, scanners }, now, online, reportVisible) {
      const { group, review, emptyRoster } = online ? scanners : {};
      const kind = review && this.#fmt.stamp(now, this.#fmt.dated, '') ? review : undefined;
      const coverage = scannerCoverage(this.#data.ble, kind, group);
      const types = emptyRoster || (kind && kind !== 'partial' && !group?.partial) ? new Map() : undefined;
      const table = this.$('paths-table');
      const empty = this.$('paths-empty');
      const active = this.shadowRoot.activeElement;
      const radioKey = table.contains(active) && active.dataset.radioKey;
      const sensorAction = table.contains(active) && active.classList.contains('sensor-action');
      const actionSource = sensorAction && active.closest('tr').dataset.signalAlias;
      const selected = table.querySelector('[data-signal-alias][aria-current]');
      const selectedOutage = this.#meshWarnings.selectedKey;
      const restoreSignal = !sensorAction && selected?.contains(active);
      const timeFocus = table.contains(active) && active.classList.contains('signal-time-toggle')
        ? active.closest('tr').dataset.currentSignal : null;
      const expanded = table.querySelectorAll('tr[data-times-open]:not([aria-current])');
      const rows = paths ?? [];
      const emptyText = !this.#evidenceViewer ? 'Only administrators can view source status.'
        : !online ? 'Source status is unavailable.'
        : !paths ? 'The panel couldn’t read the source list. Try Refresh.'
        : 'No sources yet.';
      const tools = this.$('path-tools');
      const filter = this.$('path-filter');
      const searchable = !!rows.length || (!!paths && online && this.#evidenceViewer && this.#reportFilters.keepSearch());
      tools.toggleAttribute('hidden', !searchable);
      empty.toggleAttribute('hidden', searchable);
      this.#text('paths-empty', searchable ? '' : emptyText);
      this.#reportRows.update(rows, {
        options, radio, comparisons, now, kind, group, coverage,
        signalRevision: this.#data.receiver_paths?.signal_revision,
        scannerRevision: this.#data.ble.scanner_revision,
      }, active);
      this.$('ble-signal-gap-link').hidden = this.$('ble-signal-coverage').hidden || !table.querySelector('[data-scanner-gap]');
      if (types) {
        for (const row of rows) {
          if (row.kind === 'ble_scanner' && row.scope === 'ha' && row.source) {
            types.set(row.source, scannerTypes.get(row.scanner_type));
          }
        }
      }
      // The live list can start or stop rotating while the user reads a snapshot.
      // Only a valid, complete registration list can confirm a change.
      const roster = types ? {
        count: this.#data.ble.scanners,
        revision: observationRevision(this.#data.ble.scanner_revision),
        grouped: !!group, types,
      } : undefined;
      if (!kind) this.#closeScannerReview();
      else this.#checkReviewRoster(roster);
      const sameOutage = selectedOutage && this.#meshWarnings.report(selectedOutage);
      if (sameOutage) sameOutage.setAttribute('aria-current', 'true');
      this.#reportFilters.refresh({ group, kind, roster });
      if (sameOutage?.hidden) sameOutage.removeAttribute('aria-current');
      const fallback = !searchable ? empty : table.hidden ? filter : table;
      this.#reportRows.restoreTimes(expanded);
      if (selected) {
        const same = this.#reportRows.signal(selected.dataset.signalAlias, selected.hasAttribute('data-signal-gap'));
        const back = !same || same.hidden ? null : this.#markSignalRow(same);
        if (!back) this.#signalOrigin = undefined;
        if (restoreSignal) {
          restoreReportFocus(back && active === selected ? same : back, fallback, table, reportVisible);
          return;
        }
      }
      if (sensorAction) {
        const same = !active.hidden && active.closest('tr')?.dataset.signalAlias === actionSource;
        restoreReportFocus(same ? active : null, fallback, table, reportVisible);
      } else if (timeFocus) {
        const row = this.#reportRows.signal(timeFocus);
        const same = row && !row.hidden ? row.querySelector('.signal-time-toggle') : null;
        restoreReportFocus(same, fallback, table, reportVisible);
      } else if (radioKey) {
        restoreReportFocus(visibleRadioButton(table, radioKey), fallback, table, reportVisible);
      } else if (active === this.$('scanner-search-dismiss') && active.hidden) {
        (searchable ? filter : empty).focus({ preventScroll: true });
      } else if (searchable ? active === empty : table.contains(active) || tools.contains(active)) {
        fallback.focus({ preventScroll: true });
        if (reportVisible && !reportInView(fallback)) fallback.scrollIntoView?.({ block: 'center', behavior: 'instant' });
      } else if (table.hidden && table.contains(active)) filter.focus();
    }

    #chooseSurvey(source) {
      const select = this.$('sweep-source');
      select.value = source;
      this.#syncSelectLabel(select);
      select.focus({ preventScroll: true });
      this.#selectionRevision++;
      this.#sweepSource = source;
      this.#showStatus();
      this.#survey = new SurveySelection();
      this.#offerReceiver('survey');
      this.#clearSurvey();
      this.#text('sweep-empty', 'Requesting survey data…');
      this.$('sweep-empty').hidden = false;
      this.$('sweep-body').hidden = true;
      this.$('sweep-band-control').hidden = true;
      this.#refresh();
    }

    #sweep(data, online) {
      const sources = data.sweep_sources ?? [];
      // A pinned receiver must never be replaced by another source on eviction.
      const pinned = online ? this.#sweepSource : '';
      const options = receiverOptions(sources, pinned);
      this.$('sweep-source-control').hidden = !options.length;
      this.#select(this.$('sweep-source'), [['', 'Newest survey'], ...options], pinned);
      const view = data.sweep;
      this.$('sweep-body').hidden = !view;
      this.$('sweep-empty').hidden = !!view;
      this.$('sweep-band-control').hidden = !view || view.bands_hz.length < 2;
      if (!view) {
        const recovery = surveyRecovery(sources, pinned, data.feed_enabled, this.#fmt);
        this.#text('sweep-empty', recovery.message);
        this.#offerReceiver('survey', this.#view === 'survey' ? recovery.alternative : undefined);
        return;
      }
      this.#offerReceiver('survey');
      this.#survey.update(view);
      const bands = view.bands_hz.map(([lo, hi], index) => [String(index), `${this.#fmt.mhz(lo)} – ${this.#fmt.mhz(hi)}`]);
      this.#select(this.$('sweep-band'), [['', 'All measured ranges'], ...bands], this.#survey.band);
      if (view.backend === 'ath9k_ht40_lower' || view.backend === 'ath9k_ht40_upper') {
        this.#text('sweep-unit', 'dB relative to the strongest bin in this half only. Frequency in MHz. Center and two adjacent bins omitted. Zero codes shown at −120 dB.');
        return;
      }
      const chipset = view.backend === 'ath9k_fft' || view.backend === 'ath10k_fft';
      this.#text('sweep-unit', chipset ? 'dB relative to the strongest bin in this sample. Frequency in MHz.' : powerCaption(view.unit));
    }

    #wideband(view, toggled = false) {
      const selection = this.#survey;
      const scope = selection.window(this.#fmt, view);
      const { selected, lo, hi, segments, bins, first, last, peak, peakIndex, covered, gaps, range, coverage, isolated } = scope;
      this.#surveyCleared = false;
      this.#text('sweep-resolution', scope.resolution);
      const back = this.$('sweep-back');
      const power = this.#fmt.num(peak.db) + ' ' + view.unit;
      const frequency = 'at ' + this.#fmt.mhz(peak.hz);
      const peakText = power + ' ' + frequency;
      this.#text('sweep-width', this.#fmt.mhz(covered));
      this.#text('sweep-span', this.#fmt.mhz(hi - lo));
      const focused = this.shadowRoot.activeElement;
      const target = (...parts) => JSON.stringify([view.id, view.backend, view.unit, ...parts]);
      const segmentTarget = (segment, action) => {
        const [start, end, , values] = scope.available[segment];
        return target(start, end, values.length, action);
      };
      const peakValue = this.#surveyActions.bind(this.$('sweep-peak'), segmentTarget(peak.segment, peak.position));
      if (peakValue.textContent !== peakText) {
        peakValue.replaceChildren(element('span', power), ' ', element('span', frequency));
        peakValue.setAttribute('aria-label', peakText + ', move to the peak in this view');
      }
      this.#text('sweep-bins', this.#fmt.num(bins.length));
      measurementText(this.$('sweep-range'), range, ' – ');
      this.#text('sweep-coverage', coverage);
      const { format: clock } = this.#fmt.historyClock(first, last, this.#data.at);
      const period = first === last ? clock(last) : `${clock(first)} to ${clock(last)}`;
      measurementText(this.$('sweep-time'), [
        `${view.id} · ${surveyName(view.backend)}`, 'Measured ' + period, age(last, this.#data.at, 'Newest sample'),
      ], '\n');
      const slider = this.$('sweep-bin');
      slider.max = String(bins.length - 1);
      this.$('sweep-guide').hidden = false;
      this.#text('sweep-guide', scope.overlap && !isolated
        ? 'Select a line where readings overlap, or use the slider. '
        : 'Select a frequency on the chart or slider. ');
      this.$('sweep-overlap').hidden = !scope.overlap;
      const chart = this.$('sweep-chart');
      chart.setAttribute('aria-label', `${surveyName(view.backend)}. ${range.join(' – ')}. ${coverage}. Peak ${peakText}. Inspect each reading with the frequency slider.`);
      const g = geometry(chart, 184);
      const floor = Math.floor(scope.lowest / 5) * 5 - 5;
      const ceiling = Math.max(floor + 10, Math.ceil(peak.db / 5) * 5 + 5);
      const x = hz => xAt(g, (hz - lo) / (hi - lo));
      const y = value => yAt(g, (value - floor) / (ceiling - floor));
      chart.replaceChildren();
      grid(chart, g, f => this.#fmt.num(floor + f * (ceiling - floor)), f => this.#fmt.shortFreq(lo + f * (hi - lo)));
      this.$('sweep-gaps').hidden = !gaps;
      if (gaps) {
        const pattern = svg('pattern', { id: 'survey-hatch', width: 7, height: 7, patternUnits: 'userSpaceOnUse' });
        pattern.append(svg('path', { d: 'M0 7L7 0', stroke: 'currentColor', opacity: .32 }));
        const missing = view.bands_hz.slice(1).map(([start], i) =>
          `M${x(view.bands_hz[i][1])} ${g.t}H${x(start)}V${g.b}H${x(view.bands_hz[i][1])}Z`).join('');
        chart.append(pattern, svg('path', { class: 'sweep-gap', d: missing }));
      }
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
      const guide = svg('line', { class: 'cursor', y1: g.t, y2: g.b });
      const dot = svg('circle', { class: 'trend-point', r: 4.5 });
      chart.append(guide, dot);
      const gapEdges = index => index && index <= gaps
        ? [view.bands_hz[index - 1][1], view.bands_hz[index][0]] : null;
      const showGap = (index, deliberate = true) => {
        selection.markGap(view.bands_hz, index);
        chart.querySelector('.gap-marker')?.remove();
        const destination = gaps ? target(gapEdges(index), gapEdges(index + 1)) : null;
        const button = this.#surveyActions.bind(this.$('sweep-gap-next'), destination, deliberate);
        button.onclick = gaps ? event => {
          if (this.#currentReading(event.currentTarget)) showGap((selection.gap + 1) % (gaps + 1));
        } : null;
        this.#text('sweep-gap-next', !index ? 'Show gap' : index < gaps ? 'Next gap' : 'Clear gap');
        if (!index) {
          this.#text('sweep-gap-key', gaps ? 'Stripes mark gaps.' : '');
          return;
        }
        const from = view.bands_hz[index - 1][1], to = view.bands_hz[index][0];
        chart.append(svg('rect', {
          class: 'gap-marker', x: x(from), y: g.t, width: x(to) - x(from), height: g.b - g.t,
        }));
        measurementText(this.$('sweep-gap-key'), [
          gaps > 1 ? `Gap ${index} of ${gaps}` : 'No readings',
          `${this.#fmt.shortFreq(from)}–${this.#fmt.mhz(to)}`, 'Cursor unchanged',
        ], ' ');
      };
      showGap(selection.gap, false);
      plotTarget(chart, g);
      chart.onclick = event => {
        if (!this.#currentReading(chart)) return;
        const point = plotPoint(event);
        if (!point) return;
        const hz = lo + point.x * (hi - lo);
        const db = ceiling - point.y * (ceiling - floor);
        const index = surveyIndex(scope, hz, db, selection.index);
        if (index < 0) {
          const next = view.bands_hz.findIndex(([start]) => start > hz);
          if (gaps && next > 0) showGap(next);
          return;
        }
        selection.previous = undefined;
        selectReading(index);
      };
      slider.oninput = () => {
        if (!this.#currentReading(slider)) {
          slider.value = String(selection.index);
          return;
        }
        selection.previous = undefined;
        selectReading(Number(slider.value), false);
      };
      const showReading = (deliberate = true) => {
        const index = selection.index;
        if (Number(slider.value) !== index) slider.value = String(index);
        const { hz, db, at, widthLabel, segment } = bins[index];
        const [start, end] = scope.available[segment];
        const destination = scope.overlap ? segmentTarget(segment, isolated) : null;
        const button = this.#surveyActions.bind(this.$('sweep-isolate'), destination, deliberate);
        this.#text('sweep-isolate', isolated ? 'Show all segments' : 'Isolate segment');
        button.onclick = !scope.overlap ? null : event => {
          if (!this.#currentReading(event.currentTarget)) return;
          selection.toggleSegment();
          this.#wideband(view, true);
        };
        const part = scope.overlap ? `Segment ${segment + 1} of ${scope.available.length}` : '';
        measurementText(this.$('sweep-segment'), scope.overlap ? [
          isolated ? 'Isolated segment' : 'Selected segment',
          `${this.#fmt.mhz(start)} – ${this.#fmt.mhz(end)}`,
        ] : [], '\n');
        const frequency = this.#fmt.mhz(hz);
        const description = chartReading(this.$('sweep-reading'), frequency, [
          `${index + 1} of ${bins.length}`, frequency, `${this.#fmt.num(db)} ${view.unit}`,
          widthLabel + ' wide', clock(at), part,
        ]);
        slider.setAttribute('aria-valuetext', description);
        guide.setAttribute('x1', x(hz));
        guide.setAttribute('x2', x(hz));
        dot.setAttribute('cx', x(hz));
        dot.setAttribute('cy', y(db));
      };
      const showReturn = () => {
        const previous = selection.previous?.from;
        back.hidden = !previous;
        if (!previous) return this.#text('sweep-back', '');
        const label = ['Back to ' + this.#fmt.mhz(previous.hz)];
        if (scope.overlap && !isolated) label.push('in segment ' + this.#fmt.num(previous.segment + 1));
        measurementText(back, label, ' ');
      };
      const selectReading = (index, focus = true) => {
        if (selection.gap) showGap(0);
        selection.move(scope, index);
        showReading();
        showReturn();
        if (focus) focusChartCursor(slider);
      };
      peakValue.onclick = () => {
        if (!this.#currentReading(peakValue)) return;
        selection.remember(view, scope);
        selectReading(peakIndex);
      };
      back.onclick = () => {
        if (!selection.previous || !this.#currentReading(back)) return;
        const { index } = selection.previous;
        selection.previous = undefined;
        selectReading(index);
      };
      showReturn();
      showReading(toggled);
      if (this.#surveyActions.retired(focused)) focusChartCursor(slider);
    }

    #draw({ keepSample = false } = {}) {
      if (!this.#data || this.$('readings').hidden) return;
      const frame = this.#data.power;
      if (frame && !this.$('rf-body').hidden) {
        this.#trace(frame);
        this.#heat(frame);
        this.#cursor();
      } else this.#clearPower();
      if (this.#data.sweep && !this.$('sweep-body').hidden) this.#wideband(this.#data.sweep);
      else this.#clearSurvey();
      this.#drawEvent?.();
      this.#trend(this.#data.trends);
      this.#bluetoothHistory();
      // Skip the static illustration during routine snapshot refreshes.
      if (!keepSample) this.#sample.draw();
    }

    #clearPower() {
      // Undefined needs initial cleanup, null marks an already cleared chart.
      if (this.#lastSource === null) return;
      this.$('trace-guide').hidden = true;
      this.$('trace').replaceChildren();
      this.$('waterfall').replaceChildren();
      this.$('heat-scale').replaceChildren();
      this.#pinnedTime = '';
      this.#cursorBin = 0;
      this.$('heat-report').replaceChildren();
      this.#text('heat-reading', '');
      this.#text('heat-change', '');
      this.$('heat-change').hidden = true;
      this.$('heat-latest').disabled = true;
      this.#heatGaps = [];
      this.$('heat-gaps').hidden = true;
      this.#text('heat-gap-count', '');
      this.#heatClock = undefined;
      this.#heatTime();
      const bin = this.$('bin');
      bin.max = bin.value = '0';
      bin.removeAttribute('aria-valuetext');
      this.$('peak-control').hidden = true;
      this.$('peak-jump').removeAttribute('aria-label');
      showBaselineProgress(this.$('baseline-status'), null);
      this.#traceReference = null;
      this.#liveMarker.reset();
      this.$('trace-baseline').hidden = true;
      this.#lastSource = null;
      for (const id of ['cursor-value', 'baseline-note', 'capture-summary', 'peak', 'peak-freq', 'bin-size', 'baseline-status', 'rf-unit']) this.#text(id, '');
    }

    #clearSurvey() {
      if (this.#surveyCleared) return;
      this.#surveyCleared = true;
      this.#surveyActions.clear();
      this.#survey.clear();
      this.$('sweep-chart').replaceChildren();
      this.$('sweep-chart').removeAttribute('aria-label');
      this.$('sweep-chart').onclick = null;
      this.$('sweep-gap-next').onclick = null;
      this.$('sweep-guide').hidden = true;
      this.#text('sweep-guide', '');
      this.#text('sweep-gap-key', '');
      this.$('sweep-bin').oninput = null;
      this.$('sweep-bin').max = '0';
      this.$('sweep-bin').value = '0';
      this.$('sweep-band').replaceChildren();
      this.#syncSelectLabel(this.$('sweep-band'));
      this.$('sweep-bin').removeAttribute('aria-valuetext');
      this.$('sweep-peak').onclick = null;
      this.$('sweep-peak').removeAttribute('aria-label');
      this.$('sweep-back').onclick = null;
      this.$('sweep-back').hidden = true;
      this.#text('sweep-back', '');
      this.$('sweep-isolate').onclick = null;
      this.$('sweep-overlap').hidden = true;
      this.#text('sweep-segment', '');
      for (const id of ['reading', 'range', 'coverage', 'time', 'width', 'span', 'bins', 'peak', 'unit', 'resolution']) this.#text('sweep-' + id, '');
    }

    #trace(frame) {
      const chart = this.$('trace');
      this.$('peak-toggle').checked = this.#showPeaks;
      const hold = this.#showPeaks ? frame.peak_hold_db : null;
      const baseline = traceBaseline(frame);
      this.$('trace-baseline').hidden = !baseline;
      const g = drawPowerTrace(this.#fmt, chart, frame, baseline, hold);
      this.#traceReference = baseline;
      plotTarget(chart, g);
      this.#liveMarker.update(frame, g);
    }

    #heat(frame) {
      const chart = this.$('waterfall');
      const g = powerGeometry(chart, 156);
      const rows = frame.waterfall.slice().reverse();
      this.#heatGaps = waterfallGapTimes(frame, rows);
      const report = this.$('heat-report');
      const pinned = this.#pinnedTime;
      this.#heatClock = this.#fmt.historyClock(rows.at(-1)?.at, rows[0]?.at, this.#data.at).format;
      const options = rows.map((row, i) => [String(row.at), `${i + 1} · ${this.#heatClock(row.at)}`]);
      if (pinned && !options.some(([id]) => id === pinned)) options.unshift([pinned, 'Report expired']);
      this.#select(report, [['', 'Follow latest'], ...options], pinned);
      const hi = Math.ceil(Math.max(...rows.map(row => Math.max(...row.values_db))) / 5) * 5;
      const lo = hi - 50;
      const columns = Math.min(frame.values_db.length, MAX_HEAT_COLUMNS);
      const dx = (g.r - g.l) / columns;
      const dy = (g.b - g.t) / rows.length;
      chart.replaceChildren(...waterfallPaths(rows, columns, g, lo, hi));
      plotTarget(chart, g);
      for (const [j, row] of rows.entries()) {
        if (!this.#heatGaps.includes(row.at)) continue;
        const y = g.t + (j + 1) * dy;
        const attrs = { x1: g.l, x2: g.r, y1: y, y2: y };
        chart.append(svg('line', { ...attrs, class: 'capture-gap-back' }));
        const gap = svg('line', { ...attrs, class: 'capture-gap' });
        gap.append(svg('title', {}, this.#fmt.gapText(row.missing_before)));
        chart.append(gap);
      }
      const n = frame.values_db.length - 1;
      horizontalAxis(chart, g, f => this.#fmt.shortFreq(frame.start_hz + frame.step_hz * n * f));
      for (const [i, row] of rows.entries()) {
        if (i !== 0 && (i !== rows.length - 1 || rows.length < 4)) continue;
        const label = age(row.at, this.#data.at, '', { axis: true });
        const split = g.wrapAge ? label.lastIndexOf(' ') : -1;
        const line = split > 0 ? Math.ceil(g.font * 1.2) : 0;
        const x = g.l - 5;
        const y = i === 0 ? g.t + g.font : g.b - g.font / 4 - line;
        const text = svg('text', { x, y, 'text-anchor': 'end', 'data-age': '',
          'aria-label': age(row.at, this.#data.at) }, line ? label.slice(0, split) : label);
        if (line) text.append(svg('tspan', { x, dy: line }, label.slice(split)));
        chart.append(text);
      }
      chart.append(svg('line', { class: 'cursor', style: 'stroke:#fff', y1: g.t, y2: g.b, 'data-axis': `${g.l + dx / 2},${g.r - dx / 2}`, 'data-columns': columns }));
      chart.append(svg('circle', { id: 'heat-point', r: 4, stroke: '#132544', 'stroke-width': 2, fill: '#fff',
        'data-top': g.t, 'data-height': dy, display: 'none' }));
      const key = element('span', '');
      key.className = 'heat-key';
      key.setAttribute('aria-hidden', 'true');
      for (const color of palette) { const block = element('i', ''); block.style.backgroundColor = color; key.append(block); }
      this.$('heat-scale').replaceChildren(element('span', this.#fmt.num(lo)), key, element('span', `${this.#fmt.num(hi)} ${frame.unit}`));
    }

    #pickPower(event) {
      const frame = this.#data?.power;
      if (!frame || !this.#currentReading(event.currentTarget)) return;
      const point = plotPoint(event);
      if (!point) return;
      const bin = this.$('bin');
      const report = this.$('heat-report');
      const waterfall = event.currentTarget === this.$('waterfall');
      if (waterfall) {
        const rows = frame.waterfall;
        const columns = Math.min(frame.values_db.length, MAX_HEAT_COLUMNS);
        const column = Math.min(columns - 1, Math.floor(point.x * columns));
        const fromTop = Math.min(rows.length - 1, Math.floor(point.y * rows.length));
        const row = rows[rows.length - 1 - fromTop];
        if (!row) return;
        this.#pinnedTime = String(row.at);
        this.#cursor(columnPeak(row.values_db, column, columns));
        report.focus({ preventScroll: true });
        this.$('heat-inspector').scrollIntoView?.({ block: 'nearest' });
      } else {
        this.#cursor(traceIndex(point, frame));
        focusChartCursor(bin);
      }
    }

    #cursor(i = this.#cursorBin) {
      const f = this.#data?.power;
      if (!f || this.$('rf-body').hidden) return;
      const bin = this.$('bin');
      this.#cursorBin = i;
      if (Number(bin.value) !== i) bin.value = String(i);
      const report = this.$('heat-report');
      if (report.value !== this.#pinnedTime) report.value = this.#pinnedTime;
      const peak = this.#showPeaks && f.peak_hold_db ? `peak ${this.#fmt.num(f.peak_hold_db[i])} ${f.unit}` : '';
      const comparison = baselineComparison(this.#fmt, f.values_db[i], this.#traceReference?.[i]);
      const frequency = this.#fmt.mhz(f.start_hz + f.step_hz * i);
      const text = chartReading(this.$('cursor-value'), frequency, [
        this.#pinnedTime ? 'Latest' : '', frequency, `mean ${this.#fmt.num(f.values_db[i])} ${f.unit}`, comparison, peak,
      ]);
      bin.setAttribute('aria-valuetext', text + this.#liveMarker.describe(i));
      for (const line of this.$('rf-body').querySelectorAll('line.cursor')) {
        const bins = f.values_db.length;
        const columns = Number(line.dataset.columns);
        // Invert the heatmap's half-open floor boundaries for this bin.
        const column = columns ? Math.ceil((i + 1) * columns / bins) - 1 : i;
        const fraction = column / ((columns || bins) - 1);
        const x = moveCursor(line, fraction);
        if (columns) this.#inspectHeat(f, i, x, column, columns);
      }
    }

    #heatTime(at) {
      const time = this.$('heat-at');
      const text = Number.isFinite(at) ? this.#heatClock(at) : '';
      // Keep long dates and fractional seconds readable outside the native picker.
      time.hidden = !text || text === '—' || text === this.#fmt.time(at);
      this.#text('heat-at', time.hidden ? '' : text);
      if (time.hidden) time.removeAttribute('datetime');
      else time.dateTime = new Date(at * 1000).toISOString();
    }

    #inspectHeat(frame, bin, x, column, columns) {
      const pinned = this.#pinnedTime;
      const rows = frame.waterfall;
      const index = pinned ? rows.findIndex(row => String(row.at) === pinned) : rows.length - 1;
      const point = this.$('heat-point');
      const row = rows[index];
      this.$('heat-latest').disabled = !pinned;
      this.#heatTime(row?.at);
      const gaps = this.#heatGaps;
      const gap = gaps.indexOf(row?.at);
      const selectedGap = !!pinned && gap >= 0;
      this.$('heat-gaps').hidden = !gaps.length;
      this.$('heat-gap-next').disabled = gaps.length === 1 && selectedGap;
      this.#text('heat-gap-next', selectedGap && gaps.length > 1 ? 'Next gap' : 'Show gap');
      this.#text('heat-gap-count', !gaps.length ? '' : gaps.length === 1 ? '1 gap in view'
        : selectedGap ? `Gap ${gap + 1} of ${gaps.length}` : `${gaps.length} gaps in view`);
      const change = pinned ? waterfallChange(this.#fmt, frame, row, bin) : '';
      const between = change && gaps.filter(at => at > row.at).length;
      this.#text('heat-change', between ? `${change} · ${between} ${between === 1 ? 'gap' : 'gaps'} since this report` : change);
      this.$('heat-change').hidden = !change;
      if (!row) {
        point.setAttribute('display', 'none');
        this.#text('heat-reading', 'This report left the history. Choose another time or select Show latest.');
        return;
      }
      point.setAttribute('cx', x);
      point.setAttribute('cy', Number(point.dataset.top) + (rows.length - index - .5) * Number(point.dataset.height));
      point.removeAttribute('display');
      const hz = frame.start_hz + frame.step_hz * bin;
      const bins = row.values_db.length;
      const mean = row.values_db[bin];
      const frequency = this.#fmt.mhz(hz);
      const parts = [age(row.at, this.#data.at), frequency, `mean ${this.#fmt.num(mean)} ${frame.unit}`];
      if (columnStart(column + 1, bins, columns) - columnStart(column, bins, columns) > 1) {
        const highest = columnPower(row.values_db, column, columns);
        if (mean === highest) parts.push('strongest in this column');
        else if (this.#fmt.num(mean) === this.#fmt.num(highest)) parts.push('less than ' + this.#fmt.num(.1) + ' dB below the strongest bin');
        else parts.push(`column max ${this.#fmt.num(highest)} ${frame.unit}`);
      }
      if (gap >= 0) parts.push(this.#fmt.gapText(row.missing_before) + ' before this report');
      chartReading(this.$('heat-reading'), frequency, parts);
    }

    #updateStamp(id, clock, first, second) {
      const at = this.#data?.at;
      // Match the status strip's seconds unless a selected check shares one.
      const seconds = Math.floor(at);
      const updated = clock && Number.isFinite(at)
        ? clock.format(seconds === Math.floor(first) || seconds === Math.floor(second) ? at : seconds) : '';
      this.$(id).hidden = !clock;
      this.#text(id, !clock ? '' : updated ? 'Updated ' + updated : 'Latest update');
      return updated;
    }

    // Bluetooth and mesh have independent cursors above the same reports.
    #reportTime() {
      const first = this.#signals.selectedAt;
      const second = this.#meshHistory.selectedAt;
      const clock = first === undefined && second === undefined ? null
        : this.#fmt.historyClock(first ?? second, second ?? first, this.#data?.at);
      this.#updateStamp('reports-update', clock, first, second);
    }

    // The slider only moves through activity counts. The reports around it
    // still follow the snapshot, which can arrive between two chart checks.
    #activityScope(clock, selectedAt) {
      const historical = !!clock;
      const slider = this.$('trend-cursor');
      this.$('trend-body').toggleAttribute('data-historical', historical);
      if (historical) slider.setAttribute('aria-describedby', 'trend-scope');
      else slider.removeAttribute('aria-describedby');
      const updated = this.#updateStamp('roster-update', clock, selectedAt);
      const preview = historical && ['sensor-preview', 'noise-preview', 'overview-wifi-plot']
        .some(id => !this.$(id).hidden);
      this.$('preview-update').hidden = !preview;
      this.#text('preview-clock', preview ? updated : '');
    }

    #trend(rows) {
      const valid = rows.some(hasActivity);
      const lines = this.$('trend-lines');
      const body = this.$('trend-body');
      const chart = this.$('trend');
      const wifi = rows.some(row => Number.isFinite(row.wifi));
      const bluetooth = rows.some(row => Number.isFinite(row.ble));
      const canChoose = rows.length > 1 && wifi && bluetooth;
      lines.hidden = !canChoose;
      if (!canChoose) lines.querySelector('[value="both"]').checked = true;
      const choice = !wifi ? 'ble' : !bluetooth ? 'wifi' : lines.querySelector(':checked').value;
      const compare = choice === 'ble' && rows.some(partialCoverage);
      // Draw the dashed total on top so equal counts still show both patterns.
      const series = compare ? [signalActivity, bleActivity] :
        choice === 'both' ? [wifiActivity, bleActivity] : [choice === 'wifi' ? wifiActivity : bleActivity];
      if (series.length === 1) body.dataset.single = choice;
      else delete body.dataset.single;
      body.toggleAttribute('data-bluetooth', !series.includes(wifiActivity));
      const name = compare ? 'Bluetooth addresses and addresses with signal strength' :
        choice === 'both' ? 'Wi-Fi and Bluetooth observation counts' :
        choice === 'wifi' ? 'Saved Wi-Fi result counts' : 'Bluetooth address counts';
      chart.setAttribute('aria-label', name + ' over time.');
      chart.setAttribute('aria-describedby', 'trend-note');
      const mesh = this.$('mesh-preview');
      const sensorOnly = !valid && !this.$('sensor-preview').hidden;
      const setup = !this.$('setup-preview').hidden;
      const radio = this.$('radio-preview');
      this.$('trend-empty').hidden = valid || sensorOnly || !mesh.hidden || setup || !radio.hidden;
      this.$('trend-note').hidden = !this.$('trend-empty').hidden;
      // When there's no history, lead with a current reading before explaining the gap.
      const showPreview = !this.$('trend-empty').hidden;
      const noiseOnly = showPreview && !this.$('noise-preview').hidden;
      const linkOnly = showPreview && !noiseOnly && !this.$('link-preview').hidden;
      this.$('link-preview').dataset.primary = String(linkOnly);
      const wifiOnly = showPreview && !noiseOnly && !linkOnly && !this.$('overview-wifi-plot').hidden;
      for (const [id, label, primary] of [
        ['sensor-preview', 'sensor-title', sensorOnly],
        ['noise-preview', 'noise-title', noiseOnly],
        ['overview-wifi-plot', 'overview-wifi-title', wifiOnly],
      ]) {
        const preview = this.$(id);
        preview.dataset.primary = String(primary);
        this.$(label).hidden = primary;
        preview.setAttribute('aria-labelledby', primary ? 'trend-title' : label);
      }
      if (!radio.hidden) {
        this.#text('trend-title', 'Radio details');
        body.hidden = true;
        return this.#activity.clear();
      }
      if (setup || !mesh.hidden) {
        this.#text('trend-title', setup ? 'Integration status' : 'Device diagnostics');
        const note = setup ? this.$('setup-preview').dataset.notice
          : 'Readings can be older than the last check. These reports don’t show live spectrum power.';
        this.$('trend-note').hidden = !note;
        this.#text('trend-note', note);
        body.hidden = true;
        return this.#activity.clear();
      }
      const setupOnly = showPreview && !noiseOnly && !linkOnly && !wifiOnly &&
        (!this.$('sensor-outages').hidden || this.$('trend-empty').contains(this.$('overview-wifi-settings')));
      if (sensorOnly) this.$('trend-note').hidden = true;
      this.$('trend-empty').toggleAttribute('data-setup', setupOnly);
      this.$('trend-empty-title').hidden = setupOnly || linkOnly;
      this.#text('trend-title', sensorOnly ? 'Signal strength'
        : noiseOnly ? this.$('noise-title').textContent
        : linkOnly ? 'Wi-Fi link'
        : wifiOnly ? this.$('overview-wifi-title').textContent
        : setupOnly ? this.$('trend-empty-title').textContent : 'Nearby activity');
      body.hidden = !valid;
      if (!valid) {
        this.#text('trend-note', '');
        return this.#activity.clear();
      }
      // Keep every check on the time axis, including gaps in the selected line.
      const plotted = compare ? rows.map(row => validCoverage(row) ? row : { ...row, ble_signals: null }) : rows;
      const { notes, gaps } = activityCoverage(this.#fmt, plotted, series);
      measurementText(this.$('trend-note'), notes, ' ');
      let peak = 4;
      for (const { key } of series) {
        for (const row of plotted) if (Number.isFinite(row[key])) peak = Math.max(peak, row[key]);
      }
      this.#activity.draw(plotted, 0, Math.ceil(peak / 4) * 4, chart.clientWidth < 400 ? 208 : 252, series, this.#data.at, gaps);
    }

    #bluetoothStats(ble) {
      const current = ble.state === 'fresh';
      const waiting = ble.state === 'waiting';
      const showScanners = current || waiting || ble.state === 'partial';
      const count = bluetoothAddressCount(ble);
      const hasSignal = current && count > 0 && !missingBluetoothStrength(ble);
      const readings = [
        ['ble-count', count],
        ['ble-scanners', showScanners ? ble.scanners : null],
        ['ble-median', hasSignal ? ble.median_dbm : null, ' dBm'],
        ['ble-peak', hasSignal ? ble.strongest_dbm : null, ' dBm'],
      ];
      let visible = false;
      for (const [id, value, unit = ''] of readings) {
        const present = Number.isFinite(value);
        this.$(id).parentElement.hidden = !present;
        this.#text(id, present ? this.#fmt.num(value) + unit : '—');
        visible ||= present;
      }
      this.$('ble-stats').hidden = !visible;
      const tx = this.#evidenceViewer && advertiserPower(ble);
      this.$('ble-tx-summary').hidden = !tx;
      this.#text('ble-tx-value', !tx ? '' : tx.min_dbm === tx.max_dbm
        ? this.#fmt.dbm(tx.min_dbm)
        : this.#fmt.num(tx.min_dbm) + ' to ' + this.#fmt.dbm(tx.max_dbm));
      this.#text('ble-tx-note', !tx ? '' : ble.count === 1
        ? 'This saved value may be older than the report.'
        : 'Saved for ' + this.#fmt.num(tx.count) + ' of ' + this.#fmt.num(ble.count) +
          ' addresses. Power levels may be older than the reports.');
      const coverage = this.$('ble-signal-coverage');
      const partial = current && boundedInt(ble.count, 1, 2048) && boundedInt(ble.signal_count, 0, ble.count - 1);
      coverage.hidden = !partial;
      coverage.textContent = !partial ? '' : ble.signal_count === 0
        ? (ble.count === 1 ? 'No signal reading for this address.' : 'No signal readings for these addresses.')
        : 'Signal readings for ' + this.#fmt.num(ble.signal_count) + ' of ' + this.#fmt.num(ble.count) + ' addresses.';
    }

    #bluetoothHistory() {
      const rows = this.#evidenceViewer ? bluetoothIntervals(this.#data) : [];
      const readings = rows.filter(row => row.count);
      const note = this.$('ble-history-note');
      this.$('ble-history').hidden = !readings.length;
      note.hidden = !this.#evidenceViewer || !['fresh', 'waiting'].includes(this.#data.ble.state) ||
        (!readings.length && missingBluetoothStrength(this.#data.ble));
      note.textContent = note.hidden ? '' : readings.length
        ? (readings.some(row => row.scanner_changed === true)
            ? 'Gaps mark missing readings or scanner coverage changes.'
            : 'Higher values mean stronger signals. Gaps mark missing readings.') +
          (readings.some(unmatchedSignal) ? ' Diamonds mark checks with unmatched reports.' : '') +
          (rows.length > 1 ? ' Select a time to see the readings.' : '')
        : 'Waiting for a new signal reading.';
      if (!readings.length) return this.#signals.clear();
      const weakest = Math.min(...readings.map(row => row.median_dbm));
      const strongest = Math.max(...readings.map(row => row.strongest_dbm));
      const low = Math.floor((weakest - 3) / 10) * 10;
      const step = Math.max(5, Math.ceil((strongest + 3 - low) / 20) * 5);
      const separate = readings.some(row => row.median_dbm !== row.strongest_dbm);
      this.$('ble-peak-key').hidden = !separate;
      this.#text('ble-line-label', separate ? 'Median'
        : readings.every(row => row.count === 1) ? 'One report per reading' : 'Median and strongest');
      this.#signals.draw(rows, low, low + 4 * step, 190, separate ? [strongestSignal, medianSignal] : [medianSignal], this.#data.at);
    }
  }

  customElements.define(TAG, SpectrumPanel);
})();
