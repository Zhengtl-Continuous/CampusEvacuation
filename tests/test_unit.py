# 单元测试，用的是 Python 自带的 unittest
# 运行：在 evac_system 目录下执行  python -m unittest tests.test_unit -v
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import db
from openpyxl import Workbook
from services import basic, plan, sim, stats, users, excel
from services import common
from services.common import BizError, NoPermission, Conflict, RuleError
from services.seed import seed
from sim.bottleneck import find_bottlenecks
from sim.floor import Floor
from sim.model import EvacModel, box3
from sim.strategy import StrategyFactory, NearestStrategy, CapacityStrategy, ManualStrategy
from sim.worker import place_people

TEST_DB = os.path.join(config.DATA_DIR, "test_unit.db")
BN = {"density": 2.0, "min_time": 5, "high_density": 4.0, "high_time": 10, "mid_density": 3.0}
TWO_EXITS = [dict(id=1, name="东门", side="东", pos=10, width=3.0, capacity=900),
             dict(id=2, name="西门", side="西", pos=10, width=2.0, capacity=300)]


def setUpModule():
    for f in (TEST_DB, TEST_DB + "-wal", TEST_DB + "-shm"):
        if os.path.exists(f):
            os.remove(f)
    db.use_db(TEST_DB)
    common._params.clear()
    db.init_db()
    seed()


def tearDownModule():
    common.session["user"] = None
    db.use_db(config.DB_PATH)
    common._params.clear()
    for f in (TEST_DB, TEST_DB + "-wal", TEST_DB + "-shm"):
        if os.path.exists(f):
            os.remove(f)


class TestFloor(unittest.TestCase):
    """sim/floor.py：网格、出口、距离场"""

    @classmethod
    def setUpClass(cls):
        cls.exits = [dict(id=1, name="东门", side="东", pos=28, width=4.0, capacity=1400),
                     dict(id=2, name="南门", side="南", pos=18, width=3.0, capacity=1000)]
        cls.f = Floor(80, 60, cls.exits, cell=0.4)

    def test_U01_grid_size(self):
        # 80m/0.4=200，再加两边的墙
        self.assertEqual((self.f.nx, self.f.ny), (202, 152))

    def test_U02_exit_cells(self):
        cells = self.f.exit_cells[0]
        self.assertEqual(len(cells), 10)  # 4m 宽 = 10 格
        self.assertTrue(all(x == self.f.nx - 1 for x, _ in cells))

    def test_U03_exit_out_of_wall(self):
        # 东墙只有 60m，出口放在 70m 处，整个超出墙的范围
        with self.assertRaises(ValueError):
            Floor(80, 60, [dict(id=9, name="错门", side="东", pos=70, width=4, capacity=100)])

    def test_U04_distance_field(self):
        f = self.f.fields[0]
        for x, y in self.f.exit_cells[0]:
            self.assertEqual(f[y, x], 0)
        y = self.f.exit_cells[0][5][1]
        row = [f[y, x] for x in range(self.f.nx - 1, self.f.nx - 30, -1)]
        self.assertEqual(row, sorted(row))  # 离出口越远距离越大

    def test_U05_nearest_is_min(self):
        self.assertTrue(np.allclose(self.f.nearest, np.minimum(self.f.fields[0], self.f.fields[1])))

    def test_U06_describe(self):
        x, y = self.f.exit_cells[0][5]
        self.assertEqual(self.f.describe(x - 3, y), "东门内侧")
        self.assertEqual(self.f.describe(self.f.nx / 2, self.f.ny / 2), "场地中部")


