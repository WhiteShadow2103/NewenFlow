from django.http import HttpResponse, JsonResponse
from django.db import models, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.decorators import user_passes_test
from django.utils import timezone
from django.db.models.functions import Coalesce
from urllib.parse import urlencode
from datetime import datetime, time, timedelta, timezone as dt_timezone
from collections import defaultdict
import re
import json

from core.auth_utils import get_logged_operational_user, infer_default_permission_codes_for_role, list_permission_definitions
from core.models import Rol, Usuario, Bodega, Cliente, Producto, Proveedor, Stock, Categoria, UnidadMedida, Entrada, DetalleEntrada, Salida, DetalleSalida, Pedido, DetallePedido, Permiso
from core.forms import BodegaForm, ClienteForm, TrabajadorForm, ProductoForm, StockForm


def _is_admin_user(user):
    return user.is_authenticated and user.is_superuser


admin_required = user_passes_test(_is_admin_user, login_url='/login/')

ENTRY_DOCUMENT_TYPES = [
    'Factura',
    'Guia de despacho',
    'Boleta',
    'Orden de compra',
    'Nota de credito',
    'Otro',
]


def _build_stock_rows(productos, stock_items):
    grouped = {}
    product_ids_with_stock = set()

    for item in stock_items:
        key = (item.producto_id, item.bodega_id)
        product_ids_with_stock.add(item.producto_id)
        if key not in grouped:
            grouped[key] = {
                'producto': item.producto,
                'bodega': item.bodega,
                'stock': 0,
                'disabled': False,
            }
        grouped[key]['stock'] += item.cantidad

    filas = list(grouped.values())

    for producto in productos:
        if producto.id not in product_ids_with_stock:
            filas.append({
                'producto': producto,
                'bodega': None,
                'stock': 0,
                'disabled': True,
            })

    filas.sort(
        key=lambda fila: (
            1 if fila['disabled'] else 0,
            (fila['producto'].nombre or '').lower(),
            (fila['bodega'].nombre.lower() if fila['bodega'] else ''),
        )
    )
    return filas


def _sync_producto_activo(producto):
    total_stock = Stock.objects.filter(producto=producto).aggregate(total=models.Sum('cantidad'))
    has_stock = (total_stock.get('total') or 0) > 0
    if producto.activo != has_stock:
        producto.activo = has_stock
        producto.save(update_fields=['activo'])


def _get_producto_usage_counts(producto_id):
    stock_count = Stock.objects.filter(producto_id=producto_id).count()
    detalle_entrada_count = DetalleEntrada.objects.filter(producto_id=producto_id).count()
    detalle_salida_count = DetalleSalida.objects.filter(producto_id=producto_id).count()
    detalle_pedido_count = DetallePedido.objects.filter(producto_id=producto_id).count()
    movement_total = detalle_entrada_count + detalle_salida_count + detalle_pedido_count
    return {
        'stock_count': stock_count,
        'detalle_entrada_count': detalle_entrada_count,
        'detalle_salida_count': detalle_salida_count,
        'detalle_pedido_count': detalle_pedido_count,
        'movement_total': movement_total,
    }


def _transfer_stock(post_data):
    producto_id = post_data.get('producto_id')
    bodega_origen_id = post_data.get('bodega_origen_id')
    bodega_destino_id = post_data.get('bodega_destino_id')
    cantidad_raw = post_data.get('cantidad_transferir')

    if not (producto_id and bodega_origen_id and bodega_destino_id and cantidad_raw):
        return False, 'Debes completar todos los campos de la transferencia.'

    try:
        cantidad = int(cantidad_raw)
    except (TypeError, ValueError):
        return False, 'La cantidad a transferir debe ser un numero entero.'

    if cantidad <= 0:
        return False, 'La cantidad a transferir debe ser mayor a cero.'

    if str(bodega_origen_id) == str(bodega_destino_id):
        return False, 'La bodega de origen y destino no pueden ser la misma.'

    stock_origen = Stock.objects.filter(
        producto_id=producto_id,
        bodega_id=bodega_origen_id,
    ).first()

    if not stock_origen:
        return False, 'No existe stock del producto en la bodega de origen.'

    if stock_origen.cantidad < cantidad:
        return False, 'La bodega de origen no tiene stock suficiente para transferir.'

    with transaction.atomic():
        stock_destino = Stock.objects.filter(
            producto_id=producto_id,
            bodega_id=bodega_destino_id,
        ).first()

        if stock_destino:
            stock_destino.cantidad += cantidad
            stock_destino.save()
        else:
            Stock.objects.create(
                producto_id=producto_id,
                bodega_id=bodega_destino_id,
                cantidad=cantidad,
            )

        stock_origen.cantidad -= cantidad
        if stock_origen.cantidad == 0:
            stock_origen.delete()
        else:
            stock_origen.save()

        _sync_producto_activo(stock_origen.producto)

    return True, 'Transferencia realizada correctamente.'


def _register_entry_and_increment_stock(
    *,
    proveedor,
    bodega_destino,
    recepcionado_por,
    tipo_documento,
    numero_documento,
    observaciones,
    producto,
    cantidad,
    costo_unitario,
):
    with transaction.atomic():
        entrada = Entrada.objects.create(
            proveedor=proveedor,
            bodega_destino=bodega_destino,
            recepcionado_por=recepcionado_por,
            tipo_documento=tipo_documento,
            numero_documento=numero_documento,
            observaciones=observaciones,
        )
        DetalleEntrada.objects.create(
            entrada=entrada,
            producto=producto,
            cantidad=cantidad,
            costo_unitario=costo_unitario,
        )

        stock_obj = Stock.objects.select_for_update().filter(producto=producto, bodega=bodega_destino).first()
        if stock_obj:
            stock_obj.cantidad += cantidad
            stock_obj.save(update_fields=['cantidad'])
        else:
            Stock.objects.create(producto=producto, bodega=bodega_destino, cantidad=cantidad)

        _sync_producto_activo(producto)


def _append_admin_observation(current_text, extra_line):
    base = (current_text or '').strip()
    if not base:
        return extra_line
    return f'{base}\n{extra_line}'


def _build_pedido_salida_token(salida_id):
    return f'[SALIDA_ID:{salida_id}]'


def _extract_linked_salida_id_from_pedido(pedido):
    obs = pedido.observaciones or ''
    match = re.search(r'\[SALIDA_ID:(\d+)\]', obs)
    if not match:
        return None
    try:
        return int(match.group(1))
    except (TypeError, ValueError):
        return None


def _build_detail_signature_from_pedido(detalles_pedido):
    grouped = {}
    for detalle in detalles_pedido:
        grouped.setdefault(detalle.producto_id, 0)
        grouped[detalle.producto_id] += int(detalle.cantidad or 0)
    return sorted(grouped.items(), key=lambda item: item[0])


def _build_detail_signature_from_salida(salida_id):
    grouped = {}
    for detalle in DetalleSalida.objects.filter(salida_id=salida_id):
        grouped.setdefault(detalle.producto_id, 0)
        grouped[detalle.producto_id] += int(detalle.cantidad or 0)
    return sorted(grouped.items(), key=lambda item: item[0])


def _find_matching_salida_for_pedido(pedido, detalles_pedido):
    pedido_signature = _build_detail_signature_from_pedido(detalles_pedido)
    if not pedido_signature:
        return None

    salidas_qs = Salida.objects.filter(
        tipo_destino='Cliente',
        destino_id=pedido.cliente_id,
        bodega_origen_id=pedido.bodega_origen_id,
    ).order_by('-fecha', '-id')

    if pedido.ventas_por_id:
        salidas_qs = salidas_qs.filter(despachado_por_id=pedido.ventas_por_id)

    if pedido.fecha:
        date_from = pedido.fecha - timedelta(days=7)
        date_to = pedido.fecha + timedelta(days=7)
        salidas_qs = salidas_qs.filter(fecha__gte=date_from, fecha__lte=date_to)

    matches = []
    for salida in salidas_qs[:80]:
        linked_token = _build_pedido_salida_token(salida.id)
        linked_elsewhere = Pedido.objects.exclude(id=pedido.id).filter(observaciones__contains=linked_token).exists()
        if linked_elsewhere:
            continue

        salida_signature = _build_detail_signature_from_salida(salida.id)
        if salida_signature == pedido_signature:
            matches.append(salida)

    if len(matches) == 1:
        return matches[0]
    return None


def _ensure_pedido_salida_link(pedido, detalles_pedido):
    linked_salida_id = _extract_linked_salida_id_from_pedido(pedido)
    if linked_salida_id:
        return linked_salida_id, False

    matched_salida = _find_matching_salida_for_pedido(pedido, detalles_pedido)
    if not matched_salida:
        return None, False

    pedido.observaciones = _append_admin_observation(
        pedido.observaciones,
        _build_pedido_salida_token(matched_salida.id),
    )
    pedido.save(update_fields=['observaciones'])
    return matched_salida.id, True


def _get_bodega_impact_counts(bodega_id):
    stock_count = Stock.objects.filter(bodega_id=bodega_id).count()
    entradas_count = Entrada.objects.filter(bodega_destino_id=bodega_id).count()
    salidas_count = Salida.objects.filter(bodega_origen_id=bodega_id).count()
    pedidos_count = Pedido.objects.filter(bodega_origen_id=bodega_id).count()
    total = stock_count + entradas_count + salidas_count + pedidos_count
    return {
        'stock_count': stock_count,
        'entradas_count': entradas_count,
        'salidas_count': salidas_count,
        'pedidos_count': pedidos_count,
        'total': total,
    }


