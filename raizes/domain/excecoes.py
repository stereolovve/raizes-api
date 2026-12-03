class ErroDominio(Exception):
    status_http = 400
    codigo = "ERRO"

    def __init__(self, mensagem, codigo=None, details=None):
        super().__init__(mensagem)
        self.mensagem = mensagem
        if codigo:
            self.codigo = codigo
        self.details = details or []


class ValidacaoErro(ErroDominio):
    status_http = 422
    codigo = "VALIDACAO"


class NaoEncontrado(ErroDominio):
    status_http = 404
    codigo = "NAO_ENCONTRADO"


class PermissaoNegada(ErroDominio):
    status_http = 403
    codigo = "SEM_PERMISSAO"


class RegraNegocio(ErroDominio):
    status_http = 409
    codigo = "REGRA_NEGOCIO"


class EstoqueInsuficiente(RegraNegocio):
    codigo = "ESTOQUE_INSUFICIENTE"


class TransicaoInvalida(RegraNegocio):
    codigo = "TRANSICAO_STATUS_INVALIDA"


class PagamentoRecusado(ErroDominio):
    status_http = 402
    codigo = "PAGAMENTO_RECUSADO"


class GatewayIndisponivel(ErroDominio):
    status_http = 503
    codigo = "GATEWAY_PAGAMENTO_INDISPONIVEL"
