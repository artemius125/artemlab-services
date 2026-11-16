// Standalone test binary. Never linked into CloudPub Desk release.
#define main release_main
#include "main.m"
#undef main
@interface ShutdownTest:App{NSTimeInterval began;}
@end
@implementation ShutdownTest
-(void)applicationDidFinishLaunching:(NSNotification*)note{
 tasks=[NSMutableDictionary new];inputs=[NSMutableDictionary new];statuses=[NSMutableDictionary new];profiles=[NSMutableArray new];logs=[NSMutableDictionary new];
 [[NSNotificationCenter defaultCenter]addObserver:self selector:@selector(taskEnded:)name:NSTaskDidTerminateNotification object:nil];
 BOOL hung=[[[NSProcessInfo processInfo]arguments]containsObject:@"--hung"];
 for(int i=0;i<2;i++){NSTask*t=[[[NSTask alloc]init]autorelease];NSPipe*pipe=[NSPipe pipe];[t setLaunchPath:hung?@"/bin/sleep":@"/bin/cat"];[t setArguments:hung?[NSArray arrayWithObject:@"20"]:[NSArray array]];[t setStandardInput:pipe];[t setStandardOutput:[NSFileHandle fileHandleWithNullDevice]];[t setStandardError:[NSFileHandle fileHandleWithNullDevice]];[t launch];NSString*key=[NSString stringWithFormat:@"worker-%d",i];[tasks setObject:t forKey:key];[inputs setObject:[pipe fileHandleForWriting]forKey:key];}
 began=[NSDate timeIntervalSinceReferenceDate];[NSTimer scheduledTimerWithTimeInterval:.1 target:NSApp selector:@selector(terminate:)userInfo:nil repeats:NO];
}
-(void)finishShutdown:(NSTimer*)timer{NSTimeInterval elapsed=[NSDate timeIntervalSinceReferenceDate]-began;NSDictionary*r=[NSDictionary dictionaryWithObjectsAndKeys:[NSNumber numberWithDouble:elapsed],@"elapsed",[NSNumber numberWithBool:timer!=nil],@"deadline",nil];NSString*name=[[[NSProcessInfo processInfo]arguments]containsObject:@"--hung"]?@"shutdown-hung.plist":@"shutdown-fast.plist";[r writeToFile:[@"/Users/artem/Developer/ArtemLab-20261116-review/"stringByAppendingString:name]atomically:YES];[super finishShutdown:timer];}
@end
int main(){NSAutoreleasePool*p=[NSAutoreleasePool new];[NSApplication sharedApplication];ShutdownTest*a=[ShutdownTest new];[NSApp setDelegate:a];[NSApp run];[a release];[p drain];return 0;}
