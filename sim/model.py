# 疏散模型：元胞自动机 + 社会力
# 每个人站一个格子，每一步从周围 8 个格子里挑一个走（或者不动）。
# 挑哪个格子按"力"来算分数：
#   往出口走的驱动力（距离场下降多少）
#   和周围人的排斥力（目标格子周围有几个人）
#   墙的排斥力（离墙越近越不想去）
#   惯性（和上一步方向一样的加分）
# 分数取 exp 当作概率权重，轮盘赌选。几个人抢同一个格子时随机一个人赢。
import math

import mesa
import numpy as np

NB8 = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
SQ2 = math.sqrt(2)


def box3(a):
    # 3x3 邻域求和（边上补 0）
    p = np.pad(a, 1)
    return (p[:-2, :-2] + p[:-2, 1:-1] + p[:-2, 2:] +
            p[1:-1, :-2] + p[1:-1, 1:-1] + p[1:-1, 2:] +
            p[2:, :-2] + p[2:, 1:-1] + p[2:, 2:])


class Person(mesa.Agent):
    def __init__(self, model, x, y, speed, start_t, fk):
        super().__init__(model)
        self.x, self.y = x, y
        self.p_move = min(1.0, speed * model.dt / model.cell)
        self.start_t = start_t
        self.fk = fk
        self.dx = self.dy = 0
        self.tx, self.ty = x, y
        self.on_exit = False

    def choose(self):
        m = self.model
        x, y = self.x, self.y
        self.tx, self.ty = x, y
        if self.on_exit or m.t < self.start_t:
            return
        if m.random.random() > self.p_move:
            return
        f = m.fields[self.fk]
        walk, occ, nbr, wall = m.walk_l, m.occ_l, m.nbr_l, m.wall_l
        cur = f[y][x]
        opts = []
        total = 1.0  # 原地不动的权重固定为 1
        for dx, dy in NB8:
            x2, y2 = x + dx, y + dy
            if not walk[y2][x2] or occ[y2][x2]:
                continue
            if dx and dy and not (walk[y][x2] and walk[y2][x]):
                continue
            s = m.ks * (cur - f[y2][x2]) - m.kr * nbr[y2][x2] - m.kw * wall[y2][x2]
            if dx == self.dx and dy == self.dy:
                s += m.ki
            w = math.exp(s)
            total += w
            opts.append((w, x2, y2))
        if not opts:
            return
        r = m.random.random() * total
        if r < 1.0:
            return
        r -= 1.0
        for w, x2, y2 in opts:
            if r < w:
                self.tx, self.ty = x2, y2
                return
            r -= w
        self.tx, self.ty = opts[-1][1], opts[-1][2]


class EvacModel(mesa.Model):
    def __init__(self, floor, xs, ys, speeds, starts, fks, dt=0.3,
                 ks=2.0, kr=0.25, kw=0.6, ki=0.5, mu=0.2, p_out=0.45,
                 jam_density=2.0, seed=None):
        super().__init__(rng=seed)
        self.floor = floor
        self.dt, self.cell = dt, floor.cell
        self.ks, self.kr, self.kw, self.ki, self.mu = ks, kr, kw, ki, mu
        self.p_out = p_out
        self.jam_density = jam_density
        self.t = 0.0
        # 距离场转成 list，按下标取比 numpy 快不少
        self.fields = [f.tolist() for f in floor.fields] + [floor.nearest.tolist()]
        self.walk_l = floor.walk.tolist()
        wall = np.exp(-(floor.wall_dist - 1.0) / 1.0)
        wall[floor.exit_map >= 0] = 0
        self.wall_l = wall.tolist()

        self.occ = np.zeros(floor.walk.shape, dtype=np.int16)
        for i in range(len(xs)):
            fk = int(fks[i]) if fks[i] >= 0 else len(floor.fields)
            Person(self, int(xs[i]), int(ys[i]), float(speeds[i]), float(starts[i]), fk)
            self.occ[int(ys[i]), int(xs[i])] = 1
        self.total = len(xs)
        self.evacuated = 0
        self.exit_count = [0] * len(floor.exits)
        self.dist_moved = 0.0
        self.active_steps = 0

        shp = floor.walk.shape
        self.dens_sum = np.zeros(shp)
        self.dens_max = np.zeros(shp)
        self.jam_steps = np.zeros(shp)
        self.steps_done = 0
        self.at_exit = set()
        self.last_start = float(np.max(starts)) if len(starts) else 0.0

    def step(self):
        fl = self.floor
        # 1. 站在出口格子上的人按概率走出去（出口通行能力有限）
        for a in list(self.at_exit):
            if self.random.random() < self.p_out:
                self.occ[a.y, a.x] = 0
                self.exit_count[fl.exit_map[a.y, a.x]] += 1
                self.evacuated += 1
                self.at_exit.discard(a)
                a.remove()

        # 2. 当前占用情况
        nbr = box3(self.occ) - self.occ
        self.occ_l = self.occ.tolist()
        self.nbr_l = nbr.tolist()

        # 3. 每个人选目标格子
        self.agents.shuffle_do("choose")

        # 4. 处理冲突后移动
        want = {}
        for a in self.agents:
            if self.t >= a.start_t and not a.on_exit:
                self.active_steps += 1
            if (a.tx, a.ty) != (a.x, a.y):
                want.setdefault((a.tx, a.ty), []).append(a)
        for (tx, ty), lst in want.items():
            if len(lst) > 1:
                if self.random.random() < self.mu:
                    continue  # 摩擦，大家都没走成
                a = self.random.choice(lst)
            else:
                a = lst[0]
            dx, dy = tx - a.x, ty - a.y
            self.occ[a.y, a.x] = 0
            self.occ[ty, tx] = 1
            a.x, a.y, a.dx, a.dy = tx, ty, dx, dy
            self.dist_moved += (SQ2 if dx and dy else 1.0) * self.cell
            if fl.exit_map[ty, tx] >= 0:
                a.on_exit = True
                self.at_exit.add(a)

        # 5. 密度统计，3x3 邻域的人数除以面积
        # 还没开始撤离、原地等着的人不算进拥堵里
        occ = self.occ
        if self.t < self.last_start:
            occ = self.occ.copy()
            for a in self.agents:
                if self.t < a.start_t:
                    occ[a.y, a.x] = 0
        dens = box3(occ) / (9 * self.cell * self.cell)
        self.dens_sum += dens
        np.maximum(self.dens_max, dens, out=self.dens_max)
        self.jam_steps += dens >= self.jam_density
        self.steps_done += 1
        self.t += self.dt

    @property
    def alive(self):
        return len(self.agents)

    def positions(self):
        return np.array([(a.x, a.y) for a in self.agents], dtype=np.int16).reshape(-1, 2)

    def avg_speed(self):
        if self.active_steps == 0:
            return 0.0
        return self.dist_moved / (self.active_steps * self.dt)
