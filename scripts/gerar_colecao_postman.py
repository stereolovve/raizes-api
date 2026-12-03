import json
import uuid
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent / "postman"

ERRO_PADRAO = """
pm.test("Erro no formato padrão", function () {
    const b = pm.response.json();
    pm.expect(b).to.have.all.keys("error", "message", "details", "timestamp", "path", "requestId");
});"""


def js(*linhas):
    return [l for bloco in linhas for l in bloco.strip("\n").split("\n")]


def status(codigo):
    return f'pm.test("Status {codigo}", function () {{ pm.response.to.have.status({codigo}); }});'


def erro(codigo, nome):
    return status(codigo) + ERRO_PADRAO + f"""
pm.test("error = {nome}", function () {{ pm.expect(pm.response.json().error).to.eql("{nome}"); }});"""


def req(nome, metodo, rota, token=None, corpo=None, testes="", pre="", headers=None, descricao="", bruto=None):
    h = [{"key": "Content-Type", "value": "application/json"}] if corpo is not None or bruto else []
    if token:
        h.append({"key": "Authorization", "value": "Bearer {{" + token + "}}"})
    for k, v in (headers or {}).items():
        h.append({"key": k, "value": v})
    item = {
        "name": nome,
        "request": {"method": metodo, "header": h, "url": {"raw": "{{baseUrl}}" + rota,
                                                          "host": ["{{baseUrl}}"],
                                                          "path": [p for p in rota.split("?")[0].split("/") if p],
                                                          **({"query": [{"key": kv.split("=")[0], "value": kv.split("=")[1]}
                                                                        for kv in rota.split("?")[1].split("&")]}
                                                             if "?" in rota else {})},
                    "description": descricao},
        "event": [],
    }
    if bruto:
        item["request"]["body"] = {"mode": "raw", "raw": bruto, "options": {"raw": {"language": "json"}}}
    if corpo is not None:
        item["request"]["body"] = {"mode": "raw", "raw": json.dumps(corpo, indent=2, ensure_ascii=False),
                                   "options": {"raw": {"language": "json"}}}
    if pre:
        item["event"].append({"listen": "prerequest", "script": {"type": "text/javascript", "exec": js(pre)}})
    if testes:
        item["event"].append({"listen": "test", "script": {"type": "text/javascript", "exec": js(testes)}})
    return item


def login(nome, email, senha, var):
    return req(nome, "POST", "/auth/login", corpo={"email": email, "senha": senha}, testes=status(200) + f"""
pm.test("Retorna accessToken", function () {{ pm.expect(pm.response.json().accessToken).to.be.a("string"); }});
pm.collectionVariables.set("{var}", pm.response.json().accessToken);""")


PEDIDO = {"unidadeId": 1, "canalPedido": "TOTEM", "formaPagamento": "PIX",
          "itens": [{"produtoId": 1, "quantidade": 2}, {"produtoId": 5, "quantidade": 1}]}
NOVA_CHAVE = 'pm.collectionVariables.set("idemKey", pm.variables.replaceIn("{{$guid}}"));'

