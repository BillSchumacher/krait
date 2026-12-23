/* Darwin/macOS POSIX layer under selfhost/runtime.kr.
 * Translates Linux open(2) flags passed by selfhost/runtime.kr to host POSIX flags.
 * License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
 */
#include <errno.h>
#include <fcntl.h>
#include <spawn.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

static uint64_t krait_anchor_page[8];

unsigned long krait_anchor(void) {
    return (unsigned long)(uintptr_t)&krait_anchor_page[0];
}

unsigned char krait_mem_load_u8(unsigned long addr) {
    return *(const unsigned char *)(uintptr_t)addr;
}

void krait_mem_store_u8(unsigned long addr, unsigned char v) {
    *(unsigned char *)(uintptr_t)addr = v;
}

unsigned long krait_mem_load_usize(unsigned long addr) {
    return *(const unsigned long *)(uintptr_t)addr;
}

void krait_mem_store_usize(unsigned long addr, unsigned long v) {
    *(unsigned long *)(uintptr_t)addr = v;
}

unsigned long krait_sys_mmap(unsigned long len) {
    void *p = mmap(NULL, (size_t)len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (p == MAP_FAILED) {
        return 0;
    }
    return (unsigned long)(uintptr_t)p;
}

int krait_sys_read(unsigned long fd, unsigned long buf, unsigned long len) {
    return (int)read((int)fd, (void *)(uintptr_t)buf, (size_t)len);
}

int krait_sys_write(unsigned long fd, unsigned long buf, unsigned long len) {
    return (int)write((int)fd, (const void *)(uintptr_t)buf, (size_t)len);
}

int krait_sys_open(unsigned long path, unsigned long linux_flags, unsigned long mode) {
    int flags = 0;
    unsigned long acc = linux_flags & 3UL;
    if (acc == 1UL) {
        flags |= O_WRONLY;
    } else if (acc == 2UL) {
        flags |= O_RDWR;
    } else {
        flags |= O_RDONLY;
    }
    /* Linux O_CREAT = 0x40, O_EXCL = 0x80, O_TRUNC = 0x200, O_APPEND = 0x400, O_NOFOLLOW = 0x20000 */
    if (linux_flags & 0x40UL) {
        flags |= O_CREAT;
    }
    if (linux_flags & 0x80UL) {
        flags |= O_EXCL;
    }
    if (linux_flags & 0x200UL) {
        flags |= O_TRUNC;
    }
    if (linux_flags & 0x400UL) {
        flags |= O_APPEND;
    }
    if (linux_flags & 0x20000UL) {
        flags |= O_NOFOLLOW;
    }
    return open((const char *)(uintptr_t)path, flags, (mode_t)mode);
}

int krait_sys_close(unsigned long fd) {
    return close((int)fd);
}

static int wait_spawned(pid_t pid) {
    int status = 0;
    for (;;) {
        if (waitpid(pid, &status, 0) >= 0) {
            break;
        }
        if (errno != EINTR) {
            return 127;
        }
    }
    if (WIFEXITED(status)) {
        return WEXITSTATUS(status);
    }
    return 1;
}

static int has_slash(const char *path) {
    for (; *path != 0; path++) {
        if (*path == '/') {
            return 1;
        }
    }
    return 0;
}

static int is_exec_reg(const char *cand) {
    struct stat st;
    if (stat(cand, &st) != 0) {
        return 0;
    }
    if (!S_ISREG(st.st_mode)) {
        return 0;
    }
    return access(cand, X_OK) == 0;
}

static char *join_dir_file(const char *dir, size_t dlen, const char *file) {
    size_t flen = strlen(file);
    char *out = (char *)malloc(dlen + 1 + flen + 1);
    if (out == 0) {
        return 0;
    }
    memcpy(out, dir, dlen);
    out[dlen] = '/';
    memcpy(out + dlen + 1, file, flen + 1);
    return out;
}

static char *resolve_script(const char *path, int *owned) {
    const char *penv;
    const char *p;
    *owned = 0;
    if (has_slash(path)) {
        return (char *)path;
    }
    penv = getenv("PATH");
    if (penv == 0 || penv[0] == 0) {
        penv = "/bin:/usr/bin";
    }
    p = penv;
    for (;;) {
        const char *start = p;
        size_t dlen;
        char *cand;
        while (*p != 0 && *p != ':') {
            p++;
        }
        dlen = (size_t)(p - start);
        if (dlen == 0) {
            cand = join_dir_file(".", 1, path);
        } else {
            cand = join_dir_file(start, dlen, path);
        }
        if (cand == 0) {
            return 0;
        }
        if (is_exec_reg(cand)) {
            *owned = 1;
            return cand;
        }
        free(cand);
        if (*p == 0) {
            break;
        }
        p++;
    }
    return 0;
}

static char **shell_argv(char *const *argv, const char *script) {
    size_t argc = 0;
    size_t i;
    char **out;
    if (argv == 0 || argv[0] == 0) {
        return 0;
    }
    while (argv[argc] != 0) {
        argc++;
    }
    out = (char **)malloc((argc + 2) * sizeof(char *));
    if (out == 0) {
        return 0;
    }
    out[0] = "/bin/sh";
    out[1] = (char *)script;
    for (i = 1; i < argc; i++) {
        out[i + 1] = argv[i];
    }
    out[argc + 1] = 0;
    return out;
}

static int spawn_enoexec_shell(
    const char *path,
    char *const *argv,
    pid_t *pid
) {
    int owned = 0;
    char *script;
    char **nav;
    int rc;
    script = resolve_script(path, &owned);
    if (script == 0) {
        return 127;
    }
    nav = shell_argv(argv, script);
    if (nav == 0) {
        if (owned) {
            free(script);
        }
        return 127;
    }
    rc = posix_spawn(pid, "/bin/sh", NULL, NULL, nav, environ);
    free(nav);
    if (owned) {
        free(script);
    }
    return rc;
}

int krait_sys_spawn(unsigned long path, unsigned long argv) {
    pid_t pid = 0;
    const char *p = (const char *)(uintptr_t)path;
    char *const *av = (char *const *)(uintptr_t)argv;
    int rc = posix_spawnp(&pid, p, NULL, NULL, av, environ);
    if (rc == 0) {
        return wait_spawned(pid);
    }
    if (rc != ENOEXEC) {
        return 127;
    }
    rc = spawn_enoexec_shell(p, av, &pid);
    if (rc != 0) {
        return 127;
    }
    return wait_spawned(pid);
}
