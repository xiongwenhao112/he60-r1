from pathlib import Path
import subprocess
import sys
root=Path(__file__).resolve().parent
tests=root/'fw/tests'
cases=[
 ['check_image.py'],[tests/'test_upgrade.py',tests/'custom.elf'],
 [tests/'test_tools.py',tests/'custom.elf'],
 [tests/'test_noise.py',tests/'original.elf',tests/'custom.elf'],
 ['test_limits.py'],['test_edges.py'],['test_path.py'],['test_persistence.py'],['test_calibration.py']
]
for case in cases:
 subprocess.run([sys.executable,*map(str,case)],cwd=root,check=True)
