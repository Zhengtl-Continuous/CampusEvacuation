import json
from pathlib import Path
from adapters import plot_heat
from simulation import example

if __name__ == '__main__':
    runs = json.loads(Path('small.json').read_text())['results']
    plot_heat(example(), {p: runs[p + '_7'] for p in ('A','AB')}, '热力图.png')
