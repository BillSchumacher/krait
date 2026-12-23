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

static int redirect_path(const char *path, int fd) {
    int opened;
    if (path == NULL) {
        return 0;
    }
    if (strcmp(path, "-") == 0) {
        return 0;
    }
    if (strcmp(path, "/dev/null") == 0 || path[0] != '\0') {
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

static void write_json(FILE *fp, double wall_ms, long rss_kb, int exit_code) {
    if (fprintf(fp, "{\"wall_ms\":%.3f,\"maxrss_kb\":%ld,\"exit_code\":%d}\n",
                wall_ms, rss_kb, exit_code) < 0) {
        die_errno("write JSON");
    }
    if (fflush(fp) != 0) {
        die_errno("flush JSON");
    }
}

int main(int argc, char **argv) {
    const char *out_path = NULL;
    const char *cwd = NULL;
    const char *stdout_path = "/dev/null";
    const char *stderr_path = "/dev/null";
    long timeout_ms = 0;
    int i = 1;
    int cmd_at = -1;

    while (i < argc) {
        if (strcmp(argv[i], "--") == 0) {
            cmd_at = i + 1;
            break;
        }
        if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) {
            out_path = argv[++i];
        } else if (strcmp(argv[i], "--cwd") == 0 && i + 1 < argc) {
            cwd = argv[++i];
        } else if (strcmp(argv[i], "--stdout") == 0 && i + 1 < argc) {
            stdout_path = argv[++i];
        } else if (strcmp(argv[i], "--stderr") == 0 && i + 1 < argc) {
            stderr_path = argv[++i];
        } else if (strcmp(argv[i], "--timeout-ms") == 0 && i + 1 < argc) {
            timeout_ms = strtol(argv[++i], NULL, 10);
            if (timeout_ms < 0) {
                die("timeout-ms must be >= 0");
            }
        } else {
            die("unknown or incomplete flag");
        }
        i++;
    }
    if (cmd_at < 0 || cmd_at >= argc) {
        die("missing command after --");
    }

    double t0 = monotonic_ms();
    pid_t pid = fork();
    if (pid < 0) {
        die_errno("fork");
    }
    if (pid == 0) {
        if (setpgid(0, 0) != 0) {
            _exit(127);
        }
        if (cwd != NULL && chdir(cwd) != 0) {
            _exit(127);
        }
        if (redirect_path(stdout_path, STDOUT_FILENO) != 0) {
            _exit(127);
        }
        if (redirect_path(stderr_path, STDERR_FILENO) != 0) {
            _exit(127);
        }
        execvp(argv[cmd_at], &argv[cmd_at]);
        _exit(127);
    }
    if (setpgid(pid, pid) != 0 && errno != EACCES && errno != ESRCH) {
        /* Child may already have exec'd; ignore benign races. */
    }

    int status = 0;
    struct rusage usage;
    memset(&usage, 0, sizeof(usage));
    for (;;) {
        pid_t waited;
        if (timeout_ms > 0) {
            waited = wait4(pid, &status, WNOHANG, &usage);
            if (waited == 0) {
                double elapsed = monotonic_ms() - t0;
                if (elapsed >= (double)timeout_ms) {
                    kill(-pid, SIGKILL);
                    kill(pid, SIGKILL);
                    do {
                        waited = wait4(pid, &status, 0, &usage);
                    } while (waited < 0 && errno == EINTR);
                    break;
                }
                struct timespec nap = {0, 10 * 1000 * 1000};
                nanosleep(&nap, NULL);
                continue;
            }
        } else {
            waited = wait4(pid, &status, 0, &usage);
        }
        if (waited < 0 && errno == EINTR) {
            continue;
        }
        if (waited < 0) {
            die_errno("wait4");
        }
        break;
    }

    double wall_ms = monotonic_ms() - t0;
    int exit_code = map_status(status);
    if (timeout_ms > 0 && (monotonic_ms() - t0) >= (double)timeout_ms &&
        !WIFEXITED(status) && WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL) {
        exit_code = 124;
    }
    long rss_kb = maxrss_kb(&usage);

    FILE *fp = stdout;
    if (out_path != NULL) {
        fp = fopen(out_path, "w");
        if (fp == NULL) {
            die_errno("open --out");
        }
    }
    write_json(fp, wall_ms, rss_kb, exit_code);
    if (fp != stdout && fclose(fp) != 0) {
        die_errno("close --out");
    }
    return 0;
}
