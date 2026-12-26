#!/usr/bin/env python3
"""Patch LiveContainer so a stuck embedded SideStore signing state can actually be reset.

The embedded SideStore service blocks every sign-in while it reports
``provisioningRecoveryRequiresReconciliation``: an interrupted Keychain transaction
journal or commit marker, or the account-database activation journal kept in its own
preferences. When its storage check cannot resolve that hold, the old "Nuke SideStore"
could not clear it either: it ran in the host process, which may not be entitled to the
service's Keychain group, it missed the pending-certificate Keychain service, it never
touched the service's preferences and it deleted the database the account journal is
reconciled against.

The shipped SideStore stores its Keychain items through KeychainAccess with
synchronizable(true), so devices signed into one iCloud account share credentials, Anisette
identities and in-flight transaction journals. An earlier build kept them device-local by
rewriting SecItem calls, but it never migrated the existing items, and removing it left two
copies of each item: a read returns either copy and every update of both fails as a
duplicate, so transactions strand their journals and the storage check cannot repair them.

This patch:
1. SideStoreHooks.m: runs inside the service process at startup, before SideStore opens its
   Keychain or preferences. Once per device it copies synchronizable LiveContainer items
   that have no device-local copy yet (never in-flight journals or unsettled markers, never
   deleting the synchronizable original, which would delete it on the other devices too);
   copying on every start would bring credentials back after a sign-out or reset. It then
   rewrites SecItem calls for LiveContainer services to device-local items. When the host left a reset
   request in the embedded SideStore container, it also removes this device's transaction
   journals, commit markers, saved Apple ID credentials and pending certificate request from
   every Keychain group the service can reach, clears the account-database activation journal
   and writes a result file.
2. SideStore.swift: ``V3ServiceBridge.resetEmbeddedSigningState`` writes the request,
   restarts the service and returns what the new process removed.
3. LCSettingsView.swift: "Nuke SideStore" uses that reset and reports the outcome.
4. V3UnifiedShell.swift: after "Check Saved Signing State" fails to clear the hold, the
   sign-in screen shows its technical details and offers a confirmed reset.
"""
from __future__ import annotations

from pathlib import Path
import sys

MARKER = "LC_SIGNING_STATE_RESET_V1"
HOOKS_REL = Path("SideStoreSupport/SideStoreHooks.m")
SIDESTORE_REL = Path("SideStoreSupport/SideStore.swift")
SETTINGS_REL = Path("LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift")
SHELL_REL = Path("LiveContainerSwiftUI/Views/V3UnifiedShell.swift")

# --- SideStoreSupport/SideStoreHooks.m (embedded service process) -------------------

HOOKS_IMPORT_OLD = """@import UserNotifications;
"""

HOOKS_IMPORT_NEW = """@import UserNotifications;
@import Security;
#include <dlfcn.h>
"""

HOOKS_INSTALL_OLD = """#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wundeclared-selector"
void installSideStoreHooks(void) {
    // REMOVE_NON_LIVE_SIDESTORE_UI_V1: LiveContainer owns product UI.
"""

