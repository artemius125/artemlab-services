#import <Foundation/Foundation.h>
#import <Security/Security.h>

BOOL ALSystemTunnelMode(void);
NSData *ALKeychainRead(const char *service, NSString *account, BOOL system);
OSStatus ALSystemKeychainWrite(const char *service, NSString *account, NSData *data);
OSStatus ALSystemKeychainDelete(const char *service, NSString *account);

OSStatus ALSystemKeychainRefreshAccess(const char *service, NSString *account);
