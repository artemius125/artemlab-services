#import <Cocoa/Cocoa.h>
@class FlowChart;
@interface TunnelPane:NSObject<NSTableViewDataSource,NSTableViewDelegate,NSSplitViewDelegate>{
 NSView*content,*detail;NSSplitView*split;NSTableView*table;NSArray*profiles;NSDictionary*states;NSTextField*resources,*title,*state,*target,*addresses,*feedback,*agentStatus;NSButton*connect,*edit;NSSegmentedControl*listButtons;NSOperationQueue*operations;BOOL working;NSString*selection;
 NSTableView*routeTable;NSScrollView*routeScroll,*eventScroll;NSTextView*eventText;NSArray*routeRows;NSTextField*routeHeading,*trafficSummary;NSSegmentedControl*analyticsTabs;NSPopUpButton*historyPeriod;FlowChart*trafficChart;NSBox*divider;BOOL reading,reloadingProfiles;NSTimeInterval lastAnalytics;NSString*analyticsID;NSInteger analyticsHours;
 NSWindow*editor;NSTextField*editName,*editPort,*editUsers;NSPopUpButton*editAccess,*editAuth,*editMinutes;NSSecureTextField*editToken;NSButton*editAutomatic,*editTimed;NSString*editingID,*pendingIdentity,*originIdentity;NSTextField*editorError;
}
-(void)setSidebarWidth:(CGFloat)width;-(CGFloat)sidebarWidth;
-(void)showEditor:(BOOL)creating;
-(id)init;-(NSView*)view;-(void)selectProfile:(NSString*)identity;-(void)refresh:(id)sender;-(void)layout;
@end
