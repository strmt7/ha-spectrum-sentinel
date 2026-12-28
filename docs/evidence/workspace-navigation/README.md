# Workspace shortcuts inside Home Assistant

[Core 2026.12.3](https://github.com/home-assistant/core/blob/2026.12.3/homeassistant/components/frontend/manifest.json)
pins [frontend 20261125.7](https://github.com/home-assistant/frontend/releases/tag/20261125.7).
The [dashboard](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/panels/lovelace/hui-root.ts#L492-L537)
uses a tab group. Its [key handler](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/components/ha-tab-group.ts#L173-L195)
keeps Alt and Command shortcuts away from tab selection. [Chrome](https://support.google.com/chrome/answer/157179?hl=en)
uses Alt with the left and right arrows for history on Windows.

The panel used to cancel Alt+Left on Overview and select Events.
Alt+Right could request live spectrum data. The [regression test](../../../tests/panel.test.mjs)
now checks that modified, composing and previously handled key events leave
the tab and request count alone. Plain Right used to open Spectrum.
The [hosted browser test](../../../tests/sidebar_browser.py) dispatches
cancelable key events. It tests the panel's response without navigating
the browser away from the fixture.

## Browsing before opening a view

On `4ee71ae`, reaching Sources with Right from Overview went through
Spectrum and Surveys. Both views request receiver detail. The [snapshot
contract](../../scoped-snapshots.md#request-contract) already includes
Sources in the first reply. Sources now follows Overview at every width.

To compare requests, mount the live fixture in `tests/panel.test.mjs` with
controlled timers. Wait for the initial reply, then press Right until
Sources has focus. Wait for each reply before the next key. Activate the
button if it is still unselected. Do not advance the polling timer.

| Version | Right presses | Snapshot views, including the initial load |
| --- | ---: | --- |
| `4ee71ae` | 3 | summary, power, survey, summary |
| Sources second with manual activation | 1 | summary |

This measures requests in one keyboard journey. It makes no claim about
overall polling cost, adapter speed or time saved by a person.

The [WAI tab pattern](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/)
recommends automatic activation when the content is immediately available.
Receiver detail can require a server round trip, so the panel follows the
[manual example](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/examples/tabs-manual/).
The [panel tests](../../../tests/panel.test.mjs) hold the initial request
open while moving focus across both receiver views. They check that the
summary still renders and the request count stays at one. The browser
test also uses native Enter and Space, moves out of the list and back
with Tab and Shift+Tab, and resizes with focus on an unopened tab.

**All views** counts the latest fresh survey per receiver and all power
events in the current history, including events outside a receiver filter.
Live power availability includes receivers still learning a baseline.
It says nothing about whether alerts are ready. When a snapshot lacks
the survey or event list, the menu describes the view without a count.

## Reproduce the source search

Download the [pinned frontend archive](https://codeload.github.com/home-assistant/frontend/tar.gz/fdda759a62a4231de9ece48ba06c7b2d26546ecc).
The copy reviewed had SHA-256
`dbc76dddeca4291779250fc3441319cfb3addab0100043995f557cc051f61252`.
This search read 2,834 TypeScript files, including 1,437 under
`src/panels/`. It found 19 files with either literal. The search
identifies places to inspect and can miss dynamic markup.

```python
from pathlib import Path
import tarfile

archive = Path("frontend-fdda759a62a4231de9ece48ba06c7b2d26546ecc.tar.gz")
files = []
with tarfile.open(archive, "r|gz") as sources:
    for member in sources:
        name = member.name.partition("/")[2]
        if member.isfile() and name.startswith("src/") and name.endswith(".ts"):
            data = sources.extractfile(member).read()
            files.append((name, b"<ha-tab" in data, b'role="tablist"' in data))
print(len(files), sum(name.startswith("src/panels/") for name, _, _ in files))
for name, component, role in files:
    if component or role:
        print(name)
```

## Opening a count

The [integration entry row](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/panels/config/integrations/ha-config-entry-row.ts#L158-L167)
links an entity count to a list filtered by the entry. Its
[device action](https://github.com/home-assistant/frontend/blob/fdda759a62a4231de9ece48ba06c7b2d26546ecc/src/panels/config/integrations/ha-config-entry-row.ts#L255-L264)
distinguishes one device from several. To locate related paths, search
the 1,437 panel files above for the literal `historyBack=1`. It occurs
in 22 files, including nine with `/config/entities?historyBack=1` and
seven with `/config/devices/dashboard?historyBack=1`. These counts
describe code references. They don't demonstrate runtime behavior.

[Overview](../../receiver-paths.md#open-a-count-from-overview) uses
buttons for navigation within the open panel. The filter and source
stay in the panel. No search terms or interface names enter the URL.
The [hosted browser test](../../../tests/sidebar_browser.py) uses Enter
to follow a count and Escape to return to the same button.
