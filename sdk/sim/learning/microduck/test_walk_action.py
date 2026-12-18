import unittest

import control


class WalkAction(unittest.TestCase):
    def test_invalid_component_does_not_propagate(self):
        import torch

        intents = control.Intents(torch, 1, 'cpu')
        action, previous = torch.zeros(1, 14), None
        for _ in range(2):
            obs = control.observation(torch, torch.zeros(1, 3), torch.zeros(1, 3),
                                      torch.zeros(1, 15), torch.zeros(1, 15), action, intents)
            self.assertTrue(torch.isfinite(obs).all())
            bad = torch.ones(1, 14)
            bad[0, :3] = torch.tensor([float('nan'), float('inf'), -float('inf')])
            action = control.walk_action(torch, lambda _: bad, obs)
            previous = control.targets(torch, action, previous, intents.mouth)
            self.assertTrue(torch.isfinite(previous).all())
            self.assertEqual(float(action.sum()), 11.)
