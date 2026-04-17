from django.test import TestCase
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta

from core.models import Bodega, Categoria, Cliente, DetalleEntrada, DetallePedido, DetalleSalida, Entrada, Pedido, Permiso, Producto, Proveedor, Rol, Salida, Stock, UnidadMedida, Usuario


class AdminBodegasAjaxTests(TestCase):
	def setUp(self):
		auth_user_model = get_user_model()
		self.auth_user = auth_user_model.objects.create_superuser(
			username='admin_bodegas',
			email='admin_bodegas@example.com',
			password='AdminPass123!',
		)
		self.client.force_login(self.auth_user)

		self.url = '/admintool/bodegas/ajax/'
		self.categoria = Categoria.objects.create(nombre='Herramientas')
		self.unidad = UnidadMedida.objects.create(nombre='Unidad', abreviatura='Und')
		self.bodega_a = Bodega.objects.create(nombre='Bodega A', ubicacion='Norte', tipo_bodega='Principal')
		self.bodega_b = Bodega.objects.create(nombre='Bodega B', ubicacion='Sur', tipo_bodega='Secundaria')
		self.rol_operario = Rol.objects.create(nombre='Operario Bodega')
		self.recepcionista = Usuario.objects.create(
			nombre='Recepcionista Bodega',
			email='recepcionista.bodega@example.com',
			run='12.111.222-3',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol_operario,
		)
		self.proveedor = Proveedor.objects.create(
			run='77.777.777-7',
			nombre='Proveedor Bodegas',
			contacto='Contacto Bodega',
			telefono='123456789',
			email='proveedor.bodegas@example.com',
		)

	def _add_payload(self, sku='SKU-001', nombre='Martillo', bodega_id=None, stock='5'):
		return {
			'action': 'add_producto',
			'proveedor_id': str(self.proveedor.id),
			'recepcionado_por_id': str(self.recepcionista.id),
			'tipo_documento': 'Factura',
			'numero_documento': 'F-001',
			'observaciones': 'Ingreso por compra',
			'sku': sku,
			'nombre': nombre,
			'categoria': str(self.categoria.id),
			'unidad_medida': str(self.unidad.id),
			'costo_ref': '1000.00',
			'precio_ref': '1500.00',
			'activo': 'True',
			'bodega_id': str(bodega_id or self.bodega_a.id),
			'stock': str(stock),
		}

	def test_delete_last_stock_marks_product_inactive(self):
		producto = Producto.objects.create(
			sku='SKU-DEL-001',
			nombre='Alicate',
			categoria=self.categoria,
			unidad_medida=self.unidad,
			costo_ref='500.00',
			precio_ref='900.00',
			activo=True,
		)
		Stock.objects.create(producto=producto, bodega=self.bodega_a, cantidad=3)

		response = self.client.post(self.url, {
			'action': 'delete_producto',
			'producto_id': str(producto.id),
			'bodega_id': str(self.bodega_a.id),
			'confirm_delete': 'ELIMINAR',
		})

		self.assertEqual(response.status_code, 200)
		producto.refresh_from_db()
		self.assertFalse(producto.activo)
		self.assertFalse(Stock.objects.filter(producto=producto).exists())

	def test_add_existing_active_sku_different_name_adds_stock_without_conflict(self):
		producto = Producto.objects.create(
			sku='SKU-ACT-001',
			nombre='Nombre Original',
			categoria=self.categoria,
			unidad_medida=self.unidad,
			costo_ref='700.00',
			precio_ref='1100.00',
			activo=True,
		)
		Stock.objects.create(producto=producto, bodega=self.bodega_a, cantidad=2)

		response = self.client.post(
			self.url,
			self._add_payload(sku='SKU-ACT-001', nombre='Nombre Distinto', bodega_id=self.bodega_a.id, stock='4'),
		)

		self.assertEqual(response.status_code, 200)
		producto.refresh_from_db()
		stock = Stock.objects.get(producto=producto, bodega=self.bodega_a)
		self.assertEqual(stock.cantidad, 6)
		self.assertEqual(Producto.objects.filter(sku='SKU-ACT-001').count(), 1)
		self.assertEqual(producto.nombre, 'Nombre Original')

	def test_add_existing_inactive_sku_different_name_requires_conflict_resolution(self):
		producto = Producto.objects.create(
			sku='SKU-INACT-001',
			nombre='Inactivo Original',
			categoria=self.categoria,
			unidad_medida=self.unidad,
			costo_ref='300.00',
			precio_ref='500.00',
			activo=False,
		)

		conflict_response = self.client.post(
			self.url,
			self._add_payload(sku='SKU-INACT-001', nombre='Nombre Nuevo', bodega_id=self.bodega_b.id, stock='3'),
		)

		self.assertEqual(conflict_response.status_code, 409)
		self.assertIn('CONFLICT_SKU', conflict_response.content.decode())

		resolve_payload = self._add_payload(
			sku='SKU-INACT-001',
			nombre='Nombre Nuevo',
			bodega_id=self.bodega_b.id,
			stock='3',
		)
		resolve_payload['sku_conflict_action'] = 'use_existing'
		resolved_response = self.client.post(self.url, resolve_payload)

		self.assertEqual(resolved_response.status_code, 200)
		producto.refresh_from_db()
		self.assertTrue(producto.activo)
		self.assertEqual(producto.nombre, 'Inactivo Original')
		stock = Stock.objects.get(producto=producto, bodega=self.bodega_b)
		self.assertEqual(stock.cantidad, 3)

	def test_replace_inactive_sku_without_usage_creates_new_product(self):
		old_producto = Producto.objects.create(
			sku='SKU-REP-001',
			nombre='Viejo Producto',
			categoria=self.categoria,
			unidad_medida=self.unidad,
			costo_ref='100.00',
			precio_ref='200.00',
			activo=False,
		)

		payload = self._add_payload(
			sku='SKU-REP-001',
			nombre='Nuevo Producto',
			bodega_id=self.bodega_a.id,
			stock='8',
		)
		payload['sku_conflict_action'] = 'replace_product'
		response = self.client.post(self.url, payload)

		self.assertEqual(response.status_code, 200)
		self.assertFalse(Producto.objects.filter(id=old_producto.id).exists())
		new_producto = Producto.objects.get(sku='SKU-REP-001')
		self.assertEqual(new_producto.nombre, 'Nuevo Producto')
		self.assertTrue(new_producto.activo)
		stock = Stock.objects.get(producto=new_producto, bodega=self.bodega_a)
		self.assertEqual(stock.cantidad, 8)

	def test_editar_bodega_reabre_modal_gestion(self):
		response = self.client.post(
			f'/admintool/bodegas/editar/{self.bodega_a.id}/',
			{
				'nombre': 'Bodega A Editada',
				'ubicacion': 'Norte Actualizado',
				'tipo_bodega': 'Principal',
			},
		)

		self.assertEqual(response.status_code, 302)
		self.assertIn('modal_bodegas_open=1', response.url)
		self.assertIn('modal_bodegas_tag=success', response.url)
		self.bodega_a.refresh_from_db()
		self.assertEqual(self.bodega_a.nombre, 'Bodega A Editada')

	def test_ingresar_producto_crea_entrada_y_actualiza_stock(self):
		producto = Producto.objects.create(
			sku='SKU-ENT-001',
			nombre='Producto Entrada',
			categoria=self.categoria,
			unidad_medida=self.unidad,
			costo_ref='1000.00',
			precio_ref='1500.00',
			activo=True,
		)
		Stock.objects.create(producto=producto, bodega=self.bodega_a, cantidad=4)

		payload = self._add_payload(sku='SKU-ENT-001', nombre='Producto Entrada', bodega_id=self.bodega_a.id, stock='3')
		payload['numero_documento'] = 'F-123'
		payload['costo_ref'] = '1200.00'
		response = self.client.post(self.url, payload)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(Entrada.objects.count(), 1)
		entrada = Entrada.objects.first()
		self.assertEqual(entrada.proveedor_id, self.proveedor.id)
		detalle = DetalleEntrada.objects.get(entrada=entrada)
		self.assertEqual(detalle.producto_id, producto.id)
		self.assertEqual(detalle.cantidad, 3)
		stock = Stock.objects.get(producto=producto, bodega=self.bodega_a)
		self.assertEqual(stock.cantidad, 7)


