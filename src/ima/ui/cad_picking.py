"""Bridge AIS display owners back to exact original-space CAD references."""
import math
from OCP.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX, TopAbs_WIRE

from ima.cad.selection import subshapes, pick_from_ray, FaceMiss, GeometryPick


def original_pick(viewport, body_id, selected_shape, x, y):
    """Resolve an untransformed StdSelect_BRepOwner shape into the source CAD.

    AIS_InteractiveContext.SelectedShape applies the actor transformation.
    Numerically undoing that transform cannot restore TopLoc's identity chain;
    the owner supplies the original shape, including assembly locations.
    """
    kind = viewport.selection_mode
    if kind == 'auto':
        kind = {TopAbs_FACE: 'face', TopAbs_EDGE: 'edge', TopAbs_VERTEX: 'vertex',
                TopAbs_WIRE: 'wire'}.get(selected_shape.ShapeType(), 'body')
    geometry = viewport.document.geometries[body_id]
    offset = viewport.scene.offset(body_id)
    index = 0
    if kind != 'body':
        for current, shape in enumerate(subshapes(geometry, kind), 1):
            if selected_shape.IsSame(shape):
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
    try:
        return pick_from_ray(viewport.document, body_id, kind, index, origin, direction,
                             accept_point=lambda point: viewport.scene.visible_point(tuple(point[i] + offset[i] for i in range(3))))
    except FaceMiss:
        if (kind == 'face' and viewport.selection_mode == 'auto' and getattr(viewport, 'smart_distance', False)
                and viewport.scene.clip_plane is None):
            return GeometryPick(body_id, kind, index)
        raise
