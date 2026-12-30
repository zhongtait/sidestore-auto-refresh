// LC_GUEST_PILL_V1. Compiled into two images with distinct ObjC class names.
// The host retains ownership of the button, menu, accessibility and return action.
@import QuartzCore;
#import <objc/runtime.h>
#include <math.h>

// Pure policy shared by both controls and the native test harness.
typedef enum { LCPillOpen, LCPillTab, LCPillInvisible } LCPillState;
static LCPillState LCPillIdle(int mode, int landscape, int accessible) {
    if (accessible || mode == 1) return LCPillOpen;
    if (mode == 2) return LCPillTab;
    return mode == 3 || landscape ? LCPillInvisible : LCPillTab;
}
static double LCPillDelay(int seconds, int landscape) {
    if (landscape) return 1.5;
    return seconds == 5 || seconds == 10 ? seconds : 3;
}
static int LCPillInward(double dx, double dy, int left) {
    return (left ? dx : -dx) >= 18 && fabs(dx) > fabs(dy);
}
static double LCPillClip(double x, double low, double high) {
    return isfinite(x) ? fmax(low, fmin(high, x)) : low;
}
static double LCPillCenter(double origin, double extent, double size, double fraction) {
    double margin = fmin(extent / 2, size / 2 + 8);
    return origin + margin + LCPillClip(fraction, 0, 1) * (extent - 2 * margin);
}
// End pure policy.

@protocol LCGuestReturnLayout <NSObject>
@property(nonatomic, readonly) UIButton *button;
@property(nonatomic) BOOL collapsed;
@property(nonatomic) CGPoint position;
- (CGRect)availableRect;
- (void)drag:(UIPanGestureRecognizer *)gesture;
@end

static NSString *LCPillText(NSString *en, NSString *cn, NSString *tw, NSString *he, NSString *ru) {
    NSString *lang = [NSUserDefaults.lcUserDefaults stringForKey:@"V3AppLanguage"];
    lang = [[lang stringByReplacingOccurrencesOfString:@"_" withString:@"-"] lowercaseString];
    if ([lang hasPrefix:@"zh-hant"] || [lang hasPrefix:@"zh-tw"] || [lang hasPrefix:@"zh-hk"] || [lang hasPrefix:@"zh-mo"]) return tw;
    if ([lang hasPrefix:@"zh"]) return cn;
    if ([lang hasPrefix:@"he"]) return he;
    if ([lang hasPrefix:@"ru"]) return ru;
    return en;
}

@interface LCGuestPillController : NSObject
@property(nonatomic, weak) UIView<LCGuestReturnLayout> *host;
@property(nonatomic, strong) UIView *surface, *edge;
@property(nonatomic, strong) UIVisualEffectView *glass;
@property(nonatomic, strong) UIImageView *arrow;
@property(nonatomic, strong) UILabel *title, *hint;
@property(nonatomic, strong) NSTimer *timer;
@property(nonatomic, copy) NSString *positionKey;
@property(nonatomic) BOOL landscape, dragging, restoring, invisible, wasCollapsed, initialized;
@property(nonatomic) CGPoint dragStart;
@property(nonatomic) LCPillState idle;
@property(nonatomic) double delay;
- (void)render;
@end

@implementation LCGuestPillController
- (void)dealloc {
    [_timer invalidate];
    [NSNotificationCenter.defaultCenter removeObserver:self];
}

