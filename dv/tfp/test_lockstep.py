"""Lockstep: RTL (TIA + fabric + pool) against amber2 TiaSystem, profile "g1" or the approved changes in the RTL, every register
listed in `rtl_state`, every clock. Environment: SEED, PROGRAMS, CLOCKS, WILD (share of programs that
break assembler rules), FIRST (first program number)."""
import os, random
from collections import Counter
import cocotb
from amber2.system import ARCH, TiaSystem
from progen import PUSH, TIA2, Stim, program
from tfp_lib import Bench, u

SEED, NPROG = int(os.environ.get("SEED", 1)), int(os.environ.get("PROGRAMS", 5))
CLOCKS, WILD = int(os.environ.get("CLOCKS", 2000)), float(os.environ.get("WILD", .3))
FIRST = int(os.environ.get("FIRST", 0))


class Model(TiaSystem):
    """The model with a write-only drop flag register: `new` collects the flags of one clock. The bench keeps
    the sticky register itself, because the RTL sets the flag of a clash with a held entry one clock earlier."""
    new = 0
    drop_flags = property(lambda m: 0, lambda m, v: setattr(m, "new", m.new | v))


def pack(v, w):
    x = 0
    for i, e in enumerate(v):
        x |= (int(e) & ((1 << w) - 1)) << (i * w)
    return x


def model_state(m):
    e, a, f, p = m.eng, m.act, m.fab, m.pool
    p.outputs()
    held = m._fab_hold if PUSH else 0
    push = f.f_push | held
    fdin = [m._fab_hold_d[i] if held >> i & 1 else d for i, d in enumerate(f.f_din)]
    return {
        "ack": pack(e.halt_ack, 1), "state": pack(e.cur_state, 5), "evq": m.ev.ev_q, "ovf": m.ev.ovf,
        "regs": pack([pack(r, 8) for r in a.regs], 64), "flags": pack(a.flags, 8),
        "eng": pack(e.act_b, 8) << 136 | pack(e.act_a, 20) << 56 | pack(e.win_idx, 2) << 48
               | pack(e.fire_valid, 1) << 44 | pack([pack(l, 1) for l in e.loaded], 4) << 28
               | pack(e.pend, 1) << 24 | pack(e.ready, 1) << 20,
        "fpush": push, "fpop": f.f_pop, "fdin": pack([d if push >> i & 1 else 0 for i, d in enumerate(fdin)], 12),
        "evin": f.ev_in, "fne": f.fne,
        "ftag": pack([f.ftag[i] if f.fne >> i & 1 else 0 for i in range(16)], 4),
        "caps": pack(f.ext[4:], 8), "empty": p.empty, "full": p.full,
        "head": pack([0 if p.empty >> i & 1 else d for i, d in enumerate(p.dout)], 12),
        "wr": pack([v & 0x7F for v in p.wr], 7), "rd": pack([v & 0x7F for v in p.rd], 7),
        "rc": pack([p._rc(i) & 0x7F for i in range(12)], 7),
    }


def bits(h):
    """Value with X taken as 0; masked fields only (heads and data of empty FIFOs start as X)."""
    s = str(h.value)
    return int("".join(c if c in "01" else "0" for c in s), 2), s


def rtl_state(d):
    fdin, _ = bits(d.o_fdin); dout, _ = bits(d.o_dout); fab, _ = bits(d.o_fab)
    push, empty, ptr = u(d.o_fpush), u(d.o_empty), u(d.o_ptr)
    fne = fab >> 16 & 0xFFFF
    ftag = fab >> 32 & (1 << 64) - 1
    fld = lambda v, w, k, on: pack([(v >> (w * i) & ((1 << w) - 1)) if on >> i & 1 else 0 for i in range(k)], w)
    return {
        "ack": u(d.o_ack), "state": u(d.o_state), "evq": u(d.o_evq), "ovf": u(d.o_ovf), "regs": u(d.o_regs),
        "flags": u(d.o_flags), "eng": u(d.o_eng), "fpush": push, "fpop": u(d.o_fpop),
        "fdin": fld(fdin, 12, 12, push), "evin": u(d.o_evin), "fne": fne, "ftag": fld(ftag, 4, 16, fne),
        "caps": fab >> 128, "empty": empty, "full": u(d.o_full), "head": fld(dout, 12, 12, ~empty),
        "wr": pack([ptr >> (33 * i) & 0x7F for i in range(12)], 7),
        "rd": pack([ptr >> (33 * i + 11) & 0x7F for i in range(12)], 7),
        "rc": pack([ptr >> (33 * i + 22) & 0x7F for i in range(12)], 7),
    }


