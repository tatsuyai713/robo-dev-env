"""The export gate of a ball-follow result (run): the two networks as the nodes run them (vision.onnx and plan.onnx,
converted by onnx2c into model.c with model.hpp, the same path as s1 project new) must agree with PyTorch and ONNX
and behave as intended on rendered and drawn images, together with the plan node's floor check (plan/floor.hpp).

  vision: one centred floor ball per colour is found with the right centre, size and colour; a grey ball, an empty
          frame, two balls and a ball cut by the side edge are not; floor balls pass the plan node's floor check,
          raised balls, wide objects at the bottom edge and (but for 5 %) frames without a ball do not
  plan:   approach a small ball, hold at the stopping size, back off a large one; turn the gimbal and the chassis
          towards the ball; the LED shows the ball's colour and is off without a ball
Usage: export.py RESULT TMP. Every failed check prints one Japanese NG line; the exit status is 1 if any failed.
run copies TMP/vision.onnx, TMP/plan.onnx and the receipt into the result folder only after this passes.""" 
import ctypes
import json
from pathlib import Path
import subprocess
import sys
import warnings
import numpy as np
import onnxruntime as ort
import torch
import visual
from image_actor import PALETTE, PlanModel, VisionModel

visual.torch = torch
sys.path.insert(0, str(visual.SDK/'tools'))
sys.path.insert(0, str(visual.SDK/'policy'))
import ball_pair  # noqa: E402  the same writer of model.c, model.hpp, pair_model.hpp and the receipt as s1 project new
import onnx_c  # noqa: E402  the converter of every inference app (model.c, model.hpp)
# The floor check is the example's plan/floor.hpp.
EXAMPLE = visual.SDK/'examples/s1-ball-follow'
torch.set_num_threads(2)
# The legacy TorchScript ONNX export (dynamo=False below) is used on purpose; its notice is not for the user.
warnings.filterwarnings('ignore', category=DeprecationWarning, module='torch.onnx')
warnings.filterwarnings('ignore', message='You are using the legacy TorchScript-based ONNX export')
result, tmp = map(Path, sys.argv[1:])
stale = ball_pair.stale_outputs()
if stale:
    # #include "pair_model.hpp" in floor.hpp would find these before the fresh export in tmp.
    sys.exit('例題のフォルダに、学習結果から書き出すファイルが残っています。古い重みで確認してしまうので、削除してから実行してください: '
             + ' '.join(map(str, stale)))
# What run records once every check has passed: the sources as they are now, before the first check.
sources = {name: ball_pair.sha256(data) for name, data in ball_pair.read_sources().items()}
try:
    vision, plan = visual.load_vision(result, 'cpu'), visual.load_plan(result, 'cpu')
    record = visual.load_result(result, 'vision.json', visual.ENCODER_SCHEMA)
    paired = json.loads((result/'plan.json').read_text())
except ValueError as error:
    sys.exit(str(error))
import hashlib  # noqa: E402
if hashlib.sha256((result/'vision.json').read_bytes()).hexdigest() != paired.get('encoder_sha256'):
    sys.exit(f'NG: 認識（vision.json）と計画（plan.json）が組になっていません。計画を学習し直してください: '
             f'bash sdk/training/ball-follow/sim.sh train-plan {result.name} --engine mujoco')
failures = []


def ng(text):
    failures.append(text)
    print('NG: '+text, flush=True)


# The two networks as the nodes run them: vision.onnx and plan.onnx, converted by onnx2c into model.c with model.hpp
# (ball_pair.model_code, as s1 project new), compiled with -O3 and called through model::forward.
vision_model, plan_model = VisionModel(vision).eval(), PlanModel(plan).eval()
example = torch.full((1, 360, 1280), 128, dtype=torch.uint8)
torch.onnx.export(vision_model, (example,), str(tmp/'vision.onnx'), input_names=['yuy2'], output_names=['detection'],
                  opset_version=17, dynamic_axes={'yuy2': {0: 'batch'}, 'detection': {0: 'batch'}}, dynamo=False)