class AdminTrabajadoresTests(TestCase):
	def setUp(self):
		auth_user_model = get_user_model()
		self.auth_user = auth_user_model.objects.create_superuser(
			username='admin_trabajadores',
			email='admin_trabajadores@example.com',
			password='AdminPass123!',
		)
		self.client.force_login(self.auth_user)

		self.url_trabajadores = '/admintool/trabajadores/'
		self.rol = Rol.objects.create(nombre='Operario')

	def test_registrar_trabajador_hashes_password(self):
		response = self.client.post(self.url_trabajadores, {
			'form_type': 'registrar_trabajador',
			'nombre': 'Juan Perez',
			'email': 'juan@example.com',
			'run': '11.111.111-1',
			'password': 'secreto123',
			'activo': 'on',
			'rol': str(self.rol.id),
		})

		self.assertEqual(response.status_code, 302)
		trabajador = Usuario.objects.get(email='juan@example.com')
		self.assertNotEqual(trabajador.password, 'secreto123')
		self.assertTrue(check_password('secreto123', trabajador.password))
		self.assertIsNotNone(trabajador.auth_user)
		self.assertTrue(self.client.login(username='juan@example.com', password='secreto123'))

	def test_registrar_trabajador_rechaza_password_corta(self):
		response = self.client.post(self.url_trabajadores, {
			'form_type': 'registrar_trabajador',
			'nombre': 'Clave Corta',
			'email': 'clave.corta@example.com',
			'run': '10.000.000-0',
			'password': '12345',
			'activo': 'on',
			'rol': str(self.rol.id),
		})

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.context['open_registrar_trabajador_modal'])
		self.assertIn('password', response.context['form'].errors)
		self.assertFalse(Usuario.objects.filter(email='clave.corta@example.com').exists())

	def test_registrar_trabajador_formatea_run_chileno(self):
		response = self.client.post(self.url_trabajadores, {
			'form_type': 'registrar_trabajador',
			'nombre': 'Run Formateado',
			'email': 'run.formateado@example.com',
			'run': '12345678-5',
			'password': 'secreto123',
			'activo': 'on',
			'rol': str(self.rol.id),
		})

		self.assertEqual(response.status_code, 302)
		trabajador = Usuario.objects.get(email='run.formateado@example.com')
		self.assertEqual(trabajador.run, '12.345.678-5')

	def test_registrar_trabajador_rechaza_run_invalido(self):
		response = self.client.post(self.url_trabajadores, {
			'form_type': 'registrar_trabajador',
			'nombre': 'Run Invalido',
			'email': 'run.invalido@example.com',
			'run': '12345678-9',
			'password': 'secreto123',
			'activo': 'on',
			'rol': str(self.rol.id),
		})

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.context['open_registrar_trabajador_modal'])
		self.assertIn('run', response.context['form'].errors)
		self.assertFalse(Usuario.objects.filter(email='run.invalido@example.com').exists())

	def test_registrar_trabajador_acepta_run_con_k_en_8_digitos(self):
		response = self.client.post(self.url_trabajadores, {
			'form_type': 'registrar_trabajador',
			'nombre': 'Run K 8 Digitos',
			'email': 'run.k8@example.com',
			'run': '10000013-k',
			'password': 'secreto123',
			'activo': 'on',
			'rol': str(self.rol.id),
		})

		self.assertEqual(response.status_code, 302)
		trabajador = Usuario.objects.get(email='run.k8@example.com')
		self.assertEqual(trabajador.run, '10.000.013-K')

	def test_registrar_trabajador_rechaza_run_9_digitos(self):
		response = self.client.post(self.url_trabajadores, {
			'form_type': 'registrar_trabajador',
			'nombre': 'Run 9 Digitos',
			'email': 'run.9digitos@example.com',
			'run': '100000004-k',
			'password': 'secreto123',
			'activo': 'on',
			'rol': str(self.rol.id),
		})

		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.context['open_registrar_trabajador_modal'])
		self.assertIn('run', response.context['form'].errors)
		self.assertFalse(Usuario.objects.filter(email='run.9digitos@example.com').exists())

	def test_registrar_trabajador_acepta_run_7_digitos_con_k(self):
		response = self.client.post(self.url_trabajadores, {
			'form_type': 'registrar_trabajador',
			'nombre': 'Run 7 Digitos',
			'email': 'run.7digitos@example.com',
			'run': '9877632-k',
			'password': 'secreto123',
			'activo': 'on',
			'rol': str(self.rol.id),
		})

		self.assertEqual(response.status_code, 302)
		trabajador = Usuario.objects.get(email='run.7digitos@example.com')
		self.assertEqual(trabajador.run, '9.877.632-K')

	def test_editar_trabajador_without_password_keeps_existing_hash(self):
		trabajador = Usuario.objects.create(
			nombre='Ana',
			email='ana@example.com',
			run='22.222.222-2',
			password='pbkdf2_sha256$260000$abc$hashprevio',
			activo=True,
			rol=self.rol,
		)
		password_anterior = trabajador.password

		response = self.client.post(f'/admintool/trabajadores/editar/{trabajador.id}/', {
			'nombre': 'Ana Editada',
			'email': 'ana@example.com',
			'run': '22.222.222-2',
			'password': '',
			'activo': 'on',
			'rol': str(self.rol.id),
		})

		self.assertEqual(response.status_code, 302)
		trabajador.refresh_from_db()
		self.assertEqual(trabajador.nombre, 'Ana Editada')
		self.assertEqual(trabajador.password, password_anterior)
		session = self.client.session
		self.assertNotIn('trabajadores_modal_state', session)

	def test_editar_trabajador_with_new_password_hashes_it(self):
		trabajador = Usuario.objects.create(
			nombre='Luis',
			email='luis@example.com',
			run='33.333.333-3',
			password='pbkdf2_sha256$260000$abc$hashanterior',
			activo=True,
			rol=self.rol,
		)

		response = self.client.post(f'/admintool/trabajadores/editar/{trabajador.id}/', {
			'nombre': 'Luis',
			'email': 'luis@example.com',
			'run': '33.333.333-3',
			'password': 'nuevaClave123',
			'activo': 'on',
			'rol': str(self.rol.id),
		})

		self.assertEqual(response.status_code, 302)
		trabajador.refresh_from_db()
		self.assertNotEqual(trabajador.password, 'nuevaClave123')
		self.assertTrue(check_password('nuevaClave123', trabajador.password))
		self.assertIsNotNone(trabajador.auth_user)
		self.assertTrue(self.client.login(username='luis@example.com', password='nuevaClave123'))

	def test_cambiar_estado_trabajador_sincroniza_auth_user_activo(self):
		trabajador = Usuario.objects.create(
			nombre='Estado Sync',
			email='estado.sync@example.com',
			run='12.345.678-5',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol,
		)

		response_edit = self.client.post(f'/admintool/trabajadores/editar/{trabajador.id}/', {
			'nombre': 'Estado Sync',
			'email': 'estado.sync@example.com',
			'run': '12.345.678-5',
			'password': 'ClaveSync123',
			'activo': 'on',
			'rol': str(self.rol.id),
		})
		self.assertEqual(response_edit.status_code, 302)
		trabajador.refresh_from_db()
		self.assertIsNotNone(trabajador.auth_user)
		self.assertTrue(trabajador.auth_user.is_active)

		response_off = self.client.post(
			f'/admintool/trabajadores/estado/{trabajador.id}/',
			{'accion': 'desactivar'}
		)
		self.assertEqual(response_off.status_code, 302)
		trabajador.refresh_from_db()
		trabajador.auth_user.refresh_from_db()
		self.assertFalse(trabajador.activo)
		self.assertFalse(trabajador.auth_user.is_active)

		response_on = self.client.post(
			f'/admintool/trabajadores/estado/{trabajador.id}/',
			{'accion': 'activar'}
		)
		self.assertEqual(response_on.status_code, 302)
		trabajador.refresh_from_db()
		trabajador.auth_user.refresh_from_db()
		self.assertTrue(trabajador.activo)
		self.assertTrue(trabajador.auth_user.is_active)

	def test_eliminar_trabajador_with_impact_requires_confirm(self):
		trabajador = Usuario.objects.create(
			nombre='Carlos',
			email='carlos@example.com',
			run='44.444.444-4',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol,
		)
		proveedor = Proveedor.objects.create(
			run='55.555.555-5',
			nombre='Proveedor Uno',
			contacto='Contacto',
			telefono='123456789',
			email='proveedor@example.com',
		)
		bodega = Bodega.objects.create(nombre='Bodega Central', ubicacion='Centro', tipo_bodega='Principal')
		Entrada.objects.create(
			proveedor=proveedor,
			bodega_destino=bodega,
			recepcionado_por=trabajador,
			tipo_documento='Factura',
			numero_documento='F-100',
		)

		response_without_confirm = self.client.post(
			f'/admintool/trabajadores/eliminar/{trabajador.id}/',
			{}
		)
		self.assertEqual(response_without_confirm.status_code, 302)
		self.assertTrue(Usuario.objects.filter(id=trabajador.id).exists())

		response_with_confirm = self.client.post(
			f'/admintool/trabajadores/eliminar/{trabajador.id}/',
			{'confirm_text': 'ELIMINAR'}
		)
		self.assertEqual(response_with_confirm.status_code, 302)
		self.assertFalse(Usuario.objects.filter(id=trabajador.id).exists())

	def test_cambiar_estado_trabajador_desactivar(self):
		trabajador = Usuario.objects.create(
			nombre='Estado Activo',
			email='estado.activo@example.com',
			run='66.666.666-6',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol,
		)

		response = self.client.post(
			f'/admintool/trabajadores/estado/{trabajador.id}/',
			{'accion': 'desactivar'}
		)

		self.assertEqual(response.status_code, 302)
		trabajador.refresh_from_db()
		self.assertFalse(trabajador.activo)

	def test_cambiar_estado_trabajador_activar(self):
		trabajador = Usuario.objects.create(
			nombre='Estado Inactivo',
			email='estado.inactivo@example.com',
			run='77.777.777-7',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=False,
			rol=self.rol,
		)

		response = self.client.post(
			f'/admintool/trabajadores/estado/{trabajador.id}/',
			{'accion': 'activar'}
		)

		self.assertEqual(response.status_code, 302)
		trabajador.refresh_from_db()
		self.assertTrue(trabajador.activo)

	def test_eliminar_rol_con_usuarios_requiere_texto_confirmacion(self):
		rol = Rol.objects.create(nombre='Rol con usuarios')
		Usuario.objects.create(
			nombre='Usuario rol',
			email='usuario.rol@example.com',
			run='88.888.888-8',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=rol,
		)

		response = self.client.post(
			f'/admintool/roles/eliminar/{rol.id}/',
			{}
		)

		self.assertEqual(response.status_code, 302)
		self.assertTrue(Rol.objects.filter(id=rol.id).exists())
		self.assertEqual(response.url, '/admintool/trabajadores/')

	def test_eliminar_rol_con_usuarios_con_texto_valido(self):
		rol = Rol.objects.create(nombre='Rol eliminable')
		Usuario.objects.create(
			nombre='Usuario asociado',
			email='usuario.asociado@example.com',
			run='99.999.999-9',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=rol,
		)

		response = self.client.post(
			f'/admintool/roles/eliminar/{rol.id}/',
			{'confirm_text': 'ELIMINAR'}
		)

		self.assertEqual(response.status_code, 302)
		self.assertFalse(Rol.objects.filter(id=rol.id).exists())

	def test_crear_rol_asigna_permisos_por_defecto(self):
		response = self.client.post('/admintool/roles/crear/', {
			'nombre': 'Bodeguero',
		})

		self.assertEqual(response.status_code, 302)
		rol = Rol.objects.get(nombre='Bodeguero')
		codes = set(rol.permisos.values_list('codigo', flat=True))
		self.assertTrue(codes)
		self.assertIn('view_all_pedidos', codes)
		self.assertIn('view_bodegas', codes)

	def test_actualizar_permisos_rol_reemplaza_permisos_seleccionados(self):
		rol = Rol.objects.create(nombre='Rol Permisos Test')
		permiso_a = Permiso.objects.create(
			codigo='custom.a',
			nombre='Permiso A',
			descripcion='Permiso de prueba A',
			modulo='Custom',
		)
		permiso_b = Permiso.objects.create(
			codigo='custom.b',
			nombre='Permiso B',
			descripcion='Permiso de prueba B',
			modulo='Custom',
		)
		rol.permisos.set([permiso_a])

		response = self.client.post(f'/admintool/roles/permisos/{rol.id}/', {
			'permission_codes': [permiso_b.codigo, 'invalido.no_guardar'],
		})

		self.assertEqual(response.status_code, 302)
		rol.refresh_from_db()
		final_codes = set(rol.permisos.values_list('codigo', flat=True))
		self.assertIn(permiso_b.codigo, final_codes)
		self.assertNotIn(permiso_a.codigo, final_codes)
		self.assertNotIn('invalido.no_guardar', final_codes)

	def test_filtro_trabajadores_por_estado_inactivos(self):
		Usuario.objects.create(
			nombre='Trabajador Activo',
			email='activo.trabajador@example.com',
			run='66.123.123-1',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol,
		)
		Usuario.objects.create(
			nombre='Trabajador Inactivo',
			email='inactivo.trabajador@example.com',
			run='77.123.123-2',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=False,
			rol=self.rol,
		)

		response = self.client.get(self.url_trabajadores, {'filtro_estado': 'inactivos'})
		self.assertEqual(response.status_code, 200)
		trabajadores = response.context['trabajadores']
		self.assertTrue(trabajadores)
		self.assertTrue(all(not trabajador['activo'] for trabajador in trabajadores))