class TestModel(unittest.TestCase):
    """sim/model.py：密度计算和移动规则"""

    def setUp(self):
        self.f = Floor(10, 10, [dict(id=1, name="东门", side="东", pos=4, width=2, capacity=200)])

    def make(self, pts, starts=None):
        n = len(pts)
        xs = np.array([p[0] for p in pts])
        ys = np.array([p[1] for p in pts])
        return EvacModel(self.f, xs, ys, np.full(n, 1.4), starts if starts is not None else np.zeros(n),
                         np.full(n, -1), seed=1)

    def test_U07_box3(self):
        a = np.zeros((4, 4), dtype=int)
        a[1, 1] = a[1, 2] = a[2, 2] = 1
        s = box3(a)
        self.assertEqual(s[1, 1], 3)
        self.assertEqual(s[0, 0], 1)
        self.assertEqual(s[3, 3], 1)

    def test_U08_not_move_to_occupied(self):
        # 中心那个人周围 8 格只空了右边一格，只能去那一格或者不动
        pts = [(10, 10)] + [(10 + dx, 10 + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                            if (dx, dy) not in ((0, 0), (1, 0))]
        m = self.make(pts)
        m.occ_l = m.occ.tolist()
        m.nbr_l = (box3(m.occ) - m.occ).tolist()
        me = [a for a in m.agents if (a.x, a.y) == (10, 10)][0]
        for _ in range(50):
            me.choose()
            self.assertIn((me.tx, me.ty), [(10, 10), (11, 10)])

    def test_U09_people_conserved(self):
        rng = np.random.default_rng(0)
        pts = list({(int(x), int(y)) for x, y in rng.integers(2, 22, size=(60, 2))})
        m = self.make(pts)
        for _ in range(40):
            m.step()
        self.assertEqual(len(m.agents) + m.evacuated, len(pts))

    def test_U10_exit_count_sum(self):
        m = self.make([(20, 12), (19, 12), (18, 13)])
        for _ in range(60):
            m.step()
        self.assertEqual(sum(m.exit_count), m.evacuated)
        self.assertGreater(m.evacuated, 0)

    def test_U11_wait_before_start(self):
        m = self.make([(5, 5), (6, 8)], starts=np.full(2, 100.0))
        before = sorted((a.x, a.y) for a in m.agents)
        for _ in range(5):
            m.step()
        self.assertEqual(sorted((a.x, a.y) for a in m.agents), before)


class TestStrategy(unittest.TestCase):
    """sim/strategy.py：策略模式 + 工厂"""

    @classmethod
    def setUpClass(cls):
        cls.f = Floor(30, 30, TWO_EXITS)
        cls.xs, cls.ys = place_people(cls.f, 1000, "均匀", np.random.default_rng(1))

    def test_U12_factory_create(self):
        self.assertIsInstance(StrategyFactory.create("就近出口"), NearestStrategy)
        self.assertIsInstance(StrategyFactory.create("按容量分流"), CapacityStrategy)
        self.assertIsInstance(StrategyFactory.create("指定分配"), ManualStrategy)

    def test_U13_factory_unknown(self):
        with self.assertRaises(ValueError):
            StrategyFactory.create("随便走")

    def test_U14_nearest(self):
        fk = StrategyFactory.create("就近出口").assign(self.f, self.xs, self.ys, TWO_EXITS)
        self.assertTrue((fk == -1).all())

    def test_U15_capacity(self):
        fk = StrategyFactory.create("按容量分流").assign(self.f, self.xs, self.ys, TWO_EXITS)
        self.assertEqual(((fk == 0).sum(), (fk == 1).sum()), (750, 250))  # 900:300

    def test_U16_manual(self):
        fk = StrategyFactory.create("指定分配").assign(self.f, self.xs, self.ys, TWO_EXITS, {"1": 200, "2": 800})
        self.assertEqual(((fk == 0).sum(), (fk == 1).sum()), (200, 800))

    def test_U17_single_exit(self):
        fk = StrategyFactory.create("按容量分流").assign(self.f, self.xs, self.ys, TWO_EXITS[:1])
        self.assertTrue((fk == -1).all())


class TestBottleneck(unittest.TestCase):
    """sim/bottleneck.py：瓶颈识别和风险等级"""

    @classmethod
    def setUpClass(cls):
        cls.f = Floor(20, 20, [dict(id=1, name="东门", side="东", pos=8, width=2, capacity=200)])

    def run_bn(self, block, peak, dur):
        shape = self.f.walk.shape
        dmax, jam, avg = np.zeros(shape), np.zeros(shape), np.zeros(shape)
        ys, xs = block
        dmax[ys, xs] = peak
        jam[ys, xs] = dur
        avg[ys, xs] = peak / 2
        return find_bottlenecks(self.f, avg, dmax, jam, BN)

    def test_U18_high(self):
        r = self.run_bn((slice(10, 14), slice(10, 14)), 5.0, 12)
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["level"], "高")

    def test_U19_mid(self):
        r = self.run_bn((slice(10, 14), slice(10, 14)), 3.5, 12)
        self.assertEqual(r[0]["level"], "中")

    def test_U20_min_size(self):
        # 9 格（3x3）不算，10 格（2x5）算，边界值
        self.assertEqual(self.run_bn((slice(10, 13), slice(10, 13)), 5.0, 12), [])
        self.assertEqual(len(self.run_bn((slice(10, 12), slice(10, 15)), 5.0, 12)), 1)


