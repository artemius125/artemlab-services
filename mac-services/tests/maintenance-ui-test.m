#define main release_main
#include "../manager.m"
#import <ApplicationServices/ApplicationServices.h>
#undef main
@interface ReviewManager:Manager{int phase;}
@end
@implementation ReviewManager
-(void)applicationDidFinishLaunching:(NSNotification*)n{[super applicationDidFinishLaunching:n];[window setContentSize:NSMakeSize(1248,850)];phase=0;[NSTimer scheduledTimerWithTimeInterval:4 target:self selector:@selector(review:)userInfo:nil repeats:NO];}
-(void)checkStaticText:(NSView*)view{
 if([view isKindOfClass:[NSTextField class]]&&![(NSTextField*)view isEditable])NSCAssert(![(NSTextField*)view isSelectable]&&![view acceptsFirstResponder],@"Static label accepts a text cursor");
 for(NSView*child in[view subviews])[self checkStaticText:child];
}
-(void)captureView:(NSWindow*)win name:(NSString*)name{
 [self checkStaticText:[win contentView]];
 NSString*path=[@"/Users/artem/Developer/ArtemLab-unified-4/"stringByAppendingString:name];
 [[win contentView]setNeedsDisplay:YES];[win display];[win flushWindow];
 CGImageRef cg=CGWindowListCreateImage(CGRectNull,kCGWindowListOptionIncludingWindow,[win windowNumber],kCGWindowImageBoundsIgnoreFraming);
 if(cg){NSBitmapImageRep*screen=[[[NSBitmapImageRep alloc]initWithCGImage:cg]autorelease];NSData*png=[screen representationUsingType:NSPNGFileType properties:[NSDictionary dictionary]];[png writeToFile:path atomically:YES];[png writeToFile:[path stringByAppendingString:@".screen.png"]atomically:YES];CGImageRelease(cg);}
}
-(void)capture:(NSString*)name{
 NSCAssert([[window toolbar]isVisible]&&[mainMode window]==window,@"Navigation is detached from native toolbar");
 NSCAssert(NSEqualRects([serviceSplit frame],[[window contentView]bounds]),@"Unused strip above content");
 if([mainMode selectedSegment]==0){
  NSView*p=[workspace valueForKey:@"page"];FlowChart*cpu=[workspace valueForKey:@"cpuChart"],*ram=[workspace valueForKey:@"ramChart"],*traffic=[workspace valueForKey:@"chart"];
  if(cpu){NSCAssert(NSContainsRect([p bounds],[cpu frame]),@"CPU chart clipped");NSCAssert(NSContainsRect([p bounds],[ram frame]),@"RAM chart clipped");NSCAssert(!NSIntersectsRect([cpu frame],[ram frame]),@"Resource charts overlap");if(![traffic isHidden])NSCAssert(NSContainsRect([p bounds],[traffic frame]),@"Traffic chart clipped");for(NSView*child in[p subviews])NSCAssert(![child isKindOfClass:[NSScrollView class]],@"Overview must fit without an outer scroll view");}
 }else{
  NSTableView*r=[tunnelPane valueForKey:@"routeTable"];if([r numberOfRows]){NSRect last=[r rectOfRow:[r numberOfRows]-1];NSCAssert(NSMaxY(last)<=NSMaxY([r visibleRect])+1,@"Route is hidden below the viewport");}
 }
 CGFloat sidebar=[[[serviceSplit subviews]objectAtIndex:0]frame].size.width;
 if([mainMode selectedSegment]==1)NSCAssert(fabs([tunnelPane sidebarWidth]-sidebar)<1,@"Sidebar jumps between modes");
 if([mainMode selectedSegment]==1){NSTextField*usage=[tunnelPane valueForKey:@"resources"];NSLog(@"RESOURCE_LABEL %@ frame %@",[usage stringValue],NSStringFromRect([usage frame]));}
 [self captureView:window name:name];
 NSLog(@"LAYOUT_OK %@",name);
}
-(void)closeSheet:(id)sender{NSWindow*sheet=[tunnelPane valueForKey:@"editor"]?:[workspace valueForKey:@"settings"]?:editor;if(sheet)[self captureView:sheet name:phase==1?@"backup-settings.png":phase==4?@"new-service.png":@"tunnel-editor.png"];[NSApp stopModal];[NSApp postEvent:[NSEvent otherEventWithType:NSApplicationDefined location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0 context:nil subtype:0 data1:0 data2:0]atStart:YES];}
-(void)review:(id)sender{
 NSSegmentedControl*control=[workspace valueForKey:@"tabs"];
 if(phase==0){[self capture:@"overview.png"];[control setSelectedSegment:1];[workspace performSelector:@selector(selectTab:)withObject:nil];}
 else if(phase==1){[self capture:@"backups.png"];NSTimer*t=[NSTimer timerWithTimeInterval:1 target:self selector:@selector(closeSheet:)userInfo:nil repeats:NO];[[NSRunLoop currentRunLoop]addTimer:t forMode:NSModalPanelRunLoopMode];[workspace performSelector:@selector(showSettings)];}
 else if(phase==2){[control setSelectedSegment:2];[workspace performSelector:@selector(selectTab:)withObject:nil];}
 else if(phase==3){[self capture:@"logs.png"];[control setSelectedSegment:0];[workspace performSelector:@selector(selectTab:)withObject:nil];[window setContentSize:NSMakeSize(980,660)];}
 else if(phase==4){[self capture:@"compact.png"];NSMutableArray*testRows=[[services mutableCopy]autorelease];if([testRows count]){NSMutableDictionary*r=[[[testRows objectAtIndex:0]mutableCopy]autorelease];[r setObject:@"Бортовой журнал — длинное название службы для проверки переноса строк"forKey:@"display_name"];[testRows replaceObjectAtIndex:0 withObject:r];[services release];services=[testRows copy];[table reloadData];[table noteHeightOfRowsWithIndexesChanged:[NSIndexSet indexSetWithIndexesInRange:NSMakeRange(0,[services count])]];[workspace updateHeader];[self capture:@"wrapped-sidebar.png"];}NSTimer*t=[NSTimer timerWithTimeInterval:1 target:self selector:@selector(closeSheet:)userInfo:nil repeats:NO];[[NSRunLoop currentRunLoop]addTimer:t forMode:NSModalPanelRunLoopMode];[self showCreate:nil];}
 else if(phase==5){[mainMode setSelectedSegment:1];[self changeMode:nil];}
 else if(phase==6){[self capture:@"tunnels.png"];NSTimer*t=[NSTimer timerWithTimeInterval:1 target:self selector:@selector(closeSheet:)userInfo:nil repeats:NO];[[NSRunLoop currentRunLoop]addTimer:t forMode:NSModalPanelRunLoopMode];[tunnelPane showEditor:YES];}
 else if(phase==7){NSTableView*profilesTable=[tunnelPane valueForKey:@"table"];[profilesTable selectRowIndexes:[NSIndexSet indexSetWithIndex:1]byExtendingSelection:NO];}
 else if(phase==8){[self capture:@"tunnels-group.png"];NSSegmentedControl*history=[tunnelPane valueForKey:@"analyticsTabs"];[history setSelectedSegment:1];NSPopUpButton*range=[tunnelPane valueForKey:@"historyPeriod"];[range selectItemAtIndex:1];[tunnelPane performSelector:@selector(historyChanged:)withObject:history];}
 else if(phase==9){[self capture:@"tunnels-events.png"];[mainMode setSelectedSegment:0];[self changeMode:nil];[table selectRowIndexes:[NSIndexSet indexSetWithIndex:3]byExtendingSelection:NO];}
 else if(phase==10){[self capture:@"system.png"];[table selectRowIndexes:[NSIndexSet indexSetWithIndex:0]byExtendingSelection:NO];[control setSelectedSegment:2];[workspace performSelector:@selector(selectTab:)withObject:nil];}
 else if(phase==11){[self capture:@"logs-compact.png"];[NSApp terminate:nil];return;}
 else{[NSApp terminate:nil];return;}
 phase++;[NSTimer scheduledTimerWithTimeInterval:2 target:self selector:@selector(review:)userInfo:nil repeats:NO];
}
@end
int main(){NSAutoreleasePool*p=[NSAutoreleasePool new];[NSApplication sharedApplication];ReviewManager*m=[ReviewManager new];[NSApp setDelegate:m];[NSApp run];[m release];[p drain];return 0;}
