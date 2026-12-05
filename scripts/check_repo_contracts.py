#!/usr/bin/env python3
"""Offline repository contracts; never import or execute the files being checked."""

from __future__ import annotations

import argparse
from collections import Counter
import io
from pathlib import Path, PurePosixPath
import plistlib
import re
import shutil
import subprocess
import sys
import tokenize
from xml.parsers.expat import ExpatError


ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP_LIMIT = 11_000
ROOT_INSTRUCTIONS_LIMIT = 300
SCHEDULES = {
    'ai.openclaw.finance-refresh': {'Hour': 6, 'Minute': 15},
    'ai.openclaw.forecast-ledger-capture': {'Hour': 7, 'Minute': 35},
}


def repository_files(root: Path) -> list[str]:
    result = subprocess.run(
        ['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'],
        cwd=root, capture_output=True, check=True,
    )
    return sorted(set(result.stdout.decode('utf-8').rstrip('\0').split('\0')) - {''})


def protected_path(name: str) -> bool:
    path = PurePosixPath(name)
    return (
        '.backup' in path.parts
        or name == '.claude/settings.local.json'
        or (name.startswith('openclaw/skills/') and name.endswith('.local.md'))
    )


def launchagent_errors(name: str, payload: object) -> list[str]:
    errors = []
    if not isinstance(payload, dict):
        return ['LaunchAgent must be a dictionary']
    label = payload.get('Label')
    if not isinstance(label, str) or label != PurePosixPath(name).stem:
        errors.append('Label must match the plist filename')
    arguments = payload.get('ProgramArguments')
    program = payload.get('Program')
    if arguments is not None and (
        not isinstance(arguments, list) or not arguments
        or any(not isinstance(item, str) or not item for item in arguments)
    ):
        errors.append('ProgramArguments must be a nonempty list of nonempty strings')
    if program is not None and (not isinstance(program, str) or not program):
        errors.append('Program must be a nonempty string')
    if program is None and arguments is None:
        errors.append('Program or ProgramArguments is required')
    for field in ['StandardOutPath', 'StandardErrorPath']:
        if field in payload and (not isinstance(payload[field], str) or not payload[field]):
            errors.append(f'{field} must be a nonempty string')
    environment = payload.get('EnvironmentVariables', {})
    if not isinstance(environment, dict) or any(
        not isinstance(key, str) or not isinstance(value, str)
        for key, value in environment.items()
    ):
        errors.append('EnvironmentVariables must map strings to strings')
    schedule = payload.get('StartCalendarInterval')
    if schedule is not None:
        entries = schedule if isinstance(schedule, list) else [schedule]
        ranges = {'Minute': (0, 59), 'Hour': (0, 23), 'Day': (1, 31),
                  'Weekday': (0, 7), 'Month': (1, 12)}
        if not entries:
            errors.append('StartCalendarInterval must not be empty')
        for entry in entries:
            if not isinstance(entry, dict) or not entry:
                errors.append('Calendar interval must be a nonempty dictionary')
                continue
            if any(key not in ranges or type(value) is not int
                   or not ranges[key][0] <= value <= ranges[key][1]
                   for key, value in entry.items()):
                errors.append('Calendar interval contains an invalid field or value')
    if isinstance(label, str) and label in SCHEDULES and schedule != SCHEDULES[label]:
        errors.append('Finance dependency schedule differs from its reviewed contract')
    return errors


