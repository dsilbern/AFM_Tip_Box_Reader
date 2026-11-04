"""Offline OCR and conservative AFM label parser. Units are fixed in schema."""
import csv, io, json, re, shutil, subprocess, tempfile
from pathlib import Path
from PIL import Image, ImageOps, ImageFilter
FIELDS = {
 'thickness': ('Thickness', 'um', 'value_error', ['thickness','cxness','trickness']),
 'length': ('Length', 'um', 'value_error', ['length']),
 'width': ('Width', 'um', 'value_error', ['width']),
 'kc': ('Spring constant', 'N/m', 'range', ['force constant', 'spring constant', 'kc']),
 'fres': ('Resonance frequency', 'kHz', 'range', ['resonance frequency', 'resonant frequency', 'resonal frequency']),
 'tip_height': ('Tip height', 'um', 'range', ['tip height']),
 'tip_radius': ('Tip radius', 'nm', 'range', ['tip radius', 'radius of curvature'])}
NUM = r'(\d+(?:\.\d+)?)'
def blank():
 return {'schema_version':2, 'app_version':'1.1', 'premounted_afm_specific':None, 'manufacturer':'', 'lab':'', 'storage_compartment':'', 'position_row':'', 'position_column':None, 'tip_array_rows':None, 'tip_array_columns':None, 'number_of_tips':None, 'tip_geometry':'sharp', 'tip_material_detail':'', 'particle_diameter_um':None, 'particle_tolerance_percent':None, 'particle_source':'missing', 'warnings':[], 'geometry':'cantilever', 'cantilever_material':'Si', 'tip_material':'Si', 'tip_coating':'', 'detector_coating':'', 'type':'', 'serial':'', 'measurements':{k:{'unit':u, 'kind':kind, 'first':None, 'second':None, 'source':'missing', 'evidence':''} for k,(_,u,kind,_) in FIELDS.items()}, 'defaults':['geometry','cantilever_material','tip_material','tip_geometry'], 'ocr_text':'', 'reviewed':False}
def parse(text):
 d=blank(); d['ocr_text']=text
 s=text.lower().replace(',', '.').replace('μ','u').replace('µ','u').replace('−','-').replace('–','-').replace('—','-')
 for key,(_,unit,kind,aliases) in FIELDS.items():
  label='(?:'+'|'.join(re.escape(a) for a in aliases)+')'
  # Require the expected printed unit: do not silently reinterpret nm as um.
  units={'um':r'(?:um|ym|pm|yum)','nm':r'nm','kHz':r'khz','N/m':r'n\s*/\s*m'}[unit]
  sep=r'(?:±|\+\s*/\s*-|\+|=|-)' if kind=='value_error' else '-'
  m=re.search(label+r'\s*[:=]?\s*'+NUM+r'\s*'+sep+r'\s*'+NUM+r'\s*'+units+r'\b',s)
  if m:
   d['measurements'][key].update(first=float(m[1]),second=float(m[2]),source='ocr',evidence=m[0])
   if kind=='value_error' and ('thickness'==key and not m[0].startswith('thickness') or '=' in m[0] or '-' in m[0] or re.search(r'\b(?:ym|pm)\b',m[0])):
    d['measurements'][key]['source']='ocr_normalized'; d['warnings'].append(key+': OCR symbols normalized; verify against photo.')
 if re.search(r'v[ -]shaped',s): d['geometry']='v-shaped'; d['defaults'].remove('geometry')
 if re.search(r'\bsilicon\b|\bsi\b',s):
  d['defaults'].remove('cantilever_material')
 # Only claim tip material when explicitly labelled.
 m=re.search(r'tip material\s*[:=]\s*(silicon|si|none|[^\n/]+)',s)
 if m:
  d['tip_material']='Si' if m[1] in ('silicon','si') else ('none' if m[1]=='none' else 'else'); d['defaults'].remove('tip_material')
 m=re.search(r'tip side\s*:\s*([^\n]+)',s)
 if m: d['tip_coating']=m[1].strip()
 m=re.search(r'detector(?: side)?\s*:\s*([^\n]+)',s)
 if m:
  v=m[1]; d['detector_coating']='Cr/Au' if re.search(r'cr\s*/\s*au',v) else 'Al' if re.search(r'\bal\b|aluminium|aluminum',v) else 'none' if re.search(r'none|uncoated',v) else 'else'
 for key,pattern in [('type',r'type\s*:\s*([^\s]+)'),('serial',r's/n\s*:\s*([^\n]+)')]:
  m=re.search(pattern,text,re.I)
  if m:d[key]=re.sub(r'\s+','',m[1]) if key=='serial' else m[1]
 for manufacturer in ('nanosensors','nanotools','nanoandmore'):
  if manufacturer in re.sub(r'\s+','',s):d['manufacturer']=manufacturer;break
 if 'colloidal' in s:
  d['tip_geometry']='colloidal';d['defaults'].remove('tip_geometry');d['tip_material']='else';d['defaults'].remove('tip_material') if 'tip_material' in d['defaults'] else None
  m=re.search(r'diameter\s*:\s*[_ ]*'+NUM+r'\s*(?:um|ym|pm|yum)\b',s)
  t=re.search(r'range\s*:\s*[_ ]*(?:±|=|\+|-)?\s*'+NUM+r'\s*%',s)
  if m:d['particle_diameter_um']=float(m[1]);d['particle_source']='ocr'
  if t:d['particle_tolerance_percent']=float(t[1]);d['particle_source']='ocr'
  # Only explicit checked markers; listing alternatives alone proves no material.
  m=re.search(r'(?:☑|\[x\])\s*(sio[₂2]|gold|ps|pmma|borosilicate glass)',s)
  if m:d['tip_material_detail']='SiO2' if m[1] in ('sio2','sio₂') else m[1]
  if not d['tip_material_detail']:d['warnings'].append('Colloidal particle material: verify the selected checkbox.')
  derive_particle_radius(d)
 return d

