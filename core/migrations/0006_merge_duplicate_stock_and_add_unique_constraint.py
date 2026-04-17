from django.db import migrations, models


def merge_duplicate_stock(apps, schema_editor):
    Stock = apps.get_model('core', 'Stock')

    grouped = {}
    for stock in Stock.objects.all().order_by('id'):
        key = (stock.producto_id, stock.bodega_id)
        grouped.setdefault(key, []).append(stock)

    for (_, _), records in grouped.items():
        if len(records) <= 1:
            continue

        keeper = records[0]
        total = 0
        for item in records:
            total += item.cantidad or 0

        keeper.cantidad = total
        keeper.save(update_fields=['cantidad'])

        for duplicate in records[1:]:
            duplicate.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0005_usuario_password'),
    ]

    operations = [
        migrations.RunPython(merge_duplicate_stock, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='stock',
            constraint=models.UniqueConstraint(
                fields=('producto', 'bodega'),
                name='unique_stock_producto_bodega',
            ),
        ),
    ]
