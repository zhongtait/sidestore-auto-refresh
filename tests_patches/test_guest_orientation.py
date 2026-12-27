"""Unit tests for guest dynamic orientation patch (scripts/patch_guest_orientation.py).

Verifies that the patch correctly hooks UIWindow, UIViewController, UIDevice,
UIWindowScene, and UIApplication, ensures idempotency, and validates fail-closed
behavior on drift.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "guest_orientation_patch", ROOT / "scripts/patch_guest_orientation.py"
)
patch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(patch)

FIXTURE_UIKIT_PRIVATE = """#import <UIKit/UIKit.h>

@interface UIWindow (private)
- (void)setAutorotates:(BOOL)autorotates forceUpdateInterfaceOrientation:(BOOL)force;
@end

@interface _LSOpenConfiguration : NSObject
@property (copy, nonatomic) NSDictionary *frontBoardOptions;
@end
"""

FIXTURE_GUEST_HOOKS = """@import UIKit;
#import "LCSharedUtils.h"
#import "UIKitPrivate.h"
#import "../LiveContainer/utils.h"
#import <LocalAuthentication/LocalAuthentication.h>
#import "Localization.h"

UIInterfaceOrientation LCOrientationLock = UIInterfaceOrientationUnknown;
NSMutableArray<NSString*>* LCSupportedUrlSchemes = nil;
BOOL launchURLProcessed = NO;

__attribute__((constructor))
static void UIKitGuestHooksInit() {
    if(!NSUserDefaults.lcGuestAppId) return;
    swizzle(UIApplication.class, @selector(_applicationOpenURLAction:payload:origin:), @selector(hook__applicationOpenURLAction:payload:origin:));
    swizzle(UIApplication.class, @selector(_connectUISceneFromFBSScene:transitionContext:), @selector(hook__connectUISceneFromFBSScene:transitionContext:));
    swizzle(UIApplication.class, @selector(openURL:options:completionHandler:), @selector(hook_openURL:options:completionHandler:));
    swizzle(UIApplication.class, @selector(canOpenURL:), @selector(hook_canOpenURL:));
    swizzle(UIApplication.class, @selector(setDelegate:), @selector(hook_setDelegate:));
    swizzle(UIScene.class, @selector(scene:didReceiveActions:fromTransitionContext:), @selector(hook_scene:didReceiveActions:fromTransitionContext:));
    swizzle(UIScene.class, @selector(openURL:options:completionHandler:), @selector(hook_openURL:options:completionHandler:));
    NSInteger LCOrientationLockDirection = [NSUserDefaults.guestAppInfo[@"LCOrientationLock"] integerValue];
    if(LCOrientationLockDirection != 0 && [UIDevice.currentDevice userInterfaceIdiom] == UIUserInterfaceIdiomPhone) {
        switch (LCOrientationLockDirection) {
            case 1:
                LCOrientationLock = UIInterfaceOrientationLandscapeRight;
                break;
            case 2:
                LCOrientationLock = UIInterfaceOrientationPortrait;
                break;
            default:
                break;
        }
        if(!NSUserDefaults.isLiveProcess && LCOrientationLock != UIInterfaceOrientationUnknown) {
            swizzle(FBSSceneParameters.class, @selector(initWithXPCDictionary:), @selector(hook_initWithXPCDictionary:));
            swizzle(UIViewController.class, @selector(__supportedInterfaceOrientations), @selector(hook___supportedInterfaceOrientations));
            swizzle(UIViewController.class, @selector(shouldAutorotateToInterfaceOrientation:), @selector(hook_shouldAutorotateToInterfaceOrientation:));
            swizzle(UIWindow.class, @selector(setAutorotates:forceUpdateInterfaceOrientation:), @selector(hook_setAutorotates:forceUpdateInterfaceOrientation:));
        }

    }
}

@implementation UIViewController(LiveContainerHook)

- (UIInterfaceOrientationMask)hook___supportedInterfaceOrientations {
    if(LCOrientationLock == UIInterfaceOrientationLandscapeRight) {
        return UIInterfaceOrientationMaskLandscape;
    } else {
        return UIInterfaceOrientationMaskPortrait;
    }

}

- (BOOL)hook_shouldAutorotateToInterfaceOrientation:(NSInteger)orientation {
    return YES;
}

@end

