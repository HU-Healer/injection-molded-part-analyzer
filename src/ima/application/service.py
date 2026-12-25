from pathlib import Path
import time
import hashlib
from copy import deepcopy
from pickle import UnpicklingError

from ima.cad.step_reader import read_step, CadDocument
from ima.domain.models import Project, Finding
from ima.geometry.thickness import analyze_thickness, AnalysisCancelled, ALGORITHM_VERSION


class ApplicationService:
    @staticmethod
    def carry_preview_settings(preview, exact):
        """No engineering face references may originate from preview transport."""
        before, after = preview.project, exact.project
        def identity(project):
            return [(b.id, b.kind, b.definition_id, b.face_count) for b in project.bodies]
        if (not preview.preview_only or exact.preview_only or not before.source_sha256
                or before.source_sha256 != after.source_sha256 or identity(before) != identity(after)):
            raise ValueError("STEP 源文件或对象已变化，请重新打开后再分析")
        for old, body in zip(before.bodies, after.bodies):
            body.visible, body.included = old.visible, old.included
            body.settings, body.stale = deepcopy(old.settings), old.stale

    def import_step(self, path, unit_override=None, *, cancel=lambda: False, progress=None):
        return read_step(path, unit_override, cancel=cancel, progress=progress)

    def analyze_preview(self, preview, body_ids, cancel, progress):
        from ima.application.parallel_check import eligible, prepare_parallel
        if eligible(preview, body_ids):
            try:
                exact = prepare_parallel(preview, cancel, progress)
            except (RuntimeError, OSError, EOFError, UnpicklingError) as exc:
                if cancel():
                    raise AnalysisCancelled('检查已取消') from exc
                progress('[1] 并行校验未完成，重新按顺序检查')
            else:
                progress('[97] 汇总检查建议')
                result = self.analyze(exact, body_ids, cancel, features_ready=True)
                result.timings.update(thickness_s=exact.timings['thickness_s'], recognition_s=exact.timings['features_s'],
                    fingerprints_s=exact.timings['faces_s'], source_bounds_s=exact.timings['bounds_s'])
                return result
        exact = self.prepare_original(preview, cancel, progress, structure=True)
        return self.analyze(exact, body_ids, cancel, progress)

    def recognize_only(self, doc, body_id, cancel, progress):
        from ima.features.recognizer import recognize
        if doc.preview_only:
            doc = self.prepare_original(doc, cancel, progress)
        project = Project.from_dict(doc.project.to_dict())
        body = next(b for b in project.bodies if b.id == body_id)
        progress('正在查找候选结构…')
        if not body.features:
            body.features = recognize(body, doc.geometries[body_id])
            if body.features:
                self.invalidate(body)
        if cancel():
            raise AnalysisCancelled('识别已取消')
        return CadDocument(project, doc.geometries, doc.xde, dict(doc.timings), doc.draft_candidates)

    def prepare_original(self, preview, cancel, progress, *, structure=False):
        """Analyze a fresh original CAD root without a binary round trip.

        No preview face indices or meshes enter engineering computations.
        The previous scene stays live until the complete transaction succeeds.
        """
        from ima.features.draft import recommend
        source = Path(preview.project.source_path)
        progress('[1] 核对原始文件' if structure else '正在核对源文件和工程几何…')
        try:
            with source.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != preview.project.source_sha256:
                    raise ValueError("源文件已变化，请重新打开 STEP")
        except OSError as exc:
            raise ValueError('无法读取原始 STEP 文件，文件可能已移动或删除，请重新打开模型。') from exc
        started = time.perf_counter()
        def forward(event):
            if not structure:
                progress(event.message)
                return
            label = {'read': '读取模型', 'transfer': '还原零件形状', 'properties': '核对零件尺寸和表面'}.get(event.stage, '准备零件')
            progress(f'[{2 + event.percent * 26 // 100}] {label}')
        try:
            exact = self.import_step(source, preview.project.unit_override, cancel=cancel, progress=forward)
        except OSError as exc:
            raise ValueError('无法读取原始 STEP 文件，文件可能已移动或删除，请重新打开模型。') from exc
        self.carry_preview_settings(preview, exact)
        for body in exact.project.bodies:
            if cancel():
                raise AnalysisCancelled("分析已取消")
            exact.draft_candidates[body.id] = recommend(body, exact.geometries[body.id])
        exact.timings['engineering_s'] = time.perf_counter() - started
        return exact

    def open_project(self, path, cache_dir, *, cancel=lambda: False, progress=None):
        from ima.storage.project import load_project
        saved = load_project(path, cache_dir)
        fresh = read_step(saved.source_path, saved.unit_override, cancel=cancel, progress=progress)
        if not saved.geometry_version or saved.geometry_version != fresh.project.geometry_version:
            raise ValueError("项目 CAD 解析版本不同或缺少面引用版本，请重新导入并选面")
        fresh_ids = {b.id: b for b in fresh.project.bodies}
        for body in saved.bodies:
            original = fresh_ids.get(body.id)
            if original is None or original.face_count != body.face_count or original.kind != body.kind or not body.face_fingerprints or original.face_fingerprints != body.face_fingerprints:
                raise ValueError("CAD 解析对象或面序发生变化，旧引用失效；请重新导入并选面")
            for field in ("bbox", "area_mm2", "volume_mm3", "valid", "face_count", "definition_id", "instance_path"):
                setattr(body, field, getattr(original, field))
        if set(fresh_ids) != {b.id for b in saved.bodies}:
            raise ValueError("项目对象集合与原始 STEP 不匹配，停止恢复以防引用串用")
        # Geometry comes from the embedded, hash-checked input; settings/results
        # come from the saved project only after identity validation.
        return CadDocument(saved, fresh.geometries, fresh.xde, fresh.timings)

    @staticmethod
    def invalidate(body):
        body.stale = True
        body.findings = []
        body.calculation_result = {}

    def analyze(self, document, body_ids, cancel=lambda: False, progress=lambda text: None, *, features_ready=False):
        if document.preview_only:
            raise ValueError("请先完成工程几何校验")
        from ima.features.recognizer import recognize
        from ima.rules.engine import evaluate
        from ima.calculations.engine import calculate
        project = Project.from_dict(document.project.to_dict())
        timings = dict(document.timings)
        if any(b.included and b.id in body_ids for b in project.bodies):
            timings.update(thickness_s=0., recognition_s=0.)
        selected = [b for b in project.bodies if b.id in body_ids and b.included]
        for number, body in enumerate(selected, 1):
            def stage(percent, message, number=number):
                value = 30 + int(69 * (number - 1 + percent / 100) / len(selected))
                progress(f'[{value}] 第 {number}/{len(selected)} 件 · {message}')
            if cancel():
                raise AnalysisCancelled("分析已取消，保留上次完整结果")
            stage(0, '准备壁厚采样')
            geometry = document.geometries[body.id]
            try:
                start = time.perf_counter()
                if body.thickness.get("algorithm_version") != ALGORITHM_VERSION:
                    body.thickness = analyze_thickness(geometry, cancel, report=lambda i, n:
                        stage(65*(i-1)/n, f'检查壁厚 · 第 {i}/{n} 面'))
                timings['thickness_s'] += time.perf_counter() - start
                stage(65, '匹配结构侧面')
                start = time.perf_counter()
                if not features_ready and not body.features and body.kind == "solid" and body.valid:
                    steps = iter((68, 78, 88, 94))
                    body.features = recognize(body, geometry, report=lambda text, steps=steps, stage=stage: stage(next(steps, 96), text))
                stage(98, '汇总检查建议')
                timings['recognition_s'] += time.perf_counter() - start
                if body.settings.nominal_thickness_mm is None:
                    body.settings.nominal_thickness_mm = body.thickness.get("nominal_mm")
                    body.settings.nominal_confirmed = False
                body.findings = evaluate(body)
                if body.thickness.get("status") == "sampled":
                    t = body.thickness
                    body.findings.insert(0, Finding(id=body.id + "/thickness", body_id=body.id, title="法向壁厚采样", status="reference", measured=f"P05 / P50 / P95 = {t['p05_mm']:.3f} / {t['p50_mm']:.3f} / {t['p95_mm']:.3f} mm", suggestion=f"有效法向样本 {t['valid_samples']}/{t['attempted']}；名义厚度需确认", formula=t["definition"], source="OCCT 精确 B-rep 求交；" + ALGORITHM_VERSION, conditions=t["coverage_definition"] + "。" + t["reason"], face_ids=[min(t['samples'], key=lambda s: s['thickness_mm'])['face_id']]))
                else:
                    body.findings.insert(0, Finding(id=body.id + "/thickness", body_id=body.id, title="壁厚未评估", status="not_applicable", suggestion=body.thickness.get("reason", "未得到有效路径")))
                settings = body.settings
                body.calculation_result = calculate(settings.calculation.get("template", "cantilever"), settings.calculation, settings.material, settings.conditions, settings.load, settings.support, body.id, body.face_count)
                calc = body.calculation_result
                if body.kind != "solid" or not body.valid:
                    calc.update(status="not_applicable", values={}, missing=["当前对象不是有效封闭实体，物理结构结论不适用"])
                body.findings.append(Finding(id=body.id + "/calculation", body_id=body.id, title="限定模型工程计算", status=calc["status"], measured="；".join(f"{k}={v:.5g}" if isinstance(v, (int, float)) else f"{k}={v}" for k, v in calc["values"].items()), suggestion="；".join(calc["missing"]) or "结论仅限已确认的等效模型", formula=calc["formula"], source=calc["source"], conditions="；".join(calc["assumptions"]), face_ids=settings.load.get("face_ids", [])))
                body.stale = False
            except AnalysisCancelled:
                raise
            except Exception as error:
                self.invalidate(body)
                reason = str(error).strip() or type(error).__name__
                body.findings = [Finding(id=body.id + "/error", body_id=body.id, title="此实体分析失败", status="error", suggestion=reason)]
        return CadDocument(project, document.geometries, document.xde, timings, document.draft_candidates)
