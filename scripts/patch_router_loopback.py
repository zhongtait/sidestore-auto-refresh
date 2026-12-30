#!/usr/bin/env python3
"""Prefer two same-subnet utun host routes in the retained SideStore service.

Apply after the scheduler patch. SideStore dc3f5d7f binds ConnectionConfig
to a live read of TunnelOverridePeerIp. Minimuxer 49c430dc tests this hint
and requires a reachable derived tunnel before accepting any override.
"""
from __future__ import annotations

from pathlib import Path
import sys

if __package__:
    from ._router_loopback_preflight import APP_EDITS, SHELL_EDITS
else:
    from _router_loopback_preflight import APP_EDITS, SHELL_EDITS

MARKER = "LC_ROUTER_LOOPBACK_V1"
SWIFT = Path(__file__).with_name("transport") / "RouterLoopback.swift"
SUPPORT = Path("SideStoreSupport/SideStore.swift")
CLIENT = Path("SideStoreSupport/XPCClient.m")
APP = Path("LiveContainerSwiftUI/App/AppDelegate.swift")
SHELL = Path("LiveContainerSwiftUI/Views/V3UnifiedShell.swift")

# Run only at a refresh boundary inside the service process. The host emits
# binary plists. Check for the two ASCII tags before using the pinned decoder
# so normal polls and authentication messages do not get decoded a second time.
BRIDGE = '''
@_cdecl("LCRefreshRouterLoopback")
func LCRefreshRouterLoopback(_ runID: NSString?, _ command: NSData?) {
    guard #available(iOS 26.4, *) else { return }
    if let command {
        guard command.length <= V3WireContract.requestLimit else { return }
        let data = command as Data
        guard data.range(of: Data("opStart".utf8)) != nil,
              data.range(of: Data("refreshApp".utf8)) != nil,
              let request = V3WireContract.decodeRequest(data),
              request["operation"] as? String == "opStart",
              let payload = request["payload"] as? [String: Any],
              payload["kind"] as? String == "refreshApp" else { return }
        _ = LCRouterLoopback.apply(peer: LCRouterLoopback.preferredPeer, defaults: .standard)
        return
    }
    // Ignore stale host calls before touching the process-wide preference.
    // The retained service separately validates its admission and journal.
    guard let run = runID as String?, UUID(uuidString: run)?.uuidString == run,
          let store = V3SharedAppGroup.sharedUserDefaults(),
          store.string(forKey: "liveContainerAutoRefreshExpectedRunID") == run else { return }
    let active = store.string(forKey: "liveContainerAutoRefreshActiveRunID")
    guard active == nil || active == run else { return }
    let hint = LCRouterLoopback.apply(peer: LCRouterLoopback.preferredPeer, defaults: .standard)
    // This bounded scheduler status is never transport or verification evidence.
    guard active == run else { return }
    store.set(["run_id": run, "hint": hint.rawValue], forKey: LCRouterLoopback.observationKey)
}

'''

CLIENT_EDITS = (
    ("void installSideStoreHooks(void);", """void installSideStoreHooks(void);
// LC_ROUTER_LOOPBACK_V1
extern void LCRefreshRouterLoopback(NSString * _Nullable runID, NSData * _Nullable command);""", 1),
    ("        [service execute:request reply:reply];",
     "        LCRefreshRouterLoopback(nil, request);\n        [service execute:request reply:reply];", 1),
    ("        [service refreshForHost:runID admissionID:dispatchAdmissionID progress:^(double value) {",
     """        LCRefreshRouterLoopback(runID, nil);
        [service refreshForHost:runID admissionID:dispatchAdmissionID progress:^(double value) {""", 1),
)


def patch_repository(root: Path) -> bool:
    anchor = "// V3_HOST_COMMAND_BRIDGE_V1"
    code = SWIFT.read_text(encoding="utf-8")
    edits = {
        SUPPORT: ((anchor, code + BRIDGE + anchor, 1),),
        CLIENT: CLIENT_EDITS,
        APP: APP_EDITS,
        SHELL: SHELL_EDITS,
    }
    sources = {path: (root / path).read_text(encoding="utf-8") for path in edits}
    if any(MARKER in text for text in sources.values()):
        if not all(sources[path].count(after) == count
                   for path, changes in edits.items() for _, after, count in changes):
            raise ValueError("Partial router loopback patch; use pristine pinned inputs")
        return False
    for path, changes in edits.items():
        for before, after, count in changes:
            if sources[path].count(before) != count:
                raise ValueError(f"{path}: expected {count} router loopback anchor(s): {before[:90]}")
            sources[path] = sources[path].replace(before, after)
    for path, text in sources.items():
        (root / path).write_text(text, encoding="utf-8")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: patch_router_loopback.py <LiveContainer source>")
    changed = patch_repository(Path(sys.argv[1]))
    print("Router loopback patch " + ("applied" if changed else "already applied"))
