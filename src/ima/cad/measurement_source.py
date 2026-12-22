"""Reopen original STEP in the isolated solver, verifying ordered native roots."""
import hashlib
import io
import json

from OCP.BinTools import BinTools, BinTools_FormatVersion_CURRENT


def root_digest(shape):
    stream = io.BytesIO()
    BinTools.Write_s(shape, stream, False, False, BinTools_FormatVersion_CURRENT)
    return hashlib.sha256(stream.getbuffer()).hexdigest()


def identity(document):
    roots = []
    for body in document.project.bodies:
        geometry = document.geometries[body.id]
        digest = getattr(geometry, '_step_digest', None) or root_digest(geometry.shape)
        roots.append([body.id, body.definition_id, body.face_count,
                      digest])
    return [document.project.source_sha256, roots]


def write_source(document, path):
    project = document.project
    data = json.dumps([project.source_path, project.unit_override, identity(document)]).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def reopen(path, digest):
    from ima.cad.step_reader import read_step
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('测量来源已变化，请重新打开模型')
    source, units, expected = json.loads(data)
    doc = read_step(source, units, preview=True)
    if identity(doc) != expected:
        raise ValueError('原始模型或几何顺序已变化，请重新打开模型')
    return doc
