"""The ball-follow networks (training/ball-follow/image_actor.py) and the example's node code: full colour image
input, gradients to the convolution kernels, the deployed forms that the nodes run (vision.onnx, plan.onnx), the
floor check shared by training and the plan node, and plain rclcpp in the example."""
from pathlib import Path
import sys

import pytest

torch=pytest.importorskip("torch")
SDK=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(SDK/"training/ball-follow"),str(SDK/"tools"),str(SDK/"policy")]
import visual
from image_actor import Plan, PlanModel, Vision, VisionModel, commands, pixels
visual.torch=torch


def test_yuy2_vision_detection():
    torch.manual_seed(43)
    z=torch.zeros(3)
    frame=visual.camera(z+.75,z,z,z,z,torch.tensor([[225,35,35],[30,55,225],[125,125,125]]))
    assert frame.shape==(3,360,1280) and frame.dtype==torch.uint8
    with pytest.raises(ValueError):
        pixels(frame[:,:,:640])
    vision=Vision()
    detection=vision(frame)
    assert detection.shape==(3,7)
    # every output (score, centre, size, colour) depends on the first convolution
    for i in range(7):
        grad,=torch.autograd.grad(detection[:,i].sum(),vision.cnn[0].weight,retain_graph=True)
        assert torch.isfinite(grad).all() and grad.abs().max()>0, i


def test_camera_input_all_pixels():
    frame=torch.full((1,360,1280),128,dtype=torch.uint8)
    baseline=pixels(frame)
    for pos in range(4):
        changed=frame.clone()
        changed[0,-1,-4+pos]=255
        assert (pixels(changed)!=baseline).sum()==1


def test_pitch_projection():
    z=torch.zeros(1)
    def center(pitch):
        _,mask=visual.camera(z+.75,z,z-.05,z,z+pitch,torch.tensor([[20,50,220]]),labels=True)
        return mask.nonzero()[:,1].float().mean()
    assert center(0)>180
    assert abs(center(.06)-180)<abs(center(0)-180)


def test_plan_is_mirror_equivariant():
    torch.manual_seed(1)
    plan=Plan()
    inputs=torch.randn(12,9)
    mirror=inputs*torch.tensor([1.,-1.,1.,1.,1.,1.,1.,-1.,1.])
    with torch.no_grad():
        torch.testing.assert_close(plan(mirror),plan(inputs)*torch.tensor([1.,-1.,-1.,1.,1.,1.,1.]))


def test_deployed_forms_are_what_the_nodes_publish():
    # VisionModel: [action, x, y, size, r, g, b] with action 0 (ADD) for a seen ball, 1 (REMOVE) otherwise.
    # PlanModel: the ImageMarker fields and the gimbal angles in, commands out; nothing moves without a ball.
    torch.manual_seed(2)
    vision=Vision()
    frames=torch.randint(0,255,(4,360,1280),dtype=torch.uint8)
    with torch.no_grad():
        detection=vision(frames)
        out=VisionModel(vision)(frames)
    torch.testing.assert_close(out[:,0],(detection[:,0]<=0).float())
    torch.testing.assert_close(out[:,1:],detection[:,1:])
    plan=Plan()
    raw=torch.tensor([[0,480,200,40,.9,.1,.1,.2,.3],[1,480,200,40,.9,.1,.1,.2,.3]])
    with torch.no_grad():
        c=PlanModel(plan)(raw)
        expected=commands(plan(Plan.inputs(torch.tensor([True,False]),raw[:,1],raw[:,2],raw[:,3],raw[:,4:7],
                                           raw[:,7],raw[:,8])))
    torch.testing.assert_close(c[0],expected[0])
    assert c[1,:4].abs().max()==0
    torch.testing.assert_close(c[1,4:],expected[1,4:])


