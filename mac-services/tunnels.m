#import "tunnels.h"
#import "control_shared.h"
#import "status_cell.h"
#import "workspace.h"
#include <sys/stat.h>
static NSString*TunnelSupport(){return[NSHomeDirectory()stringByAppendingPathComponent:@"Library/Application Support/CloudPub Desk"];}
static NSTextField*TLabel(NSString*s,CGFloat size){NSTextField*f=[[[NSTextField alloc]initWithFrame:NSZeroRect]autorelease];[f setStringValue:s?:@""];[f setFont:[NSFont systemFontOfSize:size]];[f setEditable:NO];[f setSelectable:NO];[[f cell]setScrollable:NO];[f setBordered:NO];[f setDrawsBackground:NO];return f;}
@interface TunnelPane(Layout)
-(NSString*)url;-(void)readAnalytics:(NSDictionary*)job;-(void)analyticsFinished:(NSDictionary*)packet;-(void)historyChanged:(id)sender;-(void)updateRouteActions;-(void)tool:(NSButton*)sender;-(void)accessChanged:(id)sender;-(void)build;-(void)render;-(void)showEditor:(BOOL)creating;-(void)command:(NSString*)action fields:(NSDictionary*)fields token:(NSString*)token;
@end
@implementation TunnelPane
-(id)init{if((self=[super init])){profiles=[NSArray new];operations=[NSOperationQueue new];[operations setMaxConcurrentOperationCount:1];[self build];[self refresh:nil];[NSTimer scheduledTimerWithTimeInterval:3 target:self selector:@selector(refresh:)userInfo:nil repeats:YES];}return self;}
-(NSView*)view{return content;}
-(NSButton*)button:(NSString*)text tag:(NSInteger)tag parent:(NSView*)parent{NSButton*b=[[[NSButton alloc]initWithFrame:NSZeroRect]autorelease];[b setTitle:text];[b setTag:tag];[b setBezelStyle:NSRoundedBezelStyle];[b setTarget:self];[b setAction:@selector(tool:)];[parent addSubview:b];return b;}
-(void)build{
 content=[[NSView alloc]initWithFrame:NSMakeRect(0,0,1120,688)];[content setAutoresizingMask:NSViewWidthSizable|NSViewHeightSizable];
 split=[[[NSSplitView alloc]initWithFrame:[content bounds]]autorelease];[split setVertical:YES];[split setDelegate:self];[split setDividerStyle:NSSplitViewDividerStyleThin];[split setAutoresizingMask:NSViewWidthSizable|NSViewHeightSizable];[content addSubview:split];
 NSView*left=[[[NSView alloc]initWithFrame:NSMakeRect(0,0,250,688)]autorelease];[split addSubview:left];
 NSScrollView*scroll=[[[NSScrollView alloc]initWithFrame:NSMakeRect(0,51,250,625)]autorelease];[scroll setAutoresizingMask:NSViewWidthSizable|NSViewHeightSizable];[scroll setHasVerticalScroller:YES];[scroll setHasHorizontalScroller:NO];[scroll setAutohidesScrollers:YES];table=[[NSTableView alloc]initWithFrame:[scroll bounds]];[table setHeaderView:nil];[table setRowHeight:42];[table setColumnAutoresizingStyle:NSTableViewUniformColumnAutoresizingStyle];NSTableColumn*c=[[[NSTableColumn alloc]initWithIdentifier:@"name"]autorelease];[c setWidth:235];[c setMinWidth:80];[c setEditable:NO];[c setDataCell:[[[ALStatusCell alloc]initTextCell:@""]autorelease]];[table addTableColumn:c];[table setSelectionHighlightStyle:NSTableViewSelectionHighlightStyleSourceList];[table setDataSource:self];[table setDelegate:self];[table setAllowsEmptySelection:NO];[scroll setDocumentView:table];[left addSubview:scroll];
 listButtons=[[[NSSegmentedControl alloc]initWithFrame:NSMakeRect(10,12,84,27)]autorelease];[listButtons setSegmentCount:2];[listButtons setLabel:@"＋"forSegment:0];[listButtons setLabel:@"−"forSegment:1];[[listButtons cell]setTrackingMode:NSSegmentSwitchTrackingMomentary];[listButtons setTarget:self];[listButtons setAction:@selector(listTool:)];[left addSubview:listButtons];

 detail=[[[NSView alloc]initWithFrame:NSMakeRect(251,0,869,688)]autorelease];
 [split addSubview:detail];[split setPosition:250 ofDividerAtIndex:0];
 title=TLabel(@"Туннели",22);[[title cell]setWraps:YES];[[title cell]setScrollable:NO];
 state=TLabel(@"",13);resources=TLabel(@"CPU — · Память —",14);[resources setFont:[NSFont boldSystemFontOfSize:14]];
 target=TLabel(@"",12);addresses=TLabel(@"",12);feedback=TLabel(@"",11);agentStatus=TLabel(@"",11);
 routeHeading=TLabel(@"Маршруты",12);[routeHeading setFont:[NSFont boldSystemFontOfSize:12]];
 trafficSummary=TLabel(@"Читаем историю…",12);
 for(NSView*v in[NSArray arrayWithObjects:title,state,resources,target,addresses,feedback,agentStatus,routeHeading,trafficSummary,nil])[detail addSubview:v];
 connect=[self button:@"Подключить"tag:3 parent:detail];edit=[self button:@"Настроить…"tag:4 parent:detail];
 [self button:@"Открыть адрес"tag:5 parent:detail];[self button:@"Копировать адрес"tag:6 parent:detail];
 routeScroll=[[[NSScrollView alloc]initWithFrame:NSZeroRect]autorelease];[routeScroll setHasVerticalScroller:YES];[routeScroll setHasHorizontalScroller:NO];[routeScroll setAutohidesScrollers:YES];[routeScroll setBorderType:NSBezelBorder];
 routeTable=[[[NSTableView alloc]initWithFrame:NSZeroRect]autorelease];[routeTable setRowHeight:25];[routeTable setAllowsEmptySelection:NO];[routeTable setColumnAutoresizingStyle:NSTableViewUniformColumnAutoresizingStyle];
 NSArray*columns=[NSArray arrayWithObjects:@"Служба",@"Локальное подключение",@"Состояние маршрута",nil];
 NSArray*keys=[NSArray arrayWithObjects:@"name",@"local",@"status",nil];
 for(int i=0;i<3;i++){NSTableColumn*c=[[[NSTableColumn alloc]initWithIdentifier:[keys objectAtIndex:i]]autorelease];[[c headerCell]setStringValue:[columns objectAtIndex:i]];[c setEditable:NO];[[c dataCell]setFont:[NSFont systemFontOfSize:12]];[c setMinWidth:100];[c setWidth:190];[routeTable addTableColumn:c];}
 [routeTable setDataSource:self];[routeTable setDelegate:self];[routeTable setTarget:self];[routeTable setDoubleAction:@selector(openRoute:)];[routeScroll setDocumentView:routeTable];[detail addSubview:routeScroll];
 divider=[[[NSBox alloc]initWithFrame:NSZeroRect]autorelease];[divider setBoxType:NSBoxSeparator];[detail addSubview:divider];
 analyticsTabs=[[[NSSegmentedControl alloc]initWithFrame:NSZeroRect]autorelease];[analyticsTabs setSegmentCount:2];[analyticsTabs setSegmentStyle:NSSegmentStyleRounded];[analyticsTabs setLabel:@"Трафик"forSegment:0];[analyticsTabs setLabel:@"События"forSegment:1];[analyticsTabs setWidth:105 forSegment:0];[analyticsTabs setWidth:105 forSegment:1];[analyticsTabs setSelectedSegment:0];[analyticsTabs setTarget:self];[analyticsTabs setAction:@selector(historyChanged:)];[detail addSubview:analyticsTabs];
 historyPeriod=[[[NSPopUpButton alloc]initWithFrame:NSZeroRect pullsDown:NO]autorelease];[historyPeriod addItemsWithTitles:[NSArray arrayWithObjects:@"Последний час",@"Последние сутки",@"Последние 7 дней",@"Последние 30 дней",nil]];[historyPeriod setTarget:self];[historyPeriod setAction:@selector(historyChanged:)];[detail addSubview:historyPeriod];
 trafficChart=[[[FlowChart alloc]initWithFrame:NSZeroRect]autorelease];[detail addSubview:trafficChart];
 eventScroll=[[[NSScrollView alloc]initWithFrame:NSZeroRect]autorelease];[eventScroll setHasVerticalScroller:YES];[eventScroll setHasHorizontalScroller:NO];[eventScroll setBorderType:NSBezelBorder];
 eventText=[[[NSTextView alloc]initWithFrame:NSMakeRect(0,0,500,200)]autorelease];[eventText setEditable:NO];[eventText setRichText:NO];[eventText setFont:[NSFont userFixedPitchFontOfSize:11]];[eventText setTextContainerInset:NSMakeSize(10,8)];[eventText setHorizontallyResizable:NO];[eventText setAutoresizingMask:NSViewWidthSizable];[[eventText textContainer]setWidthTracksTextView:YES];[eventScroll setDocumentView:eventText];[detail addSubview:eventScroll];
 [detail setPostsFrameChangedNotifications:YES];[[NSNotificationCenter defaultCenter]addObserver:self selector:@selector(layoutChanged:)name:NSViewFrameDidChangeNotification object:detail];[self layout];
}
-(NSDictionary*)selected{NSInteger i=[table selectedRow];return i>=0&&i<(NSInteger)[profiles count]?[profiles objectAtIndex:i]:nil;}
-(void)selectProfile:(NSString*)identity{[selection release];selection=[identity copy];[self refresh:nil];}
-(void)refresh:(id)sender{if(editor||![[content window]isVisible]||[content isHiddenOrHasHiddenAncestor])return;NSString*chosen=selection?:[[self selected]objectForKey:@"id"];[chosen retain];NSArray*p=[NSArray arrayWithContentsOfFile:[TunnelSupport()stringByAppendingPathComponent:@"Profiles.plist"]];[profiles release];profiles=[p isKindOfClass:[NSArray class]]?[p copy]:[NSArray new];[states release];states=[[NSDictionary dictionaryWithContentsOfFile:[TunnelSupport()stringByAppendingPathComponent:@"EngineState.plist"]]copy];reloadingProfiles=YES;[table reloadData];NSInteger row=0;for(NSDictionary*item in profiles){if([[item objectForKey:@"id"]isEqual:chosen])break;row++;}if(row>=(NSInteger)[profiles count])row=0;if([profiles count])[table selectRowIndexes:[NSIndexSet indexSetWithIndex:row]byExtendingSelection:NO];reloadingProfiles=NO;[chosen release];[selection release];selection=nil;[self render];}
-(void)layoutChanged:(NSNotification*)note{[self layout];}
-(CGFloat)splitView:(NSSplitView*)s constrainMinCoordinate:(CGFloat)p ofSubviewAt:(NSInteger)i{return 190;}
-(CGFloat)splitView:(NSSplitView*)s constrainMaxCoordinate:(CGFloat)p ofSubviewAt:(NSInteger)i{return[s bounds].size.width-650;}
-(void)layout {
 [detail setNeedsDisplay:YES];[resources setNeedsDisplay:YES];
 CGFloat w=[detail bounds].size.width,h=[detail bounds].size.height,pw=w-40;
 CGFloat extra=[[title stringValue]sizeWithAttributes:[NSDictionary dictionaryWithObject:[NSFont systemFontOfSize:22]forKey:NSFontAttributeName]].width>pw?26:0;
 CGFloat top=h-extra;
 [title setFrame:NSMakeRect(20,top-45,pw,29+extra)];
 [state setFrame:NSMakeRect(21,top-70,pw,21)];
 [resources setFrame:NSMakeRect(21,top-96,pw,23)];
 [connect setFrame:NSMakeRect(16,top-135,170,32)];[edit setFrame:NSMakeRect(196,top-135,145,32)];
 [routeHeading setFrame:NSMakeRect(21,top-165,pw,20)];
 CGFloat rh=[routeRows count]>1?75:50;
 [routeScroll setFrame:NSMakeRect(20,top-171-rh,pw,rh)];
 CGFloat widths[]={pw*.29,pw*.35,pw*.36};int c=0;for(NSTableColumn*column in[routeTable tableColumns])[column setWidth:widths[c++]-2];
 CGFloat routeBottom=top-171-rh;
 [addresses setFrame:NSMakeRect(21,routeBottom-26,pw,21)];
 for(NSView*v in[detail subviews])if([v isKindOfClass:[NSButton class]]){NSInteger tag=[(NSButton*)v tag];if(tag==5)[v setFrame:NSMakeRect(16,routeBottom-62,160,32)];if(tag==6)[v setFrame:NSMakeRect(182,routeBottom-62,180,32)];}
 [target setFrame:NSMakeRect(21,routeBottom-111,pw,42)];
 [divider setFrame:NSMakeRect(20,routeBottom-119,pw,1)];
 CGFloat historyTop=routeBottom-161;
 [analyticsTabs setFrame:NSMakeRect(18,historyTop,230,32)];
 [historyPeriod setFrame:NSMakeRect(w-225,historyTop,205,30)];
 [trafficSummary setFrame:NSMakeRect(21,historyTop-28,pw,22)];
 NSRect plot=NSMakeRect(20,50,pw,MAX(100,historyTop-82));
 [trafficChart setFrame:plot];[eventScroll setFrame:NSMakeRect(20,50,pw,MAX(100,historyTop-55))];
 BOOL events=[analyticsTabs selectedSegment]==1;[trafficChart setHidden:events];[trafficSummary setHidden:events];[eventScroll setHidden:!events];
 [agentStatus setFrame:NSMakeRect(21,27,pw,19)];[feedback setFrame:NSMakeRect(21,5,pw,19)];
}
static NSString*TunnelBytes(double n){NSArray*u=[NSArray arrayWithObjects:@"Б",@"КБ",@"МБ",@"ГБ",nil];int i=0;while(n>=1024&&i<3){n/=1024;i++;}return[NSString stringWithFormat:@"%.1f %@",n,[u objectAtIndex:i]];}
-(void)historyChanged:(id)sender{if(sender==historyPeriod)lastAnalytics=0;[self layout];[self render];}
-(void)openRoute:(id)sender{[self tool:(id)[NSNumber numberWithInt:5]];}
-(void)updateRouteActions {
 NSInteger i=[routeTable selectedRow];NSDictionary*r=i>=0&&i<(NSInteger)[routeRows count]?[routeRows objectAtIndex:i]:nil;
 NSString*u=[r objectForKey:@"url"];[addresses setStringValue:[u length]?u:@"Адрес появится после подключения."];
 for(NSView*v in[detail subviews])if([v isKindOfClass:[NSButton class]]&&([(NSButton*)v tag]==5||[(NSButton*)v tag]==6))[(NSButton*)v setEnabled:[u hasPrefix:@"https://"]];
}
-(void)readAnalytics:(NSDictionary*)job {
 NSAutoreleasePool*pool=[NSAutoreleasePool new];NSDictionary*result=nil;
 @try{NSTask*t=[[[NSTask alloc]init]autorelease];NSPipe*out=[NSPipe pipe];[t setLaunchPath:@"/opt/local/bin/python3.12"];[t setArguments:[NSArray arrayWithObjects:@"-I",@"-B",[[NSBundle mainBundle]pathForResource:@"tunnel_readout"ofType:@"py"],[job objectForKey:@"id"],[[job objectForKey:@"hours"]description],nil]];[t setStandardOutput:out];[t setStandardError:[NSFileHandle fileHandleWithNullDevice]];[t launch];NSData*raw=[[out fileHandleForReading]readDataToEndOfFile];NSPropertyListFormat fmt;NSString*error=nil;result=[NSPropertyListSerialization propertyListFromData:raw mutabilityOption:NSPropertyListImmutable format:&fmt errorDescription:&error];}@catch(NSException*e){}
 NSMutableDictionary*packet=[NSMutableDictionary dictionaryWithDictionary:job];[packet setObject:result?:[NSDictionary dictionary]forKey:@"result"];[self performSelectorOnMainThread:@selector(analyticsFinished:)withObject:packet waitUntilDone:NO];[pool drain];
}
-(void)analyticsFinished:(NSDictionary*)packet {
 reading=NO;
 if(![[packet objectForKey:@"id"]isEqual:[[self selected]objectForKey:@"id"]]||[[packet objectForKey:@"hours"]intValue]!=analyticsHours)return;
 NSDictionary*r=[packet objectForKey:@"result"];
 if(![[r objectForKey:@"ok"]boolValue]){[trafficSummary setStringValue:@"История пока недоступна."];[eventText setString:@"Не удалось прочитать события."];return;}
 [trafficChart setRangeStart:[[r objectForKey:@"range_start"]doubleValue]end:[[r objectForKey:@"range_end"]doubleValue]];
 [trafficChart setPoints:[r objectForKey:@"series"]bars:NO caption:@"Передача • КБ/с"];
 NSDictionary*totals=[r objectForKey:@"totals"];
 [trafficSummary setStringValue:[NSString stringWithFormat:@"За период: ↓ %@   ↑ %@   Соединений: %@",TunnelBytes([[totals objectForKey:@"bytes_in"]doubleValue]),TunnelBytes([[totals objectForKey:@"bytes_out"]doubleValue]),[totals objectForKey:@"connections"]?:@"0"]];
 [eventText setString:[r objectForKey:@"log"]?:@"Событий за период нет."];
}
-(void)render {
 NSDictionary*p=[self selected];NSString*identity=[p objectForKey:@"id"]?:@"";
 NSDictionary*s=[[states objectForKey:@"profiles"]objectForKey:identity];
 BOOL running=[[s objectForKey:@"running"]boolValue],fresh=[[states objectForKey:@"updated"]doubleValue]>[[NSDate date]timeIntervalSince1970]-12;
 NSDictionary*resource=[NSDictionary dictionaryWithContentsOfFile:[TunnelSupport()stringByAppendingPathComponent:@"TunnelResources.plist"]];
 NSDictionary*usage=[[resource objectForKey:@"profiles"]objectForKey:identity],*agent=[resource objectForKey:@"agent"];
 BOOL measured=[usage count]>0&&[[resource objectForKey:@"updated"]doubleValue]>[[NSDate date]timeIntervalSince1970]-65;
 [resources setStringValue:measured?[NSString stringWithFormat:@"CPU %@%%     Память %.1f МБ     Работает %@",[usage objectForKey:@"cpu"]?:@"0",[[usage objectForKey:@"rss_kib"]doubleValue]/1024,[usage objectForKey:@"uptime"]?:@"—"]:@"CPU —     Память —     Нет свежих измерений"];
 [title setStringValue:[p objectForKey:@"name"]?:@"Добавьте профиль соединения"];
 [state setStringValue:!p?@"Нажмите ＋, чтобы подключить локальное приложение":fresh?([s objectForKey:@"status"]?:@"Отключено"):@"Фоновый агент не отвечает"];
 [state setTextColor:fresh&&running?[NSColor colorWithCalibratedRed:.15 green:.43 blue:.25 alpha:1]:[NSColor controlTextColor]];
 NSString*adapter=[p objectForKey:@"adapter"];BOOL automatic=[p objectForKey:@"autoResume"]?[[p objectForKey:@"autoResume"]boolValue]:([adapter isEqual:@"repovault"]||[adapter isEqual:@"personal-apps"]);
 [connect setTitle:[adapter isEqual:@"personal-apps"]?(running?@"Отключить профиль":@"Подключить профиль"):(running?@"Отключить":@"Подключить")];
 [connect setEnabled:p!=nil&&!working];[edit setEnabled:p!=nil&&!running&&!working];
 [edit setToolTip:running?@"Сначала отключите профиль":nil];
 [listButtons setEnabled:p!=nil&&!adapter&&!running&&!working forSegment:1];
 NSDictionary*current=[NSDictionary dictionaryWithContentsOfFile:[[TunnelSupport()stringByAppendingPathComponent:@"Statistics"]stringByAppendingPathComponent:[identity stringByAppendingString:@".plist"]]];
 BOOL countersFresh=[[current objectForKey:@"updated"]doubleValue]>[[NSDate date]timeIntervalSince1970]-15;
 NSDictionary*urls=[NSDictionary dictionaryWithContentsOfFile:[TunnelSupport()stringByAppendingPathComponent:@"CurrentURLs.plist"]];
 NSMutableArray*routes=[NSMutableArray array];
 NSArray*ports=[adapter isEqual:@"personal-apps"]?[NSArray arrayWithObjects:[NSNumber numberWithInt:8787],[NSNumber numberWithInt:8788],nil]:p?[NSArray arrayWithObject:[adapter isEqual:@"repovault"]?[NSNumber numberWithInt:8443]:([p objectForKey:@"port"]?:[NSNumber numberWithInt:0])]:[NSArray array];
 for(NSNumber*port in ports){
  NSDictionary*live=nil;for(NSDictionary*r in[[current objectForKey:@"routes"]allValues])if([[r objectForKey:@"local_port"]intValue]==([adapter isEqual:@"repovault"]?18443:[port intValue])){live=r;break;}
  NSString*name=[port intValue]==8787&&[adapter isEqual:@"personal-apps"]?@"Бортовой журнал":[port intValue]==8788&&[adapter isEqual:@"personal-apps"]?@"Task Tracker":[adapter isEqual:@"repovault"]?@"RepoVault":[p objectForKey:@"name"]?:@"Приложение";
  NSString*url=[adapter isEqual:@"personal-apps"]?([port intValue]==8787?@"https://serenely-prospering-planthopper.cloudpub.ru/":@"https://impolitely-believable-accentor.cloudpub.ru/"):[adapter isEqual:@"repovault"]?@"https://stunningly-emulated-kestrel.cloudpub.ru/":[urls objectForKey:identity]?:@"";
  [routes addObject:[NSDictionary dictionaryWithObjectsAndKeys:name,@"name",[NSString stringWithFormat:@"%@:%@",[adapter isEqual:@"repovault"]?@"HTTPS localhost":@"127.0.0.1",port],@"local",!running?@"Отключён":!countersFresh?@"Нет свежих данных":[[live objectForKey:@"connected"]boolValue]?@"Подключён":@"Отключён",@"status",url,@"url",nil]];
 }
 NSInteger chosen=[routeTable selectedRow];[routeRows release];routeRows=[routes copy];[routeTable reloadData];if([routeRows count])[routeTable selectRowIndexes:[NSIndexSet indexSetWithIndex:MIN(MAX(0,chosen),(NSInteger)[routeRows count]-1)]byExtendingSelection:NO];[self updateRouteActions];
 NSString*access=[[p objectForKey:@"applicationAuth"]boolValue]?@"вход самого приложения":[[p objectForKey:@"public"]boolValue]?@"публичный":@"по списку пользователей CloudPub";
 NSString*session=[[p objectForKey:@"continuous"]boolValue]?@"без ограничения":[NSString stringWithFormat:@"%@ мин",[p objectForKey:@"minutes"]?:[NSNumber numberWithInt:30]];
 [target setStringValue:p?[NSString stringWithFormat:@"Доступ: %@\nПосле входа в macOS: %@ · Сеанс: %@",access,automatic?@"подключать":@"вручную",session]:@"Профили хранят параметры подключения; токены — в Связке ключей."];
 [agentStatus setStringValue:fresh?[NSString stringWithFormat:@"Агент работает · CPU %@%% · %.1f МБ · Окно можно закрыть",[agent objectForKey:@"cpu"]?:@"—",[[agent objectForKey:@"rss_kib"]doubleValue]/1024]:@"Агент запускается после входа в macOS"];
 NSInteger hours[]={1,24,168,720};NSInteger selectedHours=hours[[historyPeriod indexOfSelectedItem]];
 BOOL contextChanged=![analyticsID isEqual:identity]||analyticsHours!=selectedHours;
 if(contextChanged){[analyticsID release];analyticsID=[identity copy];analyticsHours=selectedHours;lastAnalytics=0;[trafficChart setPoints:nil bars:NO caption:@"Передача • КБ/с"];[trafficSummary setStringValue:@"Читаем историю…"];[eventText setString:@"Читаем события…"];}
 if([identity length]&&!reading&&[[NSDate date]timeIntervalSince1970]-lastAnalytics>=10){reading=YES;lastAnalytics=[[NSDate date]timeIntervalSince1970];NSDictionary*job=[NSDictionary dictionaryWithObjectsAndKeys:identity,@"id",[NSNumber numberWithInteger:selectedHours],@"hours",nil];[operations addOperation:[[[NSInvocationOperation alloc]initWithTarget:self selector:@selector(readAnalytics:)object:job]autorelease]];}
 [self layout];
}
-(NSInteger)numberOfRowsInTableView:(NSTableView*)t{return t==routeTable?[routeRows count]:[profiles count];}
-(id)tableView:(NSTableView*)t objectValueForTableColumn:(NSTableColumn*)c row:(NSInteger)i{if(t==routeTable)return[[routeRows objectAtIndex:i]objectForKey:[c identifier]];NSDictionary*p=[profiles objectAtIndex:i];NSDictionary*s=[[states objectForKey:@"profiles"]objectForKey:[p objectForKey:@"id"]];NSString*status=[s objectForKey:@"status"]?:@"Отключено";BOOL failed=[status rangeOfString:@"Ошибка"].location!=NSNotFound;BOOL fresh=[[states objectForKey:@"updated"]doubleValue]>[[NSDate date]timeIntervalSince1970]-12;return[NSDictionary dictionaryWithObjectsAndKeys:[p objectForKey:@"name"]?:@"Профиль",@"name",!fresh?@"error":failed?@"error":[status hasPrefix:@"Подключено"]?@"running":[[s objectForKey:@"running"]boolValue]?@"waiting":@"stopped",@"state",status,@"description",nil];}
-(CGFloat)tableView:(NSTableView*)t heightOfRow:(NSInteger)i{if(t==routeTable)return 25;return ALStatusRowHeight([[profiles objectAtIndex:i]objectForKey:@"name"]?:@"Профиль",[[[t tableColumns]objectAtIndex:0]width]);}
-(CGFloat)sidebarWidth{return[[[split subviews]objectAtIndex:0]frame].size.width;}
-(void)setSidebarWidth:(CGFloat)width{[split setPosition:MAX(190,MIN(width,[split bounds].size.width-650))ofDividerAtIndex:0];}
-(void)splitView:(NSSplitView*)s resizeSubviewsWithOldSize:(NSSize)oldSize{
 if([[s subviews]count]!=2)return;CGFloat width=[s bounds].size.width,height=[s bounds].size.height;
 NSView*left=[[s subviews]objectAtIndex:0],*right=[[s subviews]objectAtIndex:1];CGFloat sidebar=MAX(190,MIN([left frame].size.width,width-650)),splitDivider=[s dividerThickness];
 [left setFrame:NSMakeRect(0,0,sidebar,height)];[right setFrame:NSMakeRect(sidebar+splitDivider,0,width-sidebar-splitDivider,height)];
}
-(void)splitViewDidResizeSubviews:(NSNotification*)n{if([[split subviews]count]==2)[[NSUserDefaults standardUserDefaults]setDouble:[self sidebarWidth]forKey:@"ArtemLabSidebarWidth"];if(table){[[[table tableColumns]objectAtIndex:0]setWidth:[[[table enclosingScrollView]contentView]bounds].size.width];if([profiles count])[table noteHeightOfRowsWithIndexesChanged:[NSIndexSet indexSetWithIndexesInRange:NSMakeRange(0,[profiles count])]];}[self layout];}


