"""Persistent per-user selection lists; independent of installation and records."""
import json
import os
from pathlib import Path
import tempfile
DEFAULTS = {'manufacturer':['nanosensors','nanotools','nanoandmore'],
            'lab':['Hs30 04.510','Hs30 04.511','Hs30 04.512'], 'storage_compartment':[]}


def config_directory():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "afm-box-reader"


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


class Preferences:
    def __init__(self,path=None):
        self.path=Path(path) if path else config_directory() / 'choices.json'
        self.choices={k:list(v) for k,v in DEFAULTS.items()}
        if self.path.exists():
            data=json.loads(self.path.read_text(encoding='utf-8'))
            for k in DEFAULTS:
                if not isinstance(data.get(k,[]),list) or any(not isinstance(v,str) for v in data.get(k,[])):
                    raise ValueError('Invalid selection list: '+str(self.path))
                for v in data.get(k,[]):
                    if v.strip() and v not in self.choices[k]:self.choices[k].append(v)
    def add(self,key,value):
        value=value.strip()
        if key not in DEFAULTS:raise ValueError('Unknown selection list.')
        if not value or len(value)>150 or any(ord(c)<32 for c in value):raise ValueError('Enter 1–150 characters without line breaks.')
        old=list(self.choices[key])
        match=next((v for v in old if v.casefold()==value.casefold()),None)
        if match:return match
        self.choices[key].append(value)
        try:
            write_json(self.path, self.choices)
        except Exception:
            self.choices[key]=old
            raise
        return value
