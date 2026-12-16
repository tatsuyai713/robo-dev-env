"""Goal-policy arguments shared by SIL validation and temporary app sessions."""
import fcntl
import json
import math

import project_io


def goal(args):
    x = .2 if args.x is None else args.x
    y = .1 if args.y is None else args.y
    if not .05 < math.hypot(x,y) <= .30:
        raise ValueError('choose a relative goal between 5 cm (exclusive) and 30 cm')
    return x, y


def sil_options(args, receipt, report):
    x, y = goal(args)
    options = ['--x',str(x),'--y',str(y),'--report',report]
    remap = {}
    for key, original in project_io.bindings(project_io.DEFAULT).items():
        topic = receipt['topics'][key]
        if topic != original:
            remap[original] = topic
            options.extend(['--remap', f'/sim{original}:=/sim{topic}'])
    if receipt.get('adapters'):
        options.extend(['--adapters', json.dumps(receipt['adapters'])])
    return options, remap


def simulate(args, source, art, sessions):
    import workflow
    run = sessions/args.name
    run.mkdir(parents=True, exist_ok=True)
    with (art/'.s1-sim.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        receipt = project_io.session_options(source/'io.yaml')
        binary = workflow.build_sil(source, art/'s1-sim'/args.name, 's1_policy')
        receipt['binary_sha256'] = workflow.digest(binary)
        result = workflow.session(args,run,binary,receipt,temporary=True)
    print('SIM OK',run/result['session']/'report.json')
    return result
