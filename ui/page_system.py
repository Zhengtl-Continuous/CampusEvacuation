# 系统管理：用户、审计日志、系统参数
from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QTabWidget, QLineEdit, QDateEdit, QFormLayout, QLabel,
                             QGroupBox)

import config
from services import users
from services.common import all_params, set_param
from ui.widgets import PagedTable, FormDialog, safe, info, ask, hbox, button, combo, export_table

PARAM_NAMES = {
    "sim_duration": "默认仿真时长（秒）", "sim_dt": "时间步长（秒）", "sim_cell": "网格尺寸（米）",
    "sim_workers": "并行进程数", "sim_timeout": "仿真超时上限（秒）", "max_retry": "失败最多重试次数",
    "todo_overdue_hours": "待办超时提醒（小时）", "bn_density": "拥堵密度阈值（人/m²）",
    "bn_min_time": "拥堵持续多久算瓶颈（秒）", "bn_high_density": "高风险峰值密度（人/m²）",
    "bn_high_time": "高风险持续时间（秒）", "bn_mid_density": "中风险峰值密度（人/m²）",
    "w_rate": "对比权重：疏散率", "w_density": "对比权重：拥堵面积", "w_bottleneck": "对比权重：瓶颈数量",
    "w_balance": "对比权重：出口均衡度",
}


class UserTab(QWidget):
    COLS = [("账号", "username"), ("姓名", "name"), ("角色", "role"), ("所属单位", "org_unit"),
            ("状态", "status"), ("创建时间", "created_at")]

    def __init__(self):
        super().__init__()
        self.ed_kw = QLineEdit()
        self.cb_role = combo(config.ROLES, with_all=True)
        self.table = PagedTable(self.COLS, lambda p, s: users.list_users(self.ed_kw.text().strip(),
                                                                         self.cb_role.currentData(), p, s))
        lay = QVBoxLayout(self)
        lay.addLayout(hbox("关键字", self.ed_kw, "角色", self.cb_role, button("查询", lambda: self.table.go(1), True)))
        lay.addLayout(hbox(button("新增", self.add, True), button("编辑", self.edit), button("停用/启用", self.toggle),
                           button("重置密码", self.reset)))
        lay.addWidget(self.table)

    def load(self):
        self.table.reload()

    def form(self, d=None):
        return FormDialog("用户", [("username", "账号（工号/学号）", "text", None), ("name", "姓名", "text", None),
                                 ("role", "角色", "combo", config.ROLES), ("org_unit", "所属单位", "text", None)], d, self)

    @safe
    def add(self, *_):
        dlg = self.form()
        if dlg.exec():
            users.save_user(dlg.values())
            info(self, "已创建，初始密码 123456")
            self.load()

    @safe
    def edit(self, *_):
        r = self.table.current()
        if r:
            dlg = self.form(r)
            if dlg.exec():
                users.save_user(dlg.values(), r["id"])
                self.load()

    @safe
    def toggle(self, *_):
        r = self.table.current()
        if r and ask(self, f"确定{'停用' if r['status'] == '启用' else '启用'}账号 {r['username']} 吗？"):
            users.toggle_user(r["id"])
            self.load()

    @safe
    def reset(self, *_):
        r = self.table.current()
        if r and ask(self, f"把 {r['username']} 的密码重置为 123456？"):
            users.reset_pwd(r["id"])
            info(self, "已重置")


class AuditTab(QWidget):
    COLS = [("时间", "created_at"), ("账号", "username"), ("角色", "role"), ("操作", "action"),
            ("对象", "target"), ("结果", "result"), ("说明", "detail")]

    def __init__(self):
        super().__init__()
        self.ed_kw = QLineEdit()
        self.ed_kw.setPlaceholderText("账号/操作/对象")
        self.cb_res = combo(["成功", "失败"], with_all=True)
        self.d1 = QDateEdit(QDate.currentDate().addDays(-30))
        self.d2 = QDateEdit(QDate.currentDate())
        for d in (self.d1, self.d2):
            d.setCalendarPopup(True)
            d.setDisplayFormat("yyyy-MM-dd")
        self.table = PagedTable(self.COLS, self.fetch)
        lay = QVBoxLayout(self)
        lay.addLayout(hbox("关键字", self.ed_kw, "结果", self.cb_res, "时间", self.d1, "至", self.d2,
                           button("查询", lambda: self.table.go(1), True), button("导出Excel", self.export)))
        lay.addWidget(self.table)
        lay.addWidget(QLabel("审计日志只能查询和导出，不能修改或删除。"))

    def fetch(self, p, s):
        return users.list_audit(self.ed_kw.text().strip(), self.cb_res.currentData(),
                                self.d1.date().toString("yyyy-MM-dd"), self.d2.date().toString("yyyy-MM-dd"), p, s)

    def load(self):
        self.table.reload()

    @safe
    def export(self, *_):
        export_table(self, self.table.headers(), self.table.all_rows(), "审计日志")


class ParamTab(QWidget):
    def __init__(self):
        super().__init__()
        self.eds = {}
        form = QFormLayout()
        for k, name in PARAM_NAMES.items():
            self.eds[k] = QLineEdit()
            form.addRow(name + "：", self.eds[k])
        g = QGroupBox("系统参数")
        g.setLayout(form)
        lay = QVBoxLayout(self)
        lay.addWidget(g)
        lay.addLayout(hbox(button("保存", self.save, True), button("恢复默认", self.default)))
        lay.addStretch()

    def load(self):
        for k, v in all_params().items():
            if k in self.eds:
                self.eds[k].setText(str(v))

    @safe
    def save(self, *_):
        vals = {}
        for k, ed in self.eds.items():
            try:
                vals[k] = float(ed.text())
            except ValueError:
                return info(self, f"{PARAM_NAMES[k]} 要填数字")
        if abs(vals["w_rate"] + vals["w_density"] + vals["w_bottleneck"] + vals["w_balance"] - 1) > 0.001:
            return info(self, "四个对比权重加起来要等于 1")
        cur = all_params()
        for k, v in vals.items():
            if float(cur[k]) != v:
                set_param(k, v)
        info(self, "已保存")

    @safe
    def default(self, *_):
        if ask(self, "恢复成默认参数？"):
            for k, v in config.DEFAULT_PARAMS.items():
                set_param(k, v)
            self.load()


class SystemPage(QWidget):
    def __init__(self):
        super().__init__()
        self.tabs = QTabWidget()
        for w, name in ((UserTab(), "用户管理"), (AuditTab(), "审计日志"), (ParamTab(), "系统参数")):
            self.tabs.addTab(w, name)
        self.tabs.currentChanged.connect(lambda i: self.load())
        QVBoxLayout(self).addWidget(self.tabs)

    def load(self):
        self.tabs.currentWidget().load()
