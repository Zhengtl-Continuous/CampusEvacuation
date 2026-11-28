# 统计报表
from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QDateEdit, QCheckBox, QLabel

from services import stats
from ui.widgets import MplCanvas, PagedTable, safe, hbox, button, combo, export_table, print_table

STATUS = {
    "仿真任务": ["排队中", "运行中", "已完成", "待确认", "已确认", "已退回", "失败", "超时", "已取消"],
    "人群登记": ["草稿", "待审核", "已登记", "已驳回", "已停用"],
    "疏散预案": ["草稿", "待审核", "已发布", "已驳回", "历史版本", "已停用"],
    "瓶颈点": ["待标记", "已确认", "已排除"],
}


class StatsPage(QWidget):
    def __init__(self):
        super().__init__()
        self.headers, self.data = [], []
        self.cb_obj = combo(list(stats.OBJECTS))
        self.cb_dim = combo([])
        self.cb_status = combo([], with_all=True)
        self.cb_org = combo([], with_all=True)
        self.d1 = QDateEdit(QDate.currentDate().addMonths(-3))
        self.d2 = QDateEdit(QDate.currentDate().addMonths(1))
        for d in (self.d1, self.d2):
            d.setCalendarPopup(True)
            d.setDisplayFormat("yyyy-MM-dd")
        self.ck_conf = QCheckBox("瓶颈只统计已确认的仿真")
        self.ck_conf.setChecked(True)
        self.canvas = MplCanvas(9, 3)
        self.table = PagedTable([], self.fetch)
        self.lb_note = QLabel("统计口径：疏散相关指标只算保卫处已确认的仿真；预案按各版本分别计数；"
                              "已登记人数只算审核通过的登记。")
        self.lb_note.setStyleSheet("color:#777")
        lay = QVBoxLayout(self)
        lay.addLayout(hbox("统计对象", self.cb_obj, "维度", self.cb_dim, "时间", self.d1, "至", self.d2))
        lay.addLayout(hbox("状态", self.cb_status, "组织单位", self.cb_org, self.ck_conf,
                           button("统计", self.run, True), button("导出Excel", self.export), button("打印", self.print_)))
        lay.addWidget(self.canvas)
        lay.addWidget(self.table)
        lay.addWidget(self.lb_note)
        self.cb_obj.currentIndexChanged.connect(self.on_obj)
        self.on_obj()

    def on_obj(self):
        obj = self.cb_obj.currentData()
        self.cb_dim.clear()
        for d in stats.OBJECTS[obj][3]:
            self.cb_dim.addItem(d, d)
        self.cb_status.clear()
        self.cb_status.addItem("全部", "")
        for s in STATUS[obj]:
            self.cb_status.addItem(s, s)
        self.ck_conf.setVisible(obj == "瓶颈点")

    def load(self):
        cur = self.cb_org.currentData()
        self.cb_org.clear()
        self.cb_org.addItem("全部", "")
        for o in stats.org_units():
            self.cb_org.addItem(o, o)
        self.cb_org.setCurrentIndex(max(self.cb_org.findData(cur), 0))
        self.run()

    @safe
    def run(self, *_):
        self.headers, self.data = stats.report(
            self.cb_obj.currentData(), self.cb_dim.currentData(), self.d1.date().toString("yyyy-MM-dd"),
            self.d2.date().toString("yyyy-MM-dd"), self.cb_status.currentData(), self.cb_org.currentData(),
            self.ck_conf.isChecked())
        self.table.columns = [(h, i) for i, h in enumerate(self.headers)]
        self.table.table.setColumnCount(len(self.headers))
        self.table.table.setHorizontalHeaderLabels(self.headers)
        self.table.go(1)
        self.draw()

    def fetch(self, p, s):
        rows = [dict(enumerate(r)) for r in self.data]
        return rows[(p - 1) * s:p * s], len(rows)

    def draw(self):
        fig = self.canvas.fig
        fig.clear()
        ax = fig.add_subplot(111)
        body = [r for r in self.data if r[0] != "合计"]
        if not body:
            ax.text(0.5, 0.5, "暂无数据", ha="center", va="center", transform=ax.transAxes)
            ax.set_axis_off()
        else:
            ks = [str(r[0]) for r in body]
            vs = [r[1] if isinstance(r[1], (int, float)) else 0 for r in body]
            ax.bar(ks, vs, color="#5b8fd9", width=0.5)
            ax.set_ylabel(self.headers[1])
            ax.set_title(f"{self.cb_obj.currentText()} · {self.cb_dim.currentText()}")
            ax.tick_params(axis="x", labelsize=8, rotation=20 if len(ks) > 6 else 0)
            if len(self.headers) > 4 and self.cb_obj.currentData() == "仿真任务":
                rate = [r[4] if isinstance(r[4], (int, float)) else None for r in body]
                if any(v is not None for v in rate):
                    bx = ax.twinx()
                    bx.plot(ks, [v if v is not None else float("nan") for v in rate], "o-", color="#e08a2c")
                    bx.set_ylabel("平均60s疏散率(%)")
                    bx.set_ylim(0, 100)
        self.canvas.draw()

    @safe
    def export(self, *_):
        export_table(self, self.headers, self.data, f"统计-{self.cb_obj.currentText()}-{self.cb_dim.currentText()}")

    @safe
    def print_(self, *_):
        print_table(self, self.headers, self.data, f"{self.cb_obj.currentText()}统计（{self.cb_dim.currentText()}）",
                    f"时间：{self.d1.date().toString('yyyy-MM-dd')} 至 {self.d2.date().toString('yyyy-MM-dd')}。"
                    + self.lb_note.text())
