from decimal import Decimal

from django.conf import settings
from django.db import connection
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer

from raizes.application import auditoria, catalogo, escopo, fidelidade, pagamentos, pedidos, usuarios
from raizes.application.auditoria import Acao
from raizes.domain.enums import CanalPedido, CategoriaProduto, Perfil, StatusPedido
from raizes.domain.excecoes import NaoEncontrado, ValidacaoErro
from raizes.domain.regras import MULTIPLO_RESGATE, PERCENTUAL_MAX_RESGATE, PONTOS_POR_REAL, VALOR_POR_PONTO
from raizes.infrastructure.models import LogAuditoria, MovimentoFidelidade, Pagamento, Produto, Promocao, Unidade, Usuario

from . import serializers as sz
from .permissoes import EQUIPE, GESTAO, Perfis

P = Perfil
ERRO_EXEMPLOS = {
    400: ("JSON_INVALIDO", "Corpo da requisição não é um JSON válido."),
    401: ("NAO_AUTENTICADO", "Autenticação necessária. Envie o cabeçalho Authorization: Bearer <token>."),
    402: ("PAGAMENTO_RECUSADO", "Pagamento recusado pelo gateway (SALDO_INSUFICIENTE)."),
    403: ("SEM_PERMISSAO", "Seu perfil não tem permissão para esta operação."),
    404: ("NAO_ENCONTRADO", "Recurso não encontrado."),
    409: ("REGRA_NEGOCIO", "Conflito com o estado atual do recurso."),
    422: ("VALIDACAO", "Dados inválidos na requisição."),
    429: ("MUITAS_REQUISICOES", "Muitas tentativas. Aguarde e tente novamente."),
    503: ("GATEWAY_PAGAMENTO_INDISPONIVEL", "O serviço de pagamento não respondeu."),
}


def erros(*codigos):
    saida = {}
    for c in codigos:
        codigo, msg = ERRO_EXEMPLOS[c]
        saida[c] = OpenApiResponse(sz.ErroSerializer, description=msg, examples=[OpenApiExample(
            codigo, value={"error": codigo, "message": msg, "details": [], "timestamp": "2026-11-26T15:00:00Z",
                           "path": "/api/v1/...", "requestId": "3f2b9c1e-..."})])
    return saida


def _publico_no_get(view):
    # GET público ignora o token: token vencido não pode travar o cardápio do totem
    req = getattr(view, "request", None)
    return [] if req is not None and req.method == "GET" else None


def _int_query(request, nome, obrigatorio=False):
    valor = request.query_params.get(nome)
    if valor in (None, ""):
        if obrigatorio:
            raise ValidacaoErro(f"Parâmetro {nome} é obrigatório.", details=[{"field": nome, "issue": "obrigatório"}])
        return None
    try:
        return int(valor)
    except ValueError:
        raise ValidacaoErro(f"Parâmetro {nome} deve ser inteiro.", details=[{"field": nome, "issue": "inteiro"}])


