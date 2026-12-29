// Cross-check against the unmodified Home Assistant frontend.
// Supply a local, pinned source tree and the synthetic upgrade replay on stdin.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

// The entry point and its three runtime imports are byte-identical across
// the two frontend versions in Core 2026.12.2 and 2026.12.4.
const files = [
  ['components/ha-form/compute-initial-ha-form-data', '3545c2aca75f61290cfa3c39591d157cf5bc153513464d9b3384bb3070b52e52'],
  ['components/ha-form/get-selector-initial-value', 'd73af9bd28e5574c1a54e7a4a1f588e90bd9ddc3d11ea2b99bd635eec21ca135'],
  ['common/color/convert-light-color', '6bc4bf5a3f48c796787ff558ba05e510579d378b7bee18f59bcb7b27c87bfbef'],
  ['common/number/clamp', 'aede8b08549007e96c6ba65a97eb37c92cbd154bce3e3b4dd634402d8027eb32'],
];
const modules = new Set();
for (const [name, digest] of files) {
  const file = resolve(process.argv[2], 'src', name + '.ts');
  assert.equal(createHash('sha256').update(readFileSync(file)).digest('hex'), digest, name);
  modules.add(pathToFileURL(file).href);
}
const [entry] = modules;
// Home Assistant's bundler resolves extensionless TypeScript imports.
const hook = registerHooks({
  resolve(specifier, { parentURL }) {
    const url = specifier === entry ? entry : new URL(specifier + '.ts', parentURL).href;
    assert.ok(modules.has(url), 'Unexpected frontend import');
    return { url, shortCircuit: true };
  },
});
const { computeInitialHaFormData } = await import(entry);
hook.deregister();

const { settings: { forms, frontend } } = JSON.parse(readFileSync(0, 'utf8'));
assert.equal(frontend, process.argv[3], 'Wrong frontend for the installed Core package');
assert.equal(forms.length, 2);
const [before, after] = forms.map(schema => computeInitialHaFormData(schema));
for (const form of [before, after]) {
  assert.equal(form.use_local_wifi, false);
  assert.equal(form.use_bluetooth, false);
  assert.deepEqual(form.external_receivers, {
    collector_enabled: true, expected_receivers: 'legacy-option', clear_receiver_watch: false,
  });
}
assert.equal(before.use_ha_signal_strength, true);
assert.deepEqual(before.signal_selection, { signal_entities: [] });
assert.equal(after.use_ha_signal_strength, false);
assert.deepEqual(after.signal_selection, { signal_entities: ['sensor.private_fixture'], automatic_signals: false });
console.log('PASS: native Home Assistant form defaults retained the receiver and selected sensor');
