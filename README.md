# 扇区一键 Tilt 分析（Sector Tilt Analysis）

QGIS 插件 · 扇区垂直波瓣（Tilt）分析 + 环向阻挡评估（45°×8）+ DEM/DSM 自主获取
适用：QGIS 3.16+（兼容 4.x，Windows 实测 3.34 LTR）· GPLv3 · 分析引擎已内嵌 `vendor/`，无需安装其他插件。

## 功能一览

| # | 功能 | 说明 |
|---|---|---|
| 1 | **点选即算** | 工具栏开启点选后点击地图任意扇区/工参/站点要素（4G/5G 通用），自动解析小区号 → 发现工参图层 → 读取经纬度、挂高、方位角、机械下倾、电子下倾 → 填入垂直波瓣分析并**自动运行**；也可选中要素自动展现，或手填参数分析 |
| 2 | **地形剖面图** | 铁塔 + 主/上/下波束 vs 地形剖面，标注各波束首次触地点与距离、遮挡角与余高，山区遮挡一目了然。DEM 默认在线（Open-Meteo，受每日免费配额限制、可能较慢），可切本地 DEM 离线（秒级） |
| 3 | **覆盖地图** | 扇区足迹、覆盖足迹、铁塔、主波束落点与上下触点，叠加在所选的工程内底图图层（如天地图影像 / OSM）上，扇区方向与覆盖范围直观可见 |
| 4 | **环向覆盖评估** | 任一位置（地图点选或手输经纬度）按 45°×8 个方向逐向生成地形剖面 + 中心阻挡玫瑰图，输出各方向首次遮挡距离 |
| 5 | **下倾优化**（进阶） | 按最大覆盖 / 目标距离 / 均匀覆盖自动搜索最优总下倾 |
| 6 | **DEM/DSM 自主获取** | 输入地市名自动匹配经纬度范围（内置 509 条离线地级市/省级范围表，支持全称、简称、省+市、adcode，重名给候选），产出 30m 裸地 DEM（Copernicus GLO-30）、建筑高度（GHSL）与 DSM = DEM + 建筑高度，生成后自动加入地图并把分析数据源切到本地 DEM |

## 效果图

### Tab1 · 扇区垂直波瓣分析（左参数 / 上地形剖面 / 下覆盖地图）

![Tab1 完整窗口](docs/img/tab1_full_window.jpg)

城区站实例（本地 DEM 离线 + 天地图影像底图）：方位角 60°、挂高 31 m、机械 0° + 电子 6°、最大距离 2000 m → **主波束 282 m 触地，覆盖足迹 184~524 m**。

### Tab2 · 环向剖面九宫格（8 方向 + 中心阻挡玫瑰图）

![Tab2 环向剖面九宫格](docs/img/tab2_ring_9grid.jpg)

8 个方向剖面 + 中心阻挡玫瑰图 + 左侧结论表；本例 8 个方向全部存在地形遮挡（100 m ~ 525 m）。

### Tab3 · DEM/DSM 获取（填地市名 → 一键出三件套）

![Tab3 DEM/DSM 获取：联网下载](docs/img/tab3_dem_download.jpg)

![Tab3 DEM/DSM 获取：合成完成](docs/img/tab3_dem_result.jpg)

只填「区域名称」即自动算经纬度范围；联网下载（需勾选确认）或复用本机瓦片离线合成，产出 30 m 裸地 DEM + 建筑高度 + DSM 并自动加入地图。

更多示例（山区站 845 m 遮挡实例等）见 [`docs/使用说明.md`](docs/使用说明.md) 第四节。

## 依赖

- QGIS 3.16+（兼容 4.x）
- **无需安装任何其他插件**：垂直波瓣分析引擎已内嵌于 `vendor/`
- 建议当前 QGIS 项目中至少有一个栅格/底图图层（供覆盖地图叠加与高程占位）

## 安装

**方式 1：从 ZIP 安装（推荐）**

QGIS → 插件 → 管理并安装插件 → 从 ZIP 安装 → 选择 `sector_tiltm_auto-<版本>.zip` → 安装插件 → 重启 QGIS。

**方式 2：手动复制**

把整个 `sector_tiltm_auto/` 文件夹复制到 QGIS 用户插件目录：

