"""Evaluate paired images on the CPU so both engines see identical inputs."""
import json
import sys
from pathlib import Path

import torch

import visual
from backgrounds import backdrop, floors, muzzles
from image_actor import pixels


@torch.no_grad()
def evaluate(folder):
    """Detections of the vision network and of the plan node (vision plus its floor check) on 288 pairs of a
    background with and without a floor ball."""
    visual.torch=torch
    vision=visual.load_vision(folder,'cpu')
    n=12
    z=torch.zeros(n)
    rgb=torch.tensor([[225,35,35],[25,215,40],[30,55,225],[230,210,25],
                      [220,35,180],[25,195,215]]*2)
    # Balls on the floor 0.45-1.5 m from the chassis centre, the gimbal tilted onto them (optics.py);
    # floors and the blaster muzzle as in training.
    x=torch.linspace(.45,1.5,n)
    tilt=torch.tensor([visual.aim(d)[0] for d in x.tolist()])
    height=z+visual.BALL_RADIUS-visual.PAN_HEIGHT
    fp=found=localized=raw_fp=0
    for i in range(24):
        bg=backdrop(n,'cpu',985103+i)
        g=torch.Generator().manual_seed(985103+i)
        floor=floors(n,'cpu',g)
        floor['x0'],floor['y0']=z,z
        muzzle=muzzles(n,'cpu',g)
        y=(torch.arange(n).roll(i)-5.5)*.024*x
        frames,mask=visual.camera(x,y,height,z,tilt,rgb,labels=True,background=bg,floor=floor,muzzle=muzzle)
        empty=visual.camera(z-1,z,height,z,tilt,rgb,background=bg,floor=floor,muzzle=muzzle)
        out=vision.detect(pixels(torch.cat((frames,empty))))
        active=visual.seen(out,tilt.repeat(2))
        cx=(mask.sum(1)*torch.arange(640)).sum(1)/mask.sum((1,2))
        cy=(mask.sum(2)*torch.arange(360)).sum(1)/mask.sum((1,2))
        error=torch.hypot(out[:n,1]-cx,out[:n,2]-cy)
        raw_fp+=int((out[n:,0]>0).sum())
        fp+=int(active[n:].sum())
        found+=int(active[:n].sum())
        localized+=int((active[:n] & (error<16)).sum())
    return dict(pairs=n*24,detected=found,center_error_under_16px=localized,false_positives=fp,
                vision_only_false_positives=raw_fp)


if __name__=='__main__':
    torch.set_num_threads(4)
    folder=Path(sys.argv[1])
    result=json.dumps(evaluate(folder),indent=2)
    (folder/'background-test.json').write_text(result+'\n')
    print(result)
    r=json.loads(result)
    print(f"球ありの画像で反応: {r['detected']}/{r['pairs']}、そのうち中心の推定が 16 画素以内: "
          f"{r['center_error_under_16px']}、背景だけの画像で反応（誤検出）: {r['false_positives']}/{r['pairs']}"
          f"（床の確認の前、認識のネットだけでは {r['vision_only_false_positives']}）")
    print('反応は、計画ノードと同じく、認識のネットが「見えている」と答え、床の確認にも通ったものです。')
    print('合否の線はありません。学習名どうしで比べ、反応が減らずに誤検出が減っていれば良くなっています。')
