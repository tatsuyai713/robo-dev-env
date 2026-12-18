"""Moving sphere, S1 egocentric camera and visual PPO. Camera and joint feedback."""
import argparse
import json
import math
from pathlib import Path
import sys
import numpy as np

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1]
sys.path[:0] = [str(SDK/'sim/learning/s1'), str(SDK/'robot/s1/ros2/s1_ros2')]
DT = .05
SPEED = 1.5
OMEGA = math.pi/2
SCHEMA = 's1-ball-640x360-yuy2-e2e-ppo-v8'


def camera(x, y, z, yaw, pitch, color, labels=False, background=None):
    """Pinhole camera. Ray/sphere intersection in camera coordinates, +x forward, +y left."""
    c, s = yaw.cos(), yaw.sin()
    depth, right = c*x+s*y, s*x-c*y
    c, s = pitch.cos(), pitch.sin()
    depth, down = c*depth-s*z, -s*depth-c*z
    u = (torch.arange(640, device=x.device)[None, None, :]-320)/480
    v = (torch.arange(360, device=x.device)[None, :, None]-180)/480
    dot = depth[:, None, None]+right[:, None, None]*u+down[:, None, None]*v
    delta = dot.square()-(1+u*u+v*v)*(x*x+y*y+z*z-.05**2)[:, None, None]
    # BT.601 limited range, two adjacent pixels share chroma in Y0 U Y1 V order.
    inside = (dot > 0) & (delta >= 0)
    r, g, b = color.unbind(1)
    luma = 16+.257*r+.504*g+.098*b
    cb = -.148*r-.291*g+.439*b
    cr = .439*r-.368*g-.071*b
    count = inside[:, :, 0::2].float()+inside[:, :, 1::2]
    out = torch.empty((len(x), 360, 1280), device=x.device, dtype=torch.uint8)
    if background is None:
        base_y,base_u,base_v=32+8*v,128,128
    else:
        base_y,uv=background
        base_u,base_v=uv.unbind(1)
    out[:, :, ::2] = torch.where(inside, luma[:, None, None], base_y).round()
    out[:, :, 1::4] = (base_u*(1-count*.5)+count*.5*(128+cb[:, None, None])).round()
    out[:, :, 3::4] = (base_v*(1-count*.5)+count*.5*(128+cr[:, None, None])).round()
    return (out,inside) if labels else out


def load_weights(path, device):
    from image_actor import ImageActor
    data = json.loads(path.read_text())
    if data['schema'] != SCHEMA or data['camera'] != dict(width=640, height=360, step=1280, encoding="yuv422_yuy2"):
        raise ValueError("Expected a trained YUY2 image CNN policy")
    actor = ImageActor(contextual="context.0.weight" in data["weights"])
    actor.load_state_dict({k:torch.tensor(v) for k,v in data['weights'].items()})
    if not all(torch.isfinite(w).all() for w in actor.state_dict().values()):
        raise ValueError("invalid weights")
    return actor.to(device).eval()


