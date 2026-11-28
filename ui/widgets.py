# 界面公用组件
import functools
import os
import traceback

import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PyQt6.QtCore import Qt, QDateTime, QUrl
from PyQt6.QtGui import QColor, QDesktopServices, QTextDocument
from PyQt6.QtPrintSupport import QPrintPreviewDialog, QPrinter
from PyQt6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QTableWidget, QTableWidgetItem, QPushButton,
                             QLabel, QSpinBox, QHeaderView, QAbstractItemView, QMessageBox, QDialog,
                             QFormLayout, QLineEdit, QComboBox, QDoubleSpinBox, QDateTimeEdit, QTextEdit,
                             QDialogButtonBox, QFileDialog, QListWidget, QInputDialog)

from services.common import BizError
from services import excel

matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
matplotlib.rcParams["axes.unicode_minus"] = False

STATUS_COLOR = {
    "已发布": "#2e8b57", "已登记": "#2e8b57", "已确认": "#2e8b57", "已完成": "#2e8b57", "启用": "#2e8b57",
    "待审核": "#d4801c", "待确认": "#d4801c", "待标记": "#d4801c", "运行中": "#2f6fd6", "排队中": "#2f6fd6",
    "已驳回": "#d9534f", "失败": "#d9534f", "超时": "#d9534f", "已退回": "#d9534f", "高": "#d9534f",
    "中": "#d4801c", "低": "#5b8fd9", "历史版本": "#999999", "已停用": "#999999", "停用": "#999999",
    "已取消": "#999999", "已排除": "#999999",
}


def info(parent, text):
    QMessageBox.information(parent, "提示", text)


def warn(parent, text):
    QMessageBox.warning(parent, "提示", text)


def ask(parent, text):
    return QMessageBox.question(parent, "确认", text) == QMessageBox.StandardButton.Yes


def safe(fn):
    """按钮的槽函数用这个包一下，业务异常弹提示，其他异常也别让程序崩掉"""
    @functools.wraps(fn)
    def wrap(self, *a, **kw):
        try:
            return fn(self, *a)
        except BizError as e:
            warn(self, str(e))
        except Exception as e:
            traceback.print_exc()
            warn(self, f"操作出错：{e}")
    return wrap


def opinion(parent, title, need=True):
    text, ok = QInputDialog.getMultiLineText(parent, title, "请填写意见：")
    if not ok:
        return None
    if need and not text.strip():
        warn(parent, "意见不能为空")
        return None
    return text.strip()


class MplCanvas(FigureCanvasQTAgg):
    def __init__(self, w=5, h=3.5):
        self.fig = Figure(figsize=(w, h), tight_layout=True)
        super().__init__(self.fig)