- (void)attach:(UIView<LCGuestReturnLayout> *)host {
    self.host = host;
    UIButton *button = host.button;
    // Only replace the host's drag handler. Keep UIKit's context menu gestures.
    UIPanGestureRecognizer *drag = nil;
    for (UIGestureRecognizer *g in button.gestureRecognizers) {
        if ([g isKindOfClass:UIPanGestureRecognizer.class]) {
            drag = (UIPanGestureRecognizer *)g;
            [drag removeTarget:host action:@selector(drag:)];
            break;
        }
    }
    if (drag) [drag addTarget:self action:@selector(pan:)];
    else [button addGestureRecognizer:[[UIPanGestureRecognizer alloc] initWithTarget:self action:@selector(pan:)]];
    [button addTarget:self action:@selector(feedback) forControlEvents:UIControlEventTouchUpInside];
    self.surface = [UIView new];
    self.surface.userInteractionEnabled = NO;
    self.surface.accessibilityElementsHidden = YES;
    self.surface.clipsToBounds = YES;
    self.surface.layer.borderWidth = 0.5;
    self.surface.layer.borderColor = [UIColor.whiteColor colorWithAlphaComponent:0.28].CGColor;
    self.glass = [[UIVisualEffectView alloc] initWithEffect:
        [UIBlurEffect effectWithStyle:UIBlurEffectStyleSystemUltraThinMaterialDark]];
    [self.surface addSubview:self.glass];
    // Draw the glyph and label above the blur, independent of UIButton.imageView.
    self.arrow = [UIImageView new];
    self.arrow.contentMode = UIViewContentModeScaleAspectFit;
    self.title = [UILabel new];
    self.title.font = [UIFont systemFontOfSize:14 weight:UIFontWeightSemibold];
    self.title.adjustsFontSizeToFitWidth = YES;
    self.title.textAlignment = NSTextAlignmentCenter;
    [self.surface addSubview:self.arrow];
    [self.surface addSubview:self.title];
    [button addSubview:self.surface];
    self.edge = [UIView new];
    self.edge.hidden = YES;
    self.edge.accessibilityElementsHidden = YES;
    self.edge.isAccessibilityElement = NO;
    [self.edge addGestureRecognizer:[[UIPanGestureRecognizer alloc] initWithTarget:self action:@selector(pan:)]];
    [self.edge addGestureRecognizer:[[UITapGestureRecognizer alloc] initWithTarget:self action:@selector(reveal)]];
    [host addSubview:self.edge];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(accessibilityChanged:)
        name:UIAccessibilityVoiceOverStatusDidChangeNotification object:nil];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(accessibilityChanged:)
        name:UIAccessibilitySwitchControlStatusDidChangeNotification object:nil];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(active:)
        name:UIApplicationDidBecomeActiveNotification object:nil];
}

- (void)feedback {
    if (![NSUserDefaults.lcSharedDefaults boolForKey:@"LCGuestReturnNoHaptics"]) {
        [[[UIImpactFeedbackGenerator alloc] initWithStyle:UIImpactFeedbackStyleLight] impactOccurred];
    }
}
- (void)accessibilityChanged:(NSNotification *)note { [self.host setNeedsLayout]; }
- (void)active:(NSNotification *)note {
    // Also provides an escape route if an app competes for edge gestures.
    if (self.invisible && self.host.window && !self.host.hidden) [self reveal];
    else [self.host setNeedsLayout];
}
- (void)stopTimer {
    [self.timer invalidate];
    self.timer = nil;
}
- (void)reveal {
    [self stopTimer];
    self.invisible = NO;
    self.host.collapsed = NO;
    [self.host setNeedsLayout];
    [self.host layoutIfNeeded];
}
- (void)armTimer {
    if (self.timer || self.dragging || self.idle == LCPillOpen || self.invisible ||
        (self.host.collapsed && self.idle == LCPillTab)) return;
    __weak typeof(self) weakSelf = self;
    double interval = self.hint.superview ? MAX(3, self.delay) : self.delay;
    self.timer = [NSTimer scheduledTimerWithTimeInterval:interval repeats:NO block:^(NSTimer *timer) {
        LCGuestPillController *owner = weakSelf;
        if (!owner || owner.timer != timer) return;
        owner.timer = nil;
        UIView<LCGuestReturnLayout> *host = owner.host;
        if (!host.window || host.hidden || host.button.hidden || host.window.hidden) return;
        if (owner.dragging || host.button.tracking || host.button.highlighted) {
            [owner armTimer];
            return;
        }
        if (UIAccessibilityIsVoiceOverRunning() || UIAccessibilityIsSwitchControlRunning()) return;
        owner.invisible = owner.idle == LCPillInvisible;
        host.collapsed = YES;
        [host setNeedsLayout];
        [host layoutIfNeeded];
    }];
}

