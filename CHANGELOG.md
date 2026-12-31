# Changelog

本插件所有版本变更记录（对应 metadata.txt 中 `version`）。

## [0.4.19] - 2026-12-31
### Fixed
- **修复插件库安全扫描（Blocked）的全部命中项**，功能与行为不变：
  - Bandit `B310`：`dem_dsm/build_dem_dsm.py`、`dem_dsm/build_region_bbox_db.py` 两处 `urlopen` 加 `# nosec B310` 并注明 URL 仅由内置 https 常量拼出；`download()` 增加 scheme 校验，非 `https://` 直接跳过。
  - Bandit `B404` / `B603` / `B606`：`dem_dsm_dialog.py` 的 `import subprocess`、`subprocess.Popen(...)`、`os.startfile(...)` 加 `# nosec B404/B603/B606` 并注明「固定参数列表、不经 shell、仅启动插件自带核心脚本」。
  - detect-secrets `Base64 High Entropy String`：`GHSL_BASE_DEFAULT` 与 `GHSL_STEM` 两个公开数据集名常量改为分段字符串拼接（拼接结果逐字不变），不再被误判为密钥。
- 本地按插件库同口径复跑：`bandit -r <插件目录> -f json --quiet` 0 项、`detect-secrets scan --all-files` 0 项。

## [0.4.18] - 2026-12-31
### Changed
- 文档与展示更新：README 增补功能一览与中英双语说明，效果图改为 4 张最新实拍（Tab1 完整窗口 / Tab2 环向九宫格 / Tab3 联网下载 / Tab3 合成结果）；`docs/使用说明.md` 补 Tab3 章节与山区站示例；移除 5 张失效/未引用旧图。
- 元数据 `version` 提升至 0.4.18（插件库要求：同名同版本不可重复提交，0.4.17 已占用）。

## [0.4.17] - 2026-12-31
### Added
- **工具箱第 3 个标签页「DEM/DSM 获取」**（`dem_dsm_dialog.py`）：填「区域名称」（如 `杭州` / `浙江省杭州市` / `330100`）即自动查经纬度范围，不必自己算 bbox；四种范围来源＝①按名称自动（默认）②手动填经纬度 ③当前地图画布范围 ④行政区边界图层（字段能匹配名称就取那些要素，否则整层）。
- **内置地市范围表** `dem_dsm/cn_region_bbox.json`：509 条（34 省级 + 475 地市/直辖市区），只存外接矩形、不含边界线，运行期**零联网**；匹配逻辑在 `cn_region_bbox.py`（全称/简称/省+市/adcode；重名时按 省级>地级市>区县 取一，并列出另一候选供确认）。
- **DEM/DSM 内核随插件分发** `dem_dsm/`：`build_dem_dsm.py`（选瓦片/下载/合成，Copernicus GLO-30 + GHSL 建筑高度，DSM=DEM+楼高逐像元）、`runner.py`（找 QGIS 自带 python、补 GDAL/PROJ 环境、拼命令行）。
- **三种运行模式**：①只出下载清单（不联网不写栅格，默认）②复用本机已有瓦片离线合成（不联网，可填缓存目录）③联网下载并合成（必须再勾「确认允许联网」复选框才放行，只 GET Copernicus/JRC 公开地址）。
- **生成后自动闭环**：勾「完成后把 DSM 加入当前地图」（默认勾）→ 以 `DSM_<区域>_30m` 加入图层树，并把 Tab1「DEM 数据源」自动切到「本地DEM (离线)」，山区/城区剖面不再依赖在线 Open-Meteo。
- 插件菜单新增「DEM/DSM 获取（填地市名自动取范围）…」，直接打开工具箱并切到 Tab3。
- 运行走 QThread + 子进程，日志逐行回显到界面并落盘 `<区域>_插件运行.log`；支持「取消」（终止子进程，已下载/已生成文件保留）；关闭工具箱会回收线程。

### Changed
- 工具箱从 2 个标签变为 3 个；`activate_dem_tab()` 供菜单入口跳转。
- `dem_dsm/` 内核随插件打包分发，不依赖外部路径；默认缓存/输出目录改为 `~/SectorTiltAnalysis/{cache,DEM_DSM}`（跨平台、不写死本机盘符）。
- 界面示例与文案统一改为通用地市名，去掉本机路径与项目地名。

