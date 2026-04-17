from django.contrib import admin
from .models import Rol, Usuario, Cliente, Bodega, Proveedor, Categoria, UnidadMedida, Producto, Stock, Entrada, Salida, Pedido, DetalleEntrada, DetalleSalida, DetallePedido

# -------- Entidades Principales --------
class RolAdmin(admin.ModelAdmin):
    list_display = ('id', 'nombre',)

class UsuarioAdmin(admin.ModelAdmin):
    list_display = ('id', 'nombre', 'email', 'run', 'password', 'activo', 'rol')
    
class ClienteAdmin(admin.ModelAdmin):
    list_display = ('id', 'run', 'nombre', 'contacto', 'telefono', 'email')
    
class BodegaAdmin(admin.ModelAdmin):
    list_display = ('id', 'nombre', 'ubicacion', 'tipo_bodega')

class ProveedorAdmin(admin.ModelAdmin):
    list_display = ('id', 'run', 'nombre', 'contacto', 'telefono', 'email')
    
class CategoriaAdmin(admin.ModelAdmin):
    list_display = ('id', 'nombre')
    
class UnidadMedidaAdmin(admin.ModelAdmin):
    list_display = ('id', 'nombre', 'abreviatura')

class ProductoAdmin(admin.ModelAdmin):
    list_display = ('id', 'sku', 'nombre', 'categoria', 'unidad_medida', 'costo_ref', 'precio_ref', 'activo')

class StockAdmin(admin.ModelAdmin):
    list_display = ('id', 'producto', 'bodega', 'cantidad')

# -------- Movimientos Operativos --------
class entradaAdmin(admin.ModelAdmin):
    list_display = ('id', 'fecha', 'proveedor', 'bodega_destino', 'recepcionado_por', 'tipo_documento', 'numero_documento')
    
class entradaDetalleAdmin(admin.ModelAdmin):
    list_display = ('id', 'entrada', 'producto', 'cantidad')
    
class salidaAdmin(admin.ModelAdmin):
    list_display = ('id', 'fecha', 'bodega_origen', 'tipo_destino', 'destino_id', 'despachado_por', 'motivo_salida')
    
class salidaDetalleAdmin(admin.ModelAdmin):
    list_display = ('id', 'salida', 'producto', 'cantidad')
    
class pedidoAdmin(admin.ModelAdmin):
    list_display = ('id', 'cliente', 'fecha', 'estado')
    
class pedidoDetalleAdmin(admin.ModelAdmin):
    list_display = ('id', 'pedido', 'producto', 'cantidad')

admin.site.register(Rol, RolAdmin)
admin.site.register(Usuario, UsuarioAdmin)
admin.site.register(Cliente, ClienteAdmin)
admin.site.register(Bodega, BodegaAdmin)
admin.site.register(Proveedor, ProveedorAdmin)
admin.site.register(Categoria, CategoriaAdmin)
admin.site.register(UnidadMedida, UnidadMedidaAdmin)
admin.site.register(Producto, ProductoAdmin)
admin.site.register(Stock, StockAdmin)

admin.site.register(Entrada, entradaAdmin)
admin.site.register(DetalleEntrada, entradaDetalleAdmin)
admin.site.register(Salida, salidaAdmin)
admin.site.register(DetalleSalida, salidaDetalleAdmin)
admin.site.register(Pedido, pedidoAdmin)
admin.site.register(DetallePedido, pedidoDetalleAdmin)