HOOKS_INSTALL_NEW = """// LC_SIGNING_STATE_RESET_V1: runs inside the embedded SideStore service, once per process,
// before SideStore opens its Keychain or preferences. The host may not be entitled to the
// Keychain group or the preferences this service uses.
static NSString *const LCSigningStateResetRequestName = @".LCSigningStateResetRequestV1.plist";
static NSString *const LCSigningStateResetResultName = @".LCSigningStateResetResultV1.plist";

// LC_SIDESTORE_LOCAL_KEYCHAIN_V2: SideStore stores its items as iCloud-synchronizable, so
// devices signed into one iCloud account would share credentials, Anisette identities and
// in-flight transaction journals. LiveContainer service items are kept device-local.
static NSString *const LCLocalKeychainServicePrefix = @"com.kdt.livecontainer";

static BOOL LCIsLocalKeychainService(id service) {
    return [service isKindOfClass:NSString.class] && [service hasPrefix:LCLocalKeychainServicePrefix];
}

// Returns a copy that targets device-local items, or NULL when the call is left unchanged.
// The service always comes from the query, which also scopes SecItemUpdate's attributes.
static CFDictionaryRef LCCopyLocalOnlyKeychainDictionary(CFDictionaryRef dictionary, CFDictionaryRef query) {
    if (!dictionary || !query || !LCIsLocalKeychainService((__bridge id)CFDictionaryGetValue(query, kSecAttrService))) {
        return NULL;
    }
    CFTypeRef sync = CFDictionaryGetValue(dictionary, kSecAttrSynchronizable);
    if (!sync || !(CFEqual(sync, kCFBooleanTrue) || CFEqual(sync, kSecAttrSynchronizableAny))) return NULL;
    CFMutableDictionaryRef copy = CFDictionaryCreateMutableCopy(kCFAllocatorDefault, 0, dictionary);
    if (copy) CFDictionarySetValue(copy, kSecAttrSynchronizable, kCFBooleanFalse);
    return copy;
}

static OSStatus (*LCOriginalSecItemAdd)(CFDictionaryRef, CFTypeRef *) = NULL;
static OSStatus (*LCOriginalSecItemCopyMatching)(CFDictionaryRef, CFTypeRef *) = NULL;
static OSStatus (*LCOriginalSecItemUpdate)(CFDictionaryRef, CFDictionaryRef) = NULL;
static OSStatus (*LCOriginalSecItemDelete)(CFDictionaryRef) = NULL;

static OSStatus LCLocalSecItemAdd(CFDictionaryRef attributes, CFTypeRef *result) {
    CFDictionaryRef local = LCCopyLocalOnlyKeychainDictionary(attributes, attributes);
    OSStatus status = LCOriginalSecItemAdd(local ?: attributes, result);
    if (local) CFRelease(local);
    return status;
}

static OSStatus LCLocalSecItemCopyMatching(CFDictionaryRef query, CFTypeRef *result) {
    CFDictionaryRef local = LCCopyLocalOnlyKeychainDictionary(query, query);
    OSStatus status = LCOriginalSecItemCopyMatching(local ?: query, result);
    if (local) CFRelease(local);
    return status;
}

static OSStatus LCLocalSecItemUpdate(CFDictionaryRef query, CFDictionaryRef attributes) {
    // No retry with the original attributes: that would turn a local item synchronizable.
    CFDictionaryRef localQuery = LCCopyLocalOnlyKeychainDictionary(query, query);
    CFDictionaryRef localAttributes = LCCopyLocalOnlyKeychainDictionary(attributes, query);
    OSStatus status = LCOriginalSecItemUpdate(localQuery ?: query, localAttributes ?: attributes);
    if (localQuery) CFRelease(localQuery);
    if (localAttributes) CFRelease(localAttributes);
    return status;
}

static OSStatus LCLocalSecItemDelete(CFDictionaryRef query) {
    CFDictionaryRef local = LCCopyLocalOnlyKeychainDictionary(query, query);
    OSStatus status = LCOriginalSecItemDelete(local ?: query);
    if (local) CFRelease(local);
    return status;
}

// The copy below runs once per device. Running it again would bring credentials back after
// this device signed out or was reset, because the synchronizable originals are kept.
static NSDictionary *LCLocalKeychainMigrationMarker(void) {
    return @{
        (__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
        (__bridge id)kSecAttrService: @"com.kdt.livecontainer.local-keychain",
        (__bridge id)kSecAttrAccount: @"migrated-v1",
        (__bridge id)kSecAttrSynchronizable: (__bridge id)kCFBooleanFalse,
    };
}

static OSStatus LCMarkLocalKeychainMigrated(void) {
    NSMutableDictionary *marker = [LCLocalKeychainMigrationMarker() mutableCopy];
    marker[(__bridge id)kSecValueData] = [@"1" dataUsingEncoding:NSUTF8StringEncoding];
    marker[(__bridge id)kSecAttrAccessible] = (__bridge id)kSecAttrAccessibleAfterFirstUnlock;
    return SecItemAdd((__bridge CFDictionaryRef)marker, NULL);
}

// Gives this device its own copy of every settled synchronizable item it does not have yet.
// Synchronizable originals are never deleted: the deletion would reach the other devices.
static NSArray<NSString *> *LCMigrateSynchronizableKeychainItems(void) {
    // An unreadable marker may already exist. Do not enumerate or copy in that case.
    OSStatus markerStatus = SecItemCopyMatching((__bridge CFDictionaryRef)LCLocalKeychainMigrationMarker(), NULL);
    if (markerStatus != errSecItemNotFound) return @[];
    NSDictionary *query = @{
        (__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
        (__bridge id)kSecAttrSynchronizable: (__bridge id)kCFBooleanTrue,
        (__bridge id)kSecMatchLimit: (__bridge id)kSecMatchLimitAll,
        (__bridge id)kSecReturnAttributes: @YES,
    };
    CFTypeRef rawItems = NULL;
    OSStatus status = SecItemCopyMatching((__bridge CFDictionaryRef)query, &rawItems);
    NSArray *items = CFBridgingRelease(rawItems);
    if (status == errSecItemNotFound) {
        LCMarkLocalKeychainMigrated();
        return @[];
    }
    // Anything else (a locked Keychain, for one) is tried again on the next start.
    if (status != errSecSuccess || ![items isKindOfClass:NSArray.class]) return @[];
    // Stage reads while the Keychain is available. A failed marker write must not
    // leave an unmarked copy that could be brought back after a later sign-out.
    NSMutableArray<NSDictionary *> *copies = [NSMutableArray array];
    // In-flight transaction state belongs to the device that wrote it.
    NSSet<NSString *> *journals = [NSSet setWithArray:@[@"LCSharedAuthenticationTransactionV1",
        @"LCSharedCertificateTransactionV1", @"LCAnisetteIdentityRecoveryV1"]];
    NSSet<NSString *> *markers = [NSSet setWithArray:@[@"LCSharedKeychainReadyV1", @"LCSharedCertificateCommitV1"]];
    NSSet<NSData *> *settledMarkers = [NSSet setWithArray:@[[@"1" dataUsingEncoding:NSUTF8StringEncoding],
        [@"signed-out-v1" dataUsingEncoding:NSUTF8StringEncoding]]];
    NSMutableArray<NSString *> *migrated = [NSMutableArray array];
    for (NSDictionary *item in items) {
        if (![item isKindOfClass:NSDictionary.class]) continue;
        NSString *service = item[(__bridge id)kSecAttrService];
        NSString *account = item[(__bridge id)kSecAttrAccount];
        NSString *group = item[(__bridge id)kSecAttrAccessGroup];
        if (!LCIsLocalKeychainService(service) || ![account isKindOfClass:NSString.class] ||
            ![group isKindOfClass:NSString.class] || [journals containsObject:account]) continue;
        NSDictionary *local = @{
            (__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
            (__bridge id)kSecAttrService: service, (__bridge id)kSecAttrAccount: account,
            (__bridge id)kSecAttrAccessGroup: group,
            (__bridge id)kSecAttrSynchronizable: (__bridge id)kCFBooleanFalse,
        };
        status = SecItemCopyMatching((__bridge CFDictionaryRef)local, NULL);
        if (status == errSecSuccess) continue;
        if (status != errSecItemNotFound) return @[];
        NSMutableDictionary *fetch = [local mutableCopy];
        fetch[(__bridge id)kSecAttrSynchronizable] = (__bridge id)kCFBooleanTrue;
        fetch[(__bridge id)kSecMatchLimit] = (__bridge id)kSecMatchLimitOne;
        fetch[(__bridge id)kSecReturnData] = @YES;
        CFTypeRef rawData = NULL;
        status = SecItemCopyMatching((__bridge CFDictionaryRef)fetch, &rawData);
        NSData *data = CFBridgingRelease(rawData);
        if (status == errSecItemNotFound) continue;
        if (status != errSecSuccess || ![data isKindOfClass:NSData.class]) return @[];
        if ([markers containsObject:account] && ![settledMarkers containsObject:data]) continue;
        NSMutableDictionary *add = [local mutableCopy];
        add[(__bridge id)kSecValueData] = data;
        add[(__bridge id)kSecAttrAccessible] = item[(__bridge id)kSecAttrAccessible] ?: (__bridge id)kSecAttrAccessibleAfterFirstUnlock;
        [copies addObject:add];
    }
    // Only the process which created the marker owns the one-time copy.
    if (LCMarkLocalKeychainMigrated() != errSecSuccess) return @[];
    for (NSDictionary *add in copies) {
        NSString *account = add[(__bridge id)kSecAttrAccount];
        status = SecItemAdd((__bridge CFDictionaryRef)add, NULL);
        [migrated addObject:[NSString stringWithFormat:@"%@:%d", account, (int)status]];
    }
    return migrated;
}

static BOOL LCInstallLocalKeychainHooks(void) {
    typedef void (*LCRebindSymbolFunction)(const void *, void *, void *, bool (*)(const void *));
    LCRebindSymbolFunction rebind = (LCRebindSymbolFunction)dlsym(RTLD_DEFAULT, "litehook_rebind_symbol");
    void *security = dlopen("/System/Library/Frameworks/Security.framework/Security", RTLD_NOLOAD);
    void *scope = security ?: RTLD_DEFAULT;
    LCOriginalSecItemAdd = (OSStatus (*)(CFDictionaryRef, CFTypeRef *))dlsym(scope, "SecItemAdd");
    LCOriginalSecItemCopyMatching = (OSStatus (*)(CFDictionaryRef, CFTypeRef *))dlsym(scope, "SecItemCopyMatching");
    LCOriginalSecItemUpdate = (OSStatus (*)(CFDictionaryRef, CFDictionaryRef))dlsym(scope, "SecItemUpdate");
    LCOriginalSecItemDelete = (OSStatus (*)(CFDictionaryRef))dlsym(scope, "SecItemDelete");
    if (!rebind || !LCOriginalSecItemAdd || !LCOriginalSecItemCopyMatching ||
        !LCOriginalSecItemUpdate || !LCOriginalSecItemDelete) return NO;
    rebind(NULL, (void *)LCOriginalSecItemAdd, (void *)LCLocalSecItemAdd, NULL);
    rebind(NULL, (void *)LCOriginalSecItemCopyMatching, (void *)LCLocalSecItemCopyMatching, NULL);
    rebind(NULL, (void *)LCOriginalSecItemUpdate, (void *)LCLocalSecItemUpdate, NULL);
    rebind(NULL, (void *)LCOriginalSecItemDelete, (void *)LCLocalSecItemDelete, NULL);
    return YES;
}

static void LCPerformRequestedSigningStateReset(NSString *container, NSArray<NSString *> *migrated) {
    NSURL *requestURL = [NSURL fileURLWithPath:[container stringByAppendingPathComponent:LCSigningStateResetRequestName]];
    NSFileManager *fm = NSFileManager.defaultManager;
    if (![fm fileExistsAtPath:requestURL.path]) return;
    NSDictionary *request = [NSDictionary dictionaryWithContentsOfURL:requestURL error:nil];
    // A request that cannot be consumed is never acted on, so a failure here can
    // never sign the account out again on every launch.
    if (![fm removeItemAtURL:requestURL error:nil]) {
        NSLog(@"[LC_SIGNING_RESET] request could not be consumed; reset skipped");
        return;
    }
    NSString *requestID = [request[@"requestID"] isKindOfClass:NSString.class] ? request[@"requestID"] : nil;
    id version = request[@"version"];
    if (![version isKindOfClass:NSNumber.class] || CFGetTypeID((__bridge CFTypeRef)version) == CFBooleanGetTypeID() ||
        CFNumberIsFloatType((__bridge CFNumberRef)version) || ![version isEqual:@1] || requestID.length == 0 ||
        !([request[@"scope"] isEqual:@"full"] || [request[@"scope"] isEqual:@"signing"])) {
        NSLog(@"[LC_SIGNING_RESET] malformed request ignored");
        return;
    }
    BOOL fullReset = [request[@"scope"] isEqual:@"full"];
    // A reset must stay: synchronizable copies are not brought back on a later start.
    OSStatus marker = SecItemCopyMatching((__bridge CFDictionaryRef)LCLocalKeychainMigrationMarker(), NULL);
    if (marker == errSecItemNotFound) marker = LCMarkLocalKeychainMigrated();
    NSURL *resultURL = [NSURL fileURLWithPath:[container stringByAppendingPathComponent:LCSigningStateResetResultName]];
    if (marker != errSecSuccess && marker != errSecDuplicateItem) {
        NSDictionary *failure = @{
            @"version": @1, @"requestID": requestID, @"scope": request[@"scope"],
            @"removed": @[], @"failed": @[[NSString stringWithFormat:@"migrationMarker:%d", (int)marker]],
            @"migrated": migrated, @"accountDatabaseJournalFound": @NO, @"accountDatabaseJournalCleared": @NO,
        };
        [failure writeToURL:resultURL error:nil];
        return;
    }
    NSMutableArray<NSString *> *accounts = [NSMutableArray arrayWithArray:@[
        @"LCSharedAuthenticationTransactionV1", @"LCSharedCertificateTransactionV1",
        @"LCAnisetteIdentityRecoveryV1", @"LCSharedKeychainReadyV1", @"LCSharedCertificateCommitV1",
        @"appleIDEmailAddress", @"appleIDPassword", @"appleIDAdsid", @"appleIDXcodeToken",
    ]];
    if (fullReset) [accounts addObjectsFromArray:@[@"identifier", @"adiPb"]];
    NSMutableArray<NSString *> *removed = [NSMutableArray array];
    NSMutableArray<NSString *> *failed = [NSMutableArray array];
    // No access group: the match covers every group this process is entitled to. Only this
    // device's items: deleting synchronizable ones would sign the other devices out too.
    void (^removeItem)(NSString *, NSString *) = ^(NSString *service, NSString *account) {
        NSDictionary *query = @{
            (__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
            (__bridge id)kSecAttrService: service,
            (__bridge id)kSecAttrAccount: account,
            (__bridge id)kSecAttrSynchronizable: (__bridge id)kCFBooleanFalse,
        };
        OSStatus status = SecItemDelete((__bridge CFDictionaryRef)query);
        if (status == errSecSuccess) {
            [removed addObject:account];
        } else if (status != errSecItemNotFound) {
            [failed addObject:[NSString stringWithFormat:@"%@:%d", account, (int)status]];
        }
    };
    for (NSString *account in accounts) removeItem(@"com.kdt.livecontainer", account);
    removeItem(@"com.kdt.livecontainer.pending-certificate", @"pending-create-v1");
    NSString *accountJournalKey = @"V3AccountDatabaseActivationPendingV1";
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    BOOL accountJournalFound = [defaults objectForKey:accountJournalKey] != nil;
    [defaults removeObjectForKey:accountJournalKey];
    BOOL accountJournalCleared = [defaults synchronize] && [defaults objectForKey:accountJournalKey] == nil;
    NSDictionary *result = @{
        @"version": @1, @"requestID": requestID, @"scope": fullReset ? @"full" : @"signing",
        @"removed": removed, @"failed": failed, @"migrated": migrated,
        @"accountDatabaseJournalFound": @(accountJournalFound),
        @"accountDatabaseJournalCleared": @(accountJournalCleared),
    };
    [result writeToURL:resultURL error:nil];
    NSLog(@"[LC_SIGNING_RESET] scope=%@ removed=%@ failed=%@ account_journal_found=%d account_journal_cleared=%d",
          fullReset ? @"full" : @"signing", [removed componentsJoinedByString:@","],
          [failed componentsJoinedByString:@","], accountJournalFound, accountJournalCleared);
}

static void LCPrepareEmbeddedSideStoreKeychain(void) {
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        // Copy before the rewrite starts; afterwards synchronizable items are invisible here.
        NSArray<NSString *> *migrated = LCMigrateSynchronizableKeychainItems();
        BOOL local = LCInstallLocalKeychainHooks();
        NSLog(@"[LC_KEYCHAIN_LOCAL] installed=%d migrated=%@", local, [migrated componentsJoinedByString:@","]);
        const char *home = getenv("HOME");
        if (!home || !home[0]) return;
        NSString *container = [NSString stringWithUTF8String:home];
        if (container.length == 0) return;
        LCPerformRequestedSigningStateReset(container, migrated);
    });
}

#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wundeclared-selector"
void installSideStoreHooks(void) {
    // REMOVE_NON_LIVE_SIDESTORE_UI_V1: LiveContainer owns product UI.
    LCPrepareEmbeddedSideStoreKeychain();
"""

