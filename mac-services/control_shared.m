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
#include <sys/socket.h>
#include <sys/un.h>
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
BOOL DeskOperationIDValid(NSString *identity) {
  return [identity isKindOfClass:[NSString class]] && [identity length] == 36 &&
      [[NSPredicate predicateWithFormat:@"SELF MATCHES %@",
          @"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"]
          evaluateWithObject:identity];
}

static BOOL LocalAddress(NSString *path, struct sockaddr_un *address) {
  memset(address, 0, sizeof(*address));
  const char *name = [path fileSystemRepresentation];
  if (strlen(name) >= sizeof(address->sun_path)) return NO;
  address->sun_family = AF_UNIX;
  strcpy(address->sun_path, name);
  return YES;
}

static BOOL TransferLocal(int fd, void *contents, size_t remaining, BOOL sendPacket) {
  char *bytes = contents;
  while (remaining) {
    ssize_t n = sendPacket ? write(fd, bytes, remaining) : read(fd, bytes, remaining);
    if (n < 0 && errno == EINTR) continue;
    if (n <= 0) return NO;
    bytes += n;
    remaining -= n;
  }
  return YES;
}

BOOL DeskSendLocalPacket(int fd, NSData *data) {
  if (![data length] || [data length] > 2000000) return NO;
  uint32_t length = htonl([data length]);
  return TransferLocal(fd,&length,sizeof(length),YES) &&
      TransferLocal(fd,(void *)[data bytes],[data length],YES);
}

NSData *DeskReceiveLocalPacket(int fd, NSUInteger limit) {
  uint32_t length;
  if (!TransferLocal(fd,&length,sizeof(length),NO)) return nil;
  length = ntohl(length);
  if (!length || length > limit) return nil;
  NSMutableData *data = [NSMutableData dataWithLength:length];
  return TransferLocal(fd,[data mutableBytes],length,NO) ? data : nil;
}

