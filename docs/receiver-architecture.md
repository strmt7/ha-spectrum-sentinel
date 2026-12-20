# Receiver architecture and activation policy

**Status:** Proposed host control plane; executable offline selection policy.
The Home Assistant integration remains passive. This design does not add a
radio-control endpoint, host service, automatic wake, active scan, or new
hardware support to the running integration.

## Decision

Select a receiver path by what its driver or bridge can prove, not by vendor
or model. An unknown model that exposes a known interface can use the same
provider as a tested model. A new interface can add a provider or publish
existing measurements through the documented relay schemas. Unknown or
unavailable capabilities are shown as gaps, never as zero activity.

When a supported adapter is asleep, a future host broker may wake that
specific adapter to serve a permitted job. Waking is not scanning, scanning
is not measuring a spectrum, and an interface being present proves none of
them. Some adapters cannot be resumed remotely, and a hard RF block cannot
be overridden by software.[1][2] An unplugged or unpowered receiver without a
separate supported control path cannot be used by software. A soft block or
an explicitly powered-off radio is not permission to turn it back on.

Do not load hardware drivers or run commands inside Home Assistant to
implement activation. Home Assistant owns the UI, observation and evidence
aggregation. A separately installed, narrowly privileged broker on the
receiver host owns hardware state and decides whether a request may execute.
This keeps discovery, credentials, timeouts and failures out of shared
Home Assistant transport and preserves the current installation by default.

## Existing paths and the proposed boundary

The sidebar starts with observations, not receiver configuration. On a new
install it uses existing Home Assistant reports and a read-only Linux Wi-Fi
path where available. A new install does not enable external reports. A software
update does not change anyone's existing source preferences or receiver keys.

The UI projects three different Wi-Fi inputs onto separate scales: cached
access-point counts, adapter-reported busy time, and configured channel
inventory. If the cache is empty but inventory is visible, the inventory
still has a chart. Nothing promotes inventory to power or empty data to zero.
Live spectrum and recorded surveys have separate views and admission paths;
an optional simulated example never uses the receiver feed or event history.

The integration learns a local rolling baseline for each receiver using that
receiver's measured power. It does not require a model download, a GPU, or
cloud processing.
A more complex detector must improve held-out detection and false alarms over
that baseline, and acceleration must improve measured end-to-end cost before
adding a runtime dependency. See the [RF rise replay](rf-alert-replay.md).

The observer uses available [companion integration caches][mesh] for Zigbee,
Z-Wave, Matter and Thread, alongside Wi-Fi, Bluetooth and other inputs. An
adapter with no suitable cache can supply typed telemetry through a relay or
I/Q through a dedicated receive-only interface. The capability—not the radio's
brand or protocol label—determines what we can report.

[mesh]: mesh-diagnostics.md

- **Home Assistant BLE discovery** provides cached advertisements and scanner
  counts. It does not prove raw I/Q, RF power or per-channel BLE coverage.
- **Linux Wi-Fi** provides PHY inventory, cached observations and supported
  survey and association counters. It does not trigger scans or establish RF
  spectrum or the cause of a link failure.
- **Scoped collectors** provide fixed-grid power, sequential sweeps, SigMF
  replay and radio aggregates as distinct kinds. The measurement credential
  does not confer permission to control the sender's receiver.
- **Dedicated SoapySDR RX** provides explicitly selected, bounded FFT capture.
  Tuning range, bandwidth, latency and calibration remain device-dependent.

These paths remain separate in the existing
[receiver observer](../custom_components/spectrum_observatory/observations.py),
[read-only Linux backend](../custom_components/spectrum_observatory/nl80211.py),
[collector admission](../custom_components/spectrum_observatory/integration.py),
and [dedicated RX collector](../collectors/continuous.py). The new reference
planner is not imported by those paths and does not alter them.

The proposed division of work is:

```text
Driver / firmware / existing integration
  -> Provider: normalize capability evidence and expose existing measurements
  -> Data plane: validate and label observations, link counters or RF samples
  -> Home Assistant: coverage, evidence, analytics and operator UI

Operator-scoped policy + current route evidence
  -> Planner: propose one path or explain why none can meet the request
  -> Host broker: check live ownership, reserve, revalidate and execute
  -> Provider: fenced operation on one selected receiver
  -> Host broker: end, release, verify and report the outcome
```

A scoped measurement credential is not a control credential. Reports are
never allowed to create a grant, update the trusted device map, download a
provider, pass shell commands, or request that a radio wake. An observer or
proxy that can only publish evidence need not be trusted to execute anything.
Only explicitly installed, maintained providers may advertise control paths.

