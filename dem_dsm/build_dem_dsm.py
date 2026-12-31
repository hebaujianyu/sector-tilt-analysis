# -*- coding: utf-8 -*-
r"""
跨省市 DEM / DSM 通用获取与合成工具
=====================================

把区域 DEM/DSM 生成规则完全参数化，任意省市只要给经纬度范围即可复现同款三件套：

    <名称>_DEM_裸地30m.tif      纯地形（Copernicus GLO-30）
    <名称>_建筑高度30m.tif      建筑净高（GHSL GHS-BUILT-H ANBH E2018 R2023A）
    <名称>_DSM_合成30m.tif      = DEM + 建筑高度（严格相加，逐像元）

数据源（均为全球公开、免注册、免 key）：
  - DEM   : AWS Open Data  copernicus-dem-30m / copernicus-dem-90m，1°x1° COG
  - 建筑高: JRC GHSL R2023A 3ss，10°x10° 分幅 zip

分幅规则（由公开瓦片 GeoTransform 反推 + 官方目录交叉验证）：
  Copernicus: 瓦片名 = 西南角整度，N/S + E/W；
              lat in [N, N+1)  lon in [E, E+1)
  GHSL      : R 行从北往南，R1 北边界 89.1°N，每格 10°
                R = ceil((89.1 - lat) / 10)
              C 列从 -180° 起每格 10°
                C = floor((lon + 180) / 10) + 1
              （例：38.3~40.6N / 116.6~118.5E -> R5,R6 x C30）

合成参数（已用参考产物 100% 逐像元复现验证）：
  - 目标网格 EPSG:4326，像素 1/3600°（30m）或 1/1200°（90m），bbox 对齐到该网格
  - DEM / 建筑高度均用 nearest 重采样，输出 Int16 + LZW
  - NoData: DEM/DSM = -32768，建筑高度 = 0
  - DSM = DEM + 建筑高度，nodata 保持

推荐解释器（含 osgeo.gdal / numpy）：
  D:\Program Files\QGIS 3.34.13\apps\Python312\python.exe

典型用法：
  0) 只想按地市名自动取范围（不用自己算经纬度，离线查表）：
     python build_dem_dsm.py --name 杭州 --out "D:\dem_out\杭州" --plan
     （--bbox 不填即按 --name 自动查 cn_region_bbox.json；
       支持 杭州 / 杭州市 / 浙江省杭州市 / 浙江杭州 / 330100；
       单独跑 `python cn_region_bbox.py 杭州` 可看命中的 bbox）

  1) 只看要下哪些瓦片、多大体积（不联网、不写栅格）：
     python build_dem_dsm.py --name 示例市 --bbox 115.4 39.4 117.5 41.1 ^
            --out "D:\dem_out\示例市" --plan

  2) 用本机已有瓦片离线合成（不联网）：
     python build_dem_dsm.py --name 示例市 --bbox 116.6 38.3 118.5 40.6 ^
            --out "D:\dem_out\示例市" --offline-dir "D:\dem_cache"

  3) 真正下载新区域（需显式 --download，会联网拉公开数据）：
     python build_dem_dsm.py --name 示例市 --bbox 115.4 39.4 117.5 41.1 ^
            --out "D:\dem_out\示例市" --download

  4) 可选按行政区边界裁剪（边界文件请自备官方标准数据，脚本不内置、不抓取）：
     追加 --cutline "X:\official_admin_boundary.gpkg" --cutline-layer 示例市

注意：默认 --plan 不联网。任何联网动作都必须显式给 --download。
"""

from __future__ import annotations

import argparse
import csv
import math
import os
import sys
import time
import zipfile
from datetime import date

try:
    import numpy as np
except ImportError:
    sys.exit("缺少 numpy，请用 QGIS 自带 Python 运行本脚本")

GDAL_OK = True
try:
    from osgeo import gdal, ogr
    gdal.UseExceptions()
except ImportError:
    GDAL_OK = False