# --- SideStoreSupport/SideStore.swift (host process) ---------------------------------

STOP_SERVICE_OLD = """    func v3_stopService() {
        let id = refreshRunID ?? UUID().uuidString
        finishRefreshContinuation(.failure(CombinedFailure(operation: "refresh", stage: .command, code: .cancelled, id: id)))
        service.stop(code: .cancelled)
    }
"""

RETIREMENT_HELPER = """    // A late launch callback can still spawn a database owner.
    func v3_waitForRetiredServiceExit(timeout: TimeInterval = 3) async throws -> Bool {
        let until = ProcessInfo.processInfo.systemUptime + timeout
        while true {
            try Task.checkCancellation()
            let exited = retiringPID <= 0 || (getpgid(retiringPID) == -1 && errno == ESRCH)
            if retiringRequestPending == nil && exited {
                return launchID == nil && sideStorePid == 0
            }
            guard ProcessInfo.processInfo.systemUptime < until else { return false }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
    }
"""

STOP_SERVICE_NEW = STOP_SERVICE_OLD + """    // LC_SIGNING_STATE_RESET_V1
    fileprivate var signingResetRetiring = false
""" + RETIREMENT_HELPER

CONNECT_OLD = """        // A cancelled begin-request may still call back with a newly launched process."""
RECONNECT_OLD = """        if service.isReady && (sideStorePid <= 0 || getpgid(sideStorePid) <= 0) { service.stop() }"""
CONNECT_GUARD = """        guard !signingResetRetiring else { throw V3ServiceBridge.SigningStateResetError.busy }
"""

