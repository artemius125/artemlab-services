/* ArtemLab cooling floor controller, GPL-2.0-or-later.
 * Uses the GPL smcFanControl SMC library (devnull / Michael Wilber).
 * Writes only F0Mn. Never writes FS! or F0Tg: Apple SMC remains automatic.
 */
#include <IOKit/IOKitLib.h>
#include <sys/sysctl.h>
#include <sys/stat.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/select.h>
#include <fcntl.h>
#include <mach/mach_time.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <time.h>
#include <math.h>
#include "smc.h"

static volatile sig_atomic_t stopping=0;
static void stop_now(int sig) { (void)sig; stopping=1; }
static int imax(int a,int b) { return a>b?a:b; }
static int valid_temp(double t) { return isfinite(t) && t>=0 && t<=110; }
static int curve(double t,double low,double high) {
    double v;
    if (!valid_temp(t)) return 5500;
    if (t<=low) return 2000;
    if (t>=high) return 5500;
    v=2000+(t-low)*3500/(high-low);
    return (int)(ceil(v/100.0)*100);
}
static int requested(double cpu,double nb,double hd) {
    return imax(curve(cpu,45,70),imax(curve(nb,50,75),curve(hd,42,52)));
}
static int tests(void) {
    int n=0,fail=0; double t;
#define CHECK(x) do { ++n; if(!(x)) {++fail; fprintf(stderr,"FAIL line %d\n",__LINE__);} }while(0)
    CHECK(requested(40,46,40)==2000);
    CHECK(requested(70,46,40)==5500);
    CHECK(requested(40,75,40)==5500);
    CHECK(requested(40,46,52)==5500);
    CHECK(requested(-128,46,40)==5500);
    CHECK(requested(40,NAN,40)==5500);
    CHECK(requested(40,46,128)==5500);
    CHECK(requested(60,46,40)==4100);
    for(t=0;t<110;t+=0.25) {
        CHECK(curve(t,45,70)>=2000 && curve(t,45,70)<=5500);
        CHECK(curve(t+0.25,45,70)>=curve(t,45,70));
    }
    printf("%d checks, %d failures\n",n,fail);
    return fail?1:0;
}
static int readval(char *key,SMCVal_t *v) {
    return SMCReadKey(key,v)==kIOReturnSuccess;
}
static double temperature(char *key) {
    SMCVal_t v;
    if(!readval(key,&v) || v.dataSize!=2 || strcmp(v.dataType,"sp78")) return -128;
    return (short)(((unsigned)v.bytes[0]<<8)|v.bytes[1])/256.0;
}
static int number(char *key,int fractional) {
    SMCVal_t v; unsigned u=0,i;
    if(!readval(key,&v) || v.dataSize<1 || v.dataSize>2) return -1;
    for(i=0;i<v.dataSize;++i) u=(u<<8)|v.bytes[i];
    return (int)(fractional ? u/4 : u);
}
static int floor_write(int rpm) {
    SMCVal_t v;
    if(rpm<1500 || rpm>5500) return 0;
    memset(&v,0,sizeof(v));strcpy(v.key,"F0Mn");v.dataSize=2;
    v.bytes[0]=(rpm*4)>>8;v.bytes[1]=(rpm*4)&255;
    return SMCWriteKey(v)==kIOReturnSuccess;
}
#define STATUS_SOCKET "/var/run/artemlab-cooling.sock"
#define STATUS_SIZE 320
#define SAMPLE_INTERVAL 10
#define WARNING_INTERVAL 3600

static void format_status(char *out,const char *state,double c,double n,double h,int floor,int actual,int forced) {
    snprintf(out,STATUS_SIZE,"{\"time\":%ld,\"state\":\"%s\",\"cpu_TC0D\":%.2f,\"chipset_TN0D\":%.2f,\"hdd_proximity_TH0P\":%.2f,\"floor_rpm\":%d,\"actual_rpm\":%d,\"forced_mask\":%d}\n",
        (long)time(NULL),state,c,n,h,floor,actual,forced);
}

