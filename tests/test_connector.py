import asyncio
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import threading
import unittest
import httpx
from freefinance_connector.api import Api,ApiError
from freefinance_connector.config import Config
from freefinance_connector.service import Service
from freefinance_connector.state import State

PAYLOAD={'supplier':'supplier-1','invoice_reference':'TEST-001','invoice_date':'2026-08-01',
         'currency':'EUR','total':120,'lines':[{'account':'expense-1','amount':100,'amount_type':'NET',
         'taxes':{'tax_1':{'tax_class_entry':'tax-entry-1'}}}]}
EVIDENCE={'invoice_source':'synthetic-test-fixture','account_tax_mapping_source':'synthetic API fixture','business_expense':True}

class FakeApi:
    def __init__(self):
        self.files={};self.invoices={};self.assignments=[];self.posts=[];self.fail_after_invoice=False;self.read_fail=False
    def path(self,s):return '/clients/123'+s
    def all(self,path,params=None):
        if path.endswith('/assignments'):return self.assignments
        if path.endswith('/files'):return list(self.files.values())
        return list(self.invoices.values())
    def request(self,method,path,payload=None,params=None):
        if method=='GET':
            if '/files/' in path:return self.files['file-1']
            if self.read_fail:self.read_fail=False;raise ApiError('read failed')
            return self.invoices[path.split('/')[-1]]
        self.posts.append(path)
        if path.endswith('/base64'):
            import base64
            f={'key':{'provider':'DMS','provider_id':'file-1'},'size':len(base64.b64decode(payload['content'])),
               'description':payload['description'],'file_name':payload['file_name']};self.files['file-1']=f;return f
        if path.endswith('/assignments'):
            result={'id':'assignment-1','assignable':dict(payload),'read_only':False}
            from freefinance_connector.schema import validate
            validate('AssignmentDtoV2',result)
            self.assignments.append(result);return result
        if path.endswith('/pay'):
            self.invoices['invoice-1']['open']-=payload['payment_amount'];return {'invoice':dict(self.invoices['invoice-1'])}
        if path.endswith('/incoming_invoices'):
            invoice={**payload,'id':'invoice-1','supplier':{'id':payload['supplier']},'currency':{'code':payload['currency']},'open':payload['total']}
            self.invoices['invoice-1']=invoice
            if self.fail_after_invoice:raise ApiError('response lost after server committed')
            return {'invoice':invoice}
        raise AssertionError(path)

class ConnectorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.file=self.root/'invoice.pdf';self.file.write_bytes(b'%PDF-1.4\nsynthetic test document\n%%EOF')
        self.cfg=Config('123',self.root,self.root/'state.sqlite3','folder-1',True)
        self.api=FakeApi();self.s=Service(self.cfg,self.api)
    def tearDown(self):self.temp.cleanup()
    def prepare(self,payload=None):
        return self.s.prepare_invoice(str(self.file),payload or json.loads(json.dumps(PAYLOAD)),dict(EVIDENCE))['plan_id']
    def test_dry_prepare_makes_no_network_calls(self):
        p=self.prepare();self.assertFalse(self.api.posts);self.assertTrue(self.s.state.plan(p))
    def test_roundtrip_and_replay_no_duplicates(self):
        p=self.prepare();first=self.s.execute(p);second=self.s.execute(p)
        self.assertEqual(first,second);self.assertEqual(len(self.api.posts),3)
        self.assertEqual([r['status'] for r in self.s.state.history()],['done']*3)
    def test_remote_response_lost_is_never_replayed(self):
        self.api.fail_after_invoice=True;p=self.prepare()
        with self.assertRaises(ApiError):self.s.execute(p)
        count=len(self.api.posts)
        with self.assertRaisesRegex(ValueError,'uncertain'):self.s.execute(p)
        self.assertEqual(count,len(self.api.posts));self.assertEqual(len(self.api.invoices),1)
    def test_document_hash_changed_after_review(self):
        p=self.prepare();self.file.write_bytes(b'%PDF-1.4\nchanged')
        with self.assertRaisesRegex(ValueError,'changed'):self.s.execute(p)
        self.assertFalse(self.api.posts)
    def test_disabled_writes_and_production(self):
        s=Service(replace(self.cfg,writes_enabled=False),self.api);p=s.prepare_document(str(self.file),'receipt','email-id')['plan_id']
        with self.assertRaisesRegex(ValueError,'disabled'):s.execute(p)
        with self.assertRaisesRegex(ValueError,'only'):replace(self.cfg,base_url='https://freefinance.at/api/2.0')
    def test_path_escape_and_symlink(self):
        with tempfile.TemporaryDirectory() as other:
            file=Path(other)/'invoice.pdf';file.write_bytes(b'%PDF-1.4')
            (self.root/'link.pdf').symlink_to(file)
            with self.assertRaisesRegex(ValueError,'inbox'):self.s.prepare_document(str(self.root/'link.pdf'),'a','b')
    def test_oversize_and_invalid_pdf(self):
        self.file.write_bytes(b'%PDF-'+b'x'*2_000_000)
        with self.assertRaisesRegex(ValueError,'2 MB'):self.prepare()
        self.file.write_bytes(b'not a PDF')
        with self.assertRaisesRegex(ValueError,'PDF'):self.prepare()
    def test_schema_rejects_unknown_and_invalid_dates(self):
        p=json.loads(json.dumps(PAYLOAD));p['invented_field']=1
        with self.assertRaises(ValueError):self.prepare(p)
        p=json.loads(json.dumps(PAYLOAD));p['invoice_date']='2026-02-31'
        with self.assertRaises(ValueError):self.prepare(p)
    def test_payment_is_separate_and_evidence_required(self):
        p=dict(PAYLOAD,paid_date='2026-08-01')
        with self.assertRaisesRegex(ValueError,'separately'):self.prepare(p)
        with self.assertRaises(ValueError):self.s.prepare_invoice(str(self.file),PAYLOAD,{})
    def test_fx_needs_rate_and_evidence(self):
        with self.assertRaisesRegex(ValueError,'historical'):self.prepare(dict(PAYLOAD,currency='USD'))
    def test_existing_unmarked_invoice_blocks_before_upload(self):
        self.api.invoices['other']={**PAYLOAD,'id':'other','supplier':{'id':'supplier-1'}}
        with self.assertRaisesRegex(ValueError,'already exists'):self.s.execute(self.prepare())
        self.assertFalse(self.api.posts)
    def test_payment_readback_and_replay(self):
        self.s.execute(self.prepare());p=self.s.prepare_payment('invoice-1',{
            'payment_account':'bank-1','payment_amount':40,'payment_date':'2026-08-02','payment_type':'PAYMENT'},
            {'bank_transaction_id':'transaction-1','statement_source':'synthetic statement'})['plan_id']
        self.s.execute(p);count=len(self.api.posts);self.s.execute(p)
        self.assertEqual(self.api.invoices['invoice-1']['open'],80);self.assertEqual(len(self.api.posts),count)
    def test_overpayment_does_not_post(self):
        self.s.execute(self.prepare());p=self.s.prepare_payment('invoice-1',{
            'payment_account':'bank-1','payment_amount':121,'payment_date':'2026-08-02','payment_type':'PAYMENT'},
            {'bank_transaction_id':'transaction-2','statement_source':'synthetic statement'})['plan_id']
        count=len(self.api.posts)
        with self.assertRaisesRegex(ValueError,'exceeds'):self.s.execute(p)
        self.assertEqual(len(self.api.posts),count)
    def test_restart_preserves_idempotency(self):
        p=self.prepare();self.s.execute(p)
        s=Service(self.cfg,self.api);s.execute(p);self.assertEqual(len(self.api.posts),3)
    def test_lost_local_history_detects_existing_remote_markers(self):
        p=self.prepare();self.s.execute(p)
        other=Service(replace(self.cfg,state_path=self.root/'other.sqlite3'),self.api)
        other.execute(other.prepare_invoice(str(self.file),json.loads(json.dumps(PAYLOAD)),EVIDENCE)['plan_id'])
        self.assertEqual(len(self.api.posts),3)
    def test_readback_recovery_never_resubmits(self):
        state=self.s.state;sent=[]
        def send():sent.append(1);return {'id':'remote-1'}
        def fail(r):raise ApiError('temporary GET failure')
        with self.assertRaises(ApiError):state.operation('op','digest',send,fail)
        self.assertEqual(state.operation('op','digest',send,lambda r:None),{'id':'remote-1'})
        self.assertEqual(len(sent),1)
    def test_pending_write_blocks_concurrent_process(self):
        entered=threading.Event();release=threading.Event();calls=[]
        def send():entered.set();release.wait(5);calls.append(1);return {'id':'one'}
        thread=threading.Thread(target=lambda:self.s.state.operation('concurrent','digest',send,lambda r:None));thread.start();entered.wait(5)
        other=State(self.cfg.state_path)
        try:
            with self.assertRaisesRegex(ValueError,'pending'):other.operation('concurrent','digest',send,lambda r:None)
        finally:release.set();thread.join()
        self.assertEqual(len(calls),1)
    def test_production_reads_use_the_production_issuer_and_separate_credentials(self):
        url = 'https://app.freefinance.at/api/2.0'
        with self.assertRaisesRegex(ValueError, 'read-only'):
            replace(self.cfg, base_url=url)
        cfg = replace(self.cfg, base_url=url, writes_enabled=False)
        self.assertNotEqual(cfg.keychain_entry, self.cfg.keychain_entry)
        calls = []
        def handler(request):
            calls.append(str(request.url))
            if request.url.path.endswith('/issuer'):
                return httpx.Response(200, json={'url': 'https://accounts.freefinance.at/auth/realms/at'})
            if request.url.path.endswith('/token'):
                return httpx.Response(200, json={'access_token': 'example', 'expires_in': 300})
            return httpx.Response(200, json={'id': '123'})
        api = Api(cfg, lambda: ('example', 'example'), httpx.MockTransport(handler))
        for method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            with self.assertRaisesRegex(ValueError, 'read-only'):
                api.request(method, api.path('/cbi/incoming_invoices'))
        self.assertEqual(calls, [])
        self.assertEqual(api.request('GET', api.path('')), {'id': '123'})
        self.assertEqual(calls, [url + '/auth/issuer',
            'https://accounts.freefinance.at/auth/realms/at/protocol/openid-connect/token', url + '/clients/123'])
        wrong_realm = httpx.MockTransport(lambda req: httpx.Response(200, json={
            'url': 'https://accounts.freefinance.at/auth/realms/demo'}))
        with self.assertRaisesRegex(ApiError, 'issuer'):
            Api(cfg, lambda: self.fail('unexpected credential read'), wrong_realm).request('GET', api.path(''))

    def test_parallel_mode_guards_dates_before_any_write(self):
        cfg = replace(self.cfg, base_url='https://app.freefinance.at/api/2.0', parallel_year=2026)
        service = Service(cfg, self.api)
        invoice = service.prepare_invoice(str(self.file), dict(PAYLOAD, invoice_date='2027-01-01'), EVIDENCE)
        document = service.prepare_document(str(self.file), 'PDF', 'Drive')
        payment = service.prepare_payment('id', {'payment_type':'PAYMENT', 'payment_amount':10,
            'payment_date':'2025-12-31','payment_account':'bank'}, {'statement_source':'ref','bank_transaction_id':'tx'})
        for plan in (invoice, document, payment):
            with self.assertRaisesRegex(ValueError, '2026'):
                service.execute(plan['plan_id'])
        self.assertEqual(self.api.posts, [])
        prepared = service.prepare_invoice(str(self.file), PAYLOAD, EVIDENCE)
        self.assertTrue(service.execute(prepared['plan_id'])['verified'])

    def test_parallel_supplier_create_and_replay(self):
        from unittest.mock import Mock
        api = Mock()
        api.path.side_effect = lambda path: '/clients/123' + path
        api.all.return_value = []
        api.request.side_effect = [{'id':'sup-1'}, {'id':'sup-1','company_name':'Example GmbH'}]
        cfg = replace(self.cfg, base_url='https://app.freefinance.at/api/2.0', parallel_year=2026)
        service = Service(cfg, api)
        plan = service.prepare_supplier('Example GmbH', 'verified source')['plan_id']
        self.assertEqual(service.execute(plan)['supplier_id'], 'sup-1')
        self.assertEqual(service.execute(plan)['supplier_id'], 'sup-1')
        self.assertEqual([x.args[0] for x in api.request.call_args_list], ['POST', 'GET'])

    def test_pagination_without_total_continues_until_empty(self):
        from unittest.mock import Mock, call
        api = Api(self.cfg)
        api.request = Mock(side_effect=[{'content': ['visible']}, {'content': ['hidden']}, {'content': []}])
        self.assertEqual(api.all('/suppliers'), ['visible', 'hidden'])
        self.assertEqual(api.request.call_args_list, [
            call('GET', '/suppliers', params={'limit': 100, 'offset': offset}) for offset in range(3)
        ])
        api.http.close()

    def test_failed_supplier_search_can_retry_without_duplicate_submission(self):
        from unittest.mock import Mock
        api = Mock()
        api.path.side_effect = lambda suffix: '/clients/123' + suffix
        api.all.side_effect = [ApiError('temporarily unavailable'), [{'company_name': 'ACME'}], []]
        api.request.side_effect = [{'id': 'sup'}, {'id': 'sup', 'company_name': 'Acme'}]
        service = Service(self.cfg, api)
        plan = service.prepare_supplier('Acme', 'sample')['plan_id']
        with self.assertRaises(ApiError):
            service.execute(plan)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            service.execute(plan)
        api.request.assert_not_called()
        self.assertEqual(service.state.history(), [])
        self.assertEqual(service.execute(plan)['supplier_id'], 'sup')
        self.assertEqual([c.args[0] for c in api.request.call_args_list], ['POST', 'GET'])

    def test_setup_respects_config_environment(self):
        from unittest.mock import patch
        from freefinance_connector import setup
        path = self.root / 'custom.json'
        path.write_text(json.dumps({'base_url': self.cfg.base_url}))
        with patch.dict('os.environ', {'FREEFINANCE_CONFIG': str(path)}), patch(
            'sys.argv', ['freefinance-setup', '--enable-2026-parallel']
        ), self.assertRaisesRegex(SystemExit, 'verify the production tenant'):
            setup.main()

    def test_credential_issuer_allowlist(self):
        called=[]
        def handler(request):return httpx.Response(200,json={'url':'https://attacker.test/auth/realms/demo'})
        api=Api(self.cfg,lambda:called.append(1),httpx.MockTransport(handler))
        with self.assertRaisesRegex(ApiError,'issuer'):api.request('GET','/clients')
        self.assertFalse(called)
    def test_token_cache_and_no_secret_in_errors(self):
        calls=[]
        def handler(request):
            calls.append(request)
            if request.url.path.endswith('/issuer'):return httpx.Response(200,json={'url':'https://accounts.freefinance.at/auth/realms/demo'})
            if request.url.path.endswith('/token'):return httpx.Response(200,json={'access_token':'SECRET_TOKEN','expires_in':300})
            return httpx.Response(500,json={'secret':'SECRET_TOKEN','client_secret':'SECRET_VALUE'})
        api=Api(self.cfg,lambda:('id','SECRET_VALUE'),httpx.MockTransport(handler))
        for _ in range(2):
            with self.assertRaises(ApiError) as ctx:api.request('GET','/clients')
            self.assertNotIn('SECRET',str(ctx.exception))
        self.assertEqual(sum(r.url.path.endswith('/token') for r in calls),1)

if __name__=='__main__':unittest.main()
