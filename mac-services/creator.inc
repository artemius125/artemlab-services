- (NSTextView *)editorText:(NSView *)parent frame:(NSRect)frame {
  NSScrollView *scroll =
      [[[NSScrollView alloc] initWithFrame:frame] autorelease];
  [scroll setBorderType:NSBezelBorder];
  [scroll setHasVerticalScroller:YES];
  [scroll setHasHorizontalScroller:NO];
  NSTextView *text = [[[NSTextView alloc]
      initWithFrame:NSMakeRect(0, 0, frame.size.width - 20, frame.size.height)]
      autorelease];
  [text setRichText:NO];
  [text setFont:[NSFont userFixedPitchFontOfSize:11]];
  [text setHorizontallyResizable:NO];
  [text setAutoresizingMask:NSViewWidthSizable];
  [[text textContainer] setWidthTracksTextView:YES];
  [scroll setDocumentView:text];
  [parent addSubview:scroll];
  return text;
}
- (NSTextField *)editorField:(NSString *)label
                           y:(CGFloat)y
                        view:(NSView *)v
                       width:(CGFloat)width {
  [v addSubview:Text(label, NSMakeRect(28, y + 3, 155, 22), 12)];
  NSTextField *field = [[[NSTextField alloc]
      initWithFrame:NSMakeRect(188, y, width, 26)] autorelease];
  [field setFont:[NSFont systemFontOfSize:13]];
  [v addSubview:field];
  return field;
}
- (void)showCreate:(id)sender {
  [self showEditor:nil];
}
- (void)showEditor:(NSString *)label {
  [editingID release];
  editingID = nil;
  if (label)
    editingID =
        [[label substringFromIndex:[@"home.artemlab.user." length]] copy];
  editor = [[NSWindow alloc]
      initWithContentRect:NSMakeRect(0, 0, 735, 600)
                styleMask:NSTitledWindowMask | NSClosableWindowMask
                  backing:NSBackingStoreBuffered
                    defer:NO];
  [editor setReleasedWhenClosed:NO];
  [editor setDelegate:self];
  [editor setTitle:label ? @"Настройки службы" : @"Новая служба"];
  NSView *v = [editor contentView];
  NSTextField *title = Text(label ? @"Настройки службы" : @"Добавить службу",
                            NSMakeRect(28, 550, 670, 30), 21);
  [v addSubview:title];
  NSButton *import = [self button:@"Импортировать папку…"
                            frame:NSMakeRect(484, 548, 220, 32)
                              tag:26
                             view:v];
  [import setAction:@selector(importProject:)];
  editName = [self editorField:@"Название"y:502 view:v width:510];
  editProgram = [self editorField:@"Программа / скрипт"y:454 view:v width:398];
  NSButton *browse = [self button:@"Выбрать…"
                            frame:NSMakeRect(592, 452, 112, 30)
                              tag:20
                             view:v];
  [browse setAction:@selector(chooseProgram:)];
  editDirectory = [self editorField:@"Рабочая папка"y:406 view:v width:398];
  NSButton *directory = [self button:@"Выбрать…"
                               frame:NSMakeRect(592, 404, 112, 30)
                                 tag:21
                                view:v];
  [directory setAction:@selector(chooseDirectory:)];
  advancedButton = [self button:@"▸ Дополнительно"
                          frame:NSMakeRect(24, 357, 200, 30)
                            tag:25
                           view:v];
  [advancedButton setAction:@selector(toggleEditorAdvanced:)];
  for (NSView *sub in [v subviews])
    [sub setAutoresizingMask:NSViewMinYMargin];
  editorAdvanced =
      [[[NSView alloc] initWithFrame:NSMakeRect(0, 130, 735, 260)] autorelease];
  [v addSubview:editorAdvanced];
  [editorAdvanced setHidden:YES];
  NSTabView *sections = [[[NSTabView alloc]
      initWithFrame:NSMakeRect(20, 0, 695, 260)] autorelease];
  [editorAdvanced addSubview:sections];
  for (NSString *name in [NSArray
           arrayWithObjects:@"Запуск", @"Окружение", @"Зависимости", nil]) {
    NSTabViewItem *item =
        [[[NSTabViewItem alloc] initWithIdentifier:name] autorelease];
    [item setLabel:name];
    [sections addTabViewItem:item];
  }
  NSView *a = [[sections tabViewItemAtIndex:0] view];
  NSTextField *l = Text(@"Тип запуска", NSMakeRect(10, 184, 130, 22), 12);
  [a addSubview:l];
  editRuntime =
      [[[NSPopUpButton alloc] initWithFrame:NSMakeRect(155, 180, 510, 30)
                                  pullsDown:NO] autorelease];
  [editRuntime
      addItemsWithTitles:
          [NSArray arrayWithObjects:@"Python 3.12 — файл .py",
                                    @"Shell — файл .sh",
                                    @"Исполняемый файл / интерпретатор", nil]];
  [a addSubview:editRuntime];
  l = Text(@"Аргументы\nОдна строка —\nодин аргумент",
           NSMakeRect(10, 115, 135, 65), 11);
  [a addSubview:l];
  NSScrollView *scroll = [[[NSScrollView alloc]
      initWithFrame:NSMakeRect(158, 104, 510, 77)] autorelease];
  [scroll setBorderType:NSBezelBorder];
  [scroll setHasVerticalScroller:YES];
  editArgs = [[[NSTextView alloc] initWithFrame:NSMakeRect(0, 0, 490, 105)]
      autorelease];
  [editArgs setFont:[NSFont userFixedPitchFontOfSize:12]];
  [editArgs setRichText:NO];
  [scroll setDocumentView:editArgs];
  [a addSubview:scroll];
  [a addSubview:Text(@"Локальный порт", NSMakeRect(10, 70, 140, 22), 12)];
  editPort = [[[NSTextField alloc] initWithFrame:NSMakeRect(158, 68, 94, 26)]
      autorelease];
  [[editPort cell] setPlaceholderString:@"Нет"];
  [a addSubview:editPort];
  [a addSubview:Text(
                    @"Сервер слушает этот порт; адрес настраивается в туннеле.",
                    NSMakeRect(268, 66, 400, 29), 10)];
  editKeep = [[[NSButton alloc] initWithFrame:NSMakeRect(158, 26, 510, 26)]
      autorelease];
  [editKeep setButtonType:NSSwitchButton];
  [editKeep setTitle:@"Перезапускать после сбоя (при автозапуске)"];
  [editKeep setState:NSOnState];
  [a addSubview:editKeep];
  NSView *env = [[sections tabViewItemAtIndex:1] view];
  [env addSubview:Text(@"Переменные: ИМЯ=значение. Например DATABASE_URL или "
                       @"путь к SQLite.\nЗначения передаются буквально и "
                       @"хранятся в личном файле с правами 600.",
                       NSMakeRect(10, 164, 655, 48), 11)];
  editEnvironment = [self editorText:env frame:NSMakeRect(10, 12, 655, 150)];
  NSView *deps = [[sections tabViewItemAtIndex:2] view];
  [deps addSubview:Text(@"Зависимые службы (launchd label, по одной в строке)",
                        NSMakeRect(10, 191, 655, 22), 11)];
  editDependencies = [self editorText:deps frame:NSMakeRect(10, 126, 655, 64)];
  [deps addSubview:
            Text(@"Соединения с базами и API (хост:порт, по одному в строке)",
                 NSMakeRect(10, 101, 655, 22), 11)];
  editConnections = [self editorText:deps frame:NSMakeRect(10, 35, 655, 64)];
  [deps addSubview:Text(@"Ожидание до 30 с при старте; пароли и права базы "
                        @"проверяет само приложение.",
                        NSMakeRect(10, 6, 655, 24), 10)];
  NSTabViewItem *python =
      [[[NSTabViewItem alloc] initWithIdentifier:@"Python"] autorelease];
  [python setLabel:@"Python"];
  [sections addTabViewItem:python];
  NSView *py = [python view];
  editInterpreter = [self editorField:@"Интерпретатор"y:167 view:py width:465];
  [editInterpreter setStringValue:@"/opt/local/bin/python3.12"];
  editRequirements =
      [self editorField:@"requirements.txt"y:119 view:py width:465];
  [py addSubview:Text(@"Подготовка создаст .venv-artemlab в папке проекта и "
                      @"установит зависимости.\nСуществующее окружение можно "
                      @"выбрать в поле интерпретатора.",
                      NSMakeRect(28, 65, 630, 43), 11)];
  NSButton *prepare = [self button:@"Подготовить окружение"
                             frame:NSMakeRect(184, 20, 255, 32)
                               tag:27
                              view:py];
  [prepare setAction:@selector(prepareEnvironment:)];
  NSTabViewItem *dataTab =
      [[[NSTabViewItem alloc] initWithIdentifier:@"Данные"] autorelease];
  [dataTab setLabel:@"Данные"];
  [sections addTabViewItem:dataTab];
  NSView *dataView = [dataTab view];
  editDataDirectory =
      [self editorField:@"Папка данных"y:167 view:dataView width:465];
  [[editDataDirectory cell]
      setPlaceholderString:@"Автоматически — личная папка службы"];
  [dataView
      addSubview:
          Text(@"Эта папка передаётся программе как "
               @"ARTEMLAB_SERVICE_DATA.\nУже существующая программа должна "
               @"быть настроена на этот путь.\nКопии создаются для этой папки: "
               @"SQLite — согласованно, остальные файлы — поочерёдно.\nВнешняя "
               @"PostgreSQL/MySQL требует собственной настройки копирования.",
               NSMakeRect(28, 50, 630, 100), 11)];
  NSTabViewItem *network =
      [[[NSTabViewItem alloc] initWithIdentifier:@"Сеть"] autorelease];
  [network setLabel:@"Сеть"];
  [sections addTabViewItem:network];
  NSView *networkView = [network view];
  [networkView
      addSubview:Text(@"Локальный сервер", NSMakeRect(28, 170, 155, 22), 12)];
  editProtocol =
      [[[NSPopUpButton alloc] initWithFrame:NSMakeRect(185, 167, 470, 30)
                                  pullsDown:NO] autorelease];
  [editProtocol
      addItemsWithTitles:
          [NSArray arrayWithObjects:@"HTTP — обычное соединение на этом Mac",
                                    @"HTTPS — проверять сертификат localhost",
                                    nil]];
  [networkView addSubview:editProtocol];
  editCA = [self editorField:@"Сертификат PEM"y:119 view:networkView width:465];
  [[editCA cell] setPlaceholderString:@"Пусто — системные доверенные центры"];
  [networkView
      addSubview:
          Text(@"Снаружи CloudPub предоставляет HTTPS в обоих случаях.\nЭтот "
               @"параметр относится к локальному приложению на Mac.\nДля "
               @"самоподписанного сертификата выберите PEM с именем "
               @"localhost.\nПроверка TLS не отключается.",
               NSMakeRect(28, 20, 630, 90), 11)];
  editPublish = [[[NSButton alloc] initWithFrame:NSMakeRect(28, 80, 670, 25)]
      autorelease];
  [editPublish setButtonType:NSSwitchButton];
  [editPublish setTitle:@"После создания настроить внешний доступ"];
  [editPublish setHidden:label != nil];
  [v addSubview:editPublish];
  editAuto = [[[NSButton alloc] initWithFrame:NSMakeRect(28, 49, 670, 25)]
      autorelease];
  [editAuto setButtonType:NSSwitchButton];
  [editAuto setTitle:@"Запускать при включении Mac"];
  [editAuto setState:NSOnState];
  [editAuto setHidden:label != nil];
  [v addSubview:editAuto];
  if (label)
    [v addSubview:
            Text(@"Работающая служба перезапустится для применения изменений.",
                 NSMakeRect(28, 49, 680, 25), 11)];
  NSButton *check = [self button:@"Проверить настройки"
                           frame:NSMakeRect(24, 10, 210, 32)
                             tag:28
                            view:v];
  [check setAction:@selector(checkProject:)];
  NSButton *cancel =
      [self button:@"Отмена" frame:NSMakeRect(436, 10, 118, 32) tag:23 view:v];
  [cancel setAction:@selector(cancelEditor:)];
  [cancel setKeyEquivalent:[NSString stringWithFormat:@"%C", (unichar)27]];
  NSButton *save = [self button:label ? @"Сохранить" : @"Создать и запустить"
                          frame:NSMakeRect(557, 10, 153, 32)
                            tag:22
                           view:v];
  [save setAction:@selector(saveEditor:)];
  [save setKeyEquivalent:@"\r"];
  if (label) {
    NSString *serviceBase =
        [Root stringByAppendingPathComponent:
                  [@"Custom" stringByAppendingPathComponent:editingID]];
    NSDictionary *saved =
        [NSDictionary
            dictionaryWithContentsOfFile:
                [serviceBase stringByAppendingPathComponent:@"Runtime.plist"]]
            ?: [NSDictionary
                   dictionaryWithContentsOfFile:
                       [serviceBase
                           stringByAppendingPathComponent:@"Service.plist"]];
    [editProtocol selectItemAtIndex:[[saved objectForKey:@"origin_protocol"]
                                        isEqual:@"https"]
                                        ? 1
                                        : 0];
    [editCA setStringValue:[saved objectForKey:@"origin_ca"] ?: @""];
    [editDataDirectory
        setStringValue:[saved objectForKey:@"data_directory"] ?: @""];
    [editEnvironment setString:[saved objectForKey:@"environment"] ?: @""];
    [editDependencies setString:[[saved objectForKey:@"dependencies"]
                                    componentsJoinedByString:@"\n"]
                                    ?: @""];
    [editConnections setString:[[saved objectForKey:@"connections"]
                                   componentsJoinedByString:@"\n"]
                                   ?: @""];
    [editInterpreter setStringValue:[saved objectForKey:@"interpreter"]
                                        ?: @"/opt/local/bin/python3.12"];
    [editRequirements
        setStringValue:[saved objectForKey:@"requirements"] ?: @""];
    NSDictionary *job = [NSDictionary
        dictionaryWithContentsOfFile:
            [[@"/Library/LaunchDaemons" stringByAppendingPathComponent:label]
                stringByAppendingPathExtension:@"plist"]];
    [editName setStringValue:ALServiceName(label, [job objectForKey:@"Comment"]
                                                      ?: label)];
    [editName setEditable:NO];
    [editName setSelectable:NO];
    [editName setToolTip:@"Имя меняется кнопкой «Переименовать…» в обзоре "
                         @"службы без перезапуска."];
    [editDirectory setStringValue:[job objectForKey:@"WorkingDirectory"]
                                      ?: NSHomeDirectory()];
    NSArray *args = [saved objectForKey:@"command"]
                        ?: [job objectForKey:@"ProgramArguments"];
    NSUInteger index = 0;
    if ([args count] >= 4 && [[args objectAtIndex:1] isEqual:@"-B"] &&
        [[args objectAtIndex:2] isEqual:@"-u"]) {
      [editRuntime selectItemAtIndex:0];
      index = 3;
    } else if ([args count] >= 2 &&
               [[args objectAtIndex:0] isEqual:@"/bin/bash"]) {
      [editRuntime selectItemAtIndex:1];
      index = 1;
    } else
      [editRuntime selectItemAtIndex:2];
    if ([args count] > index) {
      [editProgram setStringValue:[args objectAtIndex:index]];
      if ([args count] > index + 1)
        [editArgs setString:[[args subarrayWithRange:NSMakeRange(index + 1,
                                                                 [args count] -
                                                                     index - 1)]
                                componentsJoinedByString:@"\n"]];
    }
    [editAuto setState:[[job objectForKey:@"RunAtLoad"] boolValue]
                           ? NSOnState
                           : NSOffState];
    [editKeep setState:[[job objectForKey:@"KeepAlive"] boolValue]
                           ? NSOnState
                           : NSOffState];
    for (NSDictionary *row in services)
      if ([[row objectForKey:@"label"] isEqual:label] &&
          [row objectForKey:@"keepalive_policy"])
        [editKeep setState:[[row objectForKey:@"keepalive_policy"] boolValue]
                               ? NSOnState
                               : NSOffState];
    NSString *port = [[job objectForKey:@"EnvironmentVariables"]
        objectForKey:@"ARTEMLAB_SERVICE_PORT"];
    if ([port intValue])
      [editPort setStringValue:port];
  }

  [editor setContentSize:NSMakeSize(735, 370)];
  [editor center];
  [NSApp beginSheet:editor
      modalForWindow:window
       modalDelegate:nil
      didEndSelector:NULL
         contextInfo:NULL];
  [editor makeFirstResponder:editName];
  [NSApp runModalForWindow:editor];
  [NSApp endSheet:editor];
  [editor orderOut:nil];
  [editor release];
  editor = nil;
}
- (void)toggleEditorAdvanced:(id)sender {
  BOOL show = [editorAdvanced isHidden];
  [editorAdvanced setHidden:!show];
  [advancedButton setTitle:show ? @"▾ Дополнительно" : @"▸ Дополнительно"];
  NSRect frame = [editor frame];
  CGFloat delta = show ? 275 : -275;
  frame.origin.y -= delta;
  frame.size.height += delta;
  [editor setFrame:frame display:YES animate:YES];
}
- (void)chooseProgram:(id)sender {
  NSOpenPanel *panel = [NSOpenPanel openPanel];
  [panel setTitle:@"Выберите скрипт или исполняемый файл"];
  [panel setCanChooseFiles:YES];
  [panel setCanChooseDirectories:NO];
  [panel setAllowsMultipleSelection:NO];
  [panel setTreatsFilePackagesAsDirectories:YES];
  if ([panel runModal] == NSOKButton) {
    NSString *path = [panel filename];
    [editProgram setStringValue:path];
    NSString *extension = [[path pathExtension] lowercaseString];
    [editRuntime selectItemAtIndex:[extension isEqual:@"py"]
                                       ? 0
                                       : ([extension isEqual:@"sh"] ? 1 : 2)];
    if (![[editDirectory stringValue] length])
      [editDirectory setStringValue:[path stringByDeletingLastPathComponent]];
  }
}
- (void)chooseDirectory:(id)sender {
  NSOpenPanel *panel = [NSOpenPanel openPanel];
  [panel setTitle:@"Выберите рабочую папку проекта"];
  [panel setCanChooseFiles:NO];
  [panel setCanChooseDirectories:YES];
  [panel setAllowsMultipleSelection:NO];
  if ([panel runModal] == NSOKButton)
    [editDirectory setStringValue:[panel filename]];
}
- (void)cancelEditor:(id)sender {
  if (!preparing)
    [NSApp stopModal];
}
- (BOOL)windowShouldClose:(id)sender {
  if (sender == editor) {
    if (!preparing)
      [NSApp stopModal];
    return NO;
  }
  return YES;
}
- (void)saveEditor:(id)sender {
  if (preparing)
    return;
  NSString *name = [[editName stringValue]
      stringByTrimmingCharactersInSet:[NSCharacterSet
                                          whitespaceAndNewlineCharacterSet]];
  NSString *program = [[[editProgram stringValue] stringByExpandingTildeInPath]
      stringByStandardizingPath];
  NSString *cwd = [[[editDirectory stringValue] stringByExpandingTildeInPath]
      stringByStandardizingPath];
  BOOL directory = NO;
  if (![name length] || [name length] > 80 || ![program isAbsolutePath] ||
      ![[NSFileManager defaultManager] fileExistsAtPath:program
                                            isDirectory:&directory] ||
      directory) {
    [self notice:@"Проверьте программу"
            text:@"Введите название до 80 символов и выберите существующий "
                 @"файл программы или скрипта."];
    return;
  }
  if (![cwd isAbsolutePath] ||
      ![[NSFileManager defaultManager] fileExistsAtPath:cwd
                                            isDirectory:&directory] ||
      !directory) {
    [self
        notice:@"Нужна рабочая папка"
          text:
              @"Выберите папку проекта. Она будет текущим каталогом процесса."];
    return;
  }
  if ([editRuntime indexOfSelectedItem] == 2 &&
      ![[NSFileManager defaultManager] isExecutableFileAtPath:program]) {
    [self notice:@"Файл не исполняемый"
            text:@"Для .py выберите Python, для .sh — Shell. Для бинарного "
                 @"файла требуется разрешение на выполнение."];
    return;
  }
  int port = 0;
  NSString *portText = [[editPort stringValue]
      stringByTrimmingCharactersInSet:[NSCharacterSet
                                          whitespaceAndNewlineCharacterSet]];
  if ([portText length]) {
    NSScanner *scanner = [NSScanner scannerWithString:portText];
    if (![scanner scanInt:&port] || ![scanner isAtEnd] || port < 1024 ||
        port > 65535) {
      [self notice:@"Проверьте порт"
              text:@"Оставьте поле пустым или укажите целое число от 1024 до "
                   @"65535."];
      return;
    }
  }
  if (!editingID && [editPublish state] == NSOnState && port == 0) {
    [self notice:@"Укажите локальный порт"
            text:@"Для внешнего доступа нужен порт, на котором будет слушать "
                 @"приложение. Он задаётся в разделе «Запуск». Без внешнего "
                 @"доступа поле можно оставить пустым."];
    return;
  }
  NSMutableArray *arguments = [NSMutableArray array];
  for (NSString *line in [[editArgs string]
           componentsSeparatedByCharactersInSet:[NSCharacterSet
                                                    newlineCharacterSet]])
    if ([line length])
      [arguments addObject:line];
  if ([arguments count] > 128) {
    [self notice:@"Слишком много аргументов"
            text:@"Допускается до 128 аргументов."];
    return;
  }
  NSString *identity = editingID;
  if (!identity) {
    CFUUIDRef uuid = CFUUIDCreate(NULL);
    NSString *string = (NSString *)CFUUIDCreateString(NULL, uuid);
    identity = [[string lowercaseString] copy];
    [string release];
    CFRelease(uuid);
    [identity autorelease];
  }
  NSString *relative = [@"Custom" stringByAppendingPathComponent:identity];
  NSString *base = [Root stringByAppendingPathComponent:relative];
  NSString *pending = [NSHomeDirectory()
      stringByAppendingPathComponent:
          @"Library/Application Support/ArtemLab ServiceDesk/Pending"];
  NSFileManager *fm = [NSFileManager defaultManager];
  NSDictionary *privateMode =
      [NSDictionary dictionaryWithObject:[NSNumber numberWithInt:0700]
                                  forKey:NSFilePosixPermissions];
  [fm createDirectoryAtPath:pending
      withIntermediateDirectories:YES
                       attributes:privateMode
                            error:NULL];
  [fm createDirectoryAtPath:base
      withIntermediateDirectories:YES
                       attributes:privateMode
                            error:NULL];
  for (NSString *folder in [NSArray arrayWithObjects:@"Data", @"Backups", nil])
    [fm createDirectoryAtPath:[base stringByAppendingPathComponent:folder]
        withIntermediateDirectories:YES
                         attributes:privateMode
                              error:NULL];
  for (NSArray *link in
       [NSArray arrayWithObjects:
                    [NSArray arrayWithObjects:@"Source", cwd, nil],
                    [NSArray arrayWithObjects:
                                 @"Logs",
                                 [@"/var/log/artemlab-services"
                                     stringByAppendingPathComponent:identity],
                                 nil],
                    nil]) {
    NSString *path =
        [base stringByAppendingPathComponent:[link objectAtIndex:0]];
    NSDictionary *attributes = [fm attributesOfItemAtPath:path error:NULL];
    if ([[attributes objectForKey:NSFileType] isEqual:NSFileTypeSymbolicLink])
      [fm removeItemAtPath:path error:NULL];
    if (![fm fileExistsAtPath:path])
      [fm createSymbolicLinkAtPath:path
               withDestinationPath:[link objectAtIndex:1]
                             error:NULL];
  }
  NSString *runtime =
      [[NSArray arrayWithObjects:@"python", @"shell", @"executable", nil]
          objectAtIndex:[editRuntime indexOfSelectedItem]];
  NSMutableDictionary *payload = [NSMutableDictionary
      dictionaryWithObjectsAndKeys:name, @"name", program, @"program", cwd,
                                   @"working_dir", runtime, @"runtime",
                                   arguments, @"arguments",
                                   [NSNumber numberWithInt:port], @"port",
                                   [NSNumber numberWithBool:[editAuto state] ==
                                                            NSOnState],
                                   @"autostart",
                                   [NSNumber numberWithBool:[editKeep state] ==
                                                            NSOnState],
                                   @"keepalive", nil];
  [payload
      setObject:[editProtocol indexOfSelectedItem] == 1 ? @"https" : @"http"
         forKey:@"origin_protocol"];
  [payload setObject:[[editCA stringValue] stringByExpandingTildeInPath]
              forKey:@"origin_ca"];
  [payload
      setObject:[[editDataDirectory stringValue] stringByExpandingTildeInPath]
         forKey:@"data_directory"];
  [payload setObject:[editEnvironment string] forKey:@"environment"];
  NSMutableArray *dependencies = [NSMutableArray array],
                 *connections = [NSMutableArray array];
  for (NSString *line in
       [[editDependencies string] componentsSeparatedByString:@"\n"])
    if ([line length])
      [dependencies addObject:line];
  for (NSString *line in
       [[editConnections string] componentsSeparatedByString:@"\n"])
    if ([line length])
      [connections addObject:line];
  [payload setObject:dependencies forKey:@"dependencies"];
  [payload setObject:connections forKey:@"connections"];
  [payload
      setObject:[[editInterpreter stringValue] stringByExpandingTildeInPath]
         forKey:@"interpreter"];
  [payload
      setObject:[[editRequirements stringValue] stringByExpandingTildeInPath]
         forKey:@"requirements"];
  NSArray *prefix =
      [runtime isEqual:@"python"]
          ? [NSArray arrayWithObjects:[editInterpreter stringValue], @"-B",
                                      @"-u", program, nil]
      : [runtime isEqual:@"shell"]
          ? [NSArray arrayWithObjects:@"/bin/bash", program, nil]
          : [NSArray arrayWithObject:program];
  [payload setObject:[prefix arrayByAddingObjectsFromArray:arguments]
              forKey:@"command"];
  NSString *path =
      [pending stringByAppendingPathComponent:
                   [identity stringByAppendingPathExtension:@"plist"]];
  if (![payload writeToFile:path atomically:YES]) {
    [self notice:@"Не удалось сохранить"
            text:@"Проверьте доступ к личной папке настроек."];
    return;
  }
  chmod([path fileSystemRepresentation], 0600);
  NSString *source =
      [NSString stringWithFormat:
                    @"do shell script \"/usr/local/libexec/artemlab-services "
                    @"%@ %@\" with administrator privileges",
                    editingID ? @"update" : @"create", identity];
  NSAppleScript *script =
      [[[NSAppleScript alloc] initWithSource:source] autorelease];
  NSDictionary *error = nil;
  [script executeAndReturnError:&error];
  [fm removeItemAtPath:path error:NULL];
  if (error) {
    if ([[error objectForKey:NSAppleScriptErrorNumber] intValue] != -128)
      [self notice:@"Служба не сохранена"
              text:@"Проверьте авторизацию администратора, выбранные файлы и "
                   @"журнал системы. Данные не удалялись."];
    return;
  }
  [pendingServiceSelection release];
  pendingServiceSelection =
      [[@"home.artemlab.user." stringByAppendingString:identity] copy];
  if (!editingID && [editPublish state] == NSOnState) {
    [pendingNewTunnel release];
    pendingNewTunnel = [pendingServiceSelection copy];
  }
  [NSApp stopModal];
  [self refresh:nil];
  if (editingID)
    [operations
        addOperation:[[[NSInvocationOperation alloc]
                         initWithTarget:self
                               selector:@selector(synchronizePublications:)
                                 object:pendingServiceSelection] autorelease]];
  NSString *savedLabel =
      [@"home.artemlab.user." stringByAppendingString:identity];
  NSInteger row = 0;
  for (NSDictionary *item in services) {
    if ([[item objectForKey:@"label"] isEqual:savedLabel]) {
      [table selectRowIndexes:[NSIndexSet indexSetWithIndex:row]
          byExtendingSelection:NO];
      [table scrollRowToVisible:row];
      break;
    }
    row++;
  }
  [self render];
}
- (void)removeCustom:(NSDictionary *)service {
  NSString *label = [service objectForKey:@"label"];
  if (![label hasPrefix:@"home.artemlab.user."])
    return;
  NSAlert *alert = [[[NSAlert alloc] init] autorelease];
  [alert setMessageText:@"Убрать вашу службу из автозапуска?"];
  [alert setInformativeText:
             @"Процесс остановится, конфигурация будет убрана из launchd. "
             @"Исходники, данные и журналы останутся на месте."];
  [alert addButtonWithTitle:@"Убрать службу"];
  [alert addButtonWithTitle:@"Отмена"];
  if ([alert runModal] != NSAlertFirstButtonReturn)
    return;
  NSAppleScript *script = [[[NSAppleScript alloc]
      initWithSource:
          [NSString
              stringWithFormat:
                  @"do shell script \"/usr/local/libexec/artemlab-services "
                  @"remove %@\" with administrator privileges",
                  label]] autorelease];
  NSDictionary *error = nil;
  [script executeAndReturnError:&error];
  if (error && [[error objectForKey:NSAppleScriptErrorNumber] intValue] != -128)
    [self notice:@"Не удалось убрать службу"
            text:@"Проверьте авторизацию администратора."];
  [self refresh:nil];
}

