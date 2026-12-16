import xml.etree.ElementTree as E, sys
src,dat_out,txt_out,old_dat=sys.argv[1:5]
r=E.parse(src).getroot(); o={x.get('id'):x for x in r.iter('object')}
kids=lambda x:[o[c.get('id')] for c in x.find('children')]
nm=lambda x:x.find('hierarchy').get('name')
pt=lambda x:x.find('point').attrib
f=lambda s:float(s)
ap=[x for x in o.values() if x.get('class')=='WED_Airport'][0]
# ---------- apt.dat ----------
old=open(old_dat,encoding='utf-8').read().splitlines()
hdr=[]
for l in old:
    if l.startswith('100 '): break
    hdr.append(l.replace('gui_label 2D','gui_label 3D'))
out=list(hdr)
SURF={'Asphalt':1,'Concrete':2,'Grass':3,'Dirt':4,'Gravel':5}
for rw in [x for x in o.values() if x.get('class')=='WED_Runway']:
    a=rw.find('runway').attrib; w=f(rw.find('line').get('width'))
    n1,n2=[pt(k) for k in kids(rw)]
    e1,e2=nm(rw).split('/')
    out.append(f"100 {w:.2f} {SURF[a['surface']]} 0 {f(a['roughness']):.2f} 0 0 0 {e1} {f(n1['latitude']):.8f} {f(n1['longitude']):.8f} 0 0 0 0 0 0 {e2} {f(n2['latitude']):.8f} {f(n2['longitude']):.8f} 0 0 0 0 0 0")
b=[x for x in o.values() if x.get('class')=='WED_AirportBoundary'][0]
out.append('130 '+nm(b))
nodes=kids(kids(b)[0])
for i,n in enumerate(nodes):
    p=pt(n); last=i==len(nodes)-1
    hi=(f(p.get('ctrl_latitude_hi',0)),f(p.get('ctrl_longitude_hi',0)))
    if hi!=(0.0,0.0):
        out.append(f"{114 if last else 112} {f(p['latitude']):.8f} {f(p['longitude']):.8f} {f(p['latitude'])+hi[0]:.8f} {f(p['longitude'])+hi[1]:.8f}")
    else:
        out.append(f"{113 if last else 111} {f(p['latitude']):.8f} {f(p['longitude']):.8f}")
for ws in [x for x in o.values() if x.get('class')=='WED_Windsock']:
    p=pt(ws); out.append(f"19 {f(p['latitude']):.8f} {f(p['longitude']):.8f} {ws.find('windsock').get('lit')} {nm(ws)}")
TYPE={'Tie-Down':'tie_down','Gate':'gate','Hangar':'hangar','Misc':'misc'}
OPS={'General Aviation':'general_aviation','Airline':'airline','Cargo':'cargo','Military':'military','None':'none'}
TR={'8':'props','1':'heavy','2':'jets','4':'turboprops','16':'helos','32':'fighters'}
def traffic(v):
    v=int(v); return '|'.join(TR[str(b)] for b in (1,2,4,8,16,32) if v & b)
ramps=sorted([x for x in o.values() if x.get('class')=='WED_RampPosition'],key=nm)
for rp in ramps:
    p=pt(rp); a=rp.find('ramp_start').attrib
    out.append(f"1300 {f(p['latitude']):.8f} {f(p['longitude']):.8f} {f(p['heading']):.2f} {TYPE[a['type']]} {traffic(a['traffic'])} {nm(rp)}")
    out.append(f"1301 {a['width']} {OPS[a['ramp_op_type']]}" + (f" {a['airlines']}" if a['airlines'] else ''))
out.append('1200 ')
tn=[x for x in o.values() if x.get('class')=='WED_TaxiRouteNode']
idx={x.get('id'):i for i,x in enumerate(tn)}
for x in tn:
    p=pt(x); out.append(f"1201 {f(p['latitude']):.8f} {f(p['longitude']):.8f} both {idx[x.get('id')]} {nm(x)}")
