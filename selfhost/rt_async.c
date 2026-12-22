/* Deferred async calls, pinning, and block_on.
 * License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
 */
static int (*krait_fut_fn)(void);
static int krait_fut_done;
static int krait_fut_val;
static int krait_fut_pinned;

unsigned long krait_future_arm(int (*fn)(void)) {
    if (fn == 0) {
        return 0;
    }
    krait_fut_fn = fn;
    krait_fut_done = 0;
    krait_fut_val = 0;
    krait_fut_pinned = 0;
    return 1;
}

unsigned long krait_future_pin(unsigned long fut) {
    if (fut == 0 || krait_fut_fn == 0) {
        return 0;
    }
    krait_fut_pinned = 1;
    return fut;
}

int krait_block_on(unsigned long fut) {
    if (fut == 0 || krait_fut_fn == 0 || krait_fut_pinned == 0) {
        return 0;
    }
    if (krait_fut_done == 0) {
        krait_fut_val = krait_fut_fn();
        krait_fut_done = 1;
    }
    return krait_fut_val;
}
