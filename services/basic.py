# 建筑、出口、人群登记
import sqlite3
from datetime import datetime

import config
from db import q, q1, val, exe, tx, now, page
from services.common import (BizError, Duplicate, RuleError, Conflict, need, op, audit,
                             flow, change_status, get_row, cur_user, is_org)


def _num(v, name, positive=True, integer=False):
    try:
        x = int(v) if integer else float(v)
    except (TypeError, ValueError):
        raise BizError(f"{name}必须是数字")
    if positive and x <= 0:
        raise BizError(f"{name}必须大于 0")
    return x


def _need_text(d, keys):
    for k, label in keys:
        if not str(d.get(k) or "").strip():
            raise BizError(f"{label}不能为空")


def _time(s, label):
    try:
        return datetime.strptime(str(s).strip(), "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M")
    except ValueError:
        raise BizError(f"{label}格式不对，应为 2026-12-01 19:00 这种格式")


# ---------------- 建筑 ----------------

def list_buildings(kw="", btype="", status="", page_no=1, size=config.PAGE_SIZE):
    sql = "SELECT * FROM building WHERE 1=1"
    args = []
    if kw:
        sql += " AND (code LIKE ? OR name LIKE ?)"
        args += [f"%{kw}%", f"%{kw}%"]
    if btype:
        sql += " AND btype=?"
        args.append(btype)
    if status:
        sql += " AND status=?"
        args.append(status)
    return page(sql + " ORDER BY id", args, page_no, size)


def building_options(only_enabled=True):
    sql = "SELECT id, code, name, length, width, max_people FROM building"
    if only_enabled:
        sql += " WHERE status='启用'"
    return q(sql + " ORDER BY id")


def check_building(d, bid=None):
    _need_text(d, [("code", "建筑编号"), ("name", "建筑名称")])
    d["length"] = _num(d.get("length"), "长度")
    d["width"] = _num(d.get("width"), "宽度")
    d["max_people"] = _num(d.get("max_people"), "核定容纳人数", integer=True)
    if q1("SELECT id FROM building WHERE code=? AND id<>?", (d["code"], bid or 0)):
        raise Duplicate(f"建筑编号 {d['code']} 已存在")
    if q1("SELECT id FROM building WHERE campus=? AND name=? AND id<>?",
          (d.get("campus") or "", d["name"], bid or 0)):
        raise Duplicate(f"{d.get('campus') or ''}已经有叫“{d['name']}”的建筑了")


@op("保存建筑")
def save_building(d, bid=None, row_ver=None):
    need("base.edit")
    check_building(d, bid)
    u = cur_user()["name"]
    with tx():
        if bid is None:
            bid = exe("INSERT INTO building(code,name,btype,campus,length,width,max_people,remark,updated_by,updated_at) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (d["code"], d["name"], d.get("btype"), d.get("campus"), d["length"], d["width"],
                       d["max_people"], d.get("remark"), u, now()))
            audit("新增建筑", d["code"])
        else:
            old = get_row("building", bid, "建筑")
            # 改小了尺寸，要看看出口是不是还放得下
            for e in q("SELECT * FROM exit WHERE building_id=? AND status='启用'", (bid,)):
                wall = d["width"] if e["side"] in ("东", "西") else d["length"]
                if e["pos"] + e["width"] > wall:
                    raise RuleError(f"出口 {e['name']} 会超出墙的长度，请先调整出口位置")
            n = exe("UPDATE building SET code=?,name=?,btype=?,campus=?,length=?,width=?,max_people=?,remark=?,"
                    "updated_by=?,updated_at=?,row_ver=row_ver+1 WHERE id=? AND row_ver=?",
                    (d["code"], d["name"], d.get("btype"), d.get("campus"), d["length"], d["width"],
                     d["max_people"], d.get("remark"), u, now(), bid, row_ver if row_ver else old["row_ver"]))
            if n == 0:
                raise Conflict()
            audit("修改建筑", d["code"])
    return bid


