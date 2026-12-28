const frame = { id: 'sdr', measured_at: 1800000000, start_hz: 2437000000, step_hz: 20000, unit: 'dBFS', peak_hz: 2437020000, peak_db: -42, rise_hz: 2437020000, values_db: [-73, -42, -58, -76], baseline_db: [-75, -76, -77, -78], waterfall: [{ at: 1799999997, values_db: [-75, -76, -77, -78] }, { at: 1800000000, values_db: [-73, -42, -58, -76] }] };
const empty = { at: 1800000000, alarm: null, feed_enabled: false, power_sources: [], wifi_sources: [], ble: { state: 'no_scanner', scanners: 0, count: null }, trends: [], power: null };
const live = { ...empty, feed_enabled: true, alarm: true, power: frame,
  power_sources: [{ id: 'sdr', state: 'elevated', measured_at: frame.measured_at, start_hz: frame.start_hz, end_hz: 2437060000, unit: 'dBFS' }, { id: 'garage', state: 'stale', measured_at: 1799999930, start_hz: 900e6, end_hz: 901e6, unit: 'dBFS' }],
  wifi_sources: [{ id: '<img src=x onerror=alert(1)>', state: 'fresh', count: 2, interfaces: [{ name: 'wifi0', state: 'fresh', channels: [{ band: '2.4 GHz', channel: 1, frequency_mhz: 2412, count: 2, median_dbm: -60, strongest_dbm: -56 }], survey: [{ frequency_mhz: 2412, noise_dbm: -95, busy_pct: 23.2 }] }] }],
  ble: { state: 'fresh', count: 4, scanners: 2, median_dbm: -70 },
  trends: [{ at: 1799999990, wifi: 1, ble: 3 }, { at: 1800000000, wifi: 2, ble: 4 }] };

const adminViewer = { id: 'fixture-admin', is_admin: true };
const pathView = (...rows) => ({ version: 1, rows });

const powerPath = (source, seconds) => ({ kind: 'rf_power', scope: 'relay', source, state: 'reported', at: empty.at - seconds, basis: 'sample' });

const exportId = 'a'.repeat(32);
const exportRise = { evidence_id: exportId, source: 'receiver-1', measured_at: empty.at, rise_db: 24,
  frequency_hz: 2440000000, receiver_coverage: 'reporting', radio_context: [] };
const exportFile = { kind: 'rf_rise_evidence', version: 1, evidence_id: exportId, rise: exportRise,
  spectrum: { start_hz: 2440000000, step_hz: 10000, unit: 'dBFS', values_db: [-43, -41], reference_db: [-67, -67] }, radio_context: [] };

export { adminViewer, empty, exportFile, exportId, exportRise, frame, live, pathView, powerPath };

export function signalPair(index, latest, previous, seconds = 27) {
  return { kind: 'ha_signal', scope: 'ha_entity', state: 'reported', basis: 'ha_report',
    source: 'HA signal ' + index, signal_dbm: latest, at: empty.at - 7,
    previous_report: { at: empty.at - seconds, signal_dbm: previous } };
}

export function sensorGap(index, issue) {
  return { kind: 'ha_signal', scope: 'ha_entity', state: issue === 'stale' ? 'stale' : 'unavailable',
    basis: 'ha_report', source: 'HA signal ' + index, at: empty.at - (issue === 'stale' ? 126 : 36),
    ...(issue && issue !== 'stale' ? { reading_issue: issue } : {}) };
}

export function dbReport(index, latest, previous) {
  return { kind: 'ha_signal_db', scope: 'ha_entity', state: 'reported', basis: 'ha_report',
    source: 'HA signal ' + index, signal_db: latest, at: empty.at - 7,
    ...(previous === undefined ? {} : { previous_report: { at: empty.at - 29, signal_db: previous } }) };
}