BRIDGE_OLD = """    public func retireReconciledRefreshService(runID: String) {
        guard UUID(uuidString: runID)?.uuidString == runID else { return }
        RefreshHandler.shared.v3_stopService()
        disconnected()
        reconcileStatusOwnerAfterAuthoritativeEvidence("refresh:\\(runID)")
    }
"""

BRIDGE_NEW = BRIDGE_OLD + """
    // LC_SIGNING_STATE_RESET_V1: the embedded service owns its Keychain group and
    // preferences, which this process may not be able to reach. Leave a one-shot
    // request in the service container, restart the service and read back what the
    // new process cleared before SideStore opened that state.
    public struct SigningStateResetOutcome {
        public let removedItems: [String]
        public let failedItems: [String]
        public let migratedItems: [String]
        public let accountDatabaseJournalFound: Bool
        public let accountDatabaseJournalCleared: Bool
        public var complete: Bool { failedItems.isEmpty && accountDatabaseJournalCleared }

        public var technicalSummary: String {
            "signing_reset removed=" + (removedItems.isEmpty ? "none" : removedItems.joined(separator: ",")) +
                " failed=" + (failedItems.isEmpty ? "none" : failedItems.joined(separator: ",")) +
                " migrated=" + (migratedItems.isEmpty ? "none" : migratedItems.joined(separator: ",")) +
                " account_journal_found=\\(accountDatabaseJournalFound)" +
                " account_journal_cleared=\\(accountDatabaseJournalCleared)"
        }
    }

    public enum SigningStateResetError: Error { case busy, retirementTimedOut, unconfirmed }

    public func resetEmbeddedSigningState(fullReset: Bool,
                                          whileStopped: () -> [String] = { [] }) async throws -> SigningStateResetOutcome {
        let requestID = UUID().uuidString
        guard !isMutating else { throw SigningStateResetError.busy }
        let handler = RefreshHandler.shared
        activeMutation = requestID
        handler.signingResetRetiring = true
        defer {
            handler.signingResetRetiring = false
            if activeMutation == requestID { activeMutation = nil }
        }
        let home = getenv("LC_HOME_PATH").flatMap { String(validatingUTF8: $0) }
        let storage = try CombinedServiceConnection.resolveHost(home)
            .appendingPathComponent("Documents/SideStore", isDirectory: true)
        let requestURL = storage.appendingPathComponent(".LCSigningStateResetRequestV1.plist")
        let resultURL = storage.appendingPathComponent(".LCSigningStateResetResultV1.plist")
        try FileManager.default.createDirectory(at: storage, withIntermediateDirectories: true)
        guard !FileManager.default.fileExists(atPath: requestURL.path) else { throw SigningStateResetError.unconfirmed }
        // Let in-flight reads such as status snapshots finish instead of failing them.
        let quietUntil = Date().addingTimeInterval(3)
        while !pending.isEmpty && Date() < quietUntil {
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        guard pending.isEmpty else { throw SigningStateResetError.busy }
        try Task.checkCancellation()
        handler.v3_stopService()
        disconnected()
        guard try await handler.v3_waitForRetiredServiceExit() else { throw SigningStateResetError.retirementTimedOut }
        try Task.checkCancellation()
        let scope = fullReset ? "full" : "signing"
        let request: [String: Any] = ["version": 1, "requestID": requestID, "scope": scope]
        let encoded = try PropertyListSerialization.data(fromPropertyList: request, format: .binary, options: 0)
        try? FileManager.default.removeItem(at: resultURL)
        try encoded.write(to: requestURL, options: .atomic)
        defer {
            // Do not leave a failed launch's unconsumed request for an unrelated restart.
            if let data = try? Data(contentsOf: requestURL), data == encoded {
                try? FileManager.default.removeItem(at: requestURL)
            }
        }
        let hostFailures = whileStopped()
        handler.signingResetRetiring = false
        // Publication starts the irreversible part. Keep the lease through the
        // receipt check even if the caller disappears or cancels its task.
        let restart = Task { @MainActor in
            for attempt in 1...3 {
                do { try await self.connect(); return true }
                catch {
                    if attempt == 3 || !FileManager.default.fileExists(atPath: requestURL.path) { return false }
                    try? await Task.sleep(nanoseconds: 500_000_000)
                }
            }
            return false
        }
        let connected = await restart.value
        guard let data = try? Data(contentsOf: resultURL),
              let result = (try? PropertyListSerialization.propertyList(from: data, format: nil)) as? [String: Any],
              Self.strictInt(result["version"]) == 1,
              result["requestID"] as? String == requestID, result["scope"] as? String == scope,
              let removed = result["removed"] as? [String], let failed = result["failed"] as? [String],
              let migrated = result["migrated"] as? [String],
              let found = Self.strictBool(result["accountDatabaseJournalFound"]),
              let cleared = Self.strictBool(result["accountDatabaseJournalCleared"]) else {
            throw SigningStateResetError.unconfirmed
        }
        try? FileManager.default.removeItem(at: resultURL)
        return SigningStateResetOutcome(
            removedItems: removed, failedItems: failed + hostFailures + (connected ? [] : ["serviceRestart"]),
            migratedItems: migrated, accountDatabaseJournalFound: found, accountDatabaseJournalCleared: cleared)
    }
"""

