"""Small GUI-thread AIS operations, staged without replacing the old scene."""
import time
from PySide6.QtCore import QObject, QTimer, Signal
from OCP.AIS import AIS_Shape, AIS_SelectionModesConcurrency_Multiple
from OCP.TopAbs import TopAbs_FACE
from ima.cad.import_progress import ImportProgress
from ima.ui.render_style import make_actor


class DisplayPreparation(QObject):
    progress = Signal(object)
    prepared = Signal(object)
    failed = Signal(str)

    def __init__(self, viewport):
        super().__init__(viewport)
        self.viewport = viewport
        self.active = False
        self.actors = {}
        self.generation = 0
        self.metrics = {}

    def start(self, document):
        self.cancel()
        if not self.viewport.context or not self.viewport.view:
            self.failed.emit("三维显示上下文尚未就绪")
            return
        self.active = True
        self.document = document
        self.bodies = document.project.bodies
        self.index = 0
        self.phase = "display"
        self.metrics = {"display_s": 0.0, "selection_s": 0.0, "max_display_call_s": 0.0, "max_selection_call_s": 0.0}
        self._schedule()

    def _schedule(self):
        generation = self.generation
        QTimer.singleShot(0, lambda: self._step(generation))

    def _step(self, generation):
        if not self.active or generation != self.generation:
            return
        try:
            context = self.viewport.context
            count = len(self.bodies)
            if self.index >= count:
                if self.phase == "display":
                    self.phase = "selection"
                    self.index = 0
                    self._schedule()
                else:
                    self.document.timings.update(self.metrics)
                    self.prepared.emit(self.document)
                return
            body = self.bodies[self.index]
            start = time.perf_counter()
            if self.phase == "display":
                actor = make_actor(self.document.geometries[body.id].shape, body.color, body.kind, self.viewport.render_style)
                self.actors[body.id] = actor
                # No redraw and immediately erased: old model remains visible.
                context.Display(actor, 1, -1, False)
                context.Erase(actor, False)
                # Warm the wire highlight presentation without selecting it.
                context.Display(actor, 0, -1, False)
                context.Erase(actor, False)
                context.SetDisplayMode(actor, 1, False)
                context.Load(actor, -1)
                elapsed = time.perf_counter() - start
                self.metrics["display_s"] += elapsed
                self.metrics["max_display_call_s"] = max(self.metrics["max_display_call_s"], elapsed)
                percent = 91 + int(6 * (self.index + 1) / count)
                message = "三维显示准备"
            else:
                mode = AIS_Shape.SelectionMode_s(TopAbs_FACE) if self.viewport.selection_mode == "face" else 0
                # Load is necessary: Activate alone after Display(...,-1) does
                # not register the actor with OCCT's selection manager.
                context.Activate(self.actors[body.id], mode, True)
                # Warmed sensitive entities must stay inactive while hidden;
                # otherwise they intercept picks intended for the old scene.
                context.SetSelectionModeActive(self.actors[body.id], -1, False, AIS_SelectionModesConcurrency_Multiple, True)
                elapsed = time.perf_counter() - start
                self.metrics["selection_s"] += elapsed
                self.metrics["max_selection_call_s"] = max(self.metrics["max_selection_call_s"], elapsed)
                percent = 97 + int(2 * (self.index + 1) / count)
                message = "准备模型拾取与交互"
            self.index += 1
            self.progress.emit(ImportProgress(self.phase, percent, message, self.index, count))
            self._schedule()
        except Exception as error:
            self.cancel()
            self.failed.emit(f"模型显示准备失败：{error}")

    def take(self):
        self.active = False
        self.generation += 1
        actors, self.actors = self.actors, {}
        return actors

    def cancel(self):
        self.active = False
        self.generation += 1
        actors, self.actors = self.actors, {}
        if self.viewport.context:
            for actor in actors.values():
                self.viewport.context.SetSelectionModeActive(actor, -1, False, AIS_SelectionModesConcurrency_Multiple, True)
            self.viewport.retire_actors(actors.values())
