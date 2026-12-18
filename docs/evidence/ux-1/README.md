# First-use observation guide

**Status — awaiting an observed session.** Use this guide with a consenting
person who has never used the panel. A scripted run or a walkthrough by
the developer does not count. Use only labeled synthetic scenarios. Keep
the participant away from personal data, live hardware, and production
settings. No account or receiver is needed.

## Before the session

Record the tested commit, view size, text size, input method and scenario
order. Use the matching hosted sidebar captures for a static walkthrough.
On a static image, record where the participant would act and mark navigation
untested. To assess navigation, observe interaction with the same synthetic
fixture in an approved test environment. Keep the fixture label visible.
Record only anonymous outcomes with consent. Do not retain a recording,
names or device details in Git.

## Prompts

Present one task at a time. Ask what the participant expects before they
act. Avoid teaching the labels. Rotate the first scenario between sessions.
Keep the expected observations below out of view.

1. **diagnostics** — A room sensor has been unreliable. What can you
   tell about its network here? Show where you would check the evidence.
   How recent is the information?
2. **sensors** — You have no extra radio equipment. Find a signal reading
   and show where it came from. Can you tell how much power is present
   across the band?
3. **coverage** — One of two configured integrations of the same kind
   failed to start. What information can you still use? What is missing?
4. **empty** — A new installation shows no activity. What would you check
   first? Can you conclude the channel is quiet?
5. **live** — What is being measured? How would you tell whether the
   receiver is reporting now? Which part would need a separate host?

## Observer key

- For diagnostics, look for a reported channel or RSSI and the matching
  Matter row under Receiver paths. The cache check has an age. The radio
  sample has no known time. A counter range cannot identify the sensor
  or determine its loss rate.
- For sensors, the report belongs to a Home Assistant sensor. A dBm value
  alone does not establish a spectrum trace or an alarm.
- For partial coverage, a loaded entry retains its own observations. The
  other entry's state limits coverage.
- For empty input, configuration and supported bands cannot establish
  channel activity. Check existing sources before adding hardware.
- For live input, identify frequency, units and receiver state. The collector
  is separate from Home Assistant. No participant should change settings.

For each task, record the first action, interpretation, evidence located,
any help given and the outcome (independent, prompted, missed or untested).
Mark an incorrect inference even when the participant reached the right
page. If someone reads an old cache as live power or interprets missing
coverage as silence, reproduce that path, revise the design, and repeat
with a new participant. Report the sample size and limitations. A single
session can reveal problems but cannot establish population-wide reliability.

## Automated checks and research

The hosted fixture exercises a 320 CSS pixel viewport at 125% root text,
including an expired Zigbee row before two Matter reports. It checks
horizontal fit, visible readings and the shortcut destination. The DOM
suite separately checks permission loss, stale data and precedence of
existing history. Neither records a person's understanding.

The prompts follow [GOV.UK moderated testing guidance](https://www.gov.uk/service-manual/user-research/using-moderated-usability-testing).
The UI checks draw on W3C guidance for [reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html),
[focus order](https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html)
and [status messages](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html).
Keep the existing status region for updates. Move focus only after a request
to inspect a reading. These checks do not certify accessibility.

[Research receipts](receipts.json) identify the isolated robots-checked
HTTP extractions and SHA-256 digests of the local provider records.
This product includes software developed by UncleCode (https://x.com/unclecode)
as part of the Crawl4AI project (https://github.com/unclecode/crawl4ai).