@op("停用/启用建筑")
def toggle_building(bid):
    need("base.edit")
    b = get_row("building", bid, "建筑")
    if b["status"] == "启用":
        busy = q1("SELECT activity FROM crowd WHERE building_id=? AND status IN ('待审核','已登记') "
                  "AND end_time>=?", (bid, datetime.now().strftime("%Y-%m-%d %H:%M")))
        if busy:
            raise RuleError(f"活动“{busy['activity']}”还没结束，不能停用这栋建筑")
        if q1("SELECT id FROM simulation WHERE building_id=? AND status IN ('排队中','运行中')", (bid,)):
            raise RuleError("这栋建筑还有正在运行的仿真任务，不能停用")
        new = "停用"
    else:
        new = "启用"
    exe("UPDATE building SET status=?, row_ver=row_ver+1, updated_at=? WHERE id=?", (new, now(), bid))
    audit(f"{new}建筑", b["code"])
    return new


# ---------------- 出口 ----------------

def list_exits(building_id=None, status="", kw="", page_no=1, size=config.PAGE_SIZE):
    sql = ("SELECT e.*, b.name AS building_name FROM exit e JOIN building b ON e.building_id=b.id WHERE 1=1")
    args = []
    if building_id:
        sql += " AND e.building_id=?"
        args.append(building_id)
    if status:
        sql += " AND e.status=?"
        args.append(status)
    if kw:
        sql += " AND (e.code LIKE ? OR e.name LIKE ?)"
        args += [f"%{kw}%", f"%{kw}%"]
    return page(sql + " ORDER BY e.building_id, e.id", args, page_no, size)


def exits_of(building_id, only_enabled=True):
    sql = "SELECT * FROM exit WHERE building_id=?"
    if only_enabled:
        sql += " AND status='启用'"
    return q(sql + " ORDER BY id", (building_id,))


def capacity_total(building_id, override=None):
    """启用出口的额定容量合计。override = {exit_id: 新容量或 None(表示停用)}"""
    total = 0
    override = override or {}
    for e in exits_of(building_id, only_enabled=False):
        if e["id"] in override:
            c = override[e["id"]]
            total += c or 0
        elif e["status"] == "启用":
            total += e["capacity"]
    return total


def peak_people(building_id, exclude=None, extra=None):
    """同一建筑里时间有重叠的活动（已登记+待审核）人数合计的最大值。
    extra = (开始, 结束, 人数) 表示把一条还没入库的登记也算进去"""
    rows = q("SELECT id, start_time, end_time, people FROM crowd WHERE building_id=? "
             "AND status IN ('待审核','已登记') AND id<>?", (building_id, exclude or 0))
    items = [(r["start_time"], r["end_time"], r["people"]) for r in rows]
    if extra:
        items.append(extra)
    best = 0
    for s, _, _ in items:
        # 区间重叠的最大值一定出现在某个开始时刻
        tot = sum(p for s2, e2, p in items if s2 <= s < e2)
        best = max(best, tot)
    return best


def check_capacity(building_id, extra=None, exclude=None, override=None):
    b = get_row("building", building_id, "建筑")
    cap = capacity_total(building_id, override)
    peak = peak_people(building_id, exclude, extra)
    if peak > b["max_people"]:
        raise RuleError(f"同一时段{b['name']}的登记人数合计 {peak} 人，超过建筑核定容纳人数 {b['max_people']} 人")
    if peak > cap:
        raise RuleError(f"同一时段{b['name']}的登记人数合计 {peak} 人，超过启用出口额定容量合计 {cap} 人，"
                        f"还差 {peak - cap} 人的出口容量")
    return cap, peak


def check_exit(d, eid=None):
    _need_text(d, [("code", "出口编号"), ("name", "出口名称"), ("side", "所在墙面")])
    if d["side"] not in config.SIDES:
        raise BizError("所在墙面只能是 东/南/西/北")
    d["pos"] = _num(d.get("pos"), "距墙角距离", positive=False)
    d["width"] = _num(d.get("width"), "出口宽度")
    d["capacity"] = _num(d.get("capacity"), "额定容量", integer=True)
    if d["pos"] < 0:
        raise BizError("距墙角距离不能小于 0")
    b = get_row("building", d["building_id"], "所属建筑")
    if b["status"] != "启用":
        raise RuleError("所属建筑已停用")
    wall = b["width"] if d["side"] in ("东", "西") else b["length"]
    if d["pos"] + d["width"] > wall:
        raise RuleError(f"出口超出了{d['side']}墙的长度（{wall} m）")
    if q1("SELECT id FROM exit WHERE code=? AND id<>?", (d["code"], eid or 0)):
        raise Duplicate(f"出口编号 {d['code']} 已存在")
    for e in q("SELECT * FROM exit WHERE building_id=? AND side=? AND status='启用' AND id<>?",
               (d["building_id"], d["side"], eid or 0)):
        if d["pos"] < e["pos"] + e["width"] and e["pos"] < d["pos"] + d["width"]:
            raise RuleError(f"和出口 {e['name']} 的位置重叠了")


