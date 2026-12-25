import re,sys,collections
lib=open(sys.argv[1]).read()
area={}
for m in re.finditer(r'cell\s*\(\s*"?(\w+)"?\s*\)\s*\{\s*area\s*:\s*([\d.]+)',lib): area[m.group(1)]=float(m.group(2))
nl=open(sys.argv[2]).read()
cls=collections.defaultdict(lambda:[0,0.0])
for m in re.finditer(r'^\s*(sg13cmos5l_\w+)\s+(\S+)\s*\(',nl,re.M):
    c,n=m.group(1),m.group(2).lstrip('\\')
    if re.search(r'fill|decap|tap|antenna',c) or n.startswith('ANTENNA'):
        if 'fill' in c or 'decap' in c or 'tap' in c: continue
    for p,k in [('hold','hold'),('fanout','fanout'),('split','fanout'),('wire','wire'),('max_length','wire'),('input','io'),('output','io'),('rebuffer','setup'),('clone','setup'),('place','setup'),('clkbuf','clock'),('clkload','clock'),('clknet','clock'),('cts','clock'),('ANTENNA','antenna'),('tie','tie')]:
        if n.startswith(p): break
    else:
        k='logic' if not re.search(r'tie',c) else 'tie'
    cls[k][0]+=1; cls[k][1]+=area.get(c,0)
tot=sum(v[1] for v in cls.values())
for k,v in sorted(cls.items(),key=lambda x:-x[1][1]): print(f'{k:8s} {v[0]:6d} {v[1]:10.0f}')
print('total',round(tot))
