"""Japanese progress lines for the ball-follow training (sim.sh).

Every line says which stage, how far (done/total), the elapsed time and the estimated time left.
The estimate uses the average time per step of the stage so far.
"""
import time


def clock(seconds):
    seconds = max(0, int(round(seconds)))
    return f'{seconds//60}:{seconds%60:02d}'


class Stage:
    """Progress of one stage: Stage('認識（CNN）の学習', 1800, 'ステップ'), then .show(done, extra)."""
    start = None  # time the whole command started (first Stage), for the total elapsed time

    def __init__(self, name, total, unit='ステップ'):
        self.name, self.total, self.unit = name, total, unit
        self.t0 = time.monotonic()
        if Stage.start is None:
            Stage.start = self.t0

    def show(self, done, extra=''):
        now = time.monotonic()
        rate = (now-self.t0)/max(done, 1)
        left = rate*(self.total-done)
        tail = f'、{extra}' if extra else ''
        print(f'[学習] {self.name}: {done}/{self.total} {self.unit}{tail}'
              f'（経過 {clock(now-Stage.start)}、この段階の残り約 {clock(left)}）', flush=True)


def elapsed():
    return clock(time.monotonic()-(Stage.start or time.monotonic()))
