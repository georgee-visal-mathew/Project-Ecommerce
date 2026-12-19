import hashlib
import hmac
import json
from io import StringIO
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.management import call_command

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from cart.models import Cart, Order, Payment
from shop.models import Categories, Product

TEST_KEY_ID = 'rzp_test_dummy'
TEST_SECRET = 'dummy_secret'


def sign(order_id, payment_id, secret=TEST_SECRET):
    msg = f'{order_id}|{payment_id}'.encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


@override_settings(RAZORPAY_KEY_ID=TEST_KEY_ID, RAZORPAY_KEY_SECRET=TEST_SECRET)
class PaymentSecurityTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('boss', 'boss@example.com', 'pw-boss-123!')
        self.buyer = User.objects.create_user('buyer', 'buyer@example.com', 'pw-buyer-123!')
        cat = Categories.objects.create(name='Phones', offprice='10%')
        self.product = Product.objects.create(name='Phone', price=100, stock=5, category=cat)
        Cart.objects.create(user=self.buyer, product=self.product, quantity=2)
        Payment.objects.create(name='buyer', amount=20000, order_id='order_123')
        Order.objects.create(user=self.buyer, product=self.product, no_of_items=2,
                             pincode=123456, landmark='x', order_id='order_123')

    def assertNotLoggedIn(self):
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_old_login_by_username_url_is_gone(self):
        resp = self.client.get('/cart/status/boss')
        self.assertEqual(resp.status_code, 404)
        self.assertNotLoggedIn()

    def test_get_status_does_not_log_in(self):
        resp = self.client.get(reverse('cart:status'))
        self.assertRedirects(resp, reverse('shop:category'), fetch_redirect_response=False)
        self.assertNotLoggedIn()

    def test_forged_signature_is_rejected(self):
        resp = self.client.post(reverse('cart:status'), {
            'razorpay_order_id': 'order_123',
            'razorpay_payment_id': 'pay_1',
            'razorpay_signature': sign('order_123', 'pay_1', secret='wrong'),
        })
        self.assertFalse(resp.context['status'])
        self.assertFalse(Payment.objects.get(order_id='order_123').paid)
        self.assertEqual(Order.objects.get(order_id='order_123').payment_status, 'pending')
        self.assertTrue(Cart.objects.filter(user=self.buyer).exists())
        self.assertNotLoggedIn()

    def test_missing_fields_are_rejected(self):
        resp = self.client.post(reverse('cart:status'), {})
        self.assertFalse(resp.context['status'])

    def test_valid_payment_marks_order_paid_without_logging_in(self):
        resp = self.client.post(reverse('cart:status'), {
            'razorpay_order_id': 'order_123',
            'razorpay_payment_id': 'pay_1',
            'razorpay_signature': sign('order_123', 'pay_1'),
        })
        self.assertTrue(resp.context['status'])
        payment = Payment.objects.get(order_id='order_123')
        self.assertTrue(payment.paid)
        self.assertEqual(payment.razorpay_payment_id, 'pay_1')
        self.assertEqual(Order.objects.get(order_id='order_123').payment_status, 'paid')
        self.assertFalse(Cart.objects.filter(user=self.buyer).exists())
        self.assertEqual(Product.objects.get(id=self.product.id).stock, 3)  # 5 - 2 paid for
        self.assertNotLoggedIn()

    def test_same_payment_posted_twice_takes_stock_once(self):
        data = {'razorpay_order_id': 'order_123', 'razorpay_payment_id': 'pay_1',
                'razorpay_signature': sign('order_123', 'pay_1')}
        self.client.post(reverse('cart:status'), data)
        resp = self.client.post(reverse('cart:status'), data)
        self.assertTrue(resp.context['status'])
        self.assertEqual(Product.objects.get(id=self.product.id).stock, 3)

    def test_payment_page_uses_configured_key_and_relative_url(self):
        self.client.force_login(self.buyer)
        fake_order = {'id': 'order_new', 'status': 'created', 'amount': 20000, 'currency': 'INR'}
        with mock.patch('razorpay.resources.Order.create', return_value=fake_order) as create:
            resp = self.client.post(reverse('cart:placeorder'),
                                    {'ph': '9999999999', 'a': 'Street', 'pin': '123456', 'lm': 'Park'})
        create.assert_called_once()
        html = resp.content.decode()
        self.assertIn(f'data-key="{TEST_KEY_ID}"', html)
        self.assertIn('action="/cart/status"', html)
        self.assertNotIn('127.0.0.1', html)
        self.assertIn('data-prefill.email="buyer@example.com"', html)


