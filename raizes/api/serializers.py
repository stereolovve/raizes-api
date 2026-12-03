from decimal import Decimal

from rest_framework import serializers as s

from raizes.domain.enums import (CanalPedido, CategoriaProduto, FinalidadeConsentimento, FormaPagamento, Perfil,
                                 StatusPedido, TipoPromocao, TipoUnidade)
from raizes.domain.regras import mascarar_email


class ErroDetalheSerializer(s.Serializer):
    field = s.CharField()
    issue = s.CharField()


class ErroSerializer(s.Serializer):
    error = s.CharField(help_text="Código estável do erro")
    message = s.CharField()
    details = ErroDetalheSerializer(many=True)
    timestamp = s.DateTimeField()
    path = s.CharField()
    requestId = s.CharField()


class LoginSerializer(s.Serializer):
    email = s.EmailField()
    senha = s.CharField(write_only=True, style={"input_type": "password"})


class UsuarioResumoSerializer(s.Serializer):
    id = s.IntegerField()
    nome = s.CharField()
    perfil = s.CharField()
    unidadeId = s.IntegerField(source="unidade_id", allow_null=True)


class LoginRespostaSerializer(s.Serializer):
    accessToken = s.CharField()
    refreshToken = s.CharField()
    tokenType = s.CharField(default="Bearer")
    expiresIn = s.IntegerField(help_text="Validade do accessToken em segundos")
    user = UsuarioResumoSerializer()


class RefreshSerializer(s.Serializer):
    refreshToken = s.CharField()


class RegistroSerializer(s.Serializer):
    nome = s.CharField(min_length=2, max_length=120)
    email = s.EmailField(max_length=254)
    senha = s.CharField(write_only=True, min_length=8, max_length=128)
    telefone = s.RegexField(r"^\+?\d{10,13}$", required=False, allow_blank=True,
                            error_messages={"invalid": "Use apenas dígitos com DDD (10 a 13)."})
    aceiteTermos = s.BooleanField(help_text="Aceite dos termos de uso e política de privacidade (obrigatório)")
    consentimentoFidelidade = s.BooleanField(required=False, default=False)
    consentimentoMarketing = s.BooleanField(required=False, default=False)


class EquipeCriacaoSerializer(s.Serializer):
    nome = s.CharField(min_length=2, max_length=120)
    email = s.EmailField()
    senha = s.CharField(write_only=True, min_length=8)
    telefone = s.RegexField(r"^\+?\d{10,13}$", required=False, allow_blank=True)
    perfil = s.ChoiceField(choices=[p for p in Perfil.valores() if p != Perfil.CLIENTE.value])
    unidadeId = s.IntegerField(required=False, allow_null=True)


class UsuarioSerializer(s.Serializer):
    id = s.IntegerField()
    nome = s.CharField()
    email = s.EmailField()
    telefone = s.CharField(allow_null=True)
    perfil = s.CharField()
    unidadeId = s.IntegerField(source="unidade_id", allow_null=True)
    ativo = s.BooleanField(source="is_active")
    criadoEm = s.DateTimeField(source="criado_em")


class PerfilAtualizacaoSerializer(s.Serializer):
    nome = s.CharField(min_length=2, max_length=120, required=False)
    telefone = s.RegexField(r"^\+?\d{10,13}$", required=False, allow_blank=True, allow_null=True)


class UnidadeSerializer(s.Serializer):
    id = s.IntegerField(read_only=True)
    nome = s.CharField(max_length=120)
    tipo = s.ChoiceField(choices=TipoUnidade.valores(), default=TipoUnidade.FRANQUIA.value)
    cidade = s.CharField(max_length=80)
    uf = s.RegexField(r"^[A-Z]{2}$", error_messages={"invalid": "UF com 2 letras maiúsculas"})
    endereco = s.CharField(max_length=200, required=False, allow_blank=True)
    ativa = s.BooleanField(read_only=True)


class ProdutoSerializer(s.Serializer):
    id = s.IntegerField(read_only=True)
    nome = s.CharField(max_length=120)
    descricao = s.CharField(max_length=255, required=False, allow_blank=True)
    categoria = s.ChoiceField(choices=CategoriaProduto.valores())
    precoBase = s.DecimalField(source="preco_base", max_digits=10, decimal_places=2, min_value=Decimal("0.01"),
                               coerce_to_string=False)
    ativo = s.BooleanField(read_only=True)


class ItemCardapioSerializer(s.Serializer):
    produtoId = s.IntegerField(source="produto.id")
    nome = s.CharField(source="produto.nome")
    descricao = s.CharField(source="produto.descricao")
    categoria = s.CharField(source="produto.categoria")
    preco = s.DecimalField(max_digits=10, decimal_places=2, coerce_to_string=False)
    disponivel = s.SerializerMethodField(help_text="Disponível = habilitado no cardápio E com estoque > 0")

    def get_disponivel(self, obj) -> bool:
        return bool(obj.disponivel and self.context.get("estoques", {}).get(obj.produto_id, 0) > 0)


class ItemCardapioEntradaSerializer(s.Serializer):
    preco = s.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    disponivel = s.BooleanField(default=True)


