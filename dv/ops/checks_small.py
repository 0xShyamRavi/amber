"""Checks for the run counter, glue cells and linear unit (V-55, V-56, V-58), from operators datasheet v0.11 sections 5, 6, 8.
They drive a unit through a small adapter, so the same checks run on the architect's model (`on_model.py`) and, when the
operators are rebuilt, on the RTL. Adapter: `cfg({word: value})` configures and resets; `await clock(**inputs)` runs one
clock and returns the registered outputs as they are after its edge. Reference values: Python's binascii, the published
check values of CRC-5/USB, CRC-16/USB and CRC-32, and textbook bit stuffing; never the model."""
import binascii, random

rng = lambda n, seed=1: random.Random(f"{seed}.{n}")


# ------------------------------------------------------------------ run/duration counter
def w1(mode=0, val=0, tsel=1, em=0): return mode | val << 2 | tsel << 4 | em << 5


async def step(u, din, tsel=1, gap=3, em=0, state=[0]):
    """One bit: a strobe in edge mode em, then idle clocks. Outputs of the strobe clock; no output may come without a step."""
    if em == 0: o = await u.clock(din=din, tick=1)
    else:
        lv = {1: 1, 2: 0}[em]; await u.clock(din=din ^ 1, tick=1 - lv); o = await u.clock(din=din, tick=lv)
    for _ in range(gap):
        i = await u.clock(din=random.getrandbits(1) if tsel else din, tick={0: 0, 1: 1, 2: 0}[em])
        assert not i["ev0"] and not i["ev1"] and not i["sstb"], "output without a step"
    return o


def counts(bits, val):
    """Length of the run after each bit: consecutive equal bits, or consecutive 0s / 1s."""
    out, n = [], 0
    for i, b in enumerate(bits):
        if val == 0: n = n + 1 if i and b == bits[i - 1] else 1
        else: n = n + 1 if b == val & 1 else 0
        out.append(n)
    return out


async def run_flag(u):
    """ev0 when the count reaches N, ev1 when a run of at least N ends; by tick and by clock; all edge modes."""
    r = rng("flag")
    for val in (0, 2, 3):
        for N in (1, 2, 3, 6, 11):
            if val == 0 and N == 1: continue                     # not allowed (datasheet 5.2), see run_n1_any_value
            for tsel, em in ((0, 0), (1, 0), (1, 1), (1, 2)):
                bits = []
                while len(bits) < 150: bits += [r.randrange(2)] * r.choice([1, 2, N - 1, N, N + 1, 2 * N])
                await u.cfg({0: N, 1: w1(0, val, tsel, em)}); c = counts(bits, val)
                for i, b in enumerate(bits):
                    o = await (step(u, b, em=em) if tsel else u.clock(din=b, tick=r.randrange(2)))
                    ev0 = c[i] == N; ev1 = bool(i and c[i - 1] >= N and c[i] != c[i - 1] + 1)
                    assert (o["ev0"], o["ev1"]) == (ev0, ev1), f"val={val} N={N} tsel={tsel} em={em} bit {i}: ev0, ev1 = {o['ev0']}, {o['ev1']}, expected {ev0}, {ev1}"
                    assert o["dout"] == b and o["sstb"] == 1


async def run_n1_any_value(u):
    """val 0, N = 1: ev1 on every change (datasheet 5.2). ev0 needs N of at least 2 and is not checked."""
    await u.cfg({0: 1, 1: w1(0, 0)}); bits = [0, 0, 1, 1, 0, 1, 0, 0, 0, 1]; got = []
    for b in bits: o = await step(u, b); got.append(o["ev1"])
    want = [int(i > 0 and b != bits[i - 1]) for i, b in enumerate(bits)]
    assert got == want, f"ev1 {got}, expected {want}"


def stuff(bits, N, val):
    out, n, last = [], 0, None
    for b in bits:
        out.append(b); n = (n + 1 if b == last else 1) if val == 0 else (n + 1 if b == val & 1 else 0); last = b
        if n == N: b ^= 1; out.append(b); last = b; n = 1 if val == 0 else int(b == val & 1)
    return out


