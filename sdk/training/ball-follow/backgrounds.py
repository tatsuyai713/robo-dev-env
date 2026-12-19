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
