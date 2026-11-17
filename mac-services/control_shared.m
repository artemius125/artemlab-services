#import "control_shared.h"
#import "machine_keychain.h"
#import <CommonCrypto/CommonDigest.h>
#import <CommonCrypto/CommonHMAC.h>
#import <Security/Authorization.h>
#import <Security/Security.h>
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
static const char *ControlService = "ru.artemlab.ServiceDesk.Control.v3";
static const char *ControlAccount = "control-key";
NSData *DeskControlKey(void) {
  NSData *d =
      ALKeychainRead(ControlService, @"control-key", ALSystemTunnelMode());
  return [d length] == 32 ? d : nil;
}
BOOL DeskInitializeControl(void) {
  unsigned char bytes[32];
  int fd = open("/dev/urandom", O_RDONLY);
  if (fd < 0)
    return NO;
  ssize_t n = read(fd, bytes, sizeof(bytes));
  close(fd);
  if (n != sizeof(bytes))
    return NO;
  CFMutableArrayRef applications =
      CFArrayCreateMutable(NULL, 0, &kCFTypeArrayCallBacks);
  for (NSString *path in
       [NSArray arrayWithObjects:
                    @"/Applications/Сервисы ArtemLab.app",
                    @"/Applications/Сервисы "
                    @"ArtemLab.app/Contents/Helpers/ArtemLab Tunnel Agent.app",
                    nil]) {
    SecTrustedApplicationRef app = NULL;
    if (SecTrustedApplicationCreateFromPath([path fileSystemRepresentation],
                                            &app) != errSecSuccess)
      return NO;
    CFArrayAppendValue(applications, app);
    CFRelease(app);
  }
  SecAccessRef access = NULL;
  if (SecAccessCreate(CFSTR("Управление публикациями ArtemLab"), applications,
                      &access) != errSecSuccess) {
    CFRelease(applications);
    return NO;
  }
  CFRelease(applications);
  SecKeychainItemRef existing = NULL;
  OSStatus found = SecKeychainFindGenericPassword(
      NULL, (UInt32)strlen(ControlService), ControlService,
      (UInt32)strlen(ControlAccount), ControlAccount, NULL, NULL, &existing);
  OSStatus status;
  if (found == errSecSuccess) {
    status = SecKeychainItemSetAccess(existing, access);
    if (status == errSecSuccess)
      status = SecKeychainItemModifyAttributesAndData(existing, NULL,
                                                      sizeof(bytes), bytes);
    CFRelease(existing);
  } else {
    SecKeychainAttribute attributes[2] = {
        {kSecServiceItemAttr, (UInt32)strlen(ControlService),
         (void *)ControlService},
        {kSecAccountItemAttr, (UInt32)strlen(ControlAccount),
         (void *)ControlAccount}};
    SecKeychainAttributeList list = {2, attributes};
    status = SecKeychainItemCreateFromContent(kSecGenericPasswordItemClass,
                                              &list, sizeof(bytes), bytes, NULL,
                                              access, NULL);
  }
  memset(bytes, 0, sizeof(bytes));
  CFRelease(access);
  return status == errSecSuccess;
}
BOOL DeskEnsureControl(void) {
  if (ALSystemTunnelMode())
    return DeskControlKey() != nil;
  SecKeychainItemRef item = NULL;
  OSStatus status = SecKeychainFindGenericPassword(
      NULL, (UInt32)strlen(ControlService), ControlService,
      (UInt32)strlen(ControlAccount), ControlAccount, NULL, NULL, &item);
  if (item)
    CFRelease(item);
  if (status == errSecItemNotFound)
    return DeskInitializeControl();
  if (status != errSecSuccess)
    return NO;
  return DeskControlKey() != nil;
}
BOOL DeskVerifyControl(NSData *payload, NSData *mac) {
  if (![payload isKindOfClass:[NSData class]] ||
      ![mac isKindOfClass:[NSData class]] || [payload length] > 16384 ||
      [mac length] != CC_SHA256_DIGEST_LENGTH)
    return NO;
  NSData *key = DeskControlKey();
  if (!key)
    return NO;
  unsigned char digest[CC_SHA256_DIGEST_LENGTH];
  CCHmac(kCCHmacAlgSHA256, [key bytes], [key length], [payload bytes],
         [payload length], digest);
  const unsigned char *given = [mac bytes];
  unsigned char delta = 0;
  for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++)
    delta |= digest[i] ^ given[i];
  return delta == 0;
}
NSDictionary *DeskSendControl(NSDictionary *request) {
  NSData *key = DeskEnsureControl() ? DeskControlKey() : nil;
  if (!key)
    return
        [NSDictionary dictionaryWithObjectsAndKeys:
                          [NSNumber numberWithBool:NO], @"ok",
                          @"Управление не подключено к Связке ключей. "
                          @"Разблокируйте её или повторите установку панели.",
                          @"message", nil];
  NSString *dir = [NSHomeDirectory()
      stringByAppendingPathComponent:
          @"Library/Application Support/CloudPub Desk/ServiceDeskControl"];
  NSFileManager *fm = [NSFileManager defaultManager];
  [fm createDirectoryAtPath:dir
      withIntermediateDirectories:YES
                       attributes:
                           [NSDictionary
                               dictionaryWithObject:[NSNumber
                                                        numberWithInt:0700]
                                             forKey:NSFilePosixPermissions]
                            error:NULL];
  struct stat st;
  if (lstat([dir fileSystemRepresentation], &st) || !S_ISDIR(st.st_mode) ||
      st.st_uid != getuid() || (st.st_mode & 0777) != 0700)
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Небезопасная папка управления.",
                                     @"message", nil];
  CFUUIDRef uuid = CFUUIDCreate(NULL);
  NSString *identity = (NSString *)CFUUIDCreateString(NULL, uuid);
  CFRelease(uuid);
  [identity autorelease];
  NSMutableDictionary *payload = [[request mutableCopy] autorelease];
  [payload setObject:identity forKey:@"nonce"];
  [payload setObject:[NSNumber
                         numberWithDouble:[[NSDate date] timeIntervalSince1970]]
              forKey:@"created"];
  NSString *error = nil;
  NSData *raw = [NSPropertyListSerialization
      dataFromPropertyList:payload
                    format:NSPropertyListBinaryFormat_v1_0
          errorDescription:&error];
  if (!raw || [raw length] > 16384)
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Слишком большой запрос.", @"message",
                                     nil];
  unsigned char digest[CC_SHA256_DIGEST_LENGTH];
  CCHmac(kCCHmacAlgSHA256, [key bytes], [key length], [raw bytes], [raw length],
         digest);
  NSDictionary *packet = [NSDictionary
      dictionaryWithObjectsAndKeys:raw, @"payload",
                                   [NSData dataWithBytes:digest
                                                  length:sizeof(digest)],
                                   @"mac", nil];
  NSData *encoded = [NSPropertyListSerialization
      dataFromPropertyList:packet
                    format:NSPropertyListBinaryFormat_v1_0
          errorDescription:&error];
  NSString *pending = [dir
      stringByAppendingPathComponent:[identity
                                         stringByAppendingString:@".pending"]];
  NSString *path = [dir
      stringByAppendingPathComponent:[identity
                                         stringByAppendingString:@".plist"]];
  int fd = open([pending fileSystemRepresentation],
                O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
  if (fd < 0)
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Не удалось отправить команду.",
                                     @"message", nil];
  NSFileHandle *out =
      [[[NSFileHandle alloc] initWithFileDescriptor:fd
                                     closeOnDealloc:YES] autorelease];
  @try {
    [out writeData:encoded];
    [out closeFile];
  } @catch (NSException *e) {
    unlink([pending fileSystemRepresentation]);
    return nil;
  }
  if (rename([pending fileSystemRepresentation],
             [path fileSystemRepresentation]))
    return nil;
  if ([[[NSProcessInfo processInfo] arguments]
          containsObject:@"--control-selftest"]) {
    [encoded
        writeToFile:[NSHomeDirectory()
                        stringByAppendingPathComponent:
                            @"Servers/.Migration/control-test-packet.plist"]
         atomically:YES];
    chmod(
        [[NSHomeDirectory() stringByAppendingPathComponent:
                                @"Servers/.Migration/control-test-packet.plist"]
            fileSystemRepresentation],
        0600);
  }
  if (ALSystemTunnelMode())
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:YES], @"ok",
                                     @"Команда передана системной службе.",
                                     @"message", identity, @"nonce", nil];
  NSTask *start = [[[NSTask alloc] init] autorelease];
  [start setLaunchPath:@"/bin/launchctl"];
  [start setArguments:[NSArray arrayWithObjects:@"start",
                                                @"home.artemlab.tunnel-agent",
                                                nil]];
  [start setStandardOutput:[NSFileHandle fileHandleWithNullDevice]];
  [start setStandardError:[NSFileHandle fileHandleWithNullDevice]];
  [start launch];
  return [NSDictionary
      dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:YES], @"ok",
                                   @"Команда передана клиенту. Состояние "
                                   @"обновится через несколько секунд.",
                                   @"message", identity, @"nonce", nil];
}
static NSData *ProfileSecurityBytes(NSDictionary *profile) {
  NSMutableData *data = [NSMutableData data];
  NSArray *keys = [NSArray
      arrayWithObjects:@"id", @"credentialID", @"port", @"public",
                       @"applicationAuth", @"adapter", @"users", @"auth",
                       @"persistent", @"autoResume", @"disabledRoutes", nil];
  for (NSString *key in keys) {
    NSString *value = [[profile objectForKey:key] description] ?: @"";
    NSData *bytes = [value dataUsingEncoding:NSUTF8StringEncoding];
    uint32_t length = htonl((uint32_t)[bytes length]);
    [data appendBytes:&length length:sizeof(length)];
    [data appendData:bytes];
  }
  if ([profile objectForKey:@"serviceLabel"] ||
      [profile objectForKey:@"routeAutomatic"] ||
      [profile objectForKey:@"removedRoutes"]) {
    for (NSString *key in [NSArray arrayWithObjects:@"serviceLabel", nil]) {
      NSData *b = [([profile objectForKey:key]
                        ?: @"") dataUsingEncoding:NSUTF8StringEncoding];
      uint32_t length = htonl([b length]);
      [data appendBytes:&length length:4];
      [data appendData:b];
    }
    for (NSString *route in [[profile objectForKey:@"removedRoutes"]
             sortedArrayUsingSelector:@selector(compare:)])
      [data appendData:[[NSString stringWithFormat:@"removed=%@;", route]
                           dataUsingEncoding:NSUTF8StringEncoding]];
    NSDictionary *policies = [profile objectForKey:@"routeAutomatic"];
    for (NSString *route in
         [[policies allKeys] sortedArrayUsingSelector:@selector(compare:)]) {
      NSData *b =
          [[NSString stringWithFormat:@"%@=%d;", route,
                                      [[policies objectForKey:route] boolValue]]
              dataUsingEncoding:NSUTF8StringEncoding];
      [data appendData:b];
    }
  }
  if ([profile objectForKey:@"remoteGUID"]) {
    NSData *b = [[profile objectForKey:@"remoteGUID"]
        dataUsingEncoding:NSUTF8StringEncoding];
    uint32_t length = htonl([b length]);
    [data appendBytes:&length length:4];
    [data appendData:b];
  }
  return data;
}
NSData *DeskSignProfile(NSDictionary *profile) {
  NSData *key = DeskControlKey();
  if (!key)
    return nil;
  NSData *raw = ProfileSecurityBytes(profile);
  unsigned char mac[CC_SHA256_DIGEST_LENGTH];
  CCHmac(kCCHmacAlgSHA256, [key bytes], [key length], [raw bytes], [raw length],
         mac);
  return [NSData dataWithBytes:mac length:sizeof(mac)];
}
BOOL DeskProfileTrusted(NSDictionary *profile) {
  NSData *expected = DeskSignProfile(profile),
         *actual = [profile objectForKey:@"securitySignature"];
  if (!expected || ![actual isKindOfClass:[NSData class]] ||
      [actual length] != [expected length])
    return NO;
  const unsigned char *a = [actual bytes], *b = [expected bytes];
  unsigned char difference = 0;
  for (NSUInteger i = 0; i < [expected length]; i++)
    difference |= a[i] ^ b[i];
  return difference == 0;
}

