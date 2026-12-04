from pathlib import Path
import subprocess,sys,unittest
ROOT=Path(__file__).resolve().parents[1]
class RetirementTests(unittest.TestCase):
    def test_old_workflow_has_no_schedule_and_old_command_cannot_collect(self):
        workflow=(ROOT/'.github/workflows/collect-consensus.yml').read_text(encoding='utf-8')
        self.assertNotIn('schedule:',workflow)
        self.assertNotIn('push:',workflow)
        result=subprocess.run([sys.executable,str(ROOT/'scripts/collect_consensus.py')],capture_output=True,text=True,check=True)
        self.assertIn('retired',result.stdout)
