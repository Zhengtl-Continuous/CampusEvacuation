# 校园人群疏散仿真与应急预案评估系统 - 程序入口
import multiprocessing
import os
import sys

STYLE = """
QWidget { font-family: "Microsoft YaHei"; font-size: 13px; color: #222; }
QMainWindow, QStackedWidget > QWidget { background: #f5f7fa; }
#top { background: white; border-bottom: 1px solid #d0d5db; }
#nav { background: #24344d; color: white; border: none; font-size: 14px; outline: none; }
#nav::item { height: 42px; padding-left: 22px; }
#nav::item:selected { background: #2f6fd6; color: white; }
QPushButton { padding: 4px 12px; border: 1px solid #9aa3ad; border-radius: 3px; background: white; }
QPushButton:hover { border-color: #2f6fd6; }
QPushButton:disabled { color: #aaa; border-color: #ddd; }
QPushButton[primary="true"] { background: #2f6fd6; color: white; border-color: #2f6fd6; }
QTableWidget::item:selected { background: #cfe0fb; color: #111; }
QPushButton[primary="true"]:disabled { background: #9db8e6; border-color: #9db8e6; }
QTableWidget { background: white; gridline-color: #e1e5ea; alternate-background-color: #f8fafc; }
QHeaderView::section { background: #eef2f7; padding: 4px; border: none; border-right: 1px solid #dde2e8;
                       border-bottom: 1px solid #dde2e8; font-weight: bold; }
QGroupBox { font-weight: bold; border: 1px solid #d6dbe1; border-radius: 4px; margin-top: 10px; background: white; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }
"""

def setup_app(app):
    # 系统是深色模式时 Qt 默认会用白字，这里统一成浅色主题，不然浅色背景上的字看不见
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QPalette, QColor
    app.setStyle("Fusion")
    try:
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    except AttributeError:
        pass
    pal = QPalette()
    for role, color in ((QPalette.ColorRole.Window, "#f5f7fa"), (QPalette.ColorRole.WindowText, "#222222"),
                        (QPalette.ColorRole.Base, "#ffffff"), (QPalette.ColorRole.AlternateBase, "#f8fafc"),
                        (QPalette.ColorRole.Text, "#222222"), (QPalette.ColorRole.Button, "#ffffff"),
                        (QPalette.ColorRole.ButtonText, "#222222"), (QPalette.ColorRole.Highlight, "#cfe0fb"),
                        (QPalette.ColorRole.HighlightedText, "#111111"), (QPalette.ColorRole.ToolTipBase, "#ffffe0"),
                        (QPalette.ColorRole.ToolTipText, "#222222"), (QPalette.ColorRole.PlaceholderText, "#999999")):
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    app.setStyleSheet(STYLE)


LAST_USER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "last_user.txt")


def selfcheck():
    """部署后自检：用临时数据库跑一批 3 个预案的并行仿真，结果写到 data/selfcheck.log"""
    import time
    import uuid
    import config
    import db
    from services import users, sim, plan
    from services.runner import runner
    from services.seed import seed

    log = os.path.join(config.DATA_DIR, "selfcheck.log")
    tmp = os.path.join(config.DATA_DIR, "selfcheck.db")
    lines = []

    def out(s):
        print(s)
        lines.append(s)

    for f in (tmp, tmp + "-wal", tmp + "-shm"):
        if os.path.exists(f):
            os.remove(f)
    # 结果文件单独放，免得覆盖正式数据里同名任务的回放文件
    config.RESULT_DIR = os.path.join(config.DATA_DIR, "selfcheck_results")
    os.makedirs(config.RESULT_DIR, exist_ok=True)
    db.use_db(tmp)
    db.init_db()
    seed()
    users.login("xiaofang", "123456")
    cid = db.val("SELECT id FROM crowd WHERE code='RQ20261120001'")
    ids = sim.create_batch(cid, [p["id"] for p in plan.published_plans(cid)], {"duration": 60}, uuid.uuid4().hex)
    t0 = time.time()
    runner.submit(ids)
    while True:
        runner.poll()
        st = [db.val("SELECT status FROM simulation WHERE id=?", (i,)) for i in ids]
        if all(s not in ("排队中", "运行中") for s in st) or time.time() - t0 > 600:
            break
        time.sleep(0.5)
    ok = True
    for i in ids:
        s = sim.get_task(i)
        if s["res"]:
            out(f"{s['task_no']} {s['plan_name']}：{s['status']}，60 秒疏散 {s['res']['evacuated']} 人，"
                f"计算 {s['res']['cost']} 秒，瓶颈 {s['res']['bn_count']} 个")
        else:
            ok = False
            out(f"{s['task_no']} {s['plan_name']}：{s['status']} {s['error'] or ''}")
    out(f"{'自检通过' if ok else '自检失败'}，{len(ids)} 个预案并行，总耗时 {time.time() - t0:.1f} 秒")
    runner.shutdown()
    with open(log, "w", encoding="utf8") as f:
        f.write("\n".join(lines) + "\n")
    return ok


def main():
    from PyQt6.QtWidgets import QApplication
    import db
    from services.seed import seed
    from services.excel import make_templates
    from services.runner import runner
    from ui.login import LoginDialog
    from ui.main_window import MainWindow

    db.init_db()
    if seed():
        print("已初始化演示数据")
    make_templates()

    app = QApplication(sys.argv)
    setup_app(app)
    while True:
        last = open(LAST_USER, encoding="utf8").read().strip() if os.path.exists(LAST_USER) else ""
        dlg = LoginDialog(last)
        if not dlg.exec():
            break
        with open(LAST_USER, "w", encoding="utf8") as f:
            f.write(dlg.ed_user.text().strip() if dlg.ck.isChecked() else "")
        win = MainWindow()
        win.show()
        app.exec()
        if not win.logout_flag:
            break
    runner.shutdown()


if __name__ == "__main__":
    # Windows 下多进程要有这一句，不然子进程会把界面再启动一遍
    multiprocessing.freeze_support()
    if "--check" in sys.argv:
        sys.exit(0 if selfcheck() else 1)
    main()
