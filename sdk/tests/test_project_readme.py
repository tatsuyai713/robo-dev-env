"""再生成時の README.md の保護を、両機種の CLI で確認する。"""
import unittest

if __package__:
    from . import test_app_cli
else:
    import test_app_cli


class ProjectReadme(unittest.TestCase):
    setUp = test_app_cli.AppCommands.setUp
    cli = test_app_cli.AppCommands.cli

    def test_repeat_new(self):
        for tool, robot in [('s1', 's1'), ('duck', 'microduck')]:
            with self.subTest(tool=tool):
                args = (tool, 'project', 'new', 'pilot', '--training', '--example', 'goal')
                self.cli(*args)
                path = self.root/'workspace'/robot/'training/pilot/README.md'
                template = path.read_bytes()
                path.write_text('自分の実験記録')
                self.cli(*args)
                self.assertEqual(path.read_text(), '自分の実験記録')
                path.unlink()
                outside = self.root/f'{tool}-notes'
                path.symlink_to(outside)
                self.cli(*args)
                self.assertFalse(outside.exists())
                self.assertTrue(path.is_symlink())
                path.unlink()
                self.cli(*args)
                self.assertEqual(path.read_bytes(), template)
