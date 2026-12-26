"""Pin-only waveforms of single transfers for sigrok, written to dv/build/waves. Every file is read back and decoded here."""
import runner
import cocotb
import test_i2c as I
import test_spi as S

OUT = runner.OUT / "waves"


def write(name, pins, rows, note):
    """rows: (clock, values). 1 ns steps, so that sigrok sees a sample rate of 1 GHz. 2 us of the first state come first."""
    OUT.mkdir(exist_ok=True); t0, last = rows[0][0], None
    with open(OUT / f"{name}.vcd", "w") as f:
        f.write(f"$comment {note} $end\n$timescale 1 ns $end\n$scope module bus $end\n" + "".join(f"$var wire 1 {chr(97 + i)} {p} $end\n" for i, p in enumerate(pins)) + "$upscope $end\n$enddefinitions $end\n")
        for k, (t, v) in enumerate(rows):
            f.write(f"#{0 if not k else round((t - t0) * 1000 / 60) + 2000}\n" + "".join(f"{b}{chr(97 + i)}\n" for i, b in enumerate(v) if last is None or b != last[i])); last = v
        f.write(f"#{round((rows[-1][0] - t0) * 1000 / 60) + 4000}\n")


def read(name):
    now, out = {}, []
    for l in open(OUT / f"{name}.vcd"):
        if l[0] == "#":
            if now: out.append(tuple(now[k] for k in sorted(now)))
        elif l[0] in "01": now[l[1]] = int(l[0])
    return out


@cocotb.test()
async def waves_spi(top):
    for mode in (0, 3):
        for mhz, period in ((1, 60), (15, 4)):
            h, t = await S.begin(top, mode, period); t.wave = []; data = [0x80, 0x01, 0xFF, 0x00, 0xA5, 0x3C]
            await h.clocks(5); await S.send(h, data); await S.done(h, period, 6); await h.clocks(2 * period)
            assert await S.receive(h, 6) == [S.REPLY(i) for i in range(6)]
            name = f"spi_mode{mode}_{mhz}MHz"
            write(name, ("SCK", "CS", "MOSI", "MISO"), t.wave, f"SPI mode {mode}, {mhz} MHz, MSB first. MOSI {bytes(data).hex(' ')}, MISO {bytes(S.REPLY(i) for i in range(6)).hex(' ')}")
            last, bits = None, []
            for v in read(name):
                if last and not v[1] and v[0] and not last[0]: bits.append(last[2:])              # modes 0 and 3 both sample at the rising edge
                last = v
            by = [int("".join(str(b[k]) for b in bits)[i:i + 8], 2) for k in (0, 1) for i in range(0, 48, 8)]
            assert len(bits) == 48 and by == data + [S.REPLY(i) for i in range(6)], (name, by); t.job.cancel()


@cocotb.test()
async def waves_i2c(top):
    for name, f in (("i2c_400kHz", lambda b: 0), ("i2c_400kHz_stretched", lambda b: 90 + 23 * b)):
        h, b = await I.begin(top, "Fm", stretch=f, rise=I.RISE["Fm"]); b.wave = [(b.t, (1, 1))]
        parts = [[("w", 0x50, [0x12, 0xA5, 0x3C])], [("w", 0x50, [0x12]), ("r", 0x50, 3)]]; want = []
        for p in parts: want += I.expect(b, p); await I.check(top, h, b, p, "Fm")
        write(name, ("SCL", "SDA"), b.wave, "I2C 400 kHz, address 0x50, the resolved bus lines. " + " ".join(x if isinstance(x, str) else f"{x[0]:02x}{'an'[x[1]]}" for x in want))
        last, got, bits = (1, 1), [], []
        for c, d in read(name):
            if c and last[0] and d != last[1]: got.append("P" if d else "S"); bits = []
            elif c and not last[0]:
                bits.append(d)
                if len(bits) == 9: got.append((int("".join(map(str, bits[:8])), 2), bits[8])); bits = []
            last = (c, d)
        assert got == want, (name, got, want); b.job.cancel()
