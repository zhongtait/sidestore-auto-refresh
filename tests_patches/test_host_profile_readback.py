"""Exercise the shipped NSObject observer, Swift reflection and evidence policy."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from scripts import patch_launch_refresh_policy as patch

ROOT = Path(__file__).resolve().parents[1]
OWNER = ROOT.parent / "LiveContainer"
PIN = "3a56f3bef31f9bd5db2a30e6a5be289fa328cb34"


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc") and shutil.which("clang")
                     and (OWNER / ".git").exists(), "Darwin compilers and pinned LiveContainer required")
class HostProfileReadbackTests(unittest.TestCase):
    def test_native_readback_and_host_evidence(self):
        support = subprocess.check_output(["git", "-C", str(OWNER), "show", f"{PIN}:{patch.SUPPORT_PATH}"], text=True)
        for before, after, count in patch.SUPPORT_EDITS:
            self.assertEqual(support.count(before), count)
            support = support.replace(before, after)
        policy = support[support.index("public struct CombinedRefreshTargetPlan:"):
                         support.index("enum V3SharedAppGroup {")]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            swift = root / "policy.swift"
            (root / "HostReadbackTest.h").write_text("""#import <Foundation/Foundation.h>
id _Nonnull TestBegin(NSString * _Nonnull runID, NSURL * _Nonnull bundleURL);
NSData * _Nullable TestFinish(id _Nonnull token, NSData * _Nullable payload);
NSUInteger TestCaptureCount(id _Nonnull token);
BOOL TestIsInvalid(id _Nonnull token);
""")
            subprocess.run(["clang", "-fobjc-arc", "-Wall", "-Werror",
                            "-I", str(ROOT / "scripts/transport"), "-I", str(root), "-c",
                            str(Path(__file__).with_name("host_profile_readback.m")), "-o", str(root / "observer.o")],
                           check=True, timeout=60)
            swift.write_text("import Foundation\nimport CoreFoundation\n" + policy + "\n" +
                             patch.HOST_SERVICE_READBACK + "\n" +
                             Path(__file__).with_name("host_profile_operation.swift").read_text() + "\n" +
                             Path(__file__).with_name("host_profile_evidence.swift").read_text())
            binary = root / "policy"
            subprocess.run(["swiftc", "-swift-version", "5", "-O", "-module-name", "SideStore", "-parse-as-library",
                            "-import-objc-header", str(root / "HostReadbackTest.h"),
                            str(swift), str(root / "observer.o"), "-o", str(binary)],
                           check=True, timeout=120)
            self.assertIn("HOST_READBACK_POLICY_PASS", subprocess.check_output([str(binary), str(root)],
                                                                                 text=True, timeout=20))


if __name__ == "__main__":
    unittest.main()