class AdminClientesTests(TestCase):
	def setUp(self):
		auth_user_model = get_user_model()
		self.auth_user = auth_user_model.objects.create_superuser(
			username='admin_clientes',
			email='admin_clientes@example.com',
			password='AdminPass123!',
		)
		self.client.force_login(self.auth_user)

		self.url_clientes = '/admintool/clientes/'
		self.rol = Rol.objects.create(nombre='Vendedor')
		self.trabajador = Usuario.objects.create(
			nombre='Vendedor Uno',
			email='vendedor1@example.com',
			run='12.345.678-9',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol,
		)
		self.bodega = Bodega.objects.create(nombre='Bodega Test', ubicacion='Centro', tipo_bodega='Principal')

	def _cliente_payload(self, **overrides):
		payload = {
			'form_type': 'registrar_cliente',
			'run': '11.111.111-1',
			'nombre': 'Cliente Uno',
			'contacto': 'Contacto Uno',
			'telefono': '123456789',
			'email': 'cliente1@example.com',
		}
		payload.update(overrides)
		return payload

	def test_registrar_cliente_ok(self):
		response = self.client.post(self.url_clientes, self._cliente_payload())

		self.assertEqual(response.status_code, 302)
		self.assertTrue(Cliente.objects.filter(email='cliente1@example.com').exists())

	def test_editar_cliente_ok(self):
		cliente = Cliente.objects.create(
			run='22.222.222-2',
			nombre='Cliente Editar',
			contacto='Contacto',
			telefono='111111111',
			email='cliente.editar@example.com',
		)

		response = self.client.post(
			f'/admintool/clientes/editar/{cliente.id}/',
			{
				'run': '22.222.222-2',
				'nombre': 'Cliente Editado',
				'contacto': 'Nuevo Contacto',
				'telefono': '999999999',
				'email': 'cliente.editar@example.com',
			},
		)

		self.assertEqual(response.status_code, 302)
		cliente.refresh_from_db()
		self.assertEqual(cliente.nombre, 'Cliente Editado')

	def test_eliminar_cliente_sin_pedidos(self):
		cliente = Cliente.objects.create(
			run='33.333.333-3',
			nombre='Cliente Borrable',
			contacto='Contacto',
			telefono='222222222',
			email='cliente.borrable@example.com',
		)

		response = self.client.post(f'/admintool/clientes/eliminar/{cliente.id}/', {})

		self.assertEqual(response.status_code, 302)
		self.assertFalse(Cliente.objects.filter(id=cliente.id).exists())

	def test_eliminar_cliente_con_pedidos_requiere_confirmacion(self):
		cliente = Cliente.objects.create(
			run='44.444.444-4',
			nombre='Cliente con pedidos',
			contacto='Contacto',
			telefono='333333333',
			email='cliente.conpedidos@example.com',
		)
		Pedido.objects.create(
			ventas_por=self.trabajador,
			cliente=cliente,
			estado='Pendiente',
			bodega_origen=self.bodega,
		)

		response_without_confirm = self.client.post(f'/admintool/clientes/eliminar/{cliente.id}/', {})
		self.assertEqual(response_without_confirm.status_code, 302)
		self.assertTrue(Cliente.objects.filter(id=cliente.id).exists())

		response_with_confirm = self.client.post(
			f'/admintool/clientes/eliminar/{cliente.id}/',
			{'confirm_text': 'ELIMINAR'},
		)
		self.assertEqual(response_with_confirm.status_code, 302)
		self.assertFalse(Cliente.objects.filter(id=cliente.id).exists())

	def test_filtro_clientes_por_texto(self):
		Cliente.objects.create(
			run='99.111.111-1',
			nombre='Cliente Norte',
			contacto='Contacto Norte',
			telefono='100000001',
			email='norte@example.com',
		)
		Cliente.objects.create(
			run='99.222.222-2',
			nombre='Cliente Sur',
			contacto='Contacto Sur',
			telefono='100000002',
			email='sur@example.com',
		)

		response = self.client.get(self.url_clientes, {'filtro_q': 'Sur'})
		self.assertEqual(response.status_code, 200)
		clientes = response.context['clientes']
		self.assertEqual(len(clientes), 1)
		self.assertEqual(clientes[0]['nombre'], 'Cliente Sur')

	def test_crear_cliente_rapido_endpoint(self):
		response = self.client.post('/admintool/clientes/crear-rapido/', {
			'run': '88.888.888-8',
			'nombre': 'Cliente Rapido',
			'contacto': 'Contacto Rapido',
			'telefono': '123123123',
			'email': 'cliente.rapido@example.com',
		})

		self.assertEqual(response.status_code, 200)
		self.assertTrue(Cliente.objects.filter(email='cliente.rapido@example.com').exists())

	def test_crear_cliente_rapido_endpoint_rechaza_duplicado(self):
		Cliente.objects.create(
			run='88.888.888-8',
			nombre='Cliente Base',
			contacto='Contacto Base',
			telefono='100100100',
			email='cliente.base@example.com',
		)

		response = self.client.post('/admintool/clientes/crear-rapido/', {
			'run': '88.888.888-8',
			'nombre': 'Cliente Duplicado',
			'contacto': 'Contacto Duplicado',
			'telefono': '200200200',
			'email': 'cliente.base@example.com',
		})

		self.assertEqual(response.status_code, 400)


