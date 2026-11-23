#import "metrics_client.h"
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/stat.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <errno.h>
static BOOL Transfer(int fd,void *bytes,size_t size,BOOL sending) {
  while(size) {
    ssize_t n=sending?send(fd,bytes,size,0):recv(fd,bytes,size,0);
    if(n<0 && errno==EINTR)continue;
    if(n<=0)return NO;bytes=(char *)bytes+n;size-=n;
  }
  return YES;
}
static NSDictionary *Request(NSString *socketName,NSString *action,NSString *label,NSDictionary *params) {
  NSString *path=[[NSHomeDirectory()stringByAppendingPathComponent:@"Library/Application Support/CloudPub Desk"] stringByAppendingPathComponent:socketName];
  struct stat st; struct sockaddr_un address;memset(&address,0,sizeof(address));
  const char *name=[path fileSystemRepresentation];
  if(strlen(name)>=sizeof(address.sun_path)||lstat(name,&st)||!S_ISSOCK(st.st_mode)||st.st_uid!=getuid()||(st.st_mode&077))return nil;
  int fd=socket(AF_UNIX,SOCK_STREAM,0);if(fd<0)return nil;
  int yes=1;setsockopt(fd,SOL_SOCKET,SO_NOSIGPIPE,&yes,sizeof(yes));
  struct timeval timeout={action ? 10 : 0,action ? 0 : 300000};setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof(timeout));setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof(timeout));
  address.sun_family=AF_UNIX;strcpy(address.sun_path,name);
  uid_t uid;gid_t gid;NSDictionary *result=nil;
  if(!connect(fd,(struct sockaddr *)&address,sizeof(address))&&!getpeereid(fd,&uid,&gid)&&uid==getuid()) {
    NSString *error=nil;NSPropertyListFormat format;
    NSData *data=action ? [NSPropertyListSerialization dataFromPropertyList:[NSDictionary dictionaryWithObjectsAndKeys:action,@"action",label?:@"",@"label",params?:[NSDictionary dictionary],@"params",nil]format:NSPropertyListBinaryFormat_v1_0 errorDescription:&error] : nil;
    [error release];error=nil;
    uint32_t length=htonl([data length]);
    if((!action || (data && [data length]<=32768 && Transfer(fd,&length,4,YES)&&Transfer(fd,(void *)[data bytes],[data length],YES)))&&Transfer(fd,&length,4,NO)) {
      length=ntohl(length);
      if(length>0 && length<=2000000) {
        NSMutableData *reply=[NSMutableData dataWithLength:length];
        if(Transfer(fd,[reply mutableBytes],length,NO)) {
          id value=[NSPropertyListSerialization propertyListFromData:reply mutabilityOption:NSPropertyListImmutable format:&format errorDescription:&error];
          if([value isKindOfClass:[NSDictionary class]])result=value;
        }
      }
    }
    [error release];
  }
  close(fd);return result;
}

NSDictionary *ALMetricsRequest(NSString *action,NSString *label,NSDictionary *params) {
  return Request(@"Metrics.sock",action,label,params);
}
NSDictionary *ALEngineStatus(void) {
  return Request(@"Engine.sock",nil,nil,nil);
}
NSDictionary *ALWorkerStatus(NSNumber *pid) {
  if ([pid intValue] <= 0) return nil;
  return Request([NSString stringWithFormat:@"W%@.sock",pid],nil,nil,nil);
}
