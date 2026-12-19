"""The SDK's C++ and CMake use the rclcpp API only (owner's rule: LWRCL is the library that provides rclcpp
here and stays out of sight). Every C++ source and CMake file under sdk/ (and the CI programs in ci/native)
is checked for LWRCL names, LWRCL-only headers, LWRCL macros or backend switches, and methods rclcpp does not
have; the C++ that s1/duck project generate writes is checked too. A short allowlist names the internal files
that are allowed to, each with the reason."""
import re
import sys
import unittest
from pathlib import Path

SDK = Path(__file__).resolve().parents[1]
ROOT = SDK.parent

CPP = ('.cpp', '.hpp', '.h', '.cc', '.hh', '.inl', '.ipp')

# path relative to the repository root -> why it may use LWRCL directly. Keep it minimal.
ALLOWED = {
    # Build configuration of the library that provides rclcpp (targets, prebuilt images, compile definitions).
    'sdk/cmake/Lwrcl.cmake': 'defines the RobotSDK::rclcpp target from LWRCL',
    'sdk/cmake/RobotSDKConfig.cmake': 'defines the RobotSDK::rclcpp target for the S1 prebuilt image',
    'sdk/cmake/MessagePackages.cmake': 'reads the include/link folders of the LWRCL target',
    'sdk/cmake/compat/rmw/rmw.h': 'rmw_get_implementation_identifier() for older prebuilt LWRCL images; '
                                  'chooses the name by LWRCL backend macro, like the LWRCL copy it mirrors',
    # Type support: the role of rosidl-generated code for hand-written messages (layout, CDR, type name/hash).
    'sdk/robot/s1/onboard/battery.hpp': 'type support: Jazzy BatteryState layout the bundled IDL lacks',
    'sdk/robot/s1/onboard/compressed_video.hpp': 'type support: foxglove CompressedVideo (no generated type on S1)',
    'sdk/robot/s1/onboard/telemetry_cdr.hpp': 'type support: fast CDR encoders for S1 telemetry',
    'sdk/robot/robomaster_msgs/msg/gimbal_command.hpp': 'type support: hand-written robomaster_msgs message',
    'sdk/robot/microduck/bridge/battery_type_support.hpp': 'type support: Jazzy BatteryState (type hash differs '
                                                           'from the generated one)',
    'sdk/robot/s1/ros2/s1_ros2/onboard/main.cpp': 'SIM under real rclcpp reuses the S1 type-support encoders '
                                                  '(forward-declares their LWRCL templates)',
    'sdk/robot/s1/ros2/s1_ros2/test/telemetry_cdr.cpp': 'tests the type-support encoders against LWRCL CDR',
    'sdk/robot/s1/ros2/s1_ros2/test/fixedsized_hash.cpp': 'prints the type name/hash LWRCL derives (type support)',
    # Facts about the middleware rclcpp has no API for (the relay itself is plain rclcpp; its Native IPC
    # graph is a second rclcpp::Context): the Native IPC directory for its lock files and whether a Zenoh
    # sample arrived through shared memory.
    'sdk/robot/relay/middleware.hpp': 'reads the Native IPC directory (lock files) and a sample\'s delivery path',
    # Launcher configuration: environment variables that configure the middleware (as for any rmw).
    'sdk/robot/relay/ipc_group.cpp': 'sets LWRCL_IPC_DIR (middleware configuration) for an IPC group',
    'sdk/robot/relay/supervise.cpp': 'sets LWRCL_IPC_DIR (middleware configuration) for a supervised app',
    # Tests of transport properties rclcpp has no API for.
    'sdk/tests/raw_vision/peer.cpp': 'asserts that FixedImage frames arrive over Native shared memory',
}

# LWRCL headers that are not rclcpp's (rclcpp/..., message headers and rmw/rmw.h are fine).
LWRCL_HEADER = re.compile(r'#\s*include\s*[<"](lwrcl\.hpp|lwrcl/|transport/|core/|zenoh_header\.hpp|'
                          r'zenoh_type_hash\.hpp|callback_helpers\.hpp|clock_time_duration\.hpp)')
# Names and methods of LWRCL that rclcpp does not have.
NOT_RCLCPP = re.compile(
    r'\blwrcl::|\bnamespace\s+lwrcl\b|\bLWRCL_[A-Z0-9_]+|\bzenoh_compat\b|\bZenohParticipant\b|'
    r'\bget_participant\s*\(|\bstop_spin\s*\(|\bhas_data\s*\(|\bget_subscriber_count\s*\(|'
    r'\bserialize_to_vector\b|\bdeserialize_from_buffer\b|\bdelivery_path\b|\bDeliveryPath\b|\bmapped_idl\b|'
    r'\bzero_copy::detail\b')
BACKEND_SWITCH = re.compile(r'^\s*#\s*(if|ifdef|ifndef|elif)\b.*\b(LWRCL|ZENOHCXX)', re.M)
CMAKE_BAD = re.compile(r'RobotSDK::lwrcl|-DLWRCL_|compile_definitions\([^)]*\bLWRCL_')


