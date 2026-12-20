"""Procedural camera backdrops in the same normalized YUV space as image_actor.pixels."""
import torch
from torch.nn import functional as F


def scenery(n, height, width, device, generator=None, objects=8):
    """One independent background per sample. Coordinates are in 8-pixel units."""
    def rand(*shape):
        return torch.rand(*shape, device=device, generator=generator)
    y=torch.arange(height,device=device)*(45/height)
    x=torch.arange(width,device=device)*(80/width)
    wall=rand(n,1,1,1)*.8+.1
    # One wall in five is strongly coloured (the SIM arena has saturated blue, green, purple and orange
    # walls): large areas of a ball-like hue must not count as a ball.
    tint=(rand(n,3,1,1)-.5)*torch.where(rand(n,1,1,1)<.2,.9,.18)
    rgb=wall+tint+(y[None,None,:,None]/45-.5)*(rand(n,1,1,1)-.5)*.45
    rgb=rgb.expand(-1,-1,-1,width)
    # Render in painter's order, so objects can overlap but never cover the target.
    params=rand(objects,12,n,1,1)
    for p in params:
        dx=x-p[0]*80
        dy=y[:,None]-p[1]*45
        angle=p[2]*3.14159265
        c,s=angle.cos(),angle.sin()
        u=(c*dx+s*dy).abs()/(5+13*p[3])
        v=(c*dy-s*dx)/(1.3+4*p[4])
        shape=torch.where(p[5]<.4,torch.maximum(u,v.abs()),
                          torch.where(p[5]<.7,u.square()+v.square(),
                                      torch.maximum(-v,2*u+v)))
        color=p[6:9].transpose(0,1)
        color=color.mean(1,keepdim=True)+(color-color.mean(1,keepdim=True))*(.35+1.1*p[9][:,None])
        shade=1+.18*v.clamp(-1,1)[:,None]
        rgb=torch.where(((shape<=1)&(p[10]>.2))[:,None],color*shade,rgb)
    rgb=rgb.clamp(0,1)
    matrix=rgb.new_tensor([[.257,.504,.098],[-.148,-.291,.439],[.439,-.368,-.071]])
    yuv=torch.einsum('ij,bjhw->bihw',matrix,rgb)*255
    return (yuv-yuv.new_tensor([110,0,0])[None,:,None,None])/yuv.new_tensor([110,112,112])[None,:,None,None]


def backdrop(n,device,seed):
    g=torch.Generator(device=device).manual_seed(seed)
    yuv=scenery(n,360,640,device,g)
    y=(126+110*yuv[:,0]).round().to(torch.uint8)
    uv=(128+112*yuv[:,1:].reshape(n,2,360,320,2).mean(-1)).round().to(torch.uint8)
    return y,uv


def _yuv(rgb):
    """BT.601 limited range Y, Cb, Cr (as in the YUY2 frames) of RGB rows [..., 3] in 0..255."""
    r, g, b = rgb.unbind(-1)
    return 16+.257*r+.504*g+.098*b, 128-.148*r-.291*g+.439*b, 128+.439*r-.368*g-.071*b


def floors(n, device, generator=None, p=.75):
    """Random floors under the ball (visual.camera): grey to tinted, plain or tiled, ending at a wall
    1.6-4 m away. The SIM arena and a real room both have a floor; the procedural backdrops do not."""
    def rand():
        return torch.rand(n, device=device, generator=generator)
    return dict(on=rand() < p, y=45+150*rand(), u=128+28*(rand()-.5), v=128+28*(rand()-.5),
                tile=.25+.6*rand(), contrast=.35*rand(), wall=1.6+2.4*rand())


def muzzles(n, device, generator=None, p=.5):
    """Random lighting of the S1's own blaster muzzle (orange ring, grey bore) as Y, Cb, Cr per sample.
    The real camera always sees it at the bottom centre (optics.MUZZLE_*); the SIM model does not."""
    def rand(*shape):
        return torch.rand(n, *shape, device=device, generator=generator)
    light = .5+.6*rand(1)
    ring = (torch.tensor([245., 160., 25.], device=device)+rand(3)*torch.tensor([10., 70., 30.], device=device)
            -torch.tensor([10., 35., 15.], device=device))*light
    bore = (60+110*rand(1))+8*(rand(3)-.5)
    return dict(on=rand() < p, ring=_yuv(ring.clamp(0, 255)), bore=_yuv(bore.clamp(0, 255)))


