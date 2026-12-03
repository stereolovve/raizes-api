from contextvars import ContextVar

_request_id = ContextVar("request_id", default="")
_ip = ContextVar("ip", default=None)


def definir(request_id, ip):
    _request_id.set(request_id)
    _ip.set(ip)


def request_id():
    return _request_id.get()


def ip():
    return _ip.get()
