"""Isaac Sim の USD カメラで撮影する。ヘッドレスの描画には NVIDIA Warp を使う。"""
import math

import numpy as np
from pxr import Usd
import warp as wp


@wp.kernel(enable_backward=False)
def _trace(mesh: wp.uint64, colors: wp.array(dtype=wp.vec3), origin: wp.vec3,
           forward: wp.vec3, right: wp.vec3, down: wp.vec3, near: float, far: float,
           rgb: wp.array3d(dtype=wp.uint8)):
    i, j = wp.tid()
    u = float(j) + 0.5 - float(rgb.shape[1]) * 0.5
    v = float(i) + 0.5 - float(rgb.shape[0]) * 0.5
    direction = forward + u * right + v * down
    ray = wp.normalize(direction)
    pixel = wp.vec3(0.0)
    # 視錐台の手前から奥までで、最も近くにある三角形を取得する。
    hit = wp.mesh_query_ray(mesh, origin + near * direction, ray, (far - near) * wp.length(direction))
    if hit.result:
        # 環境光とカメラ方向からの拡散光。面の向きで立体の陰影が変わる。
        pixel = colors[hit.face] * (0.8 + 0.2 * wp.abs(wp.dot(hit.normal, ray)))
    for k in range(3):
        rgb[i, j, k] = wp.uint8(wp.clamp(pixel[k], 0.0, 255.0) + 0.5)


class MeshRenderer:
    """USD カメラと世界座標の三角形群を入力に、RGB24 画像を返す。"""

    def __init__(self, camera, device='cuda:0'):
        self.camera = camera
        self.device = device
        self.image = self.mesh = self.faces = None
        self._points = self._indices = self._colors = None

    def set_perspective(self, width, height, fovy):
        """USD の焦点距離を基準に、垂直画角（度）から開口寸法を決める。"""
        focal = self.camera.GetFocalLengthAttr().Get()
        aperture = 2 * focal * math.tan(math.radians(fovy) * .5)
        self.camera.GetVerticalApertureAttr().Set(aperture)
        self.camera.GetHorizontalApertureAttr().Set(aperture * width / height)

    def render(self, width, height, points, indices, colors):
        # 入力は世界側が更新のたびに新しく作る配列。参照を保持し、同一の配列の
        # 再転送を避ける。撮影の繰り返しや画角の変更では空間索引の更新も不要。
        if indices is not self._indices or len(points) != len(self._points):
            self.mesh = wp.Mesh(points=wp.array(np.asarray(points, np.float32), dtype=wp.vec3, device=self.device),
                                indices=wp.array(np.asarray(indices, np.int32).ravel(), dtype=wp.int32, device=self.device))
            self._indices = indices
        elif points is not self._points:
            self.mesh.points.assign(np.asarray(points, np.float32))
            self.mesh.refit()
        self._points = points
        if colors is not self._colors:
            self.faces = wp.array(colors, dtype=wp.vec3, device=self.device)
            self._colors = colors
        shape = height, width, 3
        if self.image is None or self.image.shape != shape:
            self.image = wp.empty(shape, dtype=wp.uint8, device=self.device)

        # USD カメラの光軸は -Z、画像の右は +X、下は -Y。親の姿勢も毎回反映する。
        cam = self.camera
        matrix = np.asarray(cam.ComputeLocalToWorldTransform(Usd.TimeCode.Default()))
        focal = cam.GetFocalLengthAttr().Get()
        right = matrix[0, :3] * (cam.GetHorizontalApertureAttr().Get() / (width * focal))
        down = -matrix[1, :3] * (cam.GetVerticalApertureAttr().Get() / (height * focal))
        near, far = cam.GetClippingRangeAttr().Get()
        wp.launch(_trace, dim=(height, width), device=self.device,
                  inputs=[self.mesh.id, self.faces, wp.vec3(*matrix[3, :3]), wp.vec3(*-matrix[2, :3]),
                          wp.vec3(*right), wp.vec3(*down), near, far], outputs=[self.image])
        return self.image.numpy().tobytes()
