"""学習結果の一覧を表示します。HTML の出力には外部通信もサーバーも不要です。"""
import argparse
import hashlib
import html
import json
from pathlib import Path
import re
import sys

SDK = Path(__file__).resolve().parents[1]
WORK = (Path('/robo-dev-env') if SDK == Path('/sdk') else SDK.parent)/'workspace'


def collect(root):
    for path in sorted(root.glob('*/manifest.json')):
        name = path.parent.name
        if not re.fullmatch('[a-z][a-z0-9_-]{0,48}', name):
            continue
        try:
            m = json.loads(path.read_text())
            if not isinstance(m, dict) or 'files' not in m:
                continue
            files = m['files']
            if not isinstance(files, dict) or 'model.onnx' not in files:
                continue
            digest = hashlib.sha256((path.parent/'model.onnx').read_bytes()).hexdigest()
            if digest != files['model.onnx']:
                raise ValueError('ONNX SHA-256 mismatch')
            stats = m.get('evaluation') or {}
            if not isinstance(stats, dict):
                stats = {}
            score = (f"{stats['successes']}/{stats['episodes']}" if 'successes' in stats and 'episodes' in stats else '-')
            yield dict(name=name, algorithm=m.get('learner_type', m.get('algorithm', '-')),
                       engine=m.get('engine'), device=m.get('device'), seed=m.get('seed'),
                       parallel=m.get('parallel'), iterations=m.get('iterations'), parameters=m.get('parameters'),
                       seconds=m.get('train_seconds'), scenario=stats.get('scenario'), success=score,
                       falls=stats.get('falls'), sha256=digest)
        except (OSError, ValueError) as error:
            print(f'{name}: {error}', file=sys.stderr)


def main(robot, argv):
    p = argparse.ArgumentParser(prog=robot+' experiments', description=__doc__)
    # planar is S1's planar simulator, surrogate Microduck's approximate model.
    engines = ('isaac', 'mujoco', 'planar') if robot == 's1' else ('isaac', 'mujoco', 'surrogate')
    p.add_argument('--engine', choices=engines, help='この学習エンジンの結果だけを表示')
    p.add_argument('--algorithm')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--json', action='store_true')
    mode.add_argument('--html', type=Path, help='新規 HTML ファイルの出力先')
    args = p.parse_args(argv)
    root = WORK/('microduck' if robot == 'duck' else 's1')/'results/training'
    rows = [r for r in collect(root) if (not args.engine or r['engine'] == args.engine)
            and (not args.algorithm or r['algorithm'] == args.algorithm)]
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return
    if not rows:
        print('一致する学習結果がありません')
        return
    lines = [list(rows[0])] + [[str(v) if v is not None else '-' for v in r.values()] for r in rows]
    if not args.html:
        for line in lines:
            print(*line[:-1], line[-1][:12], sep='\t')
        return
    with args.html.open('x') as out:
        print(f'''<!doctype html><html lang="ja"><meta charset="utf-8"><title>{robot} experiments</title>
<style>body{{font:15px system-ui;margin:3em;color:#173245}}td,th{{padding:.5em;text-align:left}}
th{{background:#174c61;color:white;position:sticky;top:0}}tr:nth-child(even){{background:#edf6fa}}</style>
<h1>{robot} 学習記録</h1><p>学習後の評価値です。シナリオ、試行数、シード、物理環境を確認して比較してください。</p>
<label>絞り込み <input type="search" id="query"></label><table>''', file=out)
        for i, line in enumerate(lines):
            tag = 'td' if i else 'th'
            print('<tr>'+''.join(f'<{tag}>{html.escape(cell)}</{tag}>' for cell in line)+'</tr>', file=out)
        print('''</table><script>
const input=document.querySelector('#query');
input.oninput=()=>document.querySelectorAll('tr:not(:first-child)').forEach(row=>{
row.hidden=!row.innerText.toLowerCase().includes(input.value.toLowerCase());
});
</script></html>''', file=out)
    print(args.html)


if __name__ == '__main__':
    try:
        main(sys.argv[1], sys.argv[2:])
    except OSError as exc:
        sys.exit(str(exc))
