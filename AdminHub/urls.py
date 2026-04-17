from django.contrib import admin
from django.urls import path
import AdminHub.views as AdminHub

urlpatterns = [
    path('', AdminHub.admin_home, name='admin_home'),
    path('dashboard/', AdminHub.admin_dashboard, name='admin_dashboard'),
    path('dashboard/metrics/', AdminHub.admin_dashboard_metrics, name='admin_dashboard_metrics'),
    path('bodegas/', AdminHub.admin_bodegas, name='admin_bodegas'),
    path('bodegas/ajax/', AdminHub.admin_bodegas_ajax, name='admin_bodegas_ajax'),
    path('sala-ventas/', AdminHub.admin_sala_ventas, name='admin_sala_ventas'),
    path('pedidos/', AdminHub.admin_pedidos, name='admin_pedidos'),
    path('clientes/', AdminHub.admin_clientes, name='admin_clientes'),
    path('clientes/crear-rapido/', AdminHub.admin_crear_cliente_rapido, name='admin_crear_cliente_rapido'),
    path('clientes/editar/<int:cliente_id>/', AdminHub.editar_cliente, name='admin_editar_cliente'),
    path('clientes/eliminar/<int:cliente_id>/', AdminHub.eliminar_cliente, name='admin_eliminar_cliente'),
    path('trabajadores/', AdminHub.admin_trabajadores, name='admin_trabajadores'),
    path('trabajadores/editar/<int:trabajador_id>/', AdminHub.editar_trabajador, name='admin_editar_trabajador'),
    path('trabajadores/eliminar/<int:trabajador_id>/', AdminHub.eliminar_trabajador, name='admin_eliminar_trabajador'),
    path('trabajadores/estado/<int:trabajador_id>/', AdminHub.cambiar_estado_trabajador, name='admin_cambiar_estado_trabajador'),
    path('bodegas/editar/<int:bodega_id>/', AdminHub.editar_bodega, name='admin_editar_bodega'),
    path('bodegas/eliminar/<int:bodega_id>/', AdminHub.eliminar_bodega, name='admin_eliminar_bodega'),
    path('roles/crear/', AdminHub.admin_crear_rol, name='admin_crear_rol'),
    path('roles/permisos/<int:rol_id>/', AdminHub.admin_actualizar_permisos_rol, name='admin_actualizar_permisos_rol'),
    path('roles/eliminar/<int:rol_id>/', AdminHub.admin_eliminar_rol, name='admin_eliminar_rol'),
    path('bodegas/crear/', AdminHub.admin_crear_bodega, name='admin_crear_bodega'),
]