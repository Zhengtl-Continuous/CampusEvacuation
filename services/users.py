# 登录、用户管理、审计日志查询
import hashlib
import os
from datetime import datetime, timedelta

import config
from db import q, q1, exe, now, page
from services.common import BizError, Duplicate, need, op, audit, session, get_row, cur_user


def hash_pwd(pwd, salt=None):
    salt = salt or os.urandom(8).hex()
    h = hashlib.pbkdf2_hmac("sha256", pwd.encode(), salt.encode(), 50000).hex()
    return h, salt


def login(username, pwd):
    u = q1("SELECT * FROM sys_user WHERE username=?", (username.strip(),))
    t = datetime.now()
    if not u or u["status"] != "启用":
        audit("登录", username, "失败", "账号不存在或已停用")
        raise BizError("用户名或密码错误")
    if u["lock_until"] and u["lock_until"] > t.strftime("%Y-%m-%d %H:%M:%S"):
        raise BizError(f"密码错误次数太多，账号已锁定到 {u['lock_until'][11:16]}")
    h, _ = hash_pwd(pwd, u["salt"])
    if h != u["pwd_hash"]:
        n = u["fail_count"] + 1
        lock = None
        if n >= 5:
            lock = (t + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
            n = 0
        exe("UPDATE sys_user SET fail_count=?, lock_until=? WHERE id=?", (n, lock, u["id"]))
        session["user"] = None
        audit("登录", username, "失败", "密码错误" + ("，账号锁定 10 分钟" if lock else ""))
        raise BizError("用户名或密码错误" + ("，连续错 5 次，账号锁定 10 分钟" if lock else ""))
    exe("UPDATE sys_user SET fail_count=0, lock_until=NULL WHERE id=?", (u["id"],))
    session["user"] = {k: u[k] for k in ("id", "username", "name", "role", "org_unit")}
    audit("登录", username)
    return session["user"]


def logout():
    if session["user"]:
        audit("退出", session["user"]["username"])
    session["user"] = None


@op("修改密码")
def change_pwd(old, new):
    u = get_row("sys_user", cur_user()["id"], "用户")
    if hash_pwd(old, u["salt"])[0] != u["pwd_hash"]:
        raise BizError("原密码不对")
    if len(new) < 6:
        raise BizError("新密码至少 6 位")
    h, s = hash_pwd(new)
    exe("UPDATE sys_user SET pwd_hash=?, salt=? WHERE id=?", (h, s, u["id"]))
    audit("修改密码", u["username"])


def list_users(kw="", role="", page_no=1, size=config.PAGE_SIZE):
    need("user.manage")
    sql = "SELECT id, username, name, role, org_unit, status, created_at FROM sys_user WHERE 1=1"
    args = []
    if kw:
        sql += " AND (username LIKE ? OR name LIKE ?)"
        args += [f"%{kw}%", f"%{kw}%"]
    if role:
        sql += " AND role=?"
        args.append(role)
    return page(sql + " ORDER BY id", args, page_no, size)


@op("保存用户")
def save_user(d, uid=None):
    need("user.manage")
    for k, label in (("username", "账号"), ("name", "姓名"), ("role", "角色")):
        if not str(d.get(k) or "").strip():
            raise BizError(f"{label}不能为空")
    if d["role"] not in config.ROLES:
        raise BizError("角色不对")
    if d["role"] == "活动组织方" and not (d.get("org_unit") or "").strip():
        raise BizError("活动组织方账号必须填写所属单位")
    if q1("SELECT id FROM sys_user WHERE username=? AND id<>?", (d["username"], uid or 0)):
        raise Duplicate(f"账号 {d['username']} 已存在")
    if uid is None:
        h, s = hash_pwd("123456")
        uid = exe("INSERT INTO sys_user(username,name,role,org_unit,pwd_hash,salt,created_at) VALUES (?,?,?,?,?,?,?)",
                  (d["username"], d["name"], d["role"], d.get("org_unit"), h, s, now()))
        audit("新增用户", d["username"], detail=f"角色 {d['role']}，初始密码 123456")
    else:
        exe("UPDATE sys_user SET username=?, name=?, role=?, org_unit=? WHERE id=?",
            (d["username"], d["name"], d["role"], d.get("org_unit"), uid))
        audit("修改用户", d["username"])
    return uid


@op("停用/启用用户")
def toggle_user(uid):
    need("user.manage")
    u = get_row("sys_user", uid, "用户")
    if uid == cur_user()["id"]:
        raise BizError("不能停用自己当前登录的账号")
    new = "停用" if u["status"] == "启用" else "启用"
    exe("UPDATE sys_user SET status=? WHERE id=?", (new, uid))
    audit(f"{new}用户", u["username"])


@op("重置密码")
def reset_pwd(uid):
    need("user.manage")
    u = get_row("sys_user", uid, "用户")
    h, s = hash_pwd("123456")
    exe("UPDATE sys_user SET pwd_hash=?, salt=?, fail_count=0, lock_until=NULL WHERE id=?", (h, s, uid))
    audit("重置密码", u["username"])


def list_audit(kw="", result="", date_from="", date_to="", page_no=1, size=config.PAGE_SIZE):
    need("audit.view")
    sql = "SELECT * FROM audit_log WHERE 1=1"
    args = []
    if kw:
        sql += " AND (username LIKE ? OR action LIKE ? OR target LIKE ?)"
        args += [f"%{kw}%"] * 3
    if result:
        sql += " AND result=?"
        args.append(result)
    if date_from:
        sql += " AND created_at>=?"
        args.append(date_from)
    if date_to:
        sql += " AND created_at<=?"
        args.append(date_to + " 23:59:59")
    return page(sql + " ORDER BY id DESC", args, page_no, size)