@implementation UIWindow(hook)
- (void)hook_setAutorotates:(BOOL)autorotates forceUpdateInterfaceOrientation:(BOOL)force {
    [self hook_setAutorotates:YES forceUpdateInterfaceOrientation:YES];
}

- (void)hook_makeKeyAndVisible {
    [self updateWindowScene];
    [self hook_makeKeyAndVisible];
}
- (void)hook_makeKeyWindow {
    [self updateWindowScene];
    [self hook_makeKeyWindow];
}
- (void)hook_resignKeyWindow {
    [self updateWindowScene];
    [self hook_resignKeyWindow];
}
- (void)hook_setHidden:(BOOL)hidden {
    [self updateWindowScene];
    [self hook_setHidden:hidden];
}
- (void)updateWindowScene {
    for(UIWindowScene *windowScene in UIApplication.sharedApplication.connectedScenes) {
        if(!self.windowScene && self.screen == windowScene.screen) {
            self.windowScene = windowScene;
            break;
        }
    }
}
@end
"""


class GuestOrientationPatchTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        (self.root / "LiveContainer").mkdir(parents=True, exist_ok=True)
        (self.root / "TweakLoader").mkdir(parents=True, exist_ok=True)

        self.uikit_private = self.root / "LiveContainer" / "UIKitPrivate.h"
        self.guest_hooks = self.root / "TweakLoader" / "UIKit+GuestHooks.m"

        self.uikit_private.write_text(FIXTURE_UIKIT_PRIVATE, encoding="utf-8")
        self.guest_hooks.write_text(FIXTURE_GUEST_HOOKS, encoding="utf-8")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_patch_clean_tree(self):
        patch.patch_all(self.root)

        # Check UIKitPrivate.h
        private_content = self.uikit_private.read_text(encoding="utf-8")
        self.assertIn("- (void)_forceUpdateInterfaceOrientationIncludingRetargeting:(BOOL)retarget;", private_content)

        # Check UIKit+GuestHooks.m
        hooks_content = self.guest_hooks.read_text(encoding="utf-8")
        self.assertIn(patch.MARKER, hooks_content)
        self.assertEqual(hooks_content.count(patch.MARKER), 3)

        # Check core functions and ensure duplicate static lock swizzles are removed
        self.assertIn("static void LCApplyDynamicOrientation(UIInterfaceOrientation orientation)", hooks_content)
        self.assertIn("safeSwizzle(UIWindowScene.class, @selector(requestGeometryUpdateWithPreferences:errorHandler:)", hooks_content)
        self.assertIn("addOrSwizzleMethod(UIDevice.class, @selector(setOrientation:)", hooks_content)
        self.assertIn("safeSwizzle(UIApplication.class, @selector(supportedInterfaceOrientationsForWindow:)", hooks_content)
        self.assertIn("LCWrapOwnSupportedOrientations(UIViewController.class);", hooks_content)
        self.assertNotIn("@selector(supportedInterfaceOrientations), @selector(hook_supportedInterfaceOrientations)", hooks_content)
        self.assertNotIn("addOrSwizzleMethod(UIViewController.class, @selector(supportedInterfaceOrientations)", hooks_content)
        self.assertIn("LCApplyDynamicOrientation(UIInterfaceOrientationLandscapeLeft);", hooks_content)
        self.assertIn("else if (hasLandscape && hasPortrait && LCDynamicOrientationActive)", hooks_content)
        self.assertIn("LCEnsureViewControllerOrientationSwizzled", hooks_content)
        self.assertIn("LCGuestSupportedOrientationsFromInfoPlist", hooks_content)
        self.assertIn("LCInstallWKWebViewOrientationBridge", hooks_content)
        self.assertIn("lcOrientationBridge", hooks_content)
        self.assertNotIn("LCHookSupportedOrientationsIMP", hooks_content)
        # Window scene hooks stay with upstream hook_setDelegate:; a second exchange would undo them.
        for selector in ("makeKeyAndVisible", "makeKeyWindow", "resignKeyWindow", "setHidden:"):
            self.assertNotIn(f"safeSwizzle(UIWindow.class, @selector({selector})", hooks_content)
        self.assertIn("if (!NSUserDefaults.isSideStore) {", hooks_content)
        self.assertIn("LCStyleGuestReturn(", hooks_content)
        self.assertIn("static void LCInstallDirectGuestReturnStyle(void)", hooks_content)
        self.assertIn("if (!NSUserDefaults.isLiveProcess) LCInstallDirectGuestReturnStyle();", hooks_content)
        self.assertIn("LCGuestReturnSurface(BOOL collapsed, BOOL left)", hooks_content)
        self.assertIn("UIImageSymbolConfiguration", hooks_content)
        self.assertIn("LCDelegateSupportedOrientations(self.delegate, self, window, &delegateMask)", hooks_content)
        self.assertIn("[self hook_setAutorotates:autorotates forceUpdateInterfaceOrientation:force];", hooks_content)
        self.assertIn("return NSUserDefaults.isLiveProcess ? UIInterfaceOrientationUnknown : LCOrientationLock;", hooks_content)
        self.assertIn("if (![scene isKindOfClass:UIWindowScene.class]) continue;", hooks_content)
        self.assertNotIn("swizzle(UIViewController.class, @selector(__supportedInterfaceOrientations)", hooks_content)
        self.assertIn("[self isKindOfClass:UIAlertController.class]", hooks_content)

        # Verify passes
        patch.verify(self.root)

    def test_idempotency(self):
        patch.patch_all(self.root)
        first_private = self.uikit_private.read_text(encoding="utf-8")
        first_hooks = self.guest_hooks.read_text(encoding="utf-8")

        # Second patch execution should not change files or duplicate symbols
        patch.patch_all(self.root)
        second_private = self.uikit_private.read_text(encoding="utf-8")
        second_hooks = self.guest_hooks.read_text(encoding="utf-8")

        self.assertEqual(first_private, second_private)
        self.assertEqual(first_hooks, second_hooks)
        self.assertEqual(second_hooks.count(patch.MARKER), 3)

    def test_verify_fails_on_missing_symbol(self):
        patch.patch_all(self.root)

        # Remove a required symbol and verify failure
        corrupted = self.guest_hooks.read_text(encoding="utf-8").replace("LCApplyDynamicOrientation", "CorruptedSymbol")
        self.guest_hooks.write_text(corrupted, encoding="utf-8")

        with self.assertRaises(SystemExit):
            patch.verify(self.root)

    def test_fails_on_drifted_anchor(self):
        # Corrupt anchor in guest hooks
        corrupted = FIXTURE_GUEST_HOOKS.replace("BOOL launchURLProcessed = NO;\n", "BOOL launchURLProcessed = YES;\n")
        self.guest_hooks.write_text(corrupted, encoding="utf-8")

        with self.assertRaises(SystemExit):
            patch.patch_all(self.root)

    def test_verify_rejects_double_window_exchange(self):
        patch.patch_all(self.root)
        doubled = self.guest_hooks.read_text(encoding="utf-8").replace(
            "    if (!NSUserDefaults.isSideStore) {\n",
            "    if (!NSUserDefaults.isSideStore) {\n"
            "        swizzle(UIWindow.class, @selector(makeKeyAndVisible), @selector(hook_makeKeyAndVisible));\n"
            "        swizzle(UIWindow.class, @selector(makeKeyAndVisible), @selector(hook_makeKeyAndVisible));\n", 1)
        self.guest_hooks.write_text(doubled, encoding="utf-8")
        with self.assertRaises(SystemExit):
            patch.verify(self.root)

    def test_cli_invocation(self):
        script_path = ROOT / "scripts" / "patch_guest_orientation.py"
        result = subprocess.run([sys.executable, str(script_path), str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, f"CLI invocation failed: {result.stderr}")
        self.assertIn("Successfully applied dynamic orientation engine patch", result.stdout)


WRAPPER_HARNESS = r"""
#import <Foundation/Foundation.h>
#import <objc/runtime.h>

