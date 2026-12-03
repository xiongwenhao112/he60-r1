from pathlib import Path
import sys,zlib,struct
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w/'fw/tests'))
from test_upgrade import Board,REST,BOTTOM
class Persistent(Board):
 def __init__(self,flash):
  self.flash=flash;self.connected=False;self.written=0;self.erased=0
  super().__init__(w/'fw/tests/custom.elf')
 def write_cache(self,*_):
  # Let the actual wear-leveling function execute instead of the cache-only stub.
  return
 def call(self,name,*args):
  if name=='eeconfig_init' and not self.connected:
   self.connected=True
   def region(addr,n):
    assert 0<=addr<=len(self.flash)-n and not (addr%4)
   def read(addr,ptr,words,*_):
    n=words*4;region(addr,n);self.cpu.mem_write(ptr,bytes(self.flash[addr:addr+n]));return 1
   def write(addr,ptr,words,*_):
    n=words*4;region(addr,n);data=self.cpu.mem_read(ptr,n)
    assert all((old&new)==new for old,new in zip(self.flash[addr:addr+n],data))
    self.flash[addr:addr+n]=data;self.written+=n;return 1
   def erase(sector,*_):
    addr=sector*2048;region(addr,2048);self.flash[addr:addr+2048]=b'\xff'*2048;self.erased+=1;return 1
   self.stub('flash_read',read);self.stub('flash_write',write);self.stub('flash_erase',erase)
   self.stub('crc32_compute',lambda ptr,n,seed,*_:zlib.crc32(self.cpu.mem_read(ptr,n),seed))
   super().call('wear_leveling_init')
  return super().call(name,*args)
def run():
 flash=bytearray(b'\xff'*(128*2048))
 b=Persistent(flash)
 assert b.written and b.erased
 for prof in range(4):
  for layer in range(4):
   code=2+4*prof+layer
   assert b.command(129,prof,layer,17,1,code)[0]==129
 assert b.command(114,4)[0]==114
 for _ in range(3):
  b=Persistent(flash)
  assert b.stats()[0]==4
  for prof in range(4):
   for layer in range(4):assert b.command(128,prof,layer,17)[1]==2+4*prof+layer
  b.travel(17,BOTTOM);assert b.bitmap()=={4}
  b.travel(17,REST);assert not b.bitmap()
 # Trigger at least one log consolidation after boot.
 for i in range(19000):assert b.command(129,0,0,17,1,2+i%2)[0]==129
 assert b.erased>0
 print('writes',b.written,'erased sectors',b.erased,flush=True)
 b=Persistent(flash)
 assert b.stats()[0]==4 and b.command(128,0,0,17)[1]==3
 for prof in range(4):
  for layer in range(4):
   if prof or layer: assert b.command(128,prof,layer,17)[1]==2+4*prof+layer
 print('PASS 3 clean-RAM simulated boots restore all 16 layouts and USB preference; 19000 keymap write commands and a fourth boot recover last mapping; CRC and flash peripherals modeled.')
if __name__=='__main__':run()
