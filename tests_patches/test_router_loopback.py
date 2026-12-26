"""Exercise route selection and both service entry points without starting a device session."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from scripts import patch_router_loopback as patch
from tests.support.product_sources import declaration_end


ROOT = Path(__file__).resolve().parents[1]
OWNER = ROOT.parent / "LiveContainer"
PIN = "5d2498d4dfffa14c031ca1481ab9f3417bfccc3f"


def pinned(path):
    return subprocess.check_output(["git", "-C", str(OWNER), "show", f"{PIN}:{path}"], text=True)


def declaration(source, marker):
    start = source.index(marker)
    return source[start:declaration_end(source, start)]


class RouterPatchTests(unittest.TestCase):
    def test_patch_order_and_build_checks(self):
        workflow = (ROOT / ".github/workflows/package-ipa.yml").read_text()
        step = "python3 sidestore-auto-refresh/scripts/patch_router_loopback.py LiveContainer"
        self.assertEqual(workflow.count(step), 1)
        self.assertLess(workflow.index("patch_launch_refresh_policy.py"), workflow.index(step))
        self.assertLess(workflow.index(step), workflow.index("Build Patched Components"))
        self.assertEqual(workflow.count('b"TunnelOverridePeerIp"'), 2)
        self.assertIn('b"router_loopback_pair"', workflow)

    def test_missing_anchor_or_partial_patch_does_not_change_any_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = {patch.SUPPORT: "// V3_HOST_COMMAND_BRIDGE_V1"}
            for path, edits in [(patch.CLIENT, patch.CLIENT_EDITS), (patch.APP, patch.APP_EDITS),
                                (patch.SHELL, patch.SHELL_EDITS)]:
                files[path] = "\n".join(old for old, _, count in edits for _ in range(count))
            for path, text in files.items():
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(text)
            for broken in ("missing anchor", patch.MARKER):
                (root / patch.SHELL).write_text(broken)
                before = [(root / path).read_bytes() for path in files]
                with self.assertRaises(ValueError):
                    patch.patch_repository(root)
                self.assertEqual(before, [(root / path).read_bytes() for path in files])


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "Darwin Swift SDK required")
class RouterRuntimeTests(unittest.TestCase):
    def test_darwin_route_dump_and_process_only_preference(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "routes"
            subprocess.run(["swiftc", "-parse-as-library", "-swift-version", "5", str(patch.SWIFT),
                            str(Path(__file__).with_name("router_loopback.swift")), "-o", str(binary)], check=True)
            self.assertIn("ROUTER_LOOPBACK_PASS", subprocess.check_output([str(binary)], text=True, timeout=10))

    @unittest.skipUnless((OWNER / ".git").exists(), "Pinned LiveContainer checkout unavailable")
    def test_service_bridge_uses_real_request_validator_and_leaves_commands_unchanged(self):
        support = pinned(patch.SUPPORT)
        client = pinned(patch.CLIENT)
        for old, new, count in patch.CLIENT_EDITS:
            self.assertEqual(client.count(old), count)
            client = client.replace(old, new)
        # Link the injected Objective-C calls to the actual Swift entry point.
        # Only replace the device route snapshot and cross-process store.
        source = patch.SWIFT.read_text()
        source = source.replace(declaration(source, "public static var preferredPeer: String? {"),
                                "static var preferredPeer: String?")
        wire = (declaration(support, "public struct V3AuthServiceSnapshot: Equatable {") + "\n" +
                declaration(support, "enum V3WireContract {"))
        bridge = client[client.index("extern void LCRefreshRouterLoopback"):client.index("@implementation SideStoreClient")]
        bridge += OBJC_SERVICE + declaration(client, "- (void)v3Execute:")
        bridge += "\n" + declaration(client, "- (void)refreshAllAppsWithIdentifier:(NSString*)identifier mangledTypeName:(NSString *)mangledTypeName refreshRunID:(NSString* _Nonnull)")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Client.h").write_text(OBJC_HEADER)
            (root / "Client.m").write_text('#import "Client.h"\n' + bridge + "\n@end\n")
            (root / "Service.swift").write_text(source + "\n" + wire + "\n" + patch.BRIDGE + SWIFT_SERVICE)
            subprocess.run(["clang", "-fobjc-arc", "-c", "Client.m", "-o", "Client.o"], cwd=root, check=True)
            subprocess.run(["swiftc", "-swift-version", "5", "-parse-as-library", "-O", "-import-objc-header",
                            "Client.h", "Service.swift", "Client.o", "-o", "service"], cwd=root, check=True)
            self.assertIn("SERVICE_PASS", subprocess.check_output([str(root / "service")], cwd=root,
                                                                  text=True, timeout=10))


OBJC_HEADER = """
#import <Foundation/Foundation.h>
@interface SideStoreClient : NSObject
- (void)v3Execute:(NSData * _Nonnull)request reply:(void (^ _Nonnull)(NSData * _Nonnull))reply;
- (void)refreshAllAppsWithIdentifier:(NSString * _Nonnull)identifier mangledTypeName:(NSString * _Nonnull)name
    refreshRunID:(NSString * _Nonnull)run admissionID:(NSString * _Nonnull)admission
    NS_SWIFT_NAME(refreshAll(_:_:_:_:));
