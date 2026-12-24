"""The robot's 640x360 YUY2 frame from a rendered image. No ROS: the SIM camera and training both use it."""
import numpy as np

SIZE = 1280, 720  # the render that the robot's camera mode has: the YUY2 frame is half of it each way


def gc320_yuy2(nv12, width, height):
    """640x360 YUY2 of a 1280x720 NV12 frame, as the robot's GC320 2D engine scales it (gal/scale.hpp).

    The Vivante FilterBlit kernel is not documented. This takes the mean of each 2x2 luma block and of
    each two horizontal chroma samples, and keeps the video range of the source (no RGB round trip).
    """
    y = nv12[:height].reshape(height//2, 2, width//2, 2).astype(np.uint16)
    y = ((y.sum(axis=(1, 3))+2) >> 2).astype(np.uint8)
    uv = nv12[height:].reshape(height//2, width//4, 2, 2).astype(np.uint16)
    uv = ((uv.sum(axis=2)+1) >> 1).astype(np.uint8)  # rows, pairs, (U, V)
    out = np.empty((height//2, width//4, 4), np.uint8)
    out[..., 0], out[..., 2] = y[:, 0::2], y[:, 1::2]
    out[..., 1], out[..., 3] = uv[..., 0], uv[..., 1]
    return out.reshape(height//2, width)


def from_rgb(pixels):
    """camera/image_yuy2 of an RGB render of SIZE: the same NV12 conversion and scaling as sim_camera.update."""
    import av
    height, width = pixels.shape[:2]
    frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(pixels), format='rgb24').reformat(format='nv12')
    return gc320_yuy2(frame.to_ndarray(), width, height)


def from_small_rgb(pixels):
    """The same frame from a render that already has the YUY2 size (640x360), for training: four times faster.

    The SIM camera averages 2x2 pixels of the larger render instead. Averaged over 8x8 pixels the two differ by
    0.2 of 255 in the mean and by 5 at the edge of a ball (measured in the ball world).
    """
    import av
    height, width = pixels.shape[:2]
    frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(pixels), format='rgb24').reformat(format='yuyv422')
    return frame.to_ndarray().reshape(height, 2*width)
