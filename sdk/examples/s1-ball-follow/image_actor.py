"""The deployment graph takes one batch of packed camera frames, no metadata."""
import math
import torch
from torch import nn
from torch.nn import functional as F


def pixels(frame):
    # Every pair occupies Y0 U Y1 V. Average all pixels, including both luma samples.
    if not torch.jit.is_tracing() and (frame.dtype != torch.uint8 or frame.shape[1:] != (360,1280)):
        raise ValueError("Expected uint8 YUY2 [N,360,1280]")
    pairs = frame.reshape(-1,360,320,4).permute(0,3,1,2).float()
    p = F.avg_pool2d(pairs, (8,4))
    return torch.stack(((p[:,0]+p[:,2]-252)/220, (p[:,1]-128)/112, (p[:,3]-128)/112),1)


class ImageActor(nn.Module):
    """Packed image + joint angle -> 8 action logits, presence and logging heads."""
    def __init__(self,contextual=False):
        super().__init__()
        self.cnn = nn.Sequential(nn.Conv2d(3,12,1),nn.ReLU(),
                                 nn.Conv2d(12,12,3,padding=1),nn.ReLU(),
                                 nn.Conv2d(12,1,1))
        if contextual:
            self.context=nn.Sequential(nn.Conv2d(12,8,3,dilation=2,padding=2),nn.ReLU(),
                                       nn.Conv2d(8,8,3,dilation=3,padding=3),nn.ReLU(),
                                       nn.Conv2d(8,1,1))
        self.head = nn.Sequential(nn.Linear(21,64),nn.ReLU(),nn.Linear(64,48),
                                  nn.ReLU(),nn.Linear(48,12))
        self.register_buffer('gx',(torch.arange(80)*8+3.5-320)/128)
        self.register_buffer('gy',(torch.arange(45)*8+3.5-180)/96)

    def forward(self, frame, pan):
        return self.policy(pixels(frame),pan)

    def attention(self,h):
        score=self.cnn[4](h)
        if hasattr(self,'context'):
            score=score+self.context(h)
        return score

    def encode(self,image):
        h=self.cnn[:4](image)
        # Smooth learned attention. No connected components or region decisions.
        a=self.attention(h).sigmoid().square()
        scale=a.sum((2,3))
        w=a/(scale[:,:,None,None]+.001)
        # Positional channels for learning how to handle clutter and occlusion.
        xx=(w.sum(2)*self.gx.square()).sum(2)
        yy=(w.sum(3)*self.gy.square()).sum(2)
        return torch.cat(((w*h).sum((2,3)),(w*image).sum((2,3)),
                          (w.sum(2)*self.gx).sum(2),(w.sum(3)*self.gy).sum(2),
                          torch.log1p(scale)/4,xx,yy),1)

    def policy(self,image,pan):
        return self.decode(torch.cat((self.encode(image),pan[:,None]),1))

    def decode(self,features):
        # Shared weights impose left/right equivariance in the latent coordinate frame.
        signs=features.new_tensor([1.]*15+[-1.,1.,1.,1.,1.,-1.])
        axes=features.new_tensor([-1.,1.,1.,1.,1.,1.,-1.,-1.,1.,-1.,1.,1.])
        return .5*(self.head(features)+axes*self.head(features*signs))


def visible(out):
    return out[:,8]>0