torch.onnx.export(plan_model, (torch.zeros(1, 9),), str(tmp/'plan.onnx'), input_names=['inputs'],
                  output_names=['commands'], opset_version=17,
                  dynamic_axes={'inputs': {0: 'batch'}, 'commands': {0: 'batch'}}, dynamo=False)
compiled = {}
for node in ('vision', 'plan'):
    (tmp/node).mkdir()
    try:
        compiled[node] = onnx_c.library(*ball_pair.model_code(tmp/f'{node}.onnx', node), tmp/node)
    except ValueError as error:
        sys.exit(f'NG: {node}.onnx を onnx2c で C に変換できません: {error}')
(tmp/'pair_model.hpp').write_text(ball_pair.model_hpp(False, record['optics']))
subprocess.run(['c++', '-std=c++17', '-O2', '-shared', '-fPIC', '-I'+str(tmp), '-I'+str(EXAMPLE/'plan'),
                str(visual.HERE/'gate.cpp'), '-o', str(tmp/'gate.so')], check=True)
lib = ctypes.CDLL(str(tmp/'gate.so'))
lib.floor_check.argtypes = [ctypes.c_float]*4


def c_vision(frames):
    """model.c of the vision node on YUY2 frames [N,360,1280]: [action, x, y, size, r, g, b] per frame."""
    frames = np.ascontiguousarray(frames.numpy() if torch.is_tensor(frames) else frames, dtype=np.uint8)
    out = np.empty((len(frames), 7), dtype=np.float32)
    compiled['vision'](frames.ctypes.data, out.ctypes.data, len(frames))
    return out


def c_plan(raw):
    """model.c of the plan node on [action, x, y, size, r, g, b, pan, tilt] rows: [forward, turn, yaw, pitch, r, g, b]."""
    raw = np.ascontiguousarray(raw, dtype=np.float32)
    out = np.empty((len(raw), 7), dtype=np.float32)
    compiled['plan'](raw.ctypes.data, out.ctypes.data, len(raw))
    return out


def seen(det):
    return det[:, 0] < .5  # action 0 (ADD): one ball seen


def c_seen(det, tilt):
    return [bool(s) and bool(lib.floor_check(float(d[1]), float(d[2]), float(d[3]), float(t)))
            for s, d, t in zip(seen(det), det, tilt)]


palette = torch.tensor(PALETTE)
z = torch.zeros(6)
floor = z+visual.BALL_RADIUS-visual.PAN_HEIGHT
from backgrounds import backdrop, floors, muzzles  # noqa: E402
g = torch.Generator().manual_seed(20261219)

# 1. One centred floor ball per colour at 0.75 m (the stopping distance), the gimbal aimed at it, on a textured
#    floor: found, centre within 12 px of the rendered ball's, size within 25 % of its diameter, colour within 45.
tilt75 = visual.aim(.75)[0]
ground = floors(6, 'cpu', g, p=1.)
ground['x0'], ground['y0'] = z, z
centred, mask = visual.camera(z+.75, z, floor, z, z+tilt75, palette, labels=True, floor=ground)
count = mask.sum((1, 2)).float()
truth = torch.stack(((mask.sum(1)*torch.arange(640)).sum(1)/count, (mask.sum(2)*torch.arange(360)).sum(1)/count,
                     (count*4/np.pi).sqrt()), 1).numpy()
det = c_vision(centred)
print('中央のボール（0.75 m、6 色）: 判定、中心（正解）、直径（正解）、色（正解）')
for d, t, c in zip(det, truth, palette.tolist()):
    print(f'  {"あり" if d[0] < .5 else "なし"}  ({d[1]:.0f}, {d[2]:.0f}) ({t[0]:.0f}, {t[1]:.0f})  {d[3]:.0f} ({t[2]:.0f})  '
          f'{np.rint(d[4:]*255).astype(int).tolist()} ({c})')
