import logging
from datetime import datetime
from datetime import timezone as dt_timezone

from django.http import Http404, JsonResponse
from rest_framework import exceptions as drf
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_handler
from rest_framework_simplejwt.exceptions import InvalidToken

from raizes.domain.excecoes import ErroDominio

log = logging.getLogger("raizes.api")

MENSAGENS = {
    "NAO_AUTENTICADO": "Autenticação necessária. Envie o cabeçalho Authorization: Bearer <token>.",
    "TOKEN_INVALIDO": "Token inválido ou expirado. Faça login novamente.",
    "SEM_PERMISSAO": "Seu perfil não tem permissão para esta operação.",
    "NAO_ENCONTRADO": "Recurso não encontrado.",
    "METODO_NAO_PERMITIDO": "Método HTTP não permitido nesta rota.",
    "JSON_INVALIDO": "Corpo da requisição não é um JSON válido.",
    "MUITAS_REQUISICOES": "Muitas tentativas. Aguarde e tente novamente.",
    "TIPO_DE_CONTEUDO_NAO_SUPORTADO": "Envie o corpo como application/json.",
    "ERRO_INTERNO": "Erro interno inesperado. Informe o requestId ao suporte.",
}


def corpo_erro(codigo, mensagem, path, request_id="", details=None):
    return {
        "error": codigo,
        "message": mensagem,
        "details": details or [],
        "timestamp": datetime.now(dt_timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "path": path,
        "requestId": request_id,
    }


def _achatar(erros, prefixo=""):
    saida = []
    if isinstance(erros, dict):
        for campo, valor in erros.items():
            if isinstance(campo, int) or str(campo).isdigit():
                saida += _achatar(valor, f"{prefixo}[{campo}]")
                continue
            nome = campo if campo != "non_field_errors" else ""
            caminho = f"{prefixo}.{nome}" if prefixo and nome else (prefixo or nome)
            saida += _achatar(valor, caminho)
    elif isinstance(erros, list):
        for i, valor in enumerate(erros):
            if isinstance(valor, (dict, list)):
                saida += _achatar(valor, f"{prefixo}[{i}]")
            else:
                saida.append({"field": prefixo or "body", "issue": str(valor)})
    else:
        saida.append({"field": prefixo or "body", "issue": str(erros)})
    return saida


def tratador_de_excecoes(exc, context):
    request = context.get("request")
    path = request.path if request else ""
    rid = getattr(request, "request_id", "") if request else ""

    if isinstance(exc, ErroDominio):
        return Response(corpo_erro(exc.codigo, exc.mensagem, path, rid, exc.details), status=exc.status_http)

    if isinstance(exc, Http404):
        exc = drf.NotFound()

    if isinstance(exc, drf.ValidationError):
        return Response(corpo_erro("VALIDACAO", "Dados inválidos na requisição.", path, rid, _achatar(exc.detail)),
                        status=422)

    mapa = {
        drf.ParseError: ("JSON_INVALIDO", 400),
        drf.UnsupportedMediaType: ("TIPO_DE_CONTEUDO_NAO_SUPORTADO", 415),
        InvalidToken: ("TOKEN_INVALIDO", 401),
        drf.NotAuthenticated: ("NAO_AUTENTICADO", 401),
        drf.AuthenticationFailed: ("TOKEN_INVALIDO", 401),
        drf.PermissionDenied: ("SEM_PERMISSAO", 403),
        drf.NotFound: ("NAO_ENCONTRADO", 404),
        drf.MethodNotAllowed: ("METODO_NAO_PERMITIDO", 405),
        drf.Throttled: ("MUITAS_REQUISICOES", 429),
    }
    for tipo, (codigo, status_http) in mapa.items():
        if isinstance(exc, tipo):
            resposta = drf_handler(exc, context)
            mensagem = MENSAGENS[codigo]
            if codigo == "SEM_PERMISSAO" and getattr(exc, "detail", None) and \
                    str(exc.detail) != str(drf.PermissionDenied.default_detail):
                mensagem = str(exc.detail)
            corpo = corpo_erro(codigo, mensagem, path, rid)
            r = Response(corpo, status=status_http)
            if resposta is not None:
                for h in ("WWW-Authenticate", "Retry-After", "Allow"):
                    if h in resposta:
                        r[h] = resposta[h]
            return r

    log.exception("Erro não tratado requestId=%s path=%s", rid, path)
    return Response(corpo_erro("ERRO_INTERNO", MENSAGENS["ERRO_INTERNO"], path, rid), status=500)


# erros que acontecem fora do DRF (rota inexistente, 500)
def handler404(request, exception=None):
    return JsonResponse(corpo_erro("NAO_ENCONTRADO", "Rota não encontrada.", request.path,
                                   getattr(request, "request_id", "")), status=404,
                        json_dumps_params={"ensure_ascii": False})


def handler500(request):
    return JsonResponse(corpo_erro("ERRO_INTERNO", MENSAGENS["ERRO_INTERNO"], request.path,
                                   getattr(request, "request_id", "")), status=500,
                        json_dumps_params={"ensure_ascii": False})
