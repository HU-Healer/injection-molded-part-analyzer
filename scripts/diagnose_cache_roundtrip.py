"""Local exact-cache diagnostics. Outputs can contain geometry: keep in artifacts.

Synthetic fixtures are the default. An explicit --step is read locally only;
never add the resulting reports or B-rep streams to version control.
"""
import argparse
import difflib
import io
import json
import math
from pathlib import Path

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.BinTools import BinTools
from OCP.TopoDS import TopoDS_Shape
from OCP.TopTools import TopTools_FormatVersion_VERSION_3
from ima.cad.topology import faces, bounds, area


def stream(face):
    target = io.BytesIO()
    BRepTools.Write_s(face, target, False, False, TopTools_FormatVersion_VERSION_3)
    return target.getvalue()


def face_data(face):
    transform = face.Location().Transformation()
    return {"orientation": str(face.Orientation()), "surface_type": str(BRepAdaptor_Surface(face).GetType()),
            "tolerance": BRep_Tool.Tolerance_s(face), "bounds": bounds(face), "area": area(face),
            "location": [[transform.Value(i, j) for j in range(1, 5)] for i in range(1, 4)]}


def probe(shape, folder, max_details=3):
    folder.mkdir(parents=True, exist_ok=True)
    BRepMesh_IncrementalMesh(shape, .08, False, .25, True)
    before = faces(shape)
    path = folder / "transport.bin"
    assert BinTools.Write_s(shape, str(path))
    restored = TopoDS_Shape()
    assert BinTools.Read_s(restored, str(path))
    after = faces(restored)
    result = {"before_faces": len(before), "after_faces": len(after), "different_face_ids": [], "differences": []}
    for index, (first, second) in enumerate(zip(before, after), 1):
        left, right = stream(first), stream(second)
        if left == right:
            continue
        result["different_face_ids"].append(index)
        if len(result["differences"]) >= max_details:
            continue
        (folder / f"face-{index:05}-before.brep").write_bytes(left)
        (folder / f"face-{index:05}-after.brep").write_bytes(right)
        diff = list(difflib.unified_diff(left.decode().splitlines(), right.decode().splitlines(), n=2))
        result["differences"].append({"face_id": index, "before": face_data(first), "after": face_data(second), "diff": diff[:120], "diff_lines": len(diff)})
    return result


def synthetic_shapes():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere, BRepPrimAPI_MakeTorus, BRepPrimAPI_MakeCone
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_NurbsConvert, BRepBuilderAPI_Transform
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.GeomAPI import GeomAPI_PointsToBSplineSurface
    from OCP.TColgp import TColgp_Array2OfPnt
    from OCP.gp import gp_Pnt, gp_Ax2, gp_Ax3, gp_Dir, gp_Trsf, gp_Ax1
    from OCP.Geom import Geom_Plane
    from OCP.TopLoc import TopLoc_Location
    yield "sphere-seam", BRepPrimAPI_MakeSphere(13).Shape()
    yield "torus-seams", BRepPrimAPI_MakeTorus(24, 5).Shape()
    yield "cone-degenerate", BRepPrimAPI_MakeCone(10, 0, 22).Shape()
    box = BRepPrimAPI_MakeBox(32, 22, 8).Shape()
    cylinder = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(16, 11, -1), gp_Dir(.1, .05, 1)), 5, 14).Shape()
    yield "shared-edges-hole", BRepAlgoAPI_Cut(box, cylinder).Shape()
    yield "nurbs-solid", BRepBuilderAPI_NurbsConvert(box, True).Shape()
    points = TColgp_Array2OfPnt(1, 9, 1, 7)
    for i in range(1, 10):
        for j in range(1, 8):
            points.SetValue(i, j, gp_Pnt(i * 4, j * 3, 3 * math.sin(i * .8) * math.cos(j * .7)))
    surface = GeomAPI_PointsToBSplineSurface(points).Surface()
    free = BRepBuilderAPI_MakeFace(surface, 1e-7).Face()
    yield "bspline-free", free
    u0, u1, v0, v1 = surface.Bounds()
    yield "bspline-trim", BRepBuilderAPI_MakeFace(surface, u0+(u1-u0)*.1, u1-(u1-u0)*.1, v0+(v1-v0)*.1, v1-(v1-v0)*.1, 1e-7).Face()
    trsf = gp_Trsf()
    trsf.SetRotation(gp_Ax1(gp_Pnt(3, 7, 11), gp_Dir(1, 2, 3)), .371)
    yield "located-surface", free.Moved(TopLoc_Location(trsf))
    yield "located-box", box.Moved(TopLoc_Location(trsf))
    yield "located-cylinder", BRepPrimAPI_MakeCylinder(5, 18).Shape().Moved(TopLoc_Location(trsf))
    second = gp_Trsf()
    second.SetRotation(gp_Ax1(gp_Pnt(7, 13, 19), gp_Dir(2, -1, 4)), -.812)
    yield "compound-location", box.Moved(TopLoc_Location(trsf).Multiplied(TopLoc_Location(second)))
    yield "powered-location", box.Moved(TopLoc_Location(trsf).Powered(-17))
    yield "transformed-nurbs", BRepBuilderAPI_Transform(BRepBuilderAPI_NurbsConvert(box, True).Shape(), trsf, True).Shape()
    yield "reversed-nurbs", BRepBuilderAPI_NurbsConvert(box, True).Shape().Reversed()
    plane = Geom_Plane(gp_Ax3(gp_Pnt(3.123456789, 7.234567891, 11.345678912), gp_Dir(.133760123456789, .377188123456789, .916123456789)))
    yield "analytic-axis-rounding", BRepBuilderAPI_MakeFace(plane, -12, 12, -8, 8, 1e-7).Face()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--step", type=Path)
    parser.add_argument("--output", type=Path, default=Path("artifacts/cache-roundtrip-diagnostics"))
    parser.add_argument("--max-details", type=int, default=3)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.step:
        from ima.cad.step_reader import read_step
        document = read_step(args.step)
        shapes = ((f"object-{index:04}", document.geometries[body.id].shape) for index, body in enumerate(document.project.bodies, 1))
    else:
        shapes = synthetic_shapes()
    results = {}
    for name, shape in shapes:
        results[name] = probe(shape, args.output / name, max(1, args.max_details))
        print(json.dumps({"case": name, "faces": results[name]["before_faces"], "different_count": len(results[name]["different_face_ids"]), "first_different_ids": results[name]["different_face_ids"][:10]}, ensure_ascii=True), flush=True)
    (args.output / "report.json").write_text(json.dumps(results, ensure_ascii=True, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
