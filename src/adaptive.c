/*
 * Adaptive bed mesh for OpenCentauri v0.3.0 /app/app (Elegoo Centauri Carbon, fw 1.1.40)
 *
 * Adds an optional parameter ADAPTIVE=1 to BED_MESH_CALIBRATE:
 *   BED_MESH_CALIBRATE ADAPTIVE=1 MESH_MIN=x0,y0 MESH_MAX=x1,y1 PROBE_COUNT=nx,ny
 * The mesh is probed fresh, only over the given area (clamped to the [bed_mesh]
 * mesh_min/mesh_max of the printer), with N x N points, N = max(nx,ny) clamped 3..6,
 * lagrange interpolation and mesh_pps 6,6 (same as the stock 6x6 secondary mesh).
 * METHOD=fast is ignored for adaptive runs, and the result is NOT saved to a profile.
 * Without ADAPTIVE (or ADAPTIVE=0) nothing changes.
 *
 * This file is compiled freestanding into a code cave of the existing binary.
 * It only calls functions that already exist in the binary, by absolute address.
 * All addresses below are verified against /app/app sha256 515d4d42...
 */

typedef unsigned int u32;

/* ---- functions in /app/app (OC 0.3.0) ---- */
#define A_GET_STRING      0x00044940u /* std::string GCodeCommand::get_string(std::string name, std::string def) */
#define A_STR_FROM_CSTR   0x000f8708u /* construct std::string from const char* (this, cstr)                    */
#define A_OP_DELETE       0x00019d1cu /* operator delete(void*)            @plt                                 */
#define A_PRINTER_INST    0x0004b730u /* Printer::GetInstance()                                                 */
#define A_INVOKE_SHUTDOWN 0x00055184u /* Printer::invoke_shutdown(std::string) - same stop as probe errors        */
#define A_PROBE_CB_TABLE  0x003e59dcu /* probe_state_callback[16] (UI notifications)                            */
#define A_LOG             0x0026b9c8u /* app log (tag, level, file, line, fmt, ...): stdout + /board-resource log */

/* ---- new state, in the extended .bss (program header MemSiz grows) ---- */
#define A_STATE           0x0042ce90u

/* ---- BedMeshCalibrate field offsets (verified from update_config 0x104bbc,
 *      _generate_points 0x102304, probe_finalize 0x103698) ---- */
#define BMC_ORIG_RADIUS    16   /* double  m_orig_config.radius          */
#define BMC_ORIG_MESH_MIN  48   /* vector<double> m_orig_config.mesh_min */
#define BMC_ORIG_MESH_MAX  60   /* vector<double> m_orig_config.mesh_max */
#define BMC_RADIUS        112   /* double  m_radius                      */
#define BMC_MESH_MIN      132   /* vector<double> m_mesh_min  (used by _generate_points) */
#define BMC_MESH_MAX      144   /* vector<double> m_mesh_max                              */
#define BMC_RRI           156   /* int m_relative_reference_index        */
#define BMC_PROBE_HELPER  224   /* ProbePointsHelper*                    */
#define BMC_CFG_RRI       276   /* int m_mesh_config.rri                 */
#define BMC_CFG_MESH_MIN  280   /* vector<double> m_mesh_config.mesh_min */
#define BMC_CFG_MESH_MAX  292   /* vector<double> m_mesh_config.mesh_max */
#define BMC_CFG_XCOUNT    304   /* int m_mesh_config.x_count             */
#define BMC_CFG_YCOUNT    308   /* int m_mesh_config.y_count             */
#define BMC_CFG_XPPS      312   /* int m_mesh_config.mesh_x_pps          */
#define BMC_CFG_YPPS      316   /* int m_mesh_config.mesh_y_pps          */
#define BMC_CFG_ALGO      320   /* std::string m_mesh_config.algo        */
#define PPH_FAST_Z_BEGIN   68   /* ProbePointsHelper::m_last_fast_probe_points_z (vector<double>) */
#define PPH_FAST_Z_END     72

#define N_MIN 3
#define N_MAX 6
#define MIN_SPACING_MM 5.0
#define PPS 6
#define UI_BEDMESH_PROBE_EXCEPTION 2   /* same UI notification as a bed mesh probe error */

/* libstdc++ (cxx11 ABI) std::string layout */
struct sstr {
    char *p;
    u32 len;
    union { char buf[16]; u32 cap; } u;
};

struct probe_data { int state; double value; };

struct adaptive_state {
    u32 flag;           /* 1 = an adaptive BED_MESH_CALIBRATE is in progress */
    u32 n;              /* points per axis                                 */
    double req_min[2];  /* MESH_MIN as given                               */
    double req_max[2];  /* MESH_MAX as given                               */
};

