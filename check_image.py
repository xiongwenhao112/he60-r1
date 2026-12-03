from pathlib import Path
import hashlib,struct,zlib,json,sys
from elftools.elf.elffile import ELFFile
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_CODE,UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_SP,UC_ARM_REG_LR
w=Path(__file__).resolve().parent
# Use the distributed flash image at its physical address, with ELF symbols only as labels.
p=w/'fw/firmware/HE60-v2.1-R1.bin';buf=p.read_bytes();elf_path=w/'fw/tests/custom.elf'
with elf_path.open('rb') as f:
 elf=ELFFile(f);s={x.name:x['st_value'] for x in elf.get_section_by_name('.symtab').iter_symbols()}
 segments=sorted([(x['p_paddr'],x.data()) for x in elf.iter_segments() if x['p_type']=='PT_LOAD' and x['p_filesz']])
 payload=bytearray()
 for address,data in segments:
  assert address==0x08000000+len(payload)
  payload.extend(data)
payload=bytes(payload)
assert buf[:-16]==payload and buf[-8:-4]==b'UFD\x10' and struct.unpack('<I',buf[-4:])[0]==(0xffffffff^zlib.crc32(buf[:-4]))
sp,reset=struct.unpack_from('<II',payload); assert sp==0x20017ff8 and sp%8==0
assert reset==s['Reset_Handler']|1 and s['_board_bootloader_flag']==0x20017ffc
assert s['_ebss']<sp-1024 and len(payload)<=s['WL_BASE_ADDRESS']
def cap(cpu,*_):cpu.emu_stop()
for size in (96*1024,102*1024):
 cpu=Uc(UC_ARCH_ARM,UC_MODE_MCLASS|UC_MODE_THUMB);cpu.mem_map(0x08000000,0x40000);cpu.mem_map(0x20000000,(size+4095)//4096*4096)
 cpu.mem_write(0x08000000,payload);cpu.mem_write(0x20000000,bytes([0xA5])*size);cpu.reg_write(UC_ARM_REG_SP,sp)
 addr=s['SystemInit']&~1
 cpu.hook_add(UC_HOOK_CODE,lambda u,*_:u.reg_write(UC_ARM_REG_PC,u.reg_read(UC_ARM_REG_LR)),begin=addr,end=addr)
 main=s['main']&~1;cpu.hook_add(UC_HOOK_CODE,cap,begin=main,end=main)
 cpu.emu_start(reset,0,count=500000)
 assert cpu.reg_read(UC_ARM_REG_PC)==main
 assert cpu.mem_read(s['_sdata'],s['_edata']-s['_sdata'])==cpu.mem_read(s['_sidata'],s['_edata']-s['_sdata'])
 assert not any(cpu.mem_read(s['_sbss'],s['_ebss']-s['_sbss']))
 assert cpu.mem_read(s['_board_bootloader_flag'],4)==b'\xa5'*4
 print('PASS actual reset vector -> main, data copied, BSS cleared, stack aligned and boot flag preserved, SRAM model KiB',size//1024)
# Exercise the application's soft-DFU handoff against a modeled ROM vector.
cpu.mem_map(0xe000e000,0x2000);cpu.mem_map(0x1fffa000,0x1000)
requests=[]
def reset_request(cpu,access,address,size,value,user):
 if value & 4:
  requests.append(value);cpu.emu_stop()
cpu.hook_add(UC_HOOK_MEM_WRITE,reset_request,begin=0xe000ed0c,end=0xe000ed0f)
cpu.emu_start(s['board_enter_bootloader']|1,0,count=8000)
assert requests and cpu.mem_read(s['_board_bootloader_flag'],4)==struct.pack('<I',0xdeadbeef)
rom_entry=0x1fffa600
cpu.mem_write(0x1fffa400,struct.pack('<II',0x20010000,rom_entry|1))
cpu.hook_add(UC_HOOK_CODE,cap,begin=rom_entry,end=rom_entry)
cpu.reg_write(UC_ARM_REG_SP,sp)
cpu.emu_start(s['board_init']|1,0,count=8000)
assert cpu.reg_read(UC_ARM_REG_PC)==rom_entry and cpu.mem_read(s['_board_bootloader_flag'],4)==bytes(4)
print('PASS application DFU reset request and one-shot handoff to a modeled AT32 system-ROM entry; ROM USB stack not executed')
result={'bin':hashlib.sha256(buf).hexdigest(),'file_size':len(buf),'payload_size':len(payload),'elf':hashlib.sha256(elf_path.read_bytes()).hexdigest(),'stack':hex(sp),'flag':hex(s['_board_bootloader_flag'])}
print(result);(w/'build-id.json').write_text(json.dumps(result))
