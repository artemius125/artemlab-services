// Isolated native dialog round trip; never writes production service preferences.
#import <Cocoa/Cocoa.h>
static NSString*TestNamesPath;
#define ARTEMLAB_SERVICE_NAMES_PATH TestNamesPath
#import "../service_name_dialog.h"
@interface NameDialogReview:NSObject<NSApplicationDelegate>
@end
@implementation NameDialogReview
-(void)fillAndSave:(id)sender{
 NSWindow*window=[NSApp modalWindow];BOOL found=NO;
 for(NSView*view in[[window contentView]subviews])if([view isKindOfClass:[NSView class]]){
  for(NSView*field in[view subviews])if([field isKindOfClass:[NSTextField class]]&&[(NSTextField*)field isEditable]){[(NSTextField*)field setStringValue:@"Мой журнал — проверка"];found=YES;}
  if([view isKindOfClass:[NSTextField class]]&&[(NSTextField*)view isEditable]){[(NSTextField*)view setStringValue:@"Мой журнал — проверка"];found=YES;}
 }
 if(!found){fprintf(stderr,"Editable name field not found\n");exit(1);}
 [NSApp stopModalWithCode:NSAlertFirstButtonReturn];[NSApp postEvent:[NSEvent otherEventWithType:NSApplicationDefined location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0 context:nil subtype:0 data1:0 data2:0]atStart:YES];
}
-(void)applicationDidFinishLaunching:(NSNotification*)notification{
 NSString*folder=[NSTemporaryDirectory()stringByAppendingPathComponent:[[NSProcessInfo processInfo]globallyUniqueString]];[[NSFileManager defaultManager]createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:NULL];TestNamesPath=[[folder stringByAppendingPathComponent:@"Service-names.plist"]copy];
 NSTimer*timer=[NSTimer timerWithTimeInterval:.5 target:self selector:@selector(fillAndSave:)userInfo:nil repeats:NO];[[NSRunLoop currentRunLoop]addTimer:timer forMode:NSModalPanelRunLoopMode];
 NSCAssert(ALPromptServiceName(@"home.artemlab.voice-journal",@"Бортовой журнал"),@"Dialog save failed");NSCAssert([ALServiceName(@"home.artemlab.voice-journal",@"Fallback")isEqual:@"Мой журнал — проверка"],@"Saved name not resolved");NSCAssert([[[NSDictionary dictionaryWithContentsOfFile:TestNamesPath]allKeys]isEqual:[NSArray arrayWithObject:@"home.artemlab.voice-journal"]],@"Stable identity changed");[[NSFileManager defaultManager]removeItemAtPath:folder error:NULL];puts("NATIVE_RENAME_DIALOG_ROUNDTRIP_OK");[NSApp terminate:nil];
}
@end
int main(){NSAutoreleasePool*pool=[NSAutoreleasePool new];[NSApplication sharedApplication];NameDialogReview*review=[NameDialogReview new];[NSApp setDelegate:review];[NSApp run];[pool drain];return 0;}
