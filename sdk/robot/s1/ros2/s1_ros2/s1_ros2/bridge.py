"""Single ROS executor for S1 SDK telemetry and bounded chassis commands."""
import json
import time

import rclpy
from rclpy.node import Node
from rclpy.executors import ExternalShutdownException
from rclpy.qos import QoSProfile, DurabilityPolicy
from std_msgs.msg import Bool, String
from rosgraph_msgs.msg import Clock
from robomaster_msgs.msg import ArmorHit
from .commands import Commands
from .diagnostics import Diagnostics, Watchdog
from .telemetry import Telemetry


class Driver(Node):
    def __init__(self, *, sil_model=None):
        overrides = [] if sil_model is None else [
            rclpy.parameter.Parameter('sim', value=True),
            rclpy.parameter.Parameter('model_xml', value=sil_model)]
        super().__init__('robomaster_driver', parameter_overrides=overrides)
        param = lambda key, default: self.declare_parameter(key,default).value
        self.frame_prefix = param('tf_prefix','').strip('/')
        self.sim = param('sim',False)
        if not self.sim:
            raise ValueError('This driver only runs in SIM')
        self.enabled = False
        self.telemetry = Telemetry(self)
        self.connected = self.create_publisher(Bool,'connected',
            QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.online = None
        self.hit = self.create_publisher(ArmorHit,'hit',10)
        self.extra = {key:self.create_publisher(String,key,10) for key in
                      ('sdk/ack','sdk/raw','sdk/contact','sdk/impulse','sdk/display','sdk/encoders',
                       'sdk/ir_hit')}
        self.watchdog = Watchdog('simulation' if self.sim else 'bench' if self.enabled else 'preview')
        self.diagnostics = Diagnostics(self)
        self.tick = 0
        from .world import World
        self.world = World(self)
        if self.sim:
            from .physics import Physics
            from .sim_camera import SimCamera
            from s1_sensors.encoder import EncoderTracker
            self.encoder_tracker = EncoderTracker()
            self.robot = Physics()
            self.sim_clock = self.create_publisher(Clock, 'clock', 1)
            self.camera = SimCamera(self)
            self.set_online(True)
        self.commands = Commands(self, self.send, None)
        from s1_sensors.package_graph import PackageGraph
        self.package_graph = PackageGraph(self, ('s1_app', 's1_policy', 's1_goal_policy'))
        self.timer = self.create_timer(.02 if self.sim else .005, self.poll)
        self.get_logger().info('S1 mode '+('simulation' if self.sim else
                               'bench' if self.enabled else 'drive preview'))

    def tf_frame(self,name):
        return self.frame_prefix+'/'+name if self.frame_prefix else name

    def set_online(self,online):
        if self.online!=online:
            self.online=online
            self.connected.publish(Bool(data=online))

    def text(self,topic,value):
        self.extra['sdk/'+topic].publish(String(data=json.dumps(value,allow_nan=False)))

    def send(self,op,**fields):
        now=time.monotonic()
        if op in ('drive','wheels'):
            if not self.watchdog.arm(now):
                self.get_logger().warning('No fresh chassis data, refusing motion')
                return self.send('stop')
        elif op=='stop':
            self.watchdog.deadline=None
        if self.sim:
            self.robot.apply(op,**fields)
            self.text('ack',dict(op=op,ok=True,sim=True))
            if op=='led':
                self.text('display',fields)
            return

    def publish_buttons(self,inputs,received,stamp):
        error = self.telemetry.buttons(inputs,stamp)
        self.diagnostics.input_error = error
        if not error:
            self.diagnostics.last_buttons = received

    def sim_step(self, now, dt=.02, publish_odom=True):
        interval = round(.1/dt)
        stamp=self.get_clock().now().to_msg()
        value=self.robot.step(dt)
        self.watchdog.last_motion=now
        if self.tick%interval==0:
            inputs={'comip-gpio-keys':{'value':{'264':False,'265':False}}}
            self.publish_buttons(inputs,now,stamp)
            self.text('raw',dict(seq=self.tick,mono_ns=time.monotonic_ns(),inputs=inputs,robot=value))
        self.diagnostics.publish(self,now)
        ns = time.monotonic_ns()
        self.telemetry.handle('sensors/motion', dict(value=value, mono_ns=ns), stamp,
                              publish_odom=publish_odom)
        seq = self.tick % 65536
        self.text('encoders', dict(seq=self.tick, wire_seq=seq, mono_ns=ns,
            value=self.encoder_tracker.update(value['esc'], seq, ns)))
        if self.robot.contact:
            self.text('contact',self.robot.contact)
        self.world.update(self.robot,stamp)
        if self.tick%interval==0:
            self.camera.update(self.robot.render, stamp)
        # Publish the tick after sensor messages so a lockstep controller
        # can run its ROS timer even when wall time is paused or accelerated.
        tick = rclpy.time.Time(nanoseconds=round(self.robot.elapsed * 1e9))
        self.sim_clock.publish(Clock(clock=tick.to_msg()))
        self.tick+=1

    def poll(self):
        now=time.monotonic()
        if self.watchdog.expired(now):
            self.send('stop')
        self.sim_step(now)

    def close(self):
        self.package_graph.close()
        self.robot.close()
        if rclpy.ok():
            self.set_online(False)
        self.destroy_node()


def main():
    # Keep teardown on the executor thread so STOP is sent before rcl shutdown.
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
