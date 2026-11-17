#import "control_shared.h"
#import "publication_model.h"
#import "service_name_dialog.h"
#import "status_cell.h"
#import "tunnels.h"
#import "workspace.h"
#import <Cocoa/Cocoa.h>
#include <sys/stat.h>
static NSString *Root;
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
  CGFloat segment = floor((available - 10) / 2);
  [mode setWidth:segment forSegment:0];
  [mode setWidth:segment forSegment:1];
  [mode sizeToFit];
  CGFloat excess = [mode frame].size.width - available;
  if (excess > 0) {
    segment -= ceil(excess / 2);
    [mode setWidth:segment forSegment:0];
    [mode setWidth:segment forSegment:1];
    [mode sizeToFit];
  }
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
                NSTableViewDataSource, NSTableViewDelegate, NSSplitViewDelegate,
                NSToolbarDelegate> {
  NSSegmentedControl *mainMode;
  NSView *serviceSplit, *navigation;
  TunnelPane *tunnelPane;
  NSWindow *window;
  NSTableView *table;
  NSArray *services;
  NSButton *removeButton;
  Workspace *workspace;
  NSOperationQueue *operations;
  BOOL refreshing, changing, reloadingTable;
  NSTimeInterval statusUpdated;
  BOOL statusForced, pendingStatusRefresh;
  NSTextField *status;
  NSWindow *editor;
  NSTextField *editName, *editProgram, *editDirectory, *editPort;
  NSPopUpButton *editRuntime, *editProtocol;
  NSTextView *editArgs, *editEnvironment, *editDependencies, *editConnections;
  NSTextField *editInterpreter, *editRequirements, *editDataDirectory, *editCA;
  BOOL preparing;
  NSButton *editAuto, *editKeep, *advancedButton, *editPublish;
  NSView *editorAdvanced;
  NSString *editingID, *pendingServiceSelection, *pendingNewTunnel;
}
- (void)layoutNavigation;
- (NSDictionary *)selected;
- (void)changeMode:(id)sender;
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
    NSDictionary *engine = [NSDictionary
        dictionaryWithContentsOfFile:
            [NSHomeDirectory() stringByAppendingPathComponent:
                                   @"Library/Application Support/CloudPub "
                                   @"Desk/EngineState.plist"]];
    if (ok && [[engine objectForKey:@"agent_pid"] intValue] > 0 &&
        [[engine objectForKey:@"updated"] doubleValue] >
            [[NSDate date] timeIntervalSince1970] - 12) {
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
  if (savedSidebar < 190)
    savedSidebar = 250;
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
  [mainMode setSegmentCount:2];
  [mainMode setLabel:@"Службы" forSegment:0];
  [mainMode setLabel:@"Туннели" forSegment:1];
  [mainMode setWidth:125 forSegment:0];
  [mainMode setWidth:125 forSegment:1];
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
  NSSegmentedControl *addRemove = [[[NSSegmentedControl alloc]
      initWithFrame:NSMakeRect(10, 12, 84, 27)] autorelease];
  [addRemove setSegmentCount:2];
  [addRemove setLabel:@"＋" forSegment:0];
  [addRemove setLabel:@"−" forSegment:1];
  [[addRemove cell] setTrackingMode:NSSegmentSwitchTrackingMomentary];
  [addRemove setTarget:self];
  [addRemove setAction:@selector(addRemove:)];
  [addRemove
      setToolTip:@"Добавить или убрать службу.\nДанные и копии сохраняются."];
  [sidebar addSubview:addRemove];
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
  [NSTimer scheduledTimerWithTimeInterval:5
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
  if (s && ALPromptServiceName([s objectForKey:@"label"],
                               [s objectForKey:@"display_name"]))
    [self refresh:nil];
}
- (void)addNew:(id)sender {
  if ([mainMode selectedSegment] == 1) {
    [self changeMode:nil];
    [tunnelPane showEditor:YES];
  } else
    [self showCreate:nil];
}
- (void)changeMode:(id)sender {
  BOOL tunnels = [mainMode selectedSegment] == 1;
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
- (void)workspaceCreateTunnel {
  NSDictionary *service = [[[self selected] copy] autorelease];
  [mainMode setSelectedSegment:1];
  [self changeMode:nil];
  [tunnelPane createForService:service];
}
- (CGFloat)splitView:(NSSplitView *)s
    constrainMinCoordinate:(CGFloat)p
               ofSubviewAt:(NSInteger)i {
  return 190;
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
  CGFloat sidebar = MAX(190, MIN([left frame].size.width, width - 650)),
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
  BOOL periodic = [sender isKindOfClass:[NSTimer class]];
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
    if (![sender boolValue]) {
      result = [NSDictionary dictionaryWithContentsOfFile:
          [Root stringByAppendingPathComponent:@"Tools/Service-state.plist"]];
    } else {
      NSTask *t = [[[NSTask alloc] init] autorelease];
      NSPipe *out = [NSPipe pipe];
      [t setLaunchPath:@"/opt/local/bin/python3.12"];
      [t setArguments:[NSArray
                          arrayWithObjects:@"-I", @"-B",
                                           [Root stringByAppendingPathComponent:
                                                     @"Tools/maintenance.py"],
                                           @"status", @"", nil]];
      [t setStandardOutput:out];
      [t setStandardError:[NSFileHandle fileHandleWithNullDevice]];
      [t launch];
      NSData *d = [[out fileHandleForReading] readDataToEndOfFile];
      NSPropertyListFormat f;
      NSString *err = nil;
      result = [NSPropertyListSerialization
          propertyListFromData:d
              mutabilityOption:NSPropertyListImmutable
                        format:&f
              errorDescription:&err];
    }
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
  [status setStringValue:@"Обновление: 30 с"];
  if (updated == statusUpdated && !pendingServiceSelection)
    return;
  statusUpdated = updated;
  NSString *selected = [(pendingServiceSelection
                             ?: [[self selected] objectForKey:@"label"]) copy];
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
  services = [ordered copy];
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
  if ([[[self selected] objectForKey:@"label"]
          isEqual:pendingServiceSelection]) {
    [pendingServiceSelection release];
    pendingServiceSelection = nil;
    if (pendingNewTunnel) {
      [pendingNewTunnel release];
      pendingNewTunnel = nil;
      [self performSelector:@selector(workspaceCreateTunnel)
                 withObject:nil
                 afterDelay:.2];
    }
  }
  [status setStringValue:@"Обновление: 30 с"];
  if ([mainMode selectedSegment] == 0) {
    [workspace selectService];
    if (statusForced) [workspace reload:nil];
  }
}
- (NSInteger)numberOfRowsInTableView:(NSTableView *)t {
  return [services count];
}
- (NSDictionary *)serviceCell:(NSInteger)i {
  NSDictionary *s = [services objectAtIndex:i];
  BOOL running = [[s objectForKey:@"pid"] intValue] > 0;
  BOOL failed = !running && [[s objectForKey:@"last_exit"] length] > 0 &&
                [[s objectForKey:@"last_exit"] intValue] != 0;
  BOOL waiting = !running && [[s objectForKey:@"loaded"] boolValue];
  return [NSDictionary
      dictionaryWithObjectsAndKeys:
          [s objectForKey:@"display_name"] ?: [s objectForKey:@"label"],
          @"name",
          running   ? @"running"
          : failed  ? @"error"
          : waiting ? @"waiting"
                    : @"stopped",
          @"state",
          running   ? @"Процесс запущен. Доступность сервера показана справа."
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
      [[services objectAtIndex:i] objectForKey:@"display_name"]
          ?: [[services objectAtIndex:i] objectForKey:@"label"],
      [[[t tableColumns] objectAtIndex:0] width]);
}

// The title already wraps. Disable the legacy yellow cell expansion window.
- (BOOL)tableView:(NSTableView *)t
    shouldShowCellExpansionForTableColumn:(NSTableColumn *)c
                                      row:(NSInteger)i {
  return NO;
}
- (void)tableViewSelectionDidChange:(NSNotification *)n {
  if (!reloadingTable)
    [workspace selectService];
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
  if (!s)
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
  NSArray *associated = [ALPublications(
      [NSArray
          arrayWithContentsOfFile:
              [NSHomeDirectory() stringByAppendingPathComponent:
                                     @"Library/Application Support/CloudPub "
                                     @"Desk/Profiles.plist"]]
          ?: [NSArray array])
      filteredArrayUsingPredicate:[NSPredicate
                                      predicateWithFormat:@"serviceLabel == %@",
                                                          label]];
  BOOL cleanup = NO;
  BOOL protected = [label isEqual:@"home.artemlab.cooling"] ||
                   [label isEqual:@"home.artemlab.fail2ban"] ||
                   [label isEqual:@"home.artemlab.personal-apps-backup"];
  if (tag == 13 || ((tag == 1 || tag == 2) && protected)) {
    if (tag == 13 && protected) {
      [self notice:@"Системная служба"
              text:@"Удаление охлаждения, защиты и общего планировщика копий "
                   @"из этой панели недоступно. При необходимости их можно "
                   @"остановить отдельно."];
      return;
    }
    NSAlert *a = [[[NSAlert alloc] init] autorelease];
    [a setMessageText:tag == 13 ? @"Убрать службу с Mac?"
                                : @"Остановить системную службу?"];
    [a setInformativeText:
            tag == 13
                ? @"Процесс остановится, регистрация launchd будет убрана. "
                  @"Исходники, настройки, копии и данные сохранятся. Связанный "
                  @"внешний адрес можно убрать вместе со службой."
                : @"Это временно приостановит защиту, охлаждение или проверку "
                  @"копий. Настройка запуска при включении Mac сохранится."];
    NSButton *linked = nil;
    if (tag == 13 && [associated count]) {
      linked = [[[NSButton alloc] initWithFrame:NSMakeRect(0, 0, 450, 28)]
          autorelease];
      [linked setButtonType:NSSwitchButton];
      [linked setTitle:@"Также убрать связанный туннель"];
      [linked setState:NSOnState];
      [a setAccessoryView:linked];
    }
    [a addButtonWithTitle:tag == 13 ? @"Убрать службу" : @"Продолжить"];
    [a addButtonWithTitle:@"Отмена"];
    if ([a runModal] != NSAlertFirstButtonReturn)
      return;
    cleanup = linked && [linked state] == NSOnState;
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
      dictionaryWithObjectsAndKeys:label, @"label", action, @"action",
                                   cleanup ? associated : [NSArray array],
                                   @"publications", nil];
  NSInvocationOperation *op =
      [[[NSInvocationOperation alloc] initWithTarget:self
                                            selector:@selector(changeService:)
                                              object:job] autorelease];
  [operations addOperation:op];
}
- (void)changeService:(NSDictionary *)job {
  NSAutoreleasePool *p = [NSAutoreleasePool new];
  BOOL ok = NO;
  @try {
    NSString *source = [NSString
        stringWithFormat:
            @"do shell script \"/usr/local/libexec/artemlab-services %@ %@\" "
            @"with administrator privileges",
            [job objectForKey:@"action"], [job objectForKey:@"label"]];
    NSTask *t = [[[NSTask alloc] init] autorelease];
    [t setLaunchPath:@"/usr/bin/osascript"];
    [t setArguments:[NSArray arrayWithObjects:@"-e", source, nil]];
    [t setStandardOutput:[NSFileHandle fileHandleWithNullDevice]];
    [t setStandardError:[NSFileHandle fileHandleWithNullDevice]];
    [t launch];
    [t waitUntilExit];
    ok = [t terminationStatus] == 0;
    if (ok)
      for (NSDictionary *publication in [job objectForKey:@"publications"]) {
        NSMutableDictionary *request = [NSMutableDictionary
            dictionaryWithObjectsAndKeys:@"stop", @"action",
                                         [publication objectForKey:@"id"],
                                         @"id", nil];
        if ([publication objectForKey:@"route"])
          [request setObject:[publication objectForKey:@"route"]
                      forKey:@"route"];
        NSDictionary *result = DeskSendControlWait(request);
        if (![[result objectForKey:@"ok"] boolValue]) {
          ok = NO;
          break;
        }
        BOOL stopped = YES;
        if (![publication objectForKey:@"route"]) {
          stopped = NO;
          for (int i = 0; i < 100; i++) {
            NSDictionary *state = [NSDictionary
                dictionaryWithContentsOfFile:
                    [NSHomeDirectory()
                        stringByAppendingPathComponent:
                            @"Library/Application Support/CloudPub "
                            @"Desk/EngineState.plist"]];
            if (![[[[state objectForKey:@"profiles"]
                    objectForKey:[publication objectForKey:@"id"]]
                    objectForKey:@"running"] boolValue]) {
              stopped = YES;
              break;
            }
            usleep(100000);
          }
        }
        if (!stopped || ![[DeskRemoveRemotePublication(publication)
                            objectForKey:@"ok"] boolValue]) {
          ok = NO;
          break;
        }
        [request setObject:[NSNumber numberWithBool:YES]
                    forKey:@"remoteRemoved"];
        [request setObject:[publication objectForKey:@"route"]
                               ? @"delete-publication"
                               : @"delete-profile"
                    forKey:@"action"];
        BOOL removed = NO;
        for (int n = 0; n < 12; n++) {
          result = DeskSendControlWait(request);
          if ([[result objectForKey:@"ok"] boolValue]) {
            removed = YES;
            break;
          }
          usleep(250000);
        }
        if (!removed) {
          ok = NO;
          break;
        }
      }
  } @catch (NSException *e) {
  }
  [self performSelectorOnMainThread:@selector(changeFinished:)
                         withObject:[NSNumber numberWithBool:ok]
                      waitUntilDone:NO];
  [p drain];
}
- (void)changeFinished:(NSNumber *)ok {
  changing = NO;
  [status setStringValue:[ok boolValue] ? @"Сохранено" : @"Не выполнено"];
  if (![ok boolValue])
    [self notice:@"Действие не выполнено"
            text:@"Не все шаги завершились: проверьте службу и её туннель. Уже "
                 @"выполненные шаги не откатывались, данные сохранены. Текущее "
                 @"состояние будет перечитано."];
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
  [NSApplication sharedApplication];
  Manager *m = [Manager new];
  [NSApp setDelegate:m];
  [NSApp run];
  [m release];
  [p drain];
  return 0;
}
