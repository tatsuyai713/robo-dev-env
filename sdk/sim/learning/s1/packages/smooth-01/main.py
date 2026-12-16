"""Run the round trip in the selected namespace and record it."""
import argparse
import sys
import signal
import json
from pathlib import Path
import re
from model import Shuttle, train

parser=argparse.ArgumentParser()
parser.add_argument('mode',choices=['train','sim','bench'])
parser.add_argument('name')
parser.add_argument('--raised',action='store_true')
parser.add_argument('--live',action='store_true')
parser.add_argument('--no-camera',action='store_true',help='bench only: wheel telemetry without video')
args=parser.parse_args()
if args.no_camera and args.mode!='bench':
    parser.error('--no-camera is only available for bench')
if not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]{0,60}',args.name):
    parser.error('invalid run name')
import os
sdk=Path(os.environ['ROBOT_SDK_ROOT'])
work=Path('/robo-dev-env/workspace') if sdk == Path('/sdk') else sdk.parent/'workspace'
folder=work/'s1/results/training'/args.name
if args.mode=='train':
    train(folder)
    raise SystemExit

sys.path.insert(0,str(sdk/'tools'))
from s1_session import session
weights=json.loads((folder/'model.json').read_text())['weights']
policy=Shuttle(weights)
if not policy.smooth or not all(type(v) in (int,float) for v in weights):
    parser.error('Expected five smooth policy weights')
signal.signal(signal.SIGTERM,signal.default_int_handler)
session(args,Path(__file__).resolve().parent,weights)