def warmup(actor,device,vision_only=False):
    # Supervise visual attention on random colours, low-chroma texture and empty frames.
    opt=torch.optim.Adam(actor.cnn.parameters(),lr=.012)
    axis=torch.arange(21,device=device)-10
    for i in range(450):
        u=torch.rand(48,9,device=device)
        r=1.6+u[:,0]*7
        dx=axis[None,None,:]+u[:,1,None,None]-.5
        dy=axis[None,:,None]+u[:,2,None,None]-.5
        target=(r[:,None,None]+.5-(dx.square()+dy.square()).sqrt()).clamp(0,1)
        a=u[:,3]*math.tau
        c=.35+.65*u[:,4]
        fg=torch.stack((u[:,5]*1.7-.85,c*a.cos(),c*a.sin()),1)
        bg=torch.stack((u[:,6]*1.8-.9,u[:,7]*.26-.13,u[:,8]*.26-.13),1)
        img=bg[:,:,None,None]+(fg-bg)[:,:,None,None]*target[:,None]
        pred=actor.cnn(img+torch.randn_like(img)*.03)[:,0]
        loss=F.binary_cross_entropy_with_logits(pred,target)
        opt.zero_grad()
        loss.backward()
        opt.step()
    if hasattr(actor,'context'):
        learn_clutter(actor,device)
    if not vision_only:
        fit_head(actor,device)


def learn_clutter(actor,device):
    from backgrounds import scenery
    opt=torch.optim.Adam([dict(params=actor.context.parameters(),lr=.006),
                          dict(params=actor.cnn.parameters(),lr=.001)])
    n=32
    axis=torch.arange(32,device=device)-15.5
    for step in range(1800):
        u=torch.rand(n,10,device=device)
        dx=axis[None,None,:]+(u[:,0,None,None]-.5)*14
        dy=axis[None,:,None]+(u[:,1,None,None]-.5)*14
        d=1.6+u[:,2]*5.5
        mask=(d[:,None,None]+.5-(dx.square()+dy.square()).sqrt()).clamp(0,1)
        mask=mask*(u[:,3]>.22)[:,None,None]
        rgb=u.new_tensor([[225,35,35],[25,215,40],[30,55,225],[230,210,25],[220,35,180],[25,195,215]])
        rgb=(rgb[(u[:,4]*6).long()]*(.65+.45*u[:,5:6])+50*(u[:,6:9]-.5)).clamp(0,255)
        fg=(rgb@u.new_tensor([[.257,-.148,.439],[.504,-.291,-.368],[.098,.439,-.071]])-u.new_tensor([110,0,0]))/u.new_tensor([110,112,112])
        if step%8==0:
            bank=scenery(8*n,45,80,device)
        i=step%8*n
        bg=bank[i:i+n, :, 6:38, 24:56]
        bg=torch.where((u[:,9]<.18)[:,None,None,None],torch.zeros_like(bg),bg)
        image=bg+(fg[:,:,None,None]-bg)*mask[:,None]
        h=actor.cnn[:4](image+torch.randn_like(image)*.018)
        logit=actor.attention(h)[:,0]
        loss=F.binary_cross_entropy_with_logits(logit,mask)
        a=logit.sigmoid()
        loss+=.2*(1-(2*(a*mask).sum((1,2))+1)/(a.square().sum((1,2))+mask.square().sum((1,2))+1)).mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        if step%400==0:
            print('clutter',step,loss.item(),flush=True)


