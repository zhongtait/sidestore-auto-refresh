"""Unit tests for SideStore local-only Keychain patch (scripts/patch_sidestore_keychain_local.py)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "sidestore_keychain_local_patch", ROOT / "scripts/patch_sidestore_keychain_local.py"
)
patch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(patch)

FIXTURE_HOOKS = """#include "../LiveContainer/utils.h"
#include "../LiveContainer/LCSharedUtils.h"
#include "XPCServer.h"

@import UserNotifications;

void installSideStoreHooks(void) {
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        NSBundle *hostBundle = NSUserDefaults.lcMainBundle;
        NSLog(@"[SIDESTORE_STARTUP] hooks_installed host_bundle=%@", hostBundle.bundleIdentifier);
    });
}
"""


class SideStoreKeychainLocalPatchTests(unittest.TestCase):
    def test_patch_applies_cleanly_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            support_dir = root / "SideStoreSupport"
            support_dir.mkdir(parents=True)
            hooks_file = support_dir / "SideStoreHooks.m"
            hooks_file.write_text(FIXTURE_HOOKS, encoding="utf-8")

            self.assertTrue(patch.patch_repository(root))
            content = hooks_file.read_text(encoding="utf-8")
            self.assertIn(patch.MARKER, content)
            self.assertIn("ss_copyLocalOnlyKeychainDict", content)
            self.assertIn("ss_SecItemAdd", content)
            self.assertIn("ss_SecItemCopyMatching", content)
            self.assertIn("ss_SecItemUpdate", content)
            self.assertIn("ss_SecItemDelete", content)
            self.assertIn("installSideStoreKeychainLocalHooks();", content)
            self.assertIn("kCFBooleanFalse", content)

            self.assertFalse(patch.patch_repository(root))
            self.assertEqual(content, hooks_file.read_text(encoding="utf-8"))

    def test_fails_closed_on_missing_anchor(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            support_dir = root / "SideStoreSupport"
            support_dir.mkdir(parents=True)
            hooks_file = support_dir / "SideStoreHooks.m"
            hooks_file.write_text(
                FIXTURE_HOOKS.replace("NSBundle *hostBundle = NSUserDefaults.lcMainBundle;", "// changed"),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                patch.patch_repository(root)


if __name__ == "__main__":
    unittest.main()