# --- LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift ----------------------------

SETTINGS_IMPORT_OLD = """import Foundation
import SideStoreSupport
"""

SETTINGS_IMPORT_NEW = """import Foundation
import Security
import SideStoreSupport
"""

SETTINGS_STATE_OLD = """    @State var successShow = false
    @State var successDisplay = V3DisplayMessage.raw("")
"""

SETTINGS_STATE_NEW = """    @State var successShow = false
    @State var successDisplay = V3DisplayMessage.raw("")
    // LC_SIGNING_STATE_RESET_V1
    @State private var lcSideStoreResetShown = false
    @State private var lcSideStoreResetFailed = false
    @State private var lcSideStoreResetReport = ""
"""

SETTINGS_ALERT_OLD = """            .alert("lc.common.success".loc, isPresented: $successShow){
            } message: {
                V3LocalizedText(successDisplay)
            }
"""

SETTINGS_ALERT_NEW = SETTINGS_ALERT_OLD + """            .alert(lcSideStoreResetFailed ? "lc.common.error".loc : "lc.common.success".loc,
                   isPresented: $lcSideStoreResetShown) {
                Button("lc.common.ok".loc, role: .cancel) {}
                Button("lc.common.copy".loc) {
                    UIPasteboard.general.string = lcSideStoreResetReport
                }
            } message: {
                Text(lcSideStoreResetReport)
            }
"""

SETTINGS_NUKE_OLD = """    func nukeSideStore() async {
        guard let doRemove = await certificateRemoveAlert.open(), doRemove else {
            return
        }
        do {
            let fm = FileManager.default
            let sidestoreAppGroupURL = LCPath.lcGroupDocPath.deletingLastPathComponent()
            try fm.removeItem(at: sidestoreAppGroupURL.appendingPathComponent("Database"))
            try fm.removeItem(at: sidestoreAppGroupURL.appendingPathComponent("Apps"))
        } catch {
            print("wtf \\(error)")
        }
    }
"""

SETTINGS_NUKE_NEW = """    func nukeSideStore() async {
        guard let doRemove = await certificateRemoveAlert.open(), doRemove else {
            return
        }
        // LC_SIGNING_STATE_RESET_V1: the embedded service may use a Keychain group and
        // preferences this process cannot reach, so it clears them itself during the
        // restart requested here. This process removes only the files and the Keychain
        // items it can reach while the service is stopped.
        let language = V3AppLanguage.resolve(selectedDisplayLocale.identifier)
        let failed: Bool
        let report: String
        do {
            let outcome = try await V3ServiceBridge.shared.resetEmbeddedSigningState(fullReset: true) {
                let fm = FileManager.default
                let sidestoreAppGroupURL = LCPath.lcGroupDocPath.deletingLastPathComponent()
                var failures: [String] = []
                for name in ["Database", "Apps"] {
                    do { try fm.removeItem(at: sidestoreAppGroupURL.appendingPathComponent(name)) }
                    catch let error as CocoaError where error.code == .fileNoSuchFile { continue }
                    catch { failures.append("host.\\(name):\\((error as NSError).code)") }
                }
                let accounts = [
                    "appleIDEmailAddress", "appleIDPassword", "appleIDAdsid", "appleIDXcodeToken",
                    "LCSharedKeychainReadyV1", "LCSharedAuthenticationTransactionV1",
                    "LCSharedCertificateCommitV1", "LCSharedCertificateTransactionV1",
                    "LCAnisetteIdentityRecoveryV1", "identifier", "adiPb",
                ]
                var items = Set(["com.kdt.livecontainer", Bundle.main.bundleIdentifier].compactMap { $0 })
                    .flatMap { service in accounts.map { (service, $0) } }
                items.append(("com.kdt.livecontainer.pending-certificate", "pending-create-v1"))
                for (service, account) in items {
                    let query: [String: Any] = [
                        kSecClass as String: kSecClassGenericPassword,
                        kSecAttrService as String: service,
                        kSecAttrAccount as String: account,
                        kSecAttrSynchronizable as String: false,
                    ]
                    let status = SecItemDelete(query as CFDictionary)
                    if status != errSecSuccess && status != errSecItemNotFound {
                        failures.append("host.\\(account):\\(status)")
                    }
                }
                return failures
            }
            failed = !outcome.complete
            report = LCSigningStateResetCopy.nukeSummary(outcome, language: language)
        } catch {
            failed = true
            report = LCSigningStateResetCopy.nukeFailure(error, language: language)
        }
        await MainActor.run {
            sideStoreStatus.reload()
            lcSideStoreResetFailed = failed
            lcSideStoreResetReport = report
            lcSideStoreResetShown = true
        }
    }
"""

# --- LiveContainerSwiftUI/Views/V3UnifiedShell.swift ----------------------------------

SHELL_STORE_OLD = """@MainActor
final class V3AuthStore: ObservableObject {
"""

