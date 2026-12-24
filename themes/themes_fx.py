"""Shared, atomic display settings. No MIDI or network dependencies."""
import fcntl
import json
import os
import re
import tempfile
from pathlib import Path

PATH = Path(os.environ.get("RASPISYNC_THEME_FILE", "/var/lib/raspisync/themes.json"))
NAMES = {"chaos":"Chaos", "green":"Classic CRT", "amber":"Amber", "neon":"Neon"}
COLORS = {"chaos":("#28e6ff","#ff28a0"), "green":("#45ff83","#b4ffb0"),
          "amber":("#ffaf1e","#ffe5a0"), "neon":("#9a46ff","#24f6ed")}
RANGES = {"color_speed":(0,5), "glitch_rate":(0,5), "glitch_power":(1,5),
          "scan_strength":(1,5), "scan_speed":(1,5)}
FLAGS = ("play_eyes", "idle_face", "gradient")
LABELS = {"color_speed":"Colour speed", "glitch_rate":"Glitch rate",
          "glitch_power":"Glitch strength", "scan_strength":"Scanline strength",
          "scan_speed":"Scan speed", "play_eyes":"Playback eyes",
          "idle_face":"Idle face", "gradient":"Gradient eyes",
          "primary":"Primary colour", "secondary":"Secondary colour"}
SWATCHES = tuple(dict.fromkeys([v for pair in COLORS.values() for v in pair] +
                              ["#ff4355","#ffffff","#468aff","#ff70c0"]))
def defaults():
    return {"active":"chaos","profiles":{k:dict(primary=v[0],secondary=v[1],
        color_speed=2,glitch_rate=4 if k=="chaos" else 2,glitch_power=3,
        scan_strength=3,scan_speed=3,play_eyes=False,idle_face=True,gradient=True)
        for k,v in COLORS.items()}}

def validated_field(key, value):
    if key in ("primary","secondary"):
        if isinstance(value,str) and re.fullmatch(r"#[0-9a-fA-F]{6}",value):
            return value.lower()
    elif key in FLAGS:
        if type(value) is bool: return value
    elif key in RANGES:
        lo,hi=RANGES[key]
        if type(value) is int and lo<=value<=hi: return value
    raise ValueError("Invalid setting: "+str(key))

def read():
    data=defaults()
    try:
        with PATH.open() as f: raw=json.load(f)
        if not isinstance(raw,dict): return data
        if raw.get("active") in NAMES: data["active"]=raw["active"]
        for name,profile in raw.get("profiles",{}).items():
            if name not in NAMES or not isinstance(profile,dict): continue
            for key,value in profile.items():
                try: data["profiles"][name][key]=validated_field(key,value)
                except ValueError: pass
    except (OSError,ValueError,TypeError,AttributeError): pass
    return data

def update(patch):
    """Merge only requested fields under interprocess lock; atomic replacement."""
    if not isinstance(patch,dict) or not patch or set(patch)-{"active","theme","changes","reset"}:
        raise ValueError("Invalid patch")
    if "active" in patch and (not isinstance(patch["active"],str) or patch["active"] not in NAMES): raise ValueError("Invalid theme")
    name=patch.get("theme")
    changes=patch.get("changes",{})
    reset=patch.get("reset",False)
    if type(reset) is not bool or not isinstance(changes,dict):
        raise ValueError("Invalid changes")
    if (changes or reset or "theme" in patch) and (not isinstance(name,str) or name not in NAMES): raise ValueError("Invalid theme")
    if not changes and not reset and "active" not in patch: raise ValueError("Empty patch")
    changes={k:validated_field(k,v) for k,v in changes.items()}
    PATH.parent.mkdir(parents=True,exist_ok=True)
    with open(str(PATH)+".lock","a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        data=read()
        if "active" in patch: data["active"]=patch["active"]
        if reset: data["profiles"][name]=defaults()["profiles"][name]
        if changes: data["profiles"][name].update(changes)
        fd,tmp=tempfile.mkstemp(dir=PATH.parent,prefix=".themes-")
        try:
            with os.fdopen(fd,"w") as f:
                json.dump(data,f,indent=2); f.flush(); os.fsync(f.fileno())
            os.replace(tmp,PATH)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
        return data

def fingerprint(data):
    return json.dumps(data,sort_keys=True,separators=(",",":"))

class ThemeMenu:
    """Encoder-only state; edits explicit individual fields, never MIDI."""
    KEYS=("active","primary","secondary","gradient","color_speed","glitch_rate",
          "glitch_power","play_eyes","idle_face","scan_strength","scan_speed","back")
    def __init__(self):
        self.index=0; self.edit=False
    def rows(self,data):
        p=data["profiles"][data["active"]]
        def label(k):
            if k=="active": return "Theme",NAMES[data["active"]]
            if k=="back": return "Back",""
            v=p[k]
            return LABELS[k], ("On" if v else "Off") if type(v) is bool else str(v)
        return tuple(label(k) for k in self.KEYS)
    def rotate(self,delta):
        if not self.edit:
            self.index=(self.index+delta)%len(self.KEYS); return
        data=read(); name=data["active"]; k=self.KEYS[self.index]
        if k=="active":
            order=list(NAMES); update({"active":order[(order.index(name)+delta)%len(order)]}); return
        v=data["profiles"][name][k]
        if k in FLAGS: v=not v if delta%2 else v
        elif k in RANGES:
            lo,hi=RANGES[k]; v=max(lo,min(hi,v+delta))
        else:
            pos=SWATCHES.index(v) if v in SWATCHES else -1
            v=SWATCHES[(pos+delta)%len(SWATCHES)]
        update({"theme":name,"changes":{k:v}})
    def press(self):
        if self.KEYS[self.index]=="back": return False
        self.edit=not self.edit; return True
    def view(self):
        return (self.index,self.edit,self.rows(read()))
