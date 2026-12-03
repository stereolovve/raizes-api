import logging

from raizes.infrastructure.models import LogAuditoria

from . import contexto

log = logging.getLogger("raizes.auditoria")


class Acao:
    LOGIN_SUCESSO = "LOGIN_SUCESSO"
    LOGIN_FALHA = "LOGIN_FALHA"
    LOGOUT = "LOGOUT"
    USUARIO_CRIADO = "USUARIO_CRIADO"
    PEDIDO_CRIADO = "PEDIDO_CRIADO"
    PEDIDO_STATUS_ALTERADO = "PEDIDO_STATUS_ALTERADO"
    PEDIDO_CANCELADO = "PEDIDO_CANCELADO"
    PAGAMENTO_APROVADO = "PAGAMENTO_APROVADO"
    PAGAMENTO_RECUSADO = "PAGAMENTO_RECUSADO"
    PAGAMENTO_ERRO_GATEWAY = "PAGAMENTO_ERRO_GATEWAY"
    ESTOQUE_MOVIMENTADO = "ESTOQUE_MOVIMENTADO"
    CARDAPIO_ALTERADO = "CARDAPIO_ALTERADO"
    PROMOCAO_CRIADA = "PROMOCAO_CRIADA"
    CONSENTIMENTO_CONCEDIDO = "CONSENTIMENTO_CONCEDIDO"
    CONSENTIMENTO_REVOGADO = "CONSENTIMENTO_REVOGADO"
    DADOS_PESSOAIS_EXPORTADOS = "DADOS_PESSOAIS_EXPORTADOS"
    DADOS_PESSOAIS_CONSULTADOS = "DADOS_PESSOAIS_CONSULTADOS"
    CONTA_ANONIMIZADA = "CONTA_ANONIMIZADA"


def registrar(acao, usuario=None, entidade="", entidade_id="", unidade=None, **detalhes):
    registro = LogAuditoria.objects.create(
        usuario=usuario if (usuario is not None and getattr(usuario, "pk", None)) else None,
        perfil=getattr(usuario, "perfil", "") or "",
        unidade=unidade,
        acao=acao,
        entidade=entidade,
        entidade_id=str(entidade_id or ""),
        detalhes=detalhes,
        ip=contexto.ip(),
        request_id=contexto.request_id(),
    )
    log.info("auditoria acao=%s entidade=%s id=%s usuario=%s requestId=%s", acao, entidade, entidade_id,
             getattr(usuario, "pk", None), contexto.request_id())
    return registro
