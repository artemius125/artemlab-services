// Administrator helper for System.keychain. Network workers never run as root.
#import "../mac-services/control_shared.h"
#import "../mac-services/machine_keychain.h"
#import <Foundation/Foundation.h>
#include <grp.h>
#include <pwd.h>
#include <signal.h>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static const char *TokenService = "ru.artemlab.CloudPubDesk.token";
static const char *KeyService = "ru.artemlab.ServiceDesk.Control.v3";
static NSDictionary *Reply(BOOL ok, NSString *message) {
  return [NSDictionary
      dictionaryWithObjectsAndKeys:[NSNumber numberWithBool:ok], @"ok", message, @"message", nil];
}
static NSDictionary *ReadRequest(FILE *stream) {
  char line[12] = {0};
  if (!fgets(line, sizeof(line), stream))
    return nil;
  char *end = NULL;
  unsigned long size = strtoul(line, &end, 10);
  if (!size || size > 32768 || !end || strcmp(end, "\n"))
    return nil;
  NSMutableData *data = [NSMutableData dataWithLength:size];
  if (fread([data mutableBytes], 1, size, stream) != size)
    return nil;
  NSPropertyListFormat format;
  NSString *error = nil;
  id value = [NSPropertyListSerialization propertyListFromData:data
                                              mutabilityOption:NSPropertyListImmutable
                                                        format:&format
                                              errorDescription:&error];
  return [value isKindOfClass:[NSDictionary class]] ? value : nil;
}
static void WriteReply(NSDictionary *reply, FILE *stream) {
  NSString *error = nil;
  NSData *data = [NSPropertyListSerialization dataFromPropertyList:reply
                                                            format:NSPropertyListBinaryFormat_v1_0
                                                  errorDescription:&error];
  fprintf(stream, "%lu\n", (unsigned long)[data length]);
  fwrite([data bytes], 1, [data length], stream);
  fflush(stream);
}
static BOOL UUIDString(id value) {
  return [value isKindOfClass:[NSString class]] &&
         [[NSPredicate predicateWithFormat:@"SELF MATCHES %@",
                                           @"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}"
                                           @"-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"]
             evaluateWithObject:value];
}
static struct passwd *InstallationUser(void) {
  const char *path = "/Library/Application Support/ArtemLab/Installation.plist";
  struct stat st;
  if (lstat(path, &st) || !S_ISREG(st.st_mode) || st.st_uid != 0 || (st.st_mode & 022))
    return NULL;
  NSString *name = [[NSDictionary dictionaryWithContentsOfFile:[NSString stringWithUTF8String:path]]
      objectForKey:@"UserName"];
  struct passwd *user = [name isKindOfClass:[NSString class]] ? getpwnam([name UTF8String]) : NULL;
  return user && user->pw_uid >= 500 ? user : NULL;
}
// A denied read is not an absent item: rollback must never delete an existing secret.
static BOOL KeyAbsent(const char *service, NSString *account) {
  SecKeychainRef keychain = NULL;
  if (SecKeychainOpen("/Library/Keychains/System.keychain", &keychain)) return NO;
  OSStatus status = SecKeychainFindGenericPassword(keychain, (UInt32)strlen(service), service,
      (UInt32)[account lengthOfBytesUsingEncoding:NSUTF8StringEncoding], [account UTF8String],
      NULL, NULL, NULL);
  CFRelease(keychain);
  return status == errSecItemNotFound;
}
// Updating signatures must never overwrite newer System.keychain tokens with
// the original login.keychain migration values. This operation changes ACLs only.
static NSDictionary *RefreshTrust(NSDictionary *request) {
  NSArray *accounts = [request objectForKey:@"accounts"];
  if (![accounts isKindOfClass:[NSArray class]] || [accounts count] > 32)
    return Reply(NO, @"Неверный список аккаунтов.");
  for (id account in accounts) if (!UUIDString(account)) return Reply(NO, @"Неверный аккаунт.");
  for (NSString *account in accounts)
    if (ALSystemKeychainRefreshAccess(TokenService, account))
      return Reply(NO, @"Не удалось обновить доступ к токену. Повторите обновление доступа.");
  return ALSystemKeychainRefreshAccess(KeyService, @"control-key")
      ? Reply(NO, @"Не удалось обновить доступ к ключу управления.")
      : Reply(YES, @"Доступ обновлён. Значения ключей и токенов сохранены.");
}
static NSDictionary *Seed(NSDictionary *request) {
  NSData *key = [request objectForKey:@"controlKey"];
  NSDictionary *tokens = [request objectForKey:@"tokens"];
  if (![key isKindOfClass:[NSData class]] || [key length] != 32 ||
      ![tokens isKindOfClass:[NSDictionary class]] || [tokens count] > 32)
    return Reply(NO, @"Неверный комплект учётных данных.");
  for (NSString *account in tokens) {
    NSData *token = [tokens objectForKey:account];
    if (!UUIDString(account) || ![token isKindOfClass:[NSData class]] || [token length] < 16 ||
        [token length] > 4096)
      return Reply(NO, @"Неверный токен аккаунта.");
  }
  NSMutableDictionary *previous = [NSMutableDictionary dictionary];
  for (NSString *account in tokens) {
    NSData *old = ALKeychainRead(TokenService, account, YES);
    if (!old && !KeyAbsent(TokenService, account))
      return Reply(NO, @"Нет доступа к прежнему системному токену. Данные не изменены.");
    [previous setObject:old ?: [NSNull null] forKey:account];
  }
  NSData *oldKey = ALKeychainRead(KeyService, @"control-key", YES);
  if (!oldKey && !KeyAbsent(KeyService, @"control-key"))
    return Reply(NO, @"Нет доступа к прежнему системному ключу. Данные не изменены.");
  BOOL ok = YES, restored = YES;
  for (NSString *account in tokens)
    if (ALSystemKeychainWrite(TokenService, account, [tokens objectForKey:account])) {
      ok = NO;
      break;
    }
  if (ok)
    ok = ALSystemKeychainWrite(KeyService, @"control-key", key) == errSecSuccess;
  if (!ok) {
    for (NSString *account in previous) {
      id old = [previous objectForKey:account];
      if (old == [NSNull null])
        restored &= ALSystemKeychainDelete(TokenService, account) == errSecSuccess;
      else
        restored &= ALSystemKeychainWrite(TokenService, account, old) == errSecSuccess;
    }
    if (oldKey)
      restored &= ALSystemKeychainWrite(KeyService, @"control-key", oldKey) == errSecSuccess;
    else
      restored &= ALSystemKeychainDelete(KeyService, @"control-key") == errSecSuccess;
  }
  return Reply(ok, ok ? @"Учётные данные перенесены в системную Связку ключей."
                      : restored ? @"Перенос не выполнен; прежние значения восстановлены."
                                 : @"Перенос и откат не завершены. Повторите перенос; исходная пользовательская Связка ключей сохранена.");
}
// Metadata and credentials change under the same lock as profile commands.
// User-owned files are always opened/written with the user's effective UID.
static NSDictionary *ChangeAccount(NSDictionary *request, struct passwd *user) {
  NSString *action = [request objectForKey:@"action"], *identity = [request objectForKey:@"id"];
  BOOL deleting = [action isEqual:@"delete-account"];
  if (!UUIDString(identity) || (!deleting && ![action isEqual:@"update-account"]))
    return Reply(NO, @"Неверная операция аккаунта.");
  id fields = [request objectForKey:@"fields"];
  if (fields && ![fields isKindOfClass:[NSDictionary class]])
    return Reply(NO, @"Неверные поля аккаунта.");
  NSString *token = [request objectForKey:@"token"],
           *name = [fields objectForKey:@"name"];
  if (!deleting && (![name isKindOfClass:[NSString class]] || ![name length] || [name length] > 80))
    return Reply(NO, @"Укажите название аккаунта.");
  if (token &&
      (![token isKindOfClass:[NSString class]] || [token length] < 16 || [token length] > 4096))
    return Reply(NO, @"Неверный токен.");
  NSString *support = [[NSString stringWithUTF8String:user->pw_dir]
      stringByAppendingPathComponent:@"Library/Application Support/CloudPub Desk"];
  NSString *path = [support stringByAppendingPathComponent:@"Accounts.plist"];
  uid_t saved = geteuid();
  if (seteuid(user->pw_uid))
    return Reply(NO, @"Не удалось открыть настройки пользователя.");
  int fd =
      open([[support stringByAppendingPathComponent:@"Accounts.lock"] fileSystemRepresentation],
           O_CREAT | O_RDWR | O_NOFOLLOW | O_NONBLOCK, 0600);
  struct stat st;
  BOOL locked = fd >= 0 && !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == user->pw_uid &&
                st.st_nlink == 1 && !flock(fd, LOCK_EX | LOCK_NB);
  NSArray *original = locked ? [NSArray arrayWithContentsOfFile:path] : nil;
  NSArray *profiles =
      locked
          ? [NSArray
                arrayWithContentsOfFile:[support stringByAppendingPathComponent:@"Profiles.plist"]]
          : nil;
  seteuid(saved);
  if (!locked) {
    if (fd >= 0)
      close(fd);
    return Reply(NO, @"Настройки заняты. Повторите действие.");
  }
  NSDictionary *result = nil;
  @try {
    if (!profiles || (original == nil && [[NSFileManager defaultManager] fileExistsAtPath:path])) {
      result = Reply(NO, @"Файлы настроек повреждены.");
    } else {
      BOOL used = NO, trusted = YES;
      for (NSDictionary *profile in profiles) {
        BOOL draft = ![profile objectForKey:@"securitySignature"] &&
                     ![[profile objectForKey:@"hasToken"] boolValue] &&
                     ![[profile objectForKey:@"autoResume"] boolValue];
        if (!draft && !DeskProfileTrusted(profile))
          trusted = NO;
        if ([([profile objectForKey:@"credentialID"]
                  ?: [profile objectForKey:@"id"]) isEqual:identity])
          used = YES;
      }
      if (!trusted || (deleting && used))
        result = Reply(NO, used ? @"Сначала удалите или переназначьте туннели аккаунта."
                                : @"Подпись профилей повреждена.");
      else {
        NSData *previous = ALKeychainRead(TokenService, identity, YES);
        if (!previous && !KeyAbsent(TokenService, identity))
          result = Reply(NO, @"Нет доступа к прежнему токену. Данные не изменены.");
        else if (!deleting && !token && !previous)
          result = Reply(NO, @"Укажите токен нового аккаунта.");
        else {
          NSMutableArray *accounts = [NSMutableArray arrayWithArray:original ?: [NSArray array]];
          for (NSDictionary *account in [[accounts copy] autorelease])
            if ([[account objectForKey:@"id"] isEqual:identity])
              [accounts removeObject:account];
          if (!deleting)
            [accounts addObject:[NSDictionary dictionaryWithObjectsAndKeys:identity, @"id", name,
                                                                           @"name", nil]];
          OSStatus status =
              deleting ? ALSystemKeychainDelete(TokenService, identity)
              : token  ? ALSystemKeychainWrite(TokenService, identity,
                                               [token dataUsingEncoding:NSUTF8StringEncoding])
                       : errSecSuccess;
          if (status)
            result = Reply(NO, @"Системная Связка ключей не изменена.");
          else {
            BOOL written = NO;
            if (!seteuid(user->pw_uid)) {
              written = [accounts writeToFile:path atomically:YES];
              if (written)
                chmod([path fileSystemRepresentation], 0600);
              seteuid(saved);
            }
            if (written)
              result = Reply(YES, deleting ? @"Аккаунт удалён." : @"Аккаунт сохранён.");
            else {
              OSStatus rollback = previous ? ALSystemKeychainWrite(TokenService, identity, previous)
                                           : ALSystemKeychainDelete(TokenService, identity);
              result = Reply(NO, rollback ? @"Не удалось сохранить настройки и восстановить токен. "
                                            @"Требуется повторная настройка аккаунта."
                                          : @"Настройки не сохранены; прежний токен восстановлен.");
            }
          }
        }
      }
    }
  } @catch (NSException *exception) {
    result = Reply(NO, @"Не удалось обработать настройки аккаунтов.");
  } @finally {
    seteuid(saved);
  }
  flock(fd, LOCK_UN);
  close(fd);
  return result;
}
int main(int argc, char **argv) {
  NSAutoreleasePool *pool = [NSAutoreleasePool new];
  SecKeychainSetUserInteractionAllowed(NO);
  signal(SIGPIPE, SIG_IGN);
  umask(077);
  alarm(30);
  NSDictionary *request = ReadRequest(stdin), *reply = nil;
  if (geteuid() != 0)
    reply = Reply(NO, @"Нужны права администратора.");
  else {
    // Root was obtained through Authorization Services; Keychain may additionally
    // require its normal administrator confirmation for reading or replacing items.
    SecKeychainSetUserInteractionAllowed(YES);
    alarm(300);
    struct passwd *user = InstallationUser();
    if (!request || !user)
      reply = Reply(NO, @"Установка не настроена.");
    else if ([[request objectForKey:@"action"] isEqual:@"seed"]) {
      // Cleaning historical ACL entries may require several OS confirmations.
      alarm(600);
      reply = Seed(request);
    }
    else if ([[request objectForKey:@"action"] isEqual:@"refresh-trust"])
      reply = RefreshTrust(request);
    else
      reply = ChangeAccount(request, user);
  }
  WriteReply(reply ?: Reply(NO, @"Операция не выполнена."), stdout);
  [pool drain];
  return 0;
}
