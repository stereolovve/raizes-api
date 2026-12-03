import uuid

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from raizes.domain.enums import FinalidadeConsentimento, Perfil, StatusPedido
from raizes.domain.excecoes import ErroDominio, PermissaoNegada, RegraNegocio, ValidacaoErro
from raizes.infrastructure.models import Consentimento, ContaFidelidade, Pedido, Usuario

from . import auditoria, contexto, escopo, fidelidade
from .auditoria import Acao

VERSAO_TERMOS = "1.0"


class CredenciaisInvalidas(ErroDominio):
    status_http = 401
    codigo = "CREDENCIAIS_INVALIDAS"


def _validar_senha(senha, usuario=None):
    try:
        password_validation.validate_password(senha, usuario)
    except DjangoValidationError as exc:
        raise ValidacaoErro("Senha fraca.", codigo="SENHA_FRACA",
                            details=[{"field": "senha", "issue": m} for m in exc.messages])


def _email_em_uso(email):
    if Usuario.objects.filter(email__iexact=email).exists():
        raise RegraNegocio("E-mail já cadastrado.", codigo="EMAIL_JA_CADASTRADO",
                           details=[{"field": "email", "issue": "já cadastrado"}])


def registrar_cliente(dados, canal=""):
    if not dados.get("aceiteTermos"):
        raise ValidacaoErro("É necessário aceitar os termos de uso e a política de privacidade.",
                            details=[{"field": "aceiteTermos", "issue": "deve ser true"}])
    _email_em_uso(dados["email"])
    _validar_senha(dados["senha"])
    with transaction.atomic():
        cliente = Usuario.objects.create_user(
            email=dados["email"], password=dados["senha"], nome=dados["nome"].strip(),
            telefone=dados.get("telefone") or None, perfil=Perfil.CLIENTE.value,
            aceite_termos_em=timezone.now(), versao_termos=VERSAO_TERMOS)
        auditoria.registrar(Acao.USUARIO_CRIADO, cliente, "Usuario", cliente.pk, perfil=cliente.perfil, canal=canal)
        if dados.get("consentimentoFidelidade"):
            fidelidade.aderir(cliente, canal=canal)
        if dados.get("consentimentoMarketing"):
            Consentimento.objects.create(usuario=cliente, finalidade=FinalidadeConsentimento.MARKETING.value,
                                         concedido=True, versao_termo=VERSAO_TERMOS, canal=canal, ip=contexto.ip())
    return cliente


def criar_membro_equipe(autor, dados):
    perfil = dados["perfil"]
    unidade_id = dados.get("unidadeId")
    if autor.perfil == Perfil.GERENTE.value:
        if perfil not in (Perfil.ATENDENTE.value, Perfil.COZINHA.value):
            raise PermissaoNegada("Gerente só cadastra ATENDENTE ou COZINHA.",
                                  details=[{"field": "perfil", "issue": "não permitido para GERENTE"}])
        unidade_id = unidade_id or autor.unidade_id
        escopo.exigir_unidade_do_usuario(autor, unidade_id)
    if perfil in escopo.EQUIPE_DE_UNIDADE and not unidade_id:
        raise ValidacaoErro("Informe a unidade de lotação.", details=[{"field": "unidadeId", "issue": "obrigatório"}])
    unidade = escopo.obter_unidade(unidade_id) if unidade_id else None
    _email_em_uso(dados["email"])
    _validar_senha(dados["senha"])
    usuario = Usuario.objects.create_user(email=dados["email"], password=dados["senha"], nome=dados["nome"],
                                          telefone=dados.get("telefone") or None, perfil=perfil, unidade=unidade,
                                          aceite_termos_em=timezone.now(), versao_termos=VERSAO_TERMOS)
    auditoria.registrar(Acao.USUARIO_CRIADO, autor, "Usuario", usuario.pk, unidade=unidade, perfil=perfil)
    return usuario


def autenticar(email, senha):
    usuario = Usuario.objects.filter(email__iexact=(email or "").strip()).first()
    if not usuario or not usuario.is_active or not usuario.check_password(senha):
        # mesma resposta para e-mail inexistente e senha errada
        auditoria.registrar(Acao.LOGIN_FALHA, None, "Usuario", usuario.pk if usuario else "",
                            emailInformado=_mascara(email))
        raise CredenciaisInvalidas("E-mail ou senha inválidos.")
    usuario.last_login = timezone.now()
    usuario.save(update_fields=["last_login"])
    refresh = RefreshToken.for_user(usuario)
    refresh["perfil"] = usuario.perfil
    refresh["unidadeId"] = usuario.unidade_id
    auditoria.registrar(Acao.LOGIN_SUCESSO, usuario, "Usuario", usuario.pk, unidade=usuario.unidade)
    return usuario, refresh


def _mascara(email):
    from raizes.domain.regras import mascarar_email
    return mascarar_email((email or "").strip().lower())


