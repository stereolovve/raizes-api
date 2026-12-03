from collections import OrderedDict
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from raizes.domain.enums import Perfil, StatusPagamento, StatusPedido, TipoMovimentoEstoque
from raizes.domain.excecoes import EstoqueInsuficiente, NaoEncontrado, RegraNegocio, ValidacaoErro
from raizes.domain.regras import calcular_desconto_promocao, dinheiro, validar_canal, validar_resgate, validar_transicao
from raizes.infrastructure.models import (Estoque, HistoricoStatusPedido, ItemCardapio, ItemPedido,
                                          MovimentoEstoque, Pedido, Produto, Promocao, Usuario)

from . import auditoria, escopo, fidelidade
from .auditoria import Acao

S = StatusPedido


def _cliente_do_pedido(usuario, cliente_id):
    if usuario.perfil == Perfil.CLIENTE.value:
        return usuario
    if cliente_id is None:
        return None
    cliente = Usuario.objects.filter(pk=cliente_id, perfil=Perfil.CLIENTE.value, is_active=True).first()
    if not cliente:
        raise NaoEncontrado(f"Cliente {cliente_id} não encontrado.", codigo="CLIENTE_NAO_ENCONTRADO")
    return cliente


def _agrupar_itens(itens):
    agrupados = OrderedDict()
    for indice, item in enumerate(itens):
        pid = item["produtoId"]
        if pid in agrupados:
            agrupados[pid]["quantidade"] += item["quantidade"]
        else:
            agrupados[pid] = {"produtoId": pid, "quantidade": item["quantidade"], "indice": indice}
    return list(agrupados.values())


def _validar_promocao(codigo, unidade, base):
    agora = timezone.now()
    promo = Promocao.objects.filter(codigo__iexact=codigo.strip()).first()
    motivo = None
    if not promo or not promo.ativa:
        motivo = "código inexistente ou inativo"
    elif not (promo.inicio <= agora <= promo.fim):
        motivo = "fora do período de vigência"
    elif promo.unidade_id and promo.unidade_id != unidade.pk:
        motivo = "não vale para esta unidade"
    elif base < promo.valor_minimo_pedido:
        motivo = f"pedido mínimo de R$ {promo.valor_minimo_pedido}"
    if motivo:
        raise ValidacaoErro("Promoção não aplicável a este pedido.", codigo="PROMOCAO_INVALIDA",
                            details=[{"field": "codigoPromocao", "issue": motivo}])
    return promo


