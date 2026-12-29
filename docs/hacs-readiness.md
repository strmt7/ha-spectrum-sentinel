# HACS default catalog: readiness and review procedure

**29 December 2026 · Changes requested.** [The maintainer](https://github.com/hacs/default/pull/16607#pullrequestreview-6538109495)
requested supported Matter and Z-Wave access, declarations for optional
imports, a new full release and a fresh review request. The 14 catalog
checks passed but the review is outstanding. Keep the upstream PR
read-only until the release conditions and separate authorization are met.

Development now declares both optional integrations in `after_dependencies`.
The [mesh reader](../custom_components/spectrum_observatory/mesh_observations.py)
uses `get_matter` and resolves the controller with `async_get_node_from_device_id`.
Neither path reads the other integration's `runtime_data`. The [limits](mesh-diagnostics.md)
explain partial coverage and the Matter client size check. Verify the
published archive contains these changes before requesting another review.

**17 December 2026 · Submission history.** The owner already opened
[PR 16607](https://github.com/hacs/default/pull/16607). Leave it in the
queue. This is not a request to file a new PR or publish another release.
The [evidence snapshot](evidence/2026-12-17/catalog.json) records the refs,
workflow IDs, individual job links, completion times, and observed state.
The [implementation plan](implementation-plan.md) assigns follow-up work.

## Which install route counts?

As of Home Assistant 2026.11, Marketplace replaces the legacy HACS custom
integration. The HACS catalog, action and `hacs.json` still apply. The
legacy custom repository dialog is for older systems; it is not an extra
install requirement on our minimum Core 2026.12.2.[4][24][26]

For this project, use **Settings → Marketplace → Add from link**, paste
`https://github.com/strmt7/ha-spectrum-sentinel`, choose **Integration** if
asked and install **Spectrum Sentinel**. Configure **Spectrum Observatory**.
The [install guide](marketplace-install.md) covers restart and removal.
This tests the custom route without waiting for a listing. It does not
prove someone can find the repository by searching the default catalog.
Do not lower the Core floor or install the legacy store to test this.[6][24]

The general integration guidance allows a non-release branch install, but
**default inclusion requires a full GitHub Release after the validators
pass**. A tag, draft, successful build, uploaded Actions ZIP or a higher
manifest version alone does not meet that requirement.[1][2][7]

## Checking the public manifest

The [HACS validator](https://github.com/hacs/integration/blob/79c9f2a436a03dc38e5ed91defa1b8421bacd396/custom_components/hacs/validate/hacsjson.py)
can report an invalid manifest when the [raw download](https://github.com/hacs/integration/blob/79c9f2a436a03dc38e5ed91defa1b8421bacd396/custom_components/hacs/repositories/base.py)
returns no data. That message alone does not establish a schema error.
On public GitHub pushes, [Marketplace validation](../.github/workflows/marketplace-validation.yml)
records the HTTP status for the commit’s raw file and compares a successful
response with Git. A byte mismatch fails the check. A missing file or
server error gets up to three more reads over 30 seconds of backoff.
If the probe cannot reach the file, the log says so and the official
validator still runs. It makes its own requests. Compare the attempt logs
and the exact revision before changing metadata.

## Three different points in time

All times below are UTC on 17 December 2026. In each row the checked-out
SHA, HACS `REPOSITORY_REF` and referenced commit agree. Each HACS log says
all ten checks passed. Each hassfest log reports zero invalid integrations.
The workflow specifies `category: integration`, no `ignore` key and no
error bypass. Disabling a comment is not disabling validation.[5][25]

| State | Commit prefix | Both validators finished | Full release |
| --- | --- | --- | --- |
| Submitted | `91db4d86d889` | 07:38:17 | v0.15.0 at 07:41:05 |
| Published | `c7cfe54354ce` | 17:37:31 | v0.16.0 at 17:40:13 |
| Audited source | `f42a98635504` | 18:58:11 | 0.17.0 unreleased |

- The submission opened at 07:42:55. Its six checked items and three links
  identify v0.15.0 and both successful jobs from that release's validation
  run. Those were current at submission. The order was correct.[9][11][13]
- The latest public, non-prerelease version at inspection is v0.16.0. Its
  full release followed validation of its own commit. The published tag,
  receipt, source ZIP, checksums and disposable live custom-link exercise
  are recorded in [the stable report](evidence/2026-12-17/v0.16.0/verification.json).[12][14][32]
- The newer candidate includes Bluetooth signal history. It passed validation,
  hosted rendering and native tests; its installer tests replayed GitHub
  transport. It has no published tag or release at this snapshot. Do not
  advertise the chart as part of the stable download.[15][16][23]
  The separate receiver image job used virtual inputs. It does not
  certify the physical hardware, publish an image or affect inclusion.[17]

The wording “current release” in the upstream template is now historical.
Preserve the original evidence. Keep the latest release and matching jobs
ready **together** if a maintainer requests updated links. Do not silently
pair a new release with an older successful run, point to an unreleased SHA
or post a progress comment. The queue response permits continued project
updates and discourages unsolicited PR activity.[9][22]

## Requirement-by-requirement audit

The governing rules are the HACS inclusion checklist and current catalog
instructions. No exception is assumed. The controls below describe what
was observed and what to revalidate, not a promise of future approval.[1][26]

Only owners and major contributors may submit. Do not submit a Core test
replacement or override. For a first submission use a personal fork, a new
branch off `master` and an editable PR, never the default branch itself.
Provide the full, truthful template. An incomplete or misleading template,
ineligible author or major defect risks closure without notice. A minor
issue can lead to draft status. All required checks must pass unless HACS
agreed otherwise **before** submission.[1][26]

### Eligibility and metadata

- **Pass — submitter.** The PR author, personal fork owner and repository
  owner match. The upstream Owner and Editable PR checks passed. The fork
  belongs to a user, not an organization, and maintainers may edit it.[9][31]
- **Pass at snapshot — project.** Public, active, not archived or disabled,
  with description, README, issues enabled and six topics. The repository
  had no open issues or pull requests of its own. The catalog PR belongs
  to a different repository. Recheck live settings before promotion.[3][10]
- **Pass — license.** GitHub recognizes `MIT`, not `NOASSERTION`. MIT is
  OSI approved. The root and component `LICENSE` files match; preserve
  both when updating notices. A separate collector image has additional
  dependency licenses.[8][10]
- **Pass at snapshot — domain.** This is an independent integration, not
  an alpha/beta mirror or replacement for Core. `spectrum_observatory` was
  absent from complete component trees at the Core floor and sampled `dev`.
  The upstream conflict check passed. Repeat against current stable, the
  next release line and the review-time check; `dev` is not a guarantee
  about a future release. Stop on a collision rather than overriding Core.[20][21][31]
- **Not applicable — country and README image rules.** The integration
  is not restricted to particular countries. No `country` key is needed.
  Reassess geographic restrictions in the released manifest if that
  changes. The README image rule applies to plugins and themes. A sidebar
  inside an integration does not make this a dashboard plugin.[1][3]

### Installable payload and validation

- **Pass — layout and brand.** One integration directory contains its
  runtime, `brand/icon.png` (256 by 256), panel, translations and license.
  The fallback is the Core brands repository. The 26 installed files exclude
  collectors, the offline planner or the development dependencies.[2][23]
- **Pass — metadata.** Root `hacs.json` names Spectrum Sentinel, requires
  `2026.12.2`, and uses the conventional source layout. No `filename`,
  `zip_release` or `content_in_root` override. The component manifest has
  `domain`, `name`, `documentation`, `issue_tracker`, `codeowners` and
  `version`, config flow and a monitoring category. Check tag agreement
  against the released tree, not the next development manifest.[2][3][6]
- **Pass — custom route.** Actual Core installed v0.16.0 through GitHub
  using existing authorization. The unreleased candidate passed the real
  installer against replayed responses. Neither is fresh OAuth consent.
  Preserve both negative and positive tests in
  [custom link](../tests/marketplace_custom_smoke.py),
  [installer](../tests/marketplace_smoke.py) and
  [upgrade](../tests/marketplace_release_smoke.py).
- **Pass — repository checks.** Keep the
  [validator workflow](../.github/workflows/marketplace-validation.yml)
  on pushes and PRs. Verify the resolved HACS image digest, official
  hassfest runtime, manifest and actual validator log counts. If an
  upstream image changes, inspect its provenance and qualify the new pin
  in isolation. Check repository archival state, brand, description,
  `hacs.json`, README, categories, connectivity, issue reporting, topics
  and all other applicable checks. Do not add ignores or accept an empty
  validation run. Installation and HACS validation are separate checks.[5][25]
- **Pass for existing submission — releases.** The table above proves the
  ordered submission prerequisite. Another release is needed to distribute
  newer features, not to obtain a place in the queue. Rerun validators for
  every new release commit; do not reuse the documentation parent as proof.

### Upstream change and check history

- **Pass — exact diff.** A single commit on `add-spectrum-sentinel` from
  the personal fork targets `hacs/default:master`. Its parent equals
  `01c42f0df68f6a3660e3fea8cdeec6ad5079ef8a`, the sampled master.
  The PR head is `9010d459c14d746bea99c9e1fddb532e493bc67a`.[9][18][19]
- **Pass — integration list.** Both full files parse as JSON. Master has
  6,468 entries and no match. The head has 6,469 entries, sorted ignoring
  case, with exactly one `strmt7/ha-spectrum-sentinel`. Removing that
  entry gives the original array. No other category or file changed.
  The upstream JQ, Sorted and JSON schema jobs passed.[18][19][27]
- **Pass now, not a clean history.** `gh pr checks` returned 14 current
  successes. The raw head had 25 check-run records: 14 successful, two
  failed and nine cancelled. The initial label job reported no labels;
  the earlier check workflow was cancelled and its aggregate job failed.
  These are not 25 passes or 11 current blockers.[28][29]
- **Reconciled.** All 14 current job links match the successful raw
  records exactly. The later label and check runs passed alongside lint.
  Neither the rollup nor the ten repository HACS validations is a human
  review. The sampled PR was open, editable, not draft, `REVIEW_REQUIRED`
  and `BLOCKED` despite being mergeable.[27][30][31]
- **Unverified — generated catalog.** Core builds the category URL from
  the configured catalog base. A direct read of the public integration
  feed returned HTTP 403. That is not evidence that the project is missing
  or included. The open PR and absence from the sampled master establish
  that default inclusion has not been completed. Do not work around the
  refusal. Verify the supported client after merge and scan.[9][33][34]

## Operations while queued

**Proposed owner: project maintainer.** Check at release time or
when contacted, not by sending reminders. The review queue can take months;
there is no promised date. Check the [review backlog][backlog] and the
[queue notice](https://github.com/hacs/default/pull/16607#issuecomment-7798969018)
and current template. Never request reviews or recruit comments.[1][9][22]

```sh
gh pr view 16607 -R hacs/default --json state,isDraft,reviewDecision,headRefOid,body
gh pr diff 16607 -R hacs/default --name-only
gh pr checks 16607 -R hacs/default
gh release view -R strmt7/ha-spectrum-sentinel --json tagName,publishedAt,url
```

1. **Open, no request:** keep working on this repository. No duplicate,
   no nudge. Merge `master` only if a maintainer requests it to resolve
   a conflict. Only comment to withdraw or convey critical information.
   Keep credentials and site evidence out of all comments.[9]
2. **Draft or feedback:** a draft leaves the review queue. Record the
   exact requested change, reproduce locally, correct the source, rerun
   checks and publish a full release if required and authorized. Preserve
   the editable, one-file, sorted catalog change. Check the latest
   template and link pair. Only mark ready again after all issues are
   resolved and with authority to act on the PR.[9][26]
3. **Closed without merge:** read the reason, reassess eligibility and
   follow maintainer guidance. Do not auto-reopen or submit a replacement.
4. **Merged:** verify `mergedAt`, merge commit, and one matching entry on
   current master. Wait for the next scheduled scan. On a clean disposable
   Core with no prior custom link, find the repository through the catalog,
   select the intended stable version, verify component bytes, setup,
   sidebar, restart, update and removal. Verify an existing custom-link
   installation does not create a second entry. Record the observed version
   and time. Only then change the install guide to claim discovery.[1][26]
5. **Merged but not discoverable:** keep the custom-link fallback. Check
   scan completion, client cache age, Core floor, country filters, actual
   release availability and domain. Report a reproducible discrepancy
   through the appropriate support channel, not another inclusion PR.

[backlog]: https://github.com/hacs/default/pulls?q=is%3Apr+is%3Aopen+draft%3Afalse+sort%3Acreated-asc

## Sources

[1] <https://www.hacs.xyz/docs/publish/include>

[2] <https://www.hacs.xyz/docs/publish/integration>

[3] <https://www.hacs.xyz/docs/publish/start>

[4] <https://www.hacs.xyz/docs/faq/custom_repositories>

[5] <https://www.hacs.xyz/docs/publish/action>

[6] <https://contributors.home-assistant.io/marketplace/guides/integrations>

[7] <https://contributors.home-assistant.io/marketplace/guides/releases>

[8] <https://opensource.org/license/mit>

[9] <https://github.com/hacs/default/pull/16607>

[10] <https://github.com/strmt7/ha-spectrum-sentinel>

[11] <https://github.com/strmt7/ha-spectrum-sentinel/releases/tag/v0.15.0>

[12] <https://github.com/strmt7/ha-spectrum-sentinel/releases/tag/v0.16.0>

[13] <https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50002410218>

[14] <https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50115858630>

[15] <https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50132199846>

[16] <https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50132199800>

[17] <https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50132302520>

[18] <https://github.com/hacs/default/blob/01c42f0df68f6a3660e3fea8cdeec6ad5079ef8a/integration>

[19] <https://github.com/strmt7/default/blob/9010d459c14d746bea99c9e1fddb532e493bc67a/integration>

[20] <https://github.com/home-assistant/core/tree/9bb855bb1b7c3ac0427c71e3f6a77af9b6a27dcd/homeassistant/components>

[21] <https://github.com/home-assistant/core/tree/2507b1ec10fa84f6212e5599d340db7a4059fa0b/homeassistant/components>

[22] <https://github.com/hacs/default/blob/01c42f0df68f6a3660e3fea8cdeec6ad5079ef8a/.github/PULL_REQUEST_TEMPLATE.md>

[23] <https://github.com/strmt7/ha-spectrum-sentinel/tree/f42a98635504deceba9b4b808af879b863180221>

[24] <https://www.hacs.xyz/docs/marketplace>

[25] <https://contributors.home-assistant.io/marketplace/reference/validation>

[26] <https://contributors.home-assistant.io/marketplace/guides/catalog>

[27] <https://github.com/hacs/default/actions/runs/50003188014>

[28] <https://github.com/hacs/default/actions/runs/50003188285>

[29] <https://github.com/hacs/default/actions/runs/50003188290>

[30] <https://github.com/hacs/default/actions/runs/50003195637>

[31] <https://github.com/hacs/default/actions/runs/50003195705>

[32] <https://github.com/strmt7/ha-spectrum-sentinel/actions/runs/50115859023>

[33] <https://github.com/home-assistant/core/blob/9bb855bb1b7c3ac0427c71e3f6a77af9b6a27dcd/homeassistant/components/marketplace/profiles.py>

[34] <https://github.com/home-assistant/core/blob/9bb855bb1b7c3ac0427c71e3f6a77af9b6a27dcd/homeassistant/components/marketplace/data_client.py>
