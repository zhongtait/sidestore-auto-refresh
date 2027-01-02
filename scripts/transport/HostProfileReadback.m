// LC_HOST_MAIN_PROFILE_READBACK_V1
// The retained service statically links idevice. Observe its NSObject-based
// refresh operation instead of assuming that native C imports can be rebound.
// No private Swift ABI, device query, profile mutation or retry is introduced.
#import <objc/runtime.h>

extern NSData *LCReadHostProfileEvidence(NSString *runID, NSArray *operations, NSDate *startedAt,
                                       NSData *payload, NSData *installedProfile, NSString *binding);
extern NSString *LCHostInstalledProfileBinding(NSURL *bundleURL, NSString *bundleID);

@interface LCHostReadbackSession : NSObject
@property(nonatomic, copy) NSString *runID;
@property(nonatomic, copy) NSString *binding;
@property(nonatomic, strong) NSData *installedProfile;
@property(nonatomic, strong) NSDate *startedAt;
@property(nonatomic, strong) NSMutableArray *operations;
@property(nonatomic) BOOL invalid;
@end
@implementation LCHostReadbackSession
@end

static NSLock *LCReadbackLock(void) {
    static NSLock *lock;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ lock = [NSLock new]; });
    return lock;
}
static LCHostReadbackSession *LCReadbackSession;
static Class LCReadbackOperationClass;
static BOOL LCReadbackObserverInstalled;

@interface NSObject (LCHostProfileReadback)
- (instancetype)lc_hostProfileReadbackInit __attribute__((objc_method_family(init)));
@end
@implementation NSObject (LCHostProfileReadback)
- (instancetype)lc_hostProfileReadbackInit {
    self = [self lc_hostProfileReadbackInit];
    if (object_getClass(self) != LCReadbackOperationClass) return self;
    [LCReadbackLock() lock];
    LCHostReadbackSession *session = LCReadbackSession;
    if (session && !session.invalid) {
        // BaseOperation.init(context:) assigns its fields after super.init().
        // Retain the operation until its normal terminal callback, then inspect
        // settled value fields. Execution and admission remain with the service.
        if (session.operations.count >= 1024) session.invalid = YES;
        else [session.operations addObject:self];
    }
    [LCReadbackLock() unlock];
    return self;
}
@end

static BOOL LCInstallHostReadbackObserver(Class operationClass) {
    static dispatch_once_t once;
    if (!operationClass) return NO;
    dispatch_once(&once, ^{
        LCReadbackOperationClass = operationClass;
        Method method = class_getInstanceMethod(NSObject.class, @selector(init));
        Method observer = class_getInstanceMethod(NSObject.class, @selector(lc_hostProfileReadbackInit));
        method_exchangeImplementations(method, observer);
        LCReadbackObserverInstalled = YES;
    });
    return LCReadbackObserverInstalled && LCReadbackOperationClass == operationClass;
}

static id LCStartHostProfileReadback(NSString *runID, NSData *profile, NSString *binding) {
    LCHostReadbackSession *session = [LCHostReadbackSession new];
    session.runID = runID; session.binding = binding; session.installedProfile = profile;
    session.operations = [NSMutableArray array]; session.startedAt = NSDate.date;
    session.invalid = !LCReadbackObserverInstalled || !profile.length || profile.length > 1048576 || !binding ||
        ![[[NSUUID alloc] initWithUUIDString:runID].UUIDString isEqual:runID];
    [LCReadbackLock() lock];
    if (LCReadbackSession) { LCReadbackSession.invalid = YES; session.invalid = YES; }
    else LCReadbackSession = session;
    [LCReadbackLock() unlock];
    return session;
}

static id LCBeginHostProfileReadback(NSString *runID) {
    LCInstallHostReadbackObserver(NSClassFromString(@"SideStore.RefreshAppOperation"));
    NSBundle *bundle = NSUserDefaults.lcMainBundle;
    if (NSUserDefaults.isLiveProcess) bundle = [NSBundle bundleWithURL:bundle.bundleURL.URLByDeletingLastPathComponent.URLByDeletingLastPathComponent];
    NSURL *url = [bundle.bundleURL URLByAppendingPathComponent:@"embedded.mobileprovision"];
    NSNumber *size;
    BOOL sized = [url getResourceValue:&size forKey:NSURLFileSizeKey error:NULL];
    NSData *profile = sized && size.unsignedLongLongValue > 0 && size.unsignedLongLongValue <= 1048576 ?
        [NSData dataWithContentsOfURL:url] : nil;
    if (profile.length != size.unsignedLongLongValue) profile = nil;
    NSString *binding = LCHostInstalledProfileBinding(bundle.bundleURL, bundle.bundleIdentifier);
    return LCStartHostProfileReadback(runID, profile, binding);
}

static NSData *LCFinishHostProfileReadback(id token, NSData *payload) {
    [LCReadbackLock() lock];
    LCHostReadbackSession *session = token;
    BOOL owned = session && session == LCReadbackSession;
    if (owned) LCReadbackSession = nil;
    [LCReadbackLock() unlock];
    if (!owned || session.invalid) return payload;
    // The pinned service awaits all operations before this completion. Only
    // settled observations are read; no live operation state is modified.
    return LCReadHostProfileEvidence(session.runID, session.operations, session.startedAt,
                                     payload, session.installedProfile, session.binding);
}
