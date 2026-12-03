from enum import Enum


class _Base(str, Enum):
    @classmethod
    def choices(cls):
        return [(m.value, m.value) for m in cls]

    @classmethod
    def valores(cls):
        return [m.value for m in cls]

    def __str__(self):
        return self.value


class Perfil(_Base):
    CLIENTE = "CLIENTE"
    ATENDENTE = "ATENDENTE"
    COZINHA = "COZINHA"
    GERENTE = "GERENTE"
    ADMIN = "ADMIN"


class CanalPedido(_Base):
    APP = "APP"
    TOTEM = "TOTEM"
    BALCAO = "BALCAO"
    PICKUP = "PICKUP"
    WEB = "WEB"


class StatusPedido(_Base):
    AGUARDANDO_PAGAMENTO = "AGUARDANDO_PAGAMENTO"
    PAGO = "PAGO"
    EM_PREPARO = "EM_PREPARO"
    PRONTO = "PRONTO"
    ENTREGUE = "ENTREGUE"
    CANCELADO = "CANCELADO"


class StatusPagamento(_Base):
    PENDENTE = "PENDENTE"
    APROVADO = "APROVADO"
    RECUSADO = "RECUSADO"
    ERRO_GATEWAY = "ERRO_GATEWAY"
    ESTORNADO = "ESTORNADO"


class FormaPagamento(_Base):
    PIX = "PIX"
    CARTAO_CREDITO = "CARTAO_CREDITO"
    CARTAO_DEBITO = "CARTAO_DEBITO"
    DINHEIRO = "DINHEIRO"
    MOCK = "MOCK"


class TipoUnidade(_Base):
    MATRIZ = "MATRIZ"
    FRANQUIA = "FRANQUIA"


class TipoMovimentoEstoque(_Base):
    ENTRADA = "ENTRADA"
    SAIDA = "SAIDA"
    VENDA = "VENDA"
    ESTORNO = "ESTORNO"


class TipoPromocao(_Base):
    PERCENTUAL = "PERCENTUAL"
    VALOR_FIXO = "VALOR_FIXO"


class TipoMovimentoFidelidade(_Base):
    ACUMULO = "ACUMULO"
    RESGATE = "RESGATE"
    ESTORNO_RESGATE = "ESTORNO_RESGATE"
    ESTORNO_ACUMULO = "ESTORNO_ACUMULO"


class FinalidadeConsentimento(_Base):
    FIDELIDADE = "FIDELIDADE"
    MARKETING = "MARKETING"


class CategoriaProduto(_Base):
    LANCHE = "LANCHE"
    TAPIOCA = "TAPIOCA"
    PRATO = "PRATO"
    BEBIDA = "BEBIDA"
    SOBREMESA = "SOBREMESA"
    COMBO = "COMBO"
