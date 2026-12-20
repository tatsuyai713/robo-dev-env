"""CLI discovery for custom S1 scenes and Duck joint replay."""
from pathlib import Path
import subprocess
import tempfile
import unittest

SDK = Path(__file__).resolve().parents[1]


class SceneCompletion(unittest.TestCase):
    def complete(self, *words):
        script = """
        source "$1"
        shift
        duck() {
            case "$*" in
                'project list --complete joints') echo trained ;;
                'project list --complete io-app') echo app ;;
            esac
        }
        COMP_WORDS=("$@")
        COMP_CWORD=$(($# - 1))
        _robot_sdk_complete
        printf '%s\\n' "${COMPREPLY[@]}"
        """
        with tempfile.TemporaryDirectory() as cwd:
            (Path(cwd) / 'my scene.json').touch()
            return subprocess.check_output(
                ['bash', '-c', script, 'bash', SDK / 'tools/robot-completion.bash', *words],
                cwd=cwd, text=True).splitlines()

    def test_world_file(self):
        for command in [('s1', 'sim', 'app'), ('s1', 'teleop', '--sim')]:
            with self.subTest(command=command):
                self.assertEqual(self.complete(*command, '--world-file', 'my'), ['my scene.json'])
                options = self.complete(*command, '--world-file', 'my scene.json', '--')
                self.assertIn('--live', options)
                self.assertFalse(any(option.startswith(('--ball', '--world')) for option in options))
                self.assertNotIn('--world-file', self.complete(*command, '--world', 'ball', '--'))
        help_text = subprocess.check_output([SDK / 's1', '--help'], text=True)
        self.assertIn('s1 teleop --sim --world-file', help_text)

    def test_capture_camera(self):
        self.assertIn('--capture-camera', self.complete('duck', 'sim', 'trained', '--cap'))
        self.assertNotIn('--capture-camera', self.complete('duck', 'sim', 'app', '--cap'))
        help_text = subprocess.check_output([SDK / 'duck', 'sim', '--help'], text=True)
        self.assertIn('--capture-camera', help_text)
        self.assertIn('camera.npz', help_text)
