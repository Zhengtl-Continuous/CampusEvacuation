# 页面工厂：主窗口只知道菜单名，具体创建哪个页面类、要不要把主窗口传进去，都由这里决定
from ui.page_basic import BasicPage
from ui.page_bottleneck import BottleneckPage
from ui.page_compare import ComparePage
from ui.page_crowd import CrowdPage
from ui.page_dashboard import DashboardPage
from ui.page_plan import PlanPage
from ui.page_sim import SimPage
from ui.page_stats import StatsPage
from ui.page_system import SystemPage


class PageFactory:
    _pages = {
        "首页看板": DashboardPage, "基础数据": BasicPage, "人群登记": CrowdPage, "预案管理": PlanPage,
        "仿真任务": SimPage, "瓶颈分析": BottleneckPage, "预案对比": ComparePage, "统计报表": StatsPage,
        "系统管理": SystemPage,
    }
    # 这几个页面需要回调主窗口（跳转页面、刷新待办）
    _need_main = {"首页看板", "仿真任务", "瓶颈分析"}

    @classmethod
    def create(cls, name, main=None):
        if name not in cls._pages:
            raise KeyError(f"没有这个页面：{name}")
        page_cls = cls._pages[name]
        return page_cls(main) if name in cls._need_main else page_cls()

    @classmethod
    def names(cls):
        return list(cls._pages)