def _build_recent_entries(limit=20):
    entradas_qs = Entrada.objects.select_related('proveedor', 'bodega_destino', 'recepcionado_por').order_by('-fecha')[:limit]
    entradas = list(entradas_qs)
    entrada_ids = [entrada.id for entrada in entradas]
    detalles_entrada = list(DetalleEntrada.objects.filter(entrada_id__in=entrada_ids).select_related('producto'))
    detalles_por_entrada = {}

    for detalle in detalles_entrada:
        detalles_por_entrada.setdefault(detalle.entrada_id, []).append(detalle)

    entradas_recientes = []
    for entrada in entradas:
        detalles = detalles_por_entrada.get(entrada.id, [])
        total_unidades = sum(det.cantidad for det in detalles)
        total_costo = sum(det.cantidad * det.costo_unitario for det in detalles)
        entradas_recientes.append({
            'entrada': entrada,
            'detalles': detalles,
            'total_unidades': total_unidades,
            'total_costo': total_costo,
        })

    return entradas_recientes


def _redirect_admin_bodegas_with_query(params):
    base_url = reverse('admin_bodegas')
    return redirect(f"{base_url}?{urlencode(params)}")


def _redirect_admin_trabajadores_with_query(params):
    base_url = reverse('admin_trabajadores')
    return redirect(f"{base_url}?{urlencode(params)}")


def _set_roles_modal_state(request, message='', tag='info', open_modal=True):
    request.session['roles_modal_state'] = {
        'open_modal': open_modal,
        'message': message,
        'tag': tag,
    }


def _pop_roles_modal_state(request):
    state = request.session.pop('roles_modal_state', None)
    if not state:
        return {
            'open_modal': False,
            'message': '',
            'tag': '',
        }
    return {
        'open_modal': bool(state.get('open_modal')),
        'message': state.get('message', ''),
        'tag': state.get('tag', ''),
    }


def _ensure_permission_catalog():
    for item in list_permission_definitions():
        Permiso.objects.update_or_create(
            codigo=item['codigo'],
            defaults={
                'nombre': item['nombre'],
                'descripcion': item.get('descripcion', ''),
                'modulo': item.get('modulo', 'General'),
            },
        )


def _permissions_grouped_for_modal():
    grouped = defaultdict(list)
    for permiso in Permiso.objects.all().order_by('modulo', 'nombre'):
        grouped[permiso.modulo].append(permiso)
    return dict(grouped)


def _roles_with_permission_codes(roles):
    result = []
    for rol in roles:
        assigned_codes = set(rol.permisos.values_list('codigo', flat=True))
        result.append({
            'rol': rol,
            'assigned_codes': assigned_codes,
        })
    return result


def _get_trabajador_impact_counts(trabajador_id):
    entradas_count = Entrada.objects.filter(recepcionado_por_id=trabajador_id).count()
    salidas_count = Salida.objects.filter(despachado_por_id=trabajador_id).count()
    pedidos_count = Pedido.objects.filter(ventas_por_id=trabajador_id).count()
    total = entradas_count + salidas_count + pedidos_count
    return {
        'entradas_count': entradas_count,
        'salidas_count': salidas_count,
        'pedidos_count': pedidos_count,
        'total': total,
    }


def _get_cliente_impact_counts(cliente_id):
    pedidos_count = Pedido.objects.filter(cliente_id=cliente_id).count()
    return {
        'pedidos_count': pedidos_count,
        'total': pedidos_count,
    }


def _get_logged_operational_user(request):
    return get_logged_operational_user(request)


def _sync_trabajador_auth_user(*, trabajador, raw_password=''):
    AuthUser = get_user_model()
    email = (trabajador.email or '').strip().lower()
    if not email:
        return False, 'El trabajador no tiene correo valido para credenciales de acceso.'

    auth_user = trabajador.auth_user
    existing_by_email = AuthUser.objects.filter(email__iexact=email).first()

    if auth_user and existing_by_email and auth_user.id != existing_by_email.id:
        return False, 'Ya existe una cuenta de acceso con el correo indicado.'

    if not auth_user:
        auth_user = existing_by_email

    if not auth_user:
        username = email
        if AuthUser.objects.filter(username__iexact=username).exists():
            username = f"{email.split('@')[0]}.{trabajador.id}"

        auth_user = AuthUser.objects.create_user(
            username=username,
            email=email,
            password=raw_password or None,
        )

    auth_user.email = email
    auth_user.is_active = bool(trabajador.activo)
    if raw_password:
        auth_user.set_password(raw_password)
    auth_user.save()

    if trabajador.auth_user_id != auth_user.id:
        trabajador.auth_user = auth_user
        trabajador.save(update_fields=['auth_user'])

    return True, ''


def _parse_iso_date(date_str):
    value = (date_str or '').strip()
    if not value:
        return None
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except ValueError:
        return None


def _build_dashboard_filters(request):
    today = timezone.localdate()
    default_start = today.replace(day=1)

    fecha_desde = _parse_iso_date(request.GET.get('fecha_desde')) or default_start
    fecha_hasta = _parse_iso_date(request.GET.get('fecha_hasta')) or today
    if fecha_desde > fecha_hasta:
        fecha_desde, fecha_hasta = fecha_hasta, fecha_desde

    bodega_id_raw = (request.GET.get('bodega_id') or '').strip()
    bodega_id = bodega_id_raw if bodega_id_raw.isdigit() else ''

    return {
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'bodega_id': bodega_id,
        'quick_range': (request.GET.get('quick_range') or '').strip(),
    }


def _local_date_bounds_utc(fecha_desde, fecha_hasta):
    current_tz = timezone.get_current_timezone()
    start_local = timezone.make_aware(datetime.combine(fecha_desde, time.min), current_tz)
    end_local = timezone.make_aware(datetime.combine(fecha_hasta, time.max), current_tz)
    return start_local.astimezone(dt_timezone.utc), end_local.astimezone(dt_timezone.utc)


def _get_dashboard_queryset(filters):
    return _get_dashboard_queryset_for_range(filters['fecha_desde'], filters['fecha_hasta'], filters['bodega_id'])


def _get_dashboard_queryset_for_range(fecha_desde, fecha_hasta, bodega_id=''):
    fecha_inicio_utc, fecha_fin_utc = _local_date_bounds_utc(fecha_desde, fecha_hasta)

    detalles_qs = DetalleSalida.objects.select_related('salida', 'producto', 'salida__bodega_origen').filter(
        salida__tipo_destino='Cliente',
        salida__fecha__gte=fecha_inicio_utc,
        salida__fecha__lte=fecha_fin_utc,
    )
    salidas_qs = Salida.objects.filter(
        tipo_destino='Cliente',
        fecha__gte=fecha_inicio_utc,
        fecha__lte=fecha_fin_utc,
    )
    if bodega_id:
        detalles_qs = detalles_qs.filter(salida__bodega_origen_id=bodega_id)
        salidas_qs = salidas_qs.filter(bodega_origen_id=bodega_id)
    return detalles_qs, salidas_qs


def _build_kpis(detalles_qs, salidas_qs):
    total_expr = models.ExpressionWrapper(
        models.F('cantidad') * models.F('precio_unitario'),
        output_field=models.IntegerField(),
    )
    kpis = detalles_qs.aggregate(
        total_unidades=Coalesce(models.Sum('cantidad'), 0),
        total_monto=Coalesce(models.Sum(total_expr), 0),
    )
    total_salidas = salidas_qs.count()
    total_unidades = int(kpis.get('total_unidades') or 0)
    total_monto = int(kpis.get('total_monto') or 0)
    ticket_promedio = round((total_monto / total_salidas), 2) if total_salidas else 0
    return {
        'total_salidas': total_salidas,
        'total_unidades': total_unidades,
        'total_monto': total_monto,
        'ticket_promedio': ticket_promedio,
    }


def _pct_delta(current, previous):
    if previous == 0:
        return 100.0 if current > 0 else 0.0
    return round(((current - previous) / previous) * 100, 2)


