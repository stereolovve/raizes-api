from django.db import transaction

from raizes.domain.enums import FinalidadeConsentimento, Perfil, TipoMovimentoFidelidade
from raizes.domain.excecoes import PermissaoNegada, RegraNegocio, ValidacaoErro
from raizes.domain.regras import calcular_pontos_ganhos
from raizes.infrastructure.models import Consentimento, ContaFidelidade, MovimentoFidelidade

from . import auditoria, contexto
from .auditoria import Acao

VERSAO_TERMO_FIDELIDADE = "1.0"
T = TipoMovimentoFidelidade


def conta_ativa(cliente):
    if cliente is None:
        return None
    return ContaFidelidade.objects.filter(cliente=cliente, ativa=True).first()


def aderir(cliente, versao_termo=VERSAO_TERMO_FIDELIDADE, canal=""):
    if cliente.perfil != Perfil.CLIENTE.value:
        raise PermissaoNegada("Somente clientes podem aderir ao programa de fidelidade.")
    with transaction.atomic():
        conta, criada = ContaFidelidade.objects.select_for_update().get_or_create(cliente=cliente)
        if not criada and conta.ativa:
            raise RegraNegocio("Você já participa do programa de fidelidade.", codigo="FIDELIDADE_JA_ATIVA")
        conta.ativa = True
        conta.save(update_fields=["ativa"])
        Consentimento.objects.create(usuario=cliente, finalidade=FinalidadeConsentimento.FIDELIDADE.value,
                                     concedido=True, versao_termo=versao_termo, canal=canal, ip=contexto.ip())
        auditoria.registrar(Acao.CONSENTIMENTO_CONCEDIDO, cliente, "Consentimento", cliente.pk,
                            finalidade="FIDELIDADE", versaoTermo=versao_termo)
    return conta


def revogar(cliente):
    with transaction.atomic():
        conta = ContaFidelidade.objects.select_for_update().filter(cliente=cliente, ativa=True).first()
        if not conta:
            raise RegraNegocio("Você não participa do programa de fidelidade.", codigo="FIDELIDADE_INATIVA")
        conta.ativa = False
        conta.save(update_fields=["ativa"])
        Consentimento.objects.create(usuario=cliente, finalidade=FinalidadeConsentimento.FIDELIDADE.value,
                                     concedido=False, versao_termo=VERSAO_TERMO_FIDELIDADE, ip=contexto.ip())
        auditoria.registrar(Acao.CONSENTIMENTO_REVOGADO, cliente, "Consentimento", cliente.pk,
                            finalidade="FIDELIDADE")


def _movimentar(conta, tipo, pontos, pedido=None):
    if tipo in (T.RESGATE.value, T.ESTORNO_ACUMULO.value):
        conta.saldo_pontos = max(conta.saldo_pontos - pontos, 0)
    else:
        conta.saldo_pontos += pontos
    conta.save(update_fields=["saldo_pontos"])
    MovimentoFidelidade.objects.create(conta=conta, tipo=tipo, pontos=pontos, saldo_apos=conta.saldo_pontos,
                                       pedido=pedido)


def debitar_resgate(cliente, pontos, pedido):
    conta = ContaFidelidade.objects.select_for_update().get(cliente=cliente, ativa=True)
    _movimentar(conta, T.RESGATE.value, pontos, pedido)


def conta_para_resgate(cliente):
    if cliente is None:
        raise ValidacaoErro("Resgate de pontos exige cliente identificado.", codigo="FIDELIDADE_SEM_ADESAO",
                            details=[{"field": "pontosResgatar", "issue": "cliente não identificado"}])
    conta = ContaFidelidade.objects.select_for_update().filter(cliente=cliente, ativa=True).first()
    if not conta:
        raise ValidacaoErro("O cliente não aderiu ao programa de fidelidade.", codigo="FIDELIDADE_SEM_ADESAO",
                            details=[{"field": "pontosResgatar", "issue": "sem consentimento/adesão"}])
    return conta


def acumular_por_pedido(pedido):
    conta = ContaFidelidade.objects.select_for_update().filter(cliente_id=pedido.cliente_id, ativa=True).first()
    if not conta:
        return 0
    pontos = calcular_pontos_ganhos(pedido.total)
    if pontos:
        _movimentar(conta, T.ACUMULO.value, pontos, pedido)
    return pontos


def estornar_por_cancelamento(pedido):
    conta = ContaFidelidade.objects.select_for_update().filter(cliente_id=pedido.cliente_id).first()
    if not conta:
        return
    if pedido.pontos_resgatados:
        _movimentar(conta, T.ESTORNO_RESGATE.value, pedido.pontos_resgatados, pedido)
    acumulado = MovimentoFidelidade.objects.filter(conta=conta, pedido=pedido, tipo=T.ACUMULO.value).first()
    if acumulado:
        _movimentar(conta, T.ESTORNO_ACUMULO.value, acumulado.pontos, pedido)
