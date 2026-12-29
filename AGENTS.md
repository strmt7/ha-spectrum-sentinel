# Spectrum Sentinel developer handoff

Start with [the implementation plan](docs/implementation-plan.md), then
[the HACS review record](docs/hacs-readiness.md) and the
[reproducible evidence](docs/evidence/2026-12-17/README.md).
Use the [engineering history](docs/implementation-history.md) for older
decisions. Check GitHub for changes since the plan's baseline.
No external task board, previous chat, working installation or local cache is
needed to resume. The work items are in the plan, not unpushed branches.

## First ten minutes

1. Start from a full clone of `strmt7/ha-spectrum-sentinel`. Record the
   branch, clean/dirty status, `HEAD`, remote `main`, latest full release
   and its tag SHA. Never discard an existing checkout's changes.
2. Check the exact-SHA jobs, not just the repository badges. Inspect
   [hacs/default PR 16607](https://github.com/hacs/default/pull/16607)
   **read-only**. Do not duplicate it or request review. Reconcile any
   later release, reviewer request or merge before following old status.
3. **UI-1, API-1, UI-2, MESH-1 and PATH-1** have development changes
   on main. Read the [scoped snapshot record](docs/scoped-snapshots.md).
   See the [CORE-1 and QA-1 results](docs/evidence/qa-1/README.md).
   Read the [OBS-1 results](docs/observation-continuity.md).
   Read the [OBS-2 results](docs/evidence/obs-2/README.md).
   Read the [OBS-3 results](docs/incident-review.md).
   Read the [RX-1 software matrix](docs/evidence/rx-1/README.md).
   Read the [RX-2 simulation](docs/receiver-architecture.md#rx-2-offline-lifecycle).
   Read the [PKG-1 archive and rollback record](docs/evidence/pkg-1/README.md).
   Keep image distribution on hold and RX-3 externally gated. Continue
   with **UX-1** observed usability. While awaiting a participant, follow
   the **UI-3** panel work and **QA-1** comparisons in the plan.
   Read the [hardware review](docs/evidence/competitive-review/README.md)
   and the [device testing methods](docs/evidence/device-compatibility/README.md).
   Keep the Core floor checks. Add another
   pinned Core job when a newer stable version is available. Preserve
   legacy clients and independent collection. The virtual scheduler and
   offline models confer no hardware authority or live prediction support.
4. If the requested task is release work instead, start at **REL-1**.
   A green candidate is not permission to tag, publish, deploy, push an
   image, accept account consent or change the upstream PR. No new release
   is needed merely to keep the existing submission queued. The
   [29 December review](docs/hacs-readiness.md) requires a full release
   with the helper changes before a fresh review request.

```sh
git status --short --branch
git rev-parse HEAD
git ls-remote origin refs/heads/main 'refs/tags/v*'
gh release view --json tagName,publishedAt,targetCommitish,url
gh run list --commit "$(git rev-parse HEAD)" --branch main
gh pr view 16607 -R hacs/default --json state,isDraft,reviewDecision,headRefOid,url
gh pr checks 16607 -R hacs/default
```

## Keep context small and quality checks complete

Read the required handoff once per revision. On resume, check the branch,
commit and working tree, then refresh changed sections. Use focused source
excerpts and link to existing evidence. Keep full verification logs outside
the checkout, check exit codes, inspect failures and report totals and skips.
Check local CPU and memory availability before intensive work. On a
shared host, run one local workload at a time at low priority. Defer it
under pressure. Use hosted jobs for the platform matrix and avoid repeating
an identical full run with the same inputs on the same host.
Use temporary directories for fresh test environments and dependency
installs. Keep receipts and requested evidence separately. At the end
of each run check that its child processes and containers have exited.
Leave shared services, other projects and existing checkouts alone.
Review the complete change and run every required gate. Never reduce
implementation, test coverage or documentation quality to save tokens.

## Working map

- **Spectrum Sentinel** is the repository name. **Spectrum Observatory** is
  the integration and sidebar. The domain is `spectrum_observatory`.
  The only installable runtime is `custom_components/spectrum_observatory/`.
- `config_flow.py` → `integration.py` → cache/feed classes → `receiver_paths.py`
  and `transport.py` → `panel.js`. `sensor.py` and `binary_sensor.py` serve
  automation entities; do not make those depend on the panel being open.
- `collectors/` and `deploy/soapy/` are optional, separate receiver tooling.
  `receiver_broker/` contains a planner and offline simulation. `benchmarks/` is offline.
  Do not import them into Core. Read [PRODUCT.md](PRODUCT.md),
  [DESIGN.md](DESIGN.md) and [SECURITY.md](SECURITY.md) before changing scope.

## Reproduce the development checks

Use a disposable checkout, a fresh Python environment and the versions in
[Verification](.github/workflows/verification.yml). Use the full history for
upgrade tests. The following installs only test dependencies in that workspace:

```sh
python -m pip install -r requirements-test.txt
ruff check --select E4,E7,E9,F,I,B,ASYNC .
ruff format --check .
python -B -m unittest discover -s tests -v
npm ci --ignore-scripts --no-audit --no-fund
node --check custom_components/spectrum_observatory/panel.js
npm test
git diff --check
```

- Run the same tests on native Linux amd64 and arm64 in CI. The non-Linux
  capture-path guard skips there; exercise it separately on a non-Linux
  runner. A skip is not a pass. Do not silence or weaken a failing check.
- [Core isolation](docs/verification.md) and the workflow define the fixture
  commands, temporary configuration, no-network containers and limits. Do
  not point smoke tests at a running home, mount its files, expose hardware
  or start a local browser. Use the hosted layout job for synthetic images.
- The [archive procedure](docs/release-readiness.md) takes a literal commit,
  not unstaged files. Put output outside the checkout. The dated verification
  reports include the **original** candidate receipts; do not substitute a
  new ZIP for them. Do not commit generated ZIPs, credentials or private logs.
- For authorized changes, update the plan's relevant status with durable
  evidence, review the exact diff, then check the remote branch, file bytes
  and all applicable jobs for the pushed SHA. Missing or cancelled work is
  not success. Do not leave an implementation, test or decision only in a
  scratch folder. Preserve older results as history, not current proof.
