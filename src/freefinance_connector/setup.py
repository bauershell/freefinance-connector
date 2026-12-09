"""Interactive local setup. Secret values never appear in command arguments or stdout."""
import argparse
import getpass
import json
import os
from pathlib import Path
import sys
from .config import Config, DEFAULT_CONFIG, SERVICE, KEYCHAIN_ACCOUNT


def main():
    parser = argparse.ArgumentParser(description='Configure a FreeFinance DEMO Technical User in macOS Keychain.')
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    parser.add_argument('--enable-demo-writes', action='store_true', help='Allow submitting prepared records to the DEMO tenant only.')
    args = parser.parse_args()
    if sys.platform != 'darwin' or not sys.stdin.isatty():
        raise SystemExit('Run this setup interactively in a macOS terminal; credentials are entered privately.')
    from keyring.backends.macOS import Keyring
    os.umask(0o077)
    path = args.config.resolve()
    print('FreeFinance DEMO setup. Use credentials from demo.freefinance.at, not production.')
    tenant = input('Numerical bookkeeping client / Mandant ID: ').strip()
    oauth_id = getpass.getpass('Technical User API client ID (hidden): ').strip()
    secret = getpass.getpass('Technical User client secret (hidden): ').strip()
    folder = input('Existing DMS destination folder ID (blank allows read-only setup): ').strip()
    if not oauth_id or not secret:
        raise SystemExit('Both Technical User credentials are required; nothing saved.')
    inbox = path.parent / 'inbox'
    config = Config(tenant, inbox, path.parent / 'history.sqlite3', folder,
                    args.enable_demo_writes)
    if config.writes_enabled and not folder:
        raise SystemExit('A DMS folder ID is required before enabling demo writes; nothing saved.')
    # Only the Keychain stores the secret pair. No dotenv file or secret configuration field.
    Keyring().set_password(SERVICE, KEYCHAIN_ACCOUNT,
                           json.dumps({'client_id': oauth_id, 'client_secret': secret}))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    inbox.mkdir(exist_ok=True, mode=0o700)
    path.write_text(json.dumps({'client_id': config.client_id,
                               'document_root': str(config.document_root),
                               'state_path': str(config.state_path),
                               'folder_id': folder,
                               'writes_enabled': config.writes_enabled}, indent=2) + '\n')
    path.chmod(0o600)
    print('Credentials saved in macOS Keychain. Non-secret configuration saved locally.')
    print('Demo writes: ' + ('enabled' if config.writes_enabled else 'disabled'))

if __name__ == '__main__':
    main()
