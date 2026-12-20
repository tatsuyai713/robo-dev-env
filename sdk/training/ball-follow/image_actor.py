"""The two networks of the ball-follow example and their supervised stages.

Vision: one packed YUY2 frame -> ball detection [score, centre x, centre y, size, r, g, b]
        (CNN, attention-weighted averages, a small presence network).
Plan:   detection + gimbal pan/tilt -> [forward, turn, gimbal yaw rate, gimbal pitch rate, LED r, g, b].
VisionModel and PlanModel are the two networks as the nodes run them: export.py writes them as vision.onnx and
plan.onnx, and s1 project new converts those with onnx2c into each node's model.c (io.yaml model:).
"""
import math
import torch
from optics import DIAMETER_MIN, DIAMETER_MAX, FOCAL, OMEGA, PX, SPEED, STOP_DIAMETER, TILT_DOWN, TILT_UP
from torch import nn
from torch.nn import functional as F

PALETTE = [[225,35,35], [25,215,40], [30,55,225], [230,210,25], [220,35,180], [25,195,215]]
# BT.601 limited range, RGB (0-255) -> normalised Y, U, V of pixels() (rows: r, g, b).
RGB_TO_YUV = [[.257,-.148,.439],[.504,-.291,-.368],[.098,.439,-.071]]


def pixels(frame):
    # Every pair occupies Y0 U Y1 V. Average all pixels, including both luma samples.
    if not torch.jit.is_tracing() and (frame.dtype != torch.uint8 or frame.shape[1:] != (360,1280)):
        raise ValueError("Expected uint8 YUY2 [N,360,1280]")
    pairs = frame.reshape(-1,360,320,4).permute(0,3,1,2).float()
    p = F.avg_pool2d(pairs, (8,4))
    return torch.stack(((p[:,0]+p[:,2]-252)/220, (p[:,1]-128)/112, (p[:,3]-128)/112),1)


def decode(f, score):
    """20 attention averages and the presence score -> detection [score, x, y, size, r, g, b].

    x, y: centre in pixels of the 640x360 image. size: apparent diameter in pixels, the larger of the one from the
    attended area and four times the spread (a wall-wide or scattered response looks big, so the plan node's floor
    check refuses it). r, g, b: the attended colour, 0..1."""
    x, y = 320+128*f[:,15], 180+96*f[:,16]
    size = torch.maximum(16*(((4*f[:,17]).exp()-1).clamp_min(0)/math.pi).sqrt(), torch.maximum(
        512*(f[:,18]-f[:,15].square()).clamp_min(0).sqrt(), 384*(f[:,19]-f[:,16].square()).clamp_min(0).sqrt()))
    luma, u, v = 1.164*(110*f[:,12]+110), 112*f[:,13], 112*f[:,14]  # 1.164 (Y - 16), U - 128, V - 128
    rgb = torch.stack((luma+1.596*v, luma-.392*u-.813*v, luma+2.017*u), 1).clamp(0, 255)/255
    return torch.cat((torch.stack((score, x, y, size), 1), rgb), 1)


class Vision(nn.Module):
    """Packed image -> ball detection. The CNN scores every 8x8 cell; the attention-weighted averages give the
    centre, size and colour; a small network on the 20 averages says whether exactly one ball is seen."""
    def __init__(self):
        super().__init__()
        self.cnn = nn.Sequential(nn.Conv2d(3,12,1),nn.ReLU(),
                                 nn.Conv2d(12,12,3,padding=1),nn.ReLU(),
                                 nn.Conv2d(12,1,1))
        self.context = nn.Sequential(nn.Conv2d(12,8,3,dilation=2,padding=2),nn.ReLU(),
                                     nn.Conv2d(8,8,3,dilation=3,padding=3),nn.ReLU(),
                                     nn.Conv2d(8,1,1))
        self.presence = nn.Sequential(nn.Linear(20,32),nn.ReLU(),nn.Linear(32,1))
        self.register_buffer('gx',(torch.arange(80)*8+3.5-320)/128)
        self.register_buffer('gy',(torch.arange(45)*8+3.5-180)/96)

    def forward(self, frame):
        return self.detect(pixels(frame))

    def attention(self,h):
        return self.cnn[4](h)+self.context(h)

    def encode(self,image):
        h=self.cnn[:4](image)
        # Smooth learned attention. No connected components or region decisions.
        a=self.attention(h).sigmoid().square()
        scale=a.sum((2,3))
        w=a/(scale[:,:,None,None]+.001)
        xx=(w.sum(2)*self.gx.square()).sum(2)
        yy=(w.sum(3)*self.gy.square()).sum(2)
        return torch.cat(((w*h).sum((2,3)),(w*image).sum((2,3)),
                          (w.sum(2)*self.gx).sum(2),(w.sum(3)*self.gy).sum(2),
                          torch.log1p(scale)/4,xx,yy),1)

    def score(self, features):
        # Averaged with the mirrored input (x position negated): the same answer for a ball on the left or right.
        signs = features.new_tensor([1.]*15+[-1.]+[1.]*4)
        return .5*(self.presence(features)+self.presence(features*signs))[:,0]

    def detect(self, image):
        f = self.encode(image)
        return decode(f, self.score(f))


