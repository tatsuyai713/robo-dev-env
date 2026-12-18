"""Check full color image input and PPO gradients to the convolution kernel."""
from pathlib import Path
import sys

import pytest

torch=pytest.importorskip("torch")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"examples/s1-ball-follow"))
import visual
from image_actor import ImageActor, pixels
visual.torch=torch


def test_yuy2_policy_actions():
    torch.manual_seed(43)
    z=torch.zeros(3)
    frame=visual.camera(z+.75,z,z,z,z,torch.tensor([[225,35,35],[30,55,225],[125,125,125]]))
    assert frame.shape==(3,360,1280) and frame.dtype==torch.uint8
    with pytest.raises(ValueError):
        pixels(frame[:,:,:640])
    with pytest.raises(ValueError):
        ImageActor()(torch.zeros(3,6),z)
    actor=ImageActor()
    pan=torch.tensor([.25,-.25,0.],requires_grad=True)
    pred=actor(frame,pan)
    assert pred.shape==(3,12)
    for i in range(8):
        grad,joint=torch.autograd.grad(pred[:,i].sum(),(actor.cnn[0].weight,pan),retain_graph=True)
        assert grad.abs().max()>0 and joint.abs().max()>0
    loss=-torch.distributions.Normal(pred[:,:8],.3).log_prob(torch.ones(3,8)).mean()
    loss.backward()
    for layer in (actor.cnn[0],actor.cnn[2],actor.cnn[4]):
        assert torch.isfinite(layer.weight.grad).all()
        assert layer.weight.grad.abs().max()>0


def test_camera_input_all_pixels():
    frame=torch.full((1,360,1280),128,dtype=torch.uint8)
    baseline=pixels(frame)
    for pos in range(4):
        changed=frame.clone()
        changed[0,-1,-4+pos]=255
        assert (pixels(changed)!=baseline).sum()==1

def test_pitch_projection():
    z=torch.zeros(1)
    def center(pitch):
        _,mask=visual.camera(z+.75,z,z-.05,z,z+pitch,torch.tensor([[20,50,220]]),labels=True)
        return mask.nonzero()[:,1].float().mean()
    assert center(0)>180
    assert abs(center(.06)-180)<abs(center(0)-180)


def test_mirror_and_direct_commands():
    from image_actor import Deploy
    actor=ImageActor()
    features=torch.randn(12,21)
    mirror=features.clone()
    mirror[:,[15,20]]*=-1
    out=actor.decode(features)
    expected=out.clone()
    expected[:,[0,6,7,9]]*=-1
    torch.testing.assert_close(actor.decode(mirror),expected)
    with torch.no_grad():
        actor.head[4].weight[8].zero_()
        actor.head[4].bias[8]=1
        frame=torch.randint(256,(2,360,1280),dtype=torch.uint8)
        pan=torch.tensor([.1,-.3])
        deploy=Deploy(actor)
        cmd,_=deploy(frame,pan)
        assert cmd.shape==(2,8) and cmd.abs().sum()>0
        actor.head[4].weight[9:].fill_(10.)
        torch.testing.assert_close(deploy(frame,pan)[0],cmd)
        actor.head[4].bias[8]=-1
        assert torch.count_nonzero(deploy(frame,pan)[0])==0


def test_background_randomization_and_target_labels():
    from backgrounds import backdrop
    z=torch.zeros(3)
    color=torch.tensor([[225,35,35],[25,215,40],[30,55,225]])
    bg=backdrop(3,'cpu',126)
    replay=backdrop(3,'cpu',126)
    changed=backdrop(3,'cpu',127)
    assert all(torch.equal(a,b) for a,b in zip(bg,replay))
    assert all(not torch.equal(a,b) for a,b in zip(bg,changed))
    assert not torch.equal(bg[0][0],bg[0][1])
    assert bg[1].float().std()>10
    args=(z+.75,z,z,z,z,color)
    plain,mask=visual.camera(*args,labels=True)
    scene,actual=visual.camera(*args,labels=True,background=bg)
    assert torch.equal(actual,mask)
    assert torch.equal(scene[:,:,::2][mask],plain[:,:,::2][mask])
    assert torch.equal(scene[:,:,::2][~mask],bg[0][~mask])
    blank=visual.camera(z-1,z,z,z,z,color,background=bg)
    assert torch.equal(blank[:,:,1::4],bg[1][:,0])
    assert torch.equal(blank[:,:,3::4],bg[1][:,1])
    assert not torch.equal(scene,blank)


def test_context_receives_policy_gradients():
    from backgrounds import backdrop
    torch.manual_seed(22)
    model=ImageActor(contextual=True)
    zero=torch.zeros(2)
    rgb=torch.tensor([[30,55,225],[25,215,40]])
    frames=visual.camera(zero+.9,zero,zero,zero,zero,rgb,background=backdrop(2,'cpu',77))
    model(frames,zero)[:,:8].square().sum().backward()
    for param in model.context.parameters():
        assert torch.isfinite(param.grad).all() and param.grad.abs().sum()>0


def test_pair_preserves_policy():
    actor=ImageActor(contextual=True).eval()
    pan=torch.tensor([-.2,.4])
    image=torch.rand(2,3,45,80)
    with torch.no_grad():
        features=actor.encode(image)
        assert features.shape==(2,20)
        torch.testing.assert_close(actor.decode(torch.cat((features,pan[:,None]),1)),
                                   actor.policy(image,pan))


def test_pair_only_uses_lwrcl_transport():
    folder=Path(visual.__file__).parent/'pair'
    source=''.join(p.read_text() for p in folder.glob('*.hpp'))
    # Only the rclcpp API: shared memory comes from LWRCL underneath.
    assert 'create_publisher<Image>' in source and 'create_subscription<Image>' in source
    assert 'lwrcl::DeliveryPath::SharedMemory' in source
    for direct in ('zenoh::','lwrcl::shm','lwrcl::native','robot::zero_copy','shm_open(', 'mmap(', 'socket('):
        assert direct not in source


def test_pair_rejects_different_encoder(tmp_path):
    import hashlib
    import json
    import pair
    raw=json.dumps(dict(schema='s1-ball-encoder-20-v1',weights={'cnn':[1]})).encode()
    (tmp_path/'vision.json').write_bytes(raw)
    digest=hashlib.sha256(raw).hexdigest()
    (tmp_path/'plan.json').write_text(json.dumps(dict(schema='s1-ball-plan-20-v1',
        encoder_sha256=digest, weights={'head':[2]})))
    (tmp_path/'visual.json').write_text(json.dumps(dict(weights={'cnn':[1],'head':[2]})))
    assert pair.state(tmp_path)==digest
    (tmp_path/'vision.json').write_bytes(raw.replace(b'[1]',b'[3]'))
    with pytest.raises(ValueError, match='Incompatible'):
        pair.state(tmp_path)
