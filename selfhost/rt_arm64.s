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
    // ENOEXEC retries /bin/sh with a PATH-resolved script (execvp fallback).
    // Frame 96 bytes; pid 64, status 72, resolved 80, owned 88. x21=&frame.
    stp x29, x30, [sp, #-96]!
    stp x19, x20, [sp, #16]
    stp x21, x22, [sp, #32]
    stp x23, x24, [sp, #48]
    mov x19, x0
    mov x20, x1
    mov x21, sp
    mov x22, xzr
    str xzr, [sp, #80]
    str xzr, [sp, #88]
    add x0, sp, #64
    mov x1, x19
    mov x2, xzr
    mov x3, xzr
    mov x4, x20
    adrp x5, :got:environ
    ldr x5, [x5, :got_lo12:environ]
    ldr x5, [x5]
    bl posix_spawnp
    cbz w0, .Lspawn_wait
    cmp w0, #8
    b.ne .Lspawn_fail
    bl .Lspawn_enoexec
    cbnz w0, .Lspawn_fail
.Lspawn_wait:
    ldr w0, [x21, #64]
    add x1, x21, #72
    mov w2, wzr
    bl waitpid
    tbz w0, #31, .Lspawn_wait_ok
    bl __errno_location
    ldr w1, [x0]
    cmp w1, #4
    b.eq .Lspawn_wait
    b .Lspawn_fail
.Lspawn_wait_ok:
    ldr w3, [x21, #72]
    and w0, w3, #0x7f
    cbnz w0, .Lspawn_sig
    lsr w0, w3, #8
    and w0, w0, #0xff
    b .Lspawn_done
.Lspawn_sig:
    mov w0, #1
    b .Lspawn_done
.Lspawn_fail:
    mov w0, #127
.Lspawn_done:
    mov w23, w0
    ldr x0, [x21, #80]
    cbz x0, .Lspawn_free_argv
    ldr x1, [x21, #88]
    cbz x1, .Lspawn_free_argv
    bl free
.Lspawn_free_argv:
    mov x0, x22
    cbz x0, .Lspawn_ret
    bl free
.Lspawn_ret:
    mov w0, w23
    ldp x23, x24, [sp, #48]
    ldp x21, x22, [sp, #32]
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #96
    ret

.Lspawn_enoexec:
    stp x29, x30, [sp, #-16]!
    cbz x20, .Leno_fail
    ldr x0, [x20]
    cbz x0, .Leno_fail
    mov x0, x19
    bl .Lhas_slash
    cbz w0, .Leno_resolve
    str x19, [x21, #80]
    str xzr, [x21, #88]
    b .Leno_build
.Leno_resolve:
    mov x0, x19
    bl .Lresolve_path
    cbz x0, .Leno_fail
    str x0, [x21, #80]
    mov x1, #1
    str x1, [x21, #88]
.Leno_build:
    mov x0, x20
    ldr x1, [x21, #80]
    bl .Lbuild_sh_argv
    cbz x0, .Leno_fail
    mov x22, x0
    add x0, x21, #64
    adrp x1, .Lsh_path
    add x1, x1, :lo12:.Lsh_path
    mov x2, xzr
    mov x3, xzr
    mov x4, x22
    adrp x5, :got:environ
    ldr x5, [x5, :got_lo12:environ]
    ldr x5, [x5]
    bl posix_spawn
    ldp x29, x30, [sp], #16
    ret
.Leno_fail:
    mov w0, #127
    ldp x29, x30, [sp], #16
    ret

.Lhas_slash:
    mov w1, wzr
.Lslash_loop:
    ldrb w2, [x0]
    cbz w2, .Lslash_done
    cmp w2, #47
    b.eq .Lslash_yes
    add x0, x0, #1
    b .Lslash_loop
.Lslash_yes:
    mov w1, #1
.Lslash_done:
    mov w0, w1
    ret

.Lstrlen:
    mov x1, xzr
.Lstrlen_loop:
    ldrb w2, [x0, x1]
    cbz w2, .Lstrlen_done
    add x1, x1, #1
    b .Lstrlen_loop
.Lstrlen_done:
    mov x0, x1
    ret

.Lis_exec:
    // access(X_OK) plus openat(O_DIRECTORY=0x4000 / 040000 on aarch64).
    // Only -ENOTDIR (-20) means a non-directory candidate; other errors skip.
    stp x29, x30, [sp, #-32]!
    str x19, [sp, #16]
    mov x19, x0
    mov x1, #1
    bl access
    cbnz w0, .Lis_no
    mov x0, #-100
    mov x1, x19
    mov x2, #0x4000
    mov x3, xzr
    mov x8, #56
    svc #0
    cmp x0, #-20
    b.eq .Lis_yes
    tbnz x0, #63, .Lis_no
    mov x8, #57
    svc #0
.Lis_no:
    mov w0, wzr
    ldr x19, [sp, #16]
    ldp x29, x30, [sp], #32
    ret
.Lis_yes:
    mov w0, #1
    ldr x19, [sp, #16]
    ldp x29, x30, [sp], #32
    ret

.Ljoin:
    // x0=dir, x1=dlen, x2=file -> x0=malloc'd "dir/file" or 0
    stp x29, x30, [sp, #-48]!
    stp x19, x20, [sp, #16]
    stp x21, x22, [sp, #32]
    mov x19, x0
    mov x20, x1
    mov x21, x2
    mov x0, x21
    bl .Lstrlen
    mov x22, x0
    add x0, x20, x22
    add x0, x0, #2
    bl malloc
    cbz x0, .Ljoin_done
    mov x3, x0
    mov x4, xzr
.Ljoin_dir:
    cmp x4, x20
    b.eq .Ljoin_slash
    ldrb w5, [x19, x4]
    strb w5, [x3, x4]
    add x4, x4, #1
    b .Ljoin_dir
.Ljoin_slash:
    mov w5, #47
    strb w5, [x3, x20]
    mov x4, xzr
    add x6, x20, #1
.Ljoin_file:
    ldrb w5, [x21, x4]
    strb w5, [x3, x6]
    cbz w5, .Ljoin_ok
    add x4, x4, #1
    add x6, x6, #1
    b .Ljoin_file
.Ljoin_ok:
    mov x0, x3
.Ljoin_done:
    ldp x21, x22, [sp, #32]
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #48
    ret

.Lresolve_path:
    stp x29, x30, [sp, #-48]!
    stp x19, x20, [sp, #16]
    stp x21, x22, [sp, #32]
    mov x22, x0
    adrp x0, .Lpath_name
    add x0, x0, :lo12:.Lpath_name
    bl getenv
    cbz x0, .Lresolve_def
    ldrb w1, [x0]
    cbnz w1, .Lresolve_walk
.Lresolve_def:
    adrp x0, .Ldef_path
    add x0, x0, :lo12:.Ldef_path
.Lresolve_walk:
    mov x19, x0
.Lresolve_next:
    mov x20, x19
.Lresolve_scan:
    ldrb w1, [x19]
    cbz w1, .Lresolve_comp
    cmp w1, #58
    b.eq .Lresolve_comp
    add x19, x19, #1
    b .Lresolve_scan
.Lresolve_comp:
    sub x21, x19, x20
    cbnz x21, .Lresolve_join
    adrp x0, .Ldot
    add x0, x0, :lo12:.Ldot
    mov x1, #1
    b .Lresolve_mk
.Lresolve_join:
    mov x0, x20
    mov x1, x21
.Lresolve_mk:
    mov x2, x22
    bl .Ljoin
    cbz x0, .Lresolve_fail
    mov x20, x0
    bl .Lis_exec
    cbnz w0, .Lresolve_hit
    mov x0, x20
    bl free
    ldrb w1, [x19]
    cbz w1, .Lresolve_fail
    add x19, x19, #1
    b .Lresolve_next
.Lresolve_hit:
    mov x0, x20
    b .Lresolve_done
.Lresolve_fail:
    mov x0, xzr
.Lresolve_done:
    ldp x21, x22, [sp, #32]
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #48
    ret

.Lbuild_sh_argv:
    stp x29, x30, [sp, #-48]!
    stp x19, x20, [sp, #16]
    str x21, [sp, #32]
    mov x19, x0
    mov x20, x1
    mov x21, xzr
.Largc:
    ldr x2, [x19, x21, lsl #3]
    cbz x2, .Largc_done
    add x21, x21, #1
    b .Largc
.Largc_done:
    add x0, x21, #2
    lsl x0, x0, #3
    bl malloc
    cbz x0, .Lbuild_done
    adrp x2, .Lsh_path
    add x2, x2, :lo12:.Lsh_path
    str x2, [x0]
    str x20, [x0, #8]
    mov x2, #1
.Largv_copy:
    cmp x2, x21
    b.eq .Largv_end
    ldr x3, [x19, x2, lsl #3]
    add x4, x2, #1
    str x3, [x0, x4, lsl #3]
    add x2, x2, #1
    b .Largv_copy
.Largv_end:
    add x2, x21, #1
    str xzr, [x0, x2, lsl #3]
.Lbuild_done:
    ldr x21, [sp, #32]
    ldp x19, x20, [sp, #16]
    ldp x29, x30, [sp], #48
    ret

.section .rodata
.Lsh_path:
    .asciz "/bin/sh"
.Lpath_name:
    .asciz "PATH"
.Ldef_path:
    .asciz "/bin:/usr/bin"
.Ldot:
    .asciz "."

.bss
.align 3
anchor_page:
    .zero 64
