/* Portable fork/exec/wait4 RSS launcher for Krait benchmarks.
 *
 * Writes one JSON object with wall_ms, maxrss_kb, and exit_code to --out
 * (or stdout). Child stdio never shares that JSON stream.
 *
 * License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
 */
#define _DEFAULT_SOURCE
#define _DARWIN_C_SOURCE
#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/time.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static int g_sigchld_pipe[2] = {-1, -1};

static void die(const char *msg) {
    fprintf(stderr, "rss_measure: %s\n", msg);
    exit(2);
}

static void die_errno(const char *msg) {
    fprintf(stderr, "rss_measure: %s: %s\n", msg, strerror(errno));
    exit(2);
}

static long maxrss_kb(const struct rusage *usage) {
#if defined(__APPLE__)
    /* Darwin reports ru_maxrss in bytes. */
    return (long)(usage->ru_maxrss / 1024);
#else
    /* Linux and the BSDs report ru_maxrss in KiB. */
    return (long)usage->ru_maxrss;
#endif
}

static double monotonic_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        die_errno("clock_gettime");
    }
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1000000.0;
}

static int set_cloexec(int fd) {
    int flags = fcntl(fd, F_GETFD);
    if (flags < 0) {
        return -1;
    }
    return fcntl(fd, F_SETFD, flags | FD_CLOEXEC);
}

static int set_nonblock(int fd) {
    int flags = fcntl(fd, F_GETFL);
    if (flags < 0) {
        return -1;
    }
    return fcntl(fd, F_SETFL, flags | O_NONBLOCK);
}

static void on_sigchld(int sig) {
    int saved = errno;
    char byte = 1;
    (void)sig;
    if (g_sigchld_pipe[1] >= 0) {
        ssize_t wrote = write(g_sigchld_pipe[1], &byte, 1);
        (void)wrote;
    }
    errno = saved;
}

static void drain_sigchld_pipe(void) {
    char buf[32];
    while (read(g_sigchld_pipe[0], buf, sizeof(buf)) > 0) {
    }
}

static void install_sigchld_pipe(void) {
    struct sigaction sa;
    if (pipe(g_sigchld_pipe) != 0) {
        die_errno("pipe");
    }
    if (set_cloexec(g_sigchld_pipe[0]) != 0 || set_cloexec(g_sigchld_pipe[1]) != 0) {
        die_errno("fcntl cloexec");
    }
    if (set_nonblock(g_sigchld_pipe[0]) != 0 || set_nonblock(g_sigchld_pipe[1]) != 0) {
        die_errno("fcntl nonblock");
    }
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_sigchld;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    if (sigaction(SIGCHLD, &sa, NULL) != 0) {
        die_errno("sigaction");
    }
}

static int redirect_path(const char *path, int fd) {
    int opened;
    if (path == NULL) {
        return 0;
    }
    if (strcmp(path, "-") == 0) {
        return 0;
    }
    opened = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (opened < 0) {
        return -1;
    }
    if (dup2(opened, fd) < 0) {
        close(opened);
        return -1;
    }
    if (opened != fd) {
        close(opened);
    }
    return 0;
}

static int map_status(int status) {
    if (WIFEXITED(status)) {
        return WEXITSTATUS(status);
    }
    if (WIFSIGNALED(status)) {
        return 128 + WTERMSIG(status);
    }
    return 1;
}

/* Fixed-size child error payload: errno + NUL-terminated stage name.
 * Written with a single write() from the child (async-signal-safe). */
struct child_err {
    int err;
    char stage[16];
};

enum {
    STAGE_SETPGID = 0,
    STAGE_CHDIR,
    STAGE_REDIRECT_STDOUT,
    STAGE_REDIRECT_STDERR,
    STAGE_EXECVP,
    STAGE_COUNT
};

static const char *stage_name(int stage) {
    static const char *names[STAGE_COUNT] = {
        "setpgid",
        "chdir",
        "redirect_stdout",
        "redirect_stderr",
        "execvp",
    };
    if (stage < 0 || stage >= STAGE_COUNT) {
        return "";
    }
    return names[stage];
}