// The title already wraps. Disable the legacy yellow cell expansion window.
-(BOOL)tableView:(NSTableView*)t shouldShowCellExpansionForTableColumn:(NSTableColumn*)c row:(NSInteger)i{return NO;}
-(void)tableViewSelectionDidChange:(NSNotification*)n{if([n object]==routeTable){[self updateRouteActions];return;}if(!reloadingProfiles)[self render];}
-(NSString*)url{NSInteger i=[routeTable selectedRow];return i>=0&&i<(NSInteger)[routeRows count]?[[routeRows objectAtIndex:i]objectForKey:@"url"]:nil;}
-(void)listTool:(NSSegmentedControl*)sender{[self tool:(id)[NSNumber numberWithInt:[sender selectedSegment]==0?1:2]];}
-(void)tool:(NSButton*)sender{NSInteger tag=[sender isKindOfClass:[NSNumber class]]?[(NSNumber*)sender integerValue]:[sender tag];NSDictionary*p=[self selected];if(tag==1){[self showEditor:YES];return;}if(tag==4){[self showEditor:NO];return;}if(tag==5){NSString*u=[self url];if([u hasPrefix:@"https://"])[[NSWorkspace sharedWorkspace]openURL:[NSURL URLWithString:u]];return;}if(tag==6){NSString*u=[self url];if(!u)return;NSPasteboard*b=[NSPasteboard generalPasteboard];[b declareTypes:[NSArray arrayWithObject:NSStringPboardType]owner:nil];[b setString:u forType:NSStringPboardType];[feedback setStringValue:@"Адрес скопирован."];return;}if(!p||working)return;if(tag==2){NSAlert*a=[[[NSAlert alloc]init]autorelease];[a setMessageText:[NSString stringWithFormat:@"Удалить профиль «%@»?",[p objectForKey:@"name"]?:@""]];[a setInformativeText:@"Настройки профиля и его сохранённый токен будут удалены. Локальная служба и её данные сохранятся."];[a addButtonWithTitle:@"Удалить"];[a addButtonWithTitle:@"Отмена"];if([a runModal]!=NSAlertFirstButtonReturn)return;[self command:@"delete-profile"fields:nil token:nil];return;}if(tag==3){BOOL running=[[[[states objectForKey:@"profiles"]objectForKey:[p objectForKey:@"id"]]objectForKey:@"running"]boolValue];if(!running&&[[p objectForKey:@"public"]boolValue]&&![p objectForKey:@"adapter"]){NSAlert*a=[[[NSAlert alloc]init]autorelease];[a setMessageText:@"Подключить публичный профиль?"];[a setInformativeText:@"Локальное приложение будет доступно всем посетителям. Проверьте, что оно предназначено для публичного доступа."];[a addButtonWithTitle:@"Подключить"];[a addButtonWithTitle:@"Отмена"];if([a runModal]!=NSAlertFirstButtonReturn)return;}[self command:running?@"stop":@"start"fields:nil token:nil];}}
-(NSTextField*)field:(NSString*)name y:(CGFloat)y parent:(NSView*)v{NSTextField*l=TLabel(name,12);[l setFrame:NSMakeRect(22,y,155,24)];[v addSubview:l];NSTextField*f=[[[NSTextField alloc]initWithFrame:NSMakeRect(185,y,400,26)]autorelease];[v addSubview:f];return f;}
-(void)showEditor:(BOOL)creating{NSDictionary*p=creating?nil:[self selected];[editingID release];if(p)editingID=[[p objectForKey:@"id"]copy];else{CFUUIDRef u=CFUUIDCreate(NULL);editingID=(NSString*)CFUUIDCreateString(NULL,u);CFRelease(u);}editor=[[NSWindow alloc]initWithContentRect:NSMakeRect(0,0,615,455)styleMask:NSTitledWindowMask backing:NSBackingStoreBuffered defer:NO];[editor setTitle:creating?@"Новый туннель":@"Настройки туннеля"];NSView*v=[editor contentView];editName=[self field:@"Название"y:403 parent:v];[editName setStringValue:[p objectForKey:@"name"]?:@""];editPort=[self field:@"Локальный порт"y:361 parent:v];[editPort setStringValue:[[p objectForKey:@"port"]description]?:@""];BOOL pinned=[p objectForKey:@"adapter"]!=nil;[editPort setEnabled:!pinned];
 NSTextField*l=TLabel(@"Доступ",12);[l setFrame:NSMakeRect(22,319,150,24)];[v addSubview:l];editAccess=[[[NSPopUpButton alloc]initWithFrame:NSMakeRect(182,315,407,30)pullsDown:NO]autorelease];[editAccess addItemsWithTitles:[NSArray arrayWithObjects:@"Личный — пользователи CloudPub",@"Публичный",@"Вход самого приложения",nil]];[editAccess selectItemAtIndex:pinned?2:([[p objectForKey:@"public"]boolValue]?1:0)];[editAccess setEnabled:!pinned];[[editAccess menu]setAutoenablesItems:NO];[[editAccess itemAtIndex:2]setEnabled:pinned];[editAccess setTarget:self];[editAccess setAction:@selector(accessChanged:)];[v addSubview:editAccess];
 editUsers=[self field:@"Email пользователей"y:273 parent:v];[editUsers setStringValue:[p objectForKey:@"users"]?:@""];l=TLabel(@"Способ входа",12);[l setFrame:NSMakeRect(22,231,150,24)];[v addSubview:l];editAuth=[[[NSPopUpButton alloc]initWithFrame:NSMakeRect(182,227,407,30)pullsDown:NO]autorelease];[editAuth addItemsWithTitles:[NSArray arrayWithObjects:@"Форма CloudPub",@"Basic Auth",nil]];[editAuth selectItemAtIndex:[[p objectForKey:@"auth"]isEqual:@"basic"]?1:0];[v addSubview:editAuth];
 l=TLabel(@"Токен CloudPub",12);[l setFrame:NSMakeRect(22,189,150,24)];[v addSubview:l];editToken=[[[NSSecureTextField alloc]initWithFrame:NSMakeRect(185,189,400,26)]autorelease];[[editToken cell]setPlaceholderString:p?@"Оставьте пустым, чтобы сохранить прежний":@"Сохранится только в Связке ключей"];[v addSubview:editToken];
 editAutomatic=[self button:@"Подключать после входа в macOS"tag:10 parent:v];[editAutomatic setButtonType:NSSwitchButton];[editAutomatic setFrame:NSMakeRect(22,142,565,26)];[editAutomatic setState:([p objectForKey:@"autoResume"]?[[p objectForKey:@"autoResume"]boolValue]:pinned)?NSOnState:NSOffState];editTimed=[self button:@"Ограничить сеанс"tag:11 parent:v];[editTimed setButtonType:NSSwitchButton];[editTimed setFrame:NSMakeRect(22,103,190,26)];[editTimed setState:p&&![[p objectForKey:@"continuous"]boolValue]?NSOnState:NSOffState];editMinutes=[[[NSPopUpButton alloc]initWithFrame:NSMakeRect(220,100,365,30)pullsDown:NO]autorelease];[editMinutes addItemsWithTitles:[NSArray arrayWithObjects:@"5 минут",@"15 минут",@"30 минут",@"60 минут",nil]];int minutes=[[p objectForKey:@"minutes"]intValue];[editMinutes selectItemAtIndex:minutes==5?0:minutes==15?1:minutes==60?3:2];[v addSubview:editMinutes];[editMinutes setEnabled:[editTimed state]==NSOnState];editorError=TLabel(@"",11);[editorError setFrame:NSMakeRect(22,59,565,39)];[v addSubview:editorError];
 NSButton*cancel=[self button:@"Отмена"tag:12 parent:v];[cancel setFrame:NSMakeRect(315,22,120,32)];[cancel setKeyEquivalent:[NSString stringWithFormat:@"%C",(unichar)27]];NSButton*save=[self button:@"Сохранить"tag:13 parent:v];[save setFrame:NSMakeRect(444,22,145,32)];[save setKeyEquivalent:@"\r"];for(NSView*sub in[v subviews])if([sub isKindOfClass:[NSButton class]])[(NSButton*)sub setAction:@selector(editorTool:)];[self accessChanged:nil];[NSApp beginSheet:editor modalForWindow:[content window]modalDelegate:nil didEndSelector:NULL contextInfo:NULL];[NSApp runModalForWindow:editor];[NSApp endSheet:editor];[editor orderOut:nil];[editor release];editor=nil;}