- (void)importProject:(id)sender {
  NSOpenPanel *panel = [NSOpenPanel openPanel];
  [panel setCanChooseFiles:NO];
  [panel setCanChooseDirectories:YES];
  [panel setTitle:@"Папка приложения — ArtemLab.json необязателен"];
  if ([panel runModal] != NSOKButton)
    return;
  NSString *folder = [panel filename];
  [editDirectory setStringValue:folder];
  if (![[editName stringValue] length])
    [editName setStringValue:[folder lastPathComponent]];
  NSString *path = [folder stringByAppendingPathComponent:@"ArtemLab.json"];
  NSData *raw = [NSData dataWithContentsOfFile:path];
  if (raw) {
    NSString *error = nil; // Snow Leopard Foundation has no
                           // NSJSONSerialization; use the bundled validator.
    NSTask *t = [[[NSTask alloc] init] autorelease];
    NSPipe *out = [NSPipe pipe];
    [t setLaunchPath:@"/opt/local/bin/python3.12"];
    [t setArguments:[NSArray
                        arrayWithObjects:@"-I", @"-B",
                                         [Root stringByAppendingPathComponent:
                                                   @"Tools/import_project.py"],
                                         folder, nil]];
    [t setStandardOutput:out];
    [t setStandardError:[NSFileHandle fileHandleWithNullDevice]];
    [t launch];
    NSData *data = [[out fileHandleForReading] readDataToEndOfFile];
    [t waitUntilExit];
    NSPropertyListFormat fmt;
    NSDictionary *m = [NSPropertyListSerialization
        propertyListFromData:data
            mutabilityOption:NSPropertyListImmutable
                      format:&fmt
            errorDescription:&error];
    if (![[m objectForKey:@"ok"] boolValue]) {
      [self
          notice:@"Проверьте описание проекта"
            text:[m objectForKey:@"message"] ?: @"ArtemLab.json не прочитан."];
      return;
    }
    [editName setStringValue:[m objectForKey:@"name"]];
    [editProgram setStringValue:[m objectForKey:@"program"]];
    [editRuntime
        selectItemAtIndex:[[NSArray arrayWithObjects:@"python", @"shell",
                                                     @"executable", nil]
                              indexOfObject:[m objectForKey:@"runtime"]]];
    [editArgs setString:[[m objectForKey:@"arguments"]
                            componentsJoinedByString:@"\n"]];
    [editPort setStringValue:[[m objectForKey:@"port"] intValue]
                                 ? [[m objectForKey:@"port"] description]
                                 : @""];
    [editEnvironment setString:[m objectForKey:@"environment"]];
    [editDependencies setString:[[m objectForKey:@"dependencies"]
                                    componentsJoinedByString:@"\n"]];
    [editConnections setString:[[m objectForKey:@"connections"]
                                   componentsJoinedByString:@"\n"]];
    [editInterpreter setStringValue:[m objectForKey:@"interpreter"]];
    [editRequirements setStringValue:[m objectForKey:@"requirements"]];
    [editProtocol
        selectItemAtIndex:[[m objectForKey:@"origin_protocol"] isEqual:@"https"]
                              ? 1
                              : 0];
    [editCA setStringValue:[m objectForKey:@"origin_ca"] ?: @""];
    [editDataDirectory
        setStringValue:[m objectForKey:@"data_directory"] ?: @""];
  } else {
    NSString *requirements =
        [folder stringByAppendingPathComponent:@"requirements.txt"];
    if ([[NSFileManager defaultManager] fileExistsAtPath:requirements])
      [editRequirements setStringValue:requirements];
    [self
        notice:@"Папка выбрана"
          text:@"Выберите файл запуска и проверьте параметры. Для повторяемого "
               @"импорта можно положить в проект ArtemLab.json."];
  }
}
- (void)prepareEnvironment:(NSButton *)sender {
  if (preparing)
    return;
  NSString *folder = [[editDirectory stringValue] stringByExpandingTildeInPath];
  NSString *requirements =
      [[editRequirements stringValue] stringByExpandingTildeInPath];
  if (![folder isAbsolutePath] || ![requirements isAbsolutePath]) {
    [self notice:@"Выберите папку и requirements.txt"
            text:@"Окружение создаётся внутри выбранного проекта, от вашего "
                 @"имени."];
    return;
  }
  preparing = YES;
  [sender setEnabled:NO];
  [sender setTitle:@"Подготовка…"];
  NSDictionary *job = [NSDictionary
      dictionaryWithObjectsAndKeys:folder, @"working_dir", @"python",
                                   @"runtime", [editInterpreter stringValue],
                                   @"interpreter", requirements,
                                   @"requirements", nil];
  [operations addOperation:[[[NSInvocationOperation alloc]
                               initWithTarget:self
                                     selector:@selector(preparePython:)
                                       object:job] autorelease]];
}
- (void)preparePython:(NSDictionary *)job {
  NSAutoreleasePool *p = [NSAutoreleasePool new];
  NSString *path = [NSTemporaryDirectory()
      stringByAppendingPathComponent:[[NSProcessInfo processInfo]
                                         globallyUniqueString]];
  [job writeToFile:path atomically:YES];
  chmod([path fileSystemRepresentation], 0600);
  NSString *python = nil;
  @try {
    NSTask *t = [[[NSTask alloc] init] autorelease];
    NSPipe *out = [NSPipe pipe];
    [t setLaunchPath:@"/opt/local/bin/python3.12"];
    [t setArguments:[NSArray
                        arrayWithObjects:@"-I", @"-B",
                                         [Root stringByAppendingPathComponent:
                                                   @"Tools/service_runtime.py"],
                                         @"prepare", path, nil]];
    [t setStandardOutput:out];
    [t setStandardError:[NSFileHandle fileHandleWithNullDevice]];
    [t launch];
    NSData *data = [[out fileHandleForReading] readDataToEndOfFile];
    [t waitUntilExit];
    if ([t terminationStatus] == 0)
      python =
          [[[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding]
              autorelease];
  } @catch (NSException *e) {
  }
  [[NSFileManager defaultManager] removeItemAtPath:path error:NULL];
  [self
      performSelectorOnMainThread:@selector(pythonPrepared:)
                       withObject:[NSDictionary
                                      dictionaryWithObjectsAndKeys:
                                          python ?: @"", @"python",
                                          [job objectForKey:@"working_dir"],
                                          @"working_dir", nil]
                    waitUntilDone:NO
                            modes:[NSArray
                                      arrayWithObjects:NSDefaultRunLoopMode,
                                                       NSModalPanelRunLoopMode,
                                                       nil]];
  [p drain];
}
- (void)pythonPrepared:(NSDictionary *)result {
  preparing = NO;
  if (!editor)
    return;
  NSString *python = [result objectForKey:@"python"];
  if (![[[[editDirectory stringValue] stringByExpandingTildeInPath]
          stringByStandardizingPath]
          isEqual:[[result objectForKey:@"working_dir"]
                      stringByStandardizingPath]])
    python = nil;
  if ([python length])
    [editInterpreter
        setStringValue:[python stringByTrimmingCharactersInSet:
                                   [NSCharacterSet
                                       whitespaceAndNewlineCharacterSet]]];
  else
    [self notice:@"Окружение не подготовлено"
            text:@"Проверьте интерпретатор, requirements.txt, сеть и "
                 @"совместимость зависимостей с OS X 10.6. Служба ещё не "
                 @"создавалась."];
  for (NSView *tab in [editorAdvanced subviews])
    if ([tab isKindOfClass:[NSTabView class]])
      for (NSTabViewItem *item in [(NSTabView *)tab tabViewItems])
        for (NSView *v in [[item view] subviews])
          if ([v isKindOfClass:[NSButton class]] && [(NSButton *)v tag] == 27) {
            [(NSButton *)v setEnabled:YES];
            [(NSButton *)v setTitle:@"Подготовить окружение"];
          }
}

- (void)checkProject:(id)sender {
  if (preparing)
    return;
  NSString *program = [[editProgram stringValue] stringByExpandingTildeInPath],
           *folder = [[editDirectory stringValue] stringByExpandingTildeInPath];
  if (![program isAbsolutePath] || ![folder isAbsolutePath]) {
    [self notice:@"Выберите программу и папку"
            text:@"Затем можно проверить окружение и соединения без запуска "
                 @"службы."];
    return;
  }
  NSString *runtime =
      [[NSArray arrayWithObjects:@"python", @"shell", @"executable", nil]
          objectAtIndex:[editRuntime indexOfSelectedItem]];
  NSMutableArray *dependencies = [NSMutableArray array],
                 *connections = [NSMutableArray array],
                 *arguments = [NSMutableArray array];
  for (NSString *line in
       [[editDependencies string] componentsSeparatedByString:@"\n"])
    if ([line length])
      [dependencies addObject:line];
  for (NSString *line in
       [[editConnections string] componentsSeparatedByString:@"\n"])
    if ([line length])
      [connections addObject:line];
  for (NSString *line in [[editArgs string] componentsSeparatedByString:@"\n"])
    if ([line length])
      [arguments addObject:line];
  NSArray *command =
      [runtime isEqual:@"executable"] ? [NSArray arrayWithObject:program]
      : [runtime isEqual:@"shell"]
          ? [NSArray arrayWithObjects:@"/bin/bash", program, nil]
          : [NSArray arrayWithObjects:[editInterpreter stringValue], @"-B",
                                      @"-u", program, nil];
  NSDictionary *job = [NSDictionary
      dictionaryWithObjectsAndKeys:program, @"program", folder, @"working_dir",
                                   runtime, @"runtime",
                                   [editInterpreter stringValue],
                                   @"interpreter",
                                   [editRequirements stringValue],
                                   @"requirements", [editEnvironment string],
                                   @"environment", dependencies,
                                   @"dependencies", connections, @"connections",
                                   [command
                                       arrayByAddingObjectsFromArray:arguments],
                                   @"command", arguments, @"arguments",
                                   [[editDataDirectory stringValue]
                                       stringByExpandingTildeInPath],
                                   @"data_directory",
                                   [editProtocol indexOfSelectedItem] == 1
                                       ? @"https"
                                       : @"http",
                                   @"origin_protocol",
                                   [[editCA stringValue]
                                       stringByExpandingTildeInPath],
                                   @"origin_ca", nil];
  preparing = YES;
  [(NSButton *)sender setEnabled:NO];
  [(NSButton *)sender setTitle:@"Проверяем…"];
  [operations addOperation:[[[NSInvocationOperation alloc]
                               initWithTarget:self
                                     selector:@selector(checkRuntime:)
                                       object:job] autorelease]];
}
- (void)checkRuntime:(NSDictionary *)job {
  NSAutoreleasePool *p = [NSAutoreleasePool new];
  NSString *path = [NSTemporaryDirectory()
      stringByAppendingPathComponent:[[NSProcessInfo processInfo]
                                         globallyUniqueString]];
  [job writeToFile:path atomically:YES];
  chmod([path fileSystemRepresentation], 0600);
  NSString *message = @"Проверка не выполнена.";
  @try {
    NSTask *t = [[[NSTask alloc] init] autorelease];
    NSPipe *out = [NSPipe pipe];
    [t setLaunchPath:@"/opt/local/bin/python3.12"];
    [t setArguments:[NSArray
                        arrayWithObjects:@"-I", @"-B",
                                         [Root stringByAppendingPathComponent:
                                                   @"Tools/service_runtime.py"],
                                         @"check", path, nil]];
    [t setStandardOutput:out];
    [t setStandardError:out];
    [t launch];
    NSData *raw = [[out fileHandleForReading] readDataToEndOfFile];
    [t waitUntilExit];
    if ([raw length] && [raw length] < 4096)
      message =
          [[[NSString alloc] initWithData:raw encoding:NSUTF8StringEncoding]
              autorelease];
  } @catch (NSException *e) {
  }
  [[NSFileManager defaultManager] removeItemAtPath:path error:NULL];
  [self
      performSelectorOnMainThread:@selector(runtimeChecked:)
                       withObject:message
                    waitUntilDone:NO
                            modes:[NSArray
                                      arrayWithObjects:NSDefaultRunLoopMode,
                                                       NSModalPanelRunLoopMode,
                                                       nil]];
  [p drain];
}
- (void)runtimeChecked:(NSString *)message {
  preparing = NO;
  if (!editor)
    return;
  for (NSView *v in [[editor contentView] subviews])
    if ([v isKindOfClass:[NSButton class]] && [(NSButton *)v tag] == 28) {
      [(NSButton *)v setEnabled:YES];
      [(NSButton *)v setTitle:@"Проверить настройки"];
    }
  [self notice:@"Проверка настроек" text:message];
}

- (void)synchronizePublications:(NSString *)serviceLabel {
  NSAutoreleasePool *p = [NSAutoreleasePool new];
  NSString *support =
      [NSHomeDirectory() stringByAppendingPathComponent:
                             @"Library/Application Support/CloudPub Desk"];
  NSArray *all =
      [NSArray arrayWithContentsOfFile:
                   [support stringByAppendingPathComponent:@"Profiles.plist"]];
  NSDictionary *engine = [NSDictionary
      dictionaryWithContentsOfFile:
          [support stringByAppendingPathComponent:@"EngineState.plist"]];
  BOOL ok = YES;
  for (NSDictionary *publication in all) {
    NSString *identity = [publication objectForKey:@"id"];
    if ([publication objectForKey:@"adapter"] ||
        ![[publication objectForKey:@"serviceLabel"] isEqual:serviceLabel] ||
        ![[[[engine objectForKey:@"profiles"] objectForKey:identity]
            objectForKey:@"running"] boolValue])
      continue;
    NSDictionary *stop = DeskSendControlWait([NSDictionary
        dictionaryWithObjectsAndKeys:@"stop", @"action", identity, @"id", nil]);
    if (![[stop objectForKey:@"ok"] boolValue]) {
      ok = NO;
      break;
    }
    BOOL stopped = NO;
    for (int i = 0; i < 100; i++) {
      NSDictionary *state = [NSDictionary
          dictionaryWithContentsOfFile:
              [support stringByAppendingPathComponent:@"EngineState.plist"]];
      if (![[[[state objectForKey:@"profiles"] objectForKey:identity]
              objectForKey:@"running"] boolValue]) {
        stopped = YES;
        break;
      }
      usleep(100000);
    }
    if (!stopped) {
      ok = NO;
      break;
    }
    NSDictionary *start = DeskSendControlWait([NSDictionary
        dictionaryWithObjectsAndKeys:@"start", @"action", identity, @"id",
                                     [NSNumber numberWithBool:YES],
                                     @"publicConfirmed", nil]);
    if (![[start objectForKey:@"ok"] boolValue])
      ok = NO;
  }
  if (!ok)
    [self performSelectorOnMainThread:@selector(publicationSyncFailed:)
                           withObject:nil
                        waitUntilDone:NO];
  [p drain];
}
- (void)publicationSyncFailed:(id)sender {
  [self notice:@"Служба сохранена"
          text:@"Её туннель не удалось переподключить. Откройте «Туннели» и "
               @"проверьте состояние. Данные сохранены."];
}