typedef NSUInteger UIInterfaceOrientationMask;
static BOOL LCTestForced = NO;
static BOOL LCForcedOrientationMask(UIInterfaceOrientationMask *mask) {
    if (!LCTestForced) return NO;
    *mask = 24;
    return YES;
}

@interface UIViewController : NSObject
- (UIInterfaceOrientationMask)supportedInterfaceOrientations;
@end
@implementation UIViewController
- (UIInterfaceOrientationMask)supportedInterfaceOrientations { return 2; }
@end

static int depth = 0, maxDepth = 0;
@interface Base : UIViewController
@end
@implementation Base
- (UIInterfaceOrientationMask)supportedInterfaceOrientations {
    if (++depth > maxDepth) maxDepth = depth;
    if (depth > 50) { depth--; return 0; }
    UIInterfaceOrientationMask mask = [super supportedInterfaceOrientations] | 4;
    depth--;
    return mask;
}
@end
@interface Sub : Base
@end
@implementation Sub
- (UIInterfaceOrientationMask)supportedInterfaceOrientations { return [super supportedInterfaceOrientations] | 8; }
@end
@interface Leaf : Sub
@end
@implementation Leaf
@end

static int delegateCalls = 0;
@interface App : NSObject
@property (strong) id delegate;
- (UIInterfaceOrientationMask)supportedInterfaceOrientationsForWindow:(id)window;
@end
@interface Delegate : NSObject
- (UIInterfaceOrientationMask)application:(App *)application supportedInterfaceOrientationsForWindow:(id)window;
@end

