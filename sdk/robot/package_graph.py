"""Report ROS graph peers by fully qualified name, independently of SIM time."""
import threading
import time

from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from rclpy.node import NodeNameNonExistentError


def full(name, namespace):
    return namespace.rstrip('/') + '/' + name


def links(node, name, namespace):
    """Match opposite endpoint directions and type. No inferred IPC peers."""
    own = full(name, namespace)
    sources, sinks = set(), set()
    for lookup, endpoints, found in (
        (node.get_subscriber_names_and_types_by_node, node.get_publishers_info_by_topic, sources),
        (node.get_publisher_names_and_types_by_node, node.get_subscriptions_info_by_topic, sinks),
    ):
        for topic, types in lookup(name, namespace):
            if topic in ('/rosout', '/parameter_events', full('diagnostics', namespace),
                         full('clock', namespace)):
                continue
            for endpoint in endpoints(topic):
                peer = full(endpoint.node_name, endpoint.node_namespace)
                if peer != own and endpoint.topic_type in types:
                    found.add(peer)
    return sources, sinks


def status(name, label, message, level=DiagnosticStatus.OK, **values):
    return DiagnosticStatus(name=name + '/' + label, hardware_id=name, level=level,
                            message=message, values=[KeyValue(key=k, value=str(v)) for k, v in values.items()])


class PackageGraph:
    def __init__(self, node, packages, *, monitor_frames=False, monitor_output=False):
        self.node = node
        self.namespace = node.get_namespace()
        self.packages = set(packages) | {node.get_name()}
        self.pub = node.create_publisher(DiagnosticArray, 'diagnostics', 10)
        self.last = None
        self.frames = 0
        self.monitor_output = monitor_output
        self.last_output = None
        self.outputs = 0
        self.trips = 0
        self.stale = False
        self.started = time.monotonic()
        self.monitor_frames = monitor_frames
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._report, name='package-diagnostics', daemon=True)
        self.thread.start()

    def received(self):
        self.last = time.monotonic()
        self.frames += 1

    def sent(self):
        self.last_output = time.monotonic()
        self.outputs += 1

    def sample(self):
        node = self.node
        report = DiagnosticArray()
        report.header.stamp = node.get_clock().now().to_msg()
        if self.monitor_frames:
            age = None if self.last is None else round((time.monotonic()-self.last)*1000)
            values = dict(rx_count=self.frames, rx_age_ms='unknown' if age is None else age, limit_ms=500)
            ages = [age]
            if self.monitor_output:
                sent = None if self.last_output is None else round((time.monotonic()-self.last_output)*1000)
                values.update(tx_count=self.outputs, tx_age_ms='unknown' if sent is None else sent)
                ages.append(sent)
            stale = any(a is not None and a > 500 for a in ages)
            if stale and not self.stale:
                self.trips += 1
            self.stale = stale
            values.update(trips=self.trips, uptime_ms=round((time.monotonic()-self.started)*1000))
            state = 'stale' if stale else 'waiting' if None in ages else 'ok'
            level = DiagnosticStatus.STALE if stale else DiagnosticStatus.WARN if None in ages else DiagnosticStatus.OK
            report.status.append(status(node.get_fully_qualified_name(), 'watchdog', state, level,
                                        watchdog=state, **values))
        for name, ns in sorted(set(node.get_node_names_and_namespaces())):
            if ns != self.namespace or name not in self.packages:
                continue
            try:
                sources, sinks = links(node, name, ns)
            except NodeNameNonExistentError:
                continue  # Short-lived node disappeared between graph queries.
            peers = sources | sinks
            report.status.append(status(full(name, ns), 'links', f'{len(peers)} linked nodes',
                linked_nodes=len(peers), upstream_nodes=len(sources), downstream_nodes=len(sinks),
                peers=', '.join(sorted(peers))))
        return report

    def _report(self):
        while not self.stop.is_set() and self.node.context.ok():
            try:
                report = self.sample()
                if report.status:
                    self.pub.publish(report)
            except Exception as exc:
                if self.node.context.ok():
                    self.node.get_logger().warning(f'Package diagnostics: {exc}', throttle_duration_sec=5)
            self.stop.wait(.1)

    def close(self):
        self.stop.set()
        self.thread.join()
