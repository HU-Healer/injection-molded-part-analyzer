"""Runtime-only exact selection data under BodyGeometry's native root epoch.

Imports keep native topology immutable. Shared TShape geometry edits must call
BodyGeometry.invalidate_exact_properties(), as for its exact integral cache.
Root replacement, Location and Orientation edits invalidate that epoch itself.
"""
from collections import OrderedDict


_POINT_LIMIT = 128
_MAP_LIMIT = 128


def snapshot(shape):
    """Copy a native wrapper, retaining its TShape, location and orientation."""
    return shape.Located(shape.Location())


class SelectionCache:
    def __init__(self):
        self.maps = []
        self.points = OrderedDict()

    def unique_shapes(self, shape, kind, build):
        for source, native_kind, shapes in self.maps:
            if native_kind == kind and source.IsEqual(shape):
                return shapes
        shapes = tuple(snapshot(item) for item in build(shape, kind))
        if len(self.maps) >= _MAP_LIMIT:
            self.maps.pop(0)
        self.maps.append((snapshot(shape), kind, shapes))
        return shapes

    def point(self, key, shape, faces):
        proof = self.points.get(key)
        if proof is None:
            return None
        source, point, boundary = proof
        valid = source.IsEqual(shape)
        if valid and boundary is not None:
            index, face = boundary
            valid = index < len(faces) and face.IsEqual(faces[index])
        if not valid:
            del self.points[key]
            return None
        self.points.move_to_end(key)
        return point

    def remember_point(self, key, shape, point, boundary=None):
        if boundary is not None:
            index, face = boundary
            boundary = (index, snapshot(face))
        self.points[key] = (snapshot(shape), tuple(point), boundary)
        self.points.move_to_end(key)
        if len(self.points) > _POINT_LIMIT:
            self.points.popitem(last=False)


def for_geometry(geometry):
    """Use the existing root snapshot and explicit invalidation lifecycle.

    This dictionary is populated only by native services; it is never seeded
    from Project/Body JSON and does not enter project or B-rep serialization.
    """
    values = geometry._values_for(geometry.shape)
    cache = values.get('_selection_runtime')
    if cache is None:
        cache = SelectionCache()
        values['_selection_runtime'] = cache
    return cache
