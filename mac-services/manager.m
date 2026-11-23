#import "event_source.h"
#import "metrics_client.h"
#import "control_shared.h"
#import "service_name_dialog.h"
#import "status_cell.h"
#import "tunnels.h"
#import "workspace.h"
#import <Cocoa/Cocoa.h>
#include <sys/stat.h>
static NSString *Root;
static BOOL ALApplicationLabel(NSString *label) {
  if ([label isEqual:@"home.artemlab.voice-journal"] ||
      [label isEqual:@"home.artemlab.task-tracker"] ||
      [label isEqual:@"home.artemlab.repovault"])
    return YES;
  NSString *prefix = @"home.artemlab.user.";
  return [label hasPrefix:prefix] &&
      DeskOperationIDValid([label substringFromIndex:[prefix length]]);
}

static NSString *ALServiceCommand(NSString *action, NSString *label, BOOL graphical) {
  // All labels used in shell commands are restricted to the managed identifier alphabet.
  NSCharacterSet *invalid = [[NSCharacterSet
      characterSetWithCharactersInString:@"abcdefghijklmnopqrstuvwxyz0123456789.-"] invertedSet];
  if (![label length] || [label rangeOfCharacterFromSet:invalid].location != NSNotFound)
    return @"Недопустимый идентификатор службы.";
  NSString *helper = @"/usr/local/libexec/artemlab-services";
  NSTask *task = [[[NSTask alloc] init] autorelease];
  if (graphical) {
    NSString *script = [NSString stringWithFormat:
        @"do shell script \"%@ %@ %@\" with administrator privileges", helper, action, label];
    [task setLaunchPath:@"/usr/bin/osascript"];
    [task setArguments:[NSArray arrayWithObjects:@"-e", script, nil]];
  } else {
    [task setLaunchPath:@"/usr/bin/sudo"];
    [task setArguments:[NSArray arrayWithObjects:helper, action, label, nil]];
  }
  NSPipe *errors = [NSPipe pipe];
  if (graphical) {
    [task setStandardOutput:[NSFileHandle fileHandleWithNullDevice]];
    [task setStandardError:errors];
  }
  [task launch];
  NSData *details = graphical ? [[errors fileHandleForReading] readDataToEndOfFile] : nil;
  [task waitUntilExit];
  if ([task terminationStatus] == 0)
    return nil;
  NSString *message = details ? [[[NSString alloc] initWithData:details encoding:NSUTF8StringEncoding] autorelease] : nil;
  return [message length] ? message : @"Системная команда не завершилась.";
}

static NSString *ALDeleteApplication(NSString *label, BOOL graphical) {
  if (!ALApplicationLabel(label))
    return @"Выбранную службу нельзя удалить.";
  NSString *preflight = ALServiceCommand(@"remove-preflight", label, graphical);
  if (preflight)
    return preflight;
  NSArray *publications = ALRegisteredPublications();
  if (!publications)
    return @"Не удалось прочитать список туннелей.";
  for (NSDictionary *publication in publications) {
    if (![[publication objectForKey:@"serviceLabel"] isEqual:label])
      continue;
    NSDictionary *result = ALRemoveTunnel(publication);
    if (![[result objectForKey:@"ok"] boolValue])
      return [result objectForKey:@"message"] ?: @"Не удалось удалить связанный туннель.";
  }
  return ALServiceCommand(@"remove", label, graphical);
}

