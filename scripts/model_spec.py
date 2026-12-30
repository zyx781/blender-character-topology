"""Shared settings for the Blender operators, offline studio and command line."""
from dataclasses import dataclass, asdict
import json
import math
import re

PRESETS = {'runner':'行者', 'guard':'剑卫'}
# (minimum, maximum, Chinese label, English flag is derived from the name)
RANGES = {
    'height':(140.,211.,'身高 · 厘米'),
    'head':(.94,1.135,'头部比例'),
    'build':(.85,1.2,'肩背宽度'),
    'legs':(-5.,6.,'腿长偏移 · 厘米'),
    'wrist':(.963,1.078,'腕部厚度'),
    'jaw':(.89,1.14,'下颌宽度'),
    'eyes':(.91,1.12,'眼睛大小'),
    'smile':(-.5,1.,'嘴角'),
    'turn':(-21.,21.,'转头 · 度'),
    'spread':(0.,11.,'展臂 · 度'),
    'bend':(-3.,23.,'右肘屈曲增量 · 度'),
    'left_bend':(-3.,23.,'左肘屈曲增量 · 度'),
}
COLORS = {'skin':'肤色', 'hair':'发色', 'cloth':'上衣', 'panel':'肩片', 'accent':'腰带', 'trim':'饰边'}
PALETTES={
    'runner':('EBAB87','91402C','396872','F6E9CC','DB6728','F9A443'),
    'guard':('F4BC9E','20283F','262739','475779','A62E2D','DCA95E')
}

@dataclass(frozen=True)
class Settings:
    preset:str='runner'
    holding:bool=False
    height:float=171.
    head:float=1.
    build:float=1.
    legs:float=0.
    wrist:float=1.
    jaw:float=1.
    eyes:float=1.
    smile:float=0.
    turn:float=0.
    spread:float=0.
    bend:float=0.
    left_bend:float=0.
    skin:str=''
    hair:str=''
    cloth:str=''
    panel:str=''
    accent:str=''
    trim:str=''

    def __post_init__(self):
        if self.preset not in PRESETS:
            raise ValueError('Unknown character preset')
        if not isinstance(self.holding,bool) or self.holding and self.preset!='guard':
            raise ValueError('持剑仅适用于剑卫。空手三视图用于基础造型。')
        for name,(lo,hi,label) in RANGES.items():
            x=getattr(self,name)
            if not math.isfinite(x) or not lo-1.e-6<=x<=hi+1.e-6:
                raise ValueError(f'{label} ({name}) must be within [{lo}, {hi}]')
        for name in COLORS:
            x=getattr(self,name)
            if not isinstance(x,str) or x and not re.fullmatch('#?[0-9A-Fa-f]{6}',x):
                raise ValueError('Expected six hex digits for '+name)
    def json(self):
        return json.dumps(asdict(self),ensure_ascii=False,allow_nan=False,sort_keys=True)