def _enum_query(request, nome, valores):
    valor = request.query_params.get(nome)
    if valor in (None, ""):
        return None
    valor = valor.upper()
    if valor not in valores:
        raise ValidacaoErro(f"Valor inválido para {nome}.",
                            details=[{"field": nome, "issue": f"Aceitos: {', '.join(valores)}"}])
    return valor


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    @extend_schema(tags=["Auth"], summary="Login (retorna JWT)", request=sz.LoginSerializer,
                   responses={200: sz.LoginRespostaSerializer, **erros(401, 422, 429)},
                   examples=[OpenApiExample("Cliente", value={"email": "cliente@raizes.com", "senha": "Cliente@123"},
                                            request_only=True)])
    def post(self, request):
        dados = sz.LoginSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        usuario, refresh = usuarios.autenticar(dados.validated_data["email"], dados.validated_data["senha"])
        return Response({
            "accessToken": str(refresh.access_token), "refreshToken": str(refresh), "tokenType": "Bearer",
            "expiresIn": int(settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"].total_seconds()),
            "user": sz.UsuarioResumoSerializer(usuario).data,
        })


class RefreshView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(tags=["Auth"], summary="Renovar token (refresh com rotação)", request=sz.RefreshSerializer,
                   responses={200: OpenApiTypes.OBJECT, **erros(401, 422)})
    def post(self, request):
        entrada = sz.RefreshSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        s = TokenRefreshSerializer(data={"refresh": entrada.validated_data["refreshToken"]})
        try:
            s.is_valid(raise_exception=True)
        except TokenError:
            from rest_framework_simplejwt.exceptions import InvalidToken
            raise InvalidToken()
        return Response({"accessToken": s.validated_data["access"],
                         "refreshToken": s.validated_data.get("refresh", entrada.validated_data["refreshToken"]),
                         "tokenType": "Bearer",
                         "expiresIn": int(settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"].total_seconds())})


class LogoutView(APIView):
    @extend_schema(tags=["Auth"], summary="Logout (invalida o refresh token)", request=sz.RefreshSerializer,
                   responses={204: None, **erros(401, 422)})
    def post(self, request):
        entrada = sz.RefreshSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        usuarios.logout(request.user, entrada.validated_data["refreshToken"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class RegistroView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(tags=["Auth"], summary="Cadastro de cliente (público)", request=sz.RegistroSerializer,
                   responses={201: sz.UsuarioSerializer, **erros(409, 422)},
                   parameters=[OpenApiParameter("X-Canal", str, OpenApiParameter.HEADER, required=False,
                                                description="Canal de origem do cadastro (APP, WEB, TOTEM)")])
    def post(self, request):
        dados = sz.RegistroSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        cliente = usuarios.registrar_cliente(dados.validated_data, canal=request.headers.get("X-Canal", "")[:10])
        return Response(sz.UsuarioSerializer(cliente).data, status=status.HTTP_201_CREATED)


class MeView(APIView):
    @extend_schema(tags=["Usuários"], summary="Meu perfil", responses={200: sz.UsuarioSerializer, **erros(401)})
    def get(self, request):
        return Response(sz.UsuarioSerializer(request.user).data)

    @extend_schema(tags=["Usuários"], summary="Atualizar meu perfil (nome/telefone)",
                   request=sz.PerfilAtualizacaoSerializer, responses={200: sz.UsuarioSerializer, **erros(401, 422)})
    def patch(self, request):
        dados = sz.PerfilAtualizacaoSerializer(data=request.data, partial=True)
        dados.is_valid(raise_exception=True)
        for campo, valor in dados.validated_data.items():
            setattr(request.user, campo, valor or None if campo == "telefone" else valor)
        request.user.save()
        return Response(sz.UsuarioSerializer(request.user).data)


class UsuariosView(GenericAPIView):
    permission_classes = [Perfis(*GESTAO)]
    serializer_class = sz.UsuarioSerializer

    @extend_schema(tags=["Usuários"], summary="Listar usuários — ADMIN (todos) / GERENTE (equipe da unidade)",
                   parameters=[OpenApiParameter("perfil", str, enum=Perfil.valores())],
                   responses={200: sz.UsuarioSerializer(many=True), **erros(401, 403)})
    def get(self, request):
        qs = Usuario.objects.filter(is_active=True)
        if request.user.perfil == P.GERENTE.value:
            qs = qs.filter(unidade_id=request.user.unidade_id)
        perfil = _enum_query(request, "perfil", Perfil.valores())
        if perfil:
            qs = qs.filter(perfil=perfil)
        pagina = self.paginate_queryset(qs)
        auditoria.registrar(Acao.DADOS_PESSOAIS_CONSULTADOS, request.user, "Usuario", "lista",
                            unidade=request.user.unidade, filtroPerfil=perfil, registros=len(pagina))
        return self.get_paginated_response(sz.UsuarioSerializer(pagina, many=True).data)

    @extend_schema(tags=["Usuários"], summary="Cadastrar membro da equipe — ADMIN / GERENTE (ATENDENTE, COZINHA)",
                   request=sz.EquipeCriacaoSerializer, responses={201: sz.UsuarioSerializer, **erros(401, 403, 409, 422)})
    def post(self, request):
        dados = sz.EquipeCriacaoSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        usuario = usuarios.criar_membro_equipe(request.user, dados.validated_data)
        return Response(sz.UsuarioSerializer(usuario).data, status=status.HTTP_201_CREATED)


class UnidadesView(GenericAPIView):
    serializer_class = sz.UnidadeSerializer

    def get_permissions(self):
        return [AllowAny()] if self.request.method == "GET" else [Perfis(P.ADMIN)()]

    def get_authenticators(self):
        publico = _publico_no_get(self)
        return publico if publico is not None else super().get_authenticators()

    @extend_schema(tags=["Unidades e Cardápio"], summary="Listar unidades da rede (público)",
                   parameters=[OpenApiParameter("uf", str), OpenApiParameter("cidade", str)],
                   responses={200: sz.UnidadeSerializer(many=True), **erros(422)}, auth=[])
    def get(self, request):
        qs = Unidade.objects.filter(ativa=True)
        if request.query_params.get("uf"):
            qs = qs.filter(uf=request.query_params["uf"].upper())
        if request.query_params.get("cidade"):
            qs = qs.filter(cidade__icontains=request.query_params["cidade"])
        pagina = self.paginate_queryset(qs)
        return self.get_paginated_response(sz.UnidadeSerializer(pagina, many=True).data)

    @extend_schema(tags=["Unidades e Cardápio"], summary="Cadastrar unidade — ADMIN",
                   responses={201: sz.UnidadeSerializer, **erros(401, 403, 409, 422)})
    def post(self, request):
        dados = sz.UnidadeSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        unidade = catalogo.criar_unidade(request.user, dados.validated_data)
        return Response(sz.UnidadeSerializer(unidade).data, status=status.HTTP_201_CREATED)


class UnidadeDetalheView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(tags=["Unidades e Cardápio"], summary="Detalhar unidade (público)",
                   responses={200: sz.UnidadeSerializer, **erros(404)}, auth=[])
    def get(self, request, id):
        return Response(sz.UnidadeSerializer(escopo.obter_unidade(id)).data)


class CardapioView(GenericAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = sz.ItemCardapioSerializer

    @extend_schema(tags=["Unidades e Cardápio"], summary="Cardápio da unidade (público — App/Totem/Web)",
                   parameters=[OpenApiParameter("categoria", str, enum=CategoriaProduto.valores()),
                               OpenApiParameter("disponiveis", bool, description="true = só itens vendáveis agora")],
                   responses={200: sz.ItemCardapioSerializer(many=True), **erros(404, 422)}, auth=[])
    def get(self, request, id):
        categoria = _enum_query(request, "categoria", CategoriaProduto.valores())
        unidade, qs, estoques = catalogo.cardapio_da_unidade(
            id, categoria, request.query_params.get("disponiveis", "").lower() == "true")
        pagina = self.paginate_queryset(qs)
        return self.get_paginated_response(
            sz.ItemCardapioSerializer(pagina, many=True, context={"estoques": estoques}).data)


class CardapioItemView(APIView):
    permission_classes = [Perfis(*GESTAO)]

    @extend_schema(tags=["Unidades e Cardápio"], summary="Incluir/alterar produto no cardápio da unidade — GERENTE/ADMIN",
                   request=sz.ItemCardapioEntradaSerializer,
                   responses={200: OpenApiTypes.OBJECT, 201: OpenApiTypes.OBJECT, **erros(401, 403, 404, 422)})
    def put(self, request, id, produto_id):
        dados = sz.ItemCardapioEntradaSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        item, criado = catalogo.definir_item_cardapio(request.user, id, produto_id, dados.validated_data["preco"],
                                                      dados.validated_data["disponivel"])
        return Response({"unidadeId": item.unidade_id, "produtoId": item.produto_id, "preco": item.preco,
                         "disponivel": item.disponivel},
                        status=status.HTTP_201_CREATED if criado else status.HTTP_200_OK)


class ProdutosView(GenericAPIView):
    serializer_class = sz.ProdutoSerializer

    def get_permissions(self):
        return [AllowAny()] if self.request.method == "GET" else [Perfis(P.ADMIN)()]

    def get_authenticators(self):
        publico = _publico_no_get(self)
        return publico if publico is not None else super().get_authenticators()

    @extend_schema(tags=["Produtos"], summary="Catálogo da rede (público)",
                   parameters=[OpenApiParameter("categoria", str, enum=CategoriaProduto.valores()),
                               OpenApiParameter("busca", str)],
                   responses={200: sz.ProdutoSerializer(many=True), **erros(422)}, auth=[])
    def get(self, request):
        qs = Produto.objects.filter(ativo=True)
        categoria = _enum_query(request, "categoria", CategoriaProduto.valores())
        if categoria:
            qs = qs.filter(categoria=categoria)
        if request.query_params.get("busca"):
            qs = qs.filter(nome__icontains=request.query_params["busca"])
        pagina = self.paginate_queryset(qs)
        return self.get_paginated_response(sz.ProdutoSerializer(pagina, many=True).data)

    @extend_schema(tags=["Produtos"], summary="Cadastrar produto no catálogo — ADMIN",
                   responses={201: sz.ProdutoSerializer, **erros(401, 403, 409, 422)})
    def post(self, request):
        dados = sz.ProdutoSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        produto = catalogo.criar_produto(request.user, dados.validated_data)
        return Response(sz.ProdutoSerializer(produto).data, status=status.HTTP_201_CREATED)


class ProdutoDetalheView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(tags=["Produtos"], summary="Detalhar produto (público)",
                   responses={200: sz.ProdutoSerializer, **erros(404)}, auth=[])
    def get(self, request, id):
        return Response(sz.ProdutoSerializer(catalogo.obter_produto(id)).data)


class EstoqueView(GenericAPIView):
    permission_classes = [Perfis(*EQUIPE)]
    serializer_class = sz.EstoqueSerializer

    @extend_schema(tags=["Estoque"], summary="Saldo de estoque por unidade — equipe da unidade / ADMIN",
                   parameters=[OpenApiParameter("unidadeId", int, required=True),
                               OpenApiParameter("abaixoDoMinimo", bool)],
                   responses={200: sz.EstoqueSerializer(many=True), **erros(401, 403, 404, 422)})
    def get(self, request):
        unidade, qs = catalogo.estoque_da_unidade(request.user, _int_query(request, "unidadeId", True),
                                                  request.query_params.get("abaixoDoMinimo", "").lower() == "true")
        pagina = self.paginate_queryset(qs)
        return self.get_paginated_response(sz.EstoqueSerializer(pagina, many=True).data)


class MovimentosEstoqueView(GenericAPIView):
    serializer_class = sz.MovimentoEstoqueSerializer

    def get_permissions(self):
        return [Perfis(*GESTAO)()]

    @extend_schema(tags=["Estoque"], summary="Histórico de movimentações — GERENTE/ADMIN",
                   parameters=[OpenApiParameter("unidadeId", int, required=True), OpenApiParameter("produtoId", int)],
                   responses={200: sz.MovimentoEstoqueSerializer(many=True), **erros(401, 403, 404, 422)})
    def get(self, request):
        qs = catalogo.movimentos(request.user, _int_query(request, "unidadeId", True), _int_query(request, "produtoId"))
        pagina = self.paginate_queryset(qs)
        return self.get_paginated_response(sz.MovimentoEstoqueSerializer(pagina, many=True).data)

    @extend_schema(tags=["Estoque"], summary="Entrada/saída manual de estoque — GERENTE/ADMIN",
                   request=sz.MovimentoEstoqueEntradaSerializer,
                   responses={201: sz.MovimentoEstoqueSerializer, **erros(401, 403, 404, 409, 422)})
    def post(self, request):
        dados = sz.MovimentoEstoqueEntradaSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        mov = catalogo.movimentar_estoque(request.user, dados.validated_data)
        return Response(sz.MovimentoEstoqueSerializer(mov).data, status=status.HTTP_201_CREATED)


PEDIDO_EXEMPLO = {"unidadeId": 1, "canalPedido": "TOTEM", "itens": [{"produtoId": 1, "quantidade": 2},
                                                                     {"produtoId": 5, "quantidade": 1}],
                  "formaPagamento": "PIX"}


class PedidosView(GenericAPIView):
    serializer_class = sz.PedidoSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [Perfis(P.CLIENTE, P.ATENDENTE, P.GERENTE)()]
        return [IsAuthenticated()]

    @extend_schema(tags=["Pedidos"], summary="Listar pedidos (filtro por canal, status, unidade)",
                   description="CLIENTE vê os próprios; equipe vê os da sua unidade; ADMIN vê toda a rede.",
                   parameters=[OpenApiParameter("canalPedido", str, enum=CanalPedido.valores()),
                               OpenApiParameter("status", str, enum=StatusPedido.valores()),
                               OpenApiParameter("unidadeId", int)],
                   responses={200: sz.PedidoSerializer(many=True), **erros(401, 422)})
    def get(self, request):
        qs = escopo.pedidos_visiveis(request.user).select_related("promocao")
        canal = _enum_query(request, "canalPedido", CanalPedido.valores())
        st = _enum_query(request, "status", StatusPedido.valores())
        unidade_id = _int_query(request, "unidadeId")
        if canal:
            qs = qs.filter(canal_pedido=canal)
        if st:
            qs = qs.filter(status=st)
        if unidade_id:
            qs = qs.filter(unidade_id=unidade_id)
        pagina = self.paginate_queryset(qs)
        return self.get_paginated_response(sz.PedidoSerializer(pagina, many=True).data)

    @extend_schema(tags=["Pedidos"], summary="Criar pedido (fluxo crítico) — CLIENTE / ATENDENTE(BALCAO)",
                   description="Valida canal, cardápio da unidade e estoque; reserva o estoque; aplica promoção e "
                               "resgate de pontos; status inicial AGUARDANDO_PAGAMENTO.",
                   request=sz.PedidoCriacaoSerializer,
                   examples=[OpenApiExample("Pedido no totem", value=PEDIDO_EXEMPLO, request_only=True)],
                   responses={201: sz.PedidoSerializer, **erros(401, 403, 404, 409, 422)})
    def post(self, request):
        dados = sz.PedidoCriacaoSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        pedido = pedidos.criar_pedido(request.user, dados.validated_data)
        return Response(sz.PedidoSerializer(pedido).data, status=status.HTTP_201_CREATED,
                        headers={"Location": f"/api/v1/pedidos/{pedido.pk}"})


class PedidoDetalheView(APIView):
    @extend_schema(tags=["Pedidos"], summary="Detalhar pedido (com histórico de status)",
                   responses={200: sz.PedidoDetalheSerializer, **erros(401, 404)})
    def get(self, request, id):
        return Response(sz.PedidoDetalheSerializer(escopo.obter_pedido_visivel(request.user, id)).data)


class PedidoStatusView(APIView):
    permission_classes = [Perfis(*EQUIPE)]

    @extend_schema(tags=["Pedidos"], summary="Atualizar status (cozinha → pronto → entregue / cancelado)",
                   description="PAGO→EM_PREPARO e EM_PREPARO→PRONTO: COZINHA/GERENTE/ADMIN. PRONTO→ENTREGUE: "
                               "ATENDENTE/GERENTE/ADMIN. CANCELADO exige motivo. PAGO só via pagamento.",
                   request=sz.StatusEntradaSerializer,
                   responses={200: sz.PedidoSerializer, **erros(401, 403, 404, 409, 422)})
    def patch(self, request, id):
        dados = sz.StatusEntradaSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        pedido = pedidos.alterar_status(request.user, id, dados.validated_data["status"],
                                        dados.validated_data.get("motivo", ""))
        return Response(sz.PedidoSerializer(pedido).data)


class PedidoCancelamentoView(APIView):
    permission_classes = [Perfis(P.CLIENTE, P.ATENDENTE, P.GERENTE, P.ADMIN)]

    @extend_schema(tags=["Pedidos"], summary="Cancelar pedido (devolve estoque, pontos e estorna pagamento)",
                   description="CLIENTE cancela o próprio pedido enquanto AGUARDANDO_PAGAMENTO; equipe conforme "
                               "a máquina de estados.",
                   request=sz.CancelamentoSerializer, responses={200: sz.PedidoSerializer, **erros(401, 403, 404, 409, 422)})
    def post(self, request, id):
        dados = sz.CancelamentoSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        pedido = pedidos.alterar_status(request.user, id, StatusPedido.CANCELADO.value, dados.validated_data["motivo"])
        return Response(sz.PedidoSerializer(pedido).data)


def _pagamento_resposta(resultado):
    pg = resultado.pagamento
    return {"pagamento": sz.PagamentoSerializer(pg).data,
            "pedido": {"id": pg.pedido_id, "status": pg.pedido.status, "total": pg.pedido.total},
            "idempotente": resultado.reaproveitado}


class PagamentosView(APIView):
    @extend_schema(
        tags=["Pagamentos"], summary="Solicitar pagamento ao gateway (mock)",
        description="Envia a cobrança ao gateway simulado. **Aprovado** → 201 e pedido PAGO. "
                    "**Recusado** → 402 PAGAMENTO_RECUSADO (pedido segue AGUARDANDO_PAGAMENTO). "
                    "**Gateway fora** → 503 (repita com a mesma chave). A mesma `Idempotency-Key` "
                    "nunca gera duas cobranças.",
        parameters=[OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER, required=True,
                                     description="UUID único por tentativa de pagamento")],
        request=sz.PagamentoEntradaSerializer,
        examples=[OpenApiExample("Aprovar", value={"pedidoId": 1, "formaPagamento": "PIX",
                                                   "simularResultado": "APROVADO"}, request_only=True),
                  OpenApiExample("Recusar", value={"pedidoId": 1, "simularResultado": "RECUSADO"}, request_only=True)],
        responses={201: sz.PagamentoRespostaSerializer, 200: sz.PagamentoRespostaSerializer,
                   **erros(401, 402, 403, 404, 409, 422, 503)})
    def post(self, request):
        dados = sz.PagamentoEntradaSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        v = dados.validated_data
        resultado = pagamentos.solicitar(request.user, v["pedidoId"], request.headers.get("Idempotency-Key", ""),
                                         v.get("formaPagamento"), v.get("simularResultado"))
        return Response(_pagamento_resposta(resultado),
                        status=status.HTTP_200_OK if resultado.reaproveitado else status.HTTP_201_CREATED,
                        headers={"Idempotent-Replay": "true"} if resultado.reaproveitado else {})


class PagamentoDetalheView(APIView):
    @extend_schema(tags=["Pagamentos"], summary="Consultar pagamento",
                   responses={200: sz.PagamentoSerializer, **erros(401, 404)})
    def get(self, request, id):
        pg = Pagamento.objects.filter(pk=id, pedido__in=escopo.pedidos_visiveis(request.user)).first()
        if not pg:
            raise NaoEncontrado(f"Pagamento {id} não encontrado.", codigo="PAGAMENTO_NAO_ENCONTRADO")
        return Response(sz.PagamentoSerializer(pg).data)


def _saldo(usuario):
    conta = usuario.conta_fidelidade if hasattr(usuario, "conta_fidelidade") else None
    saldo = conta.saldo_pontos if conta and conta.ativa else 0
    return {"ativa": bool(conta and conta.ativa), "saldoPontos": saldo,
            "valorEmReais": (Decimal(saldo) * VALOR_POR_PONTO).quantize(Decimal("0.01")),
            "regras": {"acumulo": f"{PONTOS_POR_REAL} ponto por R$ 1,00 pago",
                       "resgate": f"múltiplos de {MULTIPLO_RESGATE} pontos; {MULTIPLO_RESGATE} pontos = "
                                  f"R$ {VALOR_POR_PONTO * MULTIPLO_RESGATE:.2f}",
                       "limite": f"até {int(PERCENTUAL_MAX_RESGATE * 100)}% do pedido"}}


class FidelidadeAdesaoView(APIView):
    permission_classes = [Perfis(P.CLIENTE)]

    @extend_schema(tags=["Fidelidade"], summary="Aderir ao programa (registra consentimento)",
                   request=sz.AdesaoSerializer, responses={201: sz.SaldoSerializer, **erros(401, 403, 409, 422)})
    def post(self, request):
        dados = sz.AdesaoSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        if not dados.validated_data["aceite"]:
            raise ValidacaoErro("A adesão exige consentimento explícito.",
                                details=[{"field": "aceite", "issue": "deve ser true"}])
        fidelidade.aderir(request.user, dados.validated_data["versaoTermo"], request.headers.get("X-Canal", "")[:10])
        request.user.refresh_from_db()
        return Response(_saldo(request.user), status=status.HTTP_201_CREATED)

    @extend_schema(tags=["Fidelidade"], summary="Revogar consentimento e sair do programa",
                   responses={204: None, **erros(401, 403, 409)})
    def delete(self, request):
        fidelidade.revogar(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class FidelidadeSaldoView(APIView):
    permission_classes = [Perfis(P.CLIENTE)]

    @extend_schema(tags=["Fidelidade"], summary="Saldo de pontos", responses={200: sz.SaldoSerializer, **erros(401, 403)})
    def get(self, request):
        return Response(_saldo(request.user))


class FidelidadeExtratoView(GenericAPIView):
    permission_classes = [Perfis(P.CLIENTE)]
    serializer_class = sz.MovimentoFidelidadeSerializer

    @extend_schema(tags=["Fidelidade"], summary="Extrato de pontos",
                   responses={200: sz.MovimentoFidelidadeSerializer(many=True), **erros(401, 403)})
    def get(self, request):
        qs = MovimentoFidelidade.objects.filter(conta__cliente=request.user)
        pagina = self.paginate_queryset(qs)
        return self.get_paginated_response(sz.MovimentoFidelidadeSerializer(pagina, many=True).data)


class PromocoesView(GenericAPIView):
    serializer_class = sz.PromocaoSerializer

    def get_permissions(self):
        return [AllowAny()] if self.request.method == "GET" else [Perfis(*GESTAO)()]

    def get_authenticators(self):
        publico = _publico_no_get(self)
        return publico if publico is not None else super().get_authenticators()

    @extend_schema(tags=["Promoções"], summary="Promoções vigentes (público)",
                   parameters=[OpenApiParameter("unidadeId", int)],
                   responses={200: sz.PromocaoSerializer(many=True), **erros(422)}, auth=[])
    def get(self, request):
        from django.db.models import Q
        from django.utils import timezone
        agora = timezone.now()
        qs = Promocao.objects.filter(ativa=True, inicio__lte=agora, fim__gte=agora)
        unidade_id = _int_query(request, "unidadeId")
        if unidade_id:
            qs = qs.filter(Q(unidade_id=unidade_id) | Q(unidade__isnull=True))
        pagina = self.paginate_queryset(qs)
        return self.get_paginated_response(sz.PromocaoSerializer(pagina, many=True).data)

    @extend_schema(tags=["Promoções"], summary="Criar promoção — ADMIN (rede) / GERENTE (unidade)",
                   responses={201: sz.PromocaoSerializer, **erros(401, 403, 404, 409, 422)})
    def post(self, request):
        dados = sz.PromocaoSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        promo = catalogo.criar_promocao(request.user, dict(dados.validated_data))
        return Response(sz.PromocaoSerializer(promo).data, status=status.HTTP_201_CREATED)


class MeusDadosView(APIView):
    @extend_schema(tags=["LGPD"], summary="Exportar meus dados pessoais (acesso/portabilidade)",
                   responses={200: OpenApiTypes.OBJECT, **erros(401)})
    def get(self, request):
        return Response(usuarios.exportar_dados(request.user))


class ConsentimentosView(APIView):
    @extend_schema(tags=["LGPD"], summary="Consentimentos vigentes", responses={200: OpenApiTypes.OBJECT, **erros(401)})
    def get(self, request):
        return Response({"data": usuarios.consentimentos_vigentes(request.user)})

    @extend_schema(tags=["LGPD"], summary="Conceder ou revogar consentimento por finalidade",
                   request=sz.ConsentimentoEntradaSerializer,
                   responses={200: OpenApiTypes.OBJECT, **erros(401, 403, 409, 422)})
    def post(self, request):
        dados = sz.ConsentimentoEntradaSerializer(data=request.data)
        dados.is_valid(raise_exception=True)
        usuarios.registrar_consentimento(request.user, dados.validated_data["finalidade"],
                                         dados.validated_data["concedido"])
        return Response({"data": usuarios.consentimentos_vigentes(request.user)})


class MinhaContaView(APIView):
    permission_classes = [Perfis(P.CLIENTE)]

    @extend_schema(tags=["LGPD"], summary="Excluir minha conta (anonimização)",
                   responses={204: None, **erros(401, 403, 409)})
    def delete(self, request):
        usuarios.anonimizar_conta(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AuditoriaView(GenericAPIView):
    permission_classes = [Perfis(*GESTAO)]
    serializer_class = sz.AuditoriaSerializer

    @extend_schema(tags=["Auditoria e Relatórios"], summary="Trilha de auditoria — ADMIN (rede) / GERENTE (unidade)",
                   parameters=[OpenApiParameter("acao", str), OpenApiParameter("entidade", str),
                               OpenApiParameter("entidadeId", str)],
                   responses={200: sz.AuditoriaSerializer(many=True), **erros(401, 403)})
    def get(self, request):
        qs = LogAuditoria.objects.all()
        if request.user.perfil == P.GERENTE.value:
            qs = qs.filter(unidade_id=request.user.unidade_id)
        for param, campo in (("acao", "acao"), ("entidade", "entidade"), ("entidadeId", "entidade_id")):
            if request.query_params.get(param):
                qs = qs.filter(**{campo: request.query_params[param]})
        pagina = self.paginate_queryset(qs)
        return self.get_paginated_response(sz.AuditoriaSerializer(pagina, many=True).data)


class RelatorioCanalView(APIView):
    permission_classes = [Perfis(*GESTAO)]

    @extend_schema(tags=["Auditoria e Relatórios"], summary="Pedidos e faturamento por canal (multicanalidade)",
                   parameters=[OpenApiParameter("unidadeId", int), OpenApiParameter("dataInicio", OpenApiTypes.DATE),
                               OpenApiParameter("dataFim", OpenApiTypes.DATE)],
                   responses={200: sz.RelatorioCanalSerializer(many=True), **erros(401, 403, 422)})
    def get(self, request):
        from django.utils.dateparse import parse_date
        datas = {}
        for nome in ("dataInicio", "dataFim"):
            valor = request.query_params.get(nome)
            if valor:
                datas[nome] = parse_date(valor)
                if not datas[nome]:
                    raise ValidacaoErro("Data inválida.", details=[{"field": nome, "issue": "use AAAA-MM-DD"}])
        linhas = catalogo.relatorio_por_canal(request.user, _int_query(request, "unidadeId"),
                                              datas.get("dataInicio"), datas.get("dataFim"))
        return Response({"data": sz.RelatorioCanalSerializer(linhas, many=True).data})


class HealthView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(tags=["Saúde"], summary="Health check (disponibilidade)", responses={200: OpenApiTypes.OBJECT},
                   auth=[])
    def get(self, request):
        with connection.cursor() as c:
            c.execute("SELECT 1")
        return Response({"status": "ok", "database": "ok", "versao": settings.SPECTACULAR_SETTINGS["VERSION"]})
