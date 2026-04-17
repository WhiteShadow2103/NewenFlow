from django.core.management.base import BaseCommand

from AdminHub.views import _ensure_pedido_salida_link, _extract_linked_salida_id_from_pedido
from core.models import DetallePedido, Pedido


class Command(BaseCommand):
    help = 'Vincula pedidos historicos con su salida asociada agregando token [SALIDA_ID:x] en observaciones.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--estado',
            default='Despachado',
            help='Estado de pedidos a analizar (por defecto: Despachado).',
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=0,
            help='Limite maximo de pedidos a procesar (0 = sin limite).',
        )

    def handle(self, *args, **options):
        estado = (options.get('estado') or 'Despachado').strip()
        limit = int(options.get('limit') or 0)

        pedidos_qs = Pedido.objects.filter(estado=estado).order_by('-fecha', '-id')
        if limit > 0:
            pedidos_qs = pedidos_qs[:limit]

        total = 0
        already_linked = 0
        linked_now = 0
        unresolved = 0

        for pedido in pedidos_qs:
            total += 1

            existing_link = _extract_linked_salida_id_from_pedido(pedido)
            if existing_link:
                already_linked += 1
                continue

            detalles_pedido = list(DetallePedido.objects.filter(pedido=pedido))
            if not detalles_pedido:
                unresolved += 1
                self.stdout.write(self.style.WARNING(f'Pedido #{pedido.id}: sin detalles, no se puede vincular.'))
                continue

            salida_id, linked_by_backfill = _ensure_pedido_salida_link(pedido, detalles_pedido)
            if salida_id and linked_by_backfill:
                linked_now += 1
                self.stdout.write(self.style.SUCCESS(f'Pedido #{pedido.id}: vinculado con salida #{salida_id}.'))
            else:
                unresolved += 1
                self.stdout.write(self.style.WARNING(f'Pedido #{pedido.id}: sin coincidencia unica para vincular.'))

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('Backfill finalizado.'))
        self.stdout.write(f'Total evaluados: {total}')
        self.stdout.write(f'Ya vinculados: {already_linked}')
        self.stdout.write(f'Vinculados ahora: {linked_now}')
        self.stdout.write(f'Sin resolver: {unresolved}')