static void socket_address(struct sockaddr_un *address,const char *path) {
    memset(address,0,sizeof(*address));
    address->sun_family=AF_UNIX;
    snprintf(address->sun_path,sizeof(address->sun_path),"%s",path);
}

/* Return 1 when no controller is listening, 0 on success, -1 on IPC failure. */
static int read_status(const char *path) {
    struct sockaddr_un address;
    struct timeval timeout={1,0};
    int fd=socket(AF_UNIX,SOCK_STREAM,0),saved;
    char buffer[STATUS_SIZE];
    size_t used=0;
    ssize_t bytes;
    if(fd<0) return -1;
    socket_address(&address,path);
    if(setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof(timeout))<0 ||
       fcntl(fd,F_SETFL,O_NONBLOCK)<0) { close(fd);return -1; }
    if(connect(fd,(struct sockaddr *)&address,sizeof(address))<0) {
        saved=errno;close(fd);
        return saved==ENOENT || saved==ECONNREFUSED ? 1 : -1;
    }
    if(fcntl(fd,F_SETFL,0)<0) { close(fd);return -1; }
    while(used<sizeof(buffer) &&
          (bytes=recv(fd,buffer+used,sizeof(buffer)-used,0))>0) {
        used+=(size_t)bytes;
        if(buffer[used-1]=='\n') break;
    }
    close(fd);
    if(!used || buffer[used-1]!='\n') return -1;
    return fwrite(buffer,1,used,stdout)==used ? 0 : -1;
}

static int listen_status(const char *path) {
    struct sockaddr_un address;
    struct stat entry;
    int fd=socket(AF_UNIX,SOCK_STREAM,0),probe;
    if(fd<0) return -1;
    socket_address(&address,path);
    if(lstat(path,&entry)==0) {
        /* Refuse unrelated files and leave a running controller alone. */
        if(!S_ISSOCK(entry.st_mode) || entry.st_uid!=geteuid()) { close(fd);return -1; }
        probe=socket(AF_UNIX,SOCK_STREAM,0);
        if(probe<0) { close(fd);return -1; }
        if(fcntl(probe,F_SETFL,O_NONBLOCK)<0 ||
           connect(probe,(struct sockaddr *)&address,sizeof(address))==0 ||
           errno!=ECONNREFUSED) { close(probe);close(fd);return -1; }
        close(probe);
        if(unlink(path)<0) { close(fd);return -1; }
    }
    if(bind(fd,(struct sockaddr *)&address,sizeof(address))<0) { close(fd);return -1; }
    if(chmod(path,0666)<0 || listen(fd,8)<0 || fcntl(fd,F_SETFL,O_NONBLOCK)<0) {
        close(fd);unlink(path);return -1;
    }
    return fd;
}

static void serve_status(int listener,const char *snapshot) {
    /* Wall-clock adjustment must not affect the SMC polling cadence. */
    struct timeval remaining={SAMPLE_INTERVAL,0};
    mach_timebase_info_data_t timebase;
    uint64_t start=mach_absolute_time();
    double elapsed;
    fd_set readers;
    int ready,client;
    mach_timebase_info(&timebase);
    while(!stopping) {
        FD_ZERO(&readers);FD_SET(listener,&readers);
        ready=select(listener+1,&readers,NULL,NULL,&remaining);
        if(ready<=0) return;
        client=accept(listener,NULL,NULL);
        if(client>=0) {
            if(fcntl(client,F_SETFL,O_NONBLOCK)==0) send(client,snapshot,strlen(snapshot),0);
            close(client);
        }
        elapsed=(mach_absolute_time()-start)*(double)timebase.numer/timebase.denom/1000000000.0;
        if(elapsed<0 || elapsed>=SAMPLE_INTERVAL) return;
        remaining.tv_sec=(long)(SAMPLE_INTERVAL-elapsed);
        remaining.tv_usec=(long)((SAMPLE_INTERVAL-elapsed-remaining.tv_sec)*1000000);
    }
}

