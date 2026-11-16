#import <Cocoa/Cocoa.h>
@protocol WorkspaceOwner
-(NSDictionary*)workspaceSelection;
-(NSArray*)workspaceServices;
-(void)workspaceAction:(NSInteger)tag;
-(void)workspaceRefresh;
@end
@interface FlowChart:NSView{NSArray *points;BOOL bars;NSString *caption;double rangeStart,rangeEnd;}
-(void)setPoints:(NSArray*)data bars:(BOOL)b caption:(NSString*)text;
-(void)setRangeStart:(double)start end:(double)end;
@end
@interface Workspace:NSObject <NSTableViewDataSource,NSTableViewDelegate,NSTextFieldDelegate>{
 id<WorkspaceOwner>owner;NSView *content,*page;NSSegmentedControl *tabs;NSTextField *heading,*summary,*feedback,*connection,*metrics,*backupInfo;NSButton *runButton,*autoButton,*connectButton,*openButton,*detailsButton;NSPopUpButton *period,*logFilter;NSSearchField *search;NSScrollView *textScroll,*listScroll;NSTextView *text;NSTableView *list;FlowChart *chart;NSArray *rows,*publications;NSDictionary *lastBackup;NSString *label;NSOperationQueue *operations;BOOL busy,mutation;NSUInteger revision;NSWindow *settings;NSButton *policyEnabled;NSPopUpButton *policyInterval,*policyRetention;NSTextField *policyPath;NSTimer *searchTimer;
}
-(NSButton*)toolButton:(NSInteger)tag;
-(void)build;-(void)rebuild;-(void)showSettings;-(void)request:(NSString*)action params:(NSDictionary*)params mutating:(BOOL)mutating;
-(id)initWithOwner:(id<WorkspaceOwner>)delegate;
-(NSView*)view;
-(void)selectService;
-(void)updateHeader;
-(void)reload:(id)sender;
-(void)layout;
-(void)capturePreview:(NSString*)path;
@end
