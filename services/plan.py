# 疏散预案（带版本）
import json

import config
from db import q, q1, val, exe, tx, now, page
from services.common import (BizError, RuleError, Conflict, NoPermission, need, op, audit, flow,
                             change_status, get_row, cur_user, is_org)
from services.basic import exits_of


def list_plans(building_id=None, status="", kw="", page_no=1, size=config.PAGE_SIZE):
    sql = ("SELECT p.*, b.name AS building_name, c.activity, c.people, c.org_unit FROM plan p "
           "JOIN building b ON p.building_id=b.id JOIN crowd c ON p.crowd_id=c.id WHERE 1=1")
    args = []
    if is_org():
        sql += " AND c.org_unit=?"
        args.append(cur_user()["org_unit"])
    if building_id:
        sql += " AND p.building_id=?"
        args.append(building_id)
    if status:
        sql += " AND p.status=?"
        args.append(status)
    if kw:
        sql += " AND (p.name LIKE ? OR p.plan_no LIKE ?)"
        args += [f"%{kw}%", f"%{kw}%"]
    return page(sql + " ORDER BY p.plan_no DESC, p.version DESC", args, page_no, size)


def published_plans(crowd_id):
    return q("SELECT * FROM plan WHERE crowd_id=? AND status='已发布' ORDER BY plan_no", (crowd_id,))


def get_plan(pid):
    p = get_row("plan", pid, "预案")
    p["open_exits"] = json.loads(p["open_exits"] or "[]")
    p["allocation"] = json.loads(p["allocation"] or "{}")
    return p


def _own(p):
    if is_org():
        c = q1("SELECT org_unit FROM crowd WHERE id=?", (p["crowd_id"],))
        if not c or c["org_unit"] != cur_user()["org_unit"]:
            raise NoPermission("只能操作本单位的预案")


def check_plan(d):
    if not str(d.get("name") or "").strip():
        raise BizError("预案名称不能为空")
    crowd = get_row("crowd", d["crowd_id"], "人群登记")
    if crowd["status"] != "已登记":
        raise RuleError("只能给已登记（审核通过）的活动编制预案")
    if is_org() and crowd["org_unit"] != cur_user()["org_unit"]:
        raise NoPermission("只能给本单位的活动编制预案")
    d["building_id"] = crowd["building_id"]
    exits = {e["id"]: e for e in exits_of(crowd["building_id"])}
    opened = [int(x) for x in d.get("open_exits") or []]
    if not opened:
        raise BizError("至少要开放一个出口")
    for x in opened:
        if x not in exits:
            raise RuleError("选择的出口不存在或已停用，请刷新")
    if d.get("strategy") not in config.STRATEGIES:
        raise BizError("请选择引导策略")
    try:
        d["delay"] = float(d.get("delay") or 0)
    except ValueError:
        raise BizError("响应延迟必须是数字")
    if d["delay"] < 0 or d["delay"] > 120:
        raise BizError("响应延迟在 0~120 秒之间")
    cap = sum(exits[x]["capacity"] for x in opened)
    if crowd["people"] > cap:
        raise RuleError(f"开放的出口额定容量合计 {cap} 人，不够疏散 {crowd['people']} 人，请多开几个出口")
    alloc = {}
    if d["strategy"] == "指定分配":
        total = 0
        for x in opened:
            n = int((d.get("allocation") or {}).get(str(x), 0) or 0)
            if n < 0:
                raise BizError("分配人数不能为负数")
            if n > exits[x]["capacity"]:
                raise RuleError(f"出口 {exits[x]['name']} 分配了 {n} 人，超过额定容量 {exits[x]['capacity']} 人，"
                                f"多了 {n - exits[x]['capacity']} 人")
            alloc[str(x)] = n
            total += n
        if total != crowd["people"]:
            raise RuleError(f"各出口分配人数合计 {total}，和登记人数 {crowd['people']} 对不上")
    d["open_exits"] = opened
    d["allocation"] = alloc
    return crowd


def _next_plan_no():
    n = val("SELECT COUNT(DISTINCT plan_no) FROM plan") or 0
    while True:
        n += 1
        no = f"YA-{n:04d}"
        if not q1("SELECT id FROM plan WHERE plan_no=?", (no,)):
            return no


