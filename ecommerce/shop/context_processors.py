from django.conf import settings

from shop.models import Categories


def links(request):
    c = Categories.objects.all()
    return {'links': c}


def shop_info(request):
    return {'shop': settings.SHOP}
