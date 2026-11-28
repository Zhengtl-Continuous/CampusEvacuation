# 看板、待办、统计报表
from datetime import datetime, timedelta

from db import q, q1, val
from services.common import cur_user, is_org, need, param


def _org_sql(alias="c"):
    if is_org():
        return f" AND {alias}.org_unit=?", [cur_user()["org_unit"]]
    return "", []


def kpis():
    o, a = _org_sql()
    month = datetime.now().strftime("%Y-%m")
    return {
        "建筑数": val("SELECT COUNT(*) FROM building WHERE status='启用'"),
        "启用出口": val("SELECT COUNT(*) FROM exit e JOIN building b ON e.building_id=b.id "
                    "WHERE e.status='启用' AND b.status='启用'"),
        "出口容量": val("SELECT COALESCE(SUM(e.capacity),0) FROM exit e JOIN building b ON e.building_id=b.id "
                    "WHERE e.status='启用' AND b.status='启用'"),
        "登记人数": val("SELECT COALESCE(SUM(people),0) FROM crowd c WHERE status='已登记'" + o, a),
        "已发布预案": val("SELECT COUNT(*) FROM plan p JOIN crowd c ON p.crowd_id=c.id WHERE p.status='已发布'" + o, a),
        "本月仿真": val("SELECT COUNT(*) FROM simulation s JOIN crowd c ON s.crowd_id=c.id "
                    "WHERE s.created_at LIKE ?" + o, [month + "%"] + a),
        "高风险瓶颈": val("SELECT COUNT(*) FROM bottleneck n JOIN simulation s ON n.sim_id=s.id "
                     "JOIN crowd c ON s.crowd_id=c.id WHERE s.status='已确认' AND n.status='已确认' "
                     "AND n.level='高'" + o, a),
        "待标记瓶颈": val("SELECT COUNT(*) FROM bottleneck n JOIN simulation s ON n.sim_id=s.id "
                     "JOIN crowd c ON s.crowd_id=c.id WHERE n.status='待标记'" + o, a),
    }


