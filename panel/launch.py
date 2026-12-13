#!/usr/bin/env python3
"""Start minisTV panel; reload authorized local runtime configuration first."""
import os, socket, subprocess, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from app_core.runtime_config import load_runtime_env
load_runtime_env()
PORT = int(os.environ.get('MINIS_TV_PANEL_PORT', '18910'))
if not 1024 <= PORT <= 65535:
    raise SystemExit('MINIS_TV_PANEL_PORT must be 1024–65535')
def available():
    try:
        with socket.create_connection(('127.0.0.1', PORT), .4): return True
    except OSError: return False
if not available():
    env = os.environ.copy()
    env['MINIS_TV_PANEL_PORT'] = str(PORT)
    process = subprocess.Popen([sys.executable, str(HERE/'api.py')], cwd=str(HERE), env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    state = Path(env.get('MINIS_TV_STATE_DIR', str(ROOT/'.local'))).expanduser()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    pidfile = state/f'panel-{PORT}.pid'
    pidfile.write_text(str(process.pid) + '\n', encoding='ascii')
    pidfile.chmod(0o600)
    for _ in range(30):
        if available(): break
        if process.poll() is not None:
            raise SystemExit('minisTV API failed to start; check local configuration and port')
        time.sleep(.2)
    if not available(): raise SystemExit('minisTV did not become ready; no page was opened')
url = f'http://127.0.0.1:{PORT}/'
print('Minis TV panel:', url)
try: subprocess.run(['minis-open', url], check=False, timeout=10)
except (FileNotFoundError, subprocess.TimeoutExpired): pass
