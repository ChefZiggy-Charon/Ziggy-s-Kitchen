import xml.etree.ElementTree as ET, numpy as np, sys, json
G="/sessions"  # unused
import os
base=os.path.expanduser("~/mnt/NMS_DEV/Claude outputs/work_sous_chefs4_2026-12-01/game")
def props(k): return {p.get('name'):p.get('value') for p in k.findall('Property')}
def load_streams():
    r=ET.parse(base+'/mxml/models/common/player/playercharacter/playercharacter.geometry.MXML').getroot()
    out={}
    for c in r.findall('Property'):
        if c.get('name')=='StreamMetaDataArray':
            for k in c.findall('Property'):
                d=props(k); out[int(d['Hash'])]=d
    return out
def load_meshes():
    r=ET.parse(base+'/mxml/models/common/player/playercharacter/playercharacter.scene.MXML').getroot()
    pm={c:p for p in r.iter() for c in p}
    meshes={}
    for n in r.iter('Property'):
        if n.get('value')=='TkSceneNodeData' and n.find("Property[@name='Type']") is not None and n.find("Property[@name='Type']").get('value')=='MESH':
            d={}
            for a in n.findall("Property[@name='Attributes']/Property"):
                d[a.find("Property[@name='Name']").get('value')]=a.find("Property[@name='Value']").get('value')
            d['Name']=n.find("Property[@name='Name']").get('value')
            p=pm[n]; par=p.find("Property[@name='Name']")
            d['Parent']=par.get('value') if par is not None else ''
            meshes[d['Name']]=d
    return meshes

_buf=None
def buf():
    global _buf
    if _buf is None:
        _buf=np.memmap(base+'/raw/models/common/player/playercharacter/playercharacter.geometry.data.mbin.pc',dtype=np.uint8,mode='r')
    return _buf
def read_mesh(m,S):
    s=S[int(m['HASH'])]; b=buf()
    vo=int(s['VertexDataOffset']); vs=int(s['VertexDataSize']); po=int(s['VertexPositionDataOffset']); ps=int(s['VertexPositionDataSize'])
    io=int(s['IndexDataOffset']); isz=int(s['IndexDataSize'])
    pos=np.frombuffer(b[po:po+ps].tobytes(),dtype=np.float16).reshape(-1,8).astype(np.float32)
    vd=np.frombuffer(b[vo:vo+vs].tobytes(),dtype=np.uint8).reshape(-1,20)
    idx=np.frombuffer(b[vo+io:vo+io+isz].tobytes(),dtype=np.uint16).astype(np.int64)
    n=int(m['BATCHCOUNT']); st=int(m['BATCHSTARTGRAPH'])
    idx=idx[st:st+n].reshape(-1,3)
    bi=vd[:,4:8].astype(np.int32)
    bw=np.frombuffer(vd[:,8:16].tobytes(),dtype=np.float16).reshape(-1,4).astype(np.float32)
    return dict(p=pos[:,:3],uv=pos[:,4:6],bi=bi,bw=bw,f=idx,skin0=int(m['FIRSTSKINMAT']),skin1=int(m['LASTSKINMAT']))

def load_skel():
    r=ET.parse(base+'/mxml/models/common/player/playercharacter/playercharacter.scene.MXML').getroot()
    joints={}; order=[]
    def walk(n,parent):
        t=n.find("Property[@name='Type']").get('value'); nm=n.find("Property[@name='Name']").get('value')
        me=parent
        if t=='JOINT':
            a={x.find("Property[@name='Name']").get('value'):x.find("Property[@name='Value']").get('value') for x in n.findall("Property[@name='Attributes']/Property")}
            tr={p.get('name'):float(p.get('value')) for p in n.find("Property[@name='Transform']")}
            joints[nm]=dict(idx=int(a.get('JOINTINDEX',-1)),parent=parent,tr=tr); order.append(nm); me=nm
        ch=n.find("Property[@name='Children']")
        if ch is not None:
            for c in ch.findall('Property'): walk(c,me)
    for c in r.find("Property[@name='Children']").findall('Property'): walk(c,None)
    g=ET.parse(base+'/mxml/models/common/player/playercharacter/playercharacter.geometry.MXML').getroot()
    inv=[np.array([float(x.get('value')) for x in jb.find("Property[@name='InvBindMatrix']")]).reshape(4,4) for jb in g.find("Property[@name='JointBindings']").findall('Property')]
    sml=[int(p.get('value')) for p in g.find("Property[@name='SkinMatrixLayout']").findall('Property')]
    return joints,order,inv,sml
