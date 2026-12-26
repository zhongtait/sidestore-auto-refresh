# Notes for agents

## How the IPA is built (`.github/workflows/package-ipa.yml`)
- `scripts/patch_*.py` are applied to `NRG-Wardog/LiveContainer@5d2498d4dfffa14c031ca1481ab9f3417bfccc3f`
  (the LiveContainer commit the official v6.0.1 IPA was built from).
- Only `TweakLoader.dylib`, `LiveContainerSwiftUI` and `SideStoreSupport` are rebuilt and swapped into the
  official v6.0.1 IPA. The embedded SideStore service (`SideStoreApp.framework/SideStore`), the host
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

- `patch_anisette_client_config.py` uses the same startup hook for explicit client
  metadata overrides and a separate device-local `adiPb` reset. The exact retained
  service is `NRG-Wardog/SideStore@dc3f5d7ffc8a21e8ee0fbc1137572e782f0bd223`
  (official builder `02eef205`'s `ci/issues-native/candidate-graph.json`).
  Its `AnisetteConfigManager` reads `customAnisetteClientInfo` and
  `customAnisetteUserAgent` from its own standard defaults before file/default
  values. Do not write host defaults or modify `scripts/templates/` for this path.
  A blob-only reset must preserve `identifier`, account/certificate state, header
  preferences and synchronizable items; an unresolved identity journal blocks it.

## Refresh scheduler (`LiveContainerSwiftUI/App/AppDelegate.swift`, `scripts/patch_launch_refresh_policy.py`)
- `recoverAfterLaunchOrResume()` runs in `didFinishLaunching` (background launches included) and on every
  scene activation. A refresh it starts during a background launch takes the run away from the BG task
  (`RUN_COALESCED`, the task completes at once and iOS suspends the app mid-refresh). Keep its
  `applicationState != .background` guard and the one-attempt-per-schedule-period hold.
- `Bundle.main/embedded.mobileprovision` is the install-time profile. A refresh renews the profile in the
  device's profile store, so never treat the bundled one as the current expiry once a verified refresh exists.
- Automatic runs (background task, launch/resume) need Wi-Fi and an already connected tunnel.
  Only manual runs may open LocalDevVPN. `patch_router_loopback.py` suppresses activation when
  it detects the on-LAN router pair. The service reads its own temporary `TunnelOverridePeerIp`
  at refresh time. Keep addresses out of the ledger and retain the original readiness checks.
- `tests_patches/test_launch_refresh_policy.py` runs the shipped `recoverAfterLaunchOrResume()` and
  `schedule()` fragments in a stand-in scheduler; add a scenario there for every scheduling change.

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
  git -C ../LiveContainer worktree add --detach /tmp/lc-pinned 5d2498d4dfffa14c031ca1481ab9f3417bfccc3f
  for s in patch_guest_orientation patch_launch_refresh_policy patch_refresh_recovery_deadlock \
           patch_anisette_autosync patch_cert_export_guidance patch_signing_state_reset \
           patch_refresh_dashboard patch_anisette_client_config patch_router_loopback; do
    python3 scripts/$s.py /tmp/lc-pinned; done
  git -C ../LiveContainer worktree remove --force /tmp/lc-pinned
  ```
- No iOS SDK is installed locally; the full build only runs in GitHub Actions.
