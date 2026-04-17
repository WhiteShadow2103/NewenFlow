from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test import override_settings
from django.urls import reverse

from core.models import Bodega, Categoria, Cliente, DetalleEntrada, DetallePedido, DetalleSalida, Entrada, Pedido, Producto, Proveedor, Rol, Salida, Stock, UnidadMedida, Usuario


class UsersHubRoleAccessTests(TestCase):
	def setUp(self):
		auth_user_model = get_user_model()

		self.user_bodeguero_auth = auth_user_model.objects.create_user(
			username='bodeguero_user',
			email='bodeguero@example.com',
			password='Pass12345!',
		)
		self.user_vendedor_auth = auth_user_model.objects.create_user(
			username='vendedor_user',
			email='vendedor@example.com',
			password='Pass12345!',
		)
		self.user_supervisor_auth = auth_user_model.objects.create_user(
			username='supervisor_user',
			email='supervisor@example.com',
			password='Pass12345!',
		)

		self.rol_bodeguero = Rol.objects.create(nombre='Bodeguero')
		self.rol_vendedor = Rol.objects.create(nombre='Vendedor')
		self.rol_supervisor = Rol.objects.create(nombre='Supervisor')

		Usuario.objects.create(
			nombre='Operador Bodega',
			email='bodeguero@example.com',
			run='10.111.222-3',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol_bodeguero,
			auth_user=self.user_bodeguero_auth,
		)
		Usuario.objects.create(
			nombre='Operador Venta',
			email='vendedor@example.com',
			run='10.111.222-4',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol_vendedor,
			auth_user=self.user_vendedor_auth,
		)
		Usuario.objects.create(
			nombre='Operador Supervisor',
			email='supervisor@example.com',
			run='10.111.222-5',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol_supervisor,
			auth_user=self.user_supervisor_auth,
		)

	def test_bodeguero_no_accede_a_sala_ventas(self):
		self.client.force_login(self.user_bodeguero_auth)

		response = self.client.get('/Ventas/')

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, reverse('user_home'))

	def test_vendedor_no_accede_a_bodegas(self):
		self.client.force_login(self.user_vendedor_auth)

		response = self.client.get('/Bodegas/')

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, reverse('user_home'))

	def test_home_muestra_links_por_rol(self):
		self.client.force_login(self.user_bodeguero_auth)
		response_bodeguero = self.client.get(reverse('user_home'))
		self.assertContains(response_bodeguero, 'Bodegas')
		self.assertNotContains(response_bodeguero, 'Sala de Ventas')
		self.assertContains(response_bodeguero, 'Pedidos')

		self.client.force_login(self.user_vendedor_auth)
		response_vendedor = self.client.get(reverse('user_home'))
		self.assertNotContains(response_vendedor, 'Bodegas')
		self.assertContains(response_vendedor, 'Sala de Ventas')
		self.assertContains(response_vendedor, 'Pedidos')

	def test_bodeguero_accede_a_pedidos(self):
		self.client.force_login(self.user_bodeguero_auth)

		response = self.client.get('/Pedidos/')

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['scope'], 'all')
		self.assertContains(response, 'Todos')
		self.assertNotContains(response, 'option value="mine"')

	def test_bodeguero_accede_a_bodegas(self):
		self.client.force_login(self.user_bodeguero_auth)

		response = self.client.get('/Bodegas/')

		self.assertEqual(response.status_code, 200)

	def test_supervisor_accede_a_bodegas_y_sala_ventas(self):
		self.client.force_login(self.user_supervisor_auth)

		response_bodegas = self.client.get('/Bodegas/')
		response_ventas = self.client.get('/Ventas/')

		self.assertEqual(response_bodegas.status_code, 200)
		self.assertEqual(response_ventas.status_code, 200)


