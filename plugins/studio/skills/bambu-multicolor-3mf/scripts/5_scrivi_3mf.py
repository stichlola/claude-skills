"""py 5_scrivi_3mf.py CARTELLA USCITA.3mf "Nome" [profilo.json] -> progetto Bambu Studio gia' dipinto (paint_color per triangolo)
Il profilo e' il project_settings.config di un 3mf con filamenti dello stesso tipo: qui si allunga a quanti colori servono."""
import sys,os,numpy as np,json,zipfile
D,OUT,NOME=sys.argv[1:4];PF=sys.argv[4] if len(sys.argv)>4 else os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','profili','p3c_safe_012.json')
if os.path.exists(OUT):sys.exit('esiste gia: '+OUT)
P=json.load(open(PF,encoding='utf8'));z=np.load(D+'/stampa.npz');COL=[str(c) for c in z['colori']];n=len(COL)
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
v,t,C=z['v'],z['t'],z['C'];v=v-np.r_[(v.min(0)+v.max(0))[:2]/2,v[:,2].min()]
O='<object id="1" type="model"><mesh><vertices>'+''.join('<vertex x="%.5f" y="%.5f" z="%.5f"/>'%tuple(a) for a in v)+'</vertices><triangles>'+''.join('<triangle v1="%d" v2="%d" v3="%d"%s/>'%(*a,f' paint_color="{CODE[c]}"' if c else '') for a,c in zip(t,C))+'</triangles></mesh></object>'
H='<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021"><metadata name="Application">BambuStudio-02.09.02.62</metadata><metadata name="BambuStudio:3mfVersion">1</metadata><resources>'+O+'<object id="10" type="model"><components><component objectid="1"/></components></object></resources><build><item objectid="10" transform="1 0 0 0 1 0 0 0 1 128 100 0" printable="1"/></build></model>'
ms='<?xml version="1.0" encoding="UTF-8"?><config><object id="10"><metadata key="name" value="'+NOME+'"/><metadata key="extruder" value="1"/><part id="1" subtype="normal_part"><metadata key="name" value="modello"/><metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/><metadata key="extruder" value="1"/></part></object><plate><metadata key="plater_id" value="1"/><metadata key="plater_name" value=""/><metadata key="locked" value="false"/><model_instance><metadata key="object_id" value="10"/><metadata key="instance_id" value="0"/></model_instance></plate></config>'

CT='<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>'
RL='<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
with zipfile.ZipFile(OUT,'w',zipfile.ZIP_DEFLATED) as o:
    for q,x in(('[Content_Types].xml',CT),('_rels/.rels',RL),('3D/3dmodel.model',H),('Metadata/project_settings.config',json.dumps(P,indent=1)),('Metadata/model_settings.config',ms)):o.writestr(q,x)
print('scritto',OUT,n,'filamenti',COL)
