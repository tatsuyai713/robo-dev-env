"""RTX の起動と撮影を機体データなしで試験する。scripts/isaac check-rtx から起動する。"""
import numpy as np
from isaaclab.app import AppLauncher


def main():
    launcher = AppLauncher(headless=True, device="cpu", enable_cameras=True)
    import isaaclab.sim as sim
    from isaaclab.sensors import Camera, CameraCfg

    context = sim.SimulationContext(sim.SimulationCfg(device="cpu"))
    light = sim.DomeLightCfg(intensity=1800.)
    light.func("/World/Light", light)
    cube = sim.CuboidCfg(size=(.5, .5, .5), visual_material=sim.PreviewSurfaceCfg(diffuse_color=(.9, .02, .02)))
    cube.func("/World/Cube", cube, translation=(1., 0., 0.))
    # world 規約のカメラは +X が前方。画面中央にある赤い箱の色を調べる。
    camera = Camera(CameraCfg(prim_path="/World/TestCamera", width=160, height=90, data_types=["rgb", "distance_to_image_plane"],
                              offset=CameraCfg.OffsetCfg(convention="world"),
                              spawn=sim.PinholeCameraCfg(focal_length=12., horizontal_aperture=20.)))
    context.reset()
    for _ in range(8):
        context.render()
        camera.update(.02, force_recompute=True)
    rgb = camera.data.output["rgb"][0, :, :, :3].cpu().numpy()
    red, green, blue = np.mean(rgb[40:50, 75:85], axis=(0, 1))
    depth = camera.data.output["distance_to_image_plane"][0, 45, 80].item()
    if not np.isclose(depth, .75, atol=.01):
        raise RuntimeError(f"赤い箱の前面までの距離が 0.75 m になりません。実測 {depth} m")
    if rgb.shape != (90, 160, 3) or red < max(green, blue)+25:
        raise RuntimeError(f"RTX の撮影結果が想定と違います。中央の RGB = {red}, {green}, {blue}")
    print(f"RTX OK 160x90 depth={depth:.3f} m RGB ({red:.1f}, {green:.1f}, {blue:.1f})", flush=True)
    launcher.app.close(skip_cleanup=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # 起動に失敗した Kit の終了処理が止まっても、失敗を呼び出し元へ伝える。
        import os
        import sys
        import traceback
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
