"""Offline OCR and conservative AFM label parser. Units are fixed in schema."""
import csv, io, json, re, shutil, subprocess, tempfile
from pathlib import Path
from PIL import Image, ImageOps, ImageFilter
from tip_class import generate_tip_class
from parsing_rules import (
    apply_manufacturer_rules,
)

FIELDS = {

    # Dimensions
    'thickness': (
        'Thickness',
        'um',
        'value_error',
        ['thickness', 'cxness', 'trickness']
    ),
    'length': (
        'Length',
        'um',
        'value_error',
        ['length', 'l']
    ),
    'width': (
        'Width',
        'um',
        'value_error',
        ['width', 'w']
    ),
    # Mechanical
    'spring_constant': (
        'Spring constant',
        'N/m',
        'range',
        [
            'spring constant',
            'force constant',
            'kc',
            'k'
        ]
    ),
    'resonance_frequency': (
        'Resonance frequency',
        'kHz',
        'range',
        [
            'resonance frequency',
            'resonant frequency',
            'resonal frequency',
            'res. freq.',
            'f'
        ]
    ),
    # Sharp tip specific
    'tip_height': (
        'Tip height',
        'um',
        'range',
        ['tip height']
    ),
    'tip_radius': (
        'Tip radius',
        'nm',
        'range',
        [
            'tip radius',
            'radius of curvature'
        ]
    )
}
NUM = r'(\d+(?:\.\d+)?)'

def blank():
 return {

  'schema_version': 2,
  'app_version': '1.1',
  # -------------------------------------------------
  # AFM_TIP_BOX
  # -------------------------------------------------
  'responsible_person': '',
  'manufacturer': '',
  'manufacturer_info': '',
  'multi_cantilever': False,
  'cantilever_variant': '',
  'tip_class': '',
  'premounted_type': None,
  # -------------------------------------------------
  # Inventory
  # -------------------------------------------------
  'lab': '',
  'storage_compartment': '',
  'number_of_tips': None,
  # -------------------------------------------------
  # Geometry
  # -------------------------------------------------
  'base_shape': 'RECTANGULAR',
  'tip_shape': 'SHARP',
  'base_material': 'Si',
  'tip_material': 'Si',
  'tip_coating': '',
  'detector_coating': '',
  # -------------------------------------------------
  # Colloidal probes
  # -------------------------------------------------
  'particle_diameter_um': None,
  'particle_tolerance_percent': None,
  'particle_material': '',
  # -------------------------------------------------
  # readouts
  # -------------------------------------------------
  'readouts': {
   k: {
    'unit': u,
    'kind': kind,
    'first': None,
    'second': None,
    'source': 'missing',
    'evidence': ''
   }
   for k, (_, u, kind, _) in FIELDS.items()
  },
  # -------------------------------------------------
  # Parser intern
  # -------------------------------------------------
  'warnings': [],
  'defaults': [
   'base_shape',
   'base_material',
   'tip_material',
   'tip_shape',
  ],
  'ocr_text': '',
  'reviewed': False,
 }


