"""Integration wiring against the datasheet tables, with the clock stopped: random values go into the
operator flops, and every net between blocks is compared with host datasheet 4.1, 4.2 and 5,
operators 12.1 and pool/fabric 2.2."""
import cocotb
from cocotb.handle import Force, Release
from cocotb.triggers import Timer
from host import Host, rng, stores
from tfp_lib import u


async def frozen(top):
    h = Host(top); await h.load(start=False, backdoor=True)
    top.run.value = 0; await Timer(40, "ns"); top.clk.value = 0
    return h, top.dut, rng("wiring")


def scramble(d, r):
    """Random operator outputs. Returns the named signals of the datasheets."""
    v = {}
    def put(name, h, w=1):
        x = r.getrandbits(w); h.value = x; v[name] = x
    for k in range(6):
        t = d.g_t[k].u; put(f"T{k}lead", t.lead); put(f"T{k}trail", t.trail)
        if hasattr(t, "g_full"): put(f"T{k}level", t.g_full.lvl); put(f"T{k}ev1", t.g_full.evx); g = t.g_full      # G1 timer
        else:
            put(f"T{k}level", t.level); put(f"T{k}ev1", t.ev1)
            if k < 2: g = t.g_cap
        v[f"T{k}ev0"] = v[f"T{k}lead"]
        if k < 2: put(f"T{k}cap", g.capr, 16)
    for k in range(4):
        s, q = d.g_s[k].u, d.g_s[k].u_r
        a = r.getrandbits(1); s.st.value = a * 2; v[f"S{k}active"] = a
        new = hasattr(s, "u_hold"); put(f"S{k}bstb", s.bstb)
        for n, x in zip(("dout", "ev0", "ev1"), (s.dout, s.ev0, s.ev1) if new else (s.dq, s.done, s.err)): put(f"S{k}{n}", x)
        put(f"S{k}sr", s.sr, len(s.sr))
        x = r.getrandbits(2); q.g_or.so_q.value = x; v[f"R{k}dout"], v[f"R{k}sstb"] = x & 1, x >> 1
        put(f"R{k}ev0", q.flag); put(f"R{k}ev1", q.serr)
    x = r.getrandbits(6); d.u_glue.g_or.so_q.value = x
    for k in range(6): v[f"G{k}out"] = x >> k & 1
    for k in range(3):
        put(f"L{k}dout", d.g_l[k].u.g_or.so_q); put(f"L{k}ev0", d.g_l[k].u.evq)
        put(f"M{k}match", d.g_l[k].u_p.mq); put(f"M{k}ev0", d.g_l[k].u_p.evq)
    x = r.getrandbits(4); d.u_fsm.o.value = x
    for k in range(4): v[f"F0out{k}"] = x >> k & 1
    put("F0ev0", d.u_fsm.evq); put("presc", d.u_presc.tick)
    x = r.getrandbits(10); d.lo_q.value = x
    for k in range(10): v[f"spill{k}"] = x >> k & 1
    # command lines: up to 4 slots, one cmd each
    e, c = d.u_t.g_fl.u_eng, 0
    f, b = r.getrandbits(4), 0
    for s in range(4):
        t = r.randrange(32); b |= (3 << 5 | t) << 8 * s
        if f >> s & 1: c |= 1 << t
    e.fire_valid.value, e.act_b.value = f, b
    for i in range(32): v[f"cmd{i}"] = c >> i & 1
    return v


def rd_word(d, i):
    return d.rd_words.value[64 * i + 63:64 * i]


def bitlist(names, v):
    return sum(v[n] << i for i, n in enumerate(names))


ROWS = [f"T{k}lead" for k in range(6)] + [f"S{k}dout" for k in range(4)] + [f"R{k}dout" for k in range(4)] + \
       [f"G{k}out" for k in range(6)] + [f"L{k}dout" for k in range(3)] + [f"M{k}match" for k in range(3)] + \
       [f"F0out{k}" for k in range(4)] + [f"spill{k}" for k in range(10)]
