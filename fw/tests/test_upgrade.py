"""ARM machine-code tests for the HE60 v2 main board with simulated peripherals."""
import hashlib
import json
import random
import struct
import sys
from pathlib import Path

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
from test_release import Firmware, FLASH, RAM, RAM_SIZE, RETURN, REST, BOTTOM, KEYS, OPTIONS, FIRST_ACTUATION

ROOT = Path(__file__).parent
MUX = json.loads((ROOT/'keyboard.json').read_text())['analog']['mux']['matrix']
REGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
SCRATCH = RAM + 0xE000


class Board(Firmware):
    def __init__(self, elf):
        self.codes = [REST]*KEYS
        self.setup = False
        self.protocol = 1
        self.speed = 2  # TUSB_SPEED_HIGH
        self.endpoint_ready = True
        self.clock_step = 10
        self.claimable = True
        self.x_success = True
        self.xfers = []
        self.periods = []
        self.gpio = []
        self.cycles = 0
        self.sof_mask = []
        super().__init__(elf)
        self.call('command_init')
        self.call('deferred_action_init')
        self.call('tud_mount_cb')
        self.drain()
        self.reports.clear()
        self.baseline = bytes(self.cpu.mem_read(RAM,RAM_SIZE))

    def hook(self, name, cb):
        a=self.symbols[name]&~1
        self.cpu.hook_add(UC_HOOK_CODE,cb,begin=a,end=a)

    def stub(self, name, result):
        def intercept(cpu, address, size, user):
            val=result(*(cpu.reg_read(r) for r in REGS)) if callable(result) else result
            cpu.reg_write(UC_ARM_REG_R0,int(val or 0))
            cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))
        self.hook(name,intercept)

    def call(self, name, *args):
        if not self.setup:
            self.setup=True
            self.cpu.mem_map(0x40000000,0x100000)
            self.stub('dma_interrupt_flag_get',1)
            self.stub('tud_speed_get',lambda *_:self.speed)
            self.stub('tud_hid_n_get_protocol',lambda *_:self.protocol)
            self.stub('tud_mounted',1)
            self.stub('board_cycle_count',lambda *_:self.cycles)
            self.stub('dcd_sof_enable',lambda port,enable,*_:self.sof_mask.append(enable))
            self.stub('tud_suspended',0)
            self.stub('usbd_edpt_claim',lambda *_:self.claimable)
            def transfer(port, ep, ptr, size):
                self.xfers.append((ptr,bytes(self.cpu.mem_read(ptr,size))))
                if self.x_success: self.claimable=False
                return self.x_success
            self.stub('usbd_edpt_xfer',transfer)
            self.hook('tmr_period_value_set',lambda cpu,*_:self.periods.append(cpu.reg_read(UC_ARM_REG_R1)))
            self.hook('gpio_bits_write',lambda cpu,*_:self.gpio.append((cpu.reg_read(UC_ARM_REG_R1),cpu.reg_read(UC_ARM_REG_R2))))
        for reg,val in zip(REGS,(*args,0,0,0,0)): self.cpu.reg_write(reg,val)
        self.cpu.reg_write(UC_ARM_REG_LR,RETURN|1)
        self.cpu.emu_start(self.symbols[name]|1,RETURN,count=2_000_000)
        assert self.cpu.reg_read(UC_ARM_REG_PC)==RETURN,name
        return self.cpu.reg_read(UC_ARM_REG_R0)

    def tick(self,cpu,address,size,user):
        self.ticks+=self.clock_step
        cpu.mem_write(self.symbols['counter'],struct.pack('<I',self.ticks & 0xffffffff))

    def ready(self,cpu,address,size,user):
        instance=cpu.reg_read(UC_ARM_REG_R0)
        cpu.reg_write(UC_ARM_REG_R0, int(self.endpoint_ready or instance != 0))
        cpu.reg_write(UC_ARM_REG_PC,cpu.reg_read(UC_ARM_REG_LR))

    def reset(self):
        super().reset()
        self.protocol=1; self.speed=2; self.endpoint_ready=True
        self.codes=[REST]*KEYS; self.xfers.clear(); self.periods.clear(); self.gpio.clear()
        self.clock_step=1; self.ticks=1000; self.claimable=True; self.x_success=True

    def publish(self):
        n=self.read_u32(self.symbols['produced_frames'])
        self.cpu.mem_write(self.symbols['adc_frames']+(n%2)*KEYS*2,struct.pack('<69H',*self.codes))
        self.cpu.mem_write(self.symbols['produced_frames'],struct.pack('<I',(n+1)&0xffffffff))

    def inputs(self, codes):
        self.codes=list(codes)
        self.publish()

    def set_input(self, key, code):
        self.codes[key]=code

    def scan(self,count=1):
        for _ in range(count):
            self.publish()
            self.call('matrix_scan')

    def group(self,address,codes):
        sample=[codes[row[address]-1] if row[address] else 0 for row in MUX]
        self.cpu.mem_write(self.symbols['adc_buffer'],struct.pack('<9H',*sample))
        self.call('DMA1_Channel1_IRQHandler')

    def drain(self):
        for _ in range(32):
            self.call('hid_task')
            if not self.cpu.mem_read(self.symbols['keyboard_in_flight'],1)[0]:
                return
            self.call('tud_hid_report_complete_cb',0,SCRATCH,8 if self.protocol==0 else 28)
        raise AssertionError('queue did not drain')

    def command(self, cmd, *payload):
        self.cpu.mem_write(SCRATCH,bytes([cmd,*payload]).ljust(64,b'\0'))
        assert self.call('command_enqueue',SCRATCH,64)==1
        self.call('command_task')
        iface,rid,data=self.reports[-1]
        assert iface==2 and len(data)==64
        return data

    def stats(self):
        raw=self.command(112)
        assert raw[:6]==b'\x70H60F\x01'
        return struct.unpack_from('<BB5I',raw,6)

    def logic(self, n=1):
        for _ in range(n):
            self.call('layout_task')
            self.drain()

    def advanced(self,kind,*data):
        addr=self.config + FIRST_ACTUATION + 4*KEYS
        self.cpu.mem_write(addr,bytes([0,17,kind,*data]).ljust(12,b'\0'))
        self.call('layout_load_advanced_keys')

    def travel(self,key,code):
        self.set_input(key,code);self.scan(40);self.logic()

    def bitmap(self):
        data=self.cpu.mem_read(self.symbols['kb_report'],28)
        return {i for i in range(160) if data[8+i//8] & 1<<(i%8)}


def test_frames(b):
    b.reset()
    start=b.stats()
    codes=[2400+i*8 for i in range(69)]
    for a in range(7):
        b.group(a,codes);b.call('matrix_scan')
        assert b.read_u32(b.symbols['produced_frames'])==start[3]
    b.group(7,codes); b.call('matrix_scan')
    assert struct.unpack('<69H',b.cpu.mem_read(b.symbols['adc_values'],138))==tuple(codes)
    addresses=[sum(v<<i for i,(_,v) in enumerate(b.gpio[j:j+3])) for j in range(0,24,3)]
    assert addresses==[1,2,3,4,5,6,7,0]
    assert all([p for p,v in b.gpio[j:j+3]]==[2,4,8] for j in range(0,24,3))
    original=bytes(b.cpu.mem_read(b.symbols['key_matrix'],690))
    for _ in range(100): b.call('matrix_scan')
    assert original==b.cpu.mem_read(b.symbols['key_matrix'],690)
    for _ in range(4): b.publish()
    b.call('matrix_scan')
    end=b.stats()
    assert (end[3]-start[3],end[4]-start[4],end[5]-start[5])==(5,2,3)
    for delay,target in [(6,1295),(20,4319)]:
        assert b.command(113,delay)[0]==113
        for a in range(7): b.group(a,codes)
        assert b.stats()[1]!=delay
        b.group(7,codes)
        assert b.periods[-1]==target and b.stats()[1]==delay
    for invalid in (0,1,5,19,21,255): assert b.command(113,invalid)[0]==255
    # Across a counter wrap a consumed frame is still new and skipped count stays exact.
    for symbol in ('last_frame','produced_frames'): b.cpu.mem_write(b.symbols[symbol],bytes([255])*4)
    before=b.stats(); b.publish(); b.call('matrix_scan'); after=b.stats()
    assert after[3]==0 and after[4]==before[4]+1 and after[5]==before[5]
    print('PASS DMA ISR 8 groups, 69-channel routing, coherent publication, stale reads, skipped frames, rollover, 6/20 us timer register and invalid values')


def test_collision(b):
    b.reset()
    b.codes=[2800]*KEYS;b.publish()
    index=(b.read_u32(b.symbols['produced_frames'])-1)%2
    addr=b.symbols['adc_frames'] + index*138 + 64
    def interrupt(cpu, access, address, size, value, user):
        b.codes=[2900]*KEYS;b.publish()
        b.codes=[2950]*KEYS;b.publish()
    token=b.cpu.hook_add(UC_HOOK_MEM_READ,interrupt,begin=addr,end=addr)
    b.cpu.ctl_flush_tb()
    before=b.read_u32(b.symbols['consumed_frames'])
    b.call('matrix_scan');b.cpu.hook_del(token)
    assert b.read_u32(b.symbols['consumed_frames'])==before
    b.call('matrix_scan')
    assert struct.unpack('<69H',b.cpu.mem_read(b.symbols['adc_values'],138))==tuple([2950]*69)
    print('PASS two producer frames interrupt a foreground copy; torn snapshot discarded, latest complete snapshot accepted')


def test_sync(b):
    b.reset(); b.clock_step=0
    def stats():return struct.unpack_from('<BBIII',b.command(112),28)
    def sof(us):
        b.cycles=(b.cycles + us*216) & 0xffffffff
        b.call('analog_usb_sof',1,0)
    def sweep():
        for a in range(8): b.group(a,b.codes)
    def waiting():return b.cpu.mem_read(b.symbols['waiting_for_sof'],1)[0]
    assert b.command(115,1)[0]==255
    b.command(113,6);sweep()
    b.speed=0;assert b.command(115,1)[0]==255
    b.speed=2;b.cycles=0xfffff000
    assert b.command(115,1)[0]==115 and b.sof_mask[-1]==1
    for _ in range(6):sof(1000)
    assert stats()[:2]==(1,0)
    for _ in range(3):sof(125)
    assert stats()[:2]==(1,1)
    sweep();assert waiting()
    before=stats()
    for _ in range(1000):
        sof(125);assert not waiting();sweep();assert waiting()
    after=stats()
    assert after[3]-before[3]==1000 and after[4]==before[4]
    sof(125);sof(125)
    assert stats()[4]==after[4]+1
    sweep();assert waiting()
    sof(250);assert not waiting() and not stats()[1]
    for _ in range(3):sof(125)
    sweep();assert waiting()
    b.ticks+=6;b.call('analog_task')
    assert not waiting() and stats()[:2]==(0,0) and b.sof_mask[-1]==0
    b.command(115,1);b.command(113,20);assert stats()[:2]==(0,0)
    assert b.command(115,9)[0]==255
    # Selecting 8 kHz after enumeration at 2 kHz must require a reconnect.
    b.command(114,2);b.call('tud_mount_cb');b.command(114,8)
    b.command(113,6);sweep();assert b.command(115,1)[0]==255
    b.call('tud_mount_cb');assert b.command(115,1)[0]==115
    b.call('tud_umount_cb');assert stats()[:2]==(0,0)
    print('PASS simulated USB microframes: 1 ms cadence rejected, qualified 125 us cadence, 1000 sequential sweeps, unfinished sweep counted, bad cadence unlock, missing-SOF fallback, wraparound, USB reset/rate prerequisites')


def test_rate(b):
    b.reset()
    for rate,interval in [(1,4),(2,3),(4,2),(8,1)]:
        assert b.command(114,rate)[0]==114 and b.stats()[0]==rate
        b.speed=2; assert all(x==interval for x in b.endpoints()[0].values())
        b.speed=0; assert all(x==1 for x in b.endpoints()[0].values())
        # Walk the other-speed descriptor as a full-speed host.
        p=b.call('tud_descriptor_other_speed_configuration_cb',0)
        d=b.cpu.mem_read(p, int.from_bytes(b.cpu.mem_read(p+2,2),'little'))
        assert d[1]==7
        idx=0
        while idx<len(d):
            if d[idx+1]==5: assert d[idx+6]==interval
            idx+=d[idx]
    assert b.command(114,3)[0]==255 and b.stats()[0]==8
    b.command(114,4)
    assert b.command(10,5,0)[0]==10 and b.stats()[0]==4 and b.endpoints()[1]==4
    assert b.command(10,1,0)[0]==10 and b.stats()[0]==1
    assert b.command(10,5,0)[0]==10 and b.stats()[0]==8
    b.command(114,2); b.call('eeconfig_init'); assert b.stats()[0]==2
    print('PASS HS 1/2/4/8 kHz descriptors, FS fallback and opposite-speed descriptors, cached configuration reload and legacy options incl. XInput')


def test_matrix(b):
    for k in range(KEYS):
        b.reset(); b.set_input(k,BOTTOM);b.scan(16);assert b.states()=={k}
        b.set_input(k,REST);b.scan(32);assert not b.states()
    b.reset()
    for _ in range(100):
        b.codes=[BOTTOM]*KEYS;b.scan(16);assert len(b.states())==69
        b.codes=[REST]*KEYS;b.scan(32);assert not b.states()
    for mode in (0,1):
        b.reset();b.actuation(0,100,12,12,mode)
        for code,pressed in [(3050,True),(2820,False),(2990,True),(2400,False)]:
            b.set_input(0,code);b.scan(64);assert (0 in b.states())==pressed
    b.reset();b.actuation(0,200);b.actuation(1,50);b.codes[:2]=[2640]*2;b.scan(32);assert b.states()=={1}
    for repeats in (1,2,4,8):
        b.reset();b.codes[0]=BOTTOM;n=0
        while not b.states():
            n+=1;b.publish()
            for _ in range(repeats):b.call('matrix_scan')
            assert n<20
        if repeats==1: press=n
        assert n==press
    b.scan(120);b.codes[0]=REST;release=0
    while b.states():
        b.scan();release+=1;assert release<60
    rng=random.Random(3180);b.reset()
    for _ in range(1000):
        b.codes=[REST+rng.randint(-8,8) for _ in range(KEYS)]
        b.scan();assert not b.states()
    print('PASS 69 isolated, 100 full-matrix cycles, per-key thresholds, RT and continuous RT; stepped press/release',press,release,'fresh frames; invariant at 1/2/4/8 calls per frame; 1000 synthetic idle frames ±8 ADC codes')


def test_usb(b):
    b.reset();b.endpoint_ready=False
    for key in range(17,25):b.codes[key]=BOTTOM
    b.scan(24);b.call('layout_task');b.codes=[REST]*KEYS;b.scan(32);b.call('layout_task')
    assert not b.reports
    b.endpoint_ready=True;b.accept_reports=False;b.call('hid_task')
    b.accept_reports=True;b.call('hid_task')
    assert b.reports[0]==b.reports[1]
    b.call('tud_hid_report_failed_cb',0,1,SCRATCH,0);b.call('hid_task')
    assert b.reports[1]==b.reports[2]
    b.drain(); assert not any(b.reports[-1][2])
    d=b.reports[0][2]; bits={i for i in range(160) if d[8+i//8] & 1<<(i%8)}
    assert bits=={ord(k)-65+4 for k in 'QWERTYUI'}
    b.reset();b.protocol=0;b.call('tud_hid_set_protocol_cb',0,0);b.drain()
    for key in range(17,25):b.codes[key]=BOTTOM
    b.scan(24);b.logic();assert len(b.reports[-1][2])==8
    for k in (24,23):
        b.travel(k,REST)
        assert len(set(b.reports[-1][2][2:])-{0})==6
    b.codes=[REST]*KEYS;b.scan(32);b.logic();assert b.reports[-1][2]==bytes(8)
    b.reset();b.endpoint_ready=False
    for i in range(40):
        b.codes[17]=BOTTOM if i%2==0 else REST;b.scan(16);b.call('layout_task')
    assert b.stats()[-1]==24
    b.endpoint_ready=True;b.drain();assert not any(b.reports[-1][2])
    b.reset();b.endpoint_ready=False;b.codes[17]=BOTTOM;b.scan(16);b.call('layout_task')
    b.call('tud_umount_cb');b.codes[17]=REST;b.scan(32);b.call('layout_task')
    b.endpoint_ready=True;b.call('tud_mount_cb');b.drain();assert len(b.reports)==1 and not any(b.reports[0][2])
    print('PASS 8-key NKRO, BIOS 8-byte packets and released slots, hidden key recovery, busy endpoint keeps complete tap, immediate error and completion error retries, overflow final release, reconnect resync')


def test_advanced(b):
    Q,W=20,26
    for mode,want in [(0,{W}),(1,{Q}),(2,{W}),(3,set()),(4,{W})]:
        b.reset();b.advanced(1,18,mode,0)
        b.travel(17,3050); b.travel(18,3050);b.logic(3)
        assert b.bitmap()==want,(mode,b.bitmap())
        b.travel(18,REST);assert b.bitmap()=={Q};b.travel(17,REST);assert not b.bitmap()
    b.reset();b.advanced(1,18,4,0);b.travel(18,3050);b.travel(17,3050);b.logic(3)
    assert b.bitmap()=={Q}
    b.travel(17,2750);assert b.bitmap()=={W}
    b.reset();b.advanced(2,2,3,0,0,0x81,0x24,0,0,220)
    b.travel(17,2690);b.logic(40);assert b.bitmap()=={4}
    b.travel(17,3050);b.logic(40);assert b.bitmap()=={4,5}
    b.travel(17,2690);b.logic(40);assert b.bitmap()=={4}
    b.travel(17,REST);b.logic(40);assert not b.bitmap()
    b.reset();b.advanced(3,2,3,100,0,0);b.clock_step=0
    b.travel(17,3050);b.ticks+=20;b.travel(17,REST);b.logic(40)
    assert any(len(p)==28 and p[8]&16 for _,_,p in b.reports) and not b.bitmap()
    b.travel(17,3050);b.ticks+=150;b.logic(40);assert b.bitmap()=={5}
    b.travel(17,REST);assert not b.bitmap()
    b.reset();b.advanced(4,2,100,0);b.clock_step=0
    for expected in ({4},set()):
        b.travel(17,3050);b.ticks+=10;b.travel(17,REST);b.logic(40);assert b.bitmap()==expected
    print('PASS SOCD last/primary/secondary/neutral, depth priority and ties in both orders, four DKS phases, tap-hold tap and hold, toggle on/off')


def test_profiles(b):
    b.reset()
    for profile in range(4):
        b.call('layout_register',0,0xc8+profile)
        assert b.command(8)[1]==profile
        for layer in range(4):
            code=2+profile*4+layer
            assert b.command(129,profile,layer,17,1,code)[0]==129
            assert b.command(128,profile,layer,17)[1]==code
            if layer: b.call('layout_register',0,0xc0+layer)
            b.travel(17,BOTTOM);assert b.bitmap()=={code+2}
            b.travel(17,REST);assert not b.bitmap()
            if layer: b.call('layout_unregister',0,0xc0+layer)
    assert b.command(129,4,0,17,1,2)[0]==255
    assert b.command(129,0,4,17,1,2)[0]==255
    assert b.command(129,0,0,68,2,2,2)[0]==255
    print('PASS remap, save/read configuration and use all 16 profile/layer combinations, invalid profile/layer/range rejection')


def test_xinput(b):
    b.reset();b.cpu.mem_write(b.symbols['endpoint_in'],bytes([0x84]))
    # Through production Raw HID commands enable XInput; map Q to left trigger.
    b.command(10,5,0)
    assert b.command(137,0,17,1,24)[0]==137
    def trigger(code):
        b.codes[17]=code;b.scan(32);b.call('layout_task');b.call('xinput_task')
    trigger(2690);ptr,mid=b.xfers[-1]
    assert len(mid)==20 and 0<mid[4]<255
    trigger(3050);assert bytes(b.cpu.mem_read(ptr,20))==mid
    b.claimable=True;b.call('xinput_driver_xfer_cb',0,0x84,0,20)
    trigger(3050);hi=b.xfers[-1][1];assert hi[4]>mid[4]
    b.claimable=True;b.call('xinput_driver_xfer_cb',0,0x84,1,0)
    trigger(3050);assert b.xfers[-1][1]==hi
    b.claimable=True;b.call('xinput_driver_xfer_cb',0,0x84,0,20)
    b.x_success=False;trigger(REST);failed=b.xfers[-1][1]
    b.x_success=True;trigger(REST);assert b.xfers[-1][1]==failed and failed[4]==0
    print('PASS XInput via mapping command, partial/full/released trigger values',mid[4],hi[4],failed[4],'; buffer stable while busy and failures retried')


if __name__=='__main__':
    p=Path(sys.argv[1]); print('ELF SHA256',hashlib.sha256(p.read_bytes()).hexdigest())
    board=Board(p)
    for test in (test_frames,test_collision,test_sync,test_rate,test_matrix,test_usb,test_advanced,test_profiles,test_xinput):
        test(board)
