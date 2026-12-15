"""Single ROS executor for S1 SDK telemetry and bounded chassis commands."""
from collections import deque
import json
import re
import time
import uuid

import rclpy
from rclpy.node import Node
from rclpy.executors import ExternalShutdownException
from rclpy.qos import QoSProfile, DurabilityPolicy
from std_msgs.msg import Bool, String
from rosgraph_msgs.msg import Clock
from robomaster_msgs.msg import ArmorHit
from .commands import Commands
from .diagnostics import Diagnostics, Watchdog
from .hits import armor_hit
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
        self.enabled = param('enable_drive',False)
        self.prefix = param('prefix','robot/s1').strip('/')
        self.endpoint = param('endpoint','tcp/127.0.0.1:7447')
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
        self.inbox = deque(maxlen=512)
        self.pending = {}
        self.session = None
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
        else:
            from .simulation import Display
            self.display = Display()
            self.next_display = 0.
            self.open_gateway()
            self.set_online(False)
        self.commands = Commands(self, self.send, None if self.sim else self.relay)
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
            if online and not self.sim:
                import os
                from pathlib import Path
                ready = os.environ.get('S1_READY_PATH')
                if ready:
                    Path(ready).touch()

    def text(self,topic,value):
        self.extra['sdk/'+topic].publish(String(data=json.dumps(value,allow_nan=False)))

    def open_gateway(self):
        import zenoh
        if not re.fullmatch('[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*',self.prefix):
            raise ValueError('invalid Zenoh prefix')
        if self.enabled and self.endpoint!='tcp/127.0.0.1:7447':
            raise ValueError('physical wheel output requires local gateway')
        cfg=zenoh.Config()
        cfg.insert_json5('mode','"client"')
        cfg.insert_json5('connect/endpoints',json.dumps([self.endpoint]))
        cfg.insert_json5('scouting/multicast/enabled','false')
        self.session=zenoh.open(cfg)
        self.publisher=self.session.declare_publisher(self.prefix+'/cmd')
        self.subscribers=[]
        for key in ('sensors/motion','sensors/encoders','sensors/raw','sensors/contact',
                    'sensors/impulse','sensors/impact','sensors/ir_hit','ack','display/requested',
                    'camera/h264','audio/pcm/48000/2','vision/bright_region'):
            def receive(sample,key=key):
                attachment = sample.attachment if key in ('camera/h264','vision/bright_region') else None
                stamp = attachment.to_bytes() if attachment is not None else None
                self.inbox.append((key,sample.payload.to_bytes(),time.monotonic(),stamp))
            self.subscribers.append(self.session.declare_subscriber(self.prefix+'/'+key,receive))
        from .media import Media
        self.media=Media(self)

    def relay(self, kind, payload):
        # Preserve the RMW CDR byte stream. Only the Android agent maps it to SDK calls.
        op = {'CMD_VEL':'drive', 'CMD_WHEELS':'wheels', 'LED_COLOR':'led'}[kind]
        self.send(op, cdr=payload.hex())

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
        if not self.enabled:
            if op=='stop':
                op, fields='drive',dict(vx=0.,vy=0.,wz=0.)
            if op in ('drive','wheels'):
                fields['preview']=True
        key=uuid.uuid4().hex
        self.pending[key]=(op,now)
        self.publisher.put(json.dumps(dict(id=key,op=op,ts_ms=time.time_ns()//1000000,
                                           **fields),allow_nan=False))

    def consume(self,key,payload,received,attachment=None):
        stamp=self.get_clock().now().to_msg()
        if attachment is not None and len(attachment) == 8:
            seconds,nanos = divmod(int.from_bytes(attachment,'little'),1_000_000_000)
            if 0 < seconds < 2**31:
                stamp.sec,stamp.nanosec = seconds,nanos
        if key.startswith(('camera/','audio/','vision/')):
            self.media.handle(key,payload,stamp)
            return
        msg=json.loads(payload)
        if not isinstance(msg, dict):
            raise ValueError('expected JSON object')
        if key=='ack':
            pair=self.pending.pop(msg.get('id'),None)
            if pair:
                self.text('ack',dict(msg,op=pair[0]))
            return
        if key=='sensors/motion':
            value=msg.get('value')
            if isinstance(value,dict) and value.get('chassis_valid') is True:
                self.watchdog.last_motion=received
                self.diagnostics.dropped=msg.get('dropped', 0)
        if key=='sensors/raw':
            self.publish_buttons(msg.get('inputs'),received,stamp)
        if key in ('sensors/motion','sensors/encoders'):
            self.telemetry.handle(key,msg,stamp)
            if key.endswith('encoders'):
                self.text('encoders',msg)
        elif key in ('sensors/impact','sensors/ir_hit'):
            if key=='sensors/ir_hit':
                self.text('ir_hit',msg)
            fields=armor_hit(key,msg['value'])
            if fields:
                event=ArmorHit(type=fields[0],location=fields[1],level=fields[2])
                event.header.stamp=stamp
                event.header.frame_id=self.tf_frame('base_link')
                self.hit.publish(event)
        else:
            if key == 'display/requested':
                self.display.refresh(received)
                self.display.set_led(**msg['value'])
            self.text('display' if key=='display/requested' else key.split('/')[-1],msg)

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
        if self.sim:
            self.sim_step(now)
            return
        for _ in range(min(40,len(self.inbox))):
            try:
                self.consume(*self.inbox.popleft())
            except (ValueError,KeyError,TypeError,OverflowError,AttributeError) as exc:
                self.diagnostics.invalid_packets+=1
                self.get_logger().warning('Invalid telemetry '+str(exc),throttle_duration_sec=2.)
        if now >= self.next_display:
            self.display.refresh(time.monotonic())
            self.world.update(self.display, self.get_clock().now().to_msg())
            self.next_display = now + .02
        now=time.monotonic()
        self.set_online(self.watchdog.online(now))
        self.diagnostics.publish(self,now)
        for key,(op,sent) in list(self.pending.items()):
            if now-sent>1.:
                del self.pending[key]
                self.diagnostics.ack_timeouts+=1
                self.text('ack',dict(id=key,op=op,ok=False,error='timeout'))

    def close(self):
        self.package_graph.close()
        if self.sim:
            self.robot.close()
        if self.session:
            try:
                if self.enabled:
                    self.send('stop')
                if rclpy.ok():
                    self.media.flush()
            finally:
                self.session.close()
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
