#!/usr/bin/env python3
"""Patch LiveContainer with dynamic orientation engine for guest apps.

Provides dynamic rotation support for video players (e.g. SenPlayer) and apps
when the user taps rotate/fullscreen buttons, even when iOS Control Center
'Portrait Orientation Lock' is active, without permanently locking LiveContainer
to landscape.
"""
from __future__ import annotations

from pathlib import Path
import sys

MARKER = "LC_GUEST_ORIENTATION_DYNAMIC_V1"

UIKIT_PRIVATE_REL = Path("LiveContainer/UIKitPrivate.h")
GUEST_HOOKS_REL = Path("TweakLoader/UIKit+GuestHooks.m")

UIKIT_PRIVATE_OLD = """@interface UIWindow (private)
- (void)setAutorotates:(BOOL)autorotates forceUpdateInterfaceOrientation:(BOOL)force;
@end"""

UIKIT_PRIVATE_NEW = """@interface UIWindow (private)
- (void)setAutorotates:(BOOL)autorotates forceUpdateInterfaceOrientation:(BOOL)force;
- (void)_forceUpdateInterfaceOrientationIncludingRetargeting:(BOOL)retarget;
@end"""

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
static IMP LCHookSupportedOrientationsIMP = NULL;

static UIInterfaceOrientationMask LCGuestSupportedOrientationsFromInfoPlist(void) {
    NSArray<NSString *> *orientations = NSBundle.mainBundle.infoDictionary[@"UISupportedInterfaceOrientations"];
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

static void LCEnsureViewControllerOrientationSwizzled(UIViewController *vc) {
    if (!vc) return;
    Class cls = [vc class];
    if (cls == UIViewController.class) return;
    static NSMutableSet<NSString *> *swizzledClasses = nil;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        swizzledClasses = [NSMutableSet new];
    });
    NSString *className = NSStringFromClass(cls);
    @synchronized (swizzledClasses) {
        if ([swizzledClasses containsObject:className]) return;
        [swizzledClasses addObject:className];
    }
    unsigned int count = 0;
    Method *methods = class_copyMethodList(cls, &count);
    BOOL definesOwn = NO;
    if (methods) {
        for (unsigned int i = 0; i < count; i++) {
            if (method_getName(methods[i]) == @selector(supportedInterfaceOrientations)) {
                definesOwn = YES;
                break;
            }
        }
        free(methods);
    }
    if (definesOwn && LCHookSupportedOrientationsIMP) {
        Method origMethod = class_getInstanceMethod(cls, @selector(supportedInterfaceOrientations));
        if (origMethod) {
            IMP origIMP = method_getImplementation(origMethod);
            const char *types = method_getTypeEncoding(origMethod);
            class_addMethod(cls, @selector(hook_supportedInterfaceOrientations), origIMP, types);
            class_replaceMethod(cls, @selector(supportedInterfaceOrientations), LCHookSupportedOrientationsIMP, types);
        }
    }
}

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

    // LC_GUEST_ORIENTATION_DYNAMIC_V1: swizzle window, controller, device, scene & application hooks
    safeSwizzle(UIWindow.class, @selector(makeKeyAndVisible), @selector(hook_makeKeyAndVisible));
    safeSwizzle(UIWindow.class, @selector(makeKeyWindow), @selector(hook_makeKeyWindow));
    safeSwizzle(UIWindow.class, @selector(resignKeyWindow), @selector(hook_resignKeyWindow));
    safeSwizzle(UIWindow.class, @selector(setHidden:), @selector(hook_setHidden:));
    safeSwizzle(UIWindow.class, @selector(setAutorotates:forceUpdateInterfaceOrientation:), @selector(hook_setAutorotates:forceUpdateInterfaceOrientation:));

    Method hookSupportedMethod = class_getInstanceMethod(UIViewController.class, @selector(hook_supportedInterfaceOrientations));
    if (hookSupportedMethod) {
        LCHookSupportedOrientationsIMP = method_getImplementation(hookSupportedMethod);
    }
    safeSwizzle(UIViewController.class, @selector(supportedInterfaceOrientations), @selector(hook_supportedInterfaceOrientations));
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
- (UIInterfaceOrientationMask)hook_supportedInterfaceOrientations {
    if (LCOrientationLock == UIInterfaceOrientationLandscapeRight) {
        return UIInterfaceOrientationMaskLandscape;
    } else if (LCOrientationLock == UIInterfaceOrientationPortrait) {
        return UIInterfaceOrientationMaskPortrait;
    }
    if (LCDynamicOrientationActive) {
        if (UIInterfaceOrientationIsLandscape(LCDynamicOrientation)) {
            return UIInterfaceOrientationMaskLandscape;
        } else if (UIInterfaceOrientationIsPortrait(LCDynamicOrientation)) {
            return UIInterfaceOrientationMaskPortrait;
        }
    }
    return [self hook_supportedInterfaceOrientations];
}

