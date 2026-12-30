#!/usr/bin/env python3
"""Patch LiveContainer with dynamic orientation engine for guest apps.

Provides dynamic rotation support for video players (e.g. SenPlayer) and apps
when the user taps rotate/fullscreen buttons, even when iOS Control Center
'Portrait Orientation Lock' is active, without permanently locking LiveContainer
to landscape.

The hooks are passive unless an orientation lock or a dynamic orientation is
engaged: rotation requests, the app delegate's orientation mask and windows that
opt out of autorotation are passed through unchanged. Each class's own
``supportedInterfaceOrientations`` is wrapped with that class's original IMP, so an
override that calls ``super`` cannot recurse. Window scene hooks stay owned by
upstream's ``hook_setDelegate:`` and are not swizzled a second time. The embedded
SideStore process is not hooked, and the static orientation lock is honored only
outside LiveProcess, as upstream does.
"""
from __future__ import annotations

from pathlib import Path
import sys

MARKER = "LC_GUEST_ORIENTATION_DYNAMIC_V1"

UIKIT_PRIVATE_REL = Path("LiveContainer/UIKitPrivate.h")
GUEST_HOOKS_REL = Path("TweakLoader/UIKit+GuestHooks.m")
UI = Path(__file__).with_name("ui")

UIKIT_PRIVATE_OLD = """@interface UIWindow (private)
- (void)setAutorotates:(BOOL)autorotates forceUpdateInterfaceOrientation:(BOOL)force;
@end"""

UIKIT_PRIVATE_NEW = """@interface UIWindow (private)
- (void)setAutorotates:(BOOL)autorotates forceUpdateInterfaceOrientation:(BOOL)force;
- (void)_forceUpdateInterfaceOrientationIncludingRetargeting:(BOOL)retarget;
@end"""

# Pure Objective-C runtime part of the engine. The unit tests compile it on its own
# against stand-in classes to prove that overrides calling super, and a delegate that
# asks the application for its default, cannot recurse.
ORIENTATION_WRAPPER = """// Each class that defines its own supportedInterfaceOrientations is wrapped with
// that class's original IMP. A super call therefore reaches the superclass's own
// wrapper and original, never this class again, so an override cannot recurse.
static void LCWrapOwnSupportedOrientations(Class cls) {
    if (!cls) return;
    static NSMutableSet<NSValue *> *wrappedClasses = nil;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        wrappedClasses = [NSMutableSet new];
    });
    NSValue *key = [NSValue valueWithPointer:(__bridge const void *)cls];
    @synchronized (wrappedClasses) {
        if ([wrappedClasses containsObject:key]) return;
        [wrappedClasses addObject:key];
    }
    SEL selector = @selector(supportedInterfaceOrientations);
    unsigned int count = 0;
    Method *methods = class_copyMethodList(cls, &count);
    Method ownMethod = NULL;
    for (unsigned int i = 0; i < count; i++) {
        if (method_getName(methods[i]) == selector) {
            ownMethod = methods[i];
            break;
        }
    }
    free(methods);
    if (!ownMethod) return;
    UIInterfaceOrientationMask (*original)(id, SEL) =
        (UIInterfaceOrientationMask (*)(id, SEL))method_getImplementation(ownMethod);
    IMP wrapper = imp_implementationWithBlock(^UIInterfaceOrientationMask(id receiver) {
        UIInterfaceOrientationMask forced = 0;
        if (LCForcedOrientationMask(&forced)) return forced;
        return original(receiver, selector);
    });
    method_setImplementation(ownMethod, wrapper);
}

// Subclasses may inherit an override from an app base class, so every class up to
// UIViewController (wrapped at startup) is checked.
static void LCEnsureViewControllerOrientationSwizzled(UIViewController *vc) {
    if (!vc) return;
    for (Class cls = [vc class]; cls && cls != UIViewController.class; cls = class_getSuperclass(cls)) {
        LCWrapOwnSupportedOrientations(cls);
    }
}

// The guest's delegate decides the application's orientations. A delegate may ask the
// application for its default from inside that method, so it is never asked again while
// it is answering; the caller then falls back to the guest's Info.plist.
static BOOL LCDelegateSupportedOrientations(id delegate, id application, id window, UIInterfaceOrientationMask *mask) {
    static BOOL asking = NO;
    if (asking || ![delegate respondsToSelector:@selector(application:supportedInterfaceOrientationsForWindow:)]) {
        return NO;
    }
    asking = YES;
    @try {
        *mask = [delegate application:application supportedInterfaceOrientationsForWindow:window];
    } @finally {
        asking = NO;
    }
    return YES;
}
"""

