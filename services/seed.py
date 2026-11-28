# 第一次运行时初始化账号和演示数据
import json

import config
from db import val, exe, tx, now
from services.users import hash_pwd

USERS = [
    ("admin", "管理员", "管理员", None),
    ("baowei", "张老师", "保卫处", None),
    ("zuzhi", "李同学", "活动组织方", "校学生会"),
    ("zuzhi2", "陈同学", "活动组织方", "社团联合会"),
    ("xiaofang", "王队长", "消防", None),
]

BUILDINGS = [
    # code, name, type, campus, length, width, max_people
    ("TYG01", "体育馆", "体育馆", "北校区", 80, 60, 5500),
    ("LT01", "大礼堂", "礼堂", "北校区", 50, 36, 1500),
    ("JXL01", "第一教学楼", "教学楼", "北校区", 72, 18, 1600),
    ("TSG01", "图书馆", "图书馆", "南校区", 60, 40, 1200),
    ("ST01", "学生一食堂", "食堂", "南校区", 54, 30, 1200),
]

EXITS = {
    "TYG01": [("东门", "东", 28, 4.0, 1400), ("西门", "西", 28, 4.0, 1400), ("南门1", "南", 18, 3.0, 1000),
              ("南门2", "南", 58, 3.0, 1000), ("北门", "北", 38, 2.4, 800)],
    "LT01": [("正门", "南", 21, 4.0, 900), ("东侧门", "东", 14, 2.0, 450), ("西侧门", "西", 14, 2.0, 450)],
    "JXL01": [("东楼梯口", "东", 7, 2.4, 600), ("西楼梯口", "西", 7, 2.4, 600), ("中门", "南", 34, 3.0, 700)],
    "TSG01": [("正门", "南", 26, 4.0, 900), ("北门", "北", 28, 2.0, 450)],
    "ST01": [("东门", "东", 12, 3.0, 700), ("西门", "西", 12, 3.0, 700)],
}


def seed():
    if val("SELECT COUNT(*) FROM sys_user"):
        return False
    with tx():
        for k, v in config.DEFAULT_PARAMS.items():
            exe("INSERT OR IGNORE INTO sys_param(key, value) VALUES (?,?)", (k, v))
        for username, name, role, org in USERS:
            pwd = "admin123" if username == "admin" else "123456"
            h, s = hash_pwd(pwd)
            exe("INSERT INTO sys_user(username,name,role,org_unit,pwd_hash,salt,created_at) VALUES (?,?,?,?,?,?,?)",
                (username, name, role, org, h, s, now()))
        bid = {}
        for code, name, bt, campus, l, w, mp in BUILDINGS:
            bid[code] = exe("INSERT INTO building(code,name,btype,campus,length,width,max_people,updated_by,updated_at) "
                            "VALUES (?,?,?,?,?,?,?,?,?)", (code, name, bt, campus, l, w, mp, "管理员", now()))
        eids = {}
        for code, lst in EXITS.items():
            for i, (name, side, pos, width, cap) in enumerate(lst, 1):
                eids[(code, name)] = exe(
                    "INSERT INTO exit(code,building_id,name,side,pos,width,capacity,updated_by,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?)", (f"{code}-E{i:02d}", bid[code], name, side, pos, width, cap,
                                                   "管理员", now()))

        def crowd(code, act, b, org, n, dist, st, et, status):
            cid = exe("INSERT INTO crowd(code,activity,building_id,org_unit,people,ctype,distribution,start_time,"
                      "end_time,status,creator,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (code, act, bid[b], org, n, "学生", dist, st, et, status, "李同学", now(), now()))
            exe("INSERT INTO flow_log(biz_type,biz_id,action,from_status,to_status,operator,opinion,created_at) "
                "VALUES ('人群登记',?,'初始化数据','',?,'系统','',?)", (cid, status, now()))
            return cid

        c1 = crowd("RQ20261120001", "2026 迎新晚会", "TYG01", "校学生会", 5000, "舞台前集中",
                   "2026-12-06 19:00", "2026-12-06 21:30", "已登记")
        c2 = crowd("RQ20261120002", "期末汇报演出", "LT01", "社团联合会", 1200, "均匀",
                   "2026-12-20 18:30", "2026-12-20 20:30", "已登记")
        crowd("RQ20261121001", "社团招新宣讲", "JXL01", "社团联合会", 900, "均匀",
              "2026-12-10 14:00", "2026-12-10 16:00", "待审核")

        all_tyg = [eids[("TYG01", n)] for n in ("东门", "西门", "南门1", "南门2", "北门")]
        plans = [
            ("YA-0001", "迎新晚会-就近疏散", c1, "TYG01", all_tyg, "就近出口", {}, 3),
            ("YA-0002", "迎新晚会-按容量分流", c1, "TYG01", all_tyg, "按容量分流", {}, 3),
            ("YA-0003", "迎新晚会-错峰疏散", c1, "TYG01", all_tyg, "就近出口", {}, 20),
            ("YA-0004", "期末演出-就近疏散", c2, "LT01",
             [eids[("LT01", n)] for n in ("正门", "东侧门", "西侧门")], "就近出口", {}, 3),
        ]
        for no, name, cid, b, oe, strat, alloc, delay in plans:
            pid = exe("INSERT INTO plan(plan_no,version,name,building_id,crowd_id,open_exits,strategy,allocation,delay,"
                      "remark,status,creator,created_at,updated_at) VALUES (?,1,?,?,?,?,?,?,?,?,'已发布',?,?,?)",
                      (no, name, bid[b], cid, json.dumps(oe), strat, json.dumps(alloc), delay, "",
                       "李同学", now(), now()))
            exe("INSERT INTO flow_log(biz_type,biz_id,action,from_status,to_status,operator,opinion,created_at) "
                "VALUES ('预案',?,'初始化数据','','已发布','系统','',?)", (pid, now()))
    return True
