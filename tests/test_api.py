import uuid

from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from raizes.infrastructure.models import Estoque, LogAuditoria, Produto, Unidade

API = "/api/v1"


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed", verbosity=0)
        cls.matriz = Unidade.objects.get(tipo="MATRIZ")
        cls.fortaleza = Unidade.objects.get(cidade="Fortaleza")
        cls.cuscuz = Produto.objects.get(nome="Cuscuz Completo")
        cls.suco = Produto.objects.get(nome__startswith="Suco de Cajá")
        cls.combo = Produto.objects.get(nome="Combo Sertanejo")
        cls.acaraje = Produto.objects.get(nome="Acarajé")

    def cliente_api(self, email=None, senha=None):
        c = APIClient()
        if email:
            r = c.post(f"{API}/auth/login", {"email": email, "senha": senha}, format="json")
            self.assertEqual(r.status_code, 200, r.content)
            c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['accessToken']}")
        return c

    def como(self, perfil):
        contas = {"cliente": ("cliente@raizes.com", "Cliente@123"), "cliente2": ("cliente2@raizes.com", "Cliente@123"),
                  "atendente": ("atendente@raizes.com", "Atendente@123"), "cozinha": ("cozinha@raizes.com", "Cozinha@123"),
                  "gerente": ("gerente@raizes.com", "Gerente@123"), "admin": ("admin@raizes.com", "Admin@123"),
                  "gerente_fortaleza": ("gerente.fortaleza@raizes.com", "Gerente@123")}
        return self.cliente_api(*contas[perfil])

    def pedido_valido(self, canal="TOTEM", qtd=2, **extra):
        corpo = {"unidadeId": self.matriz.pk, "canalPedido": canal, "formaPagamento": "PIX",
                 "itens": [{"produtoId": self.cuscuz.pk, "quantidade": qtd}, {"produtoId": self.suco.pk, "quantidade": 1}]}
        corpo.update(extra)
        return corpo

    def criar_pedido(self, api=None, **extra):
        r = (api or self.como("cliente")).post(f"{API}/pedidos", self.pedido_valido(**extra), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def pagar(self, api, pedido_id, simular="APROVADO", chave=None):
        return api.post(f"{API}/pagamentos", {"pedidoId": pedido_id, "simularResultado": simular}, format="json",
                        HTTP_IDEMPOTENCY_KEY=chave or str(uuid.uuid4()))

    def assertErroPadrao(self, r, status, codigo):
        self.assertEqual(r.status_code, status, r.content)
        corpo = r.json()
        self.assertEqual(set(corpo), {"error", "message", "details", "timestamp", "path", "requestId"})
        self.assertEqual(corpo["error"], codigo)
        return corpo


class AutenticacaoTests(Base):
    def test_T01_login_valido(self):
        r = APIClient().post(f"{API}/auth/login", {"email": "cliente@raizes.com", "senha": "Cliente@123"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertIn("accessToken", r.json())
        self.assertEqual(r.json()["user"]["perfil"], "CLIENTE")

    def test_T02_login_senha_errada(self):
        r = APIClient().post(f"{API}/auth/login", {"email": "cliente@raizes.com", "senha": "errada123"}, format="json")
        self.assertErroPadrao(r, 401, "CREDENCIAIS_INVALIDAS")
        self.assertTrue(LogAuditoria.objects.filter(acao="LOGIN_FALHA").exists())

    def test_T03_sem_token(self):
        self.assertErroPadrao(APIClient().get(f"{API}/pedidos"), 401, "NAO_AUTENTICADO")

    def test_T04_cliente_na_auditoria(self):
        self.assertErroPadrao(self.como("cliente").get(f"{API}/auditoria"), 403, "SEM_PERMISSAO")

    def test_T05_cozinha_movimenta_estoque(self):
        r = self.como("cozinha").post(f"{API}/estoque/movimentos", {"unidadeId": self.matriz.pk,
                                      "produtoId": self.cuscuz.pk, "tipo": "ENTRADA", "quantidade": 5}, format="json")
        self.assertErroPadrao(r, 403, "SEM_PERMISSAO")

    def test_T32_registro_nao_expoe_senha(self):
        r = APIClient().post(f"{API}/auth/registro", {"nome": "Ana", "email": "ana@ex.com", "senha": "Forte@2026",
                                                       "aceiteTermos": True}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertNotIn("senha", r.json())
        self.assertNotIn("password", r.json())

    def test_token_invalido(self):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION="Bearer abc.def.ghi")
        self.assertErroPadrao(c.get(f"{API}/pedidos"), 401, "TOKEN_INVALIDO")


class ValidacaoTests(Base):
    def test_T06_email_invalido(self):
        r = APIClient().post(f"{API}/auth/registro", {"nome": "Ana", "email": "ana-sem-arroba", "senha": "Forte@2026",
                                                       "aceiteTermos": True}, format="json")
        corpo = self.assertErroPadrao(r, 422, "VALIDACAO")
        self.assertEqual(corpo["details"][0]["field"], "email")

    def test_T07_sem_canal(self):
        corpo = self.pedido_valido()
        del corpo["canalPedido"]
        r = self.como("cliente").post(f"{API}/pedidos", corpo, format="json")
        self.assertEqual(self.assertErroPadrao(r, 422, "VALIDACAO")["details"][0]["field"], "canalPedido")

    def test_T33_json_malformado(self):
        r = self.como("cliente").post(f"{API}/pedidos", data='{"unidadeId": 1,', content_type="application/json")
        self.assertErroPadrao(r, 400, "JSON_INVALIDO")

    def test_canal_invalido(self):
        r = self.como("cliente").post(f"{API}/pedidos", self.pedido_valido(canal="FAX"), format="json")
        self.assertErroPadrao(r, 422, "VALIDACAO")

    def test_T08_quantidade_negativa(self):
        r = self.como("cliente").post(f"{API}/pedidos", self.pedido_valido(qtd=-1), format="json")
        self.assertEqual(self.assertErroPadrao(r, 422, "VALIDACAO")["details"][0]["field"], "itens[0].quantidade")


class PedidoTests(Base):
    def test_T09_cardapio_publico(self):
        r = APIClient().get(f"{API}/unidades/{self.matriz.pk}/cardapio")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["total"], 9)

    def test_T10_criar_pedido_reserva_estoque(self):
        antes = Estoque.objects.get(unidade=self.matriz, produto=self.cuscuz).quantidade
        p = self.criar_pedido()
        self.assertEqual(p["status"], "AGUARDANDO_PAGAMENTO")
        self.assertEqual(p["canalPedido"], "TOTEM")
        self.assertEqual(p["total"], 47.3)
        self.assertEqual(Estoque.objects.get(unidade=self.matriz, produto=self.cuscuz).quantidade, antes - 2)

    def test_T11_produto_inexistente(self):
        corpo = self.pedido_valido()
        corpo["itens"] = [{"produtoId": 999, "quantidade": 1}]
        self.assertErroPadrao(self.como("cliente").post(f"{API}/pedidos", corpo, format="json"), 404,
                              "PRODUTO_NAO_ENCONTRADO")

    def test_T12_unidade_inexistente(self):
        r = self.como("cliente").post(f"{API}/pedidos", self.pedido_valido(unidadeId=999), format="json")
        self.assertErroPadrao(r, 404, "UNIDADE_NAO_ENCONTRADA")

    def test_produto_fora_do_cardapio_da_unidade(self):
        corpo = self.pedido_valido()
        corpo["itens"] = [{"produtoId": self.acaraje.pk, "quantidade": 1}]
        self.assertErroPadrao(self.como("cliente").post(f"{API}/pedidos", corpo, format="json"), 404,
                              "PRODUTO_FORA_DO_CARDAPIO")

    def test_T13_estoque_insuficiente(self):
        corpo = self.pedido_valido()
        corpo["itens"] = [{"produtoId": self.combo.pk, "quantidade": 3}]
        r = self.como("cliente").post(f"{API}/pedidos", corpo, format="json")
        self.assertIn("disponível 2", self.assertErroPadrao(r, 409, "ESTOQUE_INSUFICIENTE")["details"][0]["issue"])

    def test_T22_atendente_balcao_e_T23_filtro_canal(self):
        p = self.criar_pedido(self.como("atendente"), canal="BALCAO")
        self.assertEqual(p["canalPedido"], "BALCAO")
        self.criar_pedido(canal="APP")
        r = self.como("gerente").get(f"{API}/pedidos?canalPedido=BALCAO")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["total"] >= 1)
        self.assertTrue(all(x["canalPedido"] == "BALCAO" for x in r.json()["data"]))

    def test_cliente_nao_usa_balcao(self):
        r = self.como("cliente").post(f"{API}/pedidos", self.pedido_valido(canal="BALCAO"), format="json")
        self.assertErroPadrao(r, 403, "SEM_PERMISSAO")

    def test_T26_cancelar_devolve_estoque(self):
        antes = Estoque.objects.get(unidade=self.matriz, produto=self.cuscuz).quantidade
        cli = self.como("cliente")
        p = self.criar_pedido(cli)
        r = cli.post(f"{API}/pedidos/{p['id']}/cancelamento", {"motivo": "Desisti"}, format="json")
        self.assertEqual(r.json()["status"], "CANCELADO")
        self.assertEqual(Estoque.objects.get(unidade=self.matriz, produto=self.cuscuz).quantidade, antes)

    def test_T27_promocao_expirada(self):
        r = self.como("cliente").post(f"{API}/pedidos", self.pedido_valido(codigoPromocao="SAOJOAO"), format="json")
        self.assertErroPadrao(r, 422, "PROMOCAO_INVALIDA")

    def test_promocao_e_resgate(self):
        p = self.criar_pedido(codigoPromocao="BEMVINDO10", pontosResgatar=100)
        self.assertEqual(p["descontoPromocao"], 4.73)
        self.assertEqual(p["descontoFidelidade"], 5.0)
        self.assertEqual(p["total"], 37.57)

    def test_T25_resgate_sem_adesao(self):
        r = self.como("cliente2").post(f"{API}/pedidos", self.pedido_valido(pontosResgatar=100), format="json")
        self.assertErroPadrao(r, 422, "FIDELIDADE_SEM_ADESAO")

    def test_pedido_de_outro_cliente_nao_aparece(self):
        p = self.criar_pedido()
        self.assertErroPadrao(self.como("cliente2").get(f"{API}/pedidos/{p['id']}"), 404, "PEDIDO_NAO_ENCONTRADO")


class PagamentoEStatusTests(Base):
    def test_T14_T15_aprovado_e_idempotencia(self):
        cli = self.como("cliente")
        p = self.criar_pedido(cli)
        chave = str(uuid.uuid4())
        r = self.pagar(cli, p["id"], chave=chave)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["pagamento"]["status"], "APROVADO")
        self.assertEqual(r.json()["pedido"]["status"], "PAGO")
        r2 = self.pagar(cli, p["id"], chave=chave)
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.json()["idempotente"])
        self.assertEqual(r2.json()["pagamento"]["id"], r.json()["pagamento"]["id"])
        saldo = cli.get(f"{API}/fidelidade/saldo").json()["saldoPontos"]
        self.assertEqual(saldo, 300 + 47)

    def test_T16_recusado(self):
        cli = self.como("cliente")
        p = self.criar_pedido(cli)
        corpo = self.assertErroPadrao(self.pagar(cli, p["id"], "RECUSADO"), 402, "PAGAMENTO_RECUSADO")
        self.assertIn({"field": "pedidoStatus", "issue": "AGUARDANDO_PAGAMENTO"}, corpo["details"])
        self.assertEqual(self.pagar(cli, p["id"]).status_code, 201)  # nova tentativa com nova chave

    def test_T17_gateway_indisponivel(self):
        cli = self.como("cliente")
        p = self.criar_pedido(cli)
        self.assertErroPadrao(self.pagar(cli, p["id"], "ERRO_GATEWAY"), 503, "GATEWAY_PAGAMENTO_INDISPONIVEL")
        self.assertEqual(cli.get(f"{API}/pedidos/{p['id']}").json()["status"], "AGUARDANDO_PAGAMENTO")

    def test_sem_idempotency_key(self):
        cli = self.como("cliente")
        p = self.criar_pedido(cli)
        r = cli.post(f"{API}/pagamentos", {"pedidoId": p["id"]}, format="json")
        self.assertErroPadrao(r, 422, "IDEMPOTENCY_KEY_OBRIGATORIA")

    def test_T18_a_T21_ciclo_de_status_e_T24_auditoria(self):
        cli = self.como("cliente")
        p = self.criar_pedido(cli)
        self.pagar(cli, p["id"])
        cozinha, atendente = self.como("cozinha"), self.como("atendente")
        url = f"{API}/pedidos/{p['id']}/status"
        self.assertEqual(cozinha.patch(url, {"status": "EM_PREPARO"}, format="json").json()["status"], "EM_PREPARO")
        self.assertEqual(cozinha.patch(url, {"status": "PRONTO"}, format="json").json()["status"], "PRONTO")
        self.assertEqual(atendente.patch(url, {"status": "ENTREGUE"}, format="json").json()["status"], "ENTREGUE")
        self.assertErroPadrao(cozinha.patch(url, {"status": "EM_PREPARO"}, format="json"), 409,
                              "TRANSICAO_STATUS_INVALIDA")
        r = self.como("gerente").get(f"{API}/auditoria?entidade=Pedido&entidadeId={p['id']}")
        acoes = {x["acao"] for x in r.json()["data"]}
        self.assertTrue({"PEDIDO_CRIADO", "PEDIDO_STATUS_ALTERADO"} <= acoes)
        hist = cli.get(f"{API}/pedidos/{p['id']}").json()["historico"]
        self.assertEqual([h["para"] for h in hist], ["AGUARDANDO_PAGAMENTO", "PAGO", "EM_PREPARO", "PRONTO", "ENTREGUE"])

    def test_T31_pagar_pedido_ja_pago(self):
        cli = self.como("cliente")
        p = self.criar_pedido(cli)
        self.pagar(cli, p["id"])
        self.assertErroPadrao(self.pagar(cli, p["id"]), 409, "PEDIDO_JA_PAGO")

    def test_atendente_nao_poe_em_preparo(self):
        cli = self.como("cliente")
        p = self.criar_pedido(cli)
        self.pagar(cli, p["id"])
        r = self.como("atendente").patch(f"{API}/pedidos/{p['id']}/status", {"status": "EM_PREPARO"}, format="json")
        self.assertErroPadrao(r, 403, "SEM_PERMISSAO")

    def test_cancelar_pago_estorna_pontos(self):
        cli = self.como("cliente")
        p = self.criar_pedido(cli)
        self.pagar(cli, p["id"])
        r = self.como("gerente").post(f"{API}/pedidos/{p['id']}/cancelamento", {"motivo": "Cliente desistiu"},
                                      format="json")
        self.assertEqual(r.json()["status"], "CANCELADO")
        self.assertEqual(cli.get(f"{API}/fidelidade/saldo").json()["saldoPontos"], 300)


