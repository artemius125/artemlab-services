- (NSDictionary *)deskState {
  NSMutableDictionary *items = [NSMutableDictionary dictionary];
  for (NSDictionary *p in profiles) {
    NSString *identity = [p objectForKey:@"id"];
    NSMutableDictionary *row = [NSMutableDictionary
        dictionaryWithObjectsAndKeys:[statuses objectForKey:identity] ?: @"Отключено", @"status",
                                     [logs objectForKey:identity] ?: @"", @"log",
                                     [NSNumber numberWithBool:[tasks objectForKey:identity] != nil],
                                     @"running", nil];
    if (DeskRemovalPending(identity,nil)) [row setObject:[NSNumber numberWithBool:YES] forKey:@"pending_removal"];
    NSMutableArray *pendingRoutes = [NSMutableArray array];
    if ([[p objectForKey:@"adapter"] isEqual:@"personal-apps"])
      for (NSString *route in [NSArray arrayWithObjects:@"1a084e3a-3220-4e57-a617-08bc793a3cfd",
                                                       @"c3a3beee-1c80-4907-a729-72ff858d54da",nil])
        if (DeskRemovalPending(identity,route)) [pendingRoutes addObject:route];
    if ([pendingRoutes count]) [row setObject:pendingRoutes forKey:@"pending_routes"];
    NSTask *task = [tasks objectForKey:identity];
    if (task) [row setObject:[NSNumber numberWithInt:[task processIdentifier]] forKey:@"worker_pid"];
    [items setObject:row forKey:identity];
  }
  NSDictionary *state = [NSDictionary
      dictionaryWithObjectsAndKeys:items, @"profiles",
                                   [NSNumber
                                       numberWithDouble:[[NSDate date] timeIntervalSince1970]],
                                   @"updated", [NSNumber numberWithInt:getpid()], @"agent_pid",
                                   nil];
  return state;
}
- (void)statusConnection:(NSNotification *)note {
  NSFileHandle *listener = [note object];
  [listener acceptConnectionInBackgroundAndNotify];
  NSFileHandle *connection = [[note userInfo] objectForKey:NSFileHandleNotificationFileHandleItem];
  if (!connection) return;
  int fd = [connection fileDescriptor];
  uid_t uid; gid_t gid;
  if (!getpeereid(fd, &uid, &gid) && uid == getuid()) {
    struct timeval timeout = {0, 200000};
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
    NSData *data = [NSPropertyListSerialization dataFromPropertyList:[self deskState]
        format:NSPropertyListBinaryFormat_v1_0 errorDescription:NULL];
    DeskSendLocalPacket(fd,data);
  }
  [connection closeFile];
}
- (NSDictionary *)executeEncoded:(NSData *)encoded nonce:(NSString *)nonce {
  NSPropertyListFormat format;
  id envelope = [NSPropertyListSerialization propertyListFromData:encoded
                                                 mutabilityOption:NSPropertyListImmutable
                                                           format:&format
                                                 errorDescription:NULL];
  BOOL ok = NO;
  NSString *message = @"Неверная подпись команды.";
  NSDictionary *payload = nil;
  NSMutableDictionary *request = nil;
  if ([envelope isKindOfClass:[NSDictionary class]] &&
      DeskVerifyControl([envelope objectForKey:@"payload"], [envelope objectForKey:@"mac"])) {
    payload = [NSPropertyListSerialization propertyListFromData:[envelope objectForKey:@"payload"]
                                               mutabilityOption:NSPropertyListImmutable
                                                         format:&format
                                               errorDescription:NULL];
    if ([payload isKindOfClass:[NSDictionary class]]) {
      NSNumber *created = [payload objectForKey:@"created"];
      double age = [created isKindOfClass:[NSNumber class]]
                     ? [[NSDate date] timeIntervalSince1970] - [created doubleValue] : INFINITY;
      NSString *signedNonce = [payload objectForKey:@"nonce"];
      if (!nonce && DeskOperationIDValid(signedNonce)) nonce = signedNonce;
      NSDictionary *receipt = nonce ? [controlReceipts objectForKey:nonce] : nil;
      request = [[payload mutableCopy] autorelease];
      [request removeObjectForKey:@"created"];
      if ([[receipt objectForKey:@"request"] isEqual:request])
        return [receipt objectForKey:@"reply"];
      double now = [[NSDate date] timeIntervalSince1970];
      for (NSString *operation in [controlReceipts allKeys]) {
        NSDictionary *item=[controlReceipts objectForKey:operation];
        if (now-[[item objectForKey:@"received"] doubleValue] > 90) {
          [controlReceipts removeObjectForKey:operation];
          [controlNonces removeObject:operation];
        }
      }
      if (![created isKindOfClass:[NSNumber class]] || !isfinite(age) || age < -5 || age > 60 ||
          !nonce || ![signedNonce isEqual:nonce] ||
          [controlNonces containsObject:nonce] || [controlNonces count]>=128)
        payload = nil;
    } else
      payload = nil;
    if (payload) {
      [controlNonces addObject:nonce];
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
            profile = [[p retain] autorelease];
            break;
          }
          row++;
        }
        BOOL trusted = profile && DeskProfileTrusted(profile);
        if (profile && !trusted) {
          if ([action isEqual:@"stop"]) {
            [self stopID:[profile objectForKey:@"id"]];
            ok = YES;
            message = @"Соединение остановлено.";
          } else {
            message = @"Настройки изменены вне панели.";
          }
          profile = nil;
        }
        if (profile && [action isEqual:@"start"] &&
            DeskRemovalPending([profile objectForKey:@"id"], [payload objectForKey:@"route"])) {
          profile = nil;
          message = @"Сначала завершите удаление этого адреса.";
        }
        if (profile) {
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
            NSMutableDictionary *copy = [[profile mutableCopy] autorelease];
            [copy setObject:disabled forKey:@"disabledRoutes"];
            if (!SealProfile(copy, YES) || ![self commitProfile:copy replacing:profile]) {
              if ([action isEqual:@"stop"])
                [self stopID:identity];
              message = [ProfileWriteFailed() objectForKey:@"message"];
              goto reply;
            }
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
            if (on) {
              NSMutableDictionary *copy = [[profile mutableCopy] autorelease];
              [copy setObject:[profile objectForKey:@"removedRoutes"] ?: [NSArray array]
                        forKey:@"disabledRoutes"];
              if (!SealProfile(copy, YES) || ![self commitProfile:copy replacing:profile]) {
                message = [ProfileWriteFailed() objectForKey:@"message"];
                goto reply;
              }
              profile = copy;
            }
            if (on) {
              NSFileHandle *writer = [inputs objectForKey:identity];
              if (writer) {
                for (NSString *routeID in
                     [NSArray arrayWithObjects:@"1a084e3a-3220-4e57-a617-08bc793a3cfd",
                                               @"c3a3beee-1c80-4907-a729-72ff858d54da", nil])
                  if (![[profile objectForKey:@"removedRoutes"] containsObject:routeID] && !DeskRemovalPending(identity,routeID))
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
                [self start:nil];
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
reply:;
  NSMutableDictionary *reply = [NSMutableDictionary
      dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:ok], @"ok", message, @"message", nil];
  if (nonce) [reply setObject:nonce forKey:@"nonce"];
  if (payload && nonce) {
    [controlReceipts setObject:[NSDictionary dictionaryWithObjectsAndKeys:
        request, @"request", reply, @"reply",
        [NSNumber numberWithDouble:[[NSDate date] timeIntervalSince1970]],@"received",nil] forKey:nonce];
    NSString *action = [payload objectForKey:@"action"];
    if (ok && [[payload objectForKey:@"remoteRemoved"] boolValue] &&
        ([action isEqual:@"delete-publication"] || [action isEqual:@"delete-profile"]))
      DeskClearRemovalIntent([payload objectForKey:@"id"], [payload objectForKey:@"route"]);
  }
  return reply;
}
- (void)commandConnection:(NSNotification *)note {
  NSFileHandle *listener = [note object];
  [listener acceptConnectionInBackgroundAndNotify];
  NSFileHandle *connection = [[note userInfo] objectForKey:NSFileHandleNotificationFileHandleItem];
  if (!connection) return;
  int fd = [connection fileDescriptor];
  uid_t uid; gid_t gid;
  if (!quitting && !getpeereid(fd, &uid, &gid) && uid == getuid()) {
    struct timeval timeout = {0, 250000};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
    NSData *encoded = DeskReceiveLocalPacket(fd, 20000);
    if (encoded) {
      int lock = open([[SupportPath() stringByAppendingPathComponent:@"Accounts.lock"]
          fileSystemRepresentation], O_RDWR | O_CREAT | O_NOFOLLOW, 0600);
      if (lock >= 0 && !flock(lock, LOCK_EX | LOCK_NB)) {
        @try {
          NSDictionary *reply = [self executeEncoded:encoded nonce:nil];
          NSData *data = [NSPropertyListSerialization dataFromPropertyList:reply
              format:NSPropertyListBinaryFormat_v1_0 errorDescription:NULL];
          DeskSendLocalPacket(fd, data);
        } @finally { flock(lock, LOCK_UN); close(lock); }
      } else {
        if (lock >= 0) close(lock);
        NSData *busy = [NSPropertyListSerialization dataFromPropertyList:
          [NSDictionary dictionaryWithObject:[NSNumber numberWithBool:YES] forKey:@"busy"]
          format:NSPropertyListBinaryFormat_v1_0 errorDescription:NULL];
        DeskSendLocalPacket(fd, busy);
      }
    }
  }
  [connection closeFile];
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
    NSDictionary *reply = [self executeEncoded:encoded nonce:nonce];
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
