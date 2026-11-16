#define main release_main
#include "../manager.m"
#import <ApplicationServices/ApplicationServices.h>
#undef main
@interface ReviewManager:Manager{int phase;}
@end
@implementation ReviewManager
-(void)applicationDidFinishLaunching:(NSNotification*)n{[super applicationDidFinishLaunching:n];phase=0;[NSTimer scheduledTimerWithTimeInterval:4 target:self selector:@selector(review:)userInfo:nil repeats:NO];}
-(void)captureView:(NSWindow*)win name:(NSString*)name{
 NSString*path=[@"/Users/artem/Developer/ArtemLab-20261116-review/"stringByAppendingString:name];NSView*v=[win contentView];[v display];NSBitmapImageRep*r=[v bitmapImageRepForCachingDisplayInRect:[v bounds]];[v cacheDisplayInRect:[v bounds]toBitmapImageRep:r];[[r representationUsingType:NSPNGFileType properties:[NSDictionary dictionary]]writeToFile:path atomically:YES];
 CGImageRef cg=CGWindowListCreateImage(CGRectNull,kCGWindowListOptionIncludingWindow,[win windowNumber],kCGWindowImageBoundsIgnoreFraming);if(cg){NSBitmapImageRep*screen=[[[NSBitmapImageRep alloc]initWithCGImage:cg]autorelease];[[screen representationUsingType:NSPNGFileType properties:[NSDictionary dictionary]]writeToFile:[path stringByAppendingString:@".screen.png"]atomically:YES];CGImageRelease(cg);}
}
-(void)capture:(NSString*)name{[self captureView:window name:name];}
-(void)closeSheet:(id)sender{NSWindow*sheet=[workspace valueForKey:@"settings"]?:editor;if(sheet)[self captureView:sheet name:phase==1?@"backup-settings.png":@"new-service.png"];[NSApp stopModal];[NSApp postEvent:[NSEvent otherEventWithType:NSApplicationDefined location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0 context:nil subtype:0 data1:0 data2:0]atStart:YES];}
-(void)review:(id)sender{
 NSSegmentedControl*control=[workspace valueForKey:@"tabs"];
 if(phase==0){[self capture:@"overview.png"];[control setSelectedSegment:1];[workspace performSelector:@selector(selectTab:)withObject:nil];}
 else if(phase==1){[self capture:@"backups.png"];NSTimer*t=[NSTimer timerWithTimeInterval:1 target:self selector:@selector(closeSheet:)userInfo:nil repeats:NO];[[NSRunLoop currentRunLoop]addTimer:t forMode:NSModalPanelRunLoopMode];[workspace performSelector:@selector(showSettings)];}
 else if(phase==2){[control setSelectedSegment:2];[workspace performSelector:@selector(selectTab:)withObject:nil];}
 else if(phase==3){[self capture:@"logs.png"];[control setSelectedSegment:0];[workspace performSelector:@selector(selectTab:)withObject:nil];[window setContentSize:NSMakeSize(980,660)];}
 else if(phase==4){[self capture:@"compact.png"];NSTimer*t=[NSTimer timerWithTimeInterval:1 target:self selector:@selector(closeSheet:)userInfo:nil repeats:NO];[[NSRunLoop currentRunLoop]addTimer:t forMode:NSModalPanelRunLoopMode];[self showCreate:nil];}
 else{[NSApp terminate:nil];return;}
 phase++;[NSTimer scheduledTimerWithTimeInterval:2 target:self selector:@selector(review:)userInfo:nil repeats:NO];
}
@end
int main(){NSAutoreleasePool*p=[NSAutoreleasePool new];[NSApplication sharedApplication];ReviewManager*m=[ReviewManager new];[NSApp setDelegate:m];[NSApp run];[m release];[p drain];return 0;}
