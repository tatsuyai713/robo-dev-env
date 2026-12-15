"""Run the S1 learner inside Isaac Lab's Python and export before Kit shuts down."""
from pathlib import Path
import os
import sys


def main():
    if os.environ.get('S1_PROJECT_DIR'):
        sys.path.insert(0, os.environ['S1_PROJECT_DIR'])
    import train
    from isaaclab.app import AppLauncher

    options = sys.argv[1:]
    sys.argv[1:] = []  # Avoid forwarding learner flags to Kit.
    launcher = AppLauncher(headless=True)
    try:
        sys.argv[1:] = ['train', '--engine', 'isaac', '--output', '/s1-result', *options]
        train.main()
        if not Path('/s1-result/manifest.json').is_file():
            raise RuntimeError('Missing training result')
    except Exception:
        # Kit's close() can exit Python directly. Preserve the training error.
        raise
    else:
        launcher.app.close(skip_cleanup=True)


if __name__ == '__main__':
    main()
