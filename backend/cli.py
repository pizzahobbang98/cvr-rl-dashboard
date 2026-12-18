import argparse
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description='CVR Lab-RL DashBoard — local RL analysis')
    commands=parser.add_subparsers(dest='command',required=True)
    serve=commands.add_parser('serve');serve.add_argument('--port',type=int,default=8765)
    bundle=commands.add_parser('import');bundle.add_argument('path');bundle.add_argument('--name');bundle.add_argument('--model',help='폴더 안의 ONNX 상대 경로')
    trace=commands.add_parser('trace');trace.add_argument('policy_id');trace.add_argument('path');trace.add_argument('--name')
    recording=commands.add_parser('recording');recording.add_argument('path');recording.add_argument('--policy-id')
    session=commands.add_parser('session');session.add_argument('path')
    controller=commands.add_parser('controller');controller.add_argument('path')
    commands.add_parser('list')
    args=parser.parse_args()
    if args.command=='serve':
        import uvicorn
        uvicorn.run('backend.app:app',host='127.0.0.1',port=args.port)
        return
    from .core import Store,dumps
    from .importer import import_bundle,import_csv
    store=Store()
    if args.command=='import':result=import_bundle(store,Path(args.path),args.name,model=args.model)
    elif args.command=='trace':result=import_csv(store,args.policy_id,Path(args.path),{'name':args.name} if args.name else {})
    elif args.command=='session':
        from .sessions import import_session
        result=import_session(store,Path(args.path))
    elif args.command=='controller':
        from .controllers import import_controller
        result=import_controller(store,Path(args.path))
    elif args.command=='recording':
        from .recordings import import_recording
        result=import_recording(store,Path(args.path),args.policy_id)
    else:
        result=[{'id':p['id'],'name':p['name'],'runs':len(store.runs(p['id']))} for p in store.policies()]
    print(dumps({k:result.get(k) for k in ['id','name','algorithm','warnings']} if isinstance(result,dict) else result))


if __name__=='__main__':main()