def test_deployed_networks_convert_with_onnx2c(tmp_path):
    # Both networks as the gate exports them, converted by onnx2c (the path of s1 project new) and run through
    # model::forward: the same outputs as PyTorch. The gate does this with the trained weights.
    import shutil
    import warnings
    import numpy as np
    import ball_pair
    import onnx_c
    if not shutil.which('c++'):
        pytest.skip('c++ がありません')
    torch.manual_seed(4)
    warnings.filterwarnings('ignore')
    vision,plan=VisionModel(Vision()).eval(),PlanModel(Plan()).eval()
    frames=visual.camera(torch.zeros(2)+.8,torch.tensor([-.1,.1]),torch.zeros(2)-.15,torch.zeros(2),torch.zeros(2)+.2,
                         torch.tensor([[225,35,35],[30,55,225]]))
    raw=torch.tensor([[0,480,200,40,.9,.1,.1,.2,.3],[1,100,300,90,.1,.9,.1,-.4,.1]])
    for name,model,example,inputs in (('vision',vision,frames[:1],frames),('plan',plan,raw[:1],raw)):
        torch.onnx.export(model,(example,),str(tmp_path/f'{name}.onnx'),input_names=['x'],output_names=['y'],
                          opset_version=17,dynamic_axes={'x':{0:'batch'},'y':{0:'batch'}},dynamo=False)
        (tmp_path/name).mkdir()
        run=onnx_c.library(*ball_pair.model_code(tmp_path/f'{name}.onnx',name),tmp_path/name)
        x=np.ascontiguousarray(inputs.numpy())
        y=np.empty((len(x),7),dtype=np.float32)
        run(x.ctypes.data,y.ctypes.data,len(x))
        with torch.no_grad():
            expected=model(inputs).numpy()
        np.testing.assert_allclose(y,expected,atol=.05 if name=='vision' else 2e-3,rtol=1e-4)


def test_mirrored_kernels_give_a_mirrored_attention():
    # mirror_ makes the recognition kernels left/right symmetric: a mirrored image gives a mirrored attention
    # map, so a symmetric ball has no learned sideways offset (run checks the centre within 12 px).
    from image_actor import mirror_
    torch.manual_seed(3)
    vision=Vision()
    image=torch.rand(1,3,45,80)
    def attention(x):
        return vision.attention(vision.cnn[:4](x))
    with torch.no_grad():
        assert not torch.allclose(attention(image.flip(-1)),attention(image).flip(-1),atol=1e-5)
        mirror_(vision)
        torch.testing.assert_close(attention(image.flip(-1)),attention(image).flip(-1),atol=1e-5,rtol=1e-5)
        for layer in (vision.cnn[2],vision.context[0],vision.context[2]):
            torch.testing.assert_close(layer.weight,layer.weight.flip(-1))


def test_example_nodes_are_plain_rclcpp_programs():
    # The ball example is one project with two nodes, each a complete program with its own main.cpp.
    example=SDK/'examples/s1-ball-follow'
    import json
    assert json.loads((example/'project.json').read_text())['nodes']==['vision','plan']
    for node in ('vision','plan'):
        main=(example/node/'main.cpp').read_text()
        assert 'std::make_shared<App>' in main and 'rclcpp::spin' in main
    own={p.name:p.read_text() for node in ('vision','plan') for p in (example/node).glob('*.hpp')
         if p.name not in ('node.hpp','app.hpp')}
    assert set(own)=={'vision.hpp','plan.hpp','floor.hpp'}
    source=''.join(own.values())
    # rclcpp and the C++ library only: no transport, no LWRCL call, and nothing that depends on the
    # backend or the platform. The same sources and io.yaml build for Native and for Zenoh.
    every=source+''.join((example/node/name).read_text() for node in ('vision','plan')
                         for name in ('node.hpp','app.hpp','main.cpp','io.yaml'))
    for other in ('lwrcl::','LWRCL_','ZENOHCXX','__ANDROID__','sched_setaffinity','zenoh::','delivery_path',
                  'shm_open(','mmap(','socket(','borrow_loaned','arm_neon'):
        assert other not in every, other
    assert not backend_switches(every)
    assert 'required_backend' not in (example/'vision/project.json').read_text()
    # Plenty of comments for a first reader, in Japanese.
    for name,text in own.items():
        comments=sum(line.strip().startswith('//') for line in text.splitlines())
        assert comments>=10 and 'の' in text, name


def backend_switches(text):
    """Preprocessor lines that choose code by backend: #if/#ifdef/#elif on an LWRCL macro, defined(LWRCL...)."""
    import re
    return [line for line in text.splitlines()
            if re.match(r'\s*#\s*(if|ifdef|ifndef|elif|elifdef|elifndef)\b.*lwrcl', line, re.I)
            or re.search(r'defined\s*\(?\s*LWRCL', line, re.I) or re.search(r'__has_include\s*\(\s*[<"]lwrcl', line, re.I)]


