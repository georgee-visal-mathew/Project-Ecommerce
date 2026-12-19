import hashlib
import hmac
from unittest import mock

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
        self.assertNotLoggedIn()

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