class AdminSalaVentasTests(TestCase):
	def setUp(self):
		auth_user_model = get_user_model()
		self.auth_user = auth_user_model.objects.create_superuser(
			username='admin_sala_ventas',
			email='admin_sala_ventas@example.com',
			password='AdminPass123!',
		)
		self.client.force_login(self.auth_user)

		self.url_sala_ventas = '/admintool/sala-ventas/'
		self.rol = Rol.objects.create(nombre='Vendedor Sala')
		self.trabajador = Usuario.objects.create(
			nombre='Vendedor Sala Uno',
			email='vendedor.sala@example.com',
			run='13.579.246-8',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol,
			auth_user=self.auth_user,
		)
		self.cliente = Cliente.objects.create(
			run='55.555.555-5',
			nombre='Cliente Sala',
			contacto='Contacto Sala',
			telefono='987654321',
			email='cliente.sala@example.com',
		)
		self.bodega = Bodega.objects.create(nombre='Bodega Ventas', ubicacion='Centro', tipo_bodega='Principal')
		self.categoria = Categoria.objects.create(nombre='Categoria Sala')
		self.unidad = UnidadMedida.objects.create(nombre='Unidad', abreviatura='Und')
		self.producto = Producto.objects.create(
			sku='SKU-SALA-001',
			nombre='Producto Sala',
			categoria=self.categoria,
			unidad_medida=self.unidad,
			costo_ref='1000.00',
			precio_ref='1500.00',
			activo=True,
		)
		self.stock = Stock.objects.create(producto=self.producto, bodega=self.bodega, cantidad=10)

	def _sale_payload(self, cantidad='3'):
		return {
			'action': 'registrar_venta',
			'cliente_id': str(self.cliente.id),
			'bodega_id': str(self.bodega.id),
			'producto_id': str(self.producto.id),
			'cantidad': str(cantidad),
			'motivo_salida': 'Venta mostrador',
			'observaciones': 'Venta de prueba',
		}

	def test_registrar_venta_descuenta_stock_y_crea_salida(self):
		response = self.client.post(self.url_sala_ventas, self._sale_payload(cantidad='4'))

		self.assertEqual(response.status_code, 302)
		salida = Salida.objects.get()
		detalle = DetalleSalida.objects.get(salida=salida)
		pedido = Pedido.objects.get()
		detalle_pedido = DetallePedido.objects.get(pedido=pedido)
		self.assertEqual(salida.bodega_origen, self.bodega)
		self.assertEqual(salida.destino_id, self.cliente.id)
		self.assertEqual(detalle.producto, self.producto)
		self.assertEqual(detalle.cantidad, 4)
		self.assertEqual(pedido.bodega_origen, self.bodega)
		self.assertEqual(pedido.cliente, self.cliente)
		self.assertEqual(pedido.ventas_por, self.trabajador)
		self.assertEqual(pedido.estado, 'Pendiente')
		self.assertIn(f'[SALIDA_ID:{salida.id}]', pedido.observaciones or '')
		self.assertEqual(detalle_pedido.producto, self.producto)
		self.assertEqual(detalle_pedido.cantidad, 4)
		self.stock.refresh_from_db()
		self.assertEqual(self.stock.cantidad, 6)

	def test_registrar_venta_con_stock_insuficiente_no_crea_salida(self):
		response = self.client.post(self.url_sala_ventas, self._sale_payload(cantidad='99'))

		self.assertEqual(response.status_code, 302)
		self.assertEqual(Salida.objects.count(), 0)
		self.assertEqual(DetalleSalida.objects.count(), 0)
		self.assertEqual(Pedido.objects.count(), 0)
		self.assertEqual(DetallePedido.objects.count(), 0)
		self.stock.refresh_from_db()
		self.assertEqual(self.stock.cantidad, 10)

	def test_historial_sala_ventas_filtra_por_bodega(self):
		otra_bodega = Bodega.objects.create(nombre='Bodega Secundaria', ubicacion='Sur', tipo_bodega='Secundaria')
		otro_producto = Producto.objects.create(
			sku='SKU-SALA-002',
			nombre='Producto Sala 2',
			categoria=self.categoria,
			unidad_medida=self.unidad,
			costo_ref='2000.00',
			precio_ref='3000.00',
			activo=True,
		)
		Stock.objects.create(producto=otro_producto, bodega=otra_bodega, cantidad=5)

		self.client.post(self.url_sala_ventas, self._sale_payload(cantidad='2'))
		self.client.post(self.url_sala_ventas, {
			'action': 'registrar_venta',
			'cliente_id': str(self.cliente.id),
			'bodega_id': str(otra_bodega.id),
			'producto_id': str(otro_producto.id),
			'cantidad': '1',
			'motivo_salida': 'Venta otra bodega',
			'observaciones': 'Prueba filtro',
		})

		response = self.client.get(self.url_sala_ventas, {'filtro_bodega_id': str(self.bodega.id)})
		self.assertEqual(response.status_code, 200)
		salidas = response.context['salidas_recientes']
		self.assertEqual(len(salidas), 1)
		self.assertEqual(salidas[0]['salida'].bodega_origen_id, self.bodega.id)

	def test_registrar_venta_bypass_superuser_sin_vinculo(self):
		auth_user_model = get_user_model()
		superuser_sin_vinculo = auth_user_model.objects.create_superuser(
			username='admin_sala_bypass',
			email='admin_sala_bypass@example.com',
			password='AdminPass123!',
		)
		self.client.force_login(superuser_sin_vinculo)

		response = self.client.post(self.url_sala_ventas, {
			'action': 'registrar_venta',
			'cliente_id': str(self.cliente.id),
			'bodega_id': str(self.bodega.id),
			'producto_id': str(self.producto.id),
			'cantidad': '2',
			'motivo_salida': 'Bypass superuser',
			'observaciones': 'Prueba bypass',
			'bypass_vendedor_id': str(self.trabajador.id),
		})

		self.assertEqual(response.status_code, 302)
		salida = Salida.objects.order_by('-id').first()
		self.assertIsNotNone(salida)
		self.assertEqual(salida.despachado_por_id, self.trabajador.id)


