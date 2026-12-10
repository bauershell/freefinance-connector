from dataclasses import dataclass
import json
import os
from pathlib import Path

DEMO_URL = 'https://demo.freefinance.at/api/2.0'
PRODUCTION_URL = 'https://app.freefinance.at/api/2.0'
SERVICE = 'Brainfarm.FreeFinance.demo'
PRODUCTION_SERVICE = 'Brainfarm.FreeFinance.production'
KEYCHAIN_ACCOUNT = 'technical-user'
DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / 'local' / 'config.json'

def config_path():
    return Path(os.environ.get('FREEFINANCE_CONFIG', DEFAULT_CONFIG)).expanduser().resolve()


@dataclass(frozen=True)
class Config:
    client_id: str
    document_root: Path
    state_path: Path
    folder_id: str = ''
    writes_enabled: bool = False
    base_url: str = DEMO_URL
    parallel_year: int | None = None

    @property
    def production(self):
        return self.base_url == PRODUCTION_URL

    @property
    def keychain_entry(self):
        if self.production:
            return PRODUCTION_SERVICE, self.client_id
        return SERVICE, KEYCHAIN_ACCOUNT

    def __post_init__(self):
        if self.base_url not in (DEMO_URL, PRODUCTION_URL):
            raise ValueError('Use only a supported FreeFinance API endpoint.')
        if self.parallel_year is not None and (not self.production or self.parallel_year != 2026):
            raise ValueError('The production parallel run is configured for 2026.')
        if self.production and self.writes_enabled and self.parallel_year != 2026:
            raise ValueError('Production access is read-only.')
        if not self.client_id or '/' in self.client_id:
            raise ValueError('Set the numerical bookkeeping client ID, not the OAuth client ID.')
        if not self.client_id.isdecimal():
            raise ValueError('Bookkeeping client ID must be numerical.')

    @classmethod
    def load(cls):
        path = config_path()
        if not path.exists():
            raise ValueError('Run freefinance-setup first.')
        data = json.loads(path.read_text())
        return cls(client_id=str(data['client_id']),
                   document_root=Path(data['document_root']).resolve(),
                   state_path=Path(data['state_path']).resolve(),
                   folder_id=data.get('folder_id', ''),
                   writes_enabled=data.get('writes_enabled') is True,
                   base_url=data.get('base_url', DEMO_URL), parallel_year=data.get('parallel_year'))


def credentials(config):
    # Explicit macOS backend: never fall back to a plaintext keyring backend.
    from keyring.backends.macOS import Keyring
    value = Keyring().get_password(*config.keychain_entry)
    if not value:
        raise ValueError('FreeFinance credentials are missing from macOS Keychain. Run freefinance-setup.')
    value = json.loads(value)
    return value['client_id'], value['client_secret']
