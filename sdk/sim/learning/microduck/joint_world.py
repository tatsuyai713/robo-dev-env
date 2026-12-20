"""Static collision objects in each duck's local environment, in metres."""
import json
import math

import numpy as np

TILE = np.array([[61, 74, 87], [140, 153, 163]])


def _number(x):
    return type(x) in (int, float) and math.isfinite(x)


def _triple(value):
    return isinstance(value, list) and len(value) == 3 and all(_number(x) for x in value)


def _validate(item, where, legacy):
    if not isinstance(item, dict):
        raise ValueError(f'{where} に物体の設定を指定してください')
    shape = 'box' if legacy else item.get('type')
    if shape not in ('box', 'sphere'):
        raise ValueError(f'{where}.type は box または sphere です')
    allowed = {'position', 'size' if shape == 'box' else 'radius', 'color', 'id'}
    if not legacy:
        allowed.add('type')
    if set(item) - allowed:
        raise ValueError(f'{where}: 未対応の項目 {sorted(set(item) - allowed)}')
    if not _triple(item.get('position')):
        raise ValueError(f'{where}.position は中心の座標 [x, y, z]（m）で指定してください')
    if shape == 'box' and (not _triple(item.get('size')) or min(item['size']) <= 0):
        raise ValueError(f'{where}.size は各辺の長さ [x, y, z]（m、各軸とも正の値）で指定してください')
    if shape == 'sphere' and (not _number(item.get('radius')) or item['radius'] <= 0):
        raise ValueError(f'{where}.radius は正の半径（m）で指定してください')
    if 'color' in item and (not _triple(item['color']) or
                            not all(type(c) is int and 0 <= c <= 255 for c in item['color'])):
        raise ValueError(f'{where}.color は [R, G, B]（各 0〜255 の整数）で指定してください')


def load(folder, *, output=None):
    """Old runs without world.json have a flat floor. Snapshot the description before rendering."""
    path = folder / 'world.json'
    try:
        world = json.loads(path.read_text()) if path.exists() else {'objects': []}
    except json.JSONDecodeError as exc:
        raise ValueError(f'{path}: JSON を確認してください ({exc})') from exc
    if not isinstance(world, dict) or not world or set(world) - {'objects', 'blocks'}:
        raise ValueError(f'{path}: {{"objects": [...]}} の形式で指定してください')
    objects = []
    ids = set()
    for key in ('blocks', 'objects'):
        entries = world.get(key, [])
        if not isinstance(entries, list):
            raise ValueError(f'{path}: {key} は配列にしてください')
        for i, item in enumerate(entries):
            where = f'{path}: {key}[{i}]'
            _validate(item, where, key == 'blocks')
            if 'id' in item:
                name = item['id']
                if not isinstance(name, str) or not name.strip() or name in ids:
                    raise ValueError(f'{where}.id は重複しない空でない文字列で指定してください')
                ids.add(name)
            objects.append(item)
    if output is not None:
        # Replay reads the saved training folder passed by duck_project.train_command.
        (output / 'world.json').write_text(json.dumps(world, indent=2, ensure_ascii=False) + '\n')
    return objects


def add_mujoco(spec, mj, objects):
    for i, item in enumerate(objects):
        sphere = item.get('type') == 'sphere'
        kind = mj.mjtGeom.mjGEOM_SPHERE if sphere else mj.mjtGeom.mjGEOM_BOX
        size = [item['radius'], 0., 0.] if sphere else [v/2 for v in item['size']]
        options = {}
        if 'color' in item:
            options['rgba'] = [v/255 for v in item['color']] + [1.]
        spec.worldbody.add_geom(name=f'world_object_{i}', type=kind, pos=item['position'], size=size, **options)


def add_isaac(sim, objects):
    # A collision shape without RigidBodyAPI is static. Clone it with the robot
    # so that parallel environments each get their own local set of obstacles.
    for i, item in enumerate(objects):
        options = dict(collision_props=sim.CollisionPropertiesCfg())
        if 'color' in item:
            rgb = tuple(v/255 for v in item['color'])
            options['visual_material'] = sim.PreviewSurfaceCfg(diffuse_color=rgb)
        if item.get('type') == 'sphere':
            shape = sim.SphereCfg(radius=item['radius'], **options)
        else:
            shape = sim.CuboidCfg(size=tuple(item['size']), **options)
        shape.func(f'/World/envs/env_0/world_object_{i}', shape, translation=tuple(item['position']))


class MujocoColors:
    """Material colors and the repeating floor texture for the native ray tracer."""
    def __init__(self, model):
        self.colors = model.geom_rgba[:, :3].copy()
        mask = model.geom_matid >= 0
        self.colors[mask] = model.mat_rgba[model.geom_matid[mask], :3]
        self.floor = model.geom('floor').id

    def lookup(self, geom, position, distance, rays):
        rgb = np.zeros_like(rays)
        visible = geom >= 0
        rgb[visible] = self.colors[geom[visible]] * 255
        floor = geom == self.floor
        xy = position[:2] + distance[floor, None] * rays[floor, :2]
        rgb[floor] = TILE[np.floor(xy*2).astype(int).sum(axis=1) % 2]
        return rgb


def _floor_mesh():
    """Checkerboard display of the PhysX ground plane at z=0."""
    grid = np.arange(-20, 21)
    x, y = np.meshgrid(grid, grid)
    vertices = np.column_stack((x.ravel()/2, y.ravel()/2, np.zeros(x.size)))
    n = len(grid)
    k = np.arange(x.size).reshape(x.shape)[:-1, :-1].ravel()
    faces = np.stack((k, k+1, k+n+1, k, k+n+1, k+n), axis=1).reshape(-1, 3)
    colors = TILE[(x+y)[:-1, :-1].ravel() % 2].repeat(2, axis=0)
    return vertices, faces, colors


def isaac_mesh(objects):
    """Use the spawned USD collision geometry and transforms, in the replay environment."""
    import omni.usd
    from isaac_geometry import geometry, paint, shape_for
    stage = omni.usd.get_context().get_stage()
    shapes = []
    for i, item in enumerate(objects):
        path = f'/World/envs/env_0/world_object_{i}/geometry/mesh'
        prim = stage.GetPrimAtPath(path)
        if not prim:
            raise RuntimeError(f'USD 上に {path} が見つかりません')
        shape = shape_for(prim)
        paint(shape, item.get('color', [128, 128, 128]))
        shapes.append(shape)
    vertices, faces, colors = _floor_mesh()
    if shapes:
        extra, triangles, rgb = geometry(shapes)
        faces = np.vstack((faces, triangles + len(vertices)))
        vertices = np.vstack((vertices, extra))
        colors = np.vstack((colors, rgb))
    return vertices.astype(np.float32), faces.astype(np.int32), colors.astype(np.float32)
