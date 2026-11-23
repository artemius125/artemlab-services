#define main controller_main
#include "cooling.c"
#undef main
#include <sys/wait.h>

int main(void) {
    char directory[]="/tmp/artemlab-cooling-test.XXXXXXXX";
    char path[sizeof(((struct sockaddr_un *)0)->sun_path)];
    char snapshot[STATUS_SIZE];
    pid_t server;
    int listener,result=1;
    if(!mkdtemp(directory)) return 1;
    snprintf(path,sizeof(path),"%s/status.sock",directory);
    listener=listen_status(path);
    if(listener<0) { rmdir(directory);return 1; }
    format_status(snapshot,"write-error",46,42,37,2100,2160,0);
    server=fork();
    if(server==0) {
        signal(SIGPIPE,SIG_IGN);
        serve_status(listener,snapshot);
        _exit(0);
    }
    close(listener);
    if(server>0) {
        result=read_status(path);
        kill(server,SIGTERM);
        waitpid(server,NULL,0);
    }
    unlink(path);rmdir(directory);
    return result || read_status(path)!=1;
}
