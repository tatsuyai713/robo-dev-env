"""The simulated S1: MuJoCo or Isaac Sim, the robot's bus and the SIM-only topics.

Every topic that the robot also has comes from its own sources (onboard.py). The camera topics
come from the robot's s1_camera too; sim_camera.py renders the frames and plays its camera HAL.
"""
from collections import deque
import json
import os
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.executors import ExternalShutdownException
from rclpy.qos import QoSProfile, DurabilityPolicy
from std_msgs.msg import Bool, String
from geometry_msgs.msg import PointStamped
from rosgraph_msgs.msg import Clock
from robomaster_msgs.msg import ArmorHit
from . import duss
from .commands import Commands
from .diagnostics import COMMAND_TIMEOUT, Diagnostics, Watchdog
from .onboard import Onboard, remap_rules
from .telemetry import Telemetry


class Driver(Node):
    def __init__(self, *, sil_model=None, ros_args=None):
        """sil_model: the caller owns the clock and calls sim_step() itself.

        ros_args: the command line given to rclpy.init, for the robot's own processes.
        """
        overrides = [] if sil_model is None else [
            rclpy.parameter.Parameter('sim', value=True),
            rclpy.parameter.Parameter('model_xml', value=sil_model)]
        super().__init__('robomaster_driver', parameter_overrides=overrides)
        self.sim = self.declare_parameter('sim', False).value
        if not self.sim:
            raise ValueError('This driver only runs in SIM')
        # The robot's rule: every frame starts with the namespace.
        self.frame_prefix = self.get_namespace().strip('/')
        if not self.frame_prefix:
            raise ValueError('The SIM needs a namespace, as the robot does')
        self.telemetry = Telemetry(self)
        self.connected = self.create_publisher(Bool,'connected',
            QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.online = None
        self.hit = self.create_publisher(ArmorHit,'hit',10)
        self.extra = {key:self.create_publisher(String,key,10) for key in
                      ('sdk/contact','sdk/impulse','sdk/display','sdk/encoders','sdk/ir_hit','sim/state','sim/ack')}
        self.watchdog = Watchdog('simulation')
        self.diagnostics = Diagnostics(self)
        self.tick = 0
        from .world import World
        self.world = World(self)
        from .sim_camera import SimCamera, robot_camera
        from s1_sensors.encoder import EncoderTracker
        self.encoder_tracker = EncoderTracker()
        # The world (scene.py): launch argument world:=, or S1_SIM_WORLD. arena is the default.
        world = self.declare_parameter('world', os.environ.get('S1_SIM_WORLD', '').strip() or 'arena').value
        if world != 'arena':
            from .scene import world_name
            world = world_name(world)
        endpoint = os.environ.get('ROBOT_ISAAC_SOCKET')
        if endpoint:
            from .isaac_physics import IsaacPhysics
            self.robot = IsaacPhysics(endpoint, world=world)
        else:
            from .physics import Physics
            self.robot = Physics(world=world)
        self.get_logger().info(f'S1 SIM backend: {type(self.robot).__module__}')
        self.ball = None
        if self.robot.ball is not None:
            # SIM-only ground truth of the ball, in the frame of odom (the robot's start).
            self.ball = self.create_publisher(PointStamped, 'sim/ball', 10)
            self.get_logger().info(f'SIM world {world}: ball {self.robot.ball.describe()}')
        self.sim_clock = self.create_publisher(Clock, 'clock', 1)
        # The robot's s1_camera runs from its own sources. This node renders for it, as the robot's
        # camera HAL broker does, and has the SIM-only H.264 topics. Without s1_camera (another
        # S1_SIM_CAMERA size) it stands in for s1_camera. It has no parameters or services.
        robot = robot_camera()
        self.camera_node = rclpy.create_node('s1_cam_hal' if robot else 's1_camera', namespace=self.get_namespace(),
                                             start_parameter_services=False, enable_rosout=False)
        self.camera = SimCamera(self.camera_node, self.tf_frame('camera_optical_link'), robot=robot)
        self.requests = deque()
        try:
            self.onboard = Onboard(self.get_namespace(), self.request,
                                   remap_rules(sys.argv if ros_args is None else ros_args),
                                   camera=self.camera.broker.child.fileno() if self.camera.broker else None)
        finally:
            if self.camera.broker:
                self.camera.broker.close_child()
        self.set_online(True)
        self.commands = Commands(self, self.send)
        from s1_sensors.package_graph import PackageGraph
        self.package_graph = PackageGraph(self, ('s1_app', 's1_policy', 's1_goal_policy'))
        self.lockstep = sil_model is not None
        if not self.lockstep:
            self.camera.start(self.robot)
        self.timer = self.create_timer(1/self.onboard.bus.hz, self.poll)
        self.get_logger().info('S1 mode simulation')

    def tf_frame(self,name):
        return self.frame_prefix+'/'+name

    def set_online(self,online):
        if self.online!=online:
            self.online=online
            self.connected.publish(Bool(data=online))

    def text(self,topic,value):
        self.extra[topic].publish(String(data=json.dumps(value,allow_nan=False)))

    def request(self, receiver, group, op, payload):
        """One command of s1_onboard, on the bus thread. The simulated firmware accepts all of them."""
        self.requests.append((time.monotonic(), receiver, group, op, payload))
        return 0

    def apply_requests(self):
        while self.requests:
            now, receiver, group, op, payload = self.requests.popleft()
            try:
                self.apply_request(now, receiver, group, op, payload)
            except (ValueError, KeyError, TypeError, ArithmeticError, duss.struct.error) as exc:
                # A command the simulated firmware cannot take stops that actuator. The driver keeps running.
                self.get_logger().warning(f'bus command {receiver:#x}/{group:#x}/{op:#x} rejected, stopped ({exc})',
                                          throttle_duration_sec=1.)
                if receiver == duss.CHASSIS:
                    self.watchdog.stopped(now)
                    self.robot.apply('stop')
                elif receiver == duss.GIMBAL:
                    self.robot.apply('gimbal_stop')

    def apply_request(self, now, receiver, group, op, payload):
        if (receiver, group, op) == (duss.CHASSIS, 0x3f, 0x20):
            rates = duss.wheel_rates(payload)
            if any(rates):
                # BenchDrive stops the wheels itself. This limit only covers its failure.
                self.watchdog.arm(now, COMMAND_TIMEOUT+.1)
                self.robot.apply('wheel_output', rad_s=rates)
            else:
                self.watchdog.stopped(now)
                self.robot.apply('stop')
        elif (receiver, group, op) == (duss.SENSORS, 0x3f, 0x33):
            light = duss.led_command(payload)
            self.robot.apply('led', **light)
            self.text('sdk/display', light)
        elif (receiver, group, op) == (duss.GIMBAL, 0x04, 0x0c):
            yaw, _, pitch = (v/10 for v in duss.struct.unpack('<3h2x', payload))
            self.robot.apply('gimbal', yaw=yaw, pitch=pitch)

    def send(self,op,**fields):
        """A SIM-only command. Commands shared with the robot arrive through request()."""
        if op == 'wheels':
            self.watchdog.arm(time.monotonic())
        elif op == 'stop':
            self.watchdog.deadline = None
        self.robot.apply(op,**fields)
        if op == 'tone':
            self.onboard.tone(fields['note'])
        self.text('sim/ack',dict(op=op,ok=True))
        if op == 'led':
            self.text('sdk/display',fields)

    def publish_buttons(self,now,stamp):
        # The same two released keys as in sdk/inputs.
        inputs = {'comip-gpio-keys':{'value':{'264':False,'265':False}}}
        error = self.telemetry.buttons(inputs,stamp)
        self.diagnostics.input_error = error
        if not error:
            self.diagnostics.last_buttons = now

    def sim_step(self, now, dt=.02, publish_odom=True):
        """Advance by dt. publish_odom=False withholds the pose, so imu, odom and tf are missing."""
        self.apply_requests()
        stamp=self.get_clock().now().to_msg()
        value=self.robot.step(dt)
        self.watchdog.last_motion=now
        self.onboard.wheels(self.robot.wheel_speed)
        if not self.onboard.bus.push(duss.sensor_payload(value, publish_odom), .5 if self.lockstep else .01):
            self.onboard.check()
            if self.lockstep:
                raise RuntimeError('s1_telemetry did not publish the simulated sensors')
        ns = time.monotonic_ns()
        if self.tick % round(.1/dt) == 0:
            self.publish_buttons(now,stamp)
            lens = self.camera.lens
            self.text('sim/state',dict(seq=self.tick,mono_ns=ns,camera=lens.info() if lens else None,robot=value))
        self.diagnostics.publish(self,now)
        self.telemetry.motion(value, stamp)
        seq = self.tick % 65536
        self.text('sdk/encoders', dict(seq=self.tick, wire_seq=seq, mono_ns=ns,
            value=self.encoder_tracker.update(value['esc'], seq, ns)))
        if self.robot.contact:
            self.text('sdk/contact',self.robot.contact)
        if self.ball:
            msg = PointStamped()
            msg.header.stamp, msg.header.frame_id = stamp, self.tf_frame('odom')
            msg.point.x, msg.point.y, msg.point.z = self.robot.ball_position
            self.ball.publish(msg)
        self.world.update(self.robot,stamp)
        if self.lockstep:
            self.camera.step(self.robot.render, stamp, self.robot.elapsed)
        # Publish the tick after sensor messages so a lockstep controller
        # can run its ROS timer even when wall time is paused or accelerated.
        tick = rclpy.time.Time(nanoseconds=round(self.robot.elapsed * 1e9))
        self.sim_clock.publish(Clock(clock=tick.to_msg()))
        self.tick+=1

    def poll(self):
        now=time.monotonic()
        if self.watchdog.expired(now):
            self.send('stop')
        self.sim_step(now, 1/self.onboard.bus.hz)
        if self.tick % 50 == 0:
            self.onboard.check()

    def close(self):
        self.camera.close()
        self.onboard.close()
        self.camera.close_broker()
        self.package_graph.close()
        self.robot.close()
        if rclpy.ok():
            self.set_online(False)
        self.camera_node.destroy_node()
        self.destroy_node()


def main():
    # Keep teardown on the executor thread, so the robot's processes stop before rcl does.
    import signal
    from rclpy.signals import SignalHandlerOptions
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    stopping = False

    def request_stop(signum, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    node=None
    try:
        node=Driver()
        while not stopping and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=.05)
    except (KeyboardInterrupt,ExternalShutdownException):
        pass
    finally:
        if node:
            node.close()
        rclpy.try_shutdown()