def test_backend_switch_pattern():
    for bad in ('#if LWRCL_NATIVE_IPC', '  #  ifdef LWRCL', '#ifndef LWRCL_ZENOH', '#elif defined(LWRCL_X)',
                '#if defined LWRCL_X', 'bool x = defined(LWRCL);', '#if __has_include(<lwrcl/lwrcl.hpp>)'):
        assert backend_switches(bad), bad
    for good in ('#ifdef PAIR_DRIVE', '#if defined(__ARM_NEON)', '// LWRCL（rclcpp 互換の API）'):
        assert not backend_switches(good), good


def test_generated_example_code_is_plain_rclcpp(tmp_path):
    # What s1 project new --example ball-drive writes (sources, io.yaml, model.hpp, pair_model.hpp) and what
    # s1 project generate makes of it (node.hpp, app.hpp, policy.hpp, main.cpp, signals.cmake): no backend
    # switch, no LWRCL type.
    import shutil
    import app_io
    import ball_pair as pair
    import onnx_c
    for node in ('vision', 'plan'):
        folder = tmp_path/node
        shutil.copytree(SDK/'examples/s1-ball-follow'/node, folder)
        (folder/'io.yaml').write_text(pair.io_yaml(node == 'vision', 'gen', True))
        spec = pair.MODELS[node]
        (folder/'model.hpp').write_text(onnx_c.header(spec['inputs'] if node == 'plan' else ['x']*460800,
                                                      spec['outputs']))
        if node == 'plan':
            (folder/'pair_model.hpp').write_text(pair.model_hpp(True))
        app_io.generate_app(folder)
        for path in folder.iterdir():
            if path.is_file():
                text = path.read_text()
                assert not backend_switches(text), path
                for other in ('lwrcl::', 'LWRCL_'):
                    assert other not in text, (path, other)


def test_pair_rejects_different_encoder(tmp_path):
    import hashlib
    import json
    import ball_pair as pair
    optics=pair.optics_module()
    raw=json.dumps(dict(schema=optics.ENCODER_SCHEMA,optics=optics.OPTICS,weights={'cnn':[1]})).encode()
    (tmp_path/'vision.json').write_bytes(raw)
    digest=hashlib.sha256(raw).hexdigest()
    (tmp_path/'plan.json').write_text(json.dumps(dict(schema=optics.PLAN_SCHEMA,
        encoder_sha256=digest, weights={'net':[2]})))
    for name in ('vision.onnx','plan.onnx'):
        (tmp_path/name).write_bytes(b'stand-in')
    (tmp_path/pair.RECEIPT).write_text(json.dumps(pair.receipt(tmp_path)))
    assert pair.state(tmp_path)==digest
    (tmp_path/'vision.json').write_bytes(raw.replace(b'[1]',b'[3]'))
    with pytest.raises(ValueError, match='組になっていません.*train-plan'):
        pair.state(tmp_path)


