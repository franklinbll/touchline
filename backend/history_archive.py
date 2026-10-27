"""Build/restore only manifest-listed historical CSVs, with hashes checked before writes."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import zipfile
from backend.historical_data import ROOT

ARCHIVE = ROOT/'runtime-assets/history.zip'
CHECKSUM = ROOT/'runtime-assets/history.sha256'


def manifest():
    return {k:v for k,v in json.loads((ROOT/'assets-manifest.json').read_text()).items() if k.startswith(('data/raw/','data/processed/'))}


def build():
    files={}
    for name,digest in manifest().items():
        data=(ROOT/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=digest:
            raise ValueError('Historical asset hash mismatch')
        files[name]=data
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        for name,data in sorted(files.items()):
            entry=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            entry.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(entry,data)
    content=buffer.getvalue()
    ARCHIVE.parent.mkdir(exist_ok=True)
    ARCHIVE.write_bytes(content)
    CHECKSUM.write_text(hashlib.sha256(content).hexdigest()+'\n',encoding='ascii')
    return len(files)


def verify_or_restore(*,restore=False,root=ROOT):
    content=ARCHIVE.read_bytes()
    if hashlib.sha256(content).hexdigest()!=CHECKSUM.read_text().strip():
        raise ValueError('Archive checksum mismatch')
    expected=manifest()
    pending=[]
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names=archive.namelist()
        if len(names)!=len(expected) or set(names)!=set(expected):
            raise ValueError('Archive must contain exactly the approved historical CSVs')
        for name,digest in expected.items():
            destination=(Path(root)/name).resolve()
            if not destination.is_relative_to(Path(root).resolve()):
                raise ValueError('Archive path outside destination')
            data=archive.read(name)
            if hashlib.sha256(data).hexdigest()!=digest:
                raise ValueError('Archived CSV hash mismatch')
            if destination.exists():
                if hashlib.sha256(destination.read_bytes()).hexdigest()!=digest:
                    raise ValueError('Existing historical data differ; refusing to overwrite')
            elif restore:
                pending.append((destination,data))
    for destination,data in pending:
        destination.parent.mkdir(parents=True,exist_ok=True)
        with destination.open('xb') as file:
            file.write(data)
    return len(expected)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--build',action='store_true')
    mode.add_argument('--restore',action='store_true')
    args=parser.parse_args()
    try:
        count=build() if args.build else verify_or_restore(restore=args.restore)
        print(f'Historical archive verified: {count} exact CSV files; no retraining.')
        return 0
    except Exception:
        print('Historical archive verification failed; no mismatching local data overwritten.')
        return 1


if __name__=='__main__':
    raise SystemExit(main())