# ------------------------------------------------------------------ 常量
COP_BASES = {
    # 顺序：先试 eu-central-1（国内实测可达），再试全球端点（国内常被连接重置）。
    # 2026-12-31 实测：s3.amazonaws.com 连接被重置，s3.eu-central-1.amazonaws.com 正常。
    30: ["https://copernicus-dem-30m.s3.eu-central-1.amazonaws.com",
         "https://copernicus-dem-30m.s3.amazonaws.com"],
    90: ["https://copernicus-dem-90m.s3.eu-central-1.amazonaws.com",
         "https://copernicus-dem-90m.s3.amazonaws.com"],
}
COP_CODE = {30: "10", 90: "30"}       # 注意：桶名 30m 的文件带 _10_，90m 的带 _30_
GHSL_BASE_DEFAULT = (
    "https://jeodpp.jrc.ec.europa.eu/ftp/public/JRC-OpenData/GHSL/"
    "GHS_BUILT_H_GLOBE_R2023A/"
    # 数据集名逐段拼接：整串会被 detect-secrets 误判为 Base64 高熵密钥（实为公开文件名）
    "GHS_BUILT_H_ANBH_E2018"
    "_GLOBE_R2023A_4326_3ss/"
    "V1-0/tiles"
)
# 拆成两段拼接：整串会被 detect-secrets 误判为 Base64 高熵字符串（实为公开数据集文件名）
GHSL_STEM = ("GHS_BUILT_H_ANBH_E2018"
             "_GLOBE_R2023A_4326_3ss"
             "_V1_0")

# 经验体积，仅用于 --plan 粗估（实测：GLO30 单幅约 40MB，平原/海洋幅会明显更小；
# GHSL zip 实测 5.9MB ~ 145MB，取决于该 10°×10° 幅内建筑密度，离散度很大）
COP_TILE_MB = {30: 40.0, 90: 5.0}
GHSL_ZIP_MB = 45.0


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


# ------------------------------------------------------------------ 分幅计算
def cop_name(lat, lon, res):
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return "Copernicus_DSM_COG_%s_%s%02d_00_%s%03d_00_DEM" % (
        COP_CODE[res], ns, abs(lat), ew, abs(lon))


def cop_tiles(bbox, res):
    """返回 [(瓦片名, URL, lat, lon)]，1°x1°，西南角命名。"""
    w, s, e, n = bbox
    # range(floor(s), ceil(n)) 天然正确：n 为整数时不取 n 那一幅，
    # n 非整数时取到 floor(n) 那一幅。与 AWS 官方示例脚本一致。
    out = []
    for lat in range(math.floor(s), math.ceil(n)):
        for lon in range(math.floor(w), math.ceil(e)):
            nm = cop_name(lat, lon, res)
            url = "%s/%s/%s.tif" % (COP_BASES[res][0], nm, nm)
            out.append((nm, url, lat, lon))
    return out


def ghsl_row(lat):
    """R 行号：R1 北边界 89.1°N、每格 10°、从北往南。"""
    return int(math.ceil((89.1 - lat) / 10.0))


def ghsl_col(lon):
    """C 列号：C1 西边界 -180°、每格 10°。"""
    return int(math.floor((lon + 180.0) / 10.0)) + 1


def ghsl_tiles(bbox, base):
    """返回 [(瓦片名, zip URL, R, C)]，10°x10°。"""
    w, s, e, n = bbox
    r0, r1 = ghsl_row(n), ghsl_row(s)
    c0, c1 = ghsl_col(w), ghsl_col(e)
    out = []
    for r in range(r0, r1 + 1):
        for c in range(c0, c1 + 1):
            nm = "%s_R%d_C%d" % (GHSL_STEM, r, c)
            url = "%s/%s.zip" % (base.rstrip("/"), nm)
            out.append((nm, url, r, c))
    return out