def parse(text):
 d = blank()

 d["ocr_text"] = text

 s = (
  text.lower()
  .replace(",", ".")
  .replace("μ", "u")
  .replace("µ", "u")
  .replace("−", "-")
  .replace("–", "-")
  .replace("—", "-")
 )

 # --------------------------------------------------
 # Readouts
 # --------------------------------------------------

 for key, (_, unit, kind, aliases) in FIELDS.items():

  label = (
          "(?:"
          + "|".join(
   re.escape(a)
   for a in aliases
  )
          + ")"
  )

  units = {
   "um": r"(?:um|ym|pm|yum)",
   "nm": r"nm",
   "kHz": r"khz",
   "N/m": r"n\s*(?:/\s*i?|i)\s*m",
  }[unit]

  sep = (
   r"(?:±|\+\s*/\s*-|\+|=|-)"
   if kind == "value_error"
   else "-"
  )

  # ----------------------------------------------
  # Range value
  # ----------------------------------------------

  m = re.search(
   label
   + r"\s*[:=]?\s*"
   + NUM
   + r"\s*"
   + sep
   + r"\s*"
   + NUM
   + r"\s*"
   + units
   + r"\b",
   s,
  )

  if m and (kind != "value_error" or float(m[2]) <= float(m[1])):

   d["readouts"][key].update(
    first=float(m[1]),
    second=float(m[2]),
    source="ocr",
    evidence=m[0],
   )

   if (
           kind == "value_error"
           and (
           "=" in m[0]
           or "-"
           in m[0]
           or re.search(
    r"\b(?:ym|pm)\b",
    m[0],
   )
   )
   ):
    d["readouts"][key][
     "source"
    ] = "ocr_normalized"

    d["warnings"].append(
     key
     + ": OCR symbols normalized; verify against photo."
    )

   continue

  # ----------------------------------------------
  # Single value
  # ----------------------------------------------

  single = re.search(
   label
   + r"\s*[:=]?\s*"
   + NUM
   + r"\s*"
   + units
   + r"\b",
   s,
  )

  if single:
   value = float(single[1])

   #
   # BudgetSensors,
   # OPUS etc.
   #
   tolerance = value * 0.10

   d["readouts"][key].update(
    first=round(
     value - tolerance,
     8,
    ),
    second=round(
     value + tolerance,
     8,
    ),
    source="ocr_assumed",
    evidence=single[0],
   )

   d["warnings"].append(
    f"{key}: default ±10% tolerance assumed."
   )

 # --------------------------------------------------
 # Geometry
 # --------------------------------------------------

 if re.search(
         r"v[ -]shaped",
         s,
 ):

  d["base_shape"] = (
   "V_SHAPED"
  )

  if (
          "base_shape"
          in d["defaults"]
  ):
   d["defaults"].remove(
    "base_shape"
   )

 # --------------------------------------------------
 # Manufacturer-specific rules
 # --------------------------------------------------

 apply_manufacturer_rules(
  d,
  text,
  s,
 )

 # --------------------------------------------------
 # Colloidal
 # --------------------------------------------------

 if (
         "colloidal" in s
         or "colloidal particle" in s
 ):

  d["tip_shape"] = (
   "COLLOIDAL"
  )

  if (
          "tip_shape"
          in d["defaults"]
  ):
   d["defaults"].remove(
    "tip_shape"
   )

  m = re.search(
   r"diameter\s*[:=]?\s*[_ ]*"
   + NUM
   + r"\s*(?:um|ym|pm|yum)\b",
   s,
  )

  if m:
   d[
    "particle_diameter_um"
   ] = float(m[1])

  t = re.search(
   r"range\s*[:=]?\s*[_ ]*"
   r"(?:±|=|\+|-)?\s*"
   + NUM
   + r"\s*%",
   s,
  )

  if t:
   d[
    "particle_tolerance_percent"
   ] = float(t[1])

  m = re.search(
   r"(?:☑|\[x\])\s*"
   r"(sio[₂2]|gold|ps|pmma|"
   r"borosilicate glass)",
   s,
  )

  if m:
   d["particle_material"] = (
    "SiO2"
    if m[1]
       in (
        "sio2",
        "sio₂",
       )
    else m[1]
   )

  derive_particle_radius(d)

 else:

  if (
          d["tip_shape"]
          != "SPHERICAL"
  ):
   d["tip_shape"] = (
    "SHARP"
   )

 return d


def derive_particle_radius(d):
 diameter=d.get('particle_diameter_um');tolerance=d.get('particle_tolerance_percent')
 radius=d['readouts']['tip_radius']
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
 """
 Estimate OCR quality.

 Higher score means:
 - more recognised physical properties
 - more metadata found
 - better colloidal recognition
 """

 score = 0

 score += (
         sum(
          v["first"] is not None
          for v in d["readouts"].values()
         ) * 10
 )

 score += bool(d.get("manufacturer")) * 5

 score += bool(d.get("manufacturer_info")) * 4

 score += bool(d.get("detector_coating"))

 score += bool(d.get("tip_coating"))

 score += bool(
  d.get("particle_diameter_um")
 ) * 5

 score += bool(
  d.get("particle_material")
 ) * 3

 return score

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


