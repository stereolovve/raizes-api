from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Q

from raizes.domain.enums import (CanalPedido, CategoriaProduto, FinalidadeConsentimento, FormaPagamento, Perfil,
                                 StatusPagamento, StatusPedido, TipoMovimentoEstoque, TipoMovimentoFidelidade,
                                 TipoPromocao, TipoUnidade)

DINHEIRO = {"max_digits": 10, "decimal_places": 2}


class Unidade(models.Model):
    nome = models.CharField(max_length=120, unique=True)
    tipo = models.CharField(max_length=10, choices=TipoUnidade.choices(), default=TipoUnidade.FRANQUIA.value)
    cidade = models.CharField(max_length=80)
    uf = models.CharField(max_length=2)
    endereco = models.CharField(max_length=200, blank=True)
    ativa = models.BooleanField(default=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "unidade"
        ordering = ["id"]

    def __str__(self):
        return self.nome


class UsuarioManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("E-mail obrigatório")
        usuario = self.model(email=self.normalize_email(email).lower(), **extra)
        usuario.set_password(password)
        usuario.save(using=self._db)
        return usuario


class Usuario(AbstractBaseUser):
    # sem CPF/endereço/nascimento: nenhuma funcionalidade usa (LGPD art. 6º, III)
    nome = models.CharField(max_length=120)
    email = models.EmailField(unique=True)
    telefone = models.CharField(max_length=20, blank=True, null=True)
    perfil = models.CharField(max_length=10, choices=Perfil.choices(), default=Perfil.CLIENTE.value)
    unidade = models.ForeignKey(Unidade, null=True, blank=True, on_delete=models.PROTECT, related_name="equipe",
                                help_text="Unidade de lotação (ATENDENTE, COZINHA e GERENTE).")
    is_active = models.BooleanField(default=True)
    anonimizado_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    aceite_termos_em = models.DateTimeField(null=True, blank=True)
    versao_termos = models.CharField(max_length=10, blank=True)

    objects = UsuarioManager()
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["nome"]

    class Meta:
        db_table = "usuario"
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                name="equipe_de_unidade_tem_unidade",
                condition=~Q(perfil__in=["ATENDENTE", "COZINHA", "GERENTE"]) | Q(unidade__isnull=False),
            ),
        ]

    def __str__(self):
        return f"{self.nome} <{self.email}>"


class Produto(models.Model):
    nome = models.CharField(max_length=120, unique=True)
    descricao = models.CharField(max_length=255, blank=True)
    categoria = models.CharField(max_length=12, choices=CategoriaProduto.choices())
    preco_base = models.DecimalField(**DINHEIRO)
    ativo = models.BooleanField(default=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "produto"
        ordering = ["id"]
        constraints = [models.CheckConstraint(name="produto_preco_positivo", condition=Q(preco_base__gt=0))]

    def __str__(self):
        return self.nome


class ItemCardapio(models.Model):
    unidade = models.ForeignKey(Unidade, on_delete=models.CASCADE, related_name="cardapio")
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name="ofertas")
    preco = models.DecimalField(**DINHEIRO)
    disponivel = models.BooleanField(default=True)

    class Meta:
        db_table = "item_cardapio"
        ordering = ["unidade_id", "produto_id"]
        constraints = [
            models.UniqueConstraint(fields=["unidade", "produto"], name="cardapio_unico_por_unidade"),
            models.CheckConstraint(name="cardapio_preco_positivo", condition=Q(preco__gt=0)),
        ]


class Estoque(models.Model):
    unidade = models.ForeignKey(Unidade, on_delete=models.CASCADE, related_name="estoques")
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name="estoques")
    quantidade = models.PositiveIntegerField(default=0)
    estoque_minimo = models.PositiveIntegerField(default=0)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "estoque"
        ordering = ["unidade_id", "produto_id"]
        constraints = [
            models.UniqueConstraint(fields=["unidade", "produto"], name="estoque_unico_por_unidade"),
            models.CheckConstraint(name="estoque_nao_negativo", condition=Q(quantidade__gte=0)),
        ]