- (void)pan:(UIPanGestureRecognizer *)pan {
    UIView<LCGuestReturnLayout> *host = self.host;
    if (pan.state == UIGestureRecognizerStateBegan) {
        [self stopTimer];
        self.dragging = YES;
        self.restoring = host.collapsed;
        self.dragStart = host.button.center;
    }
    if (!self.dragging) return;
    CGPoint delta = [pan translationInView:host];
    BOOL ended = pan.state == UIGestureRecognizerStateEnded;
    BOOL finished = ended || pan.state == UIGestureRecognizerStateCancelled || pan.state == UIGestureRecognizerStateFailed;
    if (finished) self.dragging = NO;
    if (self.restoring) {
        if (ended && LCPillInward(delta.x, delta.y, host.position.x < 0.5)) [self reveal];
        else if (finished) [self armTimer];
        return;
    }
    CGRect rect = [host availableRect];
    if (CGRectIsEmpty(rect)) return;
    double x = LCPillCenter(rect.origin.x, rect.size.width, host.button.bounds.size.width, 0);
    double y = LCPillCenter(rect.origin.y, rect.size.height, 44, 0);
    double dx = 2 * (CGRectGetMidX(rect) - x), dy = 2 * (CGRectGetMidY(rect) - y);
    CGPoint pos = host.position;
    if (dx > 0) pos.x = LCPillClip((self.dragStart.x + delta.x - x) / dx, 0, 1);
    if (dy > 0) pos.y = LCPillClip((self.dragStart.y + delta.y - y) / dy, 0, 1);
    NSUserDefaults *prefs = NSUserDefaults.lcSharedDefaults;
    if (finished && ![prefs boolForKey:@"LCGuestReturnFreePosition"]) pos.x = pos.x < 0.5 ? 0 : 1;
    host.position = pos;
    if (ended && ![prefs boolForKey:@"LCGuestReturnForgetPosition"]) {
        [prefs setObject:@[@(pos.x), @(pos.y)] forKey:self.positionKey];
    }
    [host setNeedsLayout];
    [host layoutIfNeeded];
}

- (void)loadPosition:(NSUserDefaults *)prefs {
    NSString *base = [self.host isKindOfClass:NSClassFromString(@"LCDirectReturnControl")] ?
        @"LCDirectReturnControlPosition" : @"LCReturnControlPosition";
    self.positionKey = [base stringByAppendingString:self.landscape ? @"Landscape" : @"Portrait"];
    CGPoint pos = CGPointMake(1, 0.3);
    if (![prefs boolForKey:@"LCGuestReturnForgetPosition"]) {
        NSArray *saved = [prefs arrayForKey:self.positionKey] ?: [prefs arrayForKey:base];
        if (saved.count == 2 && [saved[0] isKindOfClass:NSNumber.class] && [saved[1] isKindOfClass:NSNumber.class]) {
            double x = [saved[0] doubleValue], y = [saved[1] doubleValue];
            if (x >= 0 && x <= 1 && y >= 0 && y <= 1) pos = CGPointMake(x, y);
        }
    }
    if (![prefs boolForKey:@"LCGuestReturnFreePosition"]) pos.x = pos.x < 0.5 ? 0 : 1;
    self.host.position = pos;
}

