# NewenFlow
Proyecto desarrollado como proyecto de título académico.

# Operacion, Autenticacion y Permisos

## Resumen de autenticacion

- Ruta inicial de la aplicacion: `/` (pantalla de login).
- Login explicito: `/login/`.
- Logout: `/logout/` por `POST`.
- Redireccion post-login:
  - Superuser -> AdminHub (`/admintool/`).
  - Usuario operativo activo -> UsersHub (`/home/`).
  - Cuenta sin vinculacion operativa activa -> se rechaza y vuelve al login.

## Vinculacion de credenciales

- El registro/edicion de trabajadores en AdminHub sincroniza `Usuario.auth_user`.
- Se crea o reutiliza cuenta Django Auth por correo.
- Activar/desactivar trabajador sincroniza `auth_user.is_active`.
- Login permite identificador por:
  - `username` de Django Auth,
  - correo,
  - nombre operativo (si existe coincidencia unica activa con `auth_user`).

## Politica de bypass DEV

- El bypass solo se activa cuando se cumplen ambas condiciones:
  - `DEBUG=True`
  - `USERHUB_DEV_BYPASS=True`
- Recomendacion productiva: mantener `USERHUB_DEV_BYPASS=False` fuera de desarrollo.

## Matriz funcional de roles (UsersHub)

- Vendedor:
  - Sala de Ventas: si
  - Bodegas: no
  - Pedidos: si (mis pedidos por defecto)
- Bodeguero:
  - Sala de Ventas: no
  - Bodegas: si (incluye ingresos, transferencias y registro de producto nuevo)
  - Pedidos: si (todos por defecto)
- Supervisor:
  - Sala de Ventas: si
  - Bodegas: si
  - Pedidos: si (todos por defecto)
- Admin (superuser): acceso total.

## Defaults de filtros

- Bodegas:
  - Filtro de stock por defecto: `Solo con stock`.
- Pedidos:
  - Alcance por defecto:
    - `Todos` para roles con alcance global (supervision/bodega/admin).
    - `Mis pedidos` para roles comerciales sin alcance global.
  - Para bodega, no se muestra la opcion `Mis pedidos` para evitar ambiguedad operativa.

## Comportamiento de stock en cero

- La vista puede mostrar combinaciones producto/bodega con `0` para visibilidad operativa.
- Esto no implica que exista un movimiento de ingreso en esa bodega.
- Si se requiere concentracion en stock disponible, usar filtro `Solo con stock`.

## Verificacion rapida recomendada

1. Login con admin, vendedor, bodeguero y supervisor.
2. Confirmar menu y rutas permitidas por rol.
3. Confirmar flujo de venta -> pedido -> gestion en bodega.
4. Confirmar creacion de producto nuevo desde Bodegas para rol bodeguero.
5. Ejecutar `manage.py test` y `manage.py check`.
