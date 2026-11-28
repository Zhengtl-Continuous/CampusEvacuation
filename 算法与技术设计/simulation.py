"""同步四邻域人群仿真。长度单位为米，时间单位为秒。"""
from dataclasses import dataclass
from time import perf_counter

import networkx as nx
import numpy as np

CELL = 0.5
DT = 0.5
BLOCK = 4
DIRECTIONS = np.array([[-1, 0], [1, 0], [0, -1], [0, 1]])


@dataclass
class Scene:
    floor: np.ndarray
    exits: dict
    initial: np.ndarray


def example(n=120, large=False, seed=129):
    h, w = (100, 120) if large else (22, 34)
    floor = np.ones((h, w), dtype=bool)
    floor[[0, -1], :] = False
    floor[:, [0, -1]] = False
    floor[1:-1, w // 2] = False
    floor[h // 2 - 1:h // 2 + 2, w // 2] = True
    exits = {'A': ((h // 2, 0),), 'B': ((h // 2, w - 1),)}
    candidates = np.flatnonzero(floor)
    people = np.random.default_rng(seed).choice(candidates, n, replace=False)
    return Scene(floor, exits, people)


def field(scene, opened):
    floor = scene.floor.copy()
    gates = np.zeros_like(floor, dtype=int)
    for index, (name, cells) in enumerate(scene.exits.items(), 1):
        for cell in cells:
            floor[cell] = name in opened
            if floor[cell]:
                gates[cell] = index
    h, w = floor.shape
    graph = nx.grid_2d_graph(h, w)
    graph.remove_nodes_from(map(tuple, np.argwhere(~floor)))
    sources = list(map(tuple, np.argwhere(gates)))
    distance = np.full((h, w), np.inf)
    if sources:
        for cell, value in nx.multi_source_dijkstra_path_length(graph, sources, weight=None).items():
            distance[cell] = value
    return floor, gates, distance


def neighbours(cells, h, w):
    y, x = np.divmod(cells, w)
    ny = y[:, None] + DIRECTIONS[:, 0]
    nx_ = x[:, None] + DIRECTIONS[:, 1]
    valid = (ny >= 0) & (ny < h) & (nx_ >= 0) & (nx_ < w)
    return np.where(valid, ny * w + nx_, h * w)


def select_moves(scores, candidates, positions, rng):
    best = np.argmax(scores + rng.random(scores.shape) * 1e-6, axis=1)
    rows = np.arange(len(positions))
    moving = np.flatnonzero(np.isfinite(scores[rows, best]))
    order = rng.permutation(moving)
    targets = candidates[order, best[order]]
    _, first = np.unique(targets, return_index=True)
    winners = order[first]
    updated = positions.copy()
    updated[winners] = candidates[winners, best[winners]]
    return updated


def force_projection(people, walls):
    # 合力向量在四个移动方向上的投影。相邻行人和墙体均产生反向作用。
    vector = -(0.28 * people + 0.18 * walls) @ DIRECTIONS
    return vector @ DIRECTIONS.T


def update_streak(streak, density, speed):
    active = (density >= 1.5) & (speed <= 0.35)
    return np.where(active, streak + 1, 0)


def t95(counts, initial_count):
    if not initial_count:
        return None
    reached = np.flatnonzero(np.asarray(counts) * 100 >= 95 * initial_count)
    return float((reached[0] + 1) * DT) if len(reached) else None


class Simulation:
    def __init__(self, scene, opened, seed=1):
        self.floor, self.gates, dist = field(scene, opened)
        self.positions = np.asarray(scene.initial, dtype=int).copy()
        self.h, self.w = self.floor.shape
        size = self.h * self.w
        if (len(np.unique(self.positions)) != len(self.positions)
                or np.any((self.positions < 0) | (self.positions >= size))
                or not scene.floor.flat[self.positions].all()
                or self.gates.flat[self.positions].any()):
            raise ValueError('初始人员必须分别位于可通行的普通网格')
        self.rng = np.random.default_rng(seed)
        self.adj = neighbours(np.arange(size), self.h, self.w)
        self.walk = np.r_[self.floor.ravel(), False]
        self.d = np.r_[dist.ravel(), np.inf]
        self.n = len(self.positions)
        self.totals = np.zeros(len(scene.exits) + 1, dtype=int)
        self.names = list(scene.exits)
        y, x = np.indices(self.floor.shape)
        self.shape = ((self.h + BLOCK - 1) // BLOCK, (self.w + BLOCK - 1) // BLOCK)
        self.zone = ((y // BLOCK) * self.shape[1] + x // BLOCK).ravel()
        self.area = self.hist(self.zone[self.floor.ravel()]) * CELL ** 2
        self.streak = np.zeros(len(self.area), dtype=int)
        self.flag_steps = self.streak.copy()
        self.exposure = np.zeros(size, dtype=int)
        self.counts = []
        self.flag_time = 0.0

    def hist(self, zones, weights=None):
        return np.bincount(zones, weights=weights, minlength=int(np.prod(self.shape)))

    def step(self):
        old = self.positions
        adj = self.adj[old]
        occupied = np.zeros(len(self.walk), dtype=bool)
        occupied[old] = True
        # 仅沿最短路下降，可选方向局部拥挤时等待，避免横向振荡。
        legal = self.walk[adj] & ~occupied[adj] & (self.d[adj] < self.d[old, None])
        score = force_projection(occupied[adj], ~self.walk[adj])
        relocated = select_moves(np.where(legal, 1 + score, -np.inf), adj, old, self.rng)
        labels = self.gates.ravel()[relocated]
        self.totals += np.bincount(labels[labels > 0], minlength=len(self.totals))
        self.positions = relocated[labels == 0]
        self.counts.append(int(self.totals.sum()))
        # 左端点采样，与这一时间步在原区域出发的行人速度对齐。
        self.exposure[old] += 1
        count = self.hist(self.zone[old])
        speeds = self.hist(self.zone[old], (relocated != old) * CELL / DT)
        density = count / np.where(self.area > 0, self.area, 1)
        self.streak = update_streak(self.streak, density, speeds / np.maximum(count, 1))
        flagged = self.streak >= 4
        self.flag_steps += flagged
        self.flag_time += DT * bool(flagged.any())

    def bottleneck_regions(self):
        """按四邻接合并在观察期内曾触发的区域，保留各块持续时间。"""
        active = self.flag_steps.reshape(self.shape) > 0
        graph = nx.grid_2d_graph(*self.shape)
        graph.remove_nodes_from(map(tuple, np.argwhere(~active)))
        return [sorted((int(y), int(x)) for y, x in group)
                for group in nx.connected_components(graph)]

    def result(self):
        steps = len(self.counts)
        return dict(initial=self.n, evacuated=int(self.totals.sum()), remaining=len(self.positions),
                    rate=float(self.totals.sum() / self.n) if self.n else None,
                    t95=t95(self.counts, self.n), flag_seconds=self.flag_time,
                    exits=dict(zip(self.names, map(int, self.totals[1:]))),
                    counts=self.counts, duration=steps * DT, regions=self.bottleneck_regions(),
                    density=(self.exposure.reshape(self.floor.shape) / (max(steps, 1) * CELL**2)).tolist(),
                    flagged=(self.flag_steps.reshape(self.shape) * DT).tolist())


def run(scene, opened, seed, steps=120, progress=None):
    start = perf_counter()
    sim = Simulation(scene, opened, seed)
    for tick in range(steps):
        sim.step()
        if progress is not None and ((tick + 1) % 20 == 0 or tick + 1 == steps):
            progress.put((''.join(opened), seed, tick + 1, steps))
    result = sim.result()
    result['wall_seconds'] = perf_counter() - start
    return result
