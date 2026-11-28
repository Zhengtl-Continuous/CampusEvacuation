# 基础数据：建筑、出口
import os

from PyQt6.QtWidgets import QWidget, QVBoxLayout, QTabWidget, QLineEdit, QLabel, QFileDialog, QMessageBox

import config
from services import basic, excel
from services.common import can
from ui.widgets import (PagedTable, FormDialog, safe, info, ask, hbox, button, combo, export_table,
                        print_table)


class BuildingTab(QWidget):
    COLS = [("建筑编号", "code"), ("名称", "name"), ("类型", "btype"), ("校区", "campus"),
            ("长(m)", "length"), ("宽(m)", "width"), ("核定人数", "max_people"), ("状态", "status"),
            ("更新人", "updated_by"), ("更新时间", "updated_at")]

    def __init__(self):
        super().__init__()
        self.ed_kw = QLineEdit()
        self.ed_kw.setPlaceholderText("编号或名称")
        self.cb_type = combo(config.BUILDING_TYPES, with_all=True)
        self.cb_status = combo(["启用", "停用"], with_all=True)
        self.table = PagedTable(self.COLS, self.fetch)
        edit = can("base.edit")
        bs = [button("新增", self.add, True), button("编辑", self.edit), button("停用/启用", self.toggle),
              button("批量导入", self.do_import), button("下载导入模板", self.template),
              button("导出Excel", self.export), button("打印", self.print_)]
        for b in bs[:5]:
            b.setEnabled(edit)
        lay = QVBoxLayout(self)
        lay.addLayout(hbox("关键字", self.ed_kw, "类型", self.cb_type, "状态", self.cb_status,
                           button("查询", lambda: self.table.go(1), True)))
        lay.addLayout(hbox(*bs))
        lay.addWidget(self.table)
        self.table.table.doubleClicked.connect(self.edit)

    def fetch(self, p, s):
        return basic.list_buildings(self.ed_kw.text().strip(), self.cb_type.currentData(),
                                    self.cb_status.currentData(), p, s)

    def load(self):
        self.table.reload()

    def form(self, data=None):
        return FormDialog("建筑信息", [
            ("code", "建筑编号", "text", None), ("name", "名称", "text", None),
            ("btype", "类型", "combo", config.BUILDING_TYPES), ("campus", "校区", "text", None),
            ("length", "长度(m)", "float", None), ("width", "宽度(m)", "float", None),
            ("max_people", "核定容纳人数", "int", None), ("remark", "备注", "textarea", None)], data, self)

    @safe
    def add(self, *_):
        dlg = self.form()
        if dlg.exec():
            basic.save_building(dlg.values())
            self.load()

    @safe
    def edit(self, *_):
        r = self.table.current()
        if not r:
            return info(self, "请先选中一行")
        if not can("base.edit"):
            return
        dlg = self.form(r)
        if dlg.exec():
            basic.save_building(dlg.values(), r["id"], r["row_ver"])
            self.load()

    @safe
    def toggle(self, *_):
        r = self.table.current()
        if not r:
            return info(self, "请先选中一行")
        act = "停用" if r["status"] == "启用" else "启用"
        if ask(self, f"确定{act}建筑“{r['name']}”吗？"):
            basic.toggle_building(r["id"])
            self.load()

    @safe
    def do_import(self, *_):
        do_import(self, "建筑")
        self.load()

    def template(self, *_):
        excel.make_templates()
        os.startfile(config.TEMPLATE_DIR)

    @safe
    def export(self, *_):
        export_table(self, self.table.headers(), self.table.all_rows(), "建筑信息")

    @safe
    def print_(self, *_):
        print_table(self, self.table.headers(), self.table.all_rows(), "建筑信息")


