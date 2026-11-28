import unittest
import numpy as np
from simulation import (DT, Scene, Simulation, example, field, force_projection,
                        neighbours, run, select_moves, t95, update_streak)
from experiment import compare


def corridor(cells=(2,), opened=('A',)):
    floor = np.array([[False, True, True, True, False]])
    return Simulation(Scene(floor, {'A': ((0, 0),), 'B': ((0, 4),)}, np.array(cells, int)), opened)


class Unit(unittest.TestCase):
    def test_01(self):
        """边界｜左上角｜查询邻格｜上、左返回哨兵 9"""
        self.assertEqual(neighbours(np.array([0]), 3, 3).tolist(), [[9, 3, 9, 1]])

    def test_02(self):
        """墙体｜两格间插入墙｜求距离｜墙后为无穷大"""
        floor = np.array([[False, True, False, True]])
        self.assertTrue(np.isinf(field(Scene(floor, {'A': ((0, 0),)}, []), 'A')[2][0, 3]))

    def test_03(self):
        """冲突｜两人竞争格 2｜同步裁决｜恰好一人移入"""
        result = select_moves(np.zeros((2,1)), np.array([[2],[2]]), np.array([1,3]), np.random.default_rng(1))
        self.assertEqual(sum(result == 2), 1)
        self.assertEqual(len(set(result)), 2)

    def test_04(self):
        """出口计数｜一人紧邻出口｜走两步｜只计一次"""
        sim = corridor([1]); sim.step(); sim.step()
        self.assertEqual(sim.counts, [1, 1])

    def test_05(self):
        """人数守恒｜双出口初始 120 人｜推进 30 步｜每步人数之和为 120"""
        sim = Simulation(example(), 'AB')
        for _ in range(30):
            sim.step()
            self.assertEqual(len(sim.positions) + sim.counts[-1], 120)

    def test_06(self):
        """引导｜空走廊一人｜推进一步｜距 A 由两格变一格"""
        sim = corridor(); sim.step(); self.assertEqual(sim.positions.tolist(), [1])

    def test_07(self):
        """行人排斥｜东侧有人｜计算投影｜西向优于东向"""
        f = force_projection(np.array([[0,0,0,1]]), np.zeros((1,4)))[0]
        self.assertGreater(f[2], f[3])

    def test_08(self):
        """墙体排斥｜北侧有墙｜计算投影｜南向优于北向"""
        f = force_projection(np.zeros((1,4)), np.array([[1,0,0,0]]))[0]
        self.assertGreater(f[1], f[0])

    def test_09(self):
        """重叠输入｜两人同一位置｜初始化｜抛出 ValueError"""
        with self.assertRaises(ValueError): corridor([2,2])

    def test_10(self):
        """单出口距离｜走廊格 3｜计算到 A 距离｜三格"""
        self.assertEqual(corridor().d[3], 3)

    def test_11(self):
        """双出口距离｜走廊格 3｜开放 A、B｜距最近出口一格"""
        self.assertEqual(corridor(opened='AB').d[3], 1)

    def test_12(self):
        """出口关闭｜分别配置 AB 与 A｜重建距离场｜格 3 距离增加"""
        self.assertGreater(corridor().d[3], corridor(opened='AB').d[3])

    def test_13(self):
        """不可达｜关闭全部出口｜推进一步｜人员原地等待"""
        sim = corridor(opened=''); sim.step()
        self.assertEqual(sim.positions.tolist(), [2])

    def test_14(self):
        """持续判定｜已有三步满足阈值｜第四步取临界值｜计数达到四"""
        self.assertEqual(update_streak(3, 1.5, .35), 4)

    def test_15(self):
        """短暂聚集｜连续两步后密度下降｜更新计数｜归零"""
        self.assertEqual(update_streak(2, 1.49, 0), 0)

    def test_16(self):
        """区域合并｜三个块中两个相邻｜合并四邻接块｜区域大小为 1 和 2"""
        sim = Simulation(example(), 'A'); sim.flag_steps[[0,1,-1]] = 4
        self.assertEqual(sorted(map(len,sim.bottleneck_regions())), [1,2])

    def test_17(self):
        """密度｜一人占 0.25 平方米｜采样一步｜该格为 4 人每平方米"""
        sim = corridor(); sim.step()
        self.assertEqual(sim.result()['density'][0][2], 4)

    def test_18(self):
        """空场｜初始无人｜推进一步｜密度为零、疏散率空值"""
        sim = corridor([]); sim.step()
        self.assertFalse(np.any(sim.result()['density']))
        self.assertIsNone(sim.result()['rate'])

    def test_19(self):
        """疏散率｜两人一人到达｜计算一步｜比例为 0.5"""
        sim = corridor([1,3]); sim.step()
        self.assertEqual(sim.result()['rate'], .5)

    def test_20(self):
        """时间指标｜20 人累计撤离 18、19、20｜求 T95｜返回 1 秒"""
        self.assertEqual(t95([18,19,20], 20), 2*DT)

    def test_21(self):
        """删失｜20 人仅撤离 18｜求 T95｜返回空值"""
        self.assertIsNone(t95([18], 20))

    def test_22(self):
        """出口汇总｜双出口各有一人｜推进一步｜A、B 各撤离一人"""
        sim = corridor([1,3], 'AB'); sim.step()
        self.assertEqual(sim.result()['exits'], {'A':1, 'B':1})


class Integration(unittest.TestCase):
    def test_parallel(self):
        """并发复现｜相同地图、种子 7、20 步｜串并行各跑 A 和 AB｜除耗时外结果逐项一致"""
        results = compare(120, False, [7], 20)['results']
        for k in ('A', 'AB'):
            parallel = results[k+'_7']
            serial = run(example(), k, 7, 20)
            del serial['wall_seconds'], parallel['wall_seconds']
            self.assertEqual(serial, parallel)


if __name__ == '__main__':
    unittest.main()
