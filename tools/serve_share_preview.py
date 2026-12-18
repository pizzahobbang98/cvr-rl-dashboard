"""An independent static server with real HTTP Range support; no catalogue API."""
import argparse
from pathlib import Path
import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--port', type=int, default=18765)
    args = parser.parse_args()
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    app.mount('/', StaticFiles(directory=args.directory.resolve(), html=True))
    uvicorn.run(app, host='127.0.0.1', port=args.port, access_log=False)
