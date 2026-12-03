import logging

from django.conf import settings
from django.db import IntegrityError, transaction

from raizes.domain.enums import Perfil, StatusPagamento, StatusPedido
from raizes.domain.excecoes import (GatewayIndisponivel, PagamentoRecusado, PermissaoNegada, RegraNegocio,
                                    ValidacaoErro)
from raizes.infrastructure.gateways.pagamento_mock import GatewayTimeout, PagamentoMockGateway
from raizes.infrastructure.models import Pagamento, Pedido

from . import auditoria, escopo, pedidos
from .auditoria import Acao

log = logging.getLogger("raizes.pagamentos")
SP = StatusPagamento
gateway = PagamentoMockGateway()
TENTATIVAS_GATEWAY = 2
PERFIS_QUE_PAGAM = {Perfil.CLIENTE.value, Perfil.ATENDENTE.value, Perfil.GERENTE.value, Perfil.ADMIN.value}


class Resultado:
    def __init__(self, pagamento, reaproveitado=False):
        self.pagamento = pagamento
        self.reaproveitado = reaproveitado


def _erro_para(pagamento):
    detalhes = [{"field": "pagamentoId", "issue": str(pagamento.pk)},
                {"field": "pedidoStatus", "issue": pagamento.pedido.status}]
    if pagamento.status == SP.RECUSADO.value:
        return PagamentoRecusado(
            f"Pagamento recusado pelo gateway ({pagamento.motivo}). O pedido continua aguardando pagamento; "
            "tente outra forma de pagamento com uma nova Idempotency-Key.",
            details=detalhes + [{"field": "motivo", "issue": pagamento.motivo}])
    return GatewayIndisponivel(
        "O serviço de pagamento não respondeu. Nenhuma cobrança foi confirmada; "
        "repita a requisição com a mesma Idempotency-Key.", details=detalhes)


def solicitar(usuario, pedido_id, chave, forma=None, simular=None):
    if usuario.perfil not in PERFIS_QUE_PAGAM:
        raise PermissaoNegada(f"O perfil {usuario.perfil} não pode solicitar pagamentos.")
    if not chave or len(chave) < 8 or len(chave) > 64:
        raise ValidacaoErro("Envie o cabeçalho Idempotency-Key (8 a 64 caracteres).",
                            codigo="IDEMPOTENCY_KEY_OBRIGATORIA",
                            details=[{"field": "Idempotency-Key", "issue": "obrigatório; use um UUID por tentativa"}])
    if simular and not settings.PAGAMENTO_MOCK_PERMITE_SIMULACAO:
        raise ValidacaoErro("Simulação de resultado desabilitada neste ambiente.",
                            details=[{"field": "simularResultado", "issue": "não permitido"}])

    pedido = escopo.obter_pedido_visivel(usuario, pedido_id)

    existente = Pagamento.objects.select_related("pedido").filter(chave_idempotencia=chave).first()
    if existente:
        if existente.pedido_id != pedido.pk:
            raise RegraNegocio("Esta Idempotency-Key já foi usada para outro pedido.",
                               codigo="IDEMPOTENCY_KEY_REUTILIZADA")
        if existente.status in (SP.APROVADO.value, SP.ESTORNADO.value):
            return Resultado(existente, reaproveitado=True)
        if existente.status == SP.RECUSADO.value:
            raise _erro_para(existente)
        pagamento = existente  # PENDENTE/ERRO_GATEWAY: reprocessa
    else:
        pagamento = None

    if pedido.status == StatusPedido.PAGO.value or pedido.pagamentos.filter(status=SP.APROVADO.value).exists():
        raise RegraNegocio("Este pedido já está pago.", codigo="PEDIDO_JA_PAGO")
    if pedido.status != StatusPedido.AGUARDANDO_PAGAMENTO.value:
        raise RegraNegocio(f"Pedido com status {pedido.status} não aceita pagamento.",
                           codigo="PEDIDO_NAO_AGUARDA_PAGAMENTO")

    # 1. registra a tentativa antes de chamar o gateway
    if pagamento is None:
        try:
            with transaction.atomic():
                pagamento = Pagamento.objects.create(
                    pedido=pedido, chave_idempotencia=chave, forma_pagamento=forma or pedido.forma_pagamento,
                    valor=pedido.total, solicitado_por=usuario)
        except IntegrityError:
            return solicitar(usuario, pedido_id, chave, forma, simular)

    # 2. chamada externa fora de transação
    resposta = None
    for _ in range(TENTATIVAS_GATEWAY):
        pagamento.tentativas_gateway += 1
        try:
            resposta = gateway.cobrar(referencia=f"PED-{pedido.pk}-PAG-{pagamento.pk}", valor=pagamento.valor,
                                      forma=pagamento.forma_pagamento, simular=simular)
            break
        except GatewayTimeout as exc:
            log.warning("timeout no gateway pagamento=%s tentativa=%s: %s", pagamento.pk,
                        pagamento.tentativas_gateway, exc)

    # 3. aplica o resultado
    estornado_por_conflito = False
    with transaction.atomic():
        pedido = Pedido.objects.select_for_update().get(pk=pedido.pk)
        if resposta is None:
            pagamento.status = SP.ERRO_GATEWAY.value
            pagamento.motivo = "Gateway indisponível (timeout)"
            pagamento.resposta_gateway = {"erro": "TIMEOUT", "tentativas": pagamento.tentativas_gateway}
            pagamento.save()
            auditoria.registrar(Acao.PAGAMENTO_ERRO_GATEWAY, usuario, "Pagamento", pagamento.pk,
                                unidade=pedido.unidade, pedidoId=pedido.pk)
        elif resposta.status == "RECUSADO":
            pagamento.status = SP.RECUSADO.value
            pagamento.motivo = resposta.codigo_motivo
            pagamento.resposta_gateway = resposta.payload
            pagamento.save()
            auditoria.registrar(Acao.PAGAMENTO_RECUSADO, usuario, "Pagamento", pagamento.pk,
                                unidade=pedido.unidade, pedidoId=pedido.pk, motivo=resposta.codigo_motivo)
        else:
            pagamento.transacao_externa_id = resposta.transacao_id
            pagamento.resposta_gateway = resposta.payload
            if pedido.status != StatusPedido.AGUARDANDO_PAGAMENTO.value:
                # pedido expirou/foi cancelado enquanto o gateway respondia
                pagamento.status = SP.ESTORNADO.value
                pagamento.motivo = "Pedido não aguardava mais pagamento; valor estornado"
                pagamento.save()
                auditoria.registrar(Acao.PAGAMENTO_APROVADO, usuario, "Pagamento", pagamento.pk,
                                    unidade=pedido.unidade, pedidoId=pedido.pk, estornoAutomatico=True)
                estornado_por_conflito = True
            else:
                pagamento.status = SP.APROVADO.value
                pagamento.motivo = ""
                pagamento.save()
                pontos = pedidos.marcar_pago(pedido, usuario)
                auditoria.registrar(Acao.PAGAMENTO_APROVADO, usuario, "Pagamento", pagamento.pk,
                                    unidade=pedido.unidade, pedidoId=pedido.pk, valor=str(pagamento.valor),
                                    transacao=resposta.transacao_id, pontosAcumulados=pontos)
    if estornado_por_conflito:
        raise RegraNegocio("O pedido foi cancelado antes da confirmação; o pagamento foi estornado.",
                           codigo="PEDIDO_NAO_AGUARDA_PAGAMENTO")
    pagamento.pedido = pedido
    if pagamento.status != SP.APROVADO.value:
        raise _erro_para(pagamento)
    return Resultado(pagamento)
