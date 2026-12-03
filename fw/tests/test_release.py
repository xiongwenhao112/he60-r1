"""Exercise the HE60 v2 v1.8.1 ARM release ELF; peripheral inputs are synthetic."""
import argparse
import hashlib
import struct
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

FLASH = 0x08000000
RAM = 0x20000000
RAM_SIZE = 0x18000
RETURN = FLASH + 0x3F000
KEYS = 69
REST, BOTTOM = 2400, 3050
# Packed v1.8.1 eeconfig_t, eeconfig_profile_t and key_state_t (profile zero).
OPTIONS = 148
FIRST_ACTUATION = 152 + 4 * KEYS
STATE_SIZE = 10
PRESSED = 9


class Firmware:
    def __init__(self, path):
        self.cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        self.cpu.mem_map(FLASH, 0x40000)
        self.cpu.mem_map(RAM, RAM_SIZE)
        with path.open('rb') as f:
            elf = ELFFile(f)
            self.symbols = {
                s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()
            }
            for seg in elf.iter_segments():
                if seg['p_type'] == 'PT_LOAD' and seg['p_filesz']:
                    self.cpu.mem_write(seg['p_vaddr'], seg.data())
        self.cpu.reg_write(UC_ARM_REG_SP, RAM + RAM_SIZE - 8)
        self.config = self.symbols['wl_cache']
        self.ticks = 0
        self.reports = []
        self.accept_reports = True
        for symbol, callback in [('wear_leveling_write', self.write_cache),
                                 ('timer_read', self.tick),
                                 ('tud_hid_n_ready', self.ready),
                                 ('tud_hid_n_report', self.capture)]:
            addr = self.symbols[symbol] & ~1
            self.cpu.hook_add(UC_HOOK_CODE, callback, begin=addr, end=addr)
        self.call('eeconfig_init')
        assert self.read_u32(self.symbols['eeconfig']) == self.config
        assert self.cpu.mem_read(self.config + 6, 4) == struct.pack('<HH', REST, BOTTOM - REST)
        assert self.cpu.mem_read(self.config + FIRST_ACTUATION, 4) == bytes([128, 0, 0, 0])
        self.inputs([REST] * KEYS)
        self.call('matrix_init')
        self.call('layout_init')
        self.baseline = bytes(self.cpu.mem_read(RAM, RAM_SIZE))

    def read_u32(self, addr):
        return int.from_bytes(self.cpu.mem_read(addr, 4), 'little')

    def write_cache(self, cpu, address, size, user):
        off, ptr, length = (cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        assert off + length <= 8192
        cpu.mem_write(self.config + off, bytes(cpu.mem_read(ptr, length)))
        cpu.reg_write(UC_ARM_REG_R0, 1)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def tick(self, cpu, address, size, user):
        # Synthetic SysTick progression, not a latency measurement.
        self.ticks += 10
        cpu.mem_write(self.symbols['counter'], struct.pack('<I', self.ticks))

    def ready(self, cpu, address, size, user):
        cpu.reg_write(UC_ARM_REG_R0, 1)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def capture(self, cpu, address, size, user):
        iface, report_id, ptr, length = (cpu.reg_read(r) for r in (
            UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        self.reports.append((iface, report_id, bytes(cpu.mem_read(ptr, length))))
        cpu.reg_write(UC_ARM_REG_R0, int(self.accept_reports))
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def call(self, name):
        self.cpu.reg_write(UC_ARM_REG_LR, RETURN | 1)
        self.cpu.reg_write(UC_ARM_REG_R0, 0)
        self.cpu.emu_start(self.symbols[name] | 1, RETURN, count=2_000_000)
        assert self.cpu.reg_read(UC_ARM_REG_PC) == RETURN, name
        return self.cpu.reg_read(UC_ARM_REG_R0)

    def reset(self):
        self.cpu.mem_write(RAM, self.baseline)
        self.reports.clear()
        self.accept_reports = True

    def inputs(self, codes):
        self.cpu.mem_write(self.symbols['adc_values'], struct.pack('<69H', *codes))

    def set_input(self, key, code):
        self.cpu.mem_write(self.symbols['adc_values'] + 2 * key, struct.pack('<H', code))

    def actuation(self, key, threshold, down=0, up=0, continuous=0):
        self.cpu.mem_write(self.config + FIRST_ACTUATION + 4 * key,
                           bytes([threshold, down, up, continuous]))

    def scan(self, count=1):
        for _ in range(count):
            self.call('matrix_scan')

    def states(self):
        matrix = self.cpu.mem_read(self.symbols['key_matrix'], STATE_SIZE * KEYS)
        return set(i for i, p in enumerate(matrix[PRESSED::STATE_SIZE]) if p)

    def frames_to_press(self, scans_per_frame):
        self.reset()
        for frame in range(1, 201):
            self.set_input(0, BOTTOM)
            for _ in range(scans_per_frame):
                self.scan()
                if self.states() == {0}:
                    return frame
        raise AssertionError('step never triggered')

    def endpoints(self):
        ptr = self.call('tud_descriptor_configuration_cb')
        total = int.from_bytes(self.cpu.mem_read(ptr + 2, 2), 'little')
        raw = self.cpu.mem_read(ptr, total)
        pos, endpoints, interface, interfaces = 0, {}, None, []
        while pos < total:
            size, kind = raw[pos:pos + 2]
            assert size >= 2 and pos + size <= total
            if kind == 4:
                interface = raw[pos + 2]
                interfaces.append(interface)
            if kind == 5:
                endpoints[interface, raw[pos + 2]] = raw[pos + 6]
            pos += size
        assert len(interfaces) == raw[4]
        return endpoints, len(interfaces)


def verify(path, expect_clean_boot):
    print('ELF', hashlib.sha256(path.read_bytes()).hexdigest())
    fw = Firmware(path)
    assert not fw.states()
    endpoints, interfaces = fw.endpoints()
    assert interfaces == 3
    keyboard = next(pair for pair in endpoints if pair[0] == 0 and pair[1] & 0x80)
    assert endpoints[keyboard] == 1
    fw.cpu.mem_write(fw.config + OPTIONS, b'\x00\x00')
    assert fw.endpoints()[0][keyboard] == 4
    fw.cpu.mem_write(fw.config + OPTIONS, b'\x05\x00')
    assert fw.endpoints()[1] == 4
    print('PASS generated keyboard IN endpoint', hex(keyboard[1]),
          'bInterval 1 default / 4 with high polling disabled; XInput adds interface 4 of 4')

    for key in range(KEYS):
        fw.reset()
        fw.set_input(key, BOTTOM)
        fw.scan(24)
        assert fw.states() == {key}, key
        fw.set_input(key, REST)
        fw.scan(64)
        assert not fw.states(), key
    print('PASS 69/69 isolated press and release; other 68 keys remained released at each checkpoint')

    fw.reset()
    for _ in range(100):
        fw.inputs([BOTTOM] * KEYS)
        fw.scan(32)
        assert len(fw.states()) == KEYS
        fw.inputs([REST] * KEYS)
        fw.scan(64)
        assert not fw.states()
    print('PASS 100 simultaneous full-matrix press/release cycles; internal matrix only')

    for continuous in (0, 1):
        fw.reset()
        fw.actuation(0, 100, 12, 12, continuous)
        for code, expected in [(BOTTOM, True), (2820, False), (2990, True), (REST, False)]:
            fw.set_input(0, code)
            fw.scan(120)
            assert fw.states() == ({0} if expected else set())
    print('PASS RT and continuous RT partial release, re-press, full release')

    fw.reset()
    fw.actuation(0, 200)
    fw.actuation(1, 50)
    fw.set_input(0, 2640)
    fw.set_input(1, 2640)
    fw.scan(120)
    assert fw.states() == {1}
    print('PASS independent thresholds 200 and 50 at identical ADC 2640')

    fw.reset()
    fw.set_input(0, BOTTOM)
    for presses in range(1, 201):
        fw.scan()
        if fw.states():
            break
    else:
        raise AssertionError('step never pressed')
    fw.scan(150)
    fw.set_input(0, REST)
    for releases in range(1, 201):
        fw.scan()
        if not fw.states():
            break
    else:
        raise AssertionError('step never released')
    print('STEP default fixed threshold 128/255; ideal ADC 2400->3050 then settled ->2400;',
          'press at scan', presses, 'release at scan', releases)
    checks = [(n, fw.frames_to_press(n)) for n in (1, 2, 4, 8)]
    assert all(frames == (presses + per_frame - 1) // per_frame for per_frame, frames in checks)
    print('STEP (matrix scans per synthetic ADC frame, frame of first press):', checks)

    fw.reset()
    for key in range(17, 25):
        fw.set_input(key, BOTTOM)
    fw.scan(24)
    fw.call('layout_task')
    assert len(fw.reports) == 1
    iface, rid, report = fw.reports[0]
    assert (iface, rid, len(report)) == (0, 0, 28)
    hid_usages = {4 + ord(k) - ord('A') for k in 'QWERTYUI'}
    observed = {usage for usage in range(160) if report[8 + usage // 8] & (1 << (usage % 8))}
    assert observed == hid_usages and set(report[2:8]) <= observed and len(set(report[2:8])) == 6
    for _ in range(20):
        fw.scan()
        fw.call('layout_task')
    assert len(fw.reports) == 1
    fw.inputs([REST] * KEYS)
    fw.scan(64)
    fw.call('layout_task')
    assert len(fw.reports) == 2
    release = fw.reports[-1][2]
    assert not any(release[:2]) and not any(release[8:])
    print('PASS ADC->matrix->stock layout->HID submission: QWERTYUI bitmap, hold deduplication, NKRO bitmap empty after release')
    if expect_clean_boot:
        assert release[2:8] == bytes(6)
        print('PASS boot-compatible 6-key slots zero after all eight released')
    else:
        assert release[2:8] == bytes([0x0C] * 6)
        print('REPRODUCED: all eight released; six boot slots still contain', release[2:8].hex(' '))

    fw.reset()
    fw.set_input(17, BOTTOM)
    fw.scan(24)
    fw.call('layout_task')
    fw.set_input(17, REST)
    fw.scan(64)
    fw.call('layout_task')
    assert len(fw.reports) == 2 and not any(fw.reports[-1][2][8:])
    boot_q = fw.reports[-1][2][2:8]
    assert boot_q == (bytes(6) if expect_clean_boot else bytes([0x14, 0, 0, 0, 0, 0]))
    print('SINGLE Q release, six boot slots:', boot_q.hex(' '))

    fw.reset()
    fw.accept_reports = False
    fw.set_input(17, BOTTOM)
    fw.scan(24)
    fw.call('layout_task')
    assert len(fw.reports) == 1
    fw.accept_reports = True
    for _ in range(100):
        fw.scan()
        fw.call('layout_task')
    fw.call('hid_send_reports')
    assert len(fw.reports) == 1
    print('REPRODUCED: TinyUSB refused one keyboard submission; still-held Q was never resubmitted across 100 matrix/layout cycles and an explicit send')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('elf', type=Path)
    parser.add_argument('--expect-clean-boot', action='store_true',
                        help='test the optional single-line 6KRO fix')
    args = parser.parse_args()
    verify(args.elf, args.expect_clean_boot)