FAKE_ORDER = {'status': 'created', 'amount': 20000, 'currency': 'INR'}
GOOD_ADDRESS = {'ph': '9876543210', 'a': '12 Main Street', 'pin': '682001', 'lm': 'Near park'}


@override_settings(RAZORPAY_KEY_ID=TEST_KEY_ID, RAZORPAY_KEY_SECRET=TEST_SECRET)
class CartAndCheckoutTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('buyer', 'buyer@example.com', 'pw-buyer-123!')
        cat = Categories.objects.create(name='Phones', offprice='10%')
        self.product = Product.objects.create(name='Phone', price=100, stock=2, category=cat)

    def login(self):
        self.client.force_login(self.user)

    def stock(self):
        return Product.objects.get(id=self.product.id).stock

    def test_logged_out_cart_actions_go_to_login_not_crash(self):
        for name in ('cart:cartminus', 'cart:carttrash', 'cart:add_to_cart'):
            resp = self.client.get(reverse(name, args=[self.product.id]))
            self.assertEqual(resp.status_code, 302, name)
            self.assertIn(reverse('shop:userlogin'), resp['Location'])
        resp = self.client.get(reverse('cart:placeorder'))
        self.assertIn(reverse('shop:userlogin'), resp['Location'])

    def test_missing_product_is_404(self):
        self.login()
        self.assertEqual(self.client.get(reverse('cart:add_to_cart', args=[999])).status_code, 404)
        self.assertEqual(self.client.get(reverse('cart:cartminus', args=[999])).status_code, 302)

    def test_adding_to_cart_does_not_take_stock_and_is_capped(self):
        self.login()
        for _ in range(4):
            self.client.get(reverse('cart:add_to_cart', args=[self.product.id]))
        self.assertEqual(Cart.objects.get(user=self.user).quantity, 2)
        self.assertEqual(self.stock(), 2)
        self.client.get(reverse('cart:carttrash', args=[self.product.id]))
        self.assertEqual(self.stock(), 2)

    def test_empty_cart_checkout_redirects(self):
        self.login()
        resp = self.client.post(reverse('cart:placeorder'), GOOD_ADDRESS)
        self.assertRedirects(resp, reverse('cart:cartview'))

    def test_bad_address_is_rejected_and_kept(self):
        self.login()
        Cart.objects.create(user=self.user, product=self.product, quantity=1)
        with mock.patch('razorpay.resources.Order.create') as create:
            resp = self.client.post(reverse('cart:placeorder'), {'ph': '123', 'a': 'Somewhere', 'pin': '', 'lm': ''})
        create.assert_not_called()
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'valid 10-digit')
        self.assertContains(resp, 'Somewhere')
        self.assertFalse(Order.objects.exists())

    def test_cart_over_stock_cannot_check_out(self):
        self.login()
        Cart.objects.create(user=self.user, product=self.product, quantity=3)
        resp = self.client.post(reverse('cart:placeorder'), GOOD_ADDRESS)
        self.assertRedirects(resp, reverse('cart:cartview'))

    def test_repeated_checkout_does_not_duplicate_orders(self):
        self.login()
        Cart.objects.create(user=self.user, product=self.product, quantity=1)
        for n in (1, 2, 3):
            with mock.patch('razorpay.resources.Order.create', return_value={**FAKE_ORDER, 'id': f'order_{n}'}):
                self.client.post(reverse('cart:placeorder'), GOOD_ADDRESS)
        pending = Order.objects.filter(payment_status='pending')
        self.assertEqual(list(pending.values_list('order_id', flat=True)), ['order_3'])
        self.assertEqual(Order.objects.filter(payment_status='superseded').count(), 2)

    def test_order_keeps_the_price_paid(self):
        self.login()
        Cart.objects.create(user=self.user, product=self.product, quantity=2)
        with mock.patch('razorpay.resources.Order.create', return_value={**FAKE_ORDER, 'id': 'order_p'}):
            self.client.post(reverse('cart:placeorder'), GOOD_ADDRESS)
        self.client.post(reverse('cart:status'), {'razorpay_order_id': 'order_p', 'razorpay_payment_id': 'pay_p',
                                                  'razorpay_signature': sign('order_p', 'pay_p')})
        Product.objects.filter(id=self.product.id).update(price=999)
        order = Order.objects.get(order_id='order_p')
        self.assertEqual(order.unit_price, 100)
        resp = self.client.get(reverse('cart:orderview'))
        self.assertContains(resp, '₹100.00 each')
        self.assertContains(resp, 'Total : ₹200.00')
        self.assertNotContains(resp, '999')

    def test_payment_service_down_shows_message(self):
        self.login()
        Cart.objects.create(user=self.user, product=self.product, quantity=1)
        with mock.patch('razorpay.resources.Order.create', side_effect=Exception('down')):
            resp = self.client.post(reverse('cart:placeorder'), GOOD_ADDRESS)
        self.assertContains(resp, "reach the payment service")
        self.assertFalse(Order.objects.exists())

    def test_old_orders_without_saved_price_still_show(self):
        self.login()
        Order.objects.create(user=self.user, product=self.product, no_of_items=1, pincode=682001,
                             landmark='', order_id='order_old', payment_status='paid')
        self.assertContains(self.client.get(reverse('cart:orderview')), '₹100.00 each')

    def test_cart_page_renders_without_product_image(self):
        self.login()
        Cart.objects.create(user=self.user, product=self.product, quantity=1)
        resp = self.client.get(reverse('cart:cartview'))
        self.assertContains(resp, 'Phone')