class Scene:
    def __init__(self, engine, count, device):
        import batch
        self.n, self.device = count, device
        if engine == 'isaac':
            from engines import Isaac
            self.body = batch.IsaacBodies(Isaac(count, device), count)
        else:
            workers = batch.Workers('mujoco', count, min(8, count))
            self.body = batch.TensorView(workers, batch.Torch('cpu'))

    def reset(self, seed):
        g = torch.Generator(device=self.device).manual_seed(seed)
        def rand():
            return torch.rand(self.n, device=self.device, generator=g)
        self.pan = torch.zeros(self.n, device=self.device)
        self.tilt = self.pan.clone()
        self.state = self.body.place(self.pan, self.pan, self.pan)
        self.origin = .56+1.12*rand()
        self.phase = 6.28*rand()
        self.drift = .65+.65*rand()
        palette = torch.tensor([[225,35,35], [25,215,40], [30,55,225],
                                [230,210,25], [220,35,180], [25,195,215]], device=self.device)
        offset = seed % 6 if self.n < 6 else 0
        self.color = palette[(torch.arange(self.n, device=self.device)+offset)%6]*(.75+.25*rand()[:, None])
        from backgrounds import backdrop
        self.background = backdrop(self.n,self.device,seed+230017)
        self.step_id = 0
        self.previous = torch.zeros((self.n, 3), device=self.device)
        return self.observe()

    def observe(self):
        # Independent 3-D target trajectory in world space, sampled at camera time.
        t = self.phase + self.step_id*DT*self.drift
        self.ball = torch.stack((self.origin+.09*t.sin(), .19*t.cos(),
                                 .068*(t*1.4).sin()), dim=1)
        x, y, z = self.ball.unbind(1)
        self.image, mask = camera(x-self.state['x'].float(), y-self.state['y'].float(), z,
                            self.state['yaw'].float()+self.pan, self.tilt, self.color, labels=True, background=self.background)
        # Renderer labels are private to scoring, never supplied to the actor.
        n = mask.sum((1,2)).float()
        cx = (mask.sum(1)*torch.arange(640,device=self.device)).sum(1)/n.clamp_min(1)
        cy = (mask.sum(2)*torch.arange(360,device=self.device)).sum(1)/n.clamp_min(1)
        self.visible = n>=384
        self.features = torch.stack(((cx-320)/64,(cy-180)/48,((n*4/math.pi).sqrt()-64)/20),1)
        return self.image

    def step(self, action, prediction):
        from image_actor import visible
        active = visible(prediction)
        # Training and evaluation use the same continuous body and gimbal rates.
        self.led = ((action[:, 3:6].tanh()+1)*127.5).round()*active[:, None]
        # LED actions do not affect chassis dynamics: their immediate rewards
        # have separate clipped PPO ratios, avoiding motion credit leakage.
        self.led_reward = -((self.led-self.color)/255).square()*self.visible[:, None]
        a = action[:, :3].tanh()
        before = self.features
        was_visible = self.visible
        a = a * active[:, None]
        vx = a[:, 2]
        lateral, rotation = action[:,6:8].tanh().unbind(1)
        lateral = lateral*active
        turn = OMEGA*rotation*active
        head_yaw = OMEGA*a[:,0]
        norm = (vx.square()+lateral.square()).sqrt().clamp_min(1)
        self.pan = (self.pan+DT*head_yaw).clamp(-math.radians(250), math.radians(250))
        self.tilt = (self.tilt+DT*OMEGA*a[:, 1]).clamp(-math.radians(35), math.radians(20))
        drive = torch.stack((SPEED*vx/norm, SPEED*lateral/norm, turn), 1)
        self.drive = drive
        self.body.drive(drive)
        self.state = self.body.step(DT)
        self.step_id += 1
        self.observe()
        obs = self.features
        # Reward changes caused by the action and by target motion, from the NEXT image.
        error = obs[:, :3].abs().sum(1)
        progress = (before[:, :3].abs()-obs[:, :3].abs()) * a.new_tensor([3., 3., 5.])
        reward = progress.sum(1) - .35*error - .02*(a-self.previous).square().sum(1)
        # Reward approach even during simultaneous gimbal correction.
        radial = -torch.tanh(.55*before[:, 2])
        angular = torch.tanh(before[:,:2]*before.new_tensor([-.4,.4]))
        reward -= (a[:,:2]-angular).square().sum(1)
        reward -= 2.5*(vx-radial).square() + .6*obs[:, 2].abs()
        reward = torch.where(self.visible & was_visible, reward, -6.)
        self.previous = a
        return self.image, reward