class UsersHubBodegasTests(TestCase):
	def setUp(self):
		auth_user_model = get_user_model()

		self.auth_user_bodeguero = auth_user_model.objects.create_user(
			username='bodeguero_stock_user',
			email='bodeguero.stock@example.com',
			password='Pass12345!',
		)
		self.auth_user_vendedor = auth_user_model.objects.create_user(
			username='vendedor_stock_user',
			email='vendedor.stock@example.com',
			password='Pass12345!',
		)

		rol_bodeguero = Rol.objects.create(nombre='Bodeguero')
		rol_vendedor = Rol.objects.create(nombre='Vendedor')

		self.operador_bodega = Usuario.objects.create(
			nombre='Operador Bodega UsersHub',
			email='bodeguero.stock@example.com',
			run='15.111.333-9',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=rol_bodeguero,
			auth_user=self.auth_user_bodeguero,
		)
		Usuario.objects.create(
			nombre='Operador Venta UsersHub',
			email='vendedor.stock@example.com',
			run='15.111.333-8',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=rol_vendedor,
			auth_user=self.auth_user_vendedor,
		)

		self.bodega_origen = Bodega.objects.create(nombre='Bodega Norte', ubicacion='Norte', tipo_bodega='Principal')
		self.bodega_destino = Bodega.objects.create(nombre='Bodega Sur', ubicacion='Sur', tipo_bodega='Secundaria')
		self.bodega_sin_stock = Bodega.objects.create(nombre='Bodega Cero', ubicacion='Centro', tipo_bodega='Secundaria')
		self.proveedor = Proveedor.objects.create(
			run='76.111.222-1',
			nombre='Proveedor UsersHub',
			contacto='Contacto Proveedor',
			telefono='555444333',
			email='proveedor.usershub@example.com',
		)

		self.categoria = Categoria.objects.create(nombre='Categoria Bodega')
		self.unidad = UnidadMedida.objects.create(nombre='Unidad', abreviatura='Und')
		self.producto = Producto.objects.create(
			sku='SKU-BOD-001',
			nombre='Producto Bodega',
			categoria=self.categoria,
			unidad_medida=self.unidad,
			costo_ref='1000.00',
			precio_ref='1500.00',
			activo=True,
		)

		Stock.objects.create(producto=self.producto, bodega=self.bodega_origen, cantidad=10)
		Stock.objects.create(producto=self.producto, bodega=self.bodega_destino, cantidad=2)

	def test_bodegas_muestra_solo_con_stock_por_defecto(self):
		self.client.force_login(self.auth_user_bodeguero)

		response = self.client.get('/Bodegas/')

		self.assertEqual(response.status_code, 200)
		filas = response.context['filas']
		self.assertEqual(len(filas), 2)

		stock_por_bodega = {fila['bodega'].nombre: fila['stock'] for fila in filas}
		self.assertEqual(stock_por_bodega['Bodega Norte'], 10)
		self.assertEqual(stock_por_bodega['Bodega Sur'], 2)

	def test_transferencia_stock_exitosa(self):
		self.client.force_login(self.auth_user_bodeguero)

		response = self.client.post('/Bodegas/', {
			'action': 'transferir_stock',
			'producto_id': str(self.producto.id),
			'origen_id': str(self.bodega_origen.id),
			'destino_id': str(self.bodega_destino.id),
			'cantidad': '3',
			'observaciones': 'Rebalanceo',
		})

		self.assertEqual(response.status_code, 302)

		stock_origen = Stock.objects.get(producto=self.producto, bodega=self.bodega_origen)
		stock_destino = Stock.objects.get(producto=self.producto, bodega=self.bodega_destino)
		self.assertEqual(stock_origen.cantidad, 7)
		self.assertEqual(stock_destino.cantidad, 5)

		salida = Salida.objects.get(tipo_destino='Transferencia', destino_id=self.bodega_destino.id)
		detalle = DetalleSalida.objects.get(salida=salida)
		self.assertEqual(detalle.cantidad, 3)

	def test_ingreso_stock_exitoso_incrementa_stock_y_registra_entrada(self):
		self.client.force_login(self.auth_user_bodeguero)

		response = self.client.post('/Bodegas/', {
			'action': 'ingresar_stock',
			'proveedor_id': str(self.proveedor.id),
			'bodega_id': str(self.bodega_origen.id),
			'producto_id': str(self.producto.id),
			'cantidad': '4',
			'costo_unitario': '1200',
			'tipo_documento': 'Factura',
			'numero_documento': 'FOLIO-123',
			'observaciones': 'Ingreso bodega usershub',
		})

		self.assertEqual(response.status_code, 302)

		stock_origen = Stock.objects.get(producto=self.producto, bodega=self.bodega_origen)
		self.assertEqual(stock_origen.cantidad, 14)

		entrada = Entrada.objects.get(proveedor=self.proveedor, bodega_destino=self.bodega_origen)
		detalle = DetalleEntrada.objects.get(entrada=entrada, producto=self.producto)
		self.assertEqual(detalle.cantidad, 4)
		self.assertEqual(detalle.costo_unitario, 1200)

	def test_bodeguero_puede_registrar_producto_nuevo_con_ingreso(self):
		self.client.force_login(self.auth_user_bodeguero)

		response = self.client.post('/Bodegas/', {
			'action': 'registrar_producto_nuevo',
			'proveedor_id': str(self.proveedor.id),
			'bodega_id': str(self.bodega_origen.id),
			'sku': 'SKU-BOD-NUEVO-001',
			'nombre': 'Producto Nuevo Bodega',
			'categoria_id': str(self.categoria.id),
			'unidad_medida_id': str(self.unidad.id),
			'cantidad': '6',
			'costo_unitario': '1400',
			'precio_ref': '2000',
			'tipo_documento': 'Factura',
			'numero_documento': 'FOLIO-NUEVO-1',
			'observaciones': 'Nuevo producto de proveedor',
		})

		self.assertEqual(response.status_code, 302)
		producto_nuevo = Producto.objects.get(sku='SKU-BOD-NUEVO-001')
		self.assertTrue(producto_nuevo.activo)
		stock_nuevo = Stock.objects.get(producto=producto_nuevo, bodega=self.bodega_origen)
		self.assertEqual(stock_nuevo.cantidad, 6)
		detalle = DetalleEntrada.objects.get(entrada__numero_documento='FOLIO-NUEVO-1', producto=producto_nuevo)
		self.assertEqual(detalle.cantidad, 6)

	def test_vendedor_no_puede_registrar_producto_nuevo(self):
		self.client.force_login(self.auth_user_vendedor)

		response = self.client.post('/Bodegas/', {
			'action': 'registrar_producto_nuevo',
			'proveedor_id': str(self.proveedor.id),
			'bodega_id': str(self.bodega_origen.id),
			'sku': 'SKU-BOD-NUEVO-002',
			'nombre': 'Producto Bloqueado',
			'categoria_id': str(self.categoria.id),
			'unidad_medida_id': str(self.unidad.id),
			'cantidad': '2',
			'costo_unitario': '900',
			'precio_ref': '1200',
			'tipo_documento': 'Factura',
			'numero_documento': 'FOLIO-NUEVO-2',
		})

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, reverse('user_home'))
		self.assertFalse(Producto.objects.filter(sku='SKU-BOD-NUEVO-002').exists())

	def test_transferencia_stock_insuficiente_no_modifica_stock(self):
		self.client.force_login(self.auth_user_bodeguero)

		response = self.client.post('/Bodegas/', {
			'action': 'transferir_stock',
			'producto_id': str(self.producto.id),
			'origen_id': str(self.bodega_origen.id),
			'destino_id': str(self.bodega_destino.id),
			'cantidad': '99',
			'observaciones': 'Transferencia invalida',
		})

		self.assertEqual(response.status_code, 302)

		stock_origen = Stock.objects.get(producto=self.producto, bodega=self.bodega_origen)
		stock_destino = Stock.objects.get(producto=self.producto, bodega=self.bodega_destino)
		self.assertEqual(stock_origen.cantidad, 10)
		self.assertEqual(stock_destino.cantidad, 2)
		self.assertEqual(Salida.objects.filter(tipo_destino='Transferencia').count(), 0)

	def test_vendedor_no_puede_transferir_en_bodegas(self):
		self.client.force_login(self.auth_user_vendedor)

		response = self.client.post('/Bodegas/', {
			'action': 'transferir_stock',
			'producto_id': str(self.producto.id),
			'origen_id': str(self.bodega_origen.id),
			'destino_id': str(self.bodega_destino.id),
			'cantidad': '1',
		})

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, reverse('user_home'))

	def test_vendedor_no_puede_ingresar_stock_en_bodegas(self):
		self.client.force_login(self.auth_user_vendedor)

		response = self.client.post('/Bodegas/', {
			'action': 'ingresar_stock',
			'proveedor_id': str(self.proveedor.id),
			'bodega_id': str(self.bodega_origen.id),
			'producto_id': str(self.producto.id),
			'cantidad': '2',
			'costo_unitario': '1000',
			'tipo_documento': 'Factura',
			'numero_documento': 'FOLIO-999',
		})

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, reverse('user_home'))

	def test_movimientos_recientes_muestra_ingreso_y_transferencia(self):
		self.client.force_login(self.auth_user_bodeguero)

		self.client.post('/Bodegas/', {
			'action': 'ingresar_stock',
			'proveedor_id': str(self.proveedor.id),
			'bodega_id': str(self.bodega_origen.id),
			'producto_id': str(self.producto.id),
			'cantidad': '2',
			'costo_unitario': '900',
			'tipo_documento': 'Factura',
			'numero_documento': 'FOLIO-MOV-1',
		})

		self.client.post('/Bodegas/', {
			'action': 'transferir_stock',
			'producto_id': str(self.producto.id),
			'origen_id': str(self.bodega_origen.id),
			'destino_id': str(self.bodega_destino.id),
			'cantidad': '1',
			'observaciones': 'Movimiento test',
		})

		response = self.client.get('/Bodegas/')
		self.assertEqual(response.status_code, 200)
		movimientos = response.context['movimientos_recientes']
		tipos = {mov['tipo'] for mov in movimientos}
		self.assertIn('Ingreso', tipos)
		self.assertIn('Transferencia', tipos)

	@override_settings(DEBUG=True, USERHUB_DEV_BYPASS=True)
	def test_bypass_ingreso_stock_registra_entrada_en_db(self):
		self.client.logout()

		response = self.client.post('/Bodegas/', {
			'action': 'ingresar_stock',
			'bypass_bodeguero_id': str(self.operador_bodega.id),
			'proveedor_id': str(self.proveedor.id),
			'bodega_id': str(self.bodega_destino.id),
			'producto_id': str(self.producto.id),
			'cantidad': '3',
			'costo_unitario': '1100',
			'tipo_documento': 'Factura',
			'numero_documento': 'FOLIO-BYPASS-1',
			'observaciones': 'Ingreso bypass',
		})

		self.assertEqual(response.status_code, 302)
		self.assertEqual(Entrada.objects.filter(numero_documento='FOLIO-BYPASS-1').count(), 1)
		stock_destino = Stock.objects.get(producto=self.producto, bodega=self.bodega_destino)
		self.assertEqual(stock_destino.cantidad, 5)


