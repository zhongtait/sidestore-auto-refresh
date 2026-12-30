"""Regression checks for v6.0.2 refresh recovery, ownership and delayed replies."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts import patch_refresh_recovery_deadlock as recovery
from tests.support.product_sources import declaration_end

OWNER = Path(__file__).resolve().parents[2] / "LiveContainer"
PIN = "3a56f3bef31f9bd5db2a30e6a5be289fa328cb34"
SUPPORT = Path("SideStoreSupport/SideStore.swift")
SHELL = Path("LiveContainerSwiftUI/Views/V3UnifiedShell.swift")


def declaration(source, signature):
    at = source.index(signature)
    return source[at:declaration_end(source, at)]


@unittest.skipUnless((OWNER / ".git").exists(), "Pinned LiveContainer checkout unavailable")
class RefreshRecoveryDeadlockPatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = {p: subprocess.check_output(["git", "-C", str(OWNER), "show", f"{PIN}:{p}"])
                        for p in (SHELL, SUPPORT)}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, data in self.original.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_bytes(data)

    def test_explicit_reconciliation_and_snapshot_authority(self):
        self.assertTrue(recovery.patch_repository(self.root))
        shell = (self.root / SHELL).read_text()
        self.assertEqual((self.root / SUPPORT).read_bytes(), self.original[SUPPORT])
        self.assertIn(recovery.ACCEPT_NEW, shell)
        self.assertNotIn('return true', recovery.ACCEPT_NEW)
        self.assertIn(recovery.CLEAR_STALE_UNCERTAIN_NEW, shell)
        self.assertIn(recovery.RETIRE_NEW, shell)
        self.assertEqual(shell.count('request(operation: "refreshAdmissionReconcile"'), 1)
        self.assertEqual(shell.count('status.reconcileLostRefreshAfterDeviceCheck()'), 2)
        method = declaration(shell, 'func reconcileLostRefreshAfterDeviceCheck()')
        for token in ('target: runID, payload: ["userConfirmed": true]',
                      'reply["runID"] as? String == runID', 'strictBool(reply["released"]) == true',
                      'strictBool(reply["reconciled"]) == true', 'schedulerTicket.runID == runID',
                      'acknowledgeUncertaintyAfterUserDeviceCheck(schedulerTicket)'):
            self.assertIn(token, method)
        self.assertNotIn('reconcileLostRefreshAfterDeviceCheck', declaration(shell, 'func applyFullRecoveryEvidence('))
        self.assertFalse(recovery.patch_repository(self.root))
        self.assertEqual((self.root / SHELL).read_text(), shell)

    def test_anchor_drift_rejects_without_writing(self):
        for name, token in ((SUPPORT, 'var hasLiveOwner: Bool { isActive && !ownerLost }'),
                            (SHELL, recovery.RETIRE_OLD), (SHELL, recovery.CLEAR_STALE_UNCERTAIN_OLD),
                            (SHELL, 'acknowledgeUncertaintyAfterUserDeviceCheck(schedulerTicket)'),
                            (SHELL, recovery.ACCEPT_OLD)):
            with self.subTest(token=token[:55]):
                path = self.root / name
                data = self.original[name].replace(token.encode(), b'// drift')
                self.assertNotEqual(data, self.original[name])
                path.write_bytes(data)
                before = [(self.root / f).read_bytes() for f in self.original]
                with self.assertRaises(ValueError):
                    recovery.patch_repository(self.root)
                self.assertEqual(before, [(self.root / f).read_bytes() for f in self.original])
                path.write_bytes(self.original[name])
        recovery.patch_repository(self.root)
        path = self.root / SHELL
        path.write_text(path.read_text().replace(recovery.RETIRE_NEW, recovery.RETIRE_OLD))
        with self.assertRaisesRegex(ValueError, 'Partial'):
            recovery.patch_repository(self.root)

    @unittest.skipUnless(shutil.which('swiftc'), 'Swift compiler unavailable')
    def test_delayed_release_and_verified_manifest_cleanup(self):
        recovery.patch_repository(self.root)
        shell = (self.root / SHELL).read_text()
        support = (self.root / SUPPORT).read_text()
        first = support.index('public struct CombinedRefreshTargetPlan:')
        last = support.index('enum V3SharedAppGroup {', first)
        source = 'import Foundation\nimport CoreFoundation\n' + support[first:last]
        source += declaration(shell, 'enum V3DirectRefreshRunClaimPolicy {') + '\n'
        source += (Path(__file__).with_name('recovery_v602.swift').read_text()
                   .replace('/*ownership*/', declaration(shell, 'enum V3RecoveryCompletionPolicy {'))
                   .replace('/*confirm*/', declaration(shell, 'func reconcileLostRefreshAfterDeviceCheck()'))
                   .replace('/*cleanup*/', recovery.CLEAR_STALE_UNCERTAIN_NEW))
        file = self.root / 'Recovery.swift'
        exe = self.root / 'check'
        file.write_text(source)
        result = subprocess.run(['swiftc', '-parse-as-library', str(file), '-o', str(exe)],
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('RECOVERY_PASS', run.stdout)


if __name__ == '__main__':
    unittest.main()
