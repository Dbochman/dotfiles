#!/usr/bin/env python3
"""List log destinations declared by tracked LaunchAgents; never query live jobs."""

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import plistlib


@dataclass(frozen=True)
class LogDestination:
    source: str
    label: str
    stdout: str | None
    stderr: str | None


def catalog(root: Path) -> list[LogDestination]:
    records = []
    for path in sorted((root / 'openclaw/launchagents').glob('*.plist')):
        if path.is_symlink():
            raise ValueError('LaunchAgent catalog refuses linked source files')
        data = plistlib.loads(path.read_bytes())
        if not isinstance(data, dict):
            raise ValueError('LaunchAgent source must be a dictionary')
        label = data.get('Label')
        if not isinstance(label, str) or label != path.stem:
            raise ValueError('LaunchAgent label must match its source filename')
        destinations = [data.get(name) for name in ['StandardOutPath', 'StandardErrorPath']]
        if any(value is not None and (not isinstance(value, str) or not value) for value in destinations):
            raise ValueError('Log destinations must be nonempty strings')
        records.append(LogDestination(str(path.relative_to(root)), label, *destinations))
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    print(json.dumps([asdict(row) for row in catalog(args.root)], indent=2))


if __name__ == '__main__':
    main()
