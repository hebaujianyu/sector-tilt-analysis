# -*- coding: utf-8 -*-
"""dem_dsm —— 插件内嵌的 DEM/DSM 获取内核。

把区域 DEM/DSM 生成规则参数化：给定经纬度范围，即可生成三件套
（Copernicus GLO-30 裸地 DEM + GHSL 建筑高度 + DSM = DEM + 建筑高度）。

文件：
    build_dem_dsm.py        核心脚本（选瓦片 / 下载 / 合成三件套），由 runner 子进程调用
    cn_region_bbox.py       地市名 → 经纬度范围查表（运行期零联网）
    cn_region_bbox.json     509 条全国地级市/省级外接矩形（约 70KB，不含边界线）
    build_region_bbox_db.py 重建地市表（一次性联网，界面不会调用）
    runner.py               找 QGIS 自带 python / 子进程环境 / 拼命令行
"""
