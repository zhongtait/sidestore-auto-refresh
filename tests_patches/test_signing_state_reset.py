"""Unit tests for the embedded signing-state reset patch (scripts/patch_signing_state_reset.py)."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "signing_state_reset_patch", ROOT / "scripts/patch_signing_state_reset.py"
)
patch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(patch)

FIXTURE_HOOKS = (
    '#include "XPCServer.h"\n\n'
    + patch.HOOKS_IMPORT_OLD
    + "\n@implementation NSBundle(SideStoreHooks)\n@end\n"
    + patch.HOOKS_INSTALL_OLD
    + "\n    if (PrivClass(Source) == nil) {\n        return;\n    }\n}\n#pragma clang diagnostic pop\n"
)

FIXTURE_SIDESTORE = (
    "@MainActor\nclass RefreshHandler: NSObject {\n"
    + patch.CONNECT_OLD + "\n" + patch.RECONNECT_OLD + "\n"
    + patch.STOP_SERVICE_OLD
    + "}\n\n@MainActor\npublic final class V3ServiceBridge {\n"
    + patch.BRIDGE_OLD
    + "}\n"
)

FIXTURE_SETTINGS = (
    "//\n//  LCSettingsView.swift\n//\n\n"
    + patch.SETTINGS_IMPORT_OLD
    + "import SwiftUI\n\nstruct LCSettingsView: View {\n"
    + patch.SETTINGS_STATE_OLD
    + "    var body: some View {\n        Form {}\n"
    + patch.SETTINGS_ALERT_OLD
    + "    }\n\n"
    + patch.SETTINGS_NUKE_OLD
    + "}\n"
)

FIXTURE_SHELL = (
    "import SwiftUI\n\n"
    + patch.SHELL_STORE_OLD
    + patch.SHELL_STORE_STATE_OLD
    + "\n"
    + patch.SHELL_CHECK_OLD
    + "}\n\nstruct V3SignInView: View {\n"
    + patch.SHELL_VIEW_STATE_OLD
    + "    @ViewBuilder private var accountContent: some View {\n"
    + patch.SHELL_VIEW_BUTTON_OLD
    + "    }\n"
    + patch.SHELL_VIEW_CONTENT_OLD
    + "    }\n}\n"
)

FIXTURES = {
    patch.HOOKS_REL: FIXTURE_HOOKS,
    patch.SIDESTORE_REL: FIXTURE_SIDESTORE,
    patch.SETTINGS_REL: FIXTURE_SETTINGS,
    patch.SHELL_REL: FIXTURE_SHELL,
}


def write_fixtures(root: Path, overrides: dict | None = None) -> None:
    for rel, text in {**FIXTURES, **(overrides or {})}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def read_all(root: Path) -> dict:
    return {rel: (root / rel).read_text(encoding="utf-8") for rel in FIXTURES}


class SigningStateResetPatchTests(unittest.TestCase):
    def test_patch_applies_cleanly_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            write_fixtures(root)
            self.assertTrue(patch.patch_repository(root))
            patched = read_all(root)
            for rel, text in patched.items():
                self.assertIn(patch.MARKER, text, rel)
            self.assertFalse(patch.patch_repository(root))
            self.assertEqual(patched, read_all(root))

    def test_missing_anchor_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            write_fixtures(root, {patch.SHELL_REL: FIXTURE_SHELL.replace("Check Saved Signing State", "changed")})
            before = read_all(root)
            with self.assertRaises(ValueError):
                patch.patch_repository(root)
            self.assertEqual(before, read_all(root))

    def test_partial_previous_patch_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            write_fixtures(root, {patch.HOOKS_REL: FIXTURE_HOOKS + "// " + patch.MARKER + "\n"})
            with self.assertRaises(ValueError):
                patch.patch_repository(root)

    def test_service_reset_runs_before_sidestore_and_clears_every_hold(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            write_fixtures(root)
            patch.patch_repository(root)
            hooks = (root / patch.HOOKS_REL).read_text(encoding="utf-8")
        self.assertIn("@import Security;", hooks)
        install = hooks[hooks.index("void installSideStoreHooks(void) {"):]
        self.assertLess(install.index("LCPrepareEmbeddedSideStoreKeychain();"),
                        install.index("if (PrivClass(Source) == nil)"))
        for account in ("LCSharedAuthenticationTransactionV1", "LCSharedCertificateTransactionV1",
                        "LCAnisetteIdentityRecoveryV1", "LCSharedKeychainReadyV1",
                        "LCSharedCertificateCommitV1", "appleIDXcodeToken"):
            self.assertIn(f'@"{account}"', hooks)
        self.assertIn('removeItem(@"com.kdt.livecontainer.pending-certificate", @"pending-create-v1");', hooks)
        self.assertIn('@"V3AccountDatabaseActivationPendingV1"', hooks)
        self.assertIn("kSecAttrSynchronizableAny", hooks)
        # The request is consumed before anything is deleted.
        reset = hooks[hooks.index("static void LCPerformRequestedSigningStateReset("):
                      hooks.index("static void LCPrepareEmbeddedSideStoreKeychain(void) {")]
        self.assertLess(reset.index("removeItemAtURL:requestURL"), reset.index("SecItemDelete("))
        # Reset deletes carry no access group, so they reach every group the service can use.
        self.assertNotIn("kSecAttrAccessGroup", reset)
        prepare = hooks[hooks.index("static void LCPrepareEmbeddedSideStoreKeychain(void) {"):]
        # Migrate first, then keep SideStore device-local, then act on a reset request.
        self.assertLess(prepare.index("LCMigrateSynchronizableKeychainItems();"),
                        prepare.index("LCInstallLocalKeychainHooks();"))
        self.assertLess(prepare.index("LCInstallLocalKeychainHooks();"),
                        prepare.index("LCPerformRequestedSigningStateReset(container, migrated);"))
        migration = hooks[hooks.index("static NSArray<NSString *> *LCMigrateSynchronizableKeychainItems(void) {"):
                          hooks.index("static BOOL LCInstallLocalKeychainHooks(void) {")]
        # Synchronizable originals are never deleted: that would reach the other devices.
        self.assertNotIn("SecItemDelete", migration)
        self.assertNotIn("kSecAttrSynchronizableAny", reset)

    def test_host_bridge_matches_service_protocol(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            write_fixtures(root)
            patch.patch_repository(root)
            hooks = (root / patch.HOOKS_REL).read_text(encoding="utf-8")
            bridge = (root / patch.SIDESTORE_REL).read_text(encoding="utf-8")
        for name in (".LCSigningStateResetRequestV1.plist", ".LCSigningStateResetResultV1.plist"):
            self.assertIn(name, hooks)
            self.assertIn(name, bridge)
        bridge = bridge[bridge.index("public func resetEmbeddedSigningState("):]
        self.assertIn('appendingPathComponent("Documents/SideStore", isDirectory: true)', bridge)
        self.assertIn("guard !isMutating else", bridge)
        sequence = ["guard !isMutating else", "activeMutation = requestID", "handler.v3_stopService()",
                    "guard try await handler.v3_waitForRetiredServiceExit()", "write(to: requestURL", "whileStopped()",
                    "try await self.connect()", 'result["requestID"] as? String == requestID']
        positions = [bridge.index(step) for step in sequence]
        self.assertEqual(positions, sorted(positions))

    def test_nuke_resets_through_the_service(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            write_fixtures(root)
            patch.patch_repository(root)
            settings = (root / patch.SETTINGS_REL).read_text(encoding="utf-8")
        self.assertIn("import Security", settings)
        self.assertIn("resetEmbeddedSigningState(fullReset: true)", settings)
        self.assertIn('("com.kdt.livecontainer.pending-certificate", "pending-create-v1")', settings)
        self.assertIn("await MainActor.run {", settings)
        self.assertIn("isPresented: $lcSideStoreResetShown", settings)
        self.assertIn("failed = !outcome.complete", settings)
        self.assertIn("status != errSecSuccess && status != errSecItemNotFound", settings)
        self.assertNotIn('print("wtf', settings)

    def test_signin_reset_is_offered_only_after_a_failed_storage_check(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            write_fixtures(root)
            patch.patch_repository(root)
            shell = (root / patch.SHELL_REL).read_text(encoding="utf-8")
        check = shell[shell.index("    func checkProvisioningStorage() {"):shell.index("    // LC_SIGNING_STATE_RESET_V1\n    var lcCanResetSavedSigningState")]
        self.assertEqual(check.count("lcSavedSigningStateCheckFailed = !confirmed || provisioningRecoveryRequiresReconciliation"), 2)
        self.assertIn("lcSavedSigningStateCheckFailed && provisioningRecoveryRequiresReconciliation", shell)
        self.assertIn("resetEmbeddedSigningState(fullReset: false)", shell)
        self.assertIn("LCSigningStateResetCopy.failureOutcome(error)", shell)
        self.assertIn("auth.lcResetSavedSigningState { status.reload() }", shell)
        # D031 is reported after the re-read, so reconciliation cannot overwrite it.
        catch = check[check.index("} catch {"):]
        self.assertLess(catch.index("await reconcile(force: true)"), catch.index("SS-SAVE-D031"))
        self.assertIn("confirmationDialog(Text(verbatim: LCSigningStateResetCopy.confirmTitle(language))", shell)
        self.assertIn("lcSigningStateResetContent // LC_SIGNING_STATE_RESET_V1", shell)
        self.assertIn("let cleared = outcome.complete && confirmed", shell)
        self.assertIn("重置已保存的签名状态", shell)
        self.assertIn("重設已儲存的簽署狀態", shell)


BRIDGE_HARNESS = r"""
import Foundation
import CoreFoundation

