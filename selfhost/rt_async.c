/* Deferred async calls, captured i32 arguments, pinning, and block_on.
 * License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
 */
static int (*krait_fut_fn)(void);
static int (*krait_fut_fn1)(int);
static int (*krait_fut_fn2)(int, int);
static int (*krait_fut_fn3)(int, int, int);
static int (*krait_fut_fn4)(int, int, int, int);
static unsigned long (*krait_fut_ufn)(void);
static unsigned long (*krait_fut_ufn1)(int);
static unsigned long (*krait_fut_ufn2)(int, int);
static unsigned long (*krait_fut_ufn3)(int, int, int);
static unsigned long (*krait_fut_ufn4)(int, int, int, int);
static int krait_fut_argc;
static int krait_fut_wide;
static int krait_fut_a0;
static int krait_fut_a1;
static int krait_fut_a2;
static int krait_fut_a3;
static int krait_fut_done;
static unsigned long krait_fut_val;
static int krait_fut_pinned;

static unsigned long krait_fut_tramp(void) {
    if (krait_fut_wide != 0) {
        if (krait_fut_argc == 1 && krait_fut_ufn1 != 0) {
            return krait_fut_ufn1(krait_fut_a0);
        }
        if (krait_fut_argc == 2 && krait_fut_ufn2 != 0) {
            return krait_fut_ufn2(krait_fut_a0, krait_fut_a1);
        }
        if (krait_fut_argc == 3 && krait_fut_ufn3 != 0) {
            return krait_fut_ufn3(krait_fut_a0, krait_fut_a1, krait_fut_a2);
        }
        if (krait_fut_argc == 4 && krait_fut_ufn4 != 0) {
            return krait_fut_ufn4(krait_fut_a0, krait_fut_a1, krait_fut_a2, krait_fut_a3);
        }
        if (krait_fut_ufn != 0) {
            return krait_fut_ufn();
        }
        return 0;
    }
    if (krait_fut_argc == 1 && krait_fut_fn1 != 0) {
        return (unsigned long)krait_fut_fn1(krait_fut_a0);
    }
    if (krait_fut_argc == 2 && krait_fut_fn2 != 0) {
        return (unsigned long)krait_fut_fn2(krait_fut_a0, krait_fut_a1);
    }
    if (krait_fut_argc == 3 && krait_fut_fn3 != 0) {
        return (unsigned long)krait_fut_fn3(krait_fut_a0, krait_fut_a1, krait_fut_a2);
    }
    if (krait_fut_argc == 4 && krait_fut_fn4 != 0) {
        return (unsigned long)krait_fut_fn4(krait_fut_a0, krait_fut_a1, krait_fut_a2, krait_fut_a3);
    }
    if (krait_fut_fn != 0) {
        return (unsigned long)krait_fut_fn();
    }
    return 0;
}

static void krait_fut_clear(void) {
    krait_fut_fn = 0;
    krait_fut_fn1 = 0;
    krait_fut_fn2 = 0;
    krait_fut_fn3 = 0;
    krait_fut_fn4 = 0;
    krait_fut_ufn = 0;
    krait_fut_ufn1 = 0;
    krait_fut_ufn2 = 0;
    krait_fut_ufn3 = 0;
    krait_fut_ufn4 = 0;
}

static void krait_fut_reset(void) {
    krait_fut_done = 0;
    krait_fut_val = 0;
    krait_fut_pinned = 0;
}

unsigned long krait_future_arm(int (*fn)(void)) {
    if (fn == 0) {
        return 0;
    }
    krait_fut_clear();
    krait_fut_fn = fn;
    krait_fut_argc = 0;
    krait_fut_wide = 0;
    krait_fut_reset();
    return 1;
}

unsigned long krait_future_arm1(int (*fn)(int), int a0) {
    if (fn == 0) {
        return 0;
    }
    krait_fut_clear();
    krait_fut_fn1 = fn;
    krait_fut_argc = 1;
    krait_fut_wide = 0;
    krait_fut_a0 = a0;
    krait_fut_reset();
    return 1;
}

