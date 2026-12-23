# Linux x86_64 layer under selfhost/runtime.kr.
# Memory, mmap, and file descriptors are raw syscalls.
# krait_sys_spawn uses libc posix_spawnp so PATH matches without page-table copy.
# ABI: System V AMD64. Integer args in rdi, rsi, rdx. Results in rax.
# ABI: krait_sys_mmap(len) returns a writable anonymous mapping, or 0 on failure.
# ABI: krait_sys_open(path, linux_flags, mode) uses openat(AT_FDCWD).
# ABI: krait_anchor returns the 64-byte process-global runtime page.
.section .note.GNU-stack,"",@progbits
.text

.globl krait_anchor
krait_anchor:
    leaq anchor_page(%rip), %rax
    ret

.globl krait_mem_load_u8
krait_mem_load_u8:
    movzbl (%rdi), %eax
    ret

.globl krait_mem_store_u8
krait_mem_store_u8:
    movb %sil, (%rdi)
    ret

.globl krait_mem_load_usize
krait_mem_load_usize:
    movq (%rdi), %rax
    ret

.globl krait_mem_store_usize
krait_mem_store_usize:
    movq %rsi, (%rdi)
    ret

.globl krait_sys_mmap
krait_sys_mmap:
    movq %rdi, %rsi
    xorl %edi, %edi
    movl $3, %edx
    movl $0x22, %r10d
    movq $-1, %r8
    xorl %r9d, %r9d
    movl $9, %eax
    syscall
    testq %rax, %rax
    js .Lmmap_fail
    ret
.Lmmap_fail:
    xorl %eax, %eax
    ret

.globl krait_sys_read
krait_sys_read:
    xorl %eax, %eax
    syscall
    ret

.globl krait_sys_write
krait_sys_write:
    movl $1, %eax
    syscall
    ret

.globl krait_sys_open
krait_sys_open:
    movq %rdx, %r10
    movq %rsi, %rdx
    movq %rdi, %rsi
    movq $-100, %rdi
    movl $257, %eax
    syscall
    ret

.globl krait_sys_close
krait_sys_close:
    movl $3, %eax
    syscall
    ret

.globl krait_sys_spawn
krait_sys_spawn:
    # posix_spawnp(&pid, path, NULL, NULL, argv, environ) then wait4.
    # ENOEXEC retries /bin/sh with a PATH-resolved script (execvp fallback).
    # Frame: 5 pushes leave rsp≡0; sub $32 keeps 16-byte alignment.
    # Locals: 0=pid, 8=status, 16=resolved, 24=owned flag. r13=&locals.
    pushq %rbx
    pushq %r12
    pushq %r13
    pushq %r14
    pushq %r15
    movq %rdi, %rbx
    movq %rsi, %r12
    xorl %r14d, %r14d
    xorl %r15d, %r15d
    subq $32, %rsp
    movq %rsp, %r13
    movq $0, 16(%r13)
    movq $0, 24(%r13)
    movq %r13, %rdi
    movq %rbx, %rsi
    xorl %edx, %edx
    xorl %ecx, %ecx
    movq %r12, %r8
    movq environ@GOTPCREL(%rip), %rax
    movq (%rax), %r9
    call posix_spawnp@PLT
    testl %eax, %eax
    jz .Lspawn_wait
    cmpl $8, %eax
    jne .Lspawn_fail
    call .Lspawn_enoexec
    testl %eax, %eax
    jnz .Lspawn_fail
.Lspawn_wait:
    movslq (%r13), %rdi
    leaq 8(%r13), %rsi
    xorl %edx, %edx
    xorq %r10, %r10
    movl $61, %eax
    syscall
    cmpq $-4, %rax
    je .Lspawn_wait
    testq %rax, %rax
    js .Lspawn_fail
    movl 8(%r13), %ecx
    movl %ecx, %eax
    andl $0x7f, %eax
    jnz .Lspawn_sig
    movl %ecx, %eax
    shrl $8, %eax
    andl $0xff, %eax
    jmp .Lspawn_done
.Lspawn_sig:
    movl $1, %eax
    jmp .Lspawn_done
