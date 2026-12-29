# Release candidate and promotion gates

Spectrum Sentinel's Core integration and the optional native collector are
separate deliverables. The Core source candidate needs no radio, additional
Python runtime dependency, Supervisor permission, device mapping, or GPU.
The collector image has its own operating-system packages and acceptance
requirements. Neither component establishes the cause of RF interference.

## Build and inspect the source candidate

For a versioned install, Marketplace uses the tag of a published GitHub
Release, not a tag by itself. The component manifest version must agree with
that release. Without releases, a custom link installs the latest default
branch commit.[1][2]
The ordinary `hacs.json` layout here uses the repository source archive. The
CI candidate is not an alternate ZIP release asset and does not change
Marketplace's install route.

From a checkout with the commit present and a new output directory:

```sh
commit=$(git rev-parse HEAD)
python -B -m release_tools.candidate --commit "$commit" --output ./candidate
(cd candidate && sha256sum --check SHA256SUMS)
```

Use `--tag vX.Y.Z` when verifying a proposed tag. The packer rejects a
mismatch rather than modifying the integration version. It reads the exact
Git commit, not the worktree. It refuses omitted or substituted archive
members, including ones changed by export attributes.[4] It does not create
a tag, release, or registry upload. The candidate includes:

- The source ZIP with one enclosing directory and the standard component path.
- `candidate.json` with the commit, tree, version, Core floor, source hash and
  file count, component count, and panel digest.
- `SHA256SUMS` for the source ZIP. A checksum is an integrity check; it is not
  a signature or verification of publisher identity.

## What the release verification rehearses

Native amd64 and arm64 CI exercise pinned Core without a mounted radio,
production files, or network. A synthetic catalog advertises the released
v0.16.0 commit as the installed baseline, then advertises the candidate.
The real installer checks both exact archives. A release requiring newer Core
is refused without replacing any installed file. A version with an unusable
written manifest exercises the installer's restore path against the prior
bytes. A successful update marks the running installation as needing a
restart. A separate Core process loads the new version and checks that the
existing configuration entry, persisted options, and credential digest
survived. Compare registry IDs and device links for all five automation
entities, including a user-renamed entity ID. Check that the upgraded
instance starts without the old power event. A fresh rise from the same
synthetic sender must reach the entities with the sidebar closed. An
unchanged settings save must keep that event.

The old version reads its panel file by name until restart. A
[pending update](scoped-snapshots.md#across-a-marketplace-update) can
therefore serve new JavaScript with the old API. Development keeps one
compressed copy of the running panel in memory. The URL and response
come from the same read. Verify a later file replacement cannot switch
the running module. A tab still running old code may need a page reload.

On a main push, all four native verification jobs must succeed and report
identical source ZIP SHA-256 digests. A separate retention job rebuilds
the exact commit and checks the resulting ZIP against that agreed digest
before retaining the candidate, receipt, and checksums for 14 days as an
Actions artifact, not a GitHub Release. Missing or differing digests block
retention.

The exact source candidate also goes through Marketplace's Add-from-link and
default-branch install commands over an actual loopback Core WebSocket. The
fixture replays GitHub metadata and source downloads, starts with no default
catalog entry, and exercises the administrator, warning, connection, and root
manifest gates. It does not exercise the browser, live GitHub sign-in, or the
public catalog. The versioned test checks restoration after a failed write;
it does not establish that arbitrary historic versions can be downgraded safely.

## Before promotion

- Confirm the rights holder's release terms and any required notices. A public
  repository and a passing candidate do not choose a project license.
- Check the exact commit's full verification matrix and compare every member
  of the installable public archive with the reviewed Git tree. For a default
  catalog submission, qualify the separate upstream validation requirements;
  a custom repository is not itself a catalog listing.[2]
- Require the Marketplace validation workflow on the exact candidate. It
  runs the upstream HACS action with no ignored checks, targeting the Git
  SHA explicitly, and official hassfest on the checked-out component. Both
  validator images are tied to reviewed registry digests. Rehearse a stable
  install separately from a default-branch install.
- For a public release, prefer immutable release assets and a tag bound to
  the verified commit where that repository feature is enabled.[3] Do not
  move an existing tag to repair a failed release.
- Rehearse installation on a disposable instance at the advertised Core floor.
  Back up working HA configuration before deployment. If a later upgrade
  fails to load, restore the configuration backup and the previously verified
  integration version together, then restart. Verify the sidebar, expected
  receivers, and any automations before relying on the monitor again.
- Qualify an OCI distribution separately: inventory the exact image digest,
  review applicable distro and native dependency advisories, and verify the
  dedicated receiver and its resource cost. Reported advisory matches are
  not silenced by source-package or synthetic RF test results.
- The native package workflow retains the evaluated image identity and each
  Debian package's architecture, source name and source version. Use Debian
  version ordering against the suite's security tracker, not string order
  or a count of advisory IDs in package documentation. CI creates evidence,
  not a public OCI image.
- Qualify real receivers, supported bands, reporting outages, and detection
  accuracy/latency on dedicated test equipment. An offline release rehearsal
  is not field validation, a universal receiver-support claim, or permission
  to access a shared production radio.

Use [private reporting](../SECURITY.md) for security issues and
[isolated verification](verification.md) for the other test procedures.

## Sources

[1] <https://contributors.home-assistant.io/marketplace/guides/releases/>

[2] <https://contributors.home-assistant.io/marketplace/guides/integrations/>

[3] <https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases.md>

[4] <https://git-scm.com/docs/git-archive>
