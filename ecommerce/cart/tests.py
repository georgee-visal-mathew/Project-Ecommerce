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
        self.assertEqual(list(Order.objects.values_list('order_id', flat=True)), ['order_3'])
        self.assertEqual(list(Payment.objects.values_list('order_id', flat=True)), ['order_3'])

    def test_payment_service_down_shows_message(self):
        self.login()
        Cart.objects.create(user=self.user, product=self.product, quantity=1)
        with mock.patch('razorpay.resources.Order.create', side_effect=Exception('down')):
            resp = self.client.post(reverse('cart:placeorder'), GOOD_ADDRESS)
        self.assertContains(resp, "reach the payment service")
        self.assertFalse(Order.objects.exists())

    def test_cart_page_renders_without_product_image(self):
        self.login()
        Cart.objects.create(user=self.user, product=self.product, quantity=1)
        resp = self.client.get(reverse('cart:cartview'))
        self.assertContains(resp, 'Phone')