class Plan(nn.Module):
    """Detection + gimbal angles -> 7 raw outputs (commands() scales them). Mirror-equivariant: a ball on the
    other side gives the mirrored turn and gimbal yaw, the same forward speed, pitch and LED."""
    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(9,64),nn.ReLU(),nn.Linear(64,48),nn.ReLU(),nn.Linear(48,7))

    @staticmethod
    def inputs(seen, x, y, size, rgb, pan, tilt):
        """The normalised input vector: seen 0/1; centre offset from the image centre
        over half the image; log of the size over the stopping size; colour 0..1 (all zero when not seen);
        gimbal pan (+left) and tilt (+down) in rad."""
        s = seen.float()
        z = torch.log(size.clamp_min(1)/STOP_DIAMETER)
        return torch.cat((torch.stack((s, (x-320)/320*s, (y-180)/180*s, z*s), 1), rgb*s[:,None],
                          torch.stack((pan, tilt), 1)), 1)

    def forward(self, inputs):
        flip = inputs.new_tensor([1.,-1.,1.,1.,1.,1.,1.,-1.,1.])
        axes = inputs.new_tensor([1.,-1.,-1.,1.,1.,1.,1.])
        return .5*(self.net(inputs)+axes*self.net(inputs*flip))


def commands(raw):
    """Raw plan outputs -> forward m/s, turn rad/s (+left), gimbal yaw rad/s (+left), pitch rad/s (+down), LED 0..1."""
    z = raw[:,:4].tanh()
    return torch.cat((torch.stack((SPEED*z[:,0], OMEGA*z[:,1], OMEGA*z[:,2], OMEGA*z[:,3]), 1),
                      raw[:,4:7].clamp(0, 1)), 1)


class VisionModel(nn.Module):
    """vision.onnx: YUY2 frame uint8 [N,360,1280] -> [action, x, y, size, r, g, b], the fields of the
    visualization_msgs/ImageMarker the vision node publishes: action 0 (ADD) when exactly one ball is seen,
    1 (REMOVE) otherwise; centre and diameter in pixels of the 640x360 image; colour 0..1."""
    def __init__(self, vision):
        super().__init__()
        self.vision = vision

    def forward(self, frame):
        d = self.vision(frame)
        return torch.cat((1-(d[:,:1] > 0).float(), d[:,1:]), 1)


class PlanModel(nn.Module):
    """plan.onnx: [action, x, y, size, r, g, b, gimbal pan, tilt] (the ImageMarker fields and joint_states) ->
    [forward m/s, turn, gimbal yaw, pitch rad/s, LED r, g, b]. The motion is gated by 'seen' (action 0), as the
    policy was trained (visual.Scene.step moves nothing without a ball)."""
    def __init__(self, plan):
        super().__init__()
        self.plan = plan

    def forward(self, raw):
        seen = (1-raw[:,0]).clamp(0, 1)  # action 0 or 1 -> 1 or 0 (arithmetic: onnx2c mishandles a cast boolean here)
        c = commands(self.plan(Plan.inputs(seen, raw[:,1], raw[:,2], raw[:,3], raw[:,4:7], raw[:,7], raw[:,8])))
        return torch.cat((c[:,:4]*seen[:,None], c[:,4:]), 1)


def mirror_(vision):
    """Make every spatial kernel of the CNN left/right symmetric: w = (w + flip(w))/2.

    A mirrored image then gives a mirrored attention map, so a symmetric ball has its attention centre on its
    own centre (no learned sideways bias; the gate checks it within 12 px). Called at the start and after
    every optimiser step that changes these layers (projected gradient)."""
    with torch.no_grad():
        for module in list(vision.cnn)+list(vision.context):
            if isinstance(module,nn.Conv2d) and module.kernel_size[1]>1:
                module.weight.copy_((module.weight+module.weight.flip(-1))/2)


