#define _GNU_SOURCE
#include <setjmp.h>
#include <signal.h>

static _Thread_local sigjmp_buf krait_fault_jmp;
static _Thread_local int krait_in_fault_scope = 0;
static _Thread_local int krait_faulted = 0;
static int krait_handler_installed = 0;

static void krait_sigbus(int sig) {
    (void)sig;
    if (krait_in_fault_scope) {
        krait_faulted = 1;
        siglongjmp(krait_fault_jmp, 1);
    }
    signal(SIGBUS, SIG_DFL);
    raise(SIGBUS);
}

void krait_install_sigbus(void) {
    if (krait_handler_installed) {
        return;
    }
    signal(SIGBUS, krait_sigbus);
    krait_handler_installed = 1;
}

int krait_fault_scope_begin(void) {
    krait_install_sigbus();
    krait_faulted = 0;
    krait_in_fault_scope = 1;
    return sigsetjmp(krait_fault_jmp, 1);
}

void krait_fault_scope_end(void) {
    krait_in_fault_scope = 0;
}

int krait_fault_occurred(void) {
    return krait_faulted;
}