pastas = [
    ("01 - Auth", [
        login("T01 - Login válido (cliente)", "cliente@raizes.com", "Cliente@123", "tokenCliente"),
        login("[setup] Login cliente sem fidelidade", "cliente2@raizes.com", "Cliente@123", "tokenCliente2"),
        login("[setup] Login atendente", "atendente@raizes.com", "Atendente@123", "tokenAtendente"),
        login("[setup] Login cozinha", "cozinha@raizes.com", "Cozinha@123", "tokenCozinha"),
        login("[setup] Login gerente Recife", "gerente@raizes.com", "Gerente@123", "tokenGerente"),
        login("[setup] Login gerente Fortaleza", "gerente.fortaleza@raizes.com", "Gerente@123", "tokenGerenteFortaleza"),
        login("[setup] Login admin", "admin@raizes.com", "Admin@123", "tokenAdmin"),
        req("T02 - Login com senha errada", "POST", "/auth/login",
            corpo={"email": "cliente@raizes.com", "senha": "senhaErrada1"}, testes=erro(401, "CREDENCIAIS_INVALIDAS")),
        req("T32 - Cadastro de cliente (sem expor senha)", "POST", "/auth/registro",
            pre='pm.collectionVariables.set("emailNovo", "teste" + Date.now() + "@exemplo.com");',
            corpo={"nome": "Cliente Teste", "email": "{{emailNovo}}", "senha": "Forte@2026", "telefone": "81999990000",
                   "aceiteTermos": True, "consentimentoFidelidade": True},
            testes=status(201) + """
pm.test("Perfil CLIENTE e sem senha na resposta", function () {
    const b = pm.response.json();
    pm.expect(b.perfil).to.eql("CLIENTE");
    pm.expect(b).to.not.have.any.keys("senha", "password");
});"""),
        req("T06 - Cadastro com e-mail inválido", "POST", "/auth/registro",
            corpo={"nome": "Ana", "email": "ana-sem-arroba", "senha": "Forte@2026", "aceiteTermos": True},
            testes=erro(422, "VALIDACAO") + """
pm.test("Aponta o campo email", function () { pm.expect(pm.response.json().details[0].field).to.eql("email"); });"""),
    ]),
    ("02 - Cardápio e Estoque", [
        req("T09 - Cardápio da unidade (público)", "GET", "/unidades/1/cardapio?page=1&limit=20", testes=status(200) + """
pm.test("Lista paginada com itens", function () {
    const b = pm.response.json();
    pm.expect(b.data.length).to.be.above(0);
    pm.expect(b).to.include.keys("page", "limit", "total", "totalPages");
});"""),
        req("Estoque da matriz (gerente)", "GET", "/estoque?unidadeId=1", token="tokenGerente", testes=status(200)),
        req("Entrada de estoque (gerente)", "POST", "/estoque/movimentos", token="tokenGerente",
            corpo={"unidadeId": 1, "produtoId": 1, "tipo": "ENTRADA", "quantidade": 2, "motivo": "Reposição"},
            testes=status(201) + """
pm.test("Movimento registrado", function () { pm.expect(pm.response.json().tipo).to.eql("ENTRADA"); });"""),
        req("T05 - Cozinha tenta movimentar estoque", "POST", "/estoque/movimentos", token="tokenCozinha",
            corpo={"unidadeId": 1, "produtoId": 1, "tipo": "ENTRADA", "quantidade": 5}, testes=erro(403, "SEM_PERMISSAO")),
        req("T30 - Gerente de Fortaleza consulta estoque de Recife", "GET", "/estoque?unidadeId=1",
            token="tokenGerenteFortaleza", testes=erro(403, "SEM_PERMISSAO")),
    ]),
    ("03 - Pedidos", [
        req("T03 - Listar pedidos sem token", "GET", "/pedidos", testes=erro(401, "NAO_AUTENTICADO")),
        req("T10 - Criar pedido válido via TOTEM", "POST", "/pedidos", token="tokenCliente", corpo=PEDIDO,
            testes=status(201) + """
pm.test("Status inicial e canal registrados", function () {
    const b = pm.response.json();
    pm.expect(b.status).to.eql("AGUARDANDO_PAGAMENTO");
    pm.expect(b.canalPedido).to.eql("TOTEM");
    pm.expect(b.total).to.eql(47.3);
});
pm.collectionVariables.set("pedidoId", pm.response.json().id);"""),
        req("Detalhar pedido criado", "GET", "/pedidos/{{pedidoId}}", token="tokenCliente", testes=status(200) + """
pm.test("Tem histórico", function () { pm.expect(pm.response.json().historico.length).to.eql(1); });"""),
        req("T07 - Pedido sem canalPedido", "POST", "/pedidos", token="tokenCliente",
            corpo={k: v for k, v in PEDIDO.items() if k != "canalPedido"}, testes=erro(422, "VALIDACAO") + """
pm.test("Aponta canalPedido", function () { pm.expect(pm.response.json().details[0].field).to.eql("canalPedido"); });"""),
        req("T08 - Pedido com quantidade negativa", "POST", "/pedidos", token="tokenCliente",
            corpo={**PEDIDO, "itens": [{"produtoId": 1, "quantidade": -1}]}, testes=erro(422, "VALIDACAO") + """
pm.test("Aponta itens[0].quantidade", function () {
    pm.expect(pm.response.json().details[0].field).to.eql("itens[0].quantidade");
});"""),
        req("T33 - Pedido com JSON malformado", "POST", "/pedidos", token="tokenCliente",
            bruto='{"unidadeId": 1, "canalPedido": "TOTEM",', testes=erro(400, "JSON_INVALIDO")),
        req("T11 - Pedido com produto inexistente", "POST", "/pedidos", token="tokenCliente",
            corpo={**PEDIDO, "itens": [{"produtoId": 999, "quantidade": 1}]}, testes=erro(404, "PRODUTO_NAO_ENCONTRADO")),
        req("T12 - Pedido em unidade inexistente", "POST", "/pedidos", token="tokenCliente",
            corpo={**PEDIDO, "unidadeId": 999}, testes=erro(404, "UNIDADE_NAO_ENCONTRADA")),
        req("T13 - Pedido com estoque insuficiente", "POST", "/pedidos", token="tokenCliente",
            corpo={**PEDIDO, "canalPedido": "APP", "itens": [{"produtoId": 9, "quantidade": 3}]},
            testes=erro(409, "ESTOQUE_INSUFICIENTE")),
        req("T27 - Pedido com promoção expirada", "POST", "/pedidos", token="tokenCliente",
            corpo={**PEDIDO, "codigoPromocao": "SAOJOAO"}, testes=erro(422, "PROMOCAO_INVALIDA")),
        req("T25 - Resgate de pontos sem adesão à fidelidade", "POST", "/pedidos", token="tokenCliente2",
            corpo={**PEDIDO, "canalPedido": "WEB", "pontosResgatar": 100}, testes=erro(422, "FIDELIDADE_SEM_ADESAO")),
        req("T22 - Atendente registra pedido no BALCAO", "POST", "/pedidos", token="tokenAtendente",
            corpo={**PEDIDO, "canalPedido": "BALCAO", "formaPagamento": "DINHEIRO"}, testes=status(201) + """
pm.test("Canal BALCAO", function () { pm.expect(pm.response.json().canalPedido).to.eql("BALCAO"); });"""),
        req("T23 - Filtrar pedidos por canal (TOTEM)", "GET", "/pedidos?canalPedido=TOTEM&page=1&limit=50",
            token="tokenGerente", testes=status(200) + """
pm.test("Todos os pedidos retornados são do TOTEM", function () {
    const d = pm.response.json().data;
    pm.expect(d.length).to.be.above(0);
    d.forEach(p => pm.expect(p.canalPedido).to.eql("TOTEM"));
});"""),
    ]),
    ("04 - Pagamento (mock)", [
        req("T14 - Pagamento aprovado", "POST", "/pagamentos", token="tokenCliente", pre=NOVA_CHAVE,
            headers={"Idempotency-Key": "{{idemKey}}"},
            corpo={"pedidoId": "{{pedidoId}}", "formaPagamento": "PIX", "simularResultado": "APROVADO"},
            testes=status(201) + """
pm.test("Pagamento APROVADO e pedido PAGO", function () {
    const b = pm.response.json();
    pm.expect(b.pagamento.status).to.eql("APROVADO");
    pm.expect(b.pagamento.transacaoExternaId).to.match(/^MOCK-/);
    pm.expect(b.pedido.status).to.eql("PAGO");
});
pm.collectionVariables.set("pagamentoId", pm.response.json().pagamento.id);"""),
        req("T15 - Repetir a mesma Idempotency-Key", "POST", "/pagamentos", token="tokenCliente",
            headers={"Idempotency-Key": "{{idemKey}}"},
            corpo={"pedidoId": "{{pedidoId}}", "formaPagamento": "PIX", "simularResultado": "APROVADO"},
            testes=status(200) + """
pm.test("Mesmo pagamento, sem nova cobrança", function () {
    const b = pm.response.json();
    pm.expect(b.idempotente).to.eql(true);
    pm.expect(String(b.pagamento.id)).to.eql(String(pm.collectionVariables.get("pagamentoId")));
});
pm.test("Cabeçalho Idempotent-Replay", function () { pm.response.to.have.header("Idempotent-Replay", "true"); });"""),
        req("T31 - Pagar pedido já pago (nova chave)", "POST", "/pagamentos", token="tokenCliente", pre=NOVA_CHAVE,
            headers={"Idempotency-Key": "{{idemKey}}"}, corpo={"pedidoId": "{{pedidoId}}"},
            testes=erro(409, "PEDIDO_JA_PAGO")),
        req("[setup] Criar pedido para recusa", "POST", "/pedidos", token="tokenCliente",
            corpo={**PEDIDO, "canalPedido": "APP"}, testes=status(201) + """
pm.collectionVariables.set("pedidoRecusaId", pm.response.json().id);"""),
        req("T16 - Pagamento recusado", "POST", "/pagamentos", token="tokenCliente", pre=NOVA_CHAVE,
            headers={"Idempotency-Key": "{{idemKey}}"},
            corpo={"pedidoId": "{{pedidoRecusaId}}", "formaPagamento": "CARTAO_CREDITO", "simularResultado": "RECUSADO"},
            testes=erro(402, "PAGAMENTO_RECUSADO") + """
pm.test("Pedido continua aguardando pagamento", function () {
    const d = pm.response.json().details;
    pm.expect(d).to.deep.include({field: "pedidoStatus", issue: "AGUARDANDO_PAGAMENTO"});
});"""),
        req("T17 - Gateway de pagamento indisponível", "POST", "/pagamentos", token="tokenCliente", pre=NOVA_CHAVE,
            headers={"Idempotency-Key": "{{idemKey}}"},
            corpo={"pedidoId": "{{pedidoRecusaId}}", "simularResultado": "ERRO_GATEWAY"},
            testes=erro(503, "GATEWAY_PAGAMENTO_INDISPONIVEL")),
        req("Nova tentativa aprovada após recusa", "POST", "/pagamentos", token="tokenCliente", pre=NOVA_CHAVE,
            headers={"Idempotency-Key": "{{idemKey}}"},
            corpo={"pedidoId": "{{pedidoRecusaId}}", "formaPagamento": "PIX", "simularResultado": "APROVADO"},
            testes=status(201)),
        req("Pagamento sem Idempotency-Key", "POST", "/pagamentos", token="tokenCliente",
            corpo={"pedidoId": "{{pedidoRecusaId}}"}, testes=erro(422, "IDEMPOTENCY_KEY_OBRIGATORIA")),
    ]),
    ("05 - Status do pedido", [
        req("T18 - Cozinha inicia preparo (PAGO → EM_PREPARO)", "PATCH", "/pedidos/{{pedidoId}}/status",
            token="tokenCozinha", corpo={"status": "EM_PREPARO"}, testes=status(200) + """
pm.test("EM_PREPARO", function () { pm.expect(pm.response.json().status).to.eql("EM_PREPARO"); });"""),
        req("T19 - Cozinha marca pronto (EM_PREPARO → PRONTO)", "PATCH", "/pedidos/{{pedidoId}}/status",
            token="tokenCozinha", corpo={"status": "PRONTO"}, testes=status(200) + """
pm.test("PRONTO", function () { pm.expect(pm.response.json().status).to.eql("PRONTO"); });"""),
        req("T20 - Atendente entrega (PRONTO → ENTREGUE)", "PATCH", "/pedidos/{{pedidoId}}/status",
            token="tokenAtendente", corpo={"status": "ENTREGUE"}, testes=status(200) + """
pm.test("ENTREGUE", function () { pm.expect(pm.response.json().status).to.eql("ENTREGUE"); });"""),
        req("T21 - Transição inválida (ENTREGUE → EM_PREPARO)", "PATCH", "/pedidos/{{pedidoId}}/status",
            token="tokenCozinha", corpo={"status": "EM_PREPARO"}, testes=erro(409, "TRANSICAO_STATUS_INVALIDA")),
        req("[setup] Criar pedido para cancelar", "POST", "/pedidos", token="tokenCliente",
            corpo={**PEDIDO, "canalPedido": "PICKUP"}, testes=status(201) + """
pm.collectionVariables.set("pedidoCancelarId", pm.response.json().id);"""),
        req("T26 - Cliente cancela pedido não pago", "POST", "/pedidos/{{pedidoCancelarId}}/cancelamento",
            token="tokenCliente", corpo={"motivo": "Desisti da compra"}, testes=status(200) + """
pm.test("CANCELADO", function () { pm.expect(pm.response.json().status).to.eql("CANCELADO"); });"""),
        req("Histórico de status do pedido", "GET", "/pedidos/{{pedidoId}}", token="tokenCliente",
            testes=status(200) + """
pm.test("Histórico completo", function () {
    const h = pm.response.json().historico.map(x => x.para);
    pm.expect(h).to.eql(["AGUARDANDO_PAGAMENTO", "PAGO", "EM_PREPARO", "PRONTO", "ENTREGUE"]);
});"""),
    ]),
    ("06 - Fidelidade e LGPD", [
        req("Saldo de pontos (cliente)", "GET", "/fidelidade/saldo", token="tokenCliente", testes=status(200) + """
pm.test("Conta ativa", function () { pm.expect(pm.response.json().ativa).to.eql(true); });"""),
        req("Extrato de pontos", "GET", "/fidelidade/extrato", token="tokenCliente", testes=status(200)),
        req("T28 - Exportar meus dados (LGPD)", "GET", "/lgpd/meus-dados", token="tokenCliente", testes=status(200) + """
pm.test("Exporta titular e consentimentos, sem senha", function () {
    const b = pm.response.json();
    pm.expect(b).to.include.keys("titular", "consentimentos", "pedidos", "finalidades");
    pm.expect(JSON.stringify(b)).to.not.include("pbkdf2");
});"""),
        req("Consentimentos vigentes", "GET", "/lgpd/consentimentos", token="tokenCliente", testes=status(200)),
    ]),
    ("07 - Gestão e Auditoria", [
        req("T04 - Cliente tenta acessar auditoria", "GET", "/auditoria", token="tokenCliente",
            testes=erro(403, "SEM_PERMISSAO")),
        req("T24 - Auditoria registra criação e mudança de status", "GET",
            "/auditoria?entidade=Pedido&entidadeId={{pedidoId}}", token="tokenGerente", testes=status(200) + """
pm.test("Há PEDIDO_CRIADO e PEDIDO_STATUS_ALTERADO", function () {
    const acoes = pm.response.json().data.map(x => x.acao);
    pm.expect(acoes).to.include("PEDIDO_CRIADO");
    pm.expect(acoes).to.include("PEDIDO_STATUS_ALTERADO");
});"""),
        req("T29 - Relatório de pedidos por canal", "GET", "/relatorios/pedidos-por-canal", token="tokenGerente",
            testes=status(200) + """
pm.test("Consolida por canal", function () {
    const canais = pm.response.json().data.map(x => x.canalPedido);
    pm.expect(canais).to.include("TOTEM");
});"""),
        req("Health check", "GET", "/health", testes=status(200)),
    ]),
]

