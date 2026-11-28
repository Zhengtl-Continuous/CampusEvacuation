# 在进程池里跑的仿真任务。这个文件不要 import PyQt，子进程用不上还拖慢启动
import os
import time

import numpy as np

from sim.bottleneck import find_bottlenecks
from sim.floor import Floor
from sim.model import EvacModel
from sim.strategy import StrategyFactory


class TaskCancelled(Exception):
    pass


def place_people(floor, n, dist, rng):
    xs, ys = floor.interior_cells()
    # 离出口 3 格以内先不放人
    ok = floor.nearest[ys, xs] > 3
    xs, ys = xs[ok], ys[ok]
    if n > len(xs):
        raise ValueError(f"场地只放得下 {len(xs)} 人，登记了 {n} 人")
    if dist == "舞台前集中":
        # 舞台在北墙中间，离舞台越近越密
        d = np.hypot(xs - floor.nx / 2, ys - (floor.ny - 1))
        w = np.exp(-d / (0.35 * floor.ny))
    elif dist == "按看台分区":
        # 看台在东西两侧
        edge = np.minimum(xs, floor.nx - 1 - xs)
        w = np.where(edge < floor.nx * 0.25, 1.0, 0.15)
    else:
        w = np.ones(len(xs))
    idx = rng.choice(len(xs), size=n, replace=False, p=w / w.sum())
    return xs[idx], ys[idx]


def run_task(task, q=None, cancel=None):
    t0 = time.time()
    tid = task["task_id"]
    rng = np.random.default_rng(task.get("seed"))
    exits = task["exits"]
    floor = Floor(task["length"], task["width"], exits, cell=task["cell"])
    n = task["people"]
    xs, ys = place_people(floor, n, task["distribution"], rng)
    speeds = rng.uniform(1.0, 1.5, n)
    delay = float(task.get("delay") or 0)
    starts = rng.uniform(0, delay, n) if delay > 0 else np.zeros(n)
    strategy = StrategyFactory.create(task["strategy"])
    fks = strategy.assign(floor, xs, ys, exits, task.get("allocation") or {})
    bp = task["bn"]
    model = EvacModel(floor, xs, ys, speeds, starts, fks, dt=task["dt"],
                      jam_density=bp["density"], seed=task.get("seed"))

    steps = int(round(task["duration"] / task["dt"]))
    curve = [0]
    frames = [model.positions()]
    last = 0
    all_out = None
    for _ in range(steps):
        model.step()
        sec = int(model.t + 1e-6)
        if sec > last:
            curve.extend([model.evacuated] * (sec - last))
            frames.append(model.positions())
            last = sec
            if q is not None:
                q.put((tid, round(model.t, 1), model.evacuated, model.total))
        if model.alive == 0:
            all_out = round(model.t, 1)
            break
        if time.time() - t0 > task["timeout"]:
            raise TimeoutError(f"计算超过 {task['timeout']} 秒")
        if cancel is not None and cancel.get(tid):
            raise TaskCancelled("任务被取消")

    dens_avg = model.dens_sum / max(model.steps_done, 1)
    jam_time = model.jam_steps * task["dt"]
    bns = find_bottlenecks(floor, dens_avg, model.dens_max, jam_time, bp)

    widths = np.array([e["width"] for e in exits], dtype=float)
    per_w = np.array(model.exit_count, dtype=float) / widths
    balance = 0.0
    if per_w.mean() > 0:
        balance = float(max(0.0, 1 - per_w.std() / per_w.mean()))

    path = os.path.join(task["out_dir"], f"{task['task_no']}.npz")
    offs = np.cumsum([0] + [len(f) for f in frames])
    np.savez_compressed(path, pos=np.concatenate(frames), offs=offs,
                        dens_avg=dens_avg.astype(np.float32),
                        dens_max=model.dens_max.astype(np.float32),
                        walk=floor.walk, exit_map=floor.exit_map,
                        cell=floor.cell)
    jam_area = float((jam_time >= bp["min_time"]).sum()) * floor.cell ** 2
    return {
        "task_id": tid,
        "jam_area": round(jam_area, 1),
        "total": n,
        "evacuated": model.evacuated,
        "rate": round(model.evacuated / n, 4),
        "all_out": all_out,
        "sim_time": round(model.t, 1),
        "max_density": round(float(model.dens_max[floor.walk].max()), 2),
        "avg_speed": round(model.avg_speed(), 2),
        "exit_count": {e["name"]: c for e, c in zip(exits, model.exit_count)},
        "balance": round(balance, 3),
        "curve": curve,
        "bottlenecks": bns,
        "file": path,
        "cost": round(time.time() - t0, 1),
    }
