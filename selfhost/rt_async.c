/* Deferred async calls, captured integer, bool, str, and Buf arguments, pinning, and block_on.
 * License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
 */
static unsigned long (*krait_fut_thunk)(void);
static unsigned long krait_fut_a0;
static unsigned long krait_fut_a1;
static unsigned long krait_fut_a2;
static unsigned long krait_fut_a3;
static int krait_fut_done;
static unsigned long krait_fut_val;
static int krait_fut_pinned;

unsigned long krait_future_arg(int i) {
    if (i == 0) {
        return krait_fut_a0;
    }
    if (i == 1) {
        return krait_fut_a1;
    }
    if (i == 2) {
        return krait_fut_a2;
    }
    if (i == 3) {
        return krait_fut_a3;
    }
    return 0;
}

unsigned long krait_future_arm(unsigned long (*thunk)(void), int argc, unsigned long a0, unsigned long a1, unsigned long a2, unsigned long a3) {
    if (thunk == 0 || argc < 0 || argc > 4) {
        return 0;
    }
    krait_fut_thunk = thunk;
    krait_fut_a0 = a0;
    krait_fut_a1 = a1;
    krait_fut_a2 = a2;
    krait_fut_a3 = a3;
    krait_fut_done = 0;
    krait_fut_val = 0;
    krait_fut_pinned = 0;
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
    if (fut == 0 || krait_fut_pinned == 0 || krait_fut_thunk == 0) {
        return 0;
    }
    if (krait_fut_done == 0) {
        krait_fut_val = krait_fut_thunk();
        krait_fut_done = 1;
    }
    return krait_fut_val;
}