unsigned long krait_future_arm2(int (*fn)(int, int), int a0, int a1) {
    if (fn == 0) {
        return 0;
    }
    krait_fut_clear();
    krait_fut_fn2 = fn;
    krait_fut_argc = 2;
    krait_fut_wide = 0;
    krait_fut_a0 = a0;
    krait_fut_a1 = a1;
    krait_fut_reset();
    return 1;
}

unsigned long krait_future_arm3(int (*fn)(int, int, int), int a0, int a1, int a2) {
    if (fn == 0) {
        return 0;
    }
    krait_fut_clear();
    krait_fut_fn3 = fn;
    krait_fut_argc = 3;
    krait_fut_wide = 0;
    krait_fut_a0 = a0;
    krait_fut_a1 = a1;
    krait_fut_a2 = a2;
    krait_fut_reset();
    return 1;
}

unsigned long krait_future_arm4(int (*fn)(int, int, int, int), int a0, int a1, int a2, int a3) {
    if (fn == 0) {
        return 0;
    }
    krait_fut_clear();
    krait_fut_fn4 = fn;
    krait_fut_argc = 4;
    krait_fut_wide = 0;
    krait_fut_a0 = a0;
    krait_fut_a1 = a1;
    krait_fut_a2 = a2;
    krait_fut_a3 = a3;
    krait_fut_reset();
    return 1;
}

unsigned long krait_future_armu(unsigned long (*fn)(void)) {
    if (fn == 0) {
        return 0;
    }
    krait_fut_clear();
    krait_fut_ufn = fn;
    krait_fut_argc = 0;
    krait_fut_wide = 1;
    krait_fut_reset();
    return 1;
}

unsigned long krait_future_armu1(unsigned long (*fn)(int), int a0) {
    if (fn == 0) {
        return 0;
    }
    krait_fut_clear();
    krait_fut_ufn1 = fn;
    krait_fut_argc = 1;
    krait_fut_wide = 1;
    krait_fut_a0 = a0;
    krait_fut_reset();
    return 1;
}

unsigned long krait_future_armu2(unsigned long (*fn)(int, int), int a0, int a1) {
    if (fn == 0) {
        return 0;
    }
    krait_fut_clear();
    krait_fut_ufn2 = fn;
    krait_fut_argc = 2;
    krait_fut_wide = 1;
    krait_fut_a0 = a0;
    krait_fut_a1 = a1;
    krait_fut_reset();
    return 1;
}

unsigned long krait_future_armu3(unsigned long (*fn)(int, int, int), int a0, int a1, int a2) {
    if (fn == 0) {
        return 0;
    }
    krait_fut_clear();
    krait_fut_ufn3 = fn;
    krait_fut_argc = 3;
    krait_fut_wide = 1;
    krait_fut_a0 = a0;
    krait_fut_a1 = a1;
    krait_fut_a2 = a2;
    krait_fut_reset();
    return 1;
}

unsigned long krait_future_armu4(unsigned long (*fn)(int, int, int, int), int a0, int a1, int a2, int a3) {
    if (fn == 0) {
        return 0;
    }
    krait_fut_clear();
    krait_fut_ufn4 = fn;
    krait_fut_argc = 4;
    krait_fut_wide = 1;
    krait_fut_a0 = a0;
    krait_fut_a1 = a1;
    krait_fut_a2 = a2;
    krait_fut_a3 = a3;
    krait_fut_reset();
    return 1;
}

unsigned long krait_future_pin(unsigned long fut) {
    if (fut == 0) {
        return 0;
    }
    krait_fut_pinned = 1;
    return fut;
}

unsigned long krait_block_on(unsigned long fut) {
    if (fut == 0 || krait_fut_pinned == 0) {
        return 0;
    }
    if (krait_fut_done == 0) {
        krait_fut_val = krait_fut_tramp();
        krait_fut_done = 1;
    }
    return krait_fut_val;
}
