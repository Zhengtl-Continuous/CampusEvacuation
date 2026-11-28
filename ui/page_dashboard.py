# 首页看板
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QListWidget, QListWidgetItem,
                             QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView)

from services import stats
from ui.widgets import MplCanvas


class Card(QFrame):
    def __init__(self, title):
        super().__init__()
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet("QFrame{background:white;border:1px solid #d6dbe1;border-radius:4px;}"
                           "QLabel{border:none;}")
        self.t = QLabel(title)
        self.t.setStyleSheet("color:#666;")
        self.v = QLabel("0")
        self.v.setStyleSheet("font-size:24px;font-weight:bold;color:#1f3b63;")
        self.s = QLabel("")
        self.s.setStyleSheet("color:#888;font-size:11px;")
        lay = QVBoxLayout(self)
        lay.addWidget(self.t)
        lay.addWidget(self.v)
        lay.addWidget(self.s)

    def set(self, v, sub="", red=False):
        self.v.setText(str(v))
        self.s.setText(sub)
        if red:
            self.v.setStyleSheet("font-size:24px;font-weight:bold;color:#c0392b;")


class DashboardPage(QWidget):
    def __init__(self, main=None):
        super().__init__()
        self.main = main
        self.cards = {k: Card(k) for k in ("建筑数", "启用出口", "登记人数", "已发布预案", "本月仿真", "高风险瓶颈")}
        h = QHBoxLayout()
        for c in self.cards.values():
            h.addWidget(c)
        self.cv1 = MplCanvas(5.5, 2.8)
        self.cv2 = MplCanvas(3.2, 2.8)
        self.todo = QListWidget()
        self.todo.itemDoubleClicked.connect(self.goto)
        g = QGroupBox("待办提醒（双击处理，红色为超时）")
        QVBoxLayout(g).addWidget(self.todo)
        g.setFixedWidth(300)
        h2 = QHBoxLayout()
        h2.addWidget(self.cv1, 3)
        h2.addWidget(self.cv2, 2)
        h2.addWidget(g)
        self.tb = QTableWidget(0, 8)
        self.tb.setHorizontalHeaderLabels(["建筑", "活动", "预案", "人数", "60s疏散率", "最大密度(人/m²)",
                                           "高风险瓶颈", "确认时间"])
        self.tb.verticalHeader().setVisible(False)
        self.tb.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tb.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        g2 = QGroupBox("最近确认的仿真结果")
        QVBoxLayout(g2).addWidget(self.tb)
        lay = QVBoxLayout(self)
        lay.addLayout(h)
        lay.addLayout(h2)
        lay.addWidget(g2)

    def load(self):
        k = stats.kpis()
        self.cards["建筑数"].set(k["建筑数"], "启用中的建筑")
        self.cards["启用出口"].set(k["启用出口"], f"容量合计 {k['出口容量']} 人")
        self.cards["登记人数"].set(k["登记人数"], "已审核通过的活动")
        self.cards["已发布预案"].set(k["已发布预案"], "当前有效版本")
        self.cards["本月仿真"].set(k["本月仿真"], "含各状态")
        self.cards["高风险瓶颈"].set(k["高风险瓶颈"], f"待标记 {k['待标记瓶颈']} 个", red=k["高风险瓶颈"] > 0)

        f = self.cv1.fig
        f.clear()
        ax = f.add_subplot(111)
        days = stats.sims_by_day(30)
        x = range(len(days))
        ok = [d[1] for d in days]
        bad = [d[2] for d in days]
        other = [d[3] for d in days]
        ax.bar(x, ok, color="#5b8fd9", label="已确认")
        ax.bar(x, other, bottom=ok, color="#b8cbe8", label="其他")
        ax.bar(x, bad, bottom=[a + b for a, b in zip(ok, other)], color="#e39b4a", label="失败/超时")
        ax.set_xticks([0, 10, 20, 29])
        ax.set_xticklabels([days[i][0][5:] for i in (0, 10, 20, 29)], fontsize=8)
        ax.set_title("近 30 天仿真次数", fontsize=10)
        ax.legend(fontsize=7, frameon=False)
        self.cv1.draw()

        f = self.cv2.fig
        f.clear()
        ax = f.add_subplot(111)
        lv = stats.bn_levels()
        parts = [(k, lv.get(k, 0), c) for k, c in zip(("高", "中", "低"), ("#d9534f", "#f0ad4e", "#9cc3e6"))]
        parts = [x for x in parts if x[1] > 0]
        if parts:
            ax.pie([x[1] for x in parts], labels=[f"{x[0]}风险 {x[1]}" for x in parts],
                   colors=[x[2] for x in parts], wedgeprops=dict(width=0.42), startangle=90,
                   textprops=dict(fontsize=8))
        else:
            ax.text(0.5, 0.5, "暂无已确认的瓶颈", ha="center", va="center")
            ax.set_axis_off()
        ax.set_title("瓶颈风险等级分布", fontsize=10)
        self.cv2.draw()

        self.todo.clear()
        self.items = stats.todo()
        for t in self.items:
            it = QListWidgetItem(f"[{t['kind']}] {t['text']}" + ("（超时）" if t["overdue"] else ""))
            if t["overdue"]:
                it.setForeground(QColor("#c0392b"))
            self.todo.addItem(it)
        if not self.items:
            self.todo.addItem("暂无待办")

        rows = stats.latest_results()
        self.tb.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = [r["building"], r["activity"], f"{r['plan']} V{r['version']}", r["people"],
                    f"{(r['rate'] or 0) * 100:.1f}%", r["maxd"], r["high"], r["status_at"]]
            for j, v in enumerate(vals):
                self.tb.setItem(i, j, QTableWidgetItem(str(v)))

    def goto(self, item):
        i = self.todo.row(item)
        if self.main and 0 <= i < len(getattr(self, "items", [])):
            t = self.items[i]
            self.main.open_page(t["page"], t["id"] if t["page"] == "瓶颈分析" else None)
