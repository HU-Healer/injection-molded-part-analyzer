"""Non-selectable highlights respecting the scene depth buffer."""
from PySide6.QtWidgets import QWidget, QHBoxLayout, QPushButton, QLabel
from OCP.BRep import BRep_Builder
from OCP.TopoDS import TopoDS_Compound
from OCP.Graphic3d import Graphic3d_ZLayerId_Top
from OCP.Aspect import Aspect_POM_Fill
from OCP.AIS import AIS_Shape
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.Prs3d import Prs3d_LineAspect
from OCP.Aspect import Aspect_TOL_SOLID


COLORS = {"rib": (.015, .47, .94), "boss": (1., .25, .018), "snap": (.1, .72, .28)}
NAMES = {"rib": "筋位", "boss": "BOSS 柱", "snap": "卡扣标注"}
NAMES.update(lip="正止口", groove="反止口", other="其他")
COLORS.update(lip=(.56,.15,.89), groove=(.01,.72,.7), other=(.95,.62,.04))


class FeatureOverlay(QWidget):
    def __init__(self, viewport):
        super().__init__()
        self.viewport = viewport
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 4, 6, 4)
        row.setSpacing(6)
        row.addWidget(QLabel("结构高亮"))
        self.buttons = {}
        for key, title in {"all": "全部", **NAMES, "off": "隐藏"}.items():
            button = self.buttons[key] = QPushButton(title)
            button.clicked.connect(lambda checked=False, k=key: self.display(k))
            button.setCheckable(True)
            row.addWidget(button)
        self.buttons["rib"].setStyleSheet("QPushButton{color:#005aaf;background:#e3f4ff} QPushButton:checked{background:#007ace;color:white}")
        self.buttons["boss"].setStyleSheet("QPushButton{color:#a64305;background:#fff0df} QPushButton:checked{background:#d95006;color:white}")
        row.addStretch()
        self.elapsed = QLabel()
        row.addWidget(self.elapsed)
        self.hide()

    def bind(self, document):
        self.features = [f for b in document.project.bodies if b.visible for f in b.features
                         if f.state != "rejected" and f.kind in COLORS and f.face_ids]
        for kind, title in NAMES.items():
            count = sum(f.kind == kind for f in self.features)
            self.buttons[kind].setVisible(count > 0)
            self.buttons[kind].setText(f"● {title}  {count}")
        self.setVisible(bool(self.features))
        if self.features:
            self.display("all")

    def display(self, key, selected=None, *, features=None):
        view = self.viewport
        for name, button in self.buttons.items():
            button.setChecked(key == name and selected is None)
        view.clear_overlays()
        if not view.context or key == "off":
            return
        groups = {}
        patches = {}
        for f in (features if features is not None else [selected] if selected else self.features):
            if f.kind in COLORS and key in ("all", f.kind):
                ids = groups.setdefault((f.body_id, f.kind), set())
                ids.update(f.face_ids)
                if f.kind == 'boss':
                    ids.update(boss_caps(view.document.geometries[f.body_id], f))
        from ima.features.webs import crest_patches
        for (body_id, kind), ids in groups.items():
            if kind == 'rib':
                try:
                    patches[body_id,kind] = list(crest_patches(view.document.geometries[body_id], ids))
                except Exception:
                    # Keep original side highlights if a trimmed top cannot be split.
                    continue
        self.paint(groups, COLORS, patches)

    def paint(self, groups, palette, patches=None):
        view = self.viewport
        if not view.context:
            return
        builder = BRep_Builder()
        for (body_id, kind), ids in groups.items():
            shape = TopoDS_Compound()
            builder.MakeCompound(shape)
            geometry = view.document.geometries[body_id]
            for face_id in sorted(ids):
                builder.Add(shape, geometry.face(face_id))
            self._draw(shape, body_id, kind, palette, True)
            extra = (patches or {}).get((body_id, kind), ())
            if extra:
                cover = TopoDS_Compound()
                builder.MakeCompound(cover)
                for patch in extra:
                    builder.Add(cover, patch)
                self._draw(cover, body_id, kind, palette, False)
        if not getattr(view, "batching", False):
            view.view.Redraw()

    def _draw(self, shape, body_id, kind, palette, edges):
        view = self.viewport
        actor = AIS_Shape(shape)
        if kind in ('rib', 'boss'):
            from OCP.Graphic3d import Graphic3d_MaterialAspect, Graphic3d_NameOfMaterial_Plastified
            matte = Graphic3d_MaterialAspect(Graphic3d_NameOfMaterial_Plastified)
            matte.SetSpecularColor(Quantity_Color(.01, .01, .01, Quantity_TOC_RGB))
            actor.SetMaterial(matte)
        actor.SetColor(Quantity_Color(*palette[kind], Quantity_TOC_RGB))
        if kind in ('hook', 'seat'):
            from OCP.Graphic3d import Graphic3d_TypeOfBackfacingModel_DoubleSided
            actor.Attributes().ShadingAspect().Aspect().SetFaceCulling(
                Graphic3d_TypeOfBackfacingModel_DoubleSided)
        actor.Attributes().SetFaceBoundaryDraw(edges)
        actor.Attributes().SetFaceBoundaryAspect(Prs3d_LineAspect(
            Quantity_Color(*(v * .38 for v in palette[kind]), Quantity_TOC_RGB), Aspect_TOL_SOLID, 1.))
        actor.SetZLayer(Graphic3d_ZLayerId_Top)
        # Slope bias can push grazing cylinder triangles through the housing.
        actor.SetPolygonOffsets(int(Aspect_POM_Fill), 0., -4.)
        view.context.Display(actor, 1, -1, False)
        view.context.Deactivate(actor)
        view._register_overlay(actor, body_id)


def boss_caps(geometry, feature):
    """Display only annular ends touching both cylinder walls, never a base plate."""
    from math import pi
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Cylinder
    from OCP.TopAbs import TopAbs_EDGE
    from ima.cad.topology import EdgeKey, explore, area
    outer = feature.dimensions.get('outer_diameter_mm')
    inner = feature.dimensions.get('inner_diameter_mm')
    if not outer or not inner or outer <= inner:
        return
    edges = [set(), set()]
    for index in feature.face_ids:
        face = geometry.face(index)
        surface = BRepAdaptor_Surface(face)
        if surface.GetType() == GeomAbs_Cylinder:
            large = surface.Cylinder().Radius() > (outer+inner)/4
            edges[large].update(EdgeKey(e) for e in explore(face, TopAbs_EDGE))
    cache = geometry._values_for(geometry.shape)
    if 'planar_edges' not in cache:
        adjacent = {}
        for i, face in enumerate(geometry.faces, 1):
            if BRepAdaptor_Surface(face).GetType() == GeomAbs_Plane:
                for edge in explore(face, TopAbs_EDGE):
                    adjacent.setdefault(EdgeKey(edge), set()).add(i)
        cache['planar_edges'] = adjacent
    adjacent = cache['planar_edges']
    inner_faces, outer_faces = ({i for e in group for i in adjacent.get(e, ())} for group in edges)
    for i in sorted(inner_faces & outer_faces):
        if area(geometry.face(i)) <= pi*(outer**2-inner**2)*.26:
            yield i
