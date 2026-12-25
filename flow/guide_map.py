"""Per-tile routing demand from a GRT guide file.
usage: guide_map.py <after_grt.guide> <layer> <xmax_um> [tile_um]
Counts layer guide-gcells per tile (gcell = 7.2 um); prints demand per tile
normalised to the max tile (and absolute gcell-hits / gcells in tile)."""
import sys, collections
g, layer, xmax = sys.argv[1], sys.argv[2], float(sys.argv[3])
T = float(sys.argv[4]) if len(sys.argv) > 4 else 100.0
GC = 7200
hits = collections.Counter()
for line in open(g):
    p = line.split()
    if len(p) == 5 and p[4] == layer:
        x1, y1, x2, y2 = map(int, p[:4])
        for x in range(x1, x2, GC):
            for y in range(y1, y2, GC):
                hits[(int(x / 1000 // T), int(y / 1000 // T))] += 1
nx, ny = int(xmax // T) + 1, int(710 // T) + 1
per = (T * 1000 / GC) ** 2
print(f"{layer} guide-gcell hits per gcell, {T:.0f} um tiles (rows top=y high)")
for j in reversed(range(ny)):
    print(f"y{j*T:4.0f} " + " ".join(f"{hits[(i,j)]/per:4.1f}" for i in range(nx)))
print("x    " + " ".join(f"{i*T:4.0f}" for i in range(nx)))