```
C:\Users\<用户名>\AppData\Roaming\QGIS\QGIS3\profiles\default\python\plugins\sector_tiltm_auto\
```

重启 QGIS → 插件管理器中勾选启用 → 工具栏出现「扇区一键Tilt分析」按钮。

## 用法

1. 打开含扇区/工参的 QGIS 项目（已加载经纬度、方位角、挂高、倾角等字段的矢量层；底图可选）。
2. 点击工具栏「扇区一键Tilt分析」按钮（可勾选，进入点选模式）。
3. 在地图上点击一个小区要素 → 自动弹出垂直波瓣分析并跑出结果（剖面 + 覆盖地图 + 下倾建议）。
4. 可继续点下一个小区；再点一次按钮退出点选模式。
5. 需要本地高程时，用工具箱第 3 个标签页「DEM/DSM 获取」：填地市名 → 选模式 → 运行，产物自动加载并切换数据源。
6. 想做某点的全向阻挡评估，用第 2 个标签页「环向剖面 (45°×8)」。

详细步骤、参数速查与常见问题见 [`docs/使用说明.md`](docs/使用说明.md)。

## 可选配置（QGIS 项目变量）

- `@gongcan_layer`：指定工参图层名（有多张候选时跳过选择框）
- `@basemap_keyword`：底图模糊匹配关键词（默认 `sanwei`）
- `@coverage_layer`：覆盖图层名（预留，RSRP 统计用）

## 实现说明

- 字段自动映射：中英文 + 模糊匹配（主流厂商导出字段差异自动适配），小区号自动识别 CGI / ECGI / UniqueID / Cnum / gNodeBID-CellID 等字段，无需手动配置。
- 完全独立：弹窗、分析引擎、地图控件全部内嵌，不引用任何外部插件，分享给同事即拷即用。
- 界面全中文化：参数面板、图例、按钮、提示均为中文。
- 数据本地处理；仅「Open-Meteo 在线 DEM」与「DEM/DSM 联网下载（需显式勾选确认）」会访问公开地址，且不上传任何本机数据。

## English

**Sector One-Click Tilt Analysis** — a QGIS plugin (3.16+, 4.x compatible) for cellular sector vertical-beam analysis, ring blocking assessment and DEM/DSM fetching. The analysis engine is embedded in `vendor/`; no other plugin is required.

- **Click-to-analyze**: pick any sector / engineering-parameter / site feature (4G/5G) and the plugin parses the cell ID, discovers the engineering-parameter layer, reads latitude/longitude, height, azimuth, mechanical and electrical tilt, fills the vertical beam analysis dialog and **runs the analysis automatically**; selection auto-show and manual parameter analysis are also supported.
- **Terrain profile**: tower + main/upper/lower beams vs terrain, marking the first ground contact and distance of each beam, shielding angle and clearance. DEM is fetched online by default (Open-Meteo, daily free quota, may be slow) or can be switched to a local DEM (offline, seconds).
- **Coverage map**: sector footprint, coverage footprint, tower, main-beam landing point and upper/lower contacts drawn over a basemap layer chosen from the project.
- **Ring blocking assessment (45°×8)**: for any location, eight terrain profiles every 45° plus a central blocking rose, with first blocked distance per direction.
- **Tilt optimizer**: searches the optimal total tilt for maximum coverage / target distance / uniform coverage.
- **DEM/DSM fetch**: type a city name to auto-resolve its bounding box (bundled offline table of 509 prefecture/city/province extents; full/short name, province+city, adcode; duplicate names return candidates) and produce 30 m bare-earth DEM (Copernicus GLO-30), building height (GHSL) and DSM = DEM + building height, then load them and switch the analysis source to the local DEM.
- License: GPLv3 (the engine is derived from TiltMaster by Achmad Amrulloh).

## 作者

陈建雨 · 569330236@qq.com

## 许可

本插件基于 GPLv3 许可开源，分析引擎部分由原作者（Achmad Amrulloh）的 TiltMaster 插件派生，相关源文件头部保留原许可与版权声明。

## 上架状态

QGIS 官方插件库（plugins.qgis.org）上架包见 Releases / 同目录 `sector_tiltm_auto-<版本>.zip`；源码仓库：https://github.com/hebaujianyu/sector-tilt-analysis