OPEV = [f"T{k}ev{i}" for k in range(6) for i in (0, 1)] + [f"S{k}ev{i}" for k in range(4) for i in (0, 1)] + \
       [f"R{k}ev{i}" for k in range(4) for i in (0, 1)] + [f"L{k}ev0" for k in range(3)] + [f"M{k}ev0" for k in range(3)] + ["F0ev0"]


def lmux_table():
    """mux j -> (name of its two partners A and B, spill column pair)"""
    t = {}
    for k in range(4):
        t[5 * k] = (f"S{k}active", f"F0out{k}", k); t[5 * k + 1] = (f"T{2 + k}lead", "presc", k)
        t[5 * k + 2] = (f"T{2 + k}level", f"F0out{k}", k); t[5 * k + 3] = (f"S{k}bstb", f"T{2 + k}lead", k)
        t[5 * k + 4] = (f"R{k}dout", f"S{k}bstb", k)
    for k in range(3):
        t[20 + k] = (f"S{k}bstb", f"R{k}sstb", k); t[23 + k] = (f"S{k}active", f"F0out{k}", k)
        t[26 + k] = (f"S{k}bstb", f"R{k}sstb", k)
    for k in range(2):
        t[29 + k] = (f"F0out{k}", "presc", 4); t[31 + k] = (f"T{k}lead", "F0ev0", 4)
    t[33] = ("T0lead", "T1lead", 4)
    return t


LMUX = lmux_table()
SPILL = [[f"R{k}ev0", f"S{k}ev0", f"T{2 + k}trail", f"T{2 + k}level", f"S{k}bstb", f"S{k}active", f"R{k}sstb", f"T{2 + k}ev0"]
         for k in range(4)] + [["F0ev0", "presc", "T1trail", "T1level", "T0trail", "T0level", "T1ev0", "T0ev0"]]