- (void)showHintIfNeeded:(NSUserDefaults *)prefs rect:(CGRect)rect left:(BOOL)left {
    if (self.idle != LCPillInvisible || self.invisible || !self.host.window || self.host.hidden ||
        CGRectGetHeight(rect) < 110 || CGRectGetWidth(rect) < 220 || [prefs boolForKey:@"LCGuestReturnHintSeen"]) return;
    [prefs setBool:YES forKey:@"LCGuestReturnHintSeen"];
    // Give the one-time hint enough time to be read before the first hide.
    [self stopTimer];
    UILabel *hint = [UILabel new];
    hint.text = LCPillText(@"Swipe in from this edge to show Back", @"从此侧边缘向内滑动，唤出返回按钮",
        @"從此側邊緣向內滑動，顯示返回按鈕", @"החליקו פנימה מהקצה להצגת חזרה", @"Проведите от края, чтобы показать кнопку");
    hint.font = [UIFont systemFontOfSize:13 weight:UIFontWeightMedium];
    hint.textColor = UIColor.whiteColor;
    hint.backgroundColor = [UIColor.blackColor colorWithAlphaComponent:0.78];
    hint.textAlignment = NSTextAlignmentCenter;
    hint.adjustsFontSizeToFitWidth = YES;
    hint.layer.cornerRadius = 14;
    hint.clipsToBounds = YES;
    CGFloat width = MIN(CGRectGetWidth(rect) - 16, ceil(hint.intrinsicContentSize.width) + 24);
    CGFloat y = self.host.button.center.y;
    hint.frame = CGRectMake(left ? CGRectGetMinX(rect) + 8 : CGRectGetMaxX(rect) - width - 8,
        y > CGRectGetMidY(rect) ? y - 56 : y + 28, width, 30);
    [self.host addSubview:hint];
    self.hint = hint;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{ [hint removeFromSuperview]; });
}

