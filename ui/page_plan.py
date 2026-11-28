# 疏散预案
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QDialog, QFormLayout, QComboBox,
                             QDoubleSpinBox, QTableWidget, QTableWidgetItem, QSpinBox, QTextEdit,
                             QDialogButtonBox, QTextBrowser, QSplitter, QLabel, QHeaderView)

import config
from db import q
from services import basic, plan
from services.common import can, flow_list
from ui.widgets import (PagedTable, FlowDialog, AttachDialog, safe, info, warn, ask, opinion, hbox, button, combo,
                        export_table, print_table)

STATUS = ["草稿", "待审核", "已发布", "已驳回", "历史版本", "已停用"]


class PlanDialog(QDialog):
    def __init__(self, data=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("疏散预案")
        self.resize(560, 560)
        data = data or {}
        self.ed_name = QLineEdit(data.get("name", ""))
        self.cb_crowd = QComboBox()
        for c in basic.crowd_options():
            self.cb_crowd.addItem(f"{c['activity']} · {c['building_name']} · {c['people']} 人", c["id"])
        if data.get("crowd_id"):
            self.cb_crowd.setCurrentIndex(max(self.cb_crowd.findData(data["crowd_id"]), 0))
        self.cb_strat = combo(config.STRATEGIES)
        if data.get("strategy"):
            self.cb_strat.setCurrentIndex(self.cb_strat.findData(data["strategy"]))
        self.sp_delay = QDoubleSpinBox()
        self.sp_delay.setRange(0, 120)
        self.sp_delay.setSuffix(" 秒")
        self.sp_delay.setValue(float(data.get("delay", 3)))
        self.sp_delay.setToolTip("广播通知后到人开始往外走的反应时间，人与人之间在 0~这个值之间随机。"
                                 "值大一些就相当于错峰疏散")
        self.tb = QTableWidget(0, 4)
        self.tb.setHorizontalHeaderLabels(["开放", "出口", "额定容量", "分配人数"])
        self.tb.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.ed_remark = QTextEdit(data.get("remark") or "")
        self.ed_remark.setFixedHeight(60)
        self.lb_tip = QLabel()
        self.lb_tip.setStyleSheet("color:#666")
        self.exits = []
        self.people = 0
        self.opened = set(data.get("open_exits") or [])
        self.alloc = data.get("allocation") or {}
        self.cb_crowd.currentIndexChanged.connect(self.fill_exits)
        self.cb_strat.currentIndexChanged.connect(self.on_strat)
        form = QFormLayout()
        form.addRow("预案名称：", self.ed_name)
        form.addRow("对应活动：", self.cb_crowd)
        form.addRow("引导策略：", self.cb_strat)
        form.addRow("响应延迟：", self.sp_delay)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(QLabel("出口设置（勾选要开放的出口；“指定分配”时填写每个出口分配多少人）："))
        lay.addWidget(self.tb)
        lay.addWidget(self.lb_tip)
        lay.addWidget(QLabel("说明："))
        lay.addWidget(self.ed_remark)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        if data.get("id"):
            self.cb_crowd.setEnabled(False)
        self.fill_exits()

    def fill_exits(self):
        cid = self.cb_crowd.currentData()
        self.tb.setRowCount(0)
        if not cid:
            self.lb_tip.setText("没有已登记的活动，请先登记人群并等保卫处审核通过")
            return
        c = [x for x in basic.crowd_options() if x["id"] == cid][0]
        self.people = c["people"]
        self.exits = basic.exits_of(c["building_id"])
        self.tb.setRowCount(len(self.exits))
        first = not self.opened
        for i, e in enumerate(self.exits):
            it = QTableWidgetItem()
            it.setCheckState(Qt.CheckState.Checked if (first or e["id"] in self.opened) else Qt.CheckState.Unchecked)
            self.tb.setItem(i, 0, it)
            self.tb.setItem(i, 1, QTableWidgetItem(f"{e['name']}（{e['side']}墙，宽 {e['width']} m）"))
            self.tb.setItem(i, 2, QTableWidgetItem(str(e["capacity"])))
            sp = QSpinBox()
            sp.setRange(0, 100000)
            sp.setValue(int(self.alloc.get(str(e["id"]), 0)))
            self.tb.setCellWidget(i, 3, sp)
        self.on_strat()

    def on_strat(self):
        manual = self.cb_strat.currentData() == "指定分配"
        for i in range(self.tb.rowCount()):
            w = self.tb.cellWidget(i, 3)
            if w:
                w.setEnabled(manual)
        tips = {"就近出口": "每个人往离自己最近的开放出口走。",
                "按容量分流": "按各出口额定容量的比例分配人数，离得近的人优先分到该出口。",
                "指定分配": "手动指定每个出口走多少人，合计要等于登记人数，且不能超过出口额定容量。"}
        self.lb_tip.setText(f"登记人数 {self.people} 人。" + tips[self.cb_strat.currentData()])

    def values(self):
        opened, alloc = [], {}
        for i, e in enumerate(self.exits):
            if self.tb.item(i, 0).checkState() == Qt.CheckState.Checked:
                opened.append(e["id"])
                alloc[str(e["id"])] = self.tb.cellWidget(i, 3).value()
        return {"name": self.ed_name.text().strip(), "crowd_id": self.cb_crowd.currentData(),
                "strategy": self.cb_strat.currentData(), "delay": self.sp_delay.value(),
                "open_exits": opened, "allocation": alloc, "remark": self.ed_remark.toPlainText().strip()}


class PlanPage(QWidget):
    COLS = [("预案编号", "plan_no"), ("预案名称", "name"), ("版本", lambda r: f"V{r['version']}"),
            ("对应活动", "activity"), ("建筑", "building_name"), ("引导策略", "strategy"),
            ("状态", "status"), ("编制人", "creator"), ("更新时间", "updated_at")]

    def __init__(self):
        super().__init__()
        self.cb_b = combo([])
        self.cb_status = combo(STATUS, with_all=True)
        self.ed_kw = QLineEdit()
        self.ed_kw.setPlaceholderText("预案名称或编号")
        self.table = PagedTable(self.COLS, self.fetch)
        self.detail = QTextBrowser()
        ed = can("plan.edit")
        aud = can("plan.audit")
        b_ed = [button("新增预案", self.add, True), button("编辑", self.edit), button("修订(新版本)", self.revise),
                button("提交审核", self.submit), button("撤回", self.withdraw)]
        b_aud = [button("审核通过并发布", self.approve, True), button("驳回", self.reject), button("停用", self.disable)]
        for b in b_ed:
            b.setVisible(ed)
        for b in b_aud:
            b.setVisible(aud)
        common = [button("附件", self.attach), button("流转记录", self.flows), button("导出Excel", self.export),
                  button("打印", self.print_)]
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.table)
        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(self.detail)
        sp.setSizes([760, 420])
        lay = QVBoxLayout(self)
        lay.addLayout(hbox("建筑", self.cb_b, "状态", self.cb_status, "关键字", self.ed_kw,
                           button("查询", lambda: self.table.go(1), True)))
        lay.addLayout(hbox(*(b_ed + b_aud + common)))
        lay.addWidget(sp)
        self.table.table.itemSelectionChanged.connect(self.show_detail)
        self.table.table.doubleClicked.connect(self.edit)

    def load(self):
        cur = self.cb_b.currentData()
        self.cb_b.clear()
        self.cb_b.addItem("全部", None)
        for b in basic.building_options(False):
            self.cb_b.addItem(b["name"], b["id"])
        self.cb_b.setCurrentIndex(max(self.cb_b.findData(cur), 0))
        self.table.reload()
        self.detail.clear()

    def fetch(self, p, s):
        return plan.list_plans(self.cb_b.currentData(), self.cb_status.currentData(), self.ed_kw.text().strip(), p, s)

    def sel(self):
        r = self.table.current()
        if not r:
            info(self, "请先选中一个预案")
        return r

    def show_detail(self):
        r = self.table.current()
        if not r:
            return
        p = plan.get_plan(r["id"])
        names = {e["id"]: e for e in basic.exits_of(p["building_id"], only_enabled=False)}
        ex = []
        for x in p["open_exits"]:
            e = names.get(x)
            if e:
                extra = f"，分配 {p['allocation'].get(str(x), 0)} 人" if p["strategy"] == "指定分配" else ""
                ex.append(f"{e['name']}（容量 {e['capacity']}{extra}）")
        vers = q("SELECT version, status, updated_at FROM plan WHERE plan_no=? ORDER BY version DESC", (p["plan_no"],))
        html = [f"<h3>{p['plan_no']} {p['name']}  V{p['version']}</h3>",
                f"<p>状态：<b>{p['status']}</b><br>对应活动：{r['activity']}（{r['people']} 人）<br>"
                f"建筑：{r['building_name']}<br>引导策略：{p['strategy']}<br>响应延迟：{p['delay']} 秒<br>"
                f"开放出口：{'、'.join(ex)}<br>说明：{p['remark'] or '无'}</p>",
                "<h4>版本历史</h4><ul>"]
        html += [f"<li>V{v['version']}　{v['status']}　{v['updated_at']}</li>" for v in vers]
        html.append("</ul><h4>流转记录</h4><ul>")
        for f in flow_list("预案", p["id"])[:8]:
            html.append(f"<li>{f['created_at']}　{f['operator']}<br><b>{f['action']}</b>"
                        f"{'　意见：' + f['opinion'] if f['opinion'] else ''}</li>")
        html.append("</ul>")
        self.detail.setHtml("".join(html))

    @safe
    def add(self, *_):
        dlg = PlanDialog(parent=self)
        if dlg.exec():
            plan.save_plan(dlg.values())
            self.table.reload()

    @safe
    def edit(self, *_):
        r = self.table.current()
        if not r or not can("plan.edit"):
            return
        if r["status"] not in ("草稿", "已驳回"):
            return info(self, f"当前状态是“{r['status']}”，不能直接修改。已发布的请点“修订”生成新版本")
        dlg = PlanDialog(plan.get_plan(r["id"]), self)
        if dlg.exec():
            plan.save_plan(dlg.values(), r["id"], r["row_ver"])
            self.table.reload()
            self.show_detail()

    @safe
    def revise(self, *_):
        r = self.sel()
        if r and ask(self, f"根据 V{r['version']} 生成一个新版本草稿吗？新版本发布之前，当前版本仍然有效。"):
            plan.revise_plan(r["id"])
            self.table.reload()

    @safe
    def submit(self, *_):
        r = self.sel()
        if r:
            plan.submit_plan(r["id"], r["row_ver"])
            info(self, "已提交，等待保卫处审核")
            self.table.reload()

    @safe
    def withdraw(self, *_):
        r = self.sel()
        if r and ask(self, "确定撤回吗？"):
            plan.withdraw_plan(r["id"])
            self.table.reload()

    @safe
    def approve(self, *_):
        r = self.sel()
        if r:
            op = opinion(self, "审核通过并发布", need=False)
            if op is not None:
                plan.audit_plan(r["id"], True, op or "同意发布", r["row_ver"])
                self.table.reload()

    @safe
    def reject(self, *_):
        r = self.sel()
        if r:
            op = opinion(self, "驳回")
            if op:
                plan.audit_plan(r["id"], False, op, r["row_ver"])
                self.table.reload()

    @safe
    def disable(self, *_):
        r = self.sel()
        if r and ask(self, "停用后这个预案不能再用来仿真，确定吗？"):
            plan.disable_plan(r["id"])
            self.table.reload()

    def attach(self, *_):
        r = self.sel()
        if r:
            AttachDialog("预案", r["id"], can("plan.edit") or can("plan.audit"), self).exec()

    def flows(self, *_):
        r = self.sel()
        if r:
            FlowDialog("预案", r["id"], f"{r['name']} V{r['version']}", self).exec()

    @safe
    def export(self, *_):
        export_table(self, self.table.headers(), self.table.all_rows(), "疏散预案")

    @safe
    def print_(self, *_):
        print_table(self, self.table.headers(), self.table.all_rows(), "疏散预案")