def test_python_floor_check_matches_the_cpp(tmp_path):
    # visual.on_floor (training, vision_score) and floor.hpp on_floor (the plan node), compiled, agree on a grid
    # of detections: every row, the bottom-edge branch, above the horizon, non-finite values. Only points within
    # rounding of a limit (float32 in both, different libm) may differ.
    import itertools, shutil, subprocess
    import ball_pair
    if not shutil.which('c++'):
        pytest.skip('c++ がありません')
    (tmp_path/'pair_model.hpp').write_text(ball_pair.model_hpp(False))
    (tmp_path/'probe.cpp').write_text('''#include "floor.hpp"
#include <cstdio>
int main() {
    float u, v, w, tilt;
    while (std::scanf("%f %f %f %f", &u, &v, &w, &tilt) == 4) std::printf("%d\\n", on_floor(u, v, w, tilt));
}
''')
    subprocess.run(['c++','-std=c++17','-O2','-I'+str(tmp_path),'-I'+str(SDK/'examples/s1-ball-follow/plan'),
                    str(tmp_path/'probe.cpp'),'-o',str(tmp_path/'probe')],check=True)
    grid=list(itertools.product((0.,160.,320.,505.,639.),[*range(0,361,15),345.,350.,355.,359.],
                                (4.,12.,30.,46.,70.,90.,110.,125.,140.,160.,190.,215.,240.,300.,380.),
                                (-.3,0.,.1,.2,.2803,.349)))
    grid+=[(float('nan'),200.,40.,.2),(320.,float('nan'),40.,.2),(320.,200.,float('nan'),.2),(320.,200.,40.,float('nan'))]
    text=''.join(f'{u} {v} {w} {t}\n' for u,v,w,t in grid)
    cpp=subprocess.run([str(tmp_path/'probe')],input=text,capture_output=True,text=True,check=True).stdout.split()
    assert len(cpp)==len(grid)
    disagree=[]
    for (u,v,w,tilt),c in zip(grid,cpp):
        U,V,W=(torch.tensor([x],dtype=torch.float32) for x in (u,v,w))
        py=bool(visual.on_floor(U,V,W,tilt).item())
        if py==(c=='1'):
            continue
        expected=visual.floor_diameter(U,V,tilt).item()
        edge=visual.floor_diameter(U,torch.tensor([360.]),tilt)
        nearest=visual.floor_diameter(U,360+edge/2,tilt).item()
        limit=(visual.FLOOR_EDGE_RATIO*nearest if v+w/2>=352 else visual.FLOOR_SIZE_RATIO*expected)+visual.FLOOR_SIZE_SLACK
        if abs(w-limit)>.05 and expected>.5:
            disagree.append((u,v,w,tilt,py,c))
    assert not disagree, disagree[:10]
    accepted=sum(c=='1' for c in cpp)
    assert 0<accepted<len(grid)  # both outcomes are exercised


def test_floor_check_constants_match():
    # Training (visual.py) uses the plan node's floor check: same margins as floor.hpp, and the same expected
    # diameter (46.5 px for the ball 0.75 m ahead, centred; 0 at the horizon).
    import re
    import optics
    source=(SDK/'examples/s1-ball-follow/plan/floor.hpp').read_text()
    for name,value in (('floor_angle_margin',visual.FLOOR_ANGLE_MARGIN),('floor_size_ratio',visual.FLOOR_SIZE_RATIO),
                       ('floor_size_slack',visual.FLOOR_SIZE_SLACK),('floor_edge_ratio',visual.FLOOR_EDGE_RATIO)):
        assert float(re.search(rf'constexpr float {name} = ([0-9.]+)f;',source).group(1))==value, name
    t=torch.tensor
    assert abs(visual.floor_diameter(t([320.]),t([180.]),.2803,0).item()-optics.STOP_DIAMETER)<1
    assert visual.floor_diameter(t([320.]),t([180.]),0.,0).item()==0


def test_floor_overlay_follows_the_camera():
    # The textured floor of the vision training: below the horizon only, nothing when off, in [0, 1].
    import math
    from backgrounds import floor_overlay
    import optics
    torch.manual_seed(5)
    alpha,colour=floor_overlay(64,45,80,'cpu',p=1.)
    assert alpha.shape==(64,1,45,80) and colour.shape==(64,3,45,80)
    assert alpha.min()>=0 and alpha.max()<=1 and torch.isfinite(colour).all()
    horizon=(180+optics.FOCAL*math.tan(optics.CAM_UPTILT))/8
    assert alpha[:,:,:int(horizon)-1-int(optics.TILT_DOWN*optics.FOCAL/8)].max()==0
    assert alpha[:,:,int(horizon)+1:].mean()>.5
    off,_=floor_overlay(8,45,80,'cpu',p=0.)
    assert off.max()==0


def test_failure_advice_never_repeats_the_settings_used(tmp_path):
    import json
    import subprocess
    advice=SDK/'training/ball-follow/advice.py'
    result=tmp_path/'mine'
    result.mkdir()
    for engine,seed,iterations,expect in (('isaac',43,96,'--engine isaac --seed 44'),
                                          ('mujoco',7,48,'--seed 8'),
                                          ('mujoco',43,24,'--seed 44 --iterations 48')):
        (result/'plan.json').write_text(json.dumps(dict(engine=engine,seed=seed,iterations=iterations,parallel=12)))
        out=subprocess.run([sys.executable,str(advice),str(result)],capture_output=True,text=True,check=True).stdout
        assert f'シード {seed}' in out and f'反復 {iterations}' in out and expect in out, out
        assert f'--seed {seed} ' not in out+' ' and f'--iterations {iterations} ' not in out+' ', out
        assert ('ACCEPT_EULA=Y' in out)==(engine=='isaac')


