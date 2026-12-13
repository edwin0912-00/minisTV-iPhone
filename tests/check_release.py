"""Offline release hygiene and syntax checks; does not connect to a television."""
from pathlib import Path
import ast
import json
import re
import subprocess

root = Path(__file__).resolve().parents[1]
files = subprocess.check_output(
    ['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=root
).split(b'\0')
private_ip = re.compile(
    r'(?<![\d.])(?:10(?:\.\d{1,3}){3}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|192\.168(?:\.\d{1,3}){2})(?![\d.])'
)
blocked = [
    re.compile(r'\bjarvis\b', re.I),
    re.compile(r'\btailnet\b|\btailscale\b|\.ts\.net', re.I),
    re.compile(r'voidboost', re.I),
    re.compile(r'\b55a56e\b', re.I),
    re.compile(r'tinydolbo', re.I),
    re.compile(r'movistar|clearvpn', re.I),
    re.compile(r'-----BEGIN (?:RSA |EC )?PRIVATE KEY-----'),
    re.compile(r'(?:gho_|ghp_)[A-Za-z0-9]{20,}'),
]
policy_file = Path(__file__).resolve()
script_tag = re.compile(r'<script\b([^>]*)>([\s\S]*?)</script\s*>', re.I)
script_type = re.compile(r'\btype\s*=\s*["\']?([^\s"\'>]+)', re.I)
script_src = re.compile(r'\bsrc\s*=', re.I)
js_types = {'text/javascript', 'application/javascript', 'text/ecmascript', 'application/ecmascript', 'module'}


def check_inline_scripts(path, source):
    for index, match in enumerate(script_tag.finditer(source), 1):
        attrs, code = match.groups()
        if script_src.search(attrs) or not code.strip():
            continue
        type_match = script_type.search(attrs)
        kind = type_match.group(1).lower() if type_match else 'text/javascript'
        if kind not in js_types:
            continue
        command = ['node', '--check']
        if kind == 'module':
            command.append('--input-type=module')
        command.append('-')
        result = subprocess.run(command, input=code, text=True, capture_output=True)
        if result.returncode:
            raise SystemExit(
                f'Inline JavaScript syntax failed in {path} script {index}: {result.stderr.strip()}'
            )


for entry in files:
    if not entry:
        continue
    path = root / entry.decode()
    if not path.is_file():
        continue
    if path.suffix == '.py':
        ast.parse(path.read_text(), filename=str(path))
    if path.suffix == '.js':
        subprocess.run(['node', '--check', str(path)], check=True, capture_output=True)
    if path.suffix in ('.py', '.js', '.html', '.md', '.json', '.css'):
        text = path.read_text()
        relative = path.relative_to(root)
        if relative.parts[0] != 'tests' and private_ip.search(text):
            raise SystemExit('Private network address in ' + str(relative))
        if path.resolve() != policy_file and any(pattern.search(text) for pattern in blocked):
            raise SystemExit('Unsafe release content in ' + str(relative))
        if path.suffix == '.html':
            check_inline_scripts(relative, text)
    if path.suffix in (
        '.pem', '.key', '.p12', '.pfx', '.mp4', '.mkv', '.m4a', '.torrent', '.aria2',
        '.piece', '.ts', '.raw', '.ac3', '.mka', '.m3u8', '.sqlite', '.sqlite3', '.db'
    ) or path.name == '.env':
        raise SystemExit('Artifact in release: ' + str(path.relative_to(root)))

config = json.loads((root / 'config.example.json').read_text())
assert config['MINIS_TV_IP'] == '' and config['MINIS_TV_MQTT_PASSWORD'] == ''
print('PASS: Python/JavaScript syntax, inline scripts, artifact exclusions, empty config and private-data scan')
