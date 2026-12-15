"""Observe the S1 onboard policy. Preview never creates a /cmd_vel publisher."""
import argparse
from collections import deque
import json
import math
from pathlib import Path
import signal
import time

import rclpy
from diagnostic_msgs.msg import DiagnosticArray
from geometry_msgs.msg import Point, Twist
from nav_msgs.msg import Odometry
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import JointState
from std_msgs.msg import Float32

TOLERANCE = .05
MAX_SPEED = .075
FRESH = {'odom': .15, 'wheels': .2, 'watchdog': .25, 'cmd': .13}


class Observer:
    def __init__(self, node, args):
        self.node = node
        self.args = args
        self.last = {}
        self.command = None
        self.healthy = False
        self.started = self.preview_start = self.stopped = None
        self.window = deque(maxlen=40)
        self.stationary = 0
        self.aligned = 0
        self.report = dict(success=False, reason='timeout', drive=args.drive,
                           initial_pose=None, final_pose=None, goal=None,
                           initial_distance=math.hypot(args.x, args.y), final_distance=None,
                           counts=dict.fromkeys(FRESH, 0), max_speed=0., max_wheel_rad_s=0.,
                           watchdog_mode=None, forwarded=0, preview_s=0., drive_s=0.,
                           wheel_samples=[], moving_samples=0, stopped=False, commands=[])
        self.goal = node.create_publisher(Point, '/rl/goal', 1)
        self.distance = node.create_publisher(Float32, '/rl/distance', 1)
        self.drive = node.create_publisher(Twist, '/cmd_vel', 1) if args.drive else None
        for kind, topic, callback in (
                (Odometry, '/odom', self.odom), (Twist, '/rl/cmd_vel', self.cmd),
                (DiagnosticArray, '/sdk/watchdog', self.watchdog),
                (JointState, '/sdk/wheels', self.wheels)):
            node.create_subscription(kind, topic, callback, 10 if topic == '/sdk/wheels' else 1)

    def received(self, key, msg):
        now = time.monotonic()
        # Twist has no header. Use depth one and the local delivery time.
        if key != 'cmd':
            stamp = msg.header.stamp
            age = (self.node.get_clock().now().nanoseconds -
                   (stamp.sec * 10**9 + stamp.nanosec)) / 1e9
            if not -.02 <= age < FRESH[key]:
                self.last.pop(key, None)
                return False
            now -= max(0., age)
        self.last[key] = now
        self.report['counts'][key] += 1
        return True

    def odom(self, msg):
        if not self.received('odom', msg):
            return
        p, q = msg.pose.pose.position, msg.pose.pose.orientation
        if (not math.isfinite(p.x) or not math.isfinite(p.y)
                or not .99 <= math.hypot(q.x, q.y, q.z, q.w) <= 1.01):
            raise ValueError('invalid odometry')
        yaw = math.atan2(2*(q.w*q.z + q.x*q.y), 1-2*(q.y*q.y + q.z*q.z))
        r = self.report
        r['final_pose'] = [p.x, p.y, yaw]
        if r['goal'] is None:
            r['initial_pose'] = r['final_pose']
            c, s = math.cos(yaw), math.sin(yaw)
            r['goal'] = [p.x + c*self.args.x - s*self.args.y,
                         p.y + s*self.args.x + c*self.args.y]
        r['final_distance'] = math.dist(r['goal'], [p.x, p.y])

    def wheels(self, msg):
        if not self.received('wheels', msg):
            return
        if len(msg.velocity) != 4 or not all(map(math.isfinite, msg.velocity)):
            raise ValueError('invalid wheels')
        speed = max(map(abs, msg.velocity))
        self.report['max_wheel_rad_s'] = max(speed, self.report['max_wheel_rad_s'])
        if len(msg.position) != 4 or not all(map(math.isfinite, msg.position)):
            raise ValueError('invalid encoders')
        self.position = list(msg.position)
        t = self.last['wheels']
        self.window.append((t, self.position, list(msg.velocity)))
        while self.window[0][0] < t - .16:
            self.window.popleft()
        def delta(ref):
            return [math.remainder(x-y, math.tau) for x,y in zip(self.position,ref)]
        mean = [sum(v)/len(v) for v in zip(*(row[2] for row in self.window))]
        still = (len(self.window) >= 5 and t-self.window[0][0] >= .10 and
                 max(map(abs,mean)) <= .45 and
                 all(max(map(abs,delta(row[1]))) < .025 for row in self.window))
        self.stationary = self.stationary + 1 if still else 0
        if self.started is not None:
            self.report['wheel_delta_rad'] = delta(self.origin)
        if self.drive:
            phase = 'after' if self.stopped else 'before' if not self.started else 'drive'
            if phase == 'drive' and max(map(abs,mean)) > .55 and max(map(abs,delta(self.origin))) > .1:
                self.report['moving_samples'] += 1
            if phase != 'before' or len(self.report['wheel_samples']) < 10:
                self.report['wheel_samples'].append(dict(phase=phase, t=self.last['wheels'],
                                                        angle=self.position, rad_s=list(msg.velocity)))
        if self.drive and self.stopped is None and speed > 3.:
            raise ValueError('wheel speed limit')

    def watchdog(self, msg):
        self.healthy = False
        if not self.received('watchdog', msg) or len(msg.status) != 1:
            return
        status = msg.status[0]
        mode = dict((v.key, v.value) for v in status.values).get('mode')
        self.report['watchdog_mode'] = mode
        self.healthy = status.level == status.OK and status.name.endswith('/watchdog')

    def cmd(self, msg):
        if self.report['goal'] is None:
            return
        self.received('cmd', msg)
        v, w = msg.linear, msg.angular
        speed = math.hypot(v.x, v.y)
        if not speed <= .115 or any((v.z, w.x, w.y, w.z)):
            raise ValueError('invalid policy velocity')
        self.report['max_speed'] = max(speed, self.report['max_speed'])
        self.command = (v.x, v.y, speed)

    def fresh(self, key, now):
        return key in self.last and now - self.last[key] < FRESH[key]

    def run(self):
        node, r = self.node, self.report
        deadline = time.monotonic() + 15.
        next_goal = 0.
        while time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=.01)
            now = time.monotonic()
            if now >= next_goal and self.fresh('odom', now):
                x, y = r['goal']
                self.goal.publish(Point(x=x, y=y))
                self.distance.publish(Float32(data=r['final_distance']))
                next_goal = now + .05
            if self.drive and self.healthy and r['watchdog_mode'] != 'bench':
                return 'physical output requires bench mode'
            if not self.healthy or not all(self.fresh(k, now) for k in FRESH):
                if self.started is not None:
                    return 'stale or unhealthy input'
                self.aligned = 0
                self.preview_start = None
                continue
            if self.started is not None and now - self.started >= .32:
                self.stop()
                return self.verify_stop()
            if self.preview_start is not None:
                r['preview_s'] = now - self.preview_start
            if self.command is None:
                continue
            vx, vy, speed = self.command
            self.command = None
            if r['final_distance'] <= TOLERANCE:
                if self.drive:
                    self.stop()
                    return self.verify_stop() if self.started else 'goal reached before drive'
                return 'goal reached'
            x, y, yaw = r['final_pose']
            dx, dy = r['goal'][0]-x, r['goal'][1]-y
            c, s = math.cos(yaw), math.sin(yaw)
            projection = vx*(dx*c+dy*s) + vy*(dy*c-dx*s)
            if speed < .001 or projection < .7*speed*r['final_distance']:
                if self.started is not None:
                    return 'policy stopped or misaligned'
                self.aligned = 0
                self.preview_start = None
                continue
            self.aligned += 1
            if self.aligned < 5:
                continue
            if not self.drive:
                if self.preview_start is None:
                    self.preview_start = now
                if r['preview_s'] >= 8.:
                    return 'preview'
                continue
            if self.started is None:
                if self.stationary < 5:
                    continue
                self.origin = self.position
                self.started = now
            if r['final_distance'] > r['initial_distance'] + .03:
                return 'diverging'
            out = Twist()
            # Limit the initial acceleration of the unloaded wheels. Also
            # bound each mecanum wheel rather than only the chassis norm.
            cap = min(MAX_SPEED, .025 + .40*(now-self.started))
            scale = min(1., cap/(abs(vx)+abs(vy)))
            out.linear.x, out.linear.y = vx*scale, vy*scale
            self.drive.publish(out)
            r['forwarded'] += 1
            r['commands'].append(dict(t=now, vx=out.linear.x, vy=out.linear.y))
        return 'timeout'

    def stop(self):
        if self.drive and self.started is not None and self.stopped is None:
            self.stopped = time.monotonic()
            self.report['drive_s'] = self.stopped - self.started
            self.stationary = 0
            self.window.clear()
            for _ in range(3):
                self.drive.publish(Twist())
                time.sleep(.03)


    def verify_stop(self):
        while time.monotonic() - self.stopped < 2.:
            rclpy.spin_once(self.node, timeout_sec=.02)
            if self.last.get('wheels', 0.) >= self.stopped + .25 and self.stationary >= 5:
                self.report['stopped'] = True
                if self.report['moving_samples'] < 2:
                    return 'wheel motion unconfirmed'
                return 'bench motion and stop'
        return 'wheel stop unconfirmed'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--x', type=float, default=.2)
    parser.add_argument('--y', type=float, default=.1)
    parser.add_argument('--drive', action='store_true')
    args = parser.parse_args()
    if not TOLERANCE < math.hypot(args.x, args.y) <= .30:
        parser.error('relative goal distance must be >0.05 and <=0.30 m')
    args.report.parent.mkdir(parents=True, exist_ok=True)
    rclpy.init(args=[], signal_handler_options=SignalHandlerOptions.NO)
    node = rclpy.create_node('s1_policy_observer')
    observer = Observer(node, args)
    report = observer.report
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        report['reason'] = observer.run()
        report['success'] = report['reason'] in ('preview', 'goal reached', 'bench motion and stop')
    except KeyboardInterrupt:
        report['reason'] = 'interrupted'
    except Exception as exc:
        report['reason'] = str(exc)
    finally:
        observer.stop()
        if observer.stopped is not None and not report['stopped']:
            try:
                report['shutdown_check'] = observer.verify_stop()
            except Exception as exc:
                report['shutdown_check'] = str(exc)
        node.destroy_node()
        rclpy.shutdown()
        output = json.dumps(report, allow_nan=False, indent=2)
        args.report.write_text(output + '\n')
        print(output)
    return 0 if report['success'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