ORIENTATION_HELPERS = """// LC_GUEST_ORIENTATION_DYNAMIC_V1: dynamic orientation engine
static inline void safeSwizzle(Class class, SEL originalAction, SEL swizzledAction) {
    Method origMethod = class_getInstanceMethod(class, originalAction);
    Method swizzMethod = class_getInstanceMethod(class, swizzledAction);
    if (!origMethod || !swizzMethod) return;
    BOOL didAddMethod = class_addMethod(class,
                                        originalAction,
                                        method_getImplementation(swizzMethod),
                                        method_getTypeEncoding(swizzMethod));
    if (didAddMethod) {
        class_replaceMethod(class,
                            swizzledAction,
                            method_getImplementation(origMethod),
                            method_getTypeEncoding(origMethod));
    } else {
        method_exchangeImplementations(origMethod, swizzMethod);
    }
}

static inline void addOrSwizzleMethod(Class cls, SEL origSel, SEL swizzSel) {
    Method swizzMethod = class_getInstanceMethod(cls, swizzSel);
    if (!swizzMethod) return;
    Method origMethod = class_getInstanceMethod(cls, origSel);
    if (!origMethod) {
        class_addMethod(cls, origSel, method_getImplementation(swizzMethod), method_getTypeEncoding(swizzMethod));
    } else {
        safeSwizzle(cls, origSel, swizzSel);
    }
}

static UIInterfaceOrientation LCDynamicOrientation = UIInterfaceOrientationUnknown;
static BOOL LCDynamicOrientationActive = NO;

// Upstream installs the static lock only outside LiveProcess; keep that scope.
static UIInterfaceOrientation LCStaticOrientationLock(void) {
    return NSUserDefaults.isLiveProcess ? UIInterfaceOrientationUnknown : LCOrientationLock;
}

static BOOL LCForcedOrientationMask(UIInterfaceOrientationMask *mask) {
    UIInterfaceOrientation lock = LCStaticOrientationLock();
    if (lock == UIInterfaceOrientationLandscapeRight) {
        *mask = UIInterfaceOrientationMaskLandscape;
        return YES;
    }
    if (lock == UIInterfaceOrientationPortrait) {
        *mask = UIInterfaceOrientationMaskPortrait;
        return YES;
    }
    if (LCDynamicOrientationActive) {
        if (UIInterfaceOrientationIsLandscape(LCDynamicOrientation)) {
            *mask = UIInterfaceOrientationMaskLandscape;
            return YES;
        }
        if (UIInterfaceOrientationIsPortrait(LCDynamicOrientation)) {
            *mask = UIInterfaceOrientationMaskPortrait;
            return YES;
        }
    }
    return NO;
}

static BOOL LCOrientationEngaged(void) {
    return LCStaticOrientationLock() != UIInterfaceOrientationUnknown || LCDynamicOrientationActive;
}

static UIInterfaceOrientationMask LCGuestSupportedOrientationsFromInfoPlist(void) {
    NSDictionary *info = NSBundle.mainBundle.infoDictionary;
    NSArray<NSString *> *orientations = nil;
    if (UIDevice.currentDevice.userInterfaceIdiom == UIUserInterfaceIdiomPad) {
        orientations = info[@"UISupportedInterfaceOrientations~ipad"];
    }
    if (![orientations isKindOfClass:NSArray.class] || orientations.count == 0) {
        orientations = info[@"UISupportedInterfaceOrientations"];
    }
    if (![orientations isKindOfClass:NSArray.class] || orientations.count == 0) {
        return 0;
    }
    UIInterfaceOrientationMask mask = 0;
    for (id item in orientations) {
        if (![item isKindOfClass:NSString.class]) continue;
        if ([item isEqualToString:@"UIInterfaceOrientationPortrait"]) {
            mask |= UIInterfaceOrientationMaskPortrait;
        } else if ([item isEqualToString:@"UIInterfaceOrientationPortraitUpsideDown"]) {
            mask |= UIInterfaceOrientationMaskPortraitUpsideDown;
        } else if ([item isEqualToString:@"UIInterfaceOrientationLandscapeLeft"]) {
            mask |= UIInterfaceOrientationMaskLandscapeLeft;
        } else if ([item isEqualToString:@"UIInterfaceOrientationLandscapeRight"]) {
            mask |= UIInterfaceOrientationMaskLandscapeRight;
        }
    }
    return mask;
}

""" + ORIENTATION_WRAPPER + """
static void LCApplyDynamicOrientation(UIInterfaceOrientation orientation) {
    if (orientation == UIInterfaceOrientationUnknown) {
        LCDynamicOrientation = UIInterfaceOrientationUnknown;
        LCDynamicOrientationActive = NO;
    } else {
        LCDynamicOrientation = orientation;
        LCDynamicOrientationActive = YES;
    }

    void (^applyBlock)(void) = ^{
        [[NSNotificationCenter defaultCenter] postNotificationName:UIDeviceOrientationDidChangeNotification
                                                            object:UIDevice.currentDevice];

        for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
            if (![scene isKindOfClass:UIWindowScene.class]) continue;
            UIWindowScene *windowScene = (UIWindowScene *)scene;

            for (UIWindow *window in windowScene.windows) {
                if (window.isHidden) continue;
                UIViewController *rootVC = window.rootViewController;
                LCEnsureViewControllerOrientationSwizzled(rootVC);
                LCEnsureViewControllerOrientationSwizzled(rootVC.presentedViewController);
                if ([rootVC respondsToSelector:@selector(setNeedsUpdateOfSupportedInterfaceOrientations)]) {
                    [rootVC setNeedsUpdateOfSupportedInterfaceOrientations];
                }

                if ([window respondsToSelector:@selector(setAutorotates:forceUpdateInterfaceOrientation:)]) {
                    [window setAutorotates:YES forceUpdateInterfaceOrientation:YES];
                }
                if ([window respondsToSelector:@selector(_forceUpdateInterfaceOrientationIncludingRetargeting:)]) {
                    [window _forceUpdateInterfaceOrientationIncludingRetargeting:YES];
                }
            }
        }

        [UIViewController attemptRotationToDeviceOrientation];
    };

    if ([NSThread isMainThread]) {
        applyBlock();
    } else {
        dispatch_async(dispatch_get_main_queue(), applyBlock);
    }
}

@interface LCOrientationScriptHandler : NSObject
@end

@implementation LCOrientationScriptHandler
- (void)userContentController:(id)userContentController didReceiveScriptMessage:(id)message {
    id body = nil;
    @try {
        body = [message valueForKey:@"body"];
    } @catch (NSException *e) {
        return;
    }
    if (![body isKindOfClass:NSString.class]) return;
    NSString *mode = [(NSString *)body lowercaseString];
    if ([mode containsString:@"landscape-secondary"]) {
        LCApplyDynamicOrientation(UIInterfaceOrientationLandscapeLeft);
    } else if ([mode containsString:@"landscape"]) {
        LCApplyDynamicOrientation(UIInterfaceOrientationLandscapeRight);
    } else if ([mode containsString:@"portrait-secondary"]) {
        LCApplyDynamicOrientation(UIInterfaceOrientationPortraitUpsideDown);
    } else if ([mode containsString:@"portrait"]) {
        LCApplyDynamicOrientation(UIInterfaceOrientationPortrait);
    } else if ([mode isEqualToString:@"unlock"]) {
        LCApplyDynamicOrientation(UIInterfaceOrientationUnknown);
    }
}
@end

@interface NSObject (LCWKWebViewBridgeStub)
- (instancetype)initWithSource:(NSString *)source injectionTime:(NSInteger)injectionTime forMainFrameOnly:(BOOL)forMainFrameOnly;
- (void)addScriptMessageHandler:(id)scriptMessageHandler name:(NSString *)name;
- (void)addUserScript:(id)userScript;
@end

static void LCInstallWKWebViewOrientationBridge(id ucc) {
    if (!ucc) return;
    static const char kLCWKBridgeInstalledKey = 0;
    if (objc_getAssociatedObject(ucc, &kLCWKBridgeInstalledKey)) return;
    objc_setAssociatedObject(ucc, &kLCWKBridgeInstalledKey, @YES, OBJC_ASSOCIATION_RETAIN_NONATOMIC);

    Class wkUserScriptClass = NSClassFromString(@"WKUserScript");
    if (!wkUserScriptClass) return;

    static LCOrientationScriptHandler *handler = nil;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        handler = [LCOrientationScriptHandler new];
    });

    if ([ucc respondsToSelector:@selector(addScriptMessageHandler:name:)]) {
        [ucc addScriptMessageHandler:handler name:@"lcOrientationBridge"];
    }

    NSString *jsSource =
        @"(function(){"
        "if(window.__lcOrientationPolyfilled)return;"
        "window.__lcOrientationPolyfilled=true;"
        "var h=window.webkit&&window.webkit.messageHandlers&&window.webkit.messageHandlers.lcOrientationBridge;"
        "if(!h)return;"
        "var apply=function(m){try{h.postMessage(m);return Promise.resolve();}catch(e){return Promise.reject(e);}};"
        "var lockFn=function(o){return apply(String(o||'landscape'));};"
        "var unlockFn=function(){return apply('unlock');};"
        "try{if(window.ScreenOrientation&&window.ScreenOrientation.prototype){"
        "Object.defineProperty(window.ScreenOrientation.prototype,'lock',{value:lockFn,configurable:true,writable:true});"
        "Object.defineProperty(window.ScreenOrientation.prototype,'unlock',{value:unlockFn,configurable:true,writable:true});"
        "}}catch(e){}"
        "try{if(window.screen&&window.screen.orientation){"
        "Object.defineProperty(window.screen.orientation,'lock',{value:lockFn,configurable:true,writable:true});"
        "Object.defineProperty(window.screen.orientation,'unlock',{value:unlockFn,configurable:true,writable:true});"
        "}}catch(e){}"
        "try{if(window.screen&&!window.screen.orientation){"
        "Object.defineProperty(window.screen,'orientation',{value:{type:'portrait-primary',angle:0,lock:lockFn,unlock:unlockFn},configurable:true});"
        "}}catch(e){}"
        "})();";

    if ([ucc respondsToSelector:@selector(addUserScript:)]) {
        id script = [[wkUserScriptClass alloc] initWithSource:jsSource injectionTime:0 forMainFrameOnly:YES];
        if (script) {
            [ucc addUserScript:script];
        }
    }
}
"""

