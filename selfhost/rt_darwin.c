/* Darwin/macOS POSIX layer under selfhost/runtime.kr.
 * Translates Linux open(2) flags passed by selfhost/runtime.kr to host POSIX flags.
 * License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available (not OSI-approved open source).
 */
#include <errno.h>
#include <fcntl.h>
#include <spawn.h>
#include <stdint.h>
#include <sys/mman.h>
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

int krait_sys_spawn(unsigned long path, unsigned long argv) {
    pid_t pid = 0;
    int status = 0;
    int rc = posix_spawnp(
        &pid,
        (const char *)(uintptr_t)path,
        NULL,
        NULL,
        (char *const *)(uintptr_t)argv,
        environ
    );
    if (rc != 0) {
        return 127;
    }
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