def sims_by_day(days=30):
    o, a = _org_sql()
    start = (datetime.now() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    rows = q("SELECT substr(s.created_at,1,10) AS d, "
             "SUM(s.status='已确认') AS ok, SUM(s.status IN ('失败','超时')) AS bad, COUNT(*) AS n "
             "FROM simulation s JOIN crowd c ON s.crowd_id=c.id WHERE s.created_at>=?" + o +
             " GROUP BY d", [start] + a)
    m = {r["d"]: r for r in rows}
    out = []
    for i in range(days):
        d = (datetime.now() - timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
        r = m.get(d, {"ok": 0, "bad": 0, "n": 0})
        out.append((d, r["ok"] or 0, r["bad"] or 0, (r["n"] or 0) - (r["ok"] or 0) - (r["bad"] or 0)))
    return out


def bn_levels():
    o, a = _org_sql()
    rows = q("SELECT n.level, COUNT(*) AS n FROM bottleneck n JOIN simulation s ON n.sim_id=s.id "
             "JOIN crowd c ON s.crowd_id=c.id WHERE s.status='已确认' AND n.status='已确认'" + o +
             " GROUP BY n.level", a)
    return {r["level"]: r["n"] for r in rows}


def latest_results(limit=8):
    o, a = _org_sql()
    return q("SELECT s.id, s.task_no, b.name AS building, c.activity, p.name AS plan, p.version, c.people, "
             "json_extract(s.result,'$.rate') AS rate, json_extract(s.result,'$.max_density') AS maxd, "
             "(SELECT COUNT(*) FROM bottleneck n WHERE n.sim_id=s.id AND n.status='已确认' AND n.level='高') AS high, "
             "s.status_at FROM simulation s JOIN plan p ON s.plan_id=p.id JOIN crowd c ON s.crowd_id=c.id "
             "JOIN building b ON s.building_id=b.id WHERE s.status='已确认'" + o +
             " ORDER BY s.status_at DESC LIMIT ?", a + [limit])


def todo():
    """按角色列出待办，超过时限的标成超时"""
    u = cur_user()
    role = u["role"]
    hours = param("todo_overdue_hours")
    limit = (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    items = []

    def add(kind, text, page, biz_id, t):
        items.append({"kind": kind, "text": text, "page": page, "id": biz_id, "time": t,
                      "overdue": bool(t and t < limit)})

    if role == "保卫处":
        for r in q("SELECT id, activity, updated_at FROM crowd WHERE status='待审核'"):
            add("待审核", f"人群登记：{r['activity']}", "人群登记", r["id"], r["updated_at"])
        for r in q("SELECT id, plan_no, version, name, updated_at FROM plan WHERE status='待审核'"):
            add("待审核", f"预案：{r['name']} V{r['version']}", "预案管理", r["id"], r["updated_at"])
        for r in q("SELECT s.id, s.task_no, s.status_at, p.name FROM simulation s JOIN plan p ON s.plan_id=p.id "
                   "WHERE s.status='待确认'"):
            add("待确认", f"演练结果：{r['task_no']} {r['name']}", "瓶颈分析", r["id"], r["status_at"])
    elif role == "消防":
        for r in q("SELECT s.id, s.task_no, s.status_at, p.name, "
                   "(SELECT COUNT(*) FROM bottleneck n WHERE n.sim_id=s.id AND n.status='待标记') AS left "
                   "FROM simulation s JOIN plan p ON s.plan_id=p.id WHERE s.status IN ('已完成','已退回')"):
            add("待标记", f"{r['task_no']} {r['name']}（{r['left']} 个瓶颈待标记）", "瓶颈分析", r["id"], r["status_at"])
        for r in q("SELECT id, task_no, status FROM simulation WHERE status IN ('失败','超时') "
                   "AND creator=?", (u["name"],)):
            add(r["status"], f"仿真任务 {r['task_no']} {r['status']}，可重试", "仿真任务", r["id"], None)
    elif role == "活动组织方":
        for r in q("SELECT id, activity, updated_at FROM crowd WHERE status='已驳回' AND org_unit=?", (u["org_unit"],)):
            add("被驳回", f"人群登记：{r['activity']}", "人群登记", r["id"], None)
        for r in q("SELECT p.id, p.name, p.version FROM plan p JOIN crowd c ON p.crowd_id=c.id "
                   "WHERE p.status='已驳回' AND c.org_unit=?", (u["org_unit"],)):
            add("被驳回", f"预案：{r['name']} V{r['version']}", "预案管理", r["id"], None)
    elif role == "管理员":
        n = val("SELECT COUNT(*) FROM audit_log WHERE result='失败' AND created_at>=?",
                ((datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),))
        if n:
            add("提醒", f"最近 24 小时有 {n} 次失败或越权操作", "系统管理", 0, None)
    items.sort(key=lambda x: (not x["overdue"], x["time"] or ""))
    return items


# ---------------- 统计报表 ----------------
# 统计对象 -> (FROM 子句, 时间字段, 状态字段, 维度表达式, 指标列)
OBJECTS = {
    "仿真任务": (
        "simulation s JOIN crowd c ON s.crowd_id=c.id JOIN building b ON s.building_id=b.id "
        "JOIN plan p ON s.plan_id=p.id", "s.created_at", "s.status",
        {"按月份": "substr(s.created_at,1,7)", "按日期": "substr(s.created_at,1,10)", "按状态": "s.status",
         "按建筑": "b.name", "按建筑类型": "b.btype", "按组织单位": "c.org_unit", "按引导策略": "p.strategy"},
        [("仿真次数", "COUNT(*)"),
         ("已确认", "SUM(s.status='已确认')"),
         ("失败/超时", "SUM(s.status IN ('失败','超时'))"),
         ("平均60s疏散率(%)", "ROUND(AVG(CASE WHEN s.status='已确认' THEN json_extract(s.result,'$.rate') END)*100,1)"),
         ("最大密度峰值", "MAX(CASE WHEN s.status='已确认' THEN json_extract(s.result,'$.max_density') END)"),
         ("平均拥堵面积(m²)", "ROUND(AVG(CASE WHEN s.status='已确认' THEN json_extract(s.result,'$.jam_area') END),1)"),
         ("高风险瓶颈", "SUM(CASE WHEN s.status='已确认' THEN (SELECT COUNT(*) FROM bottleneck n WHERE n.sim_id=s.id "
                       "AND n.status='已确认' AND n.level='高') ELSE 0 END)")]),
    "人群登记": (
        "crowd c JOIN building b ON c.building_id=b.id", "c.start_time", "c.status",
        {"按月份": "substr(c.start_time,1,7)", "按状态": "c.status", "按建筑": "b.name",
         "按建筑类型": "b.btype", "按组织单位": "c.org_unit", "按分布方式": "c.distribution"},
        [("登记数", "COUNT(*)"), ("人数合计", "SUM(c.people)"),
         ("已登记人数", "SUM(CASE WHEN c.status='已登记' THEN c.people ELSE 0 END)"),
         ("待审核", "SUM(c.status='待审核')"), ("已驳回", "SUM(c.status='已驳回')")]),
    "疏散预案": (
        "plan p JOIN crowd c ON p.crowd_id=c.id JOIN building b ON p.building_id=b.id", "p.created_at", "p.status",
        {"按月份": "substr(p.created_at,1,7)", "按状态": "p.status", "按建筑": "b.name",
         "按组织单位": "c.org_unit", "按引导策略": "p.strategy"},
        [("预案数（含各版本）", "COUNT(*)"), ("预案编号数", "COUNT(DISTINCT p.plan_no)"),
         ("已发布", "SUM(p.status='已发布')"), ("历史版本", "SUM(p.status='历史版本')"),
         ("待审核", "SUM(p.status='待审核')")]),
    "瓶颈点": (
        "bottleneck n JOIN simulation s ON n.sim_id=s.id JOIN crowd c ON s.crowd_id=c.id "
        "JOIN building b ON s.building_id=b.id", "s.created_at", "n.status",
        {"按风险等级": "n.level", "按状态": "n.status", "按建筑": "b.name", "按月份": "substr(s.created_at,1,7)",
         "按组织单位": "c.org_unit"},
        [("瓶颈数", "COUNT(*)"), ("平均峰值密度", "ROUND(AVG(n.peak_density),2)"),
         ("平均拥堵时长(s)", "ROUND(AVG(n.duration),1)"), ("已确认", "SUM(n.status='已确认')"),
         ("已排除", "SUM(n.status='已排除')")]),
}


def report(obj, dim, date_from="", date_to="", status="", org="", only_confirmed=True):
    need("stats.view")
    frm, tcol, scol, dims, cols = OBJECTS[obj]
    expr = dims[dim]
    sql = f"SELECT {expr} AS k, " + ", ".join(f"{c} AS c{i}" for i, (_, c) in enumerate(cols)) + f" FROM {frm} WHERE 1=1"
    args = []
    if date_from:
        sql += f" AND {tcol}>=?"
        args.append(date_from)
    if date_to:
        sql += f" AND {tcol}<=?"
        args.append(date_to + " 23:59:59")
    if status:
        sql += f" AND {scol}=?"
        args.append(status)
    if org:
        sql += " AND c.org_unit=?"
        args.append(org)
    # 口径：瓶颈只统计已确认的仿真
    if obj == "瓶颈点" and only_confirmed:
        sql += " AND s.status='已确认'"
    sql += " GROUP BY k ORDER BY k"
    rows = q(sql, args)
    headers = [dim[1:]] + [n for n, _ in cols]
    data = [[r["k"] if r["k"] is not None else "（空）"] + [r[f"c{i}"] if r[f"c{i}"] is not None else "-"
                                                           for i in range(len(cols))] for r in rows]
    if data:
        total = ["合计"]
        for i, (n, c) in enumerate(cols):
            nums = [x[i + 1] for x in data if isinstance(x[i + 1], (int, float))]
            if c.startswith(("COUNT", "SUM")):
                total.append(sum(nums))
            elif c.startswith("MAX"):
                total.append(max(nums) if nums else "-")
            else:
                total.append("-")
        data.append(total)
    return headers, data


def org_units():
    return [r["org_unit"] for r in q("SELECT DISTINCT org_unit FROM crowd ORDER BY org_unit")]
