import numpy as np, json, matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
U="/mnt/user-data/uploads/NMS_DEV/Claude outputs/work_sous_chefs4_2026-12-01/"
SEAT=np.load(U+'all_seat.npz'); STAND=np.load(U+'all_stand.npz'); FACES=np.load(U+'all_faces.npz')
META=json.load(open(U+'all_meta.json'))
def draw(ax,names,pose='seat',view='front',colors=None,title=''):
    A=SEAT if pose=='seat' else STAND
    polys=[];cols=[];depth=[]
    L=np.array([0.3,0.5,-0.8]); L/=np.linalg.norm(L)
    for i,n in enumerate(names):
        P=A[n].astype(np.float64); F=FACES[n].astype(np.int64)
        T=P[F]; nrm=np.cross(T[:,1]-T[:,0],T[:,2]-T[:,0]); ln=np.linalg.norm(nrm,axis=1)+1e-12; nrm/=ln[:,None]
        if view=='front': xy=T[:,:,[0,1]]; d=T[:,:,2].mean(1); vis=np.ones(len(F),bool)
        else: xy=T[:,:,[2,1]]; d=-T[:,:,0].mean(1); vis=np.ones(len(F),bool)
        sh=np.abs(nrm@L)*0.6+0.35
        base=np.array(colors[i] if colors else plt.cm.tab20(i%20)[:3])
        polys.append(xy); cols.append(np.clip(sh[:,None]*base,0,1)); depth.append(d)
    xy=np.concatenate(polys); c=np.concatenate(cols); d=np.concatenate(depth)
    o=np.argsort(-d) if view=='front' else np.argsort(-d)
    ax.add_collection(PolyCollection(xy[o],facecolors=c[o],edgecolors='none'))
    ax.set_aspect('equal'); ax.autoscale_view(); ax.axis('off'); ax.set_title(title,fontsize=7)