def derive_particle_radius(d):
 diameter=d.get('particle_diameter_um');tolerance=d.get('particle_tolerance_percent')
 radius=d['measurements']['tip_radius']
 if diameter is not None and tolerance is not None:
  if diameter<=0 or not 0<=tolerance<=100:raise ValueError('Particle diameter must be positive and tolerance between 0 and 100%.')
  r=diameter*500
  radius.update(first=round(r*(1-tolerance/100),8),second=round(r*(1+tolerance/100),8),source='derived',evidence='Particle diameter / 2; percent tolerance applied to diameter.')
 elif radius['source']=='derived':radius.update(first=None,second=None,source='missing',evidence='')

def load_image(path):
 with Image.open(path) as im: return ImageOps.exif_transpose(im).convert('RGB')
def tesseract_executable():
 exe=shutil.which('tesseract')
 if not exe:raise RuntimeError('Tesseract is missing. Install it in the same environment as the application.')
 return exe

def ocr(image,psm=6):
 with tempfile.TemporaryDirectory() as tmp:
  p=Path(tmp)/'label.png';image.save(p)
  result=subprocess.run([tesseract_executable(),str(p),'stdout','-l','eng','--psm',str(psm)],capture_output=True,text=True,timeout=60)
  if result.returncode:raise RuntimeError(result.stderr)
  return result.stdout

