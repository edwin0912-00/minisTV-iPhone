"""Offline release hygiene and syntax checks; does not connect to the TV."""
from pathlib import Path
import ast,re,subprocess,json
root=Path(__file__).resolve().parents[1]
files=subprocess.check_output(['git','ls-files','-z','--cached','--others','--exclude-standard'],cwd=root).split(b'\0')
for entry in files:
 if not entry:continue
 p=root/entry.decode()
 if not p.is_file():continue
 if p.suffix=='.py':ast.parse(p.read_text(),filename=str(p))
 if p.suffix=='.js':subprocess.run(['node','--check',str(p)],check=True,capture_output=True)
 if p.suffix in ('.py','.js','.html','.md','.json','.css'):
  text=p.read_text()
  patterns=[r'192\.168\.1\.(35|36|37)\b',r'-----BEGIN (?:RSA |EC )?PRIVATE KEY-----',r'https?://[^\s\"\']*voidboost',r'(?:gho_|ghp_)[A-Za-z0-9]{20,}']
  if any(re.search(x,text) for x in patterns):raise SystemExit('Unsafe release content in '+str(p.relative_to(root)))
 if p.suffix in ('.pem','.key','.p12','.pfx','.mp4','.mkv','.m4a','.torrent','.aria2','.piece','.ts','.raw','.ac3','.mka','.m3u8','.sqlite','.sqlite3','.db') or p.name=='.env':raise SystemExit('Artifact in release: '+str(p.relative_to(root)))
config=json.loads((root/'config.example.json').read_text());assert config['MINIS_TV_IP']=='' and config['MINIS_TV_MQTT_PASSWORD']==''
print('PASS: Python/JavaScript syntax, artifact exclusions, empty config and private-data scan')