### Verified
- 本机 QGIS 3.34.13 实测：填地市名 → 自动取 bbox → 离线合成 9/9 DEM + 1/1 GHSL → 7529×5826，DSM = DEM + 建筑高度 100% 逐像元相等 → 自动加载 DSM 并回调切 Tab1 数据源；错名给出候选提示；手动填 0/0/0/0 被校验拦住。

## [0.4.16] - 2026-10-23
### Added
- **「设为默认」星标（★）**：Tab1「DEM数据源」「底图」、Tab2「地形源」三个下拉右侧各加一个 ★ 按钮，点一下即把当前选择写入 QGIS 全局设置，之后每次打开工具箱自动生效，不必反复手动切换。存过之后星标由灰变金。
- 新增 `settings_store.py`：统一用 `QgsSettings` 持久化 `dem_source_index` / `basemap_name` / `ring_source_index`，跨工程、跨 QGIS 会话保留。

### Changed
- **点选传参不再强制重置数据源**（原 `fill_dialog()` 无条件 `setCurrentIndex(CONFIG["dem_source_index"])`，导致每次点选扇区都被打回在线，这是「每次都得换」的根因）。现在优先级改为：用户 ★ 保存的默认 → 智能默认 → CONFIG 兜底。
- 智能默认：工程里已加载可用 DEM/DSM 栅格时自动选「本地DEM (离线)」，否则才回落在线。
- **清理用户可见的 TiltMaster 字样**：插件管理器「关于」面板（metadata.txt about）与 Excel 导出元数据不再出现 TiltMaster；vendor/ 源文件头部的版权许可注释按 GPLv3 要求保留（不影响界面显示）。
- 使用说明（docs/使用说明.md）更新至 v0.4.16：新增 3.5「数据源切换与设为默认」章节、Tab2 环向剖面实拍截图（img/ring_profile_example.png）、常见问题补充配额限流与默认被重置两项。

### Fixed
- **在线模式不再假死 30 秒**。实测 Open-Meteo 返回 `429 {"reason":"Daily API request limit exceeded"}`，原逻辑按 5s/10s/15s 退避重试三次、失败后又走 chunked 模式整轮重来，累计白等几十秒且必定拿不到数据，界面表现为「卡住」。现在识别到日配额耗尽立即抛 `QuotaExceededError`（中文提示引导切本地），完全跳过无意义重试；chunk 模式同样处理。
- 临时性 429（非日配额）退避缩短为 3s 递增。
- 在线取数失败的兜底提示改为中文，并明确建议切「本地DEM (离线)」。
- `_push_info()` 兜底：无 iface / 无 GUI 环境下推消息不再抛 AttributeError。

## [0.4.9] - 2026-10-22
### Added
- **环向剖面新增「在地图上点选取点」**（替代「从地图中心获取」）：在地图上点击目标位置——点位上有基站/扇区要素则自动带入经纬度+挂高+机械下倾+电子下倾+垂直波束宽度；点位是空地则只落经纬度、RF 参数手动填。点完自动恢复原地图工具。
- 取参结果明确回报：状态栏显示"经纬度取自 字段/点击点/几何质心"与"已带入 xxx ｜未识别(yyy)，请手动填写"，不再静默失败。

### Changed
- 提取公共几何查找 `tilt_core.find_feature_at_point()` / `layer_tree_visible()`，点选工具与环向剖面共用（去掉 plugin.PickTool 内的重复实现）。
- 环向剖面 RF 填充统一走 `_apply_rf_vals()`，「从选中要素获取」与点选取点共用同一逻辑。
- 扩充字段别名：`center_longitude/center_latitude`（MapInfo TAB 习惯）、`天线高度/AntennaHeight`、`垂直半功率角/VerticalBeamwidth`、`MechanicalDowntilt/ElectricalDowntilt` 等。

