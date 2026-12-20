"""Ball-follow training: the S1 camera renderer, the moving floor ball, the recognition stage (train-vision)
and the plan stage (train-plan, PPO on the detection). Camera and joint feedback."""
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
from optics import *  # noqa: E402,F403  camera, gimbal and ball geometry, result formats
VISIBLE_AREA = math.pi/4*14**2
SIZE_SCALE = 20*STOP_DIAMETER/64  # the former 20 px per unit at a 64 px target
# OPTICS (optics.py) is recorded in vision.json and plan.json: the camera model the result was trained with.


def camera(x, y, z, yaw, pitch, color, labels=False, background=None, floor=None, muzzle=None):
    """S1 gimbal camera (optics.py): pinhole f = FOCAL, ray/sphere intersection, YUY2 output.

    x, y, z: ball centre relative to the pan/tilt pivot, world axes (x forward, y left, z up).
    yaw: gimbal heading (body yaw + pan, +left); pitch: tilt (+down). The camera is CAM_FORWARD ahead
    of and CAM_UP above the tilt axis, its optical axis CAM_UPTILT above the gimbal axis.
    floor: None or backgrounds.floors() dict plus x0, y0 (pivot world position): a textured floor
    PAN_HEIGHT below the pivot, up to a wall distance, in front of the backdrop.
    muzzle: None or backgrounds.muzzles() dict: the robot's own blaster muzzle at the bottom centre.
    """
    f = lambda v: torch.as_tensor(v, device=x.device, dtype=torch.float32)
    x, y, z, yaw, pitch = map(f, (x, y, z, yaw, pitch))
    cy, sy = yaw.cos(), yaw.sin()
    fwd = CAM_FORWARD*pitch.cos()+CAM_UP*pitch.sin()
    up = CAM_UP*pitch.cos()-CAM_FORWARD*pitch.sin()
    axis = pitch-CAM_UPTILT  # optical axis angle below the horizontal
    ca, sa = axis.cos(), axis.sin()
    # Camera axes in the world: depth (ca cy, ca sy, -sa), right (sy, -cy, 0), down (-sa cy, -sa sy, -ca).
    px, py, pz = x-fwd*cy, y-fwd*sy, z-up
    depth = ca*(cy*px+sy*py)-sa*pz
    right = sy*px-cy*py
    down = -sa*(cy*px+sy*py)-ca*pz
    u = (torch.arange(WIDTH, device=x.device)[None, None, :]-WIDTH/2)/FOCAL
    v = (torch.arange(HEIGHT, device=x.device)[None, :, None]-HEIGHT/2)/FOCAL
    e = lambda t: t[:, None, None]
    dot = e(depth)+e(right)*u+e(down)*v
    delta = dot.square()-(1+u*u+v*v)*e(px*px+py*py+pz*pz-BALL_RADIUS**2)
    inside = (dot > 0) & (delta >= 0)
    # BT.601 limited range, two adjacent pixels share chroma in Y0 U Y1 V order.
    r, g, b = f(color).unbind(1)
    luma = 16+.257*r+.504*g+.098*b
    cb = 128-.148*r-.291*g+.439*b
    cr = 128+.439*r-.368*g-.071*b
    n = len(x)
    if background is None:
        base_y = (32+8*v).expand(n, HEIGHT, WIDTH)
        base_u = base_v = torch.full((n, HEIGHT, WIDTH), 128., device=x.device)
    else:
        base_y, uv = background
        base_y = base_y.float()
        base_u, base_v = uv.float().repeat_interleave(2, -1).unbind(1)
    if floor is not None:
        # Ray direction (1, u, v) in camera axes; floor plane PAN_HEIGHT below the pivot.
        dz = -e(sa)-v*e(ca)
        t = e(PAN_HEIGHT+up)/(-dz).clamp_min(1e-6)
        hx = e(fwd*cy)+t*(e(ca*cy)+u*e(sy)-v*e(sa*cy))
        hy = e(fwd*sy)+t*(e(ca*sy)-u*e(cy)-v*e(sa*sy))
        reach = (hx*e(cy)+hy*e(sy)-e(fwd)).clamp_min(0)  # ahead of the camera: a straight wall
        hit = (dz < 0) & (reach < e(floor['wall'])) & e(floor['on'])
        wx, wy = (hx+e(floor['x0']))/e(floor['tile']), (hy+e(floor['y0']))/e(floor['tile'])
        check = torch.where((wx.floor()+wy.floor()) % 2 == 0, 1., -1.)
        shade = 1+e(floor['contrast'])*check*(1-reach/e(floor['wall'])).clamp(0, 1)
        base_y = torch.where(hit, (e(floor['y'])*shade).clamp(16, 235), base_y)
        base_u = torch.where(hit, e(floor['u']), base_u)
        base_v = torch.where(hit, e(floor['v']), base_v)
        # 線だけを床の世界座標で描きます。車体が移動しても線は同じ場所に残ります。
        lines = floor.get('lines')
        if lines:
            half = lines['width']/2
            mark = torch.zeros_like(hit)
            for coord, values in ((wx, lines['x']), (wy, lines['y'])):
                for value in values:
                    mark |= (coord-value).abs() <= half
            mark &= hit
            if floor.get('court'):
                mark &= (wx.abs() <= 1.52) & (wy.abs() <= 1.52)
            base_y = torch.where(mark, 235., base_y)
            base_u = torch.where(mark, 128., base_u)
            base_v = torch.where(mark, 128., base_v)
    ys = torch.where(inside, e(luma), base_y)
    us = torch.where(inside, e(cb), base_u)
    vs = torch.where(inside, e(cr), base_v)
    if muzzle is not None:
        ring, bore = muzzle_masks(x.device)
        on = e(muzzle['on'])
        for mask, (my, mu, mv) in ((ring, muzzle['ring']), (bore, muzzle['bore'])):
            m = mask & on
            ys, us, vs = torch.where(m, e(my), ys), torch.where(m, e(mu), us), torch.where(m, e(mv), vs)
        inside = inside & ~((ring | bore) & on)
    out = torch.empty((n, HEIGHT, 2*WIDTH), device=x.device, dtype=torch.uint8)
    out[:, :, ::2] = ys.round()
    out[:, :, 1::4] = ((us[:, :, 0::2]+us[:, :, 1::2])/2).round()
    out[:, :, 3::4] = ((vs[:, :, 0::2]+vs[:, :, 1::2])/2).round()
    return (out,inside) if labels else out