def recognize(image, auto=True, progress=None):
 angles = (0, 90, 180, 270) if auto else (0,)
 # Crop once. The original framing is also useful when a label has shadows,
 # glare, multiple printed sections, or an off-centre position.
 regions = (label_crop(image), image)
 if regions[0].size == image.size:
  regions = (image,)

 def prepare(region, angle, size):
  gray = ImageOps.grayscale(region)
  gray.thumbnail((size, size), Image.Resampling.LANCZOS)
  return ImageOps.autocontrast(gray.rotate(-angle, expand=True), cutoff=1)

 def text_score(text):
  words = re.findall(
   r"\b(?:technical|material|silicon|coating|cantilever|thickness|"
   r"length|width|frequency|constant|serial|probe|probes|model|type)\b",
   text.lower(),
  )
  return len(set(words))

 orientations = []
 for angle in angles:
  if progress:
   progress(f"Checking orientation {angle}° …")
  for region in regions:
   text = ocr(prepare(region, angle, 1700), 11)
   parsed = parse(text)
   orientations.append((score(parsed) + 2 * text_score(text), angle, text, parsed))

 if max(candidate[0] for candidate in orientations) < 15:
  for angle in angles:
   text = ocr(prepare(image, angle, 2000), 6)
   parsed = parse(text)
   orientations.append((score(parsed) + 2 * text_score(text), angle, text, parsed))

 _, angle, _, _ = max(orientations, key=lambda candidate: candidate[0])
 results = [(text, parsed) for _, rotation, text, parsed in orientations if rotation == angle]

 if progress:
  progress("Refining label recognition …")

 gray = prepare(regions[0], angle, 2600)
 for region in regions:
  large = prepare(region, angle, 2600)
  for variant, psm in (
   (large, 11),
   (large, 6),
   (large.filter(ImageFilter.UnsharpMask(radius=1, percent=140, threshold=3)), 11),
  ):
   text = ocr(variant, psm)
   results.append((text, parse(text)))

 best_text, best = max(results, key=lambda item: score(item[1]) + text_score(item[0]))
 data = dict(best)
 data["readouts"] = dict(best["readouts"])
 data["warnings"] = [
  warning for warning in best["warnings"]
  if not warning.endswith(("default ±10% tolerance assumed.",
                           "OCR symbols normalized; verify against photo."))
 ]

 from collections import Counter

 for key in FIELDS:
  measurements = [
   parsed["readouts"][key]
   for _, parsed in results
   if parsed["readouts"][key]["first"] is not None
  ]
  if not measurements:
   continue

  def values(measurement):
   return measurement["first"], measurement["second"]

  # A guessed tolerance is weaker evidence than an explicitly printed one.
  explicit = [m for m in measurements if m["source"] != "ocr_assumed"]
  eligible = explicit or measurements
  if key == "tip_radius" and data["manufacturer"] == "nanotools":
   eligible = [m for m in eligible if m["first"] != m["second"]] or eligible
  counts = Counter(values(m) for m in eligible)
  preferred = best["readouts"][key]
  chosen = max(eligible, key=lambda m: (
   counts[values(m)], values(m) == values(preferred), m["source"] == "ocr",
  ))
  data["readouts"][key] = dict(chosen)
  if len(counts) > 1:
   data["warnings"].append(f"{key}: OCR passes disagree; verify against photo.")
  if chosen["source"] == "ocr_assumed":
   data["warnings"].append(f"{key}: default ±10% tolerance assumed.")
  if chosen["source"] == "ocr_normalized":
   data["warnings"].append(f"{key}: OCR symbols normalized; verify against photo.")

 ranked = sorted(results, key=lambda item: score(item[1]), reverse=True)
 if not data["manufacturer"]:
  data["manufacturer"] = next(
   (candidate["manufacturer"] for _, candidate in ranked if candidate["manufacturer"]), ""
  )
 for _, candidate in ranked:
  if candidate["manufacturer"] != data["manufacturer"]:
   continue
  data["multi_cantilever"] |= candidate["multi_cantilever"]
  for key in (
   "manufacturer_info", "tip_coating", "detector_coating",
   "particle_diameter_um", "particle_tolerance_percent", "particle_material",
  ):
   if data.get(key) in ("", None) and candidate.get(key) not in ("", None):
    data[key] = candidate[key]
  current_info = data["manufacturer_info"]
  candidate_info = candidate["manufacturer_info"]
  if current_info and candidate_info.startswith(current_info):
   data["manufacturer_info"] = candidate_info

 if data["multi_cantilever"]:
  data["warnings"].append("Multiple cantilevers detected; review the separate values on the label.")
 if any(
  candidate["manufacturer"] == data["manufacturer"]
  and candidate["manufacturer_info"]
  and not data["manufacturer_info"].startswith(candidate["manufacturer_info"])
  for _, candidate in results
 ):
  data["warnings"].append("OCR passes disagree on the model or serial number; verify against photo.")

 data["ocr_text"] = best_text
 data["ocr_passes"] = [text for text, _ in results]
 data["rotation_clockwise"] = angle

 # --------------------------------------------------
 # Colloidal material checkbox
 # --------------------------------------------------

 if data["tip_shape"] == "COLLOIDAL":

  if progress:
   progress(
    "Checking particle material checkbox …"
   )

  material = checkbox_material(
   gray
  )

  if material:
   data[
    "particle_material"
   ] = material

   data["warnings"] = [

    w

    for w in data["warnings"]

    if not w.startswith(
     "Colloidal particle material"
    )
   ]

   data["warnings"].append(
    "Particle material identified by checkbox layout; verify against photo."
   )

  derive_particle_radius(data)

 # --------------------------------------------------
 # Cleanup
 # --------------------------------------------------

 data["warnings"] = list(
  dict.fromkeys(
   data["warnings"]
  )
 )

 return data


