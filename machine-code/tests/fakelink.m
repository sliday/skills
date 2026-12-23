// A display link that needs no display: DYLD_INSERT_LIBRARIES=fakelink.dylib ./app --live
// Replaces -[NSView displayLinkWithTarget:selector:]. Ticks at 120 Hz; its clock jumps by 3 refreshes at every 100th tick.
#import <AppKit/AppKit.h>
#import <QuartzCore/QuartzCore.h>
#import <objc/runtime.h>
@interface FakeLink : NSObject { @public id target; SEL sel; double now; int n; }
@end
@implementation FakeLink
- (double)duration { return 1 / 120.0; }
- (double)timestamp { return now; }
- (double)targetTimestamp { return now + 1 / 120.0; }
- (void)setPreferredFrameRateRange:(CAFrameRateRange)r { fprintf(stderr, "range %g %g %g\n", r.minimum, r.maximum, r.preferred); }
- (void)tick:(NSTimer *)t { now += (++n % 100 ? 1 : 3) / 120.0; ((void (*)(id, SEL, id))[target methodForSelector:sel])(target, sel, self); }
- (void)addToRunLoop:(NSRunLoop *)l forMode:(NSRunLoopMode)m {
  now = 1000;
  [l addTimer:[NSTimer timerWithTimeInterval:1 / 120.0 target:self selector:@selector(tick:) userInfo:nil repeats:YES] forMode:m];
}
@end
static id make(id self, SEL _c, id target, SEL sel) { (void)_c; FakeLink *f = [FakeLink new]; f->target = target; f->sel = sel; return f; }
__attribute__((constructor)) static void hook(void) {
  method_setImplementation(class_getInstanceMethod([NSView class], @selector(displayLinkWithTarget:selector:)), (IMP)make);
}
