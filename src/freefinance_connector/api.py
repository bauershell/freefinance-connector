import time
from urllib.parse import quote
import httpx
from .config import credentials


class ApiError(RuntimeError):
    pass


class Api:
    def __init__(self, config, credential_reader=None, transport=None):
        self.config = config
        self.credential_reader = credential_reader or (lambda: credentials(config))
        self.http = httpx.Client(timeout=30, follow_redirects=False, trust_env=False,
                                 transport=transport)
        self.token = None
        self.expires = 0

    def _json(self, response):
        # Never echo provider bodies: they can contain invoices, authorization headers, or tokens.
        if not 200 <= response.status_code < 300:
            raise ApiError(f'FreeFinance returned HTTP {response.status_code}; no write was retried.')
        try:
            return response.json() if response.content else {}
        except ValueError:
            raise ApiError('FreeFinance returned an unexpected response; verify the remote operation before retrying.') from None

    def _authenticate(self):
        info = self._json(self.http.get(self.config.base_url + '/auth/issuer'))
        issuer = info.get('url', '')
        realm = 'at' if self.config.production else 'demo'
        expected = f'https://accounts.freefinance.at/auth/realms/{realm}'
        if issuer not in (expected, expected + '/'):
            raise ApiError('Refusing credentials: issuer does not match the configured FreeFinance environment.')
        client_id, secret = self.credential_reader()
        result = self._json(self.http.post(issuer.rstrip('/') + '/protocol/openid-connect/token',
                                         data={'grant_type': 'client_credentials',
                                               'client_id': client_id, 'client_secret': secret}))
        self.token = result['access_token']
        self.expires = time.monotonic() + max(0, int(result['expires_in']) - 30)

    def request(self, method, path, payload=None, params=None):
        if not path.startswith('/') or '..' in path or '://' in path:
            raise ValueError('Invalid API path.')
        if self.config.production and method != 'GET' and (
            method != 'POST' or not self.config.writes_enabled or self.config.parallel_year != 2026
        ):
            raise ValueError('Production access is read-only.')
        if method != 'GET' and not self.config.writes_enabled:
            raise ValueError('Demo writes are disabled. Enable them through the local setup command.')
        if not self.token or time.monotonic() >= self.expires:
            self._authenticate()
        try:
            response = self.http.request(method, self.config.base_url + path,
                                         headers={'Authorization': 'Bearer ' + self.token},
                                         json=payload, params=params)
        except httpx.HTTPError:
            raise ApiError('FreeFinance connection failed. A submitted write may have completed; do not automatically resubmit.') from None
        return self._json(response)

    def path(self, suffix):
        return '/clients/' + quote(self.config.client_id, safe='') + suffix

    def all(self, path, params=None):
        items = []
        for _ in range(1000):
            result = self.request('GET', path, params={**(params or {}), 'limit': 100, 'offset': len(items)})
            content = result.get('content')
            if not isinstance(content, list):
                raise ApiError('Unexpected paginated response.')
            items.extend(content)
            total = result.get('total_count')
            if total is not None and len(items) >= total:
                return items
            if not content:
                if total is not None and len(items) < total:
                    raise ApiError('Incomplete FreeFinance result set.')
                return items
        raise ApiError('Pagination limit reached; duplicate check is incomplete. No write should proceed.')