NSDictionary *DeskSendControlWait(NSDictionary *request) {
  NSDictionary *sent = DeskSendControl(request);
  if (![[sent objectForKey:@"ok"] boolValue])
    return sent;
  NSString *dir = [NSHomeDirectory()
      stringByAppendingPathComponent:
          @"Library/Application Support/CloudPub Desk/ServiceDeskControl"];
  NSString *path = [dir
      stringByAppendingPathComponent:[[sent objectForKey:@"nonce"]
                                         stringByAppendingString:@".reply"]];
  for (int i = 0; i < 80; i++) {
    int fd = open([path fileSystemRepresentation],
                  O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    if (fd >= 0) {
      struct stat st;
      if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_uid != getuid() ||
          (st.st_mode & 0777) != 0600 || st.st_size > 20000) {
        close(fd);
        break;
      }
      NSFileHandle *f =
          [[[NSFileHandle alloc] initWithFileDescriptor:fd
                                         closeOnDealloc:YES] autorelease];
      NSData *d = [f readDataToEndOfFile];
      [f closeFile];
      NSPropertyListFormat fmt;
      NSString *error = nil;
      id result = [NSPropertyListSerialization
          propertyListFromData:d
              mutabilityOption:NSPropertyListImmutable
                        format:&fmt
              errorDescription:&error];
      unlink([path fileSystemRepresentation]);
      if ([result isKindOfClass:[NSDictionary class]])
        return result;
      break;
    }
    usleep(100000);
  }
  return [NSDictionary dictionaryWithObjectsAndKeys:
                           [NSNumber numberWithBool:NO], @"ok",
                           @"Фоновый агент не ответил. Проверьте его "
                           @"состояние; повторять сохранение вслепую не нужно.",
                           @"message", nil];
}
OSStatus DeskStoreTunnelToken(NSString *account, NSString *token) {
  const char *service = "ru.artemlab.CloudPubDesk.token";
  NSData *d = [token dataUsingEncoding:NSUTF8StringEncoding];
  SecKeychainItemRef existing = NULL;
  OSStatus found = SecKeychainFindGenericPassword(
      NULL, (UInt32)strlen(service), service,
      (UInt32)[account lengthOfBytesUsingEncoding:NSUTF8StringEncoding],
      [account UTF8String], NULL, NULL, &existing);
  if (found == errSecSuccess) {
    OSStatus result = SecKeychainItemModifyAttributesAndData(
        existing, NULL, (UInt32)[d length], [d bytes]);
    CFRelease(existing);
    return result;
  }
  if (found != errSecItemNotFound)
    return found;
  CFMutableArrayRef apps =
      CFArrayCreateMutable(NULL, 0, &kCFTypeArrayCallBacks);
  for (NSString *path in
       [NSArray arrayWithObjects:
                    @"/Applications/Сервисы ArtemLab.app",
                    @"/Applications/Сервисы "
                    @"ArtemLab.app/Contents/Helpers/ArtemLab Tunnel Agent.app",
                    nil]) {
    SecTrustedApplicationRef app = NULL;
    OSStatus result = SecTrustedApplicationCreateFromPath(
        [path fileSystemRepresentation], &app);
    if (result != errSecSuccess) {
      CFRelease(apps);
      return result;
    }
    CFArrayAppendValue(apps, app);
    CFRelease(app);
  }
  SecAccessRef access = NULL;
  OSStatus result =
      SecAccessCreate(CFSTR("Токен туннеля ArtemLab"), apps, &access);
  CFRelease(apps);
  if (result != errSecSuccess)
    return result;
  SecKeychainAttribute attrs[2] = {
      {kSecServiceItemAttr, (UInt32)strlen(service), (void *)service},
      {kSecAccountItemAttr,
       (UInt32)[account lengthOfBytesUsingEncoding:NSUTF8StringEncoding],
       (void *)[account UTF8String]}};
  SecKeychainAttributeList list = {2, attrs};
  result = SecKeychainItemCreateFromContent(kSecGenericPasswordItemClass, &list,
                                            (UInt32)[d length], [d bytes], NULL,
                                            access, NULL);
  CFRelease(access);
  return result;
}