@op("保存预案")
def save_plan(d, pid=None, row_ver=None):
    need("plan.edit")
    check_plan(d)
    oe = json.dumps(d["open_exits"])
    al = json.dumps(d["allocation"], ensure_ascii=False)
    with tx():
        if pid is None:
            no = _next_plan_no()
            pid = exe("INSERT INTO plan(plan_no,version,name,building_id,crowd_id,open_exits,strategy,allocation,"
                      "delay,remark,status,creator,created_at,updated_at) VALUES (?,1,?,?,?,?,?,?,?,?,'草稿',?,?,?)",
                      (no, d["name"], d["building_id"], d["crowd_id"], oe, d["strategy"], al, d["delay"],
                       d.get("remark"), cur_user()["name"], now(), now()))
            flow("预案", pid, "新建 V1", "", "草稿")
            audit("新增预案", no)
        else:
            p = get_row("plan", pid, "预案")
            _own(p)
            if p["status"] not in ("草稿", "已驳回"):
                raise BizError(f"当前状态是“{p['status']}”，不能直接修改。已发布的预案请用“修订”生成新版本")
            n = exe("UPDATE plan SET name=?,crowd_id=?,building_id=?,open_exits=?,strategy=?,allocation=?,delay=?,"
                    "remark=?,status='草稿',updated_at=?,row_ver=row_ver+1 WHERE id=? AND row_ver=?",
                    (d["name"], d["crowd_id"], d["building_id"], oe, d["strategy"], al, d["delay"],
                     d.get("remark"), now(), pid, row_ver if row_ver else p["row_ver"]))
            if n == 0:
                raise Conflict()
            if p["status"] != "草稿":
                flow("预案", pid, "修改", p["status"], "草稿")
            audit("修改预案", f"{p['plan_no']} V{p['version']}")
    return pid


@op("提交预案")
def submit_plan(pid, row_ver=None):
    need("plan.edit")
    p = get_plan(pid)
    _own(p)
    with tx():
        check_plan(dict(p))  # 提交时再校验一遍，期间出口可能被停用了
        change_status("plan", "预案", pid, ["草稿"], "待审核", "提交审核", row_ver=row_ver,
                      extra={"updated_at": now()})


@op("撤回预案")
def withdraw_plan(pid):
    need("plan.edit")
    _own(get_row("plan", pid, "预案"))
    with tx():
        change_status("plan", "预案", pid, ["待审核"], "草稿", "撤回", extra={"updated_at": now()})


@op("审核预案")
def audit_plan(pid, ok, opinion, row_ver=None):
    need("plan.audit")
    if not ok and not opinion.strip():
        raise BizError("驳回时必须填写意见")
    p = get_plan(pid)
    with tx():
        if not ok:
            change_status("plan", "预案", pid, ["待审核"], "已驳回", "驳回", opinion, row_ver,
                          {"updated_at": now()})
            return
        check_plan(dict(p))
        # 同一个预案编号只能有一个已发布版本，老的转成历史版本
        for old in q("SELECT id FROM plan WHERE plan_no=? AND status='已发布' AND id<>?", (p["plan_no"], pid)):
            change_status("plan", "预案", old["id"], ["已发布"], "历史版本",
                          f"被 V{p['version']} 替代", extra={"updated_at": now()})
        change_status("plan", "预案", pid, ["待审核"], "已发布", "审核通过并发布", opinion, row_ver,
                      {"updated_at": now()})


@op("修订预案")
def revise_plan(pid):
    need("plan.edit")
    p = get_plan(pid)
    _own(p)
    if p["status"] != "已发布":
        raise BizError("只有已发布的预案才需要修订，草稿可以直接修改")
    if q1("SELECT id FROM plan WHERE plan_no=? AND status IN ('草稿','待审核','已驳回')", (p["plan_no"],)):
        raise BizError("这个预案已经有一个没发布的新版本了，请先处理那个版本")
    ver = (val("SELECT MAX(version) FROM plan WHERE plan_no=?", (p["plan_no"],)) or 0) + 1
    with tx():
        nid = exe("INSERT INTO plan(plan_no,version,name,building_id,crowd_id,open_exits,strategy,allocation,delay,"
                  "remark,status,creator,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,'草稿',?,?,?)",
                  (p["plan_no"], ver, p["name"], p["building_id"], p["crowd_id"], json.dumps(p["open_exits"]),
                   p["strategy"], json.dumps(p["allocation"]), p["delay"], p["remark"], cur_user()["name"],
                   now(), now()))
        flow("预案", nid, f"由 V{p['version']} 修订生成 V{ver}", "", "草稿")
        audit("修订预案", f"{p['plan_no']} V{ver}")
    return nid


@op("停用预案")
def disable_plan(pid):
    need("plan.audit")
    with tx():
        change_status("plan", "预案", pid, ["已发布"], "已停用", "停用", extra={"updated_at": now()})
