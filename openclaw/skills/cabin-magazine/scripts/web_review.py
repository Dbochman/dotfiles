#!/usr/bin/env python3
"""Inventory a Cabin issue and flag changes to interactive markup and local artwork."""

import argparse
from collections import Counter
from hashlib import sha256
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import sys
from urllib.parse import unquote, urlsplit


def digest(path):
    with path.open('rb') as stream:
        return sha256(stream.read()).hexdigest()


class Page(HTMLParser):
    def __init__(self, root, manifest):
        super().__init__()
        self.root = root
        self.manifest = manifest
        self.ids = set()
        self.targets = set()
        self.keys = Counter()
        self.assets = {}
        self.dependencies = set()
        self.issues = []
        self.figure = None
        self.recipe = ''
        self.article = ''
        self.form = ''
        self.issue = self.page = ''

    def track(self, kind, key=''):
        self.keys[kind + ':' + key] += 1

    def handle_starttag(self, tag, attrs):
        a = {k: v or '' for k, v in attrs}
        key = a.get('id', '')
        classes = a.get('class', '').split()
        if key:
            if key in self.ids:
                self.issues.append('duplicate id ' + key)
            self.ids.add(key)
        if tag == 'html':
            self.issue = a.get('data-issue-id', '')
            self.page = a.get('data-page-id', '')
        if tag == 'a' and a.get('href', '').startswith('#') and len(a['href']) > 1:
            self.targets.add(unquote(a['href'][1:]))
        if 'data-article-id' in a:
            self.article = a['data-article-id']
        if 'recipe-card' in classes:
            self.recipe = a.get('data-recipe-id') or key
            self.track('recipe', self.recipe)
        if tag == 'form':
            self.form = a.get('data-capture-article') or self.recipe or self.article or self.page
            self.track('form', self.form + ':' + a.get('class', ''))
        if tag == 'button' and self.form and a.get('type', 'submit') == 'submit':
            self.track('submit', self.form)
        if tag == 'input' and a.get('type') == 'checkbox' and key:
            self.track('check', key)
        if tag == 'details':
            self.track('disclosure', key)
        if 'data-project-id' in a:
            self.track('project', a['data-project-id'])
        for attr, value in a.items():
            if attr.startswith('data-capture-'):
                self.track('capture', self.form + ':' + attr + ':' + value)
            elif attr.startswith('data-recipe-') or attr.startswith('data-cooking-'):
                self.track('cooking', self.recipe + ':' + attr + ':' + value)
            elif attr in ('data-observation', 'data-article-id', 'data-refresh-section',
                          'data-month', 'data-category', 'data-ledger-done', 'data-xmas-cards',
                          'data-xmas-table', 'data-record-ledger'):
                self.track(attr[5:], value)
        if tag == 'script' and 'src' in a:
            self.track('script', a.get('type', '') + ':' + a['src'])
            script = Path(urlsplit(a['src']).path).name
            if script != 'edition.js' or a.get('type') == 'module':
                self.dependencies.add(script)
        if tag == 'link' and a.get('rel') == 'stylesheet':
            self.track('stylesheet', a.get('href', ''))
            self.dependencies.add(Path(urlsplit(a.get('href', '')).path).name)
        for feature in ('photo-story', 'diagram', 'guide', 'task-list', 'illustrated'):
            if 'data-' + feature in a:
                self.track('edition', feature)
        if tag == 'figure' and 'step-illustration' in classes:
            self.figure = (a.get('data-illustration-step'), a.get('data-source-step'))
            self.track('step', self.recipe + ':' + str(self.figure[0]))
        if tag == 'img':
            self.image(a)

    def handle_endtag(self, tag):
        if tag == 'article':
            self.recipe = ''
        elif tag == 'figure':
            self.figure = None
        elif tag == 'form':
            self.form = ''

    def image(self, a):
        self.track('image')
        if 'alt' not in a:
            self.issues.append('image missing alt attribute')
        url = urlsplit(a.get('src', ''))
        if url.scheme or url.netloc or url.path.startswith('/'):
            self.issues.append('review non-issue image source')
            return
        path = (self.root / unquote(url.path)).resolve()
        shared = self.root.parent / 'photos'
        if path.is_relative_to(self.root):
            name = path.relative_to(self.root).as_posix()
        elif self.root.parent.name == 'site' and path.is_relative_to(shared):
            name = '../photos/' + path.relative_to(shared).as_posix()
        else:
            self.issues.append('image outside issue and shared photos')
            return
        if not path.is_file():
            self.issues.append('missing image ' + name)
            return
        if 'data-for' in a:
            self.track('art', a['data-for'] + ':' + name)
        if path.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp'}:
            self.issues.append('check image type on server ' + name)
        if name not in self.assets:
            self.assets[name] = digest(path)
        if self.figure is not None or name.startswith('illustrations/'):
            row = self.manifest.get(name)
            if not row or row.get('sha256') != self.assets[name]:
                self.issues.append('unmatched illustration or hash ' + name)
            elif (str(row.get('step')), row.get('sourceStep')) != self.figure:
                self.issues.append('step differs from manifest ' + name)
            elif self.recipe and self.recipe != row.get('sourceId'):
                self.issues.append('recipe differs from manifest ' + name)

    def result(self):
        for target in sorted(self.targets - self.ids):
            self.issues.append('missing anchor #' + target)
        if not self.issue or not self.page:
            self.issues.append('missing issue or page id')
        kinds = {key.partition(':')[0] for key in self.keys}
        required = set()
        if 'project' in kinds:
            required.update(('project-updates.js', 'record.css'))
        if 'capture' in kinds:
            required.add('capture.js')
        if 'cooking' in kinds:
            required.add('cooking.js')
        if 'edition' in kinds:
            required.update(('edition.css', 'edition.js'))
        if self.issue.endswith('-v2') and kinds.intersection({'check', 'observation', 'capture'}):
            required.add('state-sync.js')
        for name in sorted(required - self.dependencies):
            self.issues.append('missing dependency ' + name)
        return dict(issue=self.issue, page=self.page, keys=dict(self.keys),
                    assets=self.assets, issues=self.issues)