def _build_dashboard_payload(filters):
    detalles_qs, salidas_qs = _get_dashboard_queryset(filters)
    total_expr = models.ExpressionWrapper(
        models.F('cantidad') * models.F('precio_unitario'),
        output_field=models.IntegerField(),
    )

    current_kpis = _build_kpis(detalles_qs, salidas_qs)

    days_span = (filters['fecha_hasta'] - filters['fecha_desde']).days + 1
    previous_end = filters['fecha_desde'] - timedelta(days=1)
    previous_start = previous_end - timedelta(days=max(days_span - 1, 0))
    prev_detalles_qs, prev_salidas_qs = _get_dashboard_queryset_for_range(previous_start, previous_end, filters['bodega_id'])
    previous_kpis = _build_kpis(prev_detalles_qs, prev_salidas_qs)

    ventas_por_dia_map = {}
    for detalle in detalles_qs:
        dia_local = timezone.localtime(detalle.salida.fecha).date()
        ventas_por_dia_map.setdefault(dia_local, 0)
        ventas_por_dia_map[dia_local] += int(detalle.cantidad * detalle.precio_unitario)
    ventas_por_dia_rows = [
        {'dia': dia, 'total_monto': total}
        for dia, total in sorted(ventas_por_dia_map.items(), key=lambda item: item[0])
    ]

    top_productos_rows = list(
        detalles_qs
        .values('producto__nombre')
        .annotate(
            total_unidades=Coalesce(models.Sum('cantidad'), 0),
            total_monto=Coalesce(models.Sum(total_expr), 0),
        )
        .order_by('-total_unidades', '-total_monto')[:7]
    )

    por_bodega_rows = list(
        detalles_qs
        .values('salida__bodega_origen__nombre')
        .annotate(
            total_unidades=Coalesce(models.Sum('cantidad'), 0),
            total_monto=Coalesce(models.Sum(total_expr), 0),
        )
        .order_by('-total_monto')
    )

    fecha_inicio_utc, fecha_fin_utc = _local_date_bounds_utc(filters['fecha_desde'], filters['fecha_hasta'])
    bodega_id = filters.get('bodega_id')

    pedidos_qs = Pedido.objects.filter(fecha__gte=fecha_inicio_utc, fecha__lte=fecha_fin_utc)
    entradas_qs = Entrada.objects.filter(fecha__gte=fecha_inicio_utc, fecha__lte=fecha_fin_utc)
    transferencias_qs = Salida.objects.filter(
        tipo_destino='Transferencia',
        fecha__gte=fecha_inicio_utc,
        fecha__lte=fecha_fin_utc,
    )

    if bodega_id:
        pedidos_qs = pedidos_qs.filter(bodega_origen_id=bodega_id)
        entradas_qs = entradas_qs.filter(bodega_destino_id=bodega_id)
        transferencias_qs = transferencias_qs.filter(
            models.Q(bodega_origen_id=bodega_id) | models.Q(destino_id=int(bodega_id))
        )

    pedidos_por_estado = {
        'Pendiente': 0,
        'Confirmado': 0,
        'Despachado': 0,
        'Anulado': 0,
    }
    for estado, total in pedidos_qs.values_list('estado').annotate(total=models.Count('id')):
        estado_key = (estado or '').strip()
        if estado_key in pedidos_por_estado:
            pedidos_por_estado[estado_key] = int(total or 0)

    total_unidades_ingresadas = int(
        DetalleEntrada.objects.filter(entrada__in=entradas_qs).aggregate(
            total=Coalesce(models.Sum('cantidad'), 0)
        ).get('total') or 0
    )
    total_unidades_transferidas = int(
        DetalleSalida.objects.filter(salida__in=transferencias_qs).aggregate(
            total=Coalesce(models.Sum('cantidad'), 0)
        ).get('total') or 0
    )

    stock_qs = Stock.objects.select_related('producto', 'bodega').filter(producto__activo=True)
    if bodega_id:
        stock_qs = stock_qs.filter(bodega_id=bodega_id)

    alertas_stock = []
    for item in stock_qs:
        estado = None
        if int(item.cantidad or 0) == 0:
            estado = 'Sin stock'
        elif int(item.cantidad or 0) <= 5:
            estado = 'Stock bajo'

        if estado:
            alertas_stock.append({
                'producto': item.producto.nombre,
                'bodega': item.bodega.nombre,
                'cantidad': int(item.cantidad or 0),
                'estado': estado,
            })

    alertas_stock.sort(key=lambda row: (row['cantidad'], row['producto'].lower()))
    alertas_stock = alertas_stock[:12]

    bodega_nombre_by_id = {row.id: row.nombre for row in Bodega.objects.all()}
    movimientos_recientes = []

    for entrada in entradas_qs.select_related('proveedor', 'bodega_destino').order_by('-fecha')[:20]:
        movimientos_recientes.append({
            'fecha': timezone.localtime(entrada.fecha).strftime('%d/%m/%Y %H:%M'),
            'tipo': 'Ingreso',
            'origen': entrada.proveedor.nombre,
            'destino': entrada.bodega_destino.nombre,
        })

    for salida in transferencias_qs.select_related('bodega_origen').order_by('-fecha')[:20]:
        movimientos_recientes.append({
            'fecha': timezone.localtime(salida.fecha).strftime('%d/%m/%Y %H:%M'),
            'tipo': 'Transferencia',
            'origen': salida.bodega_origen.nombre,
            'destino': bodega_nombre_by_id.get(salida.destino_id, f'Bodega ID {salida.destino_id}'),
        })

    for salida in salidas_qs.select_related('bodega_origen').order_by('-fecha')[:20]:
        movimientos_recientes.append({
            'fecha': timezone.localtime(salida.fecha).strftime('%d/%m/%Y %H:%M'),
            'tipo': 'Venta',
            'origen': salida.bodega_origen.nombre,
            'destino': 'Cliente',
        })

    movimientos_recientes.sort(key=lambda row: datetime.strptime(row['fecha'], '%d/%m/%Y %H:%M'), reverse=True)
    movimientos_recientes = movimientos_recientes[:12]

    critico_stock_count = Stock.objects.filter(cantidad__lte=2).count()
    pedidos_pendientes_atrasados = Pedido.objects.filter(
        estado='Pendiente',
        fecha__lt=timezone.now() - timedelta(days=2),
    ).count()
    ventas_en_caida = current_kpis['total_monto'] < previous_kpis['total_monto']

    alerts = [
        {
            'type': 'danger' if critico_stock_count else 'success',
            'title': 'Stock critico',
            'value': critico_stock_count,
            'description': 'Productos con stock <= 2 unidades.',
            'href': reverse('admin_bodegas'),
            'cta': 'Ir a Bodegas',
        },
        {
            'type': 'warning' if pedidos_pendientes_atrasados else 'success',
            'title': 'Pendientes atrasados',
            'value': pedidos_pendientes_atrasados,
            'description': 'Pedidos pendientes con mas de 2 dias.',
            'href': reverse('admin_pedidos'),
            'cta': 'Ir a Pedidos',
        },
        {
            'type': 'warning' if ventas_en_caida else 'success',
            'title': 'Tendencia de ventas',
            'value': 'Baja' if ventas_en_caida else 'Estable/Alza',
            'description': 'Comparado con periodo anterior equivalente.',
            'href': reverse('admin_sala_ventas'),
            'cta': 'Ver Sala de Ventas',
        },
    ]

    payload = {
        'filters': {
            'fecha_desde': filters['fecha_desde'].isoformat(),
            'fecha_hasta': filters['fecha_hasta'].isoformat(),
            'bodega_id': filters['bodega_id'],
            'quick_range': filters.get('quick_range', ''),
        },
        'kpis': current_kpis,
        'kpis_prev': previous_kpis,
        'kpis_delta_pct': {
            'total_salidas': _pct_delta(current_kpis['total_salidas'], previous_kpis['total_salidas']),
            'total_unidades': _pct_delta(current_kpis['total_unidades'], previous_kpis['total_unidades']),
            'total_monto': _pct_delta(current_kpis['total_monto'], previous_kpis['total_monto']),
            'ticket_promedio': _pct_delta(current_kpis['ticket_promedio'], previous_kpis['ticket_promedio']),
        },
        'comparison': {
            'fecha_desde_prev': previous_start.isoformat(),
            'fecha_hasta_prev': previous_end.isoformat(),
        },
        'alerts': alerts,
        'charts': {
            'ventas_por_dia': {
                'labels': [row['dia'].isoformat() for row in ventas_por_dia_rows if row['dia']],
                'values': [int(row['total_monto'] or 0) for row in ventas_por_dia_rows],
            },
            'top_productos': {
                'labels': [row['producto__nombre'] for row in top_productos_rows],
                'values_unidades': [int(row['total_unidades'] or 0) for row in top_productos_rows],
                'values_monto': [int(row['total_monto'] or 0) for row in top_productos_rows],
            },
            'ventas_por_bodega': {
                'labels': [row['salida__bodega_origen__nombre'] for row in por_bodega_rows],
                'values_monto': [int(row['total_monto'] or 0) for row in por_bodega_rows],
                'values_unidades': [int(row['total_unidades'] or 0) for row in por_bodega_rows],
            },
            'pedidos_por_estado': {
                'labels': list(pedidos_por_estado.keys()),
                'values': [pedidos_por_estado[key] for key in pedidos_por_estado.keys()],
            },
            'movimientos_por_tipo': {
                'labels': ['Ingresos', 'Transferencias', 'Ventas'],
                'values': [total_unidades_ingresadas, total_unidades_transferidas, current_kpis['total_unidades']],
            },
        },
        'tables': {
            'alertas_stock': alertas_stock,
            'movimientos_recientes': movimientos_recientes,
        },
    }
    return payload

@admin_required
def editar_bodega(request, bodega_id):
    bodega = get_object_or_404(Bodega, id=bodega_id)
    if request.method == 'POST':
        form = BodegaForm(request.POST, instance=bodega)
        if form.is_valid():
            form.save()
            return _redirect_admin_bodegas_with_query({
                'modal_bodegas_open': 1,
                'modal_bodegas_tag': 'success',
                'modal_bodegas_message': 'Bodega actualizada correctamente.',
            })
        return _redirect_admin_bodegas_with_query({
            'modal_bodegas_open': 1,
            'modal_bodegas_tag': 'danger',
            'modal_bodegas_message': 'Error al actualizar la bodega. Revisa los datos ingresados.',
        })
    return _redirect_admin_bodegas_with_query({
        'modal_bodegas_open': 1,
    })

@admin_required
def eliminar_bodega(request, bodega_id):
    bodega = get_object_or_404(Bodega, id=bodega_id)
    if request.method == 'POST':
        impact = _get_bodega_impact_counts(bodega.id)
        confirm = request.POST.get('confirm')

        if impact['total'] > 0 and not confirm:
            mensaje = (
                f"Advertencia: esta bodega tiene datos asociados "
                f"(stock: {impact['stock_count']}, entradas: {impact['entradas_count']}, "
                f"salidas: {impact['salidas_count']}, pedidos: {impact['pedidos_count']})."
            )
            return _redirect_admin_bodegas_with_query({
                'modal_bodegas_open': 1,
                'modal_bodegas_tag': 'warning',
                'modal_bodegas_message': mensaje,
                'confirmar_eliminacion_bodega': bodega.id,
            })

        bodega.delete()
        return _redirect_admin_bodegas_with_query({
            'modal_bodegas_open': 1,
            'modal_bodegas_tag': 'success',
            'modal_bodegas_message': 'Bodega eliminada correctamente.',
        })
    return redirect('admin_bodegas')