def validate(d):
 import math

 # --------------------------------------------------
 # Premounted Type
 # --------------------------------------------------

 if (
         d.get("premounted_type") is not None
         and not isinstance(
  d["premounted_type"],
  str
 )
 ):
  raise ValueError(
   "Premounted type must be empty or a vocabulary value."
  )

 # --------------------------------------------------
 # Number of tips
 # --------------------------------------------------

 n = d.get("number_of_tips")

 if (
         n is not None
         and (
         not isinstance(n, int)
         or n < 1
 )
 ):
  raise ValueError(
   "Number of tips must be a positive integer."
  )

 # --------------------------------------------------
 # Colloidal properties
 # --------------------------------------------------

 for key in (
   "particle_diameter_um",
   "particle_tolerance_percent",
 ):

  v = d.get(key)

  if (
          v is not None
          and (
          not math.isfinite(v)
          or v < 0
  )
  ):
   raise ValueError(
    f"{key}: enter a finite, non-negative number."
   )

 if (
         d.get("particle_diameter_um") is not None
         and d["particle_diameter_um"] == 0
 ):
  raise ValueError(
   "Particle diameter must be positive."
  )

 if (
         d.get("particle_tolerance_percent") is not None
         and d["particle_tolerance_percent"] > 100
 ):
  raise ValueError(
   "Particle tolerance must be at most 100%."
  )

 # --------------------------------------------------
 # readouts
 # --------------------------------------------------

 for key, m in d["readouts"].items():

  a = m["first"]
  b = m["second"]

  if (a is None) != (b is None):
   raise ValueError(
    f"{key}: enter both values or leave both blank."
   )

  if a is None:
   continue

  if not all(
          math.isfinite(x)
          and x >= 0
          for x in (a, b)
  ):
   raise ValueError(
    f"{key}: use finite, non-negative numbers."
   )

  if (
          m["kind"] == "range"
          and a > b
  ):
   raise ValueError(
    f"{key}: lower bound exceeds upper bound."
   )

 # --------------------------------------------------
 # Tip Shape consistency
 # --------------------------------------------------

 if d.get("tip_shape") == "COLLOIDAL":

  if d.get("particle_diameter_um") is None:
   raise ValueError(
    "Colloidal probes require a particle diameter."
   )

 # --------------------------------------------------
 # Manufacturer information
 # --------------------------------------------------

 manufacturer = d.get("manufacturer")

 if (
         manufacturer is not None
         and not isinstance(manufacturer, str)
 ):
  raise ValueError(
   "Manufacturer must be text."
  )

 manufacturer_info = d.get(
  "manufacturer_info"
 )

 if (
         manufacturer_info is not None
         and not isinstance(
  manufacturer_info,
  str
 )
 ):
  raise ValueError(
   "Manufacturer information must be text."
  )

