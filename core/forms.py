from django import forms
from .models import Bodega, Cliente, Usuario, Producto, Stock


def _normalize_run_value(value):
    raw = (value or '').strip().upper()
    compact = ''.join(ch for ch in raw if ch.isalnum())
    if len(compact) < 2:
        return '', ''
    body = compact[:-1]
    dv = compact[-1]
    return body, dv


def _compact_run_value(value):
    return ''.join(ch for ch in (value or '').strip().upper() if ch.isalnum())


def _is_valid_run_dv(body, dv):
    if not body.isdigit():
        return False
    if dv not in '0123456789K':
        return False

    reversed_digits = map(int, reversed(body))
    factors = [2, 3, 4, 5, 6, 7]
    total = 0
    idx = 0
    for digit in reversed_digits:
        total += digit * factors[idx % len(factors)]
        idx += 1

    remainder = 11 - (total % 11)
    if remainder == 11:
        expected_dv = '0'
    elif remainder == 10:
        expected_dv = 'K'
    else:
        expected_dv = str(remainder)
    return dv == expected_dv


def _format_run(body, dv):
    reversed_body = body[::-1]
    chunks = [reversed_body[i:i + 3] for i in range(0, len(reversed_body), 3)]
    formatted_body = '.'.join(chunk[::-1] for chunk in chunks[::-1])
    return f'{formatted_body}-{dv}'


class BodegaForm(forms.ModelForm):
    class Meta:
        model = Bodega
        fields = ['nombre', 'ubicacion', 'tipo_bodega']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['nombre'].label = 'Nombre'
        self.fields['ubicacion'].label = 'Ubicacion'
        self.fields['tipo_bodega'].label = 'Tipo de bodega'

        for field_name, field in self.fields.items():
            css_class = field.widget.attrs.get('class', '').strip()
            field.widget.attrs['class'] = f'{css_class} form-control'.strip()
            if self.is_bound and field_name in self.errors:
                field.widget.attrs['class'] = f"{field.widget.attrs.get('class', '').strip()} is-invalid".strip()

class TrabajadorForm(forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput, required=False)

    class Meta:
        model = Usuario
        fields = ['nombre', 'email', 'run', 'password', 'activo', 'rol']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        field_labels = {
            'nombre': 'Nombre',
            'email': 'Correo electronico',
            'run': 'RUN',
            'password': 'Contrasena',
            'activo': 'Activo',
            'rol': 'Rol',
        }
        for field_name, label in field_labels.items():
            self.fields[field_name].label = label

        # Homogeneiza estilos para Bootstrap y marca visualmente campos invalidos.
        for field_name, field in self.fields.items():
            base_class = 'form-check-input' if isinstance(field.widget, forms.CheckboxInput) else 'form-control'
            if isinstance(field.widget, forms.Select):
                base_class = 'form-select'
            css_class = field.widget.attrs.get('class', '').strip()
            field.widget.attrs['class'] = f'{css_class} {base_class}'.strip()

            if self.is_bound and field_name in self.errors:
                field.widget.attrs['class'] = f"{field.widget.attrs.get('class', '').strip()} is-invalid".strip()

        self.fields['password'].help_text = 'Minimo 8 caracteres.'
        self.fields['run'].widget.attrs.update({
            'placeholder': '12.345.678-5 o 9.877.632-K',
            'maxlength': '12',
            'autocomplete': 'off',
        })

        # En creacion exigimos password; en edicion es opcional para no forzar cambio.
        if not self.instance or not self.instance.pk:
            self.fields['password'].required = True

    def clean_password(self):
        password = (self.cleaned_data.get('password') or '').strip()
        if self.instance and self.instance.pk and not password:
            return ''
        if len(password) < 8:
            raise forms.ValidationError('La contraseña debe tener al menos 8 caracteres.')
        return password

    def clean_run(self):
        run_input = self.cleaned_data.get('run')

        # Permite editar otros campos de trabajadores legacy con RUN invalido
        # siempre que el RUN no haya cambiado.
        if self.instance and self.instance.pk:
            submitted_compact = _compact_run_value(run_input)
            current_compact = _compact_run_value(self.instance.run)
            if submitted_compact and submitted_compact == current_compact:
                return self.instance.run

        body, dv = _normalize_run_value(run_input)

        if not body or not dv:
            raise forms.ValidationError('Ingresa un RUN valido.')

        if len(body) not in (7, 8):
            raise forms.ValidationError('El RUN debe tener 7 u 8 digitos antes del guion.')

        if not _is_valid_run_dv(body, dv):
            raise forms.ValidationError('El RUN ingresado no es valido.')

        return _format_run(body, dv)


class ClienteForm(forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ['run', 'nombre', 'contacto', 'telefono', 'email']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field_labels = {
            'run': 'RUN',
            'nombre': 'Nombre',
            'contacto': 'Contacto',
            'telefono': 'Telefono',
            'email': 'Correo electronico',
        }
        for field_name, label in field_labels.items():
            self.fields[field_name].label = label

        for field_name, field in self.fields.items():
            css_class = field.widget.attrs.get('class', '').strip()
            field.widget.attrs['class'] = f'{css_class} form-control'.strip()
            if self.is_bound and field_name in self.errors:
                field.widget.attrs['class'] = f"{field.widget.attrs.get('class', '').strip()} is-invalid".strip()

class ProductoForm(forms.ModelForm):
    class Meta:
        model = Producto
        fields = ['sku', 'nombre', 'categoria', 'unidad_medida', 'costo_ref', 'precio_ref', 'activo']

class StockForm(forms.ModelForm):
    class Meta:
        model = Stock
        fields = ['bodega', 'producto', 'cantidad']

# Comentario: Para registrar el usuario que realiza la acción, puedes agregar un campo oculto o usar request.user en la vista cuando implementes auth.