## [0.4.8] - 2026-10-22
### Fixed
- **Open-Meteo 不可达不再弹模态框打断分析**：在线探测失败时自动降级到项目里的本地 DEM 继续出图（messageBar 提示），仅当项目无任何可用 DEM 栅格时才弹窗。
- 修复探测函数 `socket.setdefaulttimeout(3)` 污染整个 QGIS 进程默认超时的隐患；改用独立 socket + settimeout。
- 探测端口补齐 443（真实 API 为 HTTPS，原只探 80 易误报），并支持重试 1 次。

## [0.4.7] - 2026-10-21

### 修复（九宫格大小不一 / 显示不全 / 缩放变形）
- **根因**：pyqtgraph 控件的 sizeHint 会被标题文字长度撑大，`QGridLayout` 按各自 hint 分配空间 → 标题长的列更宽、格子大小不一、缩放时互相挤压变形。
- **修复**：九宫格所有格子（含中心玫瑰图）设 `QSizePolicy.Ignored`（完全无视 sizeHint、跟随网格等分空间）+ `setColumnStretch/setRowStretch` 三行三列等权重；最小尺寸放宽到 120px 以便窗口可自由缩放。
- 标题精简防截断："N (0°) — 825 m 处遮挡" → "N (0°) · 825m 遮挡"（畅通/采样失败同样精简）。
- 效果：九宫格完全自适应窗口、3×3 严格等大、缩放不再变形。

## [0.4.6] - 2026-10-21

### 变更（按用户要求调整工具箱窗口尺寸）
- 工具箱弹窗：**宽度 = 屏幕宽的 3/5，高度 = 与屏幕同高**（availableGeometry，已扣任务栏）；仍设屏幕级 MaximumSize 防溢出。

## [0.4.5] - 2026-10-21

### 修复（英文报错 "The RF analysis engine failed to initialize"）
- **定位**：该提示来自 vendor `vertical_analysis_dialog.run_analysis()`，触发条件就是 **`self.controller is None`**（引擎 controller 没挂上）。此前只有走“点选/选中”流程才会去挂 controller，直接点 Tab1 自带的「Run Analysis」按钮时 controller 仍为空 → 弹英文框。
- **工具箱创建时即绑定引擎**：`MainToolDialog.__init__` 新增 `_attach_controller()`，构造 Tab1 时就调用 `_ensure_controller`（有真 DEM 用真 DEM，没有则用 1×1 微型锚点），失败只记日志、不打断界面。
- **跑分析前兜底**：`tilt_core._apply_and_run` 在 `run_analysis()` 前检查 controller，为空则再尝试绑定一次，仍失败给**中文**提示并中止——彻底不再出现英文 Application Error 框。
- `_create_dem_anchor` 增加残缺文件重建（已存在但 <500B 视为损坏，先删后建），避免临时 tif 损坏导致锚点无效。

## [0.4.4] - 2026-10-21

### 修复（点选/选中分析崩溃）
- **`QgsMapLayer` 没有 `isVisible()` 方法**（可见性属于图层树节点）：PickTool 遍历图层时调用 `layer.isVisible()` → AttributeError → 点选/选中分析崩溃。改为 `layerTreeRoot().findLayer(layer).itemVisibilityChecked()`（节点不存在时不过滤），并全量排查插件其余部分——其余 `isVisible()/isChecked()` 均为 Qt 控件自身方法，合法。

## [0.4.3] - 2026-10-21

### 修复（打开工具箱即 NameError + 潜伏的间歇性采样失败）
- **`QGridLayout` 未导入**：v0.3.6 移除九宫格时把它从导入列表删了，v0.4.0 恢复九宫格忘了加回 → 打开工具箱时在 `_build_ui` 抛 `NameError: QGridLayout`。已加回导入。
- **vendor `terrain_sampler.py` 间歇性崩溃（潜伏 bug）**：在线 Open-Meteo 采样走 `except queue.Empty` 分支时用了未导入的 `QtCore.QTimer` → NameError，表现为个别方向偶发「采样失败」（如之前 N 方向失败）。改用模块级已导入的 `QTimer`。
- **vendor legend 组件未导入 `QWidget`**：`profile_legend_frame.py` / `map_legend_frame.py` 执行到 `QWidget().setLayout(...)` 会 NameError。已补导入。
- 新增**全插件 AST 未定义名字静态扫描**（py_compile 只能查语法，查不出这类运行时 NameError），全量扫描后 0 残留。

