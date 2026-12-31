# AGENTS.md

Working instructions for agents and humans in this repository. They extend,
and never replace, [CONTRIBUTING.md](CONTRIBUTING.md), [docs/README.md](docs/README.md)
and [ci/README.md](ci/README.md).

## What this repository owns

- Build, packaging, validation and evidence tooling for the combined
  LiveContainer + SideStore application ("SSA").
- Contracts and regression suites that qualify the pinned component graph.
- Application source itself lives in the component repositories. A behavior
  fix belongs there, followed by a reviewed pin advance; this repository only
  pins, projects and validates those sources.

The production definition is [ci/build/candidate-graph.json](ci/build/candidate-graph.json):
exact repository, commit and reviewed file delta for every owner. The latest
component HEAD is not the shipped revision. `sources/` and
`historical-parity-sources/` are gitignored local checkouts and never part of a
commit.

## Non-negotiable rules

1. **No unsupported success claims.** A start, handoff, registration or
   acknowledgment is not a completed refresh. Distinguish `REGISTER_PASS`,
   `SCHEDULE_PASS`, actual `TRIGGER`, `OPERATION_START` and verified
   `COMPLETE`. Separate simulated, CI, native-build and device evidence.
2. **Never edit recorded hashes, pins or expectations to make a check pass.**
   If evidence and code disagree, investigate which one is wrong; a frozen
   checkpoint is not permission to rewrite its expected values.
3. **A skipped test is not a pass.** Missing toolchains are reported as skips
   or limitations, never as success.
4. **Never weaken identity, team, certificate, authorization, entitlement,
   UUID, expiration or preservation checks** to make a refresh succeed.
5. **Keep secrets out.** Never commit or publish pairing records, Apple
   credentials, private keys, certificates with private material, tokens,
   raw provisioning payloads, private IP addresses or unnecessary device
   identifiers. Diagnostics are local by default.
6. **Preserve unrelated work.** Do not reset, clean or overwrite local
   modifications or ignored checkouts you did not create.
7. **Owner approval is required** before merging, publishing a stable release,
   closing unverified issues, or pushing unverified native changes upstream.
8. **Fail closed.** Uncertain mutations are not retried automatically, and an
   active safety lock is not cleared merely because a user asks again.

## Source pins and checkouts

- Read the exact revision from `ci/build/candidate-graph.json`; verify a
  checkout with `git -C <root> rev-parse HEAD` before trusting any file.
- Do not check out, fetch or mutate `sources/` unless the task requires it.
  When an exact revision is needed for audit, prefer an isolated
  `git worktree` over disturbing an existing checkout.
- Set `core.autocrlf=false` for exact-byte source worktrees. CRLF conversion
  changes hash-pinned bytes and produces false failures on Windows.

## Running tests

Python suites (from the repository root; Python 3.12 or newer):

```powershell
py -3.12 -B -m unittest discover -s tests -p 'test_NAME.py' -v
py -3.12 -B -m unittest discover -s tests/settings -t . -v
py -3.12 -B -m unittest discover -s tests -v
```

- Execution of product suites requires the exact pinned owner checkouts. Set
  `MAINTAINED_<OWNER>_TEST_SOURCE` (see [tests/owner_source.py](tests/owner_source.py))
  to an exact-pin checkout when auditing outside `sources/`.
- `tests/ci/**` modules need a direct command or discovery-pattern caller in a
  workflow; put dependency-free tests under the ordinary `tests/` discovery.
- Native Swift, clang, Xcode, simulator and device suites only run on macOS
  with their documented prerequisites. Windows can run portable Python
  controls only; POSIX-only APIs (`O_NOFOLLOW`, `mkfifo`, `killpg`, symlink
  privileges) and CRLF conversions fail there for platform reasons.

Always finish a change with `git diff --check`.

## Making changes

- Match the surrounding structure, naming and evidence style.
- New source pins, owner repositories or contract footprints require code
  review, not only a manifest edit.
- Keep generated evidence and its generating command together.
- Update the SSA workspace documents when a task changes state:
  `SSA_TASKS.md`, `SSA_PROGRESS.md` and `SSA_EVIDENCE.json` are the record.

## SSA task states

Use exactly one of: `DISCOVERED`, `REPRODUCED`, `ROOT_CAUSE_CONFIRMED`,
`FIX_IMPLEMENTED`, `TEST_VERIFIED`, `BUILD_VERIFIED`, `DEVICE_VERIFIED`,
`BLOCKED`, `PLATFORM_LIMITATION`. There is no generic "done".

## Readiness verdicts

Report them separately, never collapsed into one: `ENGINEERING_READY`,
`CI_VERIFIED`, `NATIVE_BUILD_VERIFIED`, `DEVICE_VALIDATION_PENDING`,
`DEVICE_VERIFIED`, `RELEASE_READY`.

## Fork IPA and patch workflow

## How the IPA is built (`.github/workflows/package-ipa.yml`)
- `scripts/patch_*.py` are applied to `NRG-Wardog/LiveContainer@3a56f3bef31f9bd5db2a30e6a5be289fa328cb34`
  (the LiveContainer commit the official v6.0.2 IPA was built from).
