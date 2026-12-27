# Home Assistant signal units

The [sensor contract](https://developers.home-assistant.io/docs/core/entity/sensor/)
and [Core constant table](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/sensor/const.py#L702-L705)
accept both dB and dBm for `signal_strength`. A dB value needs its
reference to be meaningful. The [NIST guidance on levels](https://www.nist.gov/pml/special-publication-811/nist-guide-si-chapter-8)
explains why a difference requires a common reference.

## What providers actually declare

| Provider | Example | Panel consequence |
| --- | --- | --- |
| [Teltonika](https://www.home-assistant.io/integrations/teltonika/) | RSSI and RSRP in dBm, RSRQ and SINR in dB | A single integration can supply both units. |
| [airOS](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/airos/sensor.py) | Antenna gain in dB | A larger value need not indicate a stronger received signal. |
| [SFR Box](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/sfr_box/sensor.py) | DSL noise and attenuation in dB | A signal sensor can describe a wired connection. |
| [Homevolt](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/homevolt/sensor.py) | RSSI and average RSSI in dB | The metric name cannot establish a dBm reference. |
| [iBeacon](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/ibeacon/sensor.py) | Received strength and advertised power in dBm | Even a shared unit cannot establish the direction of a radio link. |

Use the reported class and unit. Never guess a sensor's meaning from
its name or integration. The [panel](../../ha-signal-strength.md) gives
relative readings a numeric comparison and keeps them off the power scale.
Neither unit establishes spectrum coverage or supplies RF alarm samples.

## Reproduce the source review

The [Core 2026.12.3 source archive](https://pypi.org/project/homeassistant/2026.12.3/#files)
matched SHA-256 `4a2be11880af83af6b5aa4d05f11a5925c552f5f565e5c212b5cd8a1c502155d`.
Screening 10,973 Python files in 1,577 component directories found 806
sensor platform files in 799 directories. Of those files, 105 mention
`SensorDeviceClass.SIGNAL_STRENGTH`. Across all component files, 18
calls in 11 directories explicitly pair that class with the dB constant.

Run this with Python 3.14 beside the downloaded archive. It reads
source as data and imports no Home Assistant code.

```python
import ast
import hashlib
import re
import tarfile
from pathlib import Path

archive = Path("homeassistant-2026.12.3.tar.gz")
with archive.open("rb") as stream:
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
assert digest == "4a2be11880af83af6b5aa4d05f11a5925c552f5f565e5c212b5cd8a1c502155d"
prefix = "homeassistant-2026.12.3/homeassistant/components/"
files, sensors, matches, calls = [], [], [], []
signal = "SensorDeviceClass.SIGNAL_STRENGTH"
unit = "SIGNAL_STRENGTH_DECIBELS"
with tarfile.open(archive, "r|gz", stream=True) as source:
    for member in source:
        if not member.isfile() or not member.name.startswith(prefix):
            continue
        path = member.name[len(prefix) :]
        if not path.endswith(".py"):
            continue
        code = source.extractfile(member).read().decode()
        files.append(path)
        if re.match(r"^[^/]+/sensor(?:\.py$|/)", path):
            sensors.append(path)
            if signal in code:
                matches.append(path)
        if not re.search(r"\bSIGNAL_STRENGTH_DECIBELS\b", code):
            continue
        for node in ast.walk(ast.parse(code)):
            if isinstance(node, ast.Call):
                args = {k.arg: ast.unparse(k.value) for k in node.keywords}
                if (
                    args.get("device_class") == signal
                    and args.get("native_unit_of_measurement") == unit
                ):
                    calls.append(path)
for group in (files, sensors, matches, calls):
    print(len(group), len({path.split("/")[0] for path in group}))
```

These are source counts. Dynamically defined sensors, unit aliases
and class assignments through other helpers can escape the direct
call check. For example, [Tuya](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/tuya/const.py)
has a unit mapping. Source inspection cannot show whether a particular
device exposes a reading, how often it updates or whether it is accurate.
The [isolated Core exercise](../../../tests/ha_smoke.py) uses synthetic
registry sensors. No vendor hardware is qualified by this review.

## Disabled sensors

The same archive has 798 direct `components/<integration>/sensor.py`
files, excluding sensor subpackages. Among them, 105 mention the
signal class. In 97 integrations, 137 calls set that class explicitly.
Of those calls, 100 in 82 integrations also set
`entity_registry_enabled_default=False`. Examples include
[Matter Wi-Fi RSSI](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/matter/sensor.py#L2039-L2046)
and [iBeacon RSSI](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/ibeacon/sensor.py#L32-L38).
This counts source declarations. A given installation may have none of
these entities, and a user can change their activation.

To reproduce the narrower check, continue with the same variables.

```python
direct = {p for p in sensors if re.fullmatch(r"[^/]+/sensor\.py", p)}
mentions = direct.intersection(matches)
declared, disabled = [], []
units = {}
with tarfile.open(archive, "r|gz", stream=True) as source:
    for member in source:
        path = member.name.removeprefix(prefix)
        if path not in mentions:
            continue
        for node in ast.walk(ast.parse(source.extractfile(member).read())):
            if not isinstance(node, ast.Call):
                continue
            args = {k.arg: ast.unparse(k.value) for k in node.keywords}
            if args.get("device_class") == signal:
                declared.append(path)
                name = args.get("native_unit_of_measurement")
                units.setdefault(name, []).append(path)
                if args.get("entity_registry_enabled_default") == "False":
                    disabled.append(path)
print(len(direct), len(mentions))
for group in (declared, disabled):
    print(len(group), len(set(group)))
for name, paths in units.items():
    print(name, len(paths), len(set(paths)))
print(set(units[unit]).intersection(units["SIGNAL_STRENGTH_DECIBELS_MILLIWATT"]))
```

Of these 137 calls, 104 in 81 files used the dBm constant and 18 in
11 files used the dB constant. Only `teltonika/sensor.py` used both in
these calls. One call used `UnitOfSoundPressure.DECIBEL` and 14 in
five files omitted the keyword. A missing keyword says nothing about
the final unit at runtime. [Report limits](../../receiver-paths.md#find-a-report)
use the unit of each validated reading, even within a single source.

[Disabled entities](https://www.home-assistant.io/docs/organizing/tables/)
have no state to search by device class in the Entities table. Use the
activation filter. The observer checks only registry metadata for this
hint, following [Core's class precedence](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/helpers/entity_registry.py#L500-L524).
The same code shows why a restored placeholder can have a plausible
class and unit while the integration has yet to supply a reading.