static void write_json(FILE *fp, double wall_ms, long rss_kb, int exit_code,
                       int exec_errno_val, const char *exec_stage) {
    const char *stage = exec_stage != NULL ? exec_stage : "";
    if (fprintf(fp,
                "{\"wall_ms\":%.3f,\"maxrss_kb\":%ld,\"exit_code\":%d,"
                "\"exec_errno\":%d,\"exec_stage\":",
                wall_ms, rss_kb, exit_code, exec_errno_val) < 0) {
        die_errno("write JSON");
    }
    if (stage[0] == '\0') {
        if (fputs("null}", fp) < 0) {
            die_errno("write JSON");
        }
    } else {
        if (fprintf(fp, "\"%s\"}", stage) < 0) {
            die_errno("write JSON");
        }
    }
    if (fputc('\n', fp) == EOF) {
        die_errno("write JSON");
    }
    if (fflush(fp) != 0) {
        die_errno("flush JSON");
    }
}

static long parse_timeout_ms(const char *text) {
    char *end = NULL;
    long value;
    errno = 0;
    value = strtol(text, &end, 10);
    if (errno != 0 || end == text || end == NULL || *end != '\0' || value < 0) {
        die("timeout-ms must be a non-negative integer");
    }
    return value;
}

static void child_fail(int err_fd, int stage, int code) {
    struct child_err payload;
    const char *name;
    size_t n;
    int saved = errno;
    memset(&payload, 0, sizeof(payload));
    payload.err = saved;
    name = stage_name(stage);
    n = strlen(name);
    if (n >= sizeof(payload.stage)) {
        n = sizeof(payload.stage) - 1;
    }
    memcpy(payload.stage, name, n);
    payload.stage[n] = '\0';
    {
        ssize_t wrote = write(err_fd, &payload, sizeof(payload));
        (void)wrote;
    }
    _exit(code);
}

static void kill_child_group(pid_t pid) {
    kill(-pid, SIGKILL);
    kill(pid, SIGKILL);
}

static int wait_for_child(pid_t pid, long timeout_ms, double t0, int *status,
                          struct rusage *usage, int *timed_out) {
    *timed_out = 0;
    for (;;) {
        pid_t waited = wait4(pid, status, WNOHANG, usage);
        if (waited == pid) {
            return 0;
        }
        if (waited < 0 && errno != EINTR) {
            die_errno("wait4");
        }
        int poll_ms = -1;
        if (timeout_ms > 0) {
            double elapsed = monotonic_ms() - t0;
            if (elapsed >= (double)timeout_ms) {
                *timed_out = 1;
                kill_child_group(pid);
                do {
                    waited = wait4(pid, status, 0, usage);
                } while (waited < 0 && errno == EINTR);
                if (waited < 0) {
                    die_errno("wait4");
                }
                return 0;
            }
            poll_ms = (int)((double)timeout_ms - elapsed);
            if (poll_ms < 1) {
                poll_ms = 1;
            }
        }
        struct pollfd pfd;
        pfd.fd = g_sigchld_pipe[0];
        pfd.events = POLLIN;
        pfd.revents = 0;
        if (poll(&pfd, 1, poll_ms) < 0 && errno != EINTR) {
            die_errno("poll");
        }
        drain_sigchld_pipe();
    }
}

struct cli_opts {
    const char *out_path;
    const char *cwd;
    const char *stdout_path;
    const char *stderr_path;
    long timeout_ms;
    int cmd_at;
};

static void parse_cli(int argc, char **argv, struct cli_opts *opts) {
    int i = 1;
    opts->out_path = NULL;
    opts->cwd = NULL;
    opts->stdout_path = "/dev/null";
    opts->stderr_path = "/dev/null";
    opts->timeout_ms = 0;
    opts->cmd_at = -1;
    while (i < argc) {
        if (strcmp(argv[i], "--") == 0) {
            opts->cmd_at = i + 1;
            break;
        }
        if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) {
            opts->out_path = argv[++i];
        } else if (strcmp(argv[i], "--cwd") == 0 && i + 1 < argc) {
            opts->cwd = argv[++i];
        } else if (strcmp(argv[i], "--stdout") == 0 && i + 1 < argc) {
            opts->stdout_path = argv[++i];
        } else if (strcmp(argv[i], "--stderr") == 0 && i + 1 < argc) {
            opts->stderr_path = argv[++i];
        } else if (strcmp(argv[i], "--timeout-ms") == 0 && i + 1 < argc) {
            opts->timeout_ms = parse_timeout_ms(argv[++i]);
        } else {
            die("unknown or incomplete flag");
        }
        i++;
    }
    if (opts->cmd_at < 0 || opts->cmd_at >= argc) {
        die("missing command after --");
    }
}