def warmup(vision,device,world_bank=None):
    # Supervise visual attention on random colours, low-chroma texture and empty frames.
    from progress import Stage
    stage=Stage('認識: 円の画像で畳み込み層を学習',450)
    mirror_(vision)
    opt=torch.optim.Adam(vision.cnn.parameters(),lr=.012)
    axis=torch.arange(21,device=device)-10
    # Disc radius in 8-pixel cells: the ball's apparent size range at NEAR..FAR (optics.py).
    rmin,rmax=DIAMETER_MIN/16,DIAMETER_MAX/16
    for i in range(450):
        u=torch.rand(48,9,device=device)
        r=rmin+u[:,0]*(rmax-rmin)
        dx=axis[None,None,:]+u[:,1,None,None]-.5
        dy=axis[None,:,None]+u[:,2,None,None]-.5
        target=(r[:,None,None]+.5-(dx.square()+dy.square()).sqrt()).clamp(0,1)
        a=u[:,3]*math.tau
        c=.35+.65*u[:,4]
        fg=torch.stack((u[:,5]*1.7-.85,c*a.cos(),c*a.sin()),1)
        bg=torch.stack((u[:,6]*1.8-.9,u[:,7]*.26-.13,u[:,8]*.26-.13),1)
        img=bg[:,:,None,None]+(fg-bg)[:,:,None,None]*target[:,None]
        pred=vision.cnn(img+torch.randn_like(img)*.03)[:,0]
        loss=F.binary_cross_entropy_with_logits(pred,target)
        opt.zero_grad()
        loss.backward()
        opt.step()
        mirror_(vision)
        if (i+1)%150==0:
            stage.show(i+1,f'損失 {loss.item():.3f}')
    learn_clutter(vision,device,world_bank)
    fit_presence(vision,device,world_bank=world_bank)


def learn_clutter(vision,device,world_bank=None):
    from backgrounds import floor_overlay, muzzle_overlay, scenery
    from progress import Stage
    stage=Stage('認識: 背景のある画像で注意機構を学習',1800)
    mirror_(vision)
    opt=torch.optim.Adam([dict(params=vision.context.parameters(),lr=.006),
                          dict(params=vision.cnn.parameters(),lr=.001)])
    n=32
    axis=torch.arange(32,device=device)-15.5
    for step in range(1800):
        u=torch.rand(n,10,device=device)
        dx=axis[None,None,:]+(u[:,0,None,None]-.5)*14
        dy=axis[None,:,None]+(u[:,1,None,None]-.5)*14
        d=DIAMETER_MIN/16+u[:,2]*(DIAMETER_MAX/16-1-DIAMETER_MIN/16)
        mask=(d[:,None,None]+.5-(dx.square()+dy.square()).sqrt()).clamp(0,1)
        mask=mask*(u[:,3]>.22)[:,None,None]
        rgb=u.new_tensor(PALETTE)
        rgb=(rgb[(u[:,4]*6).long()]*(.65+.45*u[:,5:6])+50*(u[:,6:9]-.5)).clamp(0,255)
        fg=(rgb@u.new_tensor(RGB_TO_YUV)-u.new_tensor([110,0,0]))/u.new_tensor([110,112,112])
        if step%8==0:
            bank=scenery(8*n,45,80,device)
            # A textured floor (most frames) in front of the backdrop: floor balls are seen against it.
            ground,tiles=floor_overlay(8*n,45,80,device)
            bank=bank+ground*(tiles-bank)
            # 4 枚に 1 枚を指定した世界に置換。球と遮蔽物のラベルはこの後で付けます。
            if world_bank is not None:
                bank[::4] = world_bank[torch.arange(2*n, device=device) % len(world_bank)]
            # The robot's own blaster muzzle at the bottom centre (half of the frames) is not a target.
            alpha,colour=muzzle_overlay(8*n,45,80,device)
            bank=bank+alpha*(colour-bank)
            cover=alpha
        i=step%8*n
        # Centre crops, or bottom crops that contain the muzzle region.
        top=6 if step%2 else 13
        bg=bank[i:i+n, :, top:top+32, 24:56]
        hidden=cover[i:i+n, 0, top:top+32, 24:56]
        bg=torch.where((u[:,9]<.18)[:,None,None,None],torch.zeros_like(bg),bg)
        # The muzzle is in front of the ball.
        mask=mask*(1-hidden)
        image=bg+(fg[:,:,None,None]-bg)*mask[:,None]
        h=vision.cnn[:4](image+torch.randn_like(image)*.018)
        logit=vision.attention(h)[:,0]
        loss=F.binary_cross_entropy_with_logits(logit,mask)
        a=logit.sigmoid()
        loss+=.2*(1-(2*(a*mask).sum((1,2))+1)/(a.square().sum((1,2))+mask.square().sum((1,2))+1)).mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        mirror_(vision)
        if (step+1)%300==0:
            stage.show(step+1,f'損失 {loss.item():.3f}')


