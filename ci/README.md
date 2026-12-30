# Build and validation

Run **Build and package pinned maintained graph** through
[`native-build.yml`](../.github/workflows/native-build.yml) on the reviewed branch.
It records exact component revisions and produces an experimental IPA with
same-run qualification evidence. It does not publish a release automatically.
See [build details](build/contracts/README.md).

## Patched IPA for this fork

Use [`package-ipa.yml`](../.github/workflows/package-ipa.yml) in GitHub Actions.
It runs on pushes to `main` that change `scripts/`, `tests_patches/`, or the
workflow itself. You can also select **Run workflow** in Actions.

The workflow tests the patches, applies them to the pinned LiveContainer
source, and verifies the upstream v6.0.1 IPA against its SHA-256. It replaces
only the `TweakLoader`, `LiveContainerSwiftUI`, and `SideStoreSupport` binaries
and records the build in `Info.plist`. The embedded SideStore service stays
at the upstream version.

Get `LiveContainer-SideStore-v6.0.1.ipa` from the
[latest release](https://github.com/zhongtait/sidestore-auto-refresh/releases/latest).
Each new release has a tag for the commit it was built from. Verify the IPA
against the SHA-256 on its release page or in the build summary.
Only the current tip of `main` can publish. Other branches and superseded commits
produce Actions artifacts only. Rerunning an already published commit leaves
its original release unchanged. Follow the build link in the release notes
to find the exact run attempt that produced the published IPA.

Run the fork checks locally on macOS with Python 3, Clang, and Swift installed.

```sh
python3 -B -m unittest discover -s tests_patches -p 'test_*.py'
python3 -B ci/contracts/integrity/verify.py
python3 -B -m unittest discover -s tests/ci/integrity -p 'test_*.py'
```

## Layout

- `build/`: source acquisition, pinned graph, compiler and build receipts.
- `qualification/`: native runtime, language, database, VPN and other product checks.
- `packaging/`: IPA admission, size analysis and exact-input recompression.
- `contracts/`: source integrity and component integration inventories.
- `diagnostics/`: error classification and presentation coverage.
- `artifacts/`: authenticated, bounded artifact retrieval.
- [`../tests/ci/`](../tests/ci/): synthetic controls for these tools.

## Product regression gate

The repository contract workflow acquires the exact component graph before
running every module in `contracts/product-tests.json` on macOS through the
required-test runner. No skips are allowed. It retains test timings and failure
logs. This source and native-fixture gate does not replace the full IPA build.

## Focused checks

`focused-diagnostics.yml` runs language, multitasking, VPN, database startup and
refresh-truth checks independently. Select one suite or `all`. Pull requests
changing this dispatcher or its scoped reader run all five jobs. Each retains
failure evidence; none packages an app or replaces full native qualification.

`package-optimization.yml` is a separate exact-input Zopfli experiment. Its sealed
manifests and reviewed source snapshots are evidence, not current build inputs.
Never substitute a newer artifact or rewrite historical hashes to make it pass.

`issue-type.yml` is not a check. It sets the type of a new issue that was written
with a form, and it can change nothing except issues. See
[issue types and labels](../CONTRIBUTING.md#issue-types-and-labels).

Passing synthetic fixtures is not device qualification. Keep credentials,
pairing records, private keys and personal logs out of the repository.
