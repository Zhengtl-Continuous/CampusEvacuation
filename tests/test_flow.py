# 业务流程测试：用临时数据库把主流程和几类异常都走一遍
# 运行：在 evac_system 目录下执行  python tests/test_flow.py
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import db

TEST_DB = os.path.join(config.DATA_DIR, "test_evac.db")
db.use_db(TEST_DB)

from services import basic, plan, sim, stats, users, excel
from services.common import BizError, NoPermission, Conflict, RuleError
from services.runner import runner
from services.seed import seed

passed = []


def ok(name):
    passed.append(name)
    print("  [通过]", name)


def expect_err(name, fn, cls=BizError, word=""):
    try:
        fn()
    except cls as e:
        assert word in str(e), f"{name}: 提示不对 -> {e}"
        ok(f"{name}（提示：{e}）")
        return
    raise AssertionError(f"{name}: 应该报错但没有")


def main():
    for f in (TEST_DB, TEST_DB + "-wal", TEST_DB + "-shm"):
        if os.path.exists(f):
            os.remove(f)
    db.init_db()
    seed()

    print("1. 登录和权限")
    expect_err("密码错误", lambda: users.login("baowei", "wrong"), word="用户名或密码错误")
    users.login("zuzhi", "123456")
    expect_err("组织方不能审核预案（越权）", lambda: plan.audit_plan(1, True, "ok"), NoPermission)
    n_fail = db.val("SELECT COUNT(*) FROM audit_log WHERE result='失败' AND action='审核预案'")
    assert n_fail == 1
    ok("越权操作写了审计日志")

    print("2. 人群登记和出口容量校验")
    tyg = db.q1("SELECT id FROM building WHERE code='TYG01'")["id"]
    d = dict(activity="篮球赛", building_id=tyg, people=800, ctype="学生", distribution="均匀",
             start_time="2026-12-06 20:00", end_time="2026-12-06 22:00")
    cid = basic.save_crowd(dict(d))
    expect_err("同时段人数超过出口容量", lambda: basic.submit_crowd(cid), RuleError, "超过")
    basic.save_crowd(dict(d, people=500, start_time="2026-12-06 21:40"), cid)
    basic.submit_crowd(cid)
    ok("错开时间后可以提交")
    basic.withdraw_crowd(cid)
    assert db.q1("SELECT status FROM crowd WHERE id=?", (cid,))["status"] == "草稿"
    ok("提交后可以撤回")
    expect_err("同一建筑同时段同名活动重复登记",
               lambda: basic.save_crowd(dict(d, people=100, start_time="2026-12-06 21:40")), BizError, "已经登记过")

    users.login("baowei", "123456")
    e_west = db.q1("SELECT id FROM exit WHERE code='TYG01-E02'")["id"]
    expect_err("停用出口导致容量不足", lambda: basic.toggle_exit(e_west), RuleError, "停用失败")
    expect_err("建筑编号重复", lambda: basic.save_building(dict(code="TYG01", name="x", length=10, width=10,
                                                                max_people=10)), BizError, "已存在")
    b = db.q1("SELECT * FROM building WHERE id=?", (tyg,))
    basic.save_building(dict(b), tyg, b["row_ver"])
    expect_err("并发修改（版本号过期）", lambda: basic.save_building(dict(b), tyg, b["row_ver"]), Conflict)
    expect_err("数据不存在", lambda: basic.toggle_exit(99999), BizError, "不存在")

    print("3. 预案版本化")
    users.login("zuzhi", "123456")
    p1 = db.q1("SELECT * FROM plan WHERE plan_no='YA-0001'")
    expect_err("已发布预案不能直接改", lambda: plan.save_plan(dict(plan.get_plan(p1["id"])), p1["id"]), BizError, "修订")
    nid = plan.revise_plan(p1["id"])
    pv = plan.get_plan(nid)
    assert pv["version"] == 2 and pv["status"] == "草稿"
    ok("修订生成 V2 草稿")
    exits = basic.exits_of(tyg)
    alloc = {str(e["id"]): 0 for e in exits}
    alloc[str(exits[0]["id"])] = 5000
    expect_err("指定分配超过出口额定容量",
               lambda: plan.save_plan(dict(pv, strategy="指定分配", allocation=alloc), nid), RuleError, "超过额定容量")
    plan.save_plan(dict(pv, delay=5), nid)
    plan.submit_plan(nid)
    users.login("baowei", "123456")
    plan.audit_plan(nid, True, "同意")
    assert db.q1("SELECT status FROM plan WHERE id=?", (p1["id"],))["status"] == "历史版本"
    assert db.q1("SELECT status FROM plan WHERE id=?", (nid,))["status"] == "已发布"
    ok("新版本发布后旧版本转为历史版本")

    print("4. 多预案并行仿真（5000 人，60 秒）")
    users.login("xiaofang", "123456")
    c1 = db.q1("SELECT id FROM crowd WHERE code='RQ20261120001'")["id"]
    pids = [p["id"] for p in plan.published_plans(c1)]
    token = uuid.uuid4().hex
    ids = sim.create_batch(c1, pids, {"duration": 60}, token)
    expect_err("重复提交同一请求", lambda: sim.create_batch(c1, pids, {"duration": 60}, token), BizError, "请勿重复")
    t0 = time.time()
    runner.submit(ids)
    while True:
        runner.poll()
        st = [db.q1("SELECT status FROM simulation WHERE id=?", (i,))["status"] for i in ids]
        if all(s not in ("排队中", "运行中") for s in st):
            break
        time.sleep(0.5)
    wall = time.time() - t0
    for i in ids:
        s = sim.get_task(i)
        assert s["status"] == "已完成", s["error"]
        r = s["res"]
        print(f"    {s['task_no']} {s['plan_name']}: 疏散 {r['evacuated']} 人 ({r['rate']*100:.1f}%), "
              f"计算 {r['cost']}s, 瓶颈 {r['bn_count']} 个")
    ok(f"{len(ids)} 个预案并行跑完，总耗时 {wall:.1f}s")

    print("5. 瓶颈标记和结果确认")
    sid = ids[0]
    expect_err("瓶颈没标完不能提交", lambda: sim.submit_confirm(sid), RuleError, "未标记")
    for sid in ids:
        for bn in sim.bottlenecks(sid):
            sim.mark_bottleneck(bn["id"], bn["level"] != "低", bn["level"], "加派引导员，门口不要堆放物品")
        sim.submit_confirm(sid)
    users.login("baowei", "123456")
    expect_err("确认时必须写意见", lambda: sim.confirm_result(ids[0], True, ""), BizError, "确认意见")
    for sid in ids:
        sim.confirm_result(sid, True, "结果合理，同意")
    ok("全部确认")

    print("6. 预案对比和统计")
    rows = sim.compare(c1)
    assert len(rows) == len(ids)
    for r in rows:
        print(f"    {r['plan']}: 得分 {r['score']}  疏散率 {r['rate']*100:.1f}%  拥堵面积 {r['jam_area']}")
    print("    推荐：", sim.reason(rows))
    ok("对比给出了推荐方案")
    h, data = stats.report("仿真任务", "按状态")
    assert data[-1][0] == "合计"
    ok("统计报表能出结果")
    path = os.path.join(config.DATA_DIR, "test_export.xlsx")
    excel.export_rows(path, h, data, "测试导出")
    assert os.path.exists(path)
    os.remove(path)
    ok("导出 Excel")

    print("7. 批量导入（有错整批回滚）")
    users.login("admin", "admin123")
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append([c[0] for c in excel.IMPORT_COLS["建筑"]])
    ws.append(["NEW01", "新建筑1", "其他", "南校区", 20, 10, 200, ""])
    ws.append(["TYG01", "重复的", "其他", "南校区", 20, 10, 200, ""])
    p = os.path.join(config.DATA_DIR, "test_import.xlsx")
    wb.save(p)
    expect_err("导入有重复数据", lambda: excel.import_file(p, "建筑"), excel.ImportFailed, "整批没有导入")
    assert not db.q1("SELECT id FROM building WHERE code='NEW01'")
    ok("出错后一条都没导入")
    os.remove(p)

    runner.shutdown()
    db.use_db(config.DB_PATH)
    # 线程池里的线程各自还拿着连接，Windows 上可能删不掉，下次运行开头会再删
    for f in (TEST_DB, TEST_DB + "-wal", TEST_DB + "-shm"):
        try:
            if os.path.exists(f):
                os.remove(f)
        except PermissionError:
            pass
    print(f"\n全部通过，共 {len(passed)} 项")


if __name__ == "__main__":
    main()
