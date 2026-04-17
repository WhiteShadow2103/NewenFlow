from functools import wraps
from urllib.parse import quote
import json

from django.contrib import messages
from django.db import models, transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from datetime import date as dt_date, datetime, time

from core.auth_utils import build_userhub_access_context, get_logged_operational_user, is_dev_bypass_enabled
from core.forms import ClienteForm
from core.models import Bodega, Categoria, Cliente, DetalleEntrada, DetallePedido, DetalleSalida, Entrada, Pedido, Producto, Proveedor, Salida, Stock, UnidadMedida, Usuario


USER_PEDIDO_STATE_TRANSITIONS = {
    'Pendiente': ['Confirmado', 'Anulado'],
    'Confirmado': ['Despachado', 'Anulado'],
    'Despachado': [],
    'Anulado': [],
}

ENTRY_DOCUMENT_TYPES = [
    'Factura',
    'Guia de despacho',
    'Boleta',
    'Orden de compra',
    'Nota de credito',
    'Otro',
]


def _get_logged_operational_user(request):
    return get_logged_operational_user(request)


def _build_access_context(request):
    return build_userhub_access_context(request, setting_name='USERHUB_DEV_BYPASS')


def _redirect_to_app_login(request):
    next_path = quote(request.get_full_path(), safe='/?:=&')
    return redirect(f"{reverse('app_login')}?next={next_path}")


