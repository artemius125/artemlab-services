#import <Foundation/Foundation.h>
#import <Security/Security.h>
BOOL DeskInitializeControl(void);
NSData *DeskControlKey(void);
BOOL DeskVerifyControl(NSData *payload,NSData *mac);
NSDictionary *DeskSendControl(NSDictionary *request);
NSData *DeskSignProfile(NSDictionary *profile);
BOOL DeskProfileTrusted(NSDictionary *profile);

NSDictionary *DeskSendControlWait(NSDictionary *request);
OSStatus DeskStoreTunnelToken(NSString *account,NSString *token);

BOOL DeskEnsureControl(void);

NSDictionary*DeskRemoveRemotePublication(NSDictionary*profile);

NSDictionary *DeskChangeTunnelAccount(NSDictionary *request, NSString *token);
NSDictionary *DeskMigrateSystemCredentials(void);
