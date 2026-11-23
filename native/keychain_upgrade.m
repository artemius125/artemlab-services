#import "../mac-services/control_shared.h"
#import <Foundation/Foundation.h>
#import <Security/Security.h>
#include <pwd.h>
#include <limits.h>
#include <sys/stat.h>
#include <unistd.h>

static BOOL IsDecryptACL(SecACLRef acl) {
  CSSM_ACL_AUTHORIZATION_TAG tags[32];
  uint32 count = 32;
  if (SecACLGetAuthorizations(acl, tags, &count)) return NO;
  for (uint32 i = 0; i < count; i++)
    if (tags[i] == CSSM_ACL_AUTHORIZATION_DECRYPT) return YES;
  return NO;
}

static OSStatus ExtendAccess(SecKeychainItemRef item, NSArray *additional,
                             SecAccessRef *previous) {
  SecAccessRef updated = NULL;
  CFArrayRef entries = NULL;
  OSStatus status = SecKeychainItemCopyAccess(item, previous);
  if (!status) status = SecKeychainItemCopyAccess(item, &updated);
  if (!status) status = SecAccessCopyACLList(updated, &entries);
  NSUInteger changed = 0;
  if (!status) for (id entry in (NSArray *)entries) {
    SecACLRef acl = (SecACLRef)entry;
    if (!IsDecryptACL(acl)) continue;
    CFArrayRef trusted = NULL;
    CFStringRef description = NULL;
    CSSM_ACL_KEYCHAIN_PROMPT_SELECTOR prompt;
    status = SecACLCopySimpleContents(acl, &trusted, &description, &prompt);
    // An unrestricted item is never migrated silently.
    if (!status && (!trusted || !CFArrayGetCount(trusted))) status = errSecAuthFailed;
    if (!status) {
      NSMutableArray *merged = [NSMutableArray arrayWithArray:(NSArray *)trusted];
      for (id app in additional) {
        CFDataRef target = NULL;
        status = SecTrustedApplicationCopyData((SecTrustedApplicationRef)app, &target);
        BOOL exists = NO;
        if (!status) for (id old in merged) {
          CFDataRef stored = NULL;
          OSStatus found = SecTrustedApplicationCopyData((SecTrustedApplicationRef)old, &stored);
          if (!found && CFEqual(stored, target)) exists = YES;
          if (stored) CFRelease(stored);
          if (exists) break;
        }
        if (target) CFRelease(target);
        if (status) break;
        if (!exists) [merged addObject:app];
      }
      if (!status && [merged count] != [(NSArray *)trusted count]) {
        status = SecACLSetSimpleContents(acl, (CFArrayRef)merged, description, &prompt);
        if (!status) changed++;
      }
    }
    if (trusted) CFRelease(trusted);
    if (description) CFRelease(description);
    if (status) break;
  }
  if (!status && changed) status = SecKeychainItemSetAccess(item, updated);
  if (entries) CFRelease(entries);
  if (updated) CFRelease(updated);
  return status;
}

static struct passwd *Owner(void) {
  NSString *path = @"/Library/Application Support/ArtemLab/Installation.plist";
  struct stat st;
  if (lstat([path fileSystemRepresentation], &st) || !S_ISREG(st.st_mode) ||
      st.st_uid || st.st_mode & 022) return NULL;
  id name = [[NSDictionary dictionaryWithContentsOfFile:path] objectForKey:@"UserName"];
  struct passwd *owner = [name isKindOfClass:[NSString class]] ? getpwnam([name UTF8String]) : NULL;
  return owner && owner->pw_uid >= 500 ? owner : NULL;
}