@admin_required
def admin_home(request):
    return render(request, 'Home-Admin.html')

@admin_required
def admin_dashboard(request):
    filters = _build_dashboard_filters(request)
    payload = _build_dashboard_payload(filters)
    bodegas = Bodega.objects.all().order_by('nombre')
    return render(request, 'Dashboard-Admin.html', {
        'bodegas': bodegas,
        'dashboard_filters': payload['filters'],
        'dashboard_kpis': payload['kpis'],
    })


@admin_required
def admin_dashboard_metrics(request):
    filters = _build_dashboard_filters(request)
    payload = _build_dashboard_payload(filters)
    return JsonResponse(payload)

@admin_required
def admin_bodegas(request):
    bodegas = Bodega.objects.all()
    productos = Producto.objects.select_related('categoria', 'unidad_medida').all()
    categorias = Categoria.objects.all()
    unidades = UnidadMedida.objects.all()
    proveedores = Proveedor.objects.all().order_by('nombre')
    trabajadores_activos = Usuario.objects.select_related('rol').filter(activo=True).order_by('nombre')
    stock_items = Stock.objects.select_related('bodega', 'producto', 'producto__categoria', 'producto__unidad_medida')
    filas = _build_stock_rows(productos, stock_items)

    entradas_recientes = _build_recent_entries(limit=20)

    filtro_bodega_id = (request.GET.get('filtro_bodega_id') or '').strip()
    filtro_q = (request.GET.get('filtro_q') or '').strip().lower()
    if filtro_bodega_id:
        filas = [
            fila for fila in filas
            if fila['bodega'] and str(fila['bodega'].id) == filtro_bodega_id
        ]
    if filtro_q:
        filas = [
            fila for fila in filas
            if (
                filtro_q in (fila['producto'].sku or '').lower()
                or filtro_q in (fila['producto'].nombre or '').lower()
                or (fila['bodega'] and filtro_q in (fila['bodega'].nombre or '').lower())
            )
        ]

    # Manejo de formularios
    producto_form = ProductoForm()
    stock_form = StockForm()
    edit_id = request.GET.get('edit_id')
    edit_bodega_id = request.GET.get('edit_bodega_id')
    delete_id = request.GET.get('delete_id')
    delete_bodega_id = request.GET.get('delete_bodega_id')
    modal_bodegas_open = request.GET.get('modal_bodegas_open', False)
    modal_bodegas_message = request.GET.get('modal_bodegas_message', '')
    modal_bodegas_tag = request.GET.get('modal_bodegas_tag', '')
    confirm_bodega_id = request.GET.get('confirmar_eliminacion_bodega')
    confirm_bodega_nombre = None
    confirm_bodega_impact = None
    if confirm_bodega_id:
        bodega_confirm = Bodega.objects.filter(id=confirm_bodega_id).first()
        if bodega_confirm:
            confirm_bodega_nombre = bodega_confirm.nombre
            confirm_bodega_impact = _get_bodega_impact_counts(confirm_bodega_id)
    message = None
    tag = 'info'

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'add_producto':
            sku = (request.POST.get('sku') or '').strip()
            producto = Producto.objects.filter(sku=sku).first() if sku else None
            reused_existing = producto is not None

            proveedor_id = (request.POST.get('proveedor_id') or '').strip()
            recepcionado_por_id = (request.POST.get('recepcionado_por_id') or '').strip()
            tipo_documento = (request.POST.get('tipo_documento') or '').strip()
            numero_documento = (request.POST.get('numero_documento') or '').strip()
            observaciones = (request.POST.get('observaciones') or '').strip()
            bodega_id = (request.POST.get('bodega_id') or '').strip()
            stock_val = (request.POST.get('stock') or '').strip()
            costo_val = (request.POST.get('costo_ref') or '').strip()

            proveedor = Proveedor.objects.filter(id=proveedor_id).first()
            recepcionado_por = Usuario.objects.filter(id=recepcionado_por_id, activo=True).first()
            bodega_destino = Bodega.objects.filter(id=bodega_id).first()

            try:
                cantidad_entrada = int(stock_val)
                costo_unitario_entrada = int(float(costo_val))
            except (TypeError, ValueError):
                cantidad_entrada = 0
                costo_unitario_entrada = -1

            if not (proveedor and recepcionado_por and bodega_destino and tipo_documento and numero_documento):
                message = 'Debes completar proveedor, recepcion, bodega y documento para ingresar producto.'
                tag = 'danger'
            elif tipo_documento not in ENTRY_DOCUMENT_TYPES:
                message = 'El tipo de documento seleccionado no es valido.'
                tag = 'danger'
            elif cantidad_entrada <= 0:
                message = 'El stock inicial debe ser mayor a cero para registrar la entrada.'
                tag = 'danger'
            elif costo_unitario_entrada < 0:
                message = 'El costo de referencia no puede ser negativo.'
                tag = 'danger'

            if not producto:
                producto_form = ProductoForm(request.POST)
                if producto_form.is_valid():
                    producto = producto_form.save()
                else:
                    message = 'Error al agregar producto.'
                    tag = 'danger'

            if producto and message is None:
                _register_entry_and_increment_stock(
                    proveedor=proveedor,
                    bodega_destino=bodega_destino,
                    recepcionado_por=recepcionado_por,
                    tipo_documento=tipo_documento,
                    numero_documento=numero_documento,
                    observaciones=observaciones,
                    producto=producto,
                    cantidad=cantidad_entrada,
                    costo_unitario=costo_unitario_entrada,
                )
                message = 'Entrada registrada y stock actualizado para el producto existente.' if reused_existing else 'Producto ingresado y entrada registrada correctamente.'
                tag = 'success'
        elif action == 'edit_producto':
            producto_id = request.POST.get('producto_id')
            producto = Producto.objects.filter(id=producto_id).first()
            if producto:
                producto_form = ProductoForm(request.POST, instance=producto)
                if producto_form.is_valid():
                    producto_form.save()
                    # Actualizar stock si se envía
                    stock_val = request.POST.get('stock')
                    bodega_id = request.POST.get('bodega_id')
                    if stock_val is not None and bodega_id is not None:
                        stock_obj = Stock.objects.filter(producto=producto, bodega_id=bodega_id).first()
                        if stock_obj:
                            stock_obj.cantidad = int(stock_val)
                            stock_obj.save()
                        else:
                            Stock.objects.create(producto=producto, bodega_id=bodega_id, cantidad=int(stock_val))
                    message = 'Producto editado correctamente.'
                    tag = 'success'
                else:
                    message = 'Error al editar producto.'
                    tag = 'danger'
            else:
                message = 'El producto no existe.'
                tag = 'danger'
        elif action == 'edit_stock':
            stock_id = request.POST.get('stock_id')
            stock = Stock.objects.get(id=stock_id)
            stock_form = StockForm(request.POST, instance=stock)
            if stock_form.is_valid():
                stock_form.save()
                message = 'Stock editado correctamente.'
                tag = 'success'
            else:
                message = 'Error al editar stock.'
                tag = 'danger'
        elif action == 'transfer_stock':
            ok, transfer_message = _transfer_stock(request.POST)
            message = transfer_message
            tag = 'success' if ok else 'danger'
    return render(request, 'Bodegas-Admin.html', {
        'filas': filas,
        'bodegas': bodegas,
        'productos': productos,
        'categorias': categorias,
        'unidades': unidades,
        'entry_document_types': ENTRY_DOCUMENT_TYPES,
        'proveedores': proveedores,
        'trabajadores_activos': trabajadores_activos,
        'entradas_recientes': entradas_recientes,
        'producto_form': producto_form,
        'stock_form': stock_form,
        'edit_id': edit_id,
        'edit_bodega_id': edit_bodega_id,
        'delete_id': delete_id,
        'delete_bodega_id': delete_bodega_id,
        'modal_bodegas_open': modal_bodegas_open,
        'modal_bodegas_message': modal_bodegas_message,
        'modal_bodegas_tag': modal_bodegas_tag,
        'confirm_bodega_id': confirm_bodega_id,
        'confirm_bodega_nombre': confirm_bodega_nombre,
        'confirm_bodega_impact': confirm_bodega_impact,
        'filtro_bodega_id': filtro_bodega_id,
        'filtro_q': request.GET.get('filtro_q', ''),
        'message': message,
        'tag': tag
    })

