import json,sys
from pathlib import Path
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w/'fw/tests'))
from test_upgrade import Board, REST,BOTTOM
def check():
 b=Board(w/'fw/tests/custom.elf');n=0
 for rt,continuous in [(0,0),(12,0),(12,1)]:
  for threshold in range(256):
   b.reset()
   assert b.command(131,0,17,1,threshold,rt,rt,continuous)[0]==131
   for raw,held in [(REST,False),(BOTTOM,True),(BOTTOM,True),(REST,False)]:
    b.codes[17]=raw;b.scan(32)
    assert b.states()==({17} if held else set()),(rt,continuous,threshold,raw,b.states())
    b.logic();assert b.bitmap()==({20} if held else set())
   n+=1
 print('PASS all',n,'fixed/RT/continuous RT actuation configurations (0..255); resting, full travel, held at bottom and fully released, matrix and keyboard bit checked.')
if __name__=='__main__':check()
