#import "machine_keychain.h"
#include <string.h>

BOOL ALSystemTunnelMode(void) {
#ifdef ARTEMLAB_TUNNEL_DAEMON
  return YES;
#else
  return [[[NSDictionary
      dictionaryWithContentsOfFile:
          @"/Library/Application Support/ArtemLab/Installation.plist"]
      objectForKey:@"TunnelMode"] isEqual:@"System"];
#endif
}

NSData *ALKeychainRead(const char *service, NSString *account, BOOL system) {
  if (![account isKindOfClass:[NSString class]])
    return nil;
  SecKeychainRef keychain = NULL;
  if (system &&
      SecKeychainOpen("/Library/Keychains/System.keychain", &keychain))
    return nil;
  void *bytes = NULL;
  UInt32 size = 0;
  OSStatus status = SecKeychainFindGenericPassword(
      keychain, (UInt32)strlen(service), service,
      (UInt32)[account lengthOfBytesUsingEncoding:NSUTF8StringEncoding],
      [account UTF8String], &size, &bytes, NULL);
  NSData *result =
      status == errSecSuccess ? [NSData dataWithBytes:bytes length:size] : nil;
  if (bytes) {
    memset(bytes, 0, size);
    SecKeychainItemFreeContent(NULL, bytes);
  }
  if (keychain)
    CFRelease(keychain);
  return result;
}

static OSStatus Access(SecAccessRef *access) {
  CFMutableArrayRef apps =
      CFArrayCreateMutable(NULL, 0, &kCFTypeArrayCallBacks);
  OSStatus status = errSecSuccess;
  for (NSString *path in
       [NSArray arrayWithObjects:
                    @"/Applications/Сервисы ArtemLab.app",
                    @"/Applications/Сервисы "
                    @"ArtemLab.app/Contents/Helpers/ArtemLab Tunnel Agent.app",
                    @"/Applications/Сервисы "
                    @"ArtemLab.app/Contents/Helpers/TunnelCredentials",
                    nil]) {
    SecTrustedApplicationRef app = NULL;
    status = SecTrustedApplicationCreateFromPath(
        [path fileSystemRepresentation], &app);
    if (status)
      break;
    CFArrayAppendValue(apps, app);
    CFRelease(app);
  }
  if (!status)
    status = SecAccessCreate(CFSTR("Системные туннели ArtemLab"), apps, access);
  CFRelease(apps);
  return status;
}

// On 10.6, applying a newly created SecAccess to an existing item appends
// rules. Edit the item's own ACL handles so obsolete signatures are removed.
static BOOL DecryptACL(SecACLRef acl) {
  CSSM_ACL_AUTHORIZATION_TAG tags[32];
  uint32 count = 32;
  if (SecACLGetAuthorizations(acl, tags, &count)) return NO;
  for (uint32 i = 0; i < count; i++)
    if (tags[i] == CSSM_ACL_AUTHORIZATION_DECRYPT) return YES;
  return NO;
}
static OSStatus ReplaceReadAccess(SecKeychainItemRef item, SecAccessRef desired) {
  SecAccessRef current = NULL;
  CFArrayRef oldRules = NULL, newRules = NULL, apps = NULL;
  CFStringRef description = NULL;
  CSSM_ACL_KEYCHAIN_PROMPT_SELECTOR prompt;
  OSStatus status = SecKeychainItemCopyAccess(item, &current);
  if (!status) status = SecAccessCopyACLList(current, &oldRules);
  if (!status) status = SecAccessCopyACLList(desired, &newRules);
  BOOL found = NO, replaced = NO;
  if (!status) for (id entry in (NSArray *)newRules) {
    if (!DecryptACL((SecACLRef)entry)) continue;
    status = SecACLCopySimpleContents((SecACLRef)entry, &apps, &description, &prompt);
    found = status == errSecSuccess;
    break;
  }
  if (!status && !found) status = errSecAuthFailed;
  if (!status) for (id entry in (NSArray *)oldRules) {
    SecACLRef acl = (SecACLRef)entry;
    if (!DecryptACL(acl)) continue;
    status = replaced ? SecACLRemove(acl)
                      : SecACLSetSimpleContents(acl, apps, description, &prompt);
    if (status) break;
    replaced = YES;
  }
  if (!status && !replaced) status = errSecAuthFailed;
  if (!status) status = SecKeychainItemSetAccess(item, current);
  if (apps) CFRelease(apps);
  if (description) CFRelease(description);
  if (newRules) CFRelease(newRules);
  if (oldRules) CFRelease(oldRules);
  if (current) CFRelease(current);
  return status;
}

