# 建筑平面网格 + 到各出口的距离场
import math

import networkx as nx
import numpy as np
from scipy import ndimage


class Floor:
    """
    把矩形建筑划成 cell×cell 的格子，四周一圈是墙，出口是墙上的缺口。
    y 方向第 0 行是南墙，最后一行是北墙；x 方向第 0 列是西墙。
    exits 里每项: dict(id, name, side, pos, width, capacity)
    pos 是出口离墙角的距离：东/西墙从南端量起，南/北墙从西端量起。
    """

    def __init__(self, length, width, exits, cell=0.4):
        self.cell = cell
        self.length, self.width = length, width
        self.nx = int(round(length / cell)) + 2
        self.ny = int(round(width / cell)) + 2
        self.walk = np.zeros((self.ny, self.nx), dtype=bool)
        self.walk[1:-1, 1:-1] = True
        self.exit_map = np.full((self.ny, self.nx), -1, dtype=np.int32)
        self.exits = exits
        self.exit_cells = []
        for k, e in enumerate(exits):
            cells = self._exit_cells(e)
            if not cells:
                raise ValueError(f"出口 {e['name']} 的位置超出了墙的范围")
            for x, y in cells:
                self.walk[y, x] = True
                self.exit_map[y, x] = k
            self.exit_cells.append(cells)

        self.graph = self._build_graph()
        self.fields = [self._dist_field(cells) for cells in self.exit_cells]
        if self.fields:
            self.nearest = np.minimum.reduce(self.fields)
        else:
            self.nearest = np.full((self.ny, self.nx), 1e6)
        # 离墙的距离，用来算墙的排斥
        self.wall_dist = ndimage.distance_transform_edt(self.walk)

    def _exit_cells(self, e):
        c = self.cell
        a = int(math.floor(e["pos"] / c)) + 1
        b = int(math.ceil((e["pos"] + e["width"]) / c)) + 1
        side = e["side"]
        if side in ("东", "西"):
            x = self.nx - 1 if side == "东" else 0
            return [(x, y) for y in range(max(a, 1), min(b, self.ny - 1))]
        y = self.ny - 1 if side == "北" else 0
        return [(x, y) for x in range(max(a, 1), min(b, self.nx - 1))]

    def _build_graph(self):
        # 用网格里能走的格子建图，8 邻接，斜着走的边权是根号 2
        g = nx.Graph()
        ny_, nx_ = self.walk.shape
        w = self.walk
        idx = lambda x, y: y * nx_ + x
        edges = []
        for y in range(ny_):
            for x in range(nx_):
                if not w[y, x]:
                    continue
                if x + 1 < nx_ and w[y, x + 1]:
                    edges.append((idx(x, y), idx(x + 1, y), 1.0))
                if y + 1 < ny_ and w[y + 1, x]:
                    edges.append((idx(x, y), idx(x, y + 1), 1.0))
                # 斜边要求两边的直角格子也能走，不然会穿墙角
                if x + 1 < nx_ and y + 1 < ny_ and w[y + 1, x + 1] and w[y, x + 1] and w[y + 1, x]:
                    edges.append((idx(x, y), idx(x + 1, y + 1), 1.4142))
                if x - 1 >= 0 and y + 1 < ny_ and w[y + 1, x - 1] and w[y, x - 1] and w[y + 1, x]:
                    edges.append((idx(x, y), idx(x - 1, y + 1), 1.4142))
        g.add_weighted_edges_from(edges)
        return g

    def _dist_field(self, cells):
        src = [y * self.nx + x for x, y in cells]
        d = nx.multi_source_dijkstra_path_length(self.graph, src)
        f = np.full((self.ny, self.nx), 1e6)
        for node, v in d.items():
            f[node // self.nx, node % self.nx] = v
        return f

    def interior_cells(self):
        ys, xs = np.nonzero(self.walk & (self.exit_map < 0))
        return xs, ys

    def describe(self, x, y):
        """给瓶颈点起个名字，x、y 是格子坐标"""
        best, bd = None, 1e9
        for k, cells in enumerate(self.exit_cells):
            for cx, cy in cells:
                d = math.hypot(cx - x, cy - y)
                if d < bd:
                    best, bd = k, d
        if best is not None and bd * self.cell <= 6:
            return self.exits[best]["name"] + "内侧"
        fx, fy = x / self.nx, y / self.ny
        ew = "西侧" if fx < 0.33 else ("东侧" if fx > 0.67 else "")
        ns = "南部" if fy < 0.33 else ("北部" if fy > 0.67 else "")
        if not ew and not ns:
            return "场地中部"
        return "场地" + ns + ew