NSDictionary *DeskRemoveRemotePublication(NSDictionary *profile) {
  NSString *route = [profile objectForKey:@"route"];
  NSString *identity = [profile objectForKey:@"id"];
  for (NSDictionary *fresh in [NSArray
           arrayWithContentsOfFile:
               [NSHomeDirectory() stringByAppendingPathComponent:
                                      @"Library/Application Support/CloudPub "
                                      @"Desk/Profiles.plist"]])
    if ([[fresh objectForKey:@"id"] isEqual:identity]) {
      profile = fresh;
      break;
    }
  BOOL compatible =
      [[profile objectForKey:@"adapter"] isEqual:@"personal-apps"] &&
      ([route isEqual:@"1a084e3a-3220-4e57-a617-08bc793a3cfd"] ||
       [route isEqual:@"c3a3beee-1c80-4907-a729-72ff858d54da"]);
  NSString *guid = compatible ? route : [profile objectForKey:@"remoteGUID"];
  if (!DeskProfileTrusted(profile))
    return [NSDictionary
        dictionaryWithObjectsAndKeys:
            [NSNumber numberWithBool:NO], @"ok",
            @"Настройки адреса изменены вне панели. Удаление не выполнено.",
            @"message", nil];
  if (![guid length])
    return [NSDictionary dictionaryWithObject:[NSNumber numberWithBool:YES]
                                       forKey:@"ok"];
  NSString *account =
      [profile objectForKey:@"credentialID"] ?: [profile objectForKey:@"id"];
  const char *service = "ru.artemlab.CloudPubDesk.token";
  void *bytes = NULL;
  UInt32 length = 0;
  SecKeychainRef machine = NULL;
  if (ALSystemTunnelMode())
    SecKeychainOpen("/Library/Keychains/System.keychain", &machine);
  OSStatus status = SecKeychainFindGenericPassword(
      machine, (UInt32)strlen(service), service,
      (UInt32)[account lengthOfBytesUsingEncoding:NSUTF8StringEncoding],
      [account UTF8String], &length, &bytes, NULL);
  if (machine)
    CFRelease(machine);
  if (status != errSecSuccess)
    return [NSDictionary dictionaryWithObjectsAndKeys:
                             [NSNumber numberWithBool:NO], @"ok",
                             @"Токен аккаунта недоступен в Связке ключей.",
                             @"message", nil];
  NSString *token =
      [[[NSString alloc] initWithBytes:bytes
                                length:length
                              encoding:NSUTF8StringEncoding] autorelease];
  memset(bytes, 0, length);
  SecKeychainItemFreeContent(NULL, bytes);
  NSDictionary *cfg = [NSDictionary
      dictionaryWithObjectsAndKeys:token, @"token",
                                   [profile objectForKey:@"id"], @"agent_id",
                                   @"public", @"exposure", nil];
  NSDictionary *request = [NSDictionary
      dictionaryWithObjectsAndKeys:cfg, @"config", guid, @"guid",
                                   [NSNumber numberWithInt:getpid()], @"parent",
                                   nil];
  NSString *error = nil;
  NSData *raw = [NSPropertyListSerialization
      dataFromPropertyList:request
                    format:NSPropertyListBinaryFormat_v1_0
          errorDescription:&error];
  NSString *script =
      [[NSBundle mainBundle] pathForResource:@"remove_publication"
                                      ofType:@"py"];
  NSDictionary *result = nil;
  @try {
    NSTask *task = [[[NSTask alloc] init] autorelease];
    NSPipe *input = [NSPipe pipe], *output = [NSPipe pipe];
    [task setLaunchPath:@"/opt/local/bin/python3.12"];
    [task setArguments:[NSArray arrayWithObjects:@"-I", @"-B", script, nil]];
    [task setStandardInput:input];
    [task setStandardOutput:output];
    [task setStandardError:[NSFileHandle fileHandleWithNullDevice]];
    [task launch];
    [[input fileHandleForWriting] writeData:raw];
    [[input fileHandleForWriting] closeFile];
    NSData *data = [[output fileHandleForReading] readDataToEndOfFile];
    [task waitUntilExit];
    NSPropertyListFormat fmt;
    result = [NSPropertyListSerialization
        propertyListFromData:data
            mutabilityOption:NSPropertyListImmutable
                      format:&fmt
            errorDescription:&error];
  } @catch (NSException *e) {
  }
  return result
             ?: [NSDictionary dictionaryWithObjectsAndKeys:
                                  [NSNumber numberWithBool:NO], @"ok",
                                  @"CloudPub не подтвердил удаление. Настройки "
                                  @"сохранены.",
                                  @"message", nil];
}