@end
"""

OBJC_SERVICE = """
@protocol RefreshServer
- (void)updateHostProgress:(double)value runID:(NSString *)runID admissionID:(NSString *)admissionID;
- (void)finishHostRefresh:(NSString *)error runID:(NSString *)runID admissionID:(NSString *)admissionID verification:(NSData *)verification;
@end
@interface V3SideStoreService : NSObject <V3CommandService>
@property id<RefreshServer> server;
@end
@implementation V3SideStoreService
+ (void)execute:(NSData *)request reply:(void (^)(NSData *))reply { reply(request); }
+ (void)refreshForHost:(NSString *)runID admissionID:(NSString *)admissionID progress:(void (^)(double))progress
            completion:(void (^)(NSString *, NSData *))completion { completion(nil, nil); }
@end
static V3SideStoreService *handler;
@implementation SideStoreClient
+ (void)initialize { handler = [V3SideStoreService new]; }
- (void)reportHostRefreshUnavailable:(NSString *)run admissionID:(NSString *)admission server:(id)server { abort(); }
"""

SWIFT_SERVICE = r"""
enum V3SharedAppGroup {
    static let suite = "test.lc.service." + UUID().uuidString
    static func sharedUserDefaults() -> UserDefaults? { UserDefaults(suiteName: suite) }
}

@main struct ServiceTests {
    static func main() {
        let client = SideStoreClient()
        let defaults = UserDefaults.standard
        let shared = V3SharedAppGroup.sharedUserDefaults()!
        defer { shared.removePersistentDomain(forName: V3SharedAppGroup.suite) }
        let run = UUID().uuidString
        let key = "TunnelOverridePeerIp"
        let peer = "192.168.1.241"
        defaults.register(defaults: ["useLocalVPN": true])
        LCRouterLoopback.preferredPeer = peer
        shared.set(run, forKey: "liveContainerAutoRefreshActiveRunID")
        shared.set(run, forKey: "liveContainerAutoRefreshExpectedRunID")
        client.refreshAll("test", "test", run, UUID().uuidString)
        precondition(defaults.string(forKey: key) == peer)
        let receipt = shared.dictionary(forKey: LCRouterLoopback.observationKey) as? [String: String]
        precondition(receipt == ["run_id": run, "hint": "registered"])
        LCRouterLoopback.preferredPeer = nil
        client.refreshAll("test", "test", UUID().uuidString, UUID().uuidString)
        precondition(defaults.string(forKey: key) == peer)
        precondition(shared.dictionary(forKey: LCRouterLoopback.observationKey) as? [String: String] == receipt)
        shared.removeObject(forKey: "liveContainerAutoRefreshActiveRunID")
        client.refreshAll("test", "test", run, UUID().uuidString)
        precondition(defaults.string(forKey: key) == "")
        LCRouterLoopback.preferredPeer = peer
        func command(_ op: String, kind: String, valid: Bool = true) -> Data {
            let target = "x-coredata://" + UUID().uuidString + "/InstalledApp/p1"
            let request: [String: Any] = ["version": 1, "operation": op, "id": UUID().uuidString,
                "target": "", "deadline": Date().addingTimeInterval(45),
                "payload": ["kind": kind, "target": target, "session": valid ? UUID().uuidString : "invalid"]]
            return try! PropertyListSerialization.data(fromPropertyList: request, format: .binary, options: 0)
        }
        func dispatch(_ bytes: Data) {
            var result: Data?
            client.v3Execute(bytes) { result = $0 }
            precondition(result == bytes)
        }
        for ignored in [command("opStart", kind: "update"), command("opStart", kind: "refreshApp", valid: false),
                        command("opRecoveryPrepare", kind: "refreshApp"), Data("opStart refreshApp".utf8),
                        Data(repeating: 0, count: V3WireContract.requestLimit + 1)] {
            dispatch(ignored)
            precondition(defaults.string(forKey: key) == "")
        }
        dispatch(command("opStart", kind: "refreshApp"))
        precondition(defaults.string(forKey: key) == peer)
        precondition(shared.dictionary(forKey: LCRouterLoopback.observationKey) as? [String: String] == receipt)
        print("SERVICE_PASS")
    }
}
"""