def train(env, args):
    from image_actor import ImageActor, pixels, warmup
    actor = ImageActor(contextual=True).to(env.device)
    split = args.operation=='train-plan'
    if split:
        from image_actor import fit_head
        checkpoint=json.loads((args.folder/'vision.json').read_text())
        if checkpoint['schema']!='s1-ball-encoder-20-v1':
            raise ValueError('Invalid vision checkpoint')
        params=actor.state_dict()
        keys={k for k in params if not k.startswith('head.')}
        if set(checkpoint['weights'])!=keys:
            raise ValueError('Unexpected encoder weights')
        params.update({k:torch.tensor(v) for k,v in checkpoint['weights'].items()})
        actor.load_state_dict(params)
        actor.cnn.requires_grad_(False)
        actor.context.requires_grad_(False)
        fit_head(actor,env.device)
        fit_head(actor,env.device,calibrate=True)
    else:
        warmup(actor, env.device)
    trace = []
    value = torch.nn.Sequential(torch.nn.Linear(8, 32), torch.nn.Tanh(),
                                torch.nn.Linear(32, 1)).to(env.device)
    opt = torch.optim.Adam([dict(params=[v for k,v in actor.named_parameters() if not k.startswith(('cnn.','context.'))], lr=.00006),
                            dict(params=list(actor.cnn.parameters())+list(actor.context.parameters()), lr=.00001),
                            dict(params=value.parameters(), lr=.02)])
    for iteration in range(args.iterations):
        std = torch.tensor([max(.08, .38*(1-iteration/args.iterations))]*3+[max(.06, .36*(1-iteration/args.iterations))]*3+[.08]*2, device=env.device)
        with torch.no_grad():
            obs = env.reset(args.seed+iteration)
            batch = []
            for _ in range(48):
                # Cache only the fixed input pooling, recompute all learned layers in PPO.
                image = pixels(obs)
                pan = env.pan
                prediction = actor.policy(image,pan)
                dist = torch.distributions.Normal(prediction[:,:8], std)
                action = dist.sample()
                nxt, reward = env.step(action, prediction)
                batch.append((image, action, dist.log_prob(action), reward, env.led_reward,
                              value(prediction[:,:8].abs()).flatten(),prediction[:,:8],pan))
                trace.append(torch.cat((env.state['x'][:,None],env.state['y'][:,None],
                                        env.state['yaw'][:,None],env.pan[:,None],env.tilt[:,None],
                                        env.ball,env.color,env.led),1).float())
                obs = nxt
            x, actions, old, rewards, led_rewards, values, critic_input, pans = map(torch.stack, zip(*batch))
            adv = torch.zeros_like(rewards)
            last = torch.zeros_like(reward)
            for k in reversed(range(len(batch))):
                delta = rewards[k]-values[k]
                if k+1 < len(batch):
                    delta += .97*values[k+1]
                last = delta+.97*.92*last
                adv[k] = last
            returns = values+adv
            adv = (adv-adv.mean())/(adv.std()+1e-6)
            color_adv = led_rewards-led_rewards.mean((0,1), keepdim=True)
            color_adv = color_adv / (color_adv.std((0,1), keepdim=True)+1e-6)
        for _ in range(6):
            # Mini-batches keep the full-resolution input path within embedded GPU memory.
            idx = torch.randperm(x.shape[0]*x.shape[1],device=env.device)[:160]
            logits = actor.policy(x.flatten(0,1)[idx],pans.flatten()[idx])[:,:8]
            logp = torch.distributions.Normal(logits, std).log_prob(actions.flatten(0,1)[idx])
            diff = logp-old.flatten(0,1)[idx]
            ratio = diff[..., [0,1,2,6,7]].sum(-1).exp()
            color_ratio = diff[..., 3:6].exp()
            ca, ma = color_adv.flatten(0,1)[idx], adv.flatten()[idx]
            color_loss = -torch.minimum(color_ratio*ca, color_ratio.clamp(.8,1.2)*ca).mean()
            policy = -torch.minimum(ratio*ma, ratio.clamp(.8, 1.2)*ma).mean()
            critic = (value(critic_input.abs()).squeeze(-1)-returns).square().mean()
            opt.zero_grad()
            (policy+color_loss+.5*critic).backward()
            torch.nn.utils.clip_grad_norm_(actor.parameters(), 1.)
            opt.step()
        metrics = dict(iteration=iteration+1, reward=rewards.mean().item(), led_mse=-led_rewards.mean().item())
        with (args.folder/'metrics.jsonl').open('a') as out:
            print(json.dumps(metrics, allow_nan=False), file=out)
        print(metrics, flush=True)
    np.savez_compressed(args.folder/'field.npz', trace=torch.stack(trace).cpu().numpy().reshape(args.iterations,48,env.n,14), dt=DT)
    return dict(weights={k:v.detach().tolist() for k,v in actor.state_dict().items()})


