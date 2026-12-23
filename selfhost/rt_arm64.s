// Linux aarch64 layer under selfhost/runtime.kr.
// Memory, mmap, and file descriptors are raw syscalls.
// krait_sys_spawn uses libc posix_spawnp so PATH matches without page-table copy.
// ABI: AAPCS64. Integer args in x0, x1, x2. Results in x0.
// ABI: krait_sys_mmap(len) returns a writable anonymous mapping, or 0 on failure.
// ABI: krait_sys_open(path, linux_flags, mode) uses openat(AT_FDCWD).
// ABI: krait_anchor returns the 64-byte process-global runtime page.
.section .note.GNU-stack,"",@progbits
.text

.globl krait_anchor
krait_anchor:
    adrp x0, anchor_page
    add x0, x0, :lo12:anchor_page
    ret

.globl krait_mem_load_u8
krait_mem_load_u8:
    ldrb w0, [x0]
    ret

.globl krait_mem_store_u8
krait_mem_store_u8:
    strb w1, [x0]
    ret

.globl krait_mem_load_usize
krait_mem_load_usize:
    ldr x0, [x0]
    ret

.globl krait_mem_store_usize
krait_mem_store_usize:
    str x1, [x0]
    ret

.globl krait_sys_mmap
krait_sys_mmap:
    mov x1, x0
    mov x0, xzr
    mov x2, #3
    mov x3, #0x22
    mov x4, #-1
    mov x5, xzr
    mov x8, #222
    svc #0
    tbnz x0, #63, .Lmmap_fail
    ret
.Lmmap_fail:
    mov x0, xzr
    ret

.globl krait_sys_read
krait_sys_read:
    mov x8, #63
    svc #0
    ret

.globl krait_sys_write
krait_sys_write:
    mov x8, #64
    svc #0
    ret

.globl krait_sys_open
krait_sys_open:
    mov x3, x2
    mov x2, x1
    mov x1, x0
    mov x0, #-100
    mov x8, #56
    svc #0
    ret

.globl krait_sys_close
krait_sys_close:
    mov x8, #57
    svc #0
    ret

.globl krait_sys_spawn
krait_sys_spawn:
    // posix_spawnp(&pid, path, NULL, NULL, argv, environ) then waitpid.
    // Frame: 48 bytes keeps 16-byte SP alignment; pid at sp+32, status at sp+40.
    stp x29, x30, [sp, #-48]!
    stp x19, x20, [sp, #16]
    mov x19, x0
    mov x20, x1
    add x0, sp, #32
    mov x1, x19
    mov x2, xzr
    mov x3, xzr
    mov x4, x20
    adrp x5, :got:environ
    ldr x5, [x5, :got_lo12:environ]
    ldr x5, [x5]
    bl posix_spawnp
    cbnz w0, .Lspawn_fail
.Lspawn_wait:
    ldr w0, [sp, #32]
    add x1, sp, #40
    mov w2, wzr
    bl waitpid
    tbz w0, #31, .Lspawn_wait_ok
    bl __errno_location
    ldr w1, [x0]
    cmp w1, #4
    b.eq .Lspawn_wait
    b .Lspawn_fail
.Lspawn_wait_ok:
    ldr w3, [sp, #40]
    and w0, w3, #0x7f
    cbnz w0, .Lspawn_sig
    lsr w0, w3, #8
    and w0, w0, #0xff
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #48
    ret
.Lspawn_sig:
    mov w0, #1
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #48
    ret
.Lspawn_fail:
    mov w0, #127
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #48
    ret

.bss
.align 3
anchor_page:
    .zero 64
