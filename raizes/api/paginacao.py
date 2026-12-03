import math

from rest_framework.exceptions import ValidationError
from rest_framework.pagination import BasePagination
from rest_framework.response import Response


class Paginacao(BasePagination):
    limite_padrao = 10
    limite_maximo = 100

    def _inteiro(self, request, nome, padrao):
        valor = request.query_params.get(nome, padrao)
        try:
            valor = int(valor)
            if valor < 1:
                raise ValueError
        except (TypeError, ValueError):
            raise ValidationError({nome: ["deve ser um inteiro maior que zero"]})
        return valor

    def paginate_queryset(self, queryset, request, view=None):
        self.page = self._inteiro(request, "page", 1)
        self.limit = min(self._inteiro(request, "limit", self.limite_padrao), self.limite_maximo)
        self.total = queryset.count() if hasattr(queryset, "count") and not isinstance(queryset, list) else len(queryset)
        inicio = (self.page - 1) * self.limit
        return list(queryset[inicio:inicio + self.limit])

    def get_paginated_response(self, data):
        return Response({"data": data, "page": self.page, "limit": self.limit, "total": self.total,
                         "totalPages": math.ceil(self.total / self.limit) if self.total else 0})

    def get_paginated_response_schema(self, schema):
        return {"type": "object", "properties": {
            "data": schema, "page": {"type": "integer", "example": 1}, "limit": {"type": "integer", "example": 10},
            "total": {"type": "integer", "example": 42}, "totalPages": {"type": "integer", "example": 5}}}

    def get_schema_operation_parameters(self, view):
        return [
            {"name": "page", "in": "query", "required": False, "schema": {"type": "integer", "default": 1},
             "description": "Página (inicia em 1)"},
            {"name": "limit", "in": "query", "required": False, "schema": {"type": "integer", "default": 10,
                                                                          "maximum": 100},
             "description": "Itens por página (máx. 100)"},
        ]
