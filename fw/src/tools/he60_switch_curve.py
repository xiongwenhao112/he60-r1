"""Build a HE60 distance table from displacement fixture measurements (mm,adc)."""
import argparse
import csv
import math
import statistics
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path


def build(reader, travel_mm):
    if not math.isfinite(travel_mm) or travel_mm <= 0:
        raise ValueError('travel must be positive')
    samples = defaultdict(list)
    for row in reader:
        mm, adc = float(row['mm']), float(row['adc'])
        if not math.isfinite(mm) or not 0 <= mm <= travel_mm or not 0 <= adc <= 4095:
            raise ValueError('sample outside the configured stroke or 12-bit ADC range')
        samples[mm].append(adc)
    steps = sorted(samples)
    if len(steps) < 3 or steps[0] != 0 or steps[-1] != travel_mm:
        raise ValueError('include rest, actual bottom and at least one intermediate stop')
    adc = [statistics.median(samples[x]) for x in steps]
    if any(b <= a for a, b in zip(adc, adc[1:])):
        raise ValueError('median ADC must increase at every displacement')
    table = []
    for i in range(1024):
        value = adc[0] + i * (adc[-1] - adc[0]) / 1023
        j = min(len(adc) - 2, max(0, bisect_right(adc, value) - 1))
        fraction = (value - adc[j]) / (adc[j+1] - adc[j])
        mm = steps[j] + fraction * (steps[j+1] - steps[j])
        table.append(min(255, max(0, round(255 * mm / travel_mm))))
    return table


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv_file', type=Path)
    p.add_argument('--travel-mm', required=True, type=float)
    p.add_argument('--output', required=True, type=Path)
    args = p.parse_args()
    with args.csv_file.open(encoding='utf-8-sig', newline='') as f:
        table = build(csv.DictReader(f), args.travel_mm)
    args.output.write_text('\n'.join(', '.join(map(str, table[i:i+16])) + ','
                                     for i in range(0, len(table), 16)) + '\n')
