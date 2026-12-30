"""Service-process fragments for existing SideStore Anisette client settings.

The packaged SideStore service is not rebuilt.  The caller inserts these helpers
into SideStoreSupport/SideStoreHooks.m and calls them after local Keychain
migration, before SideStore opens its preferences and Keychain.
"""

HOOK_CALL = "    LCPerformRequestedAnisetteClientMaintenance(container);"

HOOK_HELPERS = r'''// LC_ANISETTE_CLIENT_CONFIG_SERVICE_V1
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

static NSString *const LCAnisetteClientConfigRequestName = @".LCAnisetteClientConfigRequestV1.plist";
static NSString *const LCAnisetteClientConfigResultName = @".LCAnisetteClientConfigResultV1.plist";

static BOOL LCAnisetteClientPrintableString(id value, NSUInteger maximumBytes) {
    if (![value isKindOfClass:NSString.class] || [value length] == 0) return NO;
    NSData *bytes = [value dataUsingEncoding:NSASCIIStringEncoding allowLossyConversion:NO];
    if (!bytes || bytes.length == 0 || bytes.length > maximumBytes) return NO;
    const unsigned char *characters = bytes.bytes;
    BOOL hasVisibleCharacter = NO;
    for (NSUInteger i = 0; i < bytes.length; i++) {
        if (characters[i] < 0x20 || characters[i] > 0x7e) return NO;
        if (characters[i] > 0x20) hasVisibleCharacter = YES;
    }
    return hasVisibleCharacter;
}

static BOOL LCAnisetteClientCanonicalRequestID(id value) {
    if (![value isKindOfClass:NSString.class] || [value length] != 36) return NO;
    NSUUID *identifier = [[NSUUID alloc] initWithUUIDString:value];
    return identifier != nil && [identifier.UUIDString isEqualToString:value];
}

// Limit allocation and reads independently of the reported file size. A symlink,
// FIFO or device at this private one-shot path must never be followed or waited on.
static NSData *LCReadAnisetteClientRequest(NSString *path, BOOL *found, NSString **errorCode) {
    *found = YES;
    int descriptor = open(path.fileSystemRepresentation, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (descriptor < 0) {
        if (errno == ENOENT) *found = NO;
        *errorCode = @"requestReadFailed";
        return nil;
    }
    struct stat attributes;
    if (fstat(descriptor, &attributes) != 0 || !S_ISREG(attributes.st_mode) || attributes.st_size < 0) {
        close(descriptor);
        *errorCode = @"requestReadFailed";
        return nil;
    }
    if (attributes.st_size > 8192) {
        close(descriptor);
        *errorCode = @"requestTooLarge";
        return nil;
    }
    NSMutableData *data = [NSMutableData dataWithLength:8193];
    NSUInteger count = 0;
    while (count < data.length) {
        ssize_t received = read(descriptor, (unsigned char *)data.mutableBytes + count, data.length - count);
        if (received < 0 && errno == EINTR) continue;
        if (received < 0) {
            close(descriptor);
            *errorCode = @"requestReadFailed";
            return nil;
        }
        if (received == 0) break;
        count += (NSUInteger)received;
    }
    close(descriptor);
    if (count > 8192) {
        *errorCode = @"requestTooLarge";
        return nil;
    }
    data.length = count;
    return data;
}

static void LCWriteAnisetteClientResult(NSString *container, NSString *requestID, NSString *action,
                                      BOOL success, NSString *errorCode, BOOL clientInfoApplied,
                                      BOOL userAgentApplied, BOOL adiReset) {
    NSMutableDictionary *result = [@{
        @"version": @1, @"action": action, @"success": @(success), @"errorCode": errorCode,
        @"clientInfoApplied": @(clientInfoApplied), @"userAgentApplied": @(userAgentApplied),
        @"adiReset": @(adiReset),
    } mutableCopy];
    if (requestID) result[@"requestID"] = requestID;
    NSData *data = [NSPropertyListSerialization dataWithPropertyList:result
        format:NSPropertyListBinaryFormat_v1_0 options:0 error:nil];
    NSString *path = [container stringByAppendingPathComponent:LCAnisetteClientConfigResultName];
    [data writeToFile:path options:NSDataWritingAtomic error:nil];
}

static BOOL LCAnisetteClientDefaultsMatch(NSUserDefaults *defaults, NSString *key, id expected) {
    id actual = [defaults objectForKey:key];
    return expected == nil ? actual == nil : [expected isEqual:actual];
}

static void LCAnisetteClientRestoreDefault(NSUserDefaults *defaults, NSString *key, id previous) {
    if (previous) [defaults setObject:previous forKey:key];
    else [defaults removeObjectForKey:key];
}

// These are the exact existing preference keys consumed by the packaged
// SideStore AnisetteConfigManager. No identities, arbitrary headers, credentials
// or JSON configurations are changed by applying these two client headers.
static NSString *LCAnisetteClientRemoteServerError(NSString *serverURL) {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    id onDevice = [defaults objectForKey:@"useOnDeviceAnisette"];
    id offline = [defaults objectForKey:@"isAnisetteOfflineMode"];
    if (([onDevice respondsToSelector:@selector(boolValue)] && [onDevice boolValue]) ||
        ([offline respondsToSelector:@selector(boolValue)] && [offline boolValue])) {
        return @"remoteDisabled";
    }
    id selectedServer = [defaults objectForKey:@"menuAnisetteURL"];
    if (![selectedServer isKindOfClass:NSString.class] || ![selectedServer isEqualToString:serverURL]) {
        return @"serverSelectionChanged";
    }
    return nil;
}

static NSString *LCApplyAnisetteClientDefaults(NSDictionary *request) {
    NSString *serverError = LCAnisetteClientRemoteServerError(request[@"serverURL"]);
    if (serverError) return serverError;
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    NSString *clientInfo = request[@"clientInfo"];
    NSString *userAgent = request[@"userAgent"];
    id previousClientInfo = [defaults objectForKey:@"customAnisetteClientInfo"];
    id previousUserAgent = [defaults objectForKey:@"customAnisetteUserAgent"];
    BOOL applied = NO;
    @try {
        [defaults setObject:clientInfo forKey:@"customAnisetteClientInfo"];
        if (userAgent) [defaults setObject:userAgent forKey:@"customAnisetteUserAgent"];
        BOOL synchronized = [defaults synchronize];
        applied = synchronized && LCAnisetteClientDefaultsMatch(defaults, @"customAnisetteClientInfo", clientInfo) &&
            LCAnisetteClientDefaultsMatch(defaults, @"customAnisetteUserAgent", userAgent ?: previousUserAgent);
    } @catch (NSException *exception) {
        applied = NO;
    }
    if (applied) return nil;
    BOOL restored = NO;
    @try {
        LCAnisetteClientRestoreDefault(defaults, @"customAnisetteClientInfo", previousClientInfo);
        LCAnisetteClientRestoreDefault(defaults, @"customAnisetteUserAgent", previousUserAgent);
        BOOL synchronized = [defaults synchronize];
        restored = synchronized && LCAnisetteClientDefaultsMatch(defaults, @"customAnisetteClientInfo", previousClientInfo) &&
            LCAnisetteClientDefaultsMatch(defaults, @"customAnisetteUserAgent", previousUserAgent);
    } @catch (NSException *exception) {
        restored = NO;
    }
    return restored ? @"preferencesWriteFailed" : @"preferencesRollbackFailed";
}

static NSDictionary *LCAnisetteClientLocalItemQuery(NSString *account) {
    return @{
        (__bridge id)kSecClass: (__bridge id)kSecClassGenericPassword,
        (__bridge id)kSecAttrService: @"com.kdt.livecontainer",
        (__bridge id)kSecAttrAccount: account,
        (__bridge id)kSecAttrSynchronizable: (__bridge id)kCFBooleanFalse,
    };
}

// An explicit local blob reset is intentionally narrower than SideStore's
// "Reset & Sign Out": preserve the identifier, credentials, certificates and
// header settings. A fresh service process has no live Anisette memory cache.
static NSString *LCResetLocalAnisetteClientADI(void) {
    NSDictionary *journal = LCAnisetteClientLocalItemQuery(@"LCAnisetteIdentityRecoveryV1");
    OSStatus status = SecItemCopyMatching((__bridge CFDictionaryRef)journal, NULL);
    if (status == errSecSuccess) return @"keychainRecoveryPending";
    if (status != errSecItemNotFound) return @"keychainReadFailed";
    // A later first migration could restore the original synchronized blob.
    // This narrow reset must not create the marker or skip migration for other items.
    status = SecItemCopyMatching((__bridge CFDictionaryRef)LCLocalKeychainMigrationMarker(), NULL);
    if (status != errSecSuccess) return @"keychainReadFailed";
    NSDictionary *blob = LCAnisetteClientLocalItemQuery(@"adiPb");
    status = SecItemDelete((__bridge CFDictionaryRef)blob);
    if (status != errSecSuccess && status != errSecItemNotFound) return @"keychainDeleteFailed";
    status = SecItemCopyMatching((__bridge CFDictionaryRef)blob, NULL);
    return status == errSecItemNotFound ? nil : @"keychainVerificationFailed";
}

static void LCPerformRequestedAnisetteClientMaintenance(NSString *container) {
    NSString *requestPath = [container stringByAppendingPathComponent:LCAnisetteClientConfigRequestName];
    BOOL found = NO;
    NSString *readError = nil;
    NSData *data = LCReadAnisetteClientRequest(requestPath, &found, &readError);
    if (!found) return;
    id decoded = data ? [NSPropertyListSerialization propertyListWithData:data
        options:NSPropertyListImmutable format:NULL error:nil] : nil;
    NSDictionary *request = [decoded isKindOfClass:NSDictionary.class] ? decoded : nil;
    NSString *requestID = LCAnisetteClientCanonicalRequestID(request[@"requestID"]) ? request[@"requestID"] : nil;
    id requestedAction = request[@"action"];
    NSString *action = [requestedAction isKindOfClass:NSString.class] &&
        ([@"apply" isEqualToString:requestedAction] || [@"resetADI" isEqualToString:requestedAction]) ? requestedAction : @"unknown";
    // unlink never traverses a symlink or recursively removes a directory. A
    // request that cannot be consumed is not allowed to mutate either store.
    if (unlink(requestPath.fileSystemRepresentation) != 0) {
        LCWriteAnisetteClientResult(container, requestID, action, NO, @"requestConsumeFailed", NO, NO, NO);
        return;
    }
    if (!data) {
        LCWriteAnisetteClientResult(container, requestID, action, NO, readError ?: @"requestReadFailed", NO, NO, NO);
        return;
    }
    BOOL applying = [action isEqualToString:@"apply"];
    NSSet *allowedKeys = applying ? [NSSet setWithArray:@[@"version", @"requestID", @"action", @"serverURL", @"clientInfo", @"userAgent"]] :
        [NSSet setWithArray:@[@"version", @"requestID", @"action", @"serverURL"]];
    id version = request[@"version"];
    BOOL validVersion = [version isKindOfClass:NSNumber.class] &&
        CFGetTypeID((__bridge CFTypeRef)version) != CFBooleanGetTypeID() &&
        !CFNumberIsFloatType((__bridge CFNumberRef)version) && [version isEqual:@1];
    BOOL valid = request != nil && requestID != nil && validVersion && ![action isEqualToString:@"unknown"] &&
        [[NSSet setWithArray:request.allKeys] isSubsetOfSet:allowedKeys];
    valid = valid && LCAnisetteClientPrintableString(request[@"serverURL"], 2048);
    if (applying) {
        valid = valid &&
            LCAnisetteClientPrintableString(request[@"clientInfo"], 1024) &&
            (request[@"userAgent"] == nil || LCAnisetteClientPrintableString(request[@"userAgent"], 512));
    }
    if (!valid) {
        LCWriteAnisetteClientResult(container, requestID, action, NO, @"invalidRequest", NO, NO, NO);
        return;
    }
    NSString *operationError = applying ? LCApplyAnisetteClientDefaults(request) :
        (LCAnisetteClientRemoteServerError(request[@"serverURL"]) ?: LCResetLocalAnisetteClientADI());
    BOOL success = operationError == nil;
    LCWriteAnisetteClientResult(container, requestID, action, success, operationError ?: @"none",
        success && applying, success && applying && request[@"userAgent"] != nil, success && !applying);
}
'''
