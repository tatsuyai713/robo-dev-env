from xml.etree import ElementTree
from visualization_msgs.msg import Marker, MarkerArray


class World:
    def __init__(self, node):
        self.node = node
        self.arena = node.sim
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
            m.color.a = 1. if any(rgb) else 0.
            scene.markers.append(m)

        walls = [(2.,0.,(45,120,230)),(-2.,0.,(255,140,40)),(0.,2.,(48,170,85)),(0.,-2.,(155,85,195))]
        ball = getattr(robot, 'ball', None)
        if ball is not None:
            from .scene import BALL_WALLS, BALL_RADIUS
            walls = [(x, y, tuple(round(255*c) for c in BALL_WALLS[name])) for (x, y, _), name
                     in zip(walls, ('east', 'west', 'north', 'south'))]
        for x,y,color in walls:
            if self.arena:
                add('odom', (x,y,.15), (.02,4.,.30) if x else (4.,.02,.30), color)
        if ball is not None:
            add('odom', robot.ball_position, (2*BALL_RADIUS,)*3, ball.color, Marker.SPHERE)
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
