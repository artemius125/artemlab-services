// Standalone metadata-policy tests. All credentials are synthetic in-memory stubs.
#import <Cocoa/Cocoa.h>
#import "../mac-services/control_shared.h"
static BOOL FailSignature=NO;
static NSString*CredentialAccount(NSDictionary*p){return[p objectForKey:@"credentialID"]?:[p objectForKey:@"id"];}
static NSString*GetToken(NSString*account){return @"SYNTHETIC-ONLY-NOT-A-REAL-TOKEN";}
static void DeleteToken(NSString*account){}
NSData*DeskSignProfile(NSDictionary*p){return FailSignature?nil:[@"SYNTHETIC-HMAC"dataUsingEncoding:NSUTF8StringEncoding];}
@interface App:NSObject{NSMutableArray*profiles;NSMutableDictionary*tasks;NSTableView*table;NSUInteger writes;}
-(void)persist;-(NSArray*)snapshot;-(NSUInteger)writes;-(void)markRunning:(NSString*)identity;
-(NSDictionary*)updateProfile:(NSDictionary*)request;-(NSDictionary*)deleteProfileRequest:(NSDictionary*)request;
@end
@implementation App
-(id)init{if((self=[super init])){profiles=[NSMutableArray new];tasks=[NSMutableDictionary new];}return self;}
-(void)persist{writes++;}
-(NSArray*)snapshot{return profiles;}
-(NSUInteger)writes{return writes;}
-(void)markRunning:(NSString*)identity{[tasks setObject:[NSNull null]forKey:identity];}
#include "profile_commands.inc"
@end
#define CHECK(...) do{if(!(__VA_ARGS__)){fprintf(stderr,"FAIL line %d\n",__LINE__);return 1;}}while(0)
int main(){NSAutoreleasePool*pool=[NSAutoreleasePool new];App*a=[App new];NSString*identity=@"12345678-1234-4234-8234-123456789abc";NSMutableDictionary*fields=[NSMutableDictionary dictionaryWithObjectsAndKeys:@"Test",@"name",[NSNumber numberWithInt:19092],@"port",@"owner@example.test",@"users",@"form",@"auth",[NSNumber numberWithBool:NO],@"public",[NSNumber numberWithBool:NO],@"autoResume",[NSNumber numberWithBool:YES],@"continuous",[NSNumber numberWithInt:30],@"minutes",nil];NSMutableDictionary*r=[NSMutableDictionary dictionaryWithObjectsAndKeys:identity,@"id",fields,@"fields",nil];
 CHECK(![[[a updateProfile:[NSDictionary dictionaryWithObjectsAndKeys:@"../bad",@"id",fields,@"fields",nil]]objectForKey:@"ok"]boolValue]);CHECK([a writes]==0);
 CHECK(![[[a updateProfile:[NSDictionary dictionaryWithObjectsAndKeys:identity,@"id",@"not-a-dictionary",@"fields",nil]]objectForKey:@"ok"]boolValue]);
 FailSignature=YES;CHECK(![[[a updateProfile:r]objectForKey:@"ok"]boolValue]);CHECK([[a snapshot]count]==0);FailSignature=NO;
 CHECK([[[a updateProfile:r]objectForKey:@"ok"]boolValue]);CHECK([[a snapshot]count]==1);CHECK(![[[[a snapshot]objectAtIndex:0]objectForKey:@"autoResume"]boolValue]);
 [fields setObject:@"Changed"forKey:@"name"];FailSignature=YES;CHECK(![[[a updateProfile:r]objectForKey:@"ok"]boolValue]);CHECK([[[[a snapshot]objectAtIndex:0]objectForKey:@"name"]isEqual:@"Test"]);FailSignature=NO;
 [a markRunning:identity];CHECK(![[[a updateProfile:r]objectForKey:@"ok"]boolValue]);CHECK(![[[a deleteProfileRequest:r]objectForKey:@"ok"]boolValue]);
 puts("PROFILE_POLICY_TESTS_OK: invalid IDs/types, atomic signatures, metadata-only save, running-profile guards");[a release];[pool drain];return 0;}
