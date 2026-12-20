"""プロジェクト削除で生成物の外側を対象にしないことを確認する。"""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import build_caches  # noqa: E402


class BuildCacheTest(unittest.TestCase):
    key = '0123456789abcdef'

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.art = Path(temp.name)/'artifacts'
        self.build = self.art/'cmake'/self.key/'s1-zenoh-zenoh'
        self.output = self.art/'bin/s1/zenoh-api19'/self.key
        self.build.mkdir(parents=True)
        self.output.mkdir(parents=True)
        self.cache = self.build/'CMakeCache.txt'
        self.cache.write_text(f'CMAKE_INSTALL_PREFIX:PATH=/artifacts/bin/s1/zenoh-api19/{self.key}\n')

    def replace_with_link(self, path):
        outside = self.art.parent/'outside'
        path.rename(outside)
        path.symlink_to(outside)

    def keyed(self):
        with patch.object(build_caches, 'build_key', return_value=self.key):
            return build_caches.keyed_builds(self.art, 'project', 'image', 'abi', self.build.name, 's1/zenoh-api19')

    def test_keyed_directories(self):
        self.assertEqual(self.keyed(), [self.build, self.output])

    def test_linked_key(self):
        self.replace_with_link(self.build.parent)
        self.assertNotIn(self.build, self.keyed())

    def test_linked_output_parent(self):
        self.replace_with_link(self.output.parent)
        self.assertNotIn(self.output, self.keyed())

    def test_linked_cache(self):
        self.replace_with_link(self.cache)
        self.assertEqual(self.keyed(), [])

    def test_native_linked_robot(self):
        folder = self.art/'bin/native/duck/walk'
        (folder/'sil/build.12345678').mkdir(parents=True)
        self.assertEqual(build_caches.native_folder(self.art, 'duck', 'walk'), folder)
        self.replace_with_link(folder.parent)
        self.assertIsNone(build_caches.native_folder(self.art, 'duck', 'walk'))
