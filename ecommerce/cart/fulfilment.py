"""Changing an order's delivery status (shipped, delivered, cancelled...).

Used by the admin's bulk actions and its order edit page, so the rules are the same
everywhere:
  * only paid orders can be shipped, delivered or cancelled;
  * cancelling puts the items back in stock (and un-cancelling takes them again);
  * the customer gets one email per checkout for each change.
"""
import logging
from collections import defaultdict

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.db.models import F
from django.db.models.functions import Greatest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from cart.models import Order
from shop.models import Product

log = logging.getLogger(__name__)

STATUS_LABELS = dict(Order.DELIVERY_STATUSES)

# What the customer is told for each status. Statuses not listed send no email.
STATUS_MESSAGES = {
    'shipped': ("Your order is on its way",
                "Good news: your order has been shipped."),
    'out_for_delivery': ("Your order is out for delivery",
                         "Your order is out for delivery and should reach you today."),
    'delivered': ("Your order has been delivered",
                  "Your order has been delivered. We hope you enjoy it!"),
    'cancelled': ("Your order has been cancelled",
                  "Your order has been cancelled. If you paid for it, your refund goes back to "
                  "your original payment method, usually within {refund_days} of being processed."),
}


def update_delivery_status(orders, new_status, tracking_info=None, notify=True):
    """Set the delivery status of the given orders.

    `orders` is an Order queryset or list. Returns (changed, skipped_unpaid).
    """
    if new_status not in STATUS_LABELS:
        raise ValueError(f"Unknown delivery status: {new_status}")
    changed_by_checkout = defaultdict(list)
    skipped = 0
    with transaction.atomic():
        ids = [o.pk for o in orders]
        for order in Order.objects.select_for_update().filter(pk__in=ids).select_related('product', 'user'):
            if order.payment_status != 'paid':
                skipped += 1
                continue
            old = order.delivery_status
            tracking_changed = tracking_info is not None and tracking_info != order.tracking_info
            if old == new_status and not tracking_changed:
                continue
            if new_status == 'cancelled' and old != 'cancelled':
                Product.objects.filter(id=order.product_id).update(stock=F('stock') + order.no_of_items)
            elif old == 'cancelled' and new_status != 'cancelled':
                Product.objects.filter(id=order.product_id).update(
                    stock=Greatest(F('stock') - order.no_of_items, 0))
            order.delivery_status = new_status
            if tracking_info is not None:
                order.tracking_info = tracking_info
            order.status_updated = timezone.now()
            order.save(update_fields=['delivery_status', 'tracking_info', 'status_updated'])
            if old != new_status:
                changed_by_checkout[order.order_id].append(order)

        if notify:
            for checkout_ref, changed in changed_by_checkout.items():
                transaction.on_commit(lambda ref=checkout_ref, items=changed: send_status_email(ref, items))
    return sum(len(v) for v in changed_by_checkout.values()), skipped


def send_status_email(checkout_ref, orders):
    status = orders[0].delivery_status
    if status not in STATUS_MESSAGES:
        return
    user = orders[0].user
    if not user.email:
        return
    shop = settings.SHOP
    subject, message = STATUS_MESSAGES[status]
    site = settings.SITE_URL
    ctx = {
        'shop': shop,
        'customer_name': user.get_full_name() or user.username,
        'message': message.format(refund_days=shop['refund_days']),
        'status_label': STATUS_LABELS[status],
        'status': status,
        'orders': orders,
        'order_ref': checkout_ref,
        'tracking_info': next((o.tracking_info for o in orders if o.tracking_info), ''),
        'orders_url': f"{site}{reverse('cart:orderview')}" if site else '',
    }
    try:
        msg = EmailMultiAlternatives(
            subject=f"{subject} ({checkout_ref})",
            body=render_to_string('emails/order_status.txt', ctx),
            to=[user.email],
            reply_to=[shop['email']] if shop['email'] else None,
        )
        msg.attach_alternative(render_to_string('emails/order_status.html', ctx), 'text/html')
        msg.send()
    except Exception:
        log.exception("Could not send %s email for order %s", status, checkout_ref)