int main(int argc,char **argv) {
    char model[64]={0},snapshot[STATUS_SIZE];
    size_t len=sizeof(model);
    int run,listener=-1,result;
    const char *previous_state="active";
    time_t last_warning=0;
    if(argc==2 && !strcmp(argv[1],"--self-test")) return tests();
    if(argc!=2 || (strcmp(argv[1],"--run") && strcmp(argv[1],"--status"))) {
        fprintf(stderr,"Use --status (read only), --self-test, or --run (root).\n");return 64;
    }
    run=!strcmp(argv[1],"--run");
    if(run && geteuid()!=0) {fprintf(stderr,"--run needs root\n");return 77;}
    sysctlbyname("hw.model",model,&len,NULL,0);
    if(strcmp(model,"Macmini3,1")) {fprintf(stderr,"Unsupported hardware: %s\n",model);return 78;}
    if(!run) {
        result=read_status(STATUS_SOCKET);
        if(result==0) return 0;
        if(result<0) { fprintf(stderr,"Cooling status socket did not respond.\n");return 1; }
    }
    smc_init();
    if(number("FNum",0)!=1 || number("F0Mx",1)!=5500) {
        fprintf(stderr,"Unexpected SMC fan configuration; no writes performed\n");smc_close();return 78;
    }
    signal(SIGTERM,stop_now);signal(SIGINT,stop_now);umask(022);
    if(run) {
        signal(SIGPIPE,SIG_IGN);
        listener=listen_status(STATUS_SOCKET);
        if(listener<0 || listener>=FD_SETSIZE) {
            fprintf(stderr,"Cannot start the cooling status socket.\n");
            if(listener>=0) { close(listener);unlink(STATUS_SOCKET); }
            smc_close();return 1;
        }
    }
    if(run) fprintf(stderr,"Cooling floor started: CPU 45-70C; chipset 50-75C; HDD proximity 42-52C; 2000-5500rpm; native SMC auto preserved.\n");
    do {
        double c=temperature("TC0D"),n=temperature("TN0D"),h=temperature("TH0P");
        int floor=number("F0Mn",1),actual=number("F0Ac",1),forced=number("FS! ",0);
        int want=requested(c,n,h);const char *state="active";
        if(!run) {
            format_status(snapshot,"read-only",c,n,h,floor,actual,forced);
            fputs(snapshot,stdout);break;
        }
        if(forced!=0 || floor<1500 || floor>5500) {
            state="external-control-or-read-error";
        } else {
            int target=want;
            if(target<floor-200) target=floor-200;
            if(!valid_temp(c)||!valid_temp(n)||!valid_temp(h)) state="sensor-fault-full-cooling";
            if(abs(target-floor)>=50) {
                if(floor_write(target)) floor=target;
                else state="write-error";
            }
        }
        if(strcmp(previous_state,state) || (strcmp(state,"active") && time(NULL)-last_warning>=WARNING_INTERVAL)) {
            if(!strcmp(state,"active")) fprintf(stderr,"Cooling recovered from %s.\n",previous_state);
            else fprintf(stderr,"Cooling condition: %s (previous: %s). Native SMC automatic control is preserved.\n",state,previous_state);
            previous_state=state;
            last_warning=time(NULL);
        }
        format_status(snapshot,state,c,n,h,floor,actual,forced);
        if(!stopping) serve_status(listener,snapshot);
    } while(!stopping);
    if(run) {
        if(number("FS! ",0)==0) floor_write(1500);
        close(listener);unlink(STATUS_SOCKET);
        fprintf(stderr,"Cooling floor stopped; factory 1500rpm floor restored if SMC was automatic.\n");
    }
    smc_close();return 0;
}