def check_files(root: Path, names: list[str]) -> tuple[list[str], Counter]:
    errors: list[str] = []
    counts: Counter = Counter()
    labels: dict[str, str] = {}
    for name in names:
        path = root / name
        if protected_path(name):
            errors.append(f'{name}: machine-local override must not be tracked')
            continue
        if path.is_symlink():
            # Never follow links into a deployed runtime or a credential location.
            counts['symlinks_not_followed'] += 1
            continue
        if not path.exists():
            continue  # A tracked file deleted in the working tree.
        if path.suffix not in {'.py', '.sh', '.command', '.plist'} and not path.stat().st_mode & 0o111:
            continue
        try:
            data = path.read_bytes()
        except OSError as exc:
            errors.append(f'{name}: cannot read ({type(exc).__name__})')
            continue
        first_line = data.split(b'\n', 1)[0].decode('ascii', errors='replace')
        if path.suffix == '.py' or re.match(r'^#!.*\bpython[0-9.]*\b', first_line):
            counts['python'] += 1
            try:
                compile(data, name, 'exec', dont_inherit=True)
                for token in tokenize.tokenize(io.BytesIO(data).readline):
                    if token.type == tokenize.INDENT and ('\t' in token.string or len(token.string) % 4):
                        errors.append(f'{name}:{token.start[0]}: indentation must use multiples of four spaces')
            except (SyntaxError, ValueError) as exc:
                errors.append(f'{name}:{getattr(exc, "lineno", 0)}: invalid Python syntax')
        shell = re.match(r'^#!(?:/usr/bin/env\s+)?(?:/[^ ]*/)?(bash|sh|zsh)(?:\s|$)', first_line)
        if shell or path.suffix == '.sh':
            interpreter = shell.group(1) if shell else 'bash'
            counts[interpreter] += 1
            binary = shutil.which(interpreter)
            if binary is None:
                errors.append(f'{name}: required syntax checker {interpreter} is unavailable')
            else:
                result = subprocess.run(
                    [binary, *(['-f'] if interpreter == 'zsh' else []), '-n', str(path)],
                    capture_output=True, timeout=10,
                    env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'ZDOTDIR': '/dev/null'},
                )
                if result.returncode:
                    errors.append(f'{name}: invalid {interpreter} syntax')
        if path.suffix == '.plist':
            counts['plist'] += 1
            try:
                payload = plistlib.loads(data)
            except (plistlib.InvalidFileException, ValueError, TypeError, OverflowError, ExpatError):
                errors.append(f'{name}: malformed plist')
                continue
            if 'launchagents' in path.parts:
                errors.extend(f'{name}: {message}' for message in launchagent_errors(name, payload))
                label = payload.get('Label') if isinstance(payload, dict) else None
                if isinstance(label, str):
                    if label in labels:
                        errors.append(f'{name}: duplicate LaunchAgent Label also in {labels[label]}')
                    labels[label] = name
    for label in SCHEDULES:
        if label not in labels:
            errors.append(f'{label}: required finance LaunchAgent is absent')
    bootstrap_paths = ['openclaw/workspace/AGENTS.md', 'openclaw/workspace/TOOLS.md']
    total = 0
    for name in bootstrap_paths:
        path = root / name
        if path.is_symlink():
            errors.append(f'{name}: cannot measure a linked bootstrap file')
        elif path.is_file():
            total += len(path.read_text(encoding='utf-8'))
    counts['workspace_bootstrap_characters'] = total
    if total >= BOOTSTRAP_LIMIT:
        errors.append(f'workspace bootstrap: {total} characters exceeds budget (<{BOOTSTRAP_LIMIT})')
    instructions = root / 'AGENTS.md'
    if instructions.is_symlink():
        errors.append('AGENTS.md: cannot measure linked root instructions')
    elif instructions.is_file():
        size = instructions.stat().st_size
        counts['root_instruction_bytes'] = size
        if size > ROOT_INSTRUCTIONS_LIMIT:
            errors.append(f'AGENTS.md: {size} bytes exceeds budget ({ROOT_INSTRUCTIONS_LIMIT})')
    return errors, counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    arguments = parser.parse_args()
    try:
        errors, counts = check_files(arguments.root, repository_files(arguments.root))
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        print(f'Cannot complete checks: {type(exc).__name__}', file=sys.stderr)
        return 2
    for message in errors:
        print(message, file=sys.stderr)
    print('Checked ' + ', '.join(f'{key}={value}' for key, value in sorted(counts.items())))
    return bool(errors)


if __name__ == '__main__':
    sys.exit(main())
