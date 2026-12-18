"""Prepare a separate deployment without copying a Git checkout or any account settings."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'examples' / 'sharing'
# Only the application sources are needed. Never copy public/config.json, .vercel,
# .wrangler, .env, the checkout's history or other local files.
VIEWER_FILES = (
    'index.html', 'package.json', 'package-lock.json', 'tsconfig.json', 'vercel.json',
    'vite.config.ts', '.gitignore', '.vercelignore', 'src/main.tsx', 'src/Player.tsx',
    'src/coordination.ts', 'src/data.ts', 'src/mediaClock.ts', 'src/style.css',
)


def prepare(output):
    src = ROOT / 'share-viewer'
    if not (src / '.git').exists():
        raise SystemExit('저장소 루트에서 git submodule update --init --recursive 를 먼저 실행하세요.')
    revision = subprocess.check_output(
        ['git', '-C', str(ROOT), 'rev-parse', 'HEAD:share-viewer'], text=True
    ).strip()

    def read(path):
        return subprocess.check_output(['git', '-C', str(src), 'show', f'{revision}:{path}'])

    files = {f'viewer/{path}': read(path) for path in VIEWER_FILES}
    files['worker/worker.mjs'] = read('storage-worker/worker.mjs')
    files['worker/wrangler.jsonc'] = (TEMPLATES / 'wrangler.jsonc').read_bytes()
    files['viewer/public/config.json'] = (TEMPLATES / 'config.json').read_bytes()
    output.mkdir(parents=True, exist_ok=False)
    for path, data in files.items():
        target = output / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


if __name__ == '__main__':
    directory = ROOT / 'build' / 'personal-share'
    try:
        prepare(directory)
    except FileExistsError:
        raise SystemExit('기존 설정 보호를 위해 중단했습니다. build/personal-share 폴더를 확인하세요.')
    print(f'개인 배포용 코드 준비 완료: {directory}')
    print('아직 배포되지 않았습니다. docs/SHARING.md 절차에 따라 본인 주소를 설정하세요.')