async def run_insert_delete(u):
    """Insert against textbook stuffing (USB: a 0 after six 1s), also at the end of the data; the source holds its bit while
    sstb is missing. Delete gives the data back. A wrong stuff bit gives ev1 and is dropped too."""
    r = rng("stuff"); err = 0
    for val, N, tsel in [(v, n, ts) for ts in (1, 0) for v, n in ((3, 6), (3, 1), (2, 5), (0, 2), (0, 5))]:   # by tick; one bit per clock
        bit = lambda b: step(u, b, tsel, gap=3 * tsel)
        for k in range(8):
            data = [r.choice([val & 1, val & 1, val & 1, r.randrange(2)]) if val else r.choice([0, 0, 0, 1]) for _ in range(80)]
            if k == 0: data = [val & 1] * 40
            line = stuff(data, N, val); await u.cfg({0: N, 1: w1(1, val, tsel)}); i, got = 0, []
            for _ in line:
                o = await bit(data[i] if i < len(data) else r.randrange(2)); got.append(o["dout"]); i += o["sstb"]
            assert got == line and i == len(data), f"insert val={val} N={N}: {got}, expected {line}"
            await u.cfg({0: N, 1: w1(2, val, tsel)}); back = []
            for b in line:
                o = await bit(b); assert not o["ev1"]
                if o["sstb"]: back.append(o["dout"])
            assert back == data, f"delete val={val} N={N}"
            at = [i for i in range(N, len(line)) if len(stuff_positions(data, N, val)) and i in stuff_positions(data, N, val)]
            if at:
                j = at[0]; await u.cfg({0: N, 1: w1(2, val, tsel)})
                for b in line[:j]: await bit(b)
                o = await bit(line[j] ^ 1); assert o["ev1"] and not o["sstb"], f"stuff error val={val} N={N}"; err += 1
    assert err > 30


def stuff_positions(bits, N, val):
    pos, n, last, k = [], 0, None, 0
    for b in bits:
        k += 1; n = (n + 1 if b == last else 1) if val == 0 else (n + 1 if b == val & 1 else 0); last = b
        if n == N: pos.append(k); k += 1; b ^= 1; last = b; n = 1 if val == 0 else int(b == val & 1)
    return pos


async def run_restart_and_saturation(u):
    """A write to word 1 resets the count, a write to N does not. The count stops at 0xFFFF: one ev0 for N = 0xFFFF."""
    await u.cfg({0: 5, 1: w1(0, 3, 0)})
    for _ in range(3): await u.clock(din=1, tick=0)
    await u.write(1, w1(0, 3, 0)); n = 0
    while not (await u.clock(din=1, tick=0))["ev0"]: n += 1; assert n < 9
    assert n in (3, 4, 5), n
    await u.cfg({0: 0xFFFF, 1: w1(0, 3, 0)}); at = []
    for i in range(65600):
        if (await u.clock(din=1, tick=0))["ev0"]: at.append(i + 1)
    assert at == [65535], at
    assert (await u.clock(din=0, tick=0))["ev1"]


# ------------------------------------------------------------------ glue cells
def lut(f): return sum(bool(f(x & 1, x >> 1 & 1, x >> 2 & 1, x >> 3 & 1)) << x for x in range(16))     # f(a, i1, b, q)