colecao = {
    "info": {"_postman_id": str(uuid.UUID(int=20261126)), "name": "API Raízes do Nordeste",
             "description": "Plano de testes do Projeto Multidisciplinar (Back-end). Execute a coleção inteira, "
                            "na ordem, com o seed aplicado (python manage.py seed --reset). "
                            "Os IDs T01..T33 correspondem ao plano de testes do documento.",
             "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
    "item": [{"name": n, "item": itens} for n, itens in pastas],
    "variable": [{"key": k, "value": ""} for k in ("tokenCliente", "tokenCliente2", "tokenAtendente", "tokenCozinha",
                                                    "tokenGerente", "tokenGerenteFortaleza", "tokenAdmin", "pedidoId",
                                                    "pedidoRecusaId", "pedidoCancelarId", "pagamentoId", "idemKey",
                                                    "emailNovo")],
}


def ambiente(nome, url):
    return {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, url)), "name": nome,
            "values": [{"key": "baseUrl", "value": url, "enabled": True}], "_postman_variable_scope": "environment"}


RAIZ.mkdir(exist_ok=True)
(RAIZ / "raizes-api.postman_collection.json").write_text(json.dumps(colecao, indent=2, ensure_ascii=False), "utf-8")
(RAIZ / "local.postman_environment.json").write_text(
    json.dumps(ambiente("Local", "http://localhost:8000/api/v1"), indent=2), "utf-8")
(RAIZ / "render.postman_environment.json").write_text(
    json.dumps(ambiente("Render (deploy)", "https://SEU-SERVICO.onrender.com/api/v1"), indent=2), "utf-8")
total = sum(len(i) for _, i in pastas)
print(f"Coleção gerada: {total} requisições em {len(pastas)} pastas")