WEBHOOK_SECRET = 'whsec_dummy'


@override_settings(RAZORPAY_KEY_ID=TEST_KEY_ID, RAZORPAY_KEY_SECRET=TEST_SECRET,
                   RAZORPAY_WEBHOOK_SECRET=WEBHOOK_SECRET)
class WebhookAndReconcileTests(TestCase):
    """The customer paid but never came back to the site."""

    def setUp(self):
        self.user = User.objects.create_user('buyer', 'buyer@example.com', 'pw-buyer-123!')
        cat = Categories.objects.create(name='Phones', offprice='10%')
        self.product = Product.objects.create(name='Phone', price=100, stock=5, category=cat)
        Cart.objects.create(user=self.user, product=self.product, quantity=2)
        Payment.objects.create(name='buyer', amount=20000, order_id='order_w')
        Order.objects.create(user=self.user, product=self.product, no_of_items=2, unit_price=100,
                             pincode=682001, landmark='', order_id='order_w')

    def post_webhook(self, event='payment.captured', amount=20000, order_id='order_w', secret=WEBHOOK_SECRET):
        body = json.dumps({'event': event, 'payload': {'payment': {'entity': {
            'id': 'pay_w', 'order_id': order_id, 'amount': amount, 'status': 'captured'}}}})
        sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
        return self.client.post(reverse('cart:razorpay_webhook'), body, content_type='application/json',
                                HTTP_X_RAZORPAY_SIGNATURE=sig)

    def is_paid(self):
        return Payment.objects.get(order_id='order_w').paid

    def stock(self):
        return Product.objects.get(id=self.product.id).stock

    def test_webhook_marks_order_paid(self):
        resp = self.post_webhook()
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(self.is_paid())
        self.assertEqual(Order.objects.get(order_id='order_w').payment_status, 'paid')
        self.assertEqual(self.stock(), 3)
        self.assertFalse(Cart.objects.exists())

    def test_order_paid_event_also_works(self):
        self.post_webhook(event='order.paid')
        self.assertTrue(self.is_paid())

    def test_webhook_and_browser_return_take_stock_once(self):
        self.post_webhook()
        self.post_webhook()  # Razorpay retry
        self.client.post(reverse('cart:status'), {'razorpay_order_id': 'order_w', 'razorpay_payment_id': 'pay_w',
                                                  'razorpay_signature': sign('order_w', 'pay_w')})
        self.assertEqual(self.stock(), 3)

    def test_forged_webhook_is_rejected(self):
        resp = self.post_webhook(secret='attacker')
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(self.is_paid())

    def test_wrong_amount_is_not_marked_paid(self):
        self.post_webhook(amount=100)
        self.assertFalse(self.is_paid())

    def test_other_events_are_ignored(self):
        resp = self.post_webhook(event='payment.failed')
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(self.is_paid())

    def test_unknown_order_does_not_crash(self):
        self.assertEqual(self.post_webhook(order_id='order_nope').status_code, 200)

    @override_settings(RAZORPAY_WEBHOOK_SECRET='')
    def test_webhook_refused_when_not_configured(self):
        self.assertEqual(self.post_webhook().status_code, 503)
        self.assertFalse(self.is_paid())

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(reverse('cart:razorpay_webhook')).status_code, 405)

    def test_paid_order_is_kept_even_after_a_newer_checkout(self):
        # Customer paid for order_w, closed the tab, then started checkout again.
        self.client.force_login(self.user)
        with mock.patch('razorpay.resources.Order.create', return_value={**FAKE_ORDER, 'id': 'order_new'}):
            self.client.post(reverse('cart:placeorder'), GOOD_ADDRESS)
        self.assertEqual(Order.objects.get(order_id='order_w').payment_status, 'superseded')
        self.post_webhook()  # the confirmation for the earlier payment arrives
        self.assertEqual(Order.objects.get(order_id='order_w').payment_status, 'paid')
        self.assertContains(self.client.get(reverse('cart:orderview')), 'Total : ₹200.00')

    def reconcile(self, payments=None, error=None):
        out, err = StringIO(), StringIO()
        kwargs = {'side_effect': error} if error else {'return_value': {'items': payments or []}}
        with mock.patch('razorpay.resources.Order.payments', **kwargs):
            call_command('reconcile_payments', stdout=out, stderr=err)
        return out.getvalue() + err.getvalue()

    def test_reconcile_fixes_missed_payment(self):
        out = self.reconcile([{'id': 'pay_r', 'status': 'captured', 'amount': 20000}])
        self.assertTrue(self.is_paid())
        self.assertEqual(self.stock(), 3)
        self.assertIn('1 were paid', out)

    def test_reconcile_leaves_unpaid_orders_alone(self):
        self.reconcile([{'id': 'pay_r', 'status': 'failed', 'amount': 20000}])
        self.assertFalse(self.is_paid())

    def test_reconcile_survives_razorpay_errors(self):
        out = self.reconcile(error=Exception('timeout'))
        self.assertFalse(self.is_paid())
        self.assertIn('could not be checked', out)