async def glue_random(u):
    """All option combinations, random tables and inputs, six different cells at once; every table input is reached."""
    r = rng("glue"); hit = set()
    for k in range(60):
        L = [r.getrandbits(16) for _ in range(6)]; opt = [(k + c * 3) & 7 if k < 8 else r.randrange(8) for c in range(6)]
        await u.cfg({**{2 * c: L[c] for c in range(6)}, **{2 * c + 1: opt[c] for c in range(6)}})
        q, ad, out = [0] * 6, [0] * 6, [None] * 6                 # the outputs of the first clock depend on the reset state 0
        out = [0] * 6
        for t in range(80):
            a, b = r.getrandbits(6), r.getrandbits(6); o = (await u.clock(a=a, b=b))["out"]; new = []
            for c in range(6):
                dly, ens, oreg = opt[c] & 1, opt[c] >> 1 & 1, opt[c] >> 2 & 1; ac, bc = a >> c & 1, b >> c & 1
                x = q[c] << 3 | bc << 2 | (ad[c] if dly else out[c - 1]) << 1 | ac; hit.add((x, opt[c])); v = L[c] >> x & 1
                if bc or not ens: q[c], ad[c] = v, ac
                new.append(q[c] if oreg else v)
            out = new; assert o == sum(v << c for c, v in enumerate(out)), f"tables {k} clock {t}: {o:06b}, expected {out[::-1]}, options {opt}"
    assert len(hit) == 128


async def glue_recipes(u):
    """The recipes of datasheet 6.2, by function: NRZI, Manchester, edge detect, parity, pass a command."""
    r = rng("rec"); xn = lambda x, y: 1 - (x ^ y)
    for _ in range(5):
        d = [r.randrange(2) for _ in range(120)]
        await u.cfg({**{i: 0 for i in range(12)}, 0: lut(lambda a, n, b, q: xn(q, a)), 1: 6, 2: lut(lambda a, n, b, q: q ^ a), 3: 6,
                     4: lut(lambda a, n, b, q: xn(a, b)), 5: 0, 6: lut(lambda a, n, b, q: a and not n), 7: 1, 8: lut(lambda a, n, b, q: b), 9: 0})
        nrz, lv, par = [], 0, 0; line = []
        for i, x in enumerate(d):
            for h in (0, 1, 0, 0):                                         # cells 0, 1: one strobe in four clocks
                y = r.randrange(2); o = (await u.clock(a=(x if h else y) * 3 | y << 2 | y << 3, b=h * 3 | h << 2 | y << 4))["out"]
                assert o >> 2 & 1 == xn(y, h) and o >> 4 & 1 == y
                if h: lv = lv if x else lv ^ 1; par ^= x                     # NRZI: a 0 changes the line
                assert (o & 1, o >> 1 & 1) == (lv, par), (i, o & 1, lv)
            line.append(lv)
        await u.cfg({**{i: 0 for i in range(12)}, 0: lut(lambda a, n, b, q: xn(a, n)), 1: 3, 2: lut(lambda a, n, b, q: a and not n), 3: 1}); got = []
        for i, x in enumerate(line):
            for k, h in enumerate((0, 1, 0)):
                o = (await u.clock(a=x * 3, b=h))["out"]
                if h: got.append(o & 1)
                rise = x and not (line[i - 1] if i else 0); assert o >> 1 & 1 == (rise and k == 0), "edge detect: one clock"
        assert got == d, "NRZI decode"


# ------------------------------------------------------------------ linear unit
def lsb_bits(data): return [x >> i & 1 for x in data for i in range(8)]


def crc_ref(bits, L, poly_rev):
    """Reflected (LSB first) form with preset ones and inverted result, as in the published CRC catalogues."""
    r = (1 << L) - 1
    for b in bits: r = r >> 1 ^ (poly_rev if (r ^ b) & 1 else 0)
    return r ^ (1 << L) - 1


CRCS = {"CRC-5/USB": (5, 0x05, 0x14, 0b01100, 0x19), "CRC-16/USB": (16, 0x8005, 0xA001, 0x800D, 0xB4C8), "CRC-32": (32, 0x04C11DB7, 0xEDB88320, 0xC704DD7B, 0xCBF43926)}


def lin(L, poly, init, res, mode, xout=0, em=0):
    return {0: poly & 0xFFFF, 1: poly >> 16, 2: init & 0xFFFF, 3: init >> 16, 4: res & 0xFFFF, 5: res >> 16, 6: L - 1 | mode << 5 | xout << 7 | em << 8}


