"""S1 pinhole calibration. All files stay on the development PC."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import time

import cv2
import numpy as np

import units
import video_options

GRID = (9, 6)  # inner corners of 10 x 7 squares
MIN_VIEWS = 12


def board(path):
    squares = ''.join(f'<rect x="{x*25}" y="{y*25}" width="25" height="25"/>'
                      for y in range(7) for x in range(10) if (x+y) % 2 == 0)
    path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm" '
                    'viewBox="0 0 297 210"><rect width="297" height="210" fill="white"/>'
                    f'<g transform="translate(23.5 17.5)">{squares}</g></svg>')
    print(path.resolve(), 'A4 landscape, 100%, 25 mm squares')


def detect(image):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    ok, corners = cv2.findChessboardCorners(gray, GRID, cv2.CALIB_CB_ADAPTIVE_THRESH |
                                           cv2.CALIB_CB_NORMALIZE_IMAGE | cv2.CALIB_CB_FAST_CHECK)
    if not ok:
        return None
    return cv2.cornerSubPix(gray, corners, (5, 5), (-1, -1),
                            (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, .01))


def fit(views, size, square):
    if len(views) < MIN_VIEWS:
        raise ValueError(f'Need {MIN_VIEWS} different views, found {len(views)}')
    points = np.zeros((GRID[0]*GRID[1], 3), np.float32)
    points[:, :2] = np.indices(GRID).T.reshape(-1, 2) * (square / 1000)
    centers = np.array([v.reshape(-1, 2).mean(0) for v in views])
    if np.any(np.ptp(centers, axis=0) < np.array(size)*.2):
        raise ValueError('Move the board across the image, including top, bottom and sides')
    rms, k, d, rotations, translations = cv2.calibrateCamera(
        [points]*len(views), views, size, None, None)
    normals = np.array([cv2.Rodrigues(r)[0][:, 2] for r in rotations])
    if np.any(np.ptp(normals[:, :2], axis=0) < .25):
        raise ValueError('Include tilted views about both axes')
    if not np.isfinite(rms) or rms > 1 or not np.isfinite(d).all():
        raise ValueError(f'Calibration rejected: RMS {rms:.3f} px. Retake sharp, varied views')
    w, h = size
    if not (0 < k[0, 2] < w and 0 < k[1, 2] < h and .8 < k[0, 0]/k[1, 1] < 1.25):
        raise ValueError('Implausible intrinsics. Check the board and image size')
    edges = np.float64([[0, h/2], [w, h/2], [w/2, 0], [w/2, h]]).reshape(-1, 1, 2)
    rays = cv2.undistortPointsIter(edges, k, d, None, None,
        (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 100, 1e-9)).reshape(-1, 2)
    projected = cv2.projectPoints(np.column_stack((rays, np.ones(4))), np.zeros(3),
                                  np.zeros(3), k, d)[0]
    if not np.allclose(projected, edges, atol=.01, rtol=0):
        raise ValueError('Unstable distortion near edges. Add more captures near all four edges')
    angles = np.degrees(np.arctan(rays))
    fov = [angles[1, 0]-angles[0, 0], angles[3, 1]-angles[2, 1]]
    if not all(0 < angle < 180 for angle in fov):
        raise ValueError('Invalid field of view. Add more captures near the edges')
    errors = []
    for view, r, t in zip(views, rotations, translations):
        pred = cv2.projectPoints(points, r, t, k, d)[0]
        errors.append(float(np.sqrt(np.mean(np.sum((pred-view)**2, axis=2)))))
    return dict(width=w, height=h, distortion_model='plumb_bob', k=k.flatten().tolist(),
                d=d.flatten().tolist(), fov_deg=fov, rms_px=rms, per_view_px=errors,
                square_mm=square, corners=list(GRID))


def samples(folder, size):
    for path in sorted(folder.glob('*.png')):
        image = cv2.imread(str(path))
        if image is None or image.shape[1::-1] != size:
            raise ValueError(f'Bad image or unexpected resolution: {path}')
        pts = detect(image)
        if pts is None:
            raise ValueError(f'Cannot detect 9 x 6 corners: {path}')
        yield path, pts


def capture(uid, folder, size, headless):
    import rclpy
    from foxglove_msgs.msg import CompressedVideo
    from h264 import Decoder
    decoder = Decoder()
    from rclpy.qos import qos_profile_sensor_data
    if not headless and not os.getenv('DISPLAY'):
        raise ValueError('Use the KDE terminal or --headless')
    previous = [pts for _, pts in samples(folder, size)]
    with ExitStack() as stack:
        units.direct(uid)
        rclpy.init(args=[])
        stack.callback(rclpy.try_shutdown)
        node = rclpy.create_node('s1_calib',namespace=units.namespace(uid))
        stack.callback(node.destroy_node)
        latest = []
        qos = qos_profile_sensor_data
        qos.depth = 30
        node.create_subscription(CompressedVideo, 'camera/image_color', latest.append, qos)
        if not headless:
            stack.callback(cv2.destroyAllWindows)
        print('Move and tilt the board. Auto capture. Q or Ctrl+C to finish.', flush=True)
        last_frame = time.monotonic()
        last_saved = 0
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=.2)
            if not latest:
                if time.monotonic()-last_frame > 15:
                    raise ValueError(f'No image on {units.namespace(uid)}/camera/image_color for 15 seconds')
                continue
            frame = decoder.decode(latest.pop())
            if frame is None:
                continue
            last_frame = time.monotonic()
            if (frame.width, frame.height) != (1280,720):
                raise ValueError(f'Unexpected stream {frame.width}x{frame.height}')
            image = frame.to_ndarray(format='bgr24')
            if size != (1280,720):
                image = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
            pts = detect(image)
            if pts is not None:
                if last_frame-last_saved > 1 and all(
                        np.linalg.norm(old-pts, axis=2).mean() > size[0]*.04 for old in previous):
                    path = folder/f'{time.time_ns()}.png'
                    if not cv2.imwrite(str(path), image):
                        raise ValueError(f'Cannot save {path}')
                    previous.append(pts)
                    last_saved = last_frame
                    print(f'{len(previous)} views: {path.name}', flush=True)
                cv2.drawChessboardCorners(image, GRID, pts, True)
            if not headless:
                cv2.putText(image, f'Views {len(previous)} / {MIN_VIEWS}+   Q: finish',
                            (12, 30), cv2.FONT_HERSHEY_SIMPLEX, .7, (0, 210, 255), 2)
                cv2.imshow('S1 calibration', image)
                if cv2.waitKey(1) & 255 in (27, ord('q'), ord('Q')):
                    break


def robot(uid, command):
    """One calibration request to the Launcher. Needs the S1 on Wi-Fi."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from robot.s1.wifi import client
    with client.connection(uid) as agent:
        return agent.request(command)