if not all(seen(det)):
    ng('止まる距離（0.75 m）の床の上の、画面中央のボールを見つけませんでした（上の表の「判定」）')
elif np.abs(det[:, 1:3]-truth[:, :2]).max() >= 12:
    ng(f'ボールの中心が 12 画素以上ずれました（最大 {np.abs(det[:, 1:3]-truth[:, :2]).max():.0f} 画素）')
if (np.abs(det[:, 3]-truth[:, 2])/truth[:, 2]).max() > .25:
    ng(f'ボールの直径が 25 % より大きくずれました（最大 {100*(np.abs(det[:, 3]-truth[:, 2])/truth[:, 2]).max():.0f} %）')
colour_error = np.abs(det[:, 4:]*255-palette.numpy()).max()
if colour_error > 45:
    ng(f'ボールの色が 45 より大きくずれました（最大 {colour_error:.0f}。0〜255 の尺度）')

# 2. Floor balls 0.5-1.4 m of six colours are found, a grey ball is not (no colour, not a target); the same
#    frames, a backdrop frame and an empty one are also used for the PyTorch / ONNX / C++ agreement.
x = torch.linspace(.5, 1.4, 6)
tilt = torch.tensor([min(visual.aim(d)[0], visual.TILT_DOWN) for d in x.tolist()])
frames = visual.camera(x, torch.linspace(-.1, .1, 6), floor, z, tilt, palette)
frames = torch.cat([frames, visual.camera(z+.75, z, floor, z, tilt, palette*0+125)[:1]])
bg = backdrop(6, 'cpu', 742015)
mixed = visual.camera(z+.85, torch.linspace(-.12, .12, 6), floor, z, z+visual.aim(.85)[0], palette, background=bg)
grey = torch.full((1, 360, 1280), 128, dtype=torch.uint8)
frames = torch.cat([frames, mixed, grey, centred])
found = seen(c_vision(frames))
if found[:7].tolist() != [True]*6+[False]:
    ng('床の上の 6 色のボール（0.5〜1.4 m）を見つけないか、灰色のボールをボールとしました'
       f'（判定 {["あり" if f else "なし" for f in found[:7]]}、正解は 6 個「あり」、最後の灰色だけ「なし」）')
if found[13]:
    ng('何も写っていない灰色の画像で、ボールが見えていると答えました')


# 3. Drawn discs on grey (test pattern): two discs and a disc cut by the left edge are not one ball.
def disc_frame(*centres):
    frame = torch.full((360, 1280), 128, dtype=torch.uint8)
    yy, xx = torch.meshgrid(torch.arange(360), torch.arange(0, 640, 2), indexing='ij')
    for cx, cy in centres:
        inside = (yy-cy).square()+(xx-cx).square() <= 32*32
        frame[:, 1::4][inside] = 190
        frame[:, 3::4][inside] = 80
    return frame[None]


drawn = torch.cat([disc_frame((320, 180)), disc_frame((320, 180), (490, 180)), disc_frame((0, 120))])
d = c_vision(drawn)
if not d[0, 0] < .5 or abs(d[0, 1]-320) >= 12 or abs(d[0, 2]-180) >= 12:
    ng(f'灰色の画像の中央の円 1 個を、中央のボールと判断しませんでした（判定 {d[0, 0] < .5}、中心 {d[0, 1]:.0f}, {d[0, 2]:.0f}）')
if d[1, 0] < .5:
    ng('円が 2 個ある画像で、ボールが 1 個見えていると答えました（どちらを追うか決められない画像は「なし」）')
if d[2, 0] < .5:
    ng('画面の左端で切れた円を、ボールと判断しました（端の物体を追うおそれ）')