async def lin_crc(u):
    """Mode 3 computes and then sends the CRC, inverted, MSb first; the receiver's residue level is high exactly after a good
    frame. Against published check values and binascii."""
    r = rng("crc"); assert binascii.crc32(b"123456789") == 0xCBF43926
    for name, (L, poly, rev, res, check) in CRCS.items():
        assert crc_ref(lsb_bits(b"123456789"), L, rev) == check, name
        for k in range(8):
            data = b"123456789" if k == 0 else bytes(r.getrandbits(8) for _ in range(r.randrange(1, 40))); bits = lsb_bits(data); want = crc_ref(bits, L, rev)
            if L == 32: assert want == binascii.crc32(data)
            await u.cfg(lin(L, poly, (1 << L) - 1, res, 3, xout=1)); await u.clock(din=1, stb=0, init=0); o = await u.clock(din=0, stb=0, init=1)
            for b in bits:
                o = await u.clock(din=b, stb=1, init=1)
                for _ in range(r.randrange(3)): o = await u.clock(din=r.randrange(2), stb=0, init=1)
            sent = []; o = await u.clock(din=0, stb=0, init=0)
            for _ in range(L): sent.append(o["dout"]); o = await u.clock(din=r.randrange(2), stb=1, init=0)
            assert sum(b << i for i, b in enumerate(sent)) == want, f"{name}: sent {sent}, expected {want:x}"
            for flip in (None, r.randrange(len(bits) + L)):
                f = bits + sent
                if flip is not None: f[flip] ^= 1
                await u.cfg(lin(L, poly, (1 << L) - 1, res, 0)); await u.clock(din=0, stb=0, init=1); high = []
                for i, b in enumerate(f):
                    o = await u.clock(din=b, stb=1, init=0)
                    for _ in range(2): i2 = await u.clock(din=r.randrange(2), stb=0, init=0); assert i2["ev0"] == o["ev0"], "ev0 is a level"
                assert o["ev0"] == (flip is None), (name, flip)


async def lin_random(u):
    """Every length 1 to 32 with random polynomials in modes 0 and 1, strobe edge modes, preset by the rising edge of init only."""
    r = rng("lin")
    for L in range(1, 33):
        m = (1 << L) - 1; poly, init, res = r.getrandbits(L), r.getrandbits(L), r.getrandbits(min(L, 3)); mode, xo, em = r.randrange(2), r.randrange(2), r.randrange(4)
        await u.cfg(lin(L, poly | r.getrandbits(32) & ~m & 0xFFFFFFFF, init, res, mode, xo, em)); s0 = i0 = 0; q = None
        for t in range(250):
            d, s, i = r.randrange(2), r.randrange(2), int(r.random() < .9 if t % 50 < 10 else i0 and r.random() < .5)
            o = await u.clock(din=d, stb=s, init=i); go = [s, s and not s0, s0 and not s, s != s0][em]
            if i and not i0: q = init
            elif go and q is not None:
                fb = 0 if mode else d ^ q >> (L - 1) & 1; q = (q << 1 ^ (poly if fb else 0)) & m
            s0, i0 = s, i
            if q is not None: assert (o["dout"], o["ev0"]) == (q >> (L - 1) & 1 ^ xo, q == res), f"L={L} mode={mode} em={em} clock {t}"


async def lin_lfsr(u):
    """Mode 2 steps in every clock, with the strobe ignored; full period 2^L - 1 for primitive polynomials."""
    for L, poly in ((3, 0b011), (4, 0b0011), (5, 0b00101), (7, 0b0000011), (9, 0b000010001), (10, 0b0000001001)):
        await u.cfg(lin(L, poly, 1, 1, 2)); await u.clock(din=0, stb=0, init=1); n = 2 ** L - 1
        hit = [t for t in range(2 * n + 2) if (await u.clock(din=t & 1, stb=t >> 1 & 1, init=0))["ev0"]]
        assert hit == [n - 1, 2 * n - 1], (L, hit[:4])


CHECKS = {"run": [run_flag, run_n1_any_value, run_insert_delete, run_restart_and_saturation], "glue": [glue_random, glue_recipes], "lin": [lin_crc, lin_random, lin_lfsr]}
