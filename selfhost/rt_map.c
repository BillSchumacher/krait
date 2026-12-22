/* Mapped-file helpers and a SIGBUS recovery scope for map_try_u8.
 * License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
 */
#define _GNU_SOURCE
#include <fcntl.h>
#include <setjmp.h>
#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static unsigned long krait_map_addr;
static unsigned long krait_map_n;
static int krait_map_fd = -1;
static sigjmp_buf krait_map_jmp;
static volatile sig_atomic_t krait_map_armed;

static void krait_map_on_fault(int sig) {
    (void)sig;
    if (krait_map_armed) {
        siglongjmp(krait_map_jmp, 1);
    }
    _exit(128 + SIGBUS);
}

unsigned long krait_map_open(void *s) {
    const unsigned char *obj;
    unsigned long n;
    int fd;
    struct stat st;
    void *p;
    if (s == 0) {
        return 0;
    }
    obj = (const unsigned char *)s;
    n = *(const unsigned long *)obj;
    if (n == 0) {
        return 0;
    }
    fd = open((const char *)(obj + 8), O_RDONLY);
    if (fd < 0) {
        return 0;
    }
    if (fstat(fd, &st) != 0 || st.st_size <= 0) {
        close(fd);
        return 0;
    }
    p = mmap(0, (size_t)st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    if (p == MAP_FAILED) {
        close(fd);
        return 0;
    }
    if (krait_map_fd >= 0) {
        close(krait_map_fd);
    }
    krait_map_fd = fd;
    krait_map_addr = (unsigned long)(uintptr_t)p;
    krait_map_n = (unsigned long)st.st_size;
    return krait_map_addr;
}

unsigned long krait_map_len(void) {
    return krait_map_n;
}

int krait_map_try_u8(unsigned long addr, unsigned long i) {
    struct sigaction sa;
    struct sigaction old_bus;
    struct sigaction old_segv;
    unsigned char v;
    if (addr == 0 || i >= krait_map_n) {
        return -1;
    }
    if (krait_map_fd >= 0) {
        struct stat st;
        if (fstat(krait_map_fd, &st) != 0 || st.st_size < 0 || i >= (unsigned long)st.st_size) {
            return -1;
        }
    }
    sa.sa_handler = krait_map_on_fault;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    sigaction(SIGBUS, &sa, &old_bus);
    sigaction(SIGSEGV, &sa, &old_segv);
    krait_map_armed = 1;
    if (sigsetjmp(krait_map_jmp, 1) != 0) {
        krait_map_armed = 0;
        sigaction(SIGBUS, &old_bus, 0);
        sigaction(SIGSEGV, &old_segv, 0);
        return -1;
    }
    v = *(const unsigned char *)(uintptr_t)(addr + i);
    krait_map_armed = 0;
    sigaction(SIGBUS, &old_bus, 0);
    sigaction(SIGSEGV, &old_segv, 0);
    return (int)v;
}

int krait_map_lock(void) {
    if (krait_map_addr == 0 || krait_map_n == 0) {
        return -1;
    }
    if (mlock((void *)(uintptr_t)krait_map_addr, (size_t)krait_map_n) != 0) {
        return -1;
    }
    return 0;
}

int krait_map_unlock(void) {
    if (krait_map_addr == 0 || krait_map_n == 0) {
        return -1;
    }
    if (munlock((void *)(uintptr_t)krait_map_addr, (size_t)krait_map_n) != 0) {
        return -1;
    }
    return 0;
}

int krait_map_advise(int kind) {
    int advice;
    if (krait_map_addr == 0 || krait_map_n == 0) {
        return -1;
    }
    if (kind == 0) {
        advice = MADV_WILLNEED;
    } else if (kind == 1) {
        advice = MADV_SEQUENTIAL;
    } else if (kind == 2) {
        advice = MADV_RANDOM;
    } else if (kind == 3) {
        advice = MADV_DONTNEED;
    } else {
        return -1;
    }
    if (madvise((void *)(uintptr_t)krait_map_addr, (size_t)krait_map_n, advice) != 0) {
        return -1;
    }
    return 0;
}

static void *krait_pack_bytes(const unsigned char *src, unsigned long n) {
    unsigned char *obj = (unsigned char *)malloc((size_t)n + 9);
    if (obj == 0) {
        return 0;
    }
    *(unsigned long *)obj = n;
    if (n != 0) {
        memcpy(obj + 8, src, (size_t)n);
    }
    obj[8 + n] = 0;
    return obj;
}

static int krait_direct_fd(const char *path) {
    int fd;
#ifdef __linux__
    fd = open(path, O_RDONLY | O_DIRECT);
    if (fd >= 0) {
        return fd;
    }
#endif
    fd = open(path, O_RDONLY);
#ifdef __APPLE__
    if (fd >= 0) {
        (void)fcntl(fd, F_NOCACHE, 1);
    }
#endif
    return fd;
}

void *krait_read_direct(void *s) {
    const unsigned char *obj;
    unsigned long n;
    unsigned long want;
    unsigned char *buf;
    int fd;
    int direct;
    struct stat st;
    ssize_t got;
    if (s == 0) {
        return krait_pack_bytes(0, 0);
    }
    obj = (const unsigned char *)s;
    n = *(const unsigned long *)obj;
    if (n == 0) {
        return krait_pack_bytes(0, 0);
    }
    fd = krait_direct_fd((const char *)(obj + 8));
    if (fd < 0) {
        return krait_pack_bytes(0, 0);
    }
    if (fstat(fd, &st) != 0 || st.st_size < 0) {
        close(fd);
        return krait_pack_bytes(0, 0);
    }
    n = (unsigned long)st.st_size;
    direct = 0;
#ifdef __linux__
    {
        int flags = fcntl(fd, F_GETFL);
        if (flags >= 0 && (flags & O_DIRECT) != 0) {
            direct = 1;
        }
    }
#endif
    want = n;
    if (direct != 0) {
        want = (n + 511UL) & ~511UL;
        if (want == 0) {
            want = 512;
        }
        if (posix_memalign((void **)&buf, 512, (size_t)want) != 0) {
            close(fd);
            return krait_pack_bytes(0, 0);
        }
    } else {
        buf = (unsigned char *)malloc(n == 0 ? 1 : (size_t)n);
        if (buf == 0) {
            close(fd);
            return krait_pack_bytes(0, 0);
        }
    }
    got = read(fd, buf, (size_t)want);
    close(fd);
    if ((got < 0 || (unsigned long)got < n) && direct != 0) {
        free(buf);
        fd = open((const char *)(((const unsigned char *)s) + 8), O_RDONLY);
        if (fd < 0) {
            return krait_pack_bytes(0, 0);
        }
        buf = (unsigned char *)malloc(n == 0 ? 1 : (size_t)n);
        if (buf == 0) {
            close(fd);
            return krait_pack_bytes(0, 0);
        }
        got = read(fd, buf, (size_t)n);
        close(fd);
    }
    if (got < 0 || (unsigned long)got < n) {
        free(buf);
        return krait_pack_bytes(0, 0);
    }
    obj = (const unsigned char *)krait_pack_bytes(buf, n);
    free(buf);
    return (void *)obj;
}