def label_crop(image):
 """Find a light connected label near the image centre, otherwise keep full image."""
 from collections import deque
 small=ImageOps.grayscale(image);small.thumbnail((320,320))
 w,h=small.size;px=small.load();cx,cy=w//2,h//2
 values=[px[x,y] for x in range(w//3,2*w//3) for y in range(h//3,2*h//3)]
 threshold=max(65,min(175,sorted(values)[len(values)//2]*0.65))
 seeds=[(x,y) for y in range(max(0,cy-15),min(h,cy+16)) for x in range(max(0,cx-15),min(w,cx+16)) if px[x,y]>threshold]
 if not seeds:return image
 seed=min(seeds,key=lambda p:(p[0]-cx)**2+(p[1]-cy)**2)
 seen={seed};q=deque([seed]);xs=[];ys=[]
 while q:
  x,y=q.popleft();xs.append(x);ys.append(y)
  for xx,yy in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
   if 0<=xx<w and 0<=yy<h and (xx,yy) not in seen and px[xx,yy]>threshold:seen.add((xx,yy));q.append((xx,yy))
 if len(seen)<w*h*.15:return image
 box=(min(xs),min(ys),max(xs)+1,max(ys)+1)
 if (box[2]-box[0])*(box[3]-box[1])>w*h*.95:return image
 sx,sy=image.width/w,image.height/h
 return image.crop((max(0,int(box[0]*sx)-5),max(0,int(box[1]*sy)-5),min(image.width,int(box[2]*sx)+5),min(image.height,int(box[3]*sy)+5)))

def score(d):
 return sum(v['first'] is not None for v in d['measurements'].values())*10+bool(d['type'])+bool(d['detector_coating'])+bool(d.get('particle_diameter_um'))*5

def checkbox_material(image):
 """Recognize a five-box SiO2/gold/PS/PMMA/glass row with one checked box.
 Returns no result when structure or mark is ambiguous. Only used on colloidal labels.
 """
 from collections import deque
 im=ImageOps.autocontrast(ImageOps.grayscale(image));im.thumbnail((1600,1600))
 w,h=im.size;px=im.load();seen=set();boxes=[]
 for y in range(h):
  for x in range(w):
   if px[x,y]>=90 or (x,y) in seen:continue
   q=deque([(x,y)]);seen.add((x,y));points=[]
   while q:
    xx,yy=q.popleft();points.append((xx,yy))
    for a,b in ((xx-1,yy),(xx+1,yy),(xx,yy-1),(xx,yy+1)):
     if 0<=a<w and 0<=b<h and (a,b) not in seen and px[a,b]<90:seen.add((a,b));q.append((a,b))
   if len(points)<20:continue
   x0=min(a for a,b in points);x1=max(a for a,b in points);y0=min(b for a,b in points);y1=max(b for a,b in points)
   bw,bh=x1-x0+1,y1-y0+1
   if not (10<=bw<=42 and 10<=bh<=42 and .8<bw/bh<1.25):continue
   edge=2
   top=sum(any(px[a,b]<90 for b in range(y0,min(y0+edge+1,y1+1))) for a in range(x0,x1+1))/bw
   bottom=sum(any(px[a,b]<90 for b in range(max(y0,y1-edge),y1+1)) for a in range(x0,x1+1))/bw
   left=sum(any(px[a,b]<90 for a in range(x0,min(x0+edge+1,x1+1))) for b in range(y0,y1+1))/bh
   right=sum(any(px[a,b]<90 for a in range(max(x0,x1-edge),x1+1)) for b in range(y0,y1+1))/bh
   if min(top,bottom,left,right)<.8:continue
   inset=max(3,int(min(bw,bh)*.25));inner=[px[a,b]<90 for a in range(x0+inset,x1-inset+1) for b in range(y0+inset,y1-inset+1)]
   if inner:boxes.append((x0,(y0+y1)/2,bw,bh,sum(inner)/len(inner)))
 for box in boxes:
  row=sorted([b for b in boxes if abs(b[1]-box[1])<max(5,box[3]*.35)],key=lambda b:b[0])
  if len(row)!=5:continue
  checked=[i for i,b in enumerate(row) if b[4]>.17]
  if len(checked)==1 and all(b[4]<.1 for i,b in enumerate(row) if i!=checked[0]):
   return ['SiO2','gold','PS','PMMA','borosilicate glass'][checked[0]]
 return ''

def recognize(image,auto=True,progress=None):
 candidates=[]
 for angle in ([0,90,180,270] if auto else [0]):
  if progress:progress('Checking orientation '+str(angle)+'° …')
  oriented=image.rotate(-angle,expand=True)
  gray=ImageOps.autocontrast(ImageOps.grayscale(label_crop(oriented)))
  txt=ocr(gray);data=parse(txt);candidates.append((score(data),angle,data,gray,txt))
 _,angle,data,gray,txt=max(candidates,key=lambda x:x[0])
 if progress:progress('Refining label recognition …')
 # Additional passes supply missing fields; disagreement is retained as a warning.
 factor=min(2.0,2600/max(gray.size));large=gray.resize((max(1,int(gray.width*factor)),max(1,int(gray.height*factor))),Image.Resampling.LANCZOS)
 variants=[(large.filter(ImageFilter.UnsharpMask(radius=1,percent=140,threshold=3)),6),(large.point(lambda p:255 if p>130 else 0),6),(large,11)]
 texts=[txt];passes=[data]
 for variant,psm in variants:
  text=ocr(variant,psm);texts.append(text);passes.append(parse(text))
 best=max(passes,key=score);data=best
 for candidate in passes:
  for key,m in candidate['measurements'].items():
   existing=data['measurements'][key]
   if existing['first'] is None and m['first'] is not None:data['measurements'][key]=dict(m)
   elif existing['first'] is not None and m['first'] is not None and (existing['first'],existing['second'])!=(m['first'],m['second']):
    data['warnings'].append(key+': OCR passes disagree; verify against photo.')
  for key in ('type','serial','detector_coating','tip_coating','manufacturer','particle_diameter_um','particle_tolerance_percent'):
   if data.get(key) in ('',None) and candidate.get(key) not in ('',None):data[key]=candidate[key]
 from collections import Counter
 for key in FIELDS:
  values=[(p['measurements'][key]['first'],p['measurements'][key]['second']) for p in passes if p['measurements'][key]['first'] is not None]
  if not values:continue
  counts=Counter(values);chosen=max(counts,key=lambda v:counts[v])
  supporting=[p['measurements'][key] for p in passes if (p['measurements'][key]['first'],p['measurements'][key]['second'])==chosen]
  data['measurements'][key]=dict(next((m for m in supporting if m['source']=='ocr'),supporting[0]))
 data['ocr_text']=texts[passes.index(best)]
 data['ocr_passes']=texts
 data['rotation_clockwise']=angle
 if data['tip_geometry']=='colloidal':
  if progress:progress('Checking particle material checkbox …')
  material=checkbox_material(gray)
  if material:
   data['tip_material_detail']=material;data['particle_material_source']='checkbox';data['warnings']=[v for v in data['warnings'] if not v.startswith('Colloidal particle material:')]
   data['warnings'].append('Particle material identified by checkbox layout; verify against photo.')
  derive_particle_radius(data)
 data['warnings']=list(dict.fromkeys(data['warnings']))
 return data

def validate(d):
 for key in ('position_column','tip_array_rows','tip_array_columns'):
  value=d.get(key)
  if value is not None and (isinstance(value,bool) or not isinstance(value,int) or value<1):raise ValueError(key+': enter a positive integer.')
 row=d.get('position_row','')
 if row and not re.fullmatch(r'[A-Za-z]+',row):raise ValueError('Position row: use letters only.')
 a,b=d.get('tip_array_rows'),d.get('tip_array_columns')
 if (a is None)!=(b is None):raise ValueError('Tip array: enter both rows and columns or leave both blank.')
 d['number_of_tips']=a*b if a is not None and b is not None else None
 if d.get('premounted_afm_specific') not in (None,True,False):raise ValueError('Premounted / AFM-specific: choose Yes or No.')
 import math
 for key in ('particle_diameter_um','particle_tolerance_percent'):
  v=d.get(key)
  if v is not None and (not math.isfinite(v) or v<0):raise ValueError(key+': enter a finite, non-negative number.')
 if d.get('particle_diameter_um') is not None and d['particle_diameter_um']==0:raise ValueError('Particle diameter must be positive.')
 if d.get('particle_tolerance_percent') is not None and d['particle_tolerance_percent']>100:raise ValueError('Particle tolerance must be at most 100%.')
 for key,m in d['measurements'].items():
  a,b=m['first'],m['second']
  if (a is None)!=(b is None):raise ValueError(f'{key}: enter both values or leave both blank.')
  if a is not None:
   import math
   if not all(math.isfinite(x) and x>=0 for x in (a,b)):raise ValueError(f'{key}: use finite, non-negative numbers.')
   if m['kind']=='range' and a>b:raise ValueError(f'{key}: lower bound exceeds upper bound.')

def export(d,path):
 validate(d); path=Path(path)
 if path.suffix.lower()=='.csv':
  row={k:v for k,v in d.items() if k not in ('measurements','ocr_text','ocr_passes','defaults')}
  row['defaults']=','.join(d['defaults']);row['warnings']=' | '.join(d.get('warnings',[]))
  for key,m in d['measurements'].items():
   for name,v in m.items():row[f'{key}_{name}']=v
  # Protect text cells against spreadsheet formula evaluation.
  row={k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for k,v in row.items()}
  with path.open('w',encoding='utf-8-sig',newline='') as f:
   w=csv.DictWriter(f,fieldnames=list(row),delimiter=';');w.writeheader();w.writerow(row)
 else:path.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':
 import argparse
 p=argparse.ArgumentParser();p.add_argument('photo');p.add_argument('-o','--output',default='record.json');a=p.parse_args()
 d=recognize(load_image(a.photo));export(d,a.output);print(json.dumps(d,ensure_ascii=False,indent=2))