def logout(usuario, refresh_token):
    try:
        RefreshToken(refresh_token).blacklist()
    except Exception:
        raise ValidacaoErro("Refresh token inválido ou já encerrado.", codigo="TOKEN_INVALIDO",
                            details=[{"field": "refreshToken", "issue": "inválido"}])
    auditoria.registrar(Acao.LOGOUT, usuario, "Usuario", usuario.pk)


def exportar_dados(usuario):
    conta = ContaFidelidade.objects.filter(cliente=usuario).first()
    dados = {
        "titular": {"id": usuario.pk, "nome": usuario.nome, "email": usuario.email, "telefone": usuario.telefone,
                    "perfil": usuario.perfil, "criadoEm": usuario.criado_em, "aceiteTermosEm": usuario.aceite_termos_em,
                    "versaoTermos": usuario.versao_termos},
        "consentimentos": [{"finalidade": c.finalidade, "concedido": c.concedido, "versaoTermo": c.versao_termo,
                            "canal": c.canal, "registradoEm": c.criado_em} for c in usuario.consentimentos.all()],
        "fidelidade": None if not conta else {
            "ativa": conta.ativa, "saldoPontos": conta.saldo_pontos,
            "movimentos": [{"tipo": m.tipo, "pontos": m.pontos, "pedidoId": m.pedido_id, "em": m.criado_em}
                           for m in conta.movimentos.all()]},
        "pedidos": [{"id": p.pk, "unidade": p.unidade.nome, "canalPedido": p.canal_pedido, "status": p.status,
                     "total": str(p.total), "criadoEm": p.criado_em}
                    for p in Pedido.objects.filter(cliente=usuario).select_related("unidade")],
        "finalidades": {
            "cadastro": "Identificação e autenticação (execução de contrato — LGPD art. 7º, V)",
            "pedidos": "Processamento e entrega dos pedidos; guarda fiscal (art. 7º, II e V)",
            "fidelidade": "Acúmulo e resgate de pontos (consentimento — art. 7º, I)",
            "marketing": "Ofertas e campanhas (consentimento — art. 7º, I)",
        },
    }
    auditoria.registrar(Acao.DADOS_PESSOAIS_EXPORTADOS, usuario, "Usuario", usuario.pk)
    return dados


def registrar_consentimento(usuario, finalidade, concedido):
    if finalidade == FinalidadeConsentimento.FIDELIDADE.value:
        if concedido:
            fidelidade.aderir(usuario)
        else:
            fidelidade.revogar(usuario)
        return
    Consentimento.objects.create(usuario=usuario, finalidade=finalidade, concedido=concedido,
                                 versao_termo=VERSAO_TERMOS, ip=contexto.ip())
    auditoria.registrar(Acao.CONSENTIMENTO_CONCEDIDO if concedido else Acao.CONSENTIMENTO_REVOGADO, usuario,
                        "Consentimento", usuario.pk, finalidade=finalidade)


def consentimentos_vigentes(usuario):
    vigentes = {}
    for c in usuario.consentimentos.order_by("criado_em", "id"):
        vigentes[c.finalidade] = {"finalidade": c.finalidade, "concedido": c.concedido,
                                  "versaoTermo": c.versao_termo, "atualizadoEm": c.criado_em}
    for f in FinalidadeConsentimento.valores():
        vigentes.setdefault(f, {"finalidade": f, "concedido": False, "versaoTermo": None, "atualizadoEm": None})
    return list(vigentes.values())


ABERTOS = [StatusPedido.AGUARDANDO_PAGAMENTO.value, StatusPedido.PAGO.value, StatusPedido.EM_PREPARO.value,
           StatusPedido.PRONTO.value]


def anonimizar_conta(usuario):
    # pedidos ficam (obrigação fiscal), mas sem dado que identifique o titular
    if usuario.perfil != Perfil.CLIENTE.value:
        raise PermissaoNegada("Contas da equipe são encerradas pelo administrador.")
    if Pedido.objects.filter(cliente=usuario, status__in=ABERTOS).exists():
        raise RegraNegocio("Há pedidos em andamento. Conclua ou cancele antes de excluir a conta.",
                           codigo="PEDIDOS_EM_ANDAMENTO")
    with transaction.atomic():
        usuario.nome = "Titular anonimizado"
        usuario.email = f"anonimo-{uuid.uuid4().hex[:12]}@anonimizado.invalid"
        usuario.telefone = None
        usuario.is_active = False
        usuario.anonimizado_em = timezone.now()
        usuario.set_unusable_password()
        usuario.save()
        ContaFidelidade.objects.filter(cliente=usuario).update(ativa=False, saldo_pontos=0)
        Consentimento.objects.filter(usuario=usuario).update(ip=None)
        for token in OutstandingToken.objects.filter(user=usuario):
            BlacklistedToken.objects.get_or_create(token=token)
        auditoria.registrar(Acao.CONTA_ANONIMIZADA, None, "Usuario", usuario.pk)
