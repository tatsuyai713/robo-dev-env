"""tools/lichtblick-window: one Lichtblick window per stream, found by its title (no X display needed)."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

TREE = '''
     0x3a00002 "google-chrome": ("google-chrome" "Google-chrome")  200x200+0+0  +0+0
           0x380002c "wss://gateway:8080/s1-live \u2013 Lichtblick": ("gateway" "Google-chrome")  2880x1728+0+0  +0+28
           0x380002a "wss://gateway:8080/live \u2013 Lichtblick": ("gateway" "Google-chrome")  2880x1728+0+0  +0+28
           0x3800002 "wss://gateway:8080/live - Lichtblick": ("gateway" "Google-chrome")  2880x1728+0+0  +0+28
'''
URL = 'https://gateway:8080/?robot=microduck&ds.url=wss%3A%2F%2Fgateway%3A8080%2Flive'


class Window(unittest.TestCase):
    def setUp(self):
        self.tool = runpy.run_path(str(Path(__file__).resolve().parents[1]/'tools/lichtblick-window'))

    def test_windows_by_path(self):
        with patch('subprocess.check_output', return_value=TREE):
            self.assertEqual(self.tool['windows']('/live'), [0x380002a, 0x3800002])
            self.assertEqual(self.tool['windows']('/s1-live'), [0x380002c])

    def test_show_reuses_an_open_window(self):
        main = self.tool['main']
        g = main.__globals__
        with patch.dict(g, {'windows': lambda path: [0x380002a, 0x3800002], 'retire': self.fail,
                            'open': lambda *a, **k: open('/dev/null', 'a'), 'missing': lambda names: []}), \
                patch('subprocess.run') as run, patch('subprocess.Popen') as popen:
            run.return_value.returncode = 0
            main(['/live', URL])
        run.assert_called_once()
        self.assertEqual(run.call_args[0][0], ['xdotool', 'windowactivate', str(0x380002a)])
        popen.assert_not_called()  # no second window

    def fails(self, argv, **names):
        """Run main with patched globals; return the Japanese message it exits with."""
        main = self.tool['main']
        values = {'open': lambda *a, **k: open('/dev/null', 'a'), 'missing': lambda names: [],
                  'retire': lambda ids: None, 'gone': lambda path, timeout=2.: True}
        values.update(names)
        with patch.dict(main.__globals__, values), self.assertRaises(SystemExit) as raised:
            main(argv)
        return str(raised.exception.code)

    def test_session_reports_an_old_window_that_stays(self):
        with patch('subprocess.Popen') as popen:
            message = self.fails(['/live', URL, '--session'], windows=lambda path: [0x380002a],
                                 gone=lambda path, timeout=2.: False)
        popen.assert_not_called()
        self.assertIn('前の Lichtblick のウィンドウ（wss://gateway:8080/live）が 2 秒たっても閉じない', message)

    def test_missing_tools_are_named(self):
        message = self.fails(['/live', URL], windows=self.fail,
                             missing=lambda names: [f'{n}（パッケージ x）' for n in names if n in ('xdotool', 'xwininfo')])
        self.assertIn('ツールがありません: xwininfo（パッケージ x）、xdotool（パッケージ x）', message)

    def test_missing_checks_commands_and_libraries(self):
        missing = self.tool['missing']
        with patch('shutil.which', return_value=None), patch('ctypes.CDLL', side_effect=OSError):
            self.assertEqual(missing(['xdotool', 'libX11.so.6']),
                             ['xdotool（パッケージ xdotool）', 'libX11.so.6（パッケージ libx11-6）'])
        with patch('shutil.which', return_value='/usr/bin/xdotool'):
            self.assertEqual(missing(['xdotool']), [])

    def test_activation_failure_is_reported(self):
        with patch('subprocess.run') as run:
            run.return_value.returncode = 1
            message = self.fails(['/live', URL], windows=lambda path: [0x380002a])
        self.assertIn('前に出せませんでした', message)

    def test_no_display_is_reported(self):
        import subprocess
        with patch('subprocess.check_output', side_effect=subprocess.CalledProcessError(1, 'xwininfo')):
            message = self.fails(['/live', '--close'])
        self.assertIn('ウィンドウ一覧を取れませんでした', message)

    def test_new_window_that_never_appears(self):
        with patch('subprocess.Popen'), patch('time.sleep'):
            message = self.fails(['/live', URL], windows=lambda path: [])
        self.assertIn('10 秒たっても開きません', message)

    def test_refuses_other_urls(self):
        with self.assertRaises(SystemExit):
            self.tool['main'](['/live', 'https://example.com/'])


if __name__ == '__main__':
    unittest.main()
