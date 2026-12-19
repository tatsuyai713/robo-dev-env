"""Camera, gimbal and ball geometry of the S1 that the ball-follow training renders and learns.

Pure Python (no torch), so every training step, the tests and the export share one set of numbers.
Coordinates: x forward, y left, z up (metres, radians). Tilt is positive DOWN, as joint_states
position[5], the ROS convention and MuJoCo models/s1.xml (joint "tilt", axis +y).
"""
import math

WIDTH, HEIGHT = 640, 360
# Focal length in pixels at 640x360 (the vision node's frame, a downscale of the full 1280x720 view):
# f = 320 px, horizontal FOV = 2*atan(320/320) = 90 deg, vertical 58.7 deg.
# UNCALIBRATED. No lens calibration of the S1 exists in the repo (no camera.json) and lens distortion is
# not modelled. Evidence: frame 450 of the real recording s1-real-20261216-043210 shows the blaster muzzle
# at the bottom edge (top v~632, ~170 px wide, centre u~662 at 1280x720); projecting the URDF blaster mesh
# through the URDF camera_optical_link pose reproduces it for f = 620-640 px @1280, while the earlier
# training value f = 480 px @640 (960 @1280) would put the muzzle outside the frame. The SIM renders the
# same f (models/s1.xml fovy 58.72).
FOCAL = 320.
# Pose of camera_optical_link (robomaster_description camera.urdf.xacro = models/s1.xml camera "rgb"):
PAN_HEIGHT = .20555    # tilt axis above the floor; the pan and tilt axes meet above the chassis centre
CAM_FORWARD = .07453   # camera ahead of the tilt axis, along the gimbal direction
CAM_UP = .0295         # camera above the tilt axis -> 0.235 m above the floor at tilt 0
CAM_UPTILT = .04161    # optical axis 2.38 deg above the gimbal axis (fixed, URDF rpy 0.041623)
# Gimbal limits (models/s1.xml, sdk/robot/s1/gimbal_travel.hpp): pan +-250 deg, tilt 35 deg up ... 20 deg down.
PAN_LIMIT = math.radians(250)
TILT_UP, TILT_DOWN = math.radians(35), math.radians(20)
# Ball: the SIM ball world and the training palette ball, radius 5 cm resting on the floor.
BALL_RADIUS = .05
# Intended stopping distance: ball centre 0.75 m (horizontal) from the chassis centre.
STOP_DISTANCE = .75
# Trained ball distances (horizontal, chassis centre -> ball centre). NEAR: the whole ball is still in the
# image at the 20 deg down limit (lowest ball edge at v~355 of 360); FAR: the ball is still >= 18 px wide
# (2-3 CNN cells). At tilt 0 the ball centre leaves the image below ~0.44 m; the gimbal can centre a floor
# ball down to ~0.58 m (20 deg limit).
NEAR, FAR = .30, 1.80
# Scenes that start with the gimbal level (tilt 0, as the app starts) place the ball at least this far
# (ball centre, before its +-0.09 m oscillation). Nearer, a floor ball at tilt 0 is cut by the bottom edge
# (its centre leaves the image below ~0.44 m) and hidden behind the muzzle; at 0.30 m no pixel of it is in
# the image, so no policy can see it from a level start.
LEVEL_NEAR = .60
# The real S1 sees its own blaster muzzle at the bottom centre (orange ring, grey bore; recording above,
# 640x360 coordinates). The SIM model has no blaster, so training shows it in about half of the images.
MUZZLE_U, MUZZLE_V, MUZZLE_OUTER, MUZZLE_INNER = 331., 358., 42.5, 26.


def camera_offset(tilt):
    """Camera position relative to the pan/tilt pivot in the pan frame: (forward, up)."""
    c, s = math.cos(tilt), math.sin(tilt)
    return CAM_FORWARD*c+CAM_UP*s, CAM_UP*c-CAM_FORWARD*s