enum V3AppLanguage { case english, simplifiedChinese, traditionalChinese }
struct CombinedFailure: Error { let technicalDetails = "" }
enum CombinedServiceConnection {
    static func resolveHost(_ home: String?) throws -> URL { URL(fileURLWithPath: CommandLine.arguments[1]) }
}
@MainActor final class RefreshHandler {
    static let shared = RefreshHandler()
    var sideStorePid: Int32 = 0
    var retiringPID: Int32 = 0
    var launchID: UUID?
    var retiringRequestPending: UUID?
    func v3_stopService() {
        precondition(signingResetRetiring)
        precondition(!FileManager.default.fileExists(atPath: V3ServiceBridge.shared.requestURL.path))
        retiringPID = sideStorePid
        sideStorePid = 0
    }
    func checkConnection() throws {
__GUARD__
    }
__RETIRE__
}

@MainActor public final class V3ServiceBridge {
    static let shared = V3ServiceBridge()
    var activeMutation: String?
    var isMutating: Bool { activeMutation != nil }
    var pending = Set<String>()
    var mode = ""
    var storage: URL { try! CombinedServiceConnection.resolveHost(nil).appendingPathComponent("Documents/SideStore") }
    var requestURL: URL { storage.appendingPathComponent(".LCSigningStateResetRequestV1.plist") }
    func disconnected() { precondition(isMutating) }
    static func strictInt(_ value: Any?) -> Int? { value as? Int }
    static func strictBool(_ value: Any?) -> Bool? {
        guard let n = value as? NSNumber, CFGetTypeID(n) == CFBooleanGetTypeID() else { return nil }
        return n.boolValue
    }
    func connect() async throws {
        try RefreshHandler.shared.checkConnection()
        precondition(isMutating)
        if mode == "restartFailed" { throw CombinedFailure() }
        let data = try Data(contentsOf: requestURL)
        var receipt = try PropertyListSerialization.propertyList(from: data, format: nil) as! [String: Any]
        precondition(receipt["requestID"] as? String == activeMutation)
        try FileManager.default.removeItem(at: requestURL)
        receipt["removed"] = ["token"]
        receipt["failed"] = mode == "partial" ? ["appleIDPassword:-25308"] : []
        receipt["migrated"] = [String]()
        receipt["accountDatabaseJournalFound"] = true
        receipt["accountDatabaseJournalCleared"] = mode != "journalFailed"
        if mode == "missing" { receipt["failed"] = nil }
        if mode == "scope" { receipt["scope"] = "signing" }
        let bytes = try PropertyListSerialization.data(fromPropertyList: receipt, format: .binary, options: 0)
        try bytes.write(to: storage.appendingPathComponent(".LCSigningStateResetResultV1.plist"))
    }
__BRIDGE__
}
__COPY__

