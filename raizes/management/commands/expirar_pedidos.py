from django.core.management.base import BaseCommand

from raizes.application.pedidos import expirar_pedidos_nao_pagos


class Command(BaseCommand):
    help = "Cancela pedidos não pagos após PEDIDO_EXPIRACAO_MINUTOS e devolve o estoque (agendar via cron)."

    def add_arguments(self, parser):
        parser.add_argument("--minutos", type=int, default=None)

    def handle(self, *args, **opts):
        total = expirar_pedidos_nao_pagos(opts["minutos"])
        self.stdout.write(self.style.SUCCESS(f"{total} pedido(s) expirado(s)."))
