# 仿真任务、瓶颈标记、结果确认、预案对比
import json
import sqlite3
from datetime import datetime, timedelta

import config
from db import q, q1, val, exe, tx, now, page
from services.common import (BizError, RuleError, NoPermission, need, op, audit, flow, change_status,
                             get_row, cur_user, is_org, param)
from services.basic import exits_of


def list_tasks(status="", building_id=None, crowd_id=None, page_no=1, size=config.PAGE_SIZE):
    sql = ("SELECT s.*, p.plan_no, p.version, p.name AS plan_name, c.activity, c.org_unit, b.name AS building_name "
           "FROM simulation s JOIN plan p ON s.plan_id=p.id JOIN crowd c ON s.crowd_id=c.id "
           "JOIN building b ON s.building_id=b.id WHERE 1=1")
    args = []
    if is_org():
        sql += " AND c.org_unit=?"
        args.append(cur_user()["org_unit"])
    if status:
        sql += " AND s.status=?"
        args.append(status)
    if building_id:
        sql += " AND s.building_id=?"
        args.append(building_id)
    if crowd_id:
        sql += " AND s.crowd_id=?"
        args.append(crowd_id)
    return page(sql + " ORDER BY s.id DESC", args, page_no, size)


def get_task(sid):
    s = q1("SELECT s.*, p.plan_no, p.version, p.name AS plan_name, c.activity, c.org_unit, c.people, "
           "b.name AS building_name, b.length, b.width FROM simulation s JOIN plan p ON s.plan_id=p.id "
           "JOIN crowd c ON s.crowd_id=c.id JOIN building b ON s.building_id=b.id WHERE s.id=?", (sid,))
    if not s:
        raise BizError("仿真任务不存在，请刷新")
    if is_org() and s["org_unit"] != cur_user()["org_unit"]:
        raise NoPermission("只能查看本单位活动的仿真结果")
    s["res"] = json.loads(s["result"]) if s["result"] else None
    return s


@op("发起仿真")
def create_batch(crowd_id, plan_ids, opts, token):
    """一个预案一个任务。token 是这次点击生成的请求令牌，重复提交时直接返回已有的任务"""
    need("sim.run")
    if not plan_ids:
        raise BizError("至少选一个预案")
    old = q("SELECT id FROM simulation WHERE request_token=? ORDER BY id", (token,))
    if old:
        raise BizError("该任务已提交，请勿重复操作")
    crowd = get_row("crowd", crowd_id, "人群登记")
    if crowd["status"] != "已登记":
        raise RuleError("这场活动的登记还没审核通过")
    duration = float(opts.get("duration", 60))
    if not 10 <= duration <= 600:
        raise BizError("仿真时长要在 10~600 秒之间")
    batch = "B" + datetime.now().strftime("%y%m%d%H%M%S") + token[:4].upper()
    ids = []
    try:
        with tx():
            for i, pid in enumerate(plan_ids):
                p = get_row("plan", pid, "预案")
                if p["status"] != "已发布":
                    raise RuleError(f"预案 {p['plan_no']} V{p['version']} 不是已发布状态，不能用来仿真")
                if p["crowd_id"] != crowd_id:
                    raise RuleError("所选预案不属于这场活动")
                seq = (val("SELECT COALESCE(MAX(id), 0) FROM simulation") or 0) + 1
                task_no = f"S{datetime.now().strftime('%y%m%d')}{seq:04d}"
                sid = exe("INSERT INTO simulation(task_no,batch_no,plan_id,crowd_id,building_id,duration,dt,cell,"
                          "status,request_token,creator,created_at,status_at) VALUES (?,?,?,?,?,?,?,?,'排队中',?,?,?,?)",
                          (task_no, batch, pid, crowd_id, crowd["building_id"], duration,
                           float(opts.get("dt", 0.3)), float(opts.get("cell", 0.4)), token,
                           cur_user()["name"], now(), now()))
                flow("仿真", sid, "发起仿真", "", "排队中", f"批次 {batch}")
                ids.append(sid)
            audit("发起仿真", batch, detail=f"{len(ids)} 个预案")
    except sqlite3.IntegrityError as e:
        if "request_token" in str(e):
            raise BizError("该任务已提交，请勿重复操作")
        raise BizError(f"保存任务失败，请重试（{e}）")
    return ids