def muzzle_masks(device):
    """Orange ring and grey bore of the blaster muzzle in the 640x360 image (optics.MUZZLE_*)."""
    yy, xx = torch.meshgrid(torch.arange(HEIGHT, device=device), torch.arange(WIDTH, device=device), indexing='ij')
    r = torch.hypot(xx-MUZZLE_U, yy-MUZZLE_V)
    return (r <= MUZZLE_OUTER) & (r > MUZZLE_INNER), r <= MUZZLE_INNER




RETRAIN = ('今の SDK で、新しい学習名で学習し直してください: '
           'bash sdk/training/ball-follow/sim.sh train 新しい学習名 --engine mujoco')


def load_result(folder, name, current):
    """vision.json or plan.json of a result folder, refused (ValueError, Japanese) unless it is the current format
    and was trained with the current camera model."""
    path = Path(folder)/name
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        raise ValueError(f'{path} がありません（学習名を確かめてください）') from None
    reason = accepted(data.get('schema'), current, data.get('optics'))
    if reason:
        raise ValueError(f'{path} は使えません。{reason}。{RETRAIN}')
    return data


def network(module, weights, device):
    module.load_state_dict({k: torch.tensor(v) for k, v in weights.items()}, strict=False)
    if not all(torch.isfinite(w).all() for w in module.state_dict().values()):
        raise ValueError('invalid weights')
    return module.to(device).eval()


def load_vision(folder, device):
    from image_actor import Vision
    data = load_result(folder, 'vision.json', ENCODER_SCHEMA)
    if set(data['weights']) != {k for k in Vision().state_dict() if k not in ('gx', 'gy')}:
        raise ValueError(f'{folder}/vision.json の重みの形が違います。{RETRAIN}')
    return network(Vision(), data['weights'], device)


def load_plan(folder, device):
    from image_actor import Plan
    data = load_result(folder, 'plan.json', PLAN_SCHEMA)
    if set(data['weights']) != set(Plan().state_dict()):
        raise ValueError(f'{folder}/plan.json の重みの形が違います。{RETRAIN}')
    return network(Plan(), data['weights'], device)


# The plan node's floor check (sdk/examples/s1-ball-follow/plan/floor.hpp: floor_angle_margin, floor_size_ratio,
# floor_size_slack, floor_edge_ratio, floor_diameter, on_floor), used in training and vision_score.
# tests/test_visual_ppo.py compares the constants and, compiled, the C++ on_floor on a grid of detections.
FLOOR_ANGLE_MARGIN, FLOOR_SIZE_RATIO, FLOOR_SIZE_SLACK, FLOOR_EDGE_RATIO = .06, 2., 8., 1.25


