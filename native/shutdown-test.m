// Exercise the actual Foundation controller with harmless child processes.
#define main service_main
#include "tunnel_service.m"
#undef main
@interface ShutdownTest : App { NSTimeInterval began; BOOL hung; }
-(void)exercise:(BOOL)hang;
@end
@implementation ShutdownTest
-(void)exercise:(BOOL)hang {
  hung=hang;began=[NSDate timeIntervalSinceReferenceDate];
  for(int i=0;i<2;i++){
    NSTask *task=[[[NSTask alloc]init]autorelease];NSPipe *pipe=[NSPipe pipe];
    [task setLaunchPath:hung?@"/bin/sleep":@"/bin/cat"];
    [task setArguments:hung?[NSArray arrayWithObject:@"20"]:[NSArray array]];
    [task setStandardInput:pipe];[task setStandardOutput:[NSFileHandle fileHandleWithNullDevice]];
    [task setStandardError:[NSFileHandle fileHandleWithNullDevice]];[task launch];
    NSString *key=[NSString stringWithFormat:@"test-%d",i];
    [tasks setObject:task forKey:key];[inputs setObject:[pipe fileHandleForWriting]forKey:key];
  }
  Stopping=1;[self tick:nil];
}
-(void)deskWriteState:(id)sender {} // Never writes production state.
-(void)finishShutdown:(id)timer {
  NSTimeInterval elapsed=[NSDate timeIntervalSinceReferenceDate]-began;quitting=NO;
  for(NSTask *task in[tasks allValues])if([task isRunning]){kill([task processIdentifier],SIGKILL);[task waitUntilExit];}
  BOOL ok=hung?(timer!=nil&&elapsed>=2.8&&elapsed<5):(timer==nil&&elapsed<2);
  printf("SHUTDOWN_%s %s %.2fs\n",hung?"DEADLINE":"FAST",ok?"OK":"FAIL",elapsed);exit(ok?0:1);
}
@end
int main(int argc,char **argv){NSAutoreleasePool *pool=[NSAutoreleasePool new];ShutdownTest *test=[ShutdownTest new];[test exercise:argc>1];[[NSRunLoop currentRunLoop]run];[pool drain];return 1;}
