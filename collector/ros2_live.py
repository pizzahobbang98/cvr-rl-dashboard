"""Opt-in ROS2 read-only subscriber. No publishers, services or robot commands.

Run using the ROS2 environment's Python, from the dashboard project directory.
All ROS imports are deferred; --help and mapping tests need no ROS installation.
"""
import argparse,json,queue,threading,time,urllib.request,urllib.error,urllib.parse,sys,uuid
from . import live_mapping as mapping
from .live_pose import PoseComposer

class Sender:
    def __init__(self,url,source,config,capacity=16):
        self.url=url.rstrip('/')+'/api/live-sources/'+source;self.config=config;self.queue=queue.Queue(maxsize=capacity);self.closed=threading.Event();self.dropped=0;self.errors=0;self.last_error='';self.sent=0;self.producer_id=uuid.uuid4().hex;self.last_offer={};self.state_throttled=0
        self.sensor_queues={kind:queue.Queue(maxsize=1) for kind in ['image','points']}
        self.sensor_threads=[threading.Thread(target=self.sensor_work,args=(kind,),daemon=True) for kind in self.sensor_queues]
        self.pose_composer=PoseComposer(config)
        self.thread=threading.Thread(target=self.work,daemon=True);self.thread.start()
        for worker in self.sensor_threads:worker.start()
    def offer(self,kind,message,sequence):
        if kind in ['lowstate','joint_state','imu']:
            now=time.monotonic();last=getattr(self,'last_offer',{})
            if now-last.get(kind,0)<1/getattr(self,'config',{}).get('state_hz',50):self.state_throttled=getattr(self,'state_throttled',0)+1;return
            self.last_offer=last;last[kind]=now
        if kind in ['image','points'] and len(message.data)>8*1024**2:self.dropped+=1;return
        target=getattr(self,'sensor_queues',{}).get(kind,self.queue)
        try:target.put_nowait((kind,message,sequence))
        except queue.Full:
            # A monitor must recover toward the newest state, not preserve an old backlog.
            try:target.get_nowait();target.task_done();self.dropped+=1
            except queue.Empty:pass
            try:target.put_nowait((kind,message,sequence))
            except queue.Full:self.dropped+=1
    def request(self,path,body,query=None):
        if query:path+='?'+urllib.parse.urlencode({k:v for k,v in query.items() if v is not None})
        encoded=json.dumps(body,allow_nan=False).encode() if isinstance(body,dict) else body
        request=urllib.request.Request(self.url+path,data=encoded,headers={'Content-Type':'application/json' if isinstance(body,dict) else 'application/octet-stream'},method='POST')
        with urllib.request.urlopen(request,timeout=3) as response:return json.load(response)
    def work(self):
        last={}
        while not self.closed.is_set():
            try:kind,message,sequence=self.queue.get(timeout=.2)
            except queue.Empty:continue
            try:
                row=getattr(mapping,kind)(message,self.config,sequence);self.pose_composer.apply(row);row.update(adapter_dropped=self.dropped,producer_id=self.producer_id);self.request('/samples',row)
                self.sent+=1
            except Exception as exc:self.errors+=1;self.last_error=str(exc)
            finally:self.queue.task_done()
    def sensor_work(self,kind):
        target=self.sensor_queues[kind];last=0.
        while not self.closed.is_set():
            if self.closed.wait(max(0.,last+1/self.config['sensor_hz']-time.monotonic())):break
            try:_,message,sequence=target.get(timeout=.2)
            except queue.Empty:continue
            try:
                blob,frame,t,clock=self.sensor_blob(kind,message)
                self.request('/sensors/'+kind,blob,{'frame_id':frame,'source_time':t,'clock_id':clock});self.sent+=1;last=time.monotonic()
            except Exception as exc:self.errors+=1;self.last_error=str(exc)
            finally:target.task_done()

    def sensor_blob(self,kind,message):
        t,clock=mapping.stamp(message);frame=message.header.frame_id
        if kind=='image':
            data=bytes(message.data)
            if hasattr(message,'format'):
                if not data.startswith((b'\xff\xd8',b'\x89PNG')):raise ValueError('현재 수신기는 JPEG/PNG CompressedImage를 지원합니다.')
                return data,frame,t,clock
            # Lossless raw RGB/BGR/mono conversion; do not pretend JPEG quality is raw.
            import numpy as np
            from PIL import Image
            from io import BytesIO
            encoding=message.encoding.lower();channels=1 if encoding=='mono8' else 3
            if encoding not in ['rgb8','bgr8','mono8']:raise ValueError('raw Image는 rgb8/bgr8/mono8을 지원합니다. 다른 형식은 압축 토픽을 연결하세요.')
            raw=np.frombuffer(data,dtype=np.uint8).reshape(message.height,message.step)[:,:message.width*channels].reshape((message.height,message.width) if channels==1 else (message.height,message.width,channels))
            if encoding=='bgr8':raw=raw[:,:,::-1]
            out=BytesIO();Image.fromarray(raw).save(out,format='PNG');return out.getvalue(),frame,t,clock
        import numpy as np
        from sensor_msgs_py import point_cloud2
        raw=point_cloud2.read_points(message,field_names=('x','y','z'),skip_nans=True)
        # Go2 clouds also carry integer ring/time fields; Humble read_points_numpy
        # rejects mixed field datatypes even when selecting only float XYZ.
        points=np.stack([raw[a] for a in 'xyz'],axis=-1).reshape(-1,3) if getattr(getattr(raw,'dtype',None),'names',None) else np.asarray(list(raw),dtype=np.float32).reshape(-1,3)
        points=points[np.isfinite(points).all(1)]
        if len(points)>200000:raise ValueError('점군이20만점을 넘습니다. 표시 예산을 조정하거나 명시적으로 축소한 토픽을 선택하세요.')
        return points.astype('<f4').tobytes(),frame,t,clock
    def close(self):
        self.closed.set()
        for worker in [self.thread,*self.sensor_threads]:worker.join(timeout=4)