def floor_diameter(u, v, tilt, margin=FLOOR_ANGLE_MARGIN):
    """Apparent diameter (px) of a floor ball whose centre is seen at (u, v) with the gimbal at `tilt`, 0 above
    the horizon: floor.hpp floor_diameter with the camera of optics.py (tensors in, tensor out)."""
    tilt = torch.as_tensor(tilt, dtype=torch.float32, device=u.device)
    height = PAN_HEIGHT+CAM_UP*tilt.cos()-CAM_FORWARD*tilt.sin()
    axis = tilt-CAM_UPTILT
    right, down = (u-320)/FOCAL, (v-180)/FOCAL
    forward = axis.cos()-down*axis.sin()
    drop = axis.sin()+down*axis.cos()
    depression = torch.asin(drop/(forward.square()+drop.square()+right.square()).sqrt())+margin
    span = (height-BALL_RADIUS)/depression.sin()
    size = torch.where(span > BALL_RADIUS, 2*FOCAL*torch.asin((BALL_RADIUS/span).clamp(max=1)).tan(),
                       torch.full_like(span, 2*FOCAL))
    return torch.where(depression > 0, size, torch.zeros_like(size))


def on_floor(u, v, width, tilt):
    """floor.hpp on_floor with the camera of optics.py (tensors u, v, width in px; tilt in rad, scalar or tensor):
    False above the horizon or for a non-finite value; a detection touching the bottom edge may be up to
    FLOOR_EDGE_RATIO times the nearest floor ball still partly in view in its column; any other up to
    FLOOR_SIZE_RATIO times the floor ball at its own row, both plus FLOOR_SIZE_SLACK."""
    tilt = torch.as_tensor(tilt, dtype=torch.float32, device=u.device)
    expected = floor_diameter(u, v, tilt)
    edge = floor_diameter(u, torch.full_like(v, 360.), tilt)
    nearest = floor_diameter(u, 360+edge/2, tilt)
    touching = v+width/2 >= 360-FLOOR_SIZE_SLACK
    fits = torch.where(touching, width <= FLOOR_EDGE_RATIO*nearest+FLOOR_SIZE_SLACK,
                       width <= FLOOR_SIZE_RATIO*expected+FLOOR_SIZE_SLACK)
    finite = u.isfinite() & v.isfinite() & width.isfinite() & tilt.isfinite()
    return finite & (expected > 0) & fits


def seen(detection, tilt):
    """What the plan node treats as a ball: the vision network says seen, and the floor check passes."""
    return (detection[:, 0] > 0) & on_floor(detection[:, 1], detection[:, 2], detection[:, 3], tilt)


