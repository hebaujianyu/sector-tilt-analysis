# -*- coding: utf-8 -*-
"""runner.py —— 把 DEM/DSM 内核跑起来所需的「找解释器 / 补环境 / 拼命令行」。

只干三件事，规则全在 build_dem_dsm.py（单一真源）：
  1. find_python()  找 QGIS 自带 python.exe（含 osgeo.gdal + numpy）；
       QGIS 内嵌 Python 的 sys.executable 指向 qgis-ltr-bin.exe，不能直接用。
  2. child_env(py)  给子进程补 PATH / GDAL_DATA / PROJ_LIB（PROJ_LIB 按
       「实际存在 proj.db 的目录」取：新版在 <QGIS>\\share\\proj，
        老的写死 apps\\gdal\\share\\proj 会 proj_create_from_database 报错）。
  3. build_command() 拼命令行（mode: plan / offline / download）。
"""

import os
import sys

CORE_NAME = "build_dem_dsm.py"
MODE_PLAN, MODE_OFFLINE, MODE_DOWNLOAD = "plan", "offline", "download"
MODE_LABEL = {MODE_PLAN: "①只出清单", MODE_OFFLINE: "②离线合成", MODE_DOWNLOAD: "③联网下载"}

QGIS_ROOTS_FALLBACK = [
    r"D:\Program Files\QGIS 3.34.13",
    r"D:\Program Files\QGIS 3.44.12",
]


def bundle_dir():
    return os.path.dirname(os.path.abspath(__file__))


def core_path():
    p = os.path.join(bundle_dir(), CORE_NAME)
    return p if os.path.isfile(p) else None


def region_db_path():
    p = os.path.join(bundle_dir(), "cn_region_bbox.json")
    return p if os.path.isfile(p) else None


def find_python(explicit=""):
    ver = "Python%d%d" % sys.version_info[:2]
    cands = [explicit]
    try:
        # 内嵌解释器：<QGIS>\bin\qgis-ltr-bin.exe → 上两级就是 QGIS 根
        root = os.path.dirname(os.path.dirname(os.path.abspath(sys.executable)))
        cands.append(os.path.join(root, "apps", ver, "python.exe"))
    except Exception:  # nosec
        pass
    for r in QGIS_ROOTS_FALLBACK:
        cands.append(os.path.join(r, "apps", ver, "python.exe"))
        cands.append(os.path.join(r, "apps", "Python312", "python.exe"))
    for c in cands:
        if c and os.path.isfile(c) and "python" in os.path.basename(c).lower():
            return os.path.abspath(c)
    return None


def child_env(python_exe):
    env = dict(os.environ)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(python_exe))))
    extra = [os.path.join(root, "bin"),
             os.path.join(root, "apps", "qgis-ltr", "bin"),
             os.path.join(root, "apps", "qt5", "bin"),
             os.path.dirname(python_exe)]
    env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
    env.setdefault("GDAL_DATA", os.path.join(root, "apps", "gdal", "share", "gdal"))
    for pc in (os.path.join(root, "share", "proj"),
               os.path.join(root, "apps", "qgis-ltr", "share", "proj"),
               os.path.join(root, "apps", "gdal", "share", "proj")):
        if os.path.isfile(os.path.join(pc, "proj.db")):
            env["PROJ_LIB"] = pc
            break
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = ""          # 不继承 QGIS 的 PYTHONPATH，避免版本串台
    return env


def build_command(py, core, name, bbox, res, mode, outdir,
                  offline_dir="", overviews=False):
    """把界面参数拼成核心脚本命令行。纯函数，便于离线断言。"""
    if mode not in (MODE_PLAN, MODE_OFFLINE, MODE_DOWNLOAD):
        raise ValueError("未知模式：%r" % (mode,))
    cmd = [py, "-u", core,
           "--name", name,
           "--bbox", repr(bbox[0]), repr(bbox[1]), repr(bbox[2]), repr(bbox[3]),
           "--res", str(int(res)),
           "--out", outdir]
    if mode == MODE_PLAN:
        cmd.append("--plan")
    elif mode == MODE_DOWNLOAD:
        cmd.append("--download")
    if offline_dir:
        cmd += ["--offline-dir", offline_dir]
    if overviews:
        cmd.append("--overviews")
    return cmd


def validate_bbox(bbox):
    w, s, e, n = [float(v) for v in bbox]
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ValueError("范围不合法：需 W<E、S<N，且在 [-180,180]×[-90,90] 内。")
    return (w, s, e, n)


def product_paths(outdir, name, res):
    """三张 tif 的预期路径（供完成后自动加载）。"""
    return {
        "dem": os.path.join(outdir, "%s_DEM_裸地%dm.tif" % (name, int(res))),
        "bh": os.path.join(outdir, "%s_建筑高度%dm.tif" % (name, int(res))),
        "dsm": os.path.join(outdir, "%s_DSM_合成%dm.tif" % (name, int(res))),
        "plan": os.path.join(outdir, "%s_下载清单.csv" % name),
        "readme": os.path.join(outdir, "README.md"),
    }
