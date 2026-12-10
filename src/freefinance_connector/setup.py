"""Interactive local setup. Secret values never appear in command arguments or stdout."""
import argparse
import getpass
import json
import os
from pathlib import Path
import sys
import tempfile
from .api import Api
from .config import Config, config_path, DEMO_URL, PRODUCTION_URL


def main():
    parser = argparse.ArgumentParser(description='Configure a FreeFinance Technical User in macOS Keychain.')
    parser.add_argument('--config', type=Path, default=config_path())
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--production-read-only', action='store_true', help='Connect to the real Austrian tenant for read-only feasibility checks.')
    mode.add_argument('--enable-demo-writes', action='store_true', help='Allow submitting prepared records to the DEMO tenant only.')
    mode.add_argument('--enable-2026-parallel', action='store_true',
                      help='Enable parallel 2026 books using the already confirmed production tenant and Keychain entry.')
    parser.add_argument('--dms-folder', help='Existing production DMS destination ID for the parallel run.')
    args = parser.parse_args()
    if args.dms_folder and not args.enable_2026_parallel:
        parser.error('--dms-folder requires --enable-2026-parallel')
    if args.enable_2026_parallel:
        path = args.config.resolve()
        data = json.loads(path.read_text())
        if data.get('base_url') != PRODUCTION_URL:
            raise SystemExit('Configure and verify the production tenant first with --production-read-only.')
        config = Config(str(data['client_id']), Path(data['document_root']), Path(data['state_path']),
                        data.get('folder_id', ''), base_url=PRODUCTION_URL)
        api = Api(config)
        try:
            client = api.request('GET', api.path(''))
            if str(client.get('id')) != config.client_id:
                raise SystemExit('Tenant verification failed.')
            if args.dms_folder:
                from .service import segment
                folder = api.request('GET', api.path('/doc/providers/DMS/folders/' + segment(args.dms_folder)))
                if folder.get('key', {}).get('provider_id') != args.dms_folder:
                    raise SystemExit('DMS folder verification failed.')
                data['folder_id'] = args.dms_folder
        finally:
            api.http.close()
        data.update(writes_enabled=True, parallel_year=2026)
        save_config(path, data)
        print(f"2026 parallel mode enabled for {client['display_name']} ({config.client_id}).")
        return
    if sys.platform != 'darwin' or not sys.stdin.isatty():
        raise SystemExit('Run this setup interactively in a macOS terminal; credentials are entered privately.')
    from keyring.backends.macOS import Keyring
    os.umask(0o077)
    path = args.config.resolve()
    production = args.production_read_only
    print('FreeFinance production setup (read-only).' if production else 'FreeFinance DEMO setup.')
    print('Enter the Technical User credentials for the selected environment.')
    tenant = input('Numerical bookkeeping client / Mandant ID: ').strip()
    oauth_id = getpass.getpass('Technical User API client ID (hidden): ').strip()
    secret = getpass.getpass('Technical User client secret (hidden): ').strip()
    folder = '' if production else input('Existing DMS destination folder ID (blank allows read-only setup): ').strip()
    if not oauth_id or not secret:
        raise SystemExit('Both Technical User credentials are required; nothing saved.')
    data_dir = path.parent / 'production' / tenant if production and tenant.isdecimal() else path.parent
    inbox = data_dir / 'inbox'
    config = Config(tenant, inbox, data_dir / 'history.sqlite3', folder,
                    args.enable_demo_writes, PRODUCTION_URL if production else DEMO_URL)
    if production:
        api = Api(config, lambda: (oauth_id, secret))
        try:
            client = api.request('GET', api.path(''))
        finally:
            api.http.close()
        if str(client.get('id')) != tenant or not client.get('display_name'):
            raise SystemExit('FreeFinance did not confirm the requested tenant. Setup canceled.')
        print(f"FreeFinance tenant: {client['display_name']} (ID {tenant})")
        if input('Activate this tenant for read-only access? [y/N] ').strip().lower() != 'y':
            return
    if config.writes_enabled and not folder:
        raise SystemExit('A DMS folder ID is required before enabling demo writes; nothing saved.')
    # Only the Keychain stores the secret pair. No dotenv file or secret configuration field.
    Keyring().set_password(*config.keychain_entry,
                           json.dumps({'client_id': oauth_id, 'client_secret': secret}))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    inbox.mkdir(parents=True, exist_ok=True, mode=0o700)
    save_config(path, {'base_url': config.base_url, 'client_id': config.client_id,
                       'document_root': str(config.document_root), 'state_path': str(config.state_path),
                       'folder_id': folder, 'writes_enabled': config.writes_enabled})
    print('Credentials saved in macOS Keychain. Non-secret configuration saved locally.')
    print('Production read-only mode enabled.' if production else f'Demo writes enabled: {config.writes_enabled}')

def save_config(path, data):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as pending:
        json.dump(data, pending, indent=2)
        pending.write('\n')
    os.replace(pending.name, path)

if __name__ == '__main__':
    main()
