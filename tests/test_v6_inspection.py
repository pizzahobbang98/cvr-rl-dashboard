import json
import numpy as np
import pyarrow as pa
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.core import Store
from backend.inspection import inspect_samples
from backend.sensor_quality import sensor_quality,depth_units_per_meter


def test_exact_window_statistics_keep_spikes_gaps_reference_and_timestamp_boundaries():
    table=pa.table({'_step':[0,1,2,3,4],'_time':[0.,.02,.04,.06,.08],
                    'x':[0.,1.,1000.,None,2.]})
    result=inspect_samples(table,['x'],step=4,reference_step=1,start_time=.02,end_time=.06)
    s=result['statistics'][0]
    assert result['current']['step']==4 and result['reference']['step']==1
    assert result['source_count']==5 and result['window_count']==3
    assert result['window_start']['step']==1 and result['window_end']['step']==3
    assert s['count']==2 and s['missing_count']==1 and s['mean']==500.5 and s['delta']==1
    assert s['max']=={'value':1000.,'step':2,'time':.04}
    assert s['min']=={'value':1.,'step':1,'time':.02}
    assert result['basis']=='original_samples' and result['smoothing']==0
    assert inspect_samples(table,['x'],step=3,reference_step=1)['statistics'][0]['delta'] is None
    assert inspect_samples(table,['x'],start_time=9,end_time=10)['window_count']==0
    import pytest
    with pytest.raises(ValueError):inspect_samples(table,['x'],start_time=1,end_time=0)


def simple_store(tmp_path):
    store=Store(tmp_path/'db');store.save_policy({'id':'p','root':str(tmp_path),'name':'policy','config':{},'inputs':[],'outputs':[]})
    return store


def test_inspection_api_and_export_use_original_samples_and_the_same_window(tmp_path):
    store=simple_store(tmp_path);n=3001;values=np.zeros(n);values[1500]=999
    run={'id':'run','policy_id':'p','kind':'telemetry','axis':'episode_step','rows':n,
         'signals':[{'name':'value','unit':'m'}],'metadata':{},'episodes':[{'env':'0','episode':'0','count':n}]}
    store.save_run(run,{'_step':list(range(n)),'_time':list(np.arange(n)*.02),'_env':['0']*n,'_episode':['0']*n,'value':values})
    client=TestClient(create_app(store.root));base='/api/runs/run'
    reduced=client.get(base+'/signals?fields=value&limit=32').json()
    result=client.get(base+'/inspect?fields=value&step=1500&reference_step=0').json()
    assert reduced['count']<n and result['statistics'][0]['mean']==999/n
    assert result['current']['values']['value']==999
    query='fields=value&start_time=29.99&end_time=30.01'
    selected=client.get(base+'/inspect?'+query).json();exported=client.get(base+'/export?format=json&'+query).json()
    assert selected['window_count']==exported['rows']==1
    assert exported['selection']['start_time']==29.99
    assert client.get(base+'/inspect?fields=absent').status_code==400
    assert client.get(base+'/inspect?fields=value&start_time=2&end_time=1').status_code==400


def add_sensor(store,tmp_path,kind,arr,metadata=None,frames=None):
    path=tmp_path/(kind+'.npy')
    if kind=='elevation':
        path=tmp_path/'map.npz';np.savez(path,**arr)
    else:np.save(path,arr,allow_pickle=False)
    source=store.register_file('p',path)
    frame={'id':kind,'kind':kind,'file':source,'step':0,'env':'0','episode':'0',**(metadata or {})}
    run={'id':kind,'policy_id':'p','kind':'sensor_reference','axis':'static','signals':[],
         'metadata':{'time_alignment':'not_aligned'},'sensor_frames':frames or [frame]}
    if frames:run['sensor_frames']=[{**frame,**f} for f in frames]
    store.save_run(run);return run


