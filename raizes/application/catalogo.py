from django.db import IntegrityError, transaction
from django.db.models import Count, DecimalField, F, Q, Sum, Value
from django.db.models.functions import Coalesce

from raizes.domain.enums import Perfil, StatusPedido, TipoMovimentoEstoque
from raizes.domain.excecoes import EstoqueInsuficiente, NaoEncontrado, PermissaoNegada, RegraNegocio, ValidacaoErro
from raizes.infrastructure.models import Estoque, ItemCardapio, MovimentoEstoque, Pedido, Produto, Promocao, Unidade

from . import auditoria, escopo
from .auditoria import Acao

TM = TipoMovimentoEstoque


def criar_unidade(usuario, dados):
    try:
        unidade = Unidade.objects.create(**dados)
    except IntegrityError:
        raise RegraNegocio("Já existe uma unidade com este nome.", codigo="UNIDADE_DUPLICADA",
                           details=[{"field": "nome", "issue": "já cadastrado"}])
    auditoria.registrar("UNIDADE_CRIADA", usuario, "Unidade", unidade.pk, unidade=unidade)
    return unidade


def criar_produto(usuario, dados):
    try:
        produto = Produto.objects.create(**dados)
    except IntegrityError:
        raise RegraNegocio("Já existe um produto com este nome.", codigo="PRODUTO_DUPLICADO",
                           details=[{"field": "nome", "issue": "já cadastrado"}])
    auditoria.registrar("PRODUTO_CRIADO", usuario, "Produto", produto.pk)
    return produto


def obter_produto(produto_id):
    try:
        return Produto.objects.get(pk=produto_id)
    except (Produto.DoesNotExist, ValueError, TypeError):
        raise NaoEncontrado(f"Produto {produto_id} não encontrado.", codigo="PRODUTO_NAO_ENCONTRADO")


def cardapio_da_unidade(unidade_id, categoria=None, somente_disponiveis=False):
    unidade = escopo.obter_unidade(unidade_id)
    qs = (ItemCardapio.objects.filter(unidade=unidade, produto__ativo=True).select_related("produto")
          .order_by("produto__categoria", "produto__nome"))
    if categoria:
        qs = qs.filter(produto__categoria=categoria)
    if somente_disponiveis:
        qs = qs.filter(disponivel=True, produto__estoques__unidade=unidade, produto__estoques__quantidade__gt=0)
    estoques = dict(Estoque.objects.filter(unidade=unidade).values_list("produto_id", "quantidade"))
    return unidade, qs, estoques


def definir_item_cardapio(usuario, unidade_id, produto_id, preco, disponivel):
    unidade = escopo.obter_unidade(unidade_id)
    escopo.exigir_unidade_do_usuario(usuario, unidade.pk)
    produto = obter_produto(produto_id)
    with transaction.atomic():
        item, criado = ItemCardapio.objects.update_or_create(
            unidade=unidade, produto=produto, defaults={"preco": preco, "disponivel": disponivel})
        Estoque.objects.get_or_create(unidade=unidade, produto=produto)
        auditoria.registrar(Acao.CARDAPIO_ALTERADO, usuario, "ItemCardapio", item.pk, unidade=unidade,
                            produtoId=produto.pk, preco=str(preco), disponivel=disponivel, criado=criado)
    return item, criado


def estoque_da_unidade(usuario, unidade_id, abaixo_do_minimo=False):
    unidade = escopo.obter_unidade(unidade_id)
    escopo.exigir_unidade_do_usuario(usuario, unidade.pk)
    qs = Estoque.objects.filter(unidade=unidade).select_related("produto").order_by("produto__nome")
    if abaixo_do_minimo:
        qs = qs.filter(quantidade__lte=F("estoque_minimo"))
    return unidade, qs