class UsersHubSalesPedidosTests(TestCase):
	def setUp(self):
		auth_user_model = get_user_model()
		self.auth_user = auth_user_model.objects.create_user(
			username='vendedor_usershub',
			email='vendedor.usershub@example.com',
			password='Pass12345!',
		)
		self.client.force_login(self.auth_user)

		self.rol_vendedor = Rol.objects.create(nombre='Vendedor')
		self.vendedor = Usuario.objects.create(
			nombre='Vendedor UsersHub',
			email='vendedor.usershub@example.com',
			run='17.555.333-2',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol_vendedor,
			auth_user=self.auth_user,
		)

		self.auth_user_otro = auth_user_model.objects.create_user(
			username='otro_vendedor_usershub',
			email='otro.vendedor.usershub@example.com',
			password='Pass12345!',
		)
		self.otro_vendedor = Usuario.objects.create(
			nombre='Otro Vendedor UsersHub',
			email='otro.vendedor.usershub@example.com',
			run='17.555.333-3',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol_vendedor,
			auth_user=self.auth_user_otro,
		)

		self.auth_user_supervisor = auth_user_model.objects.create_user(
			username='supervisor_usershub',
			email='supervisor.usershub@example.com',
			password='Pass12345!',
		)
		self.rol_supervisor = Rol.objects.create(nombre='Supervisor Comercial')
		self.supervisor = Usuario.objects.create(
			nombre='Supervisor UsersHub',
			email='supervisor.usershub@example.com',
			run='17.555.333-4',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=self.rol_supervisor,
			auth_user=self.auth_user_supervisor,
		)

		self.cliente = Cliente.objects.create(
			run='21.222.333-4',
			nombre='Cliente UsersHub',
			contacto='Contacto UsersHub',
			telefono='123123123',
			email='cliente.usershub@example.com',
		)
		self.bodega = Bodega.objects.create(nombre='Bodega UsersHub', ubicacion='Centro', tipo_bodega='Principal')
		self.categoria = Categoria.objects.create(nombre='Categoria UsersHub')
		self.unidad = UnidadMedida.objects.create(nombre='Unidad', abreviatura='Und')
		self.producto = Producto.objects.create(
			sku='SKU-UH-001',
			nombre='Producto UsersHub',
			categoria=self.categoria,
			unidad_medida=self.unidad,
			costo_ref='1000.00',
			precio_ref='1500.00',
			activo=True,
		)
		Stock.objects.create(producto=self.producto, bodega=self.bodega, cantidad=10)

	def test_registrar_venta_crea_salida_y_pedido(self):
		response = self.client.post('/Ventas/', {
			'action': 'registrar_venta',
			'cliente_id': str(self.cliente.id),
			'bodega_id': str(self.bodega.id),
			'producto_id': str(self.producto.id),
			'cantidad': '3',
			'motivo_salida': 'Venta usershub',
			'observaciones': 'Obs usershub',
		})

		self.assertEqual(response.status_code, 302)
		pedido = Pedido.objects.get()
		salida_detalle = DetalleSalida.objects.get()
		pedido_detalle = DetallePedido.objects.get()

		self.assertEqual(pedido.estado, 'Pendiente')
		self.assertEqual(pedido.ventas_por_id, self.vendedor.id)
		self.assertIn('[SALIDA_ID:', pedido.observaciones or '')
		self.assertEqual(salida_detalle.producto_id, self.producto.id)
		self.assertEqual(salida_detalle.cantidad, 3)
		self.assertEqual(pedido_detalle.producto_id, self.producto.id)
		self.assertEqual(pedido_detalle.cantidad, 3)

		stock = Stock.objects.get(producto=self.producto, bodega=self.bodega)
		self.assertEqual(stock.cantidad, 7)

	@override_settings(DEBUG=True, USERHUB_DEV_BYPASS=True)
	def test_bypass_dev_sin_auth_permita_registrar_venta(self):
		self.client.logout()

		get_response = self.client.get('/Ventas/')
		self.assertEqual(get_response.status_code, 200)
		self.assertContains(get_response, 'Modo bypass de desarrollo activo')

		post_response = self.client.post('/Ventas/', {
			'action': 'registrar_venta',
			'bypass_vendedor_id': str(self.vendedor.id),
			'cliente_id': str(self.cliente.id),
			'bodega_id': str(self.bodega.id),
			'producto_id': str(self.producto.id),
			'cantidad': '2',
			'motivo_salida': 'Venta bypass',
			'observaciones': 'Bypass anonimo',
		})

		self.assertEqual(post_response.status_code, 302)
		self.assertEqual(Pedido.objects.count(), 1)
		self.assertEqual(Salida.objects.count(), 1)
		pedido = Pedido.objects.get()
		self.assertEqual(pedido.ventas_por_id, self.vendedor.id)

	def test_pedidos_view_cambia_estado_operativo(self):
		pedido = Pedido.objects.create(
			ventas_por=self.vendedor,
			cliente=self.cliente,
			estado='Pendiente',
			bodega_origen=self.bodega,
		)
		DetallePedido.objects.create(
			pedido=pedido,
			producto=self.producto,
			cantidad=2,
			precio_unitario=1500,
		)

		response = self.client.post('/Pedidos/', {
			'action': 'cambiar_estado',
			'pedido_id': str(pedido.id),
			'nuevo_estado': 'Confirmado',
		})

		self.assertEqual(response.status_code, 302)
		pedido.refresh_from_db()
		self.assertEqual(pedido.estado, 'Confirmado')

	def test_pedidos_rechaza_transicion_invalida(self):
		pedido = Pedido.objects.create(
			ventas_por=self.vendedor,
			cliente=self.cliente,
			estado='Pendiente',
			bodega_origen=self.bodega,
		)

		response = self.client.post('/Pedidos/', {
			'action': 'cambiar_estado',
			'pedido_id': str(pedido.id),
			'nuevo_estado': 'Despachado',
		})

		self.assertEqual(response.status_code, 302)
		pedido.refresh_from_db()
		self.assertEqual(pedido.estado, 'Pendiente')

	def test_vendedor_scope_all_sigue_limitado_a_mis_pedidos(self):
		Pedido.objects.create(
			ventas_por=self.vendedor,
			cliente=self.cliente,
			estado='Pendiente',
			bodega_origen=self.bodega,
		)
		Pedido.objects.create(
			ventas_por=self.otro_vendedor,
			cliente=self.cliente,
			estado='Pendiente',
			bodega_origen=self.bodega,
		)

		response = self.client.get('/Pedidos/', {'scope': 'all'})
		self.assertEqual(response.status_code, 200)
		pedidos = response.context['pedidos']
		self.assertEqual(len(pedidos), 1)
		self.assertEqual(pedidos[0]['pedido'].ventas_por_id, self.vendedor.id)

	def test_supervisor_puede_ver_todos_los_pedidos(self):
		Pedido.objects.create(
			ventas_por=self.vendedor,
			cliente=self.cliente,
			estado='Pendiente',
			bodega_origen=self.bodega,
		)
		Pedido.objects.create(
			ventas_por=self.otro_vendedor,
			cliente=self.cliente,
			estado='Confirmado',
			bodega_origen=self.bodega,
		)

		self.client.force_login(self.auth_user_supervisor)
		response = self.client.get('/Pedidos/', {'scope': 'all'})
		self.assertEqual(response.status_code, 200)
		pedidos = response.context['pedidos']
		self.assertEqual(len(pedidos), 2)
		self.assertEqual(response.context['scope'], 'all')

	def test_supervisor_default_scope_es_todos(self):
		Pedido.objects.create(
			ventas_por=self.vendedor,
			cliente=self.cliente,
			estado='Pendiente',
			bodega_origen=self.bodega,
		)
		Pedido.objects.create(
			ventas_por=self.otro_vendedor,
			cliente=self.cliente,
			estado='Confirmado',
			bodega_origen=self.bodega,
		)

		self.client.force_login(self.auth_user_supervisor)
		response = self.client.get('/Pedidos/')
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['scope'], 'all')
		self.assertEqual(len(response.context['pedidos']), 2)

	def test_vendedor_no_puede_editar_pedido_ajeno(self):
		pedido_ajeno = Pedido.objects.create(
			ventas_por=self.otro_vendedor,
			cliente=self.cliente,
			estado='Pendiente',
			bodega_origen=self.bodega,
		)

		response = self.client.post('/Pedidos/', {
			'action': 'cambiar_estado',
			'pedido_id': str(pedido_ajeno.id),
			'nuevo_estado': 'Confirmado',
		})

		self.assertEqual(response.status_code, 302)
		pedido_ajeno.refresh_from_db()
		self.assertEqual(pedido_ajeno.estado, 'Pendiente')

	def test_crear_cliente_rapido_desde_sala_ventas(self):
		response = self.client.post('/Clientes/crear-rapido/', {
			'run': '24.777.111-9',
			'nombre': 'Cliente Creado Rapido',
			'contacto': 'Contacto Rapido',
			'telefono': '999888777',
			'email': 'cliente.rapido@example.com',
		})

		self.assertEqual(response.status_code, 201)
		payload = response.json()
		self.assertTrue(payload.get('ok'))
		self.assertEqual(payload.get('cliente', {}).get('nombre'), 'Cliente Creado Rapido')
		self.assertTrue(Cliente.objects.filter(run='24.777.111-9').exists())

	def test_crear_cliente_rapido_rechaza_usuario_sin_permiso(self):
		auth_user_model = get_user_model()
		auth_user_bodeguero = auth_user_model.objects.create_user(
			username='bodeguero_no_ventas',
			email='bodeguero.no.ventas@example.com',
			password='Pass12345!',
		)
		rol_bodeguero = Rol.objects.create(nombre='Bodeguero')
		Usuario.objects.create(
			nombre='Bodeguero No Ventas',
			email='bodeguero.no.ventas@example.com',
			run='19.333.222-1',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=rol_bodeguero,
			auth_user=auth_user_bodeguero,
		)

		self.client.force_login(auth_user_bodeguero)

		response = self.client.post('/Clientes/crear-rapido/', {
			'run': '24.111.222-3',
			'nombre': 'Cliente Sin Permiso',
			'contacto': 'Contacto',
			'telefono': '111222333',
			'email': 'sin.permiso@example.com',
		})

		self.assertEqual(response.status_code, 403)
		payload = response.json()
		self.assertFalse(payload.get('ok'))
		self.assertFalse(Cliente.objects.filter(run='24.111.222-3').exists())

	def test_dashboard_usershub_renderiza_con_payload_charts(self):
		response = self.client.get('/Dash/')

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'userChartVentasDia')
		self.assertContains(response, 'userChartPedidosEstado')
		self.assertContains(response, 'userChartMovimientosTipo')
		self.assertIn('chart_payload', response.context)
		payload = response.context['chart_payload']
		self.assertIn('ventas_por_dia', payload)
		self.assertIn('pedidos_por_estado', payload)
		self.assertIn('movimientos_por_tipo', payload)
