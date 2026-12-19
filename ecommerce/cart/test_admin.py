from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from cart.models import Order, Payment
from shop.models import Categories, Product

SHOP = {**settings.SHOP, 'name': 'ShOpkart', 'email': 'help@test-traders.example'}


@override_settings(SHOP=SHOP, SITE_URL='https://shop.example.com')
class OrderAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('boss', 'boss@example.com', 'pw-boss-123!')
        self.buyer = User.objects.create_user('buyer', 'buyer@example.com', 'pw-buyer-123!', first_name='Asha')
        cat = Categories.objects.create(name='Phones', offprice='10%')
        self.phone = Product.objects.create(name='Phone', price=100, stock=5, category=cat)
        self.case = Product.objects.create(name='Case', price=10, stock=2, category=cat)
        Payment.objects.create(name='buyer', amount=21000, order_id='order_A', paid=True)
        base = dict(user=self.buyer, phone=9876543210, address='12 Main Street', pincode=682001, landmark='')
        self.o1 = Order.objects.create(product=self.phone, no_of_items=2, unit_price=100, order_id='order_A',
                                       payment_status='paid', **base)
        self.o2 = Order.objects.create(product=self.case, no_of_items=1, unit_price=10, order_id='order_A',
                                       payment_status='paid', **base)
        self.unpaid = Order.objects.create(product=self.phone, no_of_items=1, unit_price=100, order_id='order_B',
                                           payment_status='superseded', **base)
        self.client.force_login(self.admin)
        self.url = reverse('admin:cart_order_changelist')

    def act(self, action, orders, url=None, **extra):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(url or self.url, {'action': action,
                                                      '_selected_action': [o.pk for o in orders], **extra})

    def status(self, o):
        return Order.objects.get(pk=o.pk).delivery_status

    def stock(self, p):
        return Product.objects.get(pk=p.pk).stock

    def test_list_shows_paid_orders_by_default(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'order_A')
        self.assertNotContains(resp, 'order_B')
        self.assertContains(self.client.get(self.url + '?payment=all'), 'order_B')

    def test_search_and_filters_work(self):
        self.assertContains(self.client.get(self.url + '?q=9876543210'), 'order_A')
        self.assertContains(self.client.get(self.url + '?delivery=pending'), 'order_A')
        self.assertNotContains(self.client.get(self.url + '?delivery=delivered'), 'order_A')

    def test_mark_shipped_emails_once_per_checkout(self):
        self.act('mark_shipped', [self.o1, self.o2])
        self.assertEqual(self.status(self.o1), 'shipped')
        self.assertEqual(self.status(self.o2), 'shipped')
        self.assertIsNotNone(Order.objects.get(pk=self.o1.pk).status_updated)
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, ['buyer@example.com'])
        self.assertIn('on its way', email.subject)
        self.assertIn('Phone x 2', email.body)
        self.assertIn('Case x 1', email.body)
        # doing it again changes nothing and sends nothing
        self.act('mark_shipped', [self.o1, self.o2])
        self.assertEqual(len(mail.outbox), 1)

    def test_unpaid_orders_are_skipped(self):
        resp = self.act('mark_shipped', [self.unpaid], url=self.url + '?payment=all')
        self.assertEqual(self.status(self.unpaid), 'pending')
        self.assertEqual(mail.outbox, [])
        self.assertContains(self.client.get(self.url), 'unpaid order item(s) skipped')

    def test_cancel_asks_first_then_restocks_and_emails(self):
        resp = self.act('mark_cancelled', [self.o1])
        self.assertContains(resp, 'Yes, cancel them')
        self.assertContains(resp, 'does not refund the money')
        self.assertEqual(self.status(self.o1), 'pending')

        self.act('mark_cancelled', [self.o1], confirm='yes')
        self.assertEqual(self.status(self.o1), 'cancelled')
        self.assertEqual(self.stock(self.phone), 7)  # 5 + 2 back
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('cancelled', mail.outbox[0].subject)
        self.assertIn('refund', mail.outbox[0].body)

        # cancelling again doesn't add stock twice
        self.act('mark_cancelled', [self.o1], confirm='yes')
        self.assertEqual(self.stock(self.phone), 7)

    def edit(self, order, **changes):
        data = {'delivery_status': order.delivery_status, 'tracking_info': order.tracking_info,
                'phone': order.phone, 'address': order.address, 'pincode': order.pincode,
                'landmark': order.landmark, **changes}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('admin:cart_order_change', args=[order.pk]), data)

    def test_edit_page_sets_status_and_tracking(self):
        resp = self.edit(self.o1, delivery_status='shipped', tracking_info='Delhivery 1234567890')
        self.assertEqual(resp.status_code, 302)
        o = Order.objects.get(pk=self.o1.pk)
        self.assertEqual((o.delivery_status, o.tracking_info), ('shipped', 'Delhivery 1234567890'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Delhivery 1234567890', mail.outbox[0].body)

    def test_editing_only_tracking_or_address_sends_no_email(self):
        self.edit(self.o1, tracking_info='DTDC 555')
        self.edit(Order.objects.get(pk=self.o1.pk), address='14 Main Street')
        o = Order.objects.get(pk=self.o1.pk)
        self.assertEqual((o.tracking_info, o.address), ('DTDC 555', '14 Main Street'))
        self.assertEqual(mail.outbox, [])

    def test_uncancelling_takes_stock_again(self):
        self.act('mark_cancelled', [self.o1], confirm='yes')
        self.edit(Order.objects.get(pk=self.o1.pk), delivery_status='pending')
        self.assertEqual(self.stock(self.phone), 5)

    def test_orders_cannot_be_added_by_hand(self):
        self.assertEqual(self.client.get(reverse('admin:cart_order_add')).status_code, 403)

    def test_csv_export(self):
        resp = self.act('export_csv', [self.o1, self.o2])
        self.assertEqual(resp['Content-Type'], 'text/csv; charset=utf-8')
        body = resp.content.decode('utf-8-sig')
        self.assertIn('Order reference,Date,Customer', body)
        self.assertIn('order_A', body)
        self.assertIn('12 Main Street', body)
        self.assertEqual(body.count('\n'), 3)  # header + 2 rows

    def test_admin_home_shows_todo(self):
        resp = self.client.get(reverse('admin:index'))
        self.assertContains(resp, 'Orders to ship')
        self.assertEqual(resp.context['shop_todo']['to_ship'], 2)

    def test_product_admin_pages(self):
        url = reverse('admin:shop_product_changelist')
        self.assertContains(self.client.get(url + '?stock=low'), 'Case')  # stock 2
        self.assertNotContains(self.client.get(url + '?stock=ok'), 'Case')
        self.assertNotContains(self.client.get(url + '?stock=out'), 'Case')
        self.assertEqual(self.client.get(reverse('admin:shop_categories_changelist')).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:cart_payment_changelist')).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:cart_cart_changelist')).status_code, 200)

    def test_customer_sees_status_and_tracking(self):
        self.edit(self.o1, delivery_status='shipped', tracking_info='Delhivery 1234567890')
        self.client.force_login(self.buyer)
        resp = self.client.get(reverse('cart:orderview'))
        self.assertContains(resp, 'Shipped')
        self.assertContains(resp, 'Delhivery 1234567890')
        self.assertContains(resp, 'Preparing for dispatch')  # the case hasn't shipped

    def test_non_staff_cannot_open_admin(self):
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.get(self.url).status_code, 302)
