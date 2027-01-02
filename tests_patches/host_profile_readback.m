#import <Foundation/Foundation.h>
#import "HostReadbackTest.h"
@interface NSUserDefaults (ReadbackTestHost)
+ (NSBundle *)lcMainBundle;
+ (BOOL)isLiveProcess;
@end
static NSBundle *TestHostBundle;
@implementation NSUserDefaults (ReadbackTestHost)
+ (NSBundle *)lcMainBundle { return TestHostBundle; }
+ (BOOL)isLiveProcess { return NO; }
@end
#include "HostProfileReadback.m"

id TestBegin(NSString *runID, NSURL *bundleURL) {
    TestHostBundle = [NSBundle bundleWithURL:bundleURL];
    return LCBeginHostProfileReadback(runID);
}
NSData *TestFinish(id token, NSData *payload) { return LCFinishHostProfileReadback(token, payload); }
NSUInteger TestCaptureCount(id token) { return ((LCHostReadbackSession *)token).operations.count; }
BOOL TestIsInvalid(id token) { return ((LCHostReadbackSession *)token).invalid; }