def criar_pedido(usuario, dados):
    canal = validar_canal(dados.get("canalPedido"), usuario.perfil)
    unidade = escopo.obter_unidade(dados["unidadeId"])
    escopo.exigir_unidade_do_usuario(usuario, unidade.pk)
    cliente = _cliente_do_pedido(usuario, dados.get("clienteId"))
    itens = _agrupar_itens(dados["itens"])

    ids = [i["produtoId"] for i in itens]
    existentes = set(Produto.objects.filter(pk__in=ids, ativo=True).values_list("pk", flat=True))
    faltando = [i for i in itens if i["produtoId"] not in existentes]
    if faltando:
        raise NaoEncontrado("Produto não encontrado.", codigo="PRODUTO_NAO_ENCONTRADO",
                            details=[{"field": f"itens[{i['indice']}].produtoId", "issue": f"Produto {i['produtoId']} inexistente"}
                                     for i in faltando])
    cardapio = {c.produto_id: c for c in ItemCardapio.objects.select_related("produto")
                .filter(unidade=unidade, produto_id__in=ids)}
    fora = [i for i in itens if i["produtoId"] not in cardapio]
    if fora:
        raise NaoEncontrado("Produto não faz parte do cardápio desta unidade.", codigo="PRODUTO_FORA_DO_CARDAPIO",
                            details=[{"field": f"itens[{i['indice']}].produtoId",
                                      "issue": f"Produto {i['produtoId']} não é vendido na unidade {unidade.pk}"} for i in fora])
    indisponiveis = [i for i in itens if not cardapio[i["produtoId"]].disponivel]
    if indisponiveis:
        raise RegraNegocio("Há produtos indisponíveis no momento.", codigo="PRODUTO_INDISPONIVEL",
                           details=[{"field": f"itens[{i['indice']}].produtoId",
                                     "issue": f"{cardapio[i['produtoId']].produto.nome} indisponível"} for i in indisponiveis])

    with transaction.atomic():
        # trava as linhas de estoque: totem e balcão podem pedir o mesmo item ao mesmo tempo
        estoques = {e.produto_id: e for e in Estoque.objects.select_for_update()
                    .filter(unidade=unidade, produto_id__in=ids)}
        insuficientes = []
        for i in itens:
            disponivel = estoques[i["produtoId"]].quantidade if i["produtoId"] in estoques else 0
            if i["quantidade"] > disponivel:
                insuficientes.append({"field": f"itens[{i['indice']}].quantidade",
                                      "issue": f"{cardapio[i['produtoId']].produto.nome}: disponível {disponivel}"})
        if insuficientes:
            raise EstoqueInsuficiente("Não há quantidade suficiente para um ou mais itens.", details=insuficientes)

        subtotal = dinheiro(sum(cardapio[i["produtoId"]].preco * i["quantidade"] for i in itens))
        promo, desconto_promo = None, Decimal("0.00")
        if dados.get("codigoPromocao"):
            promo = _validar_promocao(dados["codigoPromocao"], unidade, subtotal)
            desconto_promo = calcular_desconto_promocao(subtotal, promo.tipo, promo.valor)
        pontos = dados.get("pontosResgatar") or 0
        desconto_fid = Decimal("0.00")
        if pontos:
            conta = fidelidade.conta_para_resgate(cliente)
            desconto_fid = validar_resgate(pontos, conta.saldo_pontos, subtotal - desconto_promo)
        total = dinheiro(subtotal - desconto_promo - desconto_fid)

        pedido = Pedido.objects.create(
            unidade=unidade, cliente=cliente, criado_por=usuario, canal_pedido=canal.value,
            forma_pagamento=dados["formaPagamento"], promocao=promo, subtotal=subtotal,
            desconto_promocao=desconto_promo, pontos_resgatados=pontos, desconto_fidelidade=desconto_fid,
            total=total, observacao=dados.get("observacao", ""),
        )
        for i in itens:
            oferta = cardapio[i["produtoId"]]
            ItemPedido.objects.create(pedido=pedido, produto=oferta.produto, nome_produto=oferta.produto.nome,
                                      quantidade=i["quantidade"], preco_unitario=oferta.preco,
                                      subtotal=dinheiro(oferta.preco * i["quantidade"]))
            estoque = estoques[i["produtoId"]]
            estoque.quantidade -= i["quantidade"]
            estoque.save(update_fields=["quantidade", "atualizado_em"])
            MovimentoEstoque.objects.create(estoque=estoque, tipo=TipoMovimentoEstoque.VENDA.value,
                                            quantidade=i["quantidade"], saldo_apos=estoque.quantidade,
                                            motivo=f"Reserva do pedido {pedido.pk}", pedido=pedido, usuario=usuario)
        if pontos:
            fidelidade.debitar_resgate(cliente, pontos, pedido)
        HistoricoStatusPedido.objects.create(pedido=pedido, status_novo=pedido.status, usuario=usuario,
                                             motivo=f"Pedido criado via {canal.value}")
        auditoria.registrar(Acao.PEDIDO_CRIADO, usuario, "Pedido", pedido.pk, unidade=unidade,
                            canalPedido=canal.value, total=str(total), itens=len(itens))
    return pedido


