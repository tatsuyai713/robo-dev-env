"""Generate independently trained S1 vision and planner apps."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

import yaml
HERE=Path(__file__).resolve().parent
SDK=HERE.parents[1]
ROOT=SDK.parent if SDK!=Path("/sdk") else Path("/robo-dev-env")

WORK=ROOT/'workspace/s1'
S1=SDK/'s1'


def state(folder):
    raw=(folder/'vision.json').read_bytes()
    vision=json.loads(raw)
    plan=json.loads((folder/'plan.json').read_text())
    if (vision['schema']!='s1-ball-encoder-20-v1' or plan['schema']!='s1-ball-plan-20-v1'
        or hashlib.sha256(raw).hexdigest()!=plan['encoder_sha256']):
        raise ValueError('Incompatible vision and plan checkpoints')
    weights={**vision['weights'],**plan['weights']}
    if weights!=json.loads((folder/'visual.json').read_text())['weights']:
        raise ValueError('Split weights differ from SIM checkpoint')
    return plan['encoder_sha256']


def project(*args):
    return subprocess.check_output([S1,'project',*args],text=True,cwd=ROOT).strip()


def put(path,marker,body):
    text=path.read_text()
    anchor='// USER CODE BEGIN '+marker+'\n'
    if text.count(anchor)!=1:
        raise ValueError(f'Unexpected generated section {marker}: {path}')
    path.write_text(text.replace(anchor,anchor+body+'\n'))


def emit(folder,name,backend,vision,model,seconds=0):
    role='vision' if vision else 'plan'
    native=backend=='native'
    app=WORK/'app'/name
    if app.exists():
        raise FileExistsError(app)
    project('new',name)
    inputs=({'camera_yuy2':'/camera/image_yuy2'} if native else {}) if vision else {'joints':'/joint_states'}
    outputs={}
    if seconds:
        outputs={'led_color':'/leds/color'}
        outputs.update({'follow_rates':'/local/follow_rates'} if native else
                       {'cmd_vel':'/cmd_vel','gimbal':'/cmd_gimbal'})
    if native:
        # The features travel vision relay -> Zenoh -> plan relay (see pair/channel.hpp).
        (outputs if vision else inputs)['pair_features']='/local/pair_features'
    io=dict(robot='s1',inputs=inputs,outputs=outputs,timers={} if vision else {'control':20})
    if native:
        io['relay']={'zenoh_to_native':list(inputs)}
        if outputs:
            io['relay']['native_to_zenoh']=list(outputs)
    (app/'io.yaml').write_text(yaml.safe_dump(io,sort_keys=False))
    project('generate',name)
    for path in [HERE/'follow.hpp',HERE/'pair/channel.hpp',HERE/'pair'/f'{role}.hpp']:
        shutil.copy(path,app)
    if not vision:
        shutil.copy(HERE/'tracker.hpp',app)
    data=json.loads((folder/f'{role}.json').read_text())
    import numpy as np
    with (app/'actor.hpp').open('w') as f:
        print('#pragma once\nnamespace actor {',file=f)
        if vision:
            print('#define BALL_CONTEXT_CNN 1',file=f)
        for key,values in data['weights'].items():
            if key in ('gx','gy'):
                continue
            if not re.fullmatch(r'(cnn|context|head)\.[024]\.(weight|bias)',key):
                raise ValueError(key)
            w=np.asarray(values,dtype=np.float32)
            if not np.isfinite(w).all():
                raise ValueError(key)
            if w.ndim==4:
                w=w.transpose(2,3,1,0)
            print('constexpr float '+key.replace('.','_')+'[]={'+','.join(float(v).hex()+'f' for v in w.flat)+'};',file=f)
        print('}',file=f)
    defines=f'#define BALL_{role.upper()}_ONLY 1\n#define PAIR_MODEL 0x{model[:16]}ULL\n'
    if native:
        defines+='#define PAIR_NATIVE 1\n'
    if seconds:
        defines+=f'#define PAIR_DRIVE_SECONDS {seconds}\n'
    put(app/'node.hpp','includes',defines+f'#include "{role}.hpp"')
    if vision:
        put(app/'node.hpp','members','    std::unique_ptr<Vision> vision_;')
        put(app/'node.hpp','init','        vision_=std::make_unique<Vision>(*this);'+
            ('\n        on_camera_yuy2_=[this](const auto& frame){ vision_->image(frame); };' if native else ''))
    else:
        put(app/'node.hpp','members','    std::unique_ptr<duo::Channel> channel_;')
        init='        channel_=std::make_unique<duo::Channel>(*this);'
        if seconds:
            init='        if(!std::getenv("S1_ONESHOT") || std::strcmp(std::getenv("S1_ONESHOT"),"1")) throw std::runtime_error("Temporary motion session required");\n'+init
        put(app/'node.hpp','init',init)
        put(app/'app.hpp','control','    plan_step(*this,*channel_);')
    with (app/'CMakeLists.txt').open('a') as f:
        print('target_include_directories(s1_app PRIVATE /lwrcl-api)',file=f)
        print('if(ANDROID AND CMAKE_ANDROID_ARCH_ABI STREQUAL "armeabi-v7a")\n  target_compile_options(s1_app PRIVATE -mfpu=neon)\nendif()',file=f)
        if not native:
            print('target_link_libraries(s1_app PRIVATE sensor_msgs geometry_msgs)',file=f)
    spec=json.loads((app/'project.json').read_text())
    spec['required_backend']=backend
    (app/'project.json').write_text(json.dumps(spec,indent=2)+'\n')
    return app
