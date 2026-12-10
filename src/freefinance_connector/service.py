import base64
from datetime import date
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from urllib.parse import quote
from .schema import validate
from .state import State


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()

def money(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount != amount.quantize(Decimal('.01')):
        raise ValueError('Money must be finite with at most two decimal places.')
    return amount

def segment(value):
    if not isinstance(value, str) or not value or len(value) > 100:
        raise ValueError('Invalid resource identifier.')
    return quote(value, safe='')


class Service:
    def __init__(self, config, api, state=None):
        self.config, self.api = config, api
        self.state = state or State(config.state_path)
        self.namespace = config.base_url + '/' + config.client_id

    def _file(self, path):
        path = Path(path).resolve()
        if not path.is_relative_to(self.config.document_root.resolve()) or not path.is_file():
            raise ValueError('Document must be inside the configured local inbox directory.')
        if path.stat().st_size > 2_000_000:
            raise ValueError('FreeFinance upload limit is 2 MB; keep this original in Drive and review separately.')
        content = path.read_bytes()
        if not content.startswith(b'%PDF-'):
            raise ValueError('The first release accepts PDF originals only.')
        return path, content, hashlib.sha256(content).hexdigest()

    def _evidence(self, evidence, required):
        if not isinstance(evidence, dict) or any(not isinstance(evidence.get(k),str) or not evidence[k].strip() for k in required):
            raise ValueError('Missing evidence: '+', '.join(required))

    def _store(self, plan):
        plan['scope'] = self.namespace
        plan_id = digest(plan)
        self.state.save_plan(plan_id, plan)
        # Full preview permits review without revealing PDF bytes or credentials.
        return {'plan_id': plan_id, 'submitted': False, 'writes_enabled': self.config.writes_enabled, 'demo_writes_enabled': self.config.writes_enabled and not self.config.production, 'preview': plan}

    def prepare_supplier(self, company_name, source_ref):
        company_name = company_name.strip()
        if not company_name or not source_ref.strip():
            raise ValueError('A legal company name and source reference are required.')
        payload = {'company_name': company_name}
        validate('SupplierCreationDtoV2', payload)
        return self._store({'kind': 'supplier', 'payload': payload, 'source_ref': source_ref})

    def _create_supplier(self, plan):
        payload = plan['payload']
        name = payload['company_name'].casefold()
        path = self.api.path('/mas/suppliers')
        def check_duplicates():
            # Include hidden records in duplicate detection.
            for supplier in self.api.all(path, {'search_text': payload['company_name'], 'hidden': 'true'}):
                if name in (str(supplier.get(k, '')).strip().casefold() for k in ('company_name', 'display_name')):
                    raise ValueError('A matching supplier already exists. Review the existing supplier ID.')

        def send():
            return self.api.request('POST', path, payload)

        def verify(result):
            found = self.api.request('GET', path + '/' + segment(result['id']))
            if found.get('id') != result['id'] or found.get('company_name', '').strip().casefold() != name:
                raise ValueError('Supplier read-back mismatch.')
        key = 'supplier:' + digest([self.namespace, name])
        result = self.state.operation(key, digest(payload), send, verify, preflight=check_duplicates)
        return {'supplier_id': result['id'], 'verified': True}

    def prepare_document(self, pdf_path, description, source_ref, document_date=None):
        path, _, sha = self._file(pdf_path)
        if not description.strip() or not source_ref.strip():
            raise ValueError('Description and original email/Drive source reference are required.')
        return self._store({'kind':'document','pdf_path':str(path),'sha256':sha,
                            'description':description,'source_ref':source_ref, 'document_date':document_date})

    def prepare_invoice(self, pdf_path, payload, evidence):
        self._evidence(evidence, ['invoice_source','account_tax_mapping_source'])
        if evidence.get('business_expense') is not True:
            raise ValueError('Business-expense classification must be supported before preparing a booking.')
        for field in ['supplier','invoice_reference','invoice_date','currency','total']:
            if field not in payload or payload[field] in (None, ''):
                raise ValueError('Invoice requires '+field+'. Use confirmed supplier and tax/account IDs.')
        if any(k in payload for k in ['paid_date','paid_contra_account']):
            raise ValueError('Record evidenced payments separately; invoice creation cannot silently mark an invoice paid.')
        validate('IncomingInvoiceCreationDtoV2', payload)
        money(payload['total'])
        if len(payload['invoice_reference']) > 255:
            raise ValueError('Invoice reference is too long.')
        if payload['currency'] != 'EUR' and (not evidence.get('fx_rate_source') or payload.get('currency_rate',0) <= 0):
            raise ValueError('Foreign-currency invoices require an evidenced positive historical exchange rate.')
        if payload.get('currency_rate', 1) <= 0:
            raise ValueError('Currency rate must be positive.')
        for line in payload['lines']:
            money(line['amount'])
        path, _, sha = self._file(pdf_path)
        identity = digest([self.namespace, payload['supplier'],payload['invoice_reference'].strip().casefold(),payload['invoice_date']])
        marker = '[brainfarm:'+identity+']'
        payload = dict(payload)
        payload['note'] = (payload.get('note','')+'\n'+marker).strip()
        return self._store({'kind':'invoice','pdf_path':str(path),'sha256':sha,
                            'payload':payload,'evidence':evidence,'identity':identity})

    def prepare_payment(self, invoice_id, payload, evidence):
        self._evidence(evidence, ['statement_source','bank_transaction_id'])
        segment(invoice_id)
        validate('IncomingPaymentDtoV2',payload)
        if payload['payment_type'] != 'PAYMENT' or any(k.startswith('rest_payment') for k in payload):
            raise ValueError('This tool records ordinary evidenced payments only, without write-offs or offsets.')
        if money(payload['payment_amount']) <= 0:
            raise ValueError('Payment must be positive.')
        if payload.get('currency_rate',1) <= 0:
            raise ValueError('Payment currency rate must be positive.')
        identity = digest([self.namespace,'payment',evidence['bank_transaction_id']])
        payload = dict(payload)
        payload['payment_description'] = (payload.get('payment_description','')+' [brainfarm:'+identity+']').strip()
        return self._store({'kind':'payment','invoice_id':invoice_id,'payload':payload,
                            'evidence':evidence,'identity':identity})

    def read_invoice(self, invoice_id):
        return self.api.request('GET',self.api.path('/cbi/incoming_invoices/'+segment(invoice_id)))

    def search_invoices(self, search_text, from_date, to_date):
        from datetime import date
        if date.fromisoformat(from_date) > date.fromisoformat(to_date):
            raise ValueError('Invalid date interval.')
        return self.api.all(self.api.path('/cbi/incoming_invoices'),
                            {'search_text':search_text,'from':from_date,'to':to_date})

    def reference_data(self, resource, parent_id=None):
        paths={'suppliers':'/mas/suppliers','accounts':'/cbs/accounts',
               'payment_accounts':'/cbs/payment_accounts','tax_classes':'/fis/tax_classes',
               'tax_rates':'/fis/tax_rates','dms_folders':'/doc/providers/DMS/folders/'+segment(parent_id or 'root')+'/folders'}
        if resource == 'dms_root':
            return self.api.request('GET',self.api.path('/doc/providers/DMS/root'))
        if resource == 'tax_entries':
            return self.api.all(self.api.path('/fis/tax_classes/'+segment(parent_id)+'/entries'))
        if resource not in paths:
            raise ValueError('Unknown reference resource.')
        if resource == 'dms_folders' and not parent_id:
            raise ValueError('Use dms_root first and supply its returned folder ID.')
        return self.api.all(self.api.path(paths[resource]))

    def _verify_invoice(self, response, payload):
        if response.get('invoice_reference') != payload['invoice_reference'] or response.get('invoice_date') != payload['invoice_date']:
            raise ValueError('Invoice reference/date read-back mismatch; stop and review.')
        if response.get('supplier',{}).get('id') != payload['supplier']:
            raise ValueError('Supplier read-back mismatch.')
        if response.get('currency',{}).get('code') != payload['currency'] or money(response['total']) != money(payload['total']):
            raise ValueError('Currency/total read-back mismatch.')

    def _upload(self, plan, content):
        if not self.config.folder_id:
            raise ValueError('Choose an existing FreeFinance DMS folder in local setup before uploading.')
        identity = digest([self.namespace,'document',self.config.folder_id,plan['sha256']])
        marker = '[brainfarm:'+identity+']'
        folder_path = self.api.path('/doc/providers/DMS/folders/'+segment(self.config.folder_id)+'/files')
        def send():
            # Remote marker check also protects against a lost local journal.
            existing = [r for r in self.api.all(folder_path) if marker in r.get('description','')]
            if len(existing) > 1:
                raise ValueError('Multiple existing documents have this import marker; review duplicates.')
            if existing:
                return existing[0]
            original=Path(plan['pdf_path']).name
            # DMS requires unique names; keep the unchanged original in Drive.
            unique_name=Path(original).stem[:900]+'--'+plan['sha256'][:16]+'.pdf'
            description=(plan.get('description') or plan.get('payload',{}).get('invoice_reference','Invoice'))
            payload = {'file_name':unique_name, 'content_type':'application/pdf',
                       'content':base64.b64encode(content).decode(),
                       'description':(description[:2800]+'; Original: '+original[:900]+'; '+marker),'skip_ocr':True}
            return self.api.request('POST',folder_path+'/base64',payload)
        def verify(result):
            file_id = result['key']['provider_id']
            actual = self.api.request('GET',self.api.path('/doc/providers/DMS/files/'+segment(file_id)))
            if actual.get('size') != len(content) or marker not in actual.get('description',''):
                raise ValueError('Document metadata verification failed. Review the uploaded remote document.')
        return self.state.operation('upload:'+identity,digest([identity,plan['sha256']]),send,verify)

    def execute(self, plan_id):
        if not self.config.writes_enabled:
            raise ValueError('Writes are disabled; the plan remains local.')
        plan = self.state.plan(plan_id)
        if plan.get('scope') != self.namespace:
            raise ValueError('Plan belongs to another bookkeeping client or environment.')
        if plan['kind'] == 'supplier':
            return self._create_supplier(plan)
        if self.config.production:
            if plan['kind'] == 'document':
                effective_date = plan.get('document_date')
            elif plan['kind'] == 'invoice':
                effective_date = plan['payload']['invoice_date']
            elif plan['kind'] == 'payment':
                effective_date = plan['payload']['payment_date']
            else:
                raise ValueError('Unsupported production plan.')
            if not effective_date or date.fromisoformat(effective_date).year != self.config.parallel_year:
                raise ValueError('The 2026 parallel run requires a supported 2026 document, invoice or payment date.')
        if plan['kind'] == 'payment':
            payload, invoice_id = plan['payload'],plan['invoice_id']
            def send_payment():
                current = self.read_invoice(invoice_id)
                amount = money(payload['payment_amount'])
                if amount > money(current['open']):
                    raise ValueError('Payment exceeds the currently open amount. Review allocation before recording.')
                if current.get('currency',{}).get('code') != 'EUR' and (
                        not plan['evidence'].get('fx_rate_source') or 'currency_rate' not in payload):
                    raise ValueError('Foreign-currency payment requires an evidenced exchange rate.')
                before_open = current['open']
                result = self.api.request('POST',self.api.path('/cbi/incoming_invoices/'+segment(invoice_id)+'/pay'),payload)
                result['_before_open'] = before_open
                return result
            def verify_payment(result):
                current = self.read_invoice(invoice_id)
                expected = money(result['_before_open'])-money(payload['payment_amount'])
                if money(current['open']) != expected:
                    raise ValueError('Payment read-back mismatch. Do not resubmit.')
            result = self.state.operation('payment:'+plan['identity'],digest(plan),send_payment,verify_payment)
            return {'recorded':True,'bank_transfer_initiated':False,'invoice_id':invoice_id,'result':result}
        path, content, sha = self._file(plan['pdf_path'])
        if sha != plan['sha256']:
            raise ValueError('Document changed after preparation. Prepare a new plan before submitting.')
        if plan['kind'] == 'invoice':
            payload = plan['payload'];year = payload['invoice_date'][:4]
            candidates = self.search_invoices(payload['invoice_reference'],year+'-01-01',year+'-12-31')
            for candidate in candidates:
                if (candidate.get('invoice_reference','').strip().casefold() == payload['invoice_reference'].strip().casefold()
                    and candidate.get('supplier',{}).get('id') == payload['supplier']
                    and '[brainfarm:'+plan['identity']+']' not in candidate.get('note','')):
                    raise ValueError('A matching supplier invoice already exists without this import marker. Review it; no new invoice was submitted.')
        document = self._upload(plan,content)
        file_id = document['key']['provider_id']
        if plan['kind'] == 'document':
            return {'uploaded':True,'file_id':file_id}
        payload = plan['payload'];key='invoice:'+plan['identity']
        def send_invoice():
            marker = '[brainfarm:'+plan['identity']+']'
            matches = [r for r in self.search_invoices(payload['invoice_reference'],year+'-01-01',year+'-12-31') if marker in r.get('note','')]
            if len(matches)>1:
                raise ValueError('Multiple invoices have this import marker; review manually.')
            if matches:
                actual=self.read_invoice(matches[0]['id']);self._verify_invoice(actual,payload)
                return {'invoice':actual}
            return self.api.request('POST',self.api.path('/cbi/incoming_invoices'),payload)
        def verify_invoice(result):
            self._verify_invoice(self.read_invoice(result['invoice']['id']),payload)
        invoice = self.state.operation(key,digest(payload),send_invoice,verify_invoice)
        invoice_id = invoice['invoice']['id']
        assignment = {'id':invoice_id,'type':'CBI_INCOMING_INVOICE'}
        assignment_path=self.api.path('/doc/providers/DMS/files/'+segment(file_id)+'/assignments')
        def send_assignment():
            existing=self.api.all(assignment_path)
            found=[a for a in existing if a.get('assignable',{}).get('id')==invoice_id and a.get('assignable',{}).get('type')=='CBI_INCOMING_INVOICE']
            return found[0] if found else self.api.request('POST',assignment_path,assignment)
        def verify_assignment(result):
            if not any(a.get('assignable',{}).get('id')==invoice_id and a.get('assignable',{}).get('type')=='CBI_INCOMING_INVOICE' for a in self.api.all(assignment_path)):
                raise ValueError('Document assignment did not verify. Invoice already exists; do not recreate it.')
        self.state.operation('link:'+digest([self.namespace,file_id,invoice_id]),digest(assignment),send_assignment,verify_assignment)
        return {'submitted':True,'invoice_id':invoice_id,'file_id':file_id,'verified':True}