class EstoqueSerializer(s.Serializer):
    produtoId = s.IntegerField(source="produto_id")
    produto = s.CharField(source="produto.nome")
    quantidade = s.IntegerField()
    estoqueMinimo = s.IntegerField(source="estoque_minimo")
    abaixoDoMinimo = s.SerializerMethodField()
    atualizadoEm = s.DateTimeField(source="atualizado_em")

    def get_abaixoDoMinimo(self, obj) -> bool:
        return obj.quantidade <= obj.estoque_minimo


class MovimentoEstoqueEntradaSerializer(s.Serializer):
    unidadeId = s.IntegerField(min_value=1)
    produtoId = s.IntegerField(min_value=1)
    tipo = s.ChoiceField(choices=["ENTRADA", "SAIDA"])
    quantidade = s.IntegerField(min_value=1, max_value=100000)
    motivo = s.CharField(max_length=200, required=False, allow_blank=True)
    estoqueMinimo = s.IntegerField(min_value=0, required=False)


class MovimentoEstoqueSerializer(s.Serializer):
    id = s.IntegerField()
    produtoId = s.IntegerField(source="estoque.produto_id")
    unidadeId = s.IntegerField(source="estoque.unidade_id")
    tipo = s.CharField()
    quantidade = s.IntegerField()
    saldoApos = s.IntegerField(source="saldo_apos")
    motivo = s.CharField()
    pedidoId = s.IntegerField(source="pedido_id", allow_null=True)
    usuarioId = s.IntegerField(source="usuario_id", allow_null=True)
    criadoEm = s.DateTimeField(source="criado_em")


class ItemPedidoEntradaSerializer(s.Serializer):
    produtoId = s.IntegerField(min_value=1)
    quantidade = s.IntegerField(min_value=1, max_value=50)


class PedidoCriacaoSerializer(s.Serializer):
    unidadeId = s.IntegerField(min_value=1)
    canalPedido = s.CharField(help_text="APP | TOTEM | BALCAO | PICKUP | WEB (obrigatório)",
                              error_messages={"required": "obrigatório", "blank": "obrigatório"})
    itens = ItemPedidoEntradaSerializer(many=True, allow_empty=False)
    formaPagamento = s.ChoiceField(choices=FormaPagamento.valores())
    codigoPromocao = s.CharField(max_length=30, required=False, allow_blank=True)
    pontosResgatar = s.IntegerField(min_value=0, required=False, default=0)
    clienteId = s.IntegerField(required=False, allow_null=True,
                               help_text="Somente no BALCAO: identifica o cliente (fidelidade).")
    observacao = s.CharField(max_length=200, required=False, allow_blank=True)

    def validate_canalPedido(self, valor):
        valor = (valor or "").strip().upper()
        if valor not in CanalPedido.valores():
            raise s.ValidationError(f"Valor inválido. Aceitos: {', '.join(CanalPedido.valores())}")
        return valor

    def validate_itens(self, itens):
        if len(itens) > 30:
            raise s.ValidationError("Máximo de 30 itens por pedido.")
        return itens


class ItemPedidoSerializer(s.Serializer):
    produtoId = s.IntegerField(source="produto_id")
    nome = s.CharField(source="nome_produto")
    quantidade = s.IntegerField()
    precoUnitario = s.DecimalField(source="preco_unitario", max_digits=10, decimal_places=2, coerce_to_string=False)
    subtotal = s.DecimalField(max_digits=10, decimal_places=2, coerce_to_string=False)


class ClientePedidoSerializer(s.Serializer):
    id = s.IntegerField()
    nome = s.SerializerMethodField()
    email = s.SerializerMethodField()

    def get_nome(self, obj) -> str:
        return obj.nome.split(" ")[0]

    def get_email(self, obj) -> str:
        return mascarar_email(obj.email)


class PedidoSerializer(s.Serializer):
    id = s.IntegerField()
    unidadeId = s.IntegerField(source="unidade_id")
    unidade = s.CharField(source="unidade.nome")
    canalPedido = s.CharField(source="canal_pedido")
    status = s.CharField()
    formaPagamento = s.CharField(source="forma_pagamento")
    cliente = ClientePedidoSerializer(allow_null=True)
    itens = ItemPedidoSerializer(many=True)
    subtotal = s.DecimalField(max_digits=10, decimal_places=2, coerce_to_string=False)
    codigoPromocao = s.CharField(source="promocao.codigo", allow_null=True, default=None)
    descontoPromocao = s.DecimalField(source="desconto_promocao", max_digits=10, decimal_places=2,
                                      coerce_to_string=False)
    pontosResgatados = s.IntegerField(source="pontos_resgatados")
    descontoFidelidade = s.DecimalField(source="desconto_fidelidade", max_digits=10, decimal_places=2,
                                        coerce_to_string=False)
    total = s.DecimalField(max_digits=10, decimal_places=2, coerce_to_string=False)
    observacao = s.CharField()
    criadoEm = s.DateTimeField(source="criado_em")
    atualizadoEm = s.DateTimeField(source="atualizado_em")


