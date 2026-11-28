# Excel 导入导出、附件
import os
import shutil

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment

import config
from db import q, q1, exe, tx, now
from services import basic
from services.common import BizError, Duplicate, RuleError, need, op, audit, cur_user, get_row

# 导入模板的列，(表头, 字段名)
IMPORT_COLS = {
    "建筑": [("建筑编号", "code"), ("名称", "name"), ("类型", "btype"), ("校区", "campus"),
           ("长度(m)", "length"), ("宽度(m)", "width"), ("核定容纳人数", "max_people"), ("备注", "remark")],
    "出口": [("出口编号", "code"), ("所属建筑编号", "building_code"), ("名称", "name"), ("所在墙面", "side"),
           ("距墙角距离(m)", "pos"), ("宽度(m)", "width"), ("额定容量(人)", "capacity")],
    "人群": [("活动名称", "activity"), ("所属建筑编号", "building_code"), ("组织单位", "org_unit"),
           ("人数", "people"), ("人群类型", "ctype"), ("分布方式", "distribution"),
           ("开始时间", "start_time"), ("结束时间", "end_time")],
}

TEMPLATE_SAMPLE = {
    "建筑": ["TYG02", "南区体育馆", "体育馆", "南校区", 60, 40, 2500, ""],
    "出口": ["TYG02-E01", "TYG02", "东门", "东", 15, 3.0, 900],
    "人群": ["篮球联赛决赛", "TYG02", "校体育部", 1800, "学生", "按看台分区", "2026-12-20 18:30", "2026-12-20 21:00"],
}


def export_rows(path, headers, rows, title=None):
    wb = Workbook()
    ws = wb.active
    ws.title = (title or "Sheet1")[:30]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DCE6F1")
        c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append(["" if v is None else v for v in r])
    for i, h in enumerate(headers, 1):
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:200]]) * 1.8 + 2
        ws.column_dimensions[ws.cell(1, i).column_letter].width = min(width, 50)
    wb.save(path)
    audit("导出Excel", title or os.path.basename(path), detail=f"{len(rows)} 行")


def make_templates():
    for kind, cols in IMPORT_COLS.items():
        path = os.path.join(config.TEMPLATE_DIR, f"{kind}导入模板.xlsx")
        if not os.path.exists(path):
            wb = Workbook()
            ws = wb.active
            ws.append([c[0] for c in cols])
            ws.append(TEMPLATE_SAMPLE[kind])
            for c in ws[1]:
                c.font = Font(bold=True)
            wb.save(path)


def read_rows(path, kind):
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    if not rows:
        raise BizError("文件是空的")
    head = [str(h).strip() if h is not None else "" for h in rows[0]]
    cols = IMPORT_COLS[kind]
    miss = [h for h, _ in cols if h not in head]
    if miss:
        raise BizError(f"模板列不对，缺少：{'、'.join(miss)}。请用系统提供的导入模板")
    out = []
    for i, r in enumerate(rows[1:], start=2):
        if all(v is None or str(v).strip() == "" for v in r):
            continue
        d = {}
        for h, key in cols:
            v = r[head.index(h)]
            if hasattr(v, "strftime"):
                v = v.strftime("%Y-%m-%d %H:%M")
            d[key] = "" if v is None else (v.strip() if isinstance(v, str) else v)
        d["_row"] = i
        out.append(d)
    if len(out) > config.IMPORT_MAX_ROWS:
        raise BizError(f"一次最多导入 {config.IMPORT_MAX_ROWS} 行")
    return out


