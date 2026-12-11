"""Narrow worker tests; no HTTP authorization overrides or simulated clean scans."""
from dataclasses import asdict, replace
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import traceback
import unittest


class DiagnosticResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.diagnostics = []

    def capture(self, test, err):
        import re
        exc_type, exc, tb = err
        item = {'node': getattr(test, '_testMethodName', str(test)), 'exception_type': exc_type.__name__,
                'locations': [{'file': Path(x.filename).name, 'line': x.lineno, 'function': x.name}
                              for x in traceback.extract_tb(tb)]}
        code = getattr(exc, 'code', None)
        if isinstance(code, str) and re.fullmatch(r'[a-z_]+\.[a-z_]{1,100}', code):
            item['code'] = code
        if isinstance(exc, FileNotFoundError) and re.fullmatch(r'[a-zA-Z0-9._-]{1,80}', exc.filename or ''):
            item['missing_executable'] = exc.filename
        self.diagnostics.append(item)

    def addError(self, test, err):
        self.capture(test, err)
        super().addError(test, err)

    def addFailure(self, test, err):
        self.capture(test, err)
        super().addFailure(test, err)


def strict():
    import test_package_processing
    names = ['test_publication_failure_no_success_receipt']
    suite = unittest.TestSuite(test_package_processing.ProcessingTests(n) for n in names)
    # Test output remains private. The public evidence is explicit per-node outcome.
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=0, resultclass=DiagnosticResult).run(suite)
    failed = {getattr(t, '_testMethodName', str(t)) for t, _ in result.errors + result.failures}
    report = {'kind': 'unit_contract_negatives_NOT_real_scan_evidence',
              'ran': result.testsRun, 'success': result.wasSuccessful(),
              'nodes': {n: 'NOT_RUN' if result.testsRun == 0 else ('FAIL' if n in failed else 'PASS') for n in names},
              'diagnostics': result.diagnostics,
              'reused_prior_worker_negatives': {
                  'run_id': 48810283321, 'subject': '5e372df734c0c88088b636241d8cf5abfcdc9c35',
                  'strict_json_sha256': '18b018f70a5d446a111c78cc8a510929cc7ad9ebde3c76cfbd2d72ff2156a4c9',
                  'passed_nodes': ['test_missing_scan_rejected', 'test_rejected_scan_denied',
                      'test_scan_hash_mismatch_denied', 'test_scan_size_mismatch_denied',
                      'test_scope_mismatch_denied', 'test_version_mismatch_denied']},
              'errors': len(result.errors), 'failures': len(result.failures), 'skips': len(result.skipped)}
    Path('/control/strict.json').write_text(json.dumps(report, indent=2))
    assert result.testsRun == len(names) and not result.skipped and result.wasSuccessful()


def process(request):
    import malware_scan
    import package_processing as p
    import preview_bundle
    from app.services import competition_package_staging as staging
    job = request['job']
    source = Path('/input/payload')
    # This is the only construction of clean evidence. It requires real clamscan
    # to succeed against official, fresh signature files and the exact source.
    actual = malware_scan.scan_file(source=source, expected_sha256=job['sha256'], database_root=Path('/signatures'))
    scan = p.ScanEvidence(**asdict(actual))
    scope = preview_bundle.Scope(**{k: request['plan'][k] for k in (
        'competition_id', 'application_id', 'material_id', 'version_id')},
        source_sha256=job['sha256'], slot=job['slot'])
    p.PROCESSING_ENABLED = True
    with source.open('rb') as stream:
        with staging.stage_upload(root=Path('/job/stage'), slot=job['slot'], filename=job['filename'],
            declared_size=job['size_bytes'], declared_content_type=job['declared_content_type'],
            expected_sha256=job['sha256'], chunks=iter(lambda: stream.read(65536), b'')) as staged:
            result = p.process_staged(staged=staged, scan=scan, scope=scope,
                operation_id=job['operation_id'], stage_root=Path('/job/stage'),
                object_root=Path('/job/originals'), preview_root=Path('/job/previews'),
                work_root=Path('/job/work'), render_previews=False)
    p.PROCESSING_ENABLED = False
    assert not list(Path('/job/stage').iterdir()) and not list(Path('/job/work').iterdir())
    record = {'scope': asdict(result.scope), 'operation_id': result.operation_id,
        'filename': result.filename, 'detected_content_type': result.detected_content_type,
        'validator_id': result.validator_id, 'scan': asdict(scan),
        'published': asdict(result.published), 'previews': asdict(result.previews)}
    print(json.dumps(record, separators=(',', ':')))


def receipt_negatives(request):
    import publication_executor as executor
    from app.services import competition_package_finalization_preview as f
    receipt = executor.make_receipt(request['job'], request['plan'], request['processed'], request['prepared']['evidence'])
    kwargs = {k: request['plan'][k] for k in ('competition_id', 'application_id', 'actor_id')}
    kwargs['key'] = request['key']
    f.policy.UPLOAD_ENABLED = True
    f.validate_publication(receipt, **kwargs)
    bad = [None, replace(receipt, scan_clean=False), replace(receipt, scanner_engine=''),
           replace(receipt, scanned_sha256='0'*64),
           replace(receipt, published=replace(receipt.published, storage_key='invalid-storage-key'))]
    for candidate in bad:
        try:
            f.validate_publication(candidate, **kwargs)
        except f.PackageFinalizationError:
            pass
        else:
            raise AssertionError('bad_receipt_was_accepted')
    f.policy.UPLOAD_ENABLED = False
    print(json.dumps({'invalid_receipts_denied': len(bad)}))


if __name__ == '__main__':
    try:
        mode = sys.argv[1]
        if mode == 'strict':
            strict()
        else:
            request = json.load(sys.stdin)
            {'process': process, 'receipt-negatives': receipt_negatives}[mode](request)
    except Exception as exc:
        code = getattr(exc, 'code', '')
        import re
        safe = code if isinstance(code, str) and re.fullmatch(r'[a-z_]+\.[a-z_]{1,90}', code) else type(exc).__name__
        print('QUALIFICATION_ERROR=' + safe, file=sys.stderr)
        if isinstance(exc, ModuleNotFoundError) and re.fullmatch(r'[A-Za-z0-9_.]{1,120}', exc.name or ''):
            print('QUALIFICATION_ERROR=missing_module.' + exc.name, file=sys.stderr)
        raise SystemExit(2)
