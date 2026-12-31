"""Execute the inactive fork service maintenance helper with local store doubles."""
from __future__ import annotations

import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import unittest

from scripts import _anisette_client_config_service as service
from scripts import patch_signing_state_reset as signing


REQUEST_NAME = ".LCAnisetteClientConfigRequestV1.plist"
RESULT_NAME = ".LCAnisetteClientConfigResultV1.plist"
REQUEST_ID = "8B9F7A50-4147-49CD-AF2E-753F002FD422"
SELECTED_URL = "https://selected.example.invalid/"
OLD_CLIENT_INFO = "old-client-info"
OLD_USER_AGENT = "old-user-agent"
CLIENT_INFO = "test-client-info"
USER_AGENT = "test-user-agent"


HARNESS = r'''
#import <Foundation/Foundation.h>
#import <Security/Security.h>

static NSString *LCTestContainer;
static NSString *LCTestMode;
static NSMutableDictionary *LCTestLocalItems;
static NSMutableDictionary *LCTestSyncedItems;
static NSMutableArray *LCTestCopies;
static NSMutableArray *LCTestDeletes;
static NSUInteger LCTestPreferenceWrites;
static NSUInteger LCTestPreferenceSynchronizations;
static NSUInteger LCTestUnexpectedKeychainWrites;
static BOOL LCTestMutatedBeforeConsumption;
static BOOL LCTestThrownOnce;

static BOOL LCTestModeIs(NSString *mode) { return [LCTestMode isEqualToString:mode]; }
static void LCTestMutation(void) {
    NSString *request = [LCTestContainer stringByAppendingPathComponent:@".LCAnisetteClientConfigRequestV1.plist"];
    if ([[NSFileManager defaultManager] fileExistsAtPath:request]) LCTestMutatedBeforeConsumption = YES;
}
static NSDictionary *LCTestQuery(NSDictionary *query) {
    id sync = query[(__bridge id)kSecAttrSynchronizable];
    NSString *synchronizable = [sync isEqual:(__bridge id)kSecAttrSynchronizableAny] ? @"any" :
        (sync == nil ? @"missing" : ([sync boolValue] ? @"sync" : @"local"));
    return @{@"service": query[(__bridge id)kSecAttrService] ?: @"missing",
             @"account": query[(__bridge id)kSecAttrAccount] ?: @"missing",
             @"sync": synchronizable,
             @"genericPassword": @([query[(__bridge id)kSecClass] isEqual:(__bridge id)kSecClassGenericPassword]),
             @"accessGroup": @(query[(__bridge id)kSecAttrAccessGroup] != nil),
             @"keyCount": @(query.count)};
}
static OSStatus LCTestSecItemCopyMatching(CFDictionaryRef raw, CFTypeRef *result) {
    NSDictionary *query = (__bridge NSDictionary *)raw;
    [LCTestCopies addObject:LCTestQuery(query)];
    if (LCTestModeIs(@"locked")) return errSecInteractionNotAllowed;
    NSString *account = query[(__bridge id)kSecAttrAccount];
    if (LCTestModeIs(@"marker-locked") && [account isEqualToString:@"migrated-v1"]) return errSecInteractionNotAllowed;
    if (LCTestModeIs(@"verify-locked") && [account isEqualToString:@"adiPb"]) return errSecInteractionNotAllowed;
    NSMutableDictionary *items = [query[(__bridge id)kSecAttrSynchronizable] boolValue] ? LCTestSyncedItems : LCTestLocalItems;
    id value = items[account];
    if (!value) return errSecItemNotFound;
    if (result) *result = CFBridgingRetain(value);
    return errSecSuccess;
}
static OSStatus LCTestSecItemDelete(CFDictionaryRef raw) {
    NSDictionary *query = (__bridge NSDictionary *)raw;
    LCTestMutation();
    [LCTestDeletes addObject:LCTestQuery(query)];
    if (LCTestModeIs(@"delete-fails")) return errSecAuthFailed;
    if (LCTestModeIs(@"delete-locked")) return errSecInteractionNotAllowed;
    NSMutableDictionary *items = [query[(__bridge id)kSecAttrSynchronizable] boolValue] ? LCTestSyncedItems : LCTestLocalItems;
    NSString *account = query[(__bridge id)kSecAttrAccount];
    if (!items[account]) return errSecItemNotFound;
    if (!LCTestModeIs(@"delete-does-not-stick")) [items removeObjectForKey:account];
    return errSecSuccess;
}
static OSStatus LCTestSecItemAdd(CFDictionaryRef raw, CFTypeRef *result) {
    (void)raw; (void)result; LCTestUnexpectedKeychainWrites++; return errSecUnimplemented;
}
static OSStatus LCTestSecItemUpdate(CFDictionaryRef query, CFDictionaryRef attributes) {
    (void)query; (void)attributes; LCTestUnexpectedKeychainWrites++; return errSecUnimplemented;
}

@interface LCTestDefaults : NSObject
@property (class, readonly) LCTestDefaults *standardUserDefaults;
@property NSMutableDictionary *values;
- (id)objectForKey:(NSString *)key;
- (NSString *)stringForKey:(NSString *)key;
- (void)setObject:(id)value forKey:(NSString *)key;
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
- (NSString *)stringForKey:(NSString *)key { return [self.values[key] isKindOfClass:NSString.class] ? self.values[key] : nil; }
- (void)setObject:(id)value forKey:(NSString *)key {
    LCTestMutation(); LCTestPreferenceWrites++;
    if (LCTestModeIs(@"write-throws") && !LCTestThrownOnce && [key isEqualToString:@"customAnisetteUserAgent"]) {
        LCTestThrownOnce = YES;
        @throw [NSException exceptionWithName:@"TestPreferenceFailure" reason:@"injected" userInfo:nil];
    }
    if (LCTestModeIs(@"write-mismatch") && [key isEqualToString:@"customAnisetteClientInfo"] &&
        ![value isEqual:@"old-client-info"]) return;
    self.values[key] = value;
}
- (void)removeObjectForKey:(NSString *)key { LCTestMutation(); LCTestPreferenceWrites++; [self.values removeObjectForKey:key]; }
- (BOOL)synchronize {
    LCTestPreferenceSynchronizations++;
    return !LCTestModeIs(@"sync-fails-always") &&
        !((LCTestModeIs(@"sync-fails-once") || LCTestModeIs(@"previous-absent-write-fails")) &&
          LCTestPreferenceSynchronizations == 1);
}
@end

#define NSUserDefaults LCTestDefaults
#define SecItemCopyMatching LCTestSecItemCopyMatching
#define SecItemDelete LCTestSecItemDelete
#define SecItemAdd LCTestSecItemAdd
#define SecItemUpdate LCTestSecItemUpdate
__PRODUCTION_HELPERS__

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 3) return 2;
        LCTestContainer = [NSString stringWithUTF8String:argv[1]];
        LCTestMode = [NSString stringWithUTF8String:argv[2]];
        LCTestCopies = [NSMutableArray array];
        LCTestDeletes = [NSMutableArray array];
        LCTestLocalItems = [@{@"adiPb": @"local-blob", @"identifier": @"local-identifier",
            @"appleIDEmailAddress": @"test-account", @"appleIDPassword": @"test-password",
            @"signingCertificate": @"test-certificate", @"appleIDXcodeToken": @"test-token",
            @"LCSharedAuthenticationTransactionV1": @"account-journal"} mutableCopy];
        LCTestSyncedItems = [@{@"adiPb": @"other-device-blob", @"identifier": @"other-device-identifier",
            @"appleIDPassword": @"other-device-password", @"LCAnisetteIdentityRecoveryV1": @"other-device-journal"} mutableCopy];
        if (LCTestModeIs(@"journal")) LCTestLocalItems[@"LCAnisetteIdentityRecoveryV1"] = @"local-recovery";
        if (!LCTestModeIs(@"marker-missing") && !LCTestModeIs(@"journal")) LCTestLocalItems[@"migrated-v1"] = @"1";
        if (LCTestModeIs(@"empty-adi")) [LCTestLocalItems removeObjectForKey:@"adiPb"];
        LCTestDefaults *defaults = LCTestDefaults.standardUserDefaults;
        defaults.values = [@{@"menuAnisetteURL": @"https://selected.example.invalid/",
            @"customAnisetteClientInfo": @"old-client-info", @"customAnisetteUserAgent": @"old-user-agent",
            @"useOnDeviceAnisette": @NO, @"isAnisetteOfflineMode": @NO,
            @"appleIDEmailAddress": @"test-account", @"activeAccountIdentifier": @"account-id",
            @"customAnisetteDeviceID": @"device-id", @"customAnisetteLocalUserID": @"local-user-id",
            @"V3AccountDatabaseActivationPendingV1": @{@"previous": @[@"previous-id"], @"intended": @[@"account-id"]}} mutableCopy];
        if (LCTestModeIs(@"on-device")) defaults.values[@"useOnDeviceAnisette"] = @YES;
        if (LCTestModeIs(@"offline")) defaults.values[@"isAnisetteOfflineMode"] = @YES;
        if (LCTestModeIs(@"previous-absent") || LCTestModeIs(@"previous-absent-write-fails")) {
            [defaults.values removeObjectForKey:@"customAnisetteClientInfo"];
            [defaults.values removeObjectForKey:@"customAnisetteUserAgent"];
        }
        NSDictionary *initialDefaults = [defaults.values copy];
        NSDictionary *initialLocal = [LCTestLocalItems copy];
        NSDictionary *initialSynced = [LCTestSyncedItems copy];
        LCPerformRequestedAnisetteClientMaintenance(LCTestContainer);
        NSDictionary *firstDefaults = [defaults.values copy];
        NSUInteger firstWrites = LCTestPreferenceWrites;
        NSUInteger firstDeletes = LCTestDeletes.count;
        NSUInteger firstCopies = LCTestCopies.count;
        NSString *resultPath = [LCTestContainer stringByAppendingPathComponent:@".LCAnisetteClientConfigResultV1.plist"];
        NSData *firstResult = [NSData dataWithContentsOfFile:resultPath];
        if (LCTestModeIs(@"replay")) defaults.values[@"customAnisetteClientInfo"] = @"changed-after-consumption";
        LCPerformRequestedAnisetteClientMaintenance(LCTestContainer);
        NSData *secondResult = [NSData dataWithContentsOfFile:resultPath];
        NSDictionary *report = @{@"initialDefaults": initialDefaults, @"firstDefaults": firstDefaults,
            @"defaults": defaults.values, @"initialLocal": initialLocal, @"local": LCTestLocalItems,
            @"initialSynced": initialSynced, @"synced": LCTestSyncedItems,
            @"copies": LCTestCopies, @"deletes": LCTestDeletes,
            @"preferenceWrites": @(LCTestPreferenceWrites), @"synchronizations": @(LCTestPreferenceSynchronizations),
            @"secondPreferenceWrites": @(LCTestPreferenceWrites - firstWrites),
            @"secondDeletes": @(LCTestDeletes.count - firstDeletes), @"secondCopies": @(LCTestCopies.count - firstCopies),
            @"resultUnchanged": @((firstResult == nil && secondResult == nil) || [firstResult isEqual:secondResult]),
            @"mutationBeforeConsumption": @(LCTestMutatedBeforeConsumption),
            @"unexpectedKeychainWrites": @(LCTestUnexpectedKeychainWrites)};
        NSData *json = [NSJSONSerialization dataWithJSONObject:report options:0 error:nil];
        fwrite(json.bytes, 1, json.length, stdout);
    }
    return 0;
}
'''


