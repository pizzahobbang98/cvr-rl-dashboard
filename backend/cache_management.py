"""Only disposable replay RRDs; registered originals are never removed."""
import time


def cache_info(store):
    files=list((store.root/'rrd').glob('*.rrd'))
    return {'files':len(files),'bytes':sum(p.stat().st_size for p in files),'budget_bytes':2*1024**3}


def prune_cache(store,budget=2*1024**3,min_age=86400):
    with store.connect() as c:registered={r[0] for r in c.execute('SELECT path FROM files')}
    files=sorted((store.root/'rrd').glob('*.rrd'),key=lambda p:p.stat().st_mtime)
    total=sum(p.stat().st_size for p in files);removed=0;freed=0
    for path in files:
        if total<=budget:break
        if str(path) in registered or time.time()-path.stat().st_mtime<min_age:continue
        size=path.stat().st_size;path.unlink();path.with_suffix('.metrics.json').unlink(missing_ok=True);total-=size;freed+=size;removed+=1
    return {'removed':removed,'freed_bytes':freed,**cache_info(store)}