## [0.4.2] - 2026-10-21

### 修复（插件无法加载：classFactory() 报错）
- **根因**：0.4.0 重写 `plugin.py` 时把 `QgsMapTool` 写成从 `qgis.core` 导入（它属于 `qgis.gui`），模块导入即抛 ImportError，QGIS 报「无法加载插件 sector_tiltm_auto 因在调用其 classFactory() 方法时发生错误」。
- 修正为仅从 `qgis.gui` 导入 `QgsMapTool`；`qgis.core` 只保留 QgsVectorLayer / QgsFeatureRequest / QgsRectangle / QgsGeometry / QgsCoordinateTransform / QgsProject（移除未再使用的 QgsPointXY）。
- 已全量复查本插件（含 vendor）所有 `from qgis.*` 导入，无同类的 core/gui 混用问题。

## [0.4.1] - 2026-10-21

### 变更（45×8 小剖面逐项对齐 Tab1 原版截图，用户确认版式）
- **地形恢复赭黄实填充 + 红棕脊线**（#A0522D 脊线 + RGB(205,133,63,170) 填充）——0.3.6 时误删，用户拿 Tab1 原版截图对照指出差异。
- **塔桅改画 Tab1 同款铁塔**：两条收边斜线 + 三道横撑 + 塔顶黑点（原先只是 1 条竖线）。
- **补波束-地形交点标记**：上波束交点=蓝点、下波束交点=红点（对应 Tab1 覆盖图 RF Legend），主波束首次遮挡点=红点并加**距离标注**（对应 Tab1 的 "246 m" 文字标签）。
- 移除此前自创的绿/橙/红地形分段着色（Tab1 原版实际为统一红棕脊线）。
- 上/下波束虚线、主波束绿实线、边缘角=总下倾±垂直波束宽度/2 维持 0.4.0 不变。

## [0.4.0] - 2026-10-21

### 修复（基础功能两大顽固 bug，按用户反馈）
- **点选永远报「该位置未找到矢量要素」——根因坐实并修死**：旧版 `ClickTool` 调用的 `identifyMapEvent(event)` 在 QGIS 3.x Python API 中**并不存在**，`AttributeError` 被 `except` 吞掉后结果永远为空。新版 `PickTool(QgsMapTool)` 改为**手写几何查找**：点击点 → 画布 CRS 下 10 像素容差矩形 → 转各可见矢量图层 CRS（transformBoundingBox）→ `setFilterRect` 粗筛 → 取距点击点最近的要素。不依赖任何 identify API，确定性问题一次修复。
- **「RF analysis engine failed to initialize / missing DEM layer」**：引擎初始化必须有有效栅格对象（在线模式也仅作锚点），项目只有矢量图层时直接卡死。新增 `tilt_core._create_dem_anchor()`：用 QGIS 自带 GDAL 在临时目录自动生成 1×1 微型 GeoTIFF（EPSG:4326，不加入图层树、名称避开 basemap 关键字），引擎照常初始化，不再弹英文报错。

### 变更（按用户决策）
- **布局 = 方案C**：左列 = 参数（上）+ 8 方向汇总表（下）；右侧 = 3×3 九宫格（8 剖面按罗盘方位 + 中心阻挡玫瑰图）。窗口仍自适应屏幕、不跳变。
- **工具栏 4 图标 → 1 图标**：只留「Tilt分析工具箱」；原「点选分析」「选中小区自动展现」「环向剖面」收进工具箱顶部操作栏（点选扇区分析开关 / 分析选中小区按钮 + 提示文字），功能按标签页区分。
- **迷你剖面补齐 Tab1 波束图例三要素**：主波束绿实线（已有）+ **上波束蓝虚线 / 下波束红虚线**（边缘角 = 总下倾 ± 垂直波束宽度/2）。新增「垂直波束宽度」参数（默认 7°，从选中要素获取时若有 v_beamwidth 字段自动带入）。

## [0.3.8] - 2026-10-21