def suggest_capacity(width, minutes=4):
    # 参考值：每米宽每分钟大约通过 60 人，允许疏散时间按 4 分钟算
    return int(round(float(width) * 60 * minutes / 10.0) * 10)


@op("保存出口")
def save_exit(d, eid=None, row_ver=None):
    need("base.edit")
    check_exit(d, eid)
    u = cur_user()["name"]
    with tx():
        if eid is None:
            eid = exe("INSERT INTO exit(code,building_id,name,side,pos,width,capacity,updated_by,updated_at) "
                      "VALUES (?,?,?,?,?,?,?,?,?)",
                      (d["code"], d["building_id"], d["name"], d["side"], d["pos"], d["width"],
                       d["capacity"], u, now()))
            audit("新增出口", d["code"])
        else:
            old = get_row("exit", eid, "出口")
            if old["status"] == "启用" and d["capacity"] < old["capacity"]:
                check_capacity(old["building_id"], override={eid: d["capacity"]})
            n = exe("UPDATE exit SET code=?,name=?,side=?,pos=?,width=?,capacity=?,updated_by=?,updated_at=?,"
                    "row_ver=row_ver+1 WHERE id=? AND row_ver=?",
                    (d["code"], d["name"], d["side"], d["pos"], d["width"], d["capacity"], u, now(),
                     eid, row_ver if row_ver else old["row_ver"]))
            if n == 0:
                raise Conflict()
            audit("修改出口", d["code"])
    return eid


@op("停用/启用出口")
def toggle_exit(eid):
    need("base.edit")
    e = get_row("exit", eid, "出口")
    if e["status"] == "启用":
        try:
            check_capacity(e["building_id"], override={eid: None})
        except RuleError as ex:
            raise RuleError(f"停用失败：{ex}")
        new = "停用"
    else:
        tmp = dict(e)
        check_exit(tmp, eid)
        new = "启用"
    exe("UPDATE exit SET status=?, row_ver=row_ver+1, updated_at=? WHERE id=?", (new, now(), eid))
    audit(f"{new}出口", e["code"])
    return new


# ---------------- 人群登记 ----------------

def list_crowds(building_id=None, status="", kw="", page_no=1, size=config.PAGE_SIZE):
    sql = ("SELECT c.*, b.name AS building_name FROM crowd c JOIN building b ON c.building_id=b.id WHERE 1=1")
    args = []
    if is_org():
        sql += " AND c.org_unit=?"
        args.append(cur_user()["org_unit"])
    if building_id:
        sql += " AND c.building_id=?"
        args.append(building_id)
    if status:
        sql += " AND c.status=?"
        args.append(status)
    if kw:
        sql += " AND (c.activity LIKE ? OR c.code LIKE ?)"
        args += [f"%{kw}%", f"%{kw}%"]
    return page(sql + " ORDER BY c.id DESC", args, page_no, size)


def crowd_options(building_id=None, status="已登记"):
    sql = "SELECT c.*, b.name AS building_name FROM crowd c JOIN building b ON c.building_id=b.id WHERE c.status=?"
    args = [status]
    if building_id:
        sql += " AND c.building_id=?"
        args.append(building_id)
    if is_org():
        sql += " AND c.org_unit=?"
        args.append(cur_user()["org_unit"])
    return q(sql + " ORDER BY c.id DESC", args)


def _own(c):
    if is_org() and c["org_unit"] != cur_user()["org_unit"]:
        from services.common import NoPermission
        raise NoPermission("只能操作本单位的数据")


def check_crowd(d, cid=None):
    _need_text(d, [("activity", "活动名称"), ("org_unit", "组织单位")])
    if not d.get("building_id"):
        raise BizError("请选择所在建筑")
    d["people"] = _num(d.get("people"), "人数", integer=True)
    d["start_time"] = _time(d.get("start_time"), "开始时间")
    d["end_time"] = _time(d.get("end_time"), "结束时间")
    if d["end_time"] <= d["start_time"]:
        raise BizError("结束时间要晚于开始时间")
    if d.get("distribution") not in config.DISTRIBUTIONS:
        raise BizError("请选择人群分布方式")
    b = get_row("building", d["building_id"], "建筑")
    if b["status"] != "启用":
        raise RuleError("所选建筑已停用")
    dup = q1("SELECT code FROM crowd WHERE building_id=? AND activity=? AND status<>'已停用' "
             "AND start_time<? AND ?<end_time AND id<>?",
             (d["building_id"], d["activity"], d["end_time"], d["start_time"], cid or 0))
    if dup:
        raise Duplicate(f"同一建筑同一时段已经登记过“{d['activity']}”（{dup['code']}）")


