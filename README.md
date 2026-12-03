# API Raízes do Nordeste

Back-end multicanal da rede de lanchonetes **Raízes do Nordeste**. Os pedidos chegam por App, Totem, Balcão, Pickup e Web. O projeto cobre unidades (matriz e franquias), cardápio e estoque por unidade, o pedido com o canal registrado, pagamento por gateway simulado (mock), fidelidade com consentimento, promoções, LGPD e trilha de auditoria.

Projeto Multidisciplinar, Trilha Back-End.

| Item | Onde |
|---|---|
| Repositório | `https://github.com/SEU-USUARIO/raizes-api` |
| Swagger local | <http://localhost:8000/api/docs> (o schema OpenAPI fica em `/api/schema`) |
| Swagger publicado (opcional) | `https://SEU-SERVICO.onrender.com/api/docs` |
| Coleção Postman | [`postman/raizes-api.postman_collection.json`](postman/raizes-api.postman_collection.json) |
| Ambientes Postman | [`postman/local.postman_environment.json`](postman/local.postman_environment.json), [`postman/render.postman_environment.json`](postman/render.postman_environment.json) |
| DER e diagramas | [`docs/diagramas/`](docs/diagramas/) (PNG e fonte PlantUML) |
| Evidência de execução | [`docs/evidencias/newman-execucao.txt`](docs/evidencias/newman-execucao.txt) |

**Fluxo crítico entregue:** Fluxo A, ou seja, pedido → pagamento mock → atualização de status. Ele inclui a reserva de estoque por unidade.

---

## 1. Requisitos

- **Python 3.11 ou superior** (testado com 3.12 e 3.13)
- **Banco:** SQLite, que já vem com o Python e não precisa de instalação. Os modelos não usam nada específico do SQLite, então trocar para PostgreSQL é só mudar `DATABASES`.
- **Dependências** (em `requirements.txt`): Django 5, Django REST Framework, SimpleJWT, drf-spectacular (+ sidecar), python-dotenv, gunicorn e whitenoise
- Opcional: Node.js 18+ com `newman`, para rodar a coleção Postman pela linha de comando

## 2. Como executar (passo a passo)

```bash
# 1) clonar
git clone https://github.com/SEU-USUARIO/raizes-api.git
cd raizes-api

# 2) ambiente virtual
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows (PowerShell):
.venv\Scripts\Activate.ps1

# 3) dependências
pip install -r requirements.txt

# 4) variáveis de ambiente
cp .env.example .env          # Windows: copy .env.example .env
# edite o .env e defina SECRET_KEY (qualquer texto longo e aleatório)

# 5) banco: migrations + dados de demonstração
python manage.py migrate
python manage.py seed

# 6) subir a API
python manage.py runserver
```

Com a API no ar:

- Swagger: **<http://localhost:8000/api/docs>** (a raiz `/` também redireciona para lá)
- ReDoc: <http://localhost:8000/api/redoc>
- Health check: <http://localhost:8000/api/v1/health>

Para voltar o banco ao estado inicial: `python manage.py seed --reset`.

Também dá para rodar com Docker: `docker build -t raizes-api . && docker run -p 8000:8000 -e SECRET_KEY=troque raizes-api`.

### Variáveis de ambiente (`.env`)

| Variável | Padrão | Função |
|---|---|---|
| `SECRET_KEY` | (sem padrão) | Chave do Django, que também assina os JWT. **Obrigatória:** sem ela a API não sobe. |
| `DEBUG` | `false` | Deixe `false` para que até erro 404 e 500 venham no JSON padrão |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Hosts aceitos |
| `DATABASE_PATH` | `./db.sqlite3` | Arquivo do banco |
| `JWT_ACCESS_MINUTES` / `JWT_REFRESH_DAYS` | `60` / `1` | Validade dos tokens |
| `THROTTLE_LOGIN` | `30/min` | Limite de tentativas de login por IP |
| `PAGAMENTO_MOCK_PERMITE_SIMULACAO` | `true` | Aceita o campo `simularResultado` no pagamento |
| `PAGAMENTO_MOCK_LIMITE_APROVACAO` | `500.00` | Sem simulação, o mock recusa valores acima disso |
| `PEDIDO_EXPIRACAO_MINUTOS` | `30` | Tempo até um pedido não pago ser cancelado (`python manage.py expirar_pedidos`) |

## 3. Usuários de teste (criados pelo seed)

| Perfil | E-mail | Senha | Unidade |
|---|---|---|---|
| ADMIN (matriz/rede) | admin@raizes.com | Admin@123 | (rede toda) |
| GERENTE | gerente@raizes.com | Gerente@123 | 1, Recife Boa Viagem (Matriz) |
| ATENDENTE (balcão) | atendente@raizes.com | Atendente@123 | 1, Recife |
| COZINHA | cozinha@raizes.com | Cozinha@123 | 1, Recife |
| GERENTE (outra unidade) | gerente.fortaleza@raizes.com | Gerente@123 | 2, Fortaleza Aldeota |
| CLIENTE (fidelidade ativa, 300 pts) | cliente@raizes.com | Cliente@123 | (não se aplica) |
| CLIENTE (sem consentimento) | cliente2@raizes.com | Cliente@123 | (não se aplica) |

