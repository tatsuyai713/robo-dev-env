"""Check documentation without executing any of its command examples."""
import re
import subprocess
import sys
from pathlib import Path

files = [Path(name) for name in ('README.md', 'ci/README.md', 'dev-env/README.md', 'dev-env/VSCode-WSL.md')]
for folder in ('docs/MD', 'samples', 'sdk', 'dev-env/containers'):
    files.extend(sorted(Path(folder).rglob('*.md')))

BLOCK = re.compile(r'^[ \t]*```(?:bash|sh|shell) *\n([\s\S]*?)^[ \t]*```', re.M)
OLD_CLI = re.compile(
    r'(?<![\w./])(?:\.\.?/|/)?sdk/(?:s1|duck|microduck)(?=\s|`|$)'
    r'|\bs1 (?:app-(?:new|build|deploy|run)|wifi-deploy|launch)(?=\s|`|$)'
    r'|(?i:zenoh[-_ ]?pico)|(?:従来|旧)の単体配布|\bapp-(?:new|build|deploy|run)\b|'
    r'\b(?:s1|duck) (?:training (?:new|list|info)|project new (?:training|inference|app) [\w$"]'
    r'|shuttle (?:train|sim)|(?:myapp|mycontroller|mytraining) (?:train|build|deploy|run|export))'
    r'|\b(?:s1|microduck)-projects/[\w$-]+/(?:training\.json|train\.py)'
)


def check():
    errors = []
    blocks = 0
    for path in files:
        text = path.read_text()
        # Code is not Markdown: a C++ lambda such as [this](const auto&) is not a link.
        prose = re.sub(r'```[\s\S]*?```|`[^`\n]*`', '', text)
        for match in re.finditer(r'\]\(([^)]+)\)', prose):
            target = match[1].split('#')[0]
            if target and ':' not in target and not target.startswith('/') and not (path.parent/target).exists():
                errors.append(f'{path}: missing link {target}')
        for match in OLD_CLI.finditer(text):
            errors.append(f'{path}: obsolete command or path: {match[0]}')
        for match in BLOCK.finditer(text):
            blocks += 1
            result = subprocess.run(['bash', '-n'], input=match[1], capture_output=True, text=True)
            if result.returncode:
                line = text.count('\n', 0, match.start()) + 1
                errors.append(f'{path}:{line}: {result.stderr.strip()}')
    if errors:
        raise SystemExit('\n'.join(errors))
    print(f'{len(files)} Markdown files, {blocks} shell examples checked')


if __name__ == '__main__':
    if sys.argv[1:2] in (['--help'], ['-h']):
        print('リポジトリ直下で python3 dev-env/scripts/pdf/check.py を実行すると、リンク、旧コマンド、シェル例の構文を検査します。')
    else:
        check()
