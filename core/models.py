from django.db import models
from django.conf import settings

# -------- Entidades Principales --------
# Modelos para manipulacion de Usuarios
class Rol(models.Model):
    nombre = models.CharField(max_length=50)
    permisos = models.ManyToManyField('Permiso', through='RolPermiso', blank=True)

    def __str__(self):
        return self.nombre


class Permiso(models.Model):
    codigo = models.CharField(max_length=80, unique=True)
    nombre = models.CharField(max_length=120)
    descripcion = models.CharField(max_length=255, blank=True)
    modulo = models.CharField(max_length=60, default='General')

    class Meta:
        ordering = ['modulo', 'nombre']

    def __str__(self):
        return self.nombre


class RolPermiso(models.Model):
    rol = models.ForeignKey(Rol, on_delete=models.CASCADE)
    permiso = models.ForeignKey(Permiso, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['rol', 'permiso'], name='unique_rol_permiso'),
        ]

    def __str__(self):
        return f'{self.rol.nombre} -> {self.permiso.codigo}'
    
class Usuario(models.Model):

    nombre = models.CharField(max_length=100)
    email = models.EmailField(unique=True)
    run = models.CharField(max_length=20, unique=True)
    password = models.CharField(max_length=128)
    activo = models.BooleanField(default=True)
    rol = models.ForeignKey(Rol, on_delete=models.CASCADE)
    auth_user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='usuario_operativo',
    )

    def __str__(self):
        return self.nombre
    
# Modelo de Cliente
class Cliente(models.Model):
    run = models.CharField(max_length=20, unique=True)
    nombre = models.CharField(max_length=100)
    contacto = models.CharField(max_length=30)
    telefono = models.CharField(max_length=30)
    email = models.EmailField(unique=True)

    def __str__(self):
        return self.nombre
    
# Modelo de Bodega
class Bodega(models.Model):
    nombre = models.CharField(max_length=100)
    ubicacion = models.CharField(max_length=200)
    tipo_bodega = models.CharField(max_length=50)

    def __str__(self):
        return self.nombre
    
# Modelo de Proveedor
class Proveedor(models.Model):
    run = models.CharField(max_length=20, unique=True)
    nombre = models.CharField(max_length=100)
    contacto = models.CharField(max_length=30)
    telefono = models.CharField(max_length=30)
    email = models.EmailField(unique=True)

    def __str__(self):
        return self.nombre
    
# Modelos FK para relacionar con Productos
class Categoria(models.Model):
    nombre = models.CharField(max_length=50)

    def __str__(self):
        return self.nombre

class UnidadMedida(models.Model):
    nombre = models.CharField(max_length=50)
    abreviatura = models.CharField(max_length=10)

    def __str__(self):
        return self.nombre
    
# Modelo de Producto
class Producto(models.Model):
    sku = models.CharField(max_length=20, unique=True)
    nombre = models.CharField(max_length=100)
    categoria = models.ForeignKey(Categoria, on_delete=models.CASCADE)
    unidad_medida = models.ForeignKey(UnidadMedida, on_delete=models.CASCADE)
    costo_ref = models.DecimalField(max_digits=10, decimal_places=2)
    precio_ref = models.DecimalField(max_digits=10, decimal_places=2)
    activo = models.BooleanField(default=True)
    
    def __str__(self):
        return self.nombre
    
# Modelo de Stock
class Stock(models.Model):
    bodega = models.ForeignKey(Bodega, on_delete=models.CASCADE)
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE)
    cantidad = models.IntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['producto', 'bodega'], name='unique_stock_producto_bodega'),
        ]
    
    def __str__(self):
        return f"{self.producto.nombre} en {self.bodega.nombre}"
    
    
# -------- Movimientos Operativos --------
# Modelos para registro de Entradas
class Entrada(models.Model):
    fecha = models.DateTimeField(auto_now_add=True)
    proveedor = models.ForeignKey(Proveedor, on_delete=models.CASCADE)
    bodega_destino = models.ForeignKey(Bodega, on_delete=models.CASCADE)
    recepcionado_por = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    tipo_documento = models.CharField(max_length=50)
    numero_documento = models.CharField(max_length=50)
    observaciones = models.TextField(blank=True, null=True)
    
    def __str__(self):
        return f"Entrada {self.id} - {self.proveedor.nombre}"
    
class DetalleEntrada(models.Model):
    entrada = models.ForeignKey(Entrada, on_delete=models.CASCADE)
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE)
    cantidad = models.IntegerField()
    costo_unitario = models.IntegerField()
    
    def __str__(self):
        return f"{self.cantidad} x {self.producto.nombre} for Entrada {self.entrada.id}"
    
# Modelos para registro de Salidas
class Salida(models.Model):
    fecha = models.DateTimeField(auto_now_add=True)
    bodega_origen = models.ForeignKey(Bodega, on_delete=models.CASCADE)
    tipo_destino = models.CharField(max_length=50)  # Sala Ventas, Cliente, Ajuste, Merma, Transferencia
    destino_id = models.IntegerField()  # ID del destino (Cliente ID, Sala Ventas ID, etc.)
    despachado_por = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    motivo_salida = models.CharField(max_length=180)
    observaciones = models.TextField(blank=True, null=True)
    
    def __str__(self):
        return f"Salida {self.id} - {self.tipo_destino} {self.destino_id}"
    
class DetalleSalida(models.Model):
    salida = models.ForeignKey(Salida, on_delete=models.CASCADE)
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE)
    cantidad = models.IntegerField()
    precio_unitario = models.IntegerField()
    
    def __str__(self):
        return f"{self.cantidad} x {self.producto.nombre} for Salida {self.salida.id}"
    
# Modelos para registro de Pedidos de Clientes
class Pedido(models.Model):
    fecha = models.DateTimeField(auto_now_add=True)
    ventas_por = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE)
    estado = models.CharField(max_length=50)  # Borrador, Pendiente, Confirmado, Despachado, Anulado
    bodega_origen = models.ForeignKey(Bodega, on_delete=models.CASCADE)
    observaciones = models.TextField(blank=True, null=True)
    
    def __str__(self):
        return f"Pedido {self.id} - {self.cliente.nombre}"
    
class DetallePedido(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE)
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE)
    cantidad = models.IntegerField()
    precio_unitario = models.IntegerField()
    
    def __str__(self):
        return f"{self.cantidad} x {self.producto.nombre} for Pedido {self.pedido.id}"