def test_ball_world_preserves_target_and_resets_clutter():
    # Exercise the real renderer without starting physics workers.
    from types import SimpleNamespace
    scene = visual.Scene.__new__(visual.Scene)
    scene.device, scene.n = 'cpu', 4
    scene.body = SimpleNamespace(place=lambda x, y, yaw: dict(x=x, y=y, yaw=yaw))
    original = scene.reset(43)
    ball, color = scene.ball.clone(), scene.color.clone()
    assert scene.background is not None and scene.muzzle is not None
    plain = scene.reset(43, ball_world=True)
    assert scene.background is None and scene.muzzle is None and scene.floor['on'].all()
    assert torch.equal(scene.ball, ball) and torch.equal(scene.color, color)
    assert not torch.equal(original, plain)
    assert torch.equal(scene.reset(43), original)


def test_refinement_background_and_foreground():
    import refine
    torch.manual_seed(137)
    frame, mask = refine.batch(24, 'cpu')
    assert frame.shape == (24, 3, 45, 80)
    assert torch.isfinite(frame).all()
    assert mask.shape == (24, 45, 80)
    assert mask.min() >= 0 and mask.max() <= 1
    assert 0 < (mask.sum((1, 2)) > 0).sum() < len(mask)


def test_calibration_only_fits_presence(monkeypatch):
    import refine
    model = Vision()
    # Use one batch of camera negatives and positives in the unit test.
    monkeypatch.setattr(refine, 'scenes', lambda model, device:
                        (model.encode(torch.zeros(2, 3, 45, 80)), torch.tensor([0., 1.])))
    weight = model.cnn[-1].weight.detach().clone()
    initial = [p.detach().clone() for p in model.presence.parameters()]
    refine.calibrate(model, 'cpu', 1, batches=1)
    assert torch.equal(model.cnn[-1].weight, 2 * weight)
    assert any(not torch.equal(a, b) for a, b in zip(initial, model.presence.parameters()))
    assert all(p.grad is None for p in model.cnn.parameters())


def test_fused_graph_dynamic_batch_and_gimbal():
    import fused
    torch.manual_seed(43)
    model = fused.Actor(Vision()).eval()
    # Exercise the positive path using an untrained encoder with a high
    # presence score. Include a tilt where a floor ball cannot be visible.
    with torch.no_grad():
        model.encoder.presence[-1].bias.fill_(10.)
        frames, joints, _ = fused.batch(6)
        joints[0, 1] = -.6
        graph = torch.jit.freeze(torch.jit.trace(model, (frames[:1], joints[:1])))
        actual = graph(frames, joints)
        assert actual.shape == (6, 7)
        assert torch.isfinite(actual).all()
        torch.testing.assert_close(actual, model(frames, joints))
        assert not actual[0].any()
        assert actual[1:].any()


def test_training_world_choices():
    import json
    from backgrounds import selected_worlds
    from types import SimpleNamespace
    scene = visual.Scene.__new__(visual.Scene)
    scene.device, scene.n = 'cpu', 2
    scene.body = SimpleNamespace(place=lambda x, y, yaw: dict(x=x, y=y, yaw=yaw))
    scene.reset(43, ball_world=True)
    initial = scene.ball.clone()
    worlds = selected_worlds('mixed')
    assert len(worlds) == 5
    frames = [scene.reset(43, world=w) for w in worlds]
    assert all(not torch.equal(a, b) for i, a in enumerate(frames) for b in frames[:i])
    assert torch.equal(scene.ball, initial)
    gym = (SDK/'training/ball-follow/worlds/gym.json').read_text()
    assert visual.vision_backgrounds(gym, 'cpu').shape[0] == 4
    for invalid in (dict(name='../gym'), dict(name='mixed'), dict(lines={}), dict(floor=[300,0,0]),
                    dict(panels=[[0,0,2,2,[0,0,0]]])):
        with pytest.raises(ValueError):
            selected_worlds(json.dumps(json.loads(gym) | invalid))
