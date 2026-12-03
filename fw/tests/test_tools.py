import sys
from pathlib import Path
from test_upgrade import Board, REST, BOTTOM
root=Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root/'src'/'tools'))
from he60_bench import status, rates, exchange
from he60_switch_curve import build


class SimulatedHid:
    def __init__(self,b): self.board=b
    def write(self,payload):
        assert len(payload)==65 and payload[0]==0
        self.response=self.board.command(payload[1],payload[2])
        return len(payload)
    def read(self,length,timeout):
        return self.response


b=Board(Path(sys.argv[1])); b.reset(); usb=SimulatedHid(b)
a=status(usb)
assert a.preferred_khz==8 and a.settle_us==20 and a.requested==0 and a.locked==0
b.clock_step=0; b.ticks=a.uptime+1000
for _ in range(200): b.scan()
z=status(usb)
assert rates(a,z)['produced']==200.0 and rates(a,z)['consumed']==200.0
assert len(exchange(usb,5,68))==64
try: exchange(usb,114,3)
except RuntimeError: pass
else: raise AssertionError
measure=[{'mm':size,'adc':adc} for size,adc in [(0,2400),(1,2480),(2,2650),(2,2652),(3,2830),(4,3050)]]
table=build(measure,4)
assert len(table)==1024 and table==sorted(table) and table[0]==0 and table[-1]==255
assert all(abs(table[round((adc-2400)*1023/650)]-round(size*255/4))<=1
           for size,adc in [(1,2480),(2,2651),(3,2830)])
for bad in ([],[{'mm':0,'adc':2400},{'mm':2,'adc':2200},{'mm':4,'adc':3050}],
            [{'mm':0,'adc':2400},{'mm':1,'adc':2600},{'mm':2,'adc':2700}]):
    try: build(bad,4)
    except ValueError: pass
    else: raise AssertionError
print('PASS HIDAPI host request/response, scan-rate calculation, invalid response, 1024-point travel curve (fixture data), endpoint/interior/invalid-input tests')
