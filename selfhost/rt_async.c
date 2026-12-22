/* Deferred async calls, captured integer, bool, float, enum, unit, raw pointer, struct, str, and Buf arguments, pinning, and block_on.
 * License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
 */

#include <stdlib.h>
#include <string.h>

unsigned long krait_f32_bits(float x) {
    union { float f; unsigned int u; } v;
    v.f = x;
    return (unsigned long)v.u;
}

float krait_f32_from(unsigned long x) {
    union { float f; unsigned int u; } v;
    v.u = (unsigned int)x;
    return v.f;
}

unsigned long krait_f64_bits(double x) {
    union { double d; unsigned long u; } v;
    v.d = x;
    return v.u;
}

double krait_f64_from(unsigned long x) {
    union { double d; unsigned long u; } v;
    v.u = x;
    return v.d;
}
static unsigned long (*krait_fut_thunk)(void);
static unsigned long krait_fut_a0;
static unsigned long krait_fut_a1;
static unsigned long krait_fut_a2;
static unsigned long krait_fut_a3;
static int krait_fut_done;
static unsigned long krait_fut_val;
static int krait_fut_pinned;
static unsigned long krait_fut_len;
static unsigned long krait_slice_ret_n;
static int krait_box_pending[4];
static int krait_box_live[4];
static void *krait_res_box;

static unsigned long krait_box_slot(int i) {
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

static void krait_free_boxes(void) {
    int i;
    for (i = 0; i < 4; i++) {
        if (krait_box_live[i] != 0) {
            free((void *)krait_box_slot(i));
            krait_box_live[i] = 0;
        }
    }
    if (krait_res_box != 0) {
        free(krait_res_box);
        krait_res_box = 0;
    }
}

void krait_future_mark_box(int i) {
    if (i >= 0 && i < 4) {
        krait_box_pending[i] = 1;
    }
}

unsigned long krait_async_box(void *src, unsigned long n) {
    unsigned long sz = n == 0 ? 1 : n;
    void *p = malloc((size_t)sz);
    if (p == 0) {
        return 0;
    }
    if (src != 0 && n != 0) {
        memcpy(p, src, (size_t)n);
    }
    return (unsigned long)p;
}

unsigned long krait_async_keep(unsigned long p) {
    if (krait_res_box != 0) {
        free(krait_res_box);
    }
    krait_res_box = (void *)p;
    return p;
}

void krait_future_set_len(unsigned long n) {
    krait_fut_len = n;
}

void krait_set_slice_ret_len(unsigned long n) {
    krait_slice_ret_n = n;
}

unsigned long krait_slice_ret_len(void) {
    return krait_slice_ret_n;
}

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
    int i;
    if (thunk == 0 || argc < 0 || argc > 4) {
        return 0;
    }
    krait_free_boxes();
    for (i = 0; i < 4; i++) {
        krait_box_live[i] = krait_box_pending[i];
        krait_box_pending[i] = 0;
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
        krait_slice_ret_n = krait_fut_len;
    }
    return krait_fut_val;
}
