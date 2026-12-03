from raizes.domain.enums import Perfil
from raizes.domain.excecoes import NaoEncontrado, PermissaoNegada
from raizes.infrastructure.models import Pedido, Unidade

EQUIPE_DE_UNIDADE = {Perfil.ATENDENTE.value, Perfil.COZINHA.value, Perfil.GERENTE.value}


def eh_admin(usuario):
    return usuario.perfil == Perfil.ADMIN.value


def exigir_unidade_do_usuario(usuario, unidade_id):
    if usuario.perfil in EQUIPE_DE_UNIDADE and usuario.unidade_id != int(unidade_id):
        raise PermissaoNegada("Você só pode operar dados da sua própria unidade.",
                              details=[{"field": "unidadeId", "issue": f"Sua unidade: {usuario.unidade_id}"}])


def obter_unidade(unidade_id, somente_ativa=True):
    try:
        unidade = Unidade.objects.get(pk=unidade_id)
    except (Unidade.DoesNotExist, ValueError, TypeError):
        raise NaoEncontrado(f"Unidade {unidade_id} não encontrada.", codigo="UNIDADE_NAO_ENCONTRADA")
    if somente_ativa and not unidade.ativa:
        raise NaoEncontrado(f"Unidade {unidade_id} não está ativa.", codigo="UNIDADE_NAO_ENCONTRADA")
    return unidade


def pedidos_visiveis(usuario):
    qs = Pedido.objects.select_related("unidade", "cliente").prefetch_related("itens")
    if usuario.perfil == Perfil.CLIENTE.value:
        return qs.filter(cliente=usuario)
    if usuario.perfil in EQUIPE_DE_UNIDADE:
        return qs.filter(unidade_id=usuario.unidade_id)
    return qs


def obter_pedido_visivel(usuario, pedido_id):
    # 404 em vez de 403 para não revelar que o pedido existe
    try:
        return pedidos_visiveis(usuario).get(pk=pedido_id)
    except (Pedido.DoesNotExist, ValueError, TypeError):
        raise NaoEncontrado(f"Pedido {pedido_id} não encontrado.", codigo="PEDIDO_NAO_ENCONTRADO")
