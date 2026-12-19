from django.contrib import admin
from django.db.models import Count
from django.utils.html import format_html

from shop.models import Categories, Product

LOW_STOCK = 5

admin.site.site_header = "ShOpkart admin"
admin.site.site_title = "ShOpkart admin"
admin.site.index_title = "Manage your shop"

_original_index = admin.site.index


def _index_with_todo(request, extra_context=None):
    """Admin home page, with counts of what needs attention."""
    from cart.models import Order
    paid = Order.objects.filter(payment_status='paid')
    todo = {
        'to_ship': paid.filter(delivery_status='pending').count(),
        'open': paid.filter(delivery_status__in=['pending', 'shipped', 'out_for_delivery']).count(),
        'out_of_stock': Product.objects.filter(stock__lte=0).count(),
        'low_stock': Product.objects.filter(stock__gt=0, stock__lte=LOW_STOCK).count(),
    }
    return _original_index(request, {**(extra_context or {}), 'shop_todo': todo})


admin.site.index = _index_with_todo


class StockFilter(admin.SimpleListFilter):
    title = 'stock'
    parameter_name = 'stock'

    def lookups(self, request, model_admin):
        return [('out', 'Out of stock'), ('low', f'Low (1–{LOW_STOCK})'), ('ok', 'In stock')]

    def queryset(self, request, queryset):
        return {
            'out': queryset.filter(stock__lte=0),
            'low': queryset.filter(stock__gt=0, stock__lte=LOW_STOCK),
            'ok': queryset.filter(stock__gt=LOW_STOCK),
        }.get(self.value(), queryset)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('thumb', 'name', 'category', 'price', 'stock', 'stock_flag', 'available', 'updated')
    list_display_links = ('thumb', 'name')
    list_editable = ('price', 'stock', 'available')  # quick edits straight from the list
    list_filter = (StockFilter, 'available', 'category')
    search_fields = ('name', 'desc')
    list_select_related = ('category',)
    ordering = ('category__name', 'name')
    readonly_fields = ('created', 'updated')

    @admin.display(description='')
    def thumb(self, obj):
        if obj.image:
            return format_html('<img src="{}" style="height:40px;width:40px;object-fit:contain;">', obj.image.url)
        return ''

    @admin.display(description='')
    def stock_flag(self, obj):
        if obj.stock <= 0:
            return format_html('<strong style="color:#dc3545">{}</strong>', 'Out of stock')
        if obj.stock <= LOW_STOCK:
            return format_html('<strong style="color:#b26a00">{}</strong>', 'Low')
        return ''


@admin.register(Categories)
class CategoriesAdmin(admin.ModelAdmin):
    list_display = ('name', 'offprice', 'product_count')
    search_fields = ('name',)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(n_products=Count('product'))

    @admin.display(description='Products', ordering='n_products')
    def product_count(self, obj):
        return obj.n_products
