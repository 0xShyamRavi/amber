"""Build and run one cocotb bench on Icarus. The RTL file list comes from info.yaml.

  run(top, module, extra=[...], rtl=ROOT, test=..., env={...}, vcd=...) -> (passed, failed, log)

`rtl` may point at a modified copy of the repo (mutation testing).
"""
import hashlib, os, re, shutil, subprocess, sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DV = ROOT / "dv"
OUT = Path(os.environ.get("DV_OUT", DV / "build"))
MODEL = os.environ.get("AMBER_MODEL") or str(DV / "common/no_model")       # the reference model is not in this repository


def sources(rtl=ROOT):
    rtl = Path(rtl)
    names = re.findall(r'^\s*-\s*"([^"]+\.v)"', next(p for p in (rtl / "info.yaml", ROOT / "info.yaml") if p.exists()).read_text(), re.M)
    return [str(rtl / "src" / n) for n in names] + sorted(str(p) for p in (ROOT / "test/models").glob("*.v"))


GATES = None                                             # netlist for --gates


def gate_files():
    """The netlist under another module name, and the PDK cells as Icarus can use them: without the specify blocks, whose
    `delayed_` nets it never drives, and with 0.1 ns from the clock to the output of a flip-flop, so that the zero-delay
    clock tree cannot race. Functional only: no real delays."""
    pdk = Path(os.environ.get("PDK_CELLS", Path.home() / "pdk/IHP-Open-PDK/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog"))
    n = Path(GATES).read_text(); c = (pdk / "sg13cmos5l_stdcell.v").read_text(); d = OUT / ("gates_" + hashlib.sha1((n + c).encode()).hexdigest()[:10])
    d.mkdir(parents=True, exist_ok=True)
    n, k = re.subn(r"^module tt_um_0xshyamravi_amber\b", "module amber_gates", n, flags=re.M); assert k == 1
    c = re.sub(r"\bspecify\b.*?\bendspecify\b", "", c, flags=re.S); c = re.sub(r"^\s*wire (delayed_\w+,?\s*)+;", "", c, flags=re.M)
    c = re.sub(r"\bdelayed_", "", c); c, k = re.subn(r"^(\s*ihp_dff\w*) \(", r"\1 #0.1 (", c, flags=re.M); assert k
    for f, t in (("netlist.v", n), ("cells.v", c)):
        if not (d / f).exists(): (d / f).write_text(t)
    return [str(d / "netlist.v"), str(d / "cells.v"), str(pdk / "sg13cmos5l_udp.v")]


def features(rtl=ROOT):
    """What this RTL contains, read from its ports. The benches adapt to it (G1 or later branches)."""
    t = (Path(rtl) / "src/tia/tia_top.v").read_text()
    f = [f for f, port in (("TIA2", "heads"), ("PUSH", "stall")) if re.search(rf"input .*\b{port}\b", t)]
    if "cap_entry" in (Path(rtl) / "src/operators/op_timer.v").read_text(): f.append("TIMER")
    if "rx_gone" in (Path(rtl) / "src/operators/op_serdes.v").read_text(): f.append("SERDES")
    if GATES: f.append("GATES")
    return f


def build(top, extra, rtl=ROOT, vcd=None):
    files = sources(rtl) + [str(DV / e) for e in extra]
    if GATES: files = [f for f in files if "lgcp" not in f] + gate_files()      # both sides use the clock gate of the PDK
    h = hashlib.sha1((top + str(vcd)).encode())
    for f in files:
        h.update(Path(f).read_bytes())
    d = OUT / f"{top}_{h.hexdigest()[:10]}"
    vvp = d / "sim.vvp"
    if not vvp.exists():
        d.mkdir(parents=True, exist_ok=True)
        cmd = ["iverilog", "-g2012", "-DFUNCTIONAL", *("-D" + f for f in features(rtl)), "-s", top, "-o", str(vvp) + ".tmp"]
        if vcd:
            cmd += [f'-DDUMP="{vcd}"']
        ts = d / "timescale.v"
        ts.write_text("`timescale 1ns/1ps\n")
        r = subprocess.run(cmd + [str(ts)] + files, capture_output=True, text=True, env=dict(os.environ, TMPDIR=str(d), TMP=str(d)))      # /tmp may be full
        if r.returncode:
            raise RuntimeError("build failed:\n" + r.stderr[-4000:])
        os.replace(str(vvp) + ".tmp", vvp)
    return d, vvp


def run(top, module, extra=(), rtl=ROOT, test=None, env=None, vcd=None, timeout=3600, tag=""):
    import cocotb_tools.config as cfg
    import find_libpython
    d, vvp = build(top, list(extra), rtl, vcd)
    work = d / f"run_{module}_{test or 'all'}_{tag}_{os.getpid()}"
    shutil.rmtree(work, ignore_errors=True); work.mkdir(parents=True)
    e = dict(os.environ); e["DV_FEATURES"] = " ".join(features(rtl))
    e.update({"COCOTB_TEST_MODULES": module, "COCOTB_TOPLEVEL": top, "TOPLEVEL_LANG": "verilog",
              "COCOTB_RESULTS_FILE": str(work / "results.xml"), "PYTHONDONTWRITEBYTECODE": "1",
              "PYGPI_PYTHON_BIN": sys.executable,
              "GPI_USERS": f"{find_libpython.find_libpython()};{cfg.pygpi_entry_point()}",
              "PYTHONPATH": os.pathsep.join([str(DV / "common"), str(DV / "tfp"), str(DV / "soc"), str(DV / "ops"), MODEL])})
    if test:
        e["COCOTB_TEST_FILTER"] = f"{test}$"
    e.update({k: str(v) for k, v in (env or {}).items()})
    cmd = ["vvp", "-n", "-m", str(cfg.lib_entry("vpi", "icarus")), str(vvp)]
    try:
        r = subprocess.run(cmd, cwd=work, env=e, capture_output=True, text=True, timeout=timeout)
        log = r.stdout + r.stderr
    except subprocess.TimeoutExpired as x:
        log = "TIMEOUT\n" + ((x.stdout or b"").decode(errors="replace") if isinstance(x.stdout, bytes) else (x.stdout or ""))
    (work / "log.txt").write_text(log)
    res = []
    x = work / "results.xml"
    if x.exists():
        for tc in ET.parse(x).getroot().iter("testcase"):
            if tc.find("skipped") is None:
                bad = tc.find("failure") is not None or tc.find("error") is not None
                res.append((tc.get("name"), not bad))
    if not res or "ASSUMPTION BROKEN" in log or "GATES DIFFER" in log or "NO MODEL:" in log:                 # printed by the monitors for the formal assumptions
        res = [(test or module, False)]
    return res, log, work