- (void)render {
    UIView<LCGuestReturnLayout> *host = self.host;
    UIButton *button = host.button;
    CGRect rect = [host availableRect];
    if (button.hidden || host.hidden || CGRectIsEmpty(rect) || rect.size.width < 44 || rect.size.height < 44) {
        self.edge.hidden = YES;
        [self stopTimer];
        [self.hint removeFromSuperview];
        return;
    }
    NSUserDefaults *prefs = NSUserDefaults.lcSharedDefaults;
    BOOL landscape = host.bounds.size.width > host.bounds.size.height;
    BOOL rotated = self.initialized && self.landscape != landscape;
    BOOL accessible = UIAccessibilityIsVoiceOverRunning() || UIAccessibilityIsSwitchControlRunning();
    int mode = (int)[prefs integerForKey:@"LCGuestReturnMode"];
    LCPillState idle = LCPillIdle(mode, landscape, accessible);
    double delay = LCPillDelay((int)[prefs integerForKey:@"LCGuestReturnDelay"], landscape);
    if (!self.initialized || rotated) {
        self.landscape = landscape;
        self.dragging = NO;
        [self loadPosition:prefs];
    }
    if (rotated || idle != self.idle || self.delay != delay || (accessible && self.invisible)) {
        [self stopTimer];
        [self.hint removeFromSuperview];
        if (rotated || (self.initialized && idle != self.idle) || accessible) {
            self.invisible = NO;
            if (host.collapsed) { host.collapsed = NO; [host setNeedsLayout]; }
        }
        self.idle = idle;
        self.delay = delay;
    }
    BOOL tab = host.collapsed;
    if (!tab) self.invisible = NO;
    BOOL changed = self.initialized && self.wasCollapsed != tab;
    if (changed) [self stopTimer];
    self.wasCollapsed = tab;
    self.initialized = YES;
    BOOL left = host.position.x < 0.5;
    CGFloat cy = LCPillCenter(rect.origin.y, rect.size.height, 44, host.position.y);
    // The original hit-test treats transparent views as pass-through.
    button.alpha = self.invisible ? 0 : 1;
    if (self.invisible) {
        // Only this small strip receives touches. The rest of the host overlay
        // still passes through to the guest, including both top and bottom edges.
        // Extend the vertical range on landscape devices where the camera
        // cutout can interrupt the physical edge. Never cover the full side.
        CGFloat inset = left ? host.safeAreaInsets.left : host.safeAreaInsets.right;
        CGFloat height = MIN(inset > 0 ? 180 : 104, rect.size.height);
        self.edge.frame = CGRectMake(left ? CGRectGetMinX(host.bounds) : CGRectGetMaxX(host.bounds) - 16,
            LCPillClip(cy - height / 2, CGRectGetMinY(rect), CGRectGetMaxY(rect) - height), 16, height);
        self.edge.hidden = NO;
        [self.hint removeFromSuperview];
        return;
    }
    self.edge.hidden = YES;
    NSInteger style = [prefs integerForKey:@"LCGuestReturnStyle"];
    NSString *back = LCPillText(@"Back", @"返回", @"返回", @"חזרה", @"Назад");
    self.title.text = style == 2 ? @"LC" : back;
    BOOL iconOnly = tab || style == 1 || rect.size.width < 68;
    CGFloat width = tab ? 14 : iconOnly ? 32 : MIN(rect.size.width, MAX(68, ceil(self.title.intrinsicContentSize.width) + 40));
    CGFloat hit = MAX(44, width);
    CGFloat cx = tab ? (left ? CGRectGetMinX(rect) + 22 : CGRectGetMaxX(rect) - 22) :
        LCPillCenter(rect.origin.x, rect.size.width, hit, host.position.x);
    button.bounds = CGRectMake(0, 0, hit, 44);
    button.center = CGPointMake(cx, cy);
    [button setImage:nil forState:UIControlStateNormal];
    UIColor *customBackground = button.backgroundColor;
    button.backgroundColor = UIColor.clearColor;
    [button bringSubviewToFront:self.surface];
    self.surface.frame = CGRectMake(tab ? (left ? 0 : hit - width) : (hit - width) / 2, 6, width, 32);
    self.surface.layer.cornerRadius = tab ? 7 : 16;
    self.surface.layer.maskedCorners = !tab ? (kCALayerMinXMinYCorner | kCALayerMinXMaxYCorner | kCALayerMaxXMinYCorner | kCALayerMaxXMaxYCorner) :
        left ? (kCALayerMaxXMinYCorner | kCALayerMaxXMaxYCorner) : (kCALayerMinXMinYCorner | kCALayerMinXMaxYCorner);
    self.glass.frame = self.surface.bounds;
    BOOL custom = [prefs boolForKey:@"LCGuestReturnCustomColors"];
    UIColor *ink = custom ? button.tintColor : UIColor.whiteColor;
    UIColor *base = custom && !tab ? customBackground : [UIColor colorWithWhite:0.12 alpha:1];
    CGFloat opacity = [prefs objectForKey:@"LCGuestReturnOpacity"] ? LCPillClip([prefs doubleForKey:@"LCGuestReturnOpacity"], 0.35, 1) : 0.75;
    self.glass.contentView.backgroundColor = [base colorWithAlphaComponent:tab ? opacity * 0.65 : opacity];
    BOOL rtl = [back isEqualToString:@"חזרה"];
    NSString *name = (tab ? left : rtl) ? @"chevron.right" : @"chevron.left";
    UIImageSymbolConfiguration *config = [UIImageSymbolConfiguration configurationWithPointSize:tab ? 10 : 14 weight:UIImageSymbolWeightSemibold];
    self.arrow.image = [[UIImage systemImageNamed:name withConfiguration:config] imageWithRenderingMode:UIImageRenderingModeAlwaysTemplate];
    self.arrow.tintColor = tab ? [ink colorWithAlphaComponent:0.8] : ink;
    CGFloat arrowWidth = tab ? 7 : 10;
    self.arrow.frame = CGRectMake(iconOnly ? (width - arrowWidth) / 2 : rtl ? width - 21 : 11, tab ? 10 : 8, arrowWidth, tab ? 12 : 16);
    self.title.hidden = iconOnly;
    self.title.textColor = ink;
    self.title.frame = CGRectMake(rtl ? 9 : 26, 0, MAX(0, width - 35), 32);
    if (changed && !UIAccessibilityIsReduceMotionEnabled()) {
        self.surface.transform = CGAffineTransformMakeScale(0.86, 0.86);
        [UIView animateWithDuration:0.18 animations:^{ self.surface.transform = CGAffineTransformIdentity; }];
    }
    [self showHintIfNeeded:prefs rect:rect left:left];
    [self armTimer];
}
@end

static void LCStyleGuestReturn(UIView<LCGuestReturnLayout> *host) {
    static char key;
    LCGuestPillController *controller = objc_getAssociatedObject(host, &key);
    if (!controller && host.button) {
        controller = [LCGuestPillController new];
        objc_setAssociatedObject(host, &key, controller, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        [controller attach:host];
    }
    [controller render];
}
