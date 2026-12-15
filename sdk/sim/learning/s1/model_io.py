"""Data contract of the S1 goal policy implemented by train.py and policy.hpp."""
from hashlib import sha256
import json

SPEED = 0.08
TOLERANCE = 0.05
OBS_SCALE = 0.20


def definition(policy_sha256, weights_sha256):
    """Describe only the built-in bias-free goal MLP, including its C++ adapter."""
    return {
        'schema_version': 1,
        'model_type': 's1_goal_mlp_v1',
        'loader': 'numpy_npy_to_cpp_header_v1',
        'weights': {
            'source': 'policy.npy', 'sha256': policy_sha256, 'dtype': 'float32',
            'shape': [32], 'layout': 'row_major_output_first',
            'layers': [{'name': 'W1', 'shape': [8, 2], 'offset': 0},
                       {'name': 'W2', 'shape': [2, 8], 'offset': 16}],
            'header': 'weights.hpp', 'header_sha256': weights_sha256,
            'runtime': 'compiled_cpp_constants',
        },
        'inputs': [{'name': 'observation', 'dtype': 'float32', 'shape': [2],
                    'components': ['forward', 'left'], 'unit': '1', 'frame': 'base_link'}],
        'preprocessing': {
            'pose': {'topic': '/odom', 'fields': ['x', 'y', 'yaw'], 'units': ['m', 'm', 'rad']},
            'target': {'topic': '/rl/goal', 'fields': ['x', 'y'], 'units': ['m', 'm']},
            'frame': 'odom', 'obs_scale_m': OBS_SCALE, 'tolerance_m': TOLERANCE,
            'transform': 'rotate(goal_xy - pose_xy, -yaw) / max(obs_scale_m, distance_m)',
            'zero_if': 'distance_m <= tolerance_m or nonfinite distance or yaw',
            'onboard_zero_if': 'missing goal or missing odometry or odometry age >= 200 ms',
        },
        'outputs': [{'name': 'velocity', 'dtype': 'float32', 'shape': [2],
                     'components': ['vx', 'vy'], 'unit': 'm/s', 'frame': 'base_link'}],
        'postprocessing': {
            'prediction': 'max_axis_m_s * tanh(W2 @ tanh(W1 @ observation))',
            'max_axis_m_s': SPEED, 'control_hook': 'control.hpp',
            'adapter': 'zero on zero/invalid input or nonfinite command; clamp each control axis',
            'topic': '/rl/cmd_vel', 'message': 'geometry_msgs/msg/Twist',
            'fields': ['linear.x', 'linear.y'], 'angular_z_rad_s': 0.0,
        },
    }


def _encode(spec):
    return (json.dumps(spec, indent=2, allow_nan=False) + '\n').encode('utf-8')


def write(directory, policy_sha256, topics=None):
    """Write after generating the header, and bind the manifest to the exact bytes."""
    header_sha256 = sha256((directory / 'weights.hpp').read_bytes()).hexdigest()
    spec = definition(policy_sha256, header_sha256)
    if topics:
        for key in ('pose', 'target'):
            spec['preprocessing'][key]['topic'] = topics[key]
        spec['postprocessing']['topic'] = topics['velocity']
    data = _encode(spec)
    (directory / 'model.json').write_bytes(data)
    return sha256(data).hexdigest()


def validate(directory, manifest, header_sha256):
    """Call only after verifying the .npy version, digest, dtype, shape and values."""
    spec = definition(manifest['sha256'], header_sha256)
    for key in ('obs_scale_m', 'tolerance_m', 'max_axis_m_s'):
        expected = spec['preprocessing'] if key != 'max_axis_m_s' else spec['postprocessing']
        if key in manifest and manifest[key] != expected[key]:
            raise ValueError(f'Unsupported policy parameter: {key}')
    model = directory / 'model.json'
    if 'model_sha256' not in manifest and not model.exists():
        # A validated legacy v1 run has the fixed contract of the original trainer.
        return spec
    if not model.is_file() or 'model_sha256' not in manifest:
        raise ValueError('Missing model.json or manifest model_sha256')
    data = model.read_bytes()
    if sha256(data).hexdigest() != manifest['model_sha256'] or data != _encode(spec):
        raise ValueError('Unsupported or modified model.json')
    if sha256((directory / 'weights.hpp').read_bytes()).hexdigest() != header_sha256:
        raise ValueError('weights.hpp does not match policy.npy')
    return spec