class ImportFailed(BizError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__(f"有 {len(errors)} 行数据有问题，整批没有导入")


@op("批量导入")
def import_file(path, kind):
    need("base.edit")
    rows = read_rows(path, kind)
    if not rows:
        raise BizError("文件里没有数据")
    errors = []
    seen = set()
    with_b = {}
    # 先整体校验，一行有错就整批不导
    for d in rows:
        key = d.get("code") or (d.get("activity"), d.get("building_code"), d.get("start_time"))
        if key in seen:
            errors.append((d["_row"], "", "和文件里前面的行重复"))
            continue
        seen.add(key)
        try:
            if "building_code" in d:
                b = q1("SELECT id FROM building WHERE code=? AND status='启用'", (d["building_code"],))
                if not b:
                    raise BizError(f"建筑编号 {d['building_code']} 不存在或已停用")
                d["building_id"] = b["id"]
            if kind == "建筑":
                basic.check_building(d)
            elif kind == "出口":
                basic.check_exit(d)
            else:
                basic.check_crowd(d)
        except BizError as e:
            errors.append((d["_row"], "", str(e)))
    if errors:
        raise ImportFailed(errors)
    try:
        with tx():
            for d in rows:
                if kind == "建筑":
                    exe("INSERT INTO building(code,name,btype,campus,length,width,max_people,remark,updated_by,updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (d["code"], d["name"], d.get("btype"), d.get("campus"), d["length"], d["width"],
                         d["max_people"], d.get("remark"), cur_user()["name"], now()))
                elif kind == "出口":
                    basic.check_exit(d)  # 同一批里互相重叠的情况要在库里才查得出来
                    exe("INSERT INTO exit(code,building_id,name,side,pos,width,capacity,updated_by,updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (d["code"], d["building_id"], d["name"], d["side"], d["pos"], d["width"], d["capacity"],
                         cur_user()["name"], now()))
                else:
                    basic.check_capacity(d["building_id"], extra=(d["start_time"], d["end_time"], d["people"]))
                    code = basic._new_code("RQ", "crowd")
                    cid = exe("INSERT INTO crowd(code,activity,building_id,org_unit,people,ctype,distribution,"
                              "start_time,end_time,status,creator,created_at,updated_at) "
                              "VALUES (?,?,?,?,?,?,?,?,?,'已登记',?,?,?)",
                              (code, d["activity"], d["building_id"], d["org_unit"], d["people"], d.get("ctype"),
                               d["distribution"], d["start_time"], d["end_time"], cur_user()["name"], now(), now()))
                    exe("INSERT INTO flow_log(biz_type,biz_id,action,from_status,to_status,operator,opinion,created_at) "
                        "VALUES ('人群登记',?,'批量导入','','已登记',?,?,?)",
                        (cid, cur_user()["name"], os.path.basename(path), now()))
    except BizError as e:
        raise ImportFailed([("", "", f"写入时出错，已回滚：{e}")])
    audit("批量导入", kind, detail=f"{os.path.basename(path)}，{len(rows)} 条")
    return len(rows)


# ---------------- 附件 ----------------

def list_attach(biz, biz_id):
    return q("SELECT * FROM attachment WHERE biz_type=? AND biz_id=? ORDER BY id", (biz, biz_id))


@op("上传附件")
def add_attach(biz, biz_id, src):
    ext = os.path.splitext(src)[1].lower()
    if ext not in config.ATTACH_EXT:
        raise BizError("只支持 " + "、".join(config.ATTACH_EXT) + " 格式")
    if os.path.getsize(src) > config.ATTACH_MAX_MB * 1024 * 1024:
        raise BizError(f"附件不能超过 {config.ATTACH_MAX_MB} MB")
    folder = os.path.join(config.ATTACH_DIR, biz)
    os.makedirs(folder, exist_ok=True)
    name = os.path.basename(src)
    dst = os.path.join(folder, f"{biz_id}_{now().replace(':', '').replace(' ', '_')}_{name}")
    shutil.copy2(src, dst)
    exe("INSERT INTO attachment(biz_type,biz_id,file_name,path,uploader,created_at) VALUES (?,?,?,?,?,?)",
        (biz, biz_id, name, dst, cur_user()["name"], now()))
    audit("上传附件", f"{biz}#{biz_id}", detail=name)
