// Direct guests use the retained LiveContainerShared binary. Decorate just
// its own return control after it has positioned and configured the button.
static void LCInstallDirectGuestReturnStyle(void) {
    Class cls = objc_lookUpClass("LCDirectReturnControl");
    if (!cls || class_getSuperclass(cls) != UIView.class ||
        !class_getInstanceMethod(cls, @selector(button)) ||
        !class_getInstanceMethod(cls, @selector(collapsed)) ||
        !class_getInstanceMethod(cls, @selector(position)) ||
        !class_getInstanceMethod(cls, @selector(setPosition:)) ||
        !class_getInstanceMethod(cls, @selector(setCollapsed:)) ||
        !class_getInstanceMethod(cls, @selector(availableRect)) ||
        !class_getInstanceMethod(cls, @selector(drag:))) return;

    SEL selector = @selector(layoutSubviews);
    Method method = class_getInstanceMethod(cls, selector);
    if (!method || method == class_getInstanceMethod(UIView.class, selector)) return;
    void (*layout)(id, SEL) = (void (*)(id, SEL))method_getImplementation(method);
    IMP decorated = imp_implementationWithBlock(^(UIView<LCGuestReturnLayout> *control) {
        layout(control, selector);
        LCStyleGuestReturn(control);
    });
    class_replaceMethod(cls, selector, decorated, method_getTypeEncoding(method));
}
