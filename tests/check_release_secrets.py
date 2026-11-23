"""Fail builds on common credentials. Output only paths and rule names."""

import argparse
from pathlib import Path
import re
import subprocess
import sys
import tarfile

RULES = {
    'private key': rb'(?m)^-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----\s*$',
    'GitHub token': rb'\b(?:gh[pousr]_[a-zA-Z0-9]{36,255}|github_pat_[a-zA-Z0-9_]{40,255})\b',
    'Slack token': rb'\bxox[baprs]-[a-zA-Z0-9-]{20,200}\b',
    'AWS access ID': rb'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b',
    'OpenAI token': rb'\bsk-(?:proj-|svcacct-)[A-Za-z0-9_-]{32,255}\b',
    'credentials in URL': rb'https?://[^\s:/@<>"\x27]+:[^\s/@<>"\x27]+@',
}


def violations(path, content):
    for rule, pattern in RULES.items():
        if re.search(pattern, content):
            print(f'{path}: {rule}')
            yield rule


def git(*args):
    return subprocess.check_output(('git', *args))


def history():
    for line in git('rev-list', '--all', '--objects').splitlines():
        object_id, _, name = line.partition(b' ')
        kind = git('cat-file', '-t', object_id).strip()
        if kind in (b'blob', b'commit', b'tag'):
            yield name.decode(errors='backslashreplace') or object_id.decode(), git('cat-file', kind, object_id)


def payload(path):
    with tarfile.open(path, 'r:gz') as archive:
        for member in archive:
            if member.isreg():
                with archive.extractfile(member) as stream:
                    yield member.name, stream.read()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--history', action='store_true')
    mode.add_argument('--payload', type=Path)
    args = parser.parse_args()
    entries = history() if args.history else payload(args.payload)
    count = 0
    failures = 0
    for path, content in entries:
        count += 1
        failures += sum(1 for _ in violations(path, content))
    print(f'Secret scan checked {count} objects. Findings: {failures}.')
    return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
