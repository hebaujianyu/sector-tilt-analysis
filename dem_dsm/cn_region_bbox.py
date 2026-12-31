# -*- coding: utf-8 -*-
r"""
cn_region_bbox —— 「地市名 → 经纬度范围」离线查表（运行期零联网）
===================================================================

用法（在 Python 里）：
    import cn_region_bbox as crb
    hit = crb.resolve("浙江省杭州市")     # 或 "杭州" / "杭州市" / "330100" / "浙江杭州"
    hit["bbox"]      # (W, S, E, N) EPSG:4326，可直接喂 DEM/DSM 工具
    hit["entry"]     # {'adcode','name','short','level','parent','bbox'}
    hit["others"]    # 其他同名候选（如「朝阳」→ 朝阳市 / 朝阳区），只用于日志提示

数据文件：同目录 cn_region_bbox.json（由 build_region_bbox_db.py 一次性生成，509 条 = 34 省级 + 475 地市/直辖市区）。
说明：只存外接矩形 bbox，不含任何边界线坐标，仅用于选 DEM/DSM 瓦片范围。

命令行自测：
    python cn_region_bbox.py 杭州
    python cn_region_bbox.py 浙江省杭州市 成都 海南
"""

import difflib
import json
import os
import re

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "cn_region_bbox.json")

SUFFIXES = ("特别行政区", "自治区", "自治州", "自治县", "地区", "林区", "新区",
            "省", "市", "区", "县", "州", "盟", "旗")

# 自治州/自治县的民族名（剥掉后「延边朝鲜族自治州」→「延边」）
ETHNIC = (
    "维吾尔族", "哈萨克族", "柯尔克孜族", "土家族", "朝鲜族", "蒙古族", "哈尼族",
    "傈僳族", "景颇族", "拉祜族", "布依族", "仡佬族", "东乡族", "保安族", "撒拉族",
    "裕固族", "达斡尔族", "鄂温克族", "鄂伦春族", "塔吉克族", "塔塔尔族", "乌孜别克族",
    "俄罗斯族", "德昂族", "基诺族", "毛南族", "仫佬族", "布朗族", "阿昌族", "普米族",
    "独龙族", "门巴族", "珞巴族", "苗族", "侗族", "彝族", "藏族", "傣族", "白族",
    "壮族", "回族", "黎族", "瑶族", "畲族", "满族", "羌族", "佤族", "水族", "怒族",
    "土族", "京族", "各族",
)

_LEVEL_PREF = {"province": 0, "city": 1, "district": 2}

_CACHE = {}


class RegionNotFound(Exception):
    """查不到该地市（附带候选建议）。"""

    def __init__(self, msg, suggestions=None):
        Exception.__init__(self, msg)
        self.suggestions = suggestions or []


def short_of(name):
    """去掉行政级别后缀与民族名：延边朝鲜族自治州 → 延边；天津市 → 天津。"""
    s = (name or "").strip()
    changed = True
    while changed and len(s) > 2:
        changed = False
        for suf in SUFFIXES:
            if s.endswith(suf) and len(s) - len(suf) >= 2:
                s = s[:-len(suf)]
                changed = True
                break
    changed = True
    while changed and len(s) > 2:
        changed = False
        for tok in ETHNIC:
            if s.endswith(tok) and len(s) - len(tok) >= 2:
                s = s[:-len(tok)]
                changed = True
                break
    return s


def load(path=None):
    """读表（按 mtime 缓存）。"""
    p = os.path.abspath(path or DATA_FILE)
    try:
        mt = os.path.getmtime(p)
    except OSError:
        raise RegionNotFound(
            "找不到地市 bbox 索引文件：%s\n"
            "请把 cn_region_bbox.json 与脚本放同一目录，或先运行 build_region_bbox_db.py 生成。" % p)
    key = (p, mt)
    if key not in _CACHE:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        regs = data.get("regions", [])
        for e in regs:                      # 短名统一按本模块规则重算（剥后缀+民族名）
            e["short"] = short_of(e.get("name", ""))
        _CACHE.clear()
        _CACHE[key] = regs
    return _CACHE[key]


def _norm(q):
    s = (q or "").strip()
    s = s.replace("　", "").replace(" ", "").replace("\t", "")
    for junk in ("中国", "中华人民共和国"):
        if s.startswith(junk):
            s = s[len(junk):]
    return s


def _q_short(q):
    return short_of(q) if len(q) > 2 else q


