"""运行成对实验，将独立进程的结果汇集到一个 JSON 文件。"""
import argparse
import json
import multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from simulation import example, run


def consume(queue):
    for plan, seed, tick, steps in iter(queue.get, None):
        if tick == steps:
            print(f'{plan} seed={seed} {tick}/{steps}', flush=True)


def init_worker(queue):
    global progress_queue
    progress_queue = queue


def worker(scene, opened, seed, steps):
    return run(scene, opened, seed, steps, progress_queue)


def compare(n, large, seeds, steps):
    scene = example(n, large)
    start = perf_counter()
    ctx = mp.get_context('spawn')
    with ThreadPoolExecutor(max_workers=1) as threads:
        queue = ctx.Queue()
        feedback = threads.submit(consume, queue)
        try:
            with ProcessPoolExecutor(max_workers=2, mp_context=ctx, initializer=init_worker, initargs=(queue,)) as pool:
                jobs = {(plan, seed): pool.submit(worker, scene, tuple(plan), seed, steps)
                        for seed in seeds for plan in ('A', 'AB')}
                results = {f'{plan}_{seed}': job.result() for (plan, seed), job in jobs.items()}
        finally:
            queue.put(None)
            feedback.result()
            queue.close()
            queue.join_thread()
    return dict(batch_wall_seconds=perf_counter()-start, results=results)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--large', action='store_true')
    parser.add_argument('--out', default='results.json')
    args = parser.parse_args()
    report = compare(5000 if args.large else 120, args.large, (7, 19, 31), 120)
    destination = Path(args.out)
    temporary = destination.with_suffix('.tmp')
    temporary.write_text(json.dumps(report, separators=(',', ':')))
    temporary.replace(destination)