-(void)accessChanged:(id)sender{BOOL priv=[editAccess indexOfSelectedItem]==0;[editUsers setEnabled:priv];[editAuth setEnabled:priv];}
-(void)editorTool:(NSButton*)sender{if([sender tag]==12){[NSApp stopModal];return;}if([sender tag]==11){[editMinutes setEnabled:[editTimed state]==NSOnState];return;}if([sender tag]!=13)return;NSString*name=[[editName stringValue]stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];int port=0;NSScanner*scan=[NSScanner scannerWithString:[editPort stringValue]];NSString*token=[editToken stringValue];BOOL priv=[editAccess indexOfSelectedItem]==0;BOOL existing=NO;for(NSDictionary*profile in profiles)if([[profile objectForKey:@"id"]isEqual:editingID])existing=YES;if((!existing&&[token length]<16)||![name length]||[name length]>80||![scan scanInt:&port]||![scan isAtEnd]||port<1024||port>65535||(priv&&![[editUsers stringValue]length])||([token length]&&([token length]<16||[token length]>4096))){NSAlert*a=[[[NSAlert alloc]init]autorelease];[a setMessageText:@"Проверьте настройки"];[a setInformativeText:@"Нужны название, порт 1024–65535 и email для личного доступа. Токен — 16–4096 символов."];[a runModal];return;}
 NSArray*values=[NSArray arrayWithObjects:[NSNumber numberWithInt:5],[NSNumber numberWithInt:15],[NSNumber numberWithInt:30],[NSNumber numberWithInt:60],nil];NSDictionary*fields=[NSDictionary dictionaryWithObjectsAndKeys:name,@"name",[NSNumber numberWithInt:port],@"port",[NSNumber numberWithBool:[editAccess indexOfSelectedItem]==1],@"public",[editUsers stringValue],@"users",[editAuth indexOfSelectedItem]==1?@"basic":@"form",@"auth",[NSNumber numberWithBool:[editAutomatic state]==NSOnState],@"autoResume",[NSNumber numberWithBool:[editTimed state]!=NSOnState],@"continuous",[values objectAtIndex:[editMinutes indexOfSelectedItem]],@"minutes",nil];if([editAccess indexOfSelectedItem]==1){NSAlert*a=[[[NSAlert alloc]init]autorelease];[a setMessageText:@"Сохранить публичный доступ?"];[a setInformativeText:@"После подключения приложение будет доступно всем посетителям. При включённом автоподключении это произойдёт после следующего входа в macOS."];[a addButtonWithTitle:@"Сохранить"];[a addButtonWithTitle:@"Отмена"];if([a runModal]!=NSAlertFirstButtonReturn)return;}[self command:@"update-profile"fields:fields token:token];[editorError setStringValue:@"Сохраняем настройки…"];for(NSView*v in[[editor contentView]subviews])if([v isKindOfClass:[NSButton class]]&&([(NSButton*)v tag]==12||[(NSButton*)v tag]==13))[(NSButton*)v setEnabled:NO];}