class AnisetteClientConfigServiceTests(unittest.TestCase):
    """Compile the actual Objective-C implementation, not a copied algorithm."""

    @classmethod
    def setUpClass(cls):
        clang = shutil.which("clang")
        if not clang or not Path("/System/Library/Frameworks/Security.framework").exists():
            raise unittest.SkipTest("clang with macOS Foundation/Security is required")
        cls.temp = tempfile.TemporaryDirectory(prefix="lc-anisette-service-tests-")
        cls.addClassCleanup(cls.temp.cleanup)
        source = Path(cls.temp.name) / "maintenance.m"
        cls.binary = Path(cls.temp.name) / "maintenance"
        hooks = signing.HOOKS_INSTALL_NEW
        marker = hooks[hooks.index("static NSDictionary *LCLocalKeychainMigrationMarker(void)"):
                       hooks.index("static OSStatus LCMarkLocalKeychainMigrated(void)")]
        source.write_text(HARNESS.replace("__PRODUCTION_HELPERS__", marker + service.HOOK_HELPERS), encoding="utf-8")
        built = subprocess.run([
            clang, "-fobjc-arc", "-Wall", "-Werror", "-Wno-unused-function",
            "-framework", "Foundation", "-framework", "Security", str(source), "-o", str(cls.binary),
        ], capture_output=True, text=True, timeout=60)
        if built.returncode:
            raise AssertionError(built.stderr)

    @staticmethod
    def apply_request(**changes):
        return {"version": 1, "requestID": REQUEST_ID, "action": "apply",
                "serverURL": SELECTED_URL, "clientInfo": CLIENT_INFO, "userAgent": USER_AGENT, **changes}

    @staticmethod
    def reset_request(**changes):
        return {"version": 1, "requestID": REQUEST_ID, "action": "resetADI",
                "serverURL": SELECTED_URL, **changes}

    def run_service(self, request, mode="normal", path_kind="file"):
        with tempfile.TemporaryDirectory(prefix="lc-anisette-service-run-") as directory:
            root = Path(directory)
            request_path = root / REQUEST_NAME
            preserved = {"Accounts.json": b'{"activeAccount":"account-id","accounts":["account-id"]}',
                         "AnisetteConfig.json": b'{"clientInfo":"previous-file-header","identifier":"file-id"}'}
            for name, contents in preserved.items():
                (root / name).write_bytes(contents)
            if path_kind == "directory":
                request_path.mkdir()
            elif path_kind == "symlink":
                request_path.symlink_to(root / "Accounts.json")
            elif path_kind == "fifo":
                os.mkfifo(request_path)
            elif request is not None:
                request_path.write_bytes(request if isinstance(request, bytes) else plistlib.dumps(request, fmt=plistlib.FMT_BINARY))
            execution = subprocess.run([str(self.binary), str(root), mode], capture_output=True,
                                       text=True, check=True, timeout=5)
            report = json.loads(execution.stdout)
            result_path = root / RESULT_NAME
            result = plistlib.loads(result_path.read_bytes()) if result_path.exists() else None
            for name, contents in preserved.items():
                self.assertEqual((root / name).read_bytes(), contents, name)
            self.assertFalse(report["mutationBeforeConsumption"])
            self.assertEqual(report["unexpectedKeychainWrites"], 0)
            self.assertEqual(report["secondPreferenceWrites"], 0)
            self.assertEqual(report["secondDeletes"], 0)
            self.assertTrue(report["resultUnchanged"])
            return report, result, request_path.exists()

    def assert_no_mutation(self, report):
        self.assertEqual(report["defaults"], report["initialDefaults"])
        self.assertEqual(report["local"], report["initialLocal"])
        self.assertEqual(report["synced"], report["initialSynced"])
        self.assertEqual(report["preferenceWrites"], 0)
        self.assertEqual(report["deletes"], [])

    def assert_result(self, result, *, action, success, error="none"):
        self.assertIsNotNone(result)
        self.assertEqual(result["version"], 1)
        self.assertEqual(result["requestID"], REQUEST_ID)
        self.assertEqual(result["action"], action)
        self.assertIs(result["success"], success)
        self.assertEqual(result["errorCode"], error)

    def test_apply_verifies_only_the_two_headers_and_preserves_signed_in_state(self):
        report, result, left = self.run_service(self.apply_request())
        self.assertFalse(left)
        self.assert_result(result, action="apply", success=True)
        expected = {**report["initialDefaults"], "customAnisetteClientInfo": CLIENT_INFO,
                    "customAnisetteUserAgent": USER_AGENT}
        self.assertEqual(report["firstDefaults"], expected)
        self.assertEqual(report["local"], report["initialLocal"])
        self.assertEqual(report["synced"], report["initialSynced"])
        self.assertEqual(report["copies"], [])
        self.assertEqual(report["deletes"], [])
        self.assertTrue(result["clientInfoApplied"])
        self.assertTrue(result["userAgentApplied"])
        self.assertFalse(result["adiReset"])

    def test_optional_user_agent_is_preserved_and_first_configuration_can_be_saved(self):
        request = self.apply_request()
        del request["userAgent"]
        report, result, _ = self.run_service(request)
        self.assert_result(result, action="apply", success=True)
        self.assertEqual(report["defaults"]["customAnisetteUserAgent"], OLD_USER_AGENT)
        self.assertFalse(result["userAgentApplied"])
        report, result, _ = self.run_service(request, mode="previous-absent")
        self.assert_result(result, action="apply", success=True)
        self.assertEqual(report["defaults"]["customAnisetteClientInfo"], CLIENT_INFO)
        self.assertNotIn("customAnisetteUserAgent", report["defaults"])

    def test_changed_selected_server_rejects_a_stale_apply(self):
        report, result, left = self.run_service(self.apply_request(serverURL="https://different.example.invalid/"))
        self.assertFalse(left)
        self.assert_result(result, action="apply", success=False, error="serverSelectionChanged")
        self.assert_no_mutation(report)

    def test_apply_rechecks_authoritative_remote_mode_before_changing_preferences(self):
        for mode in ("on-device", "offline"):
            with self.subTest(mode=mode):
                report, result, left = self.run_service(self.apply_request(), mode=mode)
                self.assertFalse(left)
                self.assert_result(result, action="apply", success=False, error="remoteDisabled")
                self.assert_no_mutation(report)

    def test_exact_ascii_header_limits_are_accepted(self):
        report, result, _ = self.run_service(self.apply_request(clientInfo="c" * 1024, userAgent="u" * 512))
        self.assert_result(result, action="apply", success=True)
        self.assertEqual(report["defaults"]["customAnisetteClientInfo"], "c" * 1024)
        self.assertEqual(report["defaults"]["customAnisetteUserAgent"], "u" * 512)

    def test_strict_request_validation_rejects_bad_types_controls_sizes_and_extra_keys(self):
        invalid = [
            self.apply_request(version=True), self.apply_request(version=2), self.apply_request(version="1"),
            self.apply_request(version=1.0),
            self.apply_request(action="resetEverything"), self.apply_request(requestID="not-a-uuid"),
            self.apply_request(requestID=REQUEST_ID.lower()), self.apply_request(requestID=17),
            self.apply_request(clientInfo=[]), self.apply_request(clientInfo=""),
            self.apply_request(clientInfo="client\r\ninjected"), self.apply_request(clientInfo="client\x00suffix"),
            self.apply_request(clientInfo="    "), self.apply_request(clientInfo="client\x7fvalue"),
            self.apply_request(clientInfo="非ASCII"), self.apply_request(clientInfo="x" * 1025),
            self.apply_request(userAgent=""), self.apply_request(userAgent=True),
            self.apply_request(userAgent="   "), self.apply_request(userAgent="非ASCII"),
            self.apply_request(userAgent="agent\tvalue"), self.apply_request(userAgent="x" * 513),
            self.apply_request(serverURL=7), self.apply_request(serverURL="x" * 2049), self.apply_request(serverURL="   "),
            self.apply_request(unexpected="value"), self.reset_request(clientInfo=CLIENT_INFO),
        ]
        for missing in ("version", "requestID", "action", "clientInfo", "serverURL"):
            request = self.apply_request()
            del request[missing]
            invalid.append(request)
        for request in invalid:
            with self.subTest(request=request):
                report, result, left = self.run_service(request)
                self.assertFalse(left)
                self.assert_no_mutation(report)
                self.assertIsNotNone(result)
                self.assertFalse(result["success"])
                self.assertEqual(result["errorCode"], "invalidRequest")
                self.assertFalse(any(result[key] for key in ("clientInfoApplied", "userAgentApplied", "adiReset")))

    def test_missing_malformed_or_untrusted_request_paths_never_mutate(self):
        report, result, left = self.run_service(None)
        self.assertIsNone(result)
        self.assertFalse(left)
        self.assert_no_mutation(report)
        for payload, error in ((b"not a plist", "invalidRequest"), (b"x" * 8193, "requestTooLarge")):
            with self.subTest(error=error):
                report, result, left = self.run_service(payload)
                self.assertFalse(left)
                self.assert_no_mutation(report)
                self.assertFalse(result["success"])
                self.assertEqual(result["errorCode"], error)
        for kind, error in (("symlink", "requestReadFailed"), ("fifo", "requestReadFailed"),
                            ("directory", "requestConsumeFailed")):
            with self.subTest(path_kind=kind):
                report, result, left = self.run_service(None, path_kind=kind)
                self.assert_no_mutation(report)
                self.assertFalse(result["success"])
                self.assertEqual(result["errorCode"], error)
                self.assertEqual(left, kind == "directory")

    def test_failed_apply_rolls_back_and_never_reports_success(self):
        for mode in ("sync-fails-once", "write-throws", "write-mismatch", "sync-fails-always", "previous-absent-write-fails"):
            with self.subTest(mode=mode):
                report, result, left = self.run_service(self.apply_request(), mode=mode)
                self.assertFalse(left)
                self.assert_result(result, action="apply", success=False,
                                   error="preferencesRollbackFailed" if mode == "sync-fails-always" else "preferencesWriteFailed")
                self.assertEqual(report["defaults"], report["initialDefaults"])
                self.assertEqual(report["local"], report["initialLocal"])
                self.assertEqual(report["synced"], report["initialSynced"])
                self.assertFalse(result["clientInfoApplied"])
                self.assertFalse(result["userAgentApplied"])

    def test_reset_removes_only_local_adi_and_preserves_headers_identifiers_credentials_and_json(self):
        for mode in ("normal", "empty-adi"):
            with self.subTest(mode=mode):
                report, result, left = self.run_service(self.reset_request(), mode=mode)
                self.assertFalse(left)
                self.assert_result(result, action="resetADI", success=True)
                self.assertTrue(result["adiReset"])
                self.assertFalse(result["clientInfoApplied"])
                self.assertFalse(result["userAgentApplied"])
                self.assertEqual(report["defaults"], report["initialDefaults"])
                expected = {key: value for key, value in report["initialLocal"].items() if key != "adiPb"}
                self.assertEqual(report["local"], expected)
                self.assertEqual(report["synced"], report["initialSynced"])
                self.assertEqual([query["account"] for query in report["deletes"]], ["adiPb"])
                self.assertEqual([query["account"] for query in report["copies"]],
                                 ["LCAnisetteIdentityRecoveryV1", "migrated-v1", "adiPb"])
                for query in report["copies"] + report["deletes"]:
                    suffix = ".local-keychain" if query["account"] == "migrated-v1" else ""
                    self.assertEqual(query["service"], "com.kdt.livecontainer" + suffix)
                    self.assertEqual(query["sync"], "local")
                    self.assertTrue(query["genericPassword"])
                    self.assertFalse(query["accessGroup"])
                    self.assertEqual(query["keyCount"], 4)

    def test_reset_rechecks_selected_remote_server_before_deleting_local_adi(self):
        for request, mode, error in (
            (self.reset_request(serverURL="https://different.example.invalid/"), "normal", "serverSelectionChanged"),
            (self.reset_request(), "on-device", "remoteDisabled"),
            (self.reset_request(), "offline", "remoteDisabled"),
        ):
            with self.subTest(mode=mode, request=request):
                report, result, _ = self.run_service(request, mode=mode)
                self.assert_result(result, action="resetADI", success=False, error=error)
                self.assert_no_mutation(report)

    def test_reset_with_local_recovery_journal_or_locked_keychain_never_deletes(self):
        for mode, error in (("journal", "keychainRecoveryPending"), ("locked", "keychainReadFailed")):
            with self.subTest(mode=mode):
                report, result, left = self.run_service(self.reset_request(), mode=mode)
                self.assertFalse(left)
                self.assert_result(result, action="resetADI", success=False, error=error)
                self.assert_no_mutation(report)
                self.assertFalse(result["adiReset"])
                self.assertEqual([q["account"] for q in report["copies"]], ["LCAnisetteIdentityRecoveryV1"])

    def test_blob_reset_requires_a_readable_existing_local_migration_marker(self):
        for mode in ("marker-missing", "marker-locked"):
            with self.subTest(mode=mode):
                report, result, left = self.run_service(self.reset_request(), mode=mode)
                self.assertFalse(left)
                self.assert_result(result, action="resetADI", success=False, error="keychainReadFailed")
                self.assert_no_mutation(report)
                self.assertFalse(result["adiReset"])
                self.assertEqual([q["account"] for q in report["copies"]],
                                 ["LCAnisetteIdentityRecoveryV1", "migrated-v1"])

    def test_delete_failure_and_absence_verification_failure_never_claim_reset_succeeded(self):
        for mode, error in (("delete-fails", "keychainDeleteFailed"), ("delete-locked", "keychainDeleteFailed"),
                            ("delete-does-not-stick", "keychainVerificationFailed"), ("verify-locked", "keychainVerificationFailed")):
            with self.subTest(mode=mode):
                report, result, left = self.run_service(self.reset_request(), mode=mode)
                self.assertFalse(left)
                self.assert_result(result, action="resetADI", success=False, error=error)
                self.assertFalse(result["adiReset"])
                self.assertEqual(report["defaults"], report["initialDefaults"])
                self.assertEqual(report["synced"], report["initialSynced"])
                expected = {key: value for key, value in report["initialLocal"].items() if key != "adiPb"}
                self.assertEqual({key: value for key, value in report["local"].items() if key != "adiPb"}, expected)

    def test_consumed_apply_is_not_replayed_on_another_start(self):
        report, result, left = self.run_service(self.apply_request(), mode="replay")
        self.assertFalse(left)
        self.assert_result(result, action="apply", success=True)
        self.assertEqual(report["firstDefaults"]["customAnisetteClientInfo"], CLIENT_INFO)
        self.assertEqual(report["defaults"]["customAnisetteClientInfo"], "changed-after-consumption")
        self.assertEqual(report["secondCopies"], 0)


if __name__ == "__main__":
    unittest.main()
