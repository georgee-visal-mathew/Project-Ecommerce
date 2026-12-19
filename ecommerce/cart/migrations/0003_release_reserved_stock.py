# Until now, adding to the cart took items out of stock straight away. Stock is
# now only taken when an order is paid, so give back what carts were holding.
from django.db import migrations


def release(apps, schema_editor):
    Cart = apps.get_model('cart', 'Cart')
    for c in Cart.objects.select_related('product'):
        c.product.stock += c.quantity
        c.product.save(update_fields=['stock'])


def reserve(apps, schema_editor):
    Cart = apps.get_model('cart', 'Cart')
    for c in Cart.objects.select_related('product'):
        c.product.stock = max(c.product.stock - c.quantity, 0)
        c.product.save(update_fields=['stock'])


class Migration(migrations.Migration):
    dependencies = [
        ('cart', '0002_payment_order'),
        ('shop', '0003_alter_product_name'),
    ]

    operations = [migrations.RunPython(release, reserve)]
