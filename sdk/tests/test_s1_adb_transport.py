"""Exercise the actual workspace dispatcher without Docker or a USB device."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

WORKSPACE = Path(__file__).resolve().parents[2]/'dev-env/scripts/workspace'


class Transport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(os.environ, MOCK=str(self.root), PATH=str(self.root)+':'+os.environ['PATH'],
                        HOME=str(self.root), ROBOT_DESKTOP_ENCODER='software')
        for name, script in [('docker', """
[[ $1 == compose ]] || exit 1
while [[ $# -gt 0 && $1 != s1-adb ]]; do shift; done
shift
exec "$@"
"""), ('adb', r"""
[[ $1 == -s && $2 == ABC ]] || exit 2
shift 2
echo "$1" >> "$MOCK/log"
op=$1; shift
case $op in
  shell)
    (( $# )) || exit 0
    cmd="$*"
    (( ${#cmd} <= 768 )) || exit 3
    # The S1 has no /data/local/tmp, and its shell closes fd 3 on exec.
    [[ $cmd != *'/data/local/tmp/'* && $cmd != *'/proc/self/fd/3'* ]] || exit 4
    exec sh -c "${cmd//\/data/$MOCK}" ;;
  push) cp "$1" "${2/\/data/$MOCK}" ;;
  pull) cp "${1/\/data/$MOCK}" "$2"
        if [[ -n ${CORRUPT:-} ]]; then echo broken >> "$2"; fi ;;
  devices) echo devices ;;
esac
""")]:
            tool = self.root/name
            tool.write_text('#!/bin/bash\nset -eu\n'+script)
            tool.chmod(0o700)

    def invoke(self, *args, timeout=False):
        prefix = ['timeout','5'] if timeout else []
        return subprocess.run([WORKSPACE,'exec','-T','s1-adb',*prefix,'adb','-s','ABC',*args],
                              env=self.env, input='stdin\n', text=True, capture_output=True, timeout=10)

    def test_short_interactive_and_non_shell(self):
        for args in [('shell','echo','ok'), ('shell',), ('devices',)]:
            self.assertEqual(self.invoke(*args).returncode, 0)
        self.assertEqual((self.root/'log').read_text().splitlines(), ['shell','shell','devices'])

    def test_utf8_multiline_and_timeout(self):
        for comment in ('あ'*300, 'a'*16000):
            result = self.invoke('shell', '#'+comment+'\nread value\nprintf "%s" "$value"', timeout=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, 'stdin')
        self.assertEqual((self.root/'log').read_text().count('push'), 2)
        self.assertFalse(list(self.root.glob('s1-command-*')))

    def test_corrupt_upload_does_not_execute(self):
        self.env['CORRUPT']='1'
        result = self.invoke('shell', '#'+('a'*2000)+'\necho SHOULD_NOT_RUN')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('SHOULD_NOT_RUN', result.stdout)
        self.assertFalse(list(self.root.glob('s1-command-*')))
