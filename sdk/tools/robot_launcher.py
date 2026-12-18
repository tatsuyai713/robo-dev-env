#!/usr/bin/env python3
"""Linux/Yocto launcher for trusted application bundles over local I/O or authenticated SSH."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import sys
import subprocess
import re
import tempfile

import robot_units as units


def runtime(folder):
    return dict(PATH='/usr/bin:/bin', HOME=folder, LD_LIBRARY_PATH=folder+'/current/lib')


def write_bundle(upload, binary, libraries):
    files = [(f'bin/{binary.name}', binary), *((f'lib/{lib.name}', lib) for lib in libraries)]
    if any(not path.is_file() or path.is_symlink() for _, path in files):
        raise ValueError('Expected regular executable and library files')
    header = [(key, src.stat().st_size) for key, src in files]
    upload.write(json.dumps(header).encode()+b'\n')
    for _, src in files:
        with src.open('rb') as stream:
            while chunk := stream.read(65536):
                upload.write(chunk)


OPERATIONS = ('deploy', 'start', 'stop', 'restart', 'status', 'version', 'logs', 'remove', 'check', 'installed')


def remote(args):
    if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]*@[a-zA-Z0-9][a-zA-Z0-9_.-]*', args.ssh):
        raise ValueError('Expected USER@HOST')
    with tempfile.TemporaryFile() as upload:
        request = dict(api_version=1, operation=args.action, name=getattr(args, 'name', 'all'),
                       lines=getattr(args, 'n', 100))
        upload.write(json.dumps(request).encode()+b'\n')
        if args.action == 'deploy':
            write_bundle(upload, args.binary, args.lib)
        upload.seek(0)
        completed = subprocess.run(['ssh', '-T', '-oBatchMode=yes', '-oStrictHostKeyChecking=yes',
                                    args.ssh, '/usr/local/bin/robot-launcher', 'stdio'],
                                   stdin=upload, stdout=subprocess.PIPE, timeout=120, check=True)
        response = json.loads(completed.stdout)
        if response.get('api_version') != 1 or response.get('operation') != args.action:
            raise ValueError('Invalid launcher response')
        return response['output']


def read_request(args, stream):
    header = stream.readline(4097)
    if len(header) > 4096 or not header.endswith(b'\n'):
        raise ValueError('Invalid launcher request')
    request = json.loads(header)
    if not isinstance(request, dict) or request.get('api_version') != 1 or request.get('operation') not in OPERATIONS:
        raise ValueError('Unsupported operation or version')
    args.action, args.name, args.n = request['operation'], request.get('name'), request.get('lines', 100)
    if type(args.n) is not int or not 1 <= args.n <= 500 or not isinstance(args.name, str):
        raise ValueError('Invalid request parameters')


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.home()/'.local/share/robot/units')
    sub = parser.add_subparsers(dest='action', required=True)
    parser.add_argument('--ssh', metavar='USER@HOST')
    sub.add_parser('stdio')
    for op in OPERATIONS:
        cmd = sub.add_parser(op)
        if op != 'installed':
            cmd.add_argument('name')
        if op == 'deploy':
            cmd.add_argument('binary', type=Path)
            cmd.add_argument('--lib', action='append', default=[], type=Path)
        if op == 'logs':
            cmd.add_argument('-n', type=int, default=100, choices=range(1, 501), metavar='N')
    a = parser.parse_args(argv)
    wire = a.action == 'stdio'
    if wire:
        if a.ssh:
            parser.error('stdio cannot forward requests')
        read_request(a, sys.stdin.buffer)
    elif a.ssh:
        return remote(a)
    root = a.root.absolute()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o022:
        raise ValueError('Launcher root must be owned by the service account and not writable by others')
    with (root/'.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        action = 'status' if a.action == 'version' else a.action
        if action in ('start', 'restart'):
            units.service(str(root), 'check', a.name, runtime=runtime)
        if action == 'deploy' and not wire:
            with tempfile.TemporaryFile() as upload:
                write_bundle(upload, a.binary, a.lib)
                upload.seek(0)
                output = units.service(str(root), action, a.name, upload=upload, runtime=runtime)
        else:
            output = units.service(str(root), action, getattr(a, 'name', 'all'), runtime=runtime,
                                   upload=sys.stdin.buffer if action == 'deploy' else None, lines=getattr(a, 'n', 100))
        if a.action == 'version':
            output = 'revision='+str(units.registration(str(root/a.name))['version'])
        if wire:
            return json.dumps(dict(api_version=1, operation=a.action, output=output))
        return output


if __name__ == '__main__':
    try:
        print(main(sys.argv[1:]))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f'robot-launcher: {error}')
