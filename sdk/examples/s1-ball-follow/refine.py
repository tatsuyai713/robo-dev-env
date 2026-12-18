"""Refine a PPO policy on matched scenes with/without the target."""
import json
from pathlib import Path
import sys

import torch
from torch.nn import functional as F

from backgrounds import scenery
import visual


def refine(model, device, steps):
    n=24
    yy,xx=torch.meshgrid(torch.arange(45,device=device),torch.arange(80,device=device),indexing='ij')
    palette=xx.new_tensor([[225,35,35],[25,215,40],[30,55,225],[230,210,25],[220,35,180],[25,195,215]],dtype=torch.float)
    matrix=palette.new_tensor([[.257,-.148,.439],[.504,-.291,-.368],[.098,.439,-.071]])
    opt=torch.optim.Adam([dict(params=model.context.parameters(),lr=.002),
                          dict(params=model.cnn.parameters(),lr=.00035)])
    for k in range(steps):
        if k%8==0:
            # Subpixel edges at variable orientations. The cache is only used for training.
            bank=F.avg_pool2d(scenery(8*n,135,240,device),3)
        if k==steps*4//5:
            for group in opt.param_groups:
                group['lr']*=.25
        i=(k%8)*n
        bg=bank[i:i+n]
        u=torch.rand(n,10,device=device)
        cx=(9+61*u[:,0])[:,None,None]
        cy=(8+28*u[:,1])[:,None,None]
        radius=(1.7+5.4*u[:,2].square())[:,None,None]
        alpha=(radius+.5-torch.hypot(xx-cx,yy-cy)).clamp(0,1)[:,None]
        rgb=(palette[(u[:,3]*6).long()]*(.7+.33*u[:,4:5])+18*(u[:,5:8]-.5)).clamp(0,255)
        color=(rgb@matrix-rgb.new_tensor([110,0,0]))/rgb.new_tensor([110,112,112])
        fg=bg+(color[:,:,None,None]-bg)*alpha
        # The same background without the target provides a negative.
        batch=torch.cat([fg,bg])
        h=model.cnn[:4](batch+torch.randn_like(batch)*.006)
        logits=model.attention(h)
        target=torch.cat((alpha,torch.zeros_like(alpha)))
        prob=logits.sigmoid()
        dims=(1,2,3)
        dice=1-(2*(prob*target).sum(dims)+1)/(prob.square().sum(dims)+target.square().sum(dims)+1)
        loss=F.binary_cross_entropy_with_logits(logits,target)+.12*dice.mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        if k%400==0:
            print(k,loss.item(),flush=True)
    # Train the learned presence and action heads on both kinds of scene.
    from image_actor import fit_head
    fit_head(model,device)


if __name__=='__main__':
    source,dest=map(Path,sys.argv[1:])
    visual.torch=torch
    torch.set_num_threads(4)
    device='cuda' if torch.cuda.is_available() else 'cpu'
    data=json.loads((source/'visual.json').read_text())
    torch.manual_seed(data['seed']+91021)
    model=visual.load_weights(source/'visual.json',device)
    if not hasattr(model,'context'):
        raise ValueError('Train a contextual policy first')
    if not data.get('paired_steps'):
        refine(model,device,3200)
    from image_actor import fit_head
    torch.manual_seed(data['seed']+12909)
    fit_head(model,device,calibrate=True)
    data['calibration_steps']=1800
    data['paired_steps']=3200
    data['weights']={k:v.detach().tolist() for k,v in model.state_dict().items()}
    (dest/'visual.json').write_text(json.dumps(data,allow_nan=False))