INIT_HOOKS_OLD = """    swizzle(UIScene.class, @selector(openURL:options:completionHandler:), @selector(hook_openURL:options:completionHandler:));
    NSInteger LCOrientationLockDirection = [NSUserDefaults.guestAppInfo[@"LCOrientationLock"] integerValue];"""

INIT_HOOKS_NEW = """    swizzle(UIScene.class, @selector(openURL:options:completionHandler:), @selector(hook_openURL:options:completionHandler:));

    // LC_GUEST_ORIENTATION_DYNAMIC_V1: controller, device, scene & application hooks. The
    // embedded SideStore service has no UI, and window scene hooks stay with
    // hook_setDelegate: so they are never exchanged twice.
    if (!NSUserDefaults.isSideStore) {
        if (!NSUserDefaults.isLiveProcess) LCInstallDirectGuestReturnStyle();
        safeSwizzle(UIWindow.class, @selector(setAutorotates:forceUpdateInterfaceOrientation:), @selector(hook_setAutorotates:forceUpdateInterfaceOrientation:));

        LCWrapOwnSupportedOrientations(UIViewController.class);
        safeSwizzle(UIViewController.class, @selector(__supportedInterfaceOrientations), @selector(hook___supportedInterfaceOrientations));
        safeSwizzle(UIViewController.class, @selector(shouldAutorotate), @selector(hook_shouldAutorotate));
        safeSwizzle(UIViewController.class, @selector(preferredInterfaceOrientationForPresentation), @selector(hook_preferredInterfaceOrientationForPresentation));
        safeSwizzle(UIViewController.class, @selector(shouldAutorotateToInterfaceOrientation:), @selector(hook_shouldAutorotateToInterfaceOrientation:));
        safeSwizzle(UIViewController.class, @selector(viewDidAppear:), @selector(hook_viewDidAppear:));
        safeSwizzle(UIViewController.class, @selector(viewWillDisappear:), @selector(hook_viewWillDisappear:));

        safeSwizzle(UIDevice.class, @selector(orientation), @selector(hook_orientation));
        safeSwizzle(UIDevice.class, @selector(setValue:forKey:), @selector(hook_setValue:forKey:));
        addOrSwizzleMethod(UIDevice.class, @selector(setOrientation:animated:), @selector(hook_setOrientation:animated:));
        addOrSwizzleMethod(UIDevice.class, @selector(setOrientation:), @selector(hook_setOrientation:));

        if (@available(iOS 16.0, *)) {
            safeSwizzle(UIWindowScene.class, @selector(requestGeometryUpdateWithPreferences:errorHandler:), @selector(hook_requestGeometryUpdateWithPreferences:errorHandler:));
        }
        safeSwizzle(UIWindowScene.class, @selector(interfaceOrientation), @selector(hook_interfaceOrientation));
        safeSwizzle(UIApplication.class, @selector(statusBarOrientation), @selector(hook_statusBarOrientation));
        safeSwizzle(UIApplication.class, @selector(supportedInterfaceOrientationsForWindow:), @selector(hook_supportedInterfaceOrientationsForWindow:));

        Class wkWebViewClass = NSClassFromString(@"WKWebView");
        if (wkWebViewClass) {
            safeSwizzle(wkWebViewClass, @selector(initWithFrame:configuration:), @selector(hook_wkInitWithFrame:configuration:));
        }
    }

    NSInteger LCOrientationLockDirection = [NSUserDefaults.guestAppInfo[@"LCOrientationLock"] integerValue];"""