@main struct Test {
    @MainActor static func main() async throws {
        let bridge = V3ServiceBridge.shared
        let handler = RefreshHandler.shared
        for mode in ["livePID", "pendingLaunch", "race", "restartFailed", "partial",
                     "journalFailed", "hostFailed", "missing", "scope", "success"] {
            bridge.mode = mode
            handler.sideStorePid = mode == "livePID" ? getpid() : 0
            handler.retiringRequestPending = ["pendingLaunch", "race"].contains(mode) ? UUID() : nil
            var checkedRace = false
            if mode == "race" {
                Task { @MainActor in
                    precondition(bridge.isMutating && handler.signingResetRetiring)
                    precondition(!FileManager.default.fileExists(atPath: bridge.requestURL.path))
                    do { try handler.checkConnection(); fatalError("read admitted") }
                    catch { precondition(LCSigningStateResetCopy.failureOutcome(error) == .busy) }
                    do { _ = try await bridge.resetEmbeddedSigningState(fullReset: false); fatalError("reentrant") }
                    catch { precondition(LCSigningStateResetCopy.failureOutcome(error) == .busy) }
                    checkedRace = true
                    handler.retiringRequestPending = nil
                }
            }
            var cleaned = false
            do {
                let result = try await bridge.resetEmbeddedSigningState(fullReset: true) {
                    precondition(bridge.isMutating && handler.retiringRequestPending == nil && handler.retiringPID == 0)
                    cleaned = true
                    return mode == "hostFailed" ? ["host.Database:513"] : []
                }
                precondition(["race", "success", "partial", "hostFailed", "journalFailed"].contains(mode))
                precondition(result.complete == ["race", "success"].contains(mode))
                let text = LCSigningStateResetCopy.nukeSummary(result, language: .simplifiedChinese)
                precondition(text.contains("SideStore 已重置") == result.complete)
                if mode == "partial" { precondition(text.contains("appleIDPassword:-25308")) }
                if mode == "hostFailed" { precondition(text.contains("host.Database:513")) }
            } catch V3ServiceBridge.SigningStateResetError.retirementTimedOut {
                precondition(["livePID", "pendingLaunch"].contains(mode))
                let message = LCSigningStateResetCopy.nukeFailure(
                    V3ServiceBridge.SigningStateResetError.retirementTimedOut, language: .simplifiedChinese)
                precondition(message.contains("尚未开始重置"))
            } catch V3ServiceBridge.SigningStateResetError.unconfirmed {
                precondition(["missing", "scope", "restartFailed"].contains(mode))
            }
            precondition(!bridge.isMutating && !handler.signingResetRetiring)
            precondition(!FileManager.default.fileExists(atPath: bridge.requestURL.path))
            precondition(cleaned == !["livePID", "pendingLaunch"].contains(mode))
            precondition(checkedRace == (mode == "race"))
        }
    }
}
"""


class SigningStateResetHostBehaviorTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("swiftc"), "requires swiftc")
    def test_exclusive_reset_retirement_and_partial_failures(self):
        retire = patch.STOP_SERVICE_NEW.removeprefix(patch.STOP_SERVICE_OLD).replace("TimeInterval = 3", "TimeInterval = 0.2")
        bridge = patch.BRIDGE_NEW.removeprefix(patch.BRIDGE_OLD)
        source = (BRIDGE_HARNESS.replace("__GUARD__", patch.CONNECT_GUARD)
                  .replace("__RETIRE__", retire).replace("__BRIDGE__", bridge)
                  .replace("__COPY__", patch.SHELL_STORE_NEW.removesuffix(patch.SHELL_STORE_OLD)))
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "bridge.swift"
            binary = Path(root) / "bridge"
            path.write_text(source, encoding="utf-8")
            subprocess.run(["swiftc", "-parse-as-library", str(path), "-o", str(binary)], check=True)
            subprocess.run([str(binary), root], timeout=20, check=True)


SERVICE_HARNESS = r"""
#import <Foundation/Foundation.h>
#import <Security/Security.h>
#include <dlfcn.h>