def _userhub_session_required(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if request.user.is_authenticated or is_dev_bypass_enabled(request, setting_name='USERHUB_DEV_BYPASS'):
            return view_func(request, *args, **kwargs)
        messages.info(request, 'Debes iniciar sesion para acceder a UserHub.')
        return _redirect_to_app_login(request)

    return _wrapped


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

        stock = Stock.objects.select_for_update().filter(producto=producto, bodega=bodega_destino).first()
        if stock:
            stock.cantidad += cantidad
            stock.save(update_fields=['cantidad'])
        else:
            Stock.objects.create(producto=producto, bodega=bodega_destino, cantidad=cantidad)

        if not producto.activo:
            producto.activo = True
            producto.save(update_fields=['activo'])


def _render_userhub(request, template_name, context=None):
    data = _build_access_context(request)
    if context:
        data.update(context)
    return render(request, template_name, data)


def _parse_iso_date(raw_value):
    value = (raw_value or '').strip()
    if not value:
        return None
    try:
        return dt_date.fromisoformat(value)
    except ValueError:
        return None


def _dashboard_filters_from_request(request):
    today = timezone.localdate()
    default_from = today.replace(day=1)

    fecha_desde = _parse_iso_date(request.GET.get('fecha_desde')) or default_from
    fecha_hasta = _parse_iso_date(request.GET.get('fecha_hasta')) or today
    if fecha_desde > fecha_hasta:
        fecha_desde, fecha_hasta = fecha_hasta, fecha_desde

    bodega_id = (request.GET.get('bodega_id') or '').strip()
    return {
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'bodega_id': bodega_id,
    }


@_userhub_session_required
def home_view(request):
    return _render_userhub(request, 'Home.html')


@_userhub_session_required
def dashboard_view(request):
    access = _build_access_context(request)
    if not access['can_view_dashboard']:
        messages.error(request, 'Tu rol no tiene acceso al dashboard.')
        return redirect('user_home')

    usuario_operativo = _get_logged_operational_user(request)
    filtros = _dashboard_filters_from_request(request)
    bodegas = list(Bodega.objects.all().order_by('nombre'))

    inicio_dt = timezone.make_aware(datetime.combine(filtros['fecha_desde'], time.min))
    fin_dt = timezone.make_aware(datetime.combine(filtros['fecha_hasta'], time.max))

    can_view_global = bool(access.get('can_view_all_pedidos') or request.user.is_superuser or access.get('dev_bypass_mode'))

    salidas_qs = Salida.objects.select_related('bodega_origen', 'despachado_por').filter(
        tipo_destino='Cliente',
        fecha__gte=inicio_dt,
        fecha__lte=fin_dt,
    )
    pedidos_qs = Pedido.objects.select_related('cliente', 'bodega_origen', 'ventas_por').filter(
        fecha__gte=inicio_dt,
        fecha__lte=fin_dt,
    )
    entradas_qs = Entrada.objects.select_related('proveedor', 'bodega_destino', 'recepcionado_por').filter(
        fecha__gte=inicio_dt,
        fecha__lte=fin_dt,
    )

    bodega_filter_id = int(filtros['bodega_id']) if filtros['bodega_id'].isdigit() else None

    if bodega_filter_id:
        salidas_qs = salidas_qs.filter(bodega_origen_id=filtros['bodega_id'])
        pedidos_qs = pedidos_qs.filter(bodega_origen_id=filtros['bodega_id'])
        entradas_qs = entradas_qs.filter(bodega_destino_id=filtros['bodega_id'])

    if not can_view_global:
        if usuario_operativo:
            salidas_qs = salidas_qs.filter(despachado_por=usuario_operativo)
            pedidos_qs = pedidos_qs.filter(ventas_por=usuario_operativo)
            entradas_qs = entradas_qs.filter(recepcionado_por=usuario_operativo)
        else:
            salidas_qs = salidas_qs.none()
            pedidos_qs = pedidos_qs.none()
            entradas_qs = entradas_qs.none()

    salidas = list(salidas_qs)
    salida_ids = [salida.id for salida in salidas]
    detalles_salida = list(DetalleSalida.objects.filter(salida_id__in=salida_ids).select_related('producto'))

    ventas_por_dia_map = {}
    total_unidades_vendidas = 0
    total_monto_vendido = 0
    for detalle in detalles_salida:
        salida = next((row for row in salidas if row.id == detalle.salida_id), None)
        if not salida:
            continue
        dia = timezone.localtime(salida.fecha).date().isoformat()
        subtotal = int(detalle.cantidad * detalle.precio_unitario)
        total_unidades_vendidas += int(detalle.cantidad)
        total_monto_vendido += subtotal
        ventas_por_dia_map.setdefault(dia, 0)
        ventas_por_dia_map[dia] += subtotal

    pedidos = list(pedidos_qs)
    pedidos_por_estado = {
        'Pendiente': 0,
        'Confirmado': 0,
        'Despachado': 0,
        'Anulado': 0,
    }
    for pedido in pedidos:
        estado = (pedido.estado or '').strip()
        if estado in pedidos_por_estado:
            pedidos_por_estado[estado] += 1

    entradas = list(entradas_qs)
    entrada_ids = [entrada.id for entrada in entradas]
    detalles_entrada = list(DetalleEntrada.objects.filter(entrada_id__in=entrada_ids).select_related('producto'))
    total_unidades_ingresadas = sum(int(det.cantidad or 0) for det in detalles_entrada)

    transferencias_qs = Salida.objects.select_related('bodega_origen', 'despachado_por').filter(
        tipo_destino='Transferencia',
        fecha__gte=inicio_dt,
        fecha__lte=fin_dt,
    )
    if bodega_filter_id:
        transferencias_qs = transferencias_qs.filter(
            models.Q(bodega_origen_id=filtros['bodega_id'])
            | models.Q(destino_id=bodega_filter_id)
        )
    if not can_view_global:
        if usuario_operativo:
            transferencias_qs = transferencias_qs.filter(despachado_por=usuario_operativo)
        else:
            transferencias_qs = transferencias_qs.none()

    transferencias = list(transferencias_qs)
    transferencia_ids = [item.id for item in transferencias]
    detalles_transferencia = list(DetalleSalida.objects.filter(salida_id__in=transferencia_ids).select_related('producto'))
    total_unidades_transferidas = sum(int(det.cantidad or 0) for det in detalles_transferencia)

    stock_qs = Stock.objects.select_related('producto', 'bodega').filter(producto__activo=True)
    if bodega_filter_id:
        stock_qs = stock_qs.filter(bodega_id=filtros['bodega_id'])
    alertas_stock = []
    for item in stock_qs:
        estado = 'OK'
        if item.cantidad == 0:
            estado = 'Sin stock'
        elif item.cantidad <= 5:
            estado = 'Stock bajo'
        if estado != 'OK':
            alertas_stock.append({
                'producto': item.producto,
                'bodega': item.bodega,
                'cantidad': item.cantidad,
                'estado': estado,
            })

    alertas_stock.sort(key=lambda row: (row['cantidad'], row['producto'].nombre.lower()))
    alertas_stock = alertas_stock[:12]

    movimientos_recientes = []
    for entrada in entradas[:12]:
        movimientos_recientes.append({
            'fecha': entrada.fecha,
            'tipo': 'Ingreso',
            'referencia': f'{entrada.tipo_documento} {entrada.numero_documento}',
            'origen': entrada.proveedor.nombre,
            'destino': entrada.bodega_destino.nombre,
            'usuario': entrada.recepcionado_por.nombre,
        })
    bodegas_por_id = {bodega.id: bodega.nombre for bodega in bodegas}
    for salida in transferencias[:12]:
        movimientos_recientes.append({
            'fecha': salida.fecha,
            'tipo': 'Transferencia',
            'referencia': f'Salida #{salida.id}',
            'origen': salida.bodega_origen.nombre,
            'destino': bodegas_por_id.get(salida.destino_id, f'Bodega ID {salida.destino_id}'),
            'usuario': salida.despachado_por.nombre,
        })
    movimientos_recientes.sort(key=lambda item: item['fecha'], reverse=True)
    movimientos_recientes = movimientos_recientes[:12]

    chart_payload = {
        'ventas_por_dia': {
            'labels': sorted(ventas_por_dia_map.keys()),
            'values': [ventas_por_dia_map[key] for key in sorted(ventas_por_dia_map.keys())],
        },
        'pedidos_por_estado': {
            'labels': list(pedidos_por_estado.keys()),
            'values': [pedidos_por_estado[key] for key in pedidos_por_estado.keys()],
        },
        'movimientos_por_tipo': {
            'labels': ['Ingresos', 'Transferencias', 'Ventas'],
            'values': [total_unidades_ingresadas, total_unidades_transferidas, total_unidades_vendidas],
        },
    }

    return _render_userhub(request, 'Dashboard.html', {
        **access,
        'bodegas': bodegas,
        'dashboard_filters': {
            'fecha_desde': filtros['fecha_desde'].isoformat(),
            'fecha_hasta': filtros['fecha_hasta'].isoformat(),
            'bodega_id': filtros['bodega_id'],
        },
        'dashboard_kpis': {
            'ventas_registradas': len(salidas),
            'pedidos_pendientes': pedidos_por_estado['Pendiente'],
            'ingresos_registrados': len(entradas),
            'monto_vendido': total_monto_vendido,
            'alertas_stock': len(alertas_stock),
        },
        'chart_payload': chart_payload,
        'alertas_stock': alertas_stock,
        'movimientos_recientes': movimientos_recientes,
    })


@_userhub_session_required
def bodegas_view(request):
    access = _build_access_context(request)
    if not access['can_view_bodegas']:
        messages.error(request, 'Tu rol no tiene acceso al modulo de bodegas.')
        return redirect('user_home')

    usuario_operativo = _get_logged_operational_user(request)
    bypass_operativo = bool(access.get('dev_bypass_mode') and usuario_operativo is None)
    bodegueros_disponibles = Usuario.objects.select_related('rol').filter(
        activo=True,
    ).filter(
        models.Q(rol__nombre__icontains='bodeg')
        | models.Q(rol__nombre__icontains='inventario')
        | models.Q(rol__nombre__icontains='logistica')
    ).order_by('nombre')
    bodegas = list(Bodega.objects.all().order_by('nombre'))
    proveedores = list(Proveedor.objects.all().order_by('nombre'))
    categorias = list(Categoria.objects.all().order_by('nombre'))
    unidades_medida = list(UnidadMedida.objects.all().order_by('nombre'))

    if request.method == 'POST' and request.POST.get('action') == 'registrar_producto_nuevo':
        if not access.get('can_manage_bodega_ops'):
            messages.error(request, 'Tu rol no puede registrar productos nuevos en bodega.')
            return redirect('user_home')

        operador_entrada = usuario_operativo
        if not operador_entrada and bypass_operativo:
            bypass_bodeguero_id = (request.POST.get('bypass_bodeguero_id') or '').strip()
            operador_entrada = bodegueros_disponibles.filter(id=bypass_bodeguero_id).first() if bypass_bodeguero_id else None

        if not operador_entrada:
            messages.error(request, 'Tu usuario no esta vinculado a un trabajador operativo activo.')
            return redirect('user_bodegas')

        proveedor_id = (request.POST.get('proveedor_id') or '').strip()
        bodega_id = (request.POST.get('bodega_id') or '').strip()
        sku = (request.POST.get('sku') or '').strip()
        nombre = (request.POST.get('nombre') or '').strip()
        categoria_id = (request.POST.get('categoria_id') or '').strip()
        unidad_medida_id = (request.POST.get('unidad_medida_id') or '').strip()
        cantidad_raw = (request.POST.get('cantidad') or '').strip()
        costo_raw = (request.POST.get('costo_unitario') or '').strip()
        precio_ref_raw = (request.POST.get('precio_ref') or '').strip()
        tipo_documento = (request.POST.get('tipo_documento') or '').strip()
        numero_documento = (request.POST.get('numero_documento') or '').strip()
        observaciones = (request.POST.get('observaciones') or '').strip()

        if not (
            proveedor_id and bodega_id and sku and nombre and categoria_id and unidad_medida_id
            and cantidad_raw and costo_raw and precio_ref_raw and tipo_documento and numero_documento
        ):
            messages.error(request, 'Debes completar todos los campos obligatorios para registrar un producto nuevo.')
            return redirect('user_bodegas')

        if tipo_documento not in ENTRY_DOCUMENT_TYPES:
            messages.error(request, 'El tipo de documento seleccionado no es valido.')
            return redirect('user_bodegas')

        if Producto.objects.filter(sku__iexact=sku).exists():
            messages.error(request, f'Ya existe un producto con SKU {sku}. Usa el ingreso de stock para ese producto.')
            return redirect('user_bodegas')

        try:
            cantidad = int(cantidad_raw)
        except (TypeError, ValueError):
            messages.error(request, 'La cantidad ingresada debe ser un numero entero.')
            return redirect('user_bodegas')

        try:
            costo_unitario = int(float(costo_raw))
        except (TypeError, ValueError):
            messages.error(request, 'El costo unitario debe ser un numero valido.')
            return redirect('user_bodegas')

        try:
            precio_ref = int(float(precio_ref_raw))
        except (TypeError, ValueError):
            messages.error(request, 'El precio de referencia debe ser un numero valido.')
            return redirect('user_bodegas')

        if cantidad <= 0:
            messages.error(request, 'La cantidad ingresada debe ser mayor a cero.')
            return redirect('user_bodegas')
        if costo_unitario < 0 or precio_ref < 0:
            messages.error(request, 'Costo y precio de referencia no pueden ser negativos.')
            return redirect('user_bodegas')

        proveedor = Proveedor.objects.filter(id=proveedor_id).first()
        bodega_destino = Bodega.objects.filter(id=bodega_id).first()
        categoria = Categoria.objects.filter(id=categoria_id).first()
        unidad_medida = UnidadMedida.objects.filter(id=unidad_medida_id).first()
        if not (proveedor and bodega_destino and categoria and unidad_medida):
            messages.error(request, 'Los datos del nuevo producto no son validos.')
            return redirect('user_bodegas')

        producto = Producto.objects.create(
            sku=sku,
            nombre=nombre,
            categoria=categoria,
            unidad_medida=unidad_medida,
            costo_ref=costo_unitario,
            precio_ref=precio_ref,
            activo=True,
        )

        _register_entry_and_increment_stock(
            proveedor=proveedor,
            bodega_destino=bodega_destino,
            recepcionado_por=operador_entrada,
            tipo_documento=tipo_documento,
            numero_documento=numero_documento,
            observaciones=observaciones,
            producto=producto,
            cantidad=cantidad,
            costo_unitario=costo_unitario,
        )

        messages.success(request, f'Producto {producto.nombre} creado y {cantidad} unidades ingresadas en {bodega_destino.nombre}.')
        return redirect('user_bodegas')

    if request.method == 'POST' and request.POST.get('action') == 'ingresar_stock':
        if not access.get('can_manage_bodega_ops'):
            messages.error(request, 'Tu rol no puede registrar ingresos de bodega.')
            return redirect('user_home')

        operador_entrada = usuario_operativo
        if not operador_entrada and bypass_operativo:
            bypass_bodeguero_id = (request.POST.get('bypass_bodeguero_id') or '').strip()
            operador_entrada = bodegueros_disponibles.filter(id=bypass_bodeguero_id).first() if bypass_bodeguero_id else None

        if not operador_entrada:
            messages.error(request, 'Tu usuario no esta vinculado a un trabajador operativo activo.')
            return redirect('user_bodegas')

        proveedor_id = (request.POST.get('proveedor_id') or '').strip()
        bodega_id = (request.POST.get('bodega_id') or '').strip()
        producto_id = (request.POST.get('producto_id') or '').strip()
        cantidad_raw = (request.POST.get('cantidad') or '').strip()
        costo_raw = (request.POST.get('costo_unitario') or '').strip()
        tipo_documento = (request.POST.get('tipo_documento') or '').strip()
        numero_documento = (request.POST.get('numero_documento') or '').strip()
        observaciones = (request.POST.get('observaciones') or '').strip()

        if not (proveedor_id and bodega_id and producto_id and cantidad_raw and costo_raw and tipo_documento and numero_documento):
            messages.error(request, 'Debes completar todos los campos obligatorios del ingreso.')
            return redirect('user_bodegas')

        if tipo_documento not in ENTRY_DOCUMENT_TYPES:
            messages.error(request, 'El tipo de documento seleccionado no es valido.')
            return redirect('user_bodegas')

        try:
            cantidad = int(cantidad_raw)
        except (TypeError, ValueError):
            messages.error(request, 'La cantidad ingresada debe ser un numero entero.')
            return redirect('user_bodegas')

        try:
            costo_unitario = int(float(costo_raw))
        except (TypeError, ValueError):
            messages.error(request, 'El costo unitario debe ser un numero valido.')
            return redirect('user_bodegas')

        if cantidad <= 0:
            messages.error(request, 'La cantidad ingresada debe ser mayor a cero.')
            return redirect('user_bodegas')
        if costo_unitario < 0:
            messages.error(request, 'El costo unitario no puede ser negativo.')
            return redirect('user_bodegas')

        proveedor = Proveedor.objects.filter(id=proveedor_id).first()
        bodega_destino = Bodega.objects.filter(id=bodega_id).first()
        producto = Producto.objects.filter(id=producto_id).first()
        if not (proveedor and bodega_destino and producto):
            messages.error(request, 'Los datos del ingreso no son validos.')
            return redirect('user_bodegas')

        _register_entry_and_increment_stock(
            proveedor=proveedor,
            bodega_destino=bodega_destino,
            recepcionado_por=operador_entrada,
            tipo_documento=tipo_documento,
            numero_documento=numero_documento,
            observaciones=observaciones,
            producto=producto,
            cantidad=cantidad,
            costo_unitario=costo_unitario,
        )

        messages.success(request, f'Ingreso registrado: {cantidad} unidades de {producto.nombre} en {bodega_destino.nombre}.')
        return redirect('user_bodegas')

    if request.method == 'POST' and request.POST.get('action') == 'transferir_stock':
        if not access.get('can_manage_bodega_ops'):
            messages.error(request, 'Tu rol no puede transferir stock entre bodegas.')
            return redirect('user_home')

        operador_transferencia = usuario_operativo
        if not operador_transferencia and bypass_operativo:
            bypass_bodeguero_id = (request.POST.get('bypass_bodeguero_id') or '').strip()
            operador_transferencia = bodegueros_disponibles.filter(id=bypass_bodeguero_id).first() if bypass_bodeguero_id else None

        if not operador_transferencia:
            messages.error(request, 'Tu usuario no esta vinculado a un trabajador operativo activo.')
            return redirect('user_bodegas')

        producto_id = (request.POST.get('producto_id') or '').strip()
        origen_id = (request.POST.get('origen_id') or '').strip()
        destino_id = (request.POST.get('destino_id') or '').strip()
        cantidad_raw = (request.POST.get('cantidad') or '').strip()
        observaciones = (request.POST.get('observaciones') or '').strip()

        if not (producto_id and origen_id and destino_id and cantidad_raw):
            messages.error(request, 'Debes completar todos los campos obligatorios de la transferencia.')
            return redirect('user_bodegas')

        if origen_id == destino_id:
            messages.error(request, 'La bodega de origen y destino no pueden ser la misma.')
            return redirect('user_bodegas')

        try:
            cantidad = int(cantidad_raw)
        except (TypeError, ValueError):
            messages.error(request, 'La cantidad a transferir debe ser un numero entero.')
            return redirect('user_bodegas')

        if cantidad <= 0:
            messages.error(request, 'La cantidad a transferir debe ser mayor a cero.')
            return redirect('user_bodegas')

        producto = Producto.objects.filter(id=producto_id, activo=True).first()
        bodega_origen = Bodega.objects.filter(id=origen_id).first()
        bodega_destino = Bodega.objects.filter(id=destino_id).first()
        if not (producto and bodega_origen and bodega_destino):
            messages.error(request, 'Los datos de transferencia no son validos.')
            return redirect('user_bodegas')

        with transaction.atomic():
            stock_origen = Stock.objects.select_for_update().filter(producto=producto, bodega=bodega_origen).first()
            if not stock_origen or stock_origen.cantidad < cantidad:
                disponible = stock_origen.cantidad if stock_origen else 0
                messages.error(request, f'Stock insuficiente en origen. Disponible: {disponible}.')
                return redirect('user_bodegas')

            stock_destino = Stock.objects.select_for_update().filter(producto=producto, bodega=bodega_destino).first()

            token = f'[TRANSFER_TO:{bodega_destino.id}]'
            obs = token if not observaciones else f'{observaciones}\n{token}'
            salida = Salida.objects.create(
                bodega_origen=bodega_origen,
                tipo_destino='Transferencia',
                destino_id=bodega_destino.id,
                despachado_por=operador_transferencia,
                motivo_salida='Transferencia entre bodegas',
                observaciones=obs,
            )
            DetalleSalida.objects.create(
                salida=salida,
                producto=producto,
                cantidad=cantidad,
                precio_unitario=int(producto.precio_ref),
            )

            stock_origen.cantidad -= cantidad
            if stock_origen.cantidad == 0:
                stock_origen.delete()
            else:
                stock_origen.save(update_fields=['cantidad'])

            if stock_destino:
                stock_destino.cantidad += cantidad
                stock_destino.save(update_fields=['cantidad'])
            else:
                Stock.objects.create(producto=producto, bodega=bodega_destino, cantidad=cantidad)

        messages.success(request, f'Se transfirieron {cantidad} unidades de {producto.nombre} a {bodega_destino.nombre}.')
        return redirect('user_bodegas')

    filtro_bodega_id = (request.GET.get('filtro_bodega_id') or '').strip()
    filtro_q = (request.GET.get('filtro_q') or '').strip()
    filtro_stock = (request.GET.get('filtro_stock') or 'positive').strip().lower()
    if filtro_stock not in {'all', 'positive', 'low', 'zero'}:
        filtro_stock = 'positive'

    productos_qs = Producto.objects.filter(activo=True).select_related('categoria', 'unidad_medida').order_by('nombre')
    if filtro_q:
        productos_qs = productos_qs.filter(
            models.Q(sku__icontains=filtro_q)
            | models.Q(nombre__icontains=filtro_q)
            | models.Q(categoria__nombre__icontains=filtro_q)
        )
    productos = list(productos_qs)

    bodegas_visibles = bodegas
    if filtro_bodega_id:
        bodegas_visibles = [bodega for bodega in bodegas if str(bodega.id) == filtro_bodega_id]

    stock_items = Stock.objects.select_related('bodega', 'producto')
    if bodegas_visibles:
        stock_items = stock_items.filter(bodega__in=bodegas_visibles)
    if productos:
        stock_items = stock_items.filter(producto__in=productos)
    stock_map = {(item.producto_id, item.bodega_id): item.cantidad for item in stock_items}

    filas = []
    for producto in productos:
        for bodega in bodegas_visibles:
            cantidad = stock_map.get((producto.id, bodega.id), 0)
            if filtro_stock == 'positive' and cantidad <= 0:
                continue
            if filtro_stock == 'low' and cantidad > 5:
                continue
            if filtro_stock == 'zero' and cantidad != 0:
                continue

            filas.append({
                'producto': producto,
                'bodega': bodega,
                'stock': cantidad,
                'stock_bajo': 0 < cantidad <= 5,
                'sin_stock': cantidad == 0,
            })

    entradas = list(
        Entrada.objects.select_related('proveedor', 'bodega_destino', 'recepcionado_por').order_by('-fecha')[:20]
    )
    entrada_ids = [entrada.id for entrada in entradas]
    detalles_entrada = list(DetalleEntrada.objects.filter(entrada_id__in=entrada_ids).select_related('producto'))
    detalle_entrada_por_entrada = {}
    for detalle in detalles_entrada:
        detalle_entrada_por_entrada.setdefault(detalle.entrada_id, []).append(detalle)

    transferencias = list(
        Salida.objects.select_related('bodega_origen', 'despachado_por')
        .filter(tipo_destino='Transferencia')
        .order_by('-fecha')[:20]
    )
    transferencia_ids = [salida.id for salida in transferencias]
    detalles_transferencia = list(DetalleSalida.objects.filter(salida_id__in=transferencia_ids).select_related('producto'))
    detalle_transferencia_por_salida = {}
    for detalle in detalles_transferencia:
        detalle_transferencia_por_salida.setdefault(detalle.salida_id, []).append(detalle)

    bodegas_por_id = {bodega.id: bodega for bodega in bodegas}
    movimientos_recientes = []
    for entrada in entradas:
        for detalle in detalle_entrada_por_entrada.get(entrada.id, []):
            movimientos_recientes.append({
                'fecha': entrada.fecha,
                'tipo': 'Ingreso',
                'producto': detalle.producto.nombre,
                'cantidad': detalle.cantidad,
                'origen': entrada.proveedor.nombre,
                'destino': entrada.bodega_destino.nombre,
                'usuario': entrada.recepcionado_por.nombre,
            })

    for salida in transferencias:
        bodega_destino = bodegas_por_id.get(salida.destino_id)
        destino_nombre = bodega_destino.nombre if bodega_destino else f'Bodega ID {salida.destino_id}'
        for detalle in detalle_transferencia_por_salida.get(salida.id, []):
            movimientos_recientes.append({
                'fecha': salida.fecha,
                'tipo': 'Transferencia',
                'producto': detalle.producto.nombre,
                'cantidad': detalle.cantidad,
                'origen': salida.bodega_origen.nombre,
                'destino': destino_nombre,
                'usuario': salida.despachado_por.nombre,
            })

    movimientos_recientes.sort(key=lambda item: item['fecha'], reverse=True)
    movimientos_recientes = movimientos_recientes[:30]

    return _render_userhub(request, 'Bodegas.html', {
        **access,
        'filas': filas,
        'bodegas': bodegas,
        'proveedores': proveedores,
        'categorias': categorias,
        'unidades_medida': unidades_medida,
        'productos': productos,
        'entry_document_types': ENTRY_DOCUMENT_TYPES,
        'filtro_bodega_id': filtro_bodega_id,
        'filtro_q': filtro_q,
        'filtro_stock': filtro_stock,
        'total_filas': len(filas),
        'can_transfer_stock': bool(access.get('can_manage_bodega_ops')),
        'can_register_entry': bool(access.get('can_manage_bodega_ops')),
        'can_register_new_product': bool(access.get('can_register_new_product') or access.get('can_manage_bodega_ops')),
        'bypass_operativo': bypass_operativo,
        'bodegueros_disponibles': bodegueros_disponibles,
        'movimientos_recientes': movimientos_recientes,
    })


@_userhub_session_required
def sala_ventas_view(request):
    access = _build_access_context(request)
    if not access['can_view_sala_ventas']:
        messages.error(request, 'Tu rol no tiene acceso al modulo de sala de ventas.')
        return redirect('user_home')

    vendedor_actual = _get_logged_operational_user(request)
    bypass_operativo = bool(access.get('dev_bypass_mode') and vendedor_actual is None)
    vendedores_disponibles = Usuario.objects.select_related('rol').filter(activo=True, rol__nombre__icontains='vendedor').order_by('nombre')
    clientes = Cliente.objects.all().order_by('nombre')
    bodegas = Bodega.objects.all().order_by('nombre')
    stock_disponible = Stock.objects.filter(cantidad__gt=0).select_related('bodega', 'producto').order_by('bodega__nombre', 'producto__nombre')

    if request.method == 'POST' and request.POST.get('action') == 'registrar_venta':
        if not access.get('can_register_sales'):
            messages.error(request, 'Tu rol no puede registrar ventas en sala.')
            return redirect('user_home')

        vendedor_para_venta = vendedor_actual
        if not vendedor_para_venta and bypass_operativo:
            bypass_vendedor_id = (request.POST.get('bypass_vendedor_id') or '').strip()
            vendedor_para_venta = vendedores_disponibles.filter(id=bypass_vendedor_id).first() if bypass_vendedor_id else None

        if not vendedor_para_venta:
            messages.error(request, 'Tu usuario no esta vinculado a un trabajador operativo activo.')
            return redirect('user_sala_ventas')

        cliente_id = (request.POST.get('cliente_id') or '').strip()
        bodega_id = (request.POST.get('bodega_id') or '').strip()
        producto_id = (request.POST.get('producto_id') or '').strip()
        cantidad_raw = (request.POST.get('cantidad') or '').strip()
        venta_items_json = (request.POST.get('venta_items_json') or '').strip()
        motivo_salida = (request.POST.get('motivo_salida') or 'Venta en sala').strip()
        observaciones = (request.POST.get('observaciones') or '').strip()

        if not (cliente_id and bodega_id):
            messages.error(request, 'Debes completar todos los campos obligatorios.')
            return redirect('user_sala_ventas')

        venta_items = []
        if venta_items_json:
            try:
                raw_items = json.loads(venta_items_json)
            except json.JSONDecodeError:
                messages.error(request, 'No se pudo interpretar el carrito de venta. Intenta nuevamente.')
                return redirect('user_sala_ventas')

            if not isinstance(raw_items, list) or not raw_items:
                messages.error(request, 'Debes agregar al menos un producto al carrito.')
                return redirect('user_sala_ventas')

            aggregated = {}
            for raw_item in raw_items:
                producto_raw = str((raw_item or {}).get('producto_id') or '').strip()
                cantidad_item_raw = (raw_item or {}).get('cantidad')

                if not producto_raw:
                    messages.error(request, 'Hay un item del carrito sin producto asociado.')
                    return redirect('user_sala_ventas')

                try:
                    cantidad_item = int(cantidad_item_raw)
                except (TypeError, ValueError):
                    messages.error(request, 'Hay una cantidad invalida en el carrito.')
                    return redirect('user_sala_ventas')

                if cantidad_item <= 0:
                    messages.error(request, 'Todas las cantidades del carrito deben ser mayores a cero.')
                    return redirect('user_sala_ventas')

                aggregated[producto_raw] = aggregated.get(producto_raw, 0) + cantidad_item

            for producto_raw, cantidad_item in aggregated.items():
                producto = Producto.objects.filter(id=producto_raw).first()
                if not producto:
                    messages.error(request, 'Uno de los productos del carrito no existe o fue eliminado.')
                    return redirect('user_sala_ventas')
                venta_items.append({
                    'producto': producto,
                    'cantidad': cantidad_item,
                })
        else:
            if not (producto_id and cantidad_raw):
                messages.error(request, 'Debes completar todos los campos obligatorios.')
                return redirect('user_sala_ventas')

            try:
                cantidad = int(cantidad_raw)
            except (TypeError, ValueError):
                messages.error(request, 'La cantidad debe ser un numero entero.')
                return redirect('user_sala_ventas')

            if cantidad <= 0:
                messages.error(request, 'La cantidad debe ser mayor a cero.')
                return redirect('user_sala_ventas')

            producto = Producto.objects.filter(id=producto_id).first()
            if not producto:
                messages.error(request, 'Los datos seleccionados no son validos. Recarga la pagina e intenta nuevamente.')
                return redirect('user_sala_ventas')

            venta_items.append({
                'producto': producto,
                'cantidad': cantidad,
            })

        cliente = Cliente.objects.filter(id=cliente_id).first()
        bodega = Bodega.objects.filter(id=bodega_id).first()

        if not (cliente and bodega):
            messages.error(request, 'Los datos seleccionados no son validos. Recarga la pagina e intenta nuevamente.')
            return redirect('user_sala_ventas')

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
                        f"Stock insuficiente para {item['producto'].nombre}. Disponible: {disponible}.",
                    )
                    return redirect('user_sala_ventas')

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

            token = f'[SALIDA_ID:{salida.id}]'
            pedido_obs = token if not observaciones else f'{observaciones}\n{token}'
            pedido = Pedido.objects.create(
                ventas_por=vendedor_para_venta,
                cliente=cliente,
                estado='Pendiente',
                bodega_origen=bodega,
                observaciones=pedido_obs,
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

        messages.success(request, f'Venta registrada con {len(venta_items)} item(s). Pedido #{pedido.id} creado en estado Pendiente.')
        return redirect('user_sala_ventas')

    salidas_qs = Salida.objects.select_related('bodega_origen', 'despachado_por').filter(tipo_destino='Cliente').order_by('-fecha')[:20]
    salidas = list(salidas_qs)
    salida_ids = [item.id for item in salidas]
    detalles = list(DetalleSalida.objects.filter(salida_id__in=salida_ids).select_related('producto'))
    detalles_por_salida = {}
    for detalle in detalles:
        detalles_por_salida.setdefault(detalle.salida_id, []).append(detalle)

    clientes_por_id = Cliente.objects.in_bulk([salida.destino_id for salida in salidas])
    salidas_context = []
    for salida in salidas:
        detalles_salida = detalles_por_salida.get(salida.id, [])
        subtotal = sum(det.cantidad * det.precio_unitario for det in detalles_salida)
        salidas_context.append({
            'salida': salida,
            'cliente_nombre': clientes_por_id.get(salida.destino_id).nombre if clientes_por_id.get(salida.destino_id) else f'Cliente ID {salida.destino_id}',
            'detalles': detalles_salida,
            'subtotal': subtotal,
        })

    return _render_userhub(request, 'SalaVentas.html', {
        **access,
        'vendedor_actual': vendedor_actual,
        'bypass_operativo': bypass_operativo,
        'vendedores_disponibles': vendedores_disponibles,
        'clientes': clientes,
        'bodegas': bodegas,
        'stock_disponible': stock_disponible,
        'salidas_recientes': salidas_context,
    })


def crear_cliente_rapido_view(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'message': 'Metodo no permitido.'}, status=405)

    if not request.user.is_authenticated and not is_dev_bypass_enabled(request, setting_name='USERHUB_DEV_BYPASS'):
        return JsonResponse({'ok': False, 'message': 'Debes iniciar sesion.'}, status=401)

    access = _build_access_context(request)
    if not access.get('can_create_clients_from_sales'):
        return JsonResponse({'ok': False, 'message': 'No tienes permisos para crear clientes.'}, status=403)

    form = ClienteForm(request.POST)
    if not form.is_valid():
        errors = {
            field: [str(error) for error in error_list]
            for field, error_list in form.errors.items()
        }
        return JsonResponse({
            'ok': False,
            'message': 'No se pudo crear el cliente. Revisa los campos.',
            'errors': errors,
        }, status=400)

    cliente = form.save()
    return JsonResponse({
        'ok': True,
        'message': 'Cliente creado correctamente.',
        'cliente': {
            'id': cliente.id,
            'run': cliente.run,
            'nombre': cliente.nombre,
            'label': f'{cliente.run} - {cliente.nombre}',
        },
    }, status=201)


