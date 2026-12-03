"""Compare one fresh synthetic ADC frame per evaluation at a fixed threshold."""
import random
import sys
from pathlib import Path
from test_release import Firmware, REST
from test_upgrade import Board

def measure(b):
    lut=bytes(b.cpu.mem_read(b.symbols['distance_lut'],1024))
    adc=REST+(next(i for i,v in enumerate(lut) if v>=128)*650+1022)//1023
    result=[]
    for offset in range(-12,15,2):
        b.reset();rng=random.Random(317); prev=False; edges=0
        for i in range(2200):
            b.set_input(0,adc+offset+rng.randint(-8,8));b.scan()
            pressed=0 in b.states()
            if i>=200 and pressed!=prev:edges+=1
            prev=pressed
        result.append((adc+offset,edges))
    return result

if __name__=='__main__':
    for cls,file in zip((Firmware,Board),sys.argv[1:]):
        print(cls.__name__,measure(cls(Path(file))),flush=True)