def build_task(sid, workers_timeout=None):
    """拼出给子进程用的参数，子进程里不碰数据库"""
    s = q1("SELECT * FROM simulation WHERE id=?", (sid,))
    p = q1("SELECT * FROM plan WHERE id=?", (s["plan_id"],))
    c = q1("SELECT * FROM crowd WHERE id=?", (s["crowd_id"],))
    b = q1("SELECT * FROM building WHERE id=?", (s["building_id"],))
    opened = json.loads(p["open_exits"])
    exits = [dict(id=e["id"], name=e["name"], side=e["side"], pos=e["pos"], width=e["width"],
                  capacity=e["capacity"]) for e in exits_of(b["id"]) if e["id"] in opened]
    return {
        "task_id": sid, "task_no": s["task_no"],
        "length": b["length"], "width": b["width"], "exits": exits,
        "people": c["people"], "distribution": c["distribution"],
        "strategy": p["strategy"], "allocation": json.loads(p["allocation"] or "{}"), "delay": p["delay"],
        "duration": s["duration"], "dt": s["dt"], "cell": s["cell"],
        "timeout": param("sim_timeout"), "seed": sid,
        "bn": {"density": param("bn_density"), "min_time": param("bn_min_time"),
               "high_density": param("bn_high_density"), "high_time": param("bn_high_time"),
               "mid_density": param("bn_mid_density")},
        "out_dir": config.RESULT_DIR,
    }


def set_running(sid):
    with tx():
        change_status("simulation", "仿真", sid, ["排队中"], "运行中", "开始计算",
                      extra={"started_at": now(), "status_at": now(), "error": None})


