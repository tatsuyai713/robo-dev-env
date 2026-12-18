"""Procedural camera backdrops in the same normalized YUV space as ImageActor."""
import torch


def scenery(n, height, width, device, generator=None, objects=8):
    """One independent background per sample. Coordinates are in 8-pixel units."""
    def rand(*shape):
        return torch.rand(*shape, device=device, generator=generator)
    y=torch.arange(height,device=device)*(45/height)
    x=torch.arange(width,device=device)*(80/width)
    wall=rand(n,1,1,1)*.8+.1
    rgb=wall+(rand(n,3,1,1)-.5)*.18+(y[None,None,:,None]/45-.5)*(rand(n,1,1,1)-.5)*.45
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
