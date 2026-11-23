// Fixed read-only system snapshot. No interpreter, shell, user-supplied paths,
// mutation commands or credentials. Invoked by the existing exact sudo rule.
#import <Foundation/Foundation.h>
#include <launch.h>
#include <mach/mach.h>
#include <servers/bootstrap.h>
#include <libproc.h>
#include <pwd.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static NSDictionary *RootPlist(NSString *path, size_t limit) {
  int fd = open([path fileSystemRepresentation], O_RDONLY|O_NOFOLLOW|O_NONBLOCK);
  struct stat st;
  if (fd < 0) return nil;
  if (fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_uid || (st.st_mode&022) || st.st_size<0 || (size_t)st.st_size>limit) { close(fd); return nil; }
  NSMutableData *data = [NSMutableData dataWithLength:st.st_size];
  ssize_t n = read(fd,[data mutableBytes],[data length]); close(fd);
  if (n != st.st_size) return nil;
  NSString *error = nil; NSPropertyListFormat format;
  id value = [NSPropertyListSerialization propertyListFromData:data mutabilityOption:NSPropertyListImmutable format:&format errorDescription:&error];
  [error release]; return [value isKindOfClass:[NSDictionary class]] ? value : nil;
}
static NSDictionary *Metrics(pid_t pid) {
  struct proc_taskinfo t; struct proc_bsdinfo b;
  if (pid<=0 || proc_pidinfo(pid,PROC_PIDTBSDINFO,0,&b,sizeof(b))!=sizeof(b) ||
      proc_pidinfo(pid,PROC_PIDTASKINFO,0,&t,sizeof(t))!=sizeof(t)) return nil;
  double started=b.pbi_start_tvsec+b.pbi_start_tvusec/1e6;
  long elapsed=MAX(0,[[NSDate date]timeIntervalSince1970]-started);
  NSString *uptime=[NSString stringWithFormat:@"%ld:%02ld:%02ld",elapsed/3600,(elapsed/60)%60,elapsed%60];
  return [NSDictionary dictionaryWithObjectsAndKeys:
      [NSNumber numberWithInt:pid],@"pid",[NSNumber numberWithInt:b.pbi_ppid],@"ppid",
      [NSNumber numberWithUnsignedLongLong:t.pti_resident_size/1024],@"rss_kib",
      [NSNumber numberWithUnsignedLongLong:t.pti_total_user+t.pti_total_system],@"cpu_ns",
      [NSNumber numberWithDouble:started],@"started",@"0",@"cpu",uptime,@"uptime",nil];
}
static long long JobInteger(launch_data_t job,const char *key) {
  launch_data_t v=job?launch_data_dict_lookup(job,key):NULL;
  return v && launch_data_get_type(v)==LAUNCH_DATA_INTEGER ? launch_data_get_integer(v) : 0;
}
static int ExitCode(int status) {
  return WIFEXITED(status)?WEXITSTATUS(status):WIFSIGNALED(status)?-WTERMSIG(status):status;
}
int main(int argc,char **argv) {
  if (argc!=1 || geteuid()!=0) return 77;
  NSAutoreleasePool *pool=[NSAutoreleasePool new]; alarm(10);
  // Match launchctl's system context, even when called from an Aqua session.
  unsetenv("LAUNCHD_SOCKET");setenv("__USE_SYSTEM_LAUNCHD","1",1);
  NSDictionary *settings=RootPlist(@"/Library/Application Support/ArtemLab/Installation.plist",16384);
  NSString *name=[settings objectForKey:@"UserName"];
  struct passwd *user=[name isKindOfClass:[NSString class]]?getpwnam([name UTF8String]):NULL;
  if (!user || user->pw_uid<500) return 78;
  NSString *home=[NSString stringWithUTF8String:user->pw_dir];
  mach_port_t current=bootstrap_port;
  for(int depth=0;depth<32;depth++) {
    mach_port_t parent=MACH_PORT_NULL;
    if(bootstrap_parent(current,&parent)!=KERN_SUCCESS)return 69;
    if(parent==current){mach_port_deallocate(mach_task_self(),parent);break;}
    if(current!=bootstrap_port)mach_port_deallocate(mach_task_self(),current);
    current=parent;
    if(depth==31)return 69;
  }
  if(task_set_bootstrap_port(mach_task_self(),current)!=KERN_SUCCESS)return 69;
  bootstrap_port=current;
  launch_data_t request=launch_data_new_string(LAUNCH_KEY_GETJOBS), jobs=launch_msg(request);
  launch_data_free(request);
  if (!jobs || launch_data_get_type(jobs)!=LAUNCH_DATA_DICTIONARY) return 69;
  NSDictionary *policies=RootPlist(@"/var/db/artemlab-services/boot-policy.plist",131072);
  NSArray *protected=[NSArray arrayWithObjects:@"home.artemlab.cooling",@"home.artemlab.fail2ban",@"home.artemlab.personal-apps-backup",@"home.artemlab.tunnel-agent",@"home.artemlab.resource-sampler",nil];
  NSMutableArray *rows=[NSMutableArray array]; pid_t agent=0;
  NSPredicate *valid=[NSPredicate predicateWithFormat:@"SELF MATCHES %@",@"home\\.artemlab\\.[a-z0-9.-]{1,80}"];
  NSString *base=@"/Library/LaunchDaemons";
  for (NSString *file in [[[NSFileManager defaultManager]contentsOfDirectoryAtPath:base error:NULL]sortedArrayUsingSelector:@selector(compare:)]) {
    if (![[file pathExtension]isEqual:@"plist"] || ![valid evaluateWithObject:[file stringByDeletingPathExtension]]) continue;
    NSDictionary *d=RootPlist([base stringByAppendingPathComponent:file],131072);
    NSString *label=[d objectForKey:@"Label"];
    if (![label isKindOfClass:[NSString class]] || ![label isEqual:[file stringByDeletingPathExtension]]) continue;
    launch_data_t job=launch_data_dict_lookup(jobs,[label UTF8String]);
    pid_t pid=(pid_t)JobInteger(job,LAUNCH_JOBKEY_PID);
    BOOL scheduled=[d objectForKey:@"StartCalendarInterval"] || [d objectForKey:@"StartInterval"];
    BOOL keepalive=[[d objectForKey:@"KeepAlive"]isKindOfClass:[NSDictionary class]] ? [[d objectForKey:@"KeepAlive"]count]>0 : [[d objectForKey:@"KeepAlive"]boolValue];
    BOOL policy=[policies objectForKey:label]?[[policies objectForKey:label]boolValue]:keepalive;
    NSMutableDictionary *row=[NSMutableDictionary dictionaryWithObjectsAndKeys:label,@"label",
      [NSNumber numberWithBool:job!=NULL],@"loaded",[NSNumber numberWithInt:pid],@"pid",
      [NSNumber numberWithBool:scheduled],@"scheduled",[NSNumber numberWithBool:scheduled||keepalive||[[d objectForKey:@"RunAtLoad"]boolValue]],@"enabled",
      [NSNumber numberWithBool:policy],@"keepalive_policy",[NSNumber numberWithBool:![protected containsObject:label]],@"removable",
      job?(pid>0?@"-":[NSString stringWithFormat:@"%d",ExitCode((int)JobInteger(job,LAUNCH_JOBKEY_LASTEXITSTATUS))]):@"",@"last_exit",
      [NSNumber numberWithInt:0],@"rss_kib",@"0",@"cpu",@"",@"uptime",nil];
    NSDictionary *metrics=Metrics(pid); if(metrics)[row addEntriesFromDictionary:metrics];
    if ([label isEqual:@"home.artemlab.tunnel-agent"]) agent=pid;
    if ([label hasPrefix:@"home.artemlab.user."]) {
      [row setObject:[NSNumber numberWithBool:YES]forKey:@"custom"];
      [row setObject:[d objectForKey:@"Comment"]?:label forKey:@"display_name"];
      [row setObject:[[home stringByAppendingPathComponent:@"Servers/Custom"]stringByAppendingPathComponent:[label substringFromIndex:[@"home.artemlab.user." length]]]forKey:@"directory"];
      [row setObject:[d objectForKey:@"WorkingDirectory"]?:@"" forKey:@"working_dir"];
      id env=[d objectForKey:@"EnvironmentVariables"];
      [row setObject:[NSNumber numberWithInt:[env isKindOfClass:[NSDictionary class]]?[[env objectForKey:@"ARTEMLAB_SERVICE_PORT"]intValue]:0]forKey:@"local_port"];
    }
    [rows addObject:row];
  }
  NSMutableDictionary *tunnels=[NSMutableDictionary dictionary];
  if(agent>0) {
    NSDictionary *m=Metrics(agent); if(m)[tunnels setObject:m forKey:[NSString stringWithFormat:@"%d",agent]];
    int bytes=proc_listpids(PROC_ALL_PIDS,0,NULL,0);
    if(bytes>0 && bytes<1024*1024) {
      NSMutableData *buf=[NSMutableData dataWithLength:bytes+64*sizeof(pid_t)];
      int actual=proc_listpids(PROC_ALL_PIDS,0,[buf mutableBytes],[buf length]);
      pid_t *pids=[buf mutableBytes];
      for(int i=0;i<actual/(int)sizeof(pid_t);i++) {
        struct proc_bsdinfo info;
        if(pids[i]<=0 || proc_pidinfo(pids[i],PROC_PIDTBSDINFO,0,&info,sizeof(info))!=sizeof(info) || info.pbi_ppid!=agent)continue;
        m=Metrics(pids[i]);if(m && [[m objectForKey:@"ppid"]intValue]==agent)[tunnels setObject:m forKey:[NSString stringWithFormat:@"%d",pids[i]]];
      }
    }
  }
  launch_data_free(jobs);
  NSDictionary *result=[NSDictionary dictionaryWithObjectsAndKeys:rows,@"services",tunnels,@"tunnel_processes",nil];
  NSString *error=nil;
  NSData *out=[NSPropertyListSerialization dataFromPropertyList:result format:NSPropertyListBinaryFormat_v1_0 errorDescription:&error];
  BOOL ok=out && fwrite([out bytes],1,[out length],stdout)==[out length];
  [error release];[pool drain];return ok?0:74;
}