STATIC_LOCK_DUPLICATE_SWIZZLES_OLD = """            swizzle(FBSSceneParameters.class, @selector(initWithXPCDictionary:), @selector(hook_initWithXPCDictionary:));
            swizzle(UIViewController.class, @selector(__supportedInterfaceOrientations), @selector(hook___supportedInterfaceOrientations));
            swizzle(UIViewController.class, @selector(shouldAutorotateToInterfaceOrientation:), @selector(hook_shouldAutorotateToInterfaceOrientation:));
            swizzle(UIWindow.class, @selector(setAutorotates:forceUpdateInterfaceOrientation:), @selector(hook_setAutorotates:forceUpdateInterfaceOrientation:));"""

STATIC_LOCK_DUPLICATE_SWIZZLES_NEW = """            swizzle(FBSSceneParameters.class, @selector(initWithXPCDictionary:), @selector(hook_initWithXPCDictionary:));"""

LEGACY_IMPLEMENTATIONS_OLD = """@implementation UIViewController(LiveContainerHook)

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
@end"""

DYNAMIC_IMPLEMENTATIONS_NEW = """// LC_GUEST_ORIENTATION_DYNAMIC_V1: implementation hooks
@implementation UIViewController (LiveContainerOrientationHook)
- (UIInterfaceOrientationMask)hook___supportedInterfaceOrientations {
    UIInterfaceOrientationMask forced = 0;
    if (LCForcedOrientationMask(&forced)) return forced;
    return [self hook___supportedInterfaceOrientations];
}

- (BOOL)hook_shouldAutorotate {
    if (LCOrientationEngaged()) return YES;
    return [self hook_shouldAutorotate];
}

- (UIInterfaceOrientation)hook_preferredInterfaceOrientationForPresentation {
    UIInterfaceOrientation lock = LCStaticOrientationLock();
    if (lock != UIInterfaceOrientationUnknown) return lock;
    if (LCDynamicOrientationActive && LCDynamicOrientation != UIInterfaceOrientationUnknown) {
        return LCDynamicOrientation;
    }
    return [self hook_preferredInterfaceOrientationForPresentation];
}

- (BOOL)hook_shouldAutorotateToInterfaceOrientation:(NSInteger)orientation {
    if (LCOrientationEngaged()) return YES;
    return [self hook_shouldAutorotateToInterfaceOrientation:orientation];
}

- (void)hook_viewDidAppear:(BOOL)animated {
    LCEnsureViewControllerOrientationSwizzled(self);
    [self hook_viewDidAppear:animated];
    if (LCDynamicOrientationActive) {
        if ([self respondsToSelector:@selector(setNeedsUpdateOfSupportedInterfaceOrientations)]) {
            [self setNeedsUpdateOfSupportedInterfaceOrientations];
        }
    }
}

- (void)hook_viewWillDisappear:(BOOL)animated {
    [self hook_viewWillDisappear:animated];
    if (!LCDynamicOrientationActive || [self isKindOfClass:UIAlertController.class]) {
        return;
    }
    BOOL isPoppedFromNav = self.isMovingFromParentViewController &&
        [self.parentViewController isKindOfClass:UINavigationController.class];
    BOOL isFullScreenModalDismissed = self.isBeingDismissed &&
        (self.modalPresentationStyle == UIModalPresentationFullScreen ||
         self.modalPresentationStyle == UIModalPresentationCustom);
    if (isPoppedFromNav || isFullScreenModalDismissed) {
        LCApplyDynamicOrientation(UIInterfaceOrientationUnknown);
    }
}
@end

@implementation UIDevice (LiveContainerOrientationHook)
- (UIDeviceOrientation)hook_orientation {
    UIInterfaceOrientation lock = LCStaticOrientationLock();
    if (lock == UIInterfaceOrientationLandscapeRight) {
        return UIDeviceOrientationLandscapeLeft;
    } else if (lock == UIInterfaceOrientationPortrait) {
        return UIDeviceOrientationPortrait;
    }
    if (LCDynamicOrientationActive) {
        if (LCDynamicOrientation == UIInterfaceOrientationLandscapeRight) {
            return UIDeviceOrientationLandscapeLeft;
        } else if (LCDynamicOrientation == UIInterfaceOrientationLandscapeLeft) {
            return UIDeviceOrientationLandscapeRight;
        } else if (LCDynamicOrientation == UIInterfaceOrientationPortrait) {
            return UIDeviceOrientationPortrait;
        } else if (LCDynamicOrientation == UIInterfaceOrientationPortraitUpsideDown) {
            return UIDeviceOrientationPortraitUpsideDown;
        }
    }
    return [self hook_orientation];
}

- (void)hook_setValue:(id)value forKey:(NSString *)key {
    if ([key isEqualToString:@"orientation"]) {
        UIInterfaceOrientation orientation = (UIInterfaceOrientation)[value integerValue];
        switch (orientation) {
            case UIInterfaceOrientationUnknown:
                LCApplyDynamicOrientation(UIInterfaceOrientationUnknown);
                return;
            case UIInterfaceOrientationPortrait:
            case UIInterfaceOrientationPortraitUpsideDown:
            case UIInterfaceOrientationLandscapeLeft:
            case UIInterfaceOrientationLandscapeRight:
                LCApplyDynamicOrientation(orientation);
                return;
            default:
                break;
        }
    }
    [self hook_setValue:value forKey:key];
}

- (void)hook_setOrientation:(UIInterfaceOrientation)orientation animated:(BOOL)animated {
    LCApplyDynamicOrientation(orientation);
}

- (void)hook_setOrientation:(UIInterfaceOrientation)orientation {
    LCApplyDynamicOrientation(orientation);
}
@end

@implementation UIWindowScene (LiveContainerGeometryHook)
- (void)hook_requestGeometryUpdateWithPreferences:(id)preferences errorHandler:(void (^)(NSError *error))errorHandler {
    UIInterfaceOrientationMask targetMask = 0;
    @try {
        id val = [preferences valueForKey:@"interfaceOrientations"];
        if (val) {
            targetMask = (UIInterfaceOrientationMask)[val unsignedIntegerValue];
        }
    } @catch (NSException *e) {
    }

    BOOL hasLandscape = (targetMask & UIInterfaceOrientationMaskLandscape) != 0;
    BOOL hasPortrait = (targetMask & (UIInterfaceOrientationMaskPortrait | UIInterfaceOrientationMaskPortraitUpsideDown)) != 0;

    if (hasLandscape && !hasPortrait) {
        if ((targetMask & UIInterfaceOrientationMaskLandscape) == UIInterfaceOrientationMaskLandscapeLeft) {
            LCApplyDynamicOrientation(UIInterfaceOrientationLandscapeLeft);
        } else {
            LCApplyDynamicOrientation(UIInterfaceOrientationLandscapeRight);
        }
    } else if (hasPortrait && !hasLandscape) {
        if ((targetMask & (UIInterfaceOrientationMaskPortrait | UIInterfaceOrientationMaskPortraitUpsideDown)) == UIInterfaceOrientationMaskPortraitUpsideDown) {
            LCApplyDynamicOrientation(UIInterfaceOrientationPortraitUpsideDown);
        } else {
            LCApplyDynamicOrientation(UIInterfaceOrientationPortrait);
        }
    } else if (hasLandscape && hasPortrait && LCDynamicOrientationActive) {
        LCApplyDynamicOrientation(UIInterfaceOrientationUnknown);
    }

    void (^wrappedErrorHandler)(NSError *) = ^(NSError *error) {
        if (error) {
            NSLog(@"[LC] System requestGeometryUpdate: %@ (handled dynamically by LiveContainer)", error.localizedDescription);
        }
        if (errorHandler) {
            errorHandler(error);
        }
    };
    [self hook_requestGeometryUpdateWithPreferences:preferences errorHandler:wrappedErrorHandler];
}

- (UIInterfaceOrientation)hook_interfaceOrientation {
    UIInterfaceOrientation lock = LCStaticOrientationLock();
    if (lock != UIInterfaceOrientationUnknown) {
        return lock;
    }
    if (LCDynamicOrientationActive && LCDynamicOrientation != UIInterfaceOrientationUnknown) {
        return LCDynamicOrientation;
    }
    return [self hook_interfaceOrientation];
}
@end

@implementation UIApplication (LiveContainerOrientationHook)
- (UIInterfaceOrientation)hook_statusBarOrientation {
    UIInterfaceOrientation lock = LCStaticOrientationLock();
    if (lock != UIInterfaceOrientationUnknown) {
        return lock;
    }
    if (LCDynamicOrientationActive && LCDynamicOrientation != UIInterfaceOrientationUnknown) {
        return LCDynamicOrientation;
    }
    return [self hook_statusBarOrientation];
}

- (UIInterfaceOrientationMask)hook_supportedInterfaceOrientationsForWindow:(UIWindow *)window {
    UIInterfaceOrientationMask forced = 0;
    if (LCForcedOrientationMask(&forced)) return forced;
    UIInterfaceOrientationMask delegateMask = 0;
    if (LCDelegateSupportedOrientations(self.delegate, self, window, &delegateMask)) return delegateMask;
    UIInterfaceOrientationMask guestMask = LCGuestSupportedOrientationsFromInfoPlist();
    if (guestMask != 0) {
        return guestMask;
    }
    return [self hook_supportedInterfaceOrientationsForWindow:window];
}
@end

@implementation UIView (LiveContainerWKWebViewHook)
- (instancetype)hook_wkInitWithFrame:(CGRect)frame configuration:(id)configuration {
    id ucc = nil;
    @try {
        ucc = [configuration valueForKey:@"userContentController"];
    } @catch (NSException *e) {
    }
    if (ucc) {
        LCInstallWKWebViewOrientationBridge(ucc);
    }
    return [self hook_wkInitWithFrame:frame configuration:configuration];
}
@end

@implementation UIWindow (LiveContainerWindowHook)
- (void)hook_setAutorotates:(BOOL)autorotates forceUpdateInterfaceOrientation:(BOOL)force {
    // Only an engaged lock or dynamic orientation overrides the caller's choice.
    if (LCOrientationEngaged()) {
        [self hook_setAutorotates:YES forceUpdateInterfaceOrientation:YES];
    } else {
        [self hook_setAutorotates:autorotates forceUpdateInterfaceOrientation:force];
    }
}

// Upstream's window scene fix; installed only by hook_setDelegate: for apps
// without a scene delegate.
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
    for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
        if (![scene isKindOfClass:UIWindowScene.class]) continue;
        UIWindowScene *windowScene = (UIWindowScene *)scene;
        if (!self.windowScene && self.screen == windowScene.screen) {
            self.windowScene = windowScene;
            break;
        }
    }
}
@end"""


