"""Local read-only snapshot of saved research results, with no absolute source paths."""
from pathlib import Path
from urllib.parse import urlencode
from tempfile import TemporaryDirectory
import json
import subprocess
from .core import Store,DATA,ROOT
from .research import catalogue,compare,init,one


def snapshot(store,*,local=True):
    cards=catalogue(store)
    index={'/research':cards,'/lab-evidence':{},'/research-activity':{},'/research-lineage':{}}
    if local:
        from .lab_activity import activity
        from .lab_lineage import lineage
        evidence=ROOT/'frontend/public/research-local/index.json'
        if evidence.exists():
            assets=json.loads(evidence.read_text())
            index['/lab-evidence']={p['id']:assets[p['id']] for p in cards if p['id'] in assets}
        index['/research-activity']={**activity(store),'snapshot':True}
        index['/research-lineage']={**lineage(store),'snapshot':True}
    for p in cards:
        detail=catalogue(store,p['id'])
        index['/research/'+p['id']]=detail
        for a in detail['experiments']:
            conditions=set()
            for job in a['jobs']:
                conditions.update(job['summary'])
                job['error']='실패 원인은 로컬 앱에서 확인하세요.' if job['error'] else None
                with store.connect() as db:t=one(db,'trials',job['id'])
                meta=json.loads(t['meta'])
                index['/research-trials/'+job['id']+'?'+urlencode(dict(project_id=p['id']))]={**job,'plan':{k:v for k,v in a.items() if k!='jobs'},
                    'metadata':{'steps':meta.get('steps'),'policy':meta.get('policy'),
                    'source_sha256':(meta.get('source') or {}).get('sha256'),'checkpoint_sha256':job['checkpoint']},
                    'episodes':json.loads(t['episodes'])}
            for b in detail['experiments']:
                if a['id']==b['id'] or a['protocol']!=b['protocol']:continue
                for condition in conditions.intersection(c for j in b['jobs'] for c in j['summary']):
                    key='/research-compare?'+urlencode(dict(left=a['id'],right=b['id'],condition=condition,project_id=p['id']))
                    try:index[key]=compare(store,a['id'],b['id'],condition,p['id'])
                    except ValueError as exc:index[key]={'previewError':str(exc)}
    # A saved HTML file must never combine different project lifetimes.
    if local:
        original={p['id']:p['generation'] for p in cards}
        if original!={p['id']:p['generation'] for p in catalogue(store)}:
            raise ValueError('저장 중 프로젝트 목록이 바뀌었습니다. 다시 저장하세요.')
    return index


def build(store,*,local=True):
    out=store.root/'projects.html'
    data=json.dumps(snapshot(store,local=local),ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<','\\u003c')
    root=ROOT/'frontend'
    with TemporaryDirectory(dir=store.root) as temp:
        bundle=Path(temp)/'preview.js'
        subprocess.run([root/'node_modules/.bin/esbuild','src/preview.tsx','--bundle','--minify',
                        '--define:process.env.NODE_ENV="production"','--external:/fonts/*','--outfile='+str(bundle)],
                       cwd=root,check=True)
        css=bundle.with_suffix('.css').read_text().replace('/fonts/','../frontend/public/fonts/')
        html='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>CVR · 프로젝트</title>'
        html+='<style>'+css+'</style><div id="root"></div><script>window.__RESEARCH_PREVIEW__='+data+'</script><script>'+bundle.read_text()+'</script></html>'
        tmp=Path(temp)/'snapshot.html';tmp.write_text(html);tmp.replace(out)
    return out


if __name__=='__main__':
    store=Store(DATA);init(store);print(build(store))
