# -*- coding: utf-8 -*-
# ============================================================================
# dem_dsm_dialog.py —— 工具箱 Tab3「DEM/DSM 获取」
#
# 为什么放在插件里：Tab1/Tab2 都要 DEM 才能做地形剖面，插件原来没 DEM 时只能
# 退到 Open-Meteo 在线（被限流还假死）或 1×1 锚点；内置 DEM/DSM 获取后：
#     填地市名 → 自动查范围 → 下载/离线合成 → 三件套生成 → DSM 自动加载
#     → Tab1「DEM 数据源」自动切「本地DEM (离线)」→ 剖面离线秒出。
#
# 内核：dem_dsm/（build_dem_dsm.py + cn_region_bbox.py/json + runner.py），
# 与处理工具箱 script:dem_dsm_builder 共用同一套规则，单一真源。
#
# 铁律（别改坏）：
#   * 默认绝不联网：只有「③ 联网下载 + 勾选确认」两闸门同时满足才发 --download。
#   * 下载走 QThread + 子进程（不阻塞 QGIS 主线程，界面不假死，可取消）。
#   * 地市表只在插件目录 dem_dsm/cn_region_bbox.json，运行期零联网。
# ============================================================================

import os
import re
# subprocess 只用于启动插件自带的 dem_dsm/build_dem_dsm.py（QGIS 自带 python 解释器，
# 参数是固定列表，不经过 shell，也不拼接用户输入）
import subprocess  # nosec B404

from qgis.PyQt.QtCore import Qt, QThread, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QVBoxLayout, QWidget,
)
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsMapLayerProxyModel,
    QgsProject, QgsRectangle, QgsSettings,
)

try:
    from qgis.gui import QgsMapLayerComboBox
    _HAS_LAYERCOMBO = True
except Exception:  # nosec
    _HAS_LAYERCOMBO = False

from .dem_dsm import runner
from .dem_dsm import cn_region_bbox as crb

SETTINGS_GROUP = "sector_tiltm_auto/dem_dsm"
_USER_HOME = os.path.expanduser("~")
DATA_ROOT = os.path.join(_USER_HOME, "SectorTiltAnalysis")
DEFAULT_CACHE = os.path.join(DATA_ROOT, "cache")
DEFAULT_OUT_ROOT = os.path.join(DATA_ROOT, "DEM_DSM")

SRC_AUTO, SRC_MANUAL, SRC_CANVAS, SRC_LAYER = 0, 1, 2, 3


def safe_name(name):
    s = (name or "").strip() or "区域"
    return re.sub(r'[\\/:*?"<>|\r\n\t]', "_", s).strip(" .")


def _settings():
    return QgsSettings()


def _s_get(key, default=""):
    try:
        s = _settings()
        s.beginGroup(SETTINGS_GROUP)
        v = s.value(key, None)
        s.endGroup()
        return default if v is None else v
    except Exception:  # nosec
        return default


def _s_set(key, val):
    try:
        s = _settings()
        s.beginGroup(SETTINGS_GROUP)
        s.setValue(key, val)
        s.endGroup()
        s.sync()
    except Exception:  # nosec
        pass


def _to_4326(rect, crs):
    """矩形按 crs 转 EPSG:4326；已是经纬度或无效 crs 则原样返回。"""
    r = QgsRectangle(rect)
    try:
        if crs is not None and crs.isValid() and crs.authid().upper() != "EPSG:4326":
            tr = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4326"),
                                        QgsProject.instance())
            r = tr.transformBoundingBox(r)
    except Exception:  # nosec
        pass
    return r


def canvas_bbox_4326():
    from qgis.utils import iface
    canvas = iface.mapCanvas()
    r = _to_4326(canvas.extent(), canvas.mapSettings().destinationCrs())
    return (r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum())