class GestaoELgpdTests(Base):
    def test_T28_exportar_dados(self):
        r = self.como("cliente").get(f"{API}/lgpd/meus-dados")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("password", str(r.json()))
        self.assertTrue(LogAuditoria.objects.filter(acao="DADOS_PESSOAIS_EXPORTADOS").exists())

    def test_T29_relatorio_por_canal(self):
        cli = self.como("cliente")
        self.pagar(cli, self.criar_pedido(cli, canal="APP")["id"])
        r = self.como("gerente").get(f"{API}/relatorios/pedidos-por-canal")
        self.assertEqual(r.status_code, 200)
        self.assertIn("APP", [x["canalPedido"] for x in r.json()["data"]])

    def test_T30_gerente_outra_unidade(self):
        r = self.como("gerente_fortaleza").get(f"{API}/estoque?unidadeId={self.matriz.pk}")
        self.assertErroPadrao(r, 403, "SEM_PERMISSAO")

    def test_movimento_estoque_gerente(self):
        r = self.como("gerente").post(f"{API}/estoque/movimentos", {"unidadeId": self.matriz.pk,
                                      "produtoId": self.combo.pk, "tipo": "ENTRADA", "quantidade": 10,
                                      "motivo": "Reposição"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["saldoApos"], 12)

    def test_anonimizacao(self):
        r = APIClient().post(f"{API}/auth/registro", {"nome": "Bia", "email": "bia@ex.com", "senha": "Forte@2026",
                                                       "aceiteTermos": True}, format="json")
        api = self.cliente_api("bia@ex.com", "Forte@2026")
        self.assertEqual(api.delete(f"{API}/lgpd/minha-conta").status_code, 204)
        self.assertErroPadrao(APIClient().post(f"{API}/auth/login", {"email": "bia@ex.com", "senha": "Forte@2026"},
                                               format="json"), 401, "CREDENCIAIS_INVALIDAS")
        self.assertEqual(r.status_code, 201)

    def test_rota_inexistente_erro_padrao(self):
        self.assertErroPadrao(APIClient().get("/api/v1/nao-existe"), 404, "NAO_ENCONTRADO")

    def test_paginacao(self):
        r = APIClient().get(f"{API}/produtos?page=2&limit=3")
        self.assertEqual((r.json()["page"], r.json()["limit"], r.json()["total"], r.json()["totalPages"]), (2, 3, 10, 4))
