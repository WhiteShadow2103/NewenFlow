from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.forms import AuthenticationForm
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.auth_utils import build_userhub_access_context, get_logged_operational_user
from core.models import Usuario


def _compact_run_value(value):
	return ''.join(ch for ch in (value or '').strip().upper() if ch.isalnum())


def _resolve_auth_username(identifier):
	value = (identifier or '').strip()
	if not value:
		return '', ''

	AuthUser = get_user_model()

	user_by_username = AuthUser.objects.filter(username__iexact=value).first()
	if user_by_username:
		return user_by_username.username, ''

	user_by_email = AuthUser.objects.filter(email__iexact=value).first()
	if user_by_email:
		return user_by_email.username, ''

	compact_input_run = _compact_run_value(value)
	if compact_input_run:
		run_candidates = [
			item for item in Usuario.objects.select_related('auth_user').filter(activo=True, auth_user__isnull=False)
			if _compact_run_value(item.run) == compact_input_run and item.auth_user and item.auth_user.is_active
		]
		if len(run_candidates) == 1:
			return run_candidates[0].auth_user.username, ''

	candidates = list(
		Usuario.objects.select_related('auth_user')
		.filter(nombre__iexact=value, activo=True, auth_user__isnull=False)
	)
	if len(candidates) == 1 and candidates[0].auth_user and candidates[0].auth_user.is_active:
		return candidates[0].auth_user.username, ''

	if len(candidates) > 1:
		return value, 'Hay mas de un usuario con ese nombre. Ingresa tu correo, username o RUN para iniciar sesion.'

	return value, ''


def _default_post_login_redirect(request):
	if request.user.is_superuser:
		return redirect('admin_home')

	usuario_operativo = get_logged_operational_user(request)
	if not usuario_operativo:
		auth_logout(request)
		messages.error(
			request,
			'Tu cuenta autenticada no esta vinculada a un usuario operativo activo. Contacta al administrador.',
		)
		return redirect('app_login')

	access = build_userhub_access_context(request, setting_name='USERHUB_DEV_BYPASS')
	if access.get('can_view_dashboard') or access.get('can_view_bodegas') or access.get('can_view_sala_ventas') or access.get('can_view_pedidos'):
		return redirect('user_home')

	auth_logout(request)
	messages.error(
		request,
		'Tu cuenta no tiene permisos operativos asignados para usar la plataforma.',
	)
	return redirect('app_login')


def app_login(request):
	if request.user.is_authenticated:
		next_url = (request.GET.get('next') or '').strip()
		if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
			return redirect(next_url)
		return _default_post_login_redirect(request)

	login_data = request.POST.copy() if request.method == 'POST' else None
	identifier_error = ''
	if login_data is not None:
		resolved_username, identifier_error = _resolve_auth_username(login_data.get('username'))
		login_data['username'] = resolved_username

	form = AuthenticationForm(request, data=login_data)
	next_url = (request.POST.get('next') or request.GET.get('next') or '').strip()

	if request.method == 'POST' and identifier_error:
		form.add_error('username', identifier_error)

	if request.method == 'POST' and not identifier_error and form.is_valid():
		auth_login(request, form.get_user())

		if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
			return redirect(next_url)

		return _default_post_login_redirect(request)

	return render(request, 'auth/login.html', {
		'form': form,
		'next': next_url,
	})


@require_POST
def app_logout(request):
	if request.user.is_authenticated:
		auth_logout(request)
	messages.info(request, 'Sesion finalizada correctamente.')
	return redirect('app_login')