#define ST ((volatile struct adaptive_state *)A_STATE)

typedef void (*fn_str_from_cstr)(struct sstr *, const char *);
typedef void (*fn_get_string)(struct sstr *, void *, struct sstr *, struct sstr *);
typedef void (*fn_delete)(void *);
typedef void *(*fn_printer_inst)(void);
typedef void (*fn_invoke_shutdown)(void *, struct sstr *);
typedef void (*fn_probe_cb)(struct probe_data);
typedef void (*fn_log)(const char *, int, const char *, int, const char *, ...);

#define LOG_ERROR 2
#define LOG_INFO 4
/* same logger as the firmware's own LOG_E/LOG_I */
#define LOG(level, ...) ((fn_log)A_LOG)("bed_mesh", level, "adaptive", __LINE__, __VA_ARGS__)

#define FIELD(obj, off, type) (*(type *)((char *)(obj) + (off)))

static int is_finite(double x) { return x == x && (x - x) == 0.0; }

static void str_free(struct sstr *s)
{
    if (s->p != s->u.buf)
        ((fn_delete)A_OP_DELETE)(s->p);
}

/* Read a G-code parameter. Returns 1 = found (copied into out), 0 = absent, -1 = too long. */
static int get_param(void *gcmd, const char *name, char *out, u32 outsz)
{
    struct sstr nm, def, res;
    u32 i;
    int ret;

    ((fn_str_from_cstr)A_STR_FROM_CSTR)(&nm, name);
    ((fn_str_from_cstr)A_STR_FROM_CSTR)(&def, "\x01"); /* sentinel that cannot appear in G-code */
    ((fn_get_string)A_GET_STRING)(&res, gcmd, &nm, &def);

    if (res.len == 1 && res.p[0] == '\x01') {
        ret = 0;
    } else if (res.len + 1 > outsz) {
        ret = -1;
    } else {
        for (i = 0; i < res.len; i++)
            out[i] = res.p[i];
        out[res.len] = 0;
        ret = 1;
    }
    str_free(&res);
    str_free(&def);
    str_free(&nm);
    return ret;
}

static int str_eq(const char *a, const char *b)
{
    while (*a && *a == *b) {
        a++;
        b++;
    }
    return *a == *b;
}

/* Strict decimal number: [+-]digits[.digits] or [+-].digits, no exponent, no nan/inf.
 * At most 6 integer digits. Returns pointer after the number, or 0 on error. */
static const char *parse_num(const char *s, double *out)
{
    int neg = 0, idig = 0, fdig = 0;
    double v = 0.0, scale = 1.0;

    if (*s == '+' || *s == '-') {
        neg = (*s == '-');
        s++;
    }
    while (*s >= '0' && *s <= '9') {
        if (++idig > 6)
            return 0;
        v = v * 10.0 + (double)(*s - '0');
        s++;
    }
    if (*s == '.') {
        s++;
        while (*s >= '0' && *s <= '9') {
            if (fdig < 9) { /* further digits are below 1 nm and ignored */
                v = v * 10.0 + (double)(*s - '0');
                scale *= 10.0;
            }
            fdig++;
            s++;
        }
    }
    if (idig + fdig == 0)
        return 0;
    v = v / scale;
    *out = neg ? -v : v;
    return s;
}

/* "x,y" -> two finite numbers */
static int parse_pair(const char *s, double *out)
{
    s = parse_num(s, &out[0]);
    if (!s || *s != ',')
        return 0;
    s = parse_num(s + 1, &out[1]);
    if (!s || *s != 0)
        return 0;
    return is_finite(out[0]) && is_finite(out[1]);
}

/* "n" or "n,m" -> max(n,m); integers 0..99 */
static int parse_count(const char *s, int *n)
{
    int v[2] = {0, 0}, k = 0, d;

    for (;;) {
        d = 0;
        while (*s >= '0' && *s <= '9') {
            if (++d > 2)
                return 0;
            v[k] = v[k] * 10 + (*s - '0');
            s++;
        }
        if (d == 0)
            return 0;
        if (*s == 0)
            break;
        if (*s != ',' || k == 1)
            return 0;
        k = 1;
        s++;
    }
    *n = v[0] > v[1] ? v[0] : v[1];
    return 1;
}

/* vector<double> with exactly two finite elements */
static int read_vec2(void *obj, int off, double *out)
{
    double *b = FIELD(obj, off, double *);
    double *e = FIELD(obj, off + 4, double *);

    if (!b || (char *)e - (char *)b != 16)
        return 0;
    out[0] = b[0];
    out[1] = b[1];
    return is_finite(out[0]) && is_finite(out[1]);
}