@admin_required
def admin_sala_ventas(request):
    clientes = Cliente.objects.all().order_by('nombre')
    vendedor_actual = _get_logged_operational_user(request)
    vendedores_disponibles = Usuario.objects.select_related('rol').filter(activo=True, rol__nombre__icontains='vendedor').order_by('nombre')
    bypass_vendedor_activo = request.user.is_superuser and vendedor_actual is None
    bodegas = Bodega.objects.all().order_by('nombre')
    stock_disponible = Stock.objects.filter(cantidad__gt=0).select_related('bodega', 'producto').order_by('bodega__nombre', 'producto__nombre')

    if request.method == 'POST' and request.POST.get('action') == 'registrar_venta':
        vendedor_para_venta = vendedor_actual
        if not vendedor_para_venta and bypass_vendedor_activo:
            bypass_vendedor_id = (request.POST.get('bypass_vendedor_id') or '').strip()
            vendedor_para_venta = vendedores_disponibles.filter(id=bypass_vendedor_id).first() if bypass_vendedor_id else None

        if not vendedor_para_venta:
            messages.error(
                request,
                'Tu usuario autenticado no esta vinculado a un trabajador vendedor activo. Vincula la cuenta o usa el bypass de superuser para pruebas.',
            )
            return redirect('admin_sala_ventas')

        rol_nombre = (vendedor_para_venta.rol.nombre or '').strip().lower()
        if 'vendedor' not in rol_nombre:
            messages.error(
                request,
                'Solo un usuario operativo con rol Vendedor puede registrar ventas en sala.',
            )
            return redirect('admin_sala_ventas')

        cliente_id = request.POST.get('cliente_id')
        bodega_id = request.POST.get('bodega_id')
        producto_id = request.POST.get('producto_id')
        cantidad_raw = request.POST.get('cantidad')
        venta_items_json = (request.POST.get('venta_items_json') or '').strip()
        motivo_salida = (request.POST.get('motivo_salida') or 'Venta en sala').strip()
        observaciones = (request.POST.get('observaciones') or '').strip()

        if not (cliente_id and bodega_id):
            messages.error(request, 'Debes completar todos los campos obligatorios para registrar la venta.')
            return redirect('admin_sala_ventas')

        venta_items = []
        if venta_items_json:
            try:
                raw_items = json.loads(venta_items_json)
            except json.JSONDecodeError:
                messages.error(request, 'No se pudo interpretar el carrito de venta. Intenta nuevamente.')
                return redirect('admin_sala_ventas')

            if not isinstance(raw_items, list) or not raw_items:
                messages.error(request, 'Debes agregar al menos un producto al carrito.')
                return redirect('admin_sala_ventas')

            aggregated = {}
            for raw_item in raw_items:
                producto_raw = str((raw_item or {}).get('producto_id') or '').strip()
                cantidad_item_raw = (raw_item or {}).get('cantidad')

                if not producto_raw:
                    messages.error(request, 'Hay un item del carrito sin producto asociado.')
                    return redirect('admin_sala_ventas')

                try:
                    cantidad_item = int(cantidad_item_raw)
                except (TypeError, ValueError):
                    messages.error(request, 'Hay una cantidad invalida en el carrito.')
                    return redirect('admin_sala_ventas')

                if cantidad_item <= 0:
                    messages.error(request, 'Todas las cantidades del carrito deben ser mayores a cero.')
                    return redirect('admin_sala_ventas')

                aggregated[producto_raw] = aggregated.get(producto_raw, 0) + cantidad_item

            for producto_raw, cantidad_item in aggregated.items():
                producto = Producto.objects.filter(id=producto_raw).first()
                if not producto:
                    messages.error(request, 'Uno de los productos del carrito no existe o fue eliminado.')
                    return redirect('admin_sala_ventas')
                venta_items.append({
                    'producto': producto,
                    'cantidad': cantidad_item,
                })
        else:
            if not (producto_id and cantidad_raw):
                messages.error(request, 'Debes completar todos los campos obligatorios para registrar la venta.')
                return redirect('admin_sala_ventas')

            try:
                cantidad = int(cantidad_raw)
            except (TypeError, ValueError):
                messages.error(request, 'La cantidad debe ser un numero entero.')
                return redirect('admin_sala_ventas')

            if cantidad <= 0:
                messages.error(request, 'La cantidad debe ser mayor a cero.')
                return redirect('admin_sala_ventas')

            producto = Producto.objects.filter(id=producto_id).first()
            if not producto:
                messages.error(request, 'Los datos seleccionados no son validos. Recarga la pagina e intenta nuevamente.')
                return redirect('admin_sala_ventas')

            venta_items.append({
                'producto': producto,
                'cantidad': cantidad,
            })

        cliente = Cliente.objects.filter(id=cliente_id).first()
        bodega = Bodega.objects.filter(id=bodega_id).first()

        if not (cliente and bodega):
            messages.error(request, 'Los datos seleccionados no son validos. Recarga la pagina e intenta nuevamente.')
            return redirect('admin_sala_ventas')

        with transaction.atomic():
            producto_ids = [item['producto'].id for item in venta_items]
            stock_rows = list(
                Stock.objects.select_for_update().filter(producto_id__in=producto_ids, bodega=bodega)
            )
            stock_by_product = {row.producto_id: row for row in stock_rows}

            for item in venta_items:
                stock = stock_by_product.get(item['producto'].id)
                if not stock or stock.cantidad < item['cantidad']:
                    disponible = stock.cantidad if stock else 0
                    messages.error(
                        request,
                        f"Stock insuficiente para {item['producto'].nombre} en {bodega.nombre}. Disponible: {disponible}.",
                    )
                    return redirect('admin_sala_ventas')

            salida = Salida.objects.create(
                bodega_origen=bodega,
                tipo_destino='Cliente',
                destino_id=cliente.id,
                despachado_por=vendedor_para_venta,
                motivo_salida=motivo_salida,
                observaciones=observaciones,
            )
            for item in venta_items:
                DetalleSalida.objects.create(
                    salida=salida,
                    producto=item['producto'],
                    cantidad=item['cantidad'],
                    precio_unitario=int(item['producto'].precio_ref),
                )

            pedido_observaciones = (observaciones or '').strip()
            pedido_observaciones = _append_admin_observation(
                pedido_observaciones,
                _build_pedido_salida_token(salida.id),
            )

            pedido = Pedido.objects.create(
                ventas_por=vendedor_para_venta,
                cliente=cliente,
                estado='Pendiente',
                bodega_origen=bodega,
                observaciones=pedido_observaciones,
            )
            for item in venta_items:
                DetallePedido.objects.create(
                    pedido=pedido,
                    producto=item['producto'],
                    cantidad=item['cantidad'],
                    precio_unitario=int(item['producto'].precio_ref),
                )

            for item in venta_items:
                stock = stock_by_product[item['producto'].id]
                stock.cantidad -= item['cantidad']
                if stock.cantidad == 0:
                    stock.delete()
                else:
                    stock.save(update_fields=['cantidad'])
                _sync_producto_activo(item['producto'])

        messages.success(request, f'Venta registrada correctamente con {len(venta_items)} item(s). Pedido #{pedido.id} creado.')
        return redirect('admin_sala_ventas')

    filtro_bodega_id = (request.GET.get('filtro_bodega_id') or '').strip()
    filtro_fecha_desde = (request.GET.get('filtro_fecha_desde') or '').strip()
    filtro_fecha_hasta = (request.GET.get('filtro_fecha_hasta') or '').strip()

    salidas_qs = Salida.objects.select_related('bodega_origen', 'despachado_por').filter(tipo_destino='Cliente').order_by('-fecha')
    if filtro_bodega_id:
        salidas_qs = salidas_qs.filter(bodega_origen_id=filtro_bodega_id)
    parsed_desde = _parse_iso_date(filtro_fecha_desde)
    parsed_hasta = _parse_iso_date(filtro_fecha_hasta)
    if parsed_desde and parsed_hasta and parsed_desde > parsed_hasta:
        parsed_desde, parsed_hasta = parsed_hasta, parsed_desde

    if parsed_desde:
        inicio_utc, _ = _local_date_bounds_utc(parsed_desde, parsed_desde)
        salidas_qs = salidas_qs.filter(fecha__gte=inicio_utc)
    if parsed_hasta:
        _, fin_utc = _local_date_bounds_utc(parsed_hasta, parsed_hasta)
        salidas_qs = salidas_qs.filter(fecha__lte=fin_utc)

    salidas_recientes = list(salidas_qs[:50])
    salida_ids = [salida.id for salida in salidas_recientes]
    detalles = list(DetalleSalida.objects.filter(salida_id__in=salida_ids).select_related('producto'))
    detalles_por_salida = {}
    for detalle in detalles:
        detalles_por_salida.setdefault(detalle.salida_id, []).append(detalle)

    cliente_ids = [salida.destino_id for salida in salidas_recientes]
    clientes_por_id = Cliente.objects.in_bulk(cliente_ids)

    total_salidas = len(salidas_recientes)
    total_unidades = 0
    total_monto = 0
    salidas_recientes_context = []
    for salida in salidas_recientes:
        detalles_salida = detalles_por_salida.get(salida.id, [])
        detalles_context = []
        subtotal_salida = 0
        for detalle in detalles_salida:
            subtotal = detalle.cantidad * detalle.precio_unitario
            subtotal_salida += subtotal
            total_unidades += detalle.cantidad
            detalles_context.append({
                'detalle': detalle,
                'subtotal': subtotal,
            })

        total_monto += subtotal_salida
        cliente = clientes_por_id.get(salida.destino_id)
        salidas_recientes_context.append({
            'salida': salida,
            'cliente_nombre': cliente.nombre if cliente else f'Cliente ID {salida.destino_id}',
            'detalles': detalles_context,
            'subtotal_salida': subtotal_salida,
        })

    return render(request, 'Sala-Ventas-Admin.html', {
        'clientes': clientes,
        'vendedor_actual': vendedor_actual,
        'bypass_vendedor_activo': bypass_vendedor_activo,
        'vendedores_disponibles': vendedores_disponibles,
        'bodegas': bodegas,
        'stock_disponible': stock_disponible,
        'salidas_recientes': salidas_recientes_context,
        'filtro_bodega_id': filtro_bodega_id,
        'filtro_fecha_desde': filtro_fecha_desde,
        'filtro_fecha_hasta': filtro_fecha_hasta,
        'total_salidas': total_salidas,
        'total_unidades': total_unidades,
        'total_monto': total_monto,
    })


