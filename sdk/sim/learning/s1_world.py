"""S1 の背景と物体を PhysX と同じ USD ステージに配置する。"""
import numpy as np
from pxr import Gf, UsdGeom

from isaac_geometry import geometry, paint
from s1_scene import background


WALLS = ('east', 'west', 'north', 'south')


class World:
    def __init__(self, stage):
        from isaaclab import sim

        self.stage = stage
        self.world = None
        self.shapes = []
        self.colliders = {}
        # 全背景で同じ壁が衝突を受け持つ。判定にも生成時の中心と半幅を使う。
        for obj in background('arena')['boxes']:
            if obj['id'] not in WALLS:
                continue
            cfg = sim.CuboidCfg(size=tuple(obj['size']), collision_props=sim.CollisionPropertiesCfg())
            cfg.func('/World/' + obj['id'], cfg, translation=tuple(obj['position']))
            self.colliders[obj['id']] = (obj['position'][:2], [v/2 for v in obj['size'][:2]])

    def contact_ids(self, position, extent):
        """PhysX が接触を検出した時だけ、車体の外接矩形から相手を特定する。"""
        tolerance = .01
        return {name for name, (center, half) in self.colliders.items()
                if all(abs(p-c) <= e+h+tolerance for p,c,e,h in zip(position, center, extent, half))}

    def _background(self, world):
        root = '/World/Background'
        if self.world is not None:
            self.stage.RemovePrim(root)
        # 当たり判定に使う壁そのものを描く。床と装飾は視覚専用。
        walls = {name: UsdGeom.Cube.Get(self.stage, f'/World/{name}/geometry/mesh') for name in WALLS}
        shapes = list(walls.values())

        def box(position, size, color):
            cube = UsdGeom.Cube.Define(self.stage, f'{root}/Box{len(shapes)}')
            cube.CreateSizeAttr(1.)
            cube.AddTranslateOp().Set(Gf.Vec3d(*position))
            cube.AddScaleOp().Set(Gf.Vec3f(*size))
            paint(cube, color)
            shapes.append(cube)

        # 背景定義は両エンジンで共有する。床の色が 1 色なら単一の平面で済む。
        data = background(world)
        floor = data['floor']
        edge = floor['size']
        tile = floor['tile'] if floor['alternate'] is not None else edge
        count = round(edge / tile)
        for i in range(count):
            for j in range(count):
                color = floor['color'] if (i+j) % 2 == 0 else floor['alternate']
                box(((i+.5)*tile - edge/2, (j+.5)*tile - edge/2, -.01), (tile, tile, .02), color)
        for obj in data['boxes']:
            if obj['id'] in walls:
                paint(walls[obj['id']], obj['color'])
            else:
                box(obj['position'], obj['size'], obj['color'])
        self.background = geometry(shapes)
        self.world = world

    def configure(self, world, objects):
        """物体の寸法・色は初期化時に決める。フレームごとに構成を比較しない。"""
        if self.world != world:
            self._background(world)
        root = '/World/Objects'
        if self.shapes:
            self.stage.RemovePrim(root)
        self.shapes = []
        for i, obj in enumerate(objects):
            path = f'{root}/Object{i}'
            if obj['type'] == 'sphere':
                shape = UsdGeom.Sphere.Define(self.stage, path)
                shape.CreateRadiusAttr(obj['radius'])
            elif obj['type'] == 'box':
                shape = UsdGeom.Cube.Define(self.stage, path)
                shape.CreateSizeAttr(1.)
            else:
                raise ValueError(f"未対応の物体 {obj['type']}")
            position = shape.AddTranslateOp()
            if obj['type'] == 'box':
                shape.AddScaleOp().Set(Gf.Vec3f(*obj['size']))
            paint(shape, obj['color'])
            self.shapes.append((shape, position))
        self.positions = None
        self._fixed = None
        self.move([obj['position'] for obj in objects])

    def move(self, positions):
        if len(positions) != len(self.shapes):
            raise ValueError('初期化時と物体数が異なります')
        # カメラや車体だけが動いたときは USD の再設定と頂点の再構築を省く。
        positions = tuple(tuple(point) for point in positions)
        if self.positions == positions:
            return
        for (_, op), position in zip(self.shapes, positions):
            op.Set(Gf.Vec3d(*position))
        self.positions = positions
        self._mesh = None

    def mesh(self):
        if self._mesh is not None:
            return self._mesh
        points, indices, colors = self.background
        if self.shapes:
            p, i, c = geometry([shape for shape, _ in self.shapes])
            if self._fixed is None:
                self._fixed = (np.concatenate((indices, i + len(points))), np.concatenate((colors, c)))
            indices, colors = self._fixed
            points = np.concatenate((points, p))
        self._mesh = (points, indices, colors)
        return self._mesh
