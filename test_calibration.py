from pathlib import Path
import struct,sys
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w/'fw/tests'))
from test_upgrade import REST,KEYS
from test_persistence import Persistent
b=Persistent(bytearray(b'\xff'*(128*2048)))
b.clock_step=1
rest=[2180+i*2 for i in range(KEYS)]
b.codes=rest.copy()
hook=b.cpu.hook_add(__import__('unicorn').UC_HOOK_CODE,lambda *args:b.publish(),begin=b.symbols['analog_task']&~1,end=b.symbols['analog_task']&~1)
assert b.command(4)[0]==4
b.cpu.hook_del(hook)
def samples():
 d=b.cpu.mem_read(b.symbols['key_matrix'],10*KEYS)
 return [struct.unpack_from('<HHHBBBB',d,k*10) for k in range(KEYS)]
for k,(f,r,bot,dist,_,_,on) in enumerate(samples()):
 assert abs(r-rest[k])<=5 and bot-r==650 and not on,(k,r,bot)
b.codes=[r+860 for r in rest];b.scan(80)
saved=[(r,bot) for f,r,bot,*_ in samples()]
assert all(abs(target+860-bot)<=5 for target,(_,bot) in zip(rest,saved))
assert b.command(15)[0]==15
b=Persistent(b.flash);b.clock_step=1
for k,(f,r,bot,dist,_,_,on) in enumerate(samples()):
 assert bot-r==saved[k][1]-saved[k][0],(k,saved[k],r,bot)
print('PASS 69 different simulated rest levels, bottom-out extension and explicit save; all 69 calibrated spans restored after a clean-RAM simulated boot.')
