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
      status = SecKeychainItemSetAccess(item, access);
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