def die(message: str) -> None:
    raise SystemExit(f"patch_guest_orientation: {message}")


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        die(f"{label}: expected one anchor, found {count}")
    return text.replace(old, new, 1)


def patch_uikit_private(live_root: Path) -> None:
    path = live_root / UIKIT_PRIVATE_REL
    if not path.is_file():
        die(f"UIKitPrivate.h not found at {path}")
    text = path.read_text(encoding="utf-8")
    if "- (void)_forceUpdateInterfaceOrientationIncludingRetargeting:(BOOL)retarget;" in text:
        return
    text = replace_once(text, UIKIT_PRIVATE_OLD, UIKIT_PRIVATE_NEW, "UIKitPrivate UIWindow _forceUpdateInterfaceOrientation")
    path.write_text(text, encoding="utf-8")


def patch_uikit_guest_hooks(live_root: Path) -> None:
    path = live_root / GUEST_HOOKS_REL
    if not path.is_file():
        die(f"UIKit+GuestHooks.m not found at {path}")
    text = path.read_text(encoding="utf-8")
    if MARKER in text:
        # Idempotency check: verify all markers are present
        if text.count(MARKER) != 3:
            die("previous dynamic orientation patch is partial or duplicated")
        return

    # 1. Insert helper methods & dynamic orientation engine near top
    anchor_top = "BOOL launchURLProcessed = NO;\n"
    if anchor_top not in text:
        die("top state anchor not found in UIKit+GuestHooks.m")
    style = (UI / "GuestReturnStyle.m").read_text(encoding="utf-8")
    direct = (UI / "DirectGuestReturn.m").read_text(encoding="utf-8")
    helpers = "\n".join((anchor_top, style, direct, ORIENTATION_HELPERS, ""))
    text = replace_once(text, anchor_top, helpers, "orientation and return control helpers")

    # 2. Insert swizzle registration in UIKitGuestHooksInit() and remove duplicate static lock swizzles
    text = replace_once(text, INIT_HOOKS_OLD, INIT_HOOKS_NEW, "init hooks swizzling registration")
    text = replace_once(
        text,
        STATIC_LOCK_DUPLICATE_SWIZZLES_OLD,
        STATIC_LOCK_DUPLICATE_SWIZZLES_NEW,
        "remove duplicate static orientation lock swizzles",
    )

    # 3. Replace legacy implementations at bottom
    text = replace_once(text, LEGACY_IMPLEMENTATIONS_OLD, DYNAMIC_IMPLEMENTATIONS_NEW, "dynamic orientation implementations")

    path.write_text(text, encoding="utf-8")


