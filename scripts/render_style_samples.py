"""Render synthetic CAD samples through the real Windows Qt/OCCT viewport.

Run: .venv/Scripts/python.exe scripts/render_style_samples.py
No customer model or reference screenshot is read. PNGs are native V3d dumps;
the JSON records measured pixels and genuine detection/selection outcomes.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from OCP.AIS import AIS_Shape, AIS_TextLabel
from OCP.Aspect import Aspect_TOTP_LEFT_UPPER
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.Geom import Geom_CylindricalSurface
from OCP.Graphic3d import Graphic3d_TransformPers, Graphic3d_TMF_2d, Graphic3d_Vec2i
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.TCollection import TCollection_ExtendedString
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt

from ima.ui.render_style import apply_actor_style, configure_view, make_actor
from ima.ui.viewport import CadViewport


def synthetic_shapes():
    """A filleted plate with two holes/ribs, and a separate open curved face."""
    plate = BRepPrimAPI_MakeBox(72, 44, 6).Shape()
    fillet = BRepFilletAPI_MakeFillet(plate)
    edges = TopExp_Explorer(plate, TopAbs_EDGE)
    while edges.More():
        fillet.Add(1.6, TopoDS.Edge_s(edges.Current()))
        edges.Next()
    plate = fillet.Shape()
    for x in (20, 52):
        hole = BRepPrimAPI_MakeCylinder(gp_Ax3(gp_Pnt(x, 20, -2), gp_Dir(0, 0, 1)).Ax2(), 6.5, 10).Shape()
        plate = BRepAlgoAPI_Cut(plate, hole).Shape()
    for x, length, height in ((7, 58, 13), (11, 22, 7)):
        rib = BRepPrimAPI_MakeBox(gp_Pnt(x, 33 if height == 13 else 5, 4), length, 3, height).Shape()
        plate = BRepAlgoAPI_Fuse(plate, rib).Shape()
    surface = BRepBuilderAPI_MakeFace(
        Geom_CylindricalSurface(gp_Ax3(gp_Pnt(97, 23, 0), gp_Dir(0, 0, 1)), 21),
        -1.35, 1.35, 0, 36, 1e-7,
    ).Shape()
    for shape in (plate, surface):
        BRepMesh_IncrementalMesh(shape, 0.12, False, 0.3, True)
    return plate, surface


def pixels(path):
    image = QImage(str(path)).convertToFormat(QImage.Format_RGBA8888)
    if image.isNull():
        raise RuntimeError(f"Cannot read native dump: {path}")
    data = bytes(image.constBits())
    return image.width(), image.height(), data


def measured_pixels(path, baseline=None):
    width, height, data = pixels(path)
    colors = Counter()
    grey = []
    edges = []
    retained, compared = 0, 0
    changed = 0
    for y in range(75, height - 55):
        for x in range(30, width - 50):
            i = (y * width + x) * 4
            rgb = tuple(data[i:i + 3])
            colors[rgb] += 1
            if max(rgb) - min(rgb) <= 3:
                if 90 <= rgb[0] <= 220:
                    grey.append(rgb[0])
                elif 35 <= rgb[0] < 90:
                    edges.append(rgb[0])
            if baseline is not None:
                before = baseline[i:i + 3]
                changed += max(abs(a - b) for a, b in zip(before, rgb)) > 3
                if max(before) - min(before) <= 3 and 90 <= before[0] <= 220:
                    compared += 1
                    retained += max(abs(a - b) for a, b in zip(before, rgb)) <= 3
    grey.sort()
    edges.sort()

    def linear(value):
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    contrast = (linear(grey[len(grey) // 2]) + 0.05) / (linear(edges[len(edges) // 2]) + 0.05) if grey and edges else None
    return {
        "size": [width, height],
        "dominant_rgb": [[list(rgb), count] for rgb, count in colors.most_common(6)],
        "neutral_surface_pixels": len(grey),
        "surface_rgb_p10_p50_p90": [grey[int((len(grey) - 1) * q)] for q in (0.1, 0.5, 0.9)] if grey else [],
        "dark_edge_pixels": len(edges),
        "surface_edge_luminance_ratio": contrast,
        "changed_pixels_from_clear": changed if baseline else None,
        "unchanged_grey_surface_fraction": retained / compared if compared else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/render-style"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    viewport = CadViewport()
    viewport.resize(1100, 760)
    viewport.setWindowTitle("合成测试模型 · 注塑零件分析工具原生渲染验证")
    result = {"sample": "合成测试模型", "customer_geometry": False, "native_dump": True, "states": {}}
    state = {"index": 0, "baseline": None, "failed": False}
    actors = []

    def fail(error):
        result["error"] = str(error)
        state["failed"] = True
        traceback.print_exc()
        finish()

    def finish():
        output = args.output / "measurements.json"
        output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        summary = {"report": str(output.resolve()), "states": {
            name: {key: values[key] for key in (
                "surface_rgb_p10_p50_p90", "surface_edge_luminance_ratio",
                "unchanged_grey_surface_fraction", "changed_pixels_from_clear",
                "has_detected", "selected_count",
            )} for name, values in result["states"].items()
        }}
        if "error" in result:
            summary["error"] = result["error"]
        print(json.dumps(summary, ensure_ascii=True), flush=True)
        viewport.close()
        app.exit(1 if state["failed"] else 0)

    def detect(actor, mode, point=None):
        context = viewport.context
        context.ClearDetected(False)
        context.ClearSelected(False)
        context.Deactivate()
        # Display(..., -1, ...) does not register the actor with OCCT's
        # selection manager. Activate alone can silently leave it inactive.
        context.Load(actor, -1)
        context.Activate(actor, mode, False)
        detected = 0
        # Scan only the native viewer, stopping on a true selectable owner.
        candidates = [viewport.view.Convert(*point)] if point else []
        candidates.extend((x, y) for y in range(130, viewport.height() - 100, 24)
                          for x in range(60, viewport.width() - 80, 24))
        for x, y in candidates:
            context.MoveTo(x, y, viewport.view, False)
            if context.HasDetected():
                detected += 1
                if context.DetectedInteractive() == actor:
                    return [x, y]
        details = {
            "displayed": context.IsDisplayed(actor), "has_selection": actor.HasSelection(mode),
            "active": context.MainSelector().IsActive(actor, mode),
            "selection_state": str(actor.Selection(mode).GetSelectionState()),
            "detected": detected, "window": viewport.native_window.Size(),
        }
        raise RuntimeError(f"Synthetic actor could not be detected: {details}")

    def capture():
        try:
            name, action = steps[state["index"]]
            action()
            viewport.view.Redraw()
            path = args.output / f"synthetic-{name}.png"
            if not viewport.view.Dump(str(path.resolve())):
                raise RuntimeError(f"Native V3d dump failed: {path}")
            measurements = measured_pixels(path, state["baseline"])
            if name == "clear":
                state["baseline"] = pixels(path)[2]
            measurements["path"] = str(path.resolve())
            measurements["has_detected"] = viewport.context.HasDetected()
            measurements["selected_count"] = viewport.context.NbSelected()
            result["states"][name] = measurements
            state["index"] += 1
            if state["index"] == len(steps):
                median = result["states"]["clear"]["surface_rgb_p10_p50_p90"][1]
                assert 160 <= median <= 205, f"Expected medium-grey rendered surface, got RGB {median}"
                assert result["states"]["clear"]["surface_edge_luminance_ratio"] >= 3.0
                for key in ("body-selected", "body-hover", "face-selected", "face-hover"):
                    assert result["states"][key]["unchanged_grey_surface_fraction"] >= 0.95, f"{key} replaced the grey surface"
                    assert result["states"][key]["changed_pixels_from_clear"] > 100, f"{key} was not visibly highlighted"
                finish()
            else:
                QTimer.singleShot(120, capture)
        except Exception as error:
            fail(error)

    def select_body():
        viewport.context.ClearDetected(False)
        viewport.context.SetSelected(actors[0], False)

    def hover_body():
        result["body_hover_pixel"] = detect(actors[0], 0)

    def select_face():
        result["face_selected_pixel"] = detect(actors[0], AIS_Shape.SelectionMode_s(TopAbs_FACE), (36.0, 22.0, 6.0))
        viewport.context.SelectDetected()
        viewport.context.ClearDetected(False)

    def hover_face():
        result["face_hover_pixel"] = detect(actors[1], AIS_Shape.SelectionMode_s(TopAbs_FACE))

    def source():
        viewport.context.ClearDetected(False)
        viewport.context.ClearSelected(False)
        for actor, color, kind in zip(actors, ([0.72, 0.27, 0.12], [0.22, 0.45, 0.74]), ("solid", "surface")):
            apply_actor_style(actor, color, kind, "source")
            viewport.context.Redisplay(actor, False)

    def surface_rear():
        for actor, color, kind in zip(actors, ([0.72, 0.27, 0.12], [0.22, 0.45, 0.74]), ("solid", "surface")):
            apply_actor_style(actor, color, kind, "clear")
            viewport.context.Redisplay(actor, False)
        viewport.view.SetProj(-1, 1, 1)
        viewport.fit()

    steps = (
        ("clear", lambda: None), ("body-selected", select_body),
        ("body-hover", hover_body), ("face-selected", select_face),
        ("face-hover", hover_face), ("source", source),
        ("surface-rear", surface_rear),
    )

    def initialize():
        try:
            context, view = viewport.context, viewport.view
            configure_view(context, view)
            for shape, color, kind in zip(synthetic_shapes(), ([0.72, 0.27, 0.12], [0.22, 0.45, 0.74]), ("solid", "surface")):
                actor = make_actor(shape, color, kind)
                context.Display(actor, 1, -1, False)
                context.Activate(actor, 0, False)
                actors.append(actor)
            label = AIS_TextLabel()
            label.SetText(TCollection_ExtendedString("合成测试模型 · 圆角 / 孔 / 筋 / 开放曲面", True))
            label.SetFont("Microsoft YaHei")
            label.SetHeight(18)
            label.SetColor(Quantity_Color(0.08, 0.08, 0.08, Quantity_TOC_RGB))
            label.SetTransformPersistence(Graphic3d_TransformPers(Graphic3d_TMF_2d, Aspect_TOTP_LEFT_UPPER, Graphic3d_Vec2i(26, 34)))
            context.Display(label, False)
            context.Deactivate(label)
            viewport.fit()
            result["source_colors"] = [[0.72, 0.27, 0.12], [0.22, 0.45, 0.74]]
            QTimer.singleShot(250, capture)
        except Exception as error:
            fail(error)

    viewport.initialized.connect(initialize)
    viewport.error.connect(fail)
    viewport.show()
    QTimer.singleShot(20000, lambda: fail(RuntimeError("Native render sample timed out")))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