static NSTextField *Text(NSString *s, NSRect r, CGFloat size) {
  NSTextField *f = [[[NSTextField alloc] initWithFrame:r] autorelease];
  [f setStringValue:s ?: @""];
  [f setEditable:NO];
  [f setSelectable:NO];
  [[f cell] setScrollable:NO];
  [f setBordered:NO];
  [f setDrawsBackground:NO];
  [f setFont:[NSFont systemFontOfSize:size]];
  return f;
}
// The header belongs to the active sidebar, never to a window-level overlay.
@interface ALNavigationView : NSView {
  NSSegmentedControl *mode;
  NSTextField *brand;
}
- (void)configure:(NSSegmentedControl *)control heading:(NSTextField *)heading;
- (void)layoutControls;
@end
@implementation ALNavigationView
- (void)configure:(NSSegmentedControl *)control heading:(NSTextField *)heading {
  mode = control;
  brand = heading;
  [[brand cell] setWraps:NO];
  [[brand cell] setLineBreakMode:NSLineBreakByClipping];
  [self addSubview:brand];
  [self addSubview:mode];
  [self layoutControls];
}
- (void)setFrameSize:(NSSize)size {
  [super setFrameSize:size];
  [self layoutControls];
}
- (void)layoutControls {
  if (!mode)
    return;
  CGFloat width = [self bounds].size.width, available = MAX(140, width - 20);
  NSInteger count = [mode segmentCount];
  CGFloat fontSizeForMode = 10.0;
  [[mode cell] setFont:[NSFont systemFontOfSize:fontSizeForMode]];
  NSDictionary *attributes = [NSDictionary dictionaryWithObject:[[mode cell] font]
                                                          forKey:NSFontAttributeName];
  CGFloat needed = 0;
  for (NSInteger index = 0; index < count; index++)
    needed += ceil([[mode labelForSegment:index] sizeWithAttributes:attributes].width) + 4;
  CGFloat extra = MAX(0, floor((available - 12 - needed) / count));
  for (NSInteger index = 0; index < count; index++)
    [mode setWidth:ceil([[mode labelForSegment:index] sizeWithAttributes:attributes].width) + 4 + extra
        forSegment:index];
  [mode sizeToFit];
  NSRect frame = [mode frame];
  frame.origin = NSMakePoint(floor((width - frame.size.width) / 2), 9);
  [mode setFrame:frame];
  CGFloat fontSize = 18;
  while (fontSize > 13 &&
         [[brand stringValue]
             sizeWithAttributes:
                 [NSDictionary
                     dictionaryWithObject:[NSFont boldSystemFontOfSize:fontSize]
                                   forKey:NSFontAttributeName]]
                 .width > width - 40)
    fontSize--;
  [brand setFont:[NSFont boldSystemFontOfSize:fontSize]];
  [brand setFrame:NSMakeRect(14, 44, MAX(100, width - 28), 28)];
  [self setNeedsDisplay:YES];
}
@end
@interface Manager
    : NSObject <WorkspaceOwner, NSApplicationDelegate, NSWindowDelegate,
                NSTableViewDataSource, NSTableViewDelegate, NSSplitViewDelegate> {
  NSSegmentedControl *mainMode;
  NSView *serviceSplit, *navigation;
  TunnelPane *tunnelPane;
  NSWindow *window;
  NSTableView *table;
  NSArray *services;
  Workspace *workspace;
  NSOperationQueue *operations;
  BOOL refreshing, changing, reloadingTable;
  NSTimeInterval statusUpdated;
  BOOL statusForced, pendingStatusRefresh;
  ALEventSource *statusEvents;
  NSTextField *status;
  NSWindow *editor;
  NSTextField *editName, *editProgram, *editDirectory, *editPort;
  NSPopUpButton *editRuntime, *editProtocol, *editExecutionAccount;
  NSTextView *editArgs, *editEnvironment, *editDependencies, *editConnections;
  NSTextField *editInterpreter, *editRequirements, *editDataDirectory, *editCA;
  BOOL preparing;
  NSButton *editAuto, *editKeep, *advancedButton, *editPublish;
  NSView *editorAdvanced;
  NSString *editingID, *pendingServiceSelection, *pendingNewTunnel;
  NSSegmentedControl *serviceActions;
  NSString *tabSelection[3];
  NSDictionary *lastStatus;
  NSInteger displayedMode;
}
- (void)layoutNavigation;
- (NSDictionary *)selected;
- (void)changeMode:(id)sender;
- (void)statusFinished:(NSDictionary *)result;
- (void)action:(id)sender;
- (void)showCreate:(id)sender;
- (void)showEditor:(NSString *)label;
- (void)refresh:(id)sender;
- (void)render;
- (void)notice:(NSString *)title text:(NSString *)body;
@end
@implementation Manager
- (NSButton *)button:(NSString *)title
               frame:(NSRect)r
                 tag:(NSInteger)tag
                view:(NSView *)v {
  NSButton *b = [[[NSButton alloc] initWithFrame:r] autorelease];
  [b setTitle:title];
  [b setBezelStyle:NSRoundedBezelStyle];
  [b setTag:tag];
  [b setTarget:self];
  [b setAction:@selector(action:)];
  [v addSubview:b];
  return b;
}
- (void)applicationDidFinishLaunching:(NSNotification *)n {
  [[NSNotificationCenter defaultCenter]
      addObserver:self
         selector:@selector(showLinkedService:)
             name:@"ArtemLabShowService"
           object:nil];
  Root = [[NSHomeDirectory() stringByAppendingPathComponent:@"Servers"] copy];
  if ([[[NSProcessInfo processInfo] arguments]
          containsObject:@"--authorize-control"]) {
    BOOL ok = DeskEnsureControl();
    NSDictionary *engine = ALEngineStatus();
    ok = ok && [[engine objectForKey:@"agent_pid"] intValue] > 0 &&
         [[engine objectForKey:@"updated"] doubleValue] > [[NSDate date] timeIntervalSince1970] - 90;
    if (ok) {
      NSDictionary *r =
          DeskSendControlWait([NSDictionary dictionaryWithObject:@"refresh"
                                                          forKey:@"action"]);
      ok = [[r objectForKey:@"ok"] boolValue];
    }
    NSString *path = [NSHomeDirectory()
        stringByAppendingPathComponent:@"Library/Application Support/CloudPub "
                                       @"Desk/ControlAuthorization.plist"];
    [[NSDictionary dictionaryWithObject:[NSNumber numberWithBool:ok]
                                 forKey:@"ready"] writeToFile:path
                                                   atomically:YES];
    chmod([path fileSystemRepresentation], 0600);
    [NSApp terminate:nil];
    return;
  }

  CGFloat savedSidebar = [[NSUserDefaults standardUserDefaults]
      doubleForKey:@"ArtemLabSidebarWidth"];
  if (savedSidebar <= 0)
    savedSidebar = 250;
  savedSidebar = MAX(savedSidebar,230);
  services = [NSArray new];
  operations = [NSOperationQueue new];
  [operations setMaxConcurrentOperationCount:1];
  NSMenu *menu = [[[NSMenu alloc] initWithTitle:@""] autorelease];
  NSMenuItem *item = [[[NSMenuItem alloc] initWithTitle:@"Сервисы ArtemLab"
                                                 action:NULL
                                          keyEquivalent:@""] autorelease];
  NSMenu *appMenu =
      [[[NSMenu alloc] initWithTitle:@"Сервисы ArtemLab"] autorelease];
  [appMenu addItemWithTitle:@"О программе"
                     action:@selector(orderFrontStandardAboutPanel:)
              keyEquivalent:@""];
  [appMenu addItem:[NSMenuItem separatorItem]];
  [appMenu addItemWithTitle:@"Завершить"
                     action:@selector(terminate:)
              keyEquivalent:@"q"];
  [item setSubmenu:appMenu];
  [menu addItem:item];
  NSMenuItem *editRoot = [[[NSMenuItem alloc] initWithTitle:@"Правка"
                                                     action:NULL
                                              keyEquivalent:@""] autorelease];
  NSMenu *edit = [[[NSMenu alloc] initWithTitle:@"Правка"] autorelease];
  [edit addItemWithTitle:@"Вырезать" action:@selector(cut:) keyEquivalent:@"x"];
  [edit addItemWithTitle:@"Копировать"
                  action:@selector(copy:)
           keyEquivalent:@"c"];
  [edit addItemWithTitle:@"Вставить"
                  action:@selector(paste:)
           keyEquivalent:@"v"];
  [edit addItemWithTitle:@"Выбрать всё"
                  action:@selector(selectAll:)
           keyEquivalent:@"a"];
  [editRoot setSubmenu:edit];
  [menu addItem:editRoot];
  NSMenuItem *fileRoot = [[[NSMenuItem alloc] initWithTitle:@"Файл"
                                                     action:NULL
                                              keyEquivalent:@""] autorelease];
  NSMenu *file = [[[NSMenu alloc] initWithTitle:@"Файл"] autorelease];
  NSMenuItem *add = [file addItemWithTitle:@"Добавить…"
                                    action:@selector(addNew:)
                             keyEquivalent:@"n"];
  [add setTarget:self];
  NSMenuItem *rename = [file addItemWithTitle:@"Переименовать…"
                                       action:@selector(renameSelected:)
                                keyEquivalent:@""];
  [rename setTarget:self];
  [file addItemWithTitle:@"Закрыть окно"
                  action:@selector(performClose:)
           keyEquivalent:@"w"];
  [fileRoot setSubmenu:file];
  [menu insertItem:fileRoot atIndex:1];
  [appMenu insertItemWithTitle:@"Скрыть Сервисы ArtemLab"
                        action:@selector(hide:)
                 keyEquivalent:@"h"
                       atIndex:1];
  [NSApp setMainMenu:menu];
  window = [[NSWindow alloc]
      initWithContentRect:NSMakeRect(0, 0, 1120, 740)
                styleMask:NSTitledWindowMask | NSClosableWindowMask |
                          NSMiniaturizableWindowMask | NSResizableWindowMask
                  backing:NSBackingStoreBuffered
                    defer:NO];
  [window setContentMinSize:NSMakeSize(980, 660)];
  [window setTitle:@"Сервисы ArtemLab"];
  [window setDelegate:self];
  mainMode = [[[NSSegmentedControl alloc]
      initWithFrame:NSMakeRect(0, 0, 254, 28)] autorelease];
  [mainMode setSegmentCount:3];
  [mainMode setLabel:@"Приложения" forSegment:0];
  [mainMode setLabel:@"Туннели" forSegment:1];
  [mainMode setLabel:@"Служебные" forSegment:2];
  [[mainMode cell] setFont:[NSFont systemFontOfSize:10]];
  [mainMode setSegmentStyle:NSSegmentStyleRounded];
  [mainMode setSelectedSegment:0];
  [mainMode setTarget:self];
  [mainMode setAction:@selector(changeMode:)];
  NSSplitView *split = [[[NSSplitView alloc]
      initWithFrame:NSMakeRect(0, 0, 1120, 688)] autorelease];
  [split setVertical:YES];
  [split setDividerStyle:NSSplitViewDividerStyleThin];
  [split setAutoresizingMask:NSViewWidthSizable | NSViewHeightSizable];
  [split setDelegate:self];
  [[window contentView] addSubview:split];
  serviceSplit = split;
  NSView *sidebar =
      [[[NSView alloc] initWithFrame:NSMakeRect(0, 0, 250, 688)] autorelease];
  [split addSubview:sidebar];

  NSScrollView *scroll = [[[NSScrollView alloc]
      initWithFrame:NSMakeRect(0, 51, 250, 552)] autorelease];
  [scroll setAutoresizingMask:NSViewWidthSizable | NSViewHeightSizable];
  [scroll setHasVerticalScroller:YES];
  [scroll setHasHorizontalScroller:NO];
  [scroll setAutohidesScrollers:YES];
  table = [[NSTableView alloc] initWithFrame:[scroll bounds]];
  [table setColumnAutoresizingStyle:NSTableViewUniformColumnAutoresizingStyle];
  NSTableColumn *col =
      [[[NSTableColumn alloc] initWithIdentifier:@"service"] autorelease];
  [col setWidth:235];
  [col setMinWidth:80];
  [col setEditable:NO];
  [col setDataCell:[[[ALStatusCell alloc] initTextCell:@""] autorelease]];
  [table addTableColumn:col];
  [table setHeaderView:nil];
  [table setRowHeight:36];
  [table
      setSelectionHighlightStyle:NSTableViewSelectionHighlightStyleSourceList];
  [table setAllowsEmptySelection:NO];
  [table setDataSource:self];
  [table setDelegate:self];
  [scroll setDocumentView:table];
  [sidebar addSubview:scroll];
  serviceActions = [[[NSSegmentedControl alloc]
      initWithFrame:NSMakeRect(10, 12, 84, 27)] autorelease];
  [serviceActions setSegmentCount:2];
  [serviceActions setLabel:@"＋" forSegment:0];
  [serviceActions setLabel:@"−" forSegment:1];
  [[serviceActions cell] setTrackingMode:NSSegmentSwitchTrackingMomentary];
  [serviceActions setTarget:self];
  [serviceActions setAction:@selector(addRemove:)];
  [serviceActions
      setToolTip:@"Добавить или удалить приложение."];
  [sidebar addSubview:serviceActions];
  status = Text(@"Обновление…", NSMakeRect(104, 14, 136, 20), 11);
  [status setAutoresizingMask:NSViewWidthSizable];
  [sidebar addSubview:status];
  workspace = [[Workspace alloc] initWithOwner:self];
  [[workspace view] setFrame:NSMakeRect(251, 0, 869, 688)];
  [split addSubview:[workspace view]];
  [split setPosition:250 ofDividerAtIndex:0];
  navigation =
      [[ALNavigationView alloc] initWithFrame:NSMakeRect(0, 0, 250, 80)];
  [navigation setAutoresizingMask:NSViewWidthSizable | NSViewMinYMargin];
  NSTextField *brand =
      Text(@"Сервисы ArtemLab", NSMakeRect(14, 44, 228, 28), 18);
  [brand setFont:[NSFont boldSystemFontOfSize:18]];
  [brand setAutoresizingMask:NSViewWidthSizable];
  [(ALNavigationView *)navigation configure:mainMode heading:brand];
  [sidebar addSubview:navigation];
  if (![window setFrameUsingName:@"ArtemLabMainWindow"])
    [window center];
  [window setFrameAutosaveName:@"ArtemLabMainWindow"];
  [split setFrame:[[window contentView] bounds]];
  [split setPosition:MIN(savedSidebar, [split bounds].size.width - 650)
      ofDividerAtIndex:0];
  [self layoutNavigation];
  [window makeKeyAndOrderFront:nil];
  [NSApp activateIgnoringOtherApps:YES];
  [self refresh:nil];
  statusEvents=[[ALEventSource alloc]initWithPaths:[NSArray arrayWithObject:[Root stringByAppendingPathComponent:@"Tools"]]
      target:self selector:@selector(refresh:) signals:NO];
  [NSTimer scheduledTimerWithTimeInterval:30
                                   target:self
                                 selector:@selector(refresh:)
                                 userInfo:nil
                                  repeats:YES];
  if ([[[NSProcessInfo processInfo] arguments] containsObject:@"--preview"])
    [NSTimer scheduledTimerWithTimeInterval:8
                                     target:self
                                   selector:@selector(preview:)
                                   userInfo:nil
                                    repeats:NO];
}
- (void)layoutNavigation {
  if (!navigation)
    return;
  NSSplitView *active = [mainMode selectedSegment] == 1
                            ? (NSSplitView *)[tunnelPane valueForKey:@"split"]
                            : (NSSplitView *)serviceSplit;
  if (![[active subviews] count])
    return;
  NSView *sidebar = [[active subviews] objectAtIndex:0];
  if ([navigation superview] != sidebar)
    [sidebar addSubview:navigation];
  [navigation setFrame:NSMakeRect(0, [sidebar bounds].size.height - 80,
                                  [sidebar bounds].size.width, 80)];
  [(ALNavigationView *)navigation layoutControls];
}