def _devolver_estoque(pedido, usuario, motivo):
    for item in pedido.itens.all():
        estoque = Estoque.objects.select_for_update().get(unidade_id=pedido.unidade_id, produto_id=item.produto_id)
        estoque.quantidade += item.quantidade
        estoque.save(update_fields=["quantidade", "atualizado_em"])
        MovimentoEstoque.objects.create(estoque=estoque, tipo=TipoMovimentoEstoque.ESTORNO.value,
                                        quantidade=item.quantidade, saldo_apos=estoque.quantidade,
                                        motivo=motivo, pedido=pedido, usuario=usuario)


def _aplicar_cancelamento(pedido, usuario, motivo):
    anterior = pedido.status
    _devolver_estoque(pedido, usuario, f"Cancelamento do pedido {pedido.pk}")
    fidelidade.estornar_por_cancelamento(pedido)
    estornado = pedido.pagamentos.filter(status=StatusPagamento.APROVADO.value).update(
        status=StatusPagamento.ESTORNADO.value, motivo="Estorno por cancelamento do pedido")
    pedido.status = S.CANCELADO.value
    pedido.save(update_fields=["status", "atualizado_em"])
    HistoricoStatusPedido.objects.create(pedido=pedido, status_anterior=anterior, status_novo=pedido.status,
                                         usuario=usuario, motivo=motivo)
    auditoria.registrar(Acao.PEDIDO_CANCELADO, usuario, "Pedido", pedido.pk, unidade=pedido.unidade,
                        statusAnterior=anterior, motivo=motivo, pagamentoEstornado=bool(estornado))


def alterar_status(usuario, pedido_id, novo_status, motivo=""):
    pedido = escopo.obter_pedido_visivel(usuario, pedido_id)
    with transaction.atomic():
        pedido = Pedido.objects.select_for_update().get(pk=pedido.pk)
        validar_transicao(pedido.status, novo_status, usuario.perfil, manual=True)
        if novo_status == S.CANCELADO.value:
            if not motivo:
                raise ValidacaoErro("Informe o motivo do cancelamento.",
                                    details=[{"field": "motivo", "issue": "obrigatório para cancelar"}])
            _aplicar_cancelamento(pedido, usuario, motivo)
        else:
            anterior = pedido.status
            pedido.status = novo_status
            pedido.save(update_fields=["status", "atualizado_em"])
            HistoricoStatusPedido.objects.create(pedido=pedido, status_anterior=anterior, status_novo=novo_status,
                                                 usuario=usuario, motivo=motivo)
            auditoria.registrar(Acao.PEDIDO_STATUS_ALTERADO, usuario, "Pedido", pedido.pk, unidade=pedido.unidade,
                                de=anterior, para=novo_status)
    return pedido


def marcar_pago(pedido, usuario):
    validar_transicao(pedido.status, S.PAGO.value, usuario.perfil, manual=False)
    anterior = pedido.status
    pedido.status = S.PAGO.value
    pedido.save(update_fields=["status", "atualizado_em"])
    HistoricoStatusPedido.objects.create(pedido=pedido, status_anterior=anterior, status_novo=pedido.status,
                                         usuario=usuario, motivo="Pagamento aprovado pelo gateway")
    return fidelidade.acumular_por_pedido(pedido)


def expirar_pedidos_nao_pagos(minutos=None):
    minutos = minutos or settings.PEDIDO_EXPIRACAO_MINUTOS
    limite = timezone.now() - timedelta(minutes=minutos)
    expirados = 0
    for pedido_id in Pedido.objects.filter(status=S.AGUARDANDO_PAGAMENTO.value, criado_em__lt=limite) \
            .values_list("pk", flat=True):
        with transaction.atomic():
            pedido = Pedido.objects.select_for_update().get(pk=pedido_id)
            if pedido.status == S.AGUARDANDO_PAGAMENTO.value:
                _aplicar_cancelamento(pedido, None, f"Expirado: sem pagamento em {minutos} min")
                expirados += 1
    return expirados
