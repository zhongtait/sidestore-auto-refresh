#!/usr/bin/env python3
"""Patch SideStoreHooks.m so embedded SideStore Keychain items stay device-local.

Prevents iCloud Keychain (.synchronizable(true)) from syncing local SideStore
state markers (LCSharedKeychainReadyV1 / signed-out-v1), transaction journals,
Anisette pairs (identifier / adiPb), and auth tokens across multiple devices
signed into the same Apple / iCloud account.
"""
from __future__ import annotations

from pathlib import Path
import sys

MARKER = "LC_SIDESTORE_LOCAL_KEYCHAIN_V1"
HOOKS_REL = Path("SideStoreSupport/SideStoreHooks.m")

IMPORT_OLD = "@import UserNotifications;\n"
IMPORT_NEW = """@import UserNotifications;
@import Security;
#include <dlfcn.h>

// LC_SIDESTORE_LOCAL_KEYCHAIN_V1: keep embedded SideStore Keychain items device-local.
typedef void (*lc_litehook_rebind_symbol_fn)(const void *targetHeader, void *replacee, void *replacement,
                                             bool (*exceptionFilter)(const void *header));

static OSStatus (*orig_ss_SecItemAdd)(CFDictionaryRef attributes, CFTypeRef *result) = NULL;
static OSStatus (*orig_ss_SecItemCopyMatching)(CFDictionaryRef query, CFTypeRef *result) = NULL;
static OSStatus (*orig_ss_SecItemUpdate)(CFDictionaryRef query, CFDictionaryRef attributesToUpdate) = NULL;
static OSStatus (*orig_ss_SecItemDelete)(CFDictionaryRef query) = NULL;

static CFDictionaryRef ss_copyLocalOnlyKeychainDict(CFDictionaryRef dict) {
    if (!dict) return NULL;
    CFTypeRef syncVal = CFDictionaryGetValue(dict, kSecAttrSynchronizable);
    if (!syncVal) return NULL;
    if (CFEqual(syncVal, kCFBooleanTrue) || CFEqual(syncVal, kSecAttrSynchronizableAny)) {
        CFMutableDictionaryRef mutableCopy = CFDictionaryCreateMutableCopy(kCFAllocatorDefault, 0, dict);
        if (!mutableCopy) return NULL;
        CFDictionarySetValue(mutableCopy, kSecAttrSynchronizable, kCFBooleanFalse);
        return mutableCopy;
    }
    return NULL;
}

static OSStatus ss_SecItemAdd(CFDictionaryRef attributes, CFTypeRef *result) {
    CFDictionaryRef localAttrs = ss_copyLocalOnlyKeychainDict(attributes);
    OSStatus status = orig_ss_SecItemAdd(localAttrs ? localAttrs : attributes, result);
    if (localAttrs) CFRelease(localAttrs);
    return status;
}

static OSStatus ss_SecItemCopyMatching(CFDictionaryRef query, CFTypeRef *result) {
    CFDictionaryRef localQuery = ss_copyLocalOnlyKeychainDict(query);
    OSStatus status = orig_ss_SecItemCopyMatching(localQuery ? localQuery : query, result);
    if (localQuery) CFRelease(localQuery);
    return status;
}

static OSStatus ss_SecItemUpdate(CFDictionaryRef query, CFDictionaryRef attributesToUpdate) {
    CFDictionaryRef localQuery = ss_copyLocalOnlyKeychainDict(query);
    CFDictionaryRef localAttrs = ss_copyLocalOnlyKeychainDict(attributesToUpdate);
    OSStatus status = orig_ss_SecItemUpdate(localQuery ? localQuery : query, localAttrs ? localAttrs : attributesToUpdate);
    if (status == errSecParam && localAttrs) {
        status = orig_ss_SecItemUpdate(localQuery ? localQuery : query, attributesToUpdate);
    }
    if (localQuery) CFRelease(localQuery);
    if (localAttrs) CFRelease(localAttrs);
    return status;
}

static OSStatus ss_SecItemDelete(CFDictionaryRef query) {
    CFDictionaryRef localQuery = ss_copyLocalOnlyKeychainDict(query);
    OSStatus status = orig_ss_SecItemDelete(localQuery ? localQuery : query);
    if (localQuery) CFRelease(localQuery);
    return status;
}

static void installSideStoreKeychainLocalHooks(void) {
    lc_litehook_rebind_symbol_fn rebindFn =
        (lc_litehook_rebind_symbol_fn)dlsym(RTLD_DEFAULT, "litehook_rebind_symbol");
    if (!rebindFn) {
        NSLog(@"[SIDESTORE_STARTUP] LC_SIDESTORE_LOCAL_KEYCHAIN_V1 skipped reason=litehook_unavailable");
        return;
    }
    void *secHandle = dlopen("/System/Library/Frameworks/Security.framework/Security", RTLD_NOLOAD);
    void *lookupScope = secHandle ? secHandle : RTLD_DEFAULT;
    orig_ss_SecItemAdd = (OSStatus (*)(CFDictionaryRef, CFTypeRef *))dlsym(lookupScope, "SecItemAdd");
    orig_ss_SecItemCopyMatching = (OSStatus (*)(CFDictionaryRef, CFTypeRef *))dlsym(lookupScope, "SecItemCopyMatching");
    orig_ss_SecItemUpdate = (OSStatus (*)(CFDictionaryRef, CFDictionaryRef))dlsym(lookupScope, "SecItemUpdate");
    orig_ss_SecItemDelete = (OSStatus (*)(CFDictionaryRef))dlsym(lookupScope, "SecItemDelete");
    if (!orig_ss_SecItemAdd || !orig_ss_SecItemCopyMatching || !orig_ss_SecItemUpdate || !orig_ss_SecItemDelete) {
        NSLog(@"[SIDESTORE_STARTUP] LC_SIDESTORE_LOCAL_KEYCHAIN_V1 skipped reason=secitem_unavailable");
        return;
    }
    rebindFn(NULL, (void *)orig_ss_SecItemAdd, (void *)ss_SecItemAdd, NULL);
    rebindFn(NULL, (void *)orig_ss_SecItemCopyMatching, (void *)ss_SecItemCopyMatching, NULL);
    rebindFn(NULL, (void *)orig_ss_SecItemUpdate, (void *)ss_SecItemUpdate, NULL);
    rebindFn(NULL, (void *)orig_ss_SecItemDelete, (void *)ss_SecItemDelete, NULL);
    NSLog(@"[SIDESTORE_STARTUP] LC_SIDESTORE_LOCAL_KEYCHAIN_V1 installed=1");
}
"""