static NSMutableArray<NSString *> *LCTestQueries;
static BOOL LCTestEnumeratedSynced = NO;
static BOOL LCTestMarkerAdded = NO;
static NSMutableArray<NSString *> *LCTestAdds;
static int LCTestRebinds = 0;
void litehook_rebind_symbol(const void *header, void *replacee, void *replacement, bool (*filter)(const void *)) {
    LCTestRebinds++;
}
static NSString *LCTestSync(id value) {
    if ([value isEqual:(__bridge id)kSecAttrSynchronizableAny]) return @"any";
    return [value boolValue] ? @"sync" : @"local";
}
static OSStatus LCTestSecItemCopyMatching(CFDictionaryRef raw, CFTypeRef *result) {
    NSDictionary *query = (__bridge NSDictionary *)raw;
    NSString *sync = LCTestSync(query[(__bridge id)kSecAttrSynchronizable]);
    NSString *account = query[(__bridge id)kSecAttrAccount];
    if ([account isEqual:@"migrated-v1"]) {
        if (getenv("LC_TEST_READ_FAIL")) return errSecInteractionNotAllowed;
        return (LCTestMarkerAdded || getenv("LC_TEST_MIGRATED")) && [sync isEqual:@"local"] ? errSecSuccess : errSecItemNotFound;
    }
    if (!account && getenv("LC_TEST_LOCKED")) return errSecInteractionNotAllowed;
    if (!getenv("LC_TEST_SYNCED")) return errSecItemNotFound;
    if (!account) {
        LCTestEnumeratedSynced = [sync isEqual:@"sync"] && [query[(__bridge id)kSecReturnAttributes] boolValue];
        NSDictionary *(^item)(NSString *, NSString *) = ^NSDictionary *(NSString *service, NSString *name) {
            return @{(__bridge id)kSecAttrService: service, (__bridge id)kSecAttrAccount: name,
                     (__bridge id)kSecAttrAccessGroup: @"G", (__bridge id)kSecAttrSynchronizable: @YES};
        };
        NSArray *items = @[item(@"com.kdt.livecontainer", @"signingCertificate"),
            item(@"com.kdt.livecontainer", @"identifier"),
            item(@"com.kdt.livecontainer", @"LCSharedCertificateTransactionV1"),
            item(@"com.kdt.livecontainer", @"LCSharedKeychainReadyV1"),
            item(@"com.kdt.livecontainer", @"LCSharedCertificateCommitV1"),
            item(@"com.other.app", @"token")];
        *result = (__bridge_retained CFTypeRef)items;
        return errSecSuccess;
    }
    if ([sync isEqual:@"sync"]) {
        NSString *value = [account isEqual:@"LCSharedKeychainReadyV1"] ? @"pending-v1" :
            ([account hasPrefix:@"LCShared"] ? @"1" : @"data");
        if (result) *result = (__bridge_retained CFTypeRef)[value dataUsingEncoding:NSUTF8StringEncoding];
        return errSecSuccess;
    }
    return [account isEqual:@"identifier"] ? errSecSuccess : errSecItemNotFound;
}
#define SecItemCopyMatching LCTestSecItemCopyMatching

