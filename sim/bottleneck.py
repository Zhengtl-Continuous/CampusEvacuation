# 瓶颈识别：拥堵时间够长的格子连成片，一片算一个瓶颈点
import numpy as np
from scipy import ndimage

LEVEL_ORDER = {"高": 0, "中": 1, "低": 2}


def find_bottlenecks(floor, dens_avg, dens_max, jam_time, p, max_n=12):
    """
    dens_avg / dens_max: 每个格子的平均、最大局部密度（人/m²）
    jam_time: 每个格子密度超过拥堵阈值的累计秒数
    p: 阈值参数 min_time, high_density, high_time, mid_density
    """
    mask = (jam_time >= p["min_time"]) & floor.walk
    lab, n = ndimage.label(mask, structure=np.ones((3, 3), dtype=int))
    res = []
    for k in range(1, n + 1):
        m = lab == k
        cnt = int(m.sum())
        if cnt < 10:  # 太小的零星格子不算（10 格大约 1.6 m²）
            continue
        ys, xs = np.nonzero(m)
        w = dens_avg[m] + 1e-6
        cx = float((xs * w).sum() / w.sum())
        cy = float((ys * w).sum() / w.sum())
        peak = float(dens_max[m].max())
        dur = float(jam_time[m].max())
        if peak >= p["high_density"] and dur >= p["high_time"]:
            lv = "高"
        elif peak >= p["mid_density"]:
            lv = "中"
        else:
            lv = "低"
        res.append({
            "x": round(cx * floor.cell, 1), "y": round(cy * floor.cell, 1),
            "area": floor.describe(cx, cy),
            "peak": round(peak, 2), "avg": round(float(dens_avg[m].mean()), 2),
            "duration": round(dur, 1), "cells": cnt, "level": lv,
        })
    res.sort(key=lambda b: (LEVEL_ORDER[b["level"]], -b["peak"]))
    res = res[:max_n]
    for i, b in enumerate(res):
        b["code"] = f"B{i + 1}"
    return res
