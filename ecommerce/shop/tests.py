from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from shop.models import Categories, Product


class ShopPagesTests(TestCase):
    def setUp(self):
        self.cat = Categories.objects.create(name='Phones', offprice='10%')  # no image on purpose
        self.product = Product.objects.create(name='Phone', price=100, stock=2, category=self.cat)
        self.hidden = Product.objects.create(name='Secret', price=1, stock=1, category=self.cat, available=False)

    def test_pages_work_without_images(self):
        for url in (reverse('shop:category'), reverse('shop:product', args=[self.cat.id]),
                    reverse('shop:productdetails', args=[self.product.id])):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_missing_items_are_404(self):
        self.assertEqual(self.client.get(reverse('shop:product', args=[999])).status_code, 404)
        self.assertEqual(self.client.get(reverse('shop:productdetails', args=[999])).status_code, 404)

    def test_unavailable_products_are_hidden(self):
        self.assertNotContains(self.client.get(reverse('shop:product', args=[self.cat.id])), 'Secret')
        self.assertEqual(self.client.get(reverse('shop:productdetails', args=[self.hidden.id])).status_code, 404)
        resp = self.client.post(reverse('search:search_products'), {'q': 'Secret'})
        self.assertNotContains(resp, 'Shop Now')

    def test_search_without_query_does_not_crash(self):
        self.assertEqual(self.client.post(reverse('search:search_products'), {}).status_code, 200)


class AccountTests(TestCase):
    def register(self, **overrides):
        data = {'u': 'newbie', 'p': 'Str0ng-Passw0rd!', 'cp': 'Str0ng-Passw0rd!',
                'fn': 'New', 'ln': 'User', 'em': 'new@example.com', **overrides}
        return self.client.post(reverse('shop:register'), data)

    def test_register_logs_in_and_redirects(self):
        resp = self.register()
        self.assertRedirects(resp, reverse('shop:category'))
        self.assertIn('_auth_user_id', self.client.session)

    def test_duplicate_username_shows_error(self):
        User.objects.create_user('newbie', 'x@example.com', 'whatever-123!')
        resp = self.register()
        self.assertContains(resp, 'already taken')
        self.assertEqual(User.objects.filter(username='newbie').count(), 1)

    def test_weak_or_mismatched_password_rejected(self):
        self.assertContains(self.register(p='123', cp='123'), 'too short')
        self.assertContains(self.register(cp='different'), 'do not match')
        self.assertFalse(User.objects.filter(username='newbie').exists())

    def test_missing_fields_do_not_crash(self):
        resp = self.client.post(reverse('shop:register'), {})
        self.assertContains(resp, 'required')

    def test_login_redirects_to_next_safely(self):
        User.objects.create_user('buyer', 'b@example.com', 'pw-buyer-123!')
        resp = self.client.post(reverse('shop:userlogin'),
                                {'u': 'buyer', 'p': 'pw-buyer-123!', 'next': reverse('cart:cartview')})
        self.assertRedirects(resp, reverse('cart:cartview'))
        self.client.logout()
        resp = self.client.post(reverse('shop:userlogin'),
                                {'u': 'buyer', 'p': 'pw-buyer-123!', 'next': 'https://evil.example.com/'})
        self.assertRedirects(resp, reverse('shop:category'))

    def test_wrong_password_shows_error(self):
        resp = self.client.post(reverse('shop:userlogin'), {'u': 'nobody', 'p': 'nope'})
        self.assertContains(resp, 'Invalid username or password')

    def test_logout_redirects(self):
        self.assertRedirects(self.client.get(reverse('shop:userlogout')), reverse('shop:category'))
