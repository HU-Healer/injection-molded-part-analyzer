"""X/Y/Z projected-normal-area heuristic; no accessibility or undercut solver.

Each score is half the integral of absolute surface-normal projection, computed
from CAD face triangulation. For closed convex solids this approximates silhouette
area. Concavities or overlapping projections can overcount; a lower/higher score
does not prove a feasible mold opening direction. Suggestions require confirmation.
"""
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopLoc import TopLoc_Location

from ima.cad.topology import BodyGeometry
from ima.domain.models import Body


def recommend(body: Body, geometry: BodyGeometry, *, remesh=True) -> list[dict]:
    """Return area-ranked positive coordinate axes; do not assign Body settings."""
    if remesh:
        BRepMesh_IncrementalMesh(geometry.shape, 0.05, False, 0.1, False)
    projection = [0.0, 0.0, 0.0]
    for face in geometry.faces:
        location = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face, location)
        if mesh is None:
            continue
        transform = location.Transformation()
        for index in range(1, mesh.NbTriangles() + 1):
            a, b, c = [mesh.Node(i).Transformed(transform).Coord() for i in mesh.Triangle(index).Get()]
            u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
            cross = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
            for component in range(3):
                projection[component] += abs(cross[component]) / 4
    result = []
    for index in range(3):
        axis = [int(i == index) for i in range(3)]
        result.append({"axis": axis, "projected_area_mm2": projection[index],
                       "reason": "仅按面法向面积投影启发式排序；曲面采用三角网格近似，凹形投影可能重复。未求解模具可达性、倒扣或侧抽芯，需用户确认。"})
    return sorted(result, key=lambda c: -c["projected_area_mm2"])
