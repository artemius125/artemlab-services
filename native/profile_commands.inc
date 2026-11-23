static BOOL SealProfile(NSMutableDictionary *profile, BOOL legacyDefaults) {
  if (legacyDefaults && ![profile objectForKey:@"signatureVersion"]) {
    [profile setObject:[NSNumber numberWithBool:[profile objectForKey:@"adapter"] != nil] forKey:@"continuous"];
    [profile setObject:[NSNumber numberWithInt:5] forKey:@"minutes"];
  }
  NSData *signature = DeskSignProfile(profile);
  if (!signature)
    return NO;
  [profile setObject:[NSNumber numberWithInt:2] forKey:@"signatureVersion"];
  [profile setObject:signature forKey:@"securitySignature"];
  return YES;
}

static NSDictionary *ProfileWriteFailed(void) {
  return [NSDictionary dictionaryWithObjectsAndKeys:
      [NSNumber numberWithBool:NO], @"ok",
      @"Не удалось записать настройки профилей.", @"message", nil];
}

- (BOOL)commitProfile:(NSMutableDictionary *)next replacing:(NSMutableDictionary *)previous {
  NSMutableArray *original = [profiles mutableCopy];
  if (previous) {
    NSUInteger index = [profiles indexOfObjectIdenticalTo:previous];
    if (index == NSNotFound) {
      [original release];
      return NO;
    }
    if (next)
      [profiles replaceObjectAtIndex:index withObject:next];
    else
      [profiles removeObjectAtIndex:index];
  } else {
    [profiles addObject:next];
  }
  BOOL saved = [self persist];
  if (!saved)
    [profiles setArray:original];
  [original release];
  return saved;
}