@_userhub_session_required
def pedidos_view(request):
    access = _build_access_context(request)
    if not access['can_view_pedidos']:
        messages.error(request, 'Tu rol no tiene acceso al modulo de pedidos.')
        return redirect('user_home')

    vendedor_actual = _get_logged_operational_user(request)
    can_use_mine_scope = bool(access.get('can_view_sala_ventas'))
    scope_raw = (request.GET.get('scope') or 'all').strip().lower()
    if access['can_view_all_pedidos']:
        if can_use_mine_scope and scope_raw == 'mine':
            scope = 'mine'
        else:
            scope = 'all'
    else:
        scope = 'mine'

    if request.method == 'POST' and request.POST.get('action') == 'cambiar_estado':
        if not access.get('can_manage_pedidos_states'):
            messages.error(request, 'Tu rol no puede gestionar estados de pedidos.')
            return redirect('user_home')

        pedido_id = (request.POST.get('pedido_id') or '').strip()
        nuevo_estado = (request.POST.get('nuevo_estado') or '').strip()

        pedido = Pedido.objects.filter(id=pedido_id).first() if pedido_id.isdigit() else None
        if not pedido:
            messages.error(request, 'El pedido seleccionado no existe.')
            return redirect('user_pedidos')

        can_manage_current_pedido = bool(access.get('can_manage_all_pedidos_states'))
        if not can_manage_current_pedido:
            can_manage_current_pedido = bool(vendedor_actual and pedido.ventas_por_id == vendedor_actual.id)

        if not can_manage_current_pedido:
            messages.error(request, 'No puedes gestionar este pedido.')
            return redirect('user_pedidos')

        estado_actual = (pedido.estado or '').strip()
        allowed_next_states = USER_PEDIDO_STATE_TRANSITIONS.get(estado_actual, [])
        if nuevo_estado == estado_actual:
            messages.info(request, f'El pedido #{pedido.id} ya esta en estado {estado_actual}.')
            return redirect('user_pedidos')
        if nuevo_estado not in allowed_next_states:
            messages.error(request, f'Transicion invalida: {estado_actual} -> {nuevo_estado}.')
            return redirect('user_pedidos')

        pedido.estado = nuevo_estado
        pedido.save(update_fields=['estado'])
        messages.success(request, f'Pedido #{pedido.id} actualizado a {nuevo_estado}.')
        return redirect('user_pedidos')

    filtro_estado = (request.GET.get('filtro_estado') or '').strip()
    filtro_q = (request.GET.get('filtro_q') or '').strip()

    pedidos_qs = Pedido.objects.select_related('ventas_por', 'cliente', 'bodega_origen').order_by('-fecha', '-id')
    if scope == 'mine' and vendedor_actual:
        pedidos_qs = pedidos_qs.filter(ventas_por=vendedor_actual)
    if scope == 'mine' and not vendedor_actual and not request.user.is_superuser:
        pedidos_qs = pedidos_qs.none()
    if filtro_estado:
        pedidos_qs = pedidos_qs.filter(estado__iexact=filtro_estado)
    if filtro_q:
        query = models.Q(cliente__nombre__icontains=filtro_q) | models.Q(cliente__run__icontains=filtro_q)
        if filtro_q.isdigit():
            query = query | models.Q(id=int(filtro_q))
        pedidos_qs = pedidos_qs.filter(query)

    pedidos = list(pedidos_qs[:80])
    pedido_ids = [pedido.id for pedido in pedidos]
    detalles = list(DetallePedido.objects.filter(pedido_id__in=pedido_ids).select_related('producto'))
    detalles_por_pedido = {}
    for detalle in detalles:
        detalles_por_pedido.setdefault(detalle.pedido_id, []).append(detalle)

    pedidos_context = []
    for pedido in pedidos:
        detalles_pedido = detalles_por_pedido.get(pedido.id, [])
        subtotal = sum(det.cantidad * det.precio_unitario for det in detalles_pedido)
        can_manage_current_pedido = bool(access.get('can_manage_all_pedidos_states'))
        if not can_manage_current_pedido:
            can_manage_current_pedido = bool(vendedor_actual and pedido.ventas_por_id == vendedor_actual.id)

        pedidos_context.append({
            'pedido': pedido,
            'detalles': detalles_pedido,
            'subtotal': subtotal,
            'allowed_states': [pedido.estado] + USER_PEDIDO_STATE_TRANSITIONS.get(pedido.estado, []),
            'can_manage_state': bool(access.get('can_manage_pedidos_states') and can_manage_current_pedido),
        })

    return _render_userhub(request, 'Pedidos.html', {
        **access,
        'pedidos': pedidos_context,
        'scope': scope,
        'can_use_mine_scope': can_use_mine_scope,
        'filtro_estado': filtro_estado,
        'filtro_q': filtro_q,
        'estados_disponibles': ['Pendiente', 'Confirmado', 'Despachado', 'Anulado'],
    })