def fit_head(actor,device,calibrate=False):
    # Cache encoded random scenes for behaviour cloning before joint PPO updates.
    inputs,labels=[],[]
    with torch.no_grad():
        for _ in range(144):
            n=96
            u=torch.rand(n,10,device=device)
            x,y=(u[:,0]-.5)*360,(u[:,1]-.5)*210
            d=26+u[:,2]*88
            present=u[:,3]>.28
            double=(u[:,3]>.10)&(u[:,3]<=.20)
            clipped=(u[:,3]>.20)&(u[:,3]<=.28)
            pan_sign=torch.where(x<0,-1.,1.)
            x=torch.where(clipped,pan_sign*318,x)
            separation=55+x.abs()*.6
            midpoint=(u[:,8]-.5)*240
            x=torch.where(double,midpoint+separation,x)
            other_x=midpoint-separation
            pan=1.6*(u[:,4]-.5)
            if calibrate and _%2:
                x=torch.where(present,x*.55,x)
                y=y*.65
                pan=pan*.65
            palette=u.new_tensor([[225,35,35],[25,215,40],[30,55,225],[230,210,25],[220,35,180],[25,195,215]])
            rgb=(palette[(u[:,5]*6).long()]*(.68+.4*u[:,6:7])+40*(u[:,7:10]-.5)).clamp(5,249)
            if calibrate and _%2:
                # Include the range of pale blues and cyans under cool light.
                blue=rgb.new_tensor([45,138,246])+(torch.rand_like(rgb)-.5)*rgb.new_tensor([70,78,35])
                rgb=torch.where((u[:,5:6]<.55),blue.clamp(0,255),rgb)
            fg=(rgb@u.new_tensor([[.257,-.148,.439],[.504,-.291,-.368],[.098,.439,-.071]])-u.new_tensor([110,0,0]))/u.new_tensor([110,112,112])
            bg=(torch.rand_like(fg)-.5)*u.new_tensor([1.8,.22,.22])
            dist=((actor.gx*128-x[:,None]).square()[:,None,:]+(actor.gy*96-y[:,None]).square()[:,:,None]).sqrt()
            alpha=((d[:,None,None]/2-dist)/8+.5).clamp(0,1)*(present|double|clipped)[:,None,None]
            other=((actor.gx*128-other_x[:,None]).square()[:,None,:]+(actor.gy*96-y[:,None]).square()[:,:,None]).sqrt()
            alpha=torch.maximum(alpha,((d[:,None,None]/2-other)/8+.5).clamp(0,1)*double[:,None,None])
            from backgrounds import scenery
            background=scenery(n,45,80,device) if _%3 else bg[:,:,None,None]
            if calibrate and _%2:
                background=bg[:,:,None,None]*.13
            img=background+alpha[:,None]*(fg[:,:,None,None]-background)
            enc=actor.encode(img+torch.randn_like(img)*.01)
            inputs.append(torch.cat((enc,pan[:,None]),1))
            # Demonstrations only. Neither SIM nor device uses this controller.
            speed=-torch.tanh((d-64)*.0275)
            bearing=pan-torch.atan(x/480)
            move=torch.stack(((torch.tanh(-x/160)-pan/(math.pi/2)).clamp(-.96,.96),
                              torch.tanh(y/120),speed*bearing.cos(),speed*bearing.sin(),pan/(math.pi/2)),1)
            labels.append(torch.cat((move[:,:3],rgb/127.5-1,move[:,3:],present[:,None],
                                     torch.stack((x/128,y/96,(d-64)/32),1)),1))
    data,truth=torch.cat(inputs),torch.cat(labels)
    opt=torch.optim.Adam(actor.head.parameters(),lr=.001 if calibrate else .004)
    for i in range(1800 if calibrate else 4200):
        idx=torch.randint(len(data),(256,),device=device)
        out=actor.decode(data[idx])
        t=truth[idx]
        err=(out[:,:8].tanh()-t[:,:8]).square().sum(1)+.25*(out[:,9:]-t[:,9:]).square().sum(1)
        loss=(err*t[:,8]).mean()+F.binary_cross_entropy_with_logits(out[:,8],t[:,8])
        opt.zero_grad()
        loss.backward()
        opt.step()


class Deploy(nn.Module):
    """Export both physical commands and raw outputs for numerical verification."""
    def __init__(self, actor):
        super().__init__()
        self.actor=actor

    def forward(self,frame,pan):
        raw=self.actor(frame,pan)
        z=raw[:,:8].tanh()
        norm=(z[:,2].square()+z[:,6].square()).sqrt().clamp_min(1)
        command=torch.cat((torch.stack((1.5*z[:,2]/norm,1.5*z[:,6]/norm,
                                        z[:,7]*math.pi/2,z[:,0]*math.pi/2,
                                        z[:,1]*math.pi/2),1),(z[:,3:6]+1)*.5),1)
        return command*visible(raw)[:,None],raw