def test_sensor_validity_rules_do_not_invent_black_image_or_negative_height_failures(tmp_path):
    store=simple_store(tmp_path)
    add_sensor(store,tmp_path,'elevation',{'x':np.array([0.,.1]),'y':np.array([0.,.1]),
       'elevation_m':np.array([[-1.,0.],[np.nan,1.]]),'hit_count':np.array([[3,2],[0,5]])})
    q=sensor_quality(store,'elevation',kind='elevation',sensor_id='elevation')
    metrics={m['key']:m['value'] for m in q['metrics']}
    assert metrics['valid_ratio']==75 and metrics['valid_count']==3 and metrics['missing_count']==1
    assert q['coverage']['valid']==[[True,True],[False,True]]
    assert q['temporal']['interval'] is None and q['temporal']['missing_frames'] is None and q['temporal']['latency'] is None
    add_sensor(store,tmp_path,'image',np.zeros((2,3,3),dtype=np.uint8))
    image=sensor_quality(store,'image',kind='image',sensor_id='image')
    assert {m['key']:m['value'] for m in image['metrics']}['decoded']=='정상'
    assert not any(m['key']=='valid_ratio' for m in image['metrics'])
    add_sensor(store,tmp_path,'depth',np.array([[0,1000,65535]]),{'depth_units_per_meter':1000,'invalid_values':[65535]})
    depth=sensor_quality(store,'depth',kind='depth',sensor_id='depth')
    assert {m['key']:m['value'] for m in depth['metrics']}['median_depth']==1.
    assert {m['key']:m['value'] for m in depth['metrics']}['valid_count']==1
    assert depth_units_per_meter({'unit':'mm'})==1000
    assert depth_units_per_meter({'unit':'cm'})==100
    assert depth_units_per_meter({}) is None
    add_sensor(store,tmp_path,'pointcloud',np.array([[0.,0,0],[1,2,3],[np.nan,1,1]]))
    point=sensor_quality(store,'pointcloud',kind='pointcloud',sensor_id='pointcloud')
    assert {m['key']:m['value'] for m in point['metrics']}['valid_count']==2
    add_sensor(store,tmp_path,'scan',np.array([1.,np.inf,-1.,0.,3.]),{'range_min':.2,'range_max':2.})
    scan=sensor_quality(store,'scan',kind='scan',sensor_id='scan')
    assert {m['key']:m['value'] for m in scan['metrics']}['valid_count']==1


def test_sensor_clock_sequence_and_step_alignment_are_separate(tmp_path):
    store=simple_store(tmp_path)
    frames=[{'step':i,'time_s':t,'sequence':seq,'capture_time_s':t,'receive_time_s':t+.02,
             'capture_clock_id':'sensor','receive_clock_id':'host'} for i,(t,seq) in enumerate([(0.,10),(.1,11),(.35,14)])]
    run=add_sensor(store,tmp_path,'pointcloud',np.zeros((1,3)),frames=frames)
    q=sensor_quality(store,'pointcloud',kind='pointcloud',sensor_id='pointcloud',step=2)
    assert np.isclose(q['temporal']['interval']['median_ms'],175)
    assert q['temporal']['missing_frames']==2 and q['temporal']['latency'] is None
    for frame in run['sensor_frames']:frame['receive_clock_id']='sensor'
    store.save_run(run);q=sensor_quality(store,'pointcloud',kind='pointcloud',sensor_id='pointcloud')
    assert np.isclose(q['temporal']['latency']['median_ms'],20)
    run['sensor_frames'][2]['time_s']=.1;run['sensor_frames'][2]['sequence']=11;store.save_run(run)
    q=sensor_quality(store,'pointcloud',kind='pointcloud',sensor_id='pointcloud')
    assert q['temporal']['nonincreasing_timestamps']==1 and q['temporal']['points'][2][2] is None
    assert q['temporal']['missing_frames'] is None
    run['sensor_frames'][0]['clock_id']='clock-a';run['sensor_frames'][1]['clock_id']='clock-b';store.save_run(run)
    assert sensor_quality(store,'pointcloud',kind='pointcloud',sensor_id='pointcloud')['temporal']['interval'] is None


def test_compressed_sensor_header_cannot_claim_an_unbounded_array(tmp_path):
    import io,zipfile,pytest
    store=simple_store(tmp_path);stream=io.BytesIO()
    np.lib.format.write_array_header_1_0(stream,{'descr':'<f8','fortran_order':False,'shape':(10**10,)})
    path=tmp_path/'invalid.npz'
    with zipfile.ZipFile(path,'w') as archive:archive.writestr('elevation_m.npy',stream.getvalue())
    source=store.register_file('p',path)
    store.save_run({'id':'invalid','policy_id':'p','metadata':{},'sensor_frames':[{'id':'elevation','kind':'elevation','file':source,'step':0}]})
    with pytest.raises(ValueError,match='메모리'):
        sensor_quality(store,'invalid',kind='elevation',sensor_id='elevation')
