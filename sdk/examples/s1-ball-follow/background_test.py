"""Evaluate paired images on the CPU so both engines see identical inputs."""
import json
import sys
from pathlib import Path

import torch

import visual
from backgrounds import backdrop
from image_actor import visible


@torch.no_grad()
def evaluate(folder):
    visual.torch=torch
    actor=visual.load_weights(folder/'visual.json','cpu')
    n=12
    z=torch.zeros(n)
    rgb=torch.tensor([[225,35,35],[25,215,40],[30,55,225],[230,210,25],
                      [220,35,180],[25,195,215]]*2)
    x=torch.linspace(.55,1.45,n)
    fp=found=localized=0
    for i in range(24):
        bg=backdrop(n,'cpu',985103+i)
        y=(torch.arange(n).roll(i)-5.5)*.024
        frames,mask=visual.camera(x,y,z,z,z,rgb,labels=True,background=bg)
        empty=visual.camera(z-1,z,z,z,z,rgb,background=bg)
        out=actor(torch.cat((frames,empty)),z.repeat(2))
        active=visible(out)
        cx=(mask.sum(1)*torch.arange(640)).sum(1)/mask.sum((1,2))
        cy=(mask.sum(2)*torch.arange(360)).sum(1)/mask.sum((1,2))
        error=torch.hypot(320+out[:n,9]*128-cx,180+out[:n,10]*96-cy)
        fp+=int(active[n:].sum())
        found+=int(active[:n].sum())
        localized+=int((active[:n] & (error<16)).sum())
    return dict(pairs=n*24,detected=found,center_error_under_16px=localized,false_positives=fp)


if __name__=='__main__':
    torch.set_num_threads(4)
    folder=Path(sys.argv[1])
    result=json.dumps(evaluate(folder),indent=2)
    (folder/'background-test.json').write_text(result+'\n')
    print(result)