def export(d,path):
 validate(d); path=Path(path)
 if path.suffix.lower()=='.csv':
  row={k:v for k,v in d.items() if k not in ('readouts','ocr_text','ocr_passes','defaults')}
  row['defaults']=','.join(d['defaults']);row['warnings']=' | '.join(d.get('warnings',[]))
  for key,m in d['readouts'].items():
   for name,v in m.items():row[f'{key}_{name}']=v
  # Protect text cells against spreadsheet formula evaluation.
  row={k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for k,v in row.items()}
  with path.open('w',encoding='utf-8-sig',newline='') as f:
   w=csv.DictWriter(f,fieldnames=list(row),delimiter=';');w.writeheader();w.writerow(row)
 else:path.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')


def to_afm_tip_box(d):
 """
 Convert OCR/parser output into AFM_TIP_BOX properties.
 """

 m = d["readouts"]

 return {

  # --------------------------------------------------
  # General
  # --------------------------------------------------

  "RESPONSIBLE_PERSON":
   d.get("responsible_person"),

  "MANUFACTURER":
   d.get("manufacturer"),

  "MANUFACTURER_INFO":
   d.get("manufacturer_info"),

  "TIP_CLASS":
   generate_tip_class(d),

  "PREMOUNTED_TYPE":
   d.get("premounted_type"),

  # --------------------------------------------------
  # Inventory
  # --------------------------------------------------

  "LAB":
   d.get("lab"),

  "STORAGE_COMPARTMENT":
   d.get("storage_compartment"),

  "NUMBER_OF_TIPS":
   d.get("number_of_tips"),

  # --------------------------------------------------
  # Geometry
  # --------------------------------------------------

  "BASE_SHAPE":
   d.get("base_shape"),

  "TIP_SHAPE":
   d.get("tip_shape"),

  "BASE_MATERIAL":
   d.get("base_material"),

  "TIP_MATERIAL":
   d.get("tip_material"),

  "TIP_COATING":
   d.get("tip_coating"),

  "DETECTOR_COATING":
   d.get("detector_coating"),

  # --------------------------------------------------
  # Dimensions
  # --------------------------------------------------

  "THICKNESS":
   m["thickness"]["first"],

  "THICKNESS_ERROR":
   m["thickness"]["second"],

  "LENGTH":
   m["length"]["first"],

  "LENGTH_ERROR":
   m["length"]["second"],

  "WIDTH":
   m["width"]["first"],

  "WIDTH_ERROR":
   m["width"]["second"],

  # --------------------------------------------------
  # Mechanical properties
  # --------------------------------------------------

  "SPRING_CONSTANT_LOW":
   m["spring_constant"]["first"],

  "SPRING_CONSTANT_HIGH":
   m["spring_constant"]["second"],

  "RESONANCE_FREQUENCY_LOW":
   m["resonance_frequency"]["first"],

  "RESONANCE_FREQUENCY_HIGH":
   m["resonance_frequency"]["second"],

  # --------------------------------------------------
  # Sharp tips
  # --------------------------------------------------

  "TIP_HEIGHT_LOW":
   m["tip_height"]["first"],

  "TIP_HEIGHT_HIGH":
   m["tip_height"]["second"],

  "TIP_RADIUS_LOW":
   m["tip_radius"]["first"],

  "TIP_RADIUS_HIGH":
   m["tip_radius"]["second"],

  # --------------------------------------------------
  # Colloidal probes
  # --------------------------------------------------

  "PARTICLE_DIAMETER":
   d.get("particle_diameter_um"),

  "PARTICLE_DIAMETER_TOLERANCE":
   d.get("particle_tolerance_percent"),

  "PARTICLE_MATERIAL":
   d.get("particle_material"),
 }

if __name__=='__main__':

 import argparse

 p=argparse.ArgumentParser()
 p.add_argument('photo')
 p.add_argument('-o','--output',default='record.json')

 a=p.parse_args()

 d=recognize(load_image(a.photo))

 export(d,a.output)

 box = to_afm_tip_box(d)

 print("\n--- OCR RESULT ---\n")

 print(
     json.dumps(
         d,
         ensure_ascii=False,
         indent=2
     )
 )

 print("\n--- AFM_TIP_BOX ---\n")

 print(
     json.dumps(
         box,
         ensure_ascii=False,
         indent=2
     )
 )

