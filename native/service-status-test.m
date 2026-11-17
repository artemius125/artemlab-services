#define main StatusMain
#include "../mac-services/service-status.m"
#undef main
int main(void) {
  if(geteuid())return 77;
  NSAutoreleasePool *pool=[NSAutoreleasePool new];char temp[]="/tmp/artemlab-status-XXXXXX";
  char *dir=mkdtemp(temp);if(!dir)return 2;
  NSString *base=[NSString stringWithUTF8String:dir],*path=[base stringByAppendingPathComponent:@"valid"],*link=[base stringByAppendingPathComponent:@"link"],*fifo=[base stringByAppendingPathComponent:@"fifo"];
  [[NSDictionary dictionaryWithObject:@"safe" forKey:@"value"]writeToFile:path atomically:YES];chmod([path fileSystemRepresentation],0600);
  BOOL good=RootPlist(path,131072)!=nil;
  symlink([path fileSystemRepresentation],[link fileSystemRepresentation]);good &= RootPlist(link,131072)==nil;
  mkfifo([fifo fileSystemRepresentation],0600);good &= RootPlist(fifo,131072)==nil;
  chmod([path fileSystemRepresentation],0666);good &= RootPlist(path,131072)==nil;
  chmod([path fileSystemRepresentation],0600);good &= RootPlist(path,1)==nil;
  NSDictionary *metric=Metrics(getpid());good &= [[metric objectForKey:@"pid"]intValue]==getpid() && [[metric objectForKey:@"started"]doubleValue]>0 && [[metric objectForKey:@"rss_kib"]intValue]>0;
  good &= Metrics(99999999)==nil;
  good &= ExitCode(7<<8)==7 && ExitCode(SIGTERM)==-SIGTERM && ExitCode(0)==0;
  [[NSFileManager defaultManager]removeItemAtPath:base error:NULL];
  puts(good?"SERVICE_STATUS_SECURITY_OK":"SERVICE_STATUS_SECURITY_FAIL");[pool drain];return good?0:1;
}