def fit_presence(vision,device,steps=3000,world_bank=None):
    """The presence network: one whole ball (or one cut by the bottom edge) is 'seen'; none, two, or one cut by
    the left/right edge is not."""
    from progress import Stage
    stage=Stage('認識: ボールの有無の判定を学習',steps)
    data,truth=scenes(vision,device,world_bank)
    opt=torch.optim.Adam(vision.presence.parameters(),lr=.004)
    for i in range(steps):
        if i==steps*2//3:
            for group in opt.param_groups:
                group['lr']*=.25
        idx=torch.randint(len(data),(256,),device=device)
        loss=F.binary_cross_entropy_with_logits(vision.score(data[idx]),truth[idx])
        opt.zero_grad()
        loss.backward()
        opt.step()
        if (i+1)%(steps//3)==0:
            stage.show(i+1,f'損失 {loss.item():.3f}')


def scenes(vision,device,world_bank=None):
    """Encoded synthetic 80x45 scenes and their presence labels for fit_presence."""
    from backgrounds import floor_overlay, muzzle_overlay, scenery
    inputs,labels=[],[]
    with torch.no_grad():
        for k in range(288):
            n=96
            calibrate=k%2==1
            u=torch.rand(n,10,device=device)
            x,y=(u[:,0]-.5)*360,(u[:,1]-.5)*210
            d=DIAMETER_MIN+u[:,2]*(DIAMETER_MAX-DIAMETER_MIN)
            present=u[:,3]>.28
            double=(u[:,3]>.10)&(u[:,3]<=.20)
            clipped=(u[:,3]>.20)&(u[:,3]<=.28)
            side=torch.where(x<0,-1.,1.)
            # Clipped by the image edge: at the left/right edge, or (half of them) at the bottom edge,
            # where a near floor ball appears before the gimbal tilts down (optics.py: below ~0.5 m at tilt 0).
            bottom=clipped&(torch.rand(n,device=device)<.5)
            x=torch.where(clipped&~bottom,side*318,x)
            y=torch.where(bottom,180-d*(.5*torch.rand(n,device=device)-.1),y)
            separation=55+x.abs()*.6
            midpoint=(u[:,8]-.5)*240
            x=torch.where(double,midpoint+separation,x)
            other_x=midpoint-separation
            if calibrate:
                x=torch.where(present,x*.55,x)
                y=y*.65
            palette=u.new_tensor(PALETTE)
            rgb=(palette[(u[:,5]*6).long()]*(.68+.4*u[:,6:7])+40*(u[:,7:10]-.5)).clamp(5,249)
            if calibrate:
                # Include the range of pale blues and cyans under cool light.
                blue=rgb.new_tensor([45,138,246])+(torch.rand_like(rgb)-.5)*rgb.new_tensor([70,78,35])
                rgb=torch.where((u[:,5:6]<.55),blue.clamp(0,255),rgb)
            fg=(rgb@u.new_tensor(RGB_TO_YUV)-u.new_tensor([110,0,0]))/u.new_tensor([110,112,112])
            bg=(torch.rand_like(fg)-.5)*u.new_tensor([1.8,.22,.22])
            dist=((vision.gx*128-x[:,None]).square()[:,None,:]+(vision.gy*96-y[:,None]).square()[:,:,None]).sqrt()
            alpha=((d[:,None,None]/2-dist)/8+.5).clamp(0,1)*(present|double|clipped)[:,None,None]
            other=((vision.gx*128-other_x[:,None]).square()[:,None,:]+(vision.gy*96-y[:,None]).square()[:,:,None]).sqrt()
            alpha=torch.maximum(alpha,((d[:,None,None]/2-other)/8+.5).clamp(0,1)*double[:,None,None])
            background=scenery(n,45,80,device) if k%3 else bg[:,:,None,None]
            if k%3:
                ground,tiles=floor_overlay(n,45,80,device)
                background=background+ground*(tiles-background)
            if calibrate:
                background=bg[:,:,None,None]*.13
            if world_bank is not None and not calibrate and k%3:
                background[::2] = world_bank[torch.arange(n//2, device=device) % len(world_bank)]
            img=background+alpha[:,None]*(fg[:,:,None,None]-background)
            # The muzzle (half of the frames) covers the bottom centre, in front of the ball.
            cover,colour=muzzle_overlay(n,45,80,device)
            img=img+cover*(colour-img)
            inputs.append(vision.encode(img+torch.randn_like(img)*.01))
            # Balls clipped at the left/right edge count as absent; at the bottom edge as present.
            labels.append((present|bottom).float())
    return torch.cat(inputs),torch.cat(labels)


def demonstration(inputs):
    """What the plan network starts from (fit_plan): a simple controller on the plan's own normalised inputs.

    Distance from the size: approach until the ball looks STOP_DIAMETER wide, back off when it looks larger.
    Direction from the position: the gimbal turns the ball to the image centre, the chassis turns towards the
    ball's bearing (pan plus its angle in the image) while the gimbal turns back by the same amount.
    LED from the colour: the ball's colour, off (below zero, clamped to 0) when no ball is seen.
    Returns the targets of tanh(raw[:4]) and of raw[4:7]."""
    seen, x, y, z = inputs[:,0], inputs[:,1]*320, inputs[:,2]*180, inputs[:,3]
    pan = inputs[:,7]
    speed = -torch.tanh(z*1.76)  # the former .0275 px^-1 at the 64 px target, per log unit of size
    bearing = pan-torch.atan(x/FOCAL)
    turn = torch.tanh(2*bearing)
    motion = torch.stack((speed*bearing.cos(), turn,
                          (torch.tanh(-x/(160*PX))-turn).clamp(-.96,.96), torch.tanh(y/(120*PX))), 1)*seen[:,None]
    led = torch.where(seen[:,None] > 0, inputs[:,4:7], torch.full_like(inputs[:,4:7], -.25))
    return motion, led


def plan_samples(n, device, generator=None):
    """Random plan inputs: seen in 75 %, anywhere in the image, the trained size range, palette colours as the
    vision network reports them (with lighting and edge mixing), any pan, tilt within the gimbal range."""
    u = torch.rand(n, 10, device=device, generator=generator)
    seen = u[:,0] < .75
    x, y = 640*u[:,1], 360*u[:,2]
    size = DIAMETER_MIN*.8*torch.exp(u[:,3]*math.log(DIAMETER_MAX*1.3/(DIAMETER_MIN*.8)))
    palette = u.new_tensor(PALETTE)/255
    rgb = (palette[(u[:,4]*6).long()]*(.7+.35*u[:,5:6])+.12*(u[:,6:9]-.5)).clamp(0, 1)
    pan = 1.8*(u[:,9]-.5)
    tilt = -TILT_UP+(TILT_UP+TILT_DOWN)*torch.rand(n, device=device, generator=generator)
    return Plan.inputs(seen, x, y, size, rgb, pan, tilt)


def fit_plan(plan, device, steps=3000, label='計画: 模範の動きと LED の色で出力層を合わせる'):
    """Behaviour cloning of demonstration() before PPO."""
    from progress import Stage
    stage = Stage(label, steps)
    opt = torch.optim.Adam(plan.parameters(), lr=.003)
    for i in range(steps):
        if i == steps*2//3:
            for group in opt.param_groups:
                group['lr'] *= .25
        inputs = plan_samples(512, device)
        motion, led = demonstration(inputs)
        loss = plan_loss(plan(inputs), inputs, motion, led)
        opt.zero_grad()
        loss.backward()
        opt.step()
        if (i+1) % (steps//3) == 0:
            stage.show(i+1, f'損失 {loss.item():.4f}')


def plan_loss(raw, inputs, motion, led):
    """Squared error of the motion (only where a ball is seen) and of the LED (always: on with the colour, off)."""
    seen = inputs[:,0]
    return ((raw[:,:4].tanh()-motion).square().sum(1)*seen).mean()+(raw[:,4:7]-led).square().sum(1).mean()
