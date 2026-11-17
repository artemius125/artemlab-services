#import "../mac-services/event_source.h"
#include <signal.h>
#include <unistd.h>
static void Ignore(int signum) {}
@interface Check:NSObject { NSString *path; ALEventSource *watch; int changes; }
- (void)start;
@end
@implementation Check
- (void)write:(id)sender { [@"event" writeToFile:[path stringByAppendingPathComponent:@"state"] atomically:YES encoding:NSUTF8StringEncoding error:NULL]; }
- (void)timeout:(id)sender { fputs("EVENT_SOURCE_TIMEOUT\n",stderr);exit(1); }
- (void)event:(ALEventSource *)source {
  if([source signalNumber]==SIGTERM){[watch release];[[NSFileManager defaultManager]removeItemAtPath:path error:NULL];puts("EVENT_SOURCE_OK directory changes and SIGTERM delivered");exit(0);}
  if(++changes==1)[self performSelector:@selector(write:) withObject:nil afterDelay:.05];
  else kill(getpid(),SIGTERM);
}
- (void)start {
  char temp[]="/tmp/artemlab-events-XXXXXX";char *p=mkdtemp(temp);if(!p)exit(2);path=[[NSString stringWithUTF8String:p]copy];
  signal(SIGTERM,Ignore);signal(SIGINT,Ignore);
  watch=[[ALEventSource alloc]initWithPaths:[NSArray arrayWithObject:path]target:self selector:@selector(event:) signals:YES];
  if(!watch)exit(3);
  [self performSelector:@selector(write:) withObject:nil afterDelay:.05];
  [self performSelector:@selector(timeout:) withObject:nil afterDelay:3];
}
@end
int main(void){NSAutoreleasePool *pool=[NSAutoreleasePool new];Check *check=[Check new];[check start];[[NSRunLoop currentRunLoop]run];[pool drain];return 1;}
