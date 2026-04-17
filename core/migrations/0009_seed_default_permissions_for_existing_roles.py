from django.db import migrations


PERMISSION_DEFINITIONS = [
    {
        'codigo': 'view_dashboard',
        'nombre': 'Ver dashboard',
        'descripcion': 'Permite acceder al dashboard operativo.',
        'modulo': 'Dashboard',
    },
    {
        'codigo': 'view_bodegas',
        'nombre': 'Ver bodegas',
        'descripcion': 'Permite acceder al modulo de bodegas.',
        'modulo': 'Bodegas',
    },
    {
        'codigo': 'manage_bodega_ops',
        'nombre': 'Gestionar operaciones de bodega',
        'descripcion': 'Permite ingresos y transferencias de stock.',
        'modulo': 'Bodegas',
    },
    {
        'codigo': 'register_new_product',
        'nombre': 'Registrar productos nuevos',
        'descripcion': 'Permite crear producto nuevo desde bodega con ingreso inicial.',
        'modulo': 'Bodegas',
    },
    {
        'codigo': 'view_sala_ventas',
        'nombre': 'Ver sala de ventas',
        'descripcion': 'Permite acceder al modulo de sala de ventas.',
        'modulo': 'Ventas',
    },
    {
        'codigo': 'register_sales',
        'nombre': 'Registrar ventas',
        'descripcion': 'Permite registrar ventas en sala.',
        'modulo': 'Ventas',
    },
    {
        'codigo': 'create_clients_from_sales',
        'nombre': 'Crear clientes desde ventas',
        'descripcion': 'Permite alta rapida de cliente desde sala de ventas.',
        'modulo': 'Ventas',
    },
    {
        'codigo': 'view_pedidos',
        'nombre': 'Ver pedidos',
        'descripcion': 'Permite acceder al modulo de pedidos.',
        'modulo': 'Pedidos',
    },
    {
        'codigo': 'view_all_pedidos',
        'nombre': 'Ver todos los pedidos',
        'descripcion': 'Permite ver pedidos globales, no solo propios.',
        'modulo': 'Pedidos',
    },
    {
        'codigo': 'manage_pedidos_states',
        'nombre': 'Gestionar estados de pedidos',
        'descripcion': 'Permite cambiar estados de pedidos.',
        'modulo': 'Pedidos',
    },
    {
        'codigo': 'manage_all_pedidos_states',
        'nombre': 'Gestionar estados globales de pedidos',
        'descripcion': 'Permite cambiar estados de cualquier pedido.',
        'modulo': 'Pedidos',
    },
]


def _has_role_keyword(role_name, keywords):
    role_normalized = (role_name or '').lower()
    return any(keyword in role_normalized for keyword in keywords)


def _infer_default_permission_codes_for_role(role_name):
    role_name = (role_name or '').strip()
    if not role_name:
        return set()

    can_manage_supervision = _has_role_keyword(role_name, ['supervisor', 'jefe', 'encargado', 'coordinador'])
    can_view_bodegas = can_manage_supervision or _has_role_keyword(role_name, ['bodega', 'bodeg', 'inventario', 'logistica'])
    can_view_sala_ventas = can_manage_supervision or _has_role_keyword(role_name, ['vendedor', 'venta', 'comercial'])
    can_manage_pedidos_from_bodega = _has_role_keyword(role_name, ['bodega', 'bodeg', 'inventario', 'logistica'])
    can_view_all_pedidos = can_manage_supervision or can_manage_pedidos_from_bodega
    can_view_pedidos = can_view_sala_ventas or can_view_all_pedidos

    result = {'view_dashboard'}
    if can_view_bodegas:
        result.add('view_bodegas')
        result.add('manage_bodega_ops')
        result.add('register_new_product')
    if can_view_sala_ventas:
        result.add('view_sala_ventas')
        result.add('register_sales')
        result.add('create_clients_from_sales')
    if can_view_pedidos:
        result.add('view_pedidos')
        result.add('manage_pedidos_states')
    if can_view_all_pedidos:
        result.add('view_all_pedidos')
        result.add('manage_all_pedidos_states')
    return result


def seed_existing_roles_permissions(apps, schema_editor):
    Rol = apps.get_model('core', 'Rol')
    Permiso = apps.get_model('core', 'Permiso')
    RolPermiso = apps.get_model('core', 'RolPermiso')

    for item in PERMISSION_DEFINITIONS:
        Permiso.objects.update_or_create(
            codigo=item['codigo'],
            defaults={
                'nombre': item['nombre'],
                'descripcion': item['descripcion'],
                'modulo': item['modulo'],
            },
        )

    permission_map = {
        permiso.codigo: permiso.id
        for permiso in Permiso.objects.all()
    }

    for rol in Rol.objects.all():
        has_any_permission = RolPermiso.objects.filter(rol_id=rol.id).exists()
        if has_any_permission:
            continue

        default_codes = _infer_default_permission_codes_for_role(rol.nombre)
        rows_to_create = []
        for code in default_codes:
            permiso_id = permission_map.get(code)
            if permiso_id:
                rows_to_create.append(RolPermiso(rol_id=rol.id, permiso_id=permiso_id))

        if rows_to_create:
            RolPermiso.objects.bulk_create(rows_to_create, ignore_conflicts=True)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_permiso_rolpermiso_and_rol_permisos'),
    ]

    operations = [
        migrations.RunPython(seed_existing_roles_permissions, noop_reverse),
    ]