def plan_inputs(detection, pan, tilt):
    from image_actor import Plan
    return Plan.inputs(seen(detection, tilt), detection[:, 1], detection[:, 2], detection[:, 3], detection[:, 4:7],
                       pan, tilt)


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

    def reset(self, seed, *, ball_world=False, world=None):
        g = torch.Generator(device=self.device).manual_seed(seed)
        def rand():
            return torch.rand(self.n, device=self.device, generator=g)
        self.pan = torch.zeros(self.n, device=self.device)
        self.state = self.body.place(self.pan, self.pan, self.pan)
        # Ball on the floor, NEAR..FAR from the chassis centre (optics.py), oscillating +-.09 m. In a quarter of
        # the scenes it starts near the stopping distance (+-.12 m), so the robot is often at rest at the stopping
        # size, not only reaching it while still approaching.
        far = NEAR+.09+(FAR-NEAR-.18)*rand()
        near_stop = STOP_DISTANCE+.24*(rand()-.5)
        self.origin = torch.where(rand() < .25, near_stop, far)
        self.offset = (rand()-.5)*.3*self.origin
        self.phase = 6.28*rand()
        self.drift = .65+.65*rand()
        # Start with the gimbal roughly aimed at the ball (+-6 deg, within the tilt limits), or level
        # (tilt 0, as the app starts) in 40 % of the scenes whose ball is at least LEVEL_NEAR away: nearer,
        # a level camera sees the floor ball cut by the bottom edge or not at all (optics.py).
        aimed = torch.tensor([aim(d)[0] for d in self.origin.tolist()], device=self.device)
        aimed = (aimed+math.radians(12)*(rand()-.5)).clamp(-TILT_UP, TILT_DOWN)
        level = (rand() < .4) & (self.origin >= LEVEL_NEAR)
        self.tilt = torch.where(level, torch.zeros_like(aimed), aimed)
        from image_actor import PALETTE
        palette = torch.tensor(PALETTE, device=self.device)
        offset = seed % 6 if self.n < 6 else 0
        self.color = palette[(torch.arange(self.n, device=self.device)+offset)%6]*(.75+.25*rand()[:, None])
        from backgrounds import backdrop, floors, muzzles
        # 従来の ball_world=True/False 呼び出しも残し、世界を変えても球の初期条件は共通にします。
        if world:
            ball_world = world['name'] != 'clutter'
        self.background = None if ball_world else backdrop(self.n,self.device,seed+230017)
        g = torch.Generator(device=self.device).manual_seed(seed+417)
        self.floor = floors(self.n, self.device, g)
        self.muzzle = muzzles(self.n, self.device, g)
        if ball_world:
            # Match the app SIM's ball world: tiled floor, plain wall, no blaster.
            self.floor['on'].fill_(True)
            self.muzzle = None
        if world and 'wall' in world:
            from backgrounds import world_layers
            self.background, self.floor = world_layers(world, self.n, self.device)
        self.step_id = 0
        self.previous = torch.zeros((self.n, 3), device=self.device)
        self.led = torch.zeros((self.n, 3), device=self.device)
        return self.observe()

    def observe(self):
        # Independent 3-D target trajectory in world space, sampled at camera time.
        t = self.phase + self.step_id*DT*self.drift
        # World position of the ball centre (z = BALL_RADIUS: resting on the floor).
        self.ball = torch.stack((self.origin+.09*t.sin(), self.offset+.19*t.cos(),
                                 torch.full_like(t, BALL_RADIUS)), dim=1)
        x, y, z = self.ball.unbind(1)
        bx, by = self.state['x'].float(), self.state['y'].float()
        self.floor['x0'], self.floor['y0'] = bx, by
        self.image, mask = camera(x-bx, y-by, z-PAN_HEIGHT,
                            self.state['yaw'].float()+self.pan, self.tilt, self.color, labels=True,
                            background=self.background, floor=self.floor, muzzle=self.muzzle)
        # Renderer labels are private to scoring, never supplied to the networks.
        n = mask.sum((1,2)).float()
        cx = (mask.sum(1)*torch.arange(640,device=self.device)).sum(1)/n.clamp_min(1)
        cy = (mask.sum(2)*torch.arange(360,device=self.device)).sum(1)/n.clamp_min(1)
        # Visible: at least the area of a 14 px disc (the ball at FAR is 18 px wide).
        self.visible = n>=VISIBLE_AREA
        self.truth = torch.stack((cx, cy, (n*4/math.pi).sqrt()), 1)
        # Errors in the angles of the former 480 px camera (64, 48 px there); size relative to the
        # stopping size STOP_DIAMETER (derived from FOCAL and STOP_DISTANCE in optics.py), as the log of the
        # ratio (in pixels near the target: STOP_DIAMETER*log). The apparent size goes as 1/distance, so a
        # linear pixel error would cost more on the near side and the policy would learn to hold back.
        diameter = (n*4/math.pi).sqrt().clamp_min(1)
        self.features = torch.stack(((cx-320)/(64*PX),(cy-180)/(48*PX),
                                     STOP_DIAMETER*torch.log(diameter/STOP_DIAMETER)/SIZE_SCALE),1)
        # Bearing of the ball from the chassis heading (+left), for the turn reward.
        self.bearing = torch.remainder(torch.atan2(y-by, x-bx)-self.state['yaw'].float()+math.pi, math.tau)-math.pi
        return self.image

    def step(self, action, seen):
        """action: the 7 raw plan outputs; seen: what the plan node treats as a ball (vision and floor check).
        Without a ball the plan node sends no motion (plan.hpp); the LED is the network's own output."""
        from image_actor import commands
        cmd = commands(action)
        active = seen.float()
        self.led = (cmd[:, 4:7]*255).round()
        # LED actions do not affect chassis dynamics: their immediate rewards have separate clipped PPO
        # ratios, avoiding motion credit leakage. The LED should show the ball's colour, and be off without one.
        self.led_target = self.color*(seen & self.visible)[:, None]
        self.led_reward = -((self.led-self.led_target)/255).square()
        forward, turn = cmd[:, 0]*active, cmd[:, 1]*active
        yaw, pitch = cmd[:, 2]*active, cmd[:, 3]*active
        a = torch.stack((yaw/OMEGA, pitch/OMEGA, forward/SPEED), 1)
        before = self.features
        was_visible = self.visible
        bearing = self.bearing
        self.pan = (self.pan+DT*yaw).clamp(-PAN_LIMIT, PAN_LIMIT)
        self.tilt = (self.tilt+DT*pitch).clamp(-TILT_UP, TILT_DOWN)
        self.drive = torch.stack((forward, torch.zeros_like(forward), turn), 1)
        self.body.drive(self.drive)
        self.state = self.body.step(DT)
        self.step_id += 1
        self.observe()
        obs = self.features
        # Reward changes caused by the action and by target motion, from the NEXT image.
        error = obs[:, :3].abs().sum(1)
        progress = (before[:, :3].abs()-obs[:, :3].abs()) * a.new_tensor([3., 3., 5.])
        reward = progress.sum(1) - .35*error - .02*(a-self.previous).square().sum(1)
        # Reward approach even during simultaneous gimbal correction; turn the chassis towards the ball.
        radial = -torch.tanh(.55*before[:, 2])*bearing.cos()
        angular = torch.tanh(before[:,:2]*before.new_tensor([-.4,.4]))
        reward -= (a[:,:2]-angular).square().sum(1)
        reward -= 2.5*(a[:, 2]-radial).square() + .6*obs[:, 2].abs()
        reward -= .5*(turn/OMEGA-torch.tanh(2*bearing)).square()
        reward = torch.where(self.visible & was_visible, reward, -6.)
        self.previous = a
        return self.image, reward


