"""AFM Box Reader 1.1 — English desktop UI."""
import copy
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from urllib.parse import urlparse, unquote
from PIL import ImageTk
from core import FIELDS, blank, load_image, recognize, parse, export, validate, derive_particle_radius
from preferences import Preferences

class ScrollPanel(ttk.Frame):
    def __init__(self,parent,title,width):
        super().__init__(parent)
        ttk.Label(self,text=title,font=('',11,'bold')).pack(anchor='w',pady=(0,8))
        canvas=tk.Canvas(self,width=width,highlightthickness=0)
        scrollbar=ttk.Scrollbar(self,orient='vertical',command=canvas.yview)
        scrollbar.pack(side='right',fill='y');canvas.pack(side='left',fill='both',expand=True)
        canvas.configure(yscrollcommand=scrollbar.set)
        self.content=ttk.Frame(canvas,padding=(4,4,12,16))
        window=canvas.create_window((0,0),window=self.content,anchor='nw')
        self.content.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>',lambda e:canvas.itemconfigure(window,width=e.width))
        self.canvas=canvas

class App:
    def __init__(self,root,dnd_enabled=False):
        self.root=root;self.image=None;self.data=blank();self.q=queue.Queue();self.busy=False
        self.vars={};self.numbers={};self.numeric_widgets={};self.meta={};self.combos={};self.setting=False
        root.title('AFM Box Reader 1.1 · Offline')
        root.geometry(f'{min(1420,root.winfo_screenwidth()-80)}x{min(950,root.winfo_screenheight()-100)}')
        root.minsize(940,620)
        self.preferences_error=''
        try:self.preferences=Preferences()
        except Exception as e:
            self.preferences=None;self.preferences_error=str(e)
        bar=ttk.Frame(root,padding=(12,10));bar.pack(fill='x')
        for label,fn in [('Open photo',self.open),('90° ↻',self.rotate),('OCR (all rotations)',self.scan),('Apply text',self.parse_text)]:
            ttk.Button(bar,text=label,command=fn).pack(side='left',padx=3)
        exports=ttk.Frame(root,padding=(12,0,12,6));exports.pack(fill='x')
        for label,fn in [('Export JSON',lambda:self.save('json')),('Export CSV',lambda:self.save('csv'))]:
            ttk.Button(exports,text=label,command=fn).pack(side='left',padx=3)
        ttk.Button(exports,text='Export to openBIS',state='disabled').pack(side='left',padx=3)
        ttk.Label(exports,text='openBIS: planned for a future update').pack(side='left',padx=8)
        self.status=tk.StringVar(value='Open or drop one photo → OCR → Review → Export')
        ttk.Label(root,textvariable=self.status,wraplength=1100).pack(fill='x',padx=16,pady=5)
        self.warning=tk.StringVar()
        ttk.Label(root,textvariable=self.warning,wraplength=1100,foreground='#8a4d00').pack(fill='x',padx=16)
        body=ttk.Panedwindow(root,orient='horizontal');body.pack(fill='both',expand=True,padx=12,pady=10)
        left=ttk.Frame(body);body.add(left,weight=2)
        hint='Drop a photo here, or use Open photo' if dnd_enabled else 'Drag and drop unavailable; use Open photo (see README)'
        ttk.Label(left,text=hint,wraplength=350).pack(anchor='w')
        self.preview=ttk.Label(left,anchor='center');self.preview.pack(fill='both',expand=True)
        self.preview.bind('<Configure>',lambda e:self.show())
        ttk.Label(left,text='OCR text (editable; Apply text replaces probe fields)').pack(anchor='w')
        self.text=tk.Text(left,height=12,wrap='word');self.text.pack(fill='both',expand=True)
        if dnd_enabled:
            from tkinterdnd2 import DND_FILES
            for widget in (root,left,self.preview):
                widget.drop_target_register(DND_FILES);widget.dnd_bind('<<Drop>>',self.drop)
        scientific=ScrollPanel(body,'Probe properties',350);body.add(scientific,weight=1)
        right=scientific.content
        for key, label, options in [

            (
                    'manufacturer_info',
                    'Manufacturer information',
                    None
            ),
            (
                    'base_shape',
                    'Base shape',
                    [
                        'RECTANGULAR',
                        'V_SHAPED',
                        'ELSE'
                    ]
            ),
            (
                    'base_material',
                    'Base material',
                    [
                        'Si',
                        'ELSE'
                    ]
            ),
            (
                    'tip_shape',
                    'Tip shape',
                    [
                        'SHARP',
                        'COLLOIDAL',
                        'ELSE'
                    ]
            ),
            (
                    'tip_material',
                    'Tip material',
                    [
                        'Si',
                        'ELSE',
                        'NONE'
                    ]
            ),
            (
                    'particle_material',
                    'Particle material',
                    None
            ),
            (
                    'tip_coating',
                    'Tip coating',
                    None
            ),
            (
                    'detector_coating',
                    'Detector coating',
                    [
                        '',
                        'NONE',
                        'Cr/Au',
                        'Al',
                        'ELSE'
                    ]
            ),
        ]:
            self.entry(
                right,
                key,
                label,
                options,
                self.vars
            )

        for key,(label,unit,kind,_) in FIELDS.items():
            ttk.Label(right,text=f'{label} [{unit}] · '+('Value / ± error' if kind=='value_error' else 'Min / Max')).pack(anchor='w',pady=(7,0))
            row=ttk.Frame(right);row.pack(fill='x');vs=[tk.StringVar(),tk.StringVar()];self.numbers[key]=vs;widgets=[]
            for v in vs:
                w=ttk.Entry(row,textvariable=v,width=13);w.pack(side='left',fill='x',expand=True,padx=2);widgets.append(w)
                v.trace_add('write',self.unreview)
            self.numeric_widgets[key]=widgets
        for key,label in [('particle_diameter_um','Particle diameter [um]'),('particle_tolerance_percent','Particle tolerance [± %]')]:
            self.entry(right,key,label,None,self.vars);self.vars[key].trace_add('write',self.update_radius)
        self.radius_note=tk.StringVar()
        ttk.Label(right,textvariable=self.radius_note,wraplength=280).pack(anchor='w',pady=6)
        ttk.Label(right,text='Blank = unknown. Si and cantilever may be defaults.\nCoating is separate from base material.',wraplength=280).pack(anchor='w',pady=8)
        metadata=ScrollPanel(body,'Manual inventory information',300);body.add(metadata,weight=1)
        panel=metadata.content
        self.entry(
            panel,
            'premounted_type',
            'Premounted type',
            [
                '',
                'NON_PROPRIETARY',
                'NANO_TA',
                'NANO_IR'
            ],
            self.meta
        )
        from preferences import DEFAULTS
        for key,label in [('manufacturer','Manufacturer'),('lab','Lab'),('storage_compartment','Storage compartment')]:
            ttk.Label(panel,text=label).pack(anchor='w',pady=(8,0))
            row=ttk.Frame(panel);row.pack(fill='x');v=tk.StringVar();self.meta[key]=v
            values=self.preferences.choices[key] if self.preferences else DEFAULTS[key]
            combo=ttk.Combobox(row,textvariable=v,values=['']+values,state='readonly',width=20)
            combo.pack(side='left',fill='x',expand=True);self.combos[key]=combo
            ttk.Button(row,text='Add…',width=7,command=lambda k=key:self.add_choice(k)).pack(side='right',padx=3)
            v.trace_add('write',self.unreview)
        ttk.Label(
            panel,
            text='Tip box content',
            font=('', 10, 'bold')
        ).pack(anchor='w', pady=(18, 4))

        self.entry(
            panel,
            'number_of_tips',
            'Number of tips',
            None,
            self.meta
        )
        self.review=tk.BooleanVar();ttk.Checkbutton(panel,text='Values manually reviewed',variable=self.review).pack(anchor='w',pady=18)
        ttk.Button(panel,text='Clear inventory fields',command=self.clear_inventory).pack(anchor='w')
        ttk.Label(panel,text='Inventory fields are kept when another photo is opened. Clear them for a new box if needed.',wraplength=240).pack(anchor='w',pady=8)
        self.fill();root.after(100,self.poll)
        if self.preferences_error:root.after(200,lambda:messagebox.showwarning('Selection lists',self.preferences_error+'\nExisting configuration will not be overwritten.'))
        root.protocol('WM_DELETE_WINDOW',self.close)

    def entry(self,parent,key,label,options,collection):
        ttk.Label(parent,text=label).pack(anchor='w',pady=(7,0));v=tk.StringVar();collection[key]=v
        widget=ttk.Combobox(parent,textvariable=v,values=options,state='readonly') if options else ttk.Entry(parent,textvariable=v)
        widget.pack(fill='x');v.trace_add('write',self.unreview)
        return widget
    def unreview(self,*args):
        if not self.setting and hasattr(self,'review'):self.review.set(False)
    def fill(self):
        self.setting=True
        for k,v in self.vars.items():v.set('' if self.data.get(k) is None else str(self.data.get(k,'')))
        for k,vs in self.numbers.items():
            for v,n in zip(vs,['first','second']):v.set('' if self.data['readouts'][k][n] is None else str(self.data['readouts'][k][n]))
        self.setting=False;self.review.set(False);self.update_radius();self.update_warnings()
    def update_warnings(self):
        warnings=self.data.get('warnings',[])
        self.warning.set('Review: '+' '.join(warnings) if warnings else '')
    def update_radius(self,*args):
        if self.setting:return
        try:
            diameter=self.number(self.vars['particle_diameter_um'].get());tol=self.number(self.vars['particle_tolerance_percent'].get())
            derived=diameter is not None and tol is not None and diameter>0 and 0<=tol<=100
        except ValueError:derived=False
        for w in self.numeric_widgets.get('tip_radius',[]):w.configure(state='readonly' if derived else 'normal')
        if derived:
            values=[round(diameter*500*(1-tol/100),8),round(diameter*500*(1+tol/100),8)]
            for v,n in zip(self.numbers['tip_radius'],values):v.set(str(n))
            self.radius_note.set('Tip radius is derived from particle diameter and tolerance.')
        else:self.radius_note.set('Particle diameter + tolerance enables derived radius.')

    def add_choice(self,key):
        if self.preferences is None:messagebox.showerror('Selection lists','Cannot save choices until the configuration error is resolved.');return
        value=simpledialog.askstring('Add selection','New '+key.replace('_',' ')+':',parent=self.root)
        if value is None:return
        try:
            value=self.preferences.add(key,value);self.combos[key].configure(values=['']+self.preferences.choices[key]);self.meta[key].set(value)
        except Exception as e:messagebox.showerror('Save selection',str(e))
    def clear_inventory(self):
        for v in self.meta.values():v.set('')
        self.review.set(False)
    def show(self):
        if self.image is not None:
            im=self.image.copy();im.thumbnail((max(100,self.preview.winfo_width()-8),max(100,self.preview.winfo_height()-8)))
            self.photo=ImageTk.PhotoImage(im);self.preview.configure(image=self.photo)
    def open(self):
        if self.busy:return
        p=filedialog.askopenfilename(filetypes=[('Photos','*.jpg *.jpeg *.png *.tif *.tiff *.bmp'),('All files','*')])
        if p:self.load(p)
    def load(self,path):
        if self.busy:return
        try:
            image=load_image(path);self.image=image;self.data=blank();self.data['photo_filename']=Path(path).name
            self.fill();self.text.delete('1.0','end');self.show();self.status.set('Photo loaded. Click OCR (all rotations). Inventory fields were kept.')
        except Exception as e:messagebox.showerror('Open photo',str(e))
    def drop(self,event):
        if self.busy:return 'refuse_drop'
        try:
            paths=self.root.tk.splitlist(event.data)
            if len(paths)!=1:raise ValueError('Please drop one photo at a time.')
            path=paths[0]
            if path.startswith('file:'):
                u=urlparse(path)
                if u.netloc not in ('','localhost'):raise ValueError('Only local files are supported.')
                path=unquote(u.path)
            self.load(path)
        except Exception as e:messagebox.showerror('Drop photo',str(e));return 'refuse_drop'
        return 'copy'
    def rotate(self):
        if self.image is not None and not self.busy:self.image=self.image.rotate(-90,expand=True);self.show();self.review.set(False)
    def scan(self):
        if self.image is None or self.busy:return
        self.busy=True;self.review.set(False);self.status.set('Running local OCR …');im=self.image.copy()
        def work():
            try:self.q.put(('result',recognize(im,progress=lambda s:self.q.put(('status',s)))))
            except Exception as e:self.q.put(('error',str(e)))
        threading.Thread(target=work,daemon=True).start()
    def poll(self):
        try:
            while True:
                kind,result=self.q.get_nowait()
                if kind=='status':self.status.set(result);continue
                self.busy=False
                if kind=='result':
                    filename=self.data.get('photo_filename');self.data=result;self.data['photo_filename']=filename

                    from tip_class import generate_tip_class
                    self.fill();self.text.delete('1.0','end');self.text.insert('1.0',result['ocr_text'])
                    self.image=self.image.rotate(-result['rotation_clockwise'],expand=True);self.show()
                    self.status.set('OCR complete. Review probe values and manual inventory fields before export.')
                else:self.status.set('OCR failed');messagebox.showerror('OCR',result)
        except queue.Empty:pass
        self.root.after(100,self.poll)
    def parse_text(self):
        if self.busy:return
        metadata={k:self.data[k] for k in ('photo_filename','rotation_clockwise') if k in self.data}
        self.data=parse(self.text.get('1.0','end'));self.data.update(metadata);self.fill();self.status.set('Text applied. Probe values replaced; inventory fields kept.')
    @staticmethod
    def number(value):return float(value.strip().replace(',','.')) if value.strip() else None
    @staticmethod
    def integer(value):
        value=value.strip()
        if not value:return None
        if not value.isascii() or not value.isdigit() or int(value)<1:raise ValueError('Enter a positive whole number.')
        return int(value)

    def collect(self):

        d = copy.deepcopy(self.data)

        # --------------------------------------------------
        # Probe properties
        # --------------------------------------------------

        for k, v in self.vars.items():

            value = (
                self.number(v.get())
                if k in (
                    'particle_diameter_um',
                    'particle_tolerance_percent',
                )
                else v.get().strip()
            )

            if value != d.get(k):

                if k in d['defaults']:
                    d['defaults'].remove(k)

            d[k] = value

        # --------------------------------------------------
        # Readouts
        # --------------------------------------------------

        for k, vs in self.numbers.items():

            r = d['readouts'][k]

            values = [
                self.number(v.get())
                for v in vs
            ]

            if values != [r['first'], r['second']]:
                r['source'] = 'manual'

            r['first'], r['second'] = values

        # --------------------------------------------------
        # Derived tip radius
        # --------------------------------------------------

        r = d['readouts']['tip_radius']

        if (
                d['particle_diameter_um'] is None
                or d['particle_tolerance_percent'] is None
        ) and r['source'] == 'derived':
            r['source'] = 'manual'

        # --------------------------------------------------
        # Inventory metadata
        # --------------------------------------------------

        for k, v in self.meta.items():

            if k == 'number_of_tips':

                d[k] = self.integer(
                    v.get()
                )

            elif k == 'premounted_type':

                value = v.get().strip()

                d[k] = (
                    value
                    if value
                    else None
                )

            else:

                d[k] = v.get().strip()

        # --------------------------------------------------
        # General metadata
        # --------------------------------------------------

        d['reviewed'] = self.review.get()

        d['ocr_text'] = (
            self.text.get(
                '1.0',
                'end'
            ).strip()
        )

        # --------------------------------------------------
        # Validation
        # --------------------------------------------------

        validate(d)

        derive_particle_radius(d)

        validate(d)

        return d
    def save(self,extension):
        if self.busy:return
        try:
            d=self.collect()
            p=filedialog.asksaveasfilename(defaultextension='.'+extension,filetypes=[(extension.upper(),'*.'+extension)])
            if p:export(d,p);self.status.set('Record exported: '+p)
        except Exception as e:messagebox.showerror('Export',str(e))
    def close(self):
        if self.busy and not messagebox.askyesno('OCR running','Close while OCR is running?'):return
        self.root.destroy()

def main():
    enabled=False;problem=''
    try:
        from tkinterdnd2 import TkinterDnD
        root=TkinterDnD.Tk();enabled=True
    except (ImportError,tk.TclError) as e:
        problem=str(e);root=tk.Tk()
    App(root,enabled)
    if not enabled:root.after(200,lambda:messagebox.showwarning('Drag and drop unavailable','Open photo remains available. Install tkinterdnd2 in the app environment.\n'+problem))
    root.mainloop()
if __name__=='__main__':main()
