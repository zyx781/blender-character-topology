"""A fixed metric coordinate frame for a front/profile/back character sheet."""
import hashlib
import math
from pathlib import Path
import numpy as np

NAMES = ('front', 'side', 'back')


def require(value, why):
    if not value:
        raise ValueError(why)


def number(v, label):
    require(type(v) in (int, float) and math.isfinite(v), 'Non-finite or invalid '+label)
    return float(v)


def measure_height(cfg):
    vals = [number(cfg[key], key) / div for key, div in (('height_m', 1), ('nominal_cm', 100)) if key in cfg]
    require(vals and min(vals) > 0 and math.isclose(min(vals), max(vals), rel_tol=1e-9),
            'Need consistent positive height_m or nominal_cm')
    return vals[0]


class Sheet:
    """Pixel centres use the same (u,v) input convention as the original annotation."""
    def __init__(self, cfg, file=None):
        self.w, self.h = cfg['page']
        require(all(type(v) is int and v > 0 for v in (self.w, self.h)), 'Bad page')
        self.height_m = measure_height(cfg)
        self.base, top = number(cfg['baseline'], 'baseline'), number(cfg['skull'], 'skull')
        require(0 <= top < self.base <= self.h, 'Check skull and sole, not hair')
        self.sole_px=number(cfg.get('footwear_px',0),'footwear_px')
        require(0<=self.sole_px<.2*(self.base-top),'Check footwear allowance, measured up from drawn ground')
        self.ppm = (self.base - top - self.sole_px) / self.height_m
        centers = [number(t, 'center') for t in cfg['centers']]
        require(len(centers) == 3 and 0 < centers[0] < centers[1] < centers[2] < self.w, 'Bad view order')
        # Version-1 annotations use "profile" for a dictionary of cross-sections.
        old=cfg.get('profile','left')
        self.profile=cfg.get('profile_facing','left' if isinstance(old,dict) else old)
        if isinstance(old,str) and 'profile' in cfg:
            require(old==self.profile,'Conflicting profile facing')
        require(self.profile in ('left','right'), 'Side: left or right facing')
        self.axes = {'front':(0,1), 'side':(1,1 if self.profile=='left' else -1), 'back':(0,-1)}
        self.origin, self.right, self.up, self.roll = {}, {}, {}, {}
        limits = [0, (centers[0]+centers[1])/2, (centers[1]+centers[2])/2, self.w]
        self.bounds = dict(zip(NAMES, zip(limits, limits[1:])))
        axes = cfg.get('registration', {})
        require(isinstance(axes, dict) and set(axes) <= set(NAMES), 'Invalid registration')
        for view, cx in zip(NAMES, centers):
            # Optional centreline is measured from the original drawing, never fitted to model output.
            data = axes.get(view, {})
            require(isinstance(data, dict) and not (set(data)-{'ground','up_hint','evidence'}), 'Unknown registration field')
            self.origin[view] = self.pixel(view, data.get('ground', [cx,self.base]))
            g = self.origin[view]
            hint = self.pixel(view, data.get('up_hint', [float(g[0]),top]))
            vec = hint-g
            require(vec[1] < 0 and np.linalg.norm(vec) >= .4*(self.base-top), 'Centreline must span the body')
            self.up[view] = vec/np.linalg.norm(vec)
            self.origin[view]=g+self.up[view]*self.sole_px
            self.right[view] = np.array([-self.up[view][1], self.up[view][0]])
            self.roll[view] = math.atan2(vec[0], -vec[1])
            if data:
                require(isinstance(data.get('evidence'), str) and data['evidence'].strip(), 'Document the source of the centreline')
        if file is not None:
            self.digest = hashlib.sha256(Path(file).read_bytes()).hexdigest()
            if 'sha256' in cfg:
                require(self.digest == str(cfg['sha256']).lower(), 'Sheet hash changed. Re-annotate before fitting.')

    def pixel(self, view, xy):
        require(view in NAMES and isinstance(xy,(list,tuple)) and len(xy)==2, 'Missing view or pixel pair')
        u, v = [number(i,'pixel') for i in xy]
        lo, hi = self.bounds[view]
        require(lo <= u < hi and 0 <= v <= self.h, 'Pixel outside '+view+' panel')
        return np.array([u,v])

    def project(self, view, xyz_mm):
        p = np.asarray(xyz_mm, dtype=float)
        axis, sign = self.axes[view]
        return self.origin[view] + self.ppm * .001 * (sign*p[...,axis,None]*self.right[view] + p[...,2,None]*self.up[view])

    def unproject(self, view, uv):
        d = (self.pixel(view, uv) - self.origin[view]) * 1000 / self.ppm
        axis, sign = self.axes[view]
        return {axis: float(sign*np.dot(d, self.right[view])), 2: float(np.dot(d, self.up[view]))}

    def calibration(self):
        return {k: {'sole':self.origin[k].tolist(), 'roll_deg': math.degrees(self.roll[k]),
                    'skull':self.project(k,[0,0,self.height_m*1000]).tolist()} for k in NAMES}