PEDIDO_STATE_TRANSITIONS = {
    'Borrador': ['Pendiente', 'Anulado'],
    'Pendiente': ['Confirmado', 'Anulado'],
    'Confirmado': ['Despachado', 'Anulado'],
    'Despachado': [],
    'Anulado': [],
}


@admin_required
def admin_pedidos(request):
    estados_disponibles = ['Borrador', 'Pendiente', 'Confirmado', 'Despachado', 'Anulado']

    if request.method == 'POST':
        action = (request.POST.get('action') or '').strip()
        if action == 'cambiar_estado':
            pedido_id = (request.POST.get('pedido_id') or '').strip()
            nuevo_estado = (request.POST.get('nuevo_estado') or '').strip()

            pedido = Pedido.objects.filter(id=pedido_id).first() if pedido_id.isdigit() else None
            if not pedido:
                messages.error(request, 'El pedido seleccionado no existe.')
                return redirect('admin_pedidos')

            if nuevo_estado not in estados_disponibles:
                messages.error(request, 'El estado seleccionado no es valido para pedidos.')
                return redirect('admin_pedidos')

            estado_actual = (pedido.estado or '').strip()
            allowed_next_states = PEDIDO_STATE_TRANSITIONS.get(estado_actual, [])

            if nuevo_estado == estado_actual:
                messages.info(request, f'El pedido #{pedido.id} ya se encuentra en estado {estado_actual}.')
                return redirect('admin_pedidos')

            if nuevo_estado not in allowed_next_states:
                messages.error(
                    request,
                    f'Transicion invalida: no puedes pasar de {estado_actual} a {nuevo_estado}.',
                )
                return redirect('admin_pedidos')

            if nuevo_estado == 'Anulado':
                confirm_text = (request.POST.get('confirm_text') or '').strip().upper()
                if confirm_text != 'ANULAR':
                    messages.error(request, 'Debes confirmar la anulacion del pedido para continuar.')
                    return redirect('admin_pedidos')

            pedido.estado = nuevo_estado
            pedido.save(update_fields=['estado'])
            messages.success(request, f'Pedido #{pedido.id} actualizado a estado {nuevo_estado}.')
            return redirect('admin_pedidos')
        if action == 'anular_despacho_admin':
            pedido_id = (request.POST.get('pedido_id') or '').strip()
            confirm_text = (request.POST.get('confirm_text') or '').strip().upper()
            motivo_admin = (request.POST.get('motivo_admin') or '').strip()

            pedido = Pedido.objects.filter(id=pedido_id).first() if pedido_id.isdigit() else None
            if not pedido:
                messages.error(request, 'El pedido seleccionado no existe.')
                return redirect('admin_pedidos')

            if pedido.estado != 'Despachado':
                messages.error(request, 'Solo se puede revertir administrativamente un pedido en estado Despachado.')
                return redirect('admin_pedidos')

            if confirm_text != 'REVERSAR':
                messages.error(request, 'Debes confirmar la reversa administrativa para continuar.')
                return redirect('admin_pedidos')

            if not motivo_admin:
                messages.error(request, 'Debes indicar un motivo para la reversa administrativa.')
                return redirect('admin_pedidos')

            detalles_pedido = list(DetallePedido.objects.select_related('producto').filter(pedido=pedido))
            if not detalles_pedido:
                messages.error(request, 'El pedido no tiene detalles para revertir stock.')
                return redirect('admin_pedidos')

            salida_id, linked_by_backfill = _ensure_pedido_salida_link(pedido, detalles_pedido)
            if not salida_id:
                messages.error(
                    request,
                    'El pedido no tiene salida vinculada y no fue posible encontrar una coincidencia unica para reversa automatica.',
                )
                return redirect('admin_pedidos')

            salida = Salida.objects.filter(id=salida_id).first()
            if not salida:
                messages.error(request, 'No se encontro la salida vinculada al pedido.')
                return redirect('admin_pedidos')

            if salida.tipo_destino != 'Cliente':
                messages.error(request, 'La salida vinculada ya fue revertida o no corresponde a una venta de cliente.')
                return redirect('admin_pedidos')

            with transaction.atomic():
                for detalle in detalles_pedido:
                    stock_obj = Stock.objects.select_for_update().filter(
                        producto=detalle.producto,
                        bodega=pedido.bodega_origen,
                    ).first()
                    if stock_obj:
                        stock_obj.cantidad += detalle.cantidad
                        stock_obj.save(update_fields=['cantidad'])
                    else:
                        Stock.objects.create(
                            producto=detalle.producto,
                            bodega=pedido.bodega_origen,
                            cantidad=detalle.cantidad,
                        )
                    _sync_producto_activo(detalle.producto)

                salida.tipo_destino = 'AjusteAdmin'
                salida.motivo_salida = f'REVERTIDA_ADMIN Pedido #{pedido.id}'
                salida.observaciones = _append_admin_observation(
                    salida.observaciones,
                    f'Reversa administrativa por {request.user.username}: {motivo_admin}',
                )
                salida.save(update_fields=['tipo_destino', 'motivo_salida', 'observaciones'])

                pedido.estado = 'Anulado'
                pedido.observaciones = _append_admin_observation(
                    pedido.observaciones,
                    f'[ADMIN_REVERSA {timezone.localtime().strftime("%Y-%m-%d %H:%M")}] {request.user.username}: {motivo_admin}',
                )
                pedido.save(update_fields=['estado', 'observaciones'])

            extra = ' (enlace historico recuperado automaticamente)' if linked_by_backfill else ''
            messages.success(request, f'Pedido #{pedido.id} revertido por accion administrativa. Stock restituido en bodega{extra}.')
            return redirect('admin_pedidos')

    filtro_estado = (request.GET.get('filtro_estado') or '').strip()
    filtro_bodega_id = (request.GET.get('filtro_bodega_id') or '').strip()
    filtro_q = (request.GET.get('filtro_q') or '').strip()

    pedidos_qs = Pedido.objects.select_related('ventas_por', 'cliente', 'bodega_origen').order_by('-fecha', '-id')

    if filtro_estado:
        pedidos_qs = pedidos_qs.filter(estado__iexact=filtro_estado)
    if filtro_bodega_id and filtro_bodega_id.isdigit():
        pedidos_qs = pedidos_qs.filter(bodega_origen_id=filtro_bodega_id)
    if filtro_q:
        search_filters = (
            models.Q(cliente__nombre__icontains=filtro_q)
            | models.Q(cliente__run__icontains=filtro_q)
            | models.Q(ventas_por__nombre__icontains=filtro_q)
        )
        if filtro_q.isdigit():
            search_filters = search_filters | models.Q(id=int(filtro_q))
        pedidos_qs = pedidos_qs.filter(search_filters)

    pedidos = list(pedidos_qs[:100])
    pedido_ids = [pedido.id for pedido in pedidos]

    detalles = list(DetallePedido.objects.filter(pedido_id__in=pedido_ids).select_related('producto'))
    detalles_por_pedido = {}
    for detalle in detalles:
        detalles_por_pedido.setdefault(detalle.pedido_id, []).append(detalle)

    pedidos_context = []
    total_pedidos = len(pedidos)
    total_unidades = 0
    total_monto = 0

    for pedido in pedidos:
        detalles_pedido = detalles_por_pedido.get(pedido.id, [])
        subtotal_pedido = 0
        detalles_context = []

        for detalle in detalles_pedido:
            subtotal = detalle.cantidad * detalle.precio_unitario
            subtotal_pedido += subtotal
            total_unidades += detalle.cantidad
            detalles_context.append({
                'detalle': detalle,
                'subtotal': subtotal,
            })

        total_monto += subtotal_pedido
        allowed_next_states = PEDIDO_STATE_TRANSITIONS.get(pedido.estado, [])
        pedidos_context.append({
            'pedido': pedido,
            'detalles': detalles_context,
            'subtotal_pedido': subtotal_pedido,
            'allowed_states': [pedido.estado] + allowed_next_states,
        })

    return render(request, 'Pedidos-Admin.html', {
        'pedidos': pedidos_context,
        'estados_disponibles': estados_disponibles,
        'bodegas': Bodega.objects.all().order_by('nombre'),
        'filtro_estado': filtro_estado,
        'filtro_bodega_id': filtro_bodega_id,
        'filtro_q': filtro_q,
        'total_pedidos': total_pedidos,
        'total_unidades': total_unidades,
        'total_monto': total_monto,
    })

@admin_required
def admin_clientes(request):
    clientes_qs = Cliente.objects.all().order_by('nombre', 'run')
    filtro_q = (request.GET.get('filtro_q') or '').strip()
    if filtro_q:
        clientes_qs = clientes_qs.filter(
            models.Q(run__icontains=filtro_q)
            | models.Q(nombre__icontains=filtro_q)
            | models.Q(contacto__icontains=filtro_q)
            | models.Q(telefono__icontains=filtro_q)
            | models.Q(email__icontains=filtro_q)
        )

    clientes = list(clientes_qs)
    open_registrar_cliente_modal = False

    if request.method == 'POST' and request.POST.get('form_type') == 'registrar_cliente':
        form = ClienteForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Cliente registrado correctamente.')
            return redirect('admin_clientes')
        messages.error(request, 'Error al registrar cliente. Verifica los datos ingresados.')
        open_registrar_cliente_modal = True
    else:
        form = ClienteForm()

    clientes_context = [
        {
            'id': cliente.id,
            'run': cliente.run,
            'nombre': cliente.nombre,
            'contacto': cliente.contacto,
            'telefono': cliente.telefono,
            'email': cliente.email,
            'form': ClienteForm(instance=cliente),
            'impact': _get_cliente_impact_counts(cliente.id),
        }
        for cliente in clientes
    ]

    return render(request, 'Clientes-Admin.html', {
        'form': form,
        'clientes': clientes_context,
        'filtro_q': filtro_q,
        'open_registrar_cliente_modal': open_registrar_cliente_modal,
    })


