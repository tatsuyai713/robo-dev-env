"""Verify the installed display copy against the original S1 geometry."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET
from ament_index_python.packages import get_package_share_directory
from s1_ros2.model import description


def geometry(path):
    tree = ET.parse(path)
    arrays = {a.get('id'): a.text for a in tree.findall('.//{*}float_array')}
    groups = []
    for tri in tree.findall('.//{*}triangles'):
        inputs = tri.findall('{*}input')
        stride = 1 + max(int(i.get('offset')) for i in inputs)
        indices = tri.find('{*}p').text.split()
        groups.append((tri.get('material'), tri.get('count'), {
            (i.get('semantic'), i.get('source')): indices[int(i.get('offset'))::stride]
            for i in inputs if i.get('semantic') != 'COLOR'}))
    return arrays, groups


class DisplayModel(unittest.TestCase):
    def test_materials_and_uv(self):
        share = Path(get_package_share_directory('robomaster_description'))
        path = share/'urdf/robomaster_s1.urdf.xacro'
        raw = ET.fromstring(description(path, False))
        view = ET.fromstring(description(path))
        self.assertEqual(len(view.findall('link')), 23)
        self.assertEqual([ET.tostring(j) for j in raw.findall('joint')],
                         [ET.tostring(j) for j in view.findall('joint')])
        textures = view.findall('.//visual/material/texture')
        self.assertEqual(len(textures), 3)
        for tex in textures:
            self.assertEqual(tex.get('filename'),
                             'package://robomaster_description/meshes/TOP_Base_Color.png')
        self.assertTrue((share/'meshes/TOP_Base_Color.png').is_file())
        for link in view.findall('link'):
            if link.get('name').endswith('_wheel_link'):
                self.assertIsNotNone(link.find('visual/geometry/mesh'))
                self.assertIsNone(link.find('visual').find('material'))
        uris = {m.get('filename') for m in view.findall('.//visual/geometry/mesh')}
        for uri in uris:
            name = Path(uri).name
            with self.subTest(mesh=name):
                self.assertEqual(geometry(share/'meshes'/name), geometry(share/'rviz_meshes'/name))
                self.assertIsNone(ET.parse(share/'rviz_meshes'/name).find(
                    ".//{*}triangles/{*}input[@semantic='COLOR']"))