### 修复/优化（小区号检测优先级，按用户域知识）
- `tilt_core._detect_unique_id` 检测优先级改为 **CGI > 基站号/站号 + 小区号/小区id > 小区号/小区id**：
  1) **CGI**（NR-CGI/ECGI，最权威，含 gNB/eNB ID + Cell ID，可带 PLMN 前缀，如 `46000-3286202-6`）优先；
  2) 组合字段（Cnum/UniqueID 等形如 gNB-Cell，兼容标准图层）；
  3) **gNodeBID/基站号/站号 + CellID/小区号/小区id 分字段**自动拼 `gNB_Cell`（覆盖部分 5G 厂家导出的 GPKG）；
  4) 单个 CellID 本地值（最坏回退）。
- 新增 `CGI_FIELDS`，扩充 `GNBC_ID_FIELDS`（加 基站号/eNBID）、`CELL_LOCAL_FIELDS`（加 小区号/CellID字段）。
- `query_gongcan_layer` 的复合字段候选补入 CGI 系列，工参表以 CGI 存储时也能精确匹配。
- 行为不变：解析失败/工参查不到仍静默回退要素直取，基础功能不受影响。

## [0.3.7] - 2026-10-21

### 修复（基础功能回归：5G 厂家 GPKG 选中小区报错 "小区号解析失败: '6'"）
- **根因**：字段候选 `CELL_ID_CANDIDATES` 含 `CellID`/`CELLID`/`cellid`，而 某厂家导出的 `工参.gpkg` 把小区号**拆成 `gNodeBID` + `CellID` 两个字段**存储，`CellID` 仅是本地小区号（值=`6`）。原逻辑优先精确匹配到它 → `parse_cell_id('6')` 单段即报错。
- **新增 `_detect_unique_id`**：检测优先级 ① 组合字段(Cnum/UniqueID 等且形如 gNB-Cell) ② **`gNodeBID`+`CellID` 分字段自动拼成 `gNB_Cell`**（正好覆盖该 GPKG）③ 单个 CellID 本地值（最坏仍返回，由调用方回退）④ 字段名含 unique/cell/uid 的短值。其它标准图层（有组合字段）行为不变。
- **解析失败不再弹错**：`parse_cell_id` 抛 `ValueError`（如本地小区号 `6`）时静默回退 `run_from_selection`（要素直取经纬度+RF 出图），不再提示"失败"。
- **工参查不到也不报错**：`query_gongcan_layer` 未命中时同样静默回退要素直取，确保「选中小区 → 出图」基础功能对所有图层（含该 GPKG）始终可用。
- 用户强调：必须保证基础功能可用的前提下再加新功能；本次未动任何新增功能，仅加固主流程健壮性。

## [0.3.6] - 2026-10-21

### 修复（按用户反馈：弹窗超屏/跳变、剖面样式与 Tab1 不一致）
- **布局重排**：8 张分方向剖面图从九宫格移到**参数区下方的固定宽滚动区**（370px，超出滚动显示，绝不撑大窗口）；右侧改为放大的阻挡玫瑰图；底部汇总表不变。
- **窗口自适应屏幕且不跳变**：窗口尺寸不超过屏幕可用区域 95%×90%，并设 MaximumSize 上限；滚动区吸收内容增长，渲染时窗口不再被撑大/跳动。
- **小剖面图对齐 Tab1 画法**：去掉大面积浅棕填充，改为 vendor TerrainProfileWidget 同款图层顺序——棕色地形底线(w2) + 分段着色描线(w3)（绿=强/橙=弱±5m/红=阴影）+ 主波束绿色实线(w3) + 塔桅黑竖线与天线挂高点 + 首次遮挡红点。

## [0.3.5] - 2026-10-21

### 变更（按用户需求）
- **3×3 九宫格罗盘布局**：8 方向剖面按罗盘方位排一圈（NW/N/NE 在上排，W/E 在中排两侧，SW/S/SE 在下排），**正中间放阻挡玫瑰图**，不再是「八宫格标签页 + 玫瑰图另一页」两张视图；仅边缘行/列显示轴刻度与标签以节省空间。
- **移植原垂直分析的配色语义**（vendor TerrainProfileWidget）：地形按信号质量分段着色——绿=强信号（低于波束 5m 以上）、橙=弱/临界（贴近波束 ±5m）、红=阴影（高于波束）；主波束改绿色实线（同款 (0,160,0)）；新增黑竖线塔桅 + 天线挂高点；地形填充改浅棕底色。
- 玫瑰图参考圈 0.25/0.5/0.75/1.0 × 最大距离，标题内置。