NSFileHandle *DeskLocalListener(NSString *directory, NSString *name) {
  NSString *path = [directory stringByAppendingPathComponent:name];
  struct sockaddr_un address;
  if (!LocalAddress(path,&address)) return nil;
  struct stat st;
  const char *socketPath = [path fileSystemRepresentation];
  if (!lstat(socketPath,&st)) {
    if (!S_ISSOCK(st.st_mode) || st.st_uid != getuid() || unlink(socketPath)) return nil;
  } else if (errno != ENOENT) return nil;
  int fd = socket(AF_UNIX,SOCK_STREAM,0);
  if (fd < 0) return nil;
  if (fcntl(fd,F_SETFD,FD_CLOEXEC) || bind(fd,(struct sockaddr *)&address,sizeof(address)) ||
      chmod(socketPath,0600) || listen(fd,8)) {
    close(fd);
    return nil;
  }
  return [[[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:YES] autorelease];
}

static NSString *RemovalIntent(NSString *identity, NSString *route) {
  if (!DeskOperationIDValid(identity) || (route && !DeskOperationIDValid(route))) return nil;
  NSString *name = route ? [NSString stringWithFormat:@"Remove-%@-%@.plist",identity,route]
                         : [NSString stringWithFormat:@"Remove-%@.plist",identity];
  return [[NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/CloudPub Desk"]
      stringByAppendingPathComponent:name];
}

BOOL DeskRemovalPending(NSString *identity, NSString *route) {
  NSString *path = RemovalIntent(identity,route);
  struct stat st;
  return path && !lstat([path fileSystemRepresentation],&st) && S_ISREG(st.st_mode) &&
      st.st_uid == getuid() && (st.st_mode & 0777) == 0600;
}

void DeskClearRemovalIntent(NSString *identity, NSString *route) {
  if (DeskRemovalPending(identity,route))
    unlink([RemovalIntent(identity,route) fileSystemRepresentation]);
}

static BOOL RecordRemovalIntent(NSString *identity, NSString *route, NSString *guid) {
  NSString *path = RemovalIntent(identity,route);
  if (!path) return NO;
  if (DeskRemovalPending(identity,route)) {
    NSDictionary *existing = [NSDictionary dictionaryWithContentsOfFile:path];
    return [[existing objectForKey:@"provider_id"] isEqual:guid];
  }
  NSDictionary *record = [NSDictionary dictionaryWithObjectsAndKeys:
      identity,@"publication",guid,@"provider_id",[NSDate date],@"recorded",nil];
  NSData *bytes = [NSPropertyListSerialization dataFromPropertyList:record
      format:NSPropertyListBinaryFormat_v1_0 errorDescription:NULL];
  NSMutableData *buffer = [NSMutableData dataWithData:[[path stringByAppendingString:@".XXXXXX"] dataUsingEncoding:NSUTF8StringEncoding]];
  [buffer increaseLengthBy:1];
  char *pending = [buffer mutableBytes];
  int fd = mkstemp(pending);
  if (fd < 0) return NO;
  BOOL ok = TransferLocal(fd,(void *)[bytes bytes],[bytes length],YES) &&
      !fsync(fd) && !link(pending,[path fileSystemRepresentation]);
  close(fd);
  unlink(pending);
  if (ok) {
    int dir = open([[path stringByDeletingLastPathComponent] fileSystemRepresentation],O_RDONLY);
    if (dir >= 0) { fsync(dir); close(dir); }
  }
  return ok;
}

static NSDictionary *SendCommand(NSString *path, NSData *encoded, NSString *identity) {
  struct sockaddr_un address;
  if (!LocalAddress(path,&address)) return nil;
  for (int attempt=0; attempt<8; attempt++) {
    int fd=socket(AF_UNIX,SOCK_STREAM,0);
    if (fd<0) return nil;
    int one=1;
    setsockopt(fd,SOL_SOCKET,SO_NOSIGPIPE,&one,sizeof(one));
    struct timeval timeout={3,0};
    setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof(timeout));
    setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof(timeout));
    uid_t uid; gid_t gid;
    NSData *reply=nil;
    BOOL connected=!connect(fd,(struct sockaddr *)&address,sizeof(address)) &&
        !getpeereid(fd,&uid,&gid) && uid==getuid();
    if (connected && DeskSendLocalPacket(fd,encoded)) reply=DeskReceiveLocalPacket(fd,20000);
    close(fd);
    if (!reply) break;
    NSPropertyListFormat format;
    id result=[NSPropertyListSerialization propertyListFromData:reply
        mutabilityOption:NSPropertyListImmutable format:&format errorDescription:NULL];
    if (![result isKindOfClass:[NSDictionary class]]) break;
    if ([[result objectForKey:@"busy"] boolValue]) {
      usleep(100000);
      continue;
    }
    if ([[result objectForKey:@"nonce"] isEqual:identity]) return result;
    break;
  }
  return [NSDictionary dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO],@"ok",
      [NSNumber numberWithBool:YES],@"uncertain",identity,@"nonce",
      @"Агент не подтвердил результат. Обновите состояние перед повтором команды.",@"message",nil];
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
  NSString *identity=[request objectForKey:@"operation_id"];
  if (identity && !DeskOperationIDValid(identity)) return nil;
  if (!identity) {
    CFUUIDRef uuid=CFUUIDCreate(NULL);
    identity=[(NSString *)CFUUIDCreateString(NULL,uuid) autorelease];
    CFRelease(uuid);
  }
  NSMutableDictionary *payload = [[request mutableCopy] autorelease];
  [payload removeObjectForKey:@"operation_id"];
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
  NSString *socket = [[dir stringByDeletingLastPathComponent] stringByAppendingPathComponent:@"Command.sock"];
  if (!lstat([socket fileSystemRepresentation],&st)) {
    if (!S_ISSOCK(st.st_mode) || st.st_uid != getuid() || (st.st_mode & 0777) != 0600) return nil;
    NSDictionary *result = SendCommand(socket,encoded,identity);
    if (!result) return nil;
    NSMutableDictionary *direct = [[result mutableCopy] autorelease];
    [direct setObject:[NSNumber numberWithBool:YES] forKey:@"direct"];
    return direct;
  }
  if (errno != ENOENT) return nil;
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
static NSData *ProfileSecurityBytes(NSDictionary *profile, BOOL versionTwo) {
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
  if (versionTwo) {
    [data appendBytes:"ArtemLab Profile v2" length:19];
    for (NSString *key in [NSArray arrayWithObjects:@"continuous", @"minutes", @"hasToken", nil]) {
      id value = [profile objectForKey:key];
      if (value && ![value isKindOfClass:[NSNumber class]])
        return nil;
      if ([key isEqual:@"minutes"]) {
        if (value && ([value intValue] < 5 || [value intValue] > 60 ||
                      [value doubleValue] != [value intValue]))
          return nil;
      } else if (value && [value doubleValue] != 0 && [value doubleValue] != 1) {
        return nil;
      }
      uint32_t encoded = htonl(value ? [value unsignedIntValue] : UINT32_MAX);
      [data appendBytes:&encoded length:sizeof(encoded)];
    }
  }
  return data;
}
static NSData *ProfileSignature(NSDictionary *profile, BOOL versionTwo) {
  NSData *key = DeskControlKey();
  if (!key)
    return nil;
  NSData *raw = nil;
  @try {
    raw = ProfileSecurityBytes(profile, versionTwo);
  } @catch (NSException *error) {
    return nil;
  }
  if (!raw)
    return nil;
  unsigned char mac[CC_SHA256_DIGEST_LENGTH];
  CCHmac(kCCHmacAlgSHA256, [key bytes], [key length], [raw bytes], [raw length],
         mac);
  return [NSData dataWithBytes:mac length:sizeof(mac)];
}
NSData *DeskSignProfile(NSDictionary *profile) {
  return ProfileSignature(profile, YES);
}
static BOOL ProfileMatches(NSDictionary *profile, BOOL versionTwo) {
  NSData *expected = ProfileSignature(profile, versionTwo),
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
BOOL DeskProfileTrusted(NSDictionary *profile) {
  id version = [profile objectForKey:@"signatureVersion"];
  return version ? ([version isEqual:[NSNumber numberWithInt:2]] &&
                    ProfileMatches(profile, YES)) : ProfileMatches(profile, NO);
}

NSDictionary *DeskSendControlWait(NSDictionary *request) {
  NSDictionary *sent = DeskSendControl(request);
  if ([[sent objectForKey:@"direct"] boolValue] || ![[sent objectForKey:@"ok"] boolValue])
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

static NSDictionary *ResolveRemovalProfile(NSDictionary *profile) {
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
  return profile;
}

static BOOL PairedRemoval(NSDictionary *profile, NSString *route) {
  return [[profile objectForKey:@"adapter"] isEqual:@"personal-apps"] &&
      ([route isEqual:@"1a084e3a-3220-4e57-a617-08bc793a3cfd"] ||
       [route isEqual:@"c3a3beee-1c80-4907-a729-72ff858d54da"]);
}

BOOL DeskPrepareRemoteRemoval(NSDictionary *original) {
  NSDictionary *profile=ResolveRemovalProfile(original);
  if (!DeskProfileTrusted(profile)) return NO;
  NSString *route=[original objectForKey:@"route"];
  BOOL paired=PairedRemoval(profile,route);
  NSString *guid=paired ? route : [profile objectForKey:@"remoteGUID"];
  return ![guid length] || RecordRemovalIntent([profile objectForKey:@"id"],paired ? route : nil,guid);
}

NSDictionary *DeskRemoveRemotePublication(NSDictionary *original) {
  NSDictionary *profile=ResolveRemovalProfile(original);
  NSString *route=[original objectForKey:@"route"];
  NSString *identity=[profile objectForKey:@"id"];
  BOOL compatible=PairedRemoval(profile,route);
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
  if (!RecordRemovalIntent(identity,compatible ? route : nil,guid))
    return [NSDictionary dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:NO],@"ok",
        @"Не удалось сохранить намерение удалить адрес.",@"message",nil];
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
