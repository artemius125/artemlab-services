- (void)deskWriteState:(id)sender {
  NSMutableDictionary *items = [NSMutableDictionary dictionary];
  for (NSDictionary *p in profiles) {
    NSString *identity = [p objectForKey:@"id"];
    NSMutableDictionary *row = [NSMutableDictionary
        dictionaryWithObjectsAndKeys:[statuses objectForKey:identity] ?: @"Отключено", @"status",
                                     [logs objectForKey:identity] ?: @"", @"log",
                                     [NSNumber numberWithBool:[tasks objectForKey:identity] != nil],
                                     @"running", nil];
    [items setObject:row forKey:identity];
  }
  NSDictionary *state = [NSDictionary
      dictionaryWithObjectsAndKeys:items, @"profiles",
                                   [NSNumber
                                       numberWithDouble:[[NSDate date] timeIntervalSince1970]],
                                   @"updated", [NSNumber numberWithInt:getpid()], @"agent_pid",
                                   nil];
  NSString *path = [SupportPath() stringByAppendingPathComponent:@"EngineState.plist"];
  [state writeToFile:path atomically:YES];
  chmod([path fileSystemRepresentation], 0600);
}
- (void)deskPollControl:(id)sender {
  if (quitting)
    return;
  NSString *dir = [SupportPath() stringByAppendingPathComponent:@"ServiceDeskControl"];
  struct stat directory;
  if (lstat([dir fileSystemRepresentation], &directory) || !S_ISDIR(directory.st_mode) ||
      directory.st_uid != getuid() || (directory.st_mode & 0777) != 0700)
    return;
  NSFileManager *fm = [NSFileManager defaultManager];
  NSArray *files = [fm contentsOfDirectoryAtPath:dir error:NULL];
  NSUInteger count = 0;
  for (NSString *name in files) {
    if (![name hasSuffix:@".plist"] || [name length] != 42 || count++ >= 16)
      continue;
    NSString *nonce = [name stringByDeletingPathExtension];
    CFUUIDRef uuid = CFUUIDCreateFromString(NULL, (CFStringRef)nonce);
    if (!uuid)
      continue;
    CFRelease(uuid);
    NSString *path = [dir stringByAppendingPathComponent:name];
    int fd = open([path fileSystemRepresentation], O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    struct stat st;
    if (fd < 0)
      continue;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_uid != getuid() ||
        (st.st_mode & 0777) != 0600 || st.st_size > 20000) {
      close(fd);
      continue;
    }
    NSFileHandle *file =
        [[[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:YES] autorelease];
    NSData *encoded = [file readDataToEndOfFile];
    [file closeFile];
    unlink([path fileSystemRepresentation]);
    NSPropertyListFormat format;
    NSString *error = nil;
    id envelope = [NSPropertyListSerialization propertyListFromData:encoded
                                                   mutabilityOption:NSPropertyListImmutable
                                                             format:&format
                                                   errorDescription:&error];
    BOOL ok = NO;
    NSString *message = @"Неверная подпись команды.";
    NSDictionary *payload = nil;
    if ([envelope isKindOfClass:[NSDictionary class]] &&
        DeskVerifyControl([envelope objectForKey:@"payload"], [envelope objectForKey:@"mac"])) {
      payload = [NSPropertyListSerialization propertyListFromData:[envelope objectForKey:@"payload"]
                                                 mutabilityOption:NSPropertyListImmutable
                                                           format:&format
                                                 errorDescription:&error];
      if ([payload isKindOfClass:[NSDictionary class]]) {
        NSNumber *created = [payload objectForKey:@"created"];
        double age = [[NSDate date] timeIntervalSince1970] - [created doubleValue];
        if (![created isKindOfClass:[NSNumber class]] || !isfinite(age) || age < -5 || age > 60 ||
            ![[payload objectForKey:@"nonce"] isEqual:nonce] ||
            [controlNonces containsObject:nonce])
          payload = nil;
      } else
        payload = nil;
      if (payload) {
        [controlNonces addObject:nonce];
        if ([controlNonces count] > 128)
          [controlNonces removeObjectAtIndex:0];
        NSString *action = [payload objectForKey:@"action"];
        if ([action isEqual:@"update-account"] || [action isEqual:@"delete-account"]) {
          ok = NO;
          message = @"Измените аккаунт через системную Связку ключей в панели.";
        } else if ([action isEqual:@"delete-publication"]) {
          NSDictionary *r = [self deletePublication:payload];
          ok = [[r objectForKey:@"ok"] boolValue];
          message = [r objectForKey:@"message"];
        } else if ([action isEqual:@"publication-policy"]) {
          NSDictionary *r = [self publicationPolicy:payload];
          ok = [[r objectForKey:@"ok"] boolValue];
          message = [r objectForKey:@"message"];
        } else if ([action isEqual:@"update-profile"] || [action isEqual:@"delete-profile"]) {
          NSDictionary *r = [action isEqual:@"update-profile"]
                                ? [self updateProfile:payload]
                                : [self deleteProfileRequest:payload];
          ok = [[r objectForKey:@"ok"] boolValue];
          message = [r objectForKey:@"message"];
        } else if ([action isEqual:@"refresh"]) {
          ok = YES;
          message = @"Состояние обновлено.";
        } else if ([action isEqual:@"start"] || [action isEqual:@"stop"]) {
          NSInteger row = 0;
          NSMutableDictionary *profile = nil;
          for (NSMutableDictionary *p in profiles) {
            if ([[p objectForKey:@"id"] isEqual:[payload objectForKey:@"id"]]) {
              profile = p;
              break;
            }
            row++;
          }
          if (profile && [action isEqual:@"start"] && [profile objectForKey:@"securitySignature"] &&
              !DeskProfileTrusted(profile)) {
            profile = nil;
            message = @"Настройки изменены вне панели. Подтвердите их в "
                      @"CloudPub Desk.";
          }
          if (profile) {
            NSData *profileSignature = DeskSignProfile(profile);
            if (profileSignature)
              [profile setObject:profileSignature forKey:@"securitySignature"];
            [self persist];
            NSString *identity = [profile objectForKey:@"id"];
            NSString *route = [payload objectForKey:@"route"];
            BOOL personal = [[profile objectForKey:@"adapter"] isEqual:@"personal-apps"];
            BOOL validRoute = [route isEqual:@"1a084e3a-3220-4e57-a617-08bc793a3cfd"] ||
                              [route isEqual:@"c3a3beee-1c80-4907-a729-72ff858d54da"];
            if (personal && validRoute &&
                [[profile objectForKey:@"removedRoutes"] containsObject:route]) {
              ok = NO;
              message = @"Этот туннель убран. Создайте новый из настроек службы.";
            } else if (personal && validRoute) {
              NSMutableArray *disabled = [NSMutableArray
                  arrayWithArray:[profile objectForKey:@"disabledRoutes"] ?: [NSArray array]];
              if ([action isEqual:@"start"])
                [disabled removeObject:route];
              else if (![disabled containsObject:route])
                [disabled addObject:route];
              [profile setObject:disabled forKey:@"disabledRoutes"];
              NSData *signature = DeskSignProfile(profile);
              if (signature)
                [profile setObject:signature forKey:@"securitySignature"];
              [self persist];
              NSFileHandle *writer = [inputs objectForKey:identity];
              if (writer) {
                @try {
                  [writer writeData:[[NSString stringWithFormat:@"ROUTE_%@ %@\n",
                                                                [action isEqual:@"start"] ? @"START"
                                                                                          : @"STOP",
                                                                route]
                                        dataUsingEncoding:NSUTF8StringEncoding]];
                  ok = YES;
                } @catch (NSException *e) {
                }
              } else if ([action isEqual:@"start"]) {
                [self selectProfileAtIndex:row];
                [self start:nil];
                ok = YES;
              } else
                ok = YES;
            } else if (personal) {
              BOOL on = [action isEqual:@"start"];
              if (on)
                [profile setObject:[profile objectForKey:@"removedRoutes"] ?: [NSArray array]
                            forKey:@"disabledRoutes"];
              NSData *sig = DeskSignProfile(profile);
              if (sig)
                [profile setObject:sig forKey:@"securitySignature"];
              [self persist];
              if (on) {
                NSFileHandle *writer = [inputs objectForKey:identity];
                if (writer) {
                  for (NSString *routeID in
                       [NSArray arrayWithObjects:@"1a084e3a-3220-4e57-a617-08bc793a3cfd",
                                                 @"c3a3beee-1c80-4907-a729-72ff858d54da", nil])
                    if (![[profile objectForKey:@"removedRoutes"] containsObject:routeID])
                      @try {
                        [writer writeData:[[NSString stringWithFormat:@"ROUTE_START %@\n", routeID]
                                              dataUsingEncoding:NSASCIIStringEncoding]];
                      } @catch (NSException *e) {
                      }
                } else {
                  [self selectProfileAtIndex:row];
                  [self start:nil];
                }
              } else
                [self stopID:identity];
              ok = YES;
            } else if (!personal) {
              if ([action isEqual:@"start"]) {
                if (![tasks objectForKey:identity]) {
                  [self selectProfileAtIndex:row];
                  suppressPublicPrompt = [[payload objectForKey:@"publicConfirmed"] boolValue];
                  [self start:nil];
                  suppressPublicPrompt = NO;
                }
                ok = [tasks objectForKey:identity] != nil;
              } else {
                [self stopID:identity];
                ok = YES;
              }
            }
            message = ok ? @"Команда принята." : @"Не удалось управлять этой публикацией.";
          }
        } else if ([action isEqual:@"create"]) {
          message = @"Добавьте службу, затем создайте её туннель с выбранным "
                    @"аккаунтом.";
        }
      }
    }
    NSDictionary *reply = [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:ok], @"ok", message, @"message", nil];
    NSString *response =
        [dir stringByAppendingPathComponent:[nonce stringByAppendingString:@".reply"]];
    [reply writeToFile:response atomically:YES];
    chmod([response fileSystemRepresentation], 0600);
  }
  for (NSString *name in files)
    if ([name hasSuffix:@".reply"]) {
      NSString *path = [dir stringByAppendingPathComponent:name];
      NSDictionary *attr = [fm attributesOfItemAtPath:path error:NULL];
      if ([[attr objectForKey:NSFileModificationDate] timeIntervalSinceNow] < -120)
        [fm removeItemAtPath:path error:NULL];
    }
}
