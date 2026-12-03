import json, random, struct, sys
from pathlib import Path
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w/'fw/tests'))
from test_upgrade import Board, REST, BOTTOM, KEYS
geo=json.loads((w/'geometry.json').read_text()); logical=json.loads((w/'fw/tests/keyboard.json').read_text())
class Chain:
 def __init__(self):
  self.b=Board(w/'fw/tests/custom.elf');self.b.reset();self.samples=0
  for i in range(KEYS):
   assert self.b.command(129,0,0,i,1,i+2)[0]==129
  self.b.reports.clear(); self.bitmap=set()
 def frame(self,codes):
  for address in range(8):
   values=[codes[ref-1] if ref else 0 for ref in (r['inputs'][address] for r in geo['rows'])]
   self.b.cpu.mem_write(self.b.symbols['adc_buffer'],struct.pack('<9H',*values))
   self.b.call('DMA1_Channel1_IRQHandler')
  self.b.call('matrix_scan');self.b.logic()
  for iface,rid,data in self.b.reports:
   if iface==0:
    assert rid==0 and len(data)==28
    self.bitmap={i for i in range(160) if data[8+i//8] & 1<<(i%8)}
  self.b.reports.clear();self.b.gpio.clear(); self.samples+=1
 def state(self,key):
  raw=self.b.cpu.mem_read(self.b.symbols['key_matrix']+10*key,10)
  return [raw[6],int(bool(raw[9])),int(key+4 in self.bitmap)]
def test():
 c=Chain(); keys=[];trace=[]
 for key in range(KEYS):
  codes=[REST]*KEYS
  elapsed=[]
  keytrace=[]
  for target,level in [(True,BOTTOM),(False,REST)]:
   codes[key]=level; at=None
   for j in range(1,33):
    c.frame(codes)
    assert not c.bitmap-{key+4} and not c.b.states()-{key},(key,c.bitmap,c.b.states())
    travel,on,hid=c.state(key);assert on==hid
    if key==17:keytrace.append([level,travel,on])
    if at is None and bool(on)==target:at=j
   assert at is not None and bool(c.state(key)[1])==target
   elapsed.append(at)
  route=next((r['mux'],r['inputs'].index(key+1),r['gpio']) for r in geo['rows'] if key+1 in r['inputs'])
  keys.append(dict(id=key+1,xy=geo['xy'][str(key+1)],stock=logical['keymap'][0][key],testHid=key+4,press=elapsed[0],release=elapsed[1],mux=route[0],address=route[1],gpio=route[2]))
  if key==17:trace=keytrace
 rng=random.Random(20261203); chord_sizes=[]; counts=0
 for i in range(120):
  n=[0,1,6,8,16,32,48,69][i%8];chord=set(rng.sample(range(KEYS),n))
  codes=[BOTTOM if k in chord else REST for k in range(KEYS)]
  for frame in range(20):c.frame(codes)
  assert c.b.states()==chord and c.bitmap=={k+4 for k in chord},(i,n,len(c.bitmap))
  chord_sizes.append(n);counts+=1
 for i in range(32):c.frame([REST]*KEYS)
 assert not c.bitmap
 # Walk recovered partial-release RT state through the same physical routing.
 for cont in (0,1):
  for k in range(KEYS):c.b.actuation(k,100,12,12,cont)
  for raw,want in [(3050,True),(2820,False),(2990,True),(2400,False)]:
   for i in range(64):c.frame([raw]*KEYS)
   assert c.b.states()==(set(range(KEYS)) if want else set())
   assert c.bitmap==({k+4 for k in range(KEYS)} if want else set())
 result={'keys':keys,'trace':trace,'chords':counts,'sizes':sorted(set(chord_sizes)),'sweeps':c.samples}
 (w/'channel-results.json').write_text(json.dumps(result,separators=(',',':')))
 print('PASS 69 independent physical-net DMA paths to 69 distinct remapped HID bits; isolated press/release and no other bit, 120 deterministic chords including 69 simultaneous bits; 69-channel RT and continuous RT. Complete sweeps',c.samples,flush=True)
 print('Measured fresh frames down/up',sorted({(k['press'],k['release']) for k in keys}))
if __name__=='__main__':test()
