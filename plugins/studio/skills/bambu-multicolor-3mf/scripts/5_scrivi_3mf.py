"""py 5_scrivi_3mf.py CARTELLA USCITA.3mf "Nome" [profilo.json] -> progetto Bambu Studio gia' dipinto (paint_color per triangolo)
Piu' pezzi (es. testa e corpo): CARTELLA1,CARTELLA2 e "Nome1,Nome2" -> un oggetto per pezzo, affiancati sul piatto, stessi filamenti.
Se nella cartella del pezzo c'e' pieno.npy (N x 6: x0 y0 z0 x1 y1 z1, coordinate del pezzo) quelle scatole si stampano al 100% (perni e parti sottili).
Il profilo e' il project_settings.config di un 3mf con filamenti dello stesso tipo: qui si allunga a quanti colori servono."""
import sys,os,numpy as np,json,zipfile
D,OUT,NOME=sys.argv[1:4];PF=sys.argv[4] if len(sys.argv)>4 else os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','profili','p3c_safe_012.json')
if os.path.exists(OUT):sys.exit('esiste gia: '+OUT)
P=json.load(open(PF,encoding='utf8'));DD=D.split(',');NN=NOME.split(',') if ',' in D else [NOME];Zs=[np.load(d+'/stampa.npz') for d in DD];z=Zs[0];assert len(NN)==len(DD) and all(list(a['colori'])==list(z['colori']) for a in Zs);COL=[str(c) for c in z['colori']];n=len(COL)
CODE=['','8','0C','1C','2C','3C','4C','5C','6C','7C'] # filamento 1 = senza attributo
n0=len(P['filament_colour']);per=P['filament_self_index'].count('1') # varianti per filamento (P3C: 2)
P0=list(P['filament_self_index'])
for k,v in list(P.items()):
    if not isinstance(v,list):continue
    if len(v)==n0:P[k]=[v[0]]*n
    elif len(v)==len(P0):P[k]=v[:per]*n
    elif len(v) in(10,20,40) and k.startswith('filament'):P[k]=v[:len(v)//n0]*n
P['filament_self_index']=[str(i//2+1) for i in range(2*n)]
lim=P['filament_dev_ams_drying_ams_limitations']
P['filament_dev_ams_drying_ams_limitations']=lim[:4]*n;P['filament_dev_value_count']=[a.split(':')[0]+':'+','.join([a.split(':')[1].split(',')[0]]*n) for a in P['filament_dev_value_count']]
P['filament_colour']=COL
if P.get('filament_multi_colour'):P['filament_multi_colour']=COL
P['flush_volumes_matrix']=['0' if i==j else '280' for i in range(n) for j in range(n)];P['flush_volumes_vector']=['140']*(2*n)
P['inherits_group']=P['inherits_group'][:1]+['']*(n+1);P['different_settings_to_system']=P['different_settings_to_system'][:1]+['']*(n+1)
P['wipe_tower_x']=['80'];P['wipe_tower_y']=['175']
OB='';IT='';MO='';MI='';W=[np.ptp(a['v'][:,0]) for a in Zs];X0=128-(sum(W)+12*(len(W)-1))/2
for k,(z,nome) in enumerate(zip(Zs,NN)):
    a,b=(1,10) if k==0 else (k+1,k+10)
    v,t,C=z['v'],z['t'],z['C'];c0=np.r_[(v.min(0)+v.max(0))[:2]/2,v[:,2].min()];v=v-c0;f=DD[k]+'/pieno.npy';PI=np.load(f).reshape(-1,2,3)-c0 if os.path.exists(f) else [];CO=PM=''
    for h,q in enumerate(PI):
        m=100+20*k+h;e=[(q[i&1,0],q[i>>1&1,1],q[i>>2,2]) for i in range(8)];CO+='<component objectid="%d"/>'%m
        OB+='<object id="%d" type="model"><mesh><vertices>'%m+''.join('<vertex x="%.4f" y="%.4f" z="%.4f"/>'%w for w in e)+'</vertices><triangles>'+''.join('<triangle v1="%d" v2="%d" v3="%d"/>'%w for w in((0,2,1),(1,2,3),(4,5,6),(5,7,6),(0,1,4),(1,5,4),(2,6,3),(3,6,7),(0,4,2),(2,4,6),(1,3,5),(3,7,5)))+'</triangles></mesh></object>'
        PM+='<part id="%d" subtype="modifier_part"><metadata key="name" value="pieno"/><metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/><metadata key="sparse_infill_density" value="100%%"/><metadata key="sparse_infill_pattern" value="zig-zag"/></part>'%m
    OB+='<object id="%d" type="model"><mesh><vertices>'%a+''.join('<vertex x="%.7f" y="%.7f" z="%.7f"/>'%tuple(q) for q in v)+'</vertices><triangles>'+''.join('<triangle v1="%d" v2="%d" v3="%d"%s/>'%(*q,f' paint_color="{CODE[c]}"' if c else '') for q,c in zip(t,C))+'</triangles></mesh></object>'+'<object id="%d" type="model"><components><component objectid="%d"/>%s</components></object>'%(b,a,CO)
    IT+='<item objectid="%d" transform="1 0 0 0 1 0 0 0 1 %g 100 0" printable="1"/>'%(b,round(X0+W[k]/2,3));X0+=W[k]+12
    MO+='<object id="%d"><metadata key="name" value="%s"/><metadata key="extruder" value="1"/><part id="%d" subtype="normal_part"><metadata key="name" value="modello"/><metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/><metadata key="extruder" value="1"/></part>%s</object>'%(b,nome,a,PM)
    MI+='<model_instance><metadata key="object_id" value="%d"/><metadata key="instance_id" value="0"/></model_instance>'%b
H='<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021"><metadata name="Application">BambuStudio-02.09.02.62</metadata><metadata name="BambuStudio:3mfVersion">1</metadata><resources>'+OB+'</resources><build>'+IT+'</build></model>'
ms='<?xml version="1.0" encoding="UTF-8"?><config>'+MO+'<plate><metadata key="plater_id" value="1"/><metadata key="plater_name" value=""/><metadata key="locked" value="false"/>'+MI+'</plate></config>'

CT='<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>'
RL='<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
with zipfile.ZipFile(OUT,'w',zipfile.ZIP_DEFLATED) as o:
    for q,x in(('[Content_Types].xml',CT),('_rels/.rels',RL),('3D/3dmodel.model',H),('Metadata/project_settings.config',json.dumps(P,indent=1)),('Metadata/model_settings.config',ms)):o.writestr(q,x)
print('scritto',OUT,n,'filamenti',COL)
