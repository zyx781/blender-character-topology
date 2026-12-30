"""Build a portable Blender 4.5 add-on ZIP and the Codex skill ZIP with the same engine."""
import argparse
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
from hashlib import sha256

ROOT=Path(__file__).resolve().parents[1]
REQUIRED=['assets/mark.html','assets/hm08.zip','assets/LICENSE.ASSETS.md','assets/LICENSE.md','assets/LICENSE.CODE.md',
          'assets/characters/guard.blend','assets/characters/runner.blend','assets/characters/guard_sword.blend',
          'scripts/turnaround.py','scripts/draft.py','scripts/model_spec.py','assets/turnarounds/guard.json','assets/turnarounds/runner.json',
          'assets/turnarounds/guard.png','assets/turnarounds/runner.png',
          'assets/turnarounds/guard.txt','assets/turnarounds/runner.txt',
          'scripts/builder.py','scripts/hm08.py','scripts/start_body.py','scripts/wire.py','scripts/audit_pose.py','scripts/audit_skin.py','scripts/audit_binding.py','references/binding.md','scripts/audit_layer_fit.py','scripts/audit_garments.py','scripts/audit_garment_folds.py','references/layer-fit.md']
REQUIRED+=['scripts/'+x+'.py' for x in ('sheet_space','setup_orthographic_refs','body_from_sheet',
           'fit_landmarks','project_sheet','proof','pick_sheet_vertices','landmark_report','test_sheet_space','trial_sections','test_sections')]
REQUIRED+=['assets/body-guide.html','assets/pick-vertices.html','assets/overlay.html',
           'references/sheet-workshop.md','references/sheet-fidelity.md','references/section-trial.md']
ANIMATION = ROOT.with_name('blender-character-animation')
MOTION=[]
if (ANIMATION/'SKILL.md').is_file():
    MOTION=['scripts/'+x+'.py' for x in ('audit_pose_return','test_pose_return','audit_action_set','compose_pose_clip','capture','capture_bvh','capture_fk','retarget_capture','audit_motion','audit_support','audit_sequence','prepare_sword_capture')]
    MOTION+=['references/'+x+'.md' for x in ('return-to-model','motion','sequence','mocap','pose-study','pose-clip')]
    MOTION+=[f.relative_to(ANIMATION).as_posix() for f in sorted((ANIMATION/'scripts/guard_motion').iterdir()) if f.suffix in ('.py','.json')]
MODULE='continuous_character'
def write(path,data,name):
    z=ZipInfo(name,date_time=(2026,12,23,0,0,0))
    z.compress_type=ZIP_DEFLATED
    z.external_attr=0o100644<<16
    path.writestr(z,data)

def package(output):
    output=output.resolve()
    if output.is_relative_to(ROOT) or output.is_relative_to(ANIMATION):
        raise ValueError('Build outside the skill source tree')
    output.mkdir(parents=True,exist_ok=True)
    addon=output/'CharacterTopology-Blender.zip'
    skill=output/'blender-character-topology.zip'
    packages=[(ROOT,skill)]
    if MOTION:packages.append((ANIMATION,output/(ANIMATION.name+'.zip')))
    if addon.exists() or any(zip_path.exists() for _,zip_path in packages):
        raise FileExistsError('Select an empty destination')
    with ZipFile(addon,'x') as z:
        write(z,(ROOT/'scripts/addon.py').read_bytes(),MODULE+'/__init__.py')
        write(z,b'"""Continuous character modeling and validation."""\n',MODULE+'/scripts/__init__.py')
        for rel in MOTION:
            write(z,(ANIMATION/rel).read_bytes(),MODULE+'/'+rel)
        for rel in REQUIRED+['references/source.md','scripts/cel.py','scripts/gallery.py']:
            write(z,(ROOT/rel).read_bytes(),MODULE+'/'+rel)
    for folder,zip_path in packages:
        with ZipFile(zip_path,'x') as z:
            for rel in ('SKILL.md','agents/openai.yaml'):
                write(z,(folder/rel).read_bytes(),folder.name+'/'+rel)
            for dir_ in ('assets','references','scripts'):
                for f in sorted((folder/dir_).rglob('*')):
                    if f.is_file() and '__pycache__' not in f.parts and f.suffix not in ('.pyc','.blend1'):
                        write(z,f.read_bytes(),folder.name+'/'+f.relative_to(folder).as_posix())
    for file in [addon]+[p for _,p in packages]:
        with ZipFile(file) as z:
            if z.testzip() is not None:
                raise IOError('Damaged ZIP')
        print(file.name,sha256(file.read_bytes()).hexdigest())

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',required=True,type=Path)
    package(p.parse_args().out)
