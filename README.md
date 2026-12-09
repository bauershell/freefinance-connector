# Brainfarm FreeFinance connector

Private local MCP plugin for the daily Brainfarm invoice workflow. This first release supports the **FreeFinance demo environment only**. No real tenant is configured and no real invoices have been submitted. The local MCP server is registered in Codex as `brainfarm_freefinance` and the bookkeeping skill is installed; reload Codex to load them.

## What is built

Nine tools cover configuration status, suppliers/accounts/taxes/folders, invoice lookup, local preparation of document/invoice/payment plans, submission with read-back verification, and local operation history. Suppliers and DMS folders must already exist. Production access, automatic supplier creation, bank-statement import and ledger synchronization inside this connector are outside this first release; the existing Gmail/Drive/Sheets tools continue that part of the routine.

The server uses the official MCP Python SDK maintenance line (`mcp<2`) and the official FreeFinance V2 `2.0.0-beta10` specification saved with the package. It never calls an OpenAI model API and requires no additional OpenAI API key.

## Where credentials are stored

**macOS Keychain**, service `Brainfarm.FreeFinance.demo`, account `technical-user`. The encrypted entry contains the Technical User's OAuth client ID and client secret. They are read directly by the connector and never passed as MCP arguments, returned by tools, saved in source code, or included in the local configuration. Access tokens stay in process memory. There is no plaintext credential fallback. macOS may request Keychain access when the connector first authenticates.

`local/config.json` contains only the numerical bookkeeping client ID, document-inbox path, SQLite history path, DMS folder ID and demo-write setting. It contains no secret. This differs from the OAuth client ID. Configuration/history use restrictive file permissions; `local/` and `.venv/` are ignored by Git and are not part of the plugin archive. The working directory is outside Google Drive.

## Local setup

1. Obtain a FreeFinance **demo** account and create its Technical User under My profile → User & Permission → Connected devices. Do not use production credentials.
2. Run `./.venv/bin/freefinance-setup` in this directory. Enter the two credentials into its hidden terminal prompts. Enter the numerical demo bookkeeping client ID separately. Leave the DMS folder ID blank if it is not yet known.
3. Restart/reconnect the MCP server if configuration changed. Read `dms_root` then `dms_folders` through the reference tool to choose an existing destination folder. Run setup again to set it. The initial configuration disables writes.
4. When ready for a demo integration test, rerun setup with `--enable-demo-writes`. A prepared invoice can book immediately in FreeFinance; preparation itself is entirely local. Changes to configuration require restarting/reconnecting the server.
5. Copy a test PDF into the configured `local/inbox/`. Read live supplier, account and tax-entry IDs, prepare a plan, inspect its preview, then execute it. Read the invoice and operation history afterwards. Repeating the same plan must reuse its original result.

The `.venv` and installed command are ready on this machine. On a fresh machine: create a Python 3.11+ virtual environment, then run `python -m pip install -e .`. The included `mcp.json` is generated for this machine; regenerate it with `python scripts/configure_plugin.py` after moving the project or recreating its environment. It contains local paths, never credentials. Register it as a local stdio MCP server in Codex and install the bundled skill; the host configuration must be reloaded before tools become available.

## Payloads and accounting boundaries

The incoming-invoice tool validates against the bundled OpenAPI schema and requires a supplier ID, original invoice reference/date, currency, total, invoice lines and evidence of the account/tax mapping. Foreign currencies require a positive evidenced historical rate. Missing invoices/tax details remain archive-only or provisional in the existing ledger; the connector will not infer VAT. PDF uploads are capped at 2,000,000 bytes, conservatively within the documented 2 MB limit. Originals keep their filenames in Drive; the FreeFinance copy gets a deterministic file-hash suffix because its DMS requires unique names, with the original filename retained in the description.

Payment tools **record a payment already made**. They do not initiate a bank transfer. Write-offs, credits used as payments, split-transaction allocation and other complex adjustments are intentionally not automated. The same bank transaction ID cannot be reused to record another payment with changed data.

Durable SQLite operations reserve an identity before network writes, retain the remote response before verification and detect concurrent submissions. A repeated completed plan makes no duplicate write. Remote import markers also help detect records if local history is lost. If a POST times out without a response, its operation stays uncertain and blocks automatic replay. Inspect the remote invoice/document and the protected local history; do not delete/reset history to bypass the block. A retained response allows GET-only recovery. Exactly-once delivery across arbitrary network failures is not claimed.

## Tests and current limits

Run `./.venv/bin/python -m unittest discover -s tests -v`. Synthetic tests exercise duplicate prevention, process restart, simultaneous attempts, lost POST responses, GET-only recovery, actual MCP stdio negotiation, path/symlink escape, changed files, upload size, schema/date validation, FX evidence, overpayment rejection and credential issuer validation. The official API's demo issuer is checked before sending Keychain credentials. Redirects are not followed.

**Live integration has not been tested**: it requires your demo credentials, actual account/tax IDs and an existing DMS folder. No production records have been created. The daily automation remains the existing Drive/ledger routine until the demo round-trip succeeds and the connector is explicitly connected.

## Sources

- FreeFinance developer setup: https://www.freefinance.com/developer/
- FreeFinance V2 documentation: https://freefinance-dev.github.io/
- Official schema: https://freefinance-dev.github.io/openapi.json (retrieved 23 October 2026)
- MCP Python SDK: https://py.sdk.modelcontextprotocol.io/v1/
- Codex plugin packaging: https://developers.openai.com/plugins/build/plugins

## Development and installation lifecycle

Source now lives in `/Users/manuel/Workspace/Brainfarm/freefinance-connector`. The connector is a local Python process launched by Codex over stdio; it is not hosted in the cloud. GitHub stores/version-controls the source, but pushing a commit does not deploy or run it. The scheduled bookkeeping run is also currently attached to this local Codex chat.

- Develop in `src/` and `skills/`, run the tests, and commit reviewed source to your repository.
- `.venv/`, `local/`, generated `mcp.json`, secrets and processing history must stay outside Git. `mcp.json` is regenerated for the installation path by `scripts/configure_plugin.py`.
- Python is installed in editable development mode, so source changes are used when the local MCP process restarts. Restart/reconnect the MCP server after code or configuration changes.
- The globally installed skill is a separate copy in `~/.codex/skills/brainfarm-bookkeeping/`; changing the packaged SKILL.md requires reinstalling that copy. Do not expect GitHub pushes to update installed skills.
- Validate API behavior in a demo tenant before enabling a separate production implementation. The current release supports demo only.
- A future hosted worker needs its own scheduler, Google OAuth connections, model API credentials, persistent operation history and secret store. Existing Codex connector sessions are not automatically available to a standalone cloud service.