- (UIInterfaceOrientationMask)hook___supportedInterfaceOrientations {
    if (LCOrientationLock == UIInterfaceOrientationLandscapeRight) {
        return UIInterfaceOrientationMaskLandscape;
    } else if (LCOrientationLock == UIInterfaceOrientationPortrait) {
        return UIInterfaceOrientationMaskPortrait;
    }
    if (LCDynamicOrientationActive) {
        if (UIInterfaceOrientationIsLandscape(LCDynamicOrientation)) {
            return UIInterfaceOrientationMaskLandscape;
        } else if (UIInterfaceOrientationIsPortrait(LCDynamicOrientation)) {
            return UIInterfaceOrientationMaskPortrait;
        }
    }
    return [self hook___supportedInterfaceOrientations];
}

- (BOOL)hook_shouldAutorotate {
    if (LCOrientationLock != UIInterfaceOrientationUnknown || LCDynamicOrientationActive) {
        return YES;
    }
    return [self hook_shouldAutorotate];
}

- (UIInterfaceOrientation)hook_preferredInterfaceOrientationForPresentation {
    if (LCOrientationLock != UIInterfaceOrientationUnknown) {
        return LCOrientationLock;
    }
    if (LCDynamicOrientationActive && LCDynamicOrientation != UIInterfaceOrientationUnknown) {
        return LCDynamicOrientation;
    }
    return [self hook_preferredInterfaceOrientationForPresentation];
}

- (BOOL)hook_shouldAutorotateToInterfaceOrientation:(NSInteger)orientation {
    if (LCOrientationLock != UIInterfaceOrientationUnknown || LCDynamicOrientationActive) {
        return YES;
    }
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
    if (LCOrientationLock == UIInterfaceOrientationLandscapeRight) {
        return UIDeviceOrientationLandscapeLeft;
    } else if (LCOrientationLock == UIInterfaceOrientationPortrait) {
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
    if (LCOrientationLock != UIInterfaceOrientationUnknown) {
        return LCOrientationLock;
    }
    if (LCDynamicOrientationActive && LCDynamicOrientation != UIInterfaceOrientationUnknown) {
        return LCDynamicOrientation;
    }
    return [self hook_interfaceOrientation];
}
@end

@implementation UIApplication (LiveContainerOrientationHook)
- (UIInterfaceOrientation)hook_statusBarOrientation {
    if (LCOrientationLock != UIInterfaceOrientationUnknown) {
        return LCOrientationLock;
    }
    if (LCDynamicOrientationActive && LCDynamicOrientation != UIInterfaceOrientationUnknown) {
        return LCDynamicOrientation;
    }
    return [self hook_statusBarOrientation];
}

- (UIInterfaceOrientationMask)hook_supportedInterfaceOrientationsForWindow:(UIWindow *)window {
    if (LCOrientationLock == UIInterfaceOrientationLandscapeRight) {
        return UIInterfaceOrientationMaskLandscape;
    } else if (LCOrientationLock == UIInterfaceOrientationPortrait) {
        return UIInterfaceOrientationMaskPortrait;
    }
    if (LCDynamicOrientationActive) {
        if (UIInterfaceOrientationIsLandscape(LCDynamicOrientation)) {
            return UIInterfaceOrientationMaskLandscape;
        } else if (UIInterfaceOrientationIsPortrait(LCDynamicOrientation)) {
            return UIInterfaceOrientationMaskPortrait;
        }
    }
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
    text = replace_once(text, anchor_top, anchor_top + "\n" + ORIENTATION_HELPERS + "\n", "orientation helpers injection")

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
        "LCApplyDynamicOrientation",
        "safeSwizzle",
        "addOrSwizzleMethod",
        "hook_requestGeometryUpdateWithPreferences",
        "hook_orientation",
        "hook_statusBarOrientation",
        "hook_supportedInterfaceOrientationsForWindow",
    ):
        if symbol not in hooks_content:
            die(f"UIKit+GuestHooks.m missing required symbol: {symbol}")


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
