#!/usr/bin/env python3
"""Classify a detailed-routing DRC report by floorplan region and layer, for the stacked G1
floorplan (both macros at x 1116.12; TIA rules bottom, pool top). Usage: drc_regions.py <run_dir>"""
import collections, glob, re, sys

X0, X1 = 1116.12, 1712.60
YB0, YB1 = 3.78, 122.56          # bottom macro (TIA rules)
YT0, YT1 = 585.90, 704.68        # top macro (pool)
HALO = 10


def region(x, y):
    if X0 <= x <= X1 and YB0 <= y <= YB1:
        return "over bottom macro (TIA)"
    if X0 <= x <= X1 and YT0 <= y <= YT1:
        return "over top macro (pool)"
    if x >= X0 and (y < YB0 or y > YT1):
        return "die-edge strip by macros"
    if x > X1:
        return "right strip by macros"
    if X0 - HALO <= x and (YB0 <= y <= YB1 + HALO or YT0 - HALO <= y <= YT1):
        return "macro halo"
    if x >= X0 - HALO and YB1 + HALO < y < YT0 - HALO:
        return "logic between macros (x >= 1106)"
    if x >= 900:
        return "logic x 900-1106"
    if x >= 600:
        return "logic x 600-900"
    return "logic x < 600"


def main(run):
    rpt = sorted(glob.glob(f"{run}/*-openroad-detailedrouting/*.drc") + glob.glob(f"{run}/*-openroad-detailedrouting/reports/*.drc"))
    t = open(rpt[0]).read()
    c, typ, nets, tiles = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
    for blk in t.split("violation type:")[1:]:
        ty = blk.split("\n")[0].strip()
        b = re.search(r"bbox = \(\s*([\d.]+),\s*([\d.]+)\s*\)", blk)
        lay = re.search(r"on Layer (\S+)", blk).group(1)
        x, y = float(b.group(1)), float(b.group(2))
        c[(region(x, y), lay)] += 1
        typ[ty] += 1
        tiles[(int(x // 50) * 50, int(y // 40) * 40)] += 1
        for n in re.findall(r"net:(\S+)", blk):
            nets[n] += 1
    regs = sorted({r for r, _ in c}, key=lambda r: -sum(v for (q, _), v in c.items() if q == r))
    lays = ["Metal1", "Metal2", "Metal3", "Metal4", "TopMetal1"]
    tot = sum(c.values())
    print("| region | " + " | ".join(lays) + " | total |")
    print("|---|" + "---|" * (len(lays) + 1))
    for r in regs:
        row = [c[(r, l)] for l in lays]
        print(f"| {r} | " + " | ".join(str(v) if v else "" for v in row) + f" | {sum(row)} ({100*sum(row)/tot:.0f}%) |")
    other = {l for _, l in c} - set(lays)
    if other:
        print("other layers:", {l: sum(v for (_, q), v in c.items() if q == l) for l in other})
    print("total", tot, dict(typ))
    print("worst 50x40 tiles:", tiles.most_common(6))
    print("nets:", nets.most_common(6))


if __name__ == "__main__":
    main(sys.argv[1])