static NSArray *Accounts(struct passwd *owner) {
  NSString *root = [[NSString stringWithUTF8String:owner->pw_dir]
      stringByAppendingPathComponent:@"Library/Application Support/CloudPub Desk"];
  if (seteuid(owner->pw_uid)) return nil;
  NSArray *profiles = [NSArray arrayWithContentsOfFile:[root stringByAppendingPathComponent:@"Profiles.plist"]];
  NSArray *accounts = [NSArray arrayWithContentsOfFile:[root stringByAppendingPathComponent:@"Accounts.plist"]];
  if (seteuid(0)) _exit(77);
  if (!profiles || [profiles count] > 32 || [accounts count] > 32) return nil;
  NSMutableSet *names = [NSMutableSet set];
  NSPredicate *valid = [NSPredicate predicateWithFormat:@"SELF MATCHES %@",
      @"[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}"];
  for (id row in accounts) {
    if (![row isKindOfClass:[NSDictionary class]]) return nil;
    id name = [row objectForKey:@"id"];
    if (![name isKindOfClass:[NSString class]] || ![valid evaluateWithObject:name]) return nil;
    [names addObject:name];
  }
  for (id row in profiles) {
    if (![row isKindOfClass:[NSDictionary class]]) return nil;
    if (![[row objectForKey:@"hasToken"] boolValue]) continue;
    id name = [row objectForKey:@"credentialID"] ?: [row objectForKey:@"id"];
    if (![name isKindOfClass:[NSString class]] || ![valid evaluateWithObject:name]) return nil;
    [names addObject:name];
  }
  return [[names allObjects] sortedArrayUsingSelector:@selector(compare:)];
}

static OSStatus Change(NSArray *additional, id migrator, NSArray *accounts) {
  SecKeychainRef keychain = NULL;
  OSStatus status = SecKeychainOpen("/Library/Keychains/System.keychain", &keychain);
  NSMutableArray *items = [NSMutableArray array], *original = [NSMutableArray array];
  NSArray *names = [accounts arrayByAddingObject:@"control-key"];
  for (NSString *account in names) {
    if (status) break;
    const char *service = [account isEqual:@"control-key"] ? "ru.artemlab.ServiceDesk.Control.v3" :
                                                           "ru.artemlab.CloudPubDesk.token";
    SecKeychainItemRef item = NULL;
    SecAccessRef previous = NULL;
    status = SecKeychainFindGenericPassword(keychain, (UInt32)strlen(service), service,
        (UInt32)[account lengthOfBytesUsingEncoding:NSUTF8StringEncoding], [account UTF8String],
        NULL, NULL, &item);
    NSArray *allowed = [account isEqual:@"control-key"]
        ? [additional arrayByAddingObject:migrator] : additional;
    if (!status) status = ExtendAccess(item, allowed, &previous);
    if (!status) {
      [items addObject:(id)item];
      [original addObject:(id)previous];
    }
    if (previous) CFRelease(previous);
    if (item) CFRelease(item);
  }
  if (status) {
    for (NSInteger index = (NSInteger)[items count] - 1; index >= 0; index--)
      if (SecKeychainItemSetAccess((SecKeychainItemRef)[items objectAtIndex:index],
                                   (SecAccessRef)[original objectAtIndex:index]))
        fputs("Could not restore one original ACL\n", stderr);
  }
  if (keychain) CFRelease(keychain);
  return status;
}

static BOOL MigrateProfiles(struct passwd *owner) {
  if (!DeskControlKey()) return NO;
  NSString *path = [[NSString stringWithUTF8String:owner->pw_dir]
      stringByAppendingPathComponent:@"Library/Application Support/CloudPub Desk/Profiles.plist"];
  if (seteuid(owner->pw_uid)) return NO;
  NSArray *input = [NSArray arrayWithContentsOfFile:path];
  if (seteuid(0)) _exit(77);
  if (!input || [input count] > 32) return NO;
  NSMutableArray *output = [NSMutableArray arrayWithCapacity:[input count]];
  NSUInteger changed = 0;
  for (id row in input) {
    if (![row isKindOfClass:[NSDictionary class]]) return NO;
    BOOL usesKey = [row objectForKey:@"securitySignature"] ||
                   [[row objectForKey:@"hasToken"] boolValue] ||
                   [[row objectForKey:@"autoResume"] boolValue];
    if (!usesKey || [row objectForKey:@"signatureVersion"]) {
      if (usesKey && !DeskProfileTrusted(row)) return NO;
      [output addObject:row];
      continue;
    }
    if (!DeskProfileTrusted(row)) return NO;
    NSMutableDictionary *copy = [[row mutableCopy] autorelease];
    if (![copy objectForKey:@"continuous"])
      [copy setObject:[NSNumber numberWithBool:NO] forKey:@"continuous"];
    if (![copy objectForKey:@"minutes"])
      [copy setObject:[NSNumber numberWithInt:5] forKey:@"minutes"];
    NSData *signature = DeskSignProfile(copy);
    if (!signature) return NO;
    [copy setObject:signature forKey:@"securitySignature"];
    [copy setObject:[NSNumber numberWithInt:2] forKey:@"signatureVersion"];
    [output addObject:copy];
    changed++;
  }
  if (changed) {
    if (seteuid(owner->pw_uid)) return NO;
    BOOL saved = [output writeToFile:path atomically:YES];
    if (seteuid(0)) _exit(77);
    if (!saved) return NO;
  }
  printf("SYSTEM_PROFILES_VERSIONED %lu\n", (unsigned long)changed);
  return YES;
}

