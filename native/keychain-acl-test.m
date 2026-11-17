// Run as administrator in an Aqua security context on OS X 10.6.
// Uses only a new UUID synthetic item; never reads application credentials.
#import "../mac-services/machine_keychain.m"
#include <unistd.h>
static NSUInteger ReadRules(SecKeychainItemRef item) {
  SecAccessRef access = NULL; CFArrayRef rules = NULL; NSUInteger count = 0;
  if (SecKeychainItemCopyAccess(item, &access)) return NSUIntegerMax;
  if (SecAccessCopyACLList(access, &rules)) { CFRelease(access); return NSUIntegerMax; }
  for (id rule in (NSArray *)rules) if (DecryptACL((SecACLRef)rule)) count++;
  CFRelease(rules); CFRelease(access); return count;
}
int main(void) {
  if (geteuid()) return 77;
  NSAutoreleasePool *pool = [NSAutoreleasePool new];
  SecKeychainSetUserInteractionAllowed(YES);
  CFUUIDRef uuid = CFUUIDCreate(NULL);
  NSString *account = [(NSString *)CFUUIDCreateString(NULL, uuid) autorelease];
  CFRelease(uuid);
  const char *service = "home.artemlab.keychain-acl-test";
  NSData *data = [@"synthetic-not-a-real-token" dataUsingEncoding:NSUTF8StringEncoding];
  OSStatus status = ALSystemKeychainWrite(service, account, data);
  BOOL created = status == errSecSuccess;
  SecKeychainRef keychain = NULL; SecKeychainItemRef item = NULL;
  if (!status) status = SecKeychainOpen("/Library/Keychains/System.keychain", &keychain);
  if (!status) status = SecKeychainFindGenericPassword(keychain, strlen(service), service,
      [account lengthOfBytesUsingEncoding:NSUTF8StringEncoding], [account UTF8String], NULL, NULL, &item);
  SecAccessRef legacy = NULL;
  if (!status) status = Access(&legacy);
  if (!status) status = SecKeychainItemSetAccess(item, legacy); // Reproduce the old updater.
  if (legacy) CFRelease(legacy);
  NSUInteger before = item ? ReadRules(item) : 0;
  if (!status) status = ALSystemKeychainWrite(service, account, data);
  NSUInteger after = item ? ReadRules(item) : 0;
  if (!status) status = ALSystemKeychainWrite(service, account, data);
  NSUInteger repeated = item ? ReadRules(item) : 0;
  if (item) CFRelease(item); if (keychain) CFRelease(keychain);
  OSStatus cleanup = created ? ALSystemKeychainDelete(service, account) : 0;
  printf("ACL_TEST before=%lu after=%lu repeated=%lu status=%d cleanup=%d\n",
      (unsigned long)before, (unsigned long)after, (unsigned long)repeated, (int)status, (int)cleanup);
  BOOL passed = !status && !cleanup && before > 1 && after == 1 && repeated == 1;
  [pool drain]; return passed ? 0 : 1;
}
