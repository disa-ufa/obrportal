#!/usr/bin/env python3
"""No-connection regressions for CLI safety and CI/release wiring.

Actual PostgreSQL behavior is separately required by ci_competition_entry_acl.py.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import check_competition_entry_release_acl as guard

ROOT = Path(__file__).resolve().parents[1]


def arguments():
    return ['--database', 'acl_synthetic', '--connection-role', 'postgres',
            '--runtime-login', 'acl_login', '--api-role', 'acl_api',
            '--owner', 'acl_owner', '--schema', 'public',
            '--expected-system-identifier', '1234567890123456789']


class ReleaseGateTests(unittest.TestCase):
    def invoke(self, args, response=None):
        capture = io.StringIO()
        if response is None:
            response = subprocess.CompletedProcess([], 0,
                b'ACL_TRANSACTION=ROLLED_BACK\nENTRY_RUNTIME_ACL=PASS', b'')
        with patch.object(guard, 'execute', return_value=response) as execute:
            with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
                try:
                    result = guard.main(args)
                except SystemExit as exc:
                    result = exc.code
        return result, capture.getvalue(), execute

    def test_explicit_target_is_required(self):
        for flag in ('database', 'connection-role', 'runtime-login', 'api-role',
                     'owner', 'schema', 'expected-system-identifier'):
            args = arguments();i = args.index('--' + flag);del args[i:i+2]
            code, _, call = self.invoke(args)
            self.assertEqual(code, 2);call.assert_not_called()

    def test_no_apply_mode(self):
        code, _, call = self.invoke(arguments() + ['--mode', 'apply'])
        self.assertEqual(code, 2);call.assert_not_called()

    def test_readonly_and_verify_only(self):
        a = guard.parser().parse_args(arguments());args, sql = guard.build_request(a)
        self.assertIn('entry_mode=verify', args)
        self.assertNotIn('entry_mode=apply', args)
        self.assertTrue(sql.startswith(b'SET default_transaction_read_only=on;'))
        self.assertIn(b'BEGIN READ ONLY;', sql)
        self.assertIn(b'pg_control_system()', sql)
        self.assertTrue(sql.endswith((ROOT/'scripts/competition_entry_acl.sql').read_bytes()))

    def test_success_and_safe_report(self):
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder)/'result.json'
            code, output, _ = self.invoke(arguments()+['--report',str(report)])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(report.read_text())['RELEASE_ENTRY_ACL'], 'PASS')
            self.assertNotIn('acl_synthetic', output)

    def test_failed_or_missing_or_mutating_result_is_refused(self):
        for code, output in [(1,b'ENTRY_RUNTIME_ACL=PASS'), (0,b''),
                             (0,b'ENTRY_RUNTIME_ACL=PASS\nACL_TRANSACTION=COMMITTED'),
                             (0,b'ENTRY_RUNTIME_ACL=PASS\nACL_TRANSACTION=ROLLED_BACK\nACL_GRANTS_EXECUTED=3')]:
            response=subprocess.CompletedProcess([],code,output,b'sentinel-private-connection-detail')
            result,text,_=self.invoke(arguments(),response)
            self.assertEqual(result,1)
            self.assertNotIn('sentinel-private-connection-detail',text)

    def test_invalid_targets_never_open_connection(self):
        for extra in (['--socket','127.0.0.1'], ['--schema','private'],
                      ['--docker-host','tcp://example.invalid:2375'],
                      ['--container-id','working-postgres'],
                      ['--expected-system-identifier','unverified'],
                      ['--owner','role; SELECT 1']):
            code,_,call=self.invoke(arguments()+extra)
            self.assertNotEqual(code,0);call.assert_not_called()

    def test_unqualified_policy_refused(self):
        with patch.object(guard,'POLICY_SHA256','0'*64):
            code,_,call=self.invoke(arguments())
        self.assertEqual(code,1);call.assert_not_called()

    def test_foreign_container_identity_refused(self):
        c={'Id':'b'*64,'State':{'Running':True}}
        response=subprocess.CompletedProcess([],0,json.dumps([c]).encode(),b'')
        code,_,call=self.invoke(arguments()+['--container-id','a'*64],response)
        self.assertEqual(code,1);self.assertEqual(call.call_count,1)

    def test_inherited_connection_settings_are_removed(self):
        with patch.dict(os.environ, {'PGHOST':'unrelated','PGSERVICE':'unrelated',
                                     'PGOPTIONS':'unrelated','DATABASE_URL':'unrelated',
                                     'DOCKER_CONTEXT':'unrelated'}):
            env=guard.clean_environment()
        for k in ('PGHOST','PGSERVICE','PGOPTIONS','DATABASE_URL','DOCKER_CONTEXT'):
            self.assertNotIn(k,env)

    def test_release_acceptance_without_target_fails_before_connect(self):
        for extra in ([],['--help']):
            p=subprocess.run([sys.executable,str(ROOT/'scripts/check_release_candidate.py'),
                              '--accept-release',*extra],capture_output=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
            self.assertNotEqual(p.returncode,0)
            self.assertNotIn(b'RELEASE_ACCEPTANCE=PASS',p.stdout)

    def test_existing_acceptance_propagates_target_guard_failure(self):
        import check_release_candidate as candidate
        capture=io.StringIO()
        with patch.object(sys,'argv',['check_release_candidate.py','--accept-release',*arguments()]):
            with patch.object(guard,'main',return_value=1) as verify:
                with contextlib.redirect_stdout(capture),self.assertRaises(SystemExit) as error:
                    candidate.main()
        self.assertEqual(error.exception.code,1)
        verify.assert_called_once_with(arguments())
        self.assertNotIn('RELEASE_ACCEPTANCE=PASS',capture.getvalue())

    def test_existing_acceptance_requires_target_success(self):
        import check_release_candidate as candidate
        capture=io.StringIO()
        with patch.object(sys,'argv',['check_release_candidate.py','--accept-release',*arguments()]):
            with patch.object(guard,'main',return_value=0) as verify:
                with contextlib.redirect_stdout(capture):candidate.main()
        verify.assert_called_once_with(arguments())
        self.assertIn('RELEASE_ACCEPTANCE=PASS',capture.getvalue())

    def test_static_ci_check_does_not_claim_target_acceptance(self):
        import check_release_candidate as candidate
        capture=io.StringIO()
        with patch.object(sys,'argv',['check_release_candidate.py']):
            with patch.object(guard,'main') as verify:
                with contextlib.redirect_stdout(capture):candidate.main()
        verify.assert_not_called()
        self.assertIn('RELEASE_ACCEPTANCE=NOT_EVALUATED',capture.getvalue())
        self.assertNotIn('RELEASE_ACCEPTANCE=PASS',capture.getvalue())

    def test_ci_and_existing_release_wiring(self):
        workflow=(ROOT/'.github/workflows/ci.yml').read_text()
        block=workflow.split('      - name: Qualify Entry Status ACL policy\n',1)[1].split('\n      - name:',1)[0]
        self.assertIn('python scripts/test_competition_entry_release_acl.py',block)
        self.assertIn('python scripts/ci_competition_entry_acl.py --image postgres:16-alpine',block)
        self.assertNotIn('continue-on-error',block);self.assertNotIn('if:',block)
        self.assertIn('needs: test',workflow)
        self.assertIn('--cleanup-only',workflow)
        self.assertIn('if: always()',workflow.split('name: Clean up Entry Status ACL qualification',1)[1].split('\n      - name:',1)[0])
        for trigger in ('workflow_dispatch:','push:','pull_request:','"release/**"'):
            self.assertIn(trigger,workflow)
        text=(ROOT/'scripts/check_release_candidate.py').read_text()
        self.assertIn('status = verify_target(args[1:])',text)
        self.assertIn('if status != 0:',text)
        self.assertIn('RELEASE_ACCEPTANCE=NOT_EVALUATED',text)

    def test_exact_synthetic_literal_does_not_exempt_other_tokens(self):
        import secret_scan
        path=ROOT/'frontend/tests/competition_entry_r2.test.mjs'
        self.assertEqual(secret_scan.scan_generic_assignment(path, 'token = "synthetic-token";', 1), [])
        self.assertTrue(secret_scan.scan_generic_assignment(path, 'token = "synthetic-token-unapproved-value";', 1))

    def test_entry_coverage_hints_require_existing_http_test_route(self):
        import check_backend_smoke_coverage as coverage
        source=(ROOT/'backend/app/tests/test_competition_entry_r1.py').read_text(encoding='utf-8')
        self.assertIn('httpx.ASGITransport(app=app)',source)
        self.assertIn('client.get(PATH',source)
        for path in ('backend/app/api/v1/competition_entry.py','backend/app/schemas/competition_entry.py'):
            self.assertTrue(coverage.has_explicit_coverage_hint(path,source))
            self.assertFalse(coverage.has_explicit_coverage_hint(path,''))

    def test_owned_cleanup_removes_container_before_reporting_oom(self):
        import ci_competition_entry_acl as runner
        removed=subprocess.CompletedProcess([],0,b'',b'')
        absent=subprocess.CompletedProcess([],1,b'[]',b'error: no such object')
        with tempfile.TemporaryDirectory() as folder:
            state={'Id':'a'*64,'State':{'OOMKilled':True}}
            with patch.object(runner,'D',Path(folder)),patch.object(runner,'CID','a'*64):
                with patch.object(runner,'own',return_value=state),patch.object(runner,'docker',side_effect=[removed,absent]) as docker:
                    with self.assertRaisesRegex(RuntimeError,'ISOLATED_POSTGRES_OOM'):
                        runner.cleanup()
                    self.assertEqual(docker.call_args_list[0].args,('rm','-f','a'*64))
                    self.assertEqual(docker.call_args_list[1].args,('inspect','a'*64))
            receipt=json.loads((Path(folder)/'cleanup.json').read_text())
            self.assertTrue(receipt['absent_after_removal'])
            self.assertTrue(receipt['oom_detected'])


if __name__=='__main__':
    unittest.main()
