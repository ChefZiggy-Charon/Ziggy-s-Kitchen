import sys; sys.path.insert(0,'/home/claude/sc4')
import numpy as np, bpy, bmesh
from view import SEAT,STAND,FACES
from sets import SETS
TARGET=7200
EXT={ # (standing h, seated h) measured from BBE
 'ANOMALY':(1.986,1.585),'GEK':(1.446,1.250),'KORVAX':(1.960,1.567),'VYKEEN':(2.066,1.643),
 'TRAVELLER':(1.952,1.548),'AUTOPHAGE':(1.954,1.563),'ARMOURED':(1.979,1.611)}
WELD={'ARMOURED':0.002}
bpy.ops.wm.read_factory_settings(use_empty=True)
def tomesh(P,F,name):
    me=bpy.data.meshes.new(name); me.from_pydata(P.tolist(),[],F.tolist()); me.update(); return me
def reduce(P,F,ratio,weld):
    me=tomesh(P,F,'t'); o=bpy.data.objects.new('t',me); bpy.context.scene.collection.objects.link(o)
    bm=bmesh.new(); bm.from_mesh(me); bmesh.ops.remove_doubles(bm,verts=bm.verts,dist=weld); bm.to_mesh(me); bm.free()
    if ratio<1:
        m=o.modifiers.new('d','DECIMATE'); m.ratio=max(ratio,0.02)
    ev=o.evaluated_get(bpy.context.evaluated_depsgraph_get()); out=bpy.data.meshes.new_from_object(ev)
    co=np.empty(len(out.vertices)*3); out.vertices.foreach_get('co',co)
    fi=[]
    for p in out.polygons:
        v=list(p.vertices)
        for k in range(1,len(v)-1): fi.append((v[0],v[k],v[k+1]))
    bpy.data.objects.remove(o); bpy.data.meshes.remove(me); bpy.data.meshes.remove(out)
    return co.reshape(-1,3),np.array(fi,dtype=np.int64)
def build(race,pose):
    A=SEAT if pose=='SEATED' else STAND
    names=[n for n in SETS[race] if n in A.files]
    tot=sum(len(FACES[n]) for n in names)
    ratio=TARGET/tot
    Ps=[];Fs=[];off=0
    for n in names:
        P=np.asarray(A[n],dtype=np.float64); P=np.c_[P[:,0],-P[:,2],P[:,1]]
        F=FACES[n].astype(np.int64)
        r=min(1.0,max(ratio,40/max(len(F),1)))
        p,f=reduce(P,F,r,WELD.get(race,0.001))
        Ps.append(p); Fs.append(f+off); off+=len(p)
    P=np.concatenate(Ps); F=np.concatenate(Fs)
    h=P[:,2].max()-P[:,2].min(); tgt=EXT[race][0 if pose=='STANDING' else 1]
    s=tgt/h; P=P*s; P[:,2]-=P[:,2].min()
    return P.astype(np.float32),F.astype(np.uint16),s,h
if __name__=='__main__':
    out={}
    for race in SETS:
        for pose in ('SEATED','STANDING'):
            P,F,s,h=build(race,pose); out[f'{race}_{pose}_v']=P; out[f'{race}_{pose}_f']=F
            d=P.max(0)-P.min(0)
            print(race,pose,'tris',len(F),'scale',round(s,3),'native h',round(h,3),'dims',np.round(d,3),flush=True)
    np.savez_compressed('/home/claude/sc4/figures.npz',**out)
