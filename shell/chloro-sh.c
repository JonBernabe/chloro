#include <stdio.h>
#include <unistd.h>
#include <sys/wait.h>
#include <string.h>

int is_allowed(const char *name){
const char *allowed[] ={"df","date","uptime"};
int count = 3;

for(int i = 0 ; i < count; i++){

if(strcmp(name,allowed[i])==0){
return 1;
}
}
return 0;
}

int main (int argc, char *argv[]){
if(argc < 2 ){
fprintf(stderr,"usage: chloro-sh <command> [args...]\n");
return 1;
}
if(!is_allowed(argv[1])){
fprintf(stderr, "chloro-sh: command is not allowed\n");
return 126;
}
pid_t pid = fork();
if(pid==0){
execvp(argv[1], &argv[1]);
perror("chloro-sh");
_exit(127);
}
else{
int status;
waitpid(pid, &status, 0);
if(WIFEXITED(status)){
return WEXITSTATUS(status);
}
if(WIFSIGNALED(status)){
fprintf(stderr, "chloro-sh: killed by signal %d\n",WTERMSIG(status));
return 128 + WTERMSIG(status);
}
}
return 0;
}