class HistoricoSerializer(s.Serializer):
    de = s.CharField(source="status_anterior")
    para = s.CharField(source="status_novo")
    usuarioId = s.IntegerField(source="usuario_id", allow_null=True)
    motivo = s.CharField()
    em = s.DateTimeField(source="criado_em")


class PedidoDetalheSerializer(PedidoSerializer):
    historico = HistoricoSerializer(many=True)


class StatusEntradaSerializer(s.Serializer):
    status = s.ChoiceField(choices=[x for x in StatusPedido.valores() if x != "AGUARDANDO_PAGAMENTO"])
    motivo = s.CharField(max_length=200, required=False, allow_blank=True)


class CancelamentoSerializer(s.Serializer):
    motivo = s.CharField(min_length=3, max_length=200)


class PagamentoEntradaSerializer(s.Serializer):
    pedidoId = s.IntegerField(min_value=1)
    formaPagamento = s.ChoiceField(choices=FormaPagamento.valores(), required=False,
                                   help_text="Se omitido, usa a forma informada no pedido")
    simularResultado = s.ChoiceField(choices=["APROVADO", "RECUSADO", "ERRO_GATEWAY"], required=False,
                                     help_text="Somente para testes do mock (PAGAMENTO_MOCK_PERMITE_SIMULACAO)")


class PagamentoSerializer(s.Serializer):
    id = s.IntegerField()
    pedidoId = s.IntegerField(source="pedido_id")
    status = s.CharField()
    valor = s.DecimalField(max_digits=10, decimal_places=2, coerce_to_string=False)
    formaPagamento = s.CharField(source="forma_pagamento")
    transacaoExternaId = s.CharField(source="transacao_externa_id")
    motivo = s.CharField()
    tentativasGateway = s.IntegerField(source="tentativas_gateway")
    respostaGateway = s.JSONField(source="resposta_gateway")
    criadoEm = s.DateTimeField(source="criado_em")


class PagamentoRespostaSerializer(s.Serializer):
    pagamento = PagamentoSerializer()
    pedido = s.DictField()
    idempotente = s.BooleanField(help_text="true quando a resposta foi reaproveitada da mesma Idempotency-Key")


class AdesaoSerializer(s.Serializer):
    aceite = s.BooleanField(help_text="Consentimento livre e informado para tratar dados no programa (true)")
    versaoTermo = s.CharField(default="1.0", max_length=10)


class SaldoSerializer(s.Serializer):
    ativa = s.BooleanField()
    saldoPontos = s.IntegerField()
    valorEmReais = s.DecimalField(max_digits=10, decimal_places=2, coerce_to_string=False)
    regras = s.DictField()


class MovimentoFidelidadeSerializer(s.Serializer):
    tipo = s.CharField()
    pontos = s.IntegerField()
    saldoApos = s.IntegerField(source="saldo_apos")
    pedidoId = s.IntegerField(source="pedido_id", allow_null=True)
    em = s.DateTimeField(source="criado_em")


class ConsentimentoEntradaSerializer(s.Serializer):
    finalidade = s.ChoiceField(choices=FinalidadeConsentimento.valores())
    concedido = s.BooleanField()


class PromocaoSerializer(s.Serializer):
    id = s.IntegerField(read_only=True)
    codigo = s.RegexField(r"^[A-Za-z0-9_-]{3,30}$")
    descricao = s.CharField(max_length=200)
    tipo = s.ChoiceField(choices=TipoPromocao.valores())
    valor = s.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"), coerce_to_string=False)
    valorMinimoPedido = s.DecimalField(source="valor_minimo_pedido", max_digits=10, decimal_places=2, min_value=Decimal("0"),
                                       default=0, coerce_to_string=False)
    unidadeId = s.IntegerField(source="unidade_id", required=False, allow_null=True,
                               help_text="Vazio = vale para toda a rede (somente ADMIN)")
    inicio = s.DateTimeField()
    fim = s.DateTimeField()
    ativa = s.BooleanField(read_only=True)

    def validate(self, dados):
        if dados["fim"] <= dados["inicio"]:
            raise s.ValidationError({"fim": ["deve ser posterior a inicio"]})
        if dados["tipo"] == TipoPromocao.PERCENTUAL.value and dados["valor"] > 100:
            raise s.ValidationError({"valor": ["percentual máximo é 100"]})
        return dados


class AuditoriaSerializer(s.Serializer):
    id = s.IntegerField()
    acao = s.CharField()
    entidade = s.CharField()
    entidadeId = s.CharField(source="entidade_id")
    usuarioId = s.IntegerField(source="usuario_id", allow_null=True)
    perfil = s.CharField()
    unidadeId = s.IntegerField(source="unidade_id", allow_null=True)
    detalhes = s.JSONField()
    requestId = s.CharField(source="request_id")
    em = s.DateTimeField(source="criado_em")


class RelatorioCanalSerializer(s.Serializer):
    canalPedido = s.CharField(source="canal_pedido")
    pedidos = s.IntegerField()
    pagos = s.IntegerField()
    cancelados = s.IntegerField()
    faturamento = s.DecimalField(max_digits=12, decimal_places=2, coerce_to_string=False, allow_null=True)