@cocotb.test()
async def lockstep(dut):
    cov = Counter()
    for n in range(FIRST, FIRST + NPROG):
        r = random.Random(f"{SEED}.{n}")
        wild = r.random() < WILD
        p = program(r, wild)
        b = Bench(dut)
        await b.reset()
        await b.load_raw(p.mem, p.psel, p.cu, p.prio, p.gtm, p.evmode, p.gsel)
        await b.flush()
        if PUSH:
            en = r.choice([15, 15, 0, r.randrange(16)]); b.set(txn_off=15 ^ en)
        regs = 0 if r.random() < .5 else r.getrandbits(256)
        await b.init_regs(regs)
        # the model with exactly the approved changes that this RTL has
        m = Model(profile="spec", fixes=dict(ARCH)) if PUSH else TiaSystem(profile="spec", fixes=dict(ha_events=1, heads_direct=1, start_clear=1)) if TIA2 else TiaSystem(profile="g1")
        if PUSH: m.host_txn_enable(en)
        for a, w in p.mem.items(): m.eng.cfg_write(a, w)
        m.eng.psel = [list(x) for x in p.psel]
        m.eng.cu_cfg, m.eng.prio, m.eng.gtm, m.ev.mode = p.cu, p.prio, p.gtm, p.evmode
        m.fab.gsel_cfg = list(p.gsel)
        m.act.regs = [[regs >> (64 * s + 8 * i) & 255 for i in range(8)] for s in range(4)]
        # the config clocks let level positions settle in the RTL: run the idle model as long
        for _ in range(4):
            m.step(); await b.clock()
        st, ready, drop, clash = Stim(r), 0, 0, 0
        for t in range(CLOCKS):
            i = st.next(ready)
            if t == 0: i["start"] = 1
            b.set(**i)
            await b.half()
            got, want = rtl_state(dut), model_state(m)
            if got != want:
                diff = [f"  {k}: rtl {got[k]:x}  model {want[k]:x}" for k in want if got[k] != want[k]]
                assert False, f"SEED {SEED} program {n} (wild={wild}) clock {t}:\n" + "\n".join(diff)
            m.op_ev, m.gp_src, m.caps, m.ext_pop = i["op_ev"], i["gp_src"], i["caps"], i["x_pop"]
            m.halt_req = [i["halt_req"] >> s & 1 for s in range(4)]
            m.start, m.ovf_clr = i["start"], i["ovf_clr"]
            m.host_txn = [i["x_wc"], i["x_wd"], i["x_rr"], i["x_rw"]]
            if PUSH:                                   # second list entry: the model takes two when a FIFO is full and dropped
                m.ext_q, m.new = {f: [d, None] for f, d in st.held.items()}, 0
            else: m.ext_push = {f: (d, False) for f, d in st.held.items()}
            m.step()
            ready = u(dut.o_push_ready)
            fire, idx = u(dut.o_fire), u(dut.o_idx)
            assert (fire, ready) == (pack(m.eng.w_any, 1), m.pool.push_ready), f"SEED {SEED} program {n} clock {t}: comb"
            if PUSH:
                ready = u(dut.o_gone) & i["x_push"]
                gone = sum(1 << f for f, q in m.ext_q.items() if len(q) < 2)
                assert ready == gone, f"SEED {SEED} program {n} clock {t}: entries gone rtl {ready:03x} model {gone:03x}"
                early = m.fab.f_push & m._fab_hold      # clash that the model reports in the next clock
                rd = u(dut.o_drop)
                assert rd == drop, f"SEED {SEED} program {n} clock {t}: drop flags rtl {rd:03x} model {drop:03x}"
                drop = (0 if i["ovf_clr"] else rd) | m.new & ~(clash if i["ovf_clr"] else 0) | early
                cov["entries dropped"] += bin(m.new).count("1"); cov["clocks with a stalled slot"] += bool(m._owner); clash = early
            cov[f"fires together: {bin(fire).count('1')}"] += 1
            for s in range(4):
                if fire >> s & 1:
                    q = m.eng.w_rule[s]
                    cov[f"slot {s} window {idx >> 2 * s & 3}"] += 1
                    cov[f"act A op {q >> 23 & 15:2d} {'imm' if q >> 27 & 1 else 'reg'}"] += 1
                    cov[f"act B op {q >> 5 & 7}"] += 1
            if m.eng.abort_r: cov["reload aborted"] += 1
            if sum(m.eng.pend) == 4: cov["4 slots waiting for reload"] += 1
            if m.pool.full: cov["a FIFO full"] += 1
            if m.ev.ovf: cov["overflow flag set"] += 1
            for k, nme in enumerate(("commit", "drop", "release", "rewind")):
                if m.pool._in[3 + k]: cov["txn " + nme] += 1
            await b.edge()
        cov["lost pushes"] += m.pool.lost_push
        cov["programs"] += 1
    for k in sorted(cov):
        print(f"COV {k} = {cov[k]}")