class AdminPedidosTests(TestCase):
	def setUp(self):
		auth_user_model = get_user_model()
		self.auth_user = auth_user_model.objects.create_superuser(
			username='admin_pedidos',
			email='admin_pedidos@example.com',
			password='AdminPass123!',
		)
		self.client.force_login(self.auth_user)

		self.rol = Rol.objects.create(nombre='Vendedor Pedidos')
		self.vendedor = Usuario.objects.create(
			nombre='Vendedor Pedidos Uno',
			email='vendedor.pedidos@example.com',
			run='16.444.222-1',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol,
			auth_user=self.auth_user,
		)
		self.cliente = Cliente.objects.create(
			run='12.333.111-1',
			nombre='Cliente Pedidos',
			contacto='Contacto',
			telefono='123123123',
			email='cliente.pedidos@example.com',
		)
		self.bodega = Bodega.objects.create(nombre='Bodega Pedidos', ubicacion='Centro', tipo_bodega='Principal')

		self.pedido = Pedido.objects.create(
			ventas_por=self.vendedor,
			cliente=self.cliente,
			estado='Pendiente',
			bodega_origen=self.bodega,
			observaciones='Pedido de prueba',
		)

		categoria = Categoria.objects.create(nombre='Cat Pedidos')
		unidad = UnidadMedida.objects.create(nombre='Unidad', abreviatura='Und')
		producto = Producto.objects.create(
			sku='SKU-PED-001',
			nombre='Producto Pedidos',
			categoria=categoria,
			unidad_medida=unidad,
			costo_ref='100.00',
			precio_ref='250.00',
			activo=True,
		)
		DetallePedido.objects.create(
			pedido=self.pedido,
			producto=producto,
			cantidad=2,
			precio_unitario=250,
		)

	def test_listado_pedidos_admin_carga_ok(self):
		response = self.client.get('/admintool/pedidos/')
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Gestion de pedidos')
		self.assertEqual(len(response.context['pedidos']), 1)

	def test_cambiar_estado_pedido_desde_admin(self):
		response = self.client.post('/admintool/pedidos/', {
			'action': 'cambiar_estado',
			'pedido_id': str(self.pedido.id),
			'nuevo_estado': 'Confirmado',
		})
		self.assertEqual(response.status_code, 302)
		self.pedido.refresh_from_db()
		self.assertEqual(self.pedido.estado, 'Confirmado')

	def test_cambiar_estado_pedido_transicion_invalida_rechazada(self):
		response = self.client.post('/admintool/pedidos/', {
			'action': 'cambiar_estado',
			'pedido_id': str(self.pedido.id),
			'nuevo_estado': 'Despachado',
		})
		self.assertEqual(response.status_code, 302)
		self.pedido.refresh_from_db()
		self.assertEqual(self.pedido.estado, 'Pendiente')

	def test_anular_pedido_requiere_confirmacion(self):
		response_without_confirm = self.client.post('/admintool/pedidos/', {
			'action': 'cambiar_estado',
			'pedido_id': str(self.pedido.id),
			'nuevo_estado': 'Anulado',
		})
		self.assertEqual(response_without_confirm.status_code, 302)
		self.pedido.refresh_from_db()
		self.assertEqual(self.pedido.estado, 'Pendiente')

		response_with_confirm = self.client.post('/admintool/pedidos/', {
			'action': 'cambiar_estado',
			'pedido_id': str(self.pedido.id),
			'nuevo_estado': 'Anulado',
			'confirm_text': 'ANULAR',
		})
		self.assertEqual(response_with_confirm.status_code, 302)
		self.pedido.refresh_from_db()
		self.assertEqual(self.pedido.estado, 'Anulado')

	def _create_despachado_with_linked_salida(self, include_token=True):
		categoria = Categoria.objects.create(nombre='Cat Reversa')
		unidad = UnidadMedida.objects.create(nombre='Unidad Reversa', abreviatura='UR')
		producto = Producto.objects.create(
			sku='SKU-REV-001',
			nombre='Producto Reversa',
			categoria=categoria,
			unidad_medida=unidad,
			costo_ref='150.00',
			precio_ref='300.00',
			activo=True,
		)
		Stock.objects.create(producto=producto, bodega=self.bodega, cantidad=2)

		salida = Salida.objects.create(
			bodega_origen=self.bodega,
			tipo_destino='Cliente',
			destino_id=self.cliente.id,
			despachado_por=self.vendedor,
			motivo_salida='Venta regular',
		)
		DetalleSalida.objects.create(
			salida=salida,
			producto=producto,
			cantidad=3,
			precio_unitario=300,
		)

		obs = 'Post despacho'
		if include_token:
			obs = f'{obs} [SALIDA_ID:{salida.id}]'

		pedido = Pedido.objects.create(
			ventas_por=self.vendedor,
			cliente=self.cliente,
			estado='Despachado',
			bodega_origen=self.bodega,
			observaciones=obs,
		)
		DetallePedido.objects.create(
			pedido=pedido,
			producto=producto,
			cantidad=3,
			precio_unitario=300,
		)

		return pedido, salida, producto

	def test_reversa_administrativa_despachado_restituye_stock_y_anula(self):
		pedido, salida, producto = self._create_despachado_with_linked_salida()

		response = self.client.post('/admintool/pedidos/', {
			'action': 'anular_despacho_admin',
			'pedido_id': str(pedido.id),
			'confirm_text': 'REVERSAR',
			'motivo_admin': 'Cliente se arrepintio',
		})

		self.assertEqual(response.status_code, 302)
		pedido.refresh_from_db()
		salida.refresh_from_db()
		stock = Stock.objects.get(producto=producto, bodega=self.bodega)

		self.assertEqual(pedido.estado, 'Anulado')
		self.assertIn('ADMIN_REVERSA', pedido.observaciones)
		self.assertEqual(salida.tipo_destino, 'AjusteAdmin')
		self.assertIn('REVERTIDA_ADMIN', salida.motivo_salida)
		self.assertEqual(stock.cantidad, 5)

	def test_reversa_administrativa_requiere_confirmacion_fuerte(self):
		pedido, salida, producto = self._create_despachado_with_linked_salida()

		response = self.client.post('/admintool/pedidos/', {
			'action': 'anular_despacho_admin',
			'pedido_id': str(pedido.id),
			'confirm_text': 'ANULAR',
			'motivo_admin': 'Motivo invalido sin keyword correcta',
		})

		self.assertEqual(response.status_code, 302)
		pedido.refresh_from_db()
		salida.refresh_from_db()
		stock = Stock.objects.get(producto=producto, bodega=self.bodega)

		self.assertEqual(pedido.estado, 'Despachado')
		self.assertEqual(salida.tipo_destino, 'Cliente')
		self.assertEqual(stock.cantidad, 2)

	def test_reversa_administrativa_sin_token_hace_backfill_automatico(self):
		pedido, salida, producto = self._create_despachado_with_linked_salida(include_token=False)
		self.assertNotIn('[SALIDA_ID:', pedido.observaciones)

		response = self.client.post('/admintool/pedidos/', {
			'action': 'anular_despacho_admin',
			'pedido_id': str(pedido.id),
			'confirm_text': 'REVERSAR',
			'motivo_admin': 'Reversa historica sin token',
		})

		self.assertEqual(response.status_code, 302)
		pedido.refresh_from_db()
		salida.refresh_from_db()
		stock = Stock.objects.get(producto=producto, bodega=self.bodega)

		self.assertEqual(pedido.estado, 'Anulado')
		self.assertIn(f'[SALIDA_ID:{salida.id}]', pedido.observaciones)
		self.assertEqual(salida.tipo_destino, 'AjusteAdmin')
		self.assertEqual(stock.cantidad, 5)