for e in [x for x in o.values() if x.get('class')=='WED_TaxiRoute']:
    s=[c.get('id') for c in e.find('sources')]; a=e.find('taxi_route').attrib
    kind=f"runway {a['runway']}" if a['runway']!='None' else f"taxiway_{a['width']} {nm(e)}"
    out.append(f"1202 {idx[s[0]]} {idx[s[1]]} {'oneway' if a['oneway']=='1' else 'twoway'} {kind}")
    for tag,word in (('departures','departure'),('arrivals','arrival')):
        rs=[q.get('value') for q in e.find(tag)]
        if rs: out.append(f"1204 {word} {','.join(rs)}")
out+=['','99','']
open(dat_out,'w',encoding='utf-8',newline='\n').write('\n'.join(out))
# ---------- DSF text ----------
objdefs=[];poldefs=[];body=[]
def di(lst,res):
    if res not in lst: lst.append(res)
    return lst.index(res)
def bez(n):
    p=pt(n); la,lo=f(p['latitude']),f(p['longitude'])
    hi=(f(p.get('ctrl_latitude_hi',0)),f(p.get('ctrl_longitude_hi',0))); lw=(f(p.get('ctrl_latitude_lo',0)),f(p.get('ctrl_longitude_lo',0)))
    c=hi if hi!=(0.0,0.0) else ((-lw[0],-lw[1]) if lw!=(0.0,0.0) else (0.0,0.0))
    return f"POLYGON_POINT {lo:.9f} {la:.9f} {lo+c[1]:.9f} {la+c[0]:.9f}"
def walk(x):
    c=x.get('class')
    if c=='WED_ObjPlacement':
        p=pt(x); i=di(objdefs,x.find('obj_placement').get('resource'))
        body.append(f"OBJECT {i} {f(p['longitude']):.9f} {f(p['latitude']):.9f} {f(p['heading']):.2f}")
    elif c=='WED_PolygonPlacement':
        a=x.find('polygon_placement').attrib; i=di(poldefs,a['resource'])
        body.append(f"BEGIN_POLYGON {i} {f(a['heading']):.2f} 4"); body.append('BEGIN_WINDING')
        body.extend([bez(n) for n in kids(kids(x)[0])]); body.extend(['END_WINDING','END_POLYGON'])
    elif c=='WED_LinePlacement':
        a=x.find('line_placement').attrib; i=di(poldefs,a['resource'])
        body.append(f"BEGIN_POLYGON {i} {1 if a['closed']=='1' else 0} 4"); body.append('BEGIN_WINDING')
        body.extend([bez(n) for n in kids(x)]); body.extend(['END_WINDING','END_POLYGON'])
    elif c=='WED_FacadePlacement':
        a=x.find('facade_placement').attrib; i=di(poldefs,a['resource'])
        body.append(f"BEGIN_POLYGON {i} {int(float(a['height']))} 3"); body.append('BEGIN_WINDING')
        for n in kids(kids(x)[0]):
            p=pt(n); w=int(n.find('facade_node').get('wall_type','Wall 1').split()[-1])-1
            body.append(f"POLYGON_POINT {f(p['longitude']):.9f} {f(p['latitude']):.9f} {w:.9f}")
        body.extend(['END_WINDING','END_POLYGON'])
    elif c=='WED_ForestPlacement':
        a=x.find('forest_placement').attrib; i=di(poldefs,a['resource'])
        mode={'Points':2,'Line':1}.get(a['closed'],0)
        body.append(f"BEGIN_POLYGON {i} {int(round(float(a['density'])*255))+256*mode} 2"); body.append('BEGIN_WINDING')
        for n in kids(kids(x)[0]):
            p=pt(n); body.append(f"POLYGON_POINT {f(p['longitude']):.9f} {f(p['latitude']):.9f}")
        body.extend(['END_WINDING','END_POLYGON'])
    elif c in ('WED_Group','WED_Airport'):
        for k in kids(x): walk(k)
walk(ap)
txt=['A','800','DSF2TEXT','']+[l for l in open(sys.argv[5],encoding='utf-8').read().splitlines() if l.startswith('PROPERTY')]
txt+=[f'OBJECT_DEF {d}' for d in objdefs]+[f'POLYGON_DEF {d}' for d in poldefs]+body+['']
open(txt_out,'w',encoding='utf-8',newline='\n').write('\n'.join(txt))
print(len(objdefs),'objdefs',len(poldefs),'poldefs',sum(l.startswith('OBJECT ') for l in body),'objects')
