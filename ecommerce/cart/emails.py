"""Emails sent when an order is paid: a confirmation to the customer and an alert to the shop.

Sending never affects the payment itself: failures are logged (see the server log)
and the order stays paid.
"""
import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse

from cart.models import Order, Payment

log = logging.getLogger(__name__)


def _context(razorpay_order_id):
    orders = list(Order.objects.filter(order_id=razorpay_order_id).select_related('product', 'user'))
    if not orders:
        return None
    first = orders[0]
    user = first.user
    payment = Payment.objects.filter(order_id=razorpay_order_id).first()
    site = settings.SITE_URL
    return {
        'shop': settings.SHOP,
        'orders': orders,
        'total': sum(o.total() for o in orders),
        'order_ref': razorpay_order_id,
        'payment_id': payment.razorpay_payment_id if payment else '',
        'order_date': first.ordered_date,
        'customer_name': user.get_full_name() or user.username,
        'customer_username': user.username,
        'customer_email': user.email,
        'address': {'address': first.address, 'pincode': first.pincode,
                    'landmark': first.landmark, 'phone': first.phone},
        'orders_url': f"{site}{reverse('cart:orderview')}" if site else '',
        'admin_url': f"{site}{reverse('admin:cart_order_changelist')}" if site else '',
    }


def send_order_emails(razorpay_order_id):
    try:
        ctx = _context(razorpay_order_id)
    except Exception:
        log.exception("Could not prepare emails for order %s", razorpay_order_id)
        return
    if ctx is None:
        return
    shop_name = settings.SHOP['name']

    if ctx['customer_email']:
        try:
            msg = EmailMultiAlternatives(
                subject=f"Your {shop_name} order is confirmed ({ctx['order_ref']})",
                body=render_to_string('emails/order_confirmation.txt', ctx),
                to=[ctx['customer_email']],
                reply_to=[settings.SHOP['email']] if settings.SHOP['email'] else None,
            )
            msg.attach_alternative(render_to_string('emails/order_confirmation.html', ctx), 'text/html')
            msg.send()
        except Exception:
            log.exception("Could not send confirmation email for order %s", razorpay_order_id)

    if settings.SHOP_ORDER_ALERT_EMAIL:
        try:
            EmailMultiAlternatives(
                subject=f"New order: ₹{ctx['total']} from {ctx['customer_name']} ({ctx['order_ref']})",
                body=render_to_string('emails/new_order_alert.txt', ctx),
                to=[settings.SHOP_ORDER_ALERT_EMAIL],
                reply_to=[ctx['customer_email']] if ctx['customer_email'] else None,
            ).send()
        except Exception:
            log.exception("Could not send new-order alert for order %s", razorpay_order_id)
