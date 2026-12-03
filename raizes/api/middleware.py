import re
import uuid

from raizes.application import contexto

_ID_VALIDO = re.compile(r"^[A-Za-z0-9\-]{8,40}$")


class RequestIdMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        recebido = request.headers.get("X-Request-Id", "")
        request_id = recebido if _ID_VALIDO.match(recebido) else str(uuid.uuid4())
        request.request_id = request_id
        encaminhado = request.META.get("HTTP_X_FORWARDED_FOR", "")
        ip = encaminhado.split(",")[0].strip() if encaminhado else request.META.get("REMOTE_ADDR")
        contexto.definir(request_id, ip)
        response = self.get_response(request)
        response["X-Request-Id"] = request_id
        return response