class MovimentoEstoque(models.Model):
    estoque = models.ForeignKey(Estoque, on_delete=models.CASCADE, related_name="movimentos")
    tipo = models.CharField(max_length=10, choices=TipoMovimentoEstoque.choices())
    quantidade = models.PositiveIntegerField()
    saldo_apos = models.PositiveIntegerField()
    motivo = models.CharField(max_length=200, blank=True)
    pedido = models.ForeignKey("Pedido", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    usuario = models.ForeignKey(Usuario, null=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "movimento_estoque"
        ordering = ["-id"]


class Promocao(models.Model):
    codigo = models.CharField(max_length=30, unique=True)
    descricao = models.CharField(max_length=200)
    tipo = models.CharField(max_length=12, choices=TipoPromocao.choices())
    valor = models.DecimalField(**DINHEIRO)
    valor_minimo_pedido = models.DecimalField(default=0, **DINHEIRO)
    # unidade nula = vale para a rede toda
    unidade = models.ForeignKey(Unidade, null=True, blank=True, on_delete=models.CASCADE, related_name="promocoes")
    inicio = models.DateTimeField()
    fim = models.DateTimeField()
    ativa = models.BooleanField(default=True)

    class Meta:
        db_table = "promocao"
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(name="promocao_valor_positivo", condition=Q(valor__gt=0)),
            models.CheckConstraint(name="promocao_periodo_valido", condition=Q(fim__gt=models.F("inicio"))),
        ]


class Pedido(models.Model):
    unidade = models.ForeignKey(Unidade, on_delete=models.PROTECT, related_name="pedidos")
    cliente = models.ForeignKey(Usuario, null=True, blank=True, on_delete=models.SET_NULL, related_name="pedidos")
    criado_por = models.ForeignKey(Usuario, null=True, on_delete=models.SET_NULL, related_name="pedidos_registrados")
    canal_pedido = models.CharField(max_length=10, choices=CanalPedido.choices(), db_index=True)
    status = models.CharField(max_length=25, choices=StatusPedido.choices(),
                              default=StatusPedido.AGUARDANDO_PAGAMENTO.value, db_index=True)
    forma_pagamento = models.CharField(max_length=15, choices=FormaPagamento.choices())
    promocao = models.ForeignKey(Promocao, null=True, blank=True, on_delete=models.SET_NULL, related_name="pedidos")
    subtotal = models.DecimalField(**DINHEIRO)
    desconto_promocao = models.DecimalField(default=0, **DINHEIRO)
    pontos_resgatados = models.PositiveIntegerField(default=0)
    desconto_fidelidade = models.DecimalField(default=0, **DINHEIRO)
    total = models.DecimalField(**DINHEIRO)
    observacao = models.CharField(max_length=200, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True, db_index=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "pedido"
        ordering = ["-id"]
        indexes = [models.Index(fields=["unidade", "status"]), models.Index(fields=["unidade", "canal_pedido"])]
        constraints = [models.CheckConstraint(name="pedido_total_nao_negativo", condition=Q(total__gte=0))]


class ItemPedido(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="itens")
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name="+")
    nome_produto = models.CharField(max_length=120)
    quantidade = models.PositiveIntegerField()
    preco_unitario = models.DecimalField(**DINHEIRO)
    subtotal = models.DecimalField(**DINHEIRO)

    class Meta:
        db_table = "item_pedido"
        ordering = ["id"]
        constraints = [models.CheckConstraint(name="item_quantidade_positiva", condition=Q(quantidade__gt=0))]


class HistoricoStatusPedido(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="historico")
    status_anterior = models.CharField(max_length=25, blank=True)
    status_novo = models.CharField(max_length=25)
    usuario = models.ForeignKey(Usuario, null=True, on_delete=models.SET_NULL, related_name="+")
    motivo = models.CharField(max_length=200, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "historico_status_pedido"
        ordering = ["id"]


class Pagamento(models.Model):
    # um pedido pode ter várias tentativas; a chave de idempotência evita cobrança duplicada
    pedido = models.ForeignKey(Pedido, on_delete=models.PROTECT, related_name="pagamentos")
    chave_idempotencia = models.CharField(max_length=64, unique=True)
    forma_pagamento = models.CharField(max_length=15, choices=FormaPagamento.choices())
    valor = models.DecimalField(**DINHEIRO)
    status = models.CharField(max_length=15, choices=StatusPagamento.choices(), default=StatusPagamento.PENDENTE.value)
    transacao_externa_id = models.CharField(max_length=64, blank=True)
    motivo = models.CharField(max_length=200, blank=True)
    resposta_gateway = models.JSONField(default=dict, blank=True)
    tentativas_gateway = models.PositiveSmallIntegerField(default=0)
    solicitado_por = models.ForeignKey(Usuario, null=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "pagamento"
        ordering = ["-id"]
        constraints = [
            models.UniqueConstraint(fields=["pedido"], condition=Q(status="APROVADO"), name="um_aprovado_por_pedido"),
        ]


class ContaFidelidade(models.Model):
    cliente = models.OneToOneField(Usuario, on_delete=models.CASCADE, related_name="conta_fidelidade")
    saldo_pontos = models.PositiveIntegerField(default=0)
    ativa = models.BooleanField(default=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "conta_fidelidade"
        constraints = [models.CheckConstraint(name="saldo_pontos_nao_negativo", condition=Q(saldo_pontos__gte=0))]


class MovimentoFidelidade(models.Model):
    conta = models.ForeignKey(ContaFidelidade, on_delete=models.CASCADE, related_name="movimentos")
    tipo = models.CharField(max_length=16, choices=TipoMovimentoFidelidade.choices())
    pontos = models.PositiveIntegerField()
    saldo_apos = models.PositiveIntegerField()
    pedido = models.ForeignKey(Pedido, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "movimento_fidelidade"
        ordering = ["-id"]


class Consentimento(models.Model):
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE, related_name="consentimentos")
    finalidade = models.CharField(max_length=12, choices=FinalidadeConsentimento.choices())
    concedido = models.BooleanField()
    versao_termo = models.CharField(max_length=10)
    canal = models.CharField(max_length=10, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "consentimento"
        ordering = ["-id"]


class LogAuditoria(models.Model):
    usuario = models.ForeignKey(Usuario, null=True, on_delete=models.SET_NULL, related_name="+")
    perfil = models.CharField(max_length=10, blank=True)
    unidade = models.ForeignKey(Unidade, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    acao = models.CharField(max_length=40, db_index=True)
    entidade = models.CharField(max_length=30)
    entidade_id = models.CharField(max_length=40, blank=True)
    detalhes = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    request_id = models.CharField(max_length=40, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "log_auditoria"
        ordering = ["-id"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise RuntimeError("Registros de auditoria não podem ser alterados.")
        super().save(*args, **kwargs)