Dados preparados para os testes:

- O **Combo Sertanejo (produto 9)** tem só **2 unidades** na Matriz, o que permite testar o erro 409.
- O **Acarajé (produto 10)** só existe no cardápio de Salvador.
- Promoções: `BEMVINDO10` (10% em toda a rede), `FORTALEZA5` (R$ 5 na unidade 2) e `SAOJOAO` (já vencida).

## 4. Como testar

### 4.1 Swagger
1. Abra `/api/docs`, vá em `POST /api/v1/auth/login`, clique em *Try it out* e entre com um usuário da tabela acima.
2. Copie o `accessToken`, clique em **Authorize** e cole o token.
3. Cada endpoint mostra exemplos de request e response, os status possíveis e o erro padrão.

### 4.2 Coleção Postman (recomendado)
1. Importe `postman/raizes-api.postman_collection.json` e o ambiente `postman/local.postman_environment.json`.
2. Com a API rodando e o seed aplicado, execute **a coleção inteira, na ordem**, pelo *Collection Runner*. Os logins da pasta *01 - Auth* guardam os tokens sozinhos, e cada pedido criado guarda seu ID para as etapas seguintes.
3. Resultado esperado: **50 requisições, 116 asserções, 0 falhas**. A coleção pode ser executada várias vezes seguidas sem refazer o seed.

Pela linha de comando:
```bash
npm install -g newman
newman run postman/raizes-api.postman_collection.json -e postman/local.postman_environment.json
```

Ordem das pastas: 01 Auth → 02 Cardápio e Estoque → 03 Pedidos → 04 Pagamento → 05 Status → 06 Fidelidade e LGPD → 07 Gestão e Auditoria. Os nomes das requisições começam com o ID do plano de testes (T01 a T32).

### 4.3 Testes automatizados
```bash
python manage.py test tests
```
São 48 testes, com os mesmos IDs do plano de testes: 9 unitários de regras de domínio e 39 de integração da API.

## 5. Estrutura (camadas)

```
config/                     settings, urls, wsgi
raizes/
  domain/                   regras puras: enums, máquina de estados, canal, promoção, pontos, exceções
  application/              casos de uso: pedidos, pagamentos, catálogo/estoque, fidelidade, usuários/LGPD, auditoria
  infrastructure/           ORM (models), migrations, gateway de pagamento mock
  api/                      controllers (views), contratos (serializers), JWT/RBAC, erro padrão, paginação
  management/commands/      seed, expirar_pedidos
tests/                      testes unitários e de integração
postman/                    coleção e ambientes
docs/diagramas/             casos de uso, DER, classes, sequência, estados, arquitetura (.puml + .png)
scripts/                    gerador da coleção Postman
```

## 6. Endpoints (resumo)

Todas as rotas começam com `/api/v1`. A documentação completa está no Swagger.

| Recurso | Endpoints |
|---|---|
| Auth | `POST /auth/registro`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout` |
| Usuários | `GET/PATCH /usuarios/me`, `GET/POST /usuarios` (ADMIN/GERENTE) |
| Unidades e cardápio | `GET/POST /unidades`, `GET /unidades/{id}`, `GET /unidades/{id}/cardapio`, `PUT /unidades/{id}/cardapio/{produtoId}` |
| Produtos | `GET/POST /produtos`, `GET /produtos/{id}` |
| Estoque | `GET /estoque?unidadeId=`, `GET/POST /estoque/movimentos` |
| Pedidos | `GET/POST /pedidos` (filtros `canalPedido`, `status`, `unidadeId`), `GET /pedidos/{id}`, `PATCH /pedidos/{id}/status`, `POST /pedidos/{id}/cancelamento` |
| Pagamentos | `POST /pagamentos` (header `Idempotency-Key`), `GET /pagamentos/{id}` |
| Fidelidade | `POST/DELETE /fidelidade/adesao`, `GET /fidelidade/saldo`, `GET /fidelidade/extrato` |
| Promoções | `GET/POST /promocoes` |
| LGPD | `GET /lgpd/meus-dados`, `GET/POST /lgpd/consentimentos`, `DELETE /lgpd/minha-conta` |
| Gestão | `GET /auditoria`, `GET /relatorios/pedidos-por-canal`, `GET /health` |

Toda falha usa o mesmo formato de erro:
```json
{"error": "ESTOQUE_INSUFICIENTE", "message": "Não há quantidade suficiente para um ou mais itens.",
 "details": [{"field": "itens[0].quantidade", "issue": "Combo Sertanejo: disponível 2"}],
 "timestamp": "2026-11-26T19:16:51Z", "path": "/api/v1/pedidos", "requestId": "bf028288-..."}
```

## 7. Deploy (opcional)

O arquivo `render.yaml` é um Blueprint do Render (plano free). No Render, use *New → Blueprint* e aponte para este repositório. A `SECRET_KEY` é gerada automaticamente. No plano free o SQLite é efêmero: a cada reinício as migrations e o seed rodam de novo.
