#!/usr/bin/env python3
"""Present valid recovery evidence and settle exact, confirmed run markers.

The retained v6.0.2 service owns durable admission. Only its explicit
user-confirmed device check can release an unresolved lost lease.
"""
from __future__ import annotations

from pathlib import Path
import sys

MARKER = "V3_REFRESH_RECOVERY_DEADLOCK_FIX_V1"

ACCEPT_OLD = """    @discardableResult
    func accept(_ snapshot: [String: Any]) -> Bool {
        guard V3ServiceBridge.shared.statusReplyMayApply(snapshot) else {
            _ = acceptRecoveryEvidence(snapshot)
            return false
        }"""

ACCEPT_NEW = """    @discardableResult
    func accept(_ snapshot: [String: Any]) -> Bool {
        guard V3ServiceBridge.shared.statusReplyMayApply(snapshot) else {
            if acceptRecoveryEvidence(snapshot) {
                // V3_REFRESH_RECOVERY_DEADLOCK_FIX_V1
                // The service answered, but recovery evidence is not a full status
                // snapshot: callers must not report it as applied.
                connected = true
            }
            return false
        }"""

RETIRE_OLD = """                V3ServiceBridge.shared.retireReconciledRefreshService(runID: runID)
                // A delayed completion never clears or overwrites a newer run.
                guard V3RecoveryCompletionPolicy.owns(current: unresolvedRefreshRecoveryRunID,
                                                      captured: runID) else { return }
                unresolvedRefreshRecoveryRunID = nil"""

RETIRE_NEW = """                // A delayed completion must not stop the service of a newer run.
                guard V3RecoveryCompletionPolicy.owns(current: unresolvedRefreshRecoveryRunID,
                                                      captured: runID) else { return }
                V3ServiceBridge.shared.retireReconciledRefreshService(runID: runID)
                unresolvedRefreshRecoveryRunID = nil"""

CLEAR_STALE_UNCERTAIN_OLD = """        let locallyUnresolved = unresolvedOperationRecovery != nil ||
            unresolvedRefreshRecoveryRunID != nil || unresolvedRecoveryJournalUnreadable ||
            unresolvedDirectRecovery != nil
        V3ServiceBridge.shared.setHostRecoveryHold(recoveryHold || locallyUnresolved)"""

CLEAR_STALE_UNCERTAIN_NEW = CLEAR_STALE_UNCERTAIN_OLD + """
        // An idle status snapshot only tells us the service is available.
        // Require the same per-run evidence as the native completion callback.
        let uncertainKey = "liveContainerAutoRefreshUncertainMutationRunID"
        guard !locallyUnresolved, V3ServiceBridge.strictBool(snapshot["recoveryHold"]) == false,
              V3ServiceBridge.strictBool(snapshot["busy"]) == false,
              V3ServiceBridge.strictBool(snapshot["activeMutation"]) == false,
              let defaults = V3SharedAppGroup.sharedUserDefaults(),
              let runID = defaults.string(forKey: uncertainKey),
              UUID(uuidString: runID)?.uuidString == runID,
              defaults.string(forKey: "liveContainerAutoRefreshActiveRunID") == nil,
              defaults.object(forKey: V3DirectRefreshRunClaimPolicy.defaultsKey) == nil,
              !defaults.bool(forKey: "liveContainerAutoRefreshHostHandoff"),
              let manifest = defaults.dictionary(forKey: "liveContainerAutoRefreshVerification"),
              manifest["host_handoff"] == nil || V3ServiceBridge.strictBool(manifest["host_handoff"]) == false,
              V3RefreshEvidencePolicy.canClearUncertainty(manifest, runID: runID),
              defaults.string(forKey: uncertainKey) == runID else { return }
        defaults.removeObject(forKey: uncertainKey)
        LiveContainerAutoRefreshScheduler.schedule()"""


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise ValueError(f"Could not find unique {label} anchor (found {count})")
    return text.replace(old, new, 1)


def patch_repository(target_dir: Path) -> bool:
    side_store = target_dir / "SideStoreSupport/SideStore.swift"
    v3_shell = target_dir / "LiveContainerSwiftUI/Views/V3UnifiedShell.swift"

    if not side_store.is_file():
        raise FileNotFoundError(f"Missing SideStore.swift at {side_store}")
    if not v3_shell.is_file():
        raise FileNotFoundError(f"Missing V3UnifiedShell.swift at {v3_shell}")

    support = side_store.read_text(encoding="utf-8")
    shell = v3_shell.read_text(encoding="utf-8")
    # v6.0.2 already distinguishes live ownership from a lost lease. Keep
    # the service's durable admission fence and its explicit device check.
    for required in ("var hasLiveOwner: Bool { isActive && !ownerLost }",
                     "public func statusReplyMayApplyRecoveryEvidence("):
        if support.count(required) != 1:
            raise ValueError(f"Missing v6.0.2 recovery contract: {required}")
    for required in ("let schedulerTicket = LiveContainerAutoRefreshScheduler.uncertaintyTicket()",
                     "acknowledgeUncertaintyAfterUserDeviceCheck(schedulerTicket)",
                     'payload: ["userConfirmed": true]'):
        if required not in shell:
            raise ValueError(f"Missing explicit device check: {required}")
    if MARKER in shell:
        if any(shell.count(block) != 1 for block in (ACCEPT_NEW, RETIRE_NEW, CLEAR_STALE_UNCERTAIN_NEW)):
            raise ValueError("Partial refresh recovery patch; use a clean pinned checkout")
        return False
    shell = replace_once(shell, RETIRE_OLD, RETIRE_NEW, "reconciliation ownership")
    shell = replace_once(shell, ACCEPT_OLD, ACCEPT_NEW, "accept() in V3UnifiedShell.swift")
    shell = replace_once(shell, CLEAR_STALE_UNCERTAIN_OLD, CLEAR_STALE_UNCERTAIN_NEW,
                         "applyFullRecoveryEvidence in V3UnifiedShell.swift")
    v3_shell.write_text(shell, encoding="utf-8")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: patch_refresh_recovery_deadlock.py <path-to-LiveContainer>", file=sys.stderr)
        sys.exit(1)
    applied = patch_repository(Path(sys.argv[1]))
    print(f"Patch applied: {applied}")