class PagedTable(QWidget):
    """带分页的表格。fetch(page_no, size) 返回 (rows, total)"""

    def __init__(self, columns, fetch=None, size=20, parent=None):
        super().__init__(parent)
        self.columns = columns  # [(表头, key 或者函数)]
        self.fetch = fetch
        self.size = size
        self.page_no = 1
        self.total = 0
        self.rows = []
        self.table = QTableWidget(0, len(columns))
        self.table.setHorizontalHeaderLabels([c[0] for c in columns])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)

        self.lb_total = QLabel()
        self.btn_prev = QPushButton("上一页")
        self.btn_next = QPushButton("下一页")
        self.lb_page = QLabel()
        self.sp_page = QSpinBox()
        self.sp_page.setMinimum(1)
        btn_go = QPushButton("跳转")
        self.btn_prev.clicked.connect(lambda: self.go(self.page_no - 1))
        self.btn_next.clicked.connect(lambda: self.go(self.page_no + 1))
        btn_go.clicked.connect(lambda: self.go(self.sp_page.value()))
        bar = QHBoxLayout()
        bar.addWidget(self.lb_total)
        bar.addStretch()
        for w in (self.btn_prev, self.lb_page, self.btn_next, QLabel("跳至"), self.sp_page, btn_go):
            bar.addWidget(w)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.table)
        lay.addLayout(bar)

    def pages(self):
        return max(1, (self.total + self.size - 1) // self.size)

    def go(self, p):
        p = max(1, min(p, self.pages()))
        self.page_no = p
        self.reload()

    def reload(self):
        if not self.fetch:
            return
        self.rows, self.total = self.fetch(self.page_no, self.size)
        if not self.rows and self.page_no > 1:
            self.page_no = self.pages()
            self.rows, self.total = self.fetch(self.page_no, self.size)
        self.show_rows(self.rows)
        self.lb_total.setText(f"共 {self.total} 条，每页 {self.size} 条")
        self.lb_page.setText(f"{self.page_no} / {self.pages()}")
        self.sp_page.setMaximum(self.pages())
        self.btn_prev.setEnabled(self.page_no > 1)
        self.btn_next.setEnabled(self.page_no < self.pages())

    def cell_text(self, row, key):
        v = key(row) if callable(key) else row.get(key)
        return "" if v is None else str(v)

    def show_rows(self, rows):
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, (_, key) in enumerate(self.columns):
                t = self.cell_text(r, key)
                it = QTableWidgetItem(t)
                if t in STATUS_COLOR:
                    it.setForeground(QColor(STATUS_COLOR[t]))
                self.table.setItem(i, j, it)
        self.table.resizeColumnsToContents()

    def current(self):
        i = self.table.currentRow()
        if i < 0 or i >= len(self.rows):
            return None
        return self.rows[i]

    def all_rows(self):
        rows, _ = self.fetch(1, 100000)
        return [[self.cell_text(r, k) for _, k in self.columns] for r in rows]

    def headers(self):
        return [c[0] for c in self.columns]


def export_table(parent, headers, rows, title):
    path, _ = QFileDialog.getSaveFileName(parent, "导出 Excel", f"{title}.xlsx", "Excel 文件 (*.xlsx)")
    if not path:
        return
    excel.export_rows(path, headers, rows, title)
    info(parent, f"已导出 {len(rows)} 行到\n{path}")


def print_table(parent, headers, rows, title, note=""):
    html = [f"<h3 style='text-align:center'>{title}</h3>"]
    if note:
        html.append(f"<p>{note}</p>")
    html.append("<table border='1' cellspacing='0' cellpadding='4' width='100%'><tr>")
    html += [f"<th bgcolor='#e7ecf3'>{h}</th>" for h in headers]
    html.append("</tr>")
    for r in rows:
        html.append("<tr>" + "".join(f"<td>{'' if v is None else v}</td>" for v in r) + "</tr>")
    html.append("</table>")
    doc = QTextDocument()
    doc.setHtml("".join(html))
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    dlg = QPrintPreviewDialog(printer, parent)
    dlg.setWindowTitle("打印预览 - " + title)
    dlg.paintRequested.connect(doc.print)
    dlg.resize(900, 700)
    dlg.exec()


class FormDialog(QDialog):
    """
    简单的表单对话框。fields: [(key, 标签, 类型, 选项)]
    类型: text / int / float / combo / datetime / textarea
    combo 的选项可以是字符串列表，也可以是 [(显示文字, 值)]
    """

    def __init__(self, title, fields, data=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self.fields = fields
        self.ws = {}
        form = QFormLayout()
        data = data or {}
        for key, label, typ, opt in fields:
            v = data.get(key)
            if typ == "int":
                w = QSpinBox()
                w.setRange(0, 1000000)
                w.setValue(int(v or 0))
            elif typ == "float":
                w = QDoubleSpinBox()
                w.setRange(0, 100000)
                w.setDecimals(1)
                w.setValue(float(v or 0))
            elif typ == "combo":
                w = QComboBox()
                for o in opt:
                    if isinstance(o, tuple):
                        w.addItem(o[0], o[1])
                    else:
                        w.addItem(o, o)
                if v is not None:
                    i = w.findData(v)
                    if i >= 0:
                        w.setCurrentIndex(i)
            elif typ == "datetime":
                w = QDateTimeEdit()
                w.setDisplayFormat("yyyy-MM-dd HH:mm")
                w.setCalendarPopup(True)
                dt = QDateTime.fromString(v, "yyyy-MM-dd HH:mm") if v else QDateTime.currentDateTime()
                w.setDateTime(dt)
            elif typ == "textarea":
                w = QTextEdit()
                w.setFixedHeight(70)
                w.setPlainText(v or "")
            else:
                w = QLineEdit("" if v is None else str(v))
                if opt == "readonly":
                    w.setReadOnly(True)
            self.ws[key] = (w, typ)
            form.addRow(label + "：", w)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("保存")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(btns)

    def values(self):
        out = {}
        for key, (w, typ) in self.ws.items():
            if typ in ("int", "float"):
                out[key] = w.value()
            elif typ == "combo":
                out[key] = w.currentData()
            elif typ == "datetime":
                out[key] = w.dateTime().toString("yyyy-MM-dd HH:mm")
            elif typ == "textarea":
                out[key] = w.toPlainText().strip()
            else:
                out[key] = w.text().strip()
        return out

    def widget(self, key):
        return self.ws[key][0]


class FlowDialog(QDialog):
    def __init__(self, biz, biz_id, title="", parent=None):
        super().__init__(parent)
        from services.common import flow_list
        self.setWindowTitle(f"流转记录 {title}")
        self.resize(760, 380)
        t = PagedTable([("时间", "created_at"), ("操作人", "operator"), ("操作", "action"),
                        ("状态变化", lambda r: f"{r['from_status'] or '-'} → {r['to_status'] or '-'}"),
                        ("意见", "opinion")])
        rows = flow_list(biz, biz_id)
        t.fetch = lambda p, s: (rows[(p - 1) * s:p * s], len(rows))
        t.reload()
        QVBoxLayout(self).addWidget(t)


class AttachDialog(QDialog):
    def __init__(self, biz, biz_id, can_upload=True, parent=None):
        super().__init__(parent)
        self.biz, self.biz_id = biz, biz_id
        self.setWindowTitle(f"附件 - {biz} #{biz_id}")
        self.resize(520, 320)
        self.lst = QListWidget()
        self.lst.itemDoubleClicked.connect(self.open_file)
        b_up = QPushButton("上传附件")
        b_open = QPushButton("打开")
        b_up.setEnabled(can_upload)
        b_up.clicked.connect(self.upload)
        b_open.clicked.connect(self.open_file)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("双击打开附件。支持 pdf、Word、Excel、jpg、png，单个不超过 20MB"))
        lay.addWidget(self.lst)
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(b_up)
        h.addWidget(b_open)
        lay.addLayout(h)
        self.load()

    def load(self):
        self.lst.clear()
        self.items = excel.list_attach(self.biz, self.biz_id)
        for a in self.items:
            self.lst.addItem(f"{a['file_name']}    （{a['uploader']}  {a['created_at']}）")

    @safe
    def upload(self, *_):
        path, _ = QFileDialog.getOpenFileName(self, "选择附件")
        if path:
            excel.add_attach(self.biz, self.biz_id, path)
            self.load()

    @safe
    def open_file(self, *_):
        i = self.lst.currentRow()
        if i < 0:
            return
        p = self.items[i]["path"]
        if not os.path.exists(p):
            raise BizError("附件文件不存在，可能被删除了")
        QDesktopServices.openUrl(QUrl.fromLocalFile(p))


def hbox(*ws, stretch_end=True):
    h = QHBoxLayout()
    for w in ws:
        if w is None:
            h.addStretch()
        elif isinstance(w, str):
            h.addWidget(QLabel(w))
        else:
            h.addWidget(w)
    if stretch_end:
        h.addStretch()
    return h


def button(text, slot, primary=False):
    b = QPushButton(text)
    if primary:
        b.setProperty("primary", True)
    b.clicked.connect(slot)
    return b


def combo(items, with_all=False):
    c = QComboBox()
    if with_all:
        c.addItem("全部", "")
    for it in items:
        if isinstance(it, tuple):
            c.addItem(it[0], it[1])
        else:
            c.addItem(it, it)
    return c