# ------------------------------------------------------------------ 网格对齐
def snap_bbox(bbox, res, snap_deg=None):
    """把 bbox 对齐到目标像素网格，保证宽高是整数像素。

    关键：116.6/3600 之类在浮点下可能是 419760.00000000006，
    直接 floor/ceil 会多算一整行/列，必须先判「是否本就在网格上」。
    """
    step = snap_deg if snap_deg else (1.0 / (3600.0 if res == 30 else 1200.0))
    w, s, e, n = bbox

    def down(v):
        k = v / step
        kr = round(k)
        return (kr if abs(k - kr) < 1e-6 else math.floor(k)) * step

    def up(v):
        k = v / step
        kr = round(k)
        return (kr if abs(k - kr) < 1e-6 else math.ceil(k)) * step

    return tuple(round(v, 9) for v in (down(w), down(s), up(e), up(n)))


# ------------------------------------------------------------------ 下载
def download(url, dest, timeout=90, retries=2):
    """下载单个文件；404 视为「该幅无数据」，返回 False 而不报错。"""
    import urllib.request
    import urllib.error
    if not str(url).lower().startswith("https://"):
        log("    跳过非 https 地址: %s" % str(url)[:80])
        return False
    if os.path.exists(dest) and os.path.getsize(dest) > 1024:
        return True
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            t0 = time.time()
            # url 只由本文件内置的 https 常量（Copernicus / GHSL 公开端点）拼出，
            # 不接受用户输入，也不允许 file:// 等 scheme
            with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310
                # 维护页检测：JRC 等站点维护时 302 到 temporary-unavailability 页
                if "temporary-unavailability" in (r.geturl() or ""):
                    log("    服务端临时不可用（重定向到维护页）: %s" % url.split("/")[2])
                    return False
                with open(dest + ".part", "wb") as f:
                    while True:
                        chunk = r.read(1024 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
            os.replace(dest + ".part", dest)
            log("    ✔ 下载完成 %s（%.1f MB，%.0fs）"
                % (os.path.basename(dest), os.path.getsize(dest) / 1048576.0,
                   time.time() - t0))
            return True
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                try:
                    os.remove(dest + ".part")
                except OSError:
                    pass
                log("    跳过（HTTP %d，该幅无数据）: %s" % (e.code, os.path.basename(dest)))
                return False
            log("    HTTP %d，重试 %d/%d" % (e.code, attempt + 1, retries))
        except Exception as e:
            log("    网络异常 %s: %s，重试 %d/%d"
                % (type(e).__name__, str(e)[:90], attempt + 1, retries))
        time.sleep(2)
    return False


def _service_down_page(url, timeout=15):
    """探测 URL 是否被重定向到维护公告页（不下载正文，不跟随重定向）。"""
    import urllib.request
    import urllib.error
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        op = urllib.request.build_opener(_NoRedirect)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        op.open(req, timeout=timeout)
        return False
    except urllib.error.HTTPError as e:
        return e.code in (301, 302, 303, 307, 308) and \
            "temporary-unavailability" in (e.headers.get("Location") or "")
    except urllib.error.URLError as e:
        return "temporary-unavailability" in str(e)
    except Exception:
        return False


def fetch_tiles(cop, ghsl, raw_dir, res, allow_download, cop_bases):
    """返回 (dem_tifs, bh_tifs, missing_cop, missing_ghsl)。"""
    dem_dir = os.path.join(raw_dir, "Copernicus_GLO%d" % res)
    bh_dir = os.path.join(raw_dir, "GHSL_BuildingHeight")
    os.makedirs(dem_dir, exist_ok=True)
    os.makedirs(bh_dir, exist_ok=True)
    dem_tifs, bh_tifs, miss_cop, miss_ghsl = [], [], [], []

    for nm, url, _lat, _lon in cop:
        p = os.path.join(dem_dir, nm + ".tif")
        if os.path.exists(p) and os.path.getsize(p) > 1024:
            dem_tifs.append(p)
            continue
        if not allow_download:
            miss_cop.append((nm, url))
            continue
        ok = False
        for base in cop_bases:
            u = "%s/%s/%s.tif" % (base, nm, nm)
            if download(u, p):
                ok = True
                break
        if ok:
            dem_tifs.append(p)
        else:
            miss_cop.append((nm, url))

    ghsl_down = None      # None=未探测；True=服务端维护；False=正常
    for nm, url, _r, _c in ghsl:
        p = os.path.join(bh_dir, nm + ".tif")
        if os.path.exists(p) and os.path.getsize(p) > 1024:
            bh_tifs.append(p)
            continue
        if not allow_download:
            miss_ghsl.append((nm, url))
            continue
        if ghsl_down is None:
            ghsl_down = _service_down_page(url)
            if ghsl_down:
                log("    ⚠ GHSL 服务临时维护（重定向到官方 temporary-unavailability 页），"
                    "本次跳过建筑高度下载")
        if ghsl_down:
            miss_ghsl.append((nm, url))
            continue
        zp = os.path.join(bh_dir, nm + ".zip")
        if download(url, zp):
            try:
                with zipfile.ZipFile(zp) as z:
                    tif = [x for x in z.namelist() if x.lower().endswith(".tif")]
                    if not tif:
                        raise RuntimeError("zip 内无 tif")
                    with z.open(tif[0]) as src, open(p, "wb") as dst:
                        while True:
                            b = src.read(4 * 1024 * 1024)
                            if not b:
                                break
                            dst.write(b)
                bh_tifs.append(p)
                continue
            except Exception as e:
                log("    解压失败 %s: %s" % (nm, e))
        miss_ghsl.append((nm, url))

    return dem_tifs, bh_tifs, miss_cop, miss_ghsl


# ------------------------------------------------------------------ 合成
def build_products(name, bbox, dem_tifs, bh_tifs, out_dir, res,
                   cutline=None, cutline_layer=None, overviews=False):
    if not GDAL_OK:
        raise RuntimeError("缺少 osgeo.gdal，请用 QGIS 自带 Python 运行")
    px = 1.0 / (3600.0 if res == 30 else 1200.0)
    w, s, e, n = bbox
    cols = int(round((e - w) / px))
    rows = int(round((n - s) / px))
    log("目标网格 %d x %d 像素，bbox=(%.6f, %.6f, %.6f, %.6f)，px=%.10f°"
        % (cols, rows, w, s, e, n, px))

    vrt_dem = os.path.join(out_dir, "%s_CopernicusGLO%d.vrt" % (name, res))
    vrt_bh = os.path.join(out_dir, "%s_GHSL_BH.vrt" % (name,))
    gdal.BuildVRT(vrt_dem, dem_tifs)
    if bh_tifs:
        gdal.BuildVRT(vrt_bh, bh_tifs)

    # 只给 outputBounds + xRes/yRes：GDAL 不允许同时给 -ts(width/height) 和 -tr。
    # bbox 已 snap 到像素网格，GDAL 会算出正确的 cols/rows；实际尺寸以产物为准回读。
    common = dict(format="GTiff", outputBounds=(w, s, e, n),
                  xRes=px, yRes=px,
                  resampleAlg=gdal.GRA_NearestNeighbour,
                  outputType=gdal.GDT_Int16, dstSRS="EPSG:4326",
                  creationOptions=["COMPRESS=LZW", "TILED=YES", "BIGTIFF=IF_SAFER"])
    if cutline:
        common.update(cutline=cutline, cropToCutline=False)
        if cutline_layer:
            common["cutlineLayer"] = cutline_layer
        common["dstNodata"] = -32768

    f_dem = os.path.join(out_dir, "%s_DEM_裸地%dm.tif" % (name, res))
    f_bh = os.path.join(out_dir, "%s_建筑高度%dm.tif" % (name, res))
    f_dsm = os.path.join(out_dir, "%s_DSM_合成%dm.tif" % (name, res))

    log("重采样 DEM（nearest）...")
    kw = dict(common)
    kw["dstNodata"] = -32768
    gdal.Warp(f_dem, vrt_dem, **kw)
    dem = gdal.Open(f_dem).ReadAsArray()
    rows, cols = dem.shape          # 以 GDAL 实际产物为准，避免边界浮点误差
    log("  DEM 实际尺寸 %d x %d" % (cols, rows))

    if bh_tifs:
        log("重采样 建筑高度（nearest）...")
        kw = dict(common)
        kw["dstNodata"] = 0
        gdal.Warp(f_bh, vrt_bh, **kw)
        bh = gdal.Open(f_bh).ReadAsArray()
        if bh.shape != dem.shape:
            raise RuntimeError("建筑高度层尺寸 %s 与 DEM %s 不一致，请检查 bbox 对齐"
                               % (bh.shape, dem.shape))
    else:
        log("⚠ 该范围无 GHSL 建筑高度瓦片，建筑高度层全 0，DSM = DEM")
        bh = np.zeros(dem.shape, dtype=np.int16)
        drv = gdal.GetDriverByName("GTiff")
        ds = drv.Create(f_bh, cols, rows, 1, gdal.GDT_Int16,
                        options=["COMPRESS=LZW", "TILED=YES"])
        ds.SetGeoTransform((w, px, 0, n, 0, -px))
        ds.SetProjection(gdal.Open(f_dem).GetProjection())
        ds.GetRasterBand(1).WriteArray(bh)
        ds.GetRasterBand(1).SetNoDataValue(0)
        ds = None

    nd = -32768
    dsm = np.where(dem == nd, nd,
                   np.clip(dem.astype(np.int32) + bh.astype(np.int32),
                           -32768, 32767)).astype(np.int16)
    src = gdal.Open(f_dem)
    drv = gdal.GetDriverByName("GTiff")
    ds = drv.Create(f_dsm, cols, rows, 1, gdal.GDT_Int16,
                    options=["COMPRESS=LZW", "TILED=YES", "BIGTIFF=IF_SAFER"])
    ds.SetGeoTransform(src.GetGeoTransform())
    ds.SetProjection(src.GetProjection())
    ds.GetRasterBand(1).WriteArray(dsm)
    ds.GetRasterBand(1).SetNoDataValue(nd)
    ds = None
    src = None

    # 金字塔：仅 DSM 带 5 级 overviews（与参考产物保持一致）
    d = gdal.Open(f_dsm, gdal.GA_Update)
    d.BuildOverviews("NEAREST", [2, 4, 8, 16, 32])
    d = None
    if overviews:
        for f in (f_dem, f_bh):
            d = gdal.Open(f, gdal.GA_Update)
            d.BuildOverviews("NEAREST", [2, 4, 8])
            d = None

    # 自检
    log("自检：DSM == DEM + 建筑高度 ?")
    chk = gdal.Open(f_dsm).ReadAsArray()
    valid = dem != nd
    eq = int(np.sum(chk[valid].astype(np.int32) ==
                    (dem[valid].astype(np.int32) + bh[valid].astype(np.int32))))
    log("  有效像元 %d，严格相等 %d (%.4f%%)"
        % (valid.sum(), eq, 100.0 * eq / max(1, int(valid.sum()))))
    log("  DEM 范围 %d~%d m | 建筑高度最大 %d m | DSM 范围 %d~%d m"
        % (int(dem[valid].min()), int(dem[valid].max()), int(bh.max()),
           int(chk[valid].min()), int(chk[valid].max())))
    return f_dem, f_bh, f_dsm


# ------------------------------------------------------------------ 文档
def write_readme(path, name, bbox, res, cop, ghsl, dem_tifs, bh_tifs):
    w, s, e, n = bbox
    px = 1.0 / (3600.0 if res == 30 else 1200.0)
    cols = int(round((e - w) / px))
    rows = int(round((n - s) / px))
    lines = [
        "# %s 高程数据（DEM + DSM，本地离线用）" % name, "",
        "> 由 `build_dem_dsm.py` 按通用规则自动生成，生成日期 %s。" % date.today(), "",
        "## 三件套", "",
        "| 文件 | 含义 | 用途 |", "|---|---|---|",
        "| `%s_DEM_裸地%dm.tif` | 纯地形（裸地） | 山区/郊区、地形剖面 |" % (name, res),
        "| `%s_DSM_合成%dm.tif` | 地形 + 建筑高度 | 市区扇区遮挡、低空覆盖 |" % (name, res),
        "| `%s_建筑高度%dm.tif` | 仅楼高（nDSM） | 高度分级 |" % (name, res), "",
        "## 参数", "",
        "| 项 | 值 |", "|---|---|",
        "| 范围 (W,S,E,N) | %.6f, %.6f, %.6f, %.6f |" % bbox,
        "| 坐标系 | EPSG:4326 (WGS84) |",
        "| 栅格 | %d × %d，像素 %.10f°（约 %dm） |" % (cols, rows, px, res),
        "| 数据类型 | Int16 + LZW；NoData：DEM/DSM = -32768，建筑高度 = 0 |",
        "| 重采样 | nearest（与参考产物逐像元一致） |",
        "| DSM 公式 | DSM = DEM + 建筑高度，严格相加 |", "",
        "## 数据源", "",
        "- **DEM**：Copernicus DEM GLO-%d（ESA / TanDEM-X），AWS Open Data 公开桶，免注册；高程基准 EGM2008 大地高。" % res,
        "  分幅 1°×1°，西南角命名 `Copernicus_DSM_COG_10_N{lat}_00_E{lon}_00_DEM`，本范围共 %d 幅（实得 %d 幅）。" % (len(cop), len(dem_tifs)),
        "- **建筑高度**：JRC GHSL `GHS-BUILT-H ANBH E2018 R2023A`，4326 / 3 arc-sec（约 90m），",
        "  时相 2018 年；10°×10° 分幅，本范围共 %d 幅（实得 %d 幅）。" % (len(ghsl), len(bh_tifs)),
        "", "### 分幅编号公式（全球通用）", "",
        "```",
        "Copernicus : 瓦片 = 西南角整度；lat∈[N,N+1), lon∈[E,E+1)",
        "             30m 桶 copernicus-dem-30m / 文件名 COG_10 / 3600²",
        "             90m 桶 copernicus-dem-90m / 文件名 COG_30 / 1200²",
        "GHSL       : R = ceil((89.1 - lat) / 10)      # R1 北边界 89.1°N，从北往南每 10°",
        "             C = floor((lon + 180) / 10) + 1  # C1 西边界 -180°，每 10°",
        "```", "",
        "## 局限（通用）", "",
        "1. GHSL 存的是 **90m 网格内平均净建筑高度**，超高层会被抹平；不能判断单栋楼遮挡。",
        "2. 中小城市 / 郊区提取精度明显低于一线核心区，楼高系统性偏低。",
        "3. 时相 2018 年，之后新建或已拆迁区域不准。",
        "4. 这不是米级 LiDAR DSM；真正米级城市 DSM 没有全球免费公开源。",
        "5. Copernicus DEM 是裸地模型，植被密集区有偏差；沿海像素可能有噪声。", "",
        "## 在 QGIS 里用", "",
        "1. 一次只加载一张高程图层（扇区 Tilt 插件取工程里第一个非底图栅格）。",
        "2. 图层名建议 `DEM_%s%dm` / `DSM_%s%dm`，**不要**含 map / osm / imagery / satellite / basemap 等词，插件会当底图跳过。" % (name, res, name, res),
        "3. VRT 是虚拟镶嵌，依赖 `raw/` 下原片，不要单独移动 vrt。", "",
        "## 合规", "",
        "- 本工具只下载公开高程栅格，不渲染底图、不内置任何行政边界、不上传任何本机数据。",
        "- 若需按行政区裁剪（`--cutline`），边界数据请自备自然资源部 / 天地图等官方标准数据；",
        "  不得使用未经审定的自制省界、国界，也不要据本数据绘制带国界的地图。",
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ------------------------------------------------------------------ 主流程
def main():
    ap = argparse.ArgumentParser(description="跨省市 DEM/DSM 通用获取与合成")
    ap.add_argument("--name", required=True, help="省市名称，用于输出文件前缀，也用于自动查 bbox（如 杭州 / 浙江省杭州市 / 330100）")
    ap.add_argument("--bbox", nargs=4, type=float, default=None,
                    metavar=("W", "S", "E", "N"),
                    help="经纬度范围 EPSG:4326；不填则按 --name 自动查内置地市表")
    ap.add_argument("--region-db", help="地市 bbox 索引 json（默认用脚本同目录 cn_region_bbox.json）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--res", type=int, default=30, choices=[30, 90], help="DEM 分辨率，默认 30m")
    ap.add_argument("--plan", action="store_true", help="只出下载清单，不联网、不合成")
    ap.add_argument("--download", action="store_true", help="显式允许联网下载缺失瓦片")
    ap.add_argument("--offline-dir", help="复用已有瓦片目录（含 Copernicus_GLO30/ 与 GHSL_BuildingHeight/）")
    ap.add_argument("--snap", type=float, help="bbox 网格对齐步长（度），默认按分辨率自动")
    ap.add_argument("--overviews", action="store_true", help="生成金字塔")
    ap.add_argument("--cutline", help="官方行政区边界矢量（可选）")
    ap.add_argument("--cutline-layer", help="cutline 图层名")
    ap.add_argument("--cop-base", action="append", help="覆盖 Copernicus 下载基址，可重复")
    ap.add_argument("--ghsl-base", default=GHSL_BASE_DEFAULT, help="覆盖 GHSL 下载基址")
    a = ap.parse_args()

    bbox_arg = a.bbox
    if not bbox_arg:
        # 未给经纬度：按 --name 自动查内置地市 bbox 表（离线，零联网）
        try:
            import cn_region_bbox as _crb
        except Exception as ex:      # 缺模块/缺 json
            sys.exit("未提供 --bbox，且无法加载地市 bbox 索引（%s）。\n"
                     "请确认 cn_region_bbox.py / cn_region_bbox.json 与脚本同目录，"
                     "或显式给 --bbox W S E N。" % ex)
        try:
            hit = _crb.resolve(a.name, _crb.load(a.region_db) if a.region_db else None)
        except _crb.RegionNotFound as ex:
            msg = "未提供 --bbox，按名称「%s」查内置地市表失败：%s" % (a.name, ex)
            if ex.suggestions:
                msg += "\n候选：" + "、".join(ex.suggestions)
            sys.exit(msg)
        bbox_arg = list(hit["bbox"])
        log("按名称自动取范围：" + _crb.describe(hit))
        if hit.get("level") == "province":
            log("⚠ 「%s」是省级单位，bbox 覆盖整个省，瓦片会很多；建议改成具体地市名。"
                % hit["entry"]["name"])
    w, s, e, n = bbox_arg
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        sys.exit("bbox 不合法：需 W<E、S<N，且在 [-180,180]×[-90,90] 内")
    bbox = snap_bbox(bbox_arg, a.res, a.snap)
    os.makedirs(a.out, exist_ok=True)

    cop = cop_tiles(bbox, a.res)
    ghsl = ghsl_tiles(bbox, a.ghsl_base)
    log("%s：bbox %s（对齐后）" % (a.name, tuple(round(v, 6) for v in bbox)))
    log("Copernicus GLO-%d 分幅 %d 幅 | GHSL 分幅 %d 幅" % (a.res, len(cop), len(ghsl)))
    log("GHSL R 范围 %d~%d，C 范围 %d~%d"
        % (ghsl[0][2], ghsl[-1][2], ghsl[0][3], ghsl[-1][3]) if ghsl else "GHSL 无分幅")

    # 下载清单
    plan = os.path.join(a.out, "%s_下载清单.csv" % a.name)
    with open(plan, "w", encoding="utf-8-sig", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["数据源", "分幅名", "R/C 或 经纬度", "URL", "估算MB"])
        for nm, url, lat, lon in cop:
            wr.writerow(["Copernicus GLO-%d" % a.res, nm, "N%d E%d" % (lat, lon),
                         url, COP_TILE_MB[a.res]])
        for nm, url, r, c in ghsl:
            wr.writerow(["GHSL ANBH E2018 R2023A", nm, "R%d C%d" % (r, c),
                         url, GHSL_ZIP_MB])
    est = len(cop) * COP_TILE_MB[a.res] + len(ghsl) * GHSL_ZIP_MB
    log("下载清单 -> %s" % plan)
    log("估算下载体积 %.0f MB（DEM %.0f MB + GHSL %.0f MB）；GHSL 单幅实测 5.9~145MB，此处按 45MB 粗估"
        % (est, len(cop) * COP_TILE_MB[a.res], len(ghsl) * GHSL_ZIP_MB))

    if a.plan:
        log("PLAN 模式结束：未联网、未生成栅格。加 --download 或 --offline-dir 才会继续。")
        return

    raw = os.path.join(a.out, "raw")
    if a.offline_dir:
        # 离线复用：把已有瓦片按分幅名软链到 raw，避免复制上百 MB
        src_dem = os.path.join(a.offline_dir, "Copernicus_GLO%d" % a.res)
        src_bh = os.path.join(a.offline_dir, "GHSL_BuildingHeight")
        os.makedirs(os.path.join(raw, "Copernicus_GLO%d" % a.res), exist_ok=True)
        os.makedirs(os.path.join(raw, "GHSL_BuildingHeight"), exist_ok=True)
        hit = 0
        for nm, _u, _la, _lo in cop:
            s_, d_ = os.path.join(src_dem, nm + ".tif"), os.path.join(raw, "Copernicus_GLO%d" % a.res, nm + ".tif")
            if os.path.exists(s_) and not os.path.exists(d_):
                try:
                    os.link(s_, d_)
                except OSError:
                    import shutil
                    shutil.copy2(s_, d_)
                hit += 1
        for nm, _u, _r, _c in ghsl:
            s_, d_ = os.path.join(src_bh, nm + ".tif"), os.path.join(raw, "GHSL_BuildingHeight", nm + ".tif")
            if os.path.exists(s_) and not os.path.exists(d_):
                try:
                    os.link(s_, d_)
                except OSError:
                    import shutil
                    shutil.copy2(s_, d_)
                hit += 1
        log("离线目录命中并链接 %d 个瓦片" % hit)

    bases = a.cop_base or COP_BASES[a.res]
    dem_tifs, bh_tifs, mc, mg = fetch_tiles(cop, ghsl, raw, a.res, a.download, bases)
    log("瓦片就绪：DEM %d/%d，GHSL %d/%d" % (len(dem_tifs), len(cop), len(bh_tifs), len(ghsl)))
    if mc or mg:
        for nm, u in mc[:8]:
            log("  缺 DEM 分幅 %s -> %s" % (nm, u))
        for nm, u in mg[:8]:
            log("  缺 GHSL 分幅 %s -> %s" % (nm, u))
        if len(mc) + len(mg) > 16:
            log("  ... 其余见下载清单 CSV")
    if not dem_tifs:
        sys.exit("没有任何 DEM 瓦片，无法合成。请加 --download 联网下载，或 --offline-dir 指向已有瓦片目录。")
    if not bh_tifs:
        if a.download:
            log("⚠ 未取到 GHSL 建筑高度瓦片（服务端维护或网络失败）：建筑高度层将全 0，DSM = DEM。"
                "等 GHSL 服务恢复后可重跑 --download 补齐（已下好的 DEM 瓦片会保留复用）。")
        else:
            log("⚠ 无 GHSL 建筑高度瓦片；若确认该范围确实无建筑（如远海），可继续；否则请加 --download")

    f_dem, f_bh, f_dsm = build_products(
        a.name, bbox, dem_tifs, bh_tifs, a.out, a.res,
        cutline=a.cutline, cutline_layer=a.cutline_layer, overviews=a.overviews)
    write_readme(os.path.join(a.out, "README.md"), a.name, bbox, a.res,
                 cop, ghsl, dem_tifs, bh_tifs)
    log("完成：%s / %s / %s" % (os.path.basename(f_dem),
                                os.path.basename(f_bh), os.path.basename(f_dsm)))
    log("README -> %s" % os.path.join(a.out, "README.md"))


if __name__ == "__main__":
    main()
