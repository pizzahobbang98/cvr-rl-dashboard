"""Portable immutable workspace backup and restore to a new, empty directory."""
from pathlib import Path,PurePosixPath
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
import argparse,json,sqlite3,zipfile,os
from .core import Store,digest,uid

TABLES={'research_replays','research_project_state','research_projects','research_experiments','research_trials','policies','runs','files','evaluations','annotations','workspace_tree','live_sources','figures','share_exports'}


def create_backup(store,output):
    output=Path(output).resolve();output.parent.mkdir(parents=True,exist_ok=True)
    if output.exists():raise ValueError('이미 존재하는 백업 파일입니다.')
    with TemporaryDirectory(prefix='cvr-backup-') as temporary:
        db=Path(temporary)/'catalog.sqlite3'
        with store.lock,store.connect() as source,sqlite3.connect(db) as target:source.backup(target)
        files={};expected_hashes={};runtime_urdfs=set();roots={str(store.root):'data'}
        def add(path):
            p=Path(path)
            if p.is_file():files[str(p.resolve())]=p.resolve()
        def walk(value):
            if isinstance(value,dict):
                for k,v in value.items():
                    if isinstance(v,str) and v.startswith('/'):
                        p=Path(v)
                        if p.is_file():
                            add(p)
                            if k=='urdf':runtime_urdfs.add(str(p.resolve()))
                        elif p.is_dir() and k in ['root','session_root','recording_root','asset_root','data_file']:
                            roots.setdefault(str(p.resolve()),'external/'+uid(str(p.resolve())))
                            if k=='data_file':
                                for child in p.glob('*.parquet'):add(child)
                    walk(v)
            elif isinstance(value,list):
                for v in value:walk(v)
        with sqlite3.connect(db) as c:
            tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'research_replays' in tables:
                roots[str(store.root/'research-media')]='research-media'
                for path,sha in c.execute('SELECT path,sha256 FROM research_replays'):
                    if not Path(path).is_file():raise ValueError('등록된 비교 영상이 없습니다.')
                    expected_hashes[str(Path(path).resolve())]=sha
            if 'files' in tables:
                for path,sha in c.execute('SELECT path,sha256 FROM files'):
                    if not Path(path).is_file():raise ValueError('등록한 원본 파일이 없어 전체 백업을 완료할 수 없습니다: '+path)
                    expected_hashes[str(Path(path).resolve())]=sha
            for table in tables&TABLES:
                names=[r[1] for r in c.execute(f'PRAGMA table_info("{table}")')]
                for row in c.execute(f'SELECT * FROM "{table}"'):
                    for name,value in zip(names,row):
                        if table=='research_trials' and name=='meta':
                            # Never walk free-form user metadata as filesystem paths.
                            meta=json.loads(value)
                            for key in ('source','actor','checkpoint','parent'):
                                ref=meta.get(key)
                                if ref:
                                    path=Path(ref['path']).resolve()
                                    expected_hashes[str(path)]=ref['sha256']
                                    add(path)
                        elif name=='document':walk(json.loads(value))
                        elif name=='path':add(value)
            # Capture all declared replay dependencies; a scene alone is insufficient.
            if 'runs' in tables:
                for (doc,) in c.execute('SELECT document FROM runs'):
                    replay=json.loads(doc).get('replay') or {}
                    for relative in replay.get('asset_hashes',{}):add(Path(replay['asset_root'])/relative)
        # Raw selected captures and manifests also preserve original clock/identity.
        for name in ['runs','blobs','live-recordings','live-captures']:
            folder=store.root/name
            if folder.exists():
                for p in folder.rglob('*'):
                    if p.is_file() and not p.is_symlink():add(p)
        # Shared copies are independent from originals. Include completed
        # snapshots, without collecting temporary files or any credentials.
        shared=store.root/'shares'
        if shared.exists():
            roots[str(shared.resolve())]='shares'
            for name in ['assets','shares']:
                for p in (shared/name).rglob('*'):
                    if p.is_file() and not p.is_symlink() and p.suffix in ['.json','.rrd','.mp4','.webm','.png','.jpg','.webp']:add(p)
            if (shared/'settings.json').is_file():add(shared/'settings.json')
        manifest={'schema':1,'original_root':str(store.root),'roots':roots,'files':[],'derived_urdfs':[]}
        temp=output.with_suffix(output.suffix+'.building')
        try:
            with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=1) as z:
                z.write(db,'catalog.sqlite3');manifest['database_sha256']=digest(db)
                for original,p in sorted(files.items()):
                    root=max((r for r in roots if p.is_relative_to(r)),key=len,default=None)
                    entry=roots[root]+'/'+str(p.relative_to(root)) if root else 'external-files/'+uid(p.parent)+'/'+p.name
                    sha=digest(p)
                    if original in expected_hashes and sha!=expected_hashes[original]:raise ValueError('등록한 원본과 파일 해시가 다릅니다: '+original)
                    z.write(p,entry)
                    if digest(p)!=sha:raise ValueError('백업 중 원본 파일이 바뀌었습니다. 기록 종료 후 다시 시도하세요.')
                    manifest['files'].append({'original':original,'entry':entry,'sha256':sha,'size':p.stat().st_size})
                    if p.suffix=='.urdf' and (original in runtime_urdfs or p.is_relative_to(store.root/'blobs')):manifest['derived_urdfs'].append(original)
                z.writestr('backup.json',json.dumps(manifest,ensure_ascii=False,indent=2))
            temp.replace(output)
        except BaseException:temp.unlink(missing_ok=True);raise
    return output


