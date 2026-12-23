/* Mapped-file helpers and a SIGBUS recovery scope for map_try_u8.
 * License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
 *
 * ABI: one process-global mapping. krait_map_open returns the mapped address or 0.
 * ABI: krait_map_try_u8 / krait_slice_u8 return the byte, or -1 on fault or range.
 * ABI: krait_slice_next returns the next byte, -2 at end, or -1 on fault.
 * ABI: mapped `str` values from krait_read_direct use malloc, not the bump heap.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <setjmp.h>
#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

/* telemetry.kr declares this extern inside module telemetry, so the
 * compiler emits the call as telemetry__krait_clock_ns. */
unsigned long telemetry__krait_clock_ns(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        return 0;
    }
    return (unsigned long)ts.tv_sec * 1000000000ul + (unsigned long)ts.tv_nsec;
}

static unsigned long krait_map_addr;
static unsigned long krait_map_n;
static int krait_map_fd = -1;
static int krait_map_sealed;
static sigjmp_buf krait_map_jmp;
static volatile sig_atomic_t krait_map_armed;
unsigned long krait_map_seal(void);
void krait_buf_push(void **b, unsigned char byte);
int krait_map_try_u8(unsigned long addr, unsigned long i);

static int krait_map_scope;
static int krait_map_faulted;
static unsigned long krait_map_iter;
static unsigned long krait_map_iter_addr;