- (void)renameSelected:(id)sender {
  if (editor)
    return;
  if ([mainMode selectedSegment] == 1) {
    [tunnelPane renameSelected:nil];
    return;
  }
  NSDictionary *s = [self selected];
  if (s && ![[s objectForKey:@"orphaned"] boolValue] && ALPromptServiceName([s objectForKey:@"label"],
                               [s objectForKey:@"display_name"]))
    [self refresh:nil];
}
- (void)addNew:(id)sender {
  if ([mainMode selectedSegment] == 1) {
    [self changeMode:nil];
    [tunnelPane showEditor:YES];
  } else if ([mainMode selectedSegment] == 0)
    [self showCreate:nil];
}
- (void)changeMode:(id)sender {
  NSInteger nextMode = [mainMode selectedSegment];
  if (displayedMode != nextMode) {
    if (displayedMode != 1) {
      [tabSelection[displayedMode] release];
      tabSelection[displayedMode] = [[[self selected] objectForKey:@"label"] copy];
    }
    displayedMode = nextMode;
    statusUpdated = 0;
    if (nextMode != 1 && lastStatus) [self statusFinished:lastStatus];
  }
  [serviceActions setHidden:nextMode == 2];
  BOOL tunnels = nextMode == 1;
  if (tunnels && !tunnelPane) {
    tunnelPane = [TunnelPane new];
    [[tunnelPane view] setFrame:[serviceSplit frame]];
    [[window contentView] addSubview:[tunnelPane view]];
  }
  if (tunnels)
    [tunnelPane
        setSidebarWidth:[[[serviceSplit subviews] objectAtIndex:0] frame]
                            .size.width];
  else if (tunnelPane)
    [(NSSplitView *)serviceSplit setPosition:[tunnelPane sidebarWidth]
                            ofDividerAtIndex:0];
  [serviceSplit setHidden:tunnels];
  [[tunnelPane view] setHidden:!tunnels];
  if (tunnels)
    [tunnelPane refresh:nil];
  else {
    [workspace selectService];
    [workspace reload:nil];
  }
  [self layoutNavigation];
}
- (void)showLinkedService:(NSNotification *)notification {
  [mainMode setSelectedSegment:0];
  [self changeMode:nil];
  NSInteger row = 0;
  for (NSDictionary *service in services) {
    if ([[service objectForKey:@"label"] isEqual:[notification object]]) {
      [table selectRowIndexes:[NSIndexSet indexSetWithIndex:row]
          byExtendingSelection:NO];
      [table scrollRowToVisible:row];
      break;
    }
    row++;
  }
}
- (void)workspaceOpenTunnels:(NSString *)identity {
  [mainMode setSelectedSegment:1];
  [self changeMode:nil];
  [tunnelPane selectProfile:identity];
}
- (void)createTunnelForService:(NSDictionary *)service {
  if (!service)
    return;
  if ([[service objectForKey:@"orphaned"] boolValue])
    return;
  [mainMode setSelectedSegment:1];
  [self changeMode:nil];
  [tunnelPane createForService:service];
}
- (void)workspaceCreateTunnel {
  [self createTunnelForService:[self selected]];
}
- (CGFloat)splitView:(NSSplitView *)s
    constrainMinCoordinate:(CGFloat)p
               ofSubviewAt:(NSInteger)i {
  return 230;
}
- (CGFloat)splitView:(NSSplitView *)s
    constrainMaxCoordinate:(CGFloat)p
               ofSubviewAt:(NSInteger)i {
  return [s bounds].size.width - 650;
}
- (void)splitView:(NSSplitView *)s resizeSubviewsWithOldSize:(NSSize)oldSize {
  if ([[s subviews] count] != 2)
    return;
  CGFloat width = [s bounds].size.width, height = [s bounds].size.height;
  NSView *left = [[s subviews] objectAtIndex:0],
         *right = [[s subviews] objectAtIndex:1];
  CGFloat sidebar = MAX(230, MIN([left frame].size.width, width - 650)),
          splitDivider = [s dividerThickness];
  [left setFrame:NSMakeRect(0, 0, sidebar, height)];
  [right setFrame:NSMakeRect(sidebar + splitDivider, 0,
                             width - sidebar - splitDivider, height)];
}
- (void)splitViewDidResizeSubviews:(NSNotification *)n {
  if ([[serviceSplit subviews] count] == 2)
    [[NSUserDefaults standardUserDefaults]
        setDouble:[[[serviceSplit subviews] objectAtIndex:0] frame].size.width
           forKey:@"ArtemLabSidebarWidth"];
  if (table) {
    CGFloat width =
        [[[table enclosingScrollView] contentView] bounds].size.width;
    [[[table tableColumns] objectAtIndex:0] setWidth:width];
    if ([services count])
      [table
          noteHeightOfRowsWithIndexesChanged:
              [NSIndexSet
                  indexSetWithIndexesInRange:NSMakeRange(0, [services count])]];
  }
  [workspace layout];
  [self layoutNavigation];
}
- (NSDictionary *)selected {
  NSInteger i = [table selectedRow];
  return i >= 0 && i < (NSInteger)[services count] ? [services objectAtIndex:i]
                                                   : nil;
}
- (void)refresh:(id)sender {
  BOOL periodic = [sender isKindOfClass:[NSTimer class]] || [sender isKindOfClass:[ALEventSource class]];
  if (periodic && (![window isVisible] || [window isMiniaturized] || [NSApp isHidden]))
    return;
  if (refreshing || changing) {
    if (!periodic) pendingStatusRefresh = YES;
    return;
  }
  statusForced = !periodic;
  pendingStatusRefresh = NO;
  refreshing = YES;
  NSInvocationOperation *op =
      [[[NSInvocationOperation alloc] initWithTarget:self
                                            selector:@selector(readStatus:)
                                              object:[NSNumber numberWithBool:!periodic]] autorelease];
  [operations addOperation:op];
}
- (void)readStatus:(id)sender {
  NSAutoreleasePool *p = [NSAutoreleasePool new];
  NSDictionary *result = nil;
  @try {
    result = ALMetricsRequest(@"status", @"", [NSDictionary dictionaryWithObject:sender forKey:@"refresh"]);
  } @catch (NSException *e) {
  }
  [self performSelectorOnMainThread:@selector(statusFinished:)
                         withObject:result
                      waitUntilDone:NO];
  [p drain];
}
- (void)statusFinished:(NSDictionary *)result {
  refreshing = NO;
  if (pendingStatusRefresh && !changing) {
    pendingStatusRefresh = NO;
    [self performSelector:@selector(refresh:) withObject:nil afterDelay:0];
  }
  NSTimeInterval updated = [[result objectForKey:@"updated"] doubleValue];
  if (![[result objectForKey:@"ok"] boolValue] ||
      [[NSDate date] timeIntervalSince1970] - updated > 90) {
    [status setStringValue:@"Нет свежих данных"];
    return;
  }
  if (lastStatus != result) {
    [lastStatus release];
    lastStatus = [result retain];
  }
  [status setStringValue:@"Обновление: 30 с"];
  if ([mainMode selectedSegment] == 1) return;
  if (updated == statusUpdated && !pendingServiceSelection)
    return;
  statusUpdated = updated;
  NSString *selected = [(pendingServiceSelection
                             ?: tabSelection[displayedMode] ?: [[self selected] objectForKey:@"label"]) copy];
  [selected autorelease];
  [services release];
  NSMutableArray *ordered = [NSMutableArray array];
  NSArray *preferred =
      [NSArray arrayWithObjects:@"home.artemlab.voice-journal",
                                @"home.artemlab.task-tracker",
                                @"home.artemlab.repovault", nil];
  NSArray *next = [result objectForKey:@"services"];
  for (NSString *key in preferred)
    for (NSDictionary *s in next)
      if ([[s objectForKey:@"label"] isEqual:key])
        [ordered addObject:s];
  for (NSDictionary *s in next)
    if ([[s objectForKey:@"custom"] boolValue])
      [ordered addObject:s];
  for (NSDictionary *s in next)
    if (![ordered containsObject:s])
      [ordered addObject:s];
  NSMutableArray *visible = [NSMutableArray array];
  for (NSDictionary *service in ordered) {
    BOOL application = [[service objectForKey:@"role"] isEqual:@"application"];
    if (application == (displayedMode == 0)) [visible addObject:service];
  }
  services = [visible copy];
  reloadingTable = YES;
  [table reloadData];
  NSInteger row = 0;
  for (NSDictionary *s in services) {
    if ([[s objectForKey:@"label"] isEqual:selected])
      break;
    row++;
  }
  if (row >= (NSInteger)[services count]) {
    row = 0;
    for (NSDictionary *s in services) {
      if ([[s objectForKey:@"label"] isEqual:@"home.artemlab.voice-journal"])
        break;
      row++;
    }
    if (row >= (NSInteger)[services count])
      row = 0;
  }
  if ([services count])
    [table selectRowIndexes:[NSIndexSet indexSetWithIndex:row]
        byExtendingSelection:NO];
  reloadingTable = NO;
  [serviceActions setEnabled:[[[self selected] objectForKey:@"removable"] boolValue] forSegment:1];
  if ([[[self selected] objectForKey:@"label"]
          isEqual:pendingServiceSelection]) {
    [pendingServiceSelection release];
    pendingServiceSelection = nil;
    if (pendingNewTunnel) {
      NSDictionary *service = [[[self selected] copy] autorelease];
      [pendingNewTunnel release];
      pendingNewTunnel = nil;
      [self performSelector:@selector(createTunnelForService:)
                 withObject:service
                 afterDelay:.2];
    }
  }
  [status setStringValue:@"Обновление: 30 с"];
  if ([mainMode selectedSegment] != 1) {
    [workspace selectService];
    if (statusForced) [workspace reload:nil];
    else [workspace tick:nil];
  }
}
- (NSInteger)numberOfRowsInTableView:(NSTableView *)t {
  return [services count];
}
- (NSString *)serviceTitle:(NSDictionary *)service {
  NSString *name = [service objectForKey:@"display_name"] ?: [service objectForKey:@"label"];
  return [[service objectForKey:@"orphaned"] boolValue]
      ? [name stringByAppendingString:@" · Данные оставлены"] : name;
}
- (NSDictionary *)serviceCell:(NSInteger)i {
  NSDictionary *s = [services objectAtIndex:i];
  BOOL orphaned = [[s objectForKey:@"orphaned"] boolValue];
  BOOL running = [[s objectForKey:@"pid"] intValue] > 0;
  BOOL failed = !running && [[s objectForKey:@"last_exit"] length] > 0 &&
                [[s objectForKey:@"last_exit"] intValue] != 0;
  BOOL waiting = !running && [[s objectForKey:@"loaded"] boolValue];
  return [NSDictionary
      dictionaryWithObjectsAndKeys:
          [self serviceTitle:s], @"name",
          orphaned ? @"orphaned"
          : running   ? @"running"
          : failed  ? @"error"
          : waiting ? @"waiting"
                    : @"stopped",
          @"state",
          orphaned ? @"Оставленные данные доступны во вкладке «Копии»."
          : running ? @"Процесс запущен. Доступность сервера показана справа."
          : failed  ? @"Последний запуск завершился с ошибкой."
          : waiting ? @"Ожидает запуска или расписания."
                    : @"Остановлена.",
          @"description", nil];
}
- (id)tableView:(NSTableView *)t
    objectValueForTableColumn:(NSTableColumn *)c
                          row:(NSInteger)i {
  return [self serviceCell:i];
}
- (CGFloat)tableView:(NSTableView *)t heightOfRow:(NSInteger)i {
  return ALStatusRowHeight(
      [self serviceTitle:[services objectAtIndex:i]],
      [[[t tableColumns] objectAtIndex:0] width]);
}

