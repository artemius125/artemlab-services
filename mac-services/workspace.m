#import "event_source.h"
#import "metrics_client.h"
#import "workspace.h"
#import "control_shared.h"
#include <sys/stat.h>
static NSString *RootPath;
static NSTextField *WText(NSString *s, CGFloat size) {
  NSTextField *f = [[[NSTextField alloc] initWithFrame:NSZeroRect] autorelease];
  [f setStringValue:s ?: @""];
  [f setEditable:NO];
  [f setSelectable:NO];
  [[f cell] setScrollable:NO];
  [f setBordered:NO];
  [f setDrawsBackground:NO];
  [f setFont:[NSFont systemFontOfSize:size]];
  return f;
}
static NSString *WBytes(unsigned long long n) {
  double v = n;
  NSArray *u = [NSArray arrayWithObjects:@"Б", @"КБ", @"МБ", @"ГБ", nil];
  NSUInteger i = 0;
  while (v >= 1024 && i < 3) {
    v /= 1024;
    i++;
  }
  return [NSString
      stringWithFormat:i ? @"%.1f %@" : @"%.0f %@", v, [u objectAtIndex:i]];
}
@interface MaintenanceView : NSView {
  Workspace *controller;
}
- (void)setController:(Workspace *)owner;
@end
@implementation MaintenanceView
- (void)setController:(Workspace *)o {
  controller = o;
}
- (void)setFrameSize:(NSSize)s {
  [super setFrameSize:s];
  [controller layout];
}
@end
@implementation Workspace
- (id)initWithOwner:(id<WorkspaceOwner>)delegate {
  if ((self = [super init])) {
    if (!RootPath)
      RootPath =
          [[NSHomeDirectory() stringByAppendingPathComponent:@"Servers"] copy];
    owner = delegate;
    operations = [NSOperationQueue new];
    [operations setMaxConcurrentOperationCount:1];
    rows = [NSArray new];
    publications = [NSArray new];
    [self build];
  }
  return self;
}
- (NSButton *)button:(NSString *)title tag:(NSInteger)tag parent:(NSView *)v {
  NSButton *b = [[[NSButton alloc] initWithFrame:NSZeroRect] autorelease];
  [b setTitle:title];
  [b setBezelStyle:NSRoundedBezelStyle];
  [b setTag:tag];
  [b setTarget:self];
  [b setAction:@selector(tool:)];
  [v addSubview:b];
  return b;
}
- (NSView *)view {
  return content;
}
- (void)build {
  MaintenanceView *v =
      [[MaintenanceView alloc] initWithFrame:NSMakeRect(0, 0, 869, 740)];
  content = v;
  [v setController:self];
  [content setAutoresizingMask:NSViewWidthSizable | NSViewHeightSizable];
  heading = WText(@"Выберите службу", 22);
  [[heading cell] setWraps:YES];
  [[heading cell] setScrollable:NO];
  [content addSubview:heading];
  summary = WText(@"", 13);
  [content addSubview:summary];
  resources = WText(@"CPU — · Память — · Время работы —", 14);
  [resources setFont:[NSFont boldSystemFontOfSize:14]];
  [resources setToolTip:@"CPU: 100% — одно ядро. Память: RSS "
                        @"процесса."];
  [content addSubview:resources];
  runButton = [self button:@"Запустить" tag:10 parent:content];
  [self button:@"Перезапустить" tag:11 parent:content];
  autoButton = [self button:@"Запускать при включении Mac"
                        tag:12
                     parent:content];
  [autoButton setButtonType:NSSwitchButton];
  [autoButton setToolTip:@"Настройка следующего включения Mac.\nТекущий "
                         @"процесс продолжает работу."];
  tunnelAutoButton = [self button:@"Подключать туннель при включении Mac"
                              tag:26
                           parent:content];
  [tunnelAutoButton setButtonType:NSSwitchButton];
  [tunnelAutoButton setHidden:YES];
  tabs = [[[NSSegmentedControl alloc] initWithFrame:NSZeroRect] autorelease];
  [tabs setSegmentCount:3];
  [tabs setSegmentStyle:NSSegmentStyleRounded];
  NSArray *names =
      [NSArray arrayWithObjects:@"Обзор", @"Копии", @"Журналы", nil];
  for (int i = 0; i < 3; i++) {
    [tabs setLabel:[names objectAtIndex:i] forSegment:i];
    [tabs setWidth:110 forSegment:i];
  }
  [tabs setSelectedSegment:0];
  [tabs setTarget:self];
  [tabs setAction:@selector(selectTab:)];
  [content addSubview:tabs];
  period = [[[NSPopUpButton alloc] initWithFrame:NSZeroRect
                                       pullsDown:NO] autorelease];
  [period
      addItemsWithTitles:[NSArray arrayWithObjects:@"Последний час",
                                                   @"Последние сутки",
                                                   @"Последние 7 дней",
                                                   @"Последние 30 дней", nil]];
  [period selectItemAtIndex:0];
  [period setTarget:self];
  [period setAction:@selector(periodChanged:)];
  [content addSubview:period];
  page = [[[NSView alloc] initWithFrame:NSZeroRect] autorelease];
  [content addSubview:page];
  feedback = WText(@"", 11);
  [content addSubview:feedback];
  [self rebuild];

}
- (void)selectService {
  NSDictionary *selection = [owner workspaceSelection];
  NSString *next = [selection objectForKey:@"label"];
  BOOL orphaned = [[selection objectForKey:@"orphaned"] boolValue];
  if ([label isEqual:next] && [tabs isEnabledForSegment:0] == !orphaned) {
    [self updateHeader];
    return;
  }
  [label release];
  label = [next copy];
  revision++;
  [tunnelAutoButton setHidden:YES];
  [self updateHeader];
  [self rebuild];
}
- (void)updateHeader {
  NSDictionary *s = [owner workspaceSelection];
  BOOL orphaned = [[s objectForKey:@"orphaned"] boolValue];
  BOOL running = [[s objectForKey:@"pid"] intValue] > 0;
  BOOL scheduled = [[s objectForKey:@"scheduled"] boolValue];
  BOOL protected =
      [[s objectForKey:@"label"] isEqual:@"home.artemlab.cooling"] ||
      [[s objectForKey:@"label"] isEqual:@"home.artemlab.fail2ban"] || [[s objectForKey:@"label"] isEqual:@"home.artemlab.tunnel-agent"];
  [heading
      setStringValue:[s objectForKey:@"display_name"] ?: @"Выберите службу"];
  [summary setStringValue:orphaned ? @"Данные оставлены" : running ? @"Процесс запущен"
                                  : (scheduled && [[s objectForKey:@"loaded"]
                                                      boolValue]
                                         ? @"Ожидает автоматической проверки"
                                         : @"Остановлена")];
  [summary setTextColor:running ? [NSColor colorWithCalibratedRed:.15
                                                            green:.43
                                                             blue:.25
                                                            alpha:1]
                                : [NSColor controlTextColor]];
  [runButton
      setTitle:running || scheduled && [[s objectForKey:@"loaded"] boolValue]
                   ? @"Остановить"
                   : @"Запустить"];
  BOOL backupScheduler =
      [[s objectForKey:@"label"] isEqual:@"home.artemlab.personal-apps-backup"];
  [runButton setEnabled:s != nil && !backupScheduler && !orphaned];
  [runButton setHidden:orphaned];
  if (orphaned)
    [tunnelAutoButton setHidden:YES];
  for (NSView *v in [content subviews])
    if ([v isKindOfClass:[NSButton class]] && [(NSButton *)v tag] == 11) {
      [(NSButton *)v setEnabled:s != nil && !backupScheduler && !orphaned];
      [v setHidden:orphaned];
    }
  [resources
      setStringValue:orphaned
          ? [NSString stringWithFormat:@"Последняя копия: %@", [s objectForKey:@"last_backup"] ?: @"—"]
          : [NSString stringWithFormat:@"CPU %@%%     Память %@     "
                                          @"Работает %@     PID %@",
                                          [s objectForKey:@"cpu"] ?: @"—",
                                          WBytes([[s objectForKey:@"rss_kib"]
                                                     unsignedLongLongValue] *
                                                 1024),
                                          [[s objectForKey:@"uptime"] length]
                                              ? [s objectForKey:@"uptime"]
                                              : @"—",
                                          [s objectForKey:@"pid"] ?: @"—"]];
  [autoButton setState:[[s objectForKey:@"enabled"] boolValue] ? NSOnState
                                                               : NSOffState];
  [autoButton setHidden:scheduled || protected || orphaned];
  BOOL utility = [[s objectForKey:@"role"] isEqual:@"utility"];
  if (utility) {
    [connectButton setHidden:YES];
    [openButton setHidden:YES];
    [tunnelAutoButton setHidden:YES];
  }
  [self layout];
}
- (void)selectTab:(id)sender {
  revision++;
  [self rebuild];
}
- (void)periodChanged:(id)sender {
  revision++;
  [self reload:nil];
}
- (NSTextView *)reader {
  textScroll = [[[NSScrollView alloc] initWithFrame:NSZeroRect] autorelease];
  [textScroll setBorderType:NSBezelBorder];
  [textScroll setHasVerticalScroller:YES];
  NSTextView *v = [[[NSTextView alloc] initWithFrame:NSMakeRect(0, 0, 500, 500)]
      autorelease];
  [v setEditable:NO];
  [v setRichText:NO];
  [v setFont:[NSFont userFixedPitchFontOfSize:11]];
  [v setTextContainerInset:NSMakeSize(12, 12)];
  [v setHorizontallyResizable:NO];
  [v setAutoresizingMask:NSViewWidthSizable];
  [[v textContainer] setWidthTracksTextView:YES];
  [textScroll setDocumentView:v];
  [page addSubview:textScroll];
  return v;
}
- (void)rebuild {
  for (NSView *v in [[[page subviews] copy] autorelease])
    [v removeFromSuperview];
  connection = nil;
  metrics = nil;
  chart = nil;
  cpuChart = nil;
  ramChart = nil;
  list = nil;
  listScroll = nil;
  text = nil;
  textScroll = nil;
  search = nil;
  logFilter = nil;
  connectButton = nil;
  openButton = nil;
  [finderPaths release]; finderPaths = nil;
  [localURL release]; localURL = nil;
  backupInfo = nil;
  [lastBackup release];
  lastBackup = nil;
  [rows release];
  rows = [NSArray new];
  [publications release];
  publications = [NSArray new];
  BOOL copies = [label isEqual:@"home.artemlab.voice-journal"] ||
                [label isEqual:@"home.artemlab.task-tracker"] ||
                [label isEqual:@"home.artemlab.repovault"] ||
                [label hasPrefix:@"home.artemlab.user."];
  BOOL orphaned = [[[owner workspaceSelection] objectForKey:@"orphaned"] boolValue];
  [tabs setEnabled:!orphaned forSegment:0];
  [tabs setEnabled:copies forSegment:1];
  [tabs setEnabled:!orphaned forSegment:2];
  if (orphaned)
    [tabs setSelectedSegment:1];
  [tabs
      setToolTip:
          copies
              ? nil
              : @"Для этой службы отдельные резервные копии не настраиваются"];
  if (!copies && [tabs selectedSegment] == 1)
    [tabs setSelectedSegment:0];
  NSInteger tab = [tabs selectedSegment];
  [period setHidden:tab == 1];
  if (tab == 0) {
    [self button:@"Переименовать…" tag:25 parent:page];
    if ([label isEqual:@"home.artemlab.resource-sampler"]) {
      NSButton *history = [self button:@"Сохранять историю ресурсов и трафика на диск" tag:27 parent:page];
      [history setButtonType:NSSwitchButton];
      [history setEnabled:NO];
    }
    connection = WText(@"Проверяем локальный сервер и соединение…", 13);
    [page addSubview:connection];
    metrics = WText(@"", 12);
    [page addSubview:metrics];
    connectButton = [self button:@"Подключить адрес" tag:20 parent:page];
    openButton = [self button:@"Открыть адрес" tag:21 parent:page];
    [self button:@"Настройки туннеля…" tag:22 parent:page];
    chart = [[[FlowChart alloc] initWithFrame:NSZeroRect] autorelease];
    [page addSubview:chart];
    cpuChart = [[[FlowChart alloc] initWithFrame:NSZeroRect] autorelease];
    ramChart = [[[FlowChart alloc] initWithFrame:NSZeroRect] autorelease];
    [cpuChart setResourceMode];
    [ramChart setResourceMode];
    [page addSubview:cpuChart];
    [page addSubview:ramChart];
    [[self button:@"Показать в Finder…" tag:23 parent:page] setEnabled:NO];
    if ([[[owner workspaceSelection] objectForKey:@"custom"] boolValue])
      [self button:@"Настройки службы…" tag:24 parent:page];
  } else if (tab == 1) {
    backupInfo = WText(@"Читаем сведения о копиях…", 12);
    [page addSubview:backupInfo];
    [self button:@"Создать сейчас" tag:30 parent:page];
    [self button:@"Настройки…" tag:31 parent:page];
    [self button:@"Проверить" tag:32 parent:page];
    [self button:@"Восстановить…" tag:33 parent:page];
    listScroll = [[[NSScrollView alloc] initWithFrame:NSZeroRect] autorelease];
    [listScroll setHasVerticalScroller:YES];
    [listScroll setHasHorizontalScroller:NO];
    [listScroll setBorderType:NSBezelBorder];
    list = [[[NSTableView alloc] initWithFrame:NSZeroRect] autorelease];
    NSArray *cols = [NSArray
        arrayWithObjects:[NSArray
                             arrayWithObjects:@"title", @"Дата копии", nil],
                         [NSArray
                             arrayWithObjects:@"status", @"Состояние", nil],
                         [NSArray arrayWithObjects:@"size", @"Размер", nil],
                         nil];
    for (NSArray *item in cols) {
      NSTableColumn *c = [[[NSTableColumn alloc]
          initWithIdentifier:[item objectAtIndex:0]] autorelease];
      [[c headerCell] setStringValue:[item objectAtIndex:1]];
      [c setEditable:NO];
      [c setWidth:[[item objectAtIndex:0] isEqual:@"size"] ? 120 : 245];
      [list addTableColumn:c];
    }
    [list setColumnAutoresizingStyle:NSTableViewUniformColumnAutoresizingStyle];
    [list setRowHeight:28];
    [list setDataSource:self];
    [list setDelegate:self];
    [listScroll setDocumentView:list];
    [page addSubview:listScroll];
  } else {
    search = [[[NSSearchField alloc] initWithFrame:NSZeroRect] autorelease];
    [[search cell] setPlaceholderString:@"Найти в сообщениях"];
    [search setDelegate:self];
    [page addSubview:search];
    logFilter = [[[NSPopUpButton alloc] initWithFrame:NSZeroRect
                                            pullsDown:NO] autorelease];
    [logFilter
        addItemsWithTitles:[NSArray arrayWithObjects:@"Все сообщения",
                                                     @"Ошибки и предупреждения",
                                                     nil]];
    [logFilter setTarget:self];
    [logFilter setAction:@selector(periodChanged:)];
    [page addSubview:logFilter];
    text = [self reader];
  }

  [self layout];
  if (tab == 1)
    for (int tag = 30; tag <= 33; tag++)
      [[self toolButton:tag] setEnabled:NO];
  [self reload:nil];
}
- (NSButton *)toolButton:(NSInteger)tag {
  for (NSView *v in [page subviews])
    if ([v isKindOfClass:[NSButton class]] && [(NSButton *)v tag] == tag)
      return (NSButton *)v;
  return nil;
}
- (void)layout {
  if (!content)
    return;
  [content setNeedsDisplay:YES];
  [resources setNeedsDisplay:YES];
  CGFloat w = [content bounds].size.width, h = [content bounds].size.height,
          pw = w - 40;
  CGFloat extra =
      [[heading stringValue]
          sizeWithAttributes:[NSDictionary
                                 dictionaryWithObject:[NSFont
                                                          systemFontOfSize:22]
                                               forKey:NSFontAttributeName]]
                  .width > pw
          ? 26
          : 0;
  CGFloat top = h - extra + 6, ph = top - 246;
  [heading setFrame:NSMakeRect(20, top - 45, pw, 29 + extra)];
  [summary setFrame:NSMakeRect(21, top - 70, pw, 21)];
  [resources setFrame:NSMakeRect(21, top - 96, pw, 23)];
  [runButton setFrame:NSMakeRect(16, top - 135, 122, 32)];
  for (NSView *v in [content subviews])
    if ([v isKindOfClass:[NSButton class]] && [(NSButton *)v tag] == 11)
      [v setFrame:NSMakeRect(142, top - 135, 154, 32)];
  [autoButton setFrame:NSMakeRect(309, top - 132, w - 329, 26)];
  [tunnelAutoButton setFrame:NSMakeRect(20, top - 166, pw, 26)];
  [tabs setFrame:NSMakeRect(18, top - 207, 350, 32)];
  [period setFrame:NSMakeRect(w - 225, top - 207, 205, 30)];
  [page setFrame:NSMakeRect(20, 27, pw, ph)];
  [feedback setFrame:NSMakeRect(20, 3, pw, 20)];
  NSInteger tab = [tabs selectedSegment];
  if (tab == 0) {
    CGFloat graphHeight = MAX(110, MIN(220, ph * .29)), half = (pw - 16) / 2;
    [cpuChart setFrame:NSMakeRect(0, ph - graphHeight, half, graphHeight)];
    [ramChart
        setFrame:NSMakeRect(half + 16, ph - graphHeight, half, graphHeight)];
    CGFloat connectionTop = ph - graphHeight - 9;
    [connection setFrame:NSMakeRect(0, connectionTop - 77, pw, 77)];
    [[self toolButton:20]
        setFrame:NSMakeRect(-4, connectionTop - 111, 164, 32)];
    [[self toolButton:21]
        setFrame:NSMakeRect(162, connectionTop - 111, 145, 32)];
    [[self toolButton:22]
        setFrame:NSMakeRect(309, connectionTop - 111, 198, 32)];
    [metrics setFrame:NSMakeRect(0, connectionTop - 141, pw, 25)];
    [[self toolButton:27] setFrame:NSMakeRect(0, connectionTop - 109, pw, 30)];
    CGFloat bottom = 34;
    [chart setFrame:NSMakeRect(0, bottom, pw,
                               MAX(100, connectionTop - 147 - bottom))];
    [[self toolButton:25] setFrame:NSMakeRect(-4, 0, 146, 30)];
    [[self toolButton:23] setFrame:NSMakeRect(145, 0, 172, 30)];
    [[self toolButton:24] setFrame:NSMakeRect(pw - 197, 0, 197, 30)];
  } else if (tab == 1) {
    [backupInfo setFrame:NSMakeRect(0, ph - 76, pw, 72)];
    [listScroll setFrame:NSMakeRect(0, 49, pw, MAX(100, ph - 133))];
    CGFloat tableWidth =
        MAX(300, [[listScroll contentView] bounds].size.width - 6);
    CGFloat widths[] = {tableWidth * .43, tableWidth * .36, tableWidth * .21};
    int i = 0;
    for (NSTableColumn *c in [list tableColumns]) {
      [c setMinWidth:60];
      [c setWidth:widths[i++]];
    }
    CGFloat x = -4;
    int tags[] = {30, 31, 32, 33};
    CGFloat sizes[] = {148, 120, 120, 158};
    for (int j = 0; j < 4; j++) {
      [[self toolButton:tags[j]] setFrame:NSMakeRect(x, 3, sizes[j], 32)];
      x += sizes[j] + 8;
    }
  } else {
    [search setFrame:NSMakeRect(0, ph - 31, MAX(200, pw - 250), 28)];
    [logFilter setFrame:NSMakeRect(pw - 242, ph - 33, 242, 30)];
    [textScroll setFrame:NSMakeRect(0, 0, pw, ph - 43)];
  }
}
- (void)tick:(id)sender {
  if (![[content window] isVisible] || [[content window] isMiniaturized] ||
      [NSApp isHidden] || [content isHiddenOrHasHiddenAncestor] ||
      settings || busy || mutation)
    return;
  if ([tabs selectedSegment] != 1)
    [self reload:nil];
}
- (NSDictionary *)params {
  NSArray *hours = [NSArray arrayWithObjects:[NSNumber numberWithInt:1],
                                             [NSNumber numberWithInt:24],
                                             [NSNumber numberWithInt:168],
                                             [NSNumber numberWithInt:720], nil];
  NSMutableDictionary *p = [NSMutableDictionary
      dictionaryWithObject:[hours objectAtIndex:[period indexOfSelectedItem]]
                    forKey:@"hours"];
  if (search)
    [p setObject:[search stringValue] forKey:@"search"];
  if (logFilter)
    [p setObject:[NSNumber numberWithBool:[logFilter indexOfSelectedItem] == 1]
          forKey:@"errors"];
  return p;
}
- (void)controlTextDidChange:(NSNotification *)n {
  if ([n object] != search)
    return;
  [searchTimer invalidate];
  [searchTimer release];
  searchTimer =
      [[NSTimer scheduledTimerWithTimeInterval:.35
                                        target:self
                                      selector:@selector(periodChanged:)
                                      userInfo:nil
                                       repeats:NO] retain];
}
- (void)reload:(id)sender {
  if (!label || mutation)
    return;
  if (busy)
    return;
  NSString *action =
      [[NSArray arrayWithObjects:@"overview", @"backups", @"logs", nil]
          objectAtIndex:[tabs selectedSegment]];
  [self request:action params:[self params] mutating:NO];
}
- (void)request:(NSString *)action
         params:(NSDictionary *)params
       mutating:(BOOL)mutating {
  if ([[[owner workspaceSelection] objectForKey:@"orphaned"] boolValue] &&
      ![action isEqual:@"backups"] && ![action isEqual:@"verify"] &&
      ![action isEqual:@"backup-now"])
    return;
  if (mutating && mutation)
    return;
  if (mutating)
    mutation = YES;
  else
    busy = YES;
  NSDictionary *job = [NSDictionary
      dictionaryWithObjectsAndKeys:action, @"action",
                                   params ?: [NSDictionary dictionary],
                                   @"params", label ?: @"", @"label",
                                   [NSNumber
                                       numberWithUnsignedInteger:revision],
                                   @"revision",
                                   [NSNumber numberWithBool:mutating],
                                   @"mutating", nil];
  if (mutating)
    [feedback setStringValue:@"Выполняется… Остальные разделы доступны."];
  NSInvocationOperation *op =
      [[[NSInvocationOperation alloc] initWithTarget:self
                                            selector:@selector(perform:)
                                              object:job] autorelease];
  [operations addOperation:op];
}
- (void)perform:(NSDictionary *)job {
  NSAutoreleasePool *pool = [NSAutoreleasePool new];
  NSDictionary *result = nil;
  NSString *action = [job objectForKey:@"action"];
  @try {
    if ([action isEqual:@"connect"] || [action isEqual:@"tunnel-policy"])
      result = DeskSendControlWait([job objectForKey:@"params"]);
    else if ([action isEqual:@"overview"] || [action isEqual:@"logs"] || [action isEqual:@"backups"])
      result = ALMetricsRequest(action, [job objectForKey:@"label"], [job objectForKey:@"params"]);
    else {
      NSTask *t = [[[NSTask alloc] init] autorelease];
      NSPipe *out = [NSPipe pipe];
      [t setStandardOutput:out];
      [t setStandardError:[NSFileHandle fileHandleWithNullDevice]];
      if ([action isEqual:@"restore"]) {
        NSDictionary *p = [job objectForKey:@"params"];
        NSString *source = [NSString
            stringWithFormat:
                @"do shell script \"/usr/local/libexec/artemlab-services "
                @"restore %@ %@\" with administrator privileges",
                [p objectForKey:@"app"], [p objectForKey:@"snapshot"]];
        [t setLaunchPath:@"/usr/bin/osascript"];
        [t setArguments:[NSArray arrayWithObjects:@"-e", source, nil]];
        [t launch];
        [[out fileHandleForReading] readDataToEndOfFile];
        [t waitUntilExit];
        result = [NSDictionary
            dictionaryWithObjectsAndKeys:
                [NSNumber numberWithBool:[t terminationStatus] == 0], @"ok",
                [t terminationStatus] == 0
                    ? @"Восстановлено. Предварительная копия сохранена."
                    : @"Восстановление не выполнено. Проверьте состояние "
                      @"службы.",
                @"message", nil];
      } else {
        NSPipe *input = [NSPipe pipe];
        [t setStandardInput:input];
        [t setLaunchPath:@"/opt/local/bin/python3.12"];
        [t setArguments:[NSArray
                            arrayWithObjects:@"-I", @"-B",
                                             [RootPath
                                                 stringByAppendingPathComponent:
                                                     @"Tools/maintenance.py"],
                                             action,
                                             [job objectForKey:@"label"], nil]];
        NSString *err = nil;
        NSData *raw = [NSPropertyListSerialization
            dataFromPropertyList:[job objectForKey:@"params"]
                          format:NSPropertyListBinaryFormat_v1_0
                errorDescription:&err];
        [t launch];
        [[input fileHandleForWriting] writeData:raw];
        [[input fileHandleForWriting] closeFile];
        NSData *d = [[out fileHandleForReading] readDataToEndOfFile];
        NSPropertyListFormat fmt;
        result = [NSPropertyListSerialization
            propertyListFromData:d
                mutabilityOption:NSPropertyListImmutable
                          format:&fmt
                errorDescription:&err];
      }
    }
  } @catch (NSException *e) {
  }
  NSMutableDictionary *packet =
      [NSMutableDictionary dictionaryWithDictionary:job];
  [packet
      setObject:result
                    ?: [NSDictionary dictionaryWithObjectsAndKeys:
                                         [NSNumber numberWithBool:NO], @"ok",
                                         @"Не удалось выполнить операцию.",
                                         @"error", nil]
         forKey:@"result"];
  [self performSelectorOnMainThread:@selector(finished:)
                         withObject:packet
                      waitUntilDone:NO];
  [pool drain];
}
- (void)finished:(NSDictionary *)packet {
  BOOL changed = [[packet objectForKey:@"mutating"] boolValue];
  if (changed)
    mutation = NO;
  else
    busy = NO;
  if ([[packet objectForKey:@"revision"] unsignedIntegerValue] != revision) {
    [self reload:nil];
    return;
  }
  if ([content isHiddenOrHasHiddenAncestor] &&
      [[packet objectForKey:@"action"] isEqual:@"overview"])
    return;
  NSDictionary *r = [packet objectForKey:@"result"];
  if (![[r objectForKey:@"ok"] boolValue]) {
    [feedback setStringValue:[r objectForKey:@"error"]?:[r objectForKey:@"message"]?:@"Операция не выполнена"];
    return;
  }
  NSString *action = [packet objectForKey:@"action"];
  [feedback setStringValue:[r objectForKey:@"message"] ?: @""];
  if ([action isEqual:@"overview"]) {
    [publications release];
    publications = [[r objectForKey:@"publications"] copy];
    [finderPaths release]; finderPaths = [[r objectForKey:@"finder_paths"] copy];
    [localURL release]; localURL = [[r objectForKey:@"local_url"] copy];
    [[self toolButton:23] setEnabled:[finderPaths count] > 0];
    NSDictionary *p =
        [publications count] ? [publications objectAtIndex:0] : nil;
    BOOL live = [[p objectForKey:@"connected"] boolValue];
    BOOL utility = [[[owner workspaceSelection] objectForKey:@"role"] isEqual:@"utility"];
    BOOL localOK = [[r objectForKey:@"health"] hasPrefix:@"Сервер отвечает"];
    [connectButton setHidden:utility];
    [openButton setHidden:utility];
    if (utility) p = nil;
    [tunnelAutoButton setHidden:p == nil];
    [tunnelAutoButton setEnabled:!mutation];
    [tunnelAutoButton setState:[[p objectForKey:@"automatic"] boolValue]
                                   ? NSOnState
                                   : NSOffState];
    [connection
        setStringValue:
            [NSString
                stringWithFormat:
                    @"%@\n%@%@\n%@", [r objectForKey:@"health"] ?: @"",
                    [[r objectForKey:@"local_address"] length] ? @"Локально: "
                                                               : @"",
                    [r objectForKey:@"local_address"] ?: @"",
                    p ? [NSString stringWithFormat:@"%@\n%@",
                                                   localOK && !live ? @"Локально работает, внешний доступ недоступен"
                                                                    : [NSString stringWithFormat:@"Интернет: %@",[p objectForKey:@"date"]],
                                                   [p objectForKey:@"url"]]
                      : (utility ? @"" : @"Внешний адрес не настроен")]];
    [connectButton
        setTitle:p ? (live ? @"Отключить адрес" : @"Подключить адрес")
                   : @"Добавить туннель…"];
    [connectButton setEnabled:YES];
    [openButton setTitle:@"Открыть адрес…"];
    [openButton setEnabled:[localURL length] || [[p objectForKey:@"url"] length]];
    NSDictionary *t = [r objectForKey:@"traffic"];
    BOOL measured = [[r objectForKey:@"has_samples"] boolValue];
    [metrics
        setStringValue:
            measured
                ? [NSString
                      stringWithFormat:@"За выбранный период: %@ соед. · ↓ %@ "
                                       @"· ↑ %@ · активно %@",
                                       [t objectForKey:@"connections"],
                                       WBytes([[t objectForKey:@"bytes_in"]
                                           unsignedLongLongValue]),
                                       WBytes([[t objectForKey:@"bytes_out"]
                                           unsignedLongLongValue]),
                                       [t objectForKey:@"active"]]
                : @"За выбранный период пока нет измерений трафика."];
    [cpuChart setRangeStart:[[r objectForKey:@"range_start"] doubleValue]
                        end:[[r objectForKey:@"range_end"] doubleValue]];
    [ramChart setRangeStart:[[r objectForKey:@"range_start"] doubleValue]
                        end:[[r objectForKey:@"range_end"] doubleValue]];
    [cpuChart setPoints:[r objectForKey:@"cpu_series"]
                   bars:NO
                caption:@"CPU • %"];
    [ramChart setPoints:[r objectForKey:@"ram_series"]
                   bars:NO
                caption:@"Память • МБ"];
    [chart setRangeStart:[[r objectForKey:@"range_start"] doubleValue]
                     end:[[r objectForKey:@"range_end"] doubleValue]];
    [chart setPoints:[r objectForKey:@"series"]
                bars:NO
             caption:@"Передача через CloudPub • КБ/с"];
    [feedback
        setStringValue:
            ([[r objectForKey:@"history_enabled"] boolValue]
             ? @"История сохраняется каждые 5 минут. Срок хранения — 30 дней."
             : @"Новые измерения доступны в памяти, пока работает сборщик.")];
    BOOL networkService = [[r objectForKey:@"port"] intValue] > 0;
    [period setHidden:NO];
    [chart setHidden:!networkService];
    [metrics setHidden:!networkService];
    for (int tag = 20; tag <= 22; tag++)
      [[self toolButton:tag] setHidden:!networkService];
    if (!networkService) {
      NSString *explanation =
          [label isEqual:@"home.artemlab.personal-apps-backup"]
              ? @"Проверяет необходимость копий после включения и каждый час "
                @"работы Mac.\nЧастота, папка и хранение задаются в разделе "
                @"«Копии» нужного приложения."
          : [label isEqual:@"home.artemlab.cooling"]
              ? @"Системная служба управления вентиляторами и температурой "
                @"Mac.\nДля повседневной работы дополнительные настройки не "
                @"нужны."
          : [label isEqual:@"home.artemlab.fail2ban"]
              ? @"Системная защита SSH от перебора паролей.\nСостояние "
                @"процесса — сверху, сообщения доступны в журналах."
              : @"Локальный порт не задан. Состояние процесса и сообщения "
                @"доступны в панели.\nПараметры запуска своей службы можно "
                @"изменить в настройках.";
      if ([label isEqual:@"home.artemlab.resource-sampler"]) {
        explanation = @"С открытой панелью текущие измерения доступны в памяти. Круглосуточная история сохраняет сводку каждые 5 минут в течение 30 дней.";
        NSButton *history = [self toolButton:27];
        [history setState:[[r objectForKey:@"history_enabled"] boolValue] ? NSOnState : NSOffState];
        [history setEnabled:!mutation];
      }
      [connection setStringValue:explanation];
      [feedback setStringValue:@"Системные службы работают независимо от "
                               @"открытого окна панели."];
    }
  } else if ([action isEqual:@"backups"]) {
    [lastBackup release];
    lastBackup = [r copy];
    [rows release];
    rows = [[r objectForKey:@"rows"] copy];
    [list reloadData];
    if ([rows count])
      [list selectRowIndexes:[NSIndexSet indexSetWithIndex:0]
          byExtendingSelection:NO];
    BOOL supported = [[r objectForKey:@"supported"] boolValue];
    for (int tag = 30; tag <= 33; tag++)
      [[self toolButton:tag] setEnabled:supported];
    NSDictionary *state = [r objectForKey:@"state"];
    NSDictionary *policy = [r objectForKey:@"policy"];
    NSString *device = [r objectForKey:@"same_device"]
        ? ([[r objectForKey:@"same_device"] boolValue] ? @"На диске рабочих данных" : @"На отдельном диске")
        : @"Диск не определён";
    unsigned long long maxBytes = [[policy objectForKey:@"max_bytes"] unsignedLongLongValue];
    NSString *limit = maxBytes ? WBytes(maxBytes) : @"без лимита";
    NSString *details = [state objectForKey:@"error"] ?: [r objectForKey:@"message"];
    [[self toolButton:30] setEnabled:supported && [[r objectForKey:@"data_present"] boolValue] &&
        [[r objectForKey:@"destination_available"] boolValue]];
    [backupInfo setStringValue:supported ?
        [NSString stringWithFormat:@"Последняя успешная копия: %@\n%@ · %@ / %@\n%@\n%@",
            [r objectForKey:@"success_title"] ?: @"ещё нет", device,
            WBytes([[r objectForKey:@"destination_bytes"] unsignedLongLongValue]), limit,
            [policy objectForKey:@"destination"], details] : [r objectForKey:@"message"]];
    [self tableViewSelectionDidChange:nil];
    if (!supported && [[r objectForKey:@"manage_url"] length]) {
      [[self toolButton:30] setTitle:@"Открыть RepoVault…"];
      [[self toolButton:30] setEnabled:YES];
    }
  } else if ([action isEqual:@"logs"]) {
    [text setString:[r objectForKey:@"text"] ?: @""];
  } else if (![action isEqual:@"verify"]) {
    [owner workspaceRefresh];
    [self reload:nil];
  }
}
- (NSInteger)numberOfRowsInTableView:(NSTableView *)t {
  return [rows count];
}
- (id)tableView:(NSTableView *)t
    objectValueForTableColumn:(NSTableColumn *)c
                          row:(NSInteger)i {
  NSDictionary *r = [rows objectAtIndex:i];
  return [[c identifier] isEqual:@"size"]
             ? WBytes([[r objectForKey:@"size"] unsignedLongLongValue])
             : [r objectForKey:[c identifier]];
}
- (NSDictionary *)selectedRow {
  NSInteger i = [list selectedRow];
  return i >= 0 && i < (NSInteger)[rows count] ? [rows objectAtIndex:i] : nil;
}
- (void)tableViewSelectionDidChange:(NSNotification *)n {
  NSDictionary *r = [self selectedRow];
  [[self toolButton:32] setEnabled:r != nil && !mutation];
  [[self toolButton:33]
      setEnabled:[[r objectForKey:@"complete"] boolValue] &&
                 (![r objectForKey:@"restorable"] ||
                  [[r objectForKey:@"restorable"] boolValue]) &&
                 !mutation];
}
- (void)addMenuItem:(NSString *)title value:(id)value action:(SEL)action to:(NSMenu *)menu {
  NSMenuItem *item = [menu addItemWithTitle:title action:action keyEquivalent:@""];
  [item setTarget:self];
  [item setRepresentedObject:value];
}
- (void)openSelectedURL:(NSMenuItem *)item {
  [[NSWorkspace sharedWorkspace] openURL:[item representedObject]];
}
- (void)openSelectedFolder:(NSMenuItem *)item {
  NSString *path = [item representedObject];
  if (![[NSWorkspace sharedWorkspace] openFile:path])
    [feedback setStringValue:@"Папка недоступна."];
}
- (void)tool:(NSButton *)sender {
  NSInteger tag = [sender tag];
  NSDictionary *s = [owner workspaceSelection];
  if ([[s objectForKey:@"orphaned"] boolValue] && (tag < 30 || tag > 32))
    return;
  if (tag == 27) {
    [sender setEnabled:NO];
    [self request:@"set-history-policy"
           params:[NSDictionary dictionaryWithObject:[NSNumber numberWithBool:[sender state] == NSOnState] forKey:@"enabled"]
         mutating:YES];
    return;
  }
  if (tag == 10) {
    [owner workspaceAction:[[s objectForKey:@"pid"] intValue] > 0 ||
                                   ([[s objectForKey:@"scheduled"] boolValue] &&
                                    [[s objectForKey:@"loaded"] boolValue])
                               ? 1
                               : 0];
    return;
  }
  if (tag == 11) {
    [owner workspaceAction:2];
    return;
  }
  if (tag == 12) {
    [owner workspaceAction:[autoButton state] == NSOnState ? 30 : 31];
    return;
  }
  if (tag == 24) {
    [owner workspaceAction:10];
    return;
  }
  if (tag == 25) {
    [owner workspaceAction:14];
    return;
  }
  NSDictionary *p = [publications count] ? [publications objectAtIndex:0] : nil;
  if (tag == 26 && p) {
    NSDictionary *fields = [NSDictionary
        dictionaryWithObjectsAndKeys:[p objectForKey:@"route_guid"] ?: @"",
                                     @"route",
                                     [NSNumber numberWithBool:[tunnelAutoButton
                                                                  state] ==
                                                              NSOnState],
                                     @"automatic", nil];
    [self request:@"tunnel-policy"
           params:[NSDictionary dictionaryWithObjectsAndKeys:
                                    @"publication-policy", @"action",
                                    [p objectForKey:@"profile_id"], @"id",
                                    fields, @"fields", nil]
         mutating:YES];
    return;
  }
  if (tag == 20 && !p) {
    [owner workspaceCreateTunnel];
    return;
  }
  if (tag == 20 && p) {
    [self request:@"connect"
           params:[NSDictionary
                      dictionaryWithObjectsAndKeys:
                          [[p objectForKey:@"connected"] boolValue] ? @"stop"
                                                                    : @"start",
                          @"action", [p objectForKey:@"profile_id"], @"id",
                          [p objectForKey:@"route_guid"] ?: @"", @"route", nil]
         mutating:YES];
    return;
  }
  if (tag == 21) {
    NSMenu *menu = [[[NSMenu alloc] initWithTitle:@"Открыть адрес"] autorelease];
    NSURL *local = [localURL length] ? [NSURL URLWithString:localURL] : nil;
    NSString *remoteValue = [p objectForKey:@"url"];
    NSURL *remote = [remoteValue length] ? [NSURL URLWithString:remoteValue] : nil;
    if ([[local host] isEqual:@"127.0.0.1"] &&
        ([[local scheme] isEqual:@"http"] || [[local scheme] isEqual:@"https"]))
      [self addMenuItem:@"Локальный адрес" value:local action:@selector(openSelectedURL:) to:menu];
    if ([[remote scheme] isEqual:@"https"] && [[remote host] length] && ![remote user] && ![remote password])
      [self addMenuItem:@"Внешний адрес" value:remote action:@selector(openSelectedURL:) to:menu];
    if ([menu numberOfItems])
      [NSMenu popUpContextMenu:menu withEvent:[NSApp currentEvent] forView:sender];
    return;
  }
  if (tag == 22) {
    if (p)
      [owner
          workspaceOpenTunnels:[p objectForKey:@"route_guid"] &&
                                       [[p objectForKey:@"route_guid"] length]
                                   ? [p objectForKey:@"route_guid"]
                                   : [p objectForKey:@"profile_id"]];
    else
      [owner workspaceCreateTunnel];
    return;
  }
  if (tag == 23) {
    NSMenu *menu = [[[NSMenu alloc] initWithTitle:@"Показать в Finder"] autorelease];
    NSArray *keys = [NSArray arrayWithObjects:@"source", @"data", @"logs", @"backups", nil];
    NSArray *names = [NSArray arrayWithObjects:@"Проект", @"Данные", @"Журналы", @"Копии", nil];
    for (NSUInteger i = 0; i < [keys count]; i++) {
      NSString *path = [finderPaths objectForKey:[keys objectAtIndex:i]];
      if ([path isAbsolutePath])
        [self addMenuItem:[names objectAtIndex:i] value:path action:@selector(openSelectedFolder:) to:menu];
    }
    if ([menu numberOfItems])
      [NSMenu popUpContextMenu:menu withEvent:[NSApp currentEvent] forView:sender];
    return;
  }
  if (tag == 30 && [[lastBackup objectForKey:@"manage_url"] length]) {
    [[NSWorkspace sharedWorkspace]
        openURL:[NSURL URLWithString:[lastBackup objectForKey:@"manage_url"]]];
    return;
  }
  if (tag == 30) {
    [self request:@"backup-now" params:nil mutating:YES];
    return;
  }
  if (tag == 31) {
    [self showSettings];
    return;
  }
  NSDictionary *r = [self selectedRow];
  if ((tag == 32 || tag == 33) && !r)
    return;
  if (tag == 32) {
    [self request:@"verify"
           params:[NSDictionary dictionaryWithObject:[r objectForKey:@"path"]
                                              forKey:@"path"]
         mutating:YES];
    return;
  }
  if (tag == 33) {
    NSAlert *a = [[[NSAlert alloc] init] autorelease];
    [a setMessageText:@"Восстановить выбранную копию?"];
    [a setInformativeText:
            [label hasPrefix:@"home.artemlab.user."]
                ? @"Сначала будет создана копия текущих данных. Служба "
                  @"ненадолго остановится, её папка данных будет целиком "
                  @"заменена выбранной копией. Файлы вне папки данных "
                  @"сохранятся."
                : @"Сначала будет создана копия текущих баз. Сервер ненадолго "
                  @"остановится, базы будут заменены и проверены. Ключи "
                  @"доступа и сертификаты сохранятся."];
    [a addButtonWithTitle:@"Восстановить"];
    [a addButtonWithTitle:@"Отмена"];
    if ([a runModal] != NSAlertFirstButtonReturn)
      return;
    NSString *app =
        [label hasPrefix:@"home.artemlab.user."]
            ? [@"custom-" stringByAppendingString:
                              [label substringFromIndex:[@"home.artemlab.user."
                                                            length]]]
        : [label isEqual:@"home.artemlab.voice-journal"] ? @"journal"
                                                         : @"tasks";
    [self request:@"restore"
           params:[NSDictionary
                      dictionaryWithObjectsAndKeys:app, @"app",
                                                   [r objectForKey:@"id"],
                                                   @"snapshot", nil]
         mutating:YES];
  }
}
- (void)showSettings {
  NSDictionary *p = [lastBackup objectForKey:@"policy"];
  if (!p)
    return;
  settings = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 580, 365)
                                         styleMask:NSTitledWindowMask
                                           backing:NSBackingStoreBuffered
                                             defer:NO];
  [settings setTitle:@"Резервное копирование"];
  NSView *v = [settings contentView];
  policyEnabled = [self button:@"Создавать копии автоматически"
                           tag:40
                        parent:v];
  [policyEnabled setButtonType:NSSwitchButton];
  [policyEnabled setFrame:NSMakeRect(20, 330, 535, 26)];
  [policyEnabled setState:[[p objectForKey:@"enabled"] boolValue] ? NSOnState
                                                                  : NSOffState];
  policyArchiveOrphaned = [self button:@"Архивировать оставленные данные после снятия службы"
                                      tag:44 parent:v];
  [policyArchiveOrphaned setButtonType:NSSwitchButton];
  [policyArchiveOrphaned setFrame:NSMakeRect(20, 297, 535, 26)];
  [policyArchiveOrphaned setState:[[p objectForKey:@"archive_orphaned"] boolValue] ? NSOnState : NSOffState];
  NSTextField *l = WText(@"Частота", 12);
  [l setFrame:NSMakeRect(20, 262, 140, 22)];
  [v addSubview:l];
  policyInterval =
      [[[NSPopUpButton alloc] initWithFrame:NSMakeRect(160, 258, 390, 28)
                                  pullsDown:NO] autorelease];
  [policyInterval
      addItemsWithTitles:[NSArray arrayWithObjects:@"Каждый час",
                                                   @"Каждые 6 часов",
                                                   @"Каждые 12 часов",
                                                   @"Каждый день работы Mac",
                                                   @"Каждые 2 дня",
                                                   @"Каждую неделю", nil]];
  NSArray *hours = [NSArray
      arrayWithObjects:[NSNumber numberWithInt:1], [NSNumber numberWithInt:6],
                       [NSNumber numberWithInt:12], [NSNumber numberWithInt:24],
                       [NSNumber numberWithInt:48],
                       [NSNumber numberWithInt:168], nil];
  [policyInterval
      selectItemAtIndex:[hours
                            indexOfObject:[p objectForKey:@"interval_hours"]]];
  [v addSubview:policyInterval];
  l = WText(@"Хранение", 12);
  [l setFrame:NSMakeRect(20, 225, 140, 22)];
  [v addSubview:l];
  policyRetention =
      [[[NSPopUpButton alloc] initWithFrame:NSMakeRect(160, 221, 390, 28)
                                  pullsDown:NO] autorelease];
  [policyRetention
      addItemsWithTitles:[NSArray arrayWithObjects:@"Все копии — без удаления",
                                                   @"7 дней", @"30 дней",
                                                   @"90 дней", @"1 год", nil]];
  NSArray *days = [NSArray
      arrayWithObjects:[NSNumber numberWithInt:0], [NSNumber numberWithInt:7],
                       [NSNumber numberWithInt:30], [NSNumber numberWithInt:90],
                       [NSNumber numberWithInt:365], nil];
  [policyRetention
      selectItemAtIndex:[days
                            indexOfObject:[p objectForKey:@"retention_days"]]];
  [v addSubview:policyRetention];
  l = WText(@"Лимит, байт", 12);
  [l setFrame:NSMakeRect(20, 182, 140, 22)];
  [v addSubview:l];
  policyLimit = [[[NSTextField alloc] initWithFrame:NSMakeRect(164, 182, 140, 22)] autorelease];
  [policyLimit setStringValue:[[p objectForKey:@"max_bytes"] stringValue] ?: @"0"];
  [v addSubview:policyLimit];
  l = WText(@"0 — без лимита", 11);
  [l setFrame:NSMakeRect(315, 182, 140, 22)];
  [v addSubview:l];
  policyPath = WText([p objectForKey:@"destination"], 11);
  [policyPath setFrame:NSMakeRect(20, 111, 420, 40)];
  [v addSubview:policyPath];
  NSButton *choose = [self button:@"Выбрать…" tag:41 parent:v];
  [choose setFrame:NSMakeRect(442, 116, 115, 30)];
  l = WText(@"Старые копии удаляются по сроку после успешной новой.\n"
            @"Когда лимит исчерпан, новые копии приостанавливаются.",
            11);
  [l setFrame:NSMakeRect(20, 57, 535, 42)];
  [v addSubview:l];
  NSButton *cancel = [self button:@"Отмена" tag:42 parent:v];
  [cancel setFrame:NSMakeRect(300, 13, 116, 32)];
  [cancel setKeyEquivalent:[NSString stringWithFormat:@"%C", (unichar)27]];
  NSButton *save = [self button:@"Сохранить" tag:43 parent:v];
  [save setFrame:NSMakeRect(424, 13, 132, 32)];
  [save setKeyEquivalent:@"\r"];
  for (NSView *sub in [v subviews])
    if ([sub isKindOfClass:[NSButton class]]) {
      [(NSButton *)sub setTarget:self];
      [(NSButton *)sub setAction:@selector(settingsTool:)];
    }
  [NSApp beginSheet:settings
      modalForWindow:[content window]
       modalDelegate:nil
      didEndSelector:NULL
         contextInfo:NULL];
  [NSApp runModalForWindow:settings];
  [NSApp endSheet:settings];
  [settings orderOut:nil];
  [settings release];
  settings = nil;
}
- (void)settingsTool:(NSButton *)b {
  NSInteger tag = [b tag];
  if (tag == 41) {
    NSOpenPanel *p = [NSOpenPanel openPanel];
    [p setCanChooseFiles:NO];
    [p setCanChooseDirectories:YES];
    [p setCanCreateDirectories:YES];
    [p setTitle:@"Папка резервных копий этой службы"];
    if ([p runModal] == NSOKButton)
      [policyPath setStringValue:[p filename]];
    return;
  }
  if (tag == 42) {
    [NSApp stopModal];
    return;
  }
  if (tag != 43)
    return;
  NSArray *h = [NSArray arrayWithObjects:[NSNumber numberWithInt:1],
                                         [NSNumber numberWithInt:6],
                                         [NSNumber numberWithInt:12],
                                         [NSNumber numberWithInt:24],
                                         [NSNumber numberWithInt:48],
                                         [NSNumber numberWithInt:168], nil],
          *d = [NSArray arrayWithObjects:[NSNumber numberWithInt:0],
                                         [NSNumber numberWithInt:7],
                                         [NSNumber numberWithInt:30],
                                         [NSNumber numberWithInt:90],
                                         [NSNumber numberWithInt:365], nil];
  long long maxBytes = 0;
  NSScanner *scanner = [NSScanner scannerWithString:[policyLimit stringValue]];
  if (![scanner scanLongLong:&maxBytes] || ![scanner isAtEnd] || maxBytes < 0) {
    NSBeep();
    [settings makeFirstResponder:policyLimit];
    return;
  }
  NSDictionary *p = [NSDictionary
      dictionaryWithObjectsAndKeys:
          [NSNumber numberWithLongLong:maxBytes], @"max_bytes",
          [NSNumber numberWithBool:[policyArchiveOrphaned state] == NSOnState], @"archive_orphaned",
          [NSNumber numberWithBool:[policyEnabled state] == NSOnState],
          @"enabled", [h objectAtIndex:[policyInterval indexOfSelectedItem]],
          @"interval_hours",
          [d objectAtIndex:[policyRetention indexOfSelectedItem]],
          @"retention_days", [policyPath stringValue], @"destination", nil];
  [NSApp stopModal];
  [self request:@"save-backup-policy"
         params:[NSDictionary dictionaryWithObject:p forKey:@"policy"]
       mutating:YES];
}
- (void)capturePreview:(NSString *)path {
  NSView *v = [[content window] contentView];
  [v display];
  NSBitmapImageRep *r = [v bitmapImageRepForCachingDisplayInRect:[v bounds]];
  [v cacheDisplayInRect:[v bounds] toBitmapImageRep:r];
  [[r representationUsingType:NSPNGFileType
                   properties:[NSDictionary dictionary]] writeToFile:path
                                                          atomically:YES];
  chmod([path fileSystemRepresentation], 0600);
}
@end