SIZE_SCALE = 20*STOP_DIAMETER/64  # the former 20 px per unit at a 64 px target


def train_plan(env, vision, args):
    """The plan network: behaviour cloning of the demonstration (image_actor.fit_plan), then PPO in the SIM with
    the frozen vision network on rendered camera images. The LED outputs have their own reward and ratio, plus a
    supervised term towards the ball's colour (off without a ball).

    The motion outputs learn only from the steps in which the plan node saw a ball (seen()): in the others the
    node sends no motion (Scene.step), so their sampled motion had no effect and its advantage is noise. Taken
    into the loss, that noise (most steps of the cluttered scenes have no accepted detection) moved the shared
    layers, and with them the commands at a seen ball: on MuJoCo's 12 environments the forward speed at the
    stopping size drifted to -0.15 to -0.3 m/s."""
    from image_actor import Plan, demonstration, fit_plan, pixels
    from progress import Stage
    plan = Plan().to(env.device)
    fit_plan(plan, env.device)
    trace = []
    value = torch.nn.Sequential(torch.nn.Linear(9, 32), torch.nn.Tanh(), torch.nn.Linear(32, 1)).to(env.device)
    opt = torch.optim.Adam([dict(params=plan.parameters(), lr=.0001), dict(params=value.parameters(), lr=.02)])
    stage = Stage('計画: PPO（シミュレーターで追従）', args.iterations, '反復')
    from backgrounds import selected_worlds
    worlds = selected_worlds(getattr(args, 'world', None))
    for iteration in range(args.iterations):
        fade = 1-iteration/args.iterations
        std = torch.tensor([max(.08, .3*fade)]*4+[max(.04, .15*fade)]*3, device=env.device)
        with torch.no_grad():
            # Alternate with the original distractor scenes so the controller
            # also gets motion gradients when clutter hides the target.
            world = worlds[iteration % len(worlds)]
            obs = env.reset(args.seed+iteration, world=world)
            batch = []
            for _ in range(48):
                detection = vision.detect(pixels(obs))
                ball = seen(detection, env.tilt)
                inputs = plan_inputs(detection, env.pan, env.tilt)
                dist = torch.distributions.Normal(plan(inputs), std)
                action = dist.sample()
                nxt, reward = env.step(action, ball)
                led = torch.where((ball & env.visible)[:, None], env.color/255, torch.full_like(env.color, -.25))
                batch.append((inputs, action, dist.log_prob(action), reward, env.led_reward, value(inputs).flatten(), led,
                              ball.float()))
                trace.append(torch.cat((env.state['x'][:,None],env.state['y'][:,None],
                                        env.state['yaw'][:,None],env.pan[:,None],env.tilt[:,None],
                                        env.ball,env.color,env.led),1).float())
                obs = nxt
            x, actions, old, rewards, led_rewards, values, targets, acted = map(torch.stack, zip(*batch))
            adv = torch.zeros_like(rewards)
            last = torch.zeros_like(reward)
            for k in reversed(range(len(batch))):
                delta = rewards[k]-values[k]
                if k+1 < len(batch):
                    delta += .97*values[k+1]
                last = delta+.97*.92*last
                adv[k] = last
            returns = values+adv
            # Normalised over the steps whose motion acted (a seen ball); the others get no motion gradient.
            moved = adv[acted > 0]
            adv = (adv-moved.mean())/(moved.std()+1e-6) if moved.numel() > 1 else adv*0
            color_adv = led_rewards-led_rewards.mean((0,1), keepdim=True)
            color_adv = color_adv / (color_adv.std((0,1), keepdim=True)+1e-6)
            x, actions, old, adv, color_adv, returns, targets, acted = (t.flatten(0, 1) for t in
                                                                (x, actions, old, adv, color_adv, returns, targets, acted))
        for _ in range(8):
            idx = torch.randperm(len(x), device=env.device)[:512]
            raw = plan(x[idx])
            diff = torch.distributions.Normal(raw, std).log_prob(actions[idx])-old[idx]
            ratio = diff[:, :4].sum(-1).exp()
            color_ratio = diff[:, 4:].exp()
            ca, ma = color_adv[idx], adv[idx]
            color_loss = -torch.minimum(color_ratio*ca, color_ratio.clamp(.8,1.2)*ca).mean()
            acts = acted[idx]
            policy = -(torch.minimum(ratio*ma, ratio.clamp(.8, 1.2)*ma)*acts).sum()/acts.sum().clamp_min(1)
            critic = (value(x[idx]).squeeze(-1)-returns[idx]).square().mean()
            led_aux = (raw[:, 4:]-targets[idx]).square().sum(1).mean()
            # Keep the forward speed near the demonstration's (zero at the stopping size, image_actor.demonstration):
            # the plan has no velocity input, so at the stopping size it cannot tell approaching from holding.
            motion, _ = demonstration(x[idx])
            speed_aux = ((raw[:, 0].tanh()-motion[:, 0]).square()*x[idx][:, 0]).mean()
            opt.zero_grad()
            (policy+color_loss+.5*critic+led_aux+speed_aux).backward()
            torch.nn.utils.clip_grad_norm_(plan.parameters(), 1.)
            opt.step()
        metrics = dict(iteration=iteration+1, world=world['name'], reward=rewards.mean().item(), detections=int(acted.sum()), led_mse=-led_rewards.mean().item())
        with (args.folder/'metrics.jsonl').open('a') as out:
            print(json.dumps(metrics, allow_nan=False), file=out)
        stage.show(iteration+1, f"報酬 {metrics['reward']:.2f}、LED の二乗誤差 {metrics['led_mse']:.3f}")
    np.savez_compressed(args.folder/'field.npz', trace=torch.stack(trace).cpu().numpy().reshape(args.iterations,48,env.n,14), dt=DT)
    return {k: v.detach().cpu().tolist() for k, v in plan.state_dict().items()}