def aim(distance, height=BALL_RADIUS-PAN_HEIGHT):
    """Tilt (+down) that puts a point `distance` ahead of the pivot at `height` on the optical axis,
    and the camera-to-point range. Not clamped to the gimbal limits."""
    tilt = 0.
    for _ in range(30):
        fwd, up = camera_offset(tilt)
        tilt = math.atan2(up-height, distance-fwd)+CAM_UPTILT
    fwd, up = camera_offset(tilt)
    return tilt, math.hypot(distance-fwd, height-up)


def diameter(distance):
    """Apparent diameter in pixels of the floor ball at `distance` when the gimbal centres it
    (perspective outline of a sphere on the optical axis: 2 f tan(asin(R/range)))."""
    _, rng = aim(distance)
    return 2*FOCAL*math.tan(math.asin(BALL_RADIUS/rng))


# The size the policy stops at, derived from f and STOP_DISTANCE (46.5 px at f = 320, 0.75 m): the
# centred camera (tilt 16 deg down) is ~0.08 m ahead of the chassis centre and ~0.185 m above the ball
# centre, so the range is 0.69 m. (The old fixed 64 px target means 0.56 m with this camera.)
STOP_DIAMETER = diameter(STOP_DISTANCE)
# Apparent diameters the CNN must handle: FAR ~18 px, NEAR ~120 px (with margins, and off-axis stretch).
DIAMETER_MIN, DIAMETER_MAX = 16., 128.
# Pixel errors of the old 480 px camera, kept as the same ANGLES: 1 px at f = 480 is PX px now.
PX = FOCAL/480


# The camera model as recorded in the training results (vision.json "optics").
OPTICS = dict(focal_px_at_640=FOCAL, calibrated=False, camera_above_floor_m=round(PAN_HEIGHT+CAM_UP, 5),
              camera_ahead_of_tilt_axis_m=CAM_FORWARD, camera_above_tilt_axis_m=CAM_UP,
              optical_axis_up_rad=CAM_UPTILT, ball_radius_m=BALL_RADIUS, ball_on_floor=True,
              distance_m=[NEAR, FAR], stop_distance_m=STOP_DISTANCE, stop_diameter_px=round(STOP_DIAMETER, 2))

# Result formats. vision.json: the recognition network (image -> ball detection: seen, centre, size, colour);
# plan.json: the plan network (detection + gimbal angles -> motion and LED). Results in any earlier format
# (the 20-feature pair, the end-to-end visual.json) are refused: retrain them with the current SDK.
ENCODER_SCHEMA = 's1-ball-vision-detection-v3'
PLAN_SCHEMA = 's1-ball-plan-detection-v3'
# Inputs of the plan network, as image_actor.Plan.inputs normalises them (inside plan.onnx).
SPEED, OMEGA = 1.5, math.pi/2  # forward speed m/s and the turn / gimbal rates rad/s at full output


def mismatch(record):
    """None if a result's recorded "optics" is the camera model above, else the reason (Japanese).

    Lengths are compared to 0.1 mm and angles to 1e-4 rad: results before 2026-12-19 stored the camera
    height rounded to 0.1 mm (0.2351 for 0.23505); the renderer used the exact constants."""
    if not isinstance(record, dict):
        return '学習結果に、学習したカメラの寸法（optics）の記録がありません。カメラの模型を直す前の SDK で学習した結果です'
    for key, value in OPTICS.items():
        have = record.get(key)
        same = (isinstance(have, list) and isinstance(value, list) and len(have) == len(value)
                and all(isinstance(a, (int, float)) and abs(a-b) <= 1e-4 for a, b in zip(have, value))
                if isinstance(value, list) else have is value if isinstance(value, bool)
                else isinstance(have, (int, float)) and not isinstance(have, bool) and abs(have-value) <= 1e-4)
        if not same:
            return f'学習したカメラの寸法が今の SDK と違います（{key}: 学習 {have}、今の optics.py {value}）'
    return None


def accepted(schema, current, record):
    """None if a result file of format `schema` may be used where `current` is expected, else the reason."""
    if schema != current:
        return f'形式 {schema} は今の SDK では使えません（{current} が必要です）'
    return mismatch(record)