class TestPlacement(unittest.TestCase):
    """sim/worker.py：人群初始位置"""

    @classmethod
    def setUpClass(cls):
        cls.f = Floor(20, 20, [dict(id=1, name="东门", side="东", pos=8, width=2, capacity=200)])

    def test_U21_place_people(self):
        xs, ys = place_people(self.f, 500, "舞台前集中", np.random.default_rng(2))
        self.assertEqual(len(set(zip(xs, ys))), 500)
        self.assertTrue(self.f.walk[ys, xs].all())
        self.assertTrue((self.f.exit_map[ys, xs] < 0).all())

    def test_U22_too_many_people(self):
        with self.assertRaises(ValueError):
            place_people(self.f, 5000, "均匀", np.random.default_rng(2))


class TestCapacity(unittest.TestCase):
    """services/basic.py：出口容量规则和数据校验（演示数据：体育馆 5000 人 19:00-21:30，出口容量合计 5600）"""

    @classmethod
    def setUpClass(cls):
        users.login("admin", "admin123")
        cls.bid = db.val("SELECT id FROM building WHERE code='TYG01'")
        cls.west = db.val("SELECT id FROM exit WHERE code='TYG01-E02'")

    def test_U23_peak_overlap(self):
        self.assertEqual(basic.peak_people(self.bid, extra=("2026-12-06 21:00", "2026-12-06 22:00", 300)), 5300)
        # 开始时间正好等于前一个活动的结束时间，不算重叠
        self.assertEqual(basic.peak_people(self.bid, extra=("2026-12-06 21:30", "2026-12-06 22:00", 300)), 5000)

    def test_U24_capacity_total(self):
        self.assertEqual(basic.capacity_total(self.bid), 5600)
        self.assertEqual(basic.capacity_total(self.bid, override={self.west: None}), 4200)

    def test_U25_check_capacity(self):
        with self.assertRaises(RuleError):
            basic.check_capacity(self.bid, extra=("2026-12-06 20:00", "2026-12-06 21:00", 550))
        self.assertEqual(basic.check_capacity(self.bid, extra=("2026-12-06 20:00", "2026-12-06 21:00", 100)),
                         (5600, 5100))

    def test_U26_crowd_time_order(self):
        d = dict(activity="测试", org_unit="测试单位", building_id=self.bid, people=10, distribution="均匀",
                 start_time="2026-12-01 10:00", end_time="2026-12-01 09:00")
        with self.assertRaisesRegex(BizError, "结束时间"):
            basic.check_crowd(d)

    def test_U27_exit_overlap(self):
        d = dict(code="TYG01-E99", building_id=self.bid, name="新门", side="东", pos=29, width=2, capacity=500)
        with self.assertRaisesRegex(RuleError, "重叠"):
            basic.check_exit(d)

    def test_U28_suggest_capacity(self):
        self.assertEqual(basic.suggest_capacity(3.0), 720)