// Authorization Services provides a private bidirectional pipe; credentials
// never enter argv or files.
static NSDictionary *RunCredentials(NSDictionary *request) {
  AuthorizationRef auth = NULL;
  OSStatus status = AuthorizationCreate(NULL, kAuthorizationEmptyEnvironment,
                                        kAuthorizationFlagDefaults, &auth);
  FILE *channel = NULL;
  if (status == errAuthorizationSuccess) {
    char *args[] = {NULL};
    status = AuthorizationExecuteWithPrivileges(
        auth,
        "/Applications/Сервисы ArtemLab.app/Contents/Helpers/TunnelCredentials",
        kAuthorizationFlagDefaults, args, &channel);
  }
  NSDictionary *result = nil;
  if (status == errAuthorizationSuccess && channel) {
    NSString *error = nil;
    NSData *d = [NSPropertyListSerialization
        dataFromPropertyList:request
                      format:NSPropertyListBinaryFormat_v1_0
            errorDescription:&error];
    if (d && [d length] <= 32768) {
      fprintf(channel, "%lu\n", (unsigned long)[d length]);
      fwrite([d bytes], 1, [d length], channel);
      fflush(channel);
      char length[12] = {0};
      if (fgets(length, sizeof(length), channel)) {
        char *end=NULL;
        unsigned long n = strtoul(length, &end, 10);
        if (n && n <= 20000 && end && !strcmp(end,"\n")) {
          NSMutableData *out = [NSMutableData dataWithLength:n];
          if (fread([out mutableBytes], 1, n, channel) == n) {
            NSPropertyListFormat f;
            id value = [NSPropertyListSerialization
                propertyListFromData:out
                    mutabilityOption:NSPropertyListImmutable
                              format:&f
                    errorDescription:&error];
            if ([value isKindOfClass:[NSDictionary class]])
              result = value;
          }
        }
      }
    }
    fclose(channel);
  }
  if (auth)
    AuthorizationFree(auth, kAuthorizationFlagDefaults);
  return result
             ?: [NSDictionary
                    dictionaryWithObjectsAndKeys:
                        [NSNumber numberWithBool:NO], @"ok",
                        status == errAuthorizationCanceled
                            ? @"Изменение аккаунта отменено."
                            : @"Не удалось изменить системную Связку ключей.",
                        @"message", nil];
}
NSDictionary *DeskChangeTunnelAccount(NSDictionary *request, NSString *token) {
  if (ALSystemTunnelMode()) {
    NSMutableDictionary *r = [[request mutableCopy] autorelease];
    if ([token length])
      [r setObject:token forKey:@"token"];
    return RunCredentials(r);
  }
  if ([token length] && DeskStoreTunnelToken([request objectForKey:@"id"],
                                             token) != errSecSuccess)
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Не удалось сохранить токен.", @"message",
                                     nil];
  return DeskSendControlWait(request);
}
NSDictionary *DeskMigrateSystemCredentials(void) {
  NSMutableDictionary *tokens = [NSMutableDictionary dictionary];
  NSMutableSet *accounts = [NSMutableSet set];
  NSString *support =
      [NSHomeDirectory() stringByAppendingPathComponent:
                             @"Library/Application Support/CloudPub Desk"];
  for (NSDictionary *a in
       [NSArray arrayWithContentsOfFile:
                    [support stringByAppendingPathComponent:@"Accounts.plist"]])
    if ([a objectForKey:@"id"])
      [accounts addObject:[a objectForKey:@"id"]];
  for (NSDictionary *p in
       [NSArray arrayWithContentsOfFile:
                    [support stringByAppendingPathComponent:@"Profiles.plist"]])
    if ([[p objectForKey:@"hasToken"] boolValue])
      [accounts
          addObject:[p objectForKey:@"credentialID"] ?: [p objectForKey:@"id"]];
  if (ALSystemTunnelMode())
    return RunCredentials([NSDictionary dictionaryWithObjectsAndKeys:
        @"refresh-trust", @"action", [accounts allObjects], @"accounts", nil]);
  NSData *key = ALKeychainRead(ControlService, @"control-key", NO);
  if ([key length] != 32)
    return [NSDictionary
        dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO], @"ok",
                                     @"Не удалось прочитать ключ управления из "
                                     @"пользовательской Связки ключей.",
                                     @"message", nil];
  for (NSString *a in accounts) {
    NSData *d = ALKeychainRead("ru.artemlab.CloudPubDesk.token", a, NO);
    if (![d length])
      return
          [NSDictionary dictionaryWithObjectsAndKeys:
                            [NSNumber numberWithBool:NO], @"ok",
                            @"Один из токенов недоступен. Перенос не выполнен.",
                            @"message", nil];
    [tokens setObject:d forKey:a];
  }
  return RunCredentials([NSDictionary
      dictionaryWithObjectsAndKeys:@"seed", @"action", key, @"controlKey",
                                   tokens, @"tokens", nil]);
}