class AdminDashboardTests(TestCase):
	def setUp(self):
		auth_user_model = get_user_model()
		self.auth_user = auth_user_model.objects.create_superuser(
			username='admin_dashboard',
			email='admin_dashboard@example.com',
			password='AdminPass123!',
		)
		self.client.force_login(self.auth_user)

		self.rol = Rol.objects.create(nombre='Vendedor Dashboard')
		self.vendedor = Usuario.objects.create(
			nombre='Vendedor Dashboard Uno',
			email='vendedor.dashboard@example.com',
			run='21.111.111-1',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol,
			auth_user=self.auth_user,
		)
		self.cliente = Cliente.objects.create(
			run='66.666.666-6',
			nombre='Cliente Dashboard',
			contacto='Contacto Dashboard',
			telefono='123123123',
			email='cliente.dashboard@example.com',
		)
		self.bodega_1 = Bodega.objects.create(nombre='Bodega Centro', ubicacion='Centro', tipo_bodega='Principal')
		self.bodega_2 = Bodega.objects.create(nombre='Bodega Norte', ubicacion='Norte', tipo_bodega='Secundaria')
		self.categoria = Categoria.objects.create(nombre='Categoria Dashboard')
		self.unidad = UnidadMedida.objects.create(nombre='Unidad', abreviatura='Und')
		self.producto_1 = Producto.objects.create(
			sku='SKU-DASH-001',
			nombre='Producto Dashboard 1',
			categoria=self.categoria,
			unidad_medida=self.unidad,
			costo_ref='1000.00',
			precio_ref='1500.00',
			activo=True,
		)
		self.producto_2 = Producto.objects.create(
			sku='SKU-DASH-002',
			nombre='Producto Dashboard 2',
			categoria=self.categoria,
			unidad_medida=self.unidad,
			costo_ref='2000.00',
			precio_ref='2500.00',
			activo=True,
		)

		salida_1 = Salida.objects.create(
			bodega_origen=self.bodega_1,
			tipo_destino='Cliente',
			destino_id=self.cliente.id,
			despachado_por=self.vendedor,
			motivo_salida='Venta dashboard 1',
		)
		DetalleSalida.objects.create(
			salida=salida_1,
			producto=self.producto_1,
			cantidad=2,
			precio_unitario=1500,
		)

		salida_2 = Salida.objects.create(
			bodega_origen=self.bodega_2,
			tipo_destino='Cliente',
			destino_id=self.cliente.id,
			despachado_por=self.vendedor,
			motivo_salida='Venta dashboard 2',
		)
		DetalleSalida.objects.create(
			salida=salida_2,
			producto=self.producto_2,
			cantidad=1,
			precio_unitario=2500,
		)

		now = timezone.now()
		Salida.objects.filter(id=salida_1.id).update(fecha=now - timedelta(days=1))
		Salida.objects.filter(id=salida_2.id).update(fecha=now)

	def test_dashboard_page_renderiza_kpis(self):
		response = self.client.get('/admintool/dashboard/')

		self.assertEqual(response.status_code, 200)
		self.assertIn('dashboard_kpis', response.context)
		self.assertEqual(response.context['dashboard_kpis']['total_salidas'], 2)
		self.assertEqual(response.context['dashboard_kpis']['total_unidades'], 3)

	def test_dashboard_metrics_endpoint_retorna_payload(self):
		response = self.client.get('/admintool/dashboard/metrics/', {
			'fecha_desde': (timezone.localdate() - timedelta(days=3)).isoformat(),
			'fecha_hasta': timezone.localdate().isoformat(),
		})

		self.assertEqual(response.status_code, 200)
		payload = response.json()
		self.assertIn('kpis', payload)
		self.assertIn('charts', payload)
		self.assertIn('kpis_delta_pct', payload)
		self.assertIn('alerts', payload)
		self.assertEqual(payload['kpis']['total_salidas'], 2)
		self.assertEqual(payload['kpis']['total_unidades'], 3)
		self.assertEqual(payload['kpis']['total_monto'], 5500)
		self.assertTrue(len(payload['charts']['ventas_por_dia']['labels']) >= 1)

	def test_dashboard_metrics_filtra_por_bodega(self):
		response = self.client.get('/admintool/dashboard/metrics/', {
			'fecha_desde': (timezone.localdate() - timedelta(days=3)).isoformat(),
			'fecha_hasta': timezone.localdate().isoformat(),
			'bodega_id': str(self.bodega_1.id),
		})

		self.assertEqual(response.status_code, 200)
		payload = response.json()
		self.assertEqual(payload['kpis']['total_salidas'], 1)
		self.assertEqual(payload['kpis']['total_unidades'], 2)
		self.assertEqual(payload['kpis']['total_monto'], 3000)

	def test_dashboard_metrics_retorna_comparativo_periodo_anterior(self):
		response = self.client.get('/admintool/dashboard/metrics/', {
			'fecha_desde': (timezone.localdate() - timedelta(days=1)).isoformat(),
			'fecha_hasta': timezone.localdate().isoformat(),
		})

		self.assertEqual(response.status_code, 200)
		payload = response.json()
		self.assertIn('kpis_prev', payload)
		self.assertIn('comparison', payload)
		self.assertIn('total_monto', payload['kpis_delta_pct'])
		self.assertIn('fecha_desde_prev', payload['comparison'])


