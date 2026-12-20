"""Isaac の基本形状から描画に使う三角形群を作る。"""
import math

import numpy as np
from pxr import Gf, Usd, UsdGeom


# USD の基本形状を三角形に分割する。箱は一辺 1、球は半径 1 が基準。
_CUBE = np.array([(x, y, z) for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)])
_FACES = np.array([[a, b, c] for i, j, k, l in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
                                               (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))
                   for a, b, c in ((i, j, k), (i, k, l))])


def _sphere(n=32):
    vertices = [(0., 0., 1.)]
    for i in range(1, n):
        a = math.pi * i / n
        for j in range(2*n):
            b = math.pi * j / n
            vertices.append((math.sin(a)*math.cos(b), math.sin(a)*math.sin(b), math.cos(a)))
    vertices.append((0., 0., -1.))
    triangles = []
    for j in range(2*n):
        left, right = 1+j, 1+(j+1) % (2*n)
        triangles.append((0, left, right))
        for _ in range(n-2):
            triangles.extend(((left, left+2*n, right), (right, left+2*n, right+2*n)))
            left, right = left+2*n, right+2*n
        triangles.append((left, len(vertices)-1, right))
    return np.array(vertices), np.array(triangles)


_SPHERE, _TRIANGLES = _sphere()


def shape_for(prim):
    """設定ファイルから型を推測せず、実際に生成された USD プリムを調べる。"""
    if not prim:
        raise ValueError("無効な USD プリムです")
    for schema in (UsdGeom.Cube, UsdGeom.Sphere):
        if prim.IsA(schema):
            return schema(prim)
    raise ValueError(f"描画未対応の USD 形状 {prim.GetTypeName()} ({prim.GetPath()})")


def geometry(shapes):
    """USD の寸法・色・親子変換を読み、描画用の頂点と三角形ごとの色に変換する。"""
    vertices, faces, colors = [], [], []
    offset = 0
    for entry in shapes:
        shape = shape_for(entry.GetPrim())
        if isinstance(shape, UsdGeom.Cube):
            local, triangles = _CUBE * shape.GetSizeAttr().Get(), _FACES
        elif isinstance(shape, UsdGeom.Sphere):
            local, triangles = _SPHERE * shape.GetRadiusAttr().Get(), _TRIANGLES
        matrix = np.asarray(shape.ComputeLocalToWorldTransform(Usd.TimeCode.Default()))
        vertices.append(local @ matrix[:3, :3] + matrix[3, :3])
        faces.append(triangles + offset)
        color = np.asarray(shape.GetDisplayColorAttr().Get()[0]) * 255.
        colors.append(np.broadcast_to(color, (len(triangles), 3)))
        offset += len(local)
    return np.concatenate(vertices), np.concatenate(faces), np.concatenate(colors)


def paint(shape, color):
    shape.CreateDisplayColorAttr().Set([Gf.Vec3f(*(float(c)/255 for c in color))])
