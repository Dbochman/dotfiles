#!/usr/bin/env python3
"""Exercise the magazine review helper on small synthetic issues."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REVIEW = Path(__file__).resolve().parents[1] / 'skills/cabin-magazine/scripts/web_review.py'
PAGE = """<html data-issue-id="demo-v2" data-page-id="garden"><body>
<article data-article-id="bed"><input id="seeds" type="checkbox">
<form class="capture-form"><textarea data-capture-note>Private draft</textarea>
<button>Submit</button></form></article>
<script src="../assets/capture.js"></script><script type="module" src="../assets/state-sync.js"></script>
</body></html>"""


class MagazineWebReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.root = base / 'site/demo-v2'
        self.root.mkdir(parents=True)
        self.page = self.root / 'index.html'
        self.page.write_text(PAGE)
        self.job = base / 'job'

    def review(self, *options, code=0):
        result = subprocess.run([sys.executable, '-B', REVIEW, self.root, *options],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_private_plan_and_safe_addition(self):
        self.review('--start', self.job)
        self.assertNotIn('Private draft', (self.job / 'before.json').read_text())
        self.assertIn('index.html', (self.job / 'plan.md').read_text())
        self.page.write_text(PAGE.replace('<body>', '<body><details><summary>Key</summary></details>'))
        self.review('--compare', self.job)
        self.review('--start', self.job, code=1)
        self.review('--start', self.root / 'private', code=2)
        self.assertFalse((self.root / 'private').exists())

    def test_changed_controls_and_missing_script(self):
        self.review('--start', self.job)
        for old, new, warning in [
            ('"seeds"', '"new-seeds"', 'check:seeds'),
            ('"garden"', '"garden-new"', 'changed issue or page'),
            ('data-capture-note', 'data-capture-prompt', 'data-capture-note'),
            ('state-sync.js', 'other.js', 'missing dependency state-sync.js'),
            ('<button>', '<button type="button">', 'submit:bed'),
            ('<body>', '<body><aside id="seeds"></aside>', 'duplicate id'),
        ]:
            with self.subTest(old=old):
                self.page.write_text(PAGE.replace(old, new))
                self.assertIn(warning, self.review('--compare', self.job, code=1))

    def test_missing_image_and_anchor(self):
        self.page.write_text(PAGE.replace('<body>', '<body><a href="#gone"><img src="lost.png"></a>'))
        result = self.review(code=1)
        for problem in ('missing image', 'missing alt', 'missing anchor'):
            self.assertIn(problem, result)

    def test_edition_assets_and_controls_survive_revisions(self):
        gallery = '<div data-photo-story></div><ol data-guide></ol>'
        self.page.write_text(PAGE.replace('<body>', '<body>' + gallery))
        result = self.review(code=1)
        for asset in ('edition.css', 'edition.js'):
            self.assertIn('missing dependency ' + asset, result)
        includes = ('<link rel="stylesheet" href="../assets/edition.css">'
                    '<script type="module" src="../assets/edition.js"></script>')
        self.page.write_text(PAGE.replace('<body>', '<body>' + includes + gallery))
        self.review('--start', self.job)
        self.page.write_text(self.page.read_text().replace('data-guide', '').replace('type="module"', ''))
        result = self.review('--compare', self.job, code=1)
        self.assertIn('edition:guide', result)
        self.assertIn('missing dependency edition.js', result)

    def test_both_manifest_locations_and_stale_step(self):
        image = self.root / 'illustrations/seed.png'
        image.parent.mkdir()
        image.write_bytes(b'fixture')
        figure = ('<figure class="step-illustration" data-illustration-step="1" data-source-step="Sow">'
                  '<img src="illustrations/seed.png" alt="Seed depth"></figure>')
        self.page.write_text(PAGE.replace('<body>', '<body>' + figure))
        record = dict(status='accepted', path='illustrations/seed.png', step=1, sourceStep='Sow',
                      sha256=sha256(image.read_bytes()).hexdigest())
        manifest = self.root / 'illustrations.json'
        manifest.write_text(json.dumps(dict(decisions=[record])))
        self.review()
        (self.root / 'build-manifest.json').write_text('{}')
        source = self.root.parents[1] / 'content/issues/demo-v2'
        source.mkdir(parents=True)
        manifest.rename(source / manifest.name)
        self.review()
        self.page.write_text(self.page.read_text().replace('Sow', 'Thin'))
        self.assertIn('step differs', self.review(code=1))
        image.write_bytes(b'changed')
        self.assertIn('hash', self.review(code=1))


if __name__ == '__main__':
    unittest.main()
