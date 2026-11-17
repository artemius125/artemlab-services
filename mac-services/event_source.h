#import <Foundation/Foundation.h>
#import <CoreFoundation/CoreFoundation.h>
// Main-run-loop delivery from kqueue, without a polling thread or timer.
@interface ALEventSource : NSObject {
  CFFileDescriptorRef descriptor;
  CFRunLoopSourceRef source;
  NSMutableArray *handles;
  id target;
  SEL selector;
  int signalNumber;
}
- (id)initWithPaths:(NSArray *)paths target:(id)object selector:(SEL)method signals:(BOOL)signals;
- (int)signalNumber;
- (void)deliver;
@end
