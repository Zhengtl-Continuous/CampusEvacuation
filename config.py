import os
import sys

# 打包成 exe 以后，数据放在 exe 旁边；源码运行时放在项目目录下
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "evac.db")
RESULT_DIR = os.path.join(DATA_DIR, "results")
ATTACH_DIR = os.path.join(DATA_DIR, "attachments")
TEMPLATE_DIR = os.path.join(BASE_DIR, "templates")

for _d in (DATA_DIR, RESULT_DIR, ATTACH_DIR, TEMPLATE_DIR):
    os.makedirs(_d, exist_ok=True)

ROLES = ["管理员", "保卫处", "活动组织方", "消防"]

# 权限表：功能 -> 允许的角色
PERMS = {
    "user.manage": ["管理员"],
    "audit.view": ["管理员"],
    "param.edit": ["管理员"],
    "base.edit": ["管理员", "保卫处"],
    "crowd.edit": ["活动组织方"],
    "crowd.audit": ["保卫处"],
    "plan.edit": ["活动组织方"],
    "plan.audit": ["保卫处"],
    "sim.run": ["保卫处", "消防"],
    "bn.mark": ["消防"],
    "sim.confirm": ["保卫处"],
    "compare.view": ["保卫处", "活动组织方", "消防"],
    "stats.view": ["管理员", "保卫处", "消防"],
}

# 每个角色能看到的菜单
MENUS = {
    "管理员": ["首页看板", "基础数据", "统计报表", "系统管理"],
    "保卫处": ["首页看板", "基础数据", "人群登记", "预案管理", "仿真任务", "瓶颈分析", "预案对比", "统计报表"],
    "活动组织方": ["首页看板", "人群登记", "预案管理", "瓶颈分析", "预案对比"],
    "消防": ["首页看板", "仿真任务", "瓶颈分析", "预案对比", "统计报表"],
}

BUILDING_TYPES = ["体育馆", "礼堂", "教学楼", "食堂", "图书馆", "其他"]
SIDES = ["东", "南", "西", "北"]
CROWD_TYPES = ["学生", "教职工", "混合", "校外人员"]
DISTRIBUTIONS = ["均匀", "舞台前集中", "按看台分区"]
STRATEGIES = ["就近出口", "按容量分流", "指定分配"]  # 和 sim/strategy.py 里登记的名字一致
LEVELS = ["高", "中", "低"]

# 系统参数默认值，管理员可以在界面里改
DEFAULT_PARAMS = {
    "sim_duration": "60",
    "sim_dt": "0.3",
    "sim_cell": "0.4",
    "sim_workers": "3",
    "sim_timeout": "300",
    "max_retry": "3",
    "todo_overdue_hours": "48",
    "bn_density": "2.0",       # 局部密度超过这个值算拥堵
    "bn_min_time": "5",        # 拥堵持续多少秒算瓶颈候选
    "bn_high_density": "4.0",
    "bn_high_time": "10",
    "bn_mid_density": "3.0",
    "w_rate": "0.4",           # 对比打分的权重
    "w_density": "0.2",
    "w_bottleneck": "0.25",
    "w_balance": "0.15",
}

PAGE_SIZE = 20
IMPORT_MAX_ROWS = 2000
ATTACH_MAX_MB = 20
ATTACH_EXT = [".pdf", ".doc", ".docx", ".xls", ".xlsx", ".jpg", ".jpeg", ".png"]
