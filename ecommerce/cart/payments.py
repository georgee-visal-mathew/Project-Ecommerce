"""Marking Razorpay orders as paid.

A payment can be confirmed three ways, and all of them end up here:
  1. the customer's browser returns to /cart/status after paying,
  2. Razorpay calls our webhook (/cart/razorpay/webhook), even if the customer
     closed the tab,
  3. the reconcile_payments command asks Razorpay about pending orders.
Whichever comes first does the work; the others find it already done.
"""
import logging

import razorpay
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.db.models.functions import Greatest

from cart.emails import send_order_emails
from cart.models import Cart, Order, Payment
from shop.models import Product

log = logging.getLogger(__name__)


def razorpay_client():
    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def mark_order_paid(razorpay_order_id, razorpay_payment_id, amount=None):
    """Record a confirmed payment. Safe to call more than once for the same order.

    Returns True if the order is (now) paid, False if we have no such order or the
    amount doesn't match what we asked for.
    """
    with transaction.atomic():
        payment = Payment.objects.select_for_update().filter(order_id=razorpay_order_id).first()
        if payment is None:
            log.error("Payment confirmed for unknown Razorpay order %s (payment %s)",
                      razorpay_order_id, razorpay_payment_id)
            return False
        if payment.paid:
            return True
        if amount is not None and int(amount) != payment.amount:
            log.error("Amount mismatch for order %s: expected %s paise, got %s",
                      razorpay_order_id, payment.amount, amount)
            return False

        payment.razorpay_payment_id = razorpay_payment_id
        payment.paid = True
        payment.save()

        orders = list(Order.objects.filter(order_id=razorpay_order_id))
        for o in orders:
            Product.objects.filter(id=o.product_id).update(stock=Greatest(F('stock') - o.no_of_items, 0))
        # Includes orders that had been superseded by a newer checkout: the customer paid for them.
        Order.objects.filter(order_id=razorpay_order_id).update(payment_status="paid")
        if orders:
            Cart.objects.filter(user=orders[0].user, product_id__in=[o.product_id for o in orders]).delete()
        # Only once the payment is safely saved; runs exactly once per order.
        transaction.on_commit(lambda: send_order_emails(razorpay_order_id))
    return True
