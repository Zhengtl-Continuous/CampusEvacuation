from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QListWidget, QStackedWidget, QLabel,
                             QPushButton, QLineEdit, QDialog, QFormLayout, QDialogButtonBox)

import config
from services import users, sim, stats
from services.common import cur_user
from ui.page_basic import BasicPage
from ui.page_bottleneck import BottleneckPage
from ui.page_compare import ComparePage
from ui.page_crowd import CrowdPage
from ui.page_dashboard import DashboardPage
from ui.page_plan import PlanPage
from ui.page_sim import SimPage
from ui.page_stats import StatsPage
from ui.page_system import SystemPage
from ui.widgets import info, warn
from services.common import BizError


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        u = cur_user()
        self.logout_flag = False
        self.setWindowTitle("校园人群疏散仿真与应急预案评估系统")
        self.resize(1360, 820)
        makers = {
            "首页看板": lambda: DashboardPage(self), "基础数据": BasicPage, "人群登记": CrowdPage,
            "预案管理": PlanPage, "仿真任务": lambda: SimPage(self), "瓶颈分析": lambda: BottleneckPage(self),
            "预案对比": ComparePage, "统计报表": StatsPage, "系统管理": SystemPage,
        }
        self.names = config.MENUS[u["role"]]
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(150)
        self.stack = QStackedWidget()
        self.pages = {}
        for n in self.names:
            self.nav.addItem(n)
            p = makers[n]()
            self.pages[n] = p
            self.stack.addWidget(p)
        self.nav.currentRowChanged.connect(self.switch)

        top = QWidget()
        top.setObjectName("top")
        th = QHBoxLayout(top)
        title = QLabel("校园人群疏散仿真与应急预案评估系统")
        title.setStyleSheet("font-size:17px;font-weight:bold;color:#1f3b63;")
        self.lb_todo = QLabel()
        self.lb_todo.setStyleSheet("color:#c0392b;")
        b_pwd = QPushButton("修改密码")
        b_out = QPushButton("退出登录")
        b_pwd.clicked.connect(self.change_pwd)
        b_out.clicked.connect(self.logout)
        org = f"·{u['org_unit']}" if u.get("org_unit") else ""
        th.addWidget(title)
        th.addStretch()
        th.addWidget(QLabel(f"当前用户：{u['name']}（{u['role']}{org}）"))
        th.addWidget(self.lb_todo)
        th.addWidget(b_pwd)
        th.addWidget(b_out)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.addWidget(self.nav)
        body.addWidget(self.stack)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(top)
        v.addLayout(body)
        self.setCentralWidget(w)
        self.nav.setCurrentRow(0)
        self.refresh_todo()

        # 系统定时器：每分钟检查一次超时任务，顺便刷新待办数
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.on_timer)
        self.timer.start(60 * 1000)

    def switch(self, i):
        if i < 0:
            return
        self.stack.setCurrentIndex(i)
        try:
            self.stack.currentWidget().load()
        except BizError as e:
            warn(self, str(e))

    def open_page(self, name, arg=None):
        if name not in self.pages:
            return
        i = self.names.index(name)
        self.nav.blockSignals(True)
        self.nav.setCurrentRow(i)
        self.nav.blockSignals(False)
        self.stack.setCurrentIndex(i)
        page = self.pages[name]
        if arg and name == "瓶颈分析":
            page.load(arg)
        else:
            page.load()

    def refresh_todo(self):
        items = stats.todo()
        n_over = sum(1 for t in items if t["overdue"])
        self.lb_todo.setText(f"待办({len(items)})" + (f" 超时 {n_over}" if n_over else ""))

    def on_timer(self):
        sim.check_timeouts()
        self.refresh_todo()

    def change_pwd(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("修改密码")
        e1, e2, e3 = QLineEdit(), QLineEdit(), QLineEdit()
        for e in (e1, e2, e3):
            e.setEchoMode(QLineEdit.EchoMode.Password)
        f = QFormLayout(dlg)
        f.addRow("原密码", e1)
        f.addRow("新密码", e2)
        f.addRow("再输一次", e3)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        if dlg.exec():
            if e2.text() != e3.text():
                return warn(self, "两次输入的新密码不一样")
            try:
                users.change_pwd(e1.text(), e2.text())
                info(self, "密码已修改")
            except BizError as e:
                warn(self, str(e))

    def logout(self):
        users.logout()
        self.logout_flag = True
        self.close()