def muzzle_overlay(n, height, width, device, generator=None, p=.5):
    """The muzzle on an image_actor.pixels grid (normalized YUV like scenery): alpha [n,1,h,w], colour [n,3,h,w]."""
    from optics import HEIGHT, WIDTH, MUZZLE_U, MUZZLE_V, MUZZLE_OUTER, MUZZLE_INNER
    s = WIDTH/width
    yy = (torch.arange(height, device=device)+.5)*(HEIGHT/height)-.5
    xx = (torch.arange(width, device=device)+.5)*s-.5
    r = torch.hypot(xx[None, :]-MUZZLE_U, yy[:, None]-MUZZLE_V)
    outer = ((MUZZLE_OUTER-r)/s+.5).clamp(0, 1)
    inner = ((MUZZLE_INNER-r)/s+.5).clamp(0, 1)
    m = muzzles(n, device, generator, p)
    norm = torch.tensor([110., 128., 128.], device=device), torch.tensor([110., 112., 112.], device=device)
    ring, bore = ((torch.stack(m[k], 1)-16*torch.tensor([1., 0., 0.], device=device)-norm[0])/norm[1]
                  for k in ('ring', 'bore'))
    colour = (inner*bore[:, :, None, None]+(outer-inner)*ring[:, :, None, None])/outer.clamp_min(1e-6)
    return (outer*m['on'][:, None, None])[:, None], colour



def floor_overlay(n, height, width, device, generator=None, p=.6, supersample=2):
    """Textured floors (floors(), as visual.camera draws them) on an image_actor.pixels grid (normalized YUV like
    scenery): alpha [n,1,h,w], colour [n,3,h,w]. The camera geometry is optics.py at a random tilt between
    level and the down limit, the tiles at a random heading and offset. The vision training composites
    them in front of the backdrop, so a far ball's attention does not spread onto the floor pattern."""
    import math
    from optics import HEIGHT, WIDTH, FOCAL, PAN_HEIGHT, CAM_FORWARD, CAM_UP, CAM_UPTILT, TILT_DOWN
    def rand():
        return torch.rand(n, device=device, generator=generator)
    f = floors(n, device, generator, p)
    tilt, heading, x0, y0 = rand()*TILT_DOWN, rand()*math.tau, rand()*10, rand()*10
    e = lambda t: t[:, None, None]
    v = ((torch.arange(height*supersample, device=device)+.5)*(HEIGHT/(height*supersample))-HEIGHT/2)/FOCAL
    u = ((torch.arange(width*supersample, device=device)+.5)*(WIDTH/(width*supersample))-WIDTH/2)/FOCAL
    v, u = v[None, :, None], u[None, None, :]
    up = CAM_UP*tilt.cos()-CAM_FORWARD*tilt.sin()
    ca, sa = (tilt-CAM_UPTILT).cos(), (tilt-CAM_UPTILT).sin()
    dz = -e(sa)-v*e(ca)
    t = e(PAN_HEIGHT+up)/(-dz).clamp_min(1e-6)
    ahead, side = t*(e(ca)-v*e(sa)), -t*u  # floor point relative to the camera, gimbal frame
    hit = (dz < 0) & (ahead < e(f['wall'])) & e(f['on'])
    c, s = e(heading.cos()), e(heading.sin())
    wx, wy = (c*ahead-s*side+e(x0))/e(f['tile']), (s*ahead+c*side+e(y0))/e(f['tile'])
    check = torch.where((wx.floor()+wy.floor()) % 2 == 0, 1., -1.)
    hit = hit.expand_as(check)
    shade = 1+e(f['contrast'])*check*(1-ahead/e(f['wall'])).clamp(0, 1)
    luma = (e(f['y'])*shade).clamp(16, 235)
    yuv = torch.stack(((luma-126)/110, ((e(f['u'])-128)/112).expand_as(luma), ((e(f['v'])-128)/112).expand_as(luma)), 1)
    alpha = F.avg_pool2d(hit[:, None].float(), supersample)
    colour = F.avg_pool2d(yuv*hit[:, None], supersample)/alpha.clamp_min(1e-6)
    return alpha, colour


