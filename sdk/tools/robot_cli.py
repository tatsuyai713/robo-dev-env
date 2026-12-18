"""Device profiles and common robot CLI. Commands are argument vectors, never shell text."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

import yaml

SDK = Path(__file__).resolve().parents[1]
IDENTIFIER = re.compile('[a-z][a-z0-9_-]{0,48}')
MANAGEMENT = {'deploy', 'start', 'stop', 'restart', 'logs', 'status', 'version', 'check', 'remove', 'installed'}


def local_file(sdk, name):
    path = (sdk/name).resolve()
    if not path.is_relative_to(sdk.resolve()) or not path.is_file():
        raise ValueError(f'SDK file not found: {name}')
    return path


def load(path):
    try:
        value = yaml.safe_load(path.read_text())
    except yaml.YAMLError as exc:
        raise ValueError(f'{path}: {exc}') from exc
    if not isinstance(value, dict):
        raise ValueError(f'Expected YAML mapping: {path}')
    return value


def validate_profile(sdk, path):
    p = load(path)
    aliases = p.get('aliases', [])
    if type(p['version']) is not int or p['version'] != 1 or p['name'] != path.parent.name:
        raise ValueError('invalid version or robot name')
    if not isinstance(aliases, list) or not isinstance(p['engines'], list) or not p['engines']:
        raise ValueError('invalid aliases or engines')
    build = p['build']
    signals = p['signals']
    for item in (p['name'], *aliases, p['adapter'], *p['engines'], signals['group'],
                 build['device'], build['architecture'], build['simulation'], build['relay'],
                 p['deployment']['transport'], p['deployment']['manager']):
        if not isinstance(item, str) or not IDENTIFIER.fullmatch(item):
            raise ValueError(f'invalid capability: {item}')
    if len(set(aliases)) != len(aliases) or p['name'] in aliases:
        raise ValueError('duplicate alias')
    if len(set(p['engines'])) != len(p['engines']):
        raise ValueError('duplicate engine')
    if not os.access(local_file(sdk, p['adapter']), os.X_OK):
        raise ValueError('adapter not executable')
    command = p['deployment']['command']
    if (not isinstance(command, list) or not command or
            not all(isinstance(token, str) and IDENTIFIER.fullmatch(token) for token in command) or
            not os.access(local_file(sdk, command[0]), os.X_OK)):
        raise ValueError('invalid deployment command')
    namespace = p['namespace']
    if (not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', namespace['environment']) or
            not re.fullmatch(r'/[a-z][a-z0-9_]{0,47}_', namespace['prefix'])):
        raise ValueError('invalid relay namespace')
    local_file(sdk, p['model'])
    catalog = load(local_file(sdk, signals['catalog']))[signals['group']]
    if not isinstance(catalog, dict) or not all(isinstance(catalog.get(k), dict) for k in ('inputs', 'outputs')):
        raise ValueError('invalid signals')
    limits = p['limits']
    if not isinstance(limits, dict) or not all(type(v) in (int, float) and math.isfinite(v) and v > 0
                                              for v in limits.values()):
        raise ValueError('invalid limits')
    if type(limits['max_parallel']) is not int or limits.get('goal_max_m', math.inf) <= limits.get('goal_min_m', 0):
        raise ValueError('invalid parallel or goal limits')
    overrides = p.get('parallel_by_engine', {})
    if not isinstance(overrides, dict) or not all(k in p['engines'] and type(v) is int and v > 0
                                                  for k, v in overrides.items()):
        raise ValueError('invalid parallel_by_engine')
    return p


def profiles(sdk=SDK, *, skip_invalid=False):
    registry = {}
    paths = sorted((sdk/'robot').glob('*/robot.yaml'))
    reserved = {path.parent.name for path in paths}
    for path in paths:
        try:
            p = validate_profile(sdk, path)
            if reserved.intersection(p.get('aliases', [])):
                raise ValueError('alias conflicts with a robot name')
        except (KeyError, TypeError, ValueError, OSError, OverflowError, RuntimeError) as exc:
            message = f'Invalid profile: {path}: {exc}'
            if not skip_invalid:
                raise ValueError(message) from exc
            print(message, file=sys.stderr)
            continue
        for key in (p['name'], *p.get('aliases', [])):
            if key in registry:
                raise ValueError(f'Duplicate robot: {key}')
            registry[key] = p
    if not registry:
        raise ValueError('No valid robot profiles')
    return registry


def profile_for(key):
    registry = profiles(skip_invalid=True)
    if key not in registry:
        raise ValueError(f'Unknown robot: {key}. Run robot list')
    return registry[key]


def native_target(profile, simulation=False):
    build = profile['build']
    if simulation:
        return [build['simulation']]
    target = [build['device']]
    if build['device'] == 'android':
        abi = {'armv7': 'armeabi-v7a', 'aarch64': 'arm64-v8a'}.get(build['architecture'])
        if not abi:
            raise ValueError('Unsupported Android architecture')
        target.extend(['--abi', abi])
    elif (build['device'], build['architecture']) != ('yocto', 'aarch64'):
        raise ValueError('Unsupported Native target')
    return target


def check_build(key, target, abi, role):
    p = profile_for(key)
    if role == 'relay':
        if target != p['build']['relay']:
            raise ValueError('Relay target does not match profile')
    else:
        device = native_target(p)
        if key != p['adapter'] or (target != p['build']['simulation'] and
                (target != device[0] or (len(device) > 1 and abi != device[2]))):
            raise ValueError('Native target or ABI does not match profile')


def check_options(profile, args):
    options = {}
    for i, arg in enumerate(args):
        name, sep, value = arg.partition('=')
        if name in ('--engine', '--parallel'):
            if name in options:
                raise ValueError(f'Duplicate option: {name}')
            options[name] = value if sep else next(iter(args[i+1:]), '')
    engine = options.get('--engine')
    if engine is not None and engine not in profile['engines']:
        raise ValueError(f"Available engines: {profile['engines']}")
    if '--parallel' not in options:
        return
    if engine is None and args[0] == 'train' and len(args) > 1 and IDENTIFIER.fullmatch(args[1]):
        import robot_config
        engine = robot_config.read(profile['adapter']).get('train.engine')
        path = robot_config.WORK/profile['name']/'training'/args[1]/'training.json'
        if not engine and path.is_file():
            config = json.loads(path.read_text())
            if not isinstance(config, dict):
                raise ValueError('Invalid training.json')
            engine = config.get('engine')
        if engine is not None and engine not in profile['engines']:
            raise ValueError('Invalid configured engine')
    maximum = profile.get('parallel_by_engine', {}).get(engine, profile['limits']['max_parallel'])
    if not re.fullmatch('[0-9]+', options['--parallel']) or not 1 <= int(options['--parallel']) <= maximum:
        raise ValueError(f'--parallel must be in 1..{maximum} for this robot profile')


class Management:
    """Project application lifecycle. A version query reads the installed revision from status."""
    def __init__(self, profile):
        self.profile = profile

    def command(self, operation, *args):
        if operation not in MANAGEMENT:
            raise ValueError('Unknown management operation')
        action = 'status' if operation == 'version' else operation
        adapter, *command = self.profile['deployment']['command']
        return [str(SDK/adapter), *command, action, *args]

    def request(self, operation, *args):
        result = subprocess.run(self.command(operation, *args), text=True, capture_output=True)
        response = dict(api_version=1, robot=self.profile['name'], operation=operation,
                        ok=result.returncode == 0, exit_code=result.returncode)
        if result.returncode:
            response['error'] = result.stderr.strip() or result.stdout.strip()
            return response
        if operation != 'version':
            response['output'] = result.stdout
        if operation in ('status', 'version'):
            revision = re.search(r'(?:^|\s)revision=([a-zA-Z0-9._-]+)(?=\s|$)', result.stdout)
            if revision:
                value = revision[1]
                response['revision'] = int(value) if value.isdecimal() else value
            elif operation == 'version':
                response.update(ok=False, exit_code=1, error='Installed revision unavailable')
            if operation == 'status':
                state = re.search(r'(?:^ActiveState=|^[a-z][a-z0-9_-]* )(active|inactive|failed|activating|deactivating)\b',
                                  result.stdout, re.MULTILINE)
                response['state'] = state[1] if state else None
        return response


def application(profile, key):
    """Resolve an io.yaml application, or export the exact requested training result."""
    if not IDENTIFIER.fullmatch(key):
        raise ValueError('Invalid application name')
    base = Path('/robo-dev-env') if SDK == Path('/sdk') else SDK.parent
    root = base/'workspace'/profile['name']
    app = root/'app'/key
    if app.is_dir() and (root/'training'/key).exists():
        raise ValueError('Ambiguous project name')
    if not app.exists():
        result = root/'results/training'/key
        if len(key) > 45 or not (result/'manifest.json').is_file():
            raise ValueError('Expected an io.yaml app or a completed training project')
        app = root/'app'/(key+'-app')
        if not app.exists():
            subprocess.run([SDK/profile['adapter'], 'project', 'new', app.name, '--from', key],
                           check=True, stdout=sys.stderr)
        meta = json.loads((app/'model.json').read_text())
        manifest = json.loads((result/'manifest.json').read_text())
        digest = hashlib.sha256((result/'model.onnx').read_bytes()).hexdigest()
        if (meta.get('training') != key or meta.get('onnx_sha256') != digest
                or manifest['files'].get('model.onnx') != digest):
            raise ValueError('Generated app and training result do not match')
    if app.is_symlink() or not (app/'io.yaml').is_file():
        raise ValueError('Expected an io.yaml application')
    return app


def main(argv):
    registry = profiles(skip_invalid=True)
    if argv == ['list', '--names']:
        print(*registry)
        return 0
    if not argv or argv[0] in ('list', '-h', '--help'):
        if argv != ['list']:
            print('robot list | robot NAME describe|signals|project|train|workflow|sim|build|native-test|relay-build|deploy|verify|review')
            print('robot NAME app deploy|start|stop|logs|version|status|check|remove APP [--sim] [--json]')
        for key, profile in registry.items():
            if key == profile['name']:
                print(key, ','.join(profile['engines']), profile['build']['architecture'],
                      profile['deployment']['transport'])
        return 0
    key, *args = argv
    if key not in registry:
        raise ValueError('Unknown robot. Run robot list')
    profile = registry[key]
    action = args[0] if args else '--help'
    if action == 'adapter':
        print(profile['adapter'])
        return 0
    if action in ('describe', 'signals'):
        data = profile
        if action == 'signals':
            signals = profile['signals']
            data = load(local_file(SDK, signals['catalog']))[signals['group']]
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    if action in ('native-test', 'build', 'relay-build'):
        if len(args) < 2 or args[1] in ('-h', '--help'):
            print('robot NAME build APP [--backend native|zenoh] [--sim] | native-test APP [--sil-only | --firmware DIR] | relay-build APP [--sim]')
            return 0 if len(args) > 1 else 2
        folder = application(profile, args[1])
        if action == 'build':
            command = [str(SDK/profile['adapter']), 'project', 'build', folder.name, *args[2:]]
        elif action == 'relay-build':
            if args[2:] not in ([], ['--sim']):
                raise ValueError('Expected relay-build APP [--sim]')
            target = profile['build']['simulation' if args[2:] else 'relay']
            command = [str(SDK/'robot/relay/build'), str(folder/'io.yaml'), '--robot', profile['name'], '--target', target]
        else:
            tool = SDK/'tools/native-self-test'
            command = [str(tool), profile['name'], str(folder), *args[2:]]
        os.execv(command[0], command)
    if action == 'app':
        if len(args) < 2:
            raise ValueError('robot NAME app OPERATION [APP] [--sim]')
        if '--json' in args[2:] or args[1] == 'version':
            response = Management(profile).request(args[1], *(a for a in args[2:] if a != '--json'))
            if '--json' in args[2:]:
                print(json.dumps(response, ensure_ascii=False))
            elif response['ok']:
                print(f"revision={response['revision']}")
            else:
                print(response['error'], file=sys.stderr)
            return response['exit_code']
        command = Management(profile).command(*args[1:])
    elif action == 'deploy':
        if len(args) < 2 or not IDENTIFIER.fullmatch(args[1]):
            raise ValueError('robot NAME deploy APP [--sim]')
        command = Management(profile).command('deploy', application(profile, args[1]).name, *args[2:])
    elif action in MANAGEMENT:
        command = Management(profile).command(*args)
    else:
        if action in ('workflow', 'train', 'sim', 'play', 'evaluate'):
            check_options(profile, args)
        command = [str(SDK/profile['adapter']), *(args or ['--help'])]
    os.execv(command[0], command)


if __name__ == '__main__':
    try:
        if sys.argv[1:2] == ['--check-build']:
            check_build(*sys.argv[2:])
        else:
            sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError, TypeError) as error:
        sys.exit(str(error))
