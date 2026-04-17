from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Rol, Usuario


class AppAuthFlowTests(TestCase):
	def setUp(self):
		auth_user_model = get_user_model()

		self.superuser = auth_user_model.objects.create_superuser(
			username='root_admin',
			email='root_admin@example.com',
			password='AdminPass123!',
		)

		self.operational_auth_user = auth_user_model.objects.create_user(
			username='vendedor_login',
			email='vendedor_login@example.com',
			password='UserPass123!',
		)
		rol = Rol.objects.create(nombre='Vendedor')
		Usuario.objects.create(
			nombre='Jaime',
			email='vendedor_login@example.com',
			run='10.100.200-3',
			password='pbkdf2_sha256$260000$abc$hash',
			activo=True,
			rol=rol,
			auth_user=self.operational_auth_user,
		)

		self.unlinked_auth_user = auth_user_model.objects.create_user(
			username='sin_vinculo',
			email='sin_vinculo@example.com',
			password='UserPass123!',
		)

	def test_login_superuser_redirects_adminhub(self):
		response = self.client.post(reverse('app_login'), {
			'username': 'root_admin',
			'password': 'AdminPass123!',
		})

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, reverse('admin_home'))

	def test_root_route_renders_login_for_anonymous(self):
		response = self.client.get('/')

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Iniciar sesion')

	def test_login_operational_user_redirects_userhub(self):
		response = self.client.post(reverse('app_login'), {
			'username': 'vendedor_login',
			'password': 'UserPass123!',
		})

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, reverse('user_home'))

	def test_login_with_operational_name_redirects_userhub(self):
		response = self.client.post(reverse('app_login'), {
			'username': 'jaime',
			'password': 'UserPass123!',
		})

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, reverse('user_home'))

	def test_login_honors_safe_next_url(self):
		response = self.client.post(f"{reverse('app_login')}?next=/Pedidos/", {
			'username': 'vendedor_login',
			'password': 'UserPass123!',
		})

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, '/Pedidos/')

	def test_login_rejects_unsafe_next_url(self):
		response = self.client.post(f"{reverse('app_login')}?next=https://evil.example/phish", {
			'username': 'vendedor_login',
			'password': 'UserPass123!',
		})

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, reverse('user_home'))

	def test_login_user_without_operational_link_is_rejected(self):
		response = self.client.post(reverse('app_login'), {
			'username': 'sin_vinculo',
			'password': 'UserPass123!',
		})

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, reverse('app_login'))
		self.assertFalse('_auth_user_id' in self.client.session)

	def test_userhub_requires_login_when_bypass_disabled(self):
		response = self.client.get(reverse('user_home'))

		self.assertEqual(response.status_code, 302)
		self.assertTrue(response.url.startswith(f"{reverse('app_login')}?next="))

	@override_settings(DEBUG=True, USERHUB_DEV_BYPASS=True)
	def test_userhub_allows_anon_when_bypass_enabled(self):
		response = self.client.get(reverse('user_home'))

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Bypass DEV')

	def test_logout_redirects_login(self):
		self.client.force_login(self.operational_auth_user)
		response = self.client.post(reverse('app_logout'))

		self.assertEqual(response.status_code, 302)
		self.assertEqual(response.url, reverse('app_login'))

	def test_logout_get_is_not_allowed(self):
		self.client.force_login(self.operational_auth_user)
		response = self.client.get(reverse('app_logout'))

		self.assertEqual(response.status_code, 405)
