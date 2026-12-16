"""Lens of the selected S1 for the simulated camera, from its saved `s1 calib` result.

Apps on the robot read the distorted pixels of camera/image_raw. Viewers get the
corrected image as H.264. SIM makes both with the coefficients of that robot:

    wide pinhole render -> distortion -> camera/image_raw
                                      -> the robot's correction -> camera/image_color
"""
import importlib.util
import json
import math
import os
from pathlib import Path
import sys

import cv2
import numpy as np

SDK = Path(__file__).resolve().parents[5]
MAX_RENDER = 2560, 1440


def _load(path):
    name = 's1_lens_'+path.stem
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


class Lens:
    """Map a pinhole render to the robot's image. k and d follow OpenCV's plumb_bob model."""
    def __init__(self, k, d, width, height):
        self.k = k = np.float64(k).reshape(3, 3)
        self.d = d = np.float64(d)
        self.width, self.height = width, height
        u, v = np.meshgrid(np.arange(width, dtype=np.float64), np.arange(height, dtype=np.float64))
        pixels = np.stack((u, v), -1).reshape(-1, 1, 2)
        rays = cv2.undistortPointsIter(pixels, k, d, None, None,
            (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 100, 1e-9)).reshape(-1, 2)
        rays[~np.isfinite(rays).all(1)] = 1e3
        back = cv2.projectPoints(np.column_stack((rays, np.ones(len(rays)))), np.zeros(3),
                                 np.zeros(3), k, d)[0].reshape(-1, 2)
        with np.errstate(invalid='ignore', over='ignore'):
            valid = (np.abs(back-pixels[:, 0]).max(1) < .05) & (np.abs(rays).max(1) < 6)
        # The fit is not constrained outside the board positions, so a corner can have no ray.
        self.missing = 1-valid.mean()
        if self.missing > .2:
            raise ValueError('calibration has no valid rays for %.0f%% of the image' % (100*self.missing))
        span = np.abs(rays[valid]).max(0)
        # Keep the robot's resolution in the image center, within the render limit.
        focal = max(k[0, 0], k[1, 1])
        size = 2*span*focal+4
        focal *= min(1, MAX_RENDER[0]/size[0], MAX_RENDER[1]/size[1])
        self.render_size = tuple(min(limit, 2*math.ceil((s*focal)+2)) for s, limit in zip(span, MAX_RENDER))
        self.fovy = 2*math.degrees(math.atan(self.render_size[1]/2/focal))
        source = rays*focal+(np.array(self.render_size)-1)/2
        source[~valid] = -10
        source = source.reshape(height, width, 2).astype(np.float32)
        self._distort = cv2.convertMaps(source, None, cv2.CV_16SC2)
        self._correct = cv2.initUndistortRectifyMap(k, d, None, k, (width, height), cv2.CV_16SC2)

    def distort(self, render):
        return cv2.remap(render, *self._distort, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)

    def correct(self, distorted):
        """Same mapping as onboard rectify.hpp. Black where the sensor saw nothing."""
        return cv2.remap(distorted, *self._correct, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)

    def info(self):
        """For recordings. d applies to camera/image_raw, the H.264 image has no distortion."""
        return dict(width=self.width, height=self.height, distortion_model='plumb_bob',
                    k=self.k.flatten().tolist(), d=self.d.tolist())


def mode(dev):
    value = os.getenv('S1_SIM_LENS')
    if not value:
        file = dev/'artifacts/config/s1.json'
        value = json.loads(file.read_text()).get('sim.camera', 'robot') if file.is_file() else 'robot'
    if value not in ('robot', 'pinhole'):
        raise ValueError(f'S1_SIM_LENS={value!r}: expected robot or pinhole')
    return value


def selected(units):
    """Same choice as `s1 id`, without migrating or locking the pairing store."""
    paired = units.peer_ids()
    internal = {label.upper(): uid for uid, label in units.labels(units.ROOT, paired).items()}
    for uid in paired:
        internal[units.unit_id((units.ROOT/uid/'key').read_bytes()).upper()] = uid
    saved = units.ROOT/'selected'
    wanted = os.getenv('S1_ID') or (saved.read_text().strip() if saved.is_file() else '')
    if wanted:
        uid = internal.get(wanted.upper())
        if uid is None and os.getenv('S1_ID'):
            raise ValueError(f'Unknown S1_ID {wanted}. Run s1 list')
        return uid
    return paired[0] if len(paired) == 1 else None


def load(width, height, units=None):
    """(Lens or None, one line for the log). None is the ideal pinhole camera."""
    units = units or _load(SDK/'robot/s1/wifi/units.py')
    if mode(units.DEV_ENV) == 'pinhole':
        return None, 'SIM camera: ideal pinhole (sim.camera=pinhole)'
    uid = selected(units)
    if uid is None:
        return None, 'SIM camera: ideal pinhole, no S1 selected. Run s1 select ID'
    size = f'{width}x{height}'
    folder = units.ROOT/uid/'camera'/size
    if not (folder/'camera.json').is_file():
        return None, f'SIM camera: ideal pinhole, {uid} has no {size} calibration. Run s1 calib start'
    profile = json.loads((folder/'camera.json').read_text())
    # Validate and serialize exactly like the command sent to the robot.
    command = _load(SDK/'robot/s1/wifi/video_options.py').calibration_command(profile, uid, size)
    fx, fy, cx, cy, *d = map(float, command.split()[2:])
    lens = Lens([fx, 0, cx, 0, fy, cy, 0, 0, 1], d, width, height)
    text = f'SIM camera: lens of {uid}, image_raw distorted, H.264 corrected'
    if lens.missing:
        text += '. %.2f%% of the pixels are outside the calibrated range and black' % (100*lens.missing)
    return lens, text
