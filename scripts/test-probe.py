import ipaddress
import socket

try:
    addresses = socket.getaddrinfo('ai-proxy.vk.team', 443, type=socket.SOCK_STREAM)
except OSError as exc:
    print('DNS_ERROR', type(exc).__name__, str(exc), flush=True)
    raise SystemExit(0)
for family, typ, proto, _, sockaddr in addresses:
    addr = ipaddress.ip_address(sockaddr[0])
    print('ADDRESS', 'ipv4' if family == socket.AF_INET else 'ipv6', 'global', addr.is_global, 'private', addr.is_private, flush=True)
    try:
        with socket.socket(family, typ, proto) as conn:
            conn.settimeout(8)
            conn.connect(sockaddr)
            print('TCP_RESULT', 'connected', flush=True)
    except OSError as exc:
        print('TCP_RESULT', type(exc).__name__, 'errno', exc.errno, flush=True)