__WRAPPER__

@implementation App
// Shaped like hook_supportedInterfaceOrientationsForWindow:.
- (UIInterfaceOrientationMask)supportedInterfaceOrientationsForWindow:(id)window {
    UIInterfaceOrientationMask mask = 0;
    if (LCDelegateSupportedOrientations(self.delegate, self, window, &mask)) return mask;
    return 2;
}
@end
@implementation Delegate
// Asks the application for its default, as a guest's delegate may.
- (UIInterfaceOrientationMask)application:(App *)application supportedInterfaceOrientationsForWindow:(id)window {
    if (++delegateCalls > 50) return 0;
    return [application supportedInterfaceOrientationsForWindow:window] | 16;
}
@end

int main(void) {
    @autoreleasepool {
        LCWrapOwnSupportedOrientations(UIViewController.class);
        Leaf *leaf = [Leaf new];
        LCEnsureViewControllerOrientationSwizzled((UIViewController *)leaf);
        LCEnsureViewControllerOrientationSwizzled((UIViewController *)leaf);
        UIInterfaceOrientationMask normal = [leaf supportedInterfaceOrientations];
        LCTestForced = YES;
        UIInterfaceOrientationMask forcedLeaf = [leaf supportedInterfaceOrientations];
        UIInterfaceOrientationMask forcedBase = [[UIViewController new] supportedInterfaceOrientations];
        printf("%lu %lu %lu %d\n", (unsigned long)normal, (unsigned long)forcedLeaf,
               (unsigned long)forcedBase, maxDepth);
        App *app = [App new];
        app.delegate = [Delegate new];
        UIInterfaceOrientationMask viaDelegate = [app supportedInterfaceOrientationsForWindow:nil];
        UIInterfaceOrientationMask withoutDelegate = [[App new] supportedInterfaceOrientationsForWindow:nil];
        printf("%lu %d %lu\n", (unsigned long)viaDelegate, delegateCalls, (unsigned long)withoutDelegate);
    }
    return 0;
}
"""


class OrientationWrapperBehaviorTests(unittest.TestCase):
    """Compile the shipped wrapper against stand-in classes (no UIKit needed)."""

    def test_overrides_calling_super_do_not_recurse(self):
        clang = shutil.which("clang")
        if not clang:
            self.skipTest("clang is required for the orientation wrapper harness")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "harness.m"
            binary = Path(tmp) / "harness"
            source.write_text(WRAPPER_HARNESS.replace("__WRAPPER__", patch.ORIENTATION_WRAPPER), encoding="utf-8")
            built = subprocess.run([clang, "-fobjc-arc", "-Wall", "-Werror", "-framework", "Foundation",
                                    str(source), "-o", str(binary)], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            output = subprocess.run([str(binary)], capture_output=True, text=True, check=True).stdout.split()
        normal, forced_leaf, forced_base, max_depth, via_delegate, delegate_calls, without_delegate = (
            int(value) for value in output)
        self.assertEqual(normal, 2 | 4 | 8)
        self.assertEqual(max_depth, 1, "an override calling super re-entered itself")
        self.assertEqual(forced_leaf, 24)
        self.assertEqual(forced_base, 24)
        # A delegate that asks the application for its default is asked once and gets the default.
        self.assertEqual(via_delegate, 2 | 16)
        self.assertEqual(delegate_calls, 1, "the delegate and the application hook called each other")
        self.assertEqual(without_delegate, 2)


if __name__ == "__main__":
    unittest.main()