static OSStatus LCTestSecItemAdd(CFDictionaryRef raw, CFTypeRef *result) {
    NSDictionary *attributes = (__bridge NSDictionary *)raw;
    [LCTestAdds addObject:[NSString stringWithFormat:@"%@|%@|%d", attributes[(__bridge id)kSecAttrAccount],
        LCTestSync(attributes[(__bridge id)kSecAttrSynchronizable]), attributes[(__bridge id)kSecValueData] != nil]];
    if ([attributes[(__bridge id)kSecAttrAccount] isEqual:@"migrated-v1"]) {
        if (getenv("LC_TEST_WRITE_FAIL")) return errSecInteractionNotAllowed;
        LCTestMarkerAdded = YES;
    }
    return errSecSuccess;
}
#define SecItemAdd LCTestSecItemAdd

static OSStatus LCTestSecItemDelete(CFDictionaryRef raw) {
    NSDictionary *query = (__bridge NSDictionary *)raw;
    NSString *account = query[(__bridge id)kSecAttrAccount];
    [LCTestQueries addObject:[NSString stringWithFormat:@"%@|%@|%@|%d", query[(__bridge id)kSecAttrService], account,
        LCTestSync(query[(__bridge id)kSecAttrSynchronizable]), query[(__bridge id)kSecAttrAccessGroup] != nil]];
    if ([account isEqual:@"LCSharedCertificateTransactionV1"] || [account isEqual:@"pending-create-v1"]) return errSecSuccess;
    if ([account isEqual:@"appleIDPassword"]) return errSecInteractionNotAllowed;
    return errSecItemNotFound;
}
#define SecItemDelete LCTestSecItemDelete

