// Shared by the in-process and multitasking guest controls. All geometry here
// is relative to the host's original 44 pt UIButton, which still handles input.
@import QuartzCore;
#import <objc/runtime.h>
#include <math.h>

static CGRect LCGuestReturnSurface(BOOL collapsed, BOOL left) {
    if (collapsed) return CGRectMake(left ? 0 : 28, 5, 16, 34);
    return CGRectMake(6, 6, 32, 32);
}

static void LCStyleGuestReturn(UIButton *button, BOOL collapsed, BOOL left, BOOL customColors) {
    if (!button || button.hidden) return;
    static char surfaceKey;
    UIVisualEffectView *surface = objc_getAssociatedObject(button, &surfaceKey);
    if (!surface) {
        surface = [[UIVisualEffectView alloc] initWithEffect:
            [UIBlurEffect effectWithStyle:UIBlurEffectStyleSystemThinMaterial]];
        surface.userInteractionEnabled = NO;
        surface.accessibilityElementsHidden = YES;
        surface.clipsToBounds = YES;
        surface.layer.borderWidth = 0.5;
        [button insertSubview:surface atIndex:0];
        objc_setAssociatedObject(button, &surfaceKey, surface, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        button.layer.shadowColor = UIColor.blackColor.CGColor;
        button.layer.shadowOffset = CGSizeMake(0, 1);
        button.layer.masksToBounds = NO;
    }

    CGRect frame = LCGuestReturnSurface(collapsed, left);
    surface.layer.borderColor = [UIColor.labelColor
        colorWithAlphaComponent:collapsed ? 0.08 : 0.14].CGColor;
    button.layer.shadowOpacity = collapsed ? 0.05 : 0.13;
    button.layer.shadowRadius = collapsed ? 1 : 3;
    if (!CGRectEqualToRect(surface.frame, frame)) {
        CGFloat radius = CGRectGetWidth(frame) / 2;
        surface.frame = frame;
        surface.layer.cornerRadius = radius;
        button.layer.shadowPath = [UIBezierPath bezierPathWithRoundedRect:frame cornerRadius:radius].CGPath;
    }
    // The original layout has already validated the user's RGB preferences.
    UIColor *customBackground = nil;
    if (customColors && !collapsed) {
        id saved = [NSUserDefaults.lcSharedDefaults objectForKey:@"LCGuestReturnBackgroundRGB"];
        double value = [saved isKindOfClass:NSNumber.class] ? [saved doubleValue] : 0xF2F2F7;
        if (!isfinite(value) || value < 0 || value > 0xFFFFFF || floor(value) != value) value = 0xF2F2F7;
        NSUInteger rgb = (NSUInteger)value;
        customBackground = [UIColor colorWithRed:((rgb >> 16) & 0xFF) / 255.0
            green:((rgb >> 8) & 0xFF) / 255.0 blue:(rgb & 0xFF) / 255.0 alpha:0.82];
    }
    surface.contentView.backgroundColor = customBackground ?: UIColor.clearColor;
    button.backgroundColor = UIColor.clearColor;
    if (!customColors) {
        button.tintColor = [UIColor.labelColor colorWithAlphaComponent:collapsed ? 0.65 : 0.82];
    }
    NSString *name = collapsed ? (left ? @"chevron.right" : @"chevron.left") : @"arrow.uturn.backward";
    UIImageSymbolConfiguration *config = [UIImageSymbolConfiguration
        configurationWithPointSize:collapsed ? 10 : 14 weight:UIImageSymbolWeightSemibold];
    [button setImage:[UIImage systemImageNamed:name withConfiguration:config] forState:UIControlStateNormal];
    CGFloat shift = CGRectGetMidX(frame) - CGRectGetMidX(button.bounds);
    button.imageEdgeInsets = UIEdgeInsetsMake(0, shift, 0, -shift);
}
