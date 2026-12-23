// Linux aarch64 layer under selfhost/runtime.kr.
// Memory, mmap, and file descriptors are raw syscalls.
// krait_sys_spawn uses libc fork and execvpe so PATH matches the host runtime.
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
    stp x29, x30, [sp, #-32]!
    stp x19, x20, [sp, #16]
    mov x19, x0
    mov x20, x1
    bl fork
    cbz x0, .Lspawn_child
    tbnz x0, #63, .Lspawn_fail
    sub sp, sp, #16
    mov x1, sp
    mov w2, wzr
    bl waitpid
    ldr w3, [sp]
    add sp, sp, #16
    cmp w0, #0
    b.lt .Lspawn_fail
    and w0, w3, #0x7f
    cbnz w0, .Lspawn_sig
    lsr w0, w3, #8
    and w0, w0, #0xff
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #32
    ret
.Lspawn_sig:
    mov w0, #1
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #32
    ret
.Lspawn_fail:
    mov w0, #127
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #32
    ret
.Lspawn_child:
    mov x0, x19
    mov x1, x20
    adrp x2, environ
    ldr x2, [x2, :lo12:environ]
    bl execvpe
    mov w0, #127
    bl _exit

.bss
.align 3
anchor_page:
    .zero 64
