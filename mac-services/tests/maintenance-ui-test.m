#define main release_main
#include "../manager.m"
#import <ApplicationServices/ApplicationServices.h>
#undef main
@interface ReviewApplication:NSApplication
@end
@implementation ReviewApplication
-(void)reportException:(NSException*)exception {
 NSLog(@"REVIEW_FAILED %@", [exception reason]);
 exit(1);
}
@end
@interface ReviewManager:Manager{int phase;}
@end
@implementation ReviewManager
-(void)readStatus:(id)sender {
 if (![[[NSProcessInfo processInfo] arguments] containsObject:@"--sidebar-review"]) {
   [super readStatus:sender];
   return;
 }
 NSAutoreleasePool *pool=[NSAutoreleasePool new];
 NSMutableArray *rows=[NSMutableArray array];
 for (NSArray *pair in [NSArray arrayWithObjects:
      [NSArray arrayWithObjects:@"voice-journal",@"Бортовой журнал",@"application",nil],
      [NSArray arrayWithObjects:@"repovault",@"RepoVault",@"application",nil],
      [NSArray arrayWithObjects:@"cooling",@"Охлаждение Mac mini",@"system",nil],
      [NSArray arrayWithObjects:@"personal-apps-backup",@"Резервное копирование",@"system",nil],nil]) {
   [rows addObject:[NSDictionary dictionaryWithObjectsAndKeys:
      [@"home.artemlab." stringByAppendingString:[pair objectAtIndex:0]],@"label",
      [pair objectAtIndex:1],@"display_name",[pair objectAtIndex:2],@"role",nil]];
 }
 [rows addObject:[NSDictionary dictionaryWithObjectsAndKeys:
    @"home.artemlab.task-tracker",@"label",@"Task Tracker",@"display_name",@"application",@"role",
    [NSNumber numberWithBool:YES],@"orphaned",[NSNumber numberWithBool:YES],@"removable",
    @"18.11.2026 09:00",@"last_backup",nil]];
 NSDictionary *result=[NSDictionary dictionaryWithObjectsAndKeys:
     [NSNumber numberWithBool:YES],@"ok",rows,@"services",
     [NSNumber numberWithDouble:[[NSDate date] timeIntervalSince1970]],@"updated",nil];
 [self performSelectorOnMainThread:@selector(statusFinished:) withObject:result waitUntilDone:YES];
 [pool drain];
}
-(void)applicationDidFinishLaunching:(NSNotification*)n{[super applicationDidFinishLaunching:n];[window setContentSize:NSMakeSize(1248,850)];phase=0;if([[[NSProcessInfo processInfo]arguments]containsObject:@"--sidebar-review"]){phase=14;[window setContentSize:NSMakeSize(980,660)];}[NSTimer scheduledTimerWithTimeInterval:4 target:self selector:@selector(review:)userInfo:nil repeats:NO];}
-(void)checkStaticText:(NSView*)view{
 if([view isKindOfClass:[NSTextField class]]&&![(NSTextField*)view isEditable])NSCAssert(![(NSTextField*)view isSelectable]&&![view acceptsFirstResponder],@"Static label accepts a text cursor");
 for(NSView*child in[view subviews])[self checkStaticText:child];
}
-(void)captureView:(NSWindow*)win name:(NSString*)name{
 [self checkStaticText:[win contentView]];
 NSString*output=[[[NSProcessInfo processInfo]environment]objectForKey:@"ARTEMLAB_REVIEW_OUTPUT"]?:@"/Users/artem/Developer/ArtemLab-unified-4";NSString*path=[output stringByAppendingPathComponent:name];
 [[win contentView]setNeedsDisplay:YES];[win display];[win flushWindow];
 CGImageRef cg=CGWindowListCreateImage(CGRectNull,kCGWindowListOptionIncludingWindow,[win windowNumber],kCGWindowImageBoundsIgnoreFraming);
 if(cg){NSBitmapImageRep*screen=[[[NSBitmapImageRep alloc]initWithCGImage:cg]autorelease];NSData*png=[screen representationUsingType:NSPNGFileType properties:[NSDictionary dictionary]];[png writeToFile:path atomically:YES];[png writeToFile:[path stringByAppendingString:@".screen.png"]atomically:YES];CGImageRelease(cg);}
}
-(void)capture:(NSString*)name{
 NSCAssert([window toolbar]==nil&&[mainMode superview]==navigation,@"Navigation is detached from sidebar");
 if ([[[NSProcessInfo processInfo] arguments] containsObject:@"--sidebar-review"]) {
   NSCAssert([mainMode segmentCount]==3,@"Three navigation sections required");
   if ([mainMode selectedSegment]!=1) {
     NSCAssert([services count]==([mainMode selectedSegment]==0?3:2),@"Missing or mixed service rows");
     for (NSDictionary *row in services)
       NSCAssert(([[row objectForKey:@"role"] isEqual:@"application"]) == ([mainMode selectedSegment]==0), @"Incorrect navigation role");
   }
   for (NSInteger i=0;i<3;i++) {
     NSDictionary *attrs=[NSDictionary dictionaryWithObject:[[mainMode cell] font] forKey:NSFontAttributeName];
     NSCAssert([[mainMode labelForSegment:i] sizeWithAttributes:attrs].width <= [mainMode widthForSegment:i]-4, @"Navigation segment title clipped");
   }
 }
 NSView*activeSidebar=[mainMode selectedSegment]==1?[[[(NSSplitView*)[tunnelPane valueForKey:@"split"]subviews]objectAtIndex:0]retain]:[[[(NSSplitView*)serviceSplit subviews]objectAtIndex:0]retain];
 NSCAssert([navigation superview]==activeSidebar,@"Navigation belongs to the wrong sidebar");NSCAssert(NSContainsRect([navigation bounds],[mainMode frame]),@"Mode switch exceeds its sidebar");NSCAssert(NSMinX([mainMode frame])>=8&&NSMaxX([mainMode frame])<=[navigation bounds].size.width-8,@"Mode switch bezel touches sidebar edge");[activeSidebar release];
 NSCAssert(fabs([navigation bounds].size.width-[[navigation superview]bounds].size.width)<.5,@"Navigation exceeds sidebar");NSTextField*brand=[navigation valueForKey:@"brand"];NSCAssert([[brand stringValue]sizeWithAttributes:[NSDictionary dictionaryWithObject:[brand font]forKey:NSFontAttributeName]].width<=[brand bounds].size.width-8,@"Sidebar title is clipped");NSCAssert(![[brand cell]wraps],@"Sidebar title wraps into a clipped second line");
 NSCAssert(NSEqualRects([serviceSplit frame],[[window contentView]bounds]),@"Unused strip above content");
 if([mainMode selectedSegment]!=1){
  NSView*p=[workspace valueForKey:@"page"];FlowChart*cpu=[workspace valueForKey:@"cpuChart"],*ram=[workspace valueForKey:@"ramChart"],*traffic=[workspace valueForKey:@"chart"];
  if(cpu){NSCAssert(NSContainsRect([p bounds],[cpu frame]),@"CPU chart clipped");NSCAssert(NSContainsRect([p bounds],[ram frame]),@"RAM chart clipped");NSCAssert(!NSIntersectsRect([cpu frame],[ram frame]),@"Resource charts overlap");if(![traffic isHidden])NSCAssert(NSContainsRect([p bounds],[traffic frame]),@"Traffic chart clipped");for(NSView*child in[p subviews])NSCAssert(![child isKindOfClass:[NSScrollView class]],@"Overview must fit without an outer scroll view");}
 }else{
  NSView*sidebar=[navigation superview];NSView*addRemove=[tunnelPane valueForKey:@"listButtons"];for(NSView*v in[sidebar subviews])if([v isKindOfClass:[NSButton class]]&&[(NSButton*)v tag]==7){NSCAssert(NSContainsRect([sidebar bounds],[v frame]),@"Accounts button exceeds sidebar");NSCAssert(!NSIntersectsRect([v frame],[addRemove frame]),@"Accounts overlaps add/remove");}
  NSTableView*r=[tunnelPane valueForKey:@"routeTable"];NSCAssert([r numberOfRows]<=1,@"A publication contains multiple services");if(![[r enclosingScrollView]isHidden]&&[r numberOfRows]){NSRect last=[r rectOfRow:[r numberOfRows]-1];NSCAssert(NSMaxY(last)<=NSMaxY([r visibleRect])+1,@"Route is hidden below the viewport");}
 }

 if([mainMode selectedSegment]==1)NSCAssert(fabs([tunnelPane sidebarWidth]-[navigation bounds].size.width)<1,@"Header does not follow tunnel sidebar");
 if([mainMode selectedSegment]==1){NSTextField*usage=[tunnelPane valueForKey:@"resources"];NSLog(@"RESOURCE_LABEL %@ frame %@",[usage stringValue],NSStringFromRect([usage frame]));}
 [self captureView:window name:name];
 NSLog(@"LAYOUT_OK %@",name);
}
-(void)closeSheet:(id)sender{NSWindow*sheet=[tunnelPane valueForKey:@"editor"]?:[workspace valueForKey:@"settings"]?:editor;if(editor)[self toggleEditorAdvanced:nil];if(sheet)[self captureView:sheet name:phase==1?@"backup-settings.png":phase==4?@"new-service.png":@"tunnel-editor.png"];if(editor){for(NSView*child in[editorAdvanced subviews])if([child isKindOfClass:[NSTabView class]]){NSTabView*tab=(NSTabView*)child;int i=0;for(NSTabViewItem*item in[tab tabViewItems]){[tab selectTabViewItem:item];for(NSView*v in[[item view]subviews])if(!NSContainsRect([[item view]bounds],[v frame])){NSLog(@"CLIPPED %@ %@ in %@ tab %@",[v class],NSStringFromRect([v frame]),NSStringFromRect([[item view]bounds]),[item label]);exit(1);}[self captureView:editor name:[NSString stringWithFormat:@"service-settings-%d.png",i++]];}}}[NSApp stopModal];[NSApp postEvent:[NSEvent otherEventWithType:NSApplicationDefined location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0 context:nil subtype:0 data1:0 data2:0]atStart:YES];}
-(void)closeAccountAlert:(id)sender{NSWindow*modal=[NSApp modalWindow];if(modal){CGImageRef cg=CGWindowListCreateImage(CGRectNull,kCGWindowListOptionIncludingWindow,[modal windowNumber],kCGWindowImageBoundsIgnoreFraming);if(cg){NSBitmapImageRep*rep=[[[NSBitmapImageRep alloc]initWithCGImage:cg]autorelease];[[rep representationUsingType:NSPNGFileType properties:[NSDictionary dictionary]]writeToFile:[@"/Users/artem/Developer/ArtemLab-unified-4/"stringByAppendingString:phase==12?@"accounts-5.png":@"account-settings-5.png"]atomically:YES];CGImageRelease(cg);}}[NSApp stopModalWithCode:NSAlertSecondButtonReturn];[NSApp postEvent:[NSEvent otherEventWithType:NSApplicationDefined location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0 context:nil subtype:0 data1:0 data2:0]atStart:YES];}
-(void)reviewAccountInEditor:(id)sender{NSTimer*t=[NSTimer timerWithTimeInterval:1 target:self selector:@selector(closeAccountAlert:)userInfo:nil repeats:NO];[[NSRunLoop currentRunLoop]addTimer:t forMode:NSModalPanelRunLoopMode];[tunnelPane performSelector:@selector(accountSettings:)withObject:nil];[NSApp stopModal];[NSApp postEvent:[NSEvent otherEventWithType:NSApplicationDefined location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0 context:nil subtype:0 data1:0 data2:0]atStart:YES];}
-(void)checkEditorPort:(id)sender {
 NSView *content=[editor contentView];
 NSCAssert([editorAdvanced isHidden] && [editPort superview]==content, @"Port must be on the main form");
 [editPort setStringValue:@"19092"];
 for (int i=0; i<3; i++) {
   NSRect port=[editPort frame];
   NSCAssert(NSContainsRect([content bounds],port), @"Port outside editor");
   for (NSView *view in [content subviews])
     if (view!=editPort && ![view isHidden])
       NSCAssert(!NSIntersectsRect(port,[view frame]), @"Port overlaps another control");
   NSCAssert(NSMaxY(port)<NSMinY([editProgram frame]) && NSMinY(port)>NSMaxY([editDirectory frame]), @"Port row misplaced");
   NSCAssert([[editPort stringValue] isEqual:@"19092"], @"Port lost while resizing");
   if (i<2) [self toggleEditorAdvanced:nil];
 }
 [self cancelEditor:nil];
 [NSApp postEvent:[NSEvent otherEventWithType:NSApplicationDefined location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0 context:nil subtype:0 data1:0 data2:0] atStart:YES];
}
-(void)review:(id)sender{
 if ([[[NSProcessInfo processInfo] arguments] containsObject:@"--port-review"]) {
   for (int edit=0; edit<2; edit++) {
     NSTimer *timer=[NSTimer timerWithTimeInterval:.2 target:self selector:@selector(checkEditorPort:) userInfo:nil repeats:NO];
     [[NSRunLoop currentRunLoop] addTimer:timer forMode:NSModalPanelRunLoopMode];
     [self showEditor:edit ? @"home.artemlab.user.00000000-0000-4000-8000-000000000000" : nil];
   }
   NSLog(@"PORT_EDITOR_OK");
   [NSApp terminate:nil];
   return;
 }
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
 else if(phase==9){[self capture:@"tunnels-events.png"];[mainMode setSelectedSegment:2];[self changeMode:nil];[table selectRowIndexes:[NSIndexSet indexSetWithIndex:0]byExtendingSelection:NO];}
 else if(phase==10){[self capture:@"system.png"];[table selectRowIndexes:[NSIndexSet indexSetWithIndex:0]byExtendingSelection:NO];[control setSelectedSegment:2];[workspace performSelector:@selector(selectTab:)withObject:nil];}
 else if(phase==11){[self capture:@"logs-compact.png"];}
 else if(phase==12){[mainMode setSelectedSegment:1];[self changeMode:nil];NSTimer*t=[NSTimer timerWithTimeInterval:1 target:self selector:@selector(closeAccountAlert:)userInfo:nil repeats:NO];[[NSRunLoop currentRunLoop]addTimer:t forMode:NSModalPanelRunLoopMode];[tunnelPane performSelector:@selector(manageAccounts:)withObject:nil];}
 else if(phase==13){NSTimer*t=[NSTimer timerWithTimeInterval:1 target:self selector:@selector(reviewAccountInEditor:)userInfo:nil repeats:NO];[[NSRunLoop currentRunLoop]addTimer:t forMode:NSModalPanelRunLoopMode];[tunnelPane showEditor:YES];}
 else if(phase==14){for(int mode=0;mode<3;mode++){[mainMode setSelectedSegment:mode];[self changeMode:nil];NSSplitView*active=mode==1?(NSSplitView*)[tunnelPane valueForKey:@"split"]:(NSSplitView*)serviceSplit;CGFloat widths[]={190,230,310};for(int i=0;i<3;i++){[active setPosition:widths[i]ofDividerAtIndex:0];[self capture:[NSString stringWithFormat:@"sidebar-%d-%d.png",mode,(int)widths[i]]];}}[mainMode setSelectedSegment:0];[self changeMode:nil];[(NSSplitView*)serviceSplit setPosition:250 ofDividerAtIndex:0];
 for (NSUInteger i=0;i<[services count];i++) if ([[[services objectAtIndex:i]objectForKey:@"orphaned"]boolValue]) {
   [table selectRowIndexes:[NSIndexSet indexSetWithIndex:i] byExtendingSelection:NO];
   [workspace selectService];
   NSCAssert([control selectedSegment]==1&&![control isEnabledForSegment:0]&&![control isEnabledForSegment:2],@"Orphan must open Copies only");
   NSCAssert(![[(NSButton*)[workspace valueForKey:@"runButton"]cell]isEnabled],@"Orphan start control must be disabled");
   NSCAssert([serviceActions isEnabledForSegment:1],@"Orphan remove control must be enabled");
   NSCAssert([[[workspace valueForKey:@"resources"]stringValue]rangeOfString:@"18.11.2026 09:00"].location!=NSNotFound,@"Last backup date is missing");
   [self capture:@"orphan-backups.png"];
   break;
 }
 [NSApp terminate:nil];return;}
 else{[NSApp terminate:nil];return;}
 phase++;[NSTimer scheduledTimerWithTimeInterval:2 target:self selector:@selector(review:)userInfo:nil repeats:NO];
}
@end
int main(){NSAutoreleasePool*p=[NSAutoreleasePool new];[ReviewApplication sharedApplication];ReviewManager*m=[ReviewManager new];[NSApp setDelegate:m];[NSApp run];[m release];[p drain];return 0;}