static void krait_map_on_fault(int sig) {
    (void)sig;
    if (krait_map_armed) {
        siglongjmp(krait_map_jmp, 1);
    }
    {
        static const char msg[] = "mapped file fault\n";
        (void)write(2, msg, 18);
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
    krait_map_sealed = 0;
    return krait_map_addr;
}

unsigned long krait_map_len(void) {
    return krait_map_n;
}

unsigned long krait_map_slice(void) {
    return krait_map_addr;
}

unsigned long krait_slice_len(unsigned long addr) {
    if (addr == 0 || addr != krait_map_addr) {
        return 0;
    }
    return krait_map_n;
}

unsigned long krait_slice_seal(unsigned long addr) {
    if (addr == 0 || addr != krait_map_addr) {
        return 0;
    }
    return krait_map_seal();
}

int krait_fault_enter(void) {
    krait_map_scope = krait_map_scope + 1;
    krait_map_faulted = 0;
    return 0;
}

int krait_fault_leave(void) {
    int hit = krait_map_faulted;
    if (krait_map_scope > 0) {
        krait_map_scope = krait_map_scope - 1;
    }
    return hit;
}

unsigned long krait_slice_iter(unsigned long addr) {
    if (addr == 0 || addr != krait_map_addr) {
        krait_map_iter_addr = 0;
        krait_map_iter = 0;
        return 0;
    }
    krait_map_iter_addr = addr;
    krait_map_iter = 0;
    return addr;
}

int krait_slice_next(void) {
    int b;
    if (krait_map_iter_addr == 0 || krait_map_iter_addr != krait_map_addr) {
        return -1;
    }
    if (krait_map_iter >= krait_map_n) {
        return -2;
    }
    b = krait_map_try_u8(krait_map_iter_addr, krait_map_iter);
    if (b < 0) {
        return -1;
    }
    krait_map_iter = krait_map_iter + 1;
    return b;
}

int krait_slice_u8(unsigned long addr, unsigned long i) {
    struct sigaction sa;
    struct sigaction old_bus;
    struct sigaction old_segv;
    unsigned char v;
    if (addr == 0 || addr != krait_map_addr || i >= krait_map_n) {
        return -1;
    }
    if (krait_map_sealed != 0) {
        return (int)(*(const unsigned char *)(uintptr_t)(addr + i));
    }
    if (krait_map_fd >= 0) {
        struct stat st;
        if (fstat(krait_map_fd, &st) != 0 || st.st_size < 0 || i >= (unsigned long)st.st_size) {
            if (krait_map_scope != 0) {
                krait_map_faulted = 1;
                return -1;
            }
            {
                static const char msg[] = "mapped file fault\n";
                (void)write(2, msg, 18);
            }
            _exit(128 + SIGBUS);
        }
    }
    if (krait_map_scope == 0) {
        sa.sa_handler = krait_map_on_fault;
        sigemptyset(&sa.sa_mask);
        sa.sa_flags = 0;
        sigaction(SIGBUS, &sa, 0);
        sigaction(SIGSEGV, &sa, 0);
        v = *(const unsigned char *)(uintptr_t)(addr + i);
        return (int)v;
    }
    sa.sa_handler = krait_map_on_fault;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    sigaction(SIGBUS, &sa, &old_bus);
    sigaction(SIGSEGV, &sa, &old_segv);
    krait_map_armed = 1;
    if (sigsetjmp(krait_map_jmp, 1) != 0) {
        krait_map_armed = 0;
        krait_map_faulted = 1;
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

int krait_slice_try_copy(unsigned long addr, void **dst) {
    unsigned long i;
    int b;
    if (dst == 0 || addr == 0 || addr != krait_map_addr) {
        return -1;
    }
    i = 0;
    while (i < krait_map_n) {
        b = krait_map_try_u8(addr, i);
        if (b < 0) {
            return -1;
        }
        krait_buf_push(dst, (unsigned char)b);
        i = i + 1;
    }
    return 0;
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

int krait_map_sealed_now(void) {
    return krait_map_sealed;
}

int krait_map_u8(unsigned long addr, unsigned long i) {
    if (krait_map_sealed == 0 || addr == 0 || addr != krait_map_addr || i >= krait_map_n) {
        return -1;
    }
    return (int)(*(const unsigned char *)(uintptr_t)(addr + i));
}

static int krait_copy_fd(int fd, unsigned char *dst, unsigned long n) {
    unsigned long off = 0;
    while (off < n) {
        ssize_t got = pread(fd, dst + off, (size_t)(n - off), (off_t)off);
        if (got <= 0) {
            return -1;
        }
        off = off + (unsigned long)got;
    }
    return 0;
}

static unsigned long krait_map_private_copy(void) {
    void *p;
    if (krait_map_fd < 0) {
        return 0;
    }
    p = mmap(0, (size_t)krait_map_n, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (p == MAP_FAILED) {
        return 0;
    }
    if (krait_copy_fd(krait_map_fd, (unsigned char *)p, krait_map_n) != 0) {
        munmap(p, (size_t)krait_map_n);
        return 0;
    }
    if (mprotect(p, (size_t)krait_map_n, PROT_READ) != 0) {
        munmap(p, (size_t)krait_map_n);
        return 0;
    }
    return (unsigned long)(uintptr_t)p;
}

#ifdef __linux__
static unsigned long krait_map_memfd_copy(int *out_fd) {
    int fd;
    void *p;
    unsigned char *tmp;
    fd = memfd_create("krait-map", MFD_ALLOW_SEALING);
    if (fd < 0) {
        return 0;
    }
    if (ftruncate(fd, (off_t)krait_map_n) != 0) {
        close(fd);
        return 0;
    }
    tmp = (unsigned char *)mmap(0, (size_t)krait_map_n, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (tmp == MAP_FAILED) {
        close(fd);
        return 0;
    }
    if (krait_copy_fd(krait_map_fd, tmp, krait_map_n) != 0) {
        munmap(tmp, (size_t)krait_map_n);
        close(fd);
        return 0;
    }
    munmap(tmp, (size_t)krait_map_n);
    if (fcntl(fd, F_ADD_SEALS, F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE | F_SEAL_SEAL) != 0) {
        close(fd);
        return 0;
    }
    p = mmap(0, (size_t)krait_map_n, PROT_READ, MAP_PRIVATE, fd, 0);
    if (p == MAP_FAILED) {
        close(fd);
        return 0;
    }
    *out_fd = fd;
    return (unsigned long)(uintptr_t)p;
}
#endif

unsigned long krait_map_seal(void) {
    unsigned long next;
    int next_fd = -1;
    if (krait_map_addr == 0 || krait_map_n == 0) {
        return 0;
    }
    if (krait_map_sealed != 0) {
        return krait_map_addr;
    }
#ifdef __linux__
    next = krait_map_memfd_copy(&next_fd);
    if (next == 0) {
        next = krait_map_private_copy();
        next_fd = -1;
    }
#else
    next = krait_map_private_copy();
#endif
    if (next == 0) {
        return 0;
    }
    if (krait_map_addr != 0) {
        munmap((void *)(uintptr_t)krait_map_addr, (size_t)krait_map_n);
    }
    if (krait_map_fd >= 0) {
        close(krait_map_fd);
    }
    krait_map_fd = next_fd;
    krait_map_addr = next;
    krait_map_sealed = 1;
    return krait_map_addr;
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

/* Process-group helpers for `krait test` timeouts. Declared from module test_os,
 * so the compiler emits the test_os__ prefix. Darwin killpg returns EPERM when
 * only a zombie group leader remains; treat ESRCH and EPERM as already gone. */
int test_os__krait_fork(void) {
    return (int)fork();
}

int test_os__krait_setpgid(int pid, int pgid) {
    return setpgid((pid_t)pid, (pid_t)pgid);
}

int test_os__krait_waitpid_nb(int pid) {
    int status = 0;
    pid_t got = waitpid((pid_t)pid, &status, WNOHANG);
    if (got == 0) {
        return -2;
    }
    if (got < 0) {
        return -1;
    }
    if (WIFEXITED(status)) {
        return WEXITSTATUS(status);
    }
    if (WIFSIGNALED(status)) {
        return 128 + WTERMSIG(status);
    }
    return -1;
}

int test_os__krait_waitpid(int pid) {
    int status = 0;
    if (waitpid((pid_t)pid, &status, 0) < 0) {
        return -1;
    }
    if (WIFEXITED(status)) {
        return WEXITSTATUS(status);
    }
    if (WIFSIGNALED(status)) {
        return 128 + WTERMSIG(status);
    }
    return -1;
}

int test_os__krait_killpg(int pid, int sig) {
    if (killpg((pid_t)pid, sig) == 0) {
        return 0;
    }
    if (errno == ESRCH || errno == EPERM) {
        return 0;
    }
    return -1;
}

/* Active timed child. SIGINT/SIGTERM must reap its process group: the case
 * binary is the group leader's descendant, and killing only the krait worker
 * leaves that group running with no timeout watchdog. */
static volatile sig_atomic_t krait_timed_pid = 0;

static void krait_on_test_stop(int sig) {
    int pid = (int)krait_timed_pid;
    if (pid > 0) {
        (void)killpg((pid_t)pid, SIGTERM);
        (void)killpg((pid_t)pid, SIGKILL);
    }
    _exit(128 + sig);
}

int test_os__krait_watch_signals(void) {
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = krait_on_test_stop;
    if (sigemptyset(&sa.sa_mask) != 0) {
        return -1;
    }
    sa.sa_flags = 0;
    if (sigaction(SIGINT, &sa, 0) != 0) {
        return -1;
    }
    if (sigaction(SIGTERM, &sa, 0) != 0) {
        return -1;
    }
    return 0;
}

int test_os__krait_set_timed_pid(int pid) {
    krait_timed_pid = pid;
    return 0;
}

int test_os__krait_sleep_ms(int ms) {
    struct timespec ts;
    if (ms < 0) {
        ms = 0;
    }
    ts.tv_sec = ms / 1000;
    ts.tv_nsec = (long)(ms % 1000) * 1000000L;
    (void)nanosleep(&ts, 0);
    return 0;
}

int test_os__krait_exit(int code) {
    _exit(code);
}

/* Run `/bin/sh -c cmd` and return the exit code, or 128+signal on signal death.
 * krait_sys_spawn maps signals to 1, which would satisfy `// expect-exit 1`. */
int test_os__krait_sh(void *s) {
    const unsigned char *obj;
    unsigned long n;
    char *cmd;
    pid_t pid;
    int status = 0;
    if (s == 0) {
        return 127;
    }
    obj = (const unsigned char *)s;
    n = *(const unsigned long *)obj;
    cmd = (char *)malloc((size_t)n + 1);
    if (cmd == 0) {
        return 127;
    }
    memcpy(cmd, obj + 8, (size_t)n);
    cmd[n] = 0;
    pid = fork();
    if (pid < 0) {
        free(cmd);
        return 127;
    }
    if (pid == 0) {
        execl("/bin/sh", "sh", "-c", cmd, (char *)0);
        _exit(127);
    }
    free(cmd);
    if (waitpid(pid, &status, 0) < 0) {
        return 127;
    }
    if (WIFEXITED(status)) {
        return WEXITSTATUS(status);
    }
    if (WIFSIGNALED(status)) {
        return 128 + WTERMSIG(status);
    }
    return 1;
}
