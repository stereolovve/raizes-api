import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from django.conf import settings
from django.utils import timezone


class GatewayTimeout(Exception):
    pass


@dataclass
class RespostaGateway:
    status: str
    transacao_id: str = ""
    codigo_motivo: str = ""
    mensagem: str = ""
    payload: dict = field(default_factory=dict)


class PagamentoMockGateway:
    nome = "raizes-pay-mock"

    def cobrar(self, *, referencia, valor, forma, simular=None):
        valor = Decimal(valor)
        enviado = {"referencia": referencia, "valor": str(valor), "moeda": "BRL", "forma": forma}

        if simular == "ERRO_GATEWAY":
            raise GatewayTimeout("Tempo de resposta do gateway excedido (simulado).")

        if simular == "RECUSADO" or (simular is None and valor > Decimal(settings.PAGAMENTO_MOCK_LIMITE_APROVACAO)):
            codigo = "SALDO_INSUFICIENTE" if simular == "RECUSADO" else "LIMITE_EXCEDIDO"
            return RespostaGateway(
                status="RECUSADO", codigo_motivo=codigo, mensagem="Transação não autorizada pelo emissor.",
                payload={"gateway": self.nome, "enviado": enviado, "status": "DECLINED", "reason": codigo,
                         "processedAt": timezone.now().isoformat()},
            )

        transacao = f"MOCK-{uuid.uuid4().hex[:12].upper()}"
        return RespostaGateway(
            status="APROVADO", transacao_id=transacao, mensagem="Transação autorizada.",
            payload={"gateway": self.nome, "enviado": enviado, "status": "AUTHORIZED", "transactionId": transacao,
                     "authorizationCode": transacao[-6:], "processedAt": timezone.now().isoformat()},
        )