# 3b. No ball: backdrops (walls, coloured shapes) over a textured floor, the muzzle in half of them, the gimbal
#     level to 20 deg down. The vision network alone answers 'seen' on many of these (coloured shapes); after the
#     plan node's floor check at most 5 % may remain.
empty = 0
for k, pitch in enumerate((0., .1, .2, visual.TILT_DOWN, 0., .2)):
    zz = torch.zeros(48)
    ground = floors(48, 'cpu', g, p=1.)
    ground['x0'], ground['y0'] = zz, zz
    images = visual.camera(zz-1, zz, zz, zz, zz+pitch, zz[:, None].expand(-1, 3), background=backdrop(48, 'cpu', 5000+k),
                           floor=ground, muzzle=muzzles(48, 'cpu', g))
    empty += sum(c_seen(c_vision(images), [pitch]*48))
print(f'ボールのない画像（背景と床の模様）288 枚: 床の確認まで通った {empty} 枚')
if empty > 14:
    ng(f'ボールのない画像の {empty} 枚（288 枚中）で、床の上のボールが見えていると判断しました（14 枚まで）')

# 4. PyTorch / ONNX / C agreement of both networks: the frames above (vision) and random inputs (plan).
u = torch.rand(256, 9, generator=g)
raw_inputs = torch.stack(((u[:, 0] > .75).float(), 640*u[:, 1], 360*u[:, 2], 12+130*u[:, 3], u[:, 4], u[:, 5], u[:, 6],
                          1.8*(u[:, 7]-.5), -.6+.95*u[:, 8]), 1).float()
with torch.no_grad():
    torch_detection = vision_model(frames).numpy()
    torch_plan = plan_model(raw_inputs).numpy()
options = ort.SessionOptions()
options.intra_op_num_threads = 2
run = lambda name, feed: ort.InferenceSession(str(tmp/name), options, providers=['CPUExecutionProvider']).run(None, feed)[0]
# Tolerances: 2e-3 for the action, rates and colours; 0.05 px for the centre and size (the size takes a square root
# of a difference of float32 averages, which the backends round differently).
tolerance = {'認識': np.array([2e-3, .05, .05, .05, 2e-3, 2e-3, 2e-3]), '計画': np.full(7, 2e-3)}
agreed = True
for label, backend, ours, theirs in (('認識', 'C', torch_detection, c_vision(frames)),
                                     ('認識', 'ONNX', torch_detection, run('vision.onnx', {'yuy2': frames.numpy()})),
                                     ('計画', 'C', torch_plan, c_plan(raw_inputs.numpy())),
                                     ('計画', 'ONNX', torch_plan, run('plan.onnx', {'inputs': raw_inputs.numpy()}))):
    if not (np.abs(ours-theirs) <= tolerance[label]+1e-4*np.abs(ours)).all():
        agreed = False
        column = int(np.argmax((np.abs(ours-theirs)-tolerance[label]).max(0)))
        ng(f'{label}のネットワークの {backend} の計算が PyTorch と一致しません'
           f'（出力 {column} の差の最大 {np.abs(ours-theirs)[:, column].max():.5f}）')
if agreed:
    print('PyTorch / ONNX / C（onnx2c の model.c）が一致（認識: YUY2 uint8 [360,1280] → 検出 7 値、計画: 9 値 → 指令 7 値）')

# 5. Floor balls on a textured floor (the muzzle in half of them) must be found and pass the floor check
#    (C++ floor.hpp on the C++ detection); the same balls raised 0.45 m (a shelf, a table) must not pass.
groups = []
for level in (False, True):
    for dist in (.5, .6, .75, 1., 1.4, 1.8):
        if level and dist < visual.LEVEL_NEAR:
            continue  # training starts level only with the ball at least LEVEL_NEAR away (optics.py)
        groups.append((dist, 0. if level else min(visual.aim(dist)[0], visual.TILT_DOWN), 0.))
for dist in (1., 1.4, 1.8):
    groups.append((dist, 0., .45))