@admin_required
def editar_cliente(request, cliente_id):
    cliente = get_object_or_404(Cliente, id=cliente_id)
    if request.method == 'POST':
        form = ClienteForm(request.POST, instance=cliente)
        if form.is_valid():
            form.save()
            messages.success(request, 'Cliente modificado correctamente.')
            return redirect('admin_clientes')
        messages.error(request, 'Error al modificar cliente. Verifica los datos ingresados.')
    return redirect('admin_clientes')


@admin_required
def eliminar_cliente(request, cliente_id):
    cliente = get_object_or_404(Cliente, id=cliente_id)
    if request.method == 'POST':
        impact = _get_cliente_impact_counts(cliente.id)
        confirm_text = (request.POST.get('confirm_text') or '').strip().upper()
        if impact['total'] > 0 and confirm_text != 'ELIMINAR':
            messages.error(
                request,
                'Debes escribir ELIMINAR para confirmar la eliminacion del cliente con pedidos asociados.',
            )
            return redirect('admin_clientes')

        cliente.delete()
        messages.success(request, 'Cliente eliminado correctamente.')
        return redirect('admin_clientes')
    return redirect('admin_clientes')


@admin_required
def admin_crear_cliente_rapido(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'message': 'Metodo no permitido.'}, status=405)

    form = ClienteForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'ok': False, 'errors': form.errors}, status=400)

    cliente = form.save()
    return JsonResponse({
        'ok': True,
        'cliente': {
            'id': cliente.id,
            'label': f'{cliente.run} - {cliente.nombre}',
        },
    })

@admin_required
def admin_trabajadores(request):
    trabajadores_qs = Usuario.objects.select_related('rol').all()
    _ensure_permission_catalog()
    roles = Rol.objects.annotate(usuarios_count=models.Count('usuario')).order_by('nombre')
    roles = roles.prefetch_related('permisos')
    permisos_grouped = _permissions_grouped_for_modal()
    roles_with_permissions = _roles_with_permission_codes(roles)
    roles_modal_state = _pop_roles_modal_state(request)
    modal_roles_open = roles_modal_state['open_modal']
    modal_roles_message = roles_modal_state['message']
    modal_roles_tag = roles_modal_state['tag']

    filtro_q = (request.GET.get('filtro_q') or '').strip()
    filtro_rol_id = (request.GET.get('filtro_rol_id') or '').strip()
    filtro_estado = (request.GET.get('filtro_estado') or '').strip()

    if filtro_q:
        trabajadores_qs = trabajadores_qs.filter(
            models.Q(nombre__icontains=filtro_q)
            | models.Q(email__icontains=filtro_q)
            | models.Q(run__icontains=filtro_q)
        )
    if filtro_rol_id:
        trabajadores_qs = trabajadores_qs.filter(rol_id=filtro_rol_id)
    if filtro_estado == 'activos':
        trabajadores_qs = trabajadores_qs.filter(activo=True)
    elif filtro_estado == 'inactivos':
        trabajadores_qs = trabajadores_qs.filter(activo=False)

    trabajadores = list(trabajadores_qs)
    open_registrar_trabajador_modal = False

    if request.method == 'POST' and request.POST.get('form_type') == 'registrar_trabajador':
        form = TrabajadorForm(request.POST)
        if form.is_valid():
            raw_password = (form.cleaned_data.get('password') or '').strip()
            trabajador = form.save(commit=False)
            if trabajador.password:
                trabajador.password = make_password(trabajador.password)
            trabajador.save()

            ok_sync, sync_error = _sync_trabajador_auth_user(trabajador=trabajador, raw_password=raw_password)
            if not ok_sync:
                trabajador.delete()
                messages.error(request, sync_error)
                open_registrar_trabajador_modal = True
                return render(request, 'Trabajadores-Admin.html', {
                    'form': form,
                    'trabajadores': [
                        {
                            'id': item.id,
                            'nombre': item.nombre,
                            'email': item.email,
                            'run': item.run,
                            'activo': item.activo,
                            'rol': item.rol,
                            'form': TrabajadorForm(instance=item),
                            'impact': _get_trabajador_impact_counts(item.id),
                        }
                        for item in trabajadores
                    ],
                    'roles': roles,
                    'roles_with_permissions': roles_with_permissions,
                    'permisos_grouped': permisos_grouped,
                    'modal_roles_open': modal_roles_open,
                    'modal_roles_message': modal_roles_message,
                    'modal_roles_tag': modal_roles_tag,
                    'filtro_q': filtro_q,
                    'filtro_rol_id': filtro_rol_id,
                    'filtro_estado': filtro_estado,
                    'open_registrar_trabajador_modal': open_registrar_trabajador_modal,
                })

            messages.success(request, 'Trabajador registrado correctamente.')
            return redirect('admin_trabajadores')
        else:
            open_registrar_trabajador_modal = True
            errores_planos = []
            for campo, errores in form.errors.items():
                etiqueta = 'General' if campo == '__all__' else (form.fields.get(campo).label or campo)
                for error in errores:
                    errores_planos.append(f'{etiqueta}: {error}')
            detalle = ' | '.join(errores_planos)
            messages.error(request, f'Error al registrar el trabajador. {detalle}')
    else:
        form = TrabajadorForm()

    trabajadores_context = [
        {
            'id': trabajador.id,
            'nombre': trabajador.nombre,
            'email': trabajador.email,
            'run': trabajador.run,
            'activo': trabajador.activo,
            'rol': trabajador.rol,
            'form': TrabajadorForm(instance=trabajador),
            'impact': _get_trabajador_impact_counts(trabajador.id),
        }
        for trabajador in trabajadores
    ]

    return render(request, 'Trabajadores-Admin.html', {
        'form': form,
        'trabajadores': trabajadores_context,
        'roles': roles,
        'roles_with_permissions': roles_with_permissions,
        'permisos_grouped': permisos_grouped,
        'modal_roles_open': modal_roles_open,
        'modal_roles_message': modal_roles_message,
        'modal_roles_tag': modal_roles_tag,
        'filtro_q': filtro_q,
        'filtro_rol_id': filtro_rol_id,
        'filtro_estado': filtro_estado,
        'open_registrar_trabajador_modal': open_registrar_trabajador_modal,
    })

@admin_required
def editar_trabajador(request, trabajador_id):
    trabajador = get_object_or_404(Usuario, id=trabajador_id)
    if request.method == 'POST':
        password_actual = trabajador.password
        form = TrabajadorForm(request.POST, instance=trabajador)
        if form.is_valid():
            trabajador_editado = form.save(commit=False)
            nuevo_password = form.cleaned_data.get('password')
            if nuevo_password:
                trabajador_editado.password = make_password(nuevo_password)
            else:
                trabajador_editado.password = password_actual
            trabajador_editado.save()

            ok_sync, sync_error = _sync_trabajador_auth_user(
                trabajador=trabajador_editado,
                raw_password=(nuevo_password or '').strip(),
            )
            if not ok_sync:
                messages.error(request, sync_error)
                return redirect('admin_trabajadores')

            messages.success(request, 'Trabajador modificado correctamente.')
            return redirect('admin_trabajadores')
        else:
            errores_planos = []
            for campo, errores in form.errors.items():
                etiqueta = 'General' if campo == '__all__' else (form.fields.get(campo).label or campo)
                for error in errores:
                    errores_planos.append(f'{etiqueta}: {error}')
            detalle = ' | '.join(errores_planos)
            messages.error(request, f'Error al modificar el trabajador. {detalle}')
    return redirect('admin_trabajadores')

@admin_required
def eliminar_trabajador(request, trabajador_id):
    trabajador = get_object_or_404(Usuario, id=trabajador_id)
    if request.method == 'POST':
        impact = _get_trabajador_impact_counts(trabajador.id)
        confirm_text = (request.POST.get('confirm_text') or '').strip().upper()
        if impact['total'] > 0 and confirm_text != 'ELIMINAR':
            messages.error(
                request,
                'Debes escribir ELIMINAR para confirmar la eliminacion del trabajador con registros asociados.',
            )
            return redirect('admin_trabajadores')
        trabajador.delete()
        messages.success(request, 'Trabajador eliminado correctamente.')
        return redirect('admin_trabajadores')
    return redirect('admin_trabajadores')

@admin_required
def cambiar_estado_trabajador(request, trabajador_id):
    trabajador = get_object_or_404(Usuario, id=trabajador_id)
    if request.method == 'POST':
        accion = (request.POST.get('accion') or '').strip().lower()
        if accion == 'activar':
            if not trabajador.activo:
                trabajador.activo = True
                trabajador.save(update_fields=['activo'])
                if trabajador.auth_user_id:
                    trabajador.auth_user.is_active = True
                    trabajador.auth_user.save(update_fields=['is_active'])
                messages.success(request, 'Trabajador activado correctamente.')
            else:
                messages.info(request, 'El trabajador ya se encuentra activo.')
        elif accion == 'desactivar':
            if trabajador.activo:
                trabajador.activo = False
                trabajador.save(update_fields=['activo'])
                if trabajador.auth_user_id:
                    trabajador.auth_user.is_active = False
                    trabajador.auth_user.save(update_fields=['is_active'])
                messages.success(request, 'Trabajador desactivado correctamente.')
            else:
                messages.info(request, 'El trabajador ya se encuentra desactivado.')
        else:
            messages.error(request, 'Accion de estado no valida para trabajador.')
    return redirect('admin_trabajadores')

