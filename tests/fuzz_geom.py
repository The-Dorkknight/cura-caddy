# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Random parts, random edits: every fused result must be a closed solid with a believable volume.

    python3 tests/fuzz_geom.py 600
"""
import sys,time,random,numpy as np,collections,traceback
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'plugin', 'CuraCaddy'))
import geom as g, manifold3d as m
def part(r):
    b=m.Manifold.cube((r.uniform(10,80),r.uniform(10,60),r.uniform(3,40)))
    x,y,z=b.bounding_box()[3:6]
    for _ in range(r.randint(0,5)):
        k=r.random(); p=(r.uniform(0,x),r.uniform(0,y),r.uniform(0,z))
        if k<.45: b-=m.Manifold.cylinder(100,*(2*[r.uniform(1,6)]),r.choice([24,48,64,100])).translate((p[0],p[1],r.choice([-10,z/2])))
        elif k<.6: b-=m.Manifold.cylinder(200,*(2*[r.uniform(1,4)]),48).translate((0,0,-100)).rotate((90,0,0)).translate((p[0],0,p[2]))
        elif k<.8: b+=m.Manifold.cube((r.uniform(3,20),r.uniform(3,20),r.uniform(5,30))).translate(p)
        else: b-=m.Manifold.cube((r.uniform(3,20),r.uniform(3,20),r.uniform(5,30))).translate(p)
    if r.random()<.4: b=b.rotate((r.uniform(0,360),r.uniform(0,360),r.uniform(0,360)))
    ms=max(b.decompose(),key=lambda q:q.volume()).to_mesh()
    return g.Topo(np.float32(ms.vert_properties)[ms.tri_verts].reshape(-1,3),None)
C=collections.Counter(); bad=[]; slow=0; msgs=collections.Counter()
N=int(sys.argv[1]); t0=time.time()
for s in range(N):
    r=random.Random(s); t=part(r)
    try: t.manifold()
    except g.GeomError: C['input not solid']+=1; continue
    base=g.signed_volume(t.V,t.F)
    for _ in range(6):
        op=r.choice(['push','edge','loop','sketch','stretch']); tri=r.choices(range(len(t.F)),t.area)[0]
        try:
            a=time.time()
            if op=='push':
                R=g.region_at(t,tri); d=r.choice([-1,1])*r.uniform(.3,6); e=g.push_pull(t,R,d); info=(R.kind,R.concave,round(d,2),R.radius)
            elif op in('edge','loop'):
                p=t.V[t.F[tri]]; p=(p[0]+p[1])/2; c=g.chain_at(t,p,op=='loop',tri); k=r.choice(['chamfer','fillet']); z=r.uniform(.3,3); e=g.blend(t,c,z,k); info=(k,round(z,2),c.convex,c.closed,len(c.hes))
            elif op=='sketch':
                R=g.region_at(t,tri)
                if R.kind!='plane': continue
                e=g.sketch(t,g.frame_for(R),r.choice([g.rect(8,5,r.choice([0,1])),g.circle(5),g.slot(9,3),g.ngon(6,6),g.polygon([(0,0),(5,0),(5,5),(2,2),(0,5)])]),r.uniform(.5,20),r.choice(['cut','join']),r.random()<.2); info=(e.label,)
            else:
                ax=r.randrange(3); gp=g.stretch_gap(t.V,t.F,ax)
                if gp is None: C['stretch refused']+=1; continue
                L=np.ptp(t.V[:,ax]); V=g.drag_box(t.V,ax,r.choice([-1,1]),L+r.uniform(-L/3,L),'stretch',gp)
                T=g.Topo(V,t.F); T.manifold(); C['stretch ok']+=1; continue
            tv=g.signed_volume(*e.tool)
            out=e.apply(t); slow=max(slow,time.time()-a)
            T=g.Topo(np.float32(out[0])[out[1]].reshape(-1,3),None)
            dv=g.signed_volume(T.V,T.F)-base
            why=None
            if not T.closed: why='not closed after float32'
            else:
                try:T.manifold()
                except g.GeomError: why='not solid after float32'
            if why is None:
                if e.op=='cut' and not(-tv-1e-2<=dv<=1e-2): why='cut volume'
                if e.op=='join' and not(-1e-2<=dv<=tv+1e-2): why='join volume'
                lo=np.minimum(t.V.min(0),e.tool[0].min(0));hi=np.maximum(t.V.max(0),e.tool[0].max(0))
                if (T.V.min(0)<lo-.01).any() or (T.V.max(0)>hi+.01).any(): why='bounds'
                if op=='push' and why is None:
                    # nothing outside intended: pulling flat face adds area*dist at most, pushing removes something
                    if abs(dv)<1e-3: why='push did nothing'
                if op in('edge','loop') and abs(dv)<1e-4: why='edge did nothing'
            C[op+(' BAD' if why else ' ok')]+=1
            if why: bad.append((s,op,why,info,round(dv,3),round(tv,3)))
        except g.GeomError as x: C[op+' refused']+=1; msgs[__import__("re").sub(r"[\d.]+","N",x.args[0])[:75]]+=1
        except Exception as x: C[op+' CRASH']+=1; bad.append((s,op,repr(x)[:120],traceback.format_exc()[-200:]))
print(dict(C),'slowest %.2fs'%slow,'total %.0fs'%(time.time()-t0)); print(msgs.most_common()); print(collections.Counter((b[1],b[2]) for b in bad)); [print(b) for b in bad[:40]]