def restore_backup(archive,destination):
    target=Path(destination).resolve()
    if target.exists():raise ValueError('복원은 존재하지 않는 새 폴더에만 가능합니다.')
    with zipfile.ZipFile(archive) as z:
        names=z.namelist()
        if len(names)!=len(set(names)):raise ValueError('백업 항목이 중복되었습니다.')
        if any(PurePosixPath(n).is_absolute() or '..' in PurePosixPath(n).parts for n in names):raise ValueError('백업 경로가 올바르지 않습니다.')
        manifest=json.loads(z.read('backup.json'))
        if manifest.get('schema')!=1:raise ValueError('지원하지 않는 백업입니다.')
        if sum(i.file_size for i in z.infolist())>100*1024**3:raise ValueError('백업 복원 한도100GiB를 초과합니다.')
        expected={f['entry'] for f in manifest['files']}|{'catalog.sqlite3','backup.json'}
        if set(names)!=expected:raise ValueError('백업 명세와 파일 구성이 다릅니다.')
        target.mkdir(parents=True)
        try:
            for item in manifest['files']:
                path=target/item['entry'];path.parent.mkdir(parents=True,exist_ok=True)
                with z.open(item['entry']) as source,path.open('wb') as out:
                    __import__('shutil').copyfileobj(source,out,1024*1024)
                if digest(path)!=item['sha256']:raise ValueError('백업 파일 해시가 다릅니다.')
            db=target/'catalog.sqlite3';db.write_bytes(z.read('catalog.sqlite3'))
            if digest(db)!=manifest['database_sha256']:raise ValueError('백업 데이터베이스 해시가 다릅니다.')
            mapping={f['original']:str(target/f['entry']) for f in manifest['files']}
            directories={old:str(target/new) for old,new in manifest['roots'].items()}
            def rebase(value):
                if isinstance(value,dict):return {k:rebase(v) for k,v in value.items()}
                if isinstance(value,list):return [rebase(v) for v in value]
                if isinstance(value,str):
                    if value in mapping:return mapping[value]
                    if value in directories:return directories[value]
                    if value.startswith(manifest['original_root']+'/'):return str(target/'data'/Path(value).relative_to(manifest['original_root']))
                return value
            # Original backed files keep their bytes. Only generated display URDF
            # copies are rewritten so absolute mesh paths work on a different PC.
            for original in manifest['derived_urdfs']:
                xml=ET.parse(mapping[original])
                for mesh in xml.findall('.//mesh'):
                    name=mesh.get('filename','')
                    if name in mapping:mesh.set('filename',mapping[name])
                derived=target/'restored-assets'/Path(mapping[original]).name;derived.parent.mkdir(exist_ok=True);xml.write(derived,encoding='utf-8',xml_declaration=True);mapping[original]=str(derived)
            with sqlite3.connect(db) as c:
                c.execute('PRAGMA trusted_schema=OFF')
                if c.execute("SELECT count(*) FROM sqlite_master WHERE type='trigger'").fetchone()[0]:raise ValueError('백업에 예상하지 않은 DB trigger가 있습니다.')
                tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if tables-TABLES:raise ValueError('백업에 지원하지 않는 테이블이 있습니다: '+','.join(tables-TABLES))
                # A browser tab open on the source database must not mutate its restored copy.
                if 'research_project_state' in tables:
                    c.execute("""INSERT OR IGNORE INTO research_project_state(project, generation)
                        SELECT id, '' FROM research_projects""")
                    c.execute("UPDATE research_project_state SET generation=lower(hex(randomblob(16)))")
                for table in tables:
                    columns=[r[1] for r in c.execute(f'PRAGMA table_info("{table}")')]
                    for row in c.execute(f'SELECT rowid,* FROM "{table}"').fetchall():
                        updates={}
                        for name,value in zip(columns,row[1:]):
                            if name=='document' or (table=='research_trials' and name=='meta'):updates[name]=json.dumps(rebase(json.loads(value)),ensure_ascii=False)
                            elif name in ['path','root']:updates[name]=rebase(value)
                        if updates:c.execute(f'UPDATE "{table}" SET '+','.join(f'"{k}"=?' for k in updates)+' WHERE rowid=?',(*updates.values(),row[0]))
            # Store.root is the directory containing catalog.sqlite3. Rebase original
            # data paths under target/data, while new records use target/runs.
            store=Store(target)
            (target/'RESTORED.json').write_text(json.dumps({'source':str(archive),'original_files_verified':len(manifest['files']),'policies':len(store.policies())},ensure_ascii=False,indent=2))
            return store
        except BaseException:
            __import__('shutil').rmtree(target);raise


def main():
    p=argparse.ArgumentParser(description='대시보드 자료 백업·새 폴더 복원');sub=p.add_subparsers(dest='command',required=True)
    b=sub.add_parser('backup');b.add_argument('--data',required=True);b.add_argument('--output',required=True)
    r=sub.add_parser('restore');r.add_argument('--archive',required=True);r.add_argument('--destination',required=True)
    args=p.parse_args()
    if args.command=='backup':print(create_backup(Store(Path(args.data)),Path(args.output)))
    else:print(restore_backup(Path(args.archive),Path(args.destination)).root)

if __name__=='__main__':main()
