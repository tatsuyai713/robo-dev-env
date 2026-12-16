"""Validate robot bindings against the fixed goal MLP before emitting C++."""
from pathlib import Path
import sys

import yaml

TEMPLATE = Path(__file__).resolve().parents[3] / 'policy/s1_lwrcl'
DEFAULT = TEMPLATE / 'io.yaml'
sys.path.insert(0, str(TEMPLATE.parent))
import signal_io


def parse(path):
    try:
        data, selected = signal_io.read(path, "s1")
        expected = yaml.safe_load(DEFAULT.read_text())
        defaults = data.pop("robot", None) == "s1"
        if defaults:
            data.setdefault('model', expected['model'])
        topics = {}
        for group, ports in (('inputs', ('pose', 'target')), ('outputs', ('velocity',))):
            for port in ports:
                if defaults and port not in data[group]:
                    data[group][port] = expected[group][port].copy()
                topic = data[group][port].pop('topic')
                expected[group][port].pop('topic')
                if not signal_io.valid_topic(topic):
                    raise ValueError(f'{path}: invalid absolute ROS topic for {port} (omit /sim prefix)')
                topics[port] = topic
    except (yaml.YAMLError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f'{path}: invalid I/O definition: {exc}') from exc
    if data != expected or len(set(topics.values())) != len(topics):
        raise ValueError(f'{path}: use distinct topics and the model, types and ordered fields in {DEFAULT}')
    if set(topics.values()).intersection(v[1] for v in selected.values()):
        raise ValueError(f'{path}: duplicate model topic')
    return topics, selected


def bindings(path):
    return parse(path)[0]


def header(topics):
    lines = ['#pragma once', 'namespace robot_io {']
    for port, topic in topics.items():
        lines.append(f'inline constexpr char {port}[] = "{topic}";')
        lines.append(f'inline constexpr char {port}_relative[] = "{topic[1:]}";')
        lines.append(f'inline constexpr char {port}_graph[] = "{topic.replace("/", "%")}";')
    return '\n'.join(lines + ['}', ''])


def generate(path, dest):
    topics, selected = parse(path)
    signal_io.generate(selected, dest)
    (dest/'io.hpp').write_text(header(topics))
    return topics


def session_options(path):
    topics, selected = parse(path)
    _, adapters = signal_io.render(selected)
    return dict(topics=topics, adapters=adapters,
                signal_topics=[topic for _, topic, _ in selected.values()])


def verify(dest):
    topics, selected = parse(dest/'io.yaml')
    if selected or (dest/'signals.hpp').exists():
        signal_io.generate(selected, dest, verify=True)
    if (dest/'io.hpp').read_text() != header(topics):
        raise ValueError('io.yaml and io.hpp differ. Export a new inference project with --io.')
    return topics