def play(env, args):
    """Run both worlds with identical initial poses, colours and trajectories."""
    vision, plan = load_vision(args.folder, env.device), load_plan(args.folder, env.device)
    from backgrounds import selected_worlds
    worlds = selected_worlds(args.world)
    for world in (worlds if args.world else reversed(worlds)):
        _play_world(env, args, vision, plan, world)


def _play_world(env, args, vision, plan, world):
    from image_actor import pixels
    from backgrounds import world_layers
    ball_world = world['name'] != 'clutter'
    report = {'world': world['name'], 'settings': world}
    suffix = '-' + world['name'] if ball_world else ''
    from backgrounds import backdrop, floors, muzzles
    with torch.no_grad():
        empty=0
        for k in range(16):
            bg=None if ball_world else backdrop(env.n,env.device,args.seed+800000+k)
            z=torch.zeros(env.n,device=env.device)
            g=torch.Generator(device=env.device).manual_seed(args.seed+810000+k)
            fl=floors(env.n,env.device,g,p=1. if ball_world else .75)
            if 'wall' in world:
                bg, fl = world_layers(world, env.n, env.device)
            fl['x0'],fl['y0']=z,z
            pitch=z+.25*k/15
            blank=camera(z-1,z,z,z,pitch,z[:,None].expand(-1,3),background=bg,floor=fl,
                         muzzle=None if ball_world else muzzles(env.n,env.device,g))
            empty+=int(seen(vision.detect(pixels(blank)),pitch).sum())
        report['background_only']=dict(false_positives=empty,total=16*env.n)
        for mode in ('idle', 'policy'):
            obs = env.reset(args.seed+100043, world=world)
            frames, samples, commands_, found = [], [], [], []
            for _ in range(120):
                detection = vision.detect(pixels(obs))
                ball = seen(detection, env.tilt)
                raw = plan(plan_inputs(detection, env.pan, env.tilt))
                if mode == 'idle':
                    raw = torch.cat((torch.zeros_like(raw[:, :4]), torch.full_like(raw[:, 4:], 125/255)), 1)
                found.append(ball)
                truth, visible = env.features, env.visible
                frames.append(env.image[0].clone())
                nxt, reward = env.step(raw, ball)
                commands_.append(env.drive.clone())
                error = (truth*truth.new_tensor([64*PX,48*PX,SIZE_SCALE])).abs()
                samples.append(torch.cat((error, visible[:,None], env.led, reward[:,None]), 1))
                obs = nxt
            s = torch.stack(samples)
            valid = s[:,:,3].bool()
            cmd = torch.stack(commands_)
            detected = torch.stack(found)
            report[mode] = dict(cnn_detected=int((detected & valid).sum()), visible_frames=int(valid.sum()),
                                false_positives=int((detected & ~valid).sum()), visible=valid.float().mean().item(),
                                led_mae=(s[:,:,4:7]-env.color).abs()[valid].mean().item(),
                                xy_d_mae=s[valid][:,:3].mean(0).tolist(), reward=s[:,:,7].mean().item(),
                                rotation=int((cmd[:,:,2].abs()>.001).sum()), forward=int((cmd[:,:,0]>0).sum()),
                                reverse=int((cmd[:,:,0]<0).sum()))
        # Freeze the sphere on each side and measure body displacement, not just commands.
        for side, phase in [('left', 0.), ('right', math.pi)]:
            env.reset(args.seed+100043, world=world)
            env.origin.fill_(1.05)
            env.offset.zero_()
            env.phase.fill_(phase)
            env.drift.zero_()
            env.tilt.fill_(aim(1.05)[0])
            obs = env.observe()
            def distance():
                return torch.hypot(env.ball[:,0]-env.state['x'], env.ball[:,1]-env.state['y'])
            initial = distance()
            for _ in range(48):
                detection = vision.detect(pixels(obs))
                obs, _ = env.step(plan(plan_inputs(detection, env.pan, env.tilt)), seen(detection, env.tilt))
            gain = initial-distance()
            heading = (env.state['yaw'].float())*(1 if side=='left' else -1)
            report[side] = dict(approach_m=gain.mean().item(), turned_rad=heading.mean().item(),
                                passed=int(((gain>0) & (heading>0)).sum()), total=env.n)
        path = args.folder/('play-'+args.engine+suffix)
        np.savez_compressed(path.with_suffix('.npz'), frames=torch.stack(frames).cpu().numpy(),
                            led=s[:,0,4:7].cpu().numpy(), target=env.color[0].cpu().numpy())
        path.with_suffix('.json').write_text(json.dumps(report, indent=2, allow_nan=False))
        print(report, flush=True)