### Provider families, not a compatibility list

- **Linux wireless, USB and BlueZ:** Read existing evidence or use supported
  local device control. Check actual driver, device scope, power state,
  permission and sharing. BlueZ discovery can be shared.[1][2][5]
- **Windows Native Wi-Fi:** Read native WLAN observations or request discovery
  on an eligible interface. `WlanScan` can emit probe requests.[3]
- **Apple Core Bluetooth:** A powered-on manager indicates Bluetooth is
  available. Treat it as a precondition, not as authority to power the
  controller.[4]
- **Home Assistant, radio hubs and proxies:** Keep documented diagnostics and
  existing Zigbee/Thread/Z-Wave/BLE telemetry read-only unless a separate,
  supported and authorized local path exists.[6][7]
- **SoapySDR and other spectrum outputs:** Drivers can report tuning ranges
  and rates.[8] Only submit measured bins or I/Q when exposed. A tuning
  range and sample rate do not establish usable instantaneous bandwidth.
- **Other devices or gateways:** Add a provider for the same contract or
  use an existing bounded relay. Do not actively probe an unknown bus, reset
  a driver, or guess at support through undocumented registers.

Every provider reports one or more **paths**. Each path has an opaque scoped
identity, capability revision, freshness, observation or acquisition kind,
state, affected resource domain, and only the supported frequency claims it
can substantiate. Presence, ready state and data coverage are separate. Keep
probe source and error reasons visible. If reading a driver property can wake
hardware, treat that particular probe as stateful; do not advertise it as a
passive discovery operation.

Version discovery descriptors separately from control requests. A provider
identity comes from local enrollment, not a self-declared field. Reject
unknown control schema revisions; do not translate an unknown intent into a
known action. Existing telemetry formats stay backward compatible. A new
measurement kind remains explicitly labeled until a consumer understands it.

An effect domain groups operations that can disturb the same physical
receiver or its dependencies. Two driver APIs or two proxy names may refer
to one domain. A combo adapter, shared USB rail or gateway may affect more
than one logical radio. The host must map those relationships; if it cannot
prove independence, combine the domains conservatively or expose only
non-mutating paths. Do not assume that a different device name is isolation.

## Selection and authorization

The prototype distinguishes three intents:

- **Observe:** Existing cache, survey report, record or feed. No wake, mode
  change, exclusive open or retune. The evidence kind must still match.
- **Receive:** Use a documented RX-only operation, on an explicitly dedicated
  receiver. This can open, tune or reserve hardware, so readiness is not
  sufficient authorization.
- **Active scan:** Supported discovery that may transmit. It is a different
  intent with its own scope and grant. It cannot be substituted for receiving
  samples or inferred from an anomaly. Applicable platform and RF constraints
  remain enforced by the driver and host broker.

Each control grant binds one provider, route, revision and conflict domain to
one intent mode, evidence kind, allowed band and maximum duration. It is
supplied by trusted local policy and expires. A dedicated-resource grant is
required even if hardware is already ready. A suspended device also needs an
explicit wake request, a separate wake permission and a documented RX-safe
wake transition. If the effect is unknown or can transmit, the reference
policy does not propose waking it. There is no wildcard unblock, remote
connection, or global wake action. Batch work must admit and schedule jobs
separately within resource budgets.

The [reference planner](../receiver_broker/planner.py) accepts bounded typed
inputs from one broker clock epoch. It selects an exact evidence kind and
mode, demands current capability proof, and refuses duplicates or ambiguous
scopes. A requested band must fit a single declared interval; it does not
fill holes between intervals. Simultaneous capture also needs a separately
declared usable span. A driver tuning range alone is insufficient. A control
intent needs an explicit band and a finite job budget. If two eligible paths
are equivalent for an intent, choose the ready one before a sleeping one;
the tie-break is stable and is not a claim about RF quality.

The result is a **proposal for the supplied snapshot**, not an execution token
or reservation. `wake → receive` in the simulator does not mean a real
adapter woke. Run the synthetic examples with `python -m receiver_broker`.
They make no hardware or network calls. Duration is a whole-job budget,
including any wake or setup, not a promised number of measured samples.

## RX-2 offline lifecycle