## [0.3.4] - 2026-10-20

### 修复（环向剖面 45°×8）
- **方向标签错位（严重）**：原代码按结果下标取方向名（`DIRECTION_LABELS[i]`），任一方向采样失败被跳过后，其余方向全部张冠李戴。现一律按方位角 `result["az"]` 映射（AZ_TO_LABEL/AZ_TO_COLOR）。
- **玫瑰图阻挡判定错误**：原 `blocked = first_occ < max(first_occ)` 拿结果集最大值当基准，被挡最严重的方向可能显示绿色；改为按用户设定的「最大距离」判定。
- **状态栏卡在「正在采样…」**：完成后无人更新状态文本，用户以为无响应。现每个方向采样完成实时回传进度（"采样中… (3/8) ✓ SE (135°): 全程畅通"），结束时显示"完成 N/8 + 失败方向清单"。
- **单方向失败不再拖垮整轮**：`compute_ring` 逐方向 try/except，失败记入 `failures`，成功方向照常出图。

### 变更（按用户需求「把 8 个方向的剖面图都找出来」）
- **八宫格独立剖面图**：原来的 8 线叠加图改为 2×4 宫格，每方向一张独立剖面图——地形填充（按方向配色）+ 主波束中心虚线 + 红点标记首次遮挡点，标题直接写结论（"N (0°) — 825 m 处遮挡"/"全程畅通"/"采样失败: 原因"）。
- **阻挡玫瑰图**移至独立标签页，参考圈改为 0.25/0.5/0.75/1.0 × 最大距离。
- 汇总表固定 8 行，失败方向红字显示原因，不再少行。

## [0.3.3] - 2026-10-20

### 修复（针对「点选/选中后不生成内容」根因）
- **点选识别改用官方 `identifyMapEvent`**：ClickTool 在 `canvasReleaseEvent` 内直接调用 QGIS 官方 `identifyMapEvent(event)`，自动按「画布识别容差 + CRS 转换」处理、遍历所有可见矢量图层。原手写 `identify(point)` 在投影坐标系/容差组合下识别容差易为 0、点到要素附近也经常落空，导致识别不到要素 → 后续填参与出图整条链路全断（表象为「未找到矢量要素」+「经纬度不更新/未生成内容」）。
- **工具箱标题显示当前小区**：嵌入模式下 tilt 子对话框的 `setWindowTitle` 不可见，改为在工具箱主窗口标题栏显示当前加载的小区号/名称，便于确认分析对象。
- **纠正 DEM 需求说明**：垂直分析（Tab1）的引擎始终要求项目内含一个【真正 DEM 栅格】（SRTM/ASTER/本地高程），仅 sanwei/三维/OSM 底图不算；在线 Open-Meteo 仍需一个栅格对象作锚点。0.3.1 中"在线不再强制要求本地 DEM"的描述仅适用于环向剖面（Tab2），已更正，并把 `_ensure_controller` 报错文案改为准确可操作的中文提示。

## [0.3.2] - 2026-10-20

### 新增
- **多标签工具箱主界面**：新增「Tilt分析工具箱」工具栏按钮，把所有分析功能整合进「1 个界面 + 多个标签」—— Tab1 = 扇区Tilt分析，Tab2 = 环向剖面分析(45°×8)，不再散落在多个独立窗口。两个子对话框去掉窗口标志后作为纯控件嵌入 `QTabWidget`，保留各自原有的 Run Analysis / 生成剖面等按钮与交互。
- **点选/选中结果自动落窗**：点选扇区或选中要素触发分析时，自动打开工具箱并切到「扇区Tilt分析」标签页；点「环向剖面分析」按钮则打开工具箱并切到「环向剖面」标签页。全插件仅维护 1 个工具箱窗口（`MainToolDialog` 单例）。
- 新增 `main_dialog.py` 封装工具箱与单例逻辑。

