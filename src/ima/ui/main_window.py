from pathlib import Path
import time
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QSplitter, QStackedWidget, QScrollArea, QToolBar, QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QMessageBox, QComboBox, QAbstractItemView

from ima.application.service import ApplicationService
from ima.ui.analysis_jobs import bind_measurements, start_analysis
from ima.ui.widgets import safe_hint
from ima.tasks.runner import TaskRunner
from ima.tasks.import_controller import ImportController
from ima.ui.import_progress import ImportProgressPanel
from ima.cad.topology import face_info, face_distance
from ima.ui.object_tree import ObjectTree
from ima.ui.viewport import CadViewport
from ima.ui.widgets import STATUS, KIND
from ima.ui.panels.model_panel import ModelPanel
from ima.ui.panels.material_panel import MaterialPanel
from ima.ui.panels.draft_panel import DraftPanel
from ima.ui.panels.feature_panel import FeaturePanel
from ima.ui.panels.load_panel import LoadPanel
from ima.ui.panels.results_panel import ResultsPanel
from ima.ui.theme import STYLE
from ima import __version__
from ima.ui.app_identity import application_icon
from ima.ui.workspace_layout import WorkspaceLayout
from ima.ui.preview_start import PreviewStart, dropped_model


class MainWindow(QMainWindow):
    """Composition and user commands only; analysis lives in the service."""
    import_finished = Signal(object)
    task_busy_changed = Signal(bool)

    def __init__(self, service=None, automated=False, import_cache_root=None):
        super().__init__()
        self.setWindowIcon(application_icon())
        self.service = service or ApplicationService()
        self.automated = automated
        self.document = None
        self.current_body_id = None
        self.project_path = None
        self.dirty = False
        self.pick_mode = None
        self.pick_body_id = None
        self.picked_faces = []
        self.pending_action = None
        self.pending_path = None
        self._after_prepare = None
        self.runner = TaskRunner(self)
        self.runner.succeeded.connect(self._analysis_ready)
        self.runner.failed.connect(self.show_error)
        self.runner.progress.connect(self._task_progress)
        self.runner.busy_changed.connect(self._busy)
        self.runner.cancelled.connect(self._task_cancelled)
        self.importer = ImportController(self, cache_root=import_cache_root, prepare_measurements=True)
        self.importer.busy_changed.connect(self._busy)
        self.importer.failed.connect(self._import_failed)
        self.importer.cancelled.connect(self._task_cancelled)
        self.import_metrics = {}
        self.setWindowTitle(f"注塑零件分析工具 {__version__} 预览版")
        self.setMinimumSize(600, 300)
        available = self.screen().availableGeometry()
        self.resize(min(1480, available.width() - 16), min(940, available.height() - 48))
        self.setStyleSheet(STYLE)
        self._build()
        self._connect()
        from ima.ui.import_view_fit import ImportViewFit
        self.import_view_fit = ImportViewFit(self)
        from ima.ui.view_tools.controller import ViewToolsController
        from .visibility_keys import VisibilityKeys
        self.visibility_keys = VisibilityKeys(self)
        self.view_tools = ViewToolsController(self)
        if hasattr(self.view_tools.overlay, 'mount'):
            self.view_tools.overlay.mount(self.viewer_toolbar_host, self.viewer_context_host)
        self.viewer_toolbar_host.layout().addWidget(self.selection_combo)
        self.viewer_toolbar_host.layout().addWidget(self.style_combo)
        self.statusBar().setFixedHeight(22)
        self.statusBar().setSizeGripEnabled(False)
        self.start_page = PreviewStart(self)
        self.setAcceptDrops(True)
        self.workspace.changed.connect(self._refresh_preview)
        self._refresh_preview()
        self.statusBar().showMessage("本地文件   ·   STEP / STP / IMA-PROJECT")

    def _build(self):
        toolbar = QToolBar()
        self.project_toolbar = toolbar
        toolbar.setObjectName('projectToolbar')
        toolbar.setStyleSheet("""
            QToolBar#projectToolbar { padding:4px 8px; spacing:6px; }
            QToolBar#projectToolbar QPushButton { padding:3px 9px; min-height:20px; }
            QToolBar#projectToolbar QComboBox { padding:3px 6px; min-height:20px; }
        """)
        toolbar.setFixedHeight(38)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        self.title_label = QLabel("  ◇  注塑零件分析工具    ", self)
        self.title_label.hide()
        self.title_label.setTextFormat(Qt.PlainText)
        self.title_label.setObjectName("title")
        self.title_label.setMaximumWidth(440)
        self.import_button = self._tool_button(toolbar, "打开 STEP", self.import_dialog)
        self.import_button.setObjectName("primary")
        self.open_button = self._tool_button(toolbar, "打开项目", self.open_dialog)
        self.save_button = self._tool_button(toolbar, "保存项目", self.save_dialog)
        self.objects_button = self._tool_button(toolbar, '零件列表', lambda: self.workspace.set_objects_visible(self.objects_button.isChecked()))
        self.objects_button.setCheckable(True)
        self.workspace_combo = QComboBox()
        self.workspace_combo.addItem('三维看图', 'preview')
        self.workspace_combo.addItem('工程分析（高级）', 'engineering')
        self.workspace_combo.currentIndexChanged.connect(lambda: self.workspace.set_mode(self.workspace_combo.currentData()))
        toolbar.addWidget(self.workspace_combo)
        self.review_button = self._tool_button(toolbar, "找筋位和柱", lambda: self.review.start("review"))
        self.review_button.setToolTip('查找可能的筋位和 BOSS 柱，逐处确认类型。要看设计建议，请点结构检查。')
        from ima.ui import snap_results
        self.snap_button = self._tool_button(toolbar, '卡扣检查', lambda: snap_results.start(self))
        self.snap_button.setToolTip('从已扣合的装配体查找直边卡扣，测量扣合量和有效宽度。')
        self.draft_button = self._tool_button(toolbar, "拔模检查", lambda: self.review.start("draft"))
        self.issues_button = self._tool_button(toolbar, '检查明细', lambda: self.workspace.set_issues_visible(self.issues_button.isChecked()))
        self.issues_button.setCheckable(True)
        stretch = QWidget()
        stretch.setSizePolicy(stretch.sizePolicy().Policy.Expanding, stretch.sizePolicy().Policy.Preferred)
        toolbar.addWidget(stretch)
        self.report_button = self._tool_button(toolbar, "导出报告", self.report_dialog)
        self.analyze_button = self._tool_button(toolbar, "分析纳入实体", self.analyze)
        self.analyze_button.setObjectName("primary")
        self.cancel_button = self._tool_button(toolbar, "取消任务", self.cancel_active_task)
        self.cancel_button.hide()
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.step_bar = QWidget()
        nav = QHBoxLayout(self.step_bar)
        nav.setContentsMargins(8, 3, 8, 3)
        self.step_bar.setStyleSheet("""
            QPushButton {background:#eff4fa; color:#395675; border:none; border-radius:7px; padding:6px;}
            QPushButton:hover {background:#deedff; color:#074e9f;}
            QPushButton:checked {background:#125dae; color:white; font-weight:bold;}
        """)
        self.step_buttons = []
        for index, label in enumerate(("模型与实体", "材料与工况", "出模方向", "特征确认", "载荷与约束", "分析结果")):
            button = QPushButton('5  检查建议' if index == 5 else f"{index + 1}  {label}")
            if index == 4:
                button.hide()
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.clicked.connect(lambda checked, i=index: self.set_step(i))
            nav.addWidget(button, 1)
            self.step_buttons.append(button)
        from ima.ui.view_tools.icons import tool_icon
        for button, icon in ((self.analyze_button, 'check'), (self.review_button, 'search'), (self.draft_button, 'draft')):
            button.setIcon(tool_icon(icon))
            button.setCursor(Qt.PointingHandCursor)
        self.step_buttons[0].setChecked(True)
        outer.addWidget(self.step_bar)
        self.import_progress = ImportProgressPanel()
        self.import_progress.mount_status_summary(self.statusBar())
        outer.addWidget(self.import_progress)
        self.vertical_split = QSplitter(Qt.Vertical)
        self.main_split = QSplitter(Qt.Horizontal)
        self.object_tree = ObjectTree()
        self.object_tree.setMinimumWidth(180)
        self.object_tree_host = QWidget()
        objects_layout = QVBoxLayout(self.object_tree_host)
        objects_layout.setContentsMargins(0, 0, 0, 0)
        object_actions = QHBoxLayout()
        for label, command in [('只看当前', self.isolate), ('显示全部', self.show_all)]:
            button = QPushButton(label)
            button.clicked.connect(command)
            object_actions.addWidget(button)
        objects_layout.addLayout(object_actions)
        objects_layout.addWidget(self.object_tree)
        self.main_split.addWidget(self.object_tree_host)
        view_container = QWidget()
        view_layout = QVBoxLayout(view_container)
        view_layout.setContentsMargins(0, 0, 0, 0)
        view_layout.setSpacing(0)
        self.viewer_toolbar_host = QWidget()
        view_tools = QHBoxLayout(self.viewer_toolbar_host)
        view_tools.setContentsMargins(0, 0, 0, 0)
        view_tools.setSpacing(3)
        self.selection_combo = QComboBox()
        self.selection_combo.addItem("选零件", "body")
        self.selection_combo.addItem("选面 / 孔壁", "face")
        self.style_combo = QComboBox()
        self.style_combo.addItem("清晰灰色", "clear")
        self.style_combo.addItem("STEP 原色", "source")
        view_layout.addWidget(self.viewer_toolbar_host)
        self.viewer_context_host = QWidget()
        view_layout.addWidget(self.viewer_context_host)
        self.viewer_context_host.hide()
        from ima.ui.diagnosis import open_diagnosis
        self.diagnose_button = QPushButton('实体校验告警 · 定位')
        self.diagnose_button.setStyleSheet('color:#9b4300;background:#fff0d7;padding:2px 9px;border-radius:4px')
        self.diagnose_button.clicked.connect(lambda: open_diagnosis(self))
        self.statusBar().addPermanentWidget(self.diagnose_button)
        self.diagnose_button.hide()
        self.selection_label = QLabel()
        self.selection_label.setTextFormat(Qt.PlainText)
        self.selection_label.setObjectName("muted")
        self.selection_label.setMinimumWidth(0)
        self.selection_label.setSizePolicy(self.selection_label.sizePolicy().Policy.Ignored,
                                           self.selection_label.sizePolicy().Policy.Preferred)
        self.statusBar().addWidget(self.selection_label, 1)
        self.selection_label.hide()
        self.statusBar().messageChanged.connect(
            lambda message: self.selection_label.setVisible(self.document is not None and not message))
        self.viewport = CadViewport()
        self.viewport.section_edges.cache_root = self.importer.cache_root
        from ima.ui.feature_overlay import FeatureOverlay
        self.feature_overlay = FeatureOverlay(self.viewport)
        view_layout.addWidget(self.feature_overlay)
        from ima.ui.review_tools import ReviewTools
        self.review = ReviewTools(self)
        view_layout.addWidget(self.review)
        view_layout.addWidget(self.viewport, 1)
        pick_row = QHBoxLayout()
        self.pick_label = QLabel('')
        self.pick_label.setTextFormat(Qt.PlainText)
        self.pick_label.setObjectName("muted")
        self.pick_label.setWordWrap(True)
        self.pick_label.hide()
        pick_row.addWidget(self.pick_label, 1)
        self.finish_pick = QPushButton("完成选面")
        self.cancel_pick = QPushButton("取消选面")
        self.finish_pick.hide()
        self.cancel_pick.hide()
        pick_row.addWidget(self.finish_pick)
        pick_row.addWidget(self.cancel_pick)
        view_layout.addLayout(pick_row)
        self.main_split.addWidget(view_container)
        self.panels = QStackedWidget()
        self.model_panel = ModelPanel()
        self.material_panel = MaterialPanel()
        self.draft_panel = DraftPanel()
        self.feature_panel = FeaturePanel()
        self.load_panel = LoadPanel()
        self.results_panel = ResultsPanel()
        self.panel_widgets = [self.model_panel, self.material_panel, self.draft_panel,
                              self.feature_panel, self.load_panel, self.results_panel]
        for panel in self.panel_widgets:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(panel)
            self.panels.addWidget(area)
            panel.set_body(None)
        self.panels.setMinimumWidth(260)
        self.main_split.addWidget(self.panels)
        self.main_split.setSizes([260, 800, 420])
        self.main_split.setStretchFactor(1, 1)
        self.vertical_split.addWidget(self.main_split)
        issue_container = self.issue_container = QWidget()
        issue_layout = QVBoxLayout(issue_container)
        issue_layout.setContentsMargins(12, 8, 12, 0)
        self.issue_label = QLabel("问题与待确认 · 尚未分析")
        issue_layout.addWidget(self.issue_label)
        self.issue_table = QTableWidget(0, 5)
        self.issue_table.setHorizontalHeaderLabels(["状态", "对象 / 特征", "检查项", "测量值", "建议 / 缺少条件"])
        self.issue_table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.issue_table.horizontalHeader().setStretchLastSection(True)
        for i, width in enumerate([130, 180, 170, 260]):
            self.issue_table.setColumnWidth(i, width)
        self.issue_table.verticalHeader().hide()
        self.issue_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.issue_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.issue_table.setAlternatingRowColors(True)
        issue_layout.addWidget(self.issue_table)
        self.vertical_split.addWidget(issue_container)
        self.vertical_split.setSizes([660, 220])
        self.vertical_split.setStretchFactor(0, 1)
        outer.addWidget(self.vertical_split, 1)
        self.setCentralWidget(central)
        self.workspace = WorkspaceLayout(self)
        self.workspace._visible(self.cancel_button, False)
        escape = QAction(self)
        escape.setShortcut(QKeySequence("Esc"))
        escape.triggered.connect(self._escape_tools)
        self.addAction(escape)
        open_step = QAction(self)
        open_step.setShortcut(QKeySequence.Open)
        open_step.triggered.connect(self.import_button.click)
        self.addAction(open_step)

    def _refresh_preview(self):
        loaded = self.document is not None
        engineering = self.workspace.mode == 'engineering'
        self.diagnose_button.setVisible(loaded and any(
            b.kind == 'solid' and not b.valid for b in self.document.project.bodies))
        self.start_page.setVisible(not loaded)
        self.start_page.setEnabled(not self.importer.busy)
        self.project_toolbar.setVisible(loaded)
        self.viewer_toolbar_host.setVisible(loaded)
        self.selection_label.setVisible(loaded and not self.statusBar().currentMessage())
        self.workspace._visible(self.issues_button, engineering)
        self.object_tree.setColumnHidden(2, not engineering)
        self.object_tree.headerItem().setText(0, '对象 / 范围' if engineering else '零件名称')
        if loaded:
            self.objects_button.setText(f'零件列表 ({len(self.document.project.bodies)})')

    def dragEnterEvent(self, event):
        if not self.runner.busy and not self.importer.busy and dropped_model(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def dropEvent(self, event):
        path = dropped_model(event.mimeData())
        if path and not self.runner.busy and not self.importer.busy:
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self.load_path(path)

    def _tool_button(self, toolbar, label, command):
        button = QPushButton(label)
        button.clicked.connect(command)
        toolbar.addWidget(button)
        return button

    def _connect(self):
        self.object_tree.body_selected.connect(self.select_body)
        self.object_tree.feature_selected.connect(self.select_feature)
        self.object_tree.visibility_changed.connect(self._visible)
        self.object_tree.inclusion_changed.connect(self._included)
        self.viewport.selected.connect(self._picked)
        self.viewport.error.connect(self.show_error)
        self.importer.document_ready.connect(self.viewport.preparation.start)
        self.importer.progress.connect(self.import_progress.update_progress)
        self.import_progress.cancel_requested.connect(self.cancel_active_task)
        self.viewport.preparation.progress.connect(self.importer.report_display)
        self.viewport.preparation.prepared.connect(self._commit_import)
        self.viewport.preparation.failed.connect(self.importer.fail)
        self.style_combo.currentIndexChanged.connect(lambda: self.viewport.set_render_style(self.style_combo.currentData()))
        self.selection_combo.currentIndexChanged.connect(lambda: self.viewport.set_selection_mode(self.selection_combo.currentData()))
        self.issue_table.cellClicked.connect(self._issue_selected)
        for panel in self.panel_widgets:
            panel.changed.connect(self.settings_changed)
            panel.request_faces.connect(self.begin_pick)
            panel.error.connect(self.show_error)
        self.model_panel.measure_requested.connect(lambda: self.begin_pick("measurement"))
        self.draft_panel.choose.clicked.connect(self._choose_direction)
        self.draft_panel.inspect.clicked.connect(lambda: self.review.start('draft'))
        self.feature_panel.feature_selected.connect(self._feature_highlight)
        self.results_panel.locate_feature.connect(self._locate_structure)
        self.results_panel.loads.clicked.connect(lambda: self.set_step(4))
        self.results_panel.locate_minimum.connect(self.locate_minimum)
        self.finish_pick.clicked.connect(self.complete_pick)
        self.cancel_pick.clicked.connect(self.end_pick)

    def _choose_direction(self):
        self.review.start('draft')
        if self.review.mode == 'draft':
            self.review.begin_edge()

    def set_step(self, index):
        if hasattr(self, 'review') and self.review.mode:
            self.review.reset()
        self.workspace.show_engineering_step(index)
        self.panels.setCurrentIndex(index)
        # The optional load page belongs to the visible results step.
        self.step_buttons[5 if index == 4 else index].setChecked(True)
        if index == 4 and self.current_body:
            self.viewport.show_loads(self.current_body)

    @property
    def current_body(self):
        if self.document:
            return next((b for b in self.document.project.bodies if b.id == self.current_body_id), None)

    def set_document(self, document, prepared=False):
        self.visibility_keys.history.clear()
        bind_measurements(document)
        self.review.reset(False)
        self.feature_overlay.elapsed.clear()
        previous = self.current_body_id
        self.document = document
        self.end_pick()
        self.object_tree.set_document(document)
        if not prepared:
            self.viewport.set_document(document)
        self.view_tools.bind_document(document)
        ids = {b.id for b in document.project.bodies}
        self.select_body(previous if previous in ids else document.project.bodies[0].id)
        self.refresh_issues()
        self.title_label.setText("  ◇  注塑零件分析工具    " + document.project.source_name + "    ")
        self.title_label.setToolTip(safe_hint(document.project.source_name))
        self.setWindowTitle(f"注塑零件分析工具 {__version__} 预览版 · {document.project.source_name}")
        self._update_analyze_label()
        self.dirty = self.pending_action not in ("open", "import")
        if self.pending_action == "open":
            self.project_path = self.pending_path
        elif self.pending_action == "import":
            self.project_path = None
        self.pending_action = self.pending_path = None
        self._refresh_preview()
        self.statusBar().clearMessage()
        self.statusBar().setToolTip(safe_hint('\n'.join(document.project.diagnostics)))
        if document.project.diagnostics and not document.project.diagnostics[0].startswith("尺寸基准："):
            self.statusBar().showMessage(document.project.diagnostics[0], 8000)

    def select_body(self, body_id):
        self.review.reset(False)
        if self.pick_mode and self.pick_body_id != body_id:
            self.statusBar().showMessage("选面模式限定当前实体；请先完成或取消")
            return
        self.current_body_id = body_id
        body = self.current_body
        if not body:
            return
        geometry = self.document.geometries[body_id]
        self.object_tree.select_body(body_id)
        self.viewport.select_body(body_id)
        for panel in self.panel_widgets:
            if panel is self.draft_panel:
                panel.set_body(body, geometry, self.document.draft_candidates.get(body_id))
            else:
                panel.set_body(body, geometry)
        if self.panels.currentIndex() == 4:
            self.viewport.show_loads(body)
        self._body_summary(body)
        self.view_tools.current_body_changed()
        self.feature_overlay.bind(self.document)

    def _body_summary(self, body):
        dims = " × ".join(f"{d:.2f}" for d in body.dimensions)
        size = f"    外形约 {dims} mm" if dims else ""
        self.selection_label.setText(f"   {KIND[body.kind]}{size}    {body.name}")
        self.selection_label.setToolTip(safe_hint(f'{body.name}\n外形尺寸按装配坐标 X、Y、Z 方向计算'))

    def select_feature(self, body_id, feature_id):
        self.select_body(body_id)
        self.set_step(3)
        self.feature_panel.select_feature(feature_id)

    def _locate_structure(self, feature):
        body = self.current_body
        if not body or not body.visible:
            self.statusBar().showMessage('请在零件列表中显示当前零件后再定位')
            return
        self._feature_highlight(feature)
        v = self.viewport
        point = feature.dimensions.get('center')
        if feature.kind != 'rib' or not v.view or not point or not body.bbox:
            return
        from OCP.AIS import AIS_Shape
        from OCP.Graphic3d import Graphic3d_ZLayerId_Topmost
        from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
        from math import dist
        center = [(a+b)/2 for a,b in zip(body.bbox[:3],body.bbox[3:])]
        scale = max(dist(center, point), 1.)
        direction = v.view.Camera().Direction().Coord()
        v.standard_view(tuple(-d + .52*(c-p)/scale for d,c,p in zip(direction,center,point)))
        for index in feature.face_ids:
            outline = AIS_Shape(self.document.geometries[body.id].face(index))
            outline.SetColor(Quantity_Color(.01,.22,1.,Quantity_TOC_RGB))
            outline.SetWidth(3.)
            outline.SetZLayer(Graphic3d_ZLayerId_Topmost)
            v.context.Display(outline, 0, -1, False)
            v._register_overlay(outline, body.id)
        v.view.Redraw()
        self.statusBar().showMessage('蓝色轮廓标出所选筋位，遮挡部分也显示轮廓。')

    def _feature_highlight(self, feature):
        body = self.current_body
        if body and body.visible:
            self.feature_overlay.display("all", feature)

    def _visible(self, body_id, visible):
        snaps = self.review.snaps if self.review.mode == 'snaps' else None
        if not snaps or snaps.detail:
            self.review.reset()
            snaps = None
        body = next(b for b in self.document.project.bodies if b.id == body_id)
        if body.visible == visible:
            return
        body.visible = visible
        self.viewport.set_visible(body_id, visible)
        if snaps and snaps.pairs:
            if snaps.focus and visible:
                snaps.focus.ghost(self.viewport.actors[body_id], snaps.opacity.value())
            snaps.paint_pair(snaps.pairs[snaps.choice.currentIndex()])
            snaps.arrange()
        else:
            self.feature_overlay.bind(self.document)
        self.dirty = True

    def _included(self, body_id, included):
        body = next(b for b in self.document.project.bodies if b.id == body_id)
        body.included = included
        self.dirty = True
        self._update_analyze_label()
        self.refresh_issues()

    def settings_changed(self):
        body = self.current_body
        if body:
            self.service.invalidate(body)
            self.dirty = True
            self.object_tree.set_document(self.document)
            self.select_body(body.id)
            self.refresh_issues()
            self.statusBar().showMessage("已保存本实体设置，规则与工程结果需重算")

    def refresh_issues(self):
        self.issue_table.setRowCount(0)
        if not self.document:
            return
        for body in self.document.project.bodies:
            for finding in body.findings:
                row = self.issue_table.rowCount()
                self.issue_table.insertRow(row)
                for column, value in enumerate([STATUS.get(finding.status, finding.status), body.name + (" / " + finding.feature_id.rsplit("/", 1)[-1] if finding.feature_id else ""), finding.title, finding.measured, finding.suggestion]):
                    item = QTableWidgetItem(value)
                    item.setToolTip(safe_hint(value))
                    item.setData(Qt.UserRole, finding)
                    self.issue_table.setItem(row, column, item)
        stale = sum(b.stale for b in self.document.project.bodies)
        excluded = sum(not b.included for b in self.document.project.bodies)
        self.issue_label.setText(f"问题与待确认 · {self.issue_table.rowCount()} 条记录 · {stale} 个需重算 · {excluded} 个排除分析")
        self.workspace.set_issue_count(self.issue_table.rowCount())

    def _issue_selected(self, row, column):
        finding = self.issue_table.item(row, 0).data(Qt.UserRole)
        self.select_body(finding.body_id)
        self.set_step(5)
        self.results_panel.show_finding(finding)
        if self.current_body.visible:
            self.viewport.highlight_faces(finding.body_id, finding.face_ids)

    def _update_analyze_label(self):
        count = sum(b.included for b in self.document.project.bodies) if self.document else 0
        self.analyze_button.setText('结构检查' if count == 1 else f'结构检查（{count} 件）')
        self.analyze_button.setToolTip('检查壁厚、加强筋和柱位，给出修改建议。无需填写载荷。')

    def begin_pick(self, mode):
        if not self.current_body or self.runner.busy or self.importer.busy:
            return
        self.review.reset()
        if mode == 'measurement':
            self.view_tools.start_measurement('distance', 'face')
            return
        if self._prepare_engineering(lambda: self.begin_pick(mode)):
            return
        self.view_tools.before_engineering_pick()
        if not self.current_body.visible:
            self.show_error("当前对象已隐藏，请先勾选显示再选面")
            return
        self.pick_mode = mode
        self.pick_body_id = self.current_body_id
        self.picked_faces = []
        self.viewport.set_selection_mode("face")
        self.finish_pick.show()
        self.cancel_pick.show()
        title = {'load': '受力面', 'support': '固定面'}.get(mode, '选择面')
        self.pick_label.setText(f"{self.current_body.name} · {title}　单击添加或移除，完成后保存，Esc 取消")
        self.pick_label.show()

    def _picked(self, body_id, face_id):
        if self.review.mode == 'snaps':
            return
        if self.review.mode == 'draft' and not face_id:
            return
        if self.review.mode and body_id == self.current_body_id and face_id:
            self.review.pick(face_id)
            return
        if self.pick_mode:
            if body_id != self.pick_body_id or face_id < 1:
                self.statusBar().showMessage("请选择当前实体的有效面；不会串用其他实例")
                return
            if face_id in self.picked_faces:
                self.picked_faces.remove(face_id)
            else:
                self.picked_faces.append(face_id)
            self.viewport.highlight_faces(body_id, self.picked_faces)
            self.pick_label.setText(f"已选 F{', F'.join(map(str, self.picked_faces))} · 完成 / Esc 取消")
            if self.pick_mode == "measurement" and len(self.picked_faces) == 2:
                self.complete_pick()
            return
        if body_id != self.current_body_id:
            self.select_body(body_id)
        if face_id:
            info = face_info(self.document.geometries[body_id], face_id)
            self.model_panel.show_face(info)
            self.selection_label.setText(f"   面 {face_id}    面积 {info['area_mm2']:.3f} mm²    {self.current_body.name}")
        elif self.current_body:
            self._body_summary(self.current_body)

    def complete_pick(self):
        if not self.pick_mode or not self.picked_faces:
            return
        if self.pick_mode == "measurement":
            if len(self.picked_faces) != 2:
                self.show_error("最短距离需要两张面")
                return
            measurement = face_distance(self.document.geometries[self.pick_body_id], *self.picked_faces)
            self.viewport.show_path(measurement["start"], measurement["end"], body_id=self.pick_body_id)
            self.statusBar().showMessage(f"两面最短距离：{measurement['distance_mm']:.4f} mm；不自动等于壁厚")
        else:
            self.load_panel.picked(self.pick_mode, self.picked_faces)
        self.end_pick()

    def end_pick(self):
        self.pick_mode = None
        self.pick_body_id = None
        self.picked_faces = []
        if hasattr(self, "finish_pick"):
            self.finish_pick.hide()
            self.cancel_pick.hide()
            self.pick_label.setText('')
            self.pick_label.hide()
            self.viewport.set_selection_mode(self.selection_combo.currentData())

    def _escape_tools(self):
        if self.review.mode == 'snaps' and self.review.snaps.escape():
            return
        self.review.reset()
        self.view_tools.escape()

    def locate_minimum(self):
        body = self.current_body
        if body and body.thickness.get("samples") and body.visible:
            self.view_tools.before_engineering_pick()
            sample = min(body.thickness["samples"], key=lambda s: s["thickness_mm"])
            self.viewport.highlight_faces(body.id, [sample["face_id"]])
            self.viewport.show_path(sample["start"], sample["end"], body_id=body.id)
            self.statusBar().showMessage(f"最薄有效法向样本：{sample['thickness_mm']:.4f} mm，F{sample['face_id']}；采样极值不是全局精确极值")

    def isolate(self):
        if self.document and self.current_body:
            for body in self.document.project.bodies:
                self._visible(body.id, body.id == self.current_body_id)
            self.object_tree.set_document(self.document)

    def show_all(self):
        if self.document:
            for body in self.document.project.bodies:
                self._visible(body.id, True)
            self.object_tree.set_document(self.document)

    def import_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入 STEP", "", "STEP 模型 (*.step *.stp)")
        if path:
            self.load_path(path)

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开项目", "", "分析项目 (*.ima-project)")
        if path:
            self.load_path(path)

    def load_path(self, path):
        if self.runner.busy or self.importer.busy:
            return
        if self.document and self.dirty and not self.automated:
            choice = QMessageBox.question(self, "未保存的项目", "当前修改尚未保存，确认替换当前项目？\n选择“否”可返回保存。", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if choice != QMessageBox.Yes:
                return
        is_project = str(path).lower().endswith(".ima-project")
        self.pending_action = "open" if is_project else "import"
        self.pending_path = str(path)
        if self.pick_mode:
            self.end_pick()
        self.import_view_fit.cancel()
        self.import_progress.start(path)
        from ima.cad.session_import_cache import cache_hint
        self.importer.start(path, reuse_cache=cache_hint(self.document), preview=not is_project)
        self.viewport.section_edges.warm()

    def _prepare_engineering(self, action):
        if not self.document.preview_only:
            return False
        if self.importer.busy or self.runner.busy:
            return True
        self.pending_action = "prepare"
        self._after_prepare = action
        self.import_view_fit.cancel()
        path = self.document.project.source_path
        self.import_progress.start(path, preparing=True)
        self.importer.start(path)
        return True

    def _commit_import(self, document):
        if not self.importer.busy:
            self.viewport.preparation.cancel()
            return
        old = (self.document, self.current_body_id, self.project_path, self.dirty, self.view_tools.snapshot())
        preparing = self.pending_action == "prepare"
        try:
            if preparing:
                self.service.carry_preview_settings(self.document, document)
            self.viewport.commit_prepared(document)
            start = time.perf_counter()
            # Coalesce overlay, selection and metadata refresh into one draw.
            previous_batch = self.viewport.batching
            self.viewport.batching = True
            try:
                self.set_document(document, prepared=True)
            finally:
                self.viewport.batching = previous_batch
            self.viewport.redraw()
            document.timings["ui_metadata_s"] = time.perf_counter() - start
            document.timings["ui_import_total_s"] = time.perf_counter() - self.importer.started
            if preparing:
                self.dirty = old[3]
            else:
                self.import_metrics = dict(document.timings)
            self.viewport.finalize_prepared()
            # Model Redraw has returned; metadata and controls become usable
            # before the only 100% event is emitted by complete().
            self.import_view_fit.arm(document)
            self.importer.complete()
        except Exception as error:
            self.viewport.rollback_prepared()
            if old[0]:
                self.set_document(old[0], prepared=True)
                self.select_body(old[1])
                self.view_tools.restore(old[4])
            else:
                self.document = None
                self.current_body_id = None
                self.object_tree.set_document(None)
                for panel in self.panel_widgets:
                    panel.set_body(None)
                self.refresh_issues()
            self.project_path, self.dirty = old[2], old[3]
            self.importer.fail(f"模型显示未完成，保留原项目：{error}")
            return
        if preparing:
            action, self._after_prepare = self._after_prepare, None
            action()
        else:
            self.import_finished.emit(document)

    def _import_failed(self, message):
        self.viewport.preparation.cancel()
        self.import_progress.fail(message)
        self.show_error(message)

    def cancel_active_task(self):
        if self.importer.busy:
            self.viewport.preparation.cancel()
            self.importer.cancel()
        else:
            self.runner.cancel()

    def save_dialog(self):
        if not self.document:
            self.show_error("请先导入 STEP")
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存项目（内含原 STEP）", self.project_path or self.document.project.source_name + ".ima-project", "分析项目 (*.ima-project)")
        if path:
            from ima.storage.project import project_target
            target = project_target(path)
            if target != Path(path) and target.exists():
                if QMessageBox.question(self, "确认覆盖", f"文件 {target.name} 已存在，确认覆盖？",
                                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return
            self._save_to(path)

    def _save_to(self, path):
        if self._prepare_engineering(lambda: self._save_to(path)):
            return
        try:
            from ima.storage.project import save_project
            result = save_project(self.document.project, path)
            self.project_path = str(result)
            self.dirty = False
            self.statusBar().showMessage("项目已原子保存：" + str(result))
        except Exception as error:
            self.show_error(str(error))

    def report_dialog(self):
        if not self.document:
            self.show_error("请先导入 STEP")
            return
        if self._prepare_engineering(self.report_dialog):
            return
        path, kind = QFileDialog.getSaveFileName(self, "导出可追溯报告", "分析报告.html", "HTML 报告 (*.html);;JSON 结果 (*.json)")
        if path:
            try:
                from ima.reports.html_report import export_html, export_json
                result = export_json(self.document.project, path) if "JSON" in kind else export_html(self.document.project, path)
                self.statusBar().showMessage("报告已导出：" + str(result))
            except Exception as error:
                self.show_error(str(error))

    def _task_progress(self, text):
        if not self.import_progress.update_structure(text):
            self.statusBar().showMessage(text)

    def analyze(self):
        self.review.reset()
        if self.document and not self.runner.busy and not self.importer.busy:
            ids = [b.id for b in self.document.project.bodies if b.included]
            if not ids:
                self.show_error("尚无纳入分析的对象")
                return
            self.import_progress.start_structure()
            self.import_progress.repaint()
            self.end_pick()
            self.view_tools.before_engineering_pick()
            self._analysis_start = time.perf_counter()
            start_analysis(self, ids)
            self.workspace.set_issues_visible(False)

    def _analysis_ready(self, document):
        from ima.features.draft_check import DraftReport
        if isinstance(document, tuple) and document[0] == 'snap_section':
            self.review.snaps.show_section(*document[1:])
            self.statusBar().clearMessage()
            return
        if isinstance(document, tuple) and document[0] == 'snaps':
            self.review.open_mode('snaps')
            self.review.snaps.populate(document[1])
            self.statusBar().clearMessage()
            return
        if isinstance(document, DraftReport):
            self.review.show_result(document)
            self.statusBar().clearMessage()
            return
        if isinstance(document, tuple) and document[0] == 'screen':
            if self.current_body_id == document[1] and self.current_body.visible:
                self.review.screen = document[2]
                self.review.open_mode('review')
            return
        if isinstance(document, tuple) and document[0] == 'review':
            self.current_body_id = document[1]
            self.set_document(document[2])
            self.review.open_mode('review', -1)
            return
        self.viewport.batching = 'parallel_s' in document.timings
        try:
            self.set_document(document)
            self.set_step(5)
            self.workspace.set_issues_visible(False)
        finally:
            self.viewport.batching = False
            self.viewport.redraw()
        if any(b.stale and b.included for b in document.project.bodies):
            self.import_progress.fail('部分零件未完成，请打开检查明细。')
        else:
            self.import_progress.finish('已生成检查建议')
        elapsed = time.perf_counter() - self._analysis_start
        document.timings['analysis_total_s'] = elapsed
        self.feature_overlay.elapsed.setText(f"分析用时 {elapsed:.1f} 秒")
        if not self.feature_overlay.features:
            self.statusBar().showMessage(f"分析完成 · {elapsed:.1f} 秒 · 未找到可显示的候选", 6000)

    def _busy(self, busy):
        busy = self.runner.busy or self.importer.busy
        for widget in (self.review_button, self.snap_button, self.draft_button, self.review):
            widget.setEnabled(not busy)
        if self.document is None:
            # No editable panels or active viewer tools on the start page.
            self.import_button.setEnabled(not busy)
            self._refresh_preview()
            self.task_busy_changed.emit(busy)
            return
        for widget in (self.import_button, self.open_button, self.save_button, self.report_button, self.analyze_button, self.panels, self.object_tree, self.style_combo, self.selection_combo):
            widget.setEnabled(not busy)
        self.workspace._visible(self.cancel_button, busy and self.import_progress.property("state") != "running")
        self.view_tools.set_busy(busy)
        if not busy and self.review.mode:
            self.selection_combo.setEnabled(False)
            self.viewport.set_selection_mode("face")
        self._refresh_preview()
        if not busy:
            self._update_analyze_label()
        self.task_busy_changed.emit(busy)

    def _task_cancelled(self):
        if self.import_progress.structure:
            self.import_progress.cancel('已保留上次完整检查结果')
        self._after_prepare = None
        if self.pending_action:
            self.viewport.preparation.cancel()
            self.import_progress.cancel("导入已取消，保留原项目与保存位置")
        self.pending_action = self.pending_path = None
        self.statusBar().showMessage("任务已取消，保留上次完整结果及原项目保存位置", 5000)

    def show_error(self, text):
        if self.import_progress.structure and self.runner.busy:
            self.import_progress.fail(text)
        self._after_prepare = None
        self.pending_action = self.pending_path = None
        self.statusBar().showMessage(text)
        if not self.automated:
            box = QMessageBox(QMessageBox.Warning, "操作未完成", "", QMessageBox.Ok, self)
            box.setTextFormat(Qt.PlainText)
            box.setText(text)
            box.exec()

    def closeEvent(self, event):
        if self.runner.busy or self.importer.busy:
            self.cancel_active_task()
            self.statusBar().showMessage("正在取消任务，请任务结束后关闭")
            event.ignore()
            return
        # Saving is explicit; ask only when there are actual unsaved inputs.
        if self.dirty and self.isVisible() and not self.automated:
            response = QMessageBox.question(self, "未保存的项目", "项目有未保存的修改，是否退出？", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if response != QMessageBox.Yes:
                event.ignore()
                return
        self.shutdown()
        event.accept()

    def shutdown(self):
        if getattr(self, '_shutdown_started', False):
            return
        self._shutdown_started = True
        self.runner.shutdown()
        self.review.reset()
        self.view_tools.shutdown()
        self.importer.shutdown()
        self.viewport.shutdown()