The [simulation](../receiver_broker/session.py) runs entirely in memory.
One authority owns a fake monotonic clock, a lock, an immutable
[registry](../receiver_broker/registry.py) and a bounded
[lease table](../receiver_broker/leases.py). A local fixture assigns
each route to a physical conflict domain. It must identify all aliases.
This simulation cannot discover hidden sharing. Every alias must have
current ready evidence for the entire transaction. The exact route also
needs exclusive consent and a matching revision. A replacement increments
every alias revision and drops the group's grants. Passive observations
can be checked separately without a grant.

### Shared receiver state

A [Linux wireless device](https://docs.kernel.org/driver-api/80211/cfg80211.html)
may expose multiple interfaces. A [USB power transition](https://docs.kernel.org/driver-api/usb/power-management.html)
can affect every interface. [BlueZ discovery sessions](https://github.com/bluez/bluez/blob/master/doc/org.bluez.Adapter.rst)
can share a procedure. These examples explain why host evidence about
shared effects matters. Neither interface names nor transport types prove
which resources are independent. See [rfkill](https://docs.kernel.org/driver-api/rfkill.html)
and the [research receipts](evidence/rx-1/alias-receipts.json).

Previously the registry vetoed a blocked alias but the standalone scheduler
could drop it before checking the other offers. The planner, registry and
scheduler now check the full supplied snapshot before choosing a route.
For stateful proposals, `offer_window` means the route's evidence expires
before completion. `alias_not_ready` means another description of the same
hardware leaves the group unproven. Even a route with no grant or a different
measurement kind can veto control. Passive observation checks only the
selected cache. A wake proposal requires a sole route in its group. Simulated
reservations reject wake requests and active discovery entirely.

Run `python -B -m unittest discover -s tests -p test_receiver_scheduler.py -v`.
The contention test submits 128 requests across eight groups with eight
workers. One blocked alias in the last slot excludes its entire group.
The seven other groups each admit exactly one request. The lease passes
the full registry and pins the requested key, so another eligible route
cannot take its place. All timing, grants and aliases are synthetic.

### Reservation lifecycle

The simulated dispatcher assigns strictly increasing request numbers
across clients. A high-water mark prevents replay without keeping a
request archive. Only the original in-memory lease object can advance or
retire the current reservation. An alias cannot acquire the group while
that reservation exists. Wake and active discovery are always denied.

The [scheduler](../receiver_broker/scheduler.py) charges the full requested
duration against a 1,000 ms budget per physical group. Each charge remains
until 60,000 ms after its reserved deadline. Verified completion starts a
5,000 ms cooldown across aliases. These conservative simulation settings
have no measured hardware safety guarantee.

Each simulated adapter call advances the clock by one millisecond.
Waiting consumes the same deadline. A successful trace contains acquire,
receive, release and verify, in order. The simulator retains the last
512 calls. Cancellation or a failed receive skips further acquisition
work and attempts owned cleanup. A lost acquisition acknowledgement,
unverified release, expired acquisition or changed device identity places
the group in quarantine for the remainder of the simulation. No automatic
retry or fallback is available.

### Cleanup deadlines

Independent receivers still share one simulated dispatcher. Before acquisition
it projects one tick for acquisition followed by two ticks per owner for
release and verification, including the proposed owner. It sorts by deadline,
then request number. If any verification would finish late, the new request
is cancelled before dispatch. Before receiving, it projects three ticks for
the caller to receive and clean up, then checks every other owner's deadline.

When a receive cannot fit, the dispatcher skips it. If even cancelling the
caller first would delay another cleanup too long, it cancels owners in
deadline order through the last earlier deadline at risk, then the caller.
Those owners see a stale handle on their next call. Shutdown drains all
owners in deadline order. The bounded `timeline` records completion tick,
request number and operation, including attempts with lost acknowledgements.

This model borrows [deadline ordering and admission control](https://docs.kernel.org/scheduler/sched-deadline.html).
The simulator uses explicit virtual time and a deterministic tie break.
See Python's [scheduler](https://docs.python.org/3/library/sched.html)
and [monotonic clock](https://docs.python.org/3/library/time.html#time.monotonic)
and the [research receipts](evidence/rx-1/deadline-receipts.json).
An injected clock jump can still exhaust slack. A real driver would need
measured call bounds and independent recovery from stalls. This simulation
provides no operating system scheduling or hardware timing guarantee.

Run `python -B -m unittest discover -s tests -p test_receiver_leases.py -v`.
The tests interleave aliases, interrupt every stage, advance time and
simulate client loss. The CLI remains read-only. This model has no
hardware adapter, listener, durable crash journal, OS isolation or
production watchdog. Its clock and failure outcomes are synthetic.
Removing the three simulation modules and their tests leaves the planner
and Core unchanged.

## Required executor behavior before enabling control

1. **Authenticate and reserve.** On the receiver host, look up the enrolled
   provider and resolve the opaque route to the exact owned device. Check the
   current grant and policy before and again after reserving its whole effect
   domain. Deny ambiguous aliases, shared use and leases owned by a different
   job. A time-of-check race must not translate into a state change.
2. **Revalidate locally.** Check revision, lease generation, driver invariants,
   permissions, RF block, requested frequency/mode and remaining budget.
   Do not trust a previously computed plan, a remote timestamp, or a device
   name copied from an advertisement. A replug or policy change invalidates
   earlier proposals. Use host monotonic deadlines and bounded queues.
3. **Wake only if needed.** Capture the exact pre-state under the lease. Call
   only the provider's bounded and documented resume on that device, then
   confirm ready and re-read capabilities before starting RX or discovery.
   On failure, stop that job. Do not reset, unblock, change channels on a
   shared radio, or try another device implicitly.
4. **Isolate and bound the work.** Cap concurrency, total duration, rate, CPU,
   memory and bytes at the host. Fence requests with an idempotency key and
   lease generation. A duplicate, stale ack, or lost client produces no
   second wake and no unbounded retry. Do not start another operation that
   needs the same physical domain.
5. **Release safely.** Stop only the operation the lease owns. Restore state
   only where restoration is documented, the previous state is known, and
   current ownership and state still match the broker's write. Never blindly
   restore across a replug or user change. On timeout, cancellation or crash,
   a watchdog owns cleanup; if final state cannot be confirmed, mark it
   unknown and withhold new control until reconciled.

For Home Assistant OS, an optional receiver app must be separately installed
and get only documented device mappings and permissions; the Core integration
does not gain host access through telemetry.[7] For other systems use the
supported local platform API. A dedicated collector may run elsewhere. A
background maintenance decision must never SSH into the user's production
system or install/alter drivers on its behalf.

## Evidence and UI contract

The sidebar should answer two different questions: **what could this receiver
provide?** and **what did it actually measure, when?** Show a locally scoped
alias, data kind, freshness, band only where known, and the reason a path is
unavailable or requires approval. Pending wake is not coverage; radio loss is
not an all-clear. Do not expose hardware addresses or credentials through
exports, event payloads or public diagnostics.

Keep discovery, counters, calibrated RF power, relative power, sequential
surveys and recorded I/Q semantically distinct. Preserve measurement and
receipt times, unit, actual usable band/window, receiver settings and gaps.
Use only fresh, independently measured windows for live RF alerts, and hold
out real environments with known outcomes before promoting a diagnosis model.
Coincidence with a degraded link is evidence to investigate, not proof of a
transmitter's intent or a burglary.

## Rollout gates

1. **Now:** Keep existing observers and collectors working. Exercise selection
   with synthetic new providers, denied grants, stale and replugged routes,
   frequency gaps, hardware blocks and aliased busy domains.
2. **Read-only runtime:** The [Receiver reports](receiver-paths.md) view projects
   existing input kinds, source scope, freshness and availability without
   opening an adapter or interpreting inventory as coverage. It is not a
   provider registry or an authorization source for the planner.
3. **Then:** Implement the broker lifecycle against fake drivers. Test stale
   permissions, competing requests, shutdown, timeout, replay, ownership
   changes and rollback before any host-side writes are permitted.
4. **Before enabling any real stateful path:** Qualify the exact provider
   operation on isolated, dedicated hardware. This covers stateful capability
   probes, already-awake RX opens and retunes, wake and active discovery.
   Verify driver and OS constraints, no changes to working interfaces,
   bounded execution, honest failures, measured load and usable coverage.
   Qualify the provider capability, not a list of marketing model names.
   A new device must confirm that capability before control is possible;
   unproven paths stay read-only or unavailable.

## Sources

[1] <https://docs.kernel.org/driver-api/rfkill.html>

[2] <https://docs.kernel.org/driver-api/usb/power-management.html>

[3] <https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/nf-wlanapi-wlanscan>

[4] <https://developer.apple.com/documentation/corebluetooth/cbmanagerstate.md>

[5] <https://bluez.readthedocs.io/en/latest/adapter-api>

[6] <https://developers.home-assistant.io/docs/core/bluetooth/api>

[7] <https://developers.home-assistant.io/docs/apps/configuration>

[8] <https://raw.githubusercontent.com/pothosware/SoapySDR/soapy-sdr-0.8.1/include/SoapySDR/Device.hpp>
