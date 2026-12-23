# Linux x86_64 layer under selfhost/runtime.kr.
# Memory, mmap, and file descriptors are raw syscalls.
# krait_sys_spawn uses libc fork and execvpe so PATH matches the host runtime.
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
    pushq %rbx
    pushq %r12
    movq %rdi, %rbx
    movq %rsi, %r12
    movl $57, %eax
    syscall
    testq %rax, %rax
    js .Lspawn_fail
    jz .Lspawn_child
    subq $16, %rsp
    movq %rax, %rdi
    movq %rsp, %rsi
    xorl %edx, %edx
    xorq %r10, %r10
    movl $61, %eax
    syscall
    movl (%rsp), %ecx
    addq $16, %rsp
    testq %rax, %rax
    js .Lspawn_fail
    movl %ecx, %eax
    andl $0x7f, %eax
    jnz .Lspawn_sig
    movl %ecx, %eax
    shrl $8, %eax
    andl $0xff, %eax
    popq %r12
    popq %rbx
    ret
.Lspawn_sig:
    movl $1, %eax
    popq %r12
    popq %rbx
    ret
.Lspawn_fail:
    movl $127, %eax
    popq %r12
    popq %rbx
    ret
.Lspawn_child:
    subq $8, %rsp
    movq %rbx, %rdi
    movq %r12, %rsi
    movq environ(%rip), %rdx
    call execvpe@PLT
    movl $127, %edi
    movl $60, %eax
    syscall

.bss
.align 8
anchor_page:
    .zero 64