def candidates(q, regions=None):
    """返回 [(score_tuple, entry)]，按优度降序。"""
    regions = regions if regions is not None else load()
    q = _norm(q)
    if not q:
        return []
    qs = _q_short(q)
    scored = []
    for e in regions:
        nm, sh = e.get("name", ""), e.get("short", "")
        if q == str(e.get("adcode", "")):
            scored.append(((2, 9, 0, 0), e))
            continue
        exact = (q == nm) or (q == sh) or (qs == sh and len(q) <= len(sh) + 1)
        if exact:
            # 完全撞名：省级 > 地市 > 区县（「海南」→海南省 而不是 青海海南州）
            scored.append(((2, 0, -_LEVEL_PREF.get(e.get("level"), 3), 0), e))
            continue
        tok = 0
        if nm and nm in q:
            tok = len(nm)
        elif sh and sh in q:
            tok = len(sh)
        if tok:
            scored.append(((1, tok, -_LEVEL_PREF.get(e.get("level"), 3), 0), e))
    if not scored:
        return []
    # 包含匹配时：若已命中某省的下级，则该省级自身降权（「河北邢台」→ 邢台市，而非整个河北）
    hit_parents = set()
    for _s, e in scored:
        if e.get("level") != "province" and e.get("parent"):
            # 该下级自身也被命中了吗？
            nm, sh = e.get("name", ""), e.get("short", "")
            if (nm and nm in q) or (sh and sh in q):
                hit_parents.add(e.get("parent"))
    final = []
    for sc, e in scored:
        sc = list(sc)
        if sc[0] == 1 and e.get("level") == "province" and e.get("name") in hit_parents:
            sc[1] = sc[1] - 100          # 明显降权，让位给下级地市
        final.append((tuple(sc), e))
    final.sort(key=lambda t: t[0], reverse=True)
    return final


def find(q, regions=None):
    """宽松查找：返回 (best_entry or None, [其他候选])。"""
    cands = candidates(q, regions)
    if not cands:
        return None, []
    best = cands[0][1]
    others = [e for _s, e in cands[1:]
              if e.get("adcode") != best.get("adcode")
              and e.get("name") != best.get("parent")][:5]
    return best, others


def suggestions(q, regions=None, n=6):
    regions = regions if regions is not None else load()
    pool = []
    for e in regions:
        pool.append(e.get("short", ""))
        pool.append(e.get("name", ""))
    pool = [p for p in set(pool) if p]
    return difflib.get_close_matches(_norm(q), pool, n=n, cutoff=0.3)


def resolve(q, regions=None, allow_province=True):
    """地市名/全称/简称/adcode → 命中结果。

    返回 {'bbox': (W,S,E,N), 'entry': {...}, 'others': [...], 'level': ...}
    查不到抛 RegionNotFound（带 suggestions）。
    """
    regions = regions if regions is not None else load()
    best, others = find(q, regions)
    if best is None:
        raise RegionNotFound(
            "内置地市表里查不到「%s」。可改用全称（如「浙江省杭州市」）、adcode（如 330100），"
            "或直接手填 W/S/E/N 经纬度。" % q, suggestions(q, regions))
    if not allow_province and best.get("level") == "province":
        # 只给省级时也照样返回（调用方自行决定是否告警）
        pass
    w, s, e, n = best["bbox"]
    return {"bbox": (w, s, e, n), "entry": best, "others": others,
            "level": best.get("level", ""), "query": q}


def describe(hit):
    """一行中文描述，方便写日志。"""
    e = hit["entry"]
    lvl = {"province": "省级", "city": "地市", "district": "区县"}.get(
        hit.get("level", ""), hit.get("level", ""))
    w, s, e2, n = hit["bbox"]
    s_txt = "「%s」→ %s %s（adcode %s%s） bbox=(%.4f, %.4f, %.4f, %.4f)" % (
        hit.get("query", ""), lvl, e.get("name", ""), e.get("adcode", ""),
        ("，上级 " + e["parent"]) if e.get("parent") else "", w, s, e2, n)
    if hit.get("others"):
        s_txt += "｜其他同名候选：" + "、".join(
            "%s(%s)" % (o.get("name", ""), o.get("parent", "")) for o in hit["others"])
    return s_txt


if __name__ == "__main__":
    import sys
    for q in (sys.argv[1:] or ["杭州"]):
        try:
            print(describe(resolve(q)))
        except RegionNotFound as ex:
            print("✗ %s" % ex)
            if ex.suggestions:
                print("  你是不是要找：%s" % "、".join(ex.suggestions))
