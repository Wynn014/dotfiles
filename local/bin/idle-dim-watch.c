// idle-dim-watch: Smart Idle Dimmer daemon for Hyprland.
// Uses the Wayland ext-idle-notify-v1 protocol. After TIMEOUT ms without input it
// runs "idle-dim.sh dim"; on the next input it runs "idle-dim.sh restore".
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <time.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <sys/wait.h>
#include <poll.h>
#include <errno.h>
#include <wayland-client.h>
#include "ext-idle-notify-v1-client-protocol.h"

static struct wl_seat *seat = NULL;
static struct ext_idle_notifier_v1 *notifier = NULL;
static char helper[1024];
static char statedir[1024];
static int sigpipe[2];
static void on_signal(int sig) { (void)sig; char b = 1; ssize_t r = write(sigpipe[1], &b, 1); (void)r; }

static void logmsg(const char *msg) {
    time_t t = time(NULL);
    char buf[32];
    strftime(buf, sizeof buf, "%Y-%m-%d %H:%M:%S", localtime(&t));
    fprintf(stderr, "[%s] %s\n", buf, msg);
    fflush(stderr);
}

static void run_helper(const char *arg) {
    pid_t pid = fork();
    if (pid == 0) {
        execl(helper, helper, arg, (char *)NULL);
        _exit(127);
    }
}

static void on_idled(void *data, struct ext_idle_notification_v1 *n) {
    (void)data; (void)n;
    logmsg("idle timeout reached -> dim");
    run_helper("dim");
}
static void on_resumed(void *data, struct ext_idle_notification_v1 *n) {
    (void)data; (void)n;
    logmsg("activity resumed -> restore");
    run_helper("restore");
}
static const struct ext_idle_notification_v1_listener notif_listener = {
    .idled = on_idled,
    .resumed = on_resumed,
};

static void registry_global(void *data, struct wl_registry *reg, uint32_t name,
                            const char *iface, uint32_t version) {
    (void)data;
    if (strcmp(iface, wl_seat_interface.name) == 0 && !seat) {
        seat = wl_registry_bind(reg, name, &wl_seat_interface, 1);
    } else if (strcmp(iface, ext_idle_notifier_v1_interface.name) == 0) {
        notifier = wl_registry_bind(reg, name, &ext_idle_notifier_v1_interface,
                                    version < 2 ? version : 2);
    }
}
static void registry_remove(void *data, struct wl_registry *reg, uint32_t name) {
    (void)data; (void)reg; (void)name;
}
static const struct wl_registry_listener registry_listener = {
    .global = registry_global,
    .global_remove = registry_remove,
};


int main(int argc, char **argv) {
    unsigned int timeout_ms = 180000; // 3 minutes
    if (argc > 1) timeout_ms = (unsigned int)strtoul(argv[1], NULL, 10);

    const char *home = getenv("HOME");
    if (!home) { fprintf(stderr, "HOME not set\n"); return 1; }
    snprintf(helper, sizeof helper, "%s/.config/hypr/scripts/idle-dim.sh", home);
    snprintf(statedir, sizeof statedir, "%s/.local/state/idle-dim", home);
    mkdir(statedir, 0700);

    char lockpath[1100];
    snprintf(lockpath, sizeof lockpath, "%s/watch.lock", statedir);
    int lockfd = open(lockpath, O_CREAT | O_RDWR, 0600);
    if (lockfd < 0 || flock(lockfd, LOCK_EX | LOCK_NB) != 0) {
        fprintf(stderr, "idle-dim-watch already running; exiting\n");
        return 0;
    }
    char pidpath[1100];
    snprintf(pidpath, sizeof pidpath, "%s/watch.pid", statedir);
    FILE *pf = fopen(pidpath, "w");
    if (pf) { fprintf(pf, "%d\n", getpid()); fclose(pf); }

    if (pipe(sigpipe) != 0) { perror("pipe"); return 1; }
    struct sigaction sa = {0};
    sa.sa_handler = on_signal;
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);

    struct wl_display *dpy = wl_display_connect(NULL);
    if (!dpy) { logmsg("cannot connect to Wayland display"); return 1; }
    struct wl_registry *reg = wl_display_get_registry(dpy);
    wl_registry_add_listener(reg, &registry_listener, NULL);
    wl_display_roundtrip(dpy);

    if (!seat || !notifier) {
        logmsg("compositor lacks wl_seat or ext_idle_notifier_v1");
        return 1;
    }
    struct ext_idle_notification_v1 *n =
        ext_idle_notifier_v1_get_idle_notification(notifier, timeout_ms, seat);
    ext_idle_notification_v1_add_listener(n, &notif_listener, NULL);

    char msg[128];
    snprintf(msg, sizeof msg, "idle-dim-watch started (pid %d, timeout %u ms)", getpid(), timeout_ms);
    logmsg(msg);

    // Event loop: dispatch Wayland events, wake on SIGTERM/SIGINT via self-pipe.
    struct pollfd pfds[2];
    pfds[0].fd = wl_display_get_fd(dpy); pfds[0].events = POLLIN;
    pfds[1].fd = sigpipe[0]; pfds[1].events = POLLIN;
    int running = 1;
    while (running) {
        while (wl_display_prepare_read(dpy) != 0)
            if (wl_display_dispatch_pending(dpy) < 0) { running = 0; break; }
        if (!running) break;
        if (wl_display_flush(dpy) < 0 && errno != EAGAIN) { wl_display_cancel_read(dpy); break; }
        int pr = poll(pfds, 2, -1);
        if (pr < 0) {
            wl_display_cancel_read(dpy);
            if (errno == EINTR) continue;
            break;
        }
        if (pfds[0].revents & POLLIN) {
            if (wl_display_read_events(dpy) < 0) break;
            if (wl_display_dispatch_pending(dpy) < 0) break;
        } else {
            wl_display_cancel_read(dpy);
        }
        if (pfds[1].revents & POLLIN) running = 0;
        if (pfds[0].revents & (POLLERR | POLLHUP)) break;
    }

    run_helper("restore"); // never leave the screen dimmed when stopping
    usleep(800000);
    logmsg("idle-dim-watch stopped");
    wl_display_disconnect(dpy);
    return 0;
}
