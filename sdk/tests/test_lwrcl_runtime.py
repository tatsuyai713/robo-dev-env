"""sdk/tools/lwrcl-runtime: LWRCL's feature profile for builds that compile LWRCL without its own CMake.

The vendored LWRCL's headers read LWRCL_HAS_* with #if, so a build that compiles them without the generated
lwrcl_profile.hpp quietly gets a smaller API than the library. The tool must write the "all" profile (every
feature 1, no template syntax left) and the extra runtime sources, and must keep working for an LWRCL that
has no profiles.
"""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

SDK = Path(__file__).resolve().parents[1]
TOOL = SDK/'tools/lwrcl-runtime'
LWRCL = SDK.parent/'dev-env/vendor/lwrcl/lwrcl'


class LwrclRuntimeTest(unittest.TestCase):
    def run_tool(self, source, out):
        return subprocess.run(['bash', TOOL, source, out], capture_output=True, text=True, check=True).stdout.split()

    @unittest.skipUnless((LWRCL/'common/lwrcl_profile.hpp.in').exists(), 'the vendored LWRCL has no profiles')
    def test_vendored_profile_is_all(self):
        with tempfile.TemporaryDirectory() as out:
            flags = self.run_tool(LWRCL, out)
            self.assertEqual(flags, [f'-I{Path(out).resolve()}', f'-I{LWRCL.resolve()}/common/src'])
            header = (Path(out)/'lwrcl_profile.hpp').read_text()
            self.assertIn('#define LWRCL_PROFILE_NAME "all"', header)
            self.assertNotRegex(header, r'@|cmakedefine')
            template = (LWRCL/'common/lwrcl_profile.hpp.in').read_text()
            for macro in re.findall(r'#cmakedefine01 (\w+)', template):
                self.assertIn(f'#define {macro} 1', header)
            extra = (Path(out)/'lwrcl_extra.cpp').read_text()
            for source in ('parameter_yaml.cpp', 'clock_override.cpp', 'graph_discovery.cpp'):
                self.assertIn(f'{LWRCL.resolve()}/common/src/{source}', extra)
                self.assertTrue((LWRCL/'common/src'/source).exists())

    def test_lwrcl_without_profiles(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as out:
            (Path(source)/'common').mkdir()
            self.assertEqual(self.run_tool(source, out), [f'-I{Path(out).resolve()}'])
            self.assertEqual((Path(out)/'lwrcl_extra.cpp').read_text(), '')
            self.assertFalse((Path(out)/'lwrcl_profile.hpp').exists())

    def test_unknown_template_syntax_is_refused(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as out:
            (Path(source)/'common').mkdir()
            (Path(source)/'common/lwrcl_profile.hpp.in').write_text('#cmakedefine LWRCL_HAS_NEW_THING\n')
            result = subprocess.run(['bash', TOOL, source, out], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('lwrcl_profile.hpp.in', result.stderr)


if __name__ == '__main__':
    unittest.main()
