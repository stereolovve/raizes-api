from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from .enums import CanalPedido, Perfil, StatusPedido, TipoPromocao
from .excecoes import PermissaoNegada, TransicaoInvalida, ValidacaoErro

S = StatusPedido
P = Perfil

# PAGO só pelo fluxo de pagamento, nunca por PATCH
TRANSICOES = {
    S.AGUARDANDO_PAGAMENTO: {S.PAGO, S.CANCELADO},
    S.PAGO: {S.EM_PREPARO, S.CANCELADO},
    S.EM_PREPARO: {S.PRONTO, S.CANCELADO},
    S.PRONTO: {S.ENTREGUE},
    S.ENTREGUE: set(),
    S.CANCELADO: set(),
}

PERFIS_POR_TRANSICAO = {
    (S.PAGO, S.EM_PREPARO): {P.COZINHA, P.GERENTE, P.ADMIN},
    (S.EM_PREPARO, S.PRONTO): {P.COZINHA, P.GERENTE, P.ADMIN},
    (S.PRONTO, S.ENTREGUE): {P.ATENDENTE, P.GERENTE, P.ADMIN},
    (S.AGUARDANDO_PAGAMENTO, S.CANCELADO): {P.CLIENTE, P.ATENDENTE, P.GERENTE, P.ADMIN},
    (S.PAGO, S.CANCELADO): {P.ATENDENTE, P.GERENTE, P.ADMIN},
    (S.EM_PREPARO, S.CANCELADO): {P.GERENTE, P.ADMIN},
}

TRANSICOES_AUTOMATICAS = {(S.AGUARDANDO_PAGAMENTO, S.PAGO)}


def validar_transicao(atual, novo, perfil, manual=True):
    atual, novo, perfil = S(atual), S(novo), P(perfil)
    if novo not in TRANSICOES[atual]:
        raise TransicaoInvalida(
            f"Não é possível mudar o pedido de {atual.value} para {novo.value}.",
            details=[{"field": "status", "issue": f"Permitidos a partir de {atual.value}: "
                      + (", ".join(sorted(x.value for x in TRANSICOES[atual])) or "nenhum (estado final)")}],
        )
    if manual and (atual, novo) in TRANSICOES_AUTOMATICAS:
        raise TransicaoInvalida(
            "O status PAGO é definido apenas pela confirmação do pagamento.",
            details=[{"field": "status", "issue": "Use POST /pagamentos"}],
        )
    if manual:
        permitidos = PERFIS_POR_TRANSICAO.get((atual, novo), set())
        if perfil not in permitidos:
            raise PermissaoNegada(
                f"O perfil {perfil.value} não pode mudar o pedido de {atual.value} para {novo.value}.",
            )


CANAIS_POR_PERFIL = {
    P.CLIENTE: {CanalPedido.APP, CanalPedido.WEB, CanalPedido.TOTEM, CanalPedido.PICKUP},
    P.ATENDENTE: {CanalPedido.BALCAO},
    P.GERENTE: {CanalPedido.BALCAO},
}


def validar_canal(canal, perfil):
    if canal in (None, ""):
        raise ValidacaoErro("O campo canalPedido é obrigatório.",
                            details=[{"field": "canalPedido", "issue": "obrigatório"}])
    if canal not in CanalPedido.valores():
        raise ValidacaoErro("Canal de pedido inválido.",
                            details=[{"field": "canalPedido",
                                      "issue": f"Valores aceitos: {', '.join(CanalPedido.valores())}"}])
    permitidos = CANAIS_POR_PERFIL.get(P(perfil), set())
    if CanalPedido(canal) not in permitidos:
        raise PermissaoNegada(
            f"O perfil {perfil} não pode abrir pedidos pelo canal {canal}.",
            details=[{"field": "canalPedido",
                      "issue": "Permitidos: " + (", ".join(sorted(c.value for c in permitidos)) or "nenhum")}],
        )
    return CanalPedido(canal)


CENTAVO = Decimal("0.01")
PONTOS_POR_REAL = 1
VALOR_POR_PONTO = Decimal("0.05")  # 100 pontos = R$ 5,00
MULTIPLO_RESGATE = 100
PERCENTUAL_MAX_RESGATE = Decimal("0.50")


def dinheiro(valor):
    return Decimal(valor).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def calcular_desconto_promocao(subtotal, tipo, valor):
    subtotal = Decimal(subtotal)
    if TipoPromocao(tipo) == TipoPromocao.PERCENTUAL:
        desconto = subtotal * Decimal(valor) / Decimal(100)
    else:
        desconto = Decimal(valor)
    return dinheiro(min(desconto, subtotal))


def validar_resgate(pontos, saldo, valor_base):
    if pontos <= 0:
        return Decimal("0.00")
    if pontos % MULTIPLO_RESGATE != 0:
        raise ValidacaoErro("Resgate deve ser em múltiplos de 100 pontos.",
                            details=[{"field": "pontosResgatar", "issue": "múltiplo de 100"}])
    if pontos > saldo:
        raise ValidacaoErro("Saldo de pontos insuficiente.", codigo="SALDO_PONTOS_INSUFICIENTE",
                            details=[{"field": "pontosResgatar", "issue": f"Saldo disponível: {saldo}"}])
    desconto = dinheiro(Decimal(pontos) * VALOR_POR_PONTO)
    limite = dinheiro(Decimal(valor_base) * PERCENTUAL_MAX_RESGATE)
    if desconto > limite:
        raise ValidacaoErro("Os pontos podem cobrir no máximo 50% do valor do pedido.",
                            codigo="LIMITE_RESGATE_EXCEDIDO",
                            details=[{"field": "pontosResgatar", "issue": f"Desconto máximo: R$ {limite}"}])
    return desconto


def calcular_pontos_ganhos(total_pago):
    return int(Decimal(total_pago).to_integral_value(rounding=ROUND_DOWN)) * PONTOS_POR_REAL


def mascarar_email(email):
    if not email or "@" not in email:
        return email
    nome, dominio = email.split("@", 1)
    return f"{nome[:2]}***@{dominio}"