.Lspawn_fail:
    movl $127, %eax
.Lspawn_done:
    movq %rax, %r15
    movq 16(%r13), %rdi
    testq %rdi, %rdi
    jz .Lspawn_free_argv
    cmpq $0, 24(%r13)
    je .Lspawn_free_argv
    call free@PLT
.Lspawn_free_argv:
    movq %r14, %rdi
    testq %rdi, %rdi
    jz .Lspawn_ret
    call free@PLT
.Lspawn_ret:
    movq %r15, %rax
    addq $32, %rsp
    popq %r15
    popq %r14
    popq %r13
    popq %r12
    popq %rbx
    ret

# ENOEXEC fallback. r13 is the parent locals pointer; keep it intact.
.Lspawn_enoexec:
    subq $8, %rsp
    testq %r12, %r12
    jz .Leno_fail
    cmpq $0, (%r12)
    je .Leno_fail
    movq %rbx, %rdi
    call .Lhas_slash
    testl %eax, %eax
    jz .Leno_resolve
    movq %rbx, 16(%r13)
    movq $0, 24(%r13)
    jmp .Leno_build
.Leno_resolve:
    movq %rbx, %rdi
    call .Lresolve_path
    testq %rax, %rax
    jz .Leno_fail
    movq %rax, 16(%r13)
    movq $1, 24(%r13)
.Leno_build:
    movq %r12, %rdi
    movq 16(%r13), %rsi
    call .Lbuild_sh_argv
    testq %rax, %rax
    jz .Leno_fail
    movq %rax, %r14
    movq %r13, %rdi
    leaq .Lsh_path(%rip), %rsi
    xorl %edx, %edx
    xorl %ecx, %ecx
    movq %r14, %r8
    movq environ@GOTPCREL(%rip), %rax
    movq (%rax), %r9
    call posix_spawn@PLT
    addq $8, %rsp
    ret
.Leno_fail:
    movl $127, %eax
    addq $8, %rsp
    ret

.Lhas_slash:
    xorl %eax, %eax
.Lslash_loop:
    movb (%rdi), %cl
    testb %cl, %cl
    jz .Lslash_done
    cmpb $47, %cl
    je .Lslash_yes
    incq %rdi
    jmp .Lslash_loop
.Lslash_yes:
    movl $1, %eax
.Lslash_done:
    ret

.Lstrlen:
    xorl %eax, %eax
.Lstrlen_loop:
    cmpb $0, (%rdi,%rax)
    je .Lstrlen_done
    incq %rax
    jmp .Lstrlen_loop
.Lstrlen_done:
    ret

.Lis_exec:
    # access(X_OK) plus openat(O_DIRECTORY); skip dirs and non-executables.
    # Linux x86_64 O_DIRECTORY=0x10000 (0200000); aarch64 uses 0x4000 (040000).
    # Only -ENOTDIR (-20) means a non-directory candidate; other errors skip.
    pushq %rbx
    movq %rdi, %rbx
    movl $1, %esi
    call access@PLT
    testl %eax, %eax
    jnz .Lis_no
    movq $-100, %rdi
    movq %rbx, %rsi
    movl $0x10000, %edx
    xorl %r10d, %r10d
    movl $257, %eax
    syscall
    cmpq $-20, %rax
    je .Lis_yes
    testq %rax, %rax
    js .Lis_no
    movq %rax, %rdi
    movl $3, %eax
    syscall
.Lis_no:
    xorl %eax, %eax
    popq %rbx
    ret
.Lis_yes:
    movl $1, %eax
    popq %rbx
    ret

.Ljoin:
    # rdi=dir, rsi=dlen, rdx=file -> rax=malloc'd "dir/file" or 0
    pushq %rbx
    pushq %r12
    pushq %r14
    pushq %r15
    subq $8, %rsp
    movq %rdi, %rbx
    movq %rsi, %r12
    movq %rdx, %r15
    movq %r15, %rdi
    call .Lstrlen
    movq %rax, %r14
    leaq 2(%r12,%r14), %rdi
    call malloc@PLT
    testq %rax, %rax
    jz .Ljoin_done
    movq %rax, %r8
    xorq %rcx, %rcx
