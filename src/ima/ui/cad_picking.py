"""Bridge AIS display owners back to exact original-space CAD references."""
import math

from OCP.TopLoc import TopLoc_Location
from OCP.gp import gp_Trsf, gp_Vec

from ima.cad.selection import subshapes, pick_from_ray


def original_pick(viewport, body_id, selected_shape, x, y):
    kind = viewport.selection_mode
    geometry = viewport.document.geometries[body_id]
    offset = viewport.scene.offset(body_id)
    index = 0
    if kind != 'body':
        candidates = [selected_shape]
        if any(offset):
            inverse = gp_Trsf()
            inverse.SetTranslation(gp_Vec(*(-item for item in offset)))
            candidates.append(selected_shape.Moved(TopLoc_Location(inverse)))
        for current, shape in enumerate(subshapes(geometry, kind), 1):
            if any(candidate.IsSame(shape) for candidate in candidates):
                index = current
                break
        if not index:
            raise ValueError('显示选择无法匹配原始CAD引用，请重新选择')
    ray = viewport.view.ConvertWithProj(x, y)
    direction = tuple(ray[3:])
    length = math.hypot(*direction)
    if not length:
        raise ValueError('无法建立CAD拾取射线')
    direction = tuple(value / length for value in direction)
    camera = viewport.view.Camera()
    if sum(a * b for a, b in zip(direction, camera.Direction().Coord())) < 0:
        direction = tuple(-value for value in direction)
    eye = camera.Eye().Coord()
    along = sum((eye[i] - ray[i]) * direction[i] for i in range(3))
    origin = tuple(ray[i] + along * direction[i] - offset[i] for i in range(3))
    return pick_from_ray(viewport.document, body_id, kind, index, origin, direction,
                         accept_point=lambda point: viewport.scene.visible_point(tuple(point[i] + offset[i] for i in range(3))))