def _new_code(prefix, table, col="code"):
    day = datetime.now().strftime("%Y%m%d")
    n = val(f"SELECT COUNT(*) FROM {table} WHERE {col} LIKE ?", (f"{prefix}{day}%",)) or 0
    return f"{prefix}{day}{n + 1:03d}"


@op("保存人群登记")
def save_crowd(d, cid=None, row_ver=None):
    need("crowd.edit")
    if is_org():
        d["org_unit"] = cur_user()["org_unit"]
    check_crowd(d, cid)
    with tx():
        if cid is None:
            code = _new_code("RQ", "crowd")
            cid = exe("INSERT INTO crowd(code,activity,building_id,org_unit,people,ctype,distribution,start_time,"
                      "end_time,status,creator,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,'草稿',?,?,?)",
                      (code, d["activity"], d["building_id"], d["org_unit"], d["people"], d.get("ctype"),
                       d["distribution"], d["start_time"], d["end_time"], cur_user()["name"], now(), now()))
            flow("人群登记", cid, "新建", "", "草稿")
            audit("新增人群登记", code)
        else:
            c = get_row("crowd", cid, "人群登记")
            _own(c)
            if c["status"] not in ("草稿", "已驳回"):
                raise BizError(f"当前状态是“{c['status']}”，不能修改（已提交的请先撤回）")
            n = exe("UPDATE crowd SET activity=?,building_id=?,people=?,ctype=?,distribution=?,start_time=?,"
                    "end_time=?,status='草稿',updated_at=?,row_ver=row_ver+1 WHERE id=? AND row_ver=?",
                    (d["activity"], d["building_id"], d["people"], d.get("ctype"), d["distribution"],
                     d["start_time"], d["end_time"], now(), cid, row_ver if row_ver else c["row_ver"]))
            if n == 0:
                raise Conflict()
            if c["status"] != "草稿":
                flow("人群登记", cid, "修改", c["status"], "草稿")
            audit("修改人群登记", c["code"])
    return cid


@op("提交人群登记")
def submit_crowd(cid, row_ver=None):
    need("crowd.edit")
    c = get_row("crowd", cid, "人群登记")
    _own(c)
    with tx():
        check_capacity(c["building_id"], extra=(c["start_time"], c["end_time"], c["people"]), exclude=cid)
        change_status("crowd", "人群登记", cid, ["草稿"], "待审核", "提交审核", row_ver=row_ver,
                      extra={"updated_at": now()})


@op("撤回人群登记")
def withdraw_crowd(cid):
    need("crowd.edit")
    c = get_row("crowd", cid, "人群登记")
    _own(c)
    with tx():
        change_status("crowd", "人群登记", cid, ["待审核"], "草稿", "撤回", extra={"updated_at": now()})


@op("审核人群登记")
def audit_crowd(cid, ok, opinion, row_ver=None):
    need("crowd.audit")
    if not ok and not opinion.strip():
        raise BizError("驳回时必须填写意见")
    c = get_row("crowd", cid, "人群登记")
    with tx():
        if ok:
            # 审核期间可能别的登记先通过了，再查一次容量
            check_capacity(c["building_id"], extra=(c["start_time"], c["end_time"], c["people"]), exclude=cid)
        change_status("crowd", "人群登记", cid, ["待审核"], "已登记" if ok else "已驳回",
                      "审核通过" if ok else "驳回", opinion, row_ver, {"updated_at": now()})


@op("停用人群登记")
def disable_crowd(cid):
    need("crowd.audit")
    with tx():
        if q1("SELECT id FROM simulation WHERE crowd_id=? AND status IN ('排队中','运行中')", (cid,)):
            raise RuleError("这场活动还有仿真任务在运行，稍后再停用")
        change_status("crowd", "人群登记", cid, ["已登记"], "已停用", "停用", extra={"updated_at": now()})