def rot_euler(rx,ry,rz,order):
    def R(a,ax):
        c,s=np.cos(a),np.sin(a)
        return {'x':np.array([[1,0,0],[0,c,-s],[0,s,c]]),'y':np.array([[c,0,s],[0,1,0],[-s,0,c]]),'z':np.array([[c,-s,0],[s,c,0],[0,0,1]])}[ax]
    M={'x':R(rx,'x'),'y':R(ry,'y'),'z':R(rz,'z')}
    out=np.eye(3)
    for ax in order: out=out@M[ax]
    return out
def local_mat(tr,order):
    m=np.eye(4); rx,ry,rz=np.radians([tr['RotX'],tr['RotY'],tr['RotZ']])
    m[:3,:3]=rot_euler(rx,ry,rz,order)*np.array([tr['ScaleX'],tr['ScaleY'],tr['ScaleZ']])
    m[:3,3]=[tr['TransX'],tr['TransY'],tr['TransZ']]
    return m

def load_anim(path):
    a=ET.parse(path).getroot()
    nd=[{p.get('name'):p.get('value') for p in k.findall('Property')} for k in a.find("Property[@name='NodeData']")]
    st=a.find("Property[@name='StillFrameData']")
    def vec(e,names): return [float(e.find("Property[@name='%s']"%n).get('value')) for n in names]
    Rs=[vec(x,'XYZW') for x in st.find("Property[@name='Rotations']").findall('Property')]
    Ts=[vec(x,'XYZ') for x in st.find("Property[@name='Translations']").findall('Property')]
    Ss=[vec(x,'XYZ') for x in st.find("Property[@name='Scales']").findall('Property')]
    f0=a.find("Property[@name='AnimFrameData']").findall('Property')[0]
    mT=[vec(x,'XYZ') for x in f0.find("Property[@name='Translations']").findall('Property')]
    out={}
    for n in nd:
        ti=int(n['TransIndex']); t=mT[ti] if ti<len(mT) else Ts[ti-len(mT)]
        out[n['Node']]=dict(q=Rs[int(n['RotIndex'])],t=t,s=Ss[int(n['ScaleIndex'])])
    return out
def quat_mat(q):
    x,y,z,w=q
    return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],[2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],[2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])
def skin_pose(J,inv,sml,anim,eo='yxz'):
    W={};Wb={}
    def world(n,use):
        d=W if use else Wb
        if n in d: return d[n]
        j=J[n]
        if use and anim is not None and n in anim:
            a=anim[n]; l=np.eye(4); l[:3,:3]=quat_mat(a['q'])*np.array(a['s']); l[:3,3]=a['t']
        else: l=local_mat(j['tr'],eo)
        d[n]=l if j['parent'] is None else world(j['parent'],use)@l
        return d[n]
    S={}
    for n,j in J.items():
        if j['idx']>0: S[j['idx']]=world(n,True)@inv[j['idx']].T
    return S
def skin_mesh(d,S,sml):
    p=np.c_[d['p'],np.ones(len(d['p']))]
    out=np.zeros((len(p),3))
    for k in range(4):
        w=d['bw'][:,k]
        j=np.array([sml[d['skin0']+b] for b in d['bi'][:,k]])
        for ji in np.unique(j[w>0]):
            m=(j==ji)&(w>0)
            out[m]+=w[m,None]*(p[m]@S[int(ji)].T)[:,:3]
    return out

def load_anim2(path,frame=0):
    a=ET.parse(path).getroot()
    nd=[{p.get('name'):p.get('value') for p in k.findall('Property')} for k in a.find("Property[@name='NodeData']")]
    st=a.find("Property[@name='StillFrameData']")
    def vec(e,names): return [float(e.find("Property[@name='%s']"%n).get('value')) for n in names]
    sR=[vec(x,'XYZW') for x in st.find("Property[@name='Rotations']").findall('Property')]
    sT=[vec(x,'XYZ') for x in st.find("Property[@name='Translations']").findall('Property')]
    sS=[vec(x,'XYZ') for x in st.find("Property[@name='Scales']").findall('Property')]
    f=a.find("Property[@name='AnimFrameData']").findall('Property')[frame]
    mR=[vec(x,'XYZW') for x in f.find("Property[@name='Rotations']").findall('Property')]
    mT=[vec(x,'XYZ') for x in f.find("Property[@name='Translations']").findall('Property')]
    mS=[vec(x,'XYZ') for x in f.find("Property[@name='Scales']").findall('Property')]
    def pick(i,m,s): return m[i] if i<len(m) else s[i-len(m)]
    return {n['Node']:dict(q=pick(int(n['RotIndex']),mR,sR),t=pick(int(n['TransIndex']),mT,sT),s=pick(int(n['ScaleIndex']),mS,sS)) for n in nd}
