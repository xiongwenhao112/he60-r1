"""Read HE60 scan counters, select a polling rate, or run the optional timing experiment."""
import argparse
import struct
import time
from collections import namedtuple

VID, PID, PAGE, USAGE = 0xAB50, 0xAB60, 0xFFAB, 0xAB
Status = namedtuple('Status', 'preferred_khz settle_us uptime produced consumed skipped overflows requested locked sof started busy')


def exchange(dev, cmd, value=0):
    request = bytes([0, cmd, value]).ljust(65, b'\0')  # HIDAPI report ID prefix
    if dev.write(request) != len(request):
        raise RuntimeError('incomplete write')
    response = bytes(dev.read(64, 1500))
    if len(response) != 64 or response[0] != cmd:
        raise RuntimeError('No valid response. Check firmware, active USB speed and mode prerequisites.')
    return response


def status(dev):
    data = exchange(dev, 112)
    if data[1:6] != b'H60F\x01':
        raise RuntimeError('unrecognized firmware protocol')
    return Status(*struct.unpack_from('<BB5IBB3I', data, 6))


def delta(b, a):
    return (b-a) & 0xffffffff


def rates(start, end):
    dt = delta(end.uptime, start.uptime)
    if not 0 < dt < 120000:
        raise RuntimeError('device timer did not advance normally; repeat after reconnect')
    names = ('produced','consumed','skipped','overflows','sof','started','busy')
    return {n: round(1000 * delta(getattr(end,n),getattr(start,n)) / dt, 1) for n in names}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--rate', type=int, choices=(1,2,4,8), help='save HS kHz preference; reconnect after changing')
    p.add_argument('--mode', choices=('normal','fast','sync'), help='volatile, restored to normal on power cycle')
    p.add_argument('--seconds', type=int, choices=range(1,61), metavar='1..60', default=3)
    p.add_argument('--key', type=int, choices=range(1,70), metavar='1..69', help='read the filtered ADC for one sensor')
    args = p.parse_args()
    import hid
    devices = [item for item in hid.enumerate(VID, PID)
               if item.get('usage_page') == PAGE and item.get('usage') == USAGE]
    if len(devices) != 1:
        p.exit(2, 'Connect one HE60 with this firmware and grant access to its vendor HID interface.\n')
    dev = hid.device()
    dev.open_path(devices[0]['path'])
    try:
        before = status(dev)  # identify the protocol before any write
        if args.rate is not None and args.rate != before.preferred_khz:
            exchange(dev, 114, args.rate)
            print('Saved HS rate. Reconnect USB before measuring or enabling sync.')
            return
        if args.mode:
            exchange(dev, 115, 0)
            interval = 20 if args.mode == 'normal' else 6
            exchange(dev, 113, interval)
            deadline = time.monotonic() + 1
            while status(dev).settle_us != interval:
                if time.monotonic() >= deadline:
                    raise RuntimeError('no complete scan observed after changing delay')
                time.sleep(0.01)
            if args.mode == 'sync':
                exchange(dev, 115, 1)
        if args.key is not None:
            data = exchange(dev, 5, args.key - 1)
            adc, logical = struct.unpack_from('<HB',data,1)
            print(f'sensor={args.key} filtered_adc={adc} logical_travel={logical}/255')
        start = status(dev)
        time.sleep(args.seconds)
        end = status(dev)
        print(f'preferred_HS={end.preferred_khz}kHz settle={end.settle_us}us sync_requested={end.requested} sync_locked={end.locked}')
        print('per second:', rates(start,end))
    finally:
        dev.close()


if __name__ == '__main__':
    main()
