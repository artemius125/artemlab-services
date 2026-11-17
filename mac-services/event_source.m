#import "event_source.h"
#include <sys/event.h>
#include <fcntl.h>
#include <signal.h>
#include <unistd.h>
static void Ready(CFFileDescriptorRef fd,CFOptionFlags flags,void *context) {
  ALEventSource *event=[(ALEventSource *)context retain];
  [event deliver];
  if(CFFileDescriptorIsValid(fd))CFFileDescriptorEnableCallBacks(fd,kCFFileDescriptorReadCallBack);
  [event release];
}
@implementation ALEventSource
- (id)initWithPaths:(NSArray *)paths target:(id)object selector:(SEL)method signals:(BOOL)signals {
  if(!(self=[super init]))return nil;
  target=object;selector=method;handles=[NSMutableArray new];
  int queue=kqueue();if(queue<0){[self release];return nil;}
  fcntl(queue,F_SETFD,FD_CLOEXEC);
  for(NSString *path in paths) {
    int fd=open([path fileSystemRepresentation],O_EVTONLY|O_NOFOLLOW);
    if(fd<0){close(queue);[self release];return nil;}
    fcntl(fd,F_SETFD,FD_CLOEXEC);
    [handles addObject:[NSNumber numberWithInt:fd]];
    struct kevent event;EV_SET(&event,fd,EVFILT_VNODE,EV_ADD|EV_CLEAR,NOTE_WRITE|NOTE_DELETE|NOTE_RENAME,0,NULL);
    if(kevent(queue,&event,1,NULL,0,NULL)<0){close(queue);[self release];return nil;}
  }
  if(signals)for(int i=0;i<2;i++) {
    int sig=i?SIGINT:SIGTERM;struct kevent event;
    EV_SET(&event,sig,EVFILT_SIGNAL,EV_ADD|EV_CLEAR,0,0,NULL);
    if(kevent(queue,&event,1,NULL,0,NULL)<0){close(queue);[self release];return nil;}
  }
  CFFileDescriptorContext context={0,self,NULL,NULL,NULL};
  descriptor=CFFileDescriptorCreate(NULL,queue,true,Ready,&context);
  if(!descriptor){close(queue);[self release];return nil;}
  source=CFFileDescriptorCreateRunLoopSource(NULL,descriptor,0);
  if(!source){[self release];return nil;}
  CFRunLoopAddSource(CFRunLoopGetCurrent(),source,kCFRunLoopCommonModes);
  CFFileDescriptorEnableCallBacks(descriptor,kCFFileDescriptorReadCallBack);
  return self;
}
- (int)signalNumber{return signalNumber;}
- (void)deliver {
  struct kevent events[16];struct timespec zero={0,0};
  int n=kevent(CFFileDescriptorGetNativeDescriptor(descriptor),NULL,0,events,16,&zero);
  signalNumber=0;
  for(int i=0;i<n;i++)if(events[i].filter==EVFILT_SIGNAL)signalNumber=(int)events[i].ident;
  if(n>0)[target performSelector:selector withObject:self];
}
- (void)dealloc {
  if(source){CFRunLoopSourceInvalidate(source);CFRelease(source);}
  if(descriptor){CFFileDescriptorInvalidate(descriptor);CFRelease(descriptor);}
  for(NSNumber *fd in handles)close([fd intValue]);
  [handles release];[super dealloc];
}
@end
