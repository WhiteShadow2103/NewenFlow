from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Usuario


class Command(BaseCommand):
    help = 'Vincula usuarios operativos activos con auth users por email. Por defecto es dry-run.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--apply',
            action='store_true',
            help='Aplica los cambios. Sin esta bandera solo muestra el reporte.',
        )

    def handle(self, *args, **options):
        apply_changes = bool(options.get('apply'))
        auth_user_model = get_user_model()

        usuarios_operativos = Usuario.objects.select_related('auth_user').filter(activo=True)

        total = 0
        already_linked = 0
        linked_now = 0
        skipped_no_email = 0
        skipped_not_found = 0
        skipped_ambiguous = 0

        self.stdout.write('--- Sync auth <-> usuario operativo (por email) ---')
        if not apply_changes:
            self.stdout.write('Modo: DRY-RUN (sin cambios)')

        with transaction.atomic():
            for usuario in usuarios_operativos:
                total += 1

                if usuario.auth_user_id:
                    already_linked += 1
                    continue

                email = (usuario.email or '').strip()
                if not email:
                    skipped_no_email += 1
                    self.stdout.write(self.style.WARNING(f'SIN EMAIL | Usuario ID {usuario.id} ({usuario.nombre})'))
                    continue

                matches = list(auth_user_model.objects.filter(email__iexact=email))
                if not matches:
                    skipped_not_found += 1
                    self.stdout.write(self.style.WARNING(f'NO MATCH | Usuario ID {usuario.id} | email={email}'))
                    continue

                if len(matches) > 1:
                    skipped_ambiguous += 1
                    self.stdout.write(self.style.WARNING(f'AMBIGUO | Usuario ID {usuario.id} | email={email} | matches={len(matches)}'))
                    continue

                auth_user = matches[0]
                self.stdout.write(self.style.SUCCESS(f'LINK | Usuario ID {usuario.id} -> auth_user ID {auth_user.id} | email={email}'))

                if apply_changes:
                    usuario.auth_user = auth_user
                    usuario.save(update_fields=['auth_user'])
                linked_now += 1

            if not apply_changes:
                transaction.set_rollback(True)

        self.stdout.write('--- Resumen ---')
        self.stdout.write(f'Total operativos activos: {total}')
        self.stdout.write(f'Ya vinculados: {already_linked}')
        self.stdout.write(f'Vinculables detectados: {linked_now}')
        self.stdout.write(f'Sin email: {skipped_no_email}')
        self.stdout.write(f'Sin match auth_user: {skipped_not_found}')
        self.stdout.write(f'Ambiguos: {skipped_ambiguous}')

        if apply_changes:
            self.stdout.write(self.style.SUCCESS('Cambios aplicados.'))
        else:
            self.stdout.write(self.style.WARNING('Dry-run completado. Usa --apply para persistir cambios.'))