def save_result(sid, res):
    bns = res.pop("bottlenecks")
    with tx():
        exe("DELETE FROM bottleneck WHERE sim_id=?", (sid,))
        for b in bns:
            exe("INSERT INTO bottleneck(sim_id,code,x,y,area,peak_density,avg_density,duration,cells,level) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (sid, b["code"], b["x"], b["y"], b["area"], b["peak"], b["avg"], b["duration"], b["cells"], b["level"]))
        res["bn_count"] = len(bns)
        change_status("simulation", "仿真", sid, ["运行中"], "已完成", "计算完成",
                      f"60s 疏散 {res['evacuated']} 人，识别瓶颈 {len(bns)} 个",
                      extra={"result": json.dumps(res, ensure_ascii=False), "result_file": res["file"],
                             "cost": res["cost"], "progress": 1, "finished_at": now(), "status_at": now()})


def set_failed(sid, msg, timeout=False):
    to = "超时" if timeout else "失败"
    with tx():
        change_status("simulation", "仿真", sid, ["运行中", "排队中"], to, "计算" + to, msg,
                      extra={"error": msg, "finished_at": now(), "status_at": now()})


def set_cancelled(sid, msg="用户取消"):
    with tx():
        change_status("simulation", "仿真", sid, ["运行中", "排队中"], "已取消", "取消", msg,
                      extra={"finished_at": now(), "status_at": now()})


@op("重试仿真")
def retry_task(sid):
    need("sim.run")
    s = get_row("simulation", sid, "仿真任务")
    mx = int(param("max_retry"))
    if s["retries"] >= mx:
        raise RuleError(f"这个任务已经重试了 {s['retries']} 次，最多 {mx} 次")
    with tx():
        change_status("simulation", "仿真", sid, ["失败", "超时"], "排队中", "重试",
                      f"第 {s['retries'] + 1} 次重试",
                      extra={"retries": s["retries"] + 1, "error": None, "status_at": now()})


@op("取消仿真")
def cancel_task(sid):
    need("sim.run")
    s = get_row("simulation", sid, "仿真任务")
    if s["status"] not in ("排队中", "运行中"):
        raise BizError(f"当前状态是“{s['status']}”，不能取消")
    if s["status"] == "排队中":
        set_cancelled(sid)
    return s["status"]


def check_timeouts():
    """定时器调用：运行时间远超上限还没结束的任务（比如子进程挂了）标成超时"""
    limit = param("sim_timeout") + 60
    t = (datetime.now() - timedelta(seconds=limit)).strftime("%Y-%m-%d %H:%M:%S")
    n = 0
    for s in q("SELECT id FROM simulation WHERE status='运行中' AND started_at<?", (t,)):
        try:
            set_failed(s["id"], "超过超时上限未返回结果，系统自动终止", timeout=True)
            n += 1
        except BizError:
            pass
    return n


# ---------------- 瓶颈 ----------------

def bottlenecks(sid):
    return q("SELECT * FROM bottleneck WHERE sim_id=? ORDER BY id", (sid,))


@op("标记瓶颈")
def mark_bottleneck(bid, confirm, level, suggestion):
    need("bn.mark")
    b = get_row("bottleneck", bid, "瓶颈点")
    s = get_row("simulation", b["sim_id"], "仿真任务")
    if s["status"] not in ("已完成", "已退回"):
        raise BizError(f"仿真任务当前是“{s['status']}”，不能再改标记")
    if level not in config.LEVELS:
        raise BizError("请选择风险等级")
    if confirm and not suggestion.strip():
        raise BizError("确认为瓶颈时请填写整改建议")
    to = "已确认" if confirm else "已排除"
    with tx():
        change_status("bottleneck", "瓶颈", bid, ["待标记", "已确认", "已排除"], to,
                      "标记为" + ("瓶颈" if confirm else "排除"), suggestion,
                      extra={"level": level, "suggestion": suggestion, "marker": cur_user()["name"],
                             "marked_at": now()})


@op("撤回瓶颈标记")
def unmark_bottleneck(bid):
    need("bn.mark")
    b = get_row("bottleneck", bid, "瓶颈点")
    s = get_row("simulation", b["sim_id"], "仿真任务")
    if s["status"] not in ("已完成", "已退回"):
        raise BizError("已经提交确认了，要改请先撤回提交")
    with tx():
        change_status("bottleneck", "瓶颈", bid, ["已确认", "已排除"], "待标记", "撤回标记")


@op("提交结果确认")
def submit_confirm(sid):
    need("bn.mark")
    left = val("SELECT COUNT(*) FROM bottleneck WHERE sim_id=? AND status='待标记'", (sid,))
    if left:
        raise RuleError(f"还有 {left} 个瓶颈点未标记，不能提交")
    with tx():
        change_status("simulation", "仿真", sid, ["已完成", "已退回"], "待确认", "提交保卫处确认",
                      extra={"status_at": now()})


@op("撤回结果确认")
def withdraw_confirm(sid):
    need("bn.mark")
    with tx():
        change_status("simulation", "仿真", sid, ["待确认"], "已完成", "撤回提交", extra={"status_at": now()})


@op("确认演练结果")
def confirm_result(sid, ok, opinion):
    need("sim.confirm")
    if not opinion.strip():
        raise BizError("请填写" + ("确认意见" if ok else "退回原因"))
    with tx():
        change_status("simulation", "仿真", sid, ["待确认"], "已确认" if ok else "已退回",
                      "确认演练结果" if ok else "退回", opinion, extra={"status_at": now()})


# ---------------- 预案对比 ----------------

def _norm(vals, higher_better=True):
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        return [1.0] * len(vals)
    return [((v - lo) if higher_better else (hi - v)) / (hi - lo) for v in vals]


def add_scores(rows):
    """几个预案放在一起，每个指标按最好、最差归一化到 0~1，再按权重加起来（满分 100）"""
    if not rows:
        return rows
    w = {k: param(k) for k in ("w_rate", "w_density", "w_bottleneck", "w_balance")}
    rate = _norm([r["rate"] for r in rows])
    jam = _norm([r["jam_area"] for r in rows], higher_better=False)
    bn = _norm([3 * r["high"] + 2 * r["mid"] + r["low"] for r in rows], higher_better=False)
    bal = _norm([r["balance"] for r in rows])
    for i, r in enumerate(rows):
        r["score"] = round(100 * (w["w_rate"] * rate[i] + w["w_density"] * jam[i] +
                                  w["w_bottleneck"] * bn[i] + w["w_balance"] * bal[i]), 1)
    return rows


def compare(crowd_id):
    """每个预案取最近一次已确认的仿真结果"""
    need("compare.view")
    c = get_row("crowd", crowd_id, "人群登记")
    if is_org() and c["org_unit"] != cur_user()["org_unit"]:
        raise NoPermission("只能对比本单位活动的预案")
    b = get_row("building", c["building_id"], "建筑")
    rows = q("SELECT s.*, p.plan_no, p.version, p.name AS plan_name, p.strategy, p.delay FROM simulation s "
             "JOIN plan p ON s.plan_id=p.id WHERE s.crowd_id=? AND s.status='已确认' "
             "AND s.id IN (SELECT MAX(id) FROM simulation WHERE crowd_id=? AND status='已确认' GROUP BY plan_id)",
             (crowd_id, crowd_id))
    out = []
    for s in rows:
        r = json.loads(s["result"])
        cnt = {lv: val("SELECT COUNT(*) FROM bottleneck WHERE sim_id=? AND status='已确认' AND level=?",
                       (s["id"], lv)) for lv in config.LEVELS}
        out.append({
            "sim_id": s["id"], "task_no": s["task_no"],
            "plan": f"{s['plan_name']} V{s['version']}", "plan_no": s["plan_no"],
            "strategy": s["strategy"], "delay": s["delay"],
            "evacuated": r["evacuated"], "rate": r["rate"], "max_density": r["max_density"],
            "jam_area": r.get("jam_area", 0), "avg_speed": r["avg_speed"], "balance": r["balance"],
            "all_out": r["all_out"], "sim_time": r["sim_time"],
            "high": cnt["高"], "mid": cnt["中"], "low": cnt["低"],
            "curve": r["curve"],
        })
    add_scores(out)
    out.sort(key=lambda x: -x["score"])
    return out


def reason(rows):
    if not rows:
        return ""
    best = rows[0]
    parts = [f"{best['plan']} 在 {best['sim_time']:.0f} 秒内疏散 {best['evacuated']} 人（{best['rate'] * 100:.1f}%）"]
    others = rows[1:]
    if others and best["evacuated"] >= max(o["evacuated"] for o in others):
        parts.append("疏散人数最多")
    if others and best["jam_area"] <= min(o["jam_area"] for o in others):
        parts.append("拥堵面积最小")
    parts.append(f"高风险瓶颈 {best['high']} 个")
    if best["balance"] >= 0.9:
        parts.append("各出口负荷比较均衡")
    return "，".join(parts) + f"，综合得分 {best['score']} 分最高。"