def movimentar_estoque(usuario, dados):
    unidade = escopo.obter_unidade(dados["unidadeId"])
    escopo.exigir_unidade_do_usuario(usuario, unidade.pk)
    produto = obter_produto(dados["produtoId"])
    tipo, qtd = dados["tipo"], dados["quantidade"]
    if tipo not in (TM.ENTRADA.value, TM.SAIDA.value):
        raise ValidacaoErro("Tipo de movimento manual deve ser ENTRADA ou SAIDA.",
                            details=[{"field": "tipo", "issue": "VENDA e ESTORNO são gerados pelos pedidos"}])
    with transaction.atomic():
        estoque, _ = Estoque.objects.select_for_update().get_or_create(unidade=unidade, produto=produto)
        if tipo == TM.SAIDA.value:
            if qtd > estoque.quantidade:
                raise EstoqueInsuficiente("Saída maior que o saldo disponível.",
                                          details=[{"field": "quantidade", "issue": f"Disponível: {estoque.quantidade}"}])
            estoque.quantidade -= qtd
        else:
            estoque.quantidade += qtd
        if dados.get("estoqueMinimo") is not None:
            estoque.estoque_minimo = dados["estoqueMinimo"]
        estoque.save()
        mov = MovimentoEstoque.objects.create(estoque=estoque, tipo=tipo, quantidade=qtd,
                                              saldo_apos=estoque.quantidade, motivo=dados.get("motivo", ""),
                                              usuario=usuario)
        auditoria.registrar(Acao.ESTOQUE_MOVIMENTADO, usuario, "Estoque", estoque.pk, unidade=unidade,
                            produtoId=produto.pk, tipo=tipo, quantidade=qtd, saldoApos=estoque.quantidade)
    return mov


def movimentos(usuario, unidade_id, produto_id=None):
    unidade = escopo.obter_unidade(unidade_id)
    escopo.exigir_unidade_do_usuario(usuario, unidade.pk)
    qs = MovimentoEstoque.objects.filter(estoque__unidade=unidade).select_related("estoque__produto", "usuario")
    if produto_id:
        qs = qs.filter(estoque__produto_id=produto_id)
    return qs


def criar_promocao(usuario, dados):
    unidade_id = dados.pop("unidade_id", None)
    if usuario.perfil == Perfil.GERENTE.value:
        if unidade_id is None:
            raise PermissaoNegada("Gerente só pode criar promoções da própria unidade.",
                                  details=[{"field": "unidadeId", "issue": "obrigatório para GERENTE"}])
        escopo.exigir_unidade_do_usuario(usuario, unidade_id)
    unidade = escopo.obter_unidade(unidade_id) if unidade_id else None
    try:
        promo = Promocao.objects.create(unidade=unidade, **dados)
    except IntegrityError:
        raise RegraNegocio("Já existe uma promoção com este código.", codigo="PROMOCAO_DUPLICADA",
                           details=[{"field": "codigo", "issue": "já cadastrado"}])
    auditoria.registrar(Acao.PROMOCAO_CRIADA, usuario, "Promocao", promo.pk, unidade=unidade, codigo=promo.codigo)
    return promo


STATUS_FATURADOS = [StatusPedido.PAGO.value, StatusPedido.EM_PREPARO.value, StatusPedido.PRONTO.value,
                    StatusPedido.ENTREGUE.value]


def relatorio_por_canal(usuario, unidade_id=None, inicio=None, fim=None):
    qs = Pedido.objects.all()
    if usuario.perfil == Perfil.GERENTE.value:
        unidade_id = unidade_id or usuario.unidade_id
        escopo.exigir_unidade_do_usuario(usuario, unidade_id)
    if unidade_id:
        qs = qs.filter(unidade_id=unidade_id)
    if inicio:
        qs = qs.filter(criado_em__date__gte=inicio)
    if fim:
        qs = qs.filter(criado_em__date__lte=fim)
    return list(qs.values("canal_pedido").annotate(
        pedidos=Count("id"),
        pagos=Count("id", filter=Q(status__in=STATUS_FATURADOS)),
        cancelados=Count("id", filter=Q(status=StatusPedido.CANCELADO.value)),
        faturamento=Coalesce(Sum("total", filter=Q(status__in=STATUS_FATURADOS)),
                             Value(0, output_field=DecimalField(max_digits=12, decimal_places=2))),
    ).order_by("canal_pedido"))
