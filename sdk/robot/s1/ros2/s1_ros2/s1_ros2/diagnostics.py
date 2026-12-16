"""Monotonic ROS-side command watchdog and typed stream diagnostics."""
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue

MOTION_TIMEOUT = .150
COMMAND_TIMEOUT = .200  # BenchDrive on the robot.
OFFLINE_TIMEOUT = .500


class Watchdog:
    """The ROS-side watchdog records requests, never assumes physical stop."""
    def __init__(self, mode):
        self.mode = mode
        self.last_motion = None
        self.last_command = None
        self.deadline = None
        self.trips = 0
        self.last_trip = 'none'
        self.tripped = False

    def stale(self, now):
        return self.last_motion is None or now - self.last_motion > MOTION_TIMEOUT

    def online(self, now):
        return self.last_motion is not None and now - self.last_motion < OFFLINE_TIMEOUT

    def arm(self, now, timeout=COMMAND_TIMEOUT):
        self.last_command = now
        if self.mode == 'bench' and self.stale(now):
            self.trip('stale_motion')
            return False
        self.deadline = now + timeout
        self.tripped = False
        return True

    def trip(self, reason):
        self.deadline = None
        self.trips += 1
        self.last_trip = reason
        self.tripped = True

    def stopped(self, now):
        """The wheels were stopped elsewhere: by a command, or by the robot's own time-out."""
        if self.deadline is not None and now - self.last_command >= COMMAND_TIMEOUT - .01:
            self.trip('command_timeout')
        self.deadline = None

    def expired(self, now):
        if self.deadline is None:
            return False
        if self.mode == 'bench' and self.stale(now):
            self.trip('stale_motion')
        elif now >= self.deadline:
            self.trip('command_timeout')
        else:
            return False
        return True

    def status(self, now, hardware):
        if self.stale(now):
            level, message = DiagnosticStatus.STALE, 'waiting_for_motion' if self.last_motion is None else 'stale_motion'
        elif self.tripped:
            level, message = DiagnosticStatus.WARN, self.last_trip
        else:
            level, message = DiagnosticStatus.OK, 'armed' if self.deadline is not None else 'idle'
        return _status(hardware, 'watchdog', level, message, mode=self.mode,
                       motion_age_ms=_age(now, self.last_motion), command_age_ms=_age(now, self.last_command),
                       motion_limit_ms=round(MOTION_TIMEOUT*1000), command_limit_ms=round(COMMAND_TIMEOUT*1000),
                       armed=self.deadline is not None, trips=self.trips, last_trip=self.last_trip)


def _age(now, stamp):
    return 'unknown' if stamp is None else round(max(0., now-stamp)*1000, 1)


def _status(hardware, name, level, message, **values):
    return DiagnosticStatus(name=hardware + '/' + name, hardware_id=hardware, level=level,
                            message=message, values=[KeyValue(key=k, value=str(v)) for k,v in values.items()])


class Diagnostics:
    def __init__(self, node):
        self.hardware = node.get_fully_qualified_name().strip('/')
        self.all = node.create_publisher(DiagnosticArray, 'diagnostics', 10)
        self.watchdog = node.create_publisher(DiagnosticArray, 'sdk/watchdog', 10)
        self.next_update = 0.
        self.last_buttons = None
        self.input_error = None
        self.dropped = 0
        self.ack_timeouts = 0
        self.invalid_packets = 0

    def publish(self, node, now):
        if now < self.next_update:
            return
        self.next_update = now + .1
        watch = node.watchdog.status(now, self.hardware)
        message = DiagnosticArray(status=[watch])
        message.header.stamp = node.get_clock().now().to_msg()
        self.watchdog.publish(message)
        online = node.watchdog.online(now)
        link = _status(self.hardware, 'transport',
                       DiagnosticStatus.OK if online else DiagnosticStatus.STALE,
                       'online' if online else 'offline',
                       ack_timeouts=self.ack_timeouts,
                       invalid_packets=self.invalid_packets, motion_dropped=self.dropped)
        if self.input_error:
            level, reason = DiagnosticStatus.WARN, self.input_error
        elif self.last_buttons is None or now-self.last_buttons > 1.5:
            level, reason = DiagnosticStatus.STALE, 'missing_buttons'
        else:
            level, reason = DiagnosticStatus.OK, 'simulated' if node.sim else 'available'
        buttons = _status(self.hardware, 'buttons', level, reason, age_ms=_age(now,self.last_buttons))
        self.all.publish(DiagnosticArray(header=message.header, status=[watch, link, buttons]))