def play(env, args):
    from image_actor import visible as detected
    weights = load_weights(args.folder/'visual.json', env.device)
    report = {}
    from backgrounds import backdrop
    with torch.no_grad():
        empty=0
        for k in range(16):
            bg=backdrop(env.n,env.device,args.seed+800000+k)
            z=torch.zeros(env.n,device=env.device)
            blank=camera(z-1,z,z,z,z,z[:,None].expand(-1,3),background=bg)
            empty+=int(detected(weights(blank,z)).sum())
        report['background_only']=dict(false_positives=empty,total=16*env.n)
    with torch.no_grad():
        for mode in ('idle', 'policy'):
            obs = env.reset(args.seed+100043)
            frames, samples = [], []
            commands = []
            detections = []
            for _ in range(120):
                prediction = weights(obs,env.pan)
                detections.append(detected(prediction))
                raw = prediction[:,:8] if mode == 'policy' else torch.zeros_like(prediction[:,:8])
                truth = env.features
                visible = env.visible
                frames.append(env.image[0].clone())
                nxt, reward = env.step(raw,prediction)
                commands.append(env.drive.clone())
                error = (truth*truth.new_tensor([64,48,20])).abs()
                samples.append(torch.cat((error, visible[:,None], env.led, env.previous,
                                          reward[:,None]), 1))
                obs = nxt
            s = torch.stack(samples)
            valid = s[:,:,3].bool()
            mae = (s[:,:,4:7]-env.color).abs()[valid].mean()
            cmd = torch.stack(commands)
            off = valid & (s[:,:,0]>16) & (s[:,:,9]>0)
            found = torch.stack(detections)
            report[mode] = dict(cnn_detected=int((found & valid).sum()), visible_frames=int(valid.sum()),
                                false_positives=int((found & ~valid).sum()), off_axis_forward=int(off.sum()), diagonal=int((off & (cmd[:,:,1].abs()>.001)).sum()), led_mae=mae.item(), visible=valid.float().mean().item(),
                                xy_d_mae=s[valid][:,:3].mean(0).tolist(),
                                reward=s[:,:,10].mean().item(),
                                rotation=int((cmd[:,:,2].abs()>.001).sum()), forward=int((s[:,:,9]>0).sum()), reverse=int((s[:,:,9]<0).sum()))
        # Freeze the sphere on each side and measure body displacement, not just commands.
        for side, phase in [('left', 0.), ('right', math.pi)]:
            env.reset(args.seed+100043)
            env.origin.fill_(1.05)
            env.phase.fill_(phase)
            env.drift.zero_()
            obs = env.observe()
            def distance():
                return torch.hypot(env.ball[:,0]-env.state['x'], env.ball[:,1]-env.state['y'])
            initial = distance()
            y0 = env.state['y'].clone()
            for _ in range(48):
                pred = weights(obs,env.pan)
                obs, _ = env.step(pred[:,:8],pred)
            gain = initial-distance()
            lateral = (env.state['y']-y0)*(1 if side=='left' else -1)
            report[side] = dict(approach_m=gain.mean().item(), lateral_m=lateral.mean().item(),
                                passed=int(((gain>0) & (lateral>0)).sum()), total=env.n)
        path = args.folder/('play-'+args.engine)
        np.savez_compressed(path.with_suffix('.npz'), frames=torch.stack(frames).cpu().numpy(),
                            led=s[:,0,4:7].cpu().numpy(), target=env.color[0].cpu().numpy())
        path.with_suffix('.json').write_text(json.dumps(report, indent=2, allow_nan=False))
        print(report, flush=True)


def main(args):
    global torch
    import torch
    torch.manual_seed(args.seed)
    torch.set_num_threads(4)
    device = 'cuda:0' if args.engine == 'isaac' else 'cpu'
    if not 1 <= args.parallel <= 256 or not 1 <= args.iterations <= 10000:
        raise ValueError("invalid parallel or iterations")
    if args.operation=='train-vision':
        from image_actor import ImageActor,warmup
        actor=ImageActor(contextual=True).to(device)
        warmup(actor,device,vision_only=True)
        weights={k:v.detach().tolist() for k,v in actor.state_dict().items() if not k.startswith('head.')}
        (args.folder/'vision.json').write_text(json.dumps(dict(schema='s1-ball-encoder-20-v1',
            seed=args.seed,weights=weights),allow_nan=False))
        return
    env = Scene(args.engine, args.parallel, device)
    try:
        if args.operation in ('train','train-plan'):
            weights = train(env, args)
            data = dict(schema=SCHEMA, camera=dict(width=640, height=360, step=1280, encoding="yuv422_yuy2"), engine=args.engine, seed=args.seed, iterations=args.iterations,
                        parallel=args.parallel, **weights)
            if args.operation=='train-plan':
                import hashlib
                enc=(args.folder/'vision.json').read_bytes()
                if any(data['weights'][k]!=v for k,v in json.loads(enc)['weights'].items()):
                    raise ValueError('Encoder changed during planner training')
                plan=dict(schema='s1-ball-plan-20-v1',encoder_sha256=hashlib.sha256(enc).hexdigest(),
                          weights={k:v for k,v in data['weights'].items() if k.startswith('head.')})
                (args.folder/'plan.json').write_text(json.dumps(plan,allow_nan=False))
            (args.folder/'visual.json').write_text(json.dumps(data, indent=2, allow_nan=False))
        else:
            play(env, args)
    finally:
        env.body.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('operation', choices=['train','train-vision','train-plan','play'])
    parser.add_argument('folder', type=Path)
    parser.add_argument('--engine', choices=['mujoco','isaac'], required=True)
    parser.add_argument('--iterations', type=int, default=24)
    parser.add_argument('--parallel', type=int, default=16)
    parser.add_argument('--seed', type=int, default=43)
    args = parser.parse_args()
    if args.engine == 'isaac':
        from isaaclab.app import AppLauncher
        sys.argv[1:] = []
        launcher = AppLauncher(headless=True, device='cuda:0')
    main(args)
    if args.engine == 'isaac':
        launcher.app.close(skip_cleanup=True)
