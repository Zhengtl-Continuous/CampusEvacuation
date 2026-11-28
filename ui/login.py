from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QLabel, QLineEdit, QPushButton, QVBoxLayout, QHBoxLayout, QFormLayout,
                             QCheckBox, QFrame)

from services import users
from services.common import BizError


class LoginDialog(QDialog):
    def __init__(self, last_user=""):
        super().__init__()
        self.setWindowTitle("登录 - 校园人群疏散仿真与应急预案评估系统")
        self.setFixedSize(720, 400)
        left = QFrame()
        left.setStyleSheet("background:#2b5aa8;")
        t = QLabel("校园人群疏散仿真\n与应急预案评估系统")
        t.setStyleSheet("color:white;font-size:22px;font-weight:bold;")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s = QLabel("建筑出口人群 → 仿真 → 瓶颈标记 → 预案对比")
        s.setStyleSheet("color:#dbe6fa;")
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ll = QVBoxLayout(left)
        ll.addStretch()
        ll.addWidget(t)
        ll.addSpacing(16)
        ll.addWidget(s)
        ll.addStretch()

        self.ed_user = QLineEdit(last_user)
        self.ed_user.setPlaceholderText("请输入工号/学号")
        self.ed_pwd = QLineEdit()
        self.ed_pwd.setPlaceholderText("请输入密码")
        self.ed_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.ck = QCheckBox("记住用户名")
        self.ck.setChecked(bool(last_user))
        self.lb_err = QLabel()
        self.lb_err.setStyleSheet("color:#c0392b;")
        btn = QPushButton("登 录")
        btn.setProperty("primary", True)
        btn.setFixedHeight(34)
        btn.clicked.connect(self.do_login)
        self.ed_pwd.returnPressed.connect(self.do_login)
        title = QLabel("用户登录")
        title.setStyleSheet("font-size:18px;font-weight:bold;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        form = QFormLayout()
        form.addRow("用户名", self.ed_user)
        form.addRow("密　码", self.ed_pwd)
        tip = QLabel("账号由管理员分配，登录后自动识别角色\n连续输错 5 次锁定 10 分钟")
        tip.setStyleSheet("color:#888;")
        tip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rl = QVBoxLayout()
        rl.addStretch()
        rl.addWidget(title)
        rl.addSpacing(10)
        rl.addLayout(form)
        rl.addWidget(self.ck)
        rl.addWidget(self.lb_err)
        rl.addWidget(btn)
        rl.addWidget(tip)
        rl.addStretch()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(left, 1)
        box = QHBoxLayout()
        box.setContentsMargins(40, 0, 40, 0)
        box.addLayout(rl)
        lay.addLayout(box, 1)
        self.user = None

    def do_login(self):
        try:
            self.user = users.login(self.ed_user.text(), self.ed_pwd.text())
            self.accept()
        except BizError as e:
            self.lb_err.setText(str(e))
            self.ed_pwd.clear()
