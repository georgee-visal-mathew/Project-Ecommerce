from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from shop.checks import email_check, shop_details_check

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


POLICY_PAGES = ('shop:terms', 'shop:privacy', 'shop:refunds', 'shop:shipping', 'shop:contact')
FILLED = {**settings.SHOP, 'legal_name': 'Test Traders', 'email': 'help@test-traders.example',
          'phone': '+91 90000 00000', 'address': '1 Test Road, Kochi 682001', 'jurisdiction': 'Kochi'}
EMPTY = {**settings.SHOP, **{k: '' for k in settings.SHOP_REQUIRED_DETAILS}}


class PolicyPagesTests(TestCase):
    @override_settings(SHOP=FILLED)
    def test_pages_show_business_details(self):
        for name in POLICY_PAGES:
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 200, name)
            self.assertNotContains(resp, 'class="missing"')
        contact = self.client.get(reverse('shop:contact'))
        for value in ('Test Traders', 'help@test-traders.example', '+91 90000 00000', '1 Test Road'):
            self.assertContains(contact, value)
        self.assertContains(self.client.get(reverse('shop:terms')), 'courts of\nKochi')
        self.assertContains(self.client.get(reverse('shop:refunds')), '7 days of delivery')

    @override_settings(SHOP=EMPTY)
    def test_missing_details_show_placeholders(self):
        resp = self.client.get(reverse('shop:contact'))
        self.assertContains(resp, '[contact email]')
        self.assertContains(resp, '[business name]')

    def test_footer_links_on_every_page(self):
        resp = self.client.get(reverse('shop:category'))
        for name in POLICY_PAGES:
            self.assertContains(resp, f'href="{reverse(name)}"')

    def test_signup_mentions_terms(self):
        self.assertContains(self.client.get(reverse('shop:register')), reverse('shop:privacy'))

    @override_settings(SHOP=EMPTY)
    def test_deploy_check_warns_when_details_missing(self):
        warnings = shop_details_check(None)
        self.assertEqual([w.id for w in warnings], ['shop.W001'])
        self.assertIn('SHOP_EMAIL', warnings[0].msg)

    @override_settings(SHOP=FILLED)
    def test_deploy_check_quiet_when_details_set(self):
        self.assertEqual(shop_details_check(None), [])

    @override_settings(DEBUG=False, EMAIL_HOST='')
    def test_deploy_check_warns_without_email(self):
        self.assertEqual([w.id for w in email_check(None)], ['shop.W002'])

    @override_settings(DEBUG=False, EMAIL_HOST='smtp.example.com')
    def test_deploy_check_quiet_with_email(self):
        self.assertEqual(email_check(None), [])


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