def layer_bbox_4326(layer, name=""):
    """边界图层 → 经纬度 bbox：字段能匹配名称就取那些要素，否则整层范围。"""
    if layer is None:
        raise ValueError("请先在「④ 行政区边界图层」里选一个多边形图层。")
    rect, hit = None, 0
    nm = (name or "").strip()
    if nm:
        try:
            for f in layer.getFeatures():
                for v in f.attributes():
                    if isinstance(v, str) and v.strip() and (
                            v.strip() == nm or (len(nm) >= 2 and nm in v.strip())
                            or (len(v.strip()) >= 2 and v.strip() in nm)):
                        if f.hasGeometry():
                            g = f.geometry().boundingBox()
                            if not g.isEmpty() and not g.isNull():
                                rect = QgsRectangle(g) if rect is None else rect.combineExtentWith(g)
                                hit += 1
                        break
        except Exception:  # nosec
            rect, hit = None, 0
    note = ""
    if rect is None or rect.isEmpty():
        rect = layer.extent()
        note = "未匹配到名称「%s」的要素，取整层范围" % name
    else:
        note = "按名称「%s」匹配到 %d 个要素，取其合并范围" % (name, hit)
    r = _to_4326(rect, layer.crs())
    return (r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum()), note


class _RunWorker(QThread):
    """子进程跑 build_dem_dsm.py，逐行回传日志。"""

    line = pyqtSignal(str)
    finished_rc = pyqtSignal(int)

    def __init__(self, cmd, env, parent=None):
        super().__init__(parent)
        self.cmd = cmd
        self.env = env
        self.proc = None

    def run(self):
        try:
            # 命令由 run_core() 拼成固定 list：QGIS 自带 python + 插件内 build_dem_dsm.py + 已转义的参数，
            # 不经过 shell；此处用列表传参而非 shell 字符串
            self.proc = subprocess.Popen(  # nosec B603
                self.cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                env=self.env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as ex:  # nosec
            self.line.emit("启动核心脚本失败：%s" % ex)
            self.finished_rc.emit(-1)
            return
        try:
            for raw in self.proc.stdout:
                self.line.emit(raw.rstrip("\r\n"))
        except Exception:  # nosec
            pass
        try:
            rc = self.proc.wait()
        except Exception:  # nosec
            rc = -1
        self.finished_rc.emit(rc)

    def kill(self):
        try:
            if self.proc is not None:
                self.proc.terminate()
        except Exception:  # nosec
            pass


class DemDsmDialog(QWidget):
    """Tab3：DEM/DSM 三件套获取（名称→范围自动 → 三模式 → 自动加载 DSM）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker = None
        self._log_fp = None
        self._dsm_loaded_cb = None
        self._outdir_cur = ""
        self._build_ui()
        self._load_saved()
        self._sync_enabled()

    # ------------------------------------------------------------------ UI
    def set_dsm_loaded_callback(self, cb):
        self._dsm_loaded_cb = cb

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        tip = QLabel("填「区域名称」即可（如 杭州 / 浙江省杭州市 / 330100），"
                     "经纬度范围自动查本机内置地市表（509 条，离线）；"
                     "产物 = DEM 裸地 + 建筑高度 + DSM 合成 三张 30m 栅格。")
        tip.setWordWrap(True)
        tip.setObjectName("demDsmTip")
        root.addWidget(tip)

        # ---- 区域 / 范围 ----
        gb_area = QGroupBox("区域与范围")
        g = QGridLayout(gb_area)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)

        g.addWidget(QLabel("区域名称"), 0, 0)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("如 杭州 / 浙江省杭州市 / 330100")
        self.name_edit.setMaximumWidth(220)
        self.name_edit.textChanged.connect(self._sync_name_hint)
        g.addWidget(self.name_edit, 0, 1, 1, 2)

        g.addWidget(QLabel("范围来源"), 0, 3)
        self.src_combo = QComboBox()
        self.src_combo.addItems([
            "① 按区域名称自动查（推荐，离线）",
            "② 手动填经纬度",
            "③ 当前地图画布范围",
            "④ 行政区边界图层",
        ])
        self.src_combo.currentIndexChanged.connect(self._sync_enabled)
        g.addWidget(self.src_combo, 0, 4, 1, 4)

        g.addWidget(QLabel("西 W"), 1, 0)
        self.w_spin = self._spin(-180, 180)
        g.addWidget(self.w_spin, 1, 1)
        g.addWidget(QLabel("南 S"), 1, 2)
        self.s_spin = self._spin(-90, 90)
        g.addWidget(self.s_spin, 1, 3)
        g.addWidget(QLabel("东 E"), 1, 4)
        self.e_spin = self._spin(-180, 180)
        g.addWidget(self.e_spin, 1, 5)
        g.addWidget(QLabel("北 N"), 1, 6)
        self.n_spin = self._spin(-90, 90)
        g.addWidget(self.n_spin, 1, 7)

        g.addWidget(QLabel("边界图层"), 2, 0)
        if _HAS_LAYERCOMBO:
            self.layer_combo = QgsMapLayerComboBox()
            self.layer_combo.setFilters(QgsMapLayerProxyModel.PolygonLayer)
            self.layer_combo.setAllowEmptyLayer(True)
            g.addWidget(self.layer_combo, 2, 1, 1, 4)
        else:
            self.layer_combo = None
            g.addWidget(QLabel("（当前 QGIS 版本不支持图层下拉，请用其他范围来源）"), 2, 1, 1, 4)
        self.range_note = QLabel("")
        self.range_note.setObjectName("demDsmRangeNote")
        g.addWidget(self.range_note, 2, 5, 1, 3)
        root.addWidget(gb_area)

        # ---- 运行设置 ----
        gb_run = QGroupBox("运行设置")
        h = QGridLayout(gb_run)
        h.setHorizontalSpacing(8)
        h.setVerticalSpacing(6)

        h.addWidget(QLabel("运行模式"), 0, 0)
        self.mode_combo = QComboBox()
        self.mode_combo.addItems([
            "① 只出下载清单（不联网、不写栅格）",
            "② 复用本机已有瓦片离线合成（不联网）",
            "③ 联网下载公开数据并合成",
        ])
        self.mode_combo.currentIndexChanged.connect(self._sync_enabled)
        h.addWidget(self.mode_combo, 0, 1, 1, 3)

        self.confirm_check = QCheckBox("确认允许联网下载（仅模式③需要；只 GET Copernicus / JRC 公开数据，不上传本机数据）")
        self.confirm_check.toggled.connect(self._sync_enabled)
        h.addWidget(self.confirm_check, 0, 4, 1, 5)

        h.addWidget(QLabel("输出目录"), 1, 0)
        self.out_edit = QLineEdit()
        self.out_edit.setPlaceholderText("留空 = " + os.path.join(DEFAULT_OUT_ROOT, "<区域名称>"))
        h.addWidget(self.out_edit, 1, 1, 1, 6)
        self.btn_out = QPushButton("浏览…")
        self.btn_out.clicked.connect(self._pick_outdir)
        h.addWidget(self.btn_out, 1, 7)
        self.btn_open = QPushButton("打开")
        self.btn_open.setToolTip("打开输出目录")
        self.btn_open.clicked.connect(self._open_outdir)
        h.addWidget(self.btn_open, 1, 8)

        h.addWidget(QLabel("已有瓦片"), 2, 0)
        self.offline_edit = QLineEdit()
        self.offline_edit.setPlaceholderText(r"模式②必填，如 " + DEFAULT_CACHE)
        h.addWidget(self.offline_edit, 2, 1, 1, 6)
        self.btn_offline = QPushButton("浏览…")
        self.btn_offline.clicked.connect(self._pick_offline)
        h.addWidget(self.btn_offline, 2, 7)

        self.load_check = QCheckBox("完成后把 DSM 加入当前地图，并把 Tab1 数据源切到「本地DEM (离线)」")
        self.load_check.setChecked(True)
        h.addWidget(self.load_check, 3, 1, 1, 5)
        root.addWidget(gb_run)

        # ---- 操作行 ----
        row = QHBoxLayout()
        self.btn_run = QPushButton("运行")
        self.btn_run.setMinimumWidth(96)
        self.btn_run.clicked.connect(self.on_run)
        row.addWidget(self.btn_run)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.on_cancel)
        row.addWidget(self.btn_cancel)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        row.addWidget(self.progress, 1)
        root.addLayout(row)

        # ---- 日志 ----
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(4000)
        self.log_view.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        self.log_view.setPlaceholderText("运行日志会显示在这里（与处理工具箱同一套输出）")
        root.addWidget(self.log_view, 1)

    @staticmethod
    def _spin(lo, hi):
        sp = QDoubleSpinBox()
        sp.setDecimals(6)
        sp.setRange(lo, hi)
        sp.setSingleStep(0.1)
        sp.setValue(0.0)
        sp.setFixedWidth(96)
        return sp

    def _load_saved(self):
        self.name_edit.setText(str(_s_get("name", "") or ""))
        self.out_edit.setText(str(_s_get("outdir", "") or ""))
        off = str(_s_get("offline_dir", "") or "")
        if not off and os.path.isdir(DEFAULT_CACHE):
            off = DEFAULT_CACHE
        self.offline_edit.setText(off)
        try:
            idx = int(_s_get("src", SRC_AUTO))
            if 0 <= idx <= 3:
                self.src_combo.setCurrentIndex(idx)
        except Exception:  # nosec
            pass
        try:
            idx = int(_s_get("mode", 0))
            if 0 <= idx <= 2:
                self.mode_combo.setCurrentIndex(idx)
        except Exception:  # nosec
            pass

    def _save_state(self):
        _s_set("name", self.name_edit.text().strip())
        _s_set("outdir", self.out_edit.text().strip())
        _s_set("offline_dir", self.offline_edit.text().strip())
        _s_set("src", self.src_combo.currentIndex())
        _s_set("mode", self.mode_combo.currentIndex())

    # ------------------------------------------------------------------ 联动
    def _sync_name_hint(self):
        nm = self.name_edit.text().strip()
        if self.src_combo.currentIndex() == SRC_AUTO:
            if not nm:
                self.range_note.setText("")
            else:
                try:
                    hit = crb.resolve(nm)
                    w, s, e, n = hit["bbox"]
                    self.range_note.setText(
                        "%s（%s） bbox=%.3f, %.3f, %.3f, %.3f"
                        % (hit["entry"].get("name", ""), hit["entry"].get("adcode", ""),
                           w, s, e, n))
                except crb.RegionNotFound as ex:
                    self.range_note.setText("✗ 查不到：%s" % ("、".join(ex.suggestions) or "请换名称"))

    def _sync_enabled(self):
        src = self.src_combo.currentIndex()
        mode = self.mode_combo.currentIndex()
        manual = (src == SRC_MANUAL)
        for sp in (self.w_spin, self.s_spin, self.e_spin, self.n_spin):
            sp.setEnabled(manual)
        if self.layer_combo is not None:
            self.layer_combo.setEnabled(src == SRC_LAYER)
        self.offline_edit.setEnabled(mode == 1)
        self.btn_offline.setEnabled(mode == 1)
        self.confirm_check.setEnabled(mode == 2)
        if mode != 2 and self.confirm_check.isChecked():
            self.confirm_check.setChecked(False)
        if src == SRC_AUTO:
            self._sync_name_hint()
        else:
            self.range_note.setText("")

    # ------------------------------------------------------------------ 目录选择
    def _pick_outdir(self):
        d = QFileDialog.getExistingDirectory(self, "选择输出目录",
                                             self.out_edit.text().strip() or DEFAULT_OUT_ROOT)
        if d:
            self.out_edit.setText(d)

    def _pick_offline(self):
        d = QFileDialog.getExistingDirectory(self, "选择已有瓦片目录",
                                             self.offline_edit.text().strip() or DEFAULT_CACHE)
        if d:
            self.offline_edit.setText(d)

    def _open_outdir(self):
        d = self._resolve_outdir()
        if d and os.path.isdir(d):
            os.startfile(d)  # nosec B606
        else:
            QMessageBox.information(self, "DEM/DSM 获取", "输出目录还不存在：\n%s" % d)

    # ------------------------------------------------------------------ 解析范围
    def _resolve_outdir(self):
        nm = safe_name(self.name_edit.text())
        d = self.out_edit.text().strip()
        if not d:
            d = os.path.join(DEFAULT_OUT_ROOT, nm)
        return os.path.abspath(d)

    def _resolve_bbox(self, name):
        """按「范围来源」得到 EPSG:4326 bbox，返回 (bbox, 描述)。失败抛 ValueError。"""
        src = self.src_combo.currentIndex()
        if src == SRC_AUTO:
            if not name:
                raise ValueError("请先填「区域名称」（如 杭州）。")
            try:
                hit = crb.resolve(name)
            except crb.RegionNotFound as ex:
                tip = "；候选：" + "、".join(ex.suggestions) if ex.suggestions else ""
                raise ValueError("地市表里没找到「%s」。请换常见地市名（如 杭州 / 浙江省杭州市 / "
                                 "330100），或把范围来源改 ②手动 / ③画布 / ④图层。%s" % (name, tip))
            note = crb.describe(hit)
            if hit.get("level") == "province":
                note += "（注意：省级范围，瓦片较多，建议写到具体地市）"
            return hit["bbox"], note
        if src == SRC_MANUAL:
            bbox = (self.w_spin.value(), self.s_spin.value(),
                    self.e_spin.value(), self.n_spin.value())
            try:
                return runner.validate_bbox(bbox), "手动填写的 W/S/E/N"
            except ValueError as ex:
                raise ValueError("%s 当前 (%.6f, %.6f, %.6f, %.6f)" % ((str(ex),) + tuple(bbox)))
        if src == SRC_CANVAS:
            bbox = canvas_bbox_4326()
            return runner.validate_bbox(bbox), "当前地图画布范围"
        bbox, note = layer_bbox_4326(
            self.layer_combo.currentLayer() if self.layer_combo is not None else None, name)
        try:
            return runner.validate_bbox(bbox), "行政区边界图层：" + note
        except ValueError as ex:
            raise ValueError("从边界图层取到的范围不合法：%s" % ex)

    # ------------------------------------------------------------------ 运行
    def _append(self, text):
        self.log_view.appendPlainText(text)
        try:
            if self._log_fp is not None:
                self._log_fp.write(text + "\n")
                self._log_fp.flush()
        except Exception:  # nosec
            pass

    def on_run(self):
        if self._worker is not None and self._worker.isRunning():
            return
        name_raw = self.name_edit.text().strip()
        name = safe_name(name_raw)
        mode_idx = self.mode_combo.currentIndex()
        mode = (runner.MODE_PLAN, runner.MODE_OFFLINE, runner.MODE_DOWNLOAD)[mode_idx]

        if mode == runner.MODE_DOWNLOAD and not self.confirm_check.isChecked():
            QMessageBox.warning(self, "DEM/DSM 获取",
                                "当前是模式③「联网下载并合成」，但未勾选「确认允许联网下载」。\n"
                                "默认不联网是硬约束：请勾选确认，或改回模式①/②。")
            return
        try:
            bbox, note = self._resolve_bbox(name_raw)
        except ValueError as ex:
            QMessageBox.warning(self, "DEM/DSM 获取", str(ex))
            return
        core = runner.core_path()
        if not core:
            QMessageBox.critical(self, "DEM/DSM 获取",
                                 "找不到核心脚本：\n%s\n请确认插件 dem_dsm/ 目录完整。" % core)
            return
        py = runner.find_python()
        if not py:
            QMessageBox.critical(self, "DEM/DSM 获取",
                                 "找不到 QGIS 自带 python.exe（需含 osgeo.gdal + numpy）。")
            return

        outdir = self._resolve_outdir()
        offline_dir = ""
        if mode == runner.MODE_OFFLINE:
            offline_dir = os.path.abspath(self.offline_edit.text().strip()) \
                if self.offline_edit.text().strip() else ""
            if not offline_dir or not os.path.isdir(offline_dir):
                QMessageBox.warning(self, "DEM/DSM 获取",
                                    "模式②需要填一个存在的「已有瓦片目录」\n"
                                    "（含 Copernicus_GLO30/ 与 GHSL_BuildingHeight/，"
                                    "本机缓存通常在：\n%s）" % DEFAULT_CACHE)
                return
        try:
            os.makedirs(outdir, exist_ok=True)
        except Exception as ex:  # nosec
            QMessageBox.critical(self, "DEM/DSM 获取", "创建输出目录失败：%s" % ex)
            return

        res = 30
        cmd = runner.build_command(py, core, name, bbox, res, mode, outdir,
                                   offline_dir=offline_dir)
        self._save_state()
        self._outdir_cur = outdir

        # 日志文件（与工具箱日志分开命名，避免互相覆盖）
        try:
            self._log_fp = open(os.path.join(outdir, "%s_插件运行.log" % name),
                                "w", encoding="utf-8")
        except Exception:  # nosec
            self._log_fp = None

        self._append("=" * 64)
        self._append("DEM/DSM 三件套 · 区域=%s · 分辨率=%dm · 模式=%s"
                     % (name, res, runner.MODE_LABEL[mode]))
        self._append("取范围：%s" % note)
        self._append("范围 W/S/E/N = (%.6f, %.6f, %.6f, %.6f)（EPSG:4326）"
                     % tuple(bbox))
        self._append("输出目录：%s" % outdir)
        self._append("核心脚本：%s" % core)
        self._append("命令：%s" % " ".join('"%s"' % c if " " in c else c for c in cmd))
        if mode == runner.MODE_DOWNLOAD:
            self._append("⚠ 已显式允许联网：仅向 Copernicus / JRC 公开地址发 GET，"
                         "不上传本机数据。")
        self._append("=" * 64)

        self.progress.setRange(0, 0)          # busy 动画
        self.btn_run.setEnabled(False)
        self.btn_cancel.setEnabled(True)

        self._worker = _RunWorker(cmd, runner.child_env(py), self)
        self._worker.line.connect(self._on_line)
        self._worker.finished_rc.connect(self._on_finished)
        self._worker.start()

    def _on_line(self, line):
        self._append(line)
        if line.startswith("完成："):
            self.progress.setRange(0, 100)
            self.progress.setValue(95)

    def _on_finished(self, rc):
        self.btn_run.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(100 if rc == 0 else 0)
        name = safe_name(self.name_edit.text())
        outdir = self._outdir_cur
        if self._log_fp is not None:
            try:
                self._log_fp.close()
            except Exception:  # nosec
                pass
            self._log_fp = None
        if rc != 0:
            self._append("✗ 核心脚本退出码 %s（未成功）。完整日志：%s"
                         % (rc, os.path.join(outdir or ".", "%s_插件运行.log" % name)))
            return

        paths = runner.product_paths(outdir, name, 30)
        if os.path.isfile(paths["dsm"]):
            self._append("产物：DEM / 建筑高度 / DSM 三件套已生成 → %s" % outdir)
            if self.load_check.isChecked():
                self._load_dsm(paths["dsm"], name)
        elif os.path.isfile(paths["plan"]):
            self._append("清单已生成：%s（模式①不生成栅格）" % paths["plan"])
        else:
            self._append("未找到预期产物，请查看日志：%s"
                         % os.path.join(outdir or ".", "%s_插件运行.log" % name))

    def _load_dsm(self, dsm_path, name):
        try:
            from qgis.utils import iface
            lyr = iface.addRasterLayer(dsm_path, "DSM_%s_30m" % name)
            if lyr is None or not lyr.isValid():
                self._append("⚠ DSM 加载失败（文件在，图层无效）：%s" % dsm_path)
                return
            self._append("DSM 已加入地图：%s" % lyr.name())
        except Exception as ex:  # nosec
            self._append("⚠ DSM 加载异常（不影响产物）：%s" % ex)
            return
        if self._dsm_loaded_cb is not None:
            try:
                self._dsm_loaded_cb(dsm_path, name)
            except Exception as ex:  # nosec
                self._append("⚠ 切换 Tab1 数据源失败：%s" % ex)

    def on_cancel(self):
        if self._worker is not None and self._worker.isRunning():
            self._append("⏹ 用户取消，正在终止子进程…")
            self._worker.kill()
            self._worker.wait(3000)
            self._append("已取消；已下载/已生成的文件保留在输出目录。")
        self.btn_cancel.setEnabled(False)
        self.btn_run.setEnabled(True)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

    def shutdown(self):
        """窗口关闭时调用：别让 QThread 带病退出（否则 QGIS 可能崩）。"""
        try:
            if self._worker is not None and self._worker.isRunning():
                self._worker.kill()
                self._worker.wait(3000)
        except Exception:  # nosec
            pass
        try:
            if self._log_fp is not None:
                self._log_fp.close()
        except Exception:  # nosec
            pass
        self._log_fp = None
