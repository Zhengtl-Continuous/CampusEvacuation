# 业务层公用的东西：异常、当前用户、权限、审计、流转记录、参数
import functools

import config
from db import q1, exe, now, conn


class BizError(Exception):
    """业务异常，界面上直接把 message 弹给用户"""


class NoPermission(BizError):
    pass


class NotFound(BizError):
    pass


class Conflict(BizError):
    def __init__(self, msg="数据已被其他用户修改，请刷新后再试"):
        super().__init__(msg)


class Duplicate(BizError):
    pass


class RuleError(BizError):
    pass


session = {"user": None}


def cur_user():
    return session["user"] or {"username": "system", "name": "系统", "role": "系统", "org_unit": None}


def who():
    u = cur_user()
    return f"{u['name']}（{u['role']}）"


def can(perm):
    return cur_user()["role"] in config.PERMS.get(perm, [])


def need(perm):
    if not can(perm):
        raise NoPermission("当前角色没有该操作权限")


def is_org():
    return cur_user()["role"] == "活动组织方"


def audit(action, target="", result="成功", detail=""):
    u = cur_user()
    exe("INSERT INTO audit_log(username, role, action, target, result, detail, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (u["username"], u["role"], action, target, result, detail, now()))


def flow(biz, biz_id, action, from_s, to_s, opinion=""):
    exe("INSERT INTO flow_log(biz_type, biz_id, action, from_status, to_status, operator, opinion, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)", (biz, biz_id, action, from_s, to_s, who(), opinion, now()))


def op(name):
    """业务操作失败时（包括越权）补一条失败的审计日志"""
    def deco(fn):
        @functools.wraps(fn)
        def wrap(*a, **kw):
            try:
                return fn(*a, **kw)
            except BizError as e:
                if not conn().in_transaction:
                    audit(name, "", "失败", str(e))
                raise
        return wrap
    return deco


def get_row(table, rid, label="记录"):
    row = q1(f"SELECT * FROM {table} WHERE id=?", (rid,))
    if not row:
        raise NotFound(f"{label}不存在或已被删除，请刷新列表")
    return row


def change_status(table, biz, rid, allowed, to, action, opinion="", row_ver=None, extra=None):
    """通用的状态变更：检查当前状态、乐观锁、记流转和审计。调用方自己开事务"""
    row = get_row(table, rid)
    if row["status"] not in allowed:
        raise BizError(f"当前状态是“{row['status']}”，不能{action}")
    if row_ver is not None and row["row_ver"] != row_ver:
        raise Conflict()
    sets = ["status=?", "row_ver=row_ver+1"]
    args = [to]
    for k, v in (extra or {}).items():
        sets.append(f"{k}=?")
        args.append(v)
    n = exe(f"UPDATE {table} SET {', '.join(sets)} WHERE id=? AND row_ver=?",
            args + [rid, row["row_ver"]])
    if n == 0:
        raise Conflict()
    flow(biz, rid, action, row["status"], to, opinion)
    audit(action, f"{biz}#{rid}", detail=opinion)
    return row


_params = {}


def param(key, cast=float):
    if key not in _params:
        r = q1("SELECT value FROM sys_param WHERE key=?", (key,))
        _params[key] = r["value"] if r else config.DEFAULT_PARAMS.get(key)
    v = _params[key]
    return cast(v) if cast else v


def set_param(key, value):
    need("param.edit")
    exe("INSERT OR REPLACE INTO sys_param(key, value) VALUES (?,?)", (key, str(value)))
    _params.pop(key, None)
    audit("修改系统参数", key, detail=str(value))


def all_params():
    return {k: param(k, None) for k in config.DEFAULT_PARAMS}


def flow_list(biz, biz_id):
    from db import q
    return q("SELECT * FROM flow_log WHERE biz_type=? AND biz_id=? ORDER BY id DESC", (biz, biz_id))
