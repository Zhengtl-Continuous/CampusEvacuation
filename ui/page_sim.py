# 仿真任务：设置参数、多预案并行、看进度、重试/取消
import json
import uuid

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QFormLayout, QComboBox, QListWidget,
                             QListWidgetItem, QDoubleSpinBox, QSpinBox, QPushButton, QLabel, QProgressBar,
                             QGridLayout, QScrollArea)

from services import basic, plan, sim
from services.common import can, param, set_param
from services.runner import runner
from ui.widgets import PagedTable, FlowDialog, safe, info, ask, hbox, button, combo

STATUS = ["排队中", "运行中", "已完成", "待确认", "已确认", "已退回", "失败", "超时", "已取消"]


class SimPage(QWidget):
    COLS = [("任务号", "task_no"), ("预案", lambda r: f"{r['plan_name']} V{r['version']}"),
            ("活动", "activity"), ("状态", "status"),
            ("60s疏散率", lambda r: f"{r['res']['rate'] * 100:.1f}%" if r.get("res") else ""),
            ("计算耗时", lambda r: f"{r['cost']}s" if r["cost"] else ""), ("重试", "retries"),
            ("发起人", "creator"), ("创建时间", "created_at"), ("说明", lambda r: r["error"] or "")]

    def __init__(self, main=None):
        super().__init__()
        self.main = main
        self.batch_ids = []
        # 左边：设置
        self.cb_b = QComboBox()
        self.cb_c = QComboBox()
        self.lst_plan = QListWidget()
        self.lst_plan.setFixedHeight(130)
        self.sp_dur = QDoubleSpinBox()
        self.sp_dur.setRange(10, 600)
        self.sp_dur.setSuffix(" 秒")
        self.sp_dt = QDoubleSpinBox()
        self.sp_dt.setRange(0.1, 1)
        self.sp_dt.setSingleStep(0.1)
        self.sp_dt.setSuffix(" 秒")
        self.sp_cell = QDoubleSpinBox()
        self.sp_cell.setRange(0.3, 1)
        self.sp_cell.setSingleStep(0.1)
        self.sp_cell.setSuffix(" 米")
        self.sp_workers = QSpinBox()
        self.sp_workers.setRange(1, 8)
        self.lb_timeout = QLabel()
        self.btn_start = QPushButton("开始仿真")
        self.btn_start.setProperty("primary", True)
        self.btn_start.clicked.connect(self.start)
        self.btn_start.setEnabled(can("sim.run"))
        form = QFormLayout()
        form.addRow("建筑：", self.cb_b)
        form.addRow("活动人群：", self.cb_c)
        form.addRow(QLabel("选择预案（可多选，只列出已发布的）："))
        form.addRow(self.lst_plan)
        form.addRow("仿真时长：", self.sp_dur)
        form.addRow("时间步长：", self.sp_dt)
        form.addRow("网格尺寸：", self.sp_cell)
        form.addRow("并行进程：", self.sp_workers)
        form.addRow("超时上限：", self.lb_timeout)
        tip = QLabel("模型：社会力 + 元胞自动机。每个预案单独一个任务，多个任务用多进程同时计算。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#777")
        self.btn_start.setFixedHeight(34)
        g1 = QGroupBox("仿真设置")
        l1 = QVBoxLayout(g1)
        l1.addLayout(form)
        l1.addWidget(tip)
        l1.addWidget(self.btn_start)
        l1.addStretch()
        g1.setFixedWidth(360)

        # 右上：进度
        self.prog_box = QWidget()
        self.prog_lay = QGridLayout(self.prog_box)
        self.prog_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.bars = {}
        self.last = {}
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(self.prog_box)
        g2 = QGroupBox("运行进度（子进程通过共享队列回传，界面不会卡住）")
        l2 = QVBoxLayout(g2)
        l2.addWidget(sc)
        g2.setFixedHeight(220)

        # 右下：任务记录
        self.cb_status = combo(STATUS, with_all=True)
        self.table = PagedTable(self.COLS, self.fetch)
        g3 = QGroupBox("仿真任务记录")
        l3 = QVBoxLayout(g3)
        l3.addLayout(hbox("状态", self.cb_status, button("查询", lambda: self.table.go(1), True),
                          button("重试", self.retry), button("取消/撤回", self.cancel),
                          button("查看结果", self.view), button("流转记录", self.flows)))
        l3.addWidget(self.table)

        right = QVBoxLayout()
        right.addWidget(g2)
        right.addWidget(g3)
        lay = QHBoxLayout(self)
        lay.addWidget(g1)
        lay.addLayout(right)

        self.cb_b.currentIndexChanged.connect(self.fill_crowds)
        self.cb_c.currentIndexChanged.connect(self.fill_plans)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(500)

    def load(self):
        self.sp_dur.setValue(param("sim_duration"))
        self.sp_dt.setValue(param("sim_dt"))
        self.sp_cell.setValue(param("sim_cell"))
        self.sp_workers.setValue(int(param("sim_workers")))
        self.lb_timeout.setText(f"{param('sim_timeout'):.0f} 秒（管理员可在系统参数里改）")
        cur = self.cb_b.currentData()
        self.cb_b.blockSignals(True)
        self.cb_b.clear()
        for b in basic.building_options():
            self.cb_b.addItem(b["name"], b["id"])
        self.cb_b.setCurrentIndex(max(self.cb_b.findData(cur), 0))
        self.cb_b.blockSignals(False)
        self.fill_crowds()
        self.table.reload()

    def fill_crowds(self):
        self.cb_c.clear()
        for c in basic.crowd_options(self.cb_b.currentData()):
            self.cb_c.addItem(f"{c['activity']}（{c['people']} 人，{c['distribution']}）", c["id"])
        self.fill_plans()

    def fill_plans(self):
        self.lst_plan.clear()
        cid = self.cb_c.currentData()
        if not cid:
            return
        for p in plan.published_plans(cid):
            it = QListWidgetItem(f"{p['name']} V{p['version']}")
            it.setToolTip(f"{p['plan_no']}，{p['strategy']}，响应延迟 {p['delay']:g} 秒")
            it.setData(Qt.ItemDataRole.UserRole, p["id"])
            it.setCheckState(Qt.CheckState.Checked)
            self.lst_plan.addItem(it)

    def fetch(self, p, s):
        rows, total = sim.list_tasks(self.cb_status.currentData(), page_no=p, size=s)
        for r in rows:
            r["res"] = json.loads(r["result"]) if r["result"] else None
        return rows, total

    @safe
    def start(self, *_):
        cid = self.cb_c.currentData()
        if not cid:
            return info(self, "请先选择活动人群")
        pids = []
        for i in range(self.lst_plan.count()):
            it = self.lst_plan.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                pids.append(it.data(Qt.ItemDataRole.UserRole))
        if not pids:
            return info(self, "至少勾选一个预案")
        # 先把按钮置灰，防止连点
        self.btn_start.setEnabled(False)
        try:
            if int(param("sim_workers")) != self.sp_workers.value() and can("param.edit"):
                set_param("sim_workers", self.sp_workers.value())
            token = uuid.uuid4().hex
            ids = sim.create_batch(cid, pids, {"duration": self.sp_dur.value(), "dt": self.sp_dt.value(),
                                               "cell": self.sp_cell.value()}, token)
            runner.submit(ids)
            self.batch_ids = ids
            self.make_bars(ids)
            self.table.go(1)
        finally:
            QTimer.singleShot(1500, lambda: self.btn_start.setEnabled(can("sim.run")))

    def make_bars(self, ids):
        while self.prog_lay.count():
            w = self.prog_lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.bars = {}
        for i, sid in enumerate(ids):
            s = sim.get_task(sid)
            lb = QLabel(f"{s['task_no']}  {s['plan_name']} V{s['version']}")
            bar = QProgressBar()
            bar.setRange(0, 1000)
            st = QLabel("排队中")
            st.setStyleSheet("color:#666")
            self.prog_lay.addWidget(lb, i * 2, 0)
            self.prog_lay.addWidget(st, i * 2, 1)
            self.prog_lay.addWidget(bar, i * 2 + 1, 0, 1, 2)
            self.bars[sid] = (bar, st, s["duration"])

    def tick(self):
        prog = runner.poll()
        changed = False
        for sid, (bar, st, dur) in self.bars.items():
            s = sim.get_task(sid)
            if s["status"] != self.last.get(sid):
                self.last[sid] = s["status"]
                changed = True
            if s["status"] == "运行中" and sid in prog:
                t, ev, tot = prog[sid]
                bar.setValue(int(1000 * min(t / dur, 1)))
                st.setText(f"运行中  {t:.0f}s / {dur:.0f}s  已疏散 {ev} 人")
            elif s["res"] and s["status"] != "排队中":
                bar.setValue(1000)
                st.setText(f"{s['status']}  计算用时 {s['cost']}s，{s['duration']:.0f}s 内疏散 {s['res']['evacuated']} 人")
            elif s["status"] not in ("排队中", "运行中"):
                st.setText(s["status"] + ("：" + s["error"] if s["error"] else ""))
        if changed:
            self.table.reload()
            if self.main:
                self.main.refresh_todo()

    @safe
    def retry(self, *_):
        r = self.table.current()
        if not r:
            return info(self, "请先选中一个任务")
        sim.retry_task(r["id"])
        runner.submit([r["id"]])
        self.make_bars([r["id"]])
        self.table.reload()

    @safe
    def cancel(self, *_):
        r = self.table.current()
        if not r:
            return info(self, "请先选中一个任务")
        if ask(self, f"确定取消任务 {r['task_no']} 吗？"):
            runner.cancel(r["id"])
            self.table.reload()

    def view(self, *_):
        r = self.table.current()
        if r and self.main:
            self.main.open_page("瓶颈分析", r["id"])

    def flows(self, *_):
        r = self.table.current()
        if r:
            FlowDialog("仿真", r["id"], r["task_no"], self).exec()