def vision_score(vision, device):
    """Held-out check of a trained recognition network: floor balls rendered as in training (camera(), textured
    floor, the muzzle in half of them) at 0.5-1.8 m, gimbal aimed at the ball or level, the scenes from their own
    seed (not the training's, not the export check's). A ball counts when the vision network reports it and its
    detection passes the plan node's floor check (on_floor above, the same as the C++). Far balls fail it when
    the attention also rests on the floor pattern. Returns the lowest fraction over the distance groups."""
    from backgrounds import floors, muzzles
    from image_actor import PALETTE, pixels
    g = torch.Generator(device=device).manual_seed(5150)
    palette = torch.tensor(PALETTE, device=device).float()
    n, worst = 24, 1.
    with torch.no_grad():
        for level, d in [(False, d) for d in (.5, .6, .75, 1., 1.4, 1.8)]+[(True, d) for d in (.75, 1., 1.4, 1.8)]:
            tilt = 0. if level else min(aim(d)[0], TILT_DOWN)
            side = (torch.rand(n, device=device, generator=g)-.5)*.27*d
            ground = floors(n, device, g, p=1.)
            ground['x0'], ground['y0'] = torch.zeros(n, device=device), torch.zeros(n, device=device)
            colour = palette[torch.arange(n, device=device) % 6]*(.75+.25*torch.rand(n, 1, device=device, generator=g))
            image, mask = camera(torch.full((n,), d, device=device), side,
                                 torch.full((n,), BALL_RADIUS-PAN_HEIGHT, device=device), torch.zeros(n, device=device),
                                 torch.full((n,), tilt, device=device), colour, labels=True, floor=ground,
                                 muzzle=muzzles(n, device, g))
            shown = mask.sum((1, 2)) >= VISIBLE_AREA
            ok = shown & seen(vision.detect(pixels(image)), tilt)
            worst = min(worst, int(ok.sum())/max(1, int(shown.sum())))
    return worst


def vision_backgrounds(selection, device):
    """球を置かない画像を 4 つの俯角で作り、認識ネットの入力サイズに縮小します。"""
    from backgrounds import selected_worlds, world_layers, backdrop, floors
    from image_actor import pixels
    frames = []
    z = torch.zeros(4, device=device)
    for world in selected_worlds(selection):
        if 'wall' in world:
            bg, floor = world_layers(world, len(z), device)
        else:
            bg = backdrop(len(z), device, 3101) if world['name'] == 'clutter' else None
            floor = floors(len(z), device, torch.Generator(device=device).manual_seed(3102), p=1.)
        floor['x0'], floor['y0'] = z, z
        frames.append(pixels(camera(z-1, z, z, z, torch.linspace(0, .3, len(z), device=device),
                                    z[:, None].expand(-1, 3), background=bg, floor=floor)))
    return torch.cat(frames)


