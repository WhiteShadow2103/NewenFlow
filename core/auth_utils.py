from django.conf import settings

from core.models import Usuario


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


def list_permission_definitions():
    return [dict(item) for item in PERMISSION_DEFINITIONS]


def get_logged_operational_user(request):
    """Returns active operational user linked to request.user, with email fallback link."""
    if not request.user.is_authenticated:
        return None

    usuario = Usuario.objects.select_related('rol').filter(auth_user=request.user, activo=True).first()
    if usuario:
        return usuario

    auth_email = (request.user.email or '').strip()
    if not auth_email:
        return None

    usuario = Usuario.objects.select_related('rol').filter(email__iexact=auth_email, activo=True).first()
    if usuario and not usuario.auth_user_id:
        usuario.auth_user = request.user
        usuario.save(update_fields=['auth_user'])
    return usuario


def role_name_for(request):
    usuario = get_logged_operational_user(request)
    if not usuario or not usuario.rol_id:
        return ''
    return (usuario.rol.nombre or '').strip()


def has_role_keyword(role_name, keywords):
    role_normalized = (role_name or '').lower()
    return any(keyword in role_normalized for keyword in keywords)


def infer_default_permission_codes_for_role(role_name):
    role_name = (role_name or '').strip()
    if not role_name:
        return set()

    can_manage_supervision = has_role_keyword(role_name, ['supervisor', 'jefe', 'encargado', 'coordinador'])
    can_view_bodegas = can_manage_supervision or has_role_keyword(role_name, ['bodega', 'bodeg', 'inventario', 'logistica'])
    can_view_sala_ventas = can_manage_supervision or has_role_keyword(role_name, ['vendedor', 'venta', 'comercial'])
    can_manage_pedidos_from_bodega = has_role_keyword(role_name, ['bodega', 'bodeg', 'inventario', 'logistica'])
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


def _access_from_permission_codes(codes, is_superuser=False):
    if is_superuser:
        codes = {item['codigo'] for item in PERMISSION_DEFINITIONS}
    codes = set(codes)

    can_view_dashboard = 'view_dashboard' in codes
    can_view_bodegas = 'view_bodegas' in codes
    can_manage_bodega_ops = can_view_bodegas and 'manage_bodega_ops' in codes
    can_register_new_product = can_manage_bodega_ops and 'register_new_product' in codes

    can_view_sala_ventas = 'view_sala_ventas' in codes
    can_register_sales = can_view_sala_ventas and 'register_sales' in codes
    can_create_clients_from_sales = can_register_sales and 'create_clients_from_sales' in codes

    can_view_pedidos = 'view_pedidos' in codes
    can_view_all_pedidos = can_view_pedidos and 'view_all_pedidos' in codes
    can_manage_pedidos_states = can_view_pedidos and 'manage_pedidos_states' in codes
    can_manage_all_pedidos_states = can_manage_pedidos_states and can_view_all_pedidos and 'manage_all_pedidos_states' in codes

    return {
        'can_view_dashboard': can_view_dashboard,
        'can_view_bodegas': can_view_bodegas,
        'can_manage_bodega_ops': can_manage_bodega_ops,
        'can_register_new_product': can_register_new_product,
        'can_view_sala_ventas': can_view_sala_ventas,
        'can_register_sales': can_register_sales,
        'can_create_clients_from_sales': can_create_clients_from_sales,
        'can_view_pedidos': can_view_pedidos,
        'can_view_all_pedidos': can_view_all_pedidos,
        'can_manage_pedidos_states': can_manage_pedidos_states,
        'can_manage_all_pedidos_states': can_manage_all_pedidos_states,
    }


def is_dev_bypass_enabled(request, setting_name='USERHUB_DEV_BYPASS'):
    bypass_flag = bool(getattr(settings, setting_name, False))
    if not (settings.DEBUG and bypass_flag):
        return False

    if not request.user.is_authenticated:
        return True

    return get_logged_operational_user(request) is None


def build_userhub_access_context(request, setting_name='USERHUB_DEV_BYPASS'):
    role_name = role_name_for(request)
    is_superuser = bool(request.user.is_authenticated and request.user.is_superuser)
    dev_bypass_mode = is_dev_bypass_enabled(request, setting_name=setting_name)

    if dev_bypass_mode:
        return {
            'user_role_name': 'Bypass DEV (sin auth)',
            'dev_bypass_mode': True,
            'can_view_dashboard': True,
            'can_view_bodegas': True,
            'can_manage_bodega_ops': True,
            'can_register_new_product': True,
            'can_view_sala_ventas': True,
            'can_register_sales': True,
            'can_create_clients_from_sales': True,
            'can_view_pedidos': True,
            'can_view_all_pedidos': True,
            'can_manage_pedidos_states': True,
            'can_manage_all_pedidos_states': True,
        }

    usuario = get_logged_operational_user(request)
    role_permission_codes = set()
    if usuario and usuario.rol_id:
        role_permission_codes = set(usuario.rol.permisos.values_list('codigo', flat=True))

    if role_permission_codes:
        access = _access_from_permission_codes(role_permission_codes, is_superuser=is_superuser)
    else:
        fallback_codes = infer_default_permission_codes_for_role(role_name)
        access = _access_from_permission_codes(fallback_codes, is_superuser=is_superuser)

    return {
        'user_role_name': role_name,
        'dev_bypass_mode': False,
        **access,
    }
