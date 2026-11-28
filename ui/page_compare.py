# 预案对比
import numpy as np
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel, QTableWidget,
                             QTableWidgetItem, QHeaderView, QAbstractItemView)

from services import basic, sim
from ui.widgets import MplCanvas, safe, info, hbox, button, export_table, print_table

COLORS = ["#2f6fd6", "#2e8b57", "#e08a2c", "#8e44ad", "#c0392b", "#16a085"]
HEAD = ["排名", "预案", "引导策略", "疏散人数", "疏散率", "最大密度(人/m²)", "拥堵面积(m²)", "平均速度(m/s)",
        "瓶颈 高/中/低", "出口均衡度", "综合得分"]


class ComparePage(QWidget):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.cb_b = QComboBox()
        self.cb_c = QComboBox()
        self.cb_c.setMinimumWidth(260)
        self.cv1 = MplCanvas(5.5, 3.6)
        self.cv2 = MplCanvas(5.5, 3.6)
        self.tb = QTableWidget(0, len(HEAD))
        self.tb.setHorizontalHeaderLabels(HEAD)
        self.tb.verticalHeader().setVisible(False)
        self.tb.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tb.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.tb.horizontalHeader().setStretchLastSection(True)
        self.tb.setMaximumHeight(200)
        self.lb = QLabel()
        self.lb.setWordWrap(True)
        self.lb.setStyleSheet("background:#eef8f1;border:1px solid #b7dfc3;padding:8px;")
        note = QLabel("说明：只有保卫处“已确认”的仿真结果才参与对比，每个预案取最近一次确认的结果。综合得分是把几个预案的"
                      "疏散率、拥堵面积、瓶颈数量、出口均衡度分别在最好和最差之间归一化后加权（权重在系统参数里配置）。")
        note.setWordWrap(True)
        note.setStyleSheet("color:#777")
        lay = QVBoxLayout(self)
        lay.addLayout(hbox("建筑", self.cb_b, "活动", self.cb_c, button("开始对比", self.run, True),
                           button("导出对比报告", self.export), button("打印", self.print_)))
        h = QHBoxLayout()
        h.addWidget(self.cv1)
        h.addWidget(self.cv2)
        lay.addLayout(h)
        lay.addWidget(self.tb)
        lay.addWidget(self.lb)
        lay.addWidget(note)
        self.cb_b.currentIndexChanged.connect(self.fill_crowds)

    def load(self):
        cur = self.cb_b.currentData()
        self.cb_b.blockSignals(True)
        self.cb_b.clear()
        for b in basic.building_options():
            self.cb_b.addItem(b["name"], b["id"])
        self.cb_b.setCurrentIndex(max(self.cb_b.findData(cur), 0))
        self.cb_b.blockSignals(False)
        self.fill_crowds()

    def fill_crowds(self):
        self.cb_c.clear()
        for c in basic.crowd_options(self.cb_b.currentData()):
            self.cb_c.addItem(f"{c['activity']}（{c['people']} 人）", c["id"])

    @safe
    def run(self, *_):
        cid = self.cb_c.currentData()
        if not cid:
            return info(self, "请先选择活动")
        self.rows = sim.compare(cid)
        if len(self.rows) < 2:
            self.rows = []
            self.draw()
            return info(self, "至少需要两个预案有“已确认”的仿真结果才能对比")
        self.draw()

    def draw(self):
        rows = self.rows
        f1, f2 = self.cv1.fig, self.cv2.fig
        f1.clear()
        f2.clear()
        self.tb.setRowCount(len(rows))
        if not rows:
            self.lb.setText("")
            self.cv1.draw()
            self.cv2.draw()
            return
        ax = f1.add_subplot(111)
        for i, r in enumerate(rows):
            ax.plot(range(len(r["curve"])), r["curve"], color=COLORS[i % 6], label=r["plan"], lw=1.8)
        ax.set_xlabel("时间（秒）")
        ax.set_ylabel("累计疏散人数")
        ax.set_title("累计疏散人数随时间变化")
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)

        bx = f2.add_subplot(111)
        names = ["疏散率(%)", "拥堵面积(×10m²)", "瓶颈数", "均衡度(×100)"]
        x = np.arange(len(names))
        w = 0.8 / len(rows)
        for i, r in enumerate(rows):
            v = [r["rate"] * 100, r["jam_area"] / 10, r["high"] + r["mid"] + r["low"], r["balance"] * 100]
            bx.bar(x + (i - (len(rows) - 1) / 2) * w, v, w, color=COLORS[i % 6], label=r["plan"])
        bx.set_xticks(x)
        bx.set_xticklabels(names, fontsize=8)
        bx.set_title("关键指标对比")
        bx.legend(fontsize=8)
        self.cv1.draw()
        self.cv2.draw()

        for i, row in enumerate(self.table_rows()):
            for j, v in enumerate(row):
                it = QTableWidgetItem(str(v))
                if i == 0:
                    it.setBackground(QColor("#e6f4ea"))
                self.tb.setItem(i, j, it)
        self.lb.setText("推荐方案：" + sim.reason(rows))

    def table_rows(self):
        out = []
        for i, r in enumerate(self.rows):
            out.append([f"{i + 1}" + ("（推荐）" if i == 0 else ""), r["plan"], r["strategy"] +
                        (f" 延迟{r['delay']:g}s" if r["delay"] else ""), r["evacuated"], f"{r['rate'] * 100:.1f}%",
                        r["max_density"], r["jam_area"], r["avg_speed"], f"{r['high']}/{r['mid']}/{r['low']}",
                        r["balance"], r["score"]])
        return out

    @safe
    def export(self, *_):
        if not self.rows:
            return info(self, "先做一次对比")
        rows = self.table_rows() + [[], ["推荐方案", sim.reason(self.rows)]]
        export_table(self, HEAD, rows, f"预案对比-{self.cb_c.currentText()}")

    @safe
    def print_(self, *_):
        if not self.rows:
            return info(self, "先做一次对比")
        print_table(self, HEAD, self.table_rows(), f"预案对比报告 - {self.cb_c.currentText()}",
                    "推荐方案：" + sim.reason(self.rows))