static int write_vec2(void *obj, int off, const double *in)
{
    double *b = FIELD(obj, off, double *);
    double *e = FIELD(obj, off + 4, double *);

    if (!b || (char *)e - (char *)b != 16)
        return 0;
    b[0] = in[0];
    b[1] = in[1];
    return 1;
}

#define AREA_CLAMPED 1
#define AREA_WIDENED 2

/* Final probe area: requested area clamped to the printer limits, and widened around
 * its centre (inside the limits) if a side is shorter than (n-1) * 5 mm.
 * Returns -1 if the limits themselves are unusable. */
static int compute_area(const volatile double *rmin, const volatile double *rmax, int n,
                        const double *lmin, const double *lmax, double *amin, double *amax)
{
    int a, info = 0;
    double need = (double)(n - 1) * MIN_SPACING_MM;

    for (a = 0; a < 2; a++) {
        double lo = rmin[a], hi = rmax[a], c;

        if (!(lmin[a] < lmax[a]) || lmax[a] - lmin[a] < need)
            return -1;
        if (lo < lmin[a]) { lo = lmin[a]; info |= AREA_CLAMPED; }
        if (lo > lmax[a]) { lo = lmax[a]; info |= AREA_CLAMPED; }
        if (hi > lmax[a]) { hi = lmax[a]; info |= AREA_CLAMPED; }
        if (hi < lmin[a]) { hi = lmin[a]; info |= AREA_CLAMPED; }
        if (hi - lo < need) {
            c = (lo + hi) * 0.5;
            lo = c - need * 0.5;
            hi = c + need * 0.5;
            if (lo < lmin[a]) { hi += lmin[a] - lo; lo = lmin[a]; }
            if (hi > lmax[a]) { lo -= hi - lmax[a]; hi = lmax[a]; }
            info |= AREA_WIDENED;
        }
        amin[a] = lo;
        amax[a] = hi;
    }
    return info;
}

/* Stop the print the same way a bed mesh probe error does (ProbePointsHelper::start_probe):
 * Printer::invoke_shutdown() + UI notification CMD_BEDMESH_PROBE_EXCEPTION. */
static void stop_print(const char *why)
{
    struct sstr empty;
    struct probe_data pd;
    fn_probe_cb *cb = (fn_probe_cb *)A_PROBE_CB_TABLE;
    void *printer;
    int i;

    ST->flag = 0;
    LOG(LOG_ERROR, "ADAPTIVE error: %s - stopping\n", why);
    printer = ((fn_printer_inst)A_PRINTER_INST)();
    empty.p = empty.u.buf;
    empty.len = 0;
    empty.u.buf[0] = 0;
    ((fn_invoke_shutdown)A_INVOKE_SHUTDOWN)(printer, &empty);
    pd.state = UI_BEDMESH_PROBE_EXCEPTION;
    pd.value = 0.0;
    for (i = 0; i < 16; i++)
        if (cb[i])
            cb[i](pd);
}

/* H1: entry of BedMeshCalibrate::cmd_BED_MESH_CALIBRATE.
 * Returns 0 = run the original command, 1 = command aborted (print stopped). */
int adaptive_h1(void *self, void *gcmd)
{
    char v[64];
    double rmin[2], rmax[2], lmin[2], lmax[2], amin[2], amax[2];
    int r, n;

    ST->flag = 0;

    r = get_param(gcmd, "ADAPTIVE", v, sizeof v);
    if (r == 0)
        return 0;
    if (r > 0 && str_eq(v, "0"))
        return 0;
    if (r < 0 || !str_eq(v, "1")) {
        stop_print("ADAPTIVE must be 0 or 1");
        return 1;
    }
    if (FIELD(self, BMC_ORIG_RADIUS, double) != 0.0) {
        stop_print("round beds are not supported");
        return 1;
    }

    r = get_param(gcmd, "MESH_MIN", v, sizeof v);
    if (r <= 0 || !parse_pair(v, rmin)) {
        stop_print(r == 0 ? "MESH_MIN missing" : "MESH_MIN is not x,y");
        return 1;
    }
    r = get_param(gcmd, "MESH_MAX", v, sizeof v);
    if (r <= 0 || !parse_pair(v, rmax)) {
        stop_print(r == 0 ? "MESH_MAX missing" : "MESH_MAX is not x,y");
        return 1;
    }
    r = get_param(gcmd, "PROBE_COUNT", v, sizeof v);
    if (r <= 0 || !parse_count(v, &n)) {
        stop_print(r == 0 ? "PROBE_COUNT missing" : "PROBE_COUNT is not n or n,m");
        return 1;
    }
    if (!(rmin[0] < rmax[0]) || !(rmin[1] < rmax[1])) {
        stop_print("MESH_MIN must be smaller than MESH_MAX");
        return 1;
    }
    if (n < N_MIN)
        n = N_MIN;
    if (n > N_MAX)
        n = N_MAX;

    /* check now (before anything moves) that the printer limits are usable */
    if (!read_vec2(self, BMC_ORIG_MESH_MIN, lmin) || !read_vec2(self, BMC_ORIG_MESH_MAX, lmax) ||
        compute_area(rmin, rmax, n, lmin, lmax, amin, amax) < 0) {
        stop_print("[bed_mesh] mesh_min/mesh_max unusable");
        return 1;
    }

    ST->req_min[0] = rmin[0];
    ST->req_min[1] = rmin[1];
    ST->req_max[0] = rmax[0];
    ST->req_max[1] = rmax[1];
    ST->n = (u32)n;
    ST->flag = 1;
    LOG(LOG_INFO, "ADAPTIVE=1 requested X %.3f..%.3f Y %.3f..%.3f, %dx%d\n",
           rmin[0], rmax[0], rmin[1], rmax[1], n, n);
    return 0;
}

