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
    # Stack: entry rsp≡8; two pushes -> ≡8; sub $24 -> ≡0 before call.
    # Locals at 0(%rsp)=pid (pid_t), 8(%rsp)=status (int).
    pushq %rbx
    pushq %r12
    movq %rdi, %rbx
    movq %rsi, %r12
    subq $24, %rsp
    leaq (%rsp), %rdi
    movq %rbx, %rsi
    xorl %edx, %edx
    xorl %ecx, %ecx
    movq %r12, %r8
    movq environ@GOTPCREL(%rip), %rax
    movq (%rax), %r9
    call posix_spawnp@PLT
    testl %eax, %eax
    jnz .Lspawn_fail
.Lspawn_wait:
    movslq (%rsp), %rdi
    leaq 8(%rsp), %rsi
    xorl %edx, %edx
    xorq %r10, %r10
    movl $61, %eax
    syscall
    cmpq $-4, %rax
    je .Lspawn_wait
    testq %rax, %rax
    js .Lspawn_fail
    movl 8(%rsp), %ecx
    movl %ecx, %eax
    andl $0x7f, %eax
    jnz .Lspawn_sig
    movl %ecx, %eax
    shrl $8, %eax
    andl $0xff, %eax
    addq $24, %rsp
    popq %r12
    popq %rbx
    ret
.Lspawn_sig:
    movl $1, %eax
    addq $24, %rsp
    popq %r12
    popq %rbx
    ret
.Lspawn_fail:
    movl $127, %eax
    addq $24, %rsp
    popq %r12
    popq %rbx
    ret

.bss
.align 8
anchor_page:
    .zero 64
