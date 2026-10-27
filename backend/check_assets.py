"""Verify local data/model copies against the version-controlled manifest; never train."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    manifest = json.loads((ROOT/'assets-manifest.json').read_text())
    failures = []
    for name, digest in manifest.items():
        path = ROOT/name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            failures.append(name)
    if failures:
        print('Missing or changed assets: ' + ', '.join(failures))
        print('Restore trusted local copies. Do not retrain to satisfy this check.')
        return 1
    print(f'All {len(manifest)} historical/model assets match their recorded hashes.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
