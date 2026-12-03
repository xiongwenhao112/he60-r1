from pathlib import Path
import json,sys
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w/'fw/tests'))
from test_upgrade import Board,REST,BOTTOM
b=Board(w/'fw/tests/custom.elf')
rows=[]
for threshold in (0,1,128,254,255):
 for rt in (0,12):
  b.reset()
  assert b.command(131,0,17,1,threshold,rt,rt,0)[0]==131
  state=[]
  for raw in (REST,BOTTOM,3300,REST):
   b.codes[17]=raw;b.scan(120);key=b.cpu.mem_read(b.symbols['key_matrix']+17*10,10)
   state.append([key[6],bool(key[9])])
  rows.append((threshold,rt,state));print(threshold,rt,state)
(w/'edges.json').write_text(json.dumps(rows))
