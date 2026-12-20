"""The build folders of one project under dev-env/artifacts, for duck project delete and s1 project delete.

sdk/build (tools/build-project) keeps a CMake build folder per project in artifacts/cmake/KEY/TARGET-BACKEND,
where KEY is the first 16 hex digits of sha256("HOST_PROJECT_PATH:IMAGE_ID:ABI"). Only folders that can be
told apart safely are returned:

  cmake_builds(art, programs, prefixes)  folders whose CMakeCache.txt names the program (DUCK_NAME=simapp_NAME,
                                         app_NAME ...) or the install prefix (/artifacts/s1-sim/NAME/host),
                                         whatever image built them
  keyed_builds(art, folder, ...)         the folders of KEY computed for the image that is installed now (S1 robot
                                         builds: their CMakeCache.txt names neither the project nor the program)
"""
import hashlib
import os
from pathlib import Path
import re
import subprocess

KEY = re.compile('[0-9a-f]{16}')


def _value(text, name):
    match = re.search(rf'^{name}:[A-Z]+=(.*)$', text, re.MULTILINE)
    return match[1].strip() if match else None


def artifact_dir(art, *parts):
    """削除候補までの途中にリンクがあると、実体が生成物の外にあるため除外する。"""
    path = Path(art)
    relative = Path(*parts)
    if relative.is_absolute() or '..' in relative.parts or path.is_symlink():
        return None
    for part in relative.parts:
        path /= part
        if path.is_symlink() or not path.is_dir():
            return None
    return path


def cmake_builds(art, programs=(), prefixes=()):
    root = artifact_dir(art, 'cmake')
    if root is None:
        return []
    found = []
    for key in sorted(root.iterdir()):
        if key.is_symlink() or not key.is_dir() or not KEY.fullmatch(key.name):
            continue
        for build in sorted(key.iterdir()):
            cache = build/'CMakeCache.txt'
            if build.is_symlink() or not build.is_dir() or cache.is_symlink() or not cache.is_file():
                continue
            text = cache.read_text(errors='replace')
            if _value(text, 'DUCK_NAME') in programs or _value(text, 'CMAKE_INSTALL_PREFIX') in prefixes:
                found.append(build)
    return found


def host_project(folder):
    """The project path as tools/build-project hashes it (the Docker host's path inside the desktop container)."""
    path = os.path.realpath(folder)
    host = os.environ.get('ROBOT_HOST_WORKSPACE')
    if host and Path('/robo-dev-env/dev-env/scripts').is_dir():
        for prefix, base in (('/robo-dev-env/workspace/', os.environ.get('ROBOT_USER_WORKSPACE') or host + '/../workspace'),
                             ('/robo-dev-env/dev-env/', host)):
            if path.startswith(prefix):
                return base + '/' + path[len(prefix):]
    return path


def build_key(folder, image, abi):
    try:
        image_id = subprocess.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', image],
                                  capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    if not image_id.startswith('sha256:'):
        return None
    return hashlib.sha256(f'{host_project(folder)}:{image_id}:{abi}'.encode()).hexdigest()[:16]


def keyed_builds(art, folder, image, abi, build, output):
    """[artifacts/cmake/KEY/BUILD, artifacts/bin/OUTPUT/KEY] that exist, for the image installed now."""
    key = build_key(folder, image, abi)
    if not key:
        return []
    folder = artifact_dir(art, 'cmake', key, build)
    if folder is not None:
        cache = folder/'CMakeCache.txt'
        if cache.is_symlink():
            return []
        if cache.is_file() and _value(cache.read_text(errors='replace'), 'CMAKE_INSTALL_PREFIX') != f'/artifacts/bin/{output}/{key}':
            return []
    return [p for p in (folder, artifact_dir(art, 'bin', output, key)) if p is not None]


def checked_targets(art, paths):
    """Recheck artifact parents after the user has confirmed the deletion list."""
    return [p for p in paths if not p.is_relative_to(art)
            or artifact_dir(art, p.parent.relative_to(art)) is not None]


def remove_empty_keys(paths):
    """After deleting artifacts/cmake/KEY/BUILD folders, remove KEY folders that are left empty."""
    for path in paths:
        parent = Path(path).parent
        if parent.parent.name == 'cmake' and (KEY.fullmatch(parent.name) or re.fullmatch(r'app-(paired-)?[0-9a-f]{16}', parent.name)):
            try:
                parent.rmdir()
            except OSError:
                pass


def hold(folder):
    """Keep a Native build folder (artifacts/bin/native/...) while it is deployed: a later build of the same app
    removes the earlier folders except those a deploy holds (tools/build-project). The lock ends with the process."""
    import fcntl
    descriptor = os.open(folder, os.O_RDONLY)
    fcntl.flock(descriptor, fcntl.LOCK_SH)
    return descriptor


def size(path):
    """Bytes under path (symlinks not followed)."""
    total = 0
    for root, dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def human(count):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if count < 1024 or unit == 'GB':
            return f'{count:.0f} {unit}' if unit == 'B' else f'{count:.1f} {unit}'
        count /= 1024


NATIVE_TARGETS = ('android', 'yocto', 'sil')


def native_folder(art, robot, name):
    """artifacts/bin/native/ROBOT/NAME when it holds only the TARGET/build.XXXXXXXX folders that
    tools/build-project makes for a Native app build, else None (not ours: leave it alone)."""
    folder = artifact_dir(art, 'bin/native', robot, name)
    if folder is None:
        return None
    for target in folder.iterdir():
        if target.is_symlink() or not target.is_dir() or target.name not in NATIVE_TARGETS:
            return None
        for build in target.iterdir():
            if build.is_symlink() or not build.is_dir() or not re.fullmatch(r'build\.[A-Za-z0-9]{8}', build.name):
                return None
    return folder


def native_cmake_builds(art, robot, names):
    """artifacts/cmake/app-[paired-]KEY/TARGET-native folders whose install prefix is under bin/native/ROBOT/NAME/."""
    root = artifact_dir(art, 'cmake')
    if root is None:
        return []
    prefixes = tuple(f'/artifacts/bin/native/{robot}/{name}/' for name in names)
    found = []
    for key in sorted(root.glob('app-*')):
        if key.is_symlink() or not key.is_dir() or not re.fullmatch(r'app-(paired-)?[0-9a-f]{16}', key.name):
            continue
        for build in sorted(key.iterdir()):
            cache = build/'CMakeCache.txt'
            if build.is_symlink() or not build.is_dir() or cache.is_symlink() or not cache.is_file():
                continue
            prefix = _value(cache.read_text(errors='replace'), 'CMAKE_INSTALL_PREFIX') or ''
            if prefix.startswith(prefixes):
                found.append(build)
    return found