SHELL_STORE_NEW = """// LC_SIGNING_STATE_RESET_V1: copy for the embedded signing-state reset. The host
// bundle's string catalog does not contain it, so it is selected here and rendered
// verbatim.
enum LCSigningStateResetCopy {
    enum Outcome: Equatable { case cleared, stillBlocked, partial, busy, retirementTimedOut, failed }

    private static func pick(_ language: V3AppLanguage, _ english: String,
                             _ simplified: String, _ traditional: String) -> String {
        switch language {
        case .simplifiedChinese: return simplified
        case .traditionalChinese: return traditional
        default: return english
        }
    }

    static func explanation(_ language: V3AppLanguage) -> String {
        pick(language,
             "Embedded SideStore holds an interrupted account or certificate save that it could not verify, so sign-in stays blocked. Resetting the saved signing state signs embedded SideStore out of its Apple ID and clears the interrupted save records and any pending certificate request. Imported certificates and installed apps are kept. Sign in again afterwards.",
             "内置 SideStore 中有一次被中断、且无法核对的账户或证书保存记录，因此登录一直被阻止。重置已保存的签名状态会让内置 SideStore 退出 Apple ID，并清除中断的保存记录和待处理的证书请求；已导入的证书和已安装的 App 会保留。重置后请重新登录。",
             "內建 SideStore 中有一次被中斷、且無法核對的帳號或憑證儲存記錄，因此登入一直被阻擋。重設已儲存的簽署狀態會讓內建 SideStore 登出 Apple ID，並清除中斷的儲存記錄與待處理的憑證請求；已匯入的憑證與已安裝的 App 會保留。重設後請重新登入。")
    }

    static func button(_ language: V3AppLanguage) -> String {
        pick(language, "Reset Saved Signing State", "重置已保存的签名状态", "重設已儲存的簽署狀態")
    }

    static func resetting(_ language: V3AppLanguage) -> String {
        pick(language, "Resetting...", "正在重置…", "正在重設…")
    }

    static func confirmTitle(_ language: V3AppLanguage) -> String {
        pick(language, "Reset saved signing state?", "要重置已保存的签名状态吗？", "要重設已儲存的簽署狀態嗎？")
    }

    static func confirmMessage(_ language: V3AppLanguage) -> String {
        pick(language,
             "Embedded SideStore restarts and signs out of its Apple ID. Interrupted save records and pending certificate requests are discarded. This cannot be undone.",
             "内置 SideStore 会重新启动并退出 Apple ID，中断的保存记录和待处理的证书请求将被丢弃，且无法撤销。",
             "內建 SideStore 會重新啟動並登出 Apple ID，中斷的儲存記錄與待處理的憑證請求將被捨棄，且無法復原。")
    }

    static func confirmAction(_ language: V3AppLanguage) -> String {
        pick(language, "Reset and Sign Out", "重置并退出登录", "重設並登出")
    }

    static func outcome(_ outcome: Outcome, language: V3AppLanguage) -> String {
        switch outcome {
        case .cleared:
            return pick(language, "The saved signing state was reset. You can begin sign-in again.",
                        "已重置签名状态，现在可以重新开始登录。", "已重設簽署狀態，現在可以重新開始登入。")
        case .stillBlocked:
            return pick(language,
                        "The reset ran, but SideStore still reports unverified saved state. Copy the diagnostics below and report them.",
                        "已执行重置，但 SideStore 仍报告存在未核对的保存状态。请复制下方的诊断信息反馈。",
                        "已執行重設，但 SideStore 仍回報有未核對的儲存狀態。請複製下方的診斷資訊回報。")
        case .partial:
            return pick(language,
                        "Some reset steps failed. Saved sign-in or signing data may remain. Check the diagnostics before retrying.",
                        "部分重置步骤失败，可能仍有登录或签名记录。请查看诊断信息后再试。",
                        "部分重設步驟失敗，可能仍有登入或簽署記錄。請查看診斷資訊後再試。")
        case .busy:
            return busy(language)
        case .retirementTimedOut:
            return pick(language,
                        "SideStore did not stop in time. The reset was not started. Wait for it to exit before retrying.",
                        "SideStore 未能及时退出，尚未开始重置。请等服务退出后再试。",
                        "SideStore 未能及時結束，尚未開始重設。請等服務結束後再試。")
        case .failed:
            return pick(language,
                        "The reset could not be confirmed. Some data may have been cleared. Check Account and Signing before retrying.",
                        "无法确认重置结果，部分数据可能已清除。请先检查「账户与签名」，再决定是否重试。",
                        "無法確認重設結果，部分資料可能已清除。請先檢查「帳號與簽署」，再決定是否重試。")
        }
    }

    static func busy(_ language: V3AppLanguage) -> String {
        pick(language, "SideStore is busy. Wait for the current operation to finish, then try again.",
             "SideStore 正在执行其他操作，请等它完成后再试。", "SideStore 正在執行其他操作，請等它完成後再試。")
    }

    static func failureOutcome(_ error: Error) -> Outcome {
        switch error as? V3ServiceBridge.SigningStateResetError {
        case .busy: return .busy
        case .retirementTimedOut: return .retirementTimedOut
        default: return .failed
        }
    }

    static func technicalDetails(_ error: Error) -> String {
        if let reason = error as? V3ServiceBridge.SigningStateResetError { return "signing_reset_error=\\(reason)" }
        return (error as? CombinedFailure)?.technicalDetails ??
            "signing_reset_error=\\((error as NSError).domain):\\((error as NSError).code)"
    }

    static func nukeSummary(_ outcome: V3ServiceBridge.SigningStateResetOutcome, language: V3AppLanguage) -> String {
        guard outcome.complete else { return Self.outcome(.partial, language: language) + "\\n\\n" + outcome.technicalSummary }
        let count = outcome.removedItems.count
        return pick(language,
                    "SideStore was reset. Embedded SideStore restarted and cleared its saved sign-in and signing records (\\(count) Keychain items). Sign in again from Account and Signing.",
                    "SideStore 已重置。内置 SideStore 已重新启动，并清除了已保存的登录与签名记录（\\(count) 个钥匙串项目）。请在「账户与签名」中重新登录。",
                    "SideStore 已重設。內建 SideStore 已重新啟動，並清除了已儲存的登入與簽署記錄（\\(count) 個鑰匙圈項目）。請在「帳號與簽署」中重新登入。") +
            "\\n\\n" + outcome.technicalSummary
    }

    static func nukeFailure(_ error: Error, language: V3AppLanguage) -> String {
        let text = outcome(failureOutcome(error), language: language)
        return text + "\\n\\n" + technicalDetails(error)
    }
}

@MainActor
final class V3AuthStore: ObservableObject {
"""

SHELL_STORE_STATE_OLD = """    @Published private(set) var checkingProvisioningStorage = false
"""

