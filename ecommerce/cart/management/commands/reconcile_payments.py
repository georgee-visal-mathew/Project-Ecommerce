"""Ask Razorpay about recent unpaid orders and mark any that were actually paid.

    python manage.py reconcile_payments            # last 3 days
    python manage.py reconcile_payments --days 14

A safety net in case both the customer's return to the site and the webhook were
missed (for example, the webhook wasn't set up yet). Safe to run any time.
"""
from datetime import timedelta

from django.core.management import BaseCommand
from django.utils import timezone

from cart.models import Order, Payment
from cart.payments import razorpay_client, mark_order_paid


class Command(BaseCommand):
    help = "Mark recent orders as paid if Razorpay shows a captured payment for them."

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=3, help="How far back to look (default 3).")

    def handle(self, *args, **options):
        since = timezone.now() - timedelta(days=options['days'])
        order_ids = (Order.objects.filter(ordered_date__gte=since)
                     .exclude(payment_status="paid").values_list('order_id', flat=True).distinct())
        unpaid = Payment.objects.filter(order_id__in=list(order_ids), paid=False)

        client = razorpay_client()
        checked = fixed = failed = 0
        for payment in unpaid:
            checked += 1
            try:
                items = client.order.payments(payment.order_id).get('items', [])
            except Exception as e:
                failed += 1
                self.stderr.write(f"Could not check {payment.order_id}: {e}")
                continue
            captured = next((p for p in items if p.get('status') == 'captured'), None)
            if captured and mark_order_paid(payment.order_id, captured['id'], amount=captured.get('amount')):
                fixed += 1
                self.stdout.write(self.style.SUCCESS(f"Marked {payment.order_id} as paid ({captured['id']})."))

        self.stdout.write(f"Checked {checked} unpaid order(s): {fixed} were paid and are now fixed"
                          + (f", {failed} could not be checked." if failed else "."))