-(void)command:(NSString*)action fields:(NSDictionary*)fields token:(NSString*)token{if(working)return;working=YES;[originIdentity release];originIdentity=[[[self selected]objectForKey:@"id"]copy];NSString*identity=fields?editingID:[[self selected]objectForKey:@"id"];[pendingIdentity release];pendingIdentity=[identity copy];NSMutableDictionary*request=[NSMutableDictionary dictionaryWithObjectsAndKeys:action,@"action",identity,@"id",nil];if(fields)[request setObject:fields forKey:@"fields"];if([action isEqual:@"start"]&&[[[self selected]objectForKey:@"public"]boolValue])[request setObject:[NSNumber numberWithBool:YES]forKey:@"publicConfirmed"];NSString*account=identity;for(NSDictionary*p in profiles)if([[p objectForKey:@"id"]isEqual:identity])account=[p objectForKey:@"credentialID"]?:identity;NSDictionary*job=[NSDictionary dictionaryWithObjectsAndKeys:request,@"request",token?:@"",@"token",account,@"account",nil];[feedback setStringValue:@"Выполняется…"];[self render];NSInvocationOperation*op=[[[NSInvocationOperation alloc]initWithTarget:self selector:@selector(perform:)object:job]autorelease];[operations addOperation:op];}
-(void)perform:(NSDictionary*)job{NSAutoreleasePool*p=[NSAutoreleasePool new];NSDictionary*result=nil;@try{NSString*token=[job objectForKey:@"token"];if([token length]&&DeskStoreTunnelToken([job objectForKey:@"account"],token)!=errSecSuccess)result=[NSDictionary dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO],@"ok",@"Не удалось сохранить токен в Связке ключей.",@"message",nil];else result=DeskSendControlWait([job objectForKey:@"request"]);}@catch(NSException*e){}[self performSelectorOnMainThread:@selector(finished:)withObject:result waitUntilDone:NO modes:[NSArray arrayWithObjects:NSDefaultRunLoopMode,NSModalPanelRunLoopMode,nil]];[p drain];}
-(void)finished:(NSDictionary*)result{working=NO;NSString*message=[result objectForKey:@"message"]?:@"Операция не выполнена.";[feedback setStringValue:message];if(editor){[editorError setStringValue:message];for(NSView*v in[[editor contentView]subviews])if([v isKindOfClass:[NSButton class]]&&([(NSButton*)v tag]==12||[(NSButton*)v tag]==13))[(NSButton*)v setEnabled:YES];if([[result objectForKey:@"ok"]boolValue]){[editToken setStringValue:@""];[NSApp stopModal];[NSApp postEvent:[NSEvent otherEventWithType:NSApplicationDefined location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0 context:nil subtype:0 data1:0 data2:0]atStart:YES];}}
 if(!originIdentity||[[[self selected]objectForKey:@"id"]isEqual:originIdentity]){[selection release];selection=[pendingIdentity copy];}[self refresh:nil];}

@end