SHELL_STORE_STATE_NEW = """    @Published private(set) var checkingProvisioningStorage = false
    // LC_SIGNING_STATE_RESET_V1: the reset is offered only after the service's own
    // storage check left its reconciliation hold in place.
    @Published private(set) var lcSavedSigningStateCheckFailed = false
    @Published private(set) var lcResettingSigningState = false
    @Published private(set) var lcSigningStateResetOutcome: LCSigningStateResetCopy.Outcome?
"""

SHELL_CHECK_OLD = """    func checkProvisioningStorage() {
        guard canCheckProvisioningStorage || canCheckPendingCertificateRecovery else { return }
        checkingProvisioningStorage = true
        Task { @MainActor in
            defer { checkingProvisioningStorage = false }
            do {
                _ = try await V3ServiceBridge.shared.request(operation: "authReconcileStorage")
                let confirmed = await reconcile(force: true)
                if confirmed && pendingCertificateRecoveryState == .activationRequired && !provisioningRecoveryRequiresReconciliation {
                    message = pendingCertificateRecoveryState.guidance
                } else if confirmed && pendingCertificateRecoveryState == .ready && !provisioningRecoveryRequiresReconciliation {
                    message = "The pending certificate request still needs attention. If Retry Provisioning is available below, use it to finish signing setup."
                } else {
                    message = !confirmed || provisioningRecoveryRequiresReconciliation || pendingCertificateRecoveryState.requiresAttention
                        ? "Saved signing state is still unverified. Review the account and certificate storage diagnostics before another attempt." + "\\nError ID: SS-SAVE-D030"
                        : "Saved account state was verified. You can continue setup."
                }
            } catch {
                message = "SideStore could not verify saved account state. Reload status and review the storage diagnostics." + "\\nError ID: SS-SAVE-D031"
                provisioningTechnical = (error as? CombinedFailure)?.technicalDetails ?? ""
            }
        }
    }
"""

SHELL_CHECK_NEW = """    func checkProvisioningStorage() {
        guard canCheckProvisioningStorage || canCheckPendingCertificateRecovery else { return }
        checkingProvisioningStorage = true
        lcSigningStateResetOutcome = nil
        Task { @MainActor in
            defer { checkingProvisioningStorage = false }
            do {
                _ = try await V3ServiceBridge.shared.request(operation: "authReconcileStorage")
                let confirmed = await reconcile(force: true)
                if confirmed && pendingCertificateRecoveryState == .activationRequired && !provisioningRecoveryRequiresReconciliation {
                    message = pendingCertificateRecoveryState.guidance
                } else if confirmed && pendingCertificateRecoveryState == .ready && !provisioningRecoveryRequiresReconciliation {
                    message = "The pending certificate request still needs attention. If Retry Provisioning is available below, use it to finish signing setup."
                } else {
                    message = !confirmed || provisioningRecoveryRequiresReconciliation || pendingCertificateRecoveryState.requiresAttention
                        ? "Saved signing state is still unverified. Review the account and certificate storage diagnostics before another attempt." + "\\nError ID: SS-SAVE-D030"
                        : "Saved account state was verified. You can continue setup."
                }
                lcSavedSigningStateCheckFailed = !confirmed || provisioningRecoveryRequiresReconciliation
            } catch {
                let technical = (error as? CombinedFailure)?.technicalDetails ?? ""
                // LC_SIGNING_STATE_RESET_V1: part of the repair may have completed before
                // the failure, so read the authoritative state again before reporting it.
                let confirmed = await reconcile(force: true)
                message = "SideStore could not verify saved account state. Reload status and review the storage diagnostics." + "\\nError ID: SS-SAVE-D031"
                provisioningTechnical = technical
                lcSavedSigningStateCheckFailed = !confirmed || provisioningRecoveryRequiresReconciliation
            }
        }
    }

    // LC_SIGNING_STATE_RESET_V1
    var lcCanResetSavedSigningState: Bool {
        lcSavedSigningStateCheckFailed && provisioningRecoveryRequiresReconciliation && !lcResettingSigningState &&
            !checkingProvisioningStorage && !hasSession && !isCancelling && !provisioningRetryBlockedByActiveSession
    }

    func lcResetSavedSigningState(onFinish: @escaping @MainActor () -> Void = {}) {
        guard lcCanResetSavedSigningState else { return }
        lcResettingSigningState = true
        lcSigningStateResetOutcome = nil
        Task { @MainActor in
            defer {
                lcResettingSigningState = false
                onFinish()
            }
            do {
                let outcome = try await V3ServiceBridge.shared.resetEmbeddedSigningState(fullReset: false)
                var confirmed = await reconcile(force: true)
                if !confirmed {
                    // The first snapshot can race the restarted service's startup.
                    try? await Task.sleep(nanoseconds: 700_000_000)
                    confirmed = await reconcile(force: true)
                }
                let cleared = outcome.complete && confirmed && !provisioningRecoveryRequiresReconciliation
                lcSavedSigningStateCheckFailed = !cleared
                lcSigningStateResetOutcome = outcome.complete ? (cleared ? .cleared : .stillBlocked) : .partial
                message = ""
                provisioningTechnical = cleared ? "" : outcome.technicalSummary
            } catch {
                let technical = LCSigningStateResetCopy.technicalDetails(error)
                _ = await reconcile(force: true)
                lcSigningStateResetOutcome = LCSigningStateResetCopy.failureOutcome(error)
                provisioningTechnical = technical
            }
        }
    }
"""

SHELL_VIEW_STATE_OLD = """    @State private var confirmPendingCertificateActivation = false
"""

SHELL_VIEW_STATE_NEW = """    @State private var confirmPendingCertificateActivation = false
    @State private var lcConfirmSigningStateReset = false // LC_SIGNING_STATE_RESET_V1
"""

SHELL_VIEW_BUTTON_OLD = """        if auth.provisioningRecoveryRequiresReconciliation {
            Button(LocalizedStringKey(auth.checkingProvisioningStorage ? "Checking Saved State..." : "Check Saved Signing State")) {
                auth.checkProvisioningStorage()
            }
            .disabled(!auth.canCheckProvisioningStorage)
        }
"""

SHELL_VIEW_BUTTON_NEW = """        if auth.provisioningRecoveryRequiresReconciliation {
            Button(LocalizedStringKey(auth.checkingProvisioningStorage ? "Checking Saved State..." : "Check Saved Signing State")) {
                auth.checkProvisioningStorage()
            }
            .disabled(!auth.canCheckProvisioningStorage || auth.lcResettingSigningState)
        }
        lcSigningStateResetContent // LC_SIGNING_STATE_RESET_V1
"""