int main(int argc, const char *argv[]) {
  if (geteuid() || (argc != 2 && argc != 3)) return 77;
  BOOL interactive = argc == 3 && !strcmp(argv[2], "--interactive");
  if (argc == 3 && !interactive) return 64;
  NSAutoreleasePool *pool = [NSAutoreleasePool new];
  NSString *option = [NSString stringWithUTF8String:argv[1]];
  struct passwd *owner = Owner();
  if (!owner) return 78;
  SecKeychainSetUserInteractionAllowed(interactive);
  umask(077);
  if ([option isEqual:@"profiles"] && !interactive) {
    BOOL ok = MigrateProfiles(owner);
    if (!ok) fputs("Could not sign legacy profile settings\n", stderr);
    [pool drain];
    return ok ? 0 : 78;
  }
  if (![option isEqual:@"staged"]) return 64;
  char resolved[PATH_MAX];
  if (!realpath(argv[0], resolved)) return 78;
  NSString *script = [NSString stringWithUTF8String:resolved];
  NSString *bundle = [[[script stringByDeletingLastPathComponent]
      stringByDeletingLastPathComponent] stringByDeletingLastPathComponent];
  NSString *staging = [bundle stringByDeletingLastPathComponent];
  struct stat stagingInfo;
  if (![[bundle lastPathComponent] isEqual:@"Сервисы ArtemLab.app"] ||
      ![[staging lastPathComponent] hasPrefix:@".artemlab-update-"] ||
      ![[staging stringByDeletingLastPathComponent] isEqual:@"/Applications"] ||
      lstat([staging fileSystemRepresentation], &stagingInfo) ||
      !S_ISDIR(stagingInfo.st_mode) || stagingInfo.st_uid || stagingInfo.st_mode & 022)
    return 78;
  NSMutableArray *allowed = [NSMutableArray array];
  NSArray *paths = [NSArray arrayWithObjects:bundle,
      [bundle stringByAppendingPathComponent:@"Contents/Helpers/ArtemLab Tunnel Agent.app"],
      [bundle stringByAppendingPathComponent:@"Contents/Helpers/TunnelCredentials"],
      [bundle stringByAppendingPathComponent:@"Contents/Helpers/KeychainUpgrade"], nil];
  for (NSString *path in paths) {
    struct stat st;
    if (lstat([path fileSystemRepresentation], &st) || st.st_uid || st.st_mode & 022 ||
        !(S_ISREG(st.st_mode) || S_ISDIR(st.st_mode))) return 78;
    SecTrustedApplicationRef reference = NULL;
    OSStatus status = SecTrustedApplicationCreateFromPath([path fileSystemRepresentation], &reference);
    if (status || !reference) {
      fprintf(stderr, "Cannot identify verified update (%d)\n", (int)status);
      return 78;
    }
    [allowed addObject:(id)reference];
    CFRelease(reference);
  }
  NSArray *accounts = Accounts(owner);
  if (!accounts) return 78;
  id migrator = [[allowed lastObject] retain];
  [allowed removeLastObject];
  OSStatus status = Change(allowed, migrator, accounts);
  [migrator release];
  if (status) fprintf(stderr, "Could not extend System Keychain ACL (%d)\n", (int)status);
  else puts("SYSTEM_KEYCHAIN_UPGRADE_ACL_READY");
  [pool drain];
  return status ? 78 : 0;
}