INSTALL_OLD = "        NSBundle *hostBundle = NSUserDefaults.lcMainBundle;\n"
INSTALL_NEW = """        installSideStoreKeychainLocalHooks();
        NSBundle *hostBundle = NSUserDefaults.lcMainBundle;
"""


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise ValueError(f"Could not find unique {label} anchor (found {count})")
    return text.replace(old, new, 1)


def patch_repository(target_dir: Path) -> bool:
    hooks_path = target_dir / HOOKS_REL
    if not hooks_path.is_file():
        raise FileNotFoundError(f"Missing SideStoreHooks.m at {hooks_path}")

    text = hooks_path.read_text(encoding="utf-8")
    if MARKER in text:
        if "installSideStoreKeychainLocalHooks();" not in text or "ss_SecItemAdd" not in text:
            raise ValueError("Previous SideStore local Keychain patch is partial")
        return False

    text = replace_once(text, IMPORT_OLD, IMPORT_NEW, "UserNotifications import in SideStoreHooks.m")
    text = replace_once(text, INSTALL_OLD, INSTALL_NEW, "installSideStoreHooks body in SideStoreHooks.m")
    hooks_path.write_text(text, encoding="utf-8")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: patch_sidestore_keychain_local.py <path-to-LiveContainer>", file=sys.stderr)
        sys.exit(1)
    applied = patch_repository(Path(sys.argv[1]))
    print(f"Patch applied: {applied}")
