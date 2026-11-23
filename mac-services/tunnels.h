#import <Cocoa/Cocoa.h>
NSDictionary *ALRemoveTunnel(NSDictionary *publication);
NSArray *ALRegisteredPublications(void);
@class FlowChart,ALEventSource;
@interface TunnelPane:NSObject<NSTableViewDataSource,NSTableViewDelegate,NSSplitViewDelegate>{
 ALEventSource *stateEvents;
 NSDictionary *transportResources;
 NSView*content,*detail;NSSplitView*split;NSTableView*table;NSArray*profiles;NSDictionary*states;NSTextField*resources,*title,*state,*target,*addresses,*feedback,*agentStatus;NSButton*connect,*edit;NSSegmentedControl*listButtons;NSOperationQueue*operations;BOOL working;NSString*selection;
 NSTableView*routeTable;NSScrollView*routeScroll,*eventScroll;NSTextView*eventText;NSArray*routeRows;NSTextField*routeHeading,*trafficSummary;NSSegmentedControl*analyticsTabs;NSPopUpButton*historyPeriod;FlowChart*trafficChart;NSBox*divider;BOOL reading,reloadingProfiles;NSTimeInterval lastAnalytics;NSString*analyticsID;NSInteger analyticsHours;
 NSWindow*editor;NSTextField*editName,*editPort,*editUsers;NSPopUpButton*editAccess,*editAuth,*editMinutes,*editService,*editAccount;NSSecureTextField*editToken;NSButton*editTimed;NSString*editingID,*pendingIdentity,*originIdentity;NSDictionary*newService;NSTextField*editorError;
}
-(void)renameSelected:(id)sender;
-(void)setSidebarWidth:(CGFloat)width;-(CGFloat)sidebarWidth;
-(void)showEditor:(BOOL)creating;-(void)createForService:(NSDictionary*)service;
-(id)init;-(NSView*)view;-(void)selectProfile:(NSString*)identity;-(void)refresh:(id)sender;-(void)layout;
@end