@cocotb.test()
async def wiring(top):
    h, d, r = await frozen(top)
    st = stores(top)
    for it in range(250):
        sel = [r.randrange(53) for _ in range(58)]
        lsel, ssel = [r.randrange(8) for _ in range(34)], [r.randrange(8) for _ in range(10)]
        for n in range(58): st[0x800 + n].value = sel[n]
        for base, s, n in ((0x8C8, lsel, 7), (0x8D0, ssel, 2)):
            x = sum(q << 3 * i for i, q in enumerate(s))
            for w in range(n): st[base + w].value = x >> 16 * w & ((1 << len(st[base + w])) - 1)
        v = scramble(d, r)
        lv = r.getrandbits(13)
        for i in range(13):                       # pin levels: the filter flops of the pin cells
            (d.u_pins.u_gpio.g_i[i] if i < 5 else d.u_pins.u_gpio.g_b[i - 5]).u.g_in.f.value = lv >> i & 1
        await Timer(1, "ns")
        rows = lv | bitlist(ROWS, v) << 13
        assert u(d.xi) == rows, f"crossbar rows: {u(d.xi) ^ rows:x}"
        col = [rows >> sel[n] & 1 for n in range(58)]
        assert u(d.xo) == sum(c << n for n, c in enumerate(col)), "crossbar columns"
        def lm(j):
            a, b, lane = LMUX[j]
            src = [v[a], v[b], col[48 + 2 * lane], col[49 + 2 * lane]] + [v[f"cmd{(4 * j + i) % 32}"] for i in range(4)]
            return src[lsel[j]]
        for j in range(34): assert u(d.li) >> j & 1 == lm(j), f"local mux {j} select {lsel[j]}"
        for j in range(10): assert u(d.lo) >> j & 1 == v[SPILL[j // 2][ssel[j]]], f"spill row {j} select {ssel[j]}"
        # sinks: every operator input port
        for k in range(6): assert u(d.g_t[k].u.sin) == col[19 + k] | lm(5 * (k - 2) if k > 1 else 29 + k) << 1, f"T{k}"
        for k in range(4):
            assert u(d.g_s[k].u.sin) == col[25 + k] | lm(5 * k + 1) << 1 | lm(5 * k + 2) << 2, f"S{k}"
            assert u(d.g_s[k].u_r.sin) == col[29 + k] | lm(5 * k + 3) << 1, f"R{k}"
        assert u(d.u_glue.sin) == sum((col[33 + k] | lm(5 * k + 4 if k < 4 else 27 + k) << 1) << 2 * k for k in range(6)), "glue"
        for k in range(3):
            assert u(d.g_l[k].u.sin) == col[39 + k] | lm(20 + k) << 1 | lm(23 + k) << 2, f"L{k}"
            assert u(d.g_l[k].u_p.sin) == col[42 + k] | lm(26 + k) << 1, f"M{k}"
        assert u(d.u_fsm.sin) == col[45] | col[46] << 1 | col[47] << 2 | lm(33) << 3, "F0"
        assert u(d.p_oe) == sum(col[15 + k % 4] << k for k in range(8)), "output enables"
        assert u(d.op_ev) == bitlist(OPEV, v), "operator events"
        # read-back words 4 to 7 (5: tags and raw match are config and comb; compared as nets)
        w = {i: rd_word(d, i).to_unsigned() for i in (4, 5)}
        assert w[4] == v["T0cap"] | v["T1cap"] << 16 | bitlist(OPEV[:20], v) << 32, f"word 4 {w[4]:x}"
        w5 = bitlist(OPEV[20:28], v) | bitlist([f"G{k}out" for k in range(6)], v) << 8
        w5 |= sum(u(d.g_l[k].u_p.m) << 14 + k | u(d.g_l[k].u_p.sr[31]) << 17 + k for k in range(3))
        w5 |= bitlist(["L0ev0", "L1ev0", "L2ev0", "M0ev0", "M1ev0", "M2ev0"], v) << 20
        w5 |= sum(u(d.g_l[k].u_p.tag) << 26 + 4 * k for k in range(3)) | v["F0ev0"] << 38
        w5 |= bitlist([f"F0out{k}" for k in range(4)], v) << 39
        assert w[5] == w5, f"word 5 {w[5]:x} expected {w5:x}"


@cocotb.test()
async def wiring_serdes_words(top):
    """Read-back words 6 and 7 (0x926, 0x927): the last received entry of each SerDes, the rest reads 0 (host datasheet 5, v0.6).
    G1 shows the shift registers. test_push_chip.v35 checks the value with traffic."""
    h, d, r = await frozen(top)
    for it in range(50):
        v = scramble(d, r)
        for k in range(4):
            if hasattr(d.g_s[k].u, "u_hold"): x = r.getrandbits(12); d.g_s[k].u.u_hold.q.value = x; v[f"S{k}sr"] = x
        await Timer(1, "ns")
        for i in (6, 7):
            want = v[f"S{2 * i - 12}sr"] | v[f"S{2 * i - 11}sr"] << 32; got = str(rd_word(d, i))
            assert got == f"{want:064b}", f"word {i}: {got}, expected {want:064b}"


@cocotb.test()
async def wiring_events_status(top):
    """Event-select sources (4.1), read-back words 0 to 3 (5) and interrupt sources (7)."""
    h, d, r = await frozen(top)
    st = stores(top)
    for it in range(250):
        lv, lp = r.getrandbits(13), r.getrandbits(13)
        for i in range(13):
            g = (d.u_pins.u_gpio.g_i[i] if i < 5 else d.u_pins.u_gpio.g_b[i - 5]).u.g_in
            g.f.value, g.p.value, g.s2.value = lv >> i & 1, lp >> i & 1, r.getrandbits(1)
        cv = []
        for i in range(2):
            c = d.u_pins.u_pc.g_c[i].u
            a, b = r.getrandbits(1), r.getrandbits(1)
            c.se0.value, c.se0_p.value = a, b
            cv += [a & ~b & 1, ~a & b & 1]
        gs = [r.randrange(32) for _ in range(16)]
        for i in range(16): st[0x580 + i].value = gs[i]
        ctrl = r.getrandbits(9) & 0x1FD; hreq, ack, q, err = r.getrandbits(4), r.getrandbits(4), r.getrandbits(1), r.getrandbits(1)
        c = d.u_ctrl; c.ctrl.value, c.hreq.value, c.quiesced.value, c.err.value = ctrl, hreq, q, err
        e = d.u_t.g_fl.u_eng
        fire, ready, state, b = r.getrandbits(4), r.getrandbits(4), r.getrandbits(20), r.getrandbits(32)
        e.fire_valid.value, e.ready.value, e.cur_state.value, e.act_b.value, e.halt_ack.value = fire, ready, state, b, ack
        busy, ovf = r.getrandbits(1), r.getrandbits(1)
        e.ph_idx.value = busy; d.u_t.g_ev.u_ev.g_mode.go.value = ovf
        emp = r.getrandbits(12)
        for f in range(12): d.u_pool.g_fifo[f].cnt.value = ~emp >> f & 1
        await Timer(1, "ns")
        src = (lv & ~lp) & 0x1FFF | ((~lv & lp) & 0x1FFF) << 13 | cv[0] << 26 | cv[1] << 27 | cv[2] << 29 | cv[3] << 30
        got = u(d.u_fab.gsel)
        assert got == sum((src >> g & 1) << i for i, g in enumerate(gs)), "event select"
        cmd = 0
        for s in range(4):
            if fire >> s & 1 and b >> 8 * s + 5 & 7 == 3: cmd |= 1 << (b >> 8 * s & 31)
        w = d.rd_words.value[255:0].to_unsigned()
        assert w & (1 << 64) - 1 == ctrl | hreq << 9 | ack << 13 | q << 17 | err << 18, "word 0"
        rb = sum(u((d.u_pins.u_gpio.g_i[i] if i < 5 else d.u_pins.u_gpio.g_b[i - 5]).u.g_in.s2) << i for i in range(13))
        assert w >> 192 & (1 << 64) - 1 == rb | (cv[0] | cv[1] << 1 | cv[2] << 3 | cv[3] << 4) << 13, "word 3"
        assert w >> 128 & 0xFFF == emp, "word 2 empty"
        full, pr = u(d.u_pool.full), u(d.u_pool.push_ready)
        assert w >> 140 & 0xFFFFFF == full | pr << 12, "word 2"
        w1 = state | fire << 20 | ready << 24 | busy << 28 | ovf << 29 | cmd << 32
        top.clk.value = 1; await Timer(1, "ns"); top.clk.value = 0; await Timer(1, "ns")
        assert u(d.t_stat) == w1, f"word 1 {u(d.t_stat):x} expected {w1:x}"


@cocotb.test()
async def xbar_select_sweep(top):
    """All 53 x 58 selects, written over SPI."""
    h = Host(top, 15.0); d = top.dut
    await h.load(start=False); r = rng("xb")
    for row in range(53):
        await h.write(0x800, [row] * 58, 1)
        for _ in range(3):
            x = r.getrandbits(53)
            d.xi.value = Force(x); await Timer(1, "ns")
            assert u(d.xo) == ((1 << 58) - 1) * (x >> row & 1), f"row {row}"
        d.xi.value = Release()
    for _ in range(20):                           # different select per column
        s = [r.randrange(53) for _ in range(58)]; await h.write(0x800, s, 1)
        x = r.getrandbits(53); d.xi.value = Force(x); await Timer(1, "ns")
        assert u(d.xo) == sum((x >> q & 1) << n for n, q in enumerate(s))
        d.xi.value = Release()
