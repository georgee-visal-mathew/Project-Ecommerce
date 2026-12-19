from django.db import models
from shop.models import Product
from django.contrib.auth.models import User

class Cart(models.Model):
    product=models.ForeignKey(Product,models.CASCADE)
    user=models.ForeignKey(User,models.CASCADE)
    quantity=models.IntegerField()
    date_added=models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.product.name

    def subtotal(self):
        return self.quantity*self.product.price

class Order(models.Model):
    PAYMENT_STATUSES = [
        ('pending', 'Awaiting payment'),
        ('paid', 'Paid'),
        ('superseded', 'Abandoned (customer checked out again)'),
    ]
    DELIVERY_STATUSES = [
        ('pending', 'To ship'),
        ('shipped', 'Shipped'),
        ('out_for_delivery', 'Out for delivery'),
        ('delivered', 'Delivered'),
        ('cancelled', 'Cancelled'),
    ]

    user=models.ForeignKey(User,models.CASCADE)
    product=models.ForeignKey(Product,models.CASCADE)
    no_of_items=models.IntegerField()
    # Price of one item when the order was placed, so later price changes don't rewrite old orders.
    unit_price=models.DecimalField(max_digits=10,decimal_places=2,null=True,blank=True)
    phone=models.BigIntegerField(default=0)
    address=models.TextField(default="")
    pincode=models.IntegerField()
    landmark=models.CharField(max_length=30,blank=True)
    ordered_date=models.DateTimeField(auto_now_add=True)
    order_id=models.CharField("Order reference",max_length=100,blank=True)
    payment_status=models.CharField(default="pending",max_length=30,choices=PAYMENT_STATUSES)
    delivery_status=models.CharField(default="pending",max_length=30,choices=DELIVERY_STATUSES)
    tracking_info=models.CharField(max_length=200,blank=True,
                                   help_text="Courier and tracking number, shown to the customer, e.g. "
                                             "\"Delhivery 1234567890\" or a tracking link.")
    status_updated=models.DateTimeField(null=True,blank=True)

    def __str__(self):
        return f"{self.order_id or 'order'}: {self.product.name} x {self.no_of_items}"

    def price_each(self):
        return self.unit_price if self.unit_price is not None else self.product.price

    def total(self):
        return self.price_each() * self.no_of_items

class Payment(models.Model):
    name=models.CharField(max_length=100)
    amount=models.IntegerField()
    order_id=models.CharField(max_length=100,blank=True)
    razorpay_payment_id=models.CharField(max_length=100,blank=True)
    paid=models.BooleanField(default=False)

    def __str__(self):
        return f"{self.order_id} ({self.name})"

    def amount_rupees(self):
        return self.amount / 100