OSStatus ALSystemKeychainRefreshAccess(const char *service, NSString *account) {
  SecKeychainRef keychain = NULL; SecKeychainItemRef item = NULL; SecAccessRef access = NULL;
  OSStatus status = SecKeychainOpen("/Library/Keychains/System.keychain", &keychain);
  if (!status) status = SecKeychainFindGenericPassword(keychain, strlen(service), service,
      [account lengthOfBytesUsingEncoding:NSUTF8StringEncoding], [account UTF8String], NULL, NULL, &item);
  if (!status) status = Access(&access);
  if (!status) status = ReplaceReadAccess(item, access);
  if (access) CFRelease(access); if (item) CFRelease(item); if (keychain) CFRelease(keychain);
  return status;
}

OSStatus ALSystemKeychainWrite(const char *service, NSString *account,
                               NSData *data) {
  SecKeychainRef keychain = NULL;
  OSStatus status =
      SecKeychainOpen("/Library/Keychains/System.keychain", &keychain);
  if (status)
    return status;
  SecAccessRef access = NULL;
  status = Access(&access);
  SecKeychainItemRef item = NULL;
  if (!status) {
    OSStatus found = SecKeychainFindGenericPassword(
        keychain, (UInt32)strlen(service), service,
        (UInt32)[account lengthOfBytesUsingEncoding:NSUTF8StringEncoding],
        [account UTF8String], NULL, NULL, &item);
    if (found == errSecSuccess) {
      status = ReplaceReadAccess(item, access);
      if (!status)
        status = SecKeychainItemModifyAttributesAndData(
            item, NULL, (UInt32)[data length], [data bytes]);
    } else if (found == errSecItemNotFound) {
      SecKeychainAttribute attrs[2] = {
          {kSecServiceItemAttr, (UInt32)strlen(service), (void *)service},
          {kSecAccountItemAttr,
           (UInt32)[account lengthOfBytesUsingEncoding:NSUTF8StringEncoding],
           (void *)[account UTF8String]}};
      SecKeychainAttributeList list = {2, attrs};
      status = SecKeychainItemCreateFromContent(
          kSecGenericPasswordItemClass, &list, (UInt32)[data length],
          [data bytes], keychain, access, NULL);
    } else
      status = found;
  }
  if (item)
    CFRelease(item);
  if (access)
    CFRelease(access);
  CFRelease(keychain);
  return status;
}

OSStatus ALSystemKeychainDelete(const char *service, NSString *account) {
  SecKeychainRef keychain = NULL;
  OSStatus status =
      SecKeychainOpen("/Library/Keychains/System.keychain", &keychain);
  if (status)
    return status;
  SecKeychainItemRef item = NULL;
  status = SecKeychainFindGenericPassword(
      keychain, (UInt32)strlen(service), service,
      (UInt32)[account lengthOfBytesUsingEncoding:NSUTF8StringEncoding],
      [account UTF8String], NULL, NULL, &item);
  if (!status)
    status = SecKeychainItemDelete(item);
  if (status == errSecItemNotFound)
    status = errSecSuccess;
  if (item)
    CFRelease(item);
  CFRelease(keychain);
  return status;
}
