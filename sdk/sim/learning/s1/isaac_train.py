"""Run the S1 learner inside Isaac Lab's Python and export before Kit shuts down."""
from pathlib import Path
import os
import sys


def option(options, name, default):
    return options[options.index(name) + 1] if name in options[:-1] else default


def kit_device(options):
    """Device of Kit and PhysX: the one s1_learning.main will choose, so that both agree (also after a CPU fallback)."""
    import torch
    import s1_learning
    device, _ = s1_learning.choose_device(option(options, '--device', s1_learning.DEVICE_DEFAULT), 'isaac',
                                          int(option(options, '--parallel', '16')), torch.cuda.is_available())
    return 'cuda:0' if device == 'gpu' else 'cpu'


def main():
    if os.environ.get('S1_PROJECT_DIR'):
        sys.path.insert(0, os.environ['S1_PROJECT_DIR'])
    project = os.environ.get('S1_PROJECT_DIR')
    generated = bool(project) and (Path(project)/'model.py').is_file()  # project with its own model
    if not generated:
        import train
    from isaaclab.app import AppLauncher

    options = sys.argv[1:]
    sys.argv[1:] = []  # Avoid forwarding learner flags to Kit.
    if generated:
        device = kit_device(options)
    else:  # the fixed goal trainer: --device gpu is the first NVIDIA GPU
        device = 'cuda:0' if option(options, '--device', 'cpu') == 'gpu' else 'cpu'
    launcher = AppLauncher(headless=True, device=device)
    try:
        if generated:
            import s1_learning
            s1_learning.main([project, '--engine', 'isaac', '--output', '/s1-result', *options])
        else:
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
