# Dev script: the engine test behind RESEARCH.md. Paths are from the test box; change R to an unpacked Cura.
import sys,subprocess,json,re,os
sys.path.insert(0,'/tmp')
import manifold3d as m, trimesh, numpy as np
R='/home/claude/dl/cura5/squashfs-root'
def sv(M,f): 
    x=M.to_mesh(); trimesh.Trimesh(x.vert_properties,x.tri_verts).export(f)
sv(m.Manifold.cube((30,30,6)).translate((-15,-15,0)),'/tmp/a.stl')
sv(m.Manifold.cylinder(4,8,8,64).translate((0,0,3)),'/tmp/c.stl')
D=R+'/share/cura/resources/definitions'
if not os.path.isdir(D): D='/home/claude/dl/Cura/resources/definitions'
E=D.replace('definitions','extruders')
base=['/lib64/ld-linux-x86-64.so.2',R+'/CuraEngine','slice','-j',D+'/fdmprinter.def.json','-s','machine_start_gcode=','-s','machine_width=220','-s','machine_depth=220','-s','machine_height=200','-s','center_object=false','-s','layer_height=0.2','-s','layer_height_0=0.2','-s','infill_sparse_density=20','-s','infill_line_distance=6','-s','adhesion_type=none','-s','roofing_layer_count=0','-s','flooring_layer_count=0','-o','/tmp/o.gcode','-l','/tmp/a.stl']
neg=['-l','/tmp/c.stl','-s','cutting_mesh=true','-s','wall_line_count=0','-s','top_layers=0','-s','bottom_layers=0','-s','infill_sparse_density=0','-s','infill_line_distance=0','-s','wall_thickness=0']
env=dict(os.environ,LD_LIBRARY_PATH=R,CURA_ENGINE_SEARCH_PATH=D+':'+E)
CX=110
for n,c in(('plain',base),('neg',base+neg)):
    p=subprocess.run(c,env=env,capture_output=True,text=True,timeout=100); 
    if p.returncode: print(n,p.returncode,p.stderr[-600:]); continue
    g=open('/tmp/o.gcode').read(); x=y=e0=0;lay=0;inside={};typ='';tot=0
    for l in g.splitlines():
        if l.startswith(';LAYER:'): lay=int(l[7:])
        elif l.startswith(';TYPE'): typ=l[6:]
        elif l[:2] in('G0','G1'):
            q=dict((k,float(v)) for k,v in re.findall(r'([XYE])(-?[\d.]+)',l)); nx,ny=q.get('X',x),q.get('Y',y)
            if 'E' in q:
                if q['E']>e0 and (nx,ny)!=(x,y):
                    tot+=q['E']-e0; r=min(np.hypot(nx-CX,ny-CX),np.hypot((nx+x)/2-CX,(ny+y)/2-CX))
                    if r<7.6: inside[lay]=inside.get(lay,0)+1
                e0=q['E']
            x,y=nx,ny
    print(n,'filament',round(tot,1),'layers with plastic inside pocket',sorted(inside)[-1] if inside else None, 'n above 15:',sum(v for k,v in inside.items() if k>=15))