def code_only(text):
    """C++ without // and /* */ comments and string literals' contents (env variable names in strings stay
    visible: they are checked as names)."""
    text = re.sub(r'/\*.*?\*/', ' ', text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


def sources():
    roots = [SDK, ROOT/'ci'/'native']
    for root in roots:
        for path in sorted(root.rglob('*')):
            if not path.is_file() or any(part in ('__pycache__', 'build', '.git') for part in path.parts):
                continue
            if path.suffix in CPP or path.name == 'CMakeLists.txt' or path.suffix == '.cmake':
                yield path


def violations(path, text):
    found = []
    if path.suffix in CPP:
        code = code_only(text)
        found += [m.group(0) for m in LWRCL_HEADER.finditer(code)]
        found += [m.group(0) for m in NOT_RCLCPP.finditer(code)]
        found += [m.group(0).strip() for m in BACKEND_SWITCH.finditer(code)]
    else:
        code = re.sub(r'#[^\n]*', '', text)
        found += [m.group(0) for m in CMAKE_BAD.finditer(code)]
    return found


class Purity(unittest.TestCase):
    def test_sdk_cpp_and_cmake_use_rclcpp_only(self):
        bad = {}
        seen = set()
        for path in sources():
            rel = path.relative_to(ROOT).as_posix()
            found = violations(path, path.read_text(errors='replace'))
            if rel in ALLOWED:
                seen.add(rel)
                continue
            if found:
                bad[rel] = sorted(set(found))
        self.assertEqual(bad, {}, 'Use the rclcpp API (or add the file to ALLOWED with the reason)')
        # An allowlist entry for a file that no longer exists or no longer needs it is stale.
        stale = [rel for rel in ALLOWED if rel not in seen or not violations(ROOT/rel, (ROOT/rel).read_text())]
        self.assertEqual(stale, [], 'Remove stale ALLOWED entries')

    def test_patterns(self):
        p = Path('x.cpp')
        for bad in ('lwrcl::Node n;', '#include "lwrcl.hpp"', '#include <transport/native.hpp>', '#ifdef LWRCL_NATIVE_IPC',
                    'node->get_participant();', 'S::serialize_to_vector(m)', 'info.delivery_path', '#if ZENOHCXX_ZENOHC'):
            self.assertTrue(violations(p, bad), bad)
        for good in ('#include <rclcpp/rclcpp.hpp>', '// LWRCL (the library that provides rclcpp here)',
                     'rclcpp::Serialization<T>().serialize_message(&m, &s);', '#include <rmw/rmw.h>'):
            self.assertFalse(violations(p, good), good)
        c = Path('CMakeLists.txt')
        self.assertTrue(violations(c, 'target_link_libraries(a PRIVATE RobotSDK::lwrcl)'))
        self.assertTrue(violations(c, 'target_compile_definitions(a PRIVATE LWRCL_NATIVE_IPC=1)'))
        self.assertFalse(violations(c, 'target_link_libraries(a PRIVATE RobotSDK::rclcpp)\n# RobotSDK::lwrcl: old name'))

    def test_s1_app_template_version_2_copies_are_updated(self):
        # Projects made from the version-2 template link RobotSDK::lwrcl: unedited copies are replaced at build,
        # edited ones are patched by s1 project migrate and still build meanwhile (the old name is the same target).
        import tempfile
        saved = {name: sys.modules.pop(name) for name in list(sys.modules) if name in ('app_io', 'signal_io')}
        self.addCleanup(sys.modules.update, saved)
        sys.path.insert(0, str(SDK/'policy'))
        self.addCleanup(sys.path.remove, str(SDK/'policy'))
        import app_io
        template = app_io.cmake_template()
        self.assertIn('RobotSDK::rclcpp', template)
        old = template.replace('# s1-app-template 3 ', '# s1-app-template 2 ', 1).replace('RobotSDK::rclcpp', 'RobotSDK::lwrcl')
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/'CMakeLists.txt').write_text(old)
            self.assertEqual(app_io.cmake_state(folder)[:2], ('template', 2))
            edited = old.replace('add_executable(s1_app main.cpp', 'add_executable(s1_app main.cpp extra.cpp')
            (folder/'CMakeLists.txt').write_text(edited)
            state, version, new = app_io.cmake_state(folder)
            self.assertEqual((state, version), ('patch', 2))
            self.assertEqual(new.replace('main.cpp extra.cpp', 'main.cpp'), template)
            notes = []
            self.assertTrue(app_io.check_cmake(folder, 's1 project build', out=notes.append))
            self.assertNotIn('robomaster_msgs', ''.join(notes))
            self.assertEqual((folder/'CMakeLists.txt').read_text(), edited)  # never changed behind the user's back

    def test_generated_app_code_is_plain_rclcpp(self):
        # What s1/duck project generate writes from the shipped templates' examples.
        import shutil
        import tempfile
        # This SDK's generators, not copies another test imported from a temporary tree.
        saved = {name: sys.modules.pop(name) for name in list(sys.modules)
                 if name in ('app_io', 'duck_app_io', 'signal_io', 'app_io_common')}
        self.addCleanup(sys.modules.update, saved)
        sys.path.insert(0, str(SDK/'policy'))
        self.addCleanup(sys.path.remove, str(SDK/'policy'))
        import app_io
        import duck_app_io
        generators = {'s1_app': app_io.generate_app, 'duck_app': duck_app_io.generate_app}
        checked = 0
        for template in ('s1_app', 'duck_app'):
            for example in sorted((SDK/'policy'/template/'examples').glob('*/io.yaml')):
                with tempfile.TemporaryDirectory() as tmp:
                    folder = Path(tmp)/'app'
                    shutil.copytree(SDK/'policy'/template, folder, ignore=shutil.ignore_patterns('examples'))
                    for item in example.parent.iterdir():
                        if item.is_file():
                            shutil.copy(item, folder/item.name)
                    try:
                        generators[template](folder)
                    except Exception as error:  # a template whose generation needs more than io.yaml
                        self.fail(f'{template}/{example.parent.name}: {error}')
                    for path in folder.iterdir():
                        # C++ only: the CMakeLists.txt is the template itself, checked with the sources.
                        if path.is_file() and path.suffix in CPP:
                            self.assertEqual(violations(path, path.read_text()), [], (template, example, path.name))
                            checked += 1
        self.assertGreater(checked, 0)


if __name__ == '__main__':
    unittest.main()
