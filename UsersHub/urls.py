from django.contrib import admin
from django.urls import path
from UsersHub import views

urlpatterns = [
    path('home/', views.home_view, name='user_home'),
    path('Dash/', views.dashboard_view, name='user_dashboard'),
    path('Bodegas/', views.bodegas_view, name='user_bodegas'),
    path('Ventas/', views.sala_ventas_view, name='user_sala_ventas'),
    path('Clientes/crear-rapido/', views.crear_cliente_rapido_view, name='user_crear_cliente_rapido'),
    path('Pedidos/', views.pedidos_view, name='user_pedidos'),
]