"""学習を起動せず、sim.sh の引数と次の手順を確認する。"""
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


class SimCommandTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.root = self.cwd / "repo"
        self.script = self.root / "sdk/training/ball-follow/sim.sh"
        self.script.parent.mkdir(parents=True)
        self.result = self.root / "workspace/s1/results/ball-follow/check"
        for name in ("sim.sh", "backgrounds.py"):
            shutil.copy(Path(__file__).with_name(name), self.script.parent)
        # 計算部分だけを置き換え、実際に渡された引数を記録します。
        self.script.with_name("visual.py").write_text("""
import json, sys
from pathlib import Path
(Path(sys.argv[2]) / 'vision.json').write_text(json.dumps(sys.argv[3:]))
""")

    def invoke(self, *args):
        return subprocess.run(["bash", self.script, "train-vision", "check",
                               "--engine", "mujoco", *args], cwd=self.cwd,
                              capture_output=True, text=True)

    def test_relative_world_and_plan_options(self):
        file = self.cwd / "my gym.json"
        shutil.copy(Path(__file__).parent / "worlds/gym.json", file)
        options = ["--parallel", "8", "--iterations", "16", "--seed", "77"]
        result = self.invoke(*options, "--world-file", file.name)
        self.assertEqual(result.returncode, 0, result.stderr)
        args = json.loads((self.result / "vision.json").read_text())
        self.assertEqual(json.loads(args[args.index("--world") + 1])["name"], "gym")
        command = shlex.split(result.stdout.splitlines()[-1])
        self.assertEqual(command[command.index("train-plan"):],
                         ["train-plan", "check", "--engine", "mujoco",
                          *options, "--world-file", str(file)])

    def test_invalid_options_leave_name_available(self):
        for flag, value in [("--parallel", "0"), ("--parallel", "257"),
                            ("--iterations", "0"), ("--iterations", "10001")]:
            with self.subTest(flag=flag, value=value):
                self.assertEqual(self.invoke(flag, value).returncode, 2)
                self.assertFalse(self.result.exists())


if __name__ == "__main__":
    unittest.main()
