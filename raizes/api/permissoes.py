from rest_framework.permissions import BasePermission

from raizes.domain.enums import Perfil


def Perfis(*perfis):
    nomes = {p.value if isinstance(p, Perfil) else p for p in perfis}

    class _Perfis(BasePermission):
        message = f"Acesso restrito aos perfis: {', '.join(sorted(nomes))}."

        def has_permission(self, request, view):
            u = request.user
            return bool(u and getattr(u, "is_authenticated", False) and u.perfil in nomes)

    _Perfis.__name__ = "Perfis_" + "_".join(sorted(nomes))
    return _Perfis


EQUIPE = (Perfil.ATENDENTE, Perfil.COZINHA, Perfil.GERENTE, Perfil.ADMIN)
GESTAO = (Perfil.GERENTE, Perfil.ADMIN)