def verify(live_root: Path) -> None:
    uikit_private_path = live_root / UIKIT_PRIVATE_REL
    guest_hooks_path = live_root / GUEST_HOOKS_REL

    if not uikit_private_path.is_file():
        die(f"UIKitPrivate.h missing at {uikit_private_path}")
    if not guest_hooks_path.is_file():
        die(f"UIKit+GuestHooks.m missing at {guest_hooks_path}")

    private_content = uikit_private_path.read_text(encoding="utf-8")
    if "_forceUpdateInterfaceOrientationIncludingRetargeting" not in private_content:
        die("UIKitPrivate.h missing _forceUpdateInterfaceOrientationIncludingRetargeting declaration")

    hooks_content = guest_hooks_path.read_text(encoding="utf-8")
    if MARKER not in hooks_content:
        die(f"UIKit+GuestHooks.m missing marker {MARKER}")
    if hooks_content.count(MARKER) != 3:
        die("UIKit+GuestHooks.m does not have exactly 3 marker occurrences")
    for symbol in (
        "// LC_GUEST_PILL_V1",
        "static void LCStyleGuestReturn(",
        "static void LCInstallDirectGuestReturnStyle(void)",
        "if (!NSUserDefaults.isLiveProcess) LCInstallDirectGuestReturnStyle();",
        "LCApplyDynamicOrientation",
        "LCWrapOwnSupportedOrientations",
        "LCDelegateSupportedOrientations",
        "LCForcedOrientationMask",
        "safeSwizzle",
        "addOrSwizzleMethod",
        "hook_requestGeometryUpdateWithPreferences",
        "hook_orientation",
        "hook_statusBarOrientation",
        "hook_supportedInterfaceOrientationsForWindow",
    ):
        if symbol not in hooks_content:
            die(f"UIKit+GuestHooks.m missing required symbol: {symbol}")
    # Exchanging an implementation twice restores the original, so the window scene
    # hooks must stay exchanged only by upstream's hook_setDelegate:.
    for selector in ("makeKeyAndVisible", "makeKeyWindow", "setHidden:", "resignKeyWindow"):
        if hooks_content.count(f"@selector({selector}), @selector(hook_{selector}") > 1:
            die(f"UIKit+GuestHooks.m exchanges {selector} more than once")
    if "hook_supportedInterfaceOrientations]" in hooks_content:
        die("UIKit+GuestHooks.m still dispatches supportedInterfaceOrientations through a hook selector")


def patch_all(live_root: Path) -> None:
    patch_uikit_private(live_root)
    patch_uikit_guest_hooks(live_root)
    verify(live_root)


def main(argv: list[str] | None = None) -> None:
    if argv is None:
        argv = sys.argv[1:]
    if len(argv) != 1:
        die("usage: patch_guest_orientation.py <livecontainer-root>")
    root = Path(argv[0]).resolve()
    patch_all(root)
    print(f"Successfully applied dynamic orientation engine patch to {root}")


if __name__ == "__main__":
    main()
