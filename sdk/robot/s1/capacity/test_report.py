import json
import tempfile
import unittest
from pathlib import Path
from sdk.robot.s1.capacity.report import summarize


class ReportTests(unittest.TestCase):
    def test_missing_and_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'run.jsonl'
            rows = [{'system': {'uptime_s': i, 'wlan0_rx_bytes': counter,
                                'cpu_core_busy_pct': [0, None, 20*i],
                                'cpu_core_freq_khz': [400000+i*100000,None,0]},
                     'raw': {'thermal': {'unit':'driver_raw','value':{'last':60+i}}}}
                    for i,counter in enumerate((10, 2, 30))]
            path.write_text('\n'.join(map(json.dumps,rows)))
            result = summarize(path)
            self.assertIsNone(result['wlan0_rx_bytes_delta'])
            self.assertEqual(result['mean_core_busy_pct'],[0,None,20,None,None])
            self.assertEqual(result['max_thermal_raw'],62)
            self.assertEqual(result['min_core_freq_khz'],[400000,None,None,None,None])
            self.assertEqual(result['max_core_freq_khz'],[600000,None,None,None,None])
            self.assertIsNone(result['free_mib'])
            self.assertIsNone(result['valid'])
            with path.open('a') as stream:
                stream.write('\n'+json.dumps(rows[0]))
            with self.assertRaisesRegex(ValueError,'uptime reset'):
                summarize(path)
