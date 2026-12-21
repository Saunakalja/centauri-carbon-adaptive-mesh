/* Two code caves in unused zero areas of .rodata (R+X segment) of OC 0.3.0 /app/app.
 * Cave A 0x391fa0..0x392590 and cave B 0x392750..0x392de0. OC's own patch code
 * occupies 0x391ec0..0x391f98 and 0x3925a0..0x392744; both are left untouched. */
ENTRY(h1_stub)

ADAPTIVE_STATE = 0x0042ce90;   /* new bss, program header MemSiz extended */

orig_1051fc = 0x001051fc;
orig_104fa8 = 0x00104fa8;
orig_1050e4 = 0x001050e4;
orig_f9798  = 0x000f9798;
orig_1045c4 = 0x001045c4;
orig_10457c = 0x0010457c;
orig_104468 = 0x00104468;
orig_10463c = 0x0010463c;

MEMORY {
    CAVE_A (rx) : ORIGIN = 0x00391fa0, LENGTH = 0x5f0
    CAVE_B (rx) : ORIGIN = 0x00392750, LENGTH = 0x690
}

SECTIONS
{
    .cave_a : {
        *(.text.stubs)
        *(EXCLUDE_FILE(*stubs.o) .text.adaptive_h1 .text.adaptive_h3 .text.adaptive_table_error)
        *(.text.get_param .text.str_eq .text.stop_print .text.parse_pair .text.parse_num)
        *(.text.parse_count .text.read_vec2 .text.write_vec2 .text.str_free .text.is_finite)
    } > CAVE_A
    .cave_b : {
        *(.text.adaptive_h2b .text.compute_area)
        *(.text .text.*)
        *(.rodata .rodata.*)
    } > CAVE_B
    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) *(.data*) *(.bss*) }
}
