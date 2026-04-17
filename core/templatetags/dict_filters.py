from django import template
register = template.Library()

@register.filter(name='get_stock')
def get_stock(dict_obj, producto_id, bodega_id):
    try:
        return dict_obj.get((producto_id, bodega_id), 0)
    except Exception:
        return 0


@register.filter(name='format_phone')
def format_phone(value):
    raw = str(value or '').strip()
    if not raw:
        return ''

    digits = ''.join(ch for ch in raw if ch.isdigit())
    if digits.startswith('56'):
        digits = digits[2:]
    if digits.startswith('9'):
        digits = digits[1:]

    local = digits[:8]
    if not local:
        return raw

    chunk_a = local[:4]
    chunk_b = local[4:8]

    formatted = '+56 9'
    if chunk_a:
        formatted += f' {chunk_a}'
    if chunk_b:
        formatted += f' {chunk_b}'
    return formatted
