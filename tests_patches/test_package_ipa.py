"""Exercise the actual release shell with a local stand-in for GitHub."""
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

from tests_patches import verify_upstream_signin as signin


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/package-ipa.yml"
COMMIT = "0123456789abcdef" * 2 + "01234567"
DIGEST = "b" * 64
IPA = "LiveContainer-SideStore-v6.0.2.ipa"

FAKE_GH = r"""
gh() {
    case "$1 $2" in
        "api repos/example/fork/commits/main") echo "$HEAD_SHA" ;;
        "api repos/example/fork/git/matching-refs/tags/v6.0.2-patch-0123456789ab") echo "$EXISTING_TAG" ;;
        "release view") test "$PUBLISHED" = yes ;;
        "release create") printf '%s\n' "$@" > created ;;
        *) echo "Unexpected call $*" >&2; exit 2 ;;
    esac
}
"""


class PackagedSignInTests(unittest.TestCase):
    def test_verify_final_sources_before_xcodebuild(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        apply = workflow.split("- name: Apply sidestore-auto-refresh patches", 1)[1].split("- name: Build Patched", 1)[0]
        self.assertNotIn("scripts/patch_anisette_", apply)
        self.assertIn("scripts/patch_signing_state_reset.py", apply)
        self.assertTrue(apply.rstrip().endswith("-m tests_patches.verify_upstream_signin ../LiveContainer)"))
        self.assertIn('b"[LC_KEYCHAIN_LOCAL]"', workflow)
        self.assertIn('assert token not in data', workflow)

    @unittest.skipUnless((WORKFLOW.parents[3] / "LiveContainer/.git").exists(), "Pinned LiveContainer unavailable")
    def test_upstream_check_catches_login_edits_and_service_hooks(self):
        owner = WORKFLOW.parents[3] / "LiveContainer"
        pin = "3a56f3bef31f9bd5db2a30e6a5be289fa328cb34"
        original = {path: subprocess.check_output(["git", "-C", str(owner), "show", f"{pin}:{path}"], text=True)
                    for path in (signin.SHELL, signin.SUPPORT, signin.HOOKS, *signin.MODELS)}
        signin.verify(original, original)
        for path, anchor in ((signin.SHELL, "struct V3PromptSection: View {"),
                             (signin.SHELL, "final class V3AuthStore: ObservableObject {"),
                             (signin.SHELL, "struct V3SignInView: View {"),
                             (signin.SUPPORT, "public func request(operation: String, target: String")):
            with self.subTest(anchor=anchor):
                changed = original[path].replace(anchor, anchor + " /* unexpected */", 1)
                with self.assertRaisesRegex(ValueError, "Upstream sign-in changed"):
                    signin.verify(original, {**original, path: changed})
        with self.assertRaisesRegex(ValueError, "Unexpected fork login patch"):
            signin.verify(original, {**original, signin.HOOKS: original[signin.HOOKS] +
                                     "LCPerformRequestedAnisetteClientMaintenance(container);"})


class IPAReleaseTests(unittest.TestCase):
    def run_release(self, *, head=COMMIT, tag="", published=False, expect_conflict=False):
        step = WORKFLOW.read_text().split("      - name: Publish GitHub Release\n", 1)[1]
        self.assertIn("if: github.ref == 'refs/heads/main'", step)
        script = textwrap.dedent(step.split("        run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                ["/bin/bash", "-c", FAKE_GH + script], cwd=directory, capture_output=True, text=True,
                env={"PATH": "/bin:/usr/bin", "GITHUB_SHA": COMMIT, "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "2",
                     "GITHUB_REPOSITORY": "example/fork", "GITHUB_SERVER_URL": "https://github.com",
                     "HEAD_SHA": head, "EXISTING_TAG": tag, "PUBLISHED": "yes" if published else "no",
                     "IPA_SHA256": DIGEST},
            )
            self.assertEqual(result.returncode, 1 if expect_conflict else 0, result.stderr)
            created = Path(directory) / "created"
            if not created.exists():
                return None
            args = created.read_text().splitlines()
            notes = (Path(directory) / args[args.index("--notes-file") + 1]).read_text()
            self.assertIn(DIGEST, notes)
            self.assertIn("/commit/" + COMMIT, notes)
            self.assertIn("/actions/runs/123/attempts/2)", notes)
            return args

    def test_tags_correspond_to_the_build_commit(self):
        for tag in ("", COMMIT):
            with self.subTest(tag=tag):
                args = self.run_release(tag=tag)
                self.assertEqual(args[:4], ["release", "create", "v6.0.2-patch-0123456789ab", IPA])
                self.assertEqual(args[args.index("--target") + 1], COMMIT)
                self.assertIn("--latest", args)

    def test_no_replacement_on_rerun_or_tag_conflict(self):
        self.assertIsNone(self.run_release(head="a" * 40))
        self.assertIsNone(self.run_release(tag=COMMIT, published=True))
        self.assertIsNone(self.run_release(tag="c" * 40, expect_conflict=True))
