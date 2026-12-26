"""Exercise the actual release shell with a local stand-in for GitHub."""
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/package-ipa.yml"
COMMIT = "0123456789abcdef" * 2 + "01234567"
DIGEST = "b" * 64
IPA = "LiveContainer-SideStore-v6.0.1.ipa"

FAKE_GH = r"""
gh() {
    case "$1 $2" in
        "api repos/example/fork/commits/main") echo "$HEAD_SHA" ;;
        "api repos/example/fork/git/matching-refs/tags/v6.0.1-patch-0123456789ab") echo "$EXISTING_TAG" ;;
        "release view") test "$PUBLISHED" = yes ;;
        "release create") printf '%s\n' "$@" > created ;;
        *) echo "Unexpected call $*" >&2; exit 2 ;;
    esac
}
"""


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
                self.assertEqual(args[:4], ["release", "create", "v6.0.1-patch-0123456789ab", IPA])
                self.assertEqual(args[args.index("--target") + 1], COMMIT)
                self.assertIn("--latest", args)

    def test_no_replacement_on_rerun_or_tag_conflict(self):
        self.assertIsNone(self.run_release(head="a" * 40))
        self.assertIsNone(self.run_release(tag=COMMIT, published=True))
        self.assertIsNone(self.run_release(tag="c" * 40, expect_conflict=True))
