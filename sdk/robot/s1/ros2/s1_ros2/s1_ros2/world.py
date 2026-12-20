from xml.etree import ElementTree
from geometry_msgs.msg import Point
from visualization_msgs.msg import Marker, MarkerArray

from .scene import BALL_WALLS, background, render_objects


class World:
    def __init__(self, node):
        self.node = node
        self.arena = node.sim
        self.static_markers = None
        self.lights = []
        # Use the exact visual offsets and DAE files from the same expanded model as TF.
        xml = node.declare_parameter('model_xml', '').value
        if xml:
            model = ElementTree.fromstring(xml)
            for zone in ('front','rear','left','right','upper_left','upper_right'):
                frame = zone.replace('upper_', 'gimbal_') + '_led_link'
                link = model.find(f"link[@name='{frame}']")
                for visual in link.findall('visual'):
                    xyz = tuple(map(float, visual.find('origin').attrib['xyz'].split()))
                    index = None
                    if zone.startswith('upper'):
                        suffix = visual.get('name').split('_')[-1]
                        # Upstream also lists an unnumbered duplicate of left segment 7.
                        if not suffix.isdigit():
                            continue
                        index = int(suffix)
                    mesh = visual.find("geometry/mesh")
                    scale = tuple(map(float, mesh.get("scale", "1 1 1").split()))
                    self.lights.append((zone, frame, xyz, index, mesh.get("filename"), scale))
        self.pub = node.create_publisher(MarkerArray, 'markers', 1)

    def update(self, robot, stamp):
        if not self.pub.get_subscription_count():
            return
        scene = MarkerArray()

        def add(frame, pos, size, rgb, kind=Marker.CUBE):
            m = Marker(type=kind, id=len(scene.markers), ns='s1')
            m.header.frame_id = self.node.tf_frame(frame)
            m.header.stamp = stamp
            m.pose.orientation.w = 1.
            m.pose.position.x, m.pose.position.y, m.pose.position.z = pos
            m.scale.x, m.scale.y, m.scale.z = size
            m.color.r, m.color.g, m.color.b = [c/255 for c in rgb]
            # 黒い球や箱も見えるようにする。消灯時だけ LED メッシュを取り除く。
            m.color.a = 0. if kind == Marker.MESH_RESOURCE and not any(rgb) else 1.
            scene.markers.append(m)
            return m

        if self.arena:
            # 背景の形状と色は両 SIM のカメラと共有する。静止物は最初の一回だけ組み立てる。
            if self.static_markers is None:
                layout = background(robot.world)
                for box in layout['boxes']:
                    marker = add('odom', box['position'], box['size'], box['color'])
                    if box['id'] in BALL_WALLS:
                        marker.color.a = .25  # 外側からでも機体と物体を確認できるようにする。
                floor = layout['floor']
                size, tile = floor['size'], floor['tile']
                if floor['alternate'] is None:
                    add('odom', (0., 0., -.01), (size, size, .02), floor['color'])
                else:
                    # 市松模様は色ごとにまとめて二つのマーカーで表す。
                    count = round(size / tile)
                    for parity, color in enumerate((floor['color'], floor['alternate'])):
                        tiles = add('odom', (0., 0., -.01), (tile, tile, .02), color, Marker.CUBE_LIST)
                        tiles.points = [Point(x=(i+.5)*tile-size/2, y=(j+.5)*tile-size/2)
                                        for i in range(count) for j in range(count) if (i+j) % 2 == parity]
                self.static_markers = list(scene.markers)
            else:
                for marker in self.static_markers:
                    marker.header.stamp = stamp
                    scene.markers.append(marker)
            # sim/ball は代表の一球だけ。マーカーには箱とすべての球を物理時刻に合わせて載せる。
            for obj in render_objects(robot.objects, robot.elapsed):
                if obj['type'] == 'sphere':
                    add('odom', obj['position'], (2*obj['radius'],)*3, obj['color'], Marker.SPHERE)
                else:
                    add('odom', obj['position'], obj['size'], obj['color'])
        for zone, frame, pos, index, uri, scale in self.lights:
            rgb = robot.leds[zone] if index is None else robot.segments[zone][index]
            add(frame, pos, scale, rgb, Marker.MESH_RESOURCE)
            light = scene.markers[-1]
            light.mesh_resource = uri
            light.mesh_use_embedded_materials = False
            light.frame_locked = True
            if not light.color.a:
                light.action = Marker.DELETE
        self.pub.publish(scene)
