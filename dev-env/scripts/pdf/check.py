import sys
if __name__ == '__main__' and sys.argv[1:2] in (['--help'], ['-h']):
    print('リポジトリ直下で python3 dev-env/scripts/pdf/check.py  Markdown 内のリンク切れを検査します。')
    raise SystemExit(0)

from pathlib import Path
import re
files=list(Path('dev-env/docs/MD').rglob('*.md'))+list(Path('.').glob('README.md'))+[Path('dev-env/README.md')]+list(Path('samples').rglob('*.md'))+list(Path('sdk').rglob('*.md'))+list(Path('dev-env/containers').rglob('*.md'))
for p in files:
 for x in re.findall(r'\]\(([^)]+)\)',p.read_text()):
  x=x.split('#')[0]
  if not x or ':' in x or x.startswith('/'):continue
  if not (p.parent/x).exists():print(p.name,x)
