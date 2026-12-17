"""What did the user change in WED? Compares polygons and objects of two DSF texts node by node.
Usage: python scripts/dsfdiff.py <planned .txt> <saved or submitted .txt> [limit in m, default 0.05]
Coordinates are metres east/north of the first object or node; Mow Grass assets are ignored.
A saved project: DSFTool --dsf2text "package/Earth nav data/.../x.dsf" x.txt (after a WED export)."""
import sys,math
L0=next(l.split() for l in open(sys.argv[1],encoding='utf-8') if l.startswith(('POLYGON_POINT','OBJECT ')))
LO,LA=map(float,L0[1:3] if L0[0]=='POLYGON_POINT' else L0[2:4])
def ll2uv(la,lo): return ((lo-LO)*111320*math.cos(math.radians(LA)),(la-LA)*111132)
def rd(p):
    L=open(p,encoding='utf-8').read().splitlines(); pd=[l.split(None,1)[1] for l in L if l.startswith('POLYGON_DEF')]; od=[l.split(None,1)[1] for l in L if l.startswith('OBJECT_DEF')]; P=[];O=[];c=None
    for l in L:
        f=l.split()
        if l.startswith('BEGIN_POLYGON '): c=[pd[int(f[1])],f[2],[]]
        elif l.startswith('POLYGON_POINT') and c:
            v=list(map(float,f[1:])); p0=ll2uv(v[1],v[0]); h=(0,0)
            if len(v)>=4 and not c[0].endswith('.fac'): q=ll2uv(v[3],v[2]); h=(q[0]-p0[0],q[1]-p0[1])
            c[2].append((p0,h))
        elif l.startswith('END_POLYGON'): P.append(c);c=None
        elif l.startswith('OBJECT '): O.append((od[int(f[1])],ll2uv(float(f[3]),float(f[2])),float(f[4])))
    fx=lambda x:'lawn_tracks' not in x[0]
    return list(filter(fx,P)),list(filter(fx,O))
(a,oa),(b,ob)=rd(sys.argv[1]),rd(sys.argv[2]); T=float(sys.argv[3]) if len(sys.argv)>3 else .05
near=lambda p,Q:min(math.dist(p,q[0]) for q in Q)
dev=lambda x,y:max(max(near(p,y[2]) for p,_ in x[2]),max(near(p,x[2]) for p,_ in y[2]))
r=lambda p:tuple(round(t,1) for t in p); used=set(); same=0
for x in a:
    m=sorted((dev(x,y),i) for i,y in enumerate(b) if i not in used and y[0]==x[0])
    if not m or m[0][0]>40: print('GONE',x[0],r(x[2][0][0])); continue
    d,i=m[0]; used.add(i); y=b[i]; H=max((math.dist(h,min(y[2],key=lambda q:math.dist(q[0],p))[1]) for p,h in x[2]),default=0)
    H=min(H,max(math.dist((-h[0],-h[1]),min(y[2],key=lambda q:math.dist(q[0],p))[1]) for p,h in x[2]))
    if d<=T and H<=T and x[1]==y[1]: same+=1; continue
    print('EDIT',x[0],'param',x[1],y[1],'nodes',len(x[2]),len(y[2]),'move %.2f handle %.2f'%(d,H))
    if d>T: print('   was',[r(p) for p,_ in x[2] if near(p,y[2])>T]); print('   now',[(r(p),r(h)) for p,h in y[2] if near(p,x[2])>T])
for i,y in enumerate(b):
    if i not in used: print('NEW',y[0],y[1],[(r(p),r(h)) for p,h in y[2]])
print('same polygons',same)
u=set()
for o in oa:
    m=sorted((math.dist(o[1],q[1])+abs((o[2]-q[2]+180)%360-180)*.01,i) for i,q in enumerate(ob) if i not in u and q[0]==o[0])
    if not m: print('OBJ GONE',o); continue
    u.add(m[0][1])
    if m[0][0]>T: print('OBJ EDIT',o,ob[m[0][1]])
for i,q in enumerate(ob):
    if i not in u: print('OBJ NEW',q)
