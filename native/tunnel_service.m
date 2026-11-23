#import "../mac-services/event_source.h"
// System-context tunnel controller. Foundation + Security only; no
// NSApplication or WindowServer.
#import "../mac-services/control_shared.h"
#import "../mac-services/machine_keychain.h"
#import <Foundation/Foundation.h>
#include <fcntl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <arpa/inet.h>
#include <math.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>
static volatile sig_atomic_t Stopping = 0;
static void StopSignal(int n) { Stopping = 1; }
static NSString *SupportPath() {
  return [NSHomeDirectory()
      stringByAppendingPathComponent:@"Library/Application Support/CloudPub Desk"];
}
static NSString *CredentialAccount(NSDictionary *p) {
  return [p objectForKey:@"credentialID"] ?: [p objectForKey:@"id"];
}
static NSString *GetToken(NSString *a) {
  NSData *d = ALKeychainRead("ru.artemlab.CloudPubDesk.token", a, YES);
  return d ? [[[NSString alloc] initWithData:d encoding:NSUTF8StringEncoding] autorelease] : nil;
}
// System credential deletion is performed by the administrator helper, after
// the controller checks references.
static NSDictionary *ServiceJob(NSString *l) {
  return [NSDictionary
      dictionaryWithContentsOfFile:[[@"/Library/LaunchDaemons" stringByAppendingPathComponent:l]
                                       stringByAppendingPathExtension:@"plist"]];
}
#import "../mac-services/publication_model.h"
@interface App : NSObject {
  NSMutableArray *profiles, *controlNonces;
  NSMutableDictionary *tasks, *handles, *buffers, *logs, *statuses, *urls, *inputs, *controlReceipts;
  NSInteger selectedIndex;
  BOOL quitting;
  NSTimer *shutdownTimer;
  BOOL controlRetryPending;
}
- (void)selectProfileAtIndex:(NSInteger)i;
- (void)readOutput:(NSNotification *)n;
- (void)taskEnded:(NSNotification *)n;
- (void)start:(id)s;
- (void)stopID:(NSString *)i;
- (BOOL)persist;
- (void)deskPollControl:(id)s;
- (void)finishShutdown:(id)s;
- (void)tick:(id)s;
- (NSDictionary *)publicationPolicy:(NSDictionary *)r;
- (NSDictionary *)deletePublication:(NSDictionary *)r;
- (NSDictionary *)updateProfile:(NSDictionary *)r;
- (NSDictionary *)deleteProfileRequest:(NSDictionary *)r;
@end
@implementation App
#include "profile_commands.inc"
- (id)init {
  if ((self = [super init])) {
    profiles = [NSMutableArray new];
    controlNonces = [NSMutableArray new];
    controlReceipts = [NSMutableDictionary new];
    tasks = [NSMutableDictionary new];
    handles = [NSMutableDictionary new];
    buffers = [NSMutableDictionary new];
    logs = [NSMutableDictionary new];
    statuses = [NSMutableDictionary new];
    urls = [NSMutableDictionary new];
    inputs = [NSMutableDictionary new];
    selectedIndex = -1;
    for (NSDictionary *p in
         [NSArray arrayWithContentsOfFile:[SupportPath()
                                              stringByAppendingPathComponent:@"Profiles.plist"]])
      if ([p isKindOfClass:[NSDictionary class]] &&
          [[p objectForKey:@"id"] isKindOfClass:[NSString class]])
        [profiles addObject:[[p mutableCopy] autorelease]];
    [[NSNotificationCenter defaultCenter] addObserver:self
                                             selector:@selector(readOutput:)
                                                 name:NSFileHandleReadCompletionNotification
                                               object:nil];
    [[NSNotificationCenter defaultCenter] addObserver:self
                                             selector:@selector(taskEnded:)
                                                 name:NSTaskDidTerminateNotification
                                               object:nil];
  }
  return self;
}
- (void)selectProfileAtIndex:(NSInteger)i {
  selectedIndex = i;
}
- (NSMutableDictionary *)selected {
  return selectedIndex >= 0 && selectedIndex < (NSInteger)[profiles count]
             ? [profiles objectAtIndex:selectedIndex]
             : nil;
}
- (NSString *)selectedID {
  return [[self selected] objectForKey:@"id"];
}
- (void)alert:(NSString *)title text:(NSString *)text {
  NSString *i = [self selectedID];
  if (i)
    [statuses setObject:[NSString stringWithFormat:@"Ошибка — %@: %@", title, text] forKey:i];
}
- (BOOL)persist {
  NSString *path = [SupportPath() stringByAppendingPathComponent:@"Profiles.plist"];
  // umask(077) in main applies to the temporary file used for the atomic write.
  return [profiles writeToFile:path atomically:YES];
}
- (void)start:(id)sender {
  NSMutableDictionary *p = [self selected];
  NSString *pid = [p objectForKey:@"id"];
  if (!p || [tasks objectForKey:pid] || quitting)
    return;
  if (DeskRemovalPending(pid,nil)) {
    [statuses setObject:@"Удаление адреса ожидает подтверждения" forKey:pid];
    return;
  }
  if (!DeskProfileTrusted(p)) {
    [statuses setObject:@"Ошибка — подпись настроек повреждена" forKey:pid];
    return;
  }
  NSString *label = [p objectForKey:@"serviceLabel"];
  if (label && ![p objectForKey:@"adapter"]) {
    NSDictionary *job = ServiceJob(label);
    NSString *port = [[job objectForKey:@"EnvironmentVariables"] objectForKey:@"ARTEMLAB_SERVICE_PORT"];
    if (!job || [port intValue] != [[p objectForKey:@"port"] intValue]) {
      [statuses setObject:@"Ошибка — проверьте порт службы в настройках туннеля" forKey:pid];
      return;
    }
  }
  if ([tasks count] >= 16) {
    [self alert:@"Лимит соединений" text:@"Достигнут предел 16 соединений."];
    return;
  }
  NSString *token = GetToken(CredentialAccount(p));
  if (![token length]) {
    [self alert:@"Нужен токен"
           text:@"Вставьте токен CloudPub в поле и сохраните профиль. Токен "
                @"хранится в системной Связке ключей."];
    return;
  }
  BOOL pub = [[p objectForKey:@"public"] boolValue];
  BOOL appAuth = [[p objectForKey:@"applicationAuth"] boolValue];
  BOOL networkPublic = pub || appAuth;
  NSMutableDictionary *cfg = [NSMutableDictionary
      dictionaryWithObjectsAndKeys:token, @"token", pid, @"agent_id", @"cloudpub.ru:443", @"server",
                                   networkPublic ? @"public" : @"private", @"exposure", nil];
  if (!networkPublic) {
    NSMutableArray *emails = [NSMutableArray array];
    NSCharacterSet *seps = [NSCharacterSet characterSetWithCharactersInString:@",;\n"];
    for (NSString *s in [[p objectForKey:@"users"] componentsSeparatedByCharactersInSet:seps]) {
      NSString *e =
          [s stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
      if ([e length])
        [emails addObject:e];
    }
    [cfg setObject:[NSDictionary dictionaryWithObjectsAndKeys:[p objectForKey:@"auth"], @"mode",
                                                              emails, @"users", nil]
            forKey:@"auth"];
  }
  if ([[p objectForKey:@"adapter"] isEqual:@"personal-apps"]) {
    NSMutableSet *disabled = [NSMutableSet setWithArray:[p objectForKey:@"disabledRoutes"] ?: [NSArray array]];
    for (NSString *route in [NSArray arrayWithObjects:@"1a084e3a-3220-4e57-a617-08bc793a3cfd",
                                                     @"c3a3beee-1c80-4907-a729-72ff858d54da",nil])
      if (DeskRemovalPending(pid,route)) [disabled addObject:route];
    [cfg setObject:[disabled allObjects] forKey:@"disabled_routes"];
  }
  if ([p objectForKey:@"serviceLabel"] && ![p objectForKey:@"adapter"]) {
    NSDictionary *origin =
        [ServiceJob([p objectForKey:@"serviceLabel"]) objectForKey:@"EnvironmentVariables"];
    [cfg setObject:[NSNumber numberWithBool:[[origin objectForKey:@"ARTEMLAB_ORIGIN_PROTOCOL"]
                                                isEqual:@"https"]]
            forKey:@"origin_tls"];
    [cfg setObject:[origin objectForKey:@"ARTEMLAB_ORIGIN_CA"] ?: @"" forKey:@"origin_ca"];
  }
  int seconds =
      [p objectForKey:@"signatureVersion"]
          ? ([[p objectForKey:@"continuous"] boolValue] ? 0 : [[p objectForKey:@"minutes"] intValue] * 60)
          : ([p objectForKey:@"adapter"] ? 0 : 5 * 60);
  NSMutableDictionary *payload = [NSMutableDictionary
      dictionaryWithObjectsAndKeys:cfg, @"config", [p objectForKey:@"port"], @"port",
                                   [NSNumber numberWithInt:seconds], @"seconds",
                                   [NSNumber numberWithInt:getpid()], @"parent",
                                   [NSNumber numberWithBool:networkPublic], @"public",
                                   [NSNumber numberWithBool:appAuth], @"application_auth", nil];
  [payload setObject:[NSNumber numberWithBool:[[p objectForKey:@"persistent"] boolValue]]
              forKey:@"persistent"];
  if ([p objectForKey:@"adapter"])
    [payload setObject:[p objectForKey:@"adapter"] forKey:@"adapter"];
  NSString *error = nil;
  NSData *data = [NSPropertyListSerialization dataFromPropertyList:payload
                                                            format:NSPropertyListXMLFormat_v1_0
                                                  errorDescription:&error];
  if (!data) {
    [self alert:@"Не удалось запустить" text:@"Ошибка подготовки настроек."];
    return;
  }
  NSString *python = @"/opt/local/bin/python3.12";
  if (![[NSFileManager defaultManager] isExecutableFileAtPath:python]) {
    [self alert:@"Python не найден"
           text:@"Клиенту требуется установленный Python 3.12 из MacPorts."];
    return;
  }
  NSTask *task = [[[NSTask alloc] init] autorelease];
  NSPipe *input = [NSPipe pipe], *output = [NSPipe pipe];
  [task setLaunchPath:python];
  [task setArguments:[NSArray arrayWithObjects:@"-I", @"-B", @"-u",
                                               [[NSBundle mainBundle] pathForResource:@"gui_worker"
                                                                               ofType:@"py"],
                                               nil]];
  [task setStandardInput:input];
  [task setStandardOutput:output];
  [task setStandardError:output];
  [task setEnvironment:[NSDictionary dictionaryWithObjectsAndKeys:@"/usr/bin:/bin:/opt/local/bin",
                                                                  @"PATH", @"en_US.UTF-8", @"LANG",
                                                                  NSHomeDirectory(), @"HOME", nil]];
  @try {
    [task launch];
    [tasks setObject:task forKey:pid];
    NSFileHandle *h = [output fileHandleForReading];
    [handles setObject:pid forKey:[NSValue valueWithNonretainedObject:h]];
    [buffers setObject:[NSMutableData data] forKey:pid];
    [logs setObject:[NSMutableString string] forKey:pid];
    [urls removeObjectForKey:pid];
    [statuses setObject:@"Подключение…" forKey:pid];
    NSFileHandle *writer = [input fileHandleForWriting];
    [inputs setObject:writer forKey:pid];
    [writer writeData:[[NSString stringWithFormat:@"%lu\n", (unsigned long)[data length]]
                          dataUsingEncoding:NSASCIIStringEncoding]];
    [writer writeData:data];
    [h readInBackgroundAndNotify];
  } @catch (NSException *e) {
    [self alert:@"Запуск не выполнен"
           text:@"Не удалось запустить клиент. Проверьте установку Python и "
                @"приложение."];
  }
}
- (void)append:(NSString *)line profile:(NSString *)pid {
  NSMutableString *log = [logs objectForKey:pid];
  if (!log) {
    log = [NSMutableString string];
    [logs setObject:log forKey:pid];
  }
  [log appendFormat:@"%@  %@\n",
                    [[NSDate date] descriptionWithCalendarFormat:@"%Y-%m-%d %H:%M:%S"
                                                        timeZone:nil
                                                          locale:nil],
                    line];
  if ([log length] > 12000)
    [log deleteCharactersInRange:NSMakeRange(0, [log length] - 10000)];
  NSString *dir = [SupportPath() stringByAppendingPathComponent:@"Events"];
  [[NSFileManager defaultManager]
            createDirectoryAtPath:dir
      withIntermediateDirectories:YES
                       attributes:[NSDictionary dictionaryWithObject:[NSNumber numberWithInt:0700]
                                                              forKey:NSFilePosixPermissions]
                            error:NULL];
  NSString *path = [dir stringByAppendingPathComponent:[pid stringByAppendingString:@".log"]];
  struct stat st;
  if (lstat([path fileSystemRepresentation], &st) == 0) {
    if (!S_ISREG(st.st_mode) || st.st_uid != getuid() || (st.st_mode & 0777) != 0600)
      return;
    if (st.st_size > 2000000)
      rename([path fileSystemRepresentation],
             [[path stringByAppendingString:@".1"] fileSystemRepresentation]);
  }
  int fd = open([path fileSystemRepresentation], O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW, 0600);
  if (fd >= 0) {
    NSString *event =
        [NSString stringWithFormat:@"%@  %@\n",
                                   [[NSDate date] descriptionWithCalendarFormat:@"%Y-%m-%d %H:%M:%S"
                                                                       timeZone:nil
                                                                         locale:nil],
                                   line];
    NSData *bytes = [event dataUsingEncoding:NSUTF8StringEncoding];
    write(fd, [bytes bytes], [bytes length]);
    close(fd);
  }
}
- (void)line:(NSString *)line profile:(NSString *)pid {
  if ([line hasPrefix:@"REGISTERED "]) {
    NSString *guid = [line substringFromIndex:11];
    BOOL valid = [[NSPredicate predicateWithFormat:@"SELF MATCHES %@", @"[A-Za-z0-9_-]{1,128}"]
        evaluateWithObject:guid];
    if (valid)
      for (NSMutableDictionary *p in profiles)
        if ([[p objectForKey:@"id"] isEqual:pid] && DeskProfileTrusted(p) &&
            ![[p objectForKey:@"adapter"] isEqual:@"personal-apps"]) {
          NSMutableDictionary *copy = [[p mutableCopy] autorelease];
          [copy setObject:guid forKey:@"remoteGUID"];
          if (SealProfile(copy, YES) && ![self commitProfile:copy replacing:p])
            [statuses setObject:@"Ошибка — идентификатор адреса не записан" forKey:pid];
          break;
        }
    return;
  }
  if ([line hasPrefix:@"AUTHENTICATED"]) {
    [statuses setObject:@"Авторизация выполнена, получаем домен…" forKey:pid];
    [self append:@"Защищённое соединение установлено." profile:pid];
  } else if ([line hasPrefix:@"PUBLISHED https://"]) {
    NSString *s = [line substringFromIndex:10];
    NSURL *u = [NSURL URLWithString:s];
    NSString *host = [u host];
    NSCharacterSet *bad = [[NSCharacterSet
        characterSetWithCharactersInString:@"abcdefghijklmnopqrstuvwxyz0123456789-."] invertedSet];
    if ([[u scheme] isEqual:@"https"] && [host hasSuffix:@".cloudpub.ru"] &&
        [host rangeOfCharacterFromSet:bad].location == NSNotFound && ![u user] && ![u password] &&
        (![u path] || ![[u path] length])) {
      [urls setObject:s forKey:pid];
      [urls writeToFile:[SupportPath() stringByAppendingPathComponent:@"CurrentURLs.plist"]
             atomically:YES];
      chmod([[SupportPath() stringByAppendingPathComponent:@"CurrentURLs.plist"]
                fileSystemRepresentation],
            0600);
      [statuses setObject:@"Подключено — публикация работает" forKey:pid];
      [self append:@"Публикация получила HTTPS-домен." profile:pid];
    }
  } else if ([line isEqual:@"PUBLICATION_STOPPED"]) {
    [statuses setObject:@"Остановлено — домен сохранён" forKey:pid];
    [self append:@"Публикация отключена; домен закреплён за профилем." profile:pid];
  } else if ([line isEqual:@"RECONNECTING"]) {
    [statuses setObject:@"Восстанавливаем соединение…" forKey:pid];
    [self append:@"Сеть недоступна; клиент повторит подключение автоматически." profile:pid];
  } else if ([line isEqual:@"STOP_UNCONFIRMED"]) {
    [statuses setObject:@"Отключение не подтверждено — проверьте кабинет" forKey:pid];
    [self append:@"Подтверждение отключения не получено." profile:pid];
  } else if ([line isEqual:@"REMOVAL_ACKNOWLEDGED"]) {
    [statuses setObject:@"Остановлено — удаление публикации подтверждено" forKey:pid];
    [urls removeObjectForKey:pid];
    [urls writeToFile:[SupportPath() stringByAppendingPathComponent:@"CurrentURLs.plist"]
           atomically:YES];
    [self append:@"CloudPub подтвердил удаление публикации." profile:pid];
  } else if ([line hasPrefix:@"REMOVAL_UNCONFIRMED"]) {
    [statuses setObject:@"Удаление не подтверждено — проверьте кабинет CloudPub" forKey:pid];
    [self append:@"Не удалось подтвердить удаление. Проверьте публикацию в "
                 @"кабинете."
         profile:pid];
  } else if ([line isEqual:@"FAILED POLICY_ACL"]) {
    [statuses setObject:@"Ошибка доступа — CloudPub отклонил пользователей" forKey:pid];
    [self append:@"Проверьте email: получатели доступа должны иметь аккаунты "
                 @"CloudPub. Локальная служба продолжает работу."
         profile:pid];
  } else if ([line isEqual:@"FAILED POLICY_LIMIT"]) {
    [statuses setObject:@"Ошибка — ограничение аккаунта CloudPub" forKey:pid];
    [self append:@"Проверьте лимиты аккаунта и список публикаций в CloudPub." profile:pid];
  } else if ([line isEqual:@"FAILED POLICY_PUBLISH"]) {
    [statuses setObject:@"Ошибка — CloudPub не создал публикацию" forKey:pid];
    [self append:@"Авторизация прошла, но сервис отклонил параметры "
                 @"публикации. Проверьте настройки доступа и кабинет CloudPub."
         profile:pid];
  } else if ([line hasPrefix:@"FAILED"]) {
    [statuses setObject:@"Ошибка подключения — проверьте токен, сеть и права" forKey:pid];
    [self append:@"Соединение завершилось с ошибкой. Токен и сообщения сервера "
                 @"не записываются."
         profile:pid];
  } else if ([line hasPrefix:@"CHANNEL_CLOSED"]) {
    [self append:@"Один из HTTP-каналов закрыт или истёк таймаут." profile:pid];
  } else if ([line isEqual:@"SESSION_FINISHED"]) {
    [self append:@"Время сессии истекло." profile:pid];
  } else if ([line isEqual:@"STOPPED"]) {
    [self append:@"Клиент остановлен." profile:pid];
  }
}
- (void)readOutput:(NSNotification *)n {
  NSFileHandle *h = [n object];
  NSValue *key = [NSValue valueWithNonretainedObject:h];
  NSString *pid = [handles objectForKey:key];
  if (!pid)
    return;
  NSData *d = [[n userInfo] objectForKey:NSFileHandleNotificationDataItem];
  NSMutableData *b = [buffers objectForKey:pid];
  if ([d length]) {
    [b appendData:d];
    if ([b length] > 32768) {
      [b setLength:0];
      [self append:@"Превышен размер ответа клиента." profile:pid];
    } else {
      while (1) {
        const unsigned char *bytes = [b bytes];
        NSUInteger i;
        for (i = 0; i < [b length] && bytes[i] != '\n'; i++)
          ;
        if (i == [b length])
          break;
        NSString *line = [[[NSString alloc] initWithBytes:bytes
                                                   length:i
                                                 encoding:NSUTF8StringEncoding] autorelease];
        [b replaceBytesInRange:NSMakeRange(0, i + 1) withBytes:NULL length:0];
        if (line)
          [self line:line profile:pid];
      }
    }
    [h readInBackgroundAndNotify];
  } else {
    [handles removeObjectForKey:key];
    [h closeFile];
  }
}
- (void)taskEnded:(NSNotification *)n {
  NSTask *task = [n object];
  NSString *found = nil;
  for (NSString *pid in tasks) {
    if ([tasks objectForKey:pid] == task) {
      found = pid;
      break;
    }
  }
  if (!found)
    return;
  NSString *pid = [[found copy] autorelease];
  [tasks removeObjectForKey:pid];
  NSFileHandle *writer = [inputs objectForKey:pid];
  if (writer) {
    @try {
      [writer closeFile];
    } @catch (NSException *e) {
    }
    [inputs removeObjectForKey:pid];
  }
  NSString *s = [statuses objectForKey:pid];
  if (![s hasPrefix:@"Остановлено"] && ![s hasPrefix:@"Удаление"] && ![s hasPrefix:@"Ошибка"]) {
    [statuses setObject:[task terminationStatus] == 0 ? @"Клиент завершил работу"
                                                      : @"Ошибка — клиент завершился"
                 forKey:pid];
  }
  if (quitting && ![tasks count])
    [self finishShutdown:nil];
}

- (void)stopID:(NSString *)pid {
  NSTask *t = [tasks objectForKey:pid];
  if (t && [t isRunning]) {
    [statuses setObject:@"Отключаем публикацию…" forKey:pid];
    NSFileHandle *writer = [inputs objectForKey:pid];
    @try {
      [writer writeData:[@"STOP\n" dataUsingEncoding:NSASCIIStringEncoding]];
      [writer closeFile];
    } @catch (NSException *e) {
      [t terminate];
    }
    [inputs removeObjectForKey:pid];
    }
}
#include "desk_engine.inc"
static NSArray *UpgradeResumeProfiles(void) {
  NSString *path = @"/Library/Application Support/ArtemLab/Resume-Once.plist";
  int fd = open([path fileSystemRepresentation], O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
  if (fd < 0) return nil;
  struct stat info;
  if (fstat(fd, &info) || !S_ISREG(info.st_mode) || info.st_uid ||
      (info.st_mode & 022) || info.st_size <= 0 || info.st_size > 8192) {
    close(fd); return nil;
  }
  NSFileHandle *file = [[[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:YES] autorelease];
  NSData *raw = [file readDataOfLength:info.st_size];
  [file closeFile];
  NSPropertyListFormat format;
  NSString *error = nil;
  id state = [NSPropertyListSerialization propertyListFromData:raw
      mutabilityOption:NSPropertyListImmutable format:&format errorDescription:&error];
  if (![state isKindOfClass:[NSDictionary class]]) return nil;
  id issued = [state objectForKey:@"created"];
  id ids = [state objectForKey:@"profiles"];
  if (![issued isKindOfClass:[NSNumber class]] || ![ids isKindOfClass:[NSArray class]] ||
      [ids count] > 32) return nil;
  NSTimeInterval age = [[NSDate date] timeIntervalSince1970] - [issued doubleValue];
  return age >= 0 && age < 90 ? ids : nil;
}
- (void)resumeAutomatic {
  NSArray *resume = UpgradeResumeProfiles();
  for (NSInteger i = 0; i < (NSInteger)[profiles count]; i++) {
    NSMutableDictionary *p = [profiles objectAtIndex:i];
    if (!DeskProfileTrusted(p))
      continue;
    if (resume) {
      if ([resume containsObject:[p objectForKey:@"id"] ?: @""]) {
        [self selectProfileAtIndex:i];
        [self start:nil];
      }
      continue;
    }
    NSString *a = [p objectForKey:@"adapter"];
    BOOL automatic = ALPublicationAutomatic(p, nil);
    if ([a isEqual:@"personal-apps"]) {
      NSMutableArray *disabled = [NSMutableArray array];
      automatic = NO;
      for (NSString *g in [NSArray arrayWithObjects:@"1a084e3a-3220-4e57-a617-08bc793a3cfd",
                                                    @"c3a3beee-1c80-4907-a729-72ff858d54da", nil]) {
        BOOL on = ALPublicationAutomatic(p, g);
        if ([[p objectForKey:@"removedRoutes"] containsObject:g] || DeskRemovalPending([p objectForKey:@"id"],g))
          on = NO;
        if (on)
          automatic = YES;
        else
          [disabled addObject:g];
      }
      if (![[p objectForKey:@"disabledRoutes"] isEqual:disabled]) {
        NSMutableDictionary *copy = [[p mutableCopy] autorelease];
        [copy setObject:disabled forKey:@"disabledRoutes"];
        if (!SealProfile(copy, YES) || ![self commitProfile:copy replacing:p])
          continue;
        p = copy;
      }
    }
    if (automatic && [[p objectForKey:@"hasToken"] boolValue]) {
      [self selectProfileAtIndex:i];
      [self start:nil];
    }
  }
}
- (void)finishShutdown:(id)timer {
  if (timer)
    for (NSTask *t in [tasks allValues])
      if ([t isRunning])
        kill([t processIdentifier], SIGKILL);
  [shutdownTimer invalidate];
  shutdownTimer = nil;
  NSDictionary *d = [NSDictionary
      dictionaryWithObjectsAndKeys:[NSDate date], @"date", [NSNumber numberWithBool:timer != nil],
                                   @"deadlineReached", [statuses allValues], @"results", nil];
  NSString *p = [SupportPath() stringByAppendingPathComponent:@"LastShutdown.plist"];
  [d writeToFile:p atomically:YES];
  chmod([p fileSystemRepresentation], 0600);
  exit(0);
}
- (void)controlEvent:(ALEventSource *)event {
  if([event signalNumber])Stopping=1;
  [self tick:nil];
}
- (void)retryControl:(id)sender {
  controlRetryPending=NO;
  [self tick:nil];
}
- (void)tick:(id)sender {
  if (Stopping && !quitting) {
    quitting = YES;
    if (![tasks count])
      [self finishShutdown:nil];
    shutdownTimer = [NSTimer scheduledTimerWithTimeInterval:3
                                                     target:self
                                                   selector:@selector(finishShutdown:)
                                                   userInfo:nil
                                                    repeats:NO];
    for (NSString *i in [tasks allKeys])
      [self stopID:i];
  }
  if (!quitting) {
    int fd = open(
        [[SupportPath() stringByAppendingPathComponent:@"Accounts.lock"] fileSystemRepresentation],
        O_RDWR | O_CREAT | O_NOFOLLOW, 0600);
    if (fd >= 0) {
      if (!flock(fd, LOCK_EX | LOCK_NB)) {
        [self deskPollControl:nil];
        flock(fd, LOCK_UN);
      } else if(!controlRetryPending) {
        // Retry only a contended command, never periodically while idle.
        controlRetryPending=YES;
        [self performSelector:@selector(retryControl:) withObject:nil afterDelay:.2];
      }
      close(fd);
    }
  }
}
@end
int main(int argc, char **argv) {
  NSAutoreleasePool *pool = [NSAutoreleasePool new];
  umask(077);
  SecKeychainSetUserInteractionAllowed(NO);
  if (geteuid() == 0)
    return 77;
  NSString *dir = SupportPath();
  struct stat st;
  if (lstat([dir fileSystemRepresentation], &st) || !S_ISDIR(st.st_mode) || st.st_uid != getuid() ||
      (st.st_mode & 0777) != 0700)
    return 78;
  if (!DeskControlKey()) {
    fputs("System control key unavailable\n", stderr);
    return 78;
  }
  if (argc == 2 && !strcmp(argv[1], "--check-credentials")) {
    for (NSDictionary *profile in
         [NSArray arrayWithContentsOfFile:[dir stringByAppendingPathComponent:@"Profiles.plist"]]) {
      // The editor may persist an unfinished, unsigned draft without a token.
      if (![profile objectForKey:@"securitySignature"] &&
          ![[profile objectForKey:@"hasToken"] boolValue] &&
          ![[profile objectForKey:@"autoResume"] boolValue])
        continue;
      if (!DeskProfileTrusted(profile)) {
        fputs("Profile signature invalid\n", stderr);
        return 78;
      } else if ([[profile objectForKey:@"hasToken"] boolValue] && !GetToken(CredentialAccount(profile))) {
        fputs("Profile token unavailable\n", stderr);
        return 78;
      }
    }
    puts("SYSTEM_CREDENTIALS_READY");
    return 0;
  }
  int lock = open([[dir stringByAppendingPathComponent:@"Agent.lock"] fileSystemRepresentation],
                  O_RDWR | O_CREAT | O_NOFOLLOW, 0600);
  if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB))
    return 73;
  signal(SIGTERM, StopSignal);
  signal(SIGINT, StopSignal);
  signal(SIGPIPE, SIG_IGN);
  NSString *commands=[dir stringByAppendingPathComponent:@"ServiceDeskControl"];
  if(mkdir([commands fileSystemRepresentation],0700) && errno!=EEXIST)return 78;
  if(lstat([commands fileSystemRepresentation],&st)||!S_ISDIR(st.st_mode)||st.st_uid!=getuid()||(st.st_mode&0777)!=0700)return 78;
  NSFileHandle *statusSocket = DeskLocalListener(dir, @"Engine.sock");
  NSFileHandle *commandSocket = DeskLocalListener(dir, @"Command.sock");
  if (!statusSocket || !commandSocket) return 78;
  App *engine = [App new];
  ALEventSource *events=[[ALEventSource alloc]initWithPaths:[NSArray arrayWithObject:commands]
      target:engine selector:@selector(controlEvent:) signals:YES];
  if(!events)return 78;
  [engine resumeAutomatic];
  [engine tick:nil]; // Drain commands already queued before the watch was installed.
  [[NSNotificationCenter defaultCenter] addObserver:engine selector:@selector(statusConnection:)
      name:NSFileHandleConnectionAcceptedNotification object:statusSocket];
  [[NSNotificationCenter defaultCenter] addObserver:engine selector:@selector(commandConnection:)
      name:NSFileHandleConnectionAcceptedNotification object:commandSocket];
  [statusSocket acceptConnectionInBackgroundAndNotify];
  [commandSocket acceptConnectionInBackgroundAndNotify];
  while (1) {
    NSAutoreleasePool *iteration = [NSAutoreleasePool new];
    [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate distantFuture]];
    [iteration drain];
  }
  [events release];
  [engine release];
  [pool drain];
  return 0;
}