class TestUsers(unittest.TestCase):
    """services/users.py：密码和登录锁定"""

    def test_U29_hash_salt(self):
        h1, s1 = users.hash_pwd("abc123")
        h2, s2 = users.hash_pwd("abc123")
        self.assertNotEqual(s1, s2)
        self.assertNotEqual(h1, h2)
        self.assertEqual(users.hash_pwd("abc123", s1)[0], h1)

    def test_U30_lock_after_5(self):
        msgs = []
        for _ in range(5):
            try:
                users.login("zuzhi2", "wrong")
            except BizError as e:
                msgs.append(str(e))
        self.assertIn("锁定", msgs[-1])
        with self.assertRaisesRegex(BizError, "锁定"):
            users.login("zuzhi2", "123456")
        db.exe("UPDATE sys_user SET lock_until=NULL, fail_count=0 WHERE username='zuzhi2'")


class TestCommon(unittest.TestCase):
    """services/common.py：权限、状态流转、乐观锁"""

    def test_U31_need_permission(self):
        users.login("zuzhi", "123456")
        with self.assertRaises(NoPermission):
            common.need("plan.audit")

    def test_U32_change_status(self):
        cid = db.val("SELECT id FROM crowd WHERE status='待审核'")
        with self.assertRaisesRegex(BizError, "不能"):
            common.change_status("crowd", "人群登记", cid, ["草稿"], "待审核", "提交审核")
        with self.assertRaises(Conflict):
            common.change_status("crowd", "人群登记", cid, ["待审核"], "已登记", "审核通过", row_ver=999)


class TestScore(unittest.TestCase):
    """services/sim.py：预案对比打分"""

    def rows(self):
        return [dict(plan="A", rate=0.5, jam_area=100, high=0, mid=0, low=0, balance=0.9, evacuated=500, sim_time=60),
                dict(plan="B", rate=0.4, jam_area=200, high=2, mid=1, low=0, balance=0.8, evacuated=400, sim_time=60)]

    def test_U33_normalized_score(self):
        r = sim.add_scores(self.rows())
        self.assertEqual((r[0]["score"], r[1]["score"]), (100.0, 0.0))
        self.assertEqual(sim._norm([3, 3, 3]), [1.0, 1.0, 1.0])

    def test_U34_reason(self):
        r = sim.add_scores(self.rows())
        text = sim.reason(r)
        self.assertIn("A", text)
        self.assertIn("最高", text)


class TestPlanVersion(unittest.TestCase):
    """services/plan.py：预案版本化"""

    def test_U35_revise(self):
        users.login("zuzhi", "123456")
        pid = db.val("SELECT id FROM plan WHERE plan_no='YA-0002' AND status='已发布'")
        nid = plan.revise_plan(pid)
        self.assertEqual(db.val("SELECT version FROM plan WHERE id=?", (nid,)), 2)
        with self.assertRaisesRegex(BizError, "没发布的新版本"):
            plan.revise_plan(pid)


class TestStatsExcel(unittest.TestCase):
    """services/stats.py、services/excel.py"""

    def test_U36_report_total(self):
        users.login("baowei", "123456")
        head, rows = stats.report("人群登记", "按状态", "2026-01-01", "2026-12-31")
        self.assertEqual(rows[-1][0], "合计")
        self.assertEqual(rows[-1][1], sum(r[1] for r in rows[:-1]))

    def test_U37_import_missing_column(self):
        wb = Workbook()
        wb.active.append(["建筑编号", "名称"])
        p = os.path.join(config.DATA_DIR, "test_bad.xlsx")
        wb.save(p)
        try:
            with self.assertRaisesRegex(BizError, "缺少"):
                excel.read_rows(p, "建筑")
        finally:
            os.remove(p)


if __name__ == "__main__":
    unittest.main(verbosity=2)
