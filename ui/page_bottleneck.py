# 瓶颈分析：热力图、过程回放、瓶颈标记、结果确认
import os

import numpy as np
from matplotlib.patches import Circle, Rectangle
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel, QSlider, QRadioButton,
                             QGroupBox, QTextEdit, QFileDialog, QSplitter, QButtonGroup)

import config
from services import sim
from services.common import can, BizError
from ui.widgets import (MplCanvas, PagedTable, FlowDialog, AttachDialog, safe, info, ask, opinion, hbox, button,
                        combo)


class BottleneckPage(QWidget):
    BCOLS = [("编号", "code"), ("位置", "area"), ("峰值密度", "peak_density"), ("拥堵时长(s)", "duration"),
             ("等级", "level"), ("状态", "status"), ("标记人", "marker")]

    def __init__(self, main=None):
        super().__init__()
        self.main = main
        self.task = None
        self.data = None
        self.cb_task = QComboBox()
        self.cb_task.setMinimumWidth(420)
        self.canvas = MplCanvas(7, 5.4)
        self.rb_heat = QRadioButton("密度热力图")
        self.rb_pos = QRadioButton("人员位置回放")
        self.rb_heat.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.rb_heat)
        grp.addButton(self.rb_pos)
        self.rb_heat.toggled.connect(lambda: self.draw())
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.valueChanged.connect(lambda v: self.draw())
        self.lb_t = QLabel("0s")
        self.btn_play = button("播放", self.play)
        self.play_timer = QTimer(self)
        self.play_timer.timeout.connect(self.next_frame)

        self.lb_res = QLabel()
        self.lb_res.setWordWrap(True)
        self.lb_res.setStyleSheet("background:#f4f7fb;border:1px solid #d6dbe1;padding:6px;")
        self.btable = PagedTable(self.BCOLS, self.fetch_bn, size=50)
        self.btable.table.itemSelectionChanged.connect(self.on_bn)
        self.rb_yes = QRadioButton("确认为瓶颈")
        self.rb_no = QRadioButton("排除（误报）")
        self.rb_yes.setChecked(True)
        self.cb_level = combo(config.LEVELS)
        self.ed_sug = QTextEdit()
        self.ed_sug.setFixedHeight(70)
        self.ed_sug.setPlaceholderText("整改建议，比如：东门内侧加派 2 名引导员，撤掉门口的展板")
        mark = can("bn.mark")
        conf = can("sim.confirm")
        self.b_mark = [button("保存标记", self.save_mark, True), button("撤回标记", self.unmark),
                       button("提交保卫处确认", self.submit, True), button("撤回提交", self.withdraw)]
        self.b_conf = [button("确认结果", self.confirm, True), button("退回", self.send_back)]
        for b in self.b_mark:
            b.setVisible(mark)
        for b in self.b_conf:
            b.setVisible(conf)
        g = QGroupBox("标记选中的瓶颈点")
        gl = QVBoxLayout(g)
        gl.addLayout(hbox("处理结论", self.rb_yes, self.rb_no))
        gl.addLayout(hbox("风险等级", self.cb_level))
        gl.addWidget(self.ed_sug)
        gl.addLayout(hbox(self.b_mark[0], self.b_mark[1], button("瓶颈附件", self.bn_attach)))
        g.setVisible(mark)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.addWidget(self.lb_res)
        rl.addWidget(QLabel("瓶颈点列表（仿真结束后系统自动识别）"))
        rl.addWidget(self.btable)
        rl.addWidget(g)
        rl.addLayout(hbox(self.b_mark[2], self.b_mark[3], *self.b_conf, button("结果附件", self.sim_attach),
                          button("流转记录", self.flows)))
        tip = QLabel("规则：所有瓶颈点都标记完才能提交确认；保卫处确认后的结果才进入预案对比和统计。")
        tip.setStyleSheet("color:#c0392b")
        tip.setWordWrap(True)
        rl.addWidget(tip)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.addLayout(hbox(self.rb_heat, self.rb_pos, button("导出图片", self.save_img)))
        ll.addWidget(self.canvas)
        ll.addLayout(hbox("回放", self.slider, self.lb_t, self.btn_play, stretch_end=False))
        sp = QSplitter()
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([700, 480])
        lay = QVBoxLayout(self)
        lay.addLayout(hbox("仿真任务", self.cb_task, button("加载", self.load_task, True), button("刷新列表", self.load)))
        lay.addWidget(sp)
        self.cb_task.activated.connect(lambda i: self.load_task())

    def load(self, sid=None):
        cur = sid or self.cb_task.currentData()
        self.cb_task.clear()
        rows = []
        for st in ("已完成", "已退回", "待确认", "已确认"):
            rows += sim.list_tasks(st, size=200)[0]
        rows.sort(key=lambda r: -r["id"])
        for r in rows:
            self.cb_task.addItem(f"{r['task_no']}  {r['building_name']} · {r['plan_name']} V{r['version']}  "
                                 f"[{r['status']}]", r["id"])
        if cur:
            self.cb_task.setCurrentIndex(max(self.cb_task.findData(cur), 0))
        if self.cb_task.count():
            self.load_task()
        else:
            self.lb_res.setText("还没有计算完成的仿真任务")

    @safe
    def load_task(self, *_):
        sid = self.cb_task.currentData()
        if not sid:
            return
        self.task = sim.get_task(sid)
        f = self.task["result_file"]
        if not f or not os.path.exists(f):
            raise BizError("回放数据文件不存在，只能看结果指标")
        with np.load(f) as z:
            self.data = {k: z[k] for k in z.files}
        n = len(self.data["offs"]) - 1
        self.slider.blockSignals(True)
        self.slider.setRange(0, n - 1)
        self.slider.setValue(n - 1)
        self.slider.blockSignals(False)
        r = self.task["res"]
        ex = "、".join(f"{k} {v}" for k, v in r["exit_count"].items())
        allout = f"{r['all_out']} 秒全部疏散完" if r["all_out"] else f"{r['sim_time']:.0f} 秒内没有全部疏散完"
        self.lb_res.setText(
            f"<b>{self.task['task_no']}</b>　{self.task['activity']} · {self.task['plan_name']} V{self.task['version']}"
            f"　状态：<b>{self.task['status']}</b><br>"
            f"总人数 {r['total']}，{r['sim_time']:.0f} 秒内疏散 {r['evacuated']} 人（{r['rate'] * 100:.1f}%），{allout}<br>"
            f"最大局部密度 {r['max_density']} 人/m²，拥堵面积 {r.get('jam_area', 0)} m²，平均速度 {r['avg_speed']} m/s，"
            f"出口均衡度 {r['balance']}<br>各出口疏散人数：{ex}")
        self.btable.go(1)
        self.draw()

    def fetch_bn(self, p, s):
        if not self.task:
            return [], 0
        rows = sim.bottlenecks(self.task["id"])
        return rows[(p - 1) * s:p * s], len(rows)

    def on_bn(self):
        b = self.btable.current()
        if not b:
            return
        self.rb_yes.setChecked(b["status"] != "已排除")
        self.rb_no.setChecked(b["status"] == "已排除")
        self.cb_level.setCurrentIndex(max(self.cb_level.findData(b["level"]), 0))
        self.ed_sug.setPlainText(b["suggestion"] or "")
        self.draw()

    def draw(self):
        fig = self.canvas.fig
        fig.clear()
        ax = fig.add_subplot(111)
        if not self.data:
            self.canvas.draw()
            return
        d = self.data
        cell = float(d["cell"])
        ny, nx = d["walk"].shape
        ext = [0, nx * cell, 0, ny * cell]
        i = self.slider.value()
        if self.rb_heat.isChecked():
            img = np.where(d["walk"], d["dens_avg"], np.nan)
            im = ax.imshow(img, origin="lower", cmap="YlOrRd", extent=ext, vmin=0, vmax=max(3, np.nanmax(img)))
            cb = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
            cb.set_label("平均局部密度（人/m²）")
            ax.set_title("仿真全过程平均密度热力图")
        else:
            ax.add_patch(Rectangle((cell, cell), (nx - 2) * cell, (ny - 2) * cell, fc="#fafafa", ec="#555"))
            pts = d["pos"][d["offs"][i]:d["offs"][i + 1]]
            ax.scatter((pts[:, 0] + 0.5) * cell, (pts[:, 1] + 0.5) * cell, s=2, c="#1f4e9c")
            ax.set_title(f"第 {i} 秒  场内还剩 {len(pts)} 人")
            ax.set_xlim(ext[0], ext[1])
            ax.set_ylim(ext[2], ext[3])
            ax.set_aspect("equal")
        self.lb_t.setText(f"{i}s")
        ys, xs = np.nonzero(d["exit_map"] >= 0)
        ax.scatter((xs + 0.5) * cell, (ys + 0.5) * cell, marker="s", s=10, c="#1f77b4")
        sel = self.btable.current()
        for b in sim.bottlenecks(self.task["id"]):
            color = {"高": "#c0392b", "中": "#e67e22", "低": "#2980b9"}[b["level"]]
            lw = 2.5 if sel and sel["id"] == b["id"] else 1.2
            ls = ":" if b["status"] == "已排除" else "-"
            r = max(1.2, (b["cells"] ** 0.5) * cell * 0.6)
            ax.add_patch(Circle((b["x"], b["y"]), min(r, 6), fill=False, ec=color, lw=lw, ls=ls))
            ax.text(b["x"], b["y"] + min(r, 6) + 0.8, b["code"], ha="center", fontsize=8, color=color,
                    fontweight="bold")
        ax.set_xlabel("x（米）")
        ax.set_ylabel("y（米）")
        self.canvas.draw()

    def play(self, *_):
        if self.play_timer.isActive():
            self.play_timer.stop()
            self.btn_play.setText("播放")
        else:
            self.rb_pos.setChecked(True)
            if self.slider.value() >= self.slider.maximum():
                self.slider.setValue(0)
            self.play_timer.start(250)
            self.btn_play.setText("暂停")

    def next_frame(self):
        if self.slider.value() >= self.slider.maximum():
            self.play()
            return
        self.slider.setValue(self.slider.value() + 1)

    def _need_task(self):
        if not self.task:
            raise BizError("请先加载一个仿真任务")
        return self.task

    @safe
    def save_mark(self, *_):
        self._need_task()
        b = self.btable.current()
        if not b:
            return info(self, "请先在列表里选一个瓶颈点")
        sim.mark_bottleneck(b["id"], self.rb_yes.isChecked(), self.cb_level.currentData(),
                            self.ed_sug.toPlainText().strip())
        row = self.btable.table.currentRow()
        self.btable.reload()
        if row + 1 < self.btable.table.rowCount():
            self.btable.table.selectRow(row + 1)
        self.draw()

    @safe
    def unmark(self, *_):
        b = self.btable.current()
        if b:
            sim.unmark_bottleneck(b["id"])
            self.btable.reload()

    @safe
    def submit(self, *_):
        t = self._need_task()
        sim.submit_confirm(t["id"])
        info(self, "已提交，等待保卫处确认")
        self.reload_task()

    @safe
    def withdraw(self, *_):
        t = self._need_task()
        if ask(self, "撤回后可以重新修改标记，确定吗？"):
            sim.withdraw_confirm(t["id"])
            self.reload_task()

    @safe
    def confirm(self, *_):
        t = self._need_task()
        op = opinion(self, "确认演练结果")
        if op:
            sim.confirm_result(t["id"], True, op)
            self.reload_task()

    @safe
    def send_back(self, *_):
        t = self._need_task()
        op = opinion(self, "退回原因")
        if op:
            sim.confirm_result(t["id"], False, op)
            self.reload_task()

    def reload_task(self):
        self.load(self.task["id"])
        if self.main:
            self.main.refresh_todo()

    def bn_attach(self, *_):
        b = self.btable.current()
        if b:
            AttachDialog("瓶颈", b["id"], can("bn.mark"), self).exec()

    def sim_attach(self, *_):
        if self.task:
            AttachDialog("仿真", self.task["id"], can("sim.confirm") or can("bn.mark"), self).exec()

    def flows(self, *_):
        if self.task:
            FlowDialog("仿真", self.task["id"], self.task["task_no"], self).exec()

    def save_img(self, *_):
        if not self.task:
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出图片", f"{self.task['task_no']}.png", "PNG 图片 (*.png)")
        if path:
            self.canvas.fig.savefig(path, dpi=150)
            info(self, "已保存")
