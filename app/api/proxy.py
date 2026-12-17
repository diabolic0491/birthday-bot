"""Accept only the single client IP asserted by the private Mini App web proxy."""
from hmac import compare_digest
from ipaddress import ip_address
import re


def client_ip(request, secret):
    peer = request.client.host if request.client else 'unknown'
    if not secret:
        return peer
    keys = request.headers.getlist('x-birthdai-proxy-key')
    addresses = request.headers.getlist('x-birthdai-client-ip')
    if (len(keys) != 1 or len(addresses) != 1 or not re.fullmatch('[a-f0-9]{64}', keys[0])
            or not compare_digest(secret, keys[0])):
        return peer
    address = addresses[0]
    if len(address) > 45 or '%' in address:
        return peer
    try:
        normalized = ip_address(address)
        return str(getattr(normalized, 'ipv4_mapped', None) or normalized)
    except ValueError:
        return peer
