"""Local stdio MCP server. Credentials are never tool arguments or return values."""
from functools import lru_cache
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from .config import Config
from .api import Api
from .service import Service

mcp = FastMCP('Brainfarm FreeFinance', instructions=(
    'Check the tenant and write mode. Brainfarm uses production for parallel 2026 books; the advisor is authoritative. '
    'Never infer VAT, account IDs or paid status. Read reference data and original invoices. '
    'Creating invoices may book them immediately. Payments here record existing transactions, never transfer money. '
    'Uncertain writes block retries; inspect operation history before any further action.'))
read = ToolAnnotations(readOnlyHint=True,openWorldHint=True)
prepare = ToolAnnotations(readOnlyHint=False,destructiveHint=False,idempotentHint=True,openWorldHint=False)
write = ToolAnnotations(readOnlyHint=False,destructiveHint=True,idempotentHint=True,openWorldHint=True)

def service():
    return configured_service(Config.load())

@lru_cache(maxsize=1)
def configured_service(cfg):
    return Service(cfg,Api(cfg))

@mcp.tool(annotations=read)
def freefinance_status() -> dict:
    """Check non-secret local configuration. Does not access Keychain or FreeFinance."""
    try:
        cfg=Config.load()
        return {'configured':True,'environment':'production' if cfg.production else 'demo','bookkeeping_client_id':cfg.client_id,
                'writes_enabled':cfg.writes_enabled,'demo_writes_enabled':cfg.writes_enabled and not cfg.production,'document_root':str(cfg.document_root),
                'destination_folder_configured':bool(cfg.folder_id),'production_supported':True,'production_access':'2026-parallel' if cfg.production and cfg.writes_enabled else 'read-only'}
    except (ValueError,KeyError,OSError):
        return {'configured':False,'environment':'unconfigured','production_supported':True,'production_access':'read-only',
                'next_step':'Run freefinance-setup --production-read-only for the real tenant. Enter credentials in its hidden prompts.'}

@mcp.tool(annotations=read)
def freefinance_reference_data(resource: str, parent_id: str | None = None) -> dict:
    """Read confirmed supplier/account/payment-account/tax IDs or DMS folders. Resources: suppliers, accounts, payment_accounts, tax_classes, tax_entries (parent tax-class ID), tax_rates, dms_root, dms_folders (parent folder ID)."""
    return {'result':service().reference_data(resource,parent_id)}

@mcp.tool(annotations=read)
def freefinance_search_invoices(search_text: str, from_date: str, to_date: str) -> dict:
    """Find existing incoming invoices, fully paginated, in an explicit ISO date interval."""
    return {'invoices':service().search_invoices(search_text,from_date,to_date)}

@mcp.tool(annotations=read)
def freefinance_read_invoice(invoice_id: str) -> dict:
    """Read invoice details, totals, currency, open balance and available changes."""
    return service().read_invoice(invoice_id)

@mcp.tool(annotations=prepare)
def freefinance_prepare_supplier(company_name: str, source_ref: str) -> dict:
    """Prepare a company supplier from its evidenced legal name and source. Execution creates and verifies the master record."""
    return service().prepare_supplier(company_name, source_ref)

@mcp.tool(annotations=prepare)
def freefinance_prepare_document(pdf_path: str, description: str, source_ref: str, document_date: str | None = None) -> dict:
    """Prepare an archive-only PDF upload in the allowed inbox; no remote write. Production archive plans require an evidenced 2026 document_date. PDF <=2 MB. source_ref identifies original email/Drive document. No expense booking."""
    return service().prepare_document(pdf_path,description,source_ref,document_date)

@mcp.tool(annotations=prepare)
def freefinance_prepare_invoice(pdf_path: str, payload: dict, evidence: dict) -> dict:
    """Validate a local incoming-invoice plan against official V2 schema, without network writes. Payload requires supplier ID, invoice_reference/date, currency, total and lines with confirmed account/taxes IDs. Evidence requires invoice_source, account_tax_mapping_source, business_expense=true; non-EUR needs fx_rate_source. No paid_date fields; use a separate payment plan. This is not a FreeFinance draft."""
    return service().prepare_invoice(pdf_path,payload,evidence)

@mcp.tool(annotations=prepare)
def freefinance_prepare_payment(invoice_id: str, payload: dict, evidence: dict) -> dict:
    """Prepare recording an already-observed payment, not a transfer. Payload: payment_account, payment_amount, payment_date, payment_type=PAYMENT. Evidence requires statement_source and stable bank_transaction_id. No write-offs/offsets. FX needs currency_rate and fx_rate_source."""
    return service().prepare_payment(invoice_id,payload,evidence)

@mcp.tool(annotations=write)
def freefinance_execute_plan(plan_id: str) -> dict:
    """Submit a reviewed plan to the configured tenant and read it back. Production requires the 2026 parallel mode. Repeating a completed plan reuses results; an uncertain submission blocks replay. Never use to initiate a bank transfer."""
    return service().execute(plan_id)

@mcp.tool(annotations=read)
def freefinance_operation_history() -> dict:
    """Read the last 50 local operations and retained remote IDs, including uncertain submissions. Never reset a pending operation to force a retry."""
    return {'operations':service().state.history()}

def main():
    mcp.run(transport='stdio')

if __name__=='__main__':
    main()