def train_vision(device, seed, candidates=3, enough=.9, world=None):
    """The recognition network (train-vision, and the first stage of train): up to `candidates` trainings with
    seeds derived from `seed`, kept is the best by vision_score (the first that reaches `enough`, else the
    highest). Some trainings leave attention on the floor pattern around far balls, which the plan node's floor
    check then refuses; the held-out score catches it. Deterministic for a given seed."""
    from image_actor import Vision, warmup
    # 同じ背景を CNN の学習にも混ぜます。固定背景だけを暗記しないよう既存の合成例も残します。
    bank = vision_backgrounds(world, device) if world else None
    best, scores = None, []
    for k in range(candidates):
        torch.manual_seed(seed+7919*k)
        vision = Vision().to(device)
        warmup(vision, device, bank)
        scores.append(round(vision_score(vision, device), 4))
        print(f'[学習] 認識の候補 {k+1}/{candidates}: 確かめ用の床のボールで、見つけて床の確認にも通った割合 {scores[-1]:.0%}'
              f'（距離ごとの最低。{enough:.0%} 以上なら採用、届かなければ次の候補。最後は最も高いもの）', flush=True)
        if best is None or scores[-1] > scores[best[0]]:
            best = (k, vision)
        if scores[-1] >= enough:
            break
    print(f'[学習] 認識: 候補 {best[0]+1} を使います', flush=True)
    return best[1], dict(vision_candidate=best[0], vision_scores=scores)


def deterministic(device):
    """Same command, same result on the same machine, torch build and thread count (fixed here at 4): seeded
    generators everywhere, and on CUDA the deterministic kernels (cuDNN, cuBLAS workspace, sort-based index
    accumulation; warn_only: an operation without a deterministic kernel warns instead of failing). PhysX
    itself is not covered (see sim.sh)."""
    torch.set_num_threads(4)
    if device.startswith('cuda'):
        torch.backends.cudnn.deterministic = True
        torch.backends.cudnn.benchmark = False
        torch.use_deterministic_algorithms(True, warn_only=True)


def main(args):
    global torch
    import torch
    import hashlib
    device = 'cuda:0' if args.engine == 'isaac' else 'cpu'
    from backgrounds import selected_worlds
    worlds = selected_worlds(args.world)
    deterministic(device)
    torch.manual_seed(args.seed)
    if not 1 <= args.parallel <= 256 or not 1 <= args.iterations <= 10000:
        raise ValueError("invalid parallel or iterations")
    if args.operation in ('train','train-vision'):
        # train = train-vision, then train-plan with the same seed, in one process (one Isaac start):
        # the same files and weights as the two commands run one after the other.
        vision, chosen = train_vision(device, args.seed, world=args.world)
        weights = {k: v.detach().cpu().tolist() for k, v in vision.state_dict().items() if k not in ('gx', 'gy')}
        (args.folder/'vision.json').write_text(json.dumps(dict(schema=ENCODER_SCHEMA, seed=args.seed, optics=OPTICS,
                                                               **chosen, **({'worlds': worlds} if args.world else {}), weights=weights), allow_nan=False))
        if args.operation == 'train-vision':
            return
        torch.manual_seed(args.seed)
    env = Scene(args.engine, args.parallel, device)
    try:
        if args.operation in ('train', 'train-plan'):
            try:
                vision = load_vision(args.folder, device)
            except ValueError as error:
                sys.exit(f'{error}（train-vision からやり直してください）')
            vision.requires_grad_(False)
            weights = train_plan(env, vision, args)
            encoder = (args.folder/'vision.json').read_bytes()
            (args.folder/'plan.json').write_text(json.dumps(dict(
                schema=PLAN_SCHEMA, encoder_sha256=hashlib.sha256(encoder).hexdigest(), engine=args.engine,
                seed=args.seed, iterations=args.iterations, parallel=args.parallel, optics=OPTICS,
                **({'worlds': worlds} if args.world else {}), weights=weights),
                allow_nan=False))
        else:
            play(env, args)
    finally:
        env.body.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    # train: recognition (train-vision) then planning (train-plan). play: run a result in the SIM.
    parser.add_argument('operation', choices=['train','train-vision','train-plan','play'])
    parser.add_argument('folder', type=Path)
    parser.add_argument('--engine', choices=['mujoco','isaac'], required=True)
    parser.add_argument('--iterations', type=int, default=48)
    parser.add_argument('--parallel', type=int, default=12)
    parser.add_argument('--seed', type=int, default=43)
    parser.add_argument('--world', help='背景名、mixed、または検証済みの JSON')
    args = parser.parse_args()
    if args.engine == 'isaac':
        import os
        os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG', ':4096:8')  # before the first cuBLAS call
        from isaaclab.app import AppLauncher
        sys.argv[1:] = []
        launcher = AppLauncher(headless=True, device='cuda:0')
    main(args)
    if args.engine == 'isaac':
        launcher.app.close(skip_cleanup=True)