# 学習用の世界は、物理エンジンに依存しないカメラ背景として定義します。
# パネルは画像に対する左・上・右・下の割合と RGB、コート線は床上の m です。
PRESETS = {
    'ball': {'name': 'ball'},
    'clutter': {'name': 'clutter'},
    'ball-dark': dict(name='ball-dark', wall=[56, 56, 56], floor=[36, 36, 36]),
    'ball-court': dict(name='ball-court', wall=[204, 204, 204], floor=[43, 123, 77],
                       lines=dict(x=[-1.5, 0, 1.5], y=[-1.5, 1.5], width=.04)),
    'ball-panels': dict(name='ball-panels', wall=[56, 128, 217], floor=[112, 125, 135],
                        panels=[[.31, .25, .40, .62, [255, 189, 36]],
                                [.60, .38, .71, .62, [240, 71, 48]],
                                [.48, .45, .52, .53, [240, 245, 255]]]),
}


def custom_world(data):
    """JSON の値を画像生成前に検査します。名前は出力ファイル名にも使います。"""
    import math
    import re
    def number(v):
        return type(v) in (int, float) and math.isfinite(v)

    def color(v):
        return isinstance(v, list) and len(v) == 3 and all(type(x) is int and 0 <= x <= 255 for x in v)

    if not isinstance(data, dict) or set(data) - {'name', 'floor', 'wall', 'panels', 'lines'}:
        raise ValueError('world の項目は name, floor, wall, panels, lines です')
    name = data.get('name')
    if (not isinstance(name, str) or not re.fullmatch('[a-z][a-z0-9_-]{0,30}', name)
            or name in PRESETS or name == 'mixed'):
        raise ValueError('name は組み込み名以外の英小文字で始まる 31 文字以内の英小文字・数字・_・- です')
    if not all(color(data.get(k)) for k in ('floor', 'wall')):
        raise ValueError('floor と wall は RGB の整数 3 個（各 0〜255）です')
    panels = data.get('panels', [])
    if not isinstance(panels, list):
        raise ValueError('panels はパネルの配列です')
    for p in panels:
        if not (isinstance(p, list) and len(p) == 5 and all(number(v) for v in p[:4])
                and 0 <= p[0] < p[2] <= 1 and 0 <= p[1] < p[3] <= 1 and color(p[4])):
            raise ValueError('パネルは [左,上,右,下,[R,G,B]] で位置は 0〜1 です')
    if 'lines' in data:
        lines = data['lines']
        if not (isinstance(lines, dict) and set(lines) == {'x', 'y', 'width'}
                and number(lines['width']) and 0 < lines['width'] <= 4
                and all(isinstance(lines[k], list) and all(number(v) and abs(v) <= 2 for v in lines[k])
                        for k in ('x', 'y'))):
            raise ValueError('lines に x と y の座標配列（−2〜2 m）と正の幅 width（4 m 以下）を指定します')
    return data


def world_layers(world, n, device):
    """固定した壁・床を YUY2 用に用意します。球の位置や正解ラベルを変えません。"""
    def yuv(rgb):
        return _yuv(torch.tensor(rgb, device=device, dtype=torch.float32))

    wall = torch.stack(yuv(world['wall']))[:, None, None].expand(3, 360, 640).clone()
    for left, top, right, bottom, rgb in world.get('panels', []):
        wall[:, round(top*360):round(bottom*360), round(left*640):round(right*640)] = torch.stack(yuv(rgb))[:, None, None]
    y = wall[0].round().byte().expand(n, -1, -1)
    uv = wall[1:].reshape(2, 360, 320, 2).mean(-1).round().byte().expand(n, -1, -1, -1)
    light, u, v = yuv(world['floor'])
    one = torch.ones(n, device=device)
    floor = dict(on=one.bool(), y=light*one, u=u*one, v=v*one, tile=one, contrast=one*0,
                 wall=one*2, lines=world.get('lines'), court=world['name'] == 'ball-court')
    return (y, uv), floor

def selected_worlds(selection):
    """指定なしは従来の順序。混合時は毎反復同じ順で切り替えます。"""
    if not selection:
        return [PRESETS['ball'], PRESETS['clutter']]
    if selection == 'mixed':
        return list(PRESETS.values())
    if selection in PRESETS:
        return [PRESETS[selection]]
    import json
    return [custom_world(json.loads(selection))]