SHELL_VIEW_CONTENT_OLD = """    @MainActor private func prepareSignIn() async {
"""

SHELL_VIEW_CONTENT_NEW = """    // LC_SIGNING_STATE_RESET_V1: last resort once the service's own storage check
    // could not clear its reconciliation hold. Always confirmed explicitly.
    @ViewBuilder private var lcSigningStateResetContent: some View {
        let language = V3AppLanguage.resolve(displayLocale.identifier)
        if let outcome = auth.lcSigningStateResetOutcome {
            Text(verbatim: LCSigningStateResetCopy.outcome(outcome, language: language))
                .font(.footnote)
                .foregroundColor(outcome == .cleared ? .green : .orange)
                .fixedSize(horizontal: false, vertical: true)
        }
        if auth.lcSavedSigningStateCheckFailed && auth.provisioningRecoveryRequiresReconciliation {
            VStack(alignment: .leading, spacing: 8) {
                Text(verbatim: LCSigningStateResetCopy.explanation(language))
                    .font(.footnote).foregroundColor(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Button(role: .destructive) {
                    lcConfirmSigningStateReset = true
                } label: {
                    Text(verbatim: auth.lcResettingSigningState
                        ? LCSigningStateResetCopy.resetting(language) : LCSigningStateResetCopy.button(language))
                }
                .disabled(!auth.lcCanResetSavedSigningState)
                .accessibilityIdentifier("signin.reset-saved-signing-state")
                .confirmationDialog(Text(verbatim: LCSigningStateResetCopy.confirmTitle(language)),
                    isPresented: $lcConfirmSigningStateReset, titleVisibility: .visible) {
                    Button(role: .destructive) {
                        auth.lcResetSavedSigningState { status.reload() }
                    } label: {
                        Text(verbatim: LCSigningStateResetCopy.confirmAction(language))
                    }
                    Button("Cancel", role: .cancel) {}
                } message: {
                    Text(verbatim: LCSigningStateResetCopy.confirmMessage(language))
                }
            }
        }
        if !auth.hasProvisioningProblem && !auth.provisioningTechnical.isEmpty &&
            (auth.lcSavedSigningStateCheckFailed || auth.lcSigningStateResetOutcome != nil) {
            DisclosureGroup("Technical details") {
                Text(auth.provisioningTechnical).environment(\\.layoutDirection, .leftToRight)
                    .font(.caption2)
                    .textSelection(.enabled)
            }
            Button("Copy Diagnostics") {
                UIPasteboard.general.string = V3DiagnosticCopy.details(visibleMessage: auth.message,
                    technical: auth.provisioningTechnical)
            }
            .font(.caption)
        }
    }

    @MainActor private func prepareSignIn() async {
"""


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise ValueError(f"Could not find unique {label} anchor (found {count})")
    return text.replace(old, new, 1)


PATCHES = (
    (HOOKS_REL, "LCPrepareEmbeddedSideStoreKeychain();", (
        (HOOKS_IMPORT_OLD, HOOKS_IMPORT_NEW, "UserNotifications import in SideStoreHooks.m"),
        (HOOKS_INSTALL_OLD, HOOKS_INSTALL_NEW, "installSideStoreHooks in SideStoreHooks.m"),
    )),
    (SIDESTORE_REL, "public func resetEmbeddedSigningState(", (
        (STOP_SERVICE_OLD, STOP_SERVICE_NEW, "RefreshHandler.v3_stopService in SideStore.swift"),
        (CONNECT_OLD, CONNECT_GUARD + CONNECT_OLD, "reset connection admission"),
        (RECONNECT_OLD, CONNECT_GUARD + RECONNECT_OLD, "reset connection recheck"),
        (BRIDGE_OLD, BRIDGE_NEW, "V3ServiceBridge.retireReconciledRefreshService in SideStore.swift"),
    )),
    (SETTINGS_REL, "resetEmbeddedSigningState(fullReset: true)", (
        (SETTINGS_IMPORT_OLD, SETTINGS_IMPORT_NEW, "imports in LCSettingsView.swift"),
        (SETTINGS_STATE_OLD, SETTINGS_STATE_NEW, "success alert state in LCSettingsView.swift"),
        (SETTINGS_ALERT_OLD, SETTINGS_ALERT_NEW, "success alert in LCSettingsView.swift"),
        (SETTINGS_NUKE_OLD, SETTINGS_NUKE_NEW, "nukeSideStore in LCSettingsView.swift"),
    )),
    (SHELL_REL, "func lcResetSavedSigningState(", (
        (SHELL_STORE_OLD, SHELL_STORE_NEW, "V3AuthStore declaration in V3UnifiedShell.swift"),
        (SHELL_STORE_STATE_OLD, SHELL_STORE_STATE_NEW, "V3AuthStore storage-check state in V3UnifiedShell.swift"),
        (SHELL_CHECK_OLD, SHELL_CHECK_NEW, "V3AuthStore.checkProvisioningStorage in V3UnifiedShell.swift"),
        (SHELL_VIEW_STATE_OLD, SHELL_VIEW_STATE_NEW, "V3SignInView state in V3UnifiedShell.swift"),
        (SHELL_VIEW_BUTTON_OLD, SHELL_VIEW_BUTTON_NEW, "Check Saved Signing State button in V3UnifiedShell.swift"),
        (SHELL_VIEW_CONTENT_OLD, SHELL_VIEW_CONTENT_NEW, "V3SignInView.prepareSignIn in V3UnifiedShell.swift"),
    )),
)


def patch_repository(target_dir: Path) -> bool:
    updated = {}
    for rel, token, replacements in PATCHES:
        path = target_dir / rel
        if not path.is_file():
            raise FileNotFoundError(f"Missing {rel} at {path}")
        text = path.read_text(encoding="utf-8")
        if MARKER in text:
            if token not in text:
                raise ValueError(f"Previous signing state reset patch in {rel} is partial")
            continue
        for old, new, label in replacements:
            text = replace_once(text, old, new, label)
        updated[path] = text
    # Every anchor is resolved before anything is written, so a moved anchor
    # never leaves the host and the service with only half of the protocol.
    for path, text in updated.items():
        path.write_text(text, encoding="utf-8")
    return bool(updated)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: patch_signing_state_reset.py <path-to-LiveContainer>", file=sys.stderr)
        sys.exit(1)
    applied = patch_repository(Path(sys.argv[1]))
    print(f"Patch applied: {applied}")
