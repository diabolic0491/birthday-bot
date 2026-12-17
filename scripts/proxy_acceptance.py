"""CI-only loopback check of the actual inner Nginx and API with synthetic clients."""
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

EDGE_KEY = '0123456789abcdef' * 4
URL = 'http://127.0.0.1:18794/api/v1/auth/telegram'


def request(client, key=EDGE_KEY):
    query = Request(URL, data=b'{"init_data":"synthetic"}', headers={
        'Content-Type': 'application/json',
        'X-BirthDAI-Edge-Key': key,
        'X-BirthDAI-Edge-IP': client,
    })
    try:
        with urlopen(query, timeout=15) as result:
            return result.status
    except HTTPError as result:
        return result.code


def main():
    with ThreadPoolExecutor(max_workers=12) as executor:
        statuses = list(executor.map(request, ['192.0.2.10'] * 80))
    assert 429 in statuses and set(statuses) <= {401, 429}, statuses
    assert request('192.0.2.11') == 401, 'Independent edge clients must have independent limits'
    with ThreadPoolExecutor(max_workers=12) as executor:
        statuses = list(executor.map(lambda i: request(f'198.51.100.{i}', 'bad'), range(1, 81)))
    assert 429 in statuses and set(statuses) <= {401, 429}, statuses
    print('Trusted clients isolated. Untrusted claimed addresses share the immediate-peer limit.')


if __name__ == '__main__':
    main()
