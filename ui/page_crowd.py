# 人群登记
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLineEdit

import config
from services import basic
from services.common import can, cur_user
from ui.page_basic import do_import
from ui.widgets import (PagedTable, FormDialog, FlowDialog, AttachDialog, safe, info, ask, opinion, hbox,
                        button, combo, export_table, print_table)

STATUS = ["草稿", "待审核", "已登记", "已驳回", "已停用"]


class CrowdPage(QWidget):
    COLS = [("登记编号", "code"), ("活动名称", "activity"), ("建筑", "building_name"), ("组织单位", "org_unit"),
            ("人数", "people"), ("分布方式", "distribution"), ("开始时间", "start_time"), ("结束时间", "end_time"),
            ("状态", "status"), ("登记人", "creator"), ("更新时间", "updated_at")]

    def __init__(self):
        super().__init__()
        self.cb_b = combo([])
        self.cb_status = combo(STATUS, with_all=True)
        self.ed_kw = QLineEdit()
        self.ed_kw.setPlaceholderText("活动名称或编号")
        self.table = PagedTable(self.COLS, self.fetch)
        org = can("crowd.edit")
        aud = can("crowd.audit")
        b_org = [button("新增", self.add, True), button("编辑", self.edit), button("提交审核", self.submit),
                 button("撤回", self.withdraw)]
        b_aud = [button("审核通过", self.approve, True), button("驳回", self.reject), button("停用", self.disable),
                 button("批量导入", self.do_import)]
        for b in b_org:
            b.setVisible(org)
        for b in b_aud:
            b.setVisible(aud)
        b_aud[-1].setVisible(can("base.edit"))
        common = [button("附件", self.attach), button("流转记录", self.flows),
                  button("导出Excel", self.export), button("打印", self.print_)]
        lay = QVBoxLayout(self)
        lay.addLayout(hbox("建筑", self.cb_b, "状态", self.cb_status, "关键字", self.ed_kw,
                           button("查询", lambda: self.table.go(1), True)))
        lay.addLayout(hbox(*(b_org + b_aud + common)))
        lay.addWidget(self.table)
        self.table.table.doubleClicked.connect(self.edit)

    def load(self):
        cur = self.cb_b.currentData()
        self.cb_b.clear()
        self.cb_b.addItem("全部", None)
        for b in basic.building_options(False):
            self.cb_b.addItem(b["name"], b["id"])
        self.cb_b.setCurrentIndex(max(self.cb_b.findData(cur), 0))
        self.table.reload()

    def fetch(self, p, s):
        return basic.list_crowds(self.cb_b.currentData(), self.cb_status.currentData(),
                                 self.ed_kw.text().strip(), p, s)

    def sel(self):
        r = self.table.current()
        if not r:
            info(self, "请先选中一条登记")
        return r

    def form(self, data=None):
        opts = [(f"{b['name']}（核定 {b['max_people']} 人）", b["id"]) for b in basic.building_options()]
        data = dict(data or {})
        data.setdefault("org_unit", cur_user().get("org_unit") or "")
        return FormDialog("活动人群登记", [
            ("activity", "活动名称", "text", None), ("building_id", "所在建筑", "combo", opts),
            ("org_unit", "组织单位", "text", "readonly" if cur_user()["role"] == "活动组织方" else None),
            ("people", "人数", "int", None), ("ctype", "人群类型", "combo", config.CROWD_TYPES),
            ("distribution", "分布方式", "combo", config.DISTRIBUTIONS),
            ("start_time", "开始时间", "datetime", None), ("end_time", "结束时间", "datetime", None)], data, self)

    @safe
    def add(self, *_):
        dlg = self.form()
        if dlg.exec():
            cid = basic.save_crowd(dlg.values())
            self.table.reload()
            if ask(self, "已保存为草稿。现在就提交审核吗？"):
                basic.submit_crowd(cid)
                self.table.reload()

    @safe
    def edit(self, *_):
        r = self.table.current()
        if not r or not can("crowd.edit"):
            return
        if r["status"] not in ("草稿", "已驳回"):
            return info(self, f"当前状态是“{r['status']}”，不能修改（已提交的可以先撤回）")
        dlg = self.form(r)
        if dlg.exec():
            basic.save_crowd(dlg.values(), r["id"], r["row_ver"])
            self.table.reload()

    @safe
    def submit(self, *_):
        r = self.sel()
        if r:
            basic.submit_crowd(r["id"], r["row_ver"])
            info(self, "已提交，等待保卫处审核")
            self.table.reload()

    @safe
    def withdraw(self, *_):
        r = self.sel()
        if r and ask(self, "确定撤回吗？撤回后回到草稿状态"):
            basic.withdraw_crowd(r["id"])
            self.table.reload()

    @safe
    def approve(self, *_):
        r = self.sel()
        if r:
            op = opinion(self, "审核通过", need=False)
            if op is not None:
                basic.audit_crowd(r["id"], True, op or "同意", r["row_ver"])
                self.table.reload()

    @safe
    def reject(self, *_):
        r = self.sel()
        if r:
            op = opinion(self, "驳回")
            if op:
                basic.audit_crowd(r["id"], False, op, r["row_ver"])
                self.table.reload()

    @safe
    def disable(self, *_):
        r = self.sel()
        if r and ask(self, f"确定停用“{r['activity']}”的登记吗？"):
            basic.disable_crowd(r["id"])
            self.table.reload()

    @safe
    def do_import(self, *_):
        do_import(self, "人群")
        self.table.reload()

    def attach(self, *_):
        r = self.sel()
        if r:
            AttachDialog("人群登记", r["id"], can("crowd.edit") or can("crowd.audit"), self).exec()

    def flows(self, *_):
        r = self.sel()
        if r:
            FlowDialog("人群登记", r["id"], r["activity"], self).exec()

    @safe
    def export(self, *_):
        export_table(self, self.table.headers(), self.table.all_rows(), "人群登记")

    @safe
    def print_(self, *_):
        print_table(self, self.table.headers(), self.table.all_rows(), "人群登记")
