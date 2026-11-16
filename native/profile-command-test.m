// Standalone metadata-policy tests. All credentials are synthetic in-memory stubs.
#import <Cocoa/Cocoa.h>
#import "../mac-services/control_shared.h"
#import "../mac-services/publication_model.h"
#include <sys/stat.h>
static NSString*TestSupport=nil;
static NSString*SupportPath(){return TestSupport;}
static NSDictionary*ServiceJob(NSString*label){return[label hasPrefix:@"home.artemlab.user."]?[NSDictionary dictionaryWithObjectsAndKeys:label,@"Label",NSUserName(),@"UserName",[NSDictionary dictionaryWithObject:[NSNumber numberWithInt:19092]forKey:@"ARTEMLAB_SERVICE_PORT"],@"EnvironmentVariables",nil]:nil;}
static BOOL FailSignature=NO,RejectTrust=NO;
BOOL DeskProfileTrusted(NSDictionary*p){return !RejectTrust;}
static NSString*CredentialAccount(NSDictionary*p){return[p objectForKey:@"credentialID"]?:[p objectForKey:@"id"];}
static NSString*GetToken(NSString*account){return @"SYNTHETIC-ONLY-NOT-A-REAL-TOKEN";}
static void DeleteToken(NSString*account){}
NSData*DeskSignProfile(NSDictionary*p){return FailSignature?nil:[@"SYNTHETIC-HMAC"dataUsingEncoding:NSUTF8StringEncoding];}
@interface App:NSObject{NSMutableArray*profiles;NSMutableDictionary*tasks;NSTableView*table;NSUInteger writes;}
-(void)stopID:(NSString*)identity;-(void)persist;-(NSArray*)snapshot;-(NSUInteger)writes;-(void)markRunning:(NSString*)identity;
-(NSDictionary*)deletePublication:(NSDictionary*)r;-(NSDictionary*)accountRequest:(NSDictionary*)r;-(NSDictionary*)publicationPolicy:(NSDictionary*)r;-(NSDictionary*)updateProfile:(NSDictionary*)request;-(NSDictionary*)deleteProfileRequest:(NSDictionary*)request;
@end
@implementation App
-(id)init{if((self=[super init])){profiles=[NSMutableArray new];tasks=[NSMutableDictionary new];}return self;}
-(void)stopID:(NSString*)identity{[tasks removeObjectForKey:identity];}
-(void)persist{writes++;}
-(NSArray*)snapshot{return profiles;}
-(NSUInteger)writes{return writes;}
-(void)markRunning:(NSString*)identity{[tasks setObject:[NSNull null]forKey:identity];}
#include "profile_commands.inc"
@end
#define CHECK(...) do{if(!(__VA_ARGS__)){fprintf(stderr,"FAIL line %d\n",__LINE__);return 1;}}while(0)
int main(){NSAutoreleasePool*pool=[NSAutoreleasePool new];TestSupport=[[NSTemporaryDirectory()stringByAppendingPathComponent:[[NSProcessInfo processInfo]globallyUniqueString]]copy];[[NSFileManager defaultManager]createDirectoryAtPath:TestSupport withIntermediateDirectories:YES attributes:nil error:NULL];App*a=[App new];NSString*identity=@"12345678-1234-4234-8234-123456789abc";NSMutableDictionary*fields=[NSMutableDictionary dictionaryWithObjectsAndKeys:@"home.artemlab.user.test",@"serviceLabel",@"Test",@"name",[NSNumber numberWithInt:19092],@"port",@"owner@example.test",@"users",@"form",@"auth",[NSNumber numberWithBool:NO],@"public",[NSNumber numberWithBool:NO],@"autoResume",[NSNumber numberWithBool:YES],@"continuous",[NSNumber numberWithInt:30],@"minutes",nil];NSMutableDictionary*r=[NSMutableDictionary dictionaryWithObjectsAndKeys:identity,@"id",fields,@"fields",nil];
 CHECK(![[[a updateProfile:[NSDictionary dictionaryWithObjectsAndKeys:@"../bad",@"id",fields,@"fields",nil]]objectForKey:@"ok"]boolValue]);CHECK([a writes]==0);
 CHECK(![[[a updateProfile:[NSDictionary dictionaryWithObjectsAndKeys:identity,@"id",@"not-a-dictionary",@"fields",nil]]objectForKey:@"ok"]boolValue]);
 FailSignature=YES;CHECK(![[[a updateProfile:r]objectForKey:@"ok"]boolValue]);CHECK([[a snapshot]count]==0);FailSignature=NO;
 CHECK([[[a updateProfile:r]objectForKey:@"ok"]boolValue]);CHECK([[a snapshot]count]==1);CHECK(![[[[a snapshot]objectAtIndex:0]objectForKey:@"autoResume"]boolValue]);
 RejectTrust=YES;NSUInteger beforeTrust=[a writes];CHECK(![[[a updateProfile:r]objectForKey:@"ok"]boolValue]);CHECK([a writes]==beforeTrust);RejectTrust=NO;
 [fields setObject:@"Changed"forKey:@"name"];FailSignature=YES;CHECK(![[[a updateProfile:r]objectForKey:@"ok"]boolValue]);CHECK([[[[a snapshot]objectAtIndex:0]objectForKey:@"name"]isEqual:@"Test"]);FailSignature=NO;
 for(int n=0;n<6;n++){NSString*pid=[NSString stringWithFormat:@"12345678-1234-4234-8234-%012d",n];NSMutableDictionary*f=[[fields mutableCopy]autorelease];[f setObject:[NSString stringWithFormat:@"home.artemlab.user.service%d",n]forKey:@"serviceLabel"];CHECK([[[a updateProfile:[NSDictionary dictionaryWithObjectsAndKeys:pid,@"id",f,@"fields",nil]]objectForKey:@"ok"]boolValue]);}CHECK([[a snapshot]count]==7);NSMutableDictionary*duplicate=[[fields mutableCopy]autorelease];[duplicate setObject:@"home.artemlab.user.service0"forKey:@"serviceLabel"];CHECK(![[[a updateProfile:[NSDictionary dictionaryWithObjectsAndKeys:@"87654321-1234-4234-8234-123456789abc",@"id",duplicate,@"fields",nil]]objectForKey:@"ok"]boolValue]);
 [a markRunning:identity];CHECK(![[[a updateProfile:r]objectForKey:@"ok"]boolValue]);CHECK(![[[a deleteProfileRequest:r]objectForKey:@"ok"]boolValue]);
 NSMutableDictionary*pinned=[NSMutableDictionary dictionaryWithObjectsAndKeys:@"22222222-2222-4222-8222-222222222222",@"id",@"personal-apps",@"adapter",[NSNumber numberWithBool:YES],@"autoResume",[NSArray array],@"disabledRoutes",nil];[(NSMutableArray*)[a snapshot]addObject:pinned];NSArray*pubs=ALPublications([NSArray arrayWithObject:pinned]);CHECK([pubs count]==2);CHECK(![[[pubs objectAtIndex:0]objectForKey:@"publicationID"]isEqual:[[pubs objectAtIndex:1]objectForKey:@"publicationID"]]);NSDictionary*policy=[NSDictionary dictionaryWithObjectsAndKeys:@"22222222-2222-4222-8222-222222222222",@"id",[NSDictionary dictionaryWithObjectsAndKeys:@"1a084e3a-3220-4e57-a617-08bc793a3cfd",@"route",[NSNumber numberWithBool:NO],@"automatic",nil],@"fields",nil];CHECK([[[a publicationPolicy:policy]objectForKey:@"ok"]boolValue]);NSDictionary*after=[[a snapshot]lastObject];CHECK(![[[after objectForKey:@"routeAutomatic"]objectForKey:@"1a084e3a-3220-4e57-a617-08bc793a3cfd"]boolValue]);CHECK([[[after objectForKey:@"routeAutomatic"]objectForKey:@"c3a3beee-1c80-4907-a729-72ff858d54da"]boolValue]);FailSignature=YES;CHECK(![[[a publicationPolicy:policy]objectForKey:@"ok"]boolValue]);FailSignature=NO;
 NSString*accountID=@"33333333-3333-4333-8333-333333333333";NSDictionary*account=[NSDictionary dictionaryWithObjectsAndKeys:accountID,@"id",@"update-account",@"action",[NSDictionary dictionaryWithObject:@"Synthetic account"forKey:@"name"],@"fields",nil];CHECK([[[a accountRequest:account]objectForKey:@"ok"]boolValue]);NSMutableDictionary*linked=[NSMutableDictionary dictionaryWithObjectsAndKeys:accountID,@"credentialID",@"44444444-4444-4444-8444-444444444444",@"id",nil];[(NSMutableArray*)[a snapshot]addObject:linked];NSDictionary*removeAccount=[NSDictionary dictionaryWithObjectsAndKeys:accountID,@"id",@"delete-account",@"action",nil];CHECK(![[[a accountRequest:removeAccount]objectForKey:@"ok"]boolValue]);[(NSMutableArray*)[a snapshot]removeObject:linked];CHECK([[[a accountRequest:removeAccount]objectForKey:@"ok"]boolValue]);[[NSFileManager defaultManager]removeItemAtPath:TestSupport error:NULL];
 puts("PROFILE_POLICY_TESTS_OK: invalid IDs/types, atomic signatures, metadata-only save, running-profile guards");[a release];[pool drain];return 0;}