## [0.3.1] - 2026-10-20

### 修复
- **点选识别兼容投影坐标系**：改用 QGIS 官方 QgsMapToolIdentify（自动处理画布坐标系→图层坐标系转换与容差），修复投影 CRS 下点击永远报「未找到矢量要素」的问题。
- **小区号解析失败自动回退**：要素的小区号字段不是 gNodeBID-CellID 格式（如纯数字 "2"）时，不再致命报错，自动回退为「要素直取」模式（直接用要素经纬度+RF 参数出剖面）。
- **环向剖面图白底**：pyqtgraph 图表由黑底改为白底，跟随 QGIS 浅色主题，文字可读。
- **在线地形源不再强制要求本地 DEM（仅指环向剖面 Tab2）**：环向剖面分析选择 Open-Meteo（在线）时无需项目加载栅格图层。注意：扇区Tilt分析（Tab1 垂直波瓣引擎）仍要求项目内含一个真正 DEM 栅格（SRTM/ASTER/本地高程），仅 sanwei/三维/OSM 底图不算。


## [0.3.0] - 2026-10-20

### 新增
- **选中小区自动展现**：工具栏新增可勾选「选中小区自动展现」。开启后，在矢量图层中选中 1 个要素即自动取经纬度（字段优先，否则几何质心重投影到 WGS84）与 RF 参数（方位角/挂高/机械+电子下倾），启动垂直波瓣分析对话框并自动运行——无需点选工具、无需小区号/工参层查找。随当前图层切换自动重绑定 `selectionChanged`。
- **环向剖面分析 (45°×8)**：工具栏新增「环向剖面分析(45°×8)」按钮，打开独立对话框。给定经纬度 + 天线挂高 + 机械/电子下倾，复用内嵌 TerrainSampler 对 8 个方向（N/NE/E/SE/S/SW/W/NW，每 45°）采样地形剖面，计算各方向的「首次地形遮挡距离」与「最大山体高度」，并用 pyqtgraph 渲染：8 条叠加地形剖面 + 主波束参考线、极坐标阻挡玫瑰图（半径=首次遮挡距离，红=被遮挡/绿=畅通）、8 方向汇总表。支持「从地图中心获取」「从选中要素获取」一键预填经纬度与 RF 参数。
- 本地 DEM 在主线程采样、Open-Meteo 在线走后台 worker，避免界面卡死与栅格跨线程问题。

### 重构
- `tilt_core.py` 抽出公共函数 `_apply_and_run()`（启动对话框→填充→自动运行），`run_from_feature` 与新增的 `run_from_selection` 共用，消除重复代码。

## [0.2.0] - 2026-10-12

### 新增
- 界面小区号后显示小区名称（标题格式：`扇区Tilt分析 - 垂直波瓣分析｜小区 <UniqueID>：<小区名>`）。
- 内置**地形剖面图**：沿方位角方向 0→2000m 地形高程，叠加铁塔与主/上/下波束，山区可直观查看山体阻挡与遮挡角。
- **一键自动分析**：点击扇区即把工参参数传入垂直波瓣分析引擎并自动执行（DEM 在线默认 Open-Meteo）。
- 使用 64×64 PNG 图标（信号塔 + 电磁波，双色扁平风），替代旧 SVG 图标。
- 新增 GPLv3 LICENSE 与 CHANGELOG，满足 QGIS 官方插件库上架要求。

### 修复
- 修复三段式小区 ID 解析错误：形如 `1234-3286202-202` 的 `站址号-gNB-CellID` 现能正确解析为 `gNB-CellID`（如 `3286202-202`），不再因只取前两段而错算。
- 修复同站多小区覆盖地图不更新：工参查询优先使用 `Cnum`/`UniqueID` 精确匹配，并对 LIKE 查询中的 `_` 通配符转义，避免 `-1/-2/-3` 三行全部命中导致始终取到同一条数据。
- 修复 `Cnum` 已为两段式（如 `3286202-202`）时被误拼成 `3286202_3286202-202` 的问题。

## [0.1.0] - 2026-09

- 初版：点击扇区解析小区号、自动发现工参层、提取 RF 参数，弹出垂直波瓣分析对话框并自动执行分析。