n = 24
rows = []
for dist, pitch, lift in groups:
    colours = palette.repeat(n//6, 1).float()
    side = torch.linspace(-.1, .1, n)*dist/.75
    ground = floors(n, 'cpu', g, p=1.)
    ground['x0'], ground['y0'] = torch.zeros(n), torch.zeros(n)
    images, inside = visual.camera(torch.full((n,), dist), side, torch.full((n,), visual.BALL_RADIUS-visual.PAN_HEIGHT+lift),
                                   torch.zeros(n), torch.full((n,), pitch), colours, labels=True, floor=ground,
                                   muzzle=muzzles(n, 'cpu', g))
    shown = (inside.sum((1, 2)) >= visual.VISIBLE_AREA).numpy()
    d = c_vision(images)
    passed = np.array(c_seen(d, [pitch]*n))
    rows.append((dist, pitch, lift, int(shown.sum()), int((seen(d) & shown).sum()), int((passed & shown).sum())))
print('床の確認（C++ の検出で）: 距離 m、ジンバル下向き deg、床からの高さ m、写った数、見つけた数、床の確認を通った数')
for dist, pitch, lift, shown, seen_, passed in rows:
    print(f'  {dist:.2f} m  {np.degrees(pitch):4.1f} deg  {lift:.2f} m  {shown:2d} {seen_:2d} {passed:2d}')
on = [r for r in rows if not r[2]]
raised = [r for r in rows if r[2]]
found_rate = sum(r[4] for r in on)/sum(r[3] for r in on)
accepted = sum(r[5] for r in on)/max(1, sum(r[4] for r in on))
false = sum(r[5] for r in raised)
print(f'床のボール: 見つけた {found_rate:.0%}、そのうち床の確認を通った {accepted:.0%}。浮いたボールで通ったもの {false} 個')
if found_rate < .85 or accepted < .9 or min(r[5]/max(1, r[4]) for r in on) < .6:
    ng('床の上のボールを見つけられないか、計画ノードの床の確認（floor.hpp の on_floor）を通りません')
if false:
    ng('床にない（0.45 m 浮かせた）ボールが、計画ノードの床の確認を通りました')


# 6. Wide objects of a ball colour touching the bottom edge (a box, a strip of tape, a bumper), gimbal level and
#    20 deg down: floor.hpp allows a detection cut by the bottom edge only up to the nearest floor ball at that
#    column (floor_edge_ratio). Whatever the network makes of them, none may pass.
def paint(image, x0, x1, y0, rgb):
    """A rectangle of colour rgb into one YUY2 frame [360, 1280] (BT.601 limited range, as visual.camera)."""
    r, gg, b = rgb
    y, cb, cr = 16+.257*r+.504*gg+.098*b, 128-.148*r-.291*gg+.439*b, 128+.439*r-.368*gg-.071*b
    x0 -= x0 % 2
    image[y0:, 2*x0:2*x1:2] = round(y)
    image[y0:, 2*x0+1:2*x1:4] = round(cb)
    image[y0:, 2*x0+3:2*x1:4] = round(cr)


wide = 24
passed = 0
for pitch in (0., visual.TILT_DOWN):
    ground = floors(wide, 'cpu', g, p=1.)
    ground['x0'], ground['y0'] = torch.zeros(wide), torch.zeros(wide)
    images = visual.camera(torch.full((wide,), -1.), torch.zeros(wide), torch.zeros(wide), torch.zeros(wide),
                           torch.full((wide,), pitch), palette.repeat(wide//6, 1).float(), floor=ground).clone()
    size = torch.rand(wide, 3, generator=g)
    for k, image in enumerate(images):
        width = int(260+140*size[k, 0])
        left = int((640-width)*size[k, 1])
        paint(image, left, left+width, int(360-30-60*size[k, 2]), palette[k % 6].tolist())
    passed += sum(c_seen(c_vision(images), [pitch]*wide))
print(f'画面の下の端にかかった横長の物体 {2*wide} 個: 床の確認を通った {passed} 個')
if passed:
    ng('画面の下の端にかかった横長の物体が、計画ノードの床の確認（floor.hpp の on_floor）を通りました')

# 7. The plan network (its model.c): distance from the size, direction from the position, LED from the colour.
stop = visual.STOP_DIAMETER


def ask(action=0, x=320, y=180, size=stop, rgb=(.88, .14, .14), pan=0., tilt=tilt75):
    return c_plan(np.array([[action, x, y, size, *rgb, pan, tilt]]))[0]


far, hold, near = ask(size=.6*stop), ask(), ask(size=1.8*stop)
right, left = ask(x=480), ask(x=160)
below, above = ask(y=280), ask(y=80)
turned = ask(pan=.4)
print('計画のネットワーク（前後 m/s、旋回、ジンバル左右、上下 rad/s）:')
for label, c in (('小さく見える', far), ('止まる大きさ', hold), ('大きく見える', near), ('画面の右', right), ('画面の左', left),
                 ('画面の下', below), ('画面の上', above), ('ジンバルが左向き', turned)):
    print(f'  {label}: {c[0]:+.2f} {c[1]:+.2f} {c[2]:+.2f} {c[3]:+.2f}')
if not (far[0] > .2 and abs(hold[0]) < .15 and near[0] < -.2):
    ng(f'ボールの大きさで前後の動きが決まりません（小さく見える {far[0]:+.2f}、止まる大きさ {hold[0]:+.2f}、'
       f'大きく見える {near[0]:+.2f} m/s。正解は前進、ほぼ 0、後退）')
if not (right[2] < -.1 and left[2] > .1 and right[1] < 0 and left[1] > 0):
    ng('画面の右（左）のボールに、ジンバルと車体を右（左）へ向けません')
if not (below[3] > .1 and above[3] < -.1):
    ng('画面の下（上）のボールに、ジンバルを下（上）へ向けません')
if not (turned[1] > .1 and turned[2] < 0):
    ng('ジンバルが左を向いているとき、車体を左へ回し、ジンバルを戻しません')
leds = c_plan(np.array([[0, 320, 180, stop, *(c/255 for c in colour), 0, tilt75] for colour in PALETTE]))[:, 4:]
led_error = np.abs(leds*255-palette.numpy()).max()
print('LED の色（ボールの色 → ネットの LED）:', [f'{c} → {np.rint(l*255).astype(int).tolist()}' for c, l in zip(PALETTE, leds)])
if led_error > 45:
    ng(f'LED の色がボールの色と合いません（差の最大 {led_error:.0f}。0〜255 の尺度で 45 まで）')
grid = np.array([[1, x, y, s, r, r, 1-r, p, t] for p in np.linspace(-.8, .8, 9) for t in np.linspace(-.6, .34, 5)
                 for x, y, s, r in ((320, 180, stop, 1.), (100, 300, 2*stop, 0.))])
unseen = c_plan(grid)
if unseen[:, 4:].max() > .1:
    ng(f'ボールが見えていないのに LED を消しません（最大 {255*unseen[:, 4:].max():.0f}。0〜255 の尺度で 25 まで）')
if np.abs(unseen[:, :4]).max() > 0:
    ng('ボールが見えていないのに、車体かジンバルを動かす指令を出しました')

if failures:
    sys.exit(f'\n確認に通らなかった項目: {len(failures)} 件（上の「NG」の行）')
# The receipt: the gate version, the sha256 of the result files and of the two networks as checked here, and of
# the sources as they were at the start. run copies it with the .onnx files into the result folder.
checked = {name: (result/name).read_bytes() for name in ('vision.json', 'plan.json')}
checked.update({name: (tmp/name).read_bytes() for name in ('vision.onnx', 'plan.onnx')})
(tmp/ball_pair.RECEIPT).write_text(json.dumps(dict(gate=ball_pair.GATE_VERSION, sha256=ball_pair.digests(None, checked),
                                                   sources=sources)))
print('すべての確認に通りました')