- (NSDictionary *)deletePublication:(NSDictionary *)request {
  if (![[request objectForKey:@"remoteRemoved"] boolValue])
    return [NSDictionary dictionaryWithObjectsAndKeys:
                             [NSNumber numberWithBool:NO], @"ok",
                             @"CloudPub должен подтвердить удаление адреса.",
                             @"message", nil];
  NSString *route = [request objectForKey:@"route"],
           *identity = [request objectForKey:@"id"];
  NSDictionary *change = [NSDictionary
      dictionaryWithObjectsAndKeys:
          identity, @"id",
          [NSDictionary
              dictionaryWithObjectsAndKeys:route ?: @"", @"route",
                                           [NSNumber numberWithBool:NO],
                                           @"automatic", nil],
          @"fields", nil];
  NSDictionary *result = [self publicationPolicy:change];
  if (![[result objectForKey:@"ok"] boolValue])
    return result;
  NSMutableDictionary *profile = nil;
  for (NSMutableDictionary *p in profiles)
    if ([[p objectForKey:@"id"] isEqual:identity])
      profile = p;
  NSMutableDictionary *copy = [[profile mutableCopy] autorelease];
  NSMutableArray *removed = [NSMutableArray
                     arrayWithArray:[profile objectForKey:@"removedRoutes"]
                                        ?: [NSArray array]],
                 *disabled = [NSMutableArray
                     arrayWithArray:[profile objectForKey:@"disabledRoutes"]
                                        ?: [NSArray array]];
  if (![removed containsObject:route])
    [removed addObject:route];
  if (![disabled containsObject:route])
    [disabled addObject:route];
  [copy setObject:removed forKey:@"removedRoutes"];
  [copy setObject:disabled forKey:@"disabledRoutes"];
  BOOL last = [removed count] >= 2;
  if ((!last && !SealProfile(copy, YES)) ||
      ![self commitProfile:last ? nil : copy replacing:profile])
    return ProfileWriteFailed();
  if (last)
    [self stopID:identity];
  return [NSDictionary
      dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:YES], @"ok",
                                   @"Туннель убран; служба и данные сохранены.",
                                   @"message", nil];
}
- (NSDictionary *)publicationPolicy:(NSDictionary *)request {
  NSString *identity = [request objectForKey:@"id"];
  NSDictionary *f = [request objectForKey:@"fields"];
  NSString *route = [f objectForKey:@"route"];
  NSNumber *automatic = [f objectForKey:@"automatic"];
  NSMutableDictionary *profile = nil;
  for (NSMutableDictionary *p in profiles)
    if ([[p objectForKey:@"id"] isEqual:identity])
      profile = p;
  if (profile && !DeskProfileTrusted(profile))
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Подпись настроек повреждена. Сначала "
                                     @"восстановите проверенную копию профиля.",
                                     @"message", nil];
  BOOL paired = [[profile objectForKey:@"adapter"] isEqual:@"personal-apps"];
  BOOL validRoute = [route isEqual:@"1a084e3a-3220-4e57-a617-08bc793a3cfd"] ||
                    [route isEqual:@"c3a3beee-1c80-4907-a729-72ff858d54da"];
  if (!profile || ![automatic isKindOfClass:[NSNumber class]] ||
      (paired && (!validRoute || [[profile objectForKey:@"removedRoutes"]
                                     containsObject:route])) ||
      (!paired && [route length]))
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Неверная публикация.", @"message", nil];
  if (!paired) {
    NSMutableDictionary *copy = [[profile mutableCopy] autorelease];
    [copy setObject:automatic forKey:@"autoResume"];
    if (!SealProfile(copy, YES) || ![self commitProfile:copy replacing:profile])
      return ProfileWriteFailed();
    return [NSDictionary
        dictionaryWithObjectsAndKeys:
            [NSNumber numberWithBool:YES], @"ok",
            @"Автоподключение сохранено. Текущее соединение не изменено.",
            @"message", nil];
  }
  NSMutableDictionary *copy = [[profile mutableCopy] autorelease];
  NSMutableDictionary *policy = [NSMutableDictionary
      dictionaryWithDictionary:[profile objectForKey:@"routeAutomatic"]
                                   ?: [NSDictionary dictionary]];
  for (NSString *g in
       [NSArray arrayWithObjects:@"1a084e3a-3220-4e57-a617-08bc793a3cfd",
                                 @"c3a3beee-1c80-4907-a729-72ff858d54da", nil])
    if (![policy objectForKey:g])
      [policy
          setObject:[NSNumber
                        numberWithBool:([profile objectForKey:@"autoResume"]
                                            ? [[profile
                                                  objectForKey:@"autoResume"]
                                                  boolValue]
                                            : YES) &&
                                       ![[profile
                                           objectForKey:@"disabledRoutes"]
                                           containsObject:g]]
             forKey:g];
  [policy setObject:automatic forKey:route];
  [copy setObject:policy forKey:@"routeAutomatic"];
  [copy setObject:[NSNumber numberWithBool:YES] forKey:@"autoResume"];
  if (!SealProfile(copy, YES) || ![self commitProfile:copy replacing:profile])
    return ProfileWriteFailed();
  return [NSDictionary
      dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:YES], @"ok",
                                   @"Автоподключение этой службы сохранено.",
                                   @"message", nil];
}
// Metadata only: tokens enter Keychain in the front end, never this IPC packet.
- (NSDictionary *)updateProfile:(NSDictionary *)request {
  NSString *identity = [request objectForKey:@"id"];
  BOOL strictID =
      [identity isKindOfClass:[NSString class]] &&
      [[NSPredicate
          predicateWithFormat:@"SELF MATCHES %@",
                              @"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-["
                              @"0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"]
          evaluateWithObject:identity];
  CFUUIDRef uuid =
      strictID ? CFUUIDCreateFromString(NULL, (CFStringRef)identity) : NULL;
  if (!uuid)
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Неверный профиль.", @"message", nil];
  CFRelease(uuid);
  NSMutableDictionary *profile = nil;
  for (NSMutableDictionary *p in profiles)
    if ([[p objectForKey:@"id"] isEqual:identity])
      profile = p;
  if (profile && !DeskProfileTrusted(profile))
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Подпись настроек повреждена. Сначала "
                                     @"восстановите проверенную копию профиля.",
                                     @"message", nil];
  if ([tasks objectForKey:identity])
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Сначала отключите профиль. Работающий "
                                     @"туннель не перенастраивается незаметно.",
                                     @"message", nil];
  NSDictionary *fields = [request objectForKey:@"fields"];
  if (![fields isKindOfClass:[NSDictionary class]])
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Неверные настройки.", @"message", nil];
  NSString *name = [fields objectForKey:@"name"],
           *users = [fields objectForKey:@"users"],
           *authMode = [fields objectForKey:@"auth"];
  NSNumber *port = [fields objectForKey:@"port"],
           *pub = [fields objectForKey:@"public"],
           *automatic = [NSNumber numberWithBool:profile?ALPublicationAutomatic(profile,nil):NO],
           *continuousValue = [fields objectForKey:@"continuous"],
           *minutes = [fields objectForKey:@"minutes"];
  BOOL valid =
      [fields isKindOfClass:[NSDictionary class]] &&
      [name isKindOfClass:[NSString class]] && [name length] > 0 &&
      [name length] <= 80 &&
      [name rangeOfCharacterFromSet:[NSCharacterSet controlCharacterSet]]
              .location == NSNotFound &&
      [users isKindOfClass:[NSString class]] && [users length] <= 4096 &&
      [port isKindOfClass:[NSNumber class]] && [port intValue] >= 1024 &&
      [port intValue] <= 65535 &&
      ([authMode isEqual:@"form"] || [authMode isEqual:@"basic"]) &&
      [pub isKindOfClass:[NSNumber class]] &&
      [automatic isKindOfClass:[NSNumber class]] &&
      [continuousValue isKindOfClass:[NSNumber class]] &&
      [minutes isKindOfClass:[NSNumber class]] && [minutes intValue] >= 5 &&
      [minutes intValue] <= 60;
  BOOL pinned = [profile objectForKey:@"adapter"] != nil;
  if (!valid ||
      (!pinned && ![[fields objectForKey:@"applicationAuth"] boolValue] &&
       ![pub boolValue] && ![users length]))
    return [NSDictionary
        dictionaryWithObjectsAndKeys:
            [NSNumber numberWithBool:NO], @"ok",
            @"Проверьте название, порт и пользователей личного доступа.",
            @"message", nil];
  NSString *account = [fields objectForKey:@"credentialID"]
                          ?: (profile ? CredentialAccount(profile) : identity);
  if (![account isKindOfClass:[NSString class]])
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Неверный аккаунт.", @"message", nil];
  if ([fields objectForKey:@"credentialID"]) {
    BOOL known = NO;
    for (NSDictionary *a in
         [NSArray arrayWithContentsOfFile:
                      [SupportPath()
                          stringByAppendingPathComponent:@"Accounts.plist"]])
      if ([[a objectForKey:@"id"] isEqual:account])
        known = YES;
    for (NSDictionary *p in profiles)
      if ([CredentialAccount(p) isEqual:account])
        known = YES;
    if (!known)
      return [NSDictionary
          dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                       @"Аккаунт больше не существует.",
                                       @"message", nil];
  }
  if (profile && [profile objectForKey:@"remoteGUID"] &&
      ![account isEqual:CredentialAccount(profile)])
    return [NSDictionary dictionaryWithObjectsAndKeys:
                             [NSNumber numberWithBool:NO], @"ok",
                             @"Для другого аккаунта создайте новый туннель: "
                             @"адрес принадлежит прежнему аккаунту.",
                             @"message", nil];
  NSString *token = GetToken(account);
  if (![token length])
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Токен недоступен в Связке ключей.",
                                     @"message", nil];
  NSMutableDictionary *original = profile;
  if (!profile) {
    if ([profiles count] >= 16)
      return [NSDictionary
          dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                       @"Можно сохранить до 16 профилей.",
                                       @"message", nil];
    profile = [NSMutableDictionary
        dictionaryWithObjectsAndKeys:identity, @"id", identity, @"credentialID",
                                     [NSNumber numberWithBool:YES],
                                     @"persistent", nil];
  } else
    profile = [[profile mutableCopy] autorelease];
  NSString *service = [fields objectForKey:@"serviceLabel"];
  if (!pinned) {
    BOOL serviceValid =
        [service isKindOfClass:[NSString class]] &&
        [[NSPredicate predicateWithFormat:@"SELF MATCHES %@",
                                          @"home[.]artemlab[.][a-z0-9.-]{1,80}"]
            evaluateWithObject:service];
    NSDictionary *job = serviceValid ? ServiceJob(service) : nil;
    NSDictionary *environment = [job objectForKey:@"EnvironmentVariables"];
    BOOL owned = [[job objectForKey:@"UserName"] isEqual:NSUserName()] ||
                 [[environment objectForKey:@"ARTEMLAB_MANAGED_OWNER"] isEqual:NSUserName()];
    if (!job || !owned ||
        [[[job objectForKey:@"EnvironmentVariables"]
            objectForKey:@"ARTEMLAB_SERVICE_PORT"] intValue] != [port intValue])
      return [NSDictionary
          dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                       @"Выберите зарегистрированную службу.",
                                       @"message", nil];
    for (NSDictionary *other in ALPublications(profiles))
      if (![[other objectForKey:@"id"] isEqual:identity] &&
          [[other objectForKey:@"serviceLabel"] isEqual:service])
        return [NSDictionary dictionaryWithObjectsAndKeys:
                                 [NSNumber numberWithBool:NO], @"ok",
                                 @"Для этой службы уже настроен туннель.",
                                 @"message", nil];
    [profile setObject:service forKey:@"serviceLabel"];
  }
  [profile setObject:account forKey:@"credentialID"];
  [profile setObject:name forKey:@"name"];
  [profile setObject:automatic forKey:@"autoResume"];
  [profile setObject:continuousValue forKey:@"continuous"];
  [profile setObject:minutes forKey:@"minutes"];
  [profile setObject:[NSNumber numberWithBool:YES] forKey:@"hasToken"];
  if (!pinned) {
    [profile
        setObject:[NSNumber
                      numberWithBool:[[fields objectForKey:@"applicationAuth"]
                                         boolValue]]
           forKey:@"applicationAuth"];
    [profile setObject:port forKey:@"port"];
    [profile setObject:pub forKey:@"public"];
    [profile setObject:users forKey:@"users"];
    [profile setObject:authMode forKey:@"auth"];
  }
  if (!SealProfile(profile, NO) || ![self commitProfile:profile replacing:original])
    return ProfileWriteFailed();
  return [NSDictionary
      dictionaryWithObjectsAndKeys:
          [NSNumber numberWithBool:YES], @"ok",
          @"Настройки сохранены. Подключение запускается отдельной кнопкой.",
          @"message", nil];
}
- (NSDictionary *)deleteProfileRequest:(NSDictionary *)request {
  NSString *identity = [request objectForKey:@"id"];
  NSMutableDictionary *found = nil;
  for (NSMutableDictionary *p in profiles)
    if ([[p objectForKey:@"id"] isEqual:identity])
      found = p;
  if (!found || [[found objectForKey:@"adapter"] isEqual:@"personal-apps"] ||
      [tasks objectForKey:identity])
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Закреплённый или работающий профиль "
                                     @"удалить нельзя. Его можно отключить.",
                                     @"message", nil];
  if ([found objectForKey:@"remoteGUID"] &&
      ![[request objectForKey:@"remoteRemoved"] boolValue])
    return [NSDictionary dictionaryWithObjectsAndKeys:
                             [NSNumber numberWithBool:NO], @"ok",
                             @"Сначала подтвердите удаление адреса в CloudPub.",
                             @"message", nil];
  // Accounts have independent lifetimes; removing a publication never removes a
  // shared token.
  if (![self commitProfile:nil replacing:found])
    return ProfileWriteFailed();
  return [NSDictionary dictionaryWithObjectsAndKeys:
                           [NSNumber numberWithBool:YES], @"ok",
                           @"Профиль удалён. Локальная служба не изменялась.",
                           @"message", nil];
}