.Ljoin_dir:
    cmpq %r12, %rcx
    je .Ljoin_slash
    movb (%rbx,%rcx), %dl
    movb %dl, (%r8,%rcx)
    incq %rcx
    jmp .Ljoin_dir
.Ljoin_slash:
    movb $47, (%r8,%r12)
    xorq %rcx, %rcx
    leaq 1(%r12), %r9
.Ljoin_file:
    movb (%r15,%rcx), %dl
    movb %dl, (%r8,%r9)
    testb %dl, %dl
    jz .Ljoin_ok
    incq %rcx
    incq %r9
    jmp .Ljoin_file
.Ljoin_ok:
    movq %r8, %rax
.Ljoin_done:
    addq $8, %rsp
    popq %r15
    popq %r14
    popq %r12
    popq %rbx
    ret

.Lresolve_path:
    # Walk PATH (empty components -> "."); default "/bin:/usr/bin".
    pushq %rbx
    pushq %r12
    pushq %r14
    pushq %r15
    subq $8, %rsp
    movq %rdi, %r14
    leaq .Lpath_name(%rip), %rdi
    call getenv@PLT
    testq %rax, %rax
    jz .Lresolve_def
    cmpb $0, (%rax)
    jne .Lresolve_walk
.Lresolve_def:
    leaq .Ldef_path(%rip), %rax
.Lresolve_walk:
    movq %rax, %rbx
.Lresolve_next:
    movq %rbx, %r12
.Lresolve_scan:
    movb (%rbx), %al
    testb %al, %al
    jz .Lresolve_comp
    cmpb $58, %al
    je .Lresolve_comp
    incq %rbx
    jmp .Lresolve_scan
.Lresolve_comp:
    movq %rbx, %r15
    subq %r12, %r15
    testq %r15, %r15
    jnz .Lresolve_join
    leaq .Ldot(%rip), %rdi
    movl $1, %esi
    jmp .Lresolve_mk
.Lresolve_join:
    movq %r12, %rdi
    movq %r15, %rsi
.Lresolve_mk:
    movq %r14, %rdx
    call .Ljoin
    testq %rax, %rax
    jz .Lresolve_fail
    movq %rax, %r12
    movq %r12, %rdi
    call .Lis_exec
    testl %eax, %eax
    jnz .Lresolve_hit
    movq %r12, %rdi
    call free@PLT
    cmpb $0, (%rbx)
    je .Lresolve_fail
    incq %rbx
    jmp .Lresolve_next
.Lresolve_hit:
    movq %r12, %rax
    jmp .Lresolve_done
.Lresolve_fail:
    xorl %eax, %eax
.Lresolve_done:
    addq $8, %rsp
    popq %r15
    popq %r14
    popq %r12
    popq %rbx
    ret

.Lbuild_sh_argv:
    # rdi=argv, rsi=script -> rax=malloc'd ["/bin/sh", script, argv[1]..., NULL]
    pushq %rbx
    pushq %r12
    pushq %r15
    movq %rdi, %rbx
    movq %rsi, %r12
    xorq %r15, %r15
.Largc:
    cmpq $0, (%rbx,%r15,8)
    je .Largc_done
    incq %r15
    jmp .Largc
.Largc_done:
    leaq 2(%r15), %rdi
    shlq $3, %rdi
    call malloc@PLT
    testq %rax, %rax
    jz .Lbuild_done
    leaq .Lsh_path(%rip), %rcx
    movq %rcx, (%rax)
    movq %r12, 8(%rax)
    movq $1, %rcx
.Largv_copy:
    cmpq %r15, %rcx
    je .Largv_end
    movq (%rbx,%rcx,8), %rdx
    movq %rdx, 8(%rax,%rcx,8)
    incq %rcx
    jmp .Largv_copy
.Largv_end:
    movq $0, 8(%rax,%r15,8)
.Lbuild_done:
    popq %r15
    popq %r12
    popq %rbx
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
.align 8
anchor_page:
    .zero 64
