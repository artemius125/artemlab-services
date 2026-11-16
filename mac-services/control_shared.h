#import <Cocoa/Cocoa.h>
BOOL DeskInitializeControl(void);
NSData *DeskControlKey(void);
BOOL DeskVerifyControl(NSData *payload,NSData *mac);
NSDictionary *DeskSendControl(NSDictionary *request);
NSData *DeskSignProfile(NSDictionary *profile);
BOOL DeskProfileTrusted(NSDictionary *profile);
