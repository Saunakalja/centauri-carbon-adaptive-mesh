/*
 * Hook stubs for the adaptive bed mesh patch (OC v0.3.0 /app/app).
 * Each hook site in the original code is replaced by one branch instruction
 * (see patch.py). The stubs run the replaced instruction themselves and
 * branch back. Hooks sit at function entry, at a call site, or right after
 * a call, so caller-saved registers are not live there; r0-r3, ip and lr
 * are still saved around every C call.
 */
    .syntax unified
    .arm
    .section .text.stubs, "ax"

    .global h1_stub
    .global h2a_stub
    .global h2b_stub
    .global h3_stub
    .global h4x_stub
    .global h4y_stub

/* H1 at 0x1051f8 (was: push {r4-r11, lr}), entry of cmd_BED_MESH_CALIBRATE(this=r0, gcmd=r1) */
h1_stub:
    push    {r0-r3, ip, lr}
    bl      adaptive_h1
    cmp     r0, #0
    pop     {r0-r3, ip, lr}
    bxne    lr                          @ aborted: return from cmd_BED_MESH_CALIBRATE
    push    {r4, r5, r6, r7, r8, r9, sl, fp, lr}
    b       orig_1051fc

/* H2a at 0x1050dc (was: cmp r6, #0), followed by bne 0x104fa8 */
h2a_stub:
    cmp     r6, #0
    bne     orig_104fa8                 @ original: parameters changed -> update path
    movw    ip, #:lower16:ADAPTIVE_STATE
    movt    ip, #:upper16:ADAPTIVE_STATE
    ldr     ip, [ip]                    @ state.flag
    cmp     ip, #0
    bne     orig_104fa8                 @ adaptive -> update path
    b       orig_1050e4                 @ original else path

/* H2b at 0x104fac (was: bl _verify_algorithm 0xf9798), r0 = this */
h2b_stub:
    push    {r0-r3, ip, lr}
    bl      adaptive_h2b
    pop     {r0-r3, ip, lr}
    b       orig_f9798                  @ tail call, returns to 0x104fb0

/* H3 at 0x104578 (was: ldr r3, [fp, #196]) in probe_finalize after set_mesh */
h3_stub:
    push    {r0-r3, ip, lr}
    bl      adaptive_h3
    cmp     r0, #0
    pop     {r0-r3, ip, lr}
    bne     orig_1045c4                 @ adaptive: skip save_profile
    ldr     r3, [fp, #196]
    b       orig_10457c

/* H4x at 0x104464 (was: movw r1, #0xe80) right after printf("invalid x-axis table length") */
h4x_stub:
    push    {r0-r3, ip, lr}
    bl      adaptive_table_error
    pop     {r0-r3, ip, lr}
h4x_resume:
    movw    r1, #0xe80
    b       orig_104468

/* H4y at 0x104638 (was: ldr r1, [sp, #132]) right after printf("Invalid y-axis table length") */
h4y_stub:
    push    {r0-r3, ip, lr}
    bl      adaptive_table_error
    cmp     r0, #0
    pop     {r0-r3, ip, lr}
    bne     1f
    ldr     r1, [sp, #132]
    b       orig_10463c
1:  mov     r0, #0
    str     r0, [sp, #232]              @ no row copy is alive here: mark it empty for the cleanup
    b       h4x_resume                  @ same exit as the x-axis error: return "" without a mesh
