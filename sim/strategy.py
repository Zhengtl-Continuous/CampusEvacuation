# 出口引导策略（策略模式）
# 每种引导策略只负责算“每个出口分多少人”，按距离贪心分配的流程在基类里写好（模板方法）。
# 新加一种策略只要写个子类，再到 StrategyFactory 里登记一下，worker 那边不用改。
import numpy as np


class ExitStrategy:
    name = ""

    def quotas(self, n, exits, allocation):
        """返回每个出口的名额（numpy 数组）；返回 None 表示不分配，每个人自己找最近的出口"""
        raise NotImplementedError

    def assign(self, floor, xs, ys, exits, allocation=None):
        """返回每个人跟随的出口序号，-1 表示就近"""
        n = len(xs)
        if len(exits) <= 1:
            return np.full(n, -1)
        quota = self.quotas(n, exits, allocation or {})
        if quota is None:
            return np.full(n, -1)
        quota = np.asarray(quota, dtype=int).copy()
        # 名额加起来和总人数对不上时，差的部分算到名额最多的出口上
        quota[int(np.argmax(quota))] += n - quota.sum()
        return self._greedy(floor, xs, ys, quota)

    @staticmethod
    def _greedy(floor, xs, ys, quota):
        # 所有 (人, 出口) 按距离从近到远排，出口名额满了就跳过
        ne = len(quota)
        dist = np.stack([f[ys, xs] for f in floor.fields], axis=1)
        order = np.argsort(dist, axis=None)
        fk = np.full(len(xs), -1)
        left = quota.copy()
        done = 0
        for flat in order:
            i, k = divmod(int(flat), ne)
            if fk[i] >= 0 or left[k] <= 0:
                continue
            fk[i] = k
            left[k] -= 1
            done += 1
            if done == len(xs):
                break
        return fk


class NearestStrategy(ExitStrategy):
    name = "就近出口"

    def quotas(self, n, exits, allocation):
        return None


class CapacityStrategy(ExitStrategy):
    name = "按容量分流"

    def quotas(self, n, exits, allocation):
        cap = np.array([e["capacity"] for e in exits], dtype=float)
        return np.floor(n * cap / cap.sum()).astype(int)


class ManualStrategy(ExitStrategy):
    name = "指定分配"

    def quotas(self, n, exits, allocation):
        return np.array([int(allocation.get(str(e["id"]), 0)) for e in exits])


class StrategyFactory:
    """简单工厂：按名字创建策略对象"""
    _registry = {c.name: c for c in (NearestStrategy, CapacityStrategy, ManualStrategy)}

    @classmethod
    def create(cls, name):
        if name not in cls._registry:
            raise ValueError(f"没有这种引导策略：{name}")
        return cls._registry[name]()

    @classmethod
    def names(cls):
        return list(cls._registry)