/* H2b: in update_config just before _verify_algorithm/_generate_points.
 * The fields have just been reset from the printer config; overwrite them for the adaptive area. */
void adaptive_h2b(void *self)
{
    double lmin[2], lmax[2], amin[2], amax[2];
    struct sstr *algo;
    char *helper;
    u32 cap;
    int info, n;
    double rmin[2], rmax[2];

    if (!ST->flag)
        return;
    n = (int)ST->n;
    rmin[0] = ST->req_min[0];
    rmin[1] = ST->req_min[1];
    rmax[0] = ST->req_max[0];
    rmax[1] = ST->req_max[1];

    algo = &FIELD(self, BMC_CFG_ALGO, struct sstr);
    cap = (algo->p == algo->u.buf) ? 15 : algo->u.cap;

    if (n < N_MIN || n > N_MAX || FIELD(self, BMC_RADIUS, double) != 0.0 ||
        !read_vec2(self, BMC_MESH_MIN, lmin) || !read_vec2(self, BMC_MESH_MAX, lmax) ||
        (info = compute_area(rmin, rmax, n, lmin, lmax, amin, amax)) < 0 || cap < 8 ||
        !write_vec2(self, BMC_CFG_MESH_MIN, amin) || !write_vec2(self, BMC_CFG_MESH_MAX, amax) ||
        !write_vec2(self, BMC_MESH_MIN, amin) || !write_vec2(self, BMC_MESH_MAX, amax)) {
        stop_print("internal check failed in update_config");
        return;
    }

    FIELD(self, BMC_CFG_XCOUNT, int) = n;
    FIELD(self, BMC_CFG_YCOUNT, int) = n;
    FIELD(self, BMC_CFG_XPPS, int) = PPS;
    FIELD(self, BMC_CFG_YPPS, int) = PPS;
    FIELD(self, BMC_RRI, int) = 0;
    FIELD(self, BMC_CFG_RRI, int) = 0;
    algo->p[0] = 'l';
    algo->p[1] = 'a';
    algo->p[2] = 'g';
    algo->p[3] = 'r';
    algo->p[4] = 'a';
    algo->p[5] = 'n';
    algo->p[6] = 'g';
    algo->p[7] = 'e';
    algo->p[8] = 0;
    algo->len = 8;

    /* METHOD=fast: drop the stored corner values so start_probe does a full probe */
    helper = FIELD(self, BMC_PROBE_HELPER, char *);
    if (helper)
        FIELD(helper, PPH_FAST_Z_END, u32) = FIELD(helper, PPH_FAST_Z_BEGIN, u32);

    LOG(LOG_INFO, "ADAPTIVE mesh %dx%d X %.3f..%.3f Y %.3f..%.3f%s%s\n", n, n,
           amin[0], amax[0], amin[1], amax[1],
           (info & AREA_CLAMPED) ? " (clamped to bed limits)" : "",
           (info & AREA_WIDENED) ? " (widened to min spacing)" : "");
}

/* H3: probe_finalize after set_mesh. Returns 1 = skip save_profile. */
int adaptive_h3(void)
{
    if (!ST->flag)
        return 0;
    ST->flag = 0;
    LOG(LOG_INFO, "ADAPTIVE mesh active (RAM only, profile not saved)\n");
    return 1;
}

/* H4x/H4y: probe_finalize found a table of wrong size. Returns 1 = stopped. */
int adaptive_table_error(void)
{
    if (!ST->flag)
        return 0;
    stop_print("probed table size does not match the adaptive grid");
    return 1;
}
