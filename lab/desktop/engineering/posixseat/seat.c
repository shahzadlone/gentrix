/* Disposable foreground workload. Only this helper bundle is signed. */
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static volatile sig_atomic_t event;

static void notify(int sig) {
    event = sig;
}

static void await_event(int sig) {
    sigset_t empty;
    sigemptyset(&empty);
    while (event != sig)
        sigsuspend(&empty);
    event = 0;
}

static int size(void) {
    struct winsize ws;
    if (ioctl(STDIN_FILENO, TIOCGWINSZ, &ws) < 0)
        return -1;
    return printf("%ux%u\n", ws.ws_col, ws.ws_row);
}

int main(void) {
    if (ioctl(STDIN_FILENO, TIOCSCTTY, 0) < 0 || tcgetpgrp(STDIN_FILENO) != getpgrp())
        return 1;
    /* Block both events between the readiness messages and sigsuspend. */
    sigset_t events;
    sigemptyset(&events);
    sigaddset(&events, SIGUSR1);
    sigaddset(&events, SIGWINCH);
    if (signal(SIGUSR1, notify) == SIG_ERR || signal(SIGWINCH, notify) == SIG_ERR ||
        sigprocmask(SIG_BLOCK, &events, NULL) < 0 || size() < 0)
        return 2;
    await_event(SIGUSR1);
    puts("");
    for (int i = 1; i <= 3; ++i)
        printf("step %d\n", i);
    await_event(SIGWINCH);
    if (size() < 0)
        return 3;
    char input[64];
    if (!fgets(input, sizeof input, stdin) || strcmp(input, "draft-complete\n"))
        return 4;
    puts("accepted");
    if (!fgets(input, sizeof input, stdin) || strcmp(input, "exit\n"))
        return 5;
    puts("finished");
    return 0;
}