class AdminAccessControlTests(TestCase):
	def setUp(self):
		auth_user_model = get_user_model()
		self.non_admin = auth_user_model.objects.create_user(
			username='usuario_no_admin',
			email='usuario_no_admin@example.com',
			password='UserPass123!',
		)

	def _build_requests(self):
		return [
			('get', reverse('admin_home'), {}),
			('get', reverse('admin_dashboard'), {}),
			('get', reverse('admin_dashboard_metrics'), {}),
			('get', reverse('admin_bodegas'), {}),
			('post', reverse('admin_bodegas_ajax'), {'action': 'ping'}),
			('get', reverse('admin_sala_ventas'), {}),
			('get', reverse('admin_pedidos'), {}),
			('get', reverse('admin_clientes'), {}),
			('post', reverse('admin_crear_cliente_rapido'), {'run': '1-9', 'nombre': 'Tmp'}),
			('post', reverse('admin_editar_cliente', kwargs={'cliente_id': 1}), {'nombre': 'Tmp'}),
			('post', reverse('admin_eliminar_cliente', kwargs={'cliente_id': 1}), {}),
			('get', reverse('admin_trabajadores'), {}),
			('post', reverse('admin_editar_trabajador', kwargs={'trabajador_id': 1}), {'nombre': 'Tmp'}),
			('post', reverse('admin_eliminar_trabajador', kwargs={'trabajador_id': 1}), {}),
			('post', reverse('admin_cambiar_estado_trabajador', kwargs={'trabajador_id': 1}), {'accion': 'activar'}),
			('post', reverse('admin_editar_bodega', kwargs={'bodega_id': 1}), {'nombre': 'Tmp'}),
			('post', reverse('admin_eliminar_bodega', kwargs={'bodega_id': 1}), {}),
			('post', reverse('admin_crear_rol'), {'nombre': 'Tmp'}),
			('post', reverse('admin_eliminar_rol', kwargs={'rol_id': 1}), {'confirm_text': 'ELIMINAR'}),
			('post', reverse('admin_crear_bodega'), {'nombre': 'Tmp', 'ubicacion': 'Tmp', 'tipo_bodega': 'Principal'}),
		]

	def _assert_redirects_to_admin_login(self, response):
		self.assertEqual(response.status_code, 302)
		self.assertTrue(response['Location'].startswith('/login/'))

	def test_anon_user_is_blocked_from_adminhub_endpoints(self):
		for method, url, data in self._build_requests():
			if method == 'post':
				response = self.client.post(url, data)
			else:
				response = self.client.get(url)
			self._assert_redirects_to_admin_login(response)

	def test_authenticated_non_superuser_is_blocked_from_adminhub_endpoints(self):
		self.client.force_login(self.non_admin)
		for method, url, data in self._build_requests():
			if method == 'post':
				response = self.client.post(url, data)
			else:
				response = self.client.get(url)
			self._assert_redirects_to_admin_login(response)