def main():
    parser=argparse.ArgumentParser(description='Go2/ROS2 읽기 전용 대시보드 수신기')
    parser.add_argument('--source',required=True);parser.add_argument('--url',default='http://127.0.0.1:8765');parser.add_argument('--probe',action='store_true');args=parser.parse_args()
    try:
        with urllib.request.urlopen(args.url.rstrip('/')+'/api/live-sources/'+args.source,timeout=3) as response:config=json.load(response)
    except Exception as exc:raise SystemExit('대시보드와 수신 설정을 확인하세요: '+str(exc))
    try:import rclpy
    except ImportError:raise SystemExit('rclpy를 찾지 못했습니다. 로봇과 통신하는 ROS2 터미널에서 setup.bash를 불러온 Python으로 실행하세요. 이 대시보드 venv에 ROS를 자동 설치하지 않습니다.')
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data,QoSProfile,DurabilityPolicy,ReliabilityPolicy
    from rosidl_runtime_py.utilities import get_message
    rclpy.init();node=Node('cvr_dashboard_readonly');subscriptions=[];sender=None
    try:
        # Read discovery only; no publishers or parameter/control clients are created.
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:rclpy.spin_once(node,timeout_sec=.1)
        available=dict(node.get_topic_names_and_types());report={'source':args.source,'read_only':True,'topics':{k:{'topic':v,'types':available.get(v,[])} for k,v in config['topics'].items() if v},'mapping_confirmed':config['mapping_confirmed'],'available_topics':available}
        print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
        if args.probe:return
        if config['topics'].get('lowstate') and not config['mapping_confirmed']:raise SystemExit('LowState motor_order를 확인하고 대시보드 수신 설정의 mapping_confirmed를 저장한 뒤 실행하세요.')
        expected={'lowstate':{'unitree_go/msg/LowState'},'joint_state':{'sensor_msgs/msg/JointState'},'imu':{'sensor_msgs/msg/Imu'},'odometry':{'nav_msgs/msg/Odometry'},'image':{'sensor_msgs/msg/CompressedImage','sensor_msgs/msg/Image'},'points':{'sensor_msgs/msg/PointCloud2'},'transforms':{'tf2_msgs/msg/TFMessage'},'policy':{'std_msgs/msg/String'}}
        aliases={'joint_states':'joint_state','odom':'odometry','tf':'transforms'}
        for key,topic in config['topics'].items():
            if not topic:continue
            kind=aliases.get(key,key);types=available.get(topic,[])
            if not types:print(f'토픽 대기: {topic}',file=sys.stderr);continue
            type_name=next((t for t in types if t in expected[kind]),None)
            if not type_name:raise SystemExit(f'{topic}: 지원 자료형과 다릅니다: {types}')
            subscriptions.append((kind,topic,get_message(type_name)))
        if not subscriptions:raise SystemExit('구독할 토픽이 없습니다. --probe 결과로 토픽 설정을 맞추세요.')
        # Start only the dashboard receiver after a successful read-only discovery.
        request=urllib.request.Request(args.url.rstrip('/')+'/api/live-sources/'+args.source+'/start',data=b'{}',headers={'Content-Type':'application/json'},method='POST')
        with urllib.request.urlopen(request,timeout=15) as response:json.load(response)
        sender=Sender(args.url,args.source,config);counts={}
        def callback(kind):
            def receive(message):counts[kind]=counts.get(kind,0)+1;sender.offer(kind,message,counts[kind])
            return receive
        for kind,topic,message_type in subscriptions:
            node.create_subscription(message_type,topic,callback(kind),qos_profile_sensor_data)
            if kind=='transforms':
                static=QoSProfile(depth=100,durability=DurabilityPolicy.TRANSIENT_LOCAL,reliability=ReliabilityPolicy.RELIABLE)
                node.create_subscription(message_type,'/tf_static',callback(kind),static)
        last=time.monotonic()
        while rclpy.ok():
            rclpy.spin_once(node,timeout_sec=.1)
            if time.monotonic()-last>3:
                print(json.dumps({'received':counts,'sent':sender.sent,'state_display_skipped':sender.state_throttled,'queue_dropped':sender.dropped,'errors':sender.errors,'last_error':sender.last_error},ensure_ascii=False),flush=True);last=time.monotonic()
    except (KeyboardInterrupt,rclpy.executors.ExternalShutdownException):pass
    finally:
        if sender:sender.close()
        node.destroy_node()
        if rclpy.ok():rclpy.shutdown()

if __name__=='__main__':main()