def robot_profile(uid):
    """Coefficients applied on the robot, or None. An older Launcher never corrects live video."""
    reply = robot(uid, 'CALIB_STATUS')
    return None if reply in ('OFF', 'REJECTED') else reply


def switch(uid, command):
    reply = robot(uid, command)
    if reply == 'REJECTED':
        raise ValueError('This Launcher cannot correct live video. Run s1 setup to update it, then restart the S1')
    if reply != 'OK':
        raise ValueError('S1 rejected the calibration: '+reply[:80])
    expected = command.split(' ', 1)[1]
    if (robot_profile(uid) or 'OFF') != expected:
        raise ValueError('The S1 did not keep the calibration')


def main():
    parser = argparse.ArgumentParser(prog='s1 calib')
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('board', help='generate the printable target').add_argument(
        '--output', type=Path, default=Path('s1-board.svg'))
    for name in ('start','status','save','check','on','off'):
        cmd = sub.add_parser(name)
        cmd.add_argument('--id', help='paired S1 serial (default: selected S1)')
        cmd.add_argument('--size', default='1280x720', choices=('1280x720','640x360'))
        if name == 'start':
            cmd.add_argument('--headless', action='store_true')
            cmd.add_argument('--new', action='store_true', help='archive previous captures')
        if name == 'save':
            cmd.add_argument('--square-mm', type=float, default=25.)
            cmd.add_argument('--replace', action='store_true', help='replace saved calibration')
    args = parser.parse_args()
    if args.action == 'board':
        return board(args.output)
    uid = subprocess.check_output([sys.executable, '-B', units.__file__, 'resolve',
                                   *([args.id] if args.id else [])], text=True).strip()
    root = units.ROOT/uid/'camera'/args.size
    folder = root/'views'
    target = root/'camera.json'
    size = tuple(map(int, args.size.split('x')))
    print(uid, root, flush=True)
    enabled = root/'undistort.on'
    if args.action in ('on', 'off') and args.size != video_options.FULL:
        raise ValueError('Live video is 1280x720. Use s1 calib '+args.action+' without --size')
    if args.action == 'off':
        switch(uid, 'CALIB OFF')
        enabled.unlink(missing_ok=True)
        print('Onboard undistortion OFF for the next camera session')
        return
    if args.action == 'on':
        if not target.is_file():
            raise ValueError('Run s1 calib save at the requested resolution first')
        switch(uid, video_options.calibration_command(json.loads(target.read_text()), uid, args.size))
        enabled.touch(mode=0o600)
        print('Onboard undistortion ON for the next camera session')
        print('camera/image_color (H.264) is corrected. camera/image_raw stays distorted.')
        return
    if args.action == 'start':
        # The captures come from the H.264 image. Another PC may have enabled the correction.
        if enabled.exists() or robot_profile(uid):
            raise ValueError('Use s1 calib off before collecting images')
        if args.new and folder.exists():
            folder.rename(root/f'views-{time.time_ns()}')
        folder.mkdir(parents=True, exist_ok=True)
        return capture(uid, folder, size, args.headless)
    files = sorted(folder.glob('*.png'))
    if args.action == 'status':
        try:
            active = robot_profile(uid)
            saved = target.exists() and args.size == video_options.FULL and \
                video_options.calibration_command(json.loads(target.read_text()), uid, args.size).split(' ', 1)[1]
            print('Onboard undistortion', 'OFF' if active is None else 'ON' if active == saved else
                  'ON with other coefficients. Run s1 calib on to send the saved ones')
        except OSError as exc:
            print('Onboard undistortion unknown, S1 not reachable:', exc)
        print(f'{len(files)} views, minimum {MIN_VIEWS}, saved={target.exists()}')
        return
    if args.action == 'save':
        if target.exists() and not args.replace:
            raise ValueError('Already saved. Use save --replace to replace after validation')
        if not 0 < args.square_mm < 1000:
            raise ValueError('Invalid --square-mm')
        pairs = list(samples(folder, size))
        data = fit([pts for _, pts in pairs], size, args.square_mm)
        data.update(serial=uid, samples=[path.name for path, _ in pairs])
        with tempfile.NamedTemporaryFile('w', dir=root, delete=False) as tmp:
            json.dump(data, tmp, indent=2, allow_nan=False)
        os.replace(tmp.name, target)
        if enabled.exists():
            print('The S1 still uses the previous values. Run s1 calib on to send the new ones.')
    if not target.exists():
        raise ValueError('No calibration yet. Run s1 calib start, then s1 calib save')
    data = json.loads(target.read_text())
    if data['serial'] != uid or (data['width'],data['height']) != size:
        raise ValueError('Camera profile mismatch')
    print('Raw: horizontal %.2f deg, vertical %.2f deg' % tuple(data['fov_deg']))
    fx, _, cx, _, fy, cy, *_ = data['k']
    span = lambda n, f, c: np.degrees(np.arctan(c/f) + np.arctan((n-c)/f))
    print('Rectified pinhole: horizontal %.2f deg, vertical %.2f deg' %
          (span(size[0], fx, cx), span(size[1], fy, cy)))
    print('RMS %.3f px, worst %.3f px, %d views' %
          (data['rms_px'], max(data['per_view_px']), len(data['samples'])))
    print('K', data['k'], '\nD', data['d'])
    if args.action == 'check' and files:
        image = cv2.imread(str(files[-1]))
        corrected = cv2.undistort(image, np.array(data['k']).reshape(3,3), np.array(data['d']))
        if not cv2.imwrite(str(root/'check.jpg'), np.hstack((image, corrected))):
            raise ValueError('Failed to write check.jpg')
        print(root/'check.jpg', '(left: original, right: undistorted)')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, cv2.error, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