SHOP_FOR_EMAIL = {**settings.SHOP, 'name': 'ShOpkart', 'legal_name': 'Test Traders',
                  'email': 'help@test-traders.example', 'phone': '+91 90000 00000'}


@override_settings(RAZORPAY_KEY_ID=TEST_KEY_ID, RAZORPAY_KEY_SECRET=TEST_SECRET,
                   RAZORPAY_WEBHOOK_SECRET=WEBHOOK_SECRET, SHOP=SHOP_FOR_EMAIL,
                   SHOP_ORDER_ALERT_EMAIL='owner@test-traders.example', SITE_URL='https://shop.example.com')
class OrderEmailTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('buyer', 'buyer@example.com', 'pw-buyer-123!',
                                             first_name='Asha', last_name='Nair')
        cat = Categories.objects.create(name='Phones', offprice='10%')
        self.product = Product.objects.create(name='Phone', price=100, stock=5, category=cat)
        Payment.objects.create(name='buyer', amount=20000, order_id='order_e')
        Order.objects.create(user=self.user, product=self.product, no_of_items=2, unit_price=100,
                             phone=9876543210, address='12 Main Street', pincode=682001,
                             landmark='Near park', order_id='order_e')

    def pay(self, payment_id='pay_e'):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('cart:status'), {
                'razorpay_order_id': 'order_e', 'razorpay_payment_id': payment_id,
                'razorpay_signature': sign('order_e', payment_id)})

    def test_paid_order_sends_confirmation_and_alert(self):
        self.pay()
        self.assertEqual(len(mail.outbox), 2)
        customer, alert = mail.outbox
        self.assertEqual(customer.to, ['buyer@example.com'])
        self.assertIn('order_e', customer.subject)
        self.assertEqual(customer.reply_to, ['help@test-traders.example'])
        for text in ('Hi Asha Nair', 'Phone x 2', 'Rs. 200.00', '12 Main Street', '682001',
                     'https://shop.example.com/cart/orderview'):
            self.assertIn(text, customer.body)
        html = customer.alternatives[0][0]
        self.assertIn('₹200.00', html)
        self.assertIn('View my orders', html)

        self.assertEqual(alert.to, ['owner@test-traders.example'])
        self.assertEqual(alert.reply_to, ['buyer@example.com'])
        self.assertIn('₹200.00', alert.subject)
        for text in ('pay_e', '9876543210', 'stock left: 3', '/admin/cart/order/'):
            self.assertIn(text, alert.body)

    def test_emails_sent_once_even_if_confirmed_twice(self):
        self.pay()
        self.pay()
        with self.captureOnCommitCallbacks(execute=True):
            call_command('reconcile_payments', stdout=StringIO())
        self.assertEqual(len(mail.outbox), 2)

    def test_webhook_confirmation_also_emails(self):
        body = json.dumps({'event': 'payment.captured', 'payload': {'payment': {'entity': {
            'id': 'pay_w', 'order_id': 'order_e', 'amount': 20000}}}})
        sig = hmac.new(WEBHOOK_SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('cart:razorpay_webhook'), body, content_type='application/json',
                             HTTP_X_RAZORPAY_SIGNATURE=sig)
        self.assertEqual(len(mail.outbox), 2)

    def test_customer_without_email_still_alerts_shop(self):
        User.objects.filter(id=self.user.id).update(email='')
        self.pay()
        self.assertEqual([m.to for m in mail.outbox], [['owner@test-traders.example']])

    def test_failed_payment_sends_nothing(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('cart:status'), {'razorpay_order_id': 'order_e',
                                                      'razorpay_payment_id': 'pay_x',
                                                      'razorpay_signature': 'bad'})
        self.assertEqual(mail.outbox, [])

    def test_mail_server_down_does_not_break_payment(self):
        with mock.patch('django.core.mail.EmailMultiAlternatives.send', side_effect=OSError('SMTP down')), \
                self.assertLogs('cart.emails', level='ERROR') as logs:
            resp = self.pay()
        self.assertTrue(resp.context['status'])
        self.assertTrue(Payment.objects.get(order_id='order_e').paid)
        self.assertEqual(len(logs.records), 2)

    @override_settings(SITE_URL='')
    def test_no_site_url_means_no_links(self):
        self.pay()
        self.assertNotIn('View my orders', mail.outbox[0].alternatives[0][0])
        self.assertNotIn('Manage orders', mail.outbox[1].body)