// The title already wraps. Disable the legacy yellow cell expansion window.
- (BOOL)tableView:(NSTableView *)t
    shouldShowCellExpansionForTableColumn:(NSTableColumn *)c
                                      row:(NSInteger)i {
  return NO;
}
- (void)tableViewSelectionDidChange:(NSNotification *)n {
  if (!reloadingTable && displayedMode != 1) {
    [tabSelection[displayedMode] release];
    tabSelection[displayedMode] = [[[self selected] objectForKey:@"label"] copy];
  }
  if (!reloadingTable) {
    [serviceActions setEnabled:[[[self selected] objectForKey:@"removable"] boolValue] forSegment:1];
    [workspace selectService];
  }
}
- (void)render {
  [workspace updateHeader];
}
- (NSDictionary *)workspaceSelection {
  return [self selected];
}
- (NSArray *)workspaceServices {
  return services;
}
- (void)workspaceRefresh {
  [self refresh:nil];
}
- (void)workspaceAction:(NSInteger)tag {
  [self action:[NSNumber numberWithInteger:tag]];
}
- (void)addRemove:(NSSegmentedControl *)s {
  if ([s selectedSegment] == 0)
    [self showCreate:nil];
  else
    [self action:[NSNumber numberWithInt:13]];
}
- (void)notice:(NSString *)title text:(NSString *)body {
  NSAlert *a = [[[NSAlert alloc] init] autorelease];
  [a setMessageText:title];
  [a setInformativeText:body];
  [a addButtonWithTitle:@"Понятно"];
  [a runModal];
}
- (void)action:(id)sender {
  NSInteger tag = [sender isKindOfClass:[NSNumber class]]
                      ? [sender integerValue]
                      : [sender tag];
  NSDictionary *s = [self selected];
  if (!s || (tag != 13 && [[s objectForKey:@"orphaned"] boolValue]))
    return;
  NSString *label = [s objectForKey:@"label"];
  if (tag == 14) {
    [self renameSelected:nil];
    return;
  }
  if (tag == 10) {
    if ([[s objectForKey:@"custom"] boolValue])
      [self showEditor:label];
    else
      [self notice:@"Настройки установленной службы"
              text:@"Запуск при включении Mac настраивается переключателем в "
                   @"обзоре. Параметры соединения — в разделе «Туннели»; "
                   @"копирования — в разделе «Копии». Внутренние файлы launchd "
                   @"менять не требуется."];
    return;
  }
  if (changing)
    return;
  BOOL protected = [label isEqual:@"home.artemlab.cooling"] ||
                   [label isEqual:@"home.artemlab.fail2ban"] ||
                   [label isEqual:@"home.artemlab.personal-apps-backup"];
  BOOL controller = [label isEqual:@"home.artemlab.tunnel-agent"];
  if (tag == 13 || ((tag == 1 || tag == 2) && (protected || controller))) {
    if (tag == 13 && ![[s objectForKey:@"removable"] boolValue]) {
      [self notice:@"Системная служба"
              text:@"Удаление охлаждения, защиты и общего планировщика копий "
                   @"из этой панели недоступно. При необходимости их можно "
                   @"остановить отдельно."];
      return;
    }
    NSAlert *a = [[[NSAlert alloc] init] autorelease];
    [a setMessageText:tag == 13 ? @"Удалить приложение с Mac?"
                                : @"Остановить системную службу?"];
    [a setInformativeText:
            tag == 13
                ? [NSString stringWithFormat:
                      @"«%@» будет удалено без восстановления: данные, настройки, "
                      @"резервные копии и связанные туннели. Подключённые внешние папки сохранятся.", [s objectForKey:@"display_name"]]
                : controller
                  ? @"Действие отключит все туннели. После запуска контроллера подключатся только автоматические туннели."
                  : @"Это временно приостановит защиту, охлаждение или проверку "
                  @"копий. Настройка запуска при включении Mac сохранится."];
    [a addButtonWithTitle:tag == 13 ? @"Удалить без восстановления" : @"Продолжить"];
    [a addButtonWithTitle:@"Отмена"];
    if ([a runModal] != NSAlertFirstButtonReturn)
      return;
  }
  NSString *action = tag == 0    ? @"start"
                     : tag == 1  ? @"stop"
                     : tag == 2  ? @"restart"
                     : tag == 13 ? @"remove"
                     : tag == 30 ? @"autostart-on"
                     : tag == 31 ? @"autostart-off"
                                 : nil;
  if (!action)
    return;
  changing = YES;
  [status setStringValue:@"Выполняется…"];
  NSDictionary *job = [NSDictionary
      dictionaryWithObjectsAndKeys:label, @"label", action, @"action", nil];
  NSInvocationOperation *op =
      [[[NSInvocationOperation alloc] initWithTarget:self
                                            selector:@selector(changeService:)
                                              object:job] autorelease];
  [operations addOperation:op];
}
- (void)changeService:(NSDictionary *)job {
  NSAutoreleasePool *pool = [NSAutoreleasePool new];
  NSString *error = nil;
  @try {
    NSString *action = [job objectForKey:@"action"], *label = [job objectForKey:@"label"];
    error = [action isEqual:@"remove"] ? ALDeleteApplication(label, YES)
                                       : ALServiceCommand(action, label, YES);
  } @catch (NSException *exception) {
    error = @"Не удалось выполнить системную команду.";
  }
  [self performSelectorOnMainThread:@selector(changeFinished:) withObject:error waitUntilDone:NO];
  [pool drain];
}
- (void)changeFinished:(NSString *)error {
  changing = NO;
  [status setStringValue:error ? @"Не выполнено" : @"Сохранено"];
  if (error)
    [self notice:@"Действие не завершено" text:error];
  [self refresh:nil];
}
- (void)preview:(id)sender {
  [workspace capturePreview:
                 [Root stringByAppendingPathComponent:@"Services-preview.png"]];
}
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)app {
  return YES;
}
#include "creator.inc"
@end
int main(int argc, const char *argv[]) {
  umask(0077);
  NSAutoreleasePool *p = [NSAutoreleasePool new];
  if (argc == 2 && !strcmp(argv[1], "--migrate-system-tunnels")) {
    NSDictionary *r = DeskMigrateSystemCredentials();
    NSString *error = nil;
    NSData *d = [NSPropertyListSerialization
        dataFromPropertyList:r
                      format:NSPropertyListXMLFormat_v1_0
            errorDescription:&error];
    fwrite([d bytes], 1, [d length], stdout);
    int code = [[r objectForKey:@"ok"] boolValue] ? 0 : 1;
    [p drain];
    return code;
  }
  if (argc == 3 && (!strcmp(argv[1], "--delete-application") || !strcmp(argv[1], "--delete-tunnel"))) {
    NSString *identity = [NSString stringWithUTF8String:argv[2]];
    NSString *error = nil;
    if (!strcmp(argv[1], "--delete-application")) {
      error = ALDeleteApplication(identity, NO);
    } else {
      NSArray *publications = ALRegisteredPublications();
      NSDictionary *selected = nil;
      for (NSDictionary *publication in publications)
        if ([[publication objectForKey:@"publicationID"] isEqual:identity])
          selected = publication;
      if (selected) {
        NSDictionary *reply = ALRemoveTunnel(selected);
        if (![[reply objectForKey:@"ok"] boolValue])
          error = [reply objectForKey:@"message"] ?: @"Не удалось удалить туннель.";
      } else if (!publications) {
        error = @"Не удалось прочитать список туннелей.";
      } else {
        error = @"Туннель с этим идентификатором отсутствует.";
      }
    }
    if (error)
      fprintf(stderr, "%s\n", [error UTF8String]);
    [p drain];
    return error ? 1 : 0;
  }
  [NSApplication sharedApplication];
  Manager *m = [Manager new];
  [NSApp setDelegate:m];
  [NSApp run];
  [m release];
  [p drain];
  return 0;
}
