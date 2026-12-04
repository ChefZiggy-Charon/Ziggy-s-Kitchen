import sys,json; sys.path.insert(0,'.')
from dec import *
W=base.replace('/game','')
allp=np.load(W+'/all_seat.npz'); bb=np.load(W+'/bbe_verts.npz')
man=json.load(open(W+'/pack/manifest.json'))['models']
M=load_meshes(); St=load_streams()
T={k:int(m['BATCHCOUNT'])//3 for k,m in M.items()}
C=0.04
def run(race,ground):
    B=bb[race+'_SEATED']; occ=set(map(tuple,np.floor(B/C).astype(int)))
    d=[(a,b,c) for a in(-1,0,1) for b in(-1,0,1) for c in(-1,0,1)]
    occ2=set((x+a,y+b,z+c) for x,y,z in occ for a,b,c in d)
    res=[]
    for k,P in allp.items():
        if len(P)<30 or T[k]<30: continue
        Q=np.c_[P[:,0],-P[:,2],P[:,1]+ground]
        cells=np.floor(Q/C).astype(int)
        hit=np.fromiter(((tuple(c) in occ2) for c in cells),bool,len(cells)).mean()
        res.append((hit,k,T[k],M[k]['Parent']))
    return sorted(res,reverse=True)
if __name__=='__main__':
    races=sys.argv[1:]
    for r in races:
        g=[x for x in man if x['race']==r+'_DEFAULT' or x['race']==r][0]
        g=[x for x in man if x['race'] in (r+'_DEFAULT',r) and x['pose']=='SEATED'][0]['ground_offset_m']
        g=abs(g)*(1 if True else -1)
        res=run(r if r=='ASTRO_ARMOURED' else r+'_DEFAULT',g)
        print('==',r,'ground',g)
        print(' '.join(f"{k}:{t}:{h:.2f}" for h,k,t,p in res if h>0.8 and not any(s in k for s in ['SUB','Backpack','Cape','neckconnector'])))
