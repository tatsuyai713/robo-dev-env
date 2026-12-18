"""Train the sliding window detector on synthetic bright balls and distractors."""
from pathlib import Path
import torch
from torch import nn

def batch(n):
    y, x = torch.meshgrid(torch.arange(12)-5.5, torch.arange(12)-5.5, indexing='ij')
    def rand():
        return torch.rand(n,1,1)
    kind = torch.randint(0,6,(n,1,1))
    dx,dy = (rand()-.5)*2.6,(rand()-.5)*2.6
    x = x-dx-(kind==2)*(2.5+rand()*4)*torch.sign(dx)
    y = y-dy
    r=3.4+rand()*1.3
    d=torch.sqrt(x*x+y*y)
    mask=torch.where(kind==3,torch.maximum(x.abs(),y.abs()),d)
    mask=torch.where(kind==4,(x+rand()*y).abs(),mask)
    mask=torch.where(kind==5,x,mask)
    background=20+90*rand()+x*(rand()-.5)*5+y*(rand()-.5)*5
    brightness=(r-mask+.5).clamp(0,1)*(90+110*rand())*(kind!=1)
    img=(background+brightness+torch.randn_like(x)*10).clamp(0,255)
    return ((img-img.mean((1,2),keepdim=True))/128).flatten(1), (kind==0).float().view(n,1)

def main():
    torch.manual_seed(73)
    torch.set_num_threads(3)
    net=nn.Sequential(nn.Linear(144,32),nn.ReLU(),nn.Linear(32,1))
    opt=torch.optim.Adam(net.parameters(),lr=.005)
    for _ in range(900):
        x,y=batch(256)
        loss=nn.functional.binary_cross_entropy_with_logits(net(x),y)
        opt.zero_grad()
        loss.backward()
        opt.step()
    with torch.no_grad():
        x,y=batch(4096)
        pred=net(x)>4
        print('positive',int(y.sum()),'tp',int((pred*y).sum()),'fp',int((pred*(1-y)).sum()))
        with Path(__file__).with_name('weights.hpp').open('w') as f:
            print('#pragma once\nnamespace ball {', file=f)
            for name,w in [('weights', net[0].weight.T),('bias',net[0].bias),('head',net[2].weight),('offset',net[2].bias)]:
                print('alignas(16) inline constexpr float '+name+'[] = {',file=f)
                for row in w.reshape(-1,8 if w.numel()>1 else 1):
                    print(','.join(f'{v:.9e}f' for v in row)+',',file=f)
                print('};',file=f)
            print('}',file=f)
if __name__=='__main__':
    main()
