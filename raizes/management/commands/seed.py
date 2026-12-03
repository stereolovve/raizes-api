from datetime import timedelta
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from raizes.application import fidelidade
from raizes.domain.enums import FinalidadeConsentimento, TipoMovimentoFidelidade
from raizes.infrastructure.models import (Consentimento, Estoque, ItemCardapio, MovimentoFidelidade, Produto,
                                          Promocao, Unidade, Usuario)

UNIDADES = [
    ("Raízes Recife Boa Viagem (Matriz)", "MATRIZ", "Recife", "PE", "Av. Boa Viagem, 1000"),
    ("Raízes Fortaleza Aldeota", "FRANQUIA", "Fortaleza", "CE", "Rua Monsenhor Bruno, 500"),
    ("Raízes Salvador Rio Vermelho", "FRANQUIA", "Salvador", "BA", "Rua da Paciência, 120"),
]

PRODUTOS = [
    ("Cuscuz Completo", "Cuscuz de milho com ovo, queijo coalho e charque", "PRATO", "18.90"),
    ("Tapioca de Carne de Sol", "Tapioca com carne de sol desfiada e queijo coalho", "TAPIOCA", "22.50"),
    ("Tapioca de Frango com Requeijão", "Frango desfiado temperado e requeijão cremoso", "TAPIOCA", "19.90"),
    ("Baião de Dois", "Arroz, feijão verde, queijo coalho e nata — porção individual", "PRATO", "29.90"),
    ("Suco de Cajá 500 ml", "Suco natural da fruta", "BEBIDA", "9.50"),
    ("Caldo de Cana 400 ml", "Caldo de cana gelado com limão", "BEBIDA", "8.00"),
    ("Bolo de Rolo (fatia)", "Bolo de rolo pernambucano com goiabada", "SOBREMESA", "12.00"),
    ("Sanduíche de Carne de Sol", "Pão brioche, carne de sol, queijo coalho e manteiga de garrafa", "LANCHE", "24.90"),
    ("Combo Sertanejo", "Sanduíche de carne de sol + suco de cajá + bolo de rolo", "COMBO", "45.90"),
    ("Acarajé", "Acarajé com vatapá, caruru e camarão", "LANCHE", "16.00"),
]

# índice da unidade -> {índice do produto: (acréscimo no preço, estoque)}
OFERTA = {
    0: {i: (Decimal("0"), 50) for i in range(9)},
    1: {i: (Decimal("1.00"), 40) for i in range(9)},
    2: {**{i: (Decimal("0.50"), 30) for i in (0, 1, 2, 4, 6, 7)}, 9: (Decimal("0"), 25)},
}
OFERTA[0][8] = (Decimal("0"), 2)  # pouco estoque de propósito (teste do 409)

USUARIOS = [
    ("Administrador da Rede", "admin@raizes.com", "Admin@123", "ADMIN", None),
    ("Gerente Recife", "gerente@raizes.com", "Gerente@123", "GERENTE", 0),
    ("Atendente Recife", "atendente@raizes.com", "Atendente@123", "ATENDENTE", 0),
    ("Cozinha Recife", "cozinha@raizes.com", "Cozinha@123", "COZINHA", 0),
    ("Gerente Fortaleza", "gerente.fortaleza@raizes.com", "Gerente@123", "GERENTE", 1),
    ("Maria Clara Souza", "cliente@raizes.com", "Cliente@123", "CLIENTE", None),
    ("João Pedro Lima", "cliente2@raizes.com", "Cliente@123", "CLIENTE", None),
]


class Command(BaseCommand):
    help = "Cria dados de demonstração (unidades, cardápio, estoque, usuários, promoções)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Apaga todos os dados antes de popular")

    def handle(self, *args, **opts):
        if opts["reset"]:
            call_command("flush", interactive=False, verbosity=0)
        elif Unidade.objects.exists():
            self.stdout.write("Banco já possui dados; use --reset para recriar.")
            return
        with transaction.atomic():
            unidades = [Unidade.objects.create(nome=n, tipo=t, cidade=c, uf=uf, endereco=e)
                        for n, t, c, uf, e in UNIDADES]
            produtos = [Produto.objects.create(nome=n, descricao=d, categoria=c, preco_base=Decimal(p))
                        for n, d, c, p in PRODUTOS]
            for ui, oferta in OFERTA.items():
                for pi, (ajuste, qtd) in oferta.items():
                    ItemCardapio.objects.create(unidade=unidades[ui], produto=produtos[pi],
                                                preco=produtos[pi].preco_base + ajuste)
                    Estoque.objects.create(unidade=unidades[ui], produto=produtos[pi], quantidade=qtd,
                                           estoque_minimo=5 if qtd > 5 else 0)
            agora = timezone.now()
            for nome, email, senha, perfil, ui in USUARIOS:
                Usuario.objects.create_user(email=email, password=senha, nome=nome, perfil=perfil,
                                            unidade=unidades[ui] if ui is not None else None,
                                            aceite_termos_em=agora, versao_termos="1.0")
            cliente = Usuario.objects.get(email="cliente@raizes.com")
            conta = fidelidade.aderir(cliente, canal="APP")
            conta.saldo_pontos = 300
            conta.save()
            MovimentoFidelidade.objects.create(conta=conta, tipo=TipoMovimentoFidelidade.ACUMULO.value, pontos=300,
                                               saldo_apos=300)
            Consentimento.objects.create(usuario=cliente, finalidade=FinalidadeConsentimento.MARKETING.value,
                                         concedido=False, versao_termo="1.0", canal="APP")
            Promocao.objects.create(codigo="BEMVINDO10", descricao="10% de desconto em toda a rede",
                                    tipo="PERCENTUAL", valor=Decimal("10"), inicio=agora - timedelta(days=1),
                                    fim=agora + timedelta(days=365))
            Promocao.objects.create(codigo="FORTALEZA5", descricao="R$ 5 de desconto na unidade Aldeota",
                                    tipo="VALOR_FIXO", valor=Decimal("5"), valor_minimo_pedido=Decimal("30"),
                                    unidade=unidades[1], inicio=agora - timedelta(days=1),
                                    fim=agora + timedelta(days=365))
            Promocao.objects.create(codigo="SAOJOAO", descricao="Campanha de São João (encerrada)",
                                    tipo="PERCENTUAL", valor=Decimal("15"), inicio=agora - timedelta(days=200),
                                    fim=agora - timedelta(days=150))
        self.stdout.write(self.style.SUCCESS(
            "Seed aplicado: 3 unidades, 10 produtos, 7 usuários, 3 promoções."))