@interface LCTestDefaults : NSObject
@property (class, readonly) LCTestDefaults *standardUserDefaults;
@property NSMutableDictionary *values;
- (id)objectForKey:(NSString *)key;
- (void)removeObjectForKey:(NSString *)key;
- (BOOL)synchronize;
@end
@implementation LCTestDefaults
+ (LCTestDefaults *)standardUserDefaults {
    static LCTestDefaults *shared;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ shared = [LCTestDefaults new]; shared.values = [NSMutableDictionary dictionary]; });
    return shared;
}
- (id)objectForKey:(NSString *)key { return self.values[key]; }
- (void)removeObjectForKey:(NSString *)key { [self.values removeObjectForKey:key]; }
- (BOOL)synchronize { return !getenv("LC_TEST_DEFAULTS_FAIL"); }
@end
#define NSUserDefaults LCTestDefaults

__RESET_FUNCTION__

int main(int argc, char **argv) {
    @autoreleasepool {
        LCTestQueries = [NSMutableArray array];
        LCTestAdds = [NSMutableArray array];
        LCTestDefaults.standardUserDefaults.values[@"V3AccountDatabaseActivationPendingV1"] = @{@"previous": @[], @"intended": @[]};
        LCPrepareEmbeddedSideStoreKeychain();
        LCPrepareEmbeddedSideStoreKeychain();
        NSDictionary *(^rewrite)(NSDictionary *, NSDictionary *) = ^NSDictionary *(NSDictionary *dictionary, NSDictionary *query) {
            CFDictionaryRef copy = LCCopyLocalOnlyKeychainDictionary((__bridge CFDictionaryRef)dictionary, (__bridge CFDictionaryRef)query);
            return copy ? CFBridgingRelease(copy) : nil;
        };
        NSDictionary *ours = @{(__bridge id)kSecAttrService: @"com.kdt.livecontainer", (__bridge id)kSecAttrSynchronizable: (__bridge id)kSecAttrSynchronizableAny};
        NSDictionary *theirs = @{(__bridge id)kSecAttrService: @"com.other.app", (__bridge id)kSecAttrSynchronizable: @YES};
        NSDictionary *attributes = @{(__bridge id)kSecAttrSynchronizable: @YES};
        NSArray *rewrites = @[LCTestSync(rewrite(ours, ours)[(__bridge id)kSecAttrSynchronizable] ?: @"unchanged"),
            rewrite(theirs, theirs) ? @"changed" : @"unchanged",
            LCTestSync(rewrite(attributes, ours)[(__bridge id)kSecAttrSynchronizable] ?: @"unchanged"),
            rewrite(attributes, theirs) ? @"changed" : @"unchanged"];
        NSDictionary *report = @{@"queries": LCTestQueries, @"adds": LCTestAdds, @"rebinds": @(LCTestRebinds),
            @"enumeratedSynced": @(LCTestEnumeratedSynced), @"rewrites": rewrites,
            @"journalLeft": @(LCTestDefaults.standardUserDefaults.values[@"V3AccountDatabaseActivationPendingV1"] != nil)};
        NSData *json = [NSJSONSerialization dataWithJSONObject:report options:0 error:nil];
        fwrite(json.bytes, 1, json.length, stdout);
    }
    return 0;
}
"""


class SigningStateResetServiceBehaviorTests(unittest.TestCase):
    """Compile the shipped Objective-C reset with Keychain and preferences doubles."""

    @classmethod
    def setUpClass(cls):
        clang = shutil.which("clang")
        if not clang or not Path("/System/Library/Frameworks/Security.framework").exists():
            raise unittest.SkipTest("clang with Foundation/Security is required for the service reset harness")
        function = patch.HOOKS_INSTALL_NEW.split("#pragma clang diagnostic push")[0]
        cls.tmp = tempfile.TemporaryDirectory()
        source = Path(cls.tmp.name) / "harness.m"
        cls.binary = Path(cls.tmp.name) / "harness"
        source.write_text(SERVICE_HARNESS.replace("__RESET_FUNCTION__", function), encoding="utf-8")
        result = subprocess.run([clang, "-fobjc-arc", "-Wall", "-Werror", "-framework", "Foundation",
                                 "-framework", "Security", str(source), "-o", str(cls.binary)],
                                capture_output=True, text=True)
        if result.returncode != 0:
            cls.tmp.cleanup()
            raise AssertionError(result.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_service(self, request: dict | bytes | None, synced: bool = False, migrated: bool = False,
                    locked: bool = False, failure: str = ""):
        with tempfile.TemporaryDirectory() as home:
            request_path = Path(home) / ".LCSigningStateResetRequestV1.plist"
            if isinstance(request, dict):
                request_path.write_bytes(plistlib.dumps(request, fmt=plistlib.FMT_BINARY))
            elif isinstance(request, bytes):
                request_path.write_bytes(request)
            env = {"HOME": home, **({"LC_TEST_SYNCED": "1"} if synced else {}),
                   **({"LC_TEST_MIGRATED": "1"} if migrated else {}), **({"LC_TEST_LOCKED": "1"} if locked else {})}
            if failure:
                env["LC_TEST_" + failure + "_FAIL"] = "1"
            output = subprocess.run([str(self.binary)], env=env, capture_output=True,
                                    text=True, check=True).stdout
            result_path = Path(home) / ".LCSigningStateResetResultV1.plist"
            result = plistlib.loads(result_path.read_bytes()) if result_path.exists() else None
            return json.loads(output), result, request_path.exists()

    def test_signing_reset_consumes_request_and_reports(self):
        report, result, request_left = self.run_service({"version": 1, "requestID": "r-1", "scope": "signing"})
        self.assertFalse(request_left)
        self.assertEqual(result["requestID"], "r-1")
        self.assertEqual(result["scope"], "signing")
        self.assertEqual(result["removed"], ["LCSharedCertificateTransactionV1", "pending-create-v1"])
        self.assertEqual(result["failed"], ["appleIDPassword:-25308"])
        self.assertTrue(result["accountDatabaseJournalFound"])
        self.assertTrue(result["accountDatabaseJournalCleared"])
        self.assertFalse(report["journalLeft"])
        queries = report["queries"]
        # dispatch_once: a second call in the same process does nothing.
        self.assertEqual(len(queries), 10)
        self.assertIn("com.kdt.livecontainer.pending-certificate|pending-create-v1|local|0", queries)
        # Only this device's items, in every access group: other devices stay signed in.
        self.assertTrue(all(q.endswith("|local|0") for q in queries))
        self.assertFalse(any("|identifier|" in q or "|adiPb|" in q for q in queries))

    def test_full_reset_also_clears_anisette_identity(self):
        report, result, _ = self.run_service({"version": 1, "requestID": "r-2", "scope": "full"})
        self.assertEqual(result["scope"], "full")
        self.assertIn("com.kdt.livecontainer|identifier|local|0", report["queries"])
        self.assertIn("com.kdt.livecontainer|adiPb|local|0", report["queries"])

    def test_marker_errors_prevent_copy_and_reset(self):
        for failure in ("READ", "WRITE"):
            with self.subTest(failure=failure):
                report, result, left = self.run_service(
                    {"version": 1, "requestID": "r-6", "scope": "full"}, synced=True, failure=failure)
                self.assertFalse(left)
                self.assertEqual(report["enumeratedSynced"], failure == "WRITE")
                self.assertTrue(all(item == "migrated-v1|local|1" for item in report["adds"]))
                self.assertTrue(report["journalLeft"])
                self.assertEqual(report["queries"], [])
                self.assertEqual(report["rebinds"], 4)
                self.assertEqual(result["failed"], ["migrationMarker:-25308"])
                self.assertFalse(result["accountDatabaseJournalCleared"])

    def test_failed_journal_persistence_is_not_clearance(self):
        _, result, _ = self.run_service(
            {"version": 1, "requestID": "r-7", "scope": "signing"}, failure="DEFAULTS")
        self.assertFalse(result["accountDatabaseJournalCleared"])

    def test_synchronizable_items_get_device_local_copies(self):
        report, result, _ = self.run_service(None, synced=True)
        self.assertIsNone(result)
        self.assertTrue(report["enumeratedSynced"])
        # Copied as device-local items with their data; existing local copies, journals,
        # unsettled markers and other services are skipped. Nothing synchronizable is deleted.
        # Only the process which owns the marker copies data.
        self.assertEqual(sorted(report["adds"]), ["LCSharedCertificateCommitV1|local|1", "migrated-v1|local|1",
                                                  "signingCertificate|local|1"])
        self.assertEqual(report["queries"], [])
        # The SecItem rewrite is installed once (four functions) and only for LiveContainer services.
        self.assertEqual(report["rebinds"], 4)
        self.assertEqual(report["rewrites"], ["local", "unchanged", "local", "unchanged"])

    def test_synchronizable_items_are_copied_only_once(self):
        # Copying again would bring credentials back after this device signed out or was reset.
        report, _, _ = self.run_service(None, synced=True, migrated=True)
        self.assertFalse(report["enumeratedSynced"])
        self.assertEqual(report["adds"], [])
        self.assertEqual(report["rebinds"], 4)
        # Nothing to copy still completes the pass.
        report, _, _ = self.run_service(None)
        self.assertEqual(report["adds"], ["migrated-v1|local|1"])
        # A locked Keychain is tried again on the next start.
        report, _, _ = self.run_service(None, synced=True, locked=True)
        self.assertEqual(report["adds"], [])

    def test_reset_is_never_undone_by_a_later_copy(self):
        report, result, _ = self.run_service({"version": 1, "requestID": "r-5", "scope": "signing"},
                                             synced=True, locked=True)
        self.assertEqual(result["migrated"], [])
        self.assertEqual(report["adds"], ["migrated-v1|local|1"])
        self.assertEqual(len(report["queries"]), 10)

    def test_reset_reports_migrated_items(self):
        report, result, _ = self.run_service({"version": 1, "requestID": "r-4", "scope": "signing"}, synced=True)
        self.assertEqual(sorted(result["migrated"]), ["LCSharedCertificateCommitV1:0", "signingCertificate:0"])
        self.assertEqual(len(report["queries"]), 10)

    def test_no_or_malformed_request_changes_nothing(self):
        for request in (None, {"version": 2, "requestID": "r-3"}, {"version": 1},
                        {"version": True, "requestID": "r-3", "scope": "signing"},
                        {"version": 1, "requestID": "r-3", "scope": "unknown"}, b"not a plist"):
            report, result, request_left = self.run_service(request)
            self.assertEqual(report["queries"], [], request)
            self.assertTrue(report["journalLeft"], request)
            self.assertIsNone(result, request)
            self.assertFalse(request_left, request)


if __name__ == "__main__":
    unittest.main()
