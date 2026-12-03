from decimal import Decimal
from unittest import TestCase

from raizes.domain import regras
from raizes.domain.excecoes import PermissaoNegada, TransicaoInvalida, ValidacaoErro


class MaquinaDeEstadosTests(TestCase):
    def test_fluxo_feliz_da_cozinha(self):
        regras.validar_transicao("PAGO", "EM_PREPARO", "COZINHA")
        regras.validar_transicao("EM_PREPARO", "PRONTO", "COZINHA")
        regras.validar_transicao("PRONTO", "ENTREGUE", "ATENDENTE")

    def test_pago_so_pelo_pagamento(self):
        with self.assertRaises(TransicaoInvalida):
            regras.validar_transicao("AGUARDANDO_PAGAMENTO", "PAGO", "ADMIN", manual=True)
        regras.validar_transicao("AGUARDANDO_PAGAMENTO", "PAGO", "CLIENTE", manual=False)

    def test_estado_final_nao_muda(self):
        with self.assertRaises(TransicaoInvalida):
            regras.validar_transicao("ENTREGUE", "EM_PREPARO", "ADMIN")
        with self.assertRaises(TransicaoInvalida):
            regras.validar_transicao("CANCELADO", "PAGO", "ADMIN", manual=False)

    def test_perfil_sem_permissao_na_transicao(self):
        with self.assertRaises(PermissaoNegada):
            regras.validar_transicao("PAGO", "EM_PREPARO", "ATENDENTE")
        with self.assertRaises(PermissaoNegada):
            regras.validar_transicao("PAGO", "CANCELADO", "CLIENTE")


class CanalTests(TestCase):
    def test_canal_obrigatorio_e_valido(self):
        with self.assertRaises(ValidacaoErro):
            regras.validar_canal(None, "CLIENTE")
        with self.assertRaises(ValidacaoErro):
            regras.validar_canal("FAX", "CLIENTE")

    def test_canal_por_perfil(self):
        self.assertEqual(regras.validar_canal("TOTEM", "CLIENTE").value, "TOTEM")
        self.assertEqual(regras.validar_canal("BALCAO", "ATENDENTE").value, "BALCAO")
        with self.assertRaises(PermissaoNegada):
            regras.validar_canal("BALCAO", "CLIENTE")
        with self.assertRaises(PermissaoNegada):
            regras.validar_canal("APP", "COZINHA")


class ValoresTests(TestCase):
    def test_desconto_percentual_e_fixo(self):
        self.assertEqual(regras.calcular_desconto_promocao(Decimal("47.30"), "PERCENTUAL", 10), Decimal("4.73"))
        self.assertEqual(regras.calcular_desconto_promocao(Decimal("3.00"), "VALOR_FIXO", 5), Decimal("3.00"))

    def test_resgate_de_pontos(self):
        self.assertEqual(regras.validar_resgate(100, 300, Decimal("40")), Decimal("5.00"))
        with self.assertRaises(ValidacaoErro):
            regras.validar_resgate(150, 300, Decimal("40"))   # não múltiplo
        with self.assertRaises(ValidacaoErro):
            regras.validar_resgate(400, 300, Decimal("100"))  # saldo
        with self.assertRaises(ValidacaoErro):
            regras.validar_resgate(300, 300, Decimal("20"))   # > 50%

    def test_pontos_ganhos_e_mascara(self):
        self.assertEqual(regras.calcular_pontos_ganhos(Decimal("37.99")), 37)
        self.assertEqual(regras.mascarar_email("maria@raizes.com"), "ma***@raizes.com")
