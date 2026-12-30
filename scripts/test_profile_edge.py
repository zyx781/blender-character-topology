"""Numeric checks for audit_profile_edge. Run with Python and Pillow."""
import contextlib
import io
import tempfile
from pathlib import Path
import unittest
from PIL import Image
import audit_profile_edge as edge


def matte(bbox=(3, 2, 7, 6)):
    im = Image.new('L',(11,9))
    im.paste(255,bbox)
    return im


def run_case(**kwargs):
    kw=dict(reference=matte(),model=matte(),width=11,indices=(3,5),
            seed=4,direction='down',thresholds=[128],limit=1.)
    kw.update(kwargs)
    return edge.scan(**kw)


class Profiles(unittest.TestCase):
    def test_interpolation(self):
        p=[0,100,136,255,128,0]
        self.assertEqual(edge.crossing(p,3,1,128),(4.5,None))
        self.assertAlmostEqual(edge.crossing(p,3,-1,128)[0],1.5+28/36)
        self.assertEqual(edge.crossing([255,0,255,0],0,1,128)[0],1.5-128/255)

    def test_four_directions_and_scale(self):
        for direction,box,expected in [
            ('down',(3,2,7,7),1),('right',(3,2,8,6),1),
            ('up',(3,1,7,6),-1),('left',(2,2,7,6),-1)]:
            with self.subTest(direction=direction):
                doc=run_case(model=matte(box),width=5.5,direction=direction,
                             thresholds=[64,128,192],limit=.5)
                self.assertTrue(doc['passed'])
                for d in doc['cases'].values():
                    self.assertEqual(d['summary']['measured'],3)
                    self.assertAlmostEqual(d['summary']['bias'],expected*.5)
                    self.assertAlmostEqual(d['rows'][0]['coordinate'],1.75)

    def test_missing_seed_or_boundary(self):
        for side in ('reference','model'):
            for plane,reason in [(Image.new('L',(11,9),0),'seed_outside'),
                                 (Image.new('L',(11,9),255),'no_exit')]:
                doc=run_case(**{side:plane})
                self.assertFalse(doc['passed'])
                one=doc['cases']['128']
                self.assertEqual(one['summary']['measured'],0)
                self.assertIsNone(one['summary']['max_abs'])
                self.assertEqual(one['rows'][1]['ref_issue' if side=='reference'else 'model_issue'],reason)

    def test_invalid_inputs(self):
        for kw in [dict(reference=Image.new('L',(4,4))),dict(indices=(-1,2)),
                   dict(seed=9),dict(width=0),dict(limit=-.1),dict(thresholds=[0]),
                   dict(thresholds=[128,128]),dict(direction='north'),dict(limit=float('nan'))]:
            with self.assertRaises(ValueError):run_case(**kw)

    def test_outputs(self):
        with tempfile.TemporaryDirectory()as td:
            p=Path(td)
            ref=Image.new('RGBA',(11,9),(255,0,0,255));ref.putalpha(matte())
            ref.save(p/'sample.png');ref.putalpha(matte((3,2,7,7)));ref.save(p/'model.png')
            argv=[str(p/n)for n in ['sample.png','model.png']]+[
                '--direction','down','--indices','3','5','--seed','4',
                '--limit','.2','--width','11','--strict','--out',str(p/'scores.json'),
                '--csv',str(p/'rows.csv')]
            with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(edge.run(argv),2)
            self.assertEqual(len((p/'rows.csv').read_text('utf-8-sig').splitlines()),4)
            with self.assertRaises(FileExistsError):edge.run(argv)
            Image.new('RGB',(8,8)).save(p/'flat.png')
            with self.assertRaises(ValueError):edge.alpha(p/'flat.png')


if __name__=='__main__':
    unittest.main()

