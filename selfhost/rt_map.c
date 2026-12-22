/* Mapped-file helpers and a SIGBUS recovery scope for map_try_u8.
 * License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
 */
#define _DEFAULT_SOURCE
#include <fcntl.h>
#include <setjmp.h>
#include <signal.h>
#include <stdint.h>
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