int main(int argc, char **argv) {
    struct cli_opts opts;
    int err_pipe[2];
    struct child_err err_msg;
    int exec_errno = 0;
    char exec_stage[16];
    ssize_t err_n;

    parse_cli(argc, argv, &opts);
    install_sigchld_pipe();
    if (pipe(err_pipe) != 0) {
        die_errno("exec pipe");
    }
    if (set_cloexec(err_pipe[1]) != 0) {
        die_errno("exec pipe cloexec");
    }

    memset(&err_msg, 0, sizeof(err_msg));
    exec_stage[0] = '\0';

    double t0 = monotonic_ms();
    pid_t pid = fork();
    if (pid < 0) {
        die_errno("fork");
    }
    if (pid == 0) {
        close(err_pipe[0]);
        /* Only the child calls setpgid(0, 0). The parent must not call
         * setpgid(pid, pid) concurrently: on Darwin that races with EPERM
         * (Apple Feedback FB25248676). err_pipe[1] is FD_CLOEXEC, so the
         * parent's read below only unblocks after setpgid (and either a
         * child_fail write or a successful execvp) — the child is already
         * its own process-group leader before wait_for_child / kill_child_group.
         * Keep the Apple-only EPERM/EACCES+already-leader tolerance so Linux
         * stays strict and does not mask unexpected EPERM. */
        if (setpgid(0, 0) != 0) {
#if defined(__APPLE__)
            if ((errno == EPERM || errno == EACCES) && getpgrp() == getpid()) {
                /* Already the process-group leader; continue. */
            } else {
                child_fail(err_pipe[1], STAGE_SETPGID, 127);
            }
#else
            child_fail(err_pipe[1], STAGE_SETPGID, 127);
#endif
        }
        if (opts.cwd != NULL && chdir(opts.cwd) != 0) {
            child_fail(err_pipe[1], STAGE_CHDIR, 127);
        }
        if (redirect_path(opts.stdout_path, STDOUT_FILENO) != 0) {
            child_fail(err_pipe[1], STAGE_REDIRECT_STDOUT, 127);
        }
        if (redirect_path(opts.stderr_path, STDERR_FILENO) != 0) {
            child_fail(err_pipe[1], STAGE_REDIRECT_STDERR, 127);
        }
        execvp(argv[opts.cmd_at], &argv[opts.cmd_at]);
        child_fail(err_pipe[1], STAGE_EXECVP, 127);
    }
    close(err_pipe[1]);
    do {
        err_n = read(err_pipe[0], &err_msg, sizeof(err_msg));
    } while (err_n < 0 && errno == EINTR);
    close(err_pipe[0]);
    if (err_n < 0) {
        die_errno("exec pipe read");
    }
    if (err_n > 0 && err_n != (ssize_t)sizeof(err_msg)) {
        die("exec pipe read truncated");
    }
    if (err_n == 0) {
        exec_errno = 0;
        exec_stage[0] = '\0';
    } else {
        exec_errno = err_msg.err;
        err_msg.stage[sizeof(err_msg.stage) - 1] = '\0';
        memcpy(exec_stage, err_msg.stage, sizeof(exec_stage));
        fprintf(stderr,
                "rss_measure: child setup or exec failed at %s: %s\n",
                exec_stage[0] != '\0' ? exec_stage : "unknown",
                strerror(exec_errno));
    }

    int status = 0;
    int timed_out = 0;
    struct rusage usage;
    memset(&usage, 0, sizeof(usage));
    wait_for_child(pid, opts.timeout_ms, t0, &status, &usage, &timed_out);

    double wall_ms = monotonic_ms() - t0;
    /* Distinct from a child that itself exits 127: exec/setup pipe errors
     * use exit_code 126 and a positive exec_errno in JSON. */
    int exit_code;
    if (timed_out) {
        exit_code = 124;
    } else if (exec_errno != 0) {
        exit_code = 126;
    } else {
        exit_code = map_status(status);
    }
    long rss_kb = maxrss_kb(&usage);

    FILE *fp = stdout;
    if (opts.out_path != NULL) {
        fp = fopen(opts.out_path, "w");
        if (fp == NULL) {
            die_errno("open --out");
        }
    }
    write_json(fp, wall_ms, rss_kb, exit_code, exec_errno,
               exec_errno != 0 ? exec_stage : NULL);
    if (fp != stdout && fclose(fp) != 0) {
        die_errno("close --out");
    }
    /* Fail closed with a dedicated launcher status when exec setup failed so
     * wrappers that drop stderr still see a distinct surface. */
    return exec_errno != 0 ? 126 : 0;
}
