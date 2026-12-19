"""sdk/cmake/MessagePackages.cmake: message packages a project #includes are linked without io.yaml.

A header of a package that no selected signal uses (sensor_msgs/msg/imu.hpp next to pose + cmd_vel) used to
compile and then fail to link ("undefined reference to ... get_type_props<sensor_msgs::msg::Imu>()"). The
module scans the project's sources at configure time and links those packages to its executables
(subdirectories included); an unknown package gets a Japanese warning that names it and the file, and the
configure goes on. Comments, #if 0 blocks, build trees and the project's own headers are not counted.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SDK = Path(__file__).resolve().parents[1]
MODULE = SDK/'cmake/MessagePackages.cmake'


@unittest.skipUnless(shutil.which('cmake') and shutil.which('cc'), 'cmake and a C compiler are needed')
class MessagePackagesTest(unittest.TestCase):
    def configure(self, sources, cmake='', prebuilt_fixedsized=False):
        """Configure a project with a fake LWRCL (one lib directory). Returns (status, output, link libraries).

        cmake: more lines of the project's CMakeLists.txt (before the end). The link libraries of every
        executable are kept in self.linked {target: [...]}, the sources of s1_app in self.sources."""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        self.root = root
        libs = root/'sdk/lib'
        (root/'sdk/include/std_msgs').mkdir(parents=True)
        libs.mkdir(parents=True)
        for package in ('std_msgs', 'sensor_msgs', 'std_srvs', 'diagnostic_msgs', 'fixedsized_msgs'):
            (libs/f'lib{package}.so').write_bytes(b'')
        if prebuilt_fixedsized:
            header = root/'sdk/include/fixedsized_msgs/msg/fixed_image360p_yuy2.hpp'
            header.parent.mkdir(parents=True)
            header.write_text('#pragma once\n')
        project = root/'project'
        project.mkdir()
        for name, text in sources.items():
            (project/name).parent.mkdir(parents=True, exist_ok=True)
            (project/name).write_text(text)
        (project/'main.c').write_text('int main(void) { return 0; }\n')
        (project/'CMakeLists.txt').write_text(f'''
cmake_minimum_required(VERSION 3.22)
project(t LANGUAGES C)
add_library(RobotSDK::lwrcl INTERFACE IMPORTED GLOBAL)
target_link_directories(RobotSDK::lwrcl INTERFACE "{libs}")
target_include_directories(RobotSDK::lwrcl INTERFACE "{root}/sdk/include")
include("{MODULE}")
add_executable(s1_app main.c)
target_link_libraries(s1_app PRIVATE RobotSDK::lwrcl geometry_msgs)
{cmake}
function(show directory)
  get_property(targets DIRECTORY "${{directory}}" PROPERTY BUILDSYSTEM_TARGETS)
  foreach(target IN LISTS targets)
    get_target_property(libraries ${{target}} LINK_LIBRARIES)
    message(STATUS "LINKED ${{target}}=${{libraries}}")
  endforeach()
  get_property(children DIRECTORY "${{directory}}" PROPERTY SUBDIRECTORIES)
  foreach(child IN LISTS children)
    show("${{child}}")
  endforeach()
endfunction()
function(show_all)
  show("${{CMAKE_CURRENT_SOURCE_DIR}}")
  get_target_property(sources s1_app SOURCES)
  message(STATUS "SOURCES=${{sources}}")
endfunction()
cmake_language(DEFER CALL show_all)
''')
        result = subprocess.run(['cmake', '-S', project, '-B', root/'build', '-DROBOT_TARGET=sil'],
                                capture_output=True, text=True)
        output = result.stdout + result.stderr
        self.linked = {}
        for line in output.splitlines():
            if line.startswith('-- LINKED '):
                target, libraries = line[len('-- LINKED '):].split('=', 1)
                self.linked[target] = libraries.split(';')
        self.sources = next((line.split('SOURCES=', 1)[1] for line in output.splitlines() if 'SOURCES=' in line), '')
        return result.returncode, output, self.linked.get('s1_app', [])

    def report(self):
        return (self.root/'build/robot-unknown-message-packages.txt').read_text()

    def test_included_packages_are_linked(self):
        status, output, linked = self.configure({
            'app.hpp': '#pragma once\n#include "node.hpp"\n// USER CODE BEGIN includes\n'
                       '#include <sensor_msgs/msg/imu.hpp>\n#include <std_srvs/srv/trigger.hpp>\n',
            'plan/drive.hpp': '  #  include "diagnostic_msgs/msg/diagnostic_array.hpp"\n',
            'notes.txt': '#include <stereo_msgs/msg/disparity_image.hpp>\n',  # not a source
            'build/old.hpp': '#include <shape_msgs/msg/mesh.hpp>\n',  # a build tree is skipped
        })
        self.assertEqual(status, 0, output)
        self.assertEqual(linked[:2], ['RobotSDK::lwrcl', 'geometry_msgs'])
        self.assertEqual(sorted(linked[2:]), ['diagnostic_msgs', 'sensor_msgs', 'std_srvs'])

    def test_header_only_package_is_not_linked(self):
        status, output, linked = self.configure({'app.hpp': '#include <std_msgs/msg/string.hpp>\n'
                                                            '#include <robomaster_msgs/msg/gimbal_command.hpp>\n'})
        self.assertEqual(status, 0, output)
        self.assertNotIn('robomaster_msgs', linked)  # SDK headers only (sdk/robot/robomaster_msgs)
        self.assertIn('std_msgs', linked)

    def test_unknown_package_is_a_japanese_warning(self):
        status, output, linked = self.configure({'node/app.hpp': '#include <foo_msgs/msg/bar.hpp>\n'
                                                                 '#include <sensor_msgs/msg/imu.hpp>\n'})
        self.assertEqual(status, 0, output)  # the configure goes on; the compiler reports the header
        self.assertIn('警告: メッセージパッケージ foo_msgs は、SIM 用（PC）のビルドで使える SDK にありません', output)
        self.assertIn('node/app.hpp の #include <foo_msgs/msg/bar.hpp>', output)
        self.assertIn('使えるメッセージパッケージ: diagnostic_msgs fixedsized_msgs sensor_msgs std_msgs std_srvs', output)
        self.assertIn('set(ROBOT_MESSAGE_SCAN OFF)', output)  # how to turn the scan off
        self.assertIn('sensor_msgs', linked)
        self.assertEqual(self.report(), 'foo_msgs node/app.hpp\n')  # read by tools/cmake-build on a failure

    def test_optional_include_is_not_warned(self):
        status, output, _ = self.configure({'app.hpp': '#if __has_include(<foo_msgs/msg/bar.hpp>)\n'
                                                       '#  include <foo_msgs/msg/bar.hpp>\n#endif\n'})
        self.assertEqual(status, 0, output)
        self.assertNotIn('foo_msgs', output)
        self.assertEqual(self.report(), '')

    def test_project_headers_are_local(self):
        status, output, linked = self.configure({
            'local/msg/types.hpp': '#pragma once\n',
            'node/app.hpp': '#include "local/msg/types.hpp"\n#include "peer/msg/a.hpp"\n#include <mine_msgs/msg/x.hpp>\n',
            'node/peer/msg/a.hpp': '#pragma once\n',     # next to the including file
            'inc/mine_msgs/msg/x.hpp': '#pragma once\n',  # in a target's include directory
        }, cmake='target_include_directories(s1_app PRIVATE inc)')
        self.assertEqual(status, 0, output)
        self.assertNotIn('メッセージパッケージ', output)
        for package in ('local', 'peer', 'mine_msgs'):
            self.assertNotIn(package, linked)

    def test_comments_and_if0_are_not_scanned(self):
        status, output, linked = self.configure({'app.hpp': (
            '// #include <foo_msgs/msg/a.hpp>\n'
            '/* old:\n#include <bar_msgs/msg/b.hpp>\n*/ #include <std_srvs/srv/trigger.hpp>\n'
            '#if 0\n#include <baz_msgs/msg/c.hpp>\n#ifdef X\n#endif\n#else\n#include <sensor_msgs/msg/imu.hpp>\n#endif\n'
            '#include <diagnostic_msgs/msg/diagnostic_array.hpp> // see <qux_msgs/msg/d.hpp> /* not a block\n'
            '#include <std_msgs/msg/string.hpp>\n'
            '//* a line comment too\n#include <std_msgs/msg/bool.hpp>\n'
            '#if 0 // off\n#include <old_msgs/msg/e.hpp>\n#endif\n')})
        self.assertEqual(status, 0, output)
        self.assertNotIn('メッセージパッケージ', output)
        self.assertEqual(sorted(linked[2:]), ['diagnostic_msgs', 'sensor_msgs', 'std_msgs', 'std_srvs'])

    def test_only_build_trees_are_skipped(self):
        status, output, linked = self.configure({
            'plan/build_path.hpp': '#include <sensor_msgs/msg/imu.hpp>\n',
            'build-notes/x.hpp': '#include <std_srvs/srv/trigger.hpp>\n',
            'build/old.hpp': '#include <foo_msgs/msg/a.hpp>\n',
            'cmake-build-debug/CMakeCache.txt': '',
            'cmake-build-debug/gen/x.hpp': '#include <bar_msgs/msg/a.hpp>\n',
            '.cache/x.hpp': '#include <baz_msgs/msg/a.hpp>\n',
        })
        self.assertEqual(status, 0, output)
        self.assertNotIn('メッセージパッケージ', output)
        self.assertEqual(sorted(linked[2:]), ['sensor_msgs', 'std_srvs'])

    def test_build_tree_inside_the_project(self):
        # The test project's build tree is outside it; configure once more into project/out (no cache yet).
        self.configure({'app.hpp': '#include <std_msgs/msg/string.hpp>\n'})
        project = self.root/'project'
        (project/'out').mkdir()
        (project/'out/gen.hpp').write_text('#include <foo_msgs/msg/a.hpp>\n')
        result = subprocess.run(['cmake', '-S', project, '-B', project/'out', '-DROBOT_TARGET=sil'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('foo_msgs', result.stdout + result.stderr)

    def test_brackets_and_semicolons(self):
        status, output, linked = self.configure({
            'odd[1.hpp': '#include <sensor_msgs/msg/imu.hpp> // [\n#include <std_srvs/srv/trigger.hpp>\n',
            'zz.hpp': '#include <std_msgs/msg/string.hpp> /* a;b [ */\n',
            'a;b.hpp': '#include <diagnostic_msgs/msg/diagnostic_array.hpp>\n',
            'c;d/e[f.hpp': '#include <foo_msgs/msg/g.hpp>\n',
        })
        self.assertEqual(status, 0, output)
        self.assertEqual(sorted(linked[2:]), ['diagnostic_msgs', 'sensor_msgs', 'std_msgs', 'std_srvs'])
        self.assertIn('c;d/e[f.hpp の #include <foo_msgs/msg/g.hpp>', output)

    def test_executables_in_subdirectories(self):
        status, output, _ = self.configure({'tool/CMakeLists.txt': 'add_executable(tool_app ../main.c)\n'
                                                                   'target_link_libraries(tool_app PRIVATE RobotSDK::lwrcl)\n',
                                            'tool/tool.hpp': '#include <sensor_msgs/msg/imu.hpp>\n'},
                                           cmake='add_subdirectory(tool)')
        self.assertEqual(status, 0, output)
        # A link from another directory carries CMake's own ::@ scope markers around the name.
        self.assertEqual([name for name in self.linked['tool_app'] if not name.startswith('::@')],
                         ['RobotSDK::lwrcl', 'sensor_msgs'])
        self.assertIn('sensor_msgs', self.linked['s1_app'])

    def test_opt_out(self):
        status, output, linked = self.configure({'app.hpp': '#include <sensor_msgs/msg/imu.hpp>\n'
                                                            '#include <foo_msgs/msg/a.hpp>\n'},
                                                cmake='set(ROBOT_MESSAGE_SCAN OFF)')
        self.assertEqual(status, 0, output)
        self.assertEqual(linked, ['RobotSDK::lwrcl', 'geometry_msgs'])
        self.assertNotIn('foo_msgs', output)

    def test_fixedsized_source_only_without_the_prebuilt_type(self):
        app = {'app.hpp': '#include <fixedsized_msgs/msg/fixed_image360p_yuy2.hpp>\n'}
        status, output, linked = self.configure(app)
        self.assertEqual(status, 0, output)
        self.assertIn('fixedsized_msgs', linked)
        self.assertIn('FixedImage360pYuy2.cpp', self.sources)  # the prebuilt library lacks the type
        status, output, linked = self.configure(app, prebuilt_fixedsized=True)
        self.assertEqual(status, 0, output)
        self.assertIn('fixedsized_msgs', linked)
        self.assertNotIn('FixedImage360pYuy2.cpp', self.sources)  # libfixedsized_msgs has it: no second definition
        status, output, _ = self.configure({}, cmake='set(ROBOT_SIGNAL_LIBS fixedsized_msgs)', prebuilt_fixedsized=True)
        self.assertNotIn('FixedImage360pYuy2.cpp', self.sources)
        status, output, _ = self.configure({}, cmake='set(ROBOT_SIGNAL_LIBS fixedsized_msgs)')
        self.assertIn('FixedImage360pYuy2.cpp', self.sources)

    def test_robot_sdk_config_loads_the_module(self):
        self.assertIn('include("${CMAKE_CURRENT_LIST_DIR}/MessagePackages.cmake")',
                      (SDK/'cmake/RobotSDKConfig.cmake').read_text())


if __name__ == '__main__':
    unittest.main()