@admin_required
def admin_crear_rol(request):
    if request.method == 'POST':
        _ensure_permission_catalog()
        nombre = (request.POST.get('nombre') or '').strip()
        if nombre:
            rol = Rol.objects.create(nombre=nombre)
            default_codes = infer_default_permission_codes_for_role(nombre)
            if default_codes:
                permisos_default = list(Permiso.objects.filter(codigo__in=default_codes))
                rol.permisos.set(permisos_default)
            _set_roles_modal_state(request, message='Rol creado correctamente con permisos iniciales por defecto.', tag='success')
            return redirect('admin_trabajadores')
        else:
            _set_roles_modal_state(request, message='El nombre del rol no puede estar vacio.', tag='danger')
            return redirect('admin_trabajadores')
    return redirect('admin_trabajadores')


@admin_required
def admin_actualizar_permisos_rol(request, rol_id):
    if request.method != 'POST':
        return redirect('admin_trabajadores')

    _ensure_permission_catalog()
    rol = get_object_or_404(Rol, id=rol_id)
    selected_codes = set(request.POST.getlist('permission_codes'))
    valid_codes = set(Permiso.objects.values_list('codigo', flat=True))
    selected_codes = selected_codes & valid_codes

    permisos = list(Permiso.objects.filter(codigo__in=selected_codes))
    rol.permisos.set(permisos)

    _set_roles_modal_state(
        request,
        message=f'Permisos actualizados para el rol {rol.nombre}.',
        tag='success',
        open_modal=True,
    )
    return redirect('admin_trabajadores')

@admin_required
def admin_eliminar_rol(request, rol_id):
    rol = get_object_or_404(Rol, id=rol_id)
    usuarios_asociados = Usuario.objects.filter(rol=rol).count()
    confirm_text = (request.POST.get('confirm_text') or '').strip().upper()
    if request.method == 'POST':
        if usuarios_asociados > 0 and confirm_text != 'ELIMINAR':
            _set_roles_modal_state(
                request,
                message='Debes escribir ELIMINAR para confirmar la eliminacion del rol con usuarios asociados.',
                tag='danger',
            )
            return redirect('admin_trabajadores')
        rol.delete()
        _set_roles_modal_state(request, message='Rol eliminado correctamente.', tag='success')
        return redirect('admin_trabajadores')
    return redirect('admin_trabajadores')

@admin_required
def admin_crear_bodega(request):
    if request.method == 'POST':
        form = BodegaForm(request.POST)
        if form.is_valid():
            form.save()
            return _redirect_admin_bodegas_with_query({
                'modal_bodegas_open': 1,
                'modal_bodegas_tag': 'success',
                'modal_bodegas_message': 'Bodega creada exitosamente.',
            })
        else:
            return _redirect_admin_bodegas_with_query({
                'modal_bodegas_open': 1,
                'modal_bodegas_tag': 'danger',
                'modal_bodegas_message': 'Error al crear la bodega. Revisa los datos ingresados.',
            })
    else:
        return redirect('admin_bodegas')

@admin_required
def admin_bodegas_ajax(request):
    bodegas = Bodega.objects.all()
    categorias = Categoria.objects.all()
    unidades = UnidadMedida.objects.all()

    try:
        action = request.POST.get('action')
        if action == 'edit_producto':
            producto_id = request.POST.get('producto_id')
            try:
                producto = Producto.objects.get(id=producto_id)
                producto_form = ProductoForm(request.POST, instance=producto)
                if producto_form.is_valid():
                    producto_form.save()
                    stock_val = request.POST.get('stock')
                    bodega_id = request.POST.get('bodega_id')
                    if stock_val is not None and bodega_id is not None:
                            try:
                                stock_obj = Stock.objects.get(producto=producto, bodega_id=bodega_id)
                                stock_obj.cantidad = int(stock_val)
                                stock_obj.save()
                            except Stock.DoesNotExist:
                                pass
                # No else, solo actualiza
            except Producto.DoesNotExist:
                pass
        elif action == 'add_producto':
            sku = (request.POST.get('sku') or '').strip()
            submitted_nombre = (request.POST.get('nombre') or '').strip()
            conflict_action = (request.POST.get('sku_conflict_action') or '').strip()
            proveedor_id = (request.POST.get('proveedor_id') or '').strip()
            recepcionado_por_id = (request.POST.get('recepcionado_por_id') or '').strip()
            tipo_documento = (request.POST.get('tipo_documento') or '').strip()
            numero_documento = (request.POST.get('numero_documento') or '').strip()
            observaciones = (request.POST.get('observaciones') or '').strip()
            bodega_id = (request.POST.get('bodega_id') or '').strip()
            stock_val = (request.POST.get('stock') or '').strip()
            costo_val = (request.POST.get('costo_ref') or '').strip()

            proveedor = Proveedor.objects.filter(id=proveedor_id).first()
            recepcionado_por = Usuario.objects.filter(id=recepcionado_por_id, activo=True).first()
            bodega_destino = Bodega.objects.filter(id=bodega_id).first()

            try:
                cantidad_entrada = int(stock_val)
                costo_unitario_entrada = int(float(costo_val))
            except (TypeError, ValueError):
                cantidad_entrada = 0
                costo_unitario_entrada = -1

            if not (proveedor and recepcionado_por and bodega_destino and tipo_documento and numero_documento):
                return HttpResponse('Debes completar proveedor, recepcion, bodega y documento para ingresar producto.', status=400)
            if tipo_documento not in ENTRY_DOCUMENT_TYPES:
                return HttpResponse('El tipo de documento seleccionado no es valido.', status=400)
            if cantidad_entrada <= 0:
                return HttpResponse('El stock inicial debe ser mayor a cero para registrar la entrada.', status=400)
            if costo_unitario_entrada < 0:
                return HttpResponse('El costo de referencia no puede ser negativo.', status=400)

            producto = Producto.objects.filter(sku=sku).first() if sku else None

            # Solo pedir decision si el SKU existe pero el producto esta inactivo.
            # Si esta activo, priorizamos flujo operativo: agregar stock sin interrumpir.
            if (
                producto
                and not producto.activo
                and submitted_nombre
                and producto.nombre.strip().lower() != submitted_nombre.lower()
            ):
                if conflict_action not in ('use_existing', 'replace_product'):
                    return HttpResponse(
                        f'CONFLICT_SKU|{producto.id}|{producto.nombre}',
                        status=409,
                    )

                if conflict_action == 'replace_product':
                    usage = _get_producto_usage_counts(producto.id)
                    if usage['stock_count'] > 0:
                        return HttpResponse(
                            'No se puede reemplazar este SKU porque aun tiene stock asociado en bodegas.',
                            status=400,
                        )
                    if usage['movement_total'] > 0:
                        return HttpResponse(
                            'No se puede reemplazar este SKU porque tiene historial en entradas/salidas/pedidos.',
                            status=400,
                        )
                    producto.delete()
                    producto = None

            if not producto:
                producto_form = ProductoForm(request.POST)
                if producto_form.is_valid():
                    producto = producto_form.save()
                else:
                    return HttpResponse('Error al ingresar producto. Verifica los datos del formulario.', status=400)
            if producto:
                _register_entry_and_increment_stock(
                    proveedor=proveedor,
                    bodega_destino=bodega_destino,
                    recepcionado_por=recepcionado_por,
                    tipo_documento=tipo_documento,
                    numero_documento=numero_documento,
                    observaciones=observaciones,
                    producto=producto,
                    cantidad=cantidad_entrada,
                    costo_unitario=costo_unitario_entrada,
                )
        elif action == 'delete_producto':
            producto_id = request.POST.get('producto_id')
            bodega_id = request.POST.get('bodega_id')
            confirm_delete = (request.POST.get('confirm_delete') or request.POST.get('confirm_text') or '').strip().upper()

            if confirm_delete != 'ELIMINAR':
                return HttpResponse('Confirmacion invalida. Debes escribir ELIMINAR para continuar.', status=400)

            if not (producto_id and bodega_id):
                return HttpResponse('Datos incompletos para eliminar el producto en bodega.', status=400)

            stock_obj = Stock.objects.filter(producto_id=producto_id, bodega_id=bodega_id).first()
            if not stock_obj:
                return HttpResponse('No existe stock de ese producto en la bodega seleccionada.', status=400)

            producto = stock_obj.producto
            stock_obj.delete()
            _sync_producto_activo(producto)
        elif action == 'transfer_stock':
            ok, transfer_message = _transfer_stock(request.POST)
            if not ok:
                return HttpResponse(transfer_message, status=400)

        # Actualizar filas
        productos = Producto.objects.select_related('categoria', 'unidad_medida').all()
        stock_items = Stock.objects.select_related('bodega', 'producto', 'producto__categoria', 'producto__unidad_medida')
        filas = _build_stock_rows(productos, stock_items)
        productos_html = render_to_string('productos_tabla.html', {'filas': filas, 'categorias': categorias, 'unidades': unidades, 'edit_id': None})

        if action == 'add_producto':
            expects_json = request.headers.get('X-Expect-Json') == '1'
            if not expects_json:
                return HttpResponse(productos_html)

            entradas_html = render_to_string('entradas_tabla.html', {
                'entradas_recientes': _build_recent_entries(limit=20),
            })
            return JsonResponse({
                'productos_html': productos_html,
                'entradas_html': entradas_html,
            })

        return HttpResponse(productos_html)
    except Exception:
        return HttpResponse('Ocurrio un error al procesar la operacion. Actualiza la pagina e intenta nuevamente.', status=500)