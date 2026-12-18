"""Start Kit before loading the PhysX backend of duck train."""
from pathlib import Path
import sys

import duck_learning


def main():
    from isaaclab.app import AppLauncher
    import torch

    options = sys.argv[1:]
    sys.argv[1:] = []
    sys.path.insert(0, '/microduck-isaac')
    device, _ = duck_learning.choose_device(options[options.index('--device') + 1], 'isaac',
                                            int(options[options.index('--parallel') + 1]), torch.cuda.is_available())
    launcher = AppLauncher(headless=True, device='cuda:0' if device == 'gpu' else 'cpu')
    duck_learning.main(options)
    if not Path('/result/output/manifest.json').is_file():
        raise RuntimeError('Missing Isaac training result')
    # Kit can exit the interpreter; never hide a training failure in finally.
    launcher.app.close(skip_cleanup=True)


if __name__ == '__main__':
    main()
