# -*- coding: utf-8 -*-
r"""
构建「全国地市 bbox 索引」 cn_region_bbox.json（一次性联网工具，运行期不联网）
==============================================================================

数据来源：阿里云 DataV.GeoAtlas 行政区划（areas_v3/bound），**只提取外接矩形 bbox**，
不保存任何边界线坐标、不落任何 geojson —— 产物只是「名称 → 经纬度矩形」的查表数据，
用于给 DEM/DSM 工具选瓦片范围，不作为地图边界使用。

用法（需要联网，一次性）：
    python build_region_bbox_db.py            # 重新生成 cn_region_bbox.json
    python build_region_bbox_db.py --out X.json

产物结构：
    {"generated": "2026-12-31", "source": "...", "regions": [
        {"adcode": 330100, "name": "杭州市", "short": "杭州",
         "level": "city", "parent": "浙江省",
         "bbox": [113.755, 36.765, 115.870, 38.045]}, ...]}
"""

import argparse
import json
import math
import os
import sys
import time
import urllib.request

BASE = "https://geo.datav.aliyun.com/areas_v3/bound/%s_full.json"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DEFAULT = os.path.join(HERE, "cn_region_bbox.json")
UA = {"User-Agent": "Mozilla/5.0"}

# 省级 bbox 计算时剔除的「远海岛礁型」地级单位，否则整个省 bbox 跨十几个纬度、瓦片爆炸
PROVINCE_SKIP_CHILDREN = {"三沙市"}

# 名称后缀（按长度从长到短剥）
SUFFIXES = ("特别行政区", "自治区", "自治州", "自治县", "地区", "林区", "新区",
            "省", "市", "区", "县", "州", "盟", "旗")


def short_of(name):
    """去掉行政级别后缀得到好输入的短名（北京 / 杭州 / 延边 之类）。"""
    s = (name or "").strip()
    changed = True
    while changed:
        changed = False
        for suf in SUFFIXES:
            if len(s) > 2 and s.endswith(suf):
                s2 = s[:-len(suf)]
                if len(s2) >= 2:
                    s = s2
                    changed = True
                    break
    return s


def fetch(adcode):
    url = BASE % adcode
    req = urllib.request.Request(url, headers=UA)
    # URL 由本文件内置的 https 模板 + 6 位 adcode 拼出，不接受任意输入
    with urllib.request.urlopen(req, timeout=40) as r:  # nosec B310
        return json.loads(r.read().decode("utf-8"))


def _walk(coords, acc):
    if isinstance(coords, (list, tuple)):
        if (len(coords) >= 2 and isinstance(coords[0], (int, float))
                and isinstance(coords[1], (int, float))):
            x, y = float(coords[0]), float(coords[1])
            acc[0] = min(acc[0], x); acc[2] = max(acc[2], x)
            acc[1] = min(acc[1], y); acc[3] = max(acc[3], y)
        else:
            for c in coords:
                _walk(c, acc)


def geom_bbox(geom):
    acc = [1e9, 1e9, -1e9, -1e9]
    if geom:
        _walk(geom.get("coordinates"), acc)
    if acc[0] > acc[2] or acc[1] > acc[3]:
        return None
    return acc


def r4_out(v):
    """保留 4 位小数并向外取整（保证矩形只扩大不缩小，不漏瓦片）。"""
    if v >= 0:
        return (math.ceil(v * 1e4) / 1e4) if v >= 0 else v
    return v


def expand4(bbox):
    w, s, e, n = bbox
    return [math.floor(w * 1e4) / 1e4, math.floor(s * 1e4) / 1e4,
            math.ceil(e * 1e4) / 1e4, math.ceil(n * 1e4) / 1e4]


def union(a, b):
    if a is None:
        return list(b)
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT_DEFAULT)
    a = ap.parse_args()

    provs = fetch(100000)
    feats = provs.get("features", [])
    print("省级单位 %d 个" % len(feats))

    regions = []
    for i, f in enumerate(feats, 1):
        p = f.get("properties", {})
        try:
            ad = int(str(p.get("adcode", "")).strip())
        except ValueError:
            continue          # 九段线等附加要素（adcode 形如 100000_JD），跳过
        nm = p.get("name", "")
        if not ad or not nm:
            continue
        pb = geom_bbox(f.get("geometry"))
        if pb is None:
            continue
        regions.append({"adcode": ad, "name": nm, "short": short_of(nm),
                        "level": "province", "parent": "", "bbox": expand4(pb)})

        # 下级（地级市 / 直辖市的区）
        children = []
        try:
            sub = fetch(ad)
            children = sub.get("features", [])
        except Exception as ex:
            print("  %s (%d) 无下级数据：%s" % (nm, ad, type(ex).__name__))
        child_union = None
        for cf in children:
            cp = cf.get("properties", {})
            cad = int(cp.get("adcode", 0))
            cnm = cp.get("name", "")
            cb = geom_bbox(cf.get("geometry"))
            if not cad or not cnm or cb is None:
                continue
            cbb = expand4(cb)
            regions.append({"adcode": cad, "name": cnm, "short": short_of(cnm),
                            "level": cp.get("level") or "city",
                            "parent": nm, "bbox": cbb})
            if cnm not in PROVINCE_SKIP_CHILDREN:
                child_union = union(child_union, cbb)
        # 省级 bbox：优先用「下级合并（剔除远海岛礁）」，比整省几何更贴合陆地
        if child_union is not None:
            # 找到刚加的省级条目，用「下级合并（剔除远海岛礁）」覆盖 bbox
            for r in reversed(regions):
                if r["adcode"] == ad and r["level"] == "province":
                    r["bbox"] = expand4(child_union)
                    r["bbox_from"] = "children(剔除%s)" % "/".join(sorted(PROVINCE_SKIP_CHILDREN))
                    break
        print("  [%2d/%d] %s (%d) 下级 %d" % (i, len(feats), nm, ad, len(children)))
        time.sleep(0.15)

    data = {
        "generated": time.strftime("%Y-%m-%d"),
        "source": ("DataV.GeoAtlas (阿里云) 行政区划 areas_v3/bound，仅提取外接矩形 bbox；"
                   "不含边界线坐标，仅供 DEM/DSM 选瓦片范围使用，不作为地图边界"),
        "count": len(regions),
        "regions": regions,
    }
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print("写出 %s（%.1f KB，%d 条）" % (a.out, os.path.getsize(a.out) / 1024.0, len(regions)))


if __name__ == "__main__":
    sys.exit(main())