class ExitTab(QWidget):
    COLS = [("出口编号", "code"), ("出口名称", "name"), ("所属建筑", "building_name"), ("墙面", "side"),
            ("距墙角(m)", "pos"), ("宽度(m)", "width"), ("额定容量(人)", "capacity"), ("状态", "status"),
            ("更新人", "updated_by"), ("更新时间", "updated_at")]

    def __init__(self):
        super().__init__()
        self.cb_b = combo([])
        self.cb_status = combo(["启用", "停用"], with_all=True)
        self.ed_kw = QLineEdit()
        self.ed_kw.setPlaceholderText("编号或名称")
        self.lb_cap = QLabel()
        self.lb_cap.setStyleSheet("padding:6px;background:#f4f7fb;border:1px solid #d6dbe1;")
        self.table = PagedTable(self.COLS, self.fetch)
        edit = can("base.edit")
        bs = [button("新增", self.add, True), button("编辑", self.edit), button("停用/启用", self.toggle),
              button("批量导入", self.do_import), button("导出Excel", self.export), button("打印", self.print_)]
        for b in bs[:4]:
            b.setEnabled(edit)
        lay = QVBoxLayout(self)
        lay.addLayout(hbox("所属建筑", self.cb_b, "状态", self.cb_status, "关键字", self.ed_kw,
                           button("查询", lambda: self.table.go(1), True)))
        lay.addLayout(hbox(*bs))
        lay.addWidget(self.table)
        lay.addWidget(self.lb_cap)
        self.cb_b.currentIndexChanged.connect(lambda: self.table.go(1))
        self.table.table.doubleClicked.connect(self.edit)

    def load(self):
        cur = self.cb_b.currentData()
        self.cb_b.blockSignals(True)
        self.cb_b.clear()
        self.cb_b.addItem("全部", None)
        for b in basic.building_options(False):
            self.cb_b.addItem(b["name"], b["id"])
        i = self.cb_b.findData(cur)
        self.cb_b.setCurrentIndex(max(i, 0))
        self.cb_b.blockSignals(False)
        self.table.reload()

    def fetch(self, p, s):
        bid = self.cb_b.currentData()
        rows, total = basic.list_exits(bid, self.cb_status.currentData(), self.ed_kw.text().strip(), p, s)
        if bid:
            cap = basic.capacity_total(bid)
            peak = basic.peak_people(bid)
            pct = f"（占 {peak * 100 // cap}%）" if cap else ""
            self.lb_cap.setText(f"{self.cb_b.currentText()}：启用出口额定容量合计 {cap} 人，"
                                f"同一时段登记在场人数最多 {peak} 人{pct}")
        else:
            self.lb_cap.setText("选择一个建筑可以看到它的出口容量合计和登记人数")
        return rows, total

    def form(self, data=None):
        opts = [(b["name"], b["id"]) for b in basic.building_options()]
        dlg = FormDialog("出口信息", [
            ("code", "出口编号", "text", None), ("building_id", "所属建筑", "combo", opts),
            ("name", "出口名称", "text", None), ("side", "所在墙面", "combo", config.SIDES),
            ("pos", "距墙角距离(m)", "float", None), ("width", "宽度(m)", "float", None),
            ("capacity", "额定容量(人)", "int", None)], data, self)
        dlg.widget("pos").setToolTip("东/西墙从南端量起，南/北墙从西端量起")
        w = dlg.widget("width")
        cap = dlg.widget("capacity")
        w.valueChanged.connect(lambda v: cap.setToolTip(f"参考值 {basic.suggest_capacity(v)} 人"))
        if data:
            dlg.widget("building_id").setEnabled(False)
        elif self.cb_b.currentData():
            b = dlg.widget("building_id")
            b.setCurrentIndex(max(b.findData(self.cb_b.currentData()), 0))
        return dlg

    @safe
    def add(self, *_):
        dlg = self.form()
        if dlg.exec():
            v = dlg.values()
            if not v["capacity"]:
                v["capacity"] = basic.suggest_capacity(v["width"])
            basic.save_exit(v)
            self.table.reload()

    @safe
    def edit(self, *_):
        r = self.table.current()
        if not r:
            return info(self, "请先选中一行")
        if not can("base.edit"):
            return
        dlg = self.form(r)
        if dlg.exec():
            v = dlg.values()
            v["building_id"] = r["building_id"]
            basic.save_exit(v, r["id"], r["row_ver"])
            self.table.reload()

    @safe
    def toggle(self, *_):
        r = self.table.current()
        if not r:
            return info(self, "请先选中一行")
        act = "停用" if r["status"] == "启用" else "启用"
        if ask(self, f"确定{act}出口“{r['name']}”吗？"):
            basic.toggle_exit(r["id"])
            self.table.reload()

    @safe
    def do_import(self, *_):
        do_import(self, "出口")
        self.table.reload()

    @safe
    def export(self, *_):
        export_table(self, self.table.headers(), self.table.all_rows(), "出口信息")

    @safe
    def print_(self, *_):
        print_table(self, self.table.headers(), self.table.all_rows(), "出口信息", self.lb_cap.text())


def do_import(parent, kind):
    path, _ = QFileDialog.getOpenFileName(parent, f"选择{kind}导入文件", config.TEMPLATE_DIR, "Excel 文件 (*.xlsx)")
    if not path:
        return
    try:
        n = excel.import_file(path, kind)
        info(parent, f"成功导入 {n} 条{kind}数据")
    except excel.ImportFailed as e:
        lines = [f"第 {r} 行：{msg}" if r else msg for r, _, msg in e.errors[:30]]
        more = f"\n……共 {len(e.errors)} 处错误" if len(e.errors) > 30 else ""
        QMessageBox.warning(parent, "导入失败", f"{e}\n\n" + "\n".join(lines) + more)


class BasicPage(QWidget):
    def __init__(self):
        super().__init__()
        self.tabs = QTabWidget()
        self.t1 = BuildingTab()
        self.t2 = ExitTab()
        self.tabs.addTab(self.t1, "建筑信息")
        self.tabs.addTab(self.t2, "出口信息")
        self.tabs.currentChanged.connect(lambda i: self.load())
        QVBoxLayout(self).addWidget(self.tabs)

    def load(self):
        self.tabs.currentWidget().load()
