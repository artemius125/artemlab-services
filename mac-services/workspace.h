#import <Cocoa/Cocoa.h>
@protocol WorkspaceOwner
-(NSDictionary*)workspaceSelection;
-(NSArray*)workspaceServices;
-(void)workspaceAction:(NSInteger)tag;
-(void)workspaceRefresh;-(void)workspaceCreateTunnel;
-(void)workspaceOpenTunnels:(NSString*)identity;
@end
@interface FlowChart:NSView{NSArray *points;BOOL bars,singleSeries;NSString *caption;double rangeStart,rangeEnd,unitScale;NSTrackingArea*tracking;BOOL hovering;NSPoint cursor;}
-(void)setPoints:(NSArray*)data bars:(BOOL)b caption:(NSString*)text;
-(void)setResourceMode;
-(void)setRangeStart:(double)start end:(double)end;
@end
@interface Workspace:NSObject <NSTableViewDataSource,NSTableViewDelegate,NSTextFieldDelegate>{
 id<WorkspaceOwner>owner;NSView *content,*page;NSSegmentedControl *tabs;NSTextField *resources;FlowChart*cpuChart,*ramChart;
 NSTextField *heading,*summary,*feedback,*connection,*metrics,*backupInfo;NSButton *runButton,*autoButton,*tunnelAutoButton,*connectButton,*openButton;NSPopUpButton *period,*logFilter;NSSearchField *search;NSScrollView *textScroll,*listScroll;NSTextView *text;NSTableView *list;FlowChart *chart;NSArray *rows,*publications;NSDictionary *lastBackup,*finderPaths;NSString *label,*localURL;NSOperationQueue *operations;BOOL busy,mutation;NSUInteger revision;NSWindow *settings;NSButton *policyEnabled,*policyArchiveOrphaned;NSPopUpButton *policyInterval,*policyRetention;NSTextField *policyPath,*policyLimit;NSTimer *searchTimer;
}
-(NSButton*)toolButton:(NSInteger)tag;
-(void)build;-(void)rebuild;-(void)showSettings;-(void)request:(NSString*)action params:(NSDictionary*)params mutating:(BOOL)mutating;
-(id)initWithOwner:(id<WorkspaceOwner>)delegate;
-(NSView*)view;
-(void)selectService;
-(void)updateHeader;
-(void)reload:(id)sender;
-(void)tick:(id)sender;
-(void)layout;
-(void)capturePreview:(NSString*)path;
@end