def inspect(root):
    manifest = root / 'illustrations.json'
    if root.parent.name == 'site' and (root / 'build-manifest.json').is_file():
        manifest = root.parent.parent / 'content' / 'issues' / root.name / 'illustrations.json'
    decisions = json.loads(manifest.read_text())['decisions'] if manifest.is_file() else []
    approved = {row['path']: row for row in decisions if row.get('status') == 'accepted'}
    pages = {}
    seen = set()
    for path in sorted(root.glob('*.html')):
        if path.is_symlink() or not path.is_file():
            raise ValueError('Expected regular HTML files')
        parser = Page(root, approved)
        parser.feed(path.read_text())
        parser.close()
        if root.parent.name == 'site' and root.name != parser.issue:
            parser.issues.append('issue id differs from issue folder')
        if (parser.issue, parser.page) in seen:
            parser.issues.append('duplicate issue and page id')
        seen.add((parser.issue, parser.page))
        pages[path.name] = parser.result()
    if not pages:
        raise ValueError('Point to the folder containing the issue HTML pages')
    return pages


def report(pages, previous):
    problems = []
    for name, page in pages.items():
        problems.extend(f'{name} | {msg}' for msg in page['issues'])
    for name, old in previous.items():
        if name not in pages:
            problems.append(name + ' | missing page')
            continue
        new = pages[name]
        if (new['issue'], new['page']) != (old['issue'], old['page']):
            problems.append(name + ' | changed issue or page id')
        missing = Counter(old['keys']) - Counter(new['keys'])
        for key, count in missing.items():
            if key != 'image:':
                problems.append(f'{name} | removed or changed {key} ({count})')
        for src, before in old['assets'].items():
            if new['assets'].get(src) != before:
                problems.append(f'{name} | review replaced or removed image {src}')
    return problems


def table(pages):
    kinds = ['image', 'step', 'check', 'form', 'project', 'recipe', 'disclosure', 'edition']
    lines = ['| Page | Images | Step figures | Checks with IDs | Forms | Project links | Recipes | Details | Components |',
             '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for name, page in pages.items():
        counts = Counter()
        for key, n in page['keys'].items():
            counts[key.partition(':')[0]] += n
        lines.append('| ' + name + ' | ' + ' | '.join(str(counts[k]) for k in kinds) + ' |')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('issue', type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--start', type=Path, help='New private review directory outside site/')
    action.add_argument('--compare', type=Path, help='Review directory from before this revision')
    args = parser.parse_args()
    root = args.issue.resolve(strict=True)
    pages = inspect(root)
    previous = {}
    if args.compare:
        previous = json.loads((args.compare / 'before.json').read_text())
    summary = table(pages)
    print(summary)
    if args.start:
        dest = args.start.resolve()
        site = next((p for p in root.parents if p.name == 'site'), root)
        if dest.is_relative_to(site):
            parser.error('Keep review files outside the served site')
        template = Path(__file__).resolve().parents[1] / 'assets' / 'issue-plan.md'
        plan = template.read_text().replace('<!-- inventory -->', summary)
        os.umask(0o077)
        dest.mkdir(mode=0o700)
        (dest / 'before.json').write_text(json.dumps(pages, indent=2, sort_keys=True) + '\n')
        (dest / 'plan.md').write_text(plan)
    problems = report(pages, previous)
    for problem in problems:
        print('Review |', problem)
    print(f'{len(pages)} pages studied, {len(problems)} items for review. Static HTML only.')
    return int(bool(problems))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f'Web review failed: {exc}')