- Only `TweakLoader.dylib`, `LiveContainerSwiftUI` and `SideStoreSupport` are rebuilt and swapped into the
  official v6.0.2 IPA. The embedded SideStore service (`SideStoreApp.framework/SideStore`), the host
  bundle's string catalog and `scripts/templates/` are NOT used by this build.
  - Service-side behaviour can only be changed from `SideStoreSupport` code that runs inside the service
    process (e.g. `installSideStoreHooks` in `SideStoreSupport/SideStoreHooks.m`).
  - New UI strings are not in the catalog: `V3LocalizedText` would show "Some details are unavailable…".
    Render them verbatim with inline zh-Hans / zh-Hant / English copy (labels must match the catalog,
    e.g. zh-Hant 「帳號與簽署」「應用程式與資料」).
- The SideStore service source lives in `NRG-Wardog/SideStore` (`AltStore/AppDelegate.swift`,
  `AltStore/Core/Components/Keychain.swift`). It stores its Keychain items through KeychainAccess with
  `.synchronizable(true)`. `patch_signing_state_reset.py` keeps the `com.kdt.livecontainer*` items
  device-local (multi-device installs): once per device (local marker `migrated-v1`) it copies settled
  synchronizable items to local copies, then rewrites SecItem calls. Never delete synchronizable items (the
  deletion reaches the user's other devices), never copy again after the first pass (it would bring
  credentials back after a sign-out or reset), and never stop the rewrite without migrating the local items
  back.

- The IPA uses the upstream sign-in path. The workflow compares the final Swift inputs
  with the pinned checkout before Xcode builds them. The fork's Anisette auto-sync,
  provider selection and client configuration patches are retained for comparison
  only. Their unit tests run in isolation. The signing reset patch keeps the device-local
  Keychain and developer reset in Settings without modifying the sign-in screen.
- Earlier builds used `patch_anisette_client_config.py` for explicit client
  metadata overrides and a separate device-local `adiPb` reset. The exact retained
  service is `NRG-Wardog/SideStore@0493ed8acaa99e52739037f3d1a9009894c13635`
  (official v6.0.2 release-provenance.json, source_graph).
  Its `AnisetteConfigManager` reads `customAnisetteClientInfo` and
  `customAnisetteUserAgent` from its own standard defaults before file/default
  values. Do not write host defaults or modify `scripts/templates/` for this path.
  A blob-only reset must preserve `identifier`, account/certificate state, header
  preferences and synchronizable items; an unresolved identity journal blocks it.

## Refresh scheduler (`LiveContainerSwiftUI/App/AppDelegate.swift`, `scripts/patch_launch_refresh_policy.py`)
- In v6.0.2, recoverAfterLaunchOrResume() only settles prior work, including on background launches.
  Start foreground catch-up only through screenBecameActive() while the application is active.
  Keep the one-attempt hold per calendar period. A delivered background task owns its refresh.
- Retain v6.0.2's explicit device check for a lost lease. An idle snapshot alone cannot establish
  success or clear the uncertainty marker. Check the captured run before retiring a service.
- `Bundle.main/embedded.mobileprovision` is the install-time profile. A refresh renews the profile in the
  device's profile store, so never treat the bundled one as the current expiry once a verified refresh exists.
- Automatic runs (background task, launch/resume) need Wi-Fi and an already connected tunnel.
  Only manual runs may open LocalDevVPN. `patch_router_loopback.py` suppresses activation when
  it detects the on-LAN router pair. The service reads its own temporary `TunnelOverridePeerIp`
  at refresh time. Keep addresses out of the ledger and retain the original readiness checks.
- tests_patches/test_launch_refresh_policy.py compiles the patched scheduler with OS doubles.
  Add scenarios in tests_patches/scheduler_v602.swift for each scheduling change.

## Integrity manifest
`package-ipa.yml` and `tests/test_repository.py` are listed in `ci/contracts/integrity/manifest.json`.
After editing either file, update its sha256 there and then `MANIFEST_SHA256` in
`ci/contracts/integrity/verify.py` (sha256 of the manifest bytes), and run
`python3 -B ci/contracts/integrity/verify.py`.

## Verification
- Patch unit tests (also run by the workflow; the Objective-C/Swift harnesses need clang/swiftc):
  `python3 -m unittest discover -s tests_patches -p 'test_*.py'`
- Fork CI checks: `python3 -B ci/contracts/integrity/verify.py` and
  `python3 -B -m unittest discover -s tests/ci/integrity -p 'test_*.py'`
- Anchor check against the pinned source (temporary worktree, workflow order):
  ```
  git -C ../LiveContainer worktree add --detach /tmp/lc-pinned 3a56f3bef31f9bd5db2a30e6a5be289fa328cb34
  for s in patch_guest_orientation patch_launch_refresh_policy patch_refresh_recovery_deadlock \
           patch_cert_export_guidance patch_signing_state_reset \
           patch_refresh_dashboard patch_router_loopback; do
    python3 scripts/$s.py /tmp/lc-pinned; done
  python3 -B -m tests_patches.verify_upstream_signin /tmp/lc-pinned
  git -C ../LiveContainer worktree remove --force /tmp/lc-pinned
  ```
- No iOS SDK is installed locally; the full build only runs in GitHub Actions.
